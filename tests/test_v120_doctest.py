"""Tests for ThaiCode v1.2.0 M6: thc doctest CI & Complete Guide (8 Modules + Exercises)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from thaicode.cli import main as cli_main
from thaicode.diagnostics import EXIT_CODE_ERROR, EXIT_OK
from thaicode.doctest import extract_doctest_blocks

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS_SITE_CONTENT = REPO_ROOT / "docs" / "site" / "src" / "content" / "docs"


def _run_doctest_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    rc = cli_main(
        ["doctest", *argv],
        stdin=io.StringIO(""),
        stdout=out,
        stderr=err,
        environ={},
    )
    return rc, out.getvalue(), err.getvalue()


class TestV120Doctest(unittest.TestCase):
    def test_untagged_block_ignored_hidden_setup_compile_fail_and_ndiff(self) -> None:
        md = (
            "# ตัวอย่างทดสอบ\n\n"
            "บล็อกไร้ป้ายภาษาต้องถูกข้าม (Issue #179):\n"
            "```\n"
            "นี่ไม่ใช่โค้ดไทยโค้ด $#@!\n"
            "```\n\n"
            "บล็อก runnable พร้อมซ่อนบรรทัด setup //~ และผลคาดหวัง //=>:\n"
            "```thaicode runnable\n"
            "//~ ให้ ฐาน = 40\n"
            "แสดง(ฐาน + 2)\n"
            "//=> 42\n"
            "```\n\n"
            "บล็อก compile_fail ที่ระบุรหัส E506:\n"
            "```thaicode compile_fail=E506\n"
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\n'
            "ง.เงินบาท(19.5)\n"
            "```\n\n"
            "บล็อก mock_http:\n"
            "```thaicode runnable,mock_http\n"
            'นำเข้า "มาตรฐาน/เว็บ" เป็น ว\n'
            'ให้ ตอบ = ว.ดึงข้อมูล("{{MOCK_HTTP_URL}}/ping")\n'
            'แสดง(ตอบ["สถานะ"])\n'
            "//=> 200\n"
            "```\n"
        )
        blocks = extract_doctest_blocks(md, filename="demo.md")
        self.assertEqual(len(blocks), 3)

        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "demo.md"
            p.write_text(md, encoding="utf-8")
            rc, out, err = _run_doctest_cli(["--json", str(p)])
            self.assertEqual(rc, EXIT_OK, msg=out + err)
            rep = json.loads(out)
            self.assertEqual(rep["passed"], 3)
            self.assertEqual(rep["failed"], 0)

            # False-passing compile_fail must fail with E681 (Exit 65)
            p_bad = Path(tmpdir) / "bad.md"
            p_bad.write_text(
                "```thaicode compile_fail=E506\nแสดง(1)\n```\n"
                "```thaicode runnable\nแสดง(จริง)\n//=> 1\n```\n",
                encoding="utf-8",
            )
            rc_b, out_b, _ = _run_doctest_cli(["--json", str(p_bad)])
            self.assertEqual(rc_b, EXIT_CODE_ERROR)
            rep_b = json.loads(out_b)
            self.assertEqual(rep_b["failed"], 2)
            codes = {f["code"] for f in rep_b["failures"]}
            self.assertEqual(codes, {"E681", "E680"})

    def test_complete_guide_docs_pass_doctest_and_100pct_8_module_coverage(self) -> None:
        if not (DOCS_SITE_CONTENT / "modules").exists():
            self.skipTest("Complete 8-module guide not yet generated")
        rc, out, err = _run_doctest_cli(
            ["--json", "--show-coverage", "--min-coverage", "100", str(DOCS_SITE_CONTENT)]
        )
        self.assertEqual(rc, EXIT_OK, msg=out + err)
        rep = json.loads(out)
        self.assertEqual(rep["failed"], 0, msg=json.dumps(rep["failures"], ensure_ascii=False, indent=2))
        self.assertIsNotNone(rep["coverage"])
        self.assertEqual(rep["coverage"]["coverage_pct"], 100.0)
        self.assertEqual(rep["coverage"]["missing_doc_code_examples"], [])


if __name__ == "__main__":
    unittest.main()
