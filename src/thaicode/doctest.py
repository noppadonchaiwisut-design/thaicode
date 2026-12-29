"""CI-Verified Doctest Runner & API Coverage Gate (``thc doctest``) for ThaiCode v1.2.0.

Enforces ``DR-V120-05`` and ``verified-invariants-core-and-unicode.md``:
- Parses ONLY fenced code blocks explicitly tagged ``thaicode`` (skips untagged blocks / Issue #179)
- Supports ``//~`` hidden setup lines (avoids colliding with ``//`` comments)
- Supports block attributes: ``runnable``, ``no_run``, ``compile_fail[=CODE]``,
  ``should_panic[=CODE]``, ``ignore``, ``sandbox=native|wasm``, ``clock=fixed``, ``mock_http``
- Strict UTF-8 reading, ``DONT_ACCEPT_TRUE_FOR_1``, ``REPORT_NDIFF`` with Thai ``display_col``
  caret ``^`` (never uses ``str.splitlines()`` or ``str.expandtabs()``)
- Runs across ALL files without failing fast at first error
- ``--show-coverage`` / ``--min-coverage`` auditing public stdlib APIs from ``spec_metadata.py``
"""

from __future__ import annotations

import difflib
import http.server
import io
import json
import math
import re
import socketserver
import tempfile
import threading
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

from thaicode.capabilities import NetPermissionPolicy
from thaicode.diagnostics import (
    EXIT_CODE_ERROR,
    EXIT_INTERNAL_ERROR,
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_TIMEOUT,
    EXIT_USAGE_ERROR,
    LangError,
    make_cli_diagnostic,
)
from thaicode.formatter.trivia import split_lines_strict
from thaicode.runner import Runner
from thaicode.spec_metadata import STDLIB_MODULES_META
from thaicode.text_width import expand_tabs_visual, text_display_width

_DOCTEST_HELP = """การใช้งาน: thc doctest [ตัวเลือก] [--] <ไฟล์หรือโฟลเดอร์เอกสาร...>

ตัวเลือก:
  --show-coverage          แสดงสัดส่วนฟังก์ชันมาตรฐาน (8 โมดูล) ที่มีตัวอย่างโค้ด
  --min-coverage <ร้อยละ>  กำหนดเกณฑ์ขั้นต่ำของความครอบคลุมเอกสาร (0-100, ต่ำกว่าคืน Exit 65)
  --sandbox=<native|wasm>  กรองและรันตัวอย่างตามสภาพแวดล้อม (ค่าเริ่มต้น native)
  --timeout <วินาที>       กำหนดเวลาสูงสุดต่อบล็อกโค้ด (ค่าเริ่มต้น 5)
  --json                   แสดงผลลัพธ์เป็น JSON (UTF-8 No-BOM)
  -h, --help               แสดงคู่มือการใช้งานนี้
"""

_FENCE_OPEN_RE = re.compile(r"^(?P<indent>[ \t]*)(?P<fence>`{3,}|~{3,})(?P<info>[^\r\n]*)$")
_EXPECTED_LINE_RE = re.compile(r"^[ \t]*//=> ?(.*)$")
_HIDDEN_LINE_RE = re.compile(r"^([ \t]*)//~ ?(.*)$")


@dataclass(slots=True)
class DoctestBlock:
    """One fenced ``thaicode`` block extracted from a Markdown/MDX document."""

    file: str
    start_line: int
    raw_info: str
    raw_code: str
    executable_code: str
    expected_output_lines: list[str]
    mode: str  # "runnable" | "no_run" | "compile_fail" | "should_panic" | "ignore"
    expected_error_code: str | None = None
    sandbox: str = "any"  # "any" | "native" | "wasm"
    clock_fixed: bool = False
    mock_http: bool = False


@dataclass(slots=True)
class DoctestCaseResult:
    """Verification result of a single ``DoctestBlock``."""

    file: str
    line: int
    mode: str
    status: str  # "pass" | "fail" | "skip"
    code: str | None = None
    message: str | None = None
    ndiff: str | None = None
    caret_preview: str | None = None


