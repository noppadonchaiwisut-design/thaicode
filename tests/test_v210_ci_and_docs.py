"""M6 Verification Suite: Fuzzing CI, Release OIDC Hardening, Docs Site & Playground v2.1.0."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CI_DIR = REPO_ROOT / "packaging" / "ci"
PINNED_USES_RE = re.compile(r"uses:\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)@([0-9a-f]{40})\b")
ANY_USES_RE = re.compile(r"^\s*-?\s*uses:\s*(.+)$", re.MULTILINE)


class TestM6CiAndSupplyChain(unittest.TestCase):
    def test_all_ci_workflows_enforce_sha_pinning_least_privilege_and_no_pat(self) -> None:
        workflows = sorted(CI_DIR.glob("*.yml"))
        names = {p.name for p in workflows}
        self.assertTrue(
            {"release.yml", "pr_fuzz_smoke.yml", "fuzz_daily.yml", "fuzz_weekly.yml"}.issubset(names),
            f"Missing expected CI workflows: {names}",
        )
        for wf in workflows:
            text = wf.read_text(encoding="utf-8")
            code_only = "\n".join(
                ln for ln in text.splitlines() if not ln.lstrip().startswith("#")
            )
            with self.subTest(workflow=wf.name):
                self.assertIn("permissions: {}", code_only)
                self.assertNotIn("pull_request_target", code_only)
                self.assertNotIn("VSCE_PAT", code_only)
                self.assertNotIn("OVSX_PAT", code_only)

                uses_lines = ANY_USES_RE.findall(text)
                self.assertGreater(len(uses_lines), 0)
                for raw_use in uses_lines:
                    cleaned = raw_use.split("#", 1)[0].strip()
                    self.assertRegex(
                        f"uses: {cleaned}",
                        PINNED_USES_RE,
                        f"{wf.name}: unpinned action reference: {cleaned}",
                    )

                # Every actions/checkout must disable persist-credentials
                checkout_blocks = re.split(r"(?=uses:\s*actions/checkout@)", text)[1:]
                self.assertGreater(len(checkout_blocks), 0)
                for block in checkout_blocks:
                    window = "\n".join(block.splitlines()[:5])
                    self.assertIn(
                        "persist-credentials: false",
                        window,
                        f"{wf.name}: actions/checkout missing persist-credentials: false",
                    )

    def test_release_workflow_v21_upgrades(self) -> None:
        rel = (CI_DIR / "release.yml").read_text(encoding="utf-8")
        self.assertIn("zizmorcore/zizmor-action@", rel)
        self.assertIn("actions/attest@", rel)
        self.assertNotIn("actions/attest-build-provenance@", rel)
        self.assertIn("cyclonedx-cli validate --fail-on-errors", rel)
        self.assertIn("cosign sign-blob --yes --bundle", rel)
        self.assertIn("v3.1.7", rel)
        self.assertIn("ubuntu-22.04", rel)
        self.assertIn("vsce@^4.0.0 publish --oidc", rel)
        self.assertIn("ovsx@^0.10.0 publish --trusted-publishing", rel)
        self.assertNotIn("thc-v2.0.0-", rel)

    def test_fuzz_artifacts_and_promote_script(self) -> None:
        self.assertTrue((CI_DIR / ".clusterfuzzlite" / "Dockerfile").is_file())
        self.assertTrue((CI_DIR / ".clusterfuzzlite" / "build.sh").is_file())
        self.assertTrue((REPO_ROOT / "editors" / "thaicode-syntax" / "package-lock.json").is_file())
        dict_text = (REPO_ROOT / "rust" / "fuzz" / "dictionaries" / "thaicode.dict").read_text(encoding="utf-8")
        self.assertIn('kw_elif="หรือถ้า"', dict_text)
        self.assertIn('kw_cont="ข้าม"', dict_text)
        self.assertNotIn("ถ้าไม่งั้น", dict_text)
        self.assertNotIn("ข้ามรอบ", dict_text)
        self.assertNotIn("ทีละ", dict_text)
        self.assertIn("thai_sara_am", dict_text)
        self.assertIn("lock_hdr", dict_text)

        with tempfile.TemporaryDirectory() as td:
            crash = Path(td) / "crash-01"
            crash.write_text("ให้ ก\u0E48\u0E38 = 1\n", encoding="utf-8")
            out_json = Path(td) / "reg-001.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    str(REPO_ROOT / "scripts" / "promote_fuzz_crash.py"),
                    "--crash-file",
                    str(crash),
                    "--case-id",
                    "fuzz-reg-001",
                    "--expected-exit",
                    "65",
                    "--expected-error",
                    "E102",
                    "--out",
                    str(out_json),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(payload["id"], "fuzz-reg-001")
            self.assertTrue(payload["utf8_valid"])
            self.assertEqual(payload["expected"]["error_code"], "E102")

    def test_distribution_manifests_and_code_signing_policy(self) -> None:
        scoop = json.loads((REPO_ROOT / "packaging" / "scoop" / "thc-beta.json").read_text(encoding="utf-8"))
        self.assertEqual(scoop["bin"], "thc.exe")
        self.assertIn("checkver", scoop)
        winget = (REPO_ROOT / "packaging" / "winget" / "ThaiCode.Thc.yaml").read_text(encoding="utf-8")
        self.assertIn("PackageIdentifier: ThaiCode.Thc", winget)
        self.assertIn("InstallerType: portable", winget)
        policy = (REPO_ROOT / "docs" / "CODE-SIGNING-POLICY.md").read_text(encoding="utf-8")
        self.assertIn("SignPath Foundation", policy)
        self.assertIn("RFC 3161", policy)
        self.assertIn("minisign -Vm -H", policy)


class TestM6DocsAndPlaygroundUpgrades(unittest.TestCase):
    def test_docs_site_cloudflare_headers_and_pagefind_16(self) -> None:
        headers_path = REPO_ROOT / "docs" / "site" / "public" / "_headers"
        self.assertTrue(headers_path.is_file())
        lines = headers_path.read_text(encoding="utf-8").splitlines()
        non_comment = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
        self.assertLessEqual(len(non_comment), 100)
        for ln in lines:
            self.assertLess(len(ln), 1000)
        joined = "\n".join(non_comment)
        self.assertIn("Content-Type: application/wasm", joined)
        self.assertIn("'wasm-unsafe-eval'", joined)
        self.assertNotIn("'unsafe-eval'", joined)
        # Docs site MUST NOT set global COEP: require-corp (scoped to web/_headers only)
        self.assertNotIn("Cross-Origin-Embedder-Policy: require-corp", joined)

        pkg = json.loads((REPO_ROOT / "docs" / "site" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["devDependencies"]["pagefind"], "^1.6.0")

        astro = (REPO_ROOT / "docs" / "site" / "astro.config.mjs").read_text(encoding="utf-8")
        self.assertIn("ThaiCode v2.1.1", astro)
        self.assertIn("E101–E899", astro)
        self.assertIn("how-to/04-pkg-lockfile-v2.1", astro)
        self.assertIn("how-to/05-bilingual-ide-and-sarif", astro)
        self.assertIn("how-to/06-dual-engine-rollback", astro)

    def test_playground_v1_compression_and_broadcast_channel_leader(self) -> None:
        app_js = (REPO_ROOT / "web" / "app.js").read_text(encoding="utf-8")
        app_code = "\n".join(
            ln for ln in app_js.splitlines() if not ln.lstrip().startswith("//")
        )
        self.assertIn('const DEEPLINK_V1_PREFIX = "v1."', app_code)
        self.assertIn("CompressionStream", app_code)
        self.assertIn("DecompressionStream", app_code)
        self.assertIn("readStreamWithByteCap", app_code)
        self.assertIn("MAX_DEEPLINK_BYTES", app_code)
        self.assertIn("BroadcastChannel", app_code)
        self.assertIn("initOpfsLeaderElection", app_code)
        self.assertIn("vfs_warning", app_code)
        self.assertNotIn("innerHTML", app_code)

        worker_js = (REPO_ROOT / "web" / "thaicode-wasm-worker.js").read_text(encoding="utf-8")
        self.assertIn("emitVfsWarningOnce", worker_js)
        self.assertIn("vfs_warning", worker_js)


if __name__ == "__main__":
    unittest.main()
