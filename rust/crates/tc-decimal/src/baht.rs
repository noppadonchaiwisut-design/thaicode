//! Thai Baht (`มาตรฐาน/เงินบาท`) exact decimal operations matching `mod_baht.py` 1:1
//! plus `decimal_sort_key` matching `_thai_collation.py::decimal_sort_key` byte-for-byte.

use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;

use crate::decimal::{Decimal, DecimalContext, DecimalKind, RoundingMode};

pub const MAX_BAHT_INPUT_LEN: usize = 128;
pub const MAX_SPLIT_PARTS: usize = 100_000;

pub fn translate_thai_to_arabic(s: &str) -> String {
    s.chars()
        .map(|ch| match ch {
            '๐' => '0', '๑' => '1', '๒' => '2', '๓' => '3', '๔' => '4',
            '๕' => '5', '๖' => '6', '๗' => '7', '๘' => '8', '๙' => '9',
            other => other,
        })
        .collect()
}

pub fn translate_arabic_to_thai(s: &str) -> String {
    s.chars()
        .map(|ch| match ch {
            '0' => '๐', '1' => '๑', '2' => '๒', '3' => '๓', '4' => '๔',
            '5' => '๕', '6' => '๖', '7' => '๗', '8' => '๘', '9' => '๙',
            other => other,
        })
        .collect()
}

pub fn parse_rounding_mode(mode_raw: &str, fn_name: &str, span: SourceSpan) -> Result<RoundingMode, Diagnostic> {
    match mode_raw.trim() {
        "HALF_UP" => Ok(RoundingMode::HalfUp),
        "HALF_EVEN" => Ok(RoundingMode::HalfEven),
        _ => Err(Diagnostic::new(
            "E507",
            "stdlib",
            format!(
                "พารามิเตอร์หรือตัวเลือกของไลบรารีมาตรฐานไม่ถูกต้อง (ไม่รู้จักโหมดปัดเศษ \"{}\" ในฟังก์ชัน \"{}\" รองรับเฉพาะ \"HALF_UP\" หรือ \"HALF_EVEN\")",
                mode_raw, fn_name
            ),
            "ตรวจสอบชื่อคีย์และชนิดค่าในพจนานุกรมตัวเลือก โหมดปัดเศษ (HALF_UP/HALF_EVEN) หรือช่วงตัวเลขที่อนุญาต",
        )
        .with_span(None, span)),
    }
}

fn is_whitelisted_char(ch: char, allow_comma: bool) -> bool {
    ch.is_ascii_digit()
        || ('๐'..='๙').contains(&ch)
        || matches!(ch, '+' | '-' | '.')
        || (allow_comma && ch == ',')
}

fn valid_comma_grouping(s: &str) -> bool {
    let parts: Vec<&str> = s.split(',').collect();
    if parts.is_empty() {
        return false;
    }
    let first = parts[0];
    if first.is_empty() || first.len() > 3 || !first.bytes().all(|b| b.is_ascii_digit()) {
        return false;
    }
    for p in &parts[1..] {
        if p.len() != 3 || !p.bytes().all(|b| b.is_ascii_digit()) {
            return false;
        }
    }
    true
}

