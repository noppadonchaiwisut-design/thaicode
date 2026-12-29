"""Runtime value semantics, ThaiDict, callable objects, and slotted lexical Environment.

Implements ThaiCode v0.2 Spec Sections 4 & 5:
- Unboxed Python primitives with strict ``bool``-before-``int`` discrimination
  (``type(val) is int`` via ``TypeGuard[int]``).
- ``ThaiDict`` with zero-allocation ``_BoolKey`` singletons, NFC key fast-path,
  ``_mutation_version`` iteration guard (``E307``), and ``@reprlib.recursive_repr``.
- Truthiness: only ``ว่าง`` (``None``) and ``เท็จ`` (``False``) are falsy (``{}`` is truthy).
- Equality: cross-type returns ``False``, IEEE 754 ``NaN != NaN``, cycle-safe lists & dicts.
- Display formatting: catches ``int_max_str_digits`` ``ValueError`` as ``E302``.
- Slotted ``Environment`` with iterative ``ancestor`` / ``get_at`` / ``assign_at``.
"""

from __future__ import annotations

import json
import math
import reprlib
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, TypeGuard

from thaicode._compat import is_frozen_dict, make_frozen_dict
from thaicode.ast_nodes import Stmt
from thaicode.diagnostics import (
    make_e301,
    make_e302,
    make_e306,
    make_e307,
    suggest_keyword,
)
from thaicode.runtime_types import ThaiBytes, ThaiResource
from thaicode.tokens import SourceSpan

# Valid Thai type names accepted by ชนิด() and ตรวจชนิด() (v1.1.0: 10 types)
VALID_TYPE_NAMES: frozenset[str] = frozenset(
    {
        "ว่าง",
        "ตรรกะ",
        "ตัวเลข",
        "ข้อความ",
        "รายการ",
        "พจนานุกรม",
        "ฟังก์ชัน",
        "โมดูล",
        "ไบต์",
        "ทรัพยากร",
    }
)

_FALLBACK_SPAN = SourceSpan(0, 0, 1, 1, 1, 1, 1)


def is_number(val: Any) -> bool:
    """Return True if ``val`` is a ThaiCode number (``int`` or ``float``, never ``bool``)."""
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def is_int_strict(val: Any) -> TypeGuard[int]:
    """Return True if ``val`` is a strict ``int`` (excluding ``bool`` — v0.2 Spec 5.2)."""
    return type(val) is int


class _BoolKey:
    """Zero-allocation singleton key wrapper separating ``bool`` from ``int`` in ``ThaiDict``."""

    __slots__ = ("value",)

    def __init__(self, value: bool) -> None:
        self.value: bool = value

    def __hash__(self) -> int:
        return hash((_BoolKey, self.value))

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _BoolKey) and self.value is other.value

    def __repr__(self) -> str:
        return "จริง" if self.value else "เท็จ"


_TRUE_KEY = _BoolKey(True)
_FALSE_KEY = _BoolKey(False)


