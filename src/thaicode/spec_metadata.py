"""Canonical pure-literal SSOT metadata for ThaiCode v2.1.1 (lang_spec v2.0.0).

This module MUST contain ONLY Python literals (``str``, ``int``, ``bool``,
``None``, ``tuple``, ``list``, ``dict``) at top-level assignments so tooling
such as ``scripts/build_ai_context.py`` can extract every symbol via
``ast.parse`` + ``ast.literal_eval`` with zero import side effects.
"""

from __future__ import annotations

TOOL_VERSION: str = "2.1.1"
LANG_SPEC_VERSION: str = "2.0.0"
CLI_CONTRACT_VERSION: str = "1.0"
DOCS_BASE_URL: str = "https://thaicode.pages.dev"

RESERVED_STDLIB_ERROR_RANGE: tuple[int, int] = (508, 599)
V12_ERROR_RANGE: tuple[int, int] = (600, 699)
V20_ERROR_RANGE: tuple[int, int] = (700, 799)
V21_ERROR_RANGE: tuple[int, int] = (800, 899)
V12_CLI_SUBCOMMANDS_META: tuple[dict[str, str], ...] = (
    {"name": "fmt", "en": "Format .thc source files (Wadler-Lindig Doc IR, I1-I6)"},
    {"name": "test", "en": "Run .thc test suites (eval/subinterp/process, TAP v14 & NDJSON)"},
    {"name": "doctest", "en": "Verify runnable/compile_fail fenced thaicode blocks in Markdown docs"},
)
V20_CLI_SUBCOMMANDS_META: tuple[dict[str, str], ...] = (
    {"name": "lsp", "en": "Full LSP 3.17 language server over stdio (utf-16/utf-8)"},
    {"name": "dap", "en": "Separate-process DAP debugger over stdio (Read-Only IR E762)"},
    {"name": "mcp", "en": "Embedded Dual-Era MCP server over local stdio (5 tools + opt-in run)"},
    {"name": "engine", "en": "Dual-engine selector & 1-command rollback (rust|python)"},
)
V21_CLI_SUBCOMMANDS_META: tuple[dict[str, str], ...] = (
    {"name": "pkg", "en": "Lightweight signed static package fetch & thaicode.lock v1.0 (init|lock|fetch|verify|list)"},
    {"name": "ast", "en": "Export Canonical AST IR JSON (--format=canonical-json) for bilingual & tooling interop"},
)

# All 21 locked canonical NFC keywords (must match tokens.KEYWORDS 1:1)
KEYWORDS_META: tuple[dict[str, str], ...] = (
    {"word": "นำเข้า", "group": "module", "en": "import module"},
    {"word": "จาก", "group": "module", "en": "from module (selective import)"},
    {"word": "เป็น", "group": "module", "en": "as alias"},
    {"word": "ให้", "group": "variable", "en": "declare variable (let)"},
    {"word": "ถ้า", "group": "branch", "en": "if"},
    {"word": "หรือถ้า", "group": "branch", "en": "elif"},
    {"word": "ไม่งั้น", "group": "branch", "en": "else"},
    {"word": "ขณะที่", "group": "loop", "en": "while"},
    {"word": "สำหรับ", "group": "loop", "en": "for (counting loop)"},
    {"word": "ถึง", "group": "loop", "en": "to (inclusive upper bound in for)"},
    {"word": "หยุด", "group": "loop", "en": "break"},
    {"word": "ข้าม", "group": "loop", "en": "continue"},
    {"word": "นิยาม", "group": "function", "en": "define function (def)"},
    {"word": "คืนค่า", "group": "function", "en": "return"},
    {"word": "จบ", "group": "block", "en": "end block (closes ถ้า/ขณะที่/สำหรับ/นิยาม)"},
    {"word": "และ", "group": "logic", "en": "short-circuit logical and"},
    {"word": "หรือ", "group": "logic", "en": "short-circuit logical or"},
    {"word": "ไม่", "group": "logic", "en": "logical not"},
    {"word": "จริง", "group": "literal", "en": "boolean true"},
    {"word": "เท็จ", "group": "literal", "en": "boolean false"},
    {"word": "ว่าง", "group": "literal", "en": "null / none"},
)

