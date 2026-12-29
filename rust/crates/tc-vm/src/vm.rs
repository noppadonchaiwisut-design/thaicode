//! Stackless 32-bit Register VM (`const DEBUG: bool`) with Deterministic Fuel Metering,
//! Open/Closed Upvalues, 2-Phase Module Registry SCC Rollback, and DAP `DebugHook`.

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use core::cmp::Ordering;
use tc_compiler::bytecode::{CompiledProgram, ConstValue, FunctionProto, Inst, Op};
use tc_compiler::compiler::compile_source;
use tc_core::error::Diagnostic;
use tc_core::host::{HostEnv, InterruptReason};
use tc_core::limits::SecurityLimitsConfig;
use tc_core::value::{ObjId, Value};
use tc_core::SourceSpan;

use crate::bigint::SignedBigInt;
use crate::builtins_core::register_core_16_builtins;
use crate::heap::{ClosureObj, GcHeap, HeapObject, ModuleObj, UpvalueObj};
use crate::string::ThaiString;

pub type BuiltinFn = fn(&mut Vm, &mut dyn HostEnv, &[Value], SourceSpan) -> Result<Value, Diagnostic>;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DebugAction {
    Continue,
    Abort,
}

/// Read-only frame snapshot for DAP Watch/Hover inspection (DR-V200-17).
#[derive(Debug, Clone)]
pub struct FrameSnapshot {
    pub frame_id: usize,
    pub fn_name: String,
    pub file: Option<String>,
    pub line: u32,
    pub col: u32,
    pub locals: Vec<(String, String)>,
    pub upvalues: Vec<(String, String)>,
}

pub trait DebugHook {
    fn on_instruction(
        &mut self,
        vm: &Vm,
        proto_idx: usize,
        pc: usize,
        span: SourceSpan,
    ) -> DebugAction;
}

#[derive(Debug, Clone)]
pub struct CallFrame {
    pub closure_id: Option<ObjId>,
    pub proto_idx: usize,
    pub base_slot: usize,
    pub pc: usize,
    pub return_slot: Option<usize>,
    pub file: Option<String>,
    pub env_id: usize,
}

pub struct Vm {
    pub limits: SecurityLimitsConfig,
    pub heap: GcHeap,
    pub protos: Vec<FunctionProto>,
    pub stack: Vec<Value>,
    pub frames: Vec<CallFrame>,
    /// Per-module isolated global environments (`env_id = 0` is the main program).
    pub module_envs: Vec<BTreeMap<String, Value>>,
    /// Open upvalues sorted ascending by `stack_slot` (popped from back when closing).
    pub open_upvalues: Vec<(usize, ObjId)>,
    pub builtins: Vec<(String, BuiltinFn)>,
    /// 2-phase module cache (`canonical_key -> Module ObjId`) + active loading stack for E403.
    pub modules: BTreeMap<String, ObjId>,
    pub stdlib_factories: BTreeMap<String, fn(&mut Vm, SourceSpan) -> Result<ObjId, Diagnostic>>,
    pub loading_stack: Vec<String>,
    /// Active resource ObjIds tracked for Priority-LIFO `เปิดขอบเขต` Arena scopes.
    pub active_resources: Vec<ObjId>,
    pub fuel_remaining: u64,
    pub fuel_used: u64,
    pub output_chars: usize,
    pub current_file: Option<String>,
    /// Builtin seed bindings injected into every newly loaded module environment.
    seed_builtins: Vec<(String, Value)>,
}

impl Vm {
    pub fn new(limits: SecurityLimitsConfig) -> Self {
        let initial_fuel = limits
            .explicit_fuel_limit
            .map(|x| x.get())
            .unwrap_or_else(|| limits.max_fuel_steps.get());
        let mut vm = Self {
            heap: GcHeap::new(limits.max_heap_bytes.get()),
            limits,
            protos: Vec::new(),
            stack: Vec::with_capacity(256),
            frames: Vec::with_capacity(32),
            module_envs: alloc::vec![BTreeMap::new()],
            open_upvalues: Vec::new(),
            builtins: Vec::new(),
            modules: BTreeMap::new(),
            stdlib_factories: BTreeMap::new(),
            loading_stack: Vec::new(),
            active_resources: Vec::new(),
            fuel_remaining: initial_fuel,
            fuel_used: 0,
            output_chars: 0,
            current_file: None,
            seed_builtins: Vec::new(),
        };
        register_core_16_builtins(&mut vm);
        vm
    }

    pub fn define_global(&mut self, name: String, val: Value) {
        self.module_envs[0].insert(name.clone(), val);
        self.seed_builtins.push((name, val));
    }

    pub fn register_builtin(&mut self, name: &str, handler: BuiltinFn) -> u16 {
        let id = self.builtins.len() as u16;
        self.builtins.push((String::from(name), handler));
        if let Ok(oid) = self.heap.alloc(HeapObject::Builtin(id), SourceSpan::point(1, 1, 1, 0)) {
            let v = Value::Obj(oid);
            self.module_envs[0].insert(String::from(name), v);
            self.seed_builtins.push((String::from(name), v));
        }
        id
    }

    pub fn register_builtin_fn_only(&mut self, name: &str, handler: BuiltinFn) -> Result<Value, Diagnostic> {
        let id = self.builtins.len() as u16;
        self.builtins.push((String::from(name), handler));
        let oid = self.heap.alloc(HeapObject::Builtin(id), SourceSpan::point(1, 1, 1, 0))?;
        Ok(Value::Obj(oid))
    }

    pub fn register_bound_builtin(
        &mut self,
        name: &str,
        handler: BuiltinFn,
        state: ObjId,
        span: SourceSpan,
    ) -> Result<Value, Diagnostic> {
        let id = self.builtins.len() as u16;
        self.builtins.push((String::from(name), handler));
        let oid = self.heap.alloc(HeapObject::BoundBuiltin { id, state }, span)?;
        Ok(Value::Obj(oid))
    }

    pub fn register_stdlib_module(
        &mut self,
        module_name: &str,
        factory: fn(&mut Vm, SourceSpan) -> Result<ObjId, Diagnostic>,
    ) {
        self.stdlib_factories.insert(String::from(module_name), factory);
    }

    pub fn alloc_str(&mut self, s: String, span: SourceSpan) -> Result<Value, Diagnostic> {
        let oid = self.heap.alloc(HeapObject::Str(ThaiString::new(s)), span)?;
        Ok(Value::Obj(oid))
    }

    pub fn alloc_bigint_or_int(&mut self, bi: SignedBigInt, span: SourceSpan) -> Result<Value, Diagnostic> {
        if let Some(i) = bi.to_i64() {
            Ok(Value::Int(i))
        } else {
            let oid = self.heap.alloc(HeapObject::BigInt(bi), span)?;
            Ok(Value::Obj(oid))
        }
    }

    /// Execute a compiled program without debug overhead (`DEBUG = false`).
    pub fn execute_program(
        &mut self,
        program: CompiledProgram,
        file: Option<String>,
        host: &mut dyn HostEnv,
    ) -> Result<Value, Diagnostic> {
        self.execute_program_with_debug::<false>(program, file, host, None)
    }

    /// Execute a compiled program with optional DAP debug hook (`DEBUG = true`).
    pub fn execute_program_debug(
        &mut self,
        program: CompiledProgram,
        file: Option<String>,
        host: &mut dyn HostEnv,
        hook: &mut dyn DebugHook,
    ) -> Result<Value, Diagnostic> {
        self.execute_program_with_debug::<true>(program, file, host, Some(hook))
    }

    pub fn execute_program_with_debug<const DEBUG: bool>(
        &mut self,
        program: CompiledProgram,
        file: Option<String>,
        host: &mut dyn HostEnv,
        hook: Option<&mut dyn DebugHook>,
    ) -> Result<Value, Diagnostic> {
        self.execute_program_in_env::<DEBUG>(program, file, 0, host, hook)
    }

    fn execute_program_in_env<const DEBUG: bool>(
        &mut self,
        program: CompiledProgram,
        file: Option<String>,
        env_id: usize,
        host: &mut dyn HostEnv,
        hook: Option<&mut dyn DebugHook>,
    ) -> Result<Value, Diagnostic> {
        self.current_file = file.clone();
        let base_proto = self.protos.len();
        let main_idx = base_proto.saturating_add(program.main_proto);
        self.protos.extend(program.protos);
        // Relocate proto_idx inside Closure instructions when base_proto > 0
        if base_proto > 0 {
            for p in &mut self.protos[base_proto..] {
                for inst in &mut p.code {
                    if inst.op_byte() == Op::Closure as u8 {
                        let a = inst.a();
                        let old_bx = inst.bx() as usize;
                        let new_bx = old_bx.saturating_add(base_proto) as u16;
                        *inst = Inst::abx(Op::Closure, a, new_bx);
                    }
                }
            }
        }
        let base_depth = self.frames.len();
        let regs = self.protos[main_idx].max_regs as usize;
        let base_slot = self.stack.len();
        self.stack.resize(base_slot.saturating_add(regs.max(1)), Value::Null);
        self.frames.push(CallFrame {
            closure_id: None,
            proto_idx: main_idx,
            base_slot,
            pc: 0,
            return_slot: None,
            file,
            env_id,
        });
        let res = self.run_loop::<DEBUG>(base_depth, host, hook);
        if res.is_err() {
            self.close_upvalues_from(base_slot);
            self.frames.truncate(base_depth);
            self.stack.truncate(base_slot);
        }
        res
    }

