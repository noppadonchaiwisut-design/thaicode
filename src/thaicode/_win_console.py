"""Zero-Dependency Win32 Thai REPL Line Editor for ThaiCode v1.0.1.

Provides:
- Pure-Python, cross-platform testable line editing and VT redraw primitives:
  - ``ThaiLineBuffer``: Thai combining-mark (``Mn``/``Me``) cluster navigation
    for Left/Right arrow keys, single Unicode code-point Backspace (so users can
    fix a mistyped Thai tone mark or above/below vowel without erasing the base
    consonant), cluster-aware Delete, Home/End, Ctrl+A/E/U/K, and Tab (4 spaces).
  - ``SurrogateAccumulator``: Reassembles UTF-16 surrogate pairs delivered by
    Win32 ``ReadConsoleInputW`` and discards orphan lone surrogates.
  - ``VTLineRenderer``: Visual-width-accurate redraws via ``\\r\\x1b[K`` /
    ``\\r\\x1b[J`` + ``\\x1b[{col}G`` computed with ``thaicode.text_width``
    (never emitting ``\\b`` across Thai combining marks).
  - ``LineEditorSession``: In-memory command history + key-event state machine.
- Thin 64-bit safe ``ctypes`` Win32 console driver (``Win32ThaiLineEditor``)
  using ``ReadConsoleInputW`` + ``WriteConsoleW`` with guaranteed console-mode
  restoration inside ``try...finally``. Safely degrades to ``False`` on
  non-Windows, Pyodide, non-TTY streams, legacy consoles without VT support, or
  when ``THAICODE_SIMPLE_REPL=1`` is set.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import sys
import unicodedata
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable

from thaicode.text_width import DEFAULT_TAB_WIDTH, text_display_width

_COMBINING_CATEGORIES: frozenset[str] = frozenset({"Mn", "Me"})
MAX_HISTORY_ENTRIES: int = 500

# Win32 Console Constants
STD_INPUT_HANDLE: int = -10
STD_OUTPUT_HANDLE: int = -11

ENABLE_PROCESSED_INPUT: int = 0x0001
ENABLE_LINE_INPUT: int = 0x0002
ENABLE_ECHO_INPUT: int = 0x0004
ENABLE_WINDOW_INPUT: int = 0x0008
ENABLE_EXTENDED_FLAGS: int = 0x0080
ENABLE_VIRTUAL_TERMINAL_INPUT: int = 0x0200
ENABLE_VIRTUAL_TERMINAL_PROCESSING: int = 0x0004

KEY_EVENT: int = 0x0001
WINDOW_BUFFER_SIZE_EVENT: int = 0x0004

# Control key state masks
RIGHT_ALT_PRESSED: int = 0x0001
LEFT_ALT_PRESSED: int = 0x0002
RIGHT_CTRL_PRESSED: int = 0x0004
LEFT_CTRL_PRESSED: int = 0x0008
CTRL_PRESSED_MASK: int = RIGHT_CTRL_PRESSED | LEFT_CTRL_PRESSED
ALT_PRESSED_MASK: int = RIGHT_ALT_PRESSED | LEFT_ALT_PRESSED

# Win32 Virtual-Key Codes
VK_BACK: int = 0x08
VK_TAB: int = 0x09
VK_RETURN: int = 0x0D
VK_ESCAPE: int = 0x1B
VK_END: int = 0x23
VK_HOME: int = 0x24
VK_LEFT: int = 0x25
VK_UP: int = 0x26
VK_RIGHT: int = 0x27
VK_DOWN: int = 0x28
VK_DELETE: int = 0x2E
VK_A: int = 0x41
VK_C: int = 0x43
VK_D: int = 0x44
VK_E: int = 0x45
VK_K: int = 0x4B
VK_U: int = 0x55
VK_Z: int = 0x5A

_INVALID_HANDLE_VALUE: int = ctypes.c_void_p(-1).value or -1


def is_combining_mark(ch: str) -> bool:
    """Return True if ``ch`` is a Unicode non-spacing or enclosing mark (``Mn``/``Me``).

    Uses ``unicodedata.category`` rather than ``unicodedata.combining`` because
    9 of 16 Thai ``Mn`` marks have canonical combining class 0.
    """
    return len(ch) == 1 and unicodedata.category(ch) in _COMBINING_CATEGORIES


class SurrogateAccumulator:
    """Reassembles UTF-16 surrogate pairs from Win32 ``WCHAR`` key events."""

    def __init__(self) -> None:
        self._high: int | None = None

    def reset(self) -> None:
        self._high = None

    def feed(self, ch: str) -> str | None:
        """Consume one UTF-16 unit and return a complete Unicode scalar or ``None``."""
        if not ch:
            return None
        code = ord(ch[0])
        if 0xD800 <= code <= 0xDBFF:
            self._high = code
            return None
        if 0xDC00 <= code <= 0xDFFF:
            if self._high is not None:
                scalar = 0x10000 + ((self._high - 0xD800) << 10) + (code - 0xDC00)
                self._high = None
                return chr(scalar)
            return None
        self._high = None
        return ch[0]


class ThaiLineBuffer:
    """Mutable single-line text buffer with Thai cluster navigation and 1-cp Backspace."""

    def __init__(self, initial: str = "") -> None:
        self.chars: list[str] = list(initial)
        self.cursor: int = len(self.chars)

    @property
    def text(self) -> str:
        return "".join(self.chars)

    @property
    def before_cursor(self) -> str:
        return "".join(self.chars[: self.cursor])

    def set_text(self, text: str) -> None:
        self.chars = [
            ch for ch in text if not (0xD800 <= ord(ch) <= 0xDFFF)
        ]
        self.cursor = len(self.chars)

    def insert(self, text: str) -> bool:
        """Insert clean Unicode scalar characters at the current cursor position."""
        filtered = [
            ch
            for ch in text
            if ord(ch) >= 0x20
            and ch != "\x7f"
            and not (0xD800 <= ord(ch) <= 0xDFFF)
        ]
        if not filtered:
            return False
        self.chars[self.cursor : self.cursor] = filtered
        self.cursor += len(filtered)
        return True

    def move_left(self) -> bool:
        """Move left across one full Thai combining cluster (base + trailing ``Mn``/``Me``)."""
        if self.cursor <= 0:
            return False
        self.cursor -= 1
        while self.cursor > 0 and is_combining_mark(self.chars[self.cursor]):
            self.cursor -= 1
        return True

    def move_right(self) -> bool:
        """Move right across one full Thai combining cluster (base + trailing ``Mn``/``Me``)."""
        n = len(self.chars)
        if self.cursor >= n:
            return False
        self.cursor += 1
        while self.cursor < n and is_combining_mark(self.chars[self.cursor]):
            self.cursor += 1
        return True

    def move_home(self) -> bool:
        if self.cursor == 0:
            return False
        self.cursor = 0
        return True

    def move_end(self) -> bool:
        n = len(self.chars)
        if self.cursor == n:
            return False
        self.cursor = n
        return True

    def backspace(self) -> bool:
        """Delete strictly 1 Unicode code point before cursor (Thai tone/vowel friendly)."""
        if self.cursor <= 0:
            return False
        self.cursor -= 1
        self.chars.pop(self.cursor)
        return True

    def delete_forward(self) -> bool:
        """Delete the character cluster at cursor (base + attached ``Mn``/``Me`` marks)."""
        n = len(self.chars)
        if self.cursor >= n:
            return False
        first = self.chars[self.cursor]
        end = self.cursor + 1
        if not is_combining_mark(first):
            while end < n and is_combining_mark(self.chars[end]):
                end += 1
        del self.chars[self.cursor : end]
        return True

    def kill_to_start(self) -> bool:
        if self.cursor <= 0:
            return False
        del self.chars[: self.cursor]
        self.cursor = 0
        return True

    def kill_to_end(self) -> bool:
        if self.cursor >= len(self.chars):
            return False
        del self.chars[self.cursor :]
        return True


class VTLineRenderer:
    """Computes exact VT redraw sequences using ``text_display_width`` (zero ``\\b``)."""

    def __init__(self, *, tab_width: int = DEFAULT_TAB_WIDTH) -> None:
        self.tab_width: int = tab_width
        self.prev_cursor_row: int = 0
        self.prev_total_rows: int = 1

    def reset(self) -> None:
        self.prev_cursor_row = 0
        self.prev_total_rows = 1

    def render(self, prompt: str, buf: ThaiLineBuffer, *, cols: int) -> str:
        """Return a VT escape sequence that redraws ``prompt + buf`` and positions cursor."""
        safe_cols = max(10, int(cols))
        prompt_w = text_display_width(prompt, tab_width=self.tab_width)
        full_text = buf.text
        before_text = buf.before_cursor

        full_extra = text_display_width(
            full_text,
            tab_width=self.tab_width,
            start_display_col=prompt_w + 1,
        )
        cursor_extra = text_display_width(
            before_text,
            tab_width=self.tab_width,
            start_display_col=prompt_w + 1,
        )
        total_w = prompt_w + full_extra
        cursor_w = prompt_w + cursor_extra

        parts: list[str] = []
        if self.prev_cursor_row > 0:
            parts.append(f"\x1b[{self.prev_cursor_row}A")

        # Fast path: single terminal row (previous & current fit strictly within safe_cols)
        if self.prev_total_rows <= 1 and total_w < safe_cols:
            target_col = cursor_w + 1
            parts.append(f"\r\x1b[K{prompt}{full_text}\r\x1b[{target_col}G")
            self.prev_cursor_row = 0
            self.prev_total_rows = 1
            return "".join(parts)

        # Multi-row wrapped path
        parts.append(f"\r\x1b[J{prompt}{full_text}")
        if total_w > 0 and (total_w % safe_cols) == 0:
            # Resolve VT100 deferred right-margin wrap deterministically
            parts.append(" \r")
        end_row = total_w // safe_cols
        cursor_row = cursor_w // safe_cols
        cursor_col = (cursor_w % safe_cols) + 1

        if end_row > cursor_row:
            parts.append(f"\x1b[{end_row - cursor_row}A")
        parts.append(f"\r\x1b[{cursor_col}G")

        self.prev_cursor_row = cursor_row
        self.prev_total_rows = max(1, end_row + 1)
        return "".join(parts)

    def finish_line(self) -> str:
        """Move past the bottom of the current rendered input block and emit CRLF."""
        parts: list[str] = []
        down = (self.prev_total_rows - 1) - self.prev_cursor_row
        if down > 0:
            parts.append(f"\x1b[{down}B")
        parts.append("\r\n")
        self.reset()
        return "".join(parts)


@dataclass(slots=True)
class KeyActionResult:
    """Outcome of handling one decoded key event inside ``LineEditorSession``."""

    status: str  # "continue" | "submit" | "eof" | "interrupt"
    dirty: bool = False
    line: str = ""


class LineEditorSession:
    """Stateful REPL line-editor session holding command history and key dispatch."""

    def __init__(
        self,
        *,
        max_history: int = MAX_HISTORY_ENTRIES,
        tab_width: int = DEFAULT_TAB_WIDTH,
    ) -> None:
        self.history: list[str] = []
        self.max_history: int = max(1, max_history)
        self.tab_width: int = tab_width

    def record_history(self, line: str) -> None:
        if not line.strip():
            return
        if self.history and self.history[-1] == line:
            return
        self.history.append(line)
        if len(self.history) > self.max_history:
            del self.history[: len(self.history) - self.max_history]

    def handle_key(
        self,
        *,
        buf: ThaiLineBuffer,
        state: dict[str, Any],
        vk: int,
        char: str,
        ctrl_state: int,
        repeat: int = 1,
    ) -> KeyActionResult:
        """Process one normalized key press (``bKeyDown=True``) against ``buf``."""
        count = max(1, min(64, int(repeat)))
        ctrl = bool(ctrl_state & CTRL_PRESSED_MASK)
        alt = bool(ctrl_state & ALT_PRESSED_MASK)
        # On Windows, AltGr sets LEFT_CTRL + RIGHT_ALT; treat printable Unicode as text input.
        is_altgr = bool(ctrl_state & LEFT_CTRL_PRESSED) and bool(
            ctrl_state & RIGHT_ALT_PRESSED
        )

        # Ctrl+C -> KeyboardInterrupt
        if char == "\x03" or (ctrl and not alt and vk == VK_C):
            return KeyActionResult(status="interrupt", dirty=False)

        # Enter -> Submit line
        if vk == VK_RETURN or char in ("\r", "\n"):
            line_text = buf.text
            self.record_history(line_text)
            return KeyActionResult(status="submit", dirty=False, line=line_text + "\n")

        # Ctrl+Z / Ctrl+D on empty line -> EOF
        if (
            char in ("\x1a", "\x04")
            or (ctrl and not alt and vk in (VK_Z, VK_D))
        ):
            if buf.text == "":
                return KeyActionResult(status="eof", dirty=False, line="")
            return KeyActionResult(status="continue", dirty=False)

        # Backspace -> delete 1 code point
        if vk == VK_BACK or char == "\x08":
            changed = False
            for _ in range(count):
                if buf.backspace():
                    changed = True
            return KeyActionResult(status="continue", dirty=changed)

        # Delete -> delete forward cluster
        if vk == VK_DELETE:
            changed = False
            for _ in range(count):
                if buf.delete_forward():
                    changed = True
            return KeyActionResult(status="continue", dirty=changed)

        # Left / Right -> cluster navigation
        if vk == VK_LEFT:
            changed = False
            for _ in range(count):
                if buf.move_left():
                    changed = True
            return KeyActionResult(status="continue", dirty=changed)

        if vk == VK_RIGHT:
            changed = False
            for _ in range(count):
                if buf.move_right():
                    changed = True
            return KeyActionResult(status="continue", dirty=changed)

        # Home / End / Ctrl+A / Ctrl+E
        if vk == VK_HOME or char == "\x01" or (ctrl and not alt and vk == VK_A):
            return KeyActionResult(status="continue", dirty=buf.move_home())

        if vk == VK_END or char == "\x05" or (ctrl and not alt and vk == VK_E):
            return KeyActionResult(status="continue", dirty=buf.move_end())

        # Ctrl+U / Ctrl+K / Escape
        if char == "\x15" or (ctrl and not alt and vk == VK_U):
            return KeyActionResult(status="continue", dirty=buf.kill_to_start())

        if char == "\x0b" or (ctrl and not alt and vk == VK_K):
            return KeyActionResult(status="continue", dirty=buf.kill_to_end())

        if vk == VK_ESCAPE:
            if buf.text:
                buf.set_text("")
                return KeyActionResult(status="continue", dirty=True)
            return KeyActionResult(status="continue", dirty=False)

        # Up / Down -> History navigation
        if vk == VK_UP:
            if not self.history:
                return KeyActionResult(status="continue", dirty=False)
            h_idx: int = state["history_idx"]
            if h_idx == len(self.history):
                state["draft"] = buf.text
            if h_idx > 0:
                h_idx -= 1
                state["history_idx"] = h_idx
                buf.set_text(self.history[h_idx])
                return KeyActionResult(status="continue", dirty=True)
            return KeyActionResult(status="continue", dirty=False)

        if vk == VK_DOWN:
            h_idx = state["history_idx"]
            if h_idx < len(self.history):
                h_idx += 1
                state["history_idx"] = h_idx
                if h_idx == len(self.history):
                    buf.set_text(state["draft"])
                else:
                    buf.set_text(self.history[h_idx])
                return KeyActionResult(status="continue", dirty=True)
            return KeyActionResult(status="continue", dirty=False)

        # Tab -> insert 4 spaces (ThaiCode standard indentation)
        if vk == VK_TAB or char == "\t":
            changed = buf.insert(" " * (self.tab_width * count))
            return KeyActionResult(status="continue", dirty=changed)

        # Printable character (Thai IME / Kedmanee / Pattachote / ASCII / AltGr / astral)
        if char and ord(char[0]) >= 0x20 and char != "\x7f":
            if (ctrl and not is_altgr) and ord(char[0]) < 0x80:
                return KeyActionResult(status="continue", dirty=False)
            changed = buf.insert(char * count)
            return KeyActionResult(status="continue", dirty=changed)

        return KeyActionResult(status="continue", dirty=False)


# ---------------------------------------------------------------------------
# 64-bit safe Win32 Console ctypes Structures & Driver (Windows only at runtime)
# ---------------------------------------------------------------------------


class COORD(ctypes.Structure):
    _fields_ = [
        ("X", ctypes.c_int16),
        ("Y", ctypes.c_int16),
    ]


class SMALL_RECT(ctypes.Structure):
    _fields_ = [
        ("Left", ctypes.c_int16),
        ("Top", ctypes.c_int16),
        ("Right", ctypes.c_int16),
        ("Bottom", ctypes.c_int16),
    ]


class CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
    _fields_ = [
        ("dwSize", COORD),
        ("dwCursorPosition", COORD),
        ("wAttributes", ctypes.c_uint16),
        ("srWindow", SMALL_RECT),
        ("dwMaximumWindowSize", COORD),
    ]


class _UCharUnion(ctypes.Union):
    _fields_ = [
        # Win32 WCHAR is strictly 16-bit UTF-16 on every host OS (avoid 4-byte wchar_t on Linux/macOS)
        ("UnicodeChar", ctypes.c_uint16),
        ("AsciiChar", ctypes.c_char),
    ]


class KEY_EVENT_RECORD(ctypes.Structure):
    _fields_ = [
        ("bKeyDown", ctypes.c_int32),
        ("wRepeatCount", ctypes.c_uint16),
        ("wVirtualKeyCode", ctypes.c_uint16),
        ("wVirtualScanCode", ctypes.c_uint16),
        ("uChar", _UCharUnion),
        ("dwControlKeyState", ctypes.c_uint32),
    ]


class MOUSE_EVENT_RECORD(ctypes.Structure):
    _fields_ = [
        ("dwMousePosition", COORD),
        ("dwButtonState", ctypes.c_uint32),
        ("dwControlKeyState", ctypes.c_uint32),
        ("dwEventFlags", ctypes.c_uint32),
    ]


class WINDOW_BUFFER_SIZE_RECORD(ctypes.Structure):
    _fields_ = [
        ("dwSize", COORD),
    ]


class MENU_EVENT_RECORD(ctypes.Structure):
    _fields_ = [
        ("dwCommandId", ctypes.c_uint32),
    ]


class FOCUS_EVENT_RECORD(ctypes.Structure):
    _fields_ = [
        ("bSetFocus", ctypes.c_int32),
    ]


class _InputEventUnion(ctypes.Union):
    _fields_ = [
        ("KeyEvent", KEY_EVENT_RECORD),
        ("MouseEvent", MOUSE_EVENT_RECORD),
        ("WindowBufferSizeEvent", WINDOW_BUFFER_SIZE_RECORD),
        ("MenuEvent", MENU_EVENT_RECORD),
        ("FocusEvent", FOCUS_EVENT_RECORD),
    ]


class INPUT_RECORD(ctypes.Structure):
    _fields_ = [
        ("EventType", ctypes.c_uint16),
        ("Event", _InputEventUnion),
    ]


def _get_configured_kernel32() -> Any:
    """Return a private ``kernel32`` instance with explicit 64-bit safe ``argtypes``/``restype``."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.GetStdHandle.argtypes = [ctypes.c_int32]
    kernel32.GetStdHandle.restype = ctypes.c_void_p
    kernel32.GetConsoleMode.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    kernel32.GetConsoleMode.restype = ctypes.c_int
    kernel32.SetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.SetConsoleMode.restype = ctypes.c_int
    kernel32.ReadConsoleInputW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(INPUT_RECORD),
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    kernel32.ReadConsoleInputW.restype = ctypes.c_int
    kernel32.WriteConsoleW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_void_p,
    ]
    kernel32.WriteConsoleW.restype = ctypes.c_int
    kernel32.GetConsoleScreenBufferInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(CONSOLE_SCREEN_BUFFER_INFO),
    ]
    kernel32.GetConsoleScreenBufferInfo.restype = ctypes.c_int
    return kernel32


