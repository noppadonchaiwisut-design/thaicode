//! Canonical Formatter (`thc fmt`) with Wadler-Lindig width budget, comment preservation,
//! multi-EOL handling (`\n`, `\r\n`, `\r`), and Fail-Closed `I1` (`E640`) / `I3` (`E641`).

use alloc::format;
use alloc::string::{String, ToString};
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;
use tc_unicode::position::strip_leading_bom;
use tc_unicode::width::{text_display_width, DEFAULT_TAB_WIDTH};

use crate::ast::{AstArena, BinaryOp, ExprId, ExprKind, LogicalOp, StmtId, StmtKind, UnaryOp};
use crate::parser::parse_source;
use crate::tokens::{CommentTrivia, LiteralValue};

pub const DEFAULT_MAX_WIDTH: usize = 80;
pub const INDENT_SIZE: usize = 4;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EolPolicy {
    Lf,
    Crlf,
    Preserve,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FormatResult {
    pub formatted: String,
    pub changed: bool,
    pub eol: &'static str,
    pub max_width: usize,
}

fn detect_eol(content: &str, policy: EolPolicy) -> Result<&'static str, Diagnostic> {
    let bytes = content.as_bytes();
    let mut has_lf = false;
    let mut has_crlf = false;
    let mut has_cr = false;
    let mut i = 0usize;
    while i < bytes.len() {
        match bytes[i] {
            b'\r' => {
                if bytes.get(i.saturating_add(1)) == Some(&b'\n') {
                    has_crlf = true;
                    i = i.saturating_add(2);
                } else {
                    has_cr = true;
                    i = i.saturating_add(1);
                }
            }
            b'\n' => {
                has_lf = true;
                i = i.saturating_add(1);
            }
            _ => i = i.saturating_add(1),
        }
    }
    match policy {
        EolPolicy::Lf => Ok("\n"),
        EolPolicy::Crlf => Ok("\r\n"),
        EolPolicy::Preserve => {
            let kinds = (has_lf as u8).saturating_add(has_crlf as u8).saturating_add(has_cr as u8);
            if kinds > 1 {
                return Err(Diagnostic::new(
                    "E642",
                    "fmt",
                    "ตรวจพบตัวจบบรรทัดผสมกัน (Mixed EOL) ในโหมด --eol preserve",
                    "ปรับตัวจบบรรทัดให้สม่ำเสมอ หรือใช้ --eol lf (ค่าเริ่มต้น)",
                )
                .with_span(None, SourceSpan::point(1, 1, 1, 0)));
            }
            if has_crlf {
                Ok("\r\n")
            } else if has_cr {
                Ok("\r")
            } else {
                Ok("\n")
            }
        }
    }
}

pub fn format_source(raw_source: &str, max_width: usize, eol_policy: EolPolicy) -> Result<FormatResult, Diagnostic> {
    let (content, _) = strip_leading_bom(raw_source);
    let eol = detect_eol(content, eol_policy)?;
    let parsed = parse_source(raw_source)?;

    let mut ctx = Printer {
        arena: &parsed.arena,
        comments: &parsed.comments,
        comment_cursor: 0,
        max_width: max_width.max(20),
        eol,
        out: String::with_capacity(content.len().saturating_add(64)),
    };
    ctx.print_stmt_list(&parsed.arena.program, 0);
    ctx.flush_remaining_comments(0);

    let formatted = ctx.out;

    // Fail-Closed Invariant I1 & I3 Verification: re-parse formatted output and verify
    // 100% comment sequence parity (E640) and canonical AST equivalence (E641).
    let reparsed = parse_source(&formatted).map_err(|_| {
        Diagnostic::new(
            "E641",
            "fmt",
            "ต้นไม้ไวยากรณ์หลังจัดรูปแบบไม่สมมูลกับต้นฉบับ (I3 Fail-Closed: re-parse failed)",
            "ยกเลิกการเขียนทับไฟล์แล้ว กรุณารายงานบั๊กพร้อมโค้ดตัวอย่าง",
        )
        .with_span(None, SourceSpan::point(1, 1, 1, 0))
    })?;

    let orig_comments: Vec<&str> = parsed.comments.iter().map(|c| c.text.trim_end()).collect();
    let new_comments: Vec<&str> = reparsed.comments.iter().map(|c| c.text.trim_end()).collect();
    if orig_comments != new_comments {
        return Err(Diagnostic::new(
            "E640",
            "fmt",
            format!(
                "ตัวจัดรูปแบบไม่สามารถรักษาคอมเมนต์ครบถ้วน (I1 Fail-Closed: เดิม {} หลังจัดรูป {})",
                orig_comments.len(),
                new_comments.len()
            ),
            "ยกเลิกการเขียนทับไฟล์แล้ว กรุณารายงานบั๊กพร้อมโค้ดตัวอย่าง",
        )
        .with_span(None, SourceSpan::point(1, 1, 1, 0)));
    }

    let orig_canon = canonical_program(&parsed.arena);
    let new_canon = canonical_program(&reparsed.arena);
    if orig_canon != new_canon {
        return Err(Diagnostic::new(
            "E641",
            "fmt",
            "ต้นไม้ไวยากรณ์หลังจัดรูปแบบไม่สมมูลกับต้นฉบับ (I3 Fail-Closed: AST mismatch)",
            "ยกเลิกการเขียนทับไฟล์แล้ว กรุณารายงานบั๊กพร้อมโค้ดตัวอย่าง",
        )
        .with_span(None, SourceSpan::point(1, 1, 1, 0)));
    }

    let changed = formatted != content;
    Ok(FormatResult {
        formatted,
        changed,
        eol,
        max_width: max_width.max(20),
    })
}

