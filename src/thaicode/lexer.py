"""Finite-state Lexical Scanner and WTT 2.0 Level 2 validator for ThaiCode v0.3.

Strictly avoids ``re`` word boundaries (``\\w``, ``\\b``) and external NLP
tokenizers, scanning UTF-8 source text character-by-character with Maximal Munch
and tracking parallel code-point and visual display coordinates.
"""

from __future__ import annotations

import math
import unicodedata

from thaicode.diagnostics import (
    describe_char_label,
    format_codepoint_hex,
    make_e101,
    make_e102,
    make_e103,
    make_e104,
)
from thaicode.text_width import DEFAULT_TAB_WIDTH, advance_display_col
from thaicode.tokens import KEYWORDS, SourceSpan, Token, TokenType

# Structural safety limits (v1.0.0 W1 hardening)
MAX_SOURCE_LENGTH: int = 2_000_000
MAX_TOKENS: int = 500_000
MAX_INT_LITERAL_DIGITS: int = 4_300


def _is_surrogate(ch: str) -> bool:
    cp = ord(ch)
    return 0xD800 <= cp <= 0xDFFF

# Bidi overrides and isolates (Trojan Source defense — Spec 2.1 & 2.4)
BIDI_CONTROLS: frozenset[str] = frozenset(
    {
        "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
        "\u2066", "\u2067", "\u2068", "\u2069",
    }
)

# Unicode Line/Paragraph Separators strictly rejected everywhere in v0.2 (including strings & comments)
FORBIDDEN_LINE_SEPARATORS: frozenset[str] = frozenset({"\u2028", "\u2029"})

# Thai WTT 2.0 Level 2 character groups
_THAI_ABOVE_VOWELS: frozenset[int] = frozenset({0x0E31, 0x0E34, 0x0E35, 0x0E36, 0x0E37})
_THAI_BELOW_VOWELS: frozenset[int] = frozenset({0x0E38, 0x0E39, 0x0E3A})
_THAI_TONES: frozenset[int] = frozenset({0x0E48, 0x0E49, 0x0E4A, 0x0E4B})
_THAI_AD_THANTHAKHAT: int = 0x0E4C
_THAI_AD_CONS_ONLY: frozenset[int] = frozenset({0x0E47, 0x0E4D, 0x0E4E})
_THAI_SARA_AM: int = 0x0E33

_ASCII_HEX_DIGITS: frozenset[str] = frozenset("0123456789abcdefABCDEF")
_THAI_TO_ASCII_DIGIT_TABLE: dict[int, int] = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")

_SINGLE_CHAR_TOKENS: dict[str, TokenType] = {
    "+": TokenType.PLUS,
    "-": TokenType.MINUS,
    "/": TokenType.SLASH,
    "%": TokenType.PERCENT,
    "(": TokenType.LPAREN,
    ")": TokenType.RPAREN,
    "[": TokenType.LBRACKET,
    "]": TokenType.RBRACKET,
    "{": TokenType.LBRACE,
    "}": TokenType.RBRACE,
    ":": TokenType.COLON,
    ",": TokenType.COMMA,
}


def _is_ascii_alpha(ch: str) -> bool:
    return ("A" <= ch <= "Z") or ("a" <= ch <= "z")


def _is_ascii_digit(ch: str) -> bool:
    return "0" <= ch <= "9"


def _is_thai_block(ch: str) -> bool:
    cp = ord(ch)
    return 0x0E00 <= cp <= 0x0E7F


def is_thai_digit(ch: str) -> bool:
    """Return True if ``ch`` is a Thai numeral ``๐–๙`` (U+0E50–U+0E59)."""
    cp = ord(ch)
    return 0x0E50 <= cp <= 0x0E59


def is_thai_combining_or_dependent(ch: str) -> bool:
    """Return True if ``ch`` is a Thai ``Mn`` mark or standalone SARA AM ``U+0E33``."""
    if not _is_thai_block(ch):
        return False
    return ord(ch) == _THAI_SARA_AM or unicodedata.category(ch) == "Mn"


def is_id_start(ch: str) -> bool:
    """Spec 2.2 ``ID_Start`` predicate (ASCII ``_A-Za-z`` or Thai ``isidentifier()``)."""
    if ch == "_" or _is_ascii_alpha(ch):
        return True
    if _is_thai_block(ch):
        return ch.isidentifier()
    return False


def is_id_continue(ch: str) -> bool:
    """Spec 2.2 ``ID_Continue`` predicate (allows Thai digits ``๐–๙`` after start)."""
    if ch == "_" or _is_ascii_alpha(ch) or _is_ascii_digit(ch):
        return True
    if _is_thai_block(ch):
        return ("ก" + ch).isidentifier()
    return False