# All 10 core runtime data types (must match environment.VALID_TYPE_NAMES 1:1)
TYPES_META: tuple[dict[str, str], ...] = (
    {"name": "ว่าง", "en": "null (falsy)"},
    {"name": "ตรรกะ", "en": "bool: จริง / เท็จ (strictly separate from int)"},
    {"name": "ตัวเลข", "en": "int or finite float (-0.0 normalized to 0.0)"},
    {"name": "ข้อความ", "en": "immutable UTF-8 string (code-point indexed)"},
    {"name": "รายการ", "en": "mutable list [...]"},
    {"name": "พจนานุกรม", "en": "insertion-ordered ThaiDict {...}"},
    {"name": "ฟังก์ชัน", "en": "user or built-in function"},
    {"name": "โมดูล", "en": "immutable module namespace (read-only exports)"},
    {"name": "ไบต์", "en": "immutable octet sequence (ThaiBytes, UTF-8/hex/base64)"},
    {"name": "ทรัพยากร", "en": "5-state managed handle (ThaiResource, unhashable)"},
)

# All 16 core built-in functions (must match builtins.create_default_builtins() 1:1)
BUILTINS_META: tuple[dict[str, object], ...] = (
    {"name": "แสดง", "sig": "แสดง(...ค่า)", "arity": None, "en": "print space-separated values to stdout, returns ว่าง"},
    {"name": "ข้อความ", "sig": "ข้อความ(ค่า)", "arity": 1, "en": "format value as string"},
    {"name": "ชนิด", "sig": "ชนิด(ค่า)", "arity": 1, "en": "return Thai type name"},
    {"name": "ตรวจชนิด", "sig": "ตรวจชนิด(ค่า, ชื่อชนิด)", "arity": 2, "en": "assert type matches (or 'ใดๆ'), else E302"},
    {"name": "ตัวเลข", "sig": "ตัวเลข(ค่า)", "arity": 1, "en": "parse ASCII number string or return finite number"},
    {"name": "ขนาด", "sig": "ขนาด(ชุด)", "arity": 1, "en": "length of ข้อความ, รายการ, or พจนานุกรม"},
    {"name": "เพิ่มท้าย", "sig": "เพิ่มท้าย(รายการ, ค่า)", "arity": 2, "en": "append item to list, return new length"},
    {"name": "ดึงท้าย", "sig": "ดึงท้าย(รายการ)", "arity": 1, "en": "pop and return last list item"},
    {"name": "ตัดช่วง", "sig": "ตัดช่วง(ชุด, เริ่ม, จบ)", "arity": 3, "en": "slice ข้อความ or รายการ (จบ may be ว่าง)"},
    {"name": "ค่าสัมบูรณ์", "sig": "ค่าสัมบูรณ์(x)", "arity": 1, "en": "absolute value"},
    {"name": "รากที่สอง", "sig": "รากที่สอง(x)", "arity": 1, "en": "square root for x >= 0"},
    {"name": "ปัดลง", "sig": "ปัดลง(x)", "arity": 1, "en": "floor to int"},
    {"name": "เวลา", "sig": "เวลา()", "arity": 0, "en": "monotonic clock seconds (float)"},
    {"name": "มีคีย์", "sig": "มีคีย์(พจนานุกรม, คีย์)", "arity": 2, "en": "true if key exists in ThaiDict"},
    {"name": "รายการคีย์", "sig": "รายการคีย์(พจนานุกรม)", "arity": 1, "en": "copy of keys in insertion order"},
    {"name": "ลบคีย์", "sig": "ลบคีย์(พจนานุกรม, คีย์)", "arity": 2, "en": "delete key and return old value"},
)

