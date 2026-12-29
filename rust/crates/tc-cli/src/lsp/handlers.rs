//! LSP 3.17 Language Intelligence Handlers backed by `tc-unicode`, `tc-syntax`, `tc-compiler`
//! (Diagnostics, Semantic Tokens, Hover, Go-to-Definition, Completion, Formatting, Code Actions).

use gen_lsp_types::{
    CompletionItemKind, DiagnosticSeverity, Position, Range, TextEdit,
};
use serde_json::{json, Value as JsonValue};
use tc_compiler::resolver::resolve_program;
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;
use tc_service::bilingual::{
    collect_stdlib_aliases, compute_bilingual_inlay_hints, lookup_fixed_symbol, BilingualMode,
};
use tc_syntax::fmt::{format_source, EolPolicy, DEFAULT_MAX_WIDTH};
use tc_syntax::lexer::tokenize;
use tc_syntax::migrate::migrate_source;
use tc_syntax::parser::parse_source_collecting;
use tc_syntax::tokens::TokenKind;
use tc_unicode::position::{strip_leading_bom, ContentByteOffset, LineIndex};

use crate::lsp::edits::merge_non_overlapping;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LspEncoding {
    Utf16,
    Utf8,
}

impl LspEncoding {
    pub const fn as_wire_str(self) -> &'static str {
        match self {
            Self::Utf16 => "utf-16",
            Self::Utf8 => "utf-8",
        }
    }
}

pub const SEMANTIC_TOKEN_TYPES: [&str; 7] = [
    "keyword",   // 0
    "function",  // 1
    "variable",  // 2
    "string",    // 3
    "number",    // 4
    "comment",   // 5
    "operator",  // 6
];

const KEYWORDS_21: [(&str, &str); 21] = [
    ("ให้", "ประกาศตัวแปรใหม่ในขอบเขตปัจจุบัน (`ให้ ชื่อ = ค่า`)"),
    ("ถ้า", "เริ่มต้นเงื่อนไข (`ถ้า เงื่อนไข ... จบ`)"),
    ("หรือถ้า", "เงื่อนไขทางเลือกรอง (`หรือถ้า เงื่อนไข ...`)"),
    ("ไม่งั้น", "บล็อกทางเลือกเมื่อเงื่อนไข `ถ้า` เป็นเท็จ"),
    ("จบ", "ปิดท้ายบล็อก `ถ้า`, `ขณะที่`, `สำหรับ`, หรือ `นิยาม`"),
    ("ขณะที่", "วนซ้ำตราบเท่าที่เงื่อนไขเป็นจริง"),
    ("สำหรับ", "วนซ้ำช่วงจำนวนเต็ม (`สำหรับ ก = 1 ถึง 10`)"),
    ("ถึง", "ระบุขอบเขตบน (รวมปลาย) ของลูป `สำหรับ`"),
    ("นิยาม", "ประกาศฟังก์ชันใหม่ (`นิยาม ชื่อ(พารามิเตอร์) ... จบ`)"),
    ("คืนค่า", "ส่งค่ากลับจากฟังก์ชัน"),
    ("และ", "ตัวดำเนินการตรรกะ AND แบบลัดวงจร (short-circuit)"),
    ("หรือ", "ตัวดำเนินการตรรกะ OR แบบลัดวงจร (short-circuit)"),
    ("ไม่", "ตัวดำเนินการตรรกะ NOT"),
    ("จริง", "ค่าตรรกะจริง (`true`)"),
    ("เท็จ", "ค่าตรรกะเท็จ (`false`)"),
    ("ว่าง", "ค่าว่าง (`null`)"),
    ("หยุด", "ออกจากลูปทันที (`break`)"),
    ("ข้าม", "ข้ามไปยังรอบถัดไปของลูป (`continue`)"),
    ("นำเข้า", "นำเข้าโมดูล (`นำเข้า \"มาตรฐาน/เงินบาท\" เป็น เงิน`)"),
    ("จาก", "นำเข้าสมาชิกเจาะจงจากโมดูล (`จาก \"...\" นำเข้า ชื่อ`)"),
    ("เป็น", "กำหนดชื่อย่อ (alias) ในคำสั่งนำเข้า"),
];