/// 2-step strict whitelist validation & Thai digit translation matching `mod_baht.py`.
pub fn validate_and_clean_number_str(
    raw: &str,
    allow_comma: bool,
    fn_name: &str,
    span: SourceSpan,
) -> Result<(String, bool), Diagnostic> {
    let e506 = |reason: String| {
        Diagnostic::new(
            "E506",
            "stdlib",
            format!("รูปแบบตัวเลขหรือเงินบาทไม่ถูกต้อง ({})", reason),
            "ส่งค่าเป็นจำนวนเต็มหรือข้อความตัวเลขอารบิก/เลขไทย ๐–๙ ที่ถูกต้องเท่านั้น (ห้ามใช้ float หรือตรรกะ)",
        )
        .with_span(None, span)
    };

    let s = raw.trim();
    if s.is_empty() {
        return Err(e506(format!("ข้อความตัวเลขในฟังก์ชัน \"{}\" ว่างเปล่า", fn_name)));
    }
    if s.chars().count() > MAX_BAHT_INPUT_LEN {
        return Err(e506(format!(
            "ข้อความตัวเลขในฟังก์ชัน \"{}\" ยาวเกินขีดจำกัดสูงสุด ({} ตัวอักษร)",
            fn_name, MAX_BAHT_INPUT_LEN
        )));
    }
    for ch in s.chars() {
        if !is_whitelisted_char(ch, allow_comma) {
            return Err(e506(format!(
                "พบอักขระที่ไม่รองรับ '{}' (U+{:04X}) ในข้อความตัวเลข \"{}\" ของฟังก์ชัน \"{}\"",
                ch, ch as u32, raw, fn_name
            )));
        }
    }

    let translated = translate_thai_to_arabic(s);
    let (sign, body) = if let Some(r) = translated.strip_prefix('+') {
        ("+", r)
    } else if let Some(r) = translated.strip_prefix('-') {
        ("-", r)
    } else {
        ("", translated.as_str())
    };
    if body.is_empty() || body.contains('+') || body.contains('-') {
        return Err(e506(format!("รูปแบบเครื่องหมายหรือตัวเลข \"{}\" ไม่ถูกต้องในฟังก์ชัน \"{}\"", raw, fn_name)));
    }

    let dot_count = body.bytes().filter(|&b| b == b'.').count();
    if dot_count > 1 {
        return Err(e506(format!("ข้อความตัวเลข \"{}\" มีจุดทศนิยมมากกว่า 1 จุด", raw)));
    }

    let (int_part, frac_part, has_dot) = match body.split_once('.') {
        Some((i, f)) => (i, f, true),
        None => (body, "", false),
    };

    if frac_part.contains(',') {
        return Err(e506(format!("ไม่อนุญาตเครื่องหมายคอมมาหลังจุดทศนิยมใน \"{}\"", raw)));
    }
    if has_dot && frac_part.is_empty() {
        return Err(e506(format!("ข้อความตัวเลข \"{}\" ต้องมีหลักทศนิยมหลังจุด \".\"", raw)));
    }
    if has_dot && !frac_part.bytes().all(|b| b.is_ascii_digit()) {
        return Err(e506(format!("ส่วนทศนิยมของ \"{}\" ไม่ถูกต้อง", raw)));
    }

    let int_clean: String = if int_part.contains(',') {
        if !allow_comma || !valid_comma_grouping(int_part) {
            return Err(e506(format!(
                "การจัดกลุ่มหลักพันด้วยคอมมาใน \"{}\" ไม่ถูกต้อง (ต้องจัดกลุ่มทีละ 3 หลัก เช่น \"1,234.50\")",
                raw
            )));
        }
        int_part.replace(',', "")
    } else {
        if !int_part.is_empty() && !int_part.bytes().all(|b| b.is_ascii_digit()) {
            return Err(e506(format!("ส่วนจำนวนเต็มของ \"{}\" ไม่ถูกต้อง", raw)));
        }
        String::from(int_part)
    };

    if int_clean.is_empty() && frac_part.is_empty() {
        return Err(e506(format!("ข้อความตัวเลข \"{}\" ต้องมีตัวเลขอย่างน้อย 1 หลัก", raw)));
    }

    let clean = if has_dot {
        let prefix = if int_clean.is_empty() { "0" } else { int_clean.as_str() };
        format!("{}{}.{}", sign, prefix, frac_part)
    } else {
        format!("{}{}", sign, int_clean)
    };
    Ok((clean, has_dot))
}

pub fn parse_baht_str(
    raw: &str,
    allow_comma: bool,
    fn_name: &str,
    span: SourceSpan,
) -> Result<Decimal, Diagnostic> {
    let (clean, _) = validate_and_clean_number_str(raw, allow_comma, fn_name, span)?;
    Decimal::parse_exact(&clean).ok_or_else(|| {
        Diagnostic::new(
            "E506",
            "stdlib",
            format!("รูปแบบตัวเลขหรือเงินบาทไม่ถูกต้อง (ไม่สามารถแปลงข้อความ \"{}\" เป็นจำนวนฐานสิบได้)", raw),
            "ส่งค่าเป็นจำนวนเต็มหรือข้อความตัวเลขอารบิก/เลขไทย ๐–๙ ที่ถูกต้องเท่านั้น",
        )
        .with_span(None, span)
    })
}

