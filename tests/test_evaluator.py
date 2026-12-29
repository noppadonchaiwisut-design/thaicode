"""Unit tests for Stage 4 (Evaluator, ThaiDict, 16 Built-ins & E301–E307) of ThaiCode v0.2."""

from __future__ import annotations

import io
import math
import unittest

from thaicode import (
    EXIT_RUNTIME_ERROR,
    EXIT_SYNTAX_ERROR,
    Environment,
    Evaluator,
    LangRuntimeError,
    ResolveError,
    ThaiDict,
    format_value,
    is_equal,
    is_truthy,
    parse_source,
    run_source,
    type_name_th,
)
from thaicode.tokens import SourceSpan


def run_capture(
    source: str,
    *,
    is_repl: bool = False,
    max_call_depth: int = 200,
) -> tuple[object, str]:
    """Run ``source`` and return ``(last_value, stdout_text)``."""
    buf = io.StringIO()
    result = run_source(
        source,
        output=buf,
        is_repl=is_repl,
        max_call_depth=max_call_depth,
    )
    return result, buf.getvalue()


class TestGoldenEndToEndAndRuntimeErrors(unittest.TestCase):
    """Verify Golden Tests T01–T03, T14–T18 and Spec 3.3 example.thc end-to-end."""

    def test_t01_t02_t03_valid_execution(self) -> None:
        # T01
        _, out1 = run_capture(
            'ให้ คะแนน = 10 + 5 * 2\nถ้า คะแนน == 20\nแสดง("ผ่าน")\nจบ'
        )
        self.assertEqual(out1, "ผ่าน\n")

        # T02 (valid Thai digit suffix)
        _, out2 = run_capture("ให้ ตัวแปร๑ = 10 + 5\nแสดง(ตัวแปร๑)")
        self.assertEqual(out2, "15\n")

        # T03 (maiyamok identifier)
        _, out3 = run_capture("ให้ ซ้ำๆ = 3\nแสดง(ซ้ำๆ * 2)")
        self.assertEqual(out3, "6\n")

    def test_spec_section_3_3_example_program_output(self) -> None:
        example_src = """// โปรแกรมตัวอย่าง ThaiCode v0.2: ค้นหาจำนวนเฉพาะในช่วง 1 ถึง 10
นิยาม เป็นจำนวนเฉพาะ(เลข)
    ถ้า เลข < 2
        คืนค่า เท็จ
    จบ
    ให้ ตัวหาร = 2
    ขณะที่ ตัวหาร * ตัวหาร <= เลข
        ถ้า เลข % ตัวหาร == 0
            คืนค่า เท็จ
        จบ
        ตัวหาร = ตัวหาร + 1
    จบ
    คืนค่า จริง
จบ

ให้ จำนวนที่พบ = 0
ให้ รายการ = []
สำหรับ ค่า = 1 ถึง 10
    ถ้า เป็นจำนวนเฉพาะ(ค่า) == จริง
        จำนวนที่พบ = จำนวนที่พบ + 1
        เพิ่มท้าย(รายการ, ค่า)
    จบ
จบ

แสดง("พบจำนวนเฉพาะ:", จำนวนที่พบ, "ตัว ได้แก่", รายการ)
"""
        _, out = run_capture(example_src)
        self.assertEqual(out, "พบจำนวนเฉพาะ: 4 ตัว ได้แก่ [2, 3, 5, 7]\n")

    def test_t14_multiline_unary_error_points_to_line_one(self) -> None:
        src = "แสดง(-\nจริง)"
        with self.assertRaises(LangRuntimeError) as ctx:
            run_capture(src)
        err = ctx.exception
        self.assertEqual(err.phase, "RUNTIME")
        self.assertEqual(err.code, "E302")
        self.assertEqual(err.exit_code, EXIT_RUNTIME_ERROR)
        self.assertEqual(err.span.line, 1)
        self.assertIn("ตรรกะ", err.message)

    def test_t15_lexical_scoping_undefined_local_e301(self) -> None:
        src = "นิยาม ทดสอบ()\nให้ ลับ = 1\nจบ\nทดสอบ()\nแสดง(ลับ)"
        with self.assertRaises(LangRuntimeError) as ctx:
            run_capture(src)
        err = ctx.exception
        self.assertEqual(err.phase, "RUNTIME")
        self.assertEqual(err.code, "E301")
        self.assertEqual(err.exit_code, EXIT_RUNTIME_ERROR)
        self.assertEqual(err.span.line, 5)
        self.assertIn('"ลับ"', err.message)

    def test_t16_runtime_type_mismatch_e302(self) -> None:
        src = 'แสดง("5" + 1)'
        with self.assertRaises(LangRuntimeError) as ctx:
            run_capture(src)
        err = ctx.exception
        self.assertEqual(err.phase, "RUNTIME")
        self.assertEqual(err.code, "E302")
        self.assertEqual(err.exit_code, EXIT_RUNTIME_ERROR)
        self.assertIn("ข้อความ", err.message)
        self.assertIn("ตัวเลข", err.message)

    def test_t17_division_by_zero_e303(self) -> None:
        src = "ให้ x = 10 / (2 - 2)"
        with self.assertRaises(LangRuntimeError) as ctx:
            run_capture(src)
        err = ctx.exception
        self.assertEqual(err.phase, "RUNTIME")
        self.assertEqual(err.code, "E303")
        self.assertEqual(err.exit_code, EXIT_RUNTIME_ERROR)
        self.assertEqual(err.span.line, 1)
        self.assertIn("ศูนย์", err.message)

    def test_t18_function_arity_mismatch_e304_with_secondary_span(self) -> None:
        src = "นิยาม บวก(ก, ข)\nคืนค่า ก + ข\nจบ\nแสดง(บวก(1))"
        with self.assertRaises(LangRuntimeError) as ctx:
            run_capture(src)
        err = ctx.exception
        self.assertEqual(err.phase, "RUNTIME")
        self.assertEqual(err.code, "E304")
        self.assertEqual(err.exit_code, EXIT_RUNTIME_ERROR)
        self.assertEqual(err.span.line, 4)
        self.assertIsNotNone(err.secondary_span)
        assert err.secondary_span is not None
        self.assertEqual(err.secondary_span.line, 1)
        self.assertIn('"บวก"', err.message)
        self.assertIn("2", err.message)
        self.assertIn("1", err.message)
        self.assertIn("บรรทัด 1", err.hint)


