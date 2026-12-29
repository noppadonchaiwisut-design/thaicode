//! Recursive Descent + Pratt Parser with Panic-Mode Sync for ThaiCode v2.0.0.
//!
//! Targets Flat-Arena `AstArena` (`Vec<ExprNode>`, `Vec<StmtNode>`) and enforces
//! 100% parity with Python `v1.2.0` (`E201–E205`, precedence, chained comparisons,
//! foreign keyword hints, L-value checks, and structural depth/node caps).

use alloc::format;
use alloc::string::{String, ToString};
use alloc::vec::Vec;
use tc_core::error::{Applicability, Diagnostic};
use tc_core::SourceSpan;

use crate::ast::{
    merge_spans, AstArena, BinaryOp, ElifBranch, ExprId, ExprKind, ImportItem, LogicalOp, StmtId,
    StmtKind, UnaryOp,
};
use crate::lexer::tokenize;
use crate::tokens::{CommentTrivia, LiteralValue, Token, TokenKind};

pub const MAX_PARSE_DEPTH: usize = 200;
pub const MAX_AST_NODES: usize = 100_000;
pub const DEFAULT_MAX_ERRORS: usize = 20;

const PREFIX_NOT_RBP: u8 = 28;
const PREFIX_SIGN_RBP: u8 = 60;
const POWER_RBP: u8 = 69;

fn infix_lbp(kind: TokenKind) -> u8 {
    match kind {
        TokenKind::Or => 20,
        TokenKind::And => 25,
        TokenKind::Eq | TokenKind::Neq | TokenKind::Lt | TokenKind::Gt | TokenKind::Lte | TokenKind::GTE => 30,
        TokenKind::Plus | TokenKind::Minus => 40,
        TokenKind::Star | TokenKind::Slash | TokenKind::Percent => 50,
        TokenKind::StarStar => 70,
        TokenKind::LParen | TokenKind::LBracket | TokenKind::Dot => 80,
        _ => 0,
    }
}

fn is_comparison_kind(kind: TokenKind) -> bool {
    matches!(
        kind,
        TokenKind::Eq | TokenKind::Neq | TokenKind::Lt | TokenKind::Gt | TokenKind::Lte | TokenKind::GTE
    )
}

fn foreign_stmt_hint(ident: &str) -> Option<&'static str> {
    match ident {
        "def" | "function" => Some("นิยาม"),
        "let" | "var" | "const" => Some("ให้"),
        "if" => Some("ถ้า"),
        "elif" => Some("หรือถ้า"),
        "else" | "มิฉะนั้น" => Some("ไม่งั้น"),
        "while" => Some("ขณะที่"),
        "for" => Some("สำหรับ"),
        "return" => Some("คืนค่า"),
        "break" => Some("หยุด"),
        "continue" => Some("ข้าม"),
        "import" => Some("นำเข้า"),
        "from" => Some("จาก"),
        _ => None,
    }
}

fn foreign_logical_hint(ident: &str) -> Option<&'static str> {
    match ident {
        "and" => Some("และ"),
        "or" => Some("หรือ"),
        _ => None,
    }
}

fn token_label_th(tok: &Token) -> String {
    match tok.kind {
        TokenKind::Eof => String::from("จุดสิ้นสุดไฟล์ (EOF)"),
        TokenKind::Newline => String::from("การขึ้นบรรทัดใหม่"),
        _ => format!("\"{}\"", tok.lexeme),
    }
}

#[derive(Debug, Clone)]
pub struct ParseOutput {
    pub arena: AstArena,
    pub comments: Vec<CommentTrivia>,
    pub errors: Vec<Diagnostic>,
}

pub fn parse_source(raw_source: &str) -> Result<ParseOutput, Diagnostic> {
    let lex = tokenize(raw_source)?;
    let mut parser = Parser::new(lex.tokens, DEFAULT_MAX_ERRORS, MAX_AST_NODES);
    let arena = parser.parse_program();
    if let Some(first) = parser.errors.into_iter().next() {
        return Err(first);
    }
    Ok(ParseOutput {
        arena,
        comments: lex.comments,
        errors: Vec::new(),
    })
}

pub fn parse_source_collecting(raw_source: &str) -> ParseOutput {
    match tokenize(raw_source) {
        Err(diag) => ParseOutput {
            arena: AstArena::default(),
            comments: Vec::new(),
            errors: alloc::vec![diag],
        },
        Ok(lex) => {
            let mut parser = Parser::new(lex.tokens, DEFAULT_MAX_ERRORS, MAX_AST_NODES);
            let arena = parser.parse_program();
            ParseOutput {
                arena,
                comments: lex.comments,
                errors: parser.errors,
            }
        }
    }
}

struct Parser {
    tokens: Vec<Token>,
    pos: usize,
    depth: usize,
    max_ast_nodes: usize,
    max_errors: usize,
    arena: AstArena,
    errors: Vec<Diagnostic>,
}

impl Parser {
    fn new(mut tokens: Vec<Token>, max_errors: usize, max_ast_nodes: usize) -> Self {
        if tokens.is_empty() || tokens.last().map(|t| t.kind) != Some(TokenKind::Eof) {
            let sp = tokens.last().map(|t| t.span).unwrap_or_default();
            tokens.push(Token {
                kind: TokenKind::Eof,
                lexeme: String::new(),
                literal: LiteralValue::None,
                span: sp,
            });
        }
        Self {
            tokens,
            pos: 0,
            depth: 0,
            max_ast_nodes: max_ast_nodes.max(1),
            max_errors: max_errors.max(1),
            arena: AstArena::default(),
            errors: Vec::new(),
        }
    }

