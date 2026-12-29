# คู่มือปฏิบัติการ: Release Automation/SmartScreen และระเบียบวิธีวัดผลข้อความผิดพลาดภาษาไทย (ThaiCode v2.2.0)

คู่มือปฏิบัติการระดับ Tier 2 สำหรับวางท่อปล่อยรุ่นสาธารณะ (Public Release Pipeline) แบบปลอดความคลาดเคลื่อนของแพ็กเกจ (Manifest Drift) ภายใต้ผู้ดูแลหลักคนเดียว (Solo Maintainer) และระเบียบวิธีวิจัยนำร่อง (Pilot Study) เพื่อประเมินข้อความผิดพลาดของคอมไพเลอร์แบบสองภาษา (Bilingual Compiler Error Messages) ของ ThaiCode v2.2.0 (`DR-V22-OSS-07`, `DR-V22-B1-06`)

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน

การปล่อยรุ่นสาธารณะและการทดสอบประสบการณ์ผู้เรียนต้องยึดเกณฑ์เชิงปริมาณและข้อกำหนดมาตรฐานต่อไปนี้เป็นค่าตั้งต้นในทุกขั้นตอน:

*   **การล็อกไฟล์ปล่อยรุ่นและสิทธิ์ OIDC:** เปิดใช้งาน **การปล่อยรุ่นแบบแก้ไขไม่ได้ (Immutable Releases)** (เปิดใช้ทั่วไป 28 ต.ค. 2025) และใช้ **OIDC Immutable Subject (`sub`) Claims** รูปแบบ `repo:owner@ID/repo@ID:...` (บังคับกับคลังที่สร้างใหม่ เปลี่ยนชื่อ หรือโอนย้ายหลัง 15 ก.ค. 2026) คู่กับการสร้างใบรับรองแหล่งที่มา (Artifact Attestations / SLSA v1.0 Level 2–3) เฉพาะไบนารีและ manifest (`DR-V22-OSS-07`)
*   **อายุใบรับรองและชื่อเสียง SmartScreen:** ภายใต้ **CA/B Forum Ballot CSC-31** (มีผล 1 มี.ค. 2026) อายุสูงสุดของใบรับรองลงนามโค้ดลดจาก 39 เดือนเหลือ **460 วัน** (Certum Open Source ออกให้ **459 วัน** หรือ 1 ปี, ราคาเริ่มต้น **€49/ปี** อ้างอิง 24 พ.ย. 2026) และใบรับรอง EV ไม่มีสิทธิพิเศษข้ามคำเตือน SmartScreen ทันทีอีกต่อไป จึงต้องลงนามด้วย SHA-256+ พร้อม **การประทับเวลา RFC 3161 (RFC 3161 Timestamping)** ทุกครั้งและแจ้งเตือนต่ออายุล่วงหน้า 60/30/14 วัน (`DR-V22-OSS-07`)
*   **เกณฑ์เวลาทดลองใช้งานครั้งแรก (Time-to-First-Run):** ตั้งเป้าให้ผู้ใช้รันโค้ดแรกได้ใน **< 5 นาที** ผ่านสนามเด็กเล่น WASM แบบไม่บังคับสมัครสมาชิก (Zero-Signup Static WASM Playground), ไฟล์พกพาในตัวเอง (Self-Contained Archive) คู่กับลายเซ็น `minisig` และ `SHA256SUMS.txt` (`DR-V22-OSS-07`)
*   **เพดานข้อความผิดพลาดภาษาไทย (Thai B1 ECEM):** อ้างอิงเกณฑ์ความยาวคำใบ้สากลราว 29–30 คำภาษาอังกฤษใน 2 ประโยค จึงตั้งเพดานเบื้องต้นของไทยที่ **คำอธิบาย ≤ 2 ประโยค + `Hint:` ≤ 1 ประโยค**, แสดง **ข้อผิดพลาดแรกครั้งละ 1 ข้อความ (First Error First)** (64% ของผู้เรียนสับสนเมื่อเห็นหลายข้อความและมีเพียง 22% แก้อันแรกก่อน; ผู้เรียนใช้เวลา 13–25% ของงานอ่าน CEM), วางรหัสข้อผิดพลาดไว้ท้ายสุด, ระบุเลขบรรทัดทั้งต้นทางและจุดเรียกกรณีข้ามบรรทัด, และใช้ข้อความแบบ **กฎที่ตรวจทานโดยผู้สอน ≥ 2 คน (Rule-Based)** สำหรับ Top 10–20 CEMs ในรอบ Pilot โดยแยกโหมดกระชับสำหรับมนุษย์ออกจากโหมดละเอียดสำหรับ AI (`DR-V22-B1-06`)
*   **ขนาดกลุ่มตัวอย่างและกำลังทางสถิติ (Pilot Sample & Power):** ใช้แบบแผน **การทดลองสลับเงื่อนไขภายในกลุ่มเดียวกันแบบปิดบังผู้เรียน (Single-Blind Within-Subject Crossover A/B)** รับสมัคร **N = 32 คน** (หรือ **34 คน** เผื่อการแจกแจงเบ้สุดโต่ง) เพื่อคงข้อมูลคู่สมบูรณ์ **≥ 26–27 ชุด** (เผื่อสูญหาย ~15%) ให้กำลังทางสถิติ **≥ 80%** ที่ขนาดอิทธิพล *d* = 0.6, α = 0.05 สองด้าน (Wilcoxon signed-rank, *r* = 0.5) คู่กับ **กลุ่มย่อย Think-Aloud แบบย้อนหลัง (RTA) n = 10–12 คน** ที่ตรวจพบปัญหาคำศัพท์ที่เกิดใน 15–20% ของผู้เรียนได้ 80.3–93.1% (`DR-V22-B1-06`)