def _has_decomposed_sara_am(text: str) -> bool:
    """Detect decomposed SARA AM: ``U+0E4D + U+0E32`` or ``U+0E4D + TONE + U+0E32``."""
    n = len(text)
    for i, ch in enumerate(text):
        if ord(ch) == 0x0E4D:
            if i + 1 < n and ord(text[i + 1]) == 0x0E32:
                return True
            if (
                i + 2 < n
                and ord(text[i + 1]) in _THAI_TONES
                and ord(text[i + 2]) == 0x0E32
            ):
                return True
    return False


def _fix_decomposed_sara_am(raw: str) -> str:
    """Convert ``U+0E4D [+ TONE] + U+0E32`` sequences to canonical ``[TONE] + U+0E33``."""
    out: list[str] = []
    i = 0
    n = len(raw)
    while i < n:
        if ord(raw[i]) == 0x0E4D:
            if i + 1 < n and ord(raw[i + 1]) == 0x0E32:
                out.append("\u0e33")
                i += 2
                continue
            if (
                i + 2 < n
                and ord(raw[i + 1]) in _THAI_TONES
                and ord(raw[i + 2]) == 0x0E32
            ):
                out.append(raw[i + 1])
                out.append("\u0e33")
                i += 3
                continue
        out.append(raw[i])
        i += 1
    return "".join(out)


def _try_thai_numeral_to_ascii(lexeme: str) -> tuple[str | None, bool]:
    """Return ``(ascii_num, is_machine_applicable)`` for a pure Thai numeric literal.

    Checks ``MAX_INT_LITERAL_DIGITS`` and finite IEEE 754 float bounds so
    ``MachineApplicable`` is emitted ONLY when the replacement passes lexing cleanly.
    """
    if not lexeme or lexeme.count(".") > 1 or lexeme.startswith(".") or lexeme.endswith("."):
        return None, False
    if not all(is_thai_digit(ch) or ch == "." for ch in lexeme):
        return None, False
    ascii_num = lexeme.translate(_THAI_TO_ASCII_DIGIT_TABLE)
    if "." in ascii_num:
        try:
            val = float(ascii_num)
            is_safe = math.isfinite(val)
        except (ValueError, OverflowError):
            is_safe = False
        return ascii_num, is_safe
    is_safe = len(ascii_num) <= MAX_INT_LITERAL_DIGITS
    return ascii_num, is_safe


def _is_valid_thai_identifier_candidate(candidate: str) -> bool:
    """Return True iff ``candidate`` passes all WTT 2.0 + ThaiCode identifier rules."""
    if not candidate or not is_id_start(candidate[0]):
        return False
    if not all(is_id_continue(ch) for ch in candidate[1:]):
        return False
    if "\u0e40\u0e40" in candidate or _has_decomposed_sara_am(candidate):
        return False
    state = "NONE"
    for ch in candidate:
        cp = ord(ch)
        if 0x0E01 <= cp <= 0x0E2E:
            state = "CONS"
        elif cp in _THAI_ABOVE_VOWELS:
            if state != "CONS":
                return False
            state = "AV"
        elif cp in _THAI_BELOW_VOWELS:
            if state != "CONS":
                return False
            state = "BV"
        elif cp in _THAI_TONES:
            if state == "CONS":
                state = "CONS_TONE"
            elif state in ("AV", "BV"):
                state = "VOWEL_TONE"
            else:
                return False
        elif cp == _THAI_AD_THANTHAKHAT:
            if state in ("CONS", "AV", "BV"):
                state = "AD"
            else:
                return False
        elif cp in _THAI_AD_CONS_ONLY:
            if state == "CONS":
                state = "AD"
            else:
                return False
        elif cp == _THAI_SARA_AM:
            if state in ("CONS", "CONS_TONE"):
                state = "NONE"
            else:
                return False
        else:
            state = "NONE"
    return True


