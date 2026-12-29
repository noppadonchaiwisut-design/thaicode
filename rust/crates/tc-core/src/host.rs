//! `dyn`-compatible `HostEnv` interface for Native CLI, WASM Worker, and Embedded MCP.
//!
//! Intentionally omits `Send + Sync` bounds so `tc-wasm` single-threaded hosts
//! can implement `HostEnv` cleanly without wrapper overhead (DR-V200-06).

use alloc::string::String;
use alloc::vec::Vec;

use crate::error::Diagnostic;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LoadedModuleSource {
    pub canonical_key: String,
    pub display_path: String,
    pub raw_bytes: Vec<u8>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InterruptReason {
    Timeout,
    UserCancel,
    DebugPause,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FsOp {
    CheckSafePath { path: String, base_dir: Option<String>, must_exist: bool },
    Exists { path: String },
    ReadText { path: String, strip_bom: bool },
    WriteText { path: String, content: String, overwrite: bool, create_dirs: bool },
    AppendText { path: String, content: String, create_if_missing: bool },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FsResult {
    Bool(bool),
    Text(String),
    Unit,
}

#[derive(Debug, Clone, PartialEq)]
pub enum DbValue {
    Null,
    Int(i64),
    Float(f64),
    Text(String),
    Blob(Vec<u8>),
}

#[derive(Debug, Clone, PartialEq)]
pub enum DbOp {
    Open { path: String, read_only: bool, cloud_mode: bool, busy_timeout_ms: u64 },
    Close { handle_id: u64 },
    Execute { handle_id: u64, sql: String, params: Vec<DbValue> },
    Query { handle_id: u64, sql: String, params: Vec<DbValue> },
    Backup { handle_id: u64, dest_path: String },
    IntegrityCheck { handle_id: u64 },
    JournalMode { handle_id: u64 },
}

#[derive(Debug, Clone, PartialEq)]
pub enum DbResult {
    Handle(u64),
    Changes(u64),
    Rows { columns: Vec<String>, rows: Vec<Vec<DbValue>> },
    Text(String),
    Bool(bool),
    Unit,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HttpRequestData {
    pub method: String,
    pub url: String,
    pub headers: Vec<(String, String)>,
    pub body: Option<Vec<u8>>,
    pub timeout_ms: Option<u64>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HttpResponseData {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

/// Abstract host capabilities injected into `tc-vm` and `tc-stdlib`.
pub trait HostEnv {
    fn write_stdout(&mut self, text: &str) -> Result<(), Diagnostic>;
    fn write_stderr(&mut self, text: &str) -> Result<(), Diagnostic>;
    fn read_stdin_line(&mut self) -> Result<Option<String>, Diagnostic> {
        Ok(None)
    }
    fn monotonic_seconds(&self) -> f64 {
        0.0
    }
    fn now_unix_millis(&self) -> i64 {
        0
    }
    fn load_module(
        &mut self,
        specifier: &str,
        from_file: Option<&str>,
    ) -> Result<LoadedModuleSource, Diagnostic> {
        let _ = (specifier, from_file);
        Err(Diagnostic::new(
            "E401",
            "import",
            "โฮสต์ปัจจุบันไม่รองรับการโหลดไฟล์โมดูลภายนอก",
            "ตรวจสอบว่าโฮสต์เปิดใช้งานระบบโหลดโมดูลแล้ว",
        ))
    }
    fn fs_exec(&mut self, op: FsOp) -> Result<FsResult, Diagnostic> {
        let _ = op;
        Err(Diagnostic::new(
            "E590",
            "stdlib",
            "สภาพแวดล้อมนี้ไม่รองรับการเข้าถึงระบบไฟล์โดยตรง (EOPNOTSUPP)",
            "ใช้โฮสต์ Native หรือ Virtual FS ที่เปิดสิทธิ์แล้ว",
        ))
    }
    fn db_exec(&mut self, op: DbOp) -> Result<DbResult, Diagnostic> {
        let _ = op;
        Err(Diagnostic::new(
            "E590",
            "stdlib",
            "สภาพแวดล้อมนี้ไม่รองรับฐานข้อมูล SQLite (EOPNOTSUPP)",
            "ใช้โฮสต์ Native หรือ WASM SQLite ที่เปิดใช้งานแล้ว",
        ))
    }
    fn http_request(&mut self, req: HttpRequestData) -> Result<HttpResponseData, Diagnostic> {
        let _ = req;
        Err(Diagnostic::new(
            "E590",
            "stdlib",
            "สภาพแวดล้อมนี้ไม่รองรับการทำงานเครือข่าย HTTP (EOPNOTSUPP)",
            "ฟังก์ชันเครือข่าย HTTP รองรับบน Native CLI พร้อมแฟล็ก --allow-net",
        ))
    }
    fn check_interrupt(&self) -> Option<InterruptReason> {
        None
    }
}

/// Minimal in-memory host suitable for unit tests and deterministic sandboxes.
#[derive(Debug, Default)]
pub struct MemoryHost {
    pub stdout: String,
    pub stderr: String,
    pub clock_seconds: f64,
    pub unix_millis: i64,
}

impl HostEnv for MemoryHost {
    fn write_stdout(&mut self, text: &str) -> Result<(), Diagnostic> {
        self.stdout.push_str(text);
        Ok(())
    }

    fn write_stderr(&mut self, text: &str) -> Result<(), Diagnostic> {
        self.stderr.push_str(text);
        Ok(())
    }

    fn monotonic_seconds(&self) -> f64 {
        self.clock_seconds
    }

    fn now_unix_millis(&self) -> i64 {
        self.unix_millis
    }
}
