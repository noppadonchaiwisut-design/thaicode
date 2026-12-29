"""Strict ``ThaiDict Options`` validation helpers for ThaiCode v0.4 stdlib.

Enforces ThaiCode v0.4 Spec Section 1.2 & Section 2.1:
- Optional trailing ``ThaiDict`` parameter validation
- Strict rejection of unknown option keys (``E507``)
- Strict ``bool``-before-``int`` type checking (never lets ``bool`` pass as ``int``)
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable
from typing import Any

from thaicode.diagnostics import LangStdlibError, make_e507
from thaicode.environment import ThaiDict, is_int_strict, type_name_th
from thaicode.tokens import SourceSpan

ErrorFactory = Callable[..., LangStdlibError]


def extract_options(
    args: list[Any],
    index: int,
    *,
    fn_name: str,
    allowed_keys: frozenset[str],
    span: SourceSpan,
) -> dict[str, Any]:
    """Extract and validate an optional ``ThaiDict`` at ``args[index]``.

    Returns an empty ``dict`` when ``len(args) <= index``.
    Raises ``E507`` when ``args[index]`` is not a ``ThaiDict``, contains a
    non-string key, or contains any key outside ``allowed_keys``.
    """
    if len(args) <= index:
        return {}

    raw = args[index]
    if not isinstance(raw, ThaiDict):
        raise make_e507(
            reason_th=(
                f'ตัวเลือกเสริมของฟังก์ชัน "{fn_name}" ต้องเป็นชนิด "พจนานุกรม" '
                f'แต่ได้รับชนิด "{type_name_th(raw)}"'
            ),
            span=span,
            hint_override='ส่งตัวเลือกเสริมเป็นพจนานุกรม เช่น { "คีย์": ค่า }',
            internal_ctx={
                "rule": "stdlib_options_not_dict",
                "fn": fn_name,
                "actual_type": type_name_th(raw),
            },
        )

    allowed_nfc = frozenset(unicodedata.normalize("NFC", k) for k in allowed_keys)
    result: dict[str, Any] = {}
    for key in raw.keys_list():
        if not isinstance(key, str):
            raise make_e507(
                reason_th=(
                    f'คีย์ตัวเลือกของฟังก์ชัน "{fn_name}" ต้องเป็นชนิด "ข้อความ" '
                    f'แต่ได้รับชนิด "{type_name_th(key)}"'
                ),
                span=span,
                internal_ctx={"rule": "stdlib_option_key_not_str", "fn": fn_name},
            )
        key_nfc = (
            key
            if unicodedata.is_normalized("NFC", key)
            else unicodedata.normalize("NFC", key)
        )
        if key_nfc not in allowed_nfc:
            valid_str = ", ".join(f'"{k}"' for k in sorted(allowed_nfc))
            raise make_e507(
                reason_th=(
                    f'ไม่รู้จักคีย์ตัวเลือก "{key_nfc}" ในฟังก์ชัน "{fn_name}"'
                ),
                span=span,
                hint_override=f"คีย์ตัวเลือกที่รองรับสำหรับฟังก์ชันนี้คือ: {valid_str}",
                internal_ctx={
                    "rule": "stdlib_option_unknown_key",
                    "fn": fn_name,
                    "key": key_nfc,
                },
            )
        result[key_nfc] = raw.get_item(key_nfc, span=span)
    return result


def opt_bool(
    opts: dict[str, Any],
    key: str,
    default: bool,
    *,
    fn_name: str,
    span: SourceSpan,
    error_factory: ErrorFactory = make_e507,
) -> bool:
    """Read a boolean option from ``opts`` (rejecting non-``bool`` strictly)."""
    key_nfc = unicodedata.normalize("NFC", key)
    if key_nfc not in opts:
        return default
    val = opts[key_nfc]
    if not isinstance(val, bool):
        raise error_factory(
            reason_th=(
                f'ตัวเลือก "{key_nfc}" ของฟังก์ชัน "{fn_name}" ต้องเป็นชนิด "ตรรกะ" '
                f'(จริง/เท็จ) แต่ได้รับชนิด "{type_name_th(val)}"'
            ),
            span=span,
            internal_ctx={
                "rule": "stdlib_option_bad_bool",
                "fn": fn_name,
                "key": key_nfc,
                "actual_type": type_name_th(val),
            },
        )
    return val


def opt_str(
    opts: dict[str, Any],
    key: str,
    default: str | None,
    *,
    fn_name: str,
    span: SourceSpan,
    allow_none: bool = False,
    error_factory: ErrorFactory = make_e507,
) -> str | None:
    """Read a string option from ``opts`` (optionally allowing ``ว่าง`` / ``None``)."""
    key_nfc = unicodedata.normalize("NFC", key)
    if key_nfc not in opts:
        return default
    val = opts[key_nfc]
    if val is None and allow_none:
        return None
    if not isinstance(val, str):
        expected = '"ข้อความ" หรือ "ว่าง"' if allow_none else '"ข้อความ"'
        raise error_factory(
            reason_th=(
                f'ตัวเลือก "{key_nfc}" ของฟังก์ชัน "{fn_name}" ต้องเป็นชนิด {expected} '
                f'แต่ได้รับชนิด "{type_name_th(val)}"'
            ),
            span=span,
            internal_ctx={
                "rule": "stdlib_option_bad_str",
                "fn": fn_name,
                "key": key_nfc,
                "actual_type": type_name_th(val),
            },
        )
    return val


def opt_int(
    opts: dict[str, Any],
    key: str,
    default: int | None,
    *,
    fn_name: str,
    span: SourceSpan,
    allow_none: bool = False,
    min_value: int | None = None,
    max_value: int | None = None,
    error_factory: ErrorFactory = make_e507,
) -> int | None:
    """Read a strict ``int`` option from ``opts`` (always rejecting ``bool`` and ``float``)."""
    key_nfc = unicodedata.normalize("NFC", key)
    if key_nfc not in opts:
        return default
    val = opts[key_nfc]
    if val is None and allow_none:
        return None
    if not is_int_strict(val):
        expected = 'จำนวนเต็ม หรือ "ว่าง"' if allow_none else "จำนวนเต็ม"
        raise error_factory(
            reason_th=(
                f'ตัวเลือก "{key_nfc}" ของฟังก์ชัน "{fn_name}" ต้องเป็น{expected} '
                f'(ห้ามใช้ตรรกะหรือทศนิยม) แต่ได้รับชนิด "{type_name_th(val)}"'
            ),
            span=span,
            internal_ctx={
                "rule": "stdlib_option_bad_int",
                "fn": fn_name,
                "key": key_nfc,
                "actual_type": type_name_th(val),
            },
        )
    if min_value is not None and val < min_value:
        raise error_factory(
            reason_th=(
                f'ตัวเลือก "{key_nfc}" ของฟังก์ชัน "{fn_name}" ต้องมีค่าอย่างน้อย '
                f"{min_value} แต่ได้รับ {val}"
            ),
            span=span,
            internal_ctx={
                "rule": "stdlib_option_int_below_min",
                "fn": fn_name,
                "key": key_nfc,
                "value": val,
                "min_value": min_value,
            },
        )
    if max_value is not None and val > max_value:
        raise error_factory(
            reason_th=(
                f'ตัวเลือก "{key_nfc}" ของฟังก์ชัน "{fn_name}" ต้องมีค่าไม่เกิน '
                f"{max_value} แต่ได้รับ {val}"
            ),
            span=span,
            internal_ctx={
                "rule": "stdlib_option_int_above_max",
                "fn": fn_name,
                "key": key_nfc,
                "value": val,
                "max_value": max_value,
            },
        )
    return val
