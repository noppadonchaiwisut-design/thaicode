# ThaiCode v1.2.0: โมดูล/Lockfile, ความปลอดภัย Unicode 17/Homoglyph ไทย และนโยบายเลิกใช้/ย้ายโค้ด (`--migrate`)

คู่มือปฏิบัติการพร้อมใช้สำหรับเอเจนต์ปัญญาประดิษฐ์ (AI Agent) นี้กลั่นกรองข้อกำหนดทางสถาปัตยกรรม สัญญาความปลอดภัย และเกณฑ์ตรวจรับสำหรับ ThaiCode รุ่น v1.2.0 ภายใต้กรอบไร้การพึ่งพาภายนอก (Zero-Dependency) บนไลบรารีมาตรฐาน Python 3.15 (รองรับ CPython 3.14 และ Pyodide 314.0.8) และคง 21 คำสงวน (Zero-New-Keyword) โดยอ้างอิงเฉพาะเอกสารต้นฉบับที่กำหนด

## 1. ตารางตัดสินใจทางสถาปัตยกรรม (Architectural Decision Matrix)

การออกแบบระบบโมดูล ความปลอดภัยอักขระไทย และการย้ายโค้ดอัตโนมัติใน v1.2.0 ยึดหลักล้มเหลวแบบปิด (Fail-Closed) และทำซ้ำได้ตรงกันทุกไบต์ (Byte-Deterministic) เพื่อรองรับการเปลี่ยนผ่านสู่เอนจิน Rust (`thaicode-rs`) ใน v2.0.0

