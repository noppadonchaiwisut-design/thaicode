//! Bilingual Thai-English Bridge (`E2` — 94 Fixed Symbols, Canonical AST IR, Inlay Hints & Virtual View).
//!
//! Enforces `DR-V21-06`:
//! - Strictly governs the **94 fixed ThaiCode symbols**: 21 NFC keywords + 16 core built-ins + 57 stdlib functions
//! - NEVER modifies `.thc` source files and NEVER emits inlay hints on user-defined identifiers
//! - 3 display modes: `NativeThai` (default Mode 0), `BilingualAssist` (Mode 1), `VirtualEnglish` (Mode 2)
//! - Boundary Invariant: UTF-8 byte offset -> verify UAX #29 Extended Grapheme Cluster boundary
//!   (including `U+0E33` SARA AM, stacked marks, astral emoji) -> convert to UTF-16 (`E821` on violation).

use std::collections::{BTreeMap, BTreeSet};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value as JsonValue};
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;
use tc_syntax::ast::{AstArena, BinaryOp, ExprId, ExprKind, LogicalOp, StmtId, StmtKind, UnaryOp};
use tc_syntax::lexer::tokenize;
use tc_syntax::parser::parse_source_collecting;
use tc_syntax::tokens::{LiteralValue, TokenKind};
use tc_unicode::grapheme::iter_grapheme_byte_spans;
use tc_unicode::normalize_nfc;
use tc_unicode::position::{strip_leading_bom, ContentByteOffset, LineIndex};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum BilingualMode {
    Native,
    Assist,
    Virtual,
}

impl Default for BilingualMode {
    fn default() -> Self {
        Self::Native
    }
}

