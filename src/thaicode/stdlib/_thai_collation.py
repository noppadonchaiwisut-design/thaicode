"""Deterministic Zero-Dependency Thai Collation & Exact Decimal Sort Keys (v1.1.0).

Produces versioned ``BLOB`` sort keys for SQLite ``ORDER BY ... BINARY`` so ordering
matches 100% across Python 3.14/3.15, Pyodide 314.0.8 (no ICU), and future Rust v2.0:
- ``thai_sort_key(text, ver=1)``: decomposes ``U+0E33`` -> ``U+0E4D + U+0E32``,
  reorders leading Thai vowels (``เ แ โ ใ ไ``) after their base consonant,
  weights Thai consonants ``ก..ฮ`` in dictionary order, and separates primary,
  vowel, and tone weights.
- ``decimal_sort_key(dec_text)``: order-preserving binary encoding for arbitrary
  signed ``Decimal`` values (so ``-10.00 < -2.00 < 0.00 < 2.00 < 10.00``).
"""

from __future__ import annotations

import struct
import unicodedata
from decimal import Decimal, InvalidOperation

COLLATION_VERSION: int = 1

_LEADING_VOWELS: frozenset[str] = frozenset({"เ", "แ", "โ", "ใ", "ไ"})
_THAI_TONES: frozenset[str] = frozenset({"\u0e48", "\u0e49", "\u0e4a", "\u0e4b"})
_THAI_MARKS: frozenset[str] = frozenset({"\u0e4c", "\u0e4d", "\u0e4e", "\u0e47"})

# Dictionary order of Thai consonants (including archaic ฤ/ฦ after ร/ล)
_THAI_CONSONANT_ORDER: dict[str, int] = {
    ch: idx
    for idx, ch in enumerate(
        "กขฃคฅฆงจฉชซฌญฎฏฐฑฒณดตถทธนบปผฝพฟภมยรฤลฦวศษสหฬอฮ",
        start=1,
    )
}

_THAI_VOWEL_ORDER: dict[str, int] = {
    ch: idx
    for idx, ch in enumerate(
        "ะัา\u0e4dิีึืุูเแโใไ",
        start=1,
    )
}


def normalize_thai_collation_source(text: str) -> str:
    """Decompose ``U+0E33`` (sara am) -> ``U+0E4D + U+0E32`` and reorder leading vowels."""
    nfc = unicodedata.normalize("NFC", text)
    # Decompose U+0E33 so NFC("กำ") == NFC("ก\u0e4d\u0e32")
    decomposed = nfc.replace("\u0e33", "\u0e4d\u0e32")
    chars = list(decomposed)
    out: list[str] = []
    i = 0
    n = len(chars)
    while i < n:
        ch = chars[i]
        if ch in _LEADING_VOWELS and i + 1 < n and chars[i + 1] in _THAI_CONSONANT_ORDER:
            # Move base consonant (+ combining marks except next consonant/leading vowel) before leading vowel
            base = chars[i + 1]
            out.append(base)
            i += 2
            while i < n and (
                chars[i] in _THAI_TONES
                or chars[i] in _THAI_MARKS
                or chars[i] in ("\u0e31", "\u0e34", "\u0e35", "\u0e36", "\u0e37", "\u0e38", "\u0e39", "\u0e3a")
            ):
                out.append(chars[i])
                i += 1
            out.append(ch)
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def thai_sort_key(text: str, *, version: int = COLLATION_VERSION) -> bytes:
    """Compute a deterministic binary Thai sort key (``BLOB`` with ``BINARY`` comparison)."""
    if version != COLLATION_VERSION:
        raise ValueError(f"Unsupported collation_ver={version} (expected {COLLATION_VERSION})")

    norm = normalize_thai_collation_source(text)
    primary: list[int] = []
    secondary: list[int] = []
    tertiary: list[int] = []

    for ch in norm:
        if ch in _THAI_CONSONANT_ORDER:
            # Band 0x20: Thai consonants (sorted before Latin)
            primary.append(0x2000 + _THAI_CONSONANT_ORDER[ch])
            secondary.append(0x01)
            tertiary.append(0x01)
        elif ch in _THAI_VOWEL_ORDER:
            # Band 0x30: Thai vowels (secondary weight after base consonants)
            secondary.append(0x20 + _THAI_VOWEL_ORDER[ch])
        elif ch in _THAI_TONES:
            tertiary.append(0x20 + (ord(ch) - 0x0E47))
        elif ch in _THAI_MARKS:
            tertiary.append(0x30 + (ord(ch) - 0x0E40))
        else:
            folded = ch.casefold()
            for fc in folded:
                cp = ord(fc)
                if cp < 0x80:
                    primary.append(0x4000 + cp)
                else:
                    primary.append(0x5000 + (cp & 0xFFFF))
                secondary.append(0x01)
                tertiary.append(0x01 if fc == ch else 0x02)

    buf = bytearray()
    buf.append(version & 0xFF)
    for w in primary:
        buf.extend(struct.pack(">H", w & 0xFFFF))
    buf.append(0x00)
    buf.extend(bytes(min(255, x) for x in secondary))
    buf.append(0x00)
    buf.extend(bytes(min(255, x) for x in tertiary))
    return bytes(buf)


def decimal_sort_key(dec_text: str) -> bytes:
    """Compute an order-preserving binary sort key for a signed finite Decimal string.

    Guarantees ``-10.00 < -2.00 < 0.00 < 2.00 < 10.00`` under SQLite ``BLOB BINARY``.
    """
    try:
        d = Decimal(str(dec_text).strip())
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal string for sort key: {dec_text!r}") from exc
    if not d.is_finite():
        raise ValueError(f"Non-finite decimal forbidden: {dec_text!r}")
    if d == 0:
        return b"\x02"

    sign_byte = 0x03 if d > 0 else 0x01
    norm = abs(d).normalize()
    sign_tuple = norm.as_tuple()
    assert isinstance(sign_tuple.exponent, int)
    digits = "".join(str(x) for x in sign_tuple.digits)
    # Canonical scientific exponent: d = 0.<digits> * 10^(exp10)
    exp10 = len(digits) + sign_tuple.exponent
    # Bias exponent to uint32 range
    biased_exp = exp10 + (1 << 31)
    if biased_exp < 0 or biased_exp > 0xFFFFFFFF:
        raise ValueError(f"Decimal exponent out of sort-key range: {exp10}")

    if d > 0:
        exp_bytes = struct.pack(">I", biased_exp)
        mant = digits.rstrip("0").encode("ascii")
        # Append 0x00 terminator (< '0'=0x30) so shorter prefix "1" < "12"
        return bytes([sign_byte]) + exp_bytes + mant + b"\x00"
    else:
        # Invert exponent and digits for negative numbers
        exp_bytes = struct.pack(">I", 0xFFFFFFFF - biased_exp)
        inv_digits = bytes((0xFF - ord(c)) for c in digits.rstrip("0"))
        return bytes([sign_byte]) + exp_bytes + inv_digits + b"\xFF"
