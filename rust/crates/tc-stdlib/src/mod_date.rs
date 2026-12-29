//! Built-in module `มาตรฐาน/วันที่` (7 functions, Proleptic Buddhist Era 544–10542, UTC+7).

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use tc_core::error::Diagnostic;
use tc_core::host::HostEnv;
use tc_core::value::{ObjId, Value};
use tc_core::SourceSpan;
use tc_decimal::baht::translate_arabic_to_thai;
use tc_vm::dict::DictKey;
use tc_vm::heap::{HeapObject, ModuleObj};
use tc_vm::Vm;

use crate::options::{check_arity_range, e507, extract_options, opt_bool, opt_str};

pub const MODULE_NAME_DATE: &str = "มาตรฐาน/วันที่";

const BE_OFFSET: i64 = 543;
const THAI_MONTHS_FULL: [&str; 13] = [
    "", "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
    "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม",
];
const THAI_MONTHS_SHORT: [&str; 13] = [
    "", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
    "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.",
];

fn e505(reason: String, span: SourceSpan) -> Diagnostic {
    Diagnostic::new(
        "E505",
        "stdlib",
        format!("ข้อมูลวันที่หรือเวลาไม่ถูกต้อง ({})", reason),
        "ตรวจสอบเลขปี พ.ศ. (544–10542), เดือน, วัน, เวลา, โครงสร้างพจนานุกรมวันที่ หรือรูปแบบ ISO 8601 ที่มีเขตเวลาชัดเจน",
    )
    .with_span(None, span)
}

fn is_leap_ce(y: i64) -> bool {
    (y % 4 == 0 && y % 100 != 0) || (y % 400 == 0)
}

fn days_in_month(ce_y: i64, m: i64) -> i64 {
    match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => if is_leap_ce(ce_y) { 29 } else { 28 },
        _ => 0,
    }
}

/// Howard Hinnant days-from-civil (1970-01-01 = 0).
fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y_adj = if m <= 2 { y.saturating_sub(1) } else { y };
    let era = if y_adj >= 0 { y_adj } else { y_adj.saturating_sub(399) }.checked_div(400).unwrap_or(0);
    let yoe = y_adj.saturating_sub(era.saturating_mul(400));
    let m_adj = if m > 2 { m.saturating_sub(3) } else { m.saturating_add(9) };
    let doy = m_adj.saturating_mul(153).saturating_add(2).checked_div(5).unwrap_or(0).saturating_add(d.saturating_sub(1));
    let doe = yoe.saturating_mul(365)
        .saturating_add(yoe.checked_div(4).unwrap_or(0))
        .saturating_sub(yoe.checked_div(100).unwrap_or(0))
        .saturating_add(doy);
    era.saturating_mul(146_097).saturating_add(doe).saturating_sub(719_468)
}

/// Howard Hinnant civil-from-days (1970-01-01 = 0).
fn civil_from_days(z: i64) -> (i64, i64, i64) {
    let z = z.saturating_add(719_468);
    let era = if z >= 0 { z } else { z.saturating_sub(146_096) }.checked_div(146_097).unwrap_or(0);
    let doe = z.saturating_sub(era.saturating_mul(146_097));
    let yoe = doe
        .saturating_sub(doe.checked_div(1460).unwrap_or(0))
        .saturating_add(doe.checked_div(36524).unwrap_or(0))
        .saturating_sub(doe.checked_div(146_096).unwrap_or(0))
        .checked_div(365)
        .unwrap_or(0);
    let y = yoe.saturating_add(era.saturating_mul(400));
    let doy = doe.saturating_sub(
        yoe.saturating_mul(365)
            .saturating_add(yoe.checked_div(4).unwrap_or(0))
            .saturating_sub(yoe.checked_div(100).unwrap_or(0)),
    );
    let mp = doy.saturating_mul(5).saturating_add(2).checked_div(153).unwrap_or(0);
    let d = doy.saturating_sub(mp.saturating_mul(153).saturating_add(2).checked_div(5).unwrap_or(0)).saturating_add(1);
    let m = if mp < 10 { mp.saturating_add(3) } else { mp.saturating_sub(9) };
    let final_y = if m <= 2 { y.saturating_add(1) } else { y };
    (final_y, m, d)
}

