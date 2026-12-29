//! Built-in module `มาตรฐาน/เว็บ` (4 functions: HTTP/1.1 client & server delegating to `HostEnv`
//! with strict URL/header validation `E570`, `--allow-net` Default-Deny `E581`, SSRF guard `E572`).

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::host::{HostEnv, HttpRequestData};
use tc_core::value::{ObjId, Value};
use tc_core::SourceSpan;
use tc_vm::dict::DictKey;
use tc_vm::heap::{HeapObject, ModuleObj};
use tc_vm::Vm;

use crate::options::{check_arity_range, extract_options};

pub const MODULE_NAME_WEB: &str = "มาตรฐาน/เว็บ";

fn e570(reason: String, span: SourceSpan) -> Diagnostic {
    Diagnostic::new("E570", "stdlib", reason, "ตรวจสอบ URL ให้เป็น http:// หรือ https:// และไม่มีอักขระควบคุม CR/LF/NUL")
        .with_span(None, span)
        .with_meta("web", "invalid_url_or_header", false)
}

fn validate_url_basic(url: &str, span: SourceSpan) -> Result<(), Diagnostic> {
    if !(url.starts_with("http://") || url.starts_with("https://")) {
        return Err(e570(format!("URL \"{}\" ต้องขึ้นต้นด้วย http:// หรือ https:// เท่านั้น", url), span));
    }
    if url.bytes().any(|b| matches!(b, b'\r' | b'\n' | 0x00)) || url.contains('@') {
        return Err(e570(String::from("พบอักขระควบคุม CR/LF/NUL หรือ @ ต้องห้ามใน URL"), span));
    }
    Ok(())
}

pub fn create_web_module(vm: &mut Vm, span: SourceSpan) -> Result<ObjId, Diagnostic> {
    let mut exports = BTreeMap::new();
    exports.insert(String::from("ส่งคำขอ"), vm.register_builtin_fn_only("เว็บ.ส่งคำขอ", fn_request)?);
    exports.insert(String::from("ดึงข้อมูล"), vm.register_builtin_fn_only("เว็บ.ดึงข้อมูล", fn_get)?);
    exports.insert(String::from("ส่งข้อมูล"), vm.register_builtin_fn_only("เว็บ.ส่งข้อมูล", fn_post)?);
    exports.insert(String::from("เริ่มเซิร์ฟเวอร์"), vm.register_builtin_fn_only("เว็บ.เริ่มเซิร์ฟเวอร์", fn_serve)?);

    vm.heap.alloc(
        HeapObject::Module(ModuleObj {
            name: String::from(MODULE_NAME_WEB),
            exports,
            callable: None,
        }),
        span,
    )
}

