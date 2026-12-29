//! 32-bit Register Bytecode Compiler with 2-Frame `ForStmt` Escape Analysis & Upvalue Capture.

use alloc::format;
use alloc::string::{String, ToString};
use alloc::vec;
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;
use tc_syntax::ast::{AstArena, BinaryOp, ExprId, ExprKind, LogicalOp, StmtId, StmtKind, UnaryOp};
use tc_syntax::parser::parse_source;
use tc_syntax::tokens::LiteralValue;

use crate::bytecode::{CompiledProgram, ConstValue, FunctionProto, Inst, Op, UpvalueDesc};
use crate::resolver::resolve_program;

#[derive(Debug, Clone)]
struct LocalSlot {
    name: String,
    reg: u8,
    depth: usize,
    is_captured: bool,
}

#[derive(Debug, Clone)]
struct LoopContext {
    depth: usize,
    continue_target: Option<usize>,
    continue_jumps: Vec<usize>,
    break_jumps: Vec<usize>,
}

struct FnCompileState {
    proto: FunctionProto,
    locals: Vec<LocalSlot>,
    scope_depth: usize,
    next_reg: u8,
    loops: Vec<LoopContext>,
}

impl FnCompileState {
    fn new(name: String, params: Vec<String>, decl_span: SourceSpan, is_top_level: bool) -> Self {
        let mut st = Self {
            proto: FunctionProto::new(name, params.clone(), decl_span),
            locals: Vec::new(),
            scope_depth: if is_top_level { 0 } else { 1 },
            next_reg: 0,
            loops: Vec::new(),
        };
        if !is_top_level {
            for p in params {
                let reg = st.alloc_reg().unwrap_or(0);
                st.proto.local_names.push((reg, p.clone()));
                st.locals.push(LocalSlot {
                    name: p,
                    reg,
                    depth: 1,
                    is_captured: false,
                });
            }
        }
        st
    }

    fn alloc_reg(&mut self) -> Result<u8, Diagnostic> {
        if self.next_reg >= 250 {
            return Err(Diagnostic::new(
                "E703",
                "compiler",
                "จำนวนเรจิสเตอร์ท้องถิ่นในฟังก์ชันเกินขีดจำกัด (250 ช่อง)",
                "แยกนิพจน์หรือตัวแปรท้องถิ่นออกเป็นฟังก์ชันย่อย",
            ));
        }
        let r = self.next_reg;
        self.next_reg = self.next_reg.saturating_add(1);
        if self.next_reg > self.proto.max_regs {
            self.proto.max_regs = self.next_reg;
        }
        Ok(r)
    }

    fn free_regs_to(&mut self, mark: u8) {
        self.next_reg = mark;
    }

    fn add_const(&mut self, val: ConstValue) -> Result<u16, Diagnostic> {
        if let Some(pos) = self.proto.constants.iter().position(|c| c == &val) {
            return u16::try_from(pos).map_err(|_| {
                Diagnostic::new("E703", "compiler", "ค่าคงที่ในฟังก์ชันเกิน 65,535 รายการ", "แยกฟังก์ชันย่อย")
            });
        }
        let idx = self.proto.constants.len();
        let idx16 = u16::try_from(idx).map_err(|_| {
            Diagnostic::new("E703", "compiler", "ค่าคงที่ในฟังก์ชันเกิน 65,535 รายการ", "แยกฟังก์ชันย่อย")
        })?;
        self.proto.constants.push(val);
        Ok(idx16)
    }

    fn add_str_const(&mut self, s: &str) -> Result<u16, Diagnostic> {
        self.add_const(ConstValue::Str(s.to_string()))
    }

    fn emit(&mut self, inst: Inst, span: SourceSpan) -> usize {
        self.proto.emit(inst, span)
    }

    fn emit_jump(&mut self, op: Op, a: u8, span: SourceSpan) -> usize {
        self.emit(Inst::asbx(op, a, 0), span)
    }

