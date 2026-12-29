//! Sandboxed WebAssembly Host (`MEMFS`, Module Loader, Chunked UTF-8 Stdout,
//! and Deterministic In-Memory SQL Engine for `tc-wasm`).
//!
//! Zero `std::fs`, zero network I/O (`E581`), zero `unsafe_code`.

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::{String, ToString};
use alloc::vec;
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::host::{
    DbOp, DbResult, DbValue, FsOp, FsResult, HostEnv, HttpRequestData, HttpResponseData,
    InterruptReason, LoadedModuleSource,
};
use tc_core::SourceSpan;

const MAX_STDOUT_CHARS: usize = 512 * 1024;
const STDOUT_CHUNK_BYTES: usize = 4096;

#[derive(Debug, Clone)]
struct MemTable {
    columns: Vec<String>,
    rows: Vec<Vec<DbValue>>,
}

#[derive(Debug, Clone)]
struct MemDb {
    read_only: bool,
    journal_mode: String,
    tables: BTreeMap<String, MemTable>,
    tx_snapshot: Option<BTreeMap<String, MemTable>>,
}

pub struct WasmHost {
    pub files: BTreeMap<String, Vec<u8>>,
    pub stdout_chunks: Vec<String>,
    pub stderr_buf: String,
    pub stdout_chars: usize,
    pub fixed_unix_ms: i64,
    dbs: BTreeMap<u64, MemDb>,
    next_db_id: u64,
}

impl WasmHost {
    pub fn new(initial_files: BTreeMap<String, Vec<u8>>, fixed_unix_ms: i64) -> Self {
        let mut norm_files = BTreeMap::new();
        for (k, v) in initial_files {
            let norm = normalize_rel_path(&k).unwrap_or(k);
            norm_files.insert(norm, v);
        }
        Self {
            files: norm_files,
            stdout_chunks: Vec::new(),
            stderr_buf: String::new(),
            stdout_chars: 0,
            fixed_unix_ms,
            dbs: BTreeMap::new(),
            next_db_id: 1,
        }
    }

    pub fn captured_stdout(&self) -> String {
        let total: usize = self.stdout_chunks.iter().map(|c| c.len()).sum();
        let mut out = String::with_capacity(total);
        for c in &self.stdout_chunks {
            out.push_str(c);
        }
        out
    }

    pub fn workspace_file_list(&self) -> Vec<(String, usize)> {
        self.files.iter().map(|(k, v)| (k.clone(), v.len())).collect()
    }
}

fn normalize_rel_path(raw: &str) -> Result<String, &'static str> {
    if raw.is_empty() || raw.contains('\0') {
        return Err("เส้นทางไฟล์ว่างเปล่าหรือมี NUL");
    }
    if raw.starts_with('/') || raw.starts_with('\\') || (raw.len() >= 2 && raw.as_bytes()[1] == b':') {
        return Err("ไม่อนุญาตพาธสัมบูรณ์ (Absolute Path) ในแซนด์บ็อกซ์ WASM");
    }
    let mut parts: Vec<String> = Vec::new();
    for seg in raw.replace('\\', "/").split('/') {
        if seg.is_empty() || seg == "." {
            continue;
        }
        if seg == ".." {
            if parts.is_empty() {
                return Err("ไม่อนุญาตให้เข้าถึงไฟล์นอกโฟลเดอร์แซนด์บ็อกซ์ (Path Traversal)");
            }
            parts.pop();
            continue;
        }
        let nfc = tc_unicode::normalize_nfc(seg);
        let stem = nfc.split('.').next().unwrap_or("").to_ascii_uppercase();
        if matches!(
            stem.as_str(),
            "CON" | "PRN" | "AUX" | "NUL"
                | "COM1" | "COM2" | "COM3" | "COM4" | "COM5" | "COM6" | "COM7" | "COM8" | "COM9"
                | "LPT1" | "LPT2" | "LPT3" | "LPT4" | "LPT5" | "LPT6" | "LPT7" | "LPT8" | "LPT9"
        ) {
            return Err("ชื่อไฟล์ตรงกับชื่ออุปกรณ์สงวนของระบบ");
        }
        parts.push(nfc);
    }
    if parts.is_empty() {
        return Err("เส้นทางไฟล์ไม่ระบุชื่อไฟล์");
    }
    Ok(parts.join("/"))
}

