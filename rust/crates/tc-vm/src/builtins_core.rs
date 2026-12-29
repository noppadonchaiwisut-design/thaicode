//! Core 16 built-in ThaiCode functions (`แสดง`, `ข้อความ`, `ชนิด`, `ตรวจชนิด`,
//! `ตัวเลข`, `ขนาด`, `เพิ่มท้าย`, `ดึงท้าย`, `ตัดช่วง`, `ค่าสัมบูรณ์`, `รากที่สอง`,
//! `ปัดลง`, `เวลา`, `มีคีย์`, `รายการคีย์`, `ลบคีย์`) matching `v1.2.0` 1:1.

use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::host::HostEnv;
use tc_core::value::Value;
use tc_core::SourceSpan;

use crate::bigint::SignedBigInt;
use crate::dict::DictKey;
use crate::heap::HeapObject;
use crate::string::ThaiString;
use crate::vm::Vm;

pub const VALID_TYPE_NAMES: [&str; 10] = [
    "ว่าง",
    "ตรรกะ",
    "ตัวเลข",
    "ข้อความ",
    "รายการ",
    "พจนานุกรม",
    "ฟังก์ชัน",
    "โมดูล",
    "ไบต์",
    "ทรัพยากร",
];

fn err_arity(name: &str, expected: usize, actual: usize, span: SourceSpan) -> Diagnostic {
    Diagnostic::new(
        "E304",
        "runtime",
        format!("ฟังก์ชัน \"{}\" ต้องการ {} ค่า แต่ได้รับ {} ค่า", name, expected, actual),
        format!("ส่งค่าให้ครบ {} ค่า", expected),
    )
    .with_span(None, span)
}

fn err_type(msg: String, span: SourceSpan) -> Diagnostic {
    Diagnostic::new("E302", "runtime", msg, "ตรวจสอบชนิดข้อมูลของอาร์กิวเมนต์ให้ถูกต้อง").with_span(None, span)
}

pub fn register_core_16_builtins(vm: &mut Vm) {
    vm.register_builtin("แสดง", builtin_show);
    vm.register_builtin("ข้อความ", builtin_to_str);
    vm.register_builtin("ชนิด", builtin_type_of);
    vm.register_builtin("ตรวจชนิด", builtin_assert_type);
    vm.register_builtin("ตัวเลข", builtin_to_number);
    vm.register_builtin("ขนาด", builtin_len);
    vm.register_builtin("เพิ่มท้าย", builtin_push);
    vm.register_builtin("ดึงท้าย", builtin_pop);
    vm.register_builtin("ตัดช่วง", builtin_slice);
    vm.register_builtin("ค่าสัมบูรณ์", builtin_abs);
    vm.register_builtin("รากที่สอง", builtin_sqrt);
    vm.register_builtin("ปัดลง", builtin_floor);
    vm.register_builtin("เวลา", builtin_clock);
    vm.register_builtin("มีคีย์", builtin_has_key);
    vm.register_builtin("รายการคีย์", builtin_keys);
    vm.register_builtin("ลบคีย์", builtin_del_key);
}

fn builtin_show(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    let mut parts = Vec::with_capacity(args.len());
    for &a in args {
        parts.push(vm.heap.format_value(a, false, span)?);
    }
    let mut line = parts.join(" ");
    line.push('\n');
    let next_chars = vm.output_chars.saturating_add(line.chars().count());
    if next_chars > vm.limits.max_output_chars.get() {
        return Err(Diagnostic::new(
            "E302",
            "runtime",
            "ปริมาณข้อความส่งออก (stdout) เกินขีดจำกัดสูงสุด",
            "ลดปริมาณการพิมพ์ในลูป",
        )
        .with_span(None, span));
    }
    vm.output_chars = next_chars;
    host.write_stdout(&line)?;
    Ok(Value::Null)
}

fn builtin_to_str(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(err_arity("ข้อความ", 1, args.len(), span));
    }
    let s = vm.heap.format_value(args[0], false, span)?;
    vm.alloc_str(s, span)
}

fn builtin_type_of(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(err_arity("ชนิด", 1, args.len(), span));
    }
    let name = vm.heap.type_name_th(args[0]);
    vm.alloc_str(String::from(name), span)
}