class ThaiDict:
    """ThaiCode v0.2 dictionary preserving insertion order and strict key semantics.

    - String keys stay plain NFC ``str`` (using ``is_normalized("NFC", ...)`` fast-path)
      to retain CPython's ``PyDictUnicodeEntry`` optimization.
    - ``bool`` keys map to zero-allocation singletons ``_TRUE_KEY`` / ``_FALSE_KEY``
      so ``จริง`` / ``เท็จ`` never collide with ``1`` / ``0``.
    - Numeric keys preserve arithmetic equality (``1 == 1.0``, ``-0.0 == 0.0 == 0``)
      while rejecting ``NaN`` with ``E302`` to prevent zombie keys.
    - Tracks ``_mutation_version`` across key additions/deletions to detect
      same-size mutations during iteration (``E307``).
    """

    __slots__ = ("_data", "_mutation_version")
    __hash__ = None  # type: ignore[assignment]

    def __init__(self) -> None:
        self._data: dict[Any, Any] = {}
        self._mutation_version: int = 0

    @staticmethod
    def canonicalize_key(key: Any, *, span: SourceSpan) -> Any:
        """Validate and canonicalize ``key`` for storage/lookup in ``ThaiDict``."""
        if isinstance(key, str):
            return key if unicodedata.is_normalized("NFC", key) else unicodedata.normalize("NFC", key)
        if isinstance(key, bool):
            return _TRUE_KEY if key else _FALSE_KEY
        if type(key) is int:
            return key
        if isinstance(key, float):
            if math.isnan(key):
                raise make_e302(
                    span=span,
                    message_override='ไม่สามารถใช้ค่า NaN เป็นคีย์ของ "พจนานุกรม" ได้',
                    hint_override="ใช้ข้อความ ตัวเลขปกติ ตรรกะ หรือ ว่าง เป็นคีย์แทน",
                    internal_ctx={"rule": "dict_nan_key"},
                )
            return key
        if key is None:
            return None
        if isinstance(key, ThaiBytes):
            return key
        raise make_e302(
            span=span,
            message_override=(
                f'ไม่สามารถใช้ค่าชนิด "{type_name_th(key)}" เป็นคีย์ของ "พจนานุกรม" ได้'
            ),
            hint_override='คีย์ของพจนานุกรมต้องเป็นชนิด "ข้อความ", "ตัวเลข", "ตรรกะ", หรือ "ว่าง" เท่านั้น',
            internal_ctx={"rule": "dict_unhashable_key", "type": type_name_th(key)},
        )

    @staticmethod
    def unwrap_key(internal_key: Any) -> Any:
        """Convert an internal storage key back into its public ThaiCode value."""
        if isinstance(internal_key, _BoolKey):
            return internal_key.value
        return internal_key

    def get_item(self, key: Any, *, span: SourceSpan) -> Any:
        """Look up ``key`` in the dictionary or raise ``E306`` if missing."""
        ckey = self.canonicalize_key(key, span=span)
        if ckey in self._data:
            return self._data[ckey]
        raise make_e306(
            key_repr=_format_value_impl(key, set(), in_container=True, span=span),
            span=span,
            internal_ctx={"rule": "dict_key_not_found"},
        )

    def set_item(self, key: Any, value: Any, *, span: SourceSpan) -> None:
        """Insert or update ``key``; bumps ``_mutation_version`` only on new keys."""
        ckey = self.canonicalize_key(key, span=span)
        is_new = ckey not in self._data
        self._data[ckey] = value
        if is_new:
            self._mutation_version += 1

    def delete_item(self, key: Any, *, span: SourceSpan) -> Any:
        """Delete ``key``, bump ``_mutation_version``, and return its old value (or ``E306``)."""
        ckey = self.canonicalize_key(key, span=span)
        if ckey not in self._data:
            raise make_e306(
                key_repr=_format_value_impl(key, set(), in_container=True, span=span),
                span=span,
                internal_ctx={"rule": "dict_delete_key_not_found"},
            )
        old_val = self._data.pop(ckey)
        self._mutation_version += 1
        return old_val

    def has_key(self, key: Any, *, span: SourceSpan) -> bool:
        """Return True if ``key`` exists in the dictionary (after canonicalization)."""
        ckey = self.canonicalize_key(key, span=span)
        return ckey in self._data

    def keys_list(self) -> list[Any]:
        """Return a new list of all public keys in insertion order."""
        return [self.unwrap_key(k) for k in self._data]

    def iter_keys(self, *, span: SourceSpan | None = None) -> Iterator[Any]:
        """Iterate public keys while guarding against structural mutation (``E307``)."""
        err_span = span if span is not None else _FALLBACK_SPAN
        expected_version = self._mutation_version
        snapshot = list(self._data.keys())
        for internal_key in snapshot:
            if self._mutation_version != expected_version:
                raise make_e307(
                    span=err_span,
                    internal_ctx={
                        "rule": "dict_mutated_during_iteration",
                        "expected_version": expected_version,
                        "actual_version": self._mutation_version,
                    },
                )
            yield self.unwrap_key(internal_key)
        if self._mutation_version != expected_version:
            raise make_e307(
                span=err_span,
                internal_ctx={
                    "rule": "dict_mutated_during_iteration",
                    "expected_version": expected_version,
                    "actual_version": self._mutation_version,
                },
            )

    def __iter__(self) -> Iterator[Any]:
        return self.iter_keys()

    def __len__(self) -> int:
        return len(self._data)

    @reprlib.recursive_repr("{...}")
    def __repr__(self) -> str:
        items = [
            f"{_repr_container_item(self.unwrap_key(k))}: {_repr_container_item(v)}"
            for k, v in self._data.items()
        ]
        return "{" + ", ".join(items) + "}"

    def __str__(self) -> str:
        return self.__repr__()


class _RecursiveListRepr:
    """Internal list wrapper decorated with ``@reprlib.recursive_repr`` (v0.2 Spec 5.3)."""

    __slots__ = ("items",)

    def __init__(self, items: list[Any]) -> None:
        self.items = items

    @reprlib.recursive_repr("[...]")
    def __repr__(self) -> str:
        return "[" + ", ".join(_repr_container_item(item) for item in self.items) + "]"


