"""Thai-language diagnostics, Exit Codes (CLI Contract v1.0), and visual caret rendering."""

from __future__ import annotations

import difflib
import os
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, TextIO

from thaicode.text_width import DEFAULT_TAB_WIDTH, expand_tabs_visual
from thaicode.tokens import SourceSpan, Token, TokenType

# Standard cross-platform exit codes (CLI Contract v1.0 — plain ints, never os.EX_*)
EXIT_OK: int = 0
EXIT_USAGE_ERROR: int = 64      # THC-CLI-* (invalid usage, flags, args, non-TTY REPL)
EXIT_CODE_ERROR: int = 65       # E101–E507 (all .thc code errors across all stages)
EXIT_SYNTAX_ERROR: int = 65     # Backward-compatible alias for EXIT_CODE_ERROR
EXIT_RUNTIME_ERROR: int = 65    # Backward-compatible alias for EXIT_CODE_ERROR (v1.0: 70 -> 65)
EXIT_IO_ERROR: int = 66         # THC-IO-* (missing file, directory, invalid UTF-8)
EXIT_INTERNAL_ERROR: int = 70   # THC-INT-* (unhandled Python exception / interpreter bug)
EXIT_OS_ERROR: int = 71         # THC-OS-* / THC-SEC-* (OS / permission / environment error)
EXIT_PANIC: int = 101           # THC-INT-PANIC (reserved for Rust native fatal panic)
EXIT_TIMEOUT: int = 124         # THC-CLI-TIMEOUT (--timeout wall-clock exceeded)

# ANSI SGR escape sequences (used only when color is explicitly enabled for human-readable output)
_ANSI_RESET: str = "\x1b[0m"
_ANSI_BOLD_RED: str = "\x1b[1;31m"
_ANSI_CYAN: str = "\x1b[36m"
_ANSI_YELLOW: str = "\x1b[33m"

_PHASE_TO_STAGE: dict[str, str] = {
    "LEX": "lexer",
    "PARSE": "parser",
    "RESOLVE": "resolver",
    "RUNTIME": "runtime",
    "IMPORT": "import",
    "STDLIB": "stdlib",
    "MODLOCK": "modlock",
    "UNICODE": "unicode",
    "FMT": "fmt",
    "TEST": "test",
    "MIGRATE": "migrate",
    "DOCTEST": "doctest",
    "PKGLOCK": "pkg_lock",
    "BILINGUAL": "bilingual_ir",
    "AGENTMCP": "agent_mcp",
    "CRYPTOWIT": "crypto_wit",
}

# Additive JSON Diagnostics constants (v1.0.2, 100% backward-compatible with CLI Contract v1.0)
APPLICABILITY_LEVELS: tuple[str, ...] = (
    "MachineApplicable",
    "MaybeIncorrect",
    "HasPlaceholders",
    "Unspecified",
)
_APPLICABILITY_SET: frozenset[str] = frozenset(APPLICABILITY_LEVELS)
MAX_EXPECTED_ITEMS: int = 5
MAX_JSON_DIAGNOSTICS: int = 5
MAX_CAUSE_DEPTH: int = 4
MAX_SECONDARY_SPANS: int = 4
_LANG_ERROR_CODE_RE: re.Pattern[str] = re.compile(r"^E[1-8]\d{2}$")


def sanitize_cause(cause: Mapping[str, Any] | None, *, _depth: int = 0) -> dict[str, Any] | None:
    """Clamp nested diagnostic ``cause`` chain to ``MAX_CAUSE_DEPTH`` (4) levels."""
    if cause is None or _depth >= MAX_CAUSE_DEPTH:
        return None
    out: dict[str, Any] = {}
    for key in ("code", "reason_key", "message", "primary_code"):
        val = cause.get(key)
        if val is not None:
            out[key] = str(val)
    nested = cause.get("cause")
    if isinstance(nested, Mapping) and _depth + 1 < MAX_CAUSE_DEPTH:
        sanitized_nested = sanitize_cause(nested, _depth=_depth + 1)
        if sanitized_nested is not None:
            out["cause"] = sanitized_nested
    return out or None


def normalize_applicability(value: str | None) -> str:
    """Validate and normalize an additive diagnostic applicability level."""
    if value in _APPLICABILITY_SET:
        return value
    return "Unspecified"


def normalize_expected(items: Sequence[str] | None) -> list[str]:
    """Deduplicate and cap ``expected[]`` to at most ``MAX_EXPECTED_ITEMS`` (5)."""
    if not items:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, str) or not item:
            continue
        if item not in seen:
            seen.add(item)
            out.append(item)
            if len(out) >= MAX_EXPECTED_ITEMS:
                break
    return out


def default_doc_ref_for_code(code: str) -> str | None:
    """Return the canonical offline documentation anchor for ``code`` (Gate 4 aligned)."""
    if _LANG_ERROR_CODE_RE.match(code):
        return f"docs/ai/errors.md#{code.lower()}"
    if code.startswith("THC-"):
        return "docs/ai/errors.md#cli-io-os--internal-exit-codes"
    return None


class ExecutionTimeoutError(Exception):
    """Internal control exception raised when ``--timeout`` wall-clock limit is exceeded."""

    def __init__(self, timeout_seconds: float) -> None:
        super().__init__(f"Execution exceeded timeout of {timeout_seconds:g}s")
        self.timeout_seconds: float = timeout_seconds


def should_use_color(
    stream: TextIO | None,
    *,
    json_mode: bool = False,
    environ: Mapping[str, str] | None = None,
) -> bool:
    """Determine whether ANSI colors should be emitted (CLI Contract v1.0 Section 2).

    Precedence:
    1. ``--json`` -> ALWAYS False (JSON must never contain ANSI escape codes).
    2. ``NO_COLOR`` set and non-empty -> False.
    3. ``FORCE_COLOR == "1"`` -> True (human-readable mode only).
    4. Otherwise -> True iff ``stream.isatty()`` is True.
    """
    if json_mode:
        return False
    env = os.environ if environ is None else environ
    no_color = env.get("NO_COLOR")
    if no_color is not None and no_color != "":
        return False
    if env.get("FORCE_COLOR") == "1":
        return True
    if stream is None:
        return False
    isatty_fn = getattr(stream, "isatty", None)
    if callable(isatty_fn):
        try:
            return bool(isatty_fn())
        except (AttributeError, OSError, ValueError):
            return False
    return False


def _count_newlines(text: str) -> int:
    """Count line breaks strictly on ``\\r\\n``, ``\\n``, or ``\\r`` (matching Spec 2.1)."""
    count = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\r":
            count += 1
            if i + 1 < n and text[i + 1] == "\n":
                i += 2
            else:
                i += 1
        elif ch == "\n":
            count += 1
            i += 1
        else:
            i += 1
    return count


def compute_span_json(source: str, span: SourceSpan) -> dict[str, int]:
    """Serialize ``SourceSpan`` to CLI Contract v1.0 JSON ``span`` object.

    Fields:
    - ``line``, ``end_line``: 1-based line numbers
    - ``col``, ``end_col``: 1-based Unicode scalar columns
    - ``display_col``: 1-based Thai visual column
    - ``byte_start``, ``byte_end``: 0-based UTF-8 byte offsets (relative to BOM-stripped source)
    """
    bom_shift = 1 if source.startswith("\ufeff") else 0
    effective = source[bom_shift:]
    n = len(effective)
    start_idx = max(0, min(n, span.offset_start - bom_shift))
    end_idx = max(start_idx, min(n, span.offset_end - bom_shift))

    byte_start = len(effective[:start_idx].encode("utf-8", errors="replace"))
    segment = effective[start_idx:end_idx]
    byte_end = byte_start + len(segment.encode("utf-8", errors="replace"))
    nl_count = _count_newlines(segment)
    end_line = span.line + nl_count
    if nl_count > 0:
        last_break = max(segment.rfind("\n"), segment.rfind("\r"))
        end_col = (len(segment) - last_break - 1) + 1
    else:
        end_col = span.end_col

    return {
        "line": span.line,
        "end_line": end_line,
        "col": span.col,
        "end_col": end_col,
        "display_col": span.display_col,
        "byte_start": byte_start,
        "byte_end": byte_end,
    }


