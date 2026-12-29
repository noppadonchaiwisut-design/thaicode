# เอกสารสเปกส่วนเสริมไฮไลต์สีโค้ด ภาษาไทยโค้ด (ThaiCode) รุ่น v0.5

*(ThaiCode Declarative IDE Syntax Highlighting Specification — TextMate Grammar v0.5.0)*

| หัวข้อ | รายละเอียด |
| :--- | :--- |
| **ชื่อส่วนเสริม** | `thaicode-syntax` (`ThaiCode Syntax Highlighting`) |
| **รุ่นเป้าหมาย** | `v0.5.0` (ต่อยอดจากฐานตัวแปลภาษา `v0.4.0` ที่ผ่าน `203/203` เทสต์ — ไม่แก้ไขแกนตัวแปลภาษา `src/thaicode/`) |
| **ตำแหน่งจัดเก็บในโปรเจกต์** | `editors/thaicode-syntax/` (อยู่ใน `project-07-thaicode` และรวมเข้าจุดสำรอง `.zip` รุ่น `v0.5.0`) |
| **รูปแบบสถาปัตยกรรม** | ส่วนเสริมเชิงประกาศ (`Declarative Language Extension` ใช้ 3 ไฟล์หลัก, ไม่ใช้โค้ด `JS/TS`, ไม่พึ่ง `LSP`) |
| **เอกสารอ้างอิงหลัก** | `dr-thai-lang-10-syntax-highlighting-textmate.md`, `02-thaicode-language-spec-v0.3.md`, `02-thaicode-language-spec-v0.4.md`, `STATE.md`, `AGENTS.md` |
| **ขอบเขตที่ตัดออกใน v0.5.0** | `Static Web Playground (Pyodide)` (ยกไป `v0.6.0`), `Language Server Protocol (LSP)`, การเผยแพร่ขึ้น Marketplace |

---

## 1. ข้อเท็จจริงที่ยืนยันจากซอร์สโค้ดจริง (`Verified Facts`)

ตรวจสอบตรงกับซอร์สโค้ดจริงใน `src/thaicode/tokens.py`, `src/thaicode/lexer.py`, และ `src/thaicode/builtins.py` ของรุ่น `v0.4.0`:

1. **เอนจิน TextMate (`vscode-textmate` / `vscode-oniguruma`):**
   - `VS Code` และ `Antigravity IDE` ใช้ `Oniguruma 6.9.8` (`Unicode 14.0`) และจะ **ไม่แจ้งข้อผิดพลาดออกมาเมื่อแพตเทิร์น Regex คอมไพล์ไม่ผ่าน** (Silent Failure)
   - **ห้ามใช้ `\b`** กับคำสงวนไทย, **ห้ามใช้ Variable-Width Lookbehind** (เช่น `(?<!\.\s*)`), และ **ห้ามใช้ `\uXXXX` แบบสอง Backslash** ในแพตเทิร์น Oniguruma
   - ใช้ **Strategy S6**: Fixed-Width Negative Lookbehind และ Negative Lookahead ความกว้าง `1` อักขระ:
     `(?<![\p{Thai}\p{Mn}A-Za-z0-9_])(?:...)(?![\p{Thai}\p{Mn}A-Za-z0-9_])`
   - เรียงคำสงวนและฟังก์ชันมาตรฐานจาก **ยาวไปสั้น (`Longest-First`)** คู่กับ **Atomic Identifier Matching** เพื่อป้องกันการตัดโทเคนกลางคลัสเตอร์พยัญชนะ+สระ/วรรณยุกต์หมวด `Mn` (`16` ตัว) และสระอำ (`U+0E33`) ตามข้อกำหนด `W3C CSS Text Level 4`

2. **คำสงวนมาตรฐาน `21` คำ (`src/thaicode/tokens.py`, รูป `NFC`, นโยบายคำเดียวมาตรฐาน):**
   - ควบคุมลำดับการทำงาน (`13` คำ): `หรือถ้า`, `ไม่งั้น`, `ขณะที่`, `สำหรับ`, `คืนค่า`, `นำเข้า`, `หยุด`, `ข้าม`, `เป็น`, `ถ้า`, `ถึง`, `จาก`, `จบ`
   - ประกาศตัวแปรและฟังก์ชัน (`2` คำ): `นิยาม`, `ให้`
   - ตัวดำเนินการตรรกศาสตร์ (`3` คำ): `หรือ`, `และ`, `ไม่`
   - ค่าคงที่ภาษา (`3` คำ): `จริง`, `เท็จ`, `ว่าง`
   - *คำเดิมที่ยกเลิกแล้ว (`ฟังก์ชัน`, `มิฉะนั้น`, `ทำซ้ำ`, `แสดงผล` ฯลฯ) เป็นตัวระบุธรรมดา ห้ามไฮไลต์เป็นคำสงวน*

