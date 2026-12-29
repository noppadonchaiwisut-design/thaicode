//! Indexed Slot-Arena Heap + STW Tri-Color Mark-Sweep GC (`#![forbid(unsafe_code)]`, ZERO `RefCell`).
//! Also implements cycle-safe DFS Bisimulation equality (D-10) and Thai value formatting.

use alloc::collections::{BTreeMap, BTreeSet};
use alloc::format;
use alloc::string::{String, ToString};
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::value::{ObjId, Value};
use tc_core::SourceSpan;

use crate::bigint::SignedBigInt;
use crate::dict::{DictKey, ThaiDict};
use crate::resource::{ResourceObj, TaskScopeObj};
use crate::string::ThaiString;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum GcColor {
    White,
    Gray,
    Black,
}

#[derive(Debug, Clone)]
pub enum UpvalueObj {
    Open { stack_slot: usize },
    Closed(Value),
}

#[derive(Debug, Clone)]
pub struct ClosureObj {
    pub proto_idx: usize,
    pub upvalues: Vec<ObjId>,
    pub decl_file: Option<String>,
    pub env_id: usize,
}

#[derive(Debug, Clone)]
pub struct ModuleObj {
    pub name: String,
    pub exports: BTreeMap<String, Value>,
    pub callable: Option<u16>, // Supports callable module `ทดสอบ(...)` (v1.2.0)!
}

#[derive(Debug, Clone)]
pub enum HeapObject {
    BigInt(SignedBigInt),
    Str(ThaiString),
    Bytes(Vec<u8>),
    List(Vec<Value>),
    Dict(ThaiDict),
    Closure(ClosureObj),
    Builtin(u16),
    BoundBuiltin { id: u16, state: ObjId },
    Module(ModuleObj),
    Resource(ResourceObj),
    Upvalue(UpvalueObj),
    TaskScope(TaskScopeObj),
}

impl HeapObject {
    pub fn approx_bytes(&self) -> usize {
        match self {
            Self::BigInt(b) => 32usize.saturating_add(b.limbs.len().saturating_mul(4)),
            Self::Str(s) => 48usize.saturating_add(s.len_bytes()),
            Self::Bytes(b) => 32usize.saturating_add(b.len()),
            Self::List(v) => 32usize.saturating_add(v.len().saturating_mul(16)),
            Self::Dict(d) => 64usize.saturating_add(d.entries.len().saturating_mul(40)),
            Self::Closure(c) => 48usize.saturating_add(c.upvalues.len().saturating_mul(8)),
            Self::Builtin(_) => 16,
            Self::BoundBuiltin { .. } => 24,
            Self::Module(m) => 64usize.saturating_add(m.exports.len().saturating_mul(48)),
            Self::Resource(_) => 64,
            Self::Upvalue(_) => 24,
            Self::TaskScope(ts) => 64usize.saturating_add(ts.tasks.len().saturating_mul(48)),
        }
    }
}

#[derive(Debug, Clone)]
struct Slot {
    generation: u32,
    color: GcColor,
    obj: Option<HeapObject>,
    bytes: usize,
}

#[derive(Debug)]
pub struct GcHeap {
    slots: Vec<Slot>,
    free_list: Vec<u32>,
    pub live_bytes: usize,
    pub max_heap_bytes: usize,
    pub next_gc_threshold: usize,
    pub gc_collections: u64,
    next_handle_id: u64,
    sip_seed0: u64,
    sip_seed1: u64,
}

impl GcHeap {
    pub fn new(max_heap_bytes: usize) -> Self {
        Self {
            slots: Vec::new(),
            free_list: Vec::new(),
            live_bytes: 0,
            max_heap_bytes: max_heap_bytes.max(64 * 1024),
            next_gc_threshold: (4 * 1024 * 1024).min(max_heap_bytes / 2).max(64 * 1024),
            gc_collections: 0,
            next_handle_id: 1,
            sip_seed0: 0x5468_6169_436F_6465,
            sip_seed1: 0x7632_2E30_2E30_5253,
        }
    }

    pub fn next_handle_id(&mut self) -> u64 {
        let id = self.next_handle_id;
        self.next_handle_id = self.next_handle_id.saturating_add(1);
        id
    }

