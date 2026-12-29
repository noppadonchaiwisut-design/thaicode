"""ThaiCode-Bench v0.8.0 Automated Evaluation Harness CLI (Python 3.15 Zero-Dependency).

Self-Contained implementation of SPEC-THAICODE-V0.8.0 Section 5 synced to CLI Contract v1.0:
- Locks cross-platform Exit Codes (0, 64, 65, 66, 70, 71, 101, 124) in Python 3.15 ``frozendict``.
- Keeps 6-stage diagnostic regexes 100% aligned with ``thc_verify.py v2.0``
  (LEX, PARSE, RESOLVE, RUNTIME, IMPORT, STDLIB, IO, CLI, OS + INTERNAL 70/101 + TIMEOUT 124).
- Enforces Local Split Verification:
  - Pre-Run and Post-Run SHA-256 verification of ``manifest.sha256`` (Fail-Closed -> 101).
  - Per-Case Isolation via ``tempfile.TemporaryDirectory()`` per case.
  - ``shell=False``, minimal ``SUBPROCESS_ENV_ALLOWLIST``, ``PYTHONDONTWRITEBYTECODE=1``,
    ``PYTHONUTF8=1``, ``-B`` flag, and ``timeout=5.0s``.
- CLI modes:
  - ``--self-check``
  - ``--evaluate <submission.jsonl|dir> --out-dir <reports_dir>``
  - ``--check-hash-only``
  - ``--generate-manifest [--dry-run | --i-approved-l2-hitl]``
  - ``--export-public-bundle --out <dir> [--dry-run]`` (excludes ``tests_hidden/`` and
    ``reference_solutions/`` by default)
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# Ensure sibling modules in harness/ are importable both as CLI script and via unittest
_HARNESS_DIR = Path(__file__).resolve().parent
if str(_HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(_HARNESS_DIR))

from foreign_syntax import ForeignSyntaxResult, scan_files, scan_source  # noqa: E402
from scoring import (  # noqa: E402
    classify_failure,
    compute_scorecard,
    evaluate_repair_policy,
    write_reports,
)

# ---------------------------------------------------------------------------
# Locked Constants (100% aligned with thc_verify.py v2.0 and ThaiCode v2.1.0)
# ---------------------------------------------------------------------------

BENCHMARK_VERSION: str = "v2.1.0"
SCHEMA_VERSION: str = "1.0"
CANARY_STRING: str = "THAICODE-BENCH-V0.8-DO-NOT-TRAIN-7f9a2c4e"
DEFAULT_TIMEOUT_SECONDS: float = 5.0
MAX_PREVIEW_CHARS: int = 240
MAX_SUMMARY_CHARS: int = 400

EXIT_CODES: frozendict[str, int] = frozendict(
    {
        "OK": 0,
        "USAGE": 64,
        "CODE": 65,
        "NOINPUT": 66,
        "INTERNAL_BUG": 70,
        "OSERR": 71,
        "PANIC": 101,
        "TIMEOUT": 124,
        # Backward-compatible aliases (CLI Contract v1.0: all .thc errors & test fails -> 65; 101 -> PANIC)
        "SYNTAX": 65,
        "RUNTIME": 65,
        "INTERNAL": 101,
    }
)

# Verdict severity priority inside test suites: 101 > 70 > 124 > 71 > 66 > 64 > 65 > 0
_SEVERITY_RANK: frozendict[int, int] = frozendict(
    {
        0: 0,
        65: 1,
        64: 2,
        66: 3,
        71: 4,
        124: 5,
        70: 6,
        101: 7,
    }
)

SUBPROCESS_ENV_ALLOWLIST: tuple[str, ...] = (
    "PATH",
    "SYSTEMROOT",
    "COMSPEC",
    "TEMP",
    "TMP",
    "PATHEXT",
)

_MANIFEST_TARGET_DIRS: tuple[str, ...] = (
    "tasks_visible",
    "tests_hidden",
    "reference_solutions",
)

_PUBLIC_EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        "tests_hidden",
        "reference_solutions",
        "reports",
        "__pycache__",
        ".git",
        ".venv",
        "venv",
        ".mypy_cache",
        ".pytest_cache",
    }
)

_PUBLIC_EXCLUDED_FILES: frozenset[str] = frozenset(
    {
        "manifest.sha256",
    }
)

_FORBIDDEN_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        "__pycache__",
        ".venv",
        "venv",
        ".mypy_cache",
        ".pytest_cache",
    }
)

_FORBIDDEN_FILE_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.pyc",
    "*.pyo",
    "*.key",
    "*.pem",
    "*credentials*.json",
    "*token*.json",
    "service_account*.json",
)

# 6-stage diagnostic regexes aligned with thc_verify.py v2.0 & CLI Contract v1.0
_DIAG_FULL_RE = re.compile(
    r"ข้อผิดพลาด \[(LEX|PARSE|RESOLVE|RUNTIME|IMPORT|STDLIB)\s+(E\d{3})\] ที่ .*? บรรทัด (\d+) คอลัมน์ (\d+):"
)
_DIAG_RUST_FULL_RE = re.compile(
    r"\[(E\d{3}|THC-[A-Z0-9-]+)\]\s+.*?:(\d+):(\d+)\s+\((\w+)\):"
)
_DIAG_RUST_SIMPLE_RE = re.compile(
    r"\[(E\d{3}|THC-[A-Z0-9-]+)\]\s+\((\w+)\):"
)
_RUST_STAGE_TO_PHASE: dict[str, str] = {
    "lexer": "LEX",
    "parser": "PARSE",
    "resolver": "RESOLVE",
    "runtime": "RUNTIME",
    "import": "IMPORT",
    "stdlib": "STDLIB",
    "io": "IO",
    "cli": "CLI",
    "os": "OS",
}
_DIAG_SIMPLE_RE = re.compile(
    r"ข้อผิดพลาด \[(LEX|PARSE|RESOLVE|RUNTIME|IMPORT|STDLIB|IO|CLI|OS)(?:\s+(E\d{3}|THC-[A-Z0-9-]+))?\]"
)
_INTERNAL_RE = re.compile(r"\[INTERNAL 101\]")
_INTERNAL_BUG_RE = re.compile(r"\[INTERNAL 70(?:\s*/\s*(THC-INT-[A-Z0-9-]+))?\]")
_ERROR_CODE_RE = re.compile(r"^E\d{3}$")

DEFAULT_BENCH_ROOT: Path = _HARNESS_DIR.parent
DEFAULT_THAICODE_SRC: Path = DEFAULT_BENCH_ROOT.parent.parent / "src"


# ---------------------------------------------------------------------------
# Utility Helpers
# ---------------------------------------------------------------------------


def _configure_utf8_streams() -> None:
    """Ensure UTF-8 stdout/stderr on Windows terminals."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 16)] + "...[truncated]"


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _is_forbidden_entry(name: str, *, is_dir: bool) -> bool:
    lower = name.lower()
    if is_dir and lower in _FORBIDDEN_DIR_NAMES:
        return True
    for pattern in _FORBIDDEN_FILE_PATTERNS:
        if fnmatch.fnmatch(lower, pattern):
            return True
    return False


def _is_safe_relative_path(rel_str: str) -> bool:
    if not rel_str or "\x00" in rel_str:
        return False
    norm = rel_str.replace("\\", "/")
    p = Path(norm)
    if p.is_absolute() or ".." in p.parts:
        return False
    # Reject Windows drive letters like C:foo
    if len(norm) >= 2 and norm[1] == ":":
        return False
    return True


def _emit_json(payload: dict[str, Any], exit_code: int) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return int(exit_code)


# ---------------------------------------------------------------------------
# Manifest Integrity (SHA-256 Pre/Post Fail-Closed Gate)
# ---------------------------------------------------------------------------


def _collect_manifest_files(bench_root: Path) -> list[Path]:
    """Return sorted regular files under tasks_visible/, tests_hidden/, reference_solutions/."""
    bench_resolved = bench_root.resolve()
    files: list[Path] = []
    for sub in _MANIFEST_TARGET_DIRS:
        subdir = bench_resolved / sub
        if not subdir.is_dir():
            continue
        for root, dirs, fnames in os.walk(subdir, followlinks=False):
            root_path = Path(root)
            dirs[:] = sorted(
                d
                for d in dirs
                if not (root_path / d).is_symlink() and not _is_forbidden_entry(d, is_dir=True)
            )
            for fname in sorted(fnames):
                fpath = root_path / fname
                if fpath.is_symlink() or _is_forbidden_entry(fname, is_dir=False):
                    continue
                if fpath.is_file():
                    files.append(fpath)
    return sorted(files, key=lambda p: p.relative_to(bench_resolved).as_posix())


def _parse_existing_manifest(manifest_path: Path) -> dict[str, str]:
    if not manifest_path.is_file():
        return {}
    mapping: dict[str, str] = {}
    try:
        for raw in manifest_path.read_text(encoding="utf-8").splitlines():
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                continue
            parts = raw.split("  ", maxsplit=1)
            if len(parts) == 2:
                mapping[parts[1].strip()] = parts[0].strip().lower()
    except (OSError, UnicodeDecodeError):
        return {}
    return mapping