3. **ฟังก์ชันมาตรฐานกลาง `16` ตัว (`src/thaicode/builtins.py`, รูป `NFC`):**
   - เรียงยาวไปสั้น: `ค่าสัมบูรณ์`, `รายการคีย์`, `รากที่สอง`, `เพิ่มท้าย`, `ตรวจชนิด`, `ข้อความ`, `ตัดช่วง`, `ดึงท้าย`, `ตัวเลข`, `มีคีย์`, `ลบคีย์`, `ปัดลง`, `ขนาด`, `ชนิด`, `เวลา`, `แสดง`
   - ไฮไลต์เป็น `support.function.builtin.thaicode` **เฉพาะเมื่ออยู่หน้า `(`** (`(?=[ \t]*\()`) **และไม่อยู่หลัง `.`** (`(?<![\p{Thai}\p{Mn}A-Za-z0-9_.])`)

4. **กฎคอมเมนต์ สตริง Escape ตัวเลข ตัวดำเนินการ และตัวคั่น (`src/thaicode/lexer.py`):**
   - **คอมเมนต์:** เฉพาะคอมเมนต์บรรทัดเดียว `// ...` จนจบบรรทัด (ไม่มี Block Comment `/* ... */`)
   - **สตริง:** รองรับอัญประกาศคู่ `"..."` และอัญประกาศเดี่ยว `'...'` เฉพาะบรรทัดเดียว (`\n`/`\r` ในสตริงเป็น `E103`)
   - **ลำดับ Escape ที่รองรับจริง (`_scan_escape`):** `\\`, `\"`, `\'`, `\n`, `\t`, `\r`, `\uXXXX` (เลขฐานสิบหก 4 หลัก), และ `\UXXXXXXXX` (เลขฐานสิบหก 8 หลัก); ลำดับอื่นนอกเหนือจากนี้เป็น Escape ผิดรูปแบบ (`invalid.illegal.escape.thaicode`)
   - **ตัวเลข:** เฉพาะเลขอารบิก `0–9` แบบจำนวนเต็ม `[0-9]+` และทศนิยม `[0-9]+\.[0-9]+` (ไม่รองรับเลขไทยเป็นค่าคงที่, ไม่รองรับ `.5`, `5.`, `1e5`, `0x10`)
   - **ตัวดำเนินการ `13` ตัว:** `**`, `==`, `!=`, `<=`, `>=`, `+`, `-`, `*`, `/`, `%`, `=`, `<`, `>` *(ไม่มี `&&`, `||`, `!`)*
   - **ตัวคั่น `9` ตัว:** `(`, `)`, `[`, `]`, `{`, `}`, `:`, `,`, `.`
   - **ตัวระบุ (`ID_Start` / `ID_Continue`):** ขึ้นต้นด้วย `[ก-ะาเ-ๆA-Za-z_]` (`U+0E01–U+0E30`, `U+0E32`, `U+0E40–U+0E46`, `A-Za-z_`) และต่อเนื่องด้วยตัวอักษรไทย, สระ/วรรณยุกต์หมวด `Mn` ครบ 16 ตัว, สระอำ `U+0E33`, เลขไทย `๐–๙` (`U+0E50–U+0E59`), และ `A-Za-z0-9_`

---

## 2. โครงสร้างไดเรกทอรีและไฟล์ส่วนเสริม (`editors/thaicode-syntax/`)

```text
editors/thaicode-syntax/
├── package.json                       # Extension Manifest (name, version 0.5.0, engines.vscode ^1.90.0)
├── language-configuration.json        # // comment, (), [], {}, "", '', wordPattern + indentationRules (JS RegExp safe)
├── syntaxes/
│   └── thaicode.tmLanguage.json       # TextMate Grammar (Oniguruma Strategy S6, scopeName: source.thaicode)
└── qa/
    └── edge_cases.thc                 # ไฟล์ทดสอบเคสขอบอักขระไทย 21 คำสงวน + 16 ฟังก์ชันมาตรฐาน + โมดูล (รันได้จริง)
```

---