    fn patch_jump(&mut self, jump_pc: usize) -> Result<(), Diagnostic> {
        let cur_pc = self.proto.code.len();
        let delta = cur_pc.checked_sub(jump_pc.saturating_add(1)).unwrap_or(0);
        let sbx = i16::try_from(delta).map_err(|_| {
            Diagnostic::new("E703", "compiler", "ระยะกระโดดไบต์โค้ดเกินช่วง 16 บิต", "แยกบล็อกโค้ดออกเป็นฟังก์ชันย่อย")
        })?;
        let old = self.proto.code[jump_pc];
        let op_byte = old.op_byte();
        let a = old.a();
        self.proto.code[jump_pc] = Inst(((op_byte as u32) << 24) | ((a as u32) << 16) | ((sbx as u16) as u32));
        Ok(())
    }

    fn emit_loop_back(&mut self, target_pc: usize, span: SourceSpan) -> Result<(), Diagnostic> {
        let cur_pc = self.proto.code.len();
        let dist = cur_pc.saturating_add(1).saturating_sub(target_pc);
        let bx = u16::try_from(dist).map_err(|_| {
            Diagnostic::new("E703", "compiler", "ขนาดลูปเกินช่วงกระโดดย้อนกลับ 16 บิต", "แยกเนื้อหาในลูปเป็นฟังก์ชันย่อย")
        })?;
        self.emit(Inst::abx(Op::LoopBack, 0, bx), span);
        Ok(())
    }
}

struct Compiler<'a> {
    arena: &'a AstArena,
    frames: Vec<FnCompileState>,
    finished_protos: Vec<FunctionProto>,
}

pub fn compile_source(raw_source: &str) -> Result<CompiledProgram, Diagnostic> {
    let parsed = parse_source(raw_source)?;
    let resolved = resolve_program(&parsed.arena);
    if let Some(first_err) = resolved.errors.into_iter().next() {
        return Err(first_err);
    }
    compile_arena(&parsed.arena)
}

pub fn compile_arena(arena: &AstArena) -> Result<CompiledProgram, Diagnostic> {
    let mut comp = Compiler {
        arena,
        frames: vec![FnCompileState::new(
            String::from("<main>"),
            Vec::new(),
            SourceSpan::point(1, 1, 1, 0),
            true,
        )],
        finished_protos: Vec::new(),
    };
    let stmts = arena.program.clone();
    for sid in stmts {
        comp.compile_stmt(sid)?;
    }
    let eof_span = SourceSpan::point(1, 1, 1, 0);
    comp.cur_mut().emit(Inst::abc(Op::Return, 0, 0, 0), eof_span);
    let main_state = comp.frames.pop().ok_or_else(|| {
        Diagnostic::new("E703", "compiler", "เฟรมคอมไพเลอร์ว่างผิดปกติ", "รายงานบั๊ก")
    })?;
    let main_idx = comp.finished_protos.len();
    comp.finished_protos.push(main_state.proto);
    Ok(CompiledProgram {
        protos: comp.finished_protos,
        main_proto: main_idx,
    })
}

impl<'a> Compiler<'a> {
    #[inline]
    fn cur(&self) -> &FnCompileState {
        let last = self.frames.len().saturating_sub(1);
        &self.frames[last]
    }

    #[inline]
    fn cur_mut(&mut self) -> &mut FnCompileState {
        let last = self.frames.len().saturating_sub(1);
        &mut self.frames[last]
    }

    fn begin_scope(&mut self) {
        let st = self.cur_mut();
        st.scope_depth = st.scope_depth.saturating_add(1);
    }

    fn end_scope(&mut self, span: SourceSpan) {
        let st = self.cur_mut();
        let closing_depth = st.scope_depth;
        st.scope_depth = st.scope_depth.saturating_sub(1);

        let mut min_captured_reg: Option<u8> = None;
        let mut pop_reg_to: Option<u8> = None;
        while let Some(last) = st.locals.last() {
            if last.depth < closing_depth {
                break;
            }
            if last.is_captured {
                min_captured_reg = Some(match min_captured_reg {
                    Some(prev) => prev.min(last.reg),
                    None => last.reg,
                });
            }
            pop_reg_to = Some(match pop_reg_to {
                Some(prev) => prev.min(last.reg),
                None => last.reg,
            });
            st.locals.pop();
        }
        if let Some(close_from) = min_captured_reg {
            st.emit(Inst::abc(Op::CloseUpvals, close_from, 0, 0), span);
        }
        if let Some(r) = pop_reg_to {
            st.free_regs_to(r);
        }
    }

