"""M4 Verification Tests: Wilson 95% CI, Exact McNemar, Holm-Bonferroni, Repair Policy & Rust Engine."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_BENCH_ROOT = Path(__file__).resolve().parent.parent
_HARNESS_DIR = _BENCH_ROOT / "harness"
if str(_HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(_HARNESS_DIR))

import scoring  # noqa: E402
import thc_bench  # noqa: E402


class TestV210BenchStatisticsAndRepair(unittest.TestCase):
    def test_wilson_ci_95_bounds_and_edge_cases(self) -> None:
        empty = scoring.wilson_ci_95(0, 0)
        self.assertEqual(empty["rate"], 0.0)
        full = scoring.wilson_ci_95(60, 60)
        self.assertEqual(full["rate"], 1.0)
        self.assertGreater(full["lower"], 0.93)
        self.assertEqual(full["upper"], 1.0)
        mid = scoring.wilson_ci_95(90, 120)
        self.assertAlmostEqual(mid["rate"], 0.75, places=5)
        self.assertLess(mid["lower"], 0.75)
        self.assertGreater(mid["upper"], 0.75)

    def test_exact_mcnemar_and_holm_bonferroni(self) -> None:
        # Equal discordant pairs -> p = 1.0
        self.assertEqual(scoring.exact_mcnemar_pvalue(5, 5), 1.0)
        # 12 vs 0 -> exact p = 2 * (0.5 ** 12) = 0.00048828125
        self.assertAlmostEqual(scoring.exact_mcnemar_pvalue(12, 0), 2 * (0.5**12), places=8)
        adj = scoring.holm_bonferroni_adjust([0.01, 0.04, 0.03, 0.005])
        # Sorted: 0.005*4=0.02, 0.01*3=0.03, 0.03*2=0.06, 0.04*1=0.04->max(0.06)=0.06
        self.assertAlmostEqual(adj[3], 0.02, places=6)
        self.assertAlmostEqual(adj[0], 0.03, places=6)
        self.assertAlmostEqual(adj[2], 0.06, places=6)
        self.assertAlmostEqual(adj[1], 0.06, places=6)

    def test_repair_policy_hard_cap_and_early_stopping(self) -> None:
        # 1. Repeated identical error code 2x -> early stop
        r1 = scoring.evaluate_repair_policy(
            [
                {"passed": False, "passed_cases": 1, "error_code": "E201"},
                {"passed": False, "passed_cases": 1, "error_code": "E201"},
                {"passed": True, "passed_cases": 3, "error_code": None},
            ],
            max_repair_rounds=2,
        )
        self.assertEqual(r1["stop_reason"], "early_stop_repeated_error")
        self.assertEqual(r1["attempts_executed"], 2)

        # 2. Regression -> early stop and return best-passing version (attempt 0)
        r2 = scoring.evaluate_repair_policy(
            [
                {"passed": False, "passed_cases": 4, "error_code": "E302"},
                {"passed": False, "passed_cases": 2, "error_code": "E305"},
                {"passed": True, "passed_cases": 5, "error_code": None},
            ],
            max_repair_rounds=2,
        )
        self.assertEqual(r2["stop_reason"], "early_stop_regression")
        self.assertEqual(r2["best_attempt_index"], 0)
        self.assertEqual(r2["attempts_executed"], 2)

        # 3. Hard cap at 2 repair rounds (3 attempts total)
        r3 = scoring.evaluate_repair_policy(
            [
                {"passed": False, "passed_cases": 0, "error_code": "E201"},
                {"passed": False, "passed_cases": 1, "error_code": "E204"},
                {"passed": False, "passed_cases": 2, "error_code": "E302"},
                {"passed": True, "passed_cases": 3, "error_code": None},
            ],
            max_repair_rounds=2,
        )
        self.assertEqual(r3["stop_reason"], "hard_cap_reached")
        self.assertEqual(r3["attempts_executed"], 3)
        self.assertEqual(r3["best_attempt_index"], 2)

    def test_parse_rust_diagnostic_format(self) -> None:
        parsed = thc_bench.parse_diagnostic("[E201] demo.thc:3:5 (parser): ไม่รู้จักคำสั่ง\n  คำแนะนำ: ใช้ นิยาม\n", 65)
        self.assertEqual(parsed["error_code"], "E201")
        self.assertEqual(parsed["phase"], "PARSE")
        self.assertEqual(parsed["line"], 3)
        self.assertEqual(parsed["display_col"], 5)


if __name__ == "__main__":
    unittest.main()
