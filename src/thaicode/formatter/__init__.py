"""ThaiCode Formatter (``thc fmt``) — Wadler-Lindig Doc IR + Fail-Closed I1–I6."""

from __future__ import annotations

import difflib
import json
import os
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, TextIO

from thaicode.diagnostics import (
    EXIT_CODE_ERROR,
    EXIT_INTERNAL_ERROR,
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_OS_ERROR,
    EXIT_USAGE_ERROR,
    LangError,
    make_cli_diagnostic,
)
from thaicode.formatter.printer import (
    DEFAULT_MAX_WIDTH,
    FormatResult,
    canonical_ast,
    format_source,
)
from thaicode.formatter.trivia import detect_eol_kind, extract_comments, split_lines_strict


def _lines_with_eol(text: str) -> list[str]:
    """Split strictly on ``\\r\\n``, ``\\n``, ``\\r`` (never ``str.splitlines()``)."""
    return [line + eol for line, eol in split_lines_strict(text) if (line or eol)]

_FMT_HELP = """การใช้งาน: thc fmt [ตัวเลือก] [--] <ไฟล์.thc | โฟลเดอร์ | ->

ตัวเลือก:
  --check             ตรวจรูปแบบโดยไม่แก้ไขไฟล์ (พบความต่างคืน Exit 65)
  --write             เขียนทับไฟล์ที่เปลี่ยนแบบอะตอมิก (temp + os.replace)
  --diff              แสดง unified diff ของไฟล์ที่เปลี่ยน
  --max-width <N>     กำหนดความกว้างสูงสุดเป็นคอลัมน์สายตา (ค่าเริ่มต้น 80)
  --eol <lf|preserve> รูปแบบตัวจบบรรทัด (ค่าเริ่มต้น lf)
  --json              แสดงผลลัพธ์เป็น JSON (UTF-8 No-BOM ไร้ ANSI)
  -h, --help          แสดงคู่มือการใช้งานนี้
"""


