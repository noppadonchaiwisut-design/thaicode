"""Tests for ThaiCode v1.1.0 M1: E508–E599 Taxonomy, Additive Fields, Capabilities & --allow-net."""

from __future__ import annotations

import io
import unittest

from thaicode.capabilities import NetPermissionPolicy, detect_host_capabilities
from thaicode.cli import main as cli_main
from thaicode.diagnostics import (
    EXIT_CODE_ERROR,
    EXIT_OK,
    EXIT_USAGE_ERROR,
    IMPORT_ERROR_TEMPLATES,
    LEX_ERROR_TEMPLATES,
    MAX_CAUSE_DEPTH,
    PARSE_ERROR_TEMPLATES,
    RESERVED_V11_BUFFER_CODES,
    RESOLVE_ERROR_TEMPLATES,
    RUNTIME_ERROR_TEMPLATES,
    STDLIB_ERROR_TEMPLATES,
    STDLIB_V11_ERROR_TEMPLATES,
    STDLIB_V11_META,
    make_cli_diagnostic,
    make_e5xx,
    sanitize_cause,
)
from thaicode.tokens import SourceSpan

_SPAN = SourceSpan(0, 1, 1, 1, 2, 1, 2)


class TestV110ErrorsAndCapabilities(unittest.TestCase):
    def test_e508_e599_taxonomy_counts_and_disjoint(self) -> None:
        v10_codes = (
            set(LEX_ERROR_TEMPLATES)
            | set(PARSE_ERROR_TEMPLATES)
            | set(RESOLVE_ERROR_TEMPLATES)
            | set(RUNTIME_ERROR_TEMPLATES)
            | set(IMPORT_ERROR_TEMPLATES)
            | set(STDLIB_ERROR_TEMPLATES)
        )
        v11_codes = set(STDLIB_V11_ERROR_TEMPLATES.keys())
        self.assertEqual(len(v11_codes), 46)
        self.assertEqual(v11_codes, set(STDLIB_V11_META.keys()))
        self.assertEqual(len(v11_codes & v10_codes), 0)
        self.assertEqual(len(v11_codes & RESERVED_V11_BUFFER_CODES), 0)
        # 92 total slots (E508..E599): 46 active + 46 reserved
        all_slots = {f"E{i}" for i in range(508, 600)}
        self.assertEqual(len(all_slots), 92)
        self.assertTrue(v11_codes.issubset(all_slots))
        self.assertEqual(len(all_slots - v11_codes), 46)

    def test_make_e5xx_exit_65_and_no_machine_applicable(self) -> None:
        err = make_e5xx(
            "E551",
            reason_th="database is locked",
            span=_SPAN,
            reason_key="sqlite_busy",
            upstream={"primary_code": "SQLITE_BUSY"},
        )
        self.assertEqual(err.exit_code, EXIT_CODE_ERROR)
        self.assertTrue(err.retryable)
        self.assertEqual(err.category, "database")
        self.assertEqual(err.reason_key, "sqlite_busy")
        self.assertEqual(err.applicability, "Unspecified")
        diag = err.to_cli_diagnostic("x")
        self.assertEqual(diag["reason_key"], "sqlite_busy")
        self.assertEqual(diag["upstream"]["primary_code"], "SQLITE_BUSY")
        self.assertIn("secondary_spans", diag)

        # Reserved buffer E508/E509 must be rejected
        with self.assertRaises(ValueError):
            make_e5xx("E508", reason_th="reserved", span=_SPAN)

        # E570 / E581 default to MaybeIncorrect (never MachineApplicable)
        e570 = make_e5xx("E570", reason_th="bad url", span=_SPAN)
        e581 = make_e5xx("E581", reason_th="no allow-net", span=_SPAN)
        self.assertEqual(e570.applicability, "MaybeIncorrect")
        self.assertEqual(e581.applicability, "MaybeIncorrect")

    def test_cause_depth_capped_at_4(self) -> None:
        nested = {"code": "L1", "cause": {"code": "L2", "cause": {"code": "L3", "cause": {"code": "L4", "cause": {"code": "L5"}}}}}
        clamped = sanitize_cause(nested)
        depth = 0
        cur = clamped
        while cur is not None:
            depth += 1
            cur = cur.get("cause")
        self.assertEqual(depth, MAX_CAUSE_DEPTH)

        diag = make_cli_diagnostic(code="E550", stage="stdlib", message="m", cause=nested)
        self.assertIsNotNone(diag["cause"])

    def test_net_permission_policy_default_deny_and_allowlist(self) -> None:
        deny = NetPermissionPolicy.deny_all()
        self.assertFalse(deny.can_client_connect("example.com", 443))
        self.assertFalse(deny.can_server_bind("127.0.0.1", 8080))

        pub = NetPermissionPolicy.allow_public()
        self.assertTrue(pub.can_client_connect("example.com", 443))
        self.assertFalse(pub.is_client_host_explicitly_allowed("127.0.0.1", 8080))
        self.assertTrue(pub.can_server_bind("127.0.0.1", 8080))
        self.assertFalse(pub.can_server_bind("0.0.0.0", 8080))

        allow = NetPermissionPolicy.from_allowlist_str("127.0.0.1:8080,api.example.com:443,[::1]:9000")
        self.assertTrue(allow.can_client_connect("127.0.0.1", 8080))
        self.assertFalse(allow.can_client_connect("127.0.0.1", 9999))
        self.assertTrue(allow.can_client_connect("api.example.com", 443))
        self.assertTrue(allow.can_client_connect("::1", 9000))
        self.assertTrue(allow.is_client_host_explicitly_allowed("127.0.0.1", 8080))

        # Wildcard allowlist must NOT bypass SSRF non-global IP checks
        wild = NetPermissionPolicy.from_allowlist_str("*:443")
        self.assertFalse(wild.is_client_host_explicitly_allowed("169.254.169.254", 443))

        for bad in ("", "  ", "http://bad/path", "127.0.0.1:99999", "host:abc"):
            with self.assertRaises(ValueError):
                NetPermissionPolicy.from_allowlist_str(bad)

    def test_cli_allow_net_parsing(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        rc = cli_main(
            ["run", "--allow-net", "-c", "แสดง(1)"],
            stdin=io.StringIO(""),
            stdout=out,
            stderr=err,
            environ={},
        )
        self.assertEqual(rc, EXIT_OK)
        self.assertEqual(out.getvalue().strip(), "1")

        # Invalid allowlist returns Exit 64
        out2, err2 = io.StringIO(), io.StringIO()
        rc2 = cli_main(
            ["run", "--allow-net=", "-c", "แสดง(1)"],
            stdin=io.StringIO(""),
            stdout=out2,
            stderr=err2,
            environ={},
        )
        self.assertEqual(rc2, EXIT_USAGE_ERROR)

        # Rejected on check/repl/version/doctor
        for argv in (
            ["check", "--allow-net", "-c", "แสดง(1)"],
            ["version", "--allow-net"],
            ["doctor", "--allow-net"],
            ["repl", "--allow-net"],
        ):
            o, e = io.StringIO(), io.StringIO()
            r = cli_main(argv, stdin=io.StringIO(""), stdout=o, stderr=e, environ={})
            self.assertEqual(r, EXIT_USAGE_ERROR)

    def test_host_capabilities_probe(self) -> None:
        caps = detect_host_capabilities()
        d = caps.to_dict()
        self.assertIn("sqlite3_available", d)
        self.assertIn("http_supported", d)
        self.assertIn("gil_enabled", d)


if __name__ == "__main__":
    unittest.main()
