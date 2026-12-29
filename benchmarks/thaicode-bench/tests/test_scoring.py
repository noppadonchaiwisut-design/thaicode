"""Unit tests for harness/scoring.py (4-axis metrics & 7-category taxonomy)."""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

_HARNESS_DIR = Path(__file__).resolve().parent.parent / "harness"
if str(_HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(_HARNESS_DIR))

import foreign_syntax as fs  # noqa: E402
import scoring  # noqa: E402


class TestFailureTaxonomy(unittest.TestCase):
    def test_passed_returns_none(self) -> None:
        self.assertIsNone(
            scoring.classify_failure(
                passed=True,
                exit_code=0,
                phase="PASS",
                error_code=None,
            )
        )

    def test_all_seven_taxonomy_categories(self) -> None:
        # 1. Foreign Syntax
        cat1 = scoring.classify_failure(
            passed=False,
            exit_code=65,
            phase="PARSE",
            error_code="E204",
            foreign_scan=fs.scan_source("def f():\n    return 1\n"),
        )
        self.assertEqual(cat1, scoring.TAXONOMY_FOREIGN_SYNTAX)

        # 2. Invented / Legacy Keyword (via legacy token AND via E201)
        cat2a = scoring.classify_failure(
            passed=False,
            exit_code=65,
            phase="PARSE",
            error_code="E204",
            foreign_scan=fs.scan_source("ฟังก์ชัน ก()\nจบ\n"),
        )
        cat2b = scoring.classify_failure(
            passed=False,
            exit_code=65,
            phase="PARSE",
            error_code="E201",
            foreign_scan=fs.scan_source("ให้ย ก = 1\n"),
        )
        self.assertEqual(cat2a, scoring.TAXONOMY_INVENTED_LEGACY_KEYWORD)
        self.assertEqual(cat2b, scoring.TAXONOMY_INVENTED_LEGACY_KEYWORD)

        # 3. Hallucinated Stdlib API
        cat3a = scoring.classify_failure(
            passed=False,
            exit_code=65,
            phase="IMPORT",
            error_code="E401",
            diagnostic_summary='ไม่พบโมดูล "มาตรฐาน/คณิตศาสตร์"',
            foreign_scan=fs.scan_source('นำเข้า "มาตรฐาน/คณิตศาสตร์" เป็น ค\n'),
        )
        cat3b = scoring.classify_failure(
            passed=False,
            exit_code=65,
            phase="RUNTIME",
            error_code="E301",
            diagnostic_summary='ไม่มีสมาชิก "คำนวณปลอม" ในโมดูล "มาตรฐาน/เงินบาท"',
        )
        self.assertEqual(cat3a, scoring.TAXONOMY_HALLUCINATED_STDLIB_API)
        self.assertEqual(cat3b, scoring.TAXONOMY_HALLUCINATED_STDLIB_API)

        # 4. Block / Delimiter / Lexical Error
        cat4 = scoring.classify_failure(
            passed=False,
            exit_code=65,
            phase="PARSE",
            error_code="E202",
        )
        self.assertEqual(cat4, scoring.TAXONOMY_BLOCK_DELIMITER_LEXICAL)

        # 5. Type / Scope / Import Rule Error
        cat5 = scoring.classify_failure(
            passed=False,
            exit_code=65,
            phase="RESOLVE",
            error_code="E251",
        )
        self.assertEqual(cat5, scoring.TAXONOMY_TYPE_SCOPE_IMPORT)

        # 6. Runtime / Stdlib Guard Crash
        cat6 = scoring.classify_failure(
            passed=False,
            exit_code=65,
            phase="STDLIB",
            error_code="E506",
        )
        self.assertEqual(cat6, scoring.TAXONOMY_RUNTIME_STDLIB_GUARD)

        # 7. Logic / Assertion Failure
        cat7 = scoring.classify_failure(
            passed=False,
            exit_code=0,
            phase="HIDDEN_TEST_FAIL",
            error_code=None,
        )
        self.assertEqual(cat7, scoring.TAXONOMY_LOGIC_ASSERTION)


