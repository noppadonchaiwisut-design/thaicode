//! M3 Verification Tests: 94 Fixed Symbols Golden Snapshot, UAX #29 Inlay Boundary Invariant,
//! LSP 3.17 `textDocument/inlayHint` + `ContentModified` (-32801), Canonical AST IR, SARIF 2.1.0 & ASCII Diagnostics.

use std::collections::BTreeSet;
use std::io::{BufRead, BufReader, Read, Write};
use std::process::{Command, Stdio};
use serde_json::{json, Value as JsonValue};
use tc_service::bilingual::{
    compute_bilingual_inlay_hints, export_canonical_ast_json, render_virtual_english_view,
    BilingualMode, SymbolCategory, FIXED_94_SYMBOLS,
};
use tc_service::doctest::ALL_57_STDLIB_APIS;
use tc_service::sarif::{format_diagnostic_ascii, render_sarif_210};

fn write_lsp(stdin: &mut impl Write, msg: &JsonValue) {
    let body = serde_json::to_string(msg).unwrap();
    let frame = format!("Content-Length: {}\r\n\r\n{}", body.len(), body);
    stdin.write_all(frame.as_bytes()).unwrap();
    stdin.flush().unwrap();
}

fn read_lsp(reader: &mut BufReader<impl Read>) -> JsonValue {
    let mut content_len: usize = 0;
    loop {
        let mut line = String::new();
        let n = reader.read_line(&mut line).unwrap();
        assert!(n > 0, "unexpected EOF reading LSP headers");
        let trimmed = line.trim();
        if trimmed.is_empty() {
            break;
        }
        if let Some(v) = trimmed.strip_prefix("Content-Length:") {
            content_len = v.trim().parse().unwrap();
        }
    }
    let mut buf = vec![0u8; content_len];
    reader.read_exact(&mut buf).unwrap();
    serde_json::from_slice(&buf).unwrap()
}

#[test]
fn test_golden_snapshot_exact_94_fixed_symbols() {
    assert_eq!(FIXED_94_SYMBOLS.len(), 94);
    let kw_cnt = FIXED_94_SYMBOLS.iter().filter(|s| s.category == SymbolCategory::Keyword).count();
    let bi_cnt = FIXED_94_SYMBOLS.iter().filter(|s| s.category == SymbolCategory::Builtin).count();
    let std_cnt = FIXED_94_SYMBOLS.iter().filter(|s| s.category == SymbolCategory::Stdlib).count();
    assert_eq!(kw_cnt, 21);
    assert_eq!(bi_cnt, 16);
    assert_eq!(std_cnt, 57);

    // Every single API in ALL_57_STDLIB_APIS must be present in FIXED_94_SYMBOLS 1:1
    let std_pairs: BTreeSet<(&str, &str)> = FIXED_94_SYMBOLS
        .iter()
        .filter(|s| s.category == SymbolCategory::Stdlib)
        .map(|s| (s.module.unwrap(), s.thai))
        .collect();
    for &(m, f) in ALL_57_STDLIB_APIS {
        assert!(std_pairs.contains(&(m, f)), "missing stdlib API ({}, {}) in FIXED_94_SYMBOLS", m, f);
    }
}

