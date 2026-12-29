//! Unicode 17 Security: 15 Forbidden Cf/BiDi Chars, Script Mixing, Thai Skeleton, and NTFS Rules.

use alloc::collections::BTreeSet;
use alloc::format;
use alloc::string::String;
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;
use unicode_normalization::UnicodeNormalization;

pub const FORBIDDEN_CF_CHARS: [char; 15] = [
    '\u{200B}', '\u{200C}', '\u{200D}', '\u{200E}', '\u{200F}',
    '\u{202A}', '\u{202B}', '\u{202C}', '\u{202D}', '\u{202E}',
    '\u{2066}', '\u{2067}', '\u{2068}', '\u{2069}', '\u{FEFF}',
];

pub const BIDI_CONTROLS: [char; 9] = [
    '\u{202A}', '\u{202B}', '\u{202C}', '\u{202D}', '\u{202E}',
    '\u{2066}', '\u{2067}', '\u{2068}', '\u{2069}',
];

#[inline]
pub fn is_forbidden_cf(ch: char) -> bool {
    FORBIDDEN_CF_CHARS.contains(&ch)
}

#[inline]
pub fn is_bidi_control(ch: char) -> bool {
    BIDI_CONTROLS.contains(&ch)
}

pub fn check_forbidden_cf(text: &str, span: SourceSpan) -> Result<(), Diagnostic> {
    for (idx, ch) in text.chars().enumerate() {
        if is_forbidden_cf(ch) {
            return Err(Diagnostic::new(
                "E620",
                "unicode",
                format!("พบอักขระควบคุม Cf หรือ BiDi ต้องห้าม (พบอักขระต้องห้าม U+{:04X} ที่ตำแหน่ง {})", ch as u32, idx),
                "ลบอักขระล่องหน (ZWSP/ZWJ/BiDi/BOM) ออกจากชื่อโมดูลหรือเส้นทาง",
            )
            .with_span(None, span)
            .with_meta("unicode_sec", "forbidden_cf_bidi", false));
        }
    }
    Ok(())
}

fn char_script(ch: char) -> &'static str {
    let cp = ch as u32;
    if (0x0E00..=0x0E7F).contains(&cp) {
        "Thai"
    } else if (0x0E80..=0x0EFF).contains(&cp) {
        "Lao"
    } else if ch.is_ascii_alphabetic() {
        "Latn"
    } else if ch.is_ascii_digit() || matches!(ch, '_' | '-' | '.') {
        "Common"
    } else if ch.is_alphabetic() {
        "Other"
    } else {
        "Common"
    }
}

/// Enforces Moderately Restrictive script mixing (`{Latn, Thai}` allowed; `{Thai, Lao}` blocked -> `E622`).
pub fn check_script_mixing(
    text: &str,
    is_module_segment: bool,
    span: SourceSpan,
) -> Result<BTreeSet<&'static str>, Diagnostic> {
    check_forbidden_cf(text, span)?;
    let mut scripts = BTreeSet::new();
    for ch in text.chars() {
        let sc = char_script(ch);
        if sc != "Common" {
            scripts.insert(sc);
        }
    }
    if scripts.contains("Thai") && scripts.contains("Lao") {
        return Err(Diagnostic::new(
            "E622",
            "unicode",
            format!("ตรวจพบการผสมสคริปต์ต้องห้าม (ตรวจพบการผสมอักษรไทยและลาวใน \"{}\")", text),
            "ใช้สคริปต์เดียวต่อชื่อโมดูล และหลีกเลี่ยงอักขระลาวปนไทย",
        )
        .with_span(None, span)
        .with_meta("unicode_sec", "mixed_thai_lao", false));
    }
    if is_module_segment && scripts.len() > 1 {
        return Err(Diagnostic::new(
            "E622",
            "unicode",
            format!("ตรวจพบการผสมสคริปต์ต้องห้าม (ชื่อโมดูล \"{}\" ผสมหลายสคริปต์)", text),
            "ใช้สคริปต์เดียวต่อชื่อโมดูล และหลีกเลี่ยงอักขระลาวปนไทย",
        )
        .with_span(None, span)
        .with_meta("unicode_sec", "module_segment_mixed_script", false));
    }
    if !is_module_segment && scripts.len() > 1 {
        let only_latn_thai = scripts.len() == 2 && scripts.contains("Latn") && scripts.contains("Thai");
        if !only_latn_thai {
            return Err(Diagnostic::new(
                "E622",
                "unicode",
                format!("ตรวจพบการผสมสคริปต์ต้องห้าม (ตัวระบุ \"{}\" ผสมสคริปต์นอกเหนือจาก {{Latn, Thai}})", text),
                "ใช้สคริปต์เดียวหรือผสมเฉพาะไทยกับอังกฤษเท่านั้น",
            )
            .with_span(None, span)
            .with_meta("unicode_sec", "identifier_disallowed_script_mix", false));
        }
    }
    Ok(scripts)
}

