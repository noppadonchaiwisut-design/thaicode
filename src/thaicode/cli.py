"""Command-Line Interface (CLI) for ThaiCode (ไทยโค้ด) — CLI Contract v1.0.

Implements:
- 4 primary subcommands (``run``, ``check``, ``repl``, ``version``) + ``help``
  and shorthand ``thc [options] <file.thc> [args...]``.
- Strict stream separation: ``stdout`` for program output or UTF-8 No-BOM JSON
  (zero ANSI); ``stderr`` for Thai human-readable diagnostics.
- Standard flags: ``--json``, ``--no-input``, ``--timeout <sec>``, ``--``,
  ``-`` (stdin), ``-c/--code``, ``--debug-internal``, ``-h/--help``,
  ``-V/--version``.
- Cross-platform exit codes: ``0, 64, 65, 66, 70, 71, 101, 124``.
- ANSI color precedence: ``--json`` (always off) > ``NO_COLOR`` >
  ``FORCE_COLOR=1`` > TTY detection.
"""

from __future__ import annotations

import ctypes
import io
import json
import logging
import math
import os
import platform
import sys
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, TextIO

from thaicode.capabilities import NetPermissionPolicy
from thaicode.diagnostics import (
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_USAGE_ERROR,
    MAX_JSON_DIAGNOSTICS,
    make_cli_diagnostic,
    should_use_color,
)
from thaicode.runner import INTERNAL_LOGGER_NAME, Runner
from thaicode.text_width import pad_display_width, text_display_width

__version__: str = "2.1.1"
LANG_SPEC_VERSION: str = "2.0.0"
CLI_CONTRACT_VERSION: str = "1.0"
ENGINE_NAME: str = "python"

SUBCOMMANDS: frozenset[str] = frozenset({"run", "check", "repl", "version", "doctor", "fmt", "test", "doctest", "help"})
RESERVED_COMMANDS: frozenset[str] = frozenset({"update", "bugreport"})
RESERVED_FLAGS: frozenset[str] = frozenset(
    {
        "--sandbox",
        "--allow-read",
        "--allow-write",
        "--max-memory-mb",
    }
)

_HELP_USAGE_NOTE_ROWS: tuple[tuple[str, str], ...] = (
    ("thc [ตัวเลือก] <ไฟล์.thc> [อาร์กิวเมนต์...]", "(ทางลัดสำหรับ thc run)"),
    ("thc -c <โค้ด>", "(รันโค้ดจากข้อความโดยตรง)"),
)

_HELP_OPTION_ROWS: tuple[tuple[str, str], ...] = (
    ("--json", "แสดงผลลัพธ์เป็น JSON 1 ก้อนทาง stdout (UTF-8 ไร้ ANSI)"),
    ("--no-input", "ปิดการรอรับค่าจาก stdin (thc repl คืน Exit 64 ทันที)"),
    ("--timeout <วินาที>", "กำหนดเวลาทำงานสูงสุดแบบ Wall-Clock (เกินเวลาคืน Exit 124)"),
    ("--allow-net[=<โฮสต์>]", "เปิดสิทธิ์เครือข่าย (ไม่ระบุ=บล็อก, ระบุรายการ host[:port] คั่นด้วย ,)"),
    ("-c, --code <โค้ด>", "รันโค้ดไทยโค้ดจากข้อความโดยตรง"),
    ("--debug-internal", "เปิดบันทึกข้อมูลภายในสำหรับผู้พัฒนาทาง stderr"),
    ("--", "ตัวคั่นสิ้นสุดตัวเลือก (อาร์กิวเมนต์ถัดไปถือเป็นพาธ/ค่า)"),
    ("-", "อ่านซอร์สโค้ด .thc จาก stdin แทนไฟล์บนดิสก์"),
    ("-V, --version", "แสดงรุ่นโปรแกรม รุ่นภาษา และรุ่นสัญญา CLI"),
    ("-h, --help", "แสดงคู่มือการใช้งานภาษาไทยนี้"),
)


def _build_help_text() -> str:
    """Render ``_HELP_TEXT`` with exact visual column alignment via ``text_display_width()``."""
    usage_col = max(text_display_width(cmd) for cmd, _ in _HELP_USAGE_NOTE_ROWS) + 3
    opt_col = max(text_display_width(flag) for flag, _ in _HELP_OPTION_ROWS) + 2
    lines = [
        f"ไทยโค้ด (ThaiCode) — thc {__version__} (lang {LANG_SPEC_VERSION}, cli-contract {CLI_CONTRACT_VERSION})",
        "",
        "การใช้งาน:",
        "  thc run [ตัวเลือก] [--] <ไฟล์.thc | -> [อาร์กิวเมนต์...]",
        "  thc check [ตัวเลือก] [--] <ไฟล์.thc | ->",
        "  thc fmt [ตัวเลือก] [--] <ไฟล์.thc | โฟลเดอร์ | ->",
        "  thc test [ตัวเลือก] [--] [ไฟล์หรือโฟลเดอร์...]",
        "  thc doctest [ตัวเลือก] [--] <ไฟล์หรือโฟลเดอร์เอกสาร...>",
        "  thc repl [ตัวเลือก]",
        "  thc version [--json]",
        "  thc doctor [--json]",
    ]
    for cmd, note in _HELP_USAGE_NOTE_ROWS:
        lines.append(f"  {pad_display_width(cmd, usage_col)}{note}")
    lines.extend(["", "ตัวเลือกมาตรฐาน:"])
    for flag, desc in _HELP_OPTION_ROWS:
        lines.append(f"  {pad_display_width(flag, opt_col)}{desc}")
    return "\n".join(lines) + "\n"


_HELP_TEXT: str = _build_help_text()

_JSON_ESCAPE_CONTROL_CHARS: frozenset[str] = frozenset(
    {
        "\x7f",
        *(chr(c) for c in range(0x80, 0xA0)),
        "\u2028",
        "\u2029",
        "\u202a",
        "\u202b",
        "\u202c",
        "\u202d",
        "\u202e",
        "\u2066",
        "\u2067",
        "\u2068",
        "\u2069",
    }
)