def _atomic_write_utf8(path: Path, content: str) -> None:
    """Write UTF-8 No-BOM text atomically using temp file in the same directory + os.replace."""
    parent = path.parent
    fd, tmp_name = tempfile.mkstemp(prefix=".thc-fmt-", suffix=".tmp", dir=str(parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _collect_thc_files(targets: Sequence[str]) -> tuple[list[Path], str | None]:
    files: list[Path] = []
    seen: set[Path] = set()
    for raw in targets:
        p = Path(raw)
        if not p.exists():
            return [], f'ไม่พบไฟล์หรือโฟลเดอร์ "{raw}"'
        if p.is_file():
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                files.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*.thc"), key=lambda x: x.as_posix()):
                if child.is_file():
                    rp = child.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        files.append(child)
        else:
            return [], f'ไม่สามารถเปิดเป้าหมาย "{raw}" ได้'
    return files, None


def _emit_json(stream: TextIO, payload: dict[str, Any]) -> None:
    stream.write(json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n")
    stream.flush()


def cli_fmt(
    args: Sequence[str],
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    environ: Mapping[str, str],
) -> int:
    """CLI handler for ``thc fmt`` obeying CLI Contract v1.0 (8 exit codes)."""
    _ = environ
    check_mode = False
    write_mode = False
    diff_mode = False
    json_mode = False
    max_width = DEFAULT_MAX_WIDTH
    eol_mode = "lf"
    targets: list[str] = []

    tokens = list(args)
    if "--json" in tokens:
        idx_dd = tokens.index("--") if "--" in tokens else len(tokens)
        if "--json" in tokens[:idx_dd]:
            json_mode = True

    def _usage_err(msg: str, hint: str = "ใช้ thc fmt --help เพื่อดูวิธีใช้งาน") -> int:
        if json_mode:
            _emit_json(
                stdout,
                {
                    "schema_version": "1.0",
                    "command": "fmt",
                    "ok": False,
                    "exit_code": EXIT_USAGE_ERROR,
                    "diagnostics": [
                        make_cli_diagnostic(
                            code="THC-CLI-USAGE",
                            stage="cli",
                            message=msg,
                            hint=hint,
                        )
                    ],
                },
            )
        else:
            stderr.write(f"ข้อผิดพลาด [CLI THC-CLI-USAGE] {msg}\n  คำแนะนำ: {hint}\n")
            stderr.flush()
        return EXIT_USAGE_ERROR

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
            stdout.write(_FMT_HELP)
            stdout.flush()
            return EXIT_OK
        if tok == "--check":
            check_mode = True
            i += 1
            continue
        if tok == "--write":
            write_mode = True
            i += 1
            continue
        if tok == "--diff":
            diff_mode = True
            i += 1
            continue
        if tok == "--json":
            json_mode = True
            i += 1
            continue
        if tok == "--max-width":
            if i + 1 >= n:
                return _usage_err("แฟล็ก --max-width ต้องการค่าจำนวนเต็มบวก")
            try:
                max_width = int(tokens[i + 1])
                if max_width < 1:
                    raise ValueError
            except ValueError:
                return _usage_err(f'ค่า --max-width "{tokens[i + 1]}" ต้องเป็นจำนวนเต็มตั้งแต่ 1 ขึ้นไป')
            i += 2
            continue
        if tok.startswith("--max-width="):
            raw_w = tok.split("=", 1)[1]
            try:
                max_width = int(raw_w)
                if max_width < 1:
                    raise ValueError
            except ValueError:
                return _usage_err(f'ค่า --max-width "{raw_w}" ต้องเป็นจำนวนเต็มตั้งแต่ 1 ขึ้นไป')
            i += 1
            continue
        if tok == "--eol":
            if i + 1 >= n:
                return _usage_err("แฟล็ก --eol ต้องการค่า lf หรือ preserve")
            eol_mode = tokens[i + 1]
            if eol_mode not in ("lf", "preserve"):
                return _usage_err(f'ค่า --eol "{eol_mode}" ไม่ถูกต้อง (รองรับเฉพาะ lf หรือ preserve)')
            i += 2
            continue
        if tok.startswith("--eol="):
            eol_mode = tok.split("=", 1)[1]
            if eol_mode not in ("lf", "preserve"):
                return _usage_err(f'ค่า --eol "{eol_mode}" ไม่ถูกต้อง (รองรับเฉพาะ lf หรือ preserve)')
            i += 1
            continue
        if tok.startswith("-") and tok != "-":
            return _usage_err(f'ไม่รู้จักตัวเลือก "{tok}" สำหรับคำสั่ง thc fmt')
        targets.append(tok)
        i += 1

    if check_mode and write_mode:
        return _usage_err("ไม่สามารถระบุ --check และ --write พร้อมกันได้")

    if not targets:
        return _usage_err(
            "คำสั่ง thc fmt ต้องระบุไฟล์ .thc โฟลเดอร์ หรือ '-' (stdin)",
            "ตัวอย่าง: thc fmt --check example.thc หรือ thc fmt --write src/",
        )

    # Handle stdin mode ('-')
    if targets == ["-"]:
        if write_mode:
            return _usage_err("ไม่สามารถใช้ --write กับ stdin ('-') ได้")
        try:
            raw_src = stdin.read()
        except (UnicodeDecodeError, OSError) as exc:
            diag = make_cli_diagnostic(
                code="THC-IO-UTF8",
                stage="io",
                message=f"ไม่สามารถอ่านข้อมูลจาก stdin ได้: {exc}",
                hint="ส่งซอร์สโค้ด UTF-8 ทาง stdin",
                file="<stdin>",
            )
            if json_mode:
                _emit_json(
                    stdout,
                    {
                        "schema_version": "1.0",
                        "command": "fmt",
                        "ok": False,
                        "exit_code": EXIT_IO_ERROR,
                        "diagnostics": [diag],
                    },
                )
            else:
                stderr.write(f"ข้อผิดพลาด [IO THC-IO-UTF8] {diag['message']}\n")
                stderr.flush()
            return EXIT_IO_ERROR
        try:
            res = format_source(raw_src, max_width=max_width, eol_mode=eol_mode, filename="<stdin>")
        except LangError as exc:
            if json_mode:
                _emit_json(
                    stdout,
                    {
                        "schema_version": "1.0",
                        "command": "fmt",
                        "ok": False,
                        "exit_code": exc.exit_code,
                        "diagnostics": [exc.to_cli_diagnostic(raw_src, fallback_filename="<stdin>")],
                    },
                )
            else:
                stderr.write(exc.format_for_user(raw_src, filename="<stdin>") + "\n")
                stderr.flush()
            return exc.exit_code
        except Exception as exc:
            diag = make_cli_diagnostic(
                code="THC-INT-FMT",
                stage="internal",
                message=f"เกิดข้อผิดพลาดภายในตัวจัดรูปแบบ: {exc}",
                file="<stdin>",
            )
            if json_mode:
                _emit_json(
                    stdout,
                    {
                        "schema_version": "1.0",
                        "command": "fmt",
                        "ok": False,
                        "exit_code": EXIT_INTERNAL_ERROR,
                        "diagnostics": [diag],
                    },
                )
            else:
                stderr.write(f"ข้อผิดพลาด [INT THC-INT-FMT] {diag['message']}\n")
                stderr.flush()
            return EXIT_INTERNAL_ERROR

        exit_code = EXIT_CODE_ERROR if (check_mode and res.changed) else EXIT_OK
        if json_mode:
            _emit_json(
                stdout,
                {
                    "schema_version": "1.0",
                    "command": "fmt",
                    "ok": exit_code == EXIT_OK,
                    "exit_code": exit_code,
                    "files": [{"file": "<stdin>", "changed": res.changed}],
                    "formatted": None if check_mode else res.formatted,
                    "diagnostics": [],
                },
            )
        elif diff_mode and res.changed:
            diff_text = "".join(
                difflib.unified_diff(
                    _lines_with_eol(raw_src),
                    _lines_with_eol(res.formatted),
                    fromfile="<stdin>",
                    tofile="<stdin> (formatted)",
                )
            )
            stdout.write(diff_text)
            stdout.flush()
        elif not check_mode:
            stdout.write(res.formatted)
            stdout.flush()
        return exit_code

    if "-" in targets:
        return _usage_err("ไม่สามารถผสม '-' (stdin) กับพาธไฟล์ในคำสั่งเดียวกันได้")

    files, collect_err = _collect_thc_files(targets)
    if collect_err is not None:
        diag = make_cli_diagnostic(
            code="THC-IO-NOT-FOUND",
            stage="io",
            message=collect_err,
            hint="ตรวจสอบเส้นทางไฟล์หรือโฟลเดอร์ให้ถูกต้อง",
        )
        if json_mode:
            _emit_json(
                stdout,
                {
                    "schema_version": "1.0",
                    "command": "fmt",
                    "ok": False,
                    "exit_code": EXIT_IO_ERROR,
                    "diagnostics": [diag],
                },
            )
        else:
            stderr.write(f"ข้อผิดพลาด [IO THC-IO-NOT-FOUND] {collect_err}\n")
            stderr.flush()
        return EXIT_IO_ERROR

    file_reports: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    worst_exit = EXIT_OK

    def _escalate(code: int) -> None:
        nonlocal worst_exit
        if code == EXIT_OK:
            return
        # Prioritize internal/os/io errors over code/check diffs
        priority = {
            EXIT_INTERNAL_ERROR: 5,
            EXIT_OS_ERROR: 4,
            EXIT_IO_ERROR: 3,
            EXIT_CODE_ERROR: 2,
        }
        if priority.get(code, 1) > priority.get(worst_exit, 0):
            worst_exit = code

    for fpath in files:
        label = str(fpath)
        try:
            raw_bytes = fpath.read_bytes()
            raw_src = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            _escalate(EXIT_IO_ERROR)
            diag = make_cli_diagnostic(
                code="THC-IO-UTF8",
                stage="io",
                message=f'ไม่สามารถอ่านไฟล์ "{label}" เป็น UTF-8 ได้ (ไบต์ที่ {exc.start})',
                hint="บันทึกไฟล์ใหม่เป็น UTF-8",
                file=label,
            )
            diagnostics.append(diag)
            if not json_mode:
                stderr.write(f"ข้อผิดพลาด [IO THC-IO-UTF8] {diag['message']}\n")
            continue
        except OSError as exc:
            _escalate(EXIT_IO_ERROR)
            diag = make_cli_diagnostic(
                code="THC-IO-READ",
                stage="io",
                message=f'ไม่สามารถอ่านไฟล์ "{label}" ได้: {exc.strerror or exc}',
                file=label,
            )
            diagnostics.append(diag)
            if not json_mode:
                stderr.write(f"ข้อผิดพลาด [IO THC-IO-READ] {diag['message']}\n")
            continue

        try:
            res = format_source(raw_src, max_width=max_width, eol_mode=eol_mode, filename=label)
        except LangError as exc:
            _escalate(exc.exit_code)
            diagnostics.append(exc.to_cli_diagnostic(raw_src, fallback_filename=label))
            if not json_mode:
                stderr.write(exc.format_for_user(raw_src, filename=label) + "\n")
            continue
        except Exception as exc:
            _escalate(EXIT_INTERNAL_ERROR)
            diag = make_cli_diagnostic(
                code="THC-INT-FMT",
                stage="internal",
                message=f'เกิดข้อผิดพลาดภายในขณะจัดรูปแบบ "{label}": {exc}',
                file=label,
            )
            diagnostics.append(diag)
            if not json_mode:
                stderr.write(f"ข้อผิดพลาด [INT THC-INT-FMT] {diag['message']}\n")
            continue

        written = False
        if write_mode and res.changed:
            try:
                _atomic_write_utf8(fpath, res.formatted)
                written = True
            except OSError as exc:
                _escalate(EXIT_OS_ERROR)
                diag = make_cli_diagnostic(
                    code="THC-OS-WRITE",
                    stage="os",
                    message=f'ไม่สามารถเขียนไฟล์ "{label}" แบบอะตอมิกได้: {exc.strerror or exc}',
                    file=label,
                )
                diagnostics.append(diag)
                if not json_mode:
                    stderr.write(f"ข้อผิดพลาด [OS THC-OS-WRITE] {diag['message']}\n")
                continue

        if check_mode and res.changed:
            _escalate(EXIT_CODE_ERROR)
            diagnostics.append(
                make_cli_diagnostic(
                    code="E643",
                    stage="fmt",
                    message=f'ไฟล์ "{label}" ยังไม่ตรงรูปแบบมาตรฐาน',
                    hint="รัน thc fmt --write เพื่อจัดรูปแบบไฟล์อัตโนมัติ",
                    file=label,
                    applicability="MaybeIncorrect",
                )
            )

        diff_str: str | None = None
        if diff_mode and res.changed:
            diff_str = "".join(
                difflib.unified_diff(
                    _lines_with_eol(raw_src),
                    _lines_with_eol(res.formatted),
                    fromfile=label,
                    tofile=f"{label} (formatted)",
                )
            )
            if not json_mode:
                stdout.write(diff_str)

        if not check_mode and not write_mode and not diff_mode and not json_mode:
            stdout.write(res.formatted)

        file_reports.append(
            {
                "file": label,
                "changed": res.changed,
                "written": written,
                "diff": diff_str,
            }
        )

    if json_mode:
        _emit_json(
            stdout,
            {
                "schema_version": "1.0",
                "command": "fmt",
                "ok": worst_exit == EXIT_OK,
                "exit_code": worst_exit,
                "check": check_mode,
                "write": write_mode,
                "max_width": max_width,
                "eol": eol_mode,
                "files": file_reports,
                "diagnostics": diagnostics,
            },
        )
    else:
        stdout.flush()
        stderr.flush()
    return worst_exit


__all__ = [
    "DEFAULT_MAX_WIDTH",
    "FormatResult",
    "canonical_ast",
    "cli_fmt",
    "detect_eol_kind",
    "extract_comments",
    "format_source",
]
