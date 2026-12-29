# ThaiCode Code Signing & Supply-Chain Verification Policy (`v2.1.1`)

> เอกสารนโยบายการลงนามโค้ดและตรวจยืนยันซัพพลายเชนอย่างเป็นทางการของโครงการ **ไทยโค้ด (`ThaiCode`)**
> จัดทำตามข้อกำหนดสำหรับโครงสร้างพื้นฐาน **SignPath Foundation**, **Sigstore / GitHub Attestations**, และ **Minisign** (`DR-V21-01`, `DR-V21-S1-01`).

---

## 1. ขอบเขตและหลักการแยกความน่าเชื่อถือ (Separation of Concerns)

โครงการ ThaiCode แยกความรับผิดชอบออกเป็น 2 ชั้นอย่างชัดเจน:
1. **การยืนยันความถูกต้องของซัพพลายเชน (Supply-Chain Provenance — บังคับ 100% ตั้งแต่ `rc.1`):**
   - บิลด์ทั้งหมดดำเนินการบน **GitHub-hosted Runners** สาธารณะในสภาพแวดล้อมสะอาด
   - GitHub Actions ทุกตัวตรึงด้วย **Full 40-char Commit SHA**, ประกาศ `permissions: {}` ระดับ Workflow, และใส่ `persist-credentials: false` ทุก `actions/checkout` พร้อมผ่านการตรวจ `zizmor`
   - ไบนารีเนทีฟทั้งหมดสร้างด้วย `cargo-auditable` (`+crt-static`, `/Brepro`, `/PDBALTPATH`, **ห้ามใช้ UPX**), แนบ **GitHub Build Provenance (`actions/attest@v4`)**, **CycloneDX 1.7 SBOM + CBOM** (ผ่าน `cyclonedx-cli validate --fail-on-errors`), **SPDX 3.0.1** ลงนามด้วย `cosign >= 3.1.7` (`sign-blob --yes --bundle`), และลายเซ็นออฟไลน์ **Minisign Ed25519 Prehashed (`ED`)**
2. **การลงนาม Windows Authenticode (SignPath Foundation — First-Party Only):**
   - ใช้สำหรับลงนามไบนารีที่โครงการ ThaiCode เป็นผู้เขียนเองโดยตรง (`thc.exe` และตัวติดตั้งทางการ) เมื่อได้รับอนุมัติจาก **SignPath Foundation**
   - บังคับใช้ **RFC 3161 Timestamping** ทุกครั้ง เพื่อให้ลายเซ็นยังคงตรวจยืนยันได้แม้อายุใบรับรองลดเหลือ 458–460 วัน (CA/Browser Forum Ballot CSC-31 มีผล 1 มี.ค. 2026)

---

## 2. บทบาทและมาตรการควบคุมสิทธิ์ (Team Roles & Security Controls)

- **การลงนามอัตโนมัติ (Automated CI Submission):** ทำได้เฉพาะแท็ก release จริง (`vX.Y.Z`, ไม่ใช่ prerelease `-rc`/`-beta`) ผ่าน GitHub Actions Workflow ที่ตรวจสอบแล้วเท่านั้น
- **การแยกหน้าที่ (3 บทบาทหลักตามเกณฑ์ SignPath Foundation):**
  1. **Committers / Authors:** พัฒนาและส่ง PR ที่ผ่านการทดสอบอัตโนมัติ (Conformance, 3-Way Parity, Cargo Deny, CBOM)
  2. **Reviewers / Auditors:** ตรวจทาน Pull Request และ Audit แยกบริบท (Zero-Write / Independent Audit)
  3. **Approvers:** อนุมัติการลงนามบนระบบ SignPath ด้วย Multi-Factor Authentication (MFA) ก่อนปล่อยไบนารีสู่ Draft-then-Promote GitHub Release
- **ข้อห้ามเด็ดขาด:**
  - **ห้าม** เก็บกุญแจส่วนตัว Minisign หรือไฟล์ `.pfx` ไว้ใน GitHub Secrets หรือคลังซิงก์คลาวด์โดยเด็ดขาด
  - **ห้าม** ลงนามไบนารีของบุคคลที่สาม, เครื่องมือเจาะระบบ/สแกนพอร์ต/สแกนช่องโหว่, หรือไฟล์ที่ไม่ได้บิลด์จากโค้ดโอเพนซอร์สสัญญาอนุญาต MIT OR Apache-2.0 ของโครงการนี้

---

## 3. นโยบายความเป็นส่วนตัวและการรายงานช่องโหว่

- **ความเป็นส่วนตัว (Zero Telemetry):** ไบนารี `thc.exe` และปลั๊กอิน IDE **ไม่มี** ระบบเก็บข้อมูลการใช้งาน (Telemetry) หรือส่งข้อมูลผู้ใช้กลับเซิร์ฟเวอร์ใดๆ; โหมด `thc mcp` ทำงานผ่าน `stdio` ภายในเครื่องเท่านั้น
- **การรายงานช่องโหว่:** หากพบปัญหาด้านความปลอดภัยหรือความผิดปกติของลายเซ็น กรุณาแจ้งผ่าน GitHub Security Advisories ของคลังโครงการ (ห้ามเปิดเผยช่องโหว่ร้ายแรงแบบสาธารณะก่อนการแก้ไข)

---

## 4. ขั้นตอนการตรวจยืนยันไบนารีสำหรับผู้ใช้ (End-User Verification)

```powershell
# 1. ตรวจลายเซ็นออฟไลน์ Minisign (บังคับโหมด Prehashed -H)
minisign -Vm -H thc-v2.1.1-win-x64.exe -P <THAICODE_MINISIGN_PUBKEY>

# 2. ตรวจ GitHub Build Provenance Attestation (ต้องใช้ gh >= 2.97.0)
gh attestation verify thc-v2.1.1-win-x64.exe --repo noppadonchaiwisut-design/thaicode

# 3. ตรวจลายเซ็น Sigstore Keyless ของ SPDX / CBOM (ต้องใช้ cosign >= 3.1.7)
cosign verify-blob --bundle thaicode-v2.1.1-cbom.cdx.json.sigstore.json thaicode-v2.1.1-cbom.cdx.json
```
