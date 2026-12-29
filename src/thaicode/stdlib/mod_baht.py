"""Built-in standard library module ``มาตรฐาน/เงินบาท`` (Exact Decimal & Thai Numerals).

Implements ThaiCode v0.4 Spec Section 3.4 with 9 exported functions:
- ``แปลงเลขอารบิก(ข้อความ)``
- ``แปลงเลขไทย(ข้อความ)``
- ``แปลงตัวเลข(ข้อมูล [, ตัวเลือก])``
- ``เงินบาท(มูลค่า [, ตัวเลือก])``
- ``บวก(ก, ข [, ตัวเลือก])``
- ``ลบ(ก, ข [, ตัวเลือก])``
- ``คูณ(ก, ข [, ตัวเลือก])``
- ``คำนวณภาษี_VAT(ยอดเงิน [, อัตรา, ตัวเลือก])``
- ``แบ่งเงินบาท(ยอดเงิน, จำนวนส่วน [, ตัวเลือก])``
"""

from __future__ import annotations

import decimal
import math
import re
from decimal import Decimal
from typing import Any

from thaicode.diagnostics import make_e506, make_e507
from thaicode.environment import (
    BuiltinFunction,
    ThaiCodeModule,
    ThaiDict,
    is_int_strict,
    type_name_th,
)
from thaicode.stdlib.options import extract_options, opt_bool, opt_str
from thaicode.tokens import SourceSpan

MODULE_NAME_BAHT: str = "มาตรฐาน/เงินบาท"

MAX_BAHT_INPUT_LEN: int = 128
MAX_BAHT_INT_BITS: int = 512
MAX_SPLIT_PARTS: int = 100_000
_BAHT_DECIMAL_PREC: int = 28
_BAHT_DECIMAL_EMAX: int = 999_999
_BAHT_DECIMAL_EMIN: int = -999_999

_THAI_TO_ARABIC = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_ARABIC_TO_THAI = str.maketrans("0123456789", "๐๑๒๓๔๕๖๗๘๙")


def _baht_decimal_context() -> Any:
    """Return a canonical pinned Decimal ``localcontext`` independent of host ambient context."""
    ctx = decimal.Context(
        prec=_BAHT_DECIMAL_PREC,
        Emax=_BAHT_DECIMAL_EMAX,
        Emin=_BAHT_DECIMAL_EMIN,
        rounding=decimal.ROUND_HALF_UP,
    )
    return decimal.localcontext(ctx)

_WHITELIST_NO_COMMA: frozenset[str] = frozenset("0123456789๐๑๒๓๔๕๖๗๘๙+-.")
_WHITELIST_WITH_COMMA: frozenset[str] = frozenset("0123456789๐๑๒๓๔๕๖๗๘๙+-.,")
_COMMA_GROUP_RE: re.Pattern[str] = re.compile(r"^\d{1,3}(?:,\d{3})*$")

_SATANG: Decimal = Decimal("0.01")
_ROUNDING_MODES: dict[str, str] = {
    "HALF_UP": decimal.ROUND_HALF_UP,
    "HALF_EVEN": decimal.ROUND_HALF_EVEN,
}

_OPTS_PARSE_NUM: frozenset[str] = frozenset({"อนุญาตคอมมา", "ทศนิยมแม่นยำ"})
_OPTS_BAHT: frozenset[str] = frozenset({"ปัดสตางค์", "โหมด", "อนุญาตคอมมา"})
_OPTS_ARITH: frozenset[str] = frozenset({"ปัดสตางค์", "โหมด"})
_OPTS_VAT: frozenset[str] = frozenset({"โหมด", "รวมภาษีแล้ว"})
_OPTS_SPLIT: frozenset[str] = frozenset({"โหมด"})


def _get_rounding_mode(mode_raw: str, *, fn_name: str, span: SourceSpan) -> str:
    mode_key = mode_raw.strip()
    if mode_key in _ROUNDING_MODES:
        return _ROUNDING_MODES[mode_key]
    raise make_e507(
        reason_th=(
            f'ไม่รู้จักโหมดปัดเศษ "{mode_raw}" ในฟังก์ชัน "{fn_name}" '
            '(รองรับเฉพาะ "HALF_UP" หรือ "HALF_EVEN")'
        ),
        span=span,
        internal_ctx={"rule": "baht_invalid_rounding_mode", "fn": fn_name, "mode": mode_raw},
    )


