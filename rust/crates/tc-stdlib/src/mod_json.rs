//! Built-in module `มาตรฐาน/JSON` (4 functions, Strict RFC 8259 JSON, Thai preserved,
//! iterative pre-scan depth cap, duplicate key rejection, cycle detection -> `E504`).

use alloc::collections::{BTreeMap, BTreeSet};
use alloc::format;
use alloc::string::{String, ToString};
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::host::{FsOp, FsResult, HostEnv};
use tc_core::value::{ObjId, Value};
use tc_core::SourceSpan;
use tc_vm::dict::DictKey;
use tc_vm::heap::{format_float_th, json_quote_str, HeapObject, ModuleObj};
use tc_vm::Vm;

use crate::options::{check_arity_range, e507, extract_options, opt_bool, opt_int};

pub const MODULE_NAME_JSON: &str = "มาตรฐาน/JSON";
pub const MAX_JSON_BYTES: usize = 2_000_000;
pub const MAX_JSON_CONTAINERS: usize = 50_000;

fn e504(reason: String, span: SourceSpan) -> Diagnostic {
    Diagnostic::new(
        "E504",
        "stdlib",
        format!("ข้อผิดพลาดในการจัดการ JSON ({})", reason),
        "ตรวจสอบรูปแบบ JSON ตามมาตรฐาน RFC 8259 (ห้าม NaN/Infinity คีย์ต้องเป็นข้อความ และห้ามวงจรอ้างอิงวนซ้ำ)",
    )
    .with_span(None, span)
}

pub fn create_json_module(vm: &mut Vm, span: SourceSpan) -> Result<ObjId, Diagnostic> {
    let mut exports = BTreeMap::new();
    exports.insert(String::from("แปลงเป็น_JSON"), vm.register_builtin_fn_only("JSON.แปลงเป็น_JSON", fn_encode)?);
    exports.insert(String::from("อ่าน_JSON"), vm.register_builtin_fn_only("JSON.อ่าน_JSON", fn_decode)?);
    exports.insert(String::from("อ่านไฟล์_JSON"), vm.register_builtin_fn_only("JSON.อ่านไฟล์_JSON", fn_read_file)?);
    exports.insert(String::from("เขียนไฟล์_JSON"), vm.register_builtin_fn_only("JSON.เขียนไฟล์_JSON", fn_write_file)?);

    vm.heap.alloc(
        HeapObject::Module(ModuleObj {
            name: String::from(MODULE_NAME_JSON),
            exports,
            callable: None,
        }),
        span,
    )
}

fn prescan_json_limits(text: &str, max_depth: usize, span: SourceSpan) -> Result<(), Diagnostic> {
    if text.len() > MAX_JSON_BYTES {
        return Err(e504(format!("ขนาดข้อมูล JSON ({} ไบต์) เกินขีดจำกัดสูงสุด", text.len()), span));
    }
    let mut depth = 0usize;
    let mut containers = 0usize;
    let mut in_str = false;
    let mut escaped = false;
    for b in text.bytes() {
        if in_str {
            if escaped {
                escaped = false;
            } else if b == b'\\' {
                escaped = true;
            } else if b == b'"' {
                in_str = false;
            }
            continue;
        }
        match b {
            b'"' => in_str = true,
            b'{' | b'[' => {
                depth = depth.saturating_add(1);
                containers = containers.saturating_add(1);
                if depth > max_depth {
                    return Err(e504(format!("โครงสร้าง JSON ซ้อนลึกเกินขีดจำกัดสูงสุด ({} ชั้น)", max_depth), span));
                }
                if containers > MAX_JSON_CONTAINERS {
                    return Err(e504(String::from("จำนวนออบเจ็กต์/รายการใน JSON เกินขีดจำกัดสูงสุด"), span));
                }
            }
            b'}' | b']' => {
                depth = depth.saturating_sub(1);
            }
            _ => {}
        }
    }
    Ok(())
}

