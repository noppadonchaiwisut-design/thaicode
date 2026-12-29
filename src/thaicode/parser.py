"""Recursive Descent + Pratt Parser with Panic-Mode Sync for ThaiCode v0.3.

Implements ThaiCode v0.3 Spec Section 3 (ImportStmt, FromImportStmt, GetAttrExpr,
DOT at PREC_CALL=80, E205 on GetAttrExpr L-Value, Wildcard rejection) and
Parse Diagnostics (E201–E205) using Python's standard library only.
"""

from __future__ import annotations

from collections.abc import Sequence

from thaicode.ast_nodes import (
    AssignStmt,
    BinaryExpr,
    BreakStmt,
    CallExpr,
    ContinueStmt,
    DictLiteralExpr,
    ElifBranch,
    Expr,
    ExprStmt,
    ForStmt,
    FromImportStmt,
    FuncDecl,
    GetAttrExpr,
    GroupingExpr,
    IdentifierExpr,
    IfStmt,
    ImportItem,
    ImportStmt,
    IndexAssignStmt,
    IndexExpr,
    LetStmt,
    ListLiteralExpr,
    LiteralExpr,
    LogicalExpr,
    Program,
    ReturnStmt,
    Stmt,
    UnaryExpr,
    WhileStmt,
    merge_spans,
)
from thaicode.diagnostics import (
    ParseError,
    describe_token_th,
    make_e201,
    make_e202,
    make_e203,
    make_e204,
    make_e205,
    suggest_keyword,
    token_found_label,
)
from thaicode.lexer import tokenize
from thaicode.text_width import DEFAULT_TAB_WIDTH
from thaicode.tokens import SourceSpan, Token, TokenType

MAX_PARSE_DEPTH: int = 200
MAX_AST_NODES: int = 100_000
DEFAULT_MAX_ERRORS: int = 20

# Foreign/Python statement keyword -> ThaiCode canonical keyword hints (v1.0.0 W1)
_FOREIGN_STMT_KEYWORD_HINTS: dict[str, str] = {
    "def": "นิยาม",
    "function": "นิยาม",
    "let": "ให้",
    "var": "ให้",
    "const": "ให้",
    "if": "ถ้า",
    "elif": "หรือถ้า",
    "else": "ไม่งั้น",
    "while": "ขณะที่",
    "for": "สำหรับ",
    "return": "คืนค่า",
    "break": "หยุด",
    "continue": "ข้าม",
    "import": "นำเข้า",
    "from": "จาก",
}

_FOREIGN_LOGICAL_KEYWORD_HINTS: dict[str, str] = {
    "and": "และ",
    "or": "หรือ",
}

# Spec Section 3.1: Left Binding Power (lbp) for infix & postfix tokens.
# Stop tokens (NEWLINE, EOF, ), ], ,, จบ, มิฉะนั้น, หรือถ้า, ถึง, =) default to 0.
_INFIX_LBP: dict[TokenType, int] = {
    TokenType.OR: 20,
    TokenType.AND: 25,
    TokenType.EQ: 30,
    TokenType.NEQ: 30,
    TokenType.LT: 30,
    TokenType.GT: 30,
    TokenType.LTE: 30,
    TokenType.GTE: 30,
    TokenType.PLUS: 40,
    TokenType.MINUS: 40,
    TokenType.STAR: 50,
    TokenType.SLASH: 50,
    TokenType.PERCENT: 50,
    TokenType.STAR_STAR: 70,
    TokenType.LPAREN: 80,
    TokenType.LBRACKET: 80,
    TokenType.DOT: 80,
}

_PREFIX_NOT_RBP: int = 28
_PREFIX_SIGN_RBP: int = 60
_POWER_RBP: int = 69  # Right-associative: lbp 70, rbp 69

_COMPARISON_TOKEN_TYPES: frozenset[TokenType] = frozenset(
    {
        TokenType.EQ,
        TokenType.NEQ,
        TokenType.LT,
        TokenType.GT,
        TokenType.LTE,
        TokenType.GTE,
    }
)

_COMPARISON_OPS: frozenset[str] = frozenset({"==", "!=", "<", ">", "<=", ">="})

_LOGICAL_TOKEN_TYPES: frozenset[TokenType] = frozenset({TokenType.AND, TokenType.OR})

# Candidate Thai keywords used by difflib (E201)
_STATEMENT_KEYWORDS: tuple[str, ...] = (
    "ให้",
    "ถ้า",
    "หรือถ้า",
    "ไม่งั้น",
    "ขณะที่",
    "สำหรับ",
    "หยุด",
    "ข้าม",
    "นิยาม",
    "คืนค่า",
    "จบ",
    "นำเข้า",
    "จาก",
)

_LOGICAL_KEYWORDS: tuple[str, ...] = ("และ", "หรือ")

# Tokens that cannot legally follow a bare IDENT in an expression or assignment,
# indicating the leading IDENT may be a misspelled statement keyword (e.g., T11).
_MISSPELLED_STMT_FOLLOWERS: frozenset[TokenType] = frozenset(
    {
        TokenType.IDENT,
        TokenType.NUMBER,
        TokenType.STRING,
        TokenType.TRUE,
        TokenType.FALSE,
        TokenType.NIL,
        TokenType.NOT,
    }
)

# Tokens that can start an expression (used to detect misspelled infix logical keywords).
_EXPR_START_TOKENS: frozenset[TokenType] = frozenset(
    {
        TokenType.IDENT,
        TokenType.NUMBER,
        TokenType.STRING,
        TokenType.TRUE,
        TokenType.FALSE,
        TokenType.NIL,
        TokenType.NOT,
        TokenType.MINUS,
        TokenType.PLUS,
        TokenType.LPAREN,
        TokenType.LBRACKET,
        TokenType.LBRACE,
    }
)

# Statement-boundary tokens for Panic-Mode Synchronization.
_SYNC_BOUNDARY_TOKENS: frozenset[TokenType] = frozenset(
    {
        TokenType.IMPORT,
        TokenType.FROM,
        TokenType.LET,
        TokenType.IF,
        TokenType.ELIF,
        TokenType.ELSE,
        TokenType.WHILE,
        TokenType.FOR,
        TokenType.FUNC,
        TokenType.RETURN,
        TokenType.BREAK,
        TokenType.CONTINUE,
        TokenType.END,
        TokenType.EOF,
    }
)

_BLOCK_STOP_END: frozenset[TokenType] = frozenset({TokenType.END, TokenType.EOF})
_IF_BLOCK_STOP: frozenset[TokenType] = frozenset(
    {TokenType.ELIF, TokenType.ELSE, TokenType.END, TokenType.EOF}
)


class _ParseAbort(Exception):
    """Internal control-flow exception to unwind a failed statement into Panic-Mode Sync."""


