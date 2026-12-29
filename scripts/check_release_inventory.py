"""Release Inventory & First-Party vs Upstream OSS Separator for ThaiCode v2.1.1.

Conforms to ``references/playbook-04-oss-signing-and-smartscreen.md``:
- Separates first-party binaries (``thc.exe``, ``thc-setup-win-x64.exe``) from
  upstream OSS runtime binaries (``python3*.dll``, ``sqlite3.dll``, ``_sqlite3.pyd``,
  ``vcruntime*.dll``, etc.) so SignPath Foundation NEVER re-signs upstream binaries.
- Enforces fail-closed checks: both first-party binaries must exist, zero legacy
  PyInstaller ``_internal/`` or ``*.pyd`` / ``python3*.dll`` leaks are allowed,
  and ``thc.exe version --json`` must match ``--expected-version``.
- Optionally verifies Authenticode signatures via ``signtool verify /pa /v /tw /all``
  (fails whenever exit code != 0, including exit code 2).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any

FIRST_PARTY_NAMES: frozenset[str] = frozenset({"thc.exe", "thc-setup-win-x64.exe"})


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65_536), b""):
            h.update(chunk)
    return h.hexdigest()


def inventory_dist_dir(dist_dir: Path) -> dict[str, Any]:
    first_party: list[dict[str, Any]] = []
    upstream: list[dict[str, Any]] = []
    forbidden_leaks: list[str] = []
    found_fp_names: set[str] = set()
    for item in sorted(dist_dir.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(dist_dir).as_posix()
        rel_lower = rel.lower()
        name_lower = item.name.lower()
        if (
            "_internal/" in rel_lower
            or rel_lower.startswith("_internal/")
            or name_lower.endswith(".pyd")
            or (name_lower.startswith("python3") and name_lower.endswith(".dll"))
        ):
            forbidden_leaks.append(rel)
        entry = {
            "path": rel,
            "size_bytes": item.stat().st_size,
            "sha256": _sha256_file(item),
        }
        if name_lower in FIRST_PARTY_NAMES:
            first_party.append(entry)
            found_fp_names.add(name_lower)
        else:
            upstream.append(entry)
    missing_first_party = sorted(FIRST_PARTY_NAMES - found_fp_names)
    errors: list[str] = []
    if missing_first_party:
        errors.append(f"Missing required first-party binaries: {', '.join(missing_first_party)}")
    if forbidden_leaks:
        errors.append(f"Forbidden legacy runtime leaks detected: {', '.join(forbidden_leaks)}")
    return {
        "ok": len(errors) == 0,
        "dist_dir": str(dist_dir),
        "first_party_count": len(first_party),
        "upstream_count": len(upstream),
        "total_files": len(first_party) + len(upstream),
        "first_party": first_party,
        "upstream": upstream,
        "missing_first_party": missing_first_party,
        "forbidden_leaks": forbidden_leaks,
        "errors": errors,
    }


def _verify_thc_binary_version(thc_exe: Path, expected_version: str) -> list[str]:
    clean_env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in {"PYTHONPATH", "PYTHONUTF8", "PYTHONIOENCODING"}
    }
    proc = subprocess.run(
        [str(thc_exe), "version", "--json"],
        env=clean_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        return [f"{thc_exe.name} version --json failed with exit {proc.returncode}: {proc.stderr.strip()}"]
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return [f"{thc_exe.name} version --json emitted invalid JSON: {exc}"]
    actual = str(payload.get("tool", {}).get("version", ""))
    if actual != expected_version:
        return [f"{thc_exe.name} version mismatch: expected {expected_version!r}, got {actual!r}"]
    return []


def verify_signatures(paths: list[Path]) -> list[str]:
    errors: list[str] = []
    for p in paths:
        res = subprocess.run(
            ["signtool", "verify", "/pa", "/v", "/tw", "/all", str(p)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            errors.append(f"{p.name}: signtool verify exit {res.returncode}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ThaiCode v2.1.1 Release Inventory Checker")
    parser.add_argument("--dist-dir", type=Path, required=True)
    parser.add_argument("--expected-version", type=str, default="2.1.1")
    parser.add_argument("--verify-signatures", action="store_true")
    args = parser.parse_args(argv)

    if not args.dist_dir.is_dir():
        print(json.dumps({"ok": False, "error": f"dist dir not found: {args.dist_dir}"}))
        return 1

    report = inventory_dist_dir(args.dist_dir)
    report["expected_version"] = args.expected_version
    thc_entries = [e for e in report["first_party"] if Path(e["path"]).name.lower() == "thc.exe"]
    if thc_entries:
        ver_errors = _verify_thc_binary_version(args.dist_dir / thc_entries[0]["path"], args.expected_version)
        report["version_errors"] = ver_errors
        report["errors"].extend(ver_errors)
    if args.verify_signatures:
        fp_paths = [args.dist_dir / e["path"] for e in report["first_party"]]
        sig_errors = verify_signatures(fp_paths)
        report["signature_errors"] = sig_errors
        report["errors"].extend(sig_errors)
    report["ok"] = len(report["errors"]) == 0

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
