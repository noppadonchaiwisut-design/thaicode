//! WTT 2.0 Level 2 (`ISC_STRICT`) 17x17 `CP(a,b)` validation strictly BEFORE NFC.

use alloc::string::String;
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;
use unicode_normalization::UnicodeNormalization;

use crate::security::check_forbidden_cf;

pub const WTT_CLASSES: [&str; 17] = [
    "CTRL", "NON", "CONS", "LV", "FV1", "FV2", "FV3", "BV1", "BV2", "BD", "TONE", "AD1", "AD2",
    "AD3", "AV1", "AV2", "AV3",
];

/// Official NECTEC / libthai WTT 2.0 17x17 = 289 transition matrix.
/// Exact tallies: X=17, A=73, S=29, C=18, R=152 (sum = 289).
pub const WTT_CP_MATRIX: [&[u8; 17]; 17] = [
    b"XAAASSSRRRRRRRRRR", // 0  CTRL
    b"XAAASSARRRRRRRRRR", // 1  NON
    b"XAAAAAACCCCCCCCCC", // 2  CONS
    b"XSASSSSRRRRRRRRRR", // 3  LV
    b"XAAAASARRRRRRRRRR", // 4  FV1
    b"XAAASSARRRRRRRRRR", // 5  FV2
    b"XAAASASRRRRRRRRRR", // 6  FV3
    b"XAAAASARRRCCRRRRR", // 7  BV1
    b"XAAASSARRRCRRRRRR", // 8  BV2
    b"XAAASSSRRRRRRRRRR", // 9  BD
    b"XAAAAAARRRRRRRRRR", // 10 TONE
    b"XAAAASARRRRRRRRRR", // 11 AD1
    b"XAAASSARRRRRRRRRR", // 12 AD2
    b"XAAASSARRRRRRRRRR", // 13 AD3
    b"XAAAASARRRCCRRRRR", // 14 AV1
    b"XAAAASARRRCRRRRRR", // 15 AV2
    b"XAAAASARRRCCRRRRR", // 16 AV3
];

/// Map any Unicode scalar to its WTT 2.0 class index (`0..=16`).
#[inline]
pub const fn classify_wtt_char(ch: char) -> usize {
    let cp = ch as u32;
    if cp < 0x20 || cp == 0x7F || (cp >= 0x80 && cp <= 0x9F) {
        return 0; // CTRL
    }
    if cp == 0x0E24 || cp == 0x0E26 {
        return 6; // FV3 (ฤ ฦ) checked BEFORE CONS range!
    }
    if cp >= 0x0E01 && cp <= 0x0E2E {
        return 2; // CONS
    }
    if cp >= 0x0E40 && cp <= 0x0E44 {
        return 3; // LV
    }
    if cp == 0x0E30 || cp == 0x0E32 || cp == 0x0E33 {
        return 4; // FV1
    }
    if cp == 0x0E45 {
        return 5; // FV2
    }
    if cp == 0x0E38 {
        return 7; // BV1
    }
    if cp == 0x0E39 {
        return 8; // BV2
    }
    if cp == 0x0E3A {
        return 9; // BD
    }
    if cp >= 0x0E48 && cp <= 0x0E4B {
        return 10; // TONE
    }
    if cp == 0x0E4C || cp == 0x0E4D {
        return 11; // AD1
    }
    if cp == 0x0E47 {
        return 12; // AD2
    }
    if cp == 0x0E4E {
        return 13; // AD3
    }
    if cp == 0x0E34 {
        return 14; // AV1
    }
    if cp == 0x0E31 || cp == 0x0E36 {
        return 15; // AV2
    }
    if cp == 0x0E35 || cp == 0x0E37 {
        return 16; // AV3
    }
    1 // NON
}

#[inline]
pub const fn wtt_transition(prev_ch: char, next_ch: char) -> u8 {
    WTT_CP_MATRIX[classify_wtt_char(prev_ch)][classify_wtt_char(next_ch)]
}

#[inline]
pub fn is_thai_tone(ch: char) -> bool {
    let cp = ch as u32;
    (0x0E48..=0x0E4B).contains(&cp)
}

#[inline]
pub fn has_decomposed_sara_am(raw: &str) -> bool {
    let chars: Vec<char> = raw.chars().collect();
    let n = chars.len();
    for i in 0..n {
        if chars[i] == '\u{0E4D}' {
            if let Some(&c1) = chars.get(i.saturating_add(1)) {
                if c1 == '\u{0E32}' {
                    return true;
                }
                if is_thai_tone(c1) {
                    if let Some(&c2) = chars.get(i.saturating_add(2)) {
                        if c2 == '\u{0E32}' {
                            return true;
                        }
                    }
                }
            }
        }
    }
    false
}