## 2. ตารางตัดสินใจและขั้นตอนปฏิบัติงาน (Decision Tables & Workflow Steps)

### 2.1 (ก) Release Automation, Manifest Drift & SmartScreen/SignPath

ผู้ดูแลคนเดียวต้องแยกขอบเขตความรับผิดชอบระหว่างคลังกลางกับคลังตนเอง และเลือกกลไกการลงนามโค้ดตามสถานะสัญญาอนุญาตและงบประมาณเพื่อไม่ให้การปล่อยรุ่นสะดุด (`DR-V22-OSS-07`):

| หัวข้อตัดสินใจ | ทางเลือกหลักที่แนะนำ (v2.2.0) | ทางเลือกสำรอง / เงื่อนไขเปลี่ยนผ่าน | ข้อจำกัดและจุดที่ต้องระวัง (`DR-V22-OSS-07`) |
| :--- | :--- | :--- | :--- |
| **การลงนามโค้ด Windows** | **SignPath Foundation ($0)** บน GitHub-hosted runners + `disallow_reruns: true` | **Certum Open Source (€49/ปี)** หากโดนปฏิเสธเพราะ traction น้อย; พัก **Azure Artifact Signing** ($9.99/ด.) | SignPath ห้าม dual-license/upstream binary; Certum ห้ามใช้เชิงพาณิชย์เด็ดขาด; Azure ยังไม่ยืนยันการรองรับประเทศไทย |
| **แพ็กเกจ Windows** | **Scoop Custom Bucket** (`checkver: "github"`, `hash.url`) + **WinGet** (`winget-releaser`/Komac) | `.\bin\checkver.ps1 -u` บน scheduled Actions สำหรับ Scoop | `winget-releaser` ใช้ได้หลัง publish แล้วเท่านั้นและ **บังคับ Classic PAT** (`public_repo` + `workflow`), ไม่รองรับ Fine-grained PAT |
| **แพ็กเกจ macOS** | **Homebrew Tap ส่วนตัว** (Fine-grained PAT) + `livecheck` + `brew lgtm --online` | **Developer ID + Notarization ($99/ปี)** ผ่าน `anchore/quill`; **homebrew/core** เมื่อ build จาก source ได้ | เลี่ยง `ExtractPlist`; ห้ามใช้ `--no-quarantine` (เลิกใช้ Homebrew 5.0.0); ระวัง Homebrew 5.1.14 ล้าง `HOMEBREW_GITHUB_API_TOKEN` |
| **Onboarding < 5 นาที** | **Zero-Signup Static WASM Playground** + Archive พร้อม `minisig` | แยก **GitHub Discussions + Issue Forms** และ Release Notes แบบแบ่ง Tier | `minisig` ไม่ปิดคำเตือน SmartScreen ให้ผู้ใช้ทั่วไป จึงต้องมีหัวข้ออธิบาย SmartScreen และแฮชในหน้าดาวน์โหลด |

ขั้นตอนปฏิบัติงานปล่อยรุ่นแบบ **Draft → Verify → Publish → Distribute** เพื่อกัน Manifest Drift ดำเนินการตามลำดับต่อไปนี้ (`DR-V22-OSS-07`):

