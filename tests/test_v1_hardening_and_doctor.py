"""Unit tests for ThaiCode v1.0.0 W1 hardening, semantic freeze fixes, and ``thc doctor``."""

from __future__ import annotations

import ast
import decimal
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from thaicode import (
    EXIT_CODE_ERROR,
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_USAGE_ERROR,
    LANG_SPEC_VERSION,
    Evaluator,
    Lexer,
    Parser,
    __version__,
    cli_main,
    parse_source,
    run_source,
)
from thaicode.diagnostics import (
    LangImportError,
    LangRuntimeError,
    LangStdlibError,
    LexicalError,
    ParseError,
    _sanitize_line_for_display,
    redact_host_path,
)
from thaicode.module_loader import ModuleRegistry
from thaicode.runner import Runner

SRC_DIR = Path(__file__).resolve().parent.parent / "src" / "thaicode"


def _run_cli(
    argv: list[str],
    *,
    stdin_text: str = "",
    environ: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    in_buf = io.StringIO(stdin_text)
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    code = cli_main(
        argv,
        stdin=in_buf,
        stdout=out_buf,
        stderr=err_buf,
        environ=environ if environ is not None else {},
    )
    return code, out_buf.getvalue(), err_buf.getvalue()


class TestV1HardeningAndDoctor(unittest.TestCase):
    """Covers all v1.0.0 W1 bugfixes, resource caps, sanitization, and ``thc doctor``."""

    def test_version_and_python314_ast_compatibility(self) -> None:
        self.assertEqual(__version__, "2.1.1")
        self.assertEqual(LANG_SPEC_VERSION, "2.0.0")
        for py_file in sorted(SRC_DIR.rglob("*.py")):
            source = py_file.read_text(encoding="utf-8")
            ast.parse(source, filename=str(py_file), feature_version=(3, 14))

    def test_for_stmt_per_iteration_closure_binding(self) -> None:
        src = """
ให้ ชุดฟังก์ชัน = []
สำหรับ ก = 1 ถึง 4
    นิยาม คืนค่า_ก()
        คืนค่า ก
    จบ
    เพิ่มท้าย(ชุดฟังก์ชัน, คืนค่า_ก)
จบ
แสดง(ชุดฟังก์ชัน[0](), ชุดฟังก์ชัน[1](), ชุดฟังก์ชัน[2](), ชุดฟังก์ชัน[3]())
"""
        out = io.StringIO()
        run_source(src, output=out)
        self.assertEqual(out.getvalue(), "1 2 3 4\n")

    def test_huge_int_literal_returns_e104_exit_65_not_exit_70(self) -> None:
        huge = "9" * 4500
        with self.assertRaises(LexicalError) as ctx:
            Lexer(f"ให้ ก = {huge}\n").tokenize()
        self.assertEqual(ctx.exception.code, "E104")
        self.assertEqual(ctx.exception.exit_code, EXIT_CODE_ERROR)

        code, out, err = _run_cli(["check", "--json", "-c", f"ให้ ก = {huge}\n"])
        self.assertEqual(code, EXIT_CODE_ERROR)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload["diagnostics"][0]["code"], "E104")

    def test_overflow_float_literal_and_lone_surrogate_rejected(self) -> None:
        huge_float = ("9" * 350) + ".0"
        with self.assertRaises(LexicalError) as ctx_f:
            Lexer(f"ให้ ก = {huge_float}\n").tokenize()
        self.assertEqual(ctx_f.exception.code, "E104")

        for bad_src in ('ให้ ก = "สวัสดี\ud800"\n', "// \udfff\nแสดง(1)\n", "\ud800\n"):
            with self.subTest(bad_src=repr(bad_src)):
                with self.assertRaises(LexicalError) as ctx_s:
                    Lexer(bad_src).tokenize()
                self.assertEqual(ctx_s.exception.code, "E101")

    def test_lexer_and_parser_structural_caps(self) -> None:
        with self.assertRaises(LexicalError) as ctx_len:
            Lexer("ก" * 100, max_source_length=50).tokenize()
        self.assertEqual(ctx_len.exception.code, "E104")

        with self.assertRaises(LexicalError) as ctx_tok:
            Lexer("1 + 2 + 3 + 4 + 5", max_tokens=4).tokenize()
        self.assertEqual(ctx_tok.exception.code, "E104")

        tokens = Lexer("ให้ ก = 1 + 2 + 3 + 4 + 5\n").tokenize()
        with self.assertRaises(ParseError) as ctx_ast:
            Parser(tokens, max_ast_nodes=4).parse()
        self.assertEqual(ctx_ast.exception.code, "E204")

    def test_preflight_power_dos_and_fuel_and_collection_and_output_guards(self) -> None:
        # 9 ** 9 ** 9 must fail fast with E302, never hang C-level pow()
        with self.assertRaises(LangRuntimeError) as ctx_pow:
            run_source("ให้ ก = 9 ** 9 ** 9\n")
        self.assertEqual(ctx_pow.exception.code, "E302")

        # Fuel budget terminates runaway loops deterministically even without timeout
        ev = Evaluator(max_fuel_steps=50)
        prog = parse_source("ขณะที่ จริง\n    ให้ ก = 1\nจบ\n")
        with self.assertRaises(LangRuntimeError) as ctx_fuel:
            ev.evaluate(prog)
        self.assertEqual(ctx_fuel.exception.code, "E302")

        # String concatenation cap
        ev_str = Evaluator(max_string_length=20)
        with self.assertRaises(LangRuntimeError) as ctx_str:
            ev_str.evaluate(parse_source('ให้ ก = "12345678901" + "12345678901"\n'))
        self.assertEqual(ctx_str.exception.code, "E302")

        # List append cap
        ev_list = Evaluator(max_collection_size=3)
        with self.assertRaises(LangRuntimeError) as ctx_list:
            ev_list.evaluate(
                parse_source("ให้ ล = [1, 2, 3]\nเพิ่มท้าย(ล, 4)\n")
            )
        self.assertEqual(ctx_list.exception.code, "E302")

        # Output sink cap
        out_sink = io.StringIO()
        ev_out = Evaluator(output=out_sink, max_output_chars=10)
        with self.assertRaises(LangRuntimeError) as ctx_out:
            ev_out.evaluate(parse_source('แสดง("123456789012345")\n'))
        self.assertEqual(ctx_out.exception.code, "E302")

    def test_non_finite_float_and_negative_zero_normalization(self) -> None:
        out = io.StringIO()
        run_source("แสดง(-0.0)\nแสดง(-1.0 * 0.0)\n", output=out)
        self.assertEqual(out.getvalue(), "0.0\n0.0\n")

        with self.assertRaises(LangRuntimeError) as ctx_inf:
            run_source("ให้ ก = 100000000000000000000.0 ** 20\n")
        self.assertEqual(ctx_inf.exception.code, "E302")

    def test_mod_baht_pinned_decimal_context_and_input_len_cap(self) -> None:
        # Mutate ambient thread decimal context to tiny prec=2 and verify mod_baht is unaffected
        with decimal.localcontext() as ambient:
            ambient.prec = 2
            ambient.rounding = decimal.ROUND_DOWN
            out = io.StringIO()
            run_source(
                'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\n'
                'แสดง(เงิน.บวก("123456.78", "0.22"))\n',
                output=out,
            )
            self.assertEqual(out.getvalue(), "123457.00\n")

        with self.assertRaises(LangStdlibError) as ctx_long:
            run_source(
                'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\n'
                f'ให้ ก = เงิน.เงินบาท("{"1" * 200}")\n'
            )
        self.assertEqual(ctx_long.exception.code, "E506")

    def test_mod_json_depth_and_byte_prescan(self) -> None:
        deep_json = ("[" * 80) + ("]" * 80)
        with self.assertRaises(LangStdlibError) as ctx:
            run_source(
                'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน\n'
                f"ให้ ก = เจสัน.อ่าน_JSON('{deep_json}')\n"
            )
        self.assertEqual(ctx.exception.code, "E504")

    def test_module_loader_win32_reserved_names_and_import_depth(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for bad_spec in ("NUL.thc", "CON.thc", "COM\u00b9.thc", "bad.thc ", "bad.thc.", "sub./a.thc"):
                with self.subTest(bad_spec=bad_spec):
                    with self.assertRaises(LangImportError) as ctx:
                        run_source(f'นำเข้า "{bad_spec}" เป็น ม\n', project_root=root)
                    self.assertEqual(ctx.exception.code, "E402")

            # Import depth limit
            (root / "a.thc").write_text('นำเข้า "b.thc" เป็น บ\n', encoding="utf-8")
            (root / "b.thc").write_text('นำเข้า "c.thc" เป็น ค\n', encoding="utf-8")
            (root / "c.thc").write_text("ให้ ค่า = 1\n", encoding="utf-8")
            registry = ModuleRegistry(project_root=root, max_import_depth=2)
            ev = Evaluator(project_root=root, module_registry=registry)
            with self.assertRaises(LangImportError) as ctx_depth:
                ev.evaluate(parse_source('นำเข้า "a.thc" เป็น ก\n'))
            self.assertEqual(ctx_depth.exception.code, "E402")

    def test_foreign_python_keyword_hints(self) -> None:
        code, out, err = _run_cli(["check", "--json", "-c", "def f()\nจบ\n"])
        self.assertEqual(code, EXIT_CODE_ERROR)
        payload = json.loads(out)
        self.assertEqual(payload["diagnostics"][0]["code"], "E201")
        self.assertIn("นิยาม", payload["diagnostics"][0]["hint"])

        code2, out2, _ = _run_cli(["run", "--json", "-c", 'print("สวัสดี")\n'])
        self.assertEqual(code2, EXIT_CODE_ERROR)
        payload2 = json.loads(out2)
        self.assertEqual(payload2["diagnostics"][0]["code"], "E301")
        self.assertIn("แสดง", payload2["diagnostics"][0]["hint"])

    def test_diagnostics_ansi_strip_json_escape_and_path_redaction(self) -> None:
        sanitized = _sanitize_line_for_display("ให้ \x1b[31mก\x7f\x85 = 1")
        self.assertNotIn("\x1b", sanitized)
        self.assertNotIn("\x7f", sanitized)
        self.assertNotIn("\x85", sanitized)
        self.assertIn("ให้ [31mก = 1", sanitized)

        # --json escapes U+2028 / Bidi / C1 while preserving Thai text
        code, out, err = _run_cli(
            ["run", "--json", "-c", 'แสดง("ไทย\u202e\x85\x7f")']
        )
        self.assertEqual(code, EXIT_CODE_ERROR)  # Bidi rejected by Lexer E101
        self.assertNotIn("\u202e", out)
        self.assertNotIn("\x85", out)
        self.assertNotIn("\x7f", out)
        parsed = json.loads(out)
        self.assertEqual(parsed["diagnostics"][0]["code"], "E101")

        # Host home path redaction
        self.assertEqual(
            redact_host_path(r"C:\Users\alice\secret\file.thc"),
            r"<home>\secret\file.thc",
        )
        self.assertEqual(
            redact_host_path("/home/bob/work/a.thc"),
            "<home>/work/a.thc",
        )

    def test_strict_stdin_invalid_utf8_returns_exit_66(self) -> None:
        # Subprocess test with raw invalid UTF-8 bytes piped to stdin
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC_DIR.parent)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-m", "thaicode", "check", "--json", "-"],
            input=b"\xff\xfe\xfd",
            capture_output=True,
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, EXIT_IO_ERROR)
        payload = json.loads(proc.stdout.decode("utf-8"))
        self.assertEqual(payload["diagnostics"][0]["code"], "THC-IO-UTF8")

    def test_thc_doctor_plain_and_json_and_usage(self) -> None:
        code, out, err = _run_cli(["doctor"])
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(err, "")
        self.assertIn("ThaiCode Doctor", out)
        self.assertIn("Visual Self-Test", out)
        self.assertIn("^", out)

        code_j, out_j, err_j = _run_cli(["doctor", "--json"])
        self.assertEqual(code_j, EXIT_OK)
        self.assertEqual(err_j, "")
        data = json.loads(out_j)
        self.assertEqual(data["command"], "doctor")
        self.assertTrue(data["ok"])
        self.assertEqual(data["tool"]["version"], "2.1.1")
        self.assertEqual(data["tool"]["lang_spec"], "2.0.0")
        self.assertIn("unicode_version", data["environment"])
        self.assertIn("visual_self_test", data)

        code_bad, _, _ = _run_cli(["doctor", "--timeout", "1"])
        self.assertEqual(code_bad, EXIT_USAGE_ERROR)

    def test_audit_regressions_surrogate_overflow_json_inf_and_split_cap(self) -> None:
        # HIGH-1: Lone surrogates through full CLI (plain + --json) must return Exit 65, never crash
        for bad_src in ("\ud800", 'ให้ ก = "สวัสดี\ud800"\n', 'ให้ ก = "\\\ud800"\n'):
            for mode in ("check", "run"):
                with self.subTest(surrogate=repr(bad_src), mode=mode):
                    code_p, _, err_p = _run_cli([mode, "-c", bad_src])
                    self.assertEqual(code_p, EXIT_CODE_ERROR)
                    self.assertIn("E101", err_p)
                    self.assertNotIn("Traceback", err_p)

                    code_j, out_j, err_j = _run_cli([mode, "--json", "-c", bad_src])
                    self.assertEqual(code_j, EXIT_CODE_ERROR)
                    self.assertEqual(err_j, "")
                    self.assertFalse(any(0xD800 <= ord(c) <= 0xDFFF for c in out_j))
                    data = json.loads(out_j)
                    self.assertEqual(data["diagnostics"][0]["code"], "E101")

        # HIGH-2: OverflowError in int+float, sqrt, date, json indent -> Exit 65 (never Exit 70)
        overflow_cases = [
            ("add", "แสดง(10 ** 310 + 1.0)\n", "E302"),
            ("sub", "แสดง(10 ** 310 - 1.0)\n", "E302"),
            ("mul", "แสดง(10 ** 310 * 1.0)\n", "E302"),
            ("sqrt", "แสดง(รากที่สอง(10 ** 310))\n", "E302"),
            ("date", 'นำเข้า "มาตรฐาน/วันที่" เป็น ว\nว.สร้างวันที่_พศ(2567, 10 ** 100, 1)\n', "E505"),
            (
                "datetime",
                'นำเข้า "มาตรฐาน/วันที่" เป็น ว\nว.สร้างวันเวลา_พศ(2567, 1, 1, 10 ** 100, 0, 0)\n',
                "E505",
            ),
            (
                "json_indent",
                'นำเข้า "มาตรฐาน/JSON" เป็น จ\nจ.แปลงเป็น_JSON({ "ก": 1 }, { "จัดย่อหน้า": 10 ** 100 })\n',
                "E504",
            ),
        ]
        for label, src, exp_code in overflow_cases:
            with self.subTest(overflow=label):
                code, out, err = _run_cli(["run", "--json", "-c", src])
                self.assertEqual(code, EXIT_CODE_ERROR, msg=out + err)
                data = json.loads(out)
                self.assertEqual(data["diagnostics"][0]["code"], exp_code)

        # HIGH-3: JSON "1e500" rejected with E504 and -0.0 normalized to 0.0 across JSON/number/baht
        code_inf, out_inf, _ = _run_cli(
            ["run", "--json", "-c", 'นำเข้า "มาตรฐาน/JSON" เป็น จ\nจ.อ่าน_JSON("1e500")\n']
        )
        self.assertEqual(code_inf, EXIT_CODE_ERROR)
        self.assertEqual(json.loads(out_inf)["diagnostics"][0]["code"], "E504")

        neg_zero_src = (
            'นำเข้า "มาตรฐาน/JSON" เป็น จ\n'
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\n'
            'แสดง(จ.แปลงเป็น_JSON(จ.อ่าน_JSON("-0.0")))\n'
            'แสดง(จ.แปลงเป็น_JSON(ตัวเลข("-0.0")))\n'
            'แสดง(จ.แปลงเป็น_JSON(ง.แปลงตัวเลข("-0.0", { "ทศนิยมแม่นยำ": เท็จ })))\n'
        )
        code_nz, out_nz, err_nz = _run_cli(["run", "-c", neg_zero_src])
        self.assertEqual(code_nz, EXIT_OK, msg=err_nz)
        self.assertEqual(out_nz, "0.0\n0.0\n0.0\n")

        # MEDIUM-1: แบ่งเงินบาท upper bound cap -> E507
        code_sp, out_sp, _ = _run_cli(
            ["run", "--json", "-c", 'นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\nง.แบ่งเงินบาท("100", 10000000)\n']
        )
        self.assertEqual(code_sp, EXIT_CODE_ERROR)
        self.assertEqual(json.loads(out_sp)["diagnostics"][0]["code"], "E507")

    def test_compute_span_json_multiline_end_col_relative_to_end_line(self) -> None:
        from thaicode.diagnostics import compute_span_json
        from thaicode.tokens import SourceSpan

        # NEWLINE token spanning line 1 -> line 2 must report end_col=1 on line 2 (not line 1's end_col)
        src_nl = "ให้ ก = 1 +\nให้ ข = 2\n"
        nl_idx = src_nl.index("\n")
        span_nl = SourceSpan(
            offset_start=nl_idx,
            offset_end=nl_idx + 1,
            line=1,
            col=nl_idx + 1,
            end_col=nl_idx + 2,
            display_col=nl_idx + 1,
            display_end_col=nl_idx + 2,
        )
        j_nl = compute_span_json(src_nl, span_nl)
        self.assertEqual(j_nl["line"], 1)
        self.assertEqual(j_nl["end_line"], 2)
        self.assertEqual(j_nl["end_col"], 1)

        # End-to-end check --json on incomplete expression ending at NEWLINE
        code_e204, out_e204, _ = _run_cli(["check", "--json", "-c", src_nl])
        self.assertEqual(code_e204, EXIT_CODE_ERROR)
        diag_span = json.loads(out_e204)["diagnostics"][0]["span"]
        self.assertEqual(diag_span["line"], 1)
        self.assertEqual(diag_span["end_line"], 2)
        self.assertEqual(diag_span["end_col"], 1)

        # Multi-line span ending after 3 chars on line 2 must report end_col=4
        src_ml = "abc\ndef\n"
        span_ml = SourceSpan(0, 7, line=1, col=1, end_col=8, display_col=1, display_end_col=8)
        j_ml = compute_span_json(src_ml, span_ml)
        self.assertEqual(j_ml["line"], 1)
        self.assertEqual(j_ml["end_line"], 2)
        self.assertEqual(j_ml["end_col"], 4)


if __name__ == "__main__":
    unittest.main()
