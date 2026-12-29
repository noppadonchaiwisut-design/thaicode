//! Built-in module `มาตรฐาน/ไบต์` (11 functions: UTF-8, Hex, Base64/URL-safe, Builder & Stream Decoder).

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::host::HostEnv;
use tc_core::value::{ObjId, Value};
use tc_core::SourceSpan;
use tc_vm::dict::DictKey;
use tc_vm::heap::{HeapObject, ModuleObj};
use tc_vm::Vm;

use crate::options::{check_arity_range, extract_options, opt_bool};

pub const MODULE_NAME_BYTES: &str = "มาตรฐาน/ไบต์";
pub const MAX_BYTES_LEN: usize = 10_000_000;

fn e5xx(code: &str, reason: String, rkey: &str, span: SourceSpan) -> Diagnostic {
    Diagnostic::new(code, "stdlib", reason, "ตรวจสอบชนิด ขอบเขต และการเข้ารหัสข้อมูลไบต์")
        .with_span(None, span)
        .with_meta("bytes", rkey, false)
}

fn require_bytes(vm: &Vm, v: Value, fn_name: &str, span: SourceSpan) -> Result<Vec<u8>, Diagnostic> {
    if let Value::Obj(id) = v {
        if let Some(HeapObject::Bytes(b)) = vm.heap.get(id) {
            return Ok(b.clone());
        }
    }
    Err(e5xx("E512", format!("ฟังก์ชัน \"{}\" ต้องการชนิด \"ไบต์\" แต่ได้รับ \"{}\"", fn_name, vm.heap.type_name_th(v)), "expected_bytes", span))
}

fn require_str(vm: &Vm, v: Value, fn_name: &str, span: SourceSpan) -> Result<String, Diagnostic> {
    if let Value::Obj(id) = v {
        if let Some(HeapObject::Str(s)) = vm.heap.get(id) {
            return Ok(String::from(s.as_str()));
        }
    }
    Err(e5xx("E511", format!("ฟังก์ชัน \"{}\" ต้องการชนิด \"ข้อความ\" แต่ได้รับ \"{}\"", fn_name, vm.heap.type_name_th(v)), "expected_str", span))
}

fn list_to_bytes(vm: &Vm, v: Value, span: SourceSpan) -> Result<Vec<u8>, Diagnostic> {
    let Value::Obj(id) = v else {
        return Err(e5xx("E512", format!("ฟังก์ชัน \"จากรายการ\" ต้องการชนิด \"รายการ\" แต่ได้รับ \"{}\"", vm.heap.type_name_th(v)), "expected_list", span));
    };
    let Some(HeapObject::List(items)) = vm.heap.get(id) else {
        return Err(e5xx("E512", String::from("ฟังก์ชัน \"จากรายการ\" ต้องการชนิด \"รายการ\""), "expected_list", span));
    };
    if items.len() > MAX_BYTES_LEN {
        return Err(e5xx("E514", String::from("ขนาดข้อมูลไบต์เกินขีดจำกัดสูงสุด"), "bytes_too_large", span));
    }
    let mut out = Vec::with_capacity(items.len());
    for &it in items {
        match it {
            Value::Int(n) if (0..=255).contains(&n) => out.push(n as u8),
            _ => return Err(e5xx("E512", String::from("สมาชิกของไบต์ต้องเป็นจำนวนเต็มในช่วง 0 ถึง 255 เท่านั้น (ห้ามใช้ตรรกะ)"), "byte_out_of_range", span)),
        }
    }
    Ok(out)
}

