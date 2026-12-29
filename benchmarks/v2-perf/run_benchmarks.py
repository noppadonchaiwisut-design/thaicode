#!/usr/bin/env python3
"""5-Phase x 7-Workload Real Benchmark Suite for ThaiCode v2.0.0 (M8).

Compares Python v1.2.0 Reference Engine vs Rust Native `thc.exe` (Release) on Windows x64:
- Measures real wall latency (median & P95 ms across warm iterations) per workload separately
  (NEVER averages unrelated workloads into a single bogus number per Playbook 04!).
- Measures real Windows Process Peak RSS (`PeakWorkingSetSize`) & Peak Commit (`PeakPagefileUsage`)
  via Win32 `GetProcessMemoryInfo` (`psapi.dll`) before process handle close.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILD_ROOT = Path(
    os.environ.get(
        "THAICODE_BUILD_ROOT",
        str(REPO_ROOT.parent.parent / "noppadon-chaiwisut-backups" / "build-v2.0.0"),
    )
).resolve()


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _run_with_win32_mem(cmd: list[str], env: dict[str, str]) -> tuple[float, int, int]:
    """Run subprocess and return (elapsed_ms, peak_rss_bytes, peak_commit_bytes)."""
    t0 = time.perf_counter()
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    out, err = proc.communicate(timeout=60)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if proc.returncode != 0:
        raise RuntimeError(
            f"Benchmark command failed (exit {proc.returncode}): {cmd}\n{err.decode('utf-8', 'replace')}"
        )

    peak_rss = 0
    peak_commit = 0
    if sys.platform == "win32" and getattr(proc, "_handle", None):
        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        psapi = ctypes.windll.psapi
        if psapi.GetProcessMemoryInfo(int(proc._handle), ctypes.byref(pmc), pmc.cb):
            peak_rss = int(pmc.PeakWorkingSetSize)
            peak_commit = int(pmc.PeakPagefileUsage)
    return elapsed_ms, peak_rss, peak_commit


WORKLOADS: list[dict[str, str]] = [
    {
        "id": "W1_cold_startup",
        "title": "Cold Startup (`thc --version`)",
        "mode": "version",
        "source": "",
    },
    {
        "id": "W2_lex_parse_check",
        "title": "Lex + Parse + Resolve (`thc check`, ~400 lines Thai)",
        "mode": "check",
        "source": "\n".join(
            f"นิยาม คำนวณ_{i}(ก, ข)\n    ให้ ผล = (ก + ข) * {i + 1}\n    ถ้า ผล > 100\n        คืนค่า ผล - 10\n    จบ\n    คืนค่า ผล\nจบ"
            for i in range(60)
        )
        + "\nแสดง(คำนวณ_1(10, 20))\n",
    },
    {
        "id": "W3_tight_loop_50k",
        "title": "Tight Arithmetic Loop (50,000 iterations)",
        "mode": "run",
        "source": (
            "ให้ รวม = 0\n"
            "สำหรับ ค = 1 ถึง 50000\n"
            "    รวม = รวม + (ค * 3) % 97\n"
            "จบ\n"
            "แสดง(รวม)\n"
        ),
    },
    {
        "id": "W4_recursive_fib22",
        "title": "Recursive Call Overhead (`fib(22)`)",
        "mode": "run",
        "source": (
            "นิยาม ฟิบ(น)\n"
            "    ถ้า น <= 1\n"
            "        คืนค่า น\n"
            "    จบ\n"
            "    คืนค่า ฟิบ(น - 1) + ฟิบ(น - 2)\n"
            "จบ\n"
            "แสดง(ฟิบ(22))\n"
        ),
    },
    {
        "id": "W5_thai_string_dict_collation",
        "title": "Thai UTF-8 String + ThaiDict + Collation (500 keys)",
        "mode": "run",
        "source": (
            'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\n'
            "ให้ ตาราง = {}\n"
            "สำหรับ ค = 1 ถึง 500\n"
            '    ให้ ชื่อ = "สินค้าไทย_" + ข้อความ(ค)\n'
            "    ตาราง[ชื่อ] = ดบ.สร้างคีย์เรียงไทย(ชื่อ)\n"
            "จบ\n"
            "แสดง(ขนาด(ตาราง))\n"
        ),
    },
    {
        "id": "W6_decimal_baht_vat_500",
        "title": "Exact GDA Decimal VAT 7% (`มาตรฐาน/เงินบาท`, 500 ops)",
        "mode": "run",
        "source": (
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\n'
            'ให้ รวม = เงิน.เงินบาท("0.00")\n'
            "สำหรับ ค = 1 ถึง 500\n"
            '    ให้ ผล = เงิน.คำนวณภาษี_VAT(เงิน.เงินบาท("199.75"), "7")\n'
            '    รวม = เงิน.บวก(รวม, ผล["ยอดรวม"])\n'
            "จบ\n"
            "แสดง(รวม)\n"
        ),
    },
    {
        "id": "W7_sqlite_memory_crud_300",
        "title": "SQLite `:memory:` CRUD + Query (`มาตรฐาน/ฐานข้อมูล`, 300 rows)",
        "mode": "run",
        "source": (
            'นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ\n'
            'ให้ ฐ = ดบ.เปิด(":memory:")\n'
            'ดบ.คำสั่ง(ฐ, "CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, price INTEGER)")\n'
            "สำหรับ ค = 1 ถึง 300\n"
            '    ดบ.คำสั่ง(ฐ, "INSERT INTO items VALUES (?, ?, ?)", [ค, "รายการ_" + ข้อความ(ค), ค * 10])\n'
            "จบ\n"
            'ให้ แถว = ดบ.สอบถาม(ฐ, "SELECT id, name FROM items WHERE price >= ?", [2500])\n'
            "แสดง(ขนาด(แถว))\n"
            "ดบ.ปิด(ฐ)\n"
        ),
    },
]


def _p95(vals: list[float]) -> float:
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(len(s) * 0.95)))
    return s[idx]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ThaiCode v2.0.0 5-Phase x 7-Workload Benchmark Suite")
    parser.add_argument("--runs", type=int, default=5, help="Measured runs per workload after 1 warmup")
    parser.add_argument(
        "--rust-exe",
        type=Path,
        default=BUILD_ROOT / "target" / "release" / "thc.exe",
    )
    args = parser.parse_args(argv)

    if not args.rust_exe.is_file():
        sys.stderr.write(f"Missing Rust release binary: {args.rust_exe}\n")
        return 71

    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(REPO_ROOT / "src")

    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="thc_bench_") as td:
        tdp = Path(td)
        for wl in WORKLOADS:
            fpath = tdp / f"{wl['id']}.thc"
            if wl["source"]:
                fpath.write_text(wl["source"], encoding="utf-8", newline="\n")

            if wl["mode"] == "version":
                py_cmd = [sys.executable, "-B", "-X", "utf8", "-m", "thaicode", "--version"]
                rs_cmd = [str(args.rust_exe), "--version"]
            elif wl["mode"] == "check":
                py_cmd = [sys.executable, "-B", "-X", "utf8", "-m", "thaicode", "check", "--", str(fpath)]
                rs_cmd = [str(args.rust_exe), "check", "--", str(fpath)]
            else:
                py_cmd = [sys.executable, "-B", "-X", "utf8", "-m", "thaicode", "run", "--", str(fpath)]
                rs_cmd = [str(args.rust_exe), "run", "--", str(fpath)]

            # Warmup (1 run each)
            _run_with_win32_mem(py_cmd, env)
            _run_with_win32_mem(rs_cmd, env)

            py_times, py_rss, py_commit = [], [], []
            rs_times, rs_rss, rs_commit = [], [], []
            for _ in range(args.runs):
                t, rss, cmt = _run_with_win32_mem(py_cmd, env)
                py_times.append(t)
                py_rss.append(rss)
                py_commit.append(cmt)
                t2, rss2, cmt2 = _run_with_win32_mem(rs_cmd, env)
                rs_times.append(t2)
                rs_rss.append(rss2)
                rs_commit.append(cmt2)

            py_med = statistics.median(py_times)
            rs_med = statistics.median(rs_times)
            speedup = round(py_med / max(rs_med, 0.001), 2)

            results.append(
                {
                    "id": wl["id"],
                    "title": wl["title"],
                    "runs": args.runs,
                    "python_median_ms": round(py_med, 2),
                    "python_p95_ms": round(_p95(py_times), 2),
                    "python_peak_rss_mib": round(max(py_rss) / (1024 * 1024), 2),
                    "python_peak_commit_mib": round(max(py_commit) / (1024 * 1024), 2),
                    "rust_median_ms": round(rs_med, 2),
                    "rust_p95_ms": round(_p95(rs_times), 2),
                    "rust_peak_rss_mib": round(max(rs_rss) / (1024 * 1024), 2),
                    "rust_peak_commit_mib": round(max(rs_commit) / (1024 * 1024), 2),
                    "speedup_x": speedup,
                }
            )

    payload = {
        "schema_version": "1.0",
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "rust_binary": str(args.rust_exe.name),
        "rust_binary_bytes": args.rust_exe.stat().st_size,
        "workloads": results,
    }

    out_dir = Path(__file__).resolve().parent
    (out_dir / "results-v2.0.0.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    md_lines = [
        "# ThaiCode v2.0.0 — 5-Phase x 7-Workload Real Benchmark Report",
        "",
        f"- **Platform:** `{payload['platform']}`",
        f"- **Python Reference:** `v1.2.0` (`Python {payload['python_version']}`)",
        f"- **Rust Native Release Binary:** `thc.exe` (`{payload['rust_binary_bytes']:,}` bytes)",
        "- **Methodology:** 1 warmup + measured iterations per workload; each workload reported separately (never averaged across workloads); Windows `GetProcessMemoryInfo` (`PeakWorkingSetSize` & `PeakPagefileUsage`).",
        "",
        "| Workload | Python Med (ms) | Rust Med (ms) | Speedup | Python Peak RSS (MiB) | Rust Peak RSS (MiB) | Rust Peak Commit (MiB) |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in results:
        md_lines.append(
            f"| {r['title']} | {r['python_median_ms']:.2f} | {r['rust_median_ms']:.2f} | **{r['speedup_x']:.2f}x** | {r['python_peak_rss_mib']:.2f} | {r['rust_peak_rss_mib']:.2f} | {r['rust_peak_commit_mib']:.2f} |"
        )
    (out_dir / "RESULTS-v2.0.0.md").write_text(
        "\n".join(md_lines) + "\n", encoding="utf-8", newline="\n"
    )
    print("\n".join(md_lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
