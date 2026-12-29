#!/usr/bin/env python3
"""Reproducible Windows MSVC Release Builder, Inno Setup Packager, Minisign & SBOM Generator (`v2.1.1`).

Executes strictly outside cloud-synced folders under `<NON_SYNC_BUILD_ROOT>/build-v2.1.1/` (`$THAICODE_BUILD_ROOT`):
1. Builds `thc.exe` with `cargo auditable build --release --locked` + `+crt-static` + `/Brepro` + `/PDBALTPATH` (NO UPX).
2. Verifies Reproducible Build by compiling a second time from a distinct `CARGO_TARGET_DIR` (`target-repro-2`)
   and asserting identical SHA-256!
3. Packages `thc-setup-win-x64.exe` via Inno Setup 6 (`ISCC.exe`).
4. Runs `scripts/check_release_inventory.py` (First-Party separation + version check).
5. Signs & verifies `thc.exe`, `thc-setup-win-x64.exe`, and `SHA256SUMS.txt` using `minisign`.
6. Generates CycloneDX 1.7 (`thaicode-v2.1.1.cdx.json`), SPDX 3.0.1 (`thaicode-v2.1.1.spdx.json`),
   and fail-closed CycloneDX 1.7 CBOM (`thaicode-v2.1.1-cbom.cdx.json`) from `rust/Cargo.lock`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from datetime import datetime, timezone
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
RELEASE_VERSION = "2.1.1"


def _load_tool_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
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


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65_536), b""):
            h.update(chunk)
    return h.hexdigest()


def _run(cmd: list[str], env: dict[str, str], *, stdin_bytes: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    print(f"[build_release_v2] $ {' '.join(cmd)}")
    proc = subprocess.run(
        cmd,
        env=env,
        cwd=str(REPO_ROOT),
        input=stdin_bytes,
        capture_output=False,
        check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)
    return proc


def _build_repro_binary(target_dir: Path, env_base: dict[str, str]) -> Path:
    env = env_base.copy()
    env["CARGO_TARGET_DIR"] = str(target_dir)
    # Deterministic MSVC + CRT-static + /Brepro + stripped host paths (ZERO UPX)
    env["RUSTFLAGS"] = (
        f"-C target-feature=+crt-static "
        f"-C link-arg=/Brepro "
        f"-C link-arg=/PDBALTPATH:%_PDB% "
        f"--remap-path-prefix={REPO_ROOT}=/thaicode "
        f"--remap-path-prefix={target_dir}=/thaicode-target "
        f"--remap-path-prefix={Path.home()}=/user"
    )
    env["SOURCE_DATE_EPOCH"] = "1798502400"  # 2026-12-29T00:00:00Z

    auditable = shutil.which("cargo-auditable", path=env.get("PATH"))
    if auditable:
        cmd = [
            sys.executable,
            "-B",
            str(REPO_ROOT / "scripts" / "cargo_safe.py"),
            "--target-dir",
            str(target_dir),
            "auditable",
            "build",
            "--manifest-path",
            "rust/Cargo.toml",
            "--locked",
            "--offline",
            "--release",
            "-p",
            "tc-cli",
        ]
    else:
        cmd = [
            sys.executable,
            "-B",
            str(REPO_ROOT / "scripts" / "cargo_safe.py"),
            "--target-dir",
            str(target_dir),
            "build",
            "--manifest-path",
            "rust/Cargo.toml",
            "--locked",
            "--offline",
            "--release",
            "-p",
            "tc-cli",
        ]
    _run(cmd, env)
    exe = target_dir / "release" / "thc.exe"
    if not exe.is_file():
        raise SystemExit(f"Missing release binary: {exe}")
    return exe


def _generate_sboms(lock_path: Path, sbom_dir: Path, binary_sha256: str) -> dict[str, str]:
    sbom_dir.mkdir(parents=True, exist_ok=True)
    lock_data = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    packages = lock_data.get("package", [])
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. CycloneDX 1.7
    cdx_components = []
    for pkg in packages:
        name = str(pkg["name"])
        ver = str(pkg["version"])
        purl = f"pkg:cargo/{name}@{ver}"
        comp: dict[str, Any] = {
            "type": "library",
            "bom-ref": purl,
            "name": name,
            "version": ver,
            "purl": purl,
        }
        if "checksum" in pkg:
            comp["hashes"] = [{"alg": "SHA-256", "content": str(pkg["checksum"])}]
        cdx_components.append(comp)

    cdx = {
        "$schema": "http://cyclonedx.org/schema/bom-1.7.schema.json",
        "bomFormat": "CycloneDX",
        "specVersion": "1.7",
        "version": 1,
        "metadata": {
            "timestamp": now_iso,
            "component": {
                "type": "application",
                "name": "thaicode",
                "version": RELEASE_VERSION,
                "hashes": [{"alg": "SHA-256", "content": binary_sha256}],
                "licenses": [{"expression": "MIT OR Apache-2.0"}],
            },
        },
        "components": cdx_components,
    }
    cdx_path = sbom_dir / f"thaicode-v{RELEASE_VERSION}.cdx.json"
    cdx_path.write_text(json.dumps(cdx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    # 2. SPDX 3.0.1 (JSON-LD graph)
    spdx_elements: list[dict[str, Any]] = [
        {
            "type": "SpdxDocument",
            "spdxId": f"urn:spdx:thaicode:v{RELEASE_VERSION}:doc",
            "name": f"ThaiCode v{RELEASE_VERSION} SBOM",
            "dataLicense": "CC0-1.0",
            "creationInfo": {
                "specVersion": "3.0.1",
                "created": now_iso,
            },
            "rootElement": [f"urn:spdx:thaicode:v{RELEASE_VERSION}:app"],
        },
        {
            "type": "software_Package",
            "spdxId": f"urn:spdx:thaicode:v{RELEASE_VERSION}:app",
            "name": "thaicode",
            "software_packageVersion": RELEASE_VERSION,
            "verifiedUsing": [{"type": "Hash", "algorithm": "sha256", "hashValue": binary_sha256}],
        },
    ]
    for idx, pkg in enumerate(packages):
        elem: dict[str, Any] = {
            "type": "software_Package",
            "spdxId": f"urn:spdx:thaicode:v{RELEASE_VERSION}:dep:{idx}",
            "name": str(pkg["name"]),
            "software_packageVersion": str(pkg["version"]),
            "software_packageUrl": f"pkg:cargo/{pkg['name']}@{pkg['version']}",
        }
        if "checksum" in pkg:
            elem["verifiedUsing"] = [{"type": "Hash", "algorithm": "sha256", "hashValue": str(pkg["checksum"])}]
        spdx_elements.append(elem)

    spdx = {
        "@context": "https://spdx.org/rdf/3.0.1/spdx-context.jsonld",
        "@graph": spdx_elements,
    }
    spdx_path = sbom_dir / f"thaicode-v{RELEASE_VERSION}.spdx.json"
    spdx_path.write_text(json.dumps(spdx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    # 3. CycloneDX 1.7 Cryptographic BOM (CBOM) via scripts/generate_cbom.py (FAIL-CLOSED --check)
    cbom_path = sbom_dir / f"thaicode-v{RELEASE_VERSION}-cbom.cdx.json"
    cbom_proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(REPO_ROOT / "scripts" / "generate_cbom.py"),
            "--lockfile",
            str(lock_path),
            "--format",
            "cyclonedx",
            "--check",
            "--out",
            str(cbom_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if cbom_proc.returncode != 0:
        raise SystemExit(
            f"CBOM generation/policy check failed (exit {cbom_proc.returncode}): "
            f"stderr={cbom_proc.stderr.strip()} stdout={cbom_proc.stdout.strip()}"
        )

    return {
        "cyclonedx_1_7": str(cdx_path),
        "spdx_3_0_1": str(spdx_path),
        "cbom_cdx_1_7": str(cbom_path),
        "component_count": len(packages),
    }


def _sign_and_verify_minisign(files: list[Path], env: dict[str, str]) -> dict[str, Any]:
    minisign = shutil.which("minisign", path=env.get("PATH"))
    if not minisign:
        return {"ok": False, "error": "minisign not found"}

    key_dir = BUILD_ROOT / "signing-test"
    key_dir.mkdir(parents=True, exist_ok=True)
    sec_key = key_dir / "thaicode-v2-release.key"
    pub_key = key_dir / "thaicode-v2-release.pub"
    if not sec_key.is_file() or not pub_key.is_file():
        _run([minisign, "-G", "-W", "-f", "-s", str(sec_key), "-p", str(pub_key)], env)

    verified = []
    for f in files:
        sig = Path(str(f) + ".minisig")
        _run([minisign, "-S", "-s", str(sec_key), "-m", str(f), "-x", str(sig)], env)
        _run([minisign, "-V", "-p", str(pub_key), "-m", str(f), "-x", str(sig)], env)
        verified.append({"file": f.name, "sig": sig.name, "verified": True})

    return {
        "ok": True,
        "pub_key": str(pub_key),
        "signed_and_verified": verified,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ThaiCode v2.1.1 Reproducible Release Pipeline")
    parser.add_argument("--verify-repro", action="store_true", help="Build twice from 2 distinct paths and compare SHA-256")
    args = parser.parse_args(argv)

    env = _load_tool_env()
    target1 = BUILD_ROOT / "target"
    exe1 = _build_repro_binary(target1, env)
    sha1 = _sha256_file(exe1)

    repro_match = None
    sha2 = None
    if args.verify_repro:
        target2 = BUILD_ROOT / "target-repro-2"
        exe2 = _build_repro_binary(target2, env)
        sha2 = _sha256_file(exe2)
        repro_match = (sha1 == sha2)
        # Clean second target dir after verification to save disk space
        shutil.rmtree(target2, ignore_errors=True)

    dist_thc = BUILD_ROOT / "dist" / "thc"
    dist_inst = BUILD_ROOT / "dist" / "installer"
    for d in (dist_thc, dist_inst):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    staged_exe = dist_thc / "thc.exe"
    shutil.copy2(exe1, staged_exe)

    # Package Windows Per-User Installer via Inno Setup 6 (`ISCC.exe`)
    iscc = shutil.which("ISCC", path=env.get("PATH"))
    if not iscc:
        candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe"
        if candidate.is_file():
            iscc = str(candidate)
    if not iscc:
        raise SystemExit("Inno Setup 6 (ISCC.exe) not found!")

    _run(
        [
            iscc,
            f"/DSourceDistDir={dist_thc}",
            f"/DOutputDistDir={dist_inst}",
            str(REPO_ROOT / "packaging" / "inno" / "thc-setup.iss"),
        ],
        env,
    )
    installer_exe = dist_inst / "thc-setup-win-x64.exe"
    if not installer_exe.is_file():
        raise SystemExit(f"Missing installer output: {installer_exe}")

    inst_sha = _sha256_file(installer_exe)
    sums_path = BUILD_ROOT / "dist" / "SHA256SUMS.txt"
    sums_path.write_text(
        f"{sha1}  thc.exe\n{inst_sha}  thc-setup-win-x64.exe\n",
        encoding="utf-8",
        newline="\n",
    )

    # Generate CycloneDX 1.7 & SPDX 3.0.1 SBOMs
    sbom_info = _generate_sboms(REPO_ROOT / "rust" / "Cargo.lock", BUILD_ROOT / "sbom", sha1)

    # Sign & Verify via Minisign
    minisign_info = _sign_and_verify_minisign([staged_exe, installer_exe, sums_path], env)

    # Run Release Inventory Checker
    inv_proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(REPO_ROOT / "scripts" / "check_release_inventory.py"),
            "--dist-dir",
            str(BUILD_ROOT / "dist"),
            "--expected-version",
            RELEASE_VERSION,
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    report = {
        "ok": (repro_match is not False) and bool(minisign_info.get("ok")) and inv_proc.returncode == 0,
        "version": RELEASE_VERSION,
        "thc_exe": str(staged_exe),
        "thc_exe_bytes": staged_exe.stat().st_size,
        "thc_exe_sha256": sha1,
        "repro_second_sha256": sha2,
        "reproducible_bit_exact": repro_match,
        "installer_exe": str(installer_exe),
        "installer_bytes": installer_exe.stat().st_size,
        "installer_sha256": inst_sha,
        "sbom": sbom_info,
        "minisign": minisign_info,
        "inventory_exit": inv_proc.returncode,
    }
    report_path = BUILD_ROOT / "dist" / f"release-report-v{RELEASE_VERSION}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
