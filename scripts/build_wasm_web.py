#!/usr/bin/env python3
"""Build ThaiCode v2.1.1 WebAssembly Engine (`tc-wasm`) outside the cloud sync folder.

Pipeline:
1. Build `tc-wasm` via `scripts/cargo_safe.py` (`--target wasm32-unknown-unknown --profile release-wasm`)
   with explicit linear memory bounds (`initial=4 MiB` / 64 pages, `max=128 MiB` / 2048 pages).
2. Run `wasm-bindgen --target web` into `build-v2.1.1/wasm-staging/pkg-web/`
   AND `--target nodejs` into `build-v2.1.1/wasm-staging/pkg-node/` (for Node.js 52/52 parity!).
3. Optimize `.wasm` via `wasm-opt -Oz --strip-debug` (Binaryen).
4. Copy the clean web bundle (`tc_wasm.js`, `tc_wasm_bg.wasm`) + `wasm_manifest.json`
   (raw size, gzip size, SHA-256) into `web/dist/wasm/` while leaving `web/dist/thaicode.zip` intact.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKUPS_ROOT = REPO_ROOT.parent.parent / "noppadon-chaiwisut-backups"
BUILD_ROOT = Path(
    os.environ.get(
        "THAICODE_BUILD_ROOT",
        str(BACKUPS_ROOT / "build-v2.1.1"),
    )
).resolve()
TARGET_DIR = Path(os.environ.get("CARGO_TARGET_DIR", str(BUILD_ROOT / "target"))).resolve()
STAGING_DIR = BUILD_ROOT / "wasm-staging"
WEB_WASM_DIR = REPO_ROOT / "web" / "dist" / "wasm"


def _load_tool_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["CARGO_TARGET_DIR"] = str(TARGET_DIR)
    cargo_bin = Path.home() / ".cargo" / "bin"
    if cargo_bin.is_dir():
        env["PATH"] = str(cargo_bin) + os.pathsep + env.get("PATH", "")
    tc_env = BUILD_ROOT / "tools" / "toolchain_env.json"
    if not tc_env.is_file():
        tc_env = BACKUPS_ROOT / "build-v2.0.0" / "tools" / "toolchain_env.json"
    if tc_env.is_file():
        data = json.loads(tc_env.read_text(encoding="utf-8"))
        prepend = data.get("prepend_path", [])
        if prepend:
            env["PATH"] = os.pathsep.join(str(x) for x in prepend) + os.pathsep + env.get("PATH", "")
        for k, v in data.get("set_env", {}).items():
            if k == "CARGO_TARGET_DIR":
                continue
            env[str(k)] = str(v)
    return env


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _run(cmd: list[str], env: dict[str, str]) -> None:
    print(f"[build_wasm_web] $ {' '.join(cmd)}")
    proc = subprocess.run(cmd, env=env, cwd=str(REPO_ROOT), check=False)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)


def main() -> int:
    env = _load_tool_env()

    # Enforce WASM linear memory limits: initial=64 pages (4 MiB), max=2048 pages (128 MiB)
    existing_rf = env.get("RUSTFLAGS", "").strip()
    mem_flags = "-C link-arg=--initial-memory=4194304 -C link-arg=--max-memory=134217728"
    env["RUSTFLAGS"] = f"{existing_rf} {mem_flags}".strip()

    _run(
        [
            sys.executable,
            "-B",
            str(REPO_ROOT / "scripts" / "cargo_safe.py"),
            "build",
            "--manifest-path",
            "rust/Cargo.toml",
            "--locked",
            "--offline",
            "-p",
            "tc-wasm",
            "--target",
            "wasm32-unknown-unknown",
            "--profile",
            "release-wasm",
        ],
        env,
    )

    raw_wasm = TARGET_DIR / "wasm32-unknown-unknown" / "release-wasm" / "tc_wasm.wasm"
    if not raw_wasm.is_file():
        sys.stderr.write(f"[build_wasm_web] ERROR: missing built wasm at {raw_wasm}\n")
        return 70

    wasm_bindgen = shutil.which("wasm-bindgen", path=env.get("PATH"))
    wasm_opt = shutil.which("wasm-opt", path=env.get("PATH"))
    if not wasm_bindgen:
        sys.stderr.write("[build_wasm_web] ERROR: wasm-bindgen not found on PATH\n")
        return 71

    pkg_web = STAGING_DIR / "pkg-web"
    pkg_node = STAGING_DIR / "pkg-node"
    for d in (pkg_web, pkg_node):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    _run(
        [
            wasm_bindgen,
            str(raw_wasm),
            "--target",
            "web",
            "--out-dir",
            str(pkg_web),
            "--no-typescript",
        ],
        env,
    )
    _run(
        [
            wasm_bindgen,
            str(raw_wasm),
            "--target",
            "nodejs",
            "--out-dir",
            str(pkg_node),
            "--no-typescript",
        ],
        env,
    )

    if wasm_opt:
        for pkg in (pkg_web, pkg_node):
            bg_wasm = pkg / "tc_wasm_bg.wasm"
            opt_out = pkg / "tc_wasm_bg.opt.wasm"
            _run(
                [
                    wasm_opt,
                    "-Oz",
                    "--strip-debug",
                    "--enable-bulk-memory",
                    "--enable-nontrapping-float-to-int",
                    "--enable-sign-ext",
                    str(bg_wasm),
                    "-o",
                    str(opt_out),
                ],
                env,
            )
            shutil.move(str(opt_out), str(bg_wasm))

    WEB_WASM_DIR.mkdir(parents=True, exist_ok=True)
    for fname in ("tc_wasm.js", "tc_wasm_bg.wasm"):
        shutil.copy2(pkg_web / fname, WEB_WASM_DIR / fname)

    wasm_bytes = (WEB_WASM_DIR / "tc_wasm_bg.wasm").read_bytes()
    js_bytes = (WEB_WASM_DIR / "tc_wasm.js").read_bytes()
    gz_bytes = gzip.compress(wasm_bytes, compresslevel=9)

    manifest = {
        "engine": "rust-wasm",
        "version": "2.1.1",
        "wasm_file": "tc_wasm_bg.wasm",
        "js_file": "tc_wasm.js",
        "wasm_raw_bytes": len(wasm_bytes),
        "wasm_gzip_bytes": len(gz_bytes),
        "wasm_sha256": _sha256_bytes(wasm_bytes),
        "js_sha256": _sha256_bytes(js_bytes),
        "memory_initial_pages": 64,
        "memory_max_pages": 2048,
        "wasm_opt_applied": bool(wasm_opt),
    }
    (WEB_WASM_DIR / "wasm_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    if len(gz_bytes) >= 2 * 1024 * 1024:
        sys.stderr.write(f"[build_wasm_web] FAIL: gzipped WASM {len(gz_bytes)} >= 2 MiB budget!\n")
        return 70
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