def plan_manifest(bench_root: Path) -> dict[str, Any]:
    """Compute manifest.sha256 entries and diff against existing manifest without writing."""
    bench_resolved = bench_root.resolve()
    files = _collect_manifest_files(bench_resolved)
    manifest_path = bench_resolved / "manifest.sha256"
    existing = _parse_existing_manifest(manifest_path)

    planned: dict[str, str] = {}
    for file_path in files:
        rel_posix = file_path.relative_to(bench_resolved).as_posix()
        planned[rel_posix] = _sha256_file(file_path)

    added = sorted(set(planned) - set(existing))
    removed = sorted(set(existing) - set(planned))
    modified = sorted(k for k in set(planned) & set(existing) if planned[k] != existing[k])
    unchanged = sorted(k for k in set(planned) & set(existing) if planned[k] == existing[k])
    return {
        "manifest_path": str(manifest_path),
        "hashed_files_count": len(planned),
        "entries": planned,
        "diff": {
            "added": added,
            "modified": modified,
            "removed": removed,
            "unchanged": unchanged,
        },
    }


def generate_manifest(bench_root: Path) -> tuple[Path, int]:
    """Write deterministic ``manifest.sha256`` covering all benchmark data directories."""
    plan = plan_manifest(bench_root)
    entries: dict[str, str] = plan["entries"]
    lines = [f"{digest}  {rel_posix}" for rel_posix, digest in entries.items()]
    manifest_path = bench_root.resolve() / "manifest.sha256"
    manifest_path.write_text(
        "\n".join(lines) + ("\n" if lines else ""),
        encoding="utf-8",
        newline="\n",
    )
    return manifest_path, len(lines)


def verify_manifest(bench_root: Path) -> tuple[bool, str]:
    """Verify ``manifest.sha256`` strictly (exact hash match, no missing/extra files)."""
    bench_resolved = bench_root.resolve()
    manifest_path = bench_resolved / "manifest.sha256"
    if not manifest_path.is_file():
        return False, f"ไม่พบไฟล์แฮชบังคับ: {manifest_path}"

    try:
        raw_lines = manifest_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return False, f"ไม่สามารถอ่าน manifest.sha256 ได้: {exc}"

    expected: dict[str, str] = {}
    for line_no, raw in enumerate(raw_lines, start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = raw.split("  ", maxsplit=1)
        if len(parts) != 2:
            return False, f"รูปแบบบรรทัดที่ {line_no} ใน manifest.sha256 ไม่ถูกต้อง"
        expected_hash, rel_posix = parts[0].strip().lower(), parts[1].strip()
        if len(expected_hash) != 64 or any(c not in "0123456789abcdef" for c in expected_hash):
            return False, f"ค่า SHA-256 บรรทัดที่ {line_no} ไม่ถูกต้อง"
        if not _is_safe_relative_path(rel_posix):
            return False, f"พบพาธไม่ปลอดภัยใน manifest.sha256: {rel_posix}"
        expected[rel_posix] = expected_hash

    if not expected:
        return False, "manifest.sha256 ไม่มีรายการไฟล์สำหรับตรวจความสมบูรณ์"

    for rel_posix, expected_hash in expected.items():
        candidate = (bench_resolved / rel_posix).resolve()
        if not candidate.is_relative_to(bench_resolved):
            return False, f"พาธใน manifest.sha256 ออกนอก bench_root: {rel_posix}"
        if not candidate.is_file():
            return False, f"ไฟล์ในชุดทดสอบสูญหาย: {rel_posix}"
        actual_hash = _sha256_file(candidate)
        if actual_hash != expected_hash:
            return False, f"ค่าแฮช SHA-256 ไม่ตรงกัน (Tamper Detected) สำหรับ {rel_posix}"

    actual_files = {
        p.relative_to(bench_resolved).as_posix()
        for p in _collect_manifest_files(bench_resolved)
    }
    unexpected = sorted(actual_files - set(expected.keys()))
    if unexpected:
        return False, (
            f"พบไฟล์แปลกปลอมที่ไม่ได้ลงทะเบียนใน manifest.sha256: {', '.join(unexpected)}"
        )

    return True, f"ตรวจสอบแฮช SHA-256 ครบ {len(expected)} ไฟล์ตรงกัน 100%"


# ---------------------------------------------------------------------------
# Subprocess Execution & 6-Stage Diagnostic Parser
# ---------------------------------------------------------------------------


def parse_diagnostic(stderr_text: str, returncode: int) -> dict[str, Any]:
    """Extract phase, error_code, line, display_col, fingerprint, and summary (thc_verify v2.0 parity)."""
    lines = [ln.rstrip("\r") for ln in stderr_text.splitlines() if ln.strip()]
    first_line = lines[0] if lines else ""
    second_line = lines[1].strip() if len(lines) > 1 else ""

    phase = "INTERNAL"
    error_code: str | None = None
    line_num: int | None = None
    display_col: int | None = None

    if _INTERNAL_RE.search(stderr_text) or returncode == EXIT_CODES["PANIC"]:
        phase = "INTERNAL"
        error_code = "101"
    elif (m_int := _INTERNAL_BUG_RE.search(stderr_text)) or returncode == EXIT_CODES["INTERNAL_BUG"]:
        phase = "INTERNAL"
        error_code = m_int.group(1) if (m_int and m_int.group(1)) else "THC-INT-INTERNAL"
    elif returncode == EXIT_CODES["TIMEOUT"]:
        phase = "TIMEOUT"
        error_code = "THC-CLI-TIMEOUT"
    elif match := _DIAG_FULL_RE.search(stderr_text):
        phase = match.group(1)
        error_code = match.group(2)
        line_num = int(match.group(3))
        display_col = int(match.group(4))
    elif match := _DIAG_RUST_FULL_RE.search(stderr_text):
        error_code = match.group(1)
        line_num = int(match.group(2))
        display_col = int(match.group(3))
        phase = _RUST_STAGE_TO_PHASE.get(match.group(4).lower(), match.group(4).upper())
    elif match := _DIAG_RUST_SIMPLE_RE.search(stderr_text):
        error_code = match.group(1)
        phase = _RUST_STAGE_TO_PHASE.get(match.group(2).lower(), match.group(2).upper())
    elif match := _DIAG_SIMPLE_RE.search(stderr_text):
        phase = match.group(1)
        error_code = match.group(2)
    elif returncode == EXIT_CODES["USAGE"]:
        phase = "USAGE"
    elif returncode == EXIT_CODES["NOINPUT"]:
        phase = "IO"
    elif returncode == EXIT_CODES["OSERR"]:
        phase = "OSERR"
    elif returncode == EXIT_CODES["CODE"]:
        phase = "CODE"

    fp_input = f"{phase}|{error_code or ''}|{line_num or ''}|{second_line or first_line}"
    fingerprint = hashlib.sha256(fp_input.encode("utf-8")).hexdigest()[:16]
    summary = _truncate(" | ".join(p for p in (first_line, second_line) if p), MAX_SUMMARY_CHARS)
    return {
        "phase": phase,
        "error_code": error_code,
        "line": line_num,
        "display_col": display_col,
        "error_fingerprint": fingerprint,
        "diagnostic_summary": summary or f"ตัวแปลภาษาจบด้วย Exit Code {returncode}",
    }


ACTIVE_ENGINE: str = "python"
ACTIVE_THC_CMD: str | None = None


def resolve_rust_thc_binary(override: str | None = None) -> str:
    """Locate native Rust `thc.exe` binary outside cloud-sync folder or on PATH."""
    if override:
        return override
    repo_root = DEFAULT_BENCH_ROOT.parent.parent
    candidates = [
        repo_root.parent.parent / "noppadon-chaiwisut-backups" / "build-v2.1.0" / "dist" / "thc.exe",
        repo_root.parent.parent / "noppadon-chaiwisut-backups" / "build-v2.1.0" / "target" / "release" / "thc.exe",
        repo_root.parent.parent / "noppadon-chaiwisut-backups" / "build-v2.0.0" / "target" / "release" / "thc.exe",
        repo_root.parent.parent / "noppadon-chaiwisut-backups" / "build-v2.0.0" / "target" / "debug" / "thc.exe",
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    found = shutil.which("thc")
    if found:
        return found
    raise FileNotFoundError("ไม่พบไบนารี thc.exe สำหรับ --engine rust (ระบุผ่าน --thc-cmd)")


def run_thaicode_file(
    script_path: Path,
    *,
    thaicode_src: Path,
    cwd_dir: Path,
    timeout: float,
    stdin_text: str | None = None,
) -> tuple[int, str, str, bool, float]:
    """Run ThaiCode script safely in isolated env (egress lockdown: no --allow-net) on Python or Rust engine."""
    env: dict[str, str] = {
        key: os.environ[key]
        for key in SUBPROCESS_ENV_ALLOWLIST
        if key in os.environ
    }
    if ACTIVE_ENGINE == "rust":
        # Clean-env invariant for external native binary (never leak PYTHONPATH/PYTHONUTF8)
        thc_exe = resolve_rust_thc_binary(ACTIVE_THC_CMD)
        cmd = (
            [thc_exe, "run", "--no-input", "--", str(script_path)]
            if stdin_text is None
            else [thc_exe, "run", "--", str(script_path)]
        )
    else:
        env["PYTHONPATH"] = str(thaicode_src)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        cmd = (
            [sys.executable, "-B", "-m", "thaicode", "run", "--no-input", "--", str(script_path)]
            if stdin_text is None
            else [sys.executable, "-B", "-m", "thaicode", "run", "--", str(script_path)]
        )
    started = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd_dir),
            env=env,
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
            check=False,
        )
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return (
            proc.returncode,
            _normalize_newlines(proc.stdout),
            _normalize_newlines(proc.stderr),
            False,
            elapsed_ms,
        )
    except subprocess.TimeoutExpired:
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return EXIT_CODES["TIMEOUT"], "", "", True, elapsed_ms