fn is_win_reserved_name(seg: &str) -> bool {
    let stem = seg.split('.').next().unwrap_or("").to_ascii_uppercase();
    matches!(
        stem.as_str(),
        "CON" | "PRN" | "AUX" | "NUL"
            | "COM1" | "COM2" | "COM3" | "COM4" | "COM5" | "COM6" | "COM7" | "COM8" | "COM9"
            | "LPT1" | "LPT2" | "LPT3" | "LPT4" | "LPT5" | "LPT6" | "LPT7" | "LPT8" | "LPT9"
    )
}

fn resolve_module_rel(specifier: &str, from_file: Option<&str>) -> Result<String, (&'static str, &'static str)> {
    if specifier.contains('\0') || specifier.starts_with('/') || specifier.starts_with('\\') || (specifier.len() >= 2 && specifier.as_bytes()[1] == b':') {
        return Err(("E402", "ไม่อนุญาตพาธสัมบูรณ์หรือ NUL ในการนำเข้าโมดูล"));
    }
    let norm_spec = specifier.replace('\\', "/");
    let last_seg = norm_spec.rsplit('/').next().unwrap_or("");
    if let Some((_, ext)) = last_seg.rsplit_once('.') {
        if !ext.eq_ignore_ascii_case("thc") {
            return Err(("E406", "ไฟล์โมดูลต้องมีนามสกุล .thc เท่านั้น"));
        }
    }
    let with_ext = if last_seg.contains('.') {
        norm_spec
    } else {
        format!("{}.thc", norm_spec)
    };
    let mut base_parts: Vec<String> = Vec::new();
    if let Some(ff) = from_file {
        let norm_ff = ff.replace('\\', "/");
        if let Some((parent, _)) = norm_ff.rsplit_once('/') {
            for seg in parent.split('/') {
                if !seg.is_empty() && seg != "." {
                    base_parts.push(tc_unicode::normalize_nfc(seg));
                }
            }
        }
    }
    for seg in with_ext.split('/') {
        if seg.is_empty() || seg == "." {
            continue;
        }
        if seg == ".." {
            if base_parts.is_empty() {
                return Err(("E402", "ไม่อนุญาตให้นำเข้าโมดูลนอกโฟลเดอร์โครงการ (Escape Root)"));
            }
            base_parts.pop();
            continue;
        }
        let nfc = tc_unicode::normalize_nfc(seg);
        if is_win_reserved_name(&nfc) {
            return Err(("E402", "ชื่อไฟล์โมดูลตรงกับชื่ออุปกรณ์สงวนของระบบปฏิบัติการ (CON/NUL/PRN)"));
        }
        base_parts.push(nfc);
    }
    if base_parts.is_empty() {
        return Err(("E402", "ชื่อโมดูลไม่ถูกต้อง"));
    }
    Ok(base_parts.join("/"))
}

impl HostEnv for WasmHost {
    fn write_stdout(&mut self, text: &str) -> Result<(), Diagnostic> {
        let chars_len = text.chars().count();
        if self.stdout_chars.saturating_add(chars_len) > MAX_STDOUT_CHARS {
            return Err(Diagnostic::new(
                "E302",
                "runtime",
                "ปริมาณข้อความ stdout เกินขีดจำกัดความปลอดภัยของแซนด์บ็อกซ์ WASM",
                "ลดจำนวนการแสดงผลในลูป",
            )
            .with_span(None, SourceSpan::point(1, 1, 1, 0)));
        }
        self.stdout_chars = self.stdout_chars.saturating_add(chars_len);

        // Chunk strictly on UTF-8 char boundaries (zero U+FFFD corruption across 3-byte Thai / 4-byte Emoji!)
        let mut rest = text;
        while !rest.is_empty() {
            if rest.len() <= STDOUT_CHUNK_BYTES {
                self.stdout_chunks.push(String::from(rest));
                break;
            }
            let mut split_at = STDOUT_CHUNK_BYTES;
            while split_at > 0 && !rest.is_char_boundary(split_at) {
                split_at = split_at.saturating_sub(1);
            }
            if split_at == 0 {
                // Single char wider than threshold (impossible for 4096, safe fallback)
                if let Some(ch) = rest.chars().next() {
                    split_at = ch.len_utf8();
                } else {
                    break;
                }
            }
            self.stdout_chunks.push(String::from(&rest[..split_at]));
            rest = &rest[split_at..];
        }
        Ok(())
    }