fn require_int(v: Value, field: &str, fn_name: &str, span: SourceSpan) -> Result<i64, Diagnostic> {
    match v {
        Value::Int(n) => Ok(n),
        _ => Err(e505(format!("ค่า \"{}\" ของฟังก์ชัน \"{}\" ต้องเป็นจำนวนเต็ม", field, fn_name), span)),
    }
}

fn validate_be_year(be_year: i64, fn_name: &str, span: SourceSpan) -> Result<i64, Diagnostic> {
    let ce = be_year.saturating_sub(BE_OFFSET);
    if !(1..=9999).contains(&ce) {
        return Err(e505(format!("ปี พ.ศ. {} ใน \"{}\" อยู่นอกช่วง 544–10542", be_year, fn_name), span));
    }
    Ok(ce)
}

fn make_date_dict(vm: &mut Vm, ce: i64, m: i64, d: i64, span: SourceSpan) -> Result<Value, Diagnostic> {
    let iso = format!("{:04}-{:02}-{:02}", ce, m, d);
    let v_kind = vm.alloc_str(String::from("วันที่"), span)?;
    let v_iso = vm.alloc_str(iso, span)?;
    let mut dict = vm.heap.new_dict();
    dict.insert(DictKey::from_str_nfc("ชนิด"), v_kind);
    dict.insert(DictKey::from_str_nfc("ปี_พศ"), Value::Int(ce.saturating_add(BE_OFFSET)));
    dict.insert(DictKey::from_str_nfc("ปี_คศ"), Value::Int(ce));
    dict.insert(DictKey::from_str_nfc("เดือน"), Value::Int(m));
    dict.insert(DictKey::from_str_nfc("วัน"), Value::Int(d));
    dict.insert(DictKey::from_str_nfc("iso"), v_iso);
    let oid = vm.heap.alloc(HeapObject::Dict(dict), span)?;
    Ok(Value::Obj(oid))
}

fn make_datetime_dict(
    vm: &mut Vm,
    ce: i64,
    m: i64,
    d: i64,
    hh: i64,
    mm: i64,
    ss: i64,
    span: SourceSpan,
) -> Result<Value, Diagnostic> {
    let iso = format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}+07:00", ce, m, d, hh, mm, ss);
    let v_kind = vm.alloc_str(String::from("วันเวลา"), span)?;
    let v_tz = vm.alloc_str(String::from("+07:00"), span)?;
    let v_iso = vm.alloc_str(iso, span)?;
    let mut dict = vm.heap.new_dict();
    dict.insert(DictKey::from_str_nfc("ชนิด"), v_kind);
    dict.insert(DictKey::from_str_nfc("ปี_พศ"), Value::Int(ce.saturating_add(BE_OFFSET)));
    dict.insert(DictKey::from_str_nfc("ปี_คศ"), Value::Int(ce));
    dict.insert(DictKey::from_str_nfc("เดือน"), Value::Int(m));
    dict.insert(DictKey::from_str_nfc("วัน"), Value::Int(d));
    dict.insert(DictKey::from_str_nfc("ชั่วโมง"), Value::Int(hh));
    dict.insert(DictKey::from_str_nfc("นาที"), Value::Int(mm));
    dict.insert(DictKey::from_str_nfc("วินาที"), Value::Int(ss));
    dict.insert(DictKey::from_str_nfc("เขตเวลา"), v_tz);
    dict.insert(DictKey::from_str_nfc("iso"), v_iso);
    let oid = vm.heap.alloc(HeapObject::Dict(dict), span)?;
    Ok(Value::Obj(oid))
}

