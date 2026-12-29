# สเปก Static Registry, ปลั๊กอิน Wasmtime และซัพพลายเชน (`v2.0.0`)

> สเปกประกอบรุ่น `ThaiCode v2.0.0` — ครอบคลุมเนมสเปซแพ็กเกจ Static Registry, สัญญาปลั๊กอิน Wasmtime (`Cranelift`-only), และมาตรฐานซัพพลายเชน

## 1. กติกา Static Package Registry (`@namespace/name`)
- รองรับเนมสเปซแบบชัดเจน `@<namespace>/<package>` ใน `thaicode.toml` และล็อก SHA-256 ใน `thaicode.lock`
- กฎความปลอดภัยชื่อแพ็กเกจ (`tc-unicode::security`):
  - ต้องผ่านการปรับมาตรฐาน NFC และห้ามอักขระล่องหน 15 ตัว (`FORBIDDEN_CF_CHARS`, `E620`)
  - ห้ามผสมสคริปต์ไทย–ลาว (`E622`), ปฏิเสธชื่ออุปกรณ์สงวน Windows (`CON`, `NUL`, `PRN`, `COM1..9`, `LPT1..9`)
  - ป้องกัน typosquatting ด้วย `thai_skeleton()` (normalize confusables)
- ไม่รองรับ Arbitrary Post-Install Shell Scripts (Zero Arbitrary Install Execution)

## 2. สัญญาปลั๊กอิน Wasmtime (`rust/wit/thaicode-plugin.wit`, `E720–E725`)
- **Compiler Backend:** บังคับใช้ **Cranelift เท่านั้น** (`Strategy::Cranelift`, ห้ามเปิดฟีเจอร์ `winch`)
- **WIT Contract:** `package thaicode:plugin@2.0.0;` ส่งข้อมูล UTF-8 เท่านั้น
- **Resource Containment:**
  - `StoreLimitsBuilder` (`trap_on_grow_failure(true)` → `E722` เมื่อ OOM)
  - Epoch Interruption เปิดเป็นค่าเริ่มต้น (`E721` เมื่อวนลูปไม่รู้จบหรือเกินเวลา)
  - Fuel Metering แบบ opt-in (`E723` เมื่องบเชื้อเพลิงหมด)
  - Capability-Based Host Imports: Default-Deny ไม่มี `inherit_network()` หรือ `inherit_env()` (`E724` เมื่อร้องขอสิทธิ์ไม่ได้รับอนุญาต)
- **Fallback:** รองรับ Subprocess JSON-RPC isolation สำหรับส่วนขยายฝั่งโฮสต์ (`E725`)

## 3. มาตรฐาน SBOM และการปล่อยรุ่น
- ทุกการปล่อยรุ่นต้องแนบ:
  1. `SHA256SUMS.txt` + `.minisig` (Minisign)
  2. `thaicode-v2.0.0.cdx.json` (**CycloneDX 1.7**)
  3. `thaicode-v2.0.0.spdx.json` (**SPDX 3.0.1**)
  4. `cargo-auditable` metadata ฝังในไบนารี `thc.exe`
  5. รายงาน `scripts/check_release_inventory.py` แยก First-Party ออกจาก Upstream 100%