def _repr_container_item(val: Any) -> str:
    if val is None:
        return "ว่าง"
    if isinstance(val, bool):
        return "จริง" if val else "เท็จ"
    if isinstance(val, str):
        return json.dumps(val, ensure_ascii=False)
    if isinstance(val, list):
        return repr(_RecursiveListRepr(val))
    if isinstance(val, ThaiDict):
        return repr(val)
    if isinstance(val, (UserFunction, BuiltinFunction)):
        return f"<ฟังก์ชัน {val.name}>"
    if isinstance(val, ThaiCodeModule):
        return repr(val)
    if isinstance(val, (ThaiBytes, ThaiResource)):
        return repr(val)
    return str(val)


def type_name_th(val: Any) -> str:
    """Return the Thai type name of ``val`` (checking ``bool`` strictly before ``int``)."""
    if val is None:
        return "ว่าง"
    if isinstance(val, bool):
        return "ตรรกะ"
    if isinstance(val, (int, float)):
        return "ตัวเลข"
    if isinstance(val, str):
        return "ข้อความ"
    if isinstance(val, ThaiBytes):
        return "ไบต์"
    if isinstance(val, ThaiResource):
        return "ทรัพยากร"
    if isinstance(val, list):
        return "รายการ"
    if isinstance(val, ThaiDict):
        return "พจนานุกรม"
    if isinstance(val, (UserFunction, BuiltinFunction)):
        return "ฟังก์ชัน"
    if isinstance(val, ThaiCodeModule):
        return "โมดูล"
    return type(val).__name__


def is_truthy(val: Any) -> bool:
    """ThaiCode v0.2 truthiness rule (Spec 5.3).

    Only ``ว่าง`` (``None``) and ``เท็จ`` (``False``) are falsy;
    ``0``, ``0.0``, ``""``, ``[]``, ``{}``, and functions are all truthy.
    """
    return val is not None and val is not False


def is_equal(a: Any, b: Any) -> bool:
    """ThaiCode v0.2 equality rule with cycle-safe list and ``ThaiDict`` comparison."""
    return _is_equal_impl(a, b, set())


def _is_equal_impl(a: Any, b: Any, seen: set[tuple[int, int]]) -> bool:
    # Separate bool from int strictly (จริง != 1, เท็จ != 0).
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b

    if a is None or b is None:
        return a is b

    if is_number(a) and is_number(b):
        # Preserves IEEE 754 NaN != NaN and int/float numeric equality (1 == 1.0).
        return bool(a == b)

    if isinstance(a, str) and isinstance(b, str):
        return a == b

    if isinstance(a, ThaiBytes) and isinstance(b, ThaiBytes):
        return a == b

    if isinstance(a, ThaiResource) and isinstance(b, ThaiResource):
        return a is b

    if isinstance(a, list) and isinstance(b, list):
        if a is b:
            return True
        if len(a) != len(b):
            return False
        pair = (id(a), id(b))
        if pair in seen:
            return True
        seen.add(pair)
        try:
            for item_a, item_b in zip(a, b):
                if not _is_equal_impl(item_a, item_b, seen):
                    return False
            return True
        finally:
            seen.remove(pair)

    if isinstance(a, ThaiDict) and isinstance(b, ThaiDict):
        if a is b:
            return True
        if len(a._data) != len(b._data):
            return False
        pair = (id(a), id(b))
        if pair in seen:
            return True
        seen.add(pair)
        try:
            for key, val_a in a._data.items():
                if key not in b._data:
                    return False
                if not _is_equal_impl(val_a, b._data[key], seen):
                    return False
            return True
        finally:
            seen.remove(pair)

    if isinstance(a, (UserFunction, BuiltinFunction)) and isinstance(
        b, (UserFunction, BuiltinFunction)
    ):
        return a is b

    if isinstance(a, ThaiCodeModule) and isinstance(b, ThaiCodeModule):
        return a is b

    # Cross-type comparisons always yield False without crashing.
    return False


# Helpful hints when users type common Python/JS names instead of ThaiCode built-ins/constants
_FOREIGN_IDENT_HINTS: dict[str, str] = {
    "print": "แสดง",
    "True": "จริง",
    "true": "จริง",
    "False": "เท็จ",
    "false": "เท็จ",
    "None": "ว่าง",
    "null": "ว่าง",
    "len": "ขนาด",
    "str": "ข้อความ",
    "abs": "ค่าสัมบูรณ์",
    "int": "ตัวเลข",
    "float": "ตัวเลข",
}


