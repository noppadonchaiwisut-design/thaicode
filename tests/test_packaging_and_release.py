"""Zero-Dependency verification for ThaiCode v1.0.0 packaging, LICENSE, pyproject.toml & CI templates."""

from __future__ import annotations

import re
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"
LICENSE_PATH = REPO_ROOT / "LICENSE"
PACKAGING_DIR = REPO_ROOT / "packaging"


class TestPackagingAndReleaseTemplates(unittest.TestCase):
    """Verify W5 packaging metadata, installer safety invariants, and CI SHA pinning."""

    def test_license_and_pyproject_pep639_v100(self) -> None:
        self.assertTrue(LICENSE_PATH.is_file())
        lic_text = LICENSE_PATH.read_text(encoding="utf-8")
        self.assertIn("MIT License", lic_text)
        self.assertIn("Apache License", lic_text)
        self.assertIn("Version 2.0", lic_text)

        raw_toml = PYPROJECT_PATH.read_bytes()
        self.assertFalse(raw_toml.startswith(b"\xef\xbb\xbf"))
        data = tomllib.loads(raw_toml.decode("utf-8"))
        proj = data["project"]
        self.assertEqual(proj["name"], "thaicode")
        self.assertEqual(proj["version"], "2.1.1")
        self.assertEqual(proj["requires-python"], ">=3.14")
        self.assertEqual(proj["license"], "MIT OR Apache-2.0")
        self.assertEqual(proj["license-files"], ["LICENSE"])
        self.assertEqual(proj["dependencies"], [])
        self.assertEqual(proj["scripts"]["thc"], "thaicode.cli:main")
        self.assertEqual(proj["scripts"]["thaicode"], "thaicode.cli:main")
        # PEP 639: never mix legacy License :: classifiers with SPDX license expression
        for clf in proj.get("classifiers", []):
            self.assertFalse(
                clf.startswith("License ::"),
                f"PEP 639 forbids legacy License classifier alongside SPDX expression: {clf}",
            )

    def test_pyinstaller_and_inno_setup_invariants(self) -> None:
        spec_path = PACKAGING_DIR / "pyinstaller" / "thc.spec"
        ver_path = PACKAGING_DIR / "pyinstaller" / "version_info.txt"
        entry_path = PACKAGING_DIR / "pyinstaller" / "entry_thc.py"
        iss_path = PACKAGING_DIR / "inno" / "thc-setup.iss"

        forbidden_zone = "noppadon-chaiwisut-" + "secrets"
        for p in (spec_path, ver_path, entry_path, iss_path):
            self.assertTrue(p.is_file(), f"Missing packaging file: {p}")
            raw = p.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"Unexpected BOM in {p}")
            txt = raw.decode("utf-8")
            self.assertNotIn(forbidden_zone, txt)

        spec_txt = spec_path.read_text(encoding="utf-8")
        self.assertIn("upx=False", spec_txt)
        self.assertIn("console=True", spec_txt)
        self.assertIn("exclude_binaries=True", spec_txt)
        self.assertIn("X utf8=1", spec_txt)
        self.assertIn("SPECPATH", spec_txt)

        ver_txt = ver_path.read_text(encoding="utf-8")
        self.assertIn("filevers=(2, 1, 1, 0)", ver_txt)
        self.assertIn("'ProductVersion', '2.1.1'", ver_txt)

        iss_txt = iss_path.read_text(encoding="utf-8")
        # Exact locked v0.9.0 AppId for seamless upgrades
        self.assertIn("AppId={{8E9A7C4F-3B2D-4D6A-9E15-7C8F1A2B3D09}", iss_txt)
        self.assertIn('#define MyAppVersion "2.1.1"', iss_txt)
        self.assertIn("VersionInfoVersion={#MyAppVersionFull}", iss_txt)
        self.assertIn("PrivilegesRequired=lowest", iss_txt)
        self.assertIn("ArchitecturesAllowed=x64compatible", iss_txt)
        self.assertIn("Root: HKA;", iss_txt)
        self.assertNotIn("Root: HKCR;", iss_txt)
        self.assertNotIn("[UninstallDelete]", iss_txt)
        self.assertIn("RegWriteExpandStringValue", iss_txt)

    def test_qa_templates_and_ci_release_security(self) -> None:
        e2e_path = PACKAGING_DIR / "qa" / "e2e-installer.Tests.ps1"
        wsb_path = PACKAGING_DIR / "qa" / "sandbox.wsb"
        ci_path = PACKAGING_DIR / "ci" / "release.yml"

        forbidden_zone = "noppadon-chaiwisut-" + "secrets"
        for p in (e2e_path, wsb_path, ci_path):
            self.assertTrue(p.is_file(), f"Missing QA/CI template: {p}")
            raw = p.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"Unexpected BOM in {p}")
            txt = raw.decode("utf-8")
            self.assertNotIn(forbidden_zone, txt)

        e2e_txt = e2e_path.read_text(encoding="utf-8")
        for case_id in ("E2E-01", "E2E-02", "E2E-03", "E2E-04", "E2E-05", "E2E-06"):
            self.assertIn(case_id, e2e_txt)

        wsb_txt = wsb_path.read_text(encoding="utf-8")
        self.assertIn("<Networking>Disable</Networking>", wsb_txt)
        self.assertIn("<ReadOnly>true</ReadOnly>", wsb_txt)
        self.assertIn("<ReadOnly>false</ReadOnly>", wsb_txt)

        ci_txt = ci_path.read_text(encoding="utf-8")
        ci_code = "\n".join(
            ln for ln in ci_txt.splitlines() if not ln.lstrip().startswith("#")
        )
        self.assertIn("permissions: {}", ci_code)
        self.assertNotIn("pull_request_target", ci_code)
        self.assertIn("actions/attest@", ci_code)
        self.assertIn("pypa/gh-action-pypi-publish@", ci_code)
        self.assertIn("--draft", ci_code)
        self.assertIn("--draft=false", ci_code)
        self.assertIn("GH_REPO: ${{ github.repository }}", ci_code)
        self.assertEqual(ci_code.count('--repo "${GITHUB_REPOSITORY}"'), 3)
        self.assertIn("cp ../../LICENSE ./LICENSE", ci_code)
        self.assertEqual(ci_code.count("!contains(github.ref_name, '-')"), 4)
        self.assertNotIn("!contains(github.ref_name, '-rc.')", ci_code)
        self.assertIn("@vscode/vsce@^4.0.0", ci_code)
        self.assertIn("Cross-Origin-Embedder-Policy: require-corp", ci_code)

        # Every `uses:` action must be pinned to a full 40-char lowercase hex commit SHA
        uses_matches = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", ci_code, flags=re.MULTILINE)
        self.assertGreaterEqual(len(uses_matches), 10)
        for ref in uses_matches:
            self.assertRegex(
                ref,
                r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$",
                f"GitHub Action not pinned to 40-char commit SHA: {ref}",
            )


if __name__ == "__main__":
    unittest.main()