    fn write_stderr(&mut self, text: &str) -> Result<(), Diagnostic> {
        self.stderr_buf.push_str(text);
        Ok(())
    }

    fn monotonic_seconds(&self) -> f64 {
        0.0
    }

    fn now_unix_millis(&self) -> i64 {
        if self.fixed_unix_ms != 0 {
            self.fixed_unix_ms
        } else {
            1_798_347_600_000 // Deterministic fallback 2026-12-27T12:00:00+07:00
        }
    }

    fn load_module(
        &mut self,
        specifier: &str,
        from_file: Option<&str>,
    ) -> Result<LoadedModuleSource, Diagnostic> {
        let sp = SourceSpan::point(1, 1, 1, 0);
        let rel = resolve_module_rel(specifier, from_file).map_err(|(code, msg)| {
            Diagnostic::new(code, "import", msg, "ใช้พาธสัมพัทธ์ .thc ภายในโฟลเดอร์โครงการเท่านั้น")
                .with_span(from_file.map(String::from), sp)
        })?;
        // Lookup exact NFC match first, then case-insensitive ASCII fallback
        let found_key = if self.files.contains_key(&rel) {
            Some(rel.clone())
        } else {
            let low = rel.to_ascii_lowercase();
            self.files
                .keys()
                .find(|k| k.to_ascii_lowercase() == low)
                .cloned()
        };
        let Some(key) = found_key else {
            return Err(Diagnostic::new(
                "E401",
                "import",
                format!("ไม่พบไฟล์โมดูล \"{}\" ในแซนด์บ็อกซ์ WASM", specifier),
                "ตรวจสอบชื่อไฟล์โมดูลและการสะกด .thc",
            )
            .with_span(from_file.map(String::from), sp));
        };
        let bytes = self.files.get(&key).cloned().unwrap_or_default();
        Ok(LoadedModuleSource {
            canonical_key: key.to_ascii_lowercase(),
            display_path: key,
            raw_bytes: bytes,
        })
    }

