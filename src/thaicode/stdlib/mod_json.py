"""Built-in standard library module ``มาตรฐาน/JSON`` (RFC 8259 Strict JSON).

Implements ThaiCode v0.4 Spec Section 3.2 with 4 exported functions:
- ``แปลงเป็น_JSON(ข้อมูล [, ตัวเลือก])``
- ``อ่าน_JSON(ข้อความ_JSON [, ตัวเลือก])``
- ``อ่านไฟล์_JSON(เส้นทาง [, ตัวเลือก])``
- ``เขียนไฟล์_JSON(เส้นทาง, ข้อมูล [, ตัวเลือก])``
"""

from __future__ import annotations

import json
import math
from typing import Any

from thaicode.diagnostics import LangStdlibError, make_e501, make_e504
from thaicode.environment import BuiltinFunction, ThaiCodeModule, ThaiDict, type_name_th
from thaicode.stdlib.fs_adapter import TextFileAdapter
from thaicode.stdlib.options import extract_options, opt_bool, opt_int
from thaicode.tokens import SourceSpan

MODULE_NAME_JSON: str = "มาตรฐาน/JSON"

MAX_JSON_BYTES: int = 2_000_000
MAX_JSON_DEPTH: int = 64
MAX_JSON_CONTAINERS: int = 50_000

_OPTS_ENCODE: frozenset[str] = frozenset({"จัดย่อหน้า", "เรียงคีย์"})
_OPTS_DECODE: frozenset[str] = frozenset({"ปฏิเสธคีย์ซ้ำ", "ทศนิยมเป็นข้อความ"})
_OPTS_WRITE_JSON: frozenset[str] = frozenset(
    {"จัดย่อหน้า", "เรียงคีย์", "เขียนทับ", "สร้างโฟลเดอร์"}
)


def _prescan_json_limits(text: str, *, span: SourceSpan) -> None:
    """Pre-scan raw JSON text for byte size, nesting depth, and container count before ``json.loads``."""
    raw_bytes = len(text.encode("utf-8"))
    if raw_bytes > MAX_JSON_BYTES:
        raise make_e504(
            reason_th=f"ขนาดข้อมูล JSON ({raw_bytes:,} ไบต์) เกินขีดจำกัดสูงสุด ({MAX_JSON_BYTES:,} ไบต์)",
            span=span,
            internal_ctx={
                "rule": "json_max_bytes",
                "bytes": raw_bytes,
                "limit": MAX_JSON_BYTES,
            },
        )
    depth = 0
    containers = 0
    in_str = False
    escaped = False
    for ch in text:
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in ("{", "["):
            depth += 1
            containers += 1
            if depth > MAX_JSON_DEPTH:
                raise make_e504(
                    reason_th=f"โครงสร้าง JSON ซ้อนลึกเกินขีดจำกัดสูงสุด ({MAX_JSON_DEPTH} ชั้น)",
                    span=span,
                    internal_ctx={"rule": "json_max_depth", "limit": MAX_JSON_DEPTH},
                )
            if containers > MAX_JSON_CONTAINERS:
                raise make_e504(
                    reason_th=(
                        f"จำนวนออบเจ็กต์/รายการใน JSON เกินขีดจำกัดสูงสุด ({MAX_JSON_CONTAINERS:,} รายการ)"
                    ),
                    span=span,
                    internal_ctx={
                        "rule": "json_max_containers",
                        "limit": MAX_JSON_CONTAINERS,
                    },
                )
        elif ch in ("}", "]"):
            if depth > 0:
                depth -= 1