fn builtin_assert_type(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 2 {
        return Err(err_arity("ตรวจชนิด", 2, args.len(), span));
    }
    let expected = match args[1] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str()),
            _ => return Err(err_type(String::from("อาร์กิวเมนต์ที่ 2 ของ ตรวจชนิด ต้องเป็นข้อความชื่อชนิด"), span)),
        },
        _ => return Err(err_type(String::from("อาร์กิวเมนต์ที่ 2 ของ ตรวจชนิด ต้องเป็นข้อความชื่อชนิด"), span)),
    };
    if expected != "ใดๆ" && !VALID_TYPE_NAMES.contains(&expected.as_str()) {
        return Err(err_type(format!("ไม่รู้จักชื่อชนิด \"{}\" ใน ตรวจชนิด", expected), span));
    }
    let actual = vm.heap.type_name_th(args[0]);
    if expected != "ใดๆ" && actual != expected {
        return Err(err_type(
            format!("ตรวจชนิดไม่ผ่าน: คาดหวัง \"{}\" แต่ได้รับ \"{}\"", expected, actual),
            span,
        ));
    }
    Ok(args[0])
}

fn builtin_to_number(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(err_arity("ตัวเลข", 1, args.len(), span));
    }
    match args[0] {
        Value::Int(n) => Ok(Value::Int(n)),
        Value::Float(f) => Value::from_finite_float(f)
            .ok_or_else(|| err_type(String::from("ค่าตัวเลขไม่จำกัด (NaN/Infinity)"), span)),
        Value::Obj(id) => match vm.heap.get(id).cloned() {
            Some(HeapObject::BigInt(_)) => Ok(args[0]),
            Some(HeapObject::Str(s)) => {
                let trimmed = s.as_str().trim();
                if trimmed.is_empty() {
                    return Err(err_type(String::from("ไม่สามารถแปลงข้อความว่างเป็นตัวเลขได้"), span));
                }
                if trimmed.contains('.') || trimmed.contains('e') || trimmed.contains('E') {
                    let v: f64 = trimmed.parse().map_err(|_| {
                        err_type(format!("ไม่สามารถแปลง \"{}\" เป็นตัวเลขได้", trimmed), span)
                    })?;
                    Value::from_finite_float(v)
                        .ok_or_else(|| err_type(format!("ค่า \"{}\" เกินขอบเขตตัวเลขจำกัด", trimmed), span))
                } else {
                    let digits_part = trimmed.strip_prefix(['+', '-']).unwrap_or(trimmed);
                    if digits_part.is_empty() || !digits_part.bytes().all(|b| b.is_ascii_digit()) {
                        return Err(err_type(format!("ไม่สามารถแปลง \"{}\" เป็นตัวเลขได้", trimmed), span));
                    }
                    if digits_part.len() > vm.limits.max_int_literal_digits.get() {
                        return Err(err_type(String::from("ตัวเลขเกิน 4,300 หลัก"), span));
                    }
                    if let Ok(i) = trimmed.parse::<i64>() {
                        Ok(Value::Int(i))
                    } else {
                        let bi = SignedBigInt::from_decimal_str(trimmed, vm.limits.max_int_bits.get())
                            .ok_or_else(|| err_type(String::from("จำนวนเต็มเกินขอบเขตสูงสุด"), span))?;
                        let oid = vm.heap.alloc(HeapObject::BigInt(bi), span)?;
                        Ok(Value::Obj(oid))
                    }
                }
            }
            _ => Err(err_type(
                format!("ไม่สามารถแปลงชนิด \"{}\" เป็นตัวเลขได้", vm.heap.type_name_th(args[0])),
                span,
            )),
        },
        _ => Err(err_type(
            format!("ไม่สามารถแปลงชนิด \"{}\" เป็นตัวเลขได้", vm.heap.type_name_th(args[0])),
            span,
        )),
    }
}