    pub fn new_dict(&self) -> ThaiDict {
        ThaiDict::new(self.sip_seed0, self.sip_seed1)
    }

    pub fn alloc(&mut self, obj: HeapObject, span: SourceSpan) -> Result<ObjId, Diagnostic> {
        let bytes = obj.approx_bytes();
        let projected = self.live_bytes.saturating_add(bytes);
        if projected > self.max_heap_bytes {
            return Err(Diagnostic::new(
                "E702",
                "runtime",
                format!(
                    "หน่วยความจำ VM เกินเพดานสูงสุด ({} > {} ไบต์)",
                    projected, self.max_heap_bytes
                ),
                "ลดขนาดโครงสร้างข้อมูลหรือแบ่งการประมวลผลเป็นชุดย่อย",
            )
            .with_span(None, span)
            .with_meta("vm_runtime", "heap_budget_exceeded", false));
        }

        self.live_bytes = projected;
        if let Some(idx) = self.free_list.pop() {
            let slot = &mut self.slots[idx as usize];
            slot.generation = slot.generation.wrapping_add(1).max(1);
            slot.color = GcColor::White;
            slot.obj = Some(obj);
            slot.bytes = bytes;
            Ok(ObjId::new(idx, slot.generation))
        } else {
            let idx = u32::try_from(self.slots.len()).map_err(|_| {
                Diagnostic::new("E702", "runtime", "จำนวนออบเจ็กต์ใน VM Heap เต็ม", "ลดจำนวนออบเจ็กต์")
                    .with_span(None, span)
            })?;
            self.slots.push(Slot {
                generation: 1,
                color: GcColor::White,
                obj: Some(obj),
                bytes,
            });
            Ok(ObjId::new(idx, 1))
        }
    }

    #[inline]
    pub fn get(&self, id: ObjId) -> Option<&HeapObject> {
        let slot = self.slots.get(id.index as usize)?;
        if slot.generation == id.generation {
            slot.obj.as_ref()
        } else {
            None
        }
    }

    #[inline]
    pub fn get_mut(&mut self, id: ObjId) -> Option<&mut HeapObject> {
        let slot = self.slots.get_mut(id.index as usize)?;
        if slot.generation == id.generation {
            slot.obj.as_mut()
        } else {
            None
        }
    }

    pub fn should_collect(&self) -> bool {
        self.live_bytes >= self.next_gc_threshold
    }

    /// Stop-The-World Tri-Color Mark-Sweep GC over explicit root `ObjId`s (iterative gray stack!).
    pub fn collect(&mut self, roots: &[ObjId]) {
        for slot in &mut self.slots {
            slot.color = GcColor::White;
        }
        let mut gray: Vec<ObjId> = Vec::with_capacity(roots.len());
        for &r in roots {
            if let Some(slot) = self.slots.get_mut(r.index as usize) {
                if slot.generation == r.generation && slot.obj.is_some() && slot.color == GcColor::White {
                    slot.color = GcColor::Gray;
                    gray.push(r);
                }
            }
        }

        let mut children_buf: Vec<ObjId> = Vec::new();
        while let Some(id) = gray.pop() {
            children_buf.clear();
            if let Some(slot) = self.slots.get(id.index as usize) {
                if slot.generation == id.generation {
                    if let Some(obj) = &slot.obj {
                        trace_object_children(obj, &mut children_buf);
                    }
                }
            }
            if let Some(slot) = self.slots.get_mut(id.index as usize) {
                slot.color = GcColor::Black;
            }
            for &child in &children_buf {
                if let Some(cslot) = self.slots.get_mut(child.index as usize) {
                    if cslot.generation == child.generation
                        && cslot.obj.is_some()
                        && cslot.color == GcColor::White
                    {
                        cslot.color = GcColor::Gray;
                        gray.push(child);
                    }
                }
            }
        }

        // Sweep white slots
        let mut new_live = 0usize;
        for (idx, slot) in self.slots.iter_mut().enumerate() {
            if slot.obj.is_some() {
                if slot.color == GcColor::White {
                    slot.obj = None;
                    slot.bytes = 0;
                    self.free_list.push(idx as u32);
                } else {
                    new_live = new_live.saturating_add(slot.bytes);
                }
            }
        }
        self.live_bytes = new_live;
        self.gc_collections = self.gc_collections.saturating_add(1);
        self.next_gc_threshold = new_live.saturating_mul(2).max(256 * 1024).min(self.max_heap_bytes);
    }