pub fn create_bytes_module(vm: &mut Vm, span: SourceSpan) -> Result<ObjId, Diagnostic> {
    let mut exports = BTreeMap::new();
    exports.insert(String::from("จากข้อความ"), vm.register_builtin_fn_only("ไบต์.จากข้อความ", fn_from_text)?);
    exports.insert(String::from("เป็นข้อความ"), vm.register_builtin_fn_only("ไบต์.เป็นข้อความ", fn_to_text)?);
    exports.insert(String::from("จากรายการ"), vm.register_builtin_fn_only("ไบต์.จากรายการ", fn_from_list)?);
    exports.insert(String::from("เป็นรายการ"), vm.register_builtin_fn_only("ไบต์.เป็นรายการ", fn_to_list)?);
    exports.insert(String::from("จากฐานสิบหก"), vm.register_builtin_fn_only("ไบต์.จากฐานสิบหก", fn_from_hex)?);
    exports.insert(String::from("เป็นฐานสิบหก"), vm.register_builtin_fn_only("ไบต์.เป็นฐานสิบหก", fn_to_hex)?);
    exports.insert(String::from("จากฐานหกสิบสี่"), vm.register_builtin_fn_only("ไบต์.จากฐานหกสิบสี่", fn_from_b64)?);
    exports.insert(String::from("เป็นฐานหกสิบสี่"), vm.register_builtin_fn_only("ไบต์.เป็นฐานหกสิบสี่", fn_to_b64)?);
    exports.insert(String::from("ต่อ"), vm.register_builtin_fn_only("ไบต์.ต่อ", fn_concat)?);
    exports.insert(String::from("สร้างตัวสร้างไบต์"), vm.register_builtin_fn_only("ไบต์.สร้างตัวสร้างไบต์", fn_new_builder)?);
    exports.insert(String::from("ตัวถอดรหัสสตรีม"), vm.register_builtin_fn_only("ไบต์.ตัวถอดรหัสสตรีม", fn_new_stream_decoder)?);

    vm.heap.alloc(
        HeapObject::Module(ModuleObj {
            name: String::from(MODULE_NAME_BYTES),
            exports,
            callable: None,
        }),
        span,
    )
}

fn fn_from_text(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("จากข้อความ", args, 1, 1, span)?;
    let s = require_str(vm, args[0], "จากข้อความ", span)?;
    if s.len() > MAX_BYTES_LEN {
        return Err(e5xx("E514", String::from("ขนาดข้อมูลไบต์เกินขีดจำกัดสูงสุด"), "bytes_too_large", span));
    }
    let oid = vm.heap.alloc(HeapObject::Bytes(s.into_bytes()), span)?;
    Ok(Value::Obj(oid))
}

fn fn_to_text(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เป็นข้อความ", args, 1, 1, span)?;
    let b = require_bytes(vm, args[0], "เป็นข้อความ", span)?;
    let s = String::from_utf8(b).map_err(|_| e5xx("E510", String::from("การถอดรหัสข้อความ UTF-8 จากไบต์ไม่ถูกต้อง"), "invalid_utf8", span))?;
    vm.alloc_str(s, span)
}

fn fn_from_list(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("จากรายการ", args, 1, 1, span)?;
    let b = list_to_bytes(vm, args[0], span)?;
    let oid = vm.heap.alloc(HeapObject::Bytes(b), span)?;
    Ok(Value::Obj(oid))
}

fn fn_to_list(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เป็นรายการ", args, 1, 1, span)?;
    let b = require_bytes(vm, args[0], "เป็นรายการ", span)?;
    let vals: Vec<Value> = b.into_iter().map(|x| Value::Int(x as i64)).collect();
    let oid = vm.heap.alloc(HeapObject::List(vals), span)?;
    Ok(Value::Obj(oid))
}

fn fn_from_hex(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("จากฐานสิบหก", args, 1, 1, span)?;
    let s = require_str(vm, args[0], "จากฐานสิบหก", span)?;
    let clean: String = s.chars().filter(|c| !c.is_ascii_whitespace()).collect();
    if clean.len() % 2 != 0 {
        return Err(e5xx("E511", String::from("ข้อความฐานสิบหกต้องมีความยาวเป็นเลขคู่"), "hex_odd_len", span));
    }
    let bytes = clean.as_bytes();
    let mut out = Vec::with_capacity(bytes.len() / 2);
    let mut i = 0usize;
    while i < bytes.len() {
        let pair = core::str::from_utf8(&bytes[i..i.saturating_add(2)]).unwrap_or("");
        let v = u8::from_str_radix(pair, 16)
            .map_err(|_| e5xx("E511", format!("รูปแบบฐานสิบหกไม่ถูกต้องที่ \"{}\"", pair), "hex_invalid", span))?;
        out.push(v);
        i = i.saturating_add(2);
    }
    let oid = vm.heap.alloc(HeapObject::Bytes(out), span)?;
    Ok(Value::Obj(oid))
}

fn fn_to_hex(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เป็นฐานสิบหก", args, 1, 1, span)?;
    let b = require_bytes(vm, args[0], "เป็นฐานสิบหก", span)?;
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(b.len().saturating_mul(2));
    for byte in b {
        out.push(HEX[(byte >> 4) as usize] as char);
        out.push(HEX[(byte & 0x0F) as usize] as char);
    }
    vm.alloc_str(out, span)
}