    /// Invoke any callable `Value` (Closure / Builtin / callable Module) synchronously from stdlib/tests.
    pub fn call_value(
        &mut self,
        callee: Value,
        args: &[Value],
        span: SourceSpan,
        host: &mut dyn HostEnv,
    ) -> Result<Value, Diagnostic> {
        let base_depth = self.frames.len();
        match callee {
            Value::Obj(id) => match self.heap.get(id).cloned() {
                Some(HeapObject::Builtin(bid)) => {
                    let (_, handler) = self.builtins[bid as usize];
                    handler(self, host, args, span)
                }
                Some(HeapObject::BoundBuiltin { id: bid, state }) => {
                    let mut bound_args = Vec::with_capacity(args.len().saturating_add(1));
                    bound_args.push(Value::Obj(state));
                    bound_args.extend_from_slice(args);
                    let (_, handler) = self.builtins[bid as usize];
                    handler(self, host, &bound_args, span)
                }
                Some(HeapObject::Module(m)) => {
                    if let Some(bid) = m.callable {
                        let (_, handler) = self.builtins[bid as usize];
                        handler(self, host, args, span)
                    } else {
                        Err(Diagnostic::new("E302", "runtime", format!("โมดูล \"{}\" ไม่สามารถเรียกแบบฟังก์ชันได้", m.name), "เรียกสมาชิกภายในโมดูลผ่านเครื่องหมายจุด .").with_span(self.current_file.clone(), span))
                    }
                }
                Some(HeapObject::Closure(c)) => {
                    let expected = self.protos[c.proto_idx].params.len();
                    if args.len() != expected {
                        return Err(Diagnostic::new(
                            "E304",
                            "runtime",
                            format!("ฟังก์ชัน \"{}\" ต้องการ {} ค่า แต่ได้รับ {} ค่า", self.protos[c.proto_idx].name, expected, args.len()),
                            format!("ส่งค่าให้ครบ {} ค่า", expected),
                        ).with_span(self.current_file.clone(), span));
                    }
                    if self.frames.len() >= self.limits.max_call_depth.get() {
                        return Err(Diagnostic::new("E302", "runtime", "ความลึกการเรียกฟังก์ชันเกินขีดจำกัดสูงสุด", "ลดความลึกการเรียกซ้ำ (recursion)").with_span(self.current_file.clone(), span));
                    }
                    let base_slot = self.stack.len();
                    let needed = (self.protos[c.proto_idx].max_regs as usize).max(args.len()).max(1);
                    self.stack.resize(base_slot.saturating_add(needed), Value::Null);
                    for (idx, &a) in args.iter().enumerate() {
                        self.stack[base_slot.saturating_add(idx)] = a;
                    }
                    self.frames.push(CallFrame {
                        closure_id: Some(id),
                        proto_idx: c.proto_idx,
                        base_slot,
                        pc: 0,
                        return_slot: None,
                        file: c.decl_file,
                        env_id: c.env_id,
                    });
                    self.run_loop::<false>(base_depth, host, None)
                }
                _ => Err(Diagnostic::new("E302", "runtime", format!("ไม่สามารถเรียกค่าชนิด \"{}\" แบบฟังก์ชันได้", self.heap.type_name_th(callee)), "ตรวจสอบว่าเป้าหมายเป็นฟังก์ชัน").with_span(self.current_file.clone(), span)),
            },
            _ => Err(Diagnostic::new("E302", "runtime", format!("ไม่สามารถเรียกค่าชนิด \"{}\" แบบฟังก์ชันได้", self.heap.type_name_th(callee)), "ตรวจสอบว่าเป้าหมายเป็นฟังก์ชัน").with_span(self.current_file.clone(), span)),
        }
    }

    pub fn charge_fuel(&mut self, units: u64, span: SourceSpan) -> Result<(), Diagnostic> {
        self.fuel_used = self.fuel_used.saturating_add(units);
        match self.fuel_remaining.checked_sub(units) {
            Some(rem) => {
                self.fuel_remaining = rem;
                Ok(())
            }
            None => {
                self.fuel_remaining = 0;
                if self.limits.explicit_fuel_limit.is_some() {
                    Err(Diagnostic::new(
                        "E701",
                        "runtime",
                        "งบเชื้อเพลิงการทำงาน (--max-fuel) หมดลงแล้ว",
                        "ตรวจสอบลูปไม่รู้จบหรือเพิ่มค่า --max-fuel",
                    )
                    .with_span(self.current_file.clone(), span)
                    .with_meta("vm_runtime", "explicit_fuel_exhausted", false))
                } else {
                    Err(Diagnostic::new(
                        "E302",
                        "runtime",
                        "จำนวนขั้นตอนการทำงานเกินขีดจำกัดความปลอดภัย (Fuel Limit Exceeded)",
                        "ตรวจสอบเงื่อนไขลูปไม่ให้วนไม่รู้จบ",
                    )
                    .with_span(self.current_file.clone(), span))
                }
            }
        }
    }

    fn maybe_collect_gc(&mut self) {
        if !self.heap.should_collect() {
            return;
        }
        let mut roots: Vec<ObjId> = Vec::with_capacity(self.stack.len().saturating_add(64));
        for &v in &self.stack {
            if let Value::Obj(id) = v {
                roots.push(id);
            }
        }
        for gmap in &self.module_envs {
            for &v in gmap.values() {
                if let Value::Obj(id) = v {
                    roots.push(id);
                }
            }
        }
        for &(_, v) in &self.seed_builtins {
            if let Value::Obj(id) = v {
                roots.push(id);
            }
        }
        for &rid in &self.active_resources {
            roots.push(rid);
        }
        for f in &self.frames {
            if let Some(cid) = f.closure_id {
                roots.push(cid);
            }
        }
        for &(_, uid) in &self.open_upvalues {
            roots.push(uid);
        }
        for &mid in self.modules.values() {
            roots.push(mid);
        }
        self.heap.collect(&roots);
    }

    fn capture_upvalue(&mut self, stack_slot: usize, span: SourceSpan) -> Result<ObjId, Diagnostic> {
        for &(slot, id) in self.open_upvalues.iter().rev() {
            if slot == stack_slot {
                return Ok(id);
            }
            if slot < stack_slot {
                break;
            }
        }
        let id = self.heap.alloc(HeapObject::Upvalue(UpvalueObj::Open { stack_slot }), span)?;
        let pos = self
            .open_upvalues
            .binary_search_by_key(&stack_slot, |&(s, _)| s)
            .unwrap_or_else(|e| e);
        self.open_upvalues.insert(pos, (stack_slot, id));
        Ok(id)
    }

    fn close_upvalues_from(&mut self, min_slot: usize) {
        while let Some(&(slot, id)) = self.open_upvalues.last() {
            if slot < min_slot {
                break;
            }
            self.open_upvalues.pop();
            let val = self.stack.get(slot).copied().unwrap_or(Value::Null);
            if let Some(HeapObject::Upvalue(uv)) = self.heap.get_mut(id) {
                *uv = UpvalueObj::Closed(val);
            }
        }
    }

    /// Capture read-only snapshots of all active frames for DAP `stackTrace` / `scopes` / `evaluate`.
    pub fn snapshot_frames(&self) -> Vec<FrameSnapshot> {
        let mut out = Vec::with_capacity(self.frames.len());
        let span = SourceSpan::point(1, 1, 1, 0);
        let top_idx = self.frames.len().saturating_sub(1);
        for (fid, (raw_idx, frame)) in self.frames.iter().enumerate().rev().enumerate() {
            let proto = &self.protos[frame.proto_idx];
            let effective_pc = if raw_idx == top_idx {
                frame.pc
            } else {
                frame.pc.saturating_sub(1)
            };
            let pc_clamped = effective_pc.min(proto.spans.len().saturating_sub(1));
            let sp = proto.spans.get(pc_clamped).copied().unwrap_or(proto.decl_span);
            let mut locals = Vec::new();
            for (reg, name) in &proto.local_names {
                let slot = frame.base_slot.saturating_add(*reg as usize);
                let val = self.stack.get(slot).copied().unwrap_or(Value::Null);
                let formatted = self.heap.format_value(val, true, span).unwrap_or_else(|_| String::from("<err>"));
                locals.push((name.clone(), formatted));
            }
            let mut upvalues = Vec::new();
            if let Some(cid) = frame.closure_id {
                if let Some(HeapObject::Closure(c)) = self.heap.get(cid) {
                    for (idx, &uid) in c.upvalues.iter().enumerate() {
                        let val = match self.heap.get(uid) {
                            Some(HeapObject::Upvalue(UpvalueObj::Open { stack_slot })) => {
                                self.stack.get(*stack_slot).copied().unwrap_or(Value::Null)
                            }
                            Some(HeapObject::Upvalue(UpvalueObj::Closed(v))) => *v,
                            _ => Value::Null,
                        };
                        let formatted = self.heap.format_value(val, true, span).unwrap_or_else(|_| String::from("<err>"));
                        upvalues.push((format!("upval_{}", idx), formatted));
                    }
                }
            }
            out.push(FrameSnapshot {
                frame_id: fid,
                fn_name: proto.name.clone(),
                file: frame.file.clone(),
                line: sp.line,
                col: sp.col,
                locals,
                upvalues,
            });
        }
        out
    }

