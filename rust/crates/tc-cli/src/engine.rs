//! Dual-Engine Transition & 1-Command Rollback Controller (`--engine=rust|python`,
//! `THAICODE_ENGINE=python`, `thc engine pin|unpin|status`, DR-V200-19).

use std::io::{self, Write};
use std::path::PathBuf;
use std::process::Command;
use serde_json::json;
use tc_core::{ExitCode, TOOL_VERSION};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EngineKind {
    Rust,
    Python,
}

impl EngineKind {
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Rust => "rust",
            Self::Python => "python",
        }
    }

    pub fn parse(s: &str) -> Option<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "rust" | "rs" => Some(Self::Rust),
            "python" | "py" | "legacy" => Some(Self::Python),
            _ => None,
        }
    }
}

pub fn pin_file_path() -> PathBuf {
    if let Ok(custom) = std::env::var("THAICODE_ENGINE_PIN_FILE") {
        if !custom.trim().is_empty() {
            return PathBuf::from(custom);
        }
    }
    if let Ok(local_app) = std::env::var("LOCALAPPDATA") {
        return PathBuf::from(local_app)
            .join("Programs")
            .join("ThcLang")
            .join("engine.pin");
    }
    if let Ok(home) = std::env::var("HOME") {
        return PathBuf::from(home).join(".thaicode").join("engine.pin");
    }
    std::env::temp_dir().join("thaicode-engine.pin")
}

/// Resolve active engine with strict precedence:
///   1. CLI `--engine=rust|python`
///   2. Env `THAICODE_ENGINE=rust|python`
///   3. Pin file (`thc engine pin python|rust`)
///   4. Default (`rust`)
pub fn resolve_engine(cli_override: Option<EngineKind>) -> (EngineKind, &'static str) {
    if let Some(k) = cli_override {
        return (k, "cli_flag");
    }
    if let Ok(env_val) = std::env::var("THAICODE_ENGINE") {
        if let Some(k) = EngineKind::parse(&env_val) {
            return (k, "env:THAICODE_ENGINE");
        }
    }
    let pin = pin_file_path();
    if let Ok(raw) = std::fs::read_to_string(&pin) {
        if let Some(k) = EngineKind::parse(&raw) {
            return (k, "pin_file");
        }
    }
    (EngineKind::Rust, "default")
}

/// Forward execution transparently to the Python v1.2 LTS reference engine.
pub fn delegate_to_python_engine(raw_args: &[String]) -> ExitCode {
    let py_exe = std::env::var("THAICODE_PYTHON_EXE").unwrap_or_else(|_| String::from("python"));
    let mut filtered: Vec<String> = Vec::with_capacity(raw_args.len());
    let mut i = 0usize;
    let mut after_dd = false;
    while i < raw_args.len() {
        let a = &raw_args[i];
        if !after_dd {
            if a == "--" {
                after_dd = true;
                filtered.push(a.clone());
                i = i.saturating_add(1);
                continue;
            }
            if a.starts_with("--engine=") {
                i = i.saturating_add(1);
                continue;
            }
            if a == "--engine" && i.saturating_add(1) < raw_args.len() {
                i = i.saturating_add(2);
                continue;
            }
        }
        filtered.push(a.clone());
        i = i.saturating_add(1);
    }

    let mut cmd = Command::new(&py_exe);
    cmd.env("PYTHONDONTWRITEBYTECODE", "1")
        .args(["-B", "-X", "utf8", "-m", "thaicode"])
        .args(&filtered);

    match cmd.status() {
        Ok(st) => {
            let code = st.code().unwrap_or(70);
            match code {
                0 => ExitCode::Ok,
                64 => ExitCode::UsageError,
                65 => ExitCode::CodeError,
                66 => ExitCode::IoError,
                70 => ExitCode::InternalError,
                71 => ExitCode::OsError,
                101 => ExitCode::Panic,
                124 => ExitCode::Timeout,
                _ => ExitCode::InternalError,
            }
        }
        Err(e) => {
            let _ = writeln!(
                io::stderr(),
                "[THC-ENGINE-FALLBACK] ไม่สามารถเรียกเอนจิน Python LTS ({}) ได้: {}",
                py_exe, e
            );
            ExitCode::OsError
        }
    }
}