fn builtin_len(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(err_arity("ขนาด", 1, args.len(), span));
    }
    if let Value::Obj(id) = args[0] {
        let len = match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => s.len_chars(),
            Some(HeapObject::Bytes(b)) => b.len(),
            Some(HeapObject::List(v)) => v.len(),
            Some(HeapObject::Dict(d)) => d.len(),
            _ => {
                return Err(err_type(
                    format!("ไม่สามารถหาขนาดของชนิด \"{}\" ได้", vm.heap.type_name_th(args[0])),
                    span,
                ));
            }
        };
        return Ok(Value::Int(len as i64));
    }
    Err(err_type(
        format!("ไม่สามารถหาขนาดของชนิด \"{}\" ได้", vm.heap.type_name_th(args[0])),
        span,
    ))
}

fn builtin_push(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 2 {
        return Err(err_arity("เพิ่มท้าย", 2, args.len(), span));
    }
    let Value::Obj(id) = args[0] else {
        return Err(err_type(String::from("เพิ่มท้าย ต้องรับรายการเป็นอาร์กิวเมนต์แรก"), span));
    };
    let cap = vm.limits.max_collection_size.get();
    let Some(HeapObject::List(items)) = vm.heap.get_mut(id) else {
        return Err(err_type(String::from("เพิ่มท้าย ต้องรับรายการเป็นอาร์กิวเมนต์แรก"), span));
    };
    if items.len() >= cap {
        return Err(err_type(format!("ขนาดรายการเกินขีดจำกัดสูงสุด ({})", cap), span));
    }
    items.push(args[1]);
    Ok(Value::Int(items.len() as i64))
}

fn builtin_pop(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(err_arity("ดึงท้าย", 1, args.len(), span));
    }
    let Value::Obj(id) = args[0] else {
        return Err(err_type(String::from("ดึงท้าย ต้องรับรายการเป็นอาร์กิวเมนต์"), span));
    };
    let Some(HeapObject::List(items)) = vm.heap.get_mut(id) else {
        return Err(err_type(String::from("ดึงท้าย ต้องรับรายการเป็นอาร์กิวเมนต์"), span));
    };
    items.pop().ok_or_else(|| {
        Diagnostic::new("E305", "runtime", "ไม่สามารถดึงท้ายจากรายการว่างได้", "ตรวจสอบ ขนาด(รายการ) > 0 ก่อนเรียก ดึงท้าย")
            .with_span(None, span)
    })
}

fn builtin_slice(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 3 {
        return Err(err_arity("ตัดช่วง", 3, args.len(), span));
    }
    let start = match args[1] {
        Value::Int(n) => n,
        _ => return Err(err_type(String::from("ดัชนีเริ่มของ ตัดช่วง ต้องเป็นจำนวนเต็ม"), span)),
    };
    let end = match args[2] {
        Value::Null => None,
        Value::Int(n) => Some(n),
        _ => return Err(err_type(String::from("ดัชนีจบของ ตัดช่วง ต้องเป็นจำนวนเต็มหรือ ว่าง"), span)),
    };
    let Value::Obj(id) = args[0] else {
        return Err(err_type(String::from("ตัดช่วง ใช้ได้เฉพาะ ข้อความ รายการ หรือ ไบต์"), span));
    };
    match vm.heap.get(id).cloned() {
        Some(HeapObject::Str(s)) => {
            let sliced = s.slice_chars(start, end);
            vm.alloc_str(sliced, span)
        }
        Some(HeapObject::List(items)) => {
            let len = items.len() as i64;
            let clamp = |i: i64| -> usize {
                let adj = if i < 0 { len.saturating_add(i) } else { i };
                adj.clamp(0, len) as usize
            };
            let s = clamp(start);
            let e = end.map(clamp).unwrap_or(items.len());
            let sub = if s >= e { Vec::new() } else { items[s..e].to_vec() };
            let oid = vm.heap.alloc(HeapObject::List(sub), span)?;
            Ok(Value::Obj(oid))
        }
        Some(HeapObject::Bytes(bytes)) => {
            let len = bytes.len() as i64;
            let clamp = |i: i64| -> usize {
                let adj = if i < 0 { len.saturating_add(i) } else { i };
                adj.clamp(0, len) as usize
            };
            let s = clamp(start);
            let e = end.map(clamp).unwrap_or(bytes.len());
            let sub = if s >= e { Vec::new() } else { bytes[s..e].to_vec() };
            let oid = vm.heap.alloc(HeapObject::Bytes(sub), span)?;
            Ok(Value::Obj(oid))
        }
        _ => Err(err_type(String::from("ตัดช่วง ใช้ได้เฉพาะ ข้อความ รายการ หรือ ไบต์"), span)),
    }
}

