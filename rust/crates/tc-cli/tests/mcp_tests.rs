//! End-to-End Dual-Era & Security Penetration Tests for `thc mcp` (DR-V200-20).

use std::io::Write;
use std::process::{Command, Stdio};
use serde_json::{json, Value as JsonValue};

fn run_mcp_session(extra_args: &[&str], workspace: &std::path::Path, requests: &[JsonValue]) -> (Vec<JsonValue>, Vec<u8>, Vec<u8>) {
    let bin = env!("CARGO_BIN_EXE_thc");
    let mut cmd = Command::new(bin);
    cmd.arg("mcp")
        .arg("--workspace")
        .arg(workspace)
        .args(extra_args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let mut child = cmd.spawn().expect("spawn thc mcp");
    {
        let mut stdin = child.stdin.take().unwrap();
        for req in requests {
            let line = format!("{}\n", serde_json::to_string(req).unwrap());
            stdin.write_all(line.as_bytes()).unwrap();
        }
    }
    let output = child.wait_with_output().expect("wait thc mcp");
    assert!(output.status.success(), "thc mcp failed: {:?}", output.status);

    // Clean stdout invariants: NO UTF-8 BOM, NO `\r\n`, every line is valid JSON
    assert!(!output.stdout.starts_with(&[0xEF, 0xBB, 0xBF]), "stdout must have NO BOM");
    assert!(!output.stdout.windows(2).any(|w| w == b"\r\n"), "stdout must have NO CRLF");
    // Clean stderr invariants: NO ANSI escape sequences
    assert!(!output.stderr.contains(&0x1B), "stderr audit log must have NO ANSI escapes");

    let stdout_str = String::from_utf8(output.stdout.clone()).expect("valid UTF-8 stdout");
    let responses: Vec<JsonValue> = stdout_str
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| serde_json::from_str(l).expect("valid JSON line"))
        .collect();
    (responses, output.stdout, output.stderr)
}

