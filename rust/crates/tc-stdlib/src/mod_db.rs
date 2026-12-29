//! Built-in module `มาตรฐาน/ฐานข้อมูล` (11 functions: SQLite via `HostEnv::db_exec`,
//! Thai Collation `ver=1`/`ver=2`, and Exact Decimal Sort Key).

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::host::{DbOp, DbResult, DbValue, HostEnv};
use tc_core::value::{ObjId, Value};
use tc_core::SourceSpan;
use tc_decimal::baht::decimal_sort_key;
use tc_vm::dict::DictKey;
use tc_vm::heap::{HeapObject, ModuleObj};
use tc_vm::resource::{ResourceObj, ResourceState};
use tc_vm::Vm;

use crate::collation::{thai_sort_key, COLLATION_VER_1};
use crate::options::{check_arity_range, extract_options, opt_bool, opt_int};

pub const MODULE_NAME_DB: &str = "มาตรฐาน/ฐานข้อมูล";

fn e55x(code: &str, reason: String, rkey: &str, span: SourceSpan) -> Diagnostic {
    Diagnostic::new(code, "stdlib", reason, "ตรวจสอบคำสั่ง SQL พารามิเตอร์ และสถานะตัวจับฐานข้อมูล")
        .with_span(None, span)
        .with_meta("database", rkey, matches!(code, "E551" | "E554" | "E560"))
}

fn require_db_handle(vm: &Vm, v: Value, fn_name: &str, span: SourceSpan) -> Result<(ObjId, u64), Diagnostic> {
    let Value::Obj(id) = v else {
        return Err(e55x("E550", format!("ฟังก์ชัน \"{}\" ต้องการตัวจับฐานข้อมูล (ทรัพยากร)", fn_name), "expected_db_handle", span));
    };
    let Some(HeapObject::Resource(r)) = vm.heap.get(id) else {
        return Err(e55x("E550", format!("ฟังก์ชัน \"{}\" ต้องการตัวจับฐานข้อมูล (ทรัพยากร)", fn_name), "expected_db_handle", span));
    };
    r.ensure_usable(span)?;
    Ok((id, r.handle_id))
}

fn value_to_db(vm: &Vm, v: Value, span: SourceSpan) -> Result<DbValue, Diagnostic> {
    match v {
        Value::Null => Ok(DbValue::Null),
        Value::Bool(_) => Err(e55x("E556", String::from("พารามิเตอร์ SQLite ห้ามใช้ชนิด ตรรกะ (แยกจากตัวเลขเด็ดขาด)"), "bool_param_forbidden", span)),
        Value::Int(n) => Ok(DbValue::Int(n)),
        Value::Float(f) => {
            if !f.is_finite() {
                return Err(e55x("E556", String::from("พารามิเตอร์ SQLite ห้ามใช้ NaN/Infinity"), "non_finite_param", span));
            }
            Ok(DbValue::Float(f))
        }
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => {
                if s.as_str().contains('\0') {
                    return Err(e55x("E556", String::from("พารามิเตอร์ข้อความ SQLite ห้ามมี NUL byte"), "nul_in_param", span));
                }
                Ok(DbValue::Text(String::from(s.as_str())))
            }
            Some(HeapObject::Bytes(b)) => Ok(DbValue::Blob(b.clone())),
            _ => Err(e55x("E556", format!("ชนิดพารามิเตอร์ \"{}\" ไม่รองรับใน SQLite", vm.heap.type_name_th(v)), "unsupported_param_type", span)),
        },
    }
}

fn db_to_value(vm: &mut Vm, dv: DbValue, span: SourceSpan) -> Result<Value, Diagnostic> {
    match dv {
        DbValue::Null => Ok(Value::Null),
        DbValue::Int(n) => Ok(Value::Int(n)),
        DbValue::Float(f) => Ok(Value::from_finite_float(f).unwrap_or(Value::Float(0.0))),
        DbValue::Text(s) => vm.alloc_str(s, span),
        DbValue::Blob(b) => {
            let oid = vm.heap.alloc(HeapObject::Bytes(b), span)?;
            Ok(Value::Obj(oid))
        }
    }
}

fn extract_sql_params(vm: &Vm, arg: Option<Value>, span: SourceSpan) -> Result<Vec<DbValue>, Diagnostic> {
    let Some(v) = arg else {
        return Ok(Vec::new());
    };
    if v.is_null() {
        return Ok(Vec::new());
    }
    let Value::Obj(id) = v else {
        return Err(e55x("E556", String::from("พารามิเตอร์ SQL ต้องเป็นรายการ"), "params_must_be_list", span));
    };
    let Some(HeapObject::List(items)) = vm.heap.get(id) else {
        return Err(e55x("E556", String::from("พารามิเตอร์ SQL ต้องเป็นรายการ"), "params_must_be_list", span));
    };
    let mut out = Vec::with_capacity(items.len());
    for &it in items {
        out.push(value_to_db(vm, it, span)?);
    }
    Ok(out)
}

