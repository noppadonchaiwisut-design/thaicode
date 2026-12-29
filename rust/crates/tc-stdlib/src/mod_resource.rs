//! Built-in modules `มาตรฐาน/ทรัพยากร` (6 functions: 5-state LIFO Arena) and
//! `มาตรฐาน/พร้อมกัน` (Zero-New-Keyword Structured Concurrency `TaskScope`).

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
use tc_vm::resource::{ResourceArena, ResourceObj, ResourceState, StructuredTask, TaskScopeObj, TaskStatus};
use tc_vm::Vm;

use crate::options::{check_arity_range, extract_options, opt_bool, opt_int};

pub const MODULE_NAME_RESOURCE: &str = "มาตรฐาน/ทรัพยากร";
pub const MODULE_NAME_CONCURRENCY: &str = "มาตรฐาน/พร้อมกัน";

fn require_resource_id(vm: &Vm, v: Value, fn_name: &str, span: SourceSpan) -> Result<ObjId, Diagnostic> {
    if let Value::Obj(id) = v {
        if matches!(vm.heap.get(id), Some(HeapObject::Resource(_))) {
            return Ok(id);
        }
    }
    Err(Diagnostic::new(
        "E530",
        "stdlib",
        format!("ฟังก์ชัน \"{}\" ต้องรับชนิด \"ทรัพยากร\" แต่ได้รับ \"{}\"", fn_name, vm.heap.type_name_th(v)),
        "ส่งตัวจับทรัพยากรที่สร้างจาก มาตรฐาน/ทรัพยากร.สร้าง(...)",
    )
    .with_span(None, span))
}

pub fn close_resource_obj(
    vm: &mut Vm,
    host: &mut dyn HostEnv,
    rid: ObjId,
    strict: bool,
    span: SourceSpan,
) -> Result<bool, Diagnostic> {
    let (state, closer, kind_name, handle_id) = match vm.heap.get(rid) {
        Some(HeapObject::Resource(r)) => (r.state, r.closer, r.kind_name.clone(), r.handle_id),
        _ => return Ok(false),
    };
    match state {
        ResourceState::Closed => {
            if strict {
                return Err(Diagnostic::new(
                    "E531",
                    "stdlib",
                    format!("ทรัพยากรถูกปิดไปแล้ว ({} #{})", kind_name, handle_id),
                    "หลีกเลี่ยงการปิดทรัพยากรซ้ำในโหมดเข้มงวด",
                )
                .with_span(None, span)
                .with_meta("resource", "double_close_strict", false));
            }
            return Ok(false);
        }
        ResourceState::InUse => {
            return Err(Diagnostic::new(
                "E533",
                "stdlib",
                format!("ทรัพยากรกำลังถูกใช้งานอยู่ (IN_USE) ({} #{})", kind_name, handle_id),
                "รอให้การทำงานเดิมเสร็จสิ้นก่อนปิด",
            )
            .with_span(None, span)
            .with_meta("resource", "close_while_in_use", false));
        }
        ResourceState::Closing => return Ok(false),
        ResourceState::Open | ResourceState::Poisoned => {}
    }

    if let Some(HeapObject::Resource(r)) = vm.heap.get_mut(rid) {
        r.state = ResourceState::Closing;
    }
    let close_res = if let Some(fn_val) = closer {
        vm.call_value(fn_val, &[], span, host).map(|_| ())
    } else {
        Ok(())
    };
    if let Some(HeapObject::Resource(r)) = vm.heap.get_mut(rid) {
        r.state = if close_res.is_ok() {
            ResourceState::Closed
        } else {
            ResourceState::Poisoned
        };
    }
    close_res?;
    Ok(true)
}

pub fn create_resource_module(vm: &mut Vm, span: SourceSpan) -> Result<ObjId, Diagnostic> {
    let mut exports = BTreeMap::new();
    exports.insert(String::from("สร้าง"), vm.register_builtin_fn_only("ทรัพยากร.สร้าง", fn_create)?);
    exports.insert(String::from("ใช้ทรัพยากร"), vm.register_builtin_fn_only("ทรัพยากร.ใช้ทรัพยากร", fn_use_resource)?);
    exports.insert(String::from("เปิดขอบเขต"), vm.register_builtin_fn_only("ทรัพยากร.เปิดขอบเขต", fn_open_scope)?);
    exports.insert(String::from("ปิด"), vm.register_builtin_fn_only("ทรัพยากร.ปิด", fn_close)?);
    exports.insert(String::from("สถานะ"), vm.register_builtin_fn_only("ทรัพยากร.สถานะ", fn_state)?);
    exports.insert(String::from("ยังไม่ปิด"), vm.register_builtin_fn_only("ทรัพยากร.ยังไม่ปิด", fn_is_open)?);

    vm.heap.alloc(
        HeapObject::Module(ModuleObj {
            name: String::from(MODULE_NAME_RESOURCE),
            exports,
            callable: None,
        }),
        span,
    )
}

