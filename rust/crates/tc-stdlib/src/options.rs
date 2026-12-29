//! Strict option-dictionary extractor (`E507` on unknown keys or bad option value types).

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use tc_core::error::Diagnostic;
use tc_core::value::Value;
use tc_core::SourceSpan;
use tc_vm::dict::DictKey;
use tc_vm::heap::HeapObject;
use tc_vm::Vm;

pub fn e507(reason: String, span: SourceSpan) -> Diagnostic {
    Diagnostic::new(
        "E507",
        "stdlib",
        format!("พารามิเตอร์หรือตัวเลือกของไลบรารีมาตรฐานไม่ถูกต้อง ({})", reason),
        "ตรวจสอบชื่อคีย์และชนิดค่าในพจนานุกรมตัวเลือก โหมดปัดเศษ (HALF_UP/HALF_EVEN) หรือช่วงตัวเลขที่อนุญาต",
    )
    .with_span(None, span)
}

pub fn check_arity_range(
    fn_name: &str,
    args: &[Value],
    min: usize,
    max: usize,
    span: SourceSpan,
) -> Result<(), Diagnostic> {
    if args.len() < min || args.len() > max {
        return Err(Diagnostic::new(
            "E304",
            "runtime",
            format!("ฟังก์ชัน \"{}\" ต้องการ {}–{} ค่า แต่ได้รับ {} ค่า", fn_name, min, max, args.len()),
            format!("ส่งอาร์กิวเมนต์ให้ถูกต้อง ({}–{} ค่า)", min, max),
        )
        .with_span(None, span));
    }
    Ok(())
}

pub fn extract_options(
    vm: &Vm,
    args: &[Value],
    opt_index: usize,
    fn_name: &str,
    allowed_keys: &[&str],
    span: SourceSpan,
) -> Result<BTreeMap<String, Value>, Diagnostic> {
    let mut out = BTreeMap::new();
    let Some(&val) = args.get(opt_index) else {
        return Ok(out);
    };
    if val.is_null() {
        return Ok(out);
    }
    let Value::Obj(id) = val else {
        return Err(e507(
            format!("ตัวเลือกของฟังก์ชัน \"{}\" ต้องเป็นพจนานุกรม แต่ได้รับชนิด \"{}\"", fn_name, vm.heap.type_name_th(val)),
            span,
        ));
    };
    let Some(HeapObject::Dict(d)) = vm.heap.get(id) else {
        return Err(e507(
            format!("ตัวเลือกของฟังก์ชัน \"{}\" ต้องเป็นพจนานุกรม แต่ได้รับชนิด \"{}\"", fn_name, vm.heap.type_name_th(val)),
            span,
        ));
    };
    for e in d.iter_live() {
        let DictKey::Str(k) = &e.key else {
            return Err(e507(
                format!("คีย์ตัวเลือกของฟังก์ชัน \"{}\" ต้องเป็นข้อความเท่านั้น", fn_name),
                span,
            ));
        };
        if !allowed_keys.contains(&k.as_str()) {
            return Err(e507(
                format!("ไม่รู้จักคีย์ตัวเลือก \"{}\" ในฟังก์ชัน \"{}\"", k, fn_name),
                span,
            ));
        }
        out.insert(k.clone(), e.value);
    }
    Ok(out)
}

pub fn opt_bool(
    vm: &Vm,
    opts: &BTreeMap<String, Value>,
    key: &str,
    default: bool,
    fn_name: &str,
    span: SourceSpan,
) -> Result<bool, Diagnostic> {
    let Some(&v) = opts.get(key) else {
        return Ok(default);
    };
    match v {
        Value::Bool(b) => Ok(b),
        _ => Err(e507(
            format!("ตัวเลือก \"{}\" ของฟังก์ชัน \"{}\" ต้องเป็นตรรกะ (จริง/เท็จ) แต่ได้รับ \"{}\"", key, fn_name, vm.heap.type_name_th(v)),
            span,
        )),
    }
}

pub fn opt_str(
    vm: &Vm,
    opts: &BTreeMap<String, Value>,
    key: &str,
    default: Option<&str>,
    allow_null: bool,
    fn_name: &str,
    span: SourceSpan,
) -> Result<Option<String>, Diagnostic> {
    let Some(&v) = opts.get(key) else {
        return Ok(default.map(String::from));
    };
    if v.is_null() && allow_null {
        return Ok(None);
    }
    if let Value::Obj(id) = v {
        if let Some(HeapObject::Str(s)) = vm.heap.get(id) {
            return Ok(Some(String::from(s.as_str())));
        }
    }
    Err(e507(
        format!("ตัวเลือก \"{}\" ของฟังก์ชัน \"{}\" ต้องเป็นข้อความ แต่ได้รับ \"{}\"", key, fn_name, vm.heap.type_name_th(v)),
        span,
    ))
}

pub fn opt_int(
    vm: &Vm,
    opts: &BTreeMap<String, Value>,
    key: &str,
    default: Option<i64>,
    allow_null: bool,
    fn_name: &str,
    span: SourceSpan,
) -> Result<Option<i64>, Diagnostic> {
    let Some(&v) = opts.get(key) else {
        return Ok(default);
    };
    if v.is_null() && allow_null {
        return Ok(None);
    }
    match v {
        Value::Int(n) => Ok(Some(n)),
        _ => Err(e507(
            format!("ตัวเลือก \"{}\" ของฟังก์ชัน \"{}\" ต้องเป็นจำนวนเต็ม แต่ได้รับ \"{}\"", key, fn_name, vm.heap.type_name_th(v)),
            span,
        )),
    }
}
