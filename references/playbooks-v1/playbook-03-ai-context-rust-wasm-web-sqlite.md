# Playbook 03: คู่มือบริบท AI, สะพานย้ายสู่ Rust/WASM และคลังเว็บ/ฐานข้อมูล Zero-Dependency (`v1.0.0` → `v2.0.0`)

> **แหล่งสกัด:** `research/v1.0.0/DR-THC-V1-08`, `DR-THC-V1-09`, `DR-THC-V1-10` (เทียบโค้ดจริง `v0.9.0` และ `07-family-thaicode`, อัปเดต `2026-12-25`)
> **การใช้งาน:** โหลดเมื่อลงมือทำ `v1.0.0` ด่าน `W1`–`W3` และวางสถาปัตยกรรม `v1.0.2`, `v1.1.0`, `v2.0.0`

---

## 1. คู่มือบริบทสำหรับ AI และการผลิตโค้ดแม่นยำ (`V1-08`)

- **หลักประหยัดโทเคน & Edge-Pinning:** ภาษาไทยกินโทเคนมากกว่าอังกฤษ `1.94×–8.14×` → ใช้กรอบคำอธิบายภาษาอังกฤษสั้น คงภาษาไทยเฉพาะ 21 คำสงวน / 16 ฟังก์ชัน / 4 โมดูล / โค้ด `.thc` จริง (ลดโทเคน `36.3%–65.8%`) แบ่งบริบท 3 ชั้น:
  1. `llms.txt` (`<4 KB`, ตาม `llmstxt.org v2.1`, UTF-8 No-BOM, ไม่ใช้หมวด `Optional`)
  2. `docs/ai/llms-compact.md` (`6–10 KB`, **Always-Loaded Passive Context** จัดวางแบบ **Edge-Pinning**: Primacy 15–20% กฎห้ามคำสงวน Python + 21 คำสงวน + `thc check --json` / Middle 60–70% 16 ฟังก์ชัน + 4 โมดูล + Mini-EBNF / Recency 15–20% คู่เทียบผิด-ถูก Python vs `.thc` + ตัวอย่างรันผ่าน)
  3. `docs/ai/llms-full.txt` + `docs/ai/errors.md` + `docs/ai/context_index.json` + เมล็ดตัวอย่างทองคำและคู่ผิด-ถูก (ดึงต้นแบบจากคลัง `55` ข้อของ `07-family-thaicode/examples/` โดยตรง!)
- **ลูปสร้างโค้ดหลัก:** `Generate -> thc check --json -> Targeted Repair` (`MAX_ITERS=3` + Stall Detector) — **ไม่ใช้** Constrained Decoding (GCD/XGrammar) เพราะขัด Zero-Dependency และลดคุณภาพการให้เหตุผล
- **Zero-Drift SSOT (`v1.0.0 W3`):**
  - สร้าง `src/thaicode/spec_metadata.py` (literal ล้วนของ 21 คำสงวน, 16 ฟังก์ชัน, 4 โมดูล, 35 รหัส `E101–E507`) ให้ `scripts/build_ai_context.py` สกัดผ่าน `ast.parse`/`literal_eval` แบบไร้ Side Effect (LF + `sort_keys=True` + SHA-256)
  - เพิ่ม `tests/test_ai_context_drift.py` ตรวจ 4 ด่าน (จำนวนตรงซอร์ส, Golden ผ่าน `ok:true`, Contrastive ตกตรงรหัส, `doc_ref` มี Anchor จริงใน `docs/ai/errors.md`)
  - เพิ่ม `hint` แมพคำสงวน Python → ไทยใน Lexer/Parser ตั้งแต่ `v1.0.0 W1`
