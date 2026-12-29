"""Unit tests integrating the Conformance Suite and Fuzz Corpus into ``unittest``."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFORMANCE_RUNNER_PATH = REPO_ROOT / "scripts" / "run_conformance.py"
FUZZER_PATH = REPO_ROOT / "scripts" / "fuzz_thaicode.py"
FUZZ_CORPUS_DIR = REPO_ROOT / "tests" / "fuzz_corpus"


def _load_script(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestConformanceAndFuzz(unittest.TestCase):
    """W2 integration: Language-Agnostic Conformance Oracle + Fuzz Regression Corpus."""

    def test_conformance_suite_hashes_and_all_cases_pass(self) -> None:
        runner_mod = _load_script(CONFORMANCE_RUNNER_PATH, "_thaicode_run_conformance")
        result = runner_mod.run_conformance(check_hash=True)
        self.assertTrue(
            result["ok"],
            msg=f"Conformance suite failures: {result.get('failures')}",
        )
        self.assertGreaterEqual(result["total"], 50)
        self.assertEqual(result["passed"], result["total"])
        self.assertEqual(result["failed"], 0)

    def test_fuzz_corpus_regression_oracles(self) -> None:
        fuzz_mod = _load_script(FUZZER_PATH, "_thaicode_fuzz")
        corpus_files = sorted(FUZZ_CORPUS_DIR.glob("*.thc"))
        self.assertGreaterEqual(len(corpus_files), 8)
        for cf in corpus_files:
            with self.subTest(corpus_file=cf.name):
                src = cf.read_text(encoding="utf-8")
                violations = fuzz_mod.verify_source_oracles(
                    src,
                    mode="both",
                    timeout_sec=0.5,
                    max_fuel_steps=5000,
                )
                self.assertEqual(violations, [], msg=f"{cf.name}: {violations}")

    def test_deterministic_mini_fuzz_campaign_zero_violations(self) -> None:
        fuzz_mod = _load_script(FUZZER_PATH, "_thaicode_fuzz")
        result = fuzz_mod.run_fuzz_campaign(
            seed=20261225,
            iterations=100,
            mode="both",
            timeout_sec=0.25,
        )
        self.assertTrue(
            result["ok"],
            msg=f"Fuzz violations: {result.get('failures')}",
        )
        self.assertEqual(result["passed"], 100)

    def test_two_stage_fuzz_minimizer_shrinks_lines_and_clusters(self) -> None:
        fuzz_mod = _load_script(FUZZER_PATH, "_thaicode_fuzz")
        noisy_src = (
            "// บรรทัดที่ไม่เกี่ยว 1\n"
            "ให้ ก = 100\n"
            "ให้ ข = 200\n"
            "ให้ ค = ก + ข\n"
            "แสดง(ค)\n"
            "ให้ พิเศษ = น้ำใจ + 999999 + ปุ่ม\n"
            "ให้ ง = 300\n"
            "แสดง(ง)\n"
            "ให้ จ = [1, 2, 3, 4, 5]\n"
            "แสดง(จ)\n"
        )
        # Synthetic failure predicate triggered solely by presence of Thai cluster "น้ำ"
        minimized, stats = fuzz_mod.minimize_failing_source(
            noisy_src,
            lambda s: "น้ำ" in s,
            max_steps=400,
        )
        self.assertIn("น้ำ", minimized)
        self.assertEqual(minimized, "น้ำ")
        self.assertLess(stats["min_chars"], stats["orig_chars"] * 0.2)
        self.assertEqual(stats["min_lines"], 1)
        self.assertGreater(stats["steps"], 0)

    def test_oracle5_differential_comparator_detects_all_divergences(self) -> None:
        fuzz_mod = _load_script(FUZZER_PATH, "_thaicode_fuzz")
        span = {
            "line": 1,
            "end_line": 1,
            "col": 1,
            "end_col": 4,
            "display_col": 1,
            "byte_start": 0,
            "byte_end": 3,
        }
        base_ok = {
            "returncode": 0,
            "stderr": "",
            "parse_error": None,
            "payload": {"ok": True, "exit_code": 0, "stdout": "สวัสดี\n", "diagnostics": []},
        }
        same_crlf = {
            "returncode": 0,
            "stderr": "",
            "parse_error": None,
            "payload": {"ok": True, "exit_code": 0, "stdout": "สวัสดี\r\n", "diagnostics": []},
        }
        self.assertEqual(
            fuzz_mod.compare_differential_results({"py315": base_ok, "py314": same_crlf}, mode="run"),
            [],
        )

        # Stdout mismatch detected
        diff_out = {
            "returncode": 0,
            "stderr": "",
            "parse_error": None,
            "payload": {"ok": True, "exit_code": 0, "stdout": "ต่างกัน\n", "diagnostics": []},
        }
        v_out = fuzz_mod.compare_differential_results({"py315": base_ok, "py314": diff_out}, mode="run")
        self.assertTrue(any("stdout mismatch" in item for item in v_out))

        # Check-mode additive field / truncation mismatch detected
        err_a = {
            "returncode": 65,
            "stderr": "",
            "parse_error": None,
            "payload": {
                "ok": False,
                "exit_code": 65,
                "truncated": False,
                "suppressed_codes": [],
                "summary": {"total": 1, "shown": 1, "suppressed": 0, "stages": {"parser": 1}},
                "diagnostics": [
                    {
                        "stage": "parser",
                        "code": "E201",
                        "span": span,
                        "found": "def",
                        "expected": ["นิยาม"],
                        "applicability": "MachineApplicable",
                        "doc_ref": "docs/ai/errors.md#e201",
                    }
                ],
            },
        }
        err_b = {
            "returncode": 65,
            "stderr": "",
            "parse_error": None,
            "payload": {
                "ok": False,
                "exit_code": 65,
                "truncated": True,
                "suppressed_codes": ["E204"],
                "summary": {"total": 6, "shown": 5, "suppressed": 1, "stages": {"parser": 6}},
                "diagnostics": [
                    {
                        "stage": "parser",
                        "code": "E201",
                        "span": span,
                        "found": "def",
                        "expected": ["นิยาม"],
                        "applicability": "MaybeIncorrect",
                        "doc_ref": "docs/ai/errors.md#e201",
                    }
                ],
            },
        }
        v_chk = fuzz_mod.compare_differential_results({"py315": err_a, "thc_exe": err_b}, mode="check")
        self.assertTrue(any("applicability mismatch" in item for item in v_chk))
        self.assertTrue(any("truncated mismatch" in item for item in v_chk))
        self.assertTrue(any("summary.total mismatch" in item for item in v_chk))

        # L1: replacement, secondary_span, and diagnostics[1:] divergences are also caught
        err_multi_a = {
            "returncode": 65,
            "stderr": "",
            "parse_error": None,
            "payload": {
                "ok": False,
                "exit_code": 65,
                "truncated": False,
                "suppressed_codes": [],
                "summary": {"total": 2, "shown": 2, "suppressed": 0, "stages": {"parser": 2}},
                "diagnostics": [
                    {**err_a["payload"]["diagnostics"][0], "replacement": "นิยาม", "secondary_span": None},
                    {**err_a["payload"]["diagnostics"][0], "code": "E202", "replacement": None, "secondary_span": {"line": 1}},
                ],
            },
        }
        err_multi_b = {
            "returncode": 65,
            "stderr": "",
            "parse_error": None,
            "payload": {
                "ok": False,
                "exit_code": 65,
                "truncated": False,
                "suppressed_codes": [],
                "summary": {"total": 2, "shown": 2, "suppressed": 0, "stages": {"parser": 2}},
                "diagnostics": [
                    {**err_a["payload"]["diagnostics"][0], "replacement": "ฟังก์ชัน", "secondary_span": None},
                    {**err_a["payload"]["diagnostics"][0], "code": "E202", "replacement": None, "secondary_span": {"line": 2}},
                ],
            },
        }
        v_multi = fuzz_mod.compare_differential_results({"a": err_multi_a, "b": err_multi_b}, mode="check")
        self.assertTrue(any("diag[0].replacement mismatch" in item for item in v_multi))
        self.assertTrue(any("diag[1].secondary_span mismatch" in item for item in v_multi))

    def test_h3_and_m1_clean_env_timeout_and_surrogate_saving(self) -> None:
        import os
        import subprocess
        import tempfile
        from unittest import mock

        fuzz_mod = _load_script(FUZZER_PATH, "_thaicode_fuzz")
        self.assertTrue(fuzz_mod._is_workspace_module_cmd(["python", "-B", "-m", "thaicode"]))
        self.assertFalse(fuzz_mod._is_workspace_module_cmd(["C:/bin/thc.exe"]))

        captured_envs: list[dict[str, str]] = []

        def _fake_run(cmd: list[str], **kwargs: Any) -> Any:
            captured_envs.append(dict(kwargs["env"]))
            return subprocess.CompletedProcess(cmd, 0, b'{"ok": true, "exit_code": 0}', b"")

        with tempfile.TemporaryDirectory() as tmpdir:
            src_file = Path(tmpdir) / "case.thc"
            src_file.write_text("แสดง(1)\n", encoding="utf-8")
            with mock.patch.dict(
                os.environ,
                {"PYTHONPATH": "C:/stale/wrong", "PYTHONUTF8": "1", "PYTHONIOENCODING": "cp874"},
            ), mock.patch.object(fuzz_mod.subprocess, "run", side_effect=_fake_run):
                fuzz_mod._run_subprocess_target(["python", "-m", "thaicode"], src_file, mode="check", timeout_sec=1.0)
                fuzz_mod._run_subprocess_target(["C:/bin/thc.exe"], src_file, mode="check", timeout_sec=1.0)

            self.assertEqual(captured_envs[0]["PYTHONPATH"], str(fuzz_mod.SRC_DIR))
            self.assertNotIn("PYTHONPATH", captured_envs[1])
            self.assertNotIn("PYTHONUTF8", captured_envs[1])
            self.assertNotIn("PYTHONIOENCODING", captured_envs[1])

            # M1: subprocess.TimeoutExpired handled cleanly without crashing campaign
            with mock.patch.object(
                fuzz_mod.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired(cmd=["thc.exe"], timeout=2.0),
            ):
                res_to = fuzz_mod._run_subprocess_target(["thc.exe"], src_file, mode="run", timeout_sec=0.5)
            self.assertEqual(res_to["returncode"], 124)
            self.assertIn("hung", res_to["parse_error"])

            # M1: lone high surrogate saved safely without UnicodeEncodeError
            escaped = fuzz_mod._escape_surrogates_in_json('{"src": "สวัสดี\ud800"}')
            self.assertIn("\\ud800", escaped)
            escaped.encode("utf-8")


if __name__ == "__main__":
    unittest.main()
