"""Regression tests covering every H/M/L finding from Fresh-Context Independent Audit Round 1."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from thaicode._compat import HAS_NATIVE_ITER_GRAPHEMES, iter_graphemes
from thaicode.cli import main as cli_main
from thaicode.diagnostics import EXIT_CODE_ERROR, EXIT_OK, LangV12Error
from thaicode.doctest import run_doctests
from thaicode.formatter import extract_comments, format_source
from thaicode.migrate import EditPatch, apply_edit_patches_atomic, migrate_source_bytes
from thaicode.project_lock import (
    generate_lockfile,
    load_project_manifest,
    serialize_lockfile,
    verify_static_import_graph,
)
from thaicode.runner import Runner
from thaicode.unicode_security import classify_wtt_char, validate_wtt2_strict
from thaicode.web_bridge import format_web_source_json, run_web_tests_json

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestV120AuditRegressions(unittest.TestCase):
    def test_h1_l1_ts_test_controller_signature_and_comments(self) -> None:
        tc_ts = (REPO_ROOT / "editors" / "thaicode-syntax" / "src" / "test_controller.ts").read_text(encoding="utf-8")
        # Matches extension.ts resolveThcExecutable(resourceUri: vscode.Uri): string | null
        self.assertIn("resolveThcExecutable: (resourceUri: vscode.Uri) => string | null", tc_ts)
        # Single-test filter & ignored stderr pipe & comment strip
        self.assertIn('"--filter"', tc_ts)
        self.assertIn('stdio: ["ignore", "pipe", "ignore"]', tc_ts)
        self.assertIn("stripLineCommentOutsideStrings", tc_ts)

    def test_h2_m5_wtt2_fv3_av3_and_strict_s_enforcement(self) -> None:
        # FV3 (ฤ, ฦ) is class 6, NOT swallowed by CONS (class 2)
        self.assertEqual(classify_wtt_char("ฤ"), 6)
        self.assertEqual(classify_wtt_char("ฦ"), 6)
        for bad in ("ฤ\u0e34", "ฤ\u0e48", "กี\u0e47", "กื\u0e47", "ำ", "ะ", "า", "กุำ"):
            with self.assertRaises(LangV12Error, msg=f"Should reject {bad!r}") as ctx:
                validate_wtt2_strict(bad)
            self.assertEqual(ctx.exception.code, "E621")
        # Valid AV3 + AD1 (กี์) MUST be accepted
        self.assertEqual(validate_wtt2_strict("กี\u0e4c"), "กี\u0e4c")

    def test_h3_m3_formatter_comments_in_list_call_dict_and_nested_if(self) -> None:
        cases = [
            # List trailing comment inside multiline list
            "ให้ x = [\n    1, // c1\n    2\n]\nแสดง(x) // c2\n",
            # List opening-line comment + tail
            "ให้ x = [ // hdr\n    1\n]\nแสดง(x) // tail\n",
            # Dict trailing comment on same line MUST NOT be stolen inside dict
            'ให้ d = { "a": 1 } // outer trailing\n',
            # Nested if-else inside outer if-else with trailing comment on outer ไม่งั้น
            'ถ้า จริง\n    ถ้า เท็จ\n        แสดง(1)\n    ไม่งั้น // inner else\n        แสดง(2)\n    จบ\nไม่งั้น // outer else\n    แสดง(3)\nจบ\n',
        ]
        for idx, src in enumerate(cases):
            r1 = format_source(src)
            r2 = format_source(r1.formatted)
            self.assertEqual(extract_comments(r1.formatted), extract_comments(src), msg=f"Case {idx}")
            self.assertEqual(r1.formatted.encode("utf-8"), r2.formatted.encode("utf-8"), msg=f"Case {idx}")
            if idx == 2:
                self.assertEqual(r1.formatted, 'ให้ d = { "a": 1 } // outer trailing\n')

    def test_h4_m2_migrate_boundary_guard_and_atomic_group_all_or_nothing(self) -> None:
        # User function & module member ending with แสดงผล( MUST NOT be rewritten!
        src = (
            "นิยาม ฟังก์ชันแสดงผล(ก)\n"
            "    แสดง(ก)\n"
            "จบ\n"
            "ฟังก์ชันแสดงผล(1)\n"
            "แสดงผล(2)\n"
        )
        res = migrate_source_bytes(src.encode("utf-8"))
        out = res.final_bytes.decode("utf-8")
        self.assertIn("นิยาม ฟังก์ชันแสดงผล(ก)", out)
        self.assertIn("ฟังก์ชันแสดงผล(1)", out)
        self.assertIn("\nแสดง(2)\n", out)

        # Atomic group overlap is strictly all-or-nothing (no half-applied group)
        raw = b"abcdef"
        import hashlib

        sha = hashlib.sha256(raw).hexdigest()
        p_g1 = EditPatch("R1", "1.1->1.2", "g1", 0, 2, sha, "ab", "XY")
        p_g2_a = EditPatch("R2a", "1.1->1.2", "g2", 1, 3, sha, "bc", "ZZ")  # overlaps g1!
        p_g2_b = EditPatch("R2b", "1.1->1.2", "g2", 4, 6, sha, "ef", "WW")  # non-overlapping part of g2
        new_b, applied, _ = apply_edit_patches_atomic(raw, [p_g1, p_g2_a, p_g2_b])
        # Only g1 applied; ALL of g2 (including p_g2_b) must be skipped so g2 is never half-applied
        self.assertEqual(new_b, b"XYcdef")
        self.assertEqual([p.atomic_group_id for p in applied], ["g1"])

    def test_h5_m1_m8_test_process_crash_subinterp_and_subtests_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tf = Path(tmpdir) / "sub_test.thc"
            tf.write_text(
                'นิยาม ต(ctx)\n'
                '    นิยาม ขั้น()\n'
                '        ยืนยันเท่ากับ(1 + 1, 2)\n'
                '    จบ\n'
                '    ctx.ขั้นตอน("ย่อย1", ขั้น)\n'
                'จบ\n'
                'ทดสอบ("หลัก", ต)\n',
                encoding="utf-8",
            )
            # M8: --isolate=process --reporter=tap preserves subtests!
            out_tap = io.StringIO()
            rc_tap = cli_main(
                ["test", "--isolate=process", "--reporter=tap", str(tf)],
                stdin=io.StringIO(""),
                stdout=out_tap,
                stderr=io.StringIO(),
                environ={},
            )
            self.assertEqual(rc_tap, EXIT_OK, msg=out_tap.getvalue())
            self.assertIn("    ok 1 - ย่อย1\n", out_tap.getvalue())

            # M1: --isolate=subinterp actually runs inside concurrent.interpreters
            out_sub = io.StringIO()
            rc_sub = cli_main(
                ["test", "--isolate=subinterp", "--json", str(tf)],
                stdin=io.StringIO(""),
                stdout=out_sub,
                stderr=io.StringIO(),
                environ={},
            )
            self.assertEqual(rc_sub, EXIT_OK, msg=out_sub.getvalue())
            evs = [json.loads(ln) for ln in out_sub.getvalue().strip().split("\n")]
            self.assertEqual(evs[-1]["backend"], "subinterp")
            self.assertEqual(evs[-1]["passed"], 1)

            # H5: subprocess crash MUST NOT be swallowed as Exit 0
            fake_crash = mock.Mock(returncode=2, stdout="", stderr="segfault")
            out_cr = io.StringIO()
            with mock.patch("subprocess.run", return_value=fake_crash):
                rc_cr = cli_main(
                    ["test", "--isolate=process", "--allow-empty", "--json", str(tf)],
                    stdin=io.StringIO(""),
                    stdout=out_cr,
                    stderr=io.StringIO(),
                    environ={},
                )
            self.assertEqual(rc_cr, EXIT_CODE_ERROR)
            self.assertIn("THC-OS-SUBPROCESS-CRASH", out_cr.getvalue())

    def test_h6_l6_project_lock_pre_resolve_validation_and_registry_integration(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "a.thc").write_bytes("ให้ ก = 1\n".encode("utf-8"))
            # Absolute path pointing inside root MUST still be blocked with E626 before resolve()
            abs_in_root = (root / "a.thc").resolve().as_posix()
            (root / "bad_abs.thc").write_bytes(f'นำเข้า "{abs_in_root}" เป็น ก\n'.encode("utf-8"))
            with self.assertRaises(LangV12Error) as ctx_abs:
                verify_static_import_graph(root / "bad_abs.thc", root_dir=root)
            self.assertEqual(ctx_abs.exception.code, "E626")

            # Reserved segment collapsed by '..' (CON/../a.thc) MUST be blocked with E624
            (root / "bad_con.thc").write_bytes('นำเข้า "CON/../a.thc" เป็น ก\n'.encode("utf-8"))
            with self.assertRaises(LangV12Error) as ctx_con:
                verify_static_import_graph(root / "bad_con.thc", root_dir=root)
            self.assertEqual(ctx_con.exception.code, "E624")

            # L6: ModuleRegistry integrates thaicode.toml + frozen thaicode.lock
            (root / "thaicode.toml").write_text('[project]\nname = "app"\n[aliases]\n"@a" = "a.thc"\n', encoding="utf-8")
            (root / "entry.thc").write_bytes('นำเข้า "@a" เป็น ม\nแสดง(ม.ก)\n'.encode("utf-8"))
            lock = generate_lockfile(root)
            (root / "thaicode.lock").write_bytes(serialize_lockfile(lock).encode("utf-8"))

            out = io.StringIO()
            runner = Runner(stdout=out, stderr=io.StringIO(), project_root=root)
            rc = runner.run_file(root / "entry.thc")
            self.assertEqual(rc, EXIT_OK)
            self.assertEqual(out.getvalue().strip(), "1")

            # Tampering a.thc after lock fails closed in Runner!
            (root / "a.thc").write_bytes("ให้ ก = 999\n".encode("utf-8"))
            runner2 = Runner(stdout=io.StringIO(), stderr=io.StringIO(), project_root=root)
            rc2 = runner2.run_file(root / "entry.thc")
            self.assertEqual(rc2, EXIT_CODE_ERROR)
            self.assertEqual(runner2.last_diagnostics[0]["code"], "E602")

    def test_h7_leading_json_flag_before_v120_subcommands(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            f = Path(tmpdir) / "x.thc"
            f.write_text("ให้ ก = 1\n", encoding="utf-8", newline="\n")
            tf = Path(tmpdir) / "x_test.thc"
            tf.write_text('นิยาม ฟ()\n    ยืนยัน(จริง)\nจบ\nทดสอบ("ก", ฟ)\n', encoding="utf-8")
            md = Path(tmpdir) / "d.md"
            md.write_text("```thaicode runnable\nแสดง(1)\n//=> 1\n```\n", encoding="utf-8")

            for argv in (
                ["--json", "fmt", "--check", str(f)],
                ["--json", "test", str(tf)],
                ["--json", "doctest", str(md)],
                ["--json", "check", "--migrate", "--dry-run", str(f)],
            ):
                out = io.StringIO()
                err = io.StringIO()
                rc = cli_main(argv, stdin=io.StringIO(""), stdout=out, stderr=err, environ={})
                self.assertEqual(rc, EXIT_OK, msg=f"{argv}: out={out.getvalue()} err={err.getvalue()}")
                first = json.loads(out.getvalue().strip().split("\n")[0])
                self.assertIsInstance(first, dict)

    def test_m6_l5_doctest_bare_compile_fail_clock_fixed_and_e683(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            # Bare compile_fail must NOT pass on runtime-only error (1 / 0)
            p = Path(tmpdir) / "doc.md"
            p.write_text(
                "```thaicode compile_fail\nแสดง(1 / 0)\n```\n"
                "```thaicode runnable,clock=fixed\n"
                'นำเข้า "มาตรฐาน/วันที่" เป็น ว\n'
                'แสดง(ว.แปลงเป็น_ISO8601(ว.เวลาไทยตอนนี้()))\n'
                "//=> 2026-12-27T12:00:00+07:00\n"
                "```\n",
                encoding="utf-8",
            )
            rep = run_doctests([p], show_coverage=True, min_coverage=100.0)
            self.assertEqual(rep["exit_code"], EXIT_CODE_ERROR)
            # First block fails with E681; second block passes clock=fixed; coverage fails with E683
            codes = {f["code"] for f in rep["failures"]}
            self.assertEqual(codes, {"E681", "E683"})
            self.assertEqual(rep["passed"], 1)

    def test_l2_l3_zwnj_grapheme_parity_and_web_bridge_firewall(self) -> None:
        fb = list(iter_graphemes("a\u200cb", _force_fallback=True))
        self.assertEqual(fb, ["a\u200c", "b"])
        if HAS_NATIVE_ITER_GRAPHEMES:
            self.assertEqual(list(iter_graphemes("a\u200cb", _force_fallback=False)), fb)

        # Lone surrogate in run_web_tests_json is caught by Exception Firewall (no raw traceback)
        with tempfile.TemporaryDirectory() as tmpdir:
            res = json.loads(run_web_tests_json("ให้ ก = '\ud800'", workspace_dir=tmpdir))
            self.assertFalse(res["ok"])
            self.assertEqual(res["diagnostics"][0]["code"], "THC-INT-WEB-TEST")
        res_fmt = json.loads(format_web_source_json("ให้ ก = 1\n"))
        self.assertTrue(res_fmt["ok"])

    def test_r2_audit_m1_m2_m3_and_l1_to_l4_regressions(self) -> None:
        # M1: Pre-NFC WTT violation & absolute path from subdir blocked BEFORE NFC/resolve
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            sub = root / "sub"
            sub.mkdir()
            (root / "a.thc").write_bytes("ให้ ก = 1\n".encode("utf-8"))
            # Pre-NFC WTT bad order (ก+่+ุ) MUST raise E621
            (sub / "bad_wtt.thc").write_bytes('นำเข้า "./ก\u0e48\u0e38.thc" เป็น ก\n'.encode("utf-8"))
            with self.assertRaises(LangV12Error) as c_wtt:
                verify_static_import_graph(sub / "bad_wtt.thc", root_dir=root)
            self.assertEqual(c_wtt.exception.code, "E621")
            # Leading slash from subdir MUST raise E626
            (sub / "bad_slash.thc").write_bytes('นำเข้า "/a.thc" เป็น ก\n'.encode("utf-8"))
            with self.assertRaises(LangV12Error) as c_sl:
                verify_static_import_graph(sub / "bad_slash.thc", root_dir=root)
            self.assertEqual(c_sl.exception.code, "E626")

        # M2: ModuleRegistry does not cache None on error and enforces E608 for bare namespace
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "thaicode.toml").write_text('[project]\nname = "app"\n', encoding="utf-8")
            (root / "a.thc").write_bytes("ให้ ก = 1\n".encode("utf-8"))
            (root / "use_bare.thc").write_bytes('นำเข้า "a.thc" เป็น ก\n'.encode("utf-8"))
            # Missing thaicode.lock raises E607 (and second attempt STILL raises E607, not skipped!)
            r = Runner(stdout=io.StringIO(), stderr=io.StringIO(), project_root=root)
            self.assertEqual(r.run_file(root / "use_bare.thc"), EXIT_CODE_ERROR)
            self.assertEqual(r.last_diagnostics[0]["code"], "E607")
            self.assertEqual(r.run_file(root / "use_bare.thc"), EXIT_CODE_ERROR)
            self.assertEqual(r.last_diagnostics[0]["code"], "E607")
            # Now generate lockfile -> bare "a.thc" (no ./ and not in [aliases]) raises E608
            lock = generate_lockfile(root)
            (root / "thaicode.lock").write_bytes(serialize_lockfile(lock).encode("utf-8"))
            r2 = Runner(stdout=io.StringIO(), stderr=io.StringIO(), project_root=root)
            self.assertEqual(r2.run_file(root / "use_bare.thc"), EXIT_CODE_ERROR)
            self.assertEqual(r2.last_diagnostics[0]["code"], "E608")

        # M3: Formatter handles ถ้า(เท็จ) nested else + comments inside GroupingExpr (...)
        s_if = 'ถ้า จริง\n    ถ้า(เท็จ)\n        แสดง(1)\n    ไม่งั้น // inner\n        แสดง(2)\n    จบ\nไม่งั้น // outer\n    แสดง(3)\nจบ // end\n'
        rf1 = format_source(s_if)
        self.assertEqual(extract_comments(rf1.formatted), extract_comments(s_if))
        s_grp = "ให้ ก = (\n    1 // c1\n    + 2\n)\n// c2\nแสดง(ก)\n"
        rf2 = format_source(s_grp)
        self.assertEqual(extract_comments(rf2.formatted), extract_comments(s_grp))

        # L1: Multi-file migrate --dry-run emits E660 for EVERY changed file
        with tempfile.TemporaryDirectory() as tmpdir:
            f1 = Path(tmpdir) / "a.thc"
            f2 = Path(tmpdir) / "b.thc"
            f1.write_text('แสดงผล("1")\n', encoding="utf-8", newline="\n")
            f2.write_text('แสดงผล("2")\n', encoding="utf-8", newline="\n")
            out_m = io.StringIO()
            rc_m = cli_main(["check", "--migrate", "--dry-run", "--json", str(f1), str(f2)], stdin=io.StringIO(""), stdout=out_m, stderr=io.StringIO(), environ={})
            self.assertEqual(rc_m, EXIT_CODE_ERROR)
            diags_m = json.loads(out_m.getvalue())["diagnostics"]
            self.assertEqual(len([d for d in diags_m if d["code"] == "E660"]), 2)

        # L3: KeyboardInterrupt in run_web_tests_json is caught behind Exception Firewall
        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch("thaicode.testing.run_test_suite", side_effect=KeyboardInterrupt):
                res_kb = json.loads(run_web_tests_json("ให้ ก = 1\n", workspace_dir=tmpdir))
                self.assertFalse(res_kb["ok"])
                self.assertEqual(res_kb["diagnostics"][0]["code"], "THC-CLI-INTERRUPTED")

        # L4: thc - fmt reads stdin instead of dispatching to fmt; doctest rejects --timeout nan; ZWJ non-emoji parity
        out_st = io.StringIO()
        rc_st = cli_main(["-", "fmt"], stdin=io.StringIO("แสดง(7)\n"), stdout=out_st, stderr=io.StringIO(), environ={})
        self.assertEqual(rc_st, EXIT_OK)
        self.assertEqual(out_st.getvalue().strip(), "7")

        out_dt = io.StringIO()
        rc_dt = cli_main(["doctest", "--timeout", "nan", "docs/"], stdin=io.StringIO(""), stdout=out_dt, stderr=io.StringIO(), environ={})
        self.assertEqual(rc_dt, 64)

        self.assertEqual(list(iter_graphemes("ก\u200dข", _force_fallback=True)), ["ก\u200d", "ข"])
        self.assertEqual(list(iter_graphemes("👨\u200d👩\u200d👧\u200d👦", _force_fallback=True)), ["👨\u200d👩\u200d👧\u200d👦"])
        if HAS_NATIVE_ITER_GRAPHEMES:
            self.assertEqual(list(iter_graphemes("ก\u200dข", _force_fallback=False)), ["ก\u200d", "ข"])

    def test_r3_audit_m1_to_m5_and_l1_to_l4_regressions(self) -> None:
        # M1 & L2: Single leading backslash '\...' -> E626; empty '' from subdir -> E624
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            sub = root / "sub"
            sub.mkdir()
            (root / "a.thc").write_bytes("ให้ ก = 1\n".encode("utf-8"))
            # Two backslashes in .thc source -> single leading backslash '\a.thc' literal
            (sub / "bs.thc").write_bytes('นำเข้า "\\\\a.thc" เป็น ก\n'.encode("utf-8"))
            with self.assertRaises(LangV12Error) as c_bs:
                verify_static_import_graph(sub / "bs.thc", root_dir=root)
            self.assertEqual(c_bs.exception.code, "E626")

            (sub / "empty_imp.thc").write_bytes('นำเข้า "" เป็น ก\n'.encode("utf-8"))
            with self.assertRaises(LangV12Error) as c_em:
                verify_static_import_graph(sub / "empty_imp.thc", root_dir=root)
            self.assertEqual(c_em.exception.code, "E624")

            # L1: top-level lock = "frozen" (non-table) in thaicode.toml -> E601 (no AttributeError)
            (root / "thaicode.toml").write_text('lock = "frozen"\n[project]\nname = "app"\n', encoding="utf-8")
            with self.assertRaises(LangV12Error) as c_lk:
                load_project_manifest(root)
            self.assertEqual(c_lk.exception.code, "E601")

            # M2: Prefix alias pre-NFC WTT bad order -> E621; generate_lockfile bad WTT filename -> E621
            (root / "thaicode.toml").write_text('[project]\nname = "app"\n[aliases]\n"@ui" = "sub"\n', encoding="utf-8")
            manifest = load_project_manifest(root)
            (root / "use_alias.thc").write_bytes('นำเข้า "@ui/ก\u0e48\u0e38.thc" เป็น ก\n'.encode("utf-8"))
            with self.assertRaises(LangV12Error) as c_al:
                verify_static_import_graph(root / "use_alias.thc", root_dir=root, manifest=manifest)
            self.assertEqual(c_al.exception.code, "E621")

            # generate_lockfile on pre-NFC bad WTT filename
            with tempfile.TemporaryDirectory() as tmp2:
                r2 = Path(tmp2)
                (r2 / "ก\u0e48\u0e38.thc").write_bytes("ให้ ก = 1\n".encode("utf-8"))
                with self.assertRaises(LangV12Error) as c_gl:
                    generate_lockfile(r2)
                self.assertEqual(c_gl.exception.code, "E621")

        # M3: GroupingExpr + BinaryExpr mid-comment + nested right GroupingExpr/List/Call preserves order!
        for src in (
            "ให้ ก = (\n    1 // c_mid\n    + (\n        // c_inner\n        2\n    )\n)\n",
            "ให้ ก = (\n    [1] // c_mid\n    + [\n        2 // c_inner\n    ]\n)\n",
            "ให้ ก = (\n    1 // c_mid\n    + ฟ(\n        // c_inner\n        2\n    )\n)\n",
        ):
            r1 = format_source(src)
            r2 = format_source(r1.formatted)
            self.assertEqual(extract_comments(r1.formatted), extract_comments(src))
            self.assertEqual(r1.formatted.encode("utf-8"), r2.formatted.encode("utf-8"))

        # M4: Migrate does NOT rewrite `นิยาม แสดงผล(ก)` or variable `ให้ มิฉะนั้น = 10`
        safe_src = (
            "นิยาม แสดงผล(ก)\n"
            "    แสดง(ก)\n"
            "จบ\n"
            "ให้ มิฉะนั้น = 10\n"
            "ให้ ข = 1 + มิฉะนั้น + 2\n"
        )
        res_safe = migrate_source_bytes(safe_src.encode("utf-8"))
        self.assertFalse(res_safe.changed)

        # M5: --apply --dry-run rejected with Exit 64; --apply --diff returns Exit 0
        with tempfile.TemporaryDirectory() as tmpdir:
            f = Path(tmpdir) / "mig.thc"
            f.write_text('แสดงผล("hi")\n', encoding="utf-8", newline="\n")
            rc_bad = cli_main(["check", "--migrate", "--apply", "--dry-run", str(f)], stdin=io.StringIO(""), stdout=io.StringIO(), stderr=io.StringIO(), environ={})
            self.assertEqual(rc_bad, 64)
            self.assertEqual(f.read_text(encoding="utf-8"), 'แสดงผล("hi")\n')

            out_ad = io.StringIO()
            rc_ad = cli_main(["check", "--migrate", "--apply", "--diff", str(f)], stdin=io.StringIO(""), stdout=out_ad, stderr=io.StringIO(), environ={})
            self.assertEqual(rc_ad, EXIT_OK)
            self.assertEqual(f.read_text(encoding="utf-8"), 'แสดง("hi")\n')

        # L4: GB11 parity on double ZWJ, SpacingMark before ZWJ, and ©/®
        for sample in ("👨\u200d\u200d👩", "👨ำ\u200d👩", "©\u200d👩", "®\u200d👩", "🇹🇭\u200d👩"):
            fb = list(iter_graphemes(sample, _force_fallback=True))
            if HAS_NATIVE_ITER_GRAPHEMES:
                self.assertEqual(fb, list(iter_graphemes(sample, _force_fallback=False)), msg=f"GB11 mismatch on {sample!r}")

        # R4 L1: Formatter comments inside UnaryExpr, IndexExpr, and DictLiteralExpr k: // c1 \n v
        for r4_src in (
            'ให้ ด = {\n    "a": // c1\n    [\n        // c2\n        1\n    ]\n}\n',
            "ให้ ล = (\n    - // c1\n    (\n        // c2\n        1\n    )\n)\n",
            "ให้ ม = (\n    ไม่ // c1\n    (\n        // c2\n        จริง\n    )\n)\n",
            "ให้ น = (\n    ก[\n        // c1\n        0\n    ] + // c2\n    ข[\n        // c3\n        1\n    ]\n)\n",
        ):
            rf_a = format_source(r4_src)
            rf_b = format_source(rf_a.formatted)
            self.assertEqual(extract_comments(rf_a.formatted), extract_comments(r4_src))
            self.assertEqual(rf_a.formatted.encode("utf-8"), rf_b.formatted.encode("utf-8"))

    def test_r5_audit_l1_l2_and_neighboring_regressions(self) -> None:
        # L1: IndexAssignStmt, IndexExpr pre-bracket comments, GetAttrExpr, CallExpr, and FuncDecl multiline headers
        r5_cases = (
            "ก[\n    // c1\n    0\n] = 1 // c2\n",
            "ก[ // c1\n    0\n] = [\n    // c2\n    1\n]\n",
            "ก[\n    // c1\n    0\n] = 1\n",
            "ให้ น = (\n    ก // c1\n    [\n        // c2\n        0\n    ]\n)\n",
            "ให้ อ = (\n    ม // c1\n    . // c2\n    ค่า\n)\n",
            "ให้ ล = [\n    ม // c1\n    .ค่า,\n    // c2\n    1\n]\n",
            "ให้ ค = ก[\n    // c1\n    0\n]()\n",
            "ให้ ค2 = ก[\n    // c1\n    0\n](1)\n",
            "ให้ ค3 = (\n    ฟ // c1\n    (\n        // c2\n        1\n    )\n)\n",
            "นิยาม ฟ(\n    // c1\n    ก,\n    ข // c2\n) // c3\n    คืนค่า ก + ข\nจบ\n",
            "นิยาม ว(\n    // c1\n)\n    คืนค่า 1\nจบ\n",
        )
        for src in r5_cases:
            for width in (80, 20, 10):
                r1 = format_source(src, max_width=width)
                r2 = format_source(r1.formatted, max_width=width)
                self.assertEqual(
                    extract_comments(r1.formatted),
                    extract_comments(src),
                    msg=f"Comment loss/reorder at width={width} for:\n{src}\nGot:\n{r1.formatted}",
                )
                self.assertEqual(
                    r1.formatted.encode("utf-8"),
                    r2.formatted.encode("utf-8"),
                    msg=f"Not idempotent at width={width} for:\n{src}\nPass1:\n{r1.formatted}\nPass2:\n{r2.formatted}",
                )

        # L2: UAX #29 GB11 exact Extended_Pictographic parity (excludes RI, Emoji Modifiers, non-emoji So)
        for sample in (
            "👩\u200d🇹🇭",
            "👨\u200d🏻\u200d👩",
            "👨🏻\u200d👩",
            "🇹🇭\u200d👩",
            "①\u200d👩",
            "Ⓐ\u200d👩",
            "™\u200d👩",
            "©\u200d👩",
            "®\u200d👩",
            "👩\u200d🇹",
            "🇹🇭🇹🇭",
            "น้ำ",
            "ก\u0e48\u0e34",
        ):
            fb = list(iter_graphemes(sample, _force_fallback=True))
            if HAS_NATIVE_ITER_GRAPHEMES:
                nat = list(iter_graphemes(sample, _force_fallback=False))
                self.assertEqual(fb, nat, msg=f"GB11 parity mismatch on {sample!r}: fb={fb} nat={nat}")
        self.assertEqual(list(iter_graphemes("👩\u200d🇹🇭", _force_fallback=True)), ["👩\u200d", "🇹🇭"])
        self.assertEqual(list(iter_graphemes("👨\u200d🏻\u200d👩", _force_fallback=True)), ["👨\u200d🏻\u200d", "👩"])

        # R6 L1: CR-only (\r) and CRLF (\r\n) FuncDecl single-line & multiline headers
        for eol in ("\r", "\r\n", "\n"):
            for tmpl in (
                "ให้ ก = 1{e}นิยาม ฟ() // c1{e}    // c2{e}    คืนค่า ก{e}จบ{e}",
                "นิยาม ฟ({e}    // c1{e}    ก{e}) // c2{e}    // c3{e}    คืนค่า ก{e}จบ{e}",
                "ให้ ก = 1{e}นิยาม ฟ() // c1{e}    คืนค่า ก{e}จบ{e}",
            ):
                cr_src = tmpl.format(e=eol)
                for mode in ("lf", "preserve"):
                    rf1 = format_source(cr_src, eol_mode=mode)
                    rf2 = format_source(rf1.formatted, eol_mode=mode)
                    self.assertEqual(extract_comments(rf1.formatted), extract_comments(cr_src))
                    self.assertEqual(rf1.formatted.encode("utf-8"), rf2.formatted.encode("utf-8"))
                    # Verify // c1 stays attached to header (not moved to EOF)
                    if "// c1" in cr_src and "// c2" not in cr_src:
                        self.assertIn("นิยาม ฟ() // c1", rf1.formatted)


if __name__ == "__main__":
    unittest.main()
