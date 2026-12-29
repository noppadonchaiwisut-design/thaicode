# คู่มือปฏิบัติการ AI Agent (Tier 2 Distilled Playbook) — ThaiCode v1.2.0: ตัวจัดรูปแบบ (`thc fmt`), ตัวรันเทสต์ (`thc test`), โมดูล/Lockfile/Homoglyph ไทย และนโยบายเลิกใช้

คู่มือนี้กลั่นข้อกำหนดทางสถาปัตยกรรม สัญญา API/CLI และมาตรการความปลอดภัยของ ThaiCode v1.2.0 จาก `DR-V120-01` ถึง `DR-V120-04` สำหรับการพัฒนาและทดสอบอัตโนมัติบน Python 3.15/3.14 แบบไร้ไลบรารีภายนอก (Zero-Dependency)

---

## 1. ตารางสรุปการตัดสินใจทางสถาปัตยกรรม (Architectural Decision Table)

การออกแบบทั้ง 4 ระบบย่อยยึดหลักรักษาความถูกต้องของข้อความภาษาไทย ความปลอดภัยระบบไฟล์ และไม่เพิ่มคำสงวนใหม่ (Zero-New-Keyword)

| หัวข้อ | แนวทางหลัก | เหตุผล/Trade-off | กับดักที่ต้องเลี่ยง | ไฟล์ที่มา |
| :--- | :--- | :--- | :--- | :--- |
| **ตัวจัดรูปแบบ (`thc fmt`)** | AST น้ำหนักเบา + ตารางข้างเคียงเก็บข้อมูลปลีกย่อยไร้การสูญเสีย (Lossless Trivia Side-Table) + Wadler-Lindig Doc IR แบบวนซ้ำ (Iterative) | ลดงานแก้พาร์เซอร์หลัก 66% เทียบ CST เต็มรูปแบบ และกัน Stack Overflow | ห้ามใช้ `id()` (ต้องใช้ `node_id: int` pre-order) และห้ามใช้ `assert` เพราะถูกตัดเมื่อรัน `python -O` | `DR-V120-01` |
| **ความกว้างและ Unicode** | `text_display_width()` โหมด `cell` (Mn/Me=0, `U+0E33`=1, EAW W/F=2) + `CachedWidth` และรัน WTT 2.0 L2 ก่อน NFC | ความกว้างตรงจอ (`[น้ำ, น้ำ, น้ำ, น้ำ]` = 16 cells) และกัน `U+0E33` แตกตัวถาวร | ห้ามใช้ `len()`, UTF-8 bytes หรือ `iter_graphemes()` แทน `text_display_width()` และห้าม `NFKC/NFKD` | `DR-V120-01` |
| **ตัวรันเทสต์ (`thc test`)** | ค้นหา `ทดสอบ_*.thc`/`*_ทดสอบ.thc` ลงทะเบียนผ่านฟังก์ชัน `ทดสอบ(...)` แยก 3 โหมด (`eval`, `subinterp`, `process`) | คง Zero-New-Keyword รันได้ทั้งเดสก์ท็อปและ Pyodide (`eval`) พร้อม Hard-kill บน `process` | ห้ามชื่อซ้ำหลัง NFC (คืน `65`) และห้ามให้ `print` รั่วออก `stdout` ปน NDJSON/TAP | `DR-V120-02` |
| **รายงานผลและ Diff** | NDJSON (`thaicode.test.v1`), `json-summary`, TAP v14 (UTF-8) + Structural Diff แบบ Coinductive Equality (D-10 `$ref`) | อ่านสตรีมใน CI/IDE ได้ทันที และเทียบโครงสร้างแบบวงจรได้ไม่ค้าง | ห้ามละเลย type tag (`จริง != 1`) และห้ามเทียบลึกเกิน 16 ชั้น / 128 โหนด / 4 KiB | `DR-V120-02` |
| **โมดูลและ Lockfile** | `thaicode.toml` (TOML 1.0) แยก 3 เนมสเปซ + 3-color DFS + `frozendict` และ `thaicode.lock` โหมด `frozen` เป็นค่าเริ่มต้น | จับ Circular Import ก่อนรันโค้ด และล็อก `raw bytes` SHA-256 ก่อนถอดรหัส UTF-8 | ห้ามหารากโปรเจกต์จาก `.git`, ห้ามตาม Symlink เมื่อปิด และห้ามเขียนโดยไม่ใช้ `os.replace` | `DR-V120-03` |
| **Path & Homoglyph** | บล็อกอักขระ/อุปกรณ์สงวน NTFS + `WTT 2.0 L2 -> NFC` + ปฏิเสธ `Cf`/BiDi 15 ตัว + Collision 3 ชั้น (`casefold`, `NFKC`, `skeleton`) | กัน Path Traversal, ADS, Trojan Source และชื่อพรางตาไทย-ลาว-ละติน | ห้ามแก้สระ/วรรณยุกต์ผิดกฎเงียบๆ และห้ามพับพยัญชนะไทยต่างตัว (เช่น `ด` กับ `ต`) ใน `skeleton()` | `DR-V120-03` |
| **นโยบายเลิกใช้และย้ายโค้ด** | SemVer 2.0.0 4 ระยะ + Doc-comment (`# เลิกใช้:`, `# แปลงอัตโนมัติ: inline`) + `thc check --migrate` (UTF-8 Byte-Span) | ย้ายข้าม `edition` ทีละ hop (`1.0->1.1->1.2->2.0`) โดยคงคอมเมนต์และ EOL เดิม | ห้ามออก hard deprecation ใน PATCH, ห้าม NFKC ทั้งไฟล์ และห้าม `format` ก่อน `migrate` | `DR-V120-04` |

