"""Tests for ThaiCode v1.1.0 M2: ThaiBytes, ThaiBytesBuilder, UTF-8 Stream, ThaiResource & Arena LIFO."""

from __future__ import annotations

import io
import unittest

from thaicode.diagnostics import EXIT_CODE_ERROR, EXIT_OK
from thaicode.runner import Runner
from thaicode.runtime_types import (
    PRIORITY_CURSOR,
    PRIORITY_DB,
    PRIORITY_FILE,
    ResourceArena,
    ThaiResource,
)


def _run_code(source: str) -> tuple[int, str, str, list[dict]]:
    out = io.StringIO()
    err = io.StringIO()
    runner = Runner(stdout=out, stderr=err)
    rc = runner.run_text(source)
    return rc, out.getvalue(), err.getvalue(), runner.last_diagnostics


class TestV110BytesAndResource(unittest.TestCase):
    def test_ac01_bytes_lengths_and_strict_int(self) -> None:
        rc, out, _, _ = _run_code(
            'นำเข้า "มาตรฐาน/ไบต์" เป็น บ\n'
            'แสดง(ขนาด(บ.จากข้อความ("สวัสดี")))\n'
            'แสดง(ขนาด(บ.จากข้อความ("ก่")))\n'
            'แสดง(ขนาด(บ.จากข้อความ("🚀")))\n'
            'แสดง(ขนาด(บ.จากข้อความ("ไบต์")))\n'
            'แสดง(ชนิด(บ.จากข้อความ("ก")))\n'
            'แสดง(บ.จากข้อความ("ก") == "ก")\n'
        )
        self.assertEqual(rc, EXIT_OK)
        self.assertEqual(out.strip().splitlines(), ["18", "6", "4", "12", "ไบต์", "เท็จ"])

        # [จริง] must fail with E512
        rc2, _, _, diags2 = _run_code(
            'นำเข้า "มาตรฐาน/ไบต์" เป็น บ\n'
            'บ.จากรายการ([จริง])\n'
        )
        self.assertEqual(rc2, EXIT_CODE_ERROR)
        self.assertEqual(diags2[0]["code"], "E512")

    def test_ac02_ac03_utf8_boundaries_and_thai_dict_key(self) -> None:
        # Slicing "สวัสดี" to 1 byte fails UTF-8 decode with E510
        rc, _, _, diags = _run_code(
            'นำเข้า "มาตรฐาน/ไบต์" เป็น บ\n'
            'ให้ ข = บ.จากข้อความ("สวัสดี")\n'
            'บ.เป็นข้อความ(ตัดช่วง(ข, 0, 1))\n'
        )
        self.assertEqual(rc, EXIT_CODE_ERROR)
        self.assertEqual(diags[0]["code"], "E510")

        # "ก่" split at 3 bytes separates consonant and tone mark
        rc2, out2, _, _ = _run_code(
            'นำเข้า "มาตรฐาน/ไบต์" เป็น บ\n'
            'ให้ ข = บ.จากข้อความ("ก่")\n'
            'แสดง(บ.เป็นข้อความ(ตัดช่วง(ข, 0, 3)))\n'
            'แสดง(ขนาด(ตัดช่วง(ข, 3, ว่าง)))\n'
            'ให้ พ = { ข: "ok" }\n'
            'แสดง(พ[ข])\n'
        )
        self.assertEqual(rc2, EXIT_OK)
        self.assertEqual(out2.strip().splitlines(), ["ก", "3", "ok"])

    def test_builder_consumed_and_stream_decoder(self) -> None:
        rc, _, _, diags = _run_code(
            'นำเข้า "มาตรฐาน/ไบต์" เป็น บ\n'
            'ให้ ต = บ.สร้างตัวสร้างไบต์()\n'
            'ต["เขียน"]("ก")\n'
            'ให้ ผ = ต["ปิดผนึก"]()\n'
            'ต["เขียน"]("ข")\n'
        )
        self.assertEqual(rc, EXIT_CODE_ERROR)
        self.assertEqual(diags[0]["code"], "E516")

        # Incremental stream decoder retains trailing bytes across chunks
        rc2, out2, _, _ = _run_code(
            'นำเข้า "มาตรฐาน/ไบต์" เป็น บ\n'
            'ให้ ข = บ.จากข้อความ("น้ำ")\n'
            'ให้ ด = บ.ตัวถอดรหัสสตรีม()\n'
            'ให้ ส1 = ด["ป้อน"](ตัดช่วง(ข, 0, 1))\n'
            'ให้ ส2 = ด["ป้อน"](ตัดช่วง(ข, 1, ว่าง))\n'
            'แสดง(ส1 + ส2 + ด["จบ"]())\n'
        )
        self.assertEqual(rc2, EXIT_OK)
        self.assertEqual(out2.strip(), "น้ำ")

        # Incomplete EOF raises E510
        rc3, _, _, diags3 = _run_code(
            'นำเข้า "มาตรฐาน/ไบต์" เป็น บ\n'
            'ให้ ข = บ.จากข้อความ("น้ำ")\n'
            'ให้ ด = บ.ตัวถอดรหัสสตรีม()\n'
            'ด["ป้อน"](ตัดช่วง(ข, 0, 1))\n'
            'ด["จบ"]()\n'
        )
        self.assertEqual(rc3, EXIT_CODE_ERROR)
        self.assertEqual(diags3[0]["code"], "E510")

    def test_ac04_ac05_resource_lifecycle_and_escape(self) -> None:
        # Normal bracket closes resource & repeated close returns เท็จ
        rc, out, _, _ = _run_code(
            'นำเข้า "มาตรฐาน/ทรัพยากร" เป็น ท\n'
            'นิยาม ปิดเอง()\n'
            '    แสดง("CLOSED_OK")\n'
            'จบ\n'
            'นิยาม งาน(ร)\n'
            '    แสดง(ท.สถานะ(ร))\n'
            '    คืนค่า 42\n'
            'จบ\n'
            'ให้ ร = ท.สร้าง("test", ปิดเอง)\n'
            'ให้ ผล = ท.ใช้ทรัพยากร(ร, งาน)\n'
            'แสดง(ผล, ท.สถานะ(ร), ท.ปิด(ร))\n'
        )
        self.assertEqual(rc, EXIT_OK)
        self.assertEqual(out.strip().splitlines(), ["IN_USE", "CLOSED_OK", "42 CLOSED เท็จ"])

        # Escape from bracket raises E534
        rc2, _, _, diags2 = _run_code(
            'นำเข้า "มาตรฐาน/ทรัพยากร" เป็น ท\n'
            'นิยาม ปิดเอง()\n'
            'จบ\n'
            'นิยาม หนี(ร)\n'
            '    คืนค่า ร\n'
            'จบ\n'
            'ให้ ร = ท.สร้าง("esc", ปิดเอง)\n'
            'ท.ใช้ทรัพยากร(ร, หนี)\n'
        )
        self.assertEqual(rc2, EXIT_CODE_ERROR)
        self.assertEqual(diags2[0]["code"], "E534")

        # Strict double close raises E531
        rc3, _, _, diags3 = _run_code(
            'นำเข้า "มาตรฐาน/ทรัพยากร" เป็น ท\n'
            'นิยาม ปิดเอง()\n'
            'จบ\n'
            'ให้ ร = ท.สร้าง("dc", ปิดเอง)\n'
            'ท.ปิด(ร)\n'
            'ท.ปิด(ร, { "เข้มงวด": จริง })\n'
        )
        self.assertEqual(rc3, EXIT_CODE_ERROR)
        self.assertEqual(diags3[0]["code"], "E531")

    def test_arena_priority_lifo_order(self) -> None:
        closed_order: list[str] = []
        arena = ResourceArena()
        arena.register(ThaiResource(kind="file", close_fn=lambda: closed_order.append("file"), priority=PRIORITY_FILE))
        arena.register(ThaiResource(kind="db", close_fn=lambda: closed_order.append("db"), priority=PRIORITY_DB))
        arena.register(ThaiResource(kind="cursor1", close_fn=lambda: closed_order.append("cursor1"), priority=PRIORITY_CURSOR))
        arena.register(ThaiResource(kind="cursor2", close_fn=lambda: closed_order.append("cursor2"), priority=PRIORITY_CURSOR))
        errs = arena.close_all()
        self.assertEqual(errs, [])
        self.assertEqual(closed_order, ["cursor2", "cursor1", "db", "file"])


if __name__ == "__main__":
    unittest.main()