fn fn_create(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("สร้าง", args, 2, 3, span)?;
    let kind_name = match args[0] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str()),
            _ => return Err(Diagnostic::new("E507", "stdlib", "ชื่อชนิดทรัพยากรต้องเป็นข้อความ", "").with_span(None, span)),
        },
        _ => return Err(Diagnostic::new("E507", "stdlib", "ชื่อชนิดทรัพยากรต้องเป็นข้อความ", "").with_span(None, span)),
    };
    let opts = extract_options(vm, args, 2, "สร้าง", &["ลำดับปิด"], span)?;
    let priority = opt_int(vm, &opts, "ลำดับปิด", Some(60), false, "สร้าง", span)?.unwrap_or(60) as i32;
    let handle_id = vm.heap.next_handle_id();
    let res = ResourceObj {
        handle_id,
        kind_name,
        state: ResourceState::Open,
        close_priority: priority,
        closer: Some(args[1]),
        owner_scope_id: None,
    };
    let oid = vm.heap.alloc(HeapObject::Resource(res), span)?;
    vm.active_resources.push(oid);
    Ok(Value::Obj(oid))
}

fn value_contains_resource(vm: &Vm, val: Value, target: ObjId, depth: usize) -> bool {
    if depth > 64 {
        return false;
    }
    let Value::Obj(id) = val else { return false };
    if id == target {
        return true;
    }
    match vm.heap.get(id) {
        Some(HeapObject::List(items)) => items
            .iter()
            .any(|&v| value_contains_resource(vm, v, target, depth.saturating_add(1))),
        Some(HeapObject::Dict(d)) => d
            .entries
            .iter()
            .filter_map(|e| e.as_ref())
            .any(|e| value_contains_resource(vm, e.value, target, depth.saturating_add(1))),
        _ => false,
    }
}

fn fn_use_resource(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ใช้ทรัพยากร", args, 2, 2, span)?;
    let rid = require_resource_id(vm, args[0], "ใช้ทรัพยากร", span)?;
    if let Some(HeapObject::Resource(r)) = vm.heap.get(rid) {
        r.ensure_usable(span)?;
    }
    if let Some(HeapObject::Resource(r)) = vm.heap.get_mut(rid) {
        r.state = ResourceState::InUse;
    }
    let body_res = vm.call_value(args[1], &[args[0]], span, host);
    // Transition InUse -> Open before closing
    if let Some(HeapObject::Resource(r)) = vm.heap.get_mut(rid) {
        if r.state == ResourceState::InUse {
            r.state = ResourceState::Open;
        }
    }
    let close_res = close_resource_obj(vm, host, rid, false, span);
    if let Err(e) = body_res {
        return Err(e);
    }
    if let Err(ce) = close_res {
        return Err(ce);
    }
    let ret_val = body_res.unwrap();
    // Reject escaping the scoped resource directly or inside list/dict (E534)
    if value_contains_resource(vm, ret_val, rid, 0) {
        return Err(Diagnostic::new(
            "E534",
            "stdlib",
            "ทรัพยากรหลุดออกนอกขอบเขตการใช้งานอย่างปลอดภัย (ห้ามส่งคืนทรัพยากรออกนอก ใช้ทรัพยากร)",
            "คืนค่าผลลัพธ์แทนตัวจับทรัพยากร",
        )
        .with_span(None, span)
        .with_meta("resource", "resource_escape_scope", false));
    }
    Ok(ret_val)
}

fn fn_open_scope(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เปิดขอบเขต", args, 1, 1, span)?;
    let before_ids: alloc::collections::BTreeSet<u64> = vm
        .active_resources
        .iter()
        .filter_map(|&oid| match vm.heap.get(oid) {
            Some(HeapObject::Resource(r))
                if matches!(r.state, ResourceState::Open | ResourceState::InUse) =>
            {
                Some(r.handle_id)
            }
            _ => None,
        })
        .collect();

    let body_res = vm.call_value(args[0], &[], span, host);

    // Collect open resources created within this scope and close in Priority-LIFO order
    let mut to_close: Vec<(i32, u64, ObjId)> = Vec::new();
    for &oid in &vm.active_resources {
        if let Some(HeapObject::Resource(r)) = vm.heap.get(oid) {
            if matches!(r.state, ResourceState::Open | ResourceState::InUse)
                && !before_ids.contains(&r.handle_id)
            {
                to_close.push((r.close_priority, r.handle_id, oid));
            }
        }
    }
    to_close.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| b.1.cmp(&a.1)));

    let mut first_close_err: Option<Diagnostic> = None;
    for (_, _, rid) in to_close {
        if let Err(e) = close_resource_obj(vm, host, rid, false, span) {
            if first_close_err.is_none() {
                first_close_err = Some(e);
            }
        }
    }
    // Prune closed resources from active_resources
    let heap_ref = &vm.heap;
    vm.active_resources.retain(|&oid| {
        matches!(
            heap_ref.get(oid),
            Some(HeapObject::Resource(r)) if matches!(r.state, ResourceState::Open | ResourceState::InUse)
        )
    });

    match (body_res, first_close_err) {
        (Err(e), _) => Err(e),
        (Ok(_), Some(ce)) => Err(ce),
        (Ok(v), None) => Ok(v),
    }
}