const CORE_16_BUILTINS: [(&str, &str); 16] = [
    ("แสดง", "แสดง(...ค่า) — พิมพ์ค่าออก stdout คั่นด้วยช่องว่าง คืนค่า ว่าง"),
    ("ข้อความ", "ข้อความ(ค่า) — แปลงค่าเป็นข้อความ"),
    ("ชนิด", "ชนิด(ค่า) — คืนชื่อชนิดภาษาไทยของค่า"),
    ("ตรวจชนิด", "ตรวจชนิด(ค่า, ชื่อชนิด) — ยืนยันชนิดข้อมูล (หรือ 'ใดๆ') มิฉะนั้น E302"),
    ("ตัวเลข", "ตัวเลข(ค่า) — แปลงข้อความตัวเลขอารบิกหรือคืนตัวเลขจำกัด"),
    ("ขนาด", "ขนาด(ชุด) — คืนจำนวนอักขระ/สมาชิกของ ข้อความ รายการ พจนานุกรม หรือไบต์"),
    ("เพิ่มท้าย", "เพิ่มท้าย(รายการ, ค่า) — เพิ่มสมาชิกต่อท้ายรายการ คืนขนาดใหม่"),
    ("ดึงท้าย", "ดึงท้าย(รายการ) — ดึงและลบสมาชิกท้ายสุดของรายการ"),
    ("ตัดช่วง", "ตัดช่วง(ชุด, เริ่ม, จบ) — ตัดช่วง ข้อความ หรือ รายการ"),
    ("ค่าสัมบูรณ์", "ค่าสัมบูรณ์(x) — คืนค่าสัมบูรณ์"),
    ("รากที่สอง", "รากที่สอง(x) — คืนค่ารากที่สองของ x >= 0"),
    ("ปัดลง", "ปัดลง(x) — ปัดเศษลงเป็นจำนวนเต็ม"),
    ("เวลา", "เวลา() — คืนเวลา monotonic clock (วินาที)"),
    ("มีคีย์", "มีคีย์(พจนานุกรม, คีย์) — ตรวจว่ามีคีย์อยู่ในพจนานุกรมหรือไม่"),
    ("รายการคีย์", "รายการคีย์(พจนานุกรม) — คืนรายการคีย์ทั้งหมดตามลำดับการแทรก"),
    ("ลบคีย์", "ลบคีย์(พจนานุกรม, คีย์) — ลบคีย์ออกจากพจนานุกรมแล้วคืนค่าเดิม"),
];

const STDLIB_MODULES: [&str; 9] = [
    "มาตรฐาน/ไฟล์",
    "มาตรฐาน/JSON",
    "มาตรฐาน/วันที่",
    "มาตรฐาน/เงินบาท",
    "มาตรฐาน/ไบต์",
    "มาตรฐาน/ทรัพยากร",
    "มาตรฐาน/ฐานข้อมูล",
    "มาตรฐาน/เว็บ",
    "มาตรฐาน/พร้อมกัน",
];

#[derive(Debug, Clone)]
pub struct DocumentState {
    pub uri: String,
    pub version: i32,
    pub text: String,
    pub diagnostics: Vec<Diagnostic>,
}

pub fn offset_to_lsp_pos(index: &LineIndex, content: &str, byte_off: u32, enc: LspEncoding) -> Position {
    let clamped = content.floor_char_boundary((byte_off as usize).min(content.len())) as u32;
    match enc {
        LspEncoding::Utf16 => {
            let (line, col) = index.offset_to_lsp_utf16(content, ContentByteOffset(clamped));
            Position { line, character: col.0 }
        }
        LspEncoding::Utf8 => {
            let (line0, line_byte) = index.line_of_offset(ContentByteOffset(clamped));
            let char_utf8 = clamped.saturating_sub(line_byte);
            Position { line: line0 as u32, character: char_utf8 }
        }
    }
}

pub fn span_to_lsp_range(index: &LineIndex, content: &str, span: SourceSpan, enc: LspEncoding) -> Range {
    let start = offset_to_lsp_pos(index, content, span.byte_start, enc);
    let end = offset_to_lsp_pos(index, content, span.byte_end.max(span.byte_start), enc);
    Range { start, end }
}

