"""Unit tests for harness/thc_bench.py (manifest tamper fail-closed, evaluate, export)."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

_BENCH_ROOT = Path(__file__).resolve().parent.parent
_HARNESS_DIR = _BENCH_ROOT / "harness"
_THAICODE_SRC = _BENCH_ROOT.parent.parent / "src"
if str(_HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(_HARNESS_DIR))

import thc_bench  # noqa: E402


def _run_cli(argv: list[str]) -> tuple[int, dict]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = thc_bench.main(argv)
    payload = json.loads(buf.getvalue())
    return rc, payload


def _build_mini_bench(root: Path) -> Path:
    """Create a self-contained 2-task mini benchmark (1 generation + 1 grammaticality) in temp dir."""
    bench = root / "mini-bench"
    (bench / "tasks_visible" / "A-syntax-grammaticality").mkdir(parents=True)
    (bench / "tests_hidden" / "A").mkdir(parents=True)
    (bench / "reference_solutions" / "A").mkdir(parents=True)
    (bench / "harness").mkdir(parents=True)
    (bench / "reports").mkdir(parents=True)

    (bench / "README.md").write_text("# Mini Bench\n", encoding="utf-8", newline="\n")
    (bench / "canary.txt").write_text(thc_bench.CANARY_STRING + "\n", encoding="utf-8", newline="\n")
    (bench / "harness" / "dummy.py").write_text("# harness stub\n", encoding="utf-8", newline="\n")

    # Task T01: generation
    t01_vis = {
        "schema_version": "1.0",
        "benchmark_version": "v0.8.0",
        "canary_string": thc_bench.CANARY_STRING,
        "task_id": "T01",
        "track": "A",
        "difficulty": "L1",
        "task_type": "generation",
        "project_mode": "single_file",
        "title_th": "บวกสอง",
        "prompt_th": "เขียนฟังก์ชัน บวกสอง(ก) คืนค่า ก + 2",
        "required_modules": [],
        "forbidden_patterns": [],
        "starter_files": {"main.thc": ""},
        "candidate_snippet": None,
        "repair_seed": None,
        "visible_tests": [
            {
                "id": "vis_1",
                "append_code": "แสดง(บวกสอง(3))",
                "stdin": None,
                "expected_exit_code": 0,
                "expected_error_code": None,
                "expected_stdout": "5\n",
            }
        ],
        "tags": ["test"],
    }
    t01_hid = {
        "schema_version": "1.0",
        "task_id": "T01",
        "canary_string": thc_bench.CANARY_STRING,
        "expected_classification": None,
        "expected_diagnosis": {"error_code": None, "line": None, "display_col": None},
        "hidden_tests": [
            {
                "id": "hid_1",
                "append_code": "แสดง(บวกสอง(-2))",
                "stdin": None,
                "expected_exit_code": 0,
                "expected_error_code": None,
                "expected_stdout": "0\n",
            }
        ],
    }
    t01_ref = "นิยาม บวกสอง(ก)\n    คืนค่า ก + 2\nจบ\n"

    # Task T02: grammaticality (invalid E251)
    t02_vis = {
        "schema_version": "1.0",
        "benchmark_version": "v0.8.0",
        "canary_string": thc_bench.CANARY_STRING,
        "task_id": "T02",
        "track": "A",
        "difficulty": "L2",
        "task_type": "grammaticality",
        "project_mode": "single_file",
        "title_th": "คืนค่านอกฟังก์ชัน",
        "prompt_th": "จำแนกความถูกกฎ",
        "required_modules": [],
        "forbidden_patterns": [],
        "starter_files": {},
        "candidate_snippet": "ให้ ก = 1\nคืนค่า ก\n",
        "repair_seed": None,
        "visible_tests": [
            {
                "id": "vis_1",
                "snippet": "ให้ ก = 1\nคืนค่า ก\n",
                "expected_classification": "invalid",
                "expected_exit_code": 65,
                "expected_error_code": "E251",
                "expected_line": 2,
                "expected_display_col": 1,
                "expected_stdout": None,
            }
        ],
        "tags": ["grammaticality"],
    }
    t02_hid = {
        "schema_version": "1.0",
        "task_id": "T02",
        "canary_string": thc_bench.CANARY_STRING,
        "expected_classification": "invalid",
        "expected_diagnosis": {"error_code": "E251", "line": 2, "display_col": 1},
        "hidden_tests": [
            {
                "id": "hid_1",
                "snippet": "นิยาม ฟ()\n    คืนค่า 1\nจบ\nแสดง(ฟ())\n",
                "expected_classification": "valid",
                "expected_exit_code": 0,
                "expected_error_code": None,
                "expected_stdout": "1\n",
            }
        ],
    }
    t02_ref = {
        "schema_version": "1.0",
        "task_id": "T02",
        "canary_string": thc_bench.CANARY_STRING,
        "classification_answer": "invalid",
        "diagnosis_answer": {"error_code": "E251", "line": 2, "display_col": 1},
    }

    index = {
        "schema_version": "1.0",
        "benchmark_version": "v0.8.0",
        "canary_string": thc_bench.CANARY_STRING,
        "total_tasks": 2,
        "tasks": [
            {
                "task_id": "T01",
                "track": "A",
                "difficulty": "L1",
                "task_type": "generation",
                "project_mode": "single_file",
                "visible_path": "tasks_visible/A-syntax-grammaticality/T01.json",
                "hidden_path": "tests_hidden/A/T01.json",
                "reference_path": "reference_solutions/A/T01.thc",
            },
            {
                "task_id": "T02",
                "track": "A",
                "difficulty": "L2",
                "task_type": "grammaticality",
                "project_mode": "single_file",
                "visible_path": "tasks_visible/A-syntax-grammaticality/T02.json",
                "hidden_path": "tests_hidden/A/T02.json",
                "reference_path": "reference_solutions/A/T02.json",
            },
        ],
    }

    (bench / "tasks_visible" / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    (bench / "tasks_visible" / "A-syntax-grammaticality" / "T01.json").write_text(
        json.dumps(t01_vis, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    (bench / "tests_hidden" / "A" / "T01.json").write_text(
        json.dumps(t01_hid, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    (bench / "reference_solutions" / "A" / "T01.thc").write_text(
        t01_ref, encoding="utf-8", newline="\n"
    )
    (bench / "tasks_visible" / "A-syntax-grammaticality" / "T02.json").write_text(
        json.dumps(t02_vis, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    (bench / "tests_hidden" / "A" / "T02.json").write_text(
        json.dumps(t02_hid, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    (bench / "reference_solutions" / "A" / "T02.json").write_text(
        json.dumps(t02_ref, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    return bench


class TestThcBenchCore(unittest.TestCase):
    def test_exit_codes_locked_in_frozendict(self) -> None:
        self.assertIsInstance(thc_bench.EXIT_CODES, frozendict)
        self.assertEqual(
            dict(thc_bench.EXIT_CODES),
            {
                "OK": 0,
                "USAGE": 64,
                "CODE": 65,
                "NOINPUT": 66,
                "INTERNAL_BUG": 70,
                "OSERR": 71,
                "PANIC": 101,
                "TIMEOUT": 124,
                "SYNTAX": 65,
                "RUNTIME": 65,
                "INTERNAL": 101,
            },
        )

    def test_six_stage_diagnostic_parser_parity(self) -> None:
        stderr = (
            'ข้อผิดพลาด [STDLIB E506] ที่ main.thc บรรทัด 4 คอลัมน์ 9:\n'
            '  รูปแบบตัวเลขหรือเงินบาทไม่ถูกต้อง\n'
        )
        parsed = thc_bench.parse_diagnostic(stderr, 65)
        self.assertEqual(parsed["phase"], "STDLIB")
        self.assertEqual(parsed["error_code"], "E506")
        self.assertEqual(parsed["line"], 4)
        self.assertEqual(parsed["display_col"], 9)

        parsed_int70 = thc_bench.parse_diagnostic(
            "ข้อผิดพลาดภายในระบบ [INTERNAL 70 / THC-INT-001]: crash", 70
        )
        self.assertEqual(parsed_int70["phase"], "INTERNAL")
        self.assertEqual(parsed_int70["error_code"], "THC-INT-001")

        parsed_int70_raw = thc_bench.parse_diagnostic("unexpected crash", 70)
        self.assertEqual(parsed_int70_raw["phase"], "INTERNAL")
        self.assertEqual(parsed_int70_raw["error_code"], "THC-INT-INTERNAL")

        parsed_timeout = thc_bench.parse_diagnostic(
            "ข้อผิดพลาด [CLI THC-CLI-TIMEOUT] หมดเวลา", 124
        )
        self.assertEqual(parsed_timeout["phase"], "TIMEOUT")
        self.assertEqual(parsed_timeout["error_code"], "THC-CLI-TIMEOUT")

        parsed_io = thc_bench.parse_diagnostic(
            'ข้อผิดพลาด [IO THC-IO-NOT-FOUND] ไม่พบไฟล์ "missing.thc"', 66
        )
        self.assertEqual(parsed_io["phase"], "IO")
        self.assertEqual(parsed_io["error_code"], "THC-IO-NOT-FOUND")

        parsed_internal = thc_bench.parse_diagnostic("[INTERNAL 101] boom", 101)
        self.assertEqual(parsed_internal["phase"], "INTERNAL")
        self.assertEqual(parsed_internal["error_code"], "101")

    def test_cli_contract_v1_runtime_svr_and_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bench = _build_mini_bench(root)
            tasks = thc_bench.load_benchmark_tasks(bench)
            t01 = tasks[0]

            # 1. Valid syntax that hits RUNTIME E303 (exit 65) must preserve syntax_valid=True (SVR)
            runtime_err_attempt = {
                "attempt_index": 0,
                "files": {"main.thc": "นิยาม บวกสอง(ก)\n    คืนค่า ก / 0\nจบ\n"},
            }
            ev_rt = thc_bench.evaluate_attempt(
                task=t01,
                attempt=runtime_err_attempt,
                thaicode_src=_THAICODE_SRC,
                timeout=5.0,
            )
            self.assertEqual(ev_rt["exit_code"], 65)
            self.assertTrue(ev_rt["syntax_valid"])
            self.assertFalse(ev_rt["visible_passed"])
            self.assertFalse(ev_rt["hidden_passed"])
            self.assertEqual(ev_rt["phase"], "RUNTIME")
            self.assertEqual(ev_rt["error_code"], "E303")
            self.assertEqual(ev_rt["failure_category"], "Runtime / Stdlib Guard Crash")

            # 2. Infinite loop must fail with Exit 124 (TIMEOUT) and increment timeout_count
            timeout_attempt = {
                "attempt_index": 0,
                "files": {"main.thc": "นิยาม บวกสอง(ก)\n    ขณะที่ จริง\n        ให้ ข = 1\n    จบ\nจบ\n"},
            }
            ev_to = thc_bench.evaluate_attempt(
                task=t01,
                attempt=timeout_attempt,
                thaicode_src=_THAICODE_SRC,
                timeout=0.5,
            )
            self.assertEqual(ev_to["exit_code"], 124)
            self.assertEqual(ev_to["phase"], "TIMEOUT")
            self.assertEqual(ev_to["error_code"], "THC-CLI-TIMEOUT")
            self.assertGreaterEqual(ev_to["timeout_count"], 1)
            self.assertEqual(ev_to["failure_category"], "Runtime / Stdlib Guard Crash")

    def test_manifest_l2_hitl_guard_and_fail_closed_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bench = _build_mini_bench(Path(tmp))

            # 1. Refuses --generate-manifest without --i-approved-l2-hitl
            rc, data = _run_cli(["--generate-manifest", "--bench-root", str(bench)])
            self.assertEqual(rc, 101)
            self.assertEqual(data["phase"], "L2_HITL_REQUIRED")
            self.assertFalse((bench / "manifest.sha256").exists())

            # 2. --generate-manifest --dry-run succeeds without writing file
            rc, data = _run_cli(["--generate-manifest", "--dry-run", "--bench-root", str(bench)])
            self.assertEqual(rc, 0)
            self.assertTrue(data["dry_run"])
            self.assertGreater(data["hashed_files_count"], 0)
            self.assertFalse((bench / "manifest.sha256").exists())

            # 3. --generate-manifest --i-approved-l2-hitl writes manifest and --check-hash-only passes
            rc, data = _run_cli(
                ["--generate-manifest", "--i-approved-l2-hitl", "--bench-root", str(bench)]
            )
            self.assertEqual(rc, 0)
            self.assertTrue((bench / "manifest.sha256").is_file())

            rc, data = _run_cli(["--check-hash-only", "--bench-root", str(bench)])
            self.assertEqual(rc, 0)
            self.assertTrue(data["manifest_hash_ok"])

            # 4. Tamper 1 byte in tests_hidden -> Fail-Closed Exit 101 on check-hash-only & self-check
            hid_file = bench / "tests_hidden" / "A" / "T01.json"
            original = hid_file.read_text(encoding="utf-8")
            hid_file.write_text(original + " ", encoding="utf-8", newline="\n")

            rc_hash, data_hash = _run_cli(["--check-hash-only", "--bench-root", str(bench)])
            self.assertEqual(rc_hash, 101)
            self.assertFalse(data_hash["manifest_hash_ok"])

            rc_self, data_self = _run_cli(
                ["--self-check", "--bench-root", str(bench), "--thaicode-src", str(_THAICODE_SRC)]
            )
            self.assertEqual(rc_self, 101)
            self.assertEqual(data_self["phase"], "MANIFEST_PRE_CHECK_FAIL")

            # Restore and inject unregistered extra file -> Fail-Closed Exit 101
            hid_file.write_text(original, encoding="utf-8", newline="\n")
            extra_file = bench / "tests_hidden" / "A" / "sneaky.json"
            extra_file.write_text("{}", encoding="utf-8", newline="\n")
            rc_extra, _ = _run_cli(["--check-hash-only", "--bench-root", str(bench)])
            self.assertEqual(rc_extra, 101)

    def test_evaluate_generates_json_csv_markdown_and_tracks_repair(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bench = _build_mini_bench(root)
            rc_gen, _ = _run_cli(
                ["--generate-manifest", "--i-approved-l2-hitl", "--bench-root", str(bench)]
            )
            self.assertEqual(rc_gen, 0)

            # Build submission.jsonl:
            # T01 fails attempt 0 with Python `def` (Foreign Syntax), repairs cleanly on attempt 1
            # T02 passes attempt 0 with exact error_code + line + display_col
            sub_path = root / "submission.jsonl"
            records = [
                {
                    "task_id": "T01",
                    "model_or_agent_id": "test-agent-v1",
                    "strategy_tag": "repair-loop",
                    "attempts": [
                        {
                            "attempt_index": 0,
                            "files": {"main.thc": "def บวกสอง(ก):\n    return ก + 2\n"},
                            "classification_answer": None,
                            "diagnosis_answer": None,
                            "tokens_in": 300,
                            "tokens_out": 80,
                        },
                        {
                            "attempt_index": 1,
                            "files": {"main.thc": "นิยาม บวกสอง(ก)\n    คืนค่า ก + 2\nจบ\n"},
                            "classification_answer": None,
                            "diagnosis_answer": None,
                            "tokens_in": 400,
                            "tokens_out": 90,
                        },
                    ],
                },
                {
                    "task_id": "T02",
                    "model_or_agent_id": "test-agent-v1",
                    "strategy_tag": "repair-loop",
                    "attempts": [
                        {
                            "attempt_index": 0,
                            "files": {},
                            "classification_answer": "invalid",
                            "diagnosis_answer": {"error_code": "E251", "line": 2, "display_col": 1},
                            "tokens_in": 150,
                            "tokens_out": 30,
                        }
                    ],
                },
            ]
            sub_path.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
                encoding="utf-8",
                newline="\n",
            )

            out_dir = root / "reports_out"
            rc, payload = _run_cli(
                [
                    "--evaluate",
                    str(sub_path),
                    "--out-dir",
                    str(out_dir),
                    "--bench-root",
                    str(bench),
                    "--thaicode-src",
                    str(_THAICODE_SRC),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(payload["manifest_hash_ok"])
            self.assertEqual(payload["correctness"]["svr"], 0.0)
            self.assertEqual(payload["correctness"]["cber"], 0.0)
            self.assertAlmostEqual(payload["correctness"]["pass_at_1_hidden"], 0.5)
            self.assertAlmostEqual(payload["repair_and_diagnostics"]["repair_at_1"], 1.0)
            self.assertAlmostEqual(payload["repair_and_diagnostics"]["mean_turns_to_converge"], 1.5)
            self.assertAlmostEqual(payload["repair_and_diagnostics"]["error_code_match_rate"], 1.0)
            self.assertAlmostEqual(payload["repair_and_diagnostics"]["exact_line_col_match_rate"], 1.0)
            self.assertEqual(payload["language_fidelity"]["lcpr_thc"], 0.0)
            self.assertEqual(
                payload["language_fidelity"]["failure_taxonomy_counts"]["Foreign Syntax"], 1
            )

            self.assertTrue((out_dir / "scorecard.json").is_file())
            self.assertTrue((out_dir / "per_task.csv").is_file())
            self.assertTrue((out_dir / "report.md").is_file())

    def test_export_public_bundle_dry_run_and_actual_excludes_hidden_and_reference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bench = _build_mini_bench(root)
            _run_cli(["--generate-manifest", "--i-approved-l2-hitl", "--bench-root", str(bench)])

            public_out = root / "public_release"
            rc_dry, dry_data = _run_cli(
                [
                    "--export-public-bundle",
                    "--out",
                    str(public_out),
                    "--dry-run",
                    "--bench-root",
                    str(bench),
                ]
            )
            self.assertEqual(rc_dry, 0)
            self.assertTrue(dry_data["dry_run"])
            self.assertFalse(public_out.exists())
            exported_list = dry_data["exported_files"]
            self.assertIn("README.md", exported_list)
            self.assertIn("canary.txt", exported_list)
            self.assertIn("tasks_visible/index.json", exported_list)
            for rel in exported_list:
                self.assertFalse(rel.startswith("tests_hidden/"), f"Leaked hidden file: {rel}")
                self.assertFalse(rel.startswith("reference_solutions/"), f"Leaked reference file: {rel}")
                self.assertNotEqual(rel, "manifest.sha256")

            # Actual export
            rc_real, _ = _run_cli(
                [
                    "--export-public-bundle",
                    "--out",
                    str(public_out),
                    "--bench-root",
                    str(bench),
                ]
            )
            self.assertEqual(rc_real, 0)
            self.assertTrue((public_out / "tasks_visible" / "index.json").is_file())
            self.assertFalse((public_out / "tests_hidden").exists())
            self.assertFalse((public_out / "reference_solutions").exists())
            self.assertFalse((public_out / "manifest.sha256").exists())

            # Unsafe --out inside bench_root must be rejected with 101
            rc_unsafe, unsafe_data = _run_cli(
                [
                    "--export-public-bundle",
                    "--out",
                    str(bench / "nested_out"),
                    "--dry-run",
                    "--bench-root",
                    str(bench),
                ]
            )
            self.assertEqual(rc_unsafe, 101)
            self.assertEqual(unsafe_data["phase"], "EXPORT_UNSAFE_OUT_DIR")


if __name__ == "__main__":
    unittest.main()
