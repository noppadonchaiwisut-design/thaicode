"""Built-in standard library module ``มาตรฐาน/วันที่`` (Buddhist Era Dates & UTC+7).

Implements ThaiCode v0.4 Spec Section 3.3 with 7 exported functions:
- ``เวลาไทยตอนนี้()``
- ``ตรวจปีอธิกสุรทิน_พศ(ปี_พศ)``
- ``สร้างวันที่_พศ(ปี_พศ, เดือน, วัน)``
- ``สร้างวันเวลา_พศ(ปี_พศ, เดือน, วัน [, ชั่วโมง, นาที, วินาที])``
- ``จัดรูปแบบวันที่ไทย(วันเวลา [, ตัวเลือก])``
- ``อ่าน_ISO8601(ข้อความ)``
- ``แปลงเป็น_ISO8601(วันเวลา)``
"""

from __future__ import annotations

import calendar
import unicodedata
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from thaicode.diagnostics import make_e505
from thaicode.environment import (
    BuiltinFunction,
    ThaiCodeModule,
    ThaiDict,
    is_int_strict,
    type_name_th,
)
from thaicode.stdlib.options import extract_options, opt_bool, opt_str
from thaicode.tokens import SourceSpan

MODULE_NAME_DATE: str = "มาตรฐาน/วันที่"

_BE_OFFSET: int = 543
_MIN_CE_YEAR: int = 1
_MAX_CE_YEAR: int = 9999
_MIN_BE_YEAR: int = _MIN_CE_YEAR + _BE_OFFSET   # 544
_MAX_BE_YEAR: int = _MAX_CE_YEAR + _BE_OFFSET   # 10542

_THAI_FIXED_TZ: timezone = timezone(timedelta(hours=7), name="+07")

_THAI_MONTHS_FULL: tuple[str, ...] = (
    "",
    "มกราคม",
    "กุมภาพันธ์",
    "มีนาคม",
    "เมษายน",
    "พฤษภาคม",
    "มิถุนายน",
    "กรกฎาคม",
    "สิงหาคม",
    "กันยายน",
    "ตุลาคม",
    "พฤศจิกายน",
    "ธันวาคม",
)

_THAI_MONTHS_SHORT: tuple[str, ...] = (
    "",
    "ม.ค.",
    "ก.พ.",
    "มี.ค.",
    "เม.ย.",
    "พ.ค.",
    "มิ.ย.",
    "ก.ค.",
    "ส.ค.",
    "ก.ย.",
    "ต.ค.",
    "พ.ย.",
    "ธ.ค.",
)

_TO_THAI_DIGITS = str.maketrans("0123456789", "๐๑๒๓๔๕๖๗๘๙")
_VALID_DATE_FORMATS: frozenset[str] = frozenset({"เต็ม", "ย่อ", "ตัวเลข"})
_OPTS_FORMAT_DATE: frozenset[str] = frozenset({"รูปแบบ", "เลขไทย", "แสดงเวลา"})


def _get_thai_tz() -> tzinfo:
    """Return ``ZoneInfo('Asia/Bangkok')``, falling back to fixed ``UTC+7`` if ``tzdata`` is absent."""
    try:
        return ZoneInfo("Asia/Bangkok")
    except ZoneInfoNotFoundError:
        return _THAI_FIXED_TZ


def _format_utc_offset(offset: timedelta) -> str:
    total_seconds = int(offset.total_seconds())
    sign = "+" if total_seconds >= 0 else "-"
    abs_sec = abs(total_seconds)
    hours, rem = divmod(abs_sec, 3600)
    minutes = rem // 60
    return f"{sign}{hours:02d}:{minutes:02d}"


def _parse_utc_offset(raw: str, *, span: SourceSpan) -> timezone:
    s = raw.strip()
    if s in {"Z", "z"}:
        return timezone.utc
    if len(s) == 6 and s[0] in {"+", "-"} and s[3] == ":":
        hh_str, mm_str = s[1:3], s[4:6]
        if hh_str.isdigit() and mm_str.isdigit():
            hh, mm = int(hh_str), int(mm_str)
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                delta = timedelta(hours=hh, minutes=mm)
                if s[0] == "-":
                    delta = -delta
                return timezone(delta)
    raise make_e505(
        reason_th=f'รูปแบบเขตเวลา "{raw}" ไม่ถูกต้อง (ต้องเป็นรูปแบบ เช่น "+07:00")',
        span=span,
        internal_ctx={"rule": "date_bad_tz_offset", "raw": raw},
    )


