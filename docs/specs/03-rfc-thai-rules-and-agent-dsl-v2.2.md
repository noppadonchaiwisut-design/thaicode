# RFC 03-C2/C4: เครื่องยนต์กฎธุรกิจและภาษีไทย, Durable Agent Journal และขอบเขตทางกฎหมาย (`ThaiCode v2.2.0`)

> **สถานะ:** Frozen Architectural RFC + Executable Schemas (`v2.1.0` Foundation Milestone `M7`)
> **แหล่งอ้างอิง:** `DR-V21-12`, `DR-V21-S1-06`, `DR-V21-13`, `DR-SEC-C5-13`, `DR-SEC-C5-14`
> **ไฟล์สคีมาที่ตรวจทดสอบอัตโนมัติได้:**
> - [effective-date-rule-table.schema.json](schemas/effective-date-rule-table.schema.json)
> - [jcs-audit-receipt.schema.json](schemas/jcs-audit-receipt.schema.json)
> - [durable-agent-journal.sql](schemas/durable-agent-journal.sql)

---

## 1. เครื่องยนต์กฎธุรกิจและภาษีไทย (`C2`) — Effective-Date Rule Table

1. **ห้าม Hardcode อัตราภาษีหรือ VAT 7% หลังวันหมดอายุประกาศ:**
   - ทุกกฎต้องระบุช่วงวันที่มีผลบังคับใช้ (`valid_from`, `valid_to`), วันทำสัญญา (`contract_date` สำหรับ Grandfathering), วันประเมิน (`evaluation_date`), และแหล่งประกาศกฎหมายอ้างอิง (`legal_citation`)
   - กรณีไม่มีประกาศขยายเวลาหลังวันหมดอายุของ พ.ร.ฎ. อัตราภาษี ระบบต้องคืนสถานะ **แจ้งเตือนหมดอายุประกาศ (`rule_expired`)** แทนการ hardcode `7%` โดยพลการ (`DR-SEC-C5-14`)
2. **บังคับประกาศพารามิเตอร์ทางการเงินครบทุกสัญญา:**
   - `rounding_mode`: ระบุชัดเจนจากโหมดของ `tc-decimal` (ยืนยันครบ 8 โหมดใน `rust/crates/tc-decimal/src/decimal.rs` รวมถึง `Round05Up` ตาม Speleotrove GDA + `SignalFlags { inexact, rounded }`)
   - `rounding_scope`: `line_item` หรือ `invoice_total` (ป้องกันส่วนต่าง 0.01–0.05 บาทต่อใบกำกับ)
   - `day_count`: `Actual/365`, `Actual/366`, หรือ `30/360`
   - ความละเอียดการนำส่ง: ภ.ง.ด. 3/53 (`N(15,2)`), ภ.ง.ด. 90 (`Decimal(13,2)`), และ e-Tax ตาม ขมธอ. 3-2569 v2.1 (ลายเซ็น Ed25519/Merkle ภายในไม่แทนที่ใบรับรอง CA ของ e-Tax Invoice)
3. **ใบเสร็จตรวจสอบมาตรฐาน RFC 8785 (`jcs-audit-receipt.schema.json`):**
   - ตรึง `canon_version: "thaicode-jcs-v1"`, Unicode NFC, `timestamp_epoch_ms` (ห้ามใช้ RFC 3339 string ที่ต่างโซนเวลาใน preimage แฮช)
   - ห้ามใช้ bare JSON float สำหรับจำนวนเงิน — บังคับห่อค่า Decimal เป็นออบเจ็กต์ **`{ "v": "<string>", "unit": "THB", "scale": 2 }`** พร้อมบันทึก `rule_pack_sha256`, `signals: { "inexact": bool, "rounded": bool }`, และ `prev_receipt_hash`

---

## 2. Durable AI Agent Journal (`C4`) — SQLite 3.55.0 4 ตาราง `STRICT`

