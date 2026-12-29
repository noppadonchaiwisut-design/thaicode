//! Live End-to-End Subprocess Protocol Tests for `thc lsp` (LSP 3.17) and `thc dap` (DAP) over `stdio`.

use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};
use serde_json::{json, Value as JsonValue};

fn write_framed<W: Write>(w: &mut W, msg: &JsonValue) {
    let body = serde_json::to_vec(msg).unwrap();
    let header = format!("Content-Length: {}\r\n\r\n", body.len());
    w.write_all(header.as_bytes()).unwrap();
    w.write_all(&body).unwrap();
    w.flush().unwrap();
}

fn read_framed<R: BufRead>(r: &mut R) -> JsonValue {
    let mut len: Option<usize> = None;
    let mut line = String::new();
    loop {
        line.clear();
        let n = r.read_line(&mut line).unwrap();
        assert!(n > 0, "unexpected EOF on framed stdio stream");
        let trimmed = line.trim_end_matches(['\r', '\n']);
        if trimmed.is_empty() {
            if len.is_some() {
                break;
            }
            continue;
        }
        if let Some((k, v)) = trimmed.split_once(':') {
            if k.trim().eq_ignore_ascii_case("content-length") {
                len = v.trim().parse().ok();
            }
        }
    }
    let mut buf = vec![0u8; len.unwrap()];
    r.read_exact(&mut buf).unwrap();
    serde_json::from_slice(&buf).unwrap()
}

