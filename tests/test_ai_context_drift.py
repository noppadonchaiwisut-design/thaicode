"""Zero-Drift AI Context Pack tests (W3 CI Gates 1-4)."""

from __future__ import annotations

import ast
import importlib.util
import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_ai_context.py"
SPEC_META_PATH = REPO_ROOT / "src" / "thaicode" / "spec_metadata.py"


def _load_builder() -> Any:
    spec = importlib.util.spec_from_file_location("_thaicode_build_ai_context", BUILD_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_thaicode_build_ai_context"] = mod
    spec.loader.exec_module(mod)
    return mod


class TestAiContextDrift(unittest.TestCase):
    """Verify SSOT literal extraction and all 4 Zero-Drift AI Context gates."""

    def test_spec_metadata_is_pure_literal_and_py314_compatible(self) -> None:
        source = SPEC_META_PATH.read_text(encoding="utf-8")
        ast.parse(source, filename=str(SPEC_META_PATH), feature_version=(3, 14))
        builder = _load_builder()
        meta = builder.extract_spec_metadata_ast(SPEC_META_PATH)
        self.assertEqual(len(meta["KEYWORDS_META"]), 21)
        self.assertEqual(len(meta["BUILTINS_META"]), 16)
        self.assertEqual(len(meta["STDLIB_MODULES_META"]), 8)
        self.assertEqual(len(meta["ERROR_CODES_META"]), 35)

    def test_all_four_zero_drift_gates_pass(self) -> None:
        builder = _load_builder()
        report = builder.check_zero_drift()
        self.assertTrue(
            report["ok"],
            msg=f"AI Context drift errors: {report['errors']}",
        )
        self.assertLessEqual(report["llms_txt_bytes"], 4096)
        self.assertGreaterEqual(report["llms_compact_bytes"], 4000)
        self.assertLessEqual(report["llms_compact_bytes"], 10240)
        self.assertEqual(report["keywords"], 21)
        self.assertEqual(report["builtins"], 16)
        self.assertEqual(report["stdlib_modules"], 8)
        self.assertEqual(report["error_codes"], 35)

        compact_txt = (REPO_ROOT / "docs" / "ai" / "llms-compact.md").read_text(encoding="utf-8")
        index_txt = (REPO_ROOT / "docs" / "ai" / "context_index.json").read_text(encoding="utf-8")
        self.assertNotIn(" ; ", compact_txt)
        self.assertIn("<br>", compact_txt)
        self.assertIn("ต้องมีอยู่แล้ว", index_txt)
        self.assertIn("ล้าง_BOM", index_txt)
        self.assertNotIn("ต้องมีอยู่จริง", compact_txt)
        self.assertNotIn("ตัด_BOM", compact_txt)
        self.assertNotIn("ต้องมีอยู่จริง", index_txt)
        self.assertNotIn("ตัด_BOM", index_txt)


if __name__ == "__main__":
    unittest.main()
