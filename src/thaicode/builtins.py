"""BuiltinRegistry and the 16 Thai standard library functions for ThaiCode v0.2.

Implements ThaiCode v0.2 Spec Section 6 with strict ``bool``-before-``int``
checks, cycle-safe formatting, ``ThaiDict`` operations, and Thai ``E302`` / ``E304`` / ``E306`` diagnostics.
"""

from __future__ import annotations

import math
import sys
import time
import unicodedata
from typing import Any, TextIO

from thaicode.diagnostics import make_e302
from thaicode.environment import (
    VALID_TYPE_NAMES,
    BuiltinFunction,
    Environment,
    ThaiDict,
    format_value,
    is_int_strict,
    is_number,
    type_name_th,
)
from thaicode.runtime_types import ThaiBytes
from thaicode.tokens import SourceSpan

_FORBIDDEN_NUMBER_STRINGS: frozenset[str] = frozenset(
    {"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}
)


class BuiltinRegistry:
    """Registry holding ThaiCode v0.2 built-in functions keyed in Unicode NFC."""

    __slots__ = ("_functions",)

    def __init__(self) -> None:
        self._functions: dict[str, BuiltinFunction] = {}

    def register(self, builtin: BuiltinFunction) -> None:
        """Register a ``BuiltinFunction`` under its NFC-normalized name."""
        key = unicodedata.normalize("NFC", builtin.name)
        self._functions[key] = builtin

    def get(self, name: str) -> BuiltinFunction | None:
        return self._functions.get(unicodedata.normalize("NFC", name))

    def names(self) -> tuple[str, ...]:
        return tuple(self._functions.keys())

    def install_into(self, env: Environment) -> None:
        """Bind every registered built-in into ``env`` (typically global scope)."""
        for name, fn in self._functions.items():
            env.values[name] = fn

    def __len__(self) -> int:
        return len(self._functions)


DEFAULT_MAX_COLLECTION_SIZE: int = 100_000
DEFAULT_MAX_OUTPUT_CHARS: int = 1_000_000


def create_default_builtins(
    output: TextIO | None = None,
    *,
    max_collection_size: int = DEFAULT_MAX_COLLECTION_SIZE,
    max_output_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
) -> BuiltinRegistry:
    """Create a ``BuiltinRegistry`` populated with all 16 locked built-ins."""
    stream: TextIO = output if output is not None else sys.stdout
    registry = BuiltinRegistry()
    output_chars_written = 0

    # 1. แสดง(...ค่า) — 0..N values -> print space-separated to output, return ว่าง
    def _builtin_show(args: list[Any], span: SourceSpan) -> None:
        nonlocal output_chars_written
        line = " ".join(format_value(arg, span=span) for arg in args)
        chunk = line + "\n"
        if output_chars_written + len(chunk) > max_output_chars:
            raise make_e302(
                span=span,
                message_override=(
                    f"ขนาดผลลัพธ์ที่แสดงออกทาง stdout เกินขีดจำกัดสูงสุด ({max_output_chars:,} ตัวอักษร)"
                ),
                hint_override="ลดปริมาณข้อความที่พิมพ์ออกด้วยคำสั่ง แสดง() ในลูป",
                internal_ctx={
                    "rule": "max_output_chars",
                    "limit": max_output_chars,
                },
            )
        output_chars_written += len(chunk)
        stream.write(chunk)
        return None

    # 2. ข้อความ(ค่า) — 1 value -> str
    def _builtin_str(args: list[Any], span: SourceSpan) -> str:
        return format_value(args[0], span=span)

    # 3. ชนิด(ค่า) — 1 value -> Thai type name
    def _builtin_type(args: list[Any], _span: SourceSpan) -> str:
        return type_name_th(args[0])

    # 4. ตรวจชนิด(ค่า, ชื่อชนิด) — 2 values -> value if matches (or "ใดๆ") else E302
    def _builtin_check_type(args: list[Any], span: SourceSpan) -> Any:
        val, expected = args
        if not isinstance(expected, str):
            raise make_e302(
                span=span,
                message_override=(
                    f'ฟังก์ชัน "ตรวจชนิด" ต้องรับชื่อชนิดเป็นข้อความ '
                    f"แต่ได้รับชนิด {type_name_th(expected)}"
                ),
                hint_override='ส่งชื่อชนิดเป็นข้อความ เช่น "ตัวเลข", "ข้อความ", "รายการ", หรือ "ใดๆ"',
                internal_ctx={"rule": "builtin_check_type_bad_arg2"},
            )
        expected_nfc = unicodedata.normalize("NFC", expected)
        if expected_nfc == "ใดๆ":
            return val
        if expected_nfc not in VALID_TYPE_NAMES:
            valid_list = ", ".join(sorted(VALID_TYPE_NAMES))
            raise make_e302(
                span=span,
                message_override=f'ไม่รู้จักชื่อชนิดข้อมูล "{expected}" ในฟังก์ชัน "ตรวจชนิด"',
                hint_override=f'ใช้ชื่อชนิดที่รองรับ: {valid_list} หรือ "ใดๆ"',
                internal_ctx={"rule": "builtin_check_type_unknown_name", "name": expected},
            )
        actual = type_name_th(val)
        if actual != expected_nfc:
            raise make_e302(
                span=span,
                message_override=(
                    f'ตรวจชนิดไม่ผ่าน: คาดหวังชนิด "{expected_nfc}" แต่ได้รับชนิด "{actual}"'
                ),
                hint_override="ตรวจสอบค่าที่ส่งเข้าฟังก์ชันหรือแปลงชนิดข้อมูลให้ตรงก่อนใช้งาน",
                internal_ctx={
                    "rule": "builtin_check_type_mismatch",
                    "expected": expected_nfc,
                    "actual": actual,
                },
            )
        return val

    # 5. ตัวเลข(ค่า) — 1 value (ตัวเลข or ข้อความ) -> int | float
    def _builtin_number(args: list[Any], span: SourceSpan) -> int | float:
        val = args[0]
        if isinstance(val, bool):
            raise make_e302(
                span=span,
                message_override='ไม่สามารถแปลงค่าชนิด "ตรรกะ" เป็นตัวเลขด้วยฟังก์ชัน "ตัวเลข" ได้',
                hint_override="ส่งค่าชนิดตัวเลขหรือข้อความตัวเลขอารบิกเท่านั้น",
                internal_ctx={"rule": "builtin_number_reject_bool"},
            )
        if isinstance(val, int):
            return val
        if isinstance(val, float):
            if not math.isfinite(val):
                raise make_e302(
                    span=span,
                    message_override='ฟังก์ชัน "ตัวเลข" ไม่รองรับค่า NaN หรือ Infinity',
                    hint_override="ส่งเฉพาะค่าตัวเลขจำกัด (finite number)",
                    internal_ctx={"rule": "builtin_number_non_finite_float"},
                )
            return 0.0 if val == 0.0 else val
        if isinstance(val, str):
            raw = val.strip()
            if (
                not raw
                or not raw.isascii()
                or "_" in raw
                or raw.lower() in _FORBIDDEN_NUMBER_STRINGS
            ):
                raise make_e302(
                    span=span,
                    message_override=f'ไม่สามารถแปลงข้อความ "{val}" เป็นตัวเลขได้',
                    hint_override='ใช้ข้อความตัวเลขอารบิกที่ถูกต้อง เช่น "42" หรือ "-3.14" (ห้าม nan/inf/เลขไทย)',
                    internal_ctx={"rule": "builtin_number_bad_str", "raw": val},
                )
            try:
                if "." not in raw and "e" not in raw and "E" not in raw:
                    return int(raw, 10)
                num = float(raw)
            except (ValueError, OverflowError):
                raise make_e302(
                    span=span,
                    message_override=f'ไม่สามารถแปลงข้อความ "{val}" เป็นตัวเลขได้',
                    hint_override='ใช้ข้อความตัวเลขอารบิกที่ถูกต้อง เช่น "42" หรือ "-3.14"',
                    internal_ctx={"rule": "builtin_number_parse_fail", "raw": val},
                ) from None
            if not math.isfinite(num):
                raise make_e302(
                    span=span,
                    message_override=f'ไม่สามารถแปลงข้อความ "{val}" เป็นตัวเลขจำกัดได้',
                    hint_override="ค่าตัวเลขต้องไม่เป็น NaN หรือ Infinity",
                    internal_ctx={"rule": "builtin_number_non_finite_str", "raw": val},
                )
            return 0.0 if num == 0.0 else num
        raise make_e302(
            span=span,
            message_override=(
                f'ไม่สามารถแปลงค่าชนิด "{type_name_th(val)}" เป็นตัวเลขด้วยฟังก์ชัน "ตัวเลข" ได้'
            ),
            hint_override="ส่งค่าชนิดตัวเลขหรือข้อความตัวเลขอารบิกเท่านั้น",
            internal_ctx={"rule": "builtin_number_bad_type", "type": type_name_th(val)},
        )

    # 6. ขนาด(ชุด) — 1 value (ข้อความ, ไบต์, รายการ, หรือ พจนานุกรม) -> int
    def _builtin_size(args: list[Any], span: SourceSpan) -> int:
        seq = args[0]
        if isinstance(seq, (str, list, ThaiDict, ThaiBytes)):
            return len(seq)
        raise make_e302(
            span=span,
            message_override=(
                f'ฟังก์ชัน "ขนาด" ใช้ได้เฉพาะ "ข้อความ", "ไบต์", "รายการ", หรือ "พจนานุกรม" '
                f'แต่ได้รับชนิด "{type_name_th(seq)}"'
            ),
            hint_override="ส่งข้อความ ไบต์ รายการ หรือพจนานุกรมเข้าฟังก์ชัน ขนาด()",
            internal_ctx={"rule": "builtin_size_bad_type", "type": type_name_th(seq)},
        )

    # 7. เพิ่มท้าย(รายการ, ค่า) — 2 values -> append and return new length
    def _builtin_append(args: list[Any], span: SourceSpan) -> int:
        lst, item = args
        if not isinstance(lst, list):
            raise make_e302(
                span=span,
                message_override=(
                    f'ฟังก์ชัน "เพิ่มท้าย" ต้องรับอาร์กิวเมนต์แรกเป็น "รายการ" '
                    f'แต่ได้รับชนิด "{type_name_th(lst)}"'
                ),
                hint_override="ส่งรายการเป็นอาร์กิวเมนต์แรก เช่น เพิ่มท้าย(รายการ, ค่า)",
                internal_ctx={"rule": "builtin_append_bad_type", "type": type_name_th(lst)},
            )
        if len(lst) >= max_collection_size:
            raise make_e302(
                span=span,
                message_override=(
                    f"จำนวนสมาชิกในรายการเกินขีดจำกัดสูงสุด ({max_collection_size:,} รายการ)"
                ),
                hint_override="ลดจำนวนสมาชิกที่เพิ่มเข้าด้วย เพิ่มท้าย() ในลูป",
                internal_ctx={
                    "rule": "max_collection_size",
                    "limit": max_collection_size,
                },
            )
        lst.append(item)
        return len(lst)

    # 8. ดึงท้าย(รายการ) — 1 value -> pop and return last item
    def _builtin_pop(args: list[Any], span: SourceSpan) -> Any:
        lst = args[0]
        if not isinstance(lst, list):
            raise make_e302(
                span=span,
                message_override=(
                    f'ฟังก์ชัน "ดึงท้าย" ใช้ได้เฉพาะ "รายการ" '
                    f'แต่ได้รับชนิด "{type_name_th(lst)}"'
                ),
                hint_override="ส่งรายการที่มีสมาชิกอย่างน้อย 1 ตัวเข้าฟังก์ชัน ดึงท้าย()",
                internal_ctx={"rule": "builtin_pop_bad_type", "type": type_name_th(lst)},
            )
        if not lst:
            raise make_e302(
                span=span,
                message_override='ไม่สามารถใช้ฟังก์ชัน "ดึงท้าย" กับรายการว่างได้',
                hint_override="ตรวจสอบ ขนาด(รายการ) > 0 ก่อนเรียก ดึงท้าย()",
                internal_ctx={"rule": "builtin_pop_empty"},
            )
        return lst.pop()

    # 9. ตัดช่วง(ชุด, เริ่ม, จบ) — 3 values -> sliced str, ThaiBytes, or shallow-copied list
    def _builtin_slice(args: list[Any], span: SourceSpan) -> str | ThaiBytes | list[Any]:
        seq, start, end = args
        if not isinstance(seq, (str, list, ThaiBytes)):
            raise make_e302(
                span=span,
                message_override=(
                    f'ฟังก์ชัน "ตัดช่วง" ใช้ได้เฉพาะ "ข้อความ", "ไบต์", หรือ "รายการ" '
                    f'แต่ได้รับชนิด "{type_name_th(seq)}"'
                ),
                hint_override="ส่งข้อความ ไบต์ หรือรายการเป็นอาร์กิวเมนต์แรกของ ตัดช่วง()",
                internal_ctx={"rule": "builtin_slice_bad_seq", "type": type_name_th(seq)},
            )
        if not is_int_strict(start):
            raise make_e302(
                span=span,
                message_override=(
                    f'ดัชนีเริ่มต้นของ "ตัดช่วง" ต้องเป็นจำนวนเต็ม '
                    f'แต่ได้รับชนิด "{type_name_th(start)}" ({format_value(start)})'
                ),
                hint_override="ใช้จำนวนเต็มเป็นดัชนีเริ่มต้น (ห้ามใช้ตรรกะหรือทศนิยม)",
                internal_ctx={"rule": "builtin_slice_bad_start"},
            )
        if end is not None and not is_int_strict(end):
            raise make_e302(
                span=span,
                message_override=(
                    f'ดัชนีสิ้นสุดของ "ตัดช่วง" ต้องเป็นจำนวนเต็มหรือ "ว่าง" '
                    f'แต่ได้รับชนิด "{type_name_th(end)}" ({format_value(end)})'
                ),
                hint_override='ใช้จำนวนเต็มหรือ "ว่าง" เป็นดัชนีสิ้นสุด (ห้ามใช้ตรรกะหรือทศนิยม)',
                internal_ctx={"rule": "builtin_slice_bad_end"},
            )
        if isinstance(seq, ThaiBytes):
            return seq.slice_bytes(start, end)
        return seq[start:end]

    # 10. ค่าสัมบูรณ์(x) — 1 numeric value -> non-negative int/float (-0.0 -> 0.0)
    def _builtin_abs(args: list[Any], span: SourceSpan) -> int | float:
        x = args[0]
        if not is_number(x):
            raise make_e302(
                span=span,
                message_override=(
                    f'ฟังก์ชัน "ค่าสัมบูรณ์" ใช้ได้เฉพาะ "ตัวเลข" '
                    f'แต่ได้รับชนิด "{type_name_th(x)}"'
                ),
                hint_override="ส่งค่าตัวเลขเข้าฟังก์ชัน ค่าสัมบูรณ์() (ไม่รับตรรกะ)",
                internal_ctx={"rule": "builtin_abs_bad_type", "type": type_name_th(x)},
            )
        res = abs(x)
        if isinstance(res, float) and res == 0.0:
            return 0.0
        return res

    # 11. รากที่สอง(x) — 1 non-negative numeric value -> float
    def _builtin_sqrt(args: list[Any], span: SourceSpan) -> float:
        x = args[0]
        if not is_number(x):
            raise make_e302(
                span=span,
                message_override=(
                    f'ฟังก์ชัน "รากที่สอง" ใช้ได้เฉพาะ "ตัวเลข" '
                    f'แต่ได้รับชนิด "{type_name_th(x)}"'
                ),
                hint_override="ส่งค่าตัวเลขที่ไม่ติดลบเข้าฟังก์ชัน รากที่สอง()",
                internal_ctx={"rule": "builtin_sqrt_bad_type", "type": type_name_th(x)},
            )
        if (isinstance(x, float) and math.isnan(x)) or x < 0:
            raise make_e302(
                span=span,
                message_override=f'ไม่สามารถหารากที่สองของค่าติดลบหรือ NaN ({format_value(x)}) ได้',
                hint_override="ตรวจสอบให้ค่าที่ส่งเข้า รากที่สอง() มากกว่าหรือเท่ากับ 0",
                internal_ctx={"rule": "builtin_sqrt_domain", "value": x},
            )
        try:
            res = math.sqrt(x)
        except OverflowError:
            raise make_e302(
                span=span,
                message_override='ค่าที่ส่งเข้าฟังก์ชัน "รากที่สอง" ใหญ่เกินช่วงทศนิยม IEEE 754',
                hint_override="ลดขนาดตัวเลขก่อนเรียก รากที่สอง()",
                internal_ctx={"rule": "builtin_sqrt_overflow"},
            ) from None
        return 0.0 if res == 0.0 else res

    # 12. ปัดลง(x) — 1 finite numeric value -> int
    def _builtin_floor(args: list[Any], span: SourceSpan) -> int:
        x = args[0]
        if not is_number(x):
            raise make_e302(
                span=span,
                message_override=(
                    f'ฟังก์ชัน "ปัดลง" ใช้ได้เฉพาะ "ตัวเลข" '
                    f'แต่ได้รับชนิด "{type_name_th(x)}"'
                ),
                hint_override="ส่งค่าตัวเลขเข้าฟังก์ชัน ปัดลง() (ไม่รับตรรกะ)",
                internal_ctx={"rule": "builtin_floor_bad_type", "type": type_name_th(x)},
            )
        if isinstance(x, float) and not math.isfinite(x):
            raise make_e302(
                span=span,
                message_override=f'ฟังก์ชัน "ปัดลง" ไม่รองรับค่า {format_value(x)}',
                hint_override="ส่งเฉพาะค่าตัวเลขจำกัด (ไม่ใช่ Infinity หรือ NaN)",
                internal_ctx={"rule": "builtin_floor_non_finite", "value": x},
            )
        return math.floor(x)

    # 13. เวลา() — 0 args -> monotonic seconds (float)
    def _builtin_time(_args: list[Any], _span: SourceSpan) -> float:
        return time.monotonic()

    # 14. มีคีย์(พจนานุกรม, คีย์) — 2 args -> bool
    def _builtin_has_key(args: list[Any], span: SourceSpan) -> bool:
        d, key = args
        if not isinstance(d, ThaiDict):
            raise make_e302(
                span=span,
                message_override=(
                    f'ฟังก์ชัน "มีคีย์" ต้องรับอาร์กิวเมนต์แรกเป็น "พจนานุกรม" '
                    f'แต่ได้รับชนิด "{type_name_th(d)}"'
                ),
                hint_override="ส่งพจนานุกรมเป็นอาร์กิวเมนต์แรก เช่น มีคีย์(พจนานุกรม, คีย์)",
                internal_ctx={"rule": "builtin_has_key_bad_type", "type": type_name_th(d)},
            )
        return d.has_key(key, span=span)

    # 15. รายการคีย์(พจนานุกรม) — 1 arg -> list of keys in insertion order
    def _builtin_keys(args: list[Any], span: SourceSpan) -> list[Any]:
        d = args[0]
        if not isinstance(d, ThaiDict):
            raise make_e302(
                span=span,
                message_override=(
                    f'ฟังก์ชัน "รายการคีย์" ใช้ได้เฉพาะ "พจนานุกรม" '
                    f'แต่ได้รับชนิด "{type_name_th(d)}"'
                ),
                hint_override="ส่งพจนานุกรมเข้าฟังก์ชัน รายการคีย์(พจนานุกรม)",
                internal_ctx={"rule": "builtin_keys_bad_type", "type": type_name_th(d)},
            )
        return d.keys_list()

    # 16. ลบคีย์(พจนานุกรม, คีย์) — 2 args -> pop key, bump _mutation_version, return old value
    def _builtin_del_key(args: list[Any], span: SourceSpan) -> Any:
        d, key = args
        if not isinstance(d, ThaiDict):
            raise make_e302(
                span=span,
                message_override=(
                    f'ฟังก์ชัน "ลบคีย์" ต้องรับอาร์กิวเมนต์แรกเป็น "พจนานุกรม" '
                    f'แต่ได้รับชนิด "{type_name_th(d)}"'
                ),
                hint_override="ส่งพจนานุกรมเป็นอาร์กิวเมนต์แรก เช่น ลบคีย์(พจนานุกรม, คีย์)",
                internal_ctx={"rule": "builtin_del_key_bad_type", "type": type_name_th(d)},
            )
        return d.delete_item(key, span=span)

    builtins_list: tuple[BuiltinFunction, ...] = (
        BuiltinFunction("แสดง", None, _builtin_show),
        BuiltinFunction("ข้อความ", 1, _builtin_str),
        BuiltinFunction("ชนิด", 1, _builtin_type),
        BuiltinFunction("ตรวจชนิด", 2, _builtin_check_type),
        BuiltinFunction("ตัวเลข", 1, _builtin_number),
        BuiltinFunction("ขนาด", 1, _builtin_size),
        BuiltinFunction("เพิ่มท้าย", 2, _builtin_append),
        BuiltinFunction("ดึงท้าย", 1, _builtin_pop),
        BuiltinFunction("ตัดช่วง", 3, _builtin_slice),
        BuiltinFunction("ค่าสัมบูรณ์", 1, _builtin_abs),
        BuiltinFunction("รากที่สอง", 1, _builtin_sqrt),
        BuiltinFunction("ปัดลง", 1, _builtin_floor),
        BuiltinFunction("เวลา", 0, _builtin_time),
        BuiltinFunction("มีคีย์", 2, _builtin_has_key),
        BuiltinFunction("รายการคีย์", 1, _builtin_keys),
        BuiltinFunction("ลบคีย์", 2, _builtin_del_key),
    )
    for fn in builtins_list:
        registry.register(fn)

    return registry
