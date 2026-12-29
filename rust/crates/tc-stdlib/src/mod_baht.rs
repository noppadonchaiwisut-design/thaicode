//! Built-in module `มาตรฐาน/เงินบาท` (9 functions backed by `tc-decimal` Base-10^9 `prec=28`).

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::host::HostEnv;
use tc_core::value::{ObjId, Value};
use tc_core::SourceSpan;
use tc_decimal::baht::{
    baht_round, baht_split, baht_vat, parse_baht_str, parse_rounding_mode,
    translate_arabic_to_thai, translate_thai_to_arabic, validate_and_clean_number_str,
};
use tc_decimal::{Decimal, DecimalContext};
use tc_vm::dict::DictKey;
use tc_vm::heap::{HeapObject, ModuleObj};
use tc_vm::Vm;

use crate::options::{check_arity_range, e507, extract_options, opt_bool, opt_str};

pub const MODULE_NAME_BAHT: &str = "มาตรฐาน/เงินบาท";

fn e506(reason: String, span: SourceSpan) -> Diagnostic {
    Diagnostic::new(
        "E506",
        "stdlib",
        format!("รูปแบบตัวเลขหรือเงินบาทไม่ถูกต้อง ({})", reason),
        "ส่งค่าเป็นจำนวนเต็มหรือข้อความตัวเลขอารบิก/เลขไทย ๐–๙ ที่ถูกต้องเท่านั้น (ห้ามใช้ float หรือตรรกะ)",
    )
    .with_span(None, span)
}

fn to_decimal(vm: &Vm, val: Value, allow_comma: bool, fn_name: &str, span: SourceSpan) -> Result<Decimal, Diagnostic> {
    match val {
        Value::Bool(_) => Err(e506(format!("ฟังก์ชัน \"{}\" ไม่อนุญาตค่าชนิด \"ตรรกะ\" (จริง/เท็จ)", fn_name), span)),
        Value::Float(_) => Err(e506(
            format!("ฟังก์ชัน \"{}\" ไม่อนุญาตตัวเลขทศนิยมแบบ float เพื่อป้องกันความคลาดเคลื่อนฐานสอง", fn_name),
            span,
        )),
        Value::Int(n) => Ok(Decimal::from_i64(n)),
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::BigInt(bi)) => {
                if bi.bit_length() > 512 {
                    return Err(e506(format!("จำนวนเต็มในฟังก์ชัน \"{}\" มีขนาดเกินขีดจำกัดสูงสุด", fn_name), span));
                }
                let s = bi.to_decimal_string(200).ok_or_else(|| e506(String::from("จำนวนเต็มเกินขีดจำกัด"), span))?;
                Decimal::parse_exact(&s).ok_or_else(|| e506(String::from("แปลงจำนวนเต็มไม่สำเร็จ"), span))
            }
            Some(HeapObject::Str(s)) => parse_baht_str(s.as_str(), allow_comma, fn_name, span),
            _ => Err(e506(
                format!("ฟังก์ชัน \"{}\" รับเฉพาะจำนวนเต็มหรือข้อความตัวเลข แต่ได้รับชนิด \"{}\"", fn_name, vm.heap.type_name_th(val)),
                span,
            )),
        },
        _ => Err(e506(
            format!("ฟังก์ชัน \"{}\" รับเฉพาะจำนวนเต็มหรือข้อความตัวเลข แต่ได้รับชนิด \"{}\"", fn_name, vm.heap.type_name_th(val)),
            span,
        )),
    }
}

