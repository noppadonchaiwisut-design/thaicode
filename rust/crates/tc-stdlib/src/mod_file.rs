//! Built-in module `มาตรฐาน/ไฟล์` (5 functions delegating safely to `HostEnv::fs_exec`).

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use tc_core::error::Diagnostic;
use tc_core::host::{FsOp, FsResult, HostEnv};
use tc_core::value::{ObjId, Value};
use tc_core::SourceSpan;
use tc_vm::heap::{HeapObject, ModuleObj};
use tc_vm::Vm;

use crate::options::{check_arity_range, e507, extract_options, opt_bool, opt_str};

pub const MODULE_NAME_FILE: &str = "มาตรฐาน/ไฟล์";

fn require_path_str(vm: &Vm, val: Value, fn_name: &str, span: SourceSpan) -> Result<String, Diagnostic> {
    if let Value::Obj(id) = val {
        if let Some(HeapObject::Str(s)) = vm.heap.get(id) {
            return Ok(String::from(s.as_str()));
        }
    }
    Err(Diagnostic::new(
        "E501",
        "stdlib",
        format!("เส้นทางไฟล์ของฟังก์ชัน \"{}\" ต้องเป็นชนิด \"ข้อความ\" แต่ได้รับชนิด \"{}\"", fn_name, vm.heap.type_name_th(val)),
        "ส่งเส้นทางสัมพัทธ์เป็นข้อความ",
    )
    .with_span(None, span))
}

fn require_content_str(vm: &Vm, val: Value, fn_name: &str, span: SourceSpan) -> Result<String, Diagnostic> {
    if let Value::Obj(id) = val {
        if let Some(HeapObject::Str(s)) = vm.heap.get(id) {
            return Ok(String::from(s.as_str()));
        }
    }
    Err(e507(format!("เนื้อหาที่ส่งให้ฟังก์ชัน \"{}\" ต้องเป็นชนิด \"ข้อความ\"", fn_name), span))
}

pub fn create_file_module(vm: &mut Vm, span: SourceSpan) -> Result<ObjId, Diagnostic> {
    let mut exports = BTreeMap::new();
    exports.insert(String::from("ตรวจเส้นทางปลอดภัย"), vm.register_builtin_fn_only("ไฟล์.ตรวจเส้นทางปลอดภัย", fn_safe_path)?);
    exports.insert(String::from("มีไฟล์"), vm.register_builtin_fn_only("ไฟล์.มีไฟล์", fn_exists)?);
    exports.insert(String::from("อ่านข้อความ"), vm.register_builtin_fn_only("ไฟล์.อ่านข้อความ", fn_read_text)?);
    exports.insert(String::from("เขียนข้อความ"), vm.register_builtin_fn_only("ไฟล์.เขียนข้อความ", fn_write_text)?);
    exports.insert(String::from("ต่อท้ายข้อความ"), vm.register_builtin_fn_only("ไฟล์.ต่อท้ายข้อความ", fn_append_text)?);

    vm.heap.alloc(
        HeapObject::Module(ModuleObj {
            name: String::from(MODULE_NAME_FILE),
            exports,
            callable: None,
        }),
        span,
    )
}

fn fn_safe_path(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ตรวจเส้นทางปลอดภัย", args, 1, 2, span)?;
    let path = require_path_str(vm, args[0], "ตรวจเส้นทางปลอดภัย", span)?;
    let opts = extract_options(vm, args, 1, "ตรวจเส้นทางปลอดภัย", &["โฟลเดอร์ฐาน", "ต้องมีอยู่แล้ว"], span)?;
    let base_dir = opt_str(vm, &opts, "โฟลเดอร์ฐาน", None, true, "ตรวจเส้นทางปลอดภัย", span)?;
    let must_exist = opt_bool(vm, &opts, "ต้องมีอยู่แล้ว", false, "ตรวจเส้นทางปลอดภัย", span)?;
    let res = host.fs_exec(FsOp::CheckSafePath { path, base_dir, must_exist })?;
    match res {
        FsResult::Text(t) => vm.alloc_str(t, span),
        _ => vm.alloc_str(String::new(), span),
    }
}

fn fn_exists(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("มีไฟล์", args, 1, 1, span)?;
    let path = require_path_str(vm, args[0], "มีไฟล์", span)?;
    match host.fs_exec(FsOp::Exists { path })? {
        FsResult::Bool(b) => Ok(Value::Bool(b)),
        _ => Ok(Value::Bool(false)),
    }
}

fn fn_read_text(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("อ่านข้อความ", args, 1, 2, span)?;
    let path = require_path_str(vm, args[0], "อ่านข้อความ", span)?;
    let opts = extract_options(vm, args, 1, "อ่านข้อความ", &["ล้าง_BOM"], span)?;
    let strip_bom = opt_bool(vm, &opts, "ล้าง_BOM", true, "อ่านข้อความ", span)?;
    match host.fs_exec(FsOp::ReadText { path, strip_bom })? {
        FsResult::Text(t) => vm.alloc_str(t, span),
        _ => vm.alloc_str(String::new(), span),
    }
}

fn fn_write_text(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เขียนข้อความ", args, 2, 3, span)?;
    let path = require_path_str(vm, args[0], "เขียนข้อความ", span)?;
    let content = require_content_str(vm, args[1], "เขียนข้อความ", span)?;
    let opts = extract_options(vm, args, 2, "เขียนข้อความ", &["เขียนทับ", "สร้างโฟลเดอร์"], span)?;
    let overwrite = opt_bool(vm, &opts, "เขียนทับ", false, "เขียนข้อความ", span)?;
    let create_dirs = opt_bool(vm, &opts, "สร้างโฟลเดอร์", false, "เขียนข้อความ", span)?;
    match host.fs_exec(FsOp::WriteText { path, content, overwrite, create_dirs })? {
        FsResult::Text(t) => vm.alloc_str(t, span),
        _ => vm.alloc_str(String::new(), span),
    }
}

fn fn_append_text(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ต่อท้ายข้อความ", args, 2, 3, span)?;
    let path = require_path_str(vm, args[0], "ต่อท้ายข้อความ", span)?;
    let content = require_content_str(vm, args[1], "ต่อท้ายข้อความ", span)?;
    let opts = extract_options(vm, args, 2, "ต่อท้ายข้อความ", &["สร้างใหม่ถ้าไม่มี"], span)?;
    let create_if_missing = opt_bool(vm, &opts, "สร้างใหม่ถ้าไม่มี", true, "ต่อท้ายข้อความ", span)?;
    match host.fs_exec(FsOp::AppendText { path, content, create_if_missing })? {
        FsResult::Text(t) => vm.alloc_str(t, span),
        _ => vm.alloc_str(String::new(), span),
    }
}
