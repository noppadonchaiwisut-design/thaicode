# ThaiCode Release: ลงนามโค้ด OSS และลดแจ้งเตือน Windows SmartScreen

> **แหล่งข้อมูล:** `DR-REL-01-ลงนามโค้ดOSSและลดแจ้งเตือนSmartScreen.md` (`DR-REL-01`) และเทียบกฎบิลด์เดิมจาก `verified-invariants-ide-and-web.md`
> **เป้าหมาย:** คู่มือปฏิบัติการสำหรับ `dist/thc` (20 ไฟล์, 20.92 MB) และตัวติดตั้ง `thc-setup-win-x64.exe` (9.55 MB)

## 1. ตารางเปรียบเทียบทางเลือก Code Signing สำหรับโปรเจกต์ OSS

| บริการ / โครงการ | คุณสมบัติและเงื่อนไขหลัก | ค่าใช้จ่าย `[RE-VERIFY]` | ข้อจำกัดสำคัญ | ผลต่อ SmartScreen |
| :--- | :--- | :--- | :--- | :--- |
| **SignPath Foundation (OSS)** | Authenticode ฟรี; FIPS 140-2 L3 HSM; บังคับ MFA, 3 บทบาท, Branch Rulesets, GitHub-hosted runners (`DR-REL-01` §2, §5) | **ฟรี** (ไม่ระบุโควตาใน `terms.html`) | OSI license 100%, ห้าม commercial dual-license, **ห้ามเซ็นทับ upstream OSS**, ต้องมี release + traction | **รองรับ** — แสดงชื่อ `SignPath Foundation` และสะสม Reputation ข้ามรุ่น |
| **Azure Artifact Signing** | Microsoft Public Trust + Cloud HSM, หมุนเวียนคีย์อัตโนมัติ, รองรับ GitHub OIDC (`DR-REL-01` §2) | **Basic $9.99/ด.** (5k), **Premium $99.99/ด.** (100k), เกิน $0.005/ครั้ง | **ไม่รองรับไทย** (Public Trust องค์กร 12 ประเทศ, บุคคล US/CA); ตรวจ 1–30 วันทำการ | **รองรับ** — สะสมตามไฟล์และใบรับรอง (ติดตามผลเมื่อหมุนเวียนคีย์) |
| **Certum Open Source** (SimplySign Cloud) | บุคคลธรรมดาเท่านั้น (`Open Source Developer ...`); FIPS 140-2 L3 / CC EAL4+ (`DR-REL-01` §2) | **€49.00** (ตรวจภาษี/ต่ออายุซ้ำ) | **ห้ามใช้เชิงพาณิชย์เด็ดขาด** (ตรวจพบจะถูกเพิกถอน); พึ่งแอปมือถือ SimplySign | **รองรับ** — แสดงชื่อบุคคล `Open Source Developer` และสะสม Reputation |
| **OV / EV เชิงพาณิชย์** | ออกให้องค์กร/บุคคล (EV เฉพาะองค์กร) ผ่าน CA มาตรฐาน WebTrust (`DR-REL-01` §1–2) | `[Information Gap]` (ไม่มีราคาปฐมภูมิ) | ตรวจเอกสารนิติบุคคล; อายุใบรับรอง **≤ 460 วัน** (ตั้งแต่ 1 มี.ค. 2026) | **รองรับ** — แต่ **EV ไม่ข้าม SmartScreen ทันทีอีกต่อไป** (ตั้งแต่ปี 2024) |
| **Sigstore (Cosign) + GitHub Attestations** | OIDC (`cosign sign-blob --yes`), Fulcio 10 นาที + Rekor Log + SLSA Build L2/L3 (`DR-REL-01` §1–2) | **ฟรี** (Public Good / GitHub public repo) | ไม่ยืนยันตัวตนนิติบุคคลบน Windows; SignPath ไม่รองรับ Fulcio X.509 | **ไม่รองรับ** — Fulcio ไม่อยู่ใน Microsoft Trusted Root (เหมือนไฟล์ไม่ลงนาม) |

## 2. กลยุทธ์การลงนามและการปล่อยรุ่น (Signing & Release Strategy)

### 2.1 สถาปัตยกรรมลงนามสองชั้น (Dual-Track Signing Architecture)
- **ชั้นห่วงโซ่อุปทาน (Supply-Chain — ทำทันที $0):** เปิด **GitHub Artifact Attestations** (SLSA Build L2+) + **Sigstore (Cosign)** + `SHA256SUMS.txt` + `release-manifest.json` (`DR-REL-01` §1)
- **ชั้น OS Trust (Authenticode — เป้าหมายหลัก):** ยื่น **SignPath Foundation** เมื่อมี release history, เอกสาร และ traction เพียงพอ (สำรอง: Certum OSS €49.00 หากไร้เชิงพาณิชย์) (`DR-REL-01` §2–3)
- **กฎเทียบข้อกำหนดเดิม (Build Zone Hygiene):** PyInstaller ต้องคัดลอก `src/` ออกนอกโซนซิงก์คลาวด์ไป `$buildRoot\src` และส่ง `THAICODE_SRC_DIR="$buildRoot\src"` ก่อนบิลด์เพื่อให้ `DIRTY_COUNT=0` (`verified-invariants-ide-and-web.md` §5)