pub fn create_db_module(vm: &mut Vm, span: SourceSpan) -> Result<ObjId, Diagnostic> {
    let mut exports = BTreeMap::new();
    exports.insert(String::from("เปิด"), vm.register_builtin_fn_only("ฐานข้อมูล.เปิด", fn_open)?);
    exports.insert(String::from("ปิด"), vm.register_builtin_fn_only("ฐานข้อมูล.ปิด", fn_close)?);
    exports.insert(String::from("คำสั่ง"), vm.register_builtin_fn_only("ฐานข้อมูล.คำสั่ง", fn_exec)?);
    exports.insert(String::from("สอบถาม"), vm.register_builtin_fn_only("ฐานข้อมูล.สอบถาม", fn_query)?);
    exports.insert(String::from("สอบถามแถวเดียว"), vm.register_builtin_fn_only("ฐานข้อมูล.สอบถามแถวเดียว", fn_query_one)?);
    exports.insert(String::from("ทำในทรานแซกชัน"), vm.register_builtin_fn_only("ฐานข้อมูล.ทำในทรานแซกชัน", fn_tx)?);
    exports.insert(String::from("สำรองฐานข้อมูล"), vm.register_builtin_fn_only("ฐานข้อมูล.สำรองฐานข้อมูล", fn_backup)?);
    exports.insert(String::from("ตรวจความสมบูรณ์"), vm.register_builtin_fn_only("ฐานข้อมูล.ตรวจความสมบูรณ์", fn_integrity)?);
    exports.insert(String::from("สร้างคีย์เรียงไทย"), vm.register_builtin_fn_only("ฐานข้อมูล.สร้างคีย์เรียงไทย", fn_thai_key)?);
    exports.insert(String::from("สร้างคีย์ตัวเลขแม่นยำ"), vm.register_builtin_fn_only("ฐานข้อมูล.สร้างคีย์ตัวเลขแม่นยำ", fn_dec_key)?);
    exports.insert(String::from("โหมดบันทึก"), vm.register_builtin_fn_only("ฐานข้อมูล.โหมดบันทึก", fn_journal_mode)?);

    vm.heap.alloc(
        HeapObject::Module(ModuleObj {
            name: String::from(MODULE_NAME_DB),
            exports,
            callable: None,
        }),
        span,
    )
}

fn fn_open(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("เปิด", args, 1, 2, span)?;
    let path = match args[0] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str()),
            _ => return Err(e55x("E550", String::from("เส้นทางฐานข้อมูลต้องเป็นข้อความ"), "db_path_not_str", span)),
        },
        _ => return Err(e55x("E550", String::from("เส้นทางฐานข้อมูลต้องเป็นข้อความ"), "db_path_not_str", span)),
    };
    let opts = extract_options(vm, args, 1, "เปิด", &["อ่านอย่างเดียว", "โหมดคลาวด์", "หมดเวลาล็อก_มิลลิวินาที"], span)?;
    let read_only = opt_bool(vm, &opts, "อ่านอย่างเดียว", false, "เปิด", span)?;
    let cloud_mode = opt_bool(vm, &opts, "โหมดคลาวด์", false, "เปิด", span)?;
    let busy_timeout = opt_int(vm, &opts, "หมดเวลาล็อก_มิลลิวินาที", Some(5000), false, "เปิด", span)?.unwrap_or(5000).max(0) as u64;

    let handle_id = match host.db_exec(DbOp::Open { path, read_only, cloud_mode, busy_timeout_ms: busy_timeout })? {
        DbResult::Handle(h) => h,
        _ => return Err(e55x("E550", String::from("เปิดฐานข้อมูลไม่สำเร็จ"), "db_open_failed", span)),
    };
    let oid = vm.heap.alloc(
        HeapObject::Resource(ResourceObj {
            handle_id,
            kind_name: String::from("ฐานข้อมูล"),
            state: ResourceState::Open,
            close_priority: 30,
            closer: None,
            owner_scope_id: None,
        }),
        span,
    )?;
    Ok(Value::Obj(oid))
}

