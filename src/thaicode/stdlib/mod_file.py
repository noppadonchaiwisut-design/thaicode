"""Built-in standard library module ``มาตรฐาน/ไฟล์`` (Safe UTF-8 Text File I/O).

Implements ThaiCode v0.4 Spec Section 3.1 with 5 exported functions:
- ``ตรวจเส้นทางปลอดภัย(เส้นทาง [, ตัวเลือก])``
- ``มีไฟล์(เส้นทาง)``
- ``อ่านข้อความ(เส้นทาง [, ตัวเลือก])``
- ``เขียนข้อความ(เส้นทาง, เนื้อหา [, ตัวเลือก])``
- ``ต่อท้ายข้อความ(เส้นทาง, เนื้อหา [, ตัวเลือก])``
"""

from __future__ import annotations

from typing import Any

from thaicode.diagnostics import make_e501, make_e507
from thaicode.environment import BuiltinFunction, ThaiCodeModule, type_name_th
from thaicode.stdlib.fs_adapter import TextFileAdapter
from thaicode.stdlib.options import extract_options, opt_bool, opt_str
from thaicode.tokens import SourceSpan

MODULE_NAME_FILE: str = "มาตรฐาน/ไฟล์"

_OPTS_SAFE_PATH: frozenset[str] = frozenset({"โฟลเดอร์ฐาน", "ต้องมีอยู่แล้ว"})
_OPTS_READ_TEXT: frozenset[str] = frozenset({"ล้าง_BOM"})
_OPTS_WRITE_TEXT: frozenset[str] = frozenset({"เขียนทับ", "สร้างโฟลเดอร์"})
_OPTS_APPEND_TEXT: frozenset[str] = frozenset({"สร้างใหม่ถ้าไม่มี"})


def _require_path_str(val: Any, *, fn_name: str, span: SourceSpan) -> str:
    if not isinstance(val, str):
        raise make_e501(
            path=str(val),
            reason_th=(
                f'เส้นทางไฟล์ของฟังก์ชัน "{fn_name}" ต้องเป็นชนิด "ข้อความ" '
                f'แต่ได้รับชนิด "{type_name_th(val)}"'
            ),
            span=span,
            internal_ctx={
                "rule": "file_path_not_str",
                "fn": fn_name,
                "actual_type": type_name_th(val),
            },
        )
    return val


def _require_content_str(val: Any, *, fn_name: str, span: SourceSpan) -> str:
    if not isinstance(val, str):
        raise make_e507(
            reason_th=(
                f'เนื้อหาที่ส่งให้ฟังก์ชัน "{fn_name}" ต้องเป็นชนิด "ข้อความ" '
                f'แต่ได้รับชนิด "{type_name_th(val)}"'
            ),
            span=span,
            hint_override="แปลงค่าเป็นข้อความด้วยฟังก์ชัน ข้อความ(...) ก่อนเขียนลงไฟล์",
            internal_ctx={
                "rule": "file_content_not_str",
                "fn": fn_name,
                "actual_type": type_name_th(val),
            },
        )
    return val


def create_file_module(adapter: TextFileAdapter) -> ThaiCodeModule:
    """Create the immutable ``มาตรฐาน/ไฟล์`` module bound to ``adapter``."""

    def _fn_safe_path(args: list[Any], span: SourceSpan) -> str:
        raw_path = _require_path_str(args[0], fn_name="ตรวจเส้นทางปลอดภัย", span=span)
        opts = extract_options(
            args,
            1,
            fn_name="ตรวจเส้นทางปลอดภัย",
            allowed_keys=_OPTS_SAFE_PATH,
            span=span,
        )
        base_subpath = opt_str(
            opts,
            "โฟลเดอร์ฐาน",
            None,
            fn_name="ตรวจเส้นทางปลอดภัย",
            span=span,
            allow_none=True,
        )
        must_exist = opt_bool(
            opts,
            "ต้องมีอยู่แล้ว",
            False,
            fn_name="ตรวจเส้นทางปลอดภัย",
            span=span,
        )
        _, rel_posix = adapter.resolve_safe_path(
            raw_path,
            base_subpath=base_subpath,
            must_exist=must_exist,
            span=span,
        )
        return rel_posix

    def _fn_file_exists(args: list[Any], span: SourceSpan) -> bool:
        raw_path = _require_path_str(args[0], fn_name="มีไฟล์", span=span)
        return adapter.file_exists(raw_path, span=span)

    def _fn_read_text(args: list[Any], span: SourceSpan) -> str:
        raw_path = _require_path_str(args[0], fn_name="อ่านข้อความ", span=span)
        opts = extract_options(
            args,
            1,
            fn_name="อ่านข้อความ",
            allowed_keys=_OPTS_READ_TEXT,
            span=span,
        )
        strip_bom = opt_bool(
            opts,
            "ล้าง_BOM",
            True,
            fn_name="อ่านข้อความ",
            span=span,
        )
        return adapter.read_text(raw_path, strip_bom=strip_bom, span=span)

    def _fn_write_text(args: list[Any], span: SourceSpan) -> str:
        raw_path = _require_path_str(args[0], fn_name="เขียนข้อความ", span=span)
        content = _require_content_str(args[1], fn_name="เขียนข้อความ", span=span)
        opts = extract_options(
            args,
            2,
            fn_name="เขียนข้อความ",
            allowed_keys=_OPTS_WRITE_TEXT,
            span=span,
        )
        overwrite = opt_bool(
            opts,
            "เขียนทับ",
            False,
            fn_name="เขียนข้อความ",
            span=span,
        )
        create_dirs = opt_bool(
            opts,
            "สร้างโฟลเดอร์",
            False,
            fn_name="เขียนข้อความ",
            span=span,
        )
        return adapter.write_text(
            raw_path,
            content,
            overwrite=overwrite,
            create_dirs=create_dirs,
            span=span,
        )

    def _fn_append_text(args: list[Any], span: SourceSpan) -> str:
        raw_path = _require_path_str(args[0], fn_name="ต่อท้ายข้อความ", span=span)
        content = _require_content_str(args[1], fn_name="ต่อท้ายข้อความ", span=span)
        opts = extract_options(
            args,
            2,
            fn_name="ต่อท้ายข้อความ",
            allowed_keys=_OPTS_APPEND_TEXT,
            span=span,
        )
        create_if_missing = opt_bool(
            opts,
            "สร้างใหม่ถ้าไม่มี",
            True,
            fn_name="ต่อท้ายข้อความ",
            span=span,
        )
        return adapter.append_text(
            raw_path,
            content,
            create_if_missing=create_if_missing,
            span=span,
        )

    exports = {
        "ตรวจเส้นทางปลอดภัย": BuiltinFunction(
            "ตรวจเส้นทางปลอดภัย",
            None,
            _fn_safe_path,
            min_arity=1,
            max_arity=2,
        ),
        "มีไฟล์": BuiltinFunction("มีไฟล์", 1, _fn_file_exists),
        "อ่านข้อความ": BuiltinFunction(
            "อ่านข้อความ",
            None,
            _fn_read_text,
            min_arity=1,
            max_arity=2,
        ),
        "เขียนข้อความ": BuiltinFunction(
            "เขียนข้อความ",
            None,
            _fn_write_text,
            min_arity=2,
            max_arity=3,
        ),
        "ต่อท้ายข้อความ": BuiltinFunction(
            "ต่อท้ายข้อความ",
            None,
            _fn_append_text,
            min_arity=2,
            max_arity=3,
        ),
    }
    return ThaiCodeModule(name=MODULE_NAME_FILE, exports=exports, path=MODULE_NAME_FILE)
