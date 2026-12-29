"""ThaiCode Test Runner (``thc test``) — Zero-New-Keyword API, TAP v14 & NDJSON."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from typing import Any, TextIO

from thaicode.diagnostics import (
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_USAGE_ERROR,
    make_cli_diagnostic,
)
from thaicode.testing.diff import build_structural_diff, structural_equal, tag_value
from thaicode.testing.reporters import HumanReporter, NDJSONReporter, TAPv14Reporter, TestCaseRecord
from thaicode.testing.runner import ResourceTracker, TestRunResult, discover_test_files, run_test_suite

_TEST_HELP = """การใช้งาน: thc test [ตัวเลือก] [--] [ไฟล์หรือโฟลเดอร์ทดสอบ...]

ตัวเลือก:
  --isolate=<eval|subinterp|process> โหมดแยกสภาพแวดล้อม (ค่าเริ่มต้น eval)
  --reporter=<human|tap|ndjson>      รูปแบบรายงาน (ค่าเริ่มต้น human)
  --json                             ทางลัดสำหรับ --reporter=ndjson (thaicode.test.v1)
  --filter <คำค้น>                   กรองเฉพาะกรณีทดสอบที่มีชื่อตรงคำค้น (NFC)
  --allow-empty                      คืน Exit 0 เมื่อไม่พบกรณีทดสอบที่เลือก
  --strict-platform                  คืน Exit 64 หากแพลตฟอร์มไม่รองรับโหมด --isolate ที่ขอ
  --timeout <วินาที>                 กำหนดเวลาสูงสุดต่อไฟล์ (เกินเวลาคืน Exit 124)
  -h, --help                         แสดงคู่มือการใช้งานนี้