    fn resolve_local_in_frame(&self, frame_idx: usize, name: &str) -> Option<(usize, u8)> {
        let frame = &self.frames[frame_idx];
        let mut i = frame.locals.len();
        while i > 0 {
            i = i.saturating_sub(1);
            if frame.locals[i].name == name {
                return Some((i, frame.locals[i].reg));
            }
        }
        None
    }

    fn add_upvalue(&mut self, frame_idx: usize, is_local: bool, index: u8) -> Result<u8, Diagnostic> {
        let desc = UpvalueDesc { is_local, index };
        let upvals = &mut self.frames[frame_idx].proto.upvalues;
        if let Some(pos) = upvals.iter().position(|u| *u == desc) {
            return Ok(pos as u8);
        }
        if upvals.len() >= 250 {
            return Err(Diagnostic::new(
                "E703",
                "compiler",
                "จำนวนตัวแปรจับข้ามสโคป (Upvalues) เกิน 250 รายการ",
                "ลดจำนวนตัวแปรภายนอกที่จับใน Closure",
            ));
        }
        let idx = upvals.len() as u8;
        upvals.push(desc);
        Ok(idx)
    }

    fn resolve_upvalue(&mut self, frame_idx: usize, name: &str) -> Result<Option<u8>, Diagnostic> {
        if frame_idx == 0 {
            return Ok(None);
        }
        let parent = frame_idx.saturating_sub(1);
        if let Some((slot_idx, reg)) = self.resolve_local_in_frame(parent, name) {
            self.frames[parent].locals[slot_idx].is_captured = true;
            let uv = self.add_upvalue(frame_idx, true, reg)?;
            return Ok(Some(uv));
        }
        if let Some(parent_uv) = self.resolve_upvalue(parent, name)? {
            let uv = self.add_upvalue(frame_idx, false, parent_uv)?;
            return Ok(Some(uv));
        }
        Ok(None)
    }

