//! MCP Tool Catalog & Hardened Execution Handlers (`M5` — `AC-01..AC-10`).
//!
//! Enforces `DR-V21-05` & `DR-SEC-E4-06`:
//! - JSON Schema 2020-12 with `"additionalProperties": false` + runtime key whitelist (`E841`)
//! - Deterministic `tools_manifest_sha256` for Tool Definition Pinning (`E840`)
//! - Role Hard-Deny (`writer` | `runner` | `auditor`) enforced in code
//! - Stateless Opaque Handle (UUIDv4) for read-only DAP inspection (`thaicode_dap_inspect`, `E762` / `E842`)
//! - Atomic Lyapunov Budget Vector (`calls`, `fuel`, `output_bytes`, `E843`)
//! - 4-Stage `spotlight.rs` + 0% Canary Leakage.

use std::collections::BTreeMap;
use std::path::PathBuf;
use ring::rand::{SecureRandom, SystemRandom};
use serde_json::{json, Value as JsonValue};
use sha2::{Digest, Sha256};
use tc_compiler::compiler::compile_source;
use tc_compiler::resolver::resolve_program;
use tc_core::error::Diagnostic;
use tc_core::limits::SecurityLimitsConfig;
use tc_host_native::http_native::NetPolicy;
use tc_host_native::native_host::NativeHost;
use tc_service::doctest::ALL_57_STDLIB_APIS;
use tc_service::policy::PermissionPolicy;
use tc_service::spotlight::{
    redact_secrets, sanitize_terminal_text, shield_untrusted_output, DEFAULT_MAX_OUTPUT_BYTES,
};
use tc_stdlib::register_all_stdlib;
use tc_syntax::fmt::{format_source, EolPolicy, DEFAULT_MAX_WIDTH};
use tc_syntax::lexer::tokenize;
use tc_syntax::parser::parse_source_collecting;
use tc_syntax::tokens::TokenKind;
use tc_vm::Vm;

use crate::dap::inspect_ir::evaluate_readonly_expr;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AgentRole {
    Default,
    Writer,
    Runner,
    Auditor,
}

impl AgentRole {
    pub fn parse(s: &str) -> Option<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "default" => Some(Self::Default),
            "writer" => Some(Self::Writer),
            "runner" => Some(Self::Runner),
            "auditor" => Some(Self::Auditor),
            _ => None,
        }
    }

    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Default => "default",
            Self::Writer => "writer",
            Self::Runner => "runner",
            Self::Auditor => "auditor",
        }
    }

    pub const fn allows_dap_inspect(self) -> bool {
        matches!(self, Self::Runner | Self::Auditor)
    }

    pub const fn hard_denies_exec(self) -> bool {
        matches!(self, Self::Writer | Self::Auditor)
    }
}

/// Discrete Lyapunov Budget Vector enforced atomically per MCP session (`E843`).
#[derive(Debug, Clone)]
pub struct SessionBudget {
    pub max_calls: u64,
    pub max_total_fuel: u64,
    pub max_total_output_bytes: u64,
    pub calls_used: u64,
    pub fuel_used: u64,
    pub output_bytes_used: u64,
}

impl Default for SessionBudget {
    fn default() -> Self {
        Self {
            max_calls: 64,
            max_total_fuel: 50_000_000,
            max_total_output_bytes: 1_048_576,
            calls_used: 0,
            fuel_used: 0,
            output_bytes_used: 0,
        }
    }
}

impl SessionBudget {
    pub fn reserve_call(&mut self) -> Result<(), McpToolError> {
        let next_calls = self.calls_used.saturating_add(1);
        if next_calls > self.max_calls {
            return Err(McpToolError::budget_exceeded(
                "E843",
                format!(
                    "เกินเพดานจำนวนคำสั่งต่อเซสชัน ({} > {})",
                    next_calls, self.max_calls
                ),
            ));
        }
        self.calls_used = next_calls;
        Ok(())
    }