def format_value(val: Any, *, span: SourceSpan | None = None) -> str:
    """Format a ThaiCode runtime value for ``แสดง()``, ``ข้อความ()``, and REPL echo."""
    return _format_value_impl(val, set(), in_container=False, span=span)


def _format_value_impl(
    val: Any,
    seen: set[int],
    *,
    in_container: bool,
    span: SourceSpan | None = None,
) -> str:
    if val is None:
        return "ว่าง"
    if isinstance(val, bool):
        return "จริง" if val else "เท็จ"
    if isinstance(val, (int, float)):
        if isinstance(val, float) and val == 0.0:
            return "0.0"
        try:
            return str(val)
        except ValueError:
            err_span = span if span is not None else _FALLBACK_SPAN
            raise make_e302(
                span=err_span,
                message_override=(
                    "ไม่สามารถแปลงจำนวนเต็มเป็นข้อความได้ เนื่องจากมีจำนวนหลักเกินขีดจำกัด (4,300 หลัก)"
                ),
                hint_override="ลดขนาดของตัวเลขก่อนแสดงผลหรือแปลงเป็นข้อความ",
                internal_ctx={"rule": "int_max_str_digits"},
            ) from None
    if isinstance(val, str):
        if in_container:
            return json.dumps(val, ensure_ascii=False)
        return val
    if isinstance(val, list):
        obj_id = id(val)
        if obj_id in seen:
            return "[...]"
        seen.add(obj_id)
        try:
            inner = ", ".join(
                _format_value_impl(item, seen, in_container=True, span=span)
                for item in val
            )
            return f"[{inner}]"
        finally:
            seen.remove(obj_id)
    if isinstance(val, ThaiDict):
        obj_id = id(val)
        if obj_id in seen:
            return "{...}"
        seen.add(obj_id)
        try:
            inner = ", ".join(
                f"{_format_value_impl(val.unwrap_key(k), seen, in_container=True, span=span)}: "
                f"{_format_value_impl(v, seen, in_container=True, span=span)}"
                for k, v in val._data.items()
            )
            return "{" + inner + "}"
        finally:
            seen.remove(obj_id)
    if isinstance(val, (UserFunction, BuiltinFunction)):
        return f"<ฟังก์ชัน {val.name}>"
    if isinstance(val, ThaiCodeModule):
        return repr(val)
    return str(val)


class ThaiCodeModule:
    """Immutable ThaiCode module object holding frozen public exports (v0.3 Spec 5.1).

    Uses Python 3.15 native ``frozendict`` (PEP 814) for O(1) read-only member
    lookup and sets ``__hash__ = None`` so modules cannot be used as ``ThaiDict``
    keys (raising ``E302``).
    """

    __slots__ = ("name", "path", "exports")
    __hash__ = None  # type: ignore[assignment]

    def __init__(
        self,
        name: str,
        exports: dict[str, Any] | Any,
        *,
        path: str | None = None,
    ) -> None:
        self.name: str = name
        self.path: str | None = path
        self.exports: Any = (
            exports if is_frozen_dict(exports) else make_frozen_dict(exports)
        )

    def __repr__(self) -> str:
        return f"<โมดูล '{self.name}'>"

    def __str__(self) -> str:
        return self.__repr__()


@dataclass(frozen=True, slots=True)
class UserFunction:
    """User-defined ThaiCode function capturing its lexical ``defining_env`` and ``module_env``."""

    name: str
    params: tuple[str, ...]
    body: tuple[Stmt, ...]
    defining_env: Environment
    decl_span: SourceSpan
    module_env: Environment | None = None
    decl_source: str | None = None
    decl_filename: str | None = None

    def __repr__(self) -> str:
        return f"<ฟังก์ชัน {self.name}>"


@dataclass(frozen=True, slots=True)
class BuiltinFunction:
    """Built-in Thai standard library function.

    - ``arity: int`` enforces an exact argument count (used by the 16 core built-ins).
    - ``arity=None`` with ``min_arity`` / ``max_arity`` enforces an inclusive range
      for stdlib functions accepting optional arguments (such as ``ThaiDict`` options).
    - ``arity=None`` with both bounds ``None`` allows unlimited variadic arguments.
    """

    name: str
    arity: int | None  # None means variadic (0..N) or bounded by min_arity..max_arity
    fn: Callable[[list[Any], SourceSpan], Any]
    min_arity: int | None = None
    max_arity: int | None = None

    def __repr__(self) -> str:
        return f"<ฟังก์ชัน {self.name}>"


