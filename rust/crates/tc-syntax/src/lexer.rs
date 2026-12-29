//! Finite-state Lexical Scanner with WTT 2.0 (pre-NFC), visual coordinates, and trivia capture.

use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use tc_core::error::{Applicability, Diagnostic};
use tc_core::SourceSpan;
use tc_unicode::position::strip_leading_bom;
use tc_unicode::security::is_bidi_control;
use tc_unicode::width::{advance_display_col, DEFAULT_TAB_WIDTH};
use tc_unicode::wtt::validate_thai_identifier;

use crate::tokens::{lookup_keyword, CommentTrivia, LiteralValue, Token, TokenKind};

pub const MAX_SOURCE_LENGTH: usize = 2_000_000;
pub const MAX_TOKENS: usize = 500_000;
pub const MAX_INT_LITERAL_DIGITS: usize = 4_300;

#[derive(Debug, Clone)]
pub struct LexOutput {
    pub tokens: Vec<Token>,
    pub comments: Vec<CommentTrivia>,
    pub bom_shift: u32,
}

#[inline]
fn is_thai_block(ch: char) -> bool {
    let cp = ch as u32;
    (0x0E00..=0x0E7F).contains(&cp)
}

#[inline]
fn is_thai_digit(ch: char) -> bool {
    let cp = ch as u32;
    (0x0E50..=0x0E59).contains(&cp)
}

#[inline]
fn is_thai_id_start(ch: char) -> bool {
    let cp = ch as u32;
    (0x0E01..=0x0E30).contains(&cp)
        || cp == 0x0E32
        || cp == 0x0E33
        || (0x0E40..=0x0E46).contains(&cp)
}

#[inline]
fn is_thai_id_continue(ch: char) -> bool {
    let cp = ch as u32;
    (0x0E01..=0x0E3A).contains(&cp)
        || (0x0E40..=0x0E4E).contains(&cp)
        || (0x0E50..=0x0E59).contains(&cp)
}

#[inline]
fn is_id_start(ch: char) -> bool {
    ch == '_' || ch.is_ascii_alphabetic() || is_thai_id_start(ch)
}

#[inline]
fn is_id_continue(ch: char) -> bool {
    ch == '_' || ch.is_ascii_alphanumeric() || is_thai_id_continue(ch)
}

fn translate_thai_digits(s: &str) -> String {
    s.chars()
        .map(|ch| match ch {
            '๐' => '0', '๑' => '1', '๒' => '2', '๓' => '3', '๔' => '4',
            '๕' => '5', '๖' => '6', '๗' => '7', '๘' => '8', '๙' => '9',
            other => other,
        })
        .collect()
}

