#!/usr/bin/env python3
"""Zero-Dependency Crypto-BOM (CBOM) Generator & Supply-Chain Policy Checker (ThaiCode v2.1.1).

Scans ``rust/Cargo.lock`` without external dependencies and classifies every
cryptographic/security-relevant crate according to ``DR-SEC-E4-01/02/04`` and
NIST IR 8547 (classical algorithms transitional toward PQC; forbidden crates hard-fail).
Enforces Wasmtime 48.0.x LTS (>= 48.0.12, EOL 2028-08-20) per ``DR-V22-WT-01``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

SEMVER_STRICT_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?$"
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOCK = REPO_ROOT / "rust" / "Cargo.lock"

# Classification table aligned with playbook-sec-01 (DR-SEC-E4-01/02/04)
DISALLOWED_CRATES: dict[str, str] = {
    "sodiumoxide": "Unmaintained crypto wrapper (DR-SEC-E4-01)",
    "orion": "Unaudited pure-Rust crypto for production (DR-SEC-E4-01)",
    "pqcrypto": "Deprecated pre-FIPS PQC wrapper (DR-SEC-E4-02)",
    "pkcs11": "Unmaintained PKCS#11 binding (DR-SEC-E4-04)",
    "yubikey-piv": "Obsolete v0.0.1 binding (DR-SEC-E4-04)",
    "secured-enclave": "Unmaintained enclave wrapper (DR-SEC-E4-04)",
    "soft-fido2": "Software FIDO2 emulator forbidden in prod (DR-SEC-E4-04)",
    "oqs": "Test-oracle only; forbidden in production (DR-SEC-E4-02)",
    "wasmtime-winch": "Winch JIT forbidden; Cranelift-only required (DR-V200-18)",
    "wasmtime-internal-winch": "Winch JIT forbidden; Cranelift-only required (DR-V200-18)",
    "md-5": "Broken hash algorithm MD5",
    "md5": "Broken hash algorithm MD5",
}

APPROVED_CRYPTO_CRATES: dict[str, dict[str, str]] = {
    "sha2": {"role": "hash", "primitive": "SHA-256/SHA-512", "pqc_readiness": "quantum-resistant-hash"},
    "blake2": {"role": "hash", "primitive": "BLAKE2b-512 (Minisign prehash)", "pqc_readiness": "quantum-resistant-hash"},
    "aws-lc-rs": {"role": "crypto-provider", "primitive": "AEAD/TLS/KDF/PQC", "pqc_readiness": "pqc-capable"},
    "aws-lc-sys": {"role": "crypto-provider", "primitive": "AWS-LC native primitives", "pqc_readiness": "pqc-capable"},
    "rustls": {"role": "tls", "primitive": "TLS 1.3 / RFC 8446", "pqc_readiness": "hybrid-pqc-ready"},
    "rustls-platform-verifier": {"role": "pki", "primitive": "OS Trust Store Verification", "pqc_readiness": "agility-layer"},
    "rustls-webpki": {"role": "pki", "primitive": "X.509 Certificate Verification", "pqc_readiness": "agility-layer"},
    "tokio-rustls": {"role": "tls", "primitive": "Async TLS Adapter", "pqc_readiness": "agility-layer"},
    "secrecy": {"role": "memory-hygiene", "primitive": "SecretBox Zeroize Wrapper", "pqc_readiness": "orthogonal"},
    "zeroize": {"role": "memory-hygiene", "primitive": "Memory Zeroization", "pqc_readiness": "orthogonal"},
    "subtle": {"role": "ct-primitive", "primitive": "Constant-Time Helpers (CI-verified)", "pqc_readiness": "orthogonal"},
    "ed25519-dalek": {"role": "signature", "primitive": "Ed25519 (verify_strict)", "pqc_readiness": "transitional-until-2030"},
    "ml-kem": {"role": "pqc-kem", "primitive": "FIPS 203 ML-KEM", "pqc_readiness": "post-quantum"},
    "ml-dsa": {"role": "pqc-sig", "primitive": "FIPS 204 ML-DSA", "pqc_readiness": "post-quantum"},
    "slh-dsa": {"role": "pqc-sig", "primitive": "FIPS 205 SLH-DSA", "pqc_readiness": "post-quantum"},
}

TRANSITIONAL_CRYPTO_CRATES: dict[str, dict[str, str]] = {
    "ring": {
        "role": "crypto-provider",
        "primitive": "Classical AEAD/ECDSA/Ed25519/SHA2",
        "pqc_readiness": "transitional-to-aws-lc-rs-v2.2",
        "min_safe_version": "0.17.0",
    },
    "siphasher": {
        "role": "non-crypto-hash",
        "primitive": "SipHash-1-3 (HashDoS table keying only)",
        "pqc_readiness": "non-cryptographic",
    },
}


def _parse_semver_strict(ver: str) -> tuple[int, int, int, str | None] | None:
    """Strictly parse SemVer 2.0.0 returning (major, minor, patch, prerelease) or None."""
    m = SEMVER_STRICT_RE.match(ver.strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4))


def build_cbom(lock_path: Path = DEFAULT_LOCK) -> dict[str, Any]:
    raw = lock_path.read_bytes()
    lock_sha256 = hashlib.sha256(raw).hexdigest()
    data = tomllib.loads(raw.decode("utf-8"))
    packages = data.get("package", [])

    assets: list[dict[str, Any]] = []
    disallowed_found: list[dict[str, str]] = []
    advisories: list[dict[str, str]] = []

    for pkg in packages:
        name = str(pkg.get("name", ""))
        version = str(pkg.get("version", ""))
        purl = f"pkg:cargo/{name}@{version}"

        if name in DISALLOWED_CRATES:
            disallowed_found.append(
                {
                    "name": name,
                    "version": version,
                    "purl": purl,
                    "reason": DISALLOWED_CRATES[name],
                }
            )
            assets.append(
                {
                    "name": name,
                    "version": version,
                    "purl": purl,
                    "status": "disallowed",
                    "reason": DISALLOWED_CRATES[name],
                }
            )
            continue

        if name == "ring":
            parsed_ring = _parse_semver_strict(version)
            if parsed_ring is None or parsed_ring[3] is not None or parsed_ring[:3] < (0, 17, 0):
                reason = f"ring {version} < 0.17.0 or prerelease/invalid SemVer forbidden by DR-SEC-E4-01"
                disallowed_found.append({"name": name, "version": version, "purl": purl, "reason": reason})
                assets.append({"name": name, "version": version, "purl": purl, "status": "disallowed", "reason": reason})
                continue

        if name in APPROVED_CRYPTO_CRATES:
            info = APPROVED_CRYPTO_CRATES[name]
            assets.append(
                {
                    "name": name,
                    "version": version,
                    "purl": purl,
                    "status": "approved",
                    "role": info["role"],
                    "primitive": info["primitive"],
                    "pqc_readiness": info["pqc_readiness"],
                }
            )
        elif name in TRANSITIONAL_CRYPTO_CRATES:
            info = TRANSITIONAL_CRYPTO_CRATES[name]
            assets.append(
                {
                    "name": name,
                    "version": version,
                    "purl": purl,
                    "status": "transitional",
                    "role": info["role"],
                    "primitive": info["primitive"],
                    "pqc_readiness": info["pqc_readiness"],
                }
            )

        if name == "wasmtime":
            parsed = _parse_semver_strict(version)
            if parsed is None or parsed[3] is not None:
                reason = (
                    f"Prerelease or unparseable Wasmtime {version} forbidden after v2.1.1 LTS migration; "
                    f"require stable >= 48.0.12 LTS (EOL 2028-08-20)"
                )
                disallowed_found.append({"name": name, "version": version, "purl": purl, "reason": reason})
                assets.append({"name": name, "version": version, "purl": purl, "status": "disallowed", "reason": reason})
            elif parsed[0] == 48 and parsed[1] == 0 and parsed[:3] >= (48, 0, 12):
                advisories.append(
                    {
                        "component": purl,
                        "severity": "info",
                        "status": "lts-supported",
                        "eol_date": "2028-08-20",
                        "plan": "Active Wasmtime 48.0.x LTS (Cranelift-only, EOL 2028-08-20); evaluate Wasmtime 60.x LTS in Q4 2027.",
                    }
                )
            elif parsed[0] == 48 and parsed[1] == 0:
                reason = "Wasmtime 48.0.x < 48.0.12 missing CVE-2026-156175 / GHSA-2fwf-9c8x-wc25 / RUSTSEC-2026-0422 backports (DR-V22-WT-01)"
                disallowed_found.append({"name": name, "version": version, "purl": purl, "reason": reason})
                assets.append({"name": name, "version": version, "purl": purl, "status": "disallowed", "reason": reason})
            else:
                reason = f"Non-LTS or unsupported Wasmtime {version} forbidden after v2.1.1 LTS migration; require >= 48.0.12 LTS (EOL 2028-08-20)"
                disallowed_found.append({"name": name, "version": version, "purl": purl, "reason": reason})
                assets.append({"name": name, "version": version, "purl": purl, "status": "disallowed", "reason": reason})

    assets.sort(key=lambda item: (item["status"], item["name"], item["version"]))
    return {
        "schema_version": "thaicode-cbom-1.0",
        "standard_alignment": "CycloneDX-CBOM-1.7 / NIST-IR-8547",
        "lockfile": str(lock_path.relative_to(REPO_ROOT).as_posix()) if lock_path.is_relative_to(REPO_ROOT) else str(lock_path),
        "lockfile_sha256": lock_sha256,
        "total_workspace_packages": len(packages),
        "crypto_asset_count": len(assets),
        "disallowed_count": len(disallowed_found),
        "ok": len(disallowed_found) == 0,
        "disallowed": disallowed_found,
        "advisories": advisories,
        "assets": assets,
    }


def build_cyclonedx_cbom(lock_path: Path = DEFAULT_LOCK) -> dict[str, Any]:
    """Emit a strict CycloneDX 1.7 CBOM JSON document validatable by `cyclonedx-cli validate`."""
    summary = build_cbom(lock_path)
    from datetime import datetime, timezone

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    components: list[dict[str, Any]] = []
    for asset in summary["assets"]:
        asset_props: list[dict[str, str]] = [
            {"name": "thaicode:crypto:status", "value": str(asset.get("status", "unknown"))},
            {"name": "thaicode:crypto:role", "value": str(asset.get("role", "disallowed"))},
            {"name": "thaicode:crypto:primitive", "value": str(asset.get("primitive", "disallowed"))},
            {"name": "thaicode:crypto:pqc_readiness", "value": str(asset.get("pqc_readiness", "disallowed"))},
        ]
        if "reason" in asset:
            asset_props.append({"name": "thaicode:crypto:reason", "value": str(asset["reason"])})
        components.append(
            {
                "type": "cryptographic-asset",
                "bom-ref": f"crypto:{asset['purl']}",
                "name": asset["name"],
                "version": asset["version"],
                "purl": asset["purl"],
                "cryptoProperties": {
                    "assetType": "algorithm",
                    "algorithmProperties": {
                        "primitive": "other",
                    },
                },
                "properties": asset_props,
            }
        )

    props: list[dict[str, str]] = [
        {"name": "thaicode:cbom:lockfile", "value": str(summary["lockfile"])},
        {"name": "thaicode:cbom:lockfile_sha256", "value": str(summary["lockfile_sha256"])},
        {"name": "thaicode:cbom:total_workspace_packages", "value": str(summary["total_workspace_packages"])},
        {"name": "thaicode:cbom:crypto_asset_count", "value": str(summary["crypto_asset_count"])},
        {"name": "thaicode:cbom:disallowed_count", "value": str(summary["disallowed_count"])},
    ]
    for idx, adv in enumerate(summary["advisories"]):
        props.append(
            {
                "name": f"thaicode:advisory:{idx}",
                "value": f"{adv['component']} EOL {adv['eol_date']} — {adv['plan']}",
            }
        )

    return {
        "$schema": "http://cyclonedx.org/schema/bom-1.7.schema.json",
        "bomFormat": "CycloneDX",
        "specVersion": "1.7",
        "version": 1,
        "metadata": {
            "timestamp": now_iso,
            "component": {
                "type": "application",
                "name": "thaicode",
                "version": "2.1.1",
                "licenses": [{"expression": "MIT OR Apache-2.0"}],
            },
            "properties": props,
        },
        "components": components,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ThaiCode v2.1.1 Crypto-BOM (CBOM) generator & checker")
    parser.add_argument("--lockfile", type=Path, default=DEFAULT_LOCK, help="Path to Cargo.lock")
    parser.add_argument("--out", type=Path, default=None, help="Optional output path for CBOM JSON")
    parser.add_argument(
        "--format",
        choices=("summary", "cyclonedx"),
        default=None,
        help="Output schema: 'cyclonedx' (CycloneDX 1.7 CBOM; default for *.cdx.json) or 'summary'",
    )
    parser.add_argument("--check", action="store_true", help="Fail closed (exit 1) if any disallowed crypto crate is present")
    args = parser.parse_args(argv)

    cbom = build_cbom(args.lockfile)
    use_cdx = args.format == "cyclonedx" or (
        args.format is None and args.out is not None and args.out.name.endswith(".cdx.json")
    )
    payload = build_cyclonedx_cbom(args.lockfile) if use_cdx else cbom
    rendered = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=not use_cdx) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(rendered.encode("utf-8"))
    else:
        sys.stdout.write(rendered)

    if args.check and not cbom["ok"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