fn map_thai_lao_skeleton(ch: char) -> Option<char> {
    Some(match ch {
        'ກ' => 'ก', 'ຂ' => 'ข', 'ຄ' => 'ค', 'ງ' => 'ง', 'ຈ' => 'จ',
        'ສ' => 'ส', 'ຊ' => 'ช', 'ຍ' => 'ย', 'ດ' => 'ด', 'ຕ' => 'ต',
        'ຖ' => 'ถ', 'ທ' => 'ท', 'ນ' => 'น', 'ບ' => 'บ', 'ປ' => 'ป',
        'ຜ' => 'ผ', 'ຝ' => 'ฝ', 'ພ' => 'พ', 'ຟ' => 'ฟ', 'ມ' => 'ม',
        'ຣ' => 'ร', 'ລ' => 'ล', 'ວ' => 'ว', 'ຫ' => 'ห', 'ອ' => 'อ', 'ຮ' => 'ฮ',
        'ະ' => 'ะ', 'ັ' => 'ั', 'າ' => 'า', 'ຳ' => 'ำ', 'ິ' => 'ิ', 'ີ' => 'ี',
        'ຶ' => 'ึ', 'ື' => 'ื', 'ຸ' => 'ุ', 'ູ' => 'ู', 'ເ' => 'เ', 'ແ' => 'แ',
        'ໂ' => 'โ', 'ໃ' => 'ใ', 'ໄ' => 'ไ', '່' => '่', '້' => '้', '໊' => '๊',
        '໋' => '๋', 'ໆ' => 'ๆ',
        '໐' | '๐' | 'O' | 'o' => '0',
        '໑' | '๑' => '1', '໒' | '๒' => '2', '໓' | '๓' => '3',
        '໔' | '๔' => '4', '໕' | '๕' => '5', '໖' | '๖' => '6',
        '໗' | '๗' => '7', '໘' | '๘' => '8', '໙' | '๙' => '9',
        _ => return None,
    })
}

/// Collision-detection skeleton (NEVER used as storage key; NEVER folds ด/ต, พ/ผ, ฝ/ฟ, ฎ/ฏ).
pub fn thai_skeleton(text: &str) -> String {
    let nfc: String = text.nfc().collect();
    let replaced = nfc.replace("\u{0E40}\u{0E40}", "\u{0E41}");
    let mut out = String::with_capacity(replaced.len());
    let mut prev: Option<char> = None;
    for ch in replaced.chars() {
        if ch == '\u{0E45}' && !matches!(prev, Some('\u{0E24}' | '\u{0E26}')) {
            out.push('\u{0E32}');
        } else if let Some(m) = map_thai_lao_skeleton(ch) {
            out.push(m);
        } else {
            for lc in ch.to_lowercase() {
                out.push(lc);
            }
        }
        prev = Some(ch);
    }
    out
}