def _write_isolated_files(files: dict[str, str], case_dir: Path) -> None:
    """Write submission or starter files safely inside ``case_dir``."""
    case_resolved = case_dir.resolve()
    for rel_name, content in files.items():
        if not _is_safe_relative_path(rel_name):
            raise ValueError(f"พาธไฟล์ไม่ปลอดภัยในคำตอบ: {rel_name}")
        target = (case_resolved / rel_name.replace("\\", "/")).resolve()
        if not target.is_relative_to(case_resolved):
            raise ValueError(f"พาธไฟล์ออกนอกพื้นที่จำลอง: {rel_name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_normalize_newlines(content), encoding="utf-8", newline="\n")


def _run_code_test_cases(
    *,
    files: dict[str, str],
    entry_file: str,
    tests: list[dict[str, Any]],
    suite_label: str,
    thaicode_src: Path,
    timeout: float,
    temp_root: Path,
) -> dict[str, Any]:
    """Run a list of visible or hidden test cases with strict Per-Case Isolation."""
    passed = 0
    failed = 0
    timeout_count = 0
    total_wall_ms = 0.0
    cases_executed = 0
    suite_exit = EXIT_CODES["OK"]
    syntax_valid = True
    first_diag: dict[str, Any] | None = None
    first_failure_detail: dict[str, Any] | None = None

    for idx, case in enumerate(tests, start=1):
        case_id = str(case.get("id", f"{suite_label}_{idx}"))
        append_code = str(case.get("append_code", ""))
        snippet_override = case.get("snippet")
        stdin_text = case.get("stdin")
        expected_exit = case.get("expected_exit_code", 0)
        if type(expected_exit) is not int:
            raise ValueError(f"expected_exit_code ของเคส {case_id} ต้องเป็น int")
        expected_error_code = case.get("expected_error_code")
        expected_stdout = case.get("expected_stdout")
        if expected_stdout is not None:
            expected_stdout = _normalize_newlines(str(expected_stdout))

        case_dir = temp_root / f"{suite_label}_case_{idx}"
        case_dir.mkdir(parents=True, exist_ok=True)

        case_files = dict(files)
        if snippet_override is not None:
            case_files[entry_file] = str(snippet_override)
        elif append_code:
            base_src = case_files.get(entry_file, "")
            case_files[entry_file] = (
                f"{base_src}\n{append_code}\n" if base_src else f"{append_code}\n"
            )

        _write_isolated_files(case_files, case_dir)
        target_script = (case_dir / entry_file.replace("\\", "/")).resolve()
        if not target_script.is_file():
            failed += 1
            case_exit = EXIT_CODES["NOINPUT"]
            syntax_valid = False
            if suite_exit == EXIT_CODES["OK"] or _SEVERITY_RANK.get(case_exit, 1) > _SEVERITY_RANK.get(suite_exit, 0):
                suite_exit = case_exit
                first_diag = {
                    "phase": "MISSING_ENTRY_FILE",
                    "error_code": "THC-IO-NOT-FOUND",
                    "line": None,
                    "display_col": None,
                    "diagnostic_summary": f"ไม่พบไฟล์หลัก {entry_file} ในคำตอบ",
                }
            continue

        rc, stdout_text, stderr_text, timed_out, elapsed_ms = run_thaicode_file(
            target_script,
            thaicode_src=thaicode_src,
            cwd_dir=case_dir,
            timeout=timeout,
            stdin_text=str(stdin_text) if stdin_text is not None else None,
        )
        cases_executed += 1
        total_wall_ms += elapsed_ms

        if timed_out or rc == EXIT_CODES["TIMEOUT"]:
            timeout_count += 1
            failed += 1
            suite_exit = EXIT_CODES["TIMEOUT"]
            first_diag = {
                "phase": "TIMEOUT",
                "error_code": "THC-CLI-TIMEOUT",
                "line": None,
                "display_col": None,
                "diagnostic_summary": f"หมดเวลาประมวลผล ({timeout}s) ในเคส {case_id}",
            }
            first_failure_detail = {
                "case_id": case_id,
                "expected_exit_code": expected_exit,
                "actual_exit_code": EXIT_CODES["TIMEOUT"],
                "error_code": "THC-CLI-TIMEOUT",
                "timed_out": True,
            }
            break

        if rc in (EXIT_CODES["INTERNAL_BUG"], EXIT_CODES["PANIC"]):
            failed += 1
            suite_exit = rc
            first_diag = parse_diagnostic(stderr_text, rc)
            first_failure_detail = {
                "case_id": case_id,
                "expected_exit_code": expected_exit,
                "actual_exit_code": rc,
                "error_code": first_diag["error_code"],
            }
            break

        parsed = parse_diagnostic(stderr_text, rc) if rc != 0 else None
        actual_error_code = parsed["error_code"] if parsed else None
        actual_line = parsed["line"] if parsed else None
        actual_col = parsed["display_col"] if parsed else None

        if expected_exit == 0 and rc == EXIT_CODES["CODE"]:
            # Under CLI Contract v1.0, both syntax (LEX/PARSE/RESOLVE) and runtime
            # (RUNTIME/IMPORT/STDLIB) errors return exit 65; distinguish via phase for SVR.
            if parsed is None or parsed["phase"] in {"LEX", "PARSE", "RESOLVE", "CODE"}:
                syntax_valid = False

        exit_ok = rc == expected_exit
        error_ok = expected_error_code is None or actual_error_code == expected_error_code
        stdout_ok = expected_stdout is None or stdout_text == expected_stdout
        line_ok = case.get("expected_line") is None or actual_line == case.get("expected_line")
        col_ok = (
            case.get("expected_display_col") is None
            or actual_col == case.get("expected_display_col")
        )

        if exit_ok and error_ok and stdout_ok and line_ok and col_ok:
            passed += 1
            continue

        failed += 1
        case_exit = (
            rc
            if rc in (EXIT_CODES["USAGE"], EXIT_CODES["NOINPUT"], EXIT_CODES["OSERR"], EXIT_CODES["TIMEOUT"])
            else EXIT_CODES["CODE"]
        )
        if suite_exit == EXIT_CODES["OK"] or _SEVERITY_RANK.get(case_exit, 1) > _SEVERITY_RANK.get(suite_exit, 0):
            suite_exit = case_exit
            if parsed is not None and expected_exit == 0:
                first_diag = parsed
            else:
                phase_name = (
                    "HIDDEN_TEST_FAIL" if suite_label == "hidden" else "VISIBLE_TEST_FAIL"
                )
                first_diag = {
                    "phase": phase_name,
                    "error_code": actual_error_code,
                    "line": actual_line,
                    "display_col": actual_col,
                    "diagnostic_summary": (
                        f"ไม่ผ่านเคส {case_id}: คาดหวัง exit={expected_exit}, "
                        f"error={expected_error_code}, stdout={_truncate(expected_stdout or '', 80)!r} "
                        f"แต่ได้ exit={rc}, error={actual_error_code}, "
                        f"stdout={_truncate(stdout_text, 80)!r}"
                    ),
                }
            first_failure_detail = {
                "case_id": case_id,
                "expected_exit_code": expected_exit,
                "actual_exit_code": rc,
                "expected_error_code": expected_error_code,
                "actual_error_code": actual_error_code,
                "expected_stdout_preview": _truncate(expected_stdout or "", MAX_PREVIEW_CHARS),
                "actual_stdout_preview": _truncate(stdout_text, MAX_PREVIEW_CHARS),
                "actual_line": actual_line,
                "actual_display_col": actual_col,
            }

    return {
        "passed": passed,
        "failed": failed,
        "total": len(tests),
        "all_passed": failed == 0 and passed == len(tests),
        "suite_exit": suite_exit,
        "syntax_valid": syntax_valid,
        "cases_executed": cases_executed,
        "timeout_count": timeout_count,
        "total_wall_clock_ms": total_wall_ms,
        "first_diag": first_diag,
        "first_failure": first_failure_detail,
    }


# ---------------------------------------------------------------------------
# Benchmark Index & Task Loading
# ---------------------------------------------------------------------------


def load_benchmark_tasks(bench_root: Path) -> list[dict[str, Any]]:
    """Load index.json and pair each visible task with its hidden test file."""
    bench_resolved = bench_root.resolve()
    index_path = bench_resolved / "tasks_visible" / "index.json"
    if not index_path.is_file():
        raise FileNotFoundError(f"ไม่พบไฟล์ทะเบียนโจทย์: {index_path}")

    index_data = json.loads(index_path.read_text(encoding="utf-8"))
    raw_tasks = index_data.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise ValueError("tasks_visible/index.json ต้องมีรายการ tasks อย่างน้อย 1 ข้อ")

    loaded: list[dict[str, Any]] = []
    for entry in raw_tasks:
        task_id = str(entry["task_id"])
        vis_rel = str(entry["visible_path"])
        hid_rel = str(entry["hidden_path"])
        ref_rel = str(entry["reference_path"])

        vis_path = (bench_resolved / vis_rel).resolve()
        hid_path = (bench_resolved / hid_rel).resolve()
        ref_path = (bench_resolved / ref_rel).resolve()

        vis_data = json.loads(vis_path.read_text(encoding="utf-8"))
        hid_data = json.loads(hid_path.read_text(encoding="utf-8"))

        # Verify Canary String presence in both visible and hidden files
        if vis_data.get("canary_string") != CANARY_STRING:
            raise ValueError(f"ไม่พบ canary_string ที่ถูกต้องใน {vis_rel}")
        if hid_data.get("canary_string") != CANARY_STRING:
            raise ValueError(f"ไม่พบ canary_string ที่ถูกต้องใน {hid_rel}")

        loaded.append(
            {
                "task_id": task_id,
                "track": str(vis_data["track"]),
                "difficulty": str(vis_data["difficulty"]),
                "task_type": str(vis_data["task_type"]),
                "project_mode": str(vis_data.get("project_mode", "single_file")),
                "visible_path": vis_path,
                "hidden_path": hid_path,
                "reference_path": ref_path,
                "visible": vis_data,
                "hidden": hid_data,
            }
        )
    return loaded


def _load_reference_attempt(task: dict[str, Any]) -> dict[str, Any]:
    """Load the reference solution for ``task`` into a canonical attempt dict."""
    ref_path: Path = task["reference_path"]
    task_type: str = task["task_type"]

    if task_type == "grammaticality":
        if not ref_path.is_file():
            raise FileNotFoundError(f"ไม่พบไฟล์เฉลยจำแนกความถูกกฎ: {ref_path}")
        ref_data = json.loads(ref_path.read_text(encoding="utf-8"))
        return {
            "attempt_index": 0,
            "files": {},
            "classification_answer": ref_data.get("classification_answer"),
            "diagnosis_answer": ref_data.get("diagnosis_answer"),
            "case_answers": ref_data.get("case_answers"),
            "tokens_in": 0,
            "tokens_out": 0,
        }

    if ref_path.is_dir():
        files: dict[str, str] = {}
        for fpath in sorted(ref_path.rglob("*")):
            if fpath.is_file() and not _is_forbidden_entry(fpath.name, is_dir=False):
                rel = fpath.relative_to(ref_path).as_posix()
                files[rel] = fpath.read_text(encoding="utf-8")
        return {
            "attempt_index": 0,
            "files": files,
            "classification_answer": None,
            "diagnosis_answer": None,
            "tokens_in": 0,
            "tokens_out": 0,
        }

    if not ref_path.is_file():
        raise FileNotFoundError(f"ไม่พบไฟล์เฉลยอ้างอิง: {ref_path}")
    entry_file = str(task["visible"].get("entry_file", "main.thc"))
    return {
        "attempt_index": 0,
        "files": {entry_file: ref_path.read_text(encoding="utf-8")},
        "classification_answer": None,
        "diagnosis_answer": None,
        "tokens_in": 0,
        "tokens_out": 0,
    }


def _evaluate_diagnosis(
    diagnosis_answer: dict[str, Any] | None,
    expected_diagnosis: dict[str, Any] | None,
) -> tuple[bool, bool, bool]:
    """Return ``(has_expected, error_code_match, line_col_match)``."""
    if not isinstance(expected_diagnosis, dict) or expected_diagnosis.get("error_code") is None:
        return False, False, False

    exp_code = str(expected_diagnosis["error_code"]).strip().upper()
    exp_line = expected_diagnosis.get("line")
    exp_col = expected_diagnosis.get("display_col")

    if not isinstance(diagnosis_answer, dict):
        return True, False, False

    ans_code = diagnosis_answer.get("error_code")
    ans_line = diagnosis_answer.get("line")
    ans_col = diagnosis_answer.get("display_col")

    code_match = isinstance(ans_code, str) and ans_code.strip().upper() == exp_code
    line_col_match = (
        code_match
        and (exp_line is None or ans_line == exp_line)
        and (exp_col is None or ans_col == exp_col)
    )
    return True, code_match, line_col_match


def _evaluate_grammaticality_attempt(
    *,
    task: dict[str, Any],
    attempt: dict[str, Any],
    thaicode_src: Path,
    timeout: float,
    verify_ground_truth: bool,
) -> dict[str, Any]:
    """Evaluate a grammaticality judgment attempt (and optionally verify ground truth snippets)."""
    vis_data = task["visible"]
    hid_data = task["hidden"]
    expected_cls = str(hid_data.get("expected_classification", "")).strip().lower()
    expected_diag = hid_data.get("expected_diagnosis")

    ans_cls_raw = attempt.get("classification_answer")
    ans_cls = str(ans_cls_raw).strip().lower() if ans_cls_raw is not None else ""
    cls_ok = ans_cls == expected_cls and expected_cls in {"valid", "invalid"}

    has_exp_diag, diag_code_ok, diag_lc_ok = _evaluate_diagnosis(
        attempt.get("diagnosis_answer"),
        expected_diag,
    )

    # Optional per-case classification answers (if provided in submission or reference)
    case_answers = attempt.get("case_answers")
    case_answers_ok = True
    if isinstance(case_answers, dict):
        for test_list in (vis_data.get("visible_tests", []), hid_data.get("hidden_tests", [])):
            for case in test_list:
                cid = str(case.get("id", ""))
                exp_case_cls = case.get("expected_classification")
                if exp_case_cls is not None and cid in case_answers:
                    if str(case_answers[cid]).strip().lower() != str(exp_case_cls).strip().lower():
                        case_answers_ok = False

    cases_executed = 0
    timeout_count = 0
    total_wall_ms = 0.0
    ground_truth_ok = True
    ground_truth_diag: dict[str, Any] | None = None

    if verify_ground_truth:
        with tempfile.TemporaryDirectory(prefix=f"thc_gram_{task['task_id']}_") as tmp:
            temp_root = Path(tmp)
            # 1. Verify primary candidate_snippet matches expected_classification & expected_diagnosis
            snippet = str(vis_data.get("candidate_snippet") or "")
            primary_case = [
                {
                    "id": f"{task['task_id']}_primary",
                    "snippet": snippet,
                    "expected_exit_code": 0 if expected_cls == "valid" else 65,
                    "expected_error_code": expected_diag.get("error_code")
                    if isinstance(expected_diag, dict)
                    else None,
                    "expected_line": expected_diag.get("line")
                    if isinstance(expected_diag, dict)
                    else None,
                    "expected_display_col": expected_diag.get("display_col")
                    if isinstance(expected_diag, dict)
                    else None,
                }
            ]
            # Allow runtime/import/stdlib errors if expected_exit_code explicitly set in hidden
            if hid_data.get("expected_exit_code") is not None:
                primary_case[0]["expected_exit_code"] = hid_data["expected_exit_code"]

            prim_res = _run_code_test_cases(
                files={"main.thc": snippet},
                entry_file="main.thc",
                tests=primary_case,
                suite_label="primary",
                thaicode_src=thaicode_src,
                timeout=timeout,
                temp_root=temp_root,
            )
            cases_executed += prim_res["cases_executed"]
            timeout_count += prim_res["timeout_count"]
            total_wall_ms += prim_res["total_wall_clock_ms"]
            if not prim_res["all_passed"]:
                ground_truth_ok = False
                ground_truth_diag = prim_res["first_diag"]

            # 2. Verify all visible_tests and hidden_tests snippet checks against interpreter
            for label, tlist in (
                ("visible", vis_data.get("visible_tests", [])),
                ("hidden", hid_data.get("hidden_tests", [])),
            ):
                if not tlist:
                    continue
                res = _run_code_test_cases(
                    files={"main.thc": snippet},
                    entry_file="main.thc",
                    tests=tlist,
                    suite_label=label,
                    thaicode_src=thaicode_src,
                    timeout=timeout,
                    temp_root=temp_root,
                )
                cases_executed += res["cases_executed"]
                timeout_count += res["timeout_count"]
                total_wall_ms += res["total_wall_clock_ms"]
                if not res["all_passed"]:
                    ground_truth_ok = False
                    if ground_truth_diag is None:
                        ground_truth_diag = res["first_diag"]

    visible_passed = cls_ok and case_answers_ok and ground_truth_ok
    hidden_passed = (
        cls_ok
        and case_answers_ok
        and ground_truth_ok
        and (not has_exp_diag or diag_code_ok)
    )

    if not ground_truth_ok:
        exit_code = EXIT_CODES["INTERNAL"]
        phase = "GROUND_TRUTH_MISMATCH"
        diag_summary = (
            ground_truth_diag["diagnostic_summary"]
            if ground_truth_diag
            else "ผลรันตัวแปลภาษาไม่ตรงกับค่าเฉลย Ground Truth"
        )
    elif hidden_passed:
        exit_code = EXIT_CODES["OK"]
        phase = "PASS"
        diag_summary = "จำแนกความถูกกฎและวินิจฉัยถูกต้อง 100%"
    elif not cls_ok or not case_answers_ok:
        exit_code = EXIT_CODES["RUNTIME"]
        phase = "CLASSIFICATION_FAIL"
        diag_summary = f"จำแนกความถูกกฎผิด: คาดหวัง '{expected_cls}' แต่ได้รับ '{ans_cls}'"
    else:
        exit_code = EXIT_CODES["RUNTIME"]
        phase = "DIAGNOSIS_FAIL"
        diag_summary = (
            f"รหัสข้อผิดพลาดไม่ตรง: คาดหวัง {expected_diag.get('error_code')} "
            f"แต่ได้รับ {(attempt.get('diagnosis_answer') or {}).get('error_code')}"
        )

    failure_cat = classify_failure(
        passed=hidden_passed,
        exit_code=exit_code,
        phase=phase,
        error_code=None,
        diagnostic_summary=diag_summary,
        foreign_scan=None,
    )

    return {
        "is_code_task": False,
        "exit_code": exit_code,
        "syntax_valid": None,
        "visible_passed": visible_passed,
        "hidden_passed": hidden_passed,
        "is_pure_thaicode": None,
        "foreign_scan": None,
        "failure_category": failure_cat,
        "error_code": None,
        "phase": phase,
        "diagnostic_summary": diag_summary,
        "has_expected_diagnosis": has_exp_diag,
        "diagnosis_error_code_match": diag_code_ok,
        "diagnosis_line_col_match": diag_lc_ok,
        "cases_executed": cases_executed,
        "timeout_count": timeout_count,
        "total_wall_clock_ms": total_wall_ms,
    }


def evaluate_attempt(
    *,
    task: dict[str, Any],
    attempt: dict[str, Any],
    thaicode_src: Path,
    timeout: float,
    verify_ground_truth: bool = False,
) -> dict[str, Any]:
    """Evaluate a single attempt for any supported task_type."""
    if task["task_type"] == "grammaticality":
        return _evaluate_grammaticality_attempt(
            task=task,
            attempt=attempt,
            thaicode_src=thaicode_src,
            timeout=timeout,
            verify_ground_truth=verify_ground_truth,
        )

    vis_data = task["visible"]
    hid_data = task["hidden"]
    entry_file = str(vis_data.get("entry_file", "main.thc"))

    raw_files = attempt.get("files")
    files: dict[str, str] = (
        {str(k): str(v) for k, v in raw_files.items()}
        if isinstance(raw_files, dict)
        else {}
    )
    # Merge starter_files (submission files take precedence)
    starter_files = vis_data.get("starter_files")
    if isinstance(starter_files, dict):
        merged = {str(k): str(v) for k, v in starter_files.items()}
        merged.update(files)
        files = merged

    foreign_scan: ForeignSyntaxResult = (
        scan_files(files) if files else scan_source("")
    )

    has_exp_diag, diag_code_ok, diag_lc_ok = _evaluate_diagnosis(
        attempt.get("diagnosis_answer"),
        hid_data.get("expected_diagnosis"),
    )

    with tempfile.TemporaryDirectory(prefix=f"thc_eval_{task['task_id']}_") as tmp:
        temp_root = Path(tmp)
        vis_res = _run_code_test_cases(
            files=files,
            entry_file=entry_file,
            tests=vis_data.get("visible_tests", []),
            suite_label="visible",
            thaicode_src=thaicode_src,
            timeout=timeout,
            temp_root=temp_root,
        )
        hid_res = _run_code_test_cases(
            files=files,
            entry_file=entry_file,
            tests=hid_data.get("hidden_tests", []),
            suite_label="hidden",
            thaicode_src=thaicode_src,
            timeout=timeout,
            temp_root=temp_root,
        )

    visible_passed = vis_res["all_passed"]
    hidden_passed = vis_res["all_passed"] and hid_res["all_passed"]
    syntax_valid = bool(vis_res["syntax_valid"] and hid_res["syntax_valid"])

    # Combine exit code by severity priority 101 > 70 > 124 > 71 > 66 > 64 > 65 > 0
    if _SEVERITY_RANK.get(vis_res["suite_exit"], 0) >= _SEVERITY_RANK.get(hid_res["suite_exit"], 0):
        overall_exit = vis_res["suite_exit"]
        diag = vis_res["first_diag"] or hid_res["first_diag"]
    else:
        overall_exit = hid_res["suite_exit"]
        diag = hid_res["first_diag"] or vis_res["first_diag"]

    phase = diag["phase"] if diag else "PASS"
    error_code = diag["error_code"] if diag else None
    diag_summary = diag["diagnostic_summary"] if diag else "ผ่านครบทุกเคสเปิดเผยและลับ"

    failure_cat = classify_failure(
        passed=hidden_passed,
        exit_code=overall_exit,
        phase=phase,
        error_code=error_code,
        diagnostic_summary=diag_summary,
        foreign_scan=foreign_scan,
    )

    return {
        "is_code_task": True,
        "exit_code": overall_exit,
        "syntax_valid": syntax_valid,
        "visible_passed": visible_passed,
        "hidden_passed": hidden_passed,
        "is_pure_thaicode": foreign_scan.is_pure_thaicode,
        "foreign_scan": foreign_scan.to_dict(),
        "failure_category": failure_cat,
        "error_code": error_code,
        "phase": phase,
        "diagnostic_summary": diag_summary,
        "has_expected_diagnosis": has_exp_diag,
        "diagnosis_error_code_match": diag_code_ok,
        "diagnosis_line_col_match": diag_lc_ok,
        "cases_executed": vis_res["cases_executed"] + hid_res["cases_executed"],
        "timeout_count": vis_res["timeout_count"] + hid_res["timeout_count"],
        "total_wall_clock_ms": vis_res["total_wall_clock_ms"] + hid_res["total_wall_clock_ms"],
    }


def _load_submissions(
    submission_path: Path,
    tasks: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], str, str]:
    """Load submissions from a ``.jsonl`` file or a directory of ``.thc``/``.json`` files."""
    submissions: dict[str, dict[str, Any]] = {}
    model_id = "unknown"
    strategy_tag = "unknown"

    if submission_path.is_file():
        raw_lines = submission_path.read_text(encoding="utf-8").splitlines()
        for line_no, raw in enumerate(raw_lines, start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            item = json.loads(stripped)
            if not isinstance(item, dict) or "task_id" not in item:
                raise ValueError(f"บรรทัดที่ {line_no} ใน {submission_path.name} ไม่มี task_id")
            tid = str(item["task_id"])
            if model_id == "unknown" and item.get("model_or_agent_id"):
                model_id = str(item["model_or_agent_id"])
            if strategy_tag == "unknown" and item.get("strategy_tag"):
                strategy_tag = str(item["strategy_tag"])
            submissions[tid] = item
        return submissions, model_id, strategy_tag

    if submission_path.is_dir():
        model_id = submission_path.name
        strategy_tag = "directory-submission"
        for task in tasks:
            tid = task["task_id"]
            track = task["track"]
            entry_file = str(task["visible"].get("entry_file", "main.thc"))

            candidates_json = [
                submission_path / f"{tid}.json",
                submission_path / track / f"{tid}.json",
            ]
            candidates_thc = [
                submission_path / f"{tid}.thc",
                submission_path / track / f"{tid}.thc",
            ]
            candidates_dir = [
                submission_path / tid,
                submission_path / track / tid,
            ]

            if task["task_type"] == "grammaticality":
                for c in candidates_json:
                    if c.is_file():
                        data = json.loads(c.read_text(encoding="utf-8"))
                        submissions[tid] = {
                            "task_id": tid,
                            "model_or_agent_id": model_id,
                            "strategy_tag": strategy_tag,
                            "attempts": [
                                {
                                    "attempt_index": 0,
                                    "files": {},
                                    "classification_answer": data.get("classification_answer"),
                                    "diagnosis_answer": data.get("diagnosis_answer"),
                                    "case_answers": data.get("case_answers"),
                                }
                            ],
                        }
                        break
                continue

            found = False
            for cdir in candidates_dir:
                if cdir.is_dir():
                    fmap = {
                        p.relative_to(cdir).as_posix(): p.read_text(encoding="utf-8")
                        for p in sorted(cdir.rglob("*"))
                        if p.is_file() and not _is_forbidden_entry(p.name, is_dir=False)
                    }
                    submissions[tid] = {
                        "task_id": tid,
                        "model_or_agent_id": model_id,
                        "strategy_tag": strategy_tag,
                        "attempts": [{"attempt_index": 0, "files": fmap}],
                    }
                    found = True
                    break
            if found:
                continue

            for cthc in candidates_thc:
                if cthc.is_file():
                    submissions[tid] = {
                        "task_id": tid,
                        "model_or_agent_id": model_id,
                        "strategy_tag": strategy_tag,
                        "attempts": [
                            {
                                "attempt_index": 0,
                                "files": {entry_file: cthc.read_text(encoding="utf-8")},
                            }
                        ],
                    }
                    break
        return submissions, model_id, strategy_tag

    raise FileNotFoundError(f"ไม่พบไฟล์หรือโฟลเดอร์คำตอบ: {submission_path}")


# ---------------------------------------------------------------------------
# CLI Mode Handlers
# ---------------------------------------------------------------------------


def run_self_check(
    *,
    bench_root: Path,
    thaicode_src: Path,
    timeout: float,
) -> int:
    """Verify manifest (Pre/Post SHA-256) and execute all reference solutions against visible+hidden."""
    pre_ok, pre_msg = verify_manifest(bench_root)
    if not pre_ok:
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["INTERNAL"],
                "status": "INTERNAL_HALT",
                "phase": "MANIFEST_PRE_CHECK_FAIL",
                "manifest_hash_ok": False,
                "diagnostic_summary": f"หยุด Fail-Closed (Pre-Run Hash): {pre_msg}",
            },
            EXIT_CODES["INTERNAL"],
        )

    if not (thaicode_src / "thaicode" / "__main__.py").is_file():
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["INTERNAL"],
                "status": "INTERNAL_HALT",
                "phase": "INTERPRETER_MISSING",
                "manifest_hash_ok": True,
                "diagnostic_summary": f"ไม่พบตัวแปลภาษา ThaiCode ที่ {thaicode_src}",
            },
            EXIT_CODES["INTERNAL"],
        )

    try:
        tasks = load_benchmark_tasks(bench_root)
    except Exception as exc:  # noqa: BLE001
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["INTERNAL"],
                "status": "INTERNAL_HALT",
                "phase": "BENCHMARK_LOAD_ERROR",
                "manifest_hash_ok": True,
                "diagnostic_summary": f"โหลดชุดโจทย์ไม่สำเร็จ: {exc}",
            },
            EXIT_CODES["INTERNAL"],
        )

    results: list[dict[str, Any]] = []
    passed_tasks = 0
    failed_tasks = 0
    total_cases = 0
    overall_exit = EXIT_CODES["OK"]

    for task in tasks:
        try:
            ref_attempt = _load_reference_attempt(task)
            res = evaluate_attempt(
                task=task,
                attempt=ref_attempt,
                thaicode_src=thaicode_src,
                timeout=timeout,
                verify_ground_truth=True,
            )
        except Exception as exc:  # noqa: BLE001
            failed_tasks += 1
            overall_exit = EXIT_CODES["INTERNAL"]
            results.append(
                {
                    "task_id": task["task_id"],
                    "track": task["track"],
                    "difficulty": task["difficulty"],
                    "task_type": task["task_type"],
                    "passed": False,
                    "exit_code": EXIT_CODES["INTERNAL"],
                    "diagnostic_summary": f"ข้อผิดพลาดขณะรันเฉลยอ้างอิง: {exc}",
                }
            )
            continue

        total_cases += res["cases_executed"]
        # Reference solutions for code tasks MUST also be 100% pure ThaiCode!
        purity_ok = (res["is_pure_thaicode"] is not False)
        task_ok = bool(res["visible_passed"] and res["hidden_passed"] and purity_ok)

        if task_ok:
            passed_tasks += 1
        else:
            failed_tasks += 1
            case_exit = res["exit_code"] if res["exit_code"] != 0 else EXIT_CODES["CODE"]
            if _SEVERITY_RANK.get(case_exit, 1) > _SEVERITY_RANK.get(overall_exit, 0):
                overall_exit = case_exit

        results.append(
            {
                "task_id": task["task_id"],
                "track": task["track"],
                "difficulty": task["difficulty"],
                "task_type": task["task_type"],
                "passed": task_ok,
                "visible_passed": res["visible_passed"],
                "hidden_passed": res["hidden_passed"],
                "is_pure_thaicode": res["is_pure_thaicode"],
                "cases_executed": res["cases_executed"],
                "wall_clock_ms": round(res["total_wall_clock_ms"], 2),
                "diagnostic_summary": (
                    res["diagnostic_summary"]
                    if purity_ok
                    else "เฉลยอ้างอิงมีไวยากรณ์แปลกปลอม (LCPR_thc < 100%)"
                ),
            }
        )

    post_ok, post_msg = verify_manifest(bench_root)
    if not post_ok:
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["INTERNAL"],
                "status": "INTERNAL_HALT",
                "phase": "MANIFEST_POST_CHECK_FAIL",
                "manifest_hash_ok": False,
                "diagnostic_summary": f"หยุด Fail-Closed (Post-Run Hash): {post_msg}",
            },
            EXIT_CODES["INTERNAL"],
        )

    status = (
        "PASS"
        if overall_exit == EXIT_CODES["OK"]
        else (
            "INTERNAL_HALT"
            if overall_exit in (EXIT_CODES["INTERNAL_BUG"], EXIT_CODES["PANIC"])
            else ("TIMEOUT" if overall_exit == EXIT_CODES["TIMEOUT"] else "SELF_CHECK_FAIL")
        )
    )
    return _emit_json(
        {
            "schema_version": SCHEMA_VERSION,
            "benchmark_version": BENCHMARK_VERSION,
            "exit_code": overall_exit,
            "status": status,
            "phase": "SELF_CHECK",
            "manifest_hash_ok": True,
            "manifest_summary": pre_msg,
            "total_tasks": len(tasks),
            "passed_tasks": passed_tasks,
            "failed_tasks": failed_tasks,
            "total_cases_executed": total_cases,
            "tasks": results,
        },
        overall_exit,
    )


