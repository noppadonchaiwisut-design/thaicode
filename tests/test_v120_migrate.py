"""Tests for ThaiCode v1.2.0 M5: 4-Stage Deprecation & thc check --migrate."""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from thaicode.cli import main as cli_main
from thaicode.diagnostics import (
    EXIT_CODE_ERROR,
    EXIT_OK,
    EXIT_USAGE_ERROR,
    LangV12Error,
)
from thaicode.migrate import (
    EditPatch,
    migrate_source_bytes,
    scan_deprecation_notices,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
GOLDEN_PATH = REPO_ROOT / "tests" / "fixtures" / "migrate" / "legacy_sample.golden"


def _run_migrate_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    rc = cli_main(
        ["check", "--migrate", *argv],
        stdin=io.StringIO(""),
        stdout=out,
        stderr=err,
        environ={},
    )
    return rc, out.getvalue(), err.getvalue()


class TestV120MigrateAndDeprecation(unittest.TestCase):
    def test_deprecation_4_stage_and_future_incompat_cannot_be_hidden(self) -> None:
        src = (
            '// เลิกใช้: stage=warning since=1.2.0 remove=2.0.0 symbol=เก่า replace=ใหม่ reason="ย้ายชื่อ"\n'
            '// เลิกใช้: stage=hard-deprecation since=1.2.0 remove=2.0.0 reason="จะลบใน v2.0"\n'
            "ให้ ก = 1\n"
        )
        n_normal = scan_deprecation_notices(src, ignore_deprecations=False, future_incompat=False)
        self.assertEqual(len(n_normal), 2)
        self.assertFalse(any(n.suppressed for n in n_normal))

        n_ignored = scan_deprecation_notices(src, ignore_deprecations=True, future_incompat=False)
        self.assertTrue(all(n.suppressed for n in n_ignored))

        # --future-incompat MUST NOT hide deprecations even if ignore_deprecations=True
        n_future = scan_deprecation_notices(src, ignore_deprecations=True, future_incompat=True)
        self.assertFalse(any(n.suppressed for n in n_future))

    def test_golden_migration_idempotency_and_format_harmony(self) -> None:
        self.assertTrue(GOLDEN_PATH.is_file(), "Mandatory .golden fixture must exist")
        legacy_src = (
            "// คอมเมนต์ภาษาไทยต้องอยู่ครบ 100%\n"
            "ถ้า   จริง\n"
            '  แสดงผล("สวัสดี แม่")\n'
            "มิฉะนั้น\n"
            '  แสดงผล("ไม่แสดง")\n'
            "จบ\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            f = Path(tmpdir) / "app.thc"
            f.write_text(legacy_src, encoding="utf-8")

            # --dry-run detects pending patches -> Exit 65 (and does NOT edit file)
            rc_dry, out_dry, _ = _run_migrate_cli(["--dry-run", "--json", str(f)])
            self.assertEqual(rc_dry, EXIT_CODE_ERROR)
            p_dry = json.loads(out_dry)
            self.assertEqual(p_dry["files"][0]["patches"][0]["offset_unit"], "utf8_byte")
            self.assertEqual(f.read_text(encoding="utf-8"), legacy_src)

            # --apply --format applies atomically and matches .golden verbatim
            rc_app, _, _ = _run_migrate_cli(["--apply", "--format", str(f)])
            self.assertEqual(rc_app, EXIT_OK)
            actual = f.read_text(encoding="utf-8")
            expected = GOLDEN_PATH.read_text(encoding="utf-8")
            self.assertEqual(actual, expected)

            # Exact Byte Idempotency: sha256(M(y)) == sha256(y)
            sha1 = hashlib.sha256(f.read_bytes()).hexdigest()
            rc_app2, _, _ = _run_migrate_cli(["--apply", "--format", str(f)])
            self.assertEqual(rc_app2, EXIT_OK)
            sha2 = hashlib.sha256(f.read_bytes()).hexdigest()
            self.assertEqual(sha1, sha2)

            # Followed by thc fmt --check -> Exit 0 (rules do NOT fight formatter!)
            out_fmt = io.StringIO()
            rc_fmt = cli_main(["fmt", "--check", str(f)], stdin=io.StringIO(""), stdout=out_fmt, stderr=io.StringIO(), environ={})
            self.assertEqual(rc_fmt, EXIT_OK)

    def test_touches_trivia_downgrades_to_maybe_incorrect(self) -> None:
        raw = "// คอมเมนต์สำคัญ\nให้ ก = 1\n".encode("utf-8")

        def trivia_touching_rule(data: bytes, sha: str) -> list[EditPatch]:
            # Span intentionally overlaps the '// คอมเมนต์สำคัญ' comment bytes [0, 10)
            from thaicode.migrate import _comment_byte_ranges, _make_validated_patch

            end_b = len("// คอมเมนต์".encode("utf-8"))
            return [
                _make_validated_patch(
                    raw_bytes=data,
                    file_sha=sha,
                    rule_id="TEST-TRIVIA",
                    hop="1.1->1.2",
                    atomic_group_id="g1",
                    start_byte=0,
                    end_byte=end_b,
                    inserted_raw="ให้ ข = 2",
                    safety="Safe",
                    comment_ranges=_comment_byte_ranges(data),
                )
            ]

        res = migrate_source_bytes(raw, rules=[trivia_touching_rule], allow_unsafe=False)
        self.assertFalse(res.changed)
        self.assertEqual(len(res.skipped_patches), 1)
        self.assertTrue(res.skipped_patches[0].touches_trivia)
        self.assertEqual(res.skipped_patches[0].safety, "MaybeIncorrect")

    def test_loop_guard_cycle_and_non_contractive_growth_rollback(self) -> None:
        raw = "ให้ ก = 1\n".encode("utf-8")

        # 1. Cycle A <-> B caught immediately on pass 2 -> E662 (Exit 65)
        def toggle_rule(data: bytes, sha: str) -> list[EditPatch]:
            txt = data.decode("utf-8")
            if "1" in txt:
                idx = data.index(b"1")
                return [
                    EditPatch("CYC", "1.1->1.2", "g", idx, idx + 1, sha, "1", "2")
                ]
            idx = data.index(b"2")
            return [EditPatch("CYC", "1.1->1.2", "g", idx, idx + 1, sha, "2", "1")]

        with self.assertRaises(LangV12Error) as ctx_cyc:
            migrate_source_bytes(raw, rules=[toggle_rule])
        self.assertEqual(ctx_cyc.exception.code, "E662")
        self.assertEqual(ctx_cyc.exception.exit_code, EXIT_CODE_ERROR)

        # 2. Non-contractive growth (e.g. "1" -> "(1)" -> "((1))" ...) -> E662
        def wrap_rule(data: bytes, sha: str) -> list[EditPatch]:
            idx = data.index(b"1")
            return [EditPatch("GROW", "1.1->1.2", "g", idx, idx + 1, sha, "1", "(1)")]

        with self.assertRaises(LangV12Error) as ctx_grow:
            migrate_source_bytes(raw, rules=[wrap_rule])
        self.assertEqual(ctx_grow.exception.code, "E662")

    def test_dirty_git_tree_returns_exit_64_unless_allow_dirty(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            f = Path(tmpdir) / "x.thc"
            f.write_text("ให้ ก = 1\n", encoding="utf-8")
            with mock.patch("thaicode.migrate._is_git_tree_dirty", return_value=True):
                rc_dirty, out_dirty, _ = _run_migrate_cli(["--apply", "--json", str(f)])
                self.assertEqual(rc_dirty, EXIT_USAGE_ERROR)
                self.assertIn("THC-CLI-DIRTY-TREE", out_dirty)

                rc_ok, _, _ = _run_migrate_cli(["--apply", "--allow-dirty", str(f)])
                self.assertEqual(rc_ok, EXIT_OK)


if __name__ == "__main__":
    unittest.main()
