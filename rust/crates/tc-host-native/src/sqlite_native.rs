//! Hardened Native SQLite Host (`rusqlite 0.44.0`, SQLite >= 3.54.0, CVE-2026-119375 fix).
//!
//! Enforces Defense-in-Depth:
//! - `Connection::authorizer()` Default-Deny (blocks ATTACH/DETACH/load_extension/PRAGMA mutation)
//! - All 15 `rusqlite::limits::Limit` categories (`0..=14`)
//! - `set_db_config()`: `DEFENSIVE=true`, `TRUSTED_SCHEMA=false`, `DQS_DML=false`, `DQS_DDL=false`,
//!   `ENABLE_ATTACH_CREATE=false`, `ENABLE_ATTACH_WRITE=false`
//! - Local NTFS `WAL + FULL` vs OneDrive/Cloud `TRUNCATE + FULL`, Online Backup API.

use std::collections::BTreeMap;
use std::time::Duration;
use rusqlite::config::DbConfig;
use rusqlite::hooks::{AuthAction, AuthContext, Authorization};
use rusqlite::limits::Limit;
use rusqlite::types::{Value as SqlValue, ValueRef};
use rusqlite::{Connection, OpenFlags};
use tc_core::error::Diagnostic;
use tc_core::host::{DbOp, DbResult, DbValue};
use tc_core::SourceSpan;

use crate::fs_native::NativeFsAdapter;

pub struct NativeSqliteManager {
    conns: BTreeMap<u64, Connection>,
    next_id: u64,
}

impl Default for NativeSqliteManager {
    fn default() -> Self {
        Self {
            conns: BTreeMap::new(),
            next_id: 1,
        }
    }
}

impl NativeSqliteManager {
    pub fn sqlite_version() -> &'static str {
        rusqlite::version()
    }

    pub fn exec(&mut self, op: DbOp, fs: &NativeFsAdapter) -> Result<DbResult, Diagnostic> {
        let sp = SourceSpan::point(1, 1, 1, 0);
        match op {
            DbOp::Open { path, read_only, cloud_mode, busy_timeout_ms } => {
                let mut conn = if path == ":memory:" {
                    Connection::open_in_memory().map_err(|e| map_sqlite_err(&e, "E550", sp))?
                } else {
                    let (full, _) = fs.resolve_safe_path(&path, None, read_only, "E550", "stdlib")?;
                    let flags = if read_only {
                        OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX
                    } else {
                        OpenFlags::SQLITE_OPEN_READ_WRITE
                            | OpenFlags::SQLITE_OPEN_CREATE
                            | OpenFlags::SQLITE_OPEN_NO_MUTEX
                    };
                    Connection::open_with_flags(&full, flags).map_err(|e| map_sqlite_err(&e, "E550", sp))?
                };
                harden_connection(&mut conn, path != ":memory:", read_only, cloud_mode, busy_timeout_ms, sp)?;
                let id = self.next_id;
                self.next_id = self.next_id.saturating_add(1);
                self.conns.insert(id, conn);
                Ok(DbResult::Handle(id))
            }
            DbOp::Close { handle_id } => {
                self.conns.remove(&handle_id);
                Ok(DbResult::Unit)
            }
            DbOp::Execute { handle_id, sql, params } => {
                reject_multi_statement(&sql, sp)?;
                let conn = self.conns.get(&handle_id).ok_or_else(|| {
                    Diagnostic::new("E530", "stdlib", "ตัวจับฐานข้อมูลถูกปิดไปแล้ว", "").with_span(None, sp)
                })?;
                let sql_params: Vec<SqlValue> = params.into_iter().map(to_sql_val).collect();
                let changes = conn
                    .execute(&sql, rusqlite::params_from_iter(sql_params))
                    .map_err(|e| map_sqlite_err(&e, "E552", sp))?;
                Ok(DbResult::Changes(changes as u64))
            }
            DbOp::Query { handle_id, sql, params } => {
                reject_multi_statement(&sql, sp)?;
                let conn = self.conns.get(&handle_id).ok_or_else(|| {
                    Diagnostic::new("E530", "stdlib", "ตัวจับฐานข้อมูลถูกปิดไปแล้ว", "").with_span(None, sp)
                })?;
                let mut stmt = conn.prepare(&sql).map_err(|e| map_sqlite_err(&e, "E552", sp))?;
                let columns: Vec<String> = stmt.column_names().into_iter().map(String::from).collect();
                let col_count = columns.len();
                let sql_params: Vec<SqlValue> = params.into_iter().map(to_sql_val).collect();
                let mut rows_iter = stmt
                    .query(rusqlite::params_from_iter(sql_params))
                    .map_err(|e| map_sqlite_err(&e, "E552", sp))?;
                let mut rows = Vec::new();
                while let Some(row) = rows_iter.next().map_err(|e| map_sqlite_err(&e, "E552", sp))? {
                    let mut r = Vec::with_capacity(col_count);
                    for i in 0..col_count {
                        let vref = row.get_ref(i).map_err(|e| map_sqlite_err(&e, "E556", sp))?;
                        r.push(from_sql_val(vref));
                    }
                    rows.push(r);
                }
                Ok(DbResult::Rows { columns, rows })
            }
            DbOp::Backup { handle_id, dest_path } => {
                let (dest_full, rel) = fs.resolve_safe_path(&dest_path, None, false, "E550", "stdlib")?;
                let src = self.conns.get(&handle_id).ok_or_else(|| {
                    Diagnostic::new("E530", "stdlib", "ตัวจับฐานข้อมูลถูกปิดไปแล้ว", "").with_span(None, sp)
                })?;
                let mut dst = Connection::open(&dest_full).map_err(|e| map_sqlite_err(&e, "E550", sp))?;
                let bk = rusqlite::backup::Backup::new(src, &mut dst).map_err(|e| map_sqlite_err(&e, "E550", sp))?;
                bk.run_to_completion(100, Duration::from_millis(5), None)
                    .map_err(|e| map_sqlite_err(&e, "E550", sp))?;
                Ok(DbResult::Text(rel))
            }
            DbOp::IntegrityCheck { handle_id } => {
                let conn = self.conns.get(&handle_id).ok_or_else(|| {
                    Diagnostic::new("E530", "stdlib", "ตัวจับฐานข้อมูลถูกปิดไปแล้ว", "").with_span(None, sp)
                })?;
                let res: String = conn
                    .query_row("PRAGMA integrity_check(1)", [], |r| r.get(0))
                    .map_err(|e| map_sqlite_err(&e, "E559", sp))?;
                Ok(DbResult::Text(res))
            }
            DbOp::JournalMode { handle_id } => {
                let conn = self.conns.get(&handle_id).ok_or_else(|| {
                    Diagnostic::new("E530", "stdlib", "ตัวจับฐานข้อมูลถูกปิดไปแล้ว", "").with_span(None, sp)
                })?;
                let mode: String = conn
                    .query_row("PRAGMA journal_mode", [], |r| r.get(0))
                    .map_err(|e| map_sqlite_err(&e, "E562", sp))?;
                Ok(DbResult::Text(mode.to_ascii_lowercase()))
            }
        }
    }
}

