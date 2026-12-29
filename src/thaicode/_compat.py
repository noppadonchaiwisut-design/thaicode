"""Python 3.14 (Pyodide 314.0.8) / Python 3.15+ compatibility shims for ThaiCode.

Zero-Dependency compatibility layer preserving 100% native PEP 814 ``frozendict``
and PEP 661 ``sentinel`` behavior on Python 3.15+, while falling back cleanly to
``types.MappingProxyType`` and a lightweight slotted sentinel on Python 3.14
(used by Pyodide 314.0.8 in the Static Web Playground).
"""

from __future__ import annotations

import builtins
import unicodedata
from bisect import bisect_right
from collections.abc import Iterable, Iterator, Mapping
from types import MappingProxyType
from typing import Any

_NATIVE_FROZENDICT: Any = getattr(builtins, "frozendict", None)
_NATIVE_SENTINEL: Any = getattr(builtins, "sentinel", None)
_NATIVE_ITER_GRAPHEMES: Any = getattr(unicodedata, "iter_graphemes", None)

HAS_NATIVE_FROZENDICT: bool = isinstance(_NATIVE_FROZENDICT, type)
HAS_NATIVE_SENTINEL: bool = callable(_NATIVE_SENTINEL)
HAS_NATIVE_ITER_GRAPHEMES: bool = callable(_NATIVE_ITER_GRAPHEMES)
UCD_VERSION: str = unicodedata.unidata_version


class _CompatSentinel:
    """Identity-compared immutable sentinel fallback for Python < 3.15."""

    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        self._name: str = name

    def __repr__(self) -> str:
        return f"<{self._name}>"

    def __str__(self) -> str:
        return self.__repr__()

    def __eq__(self, other: object) -> bool:
        return self is other

    def __hash__(self) -> int:
        return id(self)


def make_frozen_dict(
    mapping: Mapping[Any, Any] | Iterable[tuple[Any, Any]] = (),
    *,
    _force_fallback: bool = False,
) -> Any:
    """Return an immutable mapping: native ``frozendict`` on Python 3.15+,
    or a defensive ``MappingProxyType(dict(...))`` on Python < 3.15.
    """
    if HAS_NATIVE_FROZENDICT and not _force_fallback:
        return _NATIVE_FROZENDICT(mapping)
    return MappingProxyType(dict(mapping))


def is_frozen_dict(obj: Any, *, _force_fallback: bool = False) -> bool:
    """Return True if ``obj`` is already a frozen mapping for the active runtime."""
    if HAS_NATIVE_FROZENDICT and not _force_fallback:
        return isinstance(obj, _NATIVE_FROZENDICT)
    return isinstance(obj, MappingProxyType)


def make_sentinel(name: str, *, _force_fallback: bool = False) -> Any:
    """Return a unique sentinel object: native ``sentinel(name)`` on Python 3.15+,
    or ``_CompatSentinel(name)`` on Python < 3.15.
    """
    if HAS_NATIVE_SENTINEL and not _force_fallback:
        return _NATIVE_SENTINEL(name)
    return _CompatSentinel(name)


_ZWJ: str = "\u200d"
_REGIONAL_START: int = 0x1F1E6
_REGIONAL_END: int = 0x1F1FF
# UAX #29 GB9a Thai/Lao SpacingMark code points (SARA AM / LAO AM attach to cluster)
_THAI_LAO_SPACING_MARKS: frozenset[str] = frozenset({"\u0e33", "\u0eb3"})


def _is_regional_indicator(ch: str) -> bool:
    cp = ord(ch)
    return _REGIONAL_START <= cp <= _REGIONAL_END


def _is_grapheme_extend(ch: str) -> bool:
    """Return True for UAX #29 Extend characters (Mn, Me, ZWNJ, VS, Emoji modifiers)."""
    if ch == _ZWJ:
        return False
    if ch == "\u200c":  # ZWNJ has Grapheme_Cluster_Break=Extend in UAX #29
        return True
    cp = ord(ch)
    if 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF:
        return True
    if 0x1F3FB <= cp <= 0x1F3FF:
        return True
    cat = unicodedata.category(ch)
    return cat in ("Mn", "Me")


def _is_spacing_mark(ch: str) -> bool:
    """Return True for UAX #29 SpacingMark characters (Mc plus Thai/Lao SARA AM)."""
    if ch in _THAI_LAO_SPACING_MARKS:
        return True
    return unicodedata.category(ch) == "Mc"


def _is_grapheme_control(ch: str) -> bool:
    """Return True for UAX #29 Control/CR/LF (excluding ZWJ and ZWNJ)."""
    if ch in ("\r", "\n"):
        return True
    if ch in ("\u200c", _ZWJ):
        return False
    cat = unicodedata.category(ch)
    return cat in ("Cc", "Zl", "Zp") or (cat == "Cf" and ord(ch) in (0x00AD, 0x061C, 0x180E, 0x200B, 0x200E, 0x200F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2060, 0x2066, 0x2067, 0x2068, 0x2069, 0xFEFF))