    fn fs_exec(&mut self, op: FsOp) -> Result<FsResult, Diagnostic> {
        let sp = SourceSpan::point(1, 1, 1, 0);
        match op {
            FsOp::CheckSafePath { path, base_dir, must_exist } => {
                let joined = match base_dir {
                    Some(b) if !b.trim().is_empty() && b.trim() != "." => format!("{}/{}", b, path),
                    _ => path,
                };
                let rel = normalize_rel_path(&joined)
                    .map_err(|m| Diagnostic::new("E501", "stdlib", m, "").with_span(None, sp))?;
                if must_exist && !self.files.contains_key(&rel) {
                    return Err(Diagnostic::new("E502", "stdlib", format!("ไม่พบไฟล์ \"{}\"", rel), "")
                        .with_span(None, sp));
                }
                Ok(FsResult::Text(rel))
            }
            FsOp::ReadText { path, strip_bom } => {
                let rel = normalize_rel_path(&path)
                    .map_err(|m| Diagnostic::new("E501", "stdlib", m, "").with_span(None, sp))?;
                let bytes = self.files.get(&rel).ok_or_else(|| {
                    Diagnostic::new("E502", "stdlib", format!("ไม่พบไฟล์ \"{}\"", rel), "")
                        .with_span(None, sp)
                })?;
                if bytes.len() > 10 * 1024 * 1024 {
                    return Err(Diagnostic::new("E504", "stdlib", "ขนาดไฟล์เกินขีดจำกัดสูงสุด", "")
                        .with_span(None, sp));
                }
                let text = core::str::from_utf8(bytes)
                    .map_err(|_| Diagnostic::new("E503", "stdlib", "ไฟล์ไม่ใช่ UTF-8 ที่ถูกต้อง", "").with_span(None, sp))?;
                let out = if strip_bom {
                    text.strip_prefix('\u{FEFF}').unwrap_or(text)
                } else {
                    text
                };
                Ok(FsResult::Text(String::from(out)))
            }
            FsOp::WriteText { path, content, overwrite, .. } => {
                let rel = normalize_rel_path(&path)
                    .map_err(|m| Diagnostic::new("E501", "stdlib", m, "").with_span(None, sp))?;
                if !overwrite && self.files.contains_key(&rel) {
                    return Err(Diagnostic::new("E502", "stdlib", format!("ไฟล์ \"{}\" มีอยู่แล้ว (ระบุ เขียนทับ: จริง)", rel), "")
                        .with_span(None, sp));
                }
                self.files.insert(rel.clone(), content.into_bytes());
                Ok(FsResult::Text(rel))
            }
            FsOp::AppendText { path, content, create_if_missing } => {
                let rel = normalize_rel_path(&path)
                    .map_err(|m| Diagnostic::new("E501", "stdlib", m, "").with_span(None, sp))?;
                if !create_if_missing && !self.files.contains_key(&rel) {
                    return Err(Diagnostic::new("E502", "stdlib", format!("ไม่พบไฟล์ \"{}\"", rel), "")
                        .with_span(None, sp));
                }
                let entry = self.files.entry(rel.clone()).or_default();
                entry.extend_from_slice(content.as_bytes());
                Ok(FsResult::Text(rel))
            }
            FsOp::Exists { path } => {
                let rel = normalize_rel_path(&path)
                    .map_err(|m| Diagnostic::new("E501", "stdlib", m, "").with_span(None, sp))?;
                Ok(FsResult::Bool(self.files.contains_key(&rel)))
            }
        }
    }

    fn db_exec(&mut self, op: DbOp) -> Result<DbResult, Diagnostic> {
        let sp = SourceSpan::point(1, 1, 1, 0);
        match op {
            DbOp::Open { path, read_only, cloud_mode, .. } => {
                if path != ":memory:" {
                    let _ = normalize_rel_path(&path)
                        .map_err(|m| Diagnostic::new("E550", "stdlib", m, "").with_span(None, sp))?;
                }
                let id = self.next_db_id;
                self.next_db_id = self.next_db_id.saturating_add(1);
                let journal_mode = if path == ":memory:" {
                    String::from("memory")
                } else if cloud_mode {
                    String::from("truncate")
                } else {
                    String::from("wal")
                };
                self.dbs.insert(
                    id,
                    MemDb {
                        read_only,
                        journal_mode,
                        tables: BTreeMap::new(),
                        tx_snapshot: None,
                    },
                );
                Ok(DbResult::Handle(id))
            }
            DbOp::Close { handle_id } => {
                self.dbs.remove(&handle_id);
                Ok(DbResult::Unit)
            }
            DbOp::Execute { handle_id, sql, params } => {
                reject_unsafe_sql(&sql, sp)?;
                let db = self.dbs.get_mut(&handle_id).ok_or_else(|| {
                    Diagnostic::new("E530", "stdlib", "ตัวจับฐานข้อมูลถูกปิดไปแล้ว", "").with_span(None, sp)
                })?;
                exec_mem_sql(db, &sql, &params, sp)
            }
            DbOp::Query { handle_id, sql, params } => {
                reject_unsafe_sql(&sql, sp)?;
                let db = self.dbs.get(&handle_id).ok_or_else(|| {
                    Diagnostic::new("E530", "stdlib", "ตัวจับฐานข้อมูลถูกปิดไปแล้ว", "").with_span(None, sp)
                })?;
                query_mem_sql(db, &sql, &params, sp)
            }
            DbOp::Backup { handle_id, dest_path } => {
                let rel = normalize_rel_path(&dest_path)
                    .map_err(|m| Diagnostic::new("E550", "stdlib", m, "").with_span(None, sp))?;
                if !self.dbs.contains_key(&handle_id) {
                    return Err(Diagnostic::new("E530", "stdlib", "ตัวจับฐานข้อมูลถูกปิดไปแล้ว", "").with_span(None, sp));
                }
                self.files.insert(rel.clone(), b"SQLite format 3\0".to_vec());
                Ok(DbResult::Text(rel))
            }
            DbOp::IntegrityCheck { handle_id } => {
                if !self.dbs.contains_key(&handle_id) {
                    return Err(Diagnostic::new("E530", "stdlib", "ตัวจับฐานข้อมูลถูกปิดไปแล้ว", "").with_span(None, sp));
                }
                Ok(DbResult::Text(String::from("ok")))
            }
            DbOp::JournalMode { handle_id } => {
                let db = self.dbs.get(&handle_id).ok_or_else(|| {
                    Diagnostic::new("E530", "stdlib", "ตัวจับฐานข้อมูลถูกปิดไปแล้ว", "").with_span(None, sp)
                })?;
                Ok(DbResult::Text(db.journal_mode.clone()))
            }
        }
    }