def _to_json_native(
    value: Any,
    seen: set[int],
    *,
    span: SourceSpan,
    depth: int = 0,
) -> Any:
    """Convert a ThaiCode runtime value into strict RFC 8259 JSON-encodable Python data."""
    if depth > MAX_JSON_DEPTH:
        raise make_e504(
            reason_th=f"โครงสร้างข้อมูลซ้อนลึกเกินขีดจำกัดสูงสุด ({MAX_JSON_DEPTH} ชั้น) ขณะแปลงเป็น JSON",
            span=span,
            internal_ctx={"rule": "json_encode_max_depth", "limit": MAX_JSON_DEPTH},
        )
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if type(value) is int:
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise make_e504(
                reason_th="มาตรฐาน JSON (RFC 8259) ไม่อนุญาตค่า NaN หรือ Infinity",
                span=span,
                internal_ctx={"rule": "json_encode_non_finite", "value": value},
            )
        return 0.0 if value == 0.0 else value
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        obj_id = id(value)
        if obj_id in seen:
            raise make_e504(
                reason_th="ตรวจพบวงจรอ้างอิงวนซ้ำ (Circular Reference) ในรายการขณะแปลงเป็น JSON",
                span=span,
                internal_ctx={"rule": "json_encode_circular_list"},
            )
        seen.add(obj_id)
        try:
            return [_to_json_native(item, seen, span=span, depth=depth + 1) for item in value]
        finally:
            seen.remove(obj_id)
    if isinstance(value, ThaiDict):
        obj_id = id(value)
        if obj_id in seen:
            raise make_e504(
                reason_th="ตรวจพบวงจรอ้างอิงวนซ้ำ (Circular Reference) ในพจนานุกรมขณะแปลงเป็น JSON",
                span=span,
                internal_ctx={"rule": "json_encode_circular_dict"},
            )
        seen.add(obj_id)
        try:
            out: dict[str, Any] = {}
            for key in value.keys_list():
                if not isinstance(key, str):
                    raise make_e504(
                        reason_th=(
                            f'คีย์ของพจนานุกรมใน JSON ต้องเป็นชนิด "ข้อความ" เท่านั้น '
                            f'แต่พบคีย์ชนิด "{type_name_th(key)}"'
                        ),
                        span=span,
                        internal_ctx={
                            "rule": "json_encode_non_str_key",
                            "key_type": type_name_th(key),
                        },
                    )
                out[key] = _to_json_native(
                    value.get_item(key, span=span),
                    seen,
                    span=span,
                    depth=depth + 1,
                )
            return out
        finally:
            seen.remove(obj_id)

    raise make_e504(
        reason_th=f'ไม่สามารถแปลงค่าชนิด "{type_name_th(value)}" เป็น JSON ได้',
        span=span,
        internal_ctx={
            "rule": "json_encode_unsupported_type",
            "actual_type": type_name_th(value),
        },
    )


def _encode_json(
    value: Any,
    *,
    indent: int | None,
    sort_keys: bool,
    span: SourceSpan,
) -> str:
    try:
        native = _to_json_native(value, set(), span=span)
        return json.dumps(
            native,
            ensure_ascii=False,
            allow_nan=False,
            indent=indent,
            sort_keys=sort_keys,
        )
    except LangStdlibError:
        raise
    except RecursionError:
        raise make_e504(
            reason_th="โครงสร้างข้อมูลซ้อนลึกเกินขีดจำกัดขณะแปลงเป็น JSON",
            span=span,
            internal_ctx={"rule": "json_encode_recursion_limit"},
        ) from None
    except ValueError as exc:
        raise make_e504(
            reason_th=f"ไม่สามารถแปลงข้อมูลเป็น JSON ได้ ({exc})",
            span=span,
            internal_ctx={"rule": "json_encode_value_error", "detail": str(exc)},
        ) from None