def make_cli_diagnostic(
    *,
    code: str,
    stage: str,
    message: str,
    hint: str = "",
    file: str | None = None,
    span: dict[str, int] | None = None,
    severity: str = "error",
    found: str | None = None,
    expected: Sequence[str] | None = None,
    applicability: str = "Unspecified",
    replacement: str | None = None,
    doc_ref: str | None = None,
    secondary_span: dict[str, Any] | None = None,
    secondary_spans: Sequence[dict[str, Any]] | None = None,
    reason_key: str | None = None,
    category: str | None = None,
    retryable: bool = False,
    upstream: Mapping[str, Any] | None = None,
    cause: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a CLI Contract v1.0 + v1.0.2/v1.1.0 Additive JSON diagnostic dictionary."""
    resolved_doc_ref = doc_ref if doc_ref is not None else default_doc_ref_for_code(code)
    norm_secondary_spans: list[dict[str, Any]] = []
    if secondary_spans:
        norm_secondary_spans = list(secondary_spans[:MAX_SECONDARY_SPANS])
    elif secondary_span is not None:
        norm_secondary_spans = [secondary_span]
    diag: dict[str, Any] = {
        "code": code,
        "severity": severity,
        "stage": stage,
        "message": message,
        "file": file,
        "span": span,
        "hint": hint,
        "found": found,
        "expected": normalize_expected(expected),
        "applicability": normalize_applicability(applicability),
        "replacement": replacement,
        "doc_ref": resolved_doc_ref,
        "secondary_span": secondary_span,
        "secondary_spans": norm_secondary_spans,
        "reason_key": reason_key,
        "category": category,
        "retryable": bool(retryable),
        "upstream": dict(upstream) if upstream is not None else None,
        "cause": sanitize_cause(cause),
    }
    return diag

# Bidi control characters that must be stripped from rendered snippets to avoid terminal spoofing.
_BIDI_RENDER_STRIP: frozenset[str] = frozenset(
    {
        "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
        "\u2066", "\u2067", "\u2068", "\u2069",
    }
)

# Spec Section 6 templates for Stage 1 (LEX: E101–E104)
LEX_ERROR_TEMPLATES: dict[str, tuple[str, str]] = {
    "E101": (
        "พบอักขระที่ไม่รองรับ {char_label} (รหัส {codepoint_hex})",
        "ลบอักขระนี้ออก หรือเปลี่ยนเป็นช่องว่าง/ตัวอักษรปกติ",
    ),
    "E102": (
        'พบเครื่องหมายประกอบอักษรไทย "{lexeme}" ไม่ถูกต้องตามหลักภาษา',
        "ตรวจสอบพยัญชนะฐานและลำดับสระ-วรรณยุกต์ (WTT 2.0)",
    ),
    "E103": (
        "ข้อความที่เริ่มด้วย {quote} ยังไม่ได้ปิดก่อนจบบรรทัดหรือจบไฟล์",
        "เติมเครื่องหมาย {quote} ปิดท้ายข้อความ",
    ),
    "E104": (
        'รูปแบบตัวเลขหรือชื่อ "{lexeme}" ไม่ถูกต้อง ({reason_th})',
        "ใช้เลขอารบิก 0–9 ทศนิยมไม่เกิน 1 จุด และไม่ขึ้นต้นชื่อด้วยตัวเลข",
    ),
}

# Spec Section 7 templates for Stage 2 (PARSE: E201–E205)
PARSE_ERROR_TEMPLATES: dict[str, tuple[str, str]] = {
    "E201": (
        'ไม่เข้าใจคำสั่ง "{lexeme}" ในตำแหน่งนี้',
        'ตรวจสอบตัวสะกด: คุณหมายถึง "{suggestion}" หรือไม่?',
    ),
    "E202": (
        "คาดว่าจะพบ {expected_th} เพื่อปิดคู่กับ {opener_th} ก่อน {found_th}",
        "เติม {expected_th} ให้ครบคู่กับ {opener_th} ที่บรรทัด {sec_line}",
    ),
    "E203": (
        'ไม่สามารถใช้คำสั่ง "{kw}" ต่อหลัง "{prev_kw}" ได้',
        'ย้ายบล็อก "{kw}" ไปไว้ก่อนบล็อก "{prev_kw}"',
    ),
    "E204": (
        "คาดว่าจะพบค่าหรือนิพจน์ในตำแหน่งนี้ แต่พบ {found_th}",
        "เติมค่า ตัวแปร หรือนิพจน์ให้สมบูรณ์",
    ),
    "E205": (
        'เป้าหมายฝั่งซ้ายของเครื่องหมาย "=" ไม่ถูกต้อง ไม่สามารถกำหนดค่าให้นิพจน์นี้ได้',
        'ใช้ชื่อตัวแปร (เช่น "ก = ค่า") หรือดัชนี/คีย์ (เช่น "รายการ[0] = ค่า") เป็นฝั่งซ้าย หรือใช้ "==" เพื่อเปรียบเทียบ',
    ),
}

# Spec Section 7 (v0.2) & Section 6 (v0.3) templates for Stage 3 (RESOLVE: E251–E255)
RESOLVE_ERROR_TEMPLATES: dict[str, tuple[str, str]] = {
    "E251": (
        'ไม่สามารถใช้คำสั่ง "คืนค่า" นอกฟังก์ชันได้',
        'ใช้คำสั่ง "คืนค่า" ภายในบล็อก "นิยาม ... จบ" เท่านั้น',
    ),
    "E252": (
        'ไม่สามารถใช้คำสั่ง "{kw}" นอกลูปได้',
        'ใช้คำสั่ง "{kw}" ภายในลูป "ขณะที่" หรือ "สำหรับ" เท่านั้น (ไม่สามารถข้ามขอบเขตฟังก์ชันได้)',
    ),
    "E253": (
        'ไม่สามารถอ่านตัวแปรท้องถิ่น "{name}" ในนิพจน์ค่าเริ่มต้นของตัวเองได้',
        'เปลี่ยนชื่อตัวแปรใหม่หรือกำหนดค่าให้ "{name}" เสร็จก่อนนำไปใช้งาน',
    ),
    "E254": (
        'ชื่อ "{name}" ถูกประกาศไว้แล้วในขอบเขตท้องถิ่นเดียวกัน',
        'เปลี่ยนชื่อตัวแปร/พารามิเตอร์ไม่ให้ซ้ำกัน หรือใช้ "{name} = ..." หากต้องการแก้ไขค่าเดิม',
    ),
    "E255": (
        'คำสั่งนำเข้า ("{kw}") ใช้ได้เฉพาะระดับบนสุดของไฟล์เท่านั้น',
        'ย้ายคำสั่ง "นำเข้า" หรือ "จาก ... นำเข้า" ไปไว้ที่ระดับบนสุดของไฟล์ (นอกฟังก์ชัน บล็อกเงื่อนไข และลูป)',
    ),
}

# Spec Section 7 templates for Stage 4 (RUNTIME: E301–E307)
RUNTIME_ERROR_TEMPLATES: dict[str, tuple[str, str]] = {
    "E301": (
        'ไม่พบชื่อ "{name}" ในขอบเขตการทำงานปัจจุบัน',
        'ประกาศด้วย ให้ {name} = ... ก่อนใช้ (หรือหมายถึง "{suggestion}"?)',
    ),
    "E302": (
        'ไม่สามารถใช้ "{op}" กับค่าชนิด {left_type} และ {right_type} ได้',
        "ตรวจสอบและแปลงชนิดข้อมูลให้เข้ากันก่อนคำนวณ",
    ),
    "E303": (
        "ไม่สามารถหารด้วยศูนย์ (0) ได้",
        "ตรวจสอบค่าตัวหารไม่ให้เป็น 0 ก่อนคำนวณ",
    ),
    "E304": (
        'ฟังก์ชัน "{fn_name}" ต้องการ {expected_n} ค่า แต่ได้รับ {actual_n} ค่า',
        "ส่งค่าให้ครบ {expected_n} ค่าตามนิยามที่บรรทัด {sec_line}",
    ),
    "E305": (
        "ดัชนี {index} ออกนอกขอบเขตของ{target_type} (ขนาด {length})",
        "ตรวจสอบให้ดัชนีอยู่ในช่วงที่ถูกต้องของ{target_type}",
    ),
    "E306": (
        "ไม่พบคีย์ {key_repr} ในพจนานุกรม",
        "ตรวจสอบว่ามีคีย์นี้อยู่ก่อนด้วยฟังก์ชัน มีคีย์(พจนานุกรม, คีย์)",
    ),
    "E307": (
        "โครงสร้างพจนานุกรมถูกเปลี่ยนแปลง (เพิ่มหรือลบคีย์) ระหว่างการวนซ้ำ",
        "หลีกเลี่ยงการเพิ่มหรือลบคีย์ขณะวนซ้ำ หรือดึงรายการคีย์ล่วงหน้าด้วย รายการคีย์(พจนานุกรม)",
    ),
}

# Spec Section 6 (v0.3) templates for Module System (IMPORT: E401–E407)
IMPORT_ERROR_TEMPLATES: dict[str, tuple[str, str]] = {
    "E401": (
        'ไม่พบโมดูล "{specifier}"',
        "ตรวจสอบชื่อไฟล์ พาธสัมพัทธ์ หรือคำนำหน้าโมดูลมาตรฐานให้ถูกต้อง",
    ),
    "E402": (
        'พาธนำเข้า "{specifier}" ไม่ปลอดภัยหรือออกนอกขอบเขตโฟลเดอร์โครงการ ({reason_th})',
        "ใช้พาธสัมพัทธ์ภายในโฟลเดอร์โครงการเท่านั้น ห้ามใช้พาธสัมบูรณ์ ไดรฟ์ หรือออกนอกโฟลเดอร์หลัก",
    ),
    "E403": (
        "ตรวจพบการนำเข้าโมดูลวนซ้ำ (Circular Import): {cycle_chain}",
        "แยกโค้ดที่ใช้ร่วมกันออกไปไว้ในโมดูลกลาง เพื่อไม่ให้โมดูลนำเข้าวนกลับมาหากัน",
    ),
    "E404": (
        'ไม่สามารถอ่านไฟล์โมดูล "{specifier}" เป็น UTF-8 ได้',
        "บันทึกไฟล์โมดูลใหม่ด้วยการเข้ารหัส UTF-8 (ไม่ใช้ CP874 หรือ TIS-620)",
    ),
    "E405": (
        'เกิดข้อผิดพลาดระดับระบบไฟล์ขณะโหลดโมดูล "{specifier}" ({reason_th})',
        "ตรวจสอบสิทธิ์การอ่านไฟล์ ลิงก์สัญลักษณ์ (Symlink) และความสมบูรณ์ของไฟล์ในระบบ",
    ),
    "E406": (
        'ไม่สามารถนำเข้าไฟล์ "{specifier}" ได้ เพราะนามสกุลไฟล์ต้องเป็น ".thc" เท่านั้น',
        'เปลี่ยนนามสกุลไฟล์โมดูลเป็น ".thc" ก่อนนำเข้า',
    ),
    "E407": (
        'ไม่สามารถเข้าถึงหรือผูกชื่อ "{name}" จากโมดูลได้ ({reason_th})',
        "ตรวจสอบชื่อสมาชิกสาธารณะ (ต้องไม่ขึ้นต้นด้วย _) หรือเปลี่ยนชื่อแฝงด้วยคำว่า เป็น เพื่อไม่ให้ชนตัวแปรเดิม",
    ),
}

# Spec Section 4 (v0.4) templates for Thai Standard Library (STDLIB: E501–E507)
STDLIB_ERROR_TEMPLATES: dict[str, tuple[str, str]] = {
    "E501": (
        'เส้นทางไฟล์ "{path}" ไม่ปลอดภัยหรือไม่ถูกต้องตามกฎระบบไฟล์ ({reason_th})',
        "ใช้เส้นทางสัมพัทธ์ภายในโฟลเดอร์โครงการเท่านั้น ห้ามใช้พาธสัมบูรณ์ ไดรฟ์ ชื่ออุปกรณ์สงวน Win32 หรือออกนอกโฟลเดอร์หลัก",
    ),
    "E502": (
        'ไม่สามารถดำเนินการกับไฟล์ "{path}" ได้ ({reason_th})',
        "ตรวจสอบว่ามีไฟล์และโฟลเดอร์อยู่จริง มีสิทธิ์เข้าถึง หรือเปิดใช้ตัวเลือก เขียนทับ = จริง หากต้องการเขียนทับไฟล์เดิม",
    ),
    "E503": (
        'ไม่สามารถอ่านไฟล์ "{path}" เป็น UTF-8 ได้ ({reason_th})',
        "บันทึกไฟล์ใหม่ด้วยการเข้ารหัส UTF-8 (ไม่รองรับ CP874 หรือ TIS-620)",
    ),
    "E504": (
        "ข้อผิดพลาดในการจัดการ JSON ({reason_th})",
        "ตรวจสอบรูปแบบ JSON ตามมาตรฐาน RFC 8259 (ห้าม NaN/Infinity คีย์ต้องเป็นข้อความ และห้ามวงจรอ้างอิงวนซ้ำ)",
    ),
    "E505": (
        "ข้อมูลวันที่หรือเวลาไม่ถูกต้อง ({reason_th})",
        "ตรวจสอบเลขปี พ.ศ. (544–10542), เดือน, วัน, เวลา, โครงสร้างพจนานุกรมวันที่ หรือรูปแบบ ISO 8601 ที่มีเขตเวลาชัดเจน",
    ),
    "E506": (
        "รูปแบบตัวเลขหรือเงินบาทไม่ถูกต้อง ({reason_th})",
        "ส่งค่าเป็นจำนวนเต็มหรือข้อความตัวเลขอารบิก/เลขไทย ๐–๙ ที่ถูกต้องเท่านั้น (ห้ามใช้ float หรือตรรกะ)",
    ),
    "E507": (
        "พารามิเตอร์หรือตัวเลือกของไลบรารีมาตรฐานไม่ถูกต้อง ({reason_th})",
        "ตรวจสอบชื่อคีย์และชนิดค่าในพจนานุกรมตัวเลือก โหมดปัดเศษ (HALF_UP/HALF_EVEN) หรือช่วงตัวเลขที่อนุญาต",
    ),
}

# Reserved standard library error code range for v1.1+ modules (E508–E599)
RESERVED_STDLIB_ERROR_RANGE: tuple[int, int] = (508, 599)

# v1.1.0 Two-Tier Hybrid Taxonomy: 46 active codes + 46 reserved slots (CLI Exit Code = 65)
# Buffer reserved: E508–E509 (2)
# Bytes active:    E510–E516 (7),  reserved: E517–E529 (13)
# Resource active: E530–E541 (12), reserved: E542–E549 (8)
# Database active: E550–E562 (13), reserved: E563–E569 (7)
# Web active:      E570–E581 (12), reserved: E582–E589 (8)
# Platform active: E590–E591 (2),  reserved: E592–E599 (8)
STDLIB_V11_ERROR_TEMPLATES: dict[str, tuple[str, str]] = {
    # Bytes (E510–E516)
    "E510": ("การถอดรหัสข้อความ UTF-8 จากไบต์ไม่ถูกต้อง ({reason_th})", "ตรวจสอบว่าข้อมูลไบต์เป็นการเข้ารหัส UTF-8 ที่สมบูรณ์และไม่มีไบต์ขาดตอน"),
    "E511": ("รูปแบบการเข้ารหัสไบต์ไม่ถูกต้อง ({reason_th})", "ตรวจสอบรูปแบบฐานสิบหก (hex) หรือฐานหกสิบสี่ (base64) ให้ถูกต้อง"),
    "E512": ("ชนิดหรือช่วงค่าของสมาชิกไบต์ไม่ถูกต้อง ({reason_th})", "ใช้จำนวนเต็มในช่วง 0 ถึง 255 เท่านั้น (ห้ามใช้ตรรกะ จริง/เท็จ)"),
    "E513": ("ดัชนีหรือช่วงของไบต์ออกนอกขอบเขต ({reason_th})", "ตรวจสอบความยาวด้วย ขนาด(ไบต์) ก่อนเข้าถึงหรือตัดช่วง"),
    "E514": ("ขนาดข้อมูลไบต์เกินขีดจำกัดสูงสุด ({reason_th})", "ลดขนาดข้อมูลไบต์ให้อยู่ภายใต้เพดานความปลอดภัย"),
    "E515": ("ไม่สามารถแก้ไขข้อมูลไบต์ที่เปลี่ยนแปลงค่าไม่ได้ ({reason_th})", "สร้างไบต์ชุดใหม่หรือใช้ ตัวสร้างไบต์ แทน"),
    "E516": ("ตัวสร้างไบต์ถูกปิดผนึกใช้งานไปแล้ว ({reason_th})", "สร้าง ตัวสร้างไบต์ ใหม่ก่อนเขียนข้อมูลเพิ่ม"),
    # Resource (E530–E541)
    "E530": ("ไม่สามารถใช้งานทรัพยากรที่ปิดไปแล้ว ({reason_th})", "เปิดทรัพยากรใหม่หรือย้ายการทำงานเข้าในขอบเขต ใช้ทรัพยากร(...)"),
    "E531": ("ทรัพยากรถูกปิดไปแล้ว ({reason_th})", "หลีกเลี่ยงการปิดทรัพยากรซ้ำในโหมดเข้มงวด"),
    "E532": ("ทรัพยากรอยู่ในสถานะเสียหาย (POISONED) ({reason_th})", "ปิดทรัพยากรและเปิดการเชื่อมต่อหรือไฟล์ใหม่"),
    "E533": ("ทรัพยากรกำลังถูกใช้งานอยู่ (IN_USE) ({reason_th})", "รอให้การทำงานเดิมเสร็จสิ้นก่อนปิดหรือใช้งานซ้ำ"),
    "E534": ("ทรัพยากรหลุดออกนอกขอบเขตการใช้งานอย่างปลอดภัย ({reason_th})", "ห้ามส่งคืนหรือเก็บอ้างอิงทรัพยากรออกนอกบล็อก ใช้ทรัพยากร(...)"),
    "E535": ("พื้นที่จัดเก็บข้อมูลเต็ม (ENOSPC) ({reason_th})", "เพิ่มพื้นที่ว่างบนดิสก์หรือลดขนาดไฟล์ที่เขียน"),
    "E536": ("ทรัพยากรไฟล์หรือระบบถูกล็อกชั่วคราว ({reason_th})", "ลองใหม่อีกครั้งหลังจากกระบวนการอื่นปล่อยล็อก"),
    "E537": ("ไม่มีสิทธิ์เข้าถึงทรัพยากร ({reason_th})", "ตรวจสอบสิทธิ์การอ่าน/เขียนไฟล์หรือการตั้งค่า OS"),
    "E538": ("หมดเวลารอทรัพยากร ({reason_th})", "ตรวจสอบการล็อกหรือเพิ่มค่าเวลาหมดอายุ"),
    "E539": ("ไม่พบทรัพยากรหรือไฟล์เป้าหมาย ({reason_th})", "ตรวจสอบเส้นทางไฟล์หรือชื่อทรัพยากร"),
    "E540": ("เกิดข้อผิดพลาด I/O ระดับระบบ ({reason_th})", "ตรวจสอบสถานะดิสก์ เครือข่าย หรือระบบไฟล์"),
    "E541": ("ตัวชี้ไฟล์หรือ handle ในระบบเต็มชั่วคราว (EMFILE/ENFILE) ({reason_th})", "ปิดทรัพยากรที่ไม่ได้ใช้และลองใหม่อีกครั้ง"),
    # Database / SQLite (E550–E562)
    "E550": ("ข้อผิดพลาดในการเชื่อมต่อหรือเปิดฐานข้อมูล ({reason_th})", "ตรวจสอบเส้นทางไฟล์ฐานข้อมูลและพารามิเตอร์การเปิด"),
    "E551": ("ฐานข้อมูลไม่ว่างหรือถูกล็อกชั่วคราว (SQLITE_BUSY/LOCKED) ({reason_th})", "รอสักครู่แล้วลองใหม่ หรือใช้โหมด WAL/TRUNCATE ที่เหมาะสม"),
    "E552": ("คำสั่ง SQL ไม่ถูกต้องหรือถูกปฏิเสธ ({reason_th})", "ตรวจสอบไวยากรณ์ SQL และใช้พารามิเตอร์ ? หรือ :name เสมอ"),
    "E553": ("ละเมิดข้อกำหนดความถูกต้องของข้อมูล (Constraint/FK) ({reason_th})", "ตรวจสอบค่าซ้ำ NOT NULL CHECK และ Foreign Key"),
    "E554": ("การเปลี่ยนแปลงฐานข้อมูลถูกยกเลิกชั่วคราว (Transaction Retry) ({reason_th})", "เริ่มทรานแซกชันใหม่และลองดำเนินการอีกครั้ง"),
    "E555": ("ฐานข้อมูลถูกจำกัดสิทธิ์โดย Authorizer หรือโหมดอ่านอย่างเดียว ({reason_th})", "ใช้เฉพาะคำสั่งที่ได้รับอนุญาต (ห้าม ATTACH/load_extension/multi-statement)"),
    "E556": ("ค่าพารามิเตอร์หรือผลลัพธ์ SQLite ไม่รองรับ ({reason_th})", "ตรวจสอบช่วง int64, ห้าม NaN/Inf/NUL, และแยก ตรรกะ ออกจาก ตัวเลข"),
    "E557": ("เกินขีดจำกัดความปลอดภัยของ SQLite ({reason_th})", "ลดความยาว SQL ความลึกนิพจน์ หรือขนาด BLOB"),
    "E558": ("โครงสร้างตารางหรือชื่อคอลัมน์ผลลัพธ์ผิดพลาด ({reason_th})", "ตรวจสอบชื่อคอลัมน์ซ้ำใน SELECT โดยตั้งชื่อแฝงด้วย AS"),
    "E559": ("ไฟล์ฐานข้อมูลเสียหายหรืออ่านไม่ได้ ({reason_th})", "ตรวจสอบความสมบูรณ์ด้วย ตรวจความสมบูรณ์() หรือกู้คืนจากไฟล์สำรอง"),
    "E560": ("คำสั่ง SQLite ถูกขัดจังหวะหรือหมดเวลา ({reason_th})", "ลดความซับซ้อนของคำสั่งหรือลองใหม่อีกครั้ง"),
    "E561": ("รุ่นคีย์เรียงลำดับภาษาไทย (collation_ver) ไม่ตรงกัน ({reason_th})", "สร้างคีย์ str_th_key ใหม่ด้วยรุ่นปัจจุบัน"),
    "E562": ("โหมดจัดการบันทึกฐานข้อมูลไม่รองรับสภาพแวดล้อมนี้ ({reason_th})", "สลับเป็นโหมด TRUNCATE สำหรับ OneDrive/SMB หรือใช้ :memory: บนเว็บ"),
    # Web / HTTP (E570–E581)
    "E570": ("รูปแบบ URL หรือส่วนหัว HTTP ไม่ถูกต้อง ({reason_th})", "ตรวจสอบ URL ให้เป็น http/https และไม่มีอักขระควบคุม CR/LF/NUL/@/%25"),
    "E571": ("ไม่สามารถแปลงชื่อโดเมน (DNS) หรือพบ IP ต้องห้าม ({reason_th})", "ตรวจสอบชื่อโฮสต์และหลีกเลี่ยง IP ภายใน/non-global"),
    "E572": ("การเชื่อมต่อถูกบล็อกตามนโยบายความปลอดภัย SSRF ({reason_th})", "ใช้เฉพาะ Public Global IP หรือระบุโฮสต์ใน --allow-net=<allowlist>"),
    "E573": ("ข้อผิดพลาดในการตรวจสอบ TLS/ใบรับรอง ({reason_th})", "ตรวจสอบใบรับรองเซิร์ฟเวอร์ เวลาในเครื่อง หรือ SSL_CERT_FILE"),
    "E574": ("หมดเวลาในการเชื่อมต่อหรือรับส่งข้อมูล HTTP ({reason_th})", "ตรวจสอบการเชื่อมต่อเครือข่ายหรือลองใหม่อีกครั้ง"),
    "E575": ("การเชื่อมต่อ HTTP ขาดตอนชั่วคราว ({reason_th})", "ลองส่งคำขอใหม่อีกครั้ง"),
    "E576": ("โครงสร้างข้อความ HTTP/1.1 ไม่เป็นไปตามมาตรฐาน RFC 9112 ({reason_th})", "ตรวจสอบความขัดแย้งระหว่าง Transfer-Encoding/Content-Length หรือ CRLF"),
    "E577": ("ขนาดข้อมูล HTTP หรืออัตราขยายการบีบอัดเกินขีดจำกัด ({reason_th})", "ลดขนาดเนื้อหาหรือปฏิเสธไฟล์บีบอัดที่ผิดปกติ"),
    "E578": ("เซิร์ฟเวอร์ปลายทางตอบกลับด้วยสถานะข้อผิดพลาด 4xx ({reason_th})", "ตรวจสอบคำขอ พารามิเตอร์ และการยืนยันตัวตน"),
    "E579": ("เซิร์ฟเวอร์ปลายทางตอบกลับด้วยสถานะข้อผิดพลาด 5xx ({reason_th})", "ลองส่งคำขอใหม่อีกครั้งภายหลัง"),
    "E580": ("ไม่สามารถเปิดพอร์ตเซิร์ฟเวอร์ HTTP ได้ ({reason_th})", "ตรวจสอบว่าพอร์ตไม่ถูกใช้งาน (10048) และมีสิทธิ์เปิดพอร์ต (10013)"),
    "E581": ("ไม่ได้รับอนุญาตให้ใช้เครือข่าย (ขาดแฟล็ก --allow-net) ({reason_th})", "เพิ่มแฟล็ก --allow-net หรือ --allow-net=<host:port> เมื่อรัน thc run"),
    # Cross-Domain / Platform (E590–E591)
    "E590": ("สภาพแวดล้อมนี้ไม่รองรับการทำงานที่ร้องขอ (EOPNOTSUPP) ({reason_th})", "ฟังก์ชันเครือข่าย HTTP ไม่รองรับบน Pyodide/เบราว์เซอร์"),
    "E591": ("ข้อผิดพลาดข้ามโดเมนที่ยังไม่ได้จัดหมวด ({reason_th})", "ตรวจสอบสาเหตุต้นทางในฟิลด์ upstream และ cause"),
}

STDLIB_V11_META: dict[str, dict[str, Any]] = {
    "E510": {"category": "bytes", "retryable": False, "applicability": "Unspecified"},
    "E511": {"category": "bytes", "retryable": False, "applicability": "Unspecified"},
    "E512": {"category": "bytes", "retryable": False, "applicability": "Unspecified"},
    "E513": {"category": "bytes", "retryable": False, "applicability": "Unspecified"},
    "E514": {"category": "bytes", "retryable": False, "applicability": "Unspecified"},
    "E515": {"category": "bytes", "retryable": False, "applicability": "Unspecified"},
    "E516": {"category": "bytes", "retryable": False, "applicability": "Unspecified"},
    "E530": {"category": "resource", "retryable": False, "applicability": "Unspecified"},
    "E531": {"category": "resource", "retryable": False, "applicability": "Unspecified"},
    "E532": {"category": "resource", "retryable": False, "applicability": "Unspecified"},
    "E533": {"category": "resource", "retryable": False, "applicability": "Unspecified"},
    "E534": {"category": "resource", "retryable": False, "applicability": "Unspecified"},
    "E535": {"category": "resource", "retryable": False, "applicability": "Unspecified"},
    "E536": {"category": "resource", "retryable": True, "applicability": "Unspecified"},
    "E537": {"category": "resource", "retryable": False, "applicability": "Unspecified"},
    "E538": {"category": "resource", "retryable": True, "applicability": "Unspecified"},
    "E539": {"category": "resource", "retryable": False, "applicability": "Unspecified"},
    "E540": {"category": "resource", "retryable": False, "applicability": "Unspecified"},
    "E541": {"category": "resource", "retryable": True, "applicability": "Unspecified"},
    "E550": {"category": "database", "retryable": False, "applicability": "Unspecified"},
    "E551": {"category": "database", "retryable": True, "applicability": "Unspecified"},
    "E552": {"category": "database", "retryable": False, "applicability": "Unspecified"},
    "E553": {"category": "database", "retryable": False, "applicability": "Unspecified"},
    "E554": {"category": "database", "retryable": True, "applicability": "Unspecified"},
    "E555": {"category": "database", "retryable": False, "applicability": "Unspecified"},
    "E556": {"category": "database", "retryable": False, "applicability": "Unspecified"},
    "E557": {"category": "database", "retryable": False, "applicability": "Unspecified"},
    "E558": {"category": "database", "retryable": False, "applicability": "Unspecified"},
    "E559": {"category": "database", "retryable": False, "applicability": "Unspecified"},
    "E560": {"category": "database", "retryable": True, "applicability": "Unspecified"},
    "E561": {"category": "database", "retryable": False, "applicability": "Unspecified"},
    "E562": {"category": "database", "retryable": False, "applicability": "Unspecified"},
    "E570": {"category": "web", "retryable": False, "applicability": "MaybeIncorrect"},
    "E571": {"category": "web", "retryable": False, "applicability": "Unspecified"},
    "E572": {"category": "web", "retryable": False, "applicability": "Unspecified"},
    "E573": {"category": "web", "retryable": False, "applicability": "Unspecified"},
    "E574": {"category": "web", "retryable": True, "applicability": "Unspecified"},
    "E575": {"category": "web", "retryable": True, "applicability": "Unspecified"},
    "E576": {"category": "web", "retryable": False, "applicability": "Unspecified"},
    "E577": {"category": "web", "retryable": False, "applicability": "Unspecified"},
    "E578": {"category": "web", "retryable": False, "applicability": "Unspecified"},
    "E579": {"category": "web", "retryable": True, "applicability": "Unspecified"},
    "E580": {"category": "web", "retryable": False, "applicability": "Unspecified"},
    "E581": {"category": "web", "retryable": False, "applicability": "MaybeIncorrect"},
    "E590": {"category": "platform", "retryable": False, "applicability": "Unspecified"},
    "E591": {"category": "platform", "retryable": False, "applicability": "Unspecified"},
}

RESERVED_V11_BUFFER_CODES: frozenset[str] = frozenset({"E508", "E509"})

# v1.2.0 Tooling, Module/Lockfile, Unicode 17 Security, Formatter, Test, Migrate & Doctest range
# Completely disjoint from E508–E599 (stdlib v1.1+)
RESERVED_V12_ERROR_RANGE: tuple[int, int] = (600, 699)

V12_ERROR_TEMPLATES: dict[str, tuple[str, str]] = {
    # Modules & Lockfile (E601–E608; reserved E609–E619)
    "E601": ("รูปแบบไฟล์โครงสร้างโปรเจกต์ thaicode.toml ไม่ถูกต้อง ({reason_th})", "ตรวจสอบไวยากรณ์ TOML 1.0 และคีย์มาตรฐานใน thaicode.toml"),
    "E602": ("ข้อมูลไฟล์ล็อก thaicode.lock ไม่ตรงกับไฟล์จริง ({reason_th})", "ตรวจสอบความสมบูรณ์ของไฟล์ (BOM/CRLF/SHA-256) หรือสร้าง thaicode.lock ใหม่"),
    "E603": ("พบโมดูลนอกรายการล็อกในโหมด frozen ({reason_th})", "ลงทะเบียนโมดูลใน thaicode.lock ก่อนรันในโหมด frozen"),
    "E604": ("ห้ามตั้งชื่อโปรเจกต์หรือนามแฝงทับเนมสเปซ มาตรฐาน/* ({reason_th})", "เปลี่ยนชื่อ alias ใน [aliases] ไม่ให้ขึ้นต้นด้วย มาตรฐาน/"),
    "E605": ("ตรวจพบวงจรการนำเข้าเชิงสถิต (3-Color DFS) ({reason_th})", "แยกโค้ดที่ใช้ร่วมกันออกเป็นโมดูลกลางเพื่อตัดวงจรนำเข้า"),
    "E606": ("ค่าตรวจสอบรวม entries_sha256 ใน thaicode.lock ไม่ตรง ({reason_th})", "สร้าง thaicode.lock ใหม่จากคำสั่งที่เชื่อถือได้ ห้ามแก้ไขไฟล์ล็อกด้วยมือ"),
    "E607": ("ไม่พบไฟล์ล็อก thaicode.lock ในโหมด frozen ({reason_th})", "สร้างไฟล์ thaicode.lock หรือสลับโหมดการโหลดโมดูลตามที่กำหนด"),
    "E608": ("ไม่พบเนมสเปซหรือ alias ของโมดูลที่อ้างถึง ({reason_th})", "ตรวจสอบ [aliases] ใน thaicode.toml หรือใช้พาธสัมพัทธ์ ./ / ../"),
    # Unicode 17 / Homoglyph / NTFS Security (E620–E627; reserved E628–E639)
    "E620": ("พบอักขระควบคุม Cf หรือ BiDi ต้องห้าม ({reason_th})", "ลบอักขระล่องหน (ZWSP/ZWJ/BiDi/BOM) ออกจากชื่อโมดูลหรือเส้นทาง"),
    "E621": ("ลำดับสระ/วรรณยุกต์ไทยผิดกฎ WTT 2.0 CP(a,b) ({reason_th})", "จัดเรียงพยัญชนะฐาน + สระ + วรรณยุกต์ให้ถูกต้องก่อนแปลง NFC"),
    "E622": ("ตรวจพบการผสมสคริปต์ต้องห้าม (Thai-Lao หรือหลายสคริปต์ในชื่อโมดูล) ({reason_th})", "ใช้สคริปต์เดียวต่อชื่อโมดูล และหลีกเลี่ยงอักขระลาวปนไทย"),
    "E623": ("ชื่อไฟล์หรือตัวระบุชนกันเชิงภาพ (Homoglyph skeleton collision) ({reason_th})", "เปลี่ยนชื่อให้แตกต่างชัดเจนทั้งระดับอักขระและรูปลักษณ์"),
    "E624": ("ชื่อไฟล์หรือเส้นทางละเมิดกฎ Windows NTFS ({reason_th})", "หลีกเลี่ยงอักขระต้องห้าม ชื่ออุปกรณ์สงวน CON/PRN/AUX/NUL/COM/LPT รูปแบบ 8.3 และจุด/ช่องว่างท้ายชื่อ"),
    "E625": ("ตรวจพบรูปแบบสลายสระอำหรือรูปต้องห้าม NFKC ({reason_th})", "ใช้สระอำรูปเดี่ยว U+0E33 และห้ามทำ NFKC/NFKD กับซอร์สโค้ด"),
    "E626": ("เส้นทางนำเข้าพยายามออกนอกรากโปรเจกต์หรือใช้ UNC/Absolute Path ({reason_th})", "ใช้พาธสัมพัทธ์ภายในราก thaicode.toml เท่านั้น"),
    "E627": ("ความแตกต่างของรุ่น Unicode (UCD) ส่งผลต่อการตรวจชื่อ ({reason_th})", "ตรวจสอบความเข้ากันได้ของอักขระระหว่าง Python 3.14 (UCD 16) และ 3.15 (UCD 17)"),
    # Formatter — thc fmt (E640–E643; reserved E644–E649)
    "E640": ("ตัวจัดรูปแบบไม่สามารถรักษาคอมเมนต์ครบถ้วน (I1 Fail-Closed) ({reason_th})", "ยกเลิกการเขียนทับไฟล์แล้ว กรุณารายงานบั๊กพร้อมโค้ดตัวอย่าง"),
    "E641": ("ต้นไม้ไวยากรณ์หลังจัดรูปแบบไม่สมมูลกับต้นฉบับ (I3 Fail-Closed) ({reason_th})", "ยกเลิกการเขียนทับไฟล์แล้ว กรุณารายงานบั๊กพร้อมโค้ดตัวอย่าง"),
    "E642": ("ตรวจพบตัวจบบรรทัดผสมกัน (Mixed EOL) ในโหมด --eol preserve ({reason_th})", "ปรับตัวจบบรรทัดให้สม่ำเสมอ หรือใช้ --eol lf (ค่าเริ่มต้น)"),
    "E643": ("ไฟล์โค้ดยังไม่ตรงรูปแบบมาตรฐาน (thc fmt --check) ({reason_th})", "รัน thc fmt --write เพื่อจัดรูปแบบไฟล์อัตโนมัติ"),
    # Test Runner — thc test (E650–E655; reserved E656–E659)
    "E650": ("พบชื่อเทสต์ซ้ำกันหลังทำ NFC ({reason_th})", "ตั้งชื่อกรณีทดสอบแต่ละข้อให้ไม่ซ้ำกันภายในไฟล์เดียวกัน"),
    "E651": ("ไม่พบกรณีทดสอบที่ถูกเลือกให้รัน (selected_tests == 0) ({reason_th})", "ตรวจสอบตัวกรองหรือเพิ่มกรณีทดสอบ (หรือระบุ --allow-empty หากตั้งใจ)"),
    "E652": ("การทดสอบล้มเหลวหรือยืนยันเงื่อนไขไม่ผ่าน ({reason_th})", "ตรวจสอบค่าจริงเทียบกับค่าที่คาดหวังในรายงานความต่าง"),
    "E653": ("พบกรณีทดสอบที่เปิดโหมด เฉพาะ: จริง (only) ค้างอยู่ ({reason_th})", "นำตัวเลือก เฉพาะ: จริง ออกก่อนส่งงานหรือรัน CI"),
    "E654": ("การทดสอบถูกยุติฉุกเฉิน (Bail out!) ({reason_th})", "ตรวจสอบสาเหตุการหยุดฉุกเฉินในรายงาน TAP/NDJSON"),
    "E655": ("การล้างโฟลเดอร์ชั่วคราวหลังทดสอบไม่สำเร็จ ({reason_th})", "ตรวจสอบว่าปิดทรัพยากร/ไฟล์ทั้งหมดภายในเทสต์แล้ว"),
    # Deprecation & Migration — thc check --migrate (E660–E665; reserved E666–E679)
    "E660": ("พบการย้ายโค้ดที่ค้างอยู่ (--check/--dry-run/--diff) ({reason_th})", "รัน thc check --migrate --apply เพื่อนำแพตช์ที่ปลอดภัยไปใช้"),
    "E661": ("แพตช์ย้ายโค้ดแตะช่วงคอมเมนต์หรือทริเวีย (touches_trivia) ({reason_th})", "ตรวจสอบด้วยตนเองก่อนยืนยันการแก้ไข (ลดระดับเป็น MaybeIncorrect)"),
    "E662": ("ตัวแปลงโค้ดตรวจพบวงจรวนซ้ำหรือไม่ลู่เข้า จึงย้อนกลับทั้งไฟล์แล้ว ({reason_th})", "ตรวจสอบกฎ migration ที่ขัดกันและรายงานพร้อมตัวอย่าง"),
    "E663": ("พบการใช้งานรายการที่ถูกประกาศเลิกใช้ (Deprecation) ({reason_th})", "ปรับปรุงโค้ดตามคำแนะนำหรือใช้ thc check --migrate"),
    "E664": ("แฮชไฟล์หรือข้อความที่คาดหวังเปลี่ยนไประหว่างย้ายโค้ด (Optimistic Lock) ({reason_th})", "บันทึกไฟล์ให้เรียบร้อยแล้วรัน thc check --migrate ใหม่อีกครั้ง"),
    "E665": ("โครงสร้างหรือเส้นทางแพตช์ย้ายโค้ดไม่ถูกต้อง ({reason_th})", "ตรวจสอบรุ่นต้นทาง/ปลายทางของ hop และรูปแบบ Edit Patch JSON"),
    # Doctest & Live Docs CI — thc doctest (E680–E684; reserved E685–E689)
    "E680": ("ผลลัพธ์ของตัวอย่างโค้ดในเอกสารไม่ตรงกับที่คาดหวัง ({reason_th})", "ตรวจสอบความต่างแบบ REPORT_NDIFF และปรับปรุงโค้ดหรือผลลัพธ์ในเอกสาร"),
    "E681": ("ตัวอย่าง compile_fail ผ่านเทียมหรือไม่ตรงรหัสข้อผิดพลาดที่ระบุ ({reason_th})", "ระบุรหัสข้อผิดพลาดจริงที่คาดหวังและยืนยันว่าโค้ดล้มเหลวจริง"),
    "E682": ("ตัวอย่าง should_panic ไม่เกิดข้อผิดพลาดตามที่คาดหวัง ({reason_th})", "ตรวจสอบโค้ดตัวอย่างหรือเปลี่ยนแอตทริบิวต์บล็อกให้ถูกต้อง"),
    "E683": ("สัดส่วนความครอบคลุมตัวอย่างเอกสารต่ำกว่าเกณฑ์ขั้นต่ำ ({reason_th})", "เพิ่มตัวอย่างโค้ดที่รันได้จริงในคู่มืออ้างอิงสำหรับฟังก์ชันสาธารณะที่ยังขาด"),
    "E684": ("บล็อกโค้ดในเอกสารละเมิดรูปแบบ Unicode NFC หรือแอตทริบิวต์ไม่ถูกต้อง ({reason_th})", "ใช้ป้ายภาษา thaicode คงรูปแบบ NFC และตรวจสอบแอตทริบิวต์ที่รองรับ"),
}

V12_ERROR_META: dict[str, dict[str, Any]] = {
    "E601": {"category": "modlock", "phase": "MODLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E602": {"category": "modlock", "phase": "MODLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E603": {"category": "modlock", "phase": "MODLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E604": {"category": "modlock", "phase": "MODLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E605": {"category": "modlock", "phase": "MODLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E606": {"category": "modlock", "phase": "MODLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E607": {"category": "modlock", "phase": "MODLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E608": {"category": "modlock", "phase": "MODLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E620": {"category": "unicode_sec", "phase": "UNICODE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E621": {"category": "unicode_sec", "phase": "UNICODE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E622": {"category": "unicode_sec", "phase": "UNICODE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E623": {"category": "unicode_sec", "phase": "UNICODE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E624": {"category": "unicode_sec", "phase": "UNICODE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E625": {"category": "unicode_sec", "phase": "UNICODE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E626": {"category": "unicode_sec", "phase": "UNICODE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E627": {"category": "unicode_sec", "phase": "UNICODE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E640": {"category": "fmt", "phase": "FMT", "exit_code": EXIT_INTERNAL_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E641": {"category": "fmt", "phase": "FMT", "exit_code": EXIT_INTERNAL_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E642": {"category": "fmt", "phase": "FMT", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E643": {"category": "fmt", "phase": "FMT", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "MaybeIncorrect"},
    "E650": {"category": "test", "phase": "TEST", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E651": {"category": "test", "phase": "TEST", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E652": {"category": "test", "phase": "TEST", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E653": {"category": "test", "phase": "TEST", "exit_code": EXIT_PANIC, "retryable": False, "applicability": "Unspecified"},
    "E654": {"category": "test", "phase": "TEST", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E655": {"category": "test", "phase": "TEST", "exit_code": EXIT_OS_ERROR, "retryable": True, "applicability": "Unspecified"},
    "E660": {"category": "migrate", "phase": "MIGRATE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "MaybeIncorrect"},
    "E661": {"category": "migrate", "phase": "MIGRATE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "MaybeIncorrect"},
    "E662": {"category": "migrate", "phase": "MIGRATE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E663": {"category": "migrate", "phase": "MIGRATE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "MaybeIncorrect"},
    "E664": {"category": "migrate", "phase": "MIGRATE", "exit_code": EXIT_CODE_ERROR, "retryable": True, "applicability": "Unspecified"},
    "E665": {"category": "migrate", "phase": "MIGRATE", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E680": {"category": "doctest", "phase": "DOCTEST", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E681": {"category": "doctest", "phase": "DOCTEST", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E682": {"category": "doctest", "phase": "DOCTEST", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E683": {"category": "doctest", "phase": "DOCTEST", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E684": {"category": "doctest", "phase": "DOCTEST", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
}

RESERVED_V21_ERROR_RANGE: tuple[int, int] = (800, 899)

V21_ERROR_TEMPLATES: dict[str, tuple[str, str]] = {
    # Lightweight Package Registry & thaicode.lock v1.0 Fail-Closed (E800–E809; reserved E810–E819)
    "E800": ("โครงสร้างหรือรุ่นของ thaicode.lock v1.0 ไม่ถูกต้อง ({reason_th})", "ตรวจสอบฟิลด์บังคับ lock-version = \"1.0\", [registry], และ [[package]] ใน thaicode.lock"),
    "E801": ("ละเมิดโหมด --frozen/--locked ของ thaicode.lock ({reason_th})", "อัปเดตและล็อกไฟล์ thaicode.lock ด้วย thc pkg lock ก่อนรันใน CI"),
    "E802": ("ชื่อแพ็กเกจละเมิดกฎ Unicode NFC / UTS #39 หรือพบอักขระสับสน ({reason_th})", "ใช้ชื่อแพ็กเกจ @namespace/name แบบ NFC สคริปต์เดียว ปราศจาก BiDi/Cf หรือการปลอมสับสน"),
    "E803": ("เมทาดาต้า TUF-lite ไม่ผ่านเกณฑ์ป้องกัน Rollback/Freeze/Mix-and-Match ({reason_th})", "ตรวจสอบ meta-version, expires-at และ snapshot-sha256 จากแหล่งที่ลงนามถูกต้อง"),
    "E804": ("แหล่งที่มาแพ็กเกจไม่ปลอดภัย (Git ไม่ใช่ 40-char SHA หรือ fingerprint เปลี่ยน) ({reason_th})", "ตรึง commit-id เป็นแฮช SHA 40 ตัวอักษรเต็ม และตรวจสอบก่อนใช้ --allow-fork-replace"),
    "E805": ("การดาวน์โหลดแพ็กเกจละเมิดโหมด --offline, HTTPS หรือขนาดเกิน size ที่ลงนาม ({reason_th})", "ตรวจสอบนโยบายเครือข่าย HTTPS หรือใช้แคชออฟไลน์ที่ยืนยันแฮชแล้ว"),
    "E806": ("ลายเซ็น Minisign ED (prehashed) หรือ archive-sha256 หรือ trusted-comment ไม่ผ่าน ({reason_th})", "ปฏิเสธอาร์ไคฟ์ทันทีและตรวจลายเซ็นด้วย Root Public Key แบบ out-of-band"),
    "E807": ("ตรวจพบรายการต้องห้ามระหว่างคลายอาร์ไคฟ์แบบ Fail-Closed (Symlink/Hardlink/Traversal/ชนชื่อ) ({reason_th})", "ปฏิเสธแพ็กเกจและรายงานปัญหาความปลอดภัยของอาร์ไคฟ์ต้นทาง"),
    "E808": ("ค่า tree-sha256 หลังคลายอาร์ไคฟ์ไม่ตรงหรือการย้ายเข้า Local CAS แบบอะตอมล้มเหลว ({reason_th})", "ปฏิเสธการติดตั้งและตรวจความสมบูรณ์ของไฟล์ทั้งหมดด้วย thc pkg verify"),
    "E809": ("ปฏิเสธแพ็กเกจที่พยายามรันสคริปต์หลังติดตั้ง (build-policy != \"none\") ({reason_th})", "แพ็กเกจ ThaiCode v2.1 บังคับ build-policy = \"none\" โดยห้ามรันสคริปต์อัตโนมัติ"),
    # Bilingual Bridge, Canonical AST IR & SARIF 2.1.0 (E820–E822; reserved E823–E839)
    "E820": ("รูปแบบผลลัพธ์ --format ไม่รองรับหรือเกินเพดานความปลอดภัย SARIF 2.1.0 ({reason_th})", "ใช้รูปแบบ json หรือ sarif และคุมขนาดผลลัพธ์ไม่เกิน 10 MB / 25,000 รายการ"),
    "E821": ("ตรวจพบความคลาดเคลื่อนของขอบเขต Extended Grapheme Cluster ระหว่างคำนวณ Inlay Hint ({reason_th})", "หยุดและรายงานบั๊กพร้อมซอร์สโค้ดที่มีสระ/วรรณยุกต์ไทยหรืออีโมจินอก BMP"),
    "E822": ("เอกสารเปลี่ยนรุ่นระหว่างประมวลผล Inlay Hint หรือ Canonical AST ({reason_th})", "ส่งคำขอใหม่ด้วยรุ่นเอกสารล่าสุด (LSP ContentModified)"),
    # Agent / MCP Enforcement Hardening (E840–E843; reserved E844–E859)
    "E840": ("แฮช SHA-256 ของนิยามเครื่องมือ MCP ไม่ตรงกับค่าที่ปักหมุด (Tool Pinning Mismatch) ({reason_th})", "หยุดการเชื่อมต่อทันทีเพื่อป้องกันการสับเปลี่ยนสคีมาเครื่องมือ (Tool Rug-Pull)"),
    "E841": ("พารามิเตอร์คำขอ MCP ละเมิด JSON Schema 2020-12 (additionalProperties: false) ({reason_th})", "ส่งเฉพาะฟิลด์ที่กำหนดไว้ใน inputSchema ของเครื่องมือเท่านั้น"),
    "E842": ("Opaque Handle ของเซสชัน DAP Read-Only ไม่ถูกต้องหรือหมดอายุ ({reason_th})", "สร้างเซสชันตรวจค่าแบบอ่านอย่างเดียวใหม่ผ่าน Opaque Handle UUIDv4"),
    "E843": ("เซสชันเอเจนต์เกินเพดานงบประมาณอะตอม (Lyapunov Budget Cap) ({reason_th})", "ลดจำนวนคำสั่ง/เชื้อเพลิง/ขนาดข้อมูล หรือเปิดเซสชันใหม่ภายใต้ขอบเขตที่อนุมัติ"),
    # Audited Crypto & WIT Contract Foundation (E860–E862; reserved E863–E879; v2.2 reserved E880–E899)
    "E860": ("สัญญา WIT ไม่ตรงรุ่น lockstep หรือไม่ผ่านการตรวจสคีมา ({reason_th})", "ตรวจสอบรุ่น thaicode-plugin.wit / thaicode-crypto.wit ให้ตรงรุ่นเอนจิน"),
    "E861": ("โครงสร้างซองเข้ารหัส (Sealed Envelope) ไม่ถูกต้องหรือ AAD เกินขนาดสูงสุด ({reason_th})", "ใช้ซองปิดผนึกมาตรฐานโดยไม่ระบุ nonce ดิบเองและคุมขนาด AAD ตามสัญญา"),
    "E862": ("การตรวจลายเซ็นแบบเข้มงวด (verify_strict) ไม่ผ่าน ({reason_th})", "ปฏิเสธลายเซ็นที่ไม่สมบูรณ์หรือมีคุณสมบัติ malleable และตรวจแหล่งที่มา"),
}

V21_ERROR_META: dict[str, dict[str, Any]] = {
    "E800": {"category": "pkg_lock", "phase": "PKGLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E801": {"category": "pkg_lock", "phase": "PKGLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E802": {"category": "pkg_lock", "phase": "PKGLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E803": {"category": "pkg_lock", "phase": "PKGLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E804": {"category": "pkg_lock", "phase": "PKGLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E805": {"category": "pkg_lock", "phase": "PKGLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": True, "applicability": "Unspecified"},
    "E806": {"category": "pkg_lock", "phase": "PKGLOCK", "exit_code": EXIT_INTERNAL_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E807": {"category": "pkg_lock", "phase": "PKGLOCK", "exit_code": EXIT_INTERNAL_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E808": {"category": "pkg_lock", "phase": "PKGLOCK", "exit_code": EXIT_INTERNAL_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E809": {"category": "pkg_lock", "phase": "PKGLOCK", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E820": {"category": "bilingual_ir", "phase": "BILINGUAL", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E821": {"category": "bilingual_ir", "phase": "BILINGUAL", "exit_code": EXIT_INTERNAL_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E822": {"category": "bilingual_ir", "phase": "BILINGUAL", "exit_code": EXIT_CODE_ERROR, "retryable": True, "applicability": "Unspecified"},
    "E840": {"category": "agent_mcp", "phase": "AGENTMCP", "exit_code": EXIT_INTERNAL_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E841": {"category": "agent_mcp", "phase": "AGENTMCP", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E842": {"category": "agent_mcp", "phase": "AGENTMCP", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E843": {"category": "agent_mcp", "phase": "AGENTMCP", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E860": {"category": "crypto_wit", "phase": "CRYPTOWIT", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E861": {"category": "crypto_wit", "phase": "CRYPTOWIT", "exit_code": EXIT_CODE_ERROR, "retryable": False, "applicability": "Unspecified"},
    "E862": {"category": "crypto_wit", "phase": "CRYPTOWIT", "exit_code": EXIT_INTERNAL_ERROR, "retryable": False, "applicability": "Unspecified"},
}

_HOST_HOME_PATH_RE: re.Pattern[str] = re.compile(
    r"(?i)(?:[A-Z]:[\\/]+Users[\\/]+[^\\/\s\"']+|/(?:Users|home)/[^/\s\"']+)"
)


def redact_host_path(text: str) -> str:
    """Mask user-home absolute directory prefixes in OS/internal error details."""
    return _HOST_HOME_PATH_RE.sub("<home>", text)

_KEYWORD_TOKEN_TYPES: frozenset[TokenType] = frozenset(
    {
        TokenType.LET,
        TokenType.IF,
        TokenType.ELIF,
        TokenType.ELSE,
        TokenType.WHILE,
        TokenType.FOR,
        TokenType.TO,
        TokenType.BREAK,
        TokenType.CONTINUE,
        TokenType.FUNC,
        TokenType.RETURN,
        TokenType.END,
        TokenType.AND,
        TokenType.OR,
        TokenType.NOT,
        TokenType.TRUE,
        TokenType.FALSE,
        TokenType.NIL,
        TokenType.IMPORT,
        TokenType.FROM,
        TokenType.AS,
    }
)


def token_found_label(token: Token) -> str:
    """Return a concise machine-readable ``found`` token label for JSON diagnostics."""
    tt = token.type
    if tt is TokenType.EOF:
        return "EOF"
    if tt is TokenType.NEWLINE:
        return "NEWLINE"
    return token.lexeme


def describe_token_th(token: Token) -> str:
    """Return a concise Thai description of ``token`` for parse diagnostics."""
    tt = token.type
    if tt is TokenType.EOF:
        return "จุดสิ้นสุดไฟล์"
    if tt is TokenType.NEWLINE:
        return "จุดจบบรรทัด"
    if tt is TokenType.IDENT:
        return f'ชื่อ "{token.lexeme}"'
    if tt is TokenType.NUMBER:
        return f'ตัวเลข "{token.lexeme}"'
    if tt is TokenType.STRING:
        return f"ข้อความ {token.lexeme}"
    if tt in _KEYWORD_TOKEN_TYPES:
        return f'คำว่า "{token.lexeme}"'
    return f'เครื่องหมาย "{token.lexeme}"'


def suggest_keyword(
    lexeme: str,
    candidates: Iterable[str],
    cutoff: float = 0.6,
) -> str | None:
    """Find the closest Thai keyword to ``lexeme`` using ``difflib``."""
    matches = difflib.get_close_matches(lexeme, list(candidates), n=1, cutoff=cutoff)
    return matches[0] if matches else None


def format_codepoint_hex(ch: str) -> str:
    """Format a single character's Unicode code point as ``U+XXXX``."""
    return f"U+{ord(ch):04X}"


def describe_char_label(ch: str) -> str:
    """Return a safe, human-readable label for a rejected character."""
    cat = unicodedata.category(ch)
    if cat in {"Cf", "Cc", "Zl", "Zp", "Zs"} or ch in _BIDI_RENDER_STRIP:
        return unicodedata.name(ch, repr(ch))
    return repr(ch)


def _split_source_lines(source: str) -> list[str]:
    """Split source strictly on ``\\r\\n``, ``\\n``, or ``\\r`` (matching Spec 2.1).

    Avoids ``str.splitlines()`` because Python splits on ``U+2028`` / ``U+2029``
    and other Unicode separators that ThaiCode rejects as ``E101``.
    """
    if source.startswith("\ufeff"):
        source = source[1:]
    lines: list[str] = []
    start = 0
    i = 0
    n = len(source)
    while i < n:
        ch = source[i]
        if ch == "\r":
            lines.append(source[start:i])
            if i + 1 < n and source[i + 1] == "\n":
                i += 2
            else:
                i += 1
            start = i
        elif ch == "\n":
            lines.append(source[start:i])
            i += 1
            start = i
        else:
            i += 1
    lines.append(source[start:])
    return lines


def _sanitize_line_for_display(line: str, tab_width: int = DEFAULT_TAB_WIDTH) -> str:
    """Prepare a source line for terminal display while preserving visual columns.

    Strips Bidi controls and C0/ESC/DEL/C1 terminal control bytes (all width 0
    in ``text_width``) to prevent ANSI/VT terminal injection while keeping
    caret alignment exact.
    """
    cleaned_chars: list[str] = []
    for ch in line:
        cp = ord(ch)
        if ch in _BIDI_RENDER_STRIP:
            # Bidi controls have display width 0; strip from snippet to prevent spoofing.
            continue
        if ch != "\t" and (cp < 0x20 or cp == 0x7F or (0x80 <= cp <= 0x9F)):
            # C0/ESC/DEL/C1 control chars have display width 0; strip to block VT injection.
            continue
        if 0xD800 <= cp <= 0xDFFF:
            # Lone UTF-16 surrogates cannot be UTF-8 encoded; replace with U+FFFD (width 1).
            cleaned_chars.append("\ufffd")
        elif ch in {"\u2028", "\u2029"}:
            # Line/Paragraph separators have display width 1; show a visible space.
            cleaned_chars.append(" ")
        else:
            cleaned_chars.append(ch)
    return expand_tabs_visual("".join(cleaned_chars), tab_width=tab_width)


def _render_span_block(
    lines: list[str],
    span: SourceSpan,
    gutter_width: int,
    label: str | None = None,
    tab_width: int = DEFAULT_TAB_WIDTH,
    use_color: bool = False,
) -> list[str]:
    """Render one source line and its visually aligned caret (``^``) underline."""
    out: list[str] = []
    if 1 <= span.line <= len(lines):
        raw_line = lines[span.line - 1]
    else:
        raw_line = ""

    display_line = _sanitize_line_for_display(raw_line, tab_width=tab_width)
    line_num_str = str(span.line).rjust(gutter_width)
    blank_gutter = " " * gutter_width

    caret_offset = max(0, span.display_col - 1)
    caret_len = max(1, span.display_end_col - span.display_col)
    carets = "^" * caret_len
    if use_color:
        carets = f"{_ANSI_BOLD_RED}{carets}{_ANSI_RESET}"
    caret_str = (" " * caret_offset) + carets
    if label:
        caret_str = f"{caret_str} {label}"

    out.append(f"  {line_num_str} | {display_line}")
    out.append(f"  {blank_gutter} | {caret_str}")
    return out


class LangError(Exception):
    """Base exception for all user-facing ThaiCode errors (Exception Firewall).

    Never expose raw Python tracebacks to end users; use ``format_for_user()``
    for user output and ``internal_ctx`` for ``--debug-internal`` developer logs.
    """

    def __init__(
        self,
        *,
        code: str,
        phase: str,
        message: str,
        hint: str,
        span: SourceSpan,
        exit_code: int = EXIT_SYNTAX_ERROR,
        secondary_span: SourceSpan | None = None,
        secondary_label: str | None = None,
        secondary_source_text: str | None = None,
        secondary_filename: str | None = None,
        internal_ctx: dict[str, Any] | None = None,
        source_text: str | None = None,
        source_filename: str | None = None,
        found: str | None = None,
        expected: Sequence[str] | None = None,
        applicability: str = "Unspecified",
        replacement: str | None = None,
        doc_ref: str | None = None,
        reason_key: str | None = None,
        category: str | None = None,
        retryable: bool = False,
        upstream: Mapping[str, Any] | None = None,
        cause: Mapping[str, Any] | None = None,
        secondary_spans: Sequence[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(f"[{phase} {code}] {message}")
        self.code: str = code
        self.phase: str = phase
        self.message: str = message
        self.hint: str = hint
        self.span: SourceSpan = span
        self.exit_code: int = exit_code
        self.secondary_span: SourceSpan | None = secondary_span
        self.secondary_label: str | None = secondary_label
        self.secondary_source_text: str | None = secondary_source_text
        self.secondary_filename: str | None = secondary_filename
        self.internal_ctx: dict[str, Any] = dict(internal_ctx) if internal_ctx else {}
        self.source_text: str | None = source_text
        self.source_filename: str | None = source_filename
        self.found: str | None = found
        self.expected: tuple[str, ...] = tuple(normalize_expected(expected))
        self.applicability: str = normalize_applicability(applicability)
        self.replacement: str | None = replacement
        self.doc_ref: str | None = (
            doc_ref if doc_ref is not None else default_doc_ref_for_code(code)
        )
        self.reason_key: str | None = reason_key
        self.category: str | None = category
        self.retryable: bool = bool(retryable)
        self.upstream: dict[str, Any] | None = dict(upstream) if upstream is not None else None
        self.cause: dict[str, Any] | None = sanitize_cause(cause)
        self.secondary_spans: tuple[dict[str, Any], ...] = (
            tuple(secondary_spans[:MAX_SECONDARY_SPANS]) if secondary_spans else ()
        )

    def attach_source(self, source_text: str, source_filename: str) -> None:
        """Record the originating module source/filename if not already attached."""
        if self.source_text is None:
            self.source_text = source_text
            self.source_filename = source_filename

    def to_cli_diagnostic(
        self,
        fallback_source: str,
        *,
        fallback_filename: str = "<input>",
    ) -> dict[str, Any]:
        """Serialize this ``LangError`` to a CLI Contract v1.0 + v1.0.2 Additive JSON dict."""
        effective_source = self.source_text if self.source_text is not None else fallback_source
        effective_filename = (
            self.source_filename if self.source_filename is not None else fallback_filename
        )
        stage = _PHASE_TO_STAGE.get(self.phase, self.phase.lower())
        sec_span_obj: dict[str, Any] | None = None
        if self.secondary_span is not None:
            sec_source = (
                self.secondary_source_text
                if self.secondary_source_text is not None
                else effective_source
            )
            sec_file = (
                self.secondary_filename
                if self.secondary_filename is not None
                else effective_filename
            )
            sec_span_obj = {
                **compute_span_json(sec_source, self.secondary_span),
                "file": sec_file,
                "label": self.secondary_label or "",
            }
        sec_spans_list: list[dict[str, Any]] = []
        if self.secondary_spans:
            sec_spans_list = list(self.secondary_spans[:MAX_SECONDARY_SPANS])
        elif sec_span_obj is not None:
            sec_spans_list = [sec_span_obj]
        return {
            "code": self.code,
            "severity": "error",
            "stage": stage,
            "message": self.message,
            "file": effective_filename,
            "span": compute_span_json(effective_source, self.span),
            "hint": self.hint,
            "found": self.found,
            "expected": list(self.expected[:MAX_EXPECTED_ITEMS]),
            "applicability": self.applicability,
            "replacement": self.replacement,
            "doc_ref": self.doc_ref,
            "secondary_span": sec_span_obj,
            "secondary_spans": sec_spans_list,
            "reason_key": self.reason_key,
            "category": self.category,
            "retryable": self.retryable,
            "upstream": self.upstream,
            "cause": self.cause,
        }

    def format_for_user(
        self,
        source: str,
        filename: str = "<input>",
        tab_width: int = DEFAULT_TAB_WIDTH,
        *,
        use_color: bool = False,
    ) -> str:
        """Render a human-friendly Thai diagnostic message with visual caret alignment."""
        effective_source = self.source_text if self.source_text is not None else source
        effective_filename = (
            self.source_filename if self.source_filename is not None else filename
        )
        lines = _split_source_lines(effective_source)
        max_line_num = self.span.line
        if self.secondary_span is not None:
            max_line_num = max(max_line_num, self.secondary_span.line)
        gutter_width = max(1, len(str(max_line_num)))

        header_prefix = (
            f"{_ANSI_BOLD_RED}ข้อผิดพลาด [{self.phase} {self.code}]{_ANSI_RESET}"
            if use_color
            else f"ข้อผิดพลาด [{self.phase} {self.code}]"
        )
        parts: list[str] = [
            f"{header_prefix} ที่ {effective_filename} "
            f"บรรทัด {self.span.line} คอลัมน์ {self.span.display_col}:",
            f"  {self.message}",
        ]
        parts.extend(
            _render_span_block(
                lines,
                self.span,
                gutter_width,
                tab_width=tab_width,
                use_color=use_color,
            )
        )

        if self.secondary_span is not None:
            sec_source = (
                self.secondary_source_text
                if self.secondary_source_text is not None
                else effective_source
            )
            sec_file = (
                self.secondary_filename
                if self.secondary_filename is not None
                else effective_filename
            )
            sec_lines = _split_source_lines(sec_source)
            sec_file_prefix = f"ที่ {sec_file} " if sec_file != effective_filename else ""
            sec_header = (
                f"  อ้างอิงตำแหน่งที่เกี่ยวข้อง ({sec_file_prefix}บรรทัด {self.secondary_span.line} "
                f"คอลัมน์ {self.secondary_span.display_col}):"
            )
            parts.append(sec_header)
            parts.extend(
                _render_span_block(
                    sec_lines,
                    self.secondary_span,
                    gutter_width,
                    label=self.secondary_label,
                    tab_width=tab_width,
                    use_color=use_color,
                )
            )

        hint_prefix = f"{_ANSI_CYAN}คำแนะนำ:{_ANSI_RESET}" if use_color else "คำแนะนำ:"
        parts.append(f"  {hint_prefix} {self.hint}")
        return "\n".join(parts)


class LexicalError(LangError):
    """Error raised during Stage 1 (Lexer / Tokenizer) with exit code 65."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        hint: str,
        span: SourceSpan,
        secondary_span: SourceSpan | None = None,
        secondary_label: str | None = None,
        internal_ctx: dict[str, Any] | None = None,
        found: str | None = None,
        expected: Sequence[str] | None = None,
        applicability: str = "Unspecified",
        replacement: str | None = None,
        doc_ref: str | None = None,
    ) -> None:
        super().__init__(
            code=code,
            phase="LEX",
            message=message,
            hint=hint,
            span=span,
            exit_code=EXIT_SYNTAX_ERROR,
            secondary_span=secondary_span,
            secondary_label=secondary_label,
            internal_ctx=internal_ctx,
            found=found,
            expected=expected,
            applicability=applicability,
            replacement=replacement,
            doc_ref=doc_ref,
        )


def make_e101(
    *,
    char_label: str,
    codepoint_hex: str,
    span: SourceSpan,
    internal_ctx: dict[str, Any] | None = None,
    found: str | None = None,
    expected: Sequence[str] | None = None,
    applicability: str = "Unspecified",
    replacement: str | None = None,
) -> LexicalError:
    """Create an ``E101`` error (unsupported, invisible, or Bidi character)."""
    msg_tpl, hint_tpl = LEX_ERROR_TEMPLATES["E101"]
    return LexicalError(
        code="E101",
        message=msg_tpl.format(char_label=char_label, codepoint_hex=codepoint_hex),
        hint=hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
        found=found if found is not None else char_label,
        expected=expected,
        applicability=applicability,
        replacement=replacement,
    )


def make_e102(
    *,
    lexeme: str,
    span: SourceSpan,
    internal_ctx: dict[str, Any] | None = None,
    found: str | None = None,
    expected: Sequence[str] | None = None,
    applicability: str = "Unspecified",
    replacement: str | None = None,
) -> LexicalError:
    """Create an ``E102`` error (orphan Thai combining mark or WTT 2.0 violation)."""
    msg_tpl, hint_tpl = LEX_ERROR_TEMPLATES["E102"]
    return LexicalError(
        code="E102",
        message=msg_tpl.format(lexeme=lexeme),
        hint=hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
        found=found if found is not None else lexeme,
        expected=expected,
        applicability=applicability,
        replacement=replacement,
    )


def make_e103(
    *,
    quote: str,
    span: SourceSpan,
    internal_ctx: dict[str, Any] | None = None,
    found: str | None = None,
    expected: Sequence[str] | None = None,
    applicability: str = "MaybeIncorrect",
    replacement: str | None = None,
) -> LexicalError:
    """Create an ``E103`` error (unterminated string literal)."""
    msg_tpl, hint_tpl = LEX_ERROR_TEMPLATES["E103"]
    return LexicalError(
        code="E103",
        message=msg_tpl.format(quote=quote),
        hint=hint_tpl.format(quote=quote),
        span=span,
        internal_ctx=internal_ctx,
        found=found if found is not None else quote,
        expected=expected if expected is not None else (quote,),
        applicability=applicability,
        replacement=replacement,
    )


def make_e104(
    *,
    lexeme: str,
    reason_th: str,
    span: SourceSpan,
    internal_ctx: dict[str, Any] | None = None,
    found: str | None = None,
    expected: Sequence[str] | None = None,
    applicability: str = "Unspecified",
    replacement: str | None = None,
) -> LexicalError:
    """Create an ``E104`` error (malformed number, Thai digits literal, or bad identifier)."""
    msg_tpl, hint_tpl = LEX_ERROR_TEMPLATES["E104"]
    return LexicalError(
        code="E104",
        message=msg_tpl.format(lexeme=lexeme, reason_th=reason_th),
        hint=hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
        found=found if found is not None else lexeme,
        expected=expected,
        applicability=applicability,
        replacement=replacement,
    )


class ParseError(LangError):
    """Error raised during Stage 2 (Parser & AST) with exit code 65."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        hint: str,
        span: SourceSpan,
        secondary_span: SourceSpan | None = None,
        secondary_label: str | None = None,
        internal_ctx: dict[str, Any] | None = None,
        found: str | None = None,
        expected: Sequence[str] | None = None,
        applicability: str = "Unspecified",
        replacement: str | None = None,
        doc_ref: str | None = None,
    ) -> None:
        super().__init__(
            code=code,
            phase="PARSE",
            message=message,
            hint=hint,
            span=span,
            exit_code=EXIT_SYNTAX_ERROR,
            secondary_span=secondary_span,
            secondary_label=secondary_label,
            internal_ctx=internal_ctx,
            found=found,
            expected=expected,
            applicability=applicability,
            replacement=replacement,
            doc_ref=doc_ref,
        )


def make_e201(
    *,
    lexeme: str,
    suggestion: str,
    span: SourceSpan,
    internal_ctx: dict[str, Any] | None = None,
    found: str | None = None,
    expected: Sequence[str] | None = None,
    applicability: str = "MaybeIncorrect",
    replacement: str | None = None,
) -> ParseError:
    """Create an ``E201`` error (misspelled Thai or foreign keyword with suggestion)."""
    msg_tpl, hint_tpl = PARSE_ERROR_TEMPLATES["E201"]
    return ParseError(
        code="E201",
        message=msg_tpl.format(lexeme=lexeme),
        hint=hint_tpl.format(suggestion=suggestion),
        span=span,
        internal_ctx=internal_ctx,
        found=found if found is not None else lexeme,
        expected=expected if expected is not None else (suggestion,),
        applicability=applicability,
        replacement=replacement if replacement is not None else suggestion,
    )


def make_e202(
    *,
    expected_th: str,
    opener_th: str,
    found_th: str,
    span: SourceSpan,
    secondary_span: SourceSpan,
    secondary_label: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
    found: str | None = None,
    expected: Sequence[str] | None = None,
    applicability: str = "MaybeIncorrect",
    replacement: str | None = None,
) -> ParseError:
    """Create an ``E202`` error (missing closing delimiter or block ``จบ``)."""
    msg_tpl, hint_tpl = PARSE_ERROR_TEMPLATES["E202"]
    return ParseError(
        code="E202",
        message=msg_tpl.format(
            expected_th=expected_th,
            opener_th=opener_th,
            found_th=found_th,
        ),
        hint=hint_tpl.format(
            expected_th=expected_th,
            opener_th=opener_th,
            sec_line=secondary_span.line,
        ),
        span=span,
        secondary_span=secondary_span,
        secondary_label=secondary_label or f"จุดเปิดของ {opener_th}",
        internal_ctx=internal_ctx,
        found=found if found is not None else found_th,
        expected=expected if expected is not None else (expected_th,),
        applicability=applicability,
        replacement=replacement,
    )


def make_e203(
    *,
    kw: str,
    prev_kw: str,
    span: SourceSpan,
    secondary_span: SourceSpan | None = None,
    secondary_label: str | None = None,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
    found: str | None = None,
    expected: Sequence[str] | None = None,
    applicability: str = "Unspecified",
    replacement: str | None = None,
) -> ParseError:
    """Create an ``E203`` error (invalid control-flow ordering or stray block keyword)."""
    msg_tpl, hint_tpl = PARSE_ERROR_TEMPLATES["E203"]
    return ParseError(
        code="E203",
        message=message_override
        if message_override is not None
        else msg_tpl.format(kw=kw, prev_kw=prev_kw),
        hint=hint_override
        if hint_override is not None
        else hint_tpl.format(kw=kw, prev_kw=prev_kw),
        span=span,
        secondary_span=secondary_span,
        secondary_label=secondary_label,
        internal_ctx=internal_ctx,
        found=found if found is not None else kw,
        expected=expected,
        applicability=applicability,
        replacement=replacement,
    )


def make_e204(
    *,
    found_th: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    secondary_span: SourceSpan | None = None,
    secondary_label: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
    found: str | None = None,
    expected: Sequence[str] | None = None,
    applicability: str = "Unspecified",
    replacement: str | None = None,
) -> ParseError:
    """Create an ``E204`` error (incomplete/malformed expression or unexpected token)."""
    msg_tpl, hint_tpl = PARSE_ERROR_TEMPLATES["E204"]
    return ParseError(
        code="E204",
        message=message_override
        if message_override is not None
        else msg_tpl.format(found_th=found_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        secondary_span=secondary_span,
        secondary_label=secondary_label,
        internal_ctx=internal_ctx,
        found=found if found is not None else found_th,
        expected=expected,
        applicability=applicability,
        replacement=replacement,
    )


def make_e205(
    *,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    secondary_span: SourceSpan | None = None,
    secondary_label: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
    found: str | None = None,
    expected: Sequence[str] | None = None,
    applicability: str = "Unspecified",
    replacement: str | None = None,
) -> ParseError:
    """Create an ``E205`` error (invalid assignment target / L-value)."""
    msg_tpl, hint_tpl = PARSE_ERROR_TEMPLATES["E205"]
    return ParseError(
        code="E205",
        message=message_override if message_override is not None else msg_tpl,
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        secondary_span=secondary_span,
        secondary_label=secondary_label,
        internal_ctx=internal_ctx,
        found=found,
        expected=expected if expected is not None else ("ชื่อตัวแปร", "รายการ[ดัชนี]"),
        applicability=applicability,
        replacement=replacement,
    )


class ResolveError(LangError):
    """Error raised during Stage 3 (Static Lexical Resolver) with exit code 65."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        hint: str,
        span: SourceSpan,
        secondary_span: SourceSpan | None = None,
        secondary_label: str | None = None,
        internal_ctx: dict[str, Any] | None = None,
        found: str | None = None,
        expected: Sequence[str] | None = None,
        applicability: str = "Unspecified",
        replacement: str | None = None,
        doc_ref: str | None = None,
    ) -> None:
        super().__init__(
            code=code,
            phase="RESOLVE",
            message=message,
            hint=hint,
            span=span,
            exit_code=EXIT_SYNTAX_ERROR,
            secondary_span=secondary_span,
            secondary_label=secondary_label,
            internal_ctx=internal_ctx,
            found=found,
            expected=expected,
            applicability=applicability,
            replacement=replacement,
            doc_ref=doc_ref,
        )


def make_e251(
    *,
    span: SourceSpan,
    internal_ctx: dict[str, Any] | None = None,
) -> ResolveError:
    """Create an ``E251`` error (``คืนค่า`` used outside a function)."""
    msg_tpl, hint_tpl = RESOLVE_ERROR_TEMPLATES["E251"]
    return ResolveError(
        code="E251",
        message=msg_tpl,
        hint=hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
        found="คืนค่า",
        expected=("นิยาม ... จบ",),
        applicability="Unspecified",
    )


def make_e252(
    *,
    kw: str,
    span: SourceSpan,
    internal_ctx: dict[str, Any] | None = None,
) -> ResolveError:
    """Create an ``E252`` error (``หยุด`` or ``ข้าม`` used outside a loop)."""
    msg_tpl, hint_tpl = RESOLVE_ERROR_TEMPLATES["E252"]
    return ResolveError(
        code="E252",
        message=msg_tpl.format(kw=kw),
        hint=hint_tpl.format(kw=kw),
        span=span,
        internal_ctx=internal_ctx,
        found=kw,
        expected=("ขณะที่ ... จบ", "สำหรับ ... จบ"),
        applicability="Unspecified",
    )


def make_e253(
    *,
    name: str,
    span: SourceSpan,
    secondary_span: SourceSpan | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> ResolveError:
    """Create an ``E253`` error (reading a local variable in its own initializer)."""
    msg_tpl, hint_tpl = RESOLVE_ERROR_TEMPLATES["E253"]
    return ResolveError(
        code="E253",
        message=msg_tpl.format(name=name),
        hint=hint_tpl.format(name=name),
        span=span,
        secondary_span=secondary_span,
        secondary_label=f'จุดประกาศตัวแปร "{name}"' if secondary_span is not None else None,
        internal_ctx=internal_ctx,
        found=name,
        applicability="Unspecified",
    )


def make_e254(
    *,
    name: str,
    span: SourceSpan,
    secondary_span: SourceSpan | None = None,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> ResolveError:
    """Create an ``E254`` error (duplicate variable or parameter in the same local scope)."""
    msg_tpl, hint_tpl = RESOLVE_ERROR_TEMPLATES["E254"]
    return ResolveError(
        code="E254",
        message=message_override if message_override is not None else msg_tpl.format(name=name),
        hint=hint_override if hint_override is not None else hint_tpl.format(name=name),
        span=span,
        secondary_span=secondary_span,
        secondary_label=f'จุดประกาศเดิมของ "{name}"' if secondary_span is not None else None,
        internal_ctx=internal_ctx,
        found=name,
        applicability="Unspecified",
    )


def make_e255(
    *,
    span: SourceSpan,
    kw: str = "นำเข้า",
    internal_ctx: dict[str, Any] | None = None,
) -> ResolveError:
    """Create an ``E255`` error (import statement used outside top-level scope)."""
    msg_tpl, hint_tpl = RESOLVE_ERROR_TEMPLATES["E255"]
    return ResolveError(
        code="E255",
        message=msg_tpl.format(kw=kw),
        hint=hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
        found=kw,
        expected=("คำสั่งระดับบนสุดของไฟล์",),
        applicability="Unspecified",
    )


class LangRuntimeError(LangError):
    """Error raised during Stage 4 (Evaluator & Runtime) with exit code 65 (CLI Contract v1.0)."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        hint: str,
        span: SourceSpan,
        secondary_span: SourceSpan | None = None,
        secondary_label: str | None = None,
        secondary_source_text: str | None = None,
        secondary_filename: str | None = None,
        internal_ctx: dict[str, Any] | None = None,
        found: str | None = None,
        expected: Sequence[str] | None = None,
        applicability: str = "Unspecified",
        replacement: str | None = None,
        doc_ref: str | None = None,
    ) -> None:
        super().__init__(
            code=code,
            phase="RUNTIME",
            message=message,
            hint=hint,
            span=span,
            exit_code=EXIT_RUNTIME_ERROR,
            secondary_span=secondary_span,
            secondary_label=secondary_label,
            secondary_source_text=secondary_source_text,
            secondary_filename=secondary_filename,
            internal_ctx=internal_ctx,
            found=found,
            expected=expected,
            applicability=applicability,
            replacement=replacement,
            doc_ref=doc_ref,
        )


def make_e301(
    *,
    name: str,
    span: SourceSpan,
    suggestion: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangRuntimeError:
    """Create an ``E301`` error (undefined variable or function name)."""
    msg_tpl, hint_tpl = RUNTIME_ERROR_TEMPLATES["E301"]
    if suggestion is not None:
        hint = hint_tpl.format(name=name, suggestion=suggestion)
        expected: tuple[str, ...] = (suggestion,)
        applicability = "MaybeIncorrect"
        replacement: str | None = suggestion
    else:
        hint = f"ประกาศด้วย ให้ {name} = ... ก่อนใช้งาน"
        expected = ()
        applicability = "HasPlaceholders"
        replacement = None
    return LangRuntimeError(
        code="E301",
        message=msg_tpl.format(name=name),
        hint=hint,
        span=span,
        internal_ctx=internal_ctx,
        found=name,
        expected=expected,
        applicability=applicability,
        replacement=replacement,
    )


def make_e302(
    *,
    span: SourceSpan,
    op: str = "",
    left_type: str = "",
    right_type: str = "",
    message_override: str | None = None,
    hint_override: str | None = None,
    secondary_span: SourceSpan | None = None,
    secondary_label: str | None = None,
    secondary_source_text: str | None = None,
    secondary_filename: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangRuntimeError:
    """Create an ``E302`` error (type mismatch, domain error, or invalid operation)."""
    msg_tpl, hint_tpl = RUNTIME_ERROR_TEMPLATES["E302"]
    message = (
        message_override
        if message_override is not None
        else msg_tpl.format(op=op, left_type=left_type, right_type=right_type)
    )
    hint = hint_override if hint_override is not None else hint_tpl
    return LangRuntimeError(
        code="E302",
        message=message,
        hint=hint,
        span=span,
        secondary_span=secondary_span,
        secondary_label=secondary_label,
        secondary_source_text=secondary_source_text,
        secondary_filename=secondary_filename,
        internal_ctx=internal_ctx,
    )


def make_e303(
    *,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangRuntimeError:
    """Create an ``E303`` error (division or modulo by zero)."""
    msg_tpl, hint_tpl = RUNTIME_ERROR_TEMPLATES["E303"]
    return LangRuntimeError(
        code="E303",
        message=message_override if message_override is not None else msg_tpl,
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e304(
    *,
    fn_name: str,
    expected_n: int,
    actual_n: int,
    span: SourceSpan,
    secondary_span: SourceSpan | None = None,
    secondary_label: str | None = None,
    secondary_source_text: str | None = None,
    secondary_filename: str | None = None,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangRuntimeError:
    """Create an ``E304`` error (function arity mismatch)."""
    msg_tpl, hint_tpl = RUNTIME_ERROR_TEMPLATES["E304"]
    if hint_override is not None:
        hint = hint_override
        sec_label = (
            secondary_label or f'นิยามฟังก์ชัน "{fn_name}"'
            if secondary_span is not None
            else secondary_label
        )
    elif secondary_span is not None:
        hint = hint_tpl.format(expected_n=expected_n, sec_line=secondary_span.line)
        sec_label = secondary_label or f'นิยามฟังก์ชัน "{fn_name}"'
    else:
        hint = f'ส่งค่าให้ครบ {expected_n} ค่าตามข้อกำหนดของฟังก์ชัน "{fn_name}"'
        sec_label = secondary_label
    message = (
        message_override
        if message_override is not None
        else msg_tpl.format(
            fn_name=fn_name,
            expected_n=expected_n,
            actual_n=actual_n,
        )
    )
    return LangRuntimeError(
        code="E304",
        message=message,
        hint=hint,
        span=span,
        secondary_span=secondary_span,
        secondary_label=sec_label,
        secondary_source_text=secondary_source_text,
        secondary_filename=secondary_filename,
        internal_ctx=internal_ctx,
    )


def make_e305(
    *,
    index: int,
    length: int,
    target_type: str,
    span: SourceSpan,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangRuntimeError:
    """Create an ``E305`` error (list or string index out of range)."""
    msg_tpl, hint_tpl = RUNTIME_ERROR_TEMPLATES["E305"]
    if hint_override is not None:
        hint = hint_override
    elif length > 0:
        hint = f"ตรวจสอบให้ดัชนีอยู่ในช่วง {-length} ถึง {length - 1}"
    else:
        hint = hint_tpl.format(target_type=target_type)
    return LangRuntimeError(
        code="E305",
        message=msg_tpl.format(index=index, length=length, target_type=target_type),
        hint=hint,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e306(
    *,
    key_repr: str,
    span: SourceSpan,
    internal_ctx: dict[str, Any] | None = None,
) -> LangRuntimeError:
    """Create an ``E306`` error (key not found in ThaiDict)."""
    msg_tpl, hint_tpl = RUNTIME_ERROR_TEMPLATES["E306"]
    return LangRuntimeError(
        code="E306",
        message=msg_tpl.format(key_repr=key_repr),
        hint=hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e307(
    *,
    span: SourceSpan,
    internal_ctx: dict[str, Any] | None = None,
) -> LangRuntimeError:
    """Create an ``E307`` error (ThaiDict mutated structurally during iteration)."""
    msg_tpl, hint_tpl = RUNTIME_ERROR_TEMPLATES["E307"]
    return LangRuntimeError(
        code="E307",
        message=msg_tpl,
        hint=hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


class LangImportError(LangError):
    """Error raised by the Module System (E401–E407) with exit code 65 (CLI Contract v1.0).

    Named ``LangImportError`` (not ``ImportError``) to avoid shadowing Python's
    built-in ``ImportError``.
    """

    def __init__(
        self,
        *,
        code: str,
        message: str,
        hint: str,
        span: SourceSpan,
        secondary_span: SourceSpan | None = None,
        secondary_label: str | None = None,
        internal_ctx: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            code=code,
            phase="IMPORT",
            message=message,
            hint=hint,
            span=span,
            exit_code=EXIT_RUNTIME_ERROR,
            secondary_span=secondary_span,
            secondary_label=secondary_label,
            internal_ctx=internal_ctx,
        )


def make_e401(
    *,
    specifier: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangImportError:
    """Create an ``E401`` error (module not found, path is not a file, or unknown stdlib module)."""
    msg_tpl, hint_tpl = IMPORT_ERROR_TEMPLATES["E401"]
    return LangImportError(
        code="E401",
        message=message_override if message_override is not None else msg_tpl.format(specifier=specifier),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e402(
    *,
    specifier: str,
    reason_th: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangImportError:
    """Create an ``E402`` error (unsafe import path, absolute/drive path, or root escape)."""
    msg_tpl, hint_tpl = IMPORT_ERROR_TEMPLATES["E402"]
    return LangImportError(
        code="E402",
        message=message_override
        if message_override is not None
        else msg_tpl.format(specifier=specifier, reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e403(
    *,
    cycle_chain: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangImportError:
    """Create an ``E403`` error (fail-fast circular import with trimmed cycle chain)."""
    msg_tpl, hint_tpl = IMPORT_ERROR_TEMPLATES["E403"]
    return LangImportError(
        code="E403",
        message=message_override
        if message_override is not None
        else msg_tpl.format(cycle_chain=cycle_chain),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e404(
    *,
    specifier: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangImportError:
    """Create an ``E404`` error (module file is not valid UTF-8, e.g., CP874/TIS-620)."""
    msg_tpl, hint_tpl = IMPORT_ERROR_TEMPLATES["E404"]
    return LangImportError(
        code="E404",
        message=message_override if message_override is not None else msg_tpl.format(specifier=specifier),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e405(
    *,
    specifier: str,
    reason_th: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangImportError:
    """Create an ``E405`` error (OS/filesystem error during module resolution or reading)."""
    msg_tpl, hint_tpl = IMPORT_ERROR_TEMPLATES["E405"]
    return LangImportError(
        code="E405",
        message=message_override
        if message_override is not None
        else msg_tpl.format(specifier=specifier, reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e406(
    *,
    specifier: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangImportError:
    """Create an ``E406`` error (imported file does not have a ``.thc`` extension)."""
    msg_tpl, hint_tpl = IMPORT_ERROR_TEMPLATES["E406"]
    return LangImportError(
        code="E406",
        message=message_override if message_override is not None else msg_tpl.format(specifier=specifier),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e407(
    *,
    name: str,
    reason_th: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    secondary_span: SourceSpan | None = None,
    secondary_label: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangImportError:
    """Create an ``E407`` error (missing member, private ``_`` access, or import name collision)."""
    msg_tpl, hint_tpl = IMPORT_ERROR_TEMPLATES["E407"]
    return LangImportError(
        code="E407",
        message=message_override
        if message_override is not None
        else msg_tpl.format(name=name, reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        secondary_span=secondary_span,
        secondary_label=secondary_label,
        internal_ctx=internal_ctx,
    )


class LangStdlibError(LangError):
    """Error raised by the Thai Standard Library (E501–E599) with exit code 65 (CLI Contract v1.0)."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        hint: str,
        span: SourceSpan,
        secondary_span: SourceSpan | None = None,
        secondary_label: str | None = None,
        internal_ctx: dict[str, Any] | None = None,
        reason_key: str | None = None,
        category: str | None = None,
        retryable: bool = False,
        applicability: str = "Unspecified",
        upstream: Mapping[str, Any] | None = None,
        cause: Mapping[str, Any] | None = None,
    ) -> None:
        # E5xx must never claim MachineApplicable auto-fix safety
        safe_app = "Unspecified" if applicability == "MachineApplicable" else applicability
        super().__init__(
            code=code,
            phase="STDLIB",
            message=message,
            hint=hint,
            span=span,
            exit_code=EXIT_RUNTIME_ERROR,
            secondary_span=secondary_span,
            secondary_label=secondary_label,
            internal_ctx=internal_ctx,
            applicability=safe_app,
            reason_key=reason_key,
            category=category,
            retryable=retryable,
            upstream=upstream,
            cause=cause,
        )


def make_e5xx(
    code: str,
    *,
    reason_th: str,
    span: SourceSpan,
    reason_key: str | None = None,
    message_override: str | None = None,
    hint_override: str | None = None,
    retryable: bool | None = None,
    upstream: Mapping[str, Any] | None = None,
    cause: Mapping[str, Any] | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangStdlibError:
    """Create any v1.1.0 structured stdlib error in ``E510–E591`` (Exit Code ``65``)."""
    if code not in STDLIB_V11_ERROR_TEMPLATES or code not in STDLIB_V11_META:
        raise ValueError(f"Unknown or reserved v1.1.0 stdlib error code: {code}")
    msg_tpl, hint_tpl = STDLIB_V11_ERROR_TEMPLATES[code]
    meta = STDLIB_V11_META[code]
    resolved_retry = meta["retryable"] if retryable is None else bool(retryable)
    return LangStdlibError(
        code=code,
        message=message_override if message_override is not None else msg_tpl.format(reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
        reason_key=reason_key,
        category=str(meta["category"]),
        retryable=resolved_retry,
        applicability=str(meta["applicability"]),
        upstream=upstream,
        cause=cause,
    )


def make_e8xx(
    code: str,
    *,
    reason_th: str,
    span: SourceSpan,
    reason_key: str | None = None,
    message_override: str | None = None,
    hint_override: str | None = None,
    exit_code_override: int | None = None,
    retryable: bool | None = None,
    applicability: str | None = None,
    upstream: Mapping[str, Any] | None = None,
    cause: Mapping[str, Any] | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangV12Error:
    """Create any v2.1.0 structured error in ``E800–E899`` (disjoint from ``E101–E799``)."""
    if code not in V21_ERROR_TEMPLATES or code not in V21_ERROR_META:
        raise ValueError(f"Unknown or reserved v2.1.0 error code: {code}")
    msg_tpl, hint_tpl = V21_ERROR_TEMPLATES[code]
    meta = V21_ERROR_META[code]
    resolved_exit = int(meta["exit_code"]) if exit_code_override is None else int(exit_code_override)
    resolved_retry = bool(meta["retryable"]) if retryable is None else bool(retryable)
    resolved_app = str(meta["applicability"]) if applicability is None else str(applicability)
    return LangV12Error(
        code=code,
        phase=str(meta["phase"]),
        message=message_override if message_override is not None else msg_tpl.format(reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        exit_code=resolved_exit,
        internal_ctx=internal_ctx,
        reason_key=reason_key,
        category=str(meta["category"]),
        retryable=resolved_retry,
        applicability=resolved_app,
        upstream=upstream,
        cause=cause,
    )


def make_e501(
    *,
    path: str,
    reason_th: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangStdlibError:
    """Create an ``E501`` error (unsafe file path, Win32 rule violation, or sandbox escape)."""
    msg_tpl, hint_tpl = STDLIB_ERROR_TEMPLATES["E501"]
    return LangStdlibError(
        code="E501",
        message=message_override
        if message_override is not None
        else msg_tpl.format(path=path, reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e502(
    *,
    path: str,
    reason_th: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangStdlibError:
    """Create an ``E502`` error (file not found, not a file, I/O error, or overwrite blocked)."""
    msg_tpl, hint_tpl = STDLIB_ERROR_TEMPLATES["E502"]
    return LangStdlibError(
        code="E502",
        message=message_override
        if message_override is not None
        else msg_tpl.format(path=path, reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e503(
    *,
    path: str,
    reason_th: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangStdlibError:
    """Create an ``E503`` error (file content is not valid UTF-8, e.g., CP874/TIS-620)."""
    msg_tpl, hint_tpl = STDLIB_ERROR_TEMPLATES["E503"]
    return LangStdlibError(
        code="E503",
        message=message_override
        if message_override is not None
        else msg_tpl.format(path=path, reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e504(
    *,
    reason_th: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangStdlibError:
    """Create an ``E504`` error (strict RFC 8259 JSON encoding/decoding error)."""
    msg_tpl, hint_tpl = STDLIB_ERROR_TEMPLATES["E504"]
    return LangStdlibError(
        code="E504",
        message=message_override
        if message_override is not None
        else msg_tpl.format(reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e505(
    *,
    reason_th: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangStdlibError:
    """Create an ``E505`` error (invalid Buddhist Era date/time, naive datetime, or ISO 8601)."""
    msg_tpl, hint_tpl = STDLIB_ERROR_TEMPLATES["E505"]
    return LangStdlibError(
        code="E505",
        message=message_override
        if message_override is not None
        else msg_tpl.format(reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e506(
    *,
    reason_th: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangStdlibError:
    """Create an ``E506`` error (invalid Thai numeral/Baht format or forbidden float/bool type)."""
    msg_tpl, hint_tpl = STDLIB_ERROR_TEMPLATES["E506"]
    return LangStdlibError(
        code="E506",
        message=message_override
        if message_override is not None
        else msg_tpl.format(reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


def make_e507(
    *,
    reason_th: str,
    span: SourceSpan,
    message_override: str | None = None,
    hint_override: str | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangStdlibError:
    """Create an ``E507`` error (invalid stdlib option key/type, rounding mode, VAT, or split)."""
    msg_tpl, hint_tpl = STDLIB_ERROR_TEMPLATES["E507"]
    return LangStdlibError(
        code="E507",
        message=message_override
        if message_override is not None
        else msg_tpl.format(reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        internal_ctx=internal_ctx,
    )


class LangV12Error(LangError):
    """Structured error for ThaiCode v1.2.0 tooling/module/security codes (E600–E699)."""

    def __init__(
        self,
        *,
        code: str,
        phase: str,
        message: str,
        hint: str,
        span: SourceSpan,
        exit_code: int = EXIT_CODE_ERROR,
        secondary_span: SourceSpan | None = None,
        secondary_label: str | None = None,
        internal_ctx: dict[str, Any] | None = None,
        reason_key: str | None = None,
        category: str | None = None,
        retryable: bool = False,
        applicability: str = "Unspecified",
        upstream: Mapping[str, Any] | None = None,
        cause: Mapping[str, Any] | None = None,
    ) -> None:
        safe_app = "Unspecified" if applicability == "MachineApplicable" else applicability
        super().__init__(
            code=code,
            phase=phase,
            message=message,
            hint=hint,
            span=span,
            exit_code=exit_code,
            secondary_span=secondary_span,
            secondary_label=secondary_label,
            internal_ctx=internal_ctx,
            applicability=safe_app,
            reason_key=reason_key,
            category=category,
            retryable=retryable,
            upstream=upstream,
            cause=cause,
        )


def make_e6xx(
    code: str,
    *,
    reason_th: str,
    span: SourceSpan,
    reason_key: str | None = None,
    message_override: str | None = None,
    hint_override: str | None = None,
    exit_code_override: int | None = None,
    retryable: bool | None = None,
    applicability: str | None = None,
    upstream: Mapping[str, Any] | None = None,
    cause: Mapping[str, Any] | None = None,
    internal_ctx: dict[str, Any] | None = None,
) -> LangV12Error:
    """Create any v1.2.0 structured error in ``E601–E689`` (disjoint from ``E508–E599``)."""
    if code not in V12_ERROR_TEMPLATES or code not in V12_ERROR_META:
        raise ValueError(f"Unknown or reserved v1.2.0 error code: {code}")
    msg_tpl, hint_tpl = V12_ERROR_TEMPLATES[code]
    meta = V12_ERROR_META[code]
    resolved_exit = int(meta["exit_code"]) if exit_code_override is None else int(exit_code_override)
    resolved_retry = bool(meta["retryable"]) if retryable is None else bool(retryable)
    resolved_app = str(meta["applicability"]) if applicability is None else str(applicability)
    return LangV12Error(
        code=code,
        phase=str(meta["phase"]),
        message=message_override if message_override is not None else msg_tpl.format(reason_th=reason_th),
        hint=hint_override if hint_override is not None else hint_tpl,
        span=span,
        exit_code=resolved_exit,
        internal_ctx=internal_ctx,
        reason_key=reason_key,
        category=str(meta["category"]),
        retryable=resolved_retry,
        applicability=resolved_app,
        upstream=upstream,
        cause=cause,
    )
