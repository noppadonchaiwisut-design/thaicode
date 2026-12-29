# ThaiCode v2.1.1 Compact AI Context (lang_spec 2.0.0, CLI 1.0)

## 1. PRIMACY — Hard Rules & Verification Loop
- **NO Python/JS syntax:** never use `def`, `function`, `let`, `var`, `if`, `elif`, `else`, `while`, `for..in`, `return`, `and`, `or`, `not`, `True`, `False`, `None`, `print`, `#` comments, `:` block headers, or `//` floor-div (`//` = line comment).
- **NO removed Thai words:** never use `ฟังก์ชัน`, `มิฉะนั้น`, `ทำซ้ำ`, `แสดงผล`, `รับค่า`.
- **Blocks & Commas:** close `ถ้า`/`ขณะที่`/`สำหรับ`/`นิยาม` with `จบ`. Trailing comma allowed ONLY in `{...}` (NEVER `[]`/`()`).
- **Types & Money:** `จริง != 1`, `เท็จ != 0`, `จริง + 1`->`E302`. Only `ว่าง`/`เท็จ` are falsy. NEVER pass `float` to `"มาตรฐาน/เงินบาท"` (pass strings `"19.50"`).
- **Unicode:** ASCII `0-9` literals only (`๐-๙` only in identifier suffix like `ค่า๑`). Single `ำ` (`U+0E33`), never `\u0E4D\u0E32`, never `เเ`.
- **Loop:** `thc check --json -- <f.thc>` -> `thc run --json --no-input --timeout 5 -- <f.thc>`. Exit `65` = fix `.thc` (<=3 tries). Exit `70`/`101` = engine bug -> **STOP**.

### 21 Keywords (NFC)
**module:** `นำเข้า` `จาก` `เป็น` | **variable:** `ให้` | **branch:** `ถ้า` `หรือถ้า` `ไม่งั้น` | **loop:** `ขณะที่` `สำหรับ` `ถึง` `หยุด` `ข้าม` | **function:** `นิยาม` `คืนค่า` | **block:** `จบ` | **logic:** `และ` `หรือ` `ไม่` | **literal:** `จริง` `เท็จ` `ว่าง`

## 2. MIDDLE — Mini-EBNF, 10 Types, 16 Built-ins & 8 Stdlib Modules
```ebnf
Import := "นำเข้า" STR "เป็น" ID | "จาก" STR "นำเข้า" ID ["เป็น" ID] {"," ...} // Top-level (E255)
Stmt   := "ให้" ID "=" E | (ID | E "[" E "]") "=" E | "คืนค่า" [E] | "หยุด" | "ข้าม"
Block  := "ถ้า" E NL B {"หรือถ้า" E NL B} ["ไม่งั้น" NL B] "จบ" | "ขณะที่" E NL B "จบ"
        | "สำหรับ" ID "=" E "ถึง" E NL B "จบ" | "นิยาม" ID "(" [ID {"," ID}] ")" NL B "จบ"
Prec   := หรือ < และ < ไม่ < (== != < > <= >= non-assoc) < (+ -) < (* / %) < (** right) < (() [] .)
```
- **10 Types (`ชนิด(v)`):** `ว่าง`, `ตรรกะ`, `ตัวเลข`, `ข้อความ`, `รายการ`, `พจนานุกรม`, `ฟังก์ชัน`, `โมดูล`, `ไบต์`, `ทรัพยากร`. `%` = floored mod; float overflow->`E302`; `-0.0`->`0.0`; `สำหรับ` binds fresh frame per iteration; strings immutable & code-point indexed; `ThaiDict` ordered, `_BoolKey`, rejects `NaN`/mutable keys; module exports exclude `_private` and are read-only (`E205`).

### 16 Core Built-ins
`แสดง(...ค่า)`; `ข้อความ(ค่า)`; `ชนิด(ค่า)`; `ตรวจชนิด(ค่า, ชื่อชนิด)`; `ตัวเลข(ค่า)`; `ขนาด(ชุด)`; `เพิ่มท้าย(รายการ, ค่า)`; `ดึงท้าย(รายการ)`; `ตัดช่วง(ชุด, เริ่ม, จบ)`; `ค่าสัมบูรณ์(x)`; `รากที่สอง(x)`; `ปัดลง(x)`; `เวลา()`; `มีคีย์(พจนานุกรม, คีย์)`; `รายการคีย์(พจนานุกรม)`; `ลบคีย์(พจนานุกรม, คีย์)`