pub fn create_date_module(vm: &mut Vm, span: SourceSpan) -> Result<ObjId, Diagnostic> {
    let mut exports = BTreeMap::new();
    exports.insert(String::from("เวลาไทยตอนนี้"), vm.register_builtin_fn_only("วันที่.เวลาไทยตอนนี้", fn_now_thai)?);
    exports.insert(String::from("ตรวจปีอธิกสุรทิน_พศ"), vm.register_builtin_fn_only("วันที่.ตรวจปีอธิกสุรทิน_พศ", fn_is_leap_be)?);
    exports.insert(String::from("สร้างวันที่_พศ"), vm.register_builtin_fn_only("วันที่.สร้างวันที่_พศ", fn_make_date)?);
    exports.insert(String::from("สร้างวันเวลา_พศ"), vm.register_builtin_fn_only("วันที่.สร้างวันเวลา_พศ", fn_make_datetime)?);
    exports.insert(String::from("จัดรูปแบบวันที่ไทย"), vm.register_builtin_fn_only("วันที่.จัดรูปแบบวันที่ไทย", fn_format_thai)?);
    exports.insert(String::from("อ่าน_ISO8601"), vm.register_builtin_fn_only("วันที่.อ่าน_ISO8601", fn_parse_iso)?);
    exports.insert(String::from("แปลงเป็น_ISO8601"), vm.register_builtin_fn_only("วันที่.แปลงเป็น_ISO8601", fn_to_iso)?);

    vm.heap.alloc(
        HeapObject::Module(ModuleObj {
            name: String::from(MODULE_NAME_DATE),
            exports,
            callable: None,
        }),
        span,
    )
}

fn unix_secs_to_thai_datetime(unix_secs: i64) -> (i64, i64, i64, i64, i64, i64) {
    let thai_secs = unix_secs.saturating_add(7 * 3600);
    let days = if thai_secs >= 0 {
        thai_secs.checked_div(86_400).unwrap_or(0)
    } else {
        thai_secs.saturating_sub(86_399).checked_div(86_400).unwrap_or(0)
    };
    let rem = thai_secs.saturating_sub(days.saturating_mul(86_400));
    let hh = rem.checked_div(3600).unwrap_or(0);
    let mm = rem.checked_rem(3600).unwrap_or(0).checked_div(60).unwrap_or(0);
    let ss = rem.checked_rem(60).unwrap_or(0);
    let (ce, m, d) = civil_from_days(days);
    (ce, m, d, hh, mm, ss)
}

fn fn_now_thai(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เวลาไทยตอนนี้", args, 0, 0, span)?;
    let ms = host.now_unix_millis();
    let secs = if ms == 0 {
        // Fallback fixed 2026-01-01T00:00:00+07:00 if host has no clock
        1_767_200_400
    } else {
        ms.checked_div(1000).unwrap_or(0)
    };
    let (ce, m, d, hh, mm, ss) = unix_secs_to_thai_datetime(secs);
    make_datetime_dict(vm, ce, m, d, hh, mm, ss, span)
}

fn fn_is_leap_be(_vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ตรวจปีอธิกสุรทิน_พศ", args, 1, 1, span)?;
    let be = require_int(args[0], "ปี_พศ", "ตรวจปีอธิกสุรทิน_พศ", span)?;
    let ce = validate_be_year(be, "ตรวจปีอธิกสุรทิน_พศ", span)?;
    Ok(Value::Bool(is_leap_ce(ce)))
}

fn fn_make_date(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("สร้างวันที่_พศ", args, 3, 3, span)?;
    let be = require_int(args[0], "ปี_พศ", "สร้างวันที่_พศ", span)?;
    let ce = validate_be_year(be, "สร้างวันที่_พศ", span)?;
    let m = require_int(args[1], "เดือน", "สร้างวันที่_พศ", span)?;
    let d = require_int(args[2], "วัน", "สร้างวันที่_พศ", span)?;
    if !(1..=12).contains(&m) || d < 1 || d > days_in_month(ce, m) {
        return Err(e505(format!("วันที่ พ.ศ. {}-{}-{} ไม่มีอยู่จริงในปฏิทิน", be, m, d), span));
    }
    make_date_dict(vm, ce, m, d, span)
}

fn fn_make_datetime(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("สร้างวันเวลา_พศ", args, 3, 6, span)?;
    let be = require_int(args[0], "ปี_พศ", "สร้างวันเวลา_พศ", span)?;
    let ce = validate_be_year(be, "สร้างวันเวลา_พศ", span)?;
    let m = require_int(args[1], "เดือน", "สร้างวันเวลา_พศ", span)?;
    let d = require_int(args[2], "วัน", "สร้างวันเวลา_พศ", span)?;
    let hh = if args.len() > 3 { require_int(args[3], "ชั่วโมง", "สร้างวันเวลา_พศ", span)? } else { 0 };
    let mm = if args.len() > 4 { require_int(args[4], "นาที", "สร้างวันเวลา_พศ", span)? } else { 0 };
    let ss = if args.len() > 5 { require_int(args[5], "วินาที", "สร้างวันเวลา_พศ", span)? } else { 0 };
    if !(1..=12).contains(&m) || d < 1 || d > days_in_month(ce, m) {
        return Err(e505(format!("วันที่ พ.ศ. {}-{}-{} ไม่มีอยู่จริง", be, m, d), span));
    }
    if !(0..=23).contains(&hh) || !(0..=59).contains(&mm) || !(0..=59).contains(&ss) {
        return Err(e505(format!("เวลา {:02}:{:02}:{:02} ไม่ถูกต้อง", hh, mm, ss), span));
    }
    make_datetime_dict(vm, ce, m, d, hh, mm, ss, span)
}