impl BilingualMode {
    pub fn parse(s: &str) -> Self {
        match s.trim().to_ascii_lowercase().as_str() {
            "assist" | "bilingual" | "1" => Self::Assist,
            "virtual" | "english" | "2" => Self::Virtual,
            _ => Self::Native,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SymbolCategory {
    Keyword,
    Builtin,
    Stdlib,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct BilingualSymbol {
    pub thai: &'static str,
    pub module: Option<&'static str>,
    pub english: &'static str,
    pub category: SymbolCategory,
    pub brief_en: &'static str,
}

/// Exact 94 fixed symbols: 21 NFC keywords + 16 core built-ins + 57 stdlib API functions.
pub const FIXED_94_SYMBOLS: [BilingualSymbol; 94] = [
    // === 21 NFC Keywords ===
    BilingualSymbol { thai: "นำเข้า", module: None, english: "import", category: SymbolCategory::Keyword, brief_en: "Import a module" },
    BilingualSymbol { thai: "จาก", module: None, english: "from", category: SymbolCategory::Keyword, brief_en: "Selective import source" },
    BilingualSymbol { thai: "เป็น", module: None, english: "as", category: SymbolCategory::Keyword, brief_en: "Import alias binding" },
    BilingualSymbol { thai: "ให้", module: None, english: "let", category: SymbolCategory::Keyword, brief_en: "Declare local variable" },
    BilingualSymbol { thai: "ถ้า", module: None, english: "if", category: SymbolCategory::Keyword, brief_en: "Conditional branch" },
    BilingualSymbol { thai: "หรือถ้า", module: None, english: "elif", category: SymbolCategory::Keyword, brief_en: "Else-if branch" },
    BilingualSymbol { thai: "ไม่งั้น", module: None, english: "else", category: SymbolCategory::Keyword, brief_en: "Fallback branch" },
    BilingualSymbol { thai: "ขณะที่", module: None, english: "while", category: SymbolCategory::Keyword, brief_en: "While loop" },
    BilingualSymbol { thai: "สำหรับ", module: None, english: "for", category: SymbolCategory::Keyword, brief_en: "Inclusive counting loop" },
    BilingualSymbol { thai: "ถึง", module: None, english: "to", category: SymbolCategory::Keyword, brief_en: "Inclusive upper bound" },
    BilingualSymbol { thai: "หยุด", module: None, english: "break", category: SymbolCategory::Keyword, brief_en: "Break out of loop" },
    BilingualSymbol { thai: "ข้าม", module: None, english: "continue", category: SymbolCategory::Keyword, brief_en: "Continue next loop iteration" },
    BilingualSymbol { thai: "นิยาม", module: None, english: "fn", category: SymbolCategory::Keyword, brief_en: "Define function" },
    BilingualSymbol { thai: "คืนค่า", module: None, english: "return", category: SymbolCategory::Keyword, brief_en: "Return value from function" },
    BilingualSymbol { thai: "จบ", module: None, english: "end", category: SymbolCategory::Keyword, brief_en: "Close block" },
    BilingualSymbol { thai: "และ", module: None, english: "and", category: SymbolCategory::Keyword, brief_en: "Short-circuit logical AND" },
    BilingualSymbol { thai: "หรือ", module: None, english: "or", category: SymbolCategory::Keyword, brief_en: "Short-circuit logical OR" },
    BilingualSymbol { thai: "ไม่", module: None, english: "not", category: SymbolCategory::Keyword, brief_en: "Logical NOT" },
    BilingualSymbol { thai: "จริง", module: None, english: "true", category: SymbolCategory::Keyword, brief_en: "Boolean true literal" },
    BilingualSymbol { thai: "เท็จ", module: None, english: "false", category: SymbolCategory::Keyword, brief_en: "Boolean false literal" },
    BilingualSymbol { thai: "ว่าง", module: None, english: "null", category: SymbolCategory::Keyword, brief_en: "Null literal" },
    // === 16 Core Built-ins ===
    BilingualSymbol { thai: "แสดง", module: None, english: "print", category: SymbolCategory::Builtin, brief_en: "Print space-separated values" },
    BilingualSymbol { thai: "ข้อความ", module: None, english: "str", category: SymbolCategory::Builtin, brief_en: "Convert value to string" },
    BilingualSymbol { thai: "ชนิด", module: None, english: "typeof", category: SymbolCategory::Builtin, brief_en: "Return Thai runtime type name" },
    BilingualSymbol { thai: "ตรวจชนิด", module: None, english: "assert_type", category: SymbolCategory::Builtin, brief_en: "Assert runtime type or E302" },
    BilingualSymbol { thai: "ตัวเลข", module: None, english: "num", category: SymbolCategory::Builtin, brief_en: "Parse ASCII number string" },
    BilingualSymbol { thai: "ขนาด", module: None, english: "len", category: SymbolCategory::Builtin, brief_en: "Length of string/list/dict/bytes" },
    BilingualSymbol { thai: "เพิ่มท้าย", module: None, english: "push", category: SymbolCategory::Builtin, brief_en: "Append element to list" },
    BilingualSymbol { thai: "ดึงท้าย", module: None, english: "pop", category: SymbolCategory::Builtin, brief_en: "Pop last element from list" },
    BilingualSymbol { thai: "ตัดช่วง", module: None, english: "slice", category: SymbolCategory::Builtin, brief_en: "Slice string or list" },
    BilingualSymbol { thai: "ค่าสัมบูรณ์", module: None, english: "abs", category: SymbolCategory::Builtin, brief_en: "Absolute value" },
    BilingualSymbol { thai: "รากที่สอง", module: None, english: "sqrt", category: SymbolCategory::Builtin, brief_en: "Square root" },
    BilingualSymbol { thai: "ปัดลง", module: None, english: "floor", category: SymbolCategory::Builtin, brief_en: "Floor to integer" },
    BilingualSymbol { thai: "เวลา", module: None, english: "clock", category: SymbolCategory::Builtin, brief_en: "Monotonic clock seconds" },
    BilingualSymbol { thai: "มีคีย์", module: None, english: "has_key", category: SymbolCategory::Builtin, brief_en: "Check key in ThaiDict" },
    BilingualSymbol { thai: "รายการคีย์", module: None, english: "keys", category: SymbolCategory::Builtin, brief_en: "List keys of ThaiDict" },
    BilingualSymbol { thai: "ลบคีย์", module: None, english: "del_key", category: SymbolCategory::Builtin, brief_en: "Delete key from ThaiDict" },
    // === 57 Stdlib Functions (8 Modules) ===
    // 1. มาตรฐาน/ไฟล์ (5)
    BilingualSymbol { thai: "ตรวจเส้นทางปลอดภัย", module: Some("มาตรฐาน/ไฟล์"), english: "safe_path", category: SymbolCategory::Stdlib, brief_en: "Validate sandboxed relative path" },
    BilingualSymbol { thai: "มีไฟล์", module: Some("มาตรฐาน/ไฟล์"), english: "file_exists", category: SymbolCategory::Stdlib, brief_en: "Check if file exists" },
    BilingualSymbol { thai: "อ่านข้อความ", module: Some("มาตรฐาน/ไฟล์"), english: "read_text", category: SymbolCategory::Stdlib, brief_en: "Read UTF-8 text file" },
    BilingualSymbol { thai: "เขียนข้อความ", module: Some("มาตรฐาน/ไฟล์"), english: "write_text", category: SymbolCategory::Stdlib, brief_en: "Write UTF-8 text file" },
    BilingualSymbol { thai: "ต่อท้ายข้อความ", module: Some("มาตรฐาน/ไฟล์"), english: "append_text", category: SymbolCategory::Stdlib, brief_en: "Append UTF-8 text to file" },
    // 2. มาตรฐาน/JSON (4)
    BilingualSymbol { thai: "แปลงเป็น_JSON", module: Some("มาตรฐาน/JSON"), english: "to_json", category: SymbolCategory::Stdlib, brief_en: "Serialize to strict RFC 8259 JSON" },
    BilingualSymbol { thai: "อ่าน_JSON", module: Some("มาตรฐาน/JSON"), english: "parse_json", category: SymbolCategory::Stdlib, brief_en: "Parse strict RFC 8259 JSON" },
    BilingualSymbol { thai: "อ่านไฟล์_JSON", module: Some("มาตรฐาน/JSON"), english: "read_json_file", category: SymbolCategory::Stdlib, brief_en: "Read & parse JSON file" },
    BilingualSymbol { thai: "เขียนไฟล์_JSON", module: Some("มาตรฐาน/JSON"), english: "write_json_file", category: SymbolCategory::Stdlib, brief_en: "Serialize & write JSON file" },
    // 3. มาตรฐาน/วันที่ (7)
    BilingualSymbol { thai: "เวลาไทยตอนนี้", module: Some("มาตรฐาน/วันที่"), english: "now_th", category: SymbolCategory::Stdlib, brief_en: "Current Asia/Bangkok UTC+7 datetime" },
    BilingualSymbol { thai: "ตรวจปีอธิกสุรทิน_พศ", module: Some("มาตรฐาน/วันที่"), english: "is_leap_be", category: SymbolCategory::Stdlib, brief_en: "Check Buddhist Era leap year" },
    BilingualSymbol { thai: "สร้างวันที่_พศ", module: Some("มาตรฐาน/วันที่"), english: "date_be", category: SymbolCategory::Stdlib, brief_en: "Construct Buddhist Era date" },
    BilingualSymbol { thai: "สร้างวันเวลา_พศ", module: Some("มาตรฐาน/วันที่"), english: "datetime_be", category: SymbolCategory::Stdlib, brief_en: "Construct Buddhist Era datetime" },
    BilingualSymbol { thai: "จัดรูปแบบวันที่ไทย", module: Some("มาตรฐาน/วันที่"), english: "format_thai_date", category: SymbolCategory::Stdlib, brief_en: "Format Thai BE date string" },
    BilingualSymbol { thai: "อ่าน_ISO8601", module: Some("มาตรฐาน/วันที่"), english: "parse_iso8601", category: SymbolCategory::Stdlib, brief_en: "Parse timezone-aware ISO 8601" },
    BilingualSymbol { thai: "แปลงเป็น_ISO8601", module: Some("มาตรฐาน/วันที่"), english: "to_iso8601", category: SymbolCategory::Stdlib, brief_en: "Format as ISO 8601 string" },
    // 4. มาตรฐาน/เงินบาท (9)
    BilingualSymbol { thai: "แปลงเลขอารบิก", module: Some("มาตรฐาน/เงินบาท"), english: "to_arabic_digits", category: SymbolCategory::Stdlib, brief_en: "Convert Thai digits to ASCII 0-9" },
    BilingualSymbol { thai: "แปลงเลขไทย", module: Some("มาตรฐาน/เงินบาท"), english: "to_thai_digits", category: SymbolCategory::Stdlib, brief_en: "Convert ASCII digits to Thai" },
    BilingualSymbol { thai: "แปลงตัวเลข", module: Some("มาตรฐาน/เงินบาท"), english: "parse_decimal", category: SymbolCategory::Stdlib, brief_en: "Parse exact Decimal number" },
    BilingualSymbol { thai: "เงินบาท", module: Some("มาตรฐาน/เงินบาท"), english: "baht", category: SymbolCategory::Stdlib, brief_en: "Format exact Thai Baht (GDA prec=28)" },
    BilingualSymbol { thai: "บวก", module: Some("มาตรฐาน/เงินบาท"), english: "dec_add", category: SymbolCategory::Stdlib, brief_en: "Exact Decimal addition" },
    BilingualSymbol { thai: "ลบ", module: Some("มาตรฐาน/เงินบาท"), english: "dec_sub", category: SymbolCategory::Stdlib, brief_en: "Exact Decimal subtraction" },
    BilingualSymbol { thai: "คูณ", module: Some("มาตรฐาน/เงินบาท"), english: "dec_mul", category: SymbolCategory::Stdlib, brief_en: "Exact Decimal multiplication" },
    BilingualSymbol { thai: "คำนวณภาษี_VAT", module: Some("มาตรฐาน/เงินบาท"), english: "calc_vat", category: SymbolCategory::Stdlib, brief_en: "Compute exact Thai VAT" },
    BilingualSymbol { thai: "แบ่งเงินบาท", module: Some("มาตรฐาน/เงินบาท"), english: "split_baht", category: SymbolCategory::Stdlib, brief_en: "Split Baht without losing satang" },
    // 5. มาตรฐาน/ไบต์ (11)
    BilingualSymbol { thai: "จากข้อความ", module: Some("มาตรฐาน/ไบต์"), english: "from_text", category: SymbolCategory::Stdlib, brief_en: "UTF-8 encode string to bytes" },
    BilingualSymbol { thai: "เป็นข้อความ", module: Some("มาตรฐาน/ไบต์"), english: "to_text", category: SymbolCategory::Stdlib, brief_en: "UTF-8 decode bytes to string" },
    BilingualSymbol { thai: "จากรายการ", module: Some("มาตรฐาน/ไบต์"), english: "from_list", category: SymbolCategory::Stdlib, brief_en: "Build bytes from u8 list" },
    BilingualSymbol { thai: "เป็นรายการ", module: Some("มาตรฐาน/ไบต์"), english: "to_list", category: SymbolCategory::Stdlib, brief_en: "Convert bytes to u8 list" },
    BilingualSymbol { thai: "จากฐานสิบหก", module: Some("มาตรฐาน/ไบต์"), english: "from_hex", category: SymbolCategory::Stdlib, brief_en: "Decode hex string to bytes" },
    BilingualSymbol { thai: "เป็นฐานสิบหก", module: Some("มาตรฐาน/ไบต์"), english: "to_hex", category: SymbolCategory::Stdlib, brief_en: "Encode bytes to lowercase hex" },
    BilingualSymbol { thai: "จากฐานหกสิบสี่", module: Some("มาตรฐาน/ไบต์"), english: "from_base64", category: SymbolCategory::Stdlib, brief_en: "Decode Base64/Base64URL to bytes" },
    BilingualSymbol { thai: "เป็นฐานหกสิบสี่", module: Some("มาตรฐาน/ไบต์"), english: "to_base64", category: SymbolCategory::Stdlib, brief_en: "Encode bytes to Base64/Base64URL" },
    BilingualSymbol { thai: "ต่อ", module: Some("มาตรฐาน/ไบต์"), english: "concat_bytes", category: SymbolCategory::Stdlib, brief_en: "Concatenate two byte sequences" },
    BilingualSymbol { thai: "สร้างตัวสร้างไบต์", module: Some("มาตรฐาน/ไบต์"), english: "bytes_builder", category: SymbolCategory::Stdlib, brief_en: "Create mutable byte builder" },
    BilingualSymbol { thai: "ตัวถอดรหัสสตรีม", module: Some("มาตรฐาน/ไบต์"), english: "stream_decoder", category: SymbolCategory::Stdlib, brief_en: "Create incremental UTF-8 decoder" },
    // 6. มาตรฐาน/ทรัพยากร (6)
    BilingualSymbol { thai: "สร้าง", module: Some("มาตรฐาน/ทรัพยากร"), english: "res_create", category: SymbolCategory::Stdlib, brief_en: "Create managed resource handle" },
    BilingualSymbol { thai: "ใช้ทรัพยากร", module: Some("มาตรฐาน/ทรัพยากร"), english: "with_resource", category: SymbolCategory::Stdlib, brief_en: "Run callback with guaranteed close" },
    BilingualSymbol { thai: "เปิดขอบเขต", module: Some("มาตรฐาน/ทรัพยากร"), english: "open_scope", category: SymbolCategory::Stdlib, brief_en: "Open LIFO resource arena scope" },
    BilingualSymbol { thai: "ปิด", module: Some("มาตรฐาน/ทรัพยากร"), english: "res_close", category: SymbolCategory::Stdlib, brief_en: "Close managed resource" },
    BilingualSymbol { thai: "สถานะ", module: Some("มาตรฐาน/ทรัพยากร"), english: "res_state", category: SymbolCategory::Stdlib, brief_en: "Inspect resource 5-state lifecycle" },
    BilingualSymbol { thai: "ยังไม่ปิด", module: Some("มาตรฐาน/ทรัพยากร"), english: "res_is_open", category: SymbolCategory::Stdlib, brief_en: "True if resource is open" },
    // 7. มาตรฐาน/ฐานข้อมูล (11)
    BilingualSymbol { thai: "เปิด", module: Some("มาตรฐาน/ฐานข้อมูล"), english: "db_open", category: SymbolCategory::Stdlib, brief_en: "Open hardened SQLite database" },
    BilingualSymbol { thai: "ปิด", module: Some("มาตรฐาน/ฐานข้อมูล"), english: "db_close", category: SymbolCategory::Stdlib, brief_en: "Close SQLite database handle" },
    BilingualSymbol { thai: "คำสั่ง", module: Some("มาตรฐาน/ฐานข้อมูล"), english: "db_exec", category: SymbolCategory::Stdlib, brief_en: "Execute parameterized SQL" },
    BilingualSymbol { thai: "สอบถาม", module: Some("มาตรฐาน/ฐานข้อมูล"), english: "db_query", category: SymbolCategory::Stdlib, brief_en: "Query SQLite rows" },
    BilingualSymbol { thai: "สอบถามแถวเดียว", module: Some("มาตรฐาน/ฐานข้อมูล"), english: "db_query_one", category: SymbolCategory::Stdlib, brief_en: "Query single SQLite row" },
    BilingualSymbol { thai: "ทำในทรานแซกชัน", module: Some("มาตรฐาน/ฐานข้อมูล"), english: "db_transaction", category: SymbolCategory::Stdlib, brief_en: "Run SQLite transaction" },
    BilingualSymbol { thai: "สำรองฐานข้อมูล", module: Some("มาตรฐาน/ฐานข้อมูล"), english: "db_backup", category: SymbolCategory::Stdlib, brief_en: "Online SQLite backup" },
    BilingualSymbol { thai: "ตรวจความสมบูรณ์", module: Some("มาตรฐาน/ฐานข้อมูล"), english: "db_integrity", category: SymbolCategory::Stdlib, brief_en: "Run SQLite PRAGMA integrity_check" },
    BilingualSymbol { thai: "สร้างคีย์เรียงไทย", module: Some("มาตรฐาน/ฐานข้อมูล"), english: "thai_sort_key", category: SymbolCategory::Stdlib, brief_en: "Build Thai collation sort key" },
    BilingualSymbol { thai: "สร้างคีย์ตัวเลขแม่นยำ", module: Some("มาตรฐาน/ฐานข้อมูล"), english: "decimal_sort_key", category: SymbolCategory::Stdlib, brief_en: "Build exact Decimal sort key" },
    BilingualSymbol { thai: "โหมดบันทึก", module: Some("มาตรฐาน/ฐานข้อมูล"), english: "db_journal_mode", category: SymbolCategory::Stdlib, brief_en: "Query SQLite journal mode" },
    // 8. มาตรฐาน/เว็บ (4)
    BilingualSymbol { thai: "ส่งคำขอ", module: Some("มาตรฐาน/เว็บ"), english: "http_request", category: SymbolCategory::Stdlib, brief_en: "Send SSRF-guarded HTTP/1.1 request" },
    BilingualSymbol { thai: "ดึงข้อมูล", module: Some("มาตรฐาน/เว็บ"), english: "http_get", category: SymbolCategory::Stdlib, brief_en: "Send HTTP GET request" },
    BilingualSymbol { thai: "ส่งข้อมูล", module: Some("มาตรฐาน/เว็บ"), english: "http_post", category: SymbolCategory::Stdlib, brief_en: "Send HTTP POST request" },
    BilingualSymbol { thai: "เริ่มเซิร์ฟเวอร์", module: Some("มาตรฐาน/เว็บ"), english: "http_serve", category: SymbolCategory::Stdlib, brief_en: "Start local HTTP/1.1 server" },
];

pub fn lookup_fixed_symbol(thai_nfc: &str, module_hint: Option<&str>) -> Option<&'static BilingualSymbol> {
    match module_hint {
        // Strict module-scoped lookup: NEVER fall through to unrelated modules on miss.
        Some(mod_name) => FIXED_94_SYMBOLS
            .iter()
            .find(|s| s.thai == thai_nfc && s.module == Some(mod_name)),
        // Unqualified lookup: strictly 21 keywords + 16 core builtins (NEVER stdlib member names).
        None => FIXED_94_SYMBOLS
            .iter()
            .find(|s| s.thai == thai_nfc && s.module.is_none()),
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct InlayHintEntry {
    pub line: u32,
    pub character: u32,
    pub label: String,
    pub tooltip: String,
    pub padding_left: bool,
    pub padding_right: bool,
    pub thai_symbol: String,
}

/// Collect imported stdlib module alias bindings (`alias -> "มาตรฐาน/..."`) from tokens.
pub fn collect_stdlib_aliases(source: &str) -> BTreeMap<String, String> {
    let mut map = BTreeMap::new();
    let Ok(lexed) = tokenize(source) else {
        return map;
    };
    let toks = &lexed.tokens;
    let mut i = 0usize;
    while i < toks.len() {
        // `นำเข้า "มาตรฐาน/..." เป็น alias`
        if toks[i].kind == TokenKind::Import
            && i.saturating_add(3) < toks.len()
            && toks[i.saturating_add(1)].kind == TokenKind::StringLit
            && toks[i.saturating_add(2)].kind == TokenKind::As
            && toks[i.saturating_add(3)].kind == TokenKind::Ident
        {
            if let LiteralValue::Str(mod_path) = &toks[i.saturating_add(1)].literal {
                let nfc_mod = normalize_nfc(mod_path);
                if nfc_mod.starts_with("มาตรฐาน/") {
                    map.insert(normalize_nfc(&toks[i.saturating_add(3)].lexeme), nfc_mod);
                }
            }
            i = i.saturating_add(4);
            continue;
        }
        i = i.saturating_add(1);
    }
    map
}

/// Verify that `byte_off` is strictly on an Extended Grapheme Cluster boundary (UAX #29).
fn ensure_grapheme_boundary(boundaries: &BTreeSet<usize>, byte_off: usize) -> Result<(), Diagnostic> {
    if boundaries.contains(&byte_off) {
        Ok(())
    } else {
        Err(Diagnostic::new(
            "E821",
            "bilingual_ir",
            format!(
                "ตรวจพบความคลาดเคลื่อนของขอบเขต Extended Grapheme Cluster ระหว่างคำนวณ Inlay Hint (byte_offset={})",
                byte_off
            ),
            "หยุดและรายงานบั๊กพร้อมซอร์สโค้ดที่มีสระ/วรรณยุกต์ไทยหรืออีโมจินอก BMP",
        )
        .with_span(None, SourceSpan::point(1, 1, 1, byte_off as u32))
        .with_meta("bilingual_ir", "grapheme_boundary_violation", false))
    }
}

/// Compute Bilingual Inlay Hints strictly for the 94 fixed symbols (NEVER user identifiers).
///
/// Enforces the UAX #29 Extended Grapheme Cluster boundary invariant (`E821`) before
/// converting offsets to LSP UTF-16 (`utf16 == true`) or UTF-8 (`utf16 == false`).
pub fn compute_bilingual_inlay_hints(
    source: &str,
    mode: BilingualMode,
    utf16: bool,
) -> Result<Vec<InlayHintEntry>, Diagnostic> {
    if mode == BilingualMode::Native {
        return Ok(Vec::new());
    }
    let Ok(lexed) = tokenize(source) else {
        return Ok(Vec::new());
    };
    let (content, _) = strip_leading_bom(source);
    let index = LineIndex::new(source);
    let aliases = collect_stdlib_aliases(source);

    // Precompute exact UAX #29 Extended Grapheme Cluster boundaries on BOM-stripped content
    let mut boundaries: BTreeSet<usize> = BTreeSet::new();
    boundaries.insert(0);
    for (s, e) in iter_grapheme_byte_spans(content) {
        boundaries.insert(s);
        boundaries.insert(e);
    }
    boundaries.insert(content.len());

    let mut hints = Vec::new();
    let toks = &lexed.tokens;
    for (idx, tok) in toks.iter().enumerate() {
        let nfc = normalize_nfc(&tok.lexeme);
        let sym: Option<&BilingualSymbol> = match tok.kind {
            TokenKind::Let
            | TokenKind::If
            | TokenKind::Elif
            | TokenKind::Else
            | TokenKind::End
            | TokenKind::While
            | TokenKind::For
            | TokenKind::To
            | TokenKind::Func
            | TokenKind::Return
            | TokenKind::And
            | TokenKind::Or
            | TokenKind::Not
            | TokenKind::True
            | TokenKind::False
            | TokenKind::Nil
            | TokenKind::Break
            | TokenKind::Continue
            | TokenKind::Import
            | TokenKind::From
            | TokenKind::As => lookup_fixed_symbol(&nfc, None).filter(|s| s.category == SymbolCategory::Keyword),
            TokenKind::Ident => {
                // Case 1: member access `alias.stdlib_fn` -> only if `alias` is a known stdlib module!
                let prev_is_dot = idx >= 2 && toks[idx.saturating_sub(1)].kind == TokenKind::Dot;
                if prev_is_dot {
                    let mod_alias = normalize_nfc(&toks[idx.saturating_sub(2)].lexeme);
                    if let Some(mod_name) = aliases.get(&mod_alias) {
                        lookup_fixed_symbol(&nfc, Some(mod_name.as_str()))
                            .filter(|s| s.category == SymbolCategory::Stdlib)
                    } else {
                        None
                    }
                } else {
                    // Case 2: direct core built-in call `แสดง(...)` (NEVER annotate user variables!)
                    let next_is_lparen = idx.saturating_add(1) < toks.len()
                        && toks[idx.saturating_add(1)].kind == TokenKind::LParen;
                    if next_is_lparen {
                        lookup_fixed_symbol(&nfc, None).filter(|s| s.category == SymbolCategory::Builtin)
                    } else {
                        None
                    }
                }
            }
            _ => None,
        };

        let Some(entry) = sym else { continue };
        let byte_end = (tok.span.byte_end as usize).min(content.len());
        // Strict Boundary Invariant check (UTF-8 -> UAX #29 -> UTF-16)
        ensure_grapheme_boundary(&boundaries, byte_end)?;

        let (line, character) = if utf16 {
            let (l, c) = index.offset_to_lsp_utf16(content, ContentByteOffset(byte_end as u32));
            (l, c.0)
        } else {
            let (l0, line_byte) = index.line_of_offset(ContentByteOffset(byte_end as u32));
            (l0 as u32, (byte_end as u32).saturating_sub(line_byte))
        };

        hints.push(InlayHintEntry {
            line,
            character,
            label: format!(":{}", entry.english),
            tooltip: format!("{} ({}) — {}", entry.thai, entry.english, entry.brief_en),
            padding_left: false,
            padding_right: true,
            thai_symbol: entry.thai.to_string(),
        });
    }

    Ok(hints)
}

/// Mode 2: Render a read-only Virtual English projection (`thc-en://...`) without modifying `.thc`.
/// Translates ONLY the 94 fixed symbols while leaving all user identifiers, strings, and comments intact.
pub fn render_virtual_english_view(source: &str) -> String {
    let Ok(lexed) = tokenize(source) else {
        return source.to_string();
    };
    let (content, bom_len) = strip_leading_bom(source);
    let aliases = collect_stdlib_aliases(source);
    let toks = &lexed.tokens;

    let mut out = String::with_capacity(content.len().saturating_add(64));
    if bom_len > 0 {
        out.push('\u{FEFF}');
    }
    let mut cursor = 0usize;

    for (idx, tok) in toks.iter().enumerate() {
        let start = (tok.span.byte_start as usize).min(content.len());
        let end = (tok.span.byte_end as usize).min(content.len());
        if start < cursor || start >= end {
            continue;
        }
        let nfc = normalize_nfc(&tok.lexeme);
        let replacement: Option<&'static str> = match tok.kind {
            TokenKind::Let
            | TokenKind::If
            | TokenKind::Elif
            | TokenKind::Else
            | TokenKind::End
            | TokenKind::While
            | TokenKind::For
            | TokenKind::To
            | TokenKind::Func
            | TokenKind::Return
            | TokenKind::And
            | TokenKind::Or
            | TokenKind::Not
            | TokenKind::True
            | TokenKind::False
            | TokenKind::Nil
            | TokenKind::Break
            | TokenKind::Continue
            | TokenKind::Import
            | TokenKind::From
            | TokenKind::As => lookup_fixed_symbol(&nfc, None).map(|s| s.english),
            TokenKind::Ident => {
                let prev_is_dot = idx >= 2 && toks[idx.saturating_sub(1)].kind == TokenKind::Dot;
                if prev_is_dot {
                    let mod_alias = normalize_nfc(&toks[idx.saturating_sub(2)].lexeme);
                    aliases
                        .get(&mod_alias)
                        .and_then(|m| lookup_fixed_symbol(&nfc, Some(m.as_str())))
                        .map(|s| s.english)
                } else if idx.saturating_add(1) < toks.len()
                    && toks[idx.saturating_add(1)].kind == TokenKind::LParen
                {
                    lookup_fixed_symbol(&nfc, None)
                        .filter(|s| s.category == SymbolCategory::Builtin)
                        .map(|s| s.english)
                } else {
                    None
                }
            }
            _ => None,
        };

        if let Some(en) = replacement {
            out.push_str(&content[cursor..start]);
            out.push_str(en);
            cursor = end;
        }
    }
    out.push_str(&content[cursor..]);
    out
}

fn span_json(sp: SourceSpan) -> JsonValue {
    json!({
        "line": sp.line,
        "end_line": sp.end_line,
        "col": sp.col,
        "end_col": sp.end_col,
        "display_col": sp.display_col,
        "byte_start": sp.byte_start,
        "byte_end": sp.byte_end
    })
}

fn ident_ir(name: &str, module_hint: Option<&str>) -> JsonValue {
    let nfc = normalize_nfc(name);
    let sym = lookup_fixed_symbol(&nfc, module_hint);
    let is_user_ident = sym.is_none();
    json!({
        "name": nfc,
        "is_user_ident": is_user_ident,
        "canonical_en": sym.map(|s| s.english)
    })
}

fn expr_to_canonical_json(arena: &AstArena, id: ExprId, aliases: &BTreeMap<String, String>) -> JsonValue {
    let node = &arena.exprs[id.index()];
    let sp = span_json(node.span);
    match &node.kind {
        ExprKind::Literal(lit) => match lit {
            LiteralValue::Int(v) => json!({ "kind": "LiteralInt", "value": v, "span": sp }),
            LiteralValue::BigInt(raw) => json!({ "kind": "LiteralBigInt", "value": raw, "span": sp }),
            LiteralValue::Float(v) => json!({ "kind": "LiteralFloat", "value": v, "span": sp }),
            LiteralValue::Str(s) => json!({ "kind": "LiteralString", "value": s, "span": sp }),
            LiteralValue::Bool(b) => json!({ "kind": "LiteralBool", "value": b, "canonical_en": if *b { "true" } else { "false" }, "span": sp }),
            LiteralValue::None => json!({ "kind": "LiteralNull", "canonical_en": "null", "span": sp }),
        },
        ExprKind::Identifier(name) => {
            let mut obj = ident_ir(name, None);
            obj["kind"] = json!("Identifier");
            obj["span"] = sp;
            obj
        }
        ExprKind::Grouping(inner) => json!({
            "kind": "Grouping",
            "expr": expr_to_canonical_json(arena, *inner, aliases),
            "span": sp
        }),
        ExprKind::Unary { op, operand } => {
            let op_s = match op {
                UnaryOp::Neg => "-",
                UnaryOp::Pos => "+",
                UnaryOp::Not => "not",
            };
            json!({
                "kind": "Unary",
                "op": op_s,
                "operand": expr_to_canonical_json(arena, *operand, aliases),
                "span": sp
            })
        }
        ExprKind::Binary { left, op, right } => {
            let op_s = match op {
                BinaryOp::Add => "+",
                BinaryOp::Sub => "-",
                BinaryOp::Mul => "*",
                BinaryOp::Div => "/",
                BinaryOp::Mod => "%",
                BinaryOp::Pow => "**",
                BinaryOp::Eq => "==",
                BinaryOp::Neq => "!=",
                BinaryOp::Lt => "<",
                BinaryOp::Gt => ">",
                BinaryOp::Lte => "<=",
                BinaryOp::Gte => ">=",
            };
            json!({
                "kind": "Binary",
                "op": op_s,
                "left": expr_to_canonical_json(arena, *left, aliases),
                "right": expr_to_canonical_json(arena, *right, aliases),
                "span": sp
            })
        }
        ExprKind::Logical { left, op, right } => {
            let op_s = match op {
                LogicalOp::And => "and",
                LogicalOp::Or => "or",
            };
            json!({
                "kind": "Logical",
                "op": op_s,
                "left": expr_to_canonical_json(arena, *left, aliases),
                "right": expr_to_canonical_json(arena, *right, aliases),
                "span": sp
            })
        }
        ExprKind::Call { callee, args } => json!({
            "kind": "Call",
            "callee": expr_to_canonical_json(arena, *callee, aliases),
            "args": args.iter().map(|a| expr_to_canonical_json(arena, *a, aliases)).collect::<Vec<_>>(),
            "span": sp
        }),
        ExprKind::Index { target, index } => json!({
            "kind": "Index",
            "target": expr_to_canonical_json(arena, *target, aliases),
            "index": expr_to_canonical_json(arena, *index, aliases),
            "span": sp
        }),
        ExprKind::GetAttr { target, attr, attr_span } => {
            let mod_hint = match &arena.exprs[target.index()].kind {
                ExprKind::Identifier(alias_name) => aliases.get(&normalize_nfc(alias_name)).map(String::as_str),
                _ => None,
            };
            json!({
                "kind": "GetAttr",
                "target": expr_to_canonical_json(arena, *target, aliases),
                "attr": ident_ir(attr, mod_hint),
                "attr_span": span_json(*attr_span),
                "span": sp
            })
        }
        ExprKind::List(items) => json!({
            "kind": "List",
            "items": items.iter().map(|e| expr_to_canonical_json(arena, *e, aliases)).collect::<Vec<_>>(),
            "span": sp
        }),
        ExprKind::Dict(pairs) => json!({
            "kind": "Dict",
            "entries": pairs.iter().map(|(k, v)| json!({
                "key": expr_to_canonical_json(arena, *k, aliases),
                "value": expr_to_canonical_json(arena, *v, aliases)
            })).collect::<Vec<_>>(),
            "span": sp
        }),
    }
}

fn stmt_to_canonical_json(arena: &AstArena, id: StmtId, aliases: &BTreeMap<String, String>) -> JsonValue {
    let node = &arena.stmts[id.index()];
    let sp = span_json(node.span);
    match &node.kind {
        StmtKind::Import { specifier, alias, .. } => json!({
            "kind": "Import",
            "canonical_kw": "import",
            "specifier": specifier,
            "alias": { "name": normalize_nfc(alias), "is_user_ident": true },
            "span": sp
        }),
        StmtKind::FromImport { specifier, items, .. } => json!({
            "kind": "FromImport",
            "canonical_kw": "from",
            "specifier": specifier,
            "items": items.iter().map(|it| json!({
                "name": ident_ir(&it.name, Some(specifier.as_str())),
                "alias": it.alias.as_ref().map(|a| json!({ "name": normalize_nfc(a), "is_user_ident": true }))
            })).collect::<Vec<_>>(),
            "span": sp
        }),
        StmtKind::Let { name, value, .. } => json!({
            "kind": "Let",
            "canonical_kw": "let",
            "name": { "name": normalize_nfc(name), "is_user_ident": true },
            "value": expr_to_canonical_json(arena, *value, aliases),
            "span": sp
        }),
        StmtKind::Assign { name, value, .. } => json!({
            "kind": "Assign",
            "name": { "name": normalize_nfc(name), "is_user_ident": true },
            "value": expr_to_canonical_json(arena, *value, aliases),
            "span": sp
        }),
        StmtKind::IndexAssign { target, index, value } => json!({
            "kind": "IndexAssign",
            "target": expr_to_canonical_json(arena, *target, aliases),
            "index": expr_to_canonical_json(arena, *index, aliases),
            "value": expr_to_canonical_json(arena, *value, aliases),
            "span": sp
        }),
        StmtKind::If { condition, then_body, elif_branches, else_body } => json!({
            "kind": "If",
            "canonical_kw": "if",
            "condition": expr_to_canonical_json(arena, *condition, aliases),
            "then_body": then_body.iter().map(|s| stmt_to_canonical_json(arena, *s, aliases)).collect::<Vec<_>>(),
            "elif_branches": elif_branches.iter().map(|b| json!({
                "canonical_kw": "elif",
                "condition": expr_to_canonical_json(arena, b.condition, aliases),
                "body": b.body.iter().map(|s| stmt_to_canonical_json(arena, *s, aliases)).collect::<Vec<_>>()
            })).collect::<Vec<_>>(),
            "else_body": else_body.as_ref().map(|b| b.iter().map(|s| stmt_to_canonical_json(arena, *s, aliases)).collect::<Vec<_>>()),
            "span": sp
        }),
        StmtKind::While { condition, body } => json!({
            "kind": "While",
            "canonical_kw": "while",
            "condition": expr_to_canonical_json(arena, *condition, aliases),
            "body": body.iter().map(|s| stmt_to_canonical_json(arena, *s, aliases)).collect::<Vec<_>>(),
            "span": sp
        }),
        StmtKind::For { var_name, start, end, body, .. } => json!({
            "kind": "For",
            "canonical_kw": "for",
            "var": { "name": normalize_nfc(var_name), "is_user_ident": true },
            "start": expr_to_canonical_json(arena, *start, aliases),
            "end": expr_to_canonical_json(arena, *end, aliases),
            "body": body.iter().map(|s| stmt_to_canonical_json(arena, *s, aliases)).collect::<Vec<_>>(),
            "span": sp
        }),
        StmtKind::FuncDecl { name, params, body, .. } => json!({
            "kind": "FuncDecl",
            "canonical_kw": "fn",
            "name": { "name": normalize_nfc(name), "is_user_ident": true },
            "params": params.iter().map(|(p, _)| json!({ "name": normalize_nfc(p), "is_user_ident": true })).collect::<Vec<_>>(),
            "body": body.iter().map(|s| stmt_to_canonical_json(arena, *s, aliases)).collect::<Vec<_>>(),
            "span": sp
        }),
        StmtKind::Return(opt) => json!({
            "kind": "Return",
            "canonical_kw": "return",
            "value": opt.map(|e| expr_to_canonical_json(arena, e, aliases)),
            "span": sp
        }),
        StmtKind::Break => json!({ "kind": "Break", "canonical_kw": "break", "span": sp }),
        StmtKind::Continue => json!({ "kind": "Continue", "canonical_kw": "continue", "span": sp }),
        StmtKind::Expr(e) => json!({
            "kind": "ExprStmt",
            "expr": expr_to_canonical_json(arena, *e, aliases),
            "span": sp
        }),
    }
}

/// Export a `.thc` source file as Canonical AST IR JSON (`thc ast --format=canonical-json`).
pub fn export_canonical_ast_json(source: &str, target: &str) -> Result<JsonValue, Vec<Diagnostic>> {
    let parsed = parse_source_collecting(source);
    if !parsed.errors.is_empty() {
        return Err(parsed.errors);
    }
    let aliases = collect_stdlib_aliases(source);
    let body: Vec<JsonValue> = parsed
        .arena
        .program
        .iter()
        .map(|s| stmt_to_canonical_json(&parsed.arena, *s, &aliases))
        .collect();
    Ok(json!({
        "schema_version": "thaicode-canonical-ast-1.0",
        "tool_version": tc_core::TOOL_VERSION,
        "lang_spec": tc_core::LANG_SPEC_VERSION,
        "fixed_symbol_count": FIXED_94_SYMBOLS.len(),
        "target": target,
        "statements": body
    }))
}