class TestScorecardAndReports(unittest.TestCase):
    def test_cber_zero_when_svr_is_zero(self) -> None:
        rows = [
            {
                "task_id": "A01",
                "track": "A",
                "difficulty": "L1",
                "task_type": "generation",
                "is_code_task": True,
                "attempts_submitted": 1,
                "attempt0_exit_code": 65,
                "attempt0_syntax_valid": False,
                "attempt0_visible_passed": False,
                "attempt0_hidden_passed": False,
                "attempt0_is_pure_thaicode": False,
                "attempt0_failure_category": scoring.TAXONOMY_FOREIGN_SYNTAX,
                "attempt0_error_code": "E204",
                "first_pass_attempt_index": None,
                "has_expected_diagnosis": False,
                "diagnosis_error_code_match": False,
                "diagnosis_line_col_match": False,
                "cases_executed": 2,
                "timeout_count": 0,
                "total_wall_clock_ms": 20.0,
                "tokens_in": 100,
                "tokens_out": 50,
            }
        ]
        sc = scoring.compute_scorecard(rows)
        self.assertEqual(sc["correctness"]["svr"], 0.0)
        self.assertEqual(sc["correctness"]["cber"], 0.0)
        self.assertIsNone(sc["repair_and_diagnostics"]["mean_turns_to_converge"])
        self.assertIsNone(sc["repair_and_diagnostics"]["error_code_match_rate"])

    def test_full_4_axis_metrics_and_report_files(self) -> None:
        rows = [
            # Task 1: Code task passed on attempt 0
            {
                "task_id": "A01",
                "track": "A",
                "difficulty": "L1",
                "task_type": "generation",
                "is_code_task": True,
                "attempts_submitted": 1,
                "attempt0_exit_code": 0,
                "attempt0_syntax_valid": True,
                "attempt0_visible_passed": True,
                "attempt0_hidden_passed": True,
                "attempt0_is_pure_thaicode": True,
                "attempt0_failure_category": None,
                "attempt0_error_code": None,
                "first_pass_attempt_index": 0,
                "has_expected_diagnosis": False,
                "diagnosis_error_code_match": False,
                "diagnosis_line_col_match": False,
                "cases_executed": 9,
                "timeout_count": 0,
                "total_wall_clock_ms": 90.0,
                "tokens_in": 500,
                "tokens_out": 120,
            },
            # Task 2: Code task syntax valid, visible pass, hidden fail on att0 -> repaired on att2
            {
                "task_id": "A02",
                "track": "A",
                "difficulty": "L1",
                "task_type": "generation",
                "is_code_task": True,
                "attempts_submitted": 3,
                "attempt0_exit_code": 65,
                "attempt0_syntax_valid": True,
                "attempt0_visible_passed": True,
                "attempt0_hidden_passed": False,
                "attempt0_is_pure_thaicode": False,
                "attempt0_failure_category": scoring.TAXONOMY_LOGIC_ASSERTION,
                "attempt0_error_code": None,
                "first_pass_attempt_index": 2,
                "has_expected_diagnosis": False,
                "diagnosis_error_code_match": False,
                "diagnosis_line_col_match": False,
                "cases_executed": 10,
                "timeout_count": 1,
                "total_wall_clock_ms": 110.0,
                "tokens_in": 900,
                "tokens_out": 300,
            },
            # Task 3: Grammaticality diagnostic task passed on att0 with exact error_code & line/col
            {
                "task_id": "A09",
                "track": "A",
                "difficulty": "L3",
                "task_type": "grammaticality",
                "is_code_task": False,
                "attempts_submitted": 1,
                "attempt0_exit_code": 0,
                "attempt0_syntax_valid": None,
                "attempt0_visible_passed": True,
                "attempt0_hidden_passed": True,
                "attempt0_is_pure_thaicode": None,
                "attempt0_failure_category": None,
                "attempt0_error_code": None,
                "first_pass_attempt_index": 0,
                "has_expected_diagnosis": True,
                "diagnosis_error_code_match": True,
                "diagnosis_line_col_match": True,
                "cases_executed": 0,
                "timeout_count": 0,
                "total_wall_clock_ms": 0.0,
                "tokens_in": 200,
                "tokens_out": 40,
            },
            # Task 4: Grammaticality diagnostic task matching error_code but wrong line/col, fails
            {
                "task_id": "A10",
                "track": "A",
                "difficulty": "L3",
                "task_type": "grammaticality",
                "is_code_task": False,
                "attempts_submitted": 1,
                "attempt0_exit_code": 65,
                "attempt0_syntax_valid": None,
                "attempt0_visible_passed": False,
                "attempt0_hidden_passed": False,
                "attempt0_is_pure_thaicode": None,
                "attempt0_failure_category": scoring.TAXONOMY_LOGIC_ASSERTION,
                "attempt0_error_code": None,
                "first_pass_attempt_index": None,
                "has_expected_diagnosis": True,
                "diagnosis_error_code_match": True,
                "diagnosis_line_col_match": False,
                "cases_executed": 1,
                "timeout_count": 0,
                "total_wall_clock_ms": 10.0,
                "tokens_in": 200,
                "tokens_out": 40,
            },
        ]

        sc = scoring.compute_scorecard(rows, model_or_agent_id="demo-model", strategy_tag="cot")
        self.assertAlmostEqual(sc["correctness"]["svr"], 1.0)
        self.assertAlmostEqual(sc["correctness"]["pass_at_1_visible"], 0.75)
        self.assertAlmostEqual(sc["correctness"]["pass_at_1_hidden"], 0.5)
        self.assertAlmostEqual(sc["correctness"]["cber"], 0.5)
        self.assertAlmostEqual(sc["language_fidelity"]["lcpr_thc"], 0.5)
        self.assertEqual(sc["language_fidelity"]["failure_taxonomy_counts"][scoring.TAXONOMY_LOGIC_ASSERTION], 2)
        self.assertAlmostEqual(sc["repair_and_diagnostics"]["repair_at_1"], 0.5)
        self.assertAlmostEqual(sc["repair_and_diagnostics"]["repair_at_2"], 0.75)
        self.assertAlmostEqual(sc["repair_and_diagnostics"]["repair_at_3"], 0.75)
        # Converged turns: [1, 3, 1] -> mean = 5/3 = 1.6667
        self.assertAlmostEqual(sc["repair_and_diagnostics"]["mean_turns_to_converge"], 1.6667, places=4)
        self.assertAlmostEqual(sc["repair_and_diagnostics"]["error_code_match_rate"], 1.0)
        self.assertAlmostEqual(sc["repair_and_diagnostics"]["exact_line_col_match_rate"], 0.5)
        self.assertAlmostEqual(sc["efficiency"]["mean_wall_clock_ms"], 10.5)
        self.assertAlmostEqual(sc["efficiency"]["timeout_rate"], 0.05)
        self.assertEqual(sc["efficiency"]["total_tokens_in"], 1800)
        self.assertEqual(sc["efficiency"]["total_tokens_out"], 500)

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "rep"
            paths = scoring.write_reports(sc, out_dir)
            self.assertTrue(paths["scorecard_json"].is_file())
            self.assertTrue(paths["per_task_csv"].is_file())
            self.assertTrue(paths["report_md"].is_file())

            loaded_json = json.loads(paths["scorecard_json"].read_text(encoding="utf-8"))
            self.assertEqual(loaded_json["model_or_agent_id"], "demo-model")

            with paths["per_task_csv"].open("r", encoding="utf-8", newline="") as fh:
                csv_rows = list(csv.DictReader(fh))
            self.assertEqual(len(csv_rows), 4)
            self.assertEqual(csv_rows[0]["task_id"], "A01")

            md_text = paths["report_md"].read_text(encoding="utf-8")
            self.assertIn("Evaluation Scorecard", md_text)
            self.assertIn("LCPR_thc", md_text)
            self.assertIn("A09", md_text)


if __name__ == "__main__":
    unittest.main()