#[test]
fn test_inlay_hints_uax29_boundary_invariant_thai_marks_and_astral_emoji() {
    // Source containing U+0E33 (SARA AM), stacked combining marks (น้ำ, ปู่, กั้), and astral emoji (🇹🇭, 🚀)
    // placed on the SAME line before keywords to stress UTF-16 surrogate-pair column conversion!
    let src = "\
นำเข้า \"มาตรฐาน/เงินบาท\" เป็น เงิน
ให้ น้ำดื่ม = \"🇹🇭 ปู่กั้ 🚀\"
ถ้า \"🚀🇹🇭\" == \"🚀🇹🇭\" และ จริง
    นิยาม คำนวณ(ราคา)
        คืนค่า เงิน.คำนวณภาษี_VAT(ราคา, \"7\")
    จบ
    แสดง(คำนวณ(\"100.00\"), น้ำดื่ม)
จบ
";

    // Mode 0 Native Thai (default): ZERO inlay hints!
    let native = compute_bilingual_inlay_hints(src, BilingualMode::Native, true).unwrap();
    assert!(native.is_empty(), "Mode 0 Native Thai must emit zero inlay hints");

    // Mode 1 Bilingual Assist: ONLY fixed symbols (never user idents `น้ำดื่ม`, `คำนวณ`, `ราคา`, `เงิน`)
    let assist = compute_bilingual_inlay_hints(src, BilingualMode::Assist, true).unwrap();
    assert!(!assist.is_empty());
    let labels: Vec<&str> = assist.iter().map(|h| h.label.as_str()).collect();
    assert!(labels.contains(&":import"));
    assert!(labels.contains(&":let"));
    assert!(labels.contains(&":if"));
    assert!(labels.contains(&":and"));
    assert!(labels.contains(&":true"));
    assert!(labels.contains(&":fn"));
    assert!(labels.contains(&":return"));
    assert!(labels.contains(&":calc_vat"));
    assert!(labels.contains(&":end"));
    assert!(labels.contains(&":print"));
    // Strictly ZERO hints on user identifiers
    assert!(!assist.iter().any(|h| h.thai_symbol == "น้ำดื่ม" || h.thai_symbol == "คำนวณ" || h.thai_symbol == "ราคา"));

    // Verify UTF-16 surrogate pair offset of `:and` on line 2 (`ถ้า "🚀🇹🇭" == "🚀🇹🇭" และ จริง`)
    // `🚀` = 2 UTF-16 units, `🇹🇭` = 4 UTF-16 units -> UTF-16 col > Unicode scalar col!
    let and_hint = assist.iter().find(|h| h.thai_symbol == "และ").unwrap();
    let line2 = src.lines().nth(2).unwrap();
    let prefix_up_to_and_end = &line2[..line2.find("และ").unwrap() + "และ".len()];
    let expected_utf16_col = prefix_up_to_and_end.encode_utf16().count() as u32;
    assert_eq!(and_hint.line, 2);
    assert_eq!(and_hint.character, expected_utf16_col);

    // Mode 2 Virtual English view: projects keywords/stdlib without mutating user identifiers or strings
    let virt = render_virtual_english_view(src);
    assert!(virt.contains("let น้ำดื่ม = \"🇹🇭 ปู่กั้ 🚀\""));
    assert!(virt.contains("if \"🚀🇹🇭\" == \"🚀🇹🇭\" and true"));
    assert!(virt.contains("fn คำนวณ(ราคา)"));
    assert!(virt.contains("return เงิน.calc_vat(ราคา, \"7\")"));
    assert!(virt.contains("print(คำนวณ(\"100.00\"), น้ำดื่ม)"));

    // Canonical AST JSON marks `is_user_ident` cleanly
    let ir = export_canonical_ast_json(src, "demo.thc").unwrap();
    assert_eq!(ir["schema_version"], "thaicode-canonical-ast-1.0");
    assert_eq!(ir["fixed_symbol_count"], 94);
    assert_eq!(ir["statements"][1]["kind"], "Let");
    assert_eq!(ir["statements"][1]["name"]["is_user_ident"], true);
}

#[test]
fn test_cli_sarif_210_ascii_diagnostics_and_ast_subcommand() {
    let bin = env!("CARGO_BIN_EXE_thc");

    // 1. `thc ast --format=canonical-json`
    let out_ast = Command::new(bin)
        .args(["ast", "--format=canonical-json", "-c", "ให้ ก = 1\nแสดง(ก)\n"])
        .output()
        .unwrap();
    assert_eq!(out_ast.status.code(), Some(0));
    let ast_json: JsonValue = serde_json::from_slice(&out_ast.stdout).unwrap();
    assert_eq!(ast_json["schema_version"], "thaicode-canonical-ast-1.0");
    assert_eq!(ast_json["statements"][0]["name"]["is_user_ident"], true);

    // 2. `thc check --format=sarif` on intentional error
    let out_sarif = Command::new(bin)
        .args(["check", "--format=sarif", "-c", "def f()\nจบ\n"])
        .output()
        .unwrap();
    assert_eq!(out_sarif.status.code(), Some(65));
    let sarif: JsonValue = serde_json::from_slice(&out_sarif.stdout).unwrap();
    assert_eq!(sarif["version"], "2.1.0");
    assert_eq!(sarif["runs"][0]["results"][0]["ruleId"], "E201");

    // 3. `thc check --ascii-diagnostics` strictly printable ASCII
    let out_ascii = Command::new(bin)
        .args(["check", "--ascii-diagnostics", "-c", "def f()\nจบ\n"])
        .output()
        .unwrap();
    assert_eq!(out_ascii.status.code(), Some(65));
    let stderr_str = String::from_utf8(out_ascii.stderr).unwrap();
    assert!(stderr_str.contains("[E201]"));
    assert!(stderr_str.bytes().all(|b| b == b'\n' || b == b'\r' || (0x20..=0x7E).contains(&b)));

    // Direct sarif helper check
    let diag = tc_core::error::Diagnostic::new("E201", "parser", "ไม่รู้จักคำสั่ง", "ใช้ นิยาม");
    let ascii_line = format_diagnostic_ascii(&diag);
    assert!(ascii_line.is_ascii());
    let sarif_str = render_sarif_210("demo.thc", &[diag], true).unwrap();
    assert!(sarif_str.contains("\"version\": \"2.1.0\""));

    // H-2 regression: `thc check --json --timeout 5 -c "..."` must succeed (Exit 0)
    let out_timeout = Command::new(bin)
        .args(["check", "--json", "--timeout", "5", "-c", "ให้ ก = 1\nแสดง(ก)\n"])
        .output()
        .unwrap();
    assert_eq!(out_timeout.status.code(), Some(0));

    // L-3 regression: invalid --format returns structured E820 with Exit 65 (not Exit 64)
    let out_bad_fmt = Command::new(bin)
        .args(["check", "--json", "--format=xml", "-c", "ให้ ก = 1\n"])
        .output()
        .unwrap();
    assert_eq!(out_bad_fmt.status.code(), Some(65));
    let bad_fmt_json: JsonValue = serde_json::from_slice(&out_bad_fmt.stdout).unwrap();
    assert_eq!(bad_fmt_json["diagnostics"][0]["code"], "E820");

    // M-5 regression: user variable named `บวก` / `เปิด` must remain is_user_ident=true,
    // and mismatched module hint `มาตรฐาน/ไฟล์` + `บวก` must return None (no cross-module leak)
    assert!(tc_service::bilingual::lookup_fixed_symbol("บวก", Some("มาตรฐาน/ไฟล์")).is_none());
    assert!(tc_service::bilingual::lookup_fixed_symbol("บวก", None).is_none());
    assert!(tc_service::bilingual::lookup_fixed_symbol("บวก", Some("มาตรฐาน/เงินบาท")).is_some());
    let ir_user = tc_service::bilingual::export_canonical_ast_json("ให้ บวก = 1\nแสดง(บวก)\n", "u.thc").unwrap();
    assert!(serde_json::to_string(&ir_user).unwrap().contains("\"is_user_ident\":true"));
}

#[test]
fn test_lsp_inlay_hint_modes_refresh_and_content_modified() {
    let bin = env!("CARGO_BIN_EXE_thc");
    let mut child = Command::new(bin)
        .arg("lsp")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();

    let mut stdin = child.stdin.take().unwrap();
    let mut reader = BufReader::new(child.stdout.take().unwrap());

    // Initialize with inlayHint.refreshSupport = true, default native mode
    write_lsp(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "capabilities": {
                    "general": { "positionEncodings": ["utf-16"] },
                    "workspace": { "inlayHint": { "refreshSupport": true } }
                }
            }
        }),
    );
    let init_resp = read_lsp(&mut reader);
    assert_eq!(init_resp["result"]["capabilities"]["inlayHintProvider"], true);
    write_lsp(&mut stdin, &json!({ "jsonrpc": "2.0", "method": "initialized", "params": {} }));

    let uri = "file:///bilingual.thc";
    write_lsp(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "method": "textDocument/didOpen",
            "params": {
                "textDocument": { "uri": uri, "languageId": "thaicode", "version": 2, "text": "ให้ น้ำ = 1\nแสดง(น้ำ)\n" }
            }
        }),
    );
    let _diag_notif = read_lsp(&mut reader);

    // 1. Default Native mode -> 0 hints
    write_lsp(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "textDocument/inlayHint",
            "params": { "textDocument": { "uri": uri, "version": 2 } }
        }),
    );
    let native_resp = read_lsp(&mut reader);
    assert_eq!(native_resp["result"].as_array().unwrap().len(), 0);

    // 2. Switch to Bilingual Assist -> server sends `workspace/inlayHint/refresh`
    write_lsp(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "method": "workspace/didChangeConfiguration",
            "params": { "settings": { "thaicode": { "bilingual": { "mode": "assist" } } } }
        }),
    );
    let refresh_req = read_lsp(&mut reader);
    assert_eq!(refresh_req["method"], "workspace/inlayHint/refresh");

    // 3. Request hints in Assist mode -> returns :let and :print
    write_lsp(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "textDocument/inlayHint",
            "params": { "textDocument": { "uri": uri, "version": 2 } }
        }),
    );
    let assist_resp = read_lsp(&mut reader);
    assert!(assist_resp["result"].as_array().unwrap().len() >= 2);

    // 4. Stale version -> returns LSP ContentModified (-32801 / E822)
    write_lsp(
        &mut stdin,
        &json!({
            "jsonrpc": "2.0",
            "id": 4,
            "method": "textDocument/inlayHint",
            "params": { "textDocument": { "uri": uri, "version": 1 } }
        }),
    );
    let stale_resp = read_lsp(&mut reader);
    assert_eq!(stale_resp["error"]["code"], -32801);

    write_lsp(&mut stdin, &json!({ "jsonrpc": "2.0", "id": 5, "method": "shutdown", "params": null }));
    let _ = read_lsp(&mut reader);
    write_lsp(&mut stdin, &json!({ "jsonrpc": "2.0", "method": "exit", "params": null }));
    let st = child.wait().unwrap();
    assert!(st.success());
}