    #[inline]
    fn current(&self) -> &Token {
        &self.tokens[self.pos.min(self.tokens.len().saturating_sub(1))]
    }

    #[inline]
    fn peek(&self, offset: usize) -> &Token {
        let idx = self.pos.saturating_add(offset).min(self.tokens.len().saturating_sub(1));
        &self.tokens[idx]
    }

    #[inline]
    fn advance(&mut self) -> Token {
        let tok = self.current().clone();
        if tok.kind != TokenKind::Eof {
            self.pos = self.pos.saturating_add(1);
        }
        tok
    }

    fn skip_newlines(&mut self) {
        while self.current().kind == TokenKind::Newline {
            self.advance();
        }
    }

    fn push_error(&mut self, diag: Diagnostic) {
        if self.errors.len() < self.max_errors {
            self.errors.push(diag);
        }
    }

    fn check_limits(&mut self, span: SourceSpan) -> Result<(), ()> {
        if self.depth > MAX_PARSE_DEPTH {
            self.push_error(
                Diagnostic::new(
                    "E204",
                    "parser",
                    format!("ความลึกของโครงสร้างไวยากรณ์เกินขีดจำกัดสูงสุด ({})", MAX_PARSE_DEPTH),
                    "ลดการซ้อนวงเล็บหรือบล็อกให้ตื้นลง",
                )
                .with_span(None, span),
            );
            return Err(());
        }
        if self.arena.node_count() >= self.max_ast_nodes {
            self.push_error(
                Diagnostic::new(
                    "E204",
                    "parser",
                    format!("จำนวนโหนด AST เกินขีดจำกัดสูงสุด ({})", self.max_ast_nodes),
                    "แบ่งโค้ดออกเป็นหลายไฟล์หรือฟังก์ชันย่อย",
                )
                .with_span(None, span),
            );
            return Err(());
        }
        Ok(())
    }

    fn synchronize(&mut self) {
        while self.current().kind != TokenKind::Eof {
            if self.current().kind == TokenKind::Newline {
                self.advance();
                return;
            }
            if matches!(
                self.current().kind,
                TokenKind::Import
                    | TokenKind::From
                    | TokenKind::Let
                    | TokenKind::If
                    | TokenKind::Elif
                    | TokenKind::Else
                    | TokenKind::While
                    | TokenKind::For
                    | TokenKind::Func
                    | TokenKind::Return
                    | TokenKind::Break
                    | TokenKind::Continue
                    | TokenKind::End
            ) {
                return;
            }
            self.advance();
        }
    }

    fn expect_stmt_end(&mut self) -> Result<(), ()> {
        match self.current().kind {
            TokenKind::Newline => {
                self.advance();
                Ok(())
            }
            TokenKind::Eof | TokenKind::End | TokenKind::Elif | TokenKind::Else => Ok(()),
            _ => {
                let tok = self.current().clone();
                if tok.kind == TokenKind::Ident {
                    if let Some(th) = foreign_logical_hint(&tok.lexeme) {
                        let mut d = Diagnostic::new(
                            "E201",
                            "parser",
                            format!("ไม่เข้าใจคำสั่ง \"{}\" ในตำแหน่งนี้", tok.lexeme),
                            format!("ตรวจสอบตัวสะกด: คุณหมายถึง \"{}\" หรือไม่?", th),
                        )
                        .with_span(None, tok.span);
                        d.found = Some(tok.lexeme.clone());
                        d.expected.push(th.to_string());
                        d.replacement = Some(th.to_string());
                        d.applicability = Applicability::MachineApplicable;
                        self.push_error(d);
                        return Err(());
                    }
                }
                self.push_error(
                    Diagnostic::new(
                        "E204",
                        "parser",
                        format!("คาดว่าจะพบการขึ้นบรรทัดใหม่หลังจบคำสั่ง แต่พบ {}", token_label_th(&tok)),
                        "แยกคำสั่งแต่ละข้อไว้คนละบรรทัด",
                    )
                    .with_span(None, tok.span),
                );
                Err(())
            }
        }
    }

    fn parse_program(&mut self) -> AstArena {
        self.skip_newlines();
        let mut stmts = Vec::new();
        while self.current().kind != TokenKind::Eof {
            match self.parse_statement() {
                Ok(id) => stmts.push(id),
                Err(()) => self.synchronize(),
            }
            self.skip_newlines();
        }
        self.arena.program = stmts;
        core::mem::take(&mut self.arena)
    }

    fn parse_block(&mut self, stop_at_if_clause: bool) -> Vec<StmtId> {
        let mut body = Vec::new();
        self.skip_newlines();
        while self.current().kind != TokenKind::Eof {
            match self.current().kind {
                TokenKind::End => break,
                TokenKind::Elif | TokenKind::Else if stop_at_if_clause => break,
                _ => {}
            }
            match self.parse_statement() {
                Ok(id) => body.push(id),
                Err(()) => self.synchronize(),
            }
            self.skip_newlines();
        }
        body
    }

    fn parse_statement(&mut self) -> Result<StmtId, ()> {
        let span = self.current().span;
        self.depth = self.depth.saturating_add(1);
        let res = self.parse_statement_inner(span);
        self.depth = self.depth.saturating_sub(1);
        res
    }