class Environment:
    """Slotted lexical scope frame linked as a Parent-Pointer Tree (Spec 5.2).

    Uses iterative ``while env is not None:`` traversal instead of recursion.
    """

    __slots__ = ("values", "enclosing", "allow_redefine")

    def __init__(
        self,
        enclosing: Environment | None = None,
        *,
        allow_redefine: bool = False,
    ) -> None:
        self.values: dict[str, Any] = {}
        self.enclosing: Environment | None = enclosing
        self.allow_redefine: bool = allow_redefine

    def define(
        self,
        name: str,
        value: Any,
        *,
        span: SourceSpan | None = None,
    ) -> None:
        """Bind ``name`` in the current scope frame.

        Shadowing an outer frame is allowed, while re-declaring an existing name
        in the same frame raises ``E302`` unless ``allow_redefine`` is True
        (global REPL mode).
        """
        if not self.allow_redefine and name in self.values:
            err_span = span if span is not None else SourceSpan(0, 0, 1, 1, 1, 1, 1)
            raise make_e302(
                span=err_span,
                message_override=f'ชื่อ "{name}" ถูกประกาศไว้แล้วในขอบเขตเดียวกัน',
                hint_override=f'หากต้องการแก้ไขค่าเดิม ให้ใช้ "{name} = ..." แทนคำว่า "ให้"',
                internal_ctx={"rule": "duplicate_define_in_scope", "name": name},
            )
        self.values[name] = value

    def get(self, name: str, *, span: SourceSpan) -> Any:
        """Look up ``name`` iteratively along the enclosing environment chain."""
        env: Environment | None = self
        while env is not None:
            if name in env.values:
                return env.values[name]
            env = env.enclosing

        suggestion = suggest_keyword(name, self.visible_names())
        if suggestion is None:
            suggestion = _FOREIGN_IDENT_HINTS.get(name)
        raise make_e301(
            name=name,
            span=span,
            suggestion=suggestion,
            internal_ctx={"rule": "undefined_name_get", "name": name},
        )

    def assign(self, name: str, value: Any, *, span: SourceSpan) -> None:
        """Assign ``value`` to the nearest enclosing frame defining ``name``."""
        env: Environment | None = self
        while env is not None:
            if name in env.values:
                env.values[name] = value
                return
            env = env.enclosing

        suggestion = suggest_keyword(name, self.visible_names())
        if suggestion is None:
            suggestion = _FOREIGN_IDENT_HINTS.get(name)
        raise make_e301(
            name=name,
            span=span,
            suggestion=suggestion,
            internal_ctx={"rule": "undefined_name_assign", "name": name},
        )

    def ancestor(self, distance: int) -> Environment:
        """Walk ``distance`` parent links iteratively and return that scope frame."""
        env: Environment = self
        for _ in range(distance):
            if env.enclosing is None:
                raise RuntimeError(
                    f"Static resolver hop distance {distance} exceeded environment chain"
                )
            env = env.enclosing
        return env

    def get_at(self, distance: int, name: str, *, span: SourceSpan) -> Any:
        """Read ``name`` directly from the resolved ancestor frame at ``distance``."""
        target = self.ancestor(distance)
        if name in target.values:
            return target.values[name]
        suggestion = suggest_keyword(name, self.visible_names())
        if suggestion is None:
            suggestion = _FOREIGN_IDENT_HINTS.get(name)
        raise make_e301(
            name=name,
            span=span,
            suggestion=suggestion,
            internal_ctx={
                "rule": "undefined_name_get_at",
                "name": name,
                "distance": distance,
            },
        )

    def assign_at(
        self,
        distance: int,
        name: str,
        value: Any,
        *,
        span: SourceSpan,
    ) -> None:
        """Assign ``value`` directly into the resolved ancestor frame at ``distance``."""
        target = self.ancestor(distance)
        if name in target.values:
            target.values[name] = value
            return
        suggestion = suggest_keyword(name, self.visible_names())
        if suggestion is None:
            suggestion = _FOREIGN_IDENT_HINTS.get(name)
        raise make_e301(
            name=name,
            span=span,
            suggestion=suggestion,
            internal_ctx={
                "rule": "undefined_name_assign_at",
                "name": name,
                "distance": distance,
            },
        )

    def visible_names(self) -> list[str]:
        """Collect all variable and function names visible from this scope."""
        names: list[str] = []
        seen: set[str] = set()
        env: Environment | None = self
        while env is not None:
            for key in env.values:
                if key not in seen:
                    seen.add(key)
                    names.append(key)
            env = env.enclosing
        return names
