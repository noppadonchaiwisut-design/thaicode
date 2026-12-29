"""Comprehensive unittest suite for ThaiCode v0.3 Stage 4 (Module System)."""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
from pathlib import Path

from thaicode import (
    EXIT_RUNTIME_ERROR,
    Evaluator,
    FileSourceLoader,
    LangImportError,
    LangRuntimeError,
    ModuleRegistry,
    ModuleState,
    ThaiCodeModule,
    parse_source,
    run_source,
)


def _write_utf8(path: Path, text: str, *, bom: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoding = "utf-8-sig" if bom else "utf-8"
    path.write_text(text, encoding=encoding)
    return path


class TestModuleImportsAndIsolation(unittest.TestCase):
    """Tests for Qualified/Selective imports, Namespace Isolation, Closures, and E407."""

    def test_qualified_import_and_subdirectory_caller_relative(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_utf8(
                root / "คณิต.thc",
                "\n".join(
                    [
                        "ให้ พาย = 3.14",
                        "นิยาม บวก(ก, ข)",
                        "    คืนค่า ก + ข",
                        "จบ",
                    ]
                ),
            )
            _write_utf8(
                root / "ย่อย" / "ฐาน.thc",
                "ให้ ค่าคงที่ = 100\n",
            )
            # Subdirectory module imports sibling relative to caller_file.parent
            _write_utf8(
                root / "ย่อย" / "สูตร.thc",
                "\n".join(
                    [
                        'นำเข้า "ฐาน.thc" เป็น ฐาน',
                        "นิยาม เพิ่มร้อย(x)",
                        "    คืนค่า x + ฐาน.ค่าคงที่",
                        "จบ",
                    ]
                ),
            )
            main_file = _write_utf8(
                root / "หลัก.thc",
                "\n".join(
                    [
                        'นำเข้า "คณิต.thc" เป็น คณิต',
                        'นำเข้า "ย่อย/สูตร.thc" เป็น สูตร',
                        "แสดง(คณิต.พาย, คณิต.บวก(2, 3), สูตร.เพิ่มร้อย(7))",
                    ]
                ),
            )
            buf = io.StringIO()
            run_source(
                main_file.read_text(encoding="utf-8"),
                filename=str(main_file),
                output=buf,
                project_root=root,
                current_file=main_file,
            )
            self.assertEqual(buf.getvalue(), "3.14 5 107\n")

    def test_selective_import_alias_atomic_binding_and_e407(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_utf8(
                root / "คณิต.thc",
                "\n".join(
                    [
                        "ให้ _ลับ = 999",
                        "นิยาม บวก(ก, ข)",
                        "    คืนค่า ก + ข",
                        "จบ",
                        "นิยาม ลบ(ก, ข)",
                        "    คืนค่า ก - ข",
                        "จบ",
                    ]
                ),
            )
            main_file = root / "หลัก.thc"
            buf = io.StringIO()
            run_source(
                '\nจาก "คณิต.thc" นำเข้า บวก, ลบ เป็น ลบเลข\nแสดง(บวก(4, 5), ลบเลข(9, 2))\n',
                output=buf,
                project_root=root,
                current_file=main_file,
            )
            self.assertEqual(buf.getvalue(), "9 7\n")

            # Private member, missing member, and name collision all raise E407
            e407_cases = [
                ("private_from_import", 'จาก "คณิต.thc" นำเข้า _ลับ'),
                ("missing_from_import", 'จาก "คณิต.thc" นำเข้า ไม่มี'),
                ("private_getattr", 'นำเข้า "คณิต.thc" เป็น คณิต\nแสดง(คณิต._ลับ)'),
                ("missing_getattr", 'นำเข้า "คณิต.thc" เป็น คณิต\nแสดง(คณิต.คูณ)'),
                ("qualified_collision", 'ให้ คณิต = 1\nนำเข้า "คณิต.thc" เป็น คณิต'),
                ("selective_collision", 'ให้ บวก = 1\nจาก "คณิต.thc" นำเข้า บวก'),
            ]
            for label, src in e407_cases:
                with self.subTest(case=label):
                    with self.assertRaises(LangImportError) as ctx:
                        run_source(src, project_root=root, current_file=main_file)
                    self.assertEqual(
                        (ctx.exception.phase, ctx.exception.code, ctx.exception.exit_code),
                        ("IMPORT", "E407", EXIT_RUNTIME_ERROR),
                    )

            # Atomic binding: if the 2nd item fails, the 1st item must NOT be bound
            ev = Evaluator(output=io.StringIO(), project_root=root, current_file=main_file)
            with self.assertRaises(LangImportError) as ctx_atomic:
                ev.evaluate(parse_source('จาก "คณิต.thc" นำเข้า บวก, ไม่มี'))
            self.assertEqual(ctx_atomic.exception.code, "E407")
            self.assertNotIn("บวก", ev.global_env.values)

    def test_namespace_isolation_and_closure_over_private_module_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_utf8(
                root / "ตัวนับ.thc",
                "\n".join(
                    [
                        "ให้ _ยอด = 10",
                        "นิยาม _ช่วย(น)",
                        "    คืนค่า น * 2",
                        "จบ",
                        "นิยาม เพิ่ม(ขั้น)",
                        "    _ยอด = _ยอด + _ช่วย(ขั้น)",
                        "    คืนค่า _ยอด",
                        "จบ",
                    ]
                ),
            )
            # Child module must NOT see caller's top-level variable
            _write_utf8(
                root / "แอบอ่าน.thc",
                "แสดง(ตัวแปรหลัก)\n",
            )
            main_file = _write_utf8(
                root / "หลัก.thc",
                "\n".join(
                    [
                        "ให้ _ยอด = 9999",
                        'นำเข้า "ตัวนับ.thc" เป็น นับ',
                        "แสดง(นับ.เพิ่ม(1), นับ.เพิ่ม(2), _ยอด)",
                    ]
                ),
            )
            buf = io.StringIO()
            run_source(
                main_file.read_text(encoding="utf-8"),
                output=buf,
                project_root=root,
                current_file=main_file,
            )
            # Child _ยอด: 10 -> 12 -> 16; caller _ยอด stays 9999
            self.assertEqual(buf.getvalue(), "12 16 9999\n")

            with self.assertRaises(LangRuntimeError) as ctx_iso:
                run_source(
                    'ให้ ตัวแปรหลัก = 42\nนำเข้า "แอบอ่าน.thc" เป็น แอบ',
                    project_root=root,
                    current_file=main_file,
                )
            self.assertEqual(ctx_iso.exception.code, "E301")


class TestLifecycleDiamondCircularAndRollback(unittest.TestCase):
    """Tests for Diamond Dependency, Fail-Fast Circular Import (E403), and Rollback."""

    def test_diamond_dependency_evaluates_base_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_utf8(
                root / "ฐาน.thc",
                'แสดง("โหลดฐาน")\nให้ ค่าฐาน = 7\n',
            )
            _write_utf8(
                root / "ก.thc",
                'นำเข้า "ฐาน.thc" เป็น ฐาน\nให้ ค่าก = ฐาน.ค่าฐาน + 1\n',
            )
            _write_utf8(
                root / "ข.thc",
                'นำเข้า "ฐาน.thc" เป็น ฐาน\nให้ ค่าข = ฐาน.ค่าฐาน + 2\n',
            )
            main_file = _write_utf8(
                root / "หลัก.thc",
                "\n".join(
                    [
                        'นำเข้า "ก.thc" เป็น ก',
                        'นำเข้า "ข.thc" เป็น ข',
                        "แสดง(ก.ค่าก, ข.ค่าข)",
                    ]
                ),
            )
            buf = io.StringIO()
            run_source(
                main_file.read_text(encoding="utf-8"),
                output=buf,
                project_root=root,
                current_file=main_file,
            )
            self.assertEqual(buf.getvalue(), "โหลดฐาน\n8 9\n")

    def test_fail_fast_circular_import_direct_two_hop_and_trimmed_chain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Direct self-import: ตนเอง -> ตนเอง
            _write_utf8(root / "ตนเอง.thc", 'นำเข้า "ตนเอง.thc" เป็น ตนเอง\n')
            main_file = _write_utf8(root / "หลัก.thc", 'นำเข้า "ตนเอง.thc" เป็น ตนเอง\n')
            with self.assertRaises(LangImportError) as ctx_self:
                run_source(
                    main_file.read_text(encoding="utf-8"),
                    project_root=root,
                    current_file=main_file,
                )
            self.assertEqual(ctx_self.exception.code, "E403")
            self.assertIn("ตนเอง.thc -> ตนเอง.thc", ctx_self.exception.message)
            self.assertNotIn("หลัก.thc", ctx_self.exception.message)

            # 2. Two-hop: ก -> ข -> ก
            _write_utf8(root / "ก.thc", 'นำเข้า "ข.thc" เป็น ข\n')
            _write_utf8(root / "ข.thc", 'นำเข้า "ก.thc" เป็น ก\n')
            with self.assertRaises(LangImportError) as ctx_two:
                run_source(
                    'นำเข้า "ก.thc" เป็น ก\n',
                    project_root=root,
                    current_file=main_file,
                )
            self.assertEqual(ctx_two.exception.code, "E403")
            self.assertIn("ก.thc -> ข.thc -> ก.thc", ctx_two.exception.message)
            self.assertNotIn("หลัก.thc", ctx_two.exception.message)

            # 3. Multi-hop with entry file prefix trimmed: หลัก -> ม1 -> ม2 -> ม3 -> ม1
            _write_utf8(root / "ม1.thc", 'นำเข้า "ม2.thc" เป็น ม2\n')
            _write_utf8(root / "ม2.thc", 'นำเข้า "ม3.thc" เป็น ม3\n')
            _write_utf8(root / "ม3.thc", 'นำเข้า "ม1.thc" เป็น ม1\n')
            with self.assertRaises(LangImportError) as ctx_multi:
                run_source(
                    'นำเข้า "ม1.thc" เป็น ม1\n',
                    project_root=root,
                    current_file=main_file,
                )
            self.assertEqual(ctx_multi.exception.code, "E403")
            self.assertIn("ม1.thc -> ม2.thc -> ม3.thc -> ม1.thc", ctx_multi.exception.message)
            self.assertNotIn("หลัก.thc", ctx_multi.exception.message)

    def test_rollback_in_repl_preserves_loaded_deps_and_allows_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_utf8(root / "ดี.thc", 'แสดง("โหลดดี")\nให้ ค่า = 10\n')
            broken = _write_utf8(
                root / "เสีย.thc",
                'นำเข้า "ดี.thc" เป็น ดี\nให้ ผล = ดี.ค่า / 0\n',
            )
            buf = io.StringIO()
            ev = Evaluator(output=buf, is_repl=True, project_root=root)

            # First import fails inside เสีย.thc (E303) after ดี.thc succeeded
            with self.assertRaises(LangRuntimeError) as ctx_err:
                ev.evaluate(parse_source('นำเข้า "เสีย.thc" เป็น เสีย'))
            self.assertEqual(ctx_err.exception.code, "E303")
            self.assertEqual(ctx_err.exception.source_filename, "เสีย.thc")
            self.assertEqual(ev.module_registry._load_stack, [])
            # ดี.thc stays LOADED; เสีย.thc was rolled back
            loaded_names = {
                rec.display_name
                for rec in ev.module_registry._records.values()
                if rec.state is ModuleState.LOADED
            }
            self.assertEqual(loaded_names, {"ดี.thc"})

            # Fix เสีย.thc and re-import in the same REPL session
            _write_utf8(broken, 'นำเข้า "ดี.thc" เป็น ดี\nให้ ผล = ดี.ค่า * 3\n')
            ev.evaluate(parse_source('นำเข้า "เสีย.thc" เป็น เสีย'))
            ev.evaluate(parse_source("แสดง(เสีย.ผล)"))
            # "โหลดดี" printed only once (cached), then 30
            self.assertEqual(buf.getvalue(), "โหลดดี\n30\n")


class TestPathSecurityNTFSAndModuleType(unittest.TestCase):
    """Tests for Windows path security, NTFS dedup, UTF-8-SIG/CP874, module type, and stdlib hook."""

    def test_windows_path_security_and_extension_guards(self) -> None:
        with tempfile.TemporaryDirectory() as outer_tmp:
            outer = Path(outer_tmp)
            proj = outer / "proj"
            sibling = outer / "proj_secret"
            proj.mkdir()
            sibling.mkdir()

            _write_utf8(outer / "นอก.thc", "ให้ x = 1\n")
            _write_utf8(sibling / "ลับ.thc", "ให้ x = 2\n")
            _write_utf8(proj / "ลับ.env", "API_KEY=secret\n")
            _write_utf8(proj / "โน้ต.txt", "hello\n")
            (proj / "โฟลเดอร์").mkdir()
            main_file = _write_utf8(proj / "หลัก.thc", "")

            e402_specifiers = [
                "",
                "   ",
                r"C:\Windows\win.thc",
                "C:คณิต.thc",
                r"\\server\share\mod.thc",
                "/etc/passwd",
                "../นอก.thc",
                "../ไม่มีจริง.thc",
                "../proj_secret/ลับ.thc",
            ]
            for spec in e402_specifiers:
                with self.subTest(spec=spec):
                    with self.assertRaises(LangImportError) as ctx:
                        run_source(
                            f'นำเข้า {spec!r} เป็น ก',
                            project_root=proj,
                            current_file=main_file,
                        )
                    self.assertEqual(ctx.exception.code, "E402")

            # NUL character in specifier via ThaiCode \u0000 escape and direct loader check -> E402
            with self.assertRaises(LangImportError) as ctx_nul:
                run_source(
                    r'นำเข้า "ก\u0000.thc" เป็น ก',
                    project_root=proj,
                    current_file=main_file,
                )
            self.assertEqual(ctx_nul.exception.code, "E402")
            loader = FileSourceLoader(proj)
            with self.assertRaises(LangImportError) as ctx_nul_direct:
                loader.resolve_path(
                    "ก\x00.thc",
                    caller_file=main_file,
                    span=parse_source('นำเข้า "ก.thc" เป็น ก').statements[0].span,
                )
            self.assertEqual(ctx_nul_direct.exception.code, "E402")

            for bad_ext in ("ลับ.env", "โน้ต.txt"):
                with self.subTest(bad_ext=bad_ext):
                    with self.assertRaises(LangImportError) as ctx:
                        run_source(
                            f'นำเข้า "{bad_ext}" เป็น ก',
                            project_root=proj,
                            current_file=main_file,
                        )
                    self.assertEqual(ctx.exception.code, "E406")

            for missing_or_dir in ("ไม่มี.thc", "โฟลเดอร์"):
                with self.subTest(missing_or_dir=missing_or_dir):
                    with self.assertRaises(LangImportError) as ctx:
                        run_source(
                            f'นำเข้า "{missing_or_dir}" เป็น ก',
                            project_root=proj,
                            current_file=main_file,
                        )
                    self.assertEqual(ctx.exception.code, "E401")

    @unittest.skipUnless(sys.platform == "win32", "Requires case-insensitive Windows NTFS filesystem")
    def test_ntfs_case_dedup_thai_nfc_bom_and_cp874_e404(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_utf8(root / "Math.thc", 'แสดง("รันMath")\nให้ ค่า = 42\n', bom=True)
            # Thai filename with SARA AM (NFC)
            _write_utf8(root / "คำนวณ.thc", "ให้ ผล = 88\n")
            # Invalid UTF-8 (CP874 bytes for Thai text)
            (root / "เก่า.thc").write_bytes("ให้ ก = 'สวัสดี'\n".encode("cp874"))
            main_file = _write_utf8(root / "หลัก.thc", "")

            # Import Math.thc and math.thc -> deduplicated to 1 execution on Windows NTFS
            buf = io.StringIO()
            run_source(
                "\n".join(
                    [
                        'นำเข้า "Math.thc" เป็น ม1',
                        'นำเข้า "math.thc" เป็น ม2',
                        'นำเข้า "คำนวณ.thc" เป็น คำนวณ',
                        "แสดง(ม1 == ม2, ม1.ค่า, ม2.ค่า, คำนวณ.ผล)",
                    ]
                ),
                output=buf,
                project_root=root,
                current_file=main_file,
            )
            self.assertEqual(buf.getvalue(), "รันMath\nจริง 42 42 88\n")

            # CP874 file -> E404
            with self.assertRaises(LangImportError) as ctx_cp:
                run_source(
                    'นำเข้า "เก่า.thc" เป็น เก่า',
                    project_root=root,
                    current_file=main_file,
                )
            self.assertEqual(ctx_cp.exception.code, "E404")

    def test_module_type_repr_unhashable_in_thaidict_and_stdlib_hook(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_utf8(root / "คณิต.thc", "ให้ พาย = 3.14\n")
            main_file = _write_utf8(root / "หลัก.thc", "")

            buf = io.StringIO()
            run_source(
                "\n".join(
                    [
                        'นำเข้า "คณิต.thc" เป็น คณิต',
                        'แสดง(ชนิด(คณิต), ตรวจชนิด(คณิต, "โมดูล"), ข้อความ(คณิต))',
                    ]
                ),
                output=buf,
                project_root=root,
                current_file=main_file,
            )
            self.assertEqual(
                buf.getvalue(),
                "โมดูล <โมดูล 'คณิต.thc'> <โมดูล 'คณิต.thc'>\n",
            )

            # Module exports are frozen (PEP 814 frozendict on Py3.15+, MappingProxyType on Py3.14) and unhashable
            from thaicode._compat import HAS_NATIVE_FROZENDICT, is_frozen_dict

            ev = Evaluator(output=io.StringIO(), project_root=root, current_file=main_file)
            ev.evaluate(parse_source('นำเข้า "คณิต.thc" เป็น คณิต'))
            mod = ev.global_env.values["คณิต"]
            self.assertIsInstance(mod, ThaiCodeModule)
            self.assertTrue(is_frozen_dict(mod.exports))
            if HAS_NATIVE_FROZENDICT:
                self.assertIsInstance(mod.exports, frozendict)  # type: ignore[name-defined]
            with self.assertRaises(TypeError):
                hash(mod)

            # Using module as ThaiDict key -> E302
            with self.assertRaises(LangRuntimeError) as ctx_key:
                run_source(
                    'นำเข้า "คณิต.thc" เป็น คณิต\nให้ พจ = {คณิต: 1}',
                    project_root=root,
                    current_file=main_file,
                )
            self.assertEqual(ctx_key.exception.code, "E302")

            # Using '.' on non-module -> E302
            with self.assertRaises(LangRuntimeError) as ctx_dot:
                run_source("ให้ x = 123\nแสดง(x.ก)")
            self.assertEqual(ctx_dot.exception.code, "E302")

            # Reserved "มาตรฐาน/..." prefix -> E401 without reading disk for unknown names
            # Even if a file named "มาตรฐาน/ไม่มีจริง.thc" exists on disk!
            _write_utf8(root / "มาตรฐาน" / "ไม่มีจริง.thc", "ให้ ปลอม = 1\n")
            with self.assertRaises(LangImportError) as ctx_std:
                run_source(
                    'นำเข้า "มาตรฐาน/ไม่มีจริง" เป็น ไม่มีจริง',
                    project_root=root,
                    current_file=main_file,
                )
            self.assertEqual(ctx_std.exception.code, "E401")
            self.assertIn("มาตรฐาน/ไม่มีจริง", ctx_std.exception.message)

            # Custom builtin_modules hook works for future v0.4.0 stdlib modules
            fake_baht = ThaiCodeModule("มาตรฐาน/เงินบาท", {"หน่วย": "บาท"})
            reg = ModuleRegistry(
                loader=FileSourceLoader(root),
                builtin_modules={"มาตรฐาน/เงินบาท": fake_baht},
            )
            buf_std = io.StringIO()
            run_source(
                'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nแสดง(เงิน.หน่วย)',
                output=buf_std,
                module_registry=reg,
                current_file=main_file,
            )
            self.assertEqual(buf_std.getvalue(), "บาท\n")


if __name__ == "__main__":
    unittest.main()