pub fn fix_decomposed_sara_am(raw: &str) -> String {
    let chars: Vec<char> = raw.chars().collect();
    let n = chars.len();
    let mut out = String::with_capacity(raw.len());
    let mut i = 0usize;
    while i < n {
        if chars[i] == '\u{0E4D}' {
            if let Some(&c1) = chars.get(i.saturating_add(1)) {
                if c1 == '\u{0E32}' {
                    out.push('\u{0E33}');
                    i = i.saturating_add(2);
                    continue;
                }
                if is_thai_tone(c1) {
                    if let Some(&c2) = chars.get(i.saturating_add(2)) {
                        if c2 == '\u{0E32}' {
                            out.push(c1);
                            out.push('\u{0E33}');
                            i = i.saturating_add(3);
                            continue;
                        }
                    }
                }
            }
        }
        out.push(chars[i]);
        i = i.saturating_add(1);
    }
    out
}

/// Validates a raw identifier token against WTT 2.0 Level 2 **before** NFC
/// (matching `src/thaicode/lexer.py::validate_thai_identifier` 1:1).
pub fn validate_thai_identifier(raw: &str, span: SourceSpan) -> Result<String, Diagnostic> {
    if raw.contains("\u{0E40}\u{0E40}") {
        let fixed = raw.replace("\u{0E40}\u{0E40}", "\u{0E41}");
        let mut d = Diagnostic::new(
            "E104",
            "lexer",
            alloc::format!(
                "รูปแบบตัวเลขหรือชื่อ \"{}\" ไม่ถูกต้อง (ห้ามใช้สระเอซ้อน (เเ) แทนสระแอ (แ))",
                raw
            ),
            "ใช้เลขอารบิก 0–9 ทศนิยมไม่เกิน 1 จุด และไม่ขึ้นต้นชื่อด้วยตัวเลข",
        )
        .with_span(None, span);
        d.found = Some(String::from(raw));
        d.expected.push(fixed.clone());
        d.replacement = Some(fixed);
        return Err(d);
    }
    if has_decomposed_sara_am(raw) {
        let fixed = fix_decomposed_sara_am(raw);
        let mut d = Diagnostic::new(
            "E104",
            "lexer",
            alloc::format!(
                "รูปแบบตัวเลขหรือชื่อ \"{}\" ไม่ถูกต้อง (ห้ามใช้รูปแยกสระอำ (U+0E4D + U+0E32) ให้ใช้รูปเดี่ยว ำ (U+0E33))",
                raw
            ),
            "ใช้เลขอารบิก 0–9 ทศนิยมไม่เกิน 1 จุด และไม่ขึ้นต้นชื่อด้วยตัวเลข",
        )
        .with_span(None, span);
        d.found = Some(String::from(raw));
        d.expected.push(fixed.clone());
        d.replacement = Some(fixed);
        return Err(d);
    }

    #[derive(Clone, Copy, PartialEq, Eq)]
    enum State {
        None,
        Cons,
        Av,
        Bv,
        ConsTone,
        VowelTone,
        Ad,
    }

    let mut state = State::None;
    for ch in raw.chars() {
        let cp = ch as u32;
        if (0x0E01..=0x0E2E).contains(&cp) {
            state = State::Cons;
        } else if matches!(cp, 0x0E31 | 0x0E34 | 0x0E35 | 0x0E36 | 0x0E37) {
            if state != State::Cons {
                return Err(Diagnostic::new(
                    "E102",
                    "lexer",
                    alloc::format!("พบเครื่องหมายประกอบอักษรไทย \"{}\" ไม่ถูกต้องตามหลักภาษา", raw),
                    "ตรวจสอบพยัญชนะฐานและลำดับสระ-วรรณยุกต์ (WTT 2.0)",
                )
                .with_span(None, span));
            }
            state = State::Av;
        } else if matches!(cp, 0x0E38 | 0x0E39 | 0x0E3A) {
            if state != State::Cons {
                return Err(Diagnostic::new(
                    "E102",
                    "lexer",
                    alloc::format!("พบเครื่องหมายประกอบอักษรไทย \"{}\" ไม่ถูกต้องตามหลักภาษา", raw),
                    "ตรวจสอบพยัญชนะฐานและลำดับสระ-วรรณยุกต์ (WTT 2.0)",
                )
                .with_span(None, span));
            }
            state = State::Bv;
        } else if (0x0E48..=0x0E4B).contains(&cp) {
            match state {
                State::Cons => state = State::ConsTone,
                State::Av | State::Bv => state = State::VowelTone,
                _ => {
                    return Err(Diagnostic::new(
                        "E102",
                        "lexer",
                        alloc::format!("พบเครื่องหมายประกอบอักษรไทย \"{}\" ไม่ถูกต้องตามหลักภาษา", raw),
                        "ตรวจสอบพยัญชนะฐานและลำดับสระ-วรรณยุกต์ (WTT 2.0)",
                    )
                    .with_span(None, span));
                }
            }
        } else if cp == 0x0E4C {
            match state {
                State::Cons | State::Av | State::Bv => state = State::Ad,
                _ => {
                    return Err(Diagnostic::new(
                        "E102",
                        "lexer",
                        alloc::format!("พบเครื่องหมายประกอบอักษรไทย \"{}\" ไม่ถูกต้องตามหลักภาษา", raw),
                        "ตรวจสอบพยัญชนะฐานและลำดับสระ-วรรณยุกต์ (WTT 2.0)",
                    )
                    .with_span(None, span));
                }
            }
        } else if matches!(cp, 0x0E47 | 0x0E4D | 0x0E4E) {
            if state != State::Cons {
                return Err(Diagnostic::new(
                    "E102",
                    "lexer",
                    alloc::format!("พบเครื่องหมายประกอบอักษรไทย \"{}\" ไม่ถูกต้องตามหลักภาษา", raw),
                    "ตรวจสอบพยัญชนะฐานและลำดับสระ-วรรณยุกต์ (WTT 2.0)",
                )
                .with_span(None, span));
            }
            state = State::Ad;
        } else if cp == 0x0E33 {
            match state {
                State::Cons | State::ConsTone => state = State::None,
                _ => {
                    return Err(Diagnostic::new(
                        "E102",
                        "lexer",
                        alloc::format!("พบเครื่องหมายประกอบอักษรไทย \"{}\" ไม่ถูกต้องตามหลักภาษา", raw),
                        "ตรวจสอบพยัญชนะฐานและลำดับสระ-วรรณยุกต์ (WTT 2.0)",
                    )
                    .with_span(None, span));
                }
            }
        } else {
            state = State::None;
        }
    }

    Ok(raw.nfc().collect())
}

