//! Dual-Era MCP JSON-RPC 2.0 `stdio` Server (`2026-07-28` + `2025-11-25`, Local `stdio` ONLY, `M5`).
//!
//! - `stdout`: strictly UTF-8 No-BOM `\n`-delimited JSON-RPC frames (NO `\r\n`, NO banners)
//! - `stderr`: clean ANSI-free hash-chained JSON audit trail (`prev_hash` -> `event_hash`)
//! - Tool Definition SHA-256 Pinning (`--expect-tools-sha256` -> Fail-Closed Exit `70` / `E840`)
//! - Role Hard-Deny (`--role=writer|runner|auditor`), Lyapunov Atomic Budget Caps (`E843`)
//! - Strictly drops `Roots`, `Sampling`, and `notifications/message`.

use std::io::{self, BufRead, BufReader, Write};
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};
use ring::rand::{SecureRandom, SystemRandom};
use serde_json::{json, Value as JsonValue};
use sha2::{Digest, Sha256};
use tc_core::{ExitCode, TOOL_VERSION};
use tc_service::policy::PermissionPolicy;
use tc_service::spotlight::generate_session_nonce;

use crate::mcp::tools::{
    compute_tools_manifest_sha256, dispatch_tool_call, list_tools_schema, AgentRole,
    McpSessionState, SessionBudget,
};

struct HashChainedAudit {
    seq: u64,
    prev_hash: String,
}

impl HashChainedAudit {
    fn new() -> Self {
        Self {
            seq: 0,
            prev_hash: "0".repeat(64),
        }
    }

    fn emit(&mut self, event: &str, detail: JsonValue) {
        let ts_ms = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_millis() as u64)
            .unwrap_or(0);
        let detail_str = serde_json::to_string(&detail).unwrap_or_else(|_| String::from("{}"));
        let mut h = Sha256::new();
        h.update(self.seq.to_le_bytes());
        h.update(ts_ms.to_le_bytes());
        h.update(self.prev_hash.as_bytes());
        h.update(event.as_bytes());
        h.update(detail_str.as_bytes());
        let event_hash: String = h.finalize().iter().map(|b| format!("{:02x}", b)).collect();

        let rec = json!({
            "seq": self.seq,
            "ts_ms": ts_ms,
            "subsystem": "thaicode-mcp",
            "event": event,
            "prev_hash": self.prev_hash,
            "event_hash": event_hash,
            "detail": detail
        });
        self.prev_hash = event_hash;
        self.seq = self.seq.saturating_add(1);

        let mut err = io::stderr().lock();
        let _ = err.write_all(rec.to_string().as_bytes());
        let _ = err.write_all(b"\n");
        let _ = err.flush();
    }
}

fn write_ndjson_stdout(val: &JsonValue) -> io::Result<()> {
    let mut out = io::stdout().lock();
    let s = serde_json::to_string(val).unwrap_or_else(|_| String::from("{}"));
    out.write_all(s.as_bytes())?;
    out.write_all(b"\n")?; // Strictly LF (`\n`), zero `\r\n`, zero BOM
    out.flush()
}

