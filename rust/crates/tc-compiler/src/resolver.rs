//! Single-pass Static Lexical Resolver (`E251–E255`) with 2-Frame `ForStmt` matching.

use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;
use tc_syntax::ast::{AstArena, ExprId, ExprKind, StmtId, StmtKind};

#[derive(Debug, Default, Clone)]
pub struct ResolvedInfo {
    pub errors: Vec<Diagnostic>,
}

struct ScopeFrame {
    vars: BTreeMap<String, (bool, SourceSpan)>,
}

struct Resolver<'a> {
    arena: &'a AstArena,
    scopes: Vec<ScopeFrame>,
    in_function: bool,
    loop_depth: usize,
    errors: Vec<Diagnostic>,
}

pub fn resolve_program(arena: &AstArena) -> ResolvedInfo {
    let mut r = Resolver {
        arena,
        scopes: Vec::new(),
        in_function: false,
        loop_depth: 0,
        errors: Vec::new(),
    };
    for &sid in &arena.program {
        r.resolve_stmt(sid);
    }
    ResolvedInfo { errors: r.errors }
}

impl<'a> Resolver<'a> {
    fn begin_scope(&mut self) {
        self.scopes.push(ScopeFrame {
            vars: BTreeMap::new(),
        });
    }

    fn end_scope(&mut self) {
        self.scopes.pop();
    }

    fn declare(&mut self, name: &str, span: SourceSpan, is_param: bool, fn_name: Option<&str>) {
        let Some(top) = self.scopes.last_mut() else {
            return;
        };
        if top.vars.contains_key(name) {
            let msg = if is_param {
                format!(
                    "พารามิเตอร์ \"{}\" ซ้ำกันในนิยามฟังก์ชัน \"{}\"",
                    name,
                    fn_name.unwrap_or("")
                )
            } else {
                format!("ชื่อ \"{}\" ถูกประกาศไว้แล้วในขอบเขตท้องถิ่นเดียวกัน", name)
            };
            self.errors.push(
                Diagnostic::new(
                    "E254",
                    "resolver",
                    msg,
                    "เปลี่ยนชื่อตัวแปร/พารามิเตอร์ไม่ให้ซ้ำกัน หรือใช้ \"ชื่อ = ...\" หากต้องการแก้ไขค่าเดิม",
                )
                .with_span(None, span),
            );
            return;
        }
        top.vars.insert(String::from(name), (false, span));
    }

    fn define(&mut self, name: &str) {
        if let Some(top) = self.scopes.last_mut() {
            if let Some(entry) = top.vars.get_mut(name) {
                entry.0 = true;
            }
        }
    }

    fn resolve_block(&mut self, stmts: &[StmtId]) {
        self.begin_scope();
        for &sid in stmts {
            self.resolve_stmt(sid);
        }
        self.end_scope();
    }

