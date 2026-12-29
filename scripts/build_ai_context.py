"""Zero-Drift AI Context Pack Builder & Verifier for ThaiCode v1.0.0.

Extracts all language tables from ``src/thaicode/spec_metadata.py`` using
``ast.parse`` + ``ast.literal_eval`` (zero import side effects) and renders:
1. ``llms.txt`` (< 4 KB, llmstxt.org v2.1, UTF-8 No-BOM, LF)
2. ``docs/ai/llms-compact.md`` (6-10 KB, Edge-Pinning passive context)
3. ``docs/ai/llms-full.txt`` (complete self-contained reference)
4. ``docs/ai/errors.md`` (anchored E101-E507 + CLI error reference)
5. ``docs/ai/manifest.sha256.json`` (deterministic SHA-256 checksums)

In ``--check`` mode, also enforces 4 CI Zero-Drift Gates:
- Gate 1: Exact 1:1 parity between ``spec_metadata.py`` and live runtime tables
  (21 keywords, 16 builtins, 4 stdlib modules / 25 funcs, 35 error codes, 8 types).
- Gate 2: Generated files on disk match deterministic output byte-for-byte + size caps.
- Gate 3: All GOLDEN_EXAMPLES pass ``thc check --json`` (``ok: true``) and all
  CONTRASTIVE_PAIRS bad snippets fail with their exact expected error code.
- Gate 4: Every E101-E507 error anchor exists in ``docs/ai/errors.md``.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC_META_PATH = REPO_ROOT / "src" / "thaicode" / "spec_metadata.py"
LLMS_TXT_PATH = REPO_ROOT / "llms.txt"
AI_DOCS_DIR = REPO_ROOT / "docs" / "ai"
LLMS_COMPACT_PATH = AI_DOCS_DIR / "llms-compact.md"
LLMS_FULL_PATH = AI_DOCS_DIR / "llms-full.txt"
ERRORS_MD_PATH = AI_DOCS_DIR / "errors.md"
DOCS_SITE_ERRORS_MD_PATH = (
    REPO_ROOT / "docs" / "site" / "src" / "content" / "docs" / "reference" / "errors.md"
)
CONTEXT_INDEX_PATH = AI_DOCS_DIR / "context_index.json"
EBNF_PATH = AI_DOCS_DIR / "thaicode.ebnf"
MANIFEST_PATH = AI_DOCS_DIR / "manifest.sha256.json"

MAX_LLMS_TXT_BYTES: int = 4_096
MIN_COMPACT_BYTES: int = 4_000
MAX_COMPACT_BYTES: int = 10_000


def extract_spec_metadata_ast(path: Path = SPEC_META_PATH) -> dict[str, Any]:
    """Extract top-level literal assignments from ``spec_metadata.py`` without importing it."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    extracted: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            extracted[node.target.id] = ast.literal_eval(node.value)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    extracted[target.id] = ast.literal_eval(node.value)
    return extracted


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def render_llms_txt(meta: dict[str, Any]) -> str:
    """Render root ``llms.txt`` (< 4 KB, llmstxt.org v2.1, no Optional section)."""
    v = meta["TOOL_VERSION"]
    lang_v = meta["LANG_SPEC_VERSION"]
    cli_v = meta["CLI_CONTRACT_VERSION"]
    base = meta["DOCS_BASE_URL"].rstrip("/")
    spec_file = (
        "docs/specs/02-thaicode-language-spec-v2.0.md"
        if str(lang_v).startswith("2.")
        else "docs/specs/02-thaicode-language-spec-v1.0.md"
    )
    lines = [
        f"# ThaiCode (ไทยโค้ด) v{v}",
        "",
        (
            f"> General-purpose Thai programming language (`.thc`, lang_spec v{lang_v}, "
            f"CLI Contract v{cli_v}) with 21 canonical Thai keywords, 16 core built-ins, "
            "8 Thai standard library modules (57 functions: File, JSON, BE Date, Decimal Baht, "
            "Bytes, Resource, SQLite DB, Web HTTP), and deterministic JSON diagnostics (`thc check --json`)."
        ),
        "",
        "Always load the compact context file first before writing `.thc` code, then verify every snippet with `thc check --json` (max 3 repair loops; stop immediately on Exit 70).",
        "",
        "## Core AI Context",
        f"- [Compact AI Context (Always-Load, 6-10 KB)](docs/ai/llms-compact.md): Edge-pinned rules, 21 keywords, 16 built-ins, 8 stdlib modules (57 funcs), Mini-EBNF, contrastive Python-vs-ThaiCode pairs.",
        f"- [Full AI Reference](docs/ai/llms-full.txt): Complete self-contained specification, options, CLI contract, and runnable golden examples.",
        f"- [Error Code Reference (E101-E899)](docs/ai/errors.md): Every diagnostic code, stage, exit code, and targeted fix anchor.",
        "",
        "## Language & CLI Specifications",
        f"- [ThaiCode Language Specification v{lang_v}]({spec_file}): Rust Native VM + WASM + Python LTS parity, WTT 2.0 + NFC, Per-Iteration ForStmt, Threat Model, E700-E799.",
        f"- [CLI Contract v{cli_v}](docs/specs/02-thaicode-cli-contract-spec-v1.0.md): Subcommands (`run`, `check`, `repl`, `version`, `doctor`), 8 exit codes, JSON schemas.",
        f"- [Story & Roadmap](docs/00-thaicode-story-and-roadmap.md): Big-picture architecture from v0.1 through v1.0.0 to v1.1 (Web/SQLite) and v2.0 (Rust + WASM).",
        "",
        "## Verification & Tooling",
        f"- [Conformance Suite](conformance/README.md): Language-agnostic conformance oracle (`scripts/run_conformance.py`).",
        f"- [Online Docs & Playground]({base}/): Static Thai documentation with Pagefind search and in-browser Playground (`/playground/#code=...`).",
    ]
    return "\n".join(lines) + "\n"


