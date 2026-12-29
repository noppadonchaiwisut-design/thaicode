"""Strict Wadler-Lindig Iterative Doc IR for ``thc fmt``.

Uses a single shared ``CachedWidth(text_display_width)`` oracle so Thai
combining marks (``Mn``/``Me`` = 0), ``U+0E33`` (= 1), and East Asian wide
characters (= 2) govern every line-break decision identically to diagnostics.
"""

from __future__ import annotations

from dataclasses import dataclass

from thaicode.text_width import text_display_width

_MODE_FLAT: int = 0
_MODE_BREAK: int = 1


class CachedWidth:
    """Memoized single source of truth for Thai visual display width."""

    __slots__ = ("_cache",)

    def __init__(self) -> None:
        self._cache: dict[str, int] = {}

    def width(self, text: str) -> int:
        val = self._cache.get(text)
        if val is None:
            val = text_display_width(text)
            if len(self._cache) < 32_768:
                self._cache[text] = val
        return val


class Doc:
    """Base node for Strict Wadler-Lindig Doc IR with O(1) ``has_break`` flag."""

    __slots__ = ("has_break",)

    def __init__(self, *, has_break: bool = False) -> None:
        self.has_break: bool = has_break


class EmptyDoc(Doc):
    __slots__ = ()

    def __init__(self) -> None:
        super().__init__(has_break=False)


EMPTY: EmptyDoc = EmptyDoc()


class TextDoc(Doc):
    __slots__ = ("text", "width")

    def __init__(self, text: str, width: int) -> None:
        super().__init__(has_break=False)
        self.text: str = text
        self.width: int = width


class ConcatDoc(Doc):
    __slots__ = ("parts",)

    def __init__(self, parts: tuple[Doc, ...]) -> None:
        super().__init__(has_break=any(p.has_break for p in parts))
        self.parts: tuple[Doc, ...] = parts


class IndentDoc(Doc):
    __slots__ = ("amount", "doc")

    def __init__(self, amount: int, doc: Doc) -> None:
        super().__init__(has_break=doc.has_break)
        self.amount: int = amount
        self.doc: Doc = doc


class GroupDoc(Doc):
    __slots__ = ("doc", "break_forced")

    def __init__(self, doc: Doc, *, break_forced: bool = False) -> None:
        # O(1) propagation: if doc contains hardline/break_parent, this group breaks
        super().__init__(has_break=break_forced or doc.has_break)
        self.doc: Doc = doc
        self.break_forced: bool = break_forced or doc.has_break


class LineDoc(Doc):
    """Soft/regular line break: emits ``flat_alt`` when flat, newline + indent when broken."""

    __slots__ = ("flat_alt",)

    def __init__(self, flat_alt: str = " ") -> None:
        super().__init__(has_break=False)
        self.flat_alt: str = flat_alt


class HardLineDoc(Doc):
    """Unconditional newline + indent (propagates ``has_break=True``)."""

    __slots__ = ()

    def __init__(self) -> None:
        super().__init__(has_break=True)


class LiteralLineDoc(Doc):
    """Unconditional newline WITHOUT indentation (for blank lines / verbatim lines)."""

    __slots__ = ()

    def __init__(self) -> None:
        super().__init__(has_break=True)


class IfBreakDoc(Doc):
    """Conditional doc: emits ``broken`` in BREAK mode and ``flat`` in FLAT mode."""

    __slots__ = ("broken", "flat")

    def __init__(self, broken: Doc, flat: Doc) -> None:
        super().__init__(has_break=flat.has_break)
        self.broken: Doc = broken
        self.flat: Doc = flat


class LineSuffixDoc(Doc):
    """Deferred suffix (typically trailing ``//`` comment) flushed right before next newline."""

    __slots__ = ("doc",)

    def __init__(self, doc: Doc) -> None:
        super().__init__(has_break=False)
        self.doc: Doc = doc


class LineSuffixBoundaryDoc(Doc):
    """Explicit boundary forcing pending line suffixes to flush before continuing."""

    __slots__ = ()

    def __init__(self) -> None:
        super().__init__(has_break=False)


class BreakParentDoc(Doc):
    """Forces enclosing Group(s) to break without emitting text itself."""

    __slots__ = ()

    def __init__(self) -> None:
        super().__init__(has_break=True)