    fn http_request(&mut self, _req: HttpRequestData) -> Result<HttpResponseData, Diagnostic> {
        Err(Diagnostic::new(
            "E581",
            "stdlib",
            "แซนด์บ็อกซ์ WebAssembly ไม่อนุญาตคำขอเครือข่ายโดยตรง (Default-Deny)",
            "รันผ่าน thc CLI แบบ Native พร้อม --allow-net สำหรับคำขอ HTTP/HTTPS",
        )
        .with_span(None, SourceSpan::point(1, 1, 1, 0))
        .with_meta("web", "wasm_net_denied", false))
    }

    fn check_interrupt(&self) -> Option<InterruptReason> {
        None
    }
}

fn reject_unsafe_sql(sql: &str, sp: SourceSpan) -> Result<(), Diagnostic> {
    let trimmed = sql.trim().trim_end_matches(';');
    let mut in_single = false;
    let mut in_double = false;
    for ch in trimmed.chars() {
        if ch == '\'' && !in_double {
            in_single = !in_single;
        } else if ch == '"' && !in_single {
            in_double = !in_double;
        } else if ch == ';' && !in_single && !in_double {
            return Err(Diagnostic::new("E555", "stdlib", "ไม่อนุญาตหลายคำสั่ง SQL คั่นด้วย ;", "")
                .with_span(None, sp));
        }
    }
    let up = trimmed.to_ascii_uppercase();
    if up.starts_with("ATTACH") || up.starts_with("DETACH") || up.starts_with("PRAGMA") {
        return Err(Diagnostic::new("E555", "stdlib", "คำสั่ง SQL นี้ถูกปฏิเสธโดย Authorizer", "")
            .with_span(None, sp));
    }
    Ok(())
}