def _format_decimal(value: Decimal) -> str:
    """Format a finite ``Decimal`` as a standard fixed-point string (no scientific notation, no ``-0``)."""
    if value == 0:
        # Preserve exponent (e.g. -0.00 -> 0.00, -0 -> 0) without negative sign
        value = value + Decimal(0)
    return format(value, "f")


def _validate_and_clean_number_str(
    raw: str,
    *,
    allow_comma: bool,
    fn_name: str,
    span: SourceSpan,
) -> tuple[str, bool]:
    """2-Step Whitelist validation & Thai-digit translation.

    Returns ``(clean_ascii_number_str, has_decimal_point)`` or raises ``E506``.
    """
    s = raw.strip()
    if not s:
        raise make_e506(
            reason_th=f'ข้อความตัวเลขในฟังก์ชัน "{fn_name}" ว่างเปล่า',
            span=span,
            internal_ctx={"rule": "baht_empty_str", "fn": fn_name},
        )
    if len(s) > MAX_BAHT_INPUT_LEN:
        raise make_e506(
            reason_th=(
                f'ข้อความตัวเลขในฟังก์ชัน "{fn_name}" ยาวเกินขีดจำกัดสูงสุด '
                f"({MAX_BAHT_INPUT_LEN} ตัวอักษร)"
            ),
            span=span,
            internal_ctx={
                "rule": "baht_input_too_long",
                "fn": fn_name,
                "length": len(s),
                "limit": MAX_BAHT_INPUT_LEN,
            },
        )

    # Step 1: Strict Whitelist before any translation (blocks Arabic-Indic, Devanagari, superscripts, etc.)
    whitelist = _WHITELIST_WITH_COMMA if allow_comma else _WHITELIST_NO_COMMA
    for ch in s:
        if ch not in whitelist:
            raise make_e506(
                reason_th=(
                    f'พบอักขระที่ไม่รองรับ {ch!r} (U+{ord(ch):04X}) ในข้อความตัวเลข "{raw}" '
                    f'ของฟังก์ชัน "{fn_name}"'
                ),
                span=span,
                internal_ctx={
                    "rule": "baht_whitelist_rejected",
                    "fn": fn_name,
                    "raw": raw,
                    "codepoint": ord(ch),
                },
            )

    # Step 2: Translate ONLY Thai digits ๐–๙ -> 0–9
    translated = s.translate(_THAI_TO_ARABIC)

    sign = ""
    body = translated
    if body[0] in {"+", "-"}:
        sign = body[0]
        body = body[1:]

    if not body or "+" in body or "-" in body:
        raise make_e506(
            reason_th=f'รูปแบบเครื่องหมายหรือตัวเลข "{raw}" ไม่ถูกต้องในฟังก์ชัน "{fn_name}"',
            span=span,
            internal_ctx={"rule": "baht_bad_sign", "fn": fn_name, "raw": raw},
        )

    if body.count(".") > 1:
        raise make_e506(
            reason_th=f'ข้อความตัวเลข "{raw}" มีจุดทศนิยมมากกว่า 1 จุด',
            span=span,
            internal_ctx={"rule": "baht_multiple_dots", "fn": fn_name, "raw": raw},
        )

    if "." in body:
        int_part, frac_part = body.split(".", 1)
        has_dot = True
    else:
        int_part, frac_part = body, ""
        has_dot = False

    if "," in frac_part:
        raise make_e506(
            reason_th=f'ไม่อนุญาตเครื่องหมายคอมมาหลังจุดทศนิยมใน "{raw}"',
            span=span,
            internal_ctx={"rule": "baht_comma_in_fraction", "fn": fn_name, "raw": raw},
        )

    if has_dot and not frac_part:
        raise make_e506(
            reason_th=f'ข้อความตัวเลข "{raw}" ต้องมีหลักทศนิยมหลังจุด "."',
            span=span,
            internal_ctx={"rule": "baht_trailing_dot", "fn": fn_name, "raw": raw},
        )

    if has_dot and not frac_part.isdigit():
        raise make_e506(
            reason_th=f'ส่วนทศนิยมของ "{raw}" ไม่ถูกต้อง',
            span=span,
            internal_ctx={"rule": "baht_bad_fraction", "fn": fn_name, "raw": raw},
        )

    if "," in int_part:
        if not allow_comma or not _COMMA_GROUP_RE.fullmatch(int_part):
            raise make_e506(
                reason_th=(
                    f'การจัดกลุ่มหลักพันด้วยคอมมาใน "{raw}" ไม่ถูกต้อง '
                    '(ต้องจัดกลุ่มทีละ 3 หลัก เช่น "1,234.50")'
                ),
                span=span,
                internal_ctx={"rule": "baht_bad_comma_grouping", "fn": fn_name, "raw": raw},
            )
        int_part_clean = int_part.replace(",", "")
    else:
        if int_part and not int_part.isdigit():
            raise make_e506(
                reason_th=f'ส่วนจำนวนเต็มของ "{raw}" ไม่ถูกต้อง',
                span=span,
                internal_ctx={"rule": "baht_bad_int_part", "fn": fn_name, "raw": raw},
            )
        int_part_clean = int_part

    if not int_part_clean and not frac_part:
        raise make_e506(
            reason_th=f'ข้อความตัวเลข "{raw}" ต้องมีตัวเลขอย่างน้อย 1 หลัก',
            span=span,
            internal_ctx={"rule": "baht_no_digits", "fn": fn_name, "raw": raw},
        )

    if has_dot:
        prefix = int_part_clean if int_part_clean else "0"
        clean = f"{sign}{prefix}.{frac_part}"
    else:
        clean = f"{sign}{int_part_clean}"
    return clean, has_dot