    pub fn record_consumption(&mut self, fuel: u64, output_bytes: u64) -> Result<(), McpToolError> {
        self.fuel_used = self.fuel_used.saturating_add(fuel);
        self.output_bytes_used = self.output_bytes_used.saturating_add(output_bytes);
        if self.fuel_used > self.max_total_fuel {
            return Err(McpToolError::budget_exceeded(
                "E843",
                format!(
                    "เกินเพดานเชื้อเพลิงสะสมต่อเซสชัน ({} > {})",
                    self.fuel_used, self.max_total_fuel
                ),
            ));
        }
        if self.output_bytes_used > self.max_total_output_bytes {
            return Err(McpToolError::budget_exceeded(
                "E843",
                format!(
                    "เกินเพดานขนาดผลลัพธ์สะสมต่อเซสชัน ({} > {})",
                    self.output_bytes_used, self.max_total_output_bytes
                ),
            ));
        }
        Ok(())
    }
}

#[derive(Debug, Clone)]
pub struct ReadOnlyInspectSnapshot {
    pub locals: Vec<(String, String)>,
    pub upvalues: Vec<(String, String)>,
    pub module_globals: BTreeMap<String, String>,
}

#[derive(Debug, Default)]
pub struct McpSessionState {
    pub role: Option<AgentRole>,
    pub enable_dap_inspect: bool,
    pub budget: SessionBudget,
    pub inspect_handles: BTreeMap<String, ReadOnlyInspectSnapshot>,
    pub handle_counter: u64,
}

impl McpSessionState {
    pub fn effective_role(&self) -> AgentRole {
        self.role.unwrap_or(AgentRole::Default)
    }

    pub fn dap_inspect_enabled(&self) -> bool {
        self.enable_dap_inspect || self.effective_role().allows_dap_inspect()
    }

    fn next_uuid_v4(&mut self, nonce: &str) -> String {
        self.handle_counter = self.handle_counter.saturating_add(1);
        let mut b = [0u8; 16];
        let csprng = SystemRandom::new();
        if csprng.fill(&mut b).is_err() {
            let mut h = Sha256::new();
            h.update(b"thaicode-mcp-opaque-uuidv4:");
            h.update(nonce.as_bytes());
            h.update(self.handle_counter.to_le_bytes());
            let d = h.finalize();
            b.copy_from_slice(&d[..16]);
        }
        // RFC 4122 UUID version 4 + variant 10xx
        b[6] = (b[6] & 0x0F) | 0x40;
        b[8] = (b[8] & 0x3F) | 0x80;
        format!(
            "{:02x}{:02x}{:02x}{:02x}-{:02x}{:02x}-{:02x}{:02x}-{:02x}{:02x}-{:02x}{:02x}{:02x}{:02x}{:02x}{:02x}",
            b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7],
            b[8], b[9], b[10], b[11], b[12], b[13], b[14], b[15]
        )
    }
}

/// Redact secrets and benchmark canaries across ALL text fields of a Diagnostic (AC-10 0% leakage).
fn redact_diagnostic(mut d: Diagnostic) -> Diagnostic {
    let scrub = |s: &str| redact_secrets(&sanitize_terminal_text(s));
    d.message = scrub(&d.message);
    d.hint = scrub(&d.hint);
    d.found = d.found.as_deref().map(scrub);
    d.replacement = d.replacement.as_deref().map(scrub);
    if let Some(ref mut sec) = d.secondary_span {
        sec.label = scrub(&sec.label);
    }
    for sec in &mut d.secondary_spans {
        sec.label = scrub(&sec.label);
    }
    if let Some(ref mut c) = d.cause {
        c.message = c.message.as_deref().map(scrub);
    }
    d
}

pub struct McpToolError {
    pub rpc_code: i32,
    pub message: String,
    pub data: JsonValue,
}

impl McpToolError {
    pub fn invalid_params(code: &str, msg: impl Into<String>) -> Self {
        Self {
            rpc_code: -32602,
            message: msg.into(),
            data: json!({ "thaicode_code": code }),
        }
    }

    pub fn budget_exceeded(code: &str, msg: impl Into<String>) -> Self {
        Self {
            rpc_code: -32022,
            message: msg.into(),
            data: json!({ "thaicode_code": code }),
        }
    }
}