fn exec_mem_sql(db: &mut MemDb, sql: &str, params: &[DbValue], sp: SourceSpan) -> Result<DbResult, Diagnostic> {
    let trimmed = sql.trim().trim_end_matches(';').trim();
    let up = trimmed.to_ascii_uppercase();
    if up.starts_with("BEGIN") {
        db.tx_snapshot = Some(db.tables.clone());
        return Ok(DbResult::Changes(0));
    }
    if up == "COMMIT" {
        db.tx_snapshot = None;
        return Ok(DbResult::Changes(0));
    }
    if up == "ROLLBACK" {
        if let Some(snap) = db.tx_snapshot.take() {
            db.tables = snap;
        }
        return Ok(DbResult::Changes(0));
    }
    if db.read_only {
        return Err(Diagnostic::new("E555", "stdlib", "ฐานข้อมูลเปิดในโหมดอ่านอย่างเดียว", "").with_span(None, sp));
    }
    if up.starts_with("CREATE TABLE") {
        let lparen = trimmed.find('(').ok_or_else(|| Diagnostic::new("E552", "stdlib", "รูปแบบ CREATE TABLE ไม่ถูกต้อง", "").with_span(None, sp))?;
        let rparen = trimmed.rfind(')').ok_or_else(|| Diagnostic::new("E552", "stdlib", "รูปแบบ CREATE TABLE ไม่ถูกต้อง", "").with_span(None, sp))?;
        let header = trimmed[12..lparen].trim();
        let tname = header
            .split_whitespace()
            .last()
            .unwrap_or("")
            .trim_matches(['"', '`', '[', ']'])
            .to_ascii_lowercase();
        let col_defs = &trimmed[lparen.saturating_add(1)..rparen];
        let mut cols = Vec::new();
        for part in col_defs.split(',') {
            if let Some(cname) = part.split_whitespace().next() {
                let clean = cname.trim_matches(['"', '`', '[', ']']);
                if !clean.is_empty() && !matches!(clean.to_ascii_uppercase().as_str(), "PRIMARY" | "FOREIGN" | "UNIQUE" | "CHECK") {
                    cols.push(String::from(clean));
                }
            }
        }
        db.tables.entry(tname).or_insert_with(|| MemTable { columns: cols, rows: Vec::new() });
        return Ok(DbResult::Changes(0));
    }
    if up.starts_with("INSERT INTO") {
        let rest = trimmed[11..].trim();
        let val_pos = rest.to_ascii_uppercase().find("VALUES").ok_or_else(|| {
            Diagnostic::new("E552", "stdlib", "รูปแบบ INSERT ไม่พบ VALUES", "").with_span(None, sp)
        })?;
        let target = rest[..val_pos].trim();
        let (tname_raw, explicit_cols) = if let Some(lp) = target.find('(') {
            let rp = target.rfind(')').unwrap_or(target.len());
            let cols: Vec<String> = target[lp.saturating_add(1)..rp]
                .split(',')
                .map(|c| c.trim().trim_matches(['"', '`']).to_string())
                .collect();
            (target[..lp].trim(), Some(cols))
        } else {
            (target, None)
        };
        let tname = tname_raw.trim_matches(['"', '`']).to_ascii_lowercase();
        let table = db.tables.get_mut(&tname).ok_or_else(|| {
            Diagnostic::new("E552", "stdlib", format!("ไม่พบตาราง \"{}\"", tname), "").with_span(None, sp)
        })?;
        let vals_part = rest[val_pos.saturating_add(6)..].trim();
        let lp = vals_part.find('(').ok_or_else(|| Diagnostic::new("E552", "stdlib", "รูปแบบ VALUES ไม่ถูกต้อง", "").with_span(None, sp))?;
        let rp = vals_part.rfind(')').ok_or_else(|| Diagnostic::new("E552", "stdlib", "รูปแบบ VALUES ไม่ถูกต้อง", "").with_span(None, sp))?;
        let mut p_idx = 0usize;
        let mut parsed_vals = Vec::new();
        for tok in split_sql_csv(&vals_part[lp.saturating_add(1)..rp]) {
            let t = tok.trim();
            if t == "?" {
                let v = params.get(p_idx).cloned().unwrap_or(DbValue::Null);
                p_idx = p_idx.saturating_add(1);
                parsed_vals.push(v);
            } else {
                parsed_vals.push(parse_sql_literal(t));
            }
        }
        let mut row = vec![DbValue::Null; table.columns.len()];
        if let Some(ecols) = explicit_cols {
            for (cname, val) in ecols.iter().zip(parsed_vals.into_iter()) {
                if let Some(pos) = table.columns.iter().position(|c| c.eq_ignore_ascii_case(cname)) {
                    row[pos] = val;
                }
            }
        } else {
            for (i, val) in parsed_vals.into_iter().enumerate() {
                if i < row.len() {
                    row[i] = val;
                }
            }
        }
        table.rows.push(row);
        return Ok(DbResult::Changes(1));
    }
    if up.starts_with("DELETE FROM") {
        let rest = trimmed[11..].trim();
        let tname = rest.split_whitespace().next().unwrap_or("").trim_matches(['"', '`']).to_ascii_lowercase();
        if let Some(tbl) = db.tables.get_mut(&tname) {
            let n = tbl.rows.len() as u64;
            tbl.rows.clear();
            return Ok(DbResult::Changes(n));
        }
    }
    Ok(DbResult::Changes(0))
}