fn encode_value(
    vm: &Vm,
    val: Value,
    indent: Option<usize>,
    level: usize,
    sort_keys: bool,
    seen: &mut BTreeSet<u32>,
    max_depth: usize,
    span: SourceSpan,
    out: &mut String,
) -> Result<(), Diagnostic> {
    if level > max_depth {
        return Err(e504(format!("โครงสร้างข้อมูลซ้อนลึกเกินขีดจำกัดสูงสุด ({} ชั้น)", max_depth), span));
    }
    match val {
        Value::Null => out.push_str("null"),
        Value::Bool(true) => out.push_str("true"),
        Value::Bool(false) => out.push_str("false"),
        Value::Int(n) => out.push_str(&n.to_string()),
        Value::Float(f) => {
            if !f.is_finite() {
                return Err(e504(String::from("มาตรฐาน JSON (RFC 8259) ไม่อนุญาตค่า NaN หรือ Infinity"), span));
            }
            out.push_str(&format_float_th(f));
        }
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::BigInt(bi)) => {
                let s = bi.to_decimal_string(4_300).ok_or_else(|| e504(String::from("จำนวนเต็มเกิน 4,300 หลัก"), span))?;
                out.push_str(&s);
            }
            Some(HeapObject::Str(s)) => out.push_str(&json_quote_str(s.as_str())),
            Some(HeapObject::List(items)) => {
                if !seen.insert(id.index) {
                    return Err(e504(String::from("ตรวจพบวงจรอ้างอิงวนซ้ำ (Circular Reference) ในรายการ"), span));
                }
                if items.is_empty() {
                    out.push_str("[]");
                } else {
                    out.push('[');
                    for (idx, &it) in items.iter().enumerate() {
                        if idx > 0 {
                            out.push(',');
                            if indent.is_none() {
                                out.push(' ');
                            }
                        }
                        if let Some(ind) = indent {
                            out.push('\n');
                            for _ in 0..level.saturating_add(1).saturating_mul(ind) {
                                out.push(' ');
                            }
                        }
                        encode_value(vm, it, indent, level.saturating_add(1), sort_keys, seen, max_depth, span, out)?;
                    }
                    if let Some(ind) = indent {
                        out.push('\n');
                        for _ in 0..level.saturating_mul(ind) {
                            out.push(' ');
                        }
                    }
                    out.push(']');
                }
                seen.remove(&id.index);
            }
            Some(HeapObject::Dict(d)) => {
                if !seen.insert(id.index) {
                    return Err(e504(String::from("ตรวจพบวงจรอ้างอิงวนซ้ำ (Circular Reference) ในพจนานุกรม"), span));
                }
                let mut pairs: Vec<(String, Value)> = Vec::with_capacity(d.len());
                for e in d.iter_live() {
                    let DictKey::Str(k) = &e.key else {
                        seen.remove(&id.index);
                        return Err(e504(String::from("คีย์ของพจนานุกรมใน JSON ต้องเป็นชนิด \"ข้อความ\" เท่านั้น"), span));
                    };
                    pairs.push((k.clone(), e.value));
                }
                if sort_keys {
                    pairs.sort_by(|a, b| a.0.cmp(&b.0));
                }
                if pairs.is_empty() {
                    out.push_str("{}");
                } else {
                    out.push('{');
                    for (idx, (k, v)) in pairs.iter().enumerate() {
                        if idx > 0 {
                            out.push(',');
                            if indent.is_none() {
                                out.push(' ');
                            }
                        }
                        if let Some(ind) = indent {
                            out.push('\n');
                            for _ in 0..level.saturating_add(1).saturating_mul(ind) {
                                out.push(' ');
                            }
                        }
                        out.push_str(&json_quote_str(k));
                        out.push_str(": ");
                        encode_value(vm, *v, indent, level.saturating_add(1), sort_keys, seen, max_depth, span, out)?;
                    }
                    if let Some(ind) = indent {
                        out.push('\n');
                        for _ in 0..level.saturating_mul(ind) {
                            out.push(' ');
                        }
                    }
                    out.push('}');
                }
                seen.remove(&id.index);
            }
            _ => {
                return Err(e504(format!("ไม่สามารถแปลงค่าชนิด \"{}\" เป็น JSON ได้", vm.heap.type_name_th(val)), span));
            }
        },
    }
    Ok(())
}

/// Strict RFC 8259 recursive-descent decoder (depth-bounded via `prescan_json_limits`)
/// preserving insertion order, detecting duplicate keys (`E504`), and supporting `ทศนิยมเป็นข้อความ`.
struct JsonDecoder<'a> {
    bytes: &'a [u8],
    pos: usize,
    reject_dup: bool,
    float_as_str: bool,
    span: SourceSpan,
}