    /// Capture read-only formatted globals from the main module environment (`env_id = 0`),
    /// skipping core builtin function seeds so DAP/MCP inspection exposes only program bindings.
    pub fn globals_snapshot(&self) -> Vec<(String, String)> {
        let mut out = Vec::new();
        let span = SourceSpan::point(1, 1, 1, 0);
        if let Some(env0) = self.module_envs.first() {
            for (name, &val) in env0 {
                if let Value::Obj(oid) = val {
                    if matches!(self.heap.get(oid), Some(HeapObject::Builtin(_))) {
                        continue;
                    }
                }
                let formatted = self
                    .heap
                    .format_value(val, true, span)
                    .unwrap_or_else(|_| String::from("<err>"));
                out.push((name.clone(), formatted));
            }
        }
        out
    }

    fn run_loop<const DEBUG: bool>(
        &mut self,
        stop_depth: usize,
        host: &mut dyn HostEnv,
        mut hook: Option<&mut dyn DebugHook>,
    ) -> Result<Value, Diagnostic> {
        let mut last_return = Value::Null;

        while self.frames.len() > stop_depth {
            let fidx = self.frames.len().saturating_sub(1);
            let proto_idx = self.frames[fidx].proto_idx;
            let pc = self.frames[fidx].pc;
            let base = self.frames[fidx].base_slot;
            let inst = self.protos[proto_idx].code[pc];
            let span = self.protos[proto_idx].spans[pc];

            if DEBUG {
                if let Some(h) = hook.as_deref_mut() {
                    if h.on_instruction(self, proto_idx, pc, span) == DebugAction::Abort {
                        return Err(Diagnostic::new(
                            "THC-CLI-INTERRUPTED",
                            "runtime",
                            "การดีบักถูกยกเลิกโดยผู้ใช้",
                            "",
                        )
                        .with_span(self.current_file.clone(), span));
                    }
                }
            }

            if let Some(reason) = host.check_interrupt() {
                match reason {
                    InterruptReason::Timeout => {
                        return Err(Diagnostic::new(
                            "THC-CLI-TIMEOUT",
                            "runtime",
                            "การทำงานเกินกำหนดเวลา (--timeout)",
                            "ตรวจสอบลูปไม่รู้จบหรือเพิ่มค่า --timeout",
                        )
                        .with_span(self.current_file.clone(), span));
                    }
                    InterruptReason::UserCancel => {
                        return Err(Diagnostic::new(
                            "THC-CLI-INTERRUPTED",
                            "runtime",
                            "การทำงานถูกยกเลิกโดยผู้ใช้",
                            "",
                        )
                        .with_span(self.current_file.clone(), span));
                    }
                    InterruptReason::DebugPause => {}
                }
            }

            self.frames[fidx].pc = pc.saturating_add(1);
            let a = inst.a() as usize;
            let b = inst.b() as usize;
            let c = inst.c() as usize;
            let bx = inst.bx() as usize;
            let sbx = inst.sbx() as isize;

            match inst.op_byte() {
                x if x == Op::FuelCharge as u8 => {
                    self.charge_fuel(bx as u64, span)?;
                }
                x if x == Op::LoadConst as u8 => {
                    let val = self.materialize_const(proto_idx, bx, span)?;
                    self.stack[base.saturating_add(a)] = val;
                }
                x if x == Op::LoadNull as u8 => {
                    self.stack[base.saturating_add(a)] = Value::Null;
                }
                x if x == Op::LoadBool as u8 => {
                    self.stack[base.saturating_add(a)] = Value::Bool(b != 0);
                }
                x if x == Op::Move as u8 => {
                    self.stack[base.saturating_add(a)] = self.stack[base.saturating_add(b)];
                }
                x if x == Op::DefineGlobal as u8 => {
                    let name = self.const_str(proto_idx, bx);
                    let v = self.stack[base.saturating_add(a)];
                    let env_id = self.frames[fidx].env_id;
                    self.module_envs[env_id].insert(name, v);
                }
                x if x == Op::GetGlobal as u8 => {
                    let name = self.const_str(proto_idx, bx);
                    let env_id = self.frames[fidx].env_id;
                    let Some(&v) = self.module_envs[env_id].get(&name) else {
                        return Err(Diagnostic::new(
                            "E301",
                            "runtime",
                            format!("ไม่พบชื่อ \"{}\" ในขอบเขตการทำงานปัจจุบัน", name),
                            format!("ประกาศด้วย ให้ {} = ... ก่อนใช้", name),
                        )
                        .with_span(self.frames[fidx].file.clone(), span));
                    };
                    self.stack[base.saturating_add(a)] = v;
                }
                x if x == Op::SetGlobal as u8 => {
                    let name = self.const_str(proto_idx, bx);
                    let env_id = self.frames[fidx].env_id;
                    if !self.module_envs[env_id].contains_key(&name) {
                        return Err(Diagnostic::new(
                            "E301",
                            "runtime",
                            format!("ไม่พบชื่อ \"{}\" ในขอบเขตการทำงานปัจจุบัน", name),
                            format!("ประกาศด้วย ให้ {} = ... ก่อนใช้", name),
                        )
                        .with_span(self.frames[fidx].file.clone(), span));
                    }
                    let v = self.stack[base.saturating_add(a)];
                    self.module_envs[env_id].insert(name, v);
                }
                x if x == Op::GetUpval as u8 => {
                    let val = self.read_upvalue(fidx, b);
                    self.stack[base.saturating_add(a)] = val;
                }
                x if x == Op::SetUpval as u8 => {
                    let v = self.stack[base.saturating_add(a)];
                    self.write_upvalue(fidx, b, v);
                }
                x if x == Op::CloseUpvals as u8 => {
                    self.close_upvalues_from(base.saturating_add(a));
                }
                x if x == Op::Add as u8 => {
                    let lv = self.stack[base.saturating_add(b)];
                    let rv = self.stack[base.saturating_add(c)];
                    self.stack[base.saturating_add(a)] = self.op_add(lv, rv, span)?;
                }
                x if x == Op::Sub as u8 => {
                    let lv = self.stack[base.saturating_add(b)];
                    let rv = self.stack[base.saturating_add(c)];
                    self.stack[base.saturating_add(a)] = self.op_sub(lv, rv, span)?;
                }
                x if x == Op::Mul as u8 => {
                    let lv = self.stack[base.saturating_add(b)];
                    let rv = self.stack[base.saturating_add(c)];
                    self.stack[base.saturating_add(a)] = self.op_mul(lv, rv, span)?;
                }
                x if x == Op::Div as u8 => {
                    let lv = self.stack[base.saturating_add(b)];
                    let rv = self.stack[base.saturating_add(c)];
                    self.stack[base.saturating_add(a)] = self.op_div(lv, rv, span)?;
                }
                x if x == Op::Mod as u8 => {
                    let lv = self.stack[base.saturating_add(b)];
                    let rv = self.stack[base.saturating_add(c)];
                    self.stack[base.saturating_add(a)] = self.op_mod(lv, rv, span)?;
                }
                x if x == Op::Pow as u8 => {
                    let lv = self.stack[base.saturating_add(b)];
                    let rv = self.stack[base.saturating_add(c)];
                    self.stack[base.saturating_add(a)] = self.op_pow(lv, rv, span)?;
                }
                x if x == Op::Eq as u8 => {
                    let lv = self.stack[base.saturating_add(b)];
                    let rv = self.stack[base.saturating_add(c)];
                    self.stack[base.saturating_add(a)] = Value::Bool(self.heap.values_equal(lv, rv));
                }
                x if x == Op::Neq as u8 => {
                    let lv = self.stack[base.saturating_add(b)];
                    let rv = self.stack[base.saturating_add(c)];
                    self.stack[base.saturating_add(a)] = Value::Bool(!self.heap.values_equal(lv, rv));
                }
                x if x == Op::Lt as u8 || x == Op::Gt as u8 || x == Op::Lte as u8 || x == Op::Gte as u8 => {
                    let lv = self.stack[base.saturating_add(b)];
                    let rv = self.stack[base.saturating_add(c)];
                    let ord = self.op_cmp(lv, rv, span)?;
                    let res = if x == Op::Lt as u8 {
                        ord == Ordering::Less
                    } else if x == Op::Gt as u8 {
                        ord == Ordering::Greater
                    } else if x == Op::Lte as u8 {
                        ord != Ordering::Greater
                    } else {
                        ord != Ordering::Less
                    };
                    self.stack[base.saturating_add(a)] = Value::Bool(res);
                }
                x if x == Op::Neg as u8 => {
                    let sv = self.stack[base.saturating_add(b)];
                    self.stack[base.saturating_add(a)] = self.op_neg(sv, span)?;
                }
                x if x == Op::Pos as u8 => {
                    let sv = self.stack[base.saturating_add(b)];
                    self.stack[base.saturating_add(a)] = self.op_pos(sv, span)?;
                }
                x if x == Op::Not as u8 => {
                    let sv = self.stack[base.saturating_add(b)];
                    self.stack[base.saturating_add(a)] = Value::Bool(!self.heap.is_truthy(sv));
                }
                x if x == Op::Jump as u8 => {
                    let cur = self.frames[fidx].pc as isize;
                    self.frames[fidx].pc = cur.saturating_add(sbx) as usize;
                }
                x if x == Op::JumpIfFalse as u8 => {
                    let cond = self.stack[base.saturating_add(a)];
                    if !self.heap.is_truthy(cond) {
                        let cur = self.frames[fidx].pc as isize;
                        self.frames[fidx].pc = cur.saturating_add(sbx) as usize;
                    }
                }
                x if x == Op::JumpIfTrue as u8 => {
                    let cond = self.stack[base.saturating_add(a)];
                    if self.heap.is_truthy(cond) {
                        let cur = self.frames[fidx].pc as isize;
                        self.frames[fidx].pc = cur.saturating_add(sbx) as usize;
                    }
                }
                x if x == Op::LoopBack as u8 => {
                    // Explicit back-edge fuel charge (NO LICM across fuel boundary!)
                    self.charge_fuel(1, span)?;
                    let cur = self.frames[fidx].pc;
                    self.frames[fidx].pc = cur.saturating_sub(bx);
                }
                x if x == Op::ForInit as u8 => {
                    let start_v = self.stack[base.saturating_add(a)];
                    let end_v = self.stack[base.saturating_add(a.saturating_add(1))];
                    if !self.is_strict_int(start_v) || !self.is_strict_int(end_v) {
                        return Err(Diagnostic::new(
                            "E302",
                            "runtime",
                            "ค่าเริ่มและค่าจบของลูป \"สำหรับ\" ต้องเป็นจำนวนเต็มเท่านั้น",
                            "ใช้ตัวเลขจำนวนเต็มในคำสั่ง สำหรับ ก = เริ่ม ถึง จบ",
                        )
                        .with_span(self.frames[fidx].file.clone(), span));
                    }
                }
                x if x == Op::ForCheck as u8 => {
                    let cur_v = self.stack[base.saturating_add(a)];
                    let end_v = self.stack[base.saturating_add(a.saturating_add(1))];
                    let ord = self.cmp_strict_ints(cur_v, end_v, span)?;
                    if ord == Ordering::Greater {
                        let cur_pc = self.frames[fidx].pc as isize;
                        self.frames[fidx].pc = cur_pc.saturating_add(sbx) as usize;
                    }
                }
                x if x == Op::ForStep as u8 => {
                    let cur_v = self.stack[base.saturating_add(a)];
                    let next_v = self.op_add(cur_v, Value::Int(1), span)?;
                    self.stack[base.saturating_add(a)] = next_v;
                }
                x if x == Op::NewList as u8 => {
                    self.charge_fuel((c as u64).max(1), span)?;
                    let mut items = Vec::with_capacity(c);
                    for i in 0..c {
                        items.push(self.stack[base.saturating_add(b.saturating_add(i))]);
                    }
                    let oid = self.heap.alloc(HeapObject::List(items), span)?;
                    self.stack[base.saturating_add(a)] = Value::Obj(oid);
                    self.maybe_collect_gc();
                }
                x if x == Op::NewDict as u8 => {
                    self.charge_fuel((c as u64).max(1), span)?;
                    let mut d = self.heap.new_dict();
                    for i in 0..c {
                        let k = self.stack[base.saturating_add(b.saturating_add(i.saturating_mul(2)))];
                        let v = self.stack[base.saturating_add(b.saturating_add(i.saturating_mul(2).saturating_add(1)))];
                        let dk = self.heap.to_dict_key(k, span)?;
                        d.insert(dk, v);
                    }
                    let oid = self.heap.alloc(HeapObject::Dict(d), span)?;
                    self.stack[base.saturating_add(a)] = Value::Obj(oid);
                    self.maybe_collect_gc();
                }
                x if x == Op::GetIndex as u8 => {
                    let tv = self.stack[base.saturating_add(b)];
                    let iv = self.stack[base.saturating_add(c)];
                    self.stack[base.saturating_add(a)] = self.op_get_index(tv, iv, span)?;
                }
                x if x == Op::SetIndex as u8 => {
                    let tv = self.stack[base.saturating_add(a)];
                    let iv = self.stack[base.saturating_add(b)];
                    let vv = self.stack[base.saturating_add(c)];
                    self.op_set_index(tv, iv, vv, span)?;
                }
                x if x == Op::GetAttr as u8 || x == Op::GetAttrWide as u8 => {
                    let tv = self.stack[base.saturating_add(b)];
                    let name_idx = if x == Op::GetAttr as u8 {
                        c
                    } else {
                        let next_pc = self.frames[fidx].pc;
                        self.frames[fidx].pc = next_pc.saturating_add(1);
                        self.protos[proto_idx].code[next_pc].0 as usize
                    };
                    let attr = self.const_str(proto_idx, name_idx);
                    self.stack[base.saturating_add(a)] = self.op_get_attr(tv, &attr, span)?;
                }
                x if x == Op::Closure as u8 => {
                    self.charge_fuel(1, span)?;
                    let child_proto = bx;
                    let descs = self.protos[child_proto].upvalues.clone();
                    let mut uv_ids = Vec::with_capacity(descs.len());
                    for desc in descs {
                        if desc.is_local {
                            let slot = base.saturating_add(desc.index as usize);
                            uv_ids.push(self.capture_upvalue(slot, span)?);
                        } else if let Some(cid) = self.frames[fidx].closure_id {
                            let parent_uv = match self.heap.get(cid) {
                                Some(HeapObject::Closure(cl)) => cl.upvalues[desc.index as usize],
                                _ => {
                                    return Err(Diagnostic::new("E703", "runtime", "ไม่พบ Upvalue ใน Closure แม่", "รายงานบั๊ก").with_span(None, span));
                                }
                            };
                            uv_ids.push(parent_uv);
                        }
                    }
                    let decl_file = self.frames[fidx].file.clone();
                    let decl_env_id = self.frames[fidx].env_id;
                    let oid = self.heap.alloc(
                        HeapObject::Closure(ClosureObj {
                            proto_idx: child_proto,
                            upvalues: uv_ids,
                            decl_file,
                            env_id: decl_env_id,
                        }),
                        span,
                    )?;
                    self.stack[base.saturating_add(a)] = Value::Obj(oid);
                    self.maybe_collect_gc();
                }
                x if x == Op::Call as u8 => {
                    self.charge_fuel(1, span)?;
                    let callee_slot = base.saturating_add(a);
                    let callee = self.stack[callee_slot];
                    let argc = b;
                    match callee {
                        Value::Obj(id) => match self.heap.get(id).cloned() {
                            Some(HeapObject::Builtin(bid)) => {
                                let args: Vec<Value> = self.stack[callee_slot.saturating_add(1)..callee_slot.saturating_add(1).saturating_add(argc)].to_vec();
                                let (_, handler) = self.builtins[bid as usize];
                                let res = handler(self, host, &args, span)?;
                                self.stack[callee_slot] = res;
                            }
                            Some(HeapObject::BoundBuiltin { id: bid, state }) => {
                                let mut bound_args = Vec::with_capacity(argc.saturating_add(1));
                                bound_args.push(Value::Obj(state));
                                bound_args.extend_from_slice(&self.stack[callee_slot.saturating_add(1)..callee_slot.saturating_add(1).saturating_add(argc)]);
                                let (_, handler) = self.builtins[bid as usize];
                                let res = handler(self, host, &bound_args, span)?;
                                self.stack[callee_slot] = res;
                            }
                            Some(HeapObject::Module(m)) => {
                                if let Some(bid) = m.callable {
                                    let args: Vec<Value> = self.stack[callee_slot.saturating_add(1)..callee_slot.saturating_add(1).saturating_add(argc)].to_vec();
                                    let (_, handler) = self.builtins[bid as usize];
                                    let res = handler(self, host, &args, span)?;
                                    self.stack[callee_slot] = res;
                                } else {
                                    return Err(Diagnostic::new("E302", "runtime", format!("โมดูล \"{}\" ไม่สามารถเรียกแบบฟังก์ชันได้", m.name), "ใช้ชื่อสมาชิกผ่านจุด .").with_span(self.frames[fidx].file.clone(), span));
                                }
                            }
                            Some(HeapObject::Closure(cl)) => {
                                let expected = self.protos[cl.proto_idx].params.len();
                                if argc != expected {
                                    return Err(Diagnostic::new(
                                        "E304",
                                        "runtime",
                                        format!("ฟังก์ชัน \"{}\" ต้องการ {} ค่า แต่ได้รับ {} ค่า", self.protos[cl.proto_idx].name, expected, argc),
                                        format!("ส่งค่าให้ครบ {} ค่า", expected),
                                    )
                                    .with_span(self.frames[fidx].file.clone(), span));
                                }
                                if self.frames.len() >= self.limits.max_call_depth.get() {
                                    return Err(Diagnostic::new(
                                        "E302",
                                        "runtime",
                                        format!("ความลึกการเรียกฟังก์ชันเกินขีดจำกัดสูงสุด ({})", self.limits.max_call_depth.get()),
                                        "ลดความลึกของการเรียกฟังก์ชันซ้ำ (recursion)",
                                    )
                                    .with_span(self.frames[fidx].file.clone(), span));
                                }
                                let new_base = self.stack.len();
                                let needed = (self.protos[cl.proto_idx].max_regs as usize).max(argc).max(1);
                                self.stack.resize(new_base.saturating_add(needed), Value::Null);
                                for i in 0..argc {
                                    self.stack[new_base.saturating_add(i)] =
                                        self.stack[callee_slot.saturating_add(1).saturating_add(i)];
                                }
                                self.frames.push(CallFrame {
                                    closure_id: Some(id),
                                    proto_idx: cl.proto_idx,
                                    base_slot: new_base,
                                    pc: 0,
                                    return_slot: Some(callee_slot),
                                    file: cl.decl_file,
                                    env_id: cl.env_id,
                                });
                            }
                            _ => {
                                return Err(Diagnostic::new(
                                    "E302",
                                    "runtime",
                                    format!("ไม่สามารถเรียกค่าชนิด \"{}\" แบบฟังก์ชันได้", self.heap.type_name_th(callee)),
                                    "ตรวจสอบว่าเป้าหมายเป็นฟังก์ชัน",
                                )
                                .with_span(self.frames[fidx].file.clone(), span));
                            }
                        },
                        _ => {
                            return Err(Diagnostic::new(
                                "E302",
                                "runtime",
                                format!("ไม่สามารถเรียกค่าชนิด \"{}\" แบบฟังก์ชันได้", self.heap.type_name_th(callee)),
                                "ตรวจสอบว่าเป้าหมายเป็นฟังก์ชัน",
                            )
                            .with_span(self.frames[fidx].file.clone(), span));
                        }
                    }
                }
                x if x == Op::Return as u8 => {
                    let ret_val = if b != 0 {
                        self.stack[base.saturating_add(a)]
                    } else {
                        Value::Null
                    };
                    self.close_upvalues_from(base);
                    let finished = self.frames.pop().unwrap();
                    self.stack.truncate(finished.base_slot);
                    if let Some(dst_slot) = finished.return_slot {
                        if dst_slot < self.stack.len() {
                            self.stack[dst_slot] = ret_val;
                        }
                    } else {
                        last_return = ret_val;
                    }
                }
                x if x == Op::Import as u8 => {
                    let (specifier, alias) = match &self.protos[proto_idx].constants[bx] {
                        ConstValue::ImportPair { specifier, alias } => (specifier.clone(), alias.clone()),
                        _ => return Err(Diagnostic::new("E703", "runtime", "ค่าคงที่ Import ผิดรูปแบบ", "รายงานบั๊ก").with_span(None, span)),
                    };
                    let from_file = self.frames[fidx].file.clone();
                    let env_id = self.frames[fidx].env_id;
                    let mod_id = self.load_or_get_module(&specifier, from_file.as_deref(), span, host)?;
                    self.module_envs[env_id].insert(alias, Value::Obj(mod_id));
                }
                x if x == Op::FromImport as u8 => {
                    let (specifier, items) = match &self.protos[proto_idx].constants[bx] {
                        ConstValue::FromImportSpec { specifier, items } => (specifier.clone(), items.clone()),
                        _ => return Err(Diagnostic::new("E703", "runtime", "ค่าคงที่ FromImport ผิดรูปแบบ", "รายงานบั๊ก").with_span(None, span)),
                    };
                    let from_file = self.frames[fidx].file.clone();
                    let env_id = self.frames[fidx].env_id;
                    let mod_id = self.load_or_get_module(&specifier, from_file.as_deref(), span, host)?;
                    let exports = match self.heap.get(mod_id) {
                        Some(HeapObject::Module(m)) => m.exports.clone(),
                        _ => return Err(Diagnostic::new("E703", "runtime", "ออบเจ็กต์โมดูลเสียหาย", "รายงานบั๊ก").with_span(None, span)),
                    };
                    for (name, alias) in items {
                        if name.starts_with('_') {
                            return Err(Diagnostic::new(
                                "E407",
                                "import",
                                format!("ไม่สามารถเข้าถึงสมาชิกส่วนตัว \"{}\" ของโมดูลได้", name),
                                "นำเข้าเฉพาะสมาชิกสาธารณะที่ไม่ขึ้นต้นด้วย _",
                            )
                            .with_span(from_file.clone(), span));
                        }
                        let Some(&val) = exports.get(&name) else {
                            return Err(Diagnostic::new(
                                "E407",
                                "import",
                                format!("ไม่พบสมาชิก \"{}\" ในโมดูล \"{}\"", name, specifier),
                                "ตรวจสอบชื่อสมาชิกที่ส่งออกจากโมดูล",
                            )
                            .with_span(from_file.clone(), span));
                        };
                        let bound = alias.unwrap_or(name);
                        self.module_envs[env_id].insert(bound, val);
                    }
                }
                other => {
                    return Err(Diagnostic::new(
                        "E703",
                        "runtime",
                        format!("ไม่รู้จักคำสั่งไบต์โค้ด opcode={}", other),
                        "รายงานบั๊ก",
                    )
                    .with_span(None, span));
                }
            }
        }

        Ok(last_return)
    }

