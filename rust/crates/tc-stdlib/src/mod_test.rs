//! Callable Module `ทดสอบ` (Zero-New-Keyword `thc test` runtime support, v1.2.0 parity).

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use tc_core::error::Diagnostic;
use tc_core::host::HostEnv;
use tc_core::value::{ObjId, Value};
use tc_core::SourceSpan;
use tc_vm::heap::{HeapObject, ModuleObj};
use tc_vm::Vm;

use crate::options::check_arity_range;

pub const MODULE_NAME_TEST: &str = "ทดสอบ";

pub fn create_test_module(vm: &mut Vm, span: SourceSpan) -> Result<ObjId, Diagnostic> {
    let call_id = vm.builtins.len() as u16;
    vm.builtins.push((String::from("ทดสอบ"), fn_test_case));

    let mut exports = BTreeMap::new();
    exports.insert(String::from("ขั้นตอน"), vm.register_builtin_fn_only("ทดสอบ.ขั้นตอน", fn_step)?);
    exports.insert(String::from("ข้ามข้อ"), vm.register_builtin_fn_only("ทดสอบ.ข้ามข้อ", fn_skip)?);
    exports.insert(String::from("เฉพาะ"), vm.register_builtin_fn_only("ทดสอบ.เฉพาะ", fn_only)?);
    exports.insert(String::from("ยุติฉุกเฉิน"), vm.register_builtin_fn_only("ทดสอบ.ยุติฉุกเฉิน", fn_bail)?);
    exports.insert(String::from("ยืนยัน"), vm.register_builtin_fn_only("ทดสอบ.ยืนยัน", fn_assert)?);
    exports.insert(String::from("ยืนยันเท่ากัน"), vm.register_builtin_fn_only("ทดสอบ.ยืนยันเท่ากัน", fn_assert_eq)?);

    vm.heap.alloc(
        HeapObject::Module(ModuleObj {
            name: String::from(MODULE_NAME_TEST),
            exports,
            callable: Some(call_id),
        }),
        span,
    )
}

fn fn_test_case(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ทดสอบ", args, 2, 3, span)?;
    let name = vm.heap.format_value(args[0], false, span)?;
    host.write_stdout(&format!("# test: {}\n", name))?;
    vm.call_value(args[1], &[], span, host)?;
    Ok(Value::Null)
}

fn fn_step(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ทดสอบ.ขั้นตอน", args, 2, 2, span)?;
    vm.call_value(args[1], &[], span, host)
}

fn fn_skip(_vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ทดสอบ.ข้ามข้อ", args, 1, 3, span)?;
    Ok(Value::Null)
}

fn fn_only(_vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ทดสอบ.เฉพาะ", args, 2, 2, span)?;
    Err(Diagnostic::new(
        "E653",
        "test",
        "พบกรณีทดสอบที่เปิดโหมด เฉพาะ (only) ค้างอยู่",
        "นำ ทดสอบ.เฉพาะ ออกก่อนส่งงานหรือรัน CI",
    )
    .with_span(None, span))
}

fn fn_bail(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    let msg = args
        .first()
        .map(|&v| vm.heap.format_value(v, false, span).unwrap_or_default())
        .unwrap_or_else(|| String::from("Bail out!"));
    Err(Diagnostic::new("E654", "test", format!("การทดสอบถูกยุติฉุกเฉิน (Bail out!): {}", msg), "").with_span(None, span))
}

fn fn_assert(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ทดสอบ.ยืนยัน", args, 1, 2, span)?;
    if !vm.heap.is_truthy(args[0]) {
        let msg = args
            .get(1)
            .map(|&v| vm.heap.format_value(v, false, span).unwrap_or_default())
            .unwrap_or_else(|| String::from("เงื่อนไขไม่เป็นจริง"));
        return Err(Diagnostic::new("E652", "test", format!("การทดสอบล้มเหลว: {}", msg), "").with_span(None, span));
    }
    Ok(Value::Bool(true))
}

fn fn_assert_eq(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ทดสอบ.ยืนยันเท่ากัน", args, 2, 3, span)?;
    if !vm.heap.values_equal(args[0], args[1]) {
        let a_t = vm.heap.type_name_th(args[0]);
        let b_t = vm.heap.type_name_th(args[1]);
        let a_s = vm.heap.format_value(args[0], true, span)?;
        let b_s = vm.heap.format_value(args[1], true, span)?;
        return Err(Diagnostic::new(
            "E652",
            "test",
            format!("การทดสอบล้มเหลว (Type-Tagged Diff): จริง=[{}: {}] != คาดหวัง=[{}: {}]", a_t, a_s, b_t, b_s),
            "ตรวจสอบทั้งค่าและชนิดข้อมูล (จริง != 1)",
        )
        .with_span(None, span));
    }
    Ok(Value::Bool(true))
}
