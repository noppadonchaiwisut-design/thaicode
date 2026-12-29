//! ThaiCode v2.1.1 WebAssembly Engine (`tc-wasm`).
//!
//! - Allocator: default `dlmalloc` + per-run resettable VM/Host (NO `wee_alloc`)
//! - Strict `#![forbid(unsafe_code)]`, zero `std::fs`/network/tokio
//! - CLI Contract v1.0 JSON envelope parity for Web Playground & Node.js 3-Way Parity

#![forbid(unsafe_code)]

extern crate alloc;

pub mod wasm_host;

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use core::num::NonZeroU64;
use serde::Deserialize;
use serde_json::json;
use tc_compiler::compiler::compile_source;
use tc_core::ExitCode;
use tc_core::limits::SecurityLimitsConfig;
use tc_decimal::baht::decimal_sort_key;
use tc_stdlib::collation::thai_sort_key;
use tc_stdlib::register_all_stdlib;
use tc_syntax::fmt::{format_source, EolPolicy, DEFAULT_MAX_WIDTH};
use tc_syntax::parser::parse_source_collecting;
use tc_compiler::resolver::resolve_program;
use tc_vm::Vm;
use wasm_bindgen::prelude::*;

use crate::wasm_host::WasmHost;

#[derive(Debug, Default, Deserialize)]
struct RunOptions {
    #[serde(default)]
    filename: Option<String>,
    #[serde(default)]
    max_fuel: Option<u64>,
    #[serde(default)]
    fixed_unix_ms: Option<i64>,
    #[serde(default)]
    files: BTreeMap<String, String>,
    #[serde(default)]
    files_hex: BTreeMap<String, String>,
}

fn decode_hex(s: &str) -> Vec<u8> {
    let bytes = s.as_bytes();
    let mut out = Vec::with_capacity(bytes.len() / 2);
    let mut i = 0usize;
    while i.saturating_add(1) < bytes.len() {
        let hi = (bytes[i] as char).to_digit(16).unwrap_or(0);
        let lo = (bytes[i.saturating_add(1)] as char).to_digit(16).unwrap_or(0);
        out.push(((hi << 4) | lo) as u8);
        i = i.saturating_add(2);
    }
    out
}

fn encode_hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len().saturating_mul(2));
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 0x0F) as usize] as char);
    }
    out
}

#[wasm_bindgen]
pub fn engine_info_json() -> String {
    json!({
        "engine": "rust-wasm",
        "tool_version": tc_core::TOOL_VERSION,
        "lang_spec": "2.0.0",
        "cli_contract": "1.0",
        "unicode_version": "17.0.0",
        "allocator": "dlmalloc",
        "sqlite_vfs_supported": ["memfs", "opfs-sahpool"]
    })
    .to_string()
}