    fn compile_stmt(&mut self, sid: StmtId) -> Result<(), Diagnostic> {
        let node = self.arena.stmt(sid).clone();
        let span = node.span;
        // Basic-block statement fuel charge
        self.cur_mut().emit(Inst::abx(Op::FuelCharge, 0, 1), span);

        match node.kind {
            StmtKind::Import { specifier, alias, .. } => {
                let cidx = self.cur_mut().add_const(ConstValue::ImportPair { specifier, alias })?;
                self.cur_mut().emit(Inst::abx(Op::Import, 0, cidx), span);
            }
            StmtKind::FromImport { specifier, items, .. } => {
                let pairs: Vec<(String, Option<String>)> = items
                    .into_iter()
                    .map(|it| (it.name, it.alias))
                    .collect();
                let cidx = self.cur_mut().add_const(ConstValue::FromImportSpec {
                    specifier,
                    items: pairs,
                })?;
                self.cur_mut().emit(Inst::abx(Op::FromImport, 0, cidx), span);
            }
            StmtKind::Let { name, value, .. } => {
                if self.cur().scope_depth == 0 {
                    let tmp = self.cur_mut().alloc_reg()?;
                    self.compile_expr_into(value, tmp)?;
                    let name_idx = self.cur_mut().add_str_const(&name)?;
                    self.cur_mut().emit(Inst::abx(Op::DefineGlobal, tmp, name_idx), span);
                    self.cur_mut().free_regs_to(tmp);
                } else {
                    let reg = self.cur_mut().alloc_reg()?;
                    self.compile_expr_into(value, reg)?;
                    let depth = self.cur().scope_depth;
                    self.cur_mut().proto.local_names.push((reg, name.clone()));
                    self.cur_mut().locals.push(LocalSlot {
                        name,
                        reg,
                        depth,
                        is_captured: false,
                    });
                }
            }
            StmtKind::Assign { name, value, .. } => {
                let mark = self.cur().next_reg;
                let frame_idx = self.frames.len().saturating_sub(1);
                if let Some((_, local_reg)) = self.resolve_local_in_frame(frame_idx, &name) {
                    let val_reg = self.cur_mut().alloc_reg()?;
                    self.compile_expr_into(value, val_reg)?;
                    self.cur_mut().emit(Inst::abc(Op::Move, local_reg, val_reg, 0), span);
                } else if let Some(uv) = self.resolve_upvalue(frame_idx, &name)? {
                    let val_reg = self.cur_mut().alloc_reg()?;
                    self.compile_expr_into(value, val_reg)?;
                    self.cur_mut().emit(Inst::abc(Op::SetUpval, val_reg, uv, 0), span);
                } else {
                    let val_reg = self.cur_mut().alloc_reg()?;
                    self.compile_expr_into(value, val_reg)?;
                    let name_idx = self.cur_mut().add_str_const(&name)?;
                    self.cur_mut().emit(Inst::abx(Op::SetGlobal, val_reg, name_idx), span);
                }
                self.cur_mut().free_regs_to(mark);
            }
            StmtKind::IndexAssign { target, index, value } => {
                // Strictly evaluate left-to-right: target -> index -> value (C07 parity!)
                let mark = self.cur().next_reg;
                let t_reg = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(target, t_reg)?;
                let i_reg = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(index, i_reg)?;
                let v_reg = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(value, v_reg)?;
                self.cur_mut().emit(Inst::abc(Op::SetIndex, t_reg, i_reg, v_reg), span);
                self.cur_mut().free_regs_to(mark);
            }
            StmtKind::If { condition, then_body, elif_branches, else_body } => {
                let mut end_jumps = Vec::new();
                let mark = self.cur().next_reg;
                let cond_reg = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(condition, cond_reg)?;
                let mut false_jump = self.cur_mut().emit_jump(Op::JumpIfFalse, cond_reg, span);
                self.cur_mut().free_regs_to(mark);

                self.begin_scope();
                for s in then_body {
                    self.compile_stmt(s)?;
                }
                self.end_scope(span);
                end_jumps.push(self.cur_mut().emit_jump(Op::Jump, 0, span));

                for br in elif_branches {
                    self.cur_mut().patch_jump(false_jump)?;
                    let bmark = self.cur().next_reg;
                    let bcond = self.cur_mut().alloc_reg()?;
                    self.compile_expr_into(br.condition, bcond)?;
                    false_jump = self.cur_mut().emit_jump(Op::JumpIfFalse, bcond, br.span);
                    self.cur_mut().free_regs_to(bmark);

                    self.begin_scope();
                    for s in br.body {
                        self.compile_stmt(s)?;
                    }
                    self.end_scope(br.span);
                    end_jumps.push(self.cur_mut().emit_jump(Op::Jump, 0, br.span));
                }

                self.cur_mut().patch_jump(false_jump)?;
                if let Some(eb) = else_body {
                    self.begin_scope();
                    for s in eb {
                        self.compile_stmt(s)?;
                    }
                    self.end_scope(span);
                }

                for ej in end_jumps {
                    self.cur_mut().patch_jump(ej)?;
                }
            }
            StmtKind::While { condition, body } => {
                let loop_start = self.cur().proto.code.len();
                let mark = self.cur().next_reg;
                let cond_reg = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(condition, cond_reg)?;
                let exit_jump = self.cur_mut().emit_jump(Op::JumpIfFalse, cond_reg, span);
                self.cur_mut().free_regs_to(mark);

                let depth = self.cur().scope_depth;
                self.cur_mut().loops.push(LoopContext {
                    depth,
                    continue_target: Some(loop_start),
                    continue_jumps: Vec::new(),
                    break_jumps: Vec::new(),
                });

                self.begin_scope();
                for s in body {
                    self.compile_stmt(s)?;
                }
                self.end_scope(span);

                self.cur_mut().emit_loop_back(loop_start, span)?;
                self.cur_mut().patch_jump(exit_jump)?;

                if let Some(lctx) = self.cur_mut().loops.pop() {
                    for bj in lctx.break_jumps {
                        self.cur_mut().patch_jump(bj)?;
                    }
                }
            }
            StmtKind::For { var_name, start, end, body, .. } => {
                // 2-Frame Lexical Scope in a single CallFrame (DR-V200-09):
                // - Outer hidden regs: `hidden_reg` (current counter) & `end_reg` (immutable inclusive bound)
                // - Per-iteration lexical local: `iter_reg` copied from `hidden_reg` at start of each iteration
                // - In continue_epilogue: copy `iter_reg -> hidden_reg`, close upvalues from `iter_reg`
                //   so every closure created in iteration k captures an independent closed upvalue!
                let outer_mark = self.cur().next_reg;
                let hidden_reg = self.cur_mut().alloc_reg()?;
                let end_reg = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(start, hidden_reg)?;
                self.compile_expr_into(end, end_reg)?;
                self.cur_mut().emit(Inst::abc(Op::ForInit, hidden_reg, 0, 0), span);

                let loop_head = self.cur().proto.code.len();
                let exit_jump = self.cur_mut().emit_jump(Op::ForCheck, hidden_reg, span);

                // Frame A: per-iteration counter binding
                self.begin_scope();
                let iter_reg = self.cur_mut().alloc_reg()?;
                self.cur_mut().emit(Inst::abc(Op::Move, iter_reg, hidden_reg, 0), span);
                let iter_depth = self.cur().scope_depth;
                self.cur_mut().proto.local_names.push((iter_reg, var_name.clone()));
                self.cur_mut().locals.push(LocalSlot {
                    name: var_name,
                    reg: iter_reg,
                    depth: iter_depth,
                    is_captured: false,
                });

                let loop_outer_depth = iter_depth.saturating_sub(1);
                self.cur_mut().loops.push(LoopContext {
                    depth: loop_outer_depth,
                    continue_target: None,
                    continue_jumps: Vec::new(),
                    break_jumps: Vec::new(),
                });

                // Frame B: loop body scope
                self.begin_scope();
                for s in body {
                    self.compile_stmt(s)?;
                }
                self.end_scope(span);

                // Patch all `ข้าม` (continue) jumps to land at continue_epilogue
                let lctx = self.cur_mut().loops.pop().ok_or_else(|| {
                    Diagnostic::new("E703", "compiler", "ไม่พบโครงสร้างลูปสำหรับ", "รายงานบั๊ก")
                })?;
                for cj in lctx.continue_jumps {
                    self.cur_mut().patch_jump(cj)?;
                }

                // continue_epilogue: COPY_SLOT(S_hidden, S_iter) BEFORE CLOSE_UPVALUE(iter_reg) (DR-V200-09!)
                self.cur_mut().emit(Inst::abc(Op::Move, hidden_reg, iter_reg, 0), span);
                self.end_scope(span); // Closes upvalues for `iter_reg` if captured!
                self.cur_mut().emit(Inst::abc(Op::ForStep, hidden_reg, 0, 0), span);
                self.cur_mut().emit_loop_back(loop_head, span)?;

                self.cur_mut().patch_jump(exit_jump)?;
                for bj in lctx.break_jumps {
                    self.cur_mut().patch_jump(bj)?;
                }
                self.cur_mut().free_regs_to(outer_mark);
            }
            StmtKind::FuncDecl { name, params, body, .. } => {
                // Declare binding BEFORE compiling body to support recursion!
                let target_local = if self.cur().scope_depth > 0 {
                    let reg = self.cur_mut().alloc_reg()?;
                    let depth = self.cur().scope_depth;
                    self.cur_mut().proto.local_names.push((reg, name.clone()));
                    self.cur_mut().locals.push(LocalSlot {
                        name: name.clone(),
                        reg,
                        depth,
                        is_captured: false,
                    });
                    Some(reg)
                } else {
                    None
                };

                let param_names: Vec<String> = params.into_iter().map(|(p, _)| p).collect();
                self.frames.push(FnCompileState::new(name.clone(), param_names, span, false));
                for s in body {
                    self.compile_stmt(s)?;
                }
                // Implicit `คืนค่า ว่าง`
                self.cur_mut().emit(Inst::abc(Op::Return, 0, 0, 0), span);
                let fn_state = self.frames.pop().ok_or_else(|| {
                    Diagnostic::new("E703", "compiler", "เฟรมฟังก์ชันว่างผิดปกติ", "รายงานบั๊ก")
                })?;
                let proto_idx = self.finished_protos.len();
                let proto_idx16 = u16::try_from(proto_idx).map_err(|_| {
                    Diagnostic::new("E703", "compiler", "จำนวนฟังก์ชันเกิน 65,535 รายการ", "แยกโมดูล")
                })?;
                self.finished_protos.push(fn_state.proto);

                if let Some(reg) = target_local {
                    self.cur_mut().emit(Inst::abx(Op::Closure, reg, proto_idx16), span);
                } else {
                    let tmp = self.cur_mut().alloc_reg()?;
                    self.cur_mut().emit(Inst::abx(Op::Closure, tmp, proto_idx16), span);
                    let name_idx = self.cur_mut().add_str_const(&name)?;
                    self.cur_mut().emit(Inst::abx(Op::DefineGlobal, tmp, name_idx), span);
                    self.cur_mut().free_regs_to(tmp);
                }
            }
            StmtKind::Return(opt_expr) => {
                let mark = self.cur().next_reg;
                if let Some(e) = opt_expr {
                    let r = self.cur_mut().alloc_reg()?;
                    self.compile_expr_into(e, r)?;
                    self.cur_mut().emit(Inst::abc(Op::Return, r, 1, 0), span);
                } else {
                    self.cur_mut().emit(Inst::abc(Op::Return, 0, 0, 0), span);
                }
                self.cur_mut().free_regs_to(mark);
            }
            StmtKind::Break => {
                let loop_depth = self.cur().loops.last().map(|l| l.depth).unwrap_or(0);
                // Close any captured upvalues declared inside the loop
                let close_from = self
                    .cur()
                    .locals
                    .iter()
                    .filter(|l| l.depth > loop_depth && l.is_captured)
                    .map(|l| l.reg)
                    .min();
                if let Some(reg) = close_from {
                    self.cur_mut().emit(Inst::abc(Op::CloseUpvals, reg, 0, 0), span);
                }
                let jmp = self.cur_mut().emit_jump(Op::Jump, 0, span);
                if let Some(lctx) = self.cur_mut().loops.last_mut() {
                    lctx.break_jumps.push(jmp);
                }
            }
            StmtKind::Continue => {
                let linfo = self.cur().loops.last().cloned();
                if let Some(lctx) = linfo {
                    let close_from = self
                        .cur()
                        .locals
                        .iter()
                        .filter(|l| l.depth > lctx.depth.saturating_add(1) && l.is_captured)
                        .map(|l| l.reg)
                        .min();
                    if let Some(reg) = close_from {
                        self.cur_mut().emit(Inst::abc(Op::CloseUpvals, reg, 0, 0), span);
                    }
                    if let Some(target) = lctx.continue_target {
                        self.cur_mut().emit_loop_back(target, span)?;
                    } else {
                        let jmp = self.cur_mut().emit_jump(Op::Jump, 0, span);
                        if let Some(lc) = self.cur_mut().loops.last_mut() {
                            lc.continue_jumps.push(jmp);
                        }
                    }
                }
            }
            StmtKind::Expr(eid) => {
                let mark = self.cur().next_reg;
                let tmp = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(eid, tmp)?;
                self.cur_mut().free_regs_to(mark);
            }
        }
        Ok(())
    }