1. **เตรียมคลังและสภาพแวดล้อม (Phase 0):** Pin ทุก third-party GitHub Actions ด้วย **full commit SHA**, ตั้งค่าเริ่มต้น `permissions: contents: read`, เปิด Immutable Releases, และเก็บ `SIGNPATH_API_TOKEN` กับ Classic PAT / Fine-grained PAT ไว้เฉพาะใน **GitHub Environment ชื่อ `release`** ที่จำกัดเฉพาะแท็ก `v*`
2. **คอมไพล์และลงนามใน Draft (Phase 1):** บิลด์บน GitHub-hosted runners ด้วยชื่อไฟล์ผูกเวอร์ชันถาวร (เช่น `thaicode-v2.2.0-x86_64-pc-windows-msvc.zip`), อัปโหลดผ่าน `actions/upload-artifact` v4+, ลงนามไบนารีและ DLL ทุกไฟล์ด้วย SHA-256+ พร้อม RFC 3161 Timestamp, และตรวจ product version metadata ใน CI ให้ตรงกับ `2.2.0` (กัน `wingetbot` ดึงเลข build ของ Windows มาซ้อนทับ)
3. **ตรวจสอบแล้วเผยแพร่ (Phase 2):** สร้าง `SHA256SUMS.txt`, `minisig` และ Artifact Attestations อัปโหลดเข้า **Draft Release** แล้วตรวจความครบถ้วนก่อนกด Publish (เพราะแก้ไขไม่ได้หลัง Publish), จากนั้นรันสเต็ปตรวจ `HTTP 200 OK` และเทียบ SHA-256 จาก URL สาธารณะก่อนส่งต่อ
4. **อัปเดตตัวจัดการแพ็กเกจ (Phase 3):** สั่ง `winget-releaser` พร้อมรัน `winget validate` และตรวจ `thaicode --version` (exit 0) โดยระวังป้ายบล็อกของ WinGet (`Error-Hash-Mismatch`, `URL-Validation-Error`, `Validation-Domain`, `Validation-HTTP-Error`, `Portable-Archive`, `ElevationRequirement: elevationRequired`), แล้วจึงอัปเดต Scoop Custom Bucket และ Homebrew Tap

### 2.2 (ข) ECEM Metrics & Thai Error-Message Pilot Study Design

เนื่องจากหลักฐานปี 2014–2026 ชี้ว่าข้อความเสริมไม่ลดข้อผิดพลาดเสมอไป (เช่น Decaf ลดได้ 32% แต่ CodeWrite และ Athene ไม่พบผลต่างนัยสำคัญ ส่วน Python EPEM ปี 2021 มี LSE สูงกว่า 27.1% เทียบกับ 23.2%, *p* < 0.01) และข้อความยาวเกินทำให้เวลาตอบสนองช้าลง จึงต้องวางแผนทดลอง Pilot แบบคุมตัวแปรแทรกซ้อนอย่างรัดกุม (`DR-V22-B1-06`):

| ประเด็นออกแบบการทดลอง | เกณฑ์ที่เลือกใช้ใน Pilot | เหตุผลและข้อจำกัดเชิงประจักษ์ (`DR-V22-B1-06`) |
| :--- | :--- | :--- |
| **แบบแผน A/B Test** | **Within-Subject Crossover (AB/BA) + Latin Square** | ลดขนาดตัวอย่างจาก N = 90–136 (Between-Subject) เหลือ N = 32 (คง ≥ 26–27 คู่) |
| **ตัวชี้วัดหลัก (Primary)** | **RED** + **Censored Median Time-to-Fix** (เพดาน 1,000 วินาที) | RED จับการติดหล่มต่อเนื่องไว (ระวัง zero-inflation; ข้อมูลไม่เป็นศูนย์ลดจาก 95.94% ระดับผู้ใช้เหลือ 35.31% ระดับ task-session ที่ช่องว่าง ≤ 20 นาที); ใช้ควอนไทล์ ± 2MADe; **เลี่ยง Watwin** |
| **ตัวชี้วัดรอง (Secondary)** | **Improvement Rate (IR)** + **EQ (ตรึงสูตรเดียว)** | EQ มีความต่างของตัวหาร *M* (8 vs 9 vs 11) ในวรรณกรรม จึงต้องล็อกสูตรเดียวกันตลอดโครงการ |
| **โปรโตคอล Think-Aloud** | **Retrospective Think-Aloud (RTA)** แยกจากรอบจับเวลา (n = 10–12) | หลีกเลี่ยง Concurrent Think-Aloud (CTA) รบกวน Time-to-Fix และเพิ่มภาระทางปัญญา; แบ่งชั้นทักษะอังกฤษต่ำ 5–6 / กลาง 5–6 |
| **แหล่งสร้างข้อความ B1** | **Rule-Based** (ตรวจโดยผู้สอน ≥ 2 คน, คลังศัพท์ 15–30 คำ) | ห้ามใช้ LLM สร้างข้อความสดใน Pilot เพราะอ้างอิง Codex 2023 พบคำแนะนำแก้โค้ดผิด 39–58% |

