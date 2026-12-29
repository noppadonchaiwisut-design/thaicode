//! Unified `NativeHost` implementing `tc_core::host::HostEnv`.

use std::io::{self, Write};
use std::path::PathBuf;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use tc_core::error::Diagnostic;
use tc_core::host::{
    DbOp, DbResult, FsOp, FsResult, HostEnv, HttpRequestData, HttpResponseData, InterruptReason,
    LoadedModuleSource,
};

use crate::fs_native::NativeFsAdapter;
use crate::http_native::{execute_http_blocking, NetPolicy};
use crate::shutdown_win::ShutdownCoordinator;
use crate::sqlite_native::NativeSqliteManager;

pub struct NativeHost {
    pub fs: NativeFsAdapter,
    pub db: NativeSqliteManager,
    pub net: NetPolicy,
    pub capture_stdout: bool,
    pub captured_stdout: String,
    pub captured_stderr: String,
    pub no_input: bool,
    pub start_instant: Instant,
    pub deadline: Option<Instant>,
}

impl NativeHost {
    pub fn new(project_root: PathBuf, net: NetPolicy, timeout_sec: Option<f64>, capture_stdout: bool) -> Self {
        let now = Instant::now();
        let deadline = timeout_sec.and_then(|s| {
            if s > 0.0 && s.is_finite() {
                Some(now + Duration::from_secs_f64(s))
            } else {
                None
            }
        });
        Self {
            fs: NativeFsAdapter::new(project_root),
            db: NativeSqliteManager::default(),
            net,
            capture_stdout,
            captured_stdout: String::new(),
            captured_stderr: String::new(),
            no_input: false,
            start_instant: now,
            deadline,
        }
    }
}

impl HostEnv for NativeHost {
    fn write_stdout(&mut self, text: &str) -> Result<(), Diagnostic> {
        if self.capture_stdout {
            self.captured_stdout.push_str(text);
            Ok(())
        } else {
            let mut out = io::stdout().lock();
            out.write_all(text.as_bytes()).map_err(|e| {
                Diagnostic::new("THC-IO-WRITE", "io", format!("เขียน stdout ไม่สำเร็จ: {}", e), "")
            })?;
            let _ = out.flush();
            Ok(())
        }
    }

    fn write_stderr(&mut self, text: &str) -> Result<(), Diagnostic> {
        if self.capture_stdout {
            self.captured_stderr.push_str(text);
            Ok(())
        } else {
            let mut err = io::stderr().lock();
            let _ = err.write_all(text.as_bytes());
            let _ = err.flush();
            Ok(())
        }
    }

    fn monotonic_seconds(&self) -> f64 {
        self.start_instant.elapsed().as_secs_f64()
    }

    fn now_unix_millis(&self) -> i64 {
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_millis() as i64)
            .unwrap_or(0)
    }

    fn load_module(
        &mut self,
        specifier: &str,
        from_file: Option<&str>,
    ) -> Result<LoadedModuleSource, Diagnostic> {
        self.fs.load_module_source(specifier, from_file)
    }

    fn fs_exec(&mut self, op: FsOp) -> Result<FsResult, Diagnostic> {
        self.fs.exec_fs(op)
    }

    fn db_exec(&mut self, op: DbOp) -> Result<DbResult, Diagnostic> {
        self.db.exec(op, &self.fs)
    }

    fn http_request(&mut self, req: HttpRequestData) -> Result<HttpResponseData, Diagnostic> {
        execute_http_blocking(req, &self.net)
    }

    fn check_interrupt(&self) -> Option<InterruptReason> {
        if let Some(dl) = self.deadline {
            if Instant::now() >= dl {
                return Some(InterruptReason::Timeout);
            }
        }
        if ShutdownCoordinator::global().is_signalled() {
            return Some(InterruptReason::UserCancel);
        }
        None
    }
}