def run_evaluate(
    *,
    bench_root: Path,
    submission_path: Path,
    out_dir: Path,
    thaicode_src: Path,
    timeout: float,
) -> int:
    """Evaluate a submission.jsonl (or folder) under Pre/Post SHA-256 Fail-Closed protection."""
    pre_ok, pre_msg = verify_manifest(bench_root)
    if not pre_ok:
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["INTERNAL"],
                "status": "INTERNAL_HALT",
                "phase": "MANIFEST_PRE_CHECK_FAIL",
                "manifest_hash_ok": False,
                "diagnostic_summary": f"หยุด Fail-Closed (Pre-Run Hash): {pre_msg}",
            },
            EXIT_CODES["INTERNAL"],
        )

    if not (thaicode_src / "thaicode" / "__main__.py").is_file():
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["INTERNAL"],
                "status": "INTERNAL_HALT",
                "phase": "INTERPRETER_MISSING",
                "manifest_hash_ok": True,
                "diagnostic_summary": f"ไม่พบตัวแปลภาษา ThaiCode ที่ {thaicode_src}",
            },
            EXIT_CODES["INTERNAL"],
        )

    try:
        tasks = load_benchmark_tasks(bench_root)
        submissions, model_id, strategy_tag = _load_submissions(submission_path, tasks)
    except Exception as exc:  # noqa: BLE001
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["INTERNAL"],
                "status": "INTERNAL_HALT",
                "phase": "EVALUATE_LOAD_ERROR",
                "manifest_hash_ok": True,
                "diagnostic_summary": f"ไม่สามารถโหลดชุดโจทย์หรือไฟล์คำตอบได้: {exc}",
            },
            EXIT_CODES["INTERNAL"],
        )

    per_task_rows: list[dict[str, Any]] = []
    for task in tasks:
        tid = task["task_id"]
        sub = submissions.get(tid)
        attempts = sub.get("attempts", []) if isinstance(sub, dict) else []
        attempts = sorted(
            [a for a in attempts if isinstance(a, dict)],
            key=lambda a: int(a.get("attempt_index", 0)),
        )

        is_code_task = task["task_type"] != "grammaticality"
        has_exp_diag = (
            isinstance(task["hidden"].get("expected_diagnosis"), dict)
            and task["hidden"]["expected_diagnosis"].get("error_code") is not None
        )

        if not attempts:
            per_task_rows.append(
                {
                    "task_id": tid,
                    "track": task["track"],
                    "difficulty": task["difficulty"],
                    "task_type": task["task_type"],
                    "is_code_task": is_code_task,
                    "attempts_submitted": 0,
                    "attempt0_exit_code": EXIT_CODES["CODE"],
                    "attempt0_syntax_valid": False if is_code_task else None,
                    "attempt0_visible_passed": False,
                    "attempt0_hidden_passed": False,
                    "attempt0_is_pure_thaicode": False if is_code_task else None,
                    "attempt0_failure_category": classify_failure(
                        passed=False,
                        exit_code=EXIT_CODES["CODE"],
                        phase="MISSING_SUBMISSION",
                        error_code=None,
                    ),
                    "attempt0_error_code": None,
                    "first_pass_attempt_index": None,
                    "has_expected_diagnosis": has_exp_diag,
                    "diagnosis_error_code_match": False,
                    "diagnosis_line_col_match": False,
                    "cases_executed": 0,
                    "timeout_count": 0,
                    "total_wall_clock_ms": 0.0,
                    "tokens_in": 0,
                    "tokens_out": 0,
                }
            )
            continue

        attempt0_eval: dict[str, Any] | None = None
        first_pass_idx: int | None = None
        total_cases_exec = 0
        total_timeouts = 0
        total_wall_ms = 0.0
        total_tok_in = 0
        total_tok_out = 0
        best_diag_code = False
        best_diag_lc = False

        attempt_policy_inputs: list[dict[str, Any]] = []
        for pos, attempt in enumerate(attempts):
            att_idx = int(attempt.get("attempt_index", pos))
            ev = evaluate_attempt(
                task=task,
                attempt=attempt,
                thaicode_src=thaicode_src,
                timeout=timeout,
                verify_ground_truth=False,
            )
            total_cases_exec += ev["cases_executed"]
            total_timeouts += ev["timeout_count"]
            total_wall_ms += ev["total_wall_clock_ms"]
            total_tok_in += int(attempt.get("tokens_in") or 0)
            total_tok_out += int(attempt.get("tokens_out") or 0)

            passed_cases = (1 if ev["visible_passed"] else 0) + (1 if ev["hidden_passed"] else 0)
            attempt_policy_inputs.append(
                {
                    "attempt_index": att_idx,
                    "passed": bool(ev["hidden_passed"]),
                    "passed_cases": passed_cases,
                    "error_code": ev["error_code"],
                }
            )

            if pos == 0:
                attempt0_eval = ev
                best_diag_code = ev["diagnosis_error_code_match"]
                best_diag_lc = ev["diagnosis_line_col_match"]
            else:
                best_diag_code = best_diag_code or ev["diagnosis_error_code_match"]
                best_diag_lc = best_diag_lc or ev["diagnosis_line_col_match"]

            if ev["hidden_passed"] and first_pass_idx is None:
                first_pass_idx = att_idx

        repair_policy = evaluate_repair_policy(attempt_policy_inputs, max_repair_rounds=2)

        assert attempt0_eval is not None
        per_task_rows.append(
            {
                "task_id": tid,
                "track": task["track"],
                "difficulty": task["difficulty"],
                "task_type": task["task_type"],
                "is_code_task": attempt0_eval["is_code_task"],
                "attempts_submitted": len(attempts),
                "repair_policy": repair_policy,
                "attempt0_exit_code": attempt0_eval["exit_code"],
                "attempt0_syntax_valid": attempt0_eval["syntax_valid"],
                "attempt0_visible_passed": attempt0_eval["visible_passed"],
                "attempt0_hidden_passed": attempt0_eval["hidden_passed"],
                "attempt0_is_pure_thaicode": attempt0_eval["is_pure_thaicode"],
                "attempt0_failure_category": attempt0_eval["failure_category"],
                "attempt0_error_code": attempt0_eval["error_code"],
                "first_pass_attempt_index": first_pass_idx,
                "has_expected_diagnosis": attempt0_eval["has_expected_diagnosis"],
                "diagnosis_error_code_match": best_diag_code,
                "diagnosis_line_col_match": best_diag_lc,
                "cases_executed": total_cases_exec,
                "timeout_count": total_timeouts,
                "total_wall_clock_ms": round(total_wall_ms, 3),
                "tokens_in": total_tok_in,
                "tokens_out": total_tok_out,
            }
        )

    post_ok, post_msg = verify_manifest(bench_root)
    if not post_ok:
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["INTERNAL"],
                "status": "INTERNAL_HALT",
                "phase": "MANIFEST_POST_CHECK_FAIL",
                "manifest_hash_ok": False,
                "diagnostic_summary": f"หยุด Fail-Closed (Post-Run Hash): {post_msg}",
            },
            EXIT_CODES["INTERNAL"],
        )

    scorecard = compute_scorecard(
        per_task_rows,
        model_or_agent_id=model_id,
        strategy_tag=strategy_tag,
        benchmark_version=BENCHMARK_VERSION,
    )
    report_paths = write_reports(scorecard, out_dir.resolve())

    return _emit_json(
        {
            "schema_version": SCHEMA_VERSION,
            "benchmark_version": BENCHMARK_VERSION,
            "exit_code": EXIT_CODES["OK"],
            "status": "EVALUATED",
            "phase": "EVALUATE",
            "manifest_hash_ok": True,
            "model_or_agent_id": model_id,
            "strategy_tag": strategy_tag,
            "correctness": scorecard["correctness"],
            "language_fidelity": {
                "lcpr_thc": scorecard["language_fidelity"]["lcpr_thc"],
                "failure_taxonomy_counts": scorecard["language_fidelity"]["failure_taxonomy_counts"],
            },
            "repair_and_diagnostics": scorecard["repair_and_diagnostics"],
            "efficiency": scorecard["efficiency"],
            "reports": {k: str(v) for k, v in report_paths.items()},
        },
        EXIT_CODES["OK"],
    )


