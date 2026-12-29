# Verified Invariants — Core, Unicode, AST, Resolver & ThaiDict (On-Demand)

> ย้ายออกจาก `project-07-thaicode/AGENTS.md` (หมวด 2 และหมวด 6 เดิม) เพื่อให้กติกาชั้น 3 กระชับ โหลดไฟล์นี้เฉพาะเมื่อแก้ไข `lexer`, `parser`, `resolver`, `evaluator`, `text_width`, `ast_nodes`, หรือ `stdlib/`

## 1. กฎเหล็กด้าน Unicode ภาษาไทยและพิกัดสายตา (`v0.1+` Verified Invariants)

- **WTT 2.0 ก่อน NFC เสมอ:** ในการตรวจตัวระบุภาษาไทย (`validate_thai_identifier`) ต้องตรวจรูปต้องห้าม (`\u0E40\u0E40`, `\u0E4D\u0E32`) และลำดับ **WTT 2.0 Level 2 บนสตริง `raw` ก่อน** แล้วจึงค่อยเรียก `unicodedata.normalize("NFC", raw)` เฉพาะหน่วยคำ — ห้ามทำ NFC ก่อนตรวจลำดับ เพราะ Unicode Canonical Ordering จะแอบสลับ `วรรณยุกต์ (ccc=107) + สระล่าง (ccc=103)` ให้กลายเป็นลำดับถูกจนหลุดรอด `E102`
- **ห้ามใช้ `unicodedata.combining()` วัดความกว้าง 0:** สระไทยหมวด `Mn` จำนวน 9 จาก 16 ตัวมีค่า `combining() == 0` ให้ตรวจผ่าน `unicodedata.category(ch) in {"Mn", "Me", "Cf", "Cc"}` และให้สระอำ `U+0E33` กว้าง `1`
- **ห้ามใช้ `str.expandtabs()` และ `str.splitlines()` ในระบบ Diagnostics:**
  - ใช้ `thaicode.text_width.expand_tabs_visual(tab_width=4)` แทน `str.expandtabs()` เพื่อให้ตัวชี้ `^` ตรงคอลัมน์สายตาเมื่อมีสระ/วรรณยุกต์นำหน้าแท็บ
  - ตัดบรรทัดซอร์สโค้ดเฉพาะ `\r\n`, `\n`, `\r` เท่านั้น ห้ามใช้ `str.splitlines()` เพราะ Python แอบตัดบรรทัดตรง `U+2028`/`U+2029`
- **แยก `col` กับ `display_col` ในการทดสอบ:** พิกัด `SourceSpan` เป็น 1-based แบบครึ่งเปิด `[start, end)` โดย `col` นับ code point ส่วน `display_col` นับความกว้างสายตา (เช่น `ให้` ยาว 3 code points แต่กว้าง 2 คอลัมน์สายตา)

## 2. กฎเหล็กสถาปัตยกรรม Static Resolver, AST และ `ThaiDict` (`v0.2+` Verified Invariants)

- **AST Identity (`@dataclass(eq=False, slots=True)`):** โหนด AST ทุกตัวใน `src/thaicode/ast_nodes.py` ต้องใช้ `@dataclass(eq=False, slots=True)` ห้ามใช้ `frozen=True` ที่มี `eq=True` ปริยาย เพื่อให้ตาราง `locals: dict[ASTNode, int]` แฮชตามเอกลักษณ์ออบเจ็กต์ (`id`) ไม่เกิดการเขียนทับระยะห่างเฟรมของโหนดคนละตำแหน่ง (คงชื่อคลาส `IdentifierExpr` เดิม)
- **`ForStmt` 2-Frame Matching (`Resolver` ↔ `Evaluator`):** ทุก `_begin_scope()` ใน `src/thaicode/resolver.py` ต้องจับคู่ 1-ต่อ-1 กับ `Environment(enclosing=...)` ใน `src/thaicode/evaluator.py` โดยเฉพาะ `ForStmt` ที่สร้าง `loop_env` (เก็บตัวแปรนับ) ซ้อนด้วย `body_env` (รันเนื้อหา) — ห้ามยุบเหลือ 1 สโคปใน `Resolver` มิฉะนั้น `distance` ภายในลูปจะคลาด 1 ชั้นทันที
- **กฎแยก `AssignStmt` vs `IndexAssignStmt` และขอบเขตลูปในฟังก์ชัน:** ใน `resolver.py` ห้ามเรียก `_resolve_local` ที่ตัว `IndexAssignStmt` แต่ให้ resolve `target`, `index`, `value` เพื่อให้ `IdentifierExpr` ด้านในได้รับระยะห่างเฟรมของตัวเอง และใน `_resolve_function()` ต้องบันทึกและรีเซ็ต `_loop_depth = 0` ชั่วคราวเสมอเพื่อดัก `หยุด`/`ข้าม` ในฟังก์ชันซ้อนในลูปด้วย `E252`
- **`ThaiDict` (`_BoolKey`, NFC Fast-Path, `_mutation_version`) และ `int_max_str_digits`:**
  - แยกเฉพาะ `bool` ด้วย Zero-Allocation Singleton `_BoolKey` (`_TRUE_KEY`/`_FALSE_KEY`) เพื่อคง `PyDictUnicodeEntry` ของคีย์ `str` (ตรวจ `unicodedata.is_normalized("NFC", ...)` ก่อนแปลง NFC) และปฏิเสธ `NaN`/ชนิดเปลี่ยนค่าได้ด้วย `E302`
  - เพิ่ม `_mutation_version` เฉพาะเมื่อเพิ่มคีย์ใหม่หรือลบคีย์ (ไม่เพิ่มเมื่อแก้ค่าคีย์เดิม) เพื่อดัก Same-Size Mutation ระหว่างวนซ้ำด้วย `E307` และตกแต่ง `__repr__` ด้วย `@reprlib.recursive_repr`
  - ใช้ `type(val) is int` (`TypeGuard[int]`) ตรวจดัชนีรายการ และดัก `ValueError` จาก `int_max_str_digits` (>4,300 หลัก) ใน `_format_value_impl` ให้คืน `LangRuntimeError (E302)` เสมอ