pub fn compute_diagnostics(text: &str, enc: LspEncoding) -> (Vec<Diagnostic>, Vec<JsonValue>) {
    let parsed = parse_source_collecting(text);
    let mut raw = parsed.errors;
    if raw.is_empty() {
        let resolved = resolve_program(&parsed.arena);
        raw.extend(resolved.errors);
    }
    let (content, _) = strip_leading_bom(text);
    let index = LineIndex::new(text);
    let sev = DiagnosticSeverity::Error;
    let lsp_diags = raw
        .iter()
        .map(|d| {
            let range = d
                .span
                .map(|sp| span_to_lsp_range(&index, content, sp, enc))
                .unwrap_or(Range {
                    start: Position { line: 0, character: 0 },
                    end: Position { line: 0, character: 1 },
                });
            let msg = if d.hint.is_empty() {
                d.message.clone()
            } else {
                format!("{}\nคำแนะนำ: {}", d.message, d.hint)
            };
            json!({
                "range": range,
                "severity": sev,
                "code": d.code,
                "source": "thaicode",
                "message": msg
            })
        })
        .collect();
    (raw, lsp_diags)
}

pub fn compute_semantic_tokens(text: &str, enc: LspEncoding) -> JsonValue {
    let Ok(lexed) = tokenize(text) else {
        return json!({ "data": [] });
    };
    let (content, _) = strip_leading_bom(text);
    let index = LineIndex::new(text);
    let mut prev_line = 0u32;
    let mut prev_char = 0u32;
    let mut data: Vec<u32> = Vec::new();

    for tok in &lexed.tokens {
        let tok_type: Option<u32> = match tok.kind {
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
            | TokenKind::As => Some(0),
            TokenKind::Ident => {
                if CORE_16_BUILTINS.iter().any(|(b, _)| *b == tok.lexeme) {
                    Some(1)
                } else {
                    Some(2)
                }
            }
            TokenKind::StringLit => Some(3),
            TokenKind::IntLit | TokenKind::FloatLit => Some(4),
            TokenKind::Plus
            | TokenKind::Minus
            | TokenKind::Star
            | TokenKind::Slash
            | TokenKind::Percent
            | TokenKind::StarStar
            | TokenKind::Eq
            | TokenKind::Neq
            | TokenKind::Lt
            | TokenKind::Lte
            | TokenKind::Gt
            | TokenKind::GTE
            | TokenKind::Assign => Some(6),
            _ => None,
        };
        let Some(token_type) = tok_type else { continue };
        let start = offset_to_lsp_pos(&index, content, tok.span.byte_start, enc);
        let end = offset_to_lsp_pos(&index, content, tok.span.byte_end, enc);
        if start.line != end.line {
            continue;
        }
        let len = end.character.saturating_sub(start.character);
        if len == 0 {
            continue;
        }
        let delta_line = start.line.saturating_sub(prev_line);
        let delta_start = if delta_line == 0 {
            start.character.saturating_sub(prev_char)
        } else {
            start.character
        };
        data.push(delta_line);
        data.push(delta_start);
        data.push(len);
        data.push(token_type);
        data.push(0); // modifiers
        prev_line = start.line;
        prev_char = start.character;
    }

    json!({ "data": data })
}

fn find_token_at_pos(text: &str, pos: Position, enc: LspEncoding) -> Option<(String, Range)> {
    let lexed = tokenize(text).ok()?;
    let (content, _) = strip_leading_bom(text);
    let index = LineIndex::new(text);
    for tok in &lexed.tokens {
        let range = span_to_lsp_range(&index, content, tok.span, enc);
        if pos.line >= range.start.line
            && pos.line <= range.end.line
            && (pos.line > range.start.line || pos.character >= range.start.character)
            && (pos.line < range.end.line || pos.character <= range.end.character)
        {
            if !tok.lexeme.is_empty() {
                return Some((tok.lexeme.clone(), range));
            }
        }
    }
    None
}