    fn compile_expr_into(&mut self, eid: ExprId, dst: u8) -> Result<(), Diagnostic> {
        let node = self.arena.expr(eid).clone();
        let span = node.span;
        match node.kind {
            ExprKind::Literal(lit) => match lit {
                LiteralValue::None => {
                    self.cur_mut().emit(Inst::abc(Op::LoadNull, dst, 0, 0), span);
                }
                LiteralValue::Bool(b) => {
                    self.cur_mut().emit(Inst::abc(Op::LoadBool, dst, u8::from(b), 0), span);
                }
                LiteralValue::Int(n) => {
                    let c = self.cur_mut().add_const(ConstValue::Int(n))?;
                    self.cur_mut().emit(Inst::abx(Op::LoadConst, dst, c), span);
                }
                LiteralValue::BigInt(s) => {
                    let c = self.cur_mut().add_const(ConstValue::BigInt(s))?;
                    self.cur_mut().emit(Inst::abx(Op::LoadConst, dst, c), span);
                }
                LiteralValue::Float(f) => {
                    let c = self.cur_mut().add_const(ConstValue::Float(f))?;
                    self.cur_mut().emit(Inst::abx(Op::LoadConst, dst, c), span);
                }
                LiteralValue::Str(s) => {
                    let c = self.cur_mut().add_const(ConstValue::Str(s))?;
                    self.cur_mut().emit(Inst::abx(Op::LoadConst, dst, c), span);
                }
            },
            ExprKind::Identifier(name) => {
                let frame_idx = self.frames.len().saturating_sub(1);
                if let Some((_, local_reg)) = self.resolve_local_in_frame(frame_idx, &name) {
                    if local_reg != dst {
                        self.cur_mut().emit(Inst::abc(Op::Move, dst, local_reg, 0), span);
                    }
                } else if let Some(uv) = self.resolve_upvalue(frame_idx, &name)? {
                    self.cur_mut().emit(Inst::abc(Op::GetUpval, dst, uv, 0), span);
                } else {
                    let c = self.cur_mut().add_str_const(&name)?;
                    self.cur_mut().emit(Inst::abx(Op::GetGlobal, dst, c), span);
                }
            }
            ExprKind::Grouping(inner) => {
                self.compile_expr_into(inner, dst)?;
            }
            ExprKind::Unary { op, operand } => {
                let mark = self.cur().next_reg;
                let src = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(operand, src)?;
                let opc = match op {
                    UnaryOp::Neg => Op::Neg,
                    UnaryOp::Pos => Op::Pos,
                    UnaryOp::Not => Op::Not,
                };
                self.cur_mut().emit(Inst::abc(opc, dst, src, 0), span);
                self.cur_mut().free_regs_to(mark);
            }
            ExprKind::Binary { left, op, right } => {
                let mark = self.cur().next_reg;
                let lreg = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(left, lreg)?;
                let rreg = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(right, rreg)?;
                let opc = match op {
                    BinaryOp::Add => Op::Add,
                    BinaryOp::Sub => Op::Sub,
                    BinaryOp::Mul => Op::Mul,
                    BinaryOp::Div => Op::Div,
                    BinaryOp::Mod => Op::Mod,
                    BinaryOp::Pow => Op::Pow,
                    BinaryOp::Eq => Op::Eq,
                    BinaryOp::Neq => Op::Neq,
                    BinaryOp::Lt => Op::Lt,
                    BinaryOp::Gt => Op::Gt,
                    BinaryOp::Lte => Op::Lte,
                    BinaryOp::Gte => Op::Gte,
                };
                self.cur_mut().emit(Inst::abc(opc, dst, lreg, rreg), span);
                self.cur_mut().free_regs_to(mark);
            }
            ExprKind::Logical { left, op, right } => {
                // Short-circuit returning actual value (C02 parity!)
                self.compile_expr_into(left, dst)?;
                let skip = match op {
                    LogicalOp::And => self.cur_mut().emit_jump(Op::JumpIfFalse, dst, span),
                    LogicalOp::Or => self.cur_mut().emit_jump(Op::JumpIfTrue, dst, span),
                };
                self.compile_expr_into(right, dst)?;
                self.cur_mut().patch_jump(skip)?;
            }
            ExprKind::Call { callee, args } => {
                if args.len() > 200 {
                    return Err(Diagnostic::new(
                        "E304",
                        "compiler",
                        format!("จำนวนอาร์กิวเมนต์ ({}) เกินขีดจำกัดสูงสุด 200", args.len()),
                        "ลดจำนวนพารามิเตอร์หรือส่งเป็นพจนานุกรม/รายการแทน",
                    )
                    .with_span(None, span));
                }
                let argc = args.len() as u8;
                let mark = self.cur().next_reg;
                let base = self.cur_mut().alloc_reg()?;
                // Pre-allocate contiguous window [base, base+1 .. base+argc]
                let mut arg_regs = Vec::with_capacity(args.len());
                for _ in 0..args.len() {
                    arg_regs.push(self.cur_mut().alloc_reg()?);
                }
                self.compile_expr_into(callee, base)?;
                for (a_expr, a_reg) in args.into_iter().zip(arg_regs) {
                    self.compile_expr_into(a_expr, a_reg)?;
                }
                self.cur_mut().emit(Inst::abc(Op::Call, base, argc, 0), span);
                if base != dst {
                    self.cur_mut().emit(Inst::abc(Op::Move, dst, base, 0), span);
                }
                self.cur_mut().free_regs_to(mark);
            }
            ExprKind::Index { target, index } => {
                let mark = self.cur().next_reg;
                let treg = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(target, treg)?;
                let ireg = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(index, ireg)?;
                self.cur_mut().emit(Inst::abc(Op::GetIndex, dst, treg, ireg), span);
                self.cur_mut().free_regs_to(mark);
            }
            ExprKind::GetAttr { target, attr, .. } => {
                let mark = self.cur().next_reg;
                let treg = self.cur_mut().alloc_reg()?;
                self.compile_expr_into(target, treg)?;
                let cidx = self.cur_mut().add_str_const(&attr)?;
                if let Ok(c8) = u8::try_from(cidx) {
                    self.cur_mut().emit(Inst::abc(Op::GetAttr, dst, treg, c8), span);
                } else {
                    self.cur_mut().emit(Inst::abc(Op::GetAttrWide, dst, treg, 0), span);
                    self.cur_mut().emit(Inst(cidx as u32), span);
                }
                self.cur_mut().free_regs_to(mark);
            }
            ExprKind::List(elems) => {
                let mark = self.cur().next_reg;
                let count = elems.len();
                if count == 0 {
                    self.cur_mut().emit(Inst::abc(Op::NewList, dst, 0, 0), span);
                } else if count <= 200 {
                    let start = self.cur().next_reg;
                    let mut regs = Vec::with_capacity(count);
                    for _ in 0..count {
                        regs.push(self.cur_mut().alloc_reg()?);
                    }
                    for (e, r) in elems.into_iter().zip(regs) {
                        self.compile_expr_into(e, r)?;
                    }
                    self.cur_mut().emit(Inst::abc(Op::NewList, dst, start, count as u8), span);
                } else {
                    // Build incrementally for large list literals > 200 items
                    self.cur_mut().emit(Inst::abc(Op::NewList, dst, 0, 0), span);
                    let push_fn = self.cur_mut().add_str_const("เพิ่มท้าย")?;
                    for e in elems {
                        let inner_mark = self.cur().next_reg;
                        let call_base = self.cur_mut().alloc_reg()?;
                        let a0 = self.cur_mut().alloc_reg()?;
                        let a1 = self.cur_mut().alloc_reg()?;
                        self.cur_mut().emit(Inst::abx(Op::GetGlobal, call_base, push_fn), span);
                        self.cur_mut().emit(Inst::abc(Op::Move, a0, dst, 0), span);
                        self.compile_expr_into(e, a1)?;
                        self.cur_mut().emit(Inst::abc(Op::Call, call_base, 2, 0), span);
                        self.cur_mut().free_regs_to(inner_mark);
                    }
                }
                self.cur_mut().free_regs_to(mark);
            }
            ExprKind::Dict(pairs) => {
                let mark = self.cur().next_reg;
                let count = pairs.len();
                if count == 0 {
                    self.cur_mut().emit(Inst::abc(Op::NewDict, dst, 0, 0), span);
                } else if count <= 100 {
                    let start = self.cur().next_reg;
                    let mut kregs = Vec::with_capacity(count);
                    let mut vregs = Vec::with_capacity(count);
                    for _ in 0..count {
                        kregs.push(self.cur_mut().alloc_reg()?);
                        vregs.push(self.cur_mut().alloc_reg()?);
                    }
                    for ((k, v), (kr, vr)) in pairs.into_iter().zip(kregs.into_iter().zip(vregs)) {
                        self.compile_expr_into(k, kr)?;
                        self.compile_expr_into(v, vr)?;
                    }
                    self.cur_mut().emit(Inst::abc(Op::NewDict, dst, start, count as u8), span);
                } else {
                    self.cur_mut().emit(Inst::abc(Op::NewDict, dst, 0, 0), span);
                    for (k, v) in pairs {
                        let inner_mark = self.cur().next_reg;
                        let kr = self.cur_mut().alloc_reg()?;
                        let vr = self.cur_mut().alloc_reg()?;
                        self.compile_expr_into(k, kr)?;
                        self.compile_expr_into(v, vr)?;
                        self.cur_mut().emit(Inst::abc(Op::SetIndex, dst, kr, vr), span);
                        self.cur_mut().free_regs_to(inner_mark);
                    }
                }
                self.cur_mut().free_regs_to(mark);
            }
        }
        Ok(())
    }
}
