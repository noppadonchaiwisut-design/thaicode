"""Zero-Dependency Controlled Ablation Study Harness for ThaiCode-Bench v0.8.0 (v1.0.2).

Supports two leakage-free stages without touching ``manifest.sha256`` (189/189):
1. ``--export-prompts``: exports blinded prompt packets for Arms 0-3 strictly from
   ``tasks_visible/`` + ``docs/ai/llms-compact.md`` (never opens ``tests_hidden/`` or
   ``reference_solutions/``).
2. ``--analyze``: evaluates or aggregates per-arm ``scorecard.json`` / ``submission*.jsonl``
   runs across ``n`` trials, computing exact two-sided McNemar p-values and deterministic
   Paired Bootstrap 95% confidence intervals using Python Standard Library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

_SAFE_ARM_NAME_RE: re.Pattern[str] = re.compile(r"^[A-Za-z0-9._-]+$")

REPO_ROOT = Path(__file__).resolve().parent.parent
BENCH_ROOT = REPO_ROOT / "benchmarks" / "thaicode-bench"
VISIBLE_INDEX_PATH = BENCH_ROOT / "tasks_visible" / "index.json"
THCBENCH_SCRIPT = BENCH_ROOT / "harness" / "thc_bench.py"
LLMS_COMPACT_PATH = REPO_ROOT / "docs" / "ai" / "llms-compact.md"

# Stratified 12-task pilot subset: 2 tasks per track A-F spanning L1-L3
STRATIFIED_PILOT_12_TASKS: tuple[str, ...] = (
    "A01",
    "A08",
    "B02",
    "B09",
    "C02",
    "C09",
    "D02",
    "D08",
    "E01",
    "E09",
    "F01",
    "F08",
)

ARM_SPECS: dict[int, dict[str, Any]] = {
    0: {
        "name": "arm0-zero-shot-baseline",
        "include_compact": False,
        "repair_mode": "none",
        "max_iters": 1,
    },
    1: {
        "name": "arm1-compact-passive",
        "include_compact": True,
        "repair_mode": "none",
        "max_iters": 1,
    },
    2: {
        "name": "arm2-compact-repair-v101",
        "include_compact": True,
        "repair_mode": "v1.0.1-basic-json",
        "max_iters": 3,
    },
    3: {
        "name": "arm3-compact-repair-v102-additive",
        "include_compact": True,
        "repair_mode": "v1.0.2-additive-json",
        "max_iters": 3,
    },
}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_arm_system_prompt(arm: int, compact_text: str) -> str:
    """Build deterministic system framing for the specified experimental arm."""
    if arm not in ARM_SPECS:
        raise ValueError(f"Unsupported arm {arm}; expected one of {sorted(ARM_SPECS)}")
    spec = ARM_SPECS[arm]
    parts = [
        "You are solving a ThaiCode (.thc) programming benchmark task.",
        "Return strictly valid ThaiCode source files or requested diagnostic answers.",
    ]
    if spec["include_compact"]:
        parts.append("\n--- THAICODE COMPACT CONTEXT ---\n" + compact_text.strip())
    if spec["repair_mode"] == "v1.0.1-basic-json":
        parts.append(
            "\nVerification protocol: run `thc check --json` (up to 3 repair iterations) "
            "using basic diagnostic fields (`code`, `stage`, `message`, `span`, `hint`). "
            "Stop immediately on Exit 70/101."
        )
    elif spec["repair_mode"] == "v1.0.2-additive-json":
        parts.append(
            "\nVerification protocol: run `thc check --json` (up to 3 repair iterations) "
            "using v1.0.2 additive fields (`summary`, `truncated`, `suppressed_codes`, `found`, "
            "`expected`, `applicability`, `replacement`, `secondary_span`, `doc_ref`). "
            "Apply `MachineApplicable` replacements directly when safe. Stop immediately on Exit 70/101."
        )
    return "\n".join(parts) + "\n"


def export_prompts(
    *,
    arm: int,
    subset: str = "pilot12",
    out_path: Path,
    bench_root: Path = BENCH_ROOT,
    compact_path: Path = LLMS_COMPACT_PATH,
) -> dict[str, Any]:
    """Export blinded prompt JSONL strictly from ``tasks_visible/`` (zero hidden leakage)."""
    if arm not in ARM_SPECS:
        raise ValueError(f"Unsupported arm {arm}; expected one of {sorted(ARM_SPECS)}")
    if ARM_SPECS[arm]["include_compact"] and not compact_path.is_file():
        raise FileNotFoundError(
            f"Compact context file required for Arm {arm} not found: {compact_path}"
        )
    visible_root = (bench_root / "tasks_visible").resolve()
    index_file = visible_root / "index.json"
    index_data = json.loads(index_file.read_text(encoding="utf-8"))
    compact_text = compact_path.read_text(encoding="utf-8") if ARM_SPECS[arm]["include_compact"] else ""
    system_prompt = build_arm_system_prompt(arm, compact_text)

    allowed_ids = set(STRATIFIED_PILOT_12_TASKS) if subset == "pilot12" else None
    core_60_only = subset == "full60"
    records: list[dict[str, Any]] = []

    for entry in index_data.get("tasks", []):
        task_id = str(entry["task_id"])
        if allowed_ids is not None and task_id not in allowed_ids:
            continue
        if core_60_only and str(entry.get("track", "")) not in {"A", "B", "C", "D", "E", "F"}:
            continue
        vis_rel = str(entry["visible_path"])
        if "tests_hidden" in vis_rel or "reference_solutions" in vis_rel:
            raise ValueError(f"Refusing to read non-visible path: {vis_rel}")
        vis_path = (bench_root / Path(vis_rel)).resolve()
        if not vis_path.is_relative_to(visible_root):
            raise ValueError(f"Refusing to read path outside tasks_visible/: {vis_rel}")
        task_obj = json.loads(vis_path.read_text(encoding="utf-8"))

        records.append(
            {
                "schema_version": "1.0",
                "arm": arm,
                "arm_name": ARM_SPECS[arm]["name"],
                "subset": subset,
                "task_id": task_id,
                "track": task_obj.get("track"),
                "difficulty": task_obj.get("difficulty"),
                "task_type": task_obj.get("task_type"),
                "project_mode": task_obj.get("project_mode"),
                "max_iters": ARM_SPECS[arm]["max_iters"],
                "context_sha256": _sha256_text(compact_text) if ARM_SPECS[arm]["include_compact"] else None,
                "context_bytes": len(compact_text.encode("utf-8")) if ARM_SPECS[arm]["include_compact"] else 0,
                "system_prompt": system_prompt,
                "user_prompt_th": task_obj.get("prompt_th", ""),
                "starter_files": task_obj.get("starter_files", {}),
                "candidate_snippet": task_obj.get("candidate_snippet"),
                "repair_seed": task_obj.get("repair_seed"),
                "visible_tests": task_obj.get("visible_tests", []),
            }
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="\n") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    return {
        "ok": True,
        "arm": arm,
        "arm_name": ARM_SPECS[arm]["name"],
        "subset": subset,
        "tasks_exported": len(records),
        "out_path": str(out_path),
    }


def mcnemar_exact_pvalue(b: int, c: int) -> float:
    """Compute exact two-sided McNemar p-value using binomial tail via ``math.comb``.

    - ``b``: pairs where treatment passed and baseline failed.
    - ``c``: pairs where treatment failed and baseline passed.
    """
    n = b + c
    if n <= 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2**n)
    return min(1.0, round(2.0 * tail, 6))


def bootstrap_paired_ci(
    deltas: list[float],
    *,
    n_resamples: int = 2000,
    seed: int = 20261226,
) -> dict[str, float]:
    """Deterministic Paired Bootstrap 95% confidence interval for mean delta."""
    if not deltas:
        return {"mean_delta": 0.0, "ci95_low": 0.0, "ci95_high": 0.0}
    n = len(deltas)
    mean_delta = sum(deltas) / n
    if n == 1:
        val = round(mean_delta, 6)
        return {"mean_delta": val, "ci95_low": val, "ci95_high": val}

    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(n_resamples):
        total = 0.0
        for _ in range(n):
            total += deltas[rng.randrange(n)]
        means.append(total / n)
    means.sort()
    lo_idx = max(0, int(0.025 * (n_resamples - 1)))
    hi_idx = min(n_resamples - 1, int(0.975 * (n_resamples - 1)))
    return {
        "mean_delta": round(mean_delta, 6),
        "ci95_low": round(means[lo_idx], 6),
        "ci95_high": round(means[hi_idx], 6),
    }


def _load_arm_scorecards(
    input_path: Path,
    *,
    eval_cache_dir: Path,
) -> list[dict[str, Any]]:
    """Load one or more ``scorecard.json`` files (evaluating ``submission*.jsonl`` if needed)."""
    scorecards: list[dict[str, Any]] = []
    if input_path.is_file():
        if input_path.suffix == ".json":
            scorecards.append(json.loads(input_path.read_text(encoding="utf-8")))
            return scorecards
        if input_path.suffix == ".jsonl":
            out_dir = eval_cache_dir / input_path.stem
            out_dir.mkdir(parents=True, exist_ok=True)
            sc_path = out_dir / "scorecard.json"
            if sc_path.exists():
                sc_path.unlink()
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    str(THCBENCH_SCRIPT),
                    "--evaluate",
                    str(input_path),
                    "--out-dir",
                    str(out_dir),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            if proc.returncode != 0 or not sc_path.is_file():
                raise RuntimeError(
                    f"thc_bench.py failed (rc={proc.returncode}): {proc.stderr or proc.stdout[:200]}"
                )
            scorecards.append(json.loads(sc_path.read_text(encoding="utf-8")))
            return scorecards
        raise ValueError(f"Unsupported input file type: {input_path}")

    if input_path.is_dir():
        json_cards = sorted(input_path.rglob("scorecard.json"))
        if json_cards:
            for card_path in json_cards:
                scorecards.append(json.loads(card_path.read_text(encoding="utf-8")))
            return scorecards
        for sub_file in sorted(input_path.glob("*.jsonl")):
            scorecards.extend(_load_arm_scorecards(sub_file, eval_cache_dir=eval_cache_dir))
        return scorecards

    raise FileNotFoundError(f"Ablation arm input path not found: {input_path}")


def _mean_std(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "std": 0.0}
    mean = sum(values) / len(values)
    if len(values) < 2:
        return {"mean": round(mean, 6), "std": 0.0}
    var = sum((x - mean) ** 2 for x in values) / (len(values) - 1)
    return {"mean": round(mean, 6), "std": round(math.sqrt(var), 6)}


def _extract_task_metric_bool(row: dict[str, Any], metric: str) -> bool | None:
    """Extract boolean pass indicator for ``metric`` from a single ``per_task`` row."""
    if metric == "pass_at_1_hidden":
        if "attempt0_hidden_passed" not in row or row["attempt0_hidden_passed"] is None:
            return None
        return bool(row["attempt0_hidden_passed"])
    if metric == "repair_at_3":
        if "first_pass_attempt_index" in row:
            fp = row["first_pass_attempt_index"]
            return isinstance(fp, int) and 0 <= fp <= 3
        if "attempt0_hidden_passed" in row and row["attempt0_hidden_passed"] is not None:
            return bool(row["attempt0_hidden_passed"])
        return None
    if metric == "lcpr_thc":
        val = row.get("attempt0_is_pure_thaicode")
        if val is None:
            return None
        return bool(val)
    raise ValueError(f"Unknown ablation metric: {metric}")


def _per_task_metric_rates(scorecards: list[dict[str, Any]], metric: str) -> dict[str, float]:
    """Compute per-task pass rate strictly over runs where the task was evaluated."""
    buckets: dict[str, list[float]] = {}
    for sc in scorecards:
        for row in sc.get("per_task", []):
            val = _extract_task_metric_bool(row, metric)
            if val is None:
                continue
            tid = str(row["task_id"])
            buckets.setdefault(tid, []).append(1.0 if val else 0.0)
    return {tid: sum(vals) / len(vals) for tid, vals in sorted(buckets.items())}


def _compare_task_level_metric(
    left_cards: list[dict[str, Any]],
    right_cards: list[dict[str, Any]],
    metric: str,
    *,
    seed: int,
) -> dict[str, Any]:
    """Task-clustered paired Bootstrap 95% CI + task-level exact McNemar (zero pseudoreplication)."""
    left_rates = _per_task_metric_rates(left_cards, metric)
    right_rates = _per_task_metric_rates(right_cards, metric)
    common_tasks = sorted(set(left_rates) & set(right_rates))
    deltas = [right_rates[t] - left_rates[t] for t in common_tasks]

    # Strictly 1 paired Bernoulli observation per task (never pool n repeated runs!)
    multi_run = max(len(left_cards), len(right_cards)) > 1
    mcnemar_unit = "task_majority" if multi_run else "task_single_run"
    b_count = 0
    c_count = 0
    for tid in common_tasks:
        lp = left_rates[tid] >= 0.5
        rp = right_rates[tid] >= 0.5
        if rp and not lp:
            b_count += 1
        elif lp and not rp:
            c_count += 1

    return {
        "common_tasks": len(common_tasks),
        "mcnemar_unit": mcnemar_unit,
        "mcnemar_b_treatment_only": b_count,
        "mcnemar_c_baseline_only": c_count,
        "mcnemar_exact_p": mcnemar_exact_pvalue(b_count, c_count),
        "delta": bootstrap_paired_ci(deltas, seed=seed),
    }


def analyze_ablation_runs(
    arm_scorecards: dict[str, list[dict[str, Any]]],
    *,
    out_dir: Path | None = None,
    seed: int = 20261226,
) -> dict[str, Any]:
    """Aggregate per-arm metrics and compute task-clustered paired statistical comparisons."""
    arms_summary: dict[str, dict[str, Any]] = {}
    for arm_name, cards in arm_scorecards.items():
        if not cards:
            continue
        arms_summary[arm_name] = {
            "runs": len(cards),
            "tasks_per_run": int(cards[0]["summary"]["total_tasks"]),
            "pass_at_1_hidden": _mean_std([float(c["correctness"]["pass_at_1_hidden"]) for c in cards]),
            "pass_at_1_visible": _mean_std([float(c["correctness"]["pass_at_1_visible"]) for c in cards]),
            "svr": _mean_std([float(c["correctness"]["svr"]) for c in cards]),
            "lcpr_thc": _mean_std([float(c["language_fidelity"]["lcpr_thc"]) for c in cards]),
            "repair_at_1": _mean_std([float(c["repair_and_diagnostics"]["repair_at_1"]) for c in cards]),
            "repair_at_3": _mean_std([float(c["repair_and_diagnostics"]["repair_at_3"]) for c in cards]),
            "mean_tokens_in": _mean_std([float(c["efficiency"]["total_tokens_in"]) for c in cards]),
            "mean_tokens_out": _mean_std([float(c["efficiency"]["total_tokens_out"]) for c in cards]),
        }

    arm_names = list(arms_summary.keys())
    comparisons: list[dict[str, Any]] = []
    if len(arm_names) >= 2:
        pairs_to_compare: list[tuple[str, str]] = []
        base = arm_names[0]
        for other in arm_names[1:]:
            pairs_to_compare.append((base, other))
        for idx in range(1, len(arm_names) - 1):
            pair = (arm_names[idx], arm_names[idx + 1])
            if pair not in pairs_to_compare:
                pairs_to_compare.append(pair)

        for left, right in pairs_to_compare:
            p1_cmp = _compare_task_level_metric(
                arm_scorecards[left], arm_scorecards[right], "pass_at_1_hidden", seed=seed
            )
            r3_cmp = _compare_task_level_metric(
                arm_scorecards[left], arm_scorecards[right], "repair_at_3", seed=seed
            )
            lcpr_cmp = _compare_task_level_metric(
                arm_scorecards[left], arm_scorecards[right], "lcpr_thc", seed=seed
            )
            comparisons.append(
                {
                    "baseline": left,
                    "treatment": right,
                    "common_tasks": p1_cmp["common_tasks"],
                    "paired_runs": min(len(arm_scorecards[left]), len(arm_scorecards[right])),
                    "mcnemar_unit": p1_cmp["mcnemar_unit"],
                    "mcnemar_b_treatment_only": p1_cmp["mcnemar_b_treatment_only"],
                    "mcnemar_c_baseline_only": p1_cmp["mcnemar_c_baseline_only"],
                    "mcnemar_exact_p": p1_cmp["mcnemar_exact_p"],
                    "pass_at_1_hidden_delta": p1_cmp["delta"],
                    "metrics": {
                        "pass_at_1_hidden": p1_cmp,
                        "repair_at_3": r3_cmp,
                        "lcpr_thc": lcpr_cmp,
                    },
                }
            )

    report = {
        "schema_version": "1.0",
        "ok": True,
        "arms": arms_summary,
        "paired_comparisons": comparisons,
    }

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "ablation_summary.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        (out_dir / "ablation_summary.md").write_text(
            render_ablation_markdown(report),
            encoding="utf-8",
            newline="\n",
        )

    return report


def render_ablation_markdown(report: dict[str, Any]) -> str:
    """Render concise Markdown summary of Controlled Ablation Study metrics."""
    lines = [
        "# ThaiCode-Bench v0.8.0 — Controlled Ablation Study Summary (`v1.0.2`)",
        "",
        "## Per-Arm Aggregate Metrics",
        "| Arm | Runs | Tasks | Pass@1 (Hidden) | SVR | LCPR_thc | Repair@3 | Mean Tokens In |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for arm_name, stats in report["arms"].items():
        p1 = stats["pass_at_1_hidden"]
        svr = stats["svr"]
        lcpr = stats["lcpr_thc"]
        r3 = stats["repair_at_3"]
        tok = stats["mean_tokens_in"]
        lines.append(
            f"| `{arm_name}` | {stats['runs']} | {stats['tasks_per_run']} | "
            f"{p1['mean'] * 100:.2f}% ± {p1['std'] * 100:.2f}% | "
            f"{svr['mean'] * 100:.2f}% | {lcpr['mean'] * 100:.2f}% | "
            f"{r3['mean'] * 100:.2f}% | {tok['mean']:.0f} |"
        )
    if report["paired_comparisons"]:
        lines.extend(
            [
                "",
                "## Task-Clustered Paired Statistical Comparisons (`Pass@1 Hidden`, `Repair@3`, `LCPR_thc`)",
                "| Comparison | Metric | Tasks | Δ Mean | Bootstrap 95% CI | Task McNemar (b / c) | Exact p-value |",
                "| :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for cmp_row in report["paired_comparisons"]:
            for m_key, m_label in (
                ("pass_at_1_hidden", "Pass@1 Hidden"),
                ("repair_at_3", "Repair@3"),
                ("lcpr_thc", "LCPR_thc"),
            ):
                m_stats = cmp_row["metrics"][m_key]
                d = m_stats["delta"]
                lines.append(
                    f"| `{cmp_row['treatment']}` vs `{cmp_row['baseline']}` | {m_label} | "
                    f"{m_stats['common_tasks']} | "
                    f"{d['mean_delta'] * 100:+.2f}% | "
                    f"[{d['ci95_low'] * 100:+.2f}%, {d['ci95_high'] * 100:+.2f}%] | "
                    f"{m_stats['mcnemar_b_treatment_only']} / {m_stats['mcnemar_c_baseline_only']} | "
                    f"{m_stats['mcnemar_exact_p']:.4f} |"
                )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="ThaiCode v1.0.2 Zero-Dependency Controlled Ablation Study Harness"
    )
    parser.add_argument("--export-prompts", action="store_true", help="Export blinded prompt JSONL")
    parser.add_argument("--arm", type=int, choices=(0, 1, 2, 3), default=1, help="Experimental arm (0-3)")
    parser.add_argument("--subset", choices=("pilot12", "full60"), default="pilot12", help="Task subset")
    parser.add_argument("--out", type=Path, default=None, help="Output JSONL path for --export-prompts")

    parser.add_argument("--analyze", action="store_true", help="Analyze arm scorecards/submissions")
    parser.add_argument(
        "--arm-input",
        action="append",
        default=[],
        help="Arm input in form name=path_to_dir_or_file (repeatable)",
    )
    parser.add_argument("--out-dir", type=Path, default=None, help="Output report directory for --analyze")
    args = parser.parse_args(argv)

    if args.export_prompts:
        if args.out is None:
            parser.error("--export-prompts requires --out <path.jsonl>")
        res = export_prompts(arm=args.arm, subset=args.subset, out_path=args.out)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.analyze:
        if len(args.arm_input) < 2 or args.out_dir is None:
            parser.error("--analyze requires at least two --arm-input entries and --out-dir")
        cache_dir = args.out_dir / "_evaluated_cache"
        arm_cards: dict[str, list[dict[str, Any]]] = {}
        for spec in args.arm_input:
            if "=" not in spec:
                parser.error(f"Invalid --arm-input {spec!r}; expected name=path")
            arm_name, raw_path = spec.split("=", 1)
            clean_arm = arm_name.strip()
            if not _SAFE_ARM_NAME_RE.match(clean_arm) or clean_arm in {".", ".."}:
                parser.error(
                    f"Unsafe arm name {clean_arm!r}; must match ^[A-Za-z0-9._-]+$ without path separators"
                )
            arm_cards[clean_arm] = _load_arm_scorecards(
                Path(raw_path.strip()),
                eval_cache_dir=cache_dir / clean_arm,
            )
        report = analyze_ablation_runs(arm_cards, out_dir=args.out_dir)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    parser.error("Specify either --export-prompts or --analyze")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