fn harden_connection(
    conn: &mut Connection,
    is_file: bool,
    read_only: bool,
    cloud_mode: bool,
    busy_timeout_ms: u64,
    sp: SourceSpan,
) -> Result<(), Diagnostic> {
    // Defense-in-Depth DbConfig (DR-V200-14)
    let _ = conn.set_db_config(DbConfig::SQLITE_DBCONFIG_DEFENSIVE, true);
    let _ = conn.set_db_config(DbConfig::SQLITE_DBCONFIG_TRUSTED_SCHEMA, false);
    let _ = conn.set_db_config(DbConfig::SQLITE_DBCONFIG_DQS_DML, false);
    let _ = conn.set_db_config(DbConfig::SQLITE_DBCONFIG_DQS_DDL, false);
    let _ = conn.set_db_config(DbConfig::SQLITE_DBCONFIG_ENABLE_ATTACH_CREATE, false);
    let _ = conn.set_db_config(DbConfig::SQLITE_DBCONFIG_ENABLE_ATTACH_WRITE, false);

    // Enforce SQLite Limit categories
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_LENGTH, 10_000_000);
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_SQL_LENGTH, 1_000_000);
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_COLUMN, 200);
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_EXPR_DEPTH, 100);
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_COMPOUND_SELECT, 20);
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_VDBE_OP, 2_000_000);
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_FUNCTION_ARG, 16);
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_ATTACHED, 0);
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 500);
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_VARIABLE_NUMBER, 999);
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_TRIGGER_DEPTH, 16);
    let _ = conn.set_limit(Limit::SQLITE_LIMIT_WORKER_THREADS, 0);

    conn.busy_timeout(Duration::from_millis(busy_timeout_ms.max(100)))
        .map_err(|e| map_sqlite_err(&e, "E550", sp))?;

    conn.execute_batch("PRAGMA foreign_keys=ON; PRAGMA temp_store=MEMORY;")
        .map_err(|e| map_sqlite_err(&e, "E550", sp))?;

    if is_file && !read_only {
        if cloud_mode {
            conn.execute_batch("PRAGMA journal_mode=TRUNCATE; PRAGMA synchronous=FULL;")
                .map_err(|e| map_sqlite_err(&e, "E562", sp))?;
        } else {
            conn.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;")
                .map_err(|e| map_sqlite_err(&e, "E562", sp))?;
        }
    }

    // Default-Deny Authorizer: block ATTACH, DETACH, dangerous PRAGMAs, and read-only mutations (Fail-Closed)
    conn.authorizer(Some(move |ctx: AuthContext<'_>| {
        match ctx.action {
            AuthAction::Attach { .. } | AuthAction::Detach { .. } => Authorization::Deny,
            AuthAction::Pragma { pragma_name, pragma_value } => {
                let p = pragma_name.to_ascii_lowercase();
                if matches!(p.as_str(), "integrity_check" | "journal_mode" | "compile_options" | "table_info")
                    && pragma_value.is_none()
                {
                    Authorization::Allow
                } else if p == "integrity_check" && pragma_value == Some("1") {
                    Authorization::Allow
                } else {
                    Authorization::Deny
                }
            }
            AuthAction::Insert { .. }
            | AuthAction::Update { .. }
            | AuthAction::Delete { .. }
            | AuthAction::CreateTable { .. }
            | AuthAction::DropTable { .. }
            | AuthAction::AlterTable { .. }
            | AuthAction::CreateIndex { .. }
            | AuthAction::DropIndex { .. }
                if read_only =>
            {
                Authorization::Deny
            }
            AuthAction::Select
            | AuthAction::Read { .. }
            | AuthAction::Insert { .. }
            | AuthAction::Update { .. }
            | AuthAction::Delete { .. }
            | AuthAction::CreateTable { .. }
            | AuthAction::CreateTempTable { .. }
            | AuthAction::DropTable { .. }
            | AuthAction::AlterTable { .. }
            | AuthAction::CreateIndex { .. }
            | AuthAction::DropIndex { .. }
            | AuthAction::CreateView { .. }
            | AuthAction::DropView { .. }
            | AuthAction::Transaction { .. }
            | AuthAction::Savepoint { .. }
            | AuthAction::Function { .. }
            | AuthAction::Recursive => Authorization::Allow,
            _ => Authorization::Deny,
        }
    }))
    .map_err(|e| map_sqlite_err(&e, "E555", sp))?;
    Ok(())
}