pub fn create_baht_module(vm: &mut Vm, span: SourceSpan) -> Result<ObjId, Diagnostic> {
    let mut exports = BTreeMap::new();
    exports.insert(String::from("แปลงเลขอารบิก"), vm.register_builtin_fn_only("เงินบาท.แปลงเลขอารบิก", fn_to_arabic)?);
    exports.insert(String::from("แปลงเลขไทย"), vm.register_builtin_fn_only("เงินบาท.แปลงเลขไทย", fn_to_thai)?);
    exports.insert(String::from("แปลงตัวเลข"), vm.register_builtin_fn_only("เงินบาท.แปลงตัวเลข", fn_parse_number)?);
    exports.insert(String::from("เงินบาท"), vm.register_builtin_fn_only("เงินบาท.เงินบาท", fn_baht)?);
    exports.insert(String::from("บวก"), vm.register_builtin_fn_only("เงินบาท.บวก", fn_add)?);
    exports.insert(String::from("ลบ"), vm.register_builtin_fn_only("เงินบาท.ลบ", fn_sub)?);
    exports.insert(String::from("คูณ"), vm.register_builtin_fn_only("เงินบาท.คูณ", fn_mul)?);
    exports.insert(String::from("คำนวณภาษี_VAT"), vm.register_builtin_fn_only("เงินบาท.คำนวณภาษี_VAT", fn_vat)?);
    exports.insert(String::from("แบ่งเงินบาท"), vm.register_builtin_fn_only("เงินบาท.แบ่งเงินบาท", fn_split)?);

    vm.heap.alloc(
        HeapObject::Module(ModuleObj {
            name: String::from(MODULE_NAME_BAHT),
            exports,
            callable: None,
        }),
        span,
    )
}

fn fn_to_arabic(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("แปลงเลขอารบิก", args, 1, 1, span)?;
    let s = match args[0] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(st)) => String::from(st.as_str()),
            _ => return Err(e506(format!("ฟังก์ชัน \"แปลงเลขอารบิก\" ต้องรับชนิด \"ข้อความ\" แต่ได้รับ \"{}\"", vm.heap.type_name_th(args[0])), span)),
        },
        _ => return Err(e506(format!("ฟังก์ชัน \"แปลงเลขอารบิก\" ต้องรับชนิด \"ข้อความ\" แต่ได้รับ \"{}\"", vm.heap.type_name_th(args[0])), span)),
    };
    vm.alloc_str(translate_thai_to_arabic(&s), span)
}

fn fn_to_thai(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("แปลงเลขไทย", args, 1, 1, span)?;
    let s = match args[0] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(st)) => String::from(st.as_str()),
            _ => return Err(e506(format!("ฟังก์ชัน \"แปลงเลขไทย\" ต้องรับชนิด \"ข้อความ\" แต่ได้รับ \"{}\"", vm.heap.type_name_th(args[0])), span)),
        },
        _ => return Err(e506(format!("ฟังก์ชัน \"แปลงเลขไทย\" ต้องรับชนิด \"ข้อความ\" แต่ได้รับ \"{}\"", vm.heap.type_name_th(args[0])), span)),
    };
    vm.alloc_str(translate_arabic_to_thai(&s), span)
}

