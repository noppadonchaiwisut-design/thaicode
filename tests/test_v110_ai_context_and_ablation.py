"""Tests for ThaiCode v1.1.0 M6/M7: AI Context Selector, Budget Overflow & Release Inventory."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from check_release_inventory import inventory_dist_dir
from select_ai_context import (
    BudgetOverflowError,
    MAX_CONTEXT_BYTES,
    normalize_match_key,
    select_context,
    sha256_8,
)


class TestV110AiContextAndInventory(unittest.TestCase):
    def test_normalize_match_key_thai(self) -> None:
        self.assertEqual(normalize_match_key("กำ"), normalize_match_key("ก\u0e4d\u0e32"))
        self.assertEqual(normalize_match_key("เ\u200bเอบ"), normalize_match_key("แอบ"))

    def test_deterministic_selection_and_bfs_requires(self) -> None:
        index_data = {
            "unit": "utf8_bytes",
            "default_core_ids": ["core-bytes"],
            "cards": [
                {
                    "id": "core-bytes",
                    "symbol_th_nfc": "มาตรฐาน/ไบต์",
                    "sig": "จากข้อความ(ข้อความ) -> ไบต์",
                    "exact_keys": ["ไบต์"],
                    "requires": [],
                },
                {
                    "id": "std-db",
                    "symbol_th_nfc": "มาตรฐาน/ฐานข้อมูล",
                    "sig": "เปิด(เส้นทาง, ตัวเลือก) -> ทรัพยากร",
                    "exact_keys": ["ฐานข้อมูล", "sqlite"],
                    "error_codes": ["E551"],
                    "requires": ["core-bytes"],
                },
            ],
        }
        res = select_context("ใช้งาน sqlite E551", index_data)
        self.assertTrue(res["ok"])
        self.assertLessEqual(res["utf8_bytes"], MAX_CONTEXT_BYTES)
        self.assertEqual(res["selected_ids"], ["std-db", "core-bytes"])
        self.assertEqual(len(sha256_8(res["context"])), 8)

    def test_budget_overflow_raises(self) -> None:
        big_index = {
            "default_core_ids": ["a"],
            "cards": [
                {
                    "id": "a",
                    "symbol_th_nfc": "ก",
                    "sig": "x" * 100,
                    "exact_keys": ["a"],
                    "requires": ["b"],
                },
                {
                    "id": "b",
                    "symbol_th_nfc": "ข",
                    "sig": "y" * 10_500,
                    "exact_keys": [],
                    "requires": [],
                },
            ],
        }
        with self.assertRaises(BudgetOverflowError):
            select_context("a", big_index)

    def test_release_inventory_separates_first_party_and_upstream(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "thc.exe").write_bytes(b"first-party")
            (d / "sqlite3.dll").write_bytes(b"upstream-sqlite")
            (d / "python315.dll").write_bytes(b"upstream-python")
            rep = inventory_dist_dir(d)
            self.assertEqual(rep["first_party_count"], 1)
            self.assertEqual(rep["upstream_count"], 2)
            self.assertEqual(rep["first_party"][0]["path"], "thc.exe")


if __name__ == "__main__":
    unittest.main()
