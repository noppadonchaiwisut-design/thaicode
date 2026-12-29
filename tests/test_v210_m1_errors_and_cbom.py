"""M1 Verification Tests: v2.1.0 Disjoint Error Taxonomy (E800-E899), 3-Way Parity & CBOM."""

from __future__ import annotations

import importlib.util
import re
import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RUST_ERROR_RS = REPO_ROOT / "rust" / "crates" / "tc-core" / "src" / "error.rs"
BUILD_AI_SCRIPT = REPO_ROOT / "scripts" / "build_ai_context.py"
CBOM_SCRIPT = REPO_ROOT / "scripts" / "generate_cbom.py"

from thaicode.diagnostics import (
    IMPORT_ERROR_TEMPLATES,
    LEX_ERROR_TEMPLATES,
    PARSE_ERROR_TEMPLATES,
    RESERVED_V21_ERROR_RANGE,
    RESOLVE_ERROR_TEMPLATES,
    RUNTIME_ERROR_TEMPLATES,
    STDLIB_ERROR_TEMPLATES,
    STDLIB_V11_ERROR_TEMPLATES,
    V12_ERROR_META,
    V12_ERROR_TEMPLATES,
    V21_ERROR_META,
    V21_ERROR_TEMPLATES,
    default_doc_ref_for_code,
    make_e8xx,
)
from thaicode.tokens import SourceSpan


