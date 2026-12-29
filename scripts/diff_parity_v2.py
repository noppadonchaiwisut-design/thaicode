#!/usr/bin/env python3
"""3-Way Differential Parity Harness & Meta-Oracle Self-Test (ThaiCode v2.0.0, M8).

Compares canonical execution envelopes across ALL 3 engines:
  1. Python Reference Engine (`src/thaicode`, v1.2.0)
  2. Rust Native CLI (`thc.exe`, v2.0.0)
  3. Rust WebAssembly Engine (`tc_wasm` via Node.js v22, v2.0.0)

Features (DR-V200-19):
- Meta-Oracle Self-Test (`10/10` synthetic fault injections proving zero blind spots)
- 3-Tier Generator: Grammar (60%) + Conformance-Seed LangFuzz Mutator (25%) + Boundary/Unicode/Decimal (15%)
- Deterministic seed + Perses/delta line minimizer if any divergence is ever detected.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKUPS_ROOT = REPO_ROOT.parent.parent / "noppadon-chaiwisut-backups"
BUILD_ROOT = Path(
    os.environ.get(
        "THAICODE_BUILD_ROOT",
        str(BACKUPS_ROOT / "build-v2.1.1"),
    )
).resolve()
TOOLS_ROOT = (
    BUILD_ROOT / "tools"
    if (BUILD_ROOT / "tools").is_dir()
    else BACKUPS_ROOT / "build-v2.0.0" / "tools"
)

sys.path.insert(0, str(REPO_ROOT / "src"))
from thaicode.cli import main as py_cli_main  # noqa: E402


@dataclass(slots=True)
class CanonicalEnvelope:
    engine: str
    exit_code: int
    stdout: str
    error_code: str | None
    stage: str | None

    def to_tuple(self) -> tuple[int, str, str | None, str | None]:
        return (self.exit_code, self.stdout, self.error_code, self.stage)


def _norm_nl(s: str) -> str:
    return s.replace("\r\n", "\n").replace("\r", "\n")


def compare_envelopes(a: CanonicalEnvelope, b: CanonicalEnvelope) -> str | None:
    """Typed Canonical JSON Envelope Oracle (returns None iff exact match)."""
    if a.exit_code != b.exit_code:
        return f"exit_code mismatch: {a.engine}={a.exit_code} vs {b.engine}={b.exit_code}"
    if a.stdout != b.stdout:
        return f"stdout mismatch: {a.engine}={a.stdout!r} vs {b.engine}={b.stdout!r}"
    if a.error_code != b.error_code:
        return f"error_code mismatch: {a.engine}={a.error_code} vs {b.engine}={b.error_code}"
    if a.stage != b.stage:
        return f"stage mismatch: {a.engine}={a.stage} vs {b.engine}={b.stage}"
    return None


def run_meta_oracle_self_test() -> dict[str, Any]:
    """Inject 10 distinct semantic bugs into synthetic envelopes; Oracle MUST catch 10/10."""
    base = CanonicalEnvelope("python", 0, "10\n", None, None)
    base_err = CanonicalEnvelope("python", 65, "", "E102", "lexer")

    faults: list[tuple[str, CanonicalEnvelope, CanonicalEnvelope]] = [
        ("F01_exit_0_vs_65", base, CanonicalEnvelope("rust", 65, "10\n", None, None)),
        ("F02_stdout_value_drift", base, CanonicalEnvelope("rust", 0, "11\n", None, None)),
        ("F03_neg_zero_leak", CanonicalEnvelope("python", 0, "0.0\n", None, None), CanonicalEnvelope("rust", 0, "-0.0\n", None, None)),
        ("F04_error_code_drift", base_err, CanonicalEnvelope("rust", 65, "", "E101", "lexer")),
        ("F05_stage_drift", base_err, CanonicalEnvelope("rust", 65, "", "E102", "parser")),
        ("F06_extra_newline", base, CanonicalEnvelope("rust", 0, "10\n\n", None, None)),
        ("F07_thai_digit_drift", CanonicalEnvelope("python", 0, "๒๗ ธ.ค. ๒๕๖๙\n", None, None), CanonicalEnvelope("rust", 0, "27 ธ.ค. 2569\n", None, None)),
        ("F08_stdout_truncation", CanonicalEnvelope("python", 0, "ไทยโค้ด\n", None, None), CanonicalEnvelope("rust", 0, "ไทยโ\n", None, None)),
        ("F09_missing_error_code", base_err, CanonicalEnvelope("rust", 65, "", None, "lexer")),
        ("F10_timeout_124_vs_65", CanonicalEnvelope("python", 124, "", "THC-CLI-TIMEOUT", "cli"), CanonicalEnvelope("rust", 65, "", "E302", "runtime")),
    ]

    caught = 0
    missed: list[str] = []
    for name, exp, mut in faults:
        if compare_envelopes(exp, mut) is not None:
            caught += 1
        else:
            missed.append(name)
    return {"passed": caught, "total": len(faults), "ok": caught == len(faults), "missed": missed}


def run_python_engine(source: str, tmpdir: Path) -> CanonicalEnvelope:
    f = tmpdir / "case.thc"
    f.write_text(source, encoding="utf-8", newline="\n")
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    rc = py_cli_main(
        ["run", "--json", "--", str(f)],
        stdin=io.StringIO(""),
        stdout=out_buf,
        stderr=err_buf,
        environ={},
    )
    payload = json.loads(out_buf.getvalue())
    diags = payload.get("diagnostics") or []
    first = diags[0] if diags else {}
    return CanonicalEnvelope(
        engine="python",
        exit_code=int(rc),
        stdout=_norm_nl(str(payload.get("stdout", ""))),
        error_code=first.get("code"),
        stage=first.get("stage"),
    )


def run_rust_native(thc_exe: Path, source: str, tmpdir: Path) -> CanonicalEnvelope:
    f = tmpdir / "case.thc"
    f.write_text(source, encoding="utf-8", newline="\n")
    proc = subprocess.run(
        [str(thc_exe), "run", "--json", "--", str(f)],
        capture_output=True,
        timeout=15,
        check=False,
    )
    payload = json.loads(proc.stdout.decode("utf-8"))
    diags = payload.get("diagnostics") or []
    first = diags[0] if diags else {}
    return CanonicalEnvelope(
        engine="rust-native",
        exit_code=int(proc.returncode),
        stdout=_norm_nl(str(payload.get("stdout", ""))),
        error_code=first.get("code"),
        stage=first.get("stage"),
    )


def run_rust_wasm_batch(node_exe: str, pkg_node_js: Path, sources: list[str]) -> list[CanonicalEnvelope]:
    """Run all cases in one fast Node.js process invoking `tc_wasm.run_source_json`."""
    driver = r"""