def render_llms_compact(meta: dict[str, Any]) -> str:
    """Render ``docs/ai/llms-compact.md`` (6-10 KB, Edge-Pinning EN framing + Thai tokens)."""
    v = meta["TOOL_VERSION"]
    lang_v = meta["LANG_SPEC_VERSION"]
    kw_by_group: dict[str, list[str]] = {}
    for item in meta["KEYWORDS_META"]:
        kw_by_group.setdefault(item["group"], []).append(f"`{item['word']}`")

    lines: list[str] = [
        f"# ThaiCode v{v} Compact AI Context (lang_spec {lang_v}, CLI {meta['CLI_CONTRACT_VERSION']})",
        "",
        "## 1. PRIMACY — Hard Rules & Verification Loop",
        "- **NO Python/JS syntax:** never use `def`, `function`, `let`, `var`, `if`, `elif`, `else`, `while`, `for..in`, `return`, `and`, `or`, `not`, `True`, `False`, `None`, `print`, `#` comments, `:` block headers, or `//` floor-div (`//` = line comment).",
        "- **NO removed Thai words:** never use `ฟังก์ชัน`, `มิฉะนั้น`, `ทำซ้ำ`, `แสดงผล`, `รับค่า`.",
        "- **Blocks & Commas:** close `ถ้า`/`ขณะที่`/`สำหรับ`/`นิยาม` with `จบ`. Trailing comma allowed ONLY in `{...}` (NEVER `[]`/`()`).",
        "- **Types & Money:** `จริง != 1`, `เท็จ != 0`, `จริง + 1`->`E302`. Only `ว่าง`/`เท็จ` are falsy. NEVER pass `float` to `\"มาตรฐาน/เงินบาท\"` (pass strings `\"19.50\"`).",
        "- **Unicode:** ASCII `0-9` literals only (`๐-๙` only in identifier suffix like `ค่า๑`). Single `ำ` (`U+0E33`), never `\\u0E4D\\u0E32`, never `เเ`.",
        "- **Loop:** `thc check --json -- <f.thc>` -> `thc run --json --no-input --timeout 5 -- <f.thc>`. Exit `65` = fix `.thc` (<=3 tries). Exit `70`/`101` = engine bug -> **STOP**.",
        "",
        "### 21 Keywords (NFC)",
        " | ".join(
            f"**{grp}:** " + " ".join(kw_by_group.get(grp, []))
            for grp in ("module", "variable", "branch", "loop", "function", "block", "logic", "literal")
        ),
        "",
        "## 2. MIDDLE — Mini-EBNF, 10 Types, 16 Built-ins & 8 Stdlib Modules",
        "```ebnf",
        'Import := "นำเข้า" STR "เป็น" ID | "จาก" STR "นำเข้า" ID ["เป็น" ID] {"," ...} // Top-level (E255)',
        'Stmt   := "ให้" ID "=" E | (ID | E "[" E "]") "=" E | "คืนค่า" [E] | "หยุด" | "ข้าม"',
        'Block  := "ถ้า" E NL B {"หรือถ้า" E NL B} ["ไม่งั้น" NL B] "จบ" | "ขณะที่" E NL B "จบ"',
        '        | "สำหรับ" ID "=" E "ถึง" E NL B "จบ" | "นิยาม" ID "(" [ID {"," ID}] ")" NL B "จบ"',
        'Prec   := หรือ < และ < ไม่ < (== != < > <= >= non-assoc) < (+ -) < (* / %) < (** right) < (() [] .)',
        "```",
        "- **10 Types (`ชนิด(v)`):** " + ", ".join(f"`{t['name']}`" for t in meta["TYPES_META"]) + ". `%` = floored mod; float overflow->`E302`; `-0.0`->`0.0`; `สำหรับ` binds fresh frame per iteration; strings immutable & code-point indexed; `ThaiDict` ordered, `_BoolKey`, rejects `NaN`/mutable keys; module exports exclude `_private` and are read-only (`E205`).",
        "",
        "### 16 Core Built-ins",
        "; ".join(f"`{b['sig']}`" for b in meta["BUILTINS_META"]),
        "",
        "### 8 Thai Stdlib Modules (`context_index.json` for full v1.1 opts)",
    ]
    for mod in meta["STDLIB_MODULES_META"]:
        fn_parts = [f"`{fn['name']}`" for fn in mod["functions"]]
        lines.append(f"- **`\"{mod['module']}\"`**: " + ", ".join(fn_parts))

    lines.extend(
        [
            "",
            "### Exit Codes & Errors (`docs/ai/errors.md`)",
            "- Exits: " + " | ".join(f"`{e['code']}` {e['stage']}" for e in meta["EXIT_CODES_META"]),
            "- Exit `65` codes: `E101-104` lex, `E201-205` parse, `E251-255` resolve, `E301-307` runtime, `E401-407` import, `E501-599` stdlib, `E600-699` tooling, `E700-799` Rust/WASM/LSP/DAP/MCP, `E800-899` pkg/bilingual/agent/crypto.",
            "",
            "## 3. RECENCY — Contrastive Pitfalls & Golden Example",
            "| Rule | WRONG (Error) | RIGHT (`.thc`) |",
            "| :--- | :--- | :--- |",
        ]
    )
    def _format_table_code(snippet: str) -> str:
        code_lines = [ln.rstrip().replace("|", "\\|") for ln in snippet.strip("\n").splitlines()]
        return "<br>".join(f"`{ln}`" for ln in code_lines)

    for pair in meta["CONTRASTIVE_PAIRS"]:
        bad_cell = _format_table_code(pair["bad"])
        good_cell = _format_table_code(pair["good"])
        lines.append(f"| {pair['title']} | {bad_cell} (`{pair['expected_bad_code']}`) | {good_cell} |")

    g0 = meta["GOLDEN_EXAMPLES"][0]
    lines.extend(
        [
            "",
            f"### Runnable Example — {g0['title']}",
            "```thaicode",
            g0["code"].rstrip("\n"),
            "```",
        ]
    )
    return "\n".join(lines) + "\n"


DIAGNOSTICS_PATH = REPO_ROOT / "src" / "thaicode" / "diagnostics.py"