HARDLINE: HardLineDoc = HardLineDoc()
LITERALLINE: LiteralLineDoc = LiteralLineDoc()
LINE: LineDoc = LineDoc(" ")
SOFTLINE: LineDoc = LineDoc("")
LINE_SUFFIX_BOUNDARY: LineSuffixBoundaryDoc = LineSuffixBoundaryDoc()
BREAK_PARENT: BreakParentDoc = BreakParentDoc()


class DocBuilder:
    """Ergonomic constructors bound to a single ``CachedWidth`` instance."""

    __slots__ = ("cw",)

    def __init__(self, cw: CachedWidth | None = None) -> None:
        self.cw: CachedWidth = cw if cw is not None else CachedWidth()

    def text(self, s: str) -> Doc:
        if not s:
            return EMPTY
        return TextDoc(s, self.cw.width(s))

    def concat(self, *parts: Doc) -> Doc:
        flat: list[Doc] = []
        for p in parts:
            if isinstance(p, EmptyDoc):
                continue
            if isinstance(p, ConcatDoc):
                flat.extend(p.parts)
            else:
                flat.append(p)
        if not flat:
            return EMPTY
        if len(flat) == 1:
            return flat[0]
        return ConcatDoc(tuple(flat))

    def join(self, sep: Doc, items: list[Doc]) -> Doc:
        if not items:
            return EMPTY
        out: list[Doc] = [items[0]]
        for item in items[1:]:
            out.append(sep)
            out.append(item)
        return self.concat(*out)

    def indent(self, doc: Doc, amount: int = 4) -> Doc:
        if isinstance(doc, EmptyDoc):
            return EMPTY
        return IndentDoc(amount, doc)

    def group(self, doc: Doc, *, break_forced: bool = False) -> Doc:
        if isinstance(doc, EmptyDoc):
            return EMPTY
        return GroupDoc(doc, break_forced=break_forced)

    def if_break(self, broken: Doc, flat: Doc = EMPTY) -> Doc:
        return IfBreakDoc(broken, flat)

    def line_suffix(self, doc: Doc) -> Doc:
        if isinstance(doc, EmptyDoc):
            return EMPTY
        return LineSuffixDoc(doc)


def _fits(rem: int, stack: list[tuple[int, int, Doc]], suffix_queue: list[tuple[int, Doc]]) -> bool:
    """Iterative lookahead deciding if the current flat group fits within ``rem`` visual cells."""
    # Work on a local copy of pending flat items (only traverse forward until newline or rem < 0)
    work: list[tuple[int, int, Doc]] = list(stack)
    has_suffix = bool(suffix_queue)

    while rem >= 0 and work:
        indent, mode, doc = work.pop()
        if isinstance(doc, EmptyDoc):
            continue
        if isinstance(doc, TextDoc):
            rem -= doc.width
            continue
        if isinstance(doc, ConcatDoc):
            for part in reversed(doc.parts):
                work.append((indent, mode, part))
            continue
        if isinstance(doc, IndentDoc):
            work.append((indent + doc.amount, mode, doc.doc))
            continue
        if isinstance(doc, GroupDoc):
            sub_mode = _MODE_BREAK if doc.break_forced else _MODE_FLAT
            work.append((indent, sub_mode, doc.doc))
            continue
        if isinstance(doc, LineDoc):
            if mode == _MODE_BREAK:
                return True
            rem -= len(doc.flat_alt)  # ASCII space or ""
            continue
        if isinstance(doc, (HardLineDoc, LiteralLineDoc)):
            return True
        if isinstance(doc, IfBreakDoc):
            work.append((indent, mode, doc.broken if mode == _MODE_BREAK else doc.flat))
            continue
        if isinstance(doc, LineSuffixDoc):
            has_suffix = True
            continue
        if isinstance(doc, LineSuffixBoundaryDoc):
            if has_suffix:
                return False
            continue
        if isinstance(doc, BreakParentDoc):
            continue
    return rem >= 0


@dataclass(slots=True)
class _LineBuffer:
    """Line-by-line output builder enforcing I5 (no trailing spaces outside strings/comments)."""

    eol: str
    lines: list[str]
    current: list[str]
    has_verbatim_comment: bool = False
    ended_with_newline: bool = False

    def append_text(self, text: str, *, is_comment: bool = False) -> None:
        self.current.append(text)
        if is_comment:
            self.has_verbatim_comment = True
        self.ended_with_newline = False

    def finish_line(self) -> None:
        raw = "".join(self.current)
        if not self.has_verbatim_comment:
            raw = raw.rstrip(" \t")
        self.lines.append(raw)
        self.current.clear()
        self.has_verbatim_comment = False
        self.ended_with_newline = True

    def to_string(self) -> str:
        if self.current:
            self.finish_line()
            return self.eol.join(self.lines)
        if not self.lines:
            return ""
        body = self.eol.join(self.lines)
        return (body + self.eol) if self.ended_with_newline else body