#[test]
fn test_lsp_317_full_lifecycle_thai_utf16_and_pre_init_guard() {
    let bin = env!("CARGO_BIN_EXE_thc");
    let mut child = Command::new(bin)
        .arg("lsp")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("spawn thc lsp");

    let mut stdin = child.stdin.take().unwrap();
    let mut stdout = BufReader::new(child.stdout.take().unwrap());

    // 1. Pre-initialize request MUST return JSON-RPC -32002 (ServerNotInitialized)
    write_framed(
        &mut stdin,
        &json!({ "jsonrpc": "2.0", "id": 1, "method": "textDocument/hover", "params": {} }),
    );
    let resp_pre = read_framed(&mut stdout);
    assert_eq!(resp_pre["id"], 1);
    assert_eq!(resp_pre["error"]["code"], -32002);

    // 2. initialize -> lowercase "utf-16" default + ASCII-only completion triggers
    write_framed(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "initialize",
            "params": { "processId": null, "rootUri": null, "capabilities": {} }
        }),
    );
    let resp_init = read_framed(&mut stdout);
    assert_eq!(resp_init["id"], 2);
    assert_eq!(resp_init["result"]["capabilities"]["positionEncoding"], "utf-16");
    let triggers = resp_init["result"]["capabilities"]["completionProvider"]["triggerCharacters"]
        .as_array()
        .unwrap();
    for t in triggers {
        assert!(t.as_str().unwrap().is_ascii(), "triggerCharacters MUST NOT contain Thai Mn marks");
    }

    write_framed(&mut stdin, &json!({ "jsonrpc": "2.0", "method": "initialized", "params": {} }));

    // 3. didOpen with Thai code + emoji + Thai digit quickfix (E104) -> publishDiagnostics
    let uri = "file:///C:/workspace/ทดสอบ.thc";
    let src_bad = "ให้ ราคา = ๑๐\nแสดง(ราคา)\n";
    write_framed(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "method": "textDocument/didOpen",
            "params": {
                "textDocument": {
                    "uri": uri,
                    "languageId": "thaicode",
                    "version": 1,
                    "text": src_bad
                }
            }
        }),
    );
    let diag_notif = read_framed(&mut stdout);
    assert_eq!(diag_notif["method"], "textDocument/publishDiagnostics");
    let diags = diag_notif["params"]["diagnostics"].as_array().unwrap();
    assert!(!diags.is_empty());
    assert_eq!(diags[0]["code"], "E104");

    // 4. codeAction offers MachineApplicable QuickFix for E104 ("10")
    write_framed(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "textDocument/codeAction",
            "params": {
                "textDocument": { "uri": uri },
                "range": { "start": { "line": 0, "character": 0 }, "end": { "line": 0, "character": 15 } },
                "context": { "diagnostics": [] }
            }
        }),
    );
    let resp_ca = read_framed(&mut stdout);
    assert_eq!(resp_ca["id"], 3);
    assert!(!resp_ca["result"].as_array().unwrap().is_empty());

    // 5. didChange to clean Thai program -> 0 diagnostics, hover, definition, semanticTokens, formatting
    let src_good = "นิยาม บวก(ก, ข)\nคืนค่า ก + ข\nจบ\nแสดง(บวก(1, 2))\n";
    write_framed(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {
                "textDocument": { "uri": uri, "version": 2 },
                "contentChanges": [{ "text": src_good }]
            }
        }),
    );
    let diag_clean = read_framed(&mut stdout);
    assert_eq!(diag_clean["params"]["diagnostics"].as_array().unwrap().len(), 0);

    // Hover on `แสดง` (line 3, char 1)
    write_framed(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "id": 4,
            "method": "textDocument/hover",
            "params": { "textDocument": { "uri": uri }, "position": { "line": 3, "character": 1 } }
        }),
    );
    let resp_hover = read_framed(&mut stdout);
    assert!(resp_hover["result"]["contents"]["value"].as_str().unwrap().contains("แสดง"));

    // Go-to-Definition on `บวก` at line 3, char 6 -> line 0
    write_framed(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "id": 5,
            "method": "textDocument/definition",
            "params": { "textDocument": { "uri": uri }, "position": { "line": 3, "character": 6 } }
        }),
    );
    let resp_def = read_framed(&mut stdout);
    assert_eq!(resp_def["result"]["range"]["start"]["line"], 0);

    // Semantic Tokens Full
    write_framed(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "id": 6,
            "method": "textDocument/semanticTokens/full",
            "params": { "textDocument": { "uri": uri } }
        }),
    );
    let resp_sem = read_framed(&mut stdout);
    assert!(!resp_sem["result"]["data"].as_array().unwrap().is_empty());

    // Formatting (indents body inside นิยาม)
    write_framed(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "id": 7,
            "method": "textDocument/formatting",
            "params": { "textDocument": { "uri": uri }, "options": { "tabSize": 4, "insertSpaces": true } }
        }),
    );
    let resp_fmt = read_framed(&mut stdout);
    let formatted_text = resp_fmt["result"][0]["newText"].as_str().unwrap();
    assert!(formatted_text.contains("    คืนค่า ก + ข"));

    // 6. $/cancelRequest -> -32800
    write_framed(&mut stdin, &json!({ "jsonrpc": "2.0", "method": "$/cancelRequest", "params": { "id": 8 } }));
    write_framed(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "id": 8,
            "method": "textDocument/completion",
            "params": { "textDocument": { "uri": uri }, "position": { "line": 0, "character": 0 } }
        }),
    );
    let resp_cancel = read_framed(&mut stdout);
    assert_eq!(resp_cancel["id"], 8);
    assert_eq!(resp_cancel["error"]["code"], -32800);

    // 7. shutdown & exit
    write_framed(&mut stdin, &json!({ "jsonrpc": "2.0", "id": 9, "method": "shutdown", "params": null }));
    let resp_shut = read_framed(&mut stdout);
    assert_eq!(resp_shut["id"], 9);
    write_framed(&mut stdin, &json!({ "jsonrpc": "2.0", "method": "exit", "params": null }));
    drop(stdin);

    let status = child.wait().expect("wait thc lsp");
    assert!(status.success());
}