class Parser:
    """Recursive Descent + Pratt Parser for ThaiCode v0.1.

    Supports both collecting multiple errors via Panic-Mode Synchronization
    (``parse_collecting()``) and fail-fast raising of the first ``ParseError``
    (``parse()``) for the Exception Firewall.
    """

    def __init__(
        self,
        tokens: Sequence[Token],
        max_errors: int = DEFAULT_MAX_ERRORS,
        max_ast_nodes: int = MAX_AST_NODES,
    ) -> None:
        if not tokens:
            eof_span = SourceSpan(0, 0, 1, 1, 1, 1, 1)
            self._tokens: tuple[Token, ...] = (Token(TokenType.EOF, "", None, eof_span),)
        elif tokens[-1].type is not TokenType.EOF:
            last = tokens[-1].span
            eof_span = SourceSpan(
                offset_start=last.offset_end,
                offset_end=last.offset_end,
                line=last.line,
                col=last.end_col,
                end_col=last.end_col,
                display_col=last.display_end_col,
                display_end_col=last.display_end_col,
            )
            self._tokens = (*tokens, Token(TokenType.EOF, "", None, eof_span))
        else:
            self._tokens = tuple(tokens)

        self._pos: int = 0
        self._depth: int = 0
        self._node_count: int = 0
        self._max_ast_nodes: int = max(1, max_ast_nodes)
        self._max_errors: int = max(1, max_errors)
        self.errors: list[ParseError] = []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def parse_collecting(self) -> tuple[Program, list[ParseError]]:
        """Parse the token stream, collecting errors via Panic-Mode Sync."""
        self._pos = 0
        self._depth = 0
        self._node_count = 0
        self.errors = []

        statements: list[Stmt] = []
        self._skip_newlines()

        while not self._is_at_end() and len(self.errors) < self._max_errors:
            before_pos = self._pos
            try:
                stmt = self._parse_stmt()
                if stmt is not None:
                    statements.append(stmt)
            except _ParseAbort:
                self._synchronize()
            self._skip_newlines()

            # Guarantee forward progress to prevent infinite loops under any malformed input.
            if self._pos == before_pos and not self._is_at_end():
                self._advance()

        if statements:
            prog_span = merge_spans(statements[0].span, statements[-1].span)
        else:
            prog_span = self._peek().span

        return Program(statements=tuple(statements), span=prog_span), list(self.errors)

    def parse(self) -> Program:
        """Parse the token stream and raise the first ``ParseError`` if any errors occur."""
        program, errors = self.parse_collecting()
        if errors:
            raise errors[0]
        return program

    # ------------------------------------------------------------------
    # Token Cursor & Depth Utilities
    # ------------------------------------------------------------------

    def _peek(self, lookahead: int = 0) -> Token:
        idx = self._pos + lookahead
        if idx >= len(self._tokens):
            return self._tokens[-1]
        return self._tokens[idx]

    def _previous(self) -> Token:
        if self._pos <= 0:
            return self._tokens[0]
        return self._tokens[self._pos - 1]

    def _is_at_end(self) -> bool:
        return self._peek().type is TokenType.EOF

    def _check(self, *types: TokenType) -> bool:
        return self._peek().type in types

    def _advance(self) -> Token:
        tok = self._peek()
        if tok.type is not TokenType.EOF:
            self._pos += 1
        return tok

    def _match(self, *types: TokenType) -> Token | None:
        if self._check(*types):
            return self._advance()
        return None

    def _skip_newlines(self) -> None:
        while self._check(TokenType.NEWLINE):
            self._advance()

    def _enter_depth(self, span: SourceSpan) -> None:
        self._depth += 1
        if self._depth > MAX_PARSE_DEPTH:
            self._abort(
                make_e204(
                    found_th="โครงสร้างซ้อนลึกเกินกำหนด",
                    span=span,
                    message_override=(
                        f"โครงสร้างหรือนิพจน์ซ้อนลึกเกินขีดจำกัดสูงสุด ({MAX_PARSE_DEPTH} ชั้น)"
                    ),
                    hint_override="ลดระดับการซ้อนวงเล็บหรือบล็อกคำสั่ง หรือแยกเป็นฟังก์ชันย่อย",
                    internal_ctx={"rule": "max_parse_depth", "limit": MAX_PARSE_DEPTH},
                )
            )

    def _leave_depth(self) -> None:
        if self._depth > 0:
            self._depth -= 1

    def _count_node(self, span: SourceSpan) -> None:
        self._node_count += 1
        if self._node_count > self._max_ast_nodes:
            self._abort(
                make_e204(
                    found_th="จำนวนโหนดไวยากรณ์เกินกำหนด",
                    span=span,
                    message_override=(
                        f"จำนวนโหนดไวยากรณ์ (AST) เกินขีดจำกัดสูงสุด ({self._max_ast_nodes:,} โหนด)"
                    ),
                    hint_override="แบ่งโค้ดออกเป็นไฟล์โมดูลย่อยเพื่อลดขนาดต่อไฟล์",
                    internal_ctx={
                        "rule": "max_ast_nodes",
                        "limit": self._max_ast_nodes,
                    },
                )
            )

    # ------------------------------------------------------------------
    # Error Recording & Panic-Mode Synchronization
    # ------------------------------------------------------------------

    def _record_error(self, err: ParseError) -> None:
        if len(self.errors) < self._max_errors:
            self.errors.append(err)

    def _abort(self, err: ParseError) -> None:
        self._record_error(err)
        raise _ParseAbort()

    def _synchronize(self, stop_tokens: frozenset[TokenType] | None = None) -> None:
        """Advance to the next clean statement boundary with guaranteed progress."""
        if self._is_at_end():
            return

        boundaries = (
            _SYNC_BOUNDARY_TOKENS
            if stop_tokens is None
            else (_SYNC_BOUNDARY_TOKENS | stop_tokens)
        )

        # Always consume at least one token unless already parked on a stop token
        # that belongs to an enclosing block.
        if stop_tokens is not None and self._peek().type in stop_tokens:
            return

        if self._peek().type is TokenType.NEWLINE:
            self._advance()
            return

        self._advance()
        while not self._is_at_end():
            if self._previous().type is TokenType.NEWLINE:
                return
            if self._peek().type in boundaries:
                return
            self._advance()

    # ------------------------------------------------------------------
    # Statements (Spec Section 3.2 EBNF)
    # ------------------------------------------------------------------

    def _parse_block(self, stop_tokens: frozenset[TokenType]) -> tuple[Stmt, ...]:
        stmts: list[Stmt] = []
        self._skip_newlines()
        while (
            not self._is_at_end()
            and self._peek().type not in stop_tokens
            and len(self.errors) < self._max_errors
        ):
            before_pos = self._pos
            try:
                stmt = self._parse_stmt()
                if stmt is not None:
                    stmts.append(stmt)
            except _ParseAbort:
                self._synchronize(stop_tokens=stop_tokens)
            self._skip_newlines()

            if self._pos == before_pos and self._peek().type not in stop_tokens:
                self._advance()
        return tuple(stmts)

    def _is_safe_foreign_stmt_replacement(self, lexeme: str) -> bool:
        """Return True iff replacing foreign statement keyword ``lexeme`` matches ThaiCode grammar."""
        t1 = self._peek(1).type
        t2 = self._peek(2).type
        if lexeme in ("def", "function"):
            return t1 is TokenType.IDENT and t2 is TokenType.LPAREN
        if lexeme in ("let", "var", "const", "for"):
            return t1 is TokenType.IDENT and t2 is TokenType.ASSIGN
        if lexeme in ("import", "from"):
            return t1 is TokenType.STRING
        if lexeme in ("if", "while", "return"):
            return t1 in _EXPR_START_TOKENS
        # "else", "elif", "break", "continue" require enclosing block/loop or no same-line operand
        return False

    def _parse_stmt(self) -> Stmt | None:
        tok = self._peek()
        self._count_node(tok.span)
        tt = tok.type

        if tt is TokenType.IMPORT:
            return self._parse_import_stmt()
        if tt is TokenType.FROM:
            return self._parse_from_import_stmt()
        if tt is TokenType.LET:
            return self._parse_let_stmt()
        if tt is TokenType.IF:
            return self._parse_if_stmt()
        if tt is TokenType.WHILE:
            return self._parse_while_stmt()
        if tt is TokenType.FOR:
            return self._parse_for_stmt()
        if tt is TokenType.FUNC:
            return self._parse_func_decl()
        if tt is TokenType.RETURN:
            return self._parse_return_stmt()
        if tt is TokenType.BREAK:
            return self._parse_break_stmt()
        if tt is TokenType.CONTINUE:
            return self._parse_continue_stmt()

        # Stray block-control keywords outside an enclosing If/Block -> E203
        if tt in (TokenType.ELIF, TokenType.ELSE):
            self._advance()
            self._abort(
                make_e203(
                    kw=tok.lexeme,
                    prev_kw="ถ้า",
                    span=tok.span,
                    message_override=(
                        f'พบคำสั่ง "{tok.lexeme}" โดยไม่มีบล็อก "ถ้า" เปิดไว้ก่อนหน้า'
                    ),
                    hint_override=f'ใช้คำสั่ง "{tok.lexeme}" ภายในบล็อก "ถ้า ... จบ" เท่านั้น',
                    internal_ctx={"rule": "stray_branch_keyword", "kw": tok.lexeme},
                )
            )
        if tt is TokenType.END:
            self._advance()
            self._abort(
                make_e203(
                    kw="จบ",
                    prev_kw="",
                    span=tok.span,
                    message_override='พบคำว่า "จบ" โดยไม่มีบล็อกคำสั่งที่เปิดไว้คู่กัน',
                    hint_override='ลบคำว่า "จบ" ส่วนเกินออก หรือตรวจสอบบล็อกที่เปิดด้วย "ถ้า", "ขณะที่", "สำหรับ", "นิยาม"',
                    internal_ctx={"rule": "stray_end_keyword"},
                )
            )

        # Misspelled statement keyword heuristic (E201 — e.g., T11: "ถ้ 1 == 1" or Python "def f()")
        if tt is TokenType.IDENT and self._peek(1).type in _MISSPELLED_STMT_FOLLOWERS:
            foreign_suggestion = _FOREIGN_STMT_KEYWORD_HINTS.get(tok.lexeme)
            suggestion = (
                foreign_suggestion
                if foreign_suggestion is not None
                else suggest_keyword(tok.lexeme, _STATEMENT_KEYWORDS)
            )
            if suggestion is not None:
                is_machine_safe = (
                    foreign_suggestion is not None
                    and self._is_safe_foreign_stmt_replacement(tok.lexeme)
                )
                self._advance()
                self._abort(
                    make_e201(
                        lexeme=tok.lexeme,
                        suggestion=suggestion,
                        span=tok.span,
                        internal_ctx={
                            "rule": (
                                "foreign_stmt_keyword"
                                if foreign_suggestion is not None
                                else "misspelled_stmt_keyword"
                            ),
                            "lexeme": tok.lexeme,
                            "suggestion": suggestion,
                        },
                        found=tok.lexeme,
                        expected=(suggestion,),
                        applicability=(
                            "MachineApplicable"
                            if is_machine_safe
                            else "MaybeIncorrect"
                        ),
                        replacement=suggestion,
                    )
                )

        return self._parse_assign_or_expr_stmt()

    def _parse_import_stmt(self) -> ImportStmt:
        """Parse ``นำเข้า STRING เป็น IDENT NEWLINE`` (v0.3 Spec Section 3.3)."""
        import_tok = self._advance()  # 'นำเข้า'
        path_tok = self._match(TokenType.STRING)
        if path_tok is None:
            bad = self._peek()
            self._abort(
                ParseError(
                    code="E202",
                    message=(
                        'คาดว่าจะพบข้อความพาธโมดูล (เช่น "คณิต.thc") หลังคำว่า "นำเข้า" '
                        f"แต่พบ {describe_token_th(bad)}"
                    ),
                    hint='เขียนในรูปแบบ นำเข้า "คณิต.thc" เป็น คณิต',
                    span=bad.span,
                    secondary_span=import_tok.span,
                    secondary_label='คำสั่ง "นำเข้า"',
                    internal_ctx={"rule": "import_missing_path", "got": bad.type.value},
                    found=token_found_label(bad),
                    expected=('"<พาธโมดูล>"',),
                    applicability="HasPlaceholders",
                )
            )

        as_tok = self._match(TokenType.AS)
        if as_tok is None:
            bad = self._peek()
            if bad.type is TokenType.IDENT:
                suggestion = suggest_keyword(bad.lexeme, ("เป็น",))
                if suggestion is not None:
                    self._advance()
                    self._abort(
                        make_e201(
                            lexeme=bad.lexeme,
                            suggestion=suggestion,
                            span=bad.span,
                            internal_ctx={"rule": "import_misspelled_as"},
                        )
                    )
            self._abort(
                ParseError(
                    code="E202",
                    message=(
                        f'คาดว่าจะพบคำว่า "เป็น" และชื่อโมดูลหลัง {path_tok.lexeme} '
                        f"แต่พบ {describe_token_th(bad)}"
                    ),
                    hint=f"ระบุชื่อโมดูลให้ครบ เช่น นำเข้า {path_tok.lexeme} เป็น ชื่อโมดูล",
                    span=bad.span,
                    secondary_span=import_tok.span,
                    secondary_label='คำสั่ง "นำเข้า"',
                    internal_ctx={"rule": "import_missing_as", "got": bad.type.value},
                    found=token_found_label(bad),
                    expected=("เป็น",),
                    applicability="HasPlaceholders",
                )
            )

        alias_tok = self._match(TokenType.IDENT)
        if alias_tok is None:
            bad = self._peek()
            self._abort(
                ParseError(
                    code="E202",
                    message=(
                        f'คาดว่าจะพบชื่อโมดูลหลังคำว่า "เป็น" แต่พบ {describe_token_th(bad)}'
                    ),
                    hint=f"ระบุชื่อตัวแปรภาษาไทยหรืออังกฤษหลังคำว่า เป็น เช่น นำเข้า {path_tok.lexeme} เป็น คณิต",
                    span=bad.span,
                    secondary_span=as_tok.span,
                    secondary_label='คำว่า "เป็น"',
                    internal_ctx={"rule": "import_missing_alias", "got": bad.type.value},
                    found=token_found_label(bad),
                    expected=("<ชื่อโมดูล>",),
                    applicability="HasPlaceholders",
                )
            )

        self._expect_stmt_end(allow_assign_hint=False)
        return ImportStmt(
            path_token=path_tok,
            alias_token=alias_tok,
            span=merge_spans(import_tok.span, alias_tok.span),
        )

    def _parse_from_import_stmt(self) -> FromImportStmt:
        """Parse ``จาก STRING นำเข้า ImportItem { "," ImportItem } NEWLINE`` (v0.3 Spec 3.3)."""
        from_tok = self._advance()  # 'จาก'
        path_tok = self._match(TokenType.STRING)
        if path_tok is None:
            bad = self._peek()
            self._abort(
                ParseError(
                    code="E202",
                    message=(
                        'คาดว่าจะพบข้อความพาธโมดูล (เช่น "คณิต.thc") หลังคำว่า "จาก" '
                        f"แต่พบ {describe_token_th(bad)}"
                    ),
                    hint='เขียนในรูปแบบ จาก "คณิต.thc" นำเข้า บวก, ลบ เป็น ลบเลข',
                    span=bad.span,
                    secondary_span=from_tok.span,
                    secondary_label='คำสั่ง "จาก"',
                    internal_ctx={"rule": "from_import_missing_path", "got": bad.type.value},
                )
            )

        import_tok = self._match(TokenType.IMPORT)
        if import_tok is None:
            bad = self._peek()
            if bad.type is TokenType.IDENT:
                suggestion = suggest_keyword(bad.lexeme, ("นำเข้า",))
                if suggestion is not None:
                    self._advance()
                    self._abort(
                        make_e201(
                            lexeme=bad.lexeme,
                            suggestion=suggestion,
                            span=bad.span,
                            internal_ctx={"rule": "from_import_misspelled_import"},
                        )
                    )
            self._abort(
                ParseError(
                    code="E202",
                    message=(
                        f'คาดว่าจะพบคำว่า "นำเข้า" หลัง {path_tok.lexeme} '
                        f"แต่พบ {describe_token_th(bad)}"
                    ),
                    hint=f"เขียนในรูปแบบ จาก {path_tok.lexeme} นำเข้า ชื่อสมาชิก",
                    span=bad.span,
                    secondary_span=from_tok.span,
                    secondary_label='คำสั่ง "จาก"',
                    internal_ctx={"rule": "from_import_missing_import", "got": bad.type.value},
                )
            )

        items: list[ImportItem] = [self._parse_import_item(from_tok)]
        while self._match(TokenType.COMMA):
            items.append(self._parse_import_item(from_tok))

        self._expect_stmt_end(allow_assign_hint=False)
        return FromImportStmt(
            path_token=path_tok,
            items=tuple(items),
            span=merge_spans(from_tok.span, items[-1].span),
        )

    def _parse_import_item(self, opener_tok: Token) -> ImportItem:
        tok = self._peek()
        if tok.type is TokenType.STAR:
            self._advance()
            self._abort(
                ParseError(
                    code="E202",
                    message='ไม่อนุญาตให้ใช้ Wildcard "*" ในคำสั่งนำเข้า',
                    hint=(
                        'ระบุชื่อสมาชิกที่ต้องการนำเข้าโดยตรง เช่น จาก "คณิต.thc" นำเข้า บวก, ลบ '
                        'หรือใช้ นำเข้า "คณิต.thc" เป็น คณิต'
                    ),
                    span=tok.span,
                    secondary_span=opener_tok.span,
                    secondary_label='คำสั่ง "จาก ... นำเข้า"',
                    internal_ctx={"rule": "wildcard_import_forbidden"},
                )
            )
        if tok.type is not TokenType.IDENT:
            self._abort(
                ParseError(
                    code="E202",
                    message=(
                        f"คาดว่าจะพบชื่อสมาชิกที่ต้องการนำเข้า แต่พบ {describe_token_th(tok)}"
                    ),
                    hint='ระบุชื่อสมาชิกที่ต้องการนำเข้า เช่น จาก "คณิต.thc" นำเข้า บวก, ลบ เป็น ลบเลข',
                    span=tok.span,
                    secondary_span=opener_tok.span,
                    secondary_label='คำสั่ง "จาก ... นำเข้า"',
                    internal_ctx={"rule": "expected_import_item_ident", "got": tok.type.value},
                )
            )

        name_tok = self._advance()
        as_tok = self._match(TokenType.AS)
        if as_tok is not None:
            alias_tok = self._match(TokenType.IDENT)
            if alias_tok is None:
                bad = self._peek()
                self._abort(
                    ParseError(
                        code="E202",
                        message=(
                            f'คาดว่าจะพบชื่อแฝงหลังคำว่า "เป็น" แต่พบ {describe_token_th(bad)}'
                        ),
                        hint=f'ระบุชื่อตัวแปรหลังคำว่า เป็น เช่น {name_tok.lexeme} เป็น ชื่อใหม่',
                        span=bad.span,
                        secondary_span=as_tok.span,
                        secondary_label='คำว่า "เป็น"',
                        internal_ctx={"rule": "import_item_missing_alias", "got": bad.type.value},
                    )
                )
            return ImportItem(
                name=name_tok,
                alias=alias_tok,
                span=merge_spans(name_tok.span, alias_tok.span),
            )
        return ImportItem(name=name_tok, alias=None, span=name_tok.span)

    def _parse_let_stmt(self) -> LetStmt:
        let_tok = self._advance()  # 'ให้'
        name_tok = self._expect_identifier(context_th='ชื่อตัวแปรหลังคำว่า "ให้"')
        if not self._match(TokenType.ASSIGN):
            bad = self._peek()
            self._abort(
                make_e204(
                    found_th=describe_token_th(bad),
                    span=bad.span,
                    message_override=(
                        f'คาดว่าจะพบเครื่องหมาย "=" หลังชื่อตัวแปร "{name_tok.lexeme}" '
                        f"แต่พบ {describe_token_th(bad)}"
                    ),
                    hint_override=f'เติม "=" และค่าเริ่มต้น เช่น ให้ {name_tok.lexeme} = ...',
                    internal_ctx={"rule": "let_missing_assign"},
                    found=token_found_label(bad),
                    expected=("=",),
                    applicability="HasPlaceholders",
                )
            )
        value = self._parse_expr(0)
        self._expect_stmt_end(allow_assign_hint=False, allow_logical_hint=True)
        return LetStmt(
            name=name_tok.lexeme,
            name_span=name_tok.span,
            value=value,
            span=merge_spans(let_tok.span, value.span),
        )

    def _parse_assign_or_expr_stmt(self) -> Stmt:
        """Parse ``Expr [ "=" Expr ] NEWLINE`` and convert valid L-values (Spec 3.3)."""
        lhs = self._parse_expr(0)
        assign_tok = self._match(TokenType.ASSIGN)
        if assign_tok is not None:
            if isinstance(lhs, IdentifierExpr):
                value = self._parse_expr(0)
                self._expect_stmt_end(allow_assign_hint=False, allow_logical_hint=True)
                return AssignStmt(
                    name=lhs.name,
                    name_span=lhs.span,
                    value=value,
                    span=merge_spans(lhs.span, value.span),
                )
            if isinstance(lhs, IndexExpr):
                value = self._parse_expr(0)
                self._expect_stmt_end(allow_assign_hint=False, allow_logical_hint=True)
                return IndexAssignStmt(
                    target=lhs.target,
                    index=lhs.index,
                    value=value,
                    bracket_span=lhs.bracket_span,
                    span=merge_spans(lhs.span, value.span),
                )
            if isinstance(lhs, GetAttrExpr):
                self._abort(
                    make_e205(
                        span=lhs.span,
                        message_override="ไม่สามารถแก้ไขค่าสมาชิกของโมดูลจากภายนอกได้",
                        hint_override=(
                            "สมาชิกโมดูลเป็นแบบอ่านอย่างเดียว (Read-Only) "
                            "หากต้องการเปลี่ยนสถานะให้เรียกผ่านฟังก์ชันของโมดูล"
                        ),
                        secondary_span=assign_tok.span,
                        secondary_label='เครื่องหมาย "=" ที่ไม่สามารถกำหนดค่าได้',
                        internal_ctx={
                            "rule": "invalid_lvalue_getattr",
                            "lhs_type": "GetAttrExpr",
                        },
                    )
                )
            self._abort(
                make_e205(
                    span=lhs.span,
                    secondary_span=assign_tok.span,
                    secondary_label='เครื่องหมาย "=" ที่ไม่สามารถกำหนดค่าได้',
                    internal_ctx={
                        "rule": "invalid_lvalue",
                        "lhs_type": type(lhs).__name__,
                    },
                )
            )
        self._expect_stmt_end(allow_assign_hint=False, after_expr=True, allow_logical_hint=True)
        return ExprStmt(expr=lhs, span=lhs.span)

    def _parse_if_stmt(self) -> IfStmt:
        if_tok = self._advance()  # 'ถ้า'
        self._enter_depth(if_tok.span)
        try:
            condition = self._parse_expr(0)
            self._expect_block_header_newline(
                opener_tok=if_tok, allow_assign_hint=True, allow_logical_hint=True
            )

            then_body = self._parse_block(_IF_BLOCK_STOP)

            elif_branches: list[ElifBranch] = []
            while self._check(TokenType.ELIF):
                elif_tok = self._advance()
                elif_cond = self._parse_expr(0)
                self._expect_block_header_newline(
                    opener_tok=elif_tok, allow_assign_hint=True, allow_logical_hint=True
                )
                elif_body = self._parse_block(_IF_BLOCK_STOP)
                end_span = elif_body[-1].span if elif_body else elif_cond.span
                elif_branches.append(
                    ElifBranch(
                        condition=elif_cond,
                        body=elif_body,
                        keyword_span=elif_tok.span,
                        span=merge_spans(elif_tok.span, end_span),
                    )
                )

            else_body: tuple[Stmt, ...] | None = None
            else_tok: Token | None = None
            if self._check(TokenType.ELSE):
                else_tok = self._advance()
                self._expect_block_header_newline(
                    opener_tok=else_tok, allow_assign_hint=False
                )
                else_body = self._parse_block(_IF_BLOCK_STOP)

            # Spec E203 (T13): detect 'หรือถ้า' or duplicate 'ไม่งั้น' after 'ไม่งั้น'
            while self._check(TokenType.ELIF, TokenType.ELSE):
                bad_kw = self._advance()
                assert else_tok is not None
                self._record_error(
                    make_e203(
                        kw=bad_kw.lexeme,
                        prev_kw="ไม่งั้น",
                        span=bad_kw.span,
                        secondary_span=else_tok.span,
                        secondary_label='บล็อก "ไม่งั้น" ที่ประกาศไว้ก่อนหน้า',
                        internal_ctx={
                            "rule": "branch_after_else",
                            "kw": bad_kw.lexeme,
                        },
                    )
                )
                # Recover cleanly through the misplaced branch header and body to find 'จบ'
                while not self._is_at_end() and not self._check(
                    TokenType.NEWLINE,
                    TokenType.ELIF,
                    TokenType.ELSE,
                    TokenType.END,
                ):
                    self._advance()
                self._match(TokenType.NEWLINE)
                self._parse_block(_IF_BLOCK_STOP)

            end_tok = self._expect_block_end(if_tok, 'คำว่า "ถ้า"')
            self._expect_stmt_end(allow_assign_hint=False)
            return IfStmt(
                condition=condition,
                then_body=then_body,
                elif_branches=tuple(elif_branches),
                else_body=else_body,
                keyword_span=if_tok.span,
                span=merge_spans(if_tok.span, end_tok.span),
            )
        finally:
            self._leave_depth()

    def _parse_while_stmt(self) -> WhileStmt:
        while_tok = self._advance()  # 'ขณะที่'
        self._enter_depth(while_tok.span)
        try:
            condition = self._parse_expr(0)
            self._expect_block_header_newline(
                opener_tok=while_tok, allow_assign_hint=True, allow_logical_hint=True
            )
            body = self._parse_block(_BLOCK_STOP_END)
            end_tok = self._expect_block_end(while_tok, 'คำว่า "ขณะที่"')
            self._expect_stmt_end(allow_assign_hint=False)
            return WhileStmt(
                condition=condition,
                body=body,
                keyword_span=while_tok.span,
                span=merge_spans(while_tok.span, end_tok.span),
            )
        finally:
            self._leave_depth()

    def _parse_for_stmt(self) -> ForStmt:
        for_tok = self._advance()  # 'สำหรับ'
        self._enter_depth(for_tok.span)
        try:
            var_tok = self._expect_identifier(context_th='ชื่อตัวแปรนับหลังคำว่า "สำหรับ"')
            if not self._match(TokenType.ASSIGN):
                bad = self._peek()
                self._abort(
                    make_e204(
                        found_th=describe_token_th(bad),
                        span=bad.span,
                        message_override=(
                            f'คาดว่าจะพบเครื่องหมาย "=" หลังตัวแปร "{var_tok.lexeme}" '
                            f'ในคำสั่ง "สำหรับ" แต่พบ {describe_token_th(bad)}'
                        ),
                        hint_override=f'เขียนในรูปแบบ สำหรับ {var_tok.lexeme} = ค่าเริ่มต้น ถึง ค่าสิ้นสุด',
                        internal_ctx={"rule": "for_missing_assign"},
                        found=token_found_label(bad),
                        expected=("=",),
                        applicability="HasPlaceholders",
                    )
                )
            start_expr = self._parse_expr(0)

            if not self._match(TokenType.TO):
                bad = self._peek()
                if bad.type is TokenType.IDENT:
                    suggestion = suggest_keyword(bad.lexeme, ("ถึง",))
                    if suggestion is not None:
                        self._advance()
                        self._abort(
                            make_e201(
                                lexeme=bad.lexeme,
                                suggestion=suggestion,
                                span=bad.span,
                                internal_ctx={"rule": "for_misspelled_to"},
                            )
                        )
                self._abort(
                    make_e204(
                        found_th=describe_token_th(bad),
                        span=bad.span,
                        message_override=(
                            f'คาดว่าจะพบคำว่า "ถึง" ในคำสั่ง "สำหรับ" แต่พบ {describe_token_th(bad)}'
                        ),
                        hint_override=f'เขียนในรูปแบบ สำหรับ {var_tok.lexeme} = ค่าเริ่มต้น ถึง ค่าสิ้นสุด',
                        internal_ctx={"rule": "for_missing_to"},
                        found=token_found_label(bad),
                        expected=("ถึง",),
                        applicability="MaybeIncorrect",
                    )
                )

            end_expr = self._parse_expr(0)
            self._expect_block_header_newline(
                opener_tok=for_tok, allow_assign_hint=False, allow_logical_hint=True
            )
            body = self._parse_block(_BLOCK_STOP_END)
            end_tok = self._expect_block_end(for_tok, 'คำว่า "สำหรับ"')
            self._expect_stmt_end(allow_assign_hint=False)
            return ForStmt(
                var_name=var_tok.lexeme,
                var_span=var_tok.span,
                start=start_expr,
                end=end_expr,
                body=body,
                keyword_span=for_tok.span,
                span=merge_spans(for_tok.span, end_tok.span),
            )
        finally:
            self._leave_depth()

    def _parse_func_decl(self) -> FuncDecl:
        func_tok = self._advance()  # 'นิยาม'
        self._enter_depth(func_tok.span)
        try:
            name_tok = self._expect_identifier(context_th='ชื่อฟังก์ชันหลังคำว่า "นิยาม"')
            lparen = self._match(TokenType.LPAREN)
            if lparen is None:
                bad = self._peek()
                self._abort(
                    make_e204(
                        found_th=describe_token_th(bad),
                        span=bad.span,
                        message_override=(
                            f'คาดว่าจะพบเครื่องหมาย "(" หลังชื่อฟังก์ชัน "{name_tok.lexeme}" '
                            f"แต่พบ {describe_token_th(bad)}"
                        ),
                        hint_override=f"เติมวงเล็บพารามิเตอร์ เช่น นิยาม {name_tok.lexeme}()",
                        internal_ctx={"rule": "func_missing_lparen"},
                        found=token_found_label(bad),
                        expected=("(",),
                        applicability="MaybeIncorrect",
                    )
                )

            params: list[str] = []
            param_spans: list[SourceSpan] = []
            if not self._check(TokenType.RPAREN):
                first_param = self._expect_identifier(
                    context_th='ชื่อพารามิเตอร์ในวงเล็บของ "นิยาม"'
                )
                params.append(first_param.lexeme)
                param_spans.append(first_param.span)
                while self._match(TokenType.COMMA):
                    param_tok = self._expect_identifier(
                        context_th='ชื่อพารามิเตอร์หลังเครื่องหมาย ","'
                    )
                    params.append(param_tok.lexeme)
                    param_spans.append(param_tok.span)

            if not self._match(TokenType.RPAREN):
                bad = self._peek()
                self._abort(
                    make_e202(
                        expected_th='เครื่องหมาย ")"',
                        opener_th='เครื่องหมาย "("',
                        found_th=describe_token_th(bad),
                        span=bad.span,
                        secondary_span=lparen.span,
                        internal_ctx={"rule": "func_missing_rparen"},
                        found=token_found_label(bad),
                        expected=(")",),
                        applicability="MaybeIncorrect",
                    )
                )

            self._expect_block_header_newline(
                opener_tok=func_tok, allow_assign_hint=False
            )
            body = self._parse_block(_BLOCK_STOP_END)
            end_tok = self._expect_block_end(func_tok, 'คำว่า "นิยาม"')
            self._expect_stmt_end(allow_assign_hint=False)
            return FuncDecl(
                name=name_tok.lexeme,
                name_span=name_tok.span,
                params=tuple(params),
                param_spans=tuple(param_spans),
                body=body,
                keyword_span=func_tok.span,
                span=merge_spans(func_tok.span, end_tok.span),
            )
        finally:
            self._leave_depth()

    def _parse_return_stmt(self) -> ReturnStmt:
        ret_tok = self._advance()  # 'คืนค่า'
        if self._check(TokenType.NEWLINE, TokenType.EOF):
            self._match(TokenType.NEWLINE)
            return ReturnStmt(
                value=None,
                keyword_span=ret_tok.span,
                span=ret_tok.span,
            )
        value = self._parse_expr(0)
        self._expect_stmt_end(allow_assign_hint=False, allow_logical_hint=True)
        return ReturnStmt(
            value=value,
            keyword_span=ret_tok.span,
            span=merge_spans(ret_tok.span, value.span),
        )

    def _parse_break_stmt(self) -> BreakStmt:
        tok = self._advance()  # 'หยุด'
        self._expect_stmt_end(allow_assign_hint=False)
        return BreakStmt(span=tok.span)

    def _parse_continue_stmt(self) -> ContinueStmt:
        tok = self._advance()  # 'ข้าม'
        self._expect_stmt_end(allow_assign_hint=False)
        return ContinueStmt(span=tok.span)

    # ------------------------------------------------------------------
    # Statement Expectation Helpers
    # ------------------------------------------------------------------

    def _expect_identifier(self, *, context_th: str) -> Token:
        tok = self._peek()
        if tok.type is TokenType.IDENT:
            return self._advance()
        self._abort(
            make_e204(
                found_th=describe_token_th(tok),
                span=tok.span,
                message_override=f"คาดว่าจะพบ{context_th} แต่พบ {describe_token_th(tok)}",
                hint_override="ระบุชื่อตัวแปรหรือชื่อฟังก์ชันที่ถูกต้อง (ห้ามใช้คำสงวน)",
                internal_ctx={"rule": "expected_identifier", "got": tok.type.value},
            )
        )
        raise AssertionError("unreachable")  # pragma: no cover

    def _expect_block_header_newline(
        self,
        *,
        opener_tok: Token,
        allow_assign_hint: bool,
        allow_logical_hint: bool = False,
    ) -> None:
        if self._match(TokenType.NEWLINE) is not None:
            return
        # If EOF is reached right after a block header (e.g. "ถ้า จริง"),
        # let _expect_block_end report E202 (missing "จบ") with secondary_span.
        if self._check(TokenType.EOF):
            return
        self._report_unexpected_trailing_token(
            allow_assign_hint=allow_assign_hint,
            expect_newline_after_header=True,
            opener_tok=opener_tok,
            allow_logical_hint=allow_logical_hint,
        )

    def _expect_stmt_end(
        self,
        *,
        allow_assign_hint: bool,
        after_expr: bool = False,
        allow_logical_hint: bool = False,
    ) -> None:
        if self._match(TokenType.NEWLINE) is not None:
            return
        if self._check(TokenType.EOF):
            return
        self._report_unexpected_trailing_token(
            allow_assign_hint=allow_assign_hint,
            expect_newline_after_header=False,
            after_expr=after_expr,
            allow_logical_hint=allow_logical_hint,
        )

    def _report_unexpected_trailing_token(
        self,
        *,
        allow_assign_hint: bool,
        expect_newline_after_header: bool,
        opener_tok: Token | None = None,
        after_expr: bool = False,
        allow_logical_hint: bool = False,
    ) -> None:
        bad = self._peek()

        # Catch common mistake: '=' used in a condition or non-variable expression
        if bad.type is TokenType.ASSIGN:
            if allow_assign_hint:
                self._abort(
                    make_e204(
                        found_th=describe_token_th(bad),
                        span=bad.span,
                        message_override=(
                            'ไม่สามารถใช้เครื่องหมายกำหนดค่า "=" ในนิพจน์เงื่อนไขได้'
                        ),
                        hint_override='ใช้เครื่องหมาย "==" สำหรับเปรียบเทียบค่าเท่ากัน แทน "="',
                        internal_ctx={"rule": "assign_in_condition"},
                        found="=",
                        expected=("==",),
                        applicability="MaybeIncorrect",
                        replacement="==",
                    )
                )
            if after_expr:
                self._abort(
                    make_e204(
                        found_th=describe_token_th(bad),
                        span=bad.span,
                        message_override=(
                            'ไม่สามารถใช้เครื่องหมาย "=" กำหนดค่าให้นิพจน์ทางซ้ายได้'
                        ),
                        hint_override='ใช้ "ชื่อตัวแปร = ค่า" สำหรับกำหนดค่า หรือใช้ "==" สำหรับเปรียบเทียบ',
                        internal_ctx={"rule": "invalid_assign_target"},
                        found="=",
                        expected=("==",),
                        applicability="MaybeIncorrect",
                        replacement="==",
                    )
                )

        # Detect misspelled or foreign logical operator ('และ' / 'หรือ' / 'and' / 'or')
        # strictly when immediately following an expression (never after หยุด/ข้าม/ไม่งั้น/จบ/นิยาม()).
        if (
            allow_logical_hint
            and bad.type is TokenType.IDENT
            and self._peek(1).type in _EXPR_START_TOKENS
        ):
            foreign_logical = _FOREIGN_LOGICAL_KEYWORD_HINTS.get(bad.lexeme)
            suggestion = (
                foreign_logical
                if foreign_logical is not None
                else suggest_keyword(bad.lexeme, _LOGICAL_KEYWORDS)
            )
            if suggestion is not None:
                self._advance()
                self._abort(
                    make_e201(
                        lexeme=bad.lexeme,
                        suggestion=suggestion,
                        span=bad.span,
                        internal_ctx={
                            "rule": (
                                "foreign_logical_keyword"
                                if foreign_logical is not None
                                else "misspelled_logical_keyword"
                            ),
                            "lexeme": bad.lexeme,
                            "suggestion": suggestion,
                        },
                        found=bad.lexeme,
                        expected=(suggestion,),
                        applicability=(
                            "MachineApplicable"
                            if foreign_logical is not None
                            else "MaybeIncorrect"
                        ),
                        replacement=suggestion,
                    )
                )

        if expect_newline_after_header and opener_tok is not None:
            self._abort(
                make_e204(
                    found_th=describe_token_th(bad),
                    span=bad.span,
                    message_override=(
                        f'คาดว่าจะขึ้นบรรทัดใหม่หลังหัวคำสั่ง "{opener_tok.lexeme}" '
                        f"แต่พบ {describe_token_th(bad)}"
                    ),
                    hint_override="ขึ้นบรรทัดใหม่ก่อนเริ่มคำสั่งภายในบล็อก หรือตรวจสอบตัวดำเนินการให้ครบ",
                    internal_ctx={"rule": "missing_newline_after_header"},
                    found=token_found_label(bad),
                    expected=("NEWLINE",),
                    applicability="Unspecified",
                )
            )

        self._abort(
            make_e204(
                found_th=describe_token_th(bad),
                span=bad.span,
                message_override=(
                    f"พบ {describe_token_th(bad)} เกินมาในบรรทัดเดียวกันหลังจบคำสั่ง"
                ),
                hint_override="แยกคำสั่งขึ้นบรรทัดใหม่ หรือเติมตัวดำเนินการเชื่อมนิพจน์ให้ถูกต้อง",
                internal_ctx={"rule": "unexpected_trailing_token"},
                found=token_found_label(bad),
                expected=("NEWLINE", "EOF"),
                applicability="Unspecified",
            )
        )

    def _expect_block_end(self, opener_tok: Token, opener_th: str) -> Token:
        if self._check(TokenType.END):
            return self._advance()
        bad = self._peek()
        self._abort(
            make_e202(
                expected_th='คำว่า "จบ"',
                opener_th=opener_th,
                found_th=describe_token_th(bad),
                span=bad.span,
                secondary_span=opener_tok.span,
                internal_ctx={
                    "rule": "missing_block_end",
                    "opener": opener_tok.lexeme,
                },
                found=token_found_label(bad),
                expected=("จบ",),
                applicability="MaybeIncorrect",
            )
        )
        raise AssertionError("unreachable")  # pragma: no cover

    # ------------------------------------------------------------------
    # Expressions — Pratt Parser (Spec Section 3.1)
    # ------------------------------------------------------------------

    def _parse_expr(self, rbp: int) -> Expr:
        self._enter_depth(self._peek().span)
        try:
            tok = self._peek()
            left = self._nud(tok)

            while rbp < _INFIX_LBP.get(self._peek().type, 0):
                op_tok = self._advance()
                left = self._led(op_tok, left)

            return left
        finally:
            self._leave_depth()

    def _nud(self, tok: Token) -> Expr:
        self._count_node(tok.span)
        tt = tok.type

        # Primary literals
        if tt in (TokenType.NUMBER, TokenType.STRING, TokenType.TRUE, TokenType.FALSE):
            self._advance()
            return LiteralExpr(value=tok.literal, span=tok.span)

        if tt is TokenType.NIL:
            self._advance()
            return LiteralExpr(value=None, span=tok.span)

        if tt is TokenType.IDENT:
            self._advance()
            return IdentifierExpr(name=tok.lexeme, span=tok.span)

        # Prefix unary operators: ไม่ (rbp 28), - / + (rbp 60)
        if tt is TokenType.NOT:
            self._advance()
            operand = self._parse_expr(_PREFIX_NOT_RBP)
            return UnaryExpr(
                op=tok.lexeme,
                op_span=tok.span,
                operand=operand,
                span=merge_spans(tok.span, operand.span),
            )

        if tt in (TokenType.MINUS, TokenType.PLUS):
            self._advance()
            operand = self._parse_expr(_PREFIX_SIGN_RBP)
            return UnaryExpr(
                op=tok.lexeme,
                op_span=tok.span,
                operand=operand,
                span=merge_spans(tok.span, operand.span),
            )

        # Grouping: ( Expr )
        if tt is TokenType.LPAREN:
            lparen = self._advance()
            inner = self._parse_expr(0)
            rparen = self._match(TokenType.RPAREN)
            if rparen is None:
                bad = self._peek()
                if bad.type is TokenType.ASSIGN:
                    self._abort(
                        make_e204(
                            found_th=describe_token_th(bad),
                            span=bad.span,
                            message_override='ไม่สามารถใช้เครื่องหมายกำหนดค่า "=" ภายในนิพจน์ได้',
                            hint_override='ใช้เครื่องหมาย "==" สำหรับเปรียบเทียบค่า แทน "="',
                            internal_ctx={"rule": "assign_in_grouping"},
                            found="=",
                            expected=("==",),
                            applicability="MaybeIncorrect",
                            replacement="==",
                        )
                    )
                self._abort(
                    make_e202(
                        expected_th='เครื่องหมาย ")"',
                        opener_th='เครื่องหมาย "("',
                        found_th=describe_token_th(bad),
                        span=bad.span,
                        secondary_span=lparen.span,
                        internal_ctx={"rule": "unclosed_grouping_paren"},
                        found=token_found_label(bad),
                        expected=(")",),
                        applicability="MaybeIncorrect",
                    )
                )
            return GroupingExpr(expr=inner, span=merge_spans(lparen.span, rparen.span))

        # List literal: [ [ Expr { "," Expr } ] ]
        if tt is TokenType.LBRACKET:
            lbracket = self._advance()
            elements: list[Expr] = []
            if not self._check(TokenType.RBRACKET):
                elements.append(self._parse_expr(0))
                while self._match(TokenType.COMMA):
                    elements.append(self._parse_expr(0))
            rbracket = self._match(TokenType.RBRACKET)
            if rbracket is None:
                bad = self._peek()
                self._abort(
                    make_e202(
                        expected_th='เครื่องหมาย "]"',
                        opener_th='เครื่องหมาย "["',
                        found_th=describe_token_th(bad),
                        span=bad.span,
                        secondary_span=lbracket.span,
                        internal_ctx={"rule": "unclosed_list_bracket"},
                        found=token_found_label(bad),
                        expected=("]",),
                        applicability="MaybeIncorrect",
                    )
                )
            return ListLiteralExpr(
                elements=tuple(elements),
                span=merge_spans(lbracket.span, rbracket.span),
            )

        # Dict literal: "{" [ DictEntry { "," DictEntry } [ "," ] ] "}"
        if tt is TokenType.LBRACE:
            lbrace = self._advance()
            pairs: list[tuple[Expr, Expr]] = []
            if not self._check(TokenType.RBRACE):
                while True:
                    key_expr = self._parse_expr(0)
                    if self._match(TokenType.COLON) is None:
                        bad = self._peek()
                        self._abort(
                            make_e204(
                                found_th=describe_token_th(bad),
                                span=bad.span,
                                message_override=(
                                    'คาดว่าจะพบเครื่องหมาย ":" หลังคีย์ในพจนานุกรม '
                                    f"แต่พบ {describe_token_th(bad)}"
                                ),
                                hint_override='คั่นคีย์และค่าด้วยเครื่องหมาย ":" เช่น { "ชื่อ": "ข้าวสาร" }',
                                secondary_span=lbrace.span,
                                secondary_label='จุดเปิดของพจนานุกรม "{"',
                                internal_ctx={"rule": "dict_missing_colon"},
                                found=token_found_label(bad),
                                expected=(":",),
                                applicability="MaybeIncorrect",
                            )
                        )
                    val_expr = self._parse_expr(0)
                    pairs.append((key_expr, val_expr))
                    if self._match(TokenType.COMMA) is None:
                        break
                    if self._check(TokenType.RBRACE):
                        break
            rbrace = self._match(TokenType.RBRACE)
            if rbrace is None:
                bad = self._peek()
                self._abort(
                    make_e202(
                        expected_th='เครื่องหมาย "}"',
                        opener_th='เครื่องหมาย "{"',
                        found_th=describe_token_th(bad),
                        span=bad.span,
                        secondary_span=lbrace.span,
                        internal_ctx={"rule": "unclosed_dict_brace"},
                        found=token_found_label(bad),
                        expected=("}",),
                        applicability="MaybeIncorrect",
                    )
                )
            return DictLiteralExpr(
                pairs=tuple(pairs),
                span=merge_spans(lbrace.span, rbrace.span),
            )

        # Incomplete or invalid expression start -> E204 (covers T05, T06)
        self._abort(
            make_e204(
                found_th=describe_token_th(tok),
                span=tok.span,
                internal_ctx={"rule": "invalid_expr_start", "token": tok.type.value},
                found=token_found_label(tok),
                expected=("<นิพจน์>",),
                applicability="Unspecified",
            )
        )
        raise AssertionError("unreachable")  # pragma: no cover

    def _led(self, op_tok: Token, left: Expr) -> Expr:
        self._count_node(op_tok.span)
        tt = op_tok.type

        # Postfix function call: callee(arg1, arg2, ...)
        if tt is TokenType.LPAREN:
            args: list[Expr] = []
            if not self._check(TokenType.RPAREN):
                args.append(self._parse_expr(0))
                while self._match(TokenType.COMMA):
                    args.append(self._parse_expr(0))
            rparen = self._match(TokenType.RPAREN)
            if rparen is None:
                bad = self._peek()
                self._abort(
                    make_e202(
                        expected_th='เครื่องหมาย ")"',
                        opener_th='เครื่องหมาย "("',
                        found_th=describe_token_th(bad),
                        span=bad.span,
                        secondary_span=op_tok.span,
                        internal_ctx={"rule": "unclosed_call_paren"},
                        found=token_found_label(bad),
                        expected=(")",),
                        applicability="MaybeIncorrect",
                    )
                )
            return CallExpr(
                callee=left,
                args=tuple(args),
                span=merge_spans(left.span, rparen.span),
            )

        # Postfix indexing: target[index]
        if tt is TokenType.LBRACKET:
            index_expr = self._parse_expr(0)
            rbracket = self._match(TokenType.RBRACKET)
            if rbracket is None:
                bad = self._peek()
                self._abort(
                    make_e202(
                        expected_th='เครื่องหมาย "]"',
                        opener_th='เครื่องหมาย "["',
                        found_th=describe_token_th(bad),
                        span=bad.span,
                        secondary_span=op_tok.span,
                        internal_ctx={"rule": "unclosed_index_bracket"},
                        found=token_found_label(bad),
                        expected=("]",),
                        applicability="MaybeIncorrect",
                    )
                )
            return IndexExpr(
                target=left,
                index=index_expr,
                bracket_span=op_tok.span,
                span=merge_spans(left.span, rbracket.span),
            )

        # Postfix module attribute access: obj.name (PREC_CALL = 80)
        if tt is TokenType.DOT:
            name_tok = self._match(TokenType.IDENT)
            if name_tok is None:
                bad = self._peek()
                self._abort(
                    ParseError(
                        code="E202",
                        message=(
                            f'คาดว่าจะพบชื่อสมาชิกหลังเครื่องหมาย "." แต่พบ {describe_token_th(bad)}'
                        ),
                        hint='ระบุชื่อสมาชิกที่ถูกต้องหลังจุด เช่น คณิต.บวก (ห้ามใช้ตัวเลขหรือคำสงวน)',
                        span=bad.span,
                        secondary_span=op_tok.span,
                        secondary_label='เครื่องหมาย "."',
                        internal_ctx={"rule": "expected_attr_ident", "got": bad.type.value},
                    )
                )
            return GetAttrExpr(
                obj=left,
                name_token=name_tok,
                dot_span=op_tok.span,
                span=merge_spans(left.span, name_tok.span),
            )

        # Right-associative power operator (lbp=70, rbp=69)
        if tt is TokenType.STAR_STAR:
            right = self._parse_expr(_POWER_RBP)
            return BinaryExpr(
                left=left,
                op=op_tok.lexeme,
                op_span=op_tok.span,
                right=right,
                span=merge_spans(left.span, right.span),
            )

        # Non-associative comparison operators (Spec 3.1: reject a < b < c)
        if tt in _COMPARISON_TOKEN_TYPES:
            if isinstance(left, BinaryExpr) and left.op in _COMPARISON_OPS:
                self._abort(
                    make_e204(
                        found_th=describe_token_th(op_tok),
                        span=op_tok.span,
                        message_override=(
                            f'ไม่สามารถใช้ตัวดำเนินการเปรียบเทียบ "{op_tok.lexeme}" ซ้อนกันโดยไม่มีวงเล็บได้'
                        ),
                        hint_override=(
                            'ใส่วงเล็บให้ชัดเจน เช่น "(a < b) == จริง" '
                            'หรือเชื่อมด้วย "และ" เช่น "a < b และ b < c"'
                        ),
                        secondary_span=left.op_span,
                        secondary_label="ตัวดำเนินการเปรียบเทียบก่อนหน้า",
                        internal_ctx={
                            "rule": "non_associative_comparison",
                            "prev_op": left.op,
                            "op": op_tok.lexeme,
                        },
                        found=op_tok.lexeme,
                        expected=("และ", "หรือ"),
                        applicability="HasPlaceholders",
                    )
                )
            right = self._parse_expr(_INFIX_LBP[tt])
            return BinaryExpr(
                left=left,
                op=op_tok.lexeme,
                op_span=op_tok.span,
                right=right,
                span=merge_spans(left.span, right.span),
            )

        # Short-circuit logical operators (และ / หรือ)
        if tt in _LOGICAL_TOKEN_TYPES:
            right = self._parse_expr(_INFIX_LBP[tt])
            return LogicalExpr(
                left=left,
                op=op_tok.lexeme,
                op_span=op_tok.span,
                right=right,
                span=merge_spans(left.span, right.span),
            )

        # Standard left-associative arithmetic operators (+, -, *, /, %)
        right = self._parse_expr(_INFIX_LBP[tt])
        return BinaryExpr(
            left=left,
            op=op_tok.lexeme,
            op_span=op_tok.span,
            right=right,
            span=merge_spans(left.span, right.span),
        )


def parse(
    tokens: Sequence[Token],
    max_errors: int = DEFAULT_MAX_ERRORS,
) -> Program:
    """Parse a token sequence into a ``Program`` AST (raising ``ParseError`` on error)."""
    return Parser(tokens, max_errors=max_errors).parse()


def parse_source(
    source: str,
    filename: str = "<input>",
    tab_width: int = DEFAULT_TAB_WIDTH,
    max_errors: int = DEFAULT_MAX_ERRORS,
) -> Program:
    """Tokenize and parse ThaiCode source text in one call (Stage 1 + Stage 2)."""
    tokens = tokenize(source, filename=filename, tab_width=tab_width)
    return parse(tokens, max_errors=max_errors)