def _load_mod(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestV210M1ErrorsAndCbom(unittest.TestCase):
    def test_v21_error_range_disjoint_from_e101_e799(self) -> None:
        self.assertEqual(RESERVED_V21_ERROR_RANGE, (800, 899))
        self.assertEqual(set(V21_ERROR_TEMPLATES.keys()), set(V21_ERROR_META.keys()))
        self.assertEqual(len(V21_ERROR_TEMPLATES), 20)

        legacy_codes = (
            set(LEX_ERROR_TEMPLATES)
            | set(PARSE_ERROR_TEMPLATES)
            | set(RESOLVE_ERROR_TEMPLATES)
            | set(RUNTIME_ERROR_TEMPLATES)
            | set(IMPORT_ERROR_TEMPLATES)
            | set(STDLIB_ERROR_TEMPLATES)
            | set(STDLIB_V11_ERROR_TEMPLATES)
            | set(V12_ERROR_TEMPLATES)
        )
        self.assertTrue(legacy_codes.isdisjoint(set(V21_ERROR_TEMPLATES.keys())))

        for code in V21_ERROR_TEMPLATES:
            num = int(code[1:])
            self.assertGreaterEqual(num, 800)
            self.assertLessEqual(num, 879)
            self.assertEqual(default_doc_ref_for_code(code), f"docs/ai/errors.md#{code.lower()}")

    def test_three_way_parity_rust_python_ai_context(self) -> None:
        rust_src = RUST_ERROR_RS.read_text(encoding="utf-8")
        v21_block = rust_src.split("pub const V21_ERROR_CATALOG", 1)[1].split("];", 1)[0]
        rust_v21_codes = re.findall(r'"(E8\d{2})"', v21_block)
        self.assertEqual(len(rust_v21_codes), 20)
        self.assertEqual(set(rust_v21_codes), set(V21_ERROR_TEMPLATES.keys()))

        ai_mod = _load_mod("_m1_ai_builder", BUILD_AI_SCRIPT)
        ai_v21_codes = [row[0] for row in ai_mod.V21_ERROR_DESCRIPTIONS]
        self.assertEqual(rust_v21_codes, ai_v21_codes)

        # Total active codes across E101-E899: 140 legacy + 20 v2.1 = 160
        total_active = (
            len(LEX_ERROR_TEMPLATES)
            + len(PARSE_ERROR_TEMPLATES)
            + len(RESOLVE_ERROR_TEMPLATES)
            + len(RUNTIME_ERROR_TEMPLATES)
            + len(IMPORT_ERROR_TEMPLATES)
            + len(STDLIB_ERROR_TEMPLATES)
            + len(STDLIB_V11_ERROR_TEMPLATES)
            + len(V12_ERROR_TEMPLATES)
            + len(ai_mod.V20_ERROR_DESCRIPTIONS)
            + len(ai_mod.V21_ERROR_DESCRIPTIONS)
        )
        self.assertEqual(total_active, 160)

        # Verify exit code exactness for all v2.1 codes
        for code, _stage, exit_code, _summary, _fix in ai_mod.V21_ERROR_DESCRIPTIONS:
            self.assertEqual(int(V21_ERROR_META[code]["exit_code"]), exit_code)
            sp = SourceSpan(0, 0, 1, 1, 1, 1, 1)
            err = make_e8xx(code, reason_th="ทดสอบ", span=sp)
            self.assertEqual(err.code, code)
            self.assertEqual(err.exit_code, exit_code)

        # Verify critical legacy v1.2 exit codes remain intact
        self.assertEqual(V12_ERROR_META["E640"]["exit_code"], 70)
        self.assertEqual(V12_ERROR_META["E653"]["exit_code"], 101)
        self.assertEqual(V12_ERROR_META["E655"]["exit_code"], 71)

    def test_cbom_generator_passes_policy(self) -> None:
        cbom_mod = _load_mod("_m1_cbom", CBOM_SCRIPT)
        report = cbom_mod.build_cbom()
        self.assertTrue(report["ok"], msg=f"Disallowed crypto crates: {report['disallowed']}")
        self.assertEqual(report["disallowed_count"], 0)
        self.assertGreaterEqual(report["crypto_asset_count"], 4)
        self.assertTrue(
            any(
                "wasmtime@48.0." in a["component"]
                and a.get("status") == "lts-supported"
                and a.get("eol_date") == "2028-08-20"
                for a in report["advisories"]
            ),
            msg=f"Expected active Wasmtime 48.0.x LTS advisory (EOL 2028-08-20), got: {report['advisories']}",
        )
        cdx = cbom_mod.build_cyclonedx_cbom()
        self.assertEqual(cdx["bomFormat"], "CycloneDX")
        self.assertEqual(cdx["specVersion"], "1.7")
        self.assertEqual(cdx["$schema"], "http://cyclonedx.org/schema/bom-1.7.schema.json")
        self.assertGreaterEqual(len(cdx["components"]), 4)
        self.assertEqual(cdx["components"][0]["type"], "cryptographic-asset")

        # R2-L-1 regression: disallowed crate must NOT raise KeyError in CycloneDX CBOM mode
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            bad_lock = Path(td) / "Cargo.lock"
            bad_lock.write_text(
                'version = 4\n[[package]]\nname = "sodiumoxide"\nversion = "0.2.7"\n',
                encoding="utf-8",
            )
            bad_cdx = cbom_mod.build_cyclonedx_cbom(bad_lock)
            self.assertEqual(len(bad_cdx["components"]), 1)
            props = {p["name"]: p["value"] for p in bad_cdx["components"][0]["properties"]}
            self.assertEqual(props["thaicode:crypto:status"], "disallowed")
            self.assertIn("thaicode:crypto:reason", props)

            # v2.1.1 LTS regression: Non-LTS, unpatched, prerelease, minor-drift & mixed lockfiles must fail closed
            for bad_wt in ("52.0.1", "48.0.11", "48.0.12-rc.1", "48.1.0", "60.0.0"):
                wt_lock = Path(td) / f"Cargo-{bad_wt}.lock"
                wt_lock.write_text(
                    f'version = 4\n[[package]]\nname = "wasmtime"\nversion = "{bad_wt}"\n',
                    encoding="utf-8",
                )
                wt_report = cbom_mod.build_cbom(wt_lock)
                self.assertFalse(wt_report["ok"], msg=f"Wasmtime {bad_wt} must fail CBOM check")
                self.assertEqual(wt_report["disallowed_count"], 1)

            # Prerelease ring (< 0.17.0 per SemVer) must fail closed
            ring_pre = Path(td) / "Cargo-ring-pre.lock"
            ring_pre.write_text(
                'version = 4\n[[package]]\nname = "ring"\nversion = "0.17.0-alpha.1"\n',
                encoding="utf-8",
            )
            ring_report = cbom_mod.build_cbom(ring_pre)
            self.assertFalse(ring_report["ok"], msg="ring 0.17.0-alpha.1 must fail CBOM check")
            self.assertEqual(ring_report["disallowed_count"], 1)

            # Mixed multi-wasmtime lockfile (48.0.12 + 52.0.1) must fail closed
            mixed_wt = Path(td) / "Cargo-mixed-wt.lock"
            mixed_wt.write_text(
                'version = 4\n'
                '[[package]]\nname = "wasmtime"\nversion = "48.0.12"\n'
                '[[package]]\nname = "wasmtime"\nversion = "52.0.1"\n',
                encoding="utf-8",
            )
            mixed_report = cbom_mod.build_cbom(mixed_wt)
            self.assertFalse(mixed_report["ok"], msg="Mixed wasmtime lockfile must fail CBOM check")
            self.assertEqual(mixed_report["disallowed_count"], 1)


if __name__ == "__main__":
    unittest.main()
