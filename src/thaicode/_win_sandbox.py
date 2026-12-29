"""Zero-Dependency Windows Job Objects Supervisor for ``thc --timeout`` (v1.0.1).

Engages ONLY on Windows (``sys.platform == "win32"``), ONLY when ``--timeout``
is explicitly specified on top-level ``run`` or ``check`` CLI invocations, and
ONLY once per execution tree (guarded by ``_THAICODE_SUPERVISED=1``).

Security & Contract Guarantees:
- Sets ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` (0x2000) and
  ``JOB_OBJECT_LIMIT_JOB_MEMORY`` (0x0200, default ``512 MiB``).
- NEVER sets ``JOB_OBJECT_LIMIT_JOB_TIME`` or ``JOB_OBJECT_LIMIT_PROCESS_TIME``
  (wall-clock timeout is enforced strictly via ``WaitForSingleObject`` +
  ``TerminateJobObject``).
- Race-free process assignment via ``CreateProcessW(..., CREATE_SUSPENDED)`` ->
  ``AssignProcessToJobObject`` -> ``ResumeThread``.
- Supports both ``python -B -X utf8 -m thaicode`` and PyInstaller frozen
  ``thc.exe`` (``getattr(sys, "frozen", False)``).
- Preserves CLI Contract v1.0 output streams, UTF-8 No-BOM JSON, and exit codes
  (``124`` on timeout, ``71`` on OS/memory limit).
"""

from __future__ import annotations

import ctypes
import math
import os
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from typing import Any, Callable, TextIO

from thaicode.diagnostics import (
    EXIT_CODE_ERROR,
    EXIT_INTERNAL_ERROR,
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_OS_ERROR,
    EXIT_PANIC,
    EXIT_RUNTIME_ERROR,
    EXIT_TIMEOUT,
    EXIT_USAGE_ERROR,
)

CLI_CONTRACT_EXIT_CODES: frozenset[int] = frozenset(
    {
        EXIT_OK,
        EXIT_USAGE_ERROR,
        EXIT_CODE_ERROR,
        EXIT_IO_ERROR,
        EXIT_INTERNAL_ERROR,
        EXIT_OS_ERROR,
        EXIT_PANIC,
        EXIT_TIMEOUT,
    }
)

SUPERVISED_ENV_KEY: str = "_THAICODE_SUPERVISED"
JOB_MEMORY_OVERRIDE_ENV_KEY: str = "THAICODE_JOB_MEMORY_MB"
DEFAULT_JOB_MEMORY_MB: int = 512
MIN_JOB_MEMORY_MB: int = 32
MAX_JOB_MEMORY_MB: int = 65_536

# Win32 Constants
CREATE_SUSPENDED: int = 0x00000004
CREATE_UNICODE_ENVIRONMENT: int = 0x00000400

JobObjectExtendedLimitInformation: int = 9
JOB_OBJECT_LIMIT_JOB_MEMORY: int = 0x00000200
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: int = 0x00002000

WAIT_OBJECT_0: int = 0x00000000
WAIT_TIMEOUT: int = 0x00000102
WAIT_FAILED: int = 0xFFFFFFFF

STATUS_NO_MEMORY: int = 0xC0000017
STATUS_COMMITMENT_LIMIT: int = 0xC000012D

_INVALID_HANDLE_VALUE: int = ctypes.c_void_p(-1).value or -1


# ---------------------------------------------------------------------------
# 64-bit safe Win32 Job Object & Process ctypes Structures
# ---------------------------------------------------------------------------


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("lpReserved", ctypes.c_wchar_p),
        ("lpDesktop", ctypes.c_wchar_p),
        ("lpTitle", ctypes.c_wchar_p),
        ("dwX", ctypes.c_uint32),
        ("dwY", ctypes.c_uint32),
        ("dwXSize", ctypes.c_uint32),
        ("dwYSize", ctypes.c_uint32),
        ("dwXCountChars", ctypes.c_uint32),
        ("dwYCountChars", ctypes.c_uint32),
        ("dwFillAttribute", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("wShowWindow", ctypes.c_uint16),
        ("cbReserved2", ctypes.c_uint16),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", ctypes.c_void_p),
        ("hStdOutput", ctypes.c_void_p),
        ("hStdError", ctypes.c_void_p),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", ctypes.c_void_p),
        ("hThread", ctypes.c_void_p),
        ("dwProcessId", ctypes.c_uint32),
        ("dwThreadId", ctypes.c_uint32),
    ]


def _get_configured_kernel32() -> Any:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.SetInformationJobObject.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    kernel32.SetInformationJobObject.restype = ctypes.c_int
    kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.AssignProcessToJobObject.restype = ctypes.c_int
    kernel32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.TerminateJobObject.restype = ctypes.c_int
    kernel32.CreateProcessW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.POINTER(STARTUPINFOW),
        ctypes.POINTER(PROCESS_INFORMATION),
    ]
    kernel32.CreateProcessW.restype = ctypes.c_int
    kernel32.ResumeThread.argtypes = [ctypes.c_void_p]
    kernel32.ResumeThread.restype = ctypes.c_uint32
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.WaitForSingleObject.restype = ctypes.c_uint32
    kernel32.GetExitCodeProcess.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    kernel32.GetExitCodeProcess.restype = ctypes.c_int
    kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.TerminateProcess.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    return kernel32