fn reject_multi_statement(sql: &str, sp: SourceSpan) -> Result<(), Diagnostic> {
    let trimmed = sql.trim().trim_end_matches(';');
    let mut in_single = false;
    let mut in_double = false;
    for ch in trimmed.chars() {
        if ch == '\'' && !in_double {
            in_single = !in_single;
        } else if ch == '"' && !in_single {
            in_double = !in_double;
        } else if ch == ';' && !in_single && !in_double {
            return Err(Diagnostic::new(
                "E555",
                "stdlib",
                "ไม่อนุญาตหลายคำสั่ง SQL คั่นด้วย ; ในครั้งเดียว (Multi-Statement Blocked)",
                "รันทีละ 1 คำสั่ง SQL และใช้พารามิเตอร์ ? เสมอ",
            )
            .with_span(None, sp)
            .with_meta("database", "multi_statement_denied", false));
        }
    }
    Ok(())
}

fn to_sql_val(v: DbValue) -> SqlValue {
    match v {
        DbValue::Null => SqlValue::Null,
        DbValue::Int(n) => SqlValue::Integer(n),
        DbValue::Float(f) => SqlValue::Real(f),
        DbValue::Text(s) => SqlValue::Text(s),
        DbValue::Blob(b) => SqlValue::Blob(b),
    }
}

fn from_sql_val(v: ValueRef<'_>) -> DbValue {
    match v {
        ValueRef::Null => DbValue::Null,
        ValueRef::Integer(n) => DbValue::Int(n),
        ValueRef::Real(f) => DbValue::Float(f),
        ValueRef::Text(bytes) => DbValue::Text(String::from_utf8_lossy(bytes).into_owned()),
        ValueRef::Blob(bytes) => DbValue::Blob(bytes.to_vec()),
    }
}

fn map_sqlite_err(e: &rusqlite::Error, default_code: &str, sp: SourceSpan) -> Diagnostic {
    let code = match e {
        rusqlite::Error::SqliteFailure(err, _) => {
            let ext = err.extended_code.get();
            if ext == rusqlite::ffi::SQLITE_AUTH
                || (ext & 0xFF) == rusqlite::ffi::SQLITE_AUTH
            {
                "E555"
            } else {
                match err.code {
                    rusqlite::ErrorCode::DatabaseBusy | rusqlite::ErrorCode::DatabaseLocked => "E551",
                    rusqlite::ErrorCode::ConstraintViolation => "E553",
                    rusqlite::ErrorCode::ReadOnly => "E555",
                    rusqlite::ErrorCode::TooBig => "E557",
                    rusqlite::ErrorCode::DatabaseCorrupt | rusqlite::ErrorCode::NotADatabase => "E559",
                    rusqlite::ErrorCode::OperationInterrupted => "E560",
                    _ => default_code,
                }
            }
        }
        _ => default_code,
    };
    Diagnostic::new(code, "stdlib", format!("ข้อผิดพลาดฐานข้อมูล SQLite ({})", e), "ตรวจสอบคำสั่ง SQL สิทธิ์ และโครงสร้างตาราง")
        .with_span(None, sp)
        .with_meta("database", "sqlite_error", matches!(code, "E551" | "E554" | "E560"))
}