pub fn tokenize(raw_source: &str) -> Result<LexOutput, Diagnostic> {
    let (content, bom_shift) = strip_leading_bom(raw_source);
    if content.chars().count() > MAX_SOURCE_LENGTH {
        return Err(Diagnostic::new(
            "E104",
            "lexer",
            format!("ขนาดซอร์สโค้ดเกินขีดจำกัดสูงสุด ({} ตัวอักษร)", MAX_SOURCE_LENGTH),
            "แบ่งโค้ดออกเป็นหลายโมดูลย่อย",
        )
        .with_span(None, SourceSpan::point(1, 1, 1, 0)));
    }

    let chars: Vec<(usize, char)> = content.char_indices().collect();
    let n = chars.len();
    let mut i = 0usize;
    let mut line: u32 = 1;
    let mut col: u32 = 1;
    let mut dcol: usize = 1;
    let mut delim_depth: usize = 0;
    let mut line_has_code = false;

    let mut tokens: Vec<Token> = Vec::new();
    let mut comments: Vec<CommentTrivia> = Vec::new();

    let byte_at = |idx: usize| -> u32 {
        if idx < n {
            u32::try_from(chars[idx].0).unwrap_or(u32::MAX)
        } else {
            u32::try_from(content.len()).unwrap_or(u32::MAX)
        }
    };

    while i < n {
        if tokens.len() >= MAX_TOKENS {
            return Err(Diagnostic::new(
                "E104",
                "lexer",
                format!("จำนวนโทเคนเกินขีดจำกัดสูงสุด ({})", MAX_TOKENS),
                "ลดขนาดไฟล์หรือแยกเป็นโมดูลย่อย",
            )
            .with_span(None, SourceSpan::point(line, col, dcol as u32, byte_at(i))));
        }

        let (start_byte, ch) = chars[i];
        let start_line = line;
        let start_col = col;
        let start_dcol = dcol;

        // Forbidden Unicode line/paragraph separators everywhere
        if ch == '\u{2028}' || ch == '\u{2029}' {
            let end_byte = byte_at(i.saturating_add(1));
            return Err(Diagnostic::new(
                "E101",
                "lexer",
                format!("พบอักขระที่ไม่รองรับ U+{:04X} (รหัส U+{:04X})", ch as u32, ch as u32),
                "ลบอักขระนี้ออก หรือเปลี่ยนเป็นช่องว่าง/ตัวอักษรปกติ",
            )
            .with_span(
                None,
                SourceSpan {
                    line: start_line,
                    end_line: start_line,
                    col: start_col,
                    end_col: start_col.saturating_add(1),
                    display_col: start_dcol as u32,
                    byte_start: start_byte as u32,
                    byte_end: end_byte,
                },
            ));
        }

        // Bidi / ZWSP / BOM mid-file
        if is_bidi_control(ch) || matches!(ch, '\u{200B}' | '\u{200C}' | '\u{200D}' | '\u{200E}' | '\u{200F}' | '\u{FEFF}') {
            let end_byte = byte_at(i.saturating_add(1));
            return Err(Diagnostic::new(
                "E101",
                "lexer",
                format!("พบอักขระที่ไม่รองรับ (รหัส U+{:04X})", ch as u32),
                "ลบอักขระล่องหน/ควบคุมทิศทางนี้ออก",
            )
            .with_span(
                None,
                SourceSpan {
                    line: start_line,
                    end_line: start_line,
                    col: start_col,
                    end_col: start_col.saturating_add(1),
                    display_col: start_dcol as u32,
                    byte_start: start_byte as u32,
                    byte_end: end_byte,
                },
            ));
        }

        // Horizontal whitespace
        if ch == ' ' || ch == '\t' {
            dcol = advance_display_col(ch, dcol, DEFAULT_TAB_WIDTH);
            col = col.saturating_add(1);
            i = i.saturating_add(1);
            continue;
        }

        // Strict EOL: \r\n, \n, \r
        if ch == '\r' || ch == '\n' {
            let step = if ch == '\r' && i.saturating_add(1) < n && chars[i.saturating_add(1)].1 == '\n' {
                2usize
            } else {
                1usize
            };
            let end_byte = byte_at(i.saturating_add(step));
            let lexeme = &content[start_byte..end_byte as usize];
            if delim_depth == 0 {
                tokens.push(Token {
                    kind: TokenKind::Newline,
                    lexeme: String::from(lexeme),
                    literal: LiteralValue::None,
                    span: SourceSpan {
                        line: start_line,
                        end_line: start_line,
                        col: start_col,
                        end_col: start_col.saturating_add(step as u32),
                        display_col: start_dcol as u32,
                        byte_start: start_byte as u32,
                        byte_end: end_byte,
                    },
                });
            }
            i = i.saturating_add(step);
            line = line.saturating_add(1);
            col = 1;
            dcol = 1;
            line_has_code = false;
            continue;
        }

        // Line comment //
        if ch == '/' && i.saturating_add(1) < n && chars[i.saturating_add(1)].1 == '/' {
            let mut j = i.saturating_add(2);
            let mut cur_col = col.saturating_add(2);
            let mut cur_dcol = dcol.saturating_add(2);
            while j < n {
                let c = chars[j].1;
                if c == '\r' || c == '\n' {
                    break;
                }
                if c == '\u{2028}' || c == '\u{2029}' || is_bidi_control(c) {
                    let eb = byte_at(j.saturating_add(1));
                    return Err(Diagnostic::new(
                        "E101",
                        "lexer",
                        format!("พบอักขระที่ไม่รองรับในคอมเมนต์ (รหัส U+{:04X})", c as u32),
                        "ลบอักขระควบคุม/BiDi ออกจากคอมเมนต์",
                    )
                    .with_span(
                        None,
                        SourceSpan {
                            line: start_line,
                            end_line: start_line,
                            col: cur_col,
                            end_col: cur_col.saturating_add(1),
                            display_col: cur_dcol as u32,
                            byte_start: chars[j].0 as u32,
                            byte_end: eb,
                        },
                    ));
                }
                cur_dcol = advance_display_col(c, cur_dcol, DEFAULT_TAB_WIDTH);
                cur_col = cur_col.saturating_add(1);
                j = j.saturating_add(1);
            }
            let end_byte = byte_at(j);
            let text = &content[start_byte..end_byte as usize];
            comments.push(CommentTrivia {
                text: String::from(text),
                span: SourceSpan {
                    line: start_line,
                    end_line: start_line,
                    col: start_col,
                    end_col: cur_col,
                    display_col: start_dcol as u32,
                    byte_start: start_byte as u32,
                    byte_end: end_byte,
                },
                is_trailing: line_has_code,
            });
            i = j;
            col = cur_col;
            dcol = cur_dcol;
            continue;
        }

        // '#' hint -> E101 (MachineApplicable only when delim_depth == 0)
        if ch == '#' {
            let end_byte = byte_at(i.saturating_add(1));
            let mut d = Diagnostic::new(
                "E101",
                "lexer",
                "พบอักขระที่ไม่รองรับ '#' (รหัส U+0023) — ไทยโค้ดใช้ // สำหรับหมายเหตุ",
                "เปลี่ยน '#' เป็น '//' เพื่อเขียนหมายเหตุ",
            )
            .with_span(
                None,
                SourceSpan {
                    line: start_line,
                    end_line: start_line,
                    col: start_col,
                    end_col: start_col.saturating_add(1),
                    display_col: start_dcol as u32,
                    byte_start: start_byte as u32,
                    byte_end: end_byte,
                },
            );
            d.found = Some(String::from("#"));
            d.expected.push(String::from("//"));
            d.replacement = Some(String::from("//"));
            d.applicability = if delim_depth == 0 {
                Applicability::MachineApplicable
            } else {
                Applicability::MaybeIncorrect
            };
            return Err(d);
        }

        // String literal "..." or '...'
        if ch == '"' || ch == '\'' {
            let quote = ch;
            let mut j = i.saturating_add(1);
            let mut cur_col = col.saturating_add(1);
            let mut cur_dcol = dcol.saturating_add(1);
            let mut decoded = String::new();
            let mut closed = false;

            while j < n {
                let c = chars[j].1;
                if c == '\r' || c == '\n' {
                    break;
                }
                if c == '\u{2028}' || c == '\u{2029}' || is_bidi_control(c) {
                    let eb = byte_at(j.saturating_add(1));
                    return Err(Diagnostic::new(
                        "E101",
                        "lexer",
                        format!("พบอักขระที่ไม่รองรับในข้อความ (รหัส U+{:04X})", c as u32),
                        "ลบอักขระควบคุม/BiDi ออกจากข้อความ",
                    )
                    .with_span(
                        None,
                        SourceSpan {
                            line: start_line,
                            end_line: start_line,
                            col: cur_col,
                            end_col: cur_col.saturating_add(1),
                            display_col: cur_dcol as u32,
                            byte_start: chars[j].0 as u32,
                            byte_end: eb,
                        },
                    ));
                }
                if c == quote {
                    cur_dcol = advance_display_col(c, cur_dcol, DEFAULT_TAB_WIDTH);
                    cur_col = cur_col.saturating_add(1);
                    j = j.saturating_add(1);
                    closed = true;
                    break;
                }
                if c == '\\' {
                    if j.saturating_add(1) >= n {
                        break;
                    }
                    let esc = chars[j.saturating_add(1)].1;
                    match esc {
                        'n' => { decoded.push('\n'); j = j.saturating_add(2); cur_col = cur_col.saturating_add(2); cur_dcol = cur_dcol.saturating_add(2); }
                        'r' => { decoded.push('\r'); j = j.saturating_add(2); cur_col = cur_col.saturating_add(2); cur_dcol = cur_dcol.saturating_add(2); }
                        't' => { decoded.push('\t'); j = j.saturating_add(2); cur_col = cur_col.saturating_add(2); cur_dcol = cur_dcol.saturating_add(2); }
                        '\\' => { decoded.push('\\'); j = j.saturating_add(2); cur_col = cur_col.saturating_add(2); cur_dcol = cur_dcol.saturating_add(2); }
                        '"' => { decoded.push('"'); j = j.saturating_add(2); cur_col = cur_col.saturating_add(2); cur_dcol = cur_dcol.saturating_add(2); }
                        '\'' => { decoded.push('\''); j = j.saturating_add(2); cur_col = cur_col.saturating_add(2); cur_dcol = cur_dcol.saturating_add(2); }
                        '0' => { decoded.push('\0'); j = j.saturating_add(2); cur_col = cur_col.saturating_add(2); cur_dcol = cur_dcol.saturating_add(2); }
                        'u' => {
                            if j.saturating_add(6) <= n {
                                let hex_start = chars[j.saturating_add(2)].0;
                                let hex_end = byte_at(j.saturating_add(6)) as usize;
                                let hex_str = &content[hex_start..hex_end];
                                if hex_str.len() == 4 && hex_str.bytes().all(|b| b.is_ascii_hexdigit()) {
                                    let val = u32::from_str_radix(hex_str, 16).unwrap_or(0);
                                    if (0xD800..=0xDFFF).contains(&val) {
                                        return Err(Diagnostic::new(
                                            "E101",
                                            "lexer",
                                            format!("พบ UTF-16 surrogate เดี่ยว \\u{} ที่ไม่รองรับ", hex_str),
                                            "หลีกเลี่ยงรหัส surrogate ในข้อความ",
                                        )
                                        .with_span(
                                            None,
                                            SourceSpan {
                                                line: start_line,
                                                end_line: start_line,
                                                col: cur_col,
                                                end_col: cur_col.saturating_add(6),
                                                display_col: cur_dcol as u32,
                                                byte_start: chars[j].0 as u32,
                                                byte_end: hex_end as u32,
                                            },
                                        ));
                                    }
                                    if let Some(uc) = char::from_u32(val) {
                                        decoded.push(uc);
                                        j = j.saturating_add(6);
                                        cur_col = cur_col.saturating_add(6);
                                        cur_dcol = cur_dcol.saturating_add(6);
                                        continue;
                                    }
                                }
                            }
                            return Err(Diagnostic::new(
                                "E104",
                                "lexer",
                                "รูปแบบรหัส \\uXXXX ในข้อความไม่ถูกต้อง",
                                "ใช้เลขฐานสิบหก 4 หลักหลัง \\u เช่น \\u0E01",
                            )
                            .with_span(
                                None,
                                SourceSpan {
                                    line: start_line,
                                    end_line: start_line,
                                    col: cur_col,
                                    end_col: cur_col.saturating_add(2),
                                    display_col: cur_dcol as u32,
                                    byte_start: chars[j].0 as u32,
                                    byte_end: byte_at(j.saturating_add(2)),
                                },
                            ));
                        }
                        other => {
                            return Err(Diagnostic::new(
                                "E104",
                                "lexer",
                                format!("ไม่รู้จักรหัสหลีกหนี \\{} ในข้อความ", other),
                                "ใช้เฉพาะ \\n, \\r, \\t, \\\\, \\\", \\', \\uXXXX",
                            )
                            .with_span(
                                None,
                                SourceSpan {
                                    line: start_line,
                                    end_line: start_line,
                                    col: cur_col,
                                    end_col: cur_col.saturating_add(2),
                                    display_col: cur_dcol as u32,
                                    byte_start: chars[j].0 as u32,
                                    byte_end: byte_at(j.saturating_add(2)),
                                },
                            ));
                        }
                    }
                    continue;
                }
                decoded.push(c);
                cur_dcol = advance_display_col(c, cur_dcol, DEFAULT_TAB_WIDTH);
                cur_col = cur_col.saturating_add(1);
                j = j.saturating_add(1);
            }

            if !closed {
                let end_byte = byte_at(j);
                return Err(Diagnostic::new(
                    "E103",
                    "lexer",
                    format!("ข้อความที่เริ่มด้วย {} ยังไม่ได้ปิดก่อนจบบรรทัดหรือจบไฟล์", quote),
                    format!("เติมเครื่องหมาย {} ปิดท้ายข้อความ", quote),
                )
                .with_span(
                    None,
                    SourceSpan {
                        line: start_line,
                        end_line: start_line,
                        col: start_col,
                        end_col: cur_col,
                        display_col: start_dcol as u32,
                        byte_start: start_byte as u32,
                        byte_end: end_byte,
                    },
                ));
            }
            let end_byte = byte_at(j);
            tokens.push(Token {
                kind: TokenKind::StringLit,
                lexeme: String::from(&content[start_byte..end_byte as usize]),
                literal: LiteralValue::Str(decoded),
                span: SourceSpan {
                    line: start_line,
                    end_line: start_line,
                    col: start_col,
                    end_col: cur_col,
                    display_col: start_dcol as u32,
                    byte_start: start_byte as u32,
                    byte_end: end_byte,
                },
            });
            i = j;
            col = cur_col;
            dcol = cur_dcol;
            line_has_code = true;
            continue;
        }

        // Thai digit literal -> E104
        if is_thai_digit(ch) {
            let mut j = i.saturating_add(1);
            let mut cur_col = col.saturating_add(1);
            let mut cur_dcol = advance_display_col(ch, dcol, DEFAULT_TAB_WIDTH);
            while j < n && (is_thai_digit(chars[j].1) || chars[j].1 == '.') {
                cur_dcol = advance_display_col(chars[j].1, cur_dcol, DEFAULT_TAB_WIDTH);
                cur_col = cur_col.saturating_add(1);
                j = j.saturating_add(1);
            }
            let end_byte = byte_at(j);
            let raw_num = &content[start_byte..end_byte as usize];
            let ascii_num = translate_thai_digits(raw_num);
            let mut d = Diagnostic::new(
                "E104",
                "lexer",
                format!("รูปแบบตัวเลขหรือชื่อ \"{}\" ไม่ถูกต้อง (ไม่อนุญาตเลขไทยเป็นตัวเลขลิเทอรัล)", raw_num),
                "ใช้เลขอารบิก 0–9 แทนเลขไทย ๐–๙",
            )
            .with_span(
                None,
                SourceSpan {
                    line: start_line,
                    end_line: start_line,
                    col: start_col,
                    end_col: cur_col,
                    display_col: start_dcol as u32,
                    byte_start: start_byte as u32,
                    byte_end: end_byte,
                },
            );
            d.found = Some(String::from(raw_num));
            if ascii_num.len() <= MAX_INT_LITERAL_DIGITS && !ascii_num.ends_with('.') && ascii_num.matches('.').count() <= 1 {
                d.expected.push(ascii_num.clone());
                d.replacement = Some(ascii_num);
                d.applicability = Applicability::MachineApplicable;
            }
            return Err(d);
        }

        // ASCII Number literal
        if ch.is_ascii_digit() {
            let mut j = i;
            let mut cur_col = col;
            let mut cur_dcol = dcol;
            let mut has_dot = false;
            while j < n && chars[j].1.is_ascii_digit() {
                cur_dcol = advance_display_col(chars[j].1, cur_dcol, DEFAULT_TAB_WIDTH);
                cur_col = cur_col.saturating_add(1);
                j = j.saturating_add(1);
            }
            if j < n && chars[j].1 == '.' && j.saturating_add(1) < n && chars[j.saturating_add(1)].1.is_ascii_digit() {
                has_dot = true;
                cur_dcol = cur_dcol.saturating_add(1);
                cur_col = cur_col.saturating_add(1);
                j = j.saturating_add(1);
                while j < n && chars[j].1.is_ascii_digit() {
                    cur_dcol = advance_display_col(chars[j].1, cur_dcol, DEFAULT_TAB_WIDTH);
                    cur_col = cur_col.saturating_add(1);
                    j = j.saturating_add(1);
                }
                // Reject multiple dots like 1.2.3
                if j < n && chars[j].1 == '.' {
                    let end_byte = byte_at(j.saturating_add(1));
                    let lexeme = &content[start_byte..end_byte as usize];
                    return Err(Diagnostic::new(
                        "E104",
                        "lexer",
                        format!("รูปแบบตัวเลขหรือชื่อ \"{}\" ไม่ถูกต้อง (มีจุดทศนิยมเกิน 1 จุด)", lexeme),
                        "ใช้ทศนิยมไม่เกิน 1 จุด",
                    )
                    .with_span(
                        None,
                        SourceSpan {
                            line: start_line,
                            end_line: start_line,
                            col: start_col,
                            end_col: cur_col.saturating_add(1),
                            display_col: start_dcol as u32,
                            byte_start: start_byte as u32,
                            byte_end: end_byte,
                        },
                    ));
                }
            }
            // Reject identifier chars directly glued to number (e.g., 123abc or 123ก)
            if j < n && (is_id_start(chars[j].1) || is_thai_digit(chars[j].1)) {
                let mut k = j;
                while k < n && is_id_continue(chars[k].1) {
                    k = k.saturating_add(1);
                }
                let end_byte = byte_at(k);
                let lexeme = &content[start_byte..end_byte as usize];
                return Err(Diagnostic::new(
                    "E104",
                    "lexer",
                    format!("รูปแบบตัวเลขหรือชื่อ \"{}\" ไม่ถูกต้อง (ห้ามขึ้นต้นชื่อด้วยตัวเลข)", lexeme),
                    "ไม่ขึ้นต้นชื่อตัวแปรด้วยตัวเลข",
                )
                .with_span(
                    None,
                    SourceSpan {
                        line: start_line,
                        end_line: start_line,
                        col: start_col,
                        end_col: start_col.saturating_add((k.saturating_sub(i)) as u32),
                        display_col: start_dcol as u32,
                        byte_start: start_byte as u32,
                        byte_end: end_byte,
                    },
                ));
            }
            let end_byte = byte_at(j);
            let lexeme = &content[start_byte..end_byte as usize];
            let span = SourceSpan {
                line: start_line,
                end_line: start_line,
                col: start_col,
                end_col: cur_col,
                display_col: start_dcol as u32,
                byte_start: start_byte as u32,
                byte_end: end_byte,
            };
            let (kind, lit) = if has_dot {
                let v: f64 = lexeme.parse().unwrap_or(f64::INFINITY);
                if !v.is_finite() {
                    return Err(Diagnostic::new(
                        "E104",
                        "lexer",
                        format!("รูปแบบตัวเลขหรือชื่อ \"{}\" ไม่ถูกต้อง (ค่าทศนิยมล้นขอบเขต IEEE 754)", lexeme),
                        "ใช้ตัวเลขที่อยู่ในช่วง finite หรือใช้ มาตรฐาน/เงินบาท",
                    )
                    .with_span(None, span));
                }
                let norm = if v == 0.0 { 0.0 } else { v };
                (TokenKind::FloatLit, LiteralValue::Float(norm))
            } else {
                if lexeme.len() > MAX_INT_LITERAL_DIGITS {
                    return Err(Diagnostic::new(
                        "E104",
                        "lexer",
                        format!(
                            "รูปแบบตัวเลขหรือชื่อ \"{}\" ไม่ถูกต้อง (จำนวนหลักเกินขีดจำกัดสูงสุด {} หลัก)",
                            &lexeme[..lexeme.len().min(32)],
                            MAX_INT_LITERAL_DIGITS
                        ),
                        "ลดจำนวนหลักของตัวเลขจำนวนเต็มให้ไม่เกิน 4,300 หลัก",
                    )
                    .with_span(None, span));
                }
                match lexeme.parse::<i64>() {
                    Ok(v) => (TokenKind::IntLit, LiteralValue::Int(v)),
                    Err(_) => (TokenKind::IntLit, LiteralValue::BigInt(String::from(lexeme))),
                }
            };
            tokens.push(Token {
                kind,
                lexeme: String::from(lexeme),
                literal: lit,
                span,
            });
            i = j;
            col = cur_col;
            dcol = cur_dcol;
            line_has_code = true;
            continue;
        }

        // Orphan Thai combining mark / dependent vowel (E102)
        if is_thai_block(ch) && !is_id_start(ch) {
            let end_byte = byte_at(i.saturating_add(1));
            return Err(Diagnostic::new(
                "E102",
                "lexer",
                format!("พบเครื่องหมายประกอบอักษรไทย \"{}\" ไม่ถูกต้องตามหลักภาษา", ch),
                "ตรวจสอบพยัญชนะฐานและลำดับสระ-วรรณยุกต์ (WTT 2.0)",
            )
            .with_span(
                None,
                SourceSpan {
                    line: start_line,
                    end_line: start_line,
                    col: start_col,
                    end_col: start_col.saturating_add(1),
                    display_col: start_dcol as u32,
                    byte_start: start_byte as u32,
                    byte_end: end_byte,
                },
            ));
        }

        // Identifier or Keyword
        if is_id_start(ch) {
            let mut j = i.saturating_add(1);
            let mut cur_col = col.saturating_add(1);
            let mut cur_dcol = advance_display_col(ch, dcol, DEFAULT_TAB_WIDTH);
            while j < n && is_id_continue(chars[j].1) {
                cur_dcol = advance_display_col(chars[j].1, cur_dcol, DEFAULT_TAB_WIDTH);
                cur_col = cur_col.saturating_add(1);
                j = j.saturating_add(1);
            }
            let end_byte = byte_at(j);
            let raw = &content[start_byte..end_byte as usize];
            let span = SourceSpan {
                line: start_line,
                end_line: start_line,
                col: start_col,
                end_col: cur_col,
                display_col: start_dcol as u32,
                byte_start: start_byte as u32,
                byte_end: end_byte,
            };
            let nfc = validate_thai_identifier(raw, span)?;
            let (kind, lit) = match lookup_keyword(&nfc) {
                Some(TokenKind::True) => (TokenKind::True, LiteralValue::Bool(true)),
                Some(TokenKind::False) => (TokenKind::False, LiteralValue::Bool(false)),
                Some(TokenKind::Nil) => (TokenKind::Nil, LiteralValue::None),
                Some(kw) => (kw, LiteralValue::None),
                None => (TokenKind::Ident, LiteralValue::None),
            };
            tokens.push(Token {
                kind,
                lexeme: nfc,
                literal: lit,
                span,
            });
            i = j;
            col = cur_col;
            dcol = cur_dcol;
            line_has_code = true;
            continue;
        }

        // Two-char operators: **, ==, !=, <=, >=
        let next_ch = chars.get(i.saturating_add(1)).map(|&(_, c)| c);
        let two_char = match (ch, next_ch) {
            ('*', Some('*')) => Some((TokenKind::StarStar, "**")),
            ('=', Some('=')) => Some((TokenKind::Eq, "==")),
            ('!', Some('=')) => Some((TokenKind::Neq, "!=")),
            ('<', Some('=')) => Some((TokenKind::Lte, "<=")),
            ('>', Some('=')) => Some((TokenKind::GTE, ">=")),
            _ => None,
        };
        if let Some((kind, lex)) = two_char {
            let end_byte = byte_at(i.saturating_add(2));
            tokens.push(Token {
                kind,
                lexeme: String::from(lex),
                literal: LiteralValue::None,
                span: SourceSpan {
                    line: start_line,
                    end_line: start_line,
                    col: start_col,
                    end_col: start_col.saturating_add(2),
                    display_col: start_dcol as u32,
                    byte_start: start_byte as u32,
                    byte_end: end_byte,
                },
            });
            i = i.saturating_add(2);
            col = col.saturating_add(2);
            dcol = dcol.saturating_add(2);
            line_has_code = true;
            continue;
        }

        // Single-char operators & delimiters
        let one_char = match ch {
            '+' => Some(TokenKind::Plus),
            '-' => Some(TokenKind::Minus),
            '*' => Some(TokenKind::Star),
            '/' => Some(TokenKind::Slash),
            '%' => Some(TokenKind::Percent),
            '=' => Some(TokenKind::Assign),
            '<' => Some(TokenKind::Lt),
            '>' => Some(TokenKind::Gt),
            '(' => Some(TokenKind::LParen),
            ')' => Some(TokenKind::RParen),
            '[' => Some(TokenKind::LBracket),
            ']' => Some(TokenKind::RBracket),
            '{' => Some(TokenKind::LBrace),
            '}' => Some(TokenKind::RBrace),
            ':' => Some(TokenKind::Colon),
            ',' => Some(TokenKind::Comma),
            '.' => Some(TokenKind::Dot),
            _ => None,
        };
        if let Some(kind) = one_char {
            match kind {
                TokenKind::LParen | TokenKind::LBracket | TokenKind::LBrace => {
                    delim_depth = delim_depth.saturating_add(1);
                }
                TokenKind::RParen | TokenKind::RBracket | TokenKind::RBrace => {
                    delim_depth = delim_depth.saturating_sub(1);
                }
                _ => {}
            }
            let end_byte = byte_at(i.saturating_add(1));
            tokens.push(Token {
                kind,
                lexeme: String::from(&content[start_byte..end_byte as usize]),
                literal: LiteralValue::None,
                span: SourceSpan {
                    line: start_line,
                    end_line: start_line,
                    col: start_col,
                    end_col: start_col.saturating_add(1),
                    display_col: start_dcol as u32,
                    byte_start: start_byte as u32,
                    byte_end: end_byte,
                },
            });
            i = i.saturating_add(1);
            col = col.saturating_add(1);
            dcol = dcol.saturating_add(1);
            line_has_code = true;
            continue;
        }

        // Unsupported character -> E101
        let end_byte = byte_at(i.saturating_add(1));
        return Err(Diagnostic::new(
            "E101",
            "lexer",
            format!("พบอักขระที่ไม่รองรับ '{}' (รหัส U+{:04X})", ch, ch as u32),
            "ลบอักขระนี้ออก หรือเปลี่ยนเป็นช่องว่าง/ตัวอักษรปกติ",
        )
        .with_span(
            None,
            SourceSpan {
                line: start_line,
                end_line: start_line,
                col: start_col,
                end_col: start_col.saturating_add(1),
                display_col: start_dcol as u32,
                byte_start: start_byte as u32,
                byte_end: end_byte,
            },
        ));
    }

    let eof_byte = u32::try_from(content.len()).unwrap_or(u32::MAX);
    tokens.push(Token {
        kind: TokenKind::Eof,
        lexeme: String::new(),
        literal: LiteralValue::None,
        span: SourceSpan {
            line,
            end_line: line,
            col,
            end_col: col,
            display_col: dcol as u32,
            byte_start: eof_byte,
            byte_end: eof_byte,
        },
    });

    Ok(LexOutput {
        tokens,
        comments,
        bom_shift,
    })
}