def validate_thai_identifier(raw: str, span: SourceSpan) -> str:
    """Validate and NFC-normalize a single scanned identifier token.

    Enforces ThaiCode v0.1 Spec Section 2.2:
    1. Rejects double SARA E (``\\u0E40\\u0E40``) and decomposed SARA AM
       (``\\u0E4D\\u0E32``) with ``LexicalError (E104)``.
    2. Validates Thai character ordering against WTT 2.0 Level 2 rules on
       ``raw`` **before** NFC normalization so Unicode canonical reordering
       cannot silently swap ``TONE (ccc=107) + BV (ccc=103)`` into ``BV + TONE``;
       violations raise ``LexicalError (E102)``.
    3. Normalizes only this token with ``NFC`` (preserving ``U+0E33``).
    """
    if "\u0e40\u0e40" in raw:
        fixed = raw.replace("\u0e40\u0e40", "\u0e41")
        app = (
            "MachineApplicable"
            if _is_valid_thai_identifier_candidate(fixed)
            else "MaybeIncorrect"
        )
        raise make_e104(
            lexeme=raw,
            reason_th="ห้ามใช้สระเอซ้อน (เเ) แทนสระแอ (แ)",
            span=span,
            internal_ctx={"rule": "no_double_sara_e", "raw": raw},
            found=raw,
            expected=(fixed,),
            applicability=app,
            replacement=fixed,
        )

    if _has_decomposed_sara_am(raw):
        fixed = _fix_decomposed_sara_am(raw)
        app = (
            "MachineApplicable"
            if _is_valid_thai_identifier_candidate(fixed)
            else "MaybeIncorrect"
        )
        raise make_e104(
            lexeme=raw,
            reason_th="ห้ามใช้รูปแยกสระอำ (U+0E4D + U+0E32) ให้ใช้รูปเดี่ยว ำ (U+0E33)",
            span=span,
            internal_ctx={"rule": "no_decomposed_sara_am", "raw": raw},
            found=raw,
            expected=(fixed,),
            applicability=app,
            replacement=fixed,
        )

    # WTT 2.0 Level 2 state per base consonant (checked on raw before NFC):
    # NONE -> CONS -> (AV | BV) -> (VOWEL_TONE | AD)
    #              -> CONS_TONE -> SARA_AM (NONE)
    #              -> SARA_AM (NONE)
    #              -> AD
    state = "NONE"
    for idx, ch in enumerate(raw):
        cp = ord(ch)
        if 0x0E01 <= cp <= 0x0E2E:
            state = "CONS"
        elif cp in _THAI_ABOVE_VOWELS:
            if state != "CONS":
                raise make_e102(
                    lexeme=raw,
                    span=span,
                    internal_ctx={
                        "rule": "wtt2_above_vowel",
                        "state": state,
                        "index": idx,
                        "codepoint": format_codepoint_hex(ch),
                    },
                )
            state = "AV"
        elif cp in _THAI_BELOW_VOWELS:
            if state != "CONS":
                raise make_e102(
                    lexeme=raw,
                    span=span,
                    internal_ctx={
                        "rule": "wtt2_below_vowel",
                        "state": state,
                        "index": idx,
                        "codepoint": format_codepoint_hex(ch),
                    },
                )
            state = "BV"
        elif cp in _THAI_TONES:
            if state == "CONS":
                state = "CONS_TONE"
            elif state in ("AV", "BV"):
                state = "VOWEL_TONE"
            else:
                raise make_e102(
                    lexeme=raw,
                    span=span,
                    internal_ctx={
                        "rule": "wtt2_tone",
                        "state": state,
                        "index": idx,
                        "codepoint": format_codepoint_hex(ch),
                    },
                )
        elif cp == _THAI_AD_THANTHAKHAT:
            # การันต์ (์) may follow a base consonant or AV/BV (e.g., สิทธิ์, พันธุ์).
            if state in ("CONS", "AV", "BV"):
                state = "AD"
            else:
                raise make_e102(
                    lexeme=raw,
                    span=span,
                    internal_ctx={
                        "rule": "wtt2_thanthakhat",
                        "state": state,
                        "index": idx,
                        "codepoint": format_codepoint_hex(ch),
                    },
                )
        elif cp in _THAI_AD_CONS_ONLY:
            if state == "CONS":
                state = "AD"
            else:
                raise make_e102(
                    lexeme=raw,
                    span=span,
                    internal_ctx={
                        "rule": "wtt2_above_diacritic",
                        "state": state,
                        "index": idx,
                        "codepoint": format_codepoint_hex(ch),
                    },
                )
        elif cp == _THAI_SARA_AM:
            # สระอำ (ำ) must follow a base consonant, optionally separated only by a tone mark.
            if state in ("CONS", "CONS_TONE"):
                state = "NONE"
            else:
                raise make_e102(
                    lexeme=raw,
                    span=span,
                    internal_ctx={
                        "rule": "wtt2_sara_am",
                        "state": state,
                        "index": idx,
                        "codepoint": format_codepoint_hex(ch),
                    },
                )
        else:
            # Spacing vowels (เ แ โ ใ ไ ะ า ฯ ๅ ๆ), Thai digits, ASCII chars reset base state.
            state = "NONE"

    return unicodedata.normalize("NFC", raw)


