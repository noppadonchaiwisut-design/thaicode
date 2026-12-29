"""Built-in standard library module ``มาตรฐาน/ไบต์`` (Immutable Bytes & Codecs) for ThaiCode v1.1.0."""

from __future__ import annotations

from typing import Any

from thaicode.diagnostics import make_e5xx
from thaicode.environment import BuiltinFunction, ThaiCodeModule, ThaiDict, type_name_th
from thaicode.runtime_types import ThaiBytes, ThaiBytesBuilder, ThaiUtf8StreamDecoder
from thaicode.stdlib.options import extract_options, opt_bool
from thaicode.tokens import SourceSpan

MODULE_NAME_BYTES: str = "มาตรฐาน/ไบต์"

_OPTS_B64: frozenset[str] = frozenset({"สำหรับ_URL"})


def _require_bytes(val: Any, *, fn_name: str, span: SourceSpan) -> ThaiBytes:
    if not isinstance(val, ThaiBytes):
        raise make_e5xx(
            "E512",
            reason_th=f'ฟังก์ชัน "{fn_name}" ต้องการชนิด "ไบต์" แต่ได้รับ "{type_name_th(val)}"',
            reason_key="expected_bytes",
            span=span,
        )
    return val


def _require_str(val: Any, *, fn_name: str, span: SourceSpan) -> str:
    if not isinstance(val, str):
        raise make_e5xx(
            "E511",
            reason_th=f'ฟังก์ชัน "{fn_name}" ต้องการชนิด "ข้อความ" แต่ได้รับ "{type_name_th(val)}"',
            reason_key="expected_str",
            span=span,
        )
    return val


