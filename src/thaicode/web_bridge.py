"""Structured JSON web bridge for ThaiCode v0.6.0 Static Web Playground (Pyodide).

Executes ThaiCode source in Clean State per run across all 5 pipeline stages:
1. UTF-8 / Lexer
2. Parser & AST
3. Static Lexical Resolver (collecting all static errors)
4. Module System & Thai Standard Library (bound to virtual ``/workspace``)
5. Evaluator behind the Exception Firewall

Captures ``stdout`` / ``stderr`` via ``io.StringIO`` (avoiding Pyodide stdout flush
issues) and returns structured JSON including code-point highlight ranges for
XSS-safe DOM ``<mark>`` rendering and ``/workspace`` virtual file listings.
"""

from __future__ import annotations

import importlib
import io
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from thaicode.diagnostics import (
    _BIDI_RENDER_STRIP,
    EXIT_INTERNAL_ERROR,
    EXIT_OK,
    EXIT_RUNTIME_ERROR,
    LangError,
    _split_source_lines,
)
from thaicode.evaluator import MAX_CALL_DEPTH, Evaluator
from thaicode.module_loader import ModuleRegistry
from thaicode.parser import parse_source
from thaicode.resolver import resolve_collecting
from thaicode.stdlib import LocalTextFileAdapter, build_stdlib_modules
from thaicode.text_width import DEFAULT_TAB_WIDTH
from thaicode.tokens import SourceSpan

DEFAULT_WORKSPACE_DIR: str = "/workspace"
DEFAULT_PLAYGROUND_FILENAME: str = "<playground>.thc"
MAX_PREVIEW_CHARS: int = 4096


def _extract_line_and_highlight(
    source_text: str,
    span: SourceSpan,
) -> tuple[str, int, int]:
    """Extract sanitized display line and 0-based code-point ``[start, end)`` range.

    Strips Bidi spoofing controls while adjusting code-point offsets so DOM ``<mark>``
    highlighting never drifts relative to ``SourceSpan.col`` / ``end_col``.
    Replaces ``U+2028`` / ``U+2029`` with a single space to preserve length.
    """
    lines = _split_source_lines(source_text)
    if 1 <= span.line <= len(lines):
        raw_line = lines[span.line - 1]
    else:
        raw_line = ""

    raw_len = len(raw_line)
    raw_start = max(0, min(raw_len, span.col - 1))
    raw_end = max(raw_start, min(raw_len, span.end_col - 1))

    cleaned: list[str] = []
    # Map each raw code-point boundary [0..raw_len] to its index in cleaned text.
    boundary_map: list[int] = [0] * (raw_len + 1)
    out_idx = 0
    for idx, ch in enumerate(raw_line):
        boundary_map[idx] = out_idx
        if ch in _BIDI_RENDER_STRIP:
            continue
        if ch in {"\u2028", "\u2029"}:
            cleaned.append(" ")
            out_idx += 1
        else:
            cleaned.append(ch)
            out_idx += 1
    boundary_map[raw_len] = out_idx

    clean_line = "".join(cleaned)
    hl_start = boundary_map[raw_start]
    hl_end = boundary_map[raw_end]
    return clean_line, hl_start, hl_end


def _serialize_span(
    source_text: str,
    span: SourceSpan,
    *,
    label: str | None = None,
) -> dict[str, Any]:
    """Serialize a ``SourceSpan`` with sanitized line and code-point highlight bounds."""
    source_line, hl_start, hl_end = _extract_line_and_highlight(source_text, span)
    data: dict[str, Any] = {
        "line": span.line,
        "col": span.col,
        "end_col": span.end_col,
        "display_col": span.display_col,
        "display_end_col": span.display_end_col,
        "source_line": source_line,
        "highlight_start": hl_start,
        "highlight_end": hl_end,
    }
    if label is not None:
        data["label"] = label
    return data


