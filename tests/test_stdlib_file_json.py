"""Unit and integration tests for ``มาตรฐาน/ไฟล์`` and ``มาตรฐาน/JSON`` (ThaiCode v0.4)."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from thaicode.diagnostics import LangRuntimeError, LangStdlibError
from thaicode.environment import ThaiDict
from thaicode.evaluator import Evaluator
from thaicode.module_loader import ModuleRegistry
from thaicode.parser import parse_source
from thaicode.stdlib.fs_adapter import LocalTextFileAdapter
from thaicode.stdlib.mod_file import MODULE_NAME_FILE, create_file_module
from thaicode.stdlib.mod_json import MODULE_NAME_JSON, create_json_module


def _run_with_file_json_modules(source: str, root: Path) -> tuple[Evaluator, str]:
    buf = io.StringIO()
    adapter = LocalTextFileAdapter(root)
    registry = ModuleRegistry(
        project_root=root,
        builtin_modules={
            MODULE_NAME_FILE: create_file_module(adapter),
            MODULE_NAME_JSON: create_json_module(adapter),
        },
    )
    evaluator = Evaluator(
        output=buf,
        project_root=root,
        module_registry=registry,
    )
    program = parse_source(source)
    evaluator.evaluate(program)
    return evaluator, buf.getvalue()


class TestStdlibFileModule(unittest.TestCase):
    """Tests for ``มาตรฐาน/ไฟล์`` (UTF-8 BOM, overwrite guard, Win32 safety, CP874)."""

    def test_read_utf8_bom_write_no_bom_exists_and_append(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Create a Thai file with UTF-8 BOM on disk
            (root / "bom.txt").write_bytes("\ufeffสวัสดีไทยโค้ด\n".encode("utf-8"))

            src = """
นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์
ให้ ข้อความเดิม = ไฟล์.อ่านข้อความ("bom.txt")
ให้ เก็บ_bom = ไฟล์.อ่านข้อความ("bom.txt", { "ล้าง_BOM": เท็จ })
ให้ มีเดิม = ไฟล์.มีไฟล์("bom.txt")
ให้ มีใหม่ก่อน = ไฟล์.มีไฟล์("ย่อย/ออก.txt")
ให้ พาธที่เขียน = ไฟล์.เขียนข้อความ("ย่อย/ออก.txt", "บรรทัด 1\\n", { "สร้างโฟลเดอร์": จริง })
ให้ พาธต่อท้าย = ไฟล์.ต่อท้ายข้อความ("ย่อย/ออก.txt", "บรรทัด 2\\n")
ให้ ผลรวม = ไฟล์.อ่านข้อความ("ย่อย/ออก.txt")
ให้ พาธเขียนทับ = ไฟล์.เขียนข้อความ("ย่อย/ออก.txt", "แทนที่แล้ว", { "เขียนทับ": จริง })
ให้ หลังทับ = ไฟล์.อ่านข้อความ("ย่อย/ออก.txt")
"""
            ev, _ = _run_with_file_json_modules(src, root)
            g = ev.global_env.values
            self.assertEqual(g["ข้อความเดิม"], "สวัสดีไทยโค้ด\n")
            self.assertTrue(g["เก็บ_bom"].startswith("\ufeff"))
            self.assertIs(g["มีเดิม"], True)
            self.assertIs(g["มีใหม่ก่อน"], False)
            self.assertEqual(g["พาธที่เขียน"], "ย่อย/ออก.txt")
            self.assertEqual(g["พาธต่อท้าย"], "ย่อย/ออก.txt")
            self.assertEqual(g["ผลรวม"], "บรรทัด 1\nบรรทัด 2\n")
            self.assertEqual(g["พาธเขียนทับ"], "ย่อย/ออก.txt")
            self.assertEqual(g["หลังทับ"], "แทนที่แล้ว")

            # Verify written file has NO UTF-8 BOM and uses LF newlines
            raw_bytes = (root / "ย่อย" / "ออก.txt").read_bytes()
            self.assertFalse(raw_bytes.startswith(b"\xef\xbb\xbf"))
            self.assertEqual(raw_bytes, "แทนที่แล้ว".encode("utf-8"))

    def test_overwrite_default_false_raises_e502(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "exist.txt").write_text("เดิม", encoding="utf-8")
            src = """
นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์
ไฟล์.เขียนข้อความ("exist.txt", "ใหม่")
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(src, root)
            self.assertEqual(ctx.exception.code, "E502")
            self.assertEqual(ctx.exception.phase, "STDLIB")
            self.assertEqual(ctx.exception.exit_code, 65)
            self.assertEqual((root / "exist.txt").read_text(encoding="utf-8"), "เดิม")

    def test_append_without_create_raises_e502_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = """
นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์
ไฟล์.ต่อท้ายข้อความ("missing.txt", "ข้อมูล", { "สร้างใหม่ถ้าไม่มี": เท็จ })
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(src, root)
            self.assertEqual(ctx.exception.code, "E502")

    def test_safe_path_with_sub_base_and_must_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "data" / "ok.txt").write_text("ดี", encoding="utf-8")

            src = """
นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์
ให้ พาธ = ไฟล์.ตรวจเส้นทางปลอดภัย("ok.txt", { "โฟลเดอร์ฐาน": "data", "ต้องมีอยู่แล้ว": จริง })
"""
            ev, _ = _run_with_file_json_modules(src, root)
            self.assertEqual(ev.global_env.values["พาธ"], "data/ok.txt")

            # Sub-base cannot escape project_root
            escape_sub = """
นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์
ไฟล์.ตรวจเส้นทางปลอดภัย("a.txt", { "โฟลเดอร์ฐาน": "../นอก" })
"""
            with self.assertRaises(LangStdlibError) as ctx1:
                _run_with_file_json_modules(escape_sub, root)
            self.assertEqual(ctx1.exception.code, "E501")

            # Escaping out of sub-base into project_root must also be rejected (E501)
            escape_from_sub = """
นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์
ไฟล์.ตรวจเส้นทางปลอดภัย("../secret.txt", { "โฟลเดอร์ฐาน": "data" })
"""
            with self.assertRaises(LangStdlibError) as ctx2:
                _run_with_file_json_modules(escape_from_sub, root)
            self.assertEqual(ctx2.exception.code, "E501")

            # must_exist=True on missing file -> E502
            missing_src = """
นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์
ไฟล์.ตรวจเส้นทางปลอดภัย("ไม่มี.txt", { "ต้องมีอยู่แล้ว": จริง })
"""
            with self.assertRaises(LangStdlibError) as ctx3:
                _run_with_file_json_modules(missing_src, root)
            self.assertEqual(ctx3.exception.code, "E502")

    def test_win32_unsafe_paths_rejected_with_e501(self) -> None:
        unsafe_paths = [
            "CON.txt",
            "con.a.txt",
            "NUL",
            "PRN.log",
            "AUX",
            "COM1",
            "COM9.txt",
            "COM¹.txt",
            "LPT1",
            "LPT¹.txt",
            "sub/NUL.txt",
            "../นอก.txt",
            "a/../../นอก.txt",
            r"C:\Windows\win.ini",
            "C:foo.txt",
            r"\\server\share\a.txt",
            "/etc/passwd",
            "file.txt ",
            " file.txt",
            "file.",
            "a:stream",
            "bad<name>.txt",
            "bad|name.txt",
            "bad?name.txt",
            "",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            adapter = LocalTextFileAdapter(root)
            from thaicode.tokens import SourceSpan

            span = SourceSpan(0, 1, 1, 1, 1, 1, 2)
            for bad in unsafe_paths:
                with self.subTest(bad_path=bad):
                    with self.assertRaises(LangStdlibError) as ctx:
                        adapter.resolve_safe_path(bad, span=span)
                    self.assertEqual(ctx.exception.code, "E501")

    def test_cp874_file_rejected_with_e503(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "thai_cp874.txt").write_bytes("ภาษาไทย".encode("cp874"))
            src = """
นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์
ไฟล์.อ่านข้อความ("thai_cp874.txt")
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(src, root)
            self.assertEqual(ctx.exception.code, "E503")
            self.assertEqual(ctx.exception.exit_code, 65)

    def test_unknown_option_key_and_arity_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_opt = """
นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์
ไฟล์.อ่านข้อความ("a.txt", { "คีย์ปลอม": จริง })
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(bad_opt, root)
            self.assertEqual(ctx.exception.code, "E507")

            bad_arity = """
นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์
ไฟล์.อ่านข้อความ()
"""
            with self.assertRaises(LangRuntimeError) as ctx2:
                _run_with_file_json_modules(bad_arity, root)
            self.assertEqual(ctx2.exception.code, "E304")


class TestStdlibJsonModule(unittest.TestCase):
    """Tests for ``มาตรฐาน/JSON`` (RFC 8259 strict encode/decode and file roundtrip)."""

    def test_thai_unicode_preserved_bom_stripped_and_file_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = """
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
ให้ ข้อมูล = {
    "ชื่อร้าน": "ร้านกาแฟไทย",
    "เปิดอยู่": จริง,
    "จำนวน": 3,
    "หมายเหตุ": ว่าง,
    "รายการ": ["ชาไทย", "กาแฟเย็น"]
}
ให้ ข้อความ_json = เจสัน.แปลงเป็น_JSON(ข้อมูล, { "เรียงคีย์": จริง })
ให้ จาก_bom = เจสัน.อ่าน_JSON("\\ufeff" + ข้อความ_json)
ให้ พาธ = เจสัน.เขียนไฟล์_JSON("output/ใบเสร็จ.json", ข้อมูล, { "จัดย่อหน้า": 2, "สร้างโฟลเดอร์": จริง })
ให้ อ่านกลับ = เจสัน.อ่านไฟล์_JSON("output/ใบเสร็จ.json")
"""
            ev, _ = _run_with_file_json_modules(src, root)
            g = ev.global_env.values
            self.assertIn("ร้านกาแฟไทย", g["ข้อความ_json"])
            self.assertNotIn("\\u0e", g["ข้อความ_json"].lower())
            self.assertIsInstance(g["จาก_bom"], ThaiDict)
            self.assertEqual(g["พาธ"], "output/ใบเสร็จ.json")
            self.assertEqual(
                g["อ่านกลับ"]._data["ชื่อร้าน"],
                "ร้านกาแฟไทย",
            )
            self.assertIs(g["อ่านกลับ"]._data["เปิดอยู่"], True)
            self.assertEqual(g["อ่านกลับ"]._data["จำนวน"], 3)
            self.assertIsNone(g["อ่านกลับ"]._data["หมายเหตุ"])
            self.assertEqual(g["อ่านกลับ"]._data["รายการ"], ["ชาไทย", "กาแฟเย็น"])

            # Written JSON file must have NO BOM and preserve Thai UTF-8 directly
            raw = (root / "output" / "ใบเสร็จ.json").read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
            self.assertIn("ร้านกาแฟไทย".encode("utf-8"), raw)

    def test_strict_rfc8259_rejects_nan_infinity_non_str_keys_dup_keys_and_cycles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. NaN / Infinity on decode -> E504
            for bad_const in ("NaN", "Infinity", "-Infinity"):
                with self.subTest(bad_const=bad_const):
                    src = f"""
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
เจสัน.อ่าน_JSON("{bad_const}")
"""
                    with self.assertRaises(LangStdlibError) as ctx:
                        _run_with_file_json_modules(src, root)
                    self.assertEqual(ctx.exception.code, "E504")

            # 2. NaN / Infinity on encode -> E504 (defensive guard when injected via host API;
            #    in v1.0.0 .thc float overflow fails fast with E302)
            for label, host_val in (("inf", float("inf")), ("nan", float("nan"))):
                with self.subTest(encode_non_finite=label):
                    ev = Evaluator(project_root=root)
                    ev.global_env.values["ค่าพิเศษ"] = host_val
                    prog = parse_source(
                        'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน\nเจสัน.แปลงเป็น_JSON(ค่าพิเศษ)\n'
                    )
                    with self.assertRaises(LangStdlibError) as ctx:
                        ev.evaluate(prog)
                    self.assertEqual(ctx.exception.code, "E504")

            # 3. Non-string ThaiDict key on encode -> E504
            non_str_key = """
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
เจสัน.แปลงเป็น_JSON({ 1: "หนึ่ง" })
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(non_str_key, root)
            self.assertEqual(ctx.exception.code, "E504")

            # 4. Duplicate keys rejected by default (and allowed when ปฏิเสธคีย์ซ้ำ=เท็จ)
            dup_reject = """
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
เจสัน.อ่าน_JSON('{"ก": 1, "ก": 2}')
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(dup_reject, root)
            self.assertEqual(ctx.exception.code, "E504")

            dup_allow = """
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
ให้ ผล = เจสัน.อ่าน_JSON('{"ก": 1, "ก": 2}', { "ปฏิเสธคีย์ซ้ำ": เท็จ })
"""
            ev, _ = _run_with_file_json_modules(dup_allow, root)
            self.assertEqual(ev.global_env.values["ผล"]._data["ก"], 2)

            # 5. Circular reference in list & dict -> E504
            cycle_list = """
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
ให้ รายการ = []
เพิ่มท้าย(รายการ, รายการ)
เจสัน.แปลงเป็น_JSON(รายการ)
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(cycle_list, root)
            self.assertEqual(ctx.exception.code, "E504")

            cycle_dict = """
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
ให้ ดิก = {}
ดิก["ตัวเอง"] = ดิก
เจสัน.แปลงเป็น_JSON(ดิก)
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(cycle_dict, root)
            self.assertEqual(ctx.exception.code, "E504")

            # 6. Unsupported type (function / module) -> E504
            unsupported = """
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
เจสัน.แปลงเป็น_JSON(เจสัน)
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(unsupported, root)
            self.assertEqual(ctx.exception.code, "E504")

            # 7. indent=bool or indent=-1 -> E504
            bad_indent_bool = """
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
เจสัน.แปลงเป็น_JSON({}, { "จัดย่อหน้า": จริง })
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(bad_indent_bool, root)
            self.assertEqual(ctx.exception.code, "E504")

            bad_indent_neg = """
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
เจสัน.แปลงเป็น_JSON({}, { "จัดย่อหน้า": -1 })
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(bad_indent_neg, root)
            self.assertEqual(ctx.exception.code, "E504")

    def test_parse_float_as_str_and_int_max_str_digits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = """
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
ให้ ผล = เจสัน.อ่าน_JSON('{"ราคา": 19.99, "จำนวน": 5}', { "ทศนิยมเป็นข้อความ": จริง })
"""
            ev, _ = _run_with_file_json_modules(src, root)
            d = ev.global_env.values["ผล"]
            self.assertEqual(d._data["ราคา"], "19.99")
            self.assertIsInstance(d._data["ราคา"], str)
            self.assertEqual(d._data["จำนวน"], 5)
            self.assertIs(type(d._data["จำนวน"]), int)

            # int_max_str_digits (>4300 digits) -> E504
            huge_int = """
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน
ให้ ใหญ่ = 10 ** 5000
เจสัน.แปลงเป็น_JSON(ใหญ่)
"""
            with self.assertRaises(LangStdlibError) as ctx:
                _run_with_file_json_modules(huge_int, root)
            self.assertEqual(ctx.exception.code, "E504")


if __name__ == "__main__":
    unittest.main()
