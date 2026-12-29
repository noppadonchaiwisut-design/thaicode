"""Execution Runner, Exception Firewall, and Multiline REPL for ThaiCode (CLI Contract v1.0).

Implements 5-stage pipeline + Module System execution (UTF-8 -> Lexer -> Parser
-> Static Resolver -> ModuleRegistry & Evaluator), syntax-only ``check`` mode,
wall-clock ``--timeout`` enforcement, and Exception Firewall mapping all outcomes
to cross-platform exit codes (0, 64, 65, 66, 70, 71, 101, 124).
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Any, TextIO

from thaicode.ast_nodes import ExprStmt
from thaicode.capabilities import NetPermissionPolicy
from thaicode.diagnostics import (
    EXIT_INTERNAL_ERROR,
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_OS_ERROR,
    EXIT_RUNTIME_ERROR,
    EXIT_SYNTAX_ERROR,
    EXIT_TIMEOUT,
    ExecutionTimeoutError,
    LangError,
    LexicalError,
    ParseError,
    make_cli_diagnostic,
    redact_host_path,
)
from thaicode.environment import format_value
from thaicode.evaluator import MAX_CALL_DEPTH, Evaluator
from thaicode.lexer import tokenize
from thaicode.module_loader import ModuleRegistry
from thaicode.parser import Parser, parse_source
from thaicode.resolver import resolve_collecting
from thaicode.stdlib import TextFileAdapter, build_stdlib_modules
from thaicode.text_width import DEFAULT_TAB_WIDTH, pad_display_width, text_display_width
from thaicode.tokens import TokenType

REPL_PRIMARY_PROMPT: str = "ไทยโค้ด> "
REPL_CONTINUATION_PROMPT: str = "...     "
INTERNAL_LOGGER_NAME: str = "thaicode.internal"

_BLOCK_OPENER_TYPES: frozenset[TokenType] = frozenset(
    {
        TokenType.IF,
        TokenType.WHILE,
        TokenType.FOR,
        TokenType.FUNC,
    }
)

_REPL_HELP_ROWS: tuple[tuple[str, str], ...] = (
    (":ช่วยเหลือ, :help", "แสดงข้อความช่วยเหลือนี้"),
    (":ล้าง, :clear", "ล้างตัวแปร ฟังก์ชัน และแคชโมดูลทั้งหมด"),
    (":ออก, :exit, :quit", "ออกจากโหมดโต้ตอบ"),
)


def _build_repl_help_text() -> str:
    """Render ``_REPL_HELP_TEXT`` with exact visual column alignment via ``text_display_width()``."""
    col_width = max(text_display_width(cmd) for cmd, _ in _REPL_HELP_ROWS) + 4
    note_prefix = "หมายเหตุ: "
    note_indent = " " * text_display_width(note_prefix)
    lines = ["คำสั่งพิเศษในโหมดโต้ตอบ (REPL):"]
    for cmd, desc in _REPL_HELP_ROWS:
        lines.append(f"  {pad_display_width(cmd, col_width)}{desc}")
    lines.append(
        f"{note_prefix}สามารถพิมพ์บล็อกหลายบรรทัด (ถ้า/ขณะที่/สำหรับ/นิยาม ... จบ) หรือพจนานุกรม {{ ... }}"
    )
    lines.append(f"{note_indent}หรือกด Ctrl+C เพื่อยกเลิกคำสั่งที่กำลังพิมพ์ค้างอยู่ได้")
    return "\n".join(lines) + "\n"


_REPL_HELP_TEXT: str = _build_repl_help_text()


def is_incomplete_input(
    source: str,
    *,
    tab_width: int = DEFAULT_TAB_WIDTH,
) -> bool:
    """Return True if ``source`` is an incomplete multiline block or delimiter in REPL.

    A snippet is considered incomplete when:
    1. It tokenizes cleanly (lex errors like unclosed strings are reported immediately),
    2. Parsing fails right at ``EOF``, and
    3. Either the parser raised ``E202`` (missing closing delimiter/``จบ``) or
       there is at least one unclosed ``(``, ``[``, or block opener keyword.
    """
    if not source.strip():
        return False

    # Normalize with a trailing newline so single-line block headers like
    # "ถ้า จริง" advance past the header newline and hit EOF expecting "จบ".
    probe = source if source.endswith(("\n", "\r")) else f"{source}\n"
    try:
        tokens = tokenize(probe, filename="<repl>", tab_width=tab_width)
    except LexicalError:
        return False

    paren_depth = 0
    bracket_depth = 0
    brace_depth = 0
    block_depth = 0
    for tok in tokens:
        tt = tok.type
        if tt is TokenType.LPAREN:
            paren_depth += 1
        elif tt is TokenType.RPAREN:
            paren_depth = max(0, paren_depth - 1)
        elif tt is TokenType.LBRACKET:
            bracket_depth += 1
        elif tt is TokenType.RBRACKET:
            bracket_depth = max(0, bracket_depth - 1)
        elif tt is TokenType.LBRACE:
            brace_depth += 1
        elif tt is TokenType.RBRACE:
            brace_depth = max(0, brace_depth - 1)
        elif tt in _BLOCK_OPENER_TYPES:
            block_depth += 1
        elif tt is TokenType.END:
            block_depth = max(0, block_depth - 1)

    try:
        Parser(tokens).parse()
    except ParseError as err:
        eof_span = tokens[-1].span
        at_eof = err.span == eof_span
        has_open_structure = (
            paren_depth > 0
            or bracket_depth > 0
            or brace_depth > 0
            or block_depth > 0
        )
        return at_eof and (err.code == "E202" or has_open_structure)

    return False


class Runner:
    """Controls ThaiCode execution lifecycle and enforces the Exception Firewall."""

    def __init__(
        self,
        *,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
        debug_internal: bool = False,
        logger: logging.Logger | None = None,
        is_repl: bool = False,
        tab_width: int = DEFAULT_TAB_WIDTH,
        max_call_depth: int = MAX_CALL_DEPTH,
        project_root: Path | str | None = None,
        file_adapter: TextFileAdapter | None = None,
        timeout: float | None = None,
        no_input: bool = False,
        net_policy: NetPermissionPolicy | None = None,
        use_color: bool = False,
        suppress_stderr_diagnostics: bool = False,
    ) -> None:
        self.stdout: TextIO = stdout if stdout is not None else sys.stdout
        self.stderr: TextIO = stderr if stderr is not None else sys.stderr
        self.debug_internal: bool = debug_internal
        self.logger: logging.Logger = (
            logger if logger is not None else logging.getLogger(INTERNAL_LOGGER_NAME)
        )
        self.is_repl: bool = is_repl
        self.tab_width: int = tab_width
        self.max_call_depth: int = max_call_depth
        self.project_root: Path | None = (
            Path(project_root) if project_root is not None else None
        )
        self.file_adapter: TextFileAdapter | None = file_adapter
        self.timeout: float | None = timeout
        self.no_input: bool = no_input
        self.net_policy: NetPermissionPolicy = (
            net_policy if net_policy is not None else NetPermissionPolicy.deny_all()
        )
        self.use_color: bool = use_color
        self.suppress_stderr_diagnostics: bool = suppress_stderr_diagnostics
        self.last_diagnostics: list[dict[str, Any]] = []
        self.evaluator: Evaluator = self._create_evaluator()

    def _compute_deadline(self) -> float | None:
        if self.timeout is None:
            return None
        return time.monotonic() + self.timeout

    def _check_deadline(self, deadline: float | None) -> None:
        if deadline is not None and time.monotonic() >= deadline:
            raise ExecutionTimeoutError(self.timeout if self.timeout is not None else 0.0)

    def _create_evaluator(
        self,
        *,
        project_root: Path | str | None = None,
        current_file: Path | str | None = None,
        deadline: float | None = None,
    ) -> Evaluator:
        from thaicode.runtime_types import ResourceArena

        effective_root = project_root if project_root is not None else self.project_root
        resolved_root = (
            Path(effective_root)
            if effective_root is not None
            else (Path(current_file).parent if current_file is not None else Path.cwd())
        )
        arena = ResourceArena()
        ev_holder: list[Evaluator] = []

        def _invoke(callee: Any, args: list[Any], span: Any) -> Any:
            return ev_holder[0].invoke_callable(callee, args, span)

        registry = ModuleRegistry(
            project_root=resolved_root,
            builtin_modules=build_stdlib_modules(
                resolved_root,
                file_adapter=self.file_adapter,
                arena=arena,
                invoke_fn=_invoke,
                net_policy=self.net_policy,
            ),
        )
        ev = Evaluator(
            output=self.stdout,
            is_repl=self.is_repl,
            max_call_depth=self.max_call_depth,
            project_root=resolved_root,
            module_registry=registry,
            current_file=current_file,
            tab_width=self.tab_width,
            deadline=deadline,
            timeout_seconds=self.timeout,
        )
        ev.arena = arena
        ev_holder.append(ev)
        return ev

    def reset_evaluator(self) -> None:
        """Reset the runtime environment to a fresh state (used by REPL ``:ล้าง``)."""
        self.evaluator = self._create_evaluator()

    def _write_stdout(self, text: str) -> None:
        self.stdout.write(text)
        self.stdout.flush()

    def _write_stderr(self, text: str) -> None:
        self.stderr.write(text)
        self.stderr.flush()

    def _emit_stderr(self, text: str) -> None:
        if not self.suppress_stderr_diagnostics:
            self._write_stderr(text)

    def _read_source_file(self, path: str | Path) -> tuple[str | None, int]:
        """Read a UTF-8 (BOM-tolerant) ``.thc`` file, recording CLI diagnostics on failure."""
        file_path = Path(path)
        filename = str(file_path)
        try:
            if file_path.is_dir():
                msg = f'"{file_path}" เป็นโฟลเดอร์ ไม่ใช่ไฟล์สคริปต์ .thc'
                hint = "ระบุพาธของไฟล์สคริปต์นามสกุล .thc ที่ต้องการรัน"
                self.last_diagnostics.append(
                    make_cli_diagnostic(
                        code="THC-IO-IS-DIR",
                        stage="io",
                        message=msg,
                        hint=hint,
                        file=filename,
                    )
                )
                self._emit_stderr(f"ข้อผิดพลาด [IO THC-IO-IS-DIR] {msg}\n  คำแนะนำ: {hint}\n")
                return None, EXIT_IO_ERROR
            source = file_path.read_text(encoding="utf-8-sig", errors="strict")
            return source, EXIT_OK
        except FileNotFoundError:
            msg = f'ไม่พบไฟล์ "{file_path}"'
            hint = "ตรวจสอบชื่อไฟล์และเส้นทางให้ถูกต้องก่อนรันอีกครั้ง"
            self.last_diagnostics.append(
                make_cli_diagnostic(
                    code="THC-IO-NOT-FOUND",
                    stage="io",
                    message=msg,
                    hint=hint,
                    file=filename,
                )
            )
            self._emit_stderr(f"ข้อผิดพลาด [IO THC-IO-NOT-FOUND] {msg}\n  คำแนะนำ: {hint}\n")
            return None, EXIT_IO_ERROR
        except IsADirectoryError:
            msg = f'"{file_path}" เป็นโฟลเดอร์ ไม่ใช่ไฟล์สคริปต์ .thc'
            hint = "ระบุพาธของไฟล์สคริปต์นามสกุล .thc ที่ต้องการรัน"
            self.last_diagnostics.append(
                make_cli_diagnostic(
                    code="THC-IO-IS-DIR",
                    stage="io",
                    message=msg,
                    hint=hint,
                    file=filename,
                )
            )
            self._emit_stderr(f"ข้อผิดพลาด [IO THC-IO-IS-DIR] {msg}\n  คำแนะนำ: {hint}\n")
            return None, EXIT_IO_ERROR
        except UnicodeDecodeError as exc:
            msg = f'ไม่สามารถอ่านไฟล์ "{file_path}" เป็น UTF-8 ได้ (พบไบต์ที่ไม่ใช่รหัส UTF-8 ที่ตำแหน่ง {exc.start})'
            hint = "บันทึกไฟล์ซอร์สโค้ด .thc เป็นการเข้ารหัส UTF-8 แล้วลองใหม่"
            self.last_diagnostics.append(
                make_cli_diagnostic(
                    code="THC-IO-UTF8",
                    stage="io",
                    message=msg,
                    hint=hint,
                    file=filename,
                )
            )
            self._emit_stderr(
                f'ข้อผิดพลาด [IO THC-IO-UTF8] ไม่สามารถอ่านไฟล์ "{file_path}" เป็น UTF-8 ได้\n'
                f"  รายละเอียด: พบไบต์ที่ไม่ใช่รหัส UTF-8 ที่ตำแหน่ง {exc.start}\n"
                f"  คำแนะนำ: {hint}\n"
            )
            if self.debug_internal:
                self.logger.debug(
                    "[DEBUG-INTERNAL] UTF-8 decode error in %s: %r",
                    file_path,
                    exc,
                    exc_info=exc,
                )
            return None, EXIT_IO_ERROR
        except PermissionError as exc:
            safe_detail = redact_host_path(str(exc.strerror or exc))
            safe_display = redact_host_path(filename)
            msg = f'ไม่มีสิทธิ์เปิดอ่านไฟล์ "{safe_display}": {safe_detail}'
            hint = "ตรวจสอบสิทธิ์การเข้าถึงไฟล์และระบบปฏิบัติการแล้วลองใหม่อีกครั้ง"
            self.last_diagnostics.append(
                make_cli_diagnostic(
                    code="THC-OS-PERMISSION",
                    stage="os",
                    message=msg,
                    hint=hint,
                    file=safe_display,
                )
            )
            self._emit_stderr(f"ข้อผิดพลาด [OS THC-OS-PERMISSION] {msg}\n  คำแนะนำ: {hint}\n")
            if self.debug_internal:
                self.logger.debug(
                    "[DEBUG-INTERNAL] PermissionError reading %s: %r",
                    file_path,
                    exc,
                    exc_info=exc,
                )
            return None, EXIT_OS_ERROR
        except OSError as exc:
            safe_detail = redact_host_path(str(exc.strerror or exc))
            safe_display = redact_host_path(filename)
            msg = f'ไม่สามารถเปิดอ่านไฟล์ "{safe_display}" ได้: {safe_detail}'
            hint = "ตรวจสอบสิทธิ์การเข้าถึงไฟล์และระบบปฏิบัติการแล้วลองใหม่อีกครั้ง"
            self.last_diagnostics.append(
                make_cli_diagnostic(
                    code="THC-OS-IO",
                    stage="os",
                    message=msg,
                    hint=hint,
                    file=safe_display,
                )
            )
            self._emit_stderr(f"ข้อผิดพลาด [OS THC-OS-IO] {msg}\n  คำแนะนำ: {hint}\n")
            if self.debug_internal:
                self.logger.debug(
                    "[DEBUG-INTERNAL] OSError reading %s: %r",
                    file_path,
                    exc,
                    exc_info=exc,
                )
            return None, EXIT_OS_ERROR

    def check_text(
        self,
        source: str,
        *,
        filename: str = "<input>",
    ) -> int:
        """Validate ThaiCode ``source`` through Stages 1–3 only (no execution).

        Uses Panic-Mode Sync (``Parser.parse_collecting()``) in Stage 2 and
        ``resolve_collecting()`` in Stage 3 while strictly preserving Phase-Strict
        Error Precedence (D-16: stops before Stage 3 if Stage 2 has errors).
        """
        self.last_diagnostics = []
        clean_source = source[1:] if source.startswith("\ufeff") else source
        deadline = self._compute_deadline()
        try:
            self._check_deadline(deadline)
            tokens = tokenize(
                clean_source,
                filename=filename,
                tab_width=self.tab_width,
            )
            self._check_deadline(deadline)
            program, parse_errors = Parser(tokens).parse_collecting()
            self._check_deadline(deadline)
            if parse_errors:
                for err in parse_errors:
                    self.last_diagnostics.append(
                        err.to_cli_diagnostic(
                            clean_source,
                            fallback_filename=filename,
                        )
                    )
                    formatted = err.format_for_user(
                        clean_source,
                        filename=filename,
                        tab_width=self.tab_width,
                        use_color=self.use_color,
                    )
                    self._emit_stderr(f"{formatted}\n")
                    if self.debug_internal:
                        self.logger.debug(
                            "[DEBUG-INTERNAL] phase=%s code=%s exit_code=%d filename=%s internal_ctx=%r",
                            err.phase,
                            err.code,
                            err.exit_code,
                            err.source_filename or filename,
                            err.internal_ctx,
                            exc_info=err,
                        )
                return parse_errors[0].exit_code
            _, resolve_errors = resolve_collecting(program)
            self._check_deadline(deadline)
            if resolve_errors:
                for err in resolve_errors:
                    self.last_diagnostics.append(
                        err.to_cli_diagnostic(
                            clean_source,
                            fallback_filename=filename,
                        )
                    )
                    formatted = err.format_for_user(
                        clean_source,
                        filename=filename,
                        tab_width=self.tab_width,
                        use_color=self.use_color,
                    )
                    self._emit_stderr(f"{formatted}\n")
                    if self.debug_internal:
                        self.logger.debug(
                            "[DEBUG-INTERNAL] phase=%s code=%s exit_code=%d filename=%s internal_ctx=%r",
                            err.phase,
                            err.code,
                            err.exit_code,
                            err.source_filename or filename,
                            err.internal_ctx,
                            exc_info=err,
                        )
                return resolve_errors[0].exit_code
            return EXIT_OK
        except LangError as err:
            self.last_diagnostics.append(
                err.to_cli_diagnostic(
                    clean_source,
                    fallback_filename=filename,
                )
            )
            formatted = err.format_for_user(
                clean_source,
                filename=filename,
                tab_width=self.tab_width,
                use_color=self.use_color,
            )
            self._emit_stderr(f"{formatted}\n")
            if self.debug_internal:
                self.logger.debug(
                    "[DEBUG-INTERNAL] phase=%s code=%s exit_code=%d filename=%s internal_ctx=%r",
                    err.phase,
                    err.code,
                    err.exit_code,
                    err.source_filename or filename,
                    err.internal_ctx,
                    exc_info=err,
                )
            return err.exit_code
        except ExecutionTimeoutError as exc:
            msg = f"หมดเวลาการทำงานเกินกำหนด ({exc.timeout_seconds:g} วินาที)"
            hint = "ตรวจสอบโค้ดว่ามีลูปไม่รู้จบหรือไม่ หรือเพิ่มค่า --timeout"
            self.last_diagnostics.append(
                make_cli_diagnostic(
                    code="THC-CLI-TIMEOUT",
                    stage="cli",
                    message=msg,
                    hint=hint,
                    file=filename,
                )
            )
            self._emit_stderr(f"ข้อผิดพลาด [CLI THC-CLI-TIMEOUT] {msg}\n  คำแนะนำ: {hint}\n")
            return EXIT_TIMEOUT
        except KeyboardInterrupt:
            self._emit_stderr("ยกเลิกการทำงานโดยผู้ใช้ (KeyboardInterrupt)\n")
            return EXIT_RUNTIME_ERROR
        except MemoryError:
            msg = "ใช้หน่วยความจำเกินขีดจำกัดของระบบปฏิบัติการ"
            hint = "ลดขนาดข้อมูลหรือโครงสร้างที่สร้างในหน่วยความจำแล้วลองใหม่อีกครั้ง"
            self.last_diagnostics.append(
                make_cli_diagnostic(
                    code="THC-OS-MEMORY",
                    stage="os",
                    message=msg,
                    hint=hint,
                    file=filename,
                )
            )
            self._emit_stderr(f"ข้อผิดพลาด [OS THC-OS-MEMORY] {msg}\n  คำแนะนำ: {hint}\n")
            return EXIT_OS_ERROR
        except Exception as exc:  # noqa: BLE001 — Exception Firewall
            msg = "เกิดข้อผิดพลาดที่ไม่คาดคิดระหว่างการทำงานของตัวแปลภาษา"
            hint = "กรุณารันซ้ำพร้อมแฟล็ก --debug-internal เพื่อดูรายละเอียดสำหรับผู้พัฒนา"
            self.last_diagnostics.append(
                make_cli_diagnostic(
                    code="THC-INT-001",
                    stage="internal",
                    message=msg,
                    hint=hint,
                    file=filename,
                )
            )
            self._emit_stderr(
                f"ข้อผิดพลาดภายในระบบ [INTERNAL 70 / THC-INT-001]: {msg}\n"
                f"  คำแนะนำ: {hint}\n"
            )
            if self.debug_internal:
                self.logger.exception(
                    "[DEBUG-INTERNAL] Unhandled internal exception (%s) in %s",
                    type(exc).__name__,
                    filename,
                )
            return EXIT_INTERNAL_ERROR

    def check_file(self, path: str | Path) -> int:
        """Read and statically check a ``.thc`` file without executing it."""
        self.last_diagnostics = []
        source, status = self._read_source_file(path)
        if source is None:
            return status
        return self.check_text(source, filename=str(Path(path)))

    def run_text(
        self,
        source: str,
        *,
        filename: str = "<input>",
        echo_expr: bool = False,
        current_file: Path | str | None = None,
    ) -> int:
        """Execute ThaiCode ``source`` through Stages 1–5 behind the Exception Firewall.

        Stops strictly before entering the Evaluator if Stage 1 (LEX),
        Stage 2 (PARSE), or Stage 3 (RESOLVE) raises an error (T19 / T29).
        """
        self.last_diagnostics = []
        clean_source = source[1:] if source.startswith("\ufeff") else source
        deadline = self._compute_deadline()
        prev_deadline = self.evaluator.deadline
        prev_timeout = self.evaluator.timeout_seconds
        self.evaluator.deadline = deadline
        self.evaluator.timeout_seconds = self.timeout
        try:
            self._check_deadline(deadline)
            program = parse_source(
                clean_source,
                filename=filename,
                tab_width=self.tab_width,
            )
            self._check_deadline(deadline)
            locals_map, resolve_errors = resolve_collecting(program)
            self._check_deadline(deadline)
            if resolve_errors:
                for err in resolve_errors:
                    self.last_diagnostics.append(
                        err.to_cli_diagnostic(
                            clean_source,
                            fallback_filename=filename,
                        )
                    )
                    formatted = err.format_for_user(
                        clean_source,
                        filename=filename,
                        tab_width=self.tab_width,
                        use_color=self.use_color,
                    )
                    self._emit_stderr(f"{formatted}\n")
                    if self.debug_internal:
                        self.logger.debug(
                            "[DEBUG-INTERNAL] phase=%s code=%s exit_code=%d filename=%s internal_ctx=%r",
                            err.phase,
                            err.code,
                            err.exit_code,
                            err.source_filename or filename,
                            err.internal_ctx,
                            exc_info=err,
                        )
                return resolve_errors[0].exit_code

            result = self.evaluator.evaluate(
                program,
                locals_map=locals_map,
                current_file=current_file,
            )
            if (
                echo_expr
                and program.statements
                and isinstance(program.statements[-1], ExprStmt)
                and result is not None
            ):
                last_span = program.statements[-1].span
                self._write_stdout(f"{format_value(result, span=last_span)}\n")
            return EXIT_OK
        except LangError as err:
            self.last_diagnostics.append(
                err.to_cli_diagnostic(
                    clean_source,
                    fallback_filename=filename,
                )
            )
            formatted = err.format_for_user(
                clean_source,
                filename=filename,
                tab_width=self.tab_width,
                use_color=self.use_color,
            )
            self._emit_stderr(f"{formatted}\n")
            if self.debug_internal:
                self.logger.debug(
                    "[DEBUG-INTERNAL] phase=%s code=%s exit_code=%d filename=%s internal_ctx=%r",
                    err.phase,
                    err.code,
                    err.exit_code,
                    err.source_filename or filename,
                    err.internal_ctx,
                    exc_info=err,
                )
            return err.exit_code
        except ExecutionTimeoutError as exc:
            msg = f"หมดเวลาการทำงานเกินกำหนด ({exc.timeout_seconds:g} วินาที)"
            hint = "ตรวจสอบโค้ดว่ามีลูปไม่รู้จบหรือไม่ หรือเพิ่มค่า --timeout"
            self.last_diagnostics.append(
                make_cli_diagnostic(
                    code="THC-CLI-TIMEOUT",
                    stage="cli",
                    message=msg,
                    hint=hint,
                    file=filename,
                )
            )
            self._emit_stderr(f"ข้อผิดพลาด [CLI THC-CLI-TIMEOUT] {msg}\n  คำแนะนำ: {hint}\n")
            return EXIT_TIMEOUT
        except KeyboardInterrupt:
            self._emit_stderr("ยกเลิกการทำงานโดยผู้ใช้ (KeyboardInterrupt)\n")
            return EXIT_RUNTIME_ERROR
        except MemoryError:
            msg = "ใช้หน่วยความจำเกินขีดจำกัดของระบบปฏิบัติการ"
            hint = "ลดขนาดข้อมูลหรือโครงสร้างที่สร้างในหน่วยความจำแล้วลองใหม่อีกครั้ง"
            self.last_diagnostics.append(
                make_cli_diagnostic(
                    code="THC-OS-MEMORY",
                    stage="os",
                    message=msg,
                    hint=hint,
                    file=filename,
                )
            )
            self._emit_stderr(f"ข้อผิดพลาด [OS THC-OS-MEMORY] {msg}\n  คำแนะนำ: {hint}\n")
            return EXIT_OS_ERROR
        except Exception as exc:  # noqa: BLE001 — Exception Firewall (CLI Contract v1.0)
            msg = "เกิดข้อผิดพลาดที่ไม่คาดคิดระหว่างการทำงานของตัวแปลภาษา"
            hint = "กรุณารันซ้ำพร้อมแฟล็ก --debug-internal เพื่อดูรายละเอียดสำหรับผู้พัฒนา"
            self.last_diagnostics.append(
                make_cli_diagnostic(
                    code="THC-INT-001",
                    stage="internal",
                    message=msg,
                    hint=hint,
                    file=filename,
                )
            )
            self._emit_stderr(
                f"ข้อผิดพลาดภายในระบบ [INTERNAL 70 / THC-INT-001]: {msg}\n"
                f"  คำแนะนำ: {hint}\n"
            )
            if self.debug_internal:
                self.logger.exception(
                    "[DEBUG-INTERNAL] Unhandled internal exception (%s) in %s",
                    type(exc).__name__,
                    filename,
                )
            return EXIT_INTERNAL_ERROR
        finally:
            self.evaluator.deadline = prev_deadline
            self.evaluator.timeout_seconds = prev_timeout

    def run_file(self, path: str | Path) -> int:
        """Read a UTF-8 ``.thc`` file and execute it behind the Exception Firewall."""
        self.last_diagnostics = []
        file_path = Path(path)
        source, status = self._read_source_file(file_path)
        if source is None:
            return status

        resolved_file = file_path.resolve(strict=False)
        effective_root = (
            self.project_root if self.project_root is not None else resolved_file.parent
        )
        self.evaluator = self._create_evaluator(
            project_root=effective_root,
            current_file=resolved_file,
        )
        return self.run_text(
            source,
            filename=str(file_path),
            echo_expr=False,
            current_file=resolved_file,
        )

    def run_repl(
        self,
        stdin: TextIO | None = None,
        *,
        interactive: bool | None = None,
        version: str = "1.2.0",
    ) -> int:
        """Run an interactive (or piped) ThaiCode REPL session."""
        if not self.is_repl:
            self.is_repl = True
            self.evaluator.is_repl = True
            self.evaluator.global_env.allow_redefine = True

        in_stream = stdin if stdin is not None else sys.stdin
        if interactive is None:
            isatty_fn = getattr(in_stream, "isatty", None)
            is_tty = bool(isatty_fn()) if callable(isatty_fn) else False
        else:
            is_tty = interactive

        if is_tty:
            self._write_stdout(
                f"ThaiCode (ไทยโค้ด) v{version} — โหมดโต้ตอบ (REPL)\n"
                "พิมพ์ :ช่วยเหลือ เพื่อดูคำสั่งพิเศษ หรือ :ออก เพื่อออกจากโปรแกรม\n"
            )

        win_editor: Any = None
        if is_tty and sys.platform == "win32":
            from thaicode._win_console import Win32ThaiLineEditor, can_use_win_repl

            if can_use_win_repl(in_stream=in_stream, out_stream=self.stdout):
                win_editor = Win32ThaiLineEditor(tab_width=self.tab_width)

        buffer: list[str] = []
        while True:
            prompt = REPL_CONTINUATION_PROMPT if buffer else REPL_PRIMARY_PROMPT

            try:
                if win_editor is not None:
                    raw_line = win_editor.read_line(prompt)
                else:
                    if is_tty:
                        self._write_stdout(prompt)
                    raw_line = in_stream.readline()
            except KeyboardInterrupt:
                buffer.clear()
                if is_tty and win_editor is None:
                    self._write_stdout("\n")
                self._write_stderr("ยกเลิกคำสั่งที่กำลังพิมพ์\n")
                continue
            except OSError:
                if win_editor is not None:
                    # Graceful fallback to standard readline if console handle fails
                    win_editor = None
                    if is_tty:
                        self._write_stdout(prompt)
                    raw_line = in_stream.readline()
                else:
                    raise

            if raw_line == "":
                # EOF reached
                if buffer:
                    self.run_text(
                        "\n".join(buffer),
                        filename="<repl>",
                        echo_expr=True,
                    )
                    buffer.clear()
                if is_tty and win_editor is None:
                    self._write_stdout("\n")
                return EXIT_OK

            line = raw_line.rstrip("\r\n")

            if not buffer:
                stripped = line.strip()
                if not stripped:
                    continue
                cmd = stripped.casefold()
                if cmd in {":ออก", ":exit", ":quit"}:
                    return EXIT_OK
                if cmd in {":ช่วยเหลือ", ":help"}:
                    self._write_stdout(_REPL_HELP_TEXT)
                    continue
                if cmd in {":ล้าง", ":clear"}:
                    self.reset_evaluator()
                    self._write_stdout("ล้างตัวแปรและสถานะใน REPL เรียบร้อยแล้ว\n")
                    continue

            buffer.append(line)
            candidate = "\n".join(buffer)
            if is_incomplete_input(candidate, tab_width=self.tab_width):
                continue

            self.run_text(candidate, filename="<repl>", echo_expr=True)
            buffer.clear()


def run_text(
    source: str,
    *,
    filename: str = "<input>",
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    debug_internal: bool = False,
    logger: logging.Logger | None = None,
    is_repl: bool = False,
    echo_expr: bool = False,
    tab_width: int = DEFAULT_TAB_WIDTH,
    max_call_depth: int = MAX_CALL_DEPTH,
    project_root: Path | str | None = None,
    current_file: Path | str | None = None,
) -> int:
    """Convenience helper to run ThaiCode source behind the Exception Firewall."""
    runner = Runner(
        stdout=stdout,
        stderr=stderr,
        debug_internal=debug_internal,
        logger=logger,
        is_repl=is_repl,
        tab_width=tab_width,
        max_call_depth=max_call_depth,
        project_root=project_root,
    )
    return runner.run_text(
        source,
        filename=filename,
        echo_expr=echo_expr,
        current_file=current_file,
    )


def run_file(
    path: str | Path,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    debug_internal: bool = False,
    logger: logging.Logger | None = None,
    tab_width: int = DEFAULT_TAB_WIDTH,
    max_call_depth: int = MAX_CALL_DEPTH,
    project_root: Path | str | None = None,
) -> int:
    """Convenience helper to run a ``.thc`` file behind the Exception Firewall."""
    runner = Runner(
        stdout=stdout,
        stderr=stderr,
        debug_internal=debug_internal,
        logger=logger,
        is_repl=False,
        tab_width=tab_width,
        max_call_depth=max_call_depth,
        project_root=project_root,
    )
    return runner.run_file(path)


def run_repl(
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    debug_internal: bool = False,
    logger: logging.Logger | None = None,
    interactive: bool | None = None,
    tab_width: int = DEFAULT_TAB_WIDTH,
    max_call_depth: int = MAX_CALL_DEPTH,
    project_root: Path | str | None = None,
    version: str = "1.0.2",
) -> int:
    """Convenience helper to launch the ThaiCode interactive REPL."""
    runner = Runner(
        stdout=stdout,
        stderr=stderr,
        debug_internal=debug_internal,
        logger=logger,
        is_repl=True,
        tab_width=tab_width,
        max_call_depth=max_call_depth,
        project_root=project_root,
    )
    return runner.run_repl(stdin=stdin, interactive=interactive, version=version)
