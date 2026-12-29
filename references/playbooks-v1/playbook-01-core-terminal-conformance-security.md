# Playbook 01: เทอร์มินัลภาษาไทย, การล็อกสเปก Conformance และความปลอดภัย/Fuzzing (`v1.0.0+`)

> **แหล่งสกัด:** `research/v1.0.0/DR-THC-V1-01`, `DR-THC-V1-02`, `DR-THC-V1-06` (เทียบโค้ดจริง `src/thaicode/` ฐาน `v0.9.0`, อัปเดต `2026-12-25`)
> **การใช้งาน:** โหลดเฉพาะเมื่อลงมือทำ `v1.0.0` ด่าน `W1`–`W2` หรือ `v1.0.1`–`v1.0.2` (ไม่ต้องเปิดไฟล์วิจัยดิบใน `research/v1.0.0/` ซ้ำ)

---

## 1. การแสดงผลภาษาไทยบนเทอร์มินัล Windows (`V1-01`)

- **โมเดลความกว้างสายตา (`display_col`):** คง **`cell` mode** ใน `src/thaicode/text_width.py` (`Mn`/`Me`/`Cf`/`Cc` = `0`, EAW `W`/`F` = `2`, สระอำ `U+0E33` = `1`, `expand_tabs_visual(tab_width=4)`) — **ห้ามใช้ `unicodedata.combining()`** (สระไทย `Mn` 9/16 ตัวมีค่า `0`) และ **ห้ามบังคับ `U+0E33` เป็น 0/cluster=1** โดยไม่ตรวจ DEC Mode 2027
- **Virtual Terminal Processing (`v1.0.0 W1`):**
  - เปิด `ENABLE_VIRTUAL_TERMINAL_PROCESSING` ผ่าน `ctypes.windll.kernel32` (`GetConsoleMode`/`SetConsoleMode`) บน Windows TTY และคืนโหมดเดิมเมื่อจบ
  - หากเปิด VT ไม่สำเร็จ (เช่น `conhost.exe` รุ่นเก่า) ให้ปิดรหัสสี ANSI อัตโนมัติเพื่อไม่ให้พิมพ์ `\x1b[1;31m` ดิบ
  - **ห้ามรัน DSR `\x1b[6n` probe** ใน `run`/`check`/`--json`/non-TTY (เสี่ยงปนเปื้อน `stdout` หรือค้าง)
- **คำสั่ง `thc doctor` (`v1.0.0 W1`):**
  - ตรวจ Python version, `sys.flags.utf8_mode`, stream encodings, `GetConsoleCP()`/`GetConsoleOutputCP()`, VT flags, ตรวจโฮสต์ Windows Terminal vs `conhost.exe` โดยตรวจโปรเซสแม่ (ไม่พึ่ง `WT_SESSION` อย่างเดียว), แนะนำฟอนต์ (`TlwgMono` / `Cascadia Mono`) + `$PROFILE` PS 5.1, และพิมพ์ Visual Thai Self-Test (ไม้บรรทัด + `^` บน `U+0E33` และสระบน/ล่าง)
  - ฝากคำร้องอัปเดตเอกสารสเปก CLI เพิ่มเติมไป `../07-family-thaicode/proposals/`
- **Win32 Zero-Dep REPL Line Editor (`v1.0.1`):**
  - เลี่ยง `PyREPL` และไม่เพิ่ม `prompt_toolkit` (Zero-Dependency)
  - สร้าง `src/thaicode/_win_console.py` ใช้ `ReadConsoleInputW` รับ IME ไทย, แยก **ลูกศรเลื่อนข้ามคลัสเตอร์ `Mn/Me`** กับ **Backspace ลบทีละ 1 code point**, วาดใหม่ด้วย `\r\x1b[K` + `\x1b[{col}G` (ห้ามใช้ `\b` ถอยหลังเอง)
- **รายการทดสอบบนเครื่องจริง (`TM-01..TM-07`):** ทดสอบบน Windows Terminal + `conhost.exe` (PS 5.1 & PS 7) ตรวจความกว้าง `U+0E33`, สระนำ, แท็บนำหน้าอักษรไทย, และสี ANSI

---

