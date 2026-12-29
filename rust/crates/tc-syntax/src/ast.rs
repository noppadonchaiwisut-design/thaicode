//! Flat-Arena AST (`Vec<T>` + `u32`/`NonZeroU32` indices) — ZERO `Box<Node>` recursion (DR-V200-06).

use alloc::string::String;
use alloc::vec::Vec;
use core::num::NonZeroU32;
use tc_core::SourceSpan;

use crate::tokens::LiteralValue;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct ExprId(pub NonZeroU32);

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct StmtId(pub NonZeroU32);

impl ExprId {
    #[inline]
    pub const fn index(self) -> usize {
        self.0.get().saturating_sub(1) as usize
    }
}

impl StmtId {
    #[inline]
    pub const fn index(self) -> usize {
        self.0.get().saturating_sub(1) as usize
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum UnaryOp {
    Neg,
    Pos,
    Not,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BinaryOp {
    Add,
    Sub,
    Mul,
    Div,
    Mod,
    Pow,
    Eq,
    Neq,
    Lt,
    Gt,
    Lte,
    Gte,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LogicalOp {
    And,
    Or,
}

#[derive(Debug, Clone, PartialEq)]
pub enum ExprKind {
    Literal(LiteralValue),
    Identifier(String),
    Grouping(ExprId),
    Unary { op: UnaryOp, operand: ExprId },
    Binary { left: ExprId, op: BinaryOp, right: ExprId },
    Logical { left: ExprId, op: LogicalOp, right: ExprId },
    Call { callee: ExprId, args: Vec<ExprId> },
    Index { target: ExprId, index: ExprId },
    GetAttr { target: ExprId, attr: String, attr_span: SourceSpan },
    List(Vec<ExprId>),
    Dict(Vec<(ExprId, ExprId)>),
}

#[derive(Debug, Clone, PartialEq)]
pub struct ExprNode {
    pub kind: ExprKind,
    pub span: SourceSpan,
}

#[derive(Debug, Clone, PartialEq)]
pub struct ImportItem {
    pub name: String,
    pub name_span: SourceSpan,
    pub alias: Option<String>,
    pub alias_span: Option<SourceSpan>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct ElifBranch {
    pub condition: ExprId,
    pub body: Vec<StmtId>,
    pub span: SourceSpan,
}

#[derive(Debug, Clone, PartialEq)]
pub enum StmtKind {
    Import {
        specifier: String,
        specifier_span: SourceSpan,
        alias: String,
        alias_span: SourceSpan,
    },
    FromImport {
        specifier: String,
        specifier_span: SourceSpan,
        items: Vec<ImportItem>,
    },
    Let {
        name: String,
        name_span: SourceSpan,
        value: ExprId,
    },
    Assign {
        name: String,
        name_span: SourceSpan,
        value: ExprId,
    },
    IndexAssign {
        target: ExprId,
        index: ExprId,
        value: ExprId,
    },
    If {
        condition: ExprId,
        then_body: Vec<StmtId>,
        elif_branches: Vec<ElifBranch>,
        else_body: Option<Vec<StmtId>>,
    },
    While {
        condition: ExprId,
        body: Vec<StmtId>,
    },
    For {
        var_name: String,
        var_span: SourceSpan,
        start: ExprId,
        end: ExprId,
        body: Vec<StmtId>,
    },
    FuncDecl {
        name: String,
        name_span: SourceSpan,
        params: Vec<(String, SourceSpan)>,
        body: Vec<StmtId>,
    },
    Return(Option<ExprId>),
    Break,
    Continue,
    Expr(ExprId),
}

#[derive(Debug, Clone, PartialEq)]
pub struct StmtNode {
    pub kind: StmtKind,
    pub span: SourceSpan,
}

#[derive(Debug, Clone, Default)]
pub struct AstArena {
    pub exprs: Vec<ExprNode>,
    pub stmts: Vec<StmtNode>,
    pub program: Vec<StmtId>,
}

impl AstArena {
    pub fn alloc_expr(&mut self, kind: ExprKind, span: SourceSpan) -> ExprId {
        let next = u32::try_from(self.exprs.len().saturating_add(1)).unwrap_or(u32::MAX);
        self.exprs.push(ExprNode { kind, span });
        ExprId(NonZeroU32::new(next).unwrap_or(NonZeroU32::MIN))
    }

    pub fn alloc_stmt(&mut self, kind: StmtKind, span: SourceSpan) -> StmtId {
        let next = u32::try_from(self.stmts.len().saturating_add(1)).unwrap_or(u32::MAX);
        self.stmts.push(StmtNode { kind, span });
        StmtId(NonZeroU32::new(next).unwrap_or(NonZeroU32::MIN))
    }

    #[inline]
    pub fn expr(&self, id: ExprId) -> &ExprNode {
        &self.exprs[id.index()]
    }

    #[inline]
    pub fn stmt(&self, id: StmtId) -> &StmtNode {
        &self.stmts[id.index()]
    }

    pub fn node_count(&self) -> usize {
        self.exprs.len().saturating_add(self.stmts.len())
    }
}

pub fn merge_spans(a: SourceSpan, b: SourceSpan) -> SourceSpan {
    SourceSpan {
        line: a.line,
        end_line: b.end_line,
        col: a.col,
        end_col: b.end_col,
        display_col: a.display_col,
        byte_start: a.byte_start,
        byte_end: b.byte_end,
    }
}
