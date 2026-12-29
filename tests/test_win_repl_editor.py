"""Unit tests for ThaiCode v1.0.1 M1 Win32 Zero-Dependency Thai REPL Line Editor."""

from __future__ import annotations

import ast
import ctypes
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

from thaicode import EXIT_OK
from thaicode._win_console import (
    INPUT_RECORD,
    KEY_EVENT_RECORD,
    LEFT_CTRL_PRESSED,
    RIGHT_ALT_PRESSED,
    VK_A,
    VK_BACK,
    VK_C,
    VK_DELETE,
    VK_DOWN,
    VK_E,
    VK_END,
    VK_ESCAPE,
    VK_HOME,
    VK_K,
    VK_LEFT,
    VK_RETURN,
    VK_RIGHT,
    VK_TAB,
    VK_U,
    VK_UP,
    VK_Z,
    LineEditorSession,
    SurrogateAccumulator,
    ThaiLineBuffer,
    VTLineRenderer,
    can_use_win_repl,
    encode_utf16_units,
    is_combining_mark,
)
from thaicode.runner import Runner

WIN_CONSOLE_PATH = (
    Path(__file__).resolve().parent.parent / "src" / "thaicode" / "_win_console.py"
)


class TestWinReplEditor(unittest.TestCase):
    """Covers Thai cluster navigation, 1-cp Backspace, VT redraw, history, and Win32 structs."""

    def test_python314_ast_compatibility_and_struct_sizes(self) -> None:
        source = WIN_CONSOLE_PATH.read_text(encoding="utf-8")
        ast.parse(source, filename=str(WIN_CONSOLE_PATH), feature_version=(3, 14))
        # Official Win32 ABI sizes on ALL OSes (c_uint16 prevents 4-byte wchar_t drift on Linux/macOS)
        self.assertEqual(ctypes.sizeof(KEY_EVENT_RECORD), 16)
        self.assertEqual(ctypes.sizeof(INPUT_RECORD), 20)

        # UTF-16 WCHAR unit counting for WriteConsoleW (H2 regression: astral emoji = 2 WCHAR units)
        raw_bmp, units_bmp = encode_utf16_units("ก่ำ")
        self.assertEqual(units_bmp, 3)
        self.assertEqual(len(raw_bmp), 6)
        raw_astral, units_astral = encode_utf16_units("ก\U0001f600\r\x1b[5G")
        self.assertEqual(units_astral, 1 + 2 + 5)  # 1 + 2 surrogates + 5 VT chars
        self.assertEqual(len(raw_astral), units_astral * 2)

    def test_multiline_paste_preserves_remaining_input_records_across_read_line(self) -> None:
        from thaicode._win_console import KEY_EVENT, Win32ThaiLineEditor

        def _make_key(ch: str, vk: int = 0) -> INPUT_RECORD:
            rec = INPUT_RECORD()
            rec.EventType = KEY_EVENT
            rec.Event.KeyEvent.bKeyDown = 1
            rec.Event.KeyEvent.wRepeatCount = 1
            rec.Event.KeyEvent.wVirtualKeyCode = vk
            rec.Event.KeyEvent.uChar.UnicodeChar = ord(ch) if ch else 0
            rec.Event.KeyEvent.dwControlKeyState = 0
            return rec

        pasted = [
            _make_key("ก"),
            _make_key("\r", VK_RETURN),
            _make_key("ข"),
            _make_key("\r", VK_RETURN),
        ]
        editor = Win32ThaiLineEditor(write_fn=lambda _: None)
        for r in pasted:
            editor._pending_records.append(r)

        class _FakeKernel32:
            def GetStdHandle(self, _which: int) -> int:
                return 123

            def GetConsoleMode(self, _h: int, mode_ptr: object) -> int:
                return 1

            def SetConsoleMode(self, _h: int, _mode: int) -> int:
                return 1

            def GetConsoleScreenBufferInfo(self, _h: int, _ptr: object) -> int:
                return 0

        with mock.patch("thaicode._win_console._get_configured_kernel32", return_value=_FakeKernel32()):
            line1 = editor.read_line("ไทยโค้ด> ")
            line2 = editor.read_line("...     ")

        self.assertEqual(line1, "ก\n")
        self.assertEqual(line2, "ข\n")

    def test_is_combining_mark_covers_thai_mn_with_zero_combining_class(self) -> None:
        # 9/16 Thai Mn marks have unicodedata.combining() == 0 (e.g. ั ิ ี ึ ื ็ ์ ํ ๎)
        for mark in ("\u0e31", "\u0e34", "\u0e35", "\u0e36", "\u0e37", "\u0e38", "\u0e48", "\u0e49", "\u0e4c"):
            self.assertTrue(is_combining_mark(mark), f"Expected Mn mark: U+{ord(mark):04X}")
        # Base consonant and SARA AM (U+0E33, category Lo) are NOT combining marks
        for base in ("ก", "ป", "\u0e33", "A", "1"):
            self.assertFalse(is_combining_mark(base), f"Expected non-mark: {base!r}")

    def test_arrow_keys_skip_thai_clusters_while_backspace_deletes_single_code_point(self) -> None:
        # "ปุ่ม" = ['ป', '\u0e38', '\u0e48', 'ม'] (4 code points, 2 visual cells)
        buf = ThaiLineBuffer("ปุ่ม")
        self.assertEqual(buf.cursor, 4)

        # Left once -> before 'ม' (index 3)
        self.assertTrue(buf.move_left())
        self.assertEqual(buf.cursor, 3)
        self.assertEqual(buf.before_cursor, "ปุ่")

        # Left again -> skips '่' and 'ุ', lands before 'ป' (index 0)
        self.assertTrue(buf.move_left())
        self.assertEqual(buf.cursor, 0)
        self.assertFalse(buf.move_left())

        # Right once -> skips 'ป' + 'ุ' + '่', lands before 'ม' (index 3)
        self.assertTrue(buf.move_right())
        self.assertEqual(buf.cursor, 3)
        self.assertEqual(buf.before_cursor, "ปุ่")

        # Backspace at index 3 removes ONLY '่' (1 code point), leaving "ปุม"
        self.assertTrue(buf.backspace())
        self.assertEqual(buf.text, "ปุม")
        self.assertEqual(buf.cursor, 2)
        self.assertEqual(buf.before_cursor, "ปุ")

        # User types '้' (ไม้โท) to fix the tone mark -> "ปุ้ม"
        self.assertTrue(buf.insert("\u0e49"))
        self.assertEqual(buf.text, "ปุ้ม")
        self.assertEqual(buf.cursor, 3)

        # Delete forward at index 0 deletes entire 'ปุ้' cluster cleanly
        buf.move_home()
        self.assertTrue(buf.delete_forward())
        self.assertEqual(buf.text, "ม")
        self.assertEqual(buf.cursor, 0)

    def test_sara_am_and_tone_mark_navigation(self) -> None:
        # "ก่ำ" = ['ก', '\u0e48', '\u0e33'] (visual cells: 'ก่'=1, 'ำ'=1 -> total 2)
        buf = ThaiLineBuffer("ก่ำ")
        self.assertEqual(buf.cursor, 3)
        buf.move_left()
        self.assertEqual(buf.cursor, 2)  # before 'ำ'
        buf.move_left()
        self.assertEqual(buf.cursor, 0)  # skipped '่' to before 'ก'
        buf.move_right()
        self.assertEqual(buf.cursor, 2)  # skipped 'ก'+'่' to before 'ำ'
        buf.move_right()
        self.assertEqual(buf.cursor, 3)

    def test_surrogate_accumulator_reassembles_astral_and_drops_orphans(self) -> None:
        acc = SurrogateAccumulator()
        # 😀 (U+1F600) = \uD83D + \uDE00
        self.assertIsNone(acc.feed("\ud83d"))
        self.assertEqual(acc.feed("\ude00"), "\U0001f600")
        # Orphan low surrogate dropped
        self.assertIsNone(acc.feed("\ude00"))
        # Lone high surrogate followed by normal Thai char -> high discarded, Thai preserved
        self.assertIsNone(acc.feed("\ud83d"))
        self.assertEqual(acc.feed("ก"), "ก")

    def test_vt_renderer_uses_display_width_and_never_emits_backspace(self) -> None:
        renderer = VTLineRenderer()
        prompt = "ไทยโค้ด> "  # visual width = 8 ('ไ','ท','ย','โ','ค','ด','>',' ')
        buf = ThaiLineBuffer("ปุ่ม")  # visual width = 2
        buf.move_left()  # cursor before 'ม', before_cursor = "ปุ่" (visual width = 1)

        seq = renderer.render(prompt, buf, cols=80)
        self.assertNotIn("\b", seq)
        self.assertIn("\r\x1b[K", seq)
        # prompt (8) + "ปุ่" (1) = 9 cells -> 1-based cursor column 10
        self.assertTrue(seq.endswith("\r\x1b[10G"))

        # Wrapped multi-row line test (narrow cols=12)
        long_buf = ThaiLineBuffer("ก่ำปุ่มน้ำ12345")
        seq_wrap = renderer.render(prompt, long_buf, cols=12)
        self.assertNotIn("\b", seq_wrap)
        self.assertIn("\r\x1b[J", seq_wrap)
        self.assertGreaterEqual(renderer.prev_total_rows, 2)
        end_seq = renderer.finish_line()
        self.assertTrue(end_seq.endswith("\r\n"))
        self.assertEqual(renderer.prev_total_rows, 1)

    def test_session_history_shortcuts_altgr_and_signals(self) -> None:
        session = LineEditorSession()
        buf = ThaiLineBuffer()
        state: dict[str, object] = {"history_idx": 0, "draft": ""}

        # Type Thai text and submit
        for ch in "ให้ ก = 1":
            res = session.handle_key(buf=buf, state=state, vk=0, char=ch, ctrl_state=0)
            self.assertEqual(res.status, "continue")
            self.assertTrue(res.dirty)
        sub = session.handle_key(buf=buf, state=state, vk=VK_RETURN, char="\r", ctrl_state=0)
        self.assertEqual(sub.status, "submit")
        self.assertEqual(sub.line, "ให้ ก = 1\n")
        self.assertEqual(session.history, ["ให้ ก = 1"])

        # Start second line with draft, press Up -> loads history, press Down -> restores draft
        buf2 = ThaiLineBuffer("ร่าง")
        state2: dict[str, object] = {"history_idx": len(session.history), "draft": ""}
        res_up = session.handle_key(buf=buf2, state=state2, vk=VK_UP, char="", ctrl_state=0)
        self.assertTrue(res_up.dirty)
        self.assertEqual(buf2.text, "ให้ ก = 1")
        res_down = session.handle_key(buf=buf2, state=state2, vk=VK_DOWN, char="", ctrl_state=0)
        self.assertTrue(res_down.dirty)
        self.assertEqual(buf2.text, "ร่าง")

        # Tab inserts 4 spaces; Ctrl+A / Ctrl+E / Ctrl+K / Ctrl+U / Escape work cleanly
        session.handle_key(buf=buf2, state=state2, vk=VK_TAB, char="\t", ctrl_state=0)
        self.assertEqual(buf2.text, "ร่าง    ")
        session.handle_key(buf=buf2, state=state2, vk=VK_A, char="\x01", ctrl_state=LEFT_CTRL_PRESSED)
        self.assertEqual(buf2.cursor, 0)
        session.handle_key(buf=buf2, state=state2, vk=VK_E, char="\x05", ctrl_state=LEFT_CTRL_PRESSED)
        self.assertEqual(buf2.cursor, len(buf2.chars))
        session.handle_key(buf=buf2, state=state2, vk=VK_LEFT, char="", ctrl_state=0)
        session.handle_key(buf=buf2, state=state2, vk=VK_K, char="\x0b", ctrl_state=LEFT_CTRL_PRESSED)
        self.assertEqual(buf2.text, "ร่าง   ")
        session.handle_key(buf=buf2, state=state2, vk=VK_U, char="\x15", ctrl_state=LEFT_CTRL_PRESSED)
        self.assertEqual(buf2.text, "")

        # AltGr (LEFT_CTRL + RIGHT_ALT) still inserts Unicode character
        res_altgr = session.handle_key(
            buf=buf2,
            state=state2,
            vk=0,
            char="฿",
            ctrl_state=LEFT_CTRL_PRESSED | RIGHT_ALT_PRESSED,
        )
        self.assertTrue(res_altgr.dirty)
        self.assertEqual(buf2.text, "฿")

        # Escape clears line, then Ctrl+Z on empty line returns EOF
        session.handle_key(buf=buf2, state=state2, vk=VK_ESCAPE, char="\x1b", ctrl_state=0)
        self.assertEqual(buf2.text, "")
        res_eof = session.handle_key(buf=buf2, state=state2, vk=VK_Z, char="\x1a", ctrl_state=LEFT_CTRL_PRESSED)
        self.assertEqual(res_eof.status, "eof")
        self.assertEqual(res_eof.line, "")

        # Ctrl+C returns interrupt
        res_int = session.handle_key(buf=buf2, state=state2, vk=VK_C, char="\x03", ctrl_state=LEFT_CTRL_PRESSED)
        self.assertEqual(res_int.status, "interrupt")

    def test_can_use_win_repl_respects_env_platform_and_custom_streams(self) -> None:
        self.assertFalse(can_use_win_repl(in_stream=io.StringIO(""), out_stream=io.StringIO("")))
        self.assertFalse(can_use_win_repl(environ={"THAICODE_SIMPLE_REPL": "1"}))
        with mock.patch("thaicode._win_console.sys.platform", "emscripten"):
            self.assertFalse(can_use_win_repl())

    def test_runner_repl_with_mocked_win_editor_supports_thai_and_ctrl_c(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        runner = Runner(stdout=out, stderr=err, is_repl=True)

        scripted_inputs = iter(
            [
                "ถ้า จริง\n",
                KeyboardInterrupt(),
                'ให้ คำ = "ปุ่ม น้ำ ก่ำ"\n',
                "คำ\n",
                ":ออก\n",
            ]
        )

        class _FakeWinEditor:
            def __init__(self, *, tab_width: int = 4) -> None:
                self.prompts: list[str] = []

            def read_line(self, prompt: str) -> str:
                self.prompts.append(prompt)
                nxt = next(scripted_inputs)
                if isinstance(nxt, BaseException):
                    raise nxt
                return nxt

        fake_instance = _FakeWinEditor()
        with mock.patch("thaicode._win_console.can_use_win_repl", return_value=True), mock.patch(
            "thaicode._win_console.Win32ThaiLineEditor", return_value=fake_instance
        ), mock.patch("thaicode.runner.sys.platform", "win32"):
            ec = runner.run_repl(stdin=io.StringIO(""), interactive=True, version="1.0.1")

        self.assertEqual(ec, EXIT_OK)
        self.assertIn("ปุ่ม น้ำ ก่ำ\n", out.getvalue())
        self.assertIn("ยกเลิกคำสั่งที่กำลังพิมพ์", err.getvalue())
        # Prompts were passed directly to editor (including continuation prompt after 'ถ้า จริง')
        self.assertEqual(fake_instance.prompts[0], "ไทยโค้ด> ")
        self.assertEqual(fake_instance.prompts[1], "...     ")


if __name__ == "__main__":
    unittest.main()
