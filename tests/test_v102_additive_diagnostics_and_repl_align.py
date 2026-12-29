"""Unit tests for ThaiCode v1.0.2 M1: Visual Help Alignment & Additive JSON Diagnostics."""

from __future__ import annotations

import io
import json
import unittest
from pathlib import Path
from typing import Any

from thaicode import EXIT_CODE_ERROR, EXIT_OK, cli_main
from thaicode.cli import _HELP_TEXT
from thaicode.diagnostics import (
    APPLICABILITY_LEVELS,
    MAX_EXPECTED_ITEMS,
    MAX_JSON_DIAGNOSTICS,
    default_doc_ref_for_code,
    make_cli_diagnostic,
    normalize_expected,
)
from thaicode.runner import _REPL_HELP_TEXT
from thaicode.text_width import pad_display_width, text_display_width

REPO_ROOT = Path(__file__).resolve().parent.parent
ERRORS_MD_PATH = REPO_ROOT / "docs" / "ai" / "errors.md"


def _run_check_json(source: str, *, extra_args: list[str] | None = None) -> tuple[int, dict[str, Any]]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    args = ["check", "--json", *(extra_args or []), "-c", source]
    rc = cli_main(
        args,
        stdin=io.StringIO(""),
        stdout=out_buf,
        stderr=err_buf,
        environ={},
    )
    assert err_buf.getvalue() == "", f"stderr must stay empty in --json mode: {err_buf.getvalue()!r}"
    return rc, json.loads(out_buf.getvalue())


def _apply_utf8_byte_replacement(source: str, span: dict[str, int], replacement: str) -> str:
    raw = source.encode("utf-8")
    patched = raw[: span["byte_start"]] + replacement.encode("utf-8") + raw[span["byte_end"] :]
    return patched.decode("utf-8")


class TestVisualHelpAlignment(unittest.TestCase):
    """Verify _REPL_HELP_TEXT and _HELP_TEXT columns align strictly by text_display_width()."""

    def test_pad_display_width_thai_combining_marks(self) -> None:
        # ":ช่วยเหลือ, :help" has 17 code points but visual width 15 (2 Mn marks: ่, ื)
        self.assertEqual(text_display_width(":ช่วยเหลือ, :help"), 15)
        self.assertEqual(text_display_width(":ล้าง, :clear"), 12)
        self.assertEqual(text_display_width(":ออก, :exit, :quit"), 18)

        padded = [
            pad_display_width(label, 22)
            for label in (":ช่วยเหลือ, :help", ":ล้าง, :clear", ":ออก, :exit, :quit")
        ]
        widths = [text_display_width(item) for item in padded]
        self.assertEqual(widths, [22, 22, 22])

        # Never merges columns even if target_cells <= current width
        tight = pad_display_width("ทดสอบ", 2, min_gap=2)
        self.assertTrue(tight.endswith("  "))

    def test_repl_help_text_columns_aligned_visually(self) -> None:
        lines = _REPL_HELP_TEXT.splitlines()
        cmd_lines = [ln for ln in lines if ln.startswith("  :")]
        self.assertEqual(len(cmd_lines), 3)

        desc_starts: list[int] = []
        for ln, marker in zip(
            cmd_lines,
            ("แสดงข้อความ", "ล้างตัวแปร", "ออกจากโหมด"),
            strict=True,
        ):
            idx = ln.index(marker)
            desc_starts.append(text_display_width(ln[:idx]))
        self.assertEqual(
            len(set(desc_starts)),
            1,
            msg=f"REPL help description columns misaligned: {desc_starts}\n{_REPL_HELP_TEXT}",
        )

        # Continuation line under "หมายเหตุ: " must match exact visual width of "หมายเหตุ: "
        note_line = next(ln for ln in lines if ln.startswith("หมายเหตุ: "))
        cont_line = lines[lines.index(note_line) + 1]
        leading_spaces = len(cont_line) - len(cont_line.lstrip(" "))
        self.assertEqual(leading_spaces, text_display_width("หมายเหตุ: "))

    def test_cli_help_text_columns_aligned_visually(self) -> None:
        lines = _HELP_TEXT.splitlines()
        usage_notes = [ln for ln in lines if "(ทางลัด" in ln or "(รันโค้ด" in ln]
        self.assertEqual(len(usage_notes), 2)
        usage_cols = [text_display_width(ln[: ln.index("(")]) for ln in usage_notes]
        self.assertEqual(len(set(usage_cols)), 1, msg=f"CLI usage notes misaligned: {usage_cols}")

        opt_markers = [
            ("--json", "แสดงผลลัพธ์"),
            ("--no-input", "ปิดการรอรับค่า"),
            ("--timeout <วินาที>", "กำหนดเวลาทำงาน"),
            ("-c, --code <โค้ด>", "รันโค้ดไทยโค้ด"),
            ("--debug-internal", "เปิดบันทึก"),
            ("--", "ตัวคั่นสิ้นสุด"),
            ("-", "อ่านซอร์สโค้ด"),
            ("-V, --version", "แสดงรุ่นโปรแกรม"),
            ("-h, --help", "แสดงคู่มือ"),
        ]
        opt_cols: list[int] = []
        for _, desc_prefix in opt_markers:
            ln = next(line for line in lines if desc_prefix in line)
            opt_cols.append(text_display_width(ln[: ln.index(desc_prefix)]))
        self.assertEqual(len(set(opt_cols)), 1, msg=f"CLI option columns misaligned: {opt_cols}")


