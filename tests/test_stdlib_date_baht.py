"""Unit and integration tests for ``มาตรฐาน/วันที่`` and ``มาตรฐาน/เงินบาท`` (ThaiCode v0.4)."""

from __future__ import annotations

import decimal
import io
import unittest
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfoNotFoundError

from thaicode.diagnostics import LangStdlibError
from thaicode.evaluator import Evaluator
from thaicode.module_loader import ModuleRegistry
from thaicode.parser import parse_source
from thaicode.stdlib.mod_baht import MODULE_NAME_BAHT, create_baht_module
from thaicode.stdlib.mod_date import MODULE_NAME_DATE, create_date_module


def _run_with_date_baht_modules(source: str) -> tuple[Evaluator, str]:
    buf = io.StringIO()
    registry = ModuleRegistry(
        builtin_modules={
            MODULE_NAME_DATE: create_date_module(),
            MODULE_NAME_BAHT: create_baht_module(),
        },
    )
    evaluator = Evaluator(output=buf, module_registry=registry)
    program = parse_source(source)
    evaluator.evaluate(program)
    return evaluator, buf.getvalue()


class TestStdlibDateModule(unittest.TestCase):
    """Tests for ``มาตรฐาน/วันที่`` (BE leap years, UTC+7 fallback, Thai formatting, ISO 8601)."""

    def test_be_leap_years_create_date_and_maxyear_guard(self) -> None:
        src = """
นำเข้า "มาตรฐาน/วันที่" เป็น วันที่
ให้ ลีป_2567 = วันที่.ตรวจปีอธิกสุรทิน_พศ(2567)
ให้ ลีป_2568 = วันที่.ตรวจปีอธิกสุรทิน_พศ(2568)
ให้ ลีป_2543 = วันที่.ตรวจปีอธิกสุรทิน_พศ(2543)
ให้ ลีป_2443 = วันที่.ตรวจปีอธิกสุรทิน_พศ(2443)
ให้ ว = วันที่.สร้างวันที่_พศ(2567, 2, 29)
ให้ ไอเอสโอ = วันที่.แปลงเป็น_ISO8601(ว)
"""
        ev, _ = _run_with_date_baht_modules(src)
        g = ev.global_env.values
        self.assertIs(g["ลีป_2567"], True)   # 2024 CE -> leap
        self.assertIs(g["ลีป_2568"], False)  # 2025 CE -> not leap
        self.assertIs(g["ลีป_2543"], True)   # 2000 CE -> leap (div by 400)
        self.assertIs(g["ลีป_2443"], False)  # 1900 CE -> not leap (div by 100)
        self.assertEqual(g["ว"]._data["ชนิด"], "วันที่")
        self.assertEqual(g["ว"]._data["ปี_พศ"], 2567)
        self.assertEqual(g["ว"]._data["ปี_คศ"], 2024)
        self.assertEqual(g["ว"]._data["เดือน"], 2)
        self.assertEqual(g["ว"]._data["วัน"], 29)
        self.assertEqual(g["ว"]._data["iso"], "2024-02-29")
        self.assertEqual(g["ไอเอสโอ"], "2024-02-29")

        # Non-existent leap day 29 Feb 2568 -> E505
        for bad_src in (
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\nวันที่.สร้างวันที่_พศ(2568, 2, 29)',
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\nวันที่.ตรวจปีอธิกสุรทิน_พศ(10543)',
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\nวันที่.ตรวจปีอธิกสุรทิน_พศ(543)',
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\nวันที่.ตรวจปีอธิกสุรทิน_พศ(จริง)',
        ):
            with self.subTest(bad_src=bad_src):
                with self.assertRaises(LangStdlibError) as ctx:
                    _run_with_date_baht_modules(bad_src)
                self.assertEqual(ctx.exception.code, "E505")

    def test_thai_now_zoneinfo_fallback_formatting_and_iso8601(self) -> None:
        src = """
นำเข้า "มาตรฐาน/วันที่" เป็น วันที่
ให้ ตอนนี้ = วันที่.เวลาไทยตอนนี้()
ให้ วว = วันที่.สร้างวันเวลา_พศ(2567, 2, 29, 14, 30, 5)
ให้ เต็ม = วันที่.จัดรูปแบบวันที่ไทย(วว)
ให้ ย่อ = วันที่.จัดรูปแบบวันที่ไทย(วว, { "รูปแบบ": "ย่อ", "แสดงเวลา": จริง })
ให้ เลขไทย = วันที่.จัดรูปแบบวันที่ไทย(วว, { "รูปแบบ": "ตัวเลข", "เลขไทย": จริง, "แสดงเวลา": จริง })
ให้ จาก_utc = วันที่.อ่าน_ISO8601("2024-02-29T18:30:00Z")
ให้ จากวัน = วันที่.อ่าน_ISO8601("2024-02-29")
ให้ กลับ_iso = วันที่.แปลงเป็น_ISO8601(วว)
"""
        ev, _ = _run_with_date_baht_modules(src)
        g = ev.global_env.values
        self.assertEqual(g["ตอนนี้"]._data["ชนิด"], "วันเวลา")
        self.assertEqual(g["ตอนนี้"]._data["เขตเวลา"], "+07:00")
        self.assertTrue(g["ตอนนี้"]._data["iso"].endswith("+07:00"))

        self.assertEqual(g["เต็ม"], "29 กุมภาพันธ์ 2567")
        self.assertEqual(g["ย่อ"], "29 ก.พ. 2567 14:30:05")
        self.assertEqual(g["เลขไทย"], "๒๙/๐๒/๒๕๖๗ ๑๔:๓๐:๐๕")
        self.assertEqual(g["กลับ_iso"], "2024-02-29T14:30:05+07:00")

        # 2024-02-29T18:30:00Z -> 2024-03-01T01:30:00+07:00 (crosses midnight into March!)
        self.assertEqual(g["จาก_utc"]._data["ปี_พศ"], 2567)
        self.assertEqual(g["จาก_utc"]._data["เดือน"], 3)
        self.assertEqual(g["จาก_utc"]._data["วัน"], 1)
        self.assertEqual(g["จาก_utc"]._data["ชั่วโมง"], 1)
        self.assertEqual(g["จาก_utc"]._data["นาที"], 30)
        self.assertEqual(g["จาก_utc"]._data["เขตเวลา"], "+07:00")
        self.assertEqual(g["จากวัน"]._data["ชนิด"], "วันที่")
        self.assertEqual(g["จากวัน"]._data["ปี_พศ"], 2567)

        # Simulate Windows machine without tzdata -> ZoneInfoNotFoundError -> UTC+7 Fallback
        with patch(
            "thaicode.stdlib.mod_date.ZoneInfo",
            side_effect=ZoneInfoNotFoundError("Asia/Bangkok"),
        ):
            ev_fb, _ = _run_with_date_baht_modules(
                """
นำเข้า "มาตรฐาน/วันที่" เป็น วันที่
ให้ ตอนนี้ = วันที่.เวลาไทยตอนนี้()
ให้ วว = วันที่.สร้างวันเวลา_พศ(2569, 12, 15, 9, 5)
"""
            )
            self.assertEqual(ev_fb.global_env.values["ตอนนี้"]._data["เขตเวลา"], "+07:00")
            self.assertEqual(
                ev_fb.global_env.values["วว"]._data["iso"],
                "2026-12-15T09:05:00+07:00",
            )

    def test_naive_iso8601_and_bad_format_rejected_with_e505(self) -> None:
        for bad_src in (
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\nวันที่.อ่าน_ISO8601("2024-02-29T14:30:00")',
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\nวันที่.อ่าน_ISO8601("not-a-date")',
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\nให้ ว = วันที่.สร้างวันที่_พศ(2567, 2, 29)\nวันที่.จัดรูปแบบวันที่ไทย(ว, { "รูปแบบ": "ผิด" })',
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\nวันที่.แปลงเป็น_ISO8601({ "ชนิด": "วันที่", "ปี_พศ": 2567, "ปี_คศ": 2020, "เดือน": 1, "วัน": 1 })',
        ):
            with self.subTest(bad_src=bad_src):
                with self.assertRaises(LangStdlibError) as ctx:
                    _run_with_date_baht_modules(bad_src)
                self.assertEqual(ctx.exception.code, "E505")


