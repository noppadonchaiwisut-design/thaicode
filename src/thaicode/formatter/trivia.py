"""Span-indexed Trivia Side-Table and comment/blank-line scanner for ``thc fmt``.

Scans raw ThaiCode source strictly on ``\\r\\n``, ``\\n``, ``\\r`` (never
``str.splitlines()`` which splits on ``U+2028``/``U+2029``) to preserve every
``//`` comment verbatim and enforce Invariant I1 (100% comment preservation)
via fail-closed consumption tracking.
"""

from __future__ import annotations

from dataclasses import dataclass

from thaicode.diagnostics import make_e6xx
from thaicode.tokens import SourceSpan


@dataclass(slots=True)
class CommentTrivia:
    """A single ``//`` line comment extracted from raw source."""

    cid: int
    text: str  # Exact comment starting with "//", trailing \r stripped
    line: int  # 1-based line number
    offset_start: int
    offset_end: int
    is_trailing: bool  # True if non-whitespace code precedes "//" on the same line
    consumed: bool = False


def split_lines_strict(source: str) -> list[tuple[str, str]]:
    """Split ``source`` into ``(line_text, eol)`` tuples strictly on ``\\r\\n``, ``\\n``, ``\\r``."""
    if source.startswith("\ufeff"):
        source = source[1:]
    out: list[tuple[str, str]] = []
    n = len(source)
    i = 0
    start = 0
    while i < n:
        ch = source[i]
        if ch == "\r":
            if i + 1 < n and source[i + 1] == "\n":
                out.append((source[start:i], "\r\n"))
                i += 2
            else:
                out.append((source[start:i], "\r"))
                i += 1
            start = i
        elif ch == "\n":
            out.append((source[start:i], "\n"))
            i += 1
            start = i
        else:
            i += 1
    if start < n or not out:
        out.append((source[start:], ""))
    return out


def detect_eol_kind(source: str) -> str:
    """Detect dominant line ending: ``'lf'``, ``'crlf'``, ``'cr'``, ``'mixed'``, or ``'none'``."""
    pairs = split_lines_strict(source)
    eols = {eol for _, eol in pairs if eol}
    if not eols:
        return "none"
    if len(eols) > 1:
        return "mixed"
    only = next(iter(eols))
    if only == "\r\n":
        return "crlf"
    if only == "\r":
        return "cr"
    return "lf"


def scan_comments(source: str) -> list[CommentTrivia]:
    """Scan all ``//`` comments outside string literals, preserving exact content."""
    if source.startswith("\ufeff"):
        base_offset = 1
        src = source[1:]
    else:
        base_offset = 0
        src = source

    comments: list[CommentTrivia] = []
    n = len(src)
    i = 0
    line = 1
    has_code_on_line = False
    cid = 0

    while i < n:
        ch = src[i]
        if ch == "\r":
            if i + 1 < n and src[i + 1] == "\n":
                i += 2
            else:
                i += 1
            line += 1
            has_code_on_line = False
            continue
        if ch == "\n":
            i += 1
            line += 1
            has_code_on_line = False
            continue
        if ch in (" ", "\t"):
            i += 1
            continue
        if ch in ('"', "'"):
            has_code_on_line = True
            quote = ch
            i += 1
            while i < n:
                sc = src[i]
                if sc == "\\":
                    i += 2
                    continue
                if sc == quote:
                    i += 1
                    break
                if sc in ("\r", "\n"):
                    break
                i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            start = i
            i += 2
            while i < n and src[i] not in ("\r", "\n"):
                i += 1
            raw_comment = src[start:i]
            comments.append(
                CommentTrivia(
                    cid=cid,
                    text=raw_comment,
                    line=line,
                    offset_start=base_offset + start,
                    offset_end=base_offset + i,
                    is_trailing=has_code_on_line,
                )
            )
            cid += 1
            continue
        has_code_on_line = True
        i += 1

    return comments