---

## 2. ข้อกำหนดเชิงเทคนิคและสัญญา API/CLI (Technical Specs & API/CLI Contracts)

### 2.1 ตัวจัดรูปแบบ CST (`thc fmt`) — `DR-V120-01`

ระบบจัดรูปแบบใช้สัญญาข้อมูลและค่าคงยืนหยัดต่อไปนี้เพื่อประกันว่าคอมเมนต์และโครงสร้างโค้ดครบถ้วน:

* **โครงสร้าง Trivia (Trivia Model):** `Span(start, end)` ใช้ 0-based inclusive/exclusive Unicode code-point offset; `TriviaItem(trivia_id, kind=LINE_COMMENT, raw, span, has_newline_before, has_newline_after, blank_lines_before, orig_line)` เก็บใน `TriviaSlot(leading, trailing, dangling)` ของ `TriviaTable` พร้อม `mark_printed()` และ `assert_all_consumed()` ที่โยน `TriviaFormatError`
* **คำสั่ง Doc IR (Doc IR Primitives):** ขยาย Wadler-Lindig แบบวนซ้ำด้วย `if_break`, `line_suffix` (ข้ามใน `fits()`), `line_suffix_boundary`, `break_parent` และ `literalline` เพื่อคง Trailing Comment โดยไม่ตัดคำใน `//`
* **นโยบายไฟล์และ EOL (File & EOL Policy):** รองรับ `--eol lf` (ค่าเริ่มต้น) และ `--eol preserve` (mixed EOL ใช้ตัวแรกที่พบ) เปิดไฟล์ด้วย `encoding="utf-8", newline=""`; Blank-line Cap = `1` ระหว่างรายการ และ `0` ที่ขอบไฟล์/บล็อก; ไฟล์ว่างคืน `""` ไฟล์ไม่ว่างลงท้ายด้วย EOL 1 ตัว; ย่อหน้าด้วย Spaces คงที่
* **ค่าคงยืนหยัด (Invariants I1–I6):** (I1) `extract_comments(fmt(x)) == extract_comments(x)` + `assert_all_consumed()`, (I2) Strict Idempotency ระดับ UTF-8 bytes, (I3) `canonical_ast(parse(fmt(x))) == canonical_ast(parse(x))`, (I4) Blank-line Projection `min(in_blanks, 1)`, (I5) EOL Purity & No Trailing Space, (I6) Width & Non-Oscillation Bound; เขียนแบบ Atomic (`temp + os.replace`) เฉพาะเมื่อผ่าน I1 และ I3 โดยคืน Exit Code `0` ผ่าน, `1` มี diff, `2` error