fn fn_close(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ปิด", args, 1, 2, span)?;
    let opts = extract_options(vm, args, 1, "ปิด", &["เข้มงวด"], span)?;
    let strict = opt_bool(vm, &opts, "เข้มงวด", false, "ปิด", span)?;
    let Value::Obj(rid) = args[0] else {
        return Err(e55x("E550", String::from("ปิด ต้องการตัวจับฐานข้อมูล"), "expected_db_handle", span));
    };
    let (state, handle_id) = match vm.heap.get(rid) {
        Some(HeapObject::Resource(r)) => (r.state, r.handle_id),
        _ => return Err(e55x("E550", String::from("ปิด ต้องการตัวจับฐานข้อมูล"), "expected_db_handle", span)),
    };
    if state == ResourceState::Closed {
        if strict {
            return Err(Diagnostic::new("E531", "stdlib", "ทรัพยากรฐานข้อมูลถูกปิดไปแล้ว", "").with_span(None, span));
        }
        return Ok(Value::Bool(false));
    }
    host.db_exec(DbOp::Close { handle_id })?;
    if let Some(HeapObject::Resource(r)) = vm.heap.get_mut(rid) {
        r.state = ResourceState::Closed;
    }
    Ok(Value::Bool(true))
}

fn fn_exec(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("คำสั่ง", args, 2, 3, span)?;
    let (_, handle_id) = require_db_handle(vm, args[0], "คำสั่ง", span)?;
    let sql = match args[1] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str()),
            _ => return Err(e55x("E552", String::from("คำสั่ง SQL ต้องเป็นข้อความ"), "sql_not_str", span)),
        },
        _ => return Err(e55x("E552", String::from("คำสั่ง SQL ต้องเป็นข้อความ"), "sql_not_str", span)),
    };
    let params = extract_sql_params(vm, args.get(2).copied(), span)?;
    match host.db_exec(DbOp::Execute { handle_id, sql, params })? {
        DbResult::Changes(n) => Ok(Value::Int(n as i64)),
        _ => Ok(Value::Int(0)),
    }
}

fn rows_to_thai_list(vm: &mut Vm, columns: Vec<String>, rows: Vec<Vec<DbValue>>, span: SourceSpan) -> Result<Value, Diagnostic> {
    // Detect duplicate column names -> E558
    let mut seen = alloc::collections::BTreeSet::new();
    for c in &columns {
        if !seen.insert(c.as_str()) {
            return Err(e55x("E558", format!("พบชื่อคอลัมน์ซ้ำ \"{}\" ในผลลัพธ์ SELECT (ให้ใช้ AS ตั้งชื่อแฝง)", c), "dup_column_name", span));
        }
    }
    let mut out_rows = Vec::with_capacity(rows.len());
    for row in rows {
        let mut d = vm.heap.new_dict();
        for (col, cell) in columns.iter().zip(row.into_iter()) {
            let v = db_to_value(vm, cell, span)?;
            d.insert(DictKey::from_str_nfc(col), v);
        }
        let oid = vm.heap.alloc(HeapObject::Dict(d), span)?;
        out_rows.push(Value::Obj(oid));
    }
    let list_id = vm.heap.alloc(HeapObject::List(out_rows), span)?;
    Ok(Value::Obj(list_id))
}

fn fn_query(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("สอบถาม", args, 2, 3, span)?;
    let (_, handle_id) = require_db_handle(vm, args[0], "สอบถาม", span)?;
    let sql = match args[1] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str()),
            _ => return Err(e55x("E552", String::from("คำสั่ง SQL ต้องเป็นข้อความ"), "sql_not_str", span)),
        },
        _ => return Err(e55x("E552", String::from("คำสั่ง SQL ต้องเป็นข้อความ"), "sql_not_str", span)),
    };
    let params = extract_sql_params(vm, args.get(2).copied(), span)?;
    match host.db_exec(DbOp::Query { handle_id, sql, params })? {
        DbResult::Rows { columns, rows } => rows_to_thai_list(vm, columns, rows, span),
        _ => {
            let oid = vm.heap.alloc(HeapObject::List(Vec::new()), span)?;
            Ok(Value::Obj(oid))
        }
    }
}

fn fn_query_one(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("สอบถามแถวเดียว", args, 2, 3, span)?;
    let list_val = fn_query(vm, host, args, span)?;
    if let Value::Obj(id) = list_val {
        if let Some(HeapObject::List(items)) = vm.heap.get(id) {
            return Ok(items.first().copied().unwrap_or(Value::Null));
        }
    }
    Ok(Value::Null)
}

