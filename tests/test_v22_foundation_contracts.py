"""M7 Verification Suite: v2.2 Foundation Contracts (WIT Crypto/Plugin, RFC Specs, JSON Schemas, SQLite STRICT)."""

from __future__ import annotations

import json
import sqlite3
import unittest
from pathlib import Path

from thaicode.tokens import KEYWORDS

REPO_ROOT = Path(__file__).resolve().parents[1]
WIT_DIR = REPO_ROOT / "rust" / "wit"
SPECS_DIR = REPO_ROOT / "docs" / "specs"
SCHEMAS_DIR = SPECS_DIR / "schemas"


class TestM7WitAndZeroNewKeywords(unittest.TestCase):
    def test_zero_new_keywords_preserved_at_21(self) -> None:
        self.assertEqual(len(KEYWORDS), 21)

    def test_wit_contracts_present_and_hardened(self) -> None:
        plugin_wit = (WIT_DIR / "thaicode-plugin.wit").read_text(encoding="utf-8")
        self.assertIn("package thaicode:plugin@2.0.0;", plugin_wit)

        crypto_wit = (WIT_DIR / "thaicode-crypto.wit").read_text(encoding="utf-8")
        self.assertIn("package thaicode:crypto@0.1.0;", crypto_wit)
        self.assertNotIn("import wasi:crypto", crypto_wit)
        self.assertIn("verify-strict:", crypto_wit)
        self.assertIn("max-aad-bytes:", crypto_wit)
        self.assertIn("sealed-envelope", crypto_wit)
        self.assertIn("hybrid-kem-x25519-mlkem768", crypto_wit)
        self.assertIn("hybrid-kem-xwing", crypto_wit)
        self.assertIn("sig-ml-dsa-65", crypto_wit)
        self.assertIn("sig-slh-dsa-sha2-128s", crypto_wit)
        # Ensure AEAD seal/open NEVER accept a caller-supplied nonce parameter
        seal_idx = crypto_wit.index("seal: func(")
        open_idx = crypto_wit.index("open: func(")
        seal_sig = crypto_wit[seal_idx:open_idx]
        self.assertNotIn("nonce:", seal_sig)


class TestM7FrozenRfcsAndSchemas(unittest.TestCase):
    def test_three_frozen_rfcs_exist_with_mandatory_invariants(self) -> None:
        rfc_b1 = (SPECS_DIR / "03-rfc-optional-typing-v2.2.md").read_text(encoding="utf-8")
        self.assertIn("Non-Nullable", rfc_b1)
        self.assertIn("Bidirectional", rfc_b1)
        self.assertIn("Deep / Guarded Proxies", rfc_b1)

        rfc_c1 = (SPECS_DIR / "03-rfc-dbc-and-smt-v2.2.md").read_text(encoding="utf-8")
        self.assertIn("Tier 0", rfc_c1)
        self.assertIn("SMT-LIB v2.7", rfc_c1)
        self.assertIn("Concrete Native Witness", rfc_c1)
        self.assertIn("Fixed-Scale Decimal", rfc_c1)
        self.assertIn("AI Spec AST Hash Lock", rfc_c1)

        rfc_c24 = (SPECS_DIR / "03-rfc-thai-rules-and-agent-dsl-v2.2.md").read_text(encoding="utf-8")
        self.assertIn("Round05Up", rfc_c24)
        self.assertIn("thaicode-jcs-v1", rfc_c24)
        self.assertIn("DR-SEC-C5-14", rfc_c24)
        self.assertIn("synchronous=FULL", rfc_c24)

    def test_json_schemas_are_valid_draft_2020_12(self) -> None:
        rule_schema = json.loads(
            (SCHEMAS_DIR / "effective-date-rule-table.schema.json").read_text(encoding="utf-8")
        )
        self.assertEqual(rule_schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(rule_schema["additionalProperties"], False)
        self.assertEqual(rule_schema["properties"]["default_on_expired"]["const"], "halt_rule_expired")
        self.assertIn("Round05Up", rule_schema["properties"]["rounding_mode"]["enum"])
        self.assertEqual(
            rule_schema["properties"]["rounding_scope"]["enum"],
            ["line_item", "invoice_total"],
        )

        jcs_schema = json.loads(
            (SCHEMAS_DIR / "jcs-audit-receipt.schema.json").read_text(encoding="utf-8")
        )
        self.assertEqual(jcs_schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(jcs_schema["properties"]["canon_version"]["const"], "thaicode-jcs-v1")
        amt_props = jcs_schema["properties"]["amounts"]["additionalProperties"]
        self.assertEqual(amt_props["required"], ["v", "unit", "scale"])
        self.assertEqual(amt_props["properties"]["v"]["type"], "string")
        self.assertEqual(jcs_schema["properties"]["signals"]["required"], ["inexact", "rounded"])

    def test_durable_agent_journal_sql_executes_strict_tables_and_append_only_triggers(self) -> None:
        sql = (SCHEMAS_DIR / "durable-agent-journal.sql").read_text(encoding="utf-8")
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(sql)
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            }
            self.assertEqual(
                tables,
                {"workflow_runs", "execution_journal", "taint_edges", "approval_gates"},
            )
            h0 = "0" * 64
            h1 = "a" * 64
            conn.execute(
                "INSERT INTO workflow_runs (run_id, dsl_hash, head_hash, status, fuel_budget, created_at_ms, updated_at_ms) "
                "VALUES (?, ?, ?, 'RUNNING', 10000, 100, 100)",
                ("run-1", h1, h0),
            )
            conn.execute(
                "INSERT INTO execution_journal (run_id, seq_no, step_id, event_kind, idempotency_key, taint_label, "
                "payload_redacted, prev_hash, event_hash, fuel_delta, recorded_at_ms) "
                "VALUES (?, 0, 'step-0', 'RUN_START', 'idem-0', 'TRUSTED', ?, ?, ?, 0, 100)",
                ("run-1", b'{"ok":true}', h0, h1),
            )
            # STRICT table must reject non-BLOB payload_redacted
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO execution_journal (run_id, seq_no, step_id, event_kind, idempotency_key, taint_label, "
                    "payload_redacted, prev_hash, event_hash, fuel_delta, recorded_at_ms) "
                    "VALUES (?, 1, 'step-1', 'MCP_RESULT', 'idem-1', 'UNTRUSTED_DATA', 'not-a-blob', ?, ?, 5, 101)",
                    ("run-1", h1, h1),
                )
            # Append-only trigger must forbid UPDATE and DELETE on execution_journal
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE execution_journal SET step_id = 'tampered' WHERE seq_no = 0")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM execution_journal WHERE seq_no = 0")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