    fn parse_statement_inner(&mut self, span: SourceSpan) -> Result<StmtId, ()> {
        self.check_limits(span)?;
        match self.current().kind {
            TokenKind::Import => self.parse_import_stmt(),
            TokenKind::From => self.parse_from_import_stmt(),
            TokenKind::Let => self.parse_let_stmt(),
            TokenKind::If => self.parse_if_stmt(),
            TokenKind::While => self.parse_while_stmt(),
            TokenKind::For => self.parse_for_stmt(),
            TokenKind::Func => self.parse_func_decl(),
            TokenKind::Return => self.parse_return_stmt(),
            TokenKind::Break => {
                let tok = self.advance();
                self.expect_stmt_end()?;
                Ok(self.arena.alloc_stmt(StmtKind::Break, tok.span))
            }
            TokenKind::Continue => {
                let tok = self.advance();
                self.expect_stmt_end()?;
                Ok(self.arena.alloc_stmt(StmtKind::Continue, tok.span))
            }
            TokenKind::Elif | TokenKind::Else | TokenKind::End => {
                let tok = self.advance();
                self.push_error(
                    Diagnostic::new(
                        "E203",
                        "parser",
                        format!("ไม่สามารถใช้คำสั่ง \"{}\" ในตำแหน่งนี้ได้", tok.lexeme),
                        "ตรวจสอบการเปิดและปิดบล็อก ถ้า/ขณะที่/สำหรับ/นิยาม ... จบ ให้ครบคู่",
                    )
                    .with_span(None, tok.span),
                );
                Err(())
            }
            TokenKind::Ident => {
                // Detect foreign statement keywords (e.g. `def foo()`, `if x`, `let a = 1`, `for i = 1 ถึง 3`)
                let cur = self.current().clone();
                let next_kind = self.peek(1).kind;
                if let Some(th) = foreign_stmt_hint(&cur.lexeme) {
                    if !matches!(
                        next_kind,
                        TokenKind::Assign
                            | TokenKind::LParen
                            | TokenKind::LBracket
                            | TokenKind::Dot
                            | TokenKind::Newline
                            | TokenKind::Eof
                            | TokenKind::Plus
                            | TokenKind::Minus
                            | TokenKind::Star
                            | TokenKind::Slash
                            | TokenKind::Percent
                            | TokenKind::StarStar
                            | TokenKind::Eq
                            | TokenKind::Neq
                            | TokenKind::Lt
                            | TokenKind::Gt
                            | TokenKind::Lte
                            | TokenKind::GTE
                    ) || (cur.lexeme == "else" && matches!(next_kind, TokenKind::Newline | TokenKind::Colon))
                    {
                        let mut d = Diagnostic::new(
                            "E201",
                            "parser",
                            format!("ไม่เข้าใจคำสั่ง \"{}\" ในตำแหน่งนี้", cur.lexeme),
                            format!("ตรวจสอบตัวสะกด: คุณหมายถึง \"{}\" หรือไม่?", th),
                        )
                        .with_span(None, cur.span);
                        d.found = Some(cur.lexeme);
                        d.expected.push(th.to_string());
                        d.replacement = Some(th.to_string());
                        d.applicability = Applicability::MaybeIncorrect;
                        self.push_error(d);
                        self.advance();
                        return Err(());
                    }
                }
                self.parse_expr_or_assign_stmt()
            }
            _ => self.parse_expr_or_assign_stmt(),
        }
    }

