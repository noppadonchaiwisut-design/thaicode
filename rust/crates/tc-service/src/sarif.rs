//! SARIF 2.1.0 & Pure-ASCII Diagnostics Exporter (`E2` — `thc check --format=sarif` / `--ascii-diagnostics`).
//!
//! Enforces `DR-V21-06` SARIF 2.1.0 safety caps:
//! - Max serialized payload: `10 MB` (`10_485_760` bytes)
//! - Max runs: `20`
//! - Max results: `25_000`
//! Exceeding caps fails closed with `E820`.

use serde_json::{json, Value as JsonValue};
use tc_core::error::Diagnostic;
use tc_core::{DOCS_BASE_URL, SourceSpan, TOOL_VERSION};

pub const SARIF_MAX_BYTES: usize = 10 * 1024 * 1024;
pub const SARIF_MAX_RUNS: usize = 20;
pub const SARIF_MAX_RESULTS: usize = 25_000;

fn map_sarif_level(severity: &str) -> &'static str {
    match severity.to_ascii_lowercase().as_str() {
        "warning" | "warn" => "warning",
        "info" | "information" | "note" => "note",
        _ => "error",
    }
}

fn sanitize_ascii_only(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for ch in text.chars() {
        if ch.is_ascii() && (ch >= ' ' || ch == '\n' || ch == '\t') {
            out.push(ch);
        } else if !ch.is_ascii() {
            // Preserve non-ASCII safely as compact unicode escape when needed in pure-ASCII mode
            out.push_str(&format!("\\u{{{:04X}}}", ch as u32));
        }
    }
    out
}

/// Format a ThaiCode `Diagnostic` strictly as printable ASCII for non-Thai CI environments (`--ascii-diagnostics`).
pub fn format_diagnostic_ascii(d: &Diagnostic) -> String {
    let file = d
        .file
        .as_deref()
        .map(sanitize_ascii_only)
        .unwrap_or_else(|| String::from("<input>"));
    let loc = match d.span {
        Some(sp) => format!("{}:{}:{}", file, sp.line, sp.col),
        None => file,
    };
    let reason = d
        .reason_key
        .as_deref()
        .map(sanitize_ascii_only)
        .unwrap_or_else(|| sanitize_ascii_only(&d.stage));
    let doc_ref = d
        .doc_ref
        .as_deref()
        .unwrap_or("docs/ai/errors.md");
    format!(
        "[{}] {} ({}): {} | exit={} | ref={}",
        sanitize_ascii_only(&d.code),
        loc,
        sanitize_ascii_only(&d.stage),
        reason,
        d.exit_code().as_i32(),
        sanitize_ascii_only(doc_ref)
    )
}

/// Render a SARIF 2.1.0 JSON report enforcing `<= 10 MB`, `<= 20 runs`, `<= 25,000 results` (`E820` on overflow).
pub fn render_sarif_210(
    target: &str,
    diagnostics: &[Diagnostic],
    ascii_only: bool,
) -> Result<String, Diagnostic> {
    if diagnostics.len() > SARIF_MAX_RESULTS {
        return Err(Diagnostic::new(
            "E820",
            "bilingual_ir",
            format!(
                "จำนวนผลลัพธ์ SARIF 2.1.0 เกินเพดานสูงสุด ({} > {})",
                diagnostics.len(),
                SARIF_MAX_RESULTS
            ),
            "ลดจำนวนไฟล์ที่ตรวจพร้อมกันหรือแยกการรันต่อโมดูล",
        )
        .with_span(None, SourceSpan::point(1, 1, 1, 0))
        .with_meta("bilingual_ir", "sarif_results_cap_exceeded", false));
    }

    let mut rules_seen = std::collections::BTreeSet::new();
    let mut rules: Vec<JsonValue> = Vec::new();
    let mut results: Vec<JsonValue> = Vec::new();

    for d in diagnostics {
        let rule_id = d.code.clone();
        let help_uri = format!(
            "{}/reference/errors/#{}",
            DOCS_BASE_URL.trim_end_matches('/'),
            rule_id.to_ascii_lowercase()
        );
        if rules_seen.insert(rule_id.clone()) {
            let short_desc = if ascii_only {
                format!("ThaiCode diagnostic {} ({})", rule_id, d.stage)
            } else {
                format!("รหัสวินิจฉัย {} ({})", rule_id, d.stage)
            };
            rules.push(json!({
                "id": rule_id,
                "name": format!("ThaiCode_{}", d.code),
                "shortDescription": { "text": short_desc },
                "helpUri": help_uri,
                "properties": {
                    "stage": d.stage,
                    "exitCode": d.exit_code().as_i32()
                }
            }));
        }

        let uri = d.file.as_deref().unwrap_or(target).replace('\\', "/");
        let region = match d.span {
            Some(sp) => json!({
                "startLine": sp.line.max(1),
                "startColumn": sp.col.max(1),
                "endLine": sp.end_line.max(sp.line).max(1),
                "endColumn": sp.end_col.max(sp.col).max(1)
            }),
            None => json!({ "startLine": 1, "startColumn": 1 }),
        };

        let msg_text = if ascii_only {
            format_diagnostic_ascii(d)
        } else if d.hint.is_empty() {
            d.message.clone()
        } else {
            format!("{} (คำแนะนำ: {})", d.message, d.hint)
        };

        results.push(json!({
            "ruleId": d.code,
            "level": map_sarif_level(&d.severity),
            "message": { "text": msg_text },
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": { "uri": uri },
                        "region": region
                    }
                }
            ],
            "properties": {
                "stage": d.stage,
                "exitCode": d.exit_code().as_i32(),
                "reasonKey": d.reason_key
            }
        }));
    }

    let sarif_doc = json!({
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "ThaiCode",
                        "version": TOOL_VERSION,
                        "informationUri": DOCS_BASE_URL,
                        "rules": rules
                    }
                },
                "results": results
            }
        ]
    });

    let serialized = serde_json::to_string_pretty(&sarif_doc).map_err(|e| {
        Diagnostic::new(
            "E820",
            "bilingual_ir",
            format!("สร้างเอกสาร SARIF 2.1.0 ไม่สำเร็จ: {}", e),
            "ตรวจสอบข้อมูลวินิจฉัยและลองใหม่",
        )
    })?;

    if serialized.len() > SARIF_MAX_BYTES {
        return Err(Diagnostic::new(
            "E820",
            "bilingual_ir",
            format!(
                "ขนาดเอกสาร SARIF 2.1.0 เกิน 10 MB ({} > {} ไบต์)",
                serialized.len(),
                SARIF_MAX_BYTES
            ),
            "ลดจำนวนไฟล์ที่ตรวจพร้อมกันให้อยู่ในเพดาน 10 MB",
        )
        .with_span(None, SourceSpan::point(1, 1, 1, 0))
        .with_meta("bilingual_ir", "sarif_size_cap_exceeded", false));
    }

    Ok(serialized)
}