## 3. สถาปัตยกรรม TextMate Grammar และลำดับความสำคัญของกฎ

### 3.1 ลำดับความสำคัญในระดับบนสุด (`patterns`)
1. `#comments` — `//` คอมเมนต์บรรทัดเดียว (`comment.line.double-slash.thaicode`)
2. `#strings` — สตริง `"..."` (`string.quoted.double.thaicode`) และ `'...'` (`string.quoted.single.thaicode`) พร้อม `#string-escapes` (`constant.character.escape.thaicode` และ `invalid.illegal.escape.thaicode`) และจบที่ `(?=$)` หากลืมปิดอัญประกาศเพื่อกันสีไหลข้ามบรรทัด
3. `#function-declaration` — จับคู่ `นิยาม <ชื่อฟังก์ชัน>` ให้ `นิยาม` เป็น `storage.type.function.thaicode` และ `<ชื่อฟังก์ชัน>` เป็น `entity.name.function.thaicode`
4. `#keywords` — จับคู่คำสงวนมาตรฐานครบ `21` คำ ด้วย `Strategy S6` เรียงยาวไปสั้น
5. `#builtins` — จับคู่ฟังก์ชันมาตรฐานกลางครบ `16` ตัว เฉพาะหน้า `(` และไม่หลัง `.` เป็น `support.function.builtin.thaicode`
6. `#function-calls` — จับคู่การเรียกฟังก์ชันผู้ใช้และฟังก์ชันสมาชิกหลัง `.` เป็น `entity.name.function.thaicode`
7. `#member-access` — จับคู่การเข้าถึงสมาชิก `.ชื่อสมาชิก` เป็น `punctuation.accessor.thaicode` + `variable.other.property.thaicode`
8. `#numbers` — จับคู่จำนวนจริง (`constant.numeric.float.thaicode`) และจำนวนเต็ม (`constant.numeric.integer.thaicode`)
9. `#identifiers` — **Atomic Identifier Matching** จับทั้งคำรวดเดียว (`[ก-ะาเ-ๆA-Za-z_][\p{Thai}\p{Mn}A-Za-z0-9_]*`) เป็น `variable.other.thaicode` เพื่อคงคลัสเตอร์ `Mn` และ `U+0E33` ใน `<span>` เดียว
10. `#operators` — จับคู่ตัวดำเนินการ `13` ตัว (2 อักขระ `==`, `!=`, `<=`, `>=`, `**` ก่อน 1 อักขระ)
11. `#punctuation` — จับคู่ตัวคั่น `9` ตัว (`()`, `[]`, `{}`, `:`, `,`, `.`)

### 3.2 ตารางแมป Scope มาตรฐาน (Theme-Compatible Scopes)

| โครงสร้างภาษา | TextMate Scope |
| :--- | :--- |
| คอมเมนต์ `//` | `comment.line.double-slash.thaicode` |
| สตริง `"..."` / `'...'` | `string.quoted.double.thaicode` / `string.quoted.single.thaicode` |
| Escape ที่ถูกต้อง / ผิดรูปแบบ | `constant.character.escape.thaicode` / `invalid.illegal.escape.thaicode` |
| คำสงวนควบคุม (`ถ้า`, `หรือถ้า`, `ไม่งั้น`, `ขณะที่`, `สำหรับ`, `ถึง`, `หยุด`, `ข้าม`, `คืนค่า`, `จบ`, `นำเข้า`, `จาก`, `เป็น`) | `keyword.control.thaicode` |
| คำสงวนประกาศตัวแปร (`ให้`) / ฟังก์ชัน (`นิยาม`) | `storage.type.thaicode` / `storage.type.function.thaicode` |
| ตัวดำเนินการตรรกะ (`และ`, `หรือ`, `ไม่`) | `keyword.operator.logical.thaicode` |
| ค่าคงที่ (`จริง`, `เท็จ` / `ว่าง`) | `constant.language.boolean.thaicode` / `constant.language.null.thaicode` |
| ฟังก์ชันมาตรฐานกลาง `16` ตัว (หน้า `(` และไม่หลัง `.`) | `support.function.builtin.thaicode` |
| ชื่อฟังก์ชันหลัง `นิยาม` และการเรียกฟังก์ชัน | `entity.name.function.thaicode` |
| ตัวเลขทศนิยม / จำนวนเต็ม | `constant.numeric.float.thaicode` / `constant.numeric.integer.thaicode` |
| ตัวระบุทั่วไป (Atomic Identifier) | `variable.other.thaicode` |
| สมาชิกหลัง `.` | `variable.other.property.thaicode` |
| ตัวดำเนินการเปรียบเทียบ / คณิตศาสตร์ / กำหนดค่า | `keyword.operator.comparison.thaicode` / `keyword.operator.arithmetic.thaicode` / `keyword.operator.assignment.thaicode` |
| ตัวคั่นและวงเล็บ | `punctuation.accessor.thaicode`, `punctuation.separator.comma.thaicode`, `punctuation.separator.key-value.thaicode`, `punctuation.section.{parens,brackets,braces}.{begin,end}.thaicode` |