fn find_token_and_module_at_pos(text: &str, pos: Position, enc: LspEncoding) -> Option<(String, Option<String>, Range)> {
    let lexed = tokenize(text).ok()?;
    let (content, _) = strip_leading_bom(text);
    let idx = LineIndex::new(text);
    let aliases = collect_stdlib_aliases(text);
    let toks = &lexed.tokens;
    for (ti, tok) in toks.iter().enumerate() {
        let range = span_to_lsp_range(&idx, content, tok.span, enc);
        if pos.line == range.start.line
            && pos.character >= range.start.character
            && pos.character <= range.end.character
        {
            if !tok.lexeme.is_empty() {
                let mut mod_hint = None;
                if ti >= 2 && toks[ti.saturating_sub(1)].kind == TokenKind::Dot {
                    let alias = tc_unicode::normalize_nfc(&toks[ti.saturating_sub(2)].lexeme);
                    if let Some(m) = aliases.get(&alias) {
                        mod_hint = Some(m.clone());
                    }
                }
                return Some((tok.lexeme.clone(), mod_hint, range));
            }
        }
    }
    None
}

pub fn compute_hover(text: &str, pos: Position, enc: LspEncoding) -> JsonValue {
    let Some((word, mod_hint, range)) = find_token_and_module_at_pos(text, pos, enc) else {
        return JsonValue::Null;
    };
    let nfc = tc_unicode::normalize_nfc(&word);
    let bilingual_en = lookup_fixed_symbol(&nfc, mod_hint.as_deref());
    let doc = if mod_hint.is_some() {
        bilingual_en.map(|s| {
            let m = s.module.unwrap_or("มาตรฐาน");
            format!("**ฟังก์ชันมาตรฐาน `{}` (`{}`)** — `{}`\n\n{}", s.thai, s.english, m, s.brief_en)
        })
    } else {
        KEYWORDS_21
            .iter()
            .find(|(k, _)| *k == nfc)
            .map(|(k, d)| {
                let en = bilingual_en.map(|s| format!(" (`{}` — {})", s.english, s.brief_en)).unwrap_or_default();
                format!("**คำสงวน `{}`**{}\n\n{}", k, en, d)
            })
            .or_else(|| {
                CORE_16_BUILTINS
                    .iter()
                    .find(|(b, _)| *b == nfc)
                    .map(|(b, d)| {
                        let en = bilingual_en.map(|s| format!(" (`{}` — {})", s.english, s.brief_en)).unwrap_or_default();
                        format!("**ฟังก์ชันพื้นฐาน `{}`**{}\n\n{}", b, en, d)
                    })
            })
            .or_else(|| {
                let lexed = tokenize(text).ok()?;
                for w in lexed.tokens.windows(2) {
                    if w[0].kind == TokenKind::Func && w[1].kind == TokenKind::Ident && w[1].lexeme == nfc {
                        return Some(format!("**ฟังก์ชัน `{}`** (ประกาศที่บรรทัด {})", nfc, w[1].span.line));
                    }
                    if w[0].kind == TokenKind::Let && w[1].kind == TokenKind::Ident && w[1].lexeme == nfc {
                        return Some(format!("**ตัวแปร `{}`** (ประกาศที่บรรทัด {})", nfc, w[1].span.line));
                    }
                }
                None
            })
    };

    match doc {
        Some(value) => json!({
            "contents": { "kind": "markdown", "value": value },
            "range": range
        }),
        None => JsonValue::Null,
    }
}

pub fn compute_definition(uri: &str, text: &str, pos: Position, enc: LspEncoding) -> JsonValue {
    let Some((word, _)) = find_token_at_pos(text, pos, enc) else {
        return JsonValue::Null;
    };
    let nfc = tc_unicode::normalize_nfc(&word);
    let Ok(lexed) = tokenize(text) else {
        return JsonValue::Null;
    };
    let (content, _) = strip_leading_bom(text);
    let index = LineIndex::new(text);
    for w in lexed.tokens.windows(2) {
        if matches!(w[0].kind, TokenKind::Func | TokenKind::Let | TokenKind::As)
            && w[1].kind == TokenKind::Ident
            && w[1].lexeme == nfc
        {
            let range = span_to_lsp_range(&index, content, w[1].span, enc);
            return json!({ "uri": uri, "range": range });
        }
    }
    JsonValue::Null
}