impl<'a> JsonDecoder<'a> {
    fn skip_ws(&mut self) {
        while self.pos < self.bytes.len() && matches!(self.bytes[self.pos], b' ' | b'\t' | b'\r' | b'\n') {
            self.pos = self.pos.saturating_add(1);
        }
    }

    fn peek(&self) -> Option<u8> {
        self.bytes.get(self.pos).copied()
    }

    fn parse_value(&mut self, vm: &mut Vm) -> Result<Value, Diagnostic> {
        self.skip_ws();
        let b = self.peek().ok_or_else(|| e504(String::from("ข้อความ JSON จบก่อนกำหนด"), self.span))?;
        match b {
            b'n' => {
                if self.bytes[self.pos..].starts_with(b"null") {
                    self.pos = self.pos.saturating_add(4);
                    Ok(Value::Null)
                } else {
                    Err(e504(String::from("ค่าคงที่ JSON ไม่ถูกต้อง"), self.span))
                }
            }
            b't' => {
                if self.bytes[self.pos..].starts_with(b"true") {
                    self.pos = self.pos.saturating_add(4);
                    Ok(Value::Bool(true))
                } else {
                    Err(e504(String::from("ค่าคงที่ JSON ไม่ถูกต้อง"), self.span))
                }
            }
            b'f' => {
                if self.bytes[self.pos..].starts_with(b"false") {
                    self.pos = self.pos.saturating_add(5);
                    Ok(Value::Bool(false))
                } else {
                    Err(e504(String::from("ค่าคงที่ JSON ไม่ถูกต้อง"), self.span))
                }
            }
            b'"' => {
                let s = self.parse_string()?;
                vm.alloc_str(s, self.span)
            }
            b'[' => self.parse_array(vm),
            b'{' => self.parse_object(vm),
            b'-' | b'0'..=b'9' => self.parse_number(vm),
            _ => Err(e504(format!("พบอักขระไม่ถูกต้อง '{}' ใน JSON", b as char), self.span)),
        }
    }

    fn parse_string(&mut self) -> Result<String, Diagnostic> {
        let start_str = self.pos;
        if self.peek() != Some(b'"') {
            return Err(e504(String::from("คาดหวังเครื่องหมาย \" ใน JSON"), self.span));
        }
        self.pos = self.pos.saturating_add(1);
        let mut out = String::new();
        while self.pos < self.bytes.len() {
            let b = self.bytes[self.pos];
            if b == b'"' {
                self.pos = self.pos.saturating_add(1);
                return Ok(out);
            }
            if b < 0x20 {
                return Err(e504(String::from("พบอักขระควบคุมดิบในสตริง JSON"), self.span));
            }
            if b == b'\\' {
                self.pos = self.pos.saturating_add(1);
                let esc = self.peek().ok_or_else(|| e504(String::from("escape ไม่สมบูรณ์"), self.span))?;
                self.pos = self.pos.saturating_add(1);
                match esc {
                    b'"' => out.push('"'),
                    b'\\' => out.push('\\'),
                    b'/' => out.push('/'),
                    b'b' => out.push('\x08'),
                    b'f' => out.push('\x0C'),
                    b'n' => out.push('\n'),
                    b'r' => out.push('\r'),
                    b't' => out.push('\t'),
                    b'u' => {
                        let code = self.read_hex4()?;
                        if (0xD800..=0xDBFF).contains(&code) {
                            if self.bytes[self.pos..].starts_with(b"\\u") {
                                self.pos = self.pos.saturating_add(2);
                                let low = self.read_hex4()?;
                                if (0xDC00..=0xDFFF).contains(&low) {
                                    let cp = 0x10000u32
                                        .saturating_add(((code as u32).saturating_sub(0xD800)) << 10)
                                        .saturating_add((low as u32).saturating_sub(0xDC00));
                                    if let Some(ch) = char::from_u32(cp) {
                                        out.push(ch);
                                        continue;
                                    }
                                }
                            }
                            return Err(e504(String::from("พบ UTF-16 surrogate เดี่ยวใน JSON"), self.span));
                        } else if (0xDC00..=0xDFFF).contains(&code) {
                            return Err(e504(String::from("พบ UTF-16 surrogate เดี่ยวใน JSON"), self.span));
                        } else if let Some(ch) = char::from_u32(code as u32) {
                            out.push(ch);
                        }
                    }
                    _ => return Err(e504(format!("รหัส escape ไม่ถูกต้อง \\{}", esc as char), self.span)),
                }
                continue;
            }
            // UTF-8 char
            let s = core::str::from_utf8(&self.bytes[self.pos..]).map_err(|_| e504(String::from("UTF-8 ไม่ถูกต้อง"), self.span))?;
            let ch = s.chars().next().ok_or_else(|| e504(String::from("สตริง JSON ไม่สมบูรณ์"), self.span))?;
            out.push(ch);
            self.pos = self.pos.saturating_add(ch.len_utf8());
        }
        Err(e504(format!("สตริง JSON ที่ตำแหน่ง {} ยังไม่ปิด", start_str), self.span))
    }

