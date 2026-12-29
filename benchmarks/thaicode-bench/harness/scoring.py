"""4-axis scoring metrics, 7-category failure taxonomy, and report writers for ThaiCode-Bench v0.8.0.

Implements SPEC-THAICODE-V0.8.0 Section 5.3 (Zero-Dependency Python 3.15):
1. Correctness: SVR, Pass@1 (Visible), Pass@1 (Hidden), CBER (0.0 if SVR == 0)
2. Language Fidelity: LCPR_thc + 7-category automatic failure taxonomy
3. Repair & Diagnostics: Repair@1, Repair@2, Repair@3, Mean Turns-to-Converge,
   Error-Code Match Rate, Exact Line/Col Match Rate
4. Efficiency: Mean Wall-Clock (ms), Timeout Rate, total tokens_in / tokens_out
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from foreign_syntax import ForeignSyntaxResult

# Locked 7-category failure taxonomy (SPEC-THAICODE-V0.8.0 Section 5.3)
TAXONOMY_FOREIGN_SYNTAX: str = "Foreign Syntax"
TAXONOMY_INVENTED_LEGACY_KEYWORD: str = "Invented / Legacy Keyword"
TAXONOMY_HALLUCINATED_STDLIB_API: str = "Hallucinated Stdlib API"
TAXONOMY_BLOCK_DELIMITER_LEXICAL: str = "Block / Delimiter / Lexical Error"
TAXONOMY_TYPE_SCOPE_IMPORT: str = "Type / Scope / Import Rule Error"
TAXONOMY_RUNTIME_STDLIB_GUARD: str = "Runtime / Stdlib Guard Crash"
TAXONOMY_LOGIC_ASSERTION: str = "Logic / Assertion Failure"

FAILURE_TAXONOMY_CATEGORIES: tuple[str, ...] = (
    TAXONOMY_FOREIGN_SYNTAX,
    TAXONOMY_INVENTED_LEGACY_KEYWORD,
    TAXONOMY_HALLUCINATED_STDLIB_API,
    TAXONOMY_BLOCK_DELIMITER_LEXICAL,
    TAXONOMY_TYPE_SCOPE_IMPORT,
    TAXONOMY_RUNTIME_STDLIB_GUARD,
    TAXONOMY_LOGIC_ASSERTION,
)

_LEX_PARSE_BLOCK_CODES: frozenset[str] = frozenset(
    {"E101", "E102", "E103", "E104", "E202", "E203", "E204"}
)
_TYPE_SCOPE_IMPORT_CODES: frozenset[str] = frozenset(
    {
        "E205",
        "E251",
        "E252",
        "E253",
        "E254",
        "E255",
        "E301",
        "E302",
        "E304",
        "E401",
        "E402",
        "E403",
        "E404",
        "E405",
        "E406",
        "E407",
    }
)
_RUNTIME_STDLIB_CRASH_CODES: frozenset[str] = frozenset(
    {
        "E303",
        "E305",
        "E306",
        "E307",
        "E501",
        "E502",
        "E503",
        "E504",
        "E505",
        "E506",
        "E507",
        "101",
        "THC-CLI-TIMEOUT",
        "THC-INT-001",
        "THC-INT-INTERNAL",
    }
)
_HALLUCINATED_API_HINTS: tuple[str, ...] = (
    "มาตรฐาน/",
    "ไม่มีสมาชิก",
    "ไม่พบสมาชิก",
    "ในโมดูล",
    "โมดูลมาตรฐาน",
)


def classify_failure(
    *,
    passed: bool,
    exit_code: int,
    phase: str | None,
    error_code: str | None,
    diagnostic_summary: str = "",
    foreign_scan: ForeignSyntaxResult | None = None,
) -> str | None:
    """Automatically map a failed attempt into one of the 7 locked failure categories.

    Returns ``None`` when ``passed`` is True.
    """
    if passed:
        return None

    norm_phase = (phase or "").upper()
    norm_code = (error_code or "").upper()
    summary = diagnostic_summary or ""

    # 1. Foreign Syntax (Python/JS tokens present in failing code)
    if foreign_scan is not None and foreign_scan.foreign_tokens:
        return TAXONOMY_FOREIGN_SYNTAX

    # 2. Invented / Legacy Keyword (v0.1 legacy tokens or E201 unknown/misspelled keyword)
    if foreign_scan is not None and foreign_scan.legacy_tokens:
        return TAXONOMY_INVENTED_LEGACY_KEYWORD
    if norm_code == "E201":
        return TAXONOMY_INVENTED_LEGACY_KEYWORD

    # 3. Hallucinated Stdlib API (non-existent stdlib module or member)
    if norm_code == "E401" and "มาตรฐาน/" in summary:
        return TAXONOMY_HALLUCINATED_STDLIB_API
    if norm_code in {"E301", "E407"} and any(hint in summary for hint in _HALLUCINATED_API_HINTS):
        return TAXONOMY_HALLUCINATED_STDLIB_API

    # 4. Block / Delimiter / Lexical Error
    if norm_code in _LEX_PARSE_BLOCK_CODES or norm_phase in {"LEX", "PARSE"}:
        return TAXONOMY_BLOCK_DELIMITER_LEXICAL

    # 5. Type / Scope / Import Rule Error
    if norm_code in _TYPE_SCOPE_IMPORT_CODES or norm_phase in {"RESOLVE", "IMPORT"}:
        return TAXONOMY_TYPE_SCOPE_IMPORT

    # 6. Runtime / Stdlib Guard Crash (includes Timeout / Internal 101)
    if norm_code in _RUNTIME_STDLIB_CRASH_CODES or norm_phase in {
        "RUNTIME",
        "STDLIB",
        "TIMEOUT",
        "INTERNAL",
    }:
        return TAXONOMY_RUNTIME_STDLIB_GUARD

    # 7. Logic / Assertion Failure (ran cleanly or failed test/classification/diagnosis assertion)
    if exit_code == 0 or norm_phase in {
        "VISIBLE_TEST_FAIL",
        "HIDDEN_TEST_FAIL",
        "CLASSIFICATION_FAIL",
        "DIAGNOSIS_FAIL",
        "NEGATIVE_ASSERT_FAIL",
        "MISSING_SUBMISSION",
    }:
        return TAXONOMY_LOGIC_ASSERTION

    return TAXONOMY_LOGIC_ASSERTION


def _safe_ratio(numerator: int | float, denominator: int | float) -> float:
    if denominator <= 0:
        return 0.0
    return float(numerator) / float(denominator)


def wilson_ci_95(
    successes: int,
    total: int,
    z: float = 1.959963984540054,
) -> dict[str, float]:
    """Compute exact 95% Wilson score confidence interval (Zero-Dependency)."""
    if total <= 0:
        return {"rate": 0.0, "lower": 0.0, "upper": 0.0, "n": 0}
    n = float(total)
    p = max(0.0, min(1.0, float(successes) / n))
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / denom
    return {
        "rate": round(p, 6),
        "lower": round(max(0.0, center - margin), 6),
        "upper": round(min(1.0, center + margin), 6),
        "n": total,
    }


def exact_mcnemar_pvalue(b: int, c: int) -> float:
    """Two-sided exact McNemar test p-value via exact binomial distribution (b, c discordant pairs)."""
    if b < 0 or c < 0:
        raise ValueError("b and c must be non-negative integers")
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    # Two-sided exact p = min(1.0, 2 * sum_{i=0..k} C(n, i) * 0.5^n)
    tail = sum(math.comb(n, i) for i in range(k + 1)) * (0.5**n)
    return round(min(1.0, 2.0 * tail), 10)


def holm_bonferroni_adjust(p_values: Sequence[float]) -> list[float]:
    """Holm-Bonferroni step-down multiple-hypothesis p-value correction."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(float(p) for p in p_values), key=lambda kv: kv[1])
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, (orig_idx, pval) in enumerate(indexed):
        factor = m - rank
        adj = min(1.0, max(running_max, pval * factor))
        running_max = adj
        adjusted[orig_idx] = round(adj, 10)
    return adjusted