def _parse_block_info(info: str) -> tuple[bool, str, str | None, str, bool, bool]:
    """Parse fence info string. Returns ``(is_thaicode, mode, expected_code, sandbox, clock_fixed, mock_http)``."""
    stripped = info.strip()
    if not stripped:
        return False, "ignore", None, "any", False, False

    # Split on spaces or commas
    parts = [p for p in re.split(r"[\s,]+", stripped) if p]
    lang = parts[0].lower()
    if lang != "thaicode":
        # Strictly require explicit 'thaicode' tag (skip untagged / other languages — Issue #179)
        return False, "ignore", None, "any", False, False

    mode = "runnable"
    expected_code: str | None = None
    sandbox = "any"
    clock_fixed = False
    mock_http = False

    for attr in parts[1:]:
        low = attr.lower()
        if low == "runnable":
            if mode != "ignore":
                mode = "runnable"
        elif low == "no_run":
            mode = "no_run"
        elif low == "ignore":
            mode = "ignore"
        elif low == "compile_fail":
            mode = "compile_fail"
        elif low.startswith("compile_fail="):
            mode = "compile_fail"
            expected_code = attr.split("=", 1)[1].strip()
        elif low == "should_panic":
            mode = "should_panic"
        elif low.startswith("should_panic="):
            mode = "should_panic"
            expected_code = attr.split("=", 1)[1].strip()
        elif low.startswith("sandbox="):
            sb = low.split("=", 1)[1].strip()
            if sb in ("native", "wasm"):
                sandbox = sb
        elif low == "clock=fixed":
            clock_fixed = True
        elif low == "mock_http":
            mock_http = True

    return True, mode, expected_code, sandbox, clock_fixed, mock_http


def extract_doctest_blocks(source: str, *, filename: str) -> list[DoctestBlock]:
    """Extract all fenced ``thaicode`` code blocks strictly without ``str.splitlines()``."""
    lines = [text for text, _eol in split_lines_strict(source)]
    blocks: list[DoctestBlock] = []
    i = 0
    n = len(lines)

    while i < n:
        m = _FENCE_OPEN_RE.match(lines[i])
        if not m:
            i += 1
            continue
        fence_str = m.group("fence")
        fence_char = fence_str[0]
        fence_len = len(fence_str)
        info = m.group("info")
        start_line = i + 1
        i += 1

        body_lines: list[str] = []
        while i < n:
            line = lines[i]
            stripped_l = line.lstrip(" \t")
            if (
                stripped_l.startswith(fence_char * fence_len)
                and stripped_l.rstrip(" \t").strip(fence_char) == ""
            ):
                i += 1
                break
            body_lines.append(line)
            i += 1

        is_thc, mode, exp_code, sandbox, clock_fixed, mock_http = _parse_block_info(info)
        if not is_thc:
            continue

        exec_lines: list[str] = []
        expected_out: list[str] = []
        for bl in body_lines:
            m_exp = _EXPECTED_LINE_RE.match(bl)
            if m_exp:
                expected_out.append(m_exp.group(1))
                continue
            m_hid = _HIDDEN_LINE_RE.match(bl)
            if m_hid:
                exec_lines.append(m_hid.group(1) + m_hid.group(2))
                continue
            exec_lines.append(bl)

        blocks.append(
            DoctestBlock(
                file=filename,
                start_line=start_line,
                raw_info=info.strip(),
                raw_code="\n".join(body_lines) + ("\n" if body_lines else ""),
                executable_code="\n".join(exec_lines) + ("\n" if exec_lines else ""),
                expected_output_lines=expected_out,
                mode=mode,
                expected_error_code=exp_code,
                sandbox=sandbox,
                clock_fixed=clock_fixed,
                mock_http=mock_http,
            )
        )

    return blocks


def _format_ndiff_with_thai_caret(expected: str, actual: str) -> tuple[str, str]:
    """Produce REPORT_NDIFF output plus a Thai visual ``display_col`` caret preview."""
    exp_lines = [ln for ln, _ in split_lines_strict(expected)]
    act_lines = [ln for ln, _ in split_lines_strict(actual)]
    ndiff = "\n".join(difflib.ndiff(exp_lines, act_lines))

    # Locate first mismatching column on first differing line using visual display_col
    caret_preview = ""
    for e_line, a_line in zip(exp_lines, act_lines):
        if e_line != a_line:
            diff_idx = 0
            while diff_idx < min(len(e_line), len(a_line)) and e_line[diff_idx] == a_line[diff_idx]:
                diff_idx += 1
            disp_line = expand_tabs_visual(a_line)
            caret_col = text_display_width(a_line[:diff_idx])
            caret_preview = f"  คาดหวัง: {expand_tabs_visual(e_line)}\n  ได้รับ : {disp_line}\n           {' ' * caret_col}^"
            break
    if not caret_preview:
        caret_preview = f"  คาดหวัง ({len(exp_lines)} บรรทัด) != ได้รับ ({len(act_lines)} บรรทัด)"
    return ndiff, caret_preview


