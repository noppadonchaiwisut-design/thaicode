"""AST Printer and Invariants I1–I6 Fail-Closed Verifier for ``thc fmt``."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from thaicode.ast_nodes import (
    ASTNode,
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
)
from thaicode.diagnostics import make_e6xx
from thaicode.formatter.doc_ir import (
    BREAK_PARENT,
    EMPTY,
    HARDLINE,
    LINE,
    LITERALLINE,
    SOFTLINE,
    CachedWidth,
    Doc,
    DocBuilder,
    render_doc,
)
from thaicode.formatter.trivia import (
    CommentTrivia,
    TriviaTable,
    detect_eol_kind,
    extract_comments,
    split_lines_strict,
)
from thaicode.lexer import tokenize
from thaicode.parser import parse
from thaicode.tokens import SourceSpan

DEFAULT_MAX_WIDTH: int = 80
INDENT_SIZE: int = 4


@dataclass(frozen=True, slots=True)
class FormatResult:
    """Result of formatting one ThaiCode source document."""

    formatted: str
    changed: bool
    eol: str
    max_width: int


def _literal_canonical_key(val: int | float | str | bool | None) -> tuple[str, Any]:
    if val is None:
        return ("nil", None)
    if isinstance(val, bool):
        return ("bool", val)
    if isinstance(val, int):
        return ("int", val)
    if isinstance(val, float):
        # Preserve -0.0 normalization consistent with ThaiCode runtime
        norm = 0.0 if val == 0.0 else val
        return ("float", norm)
    return ("str", val)


def canonical_ast(node: ASTNode) -> Any:
    """Convert AST into a span-free structural tuple for Invariant I3 verification."""
    if isinstance(node, Program):
        return ("Program", tuple(canonical_ast(s) for s in node.statements))
    if isinstance(node, ImportStmt):
        return ("ImportStmt", node.path_token.literal, node.alias_token.lexeme)
    if isinstance(node, FromImportStmt):
        return (
            "FromImportStmt",
            node.path_token.literal,
            tuple(
                (it.name.lexeme, it.alias.lexeme if it.alias is not None else None)
                for it in node.items
            ),
        )
    if isinstance(node, LetStmt):
        return ("LetStmt", node.name, canonical_ast(node.value))
    if isinstance(node, AssignStmt):
        return ("AssignStmt", node.name, canonical_ast(node.value))
    if isinstance(node, IndexAssignStmt):
        return (
            "IndexAssignStmt",
            canonical_ast(node.target),
            canonical_ast(node.index),
            canonical_ast(node.value),
        )
    if isinstance(node, IfStmt):
        return (
            "IfStmt",
            canonical_ast(node.condition),
            tuple(canonical_ast(s) for s in node.then_body),
            tuple(
                (canonical_ast(b.condition), tuple(canonical_ast(s) for s in b.body))
                for b in node.elif_branches
            ),
            tuple(canonical_ast(s) for s in node.else_body) if node.else_body is not None else None,
        )
    if isinstance(node, WhileStmt):
        return ("WhileStmt", canonical_ast(node.condition), tuple(canonical_ast(s) for s in node.body))
    if isinstance(node, ForStmt):
        return (
            "ForStmt",
            node.var_name,
            canonical_ast(node.start),
            canonical_ast(node.end),
            tuple(canonical_ast(s) for s in node.body),
        )
    if isinstance(node, FuncDecl):
        return ("FuncDecl", node.name, node.params, tuple(canonical_ast(s) for s in node.body))
    if isinstance(node, ReturnStmt):
        return ("ReturnStmt", canonical_ast(node.value) if node.value is not None else None)
    if isinstance(node, BreakStmt):
        return ("BreakStmt",)
    if isinstance(node, ContinueStmt):
        return ("ContinueStmt",)
    if isinstance(node, ExprStmt):
        return ("ExprStmt", canonical_ast(node.expr))
    if isinstance(node, LiteralExpr):
        return ("LiteralExpr", _literal_canonical_key(node.value))
    if isinstance(node, IdentifierExpr):
        return ("IdentifierExpr", node.name)
    if isinstance(node, ListLiteralExpr):
        return ("ListLiteralExpr", tuple(canonical_ast(e) for e in node.elements))
    if isinstance(node, DictLiteralExpr):
        return (
            "DictLiteralExpr",
            tuple((canonical_ast(k), canonical_ast(v)) for k, v in node.pairs),
        )
    if isinstance(node, GroupingExpr):
        return ("GroupingExpr", canonical_ast(node.expr))
    if isinstance(node, UnaryExpr):
        return ("UnaryExpr", node.op, canonical_ast(node.operand))
    if isinstance(node, BinaryExpr):
        return ("BinaryExpr", node.op, canonical_ast(node.left), canonical_ast(node.right))
    if isinstance(node, LogicalExpr):
        return ("LogicalExpr", node.op, canonical_ast(node.left), canonical_ast(node.right))
    if isinstance(node, CallExpr):
        return ("CallExpr", canonical_ast(node.callee), tuple(canonical_ast(a) for a in node.args))
    if isinstance(node, IndexExpr):
        return ("IndexExpr", canonical_ast(node.target), canonical_ast(node.index))
    if isinstance(node, GetAttrExpr):
        return ("GetAttrExpr", canonical_ast(node.obj), node.name_token.lexeme)
    raise TypeError(f"Unsupported AST node in canonical_ast: {type(node).__name__}")


def _span_end_line(source: str, span: SourceSpan) -> int:
    """Compute the 1-based ending line number of ``span`` in ``source``."""
    seg = source[span.offset_start : span.offset_end]
    nl = 0
    i = 0
    n = len(seg)
    while i < n:
        ch = seg[i]
        if ch == "\r":
            nl += 1
            if i + 1 < n and seg[i + 1] == "\n":
                i += 2
            else:
                i += 1
        elif ch == "\n":
            nl += 1
            i += 1
        else:
            i += 1
    return span.line + nl


def _format_string_literal(value: str) -> str:
    """Format a Python string as a valid double-quoted ThaiCode string literal."""
    out: list[str] = ['"']
    for ch in value:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\0":
            out.append("\\0")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _format_number_literal(value: int | float) -> str:
    if isinstance(value, int):
        return str(value)
    if value == 0.0:
        return "0.0"
    if not math.isfinite(value):
        return repr(value)
    s = repr(value)
    return s


class _ASTPrinter:
    """Converts a parsed ThaiCode ``Program`` + ``TriviaTable`` into Wadler-Lindig ``Doc``."""

    def __init__(self, source: str, trivia: TriviaTable, cw: CachedWidth) -> None:
        self.source: str = source
        self.trivia: TriviaTable = trivia
        self.b: DocBuilder = DocBuilder(cw)
        self._total_lines: int = len(split_lines_strict(source))

    def _raw_slice(self, span: SourceSpan) -> str:
        return self.source[span.offset_start : span.offset_end]

    def _trailing_doc(self, line: int) -> Doc:
        comment = self.trivia.take_trailing(line)
        if comment is None:
            return EMPTY
        return self.b.line_suffix(self.b.text(" " + comment.text))

    def _emit_comment_list(
        self,
        comments: list[CommentTrivia],
        *,
        prev_end_line: int | None,
    ) -> tuple[list[Doc], int | None]:
        """Emit standalone comments with blank-line projection I4 (max 1 blank line)."""
        docs: list[Doc] = []
        last_line = prev_end_line
        for c in comments:
            if last_line is not None:
                if self.trivia.has_blank_line_between(last_line, c.line):
                    docs.append(LITERALLINE)
                docs.append(HARDLINE)
            docs.append(self.b.text(c.text))
            last_line = c.line
        return docs, last_line

    def print_program(self, prog: Program) -> Doc:
        parts: list[Doc] = []
        last_end_line: int | None = None

        for stmt in prog.statements:
            stmt_start_line = stmt.span.line
            lead = self.trivia.take_leading_before(stmt_start_line)
            if lead:
                c_docs, last_end_line = self._emit_comment_list(lead, prev_end_line=last_end_line)
                parts.extend(c_docs)

            if last_end_line is not None:
                if self.trivia.has_blank_line_between(last_end_line, stmt_start_line):
                    parts.append(LITERALLINE)
                parts.append(HARDLINE)

            parts.append(self._print_stmt(stmt))
            last_end_line = _span_end_line(self.source, stmt.span)

        # Any trailing/EOF comments
        rest = self.trivia.take_all_remaining()
        if rest:
            c_docs, last_end_line = self._emit_comment_list(rest, prev_end_line=last_end_line)
            parts.extend(c_docs)

        if not parts:
            return EMPTY
        # Single trailing newline at EOF (I4: 0 blank lines at start/end of file)
        parts.append(LITERALLINE)
        return self.b.concat(*parts)

    def _print_block(self, stmts: tuple[Stmt, ...], *, block_start_line: int, block_end_line: int) -> Doc:
        """Print an indented statement block with I4 (0 blank lines at block start/end)."""
        parts: list[Doc] = []
        last_end_line: int | None = None

        for stmt in stmts:
            stmt_start_line = stmt.span.line
            lead = self.trivia.take_leading_before(stmt_start_line, min_line=block_start_line)
            if lead:
                c_docs, last_end_line = self._emit_comment_list(lead, prev_end_line=last_end_line)
                parts.extend(c_docs)

            if last_end_line is not None:
                if self.trivia.has_blank_line_between(last_end_line, stmt_start_line):
                    parts.append(LITERALLINE)
                parts.append(HARDLINE)

            parts.append(self._print_stmt(stmt))
            last_end_line = _span_end_line(self.source, stmt.span)

        # Dangling comments inside the block before its closing keyword (หรือถ้า / ไม่งั้น / จบ)
        dangling = self.trivia.take_leading_before(block_end_line, min_line=block_start_line)
        if dangling:
            c_docs, last_end_line = self._emit_comment_list(dangling, prev_end_line=last_end_line)
            parts.extend(c_docs)

        if not parts:
            return EMPTY
        return self.b.indent(self.b.concat(HARDLINE, *parts), INDENT_SIZE)

    def _print_stmt(self, stmt: Stmt) -> Doc:
        end_line = _span_end_line(self.source, stmt.span)

        if isinstance(stmt, ImportStmt):
            path_doc = self._print_string_token(stmt.path_token.span, str(stmt.path_token.literal))
            return self.b.concat(
                self.b.text("นำเข้า "),
                path_doc,
                self.b.text(f" เป็น {stmt.alias_token.lexeme}"),
                self._trailing_doc(end_line),
            )

        if isinstance(stmt, FromImportStmt):
            path_doc = self._print_string_token(stmt.path_token.span, str(stmt.path_token.literal))
            item_docs: list[Doc] = []
            for it in stmt.items:
                if it.alias is not None:
                    item_docs.append(self.b.text(f"{it.name.lexeme} เป็น {it.alias.lexeme}"))
                else:
                    item_docs.append(self.b.text(it.name.lexeme))
            items_joined = self.b.join(self.b.text(", "), item_docs)
            return self.b.concat(
                self.b.text("จาก "),
                path_doc,
                self.b.text(" นำเข้า "),
                items_joined,
                self._trailing_doc(end_line),
            )

        if isinstance(stmt, LetStmt):
            return self.b.concat(
                self.b.text(f"ให้ {stmt.name} = "),
                self._print_expr(stmt.value),
                self._trailing_doc(end_line),
            )

        if isinstance(stmt, AssignStmt):
            return self.b.concat(
                self.b.text(f"{stmt.name} = "),
                self._print_expr(stmt.value),
                self._trailing_doc(end_line),
            )

        if isinstance(stmt, IndexAssignStmt):
            lhs_doc = self._print_index_brackets(
                stmt.target,
                stmt.index,
                stmt.bracket_span,
                stmt.value.span.offset_start,
            )
            val_doc = self._print_expr(stmt.value)
            return self.b.concat(
                lhs_doc,
                self.b.text(" = "),
                val_doc,
                self._trailing_doc(end_line),
            )

        if isinstance(stmt, ReturnStmt):
            if stmt.value is None:
                return self.b.concat(self.b.text("คืนค่า"), self._trailing_doc(end_line))
            return self.b.concat(
                self.b.text("คืนค่า "),
                self._print_expr(stmt.value),
                self._trailing_doc(end_line),
            )

        if isinstance(stmt, BreakStmt):
            return self.b.concat(self.b.text("หยุด"), self._trailing_doc(end_line))

        if isinstance(stmt, ContinueStmt):
            return self.b.concat(self.b.text("ข้าม"), self._trailing_doc(end_line))

        if isinstance(stmt, ExprStmt):
            return self.b.concat(self._print_expr(stmt.expr), self._trailing_doc(end_line))

        if isinstance(stmt, IfStmt):
            return self._print_if_stmt(stmt)

        if isinstance(stmt, WhileStmt):
            hdr_end = _span_end_line(self.source, stmt.condition.span)
            body_doc = self._print_block(stmt.body, block_start_line=hdr_end + 1, block_end_line=end_line)
            return self.b.concat(
                self.b.text("ขณะที่ "),
                self._print_expr(stmt.condition),
                self._trailing_doc(hdr_end),
                body_doc,
                HARDLINE,
                self.b.text("จบ"),
                self._trailing_doc(end_line),
            )

        if isinstance(stmt, ForStmt):
            hdr_end = _span_end_line(self.source, stmt.end.span)
            body_doc = self._print_block(stmt.body, block_start_line=hdr_end + 1, block_end_line=end_line)
            return self.b.concat(
                self.b.text(f"สำหรับ {stmt.var_name} = "),
                self._print_expr(stmt.start),
                self.b.text(" ถึง "),
                self._print_expr(stmt.end),
                self._trailing_doc(hdr_end),
                body_doc,
                HARDLINE,
                self.b.text("จบ"),
                self._trailing_doc(end_line),
            )

        if isinstance(stmt, FuncDecl):
            lparen_off, rparen_off, rparen_line = self._find_func_param_parens(stmt)
            hdr_end = rparen_line
            if lparen_off >= 0 and rparen_off > lparen_off and self.trivia.has_unconsumed_inside(lparen_off, rparen_off + 1):
                if not stmt.params:
                    inner_c = self.trivia.take_comments_strictly_inside(lparen_off, rparen_off + 1)
                    c_lines = self.b.join(HARDLINE, [self.b.text(c.text) for c in inner_c])
                    hdr_doc = self.b.group(
                        self.b.concat(
                            self.b.text(f"นิยาม {stmt.name}("),
                            self.b.indent(self.b.concat(HARDLINE, BREAK_PARENT, c_lines), INDENT_SIZE),
                            HARDLINE,
                            self.b.text(")"),
                        ),
                        break_forced=True,
                    )
                else:
                    hdr_doc = self._print_delimited_items_with_comments(
                        prefix=self.b.text(f"นิยาม {stmt.name}("),
                        close_tok=")",
                        items=[(sp, self.b.text(p)) for p, sp in zip(stmt.params, stmt.param_spans)],
                        outer_span=SourceSpan(
                            offset_start=lparen_off,
                            offset_end=rparen_off + 1,
                            line=stmt.keyword_span.line,
                            col=1,
                            end_col=1,
                            display_col=1,
                            display_end_col=1,
                        ),
                        allow_trailing_comma=False,
                    )
            else:
                params_str = ", ".join(stmt.params)
                hdr_doc = self.b.text(f"นิยาม {stmt.name}({params_str})")
            body_doc = self._print_block(stmt.body, block_start_line=hdr_end + 1, block_end_line=end_line)
            return self.b.concat(
                hdr_doc,
                self._trailing_doc(hdr_end),
                body_doc,
                HARDLINE,
                self.b.text("จบ"),
                self._trailing_doc(end_line),
            )

        raise TypeError(f"Unsupported Stmt node in formatter: {type(stmt).__name__}")

    def _find_func_param_parens(self, stmt: FuncDecl) -> tuple[int, int, int]:
        """Locate ``(`` and matching ``)`` offsets and closing line of a ``FuncDecl`` header."""
        src = self.source
        n = len(src)
        pos = stmt.name_span.offset_end
        line = stmt.name_span.line
        lparen_off = -1
        rparen_off = -1
        while pos < n:
            ch = src[pos]
            if ch == "\r":
                line += 1
                pos += 2 if (pos + 1 < n and src[pos + 1] == "\n") else 1
                continue
            if ch == "\n":
                line += 1
                pos += 1
                continue
            if ch == "/" and pos + 1 < n and src[pos + 1] == "/":
                pos += 2
                while pos < n and src[pos] not in ("\r", "\n"):
                    pos += 1
                continue
            if ch == "(" and lparen_off < 0:
                lparen_off = pos
            elif ch == ")" and lparen_off >= 0:
                rparen_off = pos
                break
            pos += 1
        if rparen_off >= 0:
            return (lparen_off, rparen_off, line)
        fallback_line = stmt.keyword_span.line
        if stmt.param_spans:
            fallback_line = max(fallback_line, _span_end_line(src, stmt.param_spans[-1]))
        return (-1, -1, fallback_line)

    def _print_index_brackets(
        self,
        target: Expr,
        index: Expr,
        bracket_span: SourceSpan,
        end_offset: int,
    ) -> Doc:
        """Render ``target[index]`` preserving comments before ``[`` and inside ``[...]``."""
        target_doc = self._print_expr(target)
        pre_bracket_c = self.trivia.take_comments_strictly_inside(
            target.span.offset_end - 1,
            bracket_span.offset_start,
        )
        if pre_bracket_c or self.trivia.has_unconsumed_inside(bracket_span.offset_start, end_offset):
            pre_c = self.trivia.take_comments_strictly_inside(
                bracket_span.offset_start,
                index.span.offset_start,
            )
            idx_doc = self._print_expr(index)
            post_c = self.trivia.take_comments_strictly_inside(
                index.span.offset_end - 1,
                end_offset,
            )
            hdr_c: Doc = EMPTY
            pre_idx_list = list(pre_c)
            if not pre_bracket_c and pre_idx_list and pre_idx_list[0].line == bracket_span.line and pre_idx_list[0].is_trailing:
                hdr_c = self.b.line_suffix(self.b.text(" " + pre_idx_list[0].text))
                pre_idx_list = pre_idx_list[1:]
            body_idx: list[Doc] = [BREAK_PARENT]
            for c in pre_bracket_c:
                body_idx.append(HARDLINE)
                body_idx.append(self.b.text(c.text))
            for c in pre_idx_list:
                body_idx.append(HARDLINE)
                body_idx.append(self.b.text(c.text))
            body_idx.append(HARDLINE)
            body_idx.append(idx_doc)
            idx_end_line = _span_end_line(self.source, index.span)
            for idx_c, c in enumerate(post_c):
                if idx_c == 0 and c.line == idx_end_line and c.is_trailing:
                    body_idx.append(self.b.line_suffix(self.b.text(" " + c.text)))
                else:
                    body_idx.append(HARDLINE)
                    body_idx.append(self.b.text(c.text))
            return self.b.group(
                self.b.concat(
                    target_doc,
                    self.b.text("["),
                    hdr_c,
                    self.b.indent(self.b.concat(*body_idx), INDENT_SIZE),
                    HARDLINE,
                    self.b.text("]"),
                ),
                break_forced=True,
            )
        return self.b.concat(
            target_doc,
            self.b.text("["),
            self._print_expr(index),
            self.b.text("]"),
        )

    def _find_else_line(self, stmt: IfStmt, search_after: int, end_line: int) -> int:
        """Locate the matching top-level ``ไม่งั้น`` inside ``IfStmt`` via exact lexer tokens."""
        from thaicode.tokens import TokenType

        lines = split_lines_strict(self.source)
        depth = 0
        for ln in range(max(1, search_after), min(len(lines), end_line)):
            raw_line = lines[ln - 1][0]
            if not raw_line.strip(" \t"):
                continue
            try:
                line_toks = tokenize(raw_line)
            except Exception:
                continue
            first_tok = line_toks[0] if line_toks else None
            if first_tok is None:
                continue
            tt = first_tok.type
            if tt in (TokenType.IF, TokenType.WHILE, TokenType.FOR, TokenType.FUNC):
                depth += 1
            elif tt is TokenType.END:
                if depth > 0:
                    depth -= 1
            elif tt is TokenType.ELSE and depth == 0:
                return ln
        if stmt.else_body:
            return max(search_after, stmt.else_body[0].span.line - 1)
        return max(search_after, end_line - 1)

    def _print_if_stmt(self, stmt: IfStmt) -> Doc:
        end_line = _span_end_line(self.source, stmt.span)
        parts: list[Doc] = []

        if_hdr_end = _span_end_line(self.source, stmt.condition.span)
        # Determine where the `then` branch ends
        if stmt.elif_branches:
            then_end = stmt.elif_branches[0].keyword_span.line
        elif stmt.else_body is not None:
            then_end = self._find_else_line(stmt, if_hdr_end + 1, end_line)
        else:
            then_end = end_line

        parts.append(self.b.text("ถ้า "))
        parts.append(self._print_expr(stmt.condition))
        parts.append(self._trailing_doc(if_hdr_end))
        parts.append(self._print_block(stmt.then_body, block_start_line=if_hdr_end + 1, block_end_line=then_end))

        for idx, branch in enumerate(stmt.elif_branches):
            b_hdr_end = _span_end_line(self.source, branch.condition.span)
            if idx + 1 < len(stmt.elif_branches):
                b_end = stmt.elif_branches[idx + 1].keyword_span.line
            elif stmt.else_body is not None:
                b_end = self._find_else_line(stmt, b_hdr_end + 1, end_line)
            else:
                b_end = end_line
            parts.append(HARDLINE)
            parts.append(self.b.text("หรือถ้า "))
            parts.append(self._print_expr(branch.condition))
            parts.append(self._trailing_doc(b_hdr_end))
            parts.append(self._print_block(branch.body, block_start_line=b_hdr_end + 1, block_end_line=b_end))

        if stmt.else_body is not None:
            prev_line = (
                _span_end_line(self.source, stmt.elif_branches[-1].span)
                if stmt.elif_branches
                else if_hdr_end
            )
            else_line = self._find_else_line(stmt, prev_line + 1, end_line)
            parts.append(HARDLINE)
            parts.append(self.b.text("ไม่งั้น"))
            parts.append(self._trailing_doc(else_line))
            parts.append(self._print_block(stmt.else_body, block_start_line=else_line + 1, block_end_line=end_line))

        parts.append(HARDLINE)
        parts.append(self.b.text("จบ"))
        parts.append(self._trailing_doc(end_line))
        return self.b.concat(*parts)

    def _print_string_token(self, span: SourceSpan, literal: str) -> Doc:
        raw = self._raw_slice(span)
        if (
            len(raw) >= 2
            and raw[0] in ('"', "'")
            and raw[-1] == raw[0]
            and "\r" not in raw
            and "\n" not in raw
        ):
            return self.b.text(raw)
        return self.b.text(_format_string_literal(literal))

    def _print_expr(self, expr: Expr) -> Doc:
        if isinstance(expr, LiteralExpr):
            val = expr.value
            if val is None:
                return self.b.text("ว่าง")
            if isinstance(val, bool):
                return self.b.text("จริง" if val else "เท็จ")
            if isinstance(val, str):
                return self._print_string_token(expr.span, val)
            return self.b.text(_format_number_literal(val))

        if isinstance(expr, IdentifierExpr):
            return self.b.text(expr.name)

        if isinstance(expr, GroupingExpr):
            if self.trivia.has_unconsumed_inside(expr.span.offset_start, expr.span.offset_end):
                inner_doc = self._print_expr(expr.expr)
                inner_c = self.trivia.take_comments_strictly_inside(
                    expr.span.offset_start,
                    expr.span.offset_end,
                )
                pre_docs: list[Doc] = [BREAK_PARENT]
                post_docs: list[Doc] = []
                for c in inner_c:
                    if c.offset_start < expr.expr.span.offset_start:
                        pre_docs.append(HARDLINE)
                        pre_docs.append(self.b.text(c.text))
                    else:
                        post_docs.append(HARDLINE)
                        post_docs.append(self.b.text(c.text))
                return self.b.group(
                    self.b.concat(
                        self.b.text("("),
                        self.b.indent(
                            self.b.concat(*pre_docs, HARDLINE, inner_doc, *post_docs),
                            INDENT_SIZE,
                        ),
                        HARDLINE,
                        self.b.text(")"),
                    ),
                    break_forced=True,
                )
            return self.b.group(
                self.b.concat(
                    self.b.text("("),
                    self.b.indent(self.b.concat(SOFTLINE, self._print_expr(expr.expr)), INDENT_SIZE),
                    SOFTLINE,
                    self.b.text(")"),
                )
            )

        if isinstance(expr, UnaryExpr):
            mid_c = self.trivia.take_comments_strictly_inside(
                expr.op_span.offset_end - 1,
                expr.operand.span.offset_start,
            )
            operand_doc = self._print_expr(expr.operand)
            op_prefix = "ไม่ " if expr.op == "ไม่" else expr.op
            if mid_c:
                op_end_line = _span_end_line(self.source, expr.op_span)
                parts_u: list[Doc] = [self.b.text(expr.op)]
                for idx_c, c in enumerate(mid_c):
                    if idx_c == 0 and c.line == op_end_line and c.is_trailing:
                        parts_u.append(self.b.line_suffix(self.b.text(" " + c.text)))
                    else:
                        parts_u.append(HARDLINE)
                        parts_u.append(self.b.text(c.text))
                parts_u.append(HARDLINE)
                parts_u.append(operand_doc)
                return self.b.concat(*parts_u)
            return self.b.concat(self.b.text(op_prefix), operand_doc)

        if isinstance(expr, (BinaryExpr, LogicalExpr)):
            left_doc = self._print_expr(expr.left)
            # Consume comments strictly between left operand end and right operand start
            # BEFORE printing right operand so nested expressions never invert comment order!
            mid_comments = self.trivia.take_comments_strictly_inside(
                expr.left.span.offset_end - 1,
                expr.right.span.offset_start,
            )
            right_doc = self._print_expr(expr.right)
            if mid_comments:
                left_end_line = _span_end_line(self.source, expr.left.span)
                mid_parts: list[Doc] = [left_doc]
                for idx_c, c in enumerate(mid_comments):
                    if idx_c == 0 and c.line == left_end_line and c.is_trailing:
                        mid_parts.append(self.b.line_suffix(self.b.text(" " + c.text)))
                    else:
                        mid_parts.append(HARDLINE)
                        mid_parts.append(self.b.text(c.text))
                mid_parts.append(HARDLINE)
                mid_parts.append(self.b.text(f"{expr.op} "))
                mid_parts.append(right_doc)
                return self.b.concat(*mid_parts)
            return self.b.concat(
                left_doc,
                self.b.text(f" {expr.op} "),
                right_doc,
            )

        if isinstance(expr, GetAttrExpr):
            obj_doc = self._print_expr(expr.obj)
            mid_c = self.trivia.take_comments_strictly_inside(
                expr.obj.span.offset_end - 1,
                expr.name_token.span.offset_start,
            )
            if mid_c:
                obj_end_line = _span_end_line(self.source, expr.obj.span)
                parts_g: list[Doc] = [obj_doc]
                for idx_c, c in enumerate(mid_c):
                    if idx_c == 0 and c.line == obj_end_line and c.is_trailing:
                        parts_g.append(self.b.line_suffix(self.b.text(" " + c.text)))
                    else:
                        parts_g.append(HARDLINE)
                        parts_g.append(self.b.text(c.text))
                parts_g.append(HARDLINE)
                parts_g.append(self.b.text(f".{expr.name_token.lexeme}"))
                return self.b.concat(*parts_g)
            return self.b.concat(
                obj_doc,
                self.b.text(f".{expr.name_token.lexeme}"),
            )

        if isinstance(expr, IndexExpr):
            return self._print_index_brackets(
                expr.target,
                expr.index,
                expr.bracket_span,
                expr.span.offset_end,
            )

        if isinstance(expr, CallExpr):
            callee_doc = self._print_expr(expr.callee)
            call_inner_start = expr.callee.span.offset_end - 1
            if not expr.args:
                inner_c = self.trivia.take_comments_strictly_inside(call_inner_start, expr.span.offset_end)
                if not inner_c:
                    return self.b.concat(callee_doc, self.b.text("()"))
                c_lines = self.b.join(HARDLINE, [self.b.text(c.text) for c in inner_c])
                return self.b.group(
                    self.b.concat(
                        callee_doc,
                        self.b.text("("),
                        self.b.indent(self.b.concat(HARDLINE, BREAK_PARENT, c_lines), INDENT_SIZE),
                        HARDLINE,
                        self.b.text(")"),
                    ),
                    break_forced=True,
                )
            if self.trivia.has_unconsumed_inside(call_inner_start, expr.span.offset_end):
                return self._print_delimited_items_with_comments(
                    prefix=self.b.concat(callee_doc, self.b.text("(")),
                    close_tok=")",
                    items=[(a.span, self._print_expr(a)) for a in expr.args],
                    outer_span=SourceSpan(
                        offset_start=call_inner_start,
                        offset_end=expr.span.offset_end,
                        line=_span_end_line(self.source, expr.callee.span),
                        col=1,
                        end_col=1,
                        display_col=1,
                        display_end_col=1,
                    ),
                    allow_trailing_comma=False,
                )
            arg_docs = [self._print_expr(a) for a in expr.args]
            # ThaiCode forbids trailing commas in () — never emit trailing comma!
            inner = self.b.join(self.b.concat(self.b.text(","), LINE), arg_docs)
            return self.b.group(
                self.b.concat(
                    callee_doc,
                    self.b.text("("),
                    self.b.indent(self.b.concat(SOFTLINE, inner), INDENT_SIZE),
                    SOFTLINE,
                    self.b.text(")"),
                )
            )

        if isinstance(expr, ListLiteralExpr):
            if not expr.elements:
                inner_c = self.trivia.take_comments_strictly_inside(expr.span.offset_start, expr.span.offset_end)
                if not inner_c:
                    return self.b.text("[]")
                c_lines = self.b.join(HARDLINE, [self.b.text(c.text) for c in inner_c])
                return self.b.group(
                    self.b.concat(
                        self.b.text("["),
                        self.b.indent(self.b.concat(HARDLINE, BREAK_PARENT, c_lines), INDENT_SIZE),
                        HARDLINE,
                        self.b.text("]"),
                    ),
                    break_forced=True,
                )
            if self.trivia.has_unconsumed_inside(expr.span.offset_start, expr.span.offset_end):
                return self._print_delimited_items_with_comments(
                    prefix=self.b.text("["),
                    close_tok="]",
                    items=[(e.span, self._print_expr(e)) for e in expr.elements],
                    outer_span=expr.span,
                    allow_trailing_comma=False,
                )
            elem_docs = [self._print_expr(e) for e in expr.elements]
            # ThaiCode forbids trailing commas in [] — never emit trailing comma!
            inner = self.b.join(self.b.concat(self.b.text(","), LINE), elem_docs)
            return self.b.group(
                self.b.concat(
                    self.b.text("["),
                    self.b.indent(self.b.concat(SOFTLINE, inner), INDENT_SIZE),
                    SOFTLINE,
                    self.b.text("]"),
                )
            )

        if isinstance(expr, DictLiteralExpr):
            if not expr.pairs:
                inner_c = self.trivia.take_comments_strictly_inside(expr.span.offset_start, expr.span.offset_end)
                if not inner_c:
                    return self.b.text("{}")
                c_lines = self.b.join(HARDLINE, [self.b.text(c.text) for c in inner_c])
                return self.b.group(
                    self.b.concat(
                        self.b.text("{"),
                        self.b.indent(self.b.concat(HARDLINE, BREAK_PARENT, c_lines), INDENT_SIZE),
                        HARDLINE,
                        self.b.text("}"),
                    ),
                    break_forced=True,
                )
            if self.trivia.has_unconsumed_inside(expr.span.offset_start, expr.span.offset_end):
                pair_items: list[tuple[SourceSpan, Doc]] = []
                for k, v in expr.pairs:
                    pair_span = SourceSpan(
                        offset_start=k.span.offset_start,
                        offset_end=v.span.offset_end,
                        line=k.span.line,
                        col=k.span.col,
                        end_col=v.span.end_col,
                        display_col=k.span.display_col,
                        display_end_col=v.span.display_end_col,
                    )
                    k_doc = self._print_expr(k)
                    kv_mid = self.trivia.take_comments_strictly_inside(
                        k.span.offset_end - 1,
                        v.span.offset_start,
                    )
                    v_doc = self._print_expr(v)
                    if kv_mid:
                        k_end_line = _span_end_line(self.source, k.span)
                        kv_parts: list[Doc] = [k_doc, self.b.text(":")]
                        for idx_c, c in enumerate(kv_mid):
                            if idx_c == 0 and c.line == k_end_line and c.is_trailing:
                                kv_parts.append(self.b.line_suffix(self.b.text(" " + c.text)))
                            else:
                                kv_parts.append(HARDLINE)
                                kv_parts.append(self.b.text(c.text))
                        kv_parts.append(HARDLINE)
                        kv_parts.append(v_doc)
                        pair_items.append((pair_span, self.b.concat(*kv_parts)))
                    else:
                        pair_items.append(
                            (pair_span, self.b.concat(k_doc, self.b.text(": "), v_doc))
                        )
                return self._print_delimited_items_with_comments(
                    prefix=self.b.text("{"),
                    close_tok="}",
                    items=pair_items,
                    outer_span=expr.span,
                    allow_trailing_comma=True,
                )

            pair_docs = [
                self.b.concat(self._print_expr(k), self.b.text(": "), self._print_expr(v))
                for k, v in expr.pairs
            ]
            inner = self.b.join(self.b.concat(self.b.text(","), LINE), pair_docs)
            return self.b.group(
                self.b.concat(
                    self.b.text("{"),
                    self.b.indent(self.b.concat(LINE, inner, self.b.if_break(self.b.text(","), EMPTY)), INDENT_SIZE),
                    LINE,
                    self.b.text("}"),
                )
            )

        raise TypeError(f"Unsupported Expr node in formatter: {type(expr).__name__}")

    def _print_delimited_items_with_comments(
        self,
        *,
        prefix: Doc,
        close_tok: str,
        items: list[tuple[SourceSpan, Doc]],
        outer_span: SourceSpan,
        allow_trailing_comma: bool,
    ) -> Doc:
        """Render multiline ``[...]``, ``(...)``, or ``{...}`` preserving internal comments in exact offset order."""
        # Collect comments strictly inside the delimiters without stealing outer trailing comments
        # Note: nested items have already consumed their own strictly-inside comments when built.
        inner_comments = self.trivia.take_comments_strictly_inside(
            outer_span.offset_start,
            outer_span.offset_end,
        )
        c_idx = 0
        c_len = len(inner_comments)

        # Header trailing comment on the opening delimiter line (before first item)
        hdr_comment_doc: Doc = EMPTY
        if c_idx < c_len and inner_comments[c_idx].line == outer_span.line and inner_comments[c_idx].offset_start < items[0][0].offset_start:
            hdr_comment_doc = self.b.line_suffix(self.b.text(" " + inner_comments[c_idx].text))
            c_idx += 1

        body_parts: list[Doc] = [BREAK_PARENT]
        for idx, (item_span, item_doc) in enumerate(items):
            # Standalone comments preceding this item
            while c_idx < c_len and inner_comments[c_idx].offset_start < item_span.offset_start:
                body_parts.append(HARDLINE)
                body_parts.append(self.b.text(inner_comments[c_idx].text))
                c_idx += 1

            is_last = idx == len(items) - 1
            comma_doc = self.b.text(",") if (not is_last or allow_trailing_comma) else EMPTY

            # Trailing comment on the same line right after this item (and before next item)
            item_end_line = _span_end_line(self.source, item_span)
            next_start = items[idx + 1][0].offset_start if not is_last else outer_span.offset_end
            item_trailing: Doc = EMPTY
            if (
                c_idx < c_len
                and inner_comments[c_idx].line == item_end_line
                and inner_comments[c_idx].offset_start < next_start
            ):
                item_trailing = self.b.line_suffix(self.b.text(" " + inner_comments[c_idx].text))
                c_idx += 1

            body_parts.append(HARDLINE)
            body_parts.append(self.b.concat(item_doc, comma_doc, item_trailing))

        # Any trailing comments inside the delimiter before the closing bracket
        while c_idx < c_len:
            body_parts.append(HARDLINE)
            body_parts.append(self.b.text(inner_comments[c_idx].text))
            c_idx += 1

        return self.b.group(
            self.b.concat(
                prefix,
                hdr_comment_doc,
                self.b.indent(self.b.concat(*body_parts), INDENT_SIZE),
                HARDLINE,
                self.b.text(close_tok),
            ),
            break_forced=True,
        )


def format_source(
    source: str,
    *,
    max_width: int = DEFAULT_MAX_WIDTH,
    eol_mode: str = "lf",
    filename: str = "<input>",
) -> FormatResult:
    """Format ThaiCode ``source`` with Fail-Closed Invariant I1 & I3 verification."""
    if max_width < 1:
        raise ValueError(f"max_width must be >= 1, got {max_width}")
    if eol_mode not in ("lf", "preserve"):
        raise ValueError(f"eol_mode must be 'lf' or 'preserve', got {eol_mode!r}")

    clean_src = source[1:] if source.startswith("\ufeff") else source

    # Check I5 EOL purity for --eol preserve
    detected_eol = detect_eol_kind(clean_src)
    if eol_mode == "preserve":
        if detected_eol == "mixed":
            span = SourceSpan(0, min(1, len(clean_src)), 1, 1, 2, 1, 2)
            raise make_e6xx(
                "E642",
                reason_th="ไฟล์มีตัวจบบรรทัด LF และ CRLF/CR ปนกันในโหมด --eol preserve",
                span=span,
                reason_key="mixed_eol",
            )
        eol = "\r\n" if detected_eol == "crlf" else ("\r" if detected_eol == "cr" else "\n")
    else:
        eol = "\n"

    # Parse original source (raises LexError / ParseError with Exit 65 on syntax errors)
    orig_tokens = tokenize(clean_src)
    orig_ast = parse(orig_tokens)

    trivia = TriviaTable(clean_src)
    cw = CachedWidth()
    printer = _ASTPrinter(clean_src, trivia, cw)
    doc = printer.print_program(orig_ast)

    # I1 Step A: Ensure trivia side-table consumed 100% of comments (Fail-Closed)
    trivia.assert_all_consumed()

    formatted = render_doc(doc, max_width=max_width, eol=eol)

    # I1 Step B: Verify extracted comments match verbatim (Fail-Closed -> E640, Exit 70)
    orig_comments = extract_comments(clean_src)
    fmt_comments = extract_comments(formatted)
    if fmt_comments != orig_comments:
        span = SourceSpan(0, min(1, len(clean_src)), 1, 1, 2, 1, 2)
        raise make_e6xx(
            "E640",
            reason_th=f"จำนวนหรือเนื้อหาคอมเมนต์เปลี่ยน ({len(orig_comments)} -> {len(fmt_comments)})",
            span=span,
            reason_key="comment_mismatch",
            internal_ctx={"filename": filename},
        )

    # I3: Verify canonical AST equivalence (Fail-Closed -> E641, Exit 70)
    try:
        new_tokens = tokenize(formatted)
        new_ast = parse(new_tokens)
    except Exception as exc:
        span = SourceSpan(0, min(1, len(clean_src)), 1, 1, 2, 1, 2)
        raise make_e6xx(
            "E641",
            reason_th=f"โค้ดหลังจัดรูปแบบไม่สามารถ parse กลับได้: {exc}",
            span=span,
            reason_key="formatted_reparse_failed",
            internal_ctx={"filename": filename},
        ) from exc

    if canonical_ast(new_ast) != canonical_ast(orig_ast):
        span = SourceSpan(0, min(1, len(clean_src)), 1, 1, 2, 1, 2)
        raise make_e6xx(
            "E641",
            reason_th="โครงสร้าง AST หลังจัดรูปแบบไม่ตรงกับต้นฉบับ",
            span=span,
            reason_key="ast_mismatch",
            internal_ctx={"filename": filename},
        )

    changed = formatted.encode("utf-8") != clean_src.encode("utf-8")
    return FormatResult(
        formatted=formatted,
        changed=changed,
        eol=eol,
        max_width=max_width,
    )