    /// 2-phase Module Registry with Circular Import detection (`E403`) & Rollback on failure.
    fn load_or_get_module(
        &mut self,
        specifier: &str,
        from_file: Option<&str>,
        span: SourceSpan,
        host: &mut dyn HostEnv,
    ) -> Result<ObjId, Diagnostic> {
        if let Some(&cached) = self.modules.get(specifier) {
            return Ok(cached);
        }
        if let Some(&factory) = self.stdlib_factories.get(specifier) {
            let oid = factory(self, span)?;
            self.modules.insert(String::from(specifier), oid);
            return Ok(oid);
        }
        if specifier.starts_with("มาตรฐาน/") {
            return Err(Diagnostic::new(
                "E401",
                "import",
                format!("ไม่พบโมดูลมาตรฐาน \"{}\"", specifier),
                "ตรวจสอบชื่อโมดูลมาตรฐาน (ไฟล์, JSON, วันที่, เงินบาท, ไบต์, ทรัพยากร, ฐานข้อมูล, เว็บ)",
            )
            .with_span(from_file.map(String::from), span));
        }

        if self.loading_stack.len() >= self.limits.max_import_depth.get() {
            return Err(Diagnostic::new(
                "E402",
                "import",
                "ความลึกการนำเข้าโมดูลเกินขีดจำกัดสูงสุด",
                "ลดลำดับการนำเข้าโมดูลซ้อนกัน",
            )
            .with_span(from_file.map(String::from), span));
        }

        let loaded = host.load_module(specifier, from_file)?;
        if let Some(&cached) = self.modules.get(&loaded.canonical_key) {
            return Ok(cached);
        }
        if self.loading_stack.contains(&loaded.canonical_key) {
            let mut chain = self.loading_stack.clone();
            chain.push(loaded.canonical_key.clone());
            return Err(Diagnostic::new(
                "E403",
                "import",
                format!("ตรวจพบการนำเข้าโมดูลวนซ้ำ (Circular Import): {}", chain.join(" -> ")),
                "แยกโค้ดที่ใช้ร่วมกันออกไปไว้ในโมดูลกลาง",
            )
            .with_span(from_file.map(String::from), span));
        }

        let src_text = core::str::from_utf8(&loaded.raw_bytes).map_err(|_| {
            Diagnostic::new(
                "E404",
                "import",
                format!("ไม่สามารถอ่านไฟล์โมดูล \"{}\" เป็น UTF-8 ได้", specifier),
                "บันทึกไฟล์โมดูลใหม่ด้วยการเข้ารหัส UTF-8",
            )
            .with_span(from_file.map(String::from), span)
        })?;

        let compiled = compile_source(src_text)?;

        // Phase 1: push loading marker & allocate isolated lexical module environment
        self.loading_stack.push(loaded.canonical_key.clone());
        let saved_file = self.current_file.clone();
        let mod_env_id = self.module_envs.len();
        let mut new_env = BTreeMap::new();
        for (bname, bval) in &self.seed_builtins {
            new_env.insert(bname.clone(), *bval);
        }
        self.module_envs.push(new_env);

        let exec_res = self.execute_program_in_env::<false>(
            compiled,
            Some(loaded.display_path.clone()),
            mod_env_id,
            host,
            None,
        );
        self.current_file = saved_file;
        self.loading_stack.pop();

        // Rollback cleanly on error (module is NOT inserted into `self.modules`)
        if let Err(e) = exec_res {
            self.module_envs[mod_env_id].clear();
            return Err(e);
        }

        // Phase 2: freeze public exports (exclude `_private`)
        let mut exports = BTreeMap::new();
        for (k, &v) in &self.module_envs[mod_env_id] {
            if !k.starts_with('_') {
                exports.insert(k.clone(), v);
            }
        }
        let mod_id = self.heap.alloc(
            HeapObject::Module(ModuleObj {
                name: loaded.display_path,
                exports,
                callable: None,
            }),
            span,
        )?;
        self.modules.insert(loaded.canonical_key, mod_id);
        Ok(mod_id)
    }