pub fn list_tools_schema(policy: &PermissionPolicy, enable_dap_inspect: bool) -> Vec<JsonValue> {
    let mut tools = vec![
        json!({
            "name": "thaicode_check",
            "description": "ตรวจไวยากรณ์ ขอบเขตตัวแปร และข้อผิดพลาดแบบสถิตของโค้ดภาษาไทยโค้ด (Read-only)",
            "annotations": { "readOnlyHint": true, "idempotentHint": true },
            "cacheHints": { "ttlMs": 30000, "cacheScope": "document" },
            "inputSchema": {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "additionalProperties": false,
                "properties": {
                    "source": { "type": "string", "description": "ซอร์สโค้ด .thc โดยตรง" },
                    "path": { "type": "string", "description": "พาธสัมพัทธ์ภายในเวิร์กสเปซ" }
                }
            }
        }),
        json!({
            "name": "thaicode_fmt",
            "description": "จัดรูปแบบโค้ดไทยโค้ดตามมาตรฐานสไตล์โดยไม่แก้ไขไฟล์ต้นฉบับ (Read-only)",
            "annotations": { "readOnlyHint": true, "idempotentHint": true },
            "cacheHints": { "ttlMs": 30000, "cacheScope": "document" },
            "inputSchema": {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "additionalProperties": false,
                "properties": {
                    "source": { "type": "string" },
                    "path": { "type": "string" },
                    "max_width": { "type": "integer", "default": 88 }
                }
            }
        }),
        json!({
            "name": "thaicode_test",
            "description": "รันชุดทดสอบโค้ดไทยโค้ดในแซนด์บ็อกซ์ชั่วคราวแบบตัดเครือข่าย (Spotlighted output)",
            "annotations": { "readOnlyHint": true },
            "cacheHints": { "ttlMs": 5000, "cacheScope": "session" },
            "inputSchema": {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "additionalProperties": false,
                "properties": {
                    "source": { "type": "string" },
                    "path": { "type": "string" }
                }
            }
        }),
        json!({
            "name": "thaicode_doc_search",
            "description": "ค้นหาฟังก์ชันมาตรฐาน (8 โมดูล 57 ฟังก์ชัน) และรหัสข้อผิดพลาด E101–E899",
            "annotations": { "readOnlyHint": true, "idempotentHint": true },
            "cacheHints": { "ttlMs": 3600000, "cacheScope": "static" },
            "inputSchema": {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "additionalProperties": false,
                "required": ["query"],
                "properties": {
                    "query": { "type": "string", "description": "คำค้นหาภาษาไทย ชื่อโมดูล หรือรหัสข้อผิดพลาด" }
                }
            }
        }),
        json!({
            "name": "thaicode_context_select",
            "description": "คัดสรรบริบทโค้ดและโครงสร้างสัญลักษณ์จากไฟล์ .thc ภายใต้เกราะ Spotlighting 4 ชั้น",
            "annotations": { "readOnlyHint": true, "idempotentHint": true },
            "cacheHints": { "ttlMs": 15000, "cacheScope": "document" },
            "inputSchema": {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "additionalProperties": false,
                "required": ["path"],
                "properties": {
                    "path": { "type": "string", "description": "พาธสัมพัทธ์ภายในเวิร์กสเปซ" },
                    "max_bytes": { "type": "integer", "default": 16384 }
                }
            }
        }),
    ];

    if enable_dap_inspect {
        tools.push(json!({
            "name": "thaicode_dap_inspect",
            "description": "ตรวจสอบตัวแปรและนิพจน์แบบ Read-Only IR ผ่าน Opaque Handle UUIDv4 (ห้ามแก้ไขค่า E762)",
            "annotations": { "readOnlyHint": true, "idempotentHint": false },
            "cacheHints": { "ttlMs": 0, "cacheScope": "session" },
            "inputSchema": {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "additionalProperties": false,
                "required": ["action"],
                "properties": {
                    "action": { "type": "string", "enum": ["snapshot", "evaluate"] },
                    "source": { "type": "string" },
                    "path": { "type": "string" },
                    "handle": { "type": "string" },
                    "expr": { "type": "string" }
                }
            }
        }));
    }

    if policy.can_exec() {
        tools.push(json!({
            "name": "thaicode_run",
            "description": "รันโค้ดไทยโค้ดในแซนด์บ็อกซ์ (Opt-in เฉพาะเมื่อเปิด --allow-exec และไม่เปิด --readonly)",
            "annotations": { "readOnlyHint": false, "destructiveHint": false },
            "cacheHints": { "ttlMs": 0, "cacheScope": "none" },
            "inputSchema": {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "additionalProperties": false,
                "properties": {
                    "source": { "type": "string" },
                    "path": { "type": "string" }
                }
            }
        }));
    }

    tools
}