# Canonical v2.0.0 error catalog (E700-E799), 1:1 aligned with rust/crates/tc-core/src/error.rs
V20_ERROR_DESCRIPTIONS: tuple[tuple[str, str, int, str, str], ...] = (
    ("E701", "runtime", 124, "ใช้งบเชื้อเพลิง (--max-fuel) ที่กำหนดไว้ล่วงหน้าจนหมด", "เพิ่มค่า --max-fuel หรือลดจำนวนรอบการคำนวณ"),
    ("E702", "runtime", 70, "หน่วยความจำฮีปของ Rust VM เกินขีดจำกัดความปลอดภัย (Heap OOM Cap)", "ลดขนาดโครงสร้างข้อมูลในหน่วยความจำหรือแบ่งประมวลผลเป็นช่วง"),
    ("E703", "runtime", 70, "ตรวจพบความผิดปกติภายในไบต์โค้ดหรือสถานะ VM (Internal Bytecode Guard)", "หยุดทันทีและรายงานบั๊กพร้อมไฟล์ตัวอย่าง (Exit 70)"),
    ("E720", "plugin", 65, "โครงสร้างไฟล์ปลั๊กอิน WASM/WIT ไม่ถูกต้องหรือขาดฟังก์ชันส่งออกที่จำเป็น", "ตรวจสอบความถูกต้องของไฟล์ .wasm และสัญญา thaicode-plugin.wit"),
    ("E721", "plugin", 124, "ปลั๊กอินทำงานเกินกำหนดเวลาและถูกตัดโดย Epoch Interruption", "ตรวจสอบลูปไม่รู้จบภายในปลั๊กอิน (รวมฟังก์ชัน start และ alloc)"),
    ("E722", "plugin", 70, "ปลั๊กอินใช้หน่วยความจำเกินขีดจำกัด StoreLimits (OOM Contained)", "ลดขนาดหน่วยความจำที่ปลั๊กอินร้องขอให้อยู่ภายใต้เพดานแซนด์บ็อกซ์"),
    ("E723", "plugin", 124, "ปลั๊กอินใช้งบเชื้อเพลิง (Fuel) เกินขีดจำกัดที่กำหนด", "ลดความซับซ้อนการคำนวณภายในปลั๊กอิน"),
    ("E724", "plugin", 65, "ปลั๊กอินร้องขอสิทธิ์นำเข้า (Import Capability) ที่ไม่ได้รับอนุญาต", "ใช้เฉพาะ host capability ที่ได้รับอนุญาตตามนโยบาย Default-Deny"),
    ("E725", "plugin", 70, "ช่องทางสำรอง Subprocess JSON-RPC ของปลั๊กอินล้มเหลว", "ตรวจสอบโพรเซสปลั๊กอินภายนอกและสคีมา JSON-RPC"),
    ("E740", "runtime", 65, "งานย่อยในขอบเขตพร้อมกันถูกยกเลิก (TaskScope Cancelled)", "จัดการสถานะยกเลิกงานและปล่อยทรัพยากรอย่างเรียบร้อย"),
    ("E741", "runtime", 65, "เกิดข้อผิดพลาดกลุ่มในงานพร้อมกัน (ErrorGroup)", "ตรวจสอบข้อผิดพลาดย่อยทุกตัวที่เกิดขึ้นภายใน เปิดขอบเขตงาน"),
    ("E742", "runtime", 65, "อ้างอิงงานย่อยหลุดออกนอกขอบเขต เปิดขอบเขตงาน (Task Escape Scope)", "ใช้งานและรอผลของงานย่อยทั้งหมดภายในบล็อก เปิดขอบเขตงาน เท่านั้น"),
    ("E743", "runtime", 65, "จำนวนงานพร้อมกันเกินขีดจำกัดความปลอดภัยของขอบเขตงาน", "ลดจำนวนงานที่แตกพร้อมกันหรือจำกัดความขนาน"),
    ("E744", "platform", 65, "ฟีเจอร์การทำงานพร้อมกันบางส่วนไม่รองรับบนแพลตฟอร์มนี้", "ใช้การทำงานแบบลำดับหรือรันบน Native Rust Runtime"),
    ("E760", "protocol", 65, "คำขอโปรโตคอล LSP/DAP/MCP ไม่ถูกต้องหรือไม่สอดคล้องสถานะวงจรชีวิต", "ตรวจสอบลำดับ initialize และรูปแบบ JSON-RPC / Content-Length"),
    ("E761", "protocol", 65, "คำขอ MCP ถูกละเมิดนโยบายเส้นทางหรือสิทธิ์ (PermissionPolicy Denied)", "ใช้เส้นทางสัมพัทธ์ภายในรากโปรเจกต์ที่ได้รับอนุญาตเท่านั้น"),
    ("E762", "protocol", 65, "คำสั่งประเมินค่าใน DAP มีผลข้างเคียง (Read-Only Inspection IR Denied)", "ใช้เฉพาะนิพจน์อ่านค่าแบบไม่มีผลข้างเคียงในแผง Watch/Evaluate ของ DAP"),
    ("E763", "protocol", 65, "เครื่องมือ MCP thaicode_run ถูกปิดใช้งาน (โหมดอ่านอย่างเดียว --readonly)", "เปิดสิทธิ์รันด้วยแฟล็ก --allow-exec อย่างตั้งใจเฉพาะในสภาพแวดล้อมที่เชื่อถือได้"),
    ("E780", "registry", 65, "ชื่อแพ็กเกจรีจิสทรีไม่ถูกต้องตามกฎ Unicode Security (Static Registry Name)", "ใช้ชื่อแพ็กเกจ NFC ที่ปลอดภัย ปราศจากอักขระควบคุมหรือการผสมสคริปต์ต้องห้าม"),
    ("E781", "registry", 70, "ลายเซ็นดิจิทัลหรือแฮช SHA-256 ของแพ็กเกจไม่ผ่านการตรวจสอบ (Integrity Error)", "ปฏิเสธการติดตั้งและตรวจสอบลายเซ็น Minisign/Sigstore ของแหล่งที่มา"),
    ("E782", "engine", 71, "ไม่พบเอนจินสำรอง Python LTS ที่ร้องขอผ่าน --engine=python หรือ thc engine pin", "ติดตั้งหรือตั้งค่า Python 3.14+/3.15 และ PYTHONPATH ให้พร้อม หรือสลับกลับด้วย thc engine unpin"),
    ("E783", "registry", 65, "การตั้งค่าปักหมุดเอนจิน (thc engine pin) หรือรีจิสทรีไม่ถูกต้อง", "ระบุค่าเอนจินที่รองรับ (rust หรือ python) และตรวจสอบสิทธิ์เขียนไฟล์ตั้งค่า"),
)

