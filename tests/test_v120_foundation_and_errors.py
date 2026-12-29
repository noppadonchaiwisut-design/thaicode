"""Tests for ThaiCode v1.2.0 M1: _compat.iter_graphemes, E600–E699 taxonomy, and CLI hooks."""

from __future__ import annotations

import io
import json
import unittest

from thaicode._compat import (
    HAS_NATIVE_ITER_GRAPHEMES,
    UCD_VERSION,
    iter_grapheme_spans,
    iter_graphemes,
)
from thaicode.cli import SUBCOMMANDS, main as cli_main
from thaicode.diagnostics import (
    EXIT_CODE_ERROR,
    EXIT_INTERNAL_ERROR,
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_OS_ERROR,
    EXIT_PANIC,
    EXIT_TIMEOUT,
    EXIT_USAGE_ERROR,
    IMPORT_ERROR_TEMPLATES,
    LEX_ERROR_TEMPLATES,
    PARSE_ERROR_TEMPLATES,
    RESERVED_STDLIB_ERROR_RANGE,
    RESERVED_V12_ERROR_RANGE,
    RESOLVE_ERROR_TEMPLATES,
    RUNTIME_ERROR_TEMPLATES,
    STDLIB_ERROR_TEMPLATES,
    STDLIB_V11_ERROR_TEMPLATES,
    V12_ERROR_META,
    V12_ERROR_TEMPLATES,
    default_doc_ref_for_code,
    make_e6xx,
)
from thaicode.tokens import SourceSpan

_SPAN = SourceSpan(0, 1, 1, 1, 2, 1, 2)
_VALID_EXIT_CODES = {
    EXIT_OK,
    EXIT_USAGE_ERROR,
    EXIT_CODE_ERROR,
    EXIT_IO_ERROR,
    EXIT_INTERNAL_ERROR,
    EXIT_OS_ERROR,
    EXIT_PANIC,
    EXIT_TIMEOUT,
}


class TestV120FoundationAndErrors(unittest.TestCase):
    def test_e600_e699_strictly_disjoint_from_e101_e599(self) -> None:
        self.assertEqual(RESERVED_STDLIB_ERROR_RANGE, (508, 599))
        self.assertEqual(RESERVED_V12_ERROR_RANGE, (600, 699))

        legacy_and_v11 = (
            set(LEX_ERROR_TEMPLATES)
            | set(PARSE_ERROR_TEMPLATES)
            | set(RESOLVE_ERROR_TEMPLATES)
            | set(RUNTIME_ERROR_TEMPLATES)
            | set(IMPORT_ERROR_TEMPLATES)
            | set(STDLIB_ERROR_TEMPLATES)
            | set(STDLIB_V11_ERROR_TEMPLATES)
            | {f"E{i}" for i in range(508, 600)}
        )
        v12_codes = set(V12_ERROR_TEMPLATES.keys())
        self.assertEqual(v12_codes, set(V12_ERROR_META.keys()))
        self.assertEqual(len(v12_codes & legacy_and_v11), 0)

        allowed_v12_slots = {f"E{i}" for i in range(600, 700)}
        self.assertTrue(v12_codes.issubset(allowed_v12_slots))
        self.assertGreaterEqual(len(v12_codes), 35)

        for code, meta in V12_ERROR_META.items():
            self.assertIn(meta["exit_code"], _VALID_EXIT_CODES)
            self.assertNotEqual(meta["applicability"], "MachineApplicable")
            self.assertEqual(default_doc_ref_for_code(code), f"docs/ai/errors.md#{code.lower()}")

    def test_make_e6xx_factory_safety_and_exit_mapping(self) -> None:
        e602 = make_e6xx("E602", reason_th="sha256 mismatch", span=_SPAN, applicability="MachineApplicable")
        self.assertEqual(e602.exit_code, EXIT_CODE_ERROR)
        # Never allows MachineApplicable on v1.2 tooling/security diagnostics
        self.assertEqual(e602.applicability, "Unspecified")

        e640 = make_e6xx("E640", reason_th="comment dropped", span=_SPAN)
        self.assertEqual(e640.exit_code, EXIT_INTERNAL_ERROR)

        e653 = make_e6xx("E653", reason_th="only active", span=_SPAN)
        self.assertEqual(e653.exit_code, EXIT_PANIC)

        with self.assertRaises(ValueError):
            make_e6xx("E540", reason_th="belongs to v1.1 resource", span=_SPAN)
        with self.assertRaises(ValueError):
            make_e6xx("E699", reason_th="reserved slot", span=_SPAN)

    def test_iter_graphemes_parity_native_and_fallback(self) -> None:
        self.assertTrue(UCD_VERSION)
        samples = [
            "",
            "น้ำ",
            "ก่ิ",
            "ก\u0e4d\u0e32",
            "ให้",
            "ประเทศไทย",
            "a\r\nb",
            "👨‍👩‍👧‍👦",
            "🇹🇭",
            "เเ",
            "กิ่",
            "ปุ่ม + ก่ำ",
        ]
        for s in samples:
            fb = list(iter_graphemes(s, _force_fallback=True))
            self.assertEqual("".join(fb), s)
            spans = list(iter_grapheme_spans(s, _force_fallback=True))
            self.assertEqual([s[a:b] for a, b in spans], fb)
            if HAS_NATIVE_ITER_GRAPHEMES:
                native = list(iter_graphemes(s, _force_fallback=False))
                self.assertEqual(native, fb, msg=f"Mismatch on {s!r}")

        # Specifically verify Thai SARA AM stays attached and decomposed splits
        self.assertEqual(list(iter_graphemes("น้ำ", _force_fallback=True)), ["น้ำ"])
        self.assertEqual(list(iter_graphemes("ก\u0e4d\u0e32", _force_fallback=True)), ["ก\u0e4d", "า"])
        self.assertEqual(list(iter_graphemes("ก่ิ", _force_fallback=True)), ["ก่ิ"])

    def test_v120_subcommands_registered_and_contract_exit_codes(self) -> None:
        for cmd in ("fmt", "test", "doctest"):
            self.assertIn(cmd, SUBCOMMANDS)
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            rc = cli_main(
                [cmd, "--json"],
                stdin=io.StringIO(""),
                stdout=out_buf,
                stderr=err_buf,
                environ={},
            )
            self.assertIn(rc, _VALID_EXIT_CODES)
            if out_buf.getvalue().strip():
                first_line = out_buf.getvalue().strip().splitlines()[0]
                payload = json.loads(first_line)
                self.assertIsInstance(payload, dict)


if __name__ == "__main__":
    unittest.main()
