"""Zero-Dependency Language-Agnostic Conformance Suite Runner for ThaiCode v1.0.0.

Executes all cases defined in ``conformance/manifest.json`` inside isolated
temporary directories, verifying SHA-256 integrity, exit codes, normalized
stdout, and CLI Contract v1.0 JSON ``(stage, code)`` diagnostics.

Supports both Python reference execution (``--target-python``) and external
binaries (``--thc-cmd path/to/thc.exe`` or future ``thaicode-rs``).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFORMANCE_DIR = REPO_ROOT / "conformance"
MANIFEST_PATH = CONFORMANCE_DIR / "manifest.json"
CASES_DIR = CONFORMANCE_DIR / "cases"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def load_manifest(manifest_path: Path = MANIFEST_PATH) -> dict[str, Any]:
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def verify_manifest_hashes(
    manifest: dict[str, Any],
    *,
    cases_dir: Path = CASES_DIR,
) -> list[str]:
    """Return a list of hash mismatch or missing-file error strings."""
    errors: list[str] = []
    for case in manifest.get("cases", []):
        case_id = case["id"]
        for file_entry in case.get("files", []):
            rel = file_entry["path"]
            expected = file_entry["sha256"]
            full = cases_dir / Path(rel)
            if not full.is_file():
                errors.append(f"{case_id}: missing file {rel}")
                continue
            actual = _sha256_file(full)
            if actual != expected:
                errors.append(
                    f"{case_id}: sha256 mismatch for {rel} (expected {expected[:12]}, got {actual[:12]})"
                )
    return errors


def update_manifest_hashes(
    manifest_path: Path = MANIFEST_PATH,
    *,
    cases_dir: Path = CASES_DIR,
) -> int:
    """Recompute and write deterministic SHA-256 hashes into ``manifest.json``."""
    manifest = load_manifest(manifest_path)
    updated = 0
    for case in manifest.get("cases", []):
        for file_entry in case.get("files", []):
            full = cases_dir / Path(file_entry["path"])
            if not full.is_file():
                raise FileNotFoundError(f"Conformance case file not found: {full}")
            file_entry["sha256"] = _sha256_file(full)
            updated += 1
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return updated


def _run_case_inprocess(
    entry_file: Path,
    *,
    mode: str,
) -> tuple[int, dict[str, Any]]:
    src_path = str(REPO_ROOT / "src")
    if src_path not in sys.path:
        sys.path.insert(0, src_path)
    from thaicode.cli import main as cli_main

    out_buf = io.StringIO()
    err_buf = io.StringIO()
    in_buf = io.StringIO("")
    argv = [mode, "--json", "--", str(entry_file)]
    exit_code = cli_main(
        argv,
        stdin=in_buf,
        stdout=out_buf,
        stderr=err_buf,
        environ={},
    )
    payload = json.loads(out_buf.getvalue())
    return exit_code, payload


def _run_case_subprocess(
    cmd_prefix: list[str],
    entry_file: Path,
    *,
    mode: str,
    timeout: float = 10.0,
) -> tuple[int, dict[str, Any]]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.setdefault("PYTHONPATH", str(REPO_ROOT / "src"))
    proc = subprocess.run(
        [*cmd_prefix, mode, "--json", "--", str(entry_file)],
        capture_output=True,
        env=env,
        timeout=timeout,
        check=False,
    )
    raw_out = proc.stdout.decode("utf-8", errors="strict")
    payload = json.loads(raw_out)
    return proc.returncode, payload


def run_conformance(
    *,
    manifest_path: Path = MANIFEST_PATH,
    cases_dir: Path = CASES_DIR,
    check_hash: bool = True,
    thc_cmd: list[str] | None = None,
    tier_filter: str | None = None,
) -> dict[str, Any]:
    """Execute the conformance suite and return a structured result dictionary."""
    manifest = load_manifest(manifest_path)

    hash_errors: list[str] = []
    if check_hash:
        hash_errors = verify_manifest_hashes(manifest, cases_dir=cases_dir)
        if hash_errors:
            return {
                "ok": False,
                "phase": "HASH_CHECK",
                "total": 0,
                "passed": 0,
                "failed": len(hash_errors),
                "failures": hash_errors,
            }

    cases = manifest.get("cases", [])
    if tier_filter:
        cases = [c for c in cases if c.get("tier") == tier_filter]

    passed = 0
    failures: list[str] = []

    for case in cases:
        case_id = case["id"]
        mode = case.get("mode", "run")
        expected_exit = int(case["expected_exit_code"])

        with tempfile.TemporaryDirectory(prefix=f"thc_conf_{case_id}_") as tmpdir:
            tmp_root = Path(tmpdir)
            for file_entry in case.get("files", []):
                src_file = cases_dir / Path(file_entry["path"])
                rel_in_case = file_entry.get("dest", src_file.name)
                dest_file = tmp_root / Path(rel_in_case)
                dest_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dest_file)

            entry_dest = case.get("entry_dest", Path(case["entry"]).name)
            entry_file = tmp_root / Path(entry_dest)

            try:
                if thc_cmd is None:
                    exit_code, payload = _run_case_inprocess(entry_file, mode=mode)
                else:
                    exit_code, payload = _run_case_subprocess(thc_cmd, entry_file, mode=mode)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{case_id}: runner error ({type(exc).__name__}: {exc})")
                continue

            if exit_code != expected_exit:
                failures.append(
                    f"{case_id}: exit_code mismatch (expected {expected_exit}, got {exit_code}; "
                    f"diagnostics={payload.get('diagnostics')})"
                )
                continue

            if payload.get("exit_code") != expected_exit:
                failures.append(
                    f"{case_id}: JSON exit_code mismatch (expected {expected_exit}, got {payload.get('exit_code')})"
                )
                continue

            if expected_exit == 0:
                if mode == "run" and "expected_stdout" in case:
                    actual_out = _normalize_newlines(payload.get("stdout", ""))
                    expected_out = _normalize_newlines(case["expected_stdout"])
                    if actual_out != expected_out:
                        failures.append(
                            f"{case_id}: stdout mismatch\n  expected: {expected_out!r}\n  got:      {actual_out!r}"
                        )
                        continue
                if payload.get("diagnostics"):
                    failures.append(
                        f"{case_id}: expected empty diagnostics on exit 0, got {payload['diagnostics']}"
                    )
                    continue
            else:
                diags = payload.get("diagnostics", [])
                if not diags:
                    failures.append(f"{case_id}: expected diagnostics on exit {expected_exit}, got []")
                    continue
                first = diags[0]
                exp_code = case.get("expected_code")
                exp_stage = case.get("expected_stage")
                if exp_code is not None and first.get("code") != exp_code:
                    failures.append(
                        f"{case_id}: error code mismatch (expected {exp_code}, got {first.get('code')})"
                    )
                    continue
                if exp_stage is not None and first.get("stage") != exp_stage:
                    failures.append(
                        f"{case_id}: stage mismatch (expected {exp_stage}, got {first.get('stage')})"
                    )
                    continue

            passed += 1

    return {
        "ok": len(failures) == 0,
        "phase": "CONFORMANCE_RUN",
        "lang_spec_version": manifest.get("lang_spec_version"),
        "total": len(cases),
        "passed": passed,
        "failed": len(failures),
        "failures": failures,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="ThaiCode v1.0 Language-Agnostic Conformance Runner"
    )
    parser.add_argument(
        "--check-hash",
        action="store_true",
        help="Verify SHA-256 hashes in conformance/manifest.json",
    )
    parser.add_argument(
        "--check-hash-only",
        action="store_true",
        help="Only verify SHA-256 hashes without executing cases",
    )
    parser.add_argument(
        "--update-hashes",
        action="store_true",
        help="Recompute SHA-256 hashes in conformance/manifest.json",
    )
    parser.add_argument(
        "--target-python",
        action="store_true",
        help="Run cases against the in-process Python reference runtime (default)",
    )
    parser.add_argument(
        "--thc-cmd",
        type=str,
        default=None,
        help="External command prefix (e.g. 'thc.exe' or 'python -B -m thaicode')",
    )
    parser.add_argument(
        "--tier",
        type=str,
        default=None,
        help="Optional filter by tier (e.g. normative-core, normative-module)",
    )
    args = parser.parse_args(argv)

    if args.update_hashes:
        n = update_manifest_hashes()
        print(f"Updated SHA-256 hashes for {n} conformance files.")
        return 0

    if args.check_hash_only:
        manifest = load_manifest()
        errs = verify_manifest_hashes(manifest)
        if errs:
            print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False, indent=2))
            return 1
        file_count = sum(len(c.get("files", [])) for c in manifest.get("cases", []))
        print(
            json.dumps(
                {
                    "ok": True,
                    "cases": len(manifest.get("cases", [])),
                    "files_verified": file_count,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    cmd_list: list[str] | None = None
    if args.thc_cmd:
        raw_parts = shlex.split(args.thc_cmd, posix=(os.name != "nt"))
        cmd_list = [
            p[1:-1] if (len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'")) else p
            for p in raw_parts
        ]
    result = run_conformance(
        check_hash=args.check_hash or True,
        thc_cmd=cmd_list,
        tier_filter=args.tier,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
