# ThaiCode v1.2.0: ตัวจัดรูปแบบ (thc fmt), ตัวรันเทสต์ (thc test), TAP v14/NDJSON, VS Code Test Explorer และ Fuzzing

คู่มือปฏิบัติการ (Tier 2 Distilled Playbook) สำหรับสายพัฒนา ThaiCode v1.2.0 บนไลบรารีมาตรฐาน Python 3.14–3.15 แบบไร้ไลบรารีภายนอก (Zero-Dependency) สกัดจาก `DR-V120-01`, `DR-V120-02`, `DR-V120-06`, `DR-V120-08` และ `verified-invariants-core-and-unicode.md`

## 1. ตารางตัดสินใจทางสถาปัตยกรรม (Architectural Decision Matrix)

การออกแบบทั้งสี่แกนหลักมุ่งรักษาความเข้ากันได้กับสัญญารหัสออก 8 ค่า (CLI Contract v1.0) และการทำงานข้ามแพลตฟอร์มระหว่าง CPython บน Windows กับ Pyodide โดยไม่เพิ่มคำสงวนใหม่ (Zero-New-Keyword)

| แกนตัดสินใจ | ทางเลือกที่ประเมิน | คำตัดสินหลัก (v1.2.0) | แหล่งที่มา |
| :--- | :--- | :--- | :--- |
| ต้นไม้ไวยากรณ์และตัวจัดวาง (Trivia & Doc IR) | Red/Green CST vs. AST + Side-Table vs. Token-Stream; Pure Wadler vs. Strict Lindig | ใช้ **AST + ตารางข้างเคียงทริเวียอิงช่วง (Span-Indexed Trivia Side-Table)** ร่วมกับ **Wadler-Lindig Iterative Doc IR** ชนิด Strict (`if_break`, `line_suffix`, `line_suffix_boundary`, `break_parent`, `literalline`, `has_break` O(1)) | (`DR-V120-01`) |
| โหมดแยกสภาพแวดล้อมทดสอบ (Test Isolation) | `eval` vs. `subinterp` vs. `process` vs. Pyodide | ตั้ง **`--isolate=eval` เป็นค่าเริ่มต้น** (ใช้ได้บน Pyodide แบบ Single-Thread); `subinterp` (ทดลองบน CPython 3.14+); `--isolate=process` บน CPython เพื่อฆ่าลูปค้างระดับ OS ด้วย Windows Job Objects / SIGKILL | (`DR-V120-02`) |
| การแมปรหัสออก (Exit Code Mapping) | รูปแบบ 0/1/2 แบบ Ruff/Terraform vs. CLI Contract v1.0 (8 ค่า) | **แทนที่ 0/1/2 ด้วย 8 ค่าคงที่**: `0` (ผ่าน), `64` (`EX_USAGE`), `65` (`EX_DATAERR`: syntax/diff/เทสต์ตก/0 เทสต์/Bail out!), `66` (`EX_NOINPUT`), `70` (`EX_SOFTWARE`), `71` (`EX_OSERR`), `101` (panic/assertion), `124` (timeout/fuel) คำนวณจากวัตถุผลประเมินเดียวกับรายงาน | (`DR-V120-06`, `DR-V120-02`, `DR-V120-01`) |
| การทดสอบเชิงคุณสมบัติและย่อเคส (Property Testing & Shrinking) | Pure `ddmin` vs. Perses/PNF vs. AST Equivalence แบบ Ruff/rustfmt | ใช้ **Multi-Invariant Property Oracle** (Parse Validity, First-Order Idempotency, Multi-Step Convergence) คู่กับ **Hybrid 3-Stage Shrinking** (Optional Node -> Grapheme-Atomic `ddmin` -> ย่อคำไทย) | (`DR-V120-08`) |

## 2. ข้อกำหนดเชิงเทคนิคและสัญญา API/CLI (Technical Specifications & Contracts)

### 2.1 สัญญา `thc fmt` และกฎความไม่แปรเปลี่ยน (Invariants I1–I6)