/// Deterministic SHA-256 fingerprint of the active MCP tool definitions (Tool Pinning `E840`).
pub fn compute_tools_manifest_sha256(tools: &[JsonValue]) -> String {
    let serialized = serde_json::to_string(tools).unwrap_or_default();
    let mut h = Sha256::new();
    h.update(serialized.as_bytes());
    h.finalize().iter().map(|b| format!("{:02x}", b)).collect()
}

/// Enforce JSON Schema 2020-12 `additionalProperties: false` at runtime (`E841`).
fn validate_allowed_keys(args: &JsonValue, allowed: &[&str]) -> Result<(), McpToolError> {
    let Some(obj) = args.as_object() else {
        return Err(McpToolError::invalid_params(
            "E841",
            "พารามิเตอร์คำขอ MCP ต้องเป็น JSON Object",
        ));
    };
    for key in obj.keys() {
        if !allowed.contains(&key.as_str()) {
            return Err(McpToolError::invalid_params(
                "E841",
                format!(
                    "พารามิเตอร์ \"{}\" ไม่อยู่ในสคีมาที่อนุญาต (additionalProperties: false)",
                    key
                ),
            ));
        }
    }
    Ok(())
}

fn load_source_arg(args: &JsonValue, policy: &PermissionPolicy) -> Result<(String, String), McpToolError> {
    if let Some(path_str) = args.get("path").and_then(|v| v.as_str()) {
        let safe_path = policy
            .validate_workspace_path(path_str)
            .map_err(|d| McpToolError::invalid_params(&d.code, d.message))?;
        let text = std::fs::read_to_string(&safe_path).map_err(|e| {
            McpToolError::invalid_params("E761", format!("ไม่สามารถอ่านไฟล์ \"{}\": {}", path_str, e))
        })?;
        return Ok((text, path_str.to_string()));
    }
    if let Some(src) = args.get("source").and_then(|v| v.as_str()) {
        return Ok((src.to_string(), String::from("<mcp-inline>.thc")));
    }
    Err(McpToolError::invalid_params(
        "E761",
        "ต้องระบุพารามิเตอร์ \"source\" หรือ \"path\" อย่างใดอย่างหนึ่ง",
    ))
}

fn execute_sandboxed(src: &str, name: &str, nonce: &str) -> Result<(JsonValue, u64), McpToolError> {
    let tmp_dir = std::env::temp_dir().join(format!("thc_mcp_run_{}", std::process::id()));
    let _ = std::fs::create_dir_all(&tmp_dir);
    let mut host = NativeHost::new(tmp_dir.clone(), NetPolicy::default(), Some(5.0), true);
    let mut vm = Vm::new(SecurityLimitsConfig::wasm_or_lsp_defaults());
    register_all_stdlib(&mut vm);

    let res = compile_source(src).and_then(|p| vm.execute_program(p, Some(name.to_string()), &mut host));
    let _ = std::fs::remove_dir_all(&tmp_dir);

    let fuel = vm.fuel_used;
    let spotlighted = shield_untrusted_output(&host.captured_stdout, nonce, DEFAULT_MAX_OUTPUT_BYTES);
    let val = match res {
        Ok(_) => json!({
            "ok": true,
            "exit_code": 0,
            "fuel_used": fuel,
            "spotlight": spotlighted,
            "diagnostics": []
        }),
        Err(d) => json!({
            "ok": false,
            "exit_code": d.exit_code().as_i32(),
            "fuel_used": fuel,
            "spotlight": spotlighted,
            "diagnostics": [redact_diagnostic(d)]
        }),
    };
    Ok((val, fuel))
}