struct ParsedDateDict {
    is_datetime: bool,
    ce: i64,
    m: i64,
    d: i64,
    hh: i64,
    mm: i64,
    ss: i64,
}

fn extract_date_dict(vm: &Vm, val: Value, fn_name: &str, span: SourceSpan) -> Result<ParsedDateDict, Diagnostic> {
    let Value::Obj(id) = val else {
        return Err(e505(format!("ฟังก์ชัน \"{}\" ต้องรับพจนานุกรมวันที่/วันเวลา", fn_name), span));
    };
    let Some(HeapObject::Dict(dict)) = vm.heap.get(id) else {
        return Err(e505(format!("ฟังก์ชัน \"{}\" ต้องรับพจนานุกรมวันที่/วันเวลา", fn_name), span));
    };
    let kind_val = dict.get(&DictKey::from_str_nfc("ชนิด")).ok_or_else(|| e505(String::from("พจนานุกรมวันที่ขาดคีย์ \"ชนิด\""), span))?;
    let kind = match kind_val {
        Value::Obj(sid) => match vm.heap.get(sid) {
            Some(HeapObject::Str(s)) => tc_unicode::normalize_nfc(s.as_str()),
            _ => return Err(e505(String::from("คีย์ \"ชนิด\" ต้องเป็น \"วันที่\" หรือ \"วันเวลา\""), span)),
        },
        _ => return Err(e505(String::from("คีย์ \"ชนิด\" ต้องเป็น \"วันที่\" หรือ \"วันเวลา\""), span)),
    };
    if kind != "วันที่" && kind != "วันเวลา" {
        return Err(e505(format!("ไม่รู้จักชนิดวันเวลา \"{}\"", kind), span));
    }
    let get_i = |k: &str| -> Result<i64, Diagnostic> {
        let v = dict.get(&DictKey::from_str_nfc(k)).ok_or_else(|| e505(format!("ขาดคีย์ \"{}\"", k), span))?;
        require_int(v, k, fn_name, span)
    };
    let be = get_i("ปี_พศ")?;
    let ce = validate_be_year(be, fn_name, span)?;
    if let Some(ce_v) = dict.get(&DictKey::from_str_nfc("ปี_คศ")) {
        let decl_ce = require_int(ce_v, "ปี_คศ", fn_name, span)?;
        if decl_ce != ce {
            return Err(e505(format!("ปี พ.ศ. ({}) ไม่สอดคล้องกับปี ค.ศ. ({})", be, decl_ce), span));
        }
    }
    let m = get_i("เดือน")?;
    let d = get_i("วัน")?;
    if !(1..=12).contains(&m) || d < 1 || d > days_in_month(ce, m) {
        return Err(e505(format!("วันที่ พ.ศ. {}-{}-{} ไม่ถูกต้อง", be, m, d), span));
    }
    if kind == "วันที่" {
        Ok(ParsedDateDict { is_datetime: false, ce, m, d, hh: 0, mm: 0, ss: 0 })
    } else {
        let hh = get_i("ชั่วโมง")?;
        let mm = get_i("นาที")?;
        let ss = get_i("วินาที")?;
        if !(0..=23).contains(&hh) || !(0..=59).contains(&mm) || !(0..=59).contains(&ss) {
            return Err(e505(String::from("ชั่วโมง/นาที/วินาที อยู่นอกช่วงที่ถูกต้อง"), span));
        }
        Ok(ParsedDateDict { is_datetime: true, ce, m, d, hh, mm, ss })
    }
}