# Canonical v2.1.0 error catalog (E800-E899), 1:1 aligned with diagnostics.py & tc-core/src/error.rs
V21_ERROR_DESCRIPTIONS: tuple[tuple[str, str, int, str, str], ...] = (
    ("E800", "pkg_lock", 65, "โครงสร้างหรือรุ่นของ thaicode.lock v1.0 ไม่ถูกต้อง", "ตรวจสอบฟิลด์บังคับ lock-version = \"1.0\", [registry], และ [[package]] ใน thaicode.lock"),
    ("E801", "pkg_lock", 65, "ละเมิดโหมด --frozen/--locked ของ thaicode.lock", "อัปเดตและล็อกไฟล์ thaicode.lock ด้วย thc pkg lock ก่อนรันใน CI"),
    ("E802", "pkg_lock", 65, "ชื่อแพ็กเกจละเมิดกฎ Unicode NFC / UTS #39 หรือพบอักขระสับสน", "ใช้ชื่อแพ็กเกจ @namespace/name แบบ NFC สคริปต์เดียว ปราศจาก BiDi/Cf หรือการปลอมสับสน"),
    ("E803", "pkg_lock", 65, "เมทาดาต้า TUF-lite ไม่ผ่านเกณฑ์ป้องกัน Rollback/Freeze/Mix-and-Match", "ตรวจสอบ meta-version, expires-at และ snapshot-sha256 จากแหล่งที่ลงนามถูกต้อง"),
    ("E804", "pkg_lock", 65, "แหล่งที่มาแพ็กเกจไม่ปลอดภัย (Git ไม่ใช่ 40-char SHA หรือ fingerprint เปลี่ยน)", "ตรึง commit-id เป็นแฮช SHA 40 ตัวอักษรเต็ม และตรวจสอบก่อนใช้ --allow-fork-replace"),
    ("E805", "pkg_lock", 65, "การดาวน์โหลดแพ็กเกจละเมิดโหมด --offline, HTTPS หรือขนาดเกิน size ที่ลงนาม", "ตรวจสอบนโยบายเครือข่าย HTTPS หรือใช้แคชออฟไลน์ที่ยืนยันแฮชแล้ว"),
    ("E806", "pkg_lock", 70, "ลายเซ็น Minisign ED (prehashed) หรือ archive-sha256 หรือ trusted-comment ไม่ผ่าน", "ปฏิเสธอาร์ไคฟ์ทันทีและตรวจลายเซ็นด้วย Root Public Key แบบ out-of-band"),
    ("E807", "pkg_lock", 70, "ตรวจพบรายการต้องห้ามระหว่างคลายอาร์ไคฟ์แบบ Fail-Closed (Symlink/Hardlink/Traversal/ชนชื่อ)", "ปฏิเสธแพ็กเกจและรายงานปัญหาความปลอดภัยของอาร์ไคฟ์ต้นทาง"),
    ("E808", "pkg_lock", 70, "ค่า tree-sha256 หลังคลายอาร์ไคฟ์ไม่ตรงหรือการย้ายเข้า Local CAS แบบอะตอมล้มเหลว", "ปฏิเสธการติดตั้งและตรวจความสมบูรณ์ของไฟล์ทั้งหมดด้วย thc pkg verify"),
    ("E809", "pkg_lock", 65, "ปฏิเสธแพ็กเกจที่พยายามรันสคริปต์หลังติดตั้ง (build-policy != \"none\")", "แพ็กเกจ ThaiCode v2.1 บังคับ build-policy = \"none\" โดยห้ามรันสคริปต์อัตโนมัติ"),
    ("E820", "bilingual_ir", 65, "รูปแบบผลลัพธ์ --format ไม่รองรับหรือเกินเพดานความปลอดภัย SARIF 2.1.0", "ใช้รูปแบบ json หรือ sarif และคุมขนาดผลลัพธ์ไม่เกิน 10 MB / 25,000 รายการ"),
    ("E821", "bilingual_ir", 70, "ตรวจพบความคลาดเคลื่อนของขอบเขต Extended Grapheme Cluster ระหว่างคำนวณ Inlay Hint", "หยุดและรายงานบั๊กพร้อมซอร์สโค้ดที่มีสระ/วรรณยุกต์ไทยหรืออีโมจินอก BMP"),
    ("E822", "bilingual_ir", 65, "เอกสารเปลี่ยนรุ่นระหว่างประมวลผล Inlay Hint หรือ Canonical AST", "ส่งคำขอใหม่ด้วยรุ่นเอกสารล่าสุด (LSP ContentModified)"),
    ("E840", "agent_mcp", 70, "แฮช SHA-256 ของนิยามเครื่องมือ MCP ไม่ตรงกับค่าที่ปักหมุด (Tool Pinning Mismatch)", "หยุดการเชื่อมต่อทันทีเพื่อป้องกันการสับเปลี่ยนสคีมาเครื่องมือ (Tool Rug-Pull)"),
    ("E841", "agent_mcp", 65, "พารามิเตอร์คำขอ MCP ละเมิด JSON Schema 2020-12 (additionalProperties: false)", "ส่งเฉพาะฟิลด์ที่กำหนดไว้ใน inputSchema ของเครื่องมือเท่านั้น"),
    ("E842", "agent_mcp", 65, "Opaque Handle ของเซสชัน DAP Read-Only ไม่ถูกต้องหรือหมดอายุ", "สร้างเซสชันตรวจค่าแบบอ่านอย่างเดียวใหม่ผ่าน Opaque Handle UUIDv4"),
    ("E843", "agent_mcp", 65, "เซสชันเอเจนต์เกินเพดานงบประมาณอะตอม (Lyapunov Budget Cap)", "ลดจำนวนคำสั่ง/เชื้อเพลิง/ขนาดข้อมูล หรือเปิดเซสชันใหม่ภายใต้ขอบเขตที่อนุมัติ"),
    ("E860", "crypto_wit", 65, "สัญญา WIT ไม่ตรงรุ่น lockstep หรือไม่ผ่านการตรวจสคีมา", "ตรวจสอบรุ่น thaicode-plugin.wit / thaicode-crypto.wit ให้ตรงรุ่นเอนจิน"),
    ("E861", "crypto_wit", 65, "โครงสร้างซองเข้ารหัส (Sealed Envelope) ไม่ถูกต้องหรือ AAD เกินขนาดสูงสุด", "ใช้ซองปิดผนึกมาตรฐานโดยไม่ระบุ nonce ดิบเองและคุมขนาด AAD ตามสัญญา"),
    ("E862", "crypto_wit", 70, "การตรวจลายเซ็นแบบเข้มงวด (verify_strict) ไม่ผ่าน", "ปฏิเสธลายเซ็นที่ไม่สมบูรณ์หรือมีคุณสมบัติ malleable และตรวจแหล่งที่มา"),
)


def _extract_extended_error_templates() -> tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]]]:
    """Extract v1.1 (`E510-E591`) and v1.2 (`E601-E684`) templates via AST without runtime import."""
    source = DIAGNOSTICS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(DIAGNOSTICS_PATH))
    v11: dict[str, tuple[str, str]] = {}
    v12: dict[str, tuple[str, str]] = {}
    for node in tree.body:
        name: str | None = None
        value: ast.expr | None = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name, value = node.target.id, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name, value = node.targets[0].id, node.value
        if name == "STDLIB_V11_ERROR_TEMPLATES" and value is not None:
            v11 = ast.literal_eval(value)
        elif name == "V12_ERROR_TEMPLATES" and value is not None:
            v12 = ast.literal_eval(value)
    return v11, v12


def _v12_stage_and_exit(code: str) -> tuple[str, int]:
    num = int(code[1:])
    if 600 <= num <= 619:
        stage = "modlock"
    elif 620 <= num <= 639:
        stage = "unicode"
    elif 640 <= num <= 649:
        stage = "fmt"
    elif 650 <= num <= 659:
        stage = "test"
    elif 660 <= num <= 679:
        stage = "migrate"
    else:
        stage = "doctest"
    if code in ("E640", "E641"):
        return stage, 70
    if code == "E655":
        return stage, 71
    if code == "E653":
        return stage, 101
    return stage, 65