# All 8 built-in Thai standard library modules = 57 functions (must match stdlib/__init__.py 1:1)
STDLIB_MODULES_META: tuple[dict[str, object], ...] = (
    {
        "module": "มาตรฐาน/ไฟล์",
        "en": "Safe UTF-8 text file I/O sandboxed to project_root (Win32-safe)",
        "functions": (
            {"name": "ตรวจเส้นทางปลอดภัย", "sig": "ตรวจเส้นทางปลอดภัย(เส้นทาง [, ตัวเลือก])", "opts": ("โฟลเดอร์ฐาน", "ต้องมีอยู่แล้ว")},
            {"name": "มีไฟล์", "sig": "มีไฟล์(เส้นทาง)", "opts": ()},
            {"name": "อ่านข้อความ", "sig": "อ่านข้อความ(เส้นทาง [, ตัวเลือก])", "opts": ("ล้าง_BOM",)},
            {"name": "เขียนข้อความ", "sig": "เขียนข้อความ(เส้นทาง, เนื้อหา [, ตัวเลือก])", "opts": ("เขียนทับ", "สร้างโฟลเดอร์")},
            {"name": "ต่อท้ายข้อความ", "sig": "ต่อท้ายข้อความ(เส้นทาง, เนื้อหา [, ตัวเลือก])", "opts": ("สร้างใหม่ถ้าไม่มี",)},
        ),
    },
    {
        "module": "มาตรฐาน/JSON",
        "en": "Strict RFC 8259 JSON (Thai preserved, rejects NaN/Inf/dup keys/cycles)",
        "functions": (
            {"name": "แปลงเป็น_JSON", "sig": "แปลงเป็น_JSON(ข้อมูล [, ตัวเลือก])", "opts": ("จัดย่อหน้า", "เรียงคีย์")},
            {"name": "อ่าน_JSON", "sig": "อ่าน_JSON(ข้อความ_JSON [, ตัวเลือก])", "opts": ("ปฏิเสธคีย์ซ้ำ", "ทศนิยมเป็นข้อความ")},
            {"name": "อ่านไฟล์_JSON", "sig": "อ่านไฟล์_JSON(เส้นทาง [, ตัวเลือก])", "opts": ("ปฏิเสธคีย์ซ้ำ", "ทศนิยมเป็นข้อความ")},
            {"name": "เขียนไฟล์_JSON", "sig": "เขียนไฟล์_JSON(เส้นทาง, ข้อมูล [, ตัวเลือก])", "opts": ("จัดย่อหน้า", "เรียงคีย์", "เขียนทับ", "สร้างโฟลเดอร์")},
        ),
    },
    {
        "module": "มาตรฐาน/วันที่",
        "en": "Proleptic Buddhist Era (BE = CE + 543, 544-10542) & Asia/Bangkok UTC+7",
        "functions": (
            {"name": "เวลาไทยตอนนี้", "sig": "เวลาไทยตอนนี้()", "opts": ()},
            {"name": "ตรวจปีอธิกสุรทิน_พศ", "sig": "ตรวจปีอธิกสุรทิน_พศ(ปี_พศ)", "opts": ()},
            {"name": "สร้างวันที่_พศ", "sig": "สร้างวันที่_พศ(ปี_พศ, เดือน, วัน)", "opts": ()},
            {"name": "สร้างวันเวลา_พศ", "sig": "สร้างวันเวลา_พศ(ปี_พศ, เดือน, วัน [, ชม, นาที, วิ])", "opts": ()},
            {"name": "จัดรูปแบบวันที่ไทย", "sig": "จัดรูปแบบวันที่ไทย(วัน [, ตัวเลือก])", "opts": ("รูปแบบ", "เลขไทย", "แสดงเวลา")},
            {"name": "อ่าน_ISO8601", "sig": "อ่าน_ISO8601(ข้อความ)", "opts": ()},
            {"name": "แปลงเป็น_ISO8601", "sig": "แปลงเป็น_ISO8601(วันเวลา)", "opts": ()},
        ),
    },
    {
        "module": "มาตรฐาน/เงินบาท",
        "en": "Exact Decimal money (prec=28, rejects float/bool, Thai/Arabic digits)",
        "functions": (
            {"name": "แปลงเลขอารบิก", "sig": "แปลงเลขอารบิก(ข้อความ)", "opts": ()},
            {"name": "แปลงเลขไทย", "sig": "แปลงเลขไทย(ข้อความ)", "opts": ()},
            {"name": "แปลงตัวเลข", "sig": "แปลงตัวเลข(ข้อมูล [, ตัวเลือก])", "opts": ("อนุญาตคอมมา", "ทศนิยมแม่นยำ")},
            {"name": "เงินบาท", "sig": "เงินบาท(มูลค่า [, ตัวเลือก])", "opts": ("ปัดสตางค์", "โหมด", "อนุญาตคอมมา")},
            {"name": "บวก", "sig": "บวก(ก, ข [, ตัวเลือก])", "opts": ("ปัดสตางค์", "โหมด")},
            {"name": "ลบ", "sig": "ลบ(ก, ข [, ตัวเลือก])", "opts": ("ปัดสตางค์", "โหมด")},
            {"name": "คูณ", "sig": "คูณ(ก, ข [, ตัวเลือก])", "opts": ("ปัดสตางค์", "โหมด")},
            {"name": "คำนวณภาษี_VAT", "sig": "คำนวณภาษี_VAT(ยอดเงิน [, อัตรา, ตัวเลือก])", "opts": ("โหมด", "รวมภาษีแล้ว")},
            {"name": "แบ่งเงินบาท", "sig": "แบ่งเงินบาท(ยอดเงิน, จำนวนส่วน [, ตัวเลือก])", "opts": ("โหมด",)},
        ),
    },
    {
        "module": "มาตรฐาน/ไบต์",
        "en": "Immutable bytes, UTF-8/hex/base64 codecs, builder & stream decoder",
        "functions": (
            {"name": "จากข้อความ", "sig": "จากข้อความ(ข้อความ)", "opts": ()},
            {"name": "เป็นข้อความ", "sig": "เป็นข้อความ(ไบต์)", "opts": ()},
            {"name": "จากรายการ", "sig": "จากรายการ(รายการ)", "opts": ()},
            {"name": "เป็นรายการ", "sig": "เป็นรายการ(ไบต์)", "opts": ()},
            {"name": "จากฐานสิบหก", "sig": "จากฐานสิบหก(ข้อความ)", "opts": ()},
            {"name": "เป็นฐานสิบหก", "sig": "เป็นฐานสิบหก(ไบต์)", "opts": ()},
            {"name": "จากฐานหกสิบสี่", "sig": "จากฐานหกสิบสี่(ข้อความ [, ตัวเลือก])", "opts": ("สำหรับ_URL",)},
            {"name": "เป็นฐานหกสิบสี่", "sig": "เป็นฐานหกสิบสี่(ไบต์ [, ตัวเลือก])", "opts": ("สำหรับ_URL",)},
            {"name": "ต่อ", "sig": "ต่อ(ไบต์1, ไบต์2)", "opts": ()},
            {"name": "สร้างตัวสร้างไบต์", "sig": "สร้างตัวสร้างไบต์()", "opts": ()},
            {"name": "ตัวถอดรหัสสตรีม", "sig": "ตัวถอดรหัสสตรีม()", "opts": ()},
        ),
    },
    {
        "module": "มาตรฐาน/ทรัพยากร",
        "en": "5-state resource lifecycle & priority-LIFO Arena cleanup",
        "functions": (
            {"name": "สร้าง", "sig": "สร้าง(ชนิด, ฟังก์ชันปิด [, ตัวเลือก])", "opts": ("ลำดับปิด",)},
            {"name": "ใช้ทรัพยากร", "sig": "ใช้ทรัพยากร(ทรัพยากร, ฟังก์ชัน)", "opts": ()},
            {"name": "เปิดขอบเขต", "sig": "เปิดขอบเขต(ฟังก์ชัน)", "opts": ()},
            {"name": "ปิด", "sig": "ปิด(ทรัพยากร [, ตัวเลือก])", "opts": ("เข้มงวด",)},
            {"name": "สถานะ", "sig": "สถานะ(ทรัพยากร)", "opts": ()},
            {"name": "ยังไม่ปิด", "sig": "ยังไม่ปิด(ทรัพยากร)", "opts": ()},
        ),
    },
    {
        "module": "มาตรฐาน/ฐานข้อมูล",
        "en": "Safe SQLite (WAL/OneDrive fallback, authorizer, Thai collation)",
        "functions": (
            {"name": "เปิด", "sig": "เปิด(เส้นทาง [, ตัวเลือก])", "opts": ("อ่านอย่างเดียว", "โหมดคลาวด์", "หมดเวลาล็อก_มิลลิวินาที")},
            {"name": "ปิด", "sig": "ปิด(ตัวจับ [, ตัวเลือก])", "opts": ("เข้มงวด",)},
            {"name": "คำสั่ง", "sig": "คำสั่ง(ตัวจับ, SQL [, พารามิเตอร์])", "opts": ()},
            {"name": "สอบถาม", "sig": "สอบถาม(ตัวจับ, SQL [, พารามิเตอร์])", "opts": ()},
            {"name": "สอบถามแถวเดียว", "sig": "สอบถามแถวเดียว(ตัวจับ, SQL [, พารามิเตอร์])", "opts": ()},
            {"name": "ทำในทรานแซกชัน", "sig": "ทำในทรานแซกชัน(ตัวจับ, ฟังก์ชัน)", "opts": ()},
            {"name": "สำรองฐานข้อมูล", "sig": "สำรองฐานข้อมูล(ตัวจับ, ปลายทาง)", "opts": ()},
            {"name": "ตรวจความสมบูรณ์", "sig": "ตรวจความสมบูรณ์(ตัวจับ)", "opts": ()},
            {"name": "สร้างคีย์เรียงไทย", "sig": "สร้างคีย์เรียงไทย(ข้อความ [, ตัวเลือก])", "opts": ("รุ่น",)},
            {"name": "สร้างคีย์ตัวเลขแม่นยำ", "sig": "สร้างคีย์ตัวเลขแม่นยำ(มูลค่า)", "opts": ()},
            {"name": "โหมดบันทึก", "sig": "โหมดบันทึก(ตัวจับ)", "opts": ()},
        ),
    },
    {
        "module": "มาตรฐาน/เว็บ",
        "en": "Safe HTTP/1.1 client/server (--allow-net, SSRF guard, RFC 9112)",
        "functions": (
            {"name": "ส่งคำขอ", "sig": "ส่งคำขอ(เมธอด, ยูอาร์แอล [, ตัวเลือก])", "opts": ("ส่วนหัว", "เนื้อหา", "หมดเวลา")},
            {"name": "ดึงข้อมูล", "sig": "ดึงข้อมูล(ยูอาร์แอล [, ตัวเลือก])", "opts": ("ส่วนหัว", "เนื้อหา", "หมดเวลา")},
            {"name": "ส่งข้อมูล", "sig": "ส่งข้อมูล(ยูอาร์แอล, เนื้อหา [, ตัวเลือก])", "opts": ("ส่วนหัว", "เนื้อหา", "หมดเวลา")},
            {"name": "เริ่มเซิร์ฟเวอร์", "sig": "เริ่มเซิร์ฟเวอร์(ตัวจัดการ [, ตัวเลือก])", "opts": ("โฮสต์", "พอร์ต", "หยุดหลังจำนวนคำขอ", "ขนาดคิว", "จำนวนเวิร์กเกอร์")},
        ),
    },
)