| แกนการตัดสินใจ | แนวทางที่เลือกใช้ใน v1.2.0 | เหตุผลและข้อแลกเปลี่ยนหลัก | ที่มา |
| :--- | :--- | :--- | :--- |
| โครงสร้างโปรเจกต์และไฟล์ล็อก (`thaicode.toml` + `thaicode.lock`) | ใช้ `thaicode.toml` เป็นรากโปรเจกต์ (ไม่อิง `.git`) คู่กับ `thaicode.lock` รูปแบบ TOML 1.0 เชิงกำหนด โหมดตั้งต้น `frozen` (fail-closed) และแบ่ง 3 เนมสเปซ (`มาตรฐาน/*`, `./` หรือ `../`, `[aliases]`) | อ่านด้วย `tomllib` ได้โดยไร้ไลบรารีภายนอก ตัดปัญหา `sys.path` แฝง และใช้รหัส `sha256` ของไบต์ดิบป้องกันการแก้ไฟล์ล็อกเงียบๆ | (`DR-V120-03`) |
| กลไก `confusables.txt` (UTS #39) และการผสมสคริปต์ (Script Mixing) | ใช้ระดับเข้มงวดปานกลาง (Moderately Restrictive) คู่คำเตือนตั้งต้น (Warn-by-Default) อนุญาต `{Latn, Thai}` เฉพาะตัวระบุทั่วไป แต่ปิดกั้น `{Thai, Lao}` และบังคับเลือกสคริปต์เดียวต่อชื่อโมดูล (Segment Stem) | ระดับเข้มงวดสูงก่อผลบวกลวง (False Positive) กับตัวแปรไทยปน ASCII ขณะที่ `skeleton()` ยุบรวม `ๅ`→`า` และ `แ`→`เเ` จึงใช้ได้เพียงตรวจชนเท่านั้น ห้ามใช้เป็นคีย์จัดเก็บ | (`DR-V120-07`, `DR-V120-03`) |
| ตารางทรานซิชัน WTT 2.0 `CP(a,b)` | บังคับตรวจลำดับ WTT 2.0 Level 2 (`ISC_STRICT`, เมทริกซ์ 17×17 = 289 สถานะ: X=17, A=73, S=29, C=18, R=152) **ก่อน** ทำ NFC ทุกครั้ง | กฎ `CP(LV, LV) = S` สกัดกั้น `เเ` ปลอมเป็น `แ` ตั้งแต่ชั้น Lexer และกัน `ก+่+ิ` (ccc=0,107,0) ที่ NFC ไม่สลับคืนให้ | (`DR-V120-07`, `verified-invariants-core-and-unicode.md`) |
| วงจรเลิกใช้ SemVer 4 ระยะ (4-Stage SemVer Deprecation Lifecycle) | `advisory` → `warning` → `hard-deprecation` (ในรุ่นสะพานเชื่อม) → `removed` (เฉพาะ v2.0.0) โดยประกาศผ่านคอมเมนต์เอกสาร (`# เลิกใช้:`) | รักษาคำสงวน 21 คำไว้ได้ครบ รองรับการระงับชั่วคราวในรุ่น Bridge (`ignoreDeprecations`) แต่ห้ามซ่อนจาก `--future-incompat` | (`DR-V120-04`) |
| สถาปัตยกรรมย้ายโค้ด (`Edit Patch JSON` & Multi-pass Convergence) | แบบผสมหลายรอบ (Hybrid Multi-Pass): ตัวจับคู่เชิงความหมาย/CST + ตัวเขียนแพตช์ระดับไบต์แบบธุรกรรม (Atomic Byte-Span Patch) + จัดรูปแบบทีหลัง (`--format`) | คงคอมเมนต์ภาษาไทย ช่องว่าง และ EOL เดิมได้ครบ 100% รันทีละ hop ข้ามรุ่น (`1.0→1.1→1.2→2.0`) โดยไม่ทำให้ offset เลื่อน | (`DR-V120-04`, `DR-V120-08`) |

## 2. ข้อกำหนดเชิงเทคนิคและสัญญาความปลอดภัย (Technical Specs & Safety Contracts)

ข้อกำหนดต่อไปนี้เป็นสัญญาบังคับระดับรันไทม์และเครื่องมือพัฒนาที่ต้องตรงกันทั้งบน CPython 3.14/3.15 และ Pyodide 314.0.8

### 2.1 ระบบโมดูลและไฟล์ล็อก (`DR-V120-03`)

1. **การป้องกันวงจรนำเข้า (3-Color DFS):** สร้างกราฟนำเข้าเชิงสถิต (Static Import Graph) จาก entrypoint ก่อนรันโค้ดระดับบนสุด ใช้สี `UNVISITED` / `VISITING` / `VISITED` (เรียงขอบตาม POSIX path เพื่อให้ cycle trace คงที่) หากพบวงจรให้ปฏิเสธทันทีก่อนสร้าง exports
2. **การแช่แข็ง Exports (`frozendict`):** ห่อ exports ด้วย `frozendict` (PEP 814 ใน Python 3.15 ซึ่งไม่สืบทอดจาก `dict`) และตรวจสอบชนิดด้วย `collections.abc.Mapping` พร้อมชั้นปรับความเข้ากันได้ (Compatibility Shim) สำหรับ Python 3.14 และ Pyodide 314.0.8
3. **ความถูกต้องระดับไบต์ดิบ (Raw Bytes SHA-256 & Open-Once):** `thaicode.lock` ต้องเป็น UTF-8 ไร้ BOM ใช้ LF (`\n`) เท่านั้น เรียงคีย์ตาม code point และเรียง `[[modules]]`/`[[assets]]` ตาม path คำนวณ `sha256` (64-char hex) และ `size` จาก **ไบต์ดิบก่อน decode UTF-8** รวมถึง `entries_sha256` (ไม่รวมฟิลด์ตัวเอง) ด้วยกระบวนการ Open-Once, Read-Bytes, Verify, Parse-In-Memory (เสริม `O_NOFOLLOW`/`dir_fd` บน POSIX)

### 2.2 ความปลอดภัย Unicode 17/18, NTFS และ Homoglyph ไทย (`DR-V120-03`, `DR-V120-07`, `verified-invariants-core-and-unicode.md`)

1. **ลำดับ WTT 2.0 ก่อน NFC:** ตรวจรูปต้องห้าม (`\u0E40\u0E40`, `\u0E4D\u0E32`) และลำดับ WTT 2.0 Level 2 บนสตริงดิบก่อนเรียก `unicodedata.normalize("NFC", raw)` เฉพาะหน่วยคำ มิฉะนั้น `วรรณยุกต์ (ccc=107) + สระล่าง (ccc=103)` จะถูก NFC สลับเป็นลำดับถูกอย่างเงียบๆ
2. **การบล็อกอักขระควบคุม `Cf`/BiDi 15 ตัว:** ปฏิเสธอักขระหมวด `Cf` ทั้งหมดในชื่อโมดูลและ path ได้แก่ `U+200B` (ZWSP), `U+200C` (ZWNJ), `U+200D` (ZWJ), `U+200E` (LRM), `U+200F` (RLM), `U+202A`–`U+202E` (LRE/RLE/PDF/LRO/RLO), `U+2066`–`U+2069` (LRI/RLI/FSI/PDI) และ `U+FEFF` (BOM) เพื่อปิดช่องโหว่ Trojan Source
3. **กติกาชื่อไฟล์ Windows NTFS:** ปฏิเสธ `..` หลุดราก, absolute/UNC/device paths (`\\.\`), อักขระ `< > : " / \ | ? *`, ช่องว่าง/จุดท้ายชื่อ, รูปแบบ 8.3 (`~<digits>`), และชื่ออุปกรณ์สงวน `CON`, `PRN`, `AUX`, `NUL`, `COM1`–`9`, `COM¹`–`³`, `LPT1`–`9`, `LPT¹`–`³` (รวมกรณีมีนามสกุล)
4. **คีย์ตรวจชนและ `skeleton()` ไทย–ลาว–ละติน:** สร้างคีย์ตรวจชน 3 ชั้นทั่วโปรเจกต์ ได้แก่ `casefold()`, `NFKC`, และ `skeleton()` แบบสถิตที่พับเฉพาะ `เเ`→`แ`, `า`↔`ๅ` (นอกบริบท `ฤ`/`ฦ`), `๐`↔`0`/`O` และคู่ไทย↔ลาว (`ก`/`ກ`, `ำ`/`ຳ` เป็นต้น) โดย **ห้ามพับพยัญชนะไทยคนละตัวที่ใช้งานจริง** (เช่น `ด` vs `ต`, `พ` vs `ผ`, `ฝ` vs `ฟ`, `ฎ` vs `ฏ`) และผูกฐานข้อมูล UCD ให้ตรงรุ่น `confusables.txt` (Python 3.15 = UCD 17.0.0; ถ้าใช้ 18.0.0 ต้องใช้ `unicodedata2`)

### 2.3 สัญญา `--migrate`, `touches_trivia`, Loop Guard และ Exit Code Mapping (`DR-V120-04`, `DR-V120-08`)

1. **Edit Patch JSON และ `touches_trivia`:** กำหนด `offset_unit: "utf8_byte"` (half-open `[start_byte, end_byte)`) พร้อม `expected_file_sha256` และ `expected_deleted_utf8` เป็น Optimistic Concurrency Guard; จัดกลุ่มแพตช์ด้วย `atomic_group_id` แบบ all-or-nothing เรียงใช้จาก `start_byte` มากไปน้อย หาก `touches_trivia` เป็นจริง (ช่วงลบครอบคอมเมนต์) ให้ **ลดระดับความปลอดภัยเป็น `MaybeIncorrect` (`MayChangeBehavior`)** ทันที
2. **Loop Guard 3 ชั้น:** ป้องกันการวนไม่รู้จบด้วย (ก) `--max-passes` (ค่าเริ่มต้น `10`) (ข) Content Hash Cycle Set (`sha256(src_k)`) จับวงจร `A↔B` ทันที และ (ค) Non-Contractive Growth Guard ตรวจขนาดไฟล์ขยายตัวผิดปกติ (เช่น `"a + b"` → `"((a + b))"`) เมื่อชนเกณฑ์ให้ rollback ทั้งไฟล์และคืนรหัสออก `5`
3. **Exit Code Mapping ของ `thc check --migrate` (`DR-V120-04`):** `0` (สำเร็จ/ไม่เหลือ patch ปลอดภัย), `1` (มี migration ค้างใน `--check`/`--dry-run`/`--diff` หรือแก้ไฟล์ขณะเปิด `--exit-non-zero-on-fix`), `2` (ใช้ flag/config ผิดหรือล้มเหลวผิดปกติ), `3` (พบ syntax error ขวางการแปลง), `4` (Git working tree มีแก้ค้างโดยไม่ใส่ `--allow-dirty`), `5` (ไม่ลู่เข้า/ชน cycle/rollback แล้ว), `6` (I/O error, atomic write พัง หรือ path traversal ถูกบล็อก) — *หมายเหตุ: ดูข้อขัดแย้งกับ CLI Contract v1.0 ในหัวข้อ 4*

## 3. เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria) และข้อห้ามเด็ดขาด (Guardrails)

การผ่านด่านทดสอบก่อนปล่อยรุ่น v1.2.0 ต้องยืนยันทั้งเกณฑ์เชิงบวกและการป้องกันความล้มเหลวเชิงโครงสร้าง

1. **ตรวจรับโมดูลและ Lockfile (`DR-V120-03`):** รัน `thc` ข้ามแพลตฟอร์มต้องผลิต `thaicode.lock` ตรงกันทุกไบต์; โหมด `frozen` ต้องล้มเหลวเมื่อพบโมดูลนอกล็อก, `size` เพี้ยน 1 ไบต์, BOM ต้นไฟล์, หรือ CRLF drift (`85b051d9...` 35 B vs `c6d758e7...` 36 B); ปฏิเสธ circular import ด้วย 3-color DFS ก่อนรันโค้ด
2. **ตรวจรับ Unicode & Homoglyph (`DR-V120-03`, `DR-V120-07`):** ปฏิเสธ `ก+่+ิ` และ `ก+่+ุ` ก่อน NFC; ปฏิเสธ `เเ`, `ํ+า`, อักขระ `Cf` 15 ตัว และชื่อผสมไทย–ลาว (`ກำนวณ` vs `คำนวณ`); อนุญาต `ดึง.thc` กับ `ตึง.thc` อยู่ร่วมกันได้โดยไม่เกิด false positive
3. **ตรวจรับ `--migrate` และ Fuzzing (`DR-V120-04`, `DR-V120-08`):** ผ่าน Exact Byte Idempotency (`sha256(M(y)) == sha256(y)`), จับ cycle/divergent expansion ภายใน ≤3 passes สำหรับ synergistic fixes, รัน `--migrate --format` ตามด้วย `thc fmt --check` ผ่านโดยกฎไม่ตีกัน, บังคับมีไฟล์ `.golden` ครบ, และย่อเคสพังด้วย Syntax-Guided Pruning + Grapheme-Atomic `ddmin` (`segment_thai_graphemes` + Oracle 3 ค่า `FAIL`/`PASS`/`UNRESOLVED` คง Bug Signature Hash)
4. **ข้อห้ามเด็ดขาด (Guardrails):**
   - **ห้ามใช้ NFKC/NFKD** แปลงซอร์สโค้ดหรือชื่อโมดูลทั้งไฟล์ (เพราะสลาย `U+0E33` เป็น `U+0E4D U+0E32` ขยาย +3 ไบต์ ทำลายดัชนี code point และความเท่ากันภายใต้ NFC) ให้ใช้ NFC เฉพาะกับ `inserted_utf8` หลังตรวจ WTT 2.0 เท่านั้น
   - **ห้ามเขียนทับหรือ Shadow `มาตรฐาน/*`:** ปฏิเสธชื่อโปรเจกต์หรือ `[aliases]` ที่ขึ้นต้นด้วย `มาตรฐาน/` และห้าม `frozendict` ของโมดูลเปิดช่องแก้ไขข้ามขอบเขต
   - **ข้อควรระวังการชนรหัส `E508–E599`:** `DR-V120-03` เสนอรหัสชั่วคราว `E540–E560` (21 รหัส) สำหรับระบบโมดูล/ล็อก/Unicode/TOCTOU โดยเว้น `E508–E539` และ `E561–E599` ไว้ แต่ระบุชัดว่าช่วง `E508–E599` ถูกจองสำหรับ v1.1+ จึง **ห้ามนำ `E540–E560` ไปใช้งานจริงโดยไม่ตรวจชนกับทะเบียนรหัสของ v1.1 (`bytes`/`resource`/`db`/`http`), `thc fmt` และ `thc test` ในคลังโค้ดหลักก่อน**

## 4. รายการจุดที่ต้นฉบับยังขัดแย้งหรือไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

1. **`[Information Gap]` เอกสาร `02-thaicode-cli-contract-spec-v1.0.md` ไม่ปรากฏในสมุดโน้ต:** ไม่สามารถตรวจสอบตาราง Exit Code ฉบับล็อก 8 ค่า (`0, 64, 65, 66, 70, 71, 101, 124`) โดยตรง ทำให้เกิด **ความขัดแย้ง** กับ Exit Code `0–6` ที่เสนอใน `DR-V120-04` (ซึ่งอิง Ruff `0–2` และขยาย `3–6`) จึงต้องสร้างตัวแปลง (CLI Adapter) ผูกรหัส `3–6` เข้ากับสัญญา CLI Contract v1.0 จริงก่อนปล่อยรุ่น
2. **`[Information Gap]` การจัดสรรช่วงรหัส `E508–E599` ข้ามเอกสาร:** `DR-V120-03` เสนอ `E540–E560` โดยระบุเองว่าเป็นข้อเสนอชั่วคราวและขาดรายการรหัสย่อยที่ใช้จริงแล้วใน v1.1, `thc fmt` และ `thc test` จึงยังไม่ถือเป็นรหัสล็อกถาวร
3. **`[Information Gap]` ตาราง WTT 2.0 ฉบับเต็มและ `confusables.txt` 17.0 vs 18.0:** ไม่สามารถดึงไฟล์ `confusables.txt` ฉบับเต็มรุ่น 17.0.0/18.0.0 (ขาดบรรทัดต้นทางของ `U+0E33`, `U+0E51`, `U+0ED0`, `U+0030`, `U+004F`) และขาดการผูกจุดรหัสไทยครบทั้ง 17 คลาสใน `src/thctype/wtt.c` ของ `libthai` รวมถึงยังไม่ยืนยัน `unicodedata.unidata_version` ของ CPython 3.14 และ Pyodide 314.0.8 (`DR-V120-07`, `DR-V120-03`)
4. **`[UNVERIFIED — DROP]` ตัวเลขหรือเกณฑ์ที่ยังไม่มีหลักฐานยืนยันในบริบทไทยโค้ด:** ไม่มี benchmark เปรียบเทียบ Text-Span Patching กับ Lossless CST บนภาษาไทย (`DR-V120-04`), ไม่มีเอกสารทางการยืนยันค่าคงที่ `MAX_ITERATIONS` ของ Ruff หรือความ atomicity ของ `MoveFileEx` บน Windows เทียบเท่า POSIX (`DR-V120-04`), และไม่มีการยืนยันพฤติกรรมเต็มของ `os.O_NOFOLLOW`/`dir_fd` บน Pyodide 314.0.8 (`DR-V120-03`)