def encode_utf16_units(text: str) -> tuple[bytes, int]:
    """Encode ``text`` as UTF-16LE bytes and return ``(raw_bytes, wchar_unit_count)``."""
    raw = text.encode("utf-16-le")
    return raw, len(raw) // 2


def _is_valid_handle(handle: Any) -> bool:
    return bool(handle) and int(handle) != _INVALID_HANDLE_VALUE


def can_use_win_repl(
    *,
    in_stream: Any = None,
    out_stream: Any = None,
    environ: dict[str, str] | os._Environ[str] | None = None,
) -> bool:
    """Return True if the Win32 Zero-Dependency Thai REPL Line Editor can safely run."""
    if sys.platform != "win32":
        return False
    env = os.environ if environ is None else environ
    if env.get("THAICODE_SIMPLE_REPL", "").strip() in {"1", "true", "TRUE", "yes"}:
        return False
    if in_stream is not None and in_stream is not sys.stdin:
        return False
    if out_stream is not None and out_stream is not sys.stdout:
        return False
    try:
        kernel32 = _get_configured_kernel32()
        h_in = kernel32.GetStdHandle(STD_INPUT_HANDLE)
        h_out = kernel32.GetStdHandle(STD_OUTPUT_HANDLE)
        if not (_is_valid_handle(h_in) and _is_valid_handle(h_out)):
            return False
        in_mode = ctypes.c_uint32(0)
        out_mode = ctypes.c_uint32(0)
        if not kernel32.GetConsoleMode(h_in, ctypes.byref(in_mode)):
            return False
        if not kernel32.GetConsoleMode(h_out, ctypes.byref(out_mode)):
            return False
        if not (out_mode.value & ENABLE_VIRTUAL_TERMINAL_PROCESSING):
            # Probe whether VT output can be enabled, then restore immediately
            if not kernel32.SetConsoleMode(
                h_out, out_mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING
            ):
                return False
            kernel32.SetConsoleMode(h_out, out_mode.value)
        return True
    except (AttributeError, OSError, ValueError):
        return False