fn fn_parse_number(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("แปลงตัวเลข", args, 1, 2, span)?;
    let opts = extract_options(vm, args, 1, "แปลงตัวเลข", &["อนุญาตคอมมา", "ทศนิยมแม่นยำ"], span)?;
    let allow_comma = opt_bool(vm, &opts, "อนุญาตคอมมา", false, "แปลงตัวเลข", span)?;
    let exact_dec = opt_bool(vm, &opts, "ทศนิยมแม่นยำ", true, "แปลงตัวเลข", span)?;

    match args[0] {
        Value::Bool(_) => Err(e506(String::from("ฟังก์ชัน \"แปลงตัวเลข\" ไม่อนุญาตค่าชนิด \"ตรรกะ\""), span)),
        Value::Float(_) => Err(e506(String::from("ฟังก์ชัน \"แปลงตัวเลข\" ไม่อนุญาตค่าชนิด float"), span)),
        Value::Int(n) => Ok(Value::Int(n)),
        Value::Obj(id) => match vm.heap.get(id).cloned() {
            Some(HeapObject::BigInt(_)) => Ok(args[0]),
            Some(HeapObject::Str(st)) => {
                let (clean, has_dot) = validate_and_clean_number_str(st.as_str(), allow_comma, "แปลงตัวเลข", span)?;
                if !has_dot {
                    if let Ok(i) = clean.parse::<i64>() {
                        return Ok(Value::Int(i));
                    }
                    let bi = tc_vm::bigint::SignedBigInt::from_decimal_str(&clean, vm.limits.max_int_bits.get())
                        .ok_or_else(|| e506(String::from("จำนวนเต็มเกินขีดจำกัด"), span))?;
                    return vm.alloc_bigint_or_int(bi, span);
                }
                if exact_dec {
                    let d = Decimal::parse_exact(&clean).ok_or_else(|| e506(String::from("แปลงทศนิยมไม่สำเร็จ"), span))?;
                    return vm.alloc_str(d.to_fixed_baht_string(), span);
                }
                let f: f64 = clean.parse().map_err(|_| e506(String::from("แปลง float ไม่สำเร็จ"), span))?;
                Value::from_finite_float(f).ok_or_else(|| e506(String::from("ค่าเกินขอบเขต finite"), span))
            }
            _ => Err(e506(format!("ฟังก์ชัน \"แปลงตัวเลข\" รับเฉพาะข้อความหรือจำนวนเต็ม แต่ได้รับ \"{}\"", vm.heap.type_name_th(args[0])), span)),
        },
        _ => Err(e506(format!("ฟังก์ชัน \"แปลงตัวเลข\" รับเฉพาะข้อความหรือจำนวนเต็ม แต่ได้รับ \"{}\"", vm.heap.type_name_th(args[0])), span)),
    }
}

fn fn_baht(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เงินบาท", args, 1, 2, span)?;
    let opts = extract_options(vm, args, 1, "เงินบาท", &["ปัดสตางค์", "โหมด", "อนุญาตคอมมา"], span)?;
    let round_satang = opt_bool(vm, &opts, "ปัดสตางค์", true, "เงินบาท", span)?;
    let mode_str = opt_str(vm, &opts, "โหมด", Some("HALF_UP"), false, "เงินบาท", span)?.unwrap_or_else(|| String::from("HALF_UP"));
    let mode = parse_rounding_mode(&mode_str, "เงินบาท", span)?;
    let allow_comma = opt_bool(vm, &opts, "อนุญาตคอมมา", false, "เงินบาท", span)?;
    let d = to_decimal(vm, args[0], allow_comma, "เงินบาท", span)?;
    let out = baht_round(&d, round_satang, mode, span)?;
    vm.alloc_str(out, span)
}

fn fn_arith_common(vm: &mut Vm, args: &[Value], op_name: &str, op: u8, span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range(op_name, args, 2, 3, span)?;
    let opts = extract_options(vm, args, 2, op_name, &["ปัดสตางค์", "โหมด"], span)?;
    let round_satang = opt_bool(vm, &opts, "ปัดสตางค์", true, op_name, span)?;
    let mode_str = opt_str(vm, &opts, "โหมด", Some("HALF_UP"), false, op_name, span)?.unwrap_or_else(|| String::from("HALF_UP"));
    let mode = parse_rounding_mode(&mode_str, op_name, span)?;
    let a = to_decimal(vm, args[0], false, op_name, span)?;
    let b = to_decimal(vm, args[1], false, op_name, span)?;
    let mut ctx = DecimalContext::baht_default();
    ctx.rounding = mode;
    let res = match op {
        0 => a.add(&b, &mut ctx),
        1 => a.sub(&b, &mut ctx),
        _ => a.mul(&b, &mut ctx),
    };
    if ctx.flags.invalid_operation || !res.is_finite() {
        return Err(e507(format!("เกิดข้อผิดพลาดระหว่างการคำนวณในฟังก์ชัน \"{}\"", op_name), span));
    }
    let out = baht_round(&res, round_satang, mode, span)?;
    vm.alloc_str(out, span)
}