def _serialize_lang_error(
    err: LangError,
    *,
    fallback_source: str,
    fallback_filename: str,
    tab_width: int,
) -> dict[str, Any]:
    """Convert a ``LangError`` into a structured JSON-ready diagnostic dictionary."""
    effective_source = err.source_text if err.source_text is not None else fallback_source
    effective_filename = (
        err.source_filename if err.source_filename is not None else fallback_filename
    )
    primary = _serialize_span(effective_source, err.span)

    secondary: dict[str, Any] | None = None
    if err.secondary_span is not None:
        sec_source = (
            err.secondary_source_text
            if err.secondary_source_text is not None
            else effective_source
        )
        secondary = _serialize_span(
            sec_source,
            err.secondary_span,
            label=err.secondary_label,
        )
        if err.secondary_filename is not None:
            secondary["filename"] = err.secondary_filename

    return {
        "code": err.code,
        "phase": err.phase,
        "filename": effective_filename,
        "message": err.message,
        "hint": err.hint,
        "line": primary["line"],
        "col": primary["col"],
        "end_col": primary["end_col"],
        "display_col": primary["display_col"],
        "display_end_col": primary["display_end_col"],
        "source_line": primary["source_line"],
        "highlight_start": primary["highlight_start"],
        "highlight_end": primary["highlight_end"],
        "formatted": err.format_for_user(
            fallback_source,
            filename=fallback_filename,
            tab_width=tab_width,
        ),
        "secondary": secondary,
    }


def _ensure_workspace(workspace_dir: str | Path) -> Path:
    ws_path = Path(workspace_dir)
    ws_path.mkdir(parents=True, exist_ok=True)
    return ws_path.resolve(strict=True)


def list_workspace_files(
    workspace_dir: str | Path = DEFAULT_WORKSPACE_DIR,
    *,
    max_preview_chars: int = MAX_PREVIEW_CHARS,
) -> list[dict[str, Any]]:
    """List regular files inside ``workspace_dir`` sorted by POSIX relative path."""
    root = _ensure_workspace(workspace_dir)
    entries: list[tuple[str, Path]] = []

    for item in root.rglob("*"):
        try:
            if item.is_symlink() or not item.is_file():
                continue
            resolved = item.resolve(strict=True)
            if not resolved.is_relative_to(root):
                continue
            rel_posix = resolved.relative_to(root).as_posix()
            entries.append((rel_posix, resolved))
        except OSError:
            continue

    entries.sort(key=lambda pair: pair[0])

    result: list[dict[str, Any]] = []
    for rel_posix, file_path in entries:
        try:
            size = file_path.stat().st_size
            raw_bytes = file_path.read_bytes()
        except OSError:
            continue

        try:
            text = raw_bytes.decode("utf-8-sig")
            is_utf8 = True
            truncated = len(text) > max_preview_chars
            preview = text[:max_preview_chars]
        except UnicodeDecodeError:
            is_utf8 = False
            truncated = False
            preview = ""

        result.append(
            {
                "path": rel_posix,
                "size": size,
                "preview": preview,
                "truncated": truncated,
                "is_utf8": is_utf8,
            }
        )
    return result


def list_workspace_files_json(
    workspace_dir: str | Path = DEFAULT_WORKSPACE_DIR,
    *,
    max_preview_chars: int = MAX_PREVIEW_CHARS,
) -> str:
    """Return ``list_workspace_files()`` serialized as UTF-8 JSON."""
    payload = {
        "ok": True,
        "workspace_files": list_workspace_files(
            workspace_dir,
            max_preview_chars=max_preview_chars,
        ),
    }
    return json.dumps(payload, ensure_ascii=False)


def read_workspace_file(
    rel_path: str,
    *,
    workspace_dir: str | Path = DEFAULT_WORKSPACE_DIR,
) -> dict[str, Any]:
    """Read a UTF-8 file safely from ``workspace_dir`` via ``LocalTextFileAdapter``."""
    root = _ensure_workspace(workspace_dir)
    adapter = LocalTextFileAdapter(root)
    dummy_span = SourceSpan(0, 0, 1, 1, 1, 1, 1)
    try:
        target, rel_posix = adapter.resolve_safe_path(
            rel_path,
            must_exist=True,
            span=dummy_span,
        )
        content = adapter.read_text(rel_path, strip_bom=True, span=dummy_span)
        size = target.stat().st_size
        return {
            "ok": True,
            "path": rel_posix,
            "size": size,
            "content": content,
        }
    except LangError as err:
        return {
            "ok": False,
            "path": rel_path,
            "error": err.message,
            "code": err.code,
        }
    except OSError as exc:
        return {
            "ok": False,
            "path": rel_path,
            "error": exc.strerror or str(exc),
            "code": "E502",
        }


