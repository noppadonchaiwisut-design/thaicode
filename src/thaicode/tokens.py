"""Token definitions, parallel source coordinates (SourceSpan), and NFC keyword table."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True, slots=True)
class SourceSpan:
    """Parallel source coordinates for a token or diagnostic (ThaiCode v0.1 Spec 2.5).

    Attributes:
        offset_start: 0-based inclusive Python ``str`` index.
        offset_end: 0-based exclusive Python ``str`` index.
        line: 1-based line number.
        col: 1-based inclusive code-point column on ``line``.
        end_col: 1-based exclusive code-point column on ``line``.
        display_col: 1-based inclusive visual display column on ``line``.
        display_end_col: 1-based exclusive visual display column on ``line``.
    """

    offset_start: int
    offset_end: int
    line: int
    col: int
    end_col: int
    display_col: int
    display_end_col: int


class TokenType(Enum):
    """All token kinds recognized by the ThaiCode v0.3 Lexer."""

    # Keywords (21 locked Thai keywords — v0.3 Single Canonical Word)
    LET = "LET"             # ให้
    IF = "IF"               # ถ้า
    ELIF = "ELIF"           # หรือถ้า
    ELSE = "ELSE"           # ไม่งั้น
    WHILE = "WHILE"         # ขณะที่
    FOR = "FOR"             # สำหรับ
    TO = "TO"               # ถึง
    BREAK = "BREAK"         # หยุด
    CONTINUE = "CONTINUE"   # ข้าม
    FUNC = "FUNC"           # นิยาม
    RETURN = "RETURN"       # คืนค่า
    END = "END"             # จบ
    AND = "AND"             # และ
    OR = "OR"               # หรือ
    NOT = "NOT"             # ไม่
    TRUE = "TRUE"           # จริง
    FALSE = "FALSE"         # เท็จ
    NIL = "NIL"             # ว่าง
    IMPORT = "IMPORT"       # นำเข้า
    FROM = "FROM"           # จาก
    AS = "AS"               # เป็น

    # Identifiers and literals
    IDENT = "IDENT"
    NUMBER = "NUMBER"
    STRING = "STRING"

    # Operators (13)
    PLUS = "PLUS"           # +
    MINUS = "MINUS"         # -
    STAR = "STAR"           # *
    SLASH = "SLASH"         # /
    PERCENT = "PERCENT"     # %
    STAR_STAR = "STAR_STAR" # **
    ASSIGN = "ASSIGN"       # =
    EQ = "EQ"               # ==
    NEQ = "NEQ"             # !=
    LT = "LT"               # <
    GT = "GT"               # >
    LTE = "LTE"             # <=
    GTE = "GTE"             # >=

    # Delimiters (9)
    LPAREN = "LPAREN"       # (
    RPAREN = "RPAREN"       # )
    LBRACKET = "LBRACKET"   # [
    RBRACKET = "RBRACKET"   # ]
    LBRACE = "LBRACE"       # {
    RBRACE = "RBRACE"       # }
    COLON = "COLON"         # :
    COMMA = "COMMA"         # ,
    DOT = "DOT"             # .

    # Structure (2)
    NEWLINE = "NEWLINE"
    EOF = "EOF"


@dataclass(frozen=True, slots=True)
class Token:
    """Immutable lexical token produced by the ThaiCode Lexer."""

    type: TokenType
    lexeme: str
    literal: int | float | str | bool | None
    span: SourceSpan


_RAW_KEYWORDS: tuple[tuple[str, TokenType], ...] = (
    ("ให้", TokenType.LET),
    ("ถ้า", TokenType.IF),
    ("หรือถ้า", TokenType.ELIF),
    ("ไม่งั้น", TokenType.ELSE),
    ("ขณะที่", TokenType.WHILE),
    ("สำหรับ", TokenType.FOR),
    ("ถึง", TokenType.TO),
    ("หยุด", TokenType.BREAK),
    ("ข้าม", TokenType.CONTINUE),
    ("นิยาม", TokenType.FUNC),
    ("คืนค่า", TokenType.RETURN),
    ("จบ", TokenType.END),
    ("และ", TokenType.AND),
    ("หรือ", TokenType.OR),
    ("ไม่", TokenType.NOT),
    ("จริง", TokenType.TRUE),
    ("เท็จ", TokenType.FALSE),
    ("ว่าง", TokenType.NIL),
    ("นำเข้า", TokenType.IMPORT),
    ("จาก", TokenType.FROM),
    ("เป็น", TokenType.AS),
)

# Keyword lookup table stored strictly in Unicode NFC form.
KEYWORDS: dict[str, TokenType] = {
    unicodedata.normalize("NFC", word): tok_type for word, tok_type in _RAW_KEYWORDS
}