# Exact UCD 17.0.0 Extended_Pictographic code-point ranges (UAX #29 GB11)
# Automatically excludes Regional Indicators (0x1F1E6..0x1F1FF),
# Emoji Modifiers (0x1F3FB..0x1F3FF), and non-emoji Symbol_Other (So) characters.
_EXTENDED_PICTOGRAPHIC_STARTS: tuple[int, ...] = (
    0x00A9, 0x00AE, 0x203C, 0x2049, 0x2122, 0x2139, 0x2194, 0x21A9,
    0x231A, 0x2328, 0x23CF, 0x23E9, 0x23F8, 0x24C2, 0x25AA, 0x25B6,
    0x25C0, 0x25FB, 0x2600, 0x260E, 0x2611, 0x2614, 0x2618, 0x261D,
    0x2620, 0x2622, 0x2626, 0x262A, 0x262E, 0x2638, 0x2640, 0x2642,
    0x2648, 0x265F, 0x2663, 0x2665, 0x2668, 0x267B, 0x267E, 0x2692,
    0x2699, 0x269B, 0x26A0, 0x26A7, 0x26AA, 0x26B0, 0x26BD, 0x26C4,
    0x26C8, 0x26CE, 0x26D1, 0x26D3, 0x26E9, 0x26F0, 0x26F7, 0x26FD,
    0x2702, 0x2705, 0x2708, 0x270F, 0x2712, 0x2714, 0x2716, 0x271D,
    0x2721, 0x2728, 0x2733, 0x2744, 0x2747, 0x274C, 0x274E, 0x2753,
    0x2757, 0x2763, 0x2795, 0x27A1, 0x27B0, 0x27BF, 0x2934, 0x2B05,
    0x2B1B, 0x2B50, 0x2B55, 0x3030, 0x303D, 0x3297, 0x3299, 0x1F004,
    0x1F02C, 0x1F094, 0x1F0AF, 0x1F0C0, 0x1F0CF, 0x1F0F6, 0x1F170, 0x1F17E,
    0x1F18E, 0x1F191, 0x1F1AE, 0x1F201, 0x1F21A, 0x1F22F, 0x1F232, 0x1F23C,
    0x1F249, 0x1F266, 0x1F324, 0x1F396, 0x1F399, 0x1F39E, 0x1F3F3, 0x1F3F7,
    0x1F400, 0x1F4FF, 0x1F549, 0x1F550, 0x1F56F, 0x1F573, 0x1F587, 0x1F58A,
    0x1F590, 0x1F595, 0x1F5A4, 0x1F5A8, 0x1F5B1, 0x1F5BC, 0x1F5C2, 0x1F5D1,
    0x1F5DC, 0x1F5E1, 0x1F5E3, 0x1F5E8, 0x1F5EF, 0x1F5F3, 0x1F5FA, 0x1F680,
    0x1F6CB, 0x1F6D5, 0x1F6E9, 0x1F6EB, 0x1F6F3, 0x1F7DA, 0x1F80C, 0x1F848,
    0x1F85A, 0x1F888, 0x1F8AE, 0x1F8BC, 0x1F8C2, 0x1F8D9, 0x1F90C, 0x1F93C,
    0x1F947, 0x1FA58, 0x1FA6E, 0x1FC00,
)
_EXTENDED_PICTOGRAPHIC_ENDS: tuple[int, ...] = (
    0x00A9, 0x00AE, 0x203C, 0x2049, 0x2122, 0x2139, 0x2199, 0x21AA,
    0x231B, 0x2328, 0x23CF, 0x23F3, 0x23FA, 0x24C2, 0x25AB, 0x25B6,
    0x25C0, 0x25FE, 0x2604, 0x260E, 0x2611, 0x2615, 0x2618, 0x261D,
    0x2620, 0x2623, 0x2626, 0x262A, 0x262F, 0x263A, 0x2640, 0x2642,
    0x2653, 0x2660, 0x2663, 0x2666, 0x2668, 0x267B, 0x267F, 0x2697,
    0x2699, 0x269C, 0x26A1, 0x26A7, 0x26AB, 0x26B1, 0x26BE, 0x26C5,
    0x26C8, 0x26CF, 0x26D1, 0x26D4, 0x26EA, 0x26F5, 0x26FA, 0x26FD,
    0x2702, 0x2705, 0x270D, 0x270F, 0x2712, 0x2714, 0x2716, 0x271D,
    0x2721, 0x2728, 0x2734, 0x2744, 0x2747, 0x274C, 0x274E, 0x2755,
    0x2757, 0x2764, 0x2797, 0x27A1, 0x27B0, 0x27BF, 0x2935, 0x2B07,
    0x2B1C, 0x2B50, 0x2B55, 0x3030, 0x303D, 0x3297, 0x3299, 0x1F004,
    0x1F02F, 0x1F09F, 0x1F0B0, 0x1F0C0, 0x1F0D0, 0x1F0FF, 0x1F171, 0x1F17F,
    0x1F18E, 0x1F19A, 0x1F1E5, 0x1F20F, 0x1F21A, 0x1F22F, 0x1F23A, 0x1F23F,
    0x1F25F, 0x1F321, 0x1F393, 0x1F397, 0x1F39B, 0x1F3F0, 0x1F3F5, 0x1F3FA,
    0x1F4FD, 0x1F53D, 0x1F54E, 0x1F567, 0x1F570, 0x1F57A, 0x1F587, 0x1F58D,
    0x1F590, 0x1F596, 0x1F5A5, 0x1F5A8, 0x1F5B2, 0x1F5BC, 0x1F5C4, 0x1F5D3,
    0x1F5DE, 0x1F5E1, 0x1F5E3, 0x1F5E8, 0x1F5EF, 0x1F5F3, 0x1F64F, 0x1F6C5,
    0x1F6D2, 0x1F6E5, 0x1F6E9, 0x1F6F0, 0x1F6FF, 0x1F7FF, 0x1F80F, 0x1F84F,
    0x1F85F, 0x1F88F, 0x1F8AF, 0x1F8BF, 0x1F8CF, 0x1F8FF, 0x1F93A, 0x1F945,
    0x1F9FF, 0x1FA5F, 0x1FAFF, 0x1FFFD,
)