struct Printer<'a> {
    arena: &'a AstArena,
    comments: &'a [CommentTrivia],
    comment_cursor: usize,
    max_width: usize,
    eol: &'static str,
    out: String,
}

impl<'a> Printer<'a> {
    fn push_indent(&mut self, level: usize) {
        let spaces = level.saturating_mul(INDENT_SIZE);
        for _ in 0..spaces {
            self.out.push(' ');
        }
    }

    fn flush_comments_before(&mut self, byte_limit: u32, level: usize) {
        while self.comment_cursor < self.comments.len() {
            let c = &self.comments[self.comment_cursor];
            if c.span.byte_start >= byte_limit {
                break;
            }
            self.push_indent(level);
            self.out.push_str(c.text.trim_end());
            self.out.push_str(self.eol);
            self.comment_cursor = self.comment_cursor.saturating_add(1);
        }
    }

    fn flush_trailing_comment_on_line(&mut self, line: u32) {
        if self.comment_cursor < self.comments.len() {
            let c = &self.comments[self.comment_cursor];
            if c.is_trailing && c.span.line == line {
                self.out.push_str("  ");
                self.out.push_str(c.text.trim_end());
                self.comment_cursor = self.comment_cursor.saturating_add(1);
            }
        }
    }

    fn flush_remaining_comments(&mut self, level: usize) {
        while self.comment_cursor < self.comments.len() {
            let c = &self.comments[self.comment_cursor];
            self.push_indent(level);
            self.out.push_str(c.text.trim_end());
            self.out.push_str(self.eol);
            self.comment_cursor = self.comment_cursor.saturating_add(1);
        }
    }

    fn print_stmt_list(&mut self, stmts: &[StmtId], level: usize) {
        for &sid in stmts {
            let node = self.arena.stmt(sid);
            self.flush_comments_before(node.span.byte_start, level);
            self.print_stmt(sid, level);
        }
    }

