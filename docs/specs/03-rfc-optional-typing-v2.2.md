# RFC 03-B1: Progressive Safe-Erasure Optional Static Typing (`ThaiCode v2.2.0`)

> **สถานะ:** Frozen Architectural RFC (`v2.1.0` Foundation Milestone `M7`) — อ้างอิง `DR-V21-09` และ `DR-V21-S1-03`
> **เป้าหมายรุ่นลงมือสร้างจริง:** `v2.2.0` (`B1`) — ไม่เปลี่ยนพฤติกรรมหรือจำนวนคำสงวน `21` คำใน `v2.1.0`

---

## 1. หลักการออกแบบและข้อบังคับไม่ละเมิด (Core Invariants)

1. **Zero-New-Keyword (`21` คำสงวน NFC เดิม 100%):** ป้ายชนิดข้อมูลต้องใช้ไวยากรณ์เชิงบริบท (Contextual Annotations) เช่น `:` และ `->` โดยไม่เพิ่มคำสงวนไทยใหม่ใน `tokens.rs` / `tokens.py`
2. **Progressive Safe-Erasure (ไม่รับ `ว่าง` เป็นค่าเริ่มต้น — Non-Nullable by Default):**
   - ตัวแปรและพารามิเตอร์ที่ระบุชนิด (เช่น `จำนวนเต็ม`, `ข้อความ`, `เงินบาท`) ไม่อนุญาตค่า `ว่าง` เว้นแต่ระบุชัดเจนเป็นชนิดทางเลือก (`ข้อความ?`)
   - **Opt-in รายโมดูล:** โค้ด `.thc` เดิมที่ไม่มีป้ายชนิดยังคงคอมไพล์และรันได้เหมือนเดิม 100% (Gradual Guarantee)
   - **100% Erasable Syntax:** เอนจิน Python LTS และ Rust VM สามารถลบป้ายชนิดออกได้ทั้งหมดโดยไม่เปลี่ยนความหมายของโปรแกรม (ยังคงความปลอดภัยระดับ Type Tag ของ VM พื้นฐานแบบ Safe Erasure)
3. **ห้ามใช้ Deep / Guarded Proxies เป็นค่าเริ่มต้น:** จากหลักฐาน `DR-V21-09` / `DR-V21-S1-03` (ภาระเฉลี่ย `>30×` สูงสุด `>100×` และทำลาย Object Identity ของ Handle/Bytes) ระบบจึงห้ามสร้าง Proxy ระดับลึกเป็นค่าเริ่มต้น และเปิดให้ใช้เฉพาะ **Shallow / Transient Boundary Guards แบบ Opt-in** ใน `v3.0` เฉพาะรอยต่อ `มาตรฐาน/เงินบาท` (Decimal GDA) และทรัพยากรเท่านั้น

---

## 2. การอนุมานชนิดข้อมูลและประสบการณ์ผู้พัฒนา (Bidirectional Type Checking UX)

- **Bidirectional Checking + Synthesis (2 เฟส):**
  1. **Checking Phase:** ส่งชนิดที่คาดหวังจากลายเซ็นฟังก์ชันลงสู่นิพจน์ย่อย เพื่อชี้ตำแหน่งข้อผิดพลาดที่อาร์กิวเมนต์ต้นเหตุทันที (Error Locality)
  2. **Synthesis Phase:** อนุมานชนิดขึ้นจากค่าคงที่ ตัวแปร และผลเรียกฟังก์ชัน
- **ข้อความแจ้งเตือนสไตล์ Elm ภาษาไทย:** แนบทั้งชนิดที่คาดหวัง, ชนิดที่พบจริง, ตำแหน่งที่ประกาศ (`secondary span`), และคำแนะนำการแก้เป็นภาษาไทยชัดเจนผ่าน `E880–E889` (ช่องสงวนของ `v2.2.0`)
- **ความสมมาตร Dual-Engine (Rust VM + Python LTS):**
  - คงพิกัด LSP 3.17 เป็น `UTF-16` ตรงกันทั้งสองเอนจิน
  - คงรูปแบบ JSON Diagnostic กลางเดียวกัน ห้ามแปลงชนิดเงียบ (`implicit coercion`) และแยกความหมาย `cast` ระหว่างคอมไพล์กับรันไทม์อย่างชัดเจน
  - ใช้ **Boundary Profiler** แทน Statistical Profiler สำหรับวัดคอขวดรอยต่อ Typed ↔ Untyped และเร่งความเร็วบน 32-bit Register VM ด้วย **Adaptive Quickening**

---

## 3. แผนการส่งมอบและเกณฑ์ตรวจรับ (`v2.2.0`)

- **ระยะ `v2.1.0` (เสร็จสิ้นใน `M7`):** แช่แข็ง RFC ฉบับนี้ + จองช่วงรหัส `E880–E889` + ยืนยัน Zero-New-Keyword
- **ระยะ `v2.2.0` (`B1`):** เพิ่ม Optional Type Checker ใน `tc-compiler` + `thc check --strict-types` + LSP Diagnostics โดยผ่าน Conformance 3 เอนจินและ Gradual Guarantee 100%
