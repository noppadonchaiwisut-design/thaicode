//! Shared `PermissionPolicy` for CLI, LSP, and Embedded MCP Server (`thc-service`).
//!
//! Enforces Default-Deny, `--deny-*` ALWAYS overrides `--allow-*`, and hard-denies
//! secret paths (`.env*`, `.ssh`, `.git/config`, `.agents/mcp_config.json`).

use std::path::{Component, Path, PathBuf};
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;
use tc_unicode::security::{check_forbidden_cf, check_ntfs_segment};

#[derive(Debug, Clone)]
pub struct PermissionPolicy {
    pub workspace_root: PathBuf,
    pub readonly: bool,
    pub allow_exec: bool,
    pub allow_net: bool,
    pub allow_net_hosts: Vec<String>,
    pub deny_paths: Vec<String>,
    pub deny_net: bool,
    pub deny_exec: bool,
}

impl PermissionPolicy {
    pub fn mcp_default(workspace_root: PathBuf) -> Self {
        Self {
            workspace_root: std::fs::canonicalize(&workspace_root).unwrap_or(workspace_root),
            readonly: true,
            allow_exec: false,
            allow_net: false,
            allow_net_hosts: Vec::new(),
            deny_paths: Vec::new(),
            deny_net: false,
            deny_exec: false,
        }
    }

    pub fn cli_default(workspace_root: PathBuf) -> Self {
        Self {
            workspace_root: std::fs::canonicalize(&workspace_root).unwrap_or(workspace_root),
            readonly: false,
            allow_exec: true,
            allow_net: false,
            allow_net_hosts: Vec::new(),
            deny_paths: Vec::new(),
            deny_net: false,
            deny_exec: false,
        }
    }

    /// `--deny-exec` or `--readonly` ALWAYS overrides `--allow-exec`.
    pub fn can_exec(&self) -> bool {
        !self.deny_exec && !self.readonly && self.allow_exec
    }

    /// `--deny-net` ALWAYS overrides `--allow-net`.
    pub fn can_net(&self) -> bool {
        !self.deny_net && self.allow_net
    }

    /// Validate a user/LLM-supplied relative path against traversal, NTFS devices, symlinks, and secrets.
    pub fn validate_workspace_path(&self, raw_path: &str) -> Result<PathBuf, Diagnostic> {
        let sp = SourceSpan::point(1, 1, 1, 0);
        let deny = |reason: &str| {
            Diagnostic::new(
                "E761",
                "protocol",
                format!("ปฏิเสธการเข้าถึงเส้นทาง \"{}\" ({})", raw_path, reason),
                "ใช้เฉพาะพาธสัมพัทธ์ภายในเวิร์กสเปซที่ไม่ใช่ไฟล์ความลับ",
            )
            .with_span(None, sp)
            .with_meta("protocol", "mcp_path_denied", false)
        };

        if raw_path.trim().is_empty() || raw_path.contains('\0') {
            return Err(deny("พาธว่างหรือมี NUL byte"));
        }
        check_forbidden_cf(raw_path, sp).map_err(|_| deny("พบอักขระ Cf/BiDi ต้องห้าม"))?;

        let norm = raw_path.replace('\\', "/");
        if norm.starts_with('/') || norm.contains(':') {
            return Err(deny("ไม่อนุญาตพาธสัมบูรณ์ ไดรฟ์ หรือ ADS"));
        }

        let mut parts: Vec<String> = Vec::new();
        for comp in Path::new(&norm).components() {
            match comp {
                Component::CurDir => {}
                Component::ParentDir => {
                    return Err(deny("ไม่อนุญาต Path Traversal (..)"));
                }
                Component::Normal(seg) => {
                    let s = seg.to_str().ok_or_else(|| deny("ชื่อไฟล์ไม่ใช่ UTF-8"))?;
                    check_ntfs_segment(s, sp).map_err(|_| deny("ละเมิดกฎ Windows NTFS / ชื่ออุปกรณ์สงวน"))?;
                    parts.push(s.to_string());
                }
                _ => return Err(deny("พาธไม่อยู่ในเวิร์กสเปซ")),
            }
        }
        if parts.is_empty() {
            return Err(deny("พาธว่าง"));
        }

        let joined_lower = parts.join("/").to_lowercase();
        let file_lower = parts.last().map(|s| s.to_lowercase()).unwrap_or_default();

        // Hard-deny secret files regardless of --allow-*
        if file_lower == ".env"
            || file_lower.starts_with(".env.")
            || joined_lower.contains(".ssh/")
            || joined_lower == ".ssh"
            || joined_lower == ".git/config"
            || joined_lower.ends_with("/.git/config")
            || joined_lower == ".agents/mcp_config.json"
            || joined_lower.ends_with("/.agents/mcp_config.json")
            || file_lower == "credentials.json"
            || file_lower == "token.json"
            || file_lower.ends_with(".key")
            || file_lower.ends_with(".pem")
        {
            return Err(deny("ปฏิเสธการอ่านไฟล์ความลับโดยเด็ดขาด"));
        }

        for denied in &self.deny_paths {
            let dl = denied.replace('\\', "/").to_lowercase();
            if joined_lower == dl || joined_lower.starts_with(&format!("{}/", dl)) {
                return Err(deny("ตรงกับกฎ --deny-path"));
            }
        }

        let mut full = self.workspace_root.clone();
        for p in &parts {
            full.push(p);
        }
        if full.exists() {
            if let Ok(meta) = std::fs::symlink_metadata(&full) {
                if meta.file_type().is_symlink() {
                    return Err(deny("ปฏิเสธการตาม Symlink"));
                }
            }
            if let Ok(canon) = std::fs::canonicalize(&full) {
                let c_str = canon.to_string_lossy().replace('\\', "/").to_lowercase();
                let r_str = self.workspace_root.to_string_lossy().replace('\\', "/").to_lowercase();
                let c_clean = c_str.strip_prefix("//?/").unwrap_or(&c_str);
                let r_clean = r_str.strip_prefix("//?/").unwrap_or(&r_str).trim_end_matches('/');
                if c_clean != r_clean && !c_clean.starts_with(&format!("{}/", r_clean)) {
                    return Err(deny("พาธจริงออกนอกเวิร์กสเปซ"));
                }
            }
        }
        Ok(full)
    }
}