#[wasm_bindgen]
pub fn run_source_json(source: &str, options_json: &str) -> String {
    let opts: RunOptions = if options_json.trim().is_empty() {
        RunOptions::default()
    } else {
        serde_json::from_str(options_json).unwrap_or_default()
    };

    let filename = opts.filename.unwrap_or_else(|| String::from("<playground>.thc"));
    let mut initial_files: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    for (k, v) in opts.files {
        initial_files.insert(k, v.into_bytes());
    }
    for (k, hex_v) in opts.files_hex {
        initial_files.insert(k, decode_hex(&hex_v));
    }

    let mut limits = SecurityLimitsConfig::wasm_or_lsp_defaults();
    if let Some(mf) = opts.max_fuel {
        limits.explicit_fuel_limit = NonZeroU64::new(mf.max(1));
    }

    let mut host = WasmHost::new(initial_files, opts.fixed_unix_ms.unwrap_or(0));
    let mut vm = Vm::new(limits);
    register_all_stdlib(&mut vm);

    let res = compile_source(source).and_then(|prog| vm.execute_program(prog, Some(filename.clone()), &mut host));
    let stdout = host.captured_stdout();
    let workspace_files: Vec<serde_json::Value> = host
        .workspace_file_list()
        .into_iter()
        .map(|(path, size)| json!({ "path": path, "size": size }))
        .collect();
    let mut workspace_files_content: BTreeMap<String, String> = BTreeMap::new();
    for (path, raw_bytes) in &host.files {
        if let Ok(text) = core::str::from_utf8(raw_bytes) {
            workspace_files_content.insert(path.clone(), String::from(text));
        }
    }

    match res {
        Ok(_) => json!({
            "schema_version": "1.0",
            "command": "run",
            "engine": "rust-wasm",
            "ok": true,
            "exit_code": ExitCode::Ok.as_i32(),
            "target": filename,
            "stdout": stdout,
            "stderr": host.stderr_buf,
            "fuel_used": vm.fuel_used,
            "diagnostics": [],
            "workspace_files": workspace_files,
            "workspace_files_content": workspace_files_content
        })
        .to_string(),
        Err(mut diag) => {
            if diag.file.is_none() {
                diag.file = Some(filename.clone());
            }
            let ec = diag.exit_code();
            let sp = diag.span;
            let line_no = sp.map(|s| s.line).unwrap_or(1);
            let col_no = sp.map(|s| s.col).unwrap_or(1);
            let dcol_no = sp.map(|s| s.display_col).unwrap_or(1);
            let src_line = source
                .replace("\r\n", "\n")
                .lines()
                .nth((line_no as usize).saturating_sub(1))
                .unwrap_or("")
                .to_string();
            let hl_start = (col_no as usize).saturating_sub(1);
            let hl_end = sp
                .map(|s| (s.end_col as usize).saturating_sub(1))
                .unwrap_or(hl_start.saturating_add(1))
                .max(hl_start.saturating_add(1));

            let mut diag_val = serde_json::to_value(&diag).unwrap_or_default();
            if let Some(obj) = diag_val.as_object_mut() {
                // Additive Web Playground fields alongside canonical CLI Contract v1.0 fields
                obj.insert(String::from("phase"), json!(diag.stage.to_ascii_uppercase()));
                obj.insert(String::from("filename"), json!(diag.file.as_deref().unwrap_or(&filename)));
                obj.insert(String::from("line"), json!(line_no));
                obj.insert(String::from("col"), json!(col_no));
                obj.insert(String::from("display_col"), json!(dcol_no));
                obj.insert(String::from("source_line"), json!(src_line));
                obj.insert(String::from("highlight_start"), json!(hl_start));
                obj.insert(String::from("highlight_end"), json!(hl_end));
            }
            json!({
                "schema_version": "1.0",
                "command": "run",
                "engine": "rust-wasm",
                "ok": false,
                "exit_code": ec.as_i32(),
                "target": filename,
                "stdout": stdout,
                "stderr": host.stderr_buf,
                "fuel_used": vm.fuel_used,
                "diagnostics": [diag_val],
                "workspace_files": workspace_files,
                "workspace_files_content": workspace_files_content
            })
            .to_string()
        }
    }
}

#[wasm_bindgen]
pub fn check_source_json(source: &str) -> String {
    let parsed = parse_source_collecting(source);
    let mut diags = parsed.errors;
    if diags.is_empty() {
        let resolved = resolve_program(&parsed.arena);
        diags.extend(resolved.errors);
    }
    let ok = diags.is_empty();
    let ec = if ok { ExitCode::Ok } else { ExitCode::CodeError };
    json!({
        "schema_version": "1.0",
        "command": "check",
        "engine": "rust-wasm",
        "ok": ok,
        "exit_code": ec.as_i32(),
        "diagnostics": diags
    })
    .to_string()
}

#[wasm_bindgen]
pub fn format_source_json(source: &str, max_width: usize) -> String {
    let width = if max_width == 0 { DEFAULT_MAX_WIDTH } else { max_width };
    match format_source(source, width, EolPolicy::Lf) {
        Ok(fres) => json!({
            "schema_version": "1.0",
            "command": "fmt",
            "engine": "rust-wasm",
            "ok": true,
            "exit_code": 0,
            "changed": fres.changed,
            "formatted": fres.formatted,
            "diagnostics": []
        })
        .to_string(),
        Err(diag) => json!({
            "schema_version": "1.0",
            "command": "fmt",
            "engine": "rust-wasm",
            "ok": false,
            "exit_code": diag.exit_code().as_i32(),
            "diagnostics": [diag]
        })
        .to_string(),
    }
}

#[wasm_bindgen]
pub fn run_tests_json(source: &str) -> String {
    run_source_json(source, r#"{"filename":"<test>.thc"}"#)
}

#[wasm_bindgen]
pub fn thai_sort_key_hex(text: &str, version: i64) -> String {
    match thai_sort_key(text, version) {
        Ok(bytes) => encode_hex(&bytes),
        Err(e) => format!("ERR:{}", e),
    }
}

#[wasm_bindgen]
pub fn decimal_sort_key_hex(raw: &str) -> String {
    match decimal_sort_key(raw) {
        Ok(bytes) => encode_hex(&bytes),
        Err(e) => format!("ERR:{}", e),
    }
}
