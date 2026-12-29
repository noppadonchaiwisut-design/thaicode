"""Core Test Execution Engine for ``thc test`` (Zero-New-Keyword API & Multi-Isolation).

Supports:
- ``--isolate=eval`` (default, Pyodide-safe single-threaded)
- ``--isolate=subinterp`` (experimental on CPython 3.14+; degrades on Pyodide unless ``--strict-platform``)
- ``--isolate=process`` (OS-isolated subprocess with hard-kill timeout on CPython)
- ``ResourceTracker`` cleanup with 5-round retry backoff (20, 40, 80, 160, 320 ms)
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

from thaicode._compat import make_frozen_dict
from thaicode.diagnostics import (
    EXIT_CODE_ERROR,
    EXIT_INTERNAL_ERROR,
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_OS_ERROR,
    EXIT_PANIC,
    EXIT_TIMEOUT,
    EXIT_USAGE_ERROR,
    ExecutionTimeoutError,
    LangError,
    make_e302,
    make_e6xx,
)
from thaicode.environment import BuiltinFunction, ThaiCodeModule, ThaiDict, format_value
from thaicode.evaluator import Evaluator
from thaicode.lexer import tokenize
from thaicode.parser import parse
from thaicode.resolver import resolve
from thaicode.testing.diff import build_structural_diff, structural_equal
from thaicode.testing.reporters import BaseReporter, TestCaseRecord
from thaicode.tokens import SourceSpan

_IS_PYODIDE: bool = sys.platform == "emscripten"
_RETRY_BACKOFF_MS: tuple[int, ...] = (20, 40, 80, 160, 320)
_FALLBACK_SPAN: SourceSpan = SourceSpan(0, 0, 1, 1, 1, 1, 1)


class _TestAssertionFailure(Exception):
    def __init__(self, code: str, message: str, diff: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code: str = code
        self.message: str = message
        self.diff: dict[str, Any] | None = diff


class _TestSkipSignal(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason: str = reason


class _TestBailOutSignal(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason: str = reason


class ResourceTracker:
    """Tracks temporary directories created during a test and cleans up with 5-round backoff."""

    def __init__(self) -> None:
        self._temp_dirs: list[Path] = []
        self.cleanup_warnings: list[dict[str, str]] = []

    def create_temp_dir(self, prefix: str = "thc-test-") -> Path:
        path = Path(tempfile.mkdtemp(prefix=prefix))
        self._temp_dirs.append(path)
        return path

    def cleanup_all(self, evaluator: Evaluator | None = None) -> list[dict[str, str]]:
        """Close evaluator resource arena first, then remove temp dirs with 5-round backoff."""
        if evaluator is not None and hasattr(evaluator, "arena"):
            try:
                evaluator.arena.close_all()
            except Exception:
                pass
        warnings: list[dict[str, str]] = []
        for path in reversed(self._temp_dirs):
            if not path.exists():
                continue
            last_err: OSError | None = None
            for idx, delay_ms in enumerate(_RETRY_BACKOFF_MS):
                try:
                    shutil.rmtree(path)
                    last_err = None
                    break
                except OSError as exc:
                    last_err = exc
                    if idx + 1 < len(_RETRY_BACKOFF_MS):
                        time.sleep(delay_ms / 1000.0)
            if last_err is not None and path.exists():
                w = {
                    "code": "E655",
                    "kind": "cleanup_failed",
                    "path": str(path),
                    "error": str(last_err),
                }
                warnings.append(w)
                self.cleanup_warnings.append(w)
        self._temp_dirs.clear()
        return warnings


@dataclass(slots=True)
class _RegisteredTest:
    name_raw: str
    name_nfc: str
    fn: Any
    skip_reason: str | None = None
    todo_reason: str | None = None
    only: bool = False
    span: SourceSpan = _FALLBACK_SPAN


@dataclass(slots=True)
class TestRunResult:
    """Single source of truth for both reported summary and CLI exit code."""

    backend: str
    parallel_jobs: int
    can_hard_kill: bool
    discovered_files: int = 0
    discovered_tests: int = 0
    selected_tests: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    todo: int = 0
    compile_errors: int = 0
    only_active: bool = False
    bailed_out: bool = False
    bail_reason: str | None = None
    timed_out: bool = False
    allow_empty: bool = False
    cleanup_warnings: list[dict[str, str]] = field(default_factory=list)
    records: list[TestCaseRecord] = field(default_factory=list)

    @property
    def no_tests_run(self) -> bool:
        return self.selected_tests == 0

    def compute_exit_code(self) -> int:
        if self.only_active:
            return EXIT_PANIC
        if self.timed_out:
            return EXIT_TIMEOUT
        if self.bailed_out:
            return EXIT_CODE_ERROR
        if self.failed > 0 or self.compile_errors > 0:
            return EXIT_CODE_ERROR
        if self.selected_tests == 0 and not self.allow_empty:
            return EXIT_CODE_ERROR
        return EXIT_OK

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "parallel_jobs": self.parallel_jobs,
            "can_hard_kill": self.can_hard_kill,
            "discovered_files": self.discovered_files,
            "discovered_tests": self.discovered_tests,
            "selected_tests": self.selected_tests,
            "passed": self.passed,
            "failed": self.failed,
            "skipped": self.skipped,
            "todo": self.todo,
            "compile_errors": self.compile_errors,
            "no_tests_run": self.no_tests_run,
            "only_active": self.only_active,
            "bailed_out": self.bailed_out,
            "cleanup_warnings": list(self.cleanup_warnings),
            "exit_code": self.compute_exit_code(),
        }


def is_test_filename(path: Path) -> bool:
    name = path.name
    if not name.endswith(".thc"):
        return False
    stem = path.stem
    return (
        stem.endswith("_test")
        or stem.startswith("test_")
        or stem.endswith("_ทดสอบ")
        or stem.startswith("ทดสอบ_")
    )


def discover_test_files(targets: list[str]) -> tuple[list[Path], str | None]:
    files: list[Path] = []
    seen: set[Path] = set()
    search_targets = targets if targets else ["."]
    for raw in search_targets:
        p = Path(raw)
        if not p.exists():
            return [], f'ไม่พบไฟล์หรือโฟลเดอร์ทดสอบ "{raw}"'
        if p.is_file():
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                files.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*.thc"), key=lambda x: x.as_posix()):
                if child.is_file() and is_test_filename(child):
                    rp = child.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        files.append(child)
        else:
            return [], f'ไม่สามารถเปิดเป้าหมาย "{raw}" ได้'
    return files, None


def _install_test_builtins(
    evaluator: Evaluator,
    *,
    registered: list[_RegisteredTest],
    seen_nfc_names: set[str],
    duplicate_errors: list[tuple[str, SourceSpan]],
    subtest_sink: list[TestCaseRecord] | None = None,
    active_file: str = "<input>",
    active_parent_id: str = "",
    active_depth: int = 0,
    tracker: ResourceTracker | None = None,
) -> None:
    """Install Zero-New-Keyword Thai testing functions into ``evaluator.globals``."""

    def _register_case(args: list[Any], span: SourceSpan, *, force_skip: bool = False, force_only: bool = False) -> None:
        if len(args) == 2:
            name_val, fn_val = args
            opts_val: Any = None
        elif len(args) == 3:
            name_val, opts_val, fn_val = args
        else:
            raise make_e302(
                span=span,
                message_override="ทดสอบ(...) ต้องการ 2 หรือ 3 อาร์กิวเมนต์ (ชื่อ [, ตัวเลือก], ฟังก์ชัน)",
            )
        if not isinstance(name_val, str) or not name_val.strip():
            raise make_e302(span=span, message_override="ชื่อกรณีทดสอบต้องเป็นข้อความที่ไม่ว่าง")

        skip_reason: str | None = "ข้ามโดยผู้ใช้" if force_skip else None
        todo_reason: str | None = None
        only = force_only
        if isinstance(opts_val, str) and force_skip:
            skip_reason = opts_val
        elif isinstance(opts_val, ThaiDict):
            for k in opts_val.keys_list():
                kn = unicodedata.normalize("NFC", str(k))
                ck = ThaiDict.canonicalize_key(k, span=span)
                v = opts_val._data[ck]
                if kn == "ข้าม":
                    if v is True:
                        skip_reason = "ข้าม"
                    elif isinstance(v, str):
                        skip_reason = v
                elif kn == "รอทำ":
                    if v is True:
                        todo_reason = "รอทำ"
                    elif isinstance(v, str):
                        todo_reason = v
                elif kn == "เฉพาะ":
                    if v is True:
                        only = True

        nfc = unicodedata.normalize("NFC", name_val)
        if nfc in seen_nfc_names:
            duplicate_errors.append((nfc, span))
            return
        seen_nfc_names.add(nfc)
        registered.append(
            _RegisteredTest(
                name_raw=name_val,
                name_nfc=nfc,
                fn=fn_val,
                skip_reason=skip_reason,
                todo_reason=todo_reason,
                only=only,
                span=span,
            )
        )

    def _run_step(args: list[Any], span: SourceSpan) -> None:
        name_val, fn_val = args
        if not isinstance(name_val, str) or not name_val.strip():
            raise make_e302(span=span, message_override="ชื่อขั้นตอนทดสอบต้องเป็นข้อความที่ไม่ว่าง")
        t0 = time.perf_counter()
        sub_id = f"{active_parent_id}::{unicodedata.normalize('NFC', name_val)}"
        child_subtests: list[TestCaseRecord] = []
        sub_ctx = _make_ctx_module(
            evaluator,
            tracker=tracker,
            subtest_sink=child_subtests,
            active_file=active_file,
            active_parent_id=sub_id,
            active_depth=active_depth + 1,
        )
        status = "pass"
        err_code: str | None = None
        err_msg: str | None = None
        diff_obj: dict[str, Any] | None = None
        reason: str | None = None
        try:
            _invoke_test_fn(evaluator, fn_val, sub_ctx, span)
        except _TestSkipSignal as sk:
            status = "skip"
            reason = sk.reason
        except _TestAssertionFailure as af:
            status = "fail"
            err_code = af.code
            err_msg = af.message
            diff_obj = af.diff
        except LangError as le:
            status = "fail"
            err_code = le.code
            err_msg = le.message
        elapsed = (time.perf_counter() - t0) * 1000.0
        rec = TestCaseRecord(
            test_id=sub_id,
            file=active_file,
            name=name_val,
            status=status,
            duration_ms=elapsed,
            depth=active_depth + 1,
            reason=reason,
            error_code=err_code,
            message=err_msg,
            diff=diff_obj,
            subtests=child_subtests,
        )
        if subtest_sink is not None:
            subtest_sink.append(rec)
        if status == "fail":
            raise _TestAssertionFailure(err_code or "E652", err_msg or f"ขั้นตอน '{name_val}' ไม่ผ่าน", diff_obj)

    def _assert_true(args: list[Any], _span: SourceSpan) -> None:
        cond = args[0]
        msg = str(args[1]) if len(args) >= 2 and args[1] is not None else "เงื่อนไขยืนยันเป็นเท็จ"
        if cond is False or cond is None:
            raise _TestAssertionFailure("E652", msg)

    def _assert_equal(args: list[Any], _span: SourceSpan) -> None:
        actual, expected = args[0], args[1]
        custom_msg = str(args[2]) if len(args) >= 3 and args[2] is not None else None
        if not structural_equal(actual, expected):
            diff = build_structural_diff(actual, expected)
            msg = custom_msg or (
                f"ค่าไม่เท่ากัน: ได้รับ {format_value(actual)} แต่คาดหวัง {format_value(expected)}"
            )
            raise _TestAssertionFailure("E652", msg, diff=diff)

    def _assert_error(args: list[Any], span: SourceSpan) -> None:
        fn_val = args[0]
        expected_code = str(args[1]) if len(args) >= 2 and args[1] is not None else None
        try:
            evaluator.invoke_callable(fn_val, [], span)
        except LangError as exc:
            if expected_code is not None and exc.code != expected_code:
                raise _TestAssertionFailure(
                    "E652",
                    f"คาดหวังรหัสข้อผิดพลาด {expected_code} แต่ได้รับ {exc.code}: {exc.message}",
                )
            return
        raise _TestAssertionFailure(
            "E652",
            f"คาดหวังให้เกิดข้อผิดพลาด{f' ({expected_code})' if expected_code else ''} แต่โค้ดรันผ่านโดยไม่มีข้อผิดพลาด",
        )

    def _bail_out(args: list[Any], _span: SourceSpan) -> None:
        reason = str(args[0]) if args else "ยุติฉุกเฉินโดยผู้ใช้"
        raise _TestBailOutSignal(reason)

    test_mod = ThaiCodeModule(
        name="ทดสอบ",
        exports=make_frozen_dict(
            {
                "__call__": BuiltinFunction("ทดสอบ", None, lambda a, s: _register_case(a, s), min_arity=2, max_arity=3),
                "ข้ามข้อ": BuiltinFunction("ทดสอบ.ข้ามข้อ", None, lambda a, s: _register_case(a, s, force_skip=True), min_arity=2, max_arity=3),
                "ข้ามทดสอบ": BuiltinFunction("ทดสอบ.ข้ามทดสอบ", None, lambda a, s: _register_case(a, s, force_skip=True), min_arity=2, max_arity=3),
                "เฉพาะ": BuiltinFunction("ทดสอบ.เฉพาะ", None, lambda a, s: _register_case(a, s, force_only=True), min_arity=2, max_arity=3),
                "ขั้นตอน": BuiltinFunction("ทดสอบ.ขั้นตอน", 2, _run_step),
                "ยุติฉุกเฉิน": BuiltinFunction("ทดสอบ.ยุติฉุกเฉิน", None, _bail_out, min_arity=0, max_arity=1),
            }
        ),
    )

    evaluator.builtins_env.values["ทดสอบ"] = test_mod
    evaluator.builtins_env.values["ยืนยัน"] = BuiltinFunction("ยืนยัน", None, _assert_true, min_arity=1, max_arity=2)
    evaluator.builtins_env.values["ยืนยันเท่ากับ"] = BuiltinFunction("ยืนยันเท่ากับ", None, _assert_equal, min_arity=2, max_arity=3)
    evaluator.builtins_env.values["ยืนยันข้อผิดพลาด"] = BuiltinFunction("ยืนยันข้อผิดพลาด", None, _assert_error, min_arity=1, max_arity=2)


def _make_ctx_module(
    evaluator: Evaluator,
    *,
    tracker: ResourceTracker | None,
    subtest_sink: list[TestCaseRecord],
    active_file: str,
    active_parent_id: str,
    active_depth: int,
) -> ThaiCodeModule:
    def _mk_temp(_args: list[Any], _span: SourceSpan) -> str:
        t = tracker if tracker is not None else ResourceTracker()
        return str(t.create_temp_dir())

    def _ctx_skip(args: list[Any], _span: SourceSpan) -> None:
        reason = str(args[0]) if args else "ข้ามในระหว่างรัน"
        raise _TestSkipSignal(reason)

    def _ctx_step(args: list[Any], span: SourceSpan) -> None:
        name_val, fn_val = args
        if not isinstance(name_val, str) or not name_val.strip():
            raise make_e302(span=span, message_override="ชื่อขั้นตอนทดสอบต้องเป็นข้อความที่ไม่ว่าง")
        t0 = time.perf_counter()
        sub_id = f"{active_parent_id}::{unicodedata.normalize('NFC', name_val)}"
        child_subs: list[TestCaseRecord] = []
        child_ctx = _make_ctx_module(
            evaluator,
            tracker=tracker,
            subtest_sink=child_subs,
            active_file=active_file,
            active_parent_id=sub_id,
            active_depth=active_depth + 1,
        )
        status = "pass"
        err_code: str | None = None
        err_msg: str | None = None
        diff_obj: dict[str, Any] | None = None
        reason: str | None = None
        try:
            _invoke_test_fn(evaluator, fn_val, child_ctx, span)
        except _TestSkipSignal as sk:
            status = "skip"
            reason = sk.reason
        except _TestAssertionFailure as af:
            status = "fail"
            err_code = af.code
            err_msg = af.message
            diff_obj = af.diff
        except LangError as le:
            status = "fail"
            err_code = le.code
            err_msg = le.message
        elapsed = (time.perf_counter() - t0) * 1000.0
        rec = TestCaseRecord(
            test_id=sub_id,
            file=active_file,
            name=name_val,
            status=status,
            duration_ms=elapsed,
            depth=active_depth + 1,
            reason=reason,
            error_code=err_code,
            message=err_msg,
            diff=diff_obj,
            subtests=child_subs,
        )
        subtest_sink.append(rec)
        if status == "fail":
            raise _TestAssertionFailure(err_code or "E652", err_msg or f"ขั้นตอน '{name_val}' ไม่ผ่าน", diff_obj)

    return ThaiCodeModule(
        name="บริบททดสอบ",
        exports=make_frozen_dict(
            {
                "โฟลเดอร์ชั่วคราว": BuiltinFunction("ctx.โฟลเดอร์ชั่วคราว", 0, _mk_temp),
                "ข้ามข้อ": BuiltinFunction("ctx.ข้ามข้อ", None, _ctx_skip, min_arity=0, max_arity=1),
                "ข้ามทดสอบ": BuiltinFunction("ctx.ข้ามทดสอบ", None, _ctx_skip, min_arity=0, max_arity=1),
                "ขั้นตอน": BuiltinFunction("ctx.ขั้นตอน", 2, _ctx_step),
            }
        ),
    )


def _invoke_test_fn(evaluator: Evaluator, fn_val: Any, ctx: ThaiCodeModule, span: SourceSpan) -> Any:
    """Invoke a test callback passing ``ctx`` if it accepts 1 param, or 0 args if 0 params."""
    params = getattr(fn_val, "params", None)
    if params is not None and len(params) == 1:
        return evaluator.invoke_callable(fn_val, [ctx], span)
    return evaluator.invoke_callable(fn_val, [], span)


def _run_single_file_eval(
    file_path: Path,
    *,
    filter_pattern: str | None,
    timeout: float | None,
    reporter: BaseReporter,
    result: TestRunResult,
) -> None:
    label = file_path.as_posix()
    reporter.emit_file_start(label)
    try:
        raw_src = file_path.read_bytes().decode("utf-8")
    except (UnicodeDecodeError, OSError) as exc:
        rec = TestCaseRecord(
            test_id=f"{label}::<io>",
            file=label,
            name=f"โหลดไฟล์ {file_path.name}",
            status="compile_error",
            error_code="THC-IO-READ",
            message=str(exc),
        )
        result.compile_errors += 1
        result.records.append(rec)
        reporter.emit_case(rec)
        return

    clean_src = raw_src[1:] if raw_src.startswith("\ufeff") else raw_src
    try:
        tokens = tokenize(clean_src, filename=label)
        prog = parse(tokens)
        locals_map = resolve(prog)
    except LangError as exc:
        rec = TestCaseRecord(
            test_id=f"{label}::<compile>",
            file=label,
            name=f"ตรวจไวยากรณ์ {file_path.name}",
            status="compile_error",
            error_code=exc.code,
            message=exc.message,
        )
        result.compile_errors += 1
        result.records.append(rec)
        reporter.emit_case(rec)
        return

    # Registration phase (capture user stdout in StringIO sink so TAP/NDJSON never gets corrupted)
    reg_sink = io.StringIO()
    deadline = (time.monotonic() + timeout) if timeout is not None else None
    evaluator = Evaluator(
        output=reg_sink,
        project_root=file_path.parent,
        deadline=deadline,
    )
    registered: list[_RegisteredTest] = []
    seen_nfc: set[str] = set()
    dup_errors: list[tuple[str, SourceSpan]] = []
    _install_test_builtins(
        evaluator,
        registered=registered,
        seen_nfc_names=seen_nfc,
        duplicate_errors=dup_errors,
        active_file=label,
    )

    try:
        evaluator.evaluate(prog, locals_map=locals_map, current_file=file_path)
    except _TestBailOutSignal as bail:
        result.bailed_out = True
        result.bail_reason = bail.reason
        reporter.emit_bail_out(bail.reason)
        return
    except ExecutionTimeoutError:
        result.timed_out = True
        rec = TestCaseRecord(
            test_id=f"{label}::<timeout>",
            file=label,
            name=f"หมดเวลาโหลด {file_path.name}",
            status="fail",
            error_code="THC-CLI-TIMEOUT",
            message="หมดเวลาระหว่างลงทะเบียนกรณีทดสอบ",
        )
        result.failed += 1
        result.records.append(rec)
        reporter.emit_case(rec)
        return
    except LangError as exc:
        rec = TestCaseRecord(
            test_id=f"{label}::<top-level>",
            file=label,
            name=f"รันระดับบนสุด {file_path.name}",
            status="compile_error",
            error_code=exc.code,
            message=exc.message,
        )
        result.compile_errors += 1
        result.records.append(rec)
        reporter.emit_case(rec)
        return

    # Report any duplicate test names (post-NFC) as E650 failures
    for dup_name, dup_span in dup_errors:
        err_obj = make_e6xx("E650", reason_th=f'ชื่อเทสต์ซ้ำหลังทำ NFC: "{dup_name}"', span=dup_span)
        rec = TestCaseRecord(
            test_id=f"{label}::dup::{dup_name}",
            file=label,
            name=dup_name,
            status="fail",
            error_code=err_obj.code,
            message=err_obj.message,
        )
        result.failed += 1
        result.records.append(rec)
        reporter.emit_case(rec)

    result.discovered_tests += len(registered)
    has_only = any(t.only for t in registered)
    if has_only:
        result.only_active = True

    selected = [t for t in registered if (not has_only or t.only)]
    if filter_pattern:
        norm_pat = unicodedata.normalize("NFC", filter_pattern)
        selected = [t for t in selected if norm_pat in t.name_nfc]

    result.selected_tests += len(selected)

    for tc in selected:
        if result.bailed_out or result.timed_out:
            break
        test_id = f"{label}::{tc.name_nfc}"
        reporter.emit_test_start(test_id, label, tc.name_raw, depth=0)

        if tc.skip_reason is not None:
            rec = TestCaseRecord(
                test_id=test_id,
                file=label,
                name=tc.name_raw,
                status="skip",
                reason=tc.skip_reason,
            )
            result.skipped += 1
            result.records.append(rec)
            reporter.emit_case(rec)
            continue

        t0 = time.perf_counter()
        case_out = io.StringIO()
        tracker = ResourceTracker()
        subtests: list[TestCaseRecord] = []
        # Redirect evaluator output sink per test case
        prev_show = evaluator.builtins_env.values.get("แสดง")
        from thaicode.builtins import create_default_builtins

        fresh_builtins = create_default_builtins(output=case_out)
        evaluator.builtins_env.values["แสดง"] = fresh_builtins.get("แสดง")
        # Refresh ทดสอบ.ขั้นตอน sink to attach to this test case
        _install_test_builtins(
            evaluator,
            registered=registered,
            seen_nfc_names=seen_nfc,
            duplicate_errors=dup_errors,
            subtest_sink=subtests,
            active_file=label,
            active_parent_id=test_id,
            active_depth=0,
            tracker=tracker,
        )
        ctx = _make_ctx_module(
            evaluator,
            tracker=tracker,
            subtest_sink=subtests,
            active_file=label,
            active_parent_id=test_id,
            active_depth=0,
        )

        status = "pass"
        err_code: str | None = None
        err_msg: str | None = None
        diff_obj: dict[str, Any] | None = None
        reason: str | None = tc.todo_reason

        try:
            _invoke_test_fn(evaluator, tc.fn, ctx, tc.span)
            if tc.todo_reason is not None:
                # Passing TODO still passes
                status = "pass"
        except _TestSkipSignal as sk:
            status = "skip"
            reason = sk.reason
        except _TestBailOutSignal as bail:
            result.bailed_out = True
            result.bail_reason = bail.reason
            reporter.emit_bail_out(bail.reason)
            break
        except ExecutionTimeoutError:
            result.timed_out = True
            status = "fail"
            err_code = "THC-CLI-TIMEOUT"
            err_msg = "กรณีทดสอบทำงานเกินเวลาที่กำหนด"
        except _TestAssertionFailure as af:
            if tc.todo_reason is not None:
                status = "todo"
                reason = tc.todo_reason
            else:
                status = "fail"
                err_code = af.code
                err_msg = af.message
                diff_obj = af.diff
        except LangError as le:
            if tc.todo_reason is not None:
                status = "todo"
                reason = tc.todo_reason
            else:
                status = "fail"
                err_code = le.code
                err_msg = le.message
        finally:
            if prev_show is not None:
                evaluator.builtins_env.values["แสดง"] = prev_show
            clean_warns = tracker.cleanup_all(evaluator)
            if clean_warns:
                result.cleanup_warnings.extend(clean_warns)

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        captured_output = case_out.getvalue()
        if captured_output:
            reporter.emit_output(test_id, captured_output)

        if status == "pass":
            result.passed += 1
        elif status == "skip":
            result.skipped += 1
        elif status == "todo":
            result.todo += 1
        else:
            result.failed += 1

        rec = TestCaseRecord(
            test_id=test_id,
            file=label,
            name=tc.name_raw,
            status=status,
            duration_ms=elapsed_ms,
            depth=0,
            reason=reason,
            error_code=err_code,
            message=err_msg,
            diff=diff_obj,
            output=captured_output,
            subtests=subtests,
        )
        result.records.append(rec)
        reporter.emit_case(rec)


def _reconstruct_case_record(ev: dict[str, Any]) -> TestCaseRecord:
    raw_subs = ev.get("subtests")
    subs = [_reconstruct_case_record(s) for s in raw_subs] if isinstance(raw_subs, list) else []
    return TestCaseRecord(
        test_id=str(ev.get("test_id", "")),
        file=str(ev.get("file", "")),
        name=str(ev.get("name", "")),
        status=str(ev.get("status", ev.get("event", "fail"))),
        duration_ms=float(ev.get("duration_ms", 0.0)),
        depth=int(ev.get("depth", 0)),
        reason=ev.get("reason"),
        error_code=ev.get("code"),
        message=ev.get("message"),
        diff=ev.get("diff"),
        subtests=subs,
    )


def _ingest_ndjson_stream(
    ndjson_text: str,
    *,
    file_path: Path,
    reporter: BaseReporter,
    result: TestRunResult,
) -> bool:
    """Parse NDJSON lines produced by an isolated worker and replay into ``reporter`` + ``result``.

    Returns True iff a valid ``summary`` event was received.
    """
    saw_summary = False
    for line in ndjson_text.split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = ev.get("event")
        if kind == "file_start":
            reporter.emit_file_start(str(ev.get("file", file_path.as_posix())))
        elif kind == "test_start":
            reporter.emit_test_start(
                str(ev.get("test_id", "")),
                str(ev.get("file", "")),
                str(ev.get("name", "")),
                int(ev.get("depth", 0)),
            )
        elif kind == "output":
            reporter.emit_output(str(ev.get("test_id", "")), str(ev.get("text", "")))
        elif kind == "bail_out":
            result.bailed_out = True
            result.bail_reason = str(ev.get("reason", ""))
            reporter.emit_bail_out(result.bail_reason)
        elif kind in ("pass", "fail", "skip", "compile_error"):
            rec = _reconstruct_case_record(ev)
            result.records.append(rec)
            reporter.emit_case(rec)
        elif kind == "summary":
            saw_summary = True
            result.discovered_tests += int(ev.get("discovered_tests", 0))
            result.selected_tests += int(ev.get("selected_tests", 0))
            result.passed += int(ev.get("passed", 0))
            result.failed += int(ev.get("failed", 0))
            result.skipped += int(ev.get("skipped", 0))
            result.todo += int(ev.get("todo", 0))
            result.compile_errors += int(ev.get("compile_errors", 0))
            if ev.get("only_active"):
                result.only_active = True
            if ev.get("exit_code") == EXIT_TIMEOUT:
                result.timed_out = True
            warns = ev.get("cleanup_warnings")
            if isinstance(warns, list):
                result.cleanup_warnings.extend(warns)
    return saw_summary


def _run_single_file_subinterp(
    file_path: Path,
    *,
    filter_pattern: str | None,
    timeout: float | None,
    reporter: BaseReporter,
    result: TestRunResult,
) -> None:
    """Execute one test file inside a true CPython 3.14+ subinterpreter."""
    import concurrent.interpreters as _interps  # type: ignore[import-not-found]

    src_dir = str(Path(__file__).resolve().parent.parent.parent)
    interp = _interps.create()
    try:
        out_ndjson = interp.call(
            _subinterp_worker_entry,
            src_dir,
            str(file_path),
            filter_pattern,
            timeout,
        )
    except Exception as exc:
        rec = TestCaseRecord(
            test_id=f"{file_path.as_posix()}::<subinterp-error>",
            file=file_path.as_posix(),
            name=f"ข้อผิดพลาด subinterpreter {file_path.name}",
            status="compile_error",
            error_code="THC-OS-SUBINTERP",
            message=str(exc),
        )
        result.compile_errors += 1
        result.records.append(rec)
        reporter.emit_case(rec)
        return
    finally:
        interp.close()

    saw_summary = _ingest_ndjson_stream(
        str(out_ndjson),
        file_path=file_path,
        reporter=reporter,
        result=result,
    )
    if not saw_summary:
        rec = TestCaseRecord(
            test_id=f"{file_path.as_posix()}::<subinterp-no-summary>",
            file=file_path.as_posix(),
            name=f"subinterpreter หยุดก่อนส่งสรุป {file_path.name}",
            status="compile_error",
            error_code="THC-OS-SUBINTERP",
            message="subinterpreter ไม่ส่งเหตุการณ์ summary กลับ",
        )
        result.compile_errors += 1
        result.records.append(rec)
        reporter.emit_case(rec)


def _subinterp_worker_entry(
    src_dir: str,
    file_path_str: str,
    filter_pattern: str | None,
    timeout: float | None,
) -> str:
    """Top-level shareable entrypoint invoked inside ``concurrent.interpreters``."""
    import io as _io
    import sys as _sys
    from pathlib import Path as _Path

    _sys.dont_write_bytecode = True
    if src_dir not in _sys.path:
        _sys.path.insert(0, src_dir)
    from thaicode.testing.reporters import NDJSONReporter as _Rep
    from thaicode.testing.runner import run_test_suite as _run

    buf = _io.StringIO()
    _run(
        [_Path(file_path_str)],
        isolate="eval",
        allow_empty=True,
        filter_pattern=filter_pattern,
        timeout=timeout,
        reporter=_Rep(buf),
    )
    return buf.getvalue()


def _run_single_file_process(
    file_path: Path,
    *,
    filter_pattern: str | None,
    timeout: float | None,
    reporter: BaseReporter,
    result: TestRunResult,
) -> None:
    """Run one test file in an isolated CPython/frozen subprocess (supports hard-kill timeout)."""
    import subprocess  # Lazy import: never executed on Pyodide

    is_frozen = bool(getattr(sys, "frozen", False))
    if is_frozen:
        cmd = [
            sys.executable,
            "test",
            "--isolate=eval",
            "--reporter=ndjson",
            "--allow-empty",
        ]
    else:
        cmd = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "-m",
            "thaicode",
            "test",
            "--isolate=eval",
            "--reporter=ndjson",
            "--allow-empty",
        ]
    if filter_pattern:
        cmd.extend(["--filter", filter_pattern])
    if timeout is not None:
        cmd.extend(["--timeout", str(timeout)])
    cmd.extend(["--", str(file_path)])

    env = dict(os.environ)
    if is_frozen:
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONUTF8", None)
        env.pop("PYTHONIOENCODING", None)
    else:
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        src_dir = str(Path(__file__).resolve().parent.parent.parent)
        existing_pp = env.get("PYTHONPATH", "")
        if src_dir not in existing_pp.split(os.pathsep):
            env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_pp}" if existing_pp else src_dir

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=(timeout + 2.0) if timeout is not None else None,
            env=env,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        result.timed_out = True
        rec = TestCaseRecord(
            test_id=f"{file_path.as_posix()}::<process-timeout>",
            file=file_path.as_posix(),
            name=f"หมดเวลา (OS Process) {file_path.name}",
            status="fail",
            error_code="THC-CLI-TIMEOUT",
            message="โปรเซสทดสอบถูกยุติเนื่องจากเกิน --timeout",
        )
        result.failed += 1
        result.records.append(rec)
        reporter.emit_case(rec)
        return

    saw_summary = _ingest_ndjson_stream(
        proc.stdout,
        file_path=file_path,
        reporter=reporter,
        result=result,
    )

    # Fail-Closed: NEVER swallow child subprocess crash as Exit 0!
    if not saw_summary or proc.returncode not in (EXIT_OK, EXIT_CODE_ERROR, EXIT_PANIC, EXIT_TIMEOUT):
        err_detail = (proc.stderr or "").strip()[:300] or f"subprocess exited with code {proc.returncode}"
        rec = TestCaseRecord(
            test_id=f"{file_path.as_posix()}::<process-crash>",
            file=file_path.as_posix(),
            name=f"โปรเซสย่อยหยุดผิดปกติ {file_path.name}",
            status="compile_error",
            error_code="THC-OS-SUBPROCESS-CRASH",
            message=f"โปรเซสย่อยล้มเหลว (exit={proc.returncode}): {err_detail}",
        )
        result.compile_errors += 1
        result.records.append(rec)
        reporter.emit_case(rec)


def run_test_suite(
    files: list[Path],
    *,
    isolate: str = "eval",
    strict_platform: bool = False,
    allow_empty: bool = False,
    filter_pattern: str | None = None,
    timeout: float | None = None,
    reporter: BaseReporter,
    force_pyodide: bool = False,
) -> tuple[TestRunResult, int | None]:
    """Execute discovered test files and stream events through ``reporter``.

    Returns ``(result, usage_error_code_or_none)``.
    """
    is_pyodide = _IS_PYODIDE or force_pyodide
    effective_backend = isolate
    parallel_jobs = 1
    can_hard_kill = False

    if is_pyodide:
        if isolate != "eval":
            if strict_platform:
                return (
                    TestRunResult(backend="eval", parallel_jobs=1, can_hard_kill=False),
                    EXIT_USAGE_ERROR,
                )
            effective_backend = "eval"
    else:
        if isolate == "process":
            can_hard_kill = True
        elif isolate == "subinterp":
            # Verify subinterpreters availability on CPython 3.14+; fall back cleanly if absent
            try:
                import concurrent.interpreters  # type: ignore[import-not-found]  # noqa: F401
            except ImportError:
                if strict_platform:
                    return (
                        TestRunResult(backend="eval", parallel_jobs=1, can_hard_kill=False),
                        EXIT_USAGE_ERROR,
                    )
                effective_backend = "eval"

    result = TestRunResult(
        backend=effective_backend,
        parallel_jobs=parallel_jobs,
        can_hard_kill=can_hard_kill,
        discovered_files=len(files),
        allow_empty=allow_empty,
    )
    reporter.emit_run_start(
        {
            "backend": effective_backend,
            "parallel_jobs": parallel_jobs,
            "can_hard_kill": can_hard_kill,
            "discovered_files": len(files),
        }
    )

    for fpath in files:
        if result.bailed_out or result.timed_out:
            break
        if effective_backend == "process":
            _run_single_file_process(
                fpath,
                filter_pattern=filter_pattern,
                timeout=timeout,
                reporter=reporter,
                result=result,
            )
        elif effective_backend == "subinterp":
            _run_single_file_subinterp(
                fpath,
                filter_pattern=filter_pattern,
                timeout=timeout,
                reporter=reporter,
                result=result,
            )
        else:
            _run_single_file_eval(
                fpath,
                filter_pattern=filter_pattern,
                timeout=timeout,
                reporter=reporter,
                result=result,
            )

    summary = result.to_summary_dict()
    reporter.emit_summary(summary)
    return result, None