def _require_strict_int(val: Any, *, field: str, fn_name: str, span: SourceSpan) -> int:
    if not is_int_strict(val):
        raise make_e505(
            reason_th=(
                f'ค่า "{field}" ของฟังก์ชัน "{fn_name}" ต้องเป็นจำนวนเต็ม '
                f'(ห้ามใช้ตรรกะหรือทศนิยม) แต่ได้รับชนิด "{type_name_th(val)}"'
            ),
            span=span,
            internal_ctx={
                "rule": "date_not_strict_int",
                "fn": fn_name,
                "field": field,
                "actual_type": type_name_th(val),
            },
        )
    return val


def _be_to_ce_year(be_year: int, *, fn_name: str, span: SourceSpan) -> int:
    ce_year = be_year - _BE_OFFSET
    if not (_MIN_CE_YEAR <= ce_year <= _MAX_CE_YEAR):
        raise make_e505(
            reason_th=(
                f'ปี พ.ศ. {be_year} ในฟังก์ชัน "{fn_name}" อยู่นอกช่วงที่รองรับ '
                f"({_MIN_BE_YEAR}–{_MAX_BE_YEAR}, ค.ศ. {_MIN_CE_YEAR}–{_MAX_CE_YEAR})"
            ),
            span=span,
            internal_ctx={
                "rule": "date_be_year_out_of_range",
                "fn": fn_name,
                "be_year": be_year,
                "ce_year": ce_year,
            },
        )
    return ce_year


def _date_to_dict(d: date, *, span: SourceSpan) -> ThaiDict:
    out = ThaiDict()
    out.set_item("ชนิด", "วันที่", span=span)
    out.set_item("ปี_พศ", d.year + _BE_OFFSET, span=span)
    out.set_item("ปี_คศ", d.year, span=span)
    out.set_item("เดือน", d.month, span=span)
    out.set_item("วัน", d.day, span=span)
    out.set_item("iso", d.isoformat(), span=span)
    return out


def _datetime_to_dict(dt: datetime, *, span: SourceSpan) -> ThaiDict:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise make_e505(
            reason_th="ไม่อนุญาตวันเวลาแบบไม่มีเขตเวลา (Naive datetime)",
            span=span,
            internal_ctx={"rule": "date_naive_datetime"},
        )
    try:
        thai_dt = dt.astimezone(_get_thai_tz()).replace(microsecond=0)
    except (ValueError, OverflowError) as exc:
        raise make_e505(
            reason_th=f"ไม่สามารถแปลงวันเวลาเข้าเขตเวลาไทยได้ ({exc})",
            span=span,
            internal_ctx={"rule": "date_tz_convert_overflow"},
        ) from None

    offset = thai_dt.utcoffset()
    assert offset is not None
    out = ThaiDict()
    out.set_item("ชนิด", "วันเวลา", span=span)
    out.set_item("ปี_พศ", thai_dt.year + _BE_OFFSET, span=span)
    out.set_item("ปี_คศ", thai_dt.year, span=span)
    out.set_item("เดือน", thai_dt.month, span=span)
    out.set_item("วัน", thai_dt.day, span=span)
    out.set_item("ชั่วโมง", thai_dt.hour, span=span)
    out.set_item("นาที", thai_dt.minute, span=span)
    out.set_item("วินาที", thai_dt.second, span=span)
    out.set_item("เขตเวลา", _format_utc_offset(offset), span=span)
    out.set_item("iso", thai_dt.isoformat(), span=span)
    return out