class TestValueSemanticsAndOperators(unittest.TestCase):
    """Verify Spec 5.1 type rules, truthiness, equality, cyclic lists, and operators."""

    def test_truthiness_rule_spec_5_1(self) -> None:
        # Only None (ว่าง) and False (เท็จ) are falsy
        self.assertFalse(is_truthy(None))
        self.assertFalse(is_truthy(False))
        # 0, 0.0, "", [], True are all truthy
        for val in (True, 0, 0.0, "", [], [0], "0"):
            with self.subTest(val=val):
                self.assertTrue(is_truthy(val))

        src = "\n".join(
            [
                'ถ้า 0\n    แสดง("ศูนย์จริง")\nจบ',
                'ถ้า ""\n    แสดง("ข้อความว่างจริง")\nจบ',
                'ถ้า []\n    แสดง("รายการว่างจริง")\nจบ',
                'ถ้า ว่าง\n    แสดง("ไม่ควรพิมพ์")\nจบ',
                'ถ้า เท็จ\n    แสดง("ไม่ควรพิมพ์")\nจบ',
            ]
        )
        _, out = run_capture(src)
        self.assertEqual(out, "ศูนย์จริง\nข้อความว่างจริง\nรายการว่างจริง\n")

    def test_bool_isolated_from_int_and_equality_rules(self) -> None:
        self.assertEqual(type_name_th(True), "ตรรกะ")
        self.assertEqual(type_name_th(False), "ตรรกะ")
        self.assertEqual(type_name_th(1), "ตัวเลข")
        self.assertFalse(is_equal(True, 1))
        self.assertFalse(is_equal(False, 0))
        self.assertTrue(is_equal(1, 1.0))
        self.assertFalse(is_equal("1", 1))
        self.assertFalse(is_equal(float("nan"), float("nan")))

        with self.assertRaises(LangRuntimeError) as ctx:
            run_capture("ให้ x = จริง + 1")
        self.assertEqual(ctx.exception.code, "E302")

        _, out = run_capture('แสดง(จริง == 1, เท็จ == 0, 1 == 1.0, "1" == 1, ว่าง == ว่าง)')
        self.assertEqual(out, "เท็จ เท็จ จริง เท็จ จริง\n")

    def test_cyclic_list_formatting_and_equality_never_crash(self) -> None:
        src = "\n".join(
            [
                "ให้ ก = [1]",
                "เพิ่มท้าย(ก, ก)",
                "ให้ ข = [1]",
                "เพิ่มท้าย(ข, ข)",
                "แสดง(ก)",
                "แสดง(ก == ก, ก == ข)",
            ]
        )
        _, out = run_capture(src)
        self.assertEqual(out, "[1, [...]]\nจริง จริง\n")

        # Direct unit check of format_value on nested mutual cycles and Thai values
        a: list[object] = [True, False, None, "ไทย"]
        a.append(a)
        self.assertEqual(format_value(a), '[จริง, เท็จ, ว่าง, "ไทย", [...]]')

    def test_arithmetic_power_modulo_string_concat_and_edge_errors(self) -> None:
        val, _ = run_capture("2 ** 3 ** 2")
        self.assertEqual(val, 512)
        self.assertIs(type(val), int)

        val_div, _ = run_capture("4 / 2")
        self.assertEqual(val_div, 2.0)
        self.assertIs(type(val_div), float)

        val_neg_pow, _ = run_capture("2 ** -1")
        self.assertEqual(val_neg_pow, 0.5)

        val_concat, _ = run_capture('"สวัสดี" + " " + "ไทยโค้ด"')
        self.assertEqual(val_concat, "สวัสดี ไทยโค้ด")

        val_cmp, _ = run_capture('"ก" < "ข"')
        self.assertIs(val_cmp, True)

        # Modulo by zero -> E303
        with self.assertRaises(LangRuntimeError) as ctx_mod:
            run_capture("10 % 0")
        self.assertEqual(ctx_mod.exception.code, "E303")

        # 0 ** -1 -> E303
        with self.assertRaises(LangRuntimeError) as ctx_pow0:
            run_capture("0 ** -1")
        self.assertEqual(ctx_pow0.exception.code, "E303")

        # (-1) ** 0.5 would yield complex in Python -> must raise E302
        with self.assertRaises(LangRuntimeError) as ctx_complex:
            run_capture("(-1) ** 0.5")
        self.assertEqual(ctx_complex.exception.code, "E302")

        # Ordering across incompatible types -> E302
        with self.assertRaises(LangRuntimeError) as ctx_ord:
            run_capture('"5" < 10')
        self.assertEqual(ctx_ord.exception.code, "E302")

    def test_short_circuit_logical_operators(self) -> None:
        # RHS (1 / 0) must NOT be evaluated when short-circuited
        val1, _ = run_capture("เท็จ และ (1 / 0)")
        self.assertIs(val1, False)

        val2, _ = run_capture("จริง หรือ (1 / 0)")
        self.assertIs(val2, True)

        # Fallback idiom with ว่าง (None)
        val3, _ = run_capture('ว่าง หรือ "ค่าเริ่มต้น"')
        self.assertEqual(val3, "ค่าเริ่มต้น")

    def test_indexing_and_index_errors(self) -> None:
        _, out = run_capture('ให้ ชุด = [10, 20, 30]\nแสดง(ชุด[1], ชุด[-1], "ไทย"[0])')
        self.assertEqual(out, "20 30 ไ\n")

        # Out of range index -> E305 (v0.2 Spec Section 5.2 & 7)
        for oob_src in ("ให้ ชุด = [1, 2]\nชุด[5]", "ให้ ชุด = [1, 2]\nชุด[-3]", '"ไทย"[9]'):
            with self.subTest(src=oob_src):
                with self.assertRaises(LangRuntimeError) as ctx_oob:
                    run_capture(oob_src)
                self.assertEqual(ctx_oob.exception.code, "E305")

        bad_index_cases = [
            "ให้ ชุด = [1, 2]\nชุด[จริง]",
            "ให้ ชุด = [1, 2]\nชุด[0.5]",
            "ให้ x = 123\nx[0]",
        ]
        for src in bad_index_cases:
            with self.subTest(src=src):
                with self.assertRaises(LangRuntimeError) as ctx:
                    run_capture(src)
                self.assertEqual(ctx.exception.code, "E302")