fn scope_register_resource(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 2 {
        return Err(Diagnostic::new("E304", "runtime", "ลงทะเบียน ต้องการ 1 ค่า (ทรัพยากร)", "").with_span(None, span));
    }
    let Value::Obj(scope_id) = args[0] else { unreachable!() };
    let rid = require_resource_id(vm, args[1], "ลงทะเบียน", span)?;
    let (prio, seq) = match vm.heap.get(rid) {
        Some(HeapObject::Resource(r)) => (r.close_priority, r.handle_id),
        _ => (60, 0),
    };
    if let Some(HeapObject::TaskScope(ts)) = vm.heap.get_mut(scope_id) {
        ts.arena.register(prio, seq, rid);
    }
    Ok(args[1])
}

fn fn_close(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ปิด", args, 1, 2, span)?;
    let rid = require_resource_id(vm, args[0], "ปิด", span)?;
    let opts = extract_options(vm, args, 1, "ปิด", &["เข้มงวด"], span)?;
    let strict = opt_bool(vm, &opts, "เข้มงวด", false, "ปิด", span)?;
    let closed_now = close_resource_obj(vm, host, rid, strict, span)?;
    Ok(Value::Bool(closed_now))
}

fn fn_state(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("สถานะ", args, 1, 1, span)?;
    let rid = require_resource_id(vm, args[0], "สถานะ", span)?;
    let st = match vm.heap.get(rid) {
        Some(HeapObject::Resource(r)) => r.state.as_thai_str(),
        _ => "CLOSED",
    };
    vm.alloc_str(String::from(st), span)
}

fn fn_is_open(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ยังไม่ปิด", args, 1, 1, span)?;
    let rid = require_resource_id(vm, args[0], "ยังไม่ปิด", span)?;
    let open = matches!(
        vm.heap.get(rid),
        Some(HeapObject::Resource(r)) if matches!(r.state, ResourceState::Open | ResourceState::InUse)
    );
    Ok(Value::Bool(open))
}

// =========================================================================
// Structured Concurrency Module `มาตรฐาน/พร้อมกัน` (Zero-New-Keyword, v2.0.0)
// =========================================================================

pub fn create_concurrency_module(vm: &mut Vm, span: SourceSpan) -> Result<ObjId, Diagnostic> {
    let mut exports = BTreeMap::new();
    exports.insert(String::from("เปิดขอบเขตงาน"), vm.register_builtin_fn_only("พร้อมกัน.เปิดขอบเขตงาน", fn_open_task_scope)?);
    vm.heap.alloc(
        HeapObject::Module(ModuleObj {
            name: String::from(MODULE_NAME_CONCURRENCY),
            exports,
            callable: None,
        }),
        span,
    )
}