- เก็บสถานะเอเจนต์ในโปรเซสด้วย SQLite (`>= 3.51.3`, เป้าหมาย `3.55.0`) 4 ตาราง `STRICT` ตามไฟล์ [durable-agent-journal.sql](schemas/durable-agent-journal.sql):
  1. `workflow_runs` — ตรึง `dsl_hash`, `head_hash`, งบ `fuel_budget` / `fuel_used`, สถานะงาน
  2. `execution_journal` — บันทึกเพิ่มต่อท้ายเท่านั้น (Insert-Only Trigger ปฏิเสธ `UPDATE`/`DELETE`), โซ่แฮช `prev_hash -> event_hash`, เก็บ `payload_redacted` เป็น `BLOB` (หลีกเลี่ยง integer > 64-bit ล้นใน JSON), `idempotency_key` (`run_id + intent_seq + dsl_hash + step_id`)
  3. `taint_edges` — กราฟที่มาข้อมูล (`DATA_FLOW`, `DEPENDS_ON`, `COMPENSATES`) ป้องกัน Taint Laundering ข้าม Checkpoint/HITL (Insert-Only Trigger)
  4. `approval_gates` — ประตู HITL ผูก `request_state_mac` (HMAC/AEAD) กับ `gate_id + actor_id + payload_sha256 + expires_at_ms` ป้องกัน Approve-then-swap
- **การตั้งค่าบังคับ:** `PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000;` + `sqlite3_set_authorizer()` ปฏิเสธโดยปริยาย
- **ข้อห้ามเด็ดขาด:** ห้าม Serialize Closure ใน RAM, ห้ามให้ LLM สร้างโค้ด Rollback เองตอนรัน (ต้องใช้เส้นทาง `COMPENSATES` ที่มนุษย์ตรึงไว้ล่วงหน้า), ห้ามใช้ `synchronous=OFF`, และรองรับ `thc replay --offline` ใน CI

---

## 3. เส้นแบ่งทางกฎหมาย: ซอฟต์แวร์โอเพนซอร์ส vs ธุรกิจที่ต้องขอใบอนุญาต (`DR-SEC-C5-14`)

1. **ซอฟต์แวร์โอเพนซอร์สฝั่งผู้ใช้ (Client-Side OSS — อยู่ในขอบเขต ThaiCode):**
   - การเผยแพร่คอมไพเลอร์, เอนจิน `tc-decimal`, สคีมาจำลองการคำนวณภาษี `C2`, และไลบรารีออฟไลน์ฝั่งผู้ใช้ ไม่เข้าองค์ประกอบธุรกิจตาม พ.ร.ก. สินทรัพย์ดิจิทัล พ.ศ. 2561 มาตรา 3 และ พ.ร.บ. ระบบการชำระเงิน พ.ศ. 2560 มาตรา 16 **ตราบใดที่**:
     - ไม่จับคู่หรือหาคู่สัญญาแลกเปลี่ยนสินทรัพย์ดิจิทัล
     - ไม่รับฝากเงิน กุญแจส่วนตัว หรือสินทรัพย์แทนผู้ใช้ (Non-Custodial)
     - ไม่เรียกเก็บค่าธรรมเนียมจากมูลค่าธุรกรรมเป็นทางค้าปกติ
     - ไม่เชื่อมต่อหรือชักจูงไปใช้แพลตฟอร์มไร้ใบอนุญาต และไม่มีตรรกะแนะนำการหลบเลี่ยงภาษี
2. **กิจการที่ต้องขอใบอนุญาต ก.ล.ต./ธปท. หรือเข้า Sandbox (อยู่นอกขอบเขต OSS ThaiCode):**
   - การนำโค้ดไปต่อยอดเป็น Hosted SaaS Transaction Relayer, Smart Contract Escrow รับ-จ่ายเงินบาทจริง, หรือบริการสนับสนุนการชำระค่าสินค้า/บริการด้วยสินทรัพย์ดิจิทัล (MOP) ผู้ประกอบการต้องขอใบอนุญาตหรือเข้ากรอบ Sandbox ของ ก.ล.ต./ธปท. ด้วยตนเอง
   - แยกข้อมูลส่วนบุคคล (`pii_vault.db`) ออกจากบัญชีตรวจพิสูจน์ (`ledger.db`) เพื่อรองรับ Crypto-Shredding ตาม พ.ร.บ. คุ้มครองข้อมูลส่วนบุคคล (PDPA) มาตรา 33 และ 37(3)