fn fn_add(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    fn_arith_common(vm, args, "บวก", 0, span)
}
fn fn_sub(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    fn_arith_common(vm, args, "ลบ", 1, span)
}
fn fn_mul(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    fn_arith_common(vm, args, "คูณ", 2, span)
}

fn fn_vat(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("คำนวณภาษี_VAT", args, 1, 3, span)?;
    let (rate_val, opts) = if args.len() == 1 {
        (None, BTreeMap::new())
    } else if args.len() == 2 {
        let is_dict = matches!(args[1], Value::Obj(id) if matches!(vm.heap.get(id), Some(HeapObject::Dict(_))));
        if is_dict {
            (None, extract_options(vm, args, 1, "คำนวณภาษี_VAT", &["โหมด", "รวมภาษีแล้ว"], span)?)
        } else {
            (Some(args[1]), BTreeMap::new())
        }
    } else {
        (Some(args[1]), extract_options(vm, args, 2, "คำนวณภาษี_VAT", &["โหมด", "รวมภาษีแล้ว"], span)?)
    };

    let mode_str = opt_str(vm, &opts, "โหมด", Some("HALF_UP"), false, "คำนวณภาษี_VAT", span)?.unwrap_or_else(|| String::from("HALF_UP"));
    let mode = parse_rounding_mode(&mode_str, "คำนวณภาษี_VAT", span)?;
    let vat_included = opt_bool(vm, &opts, "รวมภาษีแล้ว", false, "คำนวณภาษี_VAT", span)?;
    let amount = to_decimal(vm, args[0], false, "คำนวณภาษี_VAT", span)?;
    let rate = match rate_val {
        Some(rv) => to_decimal(vm, rv, false, "คำนวณภาษี_VAT", span)?,
        None => Decimal::from_i64(7),
    };
    let (sub, vat, tot) = baht_vat(&amount, &rate, vat_included, mode, span)?;
    let v_sub = vm.alloc_str(sub, span)?;
    let v_vat = vm.alloc_str(vat, span)?;
    let v_tot = vm.alloc_str(tot, span)?;
    let mut dict = vm.heap.new_dict();
    dict.insert(DictKey::from_str_nfc("ยอดก่อนภาษี"), v_sub);
    dict.insert(DictKey::from_str_nfc("ภาษี"), v_vat);
    dict.insert(DictKey::from_str_nfc("ยอดรวม"), v_tot);
    let oid = vm.heap.alloc(HeapObject::Dict(dict), span)?;
    Ok(Value::Obj(oid))
}

fn fn_split(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("แบ่งเงินบาท", args, 2, 3, span)?;
    let opts = extract_options(vm, args, 2, "แบ่งเงินบาท", &["โหมด"], span)?;
    let mode_str = opt_str(vm, &opts, "โหมด", Some("HALF_UP"), false, "แบ่งเงินบาท", span)?.unwrap_or_else(|| String::from("HALF_UP"));
    let mode = parse_rounding_mode(&mode_str, "แบ่งเงินบาท", span)?;
    let amount = to_decimal(vm, args[0], false, "แบ่งเงินบาท", span)?;
    let parts = match args[1] {
        Value::Int(n) if n >= 1 => n as usize,
        _ => return Err(e507(String::from("จำนวนส่วนของฟังก์ชัน \"แบ่งเงินบาท\" ต้องเป็นจำนวนเต็มตั้งแต่ 1 ขึ้นไป"), span)),
    };
    let shares = baht_split(&amount, parts, mode, span)?;
    let mut vals = Vec::with_capacity(shares.len());
    for s in shares {
        vals.push(vm.alloc_str(s, span)?);
    }
    let oid = vm.heap.alloc(HeapObject::List(vals), span)?;
    Ok(Value::Obj(oid))
}