class Win32ThaiLineEditor:
    """Interactive Win32 console line editor using ``ReadConsoleInputW`` + VT redraw."""

    def __init__(
        self,
        *,
        tab_width: int = DEFAULT_TAB_WIDTH,
        max_history: int = MAX_HISTORY_ENTRIES,
        write_fn: Callable[[str], None] | None = None,
    ) -> None:
        self.session: LineEditorSession = LineEditorSession(
            max_history=max_history,
            tab_width=tab_width,
        )
        self.tab_width: int = tab_width
        self._custom_write_fn = write_fn
        self._pending_records: deque[INPUT_RECORD] = deque()

    def _query_cols(self, kernel32: Any, h_out: Any) -> int:
        info = CONSOLE_SCREEN_BUFFER_INFO()
        if kernel32.GetConsoleScreenBufferInfo(h_out, ctypes.byref(info)):
            win_cols = int(info.srWindow.Right) - int(info.srWindow.Left) + 1
            if win_cols >= 10:
                return win_cols
            if info.dwSize.X >= 10:
                return int(info.dwSize.X)
        return max(10, shutil.get_terminal_size((80, 24)).columns)

    def _write_console(self, kernel32: Any, h_out: Any, text: str) -> None:
        if not text:
            return
        if self._custom_write_fn is not None:
            self._custom_write_fn(text)
            return
        utf16_bytes, total_units = encode_utf16_units(text)
        if total_units == 0:
            return
        raw_buf = (ctypes.c_uint16 * total_units).from_buffer_copy(utf16_bytes)
        offset = 0
        written = ctypes.c_uint32(0)
        while offset < total_units:
            ptr = ctypes.cast(ctypes.byref(raw_buf, offset * 2), ctypes.c_void_p)
            ok = kernel32.WriteConsoleW(
                h_out,
                ptr,
                total_units - offset,
                ctypes.byref(written),
                None,
            )
            if not ok or written.value == 0:
                sys.stdout.write(text)
                sys.stdout.flush()
                return
            offset += int(written.value)

    def _next_input_batch(self, kernel32: Any, h_in: Any) -> None:
        records = (INPUT_RECORD * 16)()
        num_read = ctypes.c_uint32(0)
        ok = kernel32.ReadConsoleInputW(
            h_in,
            records,
            len(records),
            ctypes.byref(num_read),
        )
        if not ok:
            raise OSError("ReadConsoleInputW failed")
        for i in range(int(num_read.value)):
            # Copy each record independently into the persistent deque so multiline paste
            # preserves all remaining lines across read_line() calls.
            copy_rec = INPUT_RECORD()
            ctypes.memmove(
                ctypes.byref(copy_rec),
                ctypes.byref(records[i]),
                ctypes.sizeof(INPUT_RECORD),
            )
            self._pending_records.append(copy_rec)

    def read_line(self, prompt: str) -> str:
        """Read one interactive line with Thai IME & cluster-safe editing.

        Returns ``line + "\\n"`` on Enter, ``""`` on EOF (Ctrl+Z / Ctrl+D on
        empty line), or raises ``KeyboardInterrupt`` on Ctrl+C.
        """
        kernel32 = _get_configured_kernel32()
        h_in = kernel32.GetStdHandle(STD_INPUT_HANDLE)
        h_out = kernel32.GetStdHandle(STD_OUTPUT_HANDLE)
        if not (_is_valid_handle(h_in) and _is_valid_handle(h_out)):
            raise OSError("Invalid Win32 console handle")

        orig_in_mode = ctypes.c_uint32(0)
        orig_out_mode = ctypes.c_uint32(0)
        if not kernel32.GetConsoleMode(h_in, ctypes.byref(orig_in_mode)):
            raise OSError("GetConsoleMode(stdin) failed")
        if not kernel32.GetConsoleMode(h_out, ctypes.byref(orig_out_mode)):
            raise OSError("GetConsoleMode(stdout) failed")

        raw_in_mode = (
            orig_in_mode.value
            & ~(
                ENABLE_LINE_INPUT
                | ENABLE_ECHO_INPUT
                | ENABLE_PROCESSED_INPUT
                | ENABLE_VIRTUAL_TERMINAL_INPUT
            )
        ) | ENABLE_EXTENDED_FLAGS | ENABLE_WINDOW_INPUT
        vt_out_mode = orig_out_mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING

        buf = ThaiLineBuffer()
        renderer = VTLineRenderer(tab_width=self.tab_width)
        surrogates = SurrogateAccumulator()
        nav_state: dict[str, Any] = {
            "history_idx": len(self.session.history),
            "draft": "",
        }

        try:
            if not kernel32.SetConsoleMode(h_in, raw_in_mode):
                raise OSError("SetConsoleMode(stdin) failed")
            if not kernel32.SetConsoleMode(h_out, vt_out_mode):
                raise OSError("SetConsoleMode(stdout) failed")

            cols = self._query_cols(kernel32, h_out)
            self._write_console(kernel32, h_out, renderer.render(prompt, buf, cols=cols))

            while True:
                if not self._pending_records:
                    self._next_input_batch(kernel32, h_in)
                    if not self._pending_records:
                        continue

                needs_redraw = False
                while self._pending_records:
                    rec = self._pending_records.popleft()
                    if rec.EventType == WINDOW_BUFFER_SIZE_EVENT:
                        cols = self._query_cols(kernel32, h_out)
                        needs_redraw = True
                        continue
                    if rec.EventType != KEY_EVENT:
                        continue

                    ke = rec.Event.KeyEvent
                    if not ke.bKeyDown:
                        continue

                    code_unit = int(ke.uChar.UnicodeChar)
                    if code_unit == 0:
                        surrogates.reset()
                        decoded_ch = ""
                    else:
                        scalar = surrogates.feed(chr(code_unit))
                        if scalar is None:
                            # Waiting for matching low surrogate or discarded orphan
                            continue
                        decoded_ch = scalar

                    action = self.session.handle_key(
                        buf=buf,
                        state=nav_state,
                        vk=int(ke.wVirtualKeyCode),
                        char=decoded_ch,
                        ctrl_state=int(ke.dwControlKeyState),
                        repeat=int(ke.wRepeatCount) or 1,
                    )
                    if action.status == "interrupt":
                        self._pending_records.clear()
                        self._write_console(kernel32, h_out, renderer.finish_line())
                        raise KeyboardInterrupt
                    if action.status == "submit":
                        if needs_redraw:
                            cols = self._query_cols(kernel32, h_out)
                            self._write_console(
                                kernel32, h_out, renderer.render(prompt, buf, cols=cols)
                            )
                        self._write_console(kernel32, h_out, renderer.finish_line())
                        return action.line
                    if action.status == "eof":
                        self._pending_records.clear()
                        self._write_console(kernel32, h_out, renderer.finish_line())
                        return ""
                    if action.dirty:
                        needs_redraw = True

                if needs_redraw:
                    cols = self._query_cols(kernel32, h_out)
                    self._write_console(
                        kernel32, h_out, renderer.render(prompt, buf, cols=cols)
                    )
        finally:
            kernel32.SetConsoleMode(h_in, orig_in_mode.value)
            kernel32.SetConsoleMode(h_out, orig_out_mode.value)
