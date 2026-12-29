"""Stage 5 tests: Golden Tests T01–T50, Runner, Exception Firewall, CLI & REPL (v0.4)."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfoNotFoundError

from thaicode import (
    CLI_CONTRACT_VERSION,
    EXIT_INTERNAL_ERROR,
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_RUNTIME_ERROR,
    EXIT_SYNTAX_ERROR,
    EXIT_USAGE_ERROR,
    LANG_SPEC_VERSION,
    REPL_CONTINUATION_PROMPT,
    REPL_PRIMARY_PROMPT,
    Runner,
    __version__,
    cli_main,
    is_incomplete_input,
    run_file,
    run_repl,
    run_text,
)
from thaicode.evaluator import Evaluator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
EXAMPLE_THC = PROJECT_ROOT / "examples" / "example.thc"


def exec_via_runner(
    source: str,
    *,
    filename: str = "<input>",
    debug_internal: bool = False,
) -> tuple[int, str, str]:
    """Run ``source`` through ``Runner`` and return ``(exit_code, stdout, stderr)``."""
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    code = run_text(
        source,
        filename=filename,
        stdout=out_buf,
        stderr=err_buf,
        debug_internal=debug_internal,
    )
    return code, out_buf.getvalue(), err_buf.getvalue()


def exec_via_cli(
    argv: list[str],
    *,
    stdin_text: str = "",
) -> tuple[int, str, str]:
    """Run ``cli.main(argv)`` with isolated StringIO streams."""
    in_buf = io.StringIO(stdin_text)
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    code = cli_main(argv, stdin=in_buf, stdout=out_buf, stderr=err_buf)
    return code, out_buf.getvalue(), err_buf.getvalue()


class TestGoldenSuiteT01ToT19(unittest.TestCase):
    """Complete verification of Spec Section 7 Golden Tests T01–T19 through Runner/CLI."""

    def test_t01_valid_program_and_precedence(self) -> None:
        src = 'ให้ คะแนน = 10 + 5 * 2\nถ้า คะแนน == 20\nแสดง("ผ่าน")\nจบ'
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(out, "ผ่าน\n")
        self.assertEqual(err, "")

    def test_t02_thai_digits_policy(self) -> None:
        with self.subTest("T02-1 valid Thai digit suffix in identifier"):
            src_ok = "ให้ ตัวแปร๑ = 10 + 5\nแสดง(ตัวแปร๑)"
            code, out, err = exec_via_runner(src_ok)
            self.assertEqual(code, EXIT_OK)
            self.assertEqual(out, "15\n")
            self.assertEqual(err, "")

        with self.subTest("T02-2 reject Thai digits as numeric literal"):
            src_bad = "ให้ ก = ๑๐"
            code, out, err = exec_via_runner(src_bad)
            self.assertEqual(code, EXIT_SYNTAX_ERROR)
            self.assertEqual(out, "")
            self.assertIn("[LEX E104]", err)
            self.assertNotIn("Traceback (most recent call last):", err)

    def test_t03_maiyamok_identifier(self) -> None:
        src = "ให้ ซ้ำๆ = 3\nแสดง(ซ้ำๆ * 2)"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(out, "6\n")
        self.assertEqual(err, "")

    def test_t04_decomposed_sara_am_rejected(self) -> None:
        src = "ให้ ค\u0e4d\u0e32 = 10"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        self.assertTrue(
            "[LEX E101]" in err or "[LEX E104]" in err,
            msg=f"Expected E101/E104 in stderr, got:\n{err}",
        )
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t05_combining_marks_and_caret_alignment(self) -> None:
        src = "ถ้า ค่าเฉลี่ย == * 2\nจบ"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[PARSE E204]", err)
        self.assertIn("บรรทัด 1 คอลัมน์ 14", err)
        # Visual caret must be aligned at column 14 (13 spaces + "^")
        self.assertIn("    | " + (" " * 13) + "^", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t06_mixed_tab_and_thai_marks_caret_alignment(self) -> None:
        src = "ถ้า\tค่า == * 1"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[PARSE E204]", err)
        self.assertIn("บรรทัด 1 คอลัมน์ 11", err)
        # Visual tab expansion: "ถ้า" (width 2) + 2 spaces = col 5 for "ค่า"
        self.assertIn("  1 | ถ้า  ค่า == * 1", err)
        self.assertIn("    | " + (" " * 10) + "^", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t07_invisible_unicode_zwsp(self) -> None:
        src = "ให้ ค่า\u200bรวม = 5"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[LEX E101]", err)
        self.assertIn("U+200B", err)
        self.assertIn("บรรทัด 1 คอลัมน์ 6", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t08_orphan_combining_mark(self) -> None:
        src = "ให้ \u0e49า = 1"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[LEX E102]", err)
        self.assertIn("บรรทัด 1", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t09_unclosed_string_and_crlf(self) -> None:
        src = 'ให้ ข้อความ = "สวัสดี\r\nแสดง(ข้อความ)'
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[LEX E103]", err)
        self.assertIn("บรรทัด 1", err)
        self.assertNotIn("\r", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t10_leading_digit_in_identifier(self) -> None:
        src = "ให้ 1ตัวแปร = 5"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[LEX E104]", err)
        self.assertIn("บรรทัด 1", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t11_misspelled_keyword_suggestion(self) -> None:
        src = "ถ้ 1 == 1\nแสดง(1)\nจบ"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[PARSE E201]", err)
        self.assertIn('"ถ้า"', err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t12_missing_end_with_secondary_span(self) -> None:
        src = "ถ้า จริง\nแสดง(1)"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[PARSE E202]", err)
        self.assertIn("บรรทัด 2", err)
        self.assertIn("อ้างอิงตำแหน่งที่เกี่ยวข้อง (บรรทัด 1", err)
        self.assertIn("ถ้า จริง", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t13_control_flow_ordering_elif_after_else(self) -> None:
        src = "ถ้า จริง\nแสดง(1)\nไม่งั้น\nแสดง(2)\nหรือถ้า จริง\nแสดง(3)\nจบ"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[PARSE E203]", err)
        self.assertIn("หรือถ้า", err)
        self.assertIn("ไม่งั้น", err)
        self.assertIn("อ้างอิงตำแหน่งที่เกี่ยวข้อง (บรรทัด 3", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t14_multiline_runtime_error_points_to_line_one(self) -> None:
        src = "แสดง(-\nจริง)"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_RUNTIME_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[RUNTIME E302]", err)
        self.assertIn("บรรทัด 1", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t15_lexical_scoping_undefined_local_e301(self) -> None:
        src = "นิยาม ทดสอบ()\nให้ ลับ = 1\nจบ\nทดสอบ()\nแสดง(ลับ)"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_RUNTIME_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[RUNTIME E301]", err)
        self.assertIn("บรรทัด 5", err)
        self.assertIn('"ลับ"', err)
        self.assertNotIn("KeyError", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t16_runtime_type_mismatch_e302(self) -> None:
        src = 'แสดง("5" + 1)'
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_RUNTIME_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[RUNTIME E302]", err)
        self.assertIn("ข้อความ", err)
        self.assertIn("ตัวเลข", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t17_division_by_zero_e303(self) -> None:
        src = "ให้ x = 10 / (2 - 2)"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_RUNTIME_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[RUNTIME E303]", err)
        self.assertNotIn("ZeroDivisionError", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t18_function_arity_mismatch_e304_with_secondary_span(self) -> None:
        src = "นิยาม บวก(ก, ข)\nคืนค่า ก + ข\nจบ\nแสดง(บวก(1))"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_RUNTIME_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[RUNTIME E304]", err)
        self.assertIn("บรรทัด 4", err)
        self.assertIn("อ้างอิงตำแหน่งที่เกี่ยวข้อง (บรรทัด 1", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t19_exception_firewall_stops_before_evaluator(self) -> None:
        src = "ให้ x = (1 +\nแสดง(ไม่มีตัวแปร)"
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[PARSE E202]", err)
        self.assertNotIn("E301", err)
        self.assertNotIn("[RUNTIME", err)
        self.assertNotIn("Traceback (most recent call last):", err)


class TestGoldenSuiteT20ToT30(unittest.TestCase):
    """Complete verification of ThaiCode v0.2 Spec Section 8 Golden Tests T20–T30."""

    def test_t20_single_canonical_words_and_legacy_words_rejected(self) -> None:
        src_ok = "\n".join(
            [
                "นิยาม ตรวจ(ค่า)",
                "    ถ้า ค่า > 0",
                '        คืนค่า "บวก"',
                "    ไม่งั้น",
                '        คืนค่า "ไม่บวก"',
                "    จบ",
                "จบ",
                'แสดง(ตรวจ(5), ตรวจ(0), ขนาด("ไทย"), ขนาด([1, 2]), ขนาด({"ก": 1}))',
            ]
        )
        code, out, err = exec_via_runner(src_ok)
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertEqual(out, "บวก ไม่บวก 3 2 1\n")
        self.assertEqual(err, "")

        # Legacy v0.1 words (ฟังก์ชัน, มิฉะนั้น) are NOT keywords in v0.2
        code_fn, _, err_fn = exec_via_runner("ฟังก์ชัน ก()\nจบ")
        self.assertEqual(code_fn, EXIT_SYNTAX_ERROR)
        self.assertIn("[PARSE", err_fn)

        code_else, _, err_else = exec_via_runner("ถ้า จริง\nแสดง(1)\nมิฉะนั้น\nแสดง(2)\nจบ")
        self.assertEqual(code_else, EXIT_RUNTIME_ERROR)
        self.assertIn("[RUNTIME E301]", err_else)
        self.assertIn('"มิฉะนั้น"', err_else)

    def test_t21_int_max_str_digits_returns_runtime_e302_exit_70(self) -> None:
        code, out, err = exec_via_runner("แสดง(10 ** 5000)")
        self.assertEqual(code, EXIT_RUNTIME_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[RUNTIME E302]", err)
        self.assertNotIn("[INTERNAL 101]", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t22_u2028_u2029_in_string_and_comment_return_lex_e101_exit_65(self) -> None:
        for label, src, hex_code in (
            ("u2028_in_string", 'แสดง("สวัสดี\u2028โลก")', "U+2028"),
            ("u2029_in_string", 'แสดง("สวัสดี\u2029โลก")', "U+2029"),
            ("u2028_in_comment", "// หมายเหตุ\u2028ต่อ\nแสดง(1)", "U+2028"),
            ("u2029_in_comment", "// หมายเหตุ\u2029ต่อ\nแสดง(1)", "U+2029"),
        ):
            with self.subTest(case=label):
                code, out, err = exec_via_runner(src)
                self.assertEqual(code, EXIT_SYNTAX_ERROR)
                self.assertEqual(out, "")
                self.assertIn("[LEX E101]", err)
                self.assertIn(hex_code, err)

    def test_t23_mutable_list_index_assignment_and_eval_order(self) -> None:
        src = "\n".join(
            [
                "ให้ รายการ = [1, 2, 3]",
                "รายการ[0] = 99",
                "ให้ ตาราง = [[10, 20], [30, 40]]",
                "ตาราง[0][1] = 5",
                "ให้ ลำดับ = []",
                "นิยาม บันทึก(ชื่อ, ค่า)",
                "    เพิ่มท้าย(ลำดับ, ชื่อ)",
                "    คืนค่า ค่า",
                "จบ",
                'บันทึก("L", รายการ)[บันทึก("I", 2)] = บันทึก("R", 88)',
                "แสดง(รายการ, ตาราง[0], ลำดับ)",
            ]
        )
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertEqual(out, '[99, 2, 88] [10, 5] ["L", "I", "R"]\n')

    def test_t24_invalid_lvalue_returns_parse_e205_exit_65(self) -> None:
        for bad_src in ("ก + ข = 1", "(ก) = 1", "ฟ() = 1"):
            with self.subTest(src=bad_src):
                code, out, err = exec_via_runner(bad_src)
                self.assertEqual(code, EXIT_SYNTAX_ERROR)
                self.assertEqual(out, "")
                self.assertIn("[PARSE E205]", err)
                self.assertNotIn("Traceback (most recent call last):", err)

    def test_t25_list_index_guards_and_immutable_string(self) -> None:
        cases = [
            ("bool_index", "ให้ รายการ = [1, 2]\nแสดง(รายการ[จริง])", "E302"),
            ("oob_read", "ให้ รายการ = [1, 2]\nแสดง(รายการ[99])", "E305"),
            ("oob_write", "ให้ รายการ = [1, 2]\nรายการ[99] = 5", "E305"),
            ("immutable_str", 'ให้ ค = "กข"\nค[0] = "ค"', "E302"),
        ]
        for label, src, expected_code in cases:
            with self.subTest(case=label):
                code, out, err = exec_via_runner(src)
                self.assertEqual(code, EXIT_RUNTIME_ERROR)
                self.assertEqual(out, "")
                self.assertIn(f"[RUNTIME {expected_code}]", err)

    def test_t26_thai_dict_key_rules_and_e306(self) -> None:
        src_ok = "\n".join(
            [
                "ให้ พจ = { จริง: 10, 1: 20, เท็จ: 30, 0: 40 }",
                "แสดง(พจ[จริง], พจ[1], พจ[เท็จ], พจ[0])",
                'ให้ ไทย = { "ค\u0e48\u0e38": "พบแล้ว" }',
                'แสดง(ไทย["ค\u0e38\u0e48"])',
            ]
        )
        code, out, err = exec_via_runner(src_ok)
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertEqual(out, "10 20 30 40\nพบแล้ว\n")

        # Reject list key -> E302
        code_lst, _, err_lst = exec_via_runner("ให้ d = { [1, 2]: 3 }")
        self.assertEqual(code_lst, EXIT_RUNTIME_ERROR)
        self.assertIn("[RUNTIME E302]", err_lst)

        # Missing key -> E306
        code_miss, _, err_miss = exec_via_runner('ให้ d = {"ก": 1}\nแสดง(d["ข"])')
        self.assertEqual(code_miss, EXIT_RUNTIME_ERROR)
        self.assertIn("[RUNTIME E306]", err_miss)

    def test_t27_thai_dict_builtins_and_self_reference(self) -> None:
        src = "\n".join(
            [
                'ให้ พจ = { "ชื่อ": "ข้าวสาร", "ราคา": 220 }',
                'แสดง(ขนาด(พจ), มีคีย์(พจ, "ราคา"), รายการคีย์(พจ))',
                'ให้ เก่า = ลบคีย์(พจ, "ราคา")',
                'แสดง(เก่า, ขนาด(พจ), มีคีย์(พจ, "ราคา"))',
                'พจ["วน"] = พจ',
                "แสดง(พจ)",
            ]
        )
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertEqual(
            out,
            '2 จริง ["ชื่อ", "ราคา"]\n'
            "220 1 เท็จ\n"
            '{"ชื่อ": "ข้าวสาร", "วน": {...}}\n',
        )

    def test_t28_static_resolver_show_a_and_closure_mutation(self) -> None:
        src = "\n".join(
            [
                'ให้ ก = "โลก"',
                "ถ้า จริง",
                "    นิยาม แสดงก()",
                "        แสดง(ก)",
                "    จบ",
                "    แสดงก()",
                '    ให้ ก = "ในบล็อก"',
                "    แสดงก()",
                "จบ",
                "นิยาม สร้างตัวนับพจ()",
                '    ให้ สถานะ = { "ค่า": [0] }',
                "    นิยาม เพิ่ม()",
                '        สถานะ["ค่า"][0] = สถานะ["ค่า"][0] + 1',
                '        คืนค่า สถานะ["ค่า"][0]',
                "    จบ",
                "    คืนค่า เพิ่ม",
                "จบ",
                "ให้ ตัวนับ = สร้างตัวนับพจ()",
                "แสดง(ตัวนับ(), ตัวนับ())",
            ]
        )
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertEqual(out, "โลก\nโลก\n1 2\n")

    def test_t29_static_resolver_errors_stop_before_evaluator_exit_65(self) -> None:
        src = "\n".join(
            [
                'แสดง("ต้องไม่ถูกรัน")',
                "คืนค่า 1",
                "ขณะที่ จริง",
                "    นิยาม แฝง()",
                "        หยุด",
                "    จบ",
                "จบ",
                "ถ้า จริง",
                "    ให้ ก = ก",
                "    ให้ ข = 1",
                "    ให้ ข = 2",
                "จบ",
            ]
        )
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_SYNTAX_ERROR)
        self.assertEqual(out, "")
        for expected_code in ("E251", "E252", "E253", "E254"):
            self.assertIn(f"[RESOLVE {expected_code}]", err)
        self.assertNotIn("[RUNTIME", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_t30_recursive_local_function(self) -> None:
        src = "\n".join(
            [
                "นิยาม ห่อ(น)",
                "    นิยาม ฟีโบ(ค)",
                "        ถ้า ค <= 1",
                "            คืนค่า ค",
                "        จบ",
                "        คืนค่า ฟีโบ(ค - 1) + ฟีโบ(ค - 2)",
                "    จบ",
                "    คืนค่า ฟีโบ(น)",
                "จบ",
                "แสดง(ห่อ(7))",
            ]
        )
        code, out, err = exec_via_runner(src)
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertEqual(out, "13\n")


class TestGoldenSuiteT31ToT40(unittest.TestCase):
    """Complete verification of ThaiCode v0.3 Spec Section 7.1 Golden Tests T31–T40."""

    @staticmethod
    def _write(path: Path, text: str, *, bom: bool = False) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8-sig" if bom else "utf-8")
        return path

    @staticmethod
    def _run_script(path: Path) -> tuple[int, str, str]:
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        code = run_file(path, stdout=out_buf, stderr=err_buf)
        return code, out_buf.getvalue(), err_buf.getvalue()

    def test_t31_qualified_import_and_subdirectory_caller_relative(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(
                root / "คณิต.thc",
                "ให้ พาย = 3.14\nนิยาม บวก(ก, ข)\n    คืนค่า ก + ข\nจบ\n",
            )
            self._write(root / "ย่อย" / "ค่า.thc", "ให้ ฐาน = 50\n")
            self._write(
                root / "ย่อย" / "สูตร.thc",
                'นำเข้า "ค่า.thc" เป็น ค่า\nนิยาม รวมฐาน(น)\n    คืนค่า น + ค่า.ฐาน\nจบ\n',
            )
            main_file = self._write(
                root / "หลัก.thc",
                "\n".join(
                    [
                        'นำเข้า "คณิต.thc" เป็น คณิต',
                        'นำเข้า "ย่อย/สูตร.thc" เป็น สูตร',
                        "แสดง(คณิต.พาย, คณิต.บวก(3, 4), สูตร.รวมฐาน(5))",
                    ]
                ),
            )
            code, out, err = self._run_script(main_file)
            self.assertEqual(code, EXIT_OK, msg=err)
            self.assertEqual(out, "3.14 7 55\n")
            self.assertEqual(err, "")

    def test_t32_selective_import_and_e407_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(
                root / "คณิต.thc",
                "ให้ _ลับ = 1\nนิยาม บวก(ก, ข)\n    คืนค่า ก + ข\nจบ\nนิยาม ลบ(ก, ข)\n    คืนค่า ก - ข\nจบ\n",
            )
            ok_file = self._write(
                root / "ok.thc",
                'จาก "คณิต.thc" นำเข้า บวก, ลบ เป็น ลบเลข\nแสดง(บวก(10, 5), ลบเลข(10, 3))\n',
            )
            code, out, err = self._run_script(ok_file)
            self.assertEqual(code, EXIT_OK, msg=err)
            self.assertEqual(out, "15 7\n")

            for name, body in (
                ("missing", 'จาก "คณิต.thc" นำเข้า ไม่มี\n'),
                ("private", 'จาก "คณิต.thc" นำเข้า _ลับ\n'),
                ("collision", 'ให้ บวก = 99\nจาก "คณิต.thc" นำเข้า บวก\n'),
            ):
                with self.subTest(case=name):
                    f = self._write(root / f"bad_{name}.thc", body)
                    c, _, e = self._run_script(f)
                    self.assertEqual(c, EXIT_RUNTIME_ERROR)
                    self.assertIn("[IMPORT E407]", e)
                    self.assertNotIn("Traceback (most recent call last):", e)

    def test_t33_wildcard_lvalue_getattr_and_non_top_level_import_exit_65(self) -> None:
        cases = [
            ("wildcard", 'จาก "คณิต.thc" นำเข้า *', "[PARSE E202]"),
            ("missing_as", 'นำเข้า "คณิต.thc"', "[PARSE E202]"),
            ("mutate_member", "คณิต.พาย = 0", "[PARSE E205]"),
            ("import_in_func", 'นิยาม ฟ()\n    นำเข้า "คณิต.thc" เป็น คณิต\nจบ', "[RESOLVE E255]"),
            ("import_in_if", 'ถ้า จริง\n    จาก "คณิต.thc" นำเข้า บวก\nจบ', "[RESOLVE E255]"),
        ]
        for label, src, expected_tag in cases:
            with self.subTest(case=label):
                code, out, err = exec_via_runner(src)
                self.assertEqual(code, EXIT_SYNTAX_ERROR)
                self.assertEqual(out, "")
                self.assertIn(expected_tag, err)
                self.assertNotIn("Traceback (most recent call last):", err)

    def test_t34_namespace_isolation_and_closure_private_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(
                root / "คลัง.thc",
                "ให้ _ลับ = 100\nนิยาม อ่านลับ()\n    _ลับ = _ลับ + 1\n    คืนค่า _ลับ\nจบ\n",
            )
            self._write(root / "ทะลุ.thc", "ค่าหลัก = 0\n")
            main_ok = self._write(
                root / "ok.thc",
                'ให้ _ลับ = 1\nนำเข้า "คลัง.thc" เป็น คลัง\nแสดง(คลัง.อ่านลับ(), คลัง.อ่านลับ(), _ลับ)\n',
            )
            code, out, err = self._run_script(main_ok)
            self.assertEqual(code, EXIT_OK, msg=err)
            self.assertEqual(out, "101 102 1\n")

            main_iso = self._write(
                root / "iso.thc",
                'ให้ ค่าหลัก = 5\nนำเข้า "ทะลุ.thc" เป็น ทะลุ\n',
            )
            c2, _, e2 = self._run_script(main_iso)
            self.assertEqual(c2, EXIT_RUNTIME_ERROR)
            self.assertIn("[RUNTIME E301]", e2)
            self.assertIn("ทะลุ.thc", e2)

    def test_t35_diamond_dependency_runs_base_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(root / "ฐาน.thc", 'แสดง("เริ่มฐาน")\nให้ ข้อมูล = 10\n')
            self._write(root / "ก.thc", 'นำเข้า "ฐาน.thc" เป็น ฐาน\nให้ ก = ฐาน.ข้อมูล + 1\n')
            self._write(root / "ข.thc", 'นำเข้า "ฐาน.thc" เป็น ฐาน\nให้ ข = ฐาน.ข้อมูล + 2\n')
            main_file = self._write(
                root / "หลัก.thc",
                'นำเข้า "ก.thc" เป็น ก\nนำเข้า "ข.thc" เป็น ข\nแสดง(ก.ก, ข.ข)\n',
            )
            code, out, err = self._run_script(main_file)
            self.assertEqual(code, EXIT_OK, msg=err)
            self.assertEqual(out, "เริ่มฐาน\n11 12\n")

    def test_t36_fail_fast_circular_import_e403(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Direct cycle
            self._write(root / "เอง.thc", 'นำเข้า "เอง.thc" เป็น เอง\n')
            f1 = self._write(root / "หลัก1.thc", 'นำเข้า "เอง.thc" เป็น เอง\n')
            c1, _, e1 = self._run_script(f1)
            self.assertEqual(c1, EXIT_RUNTIME_ERROR)
            self.assertIn("[IMPORT E403]", e1)
            self.assertIn("เอง.thc -> เอง.thc", e1)

            # Two-hop cycle
            self._write(root / "ก.thc", 'นำเข้า "ข.thc" เป็น ข\n')
            self._write(root / "ข.thc", 'นำเข้า "ก.thc" เป็น ก\n')
            f2 = self._write(root / "หลัก2.thc", 'นำเข้า "ก.thc" เป็น ก\n')
            c2, _, e2 = self._run_script(f2)
            self.assertEqual(c2, EXIT_RUNTIME_ERROR)
            self.assertIn("[IMPORT E403]", e2)
            self.assertIn("ก.thc -> ข.thc -> ก.thc", e2)
            self.assertNotIn("หลัก2.thc ->", e2)

            # Multi-hop trimmed: หลัก3 -> ม1 -> ม2 -> ม3 -> ม1 (trims หลัก3)
            self._write(root / "ม1.thc", 'นำเข้า "ม2.thc" เป็น ม2\n')
            self._write(root / "ม2.thc", 'นำเข้า "ม3.thc" เป็น ม3\n')
            self._write(root / "ม3.thc", 'นำเข้า "ม1.thc" เป็น ม1\n')
            f3 = self._write(root / "หลัก3.thc", 'นำเข้า "ม1.thc" เป็น ม1\n')
            c3, _, e3 = self._run_script(f3)
            self.assertEqual(c3, EXIT_RUNTIME_ERROR)
            self.assertIn("[IMPORT E403]", e3)
            self.assertIn("ม1.thc -> ม2.thc -> ม3.thc -> ม1.thc", e3)
            self.assertNotIn("หลัก3.thc ->", e3)

    def test_t37_rollback_in_repl_allows_fix_and_reimport(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mod_path = self._write(root / "ซ่อม.thc", "ให้ ผล = 1 / 0\n")
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            runner = Runner(stdout=out_buf, stderr=err_buf, is_repl=True, project_root=root)

            c_fail = runner.run_text('นำเข้า "ซ่อม.thc" เป็น ซ่อม', filename="<repl>")
            self.assertEqual(c_fail, EXIT_RUNTIME_ERROR)
            self.assertIn("[RUNTIME E303]", err_buf.getvalue())

            # Fix the broken module and re-import in the same REPL session
            self._write(mod_path, "ให้ ผล = 99\n")
            c_ok = runner.run_text('นำเข้า "ซ่อม.thc" เป็น ซ่อม\nแสดง(ซ่อม.ผล)', filename="<repl>")
            self.assertEqual(c_ok, EXIT_OK)
            self.assertEqual(out_buf.getvalue(), "99\n")

    def test_t38_windows_path_security_and_extension_enforcement(self) -> None:
        with tempfile.TemporaryDirectory() as outer_tmp:
            outer = Path(outer_tmp)
            proj = outer / "app"
            sibling = outer / "app_other"
            proj.mkdir()
            sibling.mkdir()
            self._write(outer / "นอกโฟลเดอร์.thc", "ให้ x = 1\n")
            self._write(sibling / "พี่น้อง.thc", "ให้ x = 2\n")
            self._write(proj / "ลับ.env", "SECRET=1\n")
            self._write(proj / "บันทึก.txt", "text\n")

            for name, spec, expected_code in (
                ("abs_win", r"C:\Windows\foo.thc", "E402"),
                ("drive_rel", "C:ก.thc", "E402"),
                ("parent_escape", "../นอกโฟลเดอร์.thc", "E402"),
                ("sibling_prefix", "../app_other/พี่น้อง.thc", "E402"),
                ("txt_ext", "บันทึก.txt", "E406"),
                ("env_ext", "ลับ.env", "E406"),
            ):
                with self.subTest(case=name):
                    f = self._write(proj / f"t38_{name}.thc", f'นำเข้า {spec!r} เป็น ก\n')
                    c, _, e = self._run_script(f)
                    self.assertEqual(c, EXIT_RUNTIME_ERROR)
                    self.assertIn(f"[IMPORT {expected_code}]", e)

    @unittest.skipUnless(sys.platform == "win32", "Requires case-insensitive Windows NTFS filesystem")
    def test_t39_ntfs_dedup_thai_nfc_bom_and_cp874_e404(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(root / "Math.thc", 'แสดง("หนึ่งครั้ง")\nให้ ค = 7\n', bom=True)
            self._write(root / "คำนวณ.thc", "ให้ ค = 8\n")
            (root / "cp874.thc").write_bytes("ให้ ก = 'ไทย'\n".encode("cp874"))

            main_ok = self._write(
                root / "หลัก.thc",
                'นำเข้า "Math.thc" เป็น ก\nนำเข้า "math.thc" เป็น ข\nนำเข้า "คำนวณ.thc" เป็น ค\nแสดง(ก == ข, ก.ค + ค.ค)\n',
            )
            c, out, err = self._run_script(main_ok)
            self.assertEqual(c, EXIT_OK, msg=err)
            self.assertEqual(out, "หนึ่งครั้ง\nจริง 15\n")

            main_cp = self._write(root / "bad_cp.thc", 'นำเข้า "cp874.thc" เป็น พัง\n')
            c_cp, _, e_cp = self._run_script(main_cp)
            self.assertEqual(c_cp, EXIT_RUNTIME_ERROR)
            self.assertIn("[IMPORT E404]", e_cp)

    def test_t40_module_type_dict_key_rejection_and_stdlib_hook(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(root / "คณิต.thc", "ให้ พาย = 3.14\n")
            self._write(root / "มาตรฐาน" / "ไม่มีจริง.thc", "ให้ ปลอม = 1\n")

            f_type = self._write(
                root / "t40_type.thc",
                'นำเข้า "คณิต.thc" เป็น คณิต\nแสดง(ชนิด(คณิต) == "โมดูล", ตรวจชนิด(คณิต, "โมดูล"))\n',
            )
            c1, out1, err1 = self._run_script(f_type)
            self.assertEqual(c1, EXIT_OK, msg=err1)
            self.assertEqual(out1, "จริง <โมดูล 'คณิต.thc'>\n")

            f_key = self._write(
                root / "t40_key.thc",
                'นำเข้า "คณิต.thc" เป็น คณิต\nให้ พจ = {คณิต: 1}\n',
            )
            c2, _, err2 = self._run_script(f_key)
            self.assertEqual(c2, EXIT_RUNTIME_ERROR)
            self.assertIn("[RUNTIME E302]", err2)

            f_std = self._write(
                root / "t40_std.thc",
                'นำเข้า "มาตรฐาน/ไม่มีจริง" เป็น ไม่มีจริง\n',
            )
            c3, _, err3 = self._run_script(f_std)
            self.assertEqual(c3, EXIT_RUNTIME_ERROR)
            self.assertIn("[IMPORT E401]", err3)
            self.assertIn("มาตรฐาน/ไม่มีจริง", err3)


class TestGoldenSuiteT41ToT50(unittest.TestCase):
    """Golden Test Cases T41–T50 from ThaiCode v0.4 Spec Section 5.1."""

    def _write(self, path: Path, text: str, *, bom: bool = False) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8-sig" if bom else "utf-8")
        return path

    def _run_script(self, path: Path) -> tuple[int, str, str]:
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        code = run_file(path, stdout=out_buf, stderr=err_buf)
        return code, out_buf.getvalue(), err_buf.getvalue()

    def test_t41_stdlib_file_bom_overwrite_exists_and_append(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "อ่าน_bom.txt").write_bytes("\ufeffข้อมูลภาษาไทย\n".encode("utf-8"))
            script = self._write(
                root / "t41.thc",
                "\n".join(
                    [
                        'นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์',
                        'ให้ เนื้อหา = ไฟล์.อ่านข้อความ("อ่าน_bom.txt")',
                        'ให้ พาธ = ไฟล์.เขียนข้อความ("บันทึก.txt", "หนึ่ง\\n")',
                        'ไฟล์.ต่อท้ายข้อความ("บันทึก.txt", "สอง\\n")',
                        'แสดง(เนื้อหา == "ข้อมูลภาษาไทย\\n", ไฟล์.มีไฟล์("บันทึก.txt"), พาธ)',
                        'แสดง(ไฟล์.อ่านข้อความ("บันทึก.txt") == "หนึ่ง\\nสอง\\n")',
                    ]
                ),
            )
            c1, out1, err1 = self._run_script(script)
            self.assertEqual(c1, EXIT_OK, msg=err1)
            self.assertEqual(out1, "จริง จริง บันทึก.txt\nจริง\n")
            self.assertFalse((root / "บันทึก.txt").read_bytes().startswith(b"\xef\xbb\xbf"))

            # Overwrite blocked by default -> E502; overwrite=True succeeds
            s_block = self._write(
                root / "t41_block.thc",
                'นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์\nไฟล์.เขียนข้อความ("บันทึก.txt", "ทับ")\n',
            )
            c2, _, err2 = self._run_script(s_block)
            self.assertEqual(c2, EXIT_RUNTIME_ERROR)
            self.assertIn("[STDLIB E502]", err2)

            s_ok = self._write(
                root / "t41_ok.thc",
                'นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์\nไฟล์.เขียนข้อความ("บันทึก.txt", "ทับแล้ว", { "เขียนทับ": จริง })\nแสดง(ไฟล์.อ่านข้อความ("บันทึก.txt"))\n',
            )
            c3, out3, err3 = self._run_script(s_ok)
            self.assertEqual(c3, EXIT_OK, msg=err3)
            self.assertEqual(out3, "ทับแล้ว\n")

    def test_t42_stdlib_file_win32_security_e501_and_cp874_e503(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "cp874.txt").write_bytes("สวัสดี".encode("cp874"))
            bad_paths = [
                "CON.txt",
                "NUL",
                "COM1",
                "LPT¹.txt",
                "../นอก.txt",
                r"C:\Windows\win.ini",
                "C:foo.txt",
                r"\\server\share\a.txt",
                "file.txt ",
                "file.",
            ]
            for idx, bad_path in enumerate(bad_paths):
                with self.subTest(bad_path=bad_path):
                    f = self._write(
                        root / f"t42_{idx}.thc",
                        f'นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์\nไฟล์.ตรวจเส้นทางปลอดภัย({bad_path!r})\n',
                    )
                    c, _, err = self._run_script(f)
                    self.assertEqual(c, EXIT_RUNTIME_ERROR)
                    self.assertIn("[STDLIB E501]", err)

            f_cp = self._write(
                root / "t42_cp874.thc",
                'นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์\nไฟล์.อ่านข้อความ("cp874.txt")\n',
            )
            c_cp, _, err_cp = self._run_script(f_cp)
            self.assertEqual(c_cp, EXIT_RUNTIME_ERROR)
            self.assertIn("[STDLIB E503]", err_cp)

    def test_t43_stdlib_json_thai_utf8_bom_and_file_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = self._write(
                root / "t43.thc",
                "\n".join(
                    [
                        'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน',
                        'ให้ ข้อมูล = { "ชื่อ": "ไทยโค้ด", "รุ่น": 4 }',
                        'ให้ ข้อความ_json = เจสัน.แปลงเป็น_JSON(ข้อมูล)',
                        'ให้ จาก_bom = เจสัน.อ่าน_JSON("\\ufeff" + ข้อความ_json)',
                        'เจสัน.เขียนไฟล์_JSON("ข้อมูล.json", ข้อมูล, { "จัดย่อหน้า": 2 })',
                        'ให้ อ่านกลับ = เจสัน.อ่านไฟล์_JSON("ข้อมูล.json")',
                        'แสดง(ข้อความ_json)',
                        'แสดง(จาก_bom["ชื่อ"], อ่านกลับ["รุ่น"])',
                    ]
                ),
            )
            c, out, err = self._run_script(script)
            self.assertEqual(c, EXIT_OK, msg=err)
            self.assertIn("ไทยโค้ด", out)
            self.assertNotIn("\\u0e", out.lower())
            self.assertIn("ไทยโค้ด 4\n", out)

    def test_t44_stdlib_json_rfc8259_strict_guards_and_float_as_str(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            e504_scripts = [
                ("decode_nan", 'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน\nเจสัน.อ่าน_JSON("NaN")\n'),
                ("decode_inf", 'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน\nเจสัน.อ่าน_JSON("Infinity")\n'),
                (
                    "non_str_key",
                    'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน\nเจสัน.แปลงเป็น_JSON({ 1: "ก" })\n',
                ),
                (
                    "dup_key",
                    'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน\nเจสัน.อ่าน_JSON(\'{"ก": 1, "ก": 2}\')\n',
                ),
                (
                    "cycle",
                    'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน\nให้ ล = []\nเพิ่มท้าย(ล, ล)\nเจสัน.แปลงเป็น_JSON(ล)\n',
                ),
            ]
            for label, src in e504_scripts:
                with self.subTest(case=label):
                    f = self._write(root / f"t44_{label}.thc", src)
                    c, _, err = self._run_script(f)
                    self.assertEqual(c, EXIT_RUNTIME_ERROR)
                    self.assertIn("[STDLIB E504]", err)

            # v1.0.0 Tier A: float arithmetic overflow fails fast with E302 before reaching JSON
            f_inf_arith = self._write(
                root / "t44_encode_inf.thc",
                'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน\nให้ x = 10.0 ** 308 * 10.0\nเจสัน.แปลงเป็น_JSON(x)\n',
            )
            c_inf, _, err_inf = self._run_script(f_inf_arith)
            self.assertEqual(c_inf, EXIT_RUNTIME_ERROR)
            self.assertIn("[RUNTIME E302]", err_inf)

            f_str_float = self._write(
                root / "t44_float_str.thc",
                'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน\nให้ ผล = เจสัน.อ่าน_JSON(\'{"ราคา": 10.25}\', { "ทศนิยมเป็นข้อความ": จริง })\nแสดง(ชนิด(ผล["ราคา"]), ผล["ราคา"])\n',
            )
            c_ok, out_ok, err_ok = self._run_script(f_str_float)
            self.assertEqual(c_ok, EXIT_OK, msg=err_ok)
            self.assertEqual(out_ok, "ข้อความ 10.25\n")

    def test_t45_stdlib_date_be_leap_years_and_maxyear(self) -> None:
        code, out, err = exec_via_runner(
            "\n".join(
                [
                    'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่',
                    "แสดง(วันที่.ตรวจปีอธิกสุรทิน_พศ(2567), วันที่.ตรวจปีอธิกสุรทิน_พศ(2568), วันที่.ตรวจปีอธิกสุรทิน_พศ(2543), วันที่.ตรวจปีอธิกสุรทิน_พศ(2443))",
                    "ให้ ว = วันที่.สร้างวันที่_พศ(2567, 2, 29)",
                    'แสดง(ว["iso"])',
                ]
            )
        )
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertEqual(out, "จริง เท็จ จริง เท็จ\n2024-02-29\n")

        for bad in (
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\nวันที่.สร้างวันที่_พศ(2568, 2, 29)',
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\nวันที่.ตรวจปีอธิกสุรทิน_พศ(10543)',
        ):
            c_err, _, e_err = exec_via_runner(bad)
            self.assertEqual(c_err, EXIT_RUNTIME_ERROR)
            self.assertIn("[STDLIB E505]", e_err)

    def test_t46_stdlib_date_timezone_fallback_formatting_and_iso8601(self) -> None:
        script = "\n".join(
            [
                'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่',
                "ให้ ตอนนี้ = วันที่.เวลาไทยตอนนี้()",
                "ให้ วว = วันที่.สร้างวันเวลา_พศ(2567, 2, 29, 14, 30, 0)",
                'แสดง(ตอนนี้["เขตเวลา"])',
                'แสดง(วันที่.จัดรูปแบบวันที่ไทย(วว, { "รูปแบบ": "เต็ม" }))',
                'แสดง(วันที่.จัดรูปแบบวันที่ไทย(วว, { "รูปแบบ": "ย่อ", "แสดงเวลา": จริง }))',
                'แสดง(วันที่.จัดรูปแบบวันที่ไทย(วว, { "รูปแบบ": "ตัวเลข", "เลขไทย": จริง }))',
                'ให้ ไทย = วันที่.อ่าน_ISO8601("2024-02-29T07:30:00Z")',
                'แสดง(ไทย["iso"])',
            ]
        )
        with mock.patch(
            "thaicode.stdlib.mod_date.ZoneInfo",
            side_effect=ZoneInfoNotFoundError("Asia/Bangkok"),
        ):
            code, out, err = exec_via_runner(script)
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertEqual(
            out,
            "\n".join(
                [
                    "+07:00",
                    "29 กุมภาพันธ์ 2567",
                    "29 ก.พ. 2567 14:30:00",
                    "๒๙/๐๒/๒๕๖๗",
                    "2024-02-29T14:30:00+07:00",
                ]
            )
            + "\n",
        )

        # Reject naive datetime with E505
        c_naive, _, e_naive = exec_via_runner(
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\nวันที่.อ่าน_ISO8601("2024-02-29T14:30:00")'
        )
        self.assertEqual(c_naive, EXIT_RUNTIME_ERROR)
        self.assertIn("[STDLIB E505]", e_naive)

    def test_t47_stdlib_baht_decimal_precision_and_rounding(self) -> None:
        code, out, err = exec_via_runner(
            "\n".join(
                [
                    'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน',
                    'แสดง(เงิน.บวก("0.1", "0.2"), เงิน.ลบ("1000.00", "999.90"), เงิน.คูณ("100.10", 3))',
                    'แสดง(เงิน.เงินบาท("10.025", { "โหมด": "HALF_UP" }), เงิน.เงินบาท("10.025", { "โหมด": "HALF_EVEN" }))',
                ]
            )
        )
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertEqual(out, "0.30 0.10 300.30\n10.03 10.02\n")

    def test_t48_stdlib_baht_vat_split_and_e507(self) -> None:
        code, out, err = exec_via_runner(
            "\n".join(
                [
                    'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน',
                    'ให้ แยก = เงิน.คำนวณภาษี_VAT("100.00")',
                    'ให้ รวม = เงิน.คำนวณภาษี_VAT("107.00", "7", { "รวมภาษีแล้ว": จริง })',
                    'ให้ แบ่ง = เงิน.แบ่งเงินบาท("100.00", 3)',
                    'แสดง(แยก["ยอดก่อนภาษี"], แยก["ภาษี"], แยก["ยอดรวม"])',
                    'แสดง(รวม["ยอดก่อนภาษี"], รวม["ภาษี"], รวม["ยอดรวม"])',
                    "แสดง(แบ่ง)",
                ]
            )
        )
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertEqual(
            out,
            '100.00 7.00 107.00\n100.00 7.00 107.00\n["33.34", "33.33", "33.33"]\n',
        )

        for bad in (
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แบ่งเงินบาท("100.00", 0)',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.คำนวณภาษี_VAT("100.00", "-7")',
        ):
            c_err, _, e_err = exec_via_runner(bad)
            self.assertEqual(c_err, EXIT_RUNTIME_ERROR)
            self.assertIn("[STDLIB E507]", e_err)

    def test_t49_stdlib_baht_thai_digits_and_whitelist_e506(self) -> None:
        code, out, err = exec_via_runner(
            "\n".join(
                [
                    'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน',
                    'แสดง(เงิน.แปลงเลขอารบิก("๑๒๓.๔๕"), เงิน.แปลงเลขไทย("123.45"))',
                    'แสดง(เงิน.แปลงตัวเลข("๑,๒๓๔.๕๐", { "อนุญาตคอมมา": จริง }))',
                ]
            )
        )
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertEqual(out, "123.45 ๑๒๓.๔๕\n1234.50\n")

        for bad_expr in (
            "เงิน.เงินบาท(0.1)",
            "เงิน.เงินบาท(จริง)",
            'เงิน.แปลงตัวเลข("١٢٣")',
            'เงิน.แปลงตัวเลข("१२३")',
            'เงิน.แปลงตัวเลข("²")',
            'เงิน.แปลงตัวเลข("½")',
            'เงิน.แปลงตัวเลข("NaN")',
        ):
            with self.subTest(bad_expr=bad_expr):
                c_err, _, e_err = exec_via_runner(
                    f'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\n{bad_expr}'
                )
                self.assertEqual(c_err, EXIT_RUNTIME_ERROR)
                self.assertIn("[STDLIB E506]", e_err)

    def test_t50_full_4_module_integration_immutability_and_receipt_demo(self) -> None:
        # 1. Module type is "โมดูล"
        c1, out1, err1 = exec_via_runner(
            'นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์\nแสดง(ชนิด(ไฟล์) == "โมดูล")'
        )
        self.assertEqual(c1, EXIT_OK, msg=err1)
        self.assertEqual(out1, "จริง\n")

        # 2. Mutating stdlib module attribute -> ParseError E205 (exit 65)
        c2, _, err2 = exec_via_runner(
            'นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์\nไฟล์.อ่านข้อความ = 1'
        )
        self.assertEqual(c2, EXIT_SYNTAX_ERROR)
        self.assertIn("[PARSE E205]", err2)

        # 3. Unknown stdlib module -> ImportError E401 (exit 70)
        c3, _, err3 = exec_via_runner('นำเข้า "มาตรฐาน/ไม่มีชื่อนี้" เป็น ก')
        self.assertEqual(c3, EXIT_RUNTIME_ERROR)
        self.assertIn("[IMPORT E401]", err3)

        # 4. Run examples/07-thai-stdlib-demo/หลัก.thc on an isolated temp copy
        demo_src = PROJECT_ROOT / "examples" / "07-thai-stdlib-demo" / "หลัก.thc"
        self.assertTrue(demo_src.is_file(), f"Missing {demo_src}")
        with tempfile.TemporaryDirectory() as tmp:
            demo_copy = Path(tmp) / "หลัก.thc"
            shutil.copy2(demo_src, demo_copy)
            c4, out4, err4 = self._run_script(demo_copy)
            self.assertEqual(c4, EXIT_OK, msg=err4)
            self.assertIn("ร้านกาแฟไทยโค้ด", out4)
            self.assertIn("15 ธันวาคม 2569 14:30:00", out4)
            self.assertIn("๑๕ ธ.ค. ๒๕๖๙", out4)
            self.assertIn("ยอดก่อนภาษี: 251.25 บาท | VAT 7%: 17.59 บาท", out4)
            self.assertIn("ยอดสุทธิ: 268.84 บาท ( ๒๖๘.๘๔ บาท )", out4)
            self.assertIn('["89.62", "89.61", "89.61"]', out4)
            self.assertTrue((Path(tmp) / "ผลลัพธ์" / "ใบเสร็จ.json").is_file())


class TestExceptionFirewallAndDebugInternal(unittest.TestCase):
    """Verify Exception Firewall (Exit 70), --debug-internal logging, and File I/O (Exit 66)."""

    def test_unexpected_internal_bug_returns_70_without_traceback(self) -> None:
        with mock.patch.object(
            Evaluator, "evaluate", side_effect=RuntimeError("simulated bug")
        ):
            code, out, err = exec_via_cli(["-c", "แสดง(1)"])

        self.assertEqual(code, EXIT_INTERNAL_ERROR)
        self.assertEqual(code, 70)
        self.assertEqual(out, "")
        self.assertIn("[INTERNAL 70 / THC-INT-001]", err)
        self.assertNotIn("Traceback (most recent call last):", err)
        self.assertNotIn("simulated bug", err)

    def test_unexpected_internal_bug_with_debug_internal_logs_traceback(self) -> None:
        with mock.patch.object(
            Evaluator, "evaluate", side_effect=RuntimeError("simulated bug")
        ):
            code, out, err = exec_via_cli(["--debug-internal", "-c", "แสดง(1)"])

        self.assertEqual(code, EXIT_INTERNAL_ERROR)
        self.assertEqual(code, 70)
        self.assertEqual(out, "")
        self.assertIn("[INTERNAL 70 / THC-INT-001]", err)
        self.assertIn("[DEBUG-INTERNAL]", err)
        self.assertIn("Traceback (most recent call last):", err)
        self.assertIn("simulated bug", err)

    def test_lang_error_with_and_without_debug_internal(self) -> None:
        with self.subTest("without --debug-internal"):
            code, _, err = exec_via_cli(["-c", "ให้ x = 10 / 0"])
            self.assertEqual(code, EXIT_RUNTIME_ERROR)
            self.assertEqual(code, 65)
            self.assertIn("[RUNTIME E303]", err)
            self.assertNotIn("[DEBUG-INTERNAL]", err)
            self.assertNotIn("Traceback (most recent call last):", err)

        with self.subTest("with --debug-internal"):
            code, _, err = exec_via_cli(["--debug-internal", "-c", "ให้ x = 10 / 0"])
            self.assertEqual(code, EXIT_RUNTIME_ERROR)
            self.assertEqual(code, 65)
            self.assertIn("[RUNTIME E303]", err)
            self.assertIn("[DEBUG-INTERNAL]", err)
            self.assertIn("division_by_zero", err)
            self.assertIn("Traceback (most recent call last):", err)

    def test_missing_file_returns_66_without_traceback(self) -> None:
        code, out, err = exec_via_cli(["nonexistent_thaicode_script_12345.thc"])
        self.assertEqual(code, EXIT_IO_ERROR)
        self.assertEqual(out, "")
        self.assertIn("ไม่พบไฟล์", err)
        self.assertNotIn("FileNotFoundError", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_directory_path_returns_66_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            code, out, err = exec_via_cli([tmpdir])
        self.assertEqual(code, EXIT_IO_ERROR)
        self.assertEqual(out, "")
        self.assertIn("โฟลเดอร์", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_invalid_utf8_file_returns_66_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_file = Path(tmpdir) / "bad_encoding.thc"
            bad_file.write_bytes(b"\xff\xfe\x00\x80")
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            code = run_file(bad_file, stdout=out_buf, stderr=err_buf)

        self.assertEqual(code, EXIT_IO_ERROR)
        self.assertEqual(out_buf.getvalue(), "")
        self.assertIn("UTF-8", err_buf.getvalue())
        self.assertNotIn("UnicodeDecodeError", err_buf.getvalue())
        self.assertNotIn("Traceback (most recent call last):", err_buf.getvalue())

    def test_conflicting_file_and_code_flag_rejected(self) -> None:
        code, out, err = exec_via_cli(["-c", "แสดง(1)", "examples/example.thc"])
        self.assertEqual(code, EXIT_USAGE_ERROR)
        self.assertEqual(out, "")
        self.assertIn("[CLI", err)


class TestReplMode(unittest.TestCase):
    """Verify interactive & piped REPL behavior, multiline blocks, and recovery."""

    def test_is_incomplete_input_detection(self) -> None:
        incomplete_cases = [
            "ถ้า จริง",
            "ถ้า จริง\n    แสดง(1)",
            "ถ้า จริง\n    แสดง(1)\nไม่งั้น",
            "นิยาม บวก(ก, ข)",
            "ขณะที่ จริง",
            "สำหรับ ก = 1 ถึง 5",
            "ให้ x = (1 +",
            "ให้ รายการ = [1, 2,",
            'ให้ ข้อมูล = {\n    "ชื่อ": "ข้าวสาร",',
        ]
        for snippet in incomplete_cases:
            with self.subTest(incomplete=snippet):
                self.assertTrue(is_incomplete_input(snippet))

        complete_or_error_cases = [
            "",
            "   ",
            "10 + 5",
            "ถ้า จริง\n    แสดง(1)\nจบ",
            "ถ้า ค่าเฉลี่ย == * 2",
            "ให้ x = 1 +",
            'ให้ ข้อความ = "ไม่ปิด',
            "ให้ ค่า\u200bรวม = 5",
        ]
        for snippet in complete_or_error_cases:
            with self.subTest(complete_or_err=snippet):
                self.assertFalse(is_incomplete_input(snippet))

    def test_repl_expression_echo_persistent_state_and_global_redefine(self) -> None:
        script = "\n".join(
            [
                "10 + 5 * 2",
                "ให้ ก = 7",
                "ก * 3",
                "ให้ ก = 100",
                "ก",
                'แสดง("สวัสดี")',
                ":ออก",
            ]
        ) + "\n"
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        code = run_repl(
            stdin=io.StringIO(script),
            stdout=out_buf,
            stderr=err_buf,
            interactive=False,
        )
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(err_buf.getvalue(), "")
        self.assertEqual(out_buf.getvalue(), "20\n21\n100\nสวัสดี\n")

    def test_repl_multiline_function_block_and_grouping(self) -> None:
        script = "\n".join(
            [
                "นิยาม ยกกำลังสอง(น)",
                "    คืนค่า น * น",
                "จบ",
                "ให้ ผล = (",
                "    ยกกำลังสอง(4) +",
                "    ยกกำลังสอง(3)",
                ")",
                "ให้ พจ = {",
                '    "ผลลัพธ์": ผล,',
                "}",
                'พจ["ผลลัพธ์"]',
                ":quit",
            ]
        ) + "\n"
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        code = run_repl(
            stdin=io.StringIO(script),
            stdout=out_buf,
            stderr=err_buf,
            interactive=True,
        )
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(err_buf.getvalue(), "")
        out = out_buf.getvalue()
        self.assertIn(REPL_PRIMARY_PROMPT, out)
        self.assertIn(REPL_CONTINUATION_PROMPT, out)
        self.assertIn("25\n", out)

    def test_repl_recovers_after_errors_and_supports_meta_commands(self) -> None:
        script = "\n".join(
            [
                ":ช่วยเหลือ",
                "ให้ คงอยู่ = 42",
                "ให้ ผิด = 10 / 0",
                "ถ้า ค่าเฉลี่ย == * 2",
                "คงอยู่",
                ":ล้าง",
                "คงอยู่",
                ":exit",
            ]
        ) + "\n"
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        code = run_repl(
            stdin=io.StringIO(script),
            stdout=out_buf,
            stderr=err_buf,
            interactive=False,
        )
        self.assertEqual(code, EXIT_OK)
        out = out_buf.getvalue()
        err = err_buf.getvalue()
        self.assertIn(":ช่วยเหลือ", out)
        self.assertIn("42\n", out)
        self.assertIn("ล้างตัวแปร", out)
        self.assertIn("[RUNTIME E303]", err)
        self.assertIn("[PARSE E204]", err)
        self.assertIn("[RUNTIME E301]", err)
        self.assertNotIn("Traceback (most recent call last):", err)

    def test_repl_eof_flushes_incomplete_buffer_cleanly(self) -> None:
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        runner = Runner(stdout=out_buf, stderr=err_buf, is_repl=True)
        code = runner.run_repl(stdin=io.StringIO("ถ้า จริง\nแสดง(1)"), interactive=False)
        self.assertEqual(code, EXIT_OK)
        self.assertIn("[PARSE E202]", err_buf.getvalue())
        self.assertNotIn("Traceback (most recent call last):", err_buf.getvalue())

    def test_repl_clear_preserves_all_4_stdlib_modules(self) -> None:
        script = "\n".join(
            [
                'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน',
                'เงิน.บวก("0.1", "0.2")',
                ":ล้าง",
                'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน',
                'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่',
                'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน',
                'นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์',
                'แสดง(เงิน.บวก("1.20", "0.30"), วันที่.ตรวจปีอธิกสุรทิน_พศ(2567), ชนิด(เจสัน), ชนิด(ไฟล์))',
                ":ออก",
            ]
        ) + "\n"
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        code = run_repl(
            stdin=io.StringIO(script),
            stdout=out_buf,
            stderr=err_buf,
            interactive=False,
        )
        self.assertEqual(code, EXIT_OK, msg=err_buf.getvalue())
        self.assertEqual(err_buf.getvalue(), "")
        out = out_buf.getvalue()
        self.assertIn("0.30\n", out)
        self.assertIn("1.50 จริง โมดูล โมดูล\n", out)


class TestCliSubprocessEndToEnd(unittest.TestCase):
    """Run ``python -m thaicode`` as a real OS subprocess to verify exit codes & UTF-8."""

    def _run_subprocess(
        self,
        args: list[str],
        *,
        stdin_text: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC_DIR)
        env["PYTHONUTF8"] = "1"
        return subprocess.run(
            [sys.executable, "-m", "thaicode", *args],
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=str(PROJECT_ROOT),
            check=False,
        )

    def test_subprocess_example_thc(self) -> None:
        self.assertTrue(EXAMPLE_THC.is_file(), f"Missing {EXAMPLE_THC}")
        proc = self._run_subprocess([str(EXAMPLE_THC)])
        self.assertEqual(proc.returncode, EXIT_OK, msg=proc.stderr)
        self.assertEqual(proc.stdout, "พบจำนวนเฉพาะ: 4 ตัว ได้แก่ [2, 3, 5, 7]\n")
        self.assertEqual(proc.stderr, "")

    def test_subprocess_version(self) -> None:
        proc = self._run_subprocess(["--version"])
        self.assertEqual(proc.returncode, EXIT_OK)
        self.assertEqual(__version__, "2.1.1")
        self.assertEqual(LANG_SPEC_VERSION, "2.0.0")
        self.assertEqual(CLI_CONTRACT_VERSION, "1.0")
        self.assertEqual(
            proc.stdout.strip(),
            f"thc {__version__} (lang {LANG_SPEC_VERSION}, cli-contract {CLI_CONTRACT_VERSION}, engine python)",
        )

    def test_subprocess_v03_modules_demo_example_thc(self) -> None:
        demo_main = PROJECT_ROOT / "examples" / "06-modules-demo" / "หลัก.thc"
        self.assertTrue(demo_main.is_file(), f"Missing {demo_main}")
        proc = self._run_subprocess([str(demo_main)])
        self.assertEqual(proc.returncode, EXIT_OK, msg=proc.stderr)
        self.assertIn("ชนิดของโมดูล: โมดูล <โมดูล 'คณิต.thc'>", proc.stdout)
        self.assertIn("พื้นที่วงกลมรัศมี 5: 78.54", proc.stdout)
        self.assertIn("บวก/ลบเลข: 200 155", proc.stdout)
        self.assertIn("ยอดสุทธิรวมภาษี 7%: 963.0", proc.stdout)
        self.assertEqual(proc.stderr, "")

    def test_subprocess_v02_dict_example_thc(self) -> None:
        dict_example = PROJECT_ROOT / "examples" / "05-dict-and-closure.thc"
        self.assertTrue(dict_example.is_file(), f"Missing {dict_example}")
        proc = self._run_subprocess([str(dict_example)])
        self.assertEqual(proc.returncode, EXIT_OK, msg=proc.stderr)
        self.assertIn("จำนวนรายการสินค้าทั้งหมด: 3", proc.stdout)
        self.assertIn("ข้าวสาร ราคา 220 บาท คงเหลือ 8 ชิ้น", proc.stdout)
        self.assertIn("ไข่ไก่ ราคา 135 บาท คงเหลือ 17 ชิ้น", proc.stdout)
        self.assertEqual(proc.stderr, "")

    def test_subprocess_t19_firewall_exit_65(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            script_path = Path(tmpdir) / "t19.thc"
            script_path.write_text("ให้ x = (1 +\nแสดง(ไม่มีตัวแปร)", encoding="utf-8")
            proc = self._run_subprocess([str(script_path)])

        self.assertEqual(proc.returncode, EXIT_SYNTAX_ERROR)
        self.assertEqual(proc.stdout, "")
        self.assertIn("[PARSE E202]", proc.stderr)
        self.assertNotIn("E301", proc.stderr)
        self.assertNotIn("Traceback (most recent call last):", proc.stderr)

    def test_subprocess_t17_runtime_exit_70(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            script_path = Path(tmpdir) / "t17.thc"
            script_path.write_text("ให้ x = 10 / (2 - 2)\n", encoding="utf-8")
            proc = self._run_subprocess([str(script_path)])

        self.assertEqual(proc.returncode, EXIT_RUNTIME_ERROR)
        self.assertEqual(proc.stdout, "")
        self.assertIn("[RUNTIME E303]", proc.stderr)
        self.assertNotIn("ZeroDivisionError", proc.stderr)
        self.assertNotIn("Traceback (most recent call last):", proc.stderr)

    def test_subprocess_non_tty_bare_invocation_returns_64_and_stdin_run_works(self) -> None:
        # Bare invocation on non-TTY must fail-fast with Exit 64 (CLI Contract v1.0)
        bare_proc = self._run_subprocess([], stdin_text="แสดง(1)\n")
        self.assertEqual(bare_proc.returncode, EXIT_USAGE_ERROR)
        self.assertEqual(bare_proc.stdout, "")
        self.assertIn("THC-CLI-NON-INTERACTIVE", bare_proc.stderr)

        # Piping ThaiCode source via `run -` must execute cleanly
        pipe_proc = self._run_subprocess(
            ["run", "-"],
            stdin_text="ให้ คะแนน = 10 + 5 * 2\nแสดง(คะแนน)\n",
        )
        self.assertEqual(pipe_proc.returncode, EXIT_OK, msg=pipe_proc.stderr)
        self.assertEqual(pipe_proc.stdout, "20\n")
        self.assertEqual(pipe_proc.stderr, "")


@unittest.skipUnless(sys.platform == "win32", "Windows .cmd shim tests")
class TestWindowsCmdShim(unittest.TestCase):
    """Verify portable Zero-Dependency Windows shim bin\\thaicode.cmd from external CWDs."""

    SHIM_CMD = PROJECT_ROOT / "bin" / "thaicode.cmd"

    def _run_shim(
        self,
        args: list[str],
        *,
        cwd: Path,
        stdin_text: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        self.assertTrue(self.SHIM_CMD.is_file(), f"Missing {self.SHIM_CMD}")
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        return subprocess.run(
            [str(self.SHIM_CMD), *args],
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=str(cwd),
            check=False,
        )

    def test_cmd_shim_version_from_external_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            proc = self._run_shim(["--version"], cwd=Path(tmpdir))
        self.assertEqual(proc.returncode, EXIT_OK, msg=proc.stderr)
        self.assertEqual(
            proc.stdout.strip(),
            f"thc {__version__} (lang {LANG_SPEC_VERSION}, cli-contract {CLI_CONTRACT_VERSION}, engine python)",
        )
        self.assertEqual(proc.stderr, "")

    def test_cmd_shim_thai_filename_with_spaces_from_external_cwd(self) -> None:
        with (
            tempfile.TemporaryDirectory() as script_dir,
            tempfile.TemporaryDirectory() as run_cwd,
        ):
            thai_script = Path(script_dir) / "ทดสอบ สคริปต์ ไทย.thc"
            thai_script.write_text(
                'ให้ ข้อความทัก = "สวัสดี ไทยโค้ด v0.2.1"\nแสดง(ข้อความทัก)\n',
                encoding="utf-8",
            )
            proc = self._run_shim([str(thai_script)], cwd=Path(run_cwd))
        self.assertEqual(proc.returncode, EXIT_OK, msg=proc.stderr)
        self.assertEqual(proc.stdout, "สวัสดี ไทยโค้ด v0.2.1\n")
        self.assertEqual(proc.stderr, "")

    def test_cmd_shim_inline_code_and_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cwd = Path(tmpdir)
            ok_proc = self._run_shim(["-c", "แสดง('สวัสดี ไทยโค้ด', 10 + 5 * 2)"], cwd=cwd)
            self.assertEqual(ok_proc.returncode, EXIT_OK, msg=ok_proc.stderr)
            self.assertEqual(ok_proc.stdout, "สวัสดี ไทยโค้ด 20\n")

            syn_proc = self._run_shim(["-c", "คืนค่า 1"], cwd=cwd)
            self.assertEqual(syn_proc.returncode, EXIT_SYNTAX_ERROR)
            self.assertIn("[RESOLVE E251]", syn_proc.stderr)

            rt_proc = self._run_shim(["-c", "แสดง(10 / 0)"], cwd=cwd)
            self.assertEqual(rt_proc.returncode, EXIT_RUNTIME_ERROR)
            self.assertIn("[RUNTIME E303]", rt_proc.stderr)

    def test_cmd_shim_non_tty_bare_returns_64_and_stdin_run_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bare_proc = self._run_shim([], cwd=Path(tmpdir), stdin_text="แสดง(1)\n")
            self.assertEqual(bare_proc.returncode, EXIT_USAGE_ERROR)
            self.assertEqual(bare_proc.stdout, "")
            self.assertIn("THC-CLI-NON-INTERACTIVE", bare_proc.stderr)

            proc = self._run_shim(
                ["run", "-"],
                cwd=Path(tmpdir),
                stdin_text='ให้ ร้าน = {"ชื่อ": "ข้าวสาร", "ราคา": 220}\nแสดง(ร้าน["ชื่อ"], ร้าน["ราคา"])\n',
            )
        self.assertEqual(proc.returncode, EXIT_OK, msg=proc.stderr)
        self.assertEqual(proc.stdout, "ข้าวสาร 220\n")
        self.assertEqual(proc.stderr, "")

    def test_cmd_shim_v03_multifile_modules_from_external_cwd(self) -> None:
        demo_main = PROJECT_ROOT / "examples" / "06-modules-demo" / "หลัก.thc"
        with tempfile.TemporaryDirectory() as run_cwd:
            proc = self._run_shim([str(demo_main)], cwd=Path(run_cwd))
        self.assertEqual(proc.returncode, EXIT_OK, msg=proc.stderr)
        self.assertIn("ยอดสุทธิรวมภาษี 7%: 963.0", proc.stdout)
        self.assertEqual(proc.stderr, "")

    def test_cmd_shim_v04_thai_stdlib_demo_from_external_cwd(self) -> None:
        demo_src = PROJECT_ROOT / "examples" / "07-thai-stdlib-demo" / "หลัก.thc"
        with (
            tempfile.TemporaryDirectory() as script_dir,
            tempfile.TemporaryDirectory() as run_cwd,
        ):
            demo_copy = Path(script_dir) / "หลัก.thc"
            shutil.copy2(demo_src, demo_copy)
            proc = self._run_shim([str(demo_copy)], cwd=Path(run_cwd))
            self.assertEqual(proc.returncode, EXIT_OK, msg=proc.stderr)
            self.assertIn("ยอดสุทธิ: 268.84 บาท ( ๒๖๘.๘๔ บาท )", proc.stdout)
            self.assertEqual(proc.stderr, "")
            self.assertTrue((Path(script_dir) / "ผลลัพธ์" / "ใบเสร็จ.json").is_file())


if __name__ == "__main__":
    unittest.main()
