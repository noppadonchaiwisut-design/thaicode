"""Zero-Dependency Grammar-Aware, Mutation, Minimizer & Differential Fuzzer for ThaiCode v1.0.2.

Tests ThaiCode against 5 Failure Oracles using Python Standard Library only:
- Oracle 1 (Firewall / No Unhandled Crash): never Exit 70/101, never raw Python traceback.
- Oracle 2 (Strict Exit Code Set): exit code must be in {0, 65, 124} for in-memory text runs.
- Oracle 3 (Strict --json Envelope): valid UTF-8 No-BOM JSON on stdout, zero ANSI,
  zero raw C1/DEL/Bidi/U+2028/U+2029, matching exit_code, empty stderr.
- Oracle 4 (Resource / Hang Guard): bounded wall-clock & Tier 1 Fuel budget.
- Oracle 5 (Differential Parity — v1.0.2): identical exit_code, ok, normalized stdout,
  and diagnostic (stage, code, span, additive fields) across Py3.15 vs Py3.14 vs thc.exe.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
import shlex
import subprocess
import sys
import tempfile
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from thaicode._compat import iter_graphemes
from thaicode.cli import main as cli_main
from thaicode.diagnostics import EXIT_INTERNAL_ERROR, EXIT_PANIC, LangError
from thaicode.evaluator import Evaluator
from thaicode.formatter import canonical_ast, extract_comments, format_source
from thaicode.lexer import tokenize
from thaicode.migrate import migrate_source_bytes
from thaicode.parser import parse
from thaicode.runner import Runner

FMT_WIDTH_SWEEP: tuple[int, ...] = (1, 5, 12, 16, 17, 19, 20, 40, 80, 100)

ALLOWED_TEXT_EXITS: frozenset[int] = frozenset({0, 65, 124})
FORBIDDEN_RAW_JSON_CHARS: frozenset[str] = frozenset(
    {
        "\x7f",
        *(chr(c) for c in range(0x80, 0xA0)),
        "\u2028",
        "\u2029",
        "\u202a",
        "\u202b",
        "\u202c",
        "\u202d",
        "\u202e",
        "\u2066",
        "\u2067",
        "\u2068",
        "\u2069",
    }
)

_THAI_IDENT_SEEDS: tuple[str, ...] = (
    "ก",
    "ข",
    "น้ำ",
    "ค่า๑",
    "ปุ่ม",
    "ก่ำ",
    "ตัวแปร",
    "ผลรวม",
    "ราคา_VAT",
)

_THAI_HAZARD_FRAGMENTS: tuple[str, ...] = (
    "ก\u0e48\u0e38",           # WTT tone before below vowel
    "น\u0e4d\u0e32",           # decomposed sara am
    "เเ",                      # double sara e
    "\u200b",                  # ZWSP
    "\u202e",                  # Bidi RLO
    "\u2028",                  # LS
    "\x1b[31m",                # ANSI ESC
    "\x7f",                    # DEL
    "\x85",                    # C1 NEL
    "๑๒๓",                     # Thai digits
    "9" * 4500,                # huge int literal
    "9 ** 9 ** 9",             # power DoS
    "10.0 ** 308 * 10.0",      # float inf overflow
    "10 ** 310 + 1.0",         # int+float overflow
    'นำเข้า "มาตรฐาน/JSON" เป็น จ\nจ.อ่าน_JSON("1e500")',
    'ให้ ก = "สวัสดี\ud800"',   # lone surrogate
    "-0.0",
    "def f()",
    "print(1)",
    'นำเข้า "NUL.thc" เป็น น',
    'นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\nง.เงินบาท(0.1)',
    'นำเข้า "มาตรฐาน/JSON" เป็น จ\nจ.อ่าน_JSON("[[[[[[[")',
)

_SEED_PROGRAMS: tuple[str, ...] = (
    "ให้ ก = 1 + 2 * 3\nแสดง(ก)\n",
    "ให้ พ = { 1: 'ก', จริง: 'ข' }\nแสดง(พ[1], พ[จริง])\n",
    "สำหรับ ก = 1 ถึง 3\n    แสดง(ก)\nจบ\n",
    "นิยาม ฟ(ก)\n    ถ้า ก <= 0\n        คืนค่า 0\n    จบ\n    คืนค่า ฟ(ก - 1) + 1\nจบ\nแสดง(ฟ(3))\n",
    "ให้ ล = [1, 2, 3]\nล[0] = 99\nแสดง(ล)\n",
    'นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\nแสดง(ง.บวก("0.1", "0.2"))\n',
    'นำเข้า "มาตรฐาน/วันที่" เป็น ว\nแสดง(ว.ตรวจปีอธิกสุรทิน_พศ(2567))\n',
    'นำเข้า "มาตรฐาน/JSON" เป็น จ\nแสดง(จ.แปลงเป็น_JSON({ "ก": [1, 2] }))\n',
)


def _gen_expr(rng: random.Random, depth: int = 0) -> str:
    if depth >= 3:
        return rng.choice(
            [
                str(rng.randint(-100, 100)),
                "0.0",
                "-0.0",
                "จริง",
                "เท็จ",
                "ว่าง",
                '"ไทยโค้ด"',
                '"น้ำใจ"',
                rng.choice(_THAI_IDENT_SEEDS),
            ]
        )
    kind = rng.randint(0, 7)
    if kind == 0:
        op = rng.choice(["+", "-", "*", "/", "%", "**", "==", "!=", "<", ">", "และ", "หรือ"])
        return f"({_gen_expr(rng, depth + 1)} {op} {_gen_expr(rng, depth + 1)})"
    if kind == 1:
        op = rng.choice(["-", "+", "ไม่ "])
        return f"{op}{_gen_expr(rng, depth + 1)}"
    if kind == 2:
        items = ", ".join(_gen_expr(rng, depth + 1) for _ in range(rng.randint(0, 3)))
        return f"[{items}]"
    if kind == 3:
        pairs = ", ".join(
            f'"{rng.choice(_THAI_IDENT_SEEDS)}": {_gen_expr(rng, depth + 1)}'
            for _ in range(rng.randint(0, 3))
        )
        return "{" + pairs + "}"
    if kind == 4:
        fn = rng.choice(["ขนาด", "ข้อความ", "ชนิด", "ค่าสัมบูรณ์", "ตัวเลข", "ปัดลง"])
        return f"{fn}({_gen_expr(rng, depth + 1)})"
    if kind == 5:
        return f"{_gen_expr(rng, depth + 1)}[{rng.randint(-2, 3)}]"
    return rng.choice([rng.choice(_THAI_IDENT_SEEDS), str(rng.randint(0, 50)), '"สวัสดี"'])


def generate_grammar_program(rng: random.Random) -> str:
    lines: list[str] = []
    for _ in range(rng.randint(1, 6)):
        stmt_kind = rng.randint(0, 6)
        name = rng.choice(_THAI_IDENT_SEEDS)
        if stmt_kind == 0:
            lines.append(f"ให้ {name} = {_gen_expr(rng)}")
        elif stmt_kind == 1:
            lines.append(f"แสดง({_gen_expr(rng)})")
        elif stmt_kind == 2:
            lines.append(f"ถ้า {_gen_expr(rng)}\n    แสดง(1)\nไม่งั้น\n    แสดง(2)\nจบ")
        elif stmt_kind == 3:
            lines.append(
                f"สำหรับ {name} = 1 ถึง {rng.randint(1, 4)}\n    แสดง({name})\nจบ"
            )
        elif stmt_kind == 4:
            lines.append(f"นิยาม ฟ_{name}(x)\n    คืนค่า x\nจบ")
        elif stmt_kind == 5:
            lines.append(f"{name} = {_gen_expr(rng)}")
        else:
            lines.append(rng.choice(_THAI_HAZARD_FRAGMENTS))
    return "\n".join(lines) + "\n"


def mutate_program(rng: random.Random, base: str) -> str:
    strategy = rng.randint(0, 5)
    if strategy == 0 and len(base) > 2:
        # Insert hazard fragment at random position
        pos = rng.randint(0, len(base))
        return base[:pos] + rng.choice(_THAI_HAZARD_FRAGMENTS) + base[pos:]
    if strategy == 1 and len(base) > 4:
        # Random slice/truncation
        a = rng.randint(0, len(base) - 1)
        b = rng.randint(a, len(base))
        return base[a:b]
    if strategy == 2:
        # Deep bracket nesting stress
        n = rng.randint(5, 220)
        return ("(" * n) + "1" + (")" * rng.randint(0, n)) + "\n"
    if strategy == 3:
        # Random combining mark injection
        marks = "\u0e31\u0e34\u0e38\u0e48\u0e49\u0e4c\u0e33"
        chars = list(base)
        for _ in range(rng.randint(1, 6)):
            pos = rng.randint(0, len(chars))
            chars.insert(pos, rng.choice(marks))
        return "".join(chars)
    if strategy == 4:
        # Duplicate lines
        parts = base.splitlines()
        if parts:
            return "\n".join(parts * rng.randint(2, 4)) + "\n"
    # Replace random character with ASCII/control/Thai
    if base:
        pos = rng.randint(0, len(base) - 1)
        rep = rng.choice(["=", ":", "(", "[", "{", '"', "'", "\\", ".", "/", "\x00", "\x1b", "ก", "ำ"])
        return base[:pos] + rep + base[pos + 1 :]
    return base


def verify_source_oracles(
    source: str,
    *,
    mode: str = "both",
    timeout_sec: float = 0.5,
    max_fuel_steps: int = 5000,
) -> list[str]:
    """Check a single source snippet against Oracles 1-4; return list of violation messages."""
    violations: list[str] = []
    modes = ("check", "run") if mode == "both" else (mode,)

    # Fast in-process fuel-capped sanity check on Evaluator when running
    if "run" in modes:
        out_s = io.StringIO()
        err_s = io.StringIO()
        runner = Runner(
            stdout=out_s,
            stderr=err_s,
            timeout=timeout_sec,
            suppress_stderr_diagnostics=True,
        )
        runner.evaluator = Evaluator(
            output=out_s,
            max_fuel_steps=max_fuel_steps,
            timeout_seconds=timeout_sec,
        )
        t0 = time.monotonic()
        rc = runner.run_text(source, filename="<fuzz>")
        elapsed = time.monotonic() - t0
        if rc in (EXIT_INTERNAL_ERROR, EXIT_PANIC):
            violations.append(f"Oracle1(inproc-run): internal/panic exit {rc}; diags={runner.last_diagnostics}")
        if rc not in ALLOWED_TEXT_EXITS:
            violations.append(f"Oracle2(inproc-run): unexpected exit {rc}")
        if "Traceback (most recent call last):" in out_s.getvalue() or "Traceback (most recent call last):" in err_s.getvalue():
            violations.append("Oracle1(inproc-run): raw Python traceback leaked")
        if elapsed > timeout_sec + 1.5:
            violations.append(f"Oracle4(inproc-run): slow execution ({elapsed:.2f}s)")

    # CLI --json envelope oracle check
    for m in modes:
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        in_buf = io.StringIO("")
        t0 = time.monotonic()
        code = cli_main(
            [m, "--json", "--timeout", str(timeout_sec), "-c", source],
            stdin=in_buf,
            stdout=out_buf,
            stderr=err_buf,
            environ={"FORCE_COLOR": "1"},
        )
        elapsed = time.monotonic() - t0
        raw_out = out_buf.getvalue()
        raw_err = err_buf.getvalue()

        if code in (EXIT_INTERNAL_ERROR, EXIT_PANIC):
            violations.append(f"Oracle1({m}): internal/panic exit {code}: {raw_out[:200]}")
        if code not in ALLOWED_TEXT_EXITS:
            violations.append(f"Oracle2({m}): exit {code} not in {sorted(ALLOWED_TEXT_EXITS)}")
        if raw_err != "":
            violations.append(f"Oracle3({m}): non-empty stderr in --json mode: {raw_err[:120]!r}")
        if raw_out.startswith("\ufeff"):
            violations.append(f"Oracle3({m}): UTF-8 BOM in --json stdout")
        if "\x1b[" in raw_out:
            violations.append(f"Oracle3({m}): ANSI escape sequence leaked in --json stdout")
        if any(ch in FORBIDDEN_RAW_JSON_CHARS for ch in raw_out):
            violations.append(f"Oracle3({m}): raw unsafe control/Bidi char leaked in --json stdout")
        if "Traceback (most recent call last):" in raw_out:
            violations.append(f"Oracle1({m}): traceback in stdout")
        try:
            payload = json.loads(raw_out)
            if payload.get("exit_code") != code:
                violations.append(
                    f"Oracle3({m}): JSON exit_code {payload.get('exit_code')} != rc {code}"
                )
            if payload.get("ok") != (code == 0):
                violations.append(f"Oracle3({m}): JSON ok flag inconsistent with rc {code}")
        except Exception as exc:  # noqa: BLE001
            violations.append(f"Oracle3({m}): invalid JSON output ({exc}): {raw_out[:120]!r}")
        if elapsed > timeout_sec + 1.5:
            violations.append(f"Oracle4({m}): execution exceeded bound ({elapsed:.2f}s)")

    return violations


def _split_cluster_units(text: str) -> list[str]:
    """Split ``text`` into combining-mark-aware units so Stage 2 reduction respects Thai clusters."""
    units: list[str] = []
    for ch in text:
        cp = ord(ch)
        if units and not (0xD800 <= cp <= 0xDFFF) and unicodedata.category(ch) in {"Mn", "Me"}:
            units[-1] += ch
        else:
            units.append(ch)
    return units


def minimize_failing_source(
    source: str,
    predicate: Callable[[str], bool],
    *,
    max_steps: int = 400,
) -> tuple[str, dict[str, int]]:
    """Two-Stage Delta-Debugging Fuzz Minimizer (Stage 1: lines, Stage 2: clusters/chars).

    Deterministically shrinks a failing input while preserving ``predicate(candidate) == True``
    under a strict evaluation step budget ``max_steps``.
    """
    orig_chars = len(source)
    orig_lines = len(source.splitlines())
    if not source or not predicate(source):
        return source, {
            "orig_chars": orig_chars,
            "min_chars": orig_chars,
            "orig_lines": orig_lines,
            "min_lines": orig_lines,
            "steps": 0,
        }

    steps = 0
    cache: dict[str, bool] = {source: True}

    def _still_fails(candidate: str) -> bool:
        nonlocal steps
        if candidate in cache:
            return cache[candidate]
        if steps >= max_steps:
            return False
        steps += 1
        res = bool(predicate(candidate))
        cache[candidate] = res
        return res

    def _ddmin_sequence(items: list[str], joiner: Callable[[list[str]], str]) -> list[str]:
        current = list(items)
        n = 2
        while len(current) >= 2 and steps < max_steps:
            chunk_size = max(1, len(current) // n)
            reduced = False

            # First try isolating a single failing chunk
            for i in range(0, len(current), chunk_size):
                if steps >= max_steps:
                    break
                sub = current[i : i + chunk_size]
                if len(sub) < len(current) and _still_fails(joiner(sub)):
                    current = sub
                    n = 2
                    reduced = True
                    break
            if reduced:
                continue

            # Next try removing each chunk (complement)
            for i in range(0, len(current), chunk_size):
                if steps >= max_steps:
                    break
                comp = current[:i] + current[i + chunk_size :]
                if comp and _still_fails(joiner(comp)):
                    current = comp
                    n = max(2, n - 1)
                    reduced = True
                    break
            if reduced:
                continue

            if n >= len(current):
                break
            n = min(len(current), n * 2)
        return current

    # Stage 1: Line-level ddmin
    lines = source.splitlines(keepends=True)
    if len(lines) >= 2:
        min_lines_list = _ddmin_sequence(lines, lambda seq: "".join(seq))
        best = "".join(min_lines_list)
    else:
        best = source

    # Stage 2a: Thai-cluster-safe ddmin
    units = _split_cluster_units(best)
    if len(units) >= 2 and steps < max_steps:
        min_units = _ddmin_sequence(units, lambda seq: "".join(seq))
        best = "".join(min_units)

    # Stage 2b: Character-level greedy single-item reduction to 1-minimal fixpoint
    if len(best) >= 2 and steps < max_steps:
        changed = True
        while changed and len(best) >= 2 and steps < max_steps:
            changed = False
            for idx in range(len(best) - 1, -1, -1):
                if steps >= max_steps:
                    break
                cand = best[:idx] + best[idx + 1 :]
                if cand and _still_fails(cand):
                    best = cand
                    changed = True
                    break

    return best, {
        "orig_chars": orig_chars,
        "min_chars": len(best),
        "orig_lines": orig_lines,
        "min_lines": len(best.splitlines()),
        "steps": steps,
    }


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _split_cmd_string(cmd_str: str) -> list[str]:
    raw_parts = shlex.split(cmd_str, posix=(os.name != "nt"))
    return [
        p[1:-1] if (len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'")) else p
        for p in raw_parts
    ]


def _is_workspace_module_cmd(cmd_prefix: list[str]) -> bool:
    """Return True iff ``cmd_prefix`` runs ``-m thaicode`` from this workspace."""
    for idx in range(len(cmd_prefix) - 1):
        if cmd_prefix[idx] == "-m" and cmd_prefix[idx + 1] == "thaicode":
            return True
    return False


def _escape_surrogates_in_json(text: str) -> str:
    if not any(0xD800 <= ord(ch) <= 0xDFFF for ch in text):
        return text
    return "".join(
        f"\\u{ord(ch):04x}" if 0xD800 <= ord(ch) <= 0xDFFF else ch
        for ch in text
    )


def _run_subprocess_target(
    cmd_prefix: list[str],
    source_file: Path,
    *,
    mode: str,
    timeout_sec: float,
) -> dict[str, Any]:
    env = os.environ.copy()
    if _is_workspace_module_cmd(cmd_prefix):
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"
        env["PYTHONPATH"] = str(SRC_DIR)
    else:
        # Clean environment for frozen thc.exe / external binaries (matches E2E QA invariant)
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONUTF8", None)
        env.pop("PYTHONIOENCODING", None)

    cli_args = [mode, "--json", "--timeout", str(timeout_sec)]
    if mode == "run":
        cli_args.append("--no-input")
    cli_args.extend(["--", str(source_file)])

    try:
        proc = subprocess.run(
            [*cmd_prefix, *cli_args],
            capture_output=True,
            env=env,
            timeout=timeout_sec + 8.0,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "returncode": 124,
            "stderr": "",
            "payload": None,
            "parse_error": f"Subprocess hung beyond {timeout_sec + 8.0:.1f}s hard guard",
        }
    raw_out = proc.stdout.decode("utf-8", errors="replace")
    raw_err = proc.stderr.decode("utf-8", errors="replace")
    try:
        payload = json.loads(raw_out)
        parse_error = None
    except Exception as exc:  # noqa: BLE001
        payload = None
        parse_error = f"{type(exc).__name__}: {exc} (raw={raw_out[:120]!r})"
    return {
        "returncode": proc.returncode,
        "stderr": raw_err,
        "payload": payload,
        "parse_error": parse_error,
    }


def compare_differential_results(
    results_by_target: dict[str, dict[str, Any]],
    *,
    mode: str = "run",
) -> list[str]:
    """Oracle 5: compare normalized CLI --json outputs across targets for Tier A parity."""
    if len(results_by_target) < 2:
        return []
    violations: list[str] = []
    target_names = list(results_by_target.keys())
    ref_name = target_names[0]
    ref = results_by_target[ref_name]

    for name, res in results_by_target.items():
        if res.get("parse_error"):
            violations.append(f"Oracle5({mode}/{name}): JSON parse error: {res['parse_error']}")
        if res.get("stderr", "") != "":
            violations.append(f"Oracle5({mode}/{name}): non-empty stderr: {res['stderr'][:120]!r}")
        if res.get("returncode") in (EXIT_INTERNAL_ERROR, EXIT_PANIC):
            violations.append(f"Oracle5({mode}/{name}): internal/panic exit {res['returncode']}")

    if violations or ref.get("payload") is None:
        return violations

    ref_pay = ref["payload"]
    for name in target_names[1:]:
        cur = results_by_target[name]
        cur_pay = cur["payload"]
        if cur["returncode"] != ref["returncode"]:
            violations.append(
                f"Oracle5({mode}): returncode mismatch {ref_name}={ref['returncode']} vs {name}={cur['returncode']}"
            )
            continue
        if cur_pay.get("exit_code") != ref_pay.get("exit_code") or cur_pay.get("ok") != ref_pay.get("ok"):
            violations.append(
                f"Oracle5({mode}): payload ok/exit mismatch {ref_name}=({ref_pay.get('ok')},{ref_pay.get('exit_code')}) "
                f"vs {name}=({cur_pay.get('ok')},{cur_pay.get('exit_code')})"
            )
            continue

        if ref["returncode"] == 0:
            if mode == "run":
                ref_out = _normalize_newlines(str(ref_pay.get("stdout", "")))
                cur_out = _normalize_newlines(str(cur_pay.get("stdout", "")))
                if cur_out != ref_out:
                    violations.append(
                        f"Oracle5(run): stdout mismatch {ref_name}={ref_out[:100]!r} vs {name}={cur_out[:100]!r}"
                    )
        else:
            ref_diags = ref_pay.get("diagnostics") or []
            cur_diags = cur_pay.get("diagnostics") or []
            if len(ref_diags) != len(cur_diags):
                violations.append(
                    f"Oracle5({mode}): diagnostics count mismatch {ref_name}={len(ref_diags)} vs {name}={len(cur_diags)}"
                )
                continue
            for idx, (r_item, c_item) in enumerate(zip(ref_diags, cur_diags)):
                for key in (
                    "stage",
                    "code",
                    "span",
                    "found",
                    "expected",
                    "applicability",
                    "replacement",
                    "doc_ref",
                    "secondary_span",
                ):
                    if c_item.get(key) != r_item.get(key):
                        violations.append(
                            f"Oracle5({mode}): diag[{idx}].{key} mismatch {ref_name}={r_item.get(key)!r} vs {name}={c_item.get(key)!r}"
                        )
            if mode == "check":
                for env_key in ("truncated", "suppressed_codes"):
                    if cur_pay.get(env_key) != ref_pay.get(env_key):
                        violations.append(
                            f"Oracle5(check): {env_key} mismatch {ref_name}={ref_pay.get(env_key)!r} vs {name}={cur_pay.get(env_key)!r}"
                        )
                r_sum = ref_pay.get("summary") or {}
                c_sum = cur_pay.get("summary") or {}
                for sum_key in ("total", "shown", "suppressed", "stages"):
                    if c_sum.get(sum_key) != r_sum.get(sum_key):
                        violations.append(
                            f"Oracle5(check): summary.{sum_key} mismatch {ref_name}={r_sum.get(sum_key)!r} vs {name}={c_sum.get(sum_key)!r}"
                        )

    return violations


def verify_differential_oracle(
    source: str,
    targets: dict[str, list[str]],
    *,
    mode: str = "both",
    timeout_sec: float = 1.5,
) -> list[str]:
    """Run ``source`` across all differential CLI targets and assert Oracle 5 parity."""
    # Subprocess UTF-8 file tests skip lone UTF-16 surrogates (tested in-process by Oracles 1-4)
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in source):
        return []

    modes = ("check", "run") if mode == "both" else (mode,)
    violations: list[str] = []

    with tempfile.TemporaryDirectory(prefix="thc_diff_") as tmpdir:
        src_file = Path(tmpdir) / "case.thc"
        src_file.write_text(source, encoding="utf-8", newline="\n")

        for m in modes:
            results = {
                name: _run_subprocess_target(cmd, src_file, mode=m, timeout_sec=timeout_sec)
                for name, cmd in targets.items()
            }
            exits = {r["returncode"] for r in results.values()}
            # Timeout-boundary flake guard: if mixed 124 + non-124, retry once with 2.5x timeout
            if 124 in exits and len(exits) > 1:
                retry_timeout = min(5.0, max(timeout_sec * 2.5, 2.0))
                results = {
                    name: _run_subprocess_target(cmd, src_file, mode=m, timeout_sec=retry_timeout)
                    for name, cmd in targets.items()
                }
            violations.extend(compare_differential_results(results, mode=m))

    return violations


def generate_fmt_program(rng: random.Random) -> str:
    """Grammar-aware Thai source generator for fmt & migrate property fuzzing."""
    blank_choices = ("", "\n", "\n\n", "\n\n\n\n\n")
    eol = rng.choice(["\n", "\r\n"])
    parts: list[str] = []
    if rng.random() < 0.5:
        parts.append(f"// คอมเมนต์หัวไฟล์ {rng.choice(['น้ำ', 'ปุ่ม', 'ก่ำ'])}")

    used_names: set[str] = set()
    for _ in range(rng.randint(1, 5)):
        parts.append(rng.choice(blank_choices))
        kind = rng.randint(0, 5)
        name = rng.choice(_THAI_IDENT_SEEDS)
        trailing = f"   // หมายเหตุ {rng.choice(['น้ำ', 'กิ่', 'ค่า๑'])}" if rng.random() < 0.35 else ""
        if kind == 0:
            if name in used_names:
                parts.append(f"{name} = {rng.randint(0, 99)}{trailing}")
            else:
                used_names.add(name)
                parts.append(f"ให้ {name} = [น้ำ, น้ำ, น้ำ, น้ำ]{trailing}" if rng.random() < 0.3 else f"ให้ {name} = {rng.randint(1, 50)} + {rng.randint(1, 50)}{trailing}")
        elif kind == 1:
            parts.append(f'แสดง("สวัสดี น้ำ ปุ่ม ก่ำ", {rng.randint(1, 10)}){trailing}')
        elif kind == 2:
            parts.append(
                f"ถ้า จริง{trailing}\n"
                f"  // ในบล็อกถ้า\n"
                f'  แสดง("ก")\n'
                f"ไม่งั้น\n"
                f'  แสดง("ข")\n'
                f"จบ"
            )
        elif kind == 3:
            parts.append(
                f"สำหรับ ดัชนี = 1 ถึง 3{trailing}\n"
                f"    แสดง(ดัชนี)\n"
                f"จบ"
            )
        elif kind == 4:
            parts.append(
                f'ให้ พจ = {{ "น้ำ": 1, "ก่ำ": 2, "ปุ่ม": 3 }}{trailing}'
                if "พจ" not in used_names
                else f'พจ = {{ "น้ำ": 1, "ก่ำ": 2 }}{trailing}'
            )
            used_names.add("พจ")
        else:
            # Legacy construct for migrate fuzzing
            parts.append(f'แสดงผล("ทดสอบ"){trailing}' if rng.random() < 0.4 else f"นิยาม ฟ_{rng.randint(1, 99)}(ก, ข)\n  คืนค่า ก + ข\nจบ")

    if rng.random() < 0.5:
        parts.append("// คอมเมนต์ท้ายไฟล์")

    raw = "\n".join(p for p in parts if p != "") + "\n"
    if eol == "\r\n":
        raw = raw.replace("\n", "\r\n")
    return raw


def verify_fmt_oracles(
    source: str,
    *,
    widths: tuple[int, ...] = (16, 17, 19, 40, 80),
) -> list[str]:
    """Multi-Invariant Property Oracle for ``thc fmt`` (I1–I6 + Multi-Step Convergence)."""
    violations: list[str] = []
    # Skip syntactically invalid inputs (fmt must reject them cleanly with Exit 65, not crash)
    try:
        orig_ast = parse(tokenize(source))
    except LangError:
        try:
            format_source(source)
        except LangError as exc:
            if exc.exit_code in (EXIT_INTERNAL_ERROR, EXIT_PANIC):
                violations.append(f"FmtOracle(invalid_src): internal/panic exit {exc.exit_code} ({exc.code})")
        except Exception as exc:  # noqa: BLE001
            violations.append(f"FmtOracle(invalid_src): unhandled {type(exc).__name__}: {exc}")
        return violations

    orig_comments = extract_comments(source)
    orig_canon = canonical_ast(orig_ast)

    for w in widths:
        try:
            r1 = format_source(source, max_width=w, eol_mode="lf")
            r2 = format_source(r1.formatted, max_width=w, eol_mode="lf")
            r3 = format_source(r2.formatted, max_width=w, eol_mode="lf")
        except LangError as exc:
            violations.append(f"FmtOracle(w={w}): LangError {exc.code} exit={exc.exit_code}: {exc.message}")
            continue
        except Exception as exc:  # noqa: BLE001
            violations.append(f"FmtOracle(w={w}): unhandled {type(exc).__name__}: {exc}")
            continue

        # I1: Comment preservation
        if extract_comments(r1.formatted) != orig_comments:
            violations.append(f"FmtOracle(w={w}/I1): comment preservation violated")
        # I2 & Multi-Step Convergence
        if r1.formatted.encode("utf-8") != r2.formatted.encode("utf-8"):
            violations.append(f"FmtOracle(w={w}/I2): first-order idempotency violated")
        if r2.formatted.encode("utf-8") != r3.formatted.encode("utf-8"):
            violations.append(f"FmtOracle(w={w}/Conv): multi-step convergence violated")
        # I3: Canonical AST equivalence
        try:
            new_canon = canonical_ast(parse(tokenize(r1.formatted)))
            if new_canon != orig_canon:
                violations.append(f"FmtOracle(w={w}/I3): AST equivalence violated")
        except Exception as exc:  # noqa: BLE001
            violations.append(f"FmtOracle(w={w}/I3): reparse failed: {exc}")
        # I5: LF purity & no trailing spaces outside comments
        if "\r" in r1.formatted:
            violations.append(f"FmtOracle(w={w}/I5): stray CR in --eol lf output")
        for line in r1.formatted.split("\n"):
            if "//" not in line and line != line.rstrip(" \t"):
                violations.append(f"FmtOracle(w={w}/I5): trailing whitespace detected")
                break
    return violations


def verify_migrate_oracles(source: str) -> list[str]:
    """Property Oracle for ``thc check --migrate`` (Exact Byte Idempotency & Format Harmony)."""
    violations: list[str] = []
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in source):
        return violations
    raw = source.encode("utf-8")
    try:
        r1 = migrate_source_bytes(raw, run_format=True)
    except LangError as exc:
        if exc.exit_code in (EXIT_INTERNAL_ERROR, EXIT_PANIC):
            violations.append(f"MigrateOracle: internal/panic exit {exc.exit_code} ({exc.code})")
        return violations
    except Exception as exc:  # noqa: BLE001
        violations.append(f"MigrateOracle: unhandled {type(exc).__name__}: {exc}")
        return violations

    # Exact byte idempotency: sha256(M(y)) == sha256(y)
    try:
        r2 = migrate_source_bytes(r1.final_bytes, run_format=True)
        if r2.final_bytes != r1.final_bytes:
            violations.append("MigrateOracle(Idempotency): second migrate pass changed bytes")
        # Harmony with thc fmt --check
        f_chk = format_source(r1.final_bytes.decode("utf-8"))
        if f_chk.changed:
            violations.append("MigrateOracle(FmtHarmony): migrate --format output failed fmt --check")
    except Exception as exc:  # noqa: BLE001
        violations.append(f"MigrateOracle(ReCheck): {type(exc).__name__}: {exc}")
    return violations


def _bug_sig_hash(sig: str) -> str:
    import hashlib

    return hashlib.sha256(sig.encode("utf-8")).hexdigest()[:16]


def hybrid_shrink_3stage(
    source: str,
    oracle_3val: Callable[[str], tuple[str, str]],
    *,
    max_steps: int = 300,
) -> tuple[str, dict[str, Any]]:
    """Hybrid 3-Stage Shrinking preserving exact Bug Signature Hash with 3-value Oracle.

    ``oracle_3val(cand)`` returns ``(status, signature)`` where ``status`` is
    ``"FAIL"`` (bug reproduced), ``"PASS"``, or ``"UNRESOLVED"`` (syntax-invalid / skipped).
    Stages:
    1. Syntax-Guided Optional Node / Statement Pruning (line/block removal)
    2. Grapheme-Atomic ``ddmin`` via ``thaicode._compat.iter_graphemes()`` (never splits Thai clusters)
    3. Thai Word / Identifier Simplification (shortening long Thai identifiers -> ``ก``)
    """
    init_status, init_sig = oracle_3val(source)
    if init_status != "FAIL":
        return source, {
            "orig_len": len(source),
            "min_len": len(source),
            "steps": 0,
            "bug_sig_hash": _bug_sig_hash(init_sig),
        }

    target_hash = _bug_sig_hash(init_sig)
    best = source
    steps = 0

    def _reproduces(cand: str) -> bool:
        nonlocal steps
        if steps >= max_steps or cand == best or not cand:
            return False
        steps += 1
        st, sig = oracle_3val(cand)
        return st == "FAIL" and _bug_sig_hash(sig) == target_hash

    # Stage 1: Optional statement/line pruning (delta debugging on lines)
    lines = best.splitlines(keepends=True)
    n_gran = 2
    while len(lines) >= 2 and steps < max_steps:
        chunk_size = max(1, len(lines) // n_gran)
        reduced = False
        for start in range(0, len(lines), chunk_size):
            cand_lines = lines[:start] + lines[start + chunk_size :]
            cand = "".join(cand_lines)
            if _reproduces(cand):
                best = cand
                lines = cand_lines
                n_gran = max(2, n_gran - 1)
                reduced = True
                break
        if not reduced:
            if n_gran >= len(lines):
                break
            n_gran = min(len(lines), n_gran * 2)

    # Stage 2: Grapheme-Atomic ddmin (using _compat.iter_graphemes — NEVER splits Thai marks!)
    clusters = list(iter_graphemes(best))
    n_gran = 2
    while len(clusters) >= 2 and steps < max_steps:
        chunk_size = max(1, len(clusters) // n_gran)
        reduced = False
        for start in range(0, len(clusters), chunk_size):
            cand_clusters = clusters[:start] + clusters[start + chunk_size :]
            cand = "".join(cand_clusters)
            if _reproduces(cand):
                best = cand
                clusters = cand_clusters
                n_gran = max(2, n_gran - 1)
                reduced = True
                break
        if not reduced:
            if n_gran >= len(clusters):
                break
            n_gran = min(len(clusters), n_gran * 2)

    # Stage 3: Thai word / identifier shortening (replace long Thai words with single consonant 'ก')
    import re as _re

    long_thai_words = sorted(
        set(_re.findall(r"[\u0e01-\u0e4e]{2,}", best)),
        key=len,
        reverse=True,
    )
    for word in long_thai_words:
        if steps >= max_steps:
            break
        if word in ("ให้", "ถ้า", "จบ", "และ", "หรือ", "ไม่", "จริง", "เท็จ", "ว่าง", "นิยาม", "แสดง", "คืนค่า", "สำหรับ", "ถึง", "ขณะที่", "ไม่งั้น", "หรือถ้า", "หยุด", "ข้าม", "นำเข้า", "จาก", "เป็น"):
            continue
        cand = best.replace(word, "ก")
        if _reproduces(cand):
            best = cand

    return best, {
        "orig_len": len(source),
        "min_len": len(best),
        "steps": steps,
        "bug_sig_hash": target_hash,
    }


def run_fuzz_campaign(
    *,
    seed: int = 20261225,
    iterations: int = 200,
    mode: str = "both",
    timeout_sec: float = 0.25,
    save_failures: Path | None = None,
    diff_targets: dict[str, list[str]] | None = None,
    minimize_failures: bool = True,
) -> dict[str, Any]:
    rng = random.Random(seed)
    failures: list[dict[str, Any]] = []

    for i in range(iterations):
        if mode in ("fmt", "migrate"):
            src = generate_fmt_program(rng) if (i % 3 != 2) else mutate_program(rng, rng.choice(_SEED_PROGRAMS))
        elif mode == "all":
            pick = i % 3
            if pick == 0:
                src = generate_fmt_program(rng)
            elif pick == 1:
                src = generate_grammar_program(rng)
            else:
                src = mutate_program(rng, rng.choice(_SEED_PROGRAMS))
        else:
            src = generate_grammar_program(rng) if (i % 2 == 0) else mutate_program(rng, rng.choice(_SEED_PROGRAMS))

        v: list[str] = []
        if mode in ("check", "run", "both"):
            v.extend(verify_source_oracles(src, mode=mode, timeout_sec=timeout_sec))
        elif mode == "fmt":
            sweep_w = FMT_WIDTH_SWEEP if i < 20 else (16, 17, 19, 40, 80)
            v.extend(verify_fmt_oracles(src, widths=sweep_w))
        elif mode == "migrate":
            v.extend(verify_migrate_oracles(src))
        elif mode == "all":
            v.extend(verify_source_oracles(src, mode="both", timeout_sec=timeout_sec))
            sweep_w = FMT_WIDTH_SWEEP if i < 20 else (16, 17, 19, 80)
            v.extend(verify_fmt_oracles(src, widths=sweep_w))
            v.extend(verify_migrate_oracles(src))

        if diff_targets and len(diff_targets) >= 2:
            diff_mode = "both" if mode in ("fmt", "migrate", "all") else mode
            v.extend(
                verify_differential_oracle(
                    src,
                    diff_targets,
                    mode=diff_mode,
                    timeout_sec=max(1.5, timeout_sec),
                )
            )
        if v:
            min_src = src
            min_stats: dict[str, Any] | None = None
            if minimize_failures:
                first_sig = v[0].split(":", 1)[0]

                def _oracle3(cand: str) -> tuple[str, str]:
                    cv: list[str] = []
                    if mode in ("check", "run", "both", "all"):
                        cv.extend(verify_source_oracles(cand, mode="both" if mode == "all" else mode, timeout_sec=timeout_sec))
                    if mode in ("fmt", "all"):
                        cv.extend(verify_fmt_oracles(cand, widths=FMT_WIDTH_SWEEP))
                    if mode in ("migrate", "all"):
                        cv.extend(verify_migrate_oracles(cand))
                    for item in cv:
                        if item.startswith(first_sig):
                            return ("FAIL", first_sig)
                    return ("PASS", "")

                min_src, min_stats = hybrid_shrink_3stage(src, _oracle3, max_steps=250)

            rec: dict[str, Any] = {
                "iteration": i,
                "source_preview": min_src[:160],
                "violations": v,
            }
            if min_stats is not None:
                rec["minimization"] = min_stats
            failures.append(rec)
            if save_failures is not None:
                save_failures.mkdir(parents=True, exist_ok=True)
                (save_failures / f"fail_seed{seed}_iter{i}.orig.thc").write_text(
                    src, encoding="utf-8", errors="backslashreplace"
                )
                (save_failures / f"fail_seed{seed}_iter{i}.min.thc").write_text(
                    min_src, encoding="utf-8", errors="backslashreplace"
                )
                meta_json = _escape_surrogates_in_json(
                    json.dumps(rec, ensure_ascii=False, indent=2) + "\n"
                )
                (save_failures / f"fail_seed{seed}_iter{i}.meta.json").write_text(
                    meta_json,
                    encoding="utf-8",
                )

    return {
        "ok": len(failures) == 0,
        "seed": seed,
        "iterations": iterations,
        "mode": mode,
        "passed": iterations - len(failures),
        "failed": len(failures),
        "diff_targets": list(diff_targets.keys()) if diff_targets else [],
        "failures": failures[:20],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ThaiCode v1.2.0 Zero-Dependency Fuzzer (Oracles 1-5 + fmt/migrate + 3-Stage Hybrid Shrinking)")
    parser.add_argument("--seed", type=int, default=20261227, help="Deterministic PRNG seed")
    parser.add_argument("--iterations", type=int, default=200, help="Number of fuzz iterations")
    parser.add_argument(
        "--mode",
        choices=("check", "run", "both", "fmt", "migrate", "all"),
        default="both",
        help="Execution modes to fuzz",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=0.25,
        help="Wall-clock timeout per iteration (seconds)",
    )
    parser.add_argument(
        "--save-failures",
        type=Path,
        default=None,
        help="Optional directory to save minimized/failing inputs",
    )
    parser.add_argument(
        "--diff-cmd",
        action="append",
        default=[],
        help="Additional CLI command for Oracle 5 Differential Fuzzing (repeatable)",
    )
    parser.add_argument(
        "--no-minimize",
        action="store_true",
        help="Disable Two-Stage Fuzz Minimizer when recording failures",
    )
    args = parser.parse_args(argv)

    diff_targets: dict[str, list[str]] | None = None
    if args.diff_cmd:
        diff_targets = {
            f"ref-py{sys.version_info.major}.{sys.version_info.minor}": [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-m",
                "thaicode",
            ]
        }
        for idx, raw_cmd in enumerate(args.diff_cmd, start=1):
            diff_targets[f"target-{idx}"] = _split_cmd_string(raw_cmd)

    result = run_fuzz_campaign(
        seed=args.seed,
        iterations=args.iterations,
        mode=args.mode,
        timeout_sec=args.timeout,
        save_failures=args.save_failures,
        diff_targets=diff_targets,
        minimize_failures=not args.no_minimize,
    )
    print(_escape_surrogates_in_json(json.dumps(result, ensure_ascii=False, indent=2)))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