### 8 Thai Stdlib Modules (`context_index.json` for full v1.1 opts)
- **`"มาตรฐาน/ไฟล์"`**: `ตรวจเส้นทางปลอดภัย`, `มีไฟล์`, `อ่านข้อความ`, `เขียนข้อความ`, `ต่อท้ายข้อความ`
- **`"มาตรฐาน/JSON"`**: `แปลงเป็น_JSON`, `อ่าน_JSON`, `อ่านไฟล์_JSON`, `เขียนไฟล์_JSON`
- **`"มาตรฐาน/วันที่"`**: `เวลาไทยตอนนี้`, `ตรวจปีอธิกสุรทิน_พศ`, `สร้างวันที่_พศ`, `สร้างวันเวลา_พศ`, `จัดรูปแบบวันที่ไทย`, `อ่าน_ISO8601`, `แปลงเป็น_ISO8601`
- **`"มาตรฐาน/เงินบาท"`**: `แปลงเลขอารบิก`, `แปลงเลขไทย`, `แปลงตัวเลข`, `เงินบาท`, `บวก`, `ลบ`, `คูณ`, `คำนวณภาษี_VAT`, `แบ่งเงินบาท`
- **`"มาตรฐาน/ไบต์"`**: `จากข้อความ`, `เป็นข้อความ`, `จากรายการ`, `เป็นรายการ`, `จากฐานสิบหก`, `เป็นฐานสิบหก`, `จากฐานหกสิบสี่`, `เป็นฐานหกสิบสี่`, `ต่อ`, `สร้างตัวสร้างไบต์`, `ตัวถอดรหัสสตรีม`
- **`"มาตรฐาน/ทรัพยากร"`**: `สร้าง`, `ใช้ทรัพยากร`, `เปิดขอบเขต`, `ปิด`, `สถานะ`, `ยังไม่ปิด`
- **`"มาตรฐาน/ฐานข้อมูล"`**: `เปิด`, `ปิด`, `คำสั่ง`, `สอบถาม`, `สอบถามแถวเดียว`, `ทำในทรานแซกชัน`, `สำรองฐานข้อมูล`, `ตรวจความสมบูรณ์`, `สร้างคีย์เรียงไทย`, `สร้างคีย์ตัวเลขแม่นยำ`, `โหมดบันทึก`
- **`"มาตรฐาน/เว็บ"`**: `ส่งคำขอ`, `ดึงข้อมูล`, `ส่งข้อมูล`, `เริ่มเซิร์ฟเวอร์`

### Exit Codes & Errors (`docs/ai/errors.md`)
- Exits: `0` ok | `64` cli | `65` code | `66` io | `70` internal | `71` os | `101` panic | `124` timeout
- Exit `65` codes: `E101-104` lex, `E201-205` parse, `E251-255` resolve, `E301-307` runtime, `E401-407` import, `E501-599` stdlib, `E600-699` tooling, `E700-799` Rust/WASM/LSP/DAP/MCP, `E800-899` pkg/bilingual/agent/crypto.

## 3. RECENCY — Contrastive Pitfalls & Golden Example
| Rule | WRONG (Error) | RIGHT (`.thc`) |
| :--- | :--- | :--- |
| Function definition (no Python def/colon) | `def add(a, b)`<br>`    คืนค่า a + b`<br>`จบ` (`E201`) | `นิยาม บวกเลข(ก, ข)`<br>`    คืนค่า ก + ข`<br>`จบ` |
| Comments use // (never #) | `# comment`<br>`แสดง(1)` (`E101`) | `// หมายเหตุ`<br>`แสดง(1)` |
| For loop uses = start ถึง end (no for-in) | `for i = 1 ถึง 3`<br>`    แสดง(i)`<br>`จบ` (`E201`) | `สำหรับ ก = 1 ถึง 3`<br>`    แสดง(ก)`<br>`จบ` |
| Logical operators use และ / หรือ (no and/or) | `ถ้า จริง and เท็จ`<br>`    แสดง(1)`<br>`จบ` (`E201`) | `ถ้า จริง และ เท็จ`<br>`    แสดง(1)`<br>`จบ` |
| No chained comparisons (split with และ) | `แสดง(1 < 2 < 3)` (`E204`) | `แสดง(1 < 2 และ 2 < 3)` |
| No float in มาตรฐาน/เงินบาท (pass string) | `นำเข้า "มาตรฐาน/เงินบาท" เป็น ง`<br>`ง.เงินบาท(19.5)` (`E506`) | `นำเข้า "มาตรฐาน/เงินบาท" เป็น ง`<br>`แสดง(ง.เงินบาท("19.50"))` |
| Imports must be top-level (never inside if/fn) | `ถ้า จริง`<br>`    นำเข้า "มาตรฐาน/เงินบาท" เป็น ง`<br>`จบ` (`E255`) | `นำเข้า "มาตรฐาน/เงินบาท" เป็น ง`<br>`แสดง(ง.บวก("1", "2"))` |
| No Thai numeral literals (use ASCII 0-9) | `ให้ ราคา = ๑๐๐` (`E104`) | `ให้ ราคา = 100`<br>`แสดง(ราคา)` |

### Runnable Example — Shop Receipt with Exact Baht VAT, Proleptic BE Date & JSON
```thaicode
นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน
นำเข้า "มาตรฐาน/วันที่" เป็น วันที่
นำเข้า "มาตรฐาน/JSON" เป็น เจสัน

ให้ ราคา = เงิน.คูณ("85.50", 3)
ให้ ภาษี = เงิน.คำนวณภาษี_VAT(ราคา, "7")
ให้ วัน = วันที่.สร้างวันที่_พศ(2569, 12, 25)
ให้ ป้ายวัน = วันที่.จัดรูปแบบวันที่ไทย(วัน, { "รูปแบบ": "ย่อ", "เลขไทย": จริง })
ให้ ใบเสร็จ = {
    "วันที่": ป้ายวัน,
    "ยอดรวม": ภาษี["ยอดรวม"],
    "หารสาม": เงิน.แบ่งเงินบาท(ภาษี["ยอดรวม"], 3),
}
แสดง(เจสัน.แปลงเป็น_JSON(ใบเสร็จ))
```
