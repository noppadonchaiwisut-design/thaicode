"""Tests for ThaiCode v1.1.0 M3: มาตรฐาน/ฐานข้อมูล (SQLite WAL/Cloud, Authorizer, Thai Collation & Decimal Key)."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from thaicode.diagnostics import EXIT_CODE_ERROR, EXIT_OK
from thaicode.runner import Runner
from thaicode.stdlib._thai_collation import COLLATION_VERSION, decimal_sort_key, thai_sort_key


def _run_code(source: str, *, project_root: Path | None = None) -> tuple[int, str, str, list[dict]]:
    out = io.StringIO()
    err = io.StringIO()
    runner = Runner(stdout=out, stderr=err, project_root=project_root)
    rc = runner.run_text(source)
    return rc, out.getvalue(), err.getvalue(), runner.last_diagnostics


class TestV110SqliteAndCollation(unittest.TestCase):
    def test_ac04_thai_collation_and_decimal_sort_key(self) -> None:
        words = ["ฮา", "ข", "ไก", "ใก", "โก", "แก", "เก", "กา"]
        ordered = sorted(words, key=thai_sort_key)
        # All ก-group words must sort before ข and ฮา
        self.assertEqual(ordered[-2:], ["ข", "ฮา"])
        self.assertEqual(thai_sort_key("กำ"), thai_sort_key("ก\u0e4d\u0e32"))
        with self.assertRaises(ValueError):
            thai_sort_key("ก", version=COLLATION_VERSION + 1)

        nums = ["10.00", "2.00", "0.00", "-2.00", "-10.00"]
        self.assertEqual(sorted(nums, key=decimal_sort_key), ["-10.00", "-2.00", "0.00", "2.00", "10.00"])

    def test_ac01_memory_tx_savepoint_and_param_guards(self) -> None:
        rc, out, _, _ = _run_code(
            'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\n'
            'ให้ ค = ดบ.เปิด(":memory:")\n'
            'ดบ.คำสั่ง(ค, "CREATE TABLE ledger (id INTEGER PRIMARY KEY, label TEXT NOT NULL, baht TEXT NOT NULL)")\n'
            'นิยาม งาน(ท)\n'
            '    ดบ.คำสั่ง(ท, "INSERT INTO ledger (id, label, baht) VALUES (?, ?, ?)", [1, "กาแฟ", "65.50"])\n'
            '    คืนค่า "ok"\n'
            'จบ\n'
            'แสดง(ดบ.ทำในทรานแซกชัน(ค, งาน))\n'
            'ให้ แถว = ดบ.สอบถามแถวเดียว(ค, "SELECT label, baht FROM ledger WHERE id = ?", [1])\n'
            'แสดง(แถว["label"], แถว["baht"])\n'
            'แสดง(ดบ.ตรวจความสมบูรณ์(ค))\n'
            'ดบ.ปิด(ค)\n'
        )
        self.assertEqual(rc, EXIT_OK)
        self.assertEqual(out.strip().splitlines(), ["ok", "กาแฟ 65.50", "ok"])

        # Bool parameter rejected with E556
        rc2, _, _, diags2 = _run_code(
            'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\n'
            'ให้ ค = ดบ.เปิด(":memory:")\n'
            'ดบ.สอบถาม(ค, "SELECT ?", [จริง])\n'
        )
        self.assertEqual(rc2, EXIT_CODE_ERROR)
        self.assertEqual(diags2[0]["code"], "E556")

        # Duplicate column name rejected with E558
        rc3, _, _, diags3 = _run_code(
            'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\n'
            'ให้ ค = ดบ.เปิด(":memory:")\n'
            'ดบ.สอบถาม(ค, "SELECT 1 AS a, 2 AS a")\n'
        )
        self.assertEqual(rc3, EXIT_CODE_ERROR)
        self.assertEqual(diags3[0]["code"], "E558")

    def test_ac02_security_authorizer_and_multi_statement_blocked(self) -> None:
        # Multi-statement blocked with E555
        rc, _, _, diags = _run_code(
            'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\n'
            'ให้ ค = ดบ.เปิด(":memory:")\n'
            'ดบ.คำสั่ง(ค, "SELECT 1; DROP TABLE x")\n'
        )
        self.assertEqual(rc, EXIT_CODE_ERROR)
        self.assertEqual(diags[0]["code"], "E555")

        # ATTACH blocked by authorizer with E555
        rc2, _, _, diags2 = _run_code(
            'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\n'
            'ให้ ค = ดบ.เปิด(":memory:")\n'
            'ดบ.คำสั่ง(ค, "ATTACH DATABASE \':memory:\' AS other")\n'
        )
        self.assertEqual(rc2, EXIT_CODE_ERROR)
        self.assertEqual(diags2[0]["code"], "E555")

        # immutable=1 blocked with E555
        rc3, _, _, diags3 = _run_code(
            'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\n'
            'ดบ.เปิด("file:a.db?immutable=1&nolock=1")\n'
        )
        self.assertEqual(rc3, EXIT_CODE_ERROR)
        self.assertEqual(diags3[0]["code"], "E555")

    def test_ac03_wal_and_cloud_truncate_fallback(self) -> None:
        with tempfile.TemporaryDirectory(prefix="thc_db_test_") as tmp:
            root = Path(tmp)
            # Cloud mode -> TRUNCATE (no -shm file)
            rc, out, _, _ = _run_code(
                'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\n'
                'ให้ ค = ดบ.เปิด("cloud.db", { "โหมดคลาวด์": จริง })\n'
                'แสดง(ดบ.โหมดบันทึก(ค))\n'
                'ดบ.คำสั่ง(ค, "CREATE TABLE t (x TEXT)")\n'
                'ดบ.คำสั่ง(ค, "INSERT INTO t VALUES (?)", ["ไทยโค้ด"])\n'
                'ดบ.ปิด(ค)\n',
                project_root=root,
            )
            self.assertEqual(rc, EXIT_OK)
            self.assertEqual(out.strip(), "truncate")
            self.assertFalse((root / "cloud.db-shm").exists())

            # Local WAL mode + Read-Only authorizer
            rc2, out2, _, _ = _run_code(
                'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\n'
                'ให้ ค = ดบ.เปิด("local.db")\n'
                'แสดง(ดบ.โหมดบันทึก(ค))\n'
                'ดบ.คำสั่ง(ค, "CREATE TABLE t (x TEXT)")\n'
                'ดบ.คำสั่ง(ค, "INSERT INTO t VALUES (?)", ["สำเร็จ"])\n'
                'ดบ.ปิด(ค)\n'
                'ให้ อ = ดบ.เปิด("local.db", { "อ่านอย่างเดียว": จริง })\n'
                'ให้ ร = ดบ.สอบถามแถวเดียว(อ, "SELECT x FROM t")\n'
                'แสดง(ร["x"])\n'
                'ดบ.ปิด(อ)\n',
                project_root=root,
            )
            self.assertEqual(rc2, EXIT_OK)
            self.assertEqual(out2.strip().splitlines(), ["wal", "สำเร็จ"])

            # VACUUM INTO backup succeeds and passes integrity_check
            rc3, out3, _, _ = _run_code(
                'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\n'
                'ให้ ค = ดบ.เปิด("local.db")\n'
                'แสดง(ดบ.สำรองฐานข้อมูล(ค, "backup.db"))\n'
                'ดบ.ปิด(ค)\n'
                'ให้ ส = ดบ.เปิด("backup.db", { "อ่านอย่างเดียว": จริง })\n'
                'แสดง(ดบ.ตรวจความสมบูรณ์(ส))\n'
                'ดบ.ปิด(ส)\n',
                project_root=root,
            )
            self.assertEqual(rc3, EXIT_OK)
            self.assertEqual(out3.strip().splitlines(), ["backup.db", "ok"])


if __name__ == "__main__":
    unittest.main()