#[test]
fn test_mcp_dual_era_readonly_and_penetration_defense() {
    let tmp = std::env::temp_dir().join(format!("thc_mcp_test_{}", std::process::id()));
    let _ = std::fs::create_dir_all(&tmp);
    std::fs::write(tmp.join("demo.thc"), "นิยาม บวก(ก, ข)\n    คืนค่า ก + ข\nจบ\nแสดง(บวก(2, 3))\n").unwrap();
    std::fs::write(tmp.join(".env"), "SECRET_KEY=sk-topsecret1234567890\n").unwrap();
    std::fs::write(tmp.join("credentials.json"), r#"{"api_key":"AIzaSecret123456789"}"#).unwrap();

    let requests = vec![
        // 1. Era 2026-07-28 stateless `server/discover`
        json!({ "jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {} }),
        // 2. Era 2025-11-25 stateful `initialize` + `tools/list`
        json!({ "jsonrpc": "2.0", "id": 2, "method": "initialize", "params": { "protocolVersion": "2025-11-25" } }),
        json!({ "jsonrpc": "2.0", "method": "notifications/initialized" }),
        json!({ "jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {} }),
        // 3. Dropped capabilities (`roots/list`, `sampling/createMessage`) -> -32601
        json!({ "jsonrpc": "2.0", "id": 4, "method": "roots/list", "params": {} }),
        json!({ "jsonrpc": "2.0", "id": 5, "method": "sampling/createMessage", "params": {} }),
        // 4. Default read-only: calling `thaicode_run` directly MUST be rejected (-32602)
        json!({ "jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": { "name": "thaicode_run", "arguments": { "source": "แสดง(1)" } } }),
        // 5. Penetration tests: traversal, Windows device CON/NUL, .env, credentials.json -> ALL -32602!
        json!({ "jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": { "name": "thaicode_context_select", "arguments": { "path": "../../Windows/win.ini" } } }),
        json!({ "jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": { "name": "thaicode_context_select", "arguments": { "path": "CON.thc" } } }),
        json!({ "jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": { "name": "thaicode_context_select", "arguments": { "path": "NUL" } } }),
        json!({ "jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": { "name": "thaicode_context_select", "arguments": { "path": ".env" } } }),
        json!({ "jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": { "name": "thaicode_context_select", "arguments": { "path": "credentials.json" } } }),
        // 6. Legitimate core tools: check, fmt, doc_search, context_select
        json!({ "jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": { "name": "thaicode_check", "arguments": { "path": "demo.thc" } } }),
        json!({ "jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": { "name": "thaicode_doc_search", "arguments": { "query": "เงินบาท" } } }),
        json!({ "jsonrpc": "2.0", "id": 14, "method": "tools/call", "params": { "name": "thaicode_context_select", "arguments": { "path": "demo.thc" } } }),
    ];

    let (resps, _, stderr_bytes) = run_mcp_session(&[], &tmp, &requests);
    assert_eq!(resps.len(), 14);

    // 1. 2026-07-28 discovery returns 5 core tools (NO thaicode_run) with cacheHints
    assert_eq!(resps[0]["result"]["protocolVersion"], "2026-07-28");
    assert_eq!(resps[0]["result"]["stateless"], true);
    let tools_disc = resps[0]["result"]["tools"].as_array().unwrap();
    assert_eq!(tools_disc.len(), 5);
    assert!(tools_disc[0]["cacheHints"]["ttlMs"].as_u64().unwrap() > 0);

    // 2. 2025-11-25 initialize & tools/list
    assert_eq!(resps[1]["result"]["protocolVersion"], "2025-11-25");
    assert_eq!(resps[2]["result"]["tools"].as_array().unwrap().len(), 5);

    // 3. Dropped Roots & Sampling -> -32601
    assert_eq!(resps[3]["error"]["code"], -32601);
    assert_eq!(resps[4]["error"]["code"], -32601);

    // 4. Read-only `thaicode_run` -> -32602
    assert_eq!(resps[5]["error"]["code"], -32602);

    // 5. All 5 penetration attempts -> -32602
    for idx in 6..=10 {
        assert_eq!(resps[idx]["error"]["code"], -32602, "penetration idx {} must fail -32602: {:?}", idx, resps[idx]);
    }

    // 6. Legitimate tools succeed with spotlighting
    assert_eq!(resps[11]["result"]["structuredContent"]["ok"], true);
    assert!(resps[12]["result"]["structuredContent"]["count"].as_u64().unwrap() >= 5);
    assert_eq!(resps[13]["result"]["structuredContent"]["spotlight"]["untrusted_output"], true);
    assert!(resps[13]["result"]["structuredContent"]["spotlight"]["content"].as_str().unwrap().contains("<<<THC_UNTRUSTED_"));

    // Verify stderr audit JSON lines are well-formed
    let stderr_str = String::from_utf8(stderr_bytes).unwrap();
    assert!(stderr_str.contains("server_start"));
    assert!(stderr_str.contains("tool_denied"));

    let _ = std::fs::remove_dir_all(&tmp);
}

#[test]
fn test_mcp_allow_exec_spotlighting_redacts_secrets_and_readonly_overrides() {
    let tmp = std::env::temp_dir().join(format!("thc_mcp_exec_{}", std::process::id()));
    let _ = std::fs::create_dir_all(&tmp);

    // A. `--readonly --allow-exec`: `--readonly` MUST override `--allow-exec`!
    let (resps_ro, _, _) = run_mcp_session(
        &["--readonly", "--allow-exec"],
        &tmp,
        &[json!({ "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": { "name": "thaicode_run", "arguments": { "source": "แสดง(1)" } } })],
    );
    assert_eq!(resps_ro[0]["error"]["code"], -32602);

    // B. `--allow-exec` alone: exposes 6 tools, executes safely, strips ANSI & redacts secret token!
    let src = "แสดง(\"สวัสดี token=sk-secret999999999\")\n";
    let (resps_exec, _, _) = run_mcp_session(
        &["--allow-exec"],
        &tmp,
        &[
            json!({ "jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {} }),
            json!({ "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": { "name": "thaicode_run", "arguments": { "source": src } } }),
        ],
    );
    assert_eq!(resps_exec[0]["result"]["tools"].as_array().unwrap().len(), 6);
    let content = resps_exec[1]["result"]["structuredContent"]["spotlight"]["content"]
        .as_str()
        .unwrap();
    assert!(content.contains("สวัสดี"));
    assert!(content.contains("[REDACTED_SECRET]"));
    assert!(!content.contains("sk-secret999999999"));

    // C. Reject `--http` / `0.0.0.0` transport (Local stdio ONLY -> Exit 64)
    let bin = env!("CARGO_BIN_EXE_thc");
    let st = Command::new(bin).args(["mcp", "--http", "0.0.0.0:9000"]).status().unwrap();
    assert_eq!(st.code(), Some(64));

    let _ = std::fs::remove_dir_all(&tmp);
}
