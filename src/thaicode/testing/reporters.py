"""Reporters for ``thc test``: TAP v14, NDJSON (``thaicode.test.v1``), and Thai Human output."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, TextIO


def escape_tap_description(text: str) -> str:
    """Escape ``\\`` and ``#`` per TAP v14 so URLs/hashes are never misparsed as directives."""
    return text.replace("\\", "\\\\").replace("#", "\\#").replace("\r", " ").replace("\n", " ")


def _yaml_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def format_tap_yaml_block(fields: dict[str, Any], *, depth: int = 0) -> str:
    """Format a TAP v14 YAML diagnostic block indented by ``depth*4 + 2`` spaces."""
    pad = " " * (depth * 4 + 2)
    lines = [f"{pad}---"]
    for key, val in fields.items():
        if val is None:
            continue
        if isinstance(val, (dict, list)):
            encoded = json.dumps(val, ensure_ascii=False)
            lines.append(f"{pad}{key}: {encoded}")
        else:
            lines.append(f"{pad}{key}: {_yaml_scalar(val)}")
    lines.append(f"{pad}...")
    return "\n".join(lines) + "\n"


@dataclass(slots=True)
class TestCaseRecord:
    """Recorded execution result of one test or subtest."""

    test_id: str
    file: str
    name: str
    status: str  # "pass" | "fail" | "skip" | "todo" | "compile_error"
    duration_ms: float = 0.0
    depth: int = 0
    reason: str | None = None
    error_code: str | None = None
    message: str | None = None
    diff: dict[str, Any] | None = None
    output: str = ""
    subtests: list[TestCaseRecord] = field(default_factory=list)


class BaseReporter:
    """Streaming event interface shared by Human, TAP v14, and NDJSON reporters."""

    def __init__(self, stream: TextIO) -> None:
        self.stream: TextIO = stream

    def emit_run_start(self, payload: dict[str, Any]) -> None: ...
    def emit_file_start(self, file: str) -> None: ...
    def emit_test_start(self, test_id: str, file: str, name: str, depth: int = 0) -> None: ...
    def emit_output(self, test_id: str, text: str) -> None: ...
    def emit_case(self, rec: TestCaseRecord) -> None: ...
    def emit_bail_out(self, reason: str) -> None: ...
    def emit_summary(self, summary: dict[str, Any]) -> None: ...


class NDJSONReporter(BaseReporter):
    """Streaming NDJSON (``thaicode.test.v1``): one UTF-8 No-BOM JSON object per line."""

    SCHEMA: str = "thaicode.test.v1"

    def _write(self, obj: dict[str, Any]) -> None:
        line = json.dumps({"schema": self.SCHEMA, **obj}, ensure_ascii=False, allow_nan=False)
        self.stream.write(line + "\n")
        self.stream.flush()

    def emit_run_start(self, payload: dict[str, Any]) -> None:
        self._write({"event": "run_start", **payload})

    def emit_file_start(self, file: str) -> None:
        self._write({"event": "file_start", "file": file})

    def emit_test_start(self, test_id: str, file: str, name: str, depth: int = 0) -> None:
        self._write({"event": "test_start", "test_id": test_id, "file": file, "name": name, "depth": depth})

    def emit_output(self, test_id: str, text: str) -> None:
        if text:
            self._write({"event": "output", "test_id": test_id, "text": text})

    def _serialize_case(self, rec: TestCaseRecord) -> dict[str, Any]:
        ev = "fail" if rec.status == "fail" else (
            "compile_error" if rec.status == "compile_error" else (
                "skip" if rec.status in ("skip", "todo") else "pass"
            )
        )
        payload: dict[str, Any] = {
            "event": ev,
            "test_id": rec.test_id,
            "file": rec.file,
            "name": rec.name,
            "status": rec.status,
            "depth": rec.depth,
            "duration_ms": round(rec.duration_ms, 3),
        }
        if rec.reason is not None:
            payload["reason"] = rec.reason
        if rec.error_code is not None:
            payload["code"] = rec.error_code
        if rec.message is not None:
            payload["message"] = rec.message
        if rec.diff is not None:
            payload["diff"] = rec.diff
        if rec.subtests:
            payload["subtests"] = [self._serialize_case(sub) for sub in rec.subtests]
        return payload

    def emit_case(self, rec: TestCaseRecord) -> None:
        self._write(self._serialize_case(rec))

    def emit_bail_out(self, reason: str) -> None:
        self._write({"event": "bail_out", "reason": reason})

    def emit_summary(self, summary: dict[str, Any]) -> None:
        self._write({"event": "summary", **summary})