fn fn_open_task_scope(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เปิดขอบเขตงาน", args, 1, 1, span)?;
    let scope_num = vm.heap.next_handle_id();
    let scope_id = vm.heap.alloc(HeapObject::TaskScope(TaskScopeObj::new(scope_num)), span)?;
    let m_spawn = vm.register_bound_builtin("ขอบเขตงาน.เริ่มงาน", ts_spawn, scope_id, span)?;
    let m_cancel = vm.register_bound_builtin("ขอบเขตงาน.ยกเลิก", ts_cancel, scope_id, span)?;
    let m_is_cancelled = vm.register_bound_builtin("ขอบเขตงาน.ถูกยกเลิก", ts_is_cancelled, scope_id, span)?;
    let m_reg = vm.register_bound_builtin("ขอบเขตงาน.ลงทะเบียนทรัพยากร", scope_register_resource, scope_id, span)?;

    let mut d = vm.heap.new_dict();
    d.insert(DictKey::from_str_nfc("เริ่มงาน"), m_spawn);
    d.insert(DictKey::from_str_nfc("ยกเลิก"), m_cancel);
    d.insert(DictKey::from_str_nfc("ถูกยกเลิก"), m_is_cancelled);
    d.insert(DictKey::from_str_nfc("ลงทะเบียนทรัพยากร"), m_reg);
    let dict_id = vm.heap.alloc(HeapObject::Dict(d), span)?;

    let body_res = vm.call_value(args[0], &[Value::Obj(dict_id)], span, host);

    // Step 1: If body failed, trigger cooperative cancellation across pending tasks
    if body_res.is_err() {
        if let Some(HeapObject::TaskScope(ts)) = vm.heap.get_mut(scope_id) {
            ts.request_cancel();
        }
    }

    // Step 2: Deterministically drain all non-cancelled child tasks (single-threaded cooperative scheduler)
    let pending_tasks: Vec<(usize, Value)> = match vm.heap.get(scope_id) {
        Some(HeapObject::TaskScope(ts)) => ts
            .tasks
            .iter()
            .enumerate()
            .filter(|(_, t)| t.status == TaskStatus::Pending)
            .map(|(idx, t)| (idx, t.callable))
            .collect(),
        _ => Vec::new(),
    };
    let mut results = Vec::new();
    for (idx, callable) in pending_tasks {
        let is_cancelled = matches!(vm.heap.get(scope_id), Some(HeapObject::TaskScope(ts)) if ts.cancelled);
        if is_cancelled {
            if let Some(HeapObject::TaskScope(ts)) = vm.heap.get_mut(scope_id) {
                ts.tasks[idx].status = TaskStatus::Cancelled;
            }
            continue;
        }
        match vm.call_value(callable, &[], span, host) {
            Ok(v) => {
                if let Some(HeapObject::TaskScope(ts)) = vm.heap.get_mut(scope_id) {
                    ts.tasks[idx].status = TaskStatus::Completed;
                    ts.tasks[idx].result = Some(v);
                }
                results.push(v);
            }
            Err(e) => {
                if let Some(HeapObject::TaskScope(ts)) = vm.heap.get_mut(scope_id) {
                    ts.tasks[idx].status = TaskStatus::Failed;
                    ts.tasks[idx].error = Some(e.clone());
                    ts.errors.push(e);
                    ts.request_cancel();
                }
            }
        }
    }

    // Step 3: Close TaskScope & release bound ResourceArena in strict LIFO priority order
    let (close_list, err_group) = match vm.heap.get_mut(scope_id) {
        Some(HeapObject::TaskScope(ts)) => {
            ts.closed = true;
            let cl = ts.arena.drain_close_order();
            let eg = ts.into_error_group(span);
            (cl, eg)
        }
        _ => (Vec::new(), None),
    };
    for rid in close_list {
        let _ = close_resource_obj(vm, host, rid, false, span);
    }

    if let Err(be) = body_res {
        return Err(be);
    }
    if let Some(eg) = err_group {
        return Err(eg);
    }
    let _ = ResourceArena::default();
    let oid = vm.heap.alloc(HeapObject::List(results), span)?;
    Ok(Value::Obj(oid))
}

fn ts_spawn(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    if args.len() != 2 {
        return Err(Diagnostic::new("E304", "runtime", "เริ่มงาน ต้องการฟังก์ชัน 1 ตัว", "").with_span(None, span));
    }
    let Value::Obj(scope_id) = args[0] else { unreachable!() };
    let task_id = vm.heap.next_handle_id();
    let closed = matches!(vm.heap.get(scope_id), Some(HeapObject::TaskScope(ts)) if ts.closed);
    if closed {
        return Err(Diagnostic::new(
            "E742",
            "runtime",
            "ไม่สามารถเริ่มงานย่อยหลังจากขอบเขตงาน (TaskScope) ปิดไปแล้ว",
            "เรียก เริ่มงาน ภายในบล็อก เปิดขอบเขตงาน(...) เท่านั้น",
        )
        .with_span(None, span)
        .with_meta("concurrency", "task_escape_scope", false));
    }
    if let Some(HeapObject::TaskScope(ts)) = vm.heap.get_mut(scope_id) {
        let status = if ts.cancelled { TaskStatus::Cancelled } else { TaskStatus::Pending };
        ts.tasks.push(StructuredTask {
            task_id,
            callable: args[1],
            status,
            result: None,
            error: None,
        });
    }
    Ok(Value::Int(task_id as i64))
}

fn ts_cancel(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], _span: SourceSpan) -> Result<Value, Diagnostic> {
    let Value::Obj(scope_id) = args[0] else { unreachable!() };
    if let Some(HeapObject::TaskScope(ts)) = vm.heap.get_mut(scope_id) {
        ts.request_cancel();
    }
    Ok(Value::Null)
}

fn ts_is_cancelled(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], _span: SourceSpan) -> Result<Value, Diagnostic> {
    let Value::Obj(scope_id) = args[0] else { unreachable!() };
    let c = matches!(vm.heap.get(scope_id), Some(HeapObject::TaskScope(ts)) if ts.cancelled);
    Ok(Value::Bool(c))
}