class TestAdditiveJsonDiagnostics(unittest.TestCase):
    """Verify v1.0.2 Additive JSON Diagnostics in thc check --json without breaking Contract v1.0."""

    def test_ok_check_payload_includes_empty_summary_and_no_truncation(self) -> None:
        rc, payload = _run_check_json("ให้ ก = 42\nแสดง(ก)\n")
        self.assertEqual(rc, EXIT_OK)
        self.assertEqual(payload["schema_version"], "1.0")
        self.assertEqual(payload["command"], "check")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["exit_code"], 0)
        self.assertEqual(payload["diagnostics"], [])
        self.assertFalse(payload["truncated"])
        self.assertEqual(payload["suppressed_codes"], [])
        self.assertEqual(
            payload["summary"],
            {
                "total": 0,
                "shown": 0,
                "suppressed": 0,
                "errors": 0,
                "warnings": 0,
                "stages": {},
            },
        )

    def test_expected_capped_at_five_and_deduplicated(self) -> None:
        normalized = normalize_expected(["ก", "ข", "ก", "ค", "ง", "จ", "ฉ", ""])
        self.assertEqual(normalized, ["ก", "ข", "ค", "ง", "จ"])
        self.assertLessEqual(len(normalized), MAX_EXPECTED_ITEMS)

        diag = make_cli_diagnostic(
            code="E204",
            stage="parser",
            message="msg",
            expected=["1", "2", "3", "4", "5", "6", "7"],
            applicability="InvalidLevel",
        )
        self.assertEqual(len(diag["expected"]), 5)
        self.assertEqual(diag["applicability"], "Unspecified")
        self.assertEqual(diag["doc_ref"], "docs/ai/errors.md#e204")

    def test_machine_applicable_replacements_round_trip_to_ok(self) -> None:
        cases = [
            ("foreign_def", "def บวก(ก, ข)\n    คืนค่า ก + ข\nจบ\n", "E201", "def", "นิยาม"),
            ("foreign_if", "if จริง\n    แสดง(1)\nจบ\n", "E201", "if", "ถ้า"),
            ("foreign_and", "ถ้า จริง and เท็จ\n    แสดง(1)\nจบ\n", "E201", "and", "และ"),
            ("hash_comment", "# หมายเหตุ\nแสดง(1)\n", "E101", "#", "//"),
            ("thai_digits", "ให้ ราคา = ๑๐๐\nแสดง(ราคา)\n", "E104", "๑๐๐", "100"),
            ("double_sara_e", "ให้ เเดง = 1\nแสดง(แดง)\n", "E104", "เเดง", "แดง"),
            ("decomposed_sara_am", "ให้ น\u0e4d\u0e49\u0e32 = 1\nแสดง(น้ำ)\n", "E104", "น\u0e4d\u0e49\u0e32", "น้ำ"),
            ("leading_dot", "ให้ ค่า = .5\nแสดง(ค่า)\n", "E104", ".5", "0.5"),
        ]
        for label, bad_src, exp_code, exp_found, exp_repl in cases:
            with self.subTest(case=label):
                rc, payload = _run_check_json(bad_src)
                self.assertEqual(rc, EXIT_CODE_ERROR)
                self.assertFalse(payload["ok"])
                diag = payload["diagnostics"][0]
                self.assertEqual(diag["code"], exp_code)
                self.assertEqual(diag["found"], exp_found)
                self.assertIn(exp_repl, diag["expected"])
                self.assertLessEqual(len(diag["expected"]), MAX_EXPECTED_ITEMS)
                self.assertEqual(diag["applicability"], "MachineApplicable")
                self.assertEqual(diag["replacement"], exp_repl)
                self.assertEqual(diag["doc_ref"], f"docs/ai/errors.md#{exp_code.lower()}")

                fixed_src = _apply_utf8_byte_replacement(bad_src, diag["span"], diag["replacement"])
                rc_fixed, payload_fixed = _run_check_json(fixed_src)
                self.assertEqual(
                    rc_fixed,
                    EXIT_OK,
                    msg=f"Auto-fixed source failed check: {fixed_src!r} -> {payload_fixed}",
                )
                self.assertTrue(payload_fixed["ok"])

    def test_secondary_span_serialized_for_parse_and_resolve_errors(self) -> None:
        # E202 missing จบ
        rc1, pay1 = _run_check_json("ถ้า จริง\n    แสดง(1)\n")
        self.assertEqual(rc1, EXIT_CODE_ERROR)
        d1 = pay1["diagnostics"][0]
        self.assertEqual(d1["code"], "E202")
        self.assertEqual(d1["expected"], ["จบ"])
        self.assertEqual(d1["applicability"], "MaybeIncorrect")
        self.assertIsNotNone(d1["secondary_span"])
        self.assertEqual(d1["secondary_span"]["line"], 1)
        self.assertEqual(d1["secondary_span"]["col"], 1)
        self.assertTrue(d1["secondary_span"]["label"])

        # E204 chained comparison
        rc2, pay2 = _run_check_json("แสดง(1 < 2 < 3)\n")
        self.assertEqual(rc2, EXIT_CODE_ERROR)
        d2 = pay2["diagnostics"][0]
        self.assertEqual(d2["code"], "E204")
        self.assertEqual(d2["found"], "<")
        self.assertEqual(d2["expected"], ["และ", "หรือ"])
        self.assertIsNotNone(d2["secondary_span"])
        self.assertEqual(d2["secondary_span"]["line"], 1)

        # E254 duplicate local declaration
        rc3, pay3 = _run_check_json("ถ้า จริง\n    ให้ ก = 1\n    ให้ ก = 2\nจบ\n")
        self.assertEqual(rc3, EXIT_CODE_ERROR)
        d3 = pay3["diagnostics"][0]
        self.assertEqual(d3["code"], "E254")
        self.assertEqual(d3["found"], "ก")
        self.assertIsNotNone(d3["secondary_span"])
        self.assertEqual(d3["secondary_span"]["line"], 2)

    def test_truncation_cap_five_summary_and_suppressed_codes_stage2_and_stage3(self) -> None:
        # Stage 3 (Resolver): 7 errors (5x E251 + 2x E252) -> cap at 5, suppressed_codes=['E252']
        src_resolve = (
            "คืนค่า 1\n"
            "คืนค่า 2\n"
            "คืนค่า 3\n"
            "คืนค่า 4\n"
            "คืนค่า 5\n"
            "หยุด\n"
            "ข้าม\n"
        )
        rc_r, pay_r = _run_check_json(src_resolve)
        self.assertEqual(rc_r, EXIT_CODE_ERROR)
        self.assertEqual(len(pay_r["diagnostics"]), MAX_JSON_DIAGNOSTICS)
        self.assertTrue(pay_r["truncated"])
        self.assertEqual(pay_r["suppressed_codes"], ["E252"])
        self.assertEqual(pay_r["summary"]["total"], 7)
        self.assertEqual(pay_r["summary"]["shown"], 5)
        self.assertEqual(pay_r["summary"]["suppressed"], 2)
        self.assertEqual(pay_r["summary"]["errors"], 7)
        self.assertEqual(pay_r["summary"]["warnings"], 0)
        self.assertEqual(pay_r["summary"]["stages"], {"resolver": 7})

        # Stage 2 (Parser Panic-Mode Sync): 7 stray/misspelled statements -> cap at 5
        src_parse = (
            "จบ\n"
            "จบ\n"
            "จบ\n"
            "จบ\n"
            "จบ\n"
            "def f()\n"
            "ไม่งั้น\n"
        )
        rc_p, pay_p = _run_check_json(src_parse)
        self.assertEqual(rc_p, EXIT_CODE_ERROR)
        self.assertEqual(len(pay_p["diagnostics"]), MAX_JSON_DIAGNOSTICS)
        self.assertTrue(pay_p["truncated"])
        self.assertGreaterEqual(pay_p["summary"]["total"], 6)
        self.assertEqual(pay_p["summary"]["shown"], 5)
        self.assertEqual(pay_p["summary"]["suppressed"], pay_p["summary"]["total"] - 5)
        self.assertTrue(len(pay_p["suppressed_codes"]) >= 1)
        for d in pay_p["diagnostics"]:
            self.assertIn(d["applicability"], APPLICABILITY_LEVELS)
            self.assertLessEqual(len(d["expected"]), MAX_EXPECTED_ITEMS)

    def test_all_doc_refs_match_real_anchors_in_errors_md(self) -> None:
        errors_md = ERRORS_MD_PATH.read_text(encoding="utf-8")
        for code in (
            "E101", "E102", "E103", "E104",
            "E201", "E202", "E203", "E204", "E205",
            "E251", "E252", "E253", "E254", "E255",
            "E301", "E302", "E303", "E304", "E305", "E306", "E307",
            "E401", "E402", "E403", "E404", "E405", "E406", "E407",
            "E501", "E502", "E503", "E504", "E505", "E506", "E507",
        ):
            ref = default_doc_ref_for_code(code)
            self.assertEqual(ref, f"docs/ai/errors.md#{code.lower()}")
            self.assertIn(f'<a id="{code.lower()}"></a>', errors_md)

    def test_h1_bom_source_direct_tokenize_compute_span_json_exact(self) -> None:
        from thaicode.diagnostics import LexicalError
        from thaicode.lexer import tokenize

        src_num = "\ufeffให้ ก = ๑๐๐\n"
        with self.assertRaises(LexicalError) as cm1:
            tokenize(src_num)
        d1 = cm1.exception.to_cli_diagnostic(src_num)
        effective1 = src_num[1:]
        raw1 = effective1.encode("utf-8")
        self.assertEqual(
            raw1[d1["span"]["byte_start"] : d1["span"]["byte_end"]].decode("utf-8"),
            "๑๐๐",
        )
        self.assertEqual(d1["span"]["end_line"], 1)
        self.assertEqual(d1["span"]["end_col"], 12)

        src_hash = "\ufeff# hi\n"
        with self.assertRaises(LexicalError) as cm2:
            tokenize(src_hash)
        d2 = cm2.exception.to_cli_diagnostic(src_hash)
        self.assertEqual(d2["span"]["byte_start"], 0)
        self.assertEqual(d2["span"]["byte_end"], 1)
        fixed_hash = _apply_utf8_byte_replacement(src_hash[1:], d2["span"], d2["replacement"])
        self.assertEqual(fixed_hash, "// hi\n")

    def test_h2_cross_module_secondary_span_uses_decl_source_and_filename(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            mod_file = root / "mod.thc"
            mod_file.write_text(
                "// line 1\n// line 2\n// line 3\n// line 4\n"
                "นิยาม บวก(ก, ข)\n    คืนค่า ก + ข\nจบ\n",
                encoding="utf-8",
                newline="\n",
            )
            main_file = root / "main.thc"
            main_file.write_text(
                'นำเข้า "mod.thc" เป็น ม\nม.บวก(1)\n',
                encoding="utf-8",
                newline="\n",
            )

            out_j, err_j = io.StringIO(), io.StringIO()
            rc_j = cli_main(
                ["run", "--json", "--", str(main_file)],
                stdin=io.StringIO(""),
                stdout=out_j,
                stderr=err_j,
                environ={},
            )
            self.assertEqual(rc_j, EXIT_CODE_ERROR)
            self.assertEqual(err_j.getvalue(), "")
            diag = json.loads(out_j.getvalue())["diagnostics"][0]
            self.assertEqual(diag["code"], "E304")
            sec = diag["secondary_span"]
            self.assertIsNotNone(sec)
            self.assertEqual(sec["line"], 5)
            self.assertEqual(sec["file"], "mod.thc")
            self.assertGreater(sec["byte_end"], sec["byte_start"])
            mod_bytes = mod_file.read_bytes()
            self.assertEqual(
                mod_bytes[sec["byte_start"] : sec["byte_end"]].decode("utf-8"),
                "นิยาม",
            )

            # Human-readable mode must display mod.thc line 5 (not main.thc)
            out_p, err_p = io.StringIO(), io.StringIO()
            rc_p = cli_main(
                ["run", "--", str(main_file)],
                stdin=io.StringIO(""),
                stdout=out_p,
                stderr=err_p,
                environ={},
            )
            self.assertEqual(rc_p, EXIT_CODE_ERROR)
            self.assertIn("mod.thc", err_p.getvalue())
            self.assertIn("นิยาม บวก(ก, ข)", err_p.getvalue())

            # M-REM-1: Nested closure returned from child module preserves decl_source/decl_filename
            # across both CLI JSON/plain AND web_bridge.run_web_source_dict()
            from thaicode.web_bridge import run_web_source_dict

            closure_mod = root / "closure_mod.thc"
            closure_mod.write_text(
                "// c1\n// c2\n// c3\n"
                "นิยาม สร้างตัวช่วย()\n"
                "    นิยาม บวกปิด(ก, ข)\n"
                "        คืนค่า ก + ข\n"
                "    จบ\n"
                "    คืนค่า บวกปิด\n"
                "จบ\n",
                encoding="utf-8",
                newline="\n",
            )
            closure_main = root / "closure_main.thc"
            closure_src = 'นำเข้า "closure_mod.thc" เป็น ม\nให้ ฟ = ม.สร้างตัวช่วย()\nฟ(1)\n'
            closure_main.write_text(closure_src, encoding="utf-8", newline="\n")

            out_c, err_c = io.StringIO(), io.StringIO()
            rc_c = cli_main(
                ["run", "--json", "--", str(closure_main)],
                stdin=io.StringIO(""),
                stdout=out_c,
                stderr=err_c,
                environ={},
            )
            self.assertEqual(rc_c, EXIT_CODE_ERROR)
            c_sec = json.loads(out_c.getvalue())["diagnostics"][0]["secondary_span"]
            self.assertIsNotNone(c_sec)
            self.assertEqual(c_sec["file"], "closure_mod.thc")
            self.assertEqual(c_sec["line"], 5)
            cmod_bytes = closure_mod.read_bytes()
            self.assertEqual(
                cmod_bytes[c_sec["byte_start"] : c_sec["byte_end"]].decode("utf-8"),
                "นิยาม",
            )

            web_res = run_web_source_dict(closure_src, workspace_dir=root)
            self.assertFalse(web_res["ok"])
            web_sec = web_res["diagnostics"][0]["secondary"]
            self.assertIsNotNone(web_sec)
            self.assertEqual(web_sec["filename"], "closure_mod.thc")
            self.assertIn("นิยาม บวกปิด(ก, ข)", web_sec["source_line"])

    def test_h4_unsafe_replacements_are_downgraded_from_machine_applicable(self) -> None:
        unsafe_cases = [
            ("wtt_after_double_e", "ให้ ก = เเ\u0e48\n"),
            ("wtt_after_sara_am_1", "ให้ ก = ก\u0e34\u0e4d\u0e32\n"),
            ("wtt_after_sara_am_2", "ให้ ก = \u0e40\u0e4d\u0e32\n"),
            ("thai_int_over_cap", "ให้ ก = " + ("๑" * 4301) + "\n"),
            ("thai_float_overflow", "ให้ ก = " + ("๙" * 400) + ".๐\n"),
            ("hash_inside_parens", "แสดง(1 # 2)\n"),
            ("foreign_else_operand", "else 1\n"),
            ("foreign_break_operand", "break 1\n"),
            ("foreign_continue_operand", "continue 1\n"),
            ("foreign_elif_top_level", "elif จริง\n"),
            ("foreign_import_ident", "import math\n"),
            ("foreign_from_ident", "from math import x\n"),
            ("foreign_for_in", "for i in x\n"),
            ("logical_after_break", "หยุด and 1\n"),
            ("logical_after_continue", "ข้าม or 1\n"),
            ("logical_after_else", "ถ้า จริง\n    แสดง(1)\nไม่งั้น and จริง\n    แสดง(2)\nจบ\n"),
            ("logical_after_func_hdr", "นิยาม ฟ() and 1\n    แสดง(1)\nจบ\n"),
            ("logical_after_end", "ถ้า จริง\n    แสดง(1)\nจบ and 1\n"),
        ]
        for label, bad_src in unsafe_cases:
            with self.subTest(case=label):
                rc, payload = _run_check_json(bad_src)
                self.assertEqual(rc, EXIT_CODE_ERROR)
                diag = payload["diagnostics"][0]
                self.assertNotEqual(
                    diag["applicability"],
                    "MachineApplicable",
                    msg=f"Unsafe case {label!r} must NOT be MachineApplicable: {diag}",
                )


if __name__ == "__main__":
    unittest.main()