fn builtin_abs(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(err_arity("ค่าสัมบูรณ์", 1, args.len(), span));
    }
    match args[0] {
        Value::Int(n) => match n.checked_abs() {
            Some(v) => Ok(Value::Int(v)),
            None => {
                let bi = SignedBigInt::from_i64(n).abs_val();
                let oid = vm.heap.alloc(HeapObject::BigInt(bi), span)?;
                Ok(Value::Obj(oid))
            }
        },
        Value::Float(f) => Value::from_finite_float(f.abs())
            .ok_or_else(|| err_type(String::from("ผลลัพธ์ไม่จำกัด"), span)),
        Value::Obj(id) => match vm.heap.get(id).cloned() {
            Some(HeapObject::BigInt(bi)) => {
                let oid = vm.heap.alloc(HeapObject::BigInt(bi.abs_val()), span)?;
                Ok(Value::Obj(oid))
            }
            _ => Err(err_type(String::from("ค่าสัมบูรณ์ ต้องรับค่าชนิด ตัวเลข"), span)),
        },
        _ => Err(err_type(String::from("ค่าสัมบูรณ์ ต้องรับค่าชนิด ตัวเลข"), span)),
    }
}

fn builtin_sqrt(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(err_arity("รากที่สอง", 1, args.len(), span));
    }
    let f = match args[0] {
        Value::Int(n) => n as f64,
        Value::Float(v) => v,
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::BigInt(bi)) => bi.to_f64(),
            _ => return Err(err_type(String::from("รากที่สอง ต้องรับค่าชนิด ตัวเลข"), span)),
        },
        _ => return Err(err_type(String::from("รากที่สอง ต้องรับค่าชนิด ตัวเลข"), span)),
    };
    if f < 0.0 || !f.is_finite() {
        return Err(err_type(String::from("รากที่สอง ต้องรับตัวเลขที่ไม่ติดลบ (>= 0)"), span));
    }
    // Pure no_std Newton-Raphson sqrt accurate to 53-bit IEEE 754 f64
    let r = sqrt_f64_no_std(f);
    Value::from_finite_float(r).ok_or_else(|| err_type(String::from("ผลลัพธ์รากที่สองไม่จำกัด"), span))
}

fn sqrt_f64_no_std(x: f64) -> f64 {
    if x == 0.0 {
        return 0.0;
    }
    // Initial bit-level approximation (accurate to ~4 bits), then 8 Newton steps -> exact f64
    let bits = x.to_bits();
    let approx_bits = (bits >> 1).saturating_add(0x1FF8_0000_0000_0000);
    let mut g = f64::from_bits(approx_bits);
    for _ in 0..8 {
        if g == 0.0 {
            break;
        }
        g = 0.5 * (g + x / g);
    }
    // Round-trip refine exact integer squares (e.g. sqrt(9) == 3.0)
    let rounded = (g + 0.5) as u64;
    if (rounded as f64) * (rounded as f64) == x {
        return rounded as f64;
    }
    g
}

fn builtin_floor(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(err_arity("ปัดลง", 1, args.len(), span));
    }
    match args[0] {
        Value::Int(n) => Ok(Value::Int(n)),
        Value::Float(f) => {
            if !f.is_finite() {
                return Err(err_type(String::from("ปัดลง ไม่รองรับ NaN/Infinity"), span));
            }
            let trunc = f as i64;
            let res = if f < (trunc as f64) {
                trunc.saturating_sub(1)
            } else {
                trunc
            };
            Ok(Value::Int(res))
        }
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::BigInt(_)) => Ok(args[0]),
            _ => Err(err_type(String::from("ปัดลง ต้องรับค่าชนิด ตัวเลข"), span)),
        },
        _ => Err(err_type(String::from("ปัดลง ต้องรับค่าชนิด ตัวเลข"), span)),
    }
}