# All 35 language error codes E101-E507 (must match diagnostics.*_ERROR_TEMPLATES 1:1)
ERROR_CODES_META: tuple[dict[str, object], ...] = (
    {"code": "E101", "stage": "lexer", "exit_code": 65, "summary": "Unsupported char, Bidi control, U+2028/U+2029, or lone UTF-16 surrogate", "fix": "Remove invisible/control/non-Thai non-ASCII chars; use // comments and ASCII whitespace."},
    {"code": "E102", "stage": "lexer", "exit_code": 65, "summary": "Invalid Thai WTT 2.0 combining-mark order or orphan mark", "fix": "Ensure base consonant precedes above/below vowel before tone mark (checked before NFC)."},
    {"code": "E103", "stage": "lexer", "exit_code": 65, "summary": "Unterminated string literal", "fix": "Close the string with matching quotes before end of line or EOF."},
    {"code": "E104", "stage": "lexer", "exit_code": 65, "summary": "Malformed number/identifier, Thai digit literal, decomposed SARA AM, or lexer limit", "fix": "Use ASCII 0-9 literals, single U+0E33, <= 4,300 integer digits, and valid identifier start."},
    {"code": "E201", "stage": "parser", "exit_code": 65, "summary": "Unknown/misspelled statement or foreign keyword (e.g. def, if, and)", "fix": "Replace with canonical Thai keyword (นิยาม, ถ้า, ให้, และ, หรือ, etc.)."},
    {"code": "E202", "stage": "parser", "exit_code": 65, "summary": "Missing closing delimiter or block terminator จบ", "fix": "Close every ถ้า/ขณะที่/สำหรับ/นิยาม with จบ and match (), [], {}."},
    {"code": "E203", "stage": "parser", "exit_code": 65, "summary": "Misplaced control-flow clause (e.g. หรือถ้า/ไม่งั้น after ไม่งั้น or stray จบ)", "fix": "Place หรือถ้า before ไม่งั้น and only inside ถ้า ... จบ."},
    {"code": "E204", "stage": "parser", "exit_code": 65, "summary": "Incomplete expression, chained comparison (a < b < c), trailing comma in []/(), or AST cap", "fix": "Complete the expression, split comparisons with และ, remove trailing commas in []/()."},
    {"code": "E205", "stage": "parser", "exit_code": 65, "summary": "Invalid assignment target L-Value (including module.member = val)", "fix": "Assign only to variable name or list/dict index; modules are immutable."},
    {"code": "E251", "stage": "resolver", "exit_code": 65, "summary": "คืนค่า (return) used outside นิยาม ... จบ", "fix": "Move คืนค่า inside a function body."},
    {"code": "E252", "stage": "resolver", "exit_code": 65, "summary": "หยุด/ข้าม (break/continue) used outside ขณะที่/สำหรับ loop", "fix": "Use หยุด/ข้าม only directly inside a loop (not across a nested function boundary)."},
    {"code": "E253", "stage": "resolver", "exit_code": 65, "summary": "Local variable read in its own initializer (ให้ x = x)", "fix": "Rename or initialize the local variable before referencing it."},
    {"code": "E254", "stage": "resolver", "exit_code": 65, "summary": "Duplicate declaration in the same local scope", "fix": "Use x = ... for reassignment instead of ให้ x = ... in the same block."},
    {"code": "E255", "stage": "resolver", "exit_code": 65, "summary": "นำเข้า / จาก ... นำเข้า used outside file top level", "fix": "Move all imports to top-level statements outside functions/branches/loops."},
    {"code": "E301", "stage": "runtime", "exit_code": 65, "summary": "Undefined variable or function name", "fix": "Declare with ให้ ชื่อ = ... first or use Thai built-ins (e.g. แสดง instead of print)."},
    {"code": "E302", "stage": "runtime", "exit_code": 65, "summary": "Type mismatch, non-finite float overflow, resource/fuel cap, or call depth exceeded", "fix": "Check operand types (bool != int), avoid overflow/infinite loops, and validate bounds."},
    {"code": "E303", "stage": "runtime", "exit_code": 65, "summary": "Division, modulo, or 0 ** negative by zero", "fix": "Ensure divisor is non-zero before /, %, or negative exponent."},
    {"code": "E304", "stage": "runtime", "exit_code": 65, "summary": "Function arity mismatch", "fix": "Pass the exact number of arguments required by the function definition."},
    {"code": "E305", "stage": "runtime", "exit_code": 65, "summary": "List or string index out of range", "fix": "Check ขนาด(ชุด) before indexing."},
    {"code": "E306", "stage": "runtime", "exit_code": 65, "summary": "Key not found in ThaiDict", "fix": "Check with มีคีย์(พจนานุกรม, คีย์) before reading."},
    {"code": "E307", "stage": "runtime", "exit_code": 65, "summary": "ThaiDict structurally mutated during active iteration", "fix": "Snapshot keys with รายการคีย์(พจนานุกรม) before adding/deleting keys."},
    {"code": "E401", "stage": "import", "exit_code": 65, "summary": "Module file or stdlib module not found", "fix": "Verify relative .thc path or supported มาตรฐาน/... name."},
    {"code": "E402", "stage": "import", "exit_code": 65, "summary": "Unsafe import path (root escape, absolute/drive, ADS ':', Win32 device, or import depth)", "fix": "Use clean relative paths strictly inside project_root."},
    {"code": "E403", "stage": "import", "exit_code": 65, "summary": "Circular module import detected", "fix": "Extract shared helpers into a third module to break the cycle."},
    {"code": "E404", "stage": "import", "exit_code": 65, "summary": "Module file is not valid UTF-8", "fix": "Re-save module file as UTF-8."},
    {"code": "E405", "stage": "import", "exit_code": 65, "summary": "OS/filesystem error while resolving or reading module", "fix": "Check file permissions and OS-valid path characters."},
    {"code": "E406", "stage": "import", "exit_code": 65, "summary": "Imported file does not have .thc extension", "fix": "Rename module file to end with .thc."},
    {"code": "E407", "stage": "import", "exit_code": 65, "summary": "Missing member, private '_' member access, or local import alias collision", "fix": "Import only public exports (not starting with _) and use เป็น to avoid name collisions."},
    {"code": "E501", "stage": "stdlib", "exit_code": 65, "summary": "Unsafe file path in มาตรฐาน/ไฟล์ (Win32 device, ADS, control char, or root escape)", "fix": "Use a safe relative path inside project_root."},
    {"code": "E502", "stage": "stdlib", "exit_code": 65, "summary": "File missing, overwrite blocked (เขียนทับ=เท็จ), or write error", "fix": "Pass { \"เขียนทับ\": จริง, \"สร้างโฟลเดอร์\": จริง } when overwriting or creating directories."},
    {"code": "E503", "stage": "stdlib", "exit_code": 65, "summary": "Target text file is not valid UTF-8", "fix": "Convert input file from CP874/TIS-620 to UTF-8."},
    {"code": "E504", "stage": "stdlib", "exit_code": 65, "summary": "JSON RFC 8259 violation (syntax, NaN/Inf/1e500, dup key, non-str key, cycle, or size/depth cap)", "fix": "Ensure strict RFC 8259 JSON with string keys, finite numbers, and indent <= 64."},
    {"code": "E505", "stage": "stdlib", "exit_code": 65, "summary": "Invalid Buddhist Era date/time or naive ISO 8601 timestamp", "fix": "Use BE years 544-10542 and timezone-aware ISO 8601 (e.g. +07:00 or Z)."},
    {"code": "E506", "stage": "stdlib", "exit_code": 65, "summary": "Invalid number/baht input (float/bool rejected, non-whitelisted digits, or length cap)", "fix": "Pass integer or string digits ('0'-'9' or '๐'-'๙') instead of float."},
    {"code": "E507", "stage": "stdlib", "exit_code": 65, "summary": "Invalid stdlib option key, rounding mode, negative VAT, or split count", "fix": "Use documented Thai option keys, 'HALF_UP'/'HALF_EVEN', and 1 <= parts <= 100,000."},
)