    fn materialize_const(&mut self, proto_idx: usize, idx: usize, span: SourceSpan) -> Result<Value, Diagnostic> {
        match self.protos[proto_idx].constants[idx].clone() {
            ConstValue::Int(n) => Ok(Value::Int(n)),
            ConstValue::Float(f) => Ok(Value::Float(f)),
            ConstValue::BigInt(s) => {
                let bi = SignedBigInt::from_decimal_str(&s, self.limits.max_int_bits.get())
                    .ok_or_else(|| {
                        Diagnostic::new("E302", "runtime", "ค่าจำนวนเต็มเกินขอบเขตสูงสุด (32,768 บิต)", "ลดขนาดตัวเลข")
                            .with_span(None, span)
                    })?;
                self.alloc_bigint_or_int(bi, span)
            }
            ConstValue::Str(s) => self.alloc_str(s, span),
            _ => Ok(Value::Null),
        }
    }

    fn const_str(&self, proto_idx: usize, idx: usize) -> String {
        match &self.protos[proto_idx].constants[idx] {
            ConstValue::Str(s) => s.clone(),
            _ => String::new(),
        }
    }

    fn read_upvalue(&self, fidx: usize, uv_idx: usize) -> Value {
        let Some(cid) = self.frames[fidx].closure_id else {
            return Value::Null;
        };
        let Some(HeapObject::Closure(cl)) = self.heap.get(cid) else {
            return Value::Null;
        };
        let uid = cl.upvalues[uv_idx];
        match self.heap.get(uid) {
            Some(HeapObject::Upvalue(UpvalueObj::Open { stack_slot })) => {
                self.stack.get(*stack_slot).copied().unwrap_or(Value::Null)
            }
            Some(HeapObject::Upvalue(UpvalueObj::Closed(v))) => *v,
            _ => Value::Null,
        }
    }