/// Validates a path segment against Windows NTFS reserved devices, 8.3 short names, and forbidden chars (`E624`).
pub fn check_ntfs_segment(segment: &str, span: SourceSpan) -> Result<(), Diagnostic> {
    if segment.is_empty() {
        return Ok(());
    }
    if segment.ends_with('.') || segment.ends_with(' ') {
        return Err(Diagnostic::new(
            "E624",
            "unicode",
            format!("ชื่อไฟล์หรือเส้นทางละเมิดกฎ Windows NTFS (ลงท้ายด้วยจุดหรือช่องว่าง: \"{}\")", segment),
            "หลีกเลี่ยงจุดหรือช่องว่างท้ายชื่อไฟล์",
        )
        .with_span(None, span)
        .with_meta("unicode_sec", "ntfs_trailing_dot_space", false));
    }
    for ch in segment.chars() {
        if (ch as u32) < 0x20 || matches!(ch, '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*') {
            return Err(Diagnostic::new(
                "E624",
                "unicode",
                format!("ชื่อไฟล์หรือเส้นทางละเมิดกฎ Windows NTFS (พบอักขระต้องห้ามใน \"{}\")", segment),
                "หลีกเลี่ยงอักขระต้องห้ามบน Windows NTFS",
            )
            .with_span(None, span)
            .with_meta("unicode_sec", "ntfs_forbidden_char", false));
        }
    }
    let stem = segment.split('.').next().unwrap_or(segment);
    let upper = stem.to_uppercase();
    let is_reserved = matches!(
        upper.as_str(),
        "CON" | "PRN" | "AUX" | "NUL"
        | "COM1" | "COM2" | "COM3" | "COM4" | "COM5" | "COM6" | "COM7" | "COM8" | "COM9"
        | "LPT1" | "LPT2" | "LPT3" | "LPT4" | "LPT5" | "LPT6" | "LPT7" | "LPT8" | "LPT9"
        | "COM\u{00B9}" | "COM\u{00B2}" | "COM\u{00B3}"
        | "LPT\u{00B9}" | "LPT\u{00B2}" | "LPT\u{00B3}"
    );
    if is_reserved {
        return Err(Diagnostic::new(
            "E624",
            "unicode",
            format!("ชื่อไฟล์หรือเส้นทางละเมิดกฎ Windows NTFS (ชื่ออุปกรณ์สงวน \"{}\")", segment),
            "หลีกเลี่ยงชื่ออุปกรณ์สงวน CON/PRN/AUX/NUL/COM/LPT",
        )
        .with_span(None, span)
        .with_meta("unicode_sec", "ntfs_reserved_device", false));
    }
    // Check 8.3 short name pattern ~<digits>(.|$)
    let bytes = segment.as_bytes();
    for i in 0..bytes.len() {
        if bytes[i] == b'~' {
            let mut j = i.saturating_add(1);
            let mut has_digit = false;
            while j < bytes.len() && bytes[j].is_ascii_digit() {
                has_digit = true;
                j = j.saturating_add(1);
            }
            if has_digit && (j == bytes.len() || bytes[j] == b'.') {
                return Err(Diagnostic::new(
                    "E624",
                    "unicode",
                    format!("ชื่อไฟล์หรือเส้นทางละเมิดกฎ Windows NTFS (รูปแบบชื่อสั้น 8.3 \"{}\")", segment),
                    "หลีกเลี่ยงรูปแบบ ~1 ในชื่อไฟล์",
                )
                .with_span(None, span)
                .with_meta("unicode_sec", "ntfs_83_short_name", false));
            }
        }
    }
    Ok(())
}

/// Validate registry package name (v2.0.0 Supply Chain rule: ASCII `[a-z0-9_-]` + `@namespace`).
pub fn validate_registry_package_name(name: &str, span: SourceSpan) -> Result<(), Diagnostic> {
    let err = |reason: &str| {
        Diagnostic::new(
            "E780",
            "registry",
            format!("ชื่อแพ็กเกจ \"{}\" ไม่ถูกต้อง ({})", name, reason),
            "ใช้รูปแบบ @namespace/package-name ด้วยตัวพิมพ์เล็ก ASCII [a-z0-9_-] เท่านั้น",
        )
        .with_span(None, span)
        .with_meta("registry_engine", "invalid_package_name", false)
    };
    let Some(rest) = name.strip_prefix('@') else {
        return Err(err("ต้องขึ้นต้นด้วย @namespace/"));
    };
    let Some((ns, pkg)) = rest.split_once('/') else {
        return Err(err("ต้องมีรูปแบบ @namespace/package"));
    };
    if ns.is_empty() || pkg.is_empty() || pkg.contains('/') {
        return Err(err("namespace หรือชื่อแพ็กเกจว่างหรือมี / ซ้อน"));
    }
    let valid_part = |s: &str| -> bool {
        let b = s.as_bytes();
        !b.is_empty()
            && b.len() <= 64
            && b[0].is_ascii_lowercase()
            && b.iter().all(|&c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'_' || c == b'-')
    };
    if !valid_part(ns) || !valid_part(pkg) {
        return Err(err("อนุญาตเฉพาะ ASCII ตัวพิมพ์เล็ก [a-z0-9_-] ขึ้นต้นด้วย [a-z] เพื่อกัน Homoglyph"));
    }
    Ok(())
}