@dataclass
class _ParsedCLI:
    command: str = ""
    target: str | None = None
    script_args: list[str] = field(default_factory=list)
    code: str | None = None
    json_mode: bool = False
    no_input: bool = False
    timeout: float | None = None
    allow_net_policy: NetPermissionPolicy = field(default_factory=NetPermissionPolicy.deny_all)
    allow_net_explicit: bool = False
    debug_internal: bool = False
    show_help: bool = False
    show_version: bool = False
    error_code: str | None = None
    error_message: str | None = None
    error_hint: str | None = None
    subcommand_args: list[str] = field(default_factory=list)


def _configure_utf8_streams() -> None:
    """Ensure standard streams use UTF-8 (No-BOM) on Windows terminals when supported.

    ``stdin`` uses ``errors="strict"`` so invalid UTF-8 bytes surface as
    ``THC-IO-UTF8`` (Exit 66) instead of being silently replaced with U+FFFD.
    """
    stdin_reconfig = getattr(sys.stdin, "reconfigure", None)
    if callable(stdin_reconfig):
        try:
            stdin_reconfig(encoding="utf-8", errors="strict")
        except (AttributeError, OSError, ValueError):
            pass
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def _configure_kernel32_types(kernel32: Any) -> None:
    """Configure explicit 64-bit safe argtypes/restype on kernel32 Win32 APIs."""
    kernel32.GetStdHandle.argtypes = [ctypes.c_int32]
    kernel32.GetStdHandle.restype = ctypes.c_void_p
    kernel32.GetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.GetConsoleMode.restype = ctypes.c_int
    kernel32.SetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.SetConsoleMode.restype = ctypes.c_int
    kernel32.GetConsoleCP.argtypes = []
    kernel32.GetConsoleCP.restype = ctypes.c_uint32
    kernel32.GetConsoleOutputCP.argtypes = []
    kernel32.GetConsoleOutputCP.restype = ctypes.c_uint32
    kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.Process32FirstW.restype = ctypes.c_int
    kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.Process32NextW.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int