"""


def _emit_error(
    *,
    code: str,
    message: str,
    hint: str,
    exit_code: int,
    ndjson_mode: bool,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    if ndjson_mode:
        diag = make_cli_diagnostic(code=code, stage="cli", message=message, hint=hint)
        stdout.write(
            json.dumps(
                {
                    "schema": NDJSONReporter.SCHEMA,
                    "event": "summary",
                    "ok": False,
                    "exit_code": exit_code,
                    "diagnostics": [diag],
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        stdout.flush()
    else:
        stderr.write(f"ข้อผิดพลาด [CLI {code}] {message}\n  คำแนะนำ: {hint}\n")
        stderr.flush()
    return exit_code


def cli_test(
    args: Sequence[str],
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    environ: Mapping[str, str],
) -> int:
    """CLI handler for ``thc test`` adhering to CLI Contract v1.0 (8 exit codes)."""
    _ = (stdin, environ)
    isolate = "eval"
    reporter_name = "human"
    filter_pattern: str | None = None
    allow_empty = False
    strict_platform = False
    timeout: float | None = None
    targets: list[str] = []

    tokens = list(args)
    ndjson_mode = ("--json" in tokens) or ("--reporter=ndjson" in tokens)

    i = 0
    n = len(tokens)
    after_dd = False
    while i < n:
        tok = tokens[i]
        if after_dd:
            targets.append(tok)
            i += 1
            continue
        if tok == "--":
            after_dd = True
            i += 1
            continue
        if tok in ("-h", "--help"):
            stdout.write(_TEST_HELP)
            stdout.flush()
            return EXIT_OK
        if tok == "--json":
            reporter_name = "ndjson"
            ndjson_mode = True
            i += 1
            continue
        if tok == "--allow-empty":
            allow_empty = True
            i += 1
            continue
        if tok == "--strict-platform":
            strict_platform = True
            i += 1
            continue
        if tok == "--isolate":
            if i + 1 >= n:
                return _emit_error(
                    code="THC-CLI-USAGE",
                    message="แฟล็ก --isolate ต้องการค่า eval, subinterp หรือ process",
                    hint="ตัวอย่าง: --isolate=eval",
                    exit_code=EXIT_USAGE_ERROR,
                    ndjson_mode=ndjson_mode,
                    stdout=stdout,
                    stderr=stderr,
                )
            isolate = tokens[i + 1]
            i += 2
            continue
        if tok.startswith("--isolate="):
            isolate = tok.split("=", 1)[1]
            i += 1
            continue
        if tok == "--reporter":
            if i + 1 >= n:
                return _emit_error(
                    code="THC-CLI-USAGE",
                    message="แฟล็ก --reporter ต้องการค่า human, tap หรือ ndjson",
                    hint="ตัวอย่าง: --reporter=tap",
                    exit_code=EXIT_USAGE_ERROR,
                    ndjson_mode=ndjson_mode,
                    stdout=stdout,
                    stderr=stderr,
                )
            reporter_name = tokens[i + 1]
            ndjson_mode = reporter_name == "ndjson"
            i += 2
            continue
        if tok.startswith("--reporter="):
            reporter_name = tok.split("=", 1)[1]
            ndjson_mode = reporter_name == "ndjson"
            i += 1
            continue
        if tok == "--filter":
            if i + 1 >= n:
                return _emit_error(
                    code="THC-CLI-USAGE",
                    message="แฟล็ก --filter ต้องการคำค้นชื่อเทสต์",
                    hint="ตัวอย่าง: --filter บวกเลข",
                    exit_code=EXIT_USAGE_ERROR,
                    ndjson_mode=ndjson_mode,
                    stdout=stdout,
                    stderr=stderr,
                )
            filter_pattern = tokens[i + 1]
            i += 2
            continue
        if tok.startswith("--filter="):
            filter_pattern = tok.split("=", 1)[1]
            i += 1
            continue
        if tok == "--timeout":
            if i + 1 >= n:
                return _emit_error(
                    code="THC-CLI-USAGE",
                    message="แฟล็ก --timeout ต้องการจำนวนวินาทีที่เป็นบวก",
                    hint="ตัวอย่าง: --timeout 5",
                    exit_code=EXIT_USAGE_ERROR,
                    ndjson_mode=ndjson_mode,
                    stdout=stdout,
                    stderr=stderr,
                )
            raw_t = tokens[i + 1]
            try:
                val = float(raw_t)
                if not math.isfinite(val) or val <= 0.0:
                    raise ValueError
            except ValueError:
                return _emit_error(
                    code="THC-CLI-USAGE",
                    message=f'ค่า --timeout "{raw_t}" ไม่ถูกต้อง',
                    hint="ระบุจำนวนบวกในหน่วยวินาที เช่น --timeout 5",
                    exit_code=EXIT_USAGE_ERROR,
                    ndjson_mode=ndjson_mode,
                    stdout=stdout,
                    stderr=stderr,
                )
            timeout = val
            i += 2
            continue
        if tok.startswith("--timeout="):
            raw_t = tok.split("=", 1)[1]
            try:
                val = float(raw_t)
                if not math.isfinite(val) or val <= 0.0:
                    raise ValueError
            except ValueError:
                return _emit_error(
                    code="THC-CLI-USAGE",
                    message=f'ค่า --timeout "{raw_t}" ไม่ถูกต้อง',
                    hint="ระบุจำนวนบวกในหน่วยวินาที เช่น --timeout=5",
                    exit_code=EXIT_USAGE_ERROR,
                    ndjson_mode=ndjson_mode,
                    stdout=stdout,
                    stderr=stderr,
                )
            timeout = val
            i += 1
            continue
        if tok.startswith("-"):
            return _emit_error(
                code="THC-CLI-USAGE",
                message=f'ไม่รู้จักตัวเลือก "{tok}" สำหรับคำสั่ง thc test',
                hint="ใช้ thc test --help เพื่อดูตัวเลือกที่รองรับ",
                exit_code=EXIT_USAGE_ERROR,
                ndjson_mode=ndjson_mode,
                stdout=stdout,
                stderr=stderr,
            )
        targets.append(tok)
        i += 1

    if isolate not in ("eval", "subinterp", "process"):
        return _emit_error(
            code="THC-CLI-USAGE",
            message=f'ค่า --isolate "{isolate}" ไม่ถูกต้อง (รองรับ eval, subinterp, process)',
            hint="ใช้ --isolate=eval หรือ --isolate=process",
            exit_code=EXIT_USAGE_ERROR,
            ndjson_mode=ndjson_mode,
            stdout=stdout,
            stderr=stderr,
        )

    if reporter_name not in ("human", "tap", "ndjson"):
        return _emit_error(
            code="THC-CLI-USAGE",
            message=f'ค่า --reporter "{reporter_name}" ไม่ถูกต้อง (รองรับ human, tap, ndjson)',
            hint="ใช้ --reporter=human, --reporter=tap หรือ --reporter=ndjson",
            exit_code=EXIT_USAGE_ERROR,
            ndjson_mode=ndjson_mode,
            stdout=stdout,
            stderr=stderr,
        )

    files, err_msg = discover_test_files(targets)
    if err_msg is not None:
        return _emit_error(
            code="THC-IO-NOT-FOUND",
            message=err_msg,
            hint="ตรวจสอบเส้นทางไฟล์หรือโฟลเดอร์ทดสอบ",
            exit_code=EXIT_IO_ERROR,
            ndjson_mode=ndjson_mode,
            stdout=stdout,
            stderr=stderr,
        )

    if reporter_name == "tap":
        reporter = TAPv14Reporter(stdout)
    elif reporter_name == "ndjson":
        reporter = NDJSONReporter(stdout)
    else:
        reporter = HumanReporter(stdout)

    run_res, usage_err = run_test_suite(
        files,
        isolate=isolate,
        strict_platform=strict_platform,
        allow_empty=allow_empty,
        filter_pattern=filter_pattern,
        timeout=timeout,
        reporter=reporter,
    )
    if usage_err is not None:
        return _emit_error(
            code="THC-CLI-UNSUPPORTED-PLATFORM",
            message=f'แพลตฟอร์มปัจจุบันไม่รองรับ --isolate={isolate} ในโหมด --strict-platform',
            hint="ใช้ --isolate=eval หรือนำ --strict-platform ออก",
            exit_code=usage_err,
            ndjson_mode=ndjson_mode,
            stdout=stdout,
            stderr=stderr,
        )

    return run_res.compute_exit_code()


__all__ = [
    "HumanReporter",
    "NDJSONReporter",
    "ResourceTracker",
    "TAPv14Reporter",
    "TestCaseRecord",
    "TestRunResult",
    "build_structural_diff",
    "cli_test",
    "discover_test_files",
    "run_test_suite",
    "structural_equal",
    "tag_value",
]
