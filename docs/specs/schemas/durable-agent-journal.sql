-- ThaiCode C4 Durable AI Agent Journal Schema (`DR-V21-13`, `DR-SEC-C5-13`)
-- Target: SQLite 3.55.0 (minimum >= 3.51.3 with STRICT tables)
-- Security & Durability Invariants:
-- - `WAL`, `synchronous=FULL` (NEVER `OFF`), `foreign_keys=ON`, `busy_timeout=5000`
-- - 4 `STRICT` tables (`workflow_runs`, `execution_journal`, `taint_edges`, `approval_gates`)
-- - Append-only insert-only triggers on `execution_journal` and `taint_edges` (forbid UPDATE/DELETE)
-- - `payload_redacted` stored as `BLOB` (avoids SQLite JSON >64-bit integer float coercion)

PRAGMA journal_mode = WAL;
PRAGMA synchronous = FULL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS workflow_runs (
    run_id TEXT PRIMARY KEY,
    dsl_hash TEXT NOT NULL CHECK (length(dsl_hash) = 64),
    head_hash TEXT NOT NULL CHECK (length(head_hash) = 64),
    status TEXT NOT NULL CHECK (status IN ('RUNNING', 'SUSPENDED_HITL', 'COMPLETED', 'COMPENSATED', 'FAILED')),
    fuel_budget INTEGER NOT NULL CHECK (fuel_budget >= 0),
    fuel_used INTEGER NOT NULL DEFAULT 0 CHECK (fuel_used >= 0),
    cost_used_micro INTEGER NOT NULL DEFAULT 0 CHECK (cost_used_micro >= 0),
    created_at_ms INTEGER NOT NULL CHECK (created_at_ms >= 0),
    updated_at_ms INTEGER NOT NULL CHECK (updated_at_ms >= 0)
) STRICT;

CREATE TABLE IF NOT EXISTS execution_journal (
    run_id TEXT NOT NULL REFERENCES workflow_runs(run_id),
    seq_no INTEGER NOT NULL CHECK (seq_no >= 0),
    step_id TEXT NOT NULL,
    event_kind TEXT NOT NULL CHECK (event_kind IN (
        'RUN_START', 'LLM_INTENT', 'LLM_RESULT', 'MCP_CALL_INTENT', 'MCP_RESULT',
        'HITL_REQUEST', 'HITL_DECISION', 'COMPENSATE', 'RUN_END', 'MIGRATION_MARKER'
    )),
    idempotency_key TEXT NOT NULL UNIQUE,
    taint_label TEXT NOT NULL CHECK (taint_label IN ('TRUSTED', 'UNTRUSTED_DATA', 'SECRET_REDACTED')),
    payload_redacted BLOB NOT NULL,
    prev_hash TEXT NOT NULL CHECK (length(prev_hash) = 64),
    event_hash TEXT NOT NULL CHECK (length(event_hash) = 64),
    fuel_delta INTEGER NOT NULL DEFAULT 0 CHECK (fuel_delta >= 0),
    recorded_at_ms INTEGER NOT NULL CHECK (recorded_at_ms >= 0),
    PRIMARY KEY (run_id, seq_no)
) STRICT;

CREATE TABLE IF NOT EXISTS taint_edges (
    edge_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES workflow_runs(run_id),
    from_seq INTEGER NOT NULL CHECK (from_seq >= 0),
    to_seq INTEGER NOT NULL CHECK (to_seq >= 0),
    edge_kind TEXT NOT NULL CHECK (edge_kind IN ('DATA_FLOW', 'DEPENDS_ON', 'COMPENSATES')),
    taint_propagated TEXT NOT NULL CHECK (taint_propagated IN ('TRUSTED', 'UNTRUSTED_DATA', 'SECRET_REDACTED')),
    FOREIGN KEY (run_id, from_seq) REFERENCES execution_journal(run_id, seq_no),
    FOREIGN KEY (run_id, to_seq) REFERENCES execution_journal(run_id, seq_no)
) STRICT;

CREATE TABLE IF NOT EXISTS approval_gates (
    gate_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES workflow_runs(run_id),
    seq_no INTEGER NOT NULL CHECK (seq_no >= 0),
    actor_id TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL CHECK (length(payload_sha256) = 64),
    request_state_mac BLOB NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('PENDING', 'APPROVE', 'DECLINE', 'CANCEL', 'EXPIRED')),
    expires_at_ms INTEGER NOT NULL CHECK (expires_at_ms >= 0),
    decided_at_ms INTEGER,
    FOREIGN KEY (run_id, seq_no) REFERENCES execution_journal(run_id, seq_no)
) STRICT;

-- Append-only enforcement triggers (Tamper-Evident Journal — NEVER UPDATE/DELETE)
CREATE TRIGGER IF NOT EXISTS trg_execution_journal_no_update
BEFORE UPDATE ON execution_journal
BEGIN
    SELECT RAISE(ABORT, 'execution_journal is append-only (UPDATE forbidden)');
END;

CREATE TRIGGER IF NOT EXISTS trg_execution_journal_no_delete
BEFORE DELETE ON execution_journal
BEGIN
    SELECT RAISE(ABORT, 'execution_journal is append-only (DELETE forbidden)');
END;

CREATE TRIGGER IF NOT EXISTS trg_taint_edges_no_update
BEFORE UPDATE ON taint_edges
BEGIN
    SELECT RAISE(ABORT, 'taint_edges is append-only (UPDATE forbidden)');
END;

CREATE TRIGGER IF NOT EXISTS trg_taint_edges_no_delete
BEFORE DELETE ON taint_edges
BEGIN
    SELECT RAISE(ABORT, 'taint_edges is append-only (DELETE forbidden)');
END;
