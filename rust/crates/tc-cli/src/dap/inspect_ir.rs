//! Read-Only Inspection IR for DAP Watch / Hover `evaluate` (DR-V200-17).
//!
//! Strictly forbids function calls, mutations, assignments, or I/O (`E762`),
//! and normalizes identifiers to NFC so Thai variable names match reliably.

use std::collections::BTreeMap;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum InspectError {
    SideEffectForbidden(String),
    NotFound(String),
    InvalidExpr(String),
}

impl InspectError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::SideEffectForbidden(_) => "E762",
            Self::NotFound(_) => "E301",
            Self::InvalidExpr(_) => "E762",
        }
    }

    pub fn message(&self) -> &str {
        match self {
            Self::SideEffectForbidden(m) | Self::NotFound(m) | Self::InvalidExpr(m) => m,
        }
    }
}

/// Evaluate a Watch/Hover expression strictly read-only against a frame snapshot's
/// `locals`, `upvalues`, and `module_globals`.
/// Rejects calls `(...)`, assignments `=`, and statements with `E762`.
pub fn evaluate_readonly_expr(
    raw_expr: &str,
    locals: &[(String, String)],
    upvalues: &[(String, String)],
    module_globals: &BTreeMap<String, String>,
) -> Result<String, InspectError> {
    let trimmed = tc_unicode::normalize_nfc(raw_expr.trim());
    if trimmed.is_empty() {
        return Err(InspectError::InvalidExpr(String::from("นิพจน์ตรวจสอบว่างเปล่า")));
    }

    // Strict Read-Only Guard (E762): forbid calls, assignments, or statement keywords
    if trimmed.contains('(') || trimmed.contains(')') {
        return Err(InspectError::SideEffectForbidden(String::from(
            "[E762] ไม่อนุญาตการเรียกฟังก์ชันใน Watch/Hover (Read-Only Inspection IR)",
        )));
    }
    if trimmed.contains('=') || trimmed.contains(';') || trimmed.contains('\n') {
        return Err(InspectError::SideEffectForbidden(String::from(
            "[E762] ไม่อนุญาตการแก้ไขค่าหรือคำสั่งที่มีผลข้างเคียงใน Watch/Hover",
        )));
    }
    for kw in ["ให้ ", "นำเข้า ", "ลบ", "เขียน", "ปิด"] {
        if trimmed.starts_with(kw) {
            return Err(InspectError::SideEffectForbidden(String::from(
                "[E762] ไม่อนุญาตคำสั่งเปลี่ยนสถานะใน Watch/Hover",
            )));
        }
    }

    // Literal numbers / booleans / null
    if matches!(trimmed.as_str(), "จริง" | "เท็จ" | "ว่าง") || trimmed.parse::<i64>().is_ok() {
        return Ok(trimmed);
    }

    // Direct NFC lookup in Local -> Closure -> Module Read-Only
    if let Some((_, val)) = locals.iter().find(|(k, _)| tc_unicode::normalize_nfc(k) == trimmed) {
        return Ok(val.clone());
    }
    if let Some((_, val)) = upvalues.iter().find(|(k, _)| tc_unicode::normalize_nfc(k) == trimmed) {
        return Ok(val.clone());
    }
    if let Some(val) = module_globals.get(&trimmed) {
        return Ok(val.clone());
    }

    Err(InspectError::NotFound(format!(
        "ไม่พบตัวแปร \"{}\" ในเฟรมปัจจุบัน (ตรวจ Local/Closure/Module แล้ว)",
        trimmed
    )))
}