EXIT_CODES_META: tuple[dict[str, object], ...] = (
    {"code": 0, "stage": "ok", "meaning": "Success", "agent_action": "Proceed"},
    {"code": 64, "stage": "cli", "meaning": "CLI usage / reserved flag / non-TTY REPL", "agent_action": "Fix CLI flags or use run/check"},
    {"code": 65, "stage": "code", "meaning": "Any .thc code error (E101-E507)", "agent_action": "Repair .thc code (max 3 iterations)"},
    {"code": 66, "stage": "io", "meaning": "File missing, is directory, or invalid UTF-8 input", "agent_action": "Fix file path or UTF-8 encoding"},
    {"code": 70, "stage": "internal", "meaning": "Interpreter internal bug (THC-INT-*)", "agent_action": "STOP immediately and report bug (do NOT loop-edit .thc)"},
    {"code": 71, "stage": "os", "meaning": "OS / permission / environment failure", "agent_action": "Inspect OS permissions/environment"},
    {"code": 101, "stage": "panic", "meaning": "Fatal engine panic (reserved for Rust)", "agent_action": "STOP immediately and report bug"},
    {"code": 124, "stage": "timeout", "meaning": "Wall-clock --timeout exceeded", "agent_action": "Inspect infinite loop or raise --timeout"},
)