def read_workspace_file_json(
    rel_path: str,
    *,
    workspace_dir: str | Path = DEFAULT_WORKSPACE_DIR,
) -> str:
    """Return ``read_workspace_file()`` serialized as UTF-8 JSON."""
    return json.dumps(
        read_workspace_file(rel_path, workspace_dir=workspace_dir),
        ensure_ascii=False,
    )


def clear_workspace(
    workspace_dir: str | Path = DEFAULT_WORKSPACE_DIR,
) -> dict[str, Any]:
    """Remove all files and subdirectories inside ``workspace_dir`` while keeping the root."""
    root = _ensure_workspace(workspace_dir)
    removed = 0
    for child in list(root.iterdir()):
        try:
            if child.is_symlink() or child.is_file():
                child.unlink()
                removed += 1
            elif child.is_dir():
                shutil.rmtree(child)
                removed += 1
        except OSError:
            continue
    return {
        "ok": True,
        "removed": removed,
        "workspace_files": list_workspace_files(root),
    }


def clear_workspace_json(
    workspace_dir: str | Path = DEFAULT_WORKSPACE_DIR,
) -> str:
    """Return ``clear_workspace()`` serialized as UTF-8 JSON."""
    return json.dumps(clear_workspace(workspace_dir), ensure_ascii=False)


def run_web_source_dict(
    source: str,
    *,
    filename: str = DEFAULT_PLAYGROUND_FILENAME,
    workspace_dir: str | Path = DEFAULT_WORKSPACE_DIR,
    tab_width: int = DEFAULT_TAB_WIDTH,
    max_call_depth: int = MAX_CALL_DEPTH,
) -> dict[str, Any]:
    """Run ThaiCode ``source`` in Clean State and return a structured result dictionary."""
    started = time.perf_counter()
    ws_root = _ensure_workspace(workspace_dir)

    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    diagnostics: list[dict[str, Any]] = []
    exit_code: int = EXIT_OK
    interrupted: bool = False

    try:
        program = parse_source(
            source,
            filename=filename,
            tab_width=tab_width,
        )
        locals_map, resolve_errors = resolve_collecting(program)
        if resolve_errors:
            for err in resolve_errors:
                diag = _serialize_lang_error(
                    err,
                    fallback_source=source,
                    fallback_filename=filename,
                    tab_width=tab_width,
                )
                diagnostics.append(diag)
                stderr_buf.write(f"{diag['formatted']}\n")
            exit_code = resolve_errors[0].exit_code
        else:
            from thaicode.runtime_types import ResourceArena

            arena = ResourceArena()
            ev_holder: list[Evaluator] = []

            def _invoke(callee: Any, args: list[Any], span: Any) -> Any:
                return ev_holder[0].invoke_callable(callee, args, span)

            registry = ModuleRegistry(
                project_root=ws_root,
                builtin_modules=build_stdlib_modules(
                    ws_root,
                    arena=arena,
                    invoke_fn=_invoke,
                ),
            )
            evaluator = Evaluator(
                output=stdout_buf,
                is_repl=False,
                max_call_depth=max_call_depth,
                project_root=ws_root,
                module_registry=registry,
                current_file=None,
                tab_width=tab_width,
            )
            evaluator.arena = arena
            ev_holder.append(evaluator)
            evaluator.evaluate(program, locals_map=locals_map, current_file=None)
            exit_code = EXIT_OK
    except LangError as err:
        diag = _serialize_lang_error(
            err,
            fallback_source=source,
            fallback_filename=filename,
            tab_width=tab_width,
        )
        diagnostics.append(diag)
        stderr_buf.write(f"{diag['formatted']}\n")
        exit_code = err.exit_code
    except KeyboardInterrupt:
        interrupted = True
        exit_code = EXIT_RUNTIME_ERROR
        stderr_buf.write(
            "ยกเลิกการทำงาน (หยุดการทำงานด้วยตนเองหรือเกินเวลาที่กำหนด)\n"
        )
    except Exception:  # noqa: BLE001 — Exception Firewall (never leak Python traceback)
        exit_code = EXIT_INTERNAL_ERROR
        msg = "เกิดข้อผิดพลาดที่ไม่คาดคิดระหว่างการทำงานของตัวแปลภาษา"
        hint = "ตรวจสอบโค้ดต้นฉบับหรือลองรันใหม่อีกครั้ง หากยังพบปัญหาโปรดรายงานผู้พัฒนา"
        formatted = (
            f"ข้อผิดพลาดภายในระบบ [INTERNAL 70 / THC-INT-001]: {msg}\n"
            f"  คำแนะนำ: {hint}"
        )
        stderr_buf.write(f"{formatted}\n")
        diagnostics.append(
            {
                "code": "THC-INT-001",
                "phase": "INTERNAL",
                "filename": filename,
                "message": msg,
                "hint": hint,
                "line": 1,
                "col": 1,
                "end_col": 1,
                "display_col": 1,
                "display_end_col": 1,
                "source_line": "",
                "highlight_start": 0,
                "highlight_end": 0,
                "formatted": formatted,
                "secondary": None,
            }
        )

    duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
    workspace_files = list_workspace_files(ws_root)

    return {
        "ok": exit_code == EXIT_OK and not interrupted,
        "exit_code": exit_code,
        "stdout": stdout_buf.getvalue(),
        "stderr": stderr_buf.getvalue(),
        "interrupted": interrupted,
        "duration_ms": duration_ms,
        "diagnostics": diagnostics,
        "workspace_files": workspace_files,
    }