### 2.2 ตัวรันเทสต์ในตัว (`thc test`) — `DR-V120-02`

ตัวรันเทสต์รองรับทั้งเดสก์ท็อปและเบราว์เซอร์ภายใต้สัญญา CLI Contract v1.0:

* **การค้นหาและ API (Discovery & API):** ค้นหา `ทดสอบ_*.thc`, `*_ทดสอบ.thc` หรือ `.thc` ใน `tests/`/`ทดสอบ/`; API ประกอบด้วย `ทดสอบ(ชื่อ, fn)`, `ทดสอบ.ขั้นตอน(ctx, ชื่อ, fn)`, `ทดสอบ.ข้าม(เหตุผล)`, ฮุก `ก่อนทั้งหมด`/`ก่อนแต่ละ` (FIFO), `หลังแต่ละ`/`หลังทั้งหมด` (LIFO), `ยืนยัน(bool)` (`จริง != 1`), `ยืนยันเท่ากับ`, `ยืนยันไม่เท่ากับ`, `ยืนยันข้อผิดพลาด` และ `ctx.โฟลเดอร์ชั่วคราว()`
* **การแยกสภาพแวดล้อม (Isolation Modes):** `--isolate=eval` (ค่าเริ่มต้น: fresh Evaluator + `io.StringIO` sink เพดาน 1 MiB + `temp_dir` + `ResourceTracker` (`ExitStack`) + `decimal.localcontext(prec=28)`), `--isolate=subinterp` (PEP 734 `concurrent.interpreters`), `--isolate=process` (1 โพรเซส/เทสต์, Hard-kill SIGTERM/SIGKILL หรือ Windows Job Objects); บน Pyodide (`'emscripten' in sys.platform`) ลดระดับเป็น `backend: "eval"`, `can_hard_kill: false`, `parallel_jobs: 1`
* **Structural Diff และรูปแบบรายงาน:** เปรียบเทียบแบบเก็บ type tag (`bool` vs `int`), `Decimal(prec=28)` คง scale, ลำดับคีย์ `ThaiDict` และ D-10 `$ref` เพดาน 16 ชั้น / 128 โหนด / 4 KiB; รายงานผลหลัก NDJSON (`thaicode.test.v1`, `--json`/`--reporter=ndjson`), `json-summary` และ TAP v14 (UTF-8, subtest ย่อหน้า 4 ช่อง, YAML ย่อหน้า 2 ช่อง)
* **รหัสออก CLI (CLI Contract v1.0 Exit Codes):** `0` สำเร็จ, `64` flag/regex ผิด หรือ `--strict-platform` ไม่รองรับ, `65` syntax error / ชื่อซ้ำหลัง NFC / 0 เทสต์ (`no_tests_run: true` เว้นแต่ `--allow-empty`), `66` ไม่พบไฟล์, `70` internal error, `71` OS error, `101` assertion/runtime error/depth guard/`เฉพาะ: จริง` (`only_active: true`) ค้าง, `124` timeout (`--timeout-ms 5000` ค่าเริ่มต้น) หรือ `fuel_exhausted` (ตรวจ `time.monotonic()` ทุก 1,024 ก้าว); ลำดับความสำคัญ `70 > 71 > 64 > 66 > 65 > 124 > 101 > 0`

### 2.3 โมดูล, Lockfile และ Homoglyph ไทย — `DR-V120-03`

การโหลดโมดูลและการล็อกเวอร์ชันบังคับตรวจสอบเชิงสถิติและ Canonicalization ก่อนรันโค้ด:

