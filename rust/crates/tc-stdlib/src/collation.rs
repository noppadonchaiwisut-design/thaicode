//! Deterministic Thai Collation (`collation_ver=1` byte-exact with Python `_thai_collation.py`,
//! plus `collation_ver=2` CLDR 48 + NECTEC 4-pass with UTF-8 binary tie-breaker).

use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use tc_unicode::normalize_nfc;

pub const COLLATION_VER_1: i64 = 1;
pub const COLLATION_VER_2: i64 = 2;

const THAI_CONSONANTS: &str = "กขฃคฅฆงจฉชซฌญฎฏฐฑฒณดตถทธนบปผฝพฟภมยรฤลฦวศษสหฬอฮ";
const THAI_VOWELS: &str = "ะัา\u{0E4D}ิีึืุูเแโใไ";

fn consonant_order(ch: char) -> Option<u16> {
    for (idx, c) in THAI_CONSONANTS.chars().enumerate() {
        if c == ch {
            return Some((idx as u16).saturating_add(1));
        }
    }
    None
}

fn vowel_order(ch: char) -> Option<u8> {
    for (idx, c) in THAI_VOWELS.chars().enumerate() {
        if c == ch {
            return Some((idx as u8).saturating_add(1));
        }
    }
    None
}

fn is_leading_vowel(ch: char) -> bool {
    matches!(ch, 'เ' | 'แ' | 'โ' | 'ใ' | 'ไ')
}

fn is_tone(ch: char) -> bool {
    matches!(ch, '\u{0E48}' | '\u{0E49}' | '\u{0E4A}' | '\u{0E4B}')
}

fn is_mark(ch: char) -> bool {
    matches!(ch, '\u{0E4C}' | '\u{0E4D}' | '\u{0E4E}' | '\u{0E47}')
}

fn is_combining_vowel(ch: char) -> bool {
    matches!(
        ch,
        '\u{0E31}' | '\u{0E34}' | '\u{0E35}' | '\u{0E36}' | '\u{0E37}' | '\u{0E38}' | '\u{0E39}' | '\u{0E3A}'
    )
}

pub fn normalize_thai_collation_source(text: &str) -> String {
    let nfc = normalize_nfc(text);
    let decomposed = nfc.replace('\u{0E33}', "\u{0E4D}\u{0E32}");
    let chars: Vec<char> = decomposed.chars().collect();
    let n = chars.len();
    let mut out = String::with_capacity(decomposed.len());
    let mut i = 0usize;
    while i < n {
        let ch = chars[i];
        if is_leading_vowel(ch) && i.saturating_add(1) < n && consonant_order(chars[i.saturating_add(1)]).is_some() {
            out.push(chars[i.saturating_add(1)]);
            i = i.saturating_add(2);
            while i < n && (is_tone(chars[i]) || is_mark(chars[i]) || is_combining_vowel(chars[i])) {
                out.push(chars[i]);
                i = i.saturating_add(1);
            }
            out.push(ch);
        } else {
            out.push(ch);
            i = i.saturating_add(1);
        }
    }
    out
}

/// Deterministic Thai sort key:
/// - `version == 1`: Byte-for-byte identical to `src/thaicode/stdlib/_thai_collation.py::thai_sort_key(ver=1)`.
/// - `version == 2`: CLDR 48 + NECTEC 4-pass with explicit Level 4 UTF-8 binary tie-breaker and `U+0E3A` pinthu weight.
pub fn thai_sort_key(text: &str, version: i64) -> Result<Vec<u8>, String> {
    if version != COLLATION_VER_1 && version != COLLATION_VER_2 {
        return Err(format!("Unsupported collation_ver={} (expected 1 or 2)", version));
    }

    let norm = normalize_thai_collation_source(text);
    let mut primary: Vec<u16> = Vec::new();
    let mut secondary: Vec<u8> = Vec::new();
    let mut tertiary: Vec<u8> = Vec::new();

    for ch in norm.chars() {
        if let Some(co) = consonant_order(ch) {
            primary.push(0x2000u16.saturating_add(co));
            secondary.push(0x01);
            tertiary.push(0x01);
        } else if let Some(vo) = vowel_order(ch) {
            secondary.push(0x20u8.saturating_add(vo));
        } else if is_tone(ch) {
            tertiary.push(0x20u8.saturating_add((ch as u32).saturating_sub(0x0E47) as u8));
        } else if is_mark(ch) {
            tertiary.push(0x30u8.saturating_add((ch as u32).saturating_sub(0x0E40) as u8));
        } else if version == COLLATION_VER_2 && ch == '\u{0E3A}' {
            // Explicit NECTEC/CLDR 48 pinthu secondary weight after vowels
            secondary.push(0x3F);
        } else {
            for fc in ch.to_lowercase() {
                let cp = fc as u32;
                if cp < 0x80 {
                    primary.push(0x4000u16.saturating_add(cp as u16));
                } else {
                    primary.push(0x5000u16.saturating_add((cp & 0xFFFF) as u16));
                }
                secondary.push(0x01);
                tertiary.push(if fc == ch { 0x01 } else { 0x02 });
            }
        }
    }

    let mut buf = Vec::with_capacity(
        primary.len().saturating_mul(2).saturating_add(secondary.len()).saturating_add(tertiary.len()).saturating_add(8),
    );
    buf.push((version & 0xFF) as u8);
    for w in primary {
        buf.extend_from_slice(&w.to_be_bytes());
    }
    buf.push(0x00);
    buf.extend_from_slice(&secondary);
    buf.push(0x00);
    buf.extend_from_slice(&tertiary);
    if version == COLLATION_VER_2 {
        // Level 4: deterministic UTF-8 NFC binary tie-breaker
        buf.push(0x00);
        buf.extend_from_slice(normalize_nfc(text).as_bytes());
    }
    Ok(buf)
}