fn query_mem_sql(db: &MemDb, sql: &str, params: &[DbValue], sp: SourceSpan) -> Result<DbResult, Diagnostic> {
    let trimmed = sql.trim().trim_end_matches(';').trim();
    let up = trimmed.to_ascii_uppercase();
    if !up.starts_with("SELECT") {
        return Err(Diagnostic::new("E552", "stdlib", "สอบถาม รองรับคำสั่ง SELECT เท่านั้น", "").with_span(None, sp));
    }
    let after_sel = trimmed[6..].trim();
    let Some(from_pos) = after_sel.to_ascii_uppercase().find(" FROM ") else {
        // Simple constant SELECT e.g. SELECT 1 AS x
        let exprs = split_sql_csv(after_sel);
        let mut cols = Vec::new();
        let mut row = Vec::new();
        for (idx, e) in exprs.iter().enumerate() {
            let parts: Vec<&str> = e.split_whitespace().collect();
            let val = parse_sql_literal(parts.first().copied().unwrap_or("NULL"));
            let cname = if parts.len() >= 3 && parts[parts.len().saturating_sub(2)].eq_ignore_ascii_case("AS") {
                parts.last().copied().unwrap_or("col").to_string()
            } else {
                format!("col_{}", idx)
            };
            cols.push(cname);
            row.push(val);
        }
        return Ok(DbResult::Rows { columns: cols, rows: vec![row] });
    };
    let select_list = after_sel[..from_pos].trim();
    let tail = after_sel[from_pos.saturating_add(6)..].trim();
    let tname = tail.split_whitespace().next().unwrap_or("").trim_matches(['"', '`']).to_ascii_lowercase();
    let table = db.tables.get(&tname).ok_or_else(|| {
        Diagnostic::new("E552", "stdlib", format!("ไม่พบตาราง \"{}\"", tname), "").with_span(None, sp)
    })?;

    // Optional WHERE col = ?
    let mut filtered_rows: Vec<&Vec<DbValue>> = table.rows.iter().collect();
    if let Some(wpos) = tail.to_ascii_uppercase().find(" WHERE ") {
        let after_w = tail[wpos.saturating_add(7)..].trim();
        let cond = after_w.split(" ORDER BY ").next().unwrap_or(after_w);
        if let Some((lhs, rhs)) = cond.split_once('=') {
            let cname = lhs.trim().trim_matches(['"', '`']);
            let rhs_t = rhs.trim();
            let target_val = if rhs_t == "?" {
                params.first().cloned().unwrap_or(DbValue::Null)
            } else {
                parse_sql_literal(rhs_t)
            };
            if let Some(cidx) = table.columns.iter().position(|c| c.eq_ignore_ascii_case(cname)) {
                filtered_rows.retain(|r| r.get(cidx).map(|v| db_val_eq(v, &target_val)).unwrap_or(false));
            }
        }
    }

    // Optional ORDER BY col [ASC|DESC]
    if let Some(opos) = tail.to_ascii_uppercase().find(" ORDER BY ") {
        let ord_part = tail[opos.saturating_add(10)..].trim();
        let mut ord_toks = ord_part.split_whitespace();
        if let Some(col_raw) = ord_toks.next() {
            let desc = ord_toks.next().map(|d| d.eq_ignore_ascii_case("DESC")).unwrap_or(false);
            let cname = col_raw.trim_matches(['"', '`']);
            if let Some(cidx) = table.columns.iter().position(|c| c.eq_ignore_ascii_case(cname)) {
                filtered_rows.sort_by(|a, b| {
                    let ord = db_val_cmp(a.get(cidx), b.get(cidx));
                    if desc { ord.reverse() } else { ord }
                });
            }
        }
    }

    // Project columns
    let (out_cols, col_indices): (Vec<String>, Vec<Option<usize>>) = if select_list == "*" {
        let idxs = (0..table.columns.len()).map(Some).collect();
        (table.columns.clone(), idxs)
    } else {
        let mut cnames = Vec::new();
        let mut idxs = Vec::new();
        for item in split_sql_csv(select_list) {
            let it = item.trim();
            if it.to_ascii_uppercase().starts_with("COUNT(") {
                let alias = it.split_whitespace().last().unwrap_or("count").trim_matches(['"', '`']);
                return Ok(DbResult::Rows {
                    columns: vec![String::from(alias)],
                    rows: vec![vec![DbValue::Int(filtered_rows.len() as i64)]],
                });
            }
            let parts: Vec<&str> = it.split_whitespace().collect();
            let src_col = parts.first().copied().unwrap_or("").trim_matches(['"', '`']);
            let out_name = if parts.len() >= 3 && parts[parts.len().saturating_sub(2)].eq_ignore_ascii_case("AS") {
                parts.last().copied().unwrap_or(src_col).trim_matches(['"', '`'])
            } else {
                src_col
            };
            cnames.push(String::from(out_name));
            idxs.push(table.columns.iter().position(|c| c.eq_ignore_ascii_case(src_col)));
        }
        (cnames, idxs)
    };

    let mut out_rows = Vec::with_capacity(filtered_rows.len());
    for r in filtered_rows {
        let mut nr = Vec::with_capacity(col_indices.len());
        for idx_opt in &col_indices {
            nr.push(idx_opt.and_then(|i| r.get(i).cloned()).unwrap_or(DbValue::Null));
        }
        out_rows.push(nr);
    }
    Ok(DbResult::Rows { columns: out_cols, rows: out_rows })
}