    pub fn type_name_th(&self, val: Value) -> &'static str {
        match val {
            Value::Null => "ว่าง",
            Value::Bool(_) => "ตรรกะ",
            Value::Int(_) | Value::Float(_) => "ตัวเลข",
            Value::Obj(id) => match self.get(id) {
                Some(HeapObject::BigInt(_)) => "ตัวเลข",
                Some(HeapObject::Str(_)) => "ข้อความ",
                Some(HeapObject::Bytes(_)) => "ไบต์",
                Some(HeapObject::List(_)) => "รายการ",
                Some(HeapObject::Dict(_)) => "พจนานุกรม",
                Some(HeapObject::Closure(_) | HeapObject::Builtin(_) | HeapObject::BoundBuiltin { .. }) => "ฟังก์ชัน",
                Some(HeapObject::Module(_)) => "โมดูล",
                Some(HeapObject::Resource(_) | HeapObject::TaskScope(_)) => "ทรัพยากร",
                _ => "ว่าง",
            },
        }
    }

    pub fn is_truthy(&self, val: Value) -> bool {
        // Spec: ONLY `ว่าง` (Null) and `เท็จ` (Bool(false)) are falsy! `0`, `""`, `[]`, `{}` are truthy!
        !matches!(val, Value::Null | Value::Bool(false))
    }

    /// Cycle-safe structural equality via DFS Bisimulation pair tracking (D-10).
    pub fn values_equal(&self, a: Value, b: Value) -> bool {
        let mut seen: BTreeSet<(u32, u32)> = BTreeSet::new();
        self.values_equal_inner(a, b, &mut seen)
    }

    fn values_equal_inner(&self, a: Value, b: Value, seen: &mut BTreeSet<(u32, u32)>) -> bool {
        match (a, b) {
            (Value::Null, Value::Null) => true,
            (Value::Bool(x), Value::Bool(y)) => x == y,
            (Value::Int(x), Value::Int(y)) => x == y,
            (Value::Float(x), Value::Float(y)) => x == y,
            (Value::Int(i), Value::Float(f)) | (Value::Float(f), Value::Int(i)) => {
                if !f.is_finite() || f < (i64::MIN as f64) || f >= 9_223_372_036_854_775_808.0 {
                    false
                } else {
                    let fi = f as i64;
                    (fi as f64) == f && fi == i
                }
            }
            (Value::Int(i), Value::Obj(id)) | (Value::Obj(id), Value::Int(i)) => {
                if let Some(HeapObject::BigInt(bi)) = self.get(id) {
                    bi.to_i64() == Some(i)
                } else {
                    false
                }
            }
            (Value::Float(f), Value::Obj(id)) | (Value::Obj(id), Value::Float(f)) => {
                if let Some(HeapObject::BigInt(bi)) = self.get(id) {
                    bi.to_f64() == f
                } else {
                    false
                }
            }
            (Value::Obj(id1), Value::Obj(id2)) => {
                if id1 == id2 {
                    return true;
                }
                let pair = (id1.index, id2.index);
                if seen.contains(&pair) {
                    return true;
                }
                match (self.get(id1), self.get(id2)) {
                    (Some(HeapObject::BigInt(x)), Some(HeapObject::BigInt(y))) => x == y,
                    (Some(HeapObject::Str(x)), Some(HeapObject::Str(y))) => x.as_str() == y.as_str(),
                    (Some(HeapObject::Bytes(x)), Some(HeapObject::Bytes(y))) => x == y,
                    (Some(HeapObject::List(xs)), Some(HeapObject::List(ys))) => {
                        if xs.len() != ys.len() {
                            return false;
                        }
                        seen.insert(pair);
                        let eq = xs
                            .iter()
                            .zip(ys.iter())
                            .all(|(&x, &y)| self.values_equal_inner(x, y, seen));
                        seen.remove(&pair);
                        eq
                    }
                    (Some(HeapObject::Dict(dx)), Some(HeapObject::Dict(dy))) => {
                        if dx.len() != dy.len() {
                            return false;
                        }
                        seen.insert(pair);
                        let mut eq = true;
                        for e in dx.iter_live() {
                            match dy.get(&e.key) {
                                Some(yv) => {
                                    if !self.values_equal_inner(e.value, yv, seen) {
                                        eq = false;
                                        break;
                                    }
                                }
                                None => {
                                    eq = false;
                                    break;
                                }
                            }
                        }
                        seen.remove(&pair);
                        eq
                    }
                    _ => false,
                }
            }
            _ => false,
        }
    }

    pub fn to_dict_key(&self, val: Value, span: SourceSpan) -> Result<DictKey, Diagnostic> {
        match val {
            Value::Null => Ok(DictKey::Null),
            Value::Bool(b) => Ok(DictKey::Bool(b)),
            Value::Int(i) => Ok(DictKey::Int(i)),
            Value::Float(f) => {
                if f.is_nan() {
                    return Err(Diagnostic::new(
                        "E302",
                        "runtime",
                        "ไม่สามารถใช้ค่า NaN เป็นคีย์ของ \"พจนานุกรม\" ได้",
                        "ใช้ข้อความ ตัวเลขปกติ ตรรกะ หรือ ว่าง เป็นคีย์แทน",
                    )
                    .with_span(None, span));
                }
                Ok(DictKey::from_finite_float(f))
            }
            Value::Obj(id) => match self.get(id) {
                Some(HeapObject::BigInt(bi)) => Ok(DictKey::from_bigint(bi.clone())),
                Some(HeapObject::Str(s)) => Ok(DictKey::from_str_nfc(s.as_str())),
                Some(HeapObject::Bytes(b)) => Ok(DictKey::Bytes(b.clone())),
                _ => Err(Diagnostic::new(
                    "E302",
                    "runtime",
                    format!(
                        "ไม่สามารถใช้ค่าชนิด \"{}\" เป็นคีย์ของ \"พจนานุกรม\" ได้",
                        self.type_name_th(val)
                    ),
                    "คีย์ของพจนานุกรมต้องเป็นชนิด \"ข้อความ\", \"ตัวเลข\", \"ตรรกะ\", \"ไบต์\", หรือ \"ว่าง\" เท่านั้น",
                )
                .with_span(None, span)),
            },
        }
    }

    /// Cycle-safe Thai value formatter matching `environment.py::format_value` 1:1.
    pub fn format_value(&self, val: Value, in_container: bool, span: SourceSpan) -> Result<String, Diagnostic> {
        let mut active: BTreeSet<u32> = BTreeSet::new();
        self.format_value_inner(val, in_container, &mut active, span)
    }

    fn format_value_inner(
        &self,
        val: Value,
        in_container: bool,
        active: &mut BTreeSet<u32>,
        span: SourceSpan,
    ) -> Result<String, Diagnostic> {
        match val {
            Value::Null => Ok(String::from("ว่าง")),
            Value::Bool(true) => Ok(String::from("จริง")),
            Value::Bool(false) => Ok(String::from("เท็จ")),
            Value::Int(n) => Ok(n.to_string()),
            Value::Float(f) => Ok(format_float_th(f)),
            Value::Obj(id) => match self.get(id) {
                Some(HeapObject::BigInt(bi)) => bi.to_decimal_string(4_300).ok_or_else(|| {
                    Diagnostic::new(
                        "E302",
                        "runtime",
                        "ตัวเลขจำนวนเต็มมีจำนวนหลักเกินขีดจำกัดการแปลงเป็นข้อความ (4,300 หลัก)",
                        "ลดขนาดตัวเลขก่อนแสดงผลหรือแปลงเป็นข้อความ",
                    )
                    .with_span(None, span)
                }),
                Some(HeapObject::Str(s)) => {
                    if in_container {
                        Ok(json_quote_str(s.as_str()))
                    } else {
                        Ok(String::from(s.as_str()))
                    }
                }
                Some(HeapObject::Bytes(b)) => Ok(format!("<ไบต์ {} ไบต์>", b.len())),
                Some(HeapObject::List(items)) => {
                    if !active.insert(id.index) {
                        return Ok(String::from("[...]"));
                    }
                    let mut parts = Vec::with_capacity(items.len());
                    for &it in items {
                        parts.push(self.format_value_inner(it, true, active, span)?);
                    }
                    active.remove(&id.index);
                    Ok(format!("[{}]", parts.join(", ")))
                }
                Some(HeapObject::Dict(d)) => {
                    if !active.insert(id.index) {
                        return Ok(String::from("{...}"));
                    }
                    let mut parts = Vec::with_capacity(d.len());
                    for e in d.iter_live() {
                        let k_str = format_dict_key(&e.key, span)?;
                        let v_str = self.format_value_inner(e.value, true, active, span)?;
                        parts.push(format!("{}: {}", k_str, v_str));
                    }
                    active.remove(&id.index);
                    Ok(format!("{{{}}}", parts.join(", ")))
                }
                Some(HeapObject::Closure(_)) => Ok(String::from("<ฟังก์ชัน>")),
                Some(HeapObject::Builtin(_) | HeapObject::BoundBuiltin { .. }) => Ok(String::from("<ฟังก์ชันมาตรฐาน>")),
                Some(HeapObject::Module(m)) => Ok(format!("<โมดูล \"{}\">", m.name)),
                Some(HeapObject::Resource(r)) => Ok(format!("<ทรัพยากร {} #{} ({})>", r.kind_name, r.handle_id, r.state.as_thai_str())),
                Some(HeapObject::TaskScope(ts)) => Ok(format!("<ขอบเขตงานพร้อมกัน #{}>", ts.scope_id)),
                _ => Ok(String::from("ว่าง")),
            },
        }
    }
}

