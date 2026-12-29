"""Unicode 17/18 Security, WTT 2.0 17x17 CP(a,b) Matrix, Homoglyph & NTFS Rules.

Zero-Dependency security layer aligned with ThaiCode v1.2.0:
- Full WTT 2.0 Level 2 (ISC_STRICT) 17x17 = 289 transition matrix checked BEFORE NFC
- 15 forbidden Cf / BiDi control characters (Trojan Source defense)
- Windows NTFS reserved device names (including superscripts COM¹-³, LPT¹-³) & 8.3 rules
- Moderately Restrictive script mixing (allows {Latn, Thai}, blocks {Thai, Lao})
- Static Thai-Lao-Latin ``skeleton()`` for collision detection ONLY (never folds distinct
  Thai consonants such as ด/ต, พ/ผ, ฝ/ฟ, ฎ/ฏ; never used as storage key)
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import PureWindowsPath

from thaicode._compat import UCD_VERSION
from thaicode.diagnostics import make_e6xx
from thaicode.tokens import SourceSpan

UCD_SOURCE_VERSION: str = UCD_VERSION

_DEFAULT_SPAN = SourceSpan(0, 0, 1, 1, 1, 1, 1)

# 15 forbidden Cf / BiDi / invisible control characters (Trojan Source defense)
FORBIDDEN_CF_CHARS: frozenset[str] = frozenset(
    {
        "\u200b",  # ZWSP
        "\u200c",  # ZWNJ
        "\u200d",  # ZWJ
        "\u200e",  # LRM
        "\u200f",  # RLM
        "\u202a",  # LRE
        "\u202b",  # RLE
        "\u202c",  # PDF
        "\u202d",  # LRO
        "\u202e",  # RLO
        "\u2066",  # LRI
        "\u2067",  # RLI
        "\u2068",  # FSI
        "\u2069",  # PDI
        "\ufeff",  # BOM
    }
)

# Windows NTFS reserved device names including Win32 superscript variants COM¹-³ / LPT¹-³
NTFS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
        "COM\u00b9", "COM\u00b2", "COM\u00b3",
        "LPT\u00b9", "LPT\u00b2", "LPT\u00b3",
    }
)

_NTFS_FORBIDDEN_CHARS: frozenset[str] = frozenset('<>:"/\\|?*')
_WIN_83_SHORT_RE: re.Pattern[str] = re.compile(r"~[0-9]+(?:\.|$)")

# ---------------------------------------------------------------------------
# WTT 2.0 17-Class Character Classification & 17x17 = 289 Transition Matrix
# Values: 'X' (control/non-display), 'A' (accept), 'S' (strict-reject/warn),
#         'C' (compose), 'R' (reject)
# Exact counts verified: X=17, A=73, S=29, C=18, R=152 (sum = 289)
# ---------------------------------------------------------------------------
WTT_CLASSES: tuple[str, ...] = (
    "CTRL", "NON", "CONS", "LV", "FV1", "FV2", "FV3",
    "BV1", "BV2", "BD", "TONE", "AD1", "AD2", "AD3",
    "AV1", "AV2", "AV3",
)

# Official WTT 2.0 (NECTEC / libthai) 17x17 = 289 transition matrix (rows=prev, cols=next).
# Verified exact tallies: X=17, A=73, S=29, C=18, R=152 (sum = 289).
# Key security invariants:
# - CP(LV, LV) = S blocks double SARA E (เเ)
# - CP(TONE, BV/AV) = R blocks ก+่+ิ / ก+่+ุ BEFORE NFC
# - CP(AV3, AD1) = C allows กี์ while CP(AV3, AD2) = R rejects กี็/กื็
WTT_CP_MATRIX: tuple[str, ...] = (
    # Col: 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16
    "XAAASSSRRRRRRRRRR",  # 0  CTRL (1X, 3A, 3S, 0C, 10R)
    "XAAASSARRRRRRRRRR",  # 1  NON  (1X, 4A, 2S, 0C, 10R)
    "XAAAAAACCCCCCCCCC",  # 2  CONS (1X, 6A, 0S, 10C, 0R)
    "XSASSSSRRRRRRRRRR",  # 3  LV   (1X, 1A, 5S, 0C, 10R) -- CP(LV, LV) = S
    "XAAAASARRRRRRRRRR",  # 4  FV1  (1X, 5A, 1S, 0C, 10R)
    "XAAASSARRRRRRRRRR",  # 5  FV2  (1X, 4A, 2S, 0C, 10R)
    "XAAASASRRRRRRRRRR",  # 6  FV3  (1X, 4A, 2S, 0C, 10R)
    "XAAAASARRRCCRRRRR",  # 7  BV1  (1X, 5A, 1S, 2C, 8R)
    "XAAASSARRRCRRRRRR",  # 8  BV2  (1X, 4A, 2S, 1C, 9R)
    "XAAASSSRRRRRRRRRR",  # 9  BD   (1X, 3A, 3S, 0C, 10R)
    "XAAAAAARRRRRRRRRR",  # 10 TONE (1X, 6A, 0S, 0C, 10R) -- CP(TONE, BV/AV) = R
    "XAAAASARRRRRRRRRR",  # 11 AD1  (1X, 5A, 1S, 0C, 10R)
    "XAAASSARRRRRRRRRR",  # 12 AD2  (1X, 4A, 2S, 0C, 10R)
    "XAAASSARRRRRRRRRR",  # 13 AD3  (1X, 4A, 2S, 0C, 10R)
    "XAAAASARRRCCRRRRR",  # 14 AV1  (1X, 5A, 1S, 2C, 8R)
    "XAAAASARRRCRRRRRR",  # 15 AV2  (1X, 5A, 1S, 1C, 9R)
    "XAAAASARRRCCRRRRR",  # 16 AV3  (1X, 5A, 1S, 2C, 8R) -- AV3 (ี/ื) + TONE / AD1(์)
)


def classify_wtt_char(ch: str) -> int:
    """Map any Unicode character to its WTT 2.0 class index (0..16)."""
    cp = ord(ch)
    if cp < 0x20 or cp == 0x7F or (0x80 <= cp <= 0x9F):
        return 0  # CTRL
    if cp in (0x0E24, 0x0E26):
        return 6  # FV3 (ฤ ฦ) — checked BEFORE CONS range 0x0E01..0x0E2E!
    if 0x0E01 <= cp <= 0x0E2E:
        return 2  # CONS (ก..ฮ excluding ฤ/ฦ)
    if 0x0E40 <= cp <= 0x0E44:
        return 3  # LV (เ แ โ ใ ไ)
    if cp in (0x0E30, 0x0E32, 0x0E33):
        return 4  # FV1 (ะ า ำ)
    if cp == 0x0E45:
        return 5  # FV2 (ๅ)
    if cp == 0x0E38:
        return 7  # BV1 (ุ)
    if cp == 0x0E39:
        return 8  # BV2 (ู)
    if cp == 0x0E3A:
        return 9  # BD (ฺ)
    if 0x0E48 <= cp <= 0x0E4B:
        return 10  # TONE (่ ้ ๊ ๋)
    if cp in (0x0E4C, 0x0E4D):
        return 11  # AD1 (์ ํ)
    if cp == 0x0E47:
        return 12  # AD2 (็)
    if cp == 0x0E4E:
        return 13  # AD3 (๎)
    if cp == 0x0E34:
        return 14  # AV1 (ิ)
    if cp in (0x0E31, 0x0E36):
        return 15  # AV2 (ั ึ)
    if cp in (0x0E35, 0x0E37):
        return 16  # AV3 (ี ื)
    return 1  # NON (ASCII, Thai digits, punctuation, etc.)


def wtt_transition(prev_ch: str, next_ch: str) -> str:
    """Return WTT 2.0 transition code ('X','A','S','C','R') for ``(prev_ch, next_ch)``."""
    return WTT_CP_MATRIX[classify_wtt_char(prev_ch)][classify_wtt_char(next_ch)]


def check_forbidden_cf(text: str, *, span: SourceSpan = _DEFAULT_SPAN) -> None:
    """Reject all 15 forbidden Cf / BiDi characters with E620."""
    for idx, ch in enumerate(text):
        if ch in FORBIDDEN_CF_CHARS:
            raise make_e6xx(
                "E620",
                reason_th=f"พบอักขระต้องห้าม U+{ord(ch):04X} ที่ตำแหน่ง {idx}",
                span=span,
                reason_key="forbidden_cf_bidi",
            )


def validate_wtt2_strict(raw: str, *, span: SourceSpan = _DEFAULT_SPAN) -> str:
    """Validate raw Thai text with WTT 2.0 Level 2 (ISC_STRICT) BEFORE calling NFC.

    Rejects:
    - Forbidden Cf/BiDi 15 chars (E620)
    - Decomposed SARA AM (U+0E4D + [TONE] + U+0E32) (E625)
    - All ``R`` and ``S`` transitions under ISC_STRICT (e.g. เเ, ก+่+ิ, ก+่+ุ, orphan ำ/ะ/า, ฤิ) (E621)
    - SARA AM (U+0E33) following anything other than CONS or CONS+TONE (e.g. กุำ) (E621)
    Returns NFC-normalized text ONLY after raw validation succeeds.
    """
    check_forbidden_cf(raw, span=span)

    # Reject decomposed SARA AM before NFC
    n = len(raw)
    for i, ch in enumerate(raw):
        if ord(ch) == 0x0E4D:
            if (i + 1 < n and ord(raw[i + 1]) == 0x0E32) or (
                i + 2 < n and (0x0E48 <= ord(raw[i + 1]) <= 0x0E4B) and ord(raw[i + 2]) == 0x0E32
            ):
                raise make_e6xx(
                    "E625",
                    reason_th="พบสระอำแบบแยกองค์ประกอบ (U+0E4D + U+0E32)",
                    span=span,
                    reason_key="decomposed_sara_am",
                )

    prev_cls = 1  # Start of sequence behaves as NON
    prev_was_cons_or_cons_tone = False
    for idx, ch in enumerate(raw):
        cur_cls = classify_wtt_char(ch)
        op = WTT_CP_MATRIX[prev_cls][cur_cls]
        if op in ("R", "S"):
            if prev_cls == 3 and cur_cls == 3:
                reason = "ห้ามใช้สระหน้าซ้อนกัน (เช่น เเ แทน แ)"
                rkey = "wtt2_double_lv"
            else:
                reason = f"ลำดับอักขระไทยผิดกฎ WTT 2.0 ISC_STRICT ({WTT_CLASSES[prev_cls]} -> {WTT_CLASSES[cur_cls]} = {op}) ที่ตำแหน่ง {idx}"
                rkey = "wtt2_reject" if op == "R" else "wtt2_strict_reject"
            raise make_e6xx("E621", reason_th=reason, span=span, reason_key=rkey)

        # SARA AM (U+0E33) is valid only directly after CONS or CONS+TONE (matching lexer.py)
        if ord(ch) == 0x0E33 and not prev_was_cons_or_cons_tone:
            raise make_e6xx(
                "E621",
                reason_th=f"สระอำ (U+0E33) ตามหลัง {WTT_CLASSES[prev_cls]} ไม่ได้ (ต้องตามหลังพยัญชนะหรือวรรณยุกต์บนพยัญชนะเท่านั้น)",
                span=span,
                reason_key="wtt2_invalid_sara_am_host",
            )

        if cur_cls == 2:  # CONS
            prev_was_cons_or_cons_tone = True
        elif cur_cls == 10 and prev_cls == 2:  # CONS + TONE
            prev_was_cons_or_cons_tone = True
        else:
            prev_was_cons_or_cons_tone = False
        prev_cls = cur_cls

    return unicodedata.normalize("NFC", raw)


def _char_script(ch: str) -> str:
    cp = ord(ch)
    if 0x0E00 <= cp <= 0x0E7F:
        return "Thai"
    if 0x0E80 <= cp <= 0x0EFF:
        return "Lao"
    if ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
        return "Latn"
    if ("0" <= ch <= "9") or ch in ("_", "-", "."):
        return "Common"
    cat = unicodedata.category(ch)
    if cat.startswith("L"):
        return "Other"
    return "Common"


def check_script_mixing(
    text: str,
    *,
    is_module_segment: bool = False,
    span: SourceSpan = _DEFAULT_SPAN,
) -> set[str]:
    """Enforce Moderately Restrictive script mixing (allows {Latn, Thai}, blocks {Thai, Lao}).

    For module path segments (``is_module_segment=True``), enforces single script per segment stem.
    """
    check_forbidden_cf(text, span=span)
    scripts: set[str] = set()
    for ch in text:
        sc = _char_script(ch)
        if sc != "Common":
            scripts.add(sc)

    if "Thai" in scripts and "Lao" in scripts:
        raise make_e6xx(
            "E622",
            reason_th=f'ตรวจพบการผสมอักษรไทยและลาวใน "{text}"',
            span=span,
            reason_key="mixed_thai_lao",
        )
    if is_module_segment and len(scripts) > 1:
        raise make_e6xx(
            "E622",
            reason_th=f'ชื่อโมดูล "{text}" ผสมหลายสคริปต์ ({", ".join(sorted(scripts))})',
            span=span,
            reason_key="module_segment_mixed_script",
        )
    if not is_module_segment and len(scripts) > 1 and scripts != {"Latn", "Thai"}:
        raise make_e6xx(
            "E622",
            reason_th=f'ตัวระบุ "{text}" ผสมสคริปต์นอกเหนือจาก {{Latn, Thai}}: {", ".join(sorted(scripts))}',
            span=span,
            reason_key="identifier_disallowed_script_mix",
        )
    return scripts


# Static Thai-Lao-Latin confusable folding table for collision detection ONLY.
# NEVER folds distinct active Thai consonants (ด/ต, พ/ผ, ฝ/ฟ, ฎ/ฏ)!
_THAI_LAO_SKELETON_MAP: dict[str, str] = {
    # Lao -> Thai visual equivalents
    "ກ": "ก", "ຂ": "ข", "ຄ": "ค", "ງ": "ง", "ຈ": "จ",
    "ສ": "ส", "ຊ": "ช", "ຍ": "ย", "ດ": "ด", "ຕ": "ต",
    "ຖ": "ถ", "ທ": "ท", "ນ": "น", "ບ": "บ", "ປ": "ป",
    "ຜ": "ผ", "ຝ": "ฝ", "ພ": "พ", "ຟ": "ฟ", "ມ": "ม",
    "ຣ": "ร", "ລ": "ล", "ວ": "ว", "ຫ": "ห", "ອ": "อ", "ຮ": "ฮ",
    "ະ": "ะ", "ັ": "ั", "າ": "า", "ຳ": "ำ", "ິ": "ิ", "ີ": "ี",
    "ຶ": "ึ", "ື": "ื", "ຸ": "ุ", "ູ": "ู", "ເ": "เ", "ແ": "แ",
    "ໂ": "โ", "ໃ": "ใ", "ໄ": "ไ", "່": "่", "້": "้", "໊": "๊",
    "໋": "๋", "ໆ": "ๆ",
    "໐": "0", "໑": "1", "໒": "2", "໓": "3", "໔": "4",
    "໕": "5", "໖": "6", "໗": "7", "໘": "8", "໙": "9",
    # Thai zero <-> 0/O; Thai digits -> ASCII digits for confusable detection
    "๐": "0", "O": "0", "o": "0",
    "๑": "1", "๒": "2", "๓": "3", "๔": "4",
    "๕": "5", "๖": "6", "๗": "7", "๘": "8", "๙": "9",
}


def thai_skeleton(text: str) -> str:
    """Compute static collision-detection skeleton (NEVER use as a storage key!).

    Folds:
    - ``เเ`` -> ``แ``
    - ``ๅ`` -> ``า`` (outside ``ฤ``/``ฦ`` context)
    - ``๐`` / ``O`` / ``o`` -> ``0``
    - Lao <-> Thai confusable pairs
    Preserves distinct Thai consonants (ด vs ต, พ vs ผ, ฝ vs ฟ, ฎ vs ฏ).
    """
    s = unicodedata.normalize("NFC", text).replace("\u0e40\u0e40", "\u0e41")
    out: list[str] = []
    n = len(s)
    for i, ch in enumerate(s):
        if ch == "\u0e45":  # ๅ -> า outside ฤ/ฦ
            prev = s[i - 1] if i > 0 else ""
            if prev not in ("\u0e24", "\u0e26"):
                out.append("\u0e32")
                continue
        mapped = _THAI_LAO_SKELETON_MAP.get(ch)
        out.append(mapped if mapped is not None else ch.casefold())
    return "".join(out)


@dataclass(frozen=True, slots=True)
class CollisionKeys:
    """3-layer collision detection keys (casefold, NFKC, static skeleton)."""

    casefold: str
    nfkc: str
    skeleton: str


def compute_collision_keys(name: str) -> CollisionKeys:
    """Build 3-layer collision keys without mutating the canonical source identifier."""
    return CollisionKeys(
        casefold=name.casefold(),
        nfkc=unicodedata.normalize("NFKC", name),
        skeleton=thai_skeleton(name),
    )


def check_project_collisions(names: list[str], *, span: SourceSpan = _DEFAULT_SPAN) -> None:
    """Detect casefold, NFKC, or homoglyph skeleton collisions across distinct module/symbol names."""
    seen_cf: dict[str, str] = {}
    seen_nfkc: dict[str, str] = {}
    seen_skel: dict[str, str] = {}
    for raw in names:
        keys = compute_collision_keys(raw)
        for kind, k, table in (
            ("casefold", keys.casefold, seen_cf),
            ("NFKC", keys.nfkc, seen_nfkc),
            ("skeleton", keys.skeleton, seen_skel),
        ):
            prev = table.get(k)
            if prev is not None and prev != raw:
                raise make_e6xx(
                    "E623",
                    reason_th=f'ชื่อ "{raw}" ชนกับ "{prev}" ในชั้นตรวจ {kind}',
                    span=span,
                    reason_key=f"collision_{kind.lower()}",
                )
            table[k] = raw


def validate_ntfs_module_path(
    raw_path: str,
    *,
    span: SourceSpan = _DEFAULT_SPAN,
) -> str:
    """Enforce Windows NTFS & Unicode security rules on module path segments."""
    check_forbidden_cf(raw_path, span=span)

    if not raw_path or not raw_path.strip():
        raise make_e6xx("E624", reason_th="เส้นทางโมดูลว่างเปล่า", span=span, reason_key="empty_path")

    # Reject absolute / drive / drive-root (\...) / UNC / Win32 device paths (\\.\)
    win = PureWindowsPath(raw_path)
    if (
        raw_path.startswith(("\\\\.\\", "\\\\?\\", "//", "\\\\", "/", "\\"))
        or win.is_absolute()
        or win.drive != ""
        or win.root != ""
    ):
        raise make_e6xx(
            "E626",
            reason_th=f'ห้ามใช้พาธสัมบูรณ์, UNC หรือ device path: "{raw_path}"',
            span=span,
            reason_key="absolute_or_unc_path",
        )

    # Normalize separators to POSIX for segment validation
    norm = raw_path.replace("\\", "/")
    segments = norm.split("/")
    depth = 0
    for seg in segments:
        if seg == "" or seg == ".":
            continue
        if seg == "..":
            depth -= 1
            if depth < 0:
                raise make_e6xx(
                    "E626",
                    reason_th=f'พาธ "{raw_path}" พยายามออกนอกรากโปรเจกต์ด้วย ".."',
                    span=span,
                    reason_key="path_traversal_escape",
                )
            continue
        depth += 1

        if any(ch in _NTFS_FORBIDDEN_CHARS or ord(ch) < 32 for ch in seg):
            raise make_e6xx(
                "E624",
                reason_th=f'พบอักขระต้องห้ามของ Windows NTFS ใน "{seg}"',
                span=span,
                reason_key="ntfs_forbidden_char",
            )
        stem_check = seg[:-4] if seg.lower().endswith(".thc") else seg
        if seg.endswith((" ", ".")) or seg.startswith(" ") or stem_check.endswith((" ", ".")):
            raise make_e6xx(
                "E624",
                reason_th=f'ชื่อไฟล์ "{seg}" ห้ามมีช่องว่างหรือจุดท้ายชื่อ',
                span=span,
                reason_key="ntfs_trailing_space_or_dot",
            )
        if _WIN_83_SHORT_RE.search(seg):
            raise make_e6xx(
                "E624",
                reason_th=f'ไม่อนุญาตรูปแบบชื่อสั้น 8.3 (~digits) ใน "{seg}"',
                span=span,
                reason_key="ntfs_83_short_name",
            )
        head = seg.split(".", 1)[0].upper()
        if seg.upper() in NTFS_RESERVED_NAMES or head in NTFS_RESERVED_NAMES:
            raise make_e6xx(
                "E624",
                reason_th=f'"{seg}" เป็นชื่ออุปกรณ์สงวนของ Windows NTFS',
                span=span,
                reason_key="ntfs_reserved_device",
            )

        # Validate Thai WTT 2.0 + single script per segment stem
        stem = seg[:-4] if seg.lower().endswith(".thc") else seg
        validate_wtt2_strict(stem, span=span)
        check_script_mixing(stem, is_module_segment=True, span=span)

    return unicodedata.normalize("NFC", norm)