def render_errors_md(meta: dict[str, Any]) -> str:
    """Render anchored ``docs/ai/errors.md`` covering all active E101-E899 + CLI codes."""
    v11_templates, v12_templates = _extract_extended_error_templates()
    v11_codes = sorted(v11_templates.keys())
    v12_codes = sorted(v12_templates.keys())
    v20_codes = [row[0] for row in V20_ERROR_DESCRIPTIONS]
    v21_codes = [row[0] for row in V21_ERROR_DESCRIPTIONS]

    lines: list[str] = [
        f"# ThaiCode v{meta['TOOL_VERSION']} Diagnostic & Error Reference (`E101–E899`)",
        "",
        f"> Canonical anchored reference generated from `src/thaicode/spec_metadata.py`, `src/thaicode/diagnostics.py`, and `rust/crates/tc-core/src/error.rs` (lang_spec `{meta['LANG_SPEC_VERSION']}`, CLI Contract `{meta['CLI_CONTRACT_VERSION']}`).",
        "",
        "## Quick Index",
        "- **Lexer (`E101–E104`, Exit `65`):** " + ", ".join(f"[`{e['code']}`](#{e['code'].lower()})" for e in meta["ERROR_CODES_META"] if e["stage"] == "lexer"),
        "- **Parser (`E201–E205`, Exit `65`):** " + ", ".join(f"[`{e['code']}`](#{e['code'].lower()})" for e in meta["ERROR_CODES_META"] if e["stage"] == "parser"),
        "- **Resolver (`E251–E255`, Exit `65`):** " + ", ".join(f"[`{e['code']}`](#{e['code'].lower()})" for e in meta["ERROR_CODES_META"] if e["stage"] == "resolver"),
        "- **Runtime (`E301–E307`, Exit `65`):** " + ", ".join(f"[`{e['code']}`](#{e['code'].lower()})" for e in meta["ERROR_CODES_META"] if e["stage"] == "runtime"),
        "- **Import (`E401–E407`, Exit `65`):** " + ", ".join(f"[`{e['code']}`](#{e['code'].lower()})" for e in meta["ERROR_CODES_META"] if e["stage"] == "import"),
        "- **Stdlib Core (`E501–E507`, Exit `65`):** " + ", ".join(f"[`{e['code']}`](#{e['code'].lower()})" for e in meta["ERROR_CODES_META"] if e["stage"] == "stdlib"),
        "- **Stdlib Extended v1.1 (`E510–E591`, Exit `65`):** " + ", ".join(f"[`{c}`](#{c.lower()})" for c in v11_codes),
        "- **Tooling / Modules / Unicode 17 v1.2 (`E601–E684`, Exit `65`/`70`/`71`/`101`):** " + ", ".join(f"[`{c}`](#{c.lower()})" for c in v12_codes),
        "- **Rust VM / Wasmtime / Concurrency / LSP-DAP-MCP / Registry v2.0 (`E701–E783`, Exit `65`/`70`/`71`/`124`):** " + ", ".join(f"[`{c}`](#{c.lower()})" for c in v20_codes),
        "- **Package Lock / Bilingual IR / Agent MCP / Crypto WIT v2.1 (`E800–E862`, Exit `65`/`70`):** " + ", ".join(f"[`{c}`](#{c.lower()})" for c in v21_codes),
        "",
        "---",
        "",
    ]
    for err in meta["ERROR_CODES_META"]:
        code = str(err["code"])
        anchor = code.lower()
        lines.extend(
            [
                f'<a id="{anchor}"></a>',
                f"## {code}",
                f"- **Stage:** `{err['stage']}` | **Exit Code:** `{err['exit_code']}`",
                f"- **Cause:** {err['summary']}",
                f"- **How to Fix:** {err['fix']}",
                "",
            ]
        )

    for code in v11_codes:
        msg_tpl, fix_txt = v11_templates[code]
        summary = msg_tpl.replace(" ({reason_th})", "")
        lines.extend(
            [
                f'<a id="{code.lower()}"></a>',
                f"## {code}",
                "- **Stage:** `stdlib` | **Exit Code:** `65`",
                f"- **Cause:** {summary}",
                f"- **How to Fix:** {fix_txt}",
                "",
            ]
        )

    for code in v12_codes:
        msg_tpl, fix_txt = v12_templates[code]
        stage, exit_code = _v12_stage_and_exit(code)
        summary = msg_tpl.replace(" ({reason_th})", "")
        lines.extend(
            [
                f'<a id="{code.lower()}"></a>',
                f"## {code}",
                f"- **Stage:** `{stage}` | **Exit Code:** `{exit_code}`",
                f"- **Cause:** {summary}",
                f"- **How to Fix:** {fix_txt}",
                "",
            ]
        )

    for code, stage, exit_code, summary, fix_txt in V20_ERROR_DESCRIPTIONS:
        lines.extend(
            [
                f'<a id="{code.lower()}"></a>',
                f"## {code}",
                f"- **Stage:** `{stage}` | **Exit Code:** `{exit_code}`",
                f"- **Cause:** {summary}",
                f"- **How to Fix:** {fix_txt}",
                "",
            ]
        )

    for code, stage, exit_code, summary, fix_txt in V21_ERROR_DESCRIPTIONS:
        lines.extend(
            [
                f'<a id="{code.lower()}"></a>',
                f"## {code}",
                f"- **Stage:** `{stage}` | **Exit Code:** `{exit_code}`",
                f"- **Cause:** {summary}",
                f"- **How to Fix:** {fix_txt}",
                "",
            ]
        )

    lines.extend(
        [
            "---",
            "",
            "## CLI, I/O, OS & Internal Exit Codes",
            "| Exit Code | Stage | Meaning | Recommended Agent Action |",
            "| :---: | :--- | :--- | :--- |",
        ]
    )
    for ex in meta["EXIT_CODES_META"]:
        lines.append(
            f"| `{ex['code']}` | `{ex['stage']}` | {ex['meaning']} | {ex['agent_action']} |"
        )
    return "\n".join(lines) + "\n"


def render_llms_full(meta: dict[str, Any], compact: str, errors_md: str) -> str:
    """Render ``docs/ai/llms-full.txt`` combining compact context, all golden examples, and error reference."""
    parts = [
        compact.rstrip("\n"),
        "",
        "---",
        "",
        "## Additional Verified Golden Examples",
    ]
    for g in meta["GOLDEN_EXAMPLES"][1:]:
        parts.extend(
            [
                "",
                f"### {g['title']} (`{g['id']}`)",
                "```thaicode",
                g["code"].rstrip("\n"),
                "```",
            ]
        )
    parts.extend(["", "---", "", errors_md.rstrip("\n")])
    return "\n".join(parts) + "\n"


def render_docs_site_errors_md(meta: dict[str, Any], errors_body: str) -> str:
    """Wrap ``errors.md`` with Astro Starlight frontmatter for ``docs/site``."""
    # Strip the top H1 (Starlight renders title from frontmatter) and raw <a id="...">
    # anchors (Starlight's rehype-slug generates canonical lowercase id="e101" on ## E101,
    # so keeping manual <a id="..."> would emit duplicate DOM IDs).
    body_lines = [
        ln
        for ln in errors_body.splitlines()
        if not (ln.startswith('<a id="e') and ln.endswith('"></a>'))
    ]
    if body_lines and body_lines[0].startswith("# "):
        body_lines = body_lines[1:]
        while body_lines and not body_lines[0].strip():
            body_lines = body_lines[1:]
    frontmatter = [
        "---",
        f'title: "ดัชนีรหัสข้อผิดพลาด E101–E899 (ThaiCode v{meta["TOOL_VERSION"]})"',
        'description: "คู่มืออ้างอิงรหัสข้อผิดพลาดครบทุกช่วง E101–E899 และ Exit Codes 8 รหัสของ ThaiCode CLI Contract v1.0"',
        "---",
        "",
    ]
    return "\n".join(frontmatter + body_lines) + "\n"