การดำเนินงาน Track A + Track B ใช้เวลา 60 นาทีต่อผู้เข้าร่วม (Pre-screen ก่อนเริ่ม n = 4–6 คน) แบ่งเป็นช่วงที่ 1 (20 นาที: P1+A หรือ P2+B) → พักสายตา/Washout (5 นาที) → ช่วงที่ 2 (20 นาที: P2+B หรือ P1+A) → โจทย์ถ่ายโอนความรู้ P3 แบบ **ปิด `Hint:` ทั้งหมด** (10 นาที) → แบบสอบถามทัศนคติ 2 มิติ (เกณฑ์ความสม่ำเสมอ ≥ 6/8 ข้อ) + NASA-TLX (5 นาที) โดยตัดสินใจหลังจบ Pilot ตามเกณฑ์เชิงปฏิบัติที่เสนอ (Proposed Operational Heuristics) ต่อไปนี้ (`DR-V22-B1-06`):

| เกณฑ์ตัดสินใจ | Go (ขยายสู่ Full-Scale RCT) | Revise (ปรับ B1 แล้วทดสอบซ้ำ) | No-Go / Pivot |
| :--- | :--- | :--- | :--- |
| **คุณภาพคำแปลไทย** | ไม่พบคำผิดบริบทร้ายแรง; อัตราคำกำกวม/แปลผิด < 15% | พบคำกำกวม/แปลผิด 15–30% หรือ ≥ 25% ข้าม `Hint:` | ≥ 50% รายงานว่าวงเล็บอังกฤษ/ไทยสับสนกว่าเดิม |
| **RED / Time-to-Fix** | มัธยฐาน Time-to-Fix หรือ RED ลดลง และ P3 ไม่ลด | ผลต่างไม่ชัดเจน หรือพบค่าศูนย์ > 70% | B1 เพิ่ม RED หรือทำให้คะแนน P3 ลดลงอย่างมีนัยสำคัญ |
| **ภาระการรับรู้** | ≥ 60% จัด B1 เป็น Liked (≥ 6/8 ข้อ) และไม่เครียดเพิ่ม | NASA-TLX สูงกว่า Control (สัญญาณ wall of text) | เวลาแก้ช้าลงและภาระทางปัญญาสูงขึ้นพร้อมกัน |

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด (Checklist & Guardrails)

### 3.1 เช็กลิสต์ตรวจรับก่อนส่งมอบ (Acceptance Checklist)

*   **Release & Security (`DR-V22-OSS-07`):** เปิด Immutable Releases, Pin commit SHA ทุก third-party action, ตรวจ OIDC `sub` claim, ยืนยันการลงนามทุกไบนารี/DLL ด้วย RFC 3161 Timestamp และตรวจ product version metadata ให้ตรงกับแท็กก่อนกด Publish
*   **Package Managers & Onboarding (`DR-V22-OSS-07`):** ทดสอบ `HTTP 200 OK` + SHA-256 หลัง Publish, ผ่าน `winget validate` และ `thaicode --version`, อัปเดต Scoop (`checkver`/`hash.url`) และ Homebrew Tap (`brew lgtm --online`), พร้อมเผยแพร่ `SHA256SUMS.txt`, `minisig` และคำอธิบาย SmartScreen
*   **Pilot Study & Ethics (`DR-V22-B1-06`):** ผ่าน Pre-screen (n = 4–6) และตรวจ Telemetry logging, จัดทำคลังศัพท์ 15–30 คำโดยผู้สอน ≥ 2 คน, ผ่าน Informed Consent + Grade Neutrality + Pseudonymization (ตัดชื่อ/รหัสนักศึกษา), และเปิดสิทธิ์เข้าถึงรูปแบบที่ดีกว่าหลังปิด Pilot (Debriefing)

### 3.2 ข้อห้ามเด็ดขาด (Guardrails)

