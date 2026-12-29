# RFC 03-C1: Design by Contract (4-Tier Opt-in) และตัวแก้ตรรกะ SMT แยกโปรเซส (`ThaiCode v2.2.0`)

> **สถานะ:** Frozen Architectural RFC (`v2.1.0` Foundation Milestone `M7`) — อ้างอิง `DR-V21-11`, `DR-V21-S1-05`, `DR-SEC-C5-12`
> **เป้าหมายรุ่นลงมือสร้างจริง:** `v2.2.0` (`C1`)

---

## 1. สถาปัตยกรรม DbC 4 ระดับแบบสมัครใจ (4-Tier Opt-in Verification)

| ระดับ | แฟล็กเปิดใช้งาน | กลไกการทำงาน | ภาระรันไทม์และเงื่อนไข |
| :--- | :--- | :--- | :--- |
| **`Tier 0` (ค่าเริ่มต้น)** | `--contracts=off` | ข้ามการตรวจสัญญาทั้งหมด | **0%** และไม่ต้องติดตั้ง Z3/cvc5 |
| **`Tier 1` (Runtime)** | `--contracts=runtime` | ตรวจ `requires` / `ensures` / `invariant` ขณะรัน | ตรวจครบทุกชนิดรวมถึง Dynamic Decimal GDA และข้อความไทย |
| **`Tier 2` (Sweet Spot)** | `--contracts=smt` | ส่งออก Decidable Fragment เป็น `SMT-LIB v2.7` ให้ **Z3 แยกโปรเซส** | Hard Timeout `2s`/เงื่อนไข + Windows Job Objects + `rlimit` คงที่ |
| **`Tier 3` (Sidecar)** | `--contracts=export` | ส่งออกโมดูลวิกฤตไปยัง Lean 4 / Dafny Sidecar | เฉพาะโมดูลแกนการเงินหรือความปลอดภัยสูง |

---

## 2. การรายงานผล 4 สถานะอย่างซื่อสัตย์ (4-Status Honest Reporting)

ห้ามรายงานผลหมดเวลา (`timeout`) หรือไม่รองรับว่าเป็นความปลอดภัยโดยเด็ดขาด ทุกเงื่อนไขต้องสรุปเป็น 1 ใน 4 สถานะเท่านั้น:
1. **`Proved`:** พิสูจน์ผ่านครบภายใต้ `rlimit` คงที่ (พร้อมผ่าน Vacuity Gate `satisfy true` ไม่เป็นเงื่อนไขว่างเปล่า)
2. **`Concrete Native Witness`:** พบตัวอย่างแย้ง (`sat` พร้อม `model_validate=true`) และ **รันยืนยันซ้ำใน `Tier 1` จริงสำเร็จแล้ว**
3. **`Inconclusive`:** หมดเวลา (`2s` wall-clock) หรือชนเพดาน `rlimit` — ห้ามตีความเป็น `Proved`
4. **`Unsupported`:** นิพจน์อยู่นอก Admitted Fragment (เช่น Dynamic Decimal GDA, `grapheme_len`, NFC/NFD, เลขไทย `๐–๙`) — ส่งต่อให้ `Tier 1` และ Fuzzer

---

## 3. Admitted Fragment และ Fixed-Scale Decimal Encoding

- **ทฤษฎีที่ยอมรับใน `Tier 2`:** `QF_LIA`, `QF_BV`, ขอบเขตลิสต์ (List Bounds), `QF_SLIA` เฉพาะ `code_point_len` / `utf8_byte_len`, และ **Fixed-Scale Decimal** โดยเข้ารหัสเป็น `Int` คูณ `10^k` นอก SMT
- **ข้อห้ามเด็ดขาด:** **ห้ามใช้ทฤษฎี IEEE 754 `FloatingPoint` ใน SMT-LIB แทน Decimal GDA** และ **ห้ามลิงก์ CVC5 แบบสแตติกเข้า `thc.exe`** (หลีกเลี่ยง C++ ABI/CRT `/MT` ชน MinGW-w64 และภาระ GMP LGPLv3) รวมถึง **ห้ามใช้ `splr` (`MPL-2.0`)**

---

## 4. การแยกโปรเซส 4 ชั้นและเกราะกันสเปก AI หลอกตัวเอง (AI Spec Guardrails)

1. **การแยกโปรเซส Z3 (4-Layer Containment):**
   - ชั้นที่ 1: ตั้ง `rlimit` คงที่ใน Z3 เพื่อผลที่ทำซ้ำได้ข้ามความเร็ว CPU
   - ชั้นที่ 2: เรียก Z3 แยกโปรเซสผ่านท่อ `SMT-LIB2` ภายใต้ **Windows Job Object** (`JOB_OBJECT_LIMIT_PROCESS_MEMORY` `0x00000100` + `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` `0x00002000`)
   - ชั้นที่ 3: Hard Wall-Clock Watchdog `2 วินาที`/เงื่อนไข สั่งปิด Job Object แล้วคืน `Inconclusive`
   - ชั้นที่ 4: เปิด `model_validate=true` และ Witness Replay ใน `Tier 1` (หากอัตรา `Inconclusive + Unsupported` เกิน `50%` บนโค้ดธุรกิจ Decimal ให้ลดระดับเป็นเช็กขอบเขต/เครื่องหมาย + `Tier 1` + Concolic)
2. **เกราะกันสเปก AI หลอกตัวเอง:**
   - **AI Spec AST Hash Lock:** ล็อก SHA-256 ของ AST ฟังก์ชันต้นฉบับ ป้องกันโมเดลแอบแก้โค้ดตัวฟังก์ชันให้ผ่านสเปก
   - **Non-Vacuity Gate:** ปฏิเสธสเปกที่ `ensures` เป็น `true` คงที่ หรือ `requires` เป็นไปไม่ได้ (`unsat`), ติดป้าย `TCB` ให้ทุก `axiom`/`assume`, และจำกัดลูปซ่อมไม่เกิน `3–5` รอบ