### 2.2 ลำดับขั้น CI/CD และสุขอนามัยเมทาดาทา (Metadata Hygiene)
- **Two-Stage Signing:** บิลด์ `dist/thc` → เซ็นเฉพาะไฟล์ **first-party** (แยกบัญชี 20 ไฟล์ ห้ามเซ็นทับ upstream `.dll`/`.pyd`) → แพ็ก Inno Setup → เซ็น `thc-setup-win-x64.exe` → ออก `SHA256SUMS.txt` + SLSA Provenance (`DR-REL-01` §5.4)
- **ความปลอดภัย CI:** รันบน **GitHub-hosted runners 100%** ก่อนถึง SignPath, ผูก `environment: production-release` (Required Reviewers, ปิด self-review/admin bypass), ปักหมุด Action ด้วย `<COMMIT_SHA>`, ใช้ `actions/upload-artifact` v4+ (`DR-REL-01` §5.1, §5.4)
- **`VERSIONINFO` (`.rc`):** Resource ID = `1` (`VS_VERSION_INFO`), ตั้ง `FILEFLAGS 0x0L` (GA), ใส่ `StringFileInfo` ครบ, `ProductName` และ `ProductVersion` ต้องตรงกันทุกไบนารีใน build เดียวกัน (`DR-REL-01` §5.2)
- **Timestamp & ช่องทางอื่น:** บังคับ **RFC 3161 (SHA-256)** ทุกการลงนาม; คง Authenticode แม้ปล่อยผ่าน WinGet/Scoop (ใช้ versioned URL + แยก `SHA256SUMS.txt`); **Microsoft Store** เป็นทางเดียวที่ Microsoft ลงนามซ้ำให้เพื่อข้าม SmartScreen ทั้งหมด (`DR-REL-01` §1, §3–4)

## 3. จุดเสี่ยง (Edge Cases / Failure Modes) และข้อห้ามเด็ดขาด

- **FM-01 ไม่มี RFC 3161 / วาง `/td` ก่อน `/tr`:** ได้ SHA-1 timestamp หรือลายเซ็นหมดอายุพัง → วาง `/fd SHA256 /tr <URL> /td SHA256` ให้ `/td` อยู่หลัง `/tr` และให้ CI fail เมื่อ `signtool verify` คืน exit code `2` (`DR-REL-01` §4)
- **FM-02 `signtool` SDK `10.0.26100.0` ปฏิเสธ HTTPS `/tr`:** คืน `Invalid Timestamp URL` (exit `1`) → ทดสอบกับ TSA endpoint จริงบน CI runner ล่วงหน้า (`DR-REL-01` §4)
- **FM-03 เซ็น `thc.exe` แต่ลืมตัวติดตั้ง / เซ็นทับ upstream:** ชน Smart App Control หรือถูก SignPath เพิกถอน → ใช้ลำดับเซ็น 2 ขั้นและแยกบัญชี 20 ไฟล์ (`DR-REL-01` §4)
- **FM-04 เปลี่ยนใบรับรองหรือคีย์คู่ใหม่:** SmartScreen reputation รีเซ็ตเป็น 0 (Microsoft ไม่โอนย้ายข้ามคีย์) → คงใบรับรองเดิมทุกรุ่นและตรวจป้ายผู้เผยแพร่เมื่อต่ออายุ (`DR-REL-01` §4)
- **FM-05 พึ่ง Azure Artifact Signing ในไทย:** ไทยไม่อยู่ใน 12 ประเทศและเรียกเก็บเต็มเดือน → ตัดออกจากแผนสำหรับผู้สมัครในไทย (`DR-REL-01` §4)
- **FM-06 เข้าใจผิดว่า Sigstore ปิด SmartScreen:** ราก Fulcio ไม่มีใน Windows Trust Store → แยกบทบาทในเอกสารให้ชัด (`DR-REL-01` §4)
- **FM-07 SignPath ล้มเหลวบน GitHub Actions:** re-run > 3 ครั้ง, ใช้ self-hosted runner, หรือชื่อ artifact ซ้ำ (`#769`/`#785`) → ตั้ง `disallow_reruns: true`, ใช้ GitHub-hosted runner และชื่อ artifact ไม่ซ้ำ (`DR-REL-01` §4)
- **FM-08 Certum OSS ถูกเพิกถอน:** ใช้ลงนามซอฟต์แวร์เชิงพาณิชย์ → ห้ามใช้เด็ดขาดหากมีส่วนประกอบเชิงพาณิชย์ (`DR-REL-01` §4)
- **FM-09 แก้ไฟล์หลังเซ็น / `.ps1` Encoding:** เปลี่ยน 1 ไบต์เกิด `HashMismatch`; `.ps1` ไร้ BOM เสี่ยง `NotSigned` (แพตช์ พ.ย. 2026) → เซ็นเป็นขั้นตอนสุดท้าย; บันทึก `.ps1` เป็น UTF-16LE BOM / UTF-8 with BOM (`DR-REL-01` §4)
- **FM-10 WinGet `ZoneId=3` และ Scoop `sha256:` Prefix:** WinGet REST source ยังติด MotW; Scoop `autoupdate` อ่าน digest GitHub พลาด → คง Authenticode และแนบ `SHA256SUMS.txt` แยก (`DR-REL-01` §4)
- **FM-11 คีย์รั่วจากโซนซิงก์ / Self-hosted Runner:** PR ภายนอกเข้าถึง runner หรือ `.pfx` ถูกซิงก์ → ใช้ HSM/OIDC ไร้คีย์ถาวร และเก็บคีย์สำรองนอกโซนซิงก์และ Git tree (`DR-REL-01` §4)