def _dict_to_date_or_datetime(
    obj: Any,
    *,
    fn_name: str,
    span: SourceSpan,
) -> date | datetime:
    if not isinstance(obj, ThaiDict):
        raise make_e505(
            reason_th=(
                f'ฟังก์ชัน "{fn_name}" ต้องรับพจนานุกรมวันที่/วันเวลา '
                f'แต่ได้รับชนิด "{type_name_th(obj)}"'
            ),
            span=span,
            internal_ctx={"rule": "date_dict_expected", "fn": fn_name},
        )

    if not obj.has_key("ชนิด", span=span):
        raise make_e505(
            reason_th=f'พจนานุกรมวันที่ในฟังก์ชัน "{fn_name}" ไม่มีคีย์ "ชนิด"',
            span=span,
            internal_ctx={"rule": "date_dict_missing_kind", "fn": fn_name},
        )
    kind = obj.get_item("ชนิด", span=span)
    if not isinstance(kind, str):
        raise make_e505(
            reason_th=f'คีย์ "ชนิด" ในพจนานุกรมวันที่ต้องเป็น "วันที่" หรือ "วันเวลา"',
            span=span,
            internal_ctx={"rule": "date_dict_bad_kind_type", "fn": fn_name},
        )
    kind_nfc = unicodedata.normalize("NFC", kind)
    if kind_nfc not in {"วันที่", "วันเวลา"}:
        raise make_e505(
            reason_th=f'ไม่รู้จักชนิดวันเวลา "{kind_nfc}" (ต้องเป็น "วันที่" หรือ "วันเวลา")',
            span=span,
            internal_ctx={"rule": "date_dict_unknown_kind", "fn": fn_name, "kind": kind_nfc},
        )

    def _get_req_int(field: str) -> int:
        if not obj.has_key(field, span=span):
            raise make_e505(
                reason_th=f'พจนานุกรม{kind_nfc}ขาดคีย์ "{field}"',
                span=span,
                internal_ctx={"rule": "date_dict_missing_field", "field": field},
            )
        return _require_strict_int(
            obj.get_item(field, span=span),
            field=field,
            fn_name=fn_name,
            span=span,
        )

    be_year = _get_req_int("ปี_พศ")
    ce_year = _be_to_ce_year(be_year, fn_name=fn_name, span=span)
    if obj.has_key("ปี_คศ", span=span):
        declared_ce = _require_strict_int(
            obj.get_item("ปี_คศ", span=span),
            field="ปี_คศ",
            fn_name=fn_name,
            span=span,
        )
        if declared_ce != ce_year:
            raise make_e505(
                reason_th=(
                    f'ปี พ.ศ. ({be_year}) ไม่สอดคล้องกับปี ค.ศ. ({declared_ce}) '
                    f"(ควรเป็น ค.ศ. {ce_year})"
                ),
                span=span,
                internal_ctx={
                    "rule": "date_dict_be_ce_mismatch",
                    "be_year": be_year,
                    "ce_year": declared_ce,
                },
            )

    month = _get_req_int("เดือน")
    day = _get_req_int("วัน")

    if kind_nfc == "วันที่":
        try:
            return date(ce_year, month, day)
        except (ValueError, OverflowError) as exc:
            raise make_e505(
                reason_th=f"วันที่ พ.ศ. {be_year}-{month:02d}-{day:02d} ไม่มีอยู่จริง ({exc})",
                span=span,
                internal_ctx={"rule": "date_invalid_calendar_date"},
            ) from None

    hour = _get_req_int("ชั่วโมง")
    minute = _get_req_int("นาที")
    second = _get_req_int("วินาที")
    if obj.has_key("เขตเวลา", span=span):
        tz_raw = obj.get_item("เขตเวลา", span=span)
        if not isinstance(tz_raw, str):
            raise make_e505(
                reason_th='คีย์ "เขตเวลา" ในพจนานุกรมวันเวลาต้องเป็นชนิด "ข้อความ"',
                span=span,
                internal_ctx={"rule": "date_dict_tz_not_str"},
            )
        tz_obj: tzinfo = _parse_utc_offset(tz_raw, span=span)
    else:
        tz_obj = _get_thai_tz()

    try:
        return datetime(ce_year, month, day, hour, minute, second, tzinfo=tz_obj)
    except (ValueError, OverflowError) as exc:
        raise make_e505(
            reason_th=f"วันเวลา พ.ศ. ไม่ถูกต้อง ({exc})",
            span=span,
            internal_ctx={"rule": "date_invalid_calendar_datetime"},
        ) from None


