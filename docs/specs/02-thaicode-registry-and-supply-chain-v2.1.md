# สเปกระบบแพ็กเกจแบบเบา (`thc pkg`), `thaicode.lock` v1.0 และซัพพลายเชน (`v2.1.0`)

> สเปกประกอบรุ่น `ThaiCode v2.1.0` — ต่อยอดจาก [02-thaicode-registry-and-supply-chain-v2.0.md](02-thaicode-registry-and-supply-chain-v2.0.md) (คงไฟล์ `v2.0` เดิมแบบ Read-Only) โดยระบุโครงสร้าง `thaicode.lock` v1.0, นโยบาย `mvs-1` + `nfc-uts39-single-script`, ลำดับตรวจ **Fail-Closed 10 ขั้นตอน**, และรหัสข้อผิดพลาด **`E800–E809`**

## 1. การตัดสินใจที่ล็อกไว้สำหรับ `v2.1.0`
- **ตัวแก้ความขึ้นต่อกัน (Resolver):** `resolver = "mvs-1"` (Minimal Version Selection — ทำซ้ำได้แน่นอน 100% ไร้การย้อนกลับ)
- **นโยบายชื่อแพ็กเกจ (`package-policy`):** ค่าเริ่มต้น `"nfc-uts39-single-script"` (อนุญาต `@namespace/name` ภาษาไทยหรืออังกฤษแบบ single-script NFC + `WTT 2.0` + `thai_skeleton` กัน typosquatting + ปฏิเสธ non-NFC/BiDi/Cf/ไทย-ลาวผสม/>4 เครื่องหมายกำกับซ้อน); รองรับ `"ascii-strict"` เป็นทางเลือก
- **Zero Post-Install Scripts:** บังคับ `build-policy = "none"` ทุกแพ็กเกจ (`E809` หากละเมิด)
- **ลายเซ็นดิจิทัล:** บังคับ Minisign 2.0 โหมด prehashed (`ED` / BLAKE2b-512 + Ed25519 ตรวจด้วย `ring::signature::ED25519` ภายใต้ `#![forbid(unsafe_code)]`) พร้อม `trusted-comment` ผูก `id`, `version`, `fingerprint`, `archive-sha256`, `tree-sha256`

## 2. โครงสร้างไฟล์ `thaicode.lock` v1.0 (UTF-8 No-BOM, LF Only, Sorted Keys)
- **ส่วนหัว:** `lock-version = "1.0"`, `package-policy`, `resolver`, `unicode-version = "17.0.0"`
- **`[registry]`:** `expires-at`, `id`, `meta-version` (monotonic), `root-key-ids`, `snapshot-sha256`, `url`
- **`[[package]]`:** `archive-sha256`, `build-policy = "none"`, `commit-id` (บังคับ 40-char lowercase hex SHA เมื่อ `source-kind = "git"`), `depexts` (แจ้งเตือนอย่างเดียว), `fingerprint` (64-bit 16-hex ถาวร), `id`, `size`, `source-kind`, `tree-sha256`, `version`, และ `[package.signature]` (`format = "minisign-ed-v1"`, `key-id`, `minisig-b64`, `trusted-comment`)

## 3. ลำดับตรวจ Fail-Closed 10 ขั้นตอน (`E800–E809`)
1. **Lock Gate (`E800`/`E801`):** ตรวจ `lock-version = "1.0"`, No-BOM, LF-only และบังคับ `--frozen`/`--locked` ใน CI
2. **Identifier & Confusable Gate (`E802`):** ปฏิเสธ non-NFC (ห้ามแปลงอัตโนมัติ), เทียบชน `casefold(thai_skeleton(id))`, ปฏิเสธ `Default_Ignorable`/BiDi/ผสมสคริปต์/>4 combining marks
3. **TUF-lite State Gate (`E803`/`E806`):** ตรึงเวลา `now`, ตรวจลายเซ็น `root.json` และ `snapshot.json` ด้วย Root Public Key แบบ out-of-band, กัน Rollback (`meta-version`), Freeze (`expires-at`), Mix-and-Match (`snapshot-sha256`)
4. **Origin & Fingerprint Gate (`E804`):** บังคับ 40-char SHA สำหรับ Git และปฏิเสธการเปลี่ยน `fingerprint` เว้นแต่ระบุ `--allow-fork-replace`
5. **Single Signed Authority Gate (`E803`/`E806`):** ยึดแฮชและรายการ `revoked` จากเมทาดาต้าที่ลงนามแล้วเท่านั้น
6. **Transport & Endless-Data Gate (`E805`):** บังคับ `https://` สำหรับรีจิสทรีระยะไกล (ปฏิเสธ `http://`), โหมด `--offline` ห้ามเปิดซ็อกเก็ต, นับไบต์จริงเทียบ `size` (ตัดทันทีหากเกิน)
7. **Pre-Extraction Crypto Gate (`E806`):** ตรวจ `archive-sha256`, ลายเซ็น Minisign `ED` (ปฏิเสธ `Ed` ไม่ pre-hash), `trusted-comment`, และรายการ `revoked`
8. **Hardened Extraction Gate (`E807`):** คลายลง Staging Dir ใต้เพดานขนาด/จำนวนไฟล์; ปฏิเสธ Symlink/Hardlink/Device/FIFO/`..`/Absolute/`\n`/NTFS reserved/Case-Collision และเปิดเขียนแบบ `O_NOFOLLOW` / `create_new`
9. **Canonical `tree-sha256` & Atomic CAS (`E808`):** คำนวณ `SHA-256` จาก `<hex-sha256> <exec-bit-0-or-1> <rel-path>\n` เรียง lexicographical แล้ว atomic rename เข้า Local CAS แบบ read-only
10. **No-Exec & Audit Gate (`E809`):** ห้ามรันโค้ดแพ็กเกจใดๆ และตรวจทวนออฟไลน์ได้เสมอผ่าน `thc pkg verify --offline --json`