def _decode_json(
    raw_text: Any,
    *,
    reject_duplicate_keys: bool,
    parse_float_as_str: bool,
    span: SourceSpan,
) -> Any:
    if not isinstance(raw_text, str):
        raise make_e504(
            reason_th=(
                f'ข้อมูลขาเข้าของ "อ่าน_JSON" ต้องเป็นชนิด "ข้อความ" '
                f'แต่ได้รับชนิด "{type_name_th(raw_text)}"'
            ),
            span=span,
            internal_ctx={"rule": "json_decode_not_str", "actual_type": type_name_th(raw_text)},
        )

    # Strip optional leading UTF-8 BOM
    text = raw_text[1:] if raw_text.startswith("\ufeff") else raw_text
    _prescan_json_limits(text, span=span)

    def _reject_constant(const: str) -> Any:
        raise make_e504(
            reason_th=f'มาตรฐาน JSON (RFC 8259) ไม่อนุญาตค่าคงที่ "{const}"',
            span=span,
            internal_ctx={"rule": "json_decode_non_finite_constant", "constant": const},
        )

    def _object_pairs_hook(pairs: list[tuple[str, Any]]) -> ThaiDict:
        obj = ThaiDict()
        for key, val in pairs:
            if reject_duplicate_keys and obj.has_key(key, span=span):
                raise make_e504(
                    reason_th=f'พบคีย์ซ้ำ "{key}" ในออบเจ็กต์ JSON (เปิดใช้ ปฏิเสธคีย์ซ้ำ = จริง)',
                    span=span,
                    hint_override='แก้ไขคีย์ที่ซ้ำกันในข้อมูล JSON หรือส่งตัวเลือก { "ปฏิเสธคีย์ซ้ำ": เท็จ }',
                    internal_ctx={"rule": "json_decode_duplicate_key", "key": key},
                )
            obj.set_item(key, val, span=span)
        return obj

    def _parse_finite_float(raw_num: str) -> float:
        try:
            val = float(raw_num)
        except (ValueError, OverflowError) as exc:
            raise make_e504(
                reason_th=f'ค่าทศนิยม "{raw_num}" ใน JSON เกินขอบเขตตัวเลขจำกัด ({exc})',
                span=span,
                internal_ctx={"rule": "json_decode_float_overflow", "raw": raw_num},
            ) from None
        if not math.isfinite(val):
            raise make_e504(
                reason_th=f'ค่าทศนิยม "{raw_num}" ใน JSON ล้นเป็น Infinity หรือ NaN (ขัดมาตรฐาน RFC 8259)',
                span=span,
                internal_ctx={"rule": "json_decode_non_finite_float", "raw": raw_num},
            )
        return 0.0 if val == 0.0 else val

    try:
        return json.loads(
            text,
            object_pairs_hook=_object_pairs_hook,
            parse_constant=_reject_constant,
            parse_float=str if parse_float_as_str else _parse_finite_float,
        )
    except LangStdlibError:
        raise
    except RecursionError:
        raise make_e504(
            reason_th="โครงสร้าง JSON ซ้อนลึกเกินขีดจำกัดที่รองรับ",
            span=span,
            internal_ctx={"rule": "json_decode_recursion_limit"},
        ) from None
    except json.JSONDecodeError as exc:
        raise make_e504(
            reason_th=(
                f"ไวยากรณ์ JSON ไม่ถูกต้องที่บรรทัด {exc.lineno} คอลัมน์ {exc.colno}: {exc.msg}"
            ),
            span=span,
            internal_ctx={
                "rule": "json_decode_syntax_error",
                "lineno": exc.lineno,
                "colno": exc.colno,
                "msg": exc.msg,
            },
        ) from None
    except ValueError as exc:
        raise make_e504(
            reason_th=f"ไม่สามารถถอดรหัสค่าใน JSON ได้ ({exc})",
            span=span,
            internal_ctx={"rule": "json_decode_value_error", "detail": str(exc)},
        ) from None