fn format_dict_key(k: &DictKey, span: SourceSpan) -> Result<String, Diagnostic> {
    match k {
        DictKey::Null => Ok(String::from("ว่าง")),
        DictKey::Bool(true) => Ok(String::from("จริง")),
        DictKey::Bool(false) => Ok(String::from("เท็จ")),
        DictKey::Int(n) => Ok(n.to_string()),
        DictKey::BigInt(bi) => bi.to_decimal_string(4_300).ok_or_else(|| {
            Diagnostic::new("E302", "runtime", "คีย์จำนวนเต็มเกิน 4,300 หลัก", "ลดขนาดตัวเลข").with_span(None, span)
        }),
        DictKey::FloatBits(bits) => Ok(format_float_th(f64::from_bits(*bits))),
        DictKey::Str(s) => Ok(json_quote_str(s)),
        DictKey::Bytes(b) => Ok(format!("<ไบต์ {} ไบต์>", b.len())),
    }
}

pub fn format_float_th(f: f64) -> String {
    let norm = if f == 0.0 { 0.0 } else { f };
    let s = norm.to_string();
    if s.contains('.') || s.contains('e') || s.contains('E') {
        s
    } else {
        format!("{}.0", s)
    }
}

pub fn json_quote_str(s: &str) -> String {
    let mut out = String::with_capacity(s.len().saturating_add(2));
    out.push('"');
    for ch in s.chars() {
        match ch {
            '\\' => out.push_str("\\\\"),
            '"' => out.push_str("\\\""),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn push_val_obj(val: Value, out: &mut Vec<ObjId>) {
    if let Value::Obj(id) = val {
        out.push(id);
    }
}

fn trace_object_children(obj: &HeapObject, out: &mut Vec<ObjId>) {
    match obj {
        HeapObject::List(items) => {
            for &v in items {
                push_val_obj(v, out);
            }
        }
        HeapObject::Dict(d) => {
            for e in d.iter_live() {
                push_val_obj(e.value, out);
            }
        }
        HeapObject::BoundBuiltin { state, .. } => {
            out.push(*state);
        }
        HeapObject::Closure(c) => {
            out.extend_from_slice(&c.upvalues);
        }
        HeapObject::Module(m) => {
            for &v in m.exports.values() {
                push_val_obj(v, out);
            }
        }
        HeapObject::Resource(r) => {
            if let Some(v) = r.closer {
                push_val_obj(v, out);
            }
        }
        HeapObject::Upvalue(UpvalueObj::Closed(v)) => {
            push_val_obj(*v, out);
        }
        HeapObject::TaskScope(ts) => {
            for &(_, _, rid) in &ts.arena.handles {
                out.push(rid);
            }
            for t in &ts.tasks {
                push_val_obj(t.callable, out);
                if let Some(rv) = t.result {
                    push_val_obj(rv, out);
                }
            }
        }
        _ => {}
    }
}
