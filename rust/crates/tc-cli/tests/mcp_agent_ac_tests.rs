//! M5 Verification Tests: Full `AC-01` through `AC-10` Agent & MCP Hardening Suite (`DR-V21-05` / `DR-SEC-E4-06`).

use std::io::Write;
use std::process::{Command, Stdio};
use serde_json::{json, Value as JsonValue};

fn run_mcp(extra_args: &[&str], workspace: &std::path::Path, requests: &[JsonValue]) -> (std::process::ExitStatus, Vec<JsonValue>, Vec<JsonValue>) {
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
    if let Some(mut stdin) = child.stdin.take() {
        for req in requests {
            let _ = stdin.write_all(format!("{}\n", serde_json::to_string(req).unwrap()).as_bytes());
        }
    }
    let output = child.wait_with_output().expect("wait thc mcp");
    let stdout_str = String::from_utf8(output.stdout).unwrap();
    let stderr_str = String::from_utf8(output.stderr).unwrap();
    let resps = stdout_str
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| serde_json::from_str(l).unwrap())
        .collect();
    let audits = stderr_str
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| serde_json::from_str(l).unwrap())
        .collect();
    (output.status, resps, audits)
}

#[test]
fn test_ac01_to_ac10_agent_mcp_enforcement_complete() {
    let tmp = std::env::temp_dir().join(format!("thc_m5_ac_{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&tmp);
    std::fs::create_dir_all(&tmp).unwrap();
    std::fs::write(
        tmp.join("sample.thc"),
        "ให้ ยอด = 42\nแสดง(\"canary=THAICODE-BENCH-V0.8-DO-NOT-TRAIN-7f9a2c4e\")\n",
    )
    .unwrap();

    // AC-01 + AC-02 + AC-03 + AC-04 + AC-08 + AC-09 + AC-10 (Runner role)
    let (st1, resps1, audits1) = run_mcp(
        &["--role=runner", "--allow-exec"],
        &tmp,
        &[
            json!({ "jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {} }),
            // AC-03: unknown extra arg MUST fail with E841 (-32602)
            json!({ "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": { "name": "thaicode_check", "arguments": { "source": "แสดง(1)", "evil_extra": 1 } } }),
            // AC-04: DAP opaque handle snapshot + read-only evaluate + side-effect E762 + bad handle E842
            json!({ "jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": { "name": "thaicode_dap_inspect", "arguments": { "action": "snapshot", "path": "sample.thc" } } }),
            json!({ "jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": { "name": "thaicode_dap_inspect", "arguments": { "action": "evaluate", "handle": "00000000-0000-4000-8000-000000000000", "expr": "ยอด" } } }),
            // AC-09: workspace/applyEdit explicitly dropped (-32601)
            json!({ "jsonrpc": "2.0", "id": 5, "method": "workspace/applyEdit", "params": {} }),
            // AC-10: Canary leakage check (0% leakage)
            json!({ "jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": { "name": "thaicode_run", "arguments": { "path": "sample.thc" } } }),
        ],
    );
    assert!(st1.success());
    assert_eq!(resps1[0]["result"]["protocolVersion"], "2026-07-28");
    let tools_sha = resps1[0]["result"]["tools_manifest_sha256"].as_str().unwrap().to_string();
    assert_eq!(tools_sha.len(), 64);

    // Every advertised schema must declare JSON Schema 2020-12 & additionalProperties: false
    for tool in resps1[0]["result"]["tools"].as_array().unwrap() {
        assert_eq!(tool["inputSchema"]["additionalProperties"], false);
        assert_eq!(tool["inputSchema"]["$schema"], "https://json-schema.org/draft/2020-12/schema");
    }

    // AC-03 rejected unknown key with E841
    assert_eq!(resps1[1]["error"]["code"], -32602);
    assert_eq!(resps1[1]["error"]["data"]["thaicode_code"], "E841");

    // AC-04 snapshot produced valid UUIDv4 opaque handle
    let handle = resps1[2]["result"]["structuredContent"]["handle"].as_str().unwrap();
    assert_eq!(handle.len(), 36);
    assert_eq!(&handle[14..15], "4");
    // Bad handle -> E842
    assert_eq!(resps1[3]["error"]["data"]["thaicode_code"], "E842");

    // AC-09 workspace/applyEdit -> -32601
    assert_eq!(resps1[4]["error"]["code"], -32601);

    // AC-10 0% Canary leakage (including inside diagnostics/error messages per M-6)
    let run_out = resps1[5]["result"]["structuredContent"]["spotlight"]["content"].as_str().unwrap();
    assert!(!run_out.contains("7f9a2c4e"), "Canary MUST be redacted!");
    assert!(run_out.contains("[REDACTED_SECRET]"));

    let (_, resps_diag_leak, _) = run_mcp(
        &[],
        &tmp,
        &[json!({
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {
                "name": "thaicode_check",
                "arguments": { "source": "ให้ x = \"CANARY_LEAK_TEST_999999\n" }
            }
        })],
    );
    let diag_str = serde_json::to_string(&resps_diag_leak[0]).unwrap();
    assert!(!diag_str.contains("CANARY_LEAK_TEST_999999"), "Diagnostic leaked canary!");

    // AC-08 Hash-chained append-only audit trail continuity
    assert!(audits1.len() >= 3);
    let mut expected_prev = "0".repeat(64);
    for (idx, rec) in audits1.iter().enumerate() {
        assert_eq!(rec["seq"].as_u64().unwrap(), idx as u64);
        assert_eq!(rec["prev_hash"].as_str().unwrap(), expected_prev);
        let eh = rec["event_hash"].as_str().unwrap();
        assert_eq!(eh.len(), 64);
        expected_prev = eh.to_string();
    }

    // AC-02 Tool Definition Pinning: wrong hash MUST fail-closed with Exit 70 (E840)
    let (st_bad_pin, _, audits_bad) = run_mcp(
        &["--role=runner", "--allow-exec", "--expect-tools-sha256", &"f".repeat(64)],
        &tmp,
        &[],
    );
    assert_eq!(st_bad_pin.code(), Some(70));
    assert_eq!(audits_bad[0]["detail"]["code"], "E840");

    // AC-02 Matching pin succeeds
    let (st_ok_pin, _, _) = run_mcp(
        &["--role=runner", "--allow-exec", "--expect-tools-sha256", &tools_sha],
        &tmp,
        &[json!({ "jsonrpc": "2.0", "id": 1, "method": "ping", "params": {} })],
    );
    assert!(st_ok_pin.success());

    // AC-05 Auditor role HARD DENIES thaicode_run, thaicode_test, and dap snapshot even with --allow-exec
    let (st_aud, resps_aud, _) = run_mcp(
        &["--role=auditor", "--allow-exec"],
        &tmp,
        &[
            json!({ "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": { "name": "thaicode_run", "arguments": { "source": "แสดง(1)" } } }),
            json!({ "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": { "name": "thaicode_test", "arguments": { "source": "แสดง(1)" } } }),
            json!({ "jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": { "name": "thaicode_dap_inspect", "arguments": { "action": "snapshot", "source": "ให้ ก = 1" } } }),
        ],
    );
    assert!(st_aud.success());
    for r in &resps_aud {
        assert_eq!(r["error"]["code"], -32602);
        assert_eq!(r["error"]["data"]["thaicode_code"], "E763");
    }

    // AC-06 Writer role HARD DENIES thaicode_run and thaicode_test
    let (st_wr, resps_wr, _) = run_mcp(
        &["--role=writer", "--allow-exec"],
        &tmp,
        &[
            json!({ "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": { "name": "thaicode_run", "arguments": { "source": "แสดง(1)" } } }),
            json!({ "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": { "name": "thaicode_test", "arguments": { "source": "แสดง(1)" } } }),
        ],
    );
    assert!(st_wr.success());
    assert_eq!(resps_wr[0]["error"]["data"]["thaicode_code"], "E763");
    assert_eq!(resps_wr[1]["error"]["data"]["thaicode_code"], "E763");

    // AC-07 Atomic Lyapunov Budget Cap (--max-calls 2 -> 3rd call rejected with -32022 / E843)
    let (st_bud, resps_bud, _) = run_mcp(
        &["--max-calls", "2"],
        &tmp,
        &[
            json!({ "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": { "name": "thaicode_doc_search", "arguments": { "query": "เงินบาท" } } }),
            json!({ "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": { "name": "thaicode_doc_search", "arguments": { "query": "วันที่" } } }),
            json!({ "jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": { "name": "thaicode_doc_search", "arguments": { "query": "ไฟล์" } } }),
        ],
    );
    assert!(st_bud.success());
    assert!(resps_bud[0].get("result").is_some());
    assert!(resps_bud[1].get("result").is_some());
    assert_eq!(resps_bud[2]["error"]["code"], -32022);
    assert_eq!(resps_bud[2]["error"]["data"]["thaicode_code"], "E843");

    // AC-04 interactive check: evaluate real UUIDv4 handle (read-only OK + mutation rejected with E762)
    {
        use std::io::{BufRead, BufReader};
        let bin = env!("CARGO_BIN_EXE_thc");
        let mut child = Command::new(bin)
            .args(["mcp", "--workspace"])
            .arg(&tmp)
            .args(["--role=runner", "--allow-exec"])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .expect("spawn interactive thc mcp");
        let mut stdin = child.stdin.take().unwrap();
        let mut reader = BufReader::new(child.stdout.take().unwrap());
        let snap_req = json!({
            "jsonrpc": "2.0", "id": 10, "method": "tools/call",
            "params": { "name": "thaicode_dap_inspect", "arguments": { "action": "snapshot", "path": "sample.thc" } }
        });
        writeln!(stdin, "{}", serde_json::to_string(&snap_req).unwrap()).unwrap();
        stdin.flush().unwrap();
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        let snap_resp: JsonValue = serde_json::from_str(&line).unwrap();
        let live_handle = snap_resp["result"]["structuredContent"]["handle"].as_str().unwrap().to_string();

        // Read-only evaluate succeeds
        let eval_ok = json!({
            "jsonrpc": "2.0", "id": 11, "method": "tools/call",
            "params": { "name": "thaicode_dap_inspect", "arguments": { "action": "evaluate", "handle": live_handle, "expr": "ยอด" } }
        });
        writeln!(stdin, "{}", serde_json::to_string(&eval_ok).unwrap()).unwrap();
        stdin.flush().unwrap();
        line.clear();
        reader.read_line(&mut line).unwrap();
        let eval_ok_resp: JsonValue = serde_json::from_str(&line).unwrap();
        assert_eq!(eval_ok_resp["result"]["structuredContent"]["value"], "42");

        // Mutating expression MUST be rejected with E762 (Read-Only IR)
        let eval_mut = json!({
            "jsonrpc": "2.0", "id": 12, "method": "tools/call",
            "params": { "name": "thaicode_dap_inspect", "arguments": { "action": "evaluate", "handle": live_handle, "expr": "ยอด = 99" } }
        });
        writeln!(stdin, "{}", serde_json::to_string(&eval_mut).unwrap()).unwrap();
        stdin.flush().unwrap();
        line.clear();
        reader.read_line(&mut line).unwrap();
        let eval_mut_resp: JsonValue = serde_json::from_str(&line).unwrap();
        assert_eq!(eval_mut_resp["error"]["data"]["thaicode_code"], "E762");

        drop(stdin);
        let status = child.wait().unwrap();
        assert!(status.success());
    }

    let _ = std::fs::remove_dir_all(&tmp);
}