def create_bytes_module() -> ThaiCodeModule:
    """Create the immutable ``มาตรฐาน/ไบต์`` module."""

    def _fn_from_text(args: list[Any], span: SourceSpan) -> ThaiBytes:
        return ThaiBytes.from_utf8(_require_str(args[0], fn_name="จากข้อความ", span=span), span=span)

    def _fn_to_text(args: list[Any], span: SourceSpan) -> str:
        return _require_bytes(args[0], fn_name="เป็นข้อความ", span=span).to_utf8(span=span)

    def _fn_from_list(args: list[Any], span: SourceSpan) -> ThaiBytes:
        if not isinstance(args[0], list):
            raise make_e5xx(
                "E512",
                reason_th=f'ฟังก์ชัน "จากรายการ" ต้องการชนิด "รายการ" แต่ได้รับ "{type_name_th(args[0])}"',
                reason_key="expected_list",
                span=span,
            )
        return ThaiBytes.from_int_list(args[0], span=span)

    def _fn_to_list(args: list[Any], span: SourceSpan) -> list[int]:
        return _require_bytes(args[0], fn_name="เป็นรายการ", span=span).to_int_list()

    def _fn_from_hex(args: list[Any], span: SourceSpan) -> ThaiBytes:
        return ThaiBytes.from_hex(_require_str(args[0], fn_name="จากฐานสิบหก", span=span), span=span)

    def _fn_to_hex(args: list[Any], span: SourceSpan) -> str:
        return _require_bytes(args[0], fn_name="เป็นฐานสิบหก", span=span).to_hex()

    def _fn_from_b64(args: list[Any], span: SourceSpan) -> ThaiBytes:
        text = _require_str(args[0], fn_name="จากฐานหกสิบสี่", span=span)
        opts = extract_options(args, 1, fn_name="จากฐานหกสิบสี่", allowed_keys=_OPTS_B64, span=span)
        urlsafe = opt_bool(opts, "สำหรับ_URL", False, fn_name="จากฐานหกสิบสี่", span=span)
        return ThaiBytes.from_base64(text, urlsafe=urlsafe, span=span)

    def _fn_to_b64(args: list[Any], span: SourceSpan) -> str:
        b = _require_bytes(args[0], fn_name="เป็นฐานหกสิบสี่", span=span)
        opts = extract_options(args, 1, fn_name="เป็นฐานหกสิบสี่", allowed_keys=_OPTS_B64, span=span)
        urlsafe = opt_bool(opts, "สำหรับ_URL", False, fn_name="เป็นฐานหกสิบสี่", span=span)
        return b.to_base64(urlsafe=urlsafe)

    def _fn_concat(args: list[Any], span: SourceSpan) -> ThaiBytes:
        left = _require_bytes(args[0], fn_name="ต่อ", span=span)
        right = _require_bytes(args[1], fn_name="ต่อ", span=span)
        return left.concat(right, span=span)

    def _fn_new_builder(_args: list[Any], _span: SourceSpan) -> ThaiDict:
        builder = ThaiBytesBuilder()

        def _b_write(w_args: list[Any], w_span: SourceSpan) -> int:
            val = w_args[0]
            if isinstance(val, ThaiBytes):
                return builder.write(val, span=w_span)
            if isinstance(val, str):
                return builder.write(ThaiBytes.from_utf8(val, span=w_span), span=w_span)
            if isinstance(val, list):
                return builder.write(ThaiBytes.from_int_list(val, span=w_span), span=w_span)
            raise make_e5xx(
                "E512",
                reason_th=f'ไม่สามารถเขียนชนิด "{type_name_th(val)}" ลงในตัวสร้างไบต์ได้',
                reason_key="builder_bad_type",
                span=w_span,
            )

        def _b_seal(_s_args: list[Any], s_span: SourceSpan) -> ThaiBytes:
            return builder.seal(span=s_span)

        def _b_consumed(_c_args: list[Any], _c_span: SourceSpan) -> bool:
            return builder.consumed

        d = ThaiDict()
        d.set_item("เขียน", BuiltinFunction("เขียน", 1, _b_write), span=_span)
        d.set_item("ปิดผนึก", BuiltinFunction("ปิดผนึก", 0, _b_seal), span=_span)
        d.set_item("ใช้แล้ว", BuiltinFunction("ใช้แล้ว", 0, _b_consumed), span=_span)
        return d

    def _fn_new_stream_decoder(_args: list[Any], _span: SourceSpan) -> ThaiDict:
        dec = ThaiUtf8StreamDecoder()

        def _d_push(p_args: list[Any], p_span: SourceSpan) -> str:
            return dec.push(_require_bytes(p_args[0], fn_name="ป้อน", span=p_span), span=p_span)

        def _d_finish(_f_args: list[Any], f_span: SourceSpan) -> str:
            return dec.finish(span=f_span)

        d = ThaiDict()
        d.set_item("ป้อน", BuiltinFunction("ป้อน", 1, _d_push), span=_span)
        d.set_item("จบ", BuiltinFunction("จบ", 0, _d_finish), span=_span)
        return d

    exports = {
        "จากข้อความ": BuiltinFunction("จากข้อความ", 1, _fn_from_text),
        "เป็นข้อความ": BuiltinFunction("เป็นข้อความ", 1, _fn_to_text),
        "จากรายการ": BuiltinFunction("จากรายการ", 1, _fn_from_list),
        "เป็นรายการ": BuiltinFunction("เป็นรายการ", 1, _fn_to_list),
        "จากฐานสิบหก": BuiltinFunction("จากฐานสิบหก", 1, _fn_from_hex),
        "เป็นฐานสิบหก": BuiltinFunction("เป็นฐานสิบหก", 1, _fn_to_hex),
        "จากฐานหกสิบสี่": BuiltinFunction("จากฐานหกสิบสี่", None, _fn_from_b64, min_arity=1, max_arity=2),
        "เป็นฐานหกสิบสี่": BuiltinFunction("เป็นฐานหกสิบสี่", None, _fn_to_b64, min_arity=1, max_arity=2),
        "ต่อ": BuiltinFunction("ต่อ", 2, _fn_concat),
        "สร้างตัวสร้างไบต์": BuiltinFunction("สร้างตัวสร้างไบต์", 0, _fn_new_builder),
        "ตัวถอดรหัสสตรีม": BuiltinFunction("ตัวถอดรหัสสตรีม", 0, _fn_new_stream_decoder),
    }
    return ThaiCodeModule(name=MODULE_NAME_BYTES, exports=exports, path=MODULE_NAME_BYTES)