fn b64_encode(data: &[u8], urlsafe: bool) -> String {
    let table: &[u8; 64] = if urlsafe {
        b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    } else {
        b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    };
    let mut out = String::with_capacity(data.len().saturating_add(2).checked_div(3).unwrap_or(0).saturating_mul(4));
    let mut i = 0usize;
    while i < data.len() {
        let b0 = data[i] as u32;
        let b1 = data.get(i.saturating_add(1)).copied().unwrap_or(0) as u32;
        let b2 = data.get(i.saturating_add(2)).copied().unwrap_or(0) as u32;
        let triple = (b0 << 16) | (b1 << 8) | b2;
        out.push(table[((triple >> 18) & 0x3F) as usize] as char);
        out.push(table[((triple >> 12) & 0x3F) as usize] as char);
        if i.saturating_add(1) < data.len() {
            out.push(table[((triple >> 6) & 0x3F) as usize] as char);
        } else {
            out.push('=');
        }
        if i.saturating_add(2) < data.len() {
            out.push(table[(triple & 0x3F) as usize] as char);
        } else {
            out.push('=');
        }
        i = i.saturating_add(3);
    }
    out
}

fn b64_decode(raw: &str, urlsafe: bool, span: SourceSpan) -> Result<Vec<u8>, Diagnostic> {
    let s = raw.trim();
    if s.len() % 4 != 0 {
        return Err(e5xx("E511", String::from("ความยาว Base64 ไม่เป็นพหุคูณของ 4"), "b64_bad_len", span));
    }
    let val_of = |b: u8| -> Option<u8> {
        match b {
            b'A'..=b'Z' => Some(b.saturating_sub(b'A')),
            b'a'..=b'z' => Some(b.saturating_sub(b'a').saturating_add(26)),
            b'0'..=b'9' => Some(b.saturating_sub(b'0').saturating_add(52)),
            b'+' if !urlsafe => Some(62),
            b'/' if !urlsafe => Some(63),
            b'-' if urlsafe => Some(62),
            b'_' if urlsafe => Some(63),
            _ => None,
        }
    };
    let bytes = s.as_bytes();
    let mut out = Vec::with_capacity(bytes.len() / 4 * 3);
    let mut i = 0usize;
    while i < bytes.len() {
        let c0 = val_of(bytes[i]).ok_or_else(|| e5xx("E511", String::from("อักขระ Base64 ไม่ถูกต้อง"), "b64_invalid", span))?;
        let c1 = val_of(bytes[i.saturating_add(1)]).ok_or_else(|| e5xx("E511", String::from("อักขระ Base64 ไม่ถูกต้อง"), "b64_invalid", span))?;
        let pad2 = bytes[i.saturating_add(2)] == b'=';
        let pad3 = bytes[i.saturating_add(3)] == b'=';
        if pad2 && !pad3 {
            return Err(e5xx("E511", String::from("padding Base64 ไม่ถูกต้อง"), "b64_bad_pad", span));
        }
        if (pad2 || pad3) && i.saturating_add(4) != bytes.len() {
            return Err(e5xx("E511", String::from("padding Base64 อยู่กลางข้อความ"), "b64_mid_pad", span));
        }
        let c2 = if pad2 { 0 } else { val_of(bytes[i.saturating_add(2)]).ok_or_else(|| e5xx("E511", String::from("อักขระ Base64 ไม่ถูกต้อง"), "b64_invalid", span))? };
        let c3 = if pad3 { 0 } else { val_of(bytes[i.saturating_add(3)]).ok_or_else(|| e5xx("E511", String::from("อักขระ Base64 ไม่ถูกต้อง"), "b64_invalid", span))? };
        out.push((c0 << 2) | (c1 >> 4));
        if !pad2 {
            out.push((c1 << 4) | (c2 >> 2));
        }
        if !pad3 {
            out.push((c2 << 6) | c3);
        }
        i = i.saturating_add(4);
    }
    Ok(out)
}

fn fn_from_b64(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("จากฐานหกสิบสี่", args, 1, 2, span)?;
    let text = require_str(vm, args[0], "จากฐานหกสิบสี่", span)?;
    let opts = extract_options(vm, args, 1, "จากฐานหกสิบสี่", &["สำหรับ_URL"], span)?;
    let urlsafe = opt_bool(vm, &opts, "สำหรับ_URL", false, "จากฐานหกสิบสี่", span)?;
    let decoded = b64_decode(&text, urlsafe, span)?;
    let oid = vm.heap.alloc(HeapObject::Bytes(decoded), span)?;
    Ok(Value::Obj(oid))
}