def run_web_source(
    source: str,
    *,
    filename: str = DEFAULT_PLAYGROUND_FILENAME,
    workspace_dir: str | Path = DEFAULT_WORKSPACE_DIR,
    tab_width: int = DEFAULT_TAB_WIDTH,
    max_call_depth: int = MAX_CALL_DEPTH,
) -> str:
    """Run ThaiCode ``source`` in Clean State and return a UTF-8 JSON string."""
    result = run_web_source_dict(
        source,
        filename=filename,
        workspace_dir=workspace_dir,
        tab_width=tab_width,
        max_call_depth=max_call_depth,
    )
    return json.dumps(result, ensure_ascii=False)


def probe_host_capabilities() -> dict[str, Any]:
    """Read-only PoC probe for upcoming v1.1.0 HostCapabilities (does not alter lang_spec v1.0.0)."""
    is_emscripten = sys.platform == "emscripten"
    sqlite_available = False
    sqlite_version: str | None = None
    sqlite_memory_ok = False
    sqlite_error: str | None = None

    try:
        sqlite3 = importlib.import_module("sqlite3")

        sqlite_available = True
        sqlite_version = sqlite3.sqlite_version
        conn = sqlite3.connect(":memory:", autocommit=True, detect_types=0, check_same_thread=True)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("CREATE TABLE _probe (id INTEGER PRIMARY KEY, txt TEXT)")
            conn.execute("INSERT INTO _probe (id, txt) VALUES (?, ?)", (1, "ไทยโค้ด"))
            conn.execute("COMMIT")
            row = conn.execute("SELECT txt FROM _probe WHERE id = ?", (1,)).fetchone()
            sqlite_memory_ok = row == ("ไทยโค้ด",)
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        sqlite_error = f"{type(exc).__name__}: {exc}"

    return {
        "ok": True,
        "platform": sys.platform,
        "is_emscripten": is_emscripten,
        "python_version": sys.version.split()[0],
        "sqlite3_available": sqlite_available,
        "sqlite_version": sqlite_version,
        "sqlite_memory_ok": sqlite_memory_ok,
        "sqlite_error": sqlite_error,
        "http_supported": not is_emscripten,
        "lang_spec_v1_modules_unchanged": True,
    }


def probe_host_capabilities_json() -> str:
    """Return ``probe_host_capabilities()`` serialized as UTF-8 JSON."""
    return json.dumps(probe_host_capabilities(), ensure_ascii=False)