def create_json_module(adapter: TextFileAdapter) -> ThaiCodeModule:
    """Create the immutable ``มาตรฐาน/JSON`` module bound to ``adapter``."""

    def _fn_encode(args: list[Any], span: SourceSpan) -> str:
        data = args[0]
        opts = extract_options(
            args,
            1,
            fn_name="แปลงเป็น_JSON",
            allowed_keys=_OPTS_ENCODE,
            span=span,
        )
        indent = opt_int(
            opts,
            "จัดย่อหน้า",
            None,
            fn_name="แปลงเป็น_JSON",
            span=span,
            allow_none=True,
            min_value=0,
            max_value=64,
            error_factory=make_e504,
        )
        sort_keys = opt_bool(
            opts,
            "เรียงคีย์",
            False,
            fn_name="แปลงเป็น_JSON",
            span=span,
            error_factory=make_e504,
        )
        return _encode_json(data, indent=indent, sort_keys=sort_keys, span=span)

    def _fn_decode(args: list[Any], span: SourceSpan) -> Any:
        raw_text = args[0]
        opts = extract_options(
            args,
            1,
            fn_name="อ่าน_JSON",
            allowed_keys=_OPTS_DECODE,
            span=span,
        )
        reject_dup = opt_bool(
            opts,
            "ปฏิเสธคีย์ซ้ำ",
            True,
            fn_name="อ่าน_JSON",
            span=span,
        )
        float_as_str = opt_bool(
            opts,
            "ทศนิยมเป็นข้อความ",
            False,
            fn_name="อ่าน_JSON",
            span=span,
        )
        return _decode_json(
            raw_text,
            reject_duplicate_keys=reject_dup,
            parse_float_as_str=float_as_str,
            span=span,
        )

    def _fn_read_json_file(args: list[Any], span: SourceSpan) -> Any:
        raw_path = args[0]
        if not isinstance(raw_path, str):
            raise make_e501(
                path=str(raw_path),
                reason_th=(
                    f'เส้นทางไฟล์ของฟังก์ชัน "อ่านไฟล์_JSON" ต้องเป็นชนิด "ข้อความ" '
                    f'แต่ได้รับชนิด "{type_name_th(raw_path)}"'
                ),
                span=span,
                internal_ctx={"rule": "json_read_file_path_not_str"},
            )
        opts = extract_options(
            args,
            1,
            fn_name="อ่านไฟล์_JSON",
            allowed_keys=_OPTS_DECODE,
            span=span,
        )
        reject_dup = opt_bool(
            opts,
            "ปฏิเสธคีย์ซ้ำ",
            True,
            fn_name="อ่านไฟล์_JSON",
            span=span,
        )
        float_as_str = opt_bool(
            opts,
            "ทศนิยมเป็นข้อความ",
            False,
            fn_name="อ่านไฟล์_JSON",
            span=span,
        )
        content = adapter.read_text(raw_path, strip_bom=True, span=span)
        return _decode_json(
            content,
            reject_duplicate_keys=reject_dup,
            parse_float_as_str=float_as_str,
            span=span,
        )

    def _fn_write_json_file(args: list[Any], span: SourceSpan) -> str:
        raw_path = args[0]
        if not isinstance(raw_path, str):
            raise make_e501(
                path=str(raw_path),
                reason_th=(
                    f'เส้นทางไฟล์ของฟังก์ชัน "เขียนไฟล์_JSON" ต้องเป็นชนิด "ข้อความ" '
                    f'แต่ได้รับชนิด "{type_name_th(raw_path)}"'
                ),
                span=span,
                internal_ctx={"rule": "json_write_file_path_not_str"},
            )
        data = args[1]
        opts = extract_options(
            args,
            2,
            fn_name="เขียนไฟล์_JSON",
            allowed_keys=_OPTS_WRITE_JSON,
            span=span,
        )
        indent = opt_int(
            opts,
            "จัดย่อหน้า",
            2,
            fn_name="เขียนไฟล์_JSON",
            span=span,
            allow_none=True,
            min_value=0,
            max_value=64,
            error_factory=make_e504,
        )
        sort_keys = opt_bool(
            opts,
            "เรียงคีย์",
            False,
            fn_name="เขียนไฟล์_JSON",
            span=span,
            error_factory=make_e504,
        )
        overwrite = opt_bool(
            opts,
            "เขียนทับ",
            False,
            fn_name="เขียนไฟล์_JSON",
            span=span,
        )
        create_dirs = opt_bool(
            opts,
            "สร้างโฟลเดอร์",
            False,
            fn_name="เขียนไฟล์_JSON",
            span=span,
        )
        # Encode strictly BEFORE touching disk so invalid JSON never creates partial files.
        encoded = _encode_json(data, indent=indent, sort_keys=sort_keys, span=span)
        return adapter.write_text(
            raw_path,
            encoded,
            overwrite=overwrite,
            create_dirs=create_dirs,
            span=span,
        )

    exports = {
        "แปลงเป็น_JSON": BuiltinFunction(
            "แปลงเป็น_JSON",
            None,
            _fn_encode,
            min_arity=1,
            max_arity=2,
        ),
        "อ่าน_JSON": BuiltinFunction(
            "อ่าน_JSON",
            None,
            _fn_decode,
            min_arity=1,
            max_arity=2,
        ),
        "อ่านไฟล์_JSON": BuiltinFunction(
            "อ่านไฟล์_JSON",
            None,
            _fn_read_json_file,
            min_arity=1,
            max_arity=2,
        ),
        "เขียนไฟล์_JSON": BuiltinFunction(
            "เขียนไฟล์_JSON",
            None,
            _fn_write_json_file,
            min_arity=2,
            max_arity=3,
        ),
    }
    return ThaiCodeModule(name=MODULE_NAME_JSON, exports=exports, path=MODULE_NAME_JSON)
