"""Unit tests for ThaiCode v1.0.2 M4: Controlled Ablation Harness & Pyodide SQLite PoC."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from thaicode.web_bridge import probe_host_capabilities, probe_host_capabilities_json

REPO_ROOT = Path(__file__).resolve().parent.parent
ABLATION_SCRIPT = REPO_ROOT / "scripts" / "ablation_bench.py"
POC_SQLITE_SCRIPT = REPO_ROOT / "scripts" / "poc_sqlite_pyodide.py"
POC_HTML_PATH = REPO_ROOT / "web" / "poc-sqlite.html"
PROTOCOL_MD_PATH = REPO_ROOT / "docs" / "ai" / "ablation-protocol-v1.0.2.md"


def _load_script(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_mock_scorecard(
    arm_name: str,
    pass_flags: list[bool],
    *,
    repair_indices: list[int | None] | None = None,
    pure_flags: list[bool] | None = None,
) -> dict[str, Any]:
    n = len(pass_flags)
    passed = sum(1 for x in pass_flags if x)
    rate = passed / n if n else 0.0
    rep_idx = (
        repair_indices
        if repair_indices is not None
        else [0 if flag else None for flag in pass_flags]
    )
    p_flags = pure_flags if pure_flags is not None else list(pass_flags)
    rep3_count = sum(1 for fp in rep_idx if isinstance(fp, int) and 0 <= fp <= 3)
    rep3_rate = rep3_count / n if n else 0.0
    pure_count = sum(1 for p in p_flags if p)
    pure_rate = pure_count / n if n else 0.0
    per_task = [
        {
            "task_id": f"T{idx + 1:02d}",
            "attempt0_hidden_passed": flag,
            "attempt0_visible_passed": flag,
            "attempt0_is_pure_thaicode": p_flags[idx],
            "first_pass_attempt_index": rep_idx[idx],
        }
        for idx, flag in enumerate(pass_flags)
    ]
    return {
        "schema_version": "1.0",
        "benchmark_version": "v0.8.0",
        "model_or_agent_id": "mock-model",
        "strategy_tag": arm_name,
        "summary": {
            "total_tasks": n,
            "code_tasks": n,
            "diagnostic_tasks": 0,
            "passed_tasks_any_attempt": rep3_count,
        },
        "correctness": {
            "svr": rate,
            "svr_count": passed,
            "pass_at_1_visible": rate,
            "pass_at_1_visible_count": passed,
            "pass_at_1_hidden": rate,
            "pass_at_1_hidden_count": passed,
            "cber": 1.0 if rate > 0 else 0.0,
        },
        "language_fidelity": {
            "lcpr_thc": pure_rate,
            "pure_thaicode_count": pure_count,
            "failed_attempt0_count": n - passed,
            "failure_taxonomy_counts": {},
            "failure_taxonomy_rates": {},
        },
        "repair_and_diagnostics": {
            "repair_at_1": rep3_rate,
            "repair_at_2": rep3_rate,
            "repair_at_3": rep3_rate,
            "mean_turns_to_converge": 1.0 if rep3_count else None,
            "error_code_match_rate": None,
            "exact_line_col_match_rate": None,
        },
        "efficiency": {
            "cases_executed": n,
            "mean_wall_clock_ms": 12.0,
            "timeout_count": 0,
            "timeout_rate": 0.0,
            "total_tokens_in": 1000 * n,
            "total_tokens_out": 200 * n,
        },
        "per_task": per_task,
    }


class TestM4AblationAndSqlitePoc(unittest.TestCase):
    """Verify Controlled Ablation Study harness and Pyodide sqlite3 readiness PoC."""

    def test_ablation_prompt_export_pilot12_and_full60_zero_leakage(self) -> None:
        self.assertTrue(PROTOCOL_MD_PATH.is_file())
        ablation = _load_script(ABLATION_SCRIPT, "_thaicode_ablation_bench")

        with tempfile.TemporaryDirectory() as tmpdir:
            p_pilot = Path(tmpdir) / "arm3_pilot12.jsonl"
            res_p = ablation.export_prompts(arm=3, subset="pilot12", out_path=p_pilot)
            self.assertTrue(res_p["ok"])
            self.assertEqual(res_p["tasks_exported"], 12)

            lines = [json.loads(ln) for ln in p_pilot.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(lines), 12)
            self.assertEqual(
                {r["task_id"] for r in lines},
                set(ablation.STRATIFIED_PILOT_12_TASKS),
            )
            for row in lines:
                self.assertIn("v1.0.2 additive fields", row["system_prompt"])
                self.assertGreater(row["context_bytes"], 4000)
                self.assertNotIn("hidden_tests", row)
                self.assertNotIn("reference_path", row)

            p_zero = Path(tmpdir) / "arm0_full60.jsonl"
            res_z = ablation.export_prompts(arm=0, subset="full60", out_path=p_zero)
            self.assertEqual(res_z["tasks_exported"], 60)
            z_first = json.loads(p_zero.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(z_first["context_bytes"], 0)
            self.assertIsNone(z_first["context_sha256"])

    def test_ablation_mcnemar_bootstrap_and_report_generation(self) -> None:
        ablation = _load_script(ABLATION_SCRIPT, "_thaicode_ablation_bench")
        # Exact McNemar sanity: b=8, c=0 -> 2 * (1/256) = 0.0078125 -> 0.007812
        p_sig = ablation.mcnemar_exact_pvalue(8, 0)
        self.assertLess(p_sig, 0.01)
        self.assertEqual(ablation.mcnemar_exact_pvalue(0, 0), 1.0)

        ci = ablation.bootstrap_paired_ci([0.5, 0.5, 1.0, 0.5, 1.0], seed=42)
        self.assertGreater(ci["mean_delta"], 0.0)
        self.assertLessEqual(ci["ci95_low"], ci["mean_delta"])
        self.assertGreaterEqual(ci["ci95_high"], ci["mean_delta"])

        arm_cards = {
            "arm0": [_make_mock_scorecard("arm0", [False] * 10 + [True] * 2)],
            "arm1": [_make_mock_scorecard("arm1", [False] * 4 + [True] * 8)],
            "arm3": [_make_mock_scorecard("arm3", [False] * 1 + [True] * 11)],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir) / "summary"
            report = ablation.analyze_ablation_runs(arm_cards, out_dir=out_dir)
            self.assertTrue(report["ok"])
            self.assertTrue((out_dir / "ablation_summary.json").is_file())
            self.assertTrue((out_dir / "ablation_summary.md").is_file())
            self.assertEqual(len(report["paired_comparisons"]), 3)
            # arm3 vs arm0: 9 newly passing, 0 regressions -> exact p < 0.01
            arm3_vs_0 = next(
                c
                for c in report["paired_comparisons"]
                if c["baseline"] == "arm0" and c["treatment"] == "arm3"
            )
            self.assertEqual(arm3_vs_0["mcnemar_b_treatment_only"], 9)
            self.assertEqual(arm3_vs_0["mcnemar_c_baseline_only"], 0)
            self.assertLess(arm3_vs_0["mcnemar_exact_p"], 0.01)

    def test_h5_no_mcnemar_pseudoreplication_and_repair3_lcpr_paired_metrics(self) -> None:
        ablation = _load_script(ABLATION_SCRIPT, "_thaicode_ablation_bench")
        # Repeat identical 12-task run 5 times where only 2 tasks improve:
        # Task-level McNemar MUST give b=2, c=0, p=0.5 (NEVER b=10, p=0.00195!)
        base_run = _make_mock_scorecard("arm2", [False] * 10 + [True] * 2, repair_indices=[None] * 10 + [0, 0])
        treat_run = _make_mock_scorecard(
            "arm3",
            [False] * 8 + [True] * 4,
            repair_indices=[1] * 8 + [0] * 4,  # Repair@3 lifts 10 tasks (+8 on attempt 1, +2 on attempt 0)
            pure_flags=[True] * 12,
        )
        rep = ablation.analyze_ablation_runs({"arm2": [base_run] * 5, "arm3": [treat_run] * 5})
        cmp_row = rep["paired_comparisons"][0]
        self.assertEqual(cmp_row["mcnemar_unit"], "task_majority")
        self.assertEqual(cmp_row["mcnemar_b_treatment_only"], 2)
        self.assertEqual(cmp_row["mcnemar_c_baseline_only"], 0)
        self.assertEqual(cmp_row["mcnemar_exact_p"], 0.5)

        # Repair@3 and LCPR_thc metrics must be evaluated separately from Pass@1
        r3 = cmp_row["metrics"]["repair_at_3"]
        self.assertEqual(r3["mcnemar_b_treatment_only"], 10)
        self.assertLess(r3["mcnemar_exact_p"], 0.01)
        self.assertGreater(r3["delta"]["mean_delta"], 0.8)

        lcpr = cmp_row["metrics"]["lcpr_thc"]
        self.assertEqual(lcpr["mcnemar_b_treatment_only"], 10)
        self.assertLess(lcpr["mcnemar_exact_p"], 0.01)

    def test_m2_fail_closed_missing_compact_stale_scorecard_and_unsafe_arm_name(self) -> None:
        import subprocess
        from unittest import mock

        ablation = _load_script(ABLATION_SCRIPT, "_thaicode_ablation_bench")
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            # Missing compact context for Arm 1 must fail fast (never silent Arm 0 fallback)
            with self.assertRaises(FileNotFoundError):
                ablation.export_prompts(
                    arm=1,
                    subset="pilot12",
                    out_path=root / "out.jsonl",
                    compact_path=root / "nonexistent.md",
                )

            # Stale scorecard.json must be deleted and non-zero thc_bench exit must raise
            sub_file = root / "bad.jsonl"
            sub_file.write_text("{invalid\n", encoding="utf-8")
            cache_dir = root / "cache"
            stale_dir = cache_dir / "bad"
            stale_dir.mkdir(parents=True, exist_ok=True)
            stale_card = stale_dir / "scorecard.json"
            stale_card.write_text('{"stale": true}', encoding="utf-8")
            with mock.patch.object(
                ablation.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(["thc_bench"], 65, "", "bad jsonl"),
            ):
                with self.assertRaises(RuntimeError):
                    ablation._load_arm_scorecards(sub_file, eval_cache_dir=cache_dir)
            self.assertFalse(stale_card.exists())

            # Unsafe arm name with path traversal rejected by CLI parser
            import contextlib
            import io

            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm_exit:
                ablation.main(
                    [
                        "--analyze",
                        "--arm-input",
                        "../evil=" + str(root),
                        "--arm-input",
                        "ok=" + str(root),
                        "--out-dir",
                        str(root / "out"),
                    ]
                )
            self.assertNotEqual(cm_exit.exception.code, 0)

    def test_sqlite_poc_checks_and_web_bridge_capability_probe(self) -> None:
        poc = _load_script(POC_SQLITE_SCRIPT, "_thaicode_poc_sqlite")
        report = poc.run_sqlite_poc_checks(include_file_wal=True)
        self.assertTrue(report["ok"], msg=f"SQLite PoC failed: {report}")
        for name, ok in report["checks"].items():
            self.assertTrue(ok, msg=f"SQLite PoC check {name} failed")

        cap = probe_host_capabilities()
        self.assertTrue(cap["ok"])
        self.assertTrue(cap["sqlite3_available"])
        self.assertTrue(cap["sqlite_memory_ok"])
        self.assertTrue(cap["lang_spec_v1_modules_unchanged"])
        self.assertEqual(cap["http_supported"], not cap["is_emscripten"])
        parsed_json = json.loads(probe_host_capabilities_json())
        self.assertEqual(parsed_json["sqlite_version"], cap["sqlite_version"])

    def test_poc_sqlite_html_xss_safe_and_coep_ready(self) -> None:
        self.assertTrue(POC_HTML_PATH.is_file())
        raw = POC_HTML_PATH.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        html = raw.decode("utf-8")
        self.assertIn('loadPackage("sqlite3")', html)
        self.assertIn("crossOriginIsolated", html)
        self.assertIn("probe_host_capabilities", html)
        self.assertIn("set_authorizer", html)
        self.assertNotIn("innerHTML", html)
        self.assertNotIn("fonts.googleapis.com", html)


if __name__ == "__main__":
    unittest.main()
