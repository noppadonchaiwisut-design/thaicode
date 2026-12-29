"""Built-in standard library module ``มาตรฐาน/ทรัพยากร`` (5-State Handles & LIFO Bracket) for ThaiCode v1.1.0."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from thaicode.diagnostics import LangError, make_e5xx
from thaicode.environment import BuiltinFunction, ThaiCodeModule, type_name_th
from thaicode.runtime_types import (
    PRIORITY_FILE,
    ResourceArena,
    ResourceState,
    ThaiResource,
    value_contains_resource,
)
from thaicode.stdlib.options import extract_options, opt_bool, opt_int
from thaicode.tokens import SourceSpan

MODULE_NAME_RESOURCE: str = "มาตรฐาน/ทรัพยากร"

_OPTS_CLOSE: frozenset[str] = frozenset({"เข้มงวด"})
_OPTS_CREATE: frozenset[str] = frozenset({"ลำดับปิด"})

InvokeCallback = Callable[[Any, list[Any], SourceSpan], Any]


def _require_resource(val: Any, *, fn_name: str, span: SourceSpan) -> ThaiResource:
    if not isinstance(val, ThaiResource):
        raise make_e5xx(
            "E530",
            reason_th=f'ฟังก์ชัน "{fn_name}" ต้องการชนิด "ทรัพยากร" แต่ได้รับ "{type_name_th(val)}"',
            reason_key="expected_resource",
            span=span,
        )
    return val


def create_resource_module(
    arena: ResourceArena | None = None,
    invoke_fn: InvokeCallback | None = None,
) -> ThaiCodeModule:
    """Create the immutable ``มาตรฐาน/ทรัพยากร`` module."""
    active_arena = arena if arena is not None else ResourceArena()

    def _call(callee: Any, args: list[Any], span: SourceSpan) -> Any:
        if invoke_fn is None:
            raise make_e5xx(
                "E540",
                reason_th="รันไทม์ไม่รองรับการเรียก callback ในบริบทนี้",
                reason_key="missing_invoker",
                span=span,
            )
        return invoke_fn(callee, args, span)

    def _fn_close(args: list[Any], span: SourceSpan) -> bool:
        res = _require_resource(args[0], fn_name="ปิด", span=span)
        opts = extract_options(args, 1, fn_name="ปิด", allowed_keys=_OPTS_CLOSE, span=span)
        strict = opt_bool(opts, "เข้มงวด", False, fn_name="ปิด", span=span)
        closed = res.close(strict=strict, span=span)
        if closed:
            active_arena.unregister(res)
        return closed

    def _fn_state(args: list[Any], span: SourceSpan) -> str:
        return _require_resource(args[0], fn_name="สถานะ", span=span).state_name

    def _fn_is_open(args: list[Any], span: SourceSpan) -> bool:
        res = _require_resource(args[0], fn_name="ยังไม่ปิด", span=span)
        return res.state in (ResourceState.OPEN, ResourceState.IN_USE)

    def _fn_create(args: list[Any], span: SourceSpan) -> ThaiResource:
        kind = args[0]
        on_close = args[1]
        if not isinstance(kind, str):
            raise make_e5xx(
                "E540",
                reason_th=f'ชื่อชนิดทรัพยากรต้องเป็นข้อความ แต่ได้รับ "{type_name_th(kind)}"',
                reason_key="resource_kind_not_str",
                span=span,
            )
        opts = extract_options(args, 2, fn_name="สร้าง", allowed_keys=_OPTS_CREATE, span=span)
        priority = opt_int(opts, "ลำดับปิด", PRIORITY_FILE, fn_name="สร้าง", span=span, min_value=1, max_value=100)
        assert priority is not None

        def _closer() -> None:
            _call(on_close, [], span)

        res = ThaiResource(kind=kind, close_fn=_closer, priority=priority)
        active_arena.register(res)
        return res

    def _fn_use_resource(args: list[Any], span: SourceSpan) -> Any:
        res = _require_resource(args[0], fn_name="ใช้ทรัพยากร", span=span)
        body_fn = args[1]
        res.mark_in_use(span=span)
        body_err: BaseException | None = None
        result: Any = None
        try:
            result = _call(body_fn, [res], span)
        except BaseException as exc:  # noqa: BLE001
            body_err = exc
        finally:
            close_err: BaseException | None = None
            try:
                if res.state is ResourceState.IN_USE:
                    res.mark_open()
                if res.state not in (ResourceState.CLOSED, ResourceState.POISONED):
                    res.close(strict=False, span=span)
                    active_arena.unregister(res)
            except BaseException as exc:  # noqa: BLE001
                close_err = exc

            if body_err is not None and close_err is not None:
                cause_dict = {
                    "code": getattr(close_err, "code", type(close_err).__name__),
                    "message": str(close_err),
                }
                if isinstance(body_err, LangError):
                    raise make_e5xx(
                        body_err.code if body_err.code in ("E530", "E531", "E532", "E533", "E534", "E540") else "E540",
                        reason_th=f"{body_err.message} (และปิดทรัพยากรล้มเหลว: {close_err})",
                        reason_key="resource_dual_error",
                        span=span,
                        cause=cause_dict,
                    ) from None
                raise body_err
            if body_err is not None:
                raise body_err
            if close_err is not None:
                raise close_err

        if value_contains_resource(result, res):
            raise make_e5xx(
                "E534",
                reason_th=f'ห้ามส่งคืนหรือปล่อยทรัพยากร "{res.kind}" (#{res.handle_id}) ออกนอกขอบเขต ใช้ทรัพยากร(...)',
                reason_key="resource_escaped_bracket",
                span=span,
            )
        return result

    def _fn_with_arena(args: list[Any], span: SourceSpan) -> Any:
        body_fn = args[0]
        body_err: BaseException | None = None
        result: Any = None
        before_ids = {r.handle_id for r in active_arena.open_handles()}
        try:
            result = _call(body_fn, [], span)
        except BaseException as exc:  # noqa: BLE001
            body_err = exc
        finally:
            # Close handles registered during this scope in priority-LIFO order
            new_handles = [
                r for r in active_arena.open_handles() if r.handle_id not in before_ids
            ]
            sub_arena = ResourceArena()
            for h in new_handles:
                sub_arena.register(h)
                active_arena.unregister(h)
            close_errs = sub_arena.close_all(span=span)
            if body_err is None and close_errs:
                raise close_errs[0]
            if body_err is not None:
                raise body_err
        return result

    exports = {
        "สร้าง": BuiltinFunction("สร้าง", None, _fn_create, min_arity=2, max_arity=3),
        "ใช้ทรัพยากร": BuiltinFunction("ใช้ทรัพยากร", 2, _fn_use_resource),
        "เปิดขอบเขต": BuiltinFunction("เปิดขอบเขต", 1, _fn_with_arena),
        "ปิด": BuiltinFunction("ปิด", None, _fn_close, min_arity=1, max_arity=2),
        "สถานะ": BuiltinFunction("สถานะ", 1, _fn_state),
        "ยังไม่ปิด": BuiltinFunction("ยังไม่ปิด", 1, _fn_is_open),
    }
    return ThaiCodeModule(name=MODULE_NAME_RESOURCE, exports=exports, path=MODULE_NAME_RESOURCE)