- **การยกระดับใน `v1.0.2` และ `v1.1`:**
  - `v1.0.2`: เพิ่มฟิลด์ Additive ใน `thc check --json` (`summary`, `truncated`, `suppressed_codes`, `found`, `expected[]` ≤5, `applicability` 4 ระดับ, `replacement`, `doc_ref`, `secondary_span`, จำกัดส่ง ≤5 error หลัก) + รัน Controlled Ablation Study (`n=5`) บน `ThaiCode-Bench` (60 โจทย์) ปรับจูน `llms-compact.md` ตามผลวัดจริง
  - `v1.1`: เพิ่ม `context_index.json` + Deterministic Tag Retrieval (`G[y]`) ครอบคลุม `มาตรฐาน/เว็บ` และ `มาตรฐาน/ฐานข้อมูล`

---

## 2. สะพานย้ายรันไทม์ Python → Rust & WebAssembly (`V1-09`)

- **3-Tier Conformance Model (ล็อกใน `lang_spec v1.0.0` เพื่อป้องกัน CPython Leakage):**
  - **Tier A (Normative Core — ตรงกัน 100% ทุกไบต์และ E-code):** 21 คำสงวน, WTT 2.0 ก่อน NFC (ห้าม NFKC), แยก `bool` จาก `int`, Floored `%` (เตือนฝั่ง Rust ห้ามใช้ `rem_euclid` ตรงๆ เมื่อตัวหารติดลบ!), Decimal Canonical Context (`prec=28`), `NaN != NaN` + ปฏิเสธ `inf`/`NaN` (`E302`) + ปรับ `-0.0`→`0.0`, `ThaiDict` insertion order + keep-first-key + `E307`, String `<`/`>` แบบ Unicode Scalar Order, ดัชนีสตริงแบบ **Code Point** (เสถียรข้ามรุ่น Unicode มากกว่า UAX #29 Grapheme), **Per-Iteration Loop Binding (`ForStmt`)**, L-to-R evaluation/assignment order, Phase-Strict Error Precedence, และ **Coinductive `True`** สำหรับ Cycle Equality
  - **Tier B (Implementation-Defined with Minimum Guarantees + E-code คงที่):** Call Depth ขั้นต่ำ (`>= 200`), `int <-> str` (`>= 4,300` หลัก), DoS guard ของ `**`, กลยุทธ์ภายใน (`Hybrid i64+BigInt`, UTF-8+index cache), ข้อความไทย (คง E-code), ตรึงรุ่น Unicode
  - **Tier C (Host-Capability Dependent):** Blocking `stdin` บนเบราว์เซอร์, Virtual FS/WASI preopens, wall-clock/`tzdata`, JS/Wasm ABI (Canonical String/Byte สำหรับจำนวนเต็มเกิน `2^53`), Strict UTF-8 (ห้าม lone surrogate รั่ว)
- **เส้นทางสู่ `v2.0.0`:**
  - `v1.0.0`: ปิดประตู `D-01..D-18`, แก้ `ForStmt` closure, ตรึง `mod_baht` Decimal context, DoS guard `**`, strict UTF-8, และสร้าง `conformance/` Oracle ชุดแกน
  - Pre-`v2.0` PoC: ออกแบบ Rust VM (Tree-Walker vs Bytecode VM), `Hybrid i64+BigInt`, UTF-8 index cache, GC/Arena, และวัด Wasm Call Stack + ขนาด `.wasm`
  - `v2.0.0`: สร้าง `thaicode-rs` (Rust Native + Rust WASM แทน Pyodide) ผ่าน `conformance/` Oracle 100%

---

## 3. คลัง `มาตรฐาน/เว็บ` และ `มาตรฐาน/ฐานข้อมูล` แบบ Zero-Dependency (`V1-10`)

- **หลักการออกแบบ (`v1.1.0` — Zero-New-Keyword คง 21 คำสงวน):**
  - ขยาย `TextFileAdapter` เป็น **`RuntimeAdapters` (`HttpAdapter`, `SqliteAdapter`) + `HostCapabilities` (`ความสามารถโฮสต์()`)** แบบ `typing.Protocol` เพื่อสลับระหว่าง Python Stdlib / Mock-Memory / Pyodide Fail-Closed / Rust (`axum` + `rusqlite`) โดยไม่ให้คลาส Python รั่วสู่ `.thc`
- **สิ่งที่ต้องเตรียมไว้ตั้งแต่ `v1.0.0` (ไม่เพิ่มโมดูลใน `v1.0.0` กัน Scope Creep):**
  1. จองช่วงรหัส error **`E508–E599`** ในสเปก (เพราะ `E501–E507` เต็มแล้ว) และรองรับฟิลด์เสริม `category`/`retryable`
  2. ระบุนโยบายชนิดข้อมูลขยายได้ใน `lang_spec v1.0.0` สำหรับ **`"ไบต์"` (`bytes`)** และ **`"ทรัพยากร"` (Opaque Handle)** โดยไม่รั่ว `type(val).__name__`
  3. คง `RESERVED_FLAGS` (`--allow-net`, `--sandbox`, ฯลฯ) ใน `src/thaicode/cli.py`
- **ข้อกำหนดเชิงวิศวกรรมของ `v1.1.0` (หลังทำ PoC ใน `v1.0.2`):**
  - **แก้ข้อจำกัด `Evaluator` ไม่ Thread-Safe:** ปัจจุบัน `Evaluator` เก็บ `_env`, `_call_depth`, `current_file` แบบ mutable บนอินสแตนซ์เดียว → ต้องออกแบบ per-request Evaluator isolation ก่อนใช้ `ThreadingHTTPServer`
  - **`"มาตรฐาน/ฐานข้อมูล"` (SQLite ตรงสัญญา `rusqlite`):** `sqlite3.connect(..., autocommit=True, isolation_level=None, detect_types=0, check_same_thread=True)` กันกับดัก `LEGACY_TRANSACTION_CONTROL` (Python 3.16), ตั้ง `PRAGMA busy_timeout=5000`, `foreign_keys=ON`, `journal_mode=WAL`, `synchronous=FULL` นอก tx, คุม tx ด้วย SQL `BEGIN IMMEDIATE`/`COMMIT`/`ROLLBACK`/`SAVEPOINT` ผ่าน `ทำในทรานแซกชัน(...)`, Parameterized เท่านั้น (ปิด `executescript`), `Decimal`→`TEXT` (ห้าม `REAL`), ตรวจ `i64` bounds, ห้าม `NaN`/`Inf`, ชื่อคอลัมน์ซ้ำคืน error, และ `read_only` ใช้ URI `mode=ro` + `set_authorizer()`
  - **`"มาตรฐาน/เว็บ"` (Buffered HTTP/1.1 — 7 เมธอดมาตรฐาน; Streaming/WS/HTTP2 ไว้ `v2.0`):**
    - Request/Response เป็น `ThaiDict` คีย์ `headers` ASCII ตัวพิมพ์เล็ก + `raw_headers` สำหรับ `set-cookie` หลายบรรทัด
    - **Server:** ผูก `127.0.0.1` เริ่มต้น, นับ `Content-Length` เป็นไบต์ UTF-8 จริง (อักษรไทย 3 ไบต์/ตัว), `max_body_bytes=1 MiB` (413), ปฏิเสธ `Content-Length`+`Transfer-Encoding`, กรอง CRLF/`\x00`, ปิด `TRACE`/`CONNECT`
    - **Client:** Allowlist เฉพาะ `http`/`https`, SSRF Guard บล็อก private net ทุก Redirect hop (`allow_private_net=เท็จ`), ตัด `Authorization`/`Cookie` ข้าม Origin, บล็อก `HTTPS→HTTP` downgrade, `timeout=10s`, `max_redirects=5`, `max_response_bytes=10 MiB`, `verify_tls=จริง`, เปิดใช้ผ่าน `--allow-net`
    - **Pyodide Fail-Closed:** ตรวจ `sys.platform == "emscripten"` ให้ HTTP คืน `capability_unsupported` ทันที (ไม่แอบแปลงเป็น `pyfetch`) และเปิด SQLite `:memory:` เป็นฐาน
