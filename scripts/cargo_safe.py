#!/usr/bin/env python3
"""Fail-Closed Cargo wrapper enforcing Out-of-Sync CARGO_TARGET_DIR & DIRTY_COUNT=0.

Refuses to run Cargo unless ``CARGO_TARGET_DIR`` (or ``--target-dir``) points
strictly outside the ThaiCode repository (and outside cloud sync roots), and
verifies no ``target/`` directory was created inside the working tree.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RUST_DIR = REPO_ROOT / "rust"


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _load_optional_toolchain_env(env: dict[str, str]) -> None:
    """Merge PATH / INCLUDE / LIB from ``THAICODE_TOOLCHAIN_ENV`` JSON if present."""
    env_file = env.get("THAICODE_TOOLCHAIN_ENV", "").strip()
    if not env_file:
        # Also auto-discover sibling non-sync backup vault if running on owner machine
        candidate = REPO_ROOT.parent.parent / "noppadon-chaiwisut-backups" / "build-v2.0.0" / "tools" / "toolchain_env.json"
        if candidate.is_file():
            env_file = str(candidate)
    if not env_file:
        return
    p = Path(env_file)
    if not p.is_file():
        return
    data = json.loads(p.read_text(encoding="utf-8"))
    prepend_path = data.get("prepend_path", [])
    if prepend_path:
        sep = os.pathsep
        existing = env.get("PATH", "")
        env["PATH"] = sep.join(str(x) for x in prepend_path) + (sep + existing if existing else "")
    for key, val in data.get("set_env", {}).items():
        if key == "CARGO_TARGET_DIR" and env.get("CARGO_TARGET_DIR"):
            continue
        env[str(key)] = str(val)


def _check_sync_target_clean() -> list[Path]:
    bad: list[Path] = []
    for candidate in (REPO_ROOT / "target", RUST_DIR / "target"):
        if candidate.exists():
            bad.append(candidate)
    return bad


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    # Always include user ~/.cargo/bin if present
    cargo_bin = Path.home() / ".cargo" / "bin"
    if cargo_bin.is_dir():
        env["PATH"] = str(cargo_bin) + os.pathsep + env.get("PATH", "")

    _load_optional_toolchain_env(env)

    # Scan ALL argument positions for `--target-dir` or `--target-dir=...` (Fail-Closed pre-check)
    target_dir_raw = env.get("CARGO_TARGET_DIR", "").strip()
    cleaned_args: list[str] = []
    idx = 0
    while idx < len(args):
        a = args[idx]
        if a == "--":
            cleaned_args.extend(args[idx:])
            break
        if a == "--target-dir" and idx + 1 < len(args):
            target_dir_raw = args[idx + 1]
            idx += 2
            continue
        if a.startswith("--target-dir="):
            target_dir_raw = a.split("=", 1)[1]
            idx += 1
            continue
        cleaned_args.append(a)
        idx += 1
    args = cleaned_args

    if not target_dir_raw:
        sys.stderr.write(
            "[cargo_safe] ERROR (Exit 64): CARGO_TARGET_DIR is not set.\n"
            "Set CARGO_TARGET_DIR to a non-sync build directory outside the repository.\n"
        )
        return 64

    target_dir = Path(target_dir_raw).expanduser().resolve()
    forbidden_roots = [REPO_ROOT]
    if REPO_ROOT.parent.name.lower() == "noppadon-chaiwisut":
        forbidden_roots.append(REPO_ROOT.parent)

    for root in forbidden_roots:
        if _is_within(target_dir, root):
            sys.stderr.write(
                f"[cargo_safe] ERROR (Exit 64): Refusing CARGO_TARGET_DIR inside sync/repo zone: {target_dir}\n"
            )
            return 64

    pre_bad = _check_sync_target_clean()
    if pre_bad:
        sys.stderr.write(
            f"[cargo_safe] ERROR (Exit 64): Forbidden target/ directory exists inside repo: {pre_bad}\n"
        )
        return 64

    target_dir.mkdir(parents=True, exist_ok=True)
    env["CARGO_TARGET_DIR"] = str(target_dir)

    cargo_exe = shutil.which("cargo", path=env.get("PATH"))
    if not cargo_exe:
        sys.stderr.write("[cargo_safe] ERROR (Exit 71): 'cargo' executable not found on PATH.\n")
        return 71

    if not args:
        sys.stderr.write("[cargo_safe] Usage: python -B scripts/cargo_safe.py [--target-dir DIR] <cargo-args...>\n")
        return 64

    proc = subprocess.run([cargo_exe, *args], env=env, cwd=str(REPO_ROOT), check=False)

    post_bad = _check_sync_target_clean()
    if post_bad:
        sys.stderr.write(
            f"[cargo_safe] ERROR (Exit 70): Cargo created forbidden target/ inside sync zone: {post_bad}\n"
        )
        return 70

    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