def evaluate_repair_policy(
    attempts: Sequence[dict[str, Any]],
    *,
    max_repair_rounds: int = 2,
) -> dict[str, Any]:
    """Apply playbook-v210-02 Compiler-in-the-Loop Repair Policy:
    - Hard Cap: initial attempt (0) + at most `max_repair_rounds` (default 2 -> R1-R2, total <= 3).
    - Early Stopping: stop immediately on 2 consecutive identical error codes OR test pass regression,
      returning the best-passing attempt index.
    """
    max_attempts = 1 + max(0, int(max_repair_rounds))
    best_idx = 0
    best_score = -1
    stop_reason = "completed_all_attempts"
    executed = 0
    prev_err: str | None = None
    prev_passed = -1

    for idx, att in enumerate(attempts[:max_attempts]):
        executed = idx + 1
        passed_cases = int(att.get("passed_cases", 0))
        all_passed = bool(att.get("passed", False))
        err_code = att.get("error_code")

        if passed_cases > best_score or (all_passed and best_score < 10**9):
            best_score = 10**9 if all_passed else passed_cases
            best_idx = idx

        if all_passed:
            stop_reason = "converged_pass"
            break

        if idx > 0 and err_code is not None and err_code == prev_err:
            stop_reason = "early_stop_repeated_error"
            break

        if idx > 0 and passed_cases < prev_passed:
            stop_reason = "early_stop_regression"
            break

        prev_err = str(err_code) if err_code is not None else None
        prev_passed = passed_cases
    else:
        if len(attempts) > max_attempts:
            stop_reason = "hard_cap_reached"

    return {
        "max_repair_rounds": max_repair_rounds,
        "attempts_executed": executed,
        "best_attempt_index": best_idx,
        "stop_reason": stop_reason,
    }