pub fn run_mcp_cli(args: &[String]) -> ExitCode {
    let mut audit = HashChainedAudit::new();
    let mut workspace = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    let mut readonly_explicit = false;
    let mut allow_exec = false;
    let mut deny_exec = false;
    let mut enable_dap_inspect = false;
    let mut role: Option<AgentRole> = None;
    let mut expect_tools_sha256: Option<String> = None;
    let mut budget = SessionBudget::default();
    let mut deny_paths: Vec<String> = Vec::new();
    let mut i = 0usize;

    while i < args.len() {
        let a = args[i].as_str();
        if let Some(r_str) = a.strip_prefix("--role=") {
            match AgentRole::parse(r_str) {
                Some(r) => role = Some(r),
                None => {
                    audit.emit("invalid_role", json!({ "role": r_str }));
                    return ExitCode::UsageError;
                }
            }
            i = i.saturating_add(1);
            continue;
        }
        match a {
            "--workspace" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                workspace = PathBuf::from(&args[i]);
            }
            "--role" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                match AgentRole::parse(&args[i]) {
                    Some(r) => role = Some(r),
                    None => {
                        audit.emit("invalid_role", json!({ "role": args[i] }));
                        return ExitCode::UsageError;
                    }
                }
            }
            "--expect-tools-sha256" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                expect_tools_sha256 = Some(args[i].to_ascii_lowercase());
            }
            "--max-calls" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                match args[i].parse::<u64>() {
                    Ok(v) if v > 0 => budget.max_calls = v,
                    _ => return ExitCode::UsageError,
                }
            }
            "--max-total-fuel" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                match args[i].parse::<u64>() {
                    Ok(v) if v > 0 => budget.max_total_fuel = v,
                    _ => return ExitCode::UsageError,
                }
            }
            "--max-total-bytes" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                match args[i].parse::<u64>() {
                    Ok(v) if v > 0 => budget.max_total_output_bytes = v,
                    _ => return ExitCode::UsageError,
                }
            }
            "--enable-dap-inspect" => {
                enable_dap_inspect = true;
            }
            "--readonly" => {
                readonly_explicit = true;
            }
            "--allow-exec" => {
                allow_exec = true;
            }
            "--deny-exec" => {
                deny_exec = true;
            }
            "--deny-path" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                deny_paths.push(args[i].clone());
            }
            "--stdio" => {}
            other if other.starts_with("--http") || other.starts_with("--host") || other.starts_with("--port") => {
                audit.emit("rejected_http_transport", json!({ "flag": other }));
                return ExitCode::UsageError;
            }
            other => {
                audit.emit("unknown_flag", json!({ "flag": other }));
                return ExitCode::UsageError;
            }
        }
        i = i.saturating_add(1);
    }

    let eff_role = role.unwrap_or(AgentRole::Default);
    let mut policy = PermissionPolicy::mcp_default(workspace);
    policy.allow_exec = allow_exec && !eff_role.hard_denies_exec();
    policy.deny_exec = deny_exec || eff_role.hard_denies_exec();
    policy.readonly = readonly_explicit || !policy.allow_exec || eff_role == AgentRole::Auditor;
    policy.deny_paths = deny_paths;

    let mut session_state = McpSessionState {
        role,
        enable_dap_inspect,
        budget,
        ..McpSessionState::default()
    };

    let active_tools = list_tools_schema(&policy, session_state.dap_inspect_enabled());
    let tools_manifest_sha256 = compute_tools_manifest_sha256(&active_tools);

    // Tool Definition SHA-256 Pinning Gate (E840, Fail-Closed Exit 70)
    if let Some(expected) = &expect_tools_sha256 {
        if expected != &tools_manifest_sha256 {
            audit.emit(
                "tool_pin_mismatch",
                json!({
                    "code": "E840",
                    "expected_sha256": expected,
                    "actual_sha256": tools_manifest_sha256
                }),
            );
            return ExitCode::InternalError;
        }
    }

    let mut rand_bytes = [0u8; 16];
    let csprng = SystemRandom::new();
    let session_nonce = if csprng.fill(&mut rand_bytes).is_ok() {
        let hex: String = rand_bytes.iter().map(|b| format!("{:02x}", b)).collect();
        format!("<<<THC_UNTRUSTED_{}>>>", hex)
    } else {
        let seed = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos() as u64)
            .unwrap_or(0)
            ^ (std::process::id() as u64);
        generate_session_nonce(seed)
    };

    audit.emit(
        "server_start",
        json!({
            "version": TOOL_VERSION,
            "transport": "stdio",
            "role": eff_role.as_str(),
            "readonly": policy.readonly,
            "can_exec": policy.can_exec(),
            "dap_inspect": session_state.dap_inspect_enabled(),
            "tools_manifest_sha256": tools_manifest_sha256,
            "supported_eras": ["2026-07-28", "2025-11-25"]
        }),
    );

    let stdin = io::stdin();
    let mut reader = BufReader::new(stdin.lock());
    let mut line = String::new();

    loop {
        line.clear();
        match reader.read_line(&mut line) {
            Ok(0) => break, // Clean EOF teardown
            Ok(_) => {}
            Err(e) => {
                audit.emit("stdin_read_error", json!({ "error": e.to_string() }));
                break;
            }
        }
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let req: JsonValue = match serde_json::from_str(trimmed) {
            Ok(v) => v,
            Err(e) => {
                let err_resp = json!({
                    "jsonrpc": "2.0",
                    "id": null,
                    "error": { "code": -32700, "message": format!("Parse error: {}", e) }
                });
                let _ = write_ndjson_stdout(&err_resp);
                continue;
            }
        };

        let id = req.get("id").cloned();
        let method = req.get("method").and_then(|v| v.as_str()).unwrap_or("");
        let params = req.get("params").cloned().unwrap_or(JsonValue::Null);

        if id.is_none() {
            if method == "notifications/initialized" || method == "notifications/cancelled" {
                audit.emit("notification", json!({ "method": method }));
            }
            continue;
        }
        let req_id = id.unwrap();

        let resp = match method {
            // Era 2026-07-28: Stateless single-shot discovery with cacheHints & Tool Pinning SHA-256
            "server/discover" => {
                json!({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2026-07-28",
                        "stateless": true,
                        "role": eff_role.as_str(),
                        "tools_manifest_sha256": tools_manifest_sha256,
                        "serverInfo": { "name": "thaicode-mcp", "version": TOOL_VERSION },
                        "capabilities": { "tools": { "listChanged": false } },
                        "tools": active_tools
                    }
                })
            }
            // Era 2025-11-25: Standard stateful MCP initialize
            "initialize" => {
                let requested = params
                    .get("protocolVersion")
                    .and_then(|v| v.as_str())
                    .unwrap_or("2025-11-25");
                let negotiated = if requested == "2026-07-28" {
                    "2026-07-28"
                } else {
                    "2025-11-25"
                };
                json!({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": negotiated,
                        "role": eff_role.as_str(),
                        "tools_manifest_sha256": tools_manifest_sha256,
                        "serverInfo": { "name": "thaicode-mcp", "version": TOOL_VERSION },
                        "capabilities": { "tools": { "listChanged": false } }
                    }
                })
            }
            "ping" => {
                json!({ "jsonrpc": "2.0", "id": req_id, "result": {} })
            }
            "tools/list" => {
                json!({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools_manifest_sha256": tools_manifest_sha256,
                        "tools": active_tools
                    }
                })
            }
            "tools/call" => {
                let name = params.get("name").and_then(|v| v.as_str()).unwrap_or("");
                let args = params.get("arguments").cloned().unwrap_or_else(|| json!({}));
                audit.emit("tool_call", json!({ "tool": name, "role": eff_role.as_str() }));
                match dispatch_tool_call(name, &args, &policy, &session_nonce, &mut session_state) {
                    Ok(result) => json!({ "jsonrpc": "2.0", "id": req_id, "result": result }),
                    Err(e) => {
                        audit.emit(
                            "tool_denied",
                            json!({ "tool": name, "rpc_code": e.rpc_code, "data": e.data }),
                        );
                        json!({
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": { "code": e.rpc_code, "message": e.message, "data": e.data }
                        })
                    }
                }
            }
            // Explicitly dropped capabilities per DR-V200-20 & DR-V21-05
            "roots/list" | "sampling/createMessage" | "logging/setLevel" | "workspace/applyEdit" => {
                json!({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {
                        "code": -32601,
                        "message": format!("เมธอด \"{}\" ถูกปิดใช้งานเพื่อความปลอดภัย (DR-V200-20 / DR-V21-05)", method)
                    }
                })
            }
            _ => {
                json!({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": { "code": -32601, "message": format!("Method not found: {}", method) }
                })
            }
        };

        if let Err(e) = write_ndjson_stdout(&resp) {
            audit.emit("stdout_write_error", json!({ "error": e.to_string() }));
            break;
        }
    }

    audit.emit("server_stop", json!({ "reason": "eof" }));
    ExitCode::Ok
}
