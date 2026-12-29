"""Tests for ThaiCode v1.2.0 M8: Multi-Invariant Property Fuzzing & 3-Stage Hybrid Shrinking."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

from thaicode._compat import iter_graphemes

REPO_ROOT = Path(__file__).resolve().parent.parent
FUZZ_SCRIPT = REPO_ROOT / "scripts" / "fuzz_thaicode.py"


def _load_fuzzer():
    spec = importlib.util.spec_from_file_location("fuzz_thaicode_v120", FUZZ_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestV120FuzzAndHybridShrinking(unittest.TestCase):
    def test_fmt_width_sweep_and_migrate_fuzz_campaign(self) -> None:
        fuzz = _load_fuzzer()
        rep_fmt = fuzz.run_fuzz_campaign(seed=20261227, iterations=40, mode="fmt")
        self.assertTrue(rep_fmt["ok"], msg=rep_fmt["failures"])

        rep_mig = fuzz.run_fuzz_campaign(seed=20261228, iterations=40, mode="migrate")
        self.assertTrue(rep_mig["ok"], msg=rep_mig["failures"])

    def test_3stage_hybrid_shrinking_preserves_thai_graphemes_and_bug_sig(self) -> None:
        fuzz = _load_fuzzer()
        noisy = (
            "// บรรทัดที่ไม่เกี่ยว 1\n"
            "ให้ ตัวแปรยาวมาก = 100\n"
            "ให้ ผลลัพธ์ = [น้ำ, น้ำ]\n"
            "แสดง(ตัวแปรยาวมาก)\n"
        )

        # Synthetic 3-value oracle: reproduces bug iff "น้ำ" appears in valid-looking Thai text
        def synthetic_oracle(cand: str) -> tuple[str, str]:
            if "น้ำ" in cand:
                return ("FAIL", "SYNTH-BUG-NAM")
            if not cand.strip():
                return ("UNRESOLVED", "")
            return ("PASS", "")

        shrunk, stats = fuzz.hybrid_shrink_3stage(noisy, synthetic_oracle, max_steps=200)
        self.assertLess(len(shrunk), len(noisy))
        self.assertIn("น้ำ", shrunk)
        self.assertEqual(shrunk, "น้ำ")
        # Never splits combining marks or produces invalid UTF-8
        shrunk.encode("utf-8")
        self.assertEqual(list(iter_graphemes(shrunk)), ["น้ำ"])
        self.assertTrue(stats["bug_sig_hash"])


if __name__ == "__main__":
    unittest.main()