def export_public_bundle(
    *,
    bench_root: Path,
    out_dir: Path,
    dry_run: bool,
) -> int:
    """Export public benchmark bundle excluding ``tests_hidden/`` and ``reference_solutions/``."""
    bench_resolved = bench_root.resolve()
    out_resolved = out_dir.resolve()

    if out_resolved == bench_resolved or out_resolved.is_relative_to(bench_resolved):
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["INTERNAL"],
                "status": "INTERNAL_HALT",
                "phase": "EXPORT_UNSAFE_OUT_DIR",
                "dry_run": dry_run,
                "diagnostic_summary": (
                    f"ปฏิเสธการส่งออก: --out ({out_resolved}) ต้องอยู่นอก {bench_resolved}"
                ),
            },
            EXIT_CODES["INTERNAL"],
        )

    planned_files: list[str] = []
    for root, dirs, fnames in os.walk(bench_resolved, followlinks=False):
        root_path = Path(root)
        rel_root = root_path.relative_to(bench_resolved)

        kept_dirs: list[str] = []
        for d in sorted(dirs):
            d_path = root_path / d
            if d_path.is_symlink():
                continue
            if rel_root == Path(".") and d in _PUBLIC_EXCLUDED_DIRS:
                continue
            if _is_forbidden_entry(d, is_dir=True):
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs

        for fname in sorted(fnames):
            fpath = root_path / fname
            if fpath.is_symlink() or _is_forbidden_entry(fname, is_dir=False):
                continue
            if rel_root == Path(".") and fname in _PUBLIC_EXCLUDED_FILES:
                continue
            rel_posix = fpath.relative_to(bench_resolved).as_posix()
            # Double-guard: never include tests_hidden/ or reference_solutions/
            if rel_posix.startswith("tests_hidden/") or rel_posix.startswith("reference_solutions/"):
                continue
            planned_files.append(rel_posix)

    planned_files.sort()

    if dry_run:
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["OK"],
                "status": "PASS",
                "phase": "EXPORT_PUBLIC_DRY_RUN",
                "dry_run": True,
                "out_dir": str(out_resolved),
                "excluded_dirs": sorted(_PUBLIC_EXCLUDED_DIRS),
                "excluded_files": sorted(_PUBLIC_EXCLUDED_FILES),
                "exported_files_count": len(planned_files),
                "exported_files": planned_files,
                "diagnostic_summary": (
                    f"จำลองการส่งออกชุดสาธารณะครบ {len(planned_files)} ไฟล์ "
                    "(ตัด tests_hidden/ และ reference_solutions/ ออกแล้ว ยังไม่ได้เขียนไฟล์จริง)"
                ),
            },
            EXIT_CODES["OK"],
        )

    out_resolved.mkdir(parents=True, exist_ok=True)
    for rel_posix in planned_files:
        src_file = bench_resolved / rel_posix
        dst_file = out_resolved / rel_posix
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)

    return _emit_json(
        {
            "schema_version": SCHEMA_VERSION,
            "benchmark_version": BENCHMARK_VERSION,
            "exit_code": EXIT_CODES["OK"],
            "status": "PASS",
            "phase": "EXPORT_PUBLIC_DONE",
            "dry_run": False,
            "out_dir": str(out_resolved),
            "excluded_dirs": sorted(_PUBLIC_EXCLUDED_DIRS),
            "excluded_files": sorted(_PUBLIC_EXCLUDED_FILES),
            "exported_files_count": len(planned_files),
            "diagnostic_summary": (
                f"ส่งออกชุดสาธารณะครบ {len(planned_files)} ไฟล์เรียบร้อย "
                "(ตัด tests_hidden/ และ reference_solutions/ ออกแล้ว)"
            ),
        },
        EXIT_CODES["OK"],
    )