pub fn compute_completions(text: &str) -> Vec<JsonValue> {
    let mut items: Vec<JsonValue> = Vec::new();
    for (kw, doc) in KEYWORDS_21 {
        items.push(json!({
            "label": kw,
            "kind": CompletionItemKind::Keyword,
            "detail": doc
        }));
    }
    for (b, doc) in CORE_16_BUILTINS {
        items.push(json!({
            "label": b,
            "kind": CompletionItemKind::Function,
            "detail": doc
        }));
    }
    for m in STDLIB_MODULES {
        items.push(json!({
            "label": m,
            "kind": CompletionItemKind::Module,
            "detail": "โมดูลมาตรฐาน ThaiCode v2.0.0"
        }));
    }
    if let Ok(lexed) = tokenize(text) {
        let mut seen = std::collections::BTreeSet::new();
        for w in lexed.tokens.windows(2) {
            if matches!(w[0].kind, TokenKind::Func | TokenKind::Let)
                && w[1].kind == TokenKind::Ident
                && seen.insert(w[1].lexeme.clone())
            {
                let kind = if w[0].kind == TokenKind::Func {
                    CompletionItemKind::Function
                } else {
                    CompletionItemKind::Variable
                };
                items.push(json!({
                    "label": w[1].lexeme,
                    "kind": kind,
                    "detail": "ประกาศในไฟล์ปัจจุบัน"
                }));
            }
        }
    }
    items
}

pub fn compute_formatting(text: &str, enc: LspEncoding) -> JsonValue {
    let Ok(fres) = format_source(text, DEFAULT_MAX_WIDTH, EolPolicy::Preserve) else {
        return JsonValue::Null;
    };
    if !fres.changed {
        return json!([]);
    }
    let (content, _) = strip_leading_bom(text);
    let index = LineIndex::new(text);
    let end = offset_to_lsp_pos(&index, content, content.len() as u32, enc);
    let edit = TextEdit {
        range: Range {
            start: Position { line: 0, character: 0 },
            end,
        },
        new_text: fres.formatted,
    };
    json!([edit])
}

pub fn compute_code_actions(
    uri: &str,
    text: &str,
    diags: &[Diagnostic],
    enc: LspEncoding,
) -> Vec<JsonValue> {
    let (content, _) = strip_leading_bom(text);
    let index = LineIndex::new(text);
    let mut actions: Vec<JsonValue> = Vec::new();
    let mut quick_edits: Vec<TextEdit> = Vec::new();

    for d in diags {
        if let (Some(rep), Some(sp)) = (&d.replacement, d.span) {
            let range = span_to_lsp_range(&index, content, sp, enc);
            let edit = TextEdit {
                range,
                new_text: rep.clone(),
            };
            quick_edits.push(edit.clone());
            actions.push(json!({
                "title": format!("แก้ไขอัตโนมัติ [{}]: แทนที่ด้วย \"{}\"", d.code, rep),
                "kind": "quickfix",
                "edit": { "changes": { uri: [edit] } }
            }));
        }
    }

    if let Ok(mres) = migrate_source(text, 5) {
        if mres.changed {
            let end = offset_to_lsp_pos(&index, content, content.len() as u32, enc);
            let merged = merge_non_overlapping(vec![TextEdit {
                range: Range {
                    start: Position { line: 0, character: 0 },
                    end,
                },
                new_text: mres.migrated,
            }]);
            if !merged.is_empty() {
                actions.push(json!({
                    "title": format!("ย้ายโค้ดให้ทันสมัย (thc check --migrate: {} แพตช์)", mres.patches.len()),
                    "kind": "source.fixAll",
                    "edit": { "changes": { uri: merged } }
                }));
            }
        }
    } else if !quick_edits.is_empty() {
        let merged = merge_non_overlapping(quick_edits);
        if !merged.is_empty() {
            actions.push(json!({
                "title": "แก้ไขอัตโนมัติทั้งหมดในไฟล์นี้",
                "kind": "source.fixAll",
                "edit": { "changes": { uri: merged } }
            }));
        }
    }

    actions
}

pub fn compute_inlay_hints(
    text: &str,
    mode: BilingualMode,
    enc: LspEncoding,
) -> Result<JsonValue, Diagnostic> {
    let entries = compute_bilingual_inlay_hints(text, mode, enc == LspEncoding::Utf16)?;
    let items: Vec<JsonValue> = entries
        .into_iter()
        .map(|h| {
            json!({
                "position": { "line": h.line, "character": h.character },
                "label": h.label,
                "kind": 1,
                "tooltip": h.tooltip,
                "paddingLeft": h.padding_left,
                "paddingRight": h.padding_right
            })
        })
        .collect();
    Ok(json!(items))
}