class TAPv14Reporter(BaseReporter):
    """TAP version 14 reporter (UTF-8, 4-space subtest indent, 2-space YAML indent)."""

    def __init__(self, stream: TextIO) -> None:
        super().__init__(stream)
        self._top_index: int = 0
        self._started: bool = False
        self._bailed: bool = False

    def emit_run_start(self, payload: dict[str, Any]) -> None:
        _ = payload
        if not self._started:
            self.stream.write("TAP version 14\n")
            self.stream.flush()
            self._started = True

    def emit_file_start(self, file: str) -> None:
        self.stream.write(f"# file: {file}\n")
        self.stream.flush()

    def emit_output(self, test_id: str, text: str) -> None:
        _ = test_id
        for line in text.splitlines():
            self.stream.write(f"# {line}\n")
        self.stream.flush()

    def _emit_record_tree(self, rec: TestCaseRecord, index: int, depth: int) -> None:
        indent = " " * (depth * 4)
        if rec.subtests:
            self.stream.write(f"{indent}# Subtest: {escape_tap_description(rec.name)}\n")
            for sub_i, sub in enumerate(rec.subtests, start=1):
                self._emit_record_tree(sub, sub_i, depth + 1)
            sub_indent = " " * ((depth + 1) * 4)
            self.stream.write(f"{sub_indent}1..{len(rec.subtests)}\n")

        desc = escape_tap_description(rec.name)
        if rec.status == "pass":
            line = f"{indent}ok {index} - {desc}\n"
        elif rec.status == "skip":
            reason = f" {rec.reason}" if rec.reason else ""
            line = f"{indent}ok {index} - {desc} # SKIP{reason}\n"
        elif rec.status == "todo":
            reason = f" {rec.reason}" if rec.reason else ""
            line = f"{indent}not ok {index} - {desc} # TODO{reason}\n"
        else:
            line = f"{indent}not ok {index} - {desc}\n"

        self.stream.write(line)
        if rec.status in ("fail", "compile_error"):
            yaml_fields: dict[str, Any] = {
                "code": rec.error_code or "E652",
                "message": rec.message or "การทดสอบไม่ผ่าน",
                "severity": "fail",
            }
            if rec.diff is not None:
                yaml_fields["diff"] = rec.diff
            self.stream.write(format_tap_yaml_block(yaml_fields, depth=depth))
        self.stream.flush()

    def emit_case(self, rec: TestCaseRecord) -> None:
        if rec.depth > 0:
            # Subtests are rendered inside their parent record tree
            return
        self._top_index += 1
        self._emit_record_tree(rec, self._top_index, 0)

    def emit_bail_out(self, reason: str) -> None:
        self._bailed = True
        safe_reason = reason.replace("\r", " ").replace("\n", " ")
        self.stream.write(f"Bail out! {safe_reason}\n")
        self.stream.flush()

    def emit_summary(self, summary: dict[str, Any]) -> None:
        if not self._bailed:
            self.stream.write(f"1..{self._top_index}\n")
        self.stream.write(
            f"# summary: passed={summary['passed']} failed={summary['failed']} "
            f"skipped={summary['skipped']} todo={summary['todo']} exit_code={summary['exit_code']}\n"
        )
        self.stream.flush()


class HumanReporter(BaseReporter):
    """Readable Thai summary reporter for interactive terminal usage."""

    def emit_file_start(self, file: str) -> None:
        self.stream.write(f"ไฟล์ทดสอบ: {file}\n")
        self.stream.flush()

    def emit_case(self, rec: TestCaseRecord) -> None:
        pad = "  " * (rec.depth + 1)
        badge = {
            "pass": "[ผ่าน]",
            "skip": "[ข้าม]",
            "todo": "[รอทำ]",
            "fail": "[ตก]",
            "compile_error": "[คอมไพล์ผิดพลาด]",
        }.get(rec.status, f"[{rec.status}]")
        line = f"{pad}{badge} {rec.name} ({rec.duration_ms:.1f} ms)\n"
        self.stream.write(line)
        if rec.message and rec.status in ("fail", "compile_error"):
            self.stream.write(f"{pad}  สาเหตุ: {rec.message}\n")
        for sub in rec.subtests:
            self.emit_case(sub)
        self.stream.flush()

    def emit_bail_out(self, reason: str) -> None:
        self.stream.write(f"ยุติการทดสอบฉุกเฉิน (Bail out!): {reason}\n")
        self.stream.flush()

    def emit_summary(self, summary: dict[str, Any]) -> None:
        self.stream.write(
            f"\nสรุปผลการทดสอบ: ผ่าน {summary['passed']} | ตก {summary['failed']} | "
            f"ข้าม {summary['skipped']} | รอทำ {summary['todo']} "
            f"(เลือก {summary['selected_tests']}/{summary['discovered_tests']} รายการ, Exit {summary['exit_code']})\n"
        )
        self.stream.flush()