const fs = require("fs");
const wasm = require(process.argv[1]);
const inputs = JSON.parse(fs.readFileSync(0, "utf-8"));
const results = inputs.map((src) => {
  const p = JSON.parse(wasm.run_source_json(src, '{"filename":"case.thc"}'));
  const first = (p.diagnostics && p.diagnostics[0]) || {};
  return {
    exit_code: p.exit_code,
    stdout: String(p.stdout || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n"),
    error_code: first.code || null,
    stage: first.stage || null,
  };
});
process.stdout.write(JSON.stringify(results));
"""
    proc = subprocess.run(
        [node_exe, "-e", driver, str(pkg_node_js)],
        input=json.dumps(sources, ensure_ascii=False).encode("utf-8"),
        capture_output=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"WASM batch runner failed: {proc.stderr.decode('utf-8', 'replace')}")
    raw = json.loads(proc.stdout.decode("utf-8"))
    return [
        CanonicalEnvelope(
            engine="rust-wasm",
            exit_code=int(r["exit_code"]),
            stdout=str(r["stdout"]),
            error_code=r["error_code"],
            stage=r["stage"],
        )
        for r in raw
    ]


def generate_parity_corpus(seed: int, count: int) -> list[tuple[str, str]]:
    """Generate 3-tier corpus: 60% Grammar, 25% LangFuzz Seed Mutator, 15% Boundary/Unicode/Decimal."""
    rng = random.Random(seed)
    cases: list[tuple[str, str]] = []

    n_grammar = int(count * 0.60)
    n_fuzz = int(count * 0.25)
    n_boundary = max(1, count - n_grammar - n_fuzz)

    # Tier 1: Grammar Generator (60%)
    for i in range(n_grammar):
        kind = i % 6
        a = rng.randint(-500, 500)
        b = rng.choice([x for x in range(-25, 26) if x != 0])
        if kind == 0:
            src = (
                f"ให้ ก = {a}\nให้ ข = {b}\n"
                f"แสดง(ก + ข, ก - ข, ก * ข, ก % ข)\n"
            )
        elif kind == 1:
            n = rng.randint(1, 12)
            src = (
                f"ให้ ผล = []\nสำหรับ ค = 1 ถึง {n}\n"
                f"    นิยาม คืน()\n        คืนค่า ค * 2\n    จบ\n"
                f"    เพิ่มท้าย(ผล, คืน)\nจบ\n"
                f"ให้ รวม = 0\nสำหรับ ด = 0 ถึง {n - 1}\n"
                f"    รวม = รวม + ผล[ด]()\nจบ\nแสดง(รวม)\n"
            )
        elif kind == 2:
            s_thai = rng.choice(["กาแฟเย็น", "ข้าวผัดกุ้ง", "น้ำส้มคั้น", "ส้มตำไทย", "ไทยโค้ด"])
            src = (
                f'ให้ ด = {{ "ชื่อ": "{s_thai}", "ราคา": {abs(a)}, "จำนวน": {abs(b)} }}\n'
                f'แสดง(ขนาด(ด), มีคีย์(ด, "ชื่อ"), ด["ชื่อ"], ด["ราคา"] * ด["จำนวน"])\n'
            )
        elif kind == 3:
            amt = f"{rng.randint(1, 9999)}.{rng.randint(0, 99):02d}"
            src = (
                'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\n'
                f'ให้ ยอด = เงิน.เงินบาท("{amt}")\n'
                'ให้ ผล = เงิน.คำนวณภาษี_VAT(ยอด, "7")\n'
                'แสดง(เงิน.จัดรูปแบบเงินบาท(ผล["ยอดรวม"]))\n'
            )
        elif kind == 4:
            be_y = rng.randint(2480, 2600)
            m = rng.randint(1, 12)
            d = rng.randint(1, 28)
            src = (
                'นำเข้า "มาตรฐาน/วันที่" เป็น ว\n'
                f"ให้ วัน = ว.สร้างวันที่_พศ({be_y}, {m}, {d})\n"
                'แสดง(ว.ตรวจปีอธิกสุรทิน_พศ(วัน["ปี_พศ"]), ว.จัดรูปแบบวันที่ไทย(วัน, { "รูปแบบ": "ย่อ" }))\n'
            )
        else:
            src = (
                'นำเข้า "มาตรฐาน/JSON" เป็น เจ\n'
                f'ให้ ข้อ = เจ.แปลงเป็นข้อความ({{ "รหัส": {i}, "ค่า": [{a}, {b}, จริง, ว่าง] }})\n'
                'ให้ อ่าน = เจ.อ่านข้อความ(ข้อ)\n'
                'แสดง(อ่าน["รหัส"], ขนาด(อ่าน["ค่า"]))\n'
            )
        cases.append((f"G{i + 1:03d}", src))

    # Tier 2: LangFuzz Seed Mutator from normative-core conformance (25%)
    core_seeds = sorted((REPO_ROOT / "conformance" / "cases" / "normative-core").glob("*.thc"))
    seed_texts = [p.read_text(encoding="utf-8") for p in core_seeds[:20]]
    for i in range(n_fuzz):
        base = rng.choice(seed_texts)
        lines = base.splitlines()
        mut_kind = i % 4
        if mut_kind == 0 and len(lines) > 1:
            # Duplicate safe expression line
            idx = rng.randrange(len(lines))
            src = "\n".join(lines[: idx + 1]) + "\n"
        elif mut_kind == 1:
            # Flip integer literal slightly
            src = base.replace("10", str(rng.randint(1, 99)), 1)
        elif mut_kind == 2:
            # Append arithmetic epilogue
            src = base + f"\nแสดง({rng.randint(1, 50)} + {rng.randint(1, 50)})\n"
        else:
            # Test syntax/runtime error parity on truncated token
            src = f"ให้ ค่า_{i} = {rng.randint(1, 99)} +\n"
        cases.append((f"F{i + 1:03d}", src))

    # Tier 3: Boundary, Unicode 17 WTT 2.0, Decimal GDA, Collation & Error Parity (15%)
    boundary_pool = [
        'แสดง(-0.0, 0.0, -0.0 == 0.0)\n',
        'ให้ x = 2 ** 200\nแสดง(x % 97, x + 1)\n',
        'ให้ ข้อ = "ก๋วยเตี๋ยว🇹🇭"\nแสดง(ขนาด(ข้อ), ข้อ[0], ข้อ[-1])\n',
        'ให้ ก = "ก\u0e48\u0e38"\nแสดง(ก)\n',  # E102 WTT 2.0 pre-NFC
        'ให้ ก = ๑๒๓\n',  # E104 Thai digit
        'ให้ ก = "abc\n',  # E103 unterminated string
        'ให้ ก = 1 / 0\n',  # E303 div zero
        'แสดง(ไม่รู้จัก)\n',  # E301 undefined
        'ให้ ก = [1, 2]\nแสดง(ก[9])\n',  # E305 index out of range
        'ให้ ด = { "ก": 1 }\nแสดง(ด["ข"])\n',  # E306 key not found
        'นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\nง.เงินบาท(1.5)\n',  # E506 float rejected
        'นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\nแสดง(ง.แบ่งยอดเงิน(ง.เงินบาท("100.00"), 3))\n',
        'นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\nแสดง(ง.ปัดเศษเงิน(ง.เงินบาท("2.505"), 2, { "โหมดปัด": "HALF_EVEN" }))\n',
        'นำเข้า "มาตรฐาน/วันที่" เป็น ว\nว.อ่าน_ISO8601("2026-12-27T10:00:00")\n',  # E505 naive rejected
        'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\nให้ ฐ = ดบ.เปิด(":memory:")\nดบ.คำสั่ง(ฐ, "CREATE TABLE t (id INT, k TEXT)")\nดบ.คำสั่ง(ฐ, "INSERT INTO t VALUES (?, ?)", [1, "ไทย"])\nแสดง(ดบ.สอบถามแถวเดียว(ฐ, "SELECT k FROM t WHERE id = ?", [1])["k"], ดบ.ตรวจความสมบูรณ์(ฐ))\nดบ.ปิด(ฐ)\n',
        'นำเข้า "มาตรฐาน/ไบต์" เป็น บ\nให้ ข = บ.จากข้อความ("สวัสดี")\nแสดง(บ.เป็นฐานสิบหก(ข), บ.เป็นข้อความ(ข))\n',
        'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\nนำเข้า "มาตรฐาน/ไบต์" เป็น บ\nแสดง(บ.เป็นฐานสิบหก(ดบ.สร้างคีย์เรียงไทย("ไก่")), บ.เป็นฐานสิบหก(ดบ.สร้างคีย์ตัวเลขแม่นยำ("-12.50")))\n',
        'ให้ ล = []\nเพิ่มท้าย(ล, ล)\nให้ ม = []\nเพิ่มท้าย(ม, ม)\nแสดง(ล == ม)\n',  # Cycle bisimulation
        'ให้ จ = จริง\nแสดง(จ == 1, เท็จ == 0, ขนาด("อำ"))\n',  # Bool != Int & SARA AM len
        'นิยาม นับ(ก)\n    ถ้า ก <= 0\n        คืนค่า 0\n    จบ\n    คืนค่า ก + นับ(ก - 1)\nจบ\nแสดง(นับ(25))\n',
    ]
    for i in range(n_boundary):
        cases.append((f"B{i + 1:03d}", boundary_pool[i % len(boundary_pool)]))

    return cases[:count]


def minimize_divergence(
    source: str,
    thc_exe: Path,
    node_exe: str,
    pkg_node_js: Path,
) -> str:
    """Line-level delta minimizer (Perses-style shrinker) for any failing parity case."""
    lines = source.splitlines()
    changed = True
    while changed and len(lines) > 1:
        changed = False
        for i in range(len(lines)):
            cand = "\n".join(lines[:i] + lines[i + 1 :]) + "\n"
            with tempfile.TemporaryDirectory(prefix="thc_min_") as td:
                tdp = Path(td)
                ep = run_python_engine(cand, tdp)
                er = run_rust_native(thc_exe, cand, tdp)
                ew = run_rust_wasm_batch(node_exe, pkg_node_js, [cand])[0]
                if compare_envelopes(ep, er) or compare_envelopes(ep, ew):
                    lines.pop(i)
                    changed = True
                    break
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ThaiCode v2.0.0 3-Way Differential Parity Harness")
    parser.add_argument("--seed", type=int, default=20261227)
    parser.add_argument("--count", type=int, default=130)
    parser.add_argument(
        "--delta-dir",
        type=Path,
        default=None,
        help="Optional directory of new fuzz corpus UTF-8 seeds to include in 3-way parity check",
    )
    parser.add_argument(
        "--thc-exe",
        type=Path,
        default=BUILD_ROOT / "dist" / "thc" / "thc.exe",
    )
    parser.add_argument(
        "--node-exe",
        default=str(TOOLS_ROOT / "node" / "node-v22.24.0-win-x64" / "node.exe"),
    )
    parser.add_argument(
        "--wasm-pkg-node",
        type=Path,
        default=BUILD_ROOT / "wasm-staging" / "pkg-node" / "tc_wasm.js",
    )
    args = parser.parse_args(argv)

    # 1. Meta-Oracle Self-Test (MUST be 10/10)
    meta = run_meta_oracle_self_test()
    if not meta["ok"]:
        print(json.dumps({"ok": False, "phase": "META_ORACLE", "meta_oracle": meta}, ensure_ascii=False, indent=2))
        return 1

    # 2. Generate 3-tier corpus (+ optional --delta-dir UTF-8 corpus seeds from fuzz_daily.yml)
    corpus = generate_parity_corpus(args.seed, args.count) if args.count > 0 else []
    if args.delta_dir is not None and args.delta_dir.is_dir():
        for p in sorted(args.delta_dir.rglob("*")):
            if not p.is_file():
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            corpus.append((f"delta:{p.name}", text))
    sources = [src for _, src in corpus]

    # 3. Execute all cases on WASM in batch, plus Python & Rust Native in isolated temp dirs
    wasm_envs = run_rust_wasm_batch(args.node_exe, args.wasm_pkg_node, sources)

    passed = 0
    divergences: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="thc_parity3_") as td:
        tdp = Path(td)
        for idx, (cid, src) in enumerate(corpus):
            ep = run_python_engine(src, tdp)
            er = run_rust_native(args.thc_exe, src, tdp)
            ew = wasm_envs[idx]
            diff_pr = compare_envelopes(ep, er)
            diff_pw = compare_envelopes(ep, ew)
            if diff_pr is None and diff_pw is None:
                passed += 1
            else:
                minimized = minimize_divergence(src, args.thc_exe, args.node_exe, args.wasm_pkg_node)
                divergences.append(
                    {
                        "id": cid,
                        "diff_py_vs_rust_native": diff_pr,
                        "diff_py_vs_rust_wasm": diff_pw,
                        "minimized_source": minimized,
                    }
                )

    report = {
        "ok": len(divergences) == 0 and meta["ok"],
        "seed": args.seed,
        "meta_oracle": meta,
        "total": len(corpus),
        "passed": passed,
        "failed": len(divergences),
        "divergences": divergences[:10],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