    fn write_upvalue(&mut self, fidx: usize, uv_idx: usize, val: Value) {
        let Some(cid) = self.frames[fidx].closure_id else {
            return;
        };
        let uid = match self.heap.get(cid) {
            Some(HeapObject::Closure(cl)) => cl.upvalues[uv_idx],
            _ => return,
        };
        match self.heap.get_mut(uid) {
            Some(HeapObject::Upvalue(UpvalueObj::Open { stack_slot })) => {
                let slot = *stack_slot;
                if slot < self.stack.len() {
                    self.stack[slot] = val;
                }
            }
            Some(HeapObject::Upvalue(UpvalueObj::Closed(slot_val))) => {
                *slot_val = val;
            }
            _ => {}
        }
    }

    fn is_strict_int(&self, v: Value) -> bool {
        match v {
            Value::Int(_) => true,
            Value::Obj(id) => matches!(self.heap.get(id), Some(HeapObject::BigInt(_))),
            _ => false,
        }
    }

    fn as_bigint(&self, v: Value) -> Option<SignedBigInt> {
        match v {
            Value::Int(n) => Some(SignedBigInt::from_i64(n)),
            Value::Obj(id) => match self.heap.get(id) {
                Some(HeapObject::BigInt(bi)) => Some(bi.clone()),
                _ => None,
            },
            _ => None,
        }
    }

    fn as_f64_num(&self, v: Value) -> Option<f64> {
        match v {
            Value::Int(n) => Some(n as f64),
            Value::Float(f) => Some(f),
            Value::Obj(id) => match self.heap.get(id) {
                Some(HeapObject::BigInt(bi)) => Some(bi.to_f64()),
                _ => None,
            },
            _ => None,
        }
    }

    fn cmp_strict_ints(&self, a: Value, b: Value, span: SourceSpan) -> Result<Ordering, Diagnostic> {
        if let (Value::Int(x), Value::Int(y)) = (a, b) {
            return Ok(x.cmp(&y));
        }
        let (Some(ba), Some(bb)) = (self.as_bigint(a), self.as_bigint(b)) else {
            return Err(Diagnostic::new("E302", "runtime", "คาดหวังตัวเลขจำนวนเต็ม", "").with_span(None, span));
        };
        Ok(ba.cmp_signed(&bb))
    }

    fn err_binop(&self, op: &str, l: Value, r: Value, span: SourceSpan) -> Diagnostic {
        Diagnostic::new(
            "E302",
            "runtime",
            format!(
                "ไม่สามารถใช้ \"{}\" กับค่าชนิด {} และ {} ได้",
                op,
                self.heap.type_name_th(l),
                self.heap.type_name_th(r)
            ),
            "ตรวจสอบและแปลงชนิดข้อมูลให้เข้ากันก่อนคำนวณ",
        )
        .with_span(self.current_file.clone(), span)
    }

    fn op_add(&mut self, l: Value, r: Value, span: SourceSpan) -> Result<Value, Diagnostic> {
        match (l, r) {
            (Value::Int(a), Value::Int(b)) => match a.checked_add(b) {
                Some(s) => Ok(Value::Int(s)),
                None => {
                    let res = SignedBigInt::from_i64(a)
                        .add(&SignedBigInt::from_i64(b), self.limits.max_int_bits.get())
                        .ok_or_else(|| Diagnostic::new("E302", "runtime", "จำนวนเต็มเกินขีดจำกัดสูงสุด", "").with_span(None, span))?;
                    self.alloc_bigint_or_int(res, span)
                }
            },
            (Value::Obj(id1), Value::Obj(id2)) => match (self.heap.get(id1).cloned(), self.heap.get(id2).cloned()) {
                (Some(HeapObject::Str(a)), Some(HeapObject::Str(b))) => {
                    let total_bytes = a.len_bytes().checked_add(b.len_bytes()).ok_or_else(|| {
                        Diagnostic::new("E302", "runtime", "ขนาดข้อความเกินขีดจำกัดสูงสุด", "").with_span(None, span)
                    })?;
                    if total_bytes > self.limits.max_string_bytes.get()
                        || a.len_chars().saturating_add(b.len_chars()) > self.limits.max_string_length.get()
                    {
                        return Err(Diagnostic::new("E302", "runtime", "ขนาดข้อความหลังต่อกันเกินขีดจำกัดสูงสุด", "ลดขนาดข้อความ").with_span(None, span));
                    }
                    let mut out = String::with_capacity(total_bytes);
                    out.push_str(a.as_str());
                    out.push_str(b.as_str());
                    self.alloc_str(out, span)
                }
                (Some(HeapObject::List(mut a)), Some(HeapObject::List(b))) => {
                    if a.len().saturating_add(b.len()) > self.limits.max_collection_size.get() {
                        return Err(Diagnostic::new("E302", "runtime", "ขนาดรายการหลังต่อกันเกินขีดจำกัดสูงสุด", "").with_span(None, span));
                    }
                    a.extend_from_slice(&b);
                    let oid = self.heap.alloc(HeapObject::List(a), span)?;
                    Ok(Value::Obj(oid))
                }
                (Some(HeapObject::BigInt(a)), Some(HeapObject::BigInt(b))) => {
                    let res = a.add(&b, self.limits.max_int_bits.get())
                        .ok_or_else(|| Diagnostic::new("E302", "runtime", "จำนวนเต็มเกินขีดจำกัดสูงสุด", "").with_span(None, span))?;
                    self.alloc_bigint_or_int(res, span)
                }
                _ => Err(self.err_binop("+", l, r, span)),
            },
            _ => {
                if self.is_strict_int(l) && self.is_strict_int(r) {
                    let a = self.as_bigint(l).unwrap();
                    let b = self.as_bigint(r).unwrap();
                    let res = a.add(&b, self.limits.max_int_bits.get())
                        .ok_or_else(|| Diagnostic::new("E302", "runtime", "จำนวนเต็มเกินขีดจำกัดสูงสุด", "").with_span(None, span))?;
                    return self.alloc_bigint_or_int(res, span);
                }
                if let (Some(a), Some(b)) = (self.as_f64_num(l), self.as_f64_num(r)) {
                    return Value::from_finite_float(a + b).ok_or_else(|| {
                        Diagnostic::new("E302", "runtime", "ผลลัพธ์การคำนวณเกินขอบเขตตัวเลขจำกัด (Infinity หรือ NaN)", "").with_span(None, span)
                    });
                }
                Err(self.err_binop("+", l, r, span))
            }
        }
    }

    fn op_sub(&mut self, l: Value, r: Value, span: SourceSpan) -> Result<Value, Diagnostic> {
        if let (Value::Int(a), Value::Int(b)) = (l, r) {
            return match a.checked_sub(b) {
                Some(v) => Ok(Value::Int(v)),
                None => {
                    let res = SignedBigInt::from_i64(a)
                        .sub(&SignedBigInt::from_i64(b), self.limits.max_int_bits.get())
                        .ok_or_else(|| Diagnostic::new("E302", "runtime", "จำนวนเต็มเกินขีดจำกัดสูงสุด", "").with_span(None, span))?;
                    self.alloc_bigint_or_int(res, span)
                }
            };
        }
        if self.is_strict_int(l) && self.is_strict_int(r) {
            let a = self.as_bigint(l).unwrap();
            let b = self.as_bigint(r).unwrap();
            let res = a.sub(&b, self.limits.max_int_bits.get())
                .ok_or_else(|| Diagnostic::new("E302", "runtime", "จำนวนเต็มเกินขีดจำกัดสูงสุด", "").with_span(None, span))?;
            return self.alloc_bigint_or_int(res, span);
        }
        if let (Some(a), Some(b)) = (self.as_f64_num(l), self.as_f64_num(r)) {
            return Value::from_finite_float(a - b).ok_or_else(|| {
                Diagnostic::new("E302", "runtime", "ผลลัพธ์การคำนวณเกินขอบเขตตัวเลขจำกัด (Infinity หรือ NaN)", "").with_span(None, span)
            });
        }
        Err(self.err_binop("-", l, r, span))
    }

