//! Synchronous Single-Threaded LSP 3.17 Event Loop over Binary `stdio` (`lsp-server 0.10.0`).

use std::collections::{HashMap, HashSet};
use gen_lsp_types::Position;
use lsp_server::{Connection, ErrorCode, Message, Notification, Request, RequestId, Response};
use serde_json::{json, Value as JsonValue};
use tc_core::ExitCode;
use tc_service::bilingual::BilingualMode;

use crate::lsp::handlers::{
    compute_code_actions, compute_completions, compute_definition, compute_diagnostics,
    compute_formatting, compute_hover, compute_inlay_hints, compute_semantic_tokens,
    DocumentState, LspEncoding, SEMANTIC_TOKEN_TYPES,
};

pub fn run_lsp_stdio() -> ExitCode {
    let (connection, io_threads) = Connection::stdio();
    let res = run_lsp_loop(&connection);
    drop(connection);
    let _ = io_threads.join();
    match res {
        Ok(()) => ExitCode::Ok,
        Err(msg) => {
            eprintln!("[thc lsp] error: {}", msg);
            ExitCode::InternalError
        }
    }
}

fn send_error(conn: &Connection, id: RequestId, code: i32, message: String) {
    let _ = conn.sender.send(Message::Response(Response::new_err(id, code, message)));
}

fn send_ok(conn: &Connection, id: RequestId, result: JsonValue) {
    let _ = conn.sender.send(Message::Response(Response::new_ok(id, result)));
}

fn negotiate_encoding(params: &JsonValue) -> LspEncoding {
    if let Some(arr) = params.pointer("/capabilities/general/positionEncodings").and_then(|v| v.as_array()) {
        for e in arr {
            if e.as_str() == Some("utf-8") {
                return LspEncoding::Utf8;
            }
        }
    }
    // Lowercase `"utf-16"` mandatory LSP 3.17 default (DR-V200-16)
    LspEncoding::Utf16
}

fn publish_doc_diagnostics(conn: &Connection, doc: &mut DocumentState, enc: LspEncoding) {
    let (raw, lsp_diags) = compute_diagnostics(&doc.text, enc);
    doc.diagnostics = raw;
    let notif = Notification {
        method: String::from("textDocument/publishDiagnostics"),
        params: json!({
            "uri": doc.uri,
            "version": doc.version,
            "diagnostics": lsp_diags
        }),
    };
    let _ = conn.sender.send(Message::Notification(notif));
}

fn extract_pos(params: &JsonValue) -> Option<Position> {
    let line = params.pointer("/position/line")?.as_u64()? as u32;
    let character = params.pointer("/position/character")?.as_u64()? as u32;
    Some(Position { line, character })
}