def compute_scorecard(
    task_results: Sequence[dict[str, Any]],
    *,
    model_or_agent_id: str = "unknown",
    strategy_tag: str = "unknown",
    benchmark_version: str = "v0.8.0",
) -> dict[str, Any]:
    """Compute the canonical 4-axis ThaiCode-Bench v0.8.0 scorecard from per-task results."""
    total_tasks = len(task_results)

    code_tasks = [r for r in task_results if r.get("is_code_task", True)]
    code_task_count = len(code_tasks)

    # Axis 1: Correctness (first attempt / attempt_index == 0)
    svr_count = sum(1 for r in code_tasks if r.get("attempt0_syntax_valid") is True)
    svr = _safe_ratio(svr_count, code_task_count) if code_task_count > 0 else 0.0

    pass1_vis_count = sum(1 for r in task_results if r.get("attempt0_visible_passed") is True)
    pass1_hid_count = sum(1 for r in task_results if r.get("attempt0_hidden_passed") is True)
    pass_at_1_visible = _safe_ratio(pass1_vis_count, total_tasks)
    pass_at_1_hidden = _safe_ratio(pass1_hid_count, total_tasks)

    # Spec Section 5.3: CBER = Pass@1 (Hidden) / SVR (0.0 if SVR == 0)
    cber = (pass_at_1_hidden / svr) if svr > 0.0 else 0.0

    # Axis 2: Language Fidelity
    pure_count = sum(1 for r in code_tasks if r.get("attempt0_is_pure_thaicode") is True)
    lcpr_thc = _safe_ratio(pure_count, code_task_count) if code_task_count > 0 else 0.0

    taxonomy_counts: dict[str, int] = {cat: 0 for cat in FAILURE_TAXONOMY_CATEGORIES}
    failed_attempt0_count = 0
    for r in task_results:
        cat = r.get("attempt0_failure_category")
        if cat is not None:
            failed_attempt0_count += 1
            if cat in taxonomy_counts:
                taxonomy_counts[cat] += 1
            else:
                taxonomy_counts[TAXONOMY_LOGIC_ASSERTION] += 1

    taxonomy_rates: dict[str, float] = {
        cat: round(_safe_ratio(count, failed_attempt0_count), 6)
        for cat, count in taxonomy_counts.items()
    }

    # Axis 3: Repair & Diagnostics
    repair_1_count = 0
    repair_2_count = 0
    repair_3_count = 0
    converge_turns: list[int] = []

    diag_eligible = 0
    diag_error_code_matches = 0
    diag_line_col_matches = 0

    for r in task_results:
        first_pass_idx = r.get("first_pass_attempt_index")
        if isinstance(first_pass_idx, int) and first_pass_idx >= 0:
            if first_pass_idx <= 1:
                repair_1_count += 1
            if first_pass_idx <= 2:
                repair_2_count += 1
            if first_pass_idx <= 3:
                repair_3_count += 1
            # 1-based turns to converge (attempt_index=0 -> 1 turn, attempt_index=1 -> 2 turns)
            converge_turns.append(first_pass_idx + 1)

        if r.get("has_expected_diagnosis") is True:
            diag_eligible += 1
            if r.get("diagnosis_error_code_match") is True:
                diag_error_code_matches += 1
            if r.get("diagnosis_line_col_match") is True:
                diag_line_col_matches += 1

    repair_at_1 = _safe_ratio(repair_1_count, total_tasks)
    repair_at_2 = _safe_ratio(repair_2_count, total_tasks)
    repair_at_3 = _safe_ratio(repair_3_count, total_tasks)
    mean_turns_to_converge = (
        round(sum(converge_turns) / len(converge_turns), 4) if converge_turns else None
    )
    error_code_match_rate = (
        round(_safe_ratio(diag_error_code_matches, diag_eligible), 6)
        if diag_eligible > 0
        else None
    )
    exact_line_col_match_rate = (
        round(_safe_ratio(diag_line_col_matches, diag_eligible), 6)
        if diag_eligible > 0
        else None
    )

    # Axis 4: Efficiency
    total_cases_run = sum(int(r.get("cases_executed", 0)) for r in task_results)
    total_wall_ms = sum(float(r.get("total_wall_clock_ms", 0.0)) for r in task_results)
    total_timeouts = sum(int(r.get("timeout_count", 0)) for r in task_results)
    total_tokens_in = sum(int(r.get("tokens_in", 0) or 0) for r in task_results)
    total_tokens_out = sum(int(r.get("tokens_out", 0) or 0) for r in task_results)

    mean_wall_clock_ms = round(_safe_ratio(total_wall_ms, total_cases_run), 3)
    timeout_rate = round(_safe_ratio(total_timeouts, total_cases_run), 6)

    return {
        "schema_version": "1.0",
        "benchmark_version": benchmark_version,
        "model_or_agent_id": model_or_agent_id,
        "strategy_tag": strategy_tag,
        "summary": {
            "total_tasks": total_tasks,
            "code_tasks": code_task_count,
            "diagnostic_tasks": diag_eligible,
            "passed_tasks_any_attempt": len(converge_turns),
        },
        "correctness": {
            "svr": round(svr, 6),
            "svr_count": svr_count,
            "pass_at_1_visible": round(pass_at_1_visible, 6),
            "pass_at_1_visible_count": pass1_vis_count,
            "pass_at_1_hidden": round(pass_at_1_hidden, 6),
            "pass_at_1_hidden_count": pass1_hid_count,
            "cber": round(cber, 6),
            "wilson_ci_95_pass_at_1_hidden": wilson_ci_95(pass1_hid_count, total_tasks),
            "wilson_ci_95_svr": wilson_ci_95(svr_count, code_task_count),
        },
        "language_fidelity": {
            "lcpr_thc": round(lcpr_thc, 6),
            "pure_thaicode_count": pure_count,
            "failed_attempt0_count": failed_attempt0_count,
            "failure_taxonomy_counts": taxonomy_counts,
            "failure_taxonomy_rates": taxonomy_rates,
        },
        "repair_and_diagnostics": {
            "repair_at_1": round(repair_at_1, 6),
            "repair_at_2": round(repair_at_2, 6),
            "repair_at_3": round(repair_at_3, 6),
            "mean_turns_to_converge": mean_turns_to_converge,
            "error_code_match_rate": error_code_match_rate,
            "exact_line_col_match_rate": exact_line_col_match_rate,
        },
        "efficiency": {
            "cases_executed": total_cases_run,
            "mean_wall_clock_ms": mean_wall_clock_ms,
            "timeout_count": total_timeouts,
            "timeout_rate": timeout_rate,
            "total_tokens_in": total_tokens_in,
            "total_tokens_out": total_tokens_out,
        },
        "per_task": list(task_results),
    }