fn builtin_clock(_vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if !args.is_empty() {
        return Err(err_arity("เวลา", 0, args.len(), span));
    }
    let secs = host.monotonic_seconds();
    Value::from_finite_float(secs).ok_or_else(|| err_type(String::from("ค่าเวลาไม่จำกัด"), span))
}

fn builtin_has_key(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 2 {
        return Err(err_arity("มีคีย์", 2, args.len(), span));
    }
    let key = vm.heap.to_dict_key(args[1], span)?;
    let Value::Obj(id) = args[0] else {
        return Err(err_type(String::from("มีคีย์ ต้องรับพจนานุกรมเป็นอาร์กิวเมนต์แรก"), span));
    };
    let Some(HeapObject::Dict(d)) = vm.heap.get(id) else {
        return Err(err_type(String::from("มีคีย์ ต้องรับพจนานุกรมเป็นอาร์กิวเมนต์แรก"), span));
    };
    Ok(Value::Bool(d.contains_key(&key)))
}

fn builtin_keys(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(err_arity("รายการคีย์", 1, args.len(), span));
    }
    let Value::Obj(id) = args[0] else {
        return Err(err_type(String::from("รายการคีย์ ต้องรับพจนานุกรมเป็นอาร์กิวเมนต์"), span));
    };
    let keys: Vec<DictKey> = match vm.heap.get(id) {
        Some(HeapObject::Dict(d)) => d.iter_live().map(|e| e.key.clone()).collect(),
        _ => return Err(err_type(String::from("รายการคีย์ ต้องรับพจนานุกรมเป็นอาร์กิวเมนต์"), span)),
    };
    let mut vals = Vec::with_capacity(keys.len());
    for k in keys {
        vals.push(dict_key_to_value(vm, k, span)?);
    }
    let oid = vm.heap.alloc(HeapObject::List(vals), span)?;
    Ok(Value::Obj(oid))
}

fn builtin_del_key(vm: &mut Vm, _host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 2 {
        return Err(err_arity("ลบคีย์", 2, args.len(), span));
    }
    let key = vm.heap.to_dict_key(args[1], span)?;
    let Value::Obj(id) = args[0] else {
        return Err(err_type(String::from("ลบคีย์ ต้องรับพจนานุกรมเป็นอาร์กิวเมนต์แรก"), span));
    };
    let removed = match vm.heap.get_mut(id) {
        Some(HeapObject::Dict(d)) => d.remove(&key),
        _ => return Err(err_type(String::from("ลบคีย์ ต้องรับพจนานุกรมเป็นอาร์กิวเมนต์แรก"), span)),
    };
    removed.ok_or_else(|| {
        let repr = vm.heap.format_value(args[1], true, span).unwrap_or_default();
        Diagnostic::new(
            "E306",
            "runtime",
            format!("ไม่พบคีย์ {} ในพจนานุกรม", repr),
            "ตรวจสอบว่ามีคีย์นี้อยู่ก่อนด้วยฟังก์ชัน มีคีย์(พจนานุกรม, คีย์)",
        )
        .with_span(None, span)
    })
}

pub fn dict_key_to_value(vm: &mut Vm, k: DictKey, span: SourceSpan) -> Result<Value, Diagnostic> {
    match k {
        DictKey::Null => Ok(Value::Null),
        DictKey::Bool(b) => Ok(Value::Bool(b)),
        DictKey::Int(n) => Ok(Value::Int(n)),
        DictKey::BigInt(bi) => {
            let oid = vm.heap.alloc(HeapObject::BigInt(bi), span)?;
            Ok(Value::Obj(oid))
        }
        DictKey::FloatBits(bits) => Ok(Value::Float(f64::from_bits(bits))),
        DictKey::Str(s) => {
            let oid = vm.heap.alloc(HeapObject::Str(ThaiString::new(s)), span)?;
            Ok(Value::Obj(oid))
        }
        DictKey::Bytes(b) => {
            let oid = vm.heap.alloc(HeapObject::Bytes(b), span)?;
            Ok(Value::Obj(oid))
        }
    }
}