def resolve_job_memory_limit_bytes(
    environ: Mapping[str, str] | None = None,
) -> int:
    """Resolve the Job Object memory cap in bytes (default ``512 MiB``)."""
    env = os.environ if environ is None else environ
    raw = env.get(JOB_MEMORY_OVERRIDE_ENV_KEY, "").strip()
    mb = DEFAULT_JOB_MEMORY_MB
    if raw:
        try:
            parsed = int(raw)
            if MIN_JOB_MEMORY_MB <= parsed <= MAX_JOB_MEMORY_MB:
                mb = parsed
        except ValueError:
            pass
    return mb * 1024 * 1024


def should_use_win_job_supervisor(
    *,
    command: str,
    timeout: float | None,
    using_std_streams: bool,
    environ: Mapping[str, str] | None = None,
) -> bool:
    """Return True if this top-level CLI call should be supervised by a Win32 Job Object."""
    if sys.platform != "win32":
        return False
    if not using_std_streams:
        return False
    if command not in ("run", "check") or timeout is None:
        return False
    env = os.environ if environ is None else environ
    if env.get(SUPERVISED_ENV_KEY) == "1":
        return False
    if env.get("THAICODE_DISABLE_JOB_OBJECT", "").strip() in {"1", "true", "TRUE"}:
        return False
    return True


def build_supervised_child_argv(raw_argv: Sequence[str]) -> list[str]:
    """Build the command-line argv for the supervised worker subprocess."""
    if getattr(sys, "frozen", False):
        return [sys.executable, *raw_argv]
    return [sys.executable, "-B", "-X", "utf8", "-m", "thaicode", *raw_argv]


def _build_unicode_env_block(env_map: Mapping[str, str]) -> ctypes.Array[ctypes.c_wchar]:
    """Build a Win32 ``CREATE_UNICODE_ENVIRONMENT`` double-NUL terminated block."""
    items = sorted(env_map.items(), key=lambda kv: kv[0].upper())
    payload = "\0".join(f"{k}={v}" for k, v in items if k and "\0" not in k and "\0" not in v)
    return ctypes.create_unicode_buffer(payload + "\0\0")


def _is_valid_handle(handle: Any) -> bool:
    return bool(handle) and int(handle) != _INVALID_HANDLE_VALUE