## 3. กฎเพิ่มเติมจาก `v1.0.2` — Additive JSON Diagnostics & Auto-Fix Safety

- **BOM Shift & Cross-Module `secondary_span`:** `compute_span_json()` ต้องชดเชยตำแหน่ง UTF-8 BOM เสมอ; ฟังก์ชันและ closure ที่ถูกเรียกข้ามโมดูลต้องเก็บ `decl_source` และ `decl_filename` ใน `UserFunction` แล้วส่งเข้า `make_e302`/`make_e304` และ `web_bridge.py` เพื่อให้ `secondary_span` ชี้กลับไปยังไฟล์และซอร์สต้นทางจริง (ไม่ใช่ไฟล์ผู้เรียก)
- **เกณฑ์ `MachineApplicable` แบบ Fail-Closed:**
  - คำแนะนำแปลงตัวระบุไทย/ตัวเลขไทยใน Lexer ต้องผ่าน `_is_valid_thai_identifier_candidate()` (ตรวจ WTT 2.0), `_try_thai_numeral_to_ascii()` (`MAX_INT_LITERAL_DIGITS` + finite float), และ delimiter depth guard สำหรับ `# → //`
  - คำแนะนำ `and`/`or` ใน Parser ต้องเปิด `allow_logical_hint=True` เฉพาะตำแหน่งนิพจน์เท่านั้น (ปิดในตำแหน่งคำสั่ง/ไวยากรณ์อื่น) เพื่อไม่ให้เครื่องมือแก้โค้ดอัตโนมัติทำโค้ดพัง

## 4. กฎเพิ่มเติมจาก `v1.2.0` — UAX #29 Exact Table, Formatter (`thc fmt`) & Pre-NFC Lockfile Security

> `EXPIRES: 2027-06-27` | แหล่งที่มา: `Session 95dc3307-0a60-49b8-9ccb-ea77674dd5ac` (`v1.2.0` Audit `R1`–`R7`)

- **UAX #29 `Extended_Pictographic` Exact Parity (`src/thaicode/_compat.py`):** ห้ามประมาณค่า `Extended_Pictographic` ด้วยช่วงกว้างอย่าง `0x1F000..0x1FAFF` หรือ `unicodedata.category(ch) == "So"` ใน fallback ของ Python 3.14 / Pyodide (จะเหมารวม Regional Indicator `🇹🇭`, Emoji Modifier `🏻`, และอักษรสัญลักษณ์ `①`/`Ⓐ` จนฉีกธงชาติหรือรวมผิดใน `GB11`) — ให้ใช้ตารางช่วง UCD 17.0.0 ที่แน่นอนผ่าน `bisect_right` ซึ่งตรวจตรง 100% ตลอด `1,112,064` Unicode scalars กับ `unicodedata.iter_graphemes()` ของ Python 3.15
- **Formatter Comment Order & Multi-EOL (`src/thaicode/formatter/printer.py`):**
  1. ห้ามใช้ `str.find("\n")` หรือ `str.count("\n")` ในการสแกนหัวบล็อก/วงเล็บ (เช่น `_find_func_param_parens`) — ต้องรองรับ `\r\n`, `\r`, `\n` ตรงกับ `lexer.py` และ `split_lines_strict()` เพื่อไม่ให้ไฟล์ CR-only (`\r`) พังด้วย `E640`
  2. ในนิพจน์ผสม (`BinaryExpr`, `LogicalExpr`, `UnaryExpr`, `IndexExpr`, `IndexAssignStmt`, `GetAttrExpr`, `CallExpr`, `DictLiteralExpr`) ต้องบริโภคคอมเมนต์ตรงกลาง **ระหว่าง** การพิมพ์ลูกซ้ายกับลูกขวา (`callee` ก่อน `args`, `k` ก่อน `v`, `target` ก่อน `[`) และห้ามให้ `outer_span` ไปทับช่วงที่ลูกบริโภคแล้ว เพื่อไม่ให้ลำดับคอมเมนต์สลับและติด Fail-Closed `E640`
- **Pre-NFC Raw Validation & Open-Once Lockfile (`project_lock.py`, `unicode_security.py`):**
  - ตรวจ `WTT 2.0 CP(a,b)` 17×17, `Cf`/BiDi 15 ตัว (`E620`), ชื่ออุปกรณ์ NTFS (`E624`) และ `/` หรือ `\` นำหน้า (`E626`) บน **สตริงดิบ (รวม prefix alias suffix และชื่อไฟล์ใน `generate_lockfile`) ก่อนทำ `NFC` หรือ `Path.resolve()`**
  - คำนวณ `sha256` ของ `thaicode.lock` จากไบต์ดิบ Open-Once (`read_verified_bytes()`) ก่อนถอดรหัส UTF-8 และใช้ 3-Color DFS จับ circular import ก่อนรันโค้ดระดับบนสุด (`E605`)