pub fn cmd_engine(args: &[String], mut json_mode: bool) -> ExitCode {
    let mut sub: Option<&str> = None;
    let mut target_val: Option<&str> = None;
    for a in args {
        if a == "--json" {
            json_mode = true;
            continue;
        }
        if sub.is_none() {
            sub = Some(a.as_str());
        } else if target_val.is_none() {
            target_val = Some(a.as_str());
        }
    }

    let pin_path = pin_file_path();
    match sub.unwrap_or("status") {
        "status" => {
            let (eng, source) = resolve_engine(None);
            let pinned = std::fs::read_to_string(&pin_path)
                .ok()
                .and_then(|s| EngineKind::parse(&s))
                .map(|k| k.as_str().to_string());
            if json_mode {
                let _ = writeln!(
                    io::stdout(),
                    "{}",
                    json!({
                        "schema_version": "1.0",
                        "command": "engine",
                        "action": "status",
                        "ok": true,
                        "exit_code": 0,
                        "active_engine": eng.as_str(),
                        "source": source,
                        "pinned_engine": pinned,
                        "pin_file": pin_path.to_string_lossy(),
                        "tool_version": TOOL_VERSION
                    })
                );
            } else {
                let _ = writeln!(
                    io::stdout(),
                    "เอนจินที่ใช้งานอยู่: {} (แหล่งที่มา: {}, ไฟล์ปักหมุด: {})",
                    eng.as_str(),
                    source,
                    pin_path.to_string_lossy()
                );
            }
            ExitCode::Ok
        }
        "pin" => {
            let Some(kind) = target_val.and_then(EngineKind::parse) else {
                let _ = writeln!(io::stderr(), "[THC-CLI-USAGE] การใช้งาน: thc engine pin <rust|python>");
                return ExitCode::UsageError;
            };
            if let Some(parent) = pin_path.parent() {
                if let Err(e) = std::fs::create_dir_all(parent) {
                    let _ = writeln!(io::stderr(), "[THC-IO-WRITE] สร้างโฟลเดอร์ปักหมุดไม่สำเร็จ: {}", e);
                    return ExitCode::IoError;
                }
            }
            let tmp_path = pin_path.with_extension("pin.tmp");
            if let Err(e) = std::fs::write(&tmp_path, format!("{}\n", kind.as_str())) {
                let _ = writeln!(io::stderr(), "[THC-IO-WRITE] เขียนไฟล์ปักหมุดไม่สำเร็จ: {}", e);
                return ExitCode::IoError;
            }
            if let Err(e) = std::fs::rename(&tmp_path, &pin_path) {
                let _ = std::fs::write(&pin_path, format!("{}\n", kind.as_str()));
                let _ = std::fs::remove_file(&tmp_path);
                let _ = e;
            }
            if json_mode {
                let _ = writeln!(
                    io::stdout(),
                    "{}",
                    json!({
                        "schema_version": "1.0",
                        "command": "engine",
                        "action": "pin",
                        "ok": true,
                        "exit_code": 0,
                        "pinned_engine": kind.as_str(),
                        "pin_file": pin_path.to_string_lossy()
                    })
                );
            } else {
                let _ = writeln!(io::stdout(), "ปักหมุดเอนจินเป็น \"{}\" สำเร็จ (ย้อนกลับได้ทันทีด้วย thc engine pin rust)", kind.as_str());
            }
            ExitCode::Ok
        }
        "unpin" => {
            let _ = std::fs::remove_file(&pin_path);
            if json_mode {
                let _ = writeln!(
                    io::stdout(),
                    "{}",
                    json!({
                        "schema_version": "1.0",
                        "command": "engine",
                        "action": "unpin",
                        "ok": true,
                        "exit_code": 0,
                        "active_engine": "rust"
                    })
                );
            } else {
                let _ = writeln!(io::stdout(), "ยกเลิกการปักหมุดแล้ว (กลับไปใช้เอนจินเริ่มต้น: rust)");
            }
            ExitCode::Ok
        }
        other => {
            let _ = writeln!(io::stderr(), "[THC-CLI-USAGE] ไม่รู้จักคำสั่งย่อย \"thc engine {}\" (รองรับ: status | pin <rust|python> | unpin)", other);
            ExitCode::UsageError
        }
    }
}