def extract_comments(source: str) -> list[str]:
    """Return normalized list of ``//`` comment strings (trailing ``\\r`` stripped) for Invariant I1."""
    return [c.text.rstrip("\r") for c in scan_comments(source)]


class TriviaTable:
    """Span-indexed side-table tracking every comment and blank-line gap in a file."""

    def __init__(self, source: str) -> None:
        self.source: str = source
        self.comments: list[CommentTrivia] = scan_comments(source)
        self._by_line_trailing: dict[int, CommentTrivia] = {}
        self._standalone: list[CommentTrivia] = []
        for c in self.comments:
            if c.is_trailing:
                self._by_line_trailing[c.line] = c
            else:
                self._standalone.append(c)

        # Build set of blank line numbers (1-based)
        self._blank_lines: set[int] = set()
        for idx, (text, _eol) in enumerate(split_lines_strict(source), start=1):
            if text.strip(" \t") == "":
                self._blank_lines.add(idx)

    def has_blank_line_between(self, prev_line: int, next_line: int) -> bool:
        """Return True if at least one purely blank line exists strictly between two lines."""
        if next_line <= prev_line + 1:
            return False
        for ln in range(prev_line + 1, next_line):
            if ln in self._blank_lines:
                return True
        return False

    def take_trailing(self, line: int) -> CommentTrivia | None:
        """Consume and return any trailing comment on ``line``."""
        c = self._by_line_trailing.get(line)
        if c is not None and not c.consumed:
            c.consumed = True
            return c
        return None

    def take_leading_before(self, line: int, *, min_line: int = 1) -> list[CommentTrivia]:
        """Consume and return all unconsumed standalone comments with ``min_line <= c.line < line``."""
        out: list[CommentTrivia] = []
        for c in self._standalone:
            if not c.consumed and min_line <= c.line < line:
                c.consumed = True
                out.append(c)
        return out

    def take_remaining_in_range(self, min_line: int, max_line: int) -> list[CommentTrivia]:
        """Consume and return all remaining unconsumed comments in ``[min_line, max_line]``."""
        out: list[CommentTrivia] = []
        for c in self.comments:
            if not c.consumed and min_line <= c.line <= max_line:
                c.consumed = True
                out.append(c)
        return out

    def take_comments_strictly_inside(self, offset_start: int, offset_end: int) -> list[CommentTrivia]:
        """Consume and return unconsumed comments strictly inside ``(offset_start, offset_end)``.

        Never steals trailing comments positioned AFTER a closing delimiter ``]``, ``)``, or ``}``.
        """
        out: list[CommentTrivia] = []
        for c in self.comments:
            if not c.consumed and offset_start < c.offset_start < offset_end:
                c.consumed = True
                out.append(c)
        return out

    def has_unconsumed_inside(self, offset_start: int, offset_end: int) -> bool:
        """Return True iff any unconsumed comment lies strictly inside ``(offset_start, offset_end)``."""
        return any(
            (not c.consumed) and (offset_start < c.offset_start < offset_end)
            for c in self.comments
        )

    def take_all_remaining(self) -> list[CommentTrivia]:
        """Consume and return every remaining unconsumed comment in file order."""
        out: list[CommentTrivia] = []
        for c in self.comments:
            if not c.consumed:
                c.consumed = True
                out.append(c)
        return out

    def assert_all_consumed(self) -> None:
        """Fail-Closed check (never uses ``assert``): raise E640 if any comment was dropped."""
        unconsumed = [c for c in self.comments if not c.consumed]
        if unconsumed:
            first = unconsumed[0]
            span = SourceSpan(
                offset_start=first.offset_start,
                offset_end=first.offset_end,
                line=first.line,
                col=1,
                end_col=2,
                display_col=1,
                display_end_col=2,
            )
            raise make_e6xx(
                "E640",
                reason_th=f"คอมเมนต์ {len(unconsumed)} รายการไม่ถูกเขียนกลับ (เริ่มบรรทัด {first.line})",
                span=span,
                reason_key="trivia_unconsumed",
            )