def _fmt_pct(val: float | None) -> str:
    if val is None:
        return "N/A"
    return f"{val * 100:.2f}%"


def _fmt_num(val: float | int | None, digits: int = 3) -> str:
    if val is None:
        return "N/A"
    if isinstance(val, int):
        return str(val)
    return f"{val:.{digits}f}"


def render_markdown_report(scorecard: dict[str, Any]) -> str:
    """Render a concise Thai/English Markdown Scorecard from ``compute_scorecard`` output."""
    summary = scorecard["summary"]
    corr = scorecard["correctness"]
    fid = scorecard["language_fidelity"]
    rep = scorecard["repair_and_diagnostics"]
    eff = scorecard["efficiency"]

    lines: list[str] = [
        f"# ThaiCode-Bench `{scorecard['benchmark_version']}` — Evaluation Scorecard",
        "",
        f"- **Model / Agent:** `{scorecard['model_or_agent_id']}`",
        f"- **Strategy:** `{scorecard['strategy_tag']}`",
        f"- **Tasks Evaluated:** `{summary['total_tasks']}` (Code: `{summary['code_tasks']}`, Diagnostic: `{summary['diagnostic_tasks']}`)",
        "",
        "## 1. ตัวชี้วัดหลัก 4 แกน (`4-Axis Metrics`)",
        "",
        "| แกนประเมิน | ตัวชี้วัด | ค่าที่ได้ |",
        "| :--- | :--- | :---: |",
        f"| **1. Correctness** | `SVR` (Syntax Validity Rate) | `{_fmt_pct(corr['svr'])}` ({corr['svr_count']}/{summary['code_tasks']}) |",
        f"| **1. Correctness** | `Pass@1 (Visible)` | `{_fmt_pct(corr['pass_at_1_visible'])}` ({corr['pass_at_1_visible_count']}/{summary['total_tasks']}) |",
        f"| **1. Correctness** | `Pass@1 (Hidden)` | `{_fmt_pct(corr['pass_at_1_hidden'])}` ({corr['pass_at_1_hidden_count']}/{summary['total_tasks']}) |",
        f"| **1. Correctness** | `CBER` (`Pass@1 Hidden / SVR`) | `{_fmt_num(corr['cber'], 4)}` |",
        f"| **2. Language Fidelity** | `LCPR_thc` (Pure ThaiCode Rate) | `{_fmt_pct(fid['lcpr_thc'])}` ({fid['pure_thaicode_count']}/{summary['code_tasks']}) |",
        f"| **3. Repair & Diagnostics** | `Repair@1 / @2 / @3` | `{_fmt_pct(rep['repair_at_1'])}` / `{_fmt_pct(rep['repair_at_2'])}` / `{_fmt_pct(rep['repair_at_3'])}` |",
        f"| **3. Repair & Diagnostics** | `Mean Turns-to-Converge` | `{_fmt_num(rep['mean_turns_to_converge'], 2)}` |",
        f"| **3. Repair & Diagnostics** | `Error-Code Match Rate` | `{_fmt_pct(rep['error_code_match_rate'])}` |",
        f"| **3. Repair & Diagnostics** | `Exact Line/Col Match Rate` | `{_fmt_pct(rep['exact_line_col_match_rate'])}` |",
        f"| **4. Efficiency** | `Mean Wall-Clock (ms)` | `{_fmt_num(eff['mean_wall_clock_ms'], 2)} ms` |",
        f"| **4. Efficiency** | `Timeout Rate` | `{_fmt_pct(eff['timeout_rate'])}` ({eff['timeout_count']}/{eff['cases_executed']}) |",
        f"| **4. Efficiency** | `Tokens (In / Out)` | `{eff['total_tokens_in']}` / `{eff['total_tokens_out']}` |",
        "",
        "## 2. อนุกรมวิธานความล้มเหลว 7 หมวด (`Attempt 0 Failure Taxonomy`)",
        "",
        "| หมวดความล้มเหลว | จำนวน (ข้อ) | สัดส่วนในข้อที่ตก |",
        "| :--- | :---: | :---: |",
    ]

    for cat in FAILURE_TAXONOMY_CATEGORIES:
        cnt = fid["failure_taxonomy_counts"][cat]
        rate = fid["failure_taxonomy_rates"][cat]
        lines.append(f"| {cat} | {cnt} | {_fmt_pct(rate)} |")

    lines.extend(
        [
            "",
            "## 3. ผลประเมินรายข้อ (`Per-Task Breakdown`)",
            "",
            "| Task | Track | Diff | Type | SVR | Vis@1 | Hid@1 | Pure | First Pass | Failure Category |",
            "| :--- | :---: | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- |",
        ]
    )

    for row in scorecard["per_task"]:
        svr_str = "PASS" if row.get("attempt0_syntax_valid") else ("N/A" if not row.get("is_code_task", True) else "FAIL")
        vis_str = "PASS" if row.get("attempt0_visible_passed") else "FAIL"
        hid_str = "PASS" if row.get("attempt0_hidden_passed") else "FAIL"
        pure_str = "YES" if row.get("attempt0_is_pure_thaicode") else ("N/A" if not row.get("is_code_task", True) else "NO")
        fp = row.get("first_pass_attempt_index")
        fp_str = f"att#{fp}" if isinstance(fp, int) else "-"
        fail_cat = row.get("attempt0_failure_category") or "-"
        lines.append(
            f"| `{row['task_id']}` | {row.get('track', '')} | {row.get('difficulty', '')} "
            f"| {row.get('task_type', '')} | {svr_str} | {vis_str} | {hid_str} "
            f"| {pure_str} | {fp_str} | {fail_cat} |"
        )

    lines.append("")
    return "\n".join(lines)