    fn parse_import_stmt(&mut self) -> Result<StmtId, ()> {
        let kw = self.advance();
        if self.current().kind != TokenKind::StringLit {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E204",
                    "parser",
                    format!("คาดว่าจะพบชื่อโมดูลแบบข้อความหลัง \"นำเข้า\" แต่พบ {}", token_label_th(&tok)),
                    "ใช้รูปแบบ นำเข้า \"ชื่อโมดูล\" เป็น ชื่อแฝง",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        let path_tok = self.advance();
        let specifier = match path_tok.literal {
            LiteralValue::Str(s) => s,
            _ => String::new(),
        };
        if self.current().kind != TokenKind::As {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E201",
                    "parser",
                    format!("คาดว่าจะพบคำว่า \"เป็น\" หลังชื่อโมดูล แต่พบ {}", token_label_th(&tok)),
                    "ระบุชื่อแฝงด้วย นำเข้า \"...\" เป็น ชื่อแฝง",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        self.advance();
        if self.current().kind != TokenKind::Ident {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E204",
                    "parser",
                    format!("คาดว่าจะพบชื่อแฝงหลัง \"เป็น\" แต่พบ {}", token_label_th(&tok)),
                    "ระบุชื่อตัวแปรภาษาไทยหรืออังกฤษหลังคำว่า เป็น",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        let alias_tok = self.advance();
        self.expect_stmt_end()?;
        let sp = merge_spans(kw.span, alias_tok.span);
        Ok(self.arena.alloc_stmt(
            StmtKind::Import {
                specifier,
                specifier_span: path_tok.span,
                alias: alias_tok.lexeme,
                alias_span: alias_tok.span,
            },
            sp,
        ))
    }

    fn parse_from_import_stmt(&mut self) -> Result<StmtId, ()> {
        let kw = self.advance();
        if self.current().kind != TokenKind::StringLit {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E204",
                    "parser",
                    format!("คาดว่าจะพบชื่อโมดูลแบบข้อความหลัง \"จาก\" แต่พบ {}", token_label_th(&tok)),
                    "ใช้รูปแบบ จาก \"ชื่อโมดูล\" นำเข้า รายการ",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        let path_tok = self.advance();
        let specifier = match path_tok.literal {
            LiteralValue::Str(s) => s,
            _ => String::new(),
        };
        if self.current().kind != TokenKind::Import {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E201",
                    "parser",
                    format!("คาดว่าจะพบคำว่า \"นำเข้า\" หลังชื่อโมดูล แต่พบ {}", token_label_th(&tok)),
                    "ใช้รูปแบบ จาก \"ชื่อโมดูล\" นำเข้า ชื่อ1, ชื่อ2",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        self.advance();

        let mut items = Vec::new();
        let mut last_span;
        loop {
            if self.current().kind == TokenKind::Star {
                let tok = self.advance();
                self.push_error(
                    Diagnostic::new(
                        "E201",
                        "parser",
                        "ไม่อนุญาตการนำเข้าแบบ wildcard (*) ในไทยโค้ด",
                        "ระบุชื่อฟังก์ชันหรือตัวแปรที่ต้องการนำเข้าอย่างชัดเจน",
                    )
                    .with_span(None, tok.span),
                );
                return Err(());
            }
            if self.current().kind != TokenKind::Ident {
                let tok = self.current().clone();
                self.push_error(
                    Diagnostic::new(
                        "E204",
                        "parser",
                        format!("คาดว่าจะพบชื่อสมาชิกที่จะนำเข้า แต่พบ {}", token_label_th(&tok)),
                        "ระบุชื่อสมาชิกหลังคำว่า นำเข้า",
                    )
                    .with_span(None, tok.span),
                );
                return Err(());
            }
            let name_tok = self.advance();
            last_span = name_tok.span;
            let (alias, alias_span) = if self.current().kind == TokenKind::As {
                self.advance();
                if self.current().kind != TokenKind::Ident {
                    let tok = self.current().clone();
                    self.push_error(
                        Diagnostic::new(
                            "E204",
                            "parser",
                            format!("คาดว่าจะพบชื่อแฝงหลัง \"เป็น\" แต่พบ {}", token_label_th(&tok)),
                            "ระบุชื่อแฝงหลัง เป็น",
                        )
                        .with_span(None, tok.span),
                    );
                    return Err(());
                }
                let a = self.advance();
                last_span = a.span;
                (Some(a.lexeme), Some(a.span))
            } else {
                (None, None)
            };
            items.push(ImportItem {
                name: name_tok.lexeme,
                name_span: name_tok.span,
                alias,
                alias_span,
            });
            if self.current().kind == TokenKind::Comma {
                self.advance();
            } else {
                break;
            }
        }
        self.expect_stmt_end()?;
        Ok(self.arena.alloc_stmt(
            StmtKind::FromImport {
                specifier,
                specifier_span: path_tok.span,
                items,
            },
            merge_spans(kw.span, last_span),
        ))
    }

    fn parse_let_stmt(&mut self) -> Result<StmtId, ()> {
        let kw = self.advance();
        if self.current().kind != TokenKind::Ident {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E204",
                    "parser",
                    format!("คาดว่าจะพบชื่อตัวแปรหลัง \"ให้\" แต่พบ {}", token_label_th(&tok)),
                    "ใช้รูปแบบ ให้ ชื่อตัวแปร = ค่า",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        let name_tok = self.advance();
        if self.current().kind != TokenKind::Assign {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E204",
                    "parser",
                    format!("คาดว่าจะพบเครื่องหมาย \"=\" หลังชื่อตัวแปร \"{}\" แต่พบ {}", name_tok.lexeme, token_label_th(&tok)),
                    "เติม = ตามด้วยค่าเริ่มต้น",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        self.advance();
        let val = self.parse_expr(0)?;
        let val_span = self.arena.expr(val).span;
        self.expect_stmt_end()?;
        Ok(self.arena.alloc_stmt(
            StmtKind::Let {
                name: name_tok.lexeme,
                name_span: name_tok.span,
                value: val,
            },
            merge_spans(kw.span, val_span),
        ))
    }

    fn parse_if_stmt(&mut self) -> Result<StmtId, ()> {
        let kw = self.advance();
        let cond = self.parse_expr(0)?;
        if self.current().kind == TokenKind::Newline {
            self.advance();
        }
        let then_body = self.parse_block(true);
        let mut elif_branches = Vec::new();
        let mut else_body: Option<Vec<StmtId>> = None;

        loop {
            match self.current().kind {
                TokenKind::Elif => {
                    let elif_tok = self.advance();
                    if else_body.is_some() {
                        self.push_error(
                            Diagnostic::new(
                                "E203",
                                "parser",
                                "ไม่สามารถใช้คำสั่ง \"หรือถ้า\" ต่อหลัง \"ไม่งั้น\" ได้",
                                "ย้ายบล็อก \"หรือถ้า\" ไปไว้ก่อนบล็อก \"ไม่งั้น\"",
                            )
                            .with_span(None, elif_tok.span),
                        );
                        return Err(());
                    }
                    let c = self.parse_expr(0)?;
                    if self.current().kind == TokenKind::Newline {
                        self.advance();
                    }
                    let b = self.parse_block(true);
                    let end_sp = b
                        .last()
                        .map(|&id| self.arena.stmt(id).span)
                        .unwrap_or_else(|| self.arena.expr(c).span);
                    elif_branches.push(ElifBranch {
                        condition: c,
                        body: b,
                        span: merge_spans(elif_tok.span, end_sp),
                    });
                }
                TokenKind::Else => {
                    let else_tok = self.advance();
                    if else_body.is_some() {
                        self.push_error(
                            Diagnostic::new(
                                "E203",
                                "parser",
                                "ไม่สามารถใช้คำสั่ง \"ไม่งั้น\" ต่อหลัง \"ไม่งั้น\" ได้",
                                "มีบล็อก \"ไม่งั้น\" ได้เพียง 1 บล็อกต่อคำสั่ง \"ถ้า\"",
                            )
                            .with_span(None, else_tok.span),
                        );
                        return Err(());
                    }
                    if self.current().kind == TokenKind::Newline {
                        self.advance();
                    }
                    else_body = Some(self.parse_block(true));
                }
                TokenKind::End => {
                    let end_tok = self.advance();
                    self.expect_stmt_end()?;
                    return Ok(self.arena.alloc_stmt(
                        StmtKind::If {
                            condition: cond,
                            then_body,
                            elif_branches,
                            else_body,
                        },
                        merge_spans(kw.span, end_tok.span),
                    ));
                }
                _ => {
                    let tok = self.current().clone();
                    self.push_error(
                        Diagnostic::new(
                            "E202",
                            "parser",
                            format!("คาดว่าจะพบ \"จบ\" เพื่อปิดคู่กับ \"ถ้า\" ก่อน {}", token_label_th(&tok)),
                            format!("เติม \"จบ\" ให้ครบคู่กับ \"ถ้า\" ที่บรรทัด {}", kw.span.line),
                        )
                        .with_span(None, tok.span),
                    );
                    return Err(());
                }
            }
        }
    }

    fn parse_while_stmt(&mut self) -> Result<StmtId, ()> {
        let kw = self.advance();
        let cond = self.parse_expr(0)?;
        if self.current().kind == TokenKind::Newline {
            self.advance();
        }
        let body = self.parse_block(false);
        if self.current().kind != TokenKind::End {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E202",
                    "parser",
                    format!("คาดว่าจะพบ \"จบ\" เพื่อปิดคู่กับ \"ขณะที่\" ก่อน {}", token_label_th(&tok)),
                    format!("เติม \"จบ\" ให้ครบคู่กับ \"ขณะที่\" ที่บรรทัด {}", kw.span.line),
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        let end_tok = self.advance();
        self.expect_stmt_end()?;
        Ok(self.arena.alloc_stmt(
            StmtKind::While {
                condition: cond,
                body,
            },
            merge_spans(kw.span, end_tok.span),
        ))
    }

    fn parse_for_stmt(&mut self) -> Result<StmtId, ()> {
        let kw = self.advance();
        if self.current().kind != TokenKind::Ident {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E204",
                    "parser",
                    format!("คาดว่าจะพบชื่อตัวแปรนับหลัง \"สำหรับ\" แต่พบ {}", token_label_th(&tok)),
                    "ใช้รูปแบบ สำหรับ ก = 1 ถึง 10",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        let var_tok = self.advance();
        if self.current().kind != TokenKind::Assign {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E204",
                    "parser",
                    format!("คาดว่าจะพบ \"=\" ในคำสั่งสำหรับ แต่พบ {}", token_label_th(&tok)),
                    "ใช้รูปแบบ สำหรับ ก = ค่าเริ่ม ถึง ค่าจบ",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        self.advance();
        let start = self.parse_expr(0)?;
        if self.current().kind != TokenKind::To {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E201",
                    "parser",
                    format!("คาดว่าจะพบคำว่า \"ถึง\" ในคำสั่งสำหรับ แต่พบ {}", token_label_th(&tok)),
                    "ใช้รูปแบบ สำหรับ ก = ค่าเริ่ม ถึง ค่าจบ",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        self.advance();
        let end = self.parse_expr(0)?;
        if self.current().kind == TokenKind::Newline {
            self.advance();
        }
        let body = self.parse_block(false);
        if self.current().kind != TokenKind::End {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E202",
                    "parser",
                    format!("คาดว่าจะพบ \"จบ\" เพื่อปิดคู่กับ \"สำหรับ\" ก่อน {}", token_label_th(&tok)),
                    format!("เติม \"จบ\" ให้ครบคู่กับ \"สำหรับ\" ที่บรรทัด {}", kw.span.line),
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        let end_tok = self.advance();
        self.expect_stmt_end()?;
        Ok(self.arena.alloc_stmt(
            StmtKind::For {
                var_name: var_tok.lexeme,
                var_span: var_tok.span,
                start,
                end,
                body,
            },
            merge_spans(kw.span, end_tok.span),
        ))
    }

    fn parse_func_decl(&mut self) -> Result<StmtId, ()> {
        let kw = self.advance();
        if self.current().kind != TokenKind::Ident {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E204",
                    "parser",
                    format!("คาดว่าจะพบชื่อฟังก์ชันหลัง \"นิยาม\" แต่พบ {}", token_label_th(&tok)),
                    "ใช้รูปแบบ นิยาม ชื่อฟังก์ชัน(พารามิเตอร์)",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        let name_tok = self.advance();
        if self.current().kind != TokenKind::LParen {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E204",
                    "parser",
                    format!("คาดว่าจะพบ \"(\" หลังชื่อฟังก์ชัน \"{}\" แต่พบ {}", name_tok.lexeme, token_label_th(&tok)),
                    "เติมวงเล็บ () หลังชื่อฟังก์ชัน",
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        let lparen = self.advance();
        let mut params = Vec::new();
        if self.current().kind != TokenKind::RParen {
            loop {
                if self.current().kind != TokenKind::Ident {
                    let tok = self.current().clone();
                    self.push_error(
                        Diagnostic::new(
                            "E204",
                            "parser",
                            format!("คาดว่าจะพบชื่อพารามิเตอร์ แต่พบ {}", token_label_th(&tok)),
                            "ใช้ชื่อพารามิเตอร์ที่ถูกต้องและไม่ทิ้งคอมมาต่อท้าย",
                        )
                        .with_span(None, tok.span),
                    );
                    return Err(());
                }
                let p = self.advance();
                params.push((p.lexeme, p.span));
                if self.current().kind == TokenKind::Comma {
                    self.advance();
                } else {
                    break;
                }
            }
        }
        if self.current().kind != TokenKind::RParen {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E202",
                    "parser",
                    format!("คาดว่าจะพบ \")\" เพื่อปิดคู่กับ \"(\" ก่อน {}", token_label_th(&tok)),
                    format!("เติม \")\" ให้ครบคู่ที่บรรทัด {}", lparen.span.line),
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        self.advance();
        if self.current().kind == TokenKind::Newline {
            self.advance();
        }
        let body = self.parse_block(false);
        if self.current().kind != TokenKind::End {
            let tok = self.current().clone();
            self.push_error(
                Diagnostic::new(
                    "E202",
                    "parser",
                    format!("คาดว่าจะพบ \"จบ\" เพื่อปิดคู่กับ \"นิยาม\" ก่อน {}", token_label_th(&tok)),
                    format!("เติม \"จบ\" ให้ครบคู่กับ \"นิยาม\" ที่บรรทัด {}", kw.span.line),
                )
                .with_span(None, tok.span),
            );
            return Err(());
        }
        let end_tok = self.advance();
        self.expect_stmt_end()?;
        Ok(self.arena.alloc_stmt(
            StmtKind::FuncDecl {
                name: name_tok.lexeme,
                name_span: name_tok.span,
                params,
                body,
            },
            merge_spans(kw.span, end_tok.span),
        ))
    }

    fn parse_return_stmt(&mut self) -> Result<StmtId, ()> {
        let kw = self.advance();
        let (val, end_span) = if matches!(
            self.current().kind,
            TokenKind::Newline | TokenKind::Eof | TokenKind::End | TokenKind::Elif | TokenKind::Else
        ) {
            (None, kw.span)
        } else {
            let e = self.parse_expr(0)?;
            let sp = self.arena.expr(e).span;
            (Some(e), sp)
        };
        self.expect_stmt_end()?;
        Ok(self.arena.alloc_stmt(StmtKind::Return(val), merge_spans(kw.span, end_span)))
    }

    fn parse_expr_or_assign_stmt(&mut self) -> Result<StmtId, ()> {
        let lhs = self.parse_expr(0)?;
        if self.current().kind == TokenKind::Assign {
            let _eq = self.advance();
            let rhs = self.parse_expr(0)?;
            let lhs_node = self.arena.expr(lhs).clone();
            let rhs_span = self.arena.expr(rhs).span;
            let stmt = match lhs_node.kind {
                ExprKind::Identifier(name) => StmtKind::Assign {
                    name,
                    name_span: lhs_node.span,
                    value: rhs,
                },
                ExprKind::Index { target, index } => StmtKind::IndexAssign {
                    target,
                    index,
                    value: rhs,
                },
                _ => {
                    self.push_error(
                        Diagnostic::new(
                            "E205",
                            "parser",
                            "เป้าหมายฝั่งซ้ายของเครื่องหมาย \"=\" ไม่ถูกต้อง ไม่สามารถกำหนดค่าให้นิพจน์นี้ได้",
                            "ใช้ชื่อตัวแปร (เช่น \"ก = ค่า\") หรือดัชนี/คีย์ (เช่น \"รายการ[0] = ค่า\") เป็นฝั่งซ้าย หรือใช้ \"==\" เพื่อเปรียบเทียบ",
                        )
                        .with_span(None, lhs_node.span),
                    );
                    return Err(());
                }
            };
            self.expect_stmt_end()?;
            return Ok(self.arena.alloc_stmt(stmt, merge_spans(lhs_node.span, rhs_span)));
        }
        let sp = self.arena.expr(lhs).span;
        self.expect_stmt_end()?;
        Ok(self.arena.alloc_stmt(StmtKind::Expr(lhs), sp))
    }

    fn parse_expr(&mut self, min_bp: u8) -> Result<ExprId, ()> {
        let span = self.current().span;
        self.depth = self.depth.saturating_add(1);
        let res = self.parse_expr_inner(min_bp, span);
        self.depth = self.depth.saturating_sub(1);
        res
    }

    fn parse_expr_inner(&mut self, min_bp: u8, span: SourceSpan) -> Result<ExprId, ()> {
        self.check_limits(span)?;
        let mut left = self.parse_prefix()?;

        loop {
            let kind = self.current().kind;

            // Detect foreign logical operator `and` / `or` in expression position -> E201
            if kind == TokenKind::Ident {
                if let Some(th) = foreign_logical_hint(&self.current().lexeme) {
                    let tok = self.advance();
                    let mut d = Diagnostic::new(
                        "E201",
                        "parser",
                        format!("ไม่เข้าใจคำสั่ง \"{}\" ในตำแหน่งนี้", tok.lexeme),
                        format!("ตรวจสอบตัวสะกด: คุณหมายถึง \"{}\" หรือไม่?", th),
                    )
                    .with_span(None, tok.span);
                    d.found = Some(tok.lexeme);
                    d.expected.push(th.to_string());
                    d.replacement = Some(th.to_string());
                    d.applicability = Applicability::MachineApplicable;
                    self.push_error(d);
                    return Err(());
                }
            }

            let lbp = infix_lbp(kind);
            if lbp == 0 || lbp < min_bp {
                break;
            }

            // Reject chained comparisons (`a < b < c` -> E204)
            if is_comparison_kind(kind) {
                if let ExprKind::Binary { op, .. } = self.arena.expr(left).kind {
                    if matches!(
                        op,
                        BinaryOp::Eq | BinaryOp::Neq | BinaryOp::Lt | BinaryOp::Gt | BinaryOp::Lte | BinaryOp::Gte
                    ) {
                        let tok = self.advance();
                        self.push_error(
                            Diagnostic::new(
                                "E204",
                                "parser",
                                "ไม่อนุญาตการเปรียบเทียบต่อเนื่อง (เช่น a < b < c) ในไทยโค้ด",
                                "แยกเงื่อนไขเปรียบเทียบด้วยคำว่า \"และ\" เช่น a < b และ b < c",
                            )
                            .with_span(None, tok.span),
                        );
                        return Err(());
                    }
                }
            }

            if kind == TokenKind::LParen {
                let lp = self.advance();
                let mut args = Vec::new();
                if self.current().kind != TokenKind::RParen {
                    loop {
                        args.push(self.parse_expr(0)?);
                        if self.current().kind == TokenKind::Comma {
                            self.advance();
                            if self.current().kind == TokenKind::RParen {
                                let tok = self.current().clone();
                                self.push_error(
                                    Diagnostic::new(
                                        "E204",
                                        "parser",
                                        "ไม่อนุญาตคอมมาต่อท้ายในอาร์กิวเมนต์ของฟังก์ชัน",
                                        "ลบคอมมาตัวสุดท้ายออกก่อน \")\"",
                                    )
                                    .with_span(None, tok.span),
                                );
                                return Err(());
                            }
                        } else {
                            break;
                        }
                    }
                }
                if self.current().kind != TokenKind::RParen {
                    let tok = self.current().clone();
                    self.push_error(
                        Diagnostic::new(
                            "E202",
                            "parser",
                            format!("คาดว่าจะพบ \")\" เพื่อปิดคู่กับ \"(\" ก่อน {}", token_label_th(&tok)),
                            format!("เติม \")\" ให้ครบคู่ที่บรรทัด {}", lp.span.line),
                        )
                        .with_span(None, tok.span),
                    );
                    return Err(());
                }
                let rp = self.advance();
                let sp = merge_spans(self.arena.expr(left).span, rp.span);
                left = self.arena.alloc_expr(ExprKind::Call { callee: left, args }, sp);
                continue;
            }

            if kind == TokenKind::LBracket {
                let lb = self.advance();
                let idx = self.parse_expr(0)?;
                if self.current().kind != TokenKind::RBracket {
                    let tok = self.current().clone();
                    self.push_error(
                        Diagnostic::new(
                            "E202",
                            "parser",
                            format!("คาดว่าจะพบ \"]\" เพื่อปิดคู่กับ \"[\" ก่อน {}", token_label_th(&tok)),
                            format!("เติม \"]\" ให้ครบคู่ที่บรรทัด {}", lb.span.line),
                        )
                        .with_span(None, tok.span),
                    );
                    return Err(());
                }
                let rb = self.advance();
                let sp = merge_spans(self.arena.expr(left).span, rb.span);
                left = self.arena.alloc_expr(ExprKind::Index { target: left, index: idx }, sp);
                continue;
            }

            if kind == TokenKind::Dot {
                self.advance();
                if self.current().kind != TokenKind::Ident {
                    let tok = self.current().clone();
                    self.push_error(
                        Diagnostic::new(
                            "E204",
                            "parser",
                            format!("คาดว่าจะพบชื่อสมาชิกหลัง \".\" แต่พบ {}", token_label_th(&tok)),
                            "ระบุชื่อสมาชิกหลังเครื่องหมายจุด เช่น โมดูล.ฟังก์ชัน",
                        )
                        .with_span(None, tok.span),
                    );
                    return Err(());
                }
                let attr = self.advance();
                let sp = merge_spans(self.arena.expr(left).span, attr.span);
                left = self.arena.alloc_expr(
                    ExprKind::GetAttr {
                        target: left,
                        attr: attr.lexeme,
                        attr_span: attr.span,
                    },
                    sp,
                );
                continue;
            }

            let op_tok = self.advance();
            let rbp = if kind == TokenKind::StarStar {
                POWER_RBP
            } else {
                lbp.saturating_add(1)
            };
            let right = self.parse_expr(rbp)?;
            let sp = merge_spans(self.arena.expr(left).span, self.arena.expr(right).span);
            left = match op_tok.kind {
                TokenKind::And => self.arena.alloc_expr(
                    ExprKind::Logical { left, op: LogicalOp::And, right },
                    sp,
                ),
                TokenKind::Or => self.arena.alloc_expr(
                    ExprKind::Logical { left, op: LogicalOp::Or, right },
                    sp,
                ),
                _ => {
                    let bin = match op_tok.kind {
                        TokenKind::Plus => BinaryOp::Add,
                        TokenKind::Minus => BinaryOp::Sub,
                        TokenKind::Star => BinaryOp::Mul,
                        TokenKind::Slash => BinaryOp::Div,
                        TokenKind::Percent => BinaryOp::Mod,
                        TokenKind::StarStar => BinaryOp::Pow,
                        TokenKind::Eq => BinaryOp::Eq,
                        TokenKind::Neq => BinaryOp::Neq,
                        TokenKind::Lt => BinaryOp::Lt,
                        TokenKind::Gt => BinaryOp::Gt,
                        TokenKind::Lte => BinaryOp::Lte,
                        TokenKind::GTE => BinaryOp::Gte,
                        _ => unreachable!(),
                    };
                    self.arena.alloc_expr(ExprKind::Binary { left, op: bin, right }, sp)
                }
            };
        }

        Ok(left)
    }

    fn parse_prefix(&mut self) -> Result<ExprId, ()> {
        let tok = self.current().clone();
        match tok.kind {
            TokenKind::IntLit | TokenKind::FloatLit | TokenKind::StringLit | TokenKind::True | TokenKind::False | TokenKind::Nil => {
                self.advance();
                Ok(self.arena.alloc_expr(ExprKind::Literal(tok.literal), tok.span))
            }
            TokenKind::Ident => {
                self.advance();
                Ok(self.arena.alloc_expr(ExprKind::Identifier(tok.lexeme), tok.span))
            }
            TokenKind::Not => {
                self.advance();
                let operand = self.parse_expr(PREFIX_NOT_RBP)?;
                let sp = merge_spans(tok.span, self.arena.expr(operand).span);
                Ok(self.arena.alloc_expr(ExprKind::Unary { op: UnaryOp::Not, operand }, sp))
            }
            TokenKind::Minus => {
                self.advance();
                let operand = self.parse_expr(PREFIX_SIGN_RBP)?;
                let sp = merge_spans(tok.span, self.arena.expr(operand).span);
                Ok(self.arena.alloc_expr(ExprKind::Unary { op: UnaryOp::Neg, operand }, sp))
            }
            TokenKind::Plus => {
                self.advance();
                let operand = self.parse_expr(PREFIX_SIGN_RBP)?;
                let sp = merge_spans(tok.span, self.arena.expr(operand).span);
                Ok(self.arena.alloc_expr(ExprKind::Unary { op: UnaryOp::Pos, operand }, sp))
            }
            TokenKind::LParen => {
                let lp = self.advance();
                let inner = self.parse_expr(0)?;
                if self.current().kind != TokenKind::RParen {
                    let t = self.current().clone();
                    self.push_error(
                        Diagnostic::new(
                            "E202",
                            "parser",
                            format!("คาดว่าจะพบ \")\" เพื่อปิดคู่กับ \"(\" ก่อน {}", token_label_th(&t)),
                            format!("เติม \")\" ให้ครบคู่ที่บรรทัด {}", lp.span.line),
                        )
                        .with_span(None, t.span),
                    );
                    return Err(());
                }
                let rp = self.advance();
                Ok(self.arena.alloc_expr(ExprKind::Grouping(inner), merge_spans(lp.span, rp.span)))
            }
            TokenKind::LBracket => {
                let lb = self.advance();
                let mut elems = Vec::new();
                if self.current().kind != TokenKind::RBracket {
                    loop {
                        elems.push(self.parse_expr(0)?);
                        if self.current().kind == TokenKind::Comma {
                            self.advance();
                            if self.current().kind == TokenKind::RBracket {
                                let t = self.current().clone();
                                self.push_error(
                                    Diagnostic::new(
                                        "E204",
                                        "parser",
                                        "ไม่อนุญาตคอมมาต่อท้ายในรายการ [...]",
                                        "ลบคอมมาตัวสุดท้ายออกก่อน \"]\"",
                                    )
                                    .with_span(None, t.span),
                                );
                                return Err(());
                            }
                        } else {
                            break;
                        }
                    }
                }
                if self.current().kind != TokenKind::RBracket {
                    let t = self.current().clone();
                    self.push_error(
                        Diagnostic::new(
                            "E202",
                            "parser",
                            format!("คาดว่าจะพบ \"]\" เพื่อปิดคู่กับ \"[\" ก่อน {}", token_label_th(&t)),
                            format!("เติม \"]\" ให้ครบคู่ที่บรรทัด {}", lb.span.line),
                        )
                        .with_span(None, t.span),
                    );
                    return Err(());
                }
                let rb = self.advance();
                Ok(self.arena.alloc_expr(ExprKind::List(elems), merge_spans(lb.span, rb.span)))
            }
            TokenKind::LBrace => {
                let lb = self.advance();
                let mut pairs = Vec::new();
                while self.current().kind != TokenKind::RBrace && self.current().kind != TokenKind::Eof {
                    let k = self.parse_expr(0)?;
                    if self.current().kind != TokenKind::Colon {
                        let t = self.current().clone();
                        self.push_error(
                            Diagnostic::new(
                                "E204",
                                "parser",
                                format!("คาดว่าจะพบ \":\" คั่นคีย์และค่าในพจนานุกรม แต่พบ {}", token_label_th(&t)),
                                "ใช้รูปแบบ { \"คีย์\": ค่า }",
                            )
                            .with_span(None, t.span),
                        );
                        return Err(());
                    }
                    self.advance();
                    let v = self.parse_expr(0)?;
                    pairs.push((k, v));
                    if self.current().kind == TokenKind::Comma {
                        self.advance();
                        // Trailing comma IS allowed in ThaiDict literals!
                    } else {
                        break;
                    }
                }
                if self.current().kind != TokenKind::RBrace {
                    let t = self.current().clone();
                    self.push_error(
                        Diagnostic::new(
                            "E202",
                            "parser",
                            format!("คาดว่าจะพบ \"}}\" เพื่อปิดคู่กับ \"{{\"\x20ก่อน {}", token_label_th(&t)),
                            format!("เติม \"}}\" ให้ครบคู่ที่บรรทัด {}", lb.span.line),
                        )
                        .with_span(None, t.span),
                    );
                    return Err(());
                }
                let rb = self.advance();
                Ok(self.arena.alloc_expr(ExprKind::Dict(pairs), merge_spans(lb.span, rb.span)))
            }
            _ => {
                self.push_error(
                    Diagnostic::new(
                        "E204",
                        "parser",
                        format!("คาดว่าจะพบค่าหรือนิพจน์ในตำแหน่งนี้ แต่พบ {}", token_label_th(&tok)),
                        "เติมค่า ตัวแปร หรือนิพจน์ให้สมบูรณ์",
                    )
                    .with_span(None, tok.span),
                );
                Err(())
            }
        }
    }
}