    fn read_hex4(&mut self) -> Result<u16, Diagnostic> {
        if self.pos.saturating_add(4) > self.bytes.len() {
            return Err(e504(String::from("\\uXXXX ไม่ครบ 4 หลัก"), self.span));
        }
        let s = core::str::from_utf8(&self.bytes[self.pos..self.pos.saturating_add(4)])
            .map_err(|_| e504(String::from("\\uXXXX ไม่ถูกต้อง"), self.span))?;
        self.pos = self.pos.saturating_add(4);
        u16::from_str_radix(s, 16).map_err(|_| e504(String::from("\\uXXXX ไม่ใช่เลขฐานสิบหก"), self.span))
    }

    fn parse_number(&mut self, vm: &mut Vm) -> Result<Value, Diagnostic> {
        let start = self.pos;
        if self.peek() == Some(b'-') {
            self.pos = self.pos.saturating_add(1);
        }
        match self.peek() {
            Some(b'0') => self.pos = self.pos.saturating_add(1),
            Some(b'1'..=b'9') => {
                while self.peek().is_some_and(|b| b.is_ascii_digit()) {
                    self.pos = self.pos.saturating_add(1);
                }
            }
            _ => return Err(e504(String::from("รูปแบบตัวเลขใน JSON ไม่ถูกต้อง"), self.span)),
        }
        let mut is_float = false;
        if self.peek() == Some(b'.') {
            is_float = true;
            self.pos = self.pos.saturating_add(1);
            if !self.peek().is_some_and(|b| b.is_ascii_digit()) {
                return Err(e504(String::from("ทศนิยมใน JSON ต้องมีตัวเลขหลังจุด"), self.span));
            }
            while self.peek().is_some_and(|b| b.is_ascii_digit()) {
                self.pos = self.pos.saturating_add(1);
            }
        }
        if matches!(self.peek(), Some(b'e' | b'E')) {
            is_float = true;
            self.pos = self.pos.saturating_add(1);
            if matches!(self.peek(), Some(b'+' | b'-')) {
                self.pos = self.pos.saturating_add(1);
            }
            if !self.peek().is_some_and(|b| b.is_ascii_digit()) {
                return Err(e504(String::from("เลขชี้กำลังใน JSON ไม่ถูกต้อง"), self.span));
            }
            while self.peek().is_some_and(|b| b.is_ascii_digit()) {
                self.pos = self.pos.saturating_add(1);
            }
        }
        let raw = core::str::from_utf8(&self.bytes[start..self.pos]).unwrap_or("");
        if is_float {
            if self.float_as_str {
                return vm.alloc_str(String::from(raw), self.span);
            }
            let f: f64 = raw.parse().unwrap_or(f64::INFINITY);
            Value::from_finite_float(f).ok_or_else(|| e504(format!("ตัวเลข \"{}\" เกินขอบเขต finite IEEE 754", raw), self.span))
        } else {
            if raw.len() > 4_301 {
                return Err(e504(String::from("จำนวนเต็มใน JSON เกิน 4,300 หลัก"), self.span));
            }
            if let Ok(i) = raw.parse::<i64>() {
                Ok(Value::Int(i))
            } else {
                let bi = tc_vm::bigint::SignedBigInt::from_decimal_str(raw, vm.limits.max_int_bits.get())
                    .ok_or_else(|| e504(String::from("จำนวนเต็มใน JSON เกินขอบเขตสูงสุด"), self.span))?;
                vm.alloc_bigint_or_int(bi, self.span)
            }
        }
    }