fn run_lsp_loop(conn: &Connection) -> Result<(), String> {
    let mut initialized = false;
    let mut shutdown_requested = false;
    let mut encoding = LspEncoding::Utf16;
    let mut bilingual_mode = BilingualMode::Native;
    let mut inlay_refresh_supported = false;
    let mut server_req_seq: i32 = 9000;
    let mut docs: HashMap<String, DocumentState> = HashMap::new();
    let mut cancelled: HashSet<RequestId> = HashSet::new();

    for msg in &conn.receiver {
        match msg {
            Message::Notification(notif) => {
                if notif.method == "exit" {
                    return Ok(());
                }
                if notif.method == "$/cancelRequest" {
                    if let Some(id_val) = notif.params.get("id") {
                        if let Ok(rid) = serde_json::from_value::<RequestId>(id_val.clone()) {
                            cancelled.insert(rid);
                        }
                    }
                    continue;
                }
                if !initialized {
                    continue;
                }
                match notif.method.as_str() {
                    "initialized" => {}
                    "textDocument/didOpen" => {
                        if let (Some(uri), Some(text)) = (
                            notif.params.pointer("/textDocument/uri").and_then(|v| v.as_str()),
                            notif.params.pointer("/textDocument/text").and_then(|v| v.as_str()),
                        ) {
                            let version = notif
                                .params
                                .pointer("/textDocument/version")
                                .and_then(|v| v.as_i64())
                                .unwrap_or(1) as i32;
                            let mut st = DocumentState {
                                uri: uri.to_string(),
                                version,
                                text: text.to_string(),
                                diagnostics: Vec::new(),
                            };
                            publish_doc_diagnostics(conn, &mut st, encoding);
                            docs.insert(uri.to_string(), st);
                        }
                    }
                    "textDocument/didChange" => {
                        if let Some(uri) = notif.params.pointer("/textDocument/uri").and_then(|v| v.as_str()) {
                            if let Some(st) = docs.get_mut(uri) {
                                if let Some(v) = notif.params.pointer("/textDocument/version").and_then(|x| x.as_i64()) {
                                    st.version = v as i32;
                                }
                                if let Some(changes) = notif.params.get("contentChanges").and_then(|v| v.as_array()) {
                                    if let Some(last_txt) = changes.last().and_then(|c| c.get("text")).and_then(|t| t.as_str()) {
                                        st.text = last_txt.to_string();
                                    }
                                }
                                publish_doc_diagnostics(conn, st, encoding);
                            }
                        }
                    }
                    "textDocument/didSave" => {
                        if let Some(uri) = notif.params.pointer("/textDocument/uri").and_then(|v| v.as_str()) {
                            if let Some(st) = docs.get_mut(uri) {
                                if let Some(t) = notif.params.get("text").and_then(|v| v.as_str()) {
                                    st.text = t.to_string();
                                }
                                publish_doc_diagnostics(conn, st, encoding);
                            }
                        }
                    }
                    "textDocument/didClose" => {
                        if let Some(uri) = notif.params.pointer("/textDocument/uri").and_then(|v| v.as_str()) {
                            docs.remove(uri);
                            let _ = conn.sender.send(Message::Notification(Notification {
                                method: String::from("textDocument/publishDiagnostics"),
                                params: json!({ "uri": uri, "diagnostics": [] }),
                            }));
                        }
                    }
                    "workspace/didChangeConfiguration" => {
                        let new_mode_str = notif
                            .params
                            .pointer("/settings/thaicode/bilingual/mode")
                            .or_else(|| notif.params.pointer("/settings/bilingualMode"))
                            .and_then(|v| v.as_str());
                        if let Some(ms) = new_mode_str {
                            let next_mode = BilingualMode::parse(ms);
                            if next_mode != bilingual_mode {
                                bilingual_mode = next_mode;
                                if inlay_refresh_supported {
                                    server_req_seq = server_req_seq.saturating_add(1);
                                    let _ = conn.sender.send(Message::Request(Request {
                                        id: RequestId::from(server_req_seq),
                                        method: String::from("workspace/inlayHint/refresh"),
                                        params: JsonValue::Null,
                                    }));
                                }
                            }
                        }
                    }
                    _ => {}
                }
            }
            Message::Request(req) => {
                handle_request(
                    conn,
                    req,
                    &mut initialized,
                    &mut shutdown_requested,
                    &mut encoding,
                    &mut bilingual_mode,
                    &mut inlay_refresh_supported,
                    &docs,
                    &mut cancelled,
                );
            }
            Message::Response(_) => {}
        }
    }
    Ok(())
}