class TestStdlibBahtModule(unittest.TestCase):
    """Tests for ``มาตรฐาน/เงินบาท`` (Decimal precision, VAT, split, Thai digits whitelist)."""

    def test_decimal_precision_and_rounding_modes_preserve_global_context(self) -> None:
        global_prec_before = decimal.getcontext().prec
        global_round_before = decimal.getcontext().rounding

        src = """
นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน
ให้ ผลบวก = เงิน.บวก("0.1", "0.2")
ให้ ผลลบ = เงิน.ลบ("1000.00", "999.90")
ให้ ผลคูณ = เงิน.คูณ("100.10", 3)
ให้ ปัดขึ้น = เงิน.เงินบาท("10.025", { "โหมด": "HALF_UP" })
ให้ ปัดคู่ = เงิน.เงินบาท("10.025", { "โหมด": "HALF_EVEN" })
ให้ ไม่ปัด = เงิน.เงินบาท("10.025", { "ปัดสตางค์": เท็จ })
ให้ มีคอมมา = เงิน.เงินบาท("๑,๒๓๔.๕๐", { "อนุญาตคอมมา": จริง })
"""
        ev, _ = _run_with_date_baht_modules(src)
        g = ev.global_env.values
        self.assertEqual(g["ผลบวก"], "0.30")
        self.assertEqual(g["ผลลบ"], "0.10")
        self.assertEqual(g["ผลคูณ"], "300.30")
        self.assertEqual(g["ปัดขึ้น"], "10.03")
        self.assertEqual(g["ปัดคู่"], "10.02")
        self.assertEqual(g["ไม่ปัด"], "10.025")
        self.assertEqual(g["มีคอมมา"], "1234.50")

        # Global Decimal context must never be mutated
        self.assertEqual(decimal.getcontext().prec, global_prec_before)
        self.assertEqual(decimal.getcontext().rounding, global_round_before)

    def test_vat_exclusive_inclusive_and_split_baht(self) -> None:
        src = """
นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน
ให้ ภาษีแยก = เงิน.คำนวณภาษี_VAT("100.00")
ให้ ภาษีรวม = เงิน.คำนวณภาษี_VAT("107.00", "7", { "รวมภาษีแล้ว": จริง })
ให้ ภาษีรวมย่อ = เงิน.คำนวณภาษี_VAT("100.00", { "รวมภาษีแล้ว": จริง })
ให้ แบ่งบวก = เงิน.แบ่งเงินบาท("100.00", 3)
ให้ แบ่งลบ = เงิน.แบ่งเงินบาท("-100.00", 3)
"""
        ev, _ = _run_with_date_baht_modules(src)
        g = ev.global_env.values

        self.assertEqual(g["ภาษีแยก"]._data["ยอดก่อนภาษี"], "100.00")
        self.assertEqual(g["ภาษีแยก"]._data["ภาษี"], "7.00")
        self.assertEqual(g["ภาษีแยก"]._data["ยอดรวม"], "107.00")

        self.assertEqual(g["ภาษีรวม"]._data["ยอดก่อนภาษี"], "100.00")
        self.assertEqual(g["ภาษีรวม"]._data["ภาษี"], "7.00")
        self.assertEqual(g["ภาษีรวม"]._data["ยอดรวม"], "107.00")

        # Exact reconciliation: subtotal + vat == total (100.00)
        sub_d = Decimal(g["ภาษีรวมย่อ"]._data["ยอดก่อนภาษี"])
        vat_d = Decimal(g["ภาษีรวมย่อ"]._data["ภาษี"])
        tot_d = Decimal(g["ภาษีรวมย่อ"]._data["ยอดรวม"])
        self.assertEqual(sub_d + vat_d, tot_d)
        self.assertEqual(tot_d, Decimal("100.00"))

        self.assertEqual(g["แบ่งบวก"], ["33.34", "33.33", "33.33"])
        self.assertEqual(sum(Decimal(x) for x in g["แบ่งบวก"]), Decimal("100.00"))
        self.assertEqual(g["แบ่งลบ"], ["-33.34", "-33.33", "-33.33"])
        self.assertEqual(sum(Decimal(x) for x in g["แบ่งลบ"]), Decimal("-100.00"))

        # Negative VAT rate, bad rounding mode, and parts <= 0 -> E507
        for bad_src in (
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.คำนวณภาษี_VAT("100", "-7")',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แบ่งเงินบาท("100", 0)',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แบ่งเงินบาท("100", -2)',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แบ่งเงินบาท("100", จริง)',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.เงินบาท("10.00", { "โหมด": "ROUND_FLOOR" })',
        ):
            with self.subTest(bad_src=bad_src):
                with self.assertRaises(LangStdlibError) as ctx:
                    _run_with_date_baht_modules(bad_src)
                self.assertEqual(ctx.exception.code, "E507")

    def test_thai_numerals_and_strict_whitelist_e506(self) -> None:
        src = """
นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน
ให้ อารบิก = เงิน.แปลงเลขอารบิก("ราคา ๑,๒๓๔.๕๐ บาท")
ให้ ไทย = เงิน.แปลงเลขไทย("ราคา 1,234.50 บาท")
ให้ แปลงทศนิยม = เงิน.แปลงตัวเลข("๑,๒๓๔.๕๐", { "อนุญาตคอมมา": จริง })
ให้ แปลงเต็ม = เงิน.แปลงตัวเลข("๑,๒๓๔", { "อนุญาตคอมมา": จริง })
ให้ แปลงโฟลต = เงิน.แปลงตัวเลข("๑๒.๕", { "ทศนิยมแม่นยำ": เท็จ })
"""
        ev, _ = _run_with_date_baht_modules(src)
        g = ev.global_env.values
        self.assertEqual(g["อารบิก"], "ราคา 1,234.50 บาท")
        self.assertEqual(g["ไทย"], "ราคา ๑,๒๓๔.๕๐ บาท")
        self.assertEqual(g["แปลงทศนิยม"], "1234.50")
        self.assertEqual(g["แปลงเต็ม"], 1234)
        self.assertIs(type(g["แปลงเต็ม"]), int)
        self.assertEqual(g["แปลงโฟลต"], 12.5)
        self.assertIsInstance(g["แปลงโฟลต"], float)

        # Reject float, bool, non-Thai scripts (Arabic-Indic, Devanagari, superscripts, vulgar fractions), NaN, bad commas -> E506
        bad_cases = (
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.เงินบาท(0.1)',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.เงินบาท(จริง)',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.บวก(0.1, "0.2")',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แปลงตัวเลข(0.5)',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แปลงตัวเลข("١٢٣")',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แปลงตัวเลข("१२३")',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แปลงตัวเลข("²")',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แปลงตัวเลข("½")',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แปลงตัวเลข("NaN")',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แปลงตัวเลข("Infinity")',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แปลงตัวเลข("1,23.45", { "อนุญาตคอมมา": จริง })',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แปลงเลขอารบิก(123)',
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.แปลงเลขไทย(123)',
        )
        for bad_src in bad_cases:
            with self.subTest(bad_src=bad_src):
                with self.assertRaises(LangStdlibError) as ctx:
                    _run_with_date_baht_modules(bad_src)
                self.assertEqual(ctx.exception.code, "E506")


if __name__ == "__main__":
    unittest.main()