def render_doc(doc: Doc, *, max_width: int = 80, eol: str = "\n") -> str:
    """Render a Strict Wadler-Lindig ``Doc`` iteratively with exact Thai display widths."""
    buf = _LineBuffer(eol=eol, lines=[], current=[])
    col = 0
    stack: list[tuple[int, int, Doc]] = [(0, _MODE_BREAK, doc)]
    line_suffixes: list[tuple[int, Doc]] = []
    in_suffix_flush = False

    def _flush_suffixes() -> None:
        nonlocal in_suffix_flush
        if not line_suffixes:
            return
        # Push suffixes onto stack in order so they render before the newline
        pending = list(line_suffixes)
        line_suffixes.clear()
        for s_indent, s_doc in reversed(pending):
            stack.append((s_indent, _MODE_FLAT, s_doc))
        in_suffix_flush = True

    while stack:
        indent, mode, node = stack.pop()

        if isinstance(node, EmptyDoc) or isinstance(node, BreakParentDoc):
            continue

        if isinstance(node, TextDoc):
            buf.append_text(node.text, is_comment=in_suffix_flush or node.text.lstrip(" ").startswith("//"))
            col += node.width
            continue

        if isinstance(node, ConcatDoc):
            for part in reversed(node.parts):
                stack.append((indent, mode, part))
            continue

        if isinstance(node, IndentDoc):
            stack.append((indent + node.amount, mode, node.doc))
            continue

        if isinstance(node, GroupDoc):
            if node.break_forced:
                stack.append((indent, _MODE_BREAK, node.doc))
            else:
                probe = [(indent, _MODE_FLAT, node.doc)]
                if _fits(max_width - col, stack + probe, line_suffixes):
                    stack.append((indent, _MODE_FLAT, node.doc))
                else:
                    stack.append((indent, _MODE_BREAK, node.doc))
            continue

        if isinstance(node, IfBreakDoc):
            stack.append((indent, mode, node.broken if mode == _MODE_BREAK else node.flat))
            continue

        if isinstance(node, LineSuffixDoc):
            line_suffixes.append((indent, node.doc))
            continue

        if isinstance(node, LineSuffixBoundaryDoc):
            if line_suffixes:
                stack.append((indent, mode, HARDLINE))
            continue

        if isinstance(node, LineDoc):
            if mode == _MODE_FLAT:
                if node.flat_alt:
                    buf.append_text(node.flat_alt)
                    col += len(node.flat_alt)
                continue
            # Breaking line: flush pending line suffixes first
            if line_suffixes:
                stack.append((indent, mode, node))
                _flush_suffixes()
                continue
            in_suffix_flush = False
            buf.finish_line()
            if indent > 0:
                buf.append_text(" " * indent)
            col = indent
            continue

        if isinstance(node, HardLineDoc):
            if line_suffixes:
                stack.append((indent, mode, node))
                _flush_suffixes()
                continue
            in_suffix_flush = False
            buf.finish_line()
            if indent > 0:
                buf.append_text(" " * indent)
            col = indent
            continue

        if isinstance(node, LiteralLineDoc):
            if line_suffixes:
                stack.append((indent, mode, node))
                _flush_suffixes()
                continue
            in_suffix_flush = False
            buf.finish_line()
            col = 0
            continue

    # Flush any remaining trailing suffixes at EOF
    if line_suffixes:
        pending = list(line_suffixes)
        line_suffixes.clear()
        in_suffix_flush = True
        sub_stack: list[tuple[int, int, Doc]] = [
            (s_indent, _MODE_FLAT, s_doc) for s_indent, s_doc in reversed(pending)
        ]
        while sub_stack:
            s_indent, s_mode, s_node = sub_stack.pop()
            if isinstance(s_node, TextDoc):
                buf.append_text(s_node.text, is_comment=True)
            elif isinstance(s_node, ConcatDoc):
                for part in reversed(s_node.parts):
                    sub_stack.append((s_indent, s_mode, part))

    return buf.to_string()