fn fn_format_thai(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("จัดรูปแบบวันที่ไทย", args, 1, 2, span)?;
    let opts = extract_options(vm, args, 1, "จัดรูปแบบวันที่ไทย", &["รูปแบบ", "เลขไทย", "แสดงเวลา"], span)?;
    let style = opt_str(vm, &opts, "รูปแบบ", Some("เต็ม"), false, "จัดรูปแบบวันที่ไทย", span)?.unwrap_or_else(|| String::from("เต็ม"));
    if !matches!(style.as_str(), "เต็ม" | "ย่อ" | "ตัวเลข") {
        return Err(e507(format!("ไม่รู้จักรูปแบบวันที่ \"{}\"", style), span));
    }
    let thai_digits = opt_bool(vm, &opts, "เลขไทย", false, "จัดรูปแบบวันที่ไทย", span)?;
    let pd = extract_date_dict(vm, args[0], "จัดรูปแบบวันที่ไทย", span)?;
    let show_time = opt_bool(vm, &opts, "แสดงเวลา", false, "จัดรูปแบบวันที่ไทย", span)?;
    let be = pd.ce.saturating_add(BE_OFFSET);

    let mut out = match style.as_str() {
        "เต็ม" => format!("{} {} {}", pd.d, THAI_MONTHS_FULL[pd.m as usize], be),
        "ย่อ" => format!("{} {} {}", pd.d, THAI_MONTHS_SHORT[pd.m as usize], be),
        _ => format!("{:02}/{:02}/{:04}", pd.d, pd.m, be),
    };
    if show_time && pd.is_datetime {
        out.push_str(&format!(" {:02}:{:02}:{:02}", pd.hh, pd.mm, pd.ss));
    }
    if thai_digits {
        out = translate_arabic_to_thai(&out);
    }
    vm.alloc_str(out, span)
}