fn handle_request(
    conn: &Connection,
    req: Request,
    initialized: &mut bool,
    shutdown_requested: &mut bool,
    encoding: &mut LspEncoding,
    bilingual_mode: &mut BilingualMode,
    inlay_refresh_supported: &mut bool,
    docs: &HashMap<String, DocumentState>,
    cancelled: &mut HashSet<RequestId>,
) {
    if cancelled.remove(&req.id) {
        send_error(conn, req.id, ErrorCode::RequestCanceled as i32, String::from("Request cancelled"));
        return;
    }

    if req.method == "initialize" {
        *encoding = negotiate_encoding(&req.params);
        *inlay_refresh_supported = req
            .params
            .pointer("/capabilities/workspace/inlayHint/refreshSupport")
            .and_then(|v| v.as_bool())
            .unwrap_or(false);
        if let Some(mode_str) = req
            .params
            .pointer("/initializationOptions/bilingualMode")
            .and_then(|v| v.as_str())
        {
            *bilingual_mode = BilingualMode::parse(mode_str);
        }
        *initialized = true;
        let result = json!({
            "capabilities": {
                "positionEncoding": encoding.as_wire_str(),
                "textDocumentSync": 1,
                "hoverProvider": true,
                "definitionProvider": true,
                "inlayHintProvider": true,
                "completionProvider": {
                    "triggerCharacters": [".", "/"],
                    "resolveProvider": false
                },
                "documentFormattingProvider": true,
                "codeActionProvider": {
                    "codeActionKinds": ["quickfix", "source.fixAll"]
                },
                "semanticTokensProvider": {
                    "legend": {
                        "tokenTypes": SEMANTIC_TOKEN_TYPES,
                        "tokenModifiers": []
                    },
                    "full": true,
                    "range": false
                }
            },
            "serverInfo": {
                "name": "thaicode-lsp",
                "version": tc_core::TOOL_VERSION
            }
        });
        send_ok(conn, req.id, result);
        return;
    }

    // Mandatory LSP 3.17 pre-initialize guard (-32002 ServerNotInitialized)
    if !*initialized {
        send_error(
            conn,
            req.id,
            ErrorCode::ServerNotInitialized as i32,
            String::from("เซิร์ฟเวอร์ LSP ยังไม่ได้รับคำขอ initialize"),
        );
        return;
    }

    if req.method == "shutdown" {
        *shutdown_requested = true;
        send_ok(conn, req.id, JsonValue::Null);
        return;
    }

    if *shutdown_requested {
        send_error(
            conn,
            req.id,
            ErrorCode::InvalidRequest as i32,
            String::from("เซิร์ฟเวอร์ LSP อยู่ระหว่างปิดการทำงาน (shutdown)"),
        );
        return;
    }

    let uri_opt = req.params.pointer("/textDocument/uri").and_then(|v| v.as_str());

    match req.method.as_str() {
        "textDocument/hover" => {
            let res = uri_opt
                .and_then(|u| docs.get(u))
                .and_then(|st| extract_pos(&req.params).map(|p| compute_hover(&st.text, p, *encoding)))
                .unwrap_or(JsonValue::Null);
            send_ok(conn, req.id, res);
        }
        "textDocument/definition" => {
            let res = uri_opt
                .and_then(|u| docs.get(u).map(|st| (u, st)))
                .and_then(|(u, st)| extract_pos(&req.params).map(|p| compute_definition(u, &st.text, p, *encoding)))
                .unwrap_or(JsonValue::Null);
            send_ok(conn, req.id, res);
        }
        "textDocument/completion" => {
            let txt = uri_opt.and_then(|u| docs.get(u)).map(|st| st.text.as_str()).unwrap_or("");
            send_ok(conn, req.id, json!(compute_completions(txt)));
        }
        "textDocument/semanticTokens/full" => {
            let res = uri_opt
                .and_then(|u| docs.get(u))
                .map(|st| compute_semantic_tokens(&st.text, *encoding))
                .unwrap_or_else(|| json!({ "data": [] }));
            send_ok(conn, req.id, res);
        }
        "textDocument/formatting" => {
            let res = uri_opt
                .and_then(|u| docs.get(u))
                .map(|st| compute_formatting(&st.text, *encoding))
                .unwrap_or(JsonValue::Null);
            send_ok(conn, req.id, res);
        }
        "textDocument/codeAction" => {
            let res = uri_opt
                .and_then(|u| docs.get(u).map(|st| (u, st)))
                .map(|(u, st)| json!(compute_code_actions(u, &st.text, &st.diagnostics, *encoding)))
                .unwrap_or_else(|| json!([]));
            send_ok(conn, req.id, res);
        }
        "textDocument/inlayHint" => {
            let Some(u) = uri_opt else {
                send_ok(conn, req.id, json!([]));
                return;
            };
            let Some(st) = docs.get(u) else {
                send_ok(conn, req.id, json!([]));
                return;
            };
            // Return LSP ContentModified (-32801 / E822) if client passes a stale document version
            if let Some(req_ver) = req.params.pointer("/textDocument/version").and_then(|v| v.as_i64()) {
                if (req_ver as i32) != st.version {
                    send_error(
                        conn,
                        req.id,
                        -32801,
                        String::from("[E822] เอกสารเปลี่ยนรุ่นระหว่างคำนวณ Inlay Hint (ContentModified)"),
                    );
                    return;
                }
            }
            match compute_inlay_hints(&st.text, *bilingual_mode, *encoding) {
                Ok(hints) => send_ok(conn, req.id, hints),
                Err(d) => send_error(conn, req.id, -32603, format!("[{}] {}", d.code, d.message)),
            }
        }
        _ => {
            send_error(
                conn,
                req.id,
                ErrorCode::MethodNotFound as i32,
                format!("ไม่รองรับเมธอด LSP: {}", req.method),
            );
        }
    }
}