### 3.3 ข้อกำหนด `language-configuration.json` (JavaScript RegExp Safety)
- เนื่องจาก `VS Code` / `Antigravity IDE` คอมไพล์ `wordPattern` และ `indentationRules` ด้วย **JavaScript `RegExp`** (ไม่ใช่ Oniguruma) จึงใช้ช่วงอักขระ BMP โดยตรง (`\u0E01-\u0E3A\u0E40-\u0E4E\u0E50-\u0E59`) แทน `\p{Thai}` และหลีกเลี่ยง Lookbehind เพื่อความเข้ากันได้ 100%

---

## 4. เกณฑ์การตรวจรับรอง (Verification Matrix)

### 4.1 การตรวจอัตโนมัติ (`tests/test_ide_syntax_extension.py`, Zero-Dependency `unittest`)
1. ไฟล์ JSON ทุกไฟล์ (`package.json`, `language-configuration.json`, `syntaxes/thaicode.tmLanguage.json`) และ `qa/edge_cases.thc` ต้องเป็น `UTF-8` ไร้ `BOM` และไม่มีคีย์ JSON ซ้ำซ้อน
2. ตรวจสอบเมทาดาต้า `package.json`: `version == "0.5.0"`, `engines.vscode == "^1.90.0"`, นามสกุล `.thc`, พาธ `./language-configuration.json` และ `./syntaxes/thaicode.tmLanguage.json` มีอยู่จริง
3. ตรวจสอบความตรงกัน 100% ระหว่าง `thaicode.tmLanguage.json` กับ `thaicode.tokens.KEYWORDS` (ครบ `21` คำ ไม่มีขาดหรือเกิน) และ `thaicode.builtins.create_default_builtins().names()` (ครบ `16` ตัว ไม่มีขาดหรือเกิน)
4. ตรวจสอบลำดับ `Longest-First` ในทุก Alternation, ตรวจไม่พบ `\b`, ไม่พบคำสงวนเก่า (`ฟังก์ชัน`, `มิฉะนั้น`, `ทำซ้ำ`), ไม่พบ `&&`/`||`, และไม่พบ `\uXXXX` แบบสอง Backslash ใน Grammar
5. ตรวจสอบว่า `qa/edge_cases.thc` ผ่านการตัดคำและรันจริงด้วยตัวแปลภาษา `ThaiCode` (`exit 0`, ไม่มีข้อผิดพลาด)

### 4.2 การตรวจด้วยสายตาบน Antigravity IDE (`Scope Inspector`)
1. เปิดไฟล์ `editors/thaicode-syntax/qa/edge_cases.thc` ใน `Antigravity IDE` (หลังรีโหลดหน้าต่าง `Developer: Reload Window`)
2. กด `Ctrl+Shift+P` → เลือก **`Developer: Inspect Editor Tokens and Scopes`**
3. ตรวจยืนยันทั้งธีมมืดและธีมสว่าง:
   - คำสงวน `21` คำได้ Scope ตรงตาราง, คำฝังอย่าง `ผู้ให้`/`หรือถ้าไม่`/`คำนิยาม` เป็น `variable.other.thaicode` ทั้งคำ
   - `นิยาม กำไรสุทธิ๑` แยก `storage.type.function.thaicode` กับ `entity.name.function.thaicode` โดยไม่ฉีกสระ/วรรณยุกต์ `ำ`, `ุ`, `ิ`, `์`
   - `แสดง(...)` เป็น `support.function.builtin.thaicode`, ส่วน `เงิน.แสดง(...)` และตัวแปร `ขนาด = 99` ไม่ติด Scope Builtin
   - คำเก่า `ฟังก์ชัน`, `มิฉะนั้น` แสดงเป็นตัวระบุธรรมดา (`variable.other.thaicode`)
