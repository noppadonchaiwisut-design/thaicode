"""Visual display-width calculation and tab expansion for ThaiCode.

Uses ``unicodedata.category`` rather than ``unicodedata.combining`` because
9 of the 16 Thai non-spacing marks (category ``Mn``) have a canonical
combining class of ``0`` in Unicode.
"""

from __future__ import annotations

import unicodedata

DEFAULT_TAB_WIDTH: int = 4
_ZERO_WIDTH_CATEGORIES: frozenset[str] = frozenset({"Mn", "Me", "Cf", "Cc"})
_WIDE_EAST_ASIAN: frozenset[str] = frozenset({"W", "F"})


def char_display_width(ch: str) -> int:
    """Return the terminal display width (0, 1, or 2) of a single character.

    Rules (ThaiCode v0.1 Spec Section 2.5):
    - Categories ``Mn``, ``Me``, ``Cf``, ``Cc`` have width ``0``.
    - ``East_Asian_Width`` of ``W`` or ``F`` has width ``2``.
    - Standard characters including Thai base consonants, spacing vowels,
      and SARA AM (``U+0E33``, category ``Lo``) have width ``1``.
    """
    if len(ch) != 1:
        raise ValueError(f"Expected a single character, got length {len(ch)}")

    if unicodedata.category(ch) in _ZERO_WIDTH_CATEGORIES:
        return 0
    if unicodedata.east_asian_width(ch) in _WIDE_EAST_ASIAN:
        return 2
    return 1


def advance_display_col(
    ch: str,
    current_display_col: int,
    tab_width: int = DEFAULT_TAB_WIDTH,
) -> int:
    """Advance a 1-based visual display column past a single character.

    For ``'\\t'``, advances to the next multiple of ``tab_width`` in visual
    display columns (not code points).
    """
    if tab_width <= 0:
        raise ValueError(f"tab_width must be positive, got {tab_width}")

    if ch == "\t":
        col0 = current_display_col - 1
        next_col0 = ((col0 // tab_width) + 1) * tab_width
        return next_col0 + 1
    return current_display_col + char_display_width(ch)


def text_display_width(
    text: str,
    tab_width: int = DEFAULT_TAB_WIDTH,
    start_display_col: int = 1,
) -> int:
    """Return the visual display width of ``text`` starting at ``start_display_col``."""
    col = start_display_col
    for ch in text:
        col = advance_display_col(ch, col, tab_width=tab_width)
    return col - start_display_col


def pad_display_width(
    text: str,
    target_cells: int,
    *,
    min_gap: int = 1,
    tab_width: int = DEFAULT_TAB_WIDTH,
) -> str:
    """Right-pad ``text`` with ASCII spaces to reach ``target_cells`` visual width.

    Always appends at least ``min_gap`` spaces so adjacent columns never touch
    even when ``text`` already meets or exceeds ``target_cells``.
    """
    if min_gap < 0:
        raise ValueError(f"min_gap must be non-negative, got {min_gap}")
    width = text_display_width(text, tab_width=tab_width)
    pad = max(min_gap, target_cells - width)
    return text + (" " * pad)


def expand_tabs_visual(line: str, tab_width: int = DEFAULT_TAB_WIDTH) -> str:
    """Expand ``'\\t'`` characters using visual display columns instead of code points.

    Replaces ``str.expandtabs()`` so caret indicators (``^``) align accurately
    when Thai combining marks (width 0) precede a tab character.
    """
    if tab_width <= 0:
        raise ValueError(f"tab_width must be positive, got {tab_width}")

    parts: list[str] = []
    display_col = 1
    for ch in line:
        if ch == "\t":
            next_col = advance_display_col(ch, display_col, tab_width=tab_width)
            parts.append(" " * (next_col - display_col))
            display_col = next_col
        else:
            parts.append(ch)
            display_col += char_display_width(ch)
    return "".join(parts)