    fn parse_array(&mut self, vm: &mut Vm) -> Result<Value, Diagnostic> {
        self.pos = self.pos.saturating_add(1); // '['
        self.skip_ws();
        let mut items = Vec::new();
        if self.peek() == Some(b']') {
            self.pos = self.pos.saturating_add(1);
            let oid = vm.heap.alloc(HeapObject::List(items), self.span)?;
            return Ok(Value::Obj(oid));
        }
        loop {
            items.push(self.parse_value(vm)?);
            self.skip_ws();
            match self.peek() {
                Some(b',') => self.pos = self.pos.saturating_add(1),
                Some(b']') => {
                    self.pos = self.pos.saturating_add(1);
                    let oid = vm.heap.alloc(HeapObject::List(items), self.span)?;
                    return Ok(Value::Obj(oid));
                }
                _ => return Err(e504(String::from("คาดหวัง ',' หรือ ']' ในรายการ JSON"), self.span)),
            }
        }
    }

    fn parse_object(&mut self, vm: &mut Vm) -> Result<Value, Diagnostic> {
        self.pos = self.pos.saturating_add(1); // '{'
        self.skip_ws();
        let mut dict = vm.heap.new_dict();
        if self.peek() == Some(b'}') {
            self.pos = self.pos.saturating_add(1);
            let oid = vm.heap.alloc(HeapObject::Dict(dict), self.span)?;
            return Ok(Value::Obj(oid));
        }
        loop {
            self.skip_ws();
            let key = self.parse_string()?;
            self.skip_ws();
            if self.peek() != Some(b':') {
                return Err(e504(String::from("คาดหวัง ':' หลังคีย์ JSON"), self.span));
            }
            self.pos = self.pos.saturating_add(1);
            let val = self.parse_value(vm)?;
            let dk = DictKey::from_str_nfc(&key);
            if self.reject_dup && dict.contains_key(&dk) {
                return Err(e504(format!("พบคีย์ซ้ำ \"{}\" ในออบเจ็กต์ JSON (เปิดใช้ ปฏิเสธคีย์ซ้ำ = จริง)", key), self.span));
            }
            dict.insert(dk, val);
            self.skip_ws();
            match self.peek() {
                Some(b',') => self.pos = self.pos.saturating_add(1),
                Some(b'}') => {
                    self.pos = self.pos.saturating_add(1);
                    let oid = vm.heap.alloc(HeapObject::Dict(dict), self.span)?;
                    return Ok(Value::Obj(oid));
                }
                _ => return Err(e504(String::from("คาดหวัง ',' หรือ '}' ในออบเจ็กต์ JSON"), self.span)),
            }
        }
    }
}

fn decode_json_str(
    vm: &mut Vm,
    raw: &str,
    reject_dup: bool,
    float_as_str: bool,
    span: SourceSpan,
) -> Result<Value, Diagnostic> {
    let text = raw.strip_prefix('\u{FEFF}').unwrap_or(raw);
    prescan_json_limits(text, vm.limits.max_json_depth.get(), span)?;
    let mut dec = JsonDecoder {
        bytes: text.as_bytes(),
        pos: 0,
        reject_dup,
        float_as_str,
        span,
    };
    let val = dec.parse_value(vm)?;
    dec.skip_ws();
    if dec.pos != dec.bytes.len() {
        return Err(e504(String::from("พบอักขระส่วนเกินหลังจบโครงสร้าง JSON"), span));
    }
    Ok(val)
}

fn fn_encode(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("แปลงเป็น_JSON", args, 1, 2, span)?;
    let opts = extract_options(vm, args, 1, "แปลงเป็น_JSON", &["จัดย่อหน้า", "เรียงคีย์"], span)?;
    let indent_i = opt_int(vm, &opts, "จัดย่อหน้า", None, true, "แปลงเป็น_JSON", span)?;
    let indent = match indent_i {
        None => None,
        Some(n) if (0..=64).contains(&n) => Some(n as usize),
        Some(n) => return Err(e507(format!("จัดย่อหน้า ({}) ต้องอยู่ในช่วง 0..=64", n), span)),
    };
    let sort_keys = opt_bool(vm, &opts, "เรียงคีย์", false, "แปลงเป็น_JSON", span)?;
    let mut seen = BTreeSet::new();
    let mut out = String::new();
    encode_value(vm, args[0], indent, 0, sort_keys, &mut seen, vm.limits.max_json_depth.get(), span, &mut out)?;
    vm.alloc_str(out, span)
}

