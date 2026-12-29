"""Tree-Walking Evaluator for ThaiCode v1.0 (Spec Sections 4 & 5).

Executes AST nodes via Python ``match``/``case`` using lexical hop distances
computed by the Static Lexical Resolver, supports modules (``นำเข้า``,
``จาก ... นำเข้า``, ``.``) with strict Namespace Isolation via ``ModuleRegistry``,
per-iteration ``ForStmt`` binding, Tier 1 Fuel/Resource Guards, mutable list
indexing and ``ThaiDict``, and translates all runtime/import faults into Thai
``LangRuntimeError`` (``E301–E307``) and ``LangImportError`` (``E401–E407``)
with exit code ``65`` (CLI Contract v1.0).
"""

from __future__ import annotations

import math
import sys
import time
from pathlib import Path
from typing import Any, TextIO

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
from thaicode.builtins import BuiltinRegistry, create_default_builtins
from thaicode.diagnostics import (
    ExecutionTimeoutError,
    LangError,
    make_e302,
    make_e303,
    make_e304,
    make_e305,
    make_e407,
    make_e5xx,
    suggest_keyword,
)
from thaicode.runtime_types import ResourceArena, ThaiBytes
from thaicode.environment import (
    BuiltinFunction,
    Environment,
    ThaiCodeModule,
    ThaiDict,
    UserFunction,
    format_value,
    is_equal,
    is_int_strict,
    is_number,
    is_truthy,
    type_name_th,
)
from thaicode.module_loader import ModuleRegistry
from thaicode.parser import parse_source
from thaicode.resolver import resolve
from thaicode.stdlib import build_stdlib_modules
from thaicode.text_width import DEFAULT_TAB_WIDTH
from thaicode.tokens import SourceSpan

MAX_CALL_DEPTH: int = 200
DEFAULT_MAX_FUEL_STEPS: int = 5_000_000
MAX_INT_BITS: int = 32_768
MAX_STRING_LENGTH: int = 1_000_000
MAX_COLLECTION_SIZE: int = 100_000
MAX_OUTPUT_CHARS: int = 1_000_000


def _normalize_number_result(val: Any, span: SourceSpan, *, rule: str) -> Any:
    """Enforce Tier A finite-float & canonical ``0.0`` (no ``-0.0`` / ``inf`` / ``NaN``)."""
    if isinstance(val, float):
        if not math.isfinite(val):
            raise make_e302(
                span=span,
                message_override="ผลลัพธ์การคำนวณเกินขอบเขตตัวเลขจำกัด (Infinity หรือ NaN)",
                hint_override="ตรวจสอบค่าตัวเลขไม่ให้ล้นช่วงทศนิยม IEEE 754",
                internal_ctx={"rule": rule},
            )
        if val == 0.0:
            return 0.0
    return val


class _ControlSignal(Exception):
    """Base class for non-error control-flow unwinding (strictly separate from LangError)."""

    __slots__ = ()


class ReturnSignal(_ControlSignal):
    """Unwinds the call stack to return ``value`` from a ``UserFunction``."""

    __slots__ = ("value", "span")

    def __init__(self, value: Any, span: SourceSpan) -> None:
        super().__init__()
        self.value: Any = value
        self.span: SourceSpan = span


class BreakSignal(_ControlSignal):
    """Exits the innermost ``ขณะที่`` or ``สำหรับ`` loop."""

    __slots__ = ("span",)

    def __init__(self, span: SourceSpan) -> None:
        super().__init__()
        self.span: SourceSpan = span


class ContinueSignal(_ControlSignal):
    """Advances to the next iteration of the innermost ``ขณะที่`` or ``สำหรับ`` loop."""

    __slots__ = ("span",)

    def __init__(self, span: SourceSpan) -> None:
        super().__init__()
        self.span: SourceSpan = span