# Contrastive wrong-vs-right pairs verified automatically by scripts/build_ai_context.py --check
CONTRASTIVE_PAIRS: tuple[dict[str, str], ...] = (
    {
        "title": "Function definition (no Python def/colon)",
        "bad": "def add(a, b)\n    คืนค่า a + b\nจบ\n",
        "expected_bad_code": "E201",
        "good": "นิยาม บวกเลข(ก, ข)\n    คืนค่า ก + ข\nจบ\n",
    },
    {
        "title": "Comments use // (never #)",
        "bad": "# comment\nแสดง(1)\n",
        "expected_bad_code": "E101",
        "good": "// หมายเหตุ\nแสดง(1)\n",
    },
    {
        "title": "For loop uses = start ถึง end (no for-in)",
        "bad": "for i = 1 ถึง 3\n    แสดง(i)\nจบ\n",
        "expected_bad_code": "E201",
        "good": "สำหรับ ก = 1 ถึง 3\n    แสดง(ก)\nจบ\n",
    },
    {
        "title": "Logical operators use และ / หรือ (no and/or)",
        "bad": "ถ้า จริง and เท็จ\n    แสดง(1)\nจบ\n",
        "expected_bad_code": "E201",
        "good": "ถ้า จริง และ เท็จ\n    แสดง(1)\nจบ\n",
    },
    {
        "title": "No chained comparisons (split with และ)",
        "bad": "แสดง(1 < 2 < 3)\n",
        "expected_bad_code": "E204",
        "good": "แสดง(1 < 2 และ 2 < 3)\n",
    },
    {
        "title": "No float in มาตรฐาน/เงินบาท (pass string)",
        "bad": 'นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\nง.เงินบาท(19.5)\n',
        "expected_bad_code": "E506",
        "good": 'นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\nแสดง(ง.เงินบาท("19.50"))\n',
    },
    {
        "title": "Imports must be top-level (never inside if/fn)",
        "bad": 'ถ้า จริง\n    นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\nจบ\n',
        "expected_bad_code": "E255",
        "good": 'นำเข้า "มาตรฐาน/เงินบาท" เป็น ง\nแสดง(ง.บวก("1", "2"))\n',
    },
    {
        "title": "No Thai numeral literals (use ASCII 0-9)",
        "bad": "ให้ ราคา = ๑๐๐\n",
        "expected_bad_code": "E104",
        "good": "ให้ ราคา = 100\nแสดง(ราคา)\n",
    },
)