fn fn_to_b64(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เป็นฐานหกสิบสี่", args, 1, 2, span)?;
    let b = require_bytes(vm, args[0], "เป็นฐานหกสิบสี่", span)?;
    let opts = extract_options(vm, args, 1, "เป็นฐานหกสิบสี่", &["สำหรับ_URL"], span)?;
    let urlsafe = opt_bool(vm, &opts, "สำหรับ_URL", false, "เป็นฐานหกสิบสี่", span)?;
    vm.alloc_str(b64_encode(&b, urlsafe), span)
}

fn fn_concat(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ต่อ", args, 2, 2, span)?;
    let mut a = require_bytes(vm, args[0], "ต่อ", span)?;
    let b = require_bytes(vm, args[1], "ต่อ", span)?;
    if a.len().saturating_add(b.len()) > MAX_BYTES_LEN {
        return Err(e5xx("E514", String::from("ขนาดข้อมูลไบต์หลังต่อกันเกินขีดจำกัดสูงสุด"), "bytes_too_large", span));
    }
    a.extend_from_slice(&b);
    let oid = vm.heap.alloc(HeapObject::Bytes(a), span)?;
    Ok(Value::Obj(oid))
}

// Builder state stored in a GC-managed List: [Bytes(buf), Bool(consumed)]
fn fn_new_builder(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("สร้างตัวสร้างไบต์", args, 0, 0, span)?;
    let buf_id = vm.heap.alloc(HeapObject::Bytes(Vec::new()), span)?;
    let state_id = vm.heap.alloc(HeapObject::List(alloc::vec![Value::Obj(buf_id), Value::Bool(false)]), span)?;
    let m_write = vm.register_bound_builtin("ตัวสร้างไบต์.เขียน", builder_write, state_id, span)?;
    let m_seal = vm.register_bound_builtin("ตัวสร้างไบต์.ปิดผนึก", builder_seal, state_id, span)?;
    let m_used = vm.register_bound_builtin("ตัวสร้างไบต์.ใช้แล้ว", builder_used, state_id, span)?;
    let mut d = vm.heap.new_dict();
    d.insert(DictKey::from_str_nfc("เขียน"), m_write);
    d.insert(DictKey::from_str_nfc("ปิดผนึก"), m_seal);
    d.insert(DictKey::from_str_nfc("ใช้แล้ว"), m_used);
    let oid = vm.heap.alloc(HeapObject::Dict(d), span)?;
    Ok(Value::Obj(oid))
}

fn builder_write(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 2 {
        return Err(Diagnostic::new("E304", "runtime", "เขียน ต้องการ 1 ค่า", "").with_span(None, span));
    }
    let Value::Obj(state_id) = args[0] else { unreachable!() };
    let (buf_id, consumed) = match vm.heap.get(state_id) {
        Some(HeapObject::List(items)) => (items[0].as_obj().unwrap(), items[1].as_bool().unwrap_or(false)),
        _ => unreachable!(),
    };
    if consumed {
        return Err(e5xx("E516", String::from("ตัวสร้างไบต์ถูกปิดผนึกใช้งานไปแล้ว"), "builder_sealed", span));
    }
    let chunk: Vec<u8> = match args[1] {
        Value::Obj(id) => match vm.heap.get(id).cloned() {
            Some(HeapObject::Bytes(b)) => b,
            Some(HeapObject::Str(s)) => s.as_str().as_bytes().to_vec(),
            Some(HeapObject::List(_)) => list_to_bytes(vm, args[1], span)?,
            _ => return Err(e5xx("E512", String::from("ไม่สามารถเขียนชนิดนี้ลงตัวสร้างไบต์ได้"), "builder_bad_type", span)),
        },
        _ => return Err(e5xx("E512", String::from("ไม่สามารถเขียนชนิดนี้ลงตัวสร้างไบต์ได้"), "builder_bad_type", span)),
    };
    let new_len = if let Some(HeapObject::Bytes(buf)) = vm.heap.get_mut(buf_id) {
        if buf.len().saturating_add(chunk.len()) > MAX_BYTES_LEN {
            return Err(e5xx("E514", String::from("ขนาดข้อมูลไบต์เกินขีดจำกัดสูงสุด"), "bytes_too_large", span));
        }
        buf.extend_from_slice(&chunk);
        buf.len()
    } else {
        0
    };
    Ok(Value::Int(new_len as i64))
}

