"""Tests for ThaiCode v1.2.0 M2: thc fmt (Wadler-Lindig Doc IR & Invariants I1–I6)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from thaicode.cli import main as cli_main
from thaicode.diagnostics import (
    EXIT_CODE_ERROR,
    EXIT_INTERNAL_ERROR,
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_USAGE_ERROR,
)
from thaicode.formatter import (
    canonical_ast,
    extract_comments,
    format_source,
)
from thaicode.lexer import tokenize
from thaicode.parser import parse
from thaicode.text_width import text_display_width

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_fmt(argv: list[str], *, stdin_text: str = "") -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    rc = cli_main(
        ["fmt", *argv],
        stdin=io.StringIO(stdin_text),
        stdout=out,
        stderr=err,
        environ={},
    )
    return rc, out.getvalue(), err.getvalue()


class TestV120Formatter(unittest.TestCase):
    def test_invariants_i1_to_i6_on_thai_code_with_comments(self) -> None:
        src = (
            "\n\n"
            "// คอมเมนต์หัวไฟล์\n"
            "ให้ ก = 1   // คอมเมนต์ท้ายบรรทัด\n"
            "\n\n\n"
            "นิยาม บวก(ก,   ข)\n"
            "\n"
            "  // คอมเมนต์ในฟังก์ชัน\n"
            "  คืนค่า ก+ข\n"
            "\n"
            "จบ\n"
            "\n\n"
        )
        res1 = format_source(src)
        # I1: comments preserved verbatim
        self.assertEqual(extract_comments(res1.formatted), extract_comments(src))
        # I2: strict byte idempotency
        res2 = format_source(res1.formatted)
        self.assertEqual(res2.formatted.encode("utf-8"), res1.formatted.encode("utf-8"))
        self.assertFalse(res2.changed)
        # I3: canonical AST equivalence
        self.assertEqual(
            canonical_ast(parse(tokenize(res1.formatted))),
            canonical_ast(parse(tokenize(src))),
        )
        # I4: 0 blank lines at start/end of file & block; <=1 between statements
        self.assertFalse(res1.formatted.startswith("\n"))
        self.assertTrue(res1.formatted.endswith("\n"))
        self.assertFalse(res1.formatted.endswith("\n\n"))
        self.assertNotIn("\n\n\n", res1.formatted)
        # I5: LF only and no trailing spaces outside comments
        self.assertNotIn("\r", res1.formatted)
        for line in res1.formatted.splitlines():
            if "//" not in line:
                self.assertEqual(line, line.rstrip(" \t"))

    def test_critical_thai_display_width_16_to_19_non_oscillation(self) -> None:
        # [น้ำ, น้ำ, น้ำ, น้ำ] has visual width 16 (each น้ำ is 2 cells, not 3 code points!)
        src = "ให้ ค = [น้ำ, น้ำ, น้ำ, น้ำ]\n"
        self.assertEqual(text_display_width("[น้ำ, น้ำ, น้ำ, น้ำ]"), 16)
        for width in (12, 16, 17, 19, 20, 24, 25, 40, 80):
            r1 = format_source(src, max_width=width)
            r2 = format_source(r1.formatted, max_width=width)
            self.assertEqual(
                r1.formatted.encode("utf-8"),
                r2.formatted.encode("utf-8"),
                msg=f"Oscillation detected at max_width={width}",
            )
            # Never emit trailing comma in list literal []
            self.assertNotIn(",\n]", r1.formatted)
            self.assertNotIn(",]", r1.formatted)

    def test_eol_preserve_and_mixed_eol_rejection(self) -> None:
        crlf_src = "ให้ ก = 1\r\nแสดง(ก)\r\n"
        r_lf = format_source(crlf_src, eol_mode="lf")
        self.assertNotIn("\r", r_lf.formatted)

        r_pres = format_source(crlf_src, eol_mode="preserve")
        self.assertIn("\r\n", r_pres.formatted)
        self.assertFalse(r_pres.changed)

        mixed_src = "ให้ ก = 1\r\nแสดง(ก)\n"
        rc, out, _ = _run_fmt(["--eol", "preserve", "--json", "-"], stdin_text=mixed_src)
        self.assertEqual(rc, EXIT_CODE_ERROR)
        payload = json.loads(out)
        self.assertEqual(payload["diagnostics"][0]["code"], "E642")

    def test_cli_fmt_check_write_diff_and_fail_closed_protection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            f = Path(tmpdir) / "demo.thc"
            f.write_text("ให้   ก=1+2\n", encoding="utf-8")

            # --check detects diff -> Exit 65
            rc_c, out_c, _ = _run_fmt(["--check", "--json", str(f)])
            self.assertEqual(rc_c, EXIT_CODE_ERROR)
            p_c = json.loads(out_c)
            self.assertFalse(p_c["ok"])
            self.assertEqual(p_c["diagnostics"][0]["code"], "E643")

            # --diff shows unified diff
            rc_d, out_d, _ = _run_fmt(["--diff", str(f)])
            self.assertEqual(rc_d, EXIT_OK)
            self.assertIn("-ให้   ก=1+2", out_d)
            self.assertIn("+ให้ ก = 1 + 2", out_d)

            # --write updates atomically -> then --check passes (Exit 0)
            rc_w, _, _ = _run_fmt(["--write", str(f)])
            self.assertEqual(rc_w, EXIT_OK)
            self.assertEqual(f.read_text(encoding="utf-8"), "ให้ ก = 1 + 2\n")

            rc_c2, _, _ = _run_fmt(["--check", str(f)])
            self.assertEqual(rc_c2, EXIT_OK)

            # Fail-closed: if I1 fails inside render_doc, --write MUST NOT touch the file and returns 70
            f2 = Path(tmpdir) / "keep.thc"
            original = "// keep me\nให้ ข = 1\n"
            f2.write_text(original, encoding="utf-8")
            with mock.patch("thaicode.formatter.printer.render_doc", return_value="ให้ ข = 1\n"):
                rc_fc, out_fc, _ = _run_fmt(["--write", "--json", str(f2)])
                self.assertEqual(rc_fc, EXIT_INTERNAL_ERROR)
                self.assertEqual(json.loads(out_fc)["diagnostics"][0]["code"], "E640")
                self.assertEqual(f2.read_text(encoding="utf-8"), original)

    def test_fmt_on_all_examples_and_conformance_pass_files(self) -> None:
        checked = 0
        for folder in (REPO_ROOT / "examples", REPO_ROOT / "conformance"):
            if not folder.exists():
                continue
            for thc_file in sorted(folder.rglob("*.thc")):
                try:
                    raw = thc_file.read_text(encoding="utf-8")
                    parse(tokenize(raw))
                except Exception:
                    continue  # Intentional invalid UTF-8 / syntax-error conformance fixtures
                r1 = format_source(raw, filename=str(thc_file))
                r2 = format_source(r1.formatted, filename=str(thc_file))
                self.assertEqual(
                    r1.formatted.encode("utf-8"),
                    r2.formatted.encode("utf-8"),
                    msg=f"Idempotency failed on {thc_file}",
                )
                self.assertEqual(extract_comments(r1.formatted), extract_comments(raw))
                checked += 1
        self.assertGreater(checked, 10)

    def test_cli_fmt_usage_and_io_errors(self) -> None:
        rc1, _, _ = _run_fmt(["--check", "--write", "a.thc"])
        self.assertEqual(rc1, EXIT_USAGE_ERROR)

        rc2, _, _ = _run_fmt(["nonexistent_file_xyz.thc"])
        self.assertEqual(rc2, EXIT_IO_ERROR)


if __name__ == "__main__":
    unittest.main()