def _is_extended_pictographic(ch: str) -> bool:
    """Return True iff ``ch`` has Unicode property Extended_Pictographic (UCD 17.0.0)."""
    cp = ord(ch)
    if cp < 0x00A9:
        return False
    idx = bisect_right(_EXTENDED_PICTOGRAPHIC_STARTS, cp) - 1
    return idx >= 0 and cp <= _EXTENDED_PICTOGRAPHIC_ENDS[idx]


def _iter_grapheme_spans_fallback(text: str) -> Iterator[tuple[int, int]]:
    """Zero-Dependency UAX #29 Extended Grapheme Cluster fallback for Python < 3.15 / Pyodide."""
    n = len(text)
    i = 0
    while i < n:
        start = i
        ch = text[i]
        # GB3: CR x LF
        if ch == "\r":
            if i + 1 < n and text[i + 1] == "\n":
                yield (start, i + 2)
                i += 2
            else:
                yield (start, i + 1)
                i += 1
            continue
        # GB4/GB5: Break around Control / LF
        if ch == "\n" or _is_grapheme_control(ch):
            yield (start, i + 1)
            i += 1
            continue
        # GB12/GB13: Regional Indicator pairs (+ GB9: x (Extend | ZWJ | SpacingMark))
        if _is_regional_indicator(ch):
            i += 1
            if i < n and _is_regional_indicator(text[i]):
                i += 1
            while i < n and (_is_grapheme_extend(text[i]) or _is_spacing_mark(text[i]) or text[i] == _ZWJ):
                i += 1
            yield (start, i)
            continue

        # Base character followed by Extend / ZWJ (+ Pictographic chain) / SpacingMark
        gb11_ready = _is_extended_pictographic(ch)
        i += 1
        while i < n:
            nxt = text[i]
            if nxt in ("\r", "\n") or _is_grapheme_control(nxt):
                break
            if _is_grapheme_extend(nxt):
                i += 1
                continue
            if _is_spacing_mark(nxt):
                gb11_ready = False
                i += 1
                continue
            if nxt == _ZWJ:
                i += 1
                # GB11: Extended_Pictographic Extend* ZWJ x Extended_Pictographic
                if gb11_ready and i < n and _is_extended_pictographic(text[i]):
                    i += 1
                    gb11_ready = True
                else:
                    gb11_ready = False
                continue
            break
        yield (start, i)


def iter_grapheme_spans(
    text: str,
    *,
    _force_fallback: bool = False,
) -> Iterator[tuple[int, int]]:
    """Yield ``(start, end)`` code-point spans for each Extended Grapheme Cluster.

    Uses native ``unicodedata.iter_graphemes()`` on Python 3.15+ (UCD 17.0.0)
    and falls back to a Zero-Dependency UAX #29 implementation on Python 3.14 / Pyodide.
    """
    if HAS_NATIVE_ITER_GRAPHEMES and not _force_fallback:
        for seg in _NATIVE_ITER_GRAPHEMES(text):
            yield (seg.start, seg.end)
        return
    yield from _iter_grapheme_spans_fallback(text)


def iter_graphemes(
    text: str,
    *,
    _force_fallback: bool = False,
) -> Iterator[str]:
    """Yield Extended Grapheme Cluster substrings of ``text`` across Python 3.14 & 3.15+."""
    for start, end in iter_grapheme_spans(text, _force_fallback=_force_fallback):
        yield text[start:end]


__all__ = [
    "HAS_NATIVE_FROZENDICT",
    "HAS_NATIVE_ITER_GRAPHEMES",
    "HAS_NATIVE_SENTINEL",
    "UCD_VERSION",
    "_CompatSentinel",
    "is_frozen_dict",
    "iter_grapheme_spans",
    "iter_graphemes",
    "make_frozen_dict",
    "make_sentinel",
]