#[test]
fn test_dap_separate_process_breakpoints_scopes_and_readonly_e762() {
    let bin = env!("CARGO_BIN_EXE_thc");
    let tmp_dir = std::env::temp_dir().join(format!("thc_dap_test_{}", std::process::id()));
    let _ = std::fs::create_dir_all(&tmp_dir);
    let prog_path = tmp_dir.join("ดีบักไทย.thc");
    std::fs::write(
        &prog_path,
        "ให้ ยอด = 100\nให้ ภาษี = 7\nให้ รวม = ยอด + ภาษี\nแสดง(รวม)\n",
    )
    .unwrap();

    let mut child = Command::new(bin)
        .arg("dap")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("spawn thc dap");

    let mut stdin = child.stdin.take().unwrap();
    let mut stdout = BufReader::new(child.stdout.take().unwrap());

    // 1. initialize
    write_framed(&mut stdin, &json!({ "seq": 1, "type": "request", "command": "initialize", "arguments": {} }));
    let r1 = read_framed(&mut stdout);
    assert_eq!(r1["command"], "initialize");
    assert_eq!(r1["success"], true);
    let ev_init = read_framed(&mut stdout);
    assert_eq!(ev_init["event"], "initialized");

    // 2. launch + setBreakpoints at line 3 (`ให้ รวม = ยอด + ภาษี`) + configurationDone
    write_framed(
        &mut stdin,
        &json!({
            "seq": 2,
            "type": "request",
            "command": "launch",
            "arguments": { "program": prog_path.to_string_lossy() }
        }),
    );
    let r2 = read_framed(&mut stdout);
    assert_eq!(r2["success"], true);

    write_framed(
        &mut stdin,
        &json!({
            "seq": 3,
            "type": "request",
            "command": "setBreakpoints",
            "arguments": {
                "source": { "path": prog_path.to_string_lossy() },
                "breakpoints": [{ "line": 3 }]
            }
        }),
    );
    let r3 = read_framed(&mut stdout);
    assert_eq!(r3["body"]["breakpoints"][0]["verified"], true);

    write_framed(&mut stdin, &json!({ "seq": 4, "type": "request", "command": "configurationDone" }));
    let r4 = read_framed(&mut stdout);
    assert_eq!(r4["success"], true);

    // Expect `stopped` event at breakpoint line 3
    let ev_stop = read_framed(&mut stdout);
    assert_eq!(ev_stop["event"], "stopped");
    assert_eq!(ev_stop["body"]["reason"], "breakpoint");

    // 3. threads & stackTrace & 3 scopes
    write_framed(&mut stdin, &json!({ "seq": 5, "type": "request", "command": "threads" }));
    let r5 = read_framed(&mut stdout);
    assert_eq!(r5["body"]["threads"][0]["id"], 1);

    write_framed(&mut stdin, &json!({ "seq": 6, "type": "request", "command": "stackTrace", "arguments": { "threadId": 1 } }));
    let r6 = read_framed(&mut stdout);
    assert_eq!(r6["body"]["stackFrames"][0]["line"], 3);

    write_framed(&mut stdin, &json!({ "seq": 7, "type": "request", "command": "scopes", "arguments": { "frameId": 0 } }));
    let r7 = read_framed(&mut stdout);
    assert_eq!(r7["body"]["scopes"].as_array().unwrap().len(), 3);

    // 4. evaluate Read-Only valid NFC variable `ยอด` -> "100"
    write_framed(
        &mut stdin,
        &json!({ "seq": 8, "type": "request", "command": "evaluate", "arguments": { "expression": "ยอด", "frameId": 0 } }),
    );
    let r8 = read_framed(&mut stdout);
    assert_eq!(r8["success"], true);
    assert_eq!(r8["body"]["result"], "100");

    // 5. evaluate Side-Effect / Function call -> MUST be rejected with E762!
    write_framed(
        &mut stdin,
        &json!({ "seq": 9, "type": "request", "command": "evaluate", "arguments": { "expression": "แสดง(999)", "frameId": 0 } }),
    );
    let r9 = read_framed(&mut stdout);
    assert_eq!(r9["success"], false);
    assert_eq!(r9["body"]["error_code"], "E762");

    // 6. StepOver (next) -> hits line 4
    write_framed(&mut stdin, &json!({ "seq": 10, "type": "request", "command": "next", "arguments": { "threadId": 1 } }));
    let r10 = read_framed(&mut stdout);
    assert_eq!(r10["success"], true);
    let ev_step = read_framed(&mut stdout);
    assert_eq!(ev_step["event"], "stopped");

    // 7. continue -> program prints 107 and terminates cleanly, then disconnect (0 deadlock!)
    write_framed(&mut stdin, &json!({ "seq": 11, "type": "request", "command": "continue", "arguments": { "threadId": 1 } }));
    let mut saw_terminated = false;
    let mut saw_stdout_107 = false;
    for _ in 0..10 {
        let m = read_framed(&mut stdout);
        if m["event"] == "output" && m["body"]["output"].as_str().unwrap_or("").contains("107") {
            saw_stdout_107 = true;
        }
        if m["event"] == "terminated" {
            saw_terminated = true;
            break;
        }
    }
    assert!(saw_stdout_107, "expected stdout 107");
    assert!(saw_terminated, "expected terminated event");

    write_framed(&mut stdin, &json!({ "seq": 12, "type": "request", "command": "disconnect" }));
    let _ = read_framed(&mut stdout);
    drop(stdin);

    let status = child.wait().expect("wait thc dap");
    assert!(status.success());
    let _ = std::fs::remove_dir_all(&tmp_dir);
}