fn fn_parse_iso(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("อ่าน_ISO8601", args, 1, 1, span)?;
    let raw = match args[0] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str().trim()),
            _ => return Err(e505(String::from("อ่าน_ISO8601 ต้องรับข้อความ"), span)),
        },
        _ => return Err(e505(String::from("อ่าน_ISO8601 ต้องรับข้อความ"), span)),
    };
    // Pure date YYYY-MM-DD
    if raw.len() == 10 && raw.as_bytes()[4] == b'-' && raw.as_bytes()[7] == b'-' {
        let ce: i64 = raw[0..4].parse().map_err(|_| e505(format!("รูปแบบ ISO 8601 ไม่ถูกต้อง: {}", raw), span))?;
        let m: i64 = raw[5..7].parse().map_err(|_| e505(format!("รูปแบบ ISO 8601 ไม่ถูกต้อง: {}", raw), span))?;
        let d: i64 = raw[8..10].parse().map_err(|_| e505(format!("รูปแบบ ISO 8601 ไม่ถูกต้อง: {}", raw), span))?;
        if !(1..=9999).contains(&ce) || !(1..=12).contains(&m) || d < 1 || d > days_in_month(ce, m) {
            return Err(e505(format!("วันที่ ISO 8601 ไม่ถูกต้อง: {}", raw), span));
        }
        return make_date_dict(vm, ce, m, d, span);
    }

    // Datetime MUST include explicit timezone (`Z` or `+HH:MM` / `-HH:MM`, reject naive -> E505)
    let t_pos = raw.find(['T', 't', ' ']).ok_or_else(|| e505(format!("รูปแบบ ISO 8601 ไม่ถูกต้อง: {}", raw), span))?;
    let date_part = &raw[..t_pos];
    let rest = &raw[t_pos.saturating_add(1)..];
    if date_part.len() != 10 || date_part.as_bytes()[4] != b'-' || date_part.as_bytes()[7] != b'-' {
        return Err(e505(format!("ส่วนวันที่ ISO 8601 ไม่ถูกต้อง: {}", raw), span));
    }
    let ce: i64 = date_part[0..4].parse().map_err(|_| e505(format!("ปีไม่ถูกต้อง: {}", raw), span))?;
    let m: i64 = date_part[5..7].parse().map_err(|_| e505(format!("เดือนไม่ถูกต้อง: {}", raw), span))?;
    let d: i64 = date_part[8..10].parse().map_err(|_| e505(format!("วันไม่ถูกต้อง: {}", raw), span))?;
    if !(1..=9999).contains(&ce) || !(1..=12).contains(&m) || d < 1 || d > days_in_month(ce, m) {
        return Err(e505(format!("วันที่ไม่ถูกต้อง: {}", raw), span));
    }

    let (time_part, tz_offset_secs): (&str, i64) = if let Some(tp) = rest.strip_suffix(['Z', 'z']) {
        (tp, 0)
    } else if rest.len() >= 6 {
        let tz_start = rest.len().saturating_sub(6);
        let tz = &rest[tz_start..];
        let sign = match tz.as_bytes()[0] {
            b'+' => 1i64,
            b'-' => -1i64,
            _ => return Err(e505(format!("ไม่อนุญาตวันเวลา ISO 8601 แบบไม่มีเขตเวลา (naive): {}", raw), span)),
        };
        if tz.as_bytes()[3] != b':' {
            return Err(e505(format!("รูปแบบเขตเวลา ISO 8601 ไม่ถูกต้อง: {}", raw), span));
        }
        let tzh: i64 = tz[1..3].parse().map_err(|_| e505(format!("เขตเวลาไม่ถูกต้อง: {}", raw), span))?;
        let tzm: i64 = tz[4..6].parse().map_err(|_| e505(format!("เขตเวลาไม่ถูกต้อง: {}", raw), span))?;
        if !(0..=23).contains(&tzh) || !(0..=59).contains(&tzm) {
            return Err(e505(format!("เขตเวลาอยู่นอกช่วง: {}", raw), span));
        }
        (&rest[..tz_start], sign.saturating_mul(tzh.saturating_mul(3600).saturating_add(tzm.saturating_mul(60))))
    } else {
        return Err(e505(format!("ไม่อนุญาตวันเวลา ISO 8601 แบบไม่มีเขตเวลา (naive): {}", raw), span));
    };

    // Strip optional fractional seconds (.123456)
    let time_core = time_part.split('.').next().unwrap_or(time_part);
    if time_core.len() != 8 || time_core.as_bytes()[2] != b':' || time_core.as_bytes()[5] != b':' {
        return Err(e505(format!("รูปแบบเวลา ISO 8601 ไม่ถูกต้อง: {}", raw), span));
    }
    let hh: i64 = time_core[0..2].parse().map_err(|_| e505(format!("ชั่วโมงไม่ถูกต้อง: {}", raw), span))?;
    let mm: i64 = time_core[3..5].parse().map_err(|_| e505(format!("นาทีไม่ถูกต้อง: {}", raw), span))?;
    let ss: i64 = time_core[6..8].parse().map_err(|_| e505(format!("วินาทีไม่ถูกต้อง: {}", raw), span))?;
    if !(0..=23).contains(&hh) || !(0..=59).contains(&mm) || !(0..=59).contains(&ss) {
        return Err(e505(format!("เวลาอยู่นอกช่วง: {}", raw), span));
    }

    // Convert to UTC unix seconds, then to Asia/Bangkok (+07:00)
    let days = days_from_civil(ce, m, d);
    let local_secs = days.saturating_mul(86_400)
        .saturating_add(hh.saturating_mul(3600))
        .saturating_add(mm.saturating_mul(60))
        .saturating_add(ss);
    let utc_secs = local_secs.saturating_sub(tz_offset_secs);
    let (tce, tm, td, thh, tmm, tss) = unix_secs_to_thai_datetime(utc_secs);
    if !(1..=9999).contains(&tce) {
        return Err(e505(String::from("แปลงวันเวลาเข้าเขตเวลาไทยแล้วปีอยู่นอกช่วง ค.ศ. 1–9999"), span));
    }
    make_datetime_dict(vm, tce, tm, td, thh, tmm, tss, span)
}

fn fn_to_iso(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("แปลงเป็น_ISO8601", args, 1, 1, span)?;
    let pd = extract_date_dict(vm, args[0], "แปลงเป็น_ISO8601", span)?;
    let iso = if pd.is_datetime {
        format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}+07:00", pd.ce, pd.m, pd.d, pd.hh, pd.mm, pd.ss)
    } else {
        format!("{:04}-{:02}-{:02}", pd.ce, pd.m, pd.d)
    };
    vm.alloc_str(iso, span)
}