fn exec_http_call(
    vm: &mut Vm,
    host: &mut dyn HostEnv,
    method: String,
    url: String,
    opts_val: Option<Value>,
    body_override: Option<Value>,
    span: SourceSpan,
) -> Result<Value, Diagnostic> {
    validate_url_basic(&url, span)?;
    let opt_slice: Vec<Value> = match opts_val {
        Some(v) => alloc::vec![v],
        None => Vec::new(),
    };
    let opts = extract_options(vm, &opt_slice, 0, "ส่งคำขอ", &["ส่วนหัว", "เนื้อหา", "หมดเวลา"], span)?;
    let mut headers = Vec::new();
    if let Some(&Value::Obj(hid)) = opts.get("ส่วนหัว") {
        if let Some(HeapObject::Dict(hd)) = vm.heap.get(hid) {
            for e in hd.iter_live() {
                if let DictKey::Str(k) = &e.key {
                    let vstr = vm.heap.format_value(e.value, false, span)?;
                    if k.bytes().any(|b| matches!(b, b'\r' | b'\n' | 0x00))
                        || vstr.bytes().any(|b| matches!(b, b'\r' | b'\n' | 0x00))
                    {
                        return Err(e570(String::from("พบ CR/LF/NUL ในส่วนหัว HTTP"), span));
                    }
                    headers.push((k.clone(), vstr));
                }
            }
        }
    }
    let body_src = body_override.or_else(|| opts.get("เนื้อหา").copied());
    let body: Option<Vec<u8>> = match body_src {
        None | Some(Value::Null) => None,
        Some(Value::Obj(bid)) => match vm.heap.get(bid) {
            Some(HeapObject::Str(s)) => Some(s.as_str().as_bytes().to_vec()),
            Some(HeapObject::Bytes(b)) => Some(b.clone()),
            _ => Some(vm.heap.format_value(Value::Obj(bid), false, span)?.into_bytes()),
        },
        Some(other) => Some(vm.heap.format_value(other, false, span)?.into_bytes()),
    };
    let timeout_ms = match opts.get("หมดเวลา") {
        Some(Value::Int(s)) if *s > 0 => Some((*s as u64).saturating_mul(1000)),
        Some(Value::Float(f)) if *f > 0.0 && f.is_finite() => Some((*f * 1000.0) as u64),
        _ => Some(15_000),
    };

    let resp = host.http_request(HttpRequestData {
        method,
        url,
        headers,
        body,
        timeout_ms,
    })?;

    let body_str = String::from_utf8_lossy(&resp.body).into_owned();
    let v_body = vm.alloc_str(body_str, span)?;
    let v_bytes = Value::Obj(vm.heap.alloc(HeapObject::Bytes(resp.body), span)?);
    let mut hdr_dict = vm.heap.new_dict();
    for (k, v) in resp.headers {
        let vv = vm.alloc_str(v, span)?;
        hdr_dict.insert(DictKey::from_str_nfc(&k), vv);
    }
    let hdr_id = vm.heap.alloc(HeapObject::Dict(hdr_dict), span)?;

    let mut out = vm.heap.new_dict();
    out.insert(DictKey::from_str_nfc("สถานะ"), Value::Int(resp.status as i64));
    out.insert(DictKey::from_str_nfc("ส่วนหัว"), Value::Obj(hdr_id));
    out.insert(DictKey::from_str_nfc("เนื้อหาไบต์"), v_bytes);
    out.insert(DictKey::from_str_nfc("เนื้อหาข้อความ"), v_body);
    let oid = vm.heap.alloc(HeapObject::Dict(out), span)?;
    Ok(Value::Obj(oid))
}

fn require_url(vm: &Vm, v: Value, span: SourceSpan) -> Result<String, Diagnostic> {
    if let Value::Obj(id) = v {
        if let Some(HeapObject::Str(s)) = vm.heap.get(id) {
            return Ok(String::from(s.as_str()));
        }
    }
    Err(e570(String::from("URL ต้องเป็นข้อความ"), span))
}

fn fn_request(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ส่งคำขอ", args, 2, 3, span)?;
    let method = match args[0] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => s.as_str().to_ascii_uppercase(),
            _ => return Err(e570(String::from("เมธอด HTTP ต้องเป็นข้อความ"), span)),
        },
        _ => return Err(e570(String::from("เมธอด HTTP ต้องเป็นข้อความ"), span)),
    };
    let url = require_url(vm, args[1], span)?;
    exec_http_call(vm, host, method, url, args.get(2).copied(), None, span)
}

fn fn_get(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ดึงข้อมูล", args, 1, 2, span)?;
    let url = require_url(vm, args[0], span)?;
    exec_http_call(vm, host, String::from("GET"), url, args.get(1).copied(), None, span)
}

fn fn_post(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ส่งข้อมูล", args, 2, 3, span)?;
    let url = require_url(vm, args[0], span)?;
    exec_http_call(vm, host, String::from("POST"), url, args.get(2).copied(), Some(args[1]), span)
}

fn fn_serve(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เริ่มเซิร์ฟเวอร์", args, 1, 2, span)?;
    let _opts = extract_options(
        vm,
        args,
        1,
        "เริ่มเซิร์ฟเวอร์",
        &["โฮสต์", "พอร์ต", "หยุดหลังจำนวนคำขอ", "ขนาดคิว", "จำนวนเวิร์กเกอร์"],
        span,
    )?;
    // Delegate capability check to host via probe request; Native HTTP server lives in tc-host-native
    host.http_request(HttpRequestData {
        method: String::from("__SERVE_CHECK__"),
        url: String::from("http://127.0.0.1:0/"),
        headers: Vec::new(),
        body: None,
        timeout_ms: None,
    })?;
    Ok(Value::Null)
}