* **Manifest (`thaicode.toml`):** TOML 1.0 คงที่ (UTF-8 no BOM, LF) ปฏิเสธคีย์ไม่รู้จักและ URL/absolute/UNC/`..`; เดินขึ้นจาก entrypoint หารากจนพบ `thaicode.toml` หรือถึง mount boundary (ไม่อิง `.git`) หยุดที่ symlink dir หาก `allow_symlinks = false`; แยก `"มาตรฐาน/*"` (immutable built-in ห้าม shadow), relative `./`/`../` (`.thc`) และ `[aliases]`; ตรวจ circular import ด้วย 3-color DFS (`UNVISITED`/`VISITING`/`VISITED`) ก่อนรัน top-level เพื่อสร้าง `frozendict` exports (PEP 814 + shim ผ่าน `collections.abc.Mapping` บน Python 3.14 / Pyodide 314.0.8)
* **Lockfile (`thaicode.lock`):** Canonical TOML 1.0 (UTF-8 no BOM, LF, POSIX `/`, เรียงคีย์ตาม code point, เรียง `[[modules]]`/`[[assets]]` ตาม `path`) เก็บ `size` + `sha256` ของ **raw bytes** ก่อนถอดรหัส UTF-8 พร้อม `entries_sha256`, `unicode_version`, `wtt_profile = "WTT2-L2"`, `normalization = "NFC"`; โหมด `frozen` เป็นค่าเริ่มต้น (fail-closed) และเขียนด้วย `os.replace`
* **TOCTOU และ Homoglyph 3 ชั้น:** ใช้ Open-Once, Read-Bytes, Verify (`size` + `sha256`), Parse-From-Memory (เสริม `O_NOFOLLOW`/`dir_fd` บน POSIX); บังคับ `WTT 2.0 L2 -> NFC` (ปฏิเสธ `ก+่+ิ`, `ก+้+ํ+า`, `ํ+า`, `เเ` ทันที); ปฏิเสธ `Cf`/BiDi/Zero-Width 15 ตัว (`U+200B–200F`, `U+202A–202E`, `U+2066–2069`, `U+FEFF`); ตรวจ Collision 3 ชั้น (`casefold()`, `NFKC`, static `skeleton()` พับ `เเ->แ`, `า<->ๅ` นอก `ฤ/ฦ`, `๐<->0/O` และไทย-ลาว) พร้อมจำกัด script mixing ต่อ stem

### 2.4 นโยบายเลิกใช้และการย้ายโค้ดอัตโนมัติ — `DR-V120-04`

ระบบเลิกใช้รองรับการเปลี่ยนผ่านข้ามรุ่นอย่างปลอดภัยและย้อนกลับได้:

* **วงจร 4 ระยะ (SemVer 2.0.0):** (0) `advisory` (รายงานเมื่อ `--advisory`), (1) `warning` (ออก API ใหม่ใน `1.N` ก่อนเลิกใช้ใน `1.(N+1)` ห้ามออกใน PATCH; รายงานใน `--future-incompat` แม้ถูกระงับด้วย `# ระงับคำเตือน:`), (2) `hard-deprecation` (ใน Bridge Release MINOR สุดท้ายของ v1.x: error ยกเว้นชั่วคราวด้วย `ignoreDeprecations: "1.x"` หมดอายุใน v2.0.0), (3) `removed` (เฉพาะ MAJOR `v2.0.0`); กำกับด้วย `# เลิกใช้: id=... since=... remove_in=... replace=... url=...`, `# แปลงอัตโนมัติ: inline` และ `edition` (`"1.0"`, `"1.2"`)
* **สัญญา `Edit Patch JSON` (`thc check --migrate`):** ใช้ `offset_unit: "utf8_byte"` พร้อม `expected_file_sha256` และ `expected_deleted_utf8`, ห้าม `".."` ใน `artifact_uri`, แยก `safety_class` (`Safe`, `MayNotCompile`, `MayChangeBehavior`, `ManualOnly`, `Unknown`) จาก `suggested_applicability` (`MachineApplicable`, `MaybeIncorrect`, `HasPlaceholders`, `Unspecified`)
* **Multi-Pass & Loop Guards:** ย้ายทีละ hop (`1.0->1.1->1.2->2.0`) แล้ว re-parse; บังคับ `migrate-then-format`; ตรวจ overlap แบบ half-open `[start, end)` รวม zero-length insertion แบบ all-or-nothing ต่อ `atomic_group_id` เรียงแก้จากท้ายมาหน้า `(priority DESC, min_start ASC, min_end ASC, id ASC)`; กันลูปด้วย SHA-256 cycle detection + `--max-passes 10` + growth guard (คืน Exit Code 5 และ rollback) เขียนผ่าน sibling temp + `flush()` + `os.fsync()` + `os.replace()` + rollback journal

