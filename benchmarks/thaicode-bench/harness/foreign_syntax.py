"""Foreign syntax and legacy v0.1 token detector for ThaiCode-Bench v0.8.0.

Implements SPEC-THAICODE-V0.8.0 Section 5.2 (Zero-Dependency Python 3.15):
1. Strips double-quoted string literals (``"..."``) and ``//...`` line comments
   character-by-character before scanning (preserving line breaks and column offsets).
2. Detects two forbidden token groups:
   - Python/JS Foreign Tokens:
     ``def``, ``elif``, ``else``, ``import``, ``from``, ``as``, ``print``,
     ``True``, ``False``, ``None``, ``return``, ``while``, ``for``,
     ``function``, ``const``, ``let``, ``var``, ``===``, ``!==``, ``+=``, ``-=``
   - Legacy v0.1 Tokens:
     ``ฟังก์ชัน``, ``มิฉะนั้น``, ``ความยาว``
3. Computes ``LCPR_thc`` (Language Contamination Purity Rate).

Note: Strictly avoids ``\\w`` / ``\\b`` regex word boundaries on Thai text
(per ThaiCode AGENTS.md Unicode invariants).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# Spec Section 5.2 locked token sets
PYTHON_JS_WORD_TOKENS: tuple[str, ...] = (
    "function",
    "return",
    "import",
    "const",
    "print",
    "while",
    "False",
    "True",
    "None",
    "elif",
    "else",
    "from",
    "def",
    "for",
    "let",
    "var",
    "as",
)

PYTHON_JS_OPERATOR_TOKENS: tuple[str, ...] = (
    "===",
    "!==",
    "+=",
    "-=",
)

LEGACY_V01_TOKENS: tuple[str, ...] = (
    "ฟังก์ชัน",
    "มิฉะนั้น",
    "ความยาว",
)

# Token boundary class covering ASCII identifier characters and the Thai Unicode block (U+0E00-U+0E7F)
_IDENT_CHAR_CLASS: str = r"A-Za-z0-9_\u0E00-\u0E7F"

_FOREIGN_WORD_RE: re.Pattern[str] = re.compile(
    rf"(?<![{_IDENT_CHAR_CLASS}])(?:{'|'.join(re.escape(t) for t in PYTHON_JS_WORD_TOKENS)})(?![{_IDENT_CHAR_CLASS}])"
)
_FOREIGN_OP_RE: re.Pattern[str] = re.compile(
    r"===|!==|\+=|-="
)
_LEGACY_V01_RE: re.Pattern[str] = re.compile(
    rf"(?<![{_IDENT_CHAR_CLASS}])(?:{'|'.join(re.escape(t) for t in LEGACY_V01_TOKENS)})(?![{_IDENT_CHAR_CLASS}])"
)


@dataclass(frozen=True, slots=True)
class ForeignTokenFinding:
    """Single detected foreign or legacy token occurrence."""

    token: str
    group: str  # "python_js_foreign" | "legacy_v01"
    line: int
    col: int
    file_name: str = "main.thc"

    def to_dict(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "group": self.group,
            "line": self.line,
            "col": self.col,
            "file_name": self.file_name,
        }


@dataclass(frozen=True, slots=True)
class ForeignSyntaxResult:
    """Result of scanning ThaiCode source(s) for foreign or legacy syntax."""

    is_pure_thaicode: bool
    foreign_tokens: tuple[ForeignTokenFinding, ...]
    legacy_tokens: tuple[ForeignTokenFinding, ...]

    @property
    def all_findings(self) -> tuple[ForeignTokenFinding, ...]:
        return self.foreign_tokens + self.legacy_tokens

    @property
    def unique_foreign_tokens(self) -> tuple[str, ...]:
        seen: list[str] = []
        for item in self.foreign_tokens:
            if item.token not in seen:
                seen.append(item.token)
        return tuple(seen)

    @property
    def unique_legacy_tokens(self) -> tuple[str, ...]:
        seen: list[str] = []
        for item in self.legacy_tokens:
            if item.token not in seen:
                seen.append(item.token)
        return tuple(seen)

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_pure_thaicode": self.is_pure_thaicode,
            "foreign_tokens": [f.to_dict() for f in self.foreign_tokens],
            "legacy_tokens": [f.to_dict() for f in self.legacy_tokens],
            "unique_foreign_tokens": list(self.unique_foreign_tokens),
            "unique_legacy_tokens": list(self.unique_legacy_tokens),
        }


def _split_lines_strict(source: str) -> list[str]:
    """Split strictly on \\r\\n, \\n, or \\r (never on U+2028/U+2029)."""
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    return normalized.split("\n")


def strip_strings_and_comments(source: str) -> str:
    """Replace ``"..."`` string literals and ``//...`` line comments with spaces.

    Preserves ``\\n`` line breaks and character column alignment so line/col
    positions of detected tokens match the original source.
    """
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    n = len(normalized)
    i = 0

    while i < n:
        ch = normalized[i]

        # Line comment: // ... until \n
        if ch == "/" and i + 1 < n and normalized[i + 1] == "/":
            while i < n and normalized[i] != "\n":
                out.append(" ")
                i += 1
            continue

        # Double-quoted string literal: "..." (supports \" and \\ escapes)
        if ch == '"':
            out.append(" ")
            i += 1
            while i < n:
                sc = normalized[i]
                if sc == "\n":
                    # Unterminated string stops at newline (ThaiCode E103 semantics)
                    out.append("\n")
                    i += 1
                    break
                if sc == "\\":
                    out.append(" ")
                    i += 1
                    if i < n and normalized[i] != "\n":
                        out.append(" ")
                        i += 1
                    continue
                if sc == '"':
                    out.append(" ")
                    i += 1
                    break
                out.append(" ")
                i += 1
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def scan_source(source: str, *, file_name: str = "main.thc") -> ForeignSyntaxResult:
    """Scan a single ThaiCode source string for foreign and legacy v0.1 tokens."""
    stripped = strip_strings_and_comments(source)
    lines = _split_lines_strict(stripped)

    foreign_findings: list[ForeignTokenFinding] = []
    legacy_findings: list[ForeignTokenFinding] = []

    for line_no, raw_line in enumerate(lines, start=1):
        # Scan Python/JS word tokens
        for match in _FOREIGN_WORD_RE.finditer(raw_line):
            foreign_findings.append(
                ForeignTokenFinding(
                    token=match.group(0),
                    group="python_js_foreign",
                    line=line_no,
                    col=match.start() + 1,
                    file_name=file_name,
                )
            )
        # Scan Python/JS operator tokens
        for match in _FOREIGN_OP_RE.finditer(raw_line):
            foreign_findings.append(
                ForeignTokenFinding(
                    token=match.group(0),
                    group="python_js_foreign",
                    line=line_no,
                    col=match.start() + 1,
                    file_name=file_name,
                )
            )
        # Scan Legacy v0.1 Thai tokens (NFC-normalized line for canonical matching)
        nfc_line = unicodedata.normalize("NFC", raw_line)
        for match in _LEGACY_V01_RE.finditer(nfc_line):
            legacy_findings.append(
                ForeignTokenFinding(
                    token=match.group(0),
                    group="legacy_v01",
                    line=line_no,
                    col=match.start() + 1,
                    file_name=file_name,
                )
            )

    foreign_findings.sort(key=lambda f: (f.line, f.col, f.token))
    legacy_findings.sort(key=lambda f: (f.line, f.col, f.token))
    is_pure = (not foreign_findings) and (not legacy_findings)
    return ForeignSyntaxResult(
        is_pure_thaicode=is_pure,
        foreign_tokens=tuple(foreign_findings),
        legacy_tokens=tuple(legacy_findings),
    )


def scan_files(files: Mapping[str, str]) -> ForeignSyntaxResult:
    """Scan a multi-file mapping (``{relative_path: content}``) for foreign/legacy tokens."""
    foreign_all: list[ForeignTokenFinding] = []
    legacy_all: list[ForeignTokenFinding] = []

    for fname in sorted(files.keys()):
        if not fname.lower().endswith(".thc"):
            continue
        res = scan_source(files[fname], file_name=fname)
        foreign_all.extend(res.foreign_tokens)
        legacy_all.extend(res.legacy_tokens)

    is_pure = (not foreign_all) and (not legacy_all)
    return ForeignSyntaxResult(
        is_pure_thaicode=is_pure,
        foreign_tokens=tuple(foreign_all),
        legacy_tokens=tuple(legacy_all),
    )


def compute_lcpr(results: Sequence[ForeignSyntaxResult]) -> float:
    """Compute ``LCPR_thc``: fraction of scanned submissions that are pure ThaiCode."""
    if not results:
        return 0.0
    pure_count = sum(1 for item in results if item.is_pure_thaicode)
    return pure_count / len(results)