def format_web_source_json(
    source: str,
    *,
    max_width: int = 80,
    filename: str = DEFAULT_PLAYGROUND_FILENAME,
) -> str:
    """Format ThaiCode source in-browser (Pyodide-safe) behind the Exception Firewall."""
    from thaicode.formatter import format_source

    try:
        res = format_source(source, max_width=max_width, eol_mode="lf", filename=filename)
        return json.dumps(
            {
                "ok": True,
                "exit_code": EXIT_OK,
                "changed": res.changed,
                "formatted": res.formatted,
                "diagnostics": [],
            },
            ensure_ascii=False,
        )
    except LangError as exc:
        return json.dumps(
            {
                "ok": False,
                "exit_code": exc.exit_code,
                "changed": False,
                "formatted": source,
                "diagnostics": [exc.to_cli_diagnostic(source, fallback_filename=filename)],
            },
            ensure_ascii=False,
        )
    except KeyboardInterrupt:
        return json.dumps(
            {
                "ok": False,
                "exit_code": EXIT_RUNTIME_ERROR,
                "changed": False,
                "formatted": source,
                "diagnostics": [
                    {
                        "code": "THC-CLI-INTERRUPTED",
                        "stage": "cli",
                        "message": "การจัดรูปแบบถูกขัดจังหวะโดยผู้ใช้",
                        "file": filename,
                    }
                ],
            },
            ensure_ascii=False,
        )
    except Exception as exc:  # noqa: BLE001
        return json.dumps(
            {
                "ok": False,
                "exit_code": EXIT_INTERNAL_ERROR,
                "changed": False,
                "formatted": source,
                "diagnostics": [
                    {
                        "code": "THC-INT-WEB-FMT",
                        "stage": "internal",
                        "message": f"{type(exc).__name__}: {exc}",
                        "file": filename,
                    }
                ],
            },
            ensure_ascii=False,
        )


def run_web_tests_json(
    source: str,
    *,
    filename: str = "playground_test.thc",
    workspace_dir: str | Path = DEFAULT_WORKSPACE_DIR,
) -> str:
    """Run ``thc test`` strictly in Pyodide-safe single-thread ``eval`` mode behind Exception Firewall."""
    from thaicode.testing import NDJSONReporter, run_test_suite

    try:
        if any(0xD800 <= ord(ch) <= 0xDFFF for ch in source):
            raise UnicodeEncodeError("utf-8", source, 0, 1, "lone surrogate not allowed")
        ws = _ensure_workspace(workspace_dir)
        safe_name = Path(filename).name
        if not safe_name.endswith(".thc"):
            safe_name = f"{safe_name}.thc"
        test_file = ws / safe_name
        test_file.write_text(source, encoding="utf-8", newline="")

        stream = io.StringIO()
        reporter = NDJSONReporter(stream)
        res, _ = run_test_suite(
            [test_file],
            isolate="eval",
            strict_platform=False,
            allow_empty=False,
            reporter=reporter,
            force_pyodide=(sys.platform == "emscripten"),
        )
        events = [json.loads(ln) for ln in stream.getvalue().split("\n") if ln.strip()]
        return json.dumps(
            {
                "ok": res.compute_exit_code() == EXIT_OK,
                "exit_code": res.compute_exit_code(),
                "backend": "eval",
                "parallel_jobs": 1,
                "can_hard_kill": False,
                "summary": res.to_summary_dict(),
                "events": events,
            },
            ensure_ascii=False,
        )
    except KeyboardInterrupt:
        return json.dumps(
            {
                "ok": False,
                "exit_code": EXIT_RUNTIME_ERROR,
                "backend": "eval",
                "parallel_jobs": 1,
                "can_hard_kill": False,
                "summary": None,
                "events": [],
                "diagnostics": [
                    {
                        "code": "THC-CLI-INTERRUPTED",
                        "stage": "cli",
                        "message": "การรันเทสต์ถูกขัดจังหวะโดยผู้ใช้",
                        "file": filename,
                    }
                ],
            },
            ensure_ascii=False,
        )
    except Exception as exc:  # noqa: BLE001
        return json.dumps(
            {
                "ok": False,
                "exit_code": EXIT_INTERNAL_ERROR,
                "backend": "eval",
                "parallel_jobs": 1,
                "can_hard_kill": False,
                "summary": None,
                "events": [],
                "diagnostics": [
                    {
                        "code": "THC-INT-WEB-TEST",
                        "stage": "internal",
                        "message": f"{type(exc).__name__}: {exc}",
                        "file": filename,
                    }
                ],
            },
            ensure_ascii=False,
        )


__all__ = [
    "DEFAULT_PLAYGROUND_FILENAME",
    "DEFAULT_WORKSPACE_DIR",
    "MAX_PREVIEW_CHARS",
    "clear_workspace",
    "clear_workspace_json",
    "format_web_source_json",
    "list_workspace_files",
    "list_workspace_files_json",
    "probe_host_capabilities",
    "probe_host_capabilities_json",
    "read_workspace_file",
    "read_workspace_file_json",
    "run_web_source",
    "run_web_source_dict",
    "run_web_tests_json",
]