---

## 3. จุดเสี่ยงด้านความปลอดภัย, Edge Case และข้อห้ามเด็ดขาด

ข้อผิดพลาดสำคัญบน Windows, Pyodide และภาษาไทยที่ต้องป้องกันตั้งแต่ชั้นออกแบบมีดังนี้:

* **Unicode & Formatter (`DR-V120-01`):** ห้ามทำ `NFKC/NFKD` กับซอร์สโค้ดไทยเพราะสลาย `U+0E33` ถาวร และห้ามรัน NFC ก่อน WTT 2.0 L2; ต้องทดสอบช่วงวิกฤต `max_width` 16–19 ที่ความกว้าง `cell` (16) ต่างจาก `len()` (20), UTF-8 (44) และ cluster (12)
* **Windows Temp Cleanup & Path (`DR-V120-02`):** แก้ `PermissionError` ลบ `temp_dir` ด้วย `ResourceTracker` -> `gc.collect()` -> `shutil.rmtree` + retry backoff 5 รอบ (20, 40, 80, 160, 320 ms = 620 ms) แล้วจึงบันทึก `cleanup_failed`; แปลง `--filter` และชื่อไฟล์เป็น NFC เฉพาะตอนจับคู่ โดยเก็บ `raw_path` ไว้เปิดไฟล์
* **NTFS & Trojan Source (`DR-V120-03`):** บล็อกอักขระ `< > : " / \ | ? *`, `0x00–0x1F`, ADS (`:`), UNC (`\\`), Device (`\\.\`), Drive-relative (`C:tmp.thc`), ชื่ออุปกรณ์สงวน (`CON/PRN/AUX/NUL/COM1–9/COM¹–³/LPT1–9/LPT¹–³` รวมถึงมีนามสกุล), 8.3 short name (`~N`) และชื่อลงท้ายจุด/ช่องว่าง
* **Binary Patching (`DR-V120-04`):** อ่าน/เขียนแบบ binary (`"rb"/"wb"`) เพื่อคง BOM และ CRLF/LF รายบรรทัด, แปลงเฉพาะ `inserted_utf8` เป็น NFC, ตรวจ orphaned `Mn`/WTT 2.0 หลังแก้ และลดระดับเป็น `MayChangeBehavior` ทันทีหาก `touches_trivia` ครอบคอมเมนต์

---

## 4. เช็กลิสต์ Acceptance Criteria ที่ตรวจอัตโนมัติได้

ชุดทดสอบก่อนปล่อยรุ่น v1.2.0 ต้องผ่านเกณฑ์อัตโนมัติทุกข้อโดยไม่พึ่งพาไลบรารีภายนอกและคงความเข้ากันได้กับ CLI Contract v1.0:

- **[ ]** (`DR-V120-01`) `thc fmt` ผ่าน `I1–I6` บนคอมเมนต์ trailing/dangling, ทดสอบ `max_width` 16–19, ตรวจ idempotency ระดับ byte, Exit Code `0/1/2` และ fail-closed เมื่อ I1 หรือ I3 ล้มเหลว
- **[ ]** (`DR-V120-02`) `thc test` ผ่านทั้ง `--isolate=eval`, `subinterp`, `process` และ Pyodide fallback (`backend: "eval"`, `parallel_jobs: 1`), NDJSON/TAP v14 ไร้ `print` รั่ว, D-10 `$ref` (16/128/4KiB), Windows cleanup backoff (620 ms), NFC duplicate (`65`), `only_active` (`101`) และลำดับ Exit Code `70 > 71 > 64 > 66 > 65 > 124 > 101 > 0`
- **[ ]** (`DR-V120-03`) `thaicode.toml` ปฏิเสธคีย์แปลกปลอม/`..`, ตรวจ 3-color DFS และ `frozendict` shim (Python 3.14 / Pyodide 314.0.8), `thaicode.lock` โหมด `frozen` ตรวจ `raw bytes` SHA-256 และบล็อก NTFS/BiDi 15 ตัว/WTT 2.0/Homoglyph 3 ชั้นครบทุกกรณี
- **[ ]** (`DR-V120-04`) `thc check --migrate` ย้ายข้าม hop (`1.0->1.1->1.2->2.0`) แบบ `migrate-then-format`, ตรวจ `expected_file_sha256`, half-open overlap (all-or-nothing), `touches_trivia` guard และ cycle/`--max-passes 10` (Exit Code 5 + rollback journal)

---

## 5. จุดที่ต้นฉบับขัดแย้งกันหรือยังไม่สรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

รายการต่อไปนี้มีความขัดแย้งข้ามเอกสารหรือยังขาดหลักฐานยืนยันในชุด `DR-V120`:

1. **ความขัดแย้งของ CLI Exit Codes:** `DR-V120-01` (`0/1/2` แบบ Ruff) และ `DR-V120-04` (เสนอ `0/1/2` + `3/4/5/6` สำหรับ `--migrate`) ขัดแย้งกับ CLI Contract v1.0 ใน `DR-V120-02` (`0, 64, 65, 66, 70, 71, 101, 124`) `[Information Gap — ต้องตัดสินว่า subcommand fmt/migrate ใช้ 0/1/2 หรือแมปเข้า 64–124]`
2. **การชนกันของรหัสข้อผิดพลาด (`E540–E560`):** `DR-V120-03` เสนอรหัส `E540–E560` (21 รหัส) โดยระบุว่าต้องตรวจเทียบกับช่วง `E508–E599` ที่ใช้จริงในรีโป (`DR-V110-06`) `[Information Gap]`
3. **ฐานข้อมูลข้อกำหนดเดิม (`verified-invariants-core-and-unicode.md`):** ไฟล์เทียบข้อกำหนดเดิมไม่ได้อยู่ในคลังความรู้ของเซสชันนี้ จึงขาดการตรวจข้ามเอกสารกับคีย์เวิร์ด NFC 21 คำ, พฤติกรรม `text_display_width()` ต่อ `A`/`\t`/ZWJ และตาราง WTT 2.0 `CP(a,b)` ฉบับเต็ม `[Information Gap]`
4. **ผลรันบน Python 3.15 (UCD 17.0.0) และ Pyodide 314.0.8:** ข้อมูล `U+0E00..U+0E7F` ใน `DR-V120-01` วัดบน Python 3.11.8 (UCD 14.0.0) ส่วน `unidata_version` จริง, `O_NOFOLLOW`/`dir_fd` บน Pyodide 314.0.8 และ atomicity ของ `MoveFileEx` บน Windows ยังไม่มีผลทดสอบจริง `[UNVERIFIED — DROP จนกว่าจะรันทดสอบจริง]`
5. **สเปกอินเทอร์เฟซที่ยังไม่ครบ:** ขาดโครงสร้าง JSON จริงของ `thc check --json -` (`DR-V120-02`, `DR-V120-04`), อินเทอร์เฟซ `scripts/fuzz_thaicode.py` (`DR-V120-01`), รูปแบบ `# SKIP`/`# TODO`/`Bail out!` ใน TAP 14 (`DR-V120-02`) และ `confusables.txt` ทางการของ Unicode 17.0/18.0 (`DR-V120-03`) `[Information Gap]`