def _to_decimal(
    val: Any,
    *,
    allow_comma: bool,
    fn_name: str,
    span: SourceSpan,
) -> Decimal:
    """Convert strict ``int`` or whitelisted ``str`` to ``Decimal``; strictly rejects ``float`` and ``bool``."""
    if isinstance(val, bool):
        raise make_e506(
            reason_th=f'ฟังก์ชัน "{fn_name}" ไม่อนุญาตค่าชนิด "ตรรกะ" (จริง/เท็จ)',
            span=span,
            internal_ctx={"rule": "baht_reject_bool", "fn": fn_name},
        )
    if isinstance(val, float):
        raise make_e506(
            reason_th=(
                f'ฟังก์ชัน "{fn_name}" ไม่อนุญาตตัวเลขทศนิยมแบบ float เพื่อป้องกันความคลาดเคลื่อนฐานสอง '
                'กรุณาส่งเป็นข้อความ เช่น "0.10" หรือจำนวนเต็มแทน'
            ),
            span=span,
            internal_ctx={"rule": "baht_reject_float", "fn": fn_name},
        )
    if is_int_strict(val):
        if val.bit_length() > MAX_BAHT_INT_BITS:
            raise make_e506(
                reason_th=f'จำนวนเต็มในฟังก์ชัน "{fn_name}" มีขนาดเกินขีดจำกัดสูงสุด',
                span=span,
                internal_ctx={"rule": "baht_int_too_large", "fn": fn_name},
            )
        with _baht_decimal_context():
            return Decimal(val)
    if isinstance(val, str):
        clean, _ = _validate_and_clean_number_str(
            val,
            allow_comma=allow_comma,
            fn_name=fn_name,
            span=span,
        )
        with _baht_decimal_context():
            try:
                d = Decimal(clean)
            except decimal.DecimalException as exc:
                raise make_e506(
                    reason_th=f'ไม่สามารถแปลงข้อความ "{val}" เป็นจำนวนฐานสิบได้ ({exc})',
                    span=span,
                    internal_ctx={"rule": "baht_decimal_parse_fail", "fn": fn_name},
                ) from None
        if not d.is_finite():
            raise make_e506(
                reason_th=f'ฟังก์ชัน "{fn_name}" ไม่รองรับค่า NaN หรือ Infinity',
                span=span,
                internal_ctx={"rule": "baht_non_finite", "fn": fn_name},
            )
        return d

    raise make_e506(
        reason_th=(
            f'ฟังก์ชัน "{fn_name}" รับเฉพาะจำนวนเต็มหรือข้อความตัวเลข '
            f'แต่ได้รับชนิด "{type_name_th(val)}"'
        ),
        span=span,
        internal_ctx={
            "rule": "baht_bad_type",
            "fn": fn_name,
            "actual_type": type_name_th(val),
        },
    )


