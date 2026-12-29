#!/usr/bin/env python3
"""Crash-to-Conformance Regression Promoter for ThaiCode v2.1.0 (DR-V21-07).

Converts a minimized fuzz crash artifact (`cargo fuzz tmin` output) into a
deterministic, human-readable conformance regression test case JSON/source
ready for review under `conformance/cases/` (never storing raw unminimized RNG bytes).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def build_regression_case(
    crash_path: Path,
    case_id: str,
    expected_exit_code: int,
    expected_error_code: str | None,
    description: str,
) -> dict[str, object]:
    raw_bytes = crash_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    try:
        source_text = raw_bytes.decode("utf-8")
        utf8_valid = True
    except UnicodeDecodeError:
        source_text = raw_bytes.decode("utf-8", errors="replace")
        utf8_valid = False

    return {
        "schema_version": "1.0",
        "id": case_id,
        "origin": "fuzz-crash-promotion",
        "source_sha256": sha256,
        "source_bytes_len": len(raw_bytes),
        "utf8_valid": utf8_valid,
        "description": description,
        "source": source_text,
        "expected": {
            "exit_code": expected_exit_code,
            "error_code": expected_error_code,
            "no_panic": True,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Promote a minimized fuzz crash artifact into a deterministic conformance case."
    )
    parser.add_argument("--crash-file", type=Path, required=True, help="Path to minimized crash input")
    parser.add_argument("--case-id", required=True, help="Conformance case identifier (e.g. fuzz-reg-001)")
    parser.add_argument("--expected-exit", type=int, default=65, help="Expected CLI Contract exit code")
    parser.add_argument("--expected-error", default="E101", help="Expected E101-E899 code (or 'none')")
    parser.add_argument("--description", default="Promoted minimized fuzz regression case")
    parser.add_argument("--out", type=Path, default=None, help="Output JSON path (stdout if omitted)")
    parser.add_argument("--dry-run", action="store_true", help="Print JSON payload without writing")
    args = parser.parse_args(argv)

    if not args.crash_file.is_file():
        print(f"ERROR: crash file not found: {args.crash_file}", file=sys.stderr)
        return 66

    err_code = None if str(args.expected_error).lower() == "none" else str(args.expected_error)
    payload = build_regression_case(
        crash_path=args.crash_file,
        case_id=args.case_id,
        expected_exit_code=args.expected_exit,
        expected_error_code=err_code,
        description=args.description,
    )
    rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.dry_run or args.out is None:
        sys.stdout.write(rendered)
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"Promoted crash {args.crash_file} -> {args.out} (sha256={payload['source_sha256'][:12]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
