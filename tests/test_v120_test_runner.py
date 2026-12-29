"""Tests for ThaiCode v1.2.0 M3: thc test, TAP v14, NDJSON thaicode.test.v1 & Structural Diff."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from thaicode.cli import main as cli_main
from thaicode.diagnostics import (
    EXIT_CODE_ERROR,
    EXIT_OK,
    EXIT_PANIC,
    EXIT_USAGE_ERROR,
)
from thaicode.environment import ThaiDict
from thaicode.testing import (
    NDJSONReporter,
    build_structural_diff,
    run_test_suite,
    structural_equal,
)
from thaicode.tokens import SourceSpan

_SPAN = SourceSpan(0, 1, 1, 1, 2, 1, 2)


def _run_test_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    rc = cli_main(
        ["test", *argv],
        stdin=io.StringIO(""),
        stdout=out,
        stderr=err,
        environ={},
    )
    return rc, out.getvalue(), err.getvalue()


class TestV120TestRunner(unittest.TestCase):
    def test_structural_diff_bool_int_decimal_dict_order_and_cycles(self) -> None:
        # bool != int strictly
        self.assertFalse(structural_equal(True, 1))
        self.assertFalse(structural_equal(False, 0))
        diff = build_structural_diff(True, 1)
        self.assertFalse(diff["equal"])
        self.assertEqual(diff["actual"]["$type"], "ตรรกะ")
        self.assertEqual(diff["expected"]["$type"], "ตัวเลข")

        # Decimal preserved as tagged string
        d1 = Decimal("19.50")
        d2 = Decimal("19.51")
        self.assertTrue(structural_equal(d1, Decimal("19.50")))
        self.assertFalse(structural_equal(d1, d2))
        dd = build_structural_diff(d1, d2)
        self.assertEqual(dd["actual"]["$type"], "decimal")
        self.assertEqual(dd["actual"]["value"], "19.50")

        # ThaiDict insertion key order matters
        m1 = ThaiDict()
        m1.set_item("ก", 1, span=_SPAN)
        m1.set_item("ข", 2, span=_SPAN)
        m2 = ThaiDict()
        m2.set_item("ข", 2, span=_SPAN)
        m2.set_item("ก", 1, span=_SPAN)
        self.assertFalse(structural_equal(m1, m2))

        # Cycle coinductive equality + $ref serialization (no RecursionError)
        cyc_a: list[object] = []
        cyc_a.append(cyc_a)
        cyc_b: list[object] = []
        cyc_b.append(cyc_b)
        self.assertTrue(structural_equal(cyc_a, cyc_b))
        cyc_diff = build_structural_diff(cyc_a, [1])
        self.assertIn("$ref", json.dumps(cyc_diff))

    def test_pass_subtests_skip_todo_tap14_and_ndjson(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tf = Path(tmpdir) / "math_test.thc"
            tf.write_text(
                'นิยาม ต_บวก(ctx)\n'
                '    แสดง("ข้อความจากผู้ใช้ไม่ควรปนเข้าสตรีมดิบ")\n'
                '    ให้ d = ctx.โฟลเดอร์ชั่วคราว()\n'
                '    ยืนยัน(ขนาด(d) > 0)\n'
                '    นิยาม ขั้น1()\n'
                '        ยืนยันเท่ากับ(1 + 2, 3)\n'
                '    จบ\n'
                '    ctx.ขั้นตอน("ขั้นย่อย#1 \\\\ ทดสอบ", ขั้น1)\n'
                'จบ\n'
                'ทดสอบ("บวกเลข #url\\\\test", ต_บวก)\n'
                'นิยาม ต_ข้าม()\n'
                '    ยืนยัน(เท็จ)\n'
                'จบ\n'
                'ทดสอบ.ข้ามข้อ("ข้ามข้อนี้", "ยังไม่พร้อม", ต_ข้าม)\n'
                'นิยาม ต_รอทำ()\n'
                '    ยืนยันเท่ากับ(จริง, 1)\n'
                'จบ\n'
                'ทดสอบ("ข้อรอทำ", { "รอทำ": "จะแก้ในรุ่นหน้า" }, ต_รอทำ)\n',
                encoding="utf-8",
            )

            # TAP v14 output
            rc_tap, out_tap, _ = _run_test_cli(["--reporter=tap", str(tf)])
            self.assertEqual(rc_tap, EXIT_OK, msg=out_tap)
            self.assertTrue(out_tap.startswith("TAP version 14\n"))
            # Escaped # and \ in TAP description
            self.assertIn(r"บวกเลข \#url\\test", out_tap)
            # 4-space subtest indentation
            self.assertIn("    ok 1 - ", out_tap)
            self.assertIn("    1..1\n", out_tap)
            # Directives: SKIP and TODO (not ok # TODO does NOT fail)
            self.assertIn("# SKIP ยังไม่พร้อม", out_tap)
            self.assertIn("not ok 3 - ข้อรอทำ # TODO จะแก้ในรุ่นหน้า", out_tap)
            self.assertIn("1..3\n", out_tap)

            # NDJSON output (thaicode.test.v1)
            rc_nd, out_nd, _ = _run_test_cli(["--json", str(tf)])
            self.assertEqual(rc_nd, EXIT_OK)
            events = [json.loads(line) for line in out_nd.strip().splitlines()]
            self.assertTrue(all(ev["schema"] == "thaicode.test.v1" for ev in events))
            kinds = [ev["event"] for ev in events]
            self.assertIn("run_start", kinds)
            self.assertIn("file_start", kinds)
            self.assertIn("test_start", kinds)
            self.assertIn("output", kinds)
            self.assertIn("pass", kinds)
            self.assertIn("skip", kinds)
            self.assertEqual(events[-1]["event"], "summary")
            self.assertEqual(events[-1]["exit_code"], EXIT_OK)
            self.assertEqual(events[-1]["passed"], 1)
            self.assertEqual(events[-1]["skipped"], 1)
            self.assertEqual(events[-1]["todo"], 1)

    def test_duplicate_nfc_name_zero_tests_and_only_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            # 1. Duplicate test name post-NFC -> Exit 65 (E650)
            dup_f = Path(tmpdir) / "dup_test.thc"
            dup_f.write_text(
                'นิยาม ฟ()\n'
                '    ยืนยัน(จริง)\n'
                'จบ\n'
                'ทดสอบ("ก่", ฟ)\n'
                'ทดสอบ("ก่", ฟ)\n',
                encoding="utf-8",
            )
            rc_dup, out_dup, _ = _run_test_cli(["--json", str(dup_f)])
            self.assertEqual(rc_dup, EXIT_CODE_ERROR)
            self.assertIn("E650", out_dup)

            # 2. Zero selected tests -> Exit 65 unless --allow-empty (Exit 0)
            empty_f = Path(tmpdir) / "empty_test.thc"
            empty_f.write_text("ให้ ก = 1\n", encoding="utf-8")
            rc_e1, _, _ = _run_test_cli(["--json", str(empty_f)])
            self.assertEqual(rc_e1, EXIT_CODE_ERROR)
            rc_e2, out_e2, _ = _run_test_cli(["--json", "--allow-empty", str(empty_f)])
            self.assertEqual(rc_e2, EXIT_OK)
            last_ev = json.loads(out_e2.strip().splitlines()[-1])
            self.assertTrue(last_ev["no_tests_run"])

            # 3. `only` (เฉพาะ: จริง) active -> Exit 101
            only_f = Path(tmpdir) / "only_test.thc"
            only_f.write_text(
                'นิยาม ฟ()\n'
                '    ยืนยัน(จริง)\n'
                'จบ\n'
                'ทดสอบ("ข้อเฉพาะ", { "เฉพาะ": จริง }, ฟ)\n',
                encoding="utf-8",
            )
            rc_only, out_only, _ = _run_test_cli(["--json", str(only_f)])
            self.assertEqual(rc_only, EXIT_PANIC)
            last_only = json.loads(out_only.strip().splitlines()[-1])
            self.assertTrue(last_only["only_active"])
            self.assertEqual(last_only["exit_code"], EXIT_PANIC)

            # 4. Bail out! -> Exit 65 + "Bail out!" line in TAP v14
            bail_f = Path(tmpdir) / "bail_test.thc"
            bail_f.write_text(
                'นิยาม ฟ()\n'
                '    ทดสอบ.ยุติฉุกเฉิน("ฐานข้อมูลหาย")\n'
                'จบ\n'
                'ทดสอบ("ข้อหยุด", ฟ)\n',
                encoding="utf-8",
            )
            rc_bail, out_bail, _ = _run_test_cli(["--reporter=tap", str(bail_f)])
            self.assertEqual(rc_bail, EXIT_CODE_ERROR)
            self.assertIn("Bail out! ฐานข้อมูลหาย\n", out_bail)

    def test_process_isolation_and_pyodide_degradation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tf = Path(tmpdir) / "proc_test.thc"
            tf.write_text(
                'นิยาม ฟ()\n'
                '    ยืนยันเท่ากับ(2 * 3, 6)\n'
                'จบ\n'
                'ทดสอบ("คูณเลข", ฟ)\n',
                encoding="utf-8",
            )
            rc_p, out_p, _ = _run_test_cli(["--isolate=process", "--json", str(tf)])
            self.assertEqual(rc_p, EXIT_OK, msg=out_p)
            summary = json.loads(out_p.strip().splitlines()[-1])
            self.assertEqual(summary["backend"], "process")
            self.assertTrue(summary["can_hard_kill"])
            self.assertEqual(summary["passed"], 1)

            # Simulated Pyodide: degrades cleanly without --strict-platform, returns 64 with it
            buf = io.StringIO()
            res_deg, err_deg = run_test_suite(
                [tf],
                isolate="process",
                strict_platform=False,
                reporter=NDJSONReporter(buf),
                force_pyodide=True,
            )
            self.assertIsNone(err_deg)
            self.assertEqual(res_deg.backend, "eval")
            self.assertFalse(res_deg.can_hard_kill)
            self.assertEqual(res_deg.compute_exit_code(), EXIT_OK)

            buf2 = io.StringIO()
            _, err_strict = run_test_suite(
                [tf],
                isolate="process",
                strict_platform=True,
                reporter=NDJSONReporter(buf2),
                force_pyodide=True,
            )
            self.assertEqual(err_strict, EXIT_USAGE_ERROR)


if __name__ == "__main__":
    unittest.main()