def create_date_module() -> ThaiCodeModule:
    """Create the immutable ``มาตรฐาน/วันที่`` module."""

    def _fn_now(_args: list[Any], span: SourceSpan) -> ThaiDict:
        return _datetime_to_dict(datetime.now(tz=_get_thai_tz()), span=span)

    def _fn_is_leap_be(args: list[Any], span: SourceSpan) -> bool:
        be_year = _require_strict_int(
            args[0],
            field="ปี_พศ",
            fn_name="ตรวจปีอธิกสุรทิน_พศ",
            span=span,
        )
        ce_year = _be_to_ce_year(be_year, fn_name="ตรวจปีอธิกสุรทิน_พศ", span=span)
        return calendar.isleap(ce_year)

    def _fn_make_date_be(args: list[Any], span: SourceSpan) -> ThaiDict:
        be_year = _require_strict_int(
            args[0], field="ปี_พศ", fn_name="สร้างวันที่_พศ", span=span
        )
        month = _require_strict_int(
            args[1], field="เดือน", fn_name="สร้างวันที่_พศ", span=span
        )
        day = _require_strict_int(
            args[2], field="วัน", fn_name="สร้างวันที่_พศ", span=span
        )
        ce_year = _be_to_ce_year(be_year, fn_name="สร้างวันที่_พศ", span=span)
        try:
            d = date(ce_year, month, day)
        except (ValueError, OverflowError) as exc:
            raise make_e505(
                reason_th=(
                    f"ไม่สามารถสร้างวันที่ {day}/{month}/พ.ศ. {be_year} "
                    f"(ค.ศ. {ce_year}) ได้ ({exc})"
                ),
                span=span,
                internal_ctx={
                    "rule": "date_create_invalid",
                    "be_year": be_year,
                    "month": month,
                    "day": day,
                },
            ) from None
        return _date_to_dict(d, span=span)

    def _fn_make_datetime_be(args: list[Any], span: SourceSpan) -> ThaiDict:
        be_year = _require_strict_int(
            args[0], field="ปี_พศ", fn_name="สร้างวันเวลา_พศ", span=span
        )
        month = _require_strict_int(
            args[1], field="เดือน", fn_name="สร้างวันเวลา_พศ", span=span
        )
        day = _require_strict_int(
            args[2], field="วัน", fn_name="สร้างวันเวลา_พศ", span=span
        )
        hour = (
            _require_strict_int(args[3], field="ชั่วโมง", fn_name="สร้างวันเวลา_พศ", span=span)
            if len(args) >= 4
            else 0
        )
        minute = (
            _require_strict_int(args[4], field="นาที", fn_name="สร้างวันเวลา_พศ", span=span)
            if len(args) >= 5
            else 0
        )
        second = (
            _require_strict_int(args[5], field="วินาที", fn_name="สร้างวันเวลา_พศ", span=span)
            if len(args) >= 6
            else 0
        )
        ce_year = _be_to_ce_year(be_year, fn_name="สร้างวันเวลา_พศ", span=span)
        try:
            dt = datetime(
                ce_year,
                month,
                day,
                hour,
                minute,
                second,
                tzinfo=_get_thai_tz(),
            )
        except (ValueError, OverflowError) as exc:
            raise make_e505(
                reason_th=(
                    f"ไม่สามารถสร้างวันเวลา {day}/{month}/พ.ศ. {be_year} "
                    f"{hour:02d}:{minute:02d}:{second:02d} ได้ ({exc})"
                ),
                span=span,
                internal_ctx={"rule": "datetime_create_invalid"},
            ) from None
        return _datetime_to_dict(dt, span=span)

    def _fn_format_thai_date(args: list[Any], span: SourceSpan) -> str:
        val = _dict_to_date_or_datetime(args[0], fn_name="จัดรูปแบบวันที่ไทย", span=span)
        opts = extract_options(
            args,
            1,
            fn_name="จัดรูปแบบวันที่ไทย",
            allowed_keys=_OPTS_FORMAT_DATE,
            span=span,
        )
        fmt_raw = opt_str(
            opts,
            "รูปแบบ",
            "เต็ม",
            fn_name="จัดรูปแบบวันที่ไทย",
            span=span,
            error_factory=make_e505,
        )
        assert fmt_raw is not None
        fmt = unicodedata.normalize("NFC", fmt_raw)
        if fmt not in _VALID_DATE_FORMATS:
            raise make_e505(
                reason_th=(
                    f'ไม่รู้จักรูปแบบวันที่ "{fmt}" '
                    '(รองรับเฉพาะ "เต็ม", "ย่อ", หรือ "ตัวเลข")'
                ),
                span=span,
                internal_ctx={"rule": "date_unknown_format", "format": fmt},
            )
        use_thai_digits = opt_bool(
            opts,
            "เลขไทย",
            False,
            fn_name="จัดรูปแบบวันที่ไทย",
            span=span,
        )
        show_time = opt_bool(
            opts,
            "แสดงเวลา",
            False,
            fn_name="จัดรูปแบบวันที่ไทย",
            span=span,
        )

        be_year = val.year + _BE_OFFSET
        if fmt == "เต็ม":
            rendered = f"{val.day} {_THAI_MONTHS_FULL[val.month]} {be_year}"
        elif fmt == "ย่อ":
            rendered = f"{val.day} {_THAI_MONTHS_SHORT[val.month]} {be_year}"
        else:
            rendered = f"{val.day:02d}/{val.month:02d}/{be_year:04d}"

        if show_time and isinstance(val, datetime):
            rendered = f"{rendered} {val.hour:02d}:{val.minute:02d}:{val.second:02d}"

        if use_thai_digits:
            rendered = rendered.translate(_TO_THAI_DIGITS)
        return rendered

    def _fn_parse_iso8601(args: list[Any], span: SourceSpan) -> ThaiDict:
        raw = args[0]
        if not isinstance(raw, str):
            raise make_e505(
                reason_th=(
                    f'ฟังก์ชัน "อ่าน_ISO8601" ต้องรับชนิด "ข้อความ" '
                    f'แต่ได้รับชนิด "{type_name_th(raw)}"'
                ),
                span=span,
                internal_ctx={"rule": "iso_parse_not_str"},
            )
        text = raw.strip()
        if not text:
            raise make_e505(
                reason_th='ข้อความ ISO 8601 ในฟังก์ชัน "อ่าน_ISO8601" ว่างเปล่า',
                span=span,
                internal_ctx={"rule": "iso_parse_empty"},
            )

        # Pure date string first (date.fromisoformat never accepts time parts)
        try:
            parsed_date = date.fromisoformat(text)
        except ValueError:
            parsed_date = None

        if parsed_date is not None:
            return _date_to_dict(parsed_date, span=span)

        try:
            parsed_dt = datetime.fromisoformat(text)
        except ValueError as exc:
            raise make_e505(
                reason_th=f'รูปแบบ ISO 8601 "{raw}" ไม่ถูกต้อง ({exc})',
                span=span,
                internal_ctx={"rule": "iso_parse_invalid", "raw": raw},
            ) from None

        if parsed_dt.tzinfo is None or parsed_dt.utcoffset() is None:
            raise make_e505(
                reason_th=(
                    f'ปฏิเสธวันเวลา "{raw}" ที่ไม่มีเขตเวลา (Naive datetime) — '
                    'ต้องระบุเขตเวลา เช่น "+07:00" หรือ "Z"'
                ),
                span=span,
                internal_ctx={"rule": "iso_parse_naive_rejected", "raw": raw},
            )
        return _datetime_to_dict(parsed_dt, span=span)

    def _fn_to_iso8601(args: list[Any], span: SourceSpan) -> str:
        val = _dict_to_date_or_datetime(args[0], fn_name="แปลงเป็น_ISO8601", span=span)
        return val.isoformat()

    exports = {
        "เวลาไทยตอนนี้": BuiltinFunction("เวลาไทยตอนนี้", 0, _fn_now),
        "ตรวจปีอธิกสุรทิน_พศ": BuiltinFunction("ตรวจปีอธิกสุรทิน_พศ", 1, _fn_is_leap_be),
        "สร้างวันที่_พศ": BuiltinFunction("สร้างวันที่_พศ", 3, _fn_make_date_be),
        "สร้างวันเวลา_พศ": BuiltinFunction(
            "สร้างวันเวลา_พศ",
            None,
            _fn_make_datetime_be,
            min_arity=3,
            max_arity=6,
        ),
        "จัดรูปแบบวันที่ไทย": BuiltinFunction(
            "จัดรูปแบบวันที่ไทย",
            None,
            _fn_format_thai_date,
            min_arity=1,
            max_arity=2,
        ),
        "อ่าน_ISO8601": BuiltinFunction("อ่าน_ISO8601", 1, _fn_parse_iso8601),
        "แปลงเป็น_ISO8601": BuiltinFunction("แปลงเป็น_ISO8601", 1, _fn_to_iso8601),
    }
    return ThaiCodeModule(name=MODULE_NAME_DATE, exports=exports, path=MODULE_NAME_DATE)
