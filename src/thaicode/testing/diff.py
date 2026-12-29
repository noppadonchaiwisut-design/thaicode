"""Type-Tagged Structural Diff and Coinductive Equality (D-10) for ``thc test``.

Guarantees strict ThaiCode runtime semantics:
- ``จริง != 1`` and ``เท็จ != 0`` (``bool`` strictly distinct from ``int``)
- ``Decimal(prec=28)`` preserved as exact tagged string
- ``ThaiDict`` insertion key order preserved
- Cycles represented safely with ``{"$ref": "<path>"}`` (zero ``RecursionError``)
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from thaicode.environment import ThaiDict, type_name_th
from thaicode.runtime_types import ThaiBytes


def _structural_equal_impl(
    a: Any,
    b: Any,
    seen: set[tuple[int, int]],
) -> bool:
    # Strict bool-before-int discrimination
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is bool and type(b) is bool and a is b

    if a is None or b is None:
        return a is None and b is None

    if isinstance(a, Decimal) or isinstance(b, Decimal):
        return isinstance(a, Decimal) and isinstance(b, Decimal) and a == b

    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        # NaN != NaN per IEEE 754 / ThaiCode Spec
        if a != a or b != b:
            return False
        return a == b

    if isinstance(a, str) and isinstance(b, str):
        return a == b

    if isinstance(a, ThaiBytes) and isinstance(b, ThaiBytes):
        return a.data == b.data

    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return False
        pair = (id(a), id(b))
        if pair in seen:
            return True
        seen.add(pair)
        return all(_structural_equal_impl(x, y, seen) for x, y in zip(a, b))

    if isinstance(a, ThaiDict) and isinstance(b, ThaiDict):
        keys_a = a.keys_list()
        keys_b = b.keys_list()
        if len(keys_a) != len(keys_b):
            return False
        pair = (id(a), id(b))
        if pair in seen:
            return True
        seen.add(pair)
        # Preserve insertion key order and compare keys + values strictly
        for ka, kb in zip(keys_a, keys_b):
            if not _structural_equal_impl(ka, kb, seen):
                return False
            va = a._data[ThaiDict.canonicalize_key(ka, span=None)]  # type: ignore[arg-type]
            vb = b._data[ThaiDict.canonicalize_key(kb, span=None)]  # type: ignore[arg-type]
            if not _structural_equal_impl(va, vb, seen):
                return False
        return True

    return type(a) is type(b) and a == b


def structural_equal(a: Any, b: Any) -> bool:
    """Coinductive structural equality separating bool/int, Decimal, and ThaiDict key order."""
    return _structural_equal_impl(a, b, set())


def _tag_value_impl(
    val: Any,
    path: str,
    seen: dict[int, str],
) -> Any:
    if val is None:
        return {"$type": "ว่าง", "value": None}
    if isinstance(val, bool):
        return {"$type": "ตรรกะ", "value": val}
    if isinstance(val, Decimal):
        return {"$type": "decimal", "prec": 28, "value": str(val)}
    if type(val) is int:
        return {"$type": "ตัวเลข", "subtype": "int", "value": val}
    if isinstance(val, float):
        return {"$type": "ตัวเลข", "subtype": "float", "value": 0.0 if val == 0.0 else val}
    if isinstance(val, str):
        return {"$type": "ข้อความ", "value": val}
    if isinstance(val, ThaiBytes):
        return {"$type": "ไบต์", "hex": val.data.hex()}
    if isinstance(val, list):
        oid = id(val)
        if oid in seen:
            return {"$ref": seen[oid]}
        seen[oid] = path
        items = [_tag_value_impl(item, f"{path}[{i}]", seen) for i, item in enumerate(val)]
        return {"$type": "รายการ", "items": items}
    if isinstance(val, ThaiDict):
        oid = id(val)
        if oid in seen:
            return {"$ref": seen[oid]}
        seen[oid] = path
        entries: list[dict[str, Any]] = []
        for idx, (ik, v) in enumerate(val._data.items()):
            pk = ThaiDict.unwrap_key(ik)
            entries.append(
                {
                    "key": _tag_value_impl(pk, f"{path}.$key[{idx}]", seen),
                    "value": _tag_value_impl(v, f"{path}[{pk!r}]", seen),
                }
            )
        return {"$type": "พจนานุกรม", "entries": entries}
    return {"$type": type_name_th(val), "repr": repr(val)}


def tag_value(val: Any) -> Any:
    """Serialize any ThaiCode value to a JSON-safe type-tagged structure with ``$ref`` cycles."""
    return _tag_value_impl(val, "$", {})


def _collect_diffs(
    actual: Any,
    expected: Any,
    path: str,
    diffs: list[dict[str, Any]],
    seen: set[tuple[int, int]],
    *,
    limit: int = 20,
) -> None:
    if len(diffs) >= limit:
        return
    if isinstance(actual, bool) != isinstance(expected, bool):
        diffs.append(
            {
                "path": path,
                "kind": "type_mismatch",
                "actual_type": type_name_th(actual),
                "expected_type": type_name_th(expected),
                "actual": tag_value(actual),
                "expected": tag_value(expected),
            }
        )
        return
    if isinstance(actual, list) and isinstance(expected, list):
        pair = (id(actual), id(expected))
        if pair in seen:
            return
        seen.add(pair)
        if len(actual) != len(expected):
            diffs.append(
                {
                    "path": path,
                    "kind": "length_mismatch",
                    "actual_length": len(actual),
                    "expected_length": len(expected),
                }
            )
        for i in range(min(len(actual), len(expected))):
            _collect_diffs(actual[i], expected[i], f"{path}[{i}]", diffs, seen, limit=limit)
        return
    if isinstance(actual, ThaiDict) and isinstance(expected, ThaiDict):
        pair = (id(actual), id(expected))
        if pair in seen:
            return
        seen.add(pair)
        ka = actual.keys_list()
        kb = expected.keys_list()
        if not structural_equal(ka, kb):
            diffs.append(
                {
                    "path": path,
                    "kind": "dict_keys_or_order_mismatch",
                    "actual_keys": [tag_value(k) for k in ka],
                    "expected_keys": [tag_value(k) for k in kb],
                }
            )
            return
        for k in ka:
            ck = ThaiDict.canonicalize_key(k, span=None)  # type: ignore[arg-type]
            _collect_diffs(actual._data[ck], expected._data[ck], f"{path}[{k!r}]", diffs, seen, limit=limit)
        return
    if not structural_equal(actual, expected):
        diffs.append(
            {
                "path": path,
                "kind": "value_mismatch",
                "actual": tag_value(actual),
                "expected": tag_value(expected),
            }
        )


def build_structural_diff(actual: Any, expected: Any) -> dict[str, Any]:
    """Build a structured diff dictionary suitable for NDJSON, TAP YAML, and VS Code TestMessage."""
    diffs: list[dict[str, Any]] = []
    _collect_diffs(actual, expected, "$", diffs, set())
    return {
        "equal": len(diffs) == 0,
        "actual": tag_value(actual),
        "expected": tag_value(expected),
        "differences": diffs,
    }