def run_supervised_with_job_object(
    raw_argv: Sequence[str],
    *,
    timeout: float,
    command: str,
    target: str | None,
    json_mode: bool,
    out_stream: TextIO,
    err_stream: TextIO,
    emit_error: Callable[..., int],
    environ: Mapping[str, str] | None = None,
    debug_internal: bool = False,
) -> int | None:
    """Run the CLI invocation inside a Win32 Job Object enforcing wall-clock & memory caps.

    Returns the integer exit code when supervision completed cleanly, or
    ``None`` if Win32 Job Object creation/assignment is unavailable in the
    current host environment (signaling caller to fall back to in-process
    cooperative execution).
    """
    if sys.platform != "win32":
        return None

    env_map = dict(os.environ if environ is None else environ)
    env_map[SUPERVISED_ENV_KEY] = "1"
    env_map.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    env_map.setdefault("PYTHONUTF8", "1")

    child_argv = build_supervised_child_argv(raw_argv)
    cmd_line_str = subprocess.list2cmdline(child_argv)
    cmd_buf = ctypes.create_unicode_buffer(cmd_line_str)
    env_buf = _build_unicode_env_block(env_map)

    memory_limit_bytes = resolve_job_memory_limit_bytes(env_map)
    kernel32 = _get_configured_kernel32()

    h_job = kernel32.CreateJobObjectW(None, None)
    if not _is_valid_handle(h_job):
        return None

    h_process: Any = None
    h_thread: Any = None
    try:
        limit_info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        limit_info.BasicLimitInformation.LimitFlags = (
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_JOB_MEMORY
        )
        limit_info.JobMemoryLimit = memory_limit_bytes

        ok_set = kernel32.SetInformationJobObject(
            h_job,
            JobObjectExtendedLimitInformation,
            ctypes.byref(limit_info),
            ctypes.sizeof(limit_info),
        )
        if not ok_set:
            return None

        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(STARTUPINFOW)
        pi = PROCESS_INFORMATION()

        t0 = time.monotonic()
        ok_create = kernel32.CreateProcessW(
            None,
            cmd_buf,
            None,
            None,
            1,  # bInheritHandles = TRUE (preserve stdin/stdout/stderr pipes)
            CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT,
            ctypes.byref(env_buf),
            None,
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        if not ok_create:
            return None

        h_process = pi.hProcess
        h_thread = pi.hThread

        if not kernel32.AssignProcessToJobObject(h_job, h_process):
            # Restricted host job without nested-job permission -> kill suspended child & fall back
            kernel32.TerminateProcess(h_process, 1)
            if debug_internal:
                err_code = ctypes.get_last_error()
                err_stream.write(
                    f"[DEBUG-INTERNAL] AssignProcessToJobObject failed (winerr={err_code}); "
                    "falling back to cooperative timeout\n"
                )
                err_stream.flush()
            return None

        if kernel32.ResumeThread(h_thread) == 0xFFFFFFFF:
            kernel32.TerminateJobObject(h_job, EXIT_OS_ERROR)
            return None

        # Close main thread handle immediately after resume
        kernel32.CloseHandle(h_thread)
        h_thread = None

        # Interruptible wait slices (<= 200 ms) so Ctrl+C / KeyboardInterrupt is responsive
        # while maintaining strict wall-clock timeout enforcement.
        wait_rc = WAIT_TIMEOUT
        try:
            while True:
                remaining_sec = timeout - (time.monotonic() - t0)
                if remaining_sec <= 0.0:
                    wait_rc = WAIT_TIMEOUT
                    break
                slice_ms = max(1, min(200, int(math.ceil(remaining_sec * 1000.0))))
                wait_rc = kernel32.WaitForSingleObject(h_process, slice_ms)
                if wait_rc != WAIT_TIMEOUT:
                    break
        except KeyboardInterrupt:
            kernel32.TerminateJobObject(h_job, EXIT_RUNTIME_ERROR)
            kernel32.WaitForSingleObject(h_process, 2000)
            if json_mode:
                return emit_error(
                    code="THC-CLI-INTERRUPTED",
                    message="ยกเลิกการทำงานโดยผู้ใช้ (KeyboardInterrupt)",
                    hint="กดรันใหม่อีกครั้งเมื่อพร้อม",
                    command=command,
                    target=target,
                    exit_code=EXIT_RUNTIME_ERROR,
                    json_mode=True,
                    out_stream=out_stream,
                    err_stream=err_stream,
                )
            err_stream.write("ยกเลิกการทำงานโดยผู้ใช้ (KeyboardInterrupt)\n")
            err_stream.flush()
            return EXIT_RUNTIME_ERROR
        if wait_rc == WAIT_TIMEOUT:
            kernel32.TerminateJobObject(h_job, EXIT_TIMEOUT)
            kernel32.WaitForSingleObject(h_process, 2000)
            return emit_error(
                code="THC-CLI-TIMEOUT",
                message=f"หมดเวลาการทำงานเกินกำหนด ({timeout:g} วินาที)",
                hint="ตรวจสอบโค้ดว่ามีลูปไม่รู้จบหรือไม่ หรือเพิ่มค่า --timeout",
                command=command,
                target=target,
                exit_code=EXIT_TIMEOUT,
                json_mode=json_mode,
                out_stream=out_stream,
                err_stream=err_stream,
            )

        if wait_rc != WAIT_OBJECT_0:
            kernel32.TerminateJobObject(h_job, EXIT_OS_ERROR)
            return emit_error(
                code="THC-OS-SUPERVISOR",
                message="ระบบควบคุมโปรเซส (Windows Job Object) หยุดทำงานผิดปกติ",
                hint="ลองรันใหม่อีกครั้งหรือรันพร้อม --debug-internal เพื่อตรวจสอบ",
                command=command,
                target=target,
                exit_code=EXIT_OS_ERROR,
                json_mode=json_mode,
                out_stream=out_stream,
                err_stream=err_stream,
            )

        raw_exit = ctypes.c_uint32(0)
        if not kernel32.GetExitCodeProcess(h_process, ctypes.byref(raw_exit)):
            return EXIT_OS_ERROR

        child_rc = int(raw_exit.value)
        if child_rc in (STATUS_NO_MEMORY, STATUS_COMMITMENT_LIMIT):
            mb = memory_limit_bytes // (1024 * 1024)
            return emit_error(
                code="THC-OS-MEMORY",
                message=f"ใช้หน่วยความจำเกินขีดจำกัดที่กำหนด ({mb} MiB)",
                hint="ลดขนาดข้อมูลหรือโครงสร้างที่สร้างในหน่วยความจำแล้วลองใหม่อีกครั้ง",
                command=command,
                target=target,
                exit_code=EXIT_OS_ERROR,
                json_mode=json_mode,
                out_stream=out_stream,
                err_stream=err_stream,
            )

        if child_rc not in CLI_CONTRACT_EXIT_CODES:
            return emit_error(
                code="THC-OS-CRASH",
                message=f"โปรเซสลูกยุติการทำงานผิดปกติในระดับระบบปฏิบัติการ (รหัส 0x{child_rc:08X})",
                hint="ตรวจสอบทรัพยากรหน่วยความจำหรือรันซ้ำพร้อม --debug-internal",
                command=command,
                target=target,
                exit_code=EXIT_OS_ERROR,
                json_mode=json_mode,
                out_stream=out_stream,
                err_stream=err_stream,
            )

        return child_rc
    finally:
        if _is_valid_handle(h_thread):
            kernel32.CloseHandle(h_thread)
        if _is_valid_handle(h_process):
            kernel32.CloseHandle(h_process)
        if _is_valid_handle(h_job):
            kernel32.CloseHandle(h_job)