**ข้อห้ามเด็ดขาด:** (1) ห้ามแนะนำให้ผู้ใช้ปิด SmartScreen/AV (`DR-REL-01` §3, §6); (2) ห้ามใช้ SignPath เซ็นทับไบนารี upstream OSS (`DR-REL-01` §2); (3) ห้ามรัน PyInstaller ชี้ตรงในโฟลเดอร์ซิงก์คลาวด์ (`verified-invariants-ide-and-web.md` §5)

## 4. เช็กลิสต์ Acceptance Criteria ก่อนปล่อยจริง

- [ ] `signtool verify /pa /v /tw /all <file>` บน `thc-setup-win-x64.exe` และไฟล์ first-party ใน `dist\thc\` คืน **exit code `0`** เท่านั้น (`2` = ไม่ผ่าน), ใช้ `sha256` และ `RFC3161` (`DR-REL-01` §6.1)
- [ ] `Get-AuthenticodeSignature <file>` คืน `Status : Valid` และ thumbprint ตรงกับใบรับรองที่คาดหวัง (`DR-REL-01` §6.1)
- [ ] ตรวจบัญชี 20 ไฟล์ใน `dist/thc` ไม่เซ็นทับ upstream OSS และ `FileVersionInfo` ครบไม่มีค่า default ค้าง (`DR-REL-01` §6.1)
- [ ] ก่อนสมัคร SignPath: มี release + เอกสาร, ระบุข้อความ `"Free code signing provided by SignPath.io, certificate by SignPath Foundation"`, มี privacy policy + uninstaller, เปิด MFA + Branch Rulesets (`DR-REL-01` §5.1)
- [ ] กรณี Defender False Positive (`!ml`): ส่ง **ไฟล์จาก CI artifact** พร้อม SHA-256, ชื่อ detection, และ Security Intelligence version ที่ `https://www.microsoft.com/en-us/wdsi/filesubmission` (*Software developer*) (`DR-REL-01` §6.4)

## 5. ข้อขัดแย้งและช่องว่างข้อมูล (`[Information Gap]` / `[RE-VERIFY BEFORE RELEASE]`)

- **เกณฑ์ SmartScreen:** `[Information Gap]` Microsoft ไม่มี API/พอร์ทัลดูคะแนน SmartScreen, ไม่เปิดเผยจำนวนติดตั้ง/ระยะเวลาปลดเตือนแน่ชัด (ระบุเพียงหลายสัปดาห์/หลายร้อยครั้ง), และไม่ยืนยันผลของ same-key renewal ต่อ reputation (`DR-REL-01` §1)
- **SignPath Foundation:** `[Information Gap]` `terms.html` ไม่ระบุว่าใบรับรอง OSS เป็น OV หรือ EV (แหล่งทุติยภูมิขัดแย้งกัน) และไม่ระบุโควตารายเดือนเป็นตัวเลข (`DR-REL-01` §1–2)
- **Certum OSS:** `[Information Gap]` ไม่พบเอกสารทางการเรื่อง headless CI/OIDC (`APISimplySign` เฉพาะธุรกิจ), และ `[RE-VERIFY BEFORE RELEASE]` ราคา €49.00 ระบุทั้ง gross/net ต้องตรวจภาษีและโควตาก่อนซื้อ (`DR-REL-01` §1–2, §4)
- **Azure & WinGet & CA เชิงพาณิชย์:** `[RE-VERIFY BEFORE RELEASE]` ข้อมูลขัดแย้งบน Microsoft Q&A เรื่องประวัติภาษี 3 ปี/จำกัดแก้เอกสาร 3 ครั้งของ Azure; `[Information Gap]` ไม่พบหลักฐานยืนยันว่า `winget-pkgs` บังคับ Authenticode กับ `.exe` ทุกแพ็กเกจหรือไม่ และไม่มีตารางราคาปฐมภูมิของ CA เชิงพาณิชย์ (OV/EV) (`DR-REL-01` §1–2, §4)