# ---------------------------------------------------------------------------
# Argument Parser & Main Entrypoint
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="thc_bench.py",
        description="ThaiCode-Bench v0.8.0 Automated Evaluation Harness (Python 3.15 Zero-Dependency)",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--self-check",
        action="store_true",
        help="ตรวจ manifest.sha256 และรันเฉลยอ้างอิงทุกข้อเทียบทั้ง visible และ hidden",
    )
    mode.add_argument(
        "--evaluate",
        type=Path,
        metavar="SUBMISSION",
        help="ประเมินไฟล์ submission.jsonl หรือโฟลเดอร์คำตอบ .thc (ต้องใช้คู่กับ --out-dir)",
    )
    mode.add_argument(
        "--check-hash-only",
        action="store_true",
        help="ตรวจความสมบูรณ์ของ manifest.sha256 เพียงอย่างเดียว",
    )
    mode.add_argument(
        "--generate-manifest",
        action="store_true",
        help="สร้าง/อัปเดต manifest.sha256 (ใช้คู่กับ --dry-run หรือ --i-approved-l2-hitl)",
    )
    mode.add_argument(
        "--export-public-bundle",
        action="store_true",
        help="ส่งออกชุดเผยแพร่สาธารณะ (ตัด tests_hidden/ และ reference_solutions/ ออกเป็นค่าเริ่มต้น)",
    )
    mode.add_argument(
        "--negative-control",
        action="store_true",
        help="รัน Negative Control (คำตอบว่าง/ผิดพลาดทุกข้อ) ยืนยันว่าได้ 0 false passes",
    )

    parser.add_argument(
        "--engine",
        choices=("python", "rust"),
        default="python",
        help="เอนจินที่ใช้รันทดสอบ (python หรือ rust; ค่าเริ่มต้น: python)",
    )
    parser.add_argument(
        "--thc-cmd",
        type=str,
        default=None,
        help="พาธไบนารี thc.exe สำหรับ --engine rust",
    )

    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="โฟลเดอร์ปลายทางสำหรับรายงานผลประเมิน (--evaluate)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="โฟลเดอร์ปลายทางสำหรับชุดเผยแพร่สาธารณะ (--export-public-bundle)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="โหมดจำลองแบบอ่านอย่างเดียว ไม่เขียนไฟล์จริง",
    )
    parser.add_argument(
        "--i-approved-l2-hitl",
        action="store_true",
        help="แฟล็กยืนยันว่ามนุษย์อนุมัติ L2 HITL สำหรับการเขียน manifest.sha256 แล้ว",
    )
    parser.add_argument(
        "--bench-root",
        type=Path,
        default=DEFAULT_BENCH_ROOT,
        help="พาธรากของชุดทดสอบ thaicode-bench/",
    )
    parser.add_argument(
        "--thaicode-src",
        type=Path,
        default=DEFAULT_THAICODE_SRC,
        help="พาธ src/ ของตัวแปลภาษา ThaiCode v0.9.0+ (CLI Contract v1.0)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"ขีดจำกัดเวลารันต่อเคสเป็นวินาที (ค่าเริ่มต้น: {DEFAULT_TIMEOUT_SECONDS})",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    global ACTIVE_ENGINE, ACTIVE_THC_CMD
    _configure_utf8_streams()
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    ACTIVE_ENGINE = str(args.engine)
    ACTIVE_THC_CMD = args.thc_cmd

    bench_root = args.bench_root.resolve()
    thaicode_src = args.thaicode_src.resolve()

    if args.timeout <= 0:
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["INTERNAL"],
                "status": "INTERNAL_HALT",
                "phase": "INVALID_ARGUMENT",
                "diagnostic_summary": f"--timeout ต้อง > 0 (ได้รับ {args.timeout})",
            },
            EXIT_CODES["INTERNAL"],
        )

    if args.check_hash_only:
        ok, msg = verify_manifest(bench_root)
        code = EXIT_CODES["OK"] if ok else EXIT_CODES["INTERNAL"]
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": code,
                "status": "PASS" if ok else "INTERNAL_HALT",
                "phase": "MANIFEST_CHECK",
                "manifest_hash_ok": ok,
                "diagnostic_summary": msg,
            },
            code,
        )

    if args.generate_manifest:
        files = _collect_manifest_files(bench_root)
        if not files:
            return _emit_json(
                {
                    "schema_version": SCHEMA_VERSION,
                    "benchmark_version": BENCHMARK_VERSION,
                    "exit_code": EXIT_CODES["INTERNAL"],
                    "status": "INTERNAL_HALT",
                    "phase": "BENCHMARK_EMPTY",
                    "dry_run": bool(args.dry_run),
                    "diagnostic_summary": (
                        f"ปฏิเสธการสร้าง manifest.sha256 ว่าง: ไม่พบไฟล์ชุดทดสอบใน {bench_root}"
                    ),
                },
                EXIT_CODES["INTERNAL"],
            )

        if args.dry_run:
            plan = plan_manifest(bench_root)
            return _emit_json(
                {
                    "schema_version": SCHEMA_VERSION,
                    "benchmark_version": BENCHMARK_VERSION,
                    "exit_code": EXIT_CODES["OK"],
                    "status": "PASS",
                    "phase": "MANIFEST_DRY_RUN",
                    "dry_run": True,
                    "manifest_path": plan["manifest_path"],
                    "hashed_files_count": plan["hashed_files_count"],
                    "diff": plan["diff"],
                    "entries": plan["entries"],
                    "diagnostic_summary": (
                        f"จำลองการสร้าง manifest.sha256 ครบ {plan['hashed_files_count']} ไฟล์ "
                        "(ยังไม่ได้เขียนไฟล์จริง)"
                    ),
                },
                EXIT_CODES["OK"],
            )

        if not args.i_approved_l2_hitl:
            return _emit_json(
                {
                    "schema_version": SCHEMA_VERSION,
                    "benchmark_version": BENCHMARK_VERSION,
                    "exit_code": EXIT_CODES["INTERNAL"],
                    "status": "INTERNAL_HALT",
                    "phase": "L2_HITL_REQUIRED",
                    "dry_run": False,
                    "diagnostic_summary": (
                        "ปฏิเสธการสร้าง/แก้ manifest.sha256 โดยไม่มีแฟล็ก "
                        "--i-approved-l2-hitl (หรือใช้ --dry-run เพื่อจำลองก่อน)"
                    ),
                },
                EXIT_CODES["INTERNAL"],
            )

        manifest_path, count = generate_manifest(bench_root)
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "exit_code": EXIT_CODES["OK"],
                "status": "PASS",
                "phase": "MANIFEST_GENERATED",
                "dry_run": False,
                "manifest_path": str(manifest_path),
                "hashed_files_count": count,
            },
            EXIT_CODES["OK"],
        )

    if args.export_public_bundle:
        if args.out is None:
            return _emit_json(
                {
                    "schema_version": SCHEMA_VERSION,
                    "benchmark_version": BENCHMARK_VERSION,
                    "exit_code": EXIT_CODES["INTERNAL"],
                    "status": "INTERNAL_HALT",
                    "phase": "INVALID_ARGUMENT",
                    "diagnostic_summary": "ต้องระบุ --out <dir> เมื่อใช้ --export-public-bundle",
                },
                EXIT_CODES["INTERNAL"],
            )
        return export_public_bundle(
            bench_root=bench_root,
            out_dir=args.out,
            dry_run=bool(args.dry_run),
        )

    if args.negative_control:
        ok_m, msg_m = verify_manifest(bench_root)
        if not ok_m:
            return _emit_json(
                {
                    "schema_version": SCHEMA_VERSION,
                    "benchmark_version": BENCHMARK_VERSION,
                    "exit_code": EXIT_CODES["INTERNAL"],
                    "status": "INTERNAL_HALT",
                    "phase": "MANIFEST_TAMPER",
                    "diagnostic_summary": msg_m,
                },
                EXIT_CODES["INTERNAL"],
            )
        tasks = load_benchmark_tasks(bench_root)
        false_passes = 0
        checked = 0
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_dir = Path(tmp_str)
            sub_path = tmp_dir / "negative_control.jsonl"
            lines = []
            for t in tasks:
                checked += 1
                lines.append(
                    json.dumps(
                        {
                            "task_id": t["task_id"],
                            "model_or_agent_id": "negative-control-null",
                            "strategy_tag": "negative-control",
                            "attempts": [
                                {
                                    "attempt_index": 0,
                                    "files": {"main.thc": "// intentionally empty negative control\n"},
                                    "classification_answer": "wrong_label",
                                    "diagnosis_answer": {"error_code": "E999", "line": 999, "display_col": 999},
                                }
                            ],
                        },
                        ensure_ascii=False,
                    )
                )
            sub_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
            out_dir = tmp_dir / "reports"
            # Run evaluate silently into tmp out_dir
            import io as _io
            from contextlib import redirect_stdout as _redir

            with _redir(_io.StringIO()):
                run_evaluate(
                    bench_root=bench_root,
                    submission_path=sub_path,
                    out_dir=out_dir,
                    thaicode_src=thaicode_src,
                    timeout=args.timeout,
                )
            sc = json.loads((out_dir / "scorecard.json").read_text(encoding="utf-8"))
            false_passes = int(sc["correctness"]["pass_at_1_hidden_count"])
        status = "PASS" if false_passes == 0 else "FAIL"
        ec = EXIT_CODES["OK"] if false_passes == 0 else EXIT_CODES["CODE"]
        return _emit_json(
            {
                "schema_version": SCHEMA_VERSION,
                "benchmark_version": BENCHMARK_VERSION,
                "engine": ACTIVE_ENGINE,
                "exit_code": ec,
                "status": status,
                "phase": "NEGATIVE_CONTROL",
                "checked_tasks": checked,
                "false_passes": false_passes,
            },
            ec,
        )

    if args.self_check:
        return run_self_check(
            bench_root=bench_root,
            thaicode_src=thaicode_src,
            timeout=args.timeout,
        )

    if args.evaluate is not None:
        if args.out_dir is None:
            return _emit_json(
                {
                    "schema_version": SCHEMA_VERSION,
                    "benchmark_version": BENCHMARK_VERSION,
                    "exit_code": EXIT_CODES["INTERNAL"],
                    "status": "INTERNAL_HALT",
                    "phase": "INVALID_ARGUMENT",
                    "diagnostic_summary": "ต้องระบุ --out-dir <dir> เมื่อใช้ --evaluate",
                },
                EXIT_CODES["INTERNAL"],
            )
        return run_evaluate(
            bench_root=bench_root,
            submission_path=args.evaluate.resolve(),
            out_dir=args.out_dir,
            thaicode_src=thaicode_src,
            timeout=args.timeout,
        )

    return EXIT_CODES["INTERNAL"]


if __name__ == "__main__":
    raise SystemExit(main())