fn fn_tx(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ทำในทรานแซกชัน", args, 2, 2, span)?;
    let (_, handle_id) = require_db_handle(vm, args[0], "ทำในทรานแซกชัน", span)?;
    host.db_exec(DbOp::Execute { handle_id, sql: String::from("BEGIN IMMEDIATE"), params: Vec::new() })?;
    match vm.call_value(args[1], &[args[0]], span, host) {
        Ok(v) => {
            host.db_exec(DbOp::Execute { handle_id, sql: String::from("COMMIT"), params: Vec::new() })?;
            Ok(v)
        }
        Err(e) => {
            let _ = host.db_exec(DbOp::Execute { handle_id, sql: String::from("ROLLBACK"), params: Vec::new() });
            Err(e)
        }
    }
}

fn fn_backup(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("สำรองฐานข้อมูล", args, 2, 2, span)?;
    let (_, handle_id) = require_db_handle(vm, args[0], "สำรองฐานข้อมูล", span)?;
    let dest_path = match args[1] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str()),
            _ => return Err(e55x("E550", String::from("ปลายทางสำรองต้องเป็นข้อความ"), "backup_path_not_str", span)),
        },
        _ => return Err(e55x("E550", String::from("ปลายทางสำรองต้องเป็นข้อความ"), "backup_path_not_str", span)),
    };
    match host.db_exec(DbOp::Backup { handle_id, dest_path })? {
        DbResult::Text(t) => vm.alloc_str(t, span),
        _ => Ok(Value::Null),
    }
}

fn fn_integrity(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("ตรวจความสมบูรณ์", args, 1, 1, span)?;
    let (_, handle_id) = require_db_handle(vm, args[0], "ตรวจความสมบูรณ์", span)?;
    match host.db_exec(DbOp::IntegrityCheck { handle_id })? {
        DbResult::Text(t) => vm.alloc_str(t, span),
        DbResult::Bool(b) => vm.alloc_str(String::from(if b { "ok" } else { "error" }), span),
        _ => vm.alloc_str(String::from("unknown"), span),
    }
}

fn fn_thai_key(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("สร้างคีย์เรียงไทย", args, 1, 2, span)?;
    let text = match args[0] {
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str()),
            _ => return Err(e55x("E556", String::from("สร้างคีย์เรียงไทย ต้องรับข้อความ"), "thai_key_not_str", span)),
        },
        _ => return Err(e55x("E556", String::from("สร้างคีย์เรียงไทย ต้องรับข้อความ"), "thai_key_not_str", span)),
    };
    let opts = extract_options(vm, args, 1, "สร้างคีย์เรียงไทย", &["รุ่น"], span)?;
    let ver = opt_int(vm, &opts, "รุ่น", Some(COLLATION_VER_1), false, "สร้างคีย์เรียงไทย", span)?.unwrap_or(COLLATION_VER_1);
    let key = thai_sort_key(&text, ver).map_err(|msg| e55x("E561", msg, "collation_ver_mismatch", span))?;
    let oid = vm.heap.alloc(HeapObject::Bytes(key), span)?;
    Ok(Value::Obj(oid))
}

fn fn_dec_key(vm: &mut Vm, _h: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("สร้างคีย์ตัวเลขแม่นยำ", args, 1, 1, span)?;
    let raw = match args[0] {
        Value::Int(n) => alloc::format!("{}", n),
        Value::Obj(id) => match vm.heap.get(id) {
            Some(HeapObject::Str(s)) => String::from(s.as_str()),
            Some(HeapObject::BigInt(bi)) => bi.to_decimal_string(200).unwrap_or_default(),
            _ => return Err(e55x("E556", String::from("สร้างคีย์ตัวเลขแม่นยำ ต้องรับข้อความหรือจำนวนเต็ม"), "dec_key_bad_type", span)),
        },
        _ => return Err(e55x("E556", String::from("สร้างคีย์ตัวเลขแม่นยำ ต้องรับข้อความหรือจำนวนเต็ม"), "dec_key_bad_type", span)),
    };
    let key = decimal_sort_key(&raw).map_err(|msg| e55x("E556", msg, "dec_key_invalid", span))?;
    let oid = vm.heap.alloc(HeapObject::Bytes(key), span)?;
    Ok(Value::Obj(oid))
}

fn fn_journal_mode(vm: &mut Vm, host: &mut dyn HostEnv, args: &[Value], span: SourceSpan) -> Result<Value, Diagnostic> {
    check_arity_range("โหมดบันทึก", args, 1, 1, span)?;
    let (_, handle_id) = require_db_handle(vm, args[0], "โหมดบันทึก", span)?;
    match host.db_exec(DbOp::JournalMode { handle_id })? {
        DbResult::Text(t) => vm.alloc_str(t, span),
        _ => vm.alloc_str(String::from("memory"), span),
    }
}
