"""AST node definitions for ThaiCode v0.3 (Spec Section 3.1 & 3.2).

All concrete nodes use ``@dataclass(eq=False, slots=True)`` and inherit from
slotted base classes (``__slots__ = ()``) so instances carry no ``__dict__``,
support structural ``match``/``case`` dispatch, and use identity-based hashing
(``id``) so ``Static Lexical Resolver`` tables (``dict[ASTNode, int]``) never
collide on distinct expressions with identical fields.
"""

from __future__ import annotations

from dataclasses import dataclass

from thaicode.tokens import SourceSpan, Token


def merge_spans(start: SourceSpan, end: SourceSpan) -> SourceSpan:
    """Merge ``start`` and ``end`` spans into a single ``SourceSpan``.

    When ``start`` and ``end`` lie on the same line, all parallel coordinates
    (byte/char offsets, code-point columns, and visual display columns) span
    from ``start`` through ``end``.

    When an expression or statement spans multiple lines (e.g. ``-\\nจริง`` in
    T14), the merged span anchors its line/column underline to ``start`` while
    extending ``offset_end`` to ``end.offset_end`` so single-line caret
    rendering never overflows or underflows.
    """
    if start.line == end.line:
        return SourceSpan(
            offset_start=start.offset_start,
            offset_end=end.offset_end,
            line=start.line,
            col=start.col,
            end_col=end.end_col,
            display_col=start.display_col,
            display_end_col=end.display_end_col,
        )
    return SourceSpan(
        offset_start=start.offset_start,
        offset_end=end.offset_end,
        line=start.line,
        col=start.col,
        end_col=start.end_col,
        display_col=start.display_col,
        display_end_col=start.display_end_col,
    )


class ASTNode:
    """Base class for all ThaiCode v0.2 AST nodes."""

    __slots__ = ()


class Expr(ASTNode):
    """Base class for all ThaiCode v0.2 expression nodes."""

    __slots__ = ()


class Stmt(ASTNode):
    """Base class for all ThaiCode v0.2 statement nodes."""

    __slots__ = ()


# ---------------------------------------------------------------------------
# Expression Nodes
# ---------------------------------------------------------------------------


@dataclass(eq=False, slots=True)
class LiteralExpr(Expr):
    """Literal constant: number (int/float), string, bool (จริง/เท็จ), or nil (ว่าง)."""

    value: int | float | str | bool | None
    span: SourceSpan


@dataclass(eq=False, slots=True)
class IdentifierExpr(Expr):
    """Variable or function name reference."""

    name: str
    span: SourceSpan


@dataclass(eq=False, slots=True)
class ListLiteralExpr(Expr):
    """List literal expression: ``[elem1, elem2, ...]``."""

    elements: tuple[Expr, ...]
    span: SourceSpan


@dataclass(eq=False, slots=True)
class DictLiteralExpr(Expr):
    """Thai dictionary literal expression: ``{key1: val1, key2: val2, ...}``."""

    pairs: tuple[tuple[Expr, Expr], ...]
    span: SourceSpan


@dataclass(eq=False, slots=True)
class GroupingExpr(Expr):
    """Parenthesized expression: ``(expr)``.

    Preserving explicit grouping allows the parser to distinguish valid
    parenthesized comparisons like ``(a < b) == จริง`` from chained
    non-associative comparisons like ``a < b == จริง``, and to reject
    invalid parenthesized L-values like ``(ก) = 1`` with ``E205``.
    """

    expr: Expr
    span: SourceSpan


@dataclass(eq=False, slots=True)
class UnaryExpr(Expr):
    """Prefix unary expression: ``ไม่ expr``, ``-expr``, or ``+expr``."""

    op: str
    op_span: SourceSpan
    operand: Expr
    span: SourceSpan


@dataclass(eq=False, slots=True)
class BinaryExpr(Expr):
    """Infix binary arithmetic or comparison expression."""

    left: Expr
    op: str
    op_span: SourceSpan
    right: Expr
    span: SourceSpan


@dataclass(eq=False, slots=True)
class LogicalExpr(Expr):
    """Short-circuit logical expression: ``left และ right`` or ``left หรือ right``."""

    left: Expr
    op: str
    op_span: SourceSpan
    right: Expr
    span: SourceSpan


@dataclass(eq=False, slots=True)
class CallExpr(Expr):
    """Function call expression: ``callee(arg1, arg2, ...)``."""

    callee: Expr
    args: tuple[Expr, ...]
    span: SourceSpan