pub fn baht_round(d: &Decimal, round_satang: bool, mode: RoundingMode, span: SourceSpan) -> Result<String, Diagnostic> {
    let mut ctx = DecimalContext::baht_default();
    ctx.rounding = mode;
    let out = if round_satang {
        let q = d.quantize(&Decimal::satang_quantum(), &mut ctx);
        if ctx.flags.invalid_operation || !q.is_finite() {
            return Err(Diagnostic::new(
                "E507",
                "stdlib",
                "พารามิเตอร์หรือตัวเลือกของไลบรารีมาตรฐานไม่ถูกต้อง (ไม่สามารถปัดเศษจำนวนเงินบาทได้)",
                "ตรวจสอบขนาดจำนวนเงินบาทไม่ให้เกิน 28 หลัก",
            )
            .with_span(None, span));
        }
        q
    } else {
        d.clone()
    };
    Ok(out.to_fixed_baht_string())
}

pub fn baht_vat(
    amount: &Decimal,
    rate: &Decimal,
    vat_included: bool,
    mode: RoundingMode,
    span: SourceSpan,
) -> Result<(String, String, String), Diagnostic> {
    let zero = Decimal::from_i64(0);
    if matches!(rate.compare_numeric(&zero), Some(core::cmp::Ordering::Less)) {
        return Err(Diagnostic::new(
            "E507",
            "stdlib",
            format!(
                "พารามิเตอร์หรือตัวเลือกของไลบรารีมาตรฐานไม่ถูกต้อง (อัตราภาษี VAT ต้องไม่ติดลบ ได้รับ {}%)",
                rate.to_fixed_baht_string()
            ),
            "ส่งอัตราภาษี VAT ตั้งแต่ 0 ขึ้นไป",
        )
        .with_span(None, span));
    }

    let mut ctx = DecimalContext::baht_default();
    ctx.rounding = mode;
    let satang = Decimal::satang_quantum();
    let hundred = Decimal::from_i64(100);

    let (subtotal, vat, total) = if !vat_included {
        let sub = amount.quantize(&satang, &mut ctx);
        let raw_vat = sub.mul(rate, &mut ctx).div(&hundred, &mut ctx);
        let v = raw_vat.quantize(&satang, &mut ctx);
        let tot = sub.add(&v, &mut ctx);
        (sub, v, tot)
    } else {
        let tot = amount.quantize(&satang, &mut ctx);
        let denom = hundred.add(rate, &mut ctx);
        let raw_sub = tot.mul(&hundred, &mut ctx).div(&denom, &mut ctx);
        let sub = raw_sub.quantize(&satang, &mut ctx);
        let v = tot.sub(&sub, &mut ctx);
        (sub, v, tot)
    };

    if ctx.flags.invalid_operation || !subtotal.is_finite() || !vat.is_finite() || !total.is_finite() {
        return Err(Diagnostic::new(
            "E507",
            "stdlib",
            "พารามิเตอร์หรือตัวเลือกของไลบรารีมาตรฐานไม่ถูกต้อง (เกิดข้อผิดพลาดในการคำนวณภาษี VAT)",
            "ตรวจสอบมูลค่าและอัตราภาษีให้อยู่ในช่วงทศนิยม 28 หลัก",
        )
        .with_span(None, span));
    }
    Ok((
        subtotal.to_fixed_baht_string(),
        vat.to_fixed_baht_string(),
        total.to_fixed_baht_string(),
    ))
}