class Evaluator:
    """Tree-Walking Interpreter for ThaiCode v0.3."""

    def __init__(
        self,
        *,
        output: TextIO | None = None,
        is_repl: bool = False,
        max_call_depth: int = MAX_CALL_DEPTH,
        max_fuel_steps: int | None = DEFAULT_MAX_FUEL_STEPS,
        max_int_bits: int = MAX_INT_BITS,
        max_string_length: int = MAX_STRING_LENGTH,
        max_collection_size: int = MAX_COLLECTION_SIZE,
        max_output_chars: int = MAX_OUTPUT_CHARS,
        builtins_registry: BuiltinRegistry | None = None,
        project_root: Path | str | None = None,
        module_registry: ModuleRegistry | None = None,
        current_file: Path | str | None = None,
        tab_width: int = DEFAULT_TAB_WIDTH,
        deadline: float | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self.output: TextIO = output if output is not None else sys.stdout
        self.is_repl: bool = is_repl
        self.max_call_depth: int = max(1, max_call_depth)
        self.max_fuel_steps: int | None = (
            max(1, max_fuel_steps) if max_fuel_steps is not None else None
        )
        self.max_int_bits: int = max(64, max_int_bits)
        self.max_string_length: int = max(1, max_string_length)
        self.max_collection_size: int = max(1, max_collection_size)
        self.max_output_chars: int = max(1, max_output_chars)
        self.tab_width: int = tab_width
        self.deadline: float | None = deadline
        self.timeout_seconds: float | None = timeout_seconds
        self.arena: ResourceArena = ResourceArena()

        self.builtins: BuiltinRegistry = (
            builtins_registry
            if builtins_registry is not None
            else create_default_builtins(
                output=self.output,
                max_collection_size=self.max_collection_size,
                max_output_chars=self.max_output_chars,
            )
        )
        # Separate builtins_env so every child ModuleEnvironment shares only built-ins (Spec 5.1).
        self.builtins_env: Environment = Environment(
            enclosing=None,
            allow_redefine=False,
        )
        self.builtins.install_into(self.builtins_env)

        self.global_env: Environment = Environment(
            enclosing=self.builtins_env,
            allow_redefine=is_repl,
        )

        self._module_env: Environment = self.global_env
        self._env: Environment = self.global_env
        self._call_depth: int = 0
        self._fuel_used: int = 0
        self._locals: dict[ASTNode, int] = {}

        self.current_file: Path | None = (
            Path(current_file) if current_file is not None else None
        )
        if module_registry is not None:
            self.module_registry: ModuleRegistry = module_registry
        else:
            effective_root = (
                Path(project_root)
                if project_root is not None
                else (
                    self.current_file.parent
                    if self.current_file is not None
                    else Path.cwd()
                )
            )
            self.module_registry = ModuleRegistry(
                project_root=effective_root,
                builtin_modules=build_stdlib_modules(
                    effective_root,
                    arena=self.arena,
                    invoke_fn=self.invoke_callable,
                ),
            )

    def invoke_callable(self, callee: Any, args: list[Any], span: SourceSpan) -> Any:
        """Public wrapper for invoking ThaiCode callables from stdlib brackets/handlers."""
        return self._call_function(callee, args, span)

    def evaluate(
        self,
        program: Program,
        *,
        locals_map: dict[ASTNode, int] | None = None,
        current_file: Path | str | None = None,
    ) -> Any:
        """Execute all statements in ``program`` using resolved lexical distances."""
        resolved = locals_map if locals_map is not None else resolve(program)
        if resolved:
            self._locals.update(resolved)

        prev_file = self.current_file
        if current_file is not None:
            self.current_file = Path(current_file)

        last_value: Any = None
        self._fuel_used = 0
        try:
            with self.module_registry.track_entry_file(self.current_file):
                for stmt in program.statements:
                    last_value = self._exec_stmt(stmt)
        except ReturnSignal as ret:
            raise make_e302(
                span=ret.span,
                message_override='ไม่สามารถใช้คำสั่ง "คืนค่า" นอกฟังก์ชันได้',
                hint_override='ใช้คำสั่ง "คืนค่า" ภายในบล็อก "นิยาม ... จบ" เท่านั้น',
                internal_ctx={"rule": "return_outside_function"},
            ) from None
        except BreakSignal as brk:
            raise make_e302(
                span=brk.span,
                message_override='ไม่สามารถใช้คำสั่ง "หยุด" นอกลูปได้',
                hint_override='ใช้คำสั่ง "หยุด" ภายในลูป "ขณะที่" หรือ "สำหรับ" เท่านั้น',
                internal_ctx={"rule": "break_outside_loop"},
            ) from None
        except ContinueSignal as cont:
            raise make_e302(
                span=cont.span,
                message_override='ไม่สามารถใช้คำสั่ง "ข้าม" นอกลูปได้',
                hint_override='ใช้คำสั่ง "ข้าม" ภายในลูป "ขณะที่" หรือ "สำหรับ" เท่านั้น',
                internal_ctx={"rule": "continue_outside_loop"},
            ) from None
        finally:
            self.arena.close_all()
            self.current_file = prev_file
        return last_value

    def _execute_child_module(
        self,
        source: str,
        canonical_path: Path,
        display_name: str,
    ) -> dict[str, Any]:
        """Parse, resolve, and execute a child ``.thc`` module in an isolated ``ModuleEnvironment``."""
        try:
            child_program = parse_source(
                source,
                filename=display_name,
                tab_width=self.tab_width,
            )
            child_locals = resolve(child_program)
        except LangError as err:
            err.attach_source(source, display_name)
            raise

        self._locals.update(child_locals)

        # Strict Namespace Isolation (Spec 5.1): enclosing points ONLY to builtins_env.
        child_env = Environment(enclosing=self.builtins_env, allow_redefine=False)
        prev_env = self._env
        prev_module_env = self._module_env
        prev_file = self.current_file
        prev_source = getattr(self, "_current_source_text", None)
        prev_filename = getattr(self, "_current_source_filename", None)
        self._env = child_env
        self._module_env = child_env
        self.current_file = canonical_path
        self._current_source_text: str | None = source
        self._current_source_filename: str | None = display_name
        try:
            for stmt in child_program.statements:
                self._exec_stmt(stmt)
        except LangError as err:
            err.attach_source(source, display_name)
            raise
        finally:
            self._env = prev_env
            self._module_env = prev_module_env
            self.current_file = prev_file
            self._current_source_text = prev_source
            self._current_source_filename = prev_filename

        return child_env.values

    # ------------------------------------------------------------------
    # Statement Execution
    # ------------------------------------------------------------------

    def _exec_block(self, statements: tuple[Stmt, ...], env: Environment) -> None:
        previous = self._env
        self._env = env
        try:
            for stmt in statements:
                self._exec_stmt(stmt)
        finally:
            self._env = previous

    def _check_deadline(self) -> None:
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise ExecutionTimeoutError(
                self.timeout_seconds if self.timeout_seconds is not None else 0.0
            )

    def _consume_fuel(self, span: SourceSpan) -> None:
        self._check_deadline()
        self._fuel_used += 1
        if self.max_fuel_steps is not None and self._fuel_used > self.max_fuel_steps:
            raise make_e302(
                span=span,
                message_override=(
                    f"จำนวนขั้นตอนการทำงานเกินขีดจำกัดสูงสุด ({self.max_fuel_steps:,} ขั้นตอน)"
                ),
                hint_override="ตรวจสอบว่าโค้ดมีลูปทำงานซ้ำมากเกินไปหรือวนไม่รู้จบหรือไม่",
                internal_ctx={
                    "rule": "max_fuel_steps_exceeded",
                    "limit": self.max_fuel_steps,
                },
            )

    def _exec_stmt(self, stmt: Stmt) -> Any:
        self._consume_fuel(stmt.span)
        match stmt:
            case ImportStmt(path_token=path_token, alias_token=alias_token):
                specifier = str(path_token.literal)
                module = self.module_registry.load_module(
                    specifier,
                    caller_file=self.current_file,
                    span=path_token.span,
                    execute_module=self._execute_child_module,
                )
                alias_name = alias_token.lexeme
                if not self._env.allow_redefine and alias_name in self._env.values:
                    raise make_e407(
                        name=alias_name,
                        reason_th=f'ชื่อ "{alias_name}" ถูกใช้งานอยู่แล้วในขอบเขตปัจจุบัน',
                        span=alias_token.span,
                        internal_ctx={"rule": "import_alias_collision", "name": alias_name},
                    )
                self._env.values[alias_name] = module
                return None

            case FromImportStmt(path_token=path_token, items=items):
                specifier = str(path_token.literal)
                module = self.module_registry.load_module(
                    specifier,
                    caller_file=self.current_file,
                    span=path_token.span,
                    execute_module=self._execute_child_module,
                )
                # Atomic validation pass before binding any symbol (Spec 5.1)
                bindings: list[tuple[str, Any]] = []
                for item in items:
                    member_name = item.name.lexeme
                    bound_tok = item.alias if item.alias is not None else item.name
                    bound_name = bound_tok.lexeme

                    if member_name.startswith("_"):
                        raise make_e407(
                            name=member_name,
                            reason_th=(
                                f'เป็นสมาชิกส่วนตัวของโมดูล "{module.name}" (ขึ้นต้นด้วย _)'
                            ),
                            span=item.name.span,
                            internal_ctx={
                                "rule": "from_import_private_member",
                                "module": module.name,
                                "member": member_name,
                            },
                        )

                    if member_name not in module.exports:
                        suggestion = suggest_keyword(member_name, module.exports.keys())
                        hint = (
                            f'คุณหมายถึง "{suggestion}" ในโมดูล "{module.name}" หรือไม่?'
                            if suggestion is not None
                            else f'ตรวจสอบชื่อสมาชิกสาธารณะในโมดูล "{module.name}"'
                        )
                        raise make_e407(
                            name=member_name,
                            reason_th=f'ไม่พบสมาชิกสาธารณะชื่อ "{member_name}" ในโมดูล "{module.name}"',
                            span=item.name.span,
                            hint_override=hint,
                            internal_ctx={
                                "rule": "from_import_missing_member",
                                "module": module.name,
                                "member": member_name,
                            },
                        )

                    if not self._env.allow_redefine and bound_name in self._env.values:
                        raise make_e407(
                            name=bound_name,
                            reason_th=f'ชื่อ "{bound_name}" ถูกใช้งานอยู่แล้วในขอบเขตปัจจุบัน',
                            span=bound_tok.span,
                            internal_ctx={
                                "rule": "from_import_name_collision",
                                "name": bound_name,
                            },
                        )

                    bindings.append((bound_name, module.exports[member_name]))

                for bound_name, val in bindings:
                    self._env.values[bound_name] = val
                return None

            case LetStmt(name=name, name_span=name_span, value=value_expr):
                value = self._eval_expr(value_expr)
                self._env.define(name, value, span=name_span)
                return None

            case AssignStmt(name=name, name_span=name_span, value=value_expr):
                value = self._eval_expr(value_expr)
                distance = self._locals.get(stmt)
                if distance is not None:
                    self._env.assign_at(distance, name, value, span=name_span)
                else:
                    self._module_env.assign(name, value, span=name_span)
                return None

            case IndexAssignStmt(
                target=target_expr,
                index=index_expr,
                value=value_expr,
                bracket_span=bracket_span,
                span=span,
            ):
                # Strict left-to-right evaluation order (Spec Section 5.1):
                # target -> index -> value -> validate & mutate
                target = self._eval_expr(target_expr)
                idx = self._eval_expr(index_expr)
                val = self._eval_expr(value_expr)
                self._exec_index_assign(
                    target,
                    idx,
                    val,
                    span=span,
                    bracket_span=bracket_span,
                    index_span=index_expr.span,
                )
                return None

            case IfStmt(
                condition=cond_expr,
                then_body=then_body,
                elif_branches=elif_branches,
                else_body=else_body,
            ):
                if is_truthy(self._eval_expr(cond_expr)):
                    self._exec_block(then_body, Environment(enclosing=self._env))
                    return None
                for branch in elif_branches:
                    if is_truthy(self._eval_expr(branch.condition)):
                        self._exec_block(branch.body, Environment(enclosing=self._env))
                        return None
                if else_body is not None:
                    self._exec_block(else_body, Environment(enclosing=self._env))
                return None

            case WhileStmt(condition=cond_expr, body=body):
                while is_truthy(self._eval_expr(cond_expr)):
                    self._consume_fuel(stmt.span)
                    try:
                        self._exec_block(body, Environment(enclosing=self._env))
                    except BreakSignal:
                        break
                    except ContinueSignal:
                        continue
                return None

            case ForStmt(
                var_name=var_name,
                start=start_expr,
                end=end_expr,
                body=body,
            ):
                start_val = self._eval_expr(start_expr)
                if not is_int_strict(start_val):
                    raise make_e302(
                        span=start_expr.span,
                        message_override=(
                            f'ค่าเริ่มต้นของลูป "สำหรับ" ต้องเป็นจำนวนเต็ม '
                            f'แต่ได้รับชนิด "{type_name_th(start_val)}" ({format_value(start_val)})'
                        ),
                        hint_override="ใช้จำนวนเต็มเป็นค่าเริ่มต้นในคำสั่ง สำหรับ ตัวแปร = เริ่ม ถึง จบ",
                        internal_ctx={"rule": "for_start_not_int"},
                    )
                end_val = self._eval_expr(end_expr)
                if not is_int_strict(end_val):
                    raise make_e302(
                        span=end_expr.span,
                        message_override=(
                            f'ค่าสิ้นสุดของลูป "สำหรับ" ต้องเป็นจำนวนเต็ม '
                            f'แต่ได้รับชนิด "{type_name_th(end_val)}" ({format_value(end_val)})'
                        ),
                        hint_override="ใช้จำนวนเต็มเป็นค่าสิ้นสุดในคำสั่ง สำหรับ ตัวแปร = เริ่ม ถึง จบ",
                        internal_ctx={"rule": "for_end_not_int"},
                    )

                # Per-iteration binding (v1.0.0 Spec Tier A): allocate a fresh loop_env per
                # iteration while keeping the exact 2-Frame nesting (self._env <- loop_env <- body_env).
                current = start_val
                while current <= end_val:
                    self._consume_fuel(stmt.span)
                    loop_env = Environment(enclosing=self._env)
                    loop_env.values[var_name] = current
                    try:
                        self._exec_block(body, Environment(enclosing=loop_env))
                    except BreakSignal:
                        break
                    except ContinueSignal:
                        current += 1
                        continue
                    current += 1
                return None

            case FuncDecl(
                name=name,
                name_span=name_span,
                params=params,
                param_spans=param_spans,
                body=body,
                keyword_span=keyword_span,
            ):
                seen_params: set[str] = set()
                for param_name, param_span in zip(params, param_spans):
                    if param_name in seen_params:
                        raise make_e302(
                            span=param_span,
                            message_override=(
                                f'พารามิเตอร์ "{param_name}" ซ้ำกันในนิยามฟังก์ชัน "{name}"'
                            ),
                            hint_override="ตั้งชื่อพารามิเตอร์แต่ละตัวของฟังก์ชันไม่ให้ซ้ำกัน",
                            internal_ctx={
                                "rule": "duplicate_func_param",
                                "fn": name,
                                "param": param_name,
                            },
                        )
                    seen_params.add(param_name)

                fn = UserFunction(
                    name=name,
                    params=params,
                    body=body,
                    defining_env=self._env,
                    decl_span=keyword_span,
                    module_env=self._module_env,
                    decl_source=getattr(self, "_current_source_text", None),
                    decl_filename=getattr(self, "_current_source_filename", None),
                )
                self._env.define(name, fn, span=name_span)
                return None

            case ReturnStmt(value=value_expr, keyword_span=keyword_span):
                val = self._eval_expr(value_expr) if value_expr is not None else None
                raise ReturnSignal(val, keyword_span)

            case BreakStmt(span=span):
                raise BreakSignal(span)

            case ContinueStmt(span=span):
                raise ContinueSignal(span)

            case ExprStmt(expr=expr):
                return self._eval_expr(expr)

            case _:  # pragma: no cover
                raise AssertionError(f"Unhandled statement node: {type(stmt)!r}")

    # ------------------------------------------------------------------
    # Expression Evaluation
    # ------------------------------------------------------------------

    def _eval_expr(self, expr: Expr) -> Any:
        match expr:
            case LiteralExpr(value=value):
                return value

            case IdentifierExpr(name=name, span=span):
                distance = self._locals.get(expr)
                if distance is not None:
                    return self._env.get_at(distance, name, span=span)
                return self._module_env.get(name, span=span)

            case GroupingExpr(expr=inner):
                return self._eval_expr(inner)

            case ListLiteralExpr(elements=elements):
                return [self._eval_expr(elem) for elem in elements]

            case DictLiteralExpr(pairs=pairs):
                # Strict left-to-right key-before-value evaluation (Spec Section 5.1)
                result = ThaiDict()
                for key_expr, val_expr in pairs:
                    key_val = self._eval_expr(key_expr)
                    val = self._eval_expr(val_expr)
                    result.set_item(key_val, val, span=key_expr.span)
                return result

            case UnaryExpr(op=op, op_span=op_span, operand=operand):
                val = self._eval_expr(operand)
                if op == "ไม่":
                    return not is_truthy(val)
                if op == "-":
                    if not is_number(val):
                        raise make_e302(
                            span=op_span,
                            message_override=(
                                f'ไม่สามารถใช้เครื่องหมาย "-" หน้าค่าชนิด "{type_name_th(val)}" ได้'
                            ),
                            hint_override='เครื่องหมายลบเอกภาค "-" ใช้ได้เฉพาะกับค่าชนิด "ตัวเลข" เท่านั้น',
                            internal_ctx={
                                "rule": "unary_minus_type",
                                "type": type_name_th(val),
                            },
                        )
                    return _normalize_number_result(-val, op_span, rule="unary_minus_non_finite")
                if op == "+":
                    if not is_number(val):
                        raise make_e302(
                            span=op_span,
                            message_override=(
                                f'ไม่สามารถใช้เครื่องหมาย "+" หน้าค่าชนิด "{type_name_th(val)}" ได้'
                            ),
                            hint_override='เครื่องหมายบวกเอกภาค "+" ใช้ได้เฉพาะกับค่าชนิด "ตัวเลข" เท่านั้น',
                            internal_ctx={
                                "rule": "unary_plus_type",
                                "type": type_name_th(val),
                            },
                        )
                    return _normalize_number_result(+val, op_span, rule="unary_plus_non_finite")
                raise AssertionError(f"Unhandled unary operator: {op!r}")  # pragma: no cover

            case LogicalExpr(left=left_expr, op=op, right=right_expr):
                left_val = self._eval_expr(left_expr)
                if op == "หรือ":
                    if is_truthy(left_val):
                        return left_val
                    return self._eval_expr(right_expr)
                if op == "และ":
                    if not is_truthy(left_val):
                        return left_val
                    return self._eval_expr(right_expr)
                raise AssertionError(f"Unhandled logical operator: {op!r}")  # pragma: no cover

            case BinaryExpr(left=left_expr, op=op, op_span=op_span, right=right_expr):
                left_val = self._eval_expr(left_expr)
                right_val = self._eval_expr(right_expr)
                return self._eval_binary(op, left_val, right_val, op_span)

            case CallExpr(callee=callee_expr, args=arg_exprs, span=call_span):
                callee = self._eval_expr(callee_expr)
                args = [self._eval_expr(arg) for arg in arg_exprs]
                return self._call_function(callee, args, call_span)

            case IndexExpr(target=target_expr, index=index_expr, span=span):
                target = self._eval_expr(target_expr)
                idx = self._eval_expr(index_expr)
                return self._eval_index(target, idx, span, index_expr.span)

            case GetAttrExpr(obj=obj_expr, name_token=name_token, dot_span=dot_span):
                obj = self._eval_expr(obj_expr)
                if not isinstance(obj, ThaiCodeModule):
                    raise make_e302(
                        span=dot_span,
                        message_override=(
                            f'ไม่สามารถใช้ "." เข้าถึงสมาชิกบนค่าชนิด "{type_name_th(obj)}" ได้'
                        ),
                        hint_override='ตัวดำเนินการ "." ใช้ได้เฉพาะกับค่าชนิด "โมดูล" เท่านั้น',
                        internal_ctx={
                            "rule": "getattr_not_module",
                            "type": type_name_th(obj),
                        },
                    )
                member_name = name_token.lexeme
                if member_name.startswith("_"):
                    raise make_e407(
                        name=member_name,
                        reason_th=(
                            f'เป็นสมาชิกส่วนตัวของโมดูล "{obj.name}" (ขึ้นต้นด้วย _)'
                        ),
                        span=name_token.span,
                        internal_ctx={
                            "rule": "getattr_private_member",
                            "module": obj.name,
                            "member": member_name,
                        },
                    )
                if member_name not in obj.exports:
                    suggestion = suggest_keyword(member_name, obj.exports.keys())
                    hint = (
                        f'คุณหมายถึง "{suggestion}" ในโมดูล "{obj.name}" หรือไม่?'
                        if suggestion is not None
                        else f'ตรวจสอบชื่อสมาชิกสาธารณะในโมดูล "{obj.name}"'
                    )
                    raise make_e407(
                        name=member_name,
                        reason_th=f'ไม่พบสมาชิกสาธารณะชื่อ "{member_name}" ในโมดูล "{obj.name}"',
                        span=name_token.span,
                        hint_override=hint,
                        internal_ctx={
                            "rule": "getattr_missing_member",
                            "module": obj.name,
                            "member": member_name,
                        },
                    )
                return obj.exports[member_name]

            case _:  # pragma: no cover
                raise AssertionError(f"Unhandled expression node: {type(expr)!r}")

    def _eval_binary(
        self,
        op: str,
        left: Any,
        right: Any,
        op_span: SourceSpan,
    ) -> Any:
        if op == "==":
            return is_equal(left, right)
        if op == "!=":
            return not is_equal(left, right)

        if op == "+":
            if is_number(left) and is_number(right):
                try:
                    res = left + right
                except OverflowError:
                    raise make_e302(
                        span=op_span,
                        message_override="ผลลัพธ์การบวกมีค่าเกินขอบเขตตัวเลขจำกัด (Overflow)",
                        hint_override="ลดขนาดตัวเลขก่อนคำนวณร่วมกับทศนิยม",
                        internal_ctx={"rule": "add_overflow"},
                    ) from None
                if isinstance(res, int) and not isinstance(res, bool) and res.bit_length() > self.max_int_bits:
                    raise make_e302(
                        span=op_span,
                        message_override=f"ผลลัพธ์จำนวนเต็มมีขนาดเกินขีดจำกัดสูงสุด ({self.max_int_bits:,} บิต)",
                        hint_override="ลดขนาดตัวเลขก่อนคำนวณ",
                        internal_ctx={"rule": "int_bit_limit", "op": "+"},
                    )
                return _normalize_number_result(res, op_span, rule="add_non_finite")
            if isinstance(left, str) and isinstance(right, str):
                if len(left) + len(right) > self.max_string_length:
                    raise make_e302(
                        span=op_span,
                        message_override=(
                            f"ความยาวข้อความหลังต่อรวมกันเกินขีดจำกัดสูงสุด ({self.max_string_length:,} ตัวอักษร)"
                        ),
                        hint_override="ลดขนาดข้อความหรือหลีกเลี่ยงการต่อข้อความขยายขนาดไม่จำกัดในลูป",
                        internal_ctx={
                            "rule": "max_string_length",
                            "limit": self.max_string_length,
                        },
                    )
                return left + right
            raise make_e302(
                op=op,
                left_type=type_name_th(left),
                right_type=type_name_th(right),
                span=op_span,
                internal_ctx={"rule": "binary_add_type"},
            )

        if op in ("-", "*", "/", "%", "**"):
            if not (is_number(left) and is_number(right)):
                raise make_e302(
                    op=op,
                    left_type=type_name_th(left),
                    right_type=type_name_th(right),
                    span=op_span,
                    internal_ctx={"rule": "binary_arith_type", "op": op},
                )
            if op == "-":
                try:
                    res = left - right
                except OverflowError:
                    raise make_e302(
                        span=op_span,
                        message_override="ผลลัพธ์การลบมีค่าเกินขอบเขตตัวเลขจำกัด (Overflow)",
                        hint_override="ลดขนาดตัวเลขก่อนคำนวณร่วมกับทศนิยม",
                        internal_ctx={"rule": "sub_overflow"},
                    ) from None
                if isinstance(res, int) and not isinstance(res, bool) and res.bit_length() > self.max_int_bits:
                    raise make_e302(
                        span=op_span,
                        message_override=f"ผลลัพธ์จำนวนเต็มมีขนาดเกินขีดจำกัดสูงสุด ({self.max_int_bits:,} บิต)",
                        hint_override="ลดขนาดตัวเลขก่อนคำนวณ",
                        internal_ctx={"rule": "int_bit_limit", "op": "-"},
                    )
                return _normalize_number_result(res, op_span, rule="sub_non_finite")
            if op == "*":
                if (
                    is_int_strict(left)
                    and is_int_strict(right)
                    and left != 0
                    and right != 0
                    and (left.bit_length() + right.bit_length() - 2) > self.max_int_bits
                ):
                    raise make_e302(
                        span=op_span,
                        message_override=f"ผลลัพธ์การคูณจำนวนเต็มมีขนาดเกินขีดจำกัดสูงสุด ({self.max_int_bits:,} บิต)",
                        hint_override="ลดขนาดตัวเลขก่อนคูณ",
                        internal_ctx={"rule": "mul_bit_limit"},
                    )
                try:
                    res = left * right
                except OverflowError:
                    raise make_e302(
                        span=op_span,
                        message_override="ผลลัพธ์การคูณมีค่าเกินขอบเขตตัวเลขจำกัด (Overflow)",
                        hint_override="ลดขนาดตัวเลขก่อนคำนวณร่วมกับทศนิยม",
                        internal_ctx={"rule": "mul_overflow"},
                    ) from None
                if isinstance(res, int) and not isinstance(res, bool) and res.bit_length() > self.max_int_bits:
                    raise make_e302(
                        span=op_span,
                        message_override=f"ผลลัพธ์การคูณจำนวนเต็มมีขนาดเกินขีดจำกัดสูงสุด ({self.max_int_bits:,} บิต)",
                        hint_override="ลดขนาดตัวเลขก่อนคูณ",
                        internal_ctx={"rule": "mul_bit_limit"},
                    )
                return _normalize_number_result(res, op_span, rule="mul_non_finite")
            if op == "/":
                if right == 0:
                    raise make_e303(
                        span=op_span,
                        internal_ctx={"rule": "division_by_zero"},
                    )
                try:
                    res = left / right
                except OverflowError:
                    raise make_e302(
                        span=op_span,
                        message_override="ผลลัพธ์การหารมีค่าเกินขอบเขตตัวเลขจำกัด (Infinity)",
                        hint_override="ลดขนาดของตัวตั้งหรือเพิ่มขนาดของตัวหาร",
                        internal_ctx={"rule": "div_overflow"},
                    ) from None
                return _normalize_number_result(res, op_span, rule="div_non_finite")
            if op == "%":
                if right == 0:
                    raise make_e303(
                        span=op_span,
                        message_override="ไม่สามารถหารเอาเศษด้วยศูนย์ (0) ได้",
                        internal_ctx={"rule": "modulo_by_zero"},
                    )
                try:
                    res = left % right
                except OverflowError:
                    raise make_e302(
                        span=op_span,
                        message_override="ผลลัพธ์การหารเอาเศษมีค่าเกินขอบเขตตัวเลขจำกัด",
                        hint_override="ลดขนาดของตัวเลขก่อนคำนวณ",
                        internal_ctx={"rule": "mod_overflow"},
                    ) from None
                return _normalize_number_result(res, op_span, rule="mod_non_finite")
            # op == "**" — Pre-flight bit-length guard BEFORE C-level pow() (v1.0.0 W1)
            if is_int_strict(left) and is_int_strict(right) and right > 0:
                abs_left = abs(left)
                if abs_left >= 2:
                    if right > self.max_int_bits or (abs_left.bit_length() - 1) * right > self.max_int_bits:
                        raise make_e302(
                            span=op_span,
                            message_override=(
                                f"ผลลัพธ์การยกกำลังมีขนาดเกินขีดจำกัดสูงสุด ({self.max_int_bits:,} บิต)"
                            ),
                            hint_override="ลดขนาดของฐานหรือเลขชี้กำลังก่อนคำนวณ",
                            internal_ctx={"rule": "power_bit_limit"},
                        )
            try:
                result = left ** right
            except ZeroDivisionError:
                raise make_e303(
                    span=op_span,
                    message_override="ไม่สามารถยกกำลัง 0 ด้วยเลขชี้กำลังติดลบ (หารด้วยศูนย์) ได้",
                    internal_ctx={"rule": "zero_negative_power"},
                ) from None
            except (OverflowError, ValueError):
                raise make_e302(
                    span=op_span,
                    message_override="ผลลัพธ์การยกกำลังมีค่าเกินขอบเขตที่รองรับ",
                    hint_override="ลดขนาดของฐานหรือเลขชี้กำลังก่อนคำนวณ",
                    internal_ctx={"rule": "power_overflow"},
                ) from None
            if isinstance(result, complex):
                raise make_e302(
                    span=op_span,
                    message_override="ไม่สามารถยกกำลังจำนวนลบด้วยเลขชี้กำลังทศนิยมได้ (ไม่รองรับจำนวนเชิงซ้อน)",
                    hint_override="ใช้ฐานที่ไม่ติดลบหรือเลขชี้กำลังที่เป็นจำนวนเต็ม",
                    internal_ctx={"rule": "power_complex_result"},
                )
            if isinstance(result, int) and not isinstance(result, bool) and result.bit_length() > self.max_int_bits:
                raise make_e302(
                    span=op_span,
                    message_override=(
                        f"ผลลัพธ์การยกกำลังมีขนาดเกินขีดจำกัดสูงสุด ({self.max_int_bits:,} บิต)"
                    ),
                    hint_override="ลดขนาดของฐานหรือเลขชี้กำลังก่อนคำนวณ",
                    internal_ctx={"rule": "power_bit_limit"},
                )
            return _normalize_number_result(result, op_span, rule="power_non_finite")

        if op in ("<", ">", "<=", ">="):
            if (is_number(left) and is_number(right)) or (
                isinstance(left, str) and isinstance(right, str)
            ):
                if op == "<":
                    return left < right
                if op == ">":
                    return left > right
                if op == "<=":
                    return left <= right
                return left >= right
            raise make_e302(
                op=op,
                left_type=type_name_th(left),
                right_type=type_name_th(right),
                span=op_span,
                internal_ctx={"rule": "binary_order_type", "op": op},
            )

        raise AssertionError(f"Unhandled binary operator: {op!r}")  # pragma: no cover

    def _call_function(
        self,
        callee: Any,
        args: list[Any],
        call_span: SourceSpan,
    ) -> Any:
        if isinstance(callee, ThaiCodeModule) and "__call__" in callee.exports:
            callee = callee.exports["__call__"]
        if isinstance(callee, BuiltinFunction):
            actual_n = len(args)
            if callee.arity is not None:
                if actual_n != callee.arity:
                    raise make_e304(
                        fn_name=callee.name,
                        expected_n=callee.arity,
                        actual_n=actual_n,
                        span=call_span,
                        internal_ctx={"rule": "builtin_arity_mismatch", "fn": callee.name},
                    )
            else:
                min_n = callee.min_arity
                max_n = callee.max_arity
                if (min_n is not None and actual_n < min_n) or (
                    max_n is not None and actual_n > max_n
                ):
                    if min_n is not None and max_n is not None:
                        if min_n == max_n:
                            raise make_e304(
                                fn_name=callee.name,
                                expected_n=min_n,
                                actual_n=actual_n,
                                span=call_span,
                                internal_ctx={"rule": "builtin_arity_mismatch", "fn": callee.name},
                            )
                        msg = (
                            f'ฟังก์ชัน "{callee.name}" ต้องการ {min_n} ถึง {max_n} ค่า '
                            f"แต่ได้รับ {actual_n} ค่า"
                        )
                        hint = (
                            f'ส่งค่าตั้งแต่ {min_n} ถึง {max_n} ค่าตามข้อกำหนดของฟังก์ชัน "{callee.name}"'
                        )
                        expected_ref = min_n
                    elif min_n is not None:
                        msg = (
                            f'ฟังก์ชัน "{callee.name}" ต้องการอย่างน้อย {min_n} ค่า '
                            f"แต่ได้รับ {actual_n} ค่า"
                        )
                        hint = f'ส่งค่าอย่างน้อย {min_n} ค่าตามข้อกำหนดของฟังก์ชัน "{callee.name}"'
                        expected_ref = min_n
                    else:
                        assert max_n is not None
                        msg = (
                            f'ฟังก์ชัน "{callee.name}" รับได้ไม่เกิน {max_n} ค่า '
                            f"แต่ได้รับ {actual_n} ค่า"
                        )
                        hint = f'ส่งค่าไม่เกิน {max_n} ค่าตามข้อกำหนดของฟังก์ชัน "{callee.name}"'
                        expected_ref = max_n
                    raise make_e304(
                        fn_name=callee.name,
                        expected_n=expected_ref,
                        actual_n=actual_n,
                        span=call_span,
                        message_override=msg,
                        hint_override=hint,
                        internal_ctx={
                            "rule": "builtin_arity_range_mismatch",
                            "fn": callee.name,
                            "min_arity": min_n,
                            "max_arity": max_n,
                            "actual_n": actual_n,
                        },
                    )
            return callee.fn(args, call_span)

        if isinstance(callee, UserFunction):
            expected_n = len(callee.params)
            actual_n = len(args)
            if actual_n != expected_n:
                raise make_e304(
                    fn_name=callee.name,
                    expected_n=expected_n,
                    actual_n=actual_n,
                    span=call_span,
                    secondary_span=callee.decl_span,
                    secondary_source_text=callee.decl_source,
                    secondary_filename=callee.decl_filename,
                    internal_ctx={"rule": "user_fn_arity_mismatch", "fn": callee.name},
                )

            if self._call_depth >= self.max_call_depth:
                raise make_e302(
                    span=call_span,
                    message_override=(
                        f'การเรียกฟังก์ชัน "{callee.name}" ซ้อนลึกเกินขีดจำกัดสูงสุด '
                        f"({self.max_call_depth} ชั้น)"
                    ),
                    hint_override="ตรวจสอบเงื่อนไขหยุด (Base Case) ของฟังก์ชันเวียนเกิด (Recursion)",
                    secondary_span=callee.decl_span,
                    secondary_label=f'นิยามฟังก์ชัน "{callee.name}"',
                    secondary_source_text=callee.decl_source,
                    secondary_filename=callee.decl_filename,
                    internal_ctx={"rule": "max_call_depth", "fn": callee.name},
                )

            call_env = Environment(enclosing=callee.defining_env)
            for param_name, arg_val in zip(callee.params, args):
                call_env.define(param_name, arg_val, span=callee.decl_span)

            previous_env = self._env
            previous_module_env = self._module_env
            previous_source = getattr(self, "_current_source_text", None)
            previous_filename = getattr(self, "_current_source_filename", None)
            self._env = call_env
            self._module_env = (
                callee.module_env if callee.module_env is not None else self.global_env
            )
            self._current_source_text = callee.decl_source
            self._current_source_filename = callee.decl_filename
            self._call_depth += 1
            try:
                for stmt in callee.body:
                    self._exec_stmt(stmt)
                return None
            except ReturnSignal as ret:
                return ret.value
            except BreakSignal as brk:
                raise make_e302(
                    span=brk.span,
                    message_override='ไม่สามารถใช้คำสั่ง "หยุด" นอกลูปได้',
                    hint_override='ใช้คำสั่ง "หยุด" ภายในลูป "ขณะที่" หรือ "สำหรับ" เท่านั้น',
                    internal_ctx={"rule": "break_outside_loop_in_fn"},
                ) from None
            except ContinueSignal as cont:
                raise make_e302(
                    span=cont.span,
                    message_override='ไม่สามารถใช้คำสั่ง "ข้าม" นอกลูปได้',
                    hint_override='ใช้คำสั่ง "ข้าม" ภายในลูป "ขณะที่" หรือ "สำหรับ" เท่านั้น',
                    internal_ctx={"rule": "continue_outside_loop_in_fn"},
                ) from None
            finally:
                self._call_depth -= 1
                self._env = previous_env
                self._module_env = previous_module_env
                self._current_source_text = previous_source
                self._current_source_filename = previous_filename

        raise make_e302(
            span=call_span,
            message_override=f'ไม่สามารถเรียกใช้งานค่าชนิด "{type_name_th(callee)}" แบบฟังก์ชันได้',
            hint_override="ตรวจสอบชื่อฟังก์ชันหรือชนิดของตัวแปรก่อนเรียกใช้ด้วยวงเล็บ ()",
            internal_ctx={"rule": "not_callable", "type": type_name_th(callee)},
        )

    def _eval_index(
        self,
        target: Any,
        idx: Any,
        span: SourceSpan,
        index_span: SourceSpan,
    ) -> Any:
        if isinstance(target, ThaiDict):
            return target.get_item(idx, span=index_span)
        if isinstance(target, ThaiBytes):
            if not is_int_strict(idx):
                raise make_e5xx(
                    "E512",
                    reason_th=f'ดัชนีของไบต์ต้องเป็นจำนวนเต็ม แต่ได้รับ "{type_name_th(idx)}"',
                    reason_key="byte_index_not_int",
                    span=index_span,
                )
            return target.get_byte(idx, span=index_span)
        if not isinstance(target, (str, list)):
            raise make_e302(
                span=span,
                message_override=(
                    f'ไม่สามารถเข้าถึงสมาชิกด้วย "[...]" บนค่าชนิด "{type_name_th(target)}" ได้'
                ),
                hint_override='การเข้าถึงสมาชิกด้วย "[...]" ใช้ได้เฉพาะ "รายการ", "พจนานุกรม", และ "ข้อความ"',
                internal_ctx={"rule": "index_bad_target", "type": type_name_th(target)},
            )
        if not is_int_strict(idx):
            raise make_e302(
                span=index_span,
                message_override=(
                    f'ดัชนีเข้าถึงสมาชิกต้องเป็นจำนวนเต็ม '
                    f'แต่ได้รับชนิด "{type_name_th(idx)}" ({format_value(idx, span=index_span)})'
                ),
                hint_override="ใช้จำนวนเต็มเป็นดัชนี (ห้ามใช้ตรรกะหรือทศนิยม)",
                internal_ctx={"rule": "index_not_int", "type": type_name_th(idx)},
            )
        length = len(target)
        if idx < -length or idx >= length:
            raise make_e305(
                index=idx,
                length=length,
                target_type=type_name_th(target),
                span=index_span,
                internal_ctx={"rule": "index_out_of_range", "index": idx, "len": length},
            )
        return target[idx]

    def _exec_index_assign(
        self,
        target: Any,
        idx: Any,
        val: Any,
        *,
        span: SourceSpan,
        bracket_span: SourceSpan,
        index_span: SourceSpan,
    ) -> None:
        if isinstance(target, ThaiDict):
            if not target.has_key(idx, span=index_span) and len(target) >= self.max_collection_size:
                raise make_e302(
                    span=index_span,
                    message_override=(
                        f"จำนวนคีย์ในพจนานุกรมเกินขีดจำกัดสูงสุด ({self.max_collection_size:,} รายการ)"
                    ),
                    hint_override="ลดจำนวนคีย์ที่เพิ่มเข้าพจนานุกรมในลูป",
                    internal_ctx={
                        "rule": "max_collection_size",
                        "limit": self.max_collection_size,
                    },
                )
            target.set_item(idx, val, span=index_span)
            return
        if isinstance(target, list):
            if not is_int_strict(idx):
                raise make_e302(
                    span=index_span,
                    message_override=(
                        f'ดัชนีสำหรับแก้ไขสมาชิกในรายการต้องเป็นจำนวนเต็ม '
                        f'แต่ได้รับชนิด "{type_name_th(idx)}" ({format_value(idx, span=index_span)})'
                    ),
                    hint_override="ใช้จำนวนเต็มเป็นดัชนีของรายการ (ห้ามใช้ตรรกะหรือทศนิยม)",
                    internal_ctx={"rule": "index_assign_not_int", "type": type_name_th(idx)},
                )
            length = len(target)
            if idx < -length or idx >= length:
                raise make_e305(
                    index=idx,
                    length=length,
                    target_type="รายการ",
                    span=index_span,
                    internal_ctx={"rule": "index_assign_out_of_range", "index": idx, "len": length},
                )
            target[idx] = val
            return
        if isinstance(target, ThaiBytes):
            raise make_e5xx(
                "E515",
                reason_th="ข้อมูลชนิด ไบต์ เปลี่ยนแปลงค่าไม่ได้",
                reason_key="bytes_immutable_assign",
                span=bracket_span,
            )
        if isinstance(target, str):
            raise make_e302(
                span=bracket_span,
                message_override='ไม่สามารถแก้ไขตัวอักษรใน "ข้อความ" ด้วย "[...] = ..." ได้ (ข้อความเปลี่ยนแปลงค่าไม่ได้)',
                hint_override='สร้างข้อความใหม่ด้วยการต่อข้อความ "+" หรือใช้ "รายการ" แทนหากต้องการแก้ไขสมาชิก',
                internal_ctx={"rule": "index_assign_immutable_str"},
            )
        raise make_e302(
            span=span,
            message_override=(
                f'ไม่สามารถกำหนดค่าผ่าน "[...]" ให้กับค่าชนิด "{type_name_th(target)}" ได้'
            ),
            hint_override='การกำหนดค่าผ่าน "[...]" ใช้ได้เฉพาะกับ "รายการ" และ "พจนานุกรม"',
            internal_ctx={"rule": "index_assign_bad_target", "type": type_name_th(target)},
        )


def evaluate(
    program: Program,
    *,
    locals_map: dict[ASTNode, int] | None = None,
    output: TextIO | None = None,
    is_repl: bool = False,
    max_call_depth: int = MAX_CALL_DEPTH,
    project_root: Path | str | None = None,
    module_registry: ModuleRegistry | None = None,
    current_file: Path | str | None = None,
) -> Any:
    """Evaluate a parsed ``Program`` AST in a fresh runtime environment."""
    return Evaluator(
        output=output,
        is_repl=is_repl,
        max_call_depth=max_call_depth,
        project_root=project_root,
        module_registry=module_registry,
        current_file=current_file,
    ).evaluate(program, locals_map=locals_map)


def run_source(
    source: str,
    *,
    filename: str = "<input>",
    tab_width: int = DEFAULT_TAB_WIDTH,
    output: TextIO | None = None,
    is_repl: bool = False,
    max_call_depth: int = MAX_CALL_DEPTH,
    project_root: Path | str | None = None,
    module_registry: ModuleRegistry | None = None,
    current_file: Path | str | None = None,
) -> Any:
    """Run ThaiCode source end-to-end through Lexer, Parser, Resolver, and Evaluator."""
    program = parse_source(source, filename=filename, tab_width=tab_width)
    locals_map = resolve(program)
    return evaluate(
        program,
        locals_map=locals_map,
        output=output,
        is_repl=is_repl,
        max_call_depth=max_call_depth,
        project_root=project_root,
        module_registry=module_registry,
        current_file=current_file,
    )