class Lexer:
    """Stateful Maximal-Munch Lexer for ThaiCode v0.1 (fail-fast mode)."""

    def __init__(
        self,
        source: str,
        filename: str = "<input>",
        tab_width: int = DEFAULT_TAB_WIDTH,
        max_source_length: int = MAX_SOURCE_LENGTH,
        max_tokens: int = MAX_TOKENS,
    ) -> None:
        self.source: str = source
        self.filename: str = filename
        self.tab_width: int = tab_width
        self.max_source_length: int = max(1, max_source_length)
        self.max_tokens: int = max(1, max_tokens)

        self._length: int = len(source)
        self._pos: int = 0
        self._line: int = 1
        self._col: int = 1
        self._display_col: int = 1

        self._paren_depth: int = 0
        self._bracket_depth: int = 0
        self._brace_depth: int = 0

    def _is_at_end(self) -> bool:
        return self._pos >= self._length

    def _peek(self, lookahead: int = 0) -> str:
        idx = self._pos + lookahead
        if idx >= self._length:
            return ""
        return self.source[idx]

    def _advance(self) -> str:
        ch = self.source[self._pos]
        self._pos += 1
        self._col += 1
        self._display_col = advance_display_col(
            ch, self._display_col, tab_width=self.tab_width
        )
        return ch

    def _mark(self) -> tuple[int, int, int, int]:
        return (self._pos, self._line, self._col, self._display_col)

    def _span_from(self, mark: tuple[int, int, int, int]) -> SourceSpan:
        start_offset, start_line, start_col, start_dcol = mark
        return SourceSpan(
            offset_start=start_offset,
            offset_end=self._pos,
            line=start_line,
            col=start_col,
            end_col=self._col,
            display_col=start_dcol,
            display_end_col=self._display_col,
        )

    def tokenize(self) -> list[Token]:
        """Scan the entire source string and return a list of Tokens ending in ``EOF``."""
        if self._length > self.max_source_length:
            span = SourceSpan(0, 0, 1, 1, 1, 1, 1)
            raise make_e104(
                lexeme="<source>",
                reason_th=(
                    f"ความยาวซอร์สโค้ดเกินขีดจำกัดสูงสุด ({self.max_source_length:,} ตัวอักษร)"
                ),
                span=span,
                internal_ctx={
                    "rule": "max_source_length",
                    "length": self._length,
                    "limit": self.max_source_length,
                },
            )

        tokens: list[Token] = []

        # Skip UTF-8 BOM (U+FEFF) only at index 0 without advancing columns (Spec 2.1).
        if self._pos == 0 and self._peek() == "\ufeff":
            self._pos = 1

        while not self._is_at_end():
            if len(tokens) >= self.max_tokens:
                mark = self._mark()
                raise make_e104(
                    lexeme=self._peek() or "<eof>",
                    reason_th=f"จำนวนโทเค็นเกินขีดจำกัดสูงสุด ({self.max_tokens:,} โทเค็น)",
                    span=self._span_from(mark),
                    internal_ctx={
                        "rule": "max_tokens",
                        "limit": self.max_tokens,
                    },
                )
            ch = self._peek()

            # Reject lone UTF-16 surrogates anywhere in source (Tier C strict UTF-8 parity)
            if _is_surrogate(ch):
                mark = self._mark()
                bad = self._advance()
                raise make_e101(
                    char_label="UTF-16 surrogate",
                    codepoint_hex=format_codepoint_hex(bad),
                    span=self._span_from(mark),
                    internal_ctx={"rule": "lone_surrogate", "codepoint": ord(bad)},
                )

            # Horizontal ASCII whitespace: only space (U+0020) and tab (U+0009)
            if ch == " " or ch == "\t":
                self._advance()
                continue

            # Newlines: \r\n (single token), \n, or \r
            if ch == "\n" or ch == "\r":
                tok = self._scan_newline()
                if tok is not None:
                    tokens.append(tok)
                continue

            # Line comments: // ... until \n, \r, or EOF (rejects Bidi controls)
            if ch == "/" and self._peek(1) == "/":
                self._scan_comment()
                continue

            # Strings: "..." or '...'
            if ch == '"' or ch == "'":
                tokens.append(self._scan_string())
                continue

            # Numbers: ASCII 0-9 only
            if _is_ascii_digit(ch):
                tokens.append(self._scan_number())
                continue

            # Dot operator (.) vs malformed leading-dot float (.5 -> E104)
            if ch == ".":
                prev_tok = tokens[-1] if tokens else None
                tokens.append(self._scan_dot(prev_tok))
                continue

            # Thai digits at token start (e.g., ๑๐, ๑ตัวแปร) -> E104
            if is_thai_digit(ch):
                self._handle_leading_thai_digit()

            # Orphan Thai combining marks (Mn) or standalone SARA AM (U+0E33) -> E102
            if is_thai_combining_or_dependent(ch):
                self._handle_orphan_thai_mark()

            # Identifiers and keywords
            if is_id_start(ch):
                tokens.append(self._scan_identifier())
                continue

            # Multi-character and single-character operators / delimiters
            op_tok = self._try_scan_operator_or_delimiter()
            if op_tok is not None:
                tokens.append(op_tok)
                continue

            # Anything else (including U+00A0, U+200B, U+2028, U+2029, Bidi, BOM at >0) -> E101
            mark = self._mark()
            bad = self._advance()
            if bad == "#":
                in_delimiters = (
                    self._paren_depth > 0
                    or self._bracket_depth > 0
                    or self._brace_depth > 0
                )
                raise make_e101(
                    char_label=describe_char_label(bad),
                    codepoint_hex=format_codepoint_hex(bad),
                    span=self._span_from(mark),
                    internal_ctx={"rule": "hash_comment_char", "char": repr(bad)},
                    found="#",
                    expected=("//",),
                    applicability="MaybeIncorrect" if in_delimiters else "MachineApplicable",
                    replacement="//",
                )
            raise make_e101(
                char_label=describe_char_label(bad),
                codepoint_hex=format_codepoint_hex(bad),
                span=self._span_from(mark),
                internal_ctx={"rule": "unsupported_char", "char": repr(bad)},
                found=bad if unicodedata.category(bad) not in {"Cf", "Cc", "Zl", "Zp", "Zs"} else format_codepoint_hex(bad),
            )

        eof_span = SourceSpan(
            offset_start=self._pos,
            offset_end=self._pos,
            line=self._line,
            col=self._col,
            end_col=self._col,
            display_col=self._display_col,
            display_end_col=self._display_col,
        )
        tokens.append(Token(TokenType.EOF, "", None, eof_span))
        return tokens

    def _scan_newline(self) -> Token | None:
        mark = self._mark()
        ch = self.source[self._pos]
        if ch == "\r" and self._peek(1) == "\n":
            self._pos += 2
            lexeme = "\r\n"
            end_col = self._col + 2
        else:
            self._pos += 1
            lexeme = ch
            end_col = self._col + 1

        span = SourceSpan(
            offset_start=mark[0],
            offset_end=self._pos,
            line=mark[1],
            col=mark[2],
            end_col=end_col,
            display_col=mark[3],
            display_end_col=mark[3],
        )

        self._line += 1
        self._col = 1
        self._display_col = 1

        # Line continuation: suppress NEWLINE inside (), [], or {} (v0.2 Spec Section 2).
        if self._paren_depth > 0 or self._bracket_depth > 0 or self._brace_depth > 0:
            return None
        return Token(TokenType.NEWLINE, lexeme, None, span)

    def _scan_comment(self) -> None:
        self._advance()  # '/'
        self._advance()  # '/'
        while not self._is_at_end():
            ch = self._peek()
            if ch == "\n" or ch == "\r":
                break
            mark = self._mark()
            consumed = self._advance()
            if consumed in BIDI_CONTROLS or consumed in FORBIDDEN_LINE_SEPARATORS or _is_surrogate(consumed):
                if _is_surrogate(consumed):
                    rule = "lone_surrogate_in_comment"
                elif consumed in BIDI_CONTROLS:
                    rule = "bidi_in_comment"
                else:
                    rule = "forbidden_separator_in_comment"
                raise make_e101(
                    char_label="UTF-16 surrogate" if _is_surrogate(consumed) else describe_char_label(consumed),
                    codepoint_hex=format_codepoint_hex(consumed),
                    span=self._span_from(mark),
                    internal_ctx={"rule": rule},
                )

    def _scan_string(self) -> Token:
        start_mark = self._mark()
        quote = self._advance()
        quote_span = self._span_from(start_mark)
        chars: list[str] = []

        while not self._is_at_end():
            ch = self._peek()
            if ch == "\n" or ch == "\r":
                raise make_e103(
                    quote=quote,
                    span=quote_span,
                    internal_ctx={"rule": "newline_in_string"},
                )

            if ch == quote:
                self._advance()
                span = self._span_from(start_mark)
                raw_lexeme = self.source[start_mark[0] : self._pos]
                return Token(TokenType.STRING, raw_lexeme, "".join(chars), span)

            if ch in BIDI_CONTROLS or ch in FORBIDDEN_LINE_SEPARATORS or _is_surrogate(ch):
                bad_mark = self._mark()
                bad = self._advance()
                if _is_surrogate(bad):
                    rule = "lone_surrogate_in_string"
                elif bad in BIDI_CONTROLS:
                    rule = "bidi_in_string"
                else:
                    rule = "forbidden_separator_in_string"
                raise make_e101(
                    char_label="UTF-16 surrogate" if _is_surrogate(bad) else describe_char_label(bad),
                    codepoint_hex=format_codepoint_hex(bad),
                    span=self._span_from(bad_mark),
                    internal_ctx={"rule": rule},
                )

            if ch == "\\":
                chars.append(self._scan_escape(quote, quote_span))
            else:
                chars.append(self._advance())

        raise make_e103(
            quote=quote,
            span=quote_span,
            internal_ctx={"rule": "eof_in_string"},
        )

    def _scan_escape(self, quote: str, quote_span: SourceSpan) -> str:
        esc_mark = self._mark()
        self._advance()  # consume '\'

        if self._is_at_end() or self._peek() in ("\n", "\r"):
            raise make_e103(
                quote=quote,
                span=quote_span,
                internal_ctx={"rule": "unterminated_escape"},
            )

        nxt = self._peek()
        if nxt in BIDI_CONTROLS or nxt in FORBIDDEN_LINE_SEPARATORS or _is_surrogate(nxt):
            bad_mark = self._mark()
            bad = self._advance()
            raise make_e101(
                char_label="UTF-16 surrogate" if _is_surrogate(bad) else describe_char_label(bad),
                codepoint_hex=format_codepoint_hex(bad),
                span=self._span_from(bad_mark),
                internal_ctx={
                    "rule": "lone_surrogate_in_escape"
                    if _is_surrogate(bad)
                    else "forbidden_char_in_escape"
                },
            )

        esc = self._advance()
        simple_escapes: dict[str, str] = {
            "\\": "\\",
            '"': '"',
            "'": "'",
            "n": "\n",
            "t": "\t",
            "r": "\r",
        }
        if esc in simple_escapes:
            return simple_escapes[esc]

        if esc == "u":
            return self._scan_unicode_escape(4, esc_mark)
        if esc == "U":
            return self._scan_unicode_escape(8, esc_mark)

        raise make_e101(
            char_label=f"'\\{esc}'",
            codepoint_hex=format_codepoint_hex(esc),
            span=self._span_from(esc_mark),
            internal_ctx={"rule": "invalid_escape", "escape": esc},
        )

    def _scan_unicode_escape(
        self,
        hex_len: int,
        esc_mark: tuple[int, int, int, int],
    ) -> str:
        hex_digits: list[str] = []
        for _ in range(hex_len):
            nxt = self._peek()
            if not nxt or nxt not in _ASCII_HEX_DIGITS:
                bad_seq = self.source[esc_mark[0] : self._pos]
                raise make_e101(
                    char_label=repr(bad_seq),
                    codepoint_hex=f"\\{'u' if hex_len == 4 else 'U'}",
                    span=self._span_from(esc_mark),
                    internal_ctx={
                        "rule": "truncated_unicode_escape",
                        "expected_digits": hex_len,
                        "got": bad_seq,
                    },
                )
            hex_digits.append(self._advance())

        codepoint = int("".join(hex_digits), 16)
        if codepoint > 0x10FFFF or (0xD800 <= codepoint <= 0xDFFF):
            bad_seq = self.source[esc_mark[0] : self._pos]
            raise make_e101(
                char_label=repr(bad_seq),
                codepoint_hex=f"U+{codepoint:04X}",
                span=self._span_from(esc_mark),
                internal_ctx={"rule": "invalid_unicode_scalar", "codepoint": codepoint},
            )
        return chr(codepoint)

    def _scan_number(self) -> Token:
        mark = self._mark()
        is_float = False

        while not self._is_at_end() and _is_ascii_digit(self._peek()):
            self._advance()

        if self._peek() == ".":
            if _is_ascii_digit(self._peek(1)):
                is_float = True
                self._advance()  # '.'
                while not self._is_at_end() and _is_ascii_digit(self._peek()):
                    self._advance()

                if self._peek() == "." or (
                    not self._is_at_end() and is_id_continue(self._peek())
                ):
                    self._consume_malformed_tail()
                    lexeme = self.source[mark[0] : self._pos]
                    raise make_e104(
                        lexeme=lexeme,
                        reason_th="จุดทศนิยมเกิน 1 จุดหรือมีอักษรติดท้ายตัวเลข",
                        span=self._span_from(mark),
                        internal_ctx={"rule": "malformed_float", "lexeme": lexeme},
                    )
            else:
                self._advance()  # '.'
                self._consume_malformed_tail()
                lexeme = self.source[mark[0] : self._pos]
                raise make_e104(
                    lexeme=lexeme,
                    reason_th="จุดทศนิยมต้องตามด้วยตัวเลขอารบิก 0–9",
                    span=self._span_from(mark),
                    internal_ctx={"rule": "trailing_dot_number", "lexeme": lexeme},
                )
        elif not self._is_at_end() and is_id_continue(self._peek()):
            self._consume_malformed_tail()
            lexeme = self.source[mark[0] : self._pos]
            raise make_e104(
                lexeme=lexeme,
                reason_th="ห้ามขึ้นต้นชื่อตัวแปรด้วยตัวเลขหรือติดอักษรต่อท้ายตัวเลข",
                span=self._span_from(mark),
                internal_ctx={"rule": "leading_digit_ident", "lexeme": lexeme},
            )

        span = self._span_from(mark)
        lexeme = self.source[mark[0] : self._pos]
        if is_float:
            try:
                value: int | float = float(lexeme)
            except (ValueError, OverflowError):
                raise make_e104(
                    lexeme=lexeme[:32] + ("..." if len(lexeme) > 32 else ""),
                    reason_th="ค่าทศนิยมเกินขอบเขตตัวเลขจำกัด (IEEE 754)",
                    span=span,
                    internal_ctx={"rule": "float_literal_overflow", "len": len(lexeme)},
                ) from None
            if not math.isfinite(value):
                raise make_e104(
                    lexeme=lexeme[:32] + ("..." if len(lexeme) > 32 else ""),
                    reason_th="ค่าทศนิยมเกินขอบเขตตัวเลขจำกัด (Infinity)",
                    span=span,
                    internal_ctx={"rule": "float_literal_non_finite", "len": len(lexeme)},
                )
        else:
            if len(lexeme) > MAX_INT_LITERAL_DIGITS:
                raise make_e104(
                    lexeme=lexeme[:32] + "...",
                    reason_th=f"จำนวนเต็มมีจำนวนหลักเกินขีดจำกัดสูงสุด ({MAX_INT_LITERAL_DIGITS:,} หลัก)",
                    span=span,
                    internal_ctx={
                        "rule": "int_literal_digits_limit",
                        "digits": len(lexeme),
                        "limit": MAX_INT_LITERAL_DIGITS,
                    },
                )
            try:
                value = int(lexeme)
            except ValueError:
                raise make_e104(
                    lexeme=lexeme[:32] + ("..." if len(lexeme) > 32 else ""),
                    reason_th=f"จำนวนเต็มมีจำนวนหลักเกินขีดจำกัดสูงสุด ({MAX_INT_LITERAL_DIGITS:,} หลัก)",
                    span=span,
                    internal_ctx={"rule": "int_literal_value_error", "digits": len(lexeme)},
                ) from None
        return Token(TokenType.NUMBER, lexeme, value, span)

    def _consume_malformed_tail(self) -> None:
        while not self._is_at_end() and (
            is_id_continue(self._peek()) or self._peek() == "."
        ):
            self._advance()

    def _scan_dot(self, prev_tok: Token | None) -> Token:
        mark = self._mark()
        after_postfix_base = (
            prev_tok is not None
            and prev_tok.type
            in (TokenType.IDENT, TokenType.RPAREN, TokenType.RBRACKET)
        )
        if not after_postfix_base and _is_ascii_digit(self._peek(1)):
            self._advance()  # '.'
            self._consume_malformed_tail()
            lexeme = self.source[mark[0] : self._pos]
            fixed_float = (
                f"0{lexeme}"
                if len(lexeme) > 1 and lexeme[1:].isascii() and lexeme[1:].isdigit()
                else None
            )
            raise make_e104(
                lexeme=lexeme,
                reason_th="ตัวเลขทศนิยมต้องมีตัวเลขนำหน้าจุด เช่น 0.5",
                span=self._span_from(mark),
                internal_ctx={"rule": "leading_dot_number", "lexeme": lexeme},
                found=lexeme,
                expected=(fixed_float,) if fixed_float is not None else ("0.5",),
                applicability="MachineApplicable" if fixed_float is not None else "Unspecified",
                replacement=fixed_float,
            )
        self._advance()  # '.'
        return Token(TokenType.DOT, ".", None, self._span_from(mark))

    def _handle_leading_thai_digit(self) -> None:
        mark = self._mark()
        self._advance()
        self._consume_malformed_tail()
        lexeme = self.source[mark[0] : self._pos]
        ascii_num, is_safe = _try_thai_numeral_to_ascii(lexeme)
        if ascii_num is not None and is_safe:
            app = "MachineApplicable"
            repl: str | None = ascii_num
            exp: tuple[str, ...] = (ascii_num,)
        elif ascii_num is not None:
            app = "MaybeIncorrect"
            repl = None
            exp = ("0-9",)
        else:
            app = "Unspecified"
            repl = None
            exp = ("0-9",)
        raise make_e104(
            lexeme=lexeme,
            reason_th="ห้ามใช้ตัวเลขไทยเป็นค่าคงที่ตัวเลขหรือขึ้นต้นชื่อตัวแปร ให้ใช้เลขอารบิก 0–9",
            span=self._span_from(mark),
            internal_ctx={"rule": "thai_digit_literal", "lexeme": lexeme},
            found=lexeme,
            expected=exp,
            applicability=app,
            replacement=repl,
        )

    def _handle_orphan_thai_mark(self) -> None:
        mark = self._mark()
        self._advance()
        # Capture consecutive orphan marks in the same span if present.
        while not self._is_at_end() and is_thai_combining_or_dependent(self._peek()):
            self._advance()
        lexeme = self.source[mark[0] : self._pos]
        raise make_e102(
            lexeme=lexeme,
            span=self._span_from(mark),
            internal_ctx={"rule": "orphan_thai_mark", "lexeme": lexeme},
        )

    def _scan_identifier(self) -> Token:
        mark = self._mark()
        self._advance()
        while not self._is_at_end() and is_id_continue(self._peek()):
            self._advance()

        span = self._span_from(mark)
        raw = self.source[mark[0] : self._pos]
        normalized = validate_thai_identifier(raw, span)

        kw_type = KEYWORDS.get(normalized)
        if kw_type is not None:
            literal: bool | None = None
            if kw_type is TokenType.TRUE:
                literal = True
            elif kw_type is TokenType.FALSE:
                literal = False
            return Token(kw_type, normalized, literal, span)

        return Token(TokenType.IDENT, normalized, None, span)

    def _try_scan_operator_or_delimiter(self) -> Token | None:
        mark = self._mark()
        ch = self._peek()
        nxt = self._peek(1)

        # Two-character operators (Maximal Munch)
        if ch == "*" and nxt == "*":
            self._advance()
            self._advance()
            return Token(TokenType.STAR_STAR, "**", None, self._span_from(mark))
        if ch == "=" and nxt == "=":
            self._advance()
            self._advance()
            return Token(TokenType.EQ, "==", None, self._span_from(mark))
        if ch == "!" and nxt == "=":
            self._advance()
            self._advance()
            return Token(TokenType.NEQ, "!=", None, self._span_from(mark))
        if ch == "<" and nxt == "=":
            self._advance()
            self._advance()
            return Token(TokenType.LTE, "<=", None, self._span_from(mark))
        if ch == ">" and nxt == "=":
            self._advance()
            self._advance()
            return Token(TokenType.GTE, ">=", None, self._span_from(mark))

        # Single-character operators that also have 2-char prefixes
        if ch == "*":
            self._advance()
            return Token(TokenType.STAR, "*", None, self._span_from(mark))
        if ch == "=":
            self._advance()
            return Token(TokenType.ASSIGN, "=", None, self._span_from(mark))
        if ch == "<":
            self._advance()
            return Token(TokenType.LT, "<", None, self._span_from(mark))
        if ch == ">":
            self._advance()
            return Token(TokenType.GT, ">", None, self._span_from(mark))

        single_type = _SINGLE_CHAR_TOKENS.get(ch)
        if single_type is not None:
            self._advance()
            if single_type is TokenType.LPAREN:
                self._paren_depth += 1
            elif single_type is TokenType.RPAREN and self._paren_depth > 0:
                self._paren_depth -= 1
            elif single_type is TokenType.LBRACKET:
                self._bracket_depth += 1
            elif single_type is TokenType.RBRACKET and self._bracket_depth > 0:
                self._bracket_depth -= 1
            elif single_type is TokenType.LBRACE:
                self._brace_depth += 1
            elif single_type is TokenType.RBRACE and self._brace_depth > 0:
                self._brace_depth -= 1
            return Token(single_type, ch, None, self._span_from(mark))

        return None


def tokenize(
    source: str,
    filename: str = "<input>",
    tab_width: int = DEFAULT_TAB_WIDTH,
) -> list[Token]:
    """Convenience entry point to tokenize ThaiCode source text."""
    return Lexer(source, filename=filename, tab_width=tab_width).tokenize()