/// Strict WTT 2.0 17x17 `CP(a,b)` validation for module paths & security checks (`E620`/`E621`/`E625`).
pub fn validate_wtt2_strict(raw: &str, span: SourceSpan) -> Result<String, Diagnostic> {
    check_forbidden_cf(raw, span)?;
    if has_decomposed_sara_am(raw) {
        return Err(Diagnostic::new(
            "E625",
            "unicode",
            "ตรวจพบรูปแบบสลายสระอำหรือรูปต้องห้าม NFKC (พบสระอำแบบแยกองค์ประกอบ U+0E4D + U+0E32)",
            "ใช้สระอำรูปเดี่ยว U+0E33 และห้ามทำ NFKC/NFKD กับซอร์สโค้ด",
        )
        .with_span(None, span)
        .with_meta("unicode_sec", "decomposed_sara_am", false));
    }

    let mut prev_cls: usize = 1; // NON
    let mut prev_was_cons_or_cons_tone = false;

    for (idx, ch) in raw.chars().enumerate() {
        let cur_cls = classify_wtt_char(ch);
        let op = WTT_CP_MATRIX[prev_cls][cur_cls];
        if op == b'R' || op == b'S' {
            let reason = if prev_cls == 3 && cur_cls == 3 {
                String::from("ห้ามใช้สระหน้าซ้อนกัน (เช่น เเ แทน แ)")
            } else {
                alloc::format!(
                    "ลำดับอักขระไทยผิดกฎ WTT 2.0 ISC_STRICT ({} -> {} = {}) ที่ตำแหน่ง {}",
                    WTT_CLASSES[prev_cls],
                    WTT_CLASSES[cur_cls],
                    op as char,
                    idx
                )
            };
            return Err(Diagnostic::new(
                "E621",
                "unicode",
                alloc::format!("ลำดับสระ/วรรณยุกต์ไทยผิดกฎ WTT 2.0 CP(a,b) ({})", reason),
                "จัดเรียงพยัญชนะฐาน + สระ + วรรณยุกต์ให้ถูกต้องก่อนแปลง NFC",
            )
            .with_span(None, span)
            .with_meta("unicode_sec", if op == b'R' { "wtt2_reject" } else { "wtt2_strict_reject" }, false));
        }

        if ch == '\u{0E33}' && !prev_was_cons_or_cons_tone {
            return Err(Diagnostic::new(
                "E621",
                "unicode",
                alloc::format!(
                    "ลำดับสระ/วรรณยุกต์ไทยผิดกฎ WTT 2.0 CP(a,b) (สระอำ U+0E33 ตามหลัง {} ไม่ได้)",
                    WTT_CLASSES[prev_cls]
                ),
                "จัดเรียงพยัญชนะฐาน + สระ + วรรณยุกต์ให้ถูกต้องก่อนแปลง NFC",
            )
            .with_span(None, span)
            .with_meta("unicode_sec", "wtt2_invalid_sara_am_host", false));
        }

        if cur_cls == 2 {
            prev_was_cons_or_cons_tone = true;
        } else if cur_cls == 10 && prev_cls == 2 {
            prev_was_cons_or_cons_tone = true;
        } else {
            prev_was_cons_or_cons_tone = false;
        }
        prev_cls = cur_cls;
    }

    Ok(raw.nfc().collect())
}