    fn op_mul(&mut self, l: Value, r: Value, span: SourceSpan) -> Result<Value, Diagnostic> {
        if let (Value::Int(a), Value::Int(b)) = (l, r) {
            return match a.checked_mul(b) {
                Some(v) => Ok(Value::Int(v)),
                None => {
                    let res = SignedBigInt::from_i64(a)
                        .mul(&SignedBigInt::from_i64(b), self.limits.max_int_bits.get())
                        .ok_or_else(|| Diagnostic::new("E302", "runtime", "จำนวนเต็มเกินขีดจำกัดสูงสุด", "").with_span(None, span))?;
                    self.alloc_bigint_or_int(res, span)
                }
            };
        }
        if self.is_strict_int(l) && self.is_strict_int(r) {
            let a = self.as_bigint(l).unwrap();
            let b = self.as_bigint(r).unwrap();
            let res = a.mul(&b, self.limits.max_int_bits.get())
                .ok_or_else(|| Diagnostic::new("E302", "runtime", "จำนวนเต็มเกินขีดจำกัดสูงสุด", "").with_span(None, span))?;
            return self.alloc_bigint_or_int(res, span);
        }
        if let (Some(a), Some(b)) = (self.as_f64_num(l), self.as_f64_num(r)) {
            return Value::from_finite_float(a * b).ok_or_else(|| {
                Diagnostic::new("E302", "runtime", "ผลลัพธ์การคำนวณเกินขอบเขตตัวเลขจำกัด (Infinity หรือ NaN)", "").with_span(None, span)
            });
        }
        Err(self.err_binop("*", l, r, span))
    }

    fn op_div(&mut self, l: Value, r: Value, span: SourceSpan) -> Result<Value, Diagnostic> {
        let (Some(a), Some(b)) = (self.as_f64_num(l), self.as_f64_num(r)) else {
            return Err(self.err_binop("/", l, r, span));
        };
        if b == 0.0 {
            return Err(Diagnostic::new("E303", "runtime", "ไม่สามารถหารด้วยศูนย์ (0) ได้", "ตรวจสอบค่าตัวหารไม่ให้เป็น 0").with_span(self.current_file.clone(), span));
        }
        Value::from_finite_float(a / b).ok_or_else(|| {
            Diagnostic::new("E302", "runtime", "ผลลัพธ์การคำนวณเกินขอบเขตตัวเลขจำกัด (Infinity หรือ NaN)", "").with_span(None, span)
        })
    }

    fn op_mod(&mut self, l: Value, r: Value, span: SourceSpan) -> Result<Value, Diagnostic> {
        if let (Value::Int(a), Value::Int(b)) = (l, r) {
            if b == 0 {
                return Err(Diagnostic::new("E303", "runtime", "ไม่สามารถหารด้วยศูนย์ (0) ได้", "ตรวจสอบค่าตัวหารไม่ให้เป็น 0").with_span(self.current_file.clone(), span));
            }
            if a == i64::MIN && b == -1 {
                return Ok(Value::Int(0));
            }
            // Python floored modulo
            let rem = a.checked_rem(b).unwrap_or(0);
            let floored = if rem != 0 && ((rem < 0) != (b < 0)) {
                rem.wrapping_add(b)
            } else {
                rem
            };
            return Ok(Value::Int(floored));
        }
        if self.is_strict_int(l) && self.is_strict_int(r) {
            let a = self.as_bigint(l).unwrap();
            let b = self.as_bigint(r).unwrap();
            if b.is_zero() {
                return Err(Diagnostic::new("E303", "runtime", "ไม่สามารถหารด้วยศูนย์ (0) ได้", "ตรวจสอบค่าตัวหารไม่ให้เป็น 0").with_span(self.current_file.clone(), span));
            }
            let res = a.floored_mod(&b, self.limits.max_int_bits.get())
                .ok_or_else(|| Diagnostic::new("E302", "runtime", "จำนวนเต็มเกินขีดจำกัดสูงสุด", "").with_span(None, span))?;
            return self.alloc_bigint_or_int(res, span);
        }
        if let (Some(a), Some(b)) = (self.as_f64_num(l), self.as_f64_num(r)) {
            if b == 0.0 {
                return Err(Diagnostic::new("E303", "runtime", "ไม่สามารถหารด้วยศูนย์ (0) ได้", "ตรวจสอบค่าตัวหารไม่ให้เป็น 0").with_span(self.current_file.clone(), span));
            }
            let mut rem = a % b;
            if rem != 0.0 && ((rem < 0.0) != (b < 0.0)) {
                rem += b;
            }
            return Value::from_finite_float(rem).ok_or_else(|| {
                Diagnostic::new("E302", "runtime", "ผลลัพธ์การคำนวณเกินขอบเขตตัวเลขจำกัด", "").with_span(None, span)
            });
        }
        Err(self.err_binop("%", l, r, span))
    }

    fn op_pow(&mut self, l: Value, r: Value, span: SourceSpan) -> Result<Value, Diagnostic> {
        if self.is_strict_int(l) && self.is_strict_int(r) {
            let base = self.as_bigint(l).unwrap();
            let exp = self.as_bigint(r).unwrap();
            if !exp.neg {
                let exp_u64 = match exp.to_i64() {
                    Some(n) if n >= 0 => n as u64,
                    _ => {
                        if base.is_zero() {
                            return Ok(Value::Int(0));
                        }
                        if base.limbs.len() == 1 && base.limbs[0] == 1 {
                            let odd = (exp.limbs.first().copied().unwrap_or(0) & 1) == 1;
                            return Ok(Value::Int(if base.neg && odd { -1 } else { 1 }));
                        }
                        return Err(Diagnostic::new("E302", "runtime", "ผลการยกกำลังมีขนาดเกินขีดจำกัดความปลอดภัย (32,768 บิต)", "ลดเลขชี้กำลัง").with_span(self.current_file.clone(), span));
                    }
                };
                let res = base.pow_u64(exp_u64, self.limits.max_int_bits.get()).ok_or_else(|| {
                    Diagnostic::new("E302", "runtime", "ผลการยกกำลังมีขนาดเกินขีดจำกัดความปลอดภัย (32,768 บิต)", "ลดเลขชี้กำลัง").with_span(self.current_file.clone(), span)
                })?;
                return self.alloc_bigint_or_int(res, span);
            }
            // Negative integer exponent -> float (0 ** negative -> E303)
            if base.is_zero() {
                return Err(Diagnostic::new("E303", "runtime", "ไม่สามารถยกกำลัง 0 ด้วยเลขชี้กำลังติดลบได้", "ตรวจสอบฐานไม่ให้เป็น 0").with_span(self.current_file.clone(), span));
            }
        }
        let (Some(a), Some(b)) = (self.as_f64_num(l), self.as_f64_num(r)) else {
            return Err(self.err_binop("**", l, r, span));
        };
        if a == 0.0 && b < 0.0 {
            return Err(Diagnostic::new("E303", "runtime", "ไม่สามารถยกกำลัง 0 ด้วยเลขชี้กำลังติดลบได้", "ตรวจสอบฐานไม่ให้เป็น 0").with_span(self.current_file.clone(), span));
        }
        // Integer exponent on float (no_std compatible exact binary exponentiation)
        let b_abs = if b < 0.0 { -b } else { b };
        let b_int = b as i64;
        if (b_int as f64) == b && b_abs <= 2048.0 {
            let mut acc = 1.0f64;
            let mut base_f = a;
            let mut e = b_abs as u32;
            while e > 0 {
                if (e & 1) == 1 {
                    acc *= base_f;
                }
                e >>= 1;
                if e > 0 {
                    base_f *= base_f;
                }
                if !acc.is_finite() {
                    return Err(Diagnostic::new("E302", "runtime", "ผลลัพธ์การยกกำลังเกินขอบเขตตัวเลขจำกัด (Infinity)", "").with_span(self.current_file.clone(), span));
                }
            }
            let out = if b < 0.0 { 1.0 / acc } else { acc };
            return Value::from_finite_float(out).ok_or_else(|| {
                Diagnostic::new("E302", "runtime", "ผลลัพธ์การยกกำลังเกินขอบเขตตัวเลขจำกัด", "").with_span(self.current_file.clone(), span)
            });
        }
        Err(Diagnostic::new("E302", "runtime", "เลขชี้กำลังทศนิยมเกินช่วงที่รองรับในโหมด no_std", "ใช้เลขชี้กำลังจำนวนเต็ม").with_span(self.current_file.clone(), span))
    }

    fn op_cmp(&self, l: Value, r: Value, span: SourceSpan) -> Result<Ordering, Diagnostic> {
        if let (Value::Int(a), Value::Int(b)) = (l, r) {
            return Ok(a.cmp(&b));
        }
        if self.is_strict_int(l) && self.is_strict_int(r) {
            return Ok(self.as_bigint(l).unwrap().cmp_signed(&self.as_bigint(r).unwrap()));
        }
        if let (Some(a), Some(b)) = (self.as_f64_num(l), self.as_f64_num(r)) {
            return a.partial_cmp(&b).ok_or_else(|| self.err_binop("<", l, r, span));
        }
        if let (Value::Obj(id1), Value::Obj(id2)) = (l, r) {
            if let (Some(HeapObject::Str(s1)), Some(HeapObject::Str(s2))) = (self.heap.get(id1), self.heap.get(id2)) {
                return Ok(s1.as_str().cmp(s2.as_str()));
            }
        }
        Err(self.err_binop("<", l, r, span))
    }