fn fn_decode(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("อ่าน_JSON", args, 1, 2, span)?;
    let opts = extract_options(vm, args, 1, "อ่าน_JSON", &["ปฏิเสธคีย์ซ้ำ", "ทศนิยมเป็นข้อความ"], span)?;
    let reject_dup = opt_bool(vm, &opts, "ปฏิเสธคีย์ซ้ำ", true, "อ่าน_JSON", span)?;
    let float_as_str = opt_bool(vm, &opts, "ทศนิยมเป็นข้อความ", false, "อ่าน_JSON", span)?;
    let raw = match args[0] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str()),
            _ => return Err(e504(String::from("ข้อมูลขาเข้าของ อ่าน_JSON ต้องเป็นข้อความ"), span)),
        },
        _ => return Err(e504(String::from("ข้อมูลขาเข้าของ อ่าน_JSON ต้องเป็นข้อความ"), span)),
    };
    decode_json_str(vm, &raw, reject_dup, float_as_str, span)
}

fn fn_read_file(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("อ่านไฟล์_JSON", args, 1, 2, span)?;
    let opts = extract_options(vm, args, 1, "อ่านไฟล์_JSON", &["ปฏิเสธคีย์ซ้ำ", "ทศนิยมเป็นข้อความ"], span)?;
    let reject_dup = opt_bool(vm, &opts, "ปฏิเสธคีย์ซ้ำ", true, "อ่านไฟล์_JSON", span)?;
    let float_as_str = opt_bool(vm, &opts, "ทศนิยมเป็นข้อความ", false, "อ่านไฟล์_JSON", span)?;
    let path = match args[0] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str()),
            _ => return Err(Diagnostic::new("E501", "stdlib", "เส้นทางไฟล์ต้องเป็นข้อความ", "").with_span(None, span)),
        },
        _ => return Err(Diagnostic::new("E501", "stdlib", "เส้นทางไฟล์ต้องเป็นข้อความ", "").with_span(None, span)),
    };
    let text = match host.fs_exec(FsOp::ReadText { path, strip_bom: true })? {
        FsResult::Text(t) => t,
        _ => return Err(e504(String::from("อ่านไฟล์ JSON ไม่สำเร็จ"), span)),
    };
    decode_json_str(vm, &text, reject_dup, float_as_str, span)
}

fn fn_write_file(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เขียนไฟล์_JSON", args, 2, 3, span)?;
    let opts = extract_options(
        vm,
        args,
        2,
        "เขียนไฟล์_JSON",
        &["จัดย่อหน้า", "เรียงคีย์", "เขียนทับ", "สร้างโฟลเดอร์"],
        span,
    )?;
    let indent_i = opt_int(vm, &opts, "จัดย่อหน้า", Some(2), true, "เขียนไฟล์_JSON", span)?;
    let indent = match indent_i {
        None => None,
        Some(n) if (0..=64).contains(&n) => Some(n as usize),
        Some(n) => return Err(e507(format!("จัดย่อหน้า ({}) ต้องอยู่ในช่วง 0..=64", n), span)),
    };
    let sort_keys = opt_bool(vm, &opts, "เรียงคีย์", false, "เขียนไฟล์_JSON", span)?;
    let overwrite = opt_bool(vm, &opts, "เขียนทับ", false, "เขียนไฟล์_JSON", span)?;
    let create_dirs = opt_bool(vm, &opts, "สร้างโฟลเดอร์", false, "เขียนไฟล์_JSON", span)?;
    let path = match args[0] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str()),
            _ => return Err(Diagnostic::new("E501", "stdlib", "เส้นทางไฟล์ต้องเป็นข้อความ", "").with_span(None, span)),
        },
        _ => return Err(Diagnostic::new("E501", "stdlib", "เส้นทางไฟล์ต้องเป็นข้อความ", "").with_span(None, span)),
    };
    let mut seen = BTreeSet::new();
    let mut content = String::new();
    encode_value(vm, args[1], indent, 0, sort_keys, &mut seen, vm.limits.max_json_depth.get(), span, &mut content)?;
    content.push('\n');
    let rel = match host.fs_exec(FsOp::WriteText { path, content, overwrite, create_dirs })? {
        FsResult::Text(t) => t,
        _ => String::new(),
    };
    vm.alloc_str(rel, span)
}
