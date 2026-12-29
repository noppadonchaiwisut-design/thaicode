"""Static Lexical Resolver Pass for ThaiCode v0.3 (Spec Section 4).

Walks the AST in a single pass after ``Parser`` and before ``Evaluator`` to:
1. Compute lexical hop distances (``locals: dict[ASTNode, int]``) for every
   local ``IdentifierExpr`` and ``AssignStmt`` so closures bind to the exact
   lexically enclosing frame (solving the classic ``showA`` bug).
2. Catch static structural errors before execution (exit code ``65``):
   - ``E251``: ``คืนค่า`` outside a function
   - ``E252``: ``หยุด`` / ``ข้าม`` outside a loop (including inside functions
     nested within a loop)
   - ``E253``: Reading a local variable inside its own initializer (``ให้ ก = ก``)
   - ``E254``: Duplicate variable/parameter declaration in the same local scope
     or duplicate bound names in the same ``FromImportStmt``
   - ``E255``: ``นำเข้า`` / ``จาก ... นำเข้า`` used outside top-level scope
"""

from __future__ import annotations

from thaicode.ast_nodes import (
    ASTNode,
    AssignStmt,
    BinaryExpr,
    BreakStmt,
    CallExpr,
    ContinueStmt,
    DictLiteralExpr,
    Expr,
    ExprStmt,
    ForStmt,
    FromImportStmt,
    FuncDecl,
    GetAttrExpr,
    GroupingExpr,
    IdentifierExpr,
    IfStmt,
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
from thaicode.diagnostics import (
    ResolveError,
    make_e251,
    make_e252,
    make_e253,
    make_e254,
    make_e255,
)
from thaicode.tokens import SourceSpan


class Resolver:
    """Single-pass Static Lexical Scope Resolver for ThaiCode v0.2.

    Maintains a stack of **local** scopes only (global scope is omitted so
    top-level globals and REPL re-declarations continue to resolve dynamically
    against ``Evaluator.global_env``). Every ``_begin_scope()`` matches a
    runtime ``Environment(enclosing=...)`` allocation in ``Evaluator`` 1-to-1.
    """

    def __init__(self) -> None:
        self._scopes: list[dict[str, bool]] = []
        self._scope_spans: list[dict[str, SourceSpan]] = []
        self.locals: dict[ASTNode, int] = {}
        self.errors: list[ResolveError] = []
        self._in_function: bool = False
        self._loop_depth: int = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def resolve_collecting(
        self,
        program: Program,
    ) -> tuple[dict[ASTNode, int], list[ResolveError]]:
        """Resolve ``program``, accumulating all ``ResolveError`` diagnostics."""
        self._scopes = []
        self._scope_spans = []
        self.locals = {}
        self.errors = []
        self._in_function = False
        self._loop_depth = 0

        for stmt in program.statements:
            self._resolve_stmt(stmt)

        return dict(self.locals), list(self.errors)

    def resolve(self, program: Program) -> dict[ASTNode, int]:
        """Resolve ``program`` and raise the first ``ResolveError`` if any occur."""
        locals_map, errors = self.resolve_collecting(program)
        if errors:
            raise errors[0]
        return locals_map

    # ------------------------------------------------------------------
    # Scope Stack Helpers
    # ------------------------------------------------------------------

    def _begin_scope(self) -> None:
        self._scopes.append({})
        self._scope_spans.append({})

    def _end_scope(self) -> None:
        self._scopes.pop()
        self._scope_spans.pop()

    def _declare(
        self,
        name: str,
        span: SourceSpan,
        *,
        is_param: bool = False,
        fn_name: str | None = None,
    ) -> None:
        if not self._scopes:
            return
        scope = self._scopes[-1]
        spans = self._scope_spans[-1]
        if name in scope:
            if is_param and fn_name is not None:
                self.errors.append(
                    make_e254(
                        name=name,
                        span=span,
                        secondary_span=spans.get(name),
                        message_override=(
                            f'พารามิเตอร์ "{name}" ซ้ำกันในนิยามฟังก์ชัน "{fn_name}"'
                        ),
                        hint_override="ตั้งชื่อพารามิเตอร์แต่ละตัวของฟังก์ชันไม่ให้ซ้ำกัน",
                        internal_ctx={
                            "rule": "duplicate_func_param",
                            "fn": fn_name,
                            "param": name,
                        },
                    )
                )
            else:
                self.errors.append(
                    make_e254(
                        name=name,
                        span=span,
                        secondary_span=spans.get(name),
                        internal_ctx={
                            "rule": "duplicate_local_decl",
                            "name": name,
                        },
                    )
                )
            return
        scope[name] = False
        spans[name] = span

    def _define(self, name: str) -> None:
        if not self._scopes:
            return
        self._scopes[-1][name] = True

    def _resolve_local(self, node: ASTNode, name: str) -> None:
        for i in range(len(self._scopes) - 1, -1, -1):
            if name in self._scopes[i]:
                self.locals[node] = len(self._scopes) - 1 - i
                return

    def _resolve_block(self, statements: tuple[Stmt, ...]) -> None:
        self._begin_scope()
        try:
            for stmt in statements:
                self._resolve_stmt(stmt)
        finally:
            self._end_scope()

    def _resolve_function(self, func: FuncDecl) -> None:
        prev_in_function = self._in_function
        prev_loop_depth = self._loop_depth
        self._in_function = True
        # Reset loop depth inside nested functions so หยุด/ข้าม cannot escape across a function boundary (E252).
        self._loop_depth = 0
        self._begin_scope()
        try:
            for param_name, param_span in zip(func.params, func.param_spans):
                self._declare(
                    param_name,
                    param_span,
                    is_param=True,
                    fn_name=func.name,
                )
                self._define(param_name)
            for stmt in func.body:
                self._resolve_stmt(stmt)
        finally:
            self._end_scope()
            self._in_function = prev_in_function
            self._loop_depth = prev_loop_depth

    # ------------------------------------------------------------------
    # Statement & Expression Visitors
    # ------------------------------------------------------------------

    def _resolve_stmt(self, stmt: Stmt) -> None:
        match stmt:
            case ImportStmt(span=span):
                if len(self._scopes) > 0:
                    self.errors.append(
                        make_e255(
                            span=span,
                            kw="นำเข้า",
                            internal_ctx={"rule": "import_outside_top_level"},
                        )
                    )

            case FromImportStmt(items=items, span=span):
                if len(self._scopes) > 0:
                    self.errors.append(
                        make_e255(
                            span=span,
                            kw="จาก ... นำเข้า",
                            internal_ctx={"rule": "from_import_outside_top_level"},
                        )
                    )
                seen_names: dict[str, SourceSpan] = {}
                for item in items:
                    bound_tok = item.alias if item.alias is not None else item.name
                    bound_name = bound_tok.lexeme
                    if bound_name in seen_names:
                        self.errors.append(
                            make_e254(
                                name=bound_name,
                                span=bound_tok.span,
                                secondary_span=seen_names[bound_name],
                                message_override=(
                                    f'ชื่อ "{bound_name}" ซ้ำกันภายในคำสั่ง "จาก ... นำเข้า" เดียวกัน'
                                ),
                                hint_override=(
                                    'ลบชื่อที่ซ้ำกันออก หรือตั้งชื่อแฝงใหม่ด้วยคำว่า "เป็น" ไม่ให้ซ้ำกัน'
                                ),
                                internal_ctx={
                                    "rule": "duplicate_from_import_name",
                                    "name": bound_name,
                                },
                            )
                        )
                    else:
                        seen_names[bound_name] = bound_tok.span

            case LetStmt(name=name, name_span=name_span, value=value_expr):
                self._declare(name, name_span)
                self._resolve_expr(value_expr)
                self._define(name)

            case AssignStmt(name=name, value=value_expr):
                self._resolve_expr(value_expr)
                self._resolve_local(stmt, name)

            case IndexAssignStmt(target=target_expr, index=index_expr, value=value_expr):
                # Do NOT call _resolve_local on IndexAssignStmt itself:
                # inner IdentifierExpr inside target receives its own hop distance.
                self._resolve_expr(target_expr)
                self._resolve_expr(index_expr)
                self._resolve_expr(value_expr)

            case IfStmt(
                condition=cond_expr,
                then_body=then_body,
                elif_branches=elif_branches,
                else_body=else_body,
            ):
                self._resolve_expr(cond_expr)
                self._resolve_block(then_body)
                for branch in elif_branches:
                    self._resolve_expr(branch.condition)
                    self._resolve_block(branch.body)
                if else_body is not None:
                    self._resolve_block(else_body)

            case WhileStmt(condition=cond_expr, body=body):
                self._resolve_expr(cond_expr)
                self._loop_depth += 1
                try:
                    self._resolve_block(body)
                finally:
                    self._loop_depth -= 1

            case ForStmt(
                var_name=var_name,
                var_span=var_span,
                start=start_expr,
                end=end_expr,
                body=body,
            ):
                # Match Evaluator's 2-frame ForStmt layout: loop_env -> body_env.
                self._resolve_expr(start_expr)
                self._resolve_expr(end_expr)
                self._begin_scope()
                self._declare(var_name, var_span)
                self._define(var_name)
                self._loop_depth += 1
                try:
                    self._resolve_block(body)
                finally:
                    self._loop_depth -= 1
                    self._end_scope()

            case FuncDecl(name=name, name_span=name_span):
                # Declare and define before resolving body to support local recursion (T30).
                self._declare(name, name_span)
                self._define(name)
                self._resolve_function(stmt)

            case ReturnStmt(value=value_expr, keyword_span=keyword_span):
                if not self._in_function:
                    self.errors.append(
                        make_e251(
                            span=keyword_span,
                            internal_ctx={"rule": "return_outside_function"},
                        )
                    )
                if value_expr is not None:
                    self._resolve_expr(value_expr)

            case BreakStmt(span=span):
                if self._loop_depth == 0:
                    self.errors.append(
                        make_e252(
                            kw="หยุด",
                            span=span,
                            internal_ctx={"rule": "break_outside_loop"},
                        )
                    )

            case ContinueStmt(span=span):
                if self._loop_depth == 0:
                    self.errors.append(
                        make_e252(
                            kw="ข้าม",
                            span=span,
                            internal_ctx={"rule": "continue_outside_loop"},
                        )
                    )

            case ExprStmt(expr=expr):
                self._resolve_expr(expr)

            case _:  # pragma: no cover
                raise AssertionError(f"Unhandled statement node in Resolver: {type(stmt)!r}")

    def _resolve_expr(self, expr: Expr) -> None:
        match expr:
            case LiteralExpr():
                return

            case IdentifierExpr(name=name, span=span):
                if self._scopes and self._scopes[-1].get(name) is False:
                    self.errors.append(
                        make_e253(
                            name=name,
                            span=span,
                            secondary_span=self._scope_spans[-1].get(name),
                            internal_ctx={"rule": "read_in_own_initializer", "name": name},
                        )
                    )
                self._resolve_local(expr, name)

            case GroupingExpr(expr=inner):
                self._resolve_expr(inner)

            case ListLiteralExpr(elements=elements):
                for elem in elements:
                    self._resolve_expr(elem)

            case DictLiteralExpr(pairs=pairs):
                for key_expr, val_expr in pairs:
                    self._resolve_expr(key_expr)
                    self._resolve_expr(val_expr)

            case UnaryExpr(operand=operand):
                self._resolve_expr(operand)

            case BinaryExpr(left=left, right=right):
                self._resolve_expr(left)
                self._resolve_expr(right)

            case LogicalExpr(left=left, right=right):
                self._resolve_expr(left)
                self._resolve_expr(right)

            case CallExpr(callee=callee, args=args):
                self._resolve_expr(callee)
                for arg in args:
                    self._resolve_expr(arg)

            case IndexExpr(target=target, index=index):
                self._resolve_expr(target)
                self._resolve_expr(index)

            case GetAttrExpr(obj=obj):
                # Resolve only the receiver expression; member names are looked up on module at runtime.
                self._resolve_expr(obj)

            case _:  # pragma: no cover
                raise AssertionError(f"Unhandled expression node in Resolver: {type(expr)!r}")


def resolve_collecting(program: Program) -> tuple[dict[ASTNode, int], list[ResolveError]]:
    """Run the Static Lexical Resolver and return ``(locals_map, errors)``."""
    return Resolver().resolve_collecting(program)


def resolve(program: Program) -> dict[ASTNode, int]:
    """Run the Static Lexical Resolver and raise ``ResolveError`` on static faults."""
    return Resolver().resolve(program)