fn builder_seal(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(Diagnostic::new("E304", "runtime", "ปิดผนึก ไม่รับพารามิเตอร์", "").with_span(None, span));
    }
    let Value::Obj(state_id) = args[0] else { unreachable!() };
    let (buf_id, consumed) = match vm.heap.get(state_id) {
        Some(HeapObject::List(items)) => (items[0].as_obj().unwrap(), items[1].as_bool().unwrap_or(false)),
        _ => unreachable!(),
    };
    if consumed {
        return Err(e5xx("E516", String::from("ตัวสร้างไบต์ถูกปิดผนึกใช้งานไปแล้ว"), "builder_sealed", span));
    }
    let data = if let Some(HeapObject::Bytes(buf)) = vm.heap.get_mut(buf_id) {
        core::mem::take(buf)
    } else {
        Vec::new()
    };
    if let Some(HeapObject::List(items)) = vm.heap.get_mut(state_id) {
        items[1] = Value::Bool(true);
    }
    let oid = vm.heap.alloc(HeapObject::Bytes(data), span)?;
    Ok(Value::Obj(oid))
}

fn builder_used(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(Diagnostic::new("E304", "runtime", "ใช้แล้ว ไม่รับพารามิเตอร์", "").with_span(None, span));
    }
    let Value::Obj(state_id) = args[0] else { unreachable!() };
    let consumed = match vm.heap.get(state_id) {
        Some(HeapObject::List(items)) => items[1].as_bool().unwrap_or(false),
        _ => false,
    };
    Ok(Value::Bool(consumed))
}

// Stream UTF-8 decoder state stored in a GC-managed Bytes pending buffer
fn fn_new_stream_decoder(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ตัวถอดรหัสสตรีม", args, 0, 0, span)?;
    let pending_id = vm.heap.alloc(HeapObject::Bytes(Vec::new()), span)?;
    let m_push = vm.register_bound_builtin("ตัวถอดรหัสสตรีม.ป้อน", stream_push, pending_id, span)?;
    let m_fin = vm.register_bound_builtin("ตัวถอดรหัสสตรีม.จบ", stream_finish, pending_id, span)?;
    let mut d = vm.heap.new_dict();
    d.insert(DictKey::from_str_nfc("ป้อน"), m_push);
    d.insert(DictKey::from_str_nfc("จบ"), m_fin);
    let oid = vm.heap.alloc(HeapObject::Dict(d), span)?;
    Ok(Value::Obj(oid))
}

fn stream_push(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 2 {
        return Err(Diagnostic::new("E304", "runtime", "ป้อน ต้องการ 1 ค่า", "").with_span(None, span));
    }
    let Value::Obj(pending_id) = args[0] else { unreachable!() };
    let chunk = require_bytes(vm, args[1], "ป้อน", span)?;
    let mut buf = if let Some(HeapObject::Bytes(p)) = vm.heap.get_mut(pending_id) {
        core::mem::take(p)
    } else {
        Vec::new()
    };
    buf.extend_from_slice(&chunk);

    let (decoded, remaining) = match core::str::from_utf8(&buf) {
        Ok(valid) => (String::from(valid), Vec::new()),
        Err(err) => {
            let valid_up_to = err.valid_up_to();
            if err.error_len().is_some() {
                return Err(e5xx("E510", String::from("พบลำดับไบต์ UTF-8 ไม่ถูกต้องในสตรีม"), "stream_invalid_utf8", span));
            }
            let valid = String::from(core::str::from_utf8(&buf[..valid_up_to]).unwrap_or(""));
            let rem = buf[valid_up_to..].to_vec();
            (valid, rem)
        }
    };
    if let Some(HeapObject::Bytes(p)) = vm.heap.get_mut(pending_id) {
        *p = remaining;
    }
    vm.alloc_str(decoded, span)
}

fn stream_finish(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 1 {
        return Err(Diagnostic::new("E304", "runtime", "จบ ไม่รับพารามิเตอร์", "").with_span(None, span));
    }
    let Value::Obj(pending_id) = args[0] else { unreachable!() };
    let rem = if let Some(HeapObject::Bytes(p)) = vm.heap.get_mut(pending_id) {
        core::mem::take(p)
    } else {
        Vec::new()
    };
    if !rem.is_empty() {
        return Err(e5xx("E510", String::from("พบไบต์ UTF-8 ขาดตอนท้ายสตรีม"), "stream_truncated_utf8", span));
    }
    vm.alloc_str(String::new(), span)
}