PER_TASK_CSV_COLUMNS: tuple[str, ...] = (
    "task_id",
    "track",
    "difficulty",
    "task_type",
    "is_code_task",
    "attempts_submitted",
    "attempt0_exit_code",
    "attempt0_syntax_valid",
    "attempt0_visible_passed",
    "attempt0_hidden_passed",
    "attempt0_is_pure_thaicode",
    "attempt0_failure_category",
    "attempt0_error_code",
    "first_pass_attempt_index",
    "diagnosis_error_code_match",
    "diagnosis_line_col_match",
    "cases_executed",
    "timeout_count",
    "total_wall_clock_ms",
    "tokens_in",
    "tokens_out",
)


def write_reports(scorecard: dict[str, Any], out_dir: Path) -> dict[str, Path]:
    """Write ``scorecard.json``, ``per_task.csv``, and ``report.md`` into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "scorecard.json"
    csv_path = out_dir / "per_task.csv"
    md_path = out_dir / "report.md"

    json_path.write_text(
        json.dumps(scorecard, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(PER_TASK_CSV_COLUMNS), extrasaction="ignore")
        writer.writeheader()
        for row in scorecard["per_task"]:
            writer.writerow({col: row.get(col) for col in PER_TASK_CSV_COLUMNS})

    md_path.write_text(render_markdown_report(scorecard), encoding="utf-8", newline="\n")
    return {
        "scorecard_json": json_path,
        "per_task_csv": csv_path,
        "report_md": md_path,
    }