class TestLexicalScopingClosuresAndControlFlow(unittest.TestCase):
    """Verify Spec 5.2 slotted Environment, closures, shadowing, loops, and guards."""

    def test_environment_is_slotted(self) -> None:
        env = Environment()
        self.assertFalse(hasattr(env, "__dict__"))

    def test_closure_captures_defining_environment(self) -> None:
        src = "\n".join(
            [
                "นิยาม สร้างตัวนับ(เริ่ม)",
                "    ให้ ค่า = เริ่ม",
                "    นิยาม เพิ่ม()",
                "        ค่า = ค่า + 1",
                "        คืนค่า ค่า",
                "    จบ",
                "    คืนค่า เพิ่ม",
                "จบ",
                "ให้ นับหนึ่ง = สร้างตัวนับ(10)",
                "ให้ นับสอง = สร้างตัวนับ(100)",
                "แสดง(นับหนึ่ง(), นับหนึ่ง(), นับสอง())",
            ]
        )
        _, out = run_capture(src)
        self.assertEqual(out, "11 12 101\n")

    def test_block_shadowing_vs_duplicate_define_and_repl_mode(self) -> None:
        # Shadowing in nested block leaves outer variable intact
        src = "\n".join(
            [
                "ให้ ก = 1",
                "ถ้า จริง",
                "    ให้ ก = 99",
                "    แสดง(ก)",
                "จบ",
                "แสดง(ก)",
            ]
        )
        _, out = run_capture(src)
        self.assertEqual(out, "99\n1\n")

        # Re-defining in the same block in script mode -> E302
        with self.assertRaises(LangRuntimeError) as ctx:
            run_capture("ให้ ก = 1\nให้ ก = 2")
        self.assertEqual(ctx.exception.code, "E302")

        # Global re-define IS allowed in REPL mode (Spec 5.2)
        buf = io.StringIO()
        ev = Evaluator(output=buf, is_repl=True)
        ev.evaluate(parse_source("ให้ ก = 1"))
        ev.evaluate(parse_source("ให้ ก = 2"))
        ev.evaluate(parse_source("แสดง(ก)"))
        self.assertEqual(buf.getvalue(), "2\n")

    def test_e301_suggests_close_variable_name_via_difflib(self) -> None:
        src = "ให้ คะแนน = 50\nแสดง(คะแน)"
        with self.assertRaises(LangRuntimeError) as ctx:
            run_capture(src)
        err = ctx.exception
        self.assertEqual(err.code, "E301")
        self.assertIn('"คะแนน"', err.hint)

    def test_loops_break_continue_for_scope_and_invalid_signals(self) -> None:
        src = "\n".join(
            [
                "ให้ รวม = 0",
                "สำหรับ i = 1 ถึง 6",
                "    ถ้า i == 3",
                "        ข้าม",
                "    จบ",
                "    ถ้า i == 6",
                "        หยุด",
                "    จบ",
                "    ให้ ตัวช่วย = i * 2",
                "    รวม = รวม + ตัวช่วย",
                "จบ",
                "แสดง(รวม)",
            ]
        )
        # i in {1, 2, 4, 5} -> (1+2+4+5)*2 = 24
        _, out = run_capture(src)
        self.assertEqual(out, "24\n")

        # Loop variable i must not leak outside ForStmt
        with self.assertRaises(LangRuntimeError) as ctx_leak:
            run_capture("สำหรับ i = 1 ถึง 2\nจบ\nแสดง(i)")
        self.assertEqual(ctx_leak.exception.code, "E301")

        # Invalid break / continue / return outside loop / function -> RESOLVE E251/E252 (v0.2)
        for bad, expected_code in (
            ("หยุด", "E252"),
            ("ข้าม", "E252"),
            ("คืนค่า 1", "E251"),
            ("นิยาม ก()\nหยุด\nจบ\nก()", "E252"),
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ResolveError) as ctx_res:
                    run_capture(bad)
                self.assertEqual(ctx_res.exception.code, expected_code)
                self.assertEqual(ctx_res.exception.exit_code, EXIT_SYNTAX_ERROR)

        # Runtime non-int ForStmt bounds -> E302
        for bad in (
            "สำหรับ i = 1.5 ถึง 3\nจบ",
            "สำหรับ i = 1 ถึง จริง\nจบ",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(LangRuntimeError) as ctx:
                    run_capture(bad)
                self.assertEqual(ctx.exception.code, "E302")

    def test_recursion_and_max_call_depth_guard(self) -> None:
        # Legitimate recursion (factorial)
        fact_src = "\n".join(
            [
                "นิยาม แฟก(n)",
                "    ถ้า n <= 1",
                "        คืนค่า 1",
                "    จบ",
                "    คืนค่า n * แฟก(n - 1)",
                "จบ",
                "แฟก(6)",
            ]
        )
        val, _ = run_capture(fact_src)
        self.assertEqual(val, 720)

        # Infinite recursion must raise LangRuntimeError (E302), never RecursionError
        inf_src = "นิยาม วน()\n    วน()\nจบ\nวน()"
        with self.assertRaises(LangRuntimeError) as ctx:
            run_capture(inf_src, max_call_depth=30)
        self.assertEqual(ctx.exception.code, "E302")
        self.assertIn("30", ctx.exception.message)

    def test_duplicate_parameter_and_non_callable(self) -> None:
        # Duplicate parameter is now caught statically by Resolver -> E254 (exit 65)
        with self.assertRaises(ResolveError) as ctx1:
            run_capture("นิยาม ก(x, x)\nคืนค่า x\nจบ")
        self.assertEqual(ctx1.exception.code, "E254")
        self.assertEqual(ctx1.exception.exit_code, EXIT_SYNTAX_ERROR)

        with self.assertRaises(LangRuntimeError) as ctx2:
            run_capture("ให้ x = 10\nx(1)")
        self.assertEqual(ctx2.exception.code, "E302")


class TestAll16BuiltinFunctions(unittest.TestCase):
    """Verify every one of the 16 Thai standard library built-in functions (v0.2 Spec 6)."""

    def test_display_and_string_builtins(self) -> None:
        src = "\n".join(
            [
                "นิยาม ก()\nจบ",
                "แสดง(จริง, เท็จ, ว่าง, ก)",
                "แสดง(ข้อความ(จริง), ข้อความ(123), ข้อความ(ก))",
            ]
        )
        _, out = run_capture(src)
        self.assertEqual(
            out,
            "จริง เท็จ ว่าง <ฟังก์ชัน ก>\nจริง 123 <ฟังก์ชัน ก>\n",
        )

    def test_type_and_check_type_builtins(self) -> None:
        src = "\n".join(
            [
                "นิยาม ก()\nจบ",
                'แสดง(ชนิด(ว่าง), ชนิด(จริง), ชนิด(42), ชนิด(3.14), ชนิด("ไทย"), ชนิด([]), ชนิด({}), ชนิด(ก))',
                'แสดง(ตรวจชนิด(42, "ตัวเลข"), ตรวจชนิด({}, "พจนานุกรม"), ตรวจชนิด(จริง, "ใดๆ"))',
            ]
        )
        _, out = run_capture(src)
        self.assertEqual(
            out,
            "ว่าง ตรรกะ ตัวเลข ตัวเลข ข้อความ รายการ พจนานุกรม ฟังก์ชัน\n42 {} จริง\n",
        )

        for bad in (
            'ตรวจชนิด(42, "ข้อความ")',
            'ตรวจชนิด(42, "ไม่รู้จัก")',
            "ตรวจชนิด(42, 123)",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(LangRuntimeError) as ctx:
                    run_capture(bad)
                self.assertEqual(ctx.exception.code, "E302")

    def test_number_conversion_builtin(self) -> None:
        _, out = run_capture('แสดง(ตัวเลข("42"), ตัวเลข("-3.5"), ตัวเลข(7), ตัวเลข(" 10 "))')
        self.assertEqual(out, "42 -3.5 7 10\n")

        val_int, _ = run_capture('ตัวเลข("42")')
        self.assertIs(type(val_int), int)
        val_flt, _ = run_capture('ตัวเลข("42.0")')
        self.assertIs(type(val_flt), float)

        for bad in (
            "ตัวเลข(จริง)",
            "ตัวเลข(เท็จ)",
            'ตัวเลข("nan")',
            'ตัวเลข("inf")',
            'ตัวเลข("-Infinity")',
            'ตัวเลข("๑๐")',
            'ตัวเลข("1_000")',
            'ตัวเลข("abc")',
            'ตัวเลข("")',
            "ตัวเลข(ว่าง)",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(LangRuntimeError) as ctx:
                    run_capture(bad)
                self.assertEqual(ctx.exception.code, "E302")

    def test_collection_builtins_size_append_pop_slice(self) -> None:
        src = "\n".join(
            [
                "ให้ ราย = [10, 20]",
                "ให้ ใหม่ = เพิ่มท้าย(ราย, 30)",
                "ให้ ท้าย = ดึงท้าย(ราย)",
                'ให้ ตัด1 = ตัดช่วง("สวัสดี", 0, 3)',
                "ให้ ตัด2 = ตัดช่วง(ราย, 1, ว่าง)",
                "เพิ่มท้าย(ตัด2, 99)",
                'ให้ พจ = {"ก": 1, "ข": 2}',
                'แสดง(ใหม่, ท้าย, ขนาด(ราย), ขนาด("ไทย"), ขนาด(พจ), ตัด1, ตัด2, ราย)',
            ]
        )
        _, out = run_capture(src)
        self.assertEqual(out, "3 30 2 3 2 สวั [20, 99] [10, 20]\n")

        for bad in (
            "ขนาด(123)",
            "เพิ่มท้าย(123, 1)",
            "ดึงท้าย([])",
            "ดึงท้าย(123)",
            "ตัดช่วง(123, 0, 1)",
            'ตัดช่วง("ไทย", จริง, 2)',
            'ตัดช่วง("ไทย", 0.5, 2)',
            'ตัดช่วง("ไทย", 0, เท็จ)',
            'ตัดช่วง("ไทย", 0, 1.5)',
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(LangRuntimeError) as ctx:
                    run_capture(bad)
                self.assertEqual(ctx.exception.code, "E302")

    def test_math_and_time_builtins(self) -> None:
        # ค่าสัมบูรณ์ preserves int/float and normalizes -0.0 -> 0.0
        a_int, _ = run_capture("ค่าสัมบูรณ์(-5)")
        self.assertEqual(a_int, 5)
        self.assertIs(type(a_int), int)

        a_neg_zero, _ = run_capture("ค่าสัมบูรณ์(-0.0)")
        self.assertEqual(a_neg_zero, 0.0)
        self.assertFalse(math.copysign(1.0, a_neg_zero) < 0)

        # รากที่สอง -> float
        sq, _ = run_capture("รากที่สอง(9)")
        self.assertEqual(sq, 3.0)
        self.assertIs(type(sq), float)

        # ปัดลง -> int
        fl, _ = run_capture("ปัดลง(-2.3)")
        self.assertEqual(fl, -3)
        self.assertIs(type(fl), int)

        # เวลา() -> monotonic float
        t1, _ = run_capture("เวลา()")
        t2, _ = run_capture("เวลา()")
        self.assertIs(type(t1), float)
        self.assertGreaterEqual(t2, t1)

        # Arity mismatch on เวลา(1) -> E304
        with self.assertRaises(LangRuntimeError) as ctx_time:
            run_capture("เวลา(1)")
        self.assertEqual(ctx_time.exception.code, "E304")

        # Domain / type errors -> E302
        for bad in (
            "ค่าสัมบูรณ์(จริง)",
            "รากที่สอง(-1)",
            "รากที่สอง(เท็จ)",
            "ปัดลง(จริง)",
            'ปัดลง("3.5")',
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(LangRuntimeError) as ctx:
                    run_capture(bad)
                self.assertEqual(ctx.exception.code, "E302")

        # Direct test of ปัดลง(inf) and ปัดลง(nan) via Evaluator environment
        ev = Evaluator(output=io.StringIO())
        ev.global_env.values["inf_val"] = float("inf")
        ev.global_env.values["nan_val"] = float("nan")
        for expr in ("ปัดลง(inf_val)", "ปัดลง(nan_val)", "รากที่สอง(nan_val)"):
            with self.subTest(expr=expr):
                with self.assertRaises(LangRuntimeError) as ctx:
                    ev.evaluate(parse_source(expr))
                self.assertEqual(ctx.exception.code, "E302")


class TestV02RuntimeFeatures(unittest.TestCase):
    """Verify v0.2 runtime semantics: ThaiDict, mutable indexing, int_max_str_digits, closures."""

    def test_t21_int_max_str_digits_raises_e302(self) -> None:
        for src in (
            "แสดง(10 ** 5000)",
            "ข้อความ(10 ** 5000)",
            "แสดง([10 ** 5000])",
            'แสดง({"ใหญ่": 10 ** 5000})',
        ):
            with self.subTest(src=src):
                with self.assertRaises(LangRuntimeError) as ctx:
                    run_capture(src)
                self.assertEqual(ctx.exception.code, "E302")
                self.assertEqual(ctx.exception.exit_code, EXIT_RUNTIME_ERROR)

    def test_t23_mutable_list_and_nested_index_assignment_eval_order(self) -> None:
        src = "\n".join(
            [
                "ให้ รายการ = [10, 20, 30]",
                "รายการ[0] = 99",
                "รายการ[-1] = 77",
                'ให้ ตาราง = {"แถว1": [1, 2], "แถว2": [3, 4]}',
                'ตาราง["แถว1"][1] = 55',
                "ให้ ลำดับ = []",
                "นิยาม ขั้น(ป้าย, ค่า)",
                "    เพิ่มท้าย(ลำดับ, ป้าย)",
                "    คืนค่า ค่า",
                "จบ",
                'ขั้น("target", รายการ)[ขั้น("index", 1)] = ขั้น("value", 88)',
                'แสดง(รายการ, ตาราง["แถว1"], ลำดับ)',
            ]
        )
        _, out = run_capture(src)
        self.assertEqual(out, '[99, 88, 77] [1, 55] ["target", "index", "value"]\n')

    def test_t25_list_index_assign_guards_and_immutable_string(self) -> None:
        with self.assertRaises(LangRuntimeError) as ctx_bool:
            run_capture("ให้ ราย = [1, 2]\nราย[จริง] = 5")
        self.assertEqual(ctx_bool.exception.code, "E302")

        with self.assertRaises(LangRuntimeError) as ctx_oob:
            run_capture("ให้ ราย = [1, 2]\nราย[99] = 5")
        self.assertEqual(ctx_oob.exception.code, "E305")

        with self.assertRaises(LangRuntimeError) as ctx_str:
            run_capture('ให้ คำ = "กข"\nคำ[0] = "ค"')
        self.assertEqual(ctx_str.exception.code, "E302")

    def test_t26_t27_thai_dict_keys_builtins_cycles_and_e307(self) -> None:
        src = "\n".join(
            [
                "ให้ พจ = {",
                "    จริง: 100,",
                "    1: 200,",
                "    เท็จ: 300,",
                "    0: 400,",
                "    ว่าง: 500,",
                '    "ชื่อ": "เดิม",',
                '    "ชื่อ": "ใหม่",',
                "}",
                'แสดง(พจ[จริง], พจ[1], พจ[1.0], พจ[เท็จ], พจ[0], พจ[-0.0], พจ[ว่าง], พจ["ชื่อ"])',
                'แสดง(ขนาด(พจ), มีคีย์(พจ, "ชื่อ"), มีคีย์(พจ, "ไม่มี"))',
                "แสดง(รายการคีย์(พจ))",
                'ให้ เก่า = ลบคีย์(พจ, "ชื่อ")',
                'แสดง(เก่า, ขนาด(พจ), มีคีย์(พจ, "ชื่อ"))',
                "ให้ ว่างพจ = {}",
                'ถ้า ว่างพจ\n    แสดง("พจนานุกรมว่างเป็นจริง")\nจบ',
            ]
        )
        _, out = run_capture(src)
        self.assertEqual(
            out,
            "100 200 200 300 400 400 500 ใหม่\n"
            "6 จริง เท็จ\n"
            '[จริง, 1, เท็จ, 0, ว่าง, "ชื่อ"]\n'
            "ใหม่ 5 เท็จ\n"
            "พจนานุกรมว่างเป็นจริง\n",
        )

        # NFC key normalization: composed vs decomposed combining marks in runtime string
        ev = Evaluator(output=io.StringIO())
        span = SourceSpan(0, 1, 1, 1, 2, 1, 2)
        d = ThaiDict()
        # "ลี่" in NFD-like order vs NFC: U+0E25 + U+0E48 + U+0E35 vs U+0E25 + U+0E35 + U+0E48
        # Note: in Unicode NFC, below vowel (ccc=103) + tone (ccc=107) reorders tone+bv -> bv+tone
        d.set_item("ค\u0e48\u0e38", 42, span=span)
        self.assertTrue(d.has_key("ค\u0e38\u0e48", span=span))
        self.assertEqual(d.get_item("ค\u0e38\u0e48", span=span), 42)

        # Missing key on read or delete -> E306
        for missing_src in ('ให้ d = {"ก": 1}\nd["ข"]', 'ให้ d = {"ก": 1}\nลบคีย์(d, "ข")'):
            with self.subTest(src=missing_src):
                with self.assertRaises(LangRuntimeError) as ctx_miss:
                    run_capture(missing_src)
                self.assertEqual(ctx_miss.exception.code, "E306")

        # NaN and unhashable keys (list, dict, function) -> E302
        ev.global_env.values["nan_val"] = float("nan")
        for bad_key_src in (
            'ให้ d = {nan_val: 1}',
            'ให้ d = {[1, 2]: 1}',
            'ให้ d = {{}: 1}',
            'นิยาม ฟ()\nจบ\nให้ d = {ฟ: 1}',
            'มีคีย์({}, nan_val)',
            'มีคีย์({}, [])',
            'มีคีย์(123, "ก")',
            'รายการคีย์(123)',
            'ลบคีย์(123, "ก")',
        ):
            with self.subTest(src=bad_key_src):
                with self.assertRaises(LangRuntimeError) as ctx_bk:
                    ev.evaluate(parse_source(bad_key_src))
                self.assertEqual(ctx_bk.exception.code, "E302")

        # Self-referencing ThaiDict formatting and equality never crash
        _, out_cyc = run_capture(
            'ให้ ก = {}\nก["ตัวเอง"] = ก\nให้ ข = {}\nข["ตัวเอง"] = ข\nแสดง(ก)\nแสดง(ก == ข)'
        )
        self.assertEqual(out_cyc, '{"ตัวเอง": {...}}\nจริง\n')

        # Same-size mutation during iteration -> E307 (delete 1 + insert 1 keeps len identical)
        d_iter = ThaiDict()
        d_iter.set_item("ก", 1, span=span)
        d_iter.set_item("ข", 2, span=span)
        with self.assertRaises(LangRuntimeError) as ctx_mut:
            for k in d_iter.iter_keys(span=span):
                if k == "ก":
                    d_iter.delete_item("ก", span=span)
                    d_iter.set_item("ค", 3, span=span)
        self.assertEqual(ctx_mut.exception.code, "E307")

        # Updating an existing key's value must NOT bump _mutation_version
        d_upd = ThaiDict()
        d_upd.set_item("ก", 1, span=span)
        ver_before = d_upd._mutation_version
        d_upd.set_item("ก", 99, span=span)
        self.assertEqual(d_upd._mutation_version, ver_before)

    def test_t28_t30_static_resolver_show_a_closure_mutation_and_local_recursion(self) -> None:
        # T28 part 1: showA classic lexical resolution test
        show_a_src = "\n".join(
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
            ]
        )
        _, out_a = run_capture(show_a_src)
        self.assertEqual(out_a, "โลก\nโลก\n")

        # T28 part 2: Closure mutating captured list and ThaiDict via IndexAssignStmt
        closure_mut_src = "\n".join(
            [
                "นิยาม สร้างกล่อง()",
                '    ให้ ข้อมูล = {"ยอด": [0]}',
                "    นิยาม เพิ่ม(จำนวน)",
                '        ข้อมูล["ยอด"][0] = ข้อมูล["ยอด"][0] + จำนวน',
                '        คืนค่า ข้อมูล["ยอด"][0]',
                "    จบ",
                "    คืนค่า เพิ่ม",
                "จบ",
                "ให้ ก = สร้างกล่อง()",
                "แสดง(ก(5), ก(7))",
            ]
        )
        _, out_mut = run_capture(closure_mut_src)
        self.assertEqual(out_mut, "5 12\n")

        # T30: Recursive local function declared inside another function
        rec_local_src = "\n".join(
            [
                "นิยาม คำนวณ(ค่า)",
                "    นิยาม แฟก(น)",
                "        ถ้า น <= 1",
                "            คืนค่า 1",
                "        จบ",
                "        คืนค่า น * แฟก(น - 1)",
                "    จบ",
                "    คืนค่า แฟก(ค่า)",
                "จบ",
                "แสดง(คำนวณ(5))",
            ]
        )
        _, out_rec = run_capture(rec_local_src)
        self.assertEqual(out_rec, "120\n")


if __name__ == "__main__":
    unittest.main()