pub fn baht_split(
    amount: &Decimal,
    parts: usize,
    mode: RoundingMode,
    span: SourceSpan,
) -> Result<Vec<String>, Diagnostic> {
    if parts < 1 || parts > MAX_SPLIT_PARTS {
        return Err(Diagnostic::new(
            "E507",
            "stdlib",
            format!(
                "พารามิเตอร์หรือตัวเลือกของไลบรารีมาตรฐานไม่ถูกต้อง (จำนวนส่วนต้องอยู่ในช่วง 1..={})",
                MAX_SPLIT_PARTS
            ),
            "ส่งจำนวนส่วนตั้งแต่ 1 ถึง 100,000",
        )
        .with_span(None, span));
    }
    let mut ctx = DecimalContext::baht_default();
    ctx.rounding = mode;
    let total_q = amount.quantize(&Decimal::satang_quantum(), &mut ctx);
    if ctx.flags.invalid_operation || !total_q.is_finite() {
        return Err(Diagnostic::new(
            "E507",
            "stdlib",
            "พารามิเตอร์หรือตัวเลือกของไลบรารีมาตรฐานไม่ถูกต้อง (เกิดข้อผิดพลาดในการแบ่งเงินบาท)",
            "ตรวจสอบยอดเงินบาทให้อยู่ในช่วง 28 หลัก",
        )
        .with_span(None, span));
    }
    let DecimalKind::Finite { sign, coeff, exp } = &total_q.kind else {
        unreachable!()
    };
    // total_q has exp == -2, so coeff IS abs(total_satang) directly!
    debug_assert_eq!(*exp, -2);
    let total_satang_abs = coeff.to_u128().ok_or_else(|| {
        Diagnostic::new(
            "E507",
            "stdlib",
            "ยอดเงินบาทมีขนาดใหญ่เกินช่วงคำนวณสำหรับแบ่งส่วน",
            "ลดขนาดยอดเงินบาท",
        )
        .with_span(None, span)
    })?;
    let p_u128 = parts as u128;
    let base_satang = total_satang_abs.checked_div(p_u128).unwrap_or(0);
    let remainder = total_satang_abs.checked_rem(p_u128).unwrap_or(0);

    let mut shares = Vec::with_capacity(parts);
    for idx in 0..parts {
        let mag = if (idx as u128) < remainder {
            base_satang.saturating_add(1)
        } else {
            base_satang
        };
        let d = Decimal {
            kind: DecimalKind::Finite {
                sign: *sign && mag > 0,
                coeff: crate::biguint::BigDecInt::from_u128(mag),
                exp: -2,
            },
        };
        shares.push(d.to_fixed_baht_string());
    }
    Ok(shares)
}

/// Order-preserving binary sort key matching `src/thaicode/stdlib/_thai_collation.py::decimal_sort_key` byte-for-byte.
pub fn decimal_sort_key(dec_text: &str) -> Result<Vec<u8>, String> {
    let d = Decimal::parse_exact(dec_text.trim())
        .ok_or_else(|| format!("Invalid decimal string for sort key: {:?}", dec_text))?;
    let DecimalKind::Finite { sign, coeff, exp } = d.kind else {
        return Err(format!("Non-finite decimal forbidden: {:?}", dec_text));
    };
    if coeff.is_zero() {
        return Ok(alloc::vec![0x02]);
    }
    let sign_byte: u8 = if sign { 0x01 } else { 0x03 };
    let raw_digits = coeff.to_decimal_string();
    let trimmed = raw_digits.trim_end_matches('0');
    let trailing_zeros = raw_digits.len().saturating_sub(trimmed.len()) as i64;
    let norm_exp = (exp as i64).saturating_add(trailing_zeros);
    let exp10 = (trimmed.len() as i64).saturating_add(norm_exp);
    let biased_exp_i64 = exp10.saturating_add(1i64 << 31);
    let biased_exp = u32::try_from(biased_exp_i64)
        .map_err(|_| format!("Decimal exponent out of sort-key range: {}", exp10))?;

    let mut out = Vec::with_capacity(trimmed.len().saturating_add(6));
    out.push(sign_byte);
    if !sign {
        out.extend_from_slice(&biased_exp.to_be_bytes());
        out.extend_from_slice(trimmed.as_bytes());
        out.push(0x00);
    } else {
        let inv_exp = u32::MAX.saturating_sub(biased_exp);
        out.extend_from_slice(&inv_exp.to_be_bytes());
        for &b in trimmed.as_bytes() {
            out.push(0xFFu8.saturating_sub(b));
        }
        out.push(0xFF);
    }
    Ok(out)
}