pub fn dispatch_tool_call(
    tool_name: &str,
    args: &JsonValue,
    policy: &PermissionPolicy,
    session_nonce: &str,
    state: &mut McpSessionState,
) -> Result<JsonValue, McpToolError> {
    state.budget.reserve_call()?;

    let (result, fuel_used) = match tool_name {
        "thaicode_check" => {
            validate_allowed_keys(args, &["source", "path"])?;
            let (src, label) = load_source_arg(args, policy)?;
            let parsed = parse_source_collecting(&src);
            let mut diags = parsed.errors;
            if diags.is_empty() {
                let resolved = resolve_program(&parsed.arena);
                diags.extend(resolved.errors);
            }
            let safe_diags: Vec<Diagnostic> = diags.into_iter().map(redact_diagnostic).collect();
            let payload = json!({
                "ok": safe_diags.is_empty(),
                "target": label,
                "diagnostics": safe_diags,
                "cacheHints": { "ttlMs": 30000, "cacheScope": "document" }
            });
            (wrap_mcp_text_content(payload), 0u64)
        }
        "thaicode_fmt" => {
            validate_allowed_keys(args, &["source", "path", "max_width"])?;
            let (src, label) = load_source_arg(args, policy)?;
            let width = args
                .get("max_width")
                .and_then(|v| v.as_u64())
                .map(|w| w.clamp(40, 200) as usize)
                .unwrap_or(DEFAULT_MAX_WIDTH);
            let payload = match format_source(&src, width, EolPolicy::Lf) {
                Ok(fres) => {
                    let spotlight = shield_untrusted_output(&fres.formatted, session_nonce, DEFAULT_MAX_OUTPUT_BYTES);
                    json!({
                        "ok": true,
                        "target": label,
                        "changed": fres.changed,
                        "spotlight": spotlight,
                        "cacheHints": { "ttlMs": 30000, "cacheScope": "document" }
                    })
                }
                Err(d) => json!({
                    "ok": false,
                    "target": label,
                    "diagnostics": [redact_diagnostic(d)]
                }),
            };
            (wrap_mcp_text_content(payload), 0u64)
        }
        "thaicode_test" => {
            validate_allowed_keys(args, &["source", "path"])?;
            if state.effective_role() == AgentRole::Auditor || state.effective_role() == AgentRole::Writer {
                return Err(McpToolError::invalid_params(
                    "E763",
                    format!("บทบาท \"{}\" ไม่อนุญาตการรันโค้ดผ่าน thaicode_test (Hard Deny)", state.effective_role().as_str()),
                ));
            }
            let (src, label) = load_source_arg(args, policy)?;
            let (payload, fuel) = execute_sandboxed(&src, &label, session_nonce)?;
            (wrap_mcp_text_content(payload), fuel)
        }
        "thaicode_doc_search" => {
            validate_allowed_keys(args, &["query"])?;
            let query = args
                .get("query")
                .and_then(|v| v.as_str())
                .ok_or_else(|| McpToolError::invalid_params("E761", "ต้องระบุพารามิเตอร์ \"query\""))?;
            let q_nfc = tc_unicode::normalize_nfc(query).to_lowercase();
            let mut matches: Vec<JsonValue> = Vec::new();
            for &(m, f) in ALL_57_STDLIB_APIS {
                if m.to_lowercase().contains(&q_nfc) || f.to_lowercase().contains(&q_nfc) {
                    matches.push(json!({ "kind": "stdlib_api", "module": m, "function": f }));
                }
            }
            if q_nfc.starts_with('e') && q_nfc.len() == 4 && q_nfc[1..].bytes().all(|b| b.is_ascii_digit()) {
                let code_up = q_nfc.to_ascii_uppercase();
                matches.push(json!({
                    "kind": "error_code",
                    "code": code_up,
                    "doc_ref": format!("docs/ai/errors.md#{}", q_nfc)
                }));
            }
            let payload = json!({
                "ok": true,
                "query": query,
                "count": matches.len(),
                "matches": matches,
                "cacheHints": { "ttlMs": 3600000, "cacheScope": "static" }
            });
            (wrap_mcp_text_content(payload), 0u64)
        }
        "thaicode_context_select" => {
            validate_allowed_keys(args, &["path", "max_bytes"])?;
            let path_str = args
                .get("path")
                .and_then(|v| v.as_str())
                .ok_or_else(|| McpToolError::invalid_params("E761", "ต้องระบุพารามิเตอร์ \"path\""))?;
            let safe_path: PathBuf = policy
                .validate_workspace_path(path_str)
                .map_err(|d| McpToolError::invalid_params(&d.code, d.message))?;
            let raw = std::fs::read_to_string(&safe_path).map_err(|e| {
                McpToolError::invalid_params("E761", format!("อ่านไฟล์ \"{}\" ไม่สำเร็จ: {}", path_str, e))
            })?;
            let max_bytes = args
                .get("max_bytes")
                .and_then(|v| v.as_u64())
                .map(|b| (b as usize).min(DEFAULT_MAX_OUTPUT_BYTES))
                .unwrap_or(16_384);

            let mut symbols: Vec<JsonValue> = Vec::new();
            if let Ok(lexed) = tokenize(&raw) {
                for w in lexed.tokens.windows(2) {
                    if matches!(w[0].kind, TokenKind::Func | TokenKind::Let) && w[1].kind == TokenKind::Ident {
                        let safe_name = redact_secrets(&sanitize_terminal_text(&w[1].lexeme));
                        symbols.push(json!({
                            "kind": if w[0].kind == TokenKind::Func { "function" } else { "variable" },
                            "name": safe_name,
                            "line": w[1].span.line
                        }));
                    }
                }
            }
            let spotlight = shield_untrusted_output(&raw, session_nonce, max_bytes);
            let payload = json!({
                "ok": true,
                "path": path_str,
                "symbols": symbols,
                "spotlight": spotlight,
                "cacheHints": { "ttlMs": 15000, "cacheScope": "document" }
            });
            (wrap_mcp_text_content(payload), 0u64)
        }
        "thaicode_dap_inspect" => {
            if !state.dap_inspect_enabled() {
                return Err(McpToolError::invalid_params(
                    "E763",
                    "thaicode_dap_inspect ไม่ได้เปิดใช้งานในเซสชันนี้ (ใช้ --enable-dap-inspect หรือ --role=runner|auditor)",
                ));
            }
            validate_allowed_keys(args, &["action", "source", "path", "handle", "expr"])?;
            let action = args
                .get("action")
                .and_then(|v| v.as_str())
                .ok_or_else(|| McpToolError::invalid_params("E841", "ต้องระบุ action (snapshot หรือ evaluate)"))?;
            match action {
                "snapshot" => {
                    if state.effective_role() == AgentRole::Auditor {
                        return Err(McpToolError::invalid_params(
                            "E763",
                            "บทบาท auditor ห้ามสร้าง snapshot ใหม่ด้วยการรันโค้ด (Zero-Exec Hard Deny)",
                        ));
                    }
                    let (src, label) = load_source_arg(args, policy)?;
                    let tmp_dir = std::env::temp_dir().join(format!("thc_mcp_dap_{}", std::process::id()));
                    let _ = std::fs::create_dir_all(&tmp_dir);
                    let mut host = NativeHost::new(tmp_dir.clone(), NetPolicy::default(), Some(5.0), true);
                    let mut vm = Vm::new(SecurityLimitsConfig::wasm_or_lsp_defaults());
                    register_all_stdlib(&mut vm);
                    let exec_res = compile_source(&src).and_then(|p| vm.execute_program(p, Some(label), &mut host));
                    let _ = std::fs::remove_dir_all(&tmp_dir);

                    let mut globals = BTreeMap::new();
                    for (k, v) in vm.globals_snapshot() {
                        let safe_val = redact_secrets(&sanitize_terminal_text(&v));
                        globals.insert(k, safe_val);
                    }
                    let handle = state.next_uuid_v4(session_nonce);
                    let scope_keys: Vec<String> = globals
                        .keys()
                        .map(|k| redact_secrets(&sanitize_terminal_text(k)))
                        .collect();
                    state.inspect_handles.insert(
                        handle.clone(),
                        ReadOnlyInspectSnapshot {
                            locals: Vec::new(),
                            upvalues: Vec::new(),
                            module_globals: globals,
                        },
                    );
                    let payload = json!({
                        "ok": exec_res.is_ok(),
                        "handle": handle,
                        "readonly_ir": true,
                        "module_global_keys": scope_keys,
                        "fuel_used": vm.fuel_used
                    });
                    (wrap_mcp_text_content(payload), vm.fuel_used)
                }
                "evaluate" => {
                    let handle = args
                        .get("handle")
                        .and_then(|v| v.as_str())
                        .ok_or_else(|| McpToolError::invalid_params("E842", "ต้องระบุ handle (UUIDv4)"))?;
                    let expr = args
                        .get("expr")
                        .and_then(|v| v.as_str())
                        .ok_or_else(|| McpToolError::invalid_params("E841", "ต้องระบุ expr"))?;
                    let snap = state.inspect_handles.get(handle).ok_or_else(|| {
                        McpToolError::invalid_params(
                            "E842",
                            format!("ไม่พบหรือหมดอายุสำหรับ Opaque Handle \"{}\"", handle),
                        )
                    })?;
                    match evaluate_readonly_expr(expr, &snap.locals, &snap.upvalues, &snap.module_globals) {
                        Ok(val) => {
                            let safe_val = redact_secrets(&sanitize_terminal_text(&val));
                            let spotlight = shield_untrusted_output(&safe_val, session_nonce, 1024);
                            let payload = json!({
                                "ok": true,
                                "handle": handle,
                                "expr": expr,
                                "value": safe_val,
                                "spotlight": spotlight,
                                "readonly_ir": true
                            });
                            (wrap_mcp_text_content(payload), 0u64)
                        }
                        Err(ie) => {
                            return Err(McpToolError::invalid_params(ie.code(), ie.message()));
                        }
                    }
                }
                other => {
                    return Err(McpToolError::invalid_params(
                        "E841",
                        format!("ไม่รองรับ action \"{}\" (รองรับ snapshot หรือ evaluate)", other),
                    ));
                }
            }
        }
        "thaicode_run" => {
            validate_allowed_keys(args, &["source", "path"])?;
            if state.effective_role().hard_denies_exec() || !policy.can_exec() {
                return Err(McpToolError::invalid_params(
                    "E763",
                    "ปฏิเสธการเรียก thaicode_run: เซิร์ฟเวอร์ MCP ทำงานในโหมดอ่านอย่างเดียวหรือบทบาทไม่อนุญาต (Hard Deny)",
                ));
            }
            let (src, label) = load_source_arg(args, policy)?;
            let (payload, fuel) = execute_sandboxed(&src, &label, session_nonce)?;
            (wrap_mcp_text_content(payload), fuel)
        }
        other => {
            return Err(McpToolError::invalid_params(
                "E761",
                format!("ไม่รู้จักเครื่องมือ MCP \"{}\"", other),
            ));
        }
    };

    let out_bytes = serde_json::to_string(&result).map(|s| s.len() as u64).unwrap_or(0);
    state.budget.record_consumption(fuel_used, out_bytes)?;
    Ok(result)
}

fn wrap_mcp_text_content(payload: JsonValue) -> JsonValue {
    let text = serde_json::to_string(&payload).unwrap_or_else(|_| String::from("{}"));
    json!({
        "content": [{ "type": "text", "text": text }],
        "structuredContent": payload,
        "isError": false
    })
}