def render_context_index(meta: dict[str, Any]) -> dict[str, Any]:
    """Build deterministic ``docs/ai/context_index.json`` for ``select_ai_context.py``."""
    cards: list[dict[str, Any]] = []
    module_slug_map = {
        "มาตรฐาน/ไฟล์": "std-file",
        "มาตรฐาน/JSON": "std-json",
        "มาตรฐาน/วันที่": "std-date",
        "มาตรฐาน/เงินบาท": "std-baht",
        "มาตรฐาน/ไบต์": "std-bytes",
        "มาตรฐาน/ทรัพยากร": "std-resource",
        "มาตรฐาน/ฐานข้อมูล": "std-db",
        "มาตรฐาน/เว็บ": "std-web",
    }
    requires_map = {
        "std-db": ["std-resource", "std-bytes"],
        "std-web": ["std-bytes"],
    }
    for mod in meta["STDLIB_MODULES_META"]:
        mname = str(mod["module"])
        cid = module_slug_map.get(mname, f"std-{len(cards)}")
        fn_sigs = "; ".join(str(fn["sig"]) for fn in mod["functions"])
        opt_keys: list[str] = []
        for fn in mod["functions"]:
            for ok in fn.get("opts", ()):
                if ok not in opt_keys:
                    opt_keys.append(str(ok))
        cards.append(
            {
                "id": cid,
                "symbol_th_nfc": mname,
                "sig": fn_sigs,
                "exact_keys": [mname, mname.split("/", 1)[-1]],
                "error_codes": [],
                "option_keys": opt_keys,
                "intent_tags": [mname.split("/", 1)[-1].lower()],
                "synonyms": [],
                "requires": requires_map.get(cid, []),
            }
        )
    raw_bytes = json.dumps(cards, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return {
        "schema_version": "1.1",
        "tool_version": meta["TOOL_VERSION"],
        "lang_spec_version": meta["LANG_SPEC_VERSION"],
        "unit": "utf8_bytes",
        "soft_cap_bytes": 9_400,
        "hard_cap_bytes": 10_000,
        "sha256_8": _sha256_bytes(raw_bytes)[:8],
        "default_core_ids": ["std-baht", "std-date", "std-json", "std-file"],
        "cards": cards,
    }


def build_all_outputs(meta: dict[str, Any]) -> dict[Path, bytes]:
    """Generate deterministic UTF-8 No-BOM LF byte payloads for all AI context files."""
    llms_txt = render_llms_txt(meta).encode("utf-8")
    llms_compact = render_llms_compact(meta).encode("utf-8")
    errors_md_str = render_errors_md(meta)
    errors_md = errors_md_str.encode("utf-8")
    docs_site_errors_md = render_docs_site_errors_md(meta, errors_md_str).encode("utf-8")
    context_index_bytes = (
        json.dumps(render_context_index(meta), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    llms_full = render_llms_full(
        meta,
        llms_compact.decode("utf-8"),
        errors_md_str,
    ).encode("utf-8")

    manifest_obj = {
        "schema_version": "1.1",
        "tool_version": meta["TOOL_VERSION"],
        "lang_spec_version": meta["LANG_SPEC_VERSION"],
        "cli_contract_version": meta["CLI_CONTRACT_VERSION"],
        "files": {
            "llms.txt": {
                "bytes": len(llms_txt),
                "sha256": _sha256_bytes(llms_txt),
            },
            "docs/ai/llms-compact.md": {
                "bytes": len(llms_compact),
                "sha256": _sha256_bytes(llms_compact),
            },
            "docs/ai/llms-full.txt": {
                "bytes": len(llms_full),
                "sha256": _sha256_bytes(llms_full),
            },
            "docs/ai/errors.md": {
                "bytes": len(errors_md),
                "sha256": _sha256_bytes(errors_md),
            },
            "docs/ai/context_index.json": {
                "bytes": len(context_index_bytes),
                "sha256": _sha256_bytes(context_index_bytes),
            },
            "docs/site/src/content/docs/reference/errors.md": {
                "bytes": len(docs_site_errors_md),
                "sha256": _sha256_bytes(docs_site_errors_md),
            },
        },
    }
    manifest_bytes = (
        json.dumps(manifest_obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")

    return {
        LLMS_TXT_PATH: llms_txt,
        LLMS_COMPACT_PATH: llms_compact,
        LLMS_FULL_PATH: llms_full,
        ERRORS_MD_PATH: errors_md,
        CONTEXT_INDEX_PATH: context_index_bytes,
        DOCS_SITE_ERRORS_MD_PATH: docs_site_errors_md,
        MANIFEST_PATH: manifest_bytes,
    }


def write_ai_context() -> dict[str, Any]:
    meta = extract_spec_metadata_ast()
    outputs = build_all_outputs(meta)
    for path, data in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return {
        "ok": True,
        "written": {
            str(p.relative_to(REPO_ROOT).as_posix()): len(d) for p, d in outputs.items()
        },
    }


def check_zero_drift() -> dict[str, Any]:
    """Run all 4 Zero-Drift CI gates and return structured verification report."""
    errors: list[str] = []
    meta = extract_spec_metadata_ast()

    src_path = str(REPO_ROOT / "src")
    if src_path not in sys.path:
        sys.path.insert(0, src_path)

    from thaicode.builtins import create_default_builtins
    from thaicode.cli import CLI_CONTRACT_VERSION, LANG_SPEC_VERSION, __version__, main as cli_main
    from thaicode.diagnostics import (
        IMPORT_ERROR_TEMPLATES,
        LEX_ERROR_TEMPLATES,
        PARSE_ERROR_TEMPLATES,
        RESOLVE_ERROR_TEMPLATES,
        RUNTIME_ERROR_TEMPLATES,
        STDLIB_ERROR_TEMPLATES,
    )
    from thaicode.environment import VALID_TYPE_NAMES
    from thaicode.stdlib import (
        build_stdlib_modules,
        mod_baht,
        mod_bytes,
        mod_date,
        mod_db,
        mod_file,
        mod_json,
        mod_resource,
        mod_web,
    )
    from thaicode.tokens import KEYWORDS

    # Gate 1: Exact 1:1 runtime parity
    if meta["TOOL_VERSION"] != __version__:
        errors.append(f"Gate1: TOOL_VERSION {meta['TOOL_VERSION']} != {__version__}")
    if meta["LANG_SPEC_VERSION"] != LANG_SPEC_VERSION:
        errors.append(f"Gate1: LANG_SPEC_VERSION {meta['LANG_SPEC_VERSION']} != {LANG_SPEC_VERSION}")
    if meta["CLI_CONTRACT_VERSION"] != CLI_CONTRACT_VERSION:
        errors.append(f"Gate1: CLI_CONTRACT_VERSION {meta['CLI_CONTRACT_VERSION']} != {CLI_CONTRACT_VERSION}")

    meta_kw = {item["word"] for item in meta["KEYWORDS_META"]}
    if meta_kw != set(KEYWORDS.keys()):
        errors.append(f"Gate1: KEYWORDS drift: meta={len(meta_kw)} vs runtime={len(KEYWORDS)}")

    meta_types = {item["name"] for item in meta["TYPES_META"]}
    if meta_types != set(VALID_TYPE_NAMES):
        errors.append(f"Gate1: TYPES drift: {meta_types ^ set(VALID_TYPE_NAMES)}")

    live_builtin_reg = create_default_builtins()
    live_builtins = set(live_builtin_reg.names())
    meta_builtins = {item["name"] for item in meta["BUILTINS_META"]}
    if meta_builtins != live_builtins:
        errors.append(f"Gate1: BUILTINS drift: {meta_builtins ^ live_builtins}")
    for b_item in meta["BUILTINS_META"]:
        b_name = str(b_item["name"])
        live_fn = live_builtin_reg.get(b_name)
        if live_fn is not None and live_fn.arity != b_item["arity"]:
            errors.append(
                f"Gate1: BUILTIN {b_name} arity drift: meta={b_item['arity']} vs runtime={live_fn.arity}"
            )

    with tempfile.TemporaryDirectory() as tmpdir:
        live_stdlib = build_stdlib_modules(Path(tmpdir))
    live_stdlib_opts: dict[str, dict[str, frozenset[str]]] = {
        "มาตรฐาน/ไฟล์": {
            "ตรวจเส้นทางปลอดภัย": mod_file._OPTS_SAFE_PATH,
            "มีไฟล์": frozenset(),
            "อ่านข้อความ": mod_file._OPTS_READ_TEXT,
            "เขียนข้อความ": mod_file._OPTS_WRITE_TEXT,
            "ต่อท้ายข้อความ": mod_file._OPTS_APPEND_TEXT,
        },
        "มาตรฐาน/JSON": {
            "แปลงเป็น_JSON": mod_json._OPTS_ENCODE,
            "อ่าน_JSON": mod_json._OPTS_DECODE,
            "อ่านไฟล์_JSON": mod_json._OPTS_DECODE,
            "เขียนไฟล์_JSON": mod_json._OPTS_WRITE_JSON,
        },
        "มาตรฐาน/วันที่": {
            "เวลาไทยตอนนี้": frozenset(),
            "ตรวจปีอธิกสุรทิน_พศ": frozenset(),
            "สร้างวันที่_พศ": frozenset(),
            "สร้างวันเวลา_พศ": frozenset(),
            "จัดรูปแบบวันที่ไทย": mod_date._OPTS_FORMAT_DATE,
            "อ่าน_ISO8601": frozenset(),
            "แปลงเป็น_ISO8601": frozenset(),
        },
        "มาตรฐาน/เงินบาท": {
            "แปลงเลขอารบิก": frozenset(),
            "แปลงเลขไทย": frozenset(),
            "แปลงตัวเลข": mod_baht._OPTS_PARSE_NUM,
            "เงินบาท": mod_baht._OPTS_BAHT,
            "บวก": mod_baht._OPTS_ARITH,
            "ลบ": mod_baht._OPTS_ARITH,
            "คูณ": mod_baht._OPTS_ARITH,
            "คำนวณภาษี_VAT": mod_baht._OPTS_VAT,
            "แบ่งเงินบาท": mod_baht._OPTS_SPLIT,
        },
        "มาตรฐาน/ไบต์": {
            "จากข้อความ": frozenset(),
            "เป็นข้อความ": frozenset(),
            "จากรายการ": frozenset(),
            "เป็นรายการ": frozenset(),
            "จากฐานสิบหก": frozenset(),
            "เป็นฐานสิบหก": frozenset(),
            "จากฐานหกสิบสี่": mod_bytes._OPTS_B64,
            "เป็นฐานหกสิบสี่": mod_bytes._OPTS_B64,
            "ต่อ": frozenset(),
            "สร้างตัวสร้างไบต์": frozenset(),
            "ตัวถอดรหัสสตรีม": frozenset(),
        },
        "มาตรฐาน/ทรัพยากร": {
            "สร้าง": mod_resource._OPTS_CREATE,
            "ใช้ทรัพยากร": frozenset(),
            "เปิดขอบเขต": frozenset(),
            "ปิด": mod_resource._OPTS_CLOSE,
            "สถานะ": frozenset(),
            "ยังไม่ปิด": frozenset(),
        },
        "มาตรฐาน/ฐานข้อมูล": {
            "เปิด": mod_db._OPTS_OPEN,
            "ปิด": mod_db._OPTS_CLOSE,
            "คำสั่ง": frozenset(),
            "สอบถาม": frozenset(),
            "สอบถามแถวเดียว": frozenset(),
            "ทำในทรานแซกชัน": frozenset(),
            "สำรองฐานข้อมูล": frozenset(),
            "ตรวจความสมบูรณ์": frozenset(),
            "สร้างคีย์เรียงไทย": mod_db._OPTS_THAI_KEY,
            "สร้างคีย์ตัวเลขแม่นยำ": frozenset(),
            "โหมดบันทึก": frozenset(),
        },
        "มาตรฐาน/เว็บ": {
            "ส่งคำขอ": mod_web._OPTS_REQ,
            "ดึงข้อมูล": mod_web._OPTS_REQ,
            "ส่งข้อมูล": mod_web._OPTS_REQ,
            "เริ่มเซิร์ฟเวอร์": mod_web._OPTS_SERVER,
        },
    }
    meta_mod_names = {item["module"] for item in meta["STDLIB_MODULES_META"]}
    if meta_mod_names != set(live_stdlib.keys()):
        errors.append(f"Gate1: STDLIB modules drift: {meta_mod_names ^ set(live_stdlib.keys())}")
    for mod_entry in meta["STDLIB_MODULES_META"]:
        mname = mod_entry["module"]
        if mname in live_stdlib:
            meta_fns = {fn["name"] for fn in mod_entry["functions"]}
            live_fns = set(live_stdlib[mname].exports.keys())
            if meta_fns != live_fns:
                errors.append(f"Gate1: STDLIB {mname} functions drift: {meta_fns ^ live_fns}")
            mod_opts_map = live_stdlib_opts.get(mname, {})
            if set(mod_opts_map.keys()) != live_fns:
                errors.append(f"Gate1: STDLIB {mname} opts verification map incomplete")
            for fn in mod_entry["functions"]:
                fname = str(fn["name"])
                if fname in mod_opts_map:
                    meta_opts = set(fn["opts"])
                    live_opts = set(mod_opts_map[fname])
                    if meta_opts != live_opts:
                        errors.append(
                            f"Gate1: STDLIB {mname}.{fname} opts drift: meta={sorted(meta_opts)} vs runtime={sorted(live_opts)}"
                        )

    live_errors = (
        set(LEX_ERROR_TEMPLATES)
        | set(PARSE_ERROR_TEMPLATES)
        | set(RESOLVE_ERROR_TEMPLATES)
        | set(RUNTIME_ERROR_TEMPLATES)
        | set(IMPORT_ERROR_TEMPLATES)
        | set(STDLIB_ERROR_TEMPLATES)
    )
    meta_errors = {item["code"] for item in meta["ERROR_CODES_META"]}
    if meta_errors != live_errors:
        errors.append(f"Gate1: ERROR_CODES drift: {meta_errors ^ live_errors}")

    # Gate 2: Deterministic byte-for-byte parity & size caps
    expected_outputs = build_all_outputs(meta)
    llms_size = len(expected_outputs[LLMS_TXT_PATH])
    compact_size = len(expected_outputs[LLMS_COMPACT_PATH])
    if llms_size > MAX_LLMS_TXT_BYTES:
        errors.append(f"Gate2: llms.txt exceeds 4 KB limit ({llms_size} bytes)")
    if not (MIN_COMPACT_BYTES <= compact_size <= MAX_COMPACT_BYTES):
        errors.append(
            f"Gate2: llms-compact.md outside target range {MIN_COMPACT_BYTES}-{MAX_COMPACT_BYTES} ({compact_size} bytes)"
        )
    for path, exp_bytes in expected_outputs.items():
        rel = path.relative_to(REPO_ROOT).as_posix()
        if not path.is_file():
            errors.append(f"Gate2: missing generated file {rel}")
            continue
        actual_bytes = path.read_bytes()
        if actual_bytes.startswith(b"\xef\xbb\xbf"):
            errors.append(f"Gate2: unexpected UTF-8 BOM in {rel}")
        if b"\r\n" in actual_bytes:
            errors.append(f"Gate2: CRLF found in {rel} (must be LF)")
        if actual_bytes != exp_bytes:
            errors.append(f"Gate2: drift detected in {rel} (re-run scripts/build_ai_context.py)")

    # Gate 3: Golden snippets pass check+run (ok:true), Contrastive bad snippets fail with exact E-code
    def _cli_json(mode: str, code_src: str) -> tuple[int, dict[str, Any]]:
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        rc = cli_main(
            [mode, "--json", "-c", code_src],
            stdin=io.StringIO(""),
            stdout=out_buf,
            stderr=err_buf,
            environ={},
        )
        return rc, json.loads(out_buf.getvalue())

    for g in meta["GOLDEN_EXAMPLES"]:
        rc_c, pay_c = _cli_json("check", g["code"])
        if rc_c != 0 or not pay_c.get("ok"):
            errors.append(f"Gate3: golden {g['id']} failed check: {pay_c}")
        rc_r, pay_r = _cli_json("run", g["code"])
        if rc_r != 0 or not pay_r.get("ok"):
            errors.append(f"Gate3: golden {g['id']} failed run: {pay_r}")

    for idx, pair in enumerate(meta["CONTRASTIVE_PAIRS"]):
        rc_b, pay_b = _cli_json("run", pair["bad"])
        diags = pay_b.get("diagnostics", [])
        got_code = diags[0]["code"] if diags else None
        if rc_b != 65 or got_code != pair["expected_bad_code"]:
            errors.append(
                f"Gate3: contrastive[{idx}] bad expected {pair['expected_bad_code']} (rc 65), got {got_code} (rc {rc_b})"
            )
        rc_g, pay_g = _cli_json("run", pair["good"])
        if rc_g != 0 or not pay_g.get("ok"):
            errors.append(f"Gate3: contrastive[{idx}] good failed run: {pay_g}")

    # Gate 4: Every active E101-E899 anchor exists in docs/ai/errors.md and clean H2 slug exists in docs/site/.../reference/errors.md
    from thaicode.diagnostics import V21_ERROR_META, V21_ERROR_TEMPLATES, default_doc_ref_for_code

    errors_text = expected_outputs[ERRORS_MD_PATH].decode("utf-8")
    site_errors_text = expected_outputs[DOCS_SITE_ERRORS_MD_PATH].decode("utf-8")
    v11_templates, v12_templates = _extract_extended_error_templates()
    v21_desc_codes = [row[0] for row in V21_ERROR_DESCRIPTIONS]
    if set(v21_desc_codes) != set(V21_ERROR_TEMPLATES.keys()) or set(v21_desc_codes) != set(V21_ERROR_META.keys()):
        errors.append("Gate4: V21_ERROR_DESCRIPTIONS drift vs diagnostics.py V21_ERROR_TEMPLATES/V21_ERROR_META")
    for code, _stage, exit_code, _summary, _fix in V21_ERROR_DESCRIPTIONS:
        if code in V21_ERROR_META and int(V21_ERROR_META[code]["exit_code"]) != exit_code:
            errors.append(f"Gate4: V21 exit_code drift for {code}")
    all_active_codes = (
        [str(err["code"]) for err in meta["ERROR_CODES_META"]]
        + sorted(v11_templates.keys())
        + sorted(v12_templates.keys())
        + [row[0] for row in V20_ERROR_DESCRIPTIONS]
        + v21_desc_codes
    )
    for code in all_active_codes:
        anchor = f'<a id="{code.lower()}"></a>'
        heading = f"## {code}"
        expected_doc_ref = f"docs/ai/errors.md#{code.lower()}"
        actual_doc_ref = default_doc_ref_for_code(code)
        if actual_doc_ref != expected_doc_ref:
            errors.append(f"Gate4: doc_ref mismatch for {code}: {actual_doc_ref!r} != {expected_doc_ref!r}")
        if anchor not in errors_text:
            errors.append(f"Gate4: missing anchor {anchor} in docs/ai/errors.md")
        if heading not in site_errors_text:
            errors.append(f"Gate4: missing heading {heading} in docs/site/src/content/docs/reference/errors.md")
        if anchor in site_errors_text:
            errors.append(f"Gate4: duplicate raw anchor {anchor} in docs/site/src/content/docs/reference/errors.md")

    # Gate 4b: Formal EBNF grammar exists, UTF-8 No-BOM LF, and covers all 21 locked NFC keywords
    if not EBNF_PATH.is_file():
        errors.append("Gate4: missing formal grammar docs/ai/thaicode.ebnf")
    else:
        ebnf_bytes = EBNF_PATH.read_bytes()
        if ebnf_bytes.startswith(b"\xef\xbb\xbf") or b"\r\n" in ebnf_bytes:
            errors.append("Gate4: docs/ai/thaicode.ebnf must be UTF-8 No-BOM LF")
        ebnf_text = ebnf_bytes.decode("utf-8")
        for kw_item in meta["KEYWORDS_META"]:
            kw = str(kw_item["word"])
            if f'"{kw}"' not in ebnf_text:
                errors.append(f"Gate4: keyword {kw!r} missing from docs/ai/thaicode.ebnf")

    return {
        "ok": len(errors) == 0,
        "llms_txt_bytes": llms_size,
        "llms_compact_bytes": compact_size,
        "keywords": len(meta_kw),
        "builtins": len(meta_builtins),
        "stdlib_modules": len(meta_mod_names),
        "error_codes": len(meta_errors),
        "golden_checked": len(meta["GOLDEN_EXAMPLES"]),
        "contrastive_checked": len(meta["CONTRASTIVE_PAIRS"]),
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ThaiCode v1.0 Zero-Drift AI Context Builder")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify all 4 Zero-Drift CI gates without modifying files",
    )
    args = parser.parse_args(argv)
    if args.check:
        report = check_zero_drift()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    report = write_ai_context()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
