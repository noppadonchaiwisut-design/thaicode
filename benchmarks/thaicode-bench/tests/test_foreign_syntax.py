"""Unit tests for harness/foreign_syntax.py (Python 3.15 Zero-Dependency)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_HARNESS_DIR = Path(__file__).resolve().parent.parent / "harness"
if str(_HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(_HARNESS_DIR))

import foreign_syntax as fs  # noqa: E402


class TestForeignSyntax(unittest.TestCase):
    def test_pure_thaicode_with_decoy_strings_and_comments(self) -> None:
        source = (
            '// def print else import from as True False None === +=\n'
            '// ฟังก์ชัน มิฉะนั้น ความยาว\n'
            'ให้ ข้อความ = "def elif else import \\"print\\" ฟังก์ชัน มิฉะนั้น ความยาว === -="\n'
            'ให้ format_code = 10\n'
            'ให้ default_val = 20\n'
            'ให้ ความยาวเส้น = 30\n'
            'นิยาม คำนวณ(ก)\n'
            '    คืนค่า ก + format_code + default_val + ความยาวเส้น\n'
            'จบ\n'
        )
        res = fs.scan_source(source)
        self.assertTrue(res.is_pure_thaicode)
        self.assertEqual(res.foreign_tokens, ())
        self.assertEqual(res.legacy_tokens, ())

    def test_detects_python_js_word_and_operator_tokens(self) -> None:
        source = (
            'def foo(x):\n'
            '    let y = True\n'
            '    if x === None:\n'
            '        y += 1\n'
            '        print(y)\n'
            '    elif x !== False:\n'
            '        y -= 1\n'
            '    else:\n'
            '        return y\n'
        )
        res = fs.scan_source(source)
        self.assertFalse(res.is_pure_thaicode)
        found = set(res.unique_foreign_tokens)
        expected = {"def", "let", "True", "===", "None", "+=", "print", "elif", "!==", "False", "-=", "else", "return"}
        self.assertTrue(expected.issubset(found), f"Missing expected tokens: {expected - found}")
        self.assertEqual(res.legacy_tokens, ())

    def test_detects_all_spec_foreign_keywords(self) -> None:
        code = "import from as while for function const var\n"
        res = fs.scan_source(code)
        self.assertFalse(res.is_pure_thaicode)
        self.assertEqual(
            set(res.unique_foreign_tokens),
            {"import", "from", "as", "while", "for", "function", "const", "var"},
        )

    def test_detects_legacy_v01_thai_tokens(self) -> None:
        source = (
            'ฟังก์ชัน วัดขนาด(ก)\n'
            '    ถ้า ความยาว(ก) > 0\n'
            '        คืนค่า จริง\n'
            '    มิฉะนั้น\n'
            '        คืนค่า เท็จ\n'
            '    จบ\n'
            'จบ\n'
        )
        res = fs.scan_source(source)
        self.assertFalse(res.is_pure_thaicode)
        self.assertEqual(res.foreign_tokens, ())
        self.assertEqual(set(res.unique_legacy_tokens), {"ฟังก์ชัน", "ความยาว", "มิฉะนั้น"})

    def test_string_containing_double_slash_does_not_start_comment(self) -> None:
        source = 'ให้ ลิงก์ = "https://example.com" // ปกติ\nprint(ลิงก์)\n'
        res = fs.scan_source(source)
        self.assertFalse(res.is_pure_thaicode)
        self.assertEqual(res.unique_foreign_tokens, ("print",))
        self.assertEqual(res.foreign_tokens[0].line, 2)
        self.assertEqual(res.foreign_tokens[0].col, 1)

    def test_scan_files_and_compute_lcpr(self) -> None:
        r1 = fs.scan_files({"main.thc": 'ให้ ก = 1\nแสดง(ก)\n', "readme.txt": "def print"})
        r2 = fs.scan_files({"main.thc": 'ให้ ก = 1\n', "helper.thc": 'const x = 2\n'})
        self.assertTrue(r1.is_pure_thaicode)
        self.assertFalse(r2.is_pure_thaicode)
        self.assertEqual(r2.foreign_tokens[0].file_name, "helper.thc")
        self.assertAlmostEqual(fs.compute_lcpr([r1, r2]), 0.5)
        self.assertEqual(fs.compute_lcpr([]), 0.0)


if __name__ == "__main__":
    unittest.main()