def _get_private_kernel32() -> Any:
    """Return a private ``kernel32`` instance with explicit 64-bit safe argtypes/restype."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    _configure_kernel32_types(kernel32)
    return kernel32


_INVALID_HANDLE_VALUE: int = ctypes.c_void_p(-1).value or -1


def _enable_windows_vt_mode(stream: TextIO) -> tuple[bool, tuple[int, int] | None]:
    """Enable ``ENABLE_VIRTUAL_TERMINAL_PROCESSING`` on a Windows console stream.

    Returns ``(vt_ready, restore_handle_and_mode)``. On non-Windows or non-TTY
    streams, returns ``(True, None)``. On legacy ``conhost.exe`` where VT
    enabling fails, returns ``(False, None)`` so ANSI colors are suppressed.
    """
    if sys.platform != "win32" or not _is_tty(stream):
        return True, None
    try:
        fileno_fn = getattr(stream, "fileno", None)
        if not callable(fileno_fn):
            return False, None
        fd = fileno_fn()
        std_handle_id = -11 if fd == 1 else (-12 if fd == 2 else None)
        if std_handle_id is None:
            return False, None
        kernel32 = _get_private_kernel32()
        handle = kernel32.GetStdHandle(std_handle_id)
        if not handle or handle == _INVALID_HANDLE_VALUE:
            return False, None
        mode = ctypes.c_uint32(0)
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False, None
        enable_vt = 0x0004
        if mode.value & enable_vt:
            return True, None
        if kernel32.SetConsoleMode(handle, mode.value | enable_vt):
            return True, (int(handle), mode.value)
        return False, None
    except (AttributeError, OSError, ValueError):
        return False, None


def _restore_windows_vt_mode(restore_info: tuple[int, int] | None) -> None:
    if restore_info is None or sys.platform != "win32":
        return
    try:
        handle, prev_mode = restore_info
        kernel32 = _get_private_kernel32()
        kernel32.SetConsoleMode(handle, prev_mode)
    except (AttributeError, OSError, ValueError):
        pass


def _detect_windows_terminal_host(environ: Mapping[str, str]) -> dict[str, Any]:
    """Inspect Windows console code pages, VT flag, and ancestor terminal host."""
    info: dict[str, Any] = {
        "platform": sys.platform,
        "console_cp": None,
        "console_output_cp": None,
        "vt_enabled": None,
        "wt_session_env": bool(environ.get("WT_SESSION")),
        "ancestor_processes": [],
        "terminal_host": "non-windows" if sys.platform != "win32" else "unknown",
    }
    if sys.platform != "win32":
        return info
    try:
        kernel32 = _get_private_kernel32()
        info["console_cp"] = int(kernel32.GetConsoleCP())
        info["console_output_cp"] = int(kernel32.GetConsoleOutputCP())
        handle = kernel32.GetStdHandle(-11)
        if handle and handle != _INVALID_HANDLE_VALUE:
            mode = ctypes.c_uint32(0)
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                info["vt_enabled"] = bool(mode.value & 0x0004)
    except (AttributeError, OSError, ValueError):
        pass

    # Walk parent process chain via CreateToolhelp32Snapshot (do not trust WT_SESSION alone)
    ancestors: list[str] = []
    try:
        class _PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", ctypes.c_uint32),
                ("cntUsage", ctypes.c_uint32),
                ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32),
                ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", ctypes.c_uint32),
                ("szExeFile", ctypes.c_wchar * 260),
            ]

        kernel32 = _get_private_kernel32()
        snap = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
        if snap and snap != _INVALID_HANDLE_VALUE:
            try:
                proc_map: dict[int, tuple[int, str]] = {}
                entry = _PROCESSENTRY32W()
                entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
                if kernel32.Process32FirstW(snap, ctypes.byref(entry)):
                    while True:
                        proc_map[entry.th32ProcessID] = (
                            entry.th32ParentProcessID,
                            entry.szExeFile,
                        )
                        if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                            break
                pid = os.getpid()
                seen_pids: set[int] = set()
                for _ in range(12):
                    if pid in seen_pids or pid not in proc_map:
                        break
                    seen_pids.add(pid)
                    ppid, exe_name = proc_map[pid]
                    if pid != os.getpid():
                        ancestors.append(exe_name)
                    pid = ppid
            finally:
                kernel32.CloseHandle(snap)
    except (AttributeError, OSError, ValueError):
        pass

    info["ancestor_processes"] = ancestors
    lower_ancestors = {name.lower() for name in ancestors}
    if "windowsterminal.exe" in lower_ancestors or "openconsole.exe" in lower_ancestors:
        info["terminal_host"] = "Windows Terminal"
    elif "conhost.exe" in lower_ancestors:
        info["terminal_host"] = "conhost.exe"
    elif info["wt_session_env"]:
        info["terminal_host"] = "Windows Terminal (WT_SESSION only — unverified parent)"
    else:
        info["terminal_host"] = "non-console / IDE host"
    return info


def _build_doctor_report(
    *,
    in_stream: TextIO,
    out_stream: TextIO,
    err_stream: TextIO,
    environ: Mapping[str, str],
) -> dict[str, Any]:
    """Collect Zero-Dependency environment diagnostics for ``thc doctor``."""
    host = _detect_windows_terminal_host(environ)
    recommendations: list[str] = []
    if sys.platform == "win32":
        if host["console_output_cp"] not in (None, 65001):
            recommendations.append(
                "ตั้งค่าคอนโซลเป็น UTF-8 (CP 65001) หรือเพิ่ม [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) ใน $PROFILE ของ PowerShell 5.1"
            )
        if host["terminal_host"] == "conhost.exe":
            recommendations.append(
                "แนะนำใช้ Windows Terminal 1.22+ คู่กับ PowerShell 7+ และฟอนต์ไทย monospace (เช่น TlwgMono หรือ Cascadia Mono)"
            )
        if host["vt_enabled"] is False:
            recommendations.append(
                "โหมด Virtual Terminal (ANSI) ไม่ได้เปิดใช้งาน ระบบจะปิดสีอัตโนมัติเพื่อไม่ให้พิมพ์รหัสสีดิบ"
            )
    if not sys.flags.utf8_mode:
        recommendations.append(
            "แนะนำรันด้วย Python UTF-8 mode (-X utf8) หรือตั้ง PYTHONUTF8=1 เมื่อเรียกผ่าน python -m thaicode"
        )

    sample_line = "ให้ คำนวณ = ก่ำ + ปุ่ม + น้ำ"
    target_word = "น้ำ"
    prefix = sample_line[: sample_line.index(target_word)]
    caret_offset = text_display_width(prefix)
    caret_width = max(1, text_display_width(target_word))

    return {
        "schema_version": CLI_CONTRACT_VERSION,
        "command": "doctor",
        "ok": True,
        "exit_code": EXIT_OK,
        "tool": {
            "name": "thc",
            "version": __version__,
            "lang_spec": LANG_SPEC_VERSION,
            "cli_contract": CLI_CONTRACT_VERSION,
            "engine": ENGINE_NAME,
            "engine_version": platform.python_version(),
        },
        "environment": {
            "os": platform.platform(),
            "python_utf8_mode": bool(sys.flags.utf8_mode),
            "unicode_version": unicodedata.unidata_version,
            "stdin_encoding": getattr(in_stream, "encoding", None),
            "stdout_encoding": getattr(out_stream, "encoding", None),
            "stderr_encoding": getattr(err_stream, "encoding", None),
            "stdin_tty": _is_tty(in_stream),
            "stdout_tty": _is_tty(out_stream),
            "stderr_tty": _is_tty(err_stream),
            "terminal": host,
        },
        "visual_self_test": {
            "sample_line": sample_line,
            "target_token": target_word,
            "display_col": caret_offset + 1,
            "display_width": caret_width,
        },
        "recommendations": recommendations,
    }


def _format_doctor_text(report: dict[str, Any]) -> str:
    tool = report["tool"]
    env = report["environment"]
    term = env["terminal"]
    vst = report["visual_self_test"]

    ruler = "123456789012345678901234567890"
    caret_line = (" " * (vst["display_col"] - 1)) + ("^" * vst["display_width"])

    def _pad_label(label: str, target_cells: int = 10) -> str:
        pad = max(1, target_cells - text_display_width(label))
        return label + (" " * pad)

    lines = [
        f"ThaiCode Doctor — thc {tool['version']} (lang {tool['lang_spec']}, cli-contract {tool['cli_contract']})",
        f"  Python      : {tool['engine_version']} (utf8_mode={env['python_utf8_mode']}, Unicode {env['unicode_version']})",
        f"  OS          : {env['os']}",
        f"  Streams     : stdin={env['stdin_encoding']} (tty={env['stdin_tty']}), stdout={env['stdout_encoding']} (tty={env['stdout_tty']}), stderr={env['stderr_encoding']} (tty={env['stderr_tty']})",
        f"  Terminal    : {term['terminal_host']} (CP={term['console_cp']}/{term['console_output_cp']}, VT={term['vt_enabled']}, WT_SESSION={term['wt_session_env']})",
        "",
        "การทดสอบความกว้างสายตาภาษาไทย (Visual Self-Test — ตรวจว่า ^ ชี้ตรงคำว่า 'น้ำ'):",
        f"  {_pad_label('ไม้บรรทัด')}| {ruler}",
        f"  {_pad_label('โค้ดไทย')}| {vst['sample_line']}",
        f"  {_pad_label('ตัวชี้')}| {caret_line} (คอลัมน์สายตา {vst['display_col']}, กว้าง {vst['display_width']} เซลล์)",
    ]
    recs = report["recommendations"]
    if recs:
        lines.append("")
        lines.append("คำแนะนำ:")
        for item in recs:
            lines.append(f"  - {item}")
    else:
        lines.append("")
        lines.append("สถานะสภาพแวดล้อม: พร้อมใช้งานภาษาไทยเต็มรูปแบบ")
    return "\n".join(lines) + "\n"


def _is_tty(stream: TextIO) -> bool:
    isatty_fn = getattr(stream, "isatty", None)
    if callable(isatty_fn):
        try:
            return bool(isatty_fn())
        except (AttributeError, OSError, ValueError):
            return False
    return False


def _format_version_text() -> str:
    return (
        f"thc {__version__} "
        f"(lang {LANG_SPEC_VERSION}, cli-contract {CLI_CONTRACT_VERSION}, engine {ENGINE_NAME})"
    )


def _build_version_json() -> dict[str, Any]:
    return {
        "schema_version": CLI_CONTRACT_VERSION,
        "tool": {
            "name": "thc",
            "version": __version__,
            "engine": ENGINE_NAME,
            "engine_version": platform.python_version(),
        },
        "lang_spec": LANG_SPEC_VERSION,
        "cli_contract": CLI_CONTRACT_VERSION,
    }


def _escape_unsafe_json_chars(encoded: str) -> str:
    """Pre-escape DEL, C1, U+2028/U+2029, Bidi, and lone surrogates while keeping Thai readable."""
    if not any(
        (ch in _JSON_ESCAPE_CONTROL_CHARS) or (0xD800 <= ord(ch) <= 0xDFFF)
        for ch in encoded
    ):
        return encoded
    return "".join(
        f"\\u{ord(ch):04x}"
        if (ch in _JSON_ESCAPE_CONTROL_CHARS or 0xD800 <= ord(ch) <= 0xDFFF)
        else ch
        for ch in encoded
    )


def _write_json(stream: TextIO, payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    stream.write(_escape_unsafe_json_chars(encoded) + "\n")
    stream.flush()


def _parse_timeout_value(raw: str) -> tuple[float | None, str | None]:
    try:
        val = float(raw)
    except ValueError:
        return None, f'ค่า --timeout "{raw}" ไม่ใช่ตัวเลขที่ถูกต้อง'
    if not math.isfinite(val) or val <= 0.0:
        return None, f"ค่า --timeout ต้องเป็นจำนวนบวกมากกว่า 0 (ได้รับ {raw})"
    return val, None


def _check_reserved_flag(arg: str) -> str | None:
    flag_name = arg.split("=", 1)[0]
    if flag_name in RESERVED_FLAGS:
        return flag_name
    return None


def _parse_argv(raw_argv: Sequence[str]) -> _ParsedCLI:
    """Parse CLI arguments strictly according to CLI Contract v1.0."""
    parsed = _ParsedCLI()
    tokens = list(raw_argv)

    # First pass: check if --json appears anywhere before '--' so usage errors
    # can still emit JSON when requested.
    for tok in tokens:
        if tok == "--":
            break
        if tok == "--json":
            parsed.json_mode = True

    if not tokens:
        parsed.command = "repl"
        return parsed

    # Early dispatch for v1.2.0 tool subcommands (fmt, test, doctest) and check --migrate,
    # supporting leading global flags such as `thc --json fmt --check a.thc`.
    idx_dd = tokens.index("--") if "--" in tokens else len(tokens)
    head_tokens = tokens[:idx_dd]
    first_pos_idx: int | None = None
    scan_i = 0
    while scan_i < len(head_tokens):
        t = head_tokens[scan_i]
        if t in ("-c", "--code", "--timeout"):
            scan_i += 2
            continue
        if t.startswith("-") and t != "-":
            scan_i += 1
            continue
        first_pos_idx = scan_i
        break

    if first_pos_idx is not None:
        cmd_tok = head_tokens[first_pos_idx]
        prefix_flags = tokens[:first_pos_idx]
        rest_tokens = tokens[first_pos_idx + 1 :]
        if cmd_tok in ("fmt", "test", "doctest"):
            parsed.command = cmd_tok
            parsed.subcommand_args = [*prefix_flags, *rest_tokens]
            return parsed
        if cmd_tok == "check":
            rest_dd = rest_tokens.index("--") if "--" in rest_tokens else len(rest_tokens)
            if "--migrate" in prefix_flags or "--migrate" in rest_tokens[:rest_dd]:
                parsed.command = "check_migrate"
                parsed.subcommand_args = [*prefix_flags, *rest_tokens]
                return parsed

    idx = 0
    n = len(tokens)
    positional: list[str] = []
    after_double_dash = False

    def _fail(code: str, message: str, hint: str) -> _ParsedCLI:
        parsed.error_code = code
        parsed.error_message = message
        parsed.error_hint = hint
        return parsed

    while idx < n:
        tok = tokens[idx]

        if after_double_dash:
            positional.append(tok)
            idx += 1
            continue

        if tok == "--":
            after_double_dash = True
            idx += 1
            continue

        # Once a script target is already captured for 'run', remaining args belong to the script.
        if parsed.command == "run" and parsed.target is not None:
            parsed.script_args.append(tok)
            idx += 1
            continue

        if tok in ("-h", "--help"):
            parsed.show_help = True
            idx += 1
            continue

        if tok in ("-V", "--version"):
            parsed.show_version = True
            idx += 1
            continue

        if tok == "--json":
            parsed.json_mode = True
            idx += 1
            continue

        if tok == "--no-input":
            parsed.no_input = True
            idx += 1
            continue

        if tok == "--allow-net":
            parsed.allow_net_policy = NetPermissionPolicy.allow_public()
            parsed.allow_net_explicit = True
            idx += 1
            continue

        if tok.startswith("--allow-net="):
            raw_allow = tok.split("=", 1)[1]
            try:
                parsed.allow_net_policy = NetPermissionPolicy.from_allowlist_str(raw_allow)
                parsed.allow_net_explicit = True
            except ValueError as exc:
                return _fail(
                    "THC-CLI-USAGE",
                    str(exc),
                    "ตัวอย่างการใช้งาน: --allow-net หรือ --allow-net=127.0.0.1:8080,api.example.com:443",
                )
            idx += 1
            continue

        if tok == "--debug-internal":
            parsed.debug_internal = True
            idx += 1
            continue

        if tok in ("-c", "--code"):
            if idx + 1 >= n:
                return _fail(
                    "THC-CLI-USAGE",
                    f"แฟล็ก {tok} ต้องการโค้ดไทยโค้ดต่อท้าย",
                    f"ระบุข้อความโค้ด เช่น thc {tok} 'แสดง(1)'",
                )
            parsed.code = tokens[idx + 1]
            idx += 2
            continue

        if tok.startswith("--code="):
            parsed.code = tok.split("=", 1)[1]
            idx += 1
            continue

        if tok == "--timeout":
            if idx + 1 >= n:
                return _fail(
                    "THC-CLI-USAGE",
                    "แฟล็ก --timeout ต้องการค่าเวลาเป็นตัวเลข (วินาที)",
                    "ระบุเวลาเป็นวินาที เช่น --timeout 5 หรือ --timeout 2.5",
                )
            val, err = _parse_timeout_value(tokens[idx + 1])
            if err is not None:
                return _fail(
                    "THC-CLI-USAGE",
                    err,
                    "ระบุเวลาเป็นจำนวนบวกในหน่วยวินาที เช่น --timeout 5",
                )
            parsed.timeout = val
            idx += 2
            continue

        if tok.startswith("--timeout="):
            val, err = _parse_timeout_value(tok.split("=", 1)[1])
            if err is not None:
                return _fail(
                    "THC-CLI-USAGE",
                    err,
                    "ระบุเวลาเป็นจำนวนบวกในหน่วยวินาที เช่น --timeout=5",
                )
            parsed.timeout = val
            idx += 1
            continue

        reserved_flag = _check_reserved_flag(tok)
        if reserved_flag is not None:
            return _fail(
                "THC-CLI-RESERVED",
                f'แฟล็ก "{reserved_flag}" จองไว้สำหรับรุ่นถัดไปและยังไม่เปิดใช้งานในรุ่น v{__version__}',
                "ใช้ thc --help เพื่อดูแฟล็กที่รองรับในรุ่นปัจจุบัน",
            )

        if tok.startswith("-") and tok != "-":
            return _fail(
                "THC-CLI-USAGE",
                f'ไม่รู้จักตัวเลือก "{tok}"',
                "ใช้ thc --help เพื่อดูรายการตัวเลือกที่รองรับ หรือใช้ -- คั่นก่อนชื่อไฟล์ที่ขึ้นต้นด้วย -",
            )

        # Positional argument (or subcommand if command not yet determined)
        if not parsed.command:
            if tok in RESERVED_COMMANDS:
                return _fail(
                    "THC-CLI-RESERVED",
                    f'คำสั่งย่อย "{tok}" จองไว้สำหรับรุ่นถัดไปและยังไม่เปิดใช้งานในรุ่น v{__version__}',
                    "ใช้ thc --help เพื่อดูคำสั่งที่รองรับในรุ่นปัจจุบัน (run, check, repl, version, doctor)",
                )
            if tok in SUBCOMMANDS:
                parsed.command = tok
                idx += 1
                continue
            # Shorthand: thc [options] <file.thc | -> [args...]
            parsed.command = "run"
            parsed.target = tok
            idx += 1
            continue

        if parsed.command == "run" and parsed.target is None:
            parsed.target = tok
            idx += 1
            continue

        positional.append(tok)
        idx += 1

    # Attach positionals captured after '--'
    if positional:
        if not parsed.command:
            parsed.command = "run"
        if parsed.command in ("run", "check"):
            if parsed.target is None:
                parsed.target = positional[0]
                parsed.script_args.extend(positional[1:])
            else:
                parsed.script_args.extend(positional)
        else:
            parsed.script_args.extend(positional)

    # Finalize command when only flags were supplied
    if parsed.show_help or parsed.command == "help":
        parsed.show_help = True
        return parsed

    if parsed.show_version:
        parsed.command = "version"
        return parsed

    if not parsed.command:
        if parsed.code is not None:
            parsed.command = "run"
        else:
            parsed.command = "repl"

    # Per-command validation
    if parsed.command == "version":
        if parsed.script_args or parsed.code is not None or parsed.timeout is not None or parsed.no_input or parsed.allow_net_explicit:
            return _fail(
                "THC-CLI-USAGE",
                "คำสั่ง version รองรับเฉพาะตัวเลือก --json และ --help เท่านั้น",
                "ตัวอย่างการใช้งาน: thc version หรือ thc version --json",
            )
        return parsed

    if parsed.command == "doctor":
        if parsed.script_args or parsed.code is not None or parsed.timeout is not None or parsed.no_input or parsed.allow_net_explicit:
            return _fail(
                "THC-CLI-USAGE",
                "คำสั่ง doctor รองรับเฉพาะตัวเลือก --json และ --help เท่านั้น",
                "ตัวอย่างการใช้งาน: thc doctor หรือ thc doctor --json",
            )
        return parsed

    if parsed.command == "repl":
        if parsed.json_mode:
            return _fail(
                "THC-CLI-USAGE",
                "คำสั่ง repl ไม่รองรับตัวเลือก --json",
                "ใช้ --json กับคำสั่ง run, check, version หรือ doctor เท่านั้น",
            )
        if parsed.timeout is not None:
            return _fail(
                "THC-CLI-USAGE",
                "คำสั่ง repl ไม่รองรับตัวเลือก --timeout",
                "ใช้ --timeout กับคำสั่ง run หรือ check เท่านั้น",
            )
        if parsed.allow_net_explicit:
            return _fail(
                "THC-CLI-USAGE",
                "คำสั่ง repl ไม่รองรับตัวเลือก --allow-net",
                "ใช้ --allow-net กับคำสั่ง run เท่านั้น",
            )
        if parsed.code is not None or parsed.target is not None or parsed.script_args:
            return _fail(
                "THC-CLI-USAGE",
                "คำสั่ง repl ไม่รับพาธไฟล์หรือตัวเลือก -c/--code",
                "ใช้ thc run <ไฟล์.thc> หรือ thc -c '<โค้ด>' เพื่อรันสคริปต์",
            )
        return parsed

    if parsed.command == "check":
        if parsed.no_input:
            return _fail(
                "THC-CLI-USAGE",
                "คำสั่ง check ไม่รองรับตัวเลือก --no-input",
                "ใช้ --no-input กับคำสั่ง run หรือ repl เท่านั้น",
            )
        if parsed.allow_net_explicit:
            return _fail(
                "THC-CLI-USAGE",
                "คำสั่ง check ไม่รองรับตัวเลือก --allow-net",
                "ใช้ --allow-net กับคำสั่ง run เท่านั้น",
            )
        if parsed.target is not None and parsed.code is not None:
            return _fail(
                "THC-CLI-USAGE",
                "ไม่สามารถระบุทั้งไฟล์ .thc และแฟล็ก -c/--code พร้อมกันได้",
                "เลือกอย่างใดอย่างหนึ่ง เช่น thc check example.thc หรือ thc check -",
            )
        if parsed.target is None and parsed.code is None:
            return _fail(
                "THC-CLI-USAGE",
                "คำสั่ง check ต้องระบุพาธไฟล์ .thc หรือ '-' เพื่ออ่านจาก stdin",
                "ตัวอย่างการใช้งาน: thc check example.thc หรือ thc check --json example.thc",
            )
        if parsed.script_args:
            return _fail(
                "THC-CLI-USAGE",
                f'คำสั่ง check รับไฟล์เป้าหมายได้เพียง 1 รายการ (พบเกิน: "{parsed.script_args[0]}")',
                "ตัวอย่างการใช้งาน: thc check example.thc",
            )
        return parsed

    if parsed.command == "run":
        if parsed.target is not None and parsed.code is not None:
            return _fail(
                "THC-CLI-USAGE",
                "ไม่สามารถระบุทั้งไฟล์ .thc และแฟล็ก -c/--code พร้อมกันได้",
                "เลือกอย่างใดอย่างหนึ่ง เช่น thc run example.thc หรือ thc -c 'แสดง(1)'",
            )
        if parsed.target is None and parsed.code is None:
            return _fail(
                "THC-CLI-USAGE",
                "คำสั่ง run ต้องระบุพาธไฟล์ .thc, '-' (stdin) หรือแฟล็ก -c/--code",
                "ตัวอย่างการใช้งาน: thc run example.thc หรือ thc run -",
            )
        return parsed

    return parsed


def _build_check_json_payload(
    *,
    exit_code: int,
    target: str | None,
    diagnostics: Sequence[dict[str, Any]],
    max_items: int = MAX_JSON_DIAGNOSTICS,
) -> dict[str, Any]:
    """Build ``thc check --json`` payload with v1.0.2 Additive summary/truncation fields."""
    all_diags = list(diagnostics)
    shown_diags = all_diags[:max_items]
    suppressed_diags = all_diags[max_items:]

    error_count = 0
    warning_count = 0
    stage_counts: dict[str, int] = {}
    for item in all_diags:
        sev = str(item.get("severity", "error")).lower()
        if sev == "warning":
            warning_count += 1
        elif sev == "error":
            error_count += 1
        stage = str(item.get("stage", "unknown"))
        stage_counts[stage] = stage_counts.get(stage, 0) + 1

    suppressed_codes: list[str] = []
    seen_suppressed: set[str] = set()
    for item in suppressed_diags:
        code = str(item.get("code", ""))
        if code and code not in seen_suppressed:
            seen_suppressed.add(code)
            suppressed_codes.append(code)

    return {
        "schema_version": CLI_CONTRACT_VERSION,
        "command": "check",
        "ok": exit_code == EXIT_OK,
        "exit_code": exit_code,
        "target": target,
        "summary": {
            "total": len(all_diags),
            "shown": len(shown_diags),
            "suppressed": len(suppressed_diags),
            "errors": error_count,
            "warnings": warning_count,
            "stages": stage_counts,
        },
        "truncated": len(suppressed_diags) > 0,
        "suppressed_codes": suppressed_codes,
        "diagnostics": shown_diags,
    }


def _emit_cli_error(
    *,
    code: str,
    message: str,
    hint: str,
    command: str,
    target: str | None,
    exit_code: int,
    json_mode: bool,
    out_stream: TextIO,
    err_stream: TextIO,
) -> int:
    if json_mode:
        diag = make_cli_diagnostic(
            code=code,
            stage="cli",
            message=message,
            hint=hint,
            file=target,
        )
        if command == "check":
            payload = _build_check_json_payload(
                exit_code=exit_code,
                target=target,
                diagnostics=[diag],
            )
        else:
            payload = {
                "schema_version": CLI_CONTRACT_VERSION,
                "command": command or "cli",
                "ok": False,
                "exit_code": exit_code,
                "target": target,
                "diagnostics": [diag],
            }
        _write_json(out_stream, payload)
        return exit_code

    err_stream.write(f"ข้อผิดพลาด [CLI {code}] {message}\n  คำแนะนำ: {hint}\n")
    err_stream.flush()
    return exit_code


def _read_stdin_source(
    in_stream: TextIO,
) -> tuple[str | None, str | None]:
    """Read UTF-8 source text from ``in_stream`` and strip leading UTF-8 BOM."""
    try:
        raw = in_stream.read()
    except UnicodeDecodeError as exc:
        return None, f"ไม่สามารถอ่านข้อมูลจาก stdin เป็น UTF-8 ได้ (ตำแหน่งไบต์ {exc.start})"
    except OSError as exc:
        return None, f"ไม่สามารถอ่านข้อมูลจาก stdin ได้: {exc.strerror or exc}"
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in raw):
        return None, "พบอักขระ UTF-16 surrogate ที่ไม่ถูกต้องในข้อมูล stdin"
    if raw.startswith("\ufeff"):
        raw = raw[1:]
    return raw, None


def main(
    argv: Sequence[str] | None = None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    """CLI entry point returning a cross-platform integer exit code (0/64/65/66/70/71/101/124)."""
    using_std_streams = stdin is None and stdout is None and stderr is None
    if using_std_streams:
        _configure_utf8_streams()

    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    err_stream = stderr if stderr is not None else sys.stderr

    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    parsed = _parse_argv(raw_argv)

    if parsed.error_code is not None:
        return _emit_cli_error(
            code=parsed.error_code,
            message=parsed.error_message or "เรียกใช้คำสั่งไม่ถูกต้อง",
            hint=parsed.error_hint or "ใช้ thc --help เพื่อดูวิธีใช้งาน",
            command=parsed.command or "cli",
            target=parsed.target,
            exit_code=EXIT_USAGE_ERROR,
            json_mode=parsed.json_mode,
            out_stream=out_stream,
            err_stream=err_stream,
        )

    if parsed.show_help:
        out_stream.write(_HELP_TEXT)
        out_stream.flush()
        return EXIT_OK

    if parsed.command == "version":
        if parsed.json_mode:
            _write_json(out_stream, _build_version_json())
        else:
            out_stream.write(_format_version_text() + "\n")
            out_stream.flush()
        return EXIT_OK

    if parsed.command == "doctor":
        env_map = os.environ if environ is None else environ
        report = _build_doctor_report(
            in_stream=in_stream,
            out_stream=out_stream,
            err_stream=err_stream,
            environ=env_map,
        )
        if parsed.json_mode:
            _write_json(out_stream, report)
        else:
            out_stream.write(_format_doctor_text(report))
            out_stream.flush()
        return EXIT_OK

    if parsed.command == "fmt":
        return _dispatch_fmt(
            parsed.subcommand_args,
            stdin=in_stream,
            stdout=out_stream,
            stderr=err_stream,
            environ=os.environ if environ is None else environ,
        )

    if parsed.command == "test":
        return _dispatch_test(
            parsed.subcommand_args,
            stdin=in_stream,
            stdout=out_stream,
            stderr=err_stream,
            environ=os.environ if environ is None else environ,
        )

    if parsed.command == "doctest":
        return _dispatch_doctest(
            parsed.subcommand_args,
            stdin=in_stream,
            stdout=out_stream,
            stderr=err_stream,
            environ=os.environ if environ is None else environ,
        )

    if parsed.command == "check_migrate":
        from thaicode.migrate import cli_check_migrate

        return cli_check_migrate(
            parsed.subcommand_args,
            stdin=in_stream,
            stdout=out_stream,
            stderr=err_stream,
            environ=os.environ if environ is None else environ,
        )

    if parsed.command == "repl":
        if parsed.no_input or not _is_tty(in_stream):
            reason = (
                "ไม่สามารถเปิดโหมดโต้ตอบ (REPL) เมื่อระบุตัวเลือก --no-input ได้"
                if parsed.no_input
                else "ไม่สามารถเปิดโหมดโต้ตอบ (REPL) เมื่อ stdin ไม่ใช่เทอร์มินัล (TTY) ได้"
            )
            return _emit_cli_error(
                code="THC-CLI-NON-INTERACTIVE",
                message=reason,
                hint="ใช้ thc run <ไฟล์.thc>, thc run - (อ่านจาก stdin) หรือ thc -c '<โค้ด>' แทน",
                command="repl",
                target=None,
                exit_code=EXIT_USAGE_ERROR,
                json_mode=False,
                out_stream=out_stream,
                err_stream=err_stream,
            )

    if (
        sys.platform == "win32"
        and using_std_streams
        and parsed.command in ("run", "check")
        and parsed.timeout is not None
    ):
        from thaicode._win_sandbox import (
            run_supervised_with_job_object,
            should_use_win_job_supervisor,
        )

        env_map = os.environ if environ is None else environ
        if should_use_win_job_supervisor(
            command=parsed.command,
            timeout=parsed.timeout,
            using_std_streams=using_std_streams,
            environ=env_map,
        ):
            target_label = (
                "<command>"
                if parsed.code is not None
                else ("<stdin>" if parsed.target == "-" else parsed.target)
            )
            supervised_rc = run_supervised_with_job_object(
                raw_argv,
                timeout=parsed.timeout,
                command=parsed.command,
                target=target_label,
                json_mode=parsed.json_mode,
                out_stream=out_stream,
                err_stream=err_stream,
                emit_error=_emit_cli_error,
                environ=env_map,
                debug_internal=parsed.debug_internal,
            )
            if supervised_rc is not None:
                return supervised_rc

    use_color = should_use_color(
        err_stream,
        json_mode=parsed.json_mode,
        environ=environ,
    )
    vt_restore: tuple[int, int] | None = None
    if use_color and using_std_streams:
        vt_ready, vt_restore = _enable_windows_vt_mode(err_stream)
        if not vt_ready:
            use_color = False

    logger = logging.getLogger(INTERNAL_LOGGER_NAME)
    debug_handler: logging.Handler | None = None
    prev_level = logger.level
    prev_propagate = logger.propagate

    if parsed.debug_internal:
        debug_handler = logging.StreamHandler(err_stream)
        debug_handler.setLevel(logging.DEBUG)
        debug_handler.setFormatter(
            logging.Formatter("%(levelname)s [%(name)s] %(message)s")
        )
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        logger.addHandler(debug_handler)

    try:
        if parsed.command == "repl":
            runner = Runner(
                stdout=out_stream,
                stderr=err_stream,
                debug_internal=parsed.debug_internal,
                logger=logger,
                is_repl=True,
                use_color=use_color,
            )
            return runner.run_repl(stdin=in_stream, version=__version__)

        if parsed.command == "check":
            runner = Runner(
                stdout=out_stream,
                stderr=err_stream,
                debug_internal=parsed.debug_internal,
                logger=logger,
                is_repl=False,
                timeout=parsed.timeout,
                use_color=use_color,
                suppress_stderr_diagnostics=parsed.json_mode,
            )
            if parsed.code is not None:
                target_label = "<command>"
                exit_code = runner.check_text(parsed.code, filename=target_label)
            elif parsed.target == "-":
                target_label = "<stdin>"
                source_text, read_err = _read_stdin_source(in_stream)
                if source_text is None:
                    return _emit_cli_error(
                        code="THC-IO-UTF8",
                        message=read_err or "ไม่สามารถอ่านข้อมูลจาก stdin ได้",
                        hint="ส่งข้อมูลซอร์สโค้ด .thc เป็น UTF-8 ทาง stdin แล้วลองใหม่",
                        command="check",
                        target=target_label,
                        exit_code=EXIT_IO_ERROR,
                        json_mode=parsed.json_mode,
                        out_stream=out_stream,
                        err_stream=err_stream,
                    )
                exit_code = runner.check_text(source_text, filename=target_label)
            else:
                assert parsed.target is not None
                target_label = parsed.target
                exit_code = runner.check_file(parsed.target)

            if parsed.json_mode:
                _write_json(
                    out_stream,
                    _build_check_json_payload(
                        exit_code=exit_code,
                        target=target_label,
                        diagnostics=runner.last_diagnostics,
                    ),
                )
            return exit_code

        # command == "run"
        capture_out = io.StringIO() if parsed.json_mode else out_stream
        capture_err = io.StringIO() if parsed.json_mode else err_stream
        runner = Runner(
            stdout=capture_out,
            stderr=capture_err,
            debug_internal=parsed.debug_internal,
            logger=logger,
            is_repl=False,
            timeout=parsed.timeout,
            no_input=parsed.no_input,
            net_policy=parsed.allow_net_policy,
            use_color=use_color,
            suppress_stderr_diagnostics=parsed.json_mode,
        )

        if parsed.code is not None:
            target_label = "<command>"
            exit_code = runner.run_text(parsed.code, filename=target_label, echo_expr=False)
        elif parsed.target == "-":
            target_label = "<stdin>"
            source_text, read_err = _read_stdin_source(in_stream)
            if source_text is None:
                return _emit_cli_error(
                    code="THC-IO-UTF8",
                    message=read_err or "ไม่สามารถอ่านข้อมูลจาก stdin ได้",
                    hint="ส่งข้อมูลซอร์สโค้ด .thc เป็น UTF-8 ทาง stdin แล้วลองใหม่",
                    command="run",
                    target=target_label,
                    exit_code=EXIT_IO_ERROR,
                    json_mode=parsed.json_mode,
                    out_stream=out_stream,
                    err_stream=err_stream,
                )
            exit_code = runner.run_text(source_text, filename=target_label, echo_expr=False)
        else:
            assert parsed.target is not None
            target_label = parsed.target
            exit_code = runner.run_file(parsed.target)

        if parsed.json_mode:
            assert isinstance(capture_out, io.StringIO)
            assert isinstance(capture_err, io.StringIO)
            _write_json(
                out_stream,
                {
                    "schema_version": CLI_CONTRACT_VERSION,
                    "command": "run",
                    "ok": exit_code == EXIT_OK,
                    "exit_code": exit_code,
                    "target": target_label,
                    "stdout": capture_out.getvalue(),
                    "stderr": capture_err.getvalue(),
                    "diagnostics": runner.last_diagnostics,
                },
            )
        return exit_code
    finally:
        _restore_windows_vt_mode(vt_restore)
        if debug_handler is not None:
            logger.removeHandler(debug_handler)
            logger.setLevel(prev_level)
            logger.propagate = prev_propagate


def _dispatch_fmt(
    args: Sequence[str],
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    environ: Mapping[str, str],
) -> int:
    try:
        from thaicode.formatter import cli_fmt
    except ImportError:
        return _emit_cli_error(
            code="THC-CLI-UNAVAILABLE",
            message="โมดูลจัดรูปแบบโค้ด (thc fmt) ยังไม่พร้อมใช้งาน",
            hint="ตรวจสอบการติดตั้งแพ็กเกจ thaicode.formatter",
            command="fmt",
            target=None,
            exit_code=EXIT_USAGE_ERROR,
            json_mode="--json" in args,
            out_stream=stdout,
            err_stream=stderr,
        )
    return cli_fmt(args, stdin=stdin, stdout=stdout, stderr=stderr, environ=environ)


def _dispatch_test(
    args: Sequence[str],
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    environ: Mapping[str, str],
) -> int:
    try:
        from thaicode.testing import cli_test
    except ImportError:
        return _emit_cli_error(
            code="THC-CLI-UNAVAILABLE",
            message="โมดูลรันเทสต์ (thc test) ยังไม่พร้อมใช้งาน",
            hint="ตรวจสอบการติดตั้งแพ็กเกจ thaicode.testing",
            command="test",
            target=None,
            exit_code=EXIT_USAGE_ERROR,
            json_mode="--json" in args,
            out_stream=stdout,
            err_stream=stderr,
        )
    return cli_test(args, stdin=stdin, stdout=stdout, stderr=stderr, environ=environ)


def _dispatch_doctest(
    args: Sequence[str],
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    environ: Mapping[str, str],
) -> int:
    try:
        from thaicode.doctest import cli_doctest
    except ImportError:
        return _emit_cli_error(
            code="THC-CLI-UNAVAILABLE",
            message="โมดูลตรวจตัวอย่างเอกสาร (thc doctest) ยังไม่พร้อมใช้งาน",
            hint="ตรวจสอบการติดตั้งแพ็กเกจ thaicode.doctest",
            command="doctest",
            target=None,
            exit_code=EXIT_USAGE_ERROR,
            json_mode="--json" in args,
            out_stream=stdout,
            err_stream=stderr,
        )
    return cli_doctest(args, stdin=stdin, stdout=stdout, stderr=stderr, environ=environ)


if __name__ == "__main__":
    raise SystemExit(main())