@dataclass(eq=False, slots=True)
class IndexExpr(Expr):
    """Sequence or dictionary indexing expression: ``target[index]``."""

    target: Expr
    index: Expr
    bracket_span: SourceSpan
    span: SourceSpan


@dataclass(eq=False, slots=True)
class GetAttrExpr(Expr):
    """Module attribute access expression: ``obj.name``."""

    obj: Expr
    name_token: Token
    dot_span: SourceSpan
    span: SourceSpan


# ---------------------------------------------------------------------------
# Statement Nodes & Program Root
# ---------------------------------------------------------------------------


@dataclass(eq=False, slots=True)
class Program(ASTNode):
    """Root AST node representing a full ThaiCode program."""

    statements: tuple[Stmt, ...]
    span: SourceSpan


@dataclass(eq=False, slots=True)
class ImportItem(ASTNode):
    """Single item in a selective import: ``IDENT [ "เป็น" IDENT ]``."""

    name: Token
    alias: Token | None
    span: SourceSpan


@dataclass(eq=False, slots=True)
class ImportStmt(Stmt):
    """Qualified module import: ``นำเข้า STRING เป็น IDENT``."""

    path_token: Token
    alias_token: Token
    span: SourceSpan


@dataclass(eq=False, slots=True)
class FromImportStmt(Stmt):
    """Selective module import: ``จาก STRING นำเข้า ImportItem { "," ImportItem }``."""

    path_token: Token
    items: tuple[ImportItem, ...]
    span: SourceSpan


@dataclass(eq=False, slots=True)
class LetStmt(Stmt):
    """Variable declaration: ``ให้ IDENT = Expr``."""

    name: str
    name_span: SourceSpan
    value: Expr
    span: SourceSpan


@dataclass(eq=False, slots=True)
class AssignStmt(Stmt):
    """Variable reassignment: ``IDENT = Expr``."""

    name: str
    name_span: SourceSpan
    value: Expr
    span: SourceSpan


@dataclass(eq=False, slots=True)
class IndexAssignStmt(Stmt):
    """Mutable index or key assignment: ``target[index] = value``."""

    target: Expr
    index: Expr
    value: Expr
    bracket_span: SourceSpan
    span: SourceSpan


@dataclass(eq=False, slots=True)
class ElifBranch(ASTNode):
    """An ``หรือถ้า condition ...`` branch attached to an ``IfStmt``."""

    condition: Expr
    body: tuple[Stmt, ...]
    keyword_span: SourceSpan
    span: SourceSpan


@dataclass(eq=False, slots=True)
class IfStmt(Stmt):
    """Conditional statement: ``ถ้า ... { หรือถ้า ... } [ ไม่งั้น ... ] จบ``."""

    condition: Expr
    then_body: tuple[Stmt, ...]
    elif_branches: tuple[ElifBranch, ...]
    else_body: tuple[Stmt, ...] | None
    keyword_span: SourceSpan
    span: SourceSpan


@dataclass(eq=False, slots=True)
class WhileStmt(Stmt):
    """While loop statement: ``ขณะที่ condition ... จบ``."""

    condition: Expr
    body: tuple[Stmt, ...]
    keyword_span: SourceSpan
    span: SourceSpan


@dataclass(eq=False, slots=True)
class ForStmt(Stmt):
    """Counted range loop: ``สำหรับ IDENT = start ถึง end ... จบ``."""

    var_name: str
    var_span: SourceSpan
    start: Expr
    end: Expr
    body: tuple[Stmt, ...]
    keyword_span: SourceSpan
    span: SourceSpan


@dataclass(eq=False, slots=True)
class FuncDecl(Stmt):
    """Function declaration: ``นิยาม IDENT(params...) ... จบ``."""

    name: str
    name_span: SourceSpan
    params: tuple[str, ...]
    param_spans: tuple[SourceSpan, ...]
    body: tuple[Stmt, ...]
    keyword_span: SourceSpan
    span: SourceSpan


@dataclass(eq=False, slots=True)
class ReturnStmt(Stmt):
    """Return statement: ``คืนค่า [Expr]``."""

    value: Expr | None
    keyword_span: SourceSpan
    span: SourceSpan


@dataclass(eq=False, slots=True)
class BreakStmt(Stmt):
    """Loop break statement: ``หยุด``."""

    span: SourceSpan


@dataclass(eq=False, slots=True)
class ContinueStmt(Stmt):
    """Loop continue statement: ``ข้าม``."""

    span: SourceSpan


@dataclass(eq=False, slots=True)
class ExprStmt(Stmt):
    """Expression statement: ``Expr``."""

    expr: Expr
    span: SourceSpan