    fn resolve_stmt(&mut self, sid: StmtId) {
        let node = self.arena.stmt(sid);
        let span = node.span;
        match &node.kind {
            StmtKind::Import { .. } => {
                if !self.scopes.is_empty() {
                    self.errors.push(
                        Diagnostic::new(
                            "E255",
                            "resolver",
                            "คำสั่งนำเข้า (\"นำเข้า\") ใช้ได้เฉพาะระดับบนสุดของไฟล์เท่านั้น",
                            "ย้ายคำสั่ง \"นำเข้า\" ไปไว้ที่ระดับบนสุดของไฟล์",
                        )
                        .with_span(None, span),
                    );
                }
            }
            StmtKind::FromImport { items, .. } => {
                if !self.scopes.is_empty() {
                    self.errors.push(
                        Diagnostic::new(
                            "E255",
                            "resolver",
                            "คำสั่งนำเข้า (\"จาก ... นำเข้า\") ใช้ได้เฉพาะระดับบนสุดของไฟล์เท่านั้น",
                            "ย้ายคำสั่ง \"จาก ... นำเข้า\" ไปไว้ที่ระดับบนสุดของไฟล์",
                        )
                        .with_span(None, span),
                    );
                }
                let mut seen: BTreeMap<&str, SourceSpan> = BTreeMap::new();
                for it in items {
                    let (bname, bspan) = match (&it.alias, it.alias_span) {
                        (Some(a), Some(sp)) => (a.as_str(), sp),
                        _ => (it.name.as_str(), it.name_span),
                    };
                    if seen.contains_key(bname) {
                        self.errors.push(
                            Diagnostic::new(
                                "E254",
                                "resolver",
                                format!("ชื่อ \"{}\" ซ้ำกันภายในคำสั่ง \"จาก ... นำเข้า\" เดียวกัน", bname),
                                "ลบชื่อที่ซ้ำกันออก หรือตั้งชื่อแฝงใหม่ด้วยคำว่า \"เป็น\"",
                            )
                            .with_span(None, bspan),
                        );
                    } else {
                        seen.insert(bname, bspan);
                    }
                }
            }
            StmtKind::Let { name, name_span, value } => {
                self.declare(name, *name_span, false, None);
                self.resolve_expr(*value);
                self.define(name);
            }
            StmtKind::Assign { value, .. } => {
                self.resolve_expr(*value);
            }
            StmtKind::IndexAssign { target, index, value } => {
                self.resolve_expr(*target);
                self.resolve_expr(*index);
                self.resolve_expr(*value);
            }
            StmtKind::If { condition, then_body, elif_branches, else_body } => {
                self.resolve_expr(*condition);
                self.resolve_block(then_body);
                for br in elif_branches {
                    self.resolve_expr(br.condition);
                    self.resolve_block(&br.body);
                }
                if let Some(eb) = else_body {
                    self.resolve_block(eb);
                }
            }
            StmtKind::While { condition, body } => {
                self.resolve_expr(*condition);
                self.loop_depth = self.loop_depth.saturating_add(1);
                self.resolve_block(body);
                self.loop_depth = self.loop_depth.saturating_sub(1);
            }
            StmtKind::For { var_name, var_span, start, end, body } => {
                self.resolve_expr(*start);
                self.resolve_expr(*end);
                // 2-Frame Lexical Scope: loop_env (counter) -> body_env (body)
                self.begin_scope();
                self.declare(var_name, *var_span, false, None);
                self.define(var_name);
                self.loop_depth = self.loop_depth.saturating_add(1);
                self.resolve_block(body);
                self.loop_depth = self.loop_depth.saturating_sub(1);
                self.end_scope();
            }
            StmtKind::FuncDecl { name, name_span, params, body } => {
                self.declare(name, *name_span, false, None);
                self.define(name);
                let prev_fn = self.in_function;
                let prev_loop = self.loop_depth;
                self.in_function = true;
                // Reset loop depth inside nested functions so หยุด/ข้าม cannot escape (E252)
                self.loop_depth = 0;
                self.begin_scope();
                for (pname, pspan) in params {
                    self.declare(pname, *pspan, true, Some(name));
                    self.define(pname);
                }
                for &bsid in body {
                    self.resolve_stmt(bsid);
                }
                self.end_scope();
                self.in_function = prev_fn;
                self.loop_depth = prev_loop;
            }
            StmtKind::Return(opt_expr) => {
                if !self.in_function {
                    self.errors.push(
                        Diagnostic::new(
                            "E251",
                            "resolver",
                            "ไม่สามารถใช้คำสั่ง \"คืนค่า\" นอกฟังก์ชันได้",
                            "ใช้คำสั่ง \"คืนค่า\" ภายในบล็อก \"นิยาม ... จบ\" เท่านั้น",
                        )
                        .with_span(None, span),
                    );
                }
                if let Some(e) = opt_expr {
                    self.resolve_expr(*e);
                }
            }
            StmtKind::Break => {
                if self.loop_depth == 0 {
                    self.errors.push(
                        Diagnostic::new(
                            "E252",
                            "resolver",
                            "ไม่สามารถใช้คำสั่ง \"หยุด\" นอกลูปได้",
                            "ใช้คำสั่ง \"หยุด\" ภายในลูป \"ขณะที่\" หรือ \"สำหรับ\" เท่านั้น",
                        )
                        .with_span(None, span),
                    );
                }
            }
            StmtKind::Continue => {
                if self.loop_depth == 0 {
                    self.errors.push(
                        Diagnostic::new(
                            "E252",
                            "resolver",
                            "ไม่สามารถใช้คำสั่ง \"ข้าม\" นอกลูปได้",
                            "ใช้คำสั่ง \"ข้าม\" ภายในลูป \"ขณะที่\" หรือ \"สำหรับ\" เท่านั้น",
                        )
                        .with_span(None, span),
                    );
                }
            }
            StmtKind::Expr(e) => {
                self.resolve_expr(*e);
            }
        }
    }

    fn resolve_expr(&mut self, eid: ExprId) {
        let node = self.arena.expr(eid);
        let span = node.span;
        match &node.kind {
            ExprKind::Literal(_) => {}
            ExprKind::Identifier(name) => {
                if let Some(top) = self.scopes.last() {
                    if let Some(&(defined, _)) = top.vars.get(name) {
                        if !defined {
                            self.errors.push(
                                Diagnostic::new(
                                    "E253",
                                    "resolver",
                                    format!("ไม่สามารถอ่านตัวแปรท้องถิ่น \"{}\" ในนิพจน์ค่าเริ่มต้นของตัวเองได้", name),
                                    format!("เปลี่ยนชื่อตัวแปรใหม่หรือกำหนดค่าให้ \"{}\" เสร็จก่อนนำไปใช้งาน", name),
                                )
                                .with_span(None, span),
                            );
                        }
                    }
                }
            }
            ExprKind::Grouping(e) | ExprKind::Unary { operand: e, .. } => {
                self.resolve_expr(*e);
            }
            ExprKind::Binary { left, right, .. } | ExprKind::Logical { left, right, .. } => {
                self.resolve_expr(*left);
                self.resolve_expr(*right);
            }
            ExprKind::Call { callee, args } => {
                self.resolve_expr(*callee);
                for &a in args {
                    self.resolve_expr(a);
                }
            }
            ExprKind::Index { target, index } => {
                self.resolve_expr(*target);
                self.resolve_expr(*index);
            }
            ExprKind::GetAttr { target, .. } => {
                self.resolve_expr(*target);
            }
            ExprKind::List(elems) => {
                for &e in elems {
                    self.resolve_expr(e);
                }
            }
            ExprKind::Dict(pairs) => {
                for &(k, v) in pairs {
                    self.resolve_expr(k);
                    self.resolve_expr(v);
                }
            }
        }
    }
}