class _MockHTTPHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        body = json.dumps(
            {"ok": True, "path": self.path, "message": "สวัสดีจาก Mock HTTP"},
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b""
        body = json.dumps(
            {"ok": True, "path": self.path, "echo": raw.decode("utf-8", errors="replace")},
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        _ = (format, args)


class _ReusableTCPServer(socketserver.TCPServer):
    allow_reuse_address = True


def _run_doctest_block(
    block: DoctestBlock,
    *,
    active_sandbox: str,
    timeout: float,
) -> DoctestCaseResult:
    # Check NFC integrity (reject decomposed SARA AM U+0E4D + U+0E32 from NFKC)
    if "\u0e4d\u0e32" in block.raw_code:
        return DoctestCaseResult(
            file=block.file,
            line=block.start_line,
            mode=block.mode,
            status="fail",
            code="E684",
            message="พบสระอำแบบแยกองค์ประกอบ (U+0E4D+U+0E32) ในบล็อกเอกสาร — ต้องคง NFC เท่านั้น",
        )

    if block.mode == "ignore":
        return DoctestCaseResult(file=block.file, line=block.start_line, mode=block.mode, status="skip")

    if block.sandbox != "any" and block.sandbox != active_sandbox:
        return DoctestCaseResult(file=block.file, line=block.start_line, mode=block.mode, status="skip")

    with tempfile.TemporaryDirectory(prefix="thc-doctest-") as tmpdir:
        out_buf = io.StringIO()
        err_buf = io.StringIO()

        server: _ReusableTCPServer | None = None
        srv_thread: threading.Thread | None = None
        net_policy = NetPermissionPolicy.deny_all()
        exec_code = block.executable_code

        if block.mock_http:
            server = _ReusableTCPServer(("127.0.0.1", 0), _MockHTTPHandler)
            port = server.server_address[1]
            srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
            srv_thread.start()
            net_policy = NetPermissionPolicy.from_allowlist_str(f"127.0.0.1:{port}")
            exec_code = exec_code.replace("{{MOCK_HTTP_URL}}", f"http://127.0.0.1:{port}")

        try:
            runner = Runner(
                stdout=out_buf,
                stderr=err_buf,
                project_root=Path(tmpdir),
                timeout=timeout,
                no_input=True,
                net_policy=net_policy,
                suppress_stderr_diagnostics=True,
            )

            if block.mode == "no_run":
                rc = runner.check_text(exec_code, filename=f"{block.file}:{block.start_line}")
                if rc != EXIT_OK:
                    diag = runner.last_diagnostics[0] if runner.last_diagnostics else {}
                    return DoctestCaseResult(
                        file=block.file,
                        line=block.start_line,
                        mode=block.mode,
                        status="fail",
                        code=str(diag.get("code", "E680")),
                        message=f"บล็อก no_run ไม่ผ่านการตรวจไวยากรณ์: {diag.get('message', '')}",
                    )
                return DoctestCaseResult(file=block.file, line=block.start_line, mode=block.mode, status="pass")

            if block.mode == "compile_fail":
                rc = runner.check_text(exec_code, filename=f"{block.file}:{block.start_line}")
                # Only execute runtime if an explicit runtime/import/stdlib error code (E3xx-E6xx) was expected;
                # bare `compile_fail` or E1xx/E2xx MUST fail at compile time (anti-false-pass).
                allow_runtime_stage = bool(
                    block.expected_error_code
                    and len(block.expected_error_code) >= 2
                    and block.expected_error_code[0] == "E"
                    and block.expected_error_code[1] in ("3", "4", "5", "6")
                )
                if rc == EXIT_OK:
                    if not allow_runtime_stage:
                        return DoctestCaseResult(
                            file=block.file,
                            line=block.start_line,
                            mode=block.mode,
                            status="fail",
                            code="E681",
                            message="ตัวอย่าง compile_fail ผ่านการตรวจไวยากรณ์ (ผ่านเทียม — ไม่เกิดข้อผิดพลาดระดับคอมไพล์)",
                        )
                    rc_run = runner.run_text(exec_code, filename=f"{block.file}:{block.start_line}", echo_expr=False)
                    if rc_run == EXIT_OK:
                        return DoctestCaseResult(
                            file=block.file,
                            line=block.start_line,
                            mode=block.mode,
                            status="fail",
                            code="E681",
                            message="ตัวอย่าง compile_fail ผ่านเทียม (รันผ่านโดยไม่มีข้อผิดพลาด)",
                        )
                got_code = str(runner.last_diagnostics[0].get("code", "")) if runner.last_diagnostics else ""
                if block.expected_error_code and got_code != block.expected_error_code:
                    return DoctestCaseResult(
                        file=block.file,
                        line=block.start_line,
                        mode=block.mode,
                        status="fail",
                        code="E681",
                        message=f"compile_fail คาดหวังรหัส {block.expected_error_code} แต่ได้รับ {got_code}",
                    )
                return DoctestCaseResult(file=block.file, line=block.start_line, mode=block.mode, status="pass")

            if block.mode == "should_panic":
                rc = runner.run_text(exec_code, filename=f"{block.file}:{block.start_line}", echo_expr=False)
                if rc == EXIT_OK:
                    return DoctestCaseResult(
                        file=block.file,
                        line=block.start_line,
                        mode=block.mode,
                        status="fail",
                        code="E682",
                        message="ตัวอย่าง should_panic ไม่เกิดข้อผิดพลาดตามที่คาดหวัง",
                    )
                got_code = str(runner.last_diagnostics[0].get("code", "")) if runner.last_diagnostics else ""
                if block.expected_error_code and got_code != block.expected_error_code:
                    return DoctestCaseResult(
                        file=block.file,
                        line=block.start_line,
                        mode=block.mode,
                        status="fail",
                        code="E682",
                        message=f"should_panic คาดหวังรหัส {block.expected_error_code} แต่ได้รับ {got_code}",
                    )
                return DoctestCaseResult(file=block.file, line=block.start_line, mode=block.mode, status="pass")

            # mode == "runnable"
            if block.clock_fixed:
                from contextlib import ExitStack
                from datetime import datetime, timedelta, timezone
                from unittest.mock import patch

                fixed_dt = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone(timedelta(hours=7)))
                with ExitStack() as stack:
                    import thaicode.stdlib.mod_date as _mod_date

                    class _FixedDateTime(datetime):
                        @classmethod
                        def now(cls, tz=None):  # type: ignore[override]
                            return fixed_dt if tz is None else fixed_dt.astimezone(tz)

                    stack.enter_context(patch.object(_mod_date, "datetime", _FixedDateTime))
                    rc = runner.run_text(exec_code, filename=f"{block.file}:{block.start_line}", echo_expr=False)
            else:
                rc = runner.run_text(exec_code, filename=f"{block.file}:{block.start_line}", echo_expr=False)
            if rc != EXIT_OK:
                diag = runner.last_diagnostics[0] if runner.last_diagnostics else {}
                return DoctestCaseResult(
                    file=block.file,
                    line=block.start_line,
                    mode=block.mode,
                    status="fail",
                    code="THC-CLI-TIMEOUT" if rc == EXIT_TIMEOUT else str(diag.get("code", "E680")),
                    message=f"รันตัวอย่าง runnable ไม่สำเร็จ (Exit {rc}): {diag.get('message', '')}",
                )

            if block.expected_output_lines:
                expected_str = "\n".join(block.expected_output_lines)
                actual_str = out_buf.getvalue().rstrip("\r\n")
                # Strict comparison (DONT_ACCEPT_TRUE_FOR_1: 'จริง' != '1' string-exact)
                if actual_str != expected_str:
                    ndiff, caret = _format_ndiff_with_thai_caret(expected_str, actual_str)
                    return DoctestCaseResult(
                        file=block.file,
                        line=block.start_line,
                        mode=block.mode,
                        status="fail",
                        code="E680",
                        message="ผลลัพธ์จริงไม่ตรงกับ //=> ที่คาดหวัง",
                        ndiff=ndiff,
                        caret_preview=caret,
                    )
            return DoctestCaseResult(file=block.file, line=block.start_line, mode=block.mode, status="pass")
        finally:
            if server is not None:
                server.shutdown()
                server.server_close()
            if srv_thread is not None:
                srv_thread.join(timeout=2.0)


def compute_api_coverage(blocks: Sequence[DoctestBlock]) -> dict[str, Any]:
    """Compute public API doc-example coverage across all 8 Thai stdlib modules."""
    all_code_nfc = unicodedata.normalize("NFC", "\n".join(b.executable_code for b in blocks))
    total_items = 0
    covered_items = 0
    missing: list[str] = []
    by_module: dict[str, dict[str, Any]] = {}

    for mod in STDLIB_MODULES_META:
        mname = str(mod["module"])
        mod_total = 0
        mod_covered = 0
        mod_missing: list[str] = []
        mod_imported = f'"{mname}"' in all_code_nfc or f"'{mname}'" in all_code_nfc
        for fn in mod["functions"]:
            fname = unicodedata.normalize("NFC", str(fn["name"]))
            mod_total += 1
            total_items += 1
            # Require the function name to appear in a real call (fname + '(') in documented thaicode blocks
            if mod_imported and f"{fname}(" in all_code_nfc:
                mod_covered += 1
                covered_items += 1
            else:
                fq = f"{mname}.{fname}"
                mod_missing.append(fname)
                missing.append(fq)
        by_module[mname] = {
            "covered": mod_covered,
            "total": mod_total,
            "missing": mod_missing,
        }

    pct = round((covered_items / total_items) * 100.0, 2) if total_items > 0 else 100.0
    return {
        "covered": covered_items,
        "total": total_items,
        "coverage_pct": pct,
        "missing_doc_code_examples": missing,
        "by_module": by_module,
    }


def _collect_doc_files(targets: Sequence[str]) -> tuple[list[Path], str | None]:
    files: list[Path] = []
    seen: set[Path] = set()
    for raw in targets:
        p = Path(raw)
        if not p.exists():
            return [], f'ไม่พบไฟล์หรือโฟลเดอร์เอกสาร "{raw}"'
        if p.is_file():
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                files.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*"), key=lambda x: x.as_posix()):
                if child.is_file() and child.suffix.lower() in (".md", ".mdx"):
                    rp = child.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        files.append(child)
        else:
            return [], f'ไม่สามารถเปิดเป้าหมาย "{raw}" ได้'
    return files, None


def run_doctests(
    files: Sequence[Path],
    *,
    sandbox: str = "native",
    timeout: float = 5.0,
    show_coverage: bool = False,
    min_coverage: float | None = None,
) -> dict[str, Any]:
    """Run doctests continuously across ALL given Markdown/MDX files."""
    all_blocks: list[DoctestBlock] = []
    results: list[DoctestCaseResult] = []
    io_errors: list[dict[str, Any]] = []

    for fpath in files:
        label = fpath.as_posix()
        try:
            src = fpath.read_bytes().decode("utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            io_errors.append({"file": label, "error": str(exc)})
            continue
        blocks = extract_doctest_blocks(src, filename=label)
        all_blocks.extend(blocks)
        for blk in blocks:
            results.append(_run_doctest_block(blk, active_sandbox=sandbox, timeout=timeout))

    passed = sum(1 for r in results if r.status == "pass")
    failed = sum(1 for r in results if r.status == "fail")
    skipped = sum(1 for r in results if r.status == "skip")
    timed_out = any(r.code == "THC-CLI-TIMEOUT" for r in results)

    coverage: dict[str, Any] | None = None
    coverage_failed = False
    if show_coverage or min_coverage is not None:
        coverage = compute_api_coverage(all_blocks)
        if min_coverage is not None and coverage["coverage_pct"] < min_coverage:
            coverage_failed = True

    if io_errors:
        exit_code = EXIT_IO_ERROR
    elif timed_out:
        exit_code = EXIT_TIMEOUT
    elif failed > 0 or coverage_failed:
        exit_code = EXIT_CODE_ERROR
    else:
        exit_code = EXIT_OK

    failures_list: list[dict[str, Any]] = [
        {
            "file": r.file,
            "line": r.line,
            "mode": r.mode,
            "code": r.code,
            "message": r.message,
            "ndiff": r.ndiff,
            "caret_preview": r.caret_preview,
        }
        for r in results
        if r.status == "fail"
    ]
    if coverage_failed and coverage is not None:
        failures_list.append(
            {
                "file": "<coverage>",
                "line": 0,
                "mode": "coverage",
                "code": "E683",
                "message": (
                    f"ความครอบคลุมเอกสาร {coverage['coverage_pct']}% ต่ำกว่าเกณฑ์ขั้นต่ำ {min_coverage}% "
                    f"(ขาด {len(coverage['missing_doc_code_examples'])} รายการ)"
                ),
                "ndiff": None,
                "caret_preview": None,
            }
        )

    return {
        "schema_version": "1.0",
        "command": "doctest",
        "ok": exit_code == EXIT_OK,
        "exit_code": exit_code,
        "sandbox": sandbox,
        "files_checked": len(files),
        "total_blocks": len(results),
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "io_errors": io_errors,
        "coverage": coverage,
        "coverage_failed": coverage_failed,
        "failures": failures_list,
    }


def cli_doctest(
    args: Sequence[str],
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    environ: Mapping[str, str],
) -> int:
    """CLI handler for ``thc doctest`` obeying CLI Contract v1.0 (8 exit codes)."""
    _ = (stdin, environ)
    show_coverage = False
    min_coverage: float | None = None
    sandbox = "native"
    timeout = 5.0
    json_mode = False
    targets: list[str] = []

    tokens = list(args)
    if "--json" in tokens:
        idx_dd = tokens.index("--") if "--" in tokens else len(tokens)
        if "--json" in tokens[:idx_dd]:
            json_mode = True

    def _err(code: str, msg: str, hint: str, exit_code: int) -> int:
        diag = make_cli_diagnostic(code=code, stage="doctest", message=msg, hint=hint)
        if json_mode:
            stdout.write(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "command": "doctest",
                        "ok": False,
                        "exit_code": exit_code,
                        "diagnostics": [diag],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            stdout.flush()
        else:
            stderr.write(f"ข้อผิดพลาด [DOCTEST {code}] {msg}\n  คำแนะนำ: {hint}\n")
            stderr.flush()
        return exit_code

    i = 0
    n = len(tokens)
    after_dd = False
    while i < n:
        tok = tokens[i]
        if after_dd:
            targets.append(tok)
            i += 1
            continue
        if tok == "--":
            after_dd = True
            i += 1
            continue
        if tok in ("-h", "--help"):
            stdout.write(_DOCTEST_HELP)
            stdout.flush()
            return EXIT_OK
        if tok == "--show-coverage":
            show_coverage = True
            i += 1
            continue
        if tok == "--json":
            json_mode = True
            i += 1
            continue
        if tok == "--min-coverage":
            if i + 1 >= n:
                return _err("THC-CLI-USAGE", "แฟล็ก --min-coverage ต้องการค่าร้อยละ 0-100", "เช่น --min-coverage 80", EXIT_USAGE_ERROR)
            try:
                min_coverage = float(tokens[i + 1])
                if not math.isfinite(min_coverage) or not (0.0 <= min_coverage <= 100.0):
                    raise ValueError
            except ValueError:
                return _err("THC-CLI-USAGE", f'ค่า --min-coverage "{tokens[i + 1]}" ไม่ถูกต้อง', "ระบุค่าระหว่าง 0 ถึง 100", EXIT_USAGE_ERROR)
            show_coverage = True
            i += 2
            continue
        if tok.startswith("--min-coverage="):
            raw_c = tok.split("=", 1)[1]
            try:
                min_coverage = float(raw_c)
                if not math.isfinite(min_coverage) or not (0.0 <= min_coverage <= 100.0):
                    raise ValueError
            except ValueError:
                return _err("THC-CLI-USAGE", f'ค่า --min-coverage "{raw_c}" ไม่ถูกต้อง', "ระบุค่าระหว่าง 0 ถึง 100", EXIT_USAGE_ERROR)
            show_coverage = True
            i += 1
            continue
        if tok == "--sandbox":
            if i + 1 >= n:
                return _err("THC-CLI-USAGE", "แฟล็ก --sandbox ต้องการ native หรือ wasm", "เช่น --sandbox=native", EXIT_USAGE_ERROR)
            sandbox = tokens[i + 1]
            i += 2
            continue
        if tok.startswith("--sandbox="):
            sandbox = tok.split("=", 1)[1]
            i += 1
            continue
        if tok == "--timeout":
            if i + 1 >= n:
                return _err("THC-CLI-USAGE", "แฟล็ก --timeout ต้องการจำนวนวินาทีบวก", "เช่น --timeout 5", EXIT_USAGE_ERROR)
            try:
                timeout = float(tokens[i + 1])
                if not math.isfinite(timeout) or timeout <= 0.0:
                    raise ValueError
            except ValueError:
                return _err("THC-CLI-USAGE", f'ค่า --timeout "{tokens[i + 1]}" ไม่ถูกต้อง', "ระบุจำนวนบวก", EXIT_USAGE_ERROR)
            i += 2
            continue
        if tok.startswith("--timeout="):
            raw_t = tok.split("=", 1)[1]
            try:
                timeout = float(raw_t)
                if not math.isfinite(timeout) or timeout <= 0.0:
                    raise ValueError
            except ValueError:
                return _err("THC-CLI-USAGE", f'ค่า --timeout "{raw_t}" ไม่ถูกต้อง', "ระบุจำนวนบวก", EXIT_USAGE_ERROR)
            i += 1
            continue
        if tok.startswith("-"):
            return _err("THC-CLI-USAGE", f'ไม่รู้จักตัวเลือก "{tok}" สำหรับ thc doctest', "ใช้ thc doctest --help", EXIT_USAGE_ERROR)
        targets.append(tok)
        i += 1

    if sandbox not in ("native", "wasm"):
        return _err("THC-CLI-USAGE", f'ค่า --sandbox "{sandbox}" ไม่ถูกต้อง (รองรับ native หรือ wasm)', "ใช้ --sandbox=native", EXIT_USAGE_ERROR)
    if not targets:
        return _err("THC-CLI-USAGE", "คำสั่ง thc doctest ต้องระบุไฟล์หรือโฟลเดอร์เอกสาร", "ตัวอย่าง: thc doctest docs/site/src/content/docs/", EXIT_USAGE_ERROR)

    files, collect_err = _collect_doc_files(targets)
    if collect_err is not None:
        return _err("THC-IO-NOT-FOUND", collect_err, "ตรวจสอบเส้นทางไฟล์หรือโฟลเดอร์เอกสาร", EXIT_IO_ERROR)

    try:
        report = run_doctests(
            files,
            sandbox=sandbox,
            timeout=timeout,
            show_coverage=show_coverage,
            min_coverage=min_coverage,
        )
    except Exception as exc:
        return _err("THC-INT-DOCTEST", f"เกิดข้อผิดพลาดภายใน doctest: {exc}", "รายงานบั๊กพร้อมเอกสารต้นทาง", EXIT_INTERNAL_ERROR)

    if json_mode:
        stdout.write(json.dumps(report, ensure_ascii=False) + "\n")
        stdout.flush()
    else:
        for fail in report["failures"]:
            stderr.write(f"[ตก {fail['code']}] {fail['file']}:{fail['line']} ({fail['mode']}): {fail['message']}\n")
            if fail.get("caret_preview"):
                stderr.write(f"{fail['caret_preview']}\n")
        stdout.write(
            f"สรุป thc doctest: ผ่าน {report['passed']} | ตก {report['failed']} | ข้าม {report['skipped']} "
            f"(จาก {report['total_blocks']} บล็อก ใน {report['files_checked']} ไฟล์)\n"
        )
        if report["coverage"] is not None:
            cov = report["coverage"]
            stdout.write(
                f"ความครอบคลุมเอกสาร API มาตรฐาน (8 โมดูล): {cov['covered']}/{cov['total']} ({cov['coverage_pct']}%)\n"
            )
            if cov["missing_doc_code_examples"]:
                stdout.write("รายการที่ยังขาดตัวอย่าง: " + ", ".join(cov["missing_doc_code_examples"][:15]) + "\n")
        stdout.flush()
        stderr.flush()

    return int(report["exit_code"])


__all__ = [
    "DoctestBlock",
    "DoctestCaseResult",
    "cli_doctest",
    "compute_api_coverage",
    "extract_doctest_blocks",
    "run_doctests",
]