    fn op_neg(&mut self, v: Value, span: SourceSpan) -> Result<Value, Diagnostic> {
        match v {
            Value::Int(n) => match n.checked_neg() {
                Some(x) => Ok(Value::Int(x)),
                None => {
                    let bi = SignedBigInt::from_i64(n).neg_val();
                    self.alloc_bigint_or_int(bi, span)
                }
            },
            Value::Float(f) => Value::from_finite_float(-f).ok_or_else(|| Diagnostic::new("E302", "runtime", "ค่าทศนิยมไม่จำกัด", "").with_span(None, span)),
            Value::Obj(id) => match self.heap.get(id).cloned() {
                Some(HeapObject::BigInt(bi)) => self.alloc_bigint_or_int(bi.neg_val(), span),
                _ => Err(Diagnostic::new("E302", "runtime", format!("ไม่สามารถใช้ \"-\" กับชนิด \"{}\" ได้", self.heap.type_name_th(v)), "").with_span(None, span)),
            },
            _ => Err(Diagnostic::new("E302", "runtime", format!("ไม่สามารถใช้ \"-\" กับชนิด \"{}\" ได้", self.heap.type_name_th(v)), "").with_span(None, span)),
        }
    }

    fn op_pos(&self, v: Value, span: SourceSpan) -> Result<Value, Diagnostic> {
        if self.as_f64_num(v).is_some() {
            Ok(v)
        } else {
            Err(Diagnostic::new("E302", "runtime", format!("ไม่สามารถใช้ \"+\" เดี่ยวกับชนิด \"{}\" ได้", self.heap.type_name_th(v)), "").with_span(None, span))
        }
    }

    fn op_get_index(&mut self, target: Value, index: Value, span: SourceSpan) -> Result<Value, Diagnostic> {
        let Value::Obj(tid) = target else {
            return Err(Diagnostic::new("E302", "runtime", format!("ไม่สามารถเข้าถึงดัชนีของชนิด \"{}\" ได้", self.heap.type_name_th(target)), "").with_span(self.current_file.clone(), span));
        };
        match self.heap.get(tid).cloned() {
            Some(HeapObject::List(items)) => {
                let Value::Int(idx) = index else {
                    return Err(Diagnostic::new("E302", "runtime", "ดัชนีของรายการต้องเป็นจำนวนเต็ม", "ใช้ตัวเลขจำนวนเต็ม (ห้ามใช้ตรรกะหรือทศนิยม)").with_span(self.current_file.clone(), span));
                };
                let len = items.len() as i64;
                let norm = if idx < 0 { len.saturating_add(idx) } else { idx };
                if norm < 0 || norm >= len {
                    return Err(Diagnostic::new("E305", "runtime", format!("ดัชนี {} ออกนอกขอบเขตของรายการ (ขนาด {})", idx, len), "ตรวจสอบ ขนาด(รายการ) ก่อนเข้าถึงดัชนี").with_span(self.current_file.clone(), span));
                }
                Ok(items[norm as usize])
            }
            Some(HeapObject::Str(s)) => {
                let Value::Int(idx) = index else {
                    return Err(Diagnostic::new("E302", "runtime", "ดัชนีของข้อความต้องเป็นจำนวนเต็ม", "").with_span(self.current_file.clone(), span));
                };
                let Some(ch) = s.get_char_at(idx) else {
                    return Err(Diagnostic::new("E305", "runtime", format!("ดัชนี {} ออกนอกขอบเขตของข้อความ (ขนาด {})", idx, s.len_chars()), "ตรวจสอบ ขนาด(ข้อความ) ก่อนเข้าถึงดัชนี").with_span(self.current_file.clone(), span));
                };
                let mut buf = String::with_capacity(ch.len_utf8());
                buf.push(ch);
                self.alloc_str(buf, span)
            }
            Some(HeapObject::Bytes(bytes)) => {
                let Value::Int(idx) = index else {
                    return Err(Diagnostic::new("E513", "stdlib", "ดัชนีของไบต์ต้องเป็นจำนวนเต็ม", "").with_span(self.current_file.clone(), span));
                };
                let len = bytes.len() as i64;
                let norm = if idx < 0 { len.saturating_add(idx) } else { idx };
                if norm < 0 || norm >= len {
                    return Err(Diagnostic::new("E513", "stdlib", format!("ดัชนี {} ออกนอกขอบเขตของไบต์ (ขนาด {})", idx, len), "ตรวจสอบ ขนาด(ไบต์) ก่อนเข้าถึง").with_span(self.current_file.clone(), span));
                }
                Ok(Value::Int(bytes[norm as usize] as i64))
            }
            Some(HeapObject::Dict(d)) => {
                let dk = self.heap.to_dict_key(index, span)?;
                d.get(&dk).ok_or_else(|| {
                    let repr = self.heap.format_value(index, true, span).unwrap_or_default();
                    Diagnostic::new("E306", "runtime", format!("ไม่พบคีย์ {} ในพจนานุกรม", repr), "ตรวจสอบด้วย มีคีย์(พจนานุกรม, คีย์)").with_span(self.current_file.clone(), span)
                })
            }
            _ => Err(Diagnostic::new("E302", "runtime", format!("ไม่สามารถเข้าถึงดัชนีของชนิด \"{}\" ได้", self.heap.type_name_th(target)), "").with_span(self.current_file.clone(), span)),
        }
    }

    fn op_set_index(&mut self, target: Value, index: Value, value: Value, span: SourceSpan) -> Result<(), Diagnostic> {
        let Value::Obj(tid) = target else {
            return Err(Diagnostic::new("E302", "runtime", format!("ไม่สามารถกำหนดค่าผ่านดัชนีของชนิด \"{}\" ได้", self.heap.type_name_th(target)), "").with_span(self.current_file.clone(), span));
        };
        enum TargetKind { List, Dict, Bytes, Other }
        let kind = match self.heap.get(tid) {
            Some(HeapObject::List(_)) => TargetKind::List,
            Some(HeapObject::Dict(_)) => TargetKind::Dict,
            Some(HeapObject::Bytes(_)) => TargetKind::Bytes,
            _ => TargetKind::Other,
        };
        match kind {
            TargetKind::List => {
                let Value::Int(idx) = index else {
                    return Err(Diagnostic::new("E302", "runtime", "ดัชนีของรายการต้องเป็นจำนวนเต็ม", "").with_span(self.current_file.clone(), span));
                };
                if let Some(HeapObject::List(items)) = self.heap.get_mut(tid) {
                    let len = items.len() as i64;
                    let norm = if idx < 0 { len.saturating_add(idx) } else { idx };
                    if norm < 0 || norm >= len {
                        return Err(Diagnostic::new("E305", "runtime", format!("ดัชนี {} ออกนอกขอบเขตของรายการ (ขนาด {})", idx, len), "").with_span(self.current_file.clone(), span));
                    }
                    items[norm as usize] = value;
                }
                Ok(())
            }
            TargetKind::Dict => {
                let dk = self.heap.to_dict_key(index, span)?;
                let cap = self.limits.max_collection_size.get();
                if let Some(HeapObject::Dict(d)) = self.heap.get_mut(tid) {
                    if !d.contains_key(&dk) && d.len() >= cap {
                        return Err(Diagnostic::new("E302", "runtime", "ขนาดพจนานุกรมเกินขีดจำกัดสูงสุด", "").with_span(self.current_file.clone(), span));
                    }
                    d.insert(dk, value);
                }
                Ok(())
            }
            TargetKind::Bytes => Err(Diagnostic::new("E515", "stdlib", "ไม่สามารถแก้ไขข้อมูลไบต์ที่เปลี่ยนแปลงค่าไม่ได้", "สร้างไบต์ชุดใหม่หรือใช้ ตัวสร้างไบต์ แทน").with_span(self.current_file.clone(), span)),
            TargetKind::Other => Err(Diagnostic::new("E302", "runtime", format!("ไม่สามารถกำหนดค่าผ่านดัชนีของชนิด \"{}\" ได้", self.heap.type_name_th(target)), "").with_span(self.current_file.clone(), span)),
        }
    }

    fn op_get_attr(&self, target: Value, attr: &str, span: SourceSpan) -> Result<Value, Diagnostic> {
        let Value::Obj(tid) = target else {
            return Err(Diagnostic::new("E302", "runtime", format!("ไม่สามารถเข้าถึงสมาชิก \".{}\" บนชนิด \"{}\" ได้", attr, self.heap.type_name_th(target)), "").with_span(self.current_file.clone(), span));
        };
        let Some(HeapObject::Module(m)) = self.heap.get(tid) else {
            return Err(Diagnostic::new("E302", "runtime", format!("ไม่สามารถเข้าถึงสมาชิก \".{}\" บนชนิด \"{}\" ได้", attr, self.heap.type_name_th(target)), "").with_span(self.current_file.clone(), span));
        };
        if attr.starts_with('_') {
            return Err(Diagnostic::new("E407", "import", format!("ไม่สามารถเข้าถึงสมาชิกส่วนตัว \"{}\" ของโมดูล \"{}\" ได้", attr, m.name), "เข้าถึงเฉพาะสมาชิกสาธารณะที่ไม่ขึ้นต้นด้วย _").with_span(self.current_file.clone(), span));
        }
        m.exports.get(attr).copied().ok_or_else(|| {
            Diagnostic::new("E407", "import", format!("ไม่พบสมาชิก \"{}\" ในโมดูล \"{}\"", attr, m.name), "ตรวจสอบชื่อฟังก์ชันหรือตัวแปรในโมดูล").with_span(self.current_file.clone(), span)
        })
    }
}
