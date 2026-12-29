"""One-way Graceful Shutdown State Machine (S0–S7 + S_FORCE_ABORT) & Win32 Console Ctrl Handler (v1.1.0).

Zero-Dependency implementation conforming to ``references/playbook-01-bytes-resource-http-windows-io.md``:
- Keeps ``SIGINT`` + private ``kernel32.SetConsoleCtrlHandler`` for ``CTRL_CLOSE_EVENT``.
- Handler ONLY sets an atomic ``threading.Event`` flag (never acquires locks or calls ``httpd.shutdown()``).
- Never loads ``gdi32.dll`` / ``user32.dll`` and never calls ``PyThreadState_SetAsyncExc``.
- ``FAST_CLOSE_BUDGET_MS = 4500`` (< Windows 5000 ms termination limit).
"""

from __future__ import annotations

import ctypes
import signal
import sys
import threading
import time
from enum import Enum
from typing import Any

FAST_CLOSE_BUDGET_MS: int = 4_500
CTRL_C_EVENT: int = 0
CTRL_BREAK_EVENT: int = 1
CTRL_CLOSE_EVENT: int = 2


class ShutdownState(Enum):
    S0_RUNNING = "S0_RUNNING"
    S1_SIGNALLED = "S1_SIGNALLED"
    S2_STOP_ACCEPT = "S2_STOP_ACCEPT"
    S3_DRAINING = "S3_DRAINING"
    S4_INTERRUPT_DB = "S4_INTERRUPT_DB"
    S5_CHECKPOINT_WAL = "S5_CHECKPOINT_WAL"
    S6_CLOSE_ARENA = "S6_CLOSE_ARENA"
    S7_DONE = "S7_DONE"
    S_FORCE_ABORT = "S_FORCE_ABORT"


class ShutdownCoordinator:
    """Thread-safe one-way shutdown coordinator for HTTP servers."""

    def __init__(self, *, budget_ms: int = FAST_CLOSE_BUDGET_MS) -> None:
        self.event: threading.Event = threading.Event()
        self.state: ShutdownState = ShutdownState.S0_RUNNING
        self.budget_ms: int = budget_ms
        self._lock: threading.Lock = threading.Lock()
        self._trigger_reason: str | None = None
        self._win_handler_ref: Any = None
        self._prev_sigint: Any = None

    def trigger(self, reason: str = "signal") -> None:
        """Atomically signal shutdown (safe to call from signal / Win32 console handler)."""
        self._trigger_reason = reason
        self.event.set()

    def advance(self, next_state: ShutdownState) -> None:
        with self._lock:
            self.state = next_state

    def install_signal_handlers(self) -> None:
        """Install ``SIGINT`` and (on Windows) ``SetConsoleCtrlHandler`` safely."""
        if threading.current_thread() is threading.main_thread():
            try:
                self._prev_sigint = signal.getsignal(signal.SIGINT)
                signal.signal(signal.SIGINT, lambda _s, _f: self.trigger("SIGINT"))
            except (ValueError, OSError):
                pass

        if sys.platform == "win32":
            try:
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
                handler_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint32)  # type: ignore[attr-defined]

                def _ctrl_handler(ctrl_type: int) -> int:
                    if ctrl_type in (CTRL_C_EVENT, CTRL_BREAK_EVENT, CTRL_CLOSE_EVENT):
                        # Only set atomic event flag — NEVER lock or call httpd.shutdown()
                        self.event.set()
                        return 1
                    return 0

                self._win_handler_ref = handler_type(_ctrl_handler)
                kernel32.SetConsoleCtrlHandler.argtypes = [handler_type, ctypes.c_int]
                kernel32.SetConsoleCtrlHandler.restype = ctypes.c_int
                kernel32.SetConsoleCtrlHandler(self._win_handler_ref, 1)
            except (AttributeError, OSError, ValueError):
                self._win_handler_ref = None

    def uninstall_signal_handlers(self) -> None:
        if sys.platform == "win32" and self._win_handler_ref is not None:
            try:
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
                handler_type = type(self._win_handler_ref)
                kernel32.SetConsoleCtrlHandler.argtypes = [handler_type, ctypes.c_int]
                kernel32.SetConsoleCtrlHandler.restype = ctypes.c_int
                kernel32.SetConsoleCtrlHandler(self._win_handler_ref, 0)
            except (AttributeError, OSError, ValueError):
                pass
            self._win_handler_ref = None

        if self._prev_sigint is not None and threading.current_thread() is threading.main_thread():
            try:
                signal.signal(signal.SIGINT, self._prev_sigint)
            except (ValueError, OSError):
                pass
            self._prev_sigint = None

    def is_budget_exceeded(self, start_ns: int) -> bool:
        elapsed_ms = (time.monotonic_ns() - start_ns) / 1_000_000.0
        return elapsed_ms >= self.budget_ms
