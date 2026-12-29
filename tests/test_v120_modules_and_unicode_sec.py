"""Tests for ThaiCode v1.2.0 M4: Modules/Lockfile, 3-Color DFS, Unicode 17 WTT 2.0 & Homoglyph."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from thaicode.diagnostics import LangV12Error
from thaicode.project_lock import (
    generate_lockfile,
    load_lockfile,
    load_project_manifest,
    read_and_verify_locked_module,
    serialize_lockfile,
    verify_static_import_graph,
)
from thaicode.unicode_security import (
    FORBIDDEN_CF_CHARS,
    UCD_SOURCE_VERSION,
    WTT_CP_MATRIX,
    check_project_collisions,
    check_script_mixing,
    thai_skeleton,
    validate_ntfs_module_path,
    validate_wtt2_strict,
    wtt_transition,
)


class TestV120ModulesAndUnicodeSecurity(unittest.TestCase):
    def test_wtt2_17x17_matrix_exact_tallies_and_rules(self) -> None:
        self.assertTrue(UCD_SOURCE_VERSION)
        self.assertEqual(len(WTT_CP_MATRIX), 17)
        counts = {"X": 0, "A": 0, "S": 0, "C": 0, "R": 0}
        for row in WTT_CP_MATRIX:
            self.assertEqual(len(row), 17)
            for cell in row:
                counts[cell] += 1
        self.assertEqual(sum(counts.values()), 289)
        self.assertEqual(counts, {"X": 17, "A": 73, "S": 29, "C": 18, "R": 152})

        # CP(LV, LV) = S blocks double SARA E (เเ)
        self.assertEqual(wtt_transition("เ", "เ"), "S")
        with self.assertRaises(LangV12Error) as ctx_lv:
            validate_wtt2_strict("เเม่")
        self.assertEqual(ctx_lv.exception.code, "E621")

        # Rejects ก+่+ิ and ก+่+ุ BEFORE NFC
        for bad in ("ก\u0e48\u0e34", "ก\u0e48\u0e38"):
            with self.assertRaises(LangV12Error) as ctx:
                validate_wtt2_strict(bad)
            self.assertEqual(ctx.exception.code, "E621")

        # Rejects decomposed SARA AM (U+0E4D + U+0E32)
        with self.assertRaises(LangV12Error) as ctx_am:
            validate_wtt2_strict("ก\u0e4d\u0e32")
        self.assertEqual(ctx_am.exception.code, "E625")

        # Accepts valid canonical Thai words
        self.assertEqual(validate_wtt2_strict("น้ำ"), "น้ำ")
        self.assertEqual(validate_wtt2_strict("ปุ่ม"), "ปุ่ม")
        self.assertEqual(validate_wtt2_strict("คำนวณ"), "คำนวณ")

    def test_cf_bidi_15_chars_ntfs_rules_script_mixing_and_homoglyph(self) -> None:
        self.assertEqual(len(FORBIDDEN_CF_CHARS), 15)
        for ch in FORBIDDEN_CF_CHARS:
            with self.assertRaises(LangV12Error) as ctx:
                validate_ntfs_module_path(f"mod{ch}.thc")
            self.assertEqual(ctx.exception.code, "E620")

        # NTFS forbidden rules: reserved names including superscripts, 8.3, trailing dot/space, UNC
        for bad_path, exp_code in (
            ("CON.thc", "E624"),
            ("COM\u00b9.thc", "E624"),
            ("LPT\u00b2.thc", "E624"),
            ("PROGRA~1.thc", "E624"),
            ("foo .thc", "E624"),
            ("foo.", "E624"),
            ("../escape.thc", "E626"),
            ("\\\\.\\pipe\\x.thc", "E626"),
            ("C:/abs.thc", "E626"),
        ):
            with self.assertRaises(LangV12Error, msg=bad_path) as ctx:
                validate_ntfs_module_path(bad_path)
            self.assertEqual(ctx.exception.code, exp_code)

        # Script mixing: allows {Latn, Thai} for identifiers, blocks {Thai, Lao}, 1 script per module segment
        self.assertEqual(check_script_mixing("ยอดรวม_total", is_module_segment=False), {"Thai", "Latn"})
        with self.assertRaises(LangV12Error) as ctx_tl:
            check_script_mixing("ກำนวณ", is_module_segment=False)
        self.assertEqual(ctx_tl.exception.code, "E622")
        with self.assertRaises(LangV12Error) as ctx_seg:
            check_script_mixing("ยอดรวม_total", is_module_segment=True)
        self.assertEqual(ctx_seg.exception.code, "E622")

        # Skeleton collision: Lao visual equivalents collide with Thai counterparts
        self.assertEqual(thai_skeleton("ຄຳນວນ"), thai_skeleton("คำนวน"))
        self.assertEqual(thai_skeleton("ກຳ"), thai_skeleton("กำ"))
        with self.assertRaises(LangV12Error) as ctx_col:
            check_project_collisions(["คำนวน.thc", "ຄຳນວນ.thc"])
        self.assertEqual(ctx_col.exception.code, "E623")

        # Distinct active Thai consonants MUST NOT collide (no false positives!)
        check_project_collisions(["ดึง.thc", "ตึง.thc", "พัง.thc", "ผัง.thc", "ฝัน.thc", "ฟัน.thc", "ฎีกา.thc", "ฏีกา.thc"])

    def test_manifest_lockfile_frozen_drift_and_3color_dfs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "thaicode.toml").write_text(
                '[project]\nname = "ร้านค้า"\nversion = "1.0.0"\n\n[aliases]\n"@utils" = "lib"\n',
                encoding="utf-8",
            )
            (root / "lib").mkdir()
            (root / "lib" / "helper.thc").write_bytes("ให้ ค่า = 10\n".encode("utf-8"))
            (root / "main.thc").write_bytes('นำเข้า "@utils/helper.thc" เป็น ช\nแสดง(ช.ค่า)\n'.encode("utf-8"))

            manifest = load_project_manifest(root)
            self.assertEqual(manifest.name, "ร้านค้า")
            self.assertEqual(manifest.lock_mode, "frozen")

            lock = generate_lockfile(root)
            lock_text = serialize_lockfile(lock)
            self.assertNotIn("\r\n", lock_text)
            (root / "thaicode.lock").write_bytes(lock_text.encode("utf-8"))

            loaded = load_lockfile(root / "thaicode.lock")
            self.assertEqual(loaded, lock)

            # Static 3-Color DFS passes on acyclic graph with frozen lockfile
            order = verify_static_import_graph(root / "main.thc", root_dir=root, manifest=manifest, lock=loaded)
            self.assertEqual(order, ["lib/helper.thc", "main.thc"])

            # CRLF drift -> E602 in frozen mode
            (root / "lib" / "helper.thc").write_bytes("ให้ ค่า = 10\r\n".encode("utf-8"))
            with self.assertRaises(LangV12Error) as ctx_crlf:
                read_and_verify_locked_module(root, "lib/helper.thc", loaded)
            self.assertEqual(ctx_crlf.exception.code, "E602")

            # BOM injection -> E602
            (root / "lib" / "helper.thc").write_bytes(b"\xef\xbb\xbf" + "ให้ ค่า = 10\n".encode("utf-8"))
            with self.assertRaises(LangV12Error) as ctx_bom:
                read_and_verify_locked_module(root, "lib/helper.thc", loaded)
            self.assertEqual(ctx_bom.exception.code, "E602")

            # Unregistered module in frozen mode -> E603
            (root / "rogue.thc").write_bytes("ให้ ก = 1\n".encode("utf-8"))
            with self.assertRaises(LangV12Error) as ctx_rogue:
                read_and_verify_locked_module(root, "rogue.thc", loaded)
            self.assertEqual(ctx_rogue.exception.code, "E603")

            # Shadowing มาตรฐาน/* in thaicode.toml -> E604
            (root / "thaicode.toml").write_text(
                '[project]\nname = "ok"\n[aliases]\n"มาตรฐาน/เว็บ" = "lib"\n',
                encoding="utf-8",
            )
            with self.assertRaises(LangV12Error) as ctx_sh:
                load_project_manifest(root)
            self.assertEqual(ctx_sh.exception.code, "E604")

    def test_3color_dfs_rejects_circular_import_before_eval(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "a.thc").write_bytes('นำเข้า "./b.thc" เป็น ข\n'.encode("utf-8"))
            (root / "b.thc").write_bytes('นำเข้า "./a.thc" เป็น ก\n'.encode("utf-8"))
            with self.assertRaises(LangV12Error) as ctx:
                verify_static_import_graph(root / "a.thc", root_dir=root)
            self.assertEqual(ctx.exception.code, "E605")
            self.assertIn("a.thc -> b.thc -> a.thc", ctx.exception.message)


if __name__ == "__main__":
    unittest.main()