*   **ห้ามใช้ Vanity URL หรือแก้ไฟล์หลัง Publish:** ห้ามใช้ URL อย่าง `latest`, ห้ามวางไฟล์ที่ยังไม่ลงนามใน Release ถาวรเมื่อเปิด Immutable Releases, ห้ามรัน `pull_request_target` หรือเก็บ Classic PAT นอก Environment `release`, และห้ามส่งไฟล์ไปยัง `microsoft.com/wdsi/filesubmission` เพื่อเร่ง SmartScreen reputation (ใช้เฉพาะกรณี false-positive จากแอนติไวรัส) (`DR-V22-OSS-07`)
*   **ห้ามใช้รูปแบบต้องห้ามใน Package Managers:** ห้ามใช้ singleton manifest (`Manifest-Singleton-Deprecated`) หรือสคริปต์ `.bat`/`.ps1` (`Scripted-Application`) ใน WinGet, ห้ามใช้ `--no-quarantine` หรืออ่าน `HOMEBREW_GITHUB_API_TOKEN` ตรงๆ ใน Homebrew Cask, และห้ามแนะนำผู้ใช้รัน `xattr` ข้าม Gatekeeper (`DR-V22-OSS-07`)
*   **ห้ามปนเปื้อนตัวแปรใน Pilot:** ห้ามซ้อนรูปแบบ Side-by-Side เข้ามาใน Pilot รอบแรก, ห้ามนำเวลาจากรอบ CTA มารวมกับสถิติ A/B Test, ห้ามแสดงข้อความผิดพลาดซ้อนหลายอันพร้อมกันในระยะทดสอบแรก, และห้ามแสดง `Hint:` หากกฎยังไม่แม่นยำหรือใช้ LLM สร้างสดโดยไม่มีป้ายเตือน (`DR-V22-B1-06`)

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป ([Information Gap] / [UNVERIFIED — DROP])

*   **สถานะคลังโค้ดและสแตก ThaiCode (`DR-V22-OSS-07`, `DR-V22-B1-06`):** `[Information Gap]` ไม่พบหลักฐานสาธารณะยืนยันคลังซอร์สโค้ดทางการ สัญญาอนุญาต (OSI-approved/dual-license) รูปแบบตัวติดตั้ง ภาษาที่ใช้พัฒนาคอมไพเลอร์ หรือรายการรหัสข้อผิดพลาดจริงของ ThaiCode v2.1.1 / v2.2.0
*   **เครื่องมือปล่อยรุ่นและนโยบายภายนอก (`DR-V22-OSS-07`):** `[Information Gap]` ขาดเอกสารทางการปี 2025–2026 ของ `wingetcreate` CLI, `release-please`, และความคืบหน้า Scoop ใน `cargo-dist`; ยังไม่ยืนยันระดับใบรับรอง OV/EV ของ SignPath Foundation, การเปิดรับประเทศไทยของ Azure Artifact Signing, เอกสาร redline ฉบับเต็มของ CSC-31, และประกาศทางการจาก `docs.brew.sh` เรื่องวันถอด unsigned casks (ก.ย. 2026 มาจากเอกสาร DNSControl) รวมถึงไม่มี A/B test เชิงปริมาณยืนยัน conversion rate ของกรอบ `< 5 นาที`
*   **ระเบียบวิธีวัดผลและงานวิจัยอ้างอิง (`DR-V22-B1-06`):** `[Information Gap]` ไม่พบงานวิจัยที่ผ่านการทบทวนโดยผู้ทรงคุณวุฒิซึ่งทดสอบรูปแบบสองภาษาไทย–อังกฤษด้วย RED/EQ โดยตรง หรือเทียบแบบ Side-by-Side กับแบบแทรกวงเล็บ; เอกสารเต็มของ **BicePy (Ghosh, 2023)** ถูกจำกัดสิทธิ์การเข้าถึง (`[UNVERIFIED — DROP]` สำหรับข้อกล่าวอ้างเชิงประจักษ์ของ BicePy); ขาดตารางน้ำหนักย่อย Watwin Score และช่วง ΔT 10–20 วินาทีของ EQ ในแหล่งที่เข้าถึงได้; ยังไม่มีดัชนีอ่านง่ายเฉพาะภาษาไทย, NASA-TLX ภาษาไทยที่ผ่านการตรวจความเที่ยงตรง, และแม่แบบ IRB/PDPA เฉพาะบันทึกการคอมไพล์