## 2. การล็อกสเปก `lang_spec v1.0.0` และชุดทดสอบความสอดคล้อง (`V1-02`)

- **สัญญาเวอร์ชัน 3 ชั้น (SemVer 2.0.0):** แยกชัดเจนใน `src/thaicode/cli.py`: `tool = "1.0.0"`, `lang_spec = "1.0.0"`, `cli_contract = "1.0"`, `engine = "python"` (วงจร Deprecation ≥ 2 minor, เตรียมแนวคิด Editions สำหรับอนาคต)
- **5 ขอบเขตหลักที่ต้องล็อกใน `docs/specs/02-thaicode-language-spec-v1.0.md`:**
  1. ล็อกคู่ `(stage, code)` ของ `E101–E507` (ปล่อยถ้อยคำไทยปรับให้อ่านง่ายขึ้นได้) และจอง `E508–E599` สำหรับโมดูลรุ่น `v1.1+`
  2. คง `จริง != 1` แยก `bool` จาก `int` ทุกตัวดำเนินการ; ตรึง `mod_baht.py` ด้วย `decimal.localcontext(prec=28, Emax=999999, Emin=-999999)`
  3. **แก้ `ForStmt` Closure Capture (`src/thaicode/evaluator.py:471–484`):** เปลี่ยนเป็น **Per-Iteration Binding** (สร้าง `loop_env = Environment(enclosing=self._env)` ใหม่ทุกรอบใน `while current <= end_val:`) คง 2-Frame Matching กับ `resolver.py` 100%
  4. ระบุปฏิทิน พ.ศ. แบบ **Proleptic (`BE = CE + 543`, ช่วง `544–10542`)** ชัดเจนสำหรับปีก่อน พ.ศ. 2484 พร้อม boundary tests `2483/2484`
  5. ประกาศ **UAX #31 Restricted Profile**: ASCII `_A-Za-z0-9` + บล็อกไทย `U+0E00–U+0E7F` + WTT 2.0 ก่อน NFC เสมอ + ตรึงรุ่น `unicodedata.unidata_version`
- **กติกาชุดทดสอบ `conformance/` (ห้ามขัด `CLI Contract v1.0`!):**
  - ใช้ `conformance/manifest.json` (เก็บเมทาดาต้าใน JSON เท่านั้น — ห้ามใช้ frontmatter `/*--- ---*/` เพราะ `.thc` รองรับเฉพาะ `//`)
  - สคีมาต้องตรง `CLI Contract v1.0`: `exit_code: 0 | 65` (ไม่ใช้ `exit_code: 1`), `stage: lexer|parser|resolver|runtime|import|stdlib`, `span.{line, end_line, col, end_col, display_col, byte_start, byte_end}`, พร้อมค่า `sha256` รายไฟล์
  - แบ่ง 4 tier (`normative-core`, `normative-module`, `implementation-defined`, `optional`) และรันผ่าน `scripts/run_conformance.py --thc-cmd ...` (ใช้เป็น Oracle เทียบ Python ↔ Rust ใน `v2.0` คู่กับ `divergence_allowlist.json`)
- **งานเก็บกวาดโค้ดเก่า:** ลบ/แก้ docstring ค้างรุ่นที่ยังเขียน `exit code 70` ใน `diagnostics.py`, `evaluator.py`, `runner.py`

---

## 3. ความปลอดภัย, การจำกัดทรัพยากร และ Zero-Dependency Fuzzing (`V1-06`)

### 3.1 ช่องโหว่จริงใน `v0.9.0` ที่ต้องปิดใน `v1.0.0 (W1)`
1. **แก้บั๊ก `Exit 70` ใน `src/thaicode/lexer.py:617`:** ดัก `ValueError` จาก `int(lexeme)` (>4,300 หลัก) คืน `E104` (`Exit 65`) + เพิ่มเพดานขนาดซอร์สและจำนวนโทเค็น + ดัก lone surrogate (`\ud800–\udfff`)
2. **Pre-flight Resource Guards + Tier 1 Fuel/Step Budget (`evaluator.py`, `builtins.py`):**
   - `left ** right`: ตรวจ bit-length cap ก่อนคำนวณระดับ C (กัน `9 ** 9 ** 9` ค้างทะลุ `--timeout`)
   - `str + str`, `เพิ่มท้าย`, `แสดง`: ใส่เพดานความยาวสตริง, ขนาดรายการ/พจนานุกรม, และ output sink
   - เพิ่มตัวนับ `fuel_steps` ใน Evaluator เพื่อให้หยุดได้แน่นอนทั้งบน CLI และ Pyodide (ไม่ต้องพึ่ง `sys.setrecursionlimit`)
   - `parser.py`: เพิ่ม `max_ast_nodes`