    fn print_stmt(&mut self, sid: StmtId, level: usize) {
        let node = self.arena.stmt(sid);
        let end_line = node.span.end_line;
        match &node.kind {
            StmtKind::Import { specifier, alias, .. } => {
                self.push_indent(level);
                self.out.push_str("นำเข้า ");
                self.out.push_str(&quote_string(specifier));
                self.out.push_str(" เป็น ");
                self.out.push_str(alias);
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::FromImport { specifier, items, .. } => {
                self.push_indent(level);
                self.out.push_str("จาก ");
                self.out.push_str(&quote_string(specifier));
                self.out.push_str(" นำเข้า ");
                for (idx, it) in items.iter().enumerate() {
                    if idx > 0 {
                        self.out.push_str(", ");
                    }
                    self.out.push_str(&it.name);
                    if let Some(a) = &it.alias {
                        self.out.push_str(" เป็น ");
                        self.out.push_str(a);
                    }
                }
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::Let { name, value, .. } => {
                self.push_indent(level);
                self.out.push_str("ให้ ");
                self.out.push_str(name);
                self.out.push_str(" = ");
                let expr_str = self.format_expr(*value, level);
                self.out.push_str(&expr_str);
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::Assign { name, value, .. } => {
                self.push_indent(level);
                self.out.push_str(name);
                self.out.push_str(" = ");
                let expr_str = self.format_expr(*value, level);
                self.out.push_str(&expr_str);
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::IndexAssign { target, index, value } => {
                self.push_indent(level);
                let t = self.format_expr(*target, level);
                let idx = self.format_expr(*index, level);
                let v = self.format_expr(*value, level);
                self.out.push_str(&t);
                self.out.push('[');
                self.out.push_str(&idx);
                self.out.push_str("] = ");
                self.out.push_str(&v);
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::If { condition, then_body, elif_branches, else_body } => {
                self.push_indent(level);
                self.out.push_str("ถ้า ");
                let c = self.format_expr(*condition, level);
                self.out.push_str(&c);
                self.flush_trailing_comment_on_line(self.arena.expr(*condition).span.end_line);
                self.out.push_str(self.eol);
                self.print_stmt_list(then_body, level.saturating_add(1));
                for br in elif_branches {
                    self.flush_comments_before(br.span.byte_start, level.saturating_add(1));
                    self.push_indent(level);
                    self.out.push_str("หรือถ้า ");
                    let bc = self.format_expr(br.condition, level);
                    self.out.push_str(&bc);
                    self.flush_trailing_comment_on_line(self.arena.expr(br.condition).span.end_line);
                    self.out.push_str(self.eol);
                    self.print_stmt_list(&br.body, level.saturating_add(1));
                }
                if let Some(eb) = else_body {
                    if let Some(&first_else) = eb.first() {
                        self.flush_comments_before(self.arena.stmt(first_else).span.byte_start, level.saturating_add(1));
                    }
                    self.push_indent(level);
                    self.out.push_str("ไม่งั้น");
                    self.out.push_str(self.eol);
                    self.print_stmt_list(eb, level.saturating_add(1));
                }
                self.flush_comments_before(node.span.byte_end, level.saturating_add(1));
                self.push_indent(level);
                self.out.push_str("จบ");
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::While { condition, body } => {
                self.push_indent(level);
                self.out.push_str("ขณะที่ ");
                let c = self.format_expr(*condition, level);
                self.out.push_str(&c);
                self.flush_trailing_comment_on_line(self.arena.expr(*condition).span.end_line);
                self.out.push_str(self.eol);
                self.print_stmt_list(body, level.saturating_add(1));
                self.flush_comments_before(node.span.byte_end, level.saturating_add(1));
                self.push_indent(level);
                self.out.push_str("จบ");
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::For { var_name, start, end, body, .. } => {
                self.push_indent(level);
                self.out.push_str("สำหรับ ");
                self.out.push_str(var_name);
                self.out.push_str(" = ");
                let s = self.format_expr(*start, level);
                let e = self.format_expr(*end, level);
                self.out.push_str(&s);
                self.out.push_str(" ถึง ");
                self.out.push_str(&e);
                self.flush_trailing_comment_on_line(self.arena.expr(*end).span.end_line);
                self.out.push_str(self.eol);
                self.print_stmt_list(body, level.saturating_add(1));
                self.flush_comments_before(node.span.byte_end, level.saturating_add(1));
                self.push_indent(level);
                self.out.push_str("จบ");
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::FuncDecl { name, params, body, .. } => {
                self.push_indent(level);
                self.out.push_str("นิยาม ");
                self.out.push_str(name);
                self.out.push('(');
                for (idx, (p, _)) in params.iter().enumerate() {
                    if idx > 0 {
                        self.out.push_str(", ");
                    }
                    self.out.push_str(p);
                }
                self.out.push(')');
                self.flush_trailing_comment_on_line(node.span.line);
                self.out.push_str(self.eol);
                self.print_stmt_list(body, level.saturating_add(1));
                self.flush_comments_before(node.span.byte_end, level.saturating_add(1));
                self.push_indent(level);
                self.out.push_str("จบ");
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::Return(opt_expr) => {
                self.push_indent(level);
                self.out.push_str("คืนค่า");
                if let Some(eid) = opt_expr {
                    self.out.push(' ');
                    let s = self.format_expr(*eid, level);
                    self.out.push_str(&s);
                }
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::Break => {
                self.push_indent(level);
                self.out.push_str("หยุด");
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::Continue => {
                self.push_indent(level);
                self.out.push_str("ข้าม");
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
            StmtKind::Expr(eid) => {
                self.push_indent(level);
                let s = self.format_expr(*eid, level);
                self.out.push_str(&s);
                self.flush_trailing_comment_on_line(end_line);
                self.out.push_str(self.eol);
            }
        }
    }

    fn format_expr(&self, eid: ExprId, level: usize) -> String {
        let node = self.arena.expr(eid);
        match &node.kind {
            ExprKind::Literal(lit) => match lit {
                LiteralValue::None => String::from("ว่าง"),
                LiteralValue::Bool(true) => String::from("จริง"),
                LiteralValue::Bool(false) => String::from("เท็จ"),
                LiteralValue::Int(n) => n.to_string(),
                LiteralValue::BigInt(s) => s.clone(),
                LiteralValue::Float(f) => format_float_lit(*f),
                LiteralValue::Str(s) => quote_string(s),
            },
            ExprKind::Identifier(name) => name.clone(),
            ExprKind::Grouping(inner) => format!("({})", self.format_expr(*inner, level)),
            ExprKind::Unary { op, operand } => {
                let s = self.format_expr(*operand, level);
                match op {
                    UnaryOp::Neg => format!("-{}", s),
                    UnaryOp::Pos => format!("+{}", s),
                    UnaryOp::Not => format!("ไม่ {}", s),
                }
            }
            ExprKind::Binary { left, op, right } => {
                let l = self.format_expr(*left, level);
                let r = self.format_expr(*right, level);
                let sym = match op {
                    BinaryOp::Add => "+",
                    BinaryOp::Sub => "-",
                    BinaryOp::Mul => "*",
                    BinaryOp::Div => "/",
                    BinaryOp::Mod => "%",
                    BinaryOp::Pow => "**",
                    BinaryOp::Eq => "==",
                    BinaryOp::Neq => "!=",
                    BinaryOp::Lt => "<",
                    BinaryOp::Gt => ">",
                    BinaryOp::Lte => "<=",
                    BinaryOp::Gte => ">=",
                };
                format!("{} {} {}", l, sym, r)
            }
            ExprKind::Logical { left, op, right } => {
                let l = self.format_expr(*left, level);
                let r = self.format_expr(*right, level);
                let sym = match op {
                    LogicalOp::And => "และ",
                    LogicalOp::Or => "หรือ",
                };
                format!("{} {} {}", l, sym, r)
            }
            ExprKind::Call { callee, args } => {
                let c = self.format_expr(*callee, level);
                let rendered: Vec<String> = args.iter().map(|&a| self.format_expr(a, level)).collect();
                let flat = format!("{}({})", c, rendered.join(", "));
                let indent_w = level.saturating_mul(INDENT_SIZE);
                if rendered.len() > 1 && indent_w.saturating_add(text_display_width(&flat, DEFAULT_TAB_WIDTH, 1)) > self.max_width {
                    let inner_indent = " ".repeat(level.saturating_add(1).saturating_mul(INDENT_SIZE));
                    let close_indent = " ".repeat(indent_w);
                    let mut out = format!("{}({}", c, self.eol);
                    for (idx, a) in rendered.iter().enumerate() {
                        out.push_str(&inner_indent);
                        out.push_str(a);
                        if idx.saturating_add(1) < rendered.len() {
                            out.push(',');
                        }
                        out.push_str(self.eol);
                    }
                    out.push_str(&close_indent);
                    out.push(')');
                    out
                } else {
                    flat
                }
            }
            ExprKind::Index { target, index } => {
                format!("{}[{}]", self.format_expr(*target, level), self.format_expr(*index, level))
            }
            ExprKind::GetAttr { target, attr, .. } => {
                format!("{}.{}", self.format_expr(*target, level), attr)
            }
            ExprKind::List(elems) => {
                let rendered: Vec<String> = elems.iter().map(|&e| self.format_expr(e, level)).collect();
                let flat = format!("[{}]", rendered.join(", "));
                let indent_w = level.saturating_mul(INDENT_SIZE);
                if rendered.len() > 1 && indent_w.saturating_add(text_display_width(&flat, DEFAULT_TAB_WIDTH, 1)) > self.max_width {
                    let inner_indent = " ".repeat(level.saturating_add(1).saturating_mul(INDENT_SIZE));
                    let close_indent = " ".repeat(indent_w);
                    let mut out = format!("[{}", self.eol);
                    for (idx, e) in rendered.iter().enumerate() {
                        out.push_str(&inner_indent);
                        out.push_str(e);
                        if idx.saturating_add(1) < rendered.len() {
                            out.push(',');
                        }
                        out.push_str(self.eol);
                    }
                    out.push_str(&close_indent);
                    out.push(']');
                    out
                } else {
                    flat
                }
            }
            ExprKind::Dict(pairs) => {
                if pairs.is_empty() {
                    return String::from("{}");
                }
                let rendered: Vec<String> = pairs
                    .iter()
                    .map(|&(k, v)| format!("{}: {}", self.format_expr(k, level), self.format_expr(v, level)))
                    .collect();
                let flat = format!("{{ {} }}", rendered.join(", "));
                let indent_w = level.saturating_mul(INDENT_SIZE);
                if rendered.len() > 1 && indent_w.saturating_add(text_display_width(&flat, DEFAULT_TAB_WIDTH, 1)) > self.max_width {
                    let inner_indent = " ".repeat(level.saturating_add(1).saturating_mul(INDENT_SIZE));
                    let close_indent = " ".repeat(indent_w);
                    let mut out = format!("{{{}", self.eol);
                    for item in &rendered {
                        out.push_str(&inner_indent);
                        out.push_str(item);
                        out.push(',');
                        out.push_str(self.eol);
                    }
                    out.push_str(&close_indent);
                    out.push('}');
                    out
                } else {
                    flat
                }
            }
        }
    }
}

fn quote_string(s: &str) -> String {
    let mut out = String::with_capacity(s.len().saturating_add(2));
    out.push('"');
    for ch in s.chars() {
        match ch {
            '\\' => out.push_str("\\\\"),
            '"' => out.push_str("\\\""),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\0' => out.push_str("\\0"),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn format_float_lit(f: f64) -> String {
    let norm = if f == 0.0 { 0.0 } else { f };
    let s = norm.to_string();
    if s.contains('.') || s.contains('e') || s.contains('E') {
        s
    } else {
        format!("{}.0", s)
    }
}

/// Span-free canonical AST serialization for Fail-Closed Invariant `I3` verification.
fn canonical_program(arena: &AstArena) -> String {
    let mut out = String::new();
    for &sid in &arena.program {
        canon_stmt(arena, sid, &mut out);
        out.push(';');
    }
    out
}

fn canon_stmt(arena: &AstArena, sid: StmtId, out: &mut String) {
    match &arena.stmt(sid).kind {
        StmtKind::Import { specifier, alias, .. } => {
            out.push_str(&format!("IMP({},{})", specifier, alias));
        }
        StmtKind::FromImport { specifier, items, .. } => {
            out.push_str(&format!("FIMP({}:", specifier));
            for it in items {
                out.push_str(&format!("{}:{:?},", it.name, it.alias));
            }
            out.push(')');
        }
        StmtKind::Let { name, value, .. } => {
            out.push_str(&format!("LET({}=", name));
            canon_expr(arena, *value, out);
            out.push(')');
        }
        StmtKind::Assign { name, value, .. } => {
            out.push_str(&format!("ASN({}=", name));
            canon_expr(arena, *value, out);
            out.push(')');
        }
        StmtKind::IndexAssign { target, index, value } => {
            out.push_str("IASN(");
            canon_expr(arena, *target, out);
            out.push('[');
            canon_expr(arena, *index, out);
            out.push_str("]=");
            canon_expr(arena, *value, out);
            out.push(')');
        }
        StmtKind::If { condition, then_body, elif_branches, else_body } => {
            out.push_str("IF(");
            canon_expr(arena, *condition, out);
            out.push('{');
            for &s in then_body { canon_stmt(arena, s, out); out.push(';'); }
            out.push('}');
            for b in elif_branches {
                out.push_str("ELIF(");
                canon_expr(arena, b.condition, out);
                out.push('{');
                for &s in &b.body { canon_stmt(arena, s, out); out.push(';'); }
                out.push_str("})");
            }
            if let Some(eb) = else_body {
                out.push_str("ELSE{");
                for &s in eb { canon_stmt(arena, s, out); out.push(';'); }
                out.push('}');
            }
            out.push(')');
        }
        StmtKind::While { condition, body } => {
            out.push_str("WHILE(");
            canon_expr(arena, *condition, out);
            out.push('{');
            for &s in body { canon_stmt(arena, s, out); out.push(';'); }
            out.push_str("})");
        }
        StmtKind::For { var_name, start, end, body, .. } => {
            out.push_str(&format!("FOR({}=", var_name));
            canon_expr(arena, *start, out);
            out.push_str("..");
            canon_expr(arena, *end, out);
            out.push('{');
            for &s in body { canon_stmt(arena, s, out); out.push(';'); }
            out.push_str("})");
        }
        StmtKind::FuncDecl { name, params, body, .. } => {
            out.push_str(&format!("FN({}(", name));
            for (p, _) in params { out.push_str(p); out.push(','); }
            out.push_str("){");
            for &s in body { canon_stmt(arena, s, out); out.push(';'); }
            out.push_str("})");
        }
        StmtKind::Return(opt) => {
            out.push_str("RET(");
            if let Some(e) = opt { canon_expr(arena, *e, out); }
            out.push(')');
        }
        StmtKind::Break => out.push_str("BRK"),
        StmtKind::Continue => out.push_str("CNT"),
        StmtKind::Expr(e) => {
            out.push_str("EX(");
            canon_expr(arena, *e, out);
            out.push(')');
        }
    }
}

fn canon_expr(arena: &AstArena, eid: ExprId, out: &mut String) {
    match &arena.expr(eid).kind {
        ExprKind::Literal(l) => out.push_str(&format!("LIT({:?})", l)),
        ExprKind::Identifier(n) => out.push_str(&format!("ID({})", n)),
        ExprKind::Grouping(e) => {
            out.push_str("GRP(");
            canon_expr(arena, *e, out);
            out.push(')');
        }
        ExprKind::Unary { op, operand } => {
            out.push_str(&format!("UN({:?},", op));
            canon_expr(arena, *operand, out);
            out.push(')');
        }
        ExprKind::Binary { left, op, right } => {
            out.push_str(&format!("BIN({:?},", op));
            canon_expr(arena, *left, out);
            out.push(',');
            canon_expr(arena, *right, out);
            out.push(')');
        }
        ExprKind::Logical { left, op, right } => {
            out.push_str(&format!("LOG({:?},", op));
            canon_expr(arena, *left, out);
            out.push(',');
            canon_expr(arena, *right, out);
            out.push(')');
        }
        ExprKind::Call { callee, args } => {
            out.push_str("CALL(");
            canon_expr(arena, *callee, out);
            out.push('[');
            for &a in args { canon_expr(arena, a, out); out.push(','); }
            out.push_str("])");
        }
        ExprKind::Index { target, index } => {
            out.push_str("IDX(");
            canon_expr(arena, *target, out);
            out.push(',');
            canon_expr(arena, *index, out);
            out.push(')');
        }
        ExprKind::GetAttr { target, attr, .. } => {
            out.push_str("ATTR(");
            canon_expr(arena, *target, out);
            out.push('.');
            out.push_str(attr);
            out.push(')');
        }
        ExprKind::List(es) => {
            out.push_str("LST[");
            for &e in es { canon_expr(arena, e, out); out.push(','); }
            out.push(']');
        }
        ExprKind::Dict(ps) => {
            out.push_str("DCT{");
            for &(k, v) in ps {
                canon_expr(arena, k, out);
                out.push(':');
                canon_expr(arena, v, out);
                out.push(',');
            }
            out.push('}');
        }
    }
}