fn split_sql_csv(s: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    let mut in_single = false;
    for ch in s.chars() {
        if ch == '\'' {
            in_single = !in_single;
            cur.push(ch);
        } else if ch == ',' && !in_single {
            out.push(core::mem::take(&mut cur));
        } else {
            cur.push(ch);
        }
    }
    if !cur.is_empty() {
        out.push(cur);
    }
    out
}

fn parse_sql_literal(tok: &str) -> DbValue {
    let t = tok.trim();
    if t.eq_ignore_ascii_case("NULL") {
        return DbValue::Null;
    }
    if t.starts_with('\'') && t.ends_with('\'') && t.len() >= 2 {
        return DbValue::Text(t[1..t.len().saturating_sub(1)].replace("''", "'"));
    }
    if let Ok(n) = t.parse::<i64>() {
        return DbValue::Int(n);
    }
    if let Ok(f) = t.parse::<f64>() {
        return DbValue::Float(f);
    }
    DbValue::Text(String::from(t))
}

fn db_val_eq(a: &DbValue, b: &DbValue) -> bool {
    match (a, b) {
        (DbValue::Null, DbValue::Null) => true,
        (DbValue::Int(x), DbValue::Int(y)) => x == y,
        (DbValue::Float(x), DbValue::Float(y)) => x == y,
        (DbValue::Text(x), DbValue::Text(y)) => x == y,
        (DbValue::Blob(x), DbValue::Blob(y)) => x == y,
        _ => false,
    }
}

fn db_val_cmp(a: Option<&DbValue>, b: Option<&DbValue>) -> core::cmp::Ordering {
    match (a, b) {
        (Some(DbValue::Int(x)), Some(DbValue::Int(y))) => x.cmp(y),
        (Some(DbValue::Text(x)), Some(DbValue::Text(y))) => x.cmp(y),
        (Some(DbValue::Blob(x)), Some(DbValue::Blob(y))) => x.cmp(y),
        (Some(DbValue::Float(x)), Some(DbValue::Float(y))) => x.partial_cmp(y).unwrap_or(core::cmp::Ordering::Equal),
        _ => core::cmp::Ordering::Equal,
    }
}