3. **Hardening โมดูล & Stdlib:**
   - `module_loader.py`: เพิ่มการบล็อก `_WIN32_RESERVED_NAMES` (`CON`, `NUL`, `COM¹–³`, `LPT¹–³`), trailing dot/space, และ `max_import_depth`
   - `mod_json.py`: เพิ่ม byte/depth/container pre-scan ก่อนเรียก `json.loads()`
   - `mod_baht.py`: เพิ่ม input length cap ก่อน `Decimal()`
4. **Hardening Streams, Diagnostics & Firewall:**
   - `diagnostics.py` (`_sanitize_line_for_display`): กรอง `ESC (\x1b)`, C0, `DEL (\x7f)`, C1 (`\x80–\x9f`) คู่กับ Bidi/`U+2028`/`U+2029`
   - `cli.py` (`_write_json`): **คง `ensure_ascii=False`** เพื่อความอ่านง่ายภาษาไทย/ประหยัดโทเคน AI แต่ตั้ง `allow_nan=False` และ pre-escape เฉพาะ `DEL`, `C1`, `U+2028/2029`, Bidi `Cf` เป็น `\uXXXX`
   - `cli.py` (`_configure_utf8_streams`): แยก `stdin` ไม่ให้ใช้ `errors="replace"` กลืนไบต์เสียเงียบๆ (ต้องตรวจ UTF-8 เพื่อคืน `THC-IO-UTF8` Exit `66`)
   - `runner.py`: เพิ่ม Diagnostic Path Redactor ตัดพาธเครื่องโฮสต์ใน `OSError`/Exception Firewall
5. **ข้อยกเว้นที่ห้ามทำตามข้อเสนอเดิมของ DR-06:** **ห้ามบล็อกชื่อผสมไทย+ASCII Latin** เพราะไลบรารีมาตรฐานใช้ `แปลงเป็น_JSON`, `อ่าน_ISO8601`, `คำนวณภาษี_VAT` อยู่แล้ว (allowlist `ASCII + Thai U+0E00–0E7F` บล็อกอักษรลาว/ซีริลลิกอยู่แล้ว)
6. **Threat Model Boundary:** ระบุชัดในสเปก `v1.0.0` ว่า Pure Python ไม่ใช่ OS Sandbox และ `--no-input` ไม่กัน CPU/RAM/File Access

### 3.2 Zero-Dependency Fuzzer & Patch Hardening (`v1.0.0 W2` → `v1.0.1–v1.0.2`)
- **`v1.0.0 (W2)`:** สร้าง `scripts/fuzz_thaicode.py` (stdlib ล้วน, `random.Random(seed)` + `PYTHONHASHSEED`) ตรวจ 4 Failure Oracles (1: ห้ามหลุด `70`/`101`, 2: Exit ∈ 8 รหัส, 3: `--json` ถูกต้อง, 4: ห้ามค้าง/ผลาญหน่วยความจำ) + เก็บเคสย่อใน `tests/fuzz_corpus/` ผูกเข้า `unittest`
- **`v1.0.1`:** Windows Job Objects supervisor (`ctypes`, เปิดเฉพาะเมื่อมี `--timeout`, `KILL_ON_JOB_CLOSE` + `JOB_MEMORY` — ห้ามใช้ `JOB_TIME`) และ Handle-based TOCTOU check (`FILE_FLAG_OPEN_REPARSE_POINT` + `GetFinalPathNameByHandle` หลังทดสอบกับ OneDrive Cloud Files reparse points)
- **`v1.0.2`:** Two-Stage Minimizer + Differential Fuzzing (Oracle 5: Py3.15 vs Py3.14 vs `thc.exe`)