`thc fmt` วัดความกว้างแบบเซลล์ผ่าน `CachedWidth(text_display_width)` ที่เดียว (`Mn`/`Me = 0`, `U+0E33 = 1`, UAX #11 `W`/`F = 2`, `N`/`Na`/`H = 1`) และบังคับ `I1` กับ `I3` แบบปิดกั้นความล้มเหลว (Fail-Closed) ด้วยข้อยกเว้นชัดเจน (ห้ามใช้ `assert`) ก่อนเขียนไฟล์แบบอะตอมิก (`temp + os.replace`) (`DR-V120-01`):

- **I1 การรักษาคอมเมนต์ (Comment Preservation):** `extract_comments(fmt(x)) == extract_comments(x)` (หลังตัด `\r` ท้าย) และ `TriviaTable.assert_all_consumed()` ต้องผ่าน
- **I2 ความไม่เปลี่ยนรูปเมื่อรันซ้ำ (Strict Idempotency):** `fmt(fmt(x)).encode("utf-8") == fmt(x).encode("utf-8")`
- **I3 ความสมมูลของต้นไม้ไวยากรณ์ (AST Equivalence):** `canonical_ast(parse(fmt(x))) == canonical_ast(parse(x))` โดยตัด `span`/`line`/`column` และตรวจคงตัวของลิเทอรัลกับ NFC
- **I4 การฉายบรรทัดว่าง (Blank-Line Projection):** ต้น/ท้ายไฟล์และต้น/ท้ายบล็อกเป็น `0` บรรทัดว่าง; ระหว่างรายการใช้ `min(in_blanks, 1)`
- **I5 ความบริสุทธิ์ของตัวจบบรรทัด (EOL Purity & No Trailing Space):** `--eol lf` (ค่าเริ่มต้น) ไม่มี `\r` นอก `VerbatimLine`; `--eol preserve` ห้ามมี EOL ปนกัน; ไม่มีช่องว่าง/แท็บท้ายบรรทัดนอกสตริงและคอมเมนต์ `//`
- **I6 ขอบเขตความกว้างและการไม่แกว่ง (Width & Non-Oscillation Bound):** บรรทัดที่ตัดแบ่งได้ต้องมี `text_display_width() <= max_width`; บรรทัดที่จำเป็นต้องเกิน (เช่น trailing comment ยาว) ยังต้องผ่าน I2

### 2.2 สเปก TAP v14 (`--reporter=tap`)

เอาต์พุต TAP v14 ต้องเข้ารหัส UTF-8, พิมพ์ส่วนหัว `TAP version 14\n`, ย่อหน้าการทดสอบย่อย (Subtest) `4` ช่องต่อระดับความลึก และบล็อก YAML ย่อหน้า `2` ช่อง (`---` ถึง `...`; ใน subtest ระดับแรกอยู่ที่ `4 + 2 = 6` ช่อง) (`DR-V120-06`, `DR-V120-02`):

- **จุดทดสอบ (Test Point):** `ok` และ `not ok` ต้องเป็นตัวพิมพ์เล็กเท่านั้น; ตัวสร้างต้องหลีก `#` เป็น `\#` และ `\` เป็น `\\` เพื่อกัน URL ที่มี `\#skip` ถูกตีความเป็นคำสั่งกำกับ
- **คำสั่งกำกับ (Directives):** `# SKIP <reason>` และ `# TODO <reason>` ไม่อ่อนไหวต่อตัวพิมพ์; กรณี `1..0` และ `not ok # TODO` ต้องไม่ถือว่าล้มเหลว
- **การยุติฉุกเฉิน (Bail out!):** รูปแบบ `Bail out! <reason>\n` (ไม่อ่อนไหวต่อตัวพิมพ์) ให้แสดงเหตุผลหยุดทันที และแมปเข้าสู่รหัส `65` (ข้อมูลเทสต์เสีย) หรือ `66` (ขาดอินพุต) แทนรหัส `2`

### 2.3 สตรีม NDJSON (`thaicode.test.v1`), VS Code `TestController` และ Test API

สตรีม `--json` (`--reporter=ndjson`) พิมพ์หนึ่งออบเจ็กต์ JSON ต่อบรรทัด UTF-8 ไร้ BOM จบด้วย `\n` พร้อม `flush=True` โดยใช้ Zero-New-Keyword API (`ทดสอบ(ชื่อ, ฟังก์ชัน)`, `ทดสอบ.ขั้นตอน`, `ทดสอบ.ข้าม`, `ยืนยัน`, `ยืนยันเท่ากับ`, `ยืนยันข้อผิดพลาด`, `ctx.โฟลเดอร์ชั่วคราว()`) (`DR-V120-02`, `DR-V120-06`):

- **สกีมาเหตุการณ์ `thaicode.test.v1`:** ส่งเหตุการณ์ `run_start`, `file_start`, `test_start`, `output`, `pass`, `skip`, `fail`, `compile_error` และ `summary` (มี `discovered_files`, `discovered_tests`, `selected_tests`, `no_tests_run`, `only_active`, `exit_code`)
- **ความต่างเชิงโครงสร้าง (Type-Tagged Structural Diff):** แยก `bool` จาก `int` (`จริง != 1`), คง `Decimal(prec=28)` เป็นสตริง, เก็บลำดับคีย์ `ThaiDict` และใช้ `$ref` สำหรับวงรอบ Coinductive Equality (D-10)
- **VS Code `TestController`:** ค้นหาแบบหน่วงเวลา (`onDidOpenTextDocument` และ `canResolveChildren = true` คู่กับ `resolveHandler`), ผูก `test_id` ไม่ซ้ำกัน, ถอดรหัสด้วย `StringDecoder('utf8')` กันไบต์ไทยขาดกลาง chunk, แปลง `\n` เป็น `\r\n` ใน `testRun.appendOutput(...)` และส่ง `expectedOutput` กับ `stackTrace` เข้า `TestMessage`

### 2.4 โครงสร้าง Zero-Dependency Fuzzer (`scripts/fuzz_thaicode.py`)

ชุดฟัซซิงใช้ Python Standard Library ล้วน (`random.Random(seed)`, `PYTHONHASHSEED`, `tokenize`) เพื่อทดสอบทั้ง `thc fmt` และตัวรันหลัก (`DR-V120-01`, `DR-V120-08`):

- **Grammar-Aware Generator & Thai Edge Cases:** สร้าง AST สุ่มพร้อมสอดแทรก `U+0E33` เทียบ `U+0E4D+U+0E32`, `Mn` ซ้อน 1–4 ชั้น, ลำดับผิด WTT 2.0, คอมเมนต์ `//` ทุกตำแหน่ง, mixed EOL และบรรทัดว่าง 0/1/2/5 บรรทัด
- **Width Sweep & 3-Stage Hybrid Shrinking:** กวาด `max_width` ชุด `{1, 5, 12, 16, 17, 19, 20, 40, 80, 100}` แล้วลดขนาดเคสพังด้วย 3 ระยะ: (1) ตัดโหนดทางเลือก (Optional Node), (2) `ddmin` ระดับคลัสเตอร์อักขระ (Extended Grapheme Cluster) กันฉีกกลางสระ/วรรณยุกต์หรือ UTF-8 และ (3) ย่อคำไทย

## 3. เช็กลิสต์ตรวจรับอัตโนมัติและข้อห้ามเด็ดขาด (Acceptance Criteria & Guardrails)

ชุดทดสอบอัตโนมัติและตัวรันต้องผ่านเกณฑ์ตรวจรับและเคารพข้อห้ามเด็ดขาดข้ามสภาพแวดล้อมดังนี้:

- **เกณฑ์ตรวจรับอัตโนมัติ (Acceptance Criteria):**
  1. `thc fmt` ผ่าน I1–I6 ครบทุกไฟล์ในคลัง (รวมช่วงความกว้างวิกฤต 16–19 คอลัมน์ของ `[น้ำ, น้ำ, น้ำ, น้ำ]`) และ `--write` ปฏิเสธการเขียนทับเมื่อ I1 หรือ I3 ล้มเหลว
  2. `thc test` ปฏิเสธชื่อเทสต์ซ้ำหลังทำ NFC ด้วยรหัส `65`, คืน `65` เมื่อ `selected_tests == 0` (เว้นแต่ระบุ `--allow-empty`) และคืน `101` เมื่อมี `เฉพาะ: จริง` (`only`) ค้างอยู่
  3. สตรีม `--json` แยก `จริง != 1`, `Decimal(prec=28)` และลำดับคีย์ `ThaiDict` ได้ครบ โดยใช้ `io.StringIO` sink กัน `print` ของผู้ใช้ปนเข้า `stdout`
  4. คำสั่ง `fmt`, `test` และ `check --migrate` คืนรหัสออกเฉพาะใน `{0, 64, 65, 66, 70, 71, 101, 124}` จากวัตถุผลประเมินเดียวกับรายงาน
- **ข้อห้ามเด็ดขาด (Guardrails — Unicode / Windows / Pyodide):**
  1. **Unicode (`verified-invariants-core-and-unicode.md`):** ห้ามทำ NFC ก่อนตรวจลำดับ WTT 2.0 Level 2 (NFC จะสลับ `ccc=107` กับ `ccc=103` จนหลุด `E102`), ห้ามใช้ NFKC/NFKD กับตัวระบุ/ลิเทอรัล, ห้ามใช้ `unicodedata.combining() == 0` แทนหมวด `{"Mn", "Me", "Cf", "Cc"}` และห้ามใช้ `str.expandtabs()` หรือ `str.splitlines()` (แอบตัดตรง `U+2028`/`U+2029`)
  2. **Windows (`DR-V120-01`, `DR-V120-02`):** ห้ามเปิดไฟล์โดยไม่ระบุ `encoding="utf-8", newline=""` (กันสลับ CRLF/LF เงียบ ๆ); ห้ามใช้ `ignore_cleanup_errors=True` กลบ `PermissionError` โดยลำพัง — ต้องใช้ `ResourceTracker` ปิด handle + retry backoff 5 รอบ (20, 40, 80, 160, 320 ms) แล้วบันทึกคำเตือน `cleanup_failed`
  3. **Pyodide (`DR-V120-02`):** ห้ามเรียก `subprocess`, `multiprocessing`, `threading` หรือ `signal`; ต้องลดระดับเป็น `backend: "eval"`, `parallel_jobs: 1`, `can_hard_kill: false` และใช้ `--strict-platform` คืนรหัส `64` เมื่อขอโหมดที่แพลตฟอร์มไม่รองรับ

## 4. ช่องว่างข้อมูลและจุดที่ยังไม่ยืนยัน ([Information Gap] / [UNVERIFIED — DROP])

รายการต่อไปนี้ไม่มีหลักฐานยืนยันครบถ้วนในแหล่งข้อมูลที่สืบค้นรอบนี้ จึงห้ามสมมติค่าโดยไม่ตรวจจากซอร์สโค้ดและไฟล์นิยามจริง:

- **`02-thaicode-cli-contract-spec-v1.0.md` [Information Gap]:** ไม่พบไฟล์นี้ในสมุดโน้ตปัจจุบัน จึงยึดการแมป CLI Contract v1.0 จาก `DR-V120-06` และ `DR-V120-02` (จุดขัดแย้งที่ `DR-V120-01` เสนอรหัส `0/1/2` สำหรับ `fmt --check` ต้องแปลงผ่านชั้น CLI เป็น `0/65/64/70` ตาม `DR-V120-06`)
- **VS Code Testing API (`DR-V120-02`, `DR-V120-06`) [Information Gap]:** ยืนยันได้เฉพาะ `TestController`, `TestItem`, `TestRun.enqueued/appendOutput` และ `TestMessage` (`expectedOutput`, `stackTrace`) ยังไม่ยืนยันลายเซ็น TypeScript เต็มของเมธอดเปลี่ยนสถานะ (`started`/`passed`/`failed`/`skipped`/`errored`/`end`) ใน `@types/vscode` รุ่นเป้าหมาย
- **TAP v14 YAML Schema และ Streaming Subtest (`DR-V120-06`) [Information Gap]:** มาตรฐาน TAP v14 ยังไม่กำหนดสคีมาฟิลด์ภายในบล็อก YAML และไม่อธิบายความต่างระหว่าง buffered กับ streaming subtest
- **Unicode 17.0.0 & Thai Fuzzer Benchmarks (`DR-V120-01`, `DR-V120-02`, `DR-V120-08`) [Information Gap] / [UNVERIFIED — DROP]:** ยังไม่มีผลรันจริงของ `unicodedata.iter_graphemes()` บน Python 3.15, พฤติกรรม `text_display_width()` ต่อ `\t`/Emoji ZWJ, ตาราง `CP(a,b)` ฉบับเต็มของ WTT 2.0/UAX #15 และผล Benchmark ของ Zero-Dependency Fuzzer บนโค้ดไทย (ตัดตัวเลขประสิทธิภาพที่ไม่ได้วัดจริงออกทั้งหมด)