# Concise verified golden examples (all run through thc check --json ok:true in CI)
GOLDEN_EXAMPLES: tuple[dict[str, str], ...] = (
    {
        "id": "thai_receipt_vat_date",
        "title": "Shop Receipt with Exact Baht VAT, Proleptic BE Date & JSON",
        "code": (
            'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\n'
            'นำเข้า "มาตรฐาน/วันที่" เป็น วันที่\n'
            'นำเข้า "มาตรฐาน/JSON" เป็น เจสัน\n'
            "\n"
            'ให้ ราคา = เงิน.คูณ("85.50", 3)\n'
            'ให้ ภาษี = เงิน.คำนวณภาษี_VAT(ราคา, "7")\n'
            "ให้ วัน = วันที่.สร้างวันที่_พศ(2569, 12, 25)\n"
            'ให้ ป้ายวัน = วันที่.จัดรูปแบบวันที่ไทย(วัน, { "รูปแบบ": "ย่อ", "เลขไทย": จริง })\n'
            'ให้ ใบเสร็จ = {\n'
            '    "วันที่": ป้ายวัน,\n'
            '    "ยอดรวม": ภาษี["ยอดรวม"],\n'
            '    "หารสาม": เงิน.แบ่งเงินบาท(ภาษี["ยอดรวม"], 3),\n'
            "}\n"
            "แสดง(เจสัน.แปลงเป็น_JSON(ใบเสร็จ))\n"
        ),
    },
    {
        "id": "for_closure_and_collections",
        "title": "Per-Iteration For-Loop Closures, List Mutation & ThaiDict",
        "code": (
            "ให้ ตัวนับ = []\n"
            "สำหรับ ก = 1 ถึง 3\n"
            "    นิยาม ดึง()\n"
            "        คืนค่า ก * 10\n"
            "    จบ\n"
            "    เพิ่มท้าย(ตัวนับ, ดึง)\n"
            "จบ\n"
            'ให้ ผล = { "แรก": ตัวนับ[0](), "สุดท้าย": ตัวนับ[2]() }\n'
            'แสดง(ผล["แรก"], ผล["สุดท้าย"])\n'
        ),
    },
)