def create_baht_module() -> ThaiCodeModule:
    """Create the immutable ``มาตรฐาน/เงินบาท`` module."""

    def _fn_to_arabic(args: list[Any], span: SourceSpan) -> str:
        val = args[0]
        if not isinstance(val, str):
            raise make_e506(
                reason_th=(
                    f'ฟังก์ชัน "แปลงเลขอารบิก" ต้องรับชนิด "ข้อความ" '
                    f'แต่ได้รับชนิด "{type_name_th(val)}"'
                ),
                span=span,
                internal_ctx={"rule": "baht_to_arabic_not_str"},
            )
        return val.translate(_THAI_TO_ARABIC)

    def _fn_to_thai(args: list[Any], span: SourceSpan) -> str:
        val = args[0]
        if not isinstance(val, str):
            raise make_e506(
                reason_th=(
                    f'ฟังก์ชัน "แปลงเลขไทย" ต้องรับชนิด "ข้อความ" '
                    f'แต่ได้รับชนิด "{type_name_th(val)}"'
                ),
                span=span,
                internal_ctx={"rule": "baht_to_thai_not_str"},
            )
        return val.translate(_ARABIC_TO_THAI)

    def _fn_parse_number(args: list[Any], span: SourceSpan) -> int | str | float:
        val = args[0]
        opts = extract_options(
            args,
            1,
            fn_name="แปลงตัวเลข",
            allowed_keys=_OPTS_PARSE_NUM,
            span=span,
        )
        allow_comma = opt_bool(
            opts, "อนุญาตคอมมา", False, fn_name="แปลงตัวเลข", span=span
        )
        exact_decimal = opt_bool(
            opts, "ทศนิยมแม่นยำ", True, fn_name="แปลงตัวเลข", span=span
        )

        if isinstance(val, bool):
            raise make_e506(
                reason_th='ฟังก์ชัน "แปลงตัวเลข" ไม่อนุญาตค่าชนิด "ตรรกะ"',
                span=span,
                internal_ctx={"rule": "baht_parse_reject_bool"},
            )
        if isinstance(val, float):
            raise make_e506(
                reason_th='ฟังก์ชัน "แปลงตัวเลข" ไม่อนุญาตค่าชนิด float กรุณาส่งเป็นข้อความหรือจำนวนเต็ม',
                span=span,
                internal_ctx={"rule": "baht_parse_reject_float"},
            )
        if is_int_strict(val):
            return val
        if not isinstance(val, str):
            raise make_e506(
                reason_th=(
                    f'ฟังก์ชัน "แปลงตัวเลข" รับเฉพาะข้อความหรือจำนวนเต็ม '
                    f'แต่ได้รับชนิด "{type_name_th(val)}"'
                ),
                span=span,
                internal_ctx={"rule": "baht_parse_bad_type"},
            )

        clean, has_dot = _validate_and_clean_number_str(
            val,
            allow_comma=allow_comma,
            fn_name="แปลงตัวเลข",
            span=span,
        )
        if not has_dot:
            try:
                return int(clean, 10)
            except ValueError as exc:
                raise make_e506(
                    reason_th=f'ไม่สามารถแปลง "{val}" เป็นจำนวนเต็มได้ ({exc})',
                    span=span,
                    internal_ctx={"rule": "baht_parse_int_limit"},
                ) from None

        if exact_decimal:
            with _baht_decimal_context():
                try:
                    d = Decimal(clean)
                except decimal.DecimalException as exc:
                    raise make_e506(
                        reason_th=f'ไม่สามารถแปลง "{val}" เป็นทศนิยมแม่นยำได้ ({exc})',
                        span=span,
                        internal_ctx={"rule": "baht_parse_decimal_fail"},
                    ) from None
                return _format_decimal(d)

        try:
            f = float(clean)
        except (ValueError, OverflowError) as exc:
            raise make_e506(
                reason_th=f'ไม่สามารถแปลง "{val}" เป็นตัวเลขทศนิยมได้ ({exc})',
                span=span,
                internal_ctx={"rule": "baht_parse_float_fail"},
            ) from None
        if not math.isfinite(f):
            raise make_e506(
                reason_th=f'ค่า "{val}" เกินขอบเขตตัวเลขจำกัด (finite)',
                span=span,
                internal_ctx={"rule": "baht_parse_non_finite_float"},
            )
        return 0.0 if f == 0.0 else f

    def _fn_baht(args: list[Any], span: SourceSpan) -> str:
        opts = extract_options(
            args, 1, fn_name="เงินบาท", allowed_keys=_OPTS_BAHT, span=span
        )
        round_satang = opt_bool(opts, "ปัดสตางค์", True, fn_name="เงินบาท", span=span)
        mode_raw = opt_str(opts, "โหมด", "HALF_UP", fn_name="เงินบาท", span=span)
        assert mode_raw is not None
        rounding = _get_rounding_mode(mode_raw, fn_name="เงินบาท", span=span)
        allow_comma = opt_bool(opts, "อนุญาตคอมมา", False, fn_name="เงินบาท", span=span)

        d = _to_decimal(args[0], allow_comma=allow_comma, fn_name="เงินบาท", span=span)
        with _baht_decimal_context():
            try:
                if round_satang:
                    d = d.quantize(_SATANG, rounding=rounding)
            except decimal.DecimalException as exc:
                raise make_e507(
                    reason_th=f"ไม่สามารถปัดเศษจำนวนเงินบาทได้ ({exc})",
                    span=span,
                    internal_ctx={"rule": "baht_quantize_failed"},
                ) from None
            return _format_decimal(d)

    def _make_arith_fn(op_name: str, op_symbol: str) -> Any:
        def _fn_arith(args: list[Any], span: SourceSpan) -> str:
            opts = extract_options(
                args, 2, fn_name=op_name, allowed_keys=_OPTS_ARITH, span=span
            )
            round_satang = opt_bool(opts, "ปัดสตางค์", True, fn_name=op_name, span=span)
            mode_raw = opt_str(opts, "โหมด", "HALF_UP", fn_name=op_name, span=span)
            assert mode_raw is not None
            rounding = _get_rounding_mode(mode_raw, fn_name=op_name, span=span)

            a = _to_decimal(args[0], allow_comma=False, fn_name=op_name, span=span)
            b = _to_decimal(args[1], allow_comma=False, fn_name=op_name, span=span)
            with _baht_decimal_context():
                try:
                    if op_symbol == "+":
                        res = a + b
                    elif op_symbol == "-":
                        res = a - b
                    else:
                        res = a * b
                    if round_satang:
                        res = res.quantize(_SATANG, rounding=rounding)
                except decimal.DecimalException as exc:
                    raise make_e507(
                        reason_th=f'เกิดข้อผิดพลาดระหว่างการคำนวณในฟังก์ชัน "{op_name}" ({exc})',
                        span=span,
                        internal_ctx={"rule": "baht_arith_decimal_error", "fn": op_name},
                    ) from None
                return _format_decimal(res)

        return _fn_arith

    def _fn_vat(args: list[Any], span: SourceSpan) -> ThaiDict:
        if len(args) == 1:
            rate_raw: Any = "7"
            opts: dict[str, Any] = {}
        elif len(args) == 2:
            if isinstance(args[1], ThaiDict):
                rate_raw = "7"
                opts = extract_options(
                    args, 1, fn_name="คำนวณภาษี_VAT", allowed_keys=_OPTS_VAT, span=span
                )
            else:
                rate_raw = args[1]
                opts = {}
        else:
            rate_raw = args[1]
            opts = extract_options(
                args, 2, fn_name="คำนวณภาษี_VAT", allowed_keys=_OPTS_VAT, span=span
            )

        mode_raw = opt_str(opts, "โหมด", "HALF_UP", fn_name="คำนวณภาษี_VAT", span=span)
        assert mode_raw is not None
        rounding = _get_rounding_mode(mode_raw, fn_name="คำนวณภาษี_VAT", span=span)
        vat_included = opt_bool(
            opts, "รวมภาษีแล้ว", False, fn_name="คำนวณภาษี_VAT", span=span
        )

        amount = _to_decimal(
            args[0], allow_comma=False, fn_name="คำนวณภาษี_VAT", span=span
        )
        rate = _to_decimal(
            rate_raw, allow_comma=False, fn_name="คำนวณภาษี_VAT", span=span
        )
        if rate < 0:
            raise make_e507(
                reason_th=f"อัตราภาษี VAT ต้องไม่ติดลบ (ได้รับ {_format_decimal(rate)}%)",
                span=span,
                internal_ctx={"rule": "baht_negative_vat_rate"},
            )

        with _baht_decimal_context():
            try:
                hundred = Decimal(100)
                if not vat_included:
                    subtotal = amount.quantize(_SATANG, rounding=rounding)
                    vat = (subtotal * rate / hundred).quantize(_SATANG, rounding=rounding)
                    total = subtotal + vat
                else:
                    total = amount.quantize(_SATANG, rounding=rounding)
                    subtotal = (total * hundred / (hundred + rate)).quantize(
                        _SATANG, rounding=rounding
                    )
                    vat = total - subtotal
            except decimal.DecimalException as exc:
                raise make_e507(
                    reason_th=f"เกิดข้อผิดพลาดในการคำนวณภาษี VAT ({exc})",
                    span=span,
                    internal_ctx={"rule": "baht_vat_decimal_error"},
                ) from None

            result = ThaiDict()
            result.set_item("ยอดก่อนภาษี", _format_decimal(subtotal), span=span)
            result.set_item("ภาษี", _format_decimal(vat), span=span)
            result.set_item("ยอดรวม", _format_decimal(total), span=span)
            return result

    def _fn_split(args: list[Any], span: SourceSpan) -> list[str]:
        opts = extract_options(
            args, 2, fn_name="แบ่งเงินบาท", allowed_keys=_OPTS_SPLIT, span=span
        )
        mode_raw = opt_str(opts, "โหมด", "HALF_UP", fn_name="แบ่งเงินบาท", span=span)
        assert mode_raw is not None
        rounding = _get_rounding_mode(mode_raw, fn_name="แบ่งเงินบาท", span=span)

        amount = _to_decimal(args[0], allow_comma=False, fn_name="แบ่งเงินบาท", span=span)
        parts = args[1]
        if not is_int_strict(parts) or parts < 1:
            raise make_e507(
                reason_th=(
                    'จำนวนส่วนของฟังก์ชัน "แบ่งเงินบาท" ต้องเป็นจำนวนเต็มตั้งแต่ 1 ขึ้นไป '
                    f"(ห้ามใช้ตรรกะหรือทศนิยม)"
                ),
                span=span,
                internal_ctx={"rule": "baht_split_invalid_parts", "parts": repr(parts)},
            )
        if parts > MAX_SPLIT_PARTS:
            raise make_e507(
                reason_th=(
                    f'จำนวนส่วนของฟังก์ชัน "แบ่งเงินบาท" เกินขีดจำกัดสูงสุด '
                    f"({MAX_SPLIT_PARTS:,} ส่วน)"
                ),
                span=span,
                internal_ctx={
                    "rule": "baht_split_too_many_parts",
                    "parts": parts,
                    "limit": MAX_SPLIT_PARTS,
                },
            )

        with _baht_decimal_context():
            try:
                total_q = amount.quantize(_SATANG, rounding=rounding)
                total_satang = int((total_q * Decimal(100)).to_integral_exact())
            except decimal.DecimalException as exc:
                raise make_e507(
                    reason_th=f"เกิดข้อผิดพลาดในการแบ่งเงินบาท ({exc})",
                    span=span,
                    internal_ctx={"rule": "baht_split_decimal_error"},
                ) from None

            sign = -1 if total_satang < 0 else 1
            base_satang, remainder = divmod(abs(total_satang), parts)
            shares: list[str] = []
            for idx in range(parts):
                share_satang = sign * (base_satang + (1 if idx < remainder else 0))
                share_dec = (Decimal(share_satang) / Decimal(100)).quantize(_SATANG)
                shares.append(_format_decimal(share_dec))
            return shares

    exports = {
        "แปลงเลขอารบิก": BuiltinFunction("แปลงเลขอารบิก", 1, _fn_to_arabic),
        "แปลงเลขไทย": BuiltinFunction("แปลงเลขไทย", 1, _fn_to_thai),
        "แปลงตัวเลข": BuiltinFunction(
            "แปลงตัวเลข",
            None,
            _fn_parse_number,
            min_arity=1,
            max_arity=2,
        ),
        "เงินบาท": BuiltinFunction(
            "เงินบาท",
            None,
            _fn_baht,
            min_arity=1,
            max_arity=2,
        ),
        "บวก": BuiltinFunction(
            "บวก",
            None,
            _make_arith_fn("บวก", "+"),
            min_arity=2,
            max_arity=3,
        ),
        "ลบ": BuiltinFunction(
            "ลบ",
            None,
            _make_arith_fn("ลบ", "-"),
            min_arity=2,
            max_arity=3,
        ),
        "คูณ": BuiltinFunction(
            "คูณ",
            None,
            _make_arith_fn("คูณ", "*"),
            min_arity=2,
            max_arity=3,
        ),
        "คำนวณภาษี_VAT": BuiltinFunction(
            "คำนวณภาษี_VAT",
            None,
            _fn_vat,
            min_arity=1,
            max_arity=3,
        ),
        "แบ่งเงินบาท": BuiltinFunction(
            "แบ่งเงินบาท",
            None,
            _fn_split,
            min_arity=2,
            max_arity=3,
        ),
    }
    return ThaiCodeModule(name=MODULE_NAME_BAHT, exports=exports, path=MODULE_NAME_BAHT)
