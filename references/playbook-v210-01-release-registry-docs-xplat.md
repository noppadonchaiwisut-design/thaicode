# คู่มือปฏิบัติการ AI Agent: Release, Code Signing, Lightweight Package Fetch, Thai Docs และ Cross-Platform Builds สำหรับ ThaiCode v2.1

เอกสารฉบับนี้กลั่นข้อกำหนดทางสถาปัตยกรรม ค่าพารามิเตอร์มาตรฐาน เช็กลิสต์ตรวจรับ และช่องว่างข้อมูลจากเอกสารวิจัยทั้ง 5 ฉบับของ ThaiCode v2.1 เพื่อให้ AI Agent และผู้ดูแลโครงการนำไปปฏิบัติงานได้ทันทีโดยไม่แต่งเติมเกินหลักฐาน

---

## 1. สรุปกฎเหล็กและค่าพารามิเตอร์มาตรฐาน

- **แยกความน่าเชื่อถือซัพพลายเชน (Supply-Chain Verification) ออกจาก Authenticode/SmartScreen:** เปิดใช้ GitHub Actions แบบตรึงคอมมิตเต็ม (Full Commit SHA), `permissions: {}` ระดับ Workflow, Sigstore Keyless OIDC, `actions/attest@v4`, Minisign ออฟไลน์ และ GitHub Immutable Releases ทันทีตั้งแต่ `rc.1` โดยห้ามผูกวันปล่อยรุ่นกับระยะเวลารออนุมัติใบรับรองฟรีจากภายนอก (`DR-V21-01-ลงนามโค้ด-Sigstore-และช่องทางเผยแพร่.md`)
- **ข้อจำกัดใบรับรองลงนามโค้ด (Code Signing) ปี 2024–2026:** ใบรับรอง Extended Validation (EV) ไม่ข้ามหน้าต่างเตือน SmartScreen ทันทีอีกต่อไป (ตั้งแต่ปี 2024); กุญแจส่วนตัว OV/IV ต้องเก็บในฮาร์ดแวร์ FIPS 140-2 Level 2 / CC EAL 4+ หรือ Cloud HSM (ตั้งแต่ 1 มิ.ย. 2023); อายุใบรับรองสูงสุดลดเหลือ 458–460 วัน (ตั้งแต่ 1 มี.ค. 2026 ตาม CA/Browser Forum Ballot CSC-31) จึงต้องบังคับใช้ RFC 3161 Timestamping ทุกครั้ง (`DR-V21-01-ลงนามโค้ด-Sigstore-และช่องทางเผยแพร่.md`, `DR-V21-S1-01-ขั้นตอนสมัคร-SignPath-Winget-Scoop-OpenVSX.md`)
- **สิทธิ์ภูมิภาค Azure Artifact Signing:** แผน Basic ราคา $9.99/เดือน (สูงสุด 5,000 ลายเซ็น/เดือน) รองรับองค์กรใน 12 ประเทศ/กลุ่มภูมิภาค และบุคคลธรรมดาเฉพาะสหรัฐฯ กับแคนาดา — ประเทศไทยยังไม่รองรับและไม่มีขอยกเว้นรายกรณี (`DR-V21-01-ลงนามโค้ด-Sigstore-และช่องทางเผยแพร่.md`)
- **เครื่องมือตรวจยืนยันและ SBOM:** ปักหมุด `cosign >= 3.1.7` (≥ 3.1.6) และ `gh >= 2.97.0` (คงใช้ Rekor v1 เป็นค่าเริ่มต้น); ใช้ `actions/attest@v4` (แทน `attest-sbom`, คุม Subjects ≤ 1,024, Predicate < 16 MB); ตรวจ CycloneDX 1.7 ด้วย `cyclonedx-cli validate --fail-on-errors` และ SPDX 3.0.1 แยกด้วย `cosign sign-blob --yes --bundle`; ไฟล์บน GitHub Release ต้อง < 2 GiB/ไฟล์ และรวม ≤ 1,000 ไฟล์ (`DR-V21-01-ลงนามโค้ด-Sigstore-และช่องทางเผยแพร่.md`)
- **คลังแพ็กเกจไฟล์สถิต (Static HTTP Registry) ของ `thc pkg` ระยะแรก:** แจกจ่ายดัชนี JSON สถิต (`/meta/root.json`, `/meta/snapshot.json`, `/@ns/pkg/meta.json`) และอาร์ไคฟ์ `.tar.gz` ภายใต้ `@namespace/name` โดยไม่รันเซิร์ฟเวอร์กลาง; บังคับกฎ Zero Post-Install Scripts (`build-policy = "none"`), แฮชคู่ SHA-256 (`archive-sha256` และ `tree-sha256`), ลายเซ็น Minisign Ed25519 (prehashed `ED`) ในโครงสร้าง TUF-lite, และตัวคลายอาร์ไคฟ์แบบ Fail-Closed ที่ปฏิเสธ Symlink/Hardlink ทุกชนิด (`DR-V21-02-ดึงโมดูลแบบเบา-และไฟล์ล็อก.md`)
- **เว็บเอกสารไทยและ WASM Playground:** โฮสต์บน Cloudflare Pages (Free Tier, static bandwidth ไม่จำกัด, เพดาน 20,000 ไฟล์, 25 MiB/ไฟล์, `_headers` ≤ 100 กฎ); ใช้ Astro Starlight (รองรับไทยตั้งแต่ PR #3663) + Pagefind v1.6.0 (ICU4X ตัดคำไทย PR #1383) + Shiki Build-time; ใช้ `opfs-sahpool` ใน Dedicated Web Worker (ไม่ต้องใช้ COOP/COEP) และห้ามเปิด `COEP: require-corp` ทั่วทั้งเว็บ; ลิงก์แชร์ `#code=v1.<payload>` เข้ารหัสผ่าน `CompressionStream` + Base64url บน URL Fragment; Azure DevOps Global PAT ปลดระวาง 27 ม.ค. 2027 ต้องย้ายไป OIDC (`DR-V21-03-เว็บเอกสารไทย-และ-WASM-Playground.md`)
- **บิลด์ข้ามแพลตฟอร์ม (Cross-Platform Builds):** ใช้ GitHub-hosted Runners ฟรีสำหรับ Public Repo; Wasmtime 52.0.1 โหมด Cranelift-Only ไม่รองรับสถาปัตยกรรม 32 บิต และ `wasm32-wasip1` ไม่สามารถคอมไพล์ฟีเจอร์ `runtime` เพื่อรัน Wasm ซ้อนได้; Android Termux (`aarch64-linux-android`) ต้องปิด `rustls-platform-verifier` (JNI) ไปใช้ `webpki-roots` และบิลด์ด้วย NDK r28+ (16 KB ELF alignment); macOS แจกผ่าน Homebrew Formula/curl เพื่อเลี่ยง `com.apple.quarantine` (`DR-V21-08-บิลด์ข้ามแพลตฟอร์ม-Linux-macOS-Android.md`)

---

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ

### (ก) SignPath / WinGet / Scoop / OpenVSX สำหรับนักพัฒนาเดี่ยว (`DR-V21-S1-01`, `DR-V21-01`)

| ช่องทาง | ขอบเขตแพ็กเกจ (Artifact Scope) | เกณฑ์และอุปสรรคหลัก | ระบบยืนยันตัวตน CI (Auth) | รอบตรวจและ SmartScreen |
| :--- | :--- | :--- | :--- | :--- |
| **Scoop Custom Bucket** | JSON Manifest (`thc-beta.json` / รุ่นเสถียร) | ไม่มีเกณฑ์ดาว/ฟอรก์ เปิดใช้ได้ทันที | `GITHUB_TOKEN` (`contents: write`) + Excavator (ทุก 4 ชม.) | อัปเดตในคลังตนเอง ~48.9 วินาที; ไม่ช่วยข้าม SmartScreen |
| **Microsoft WinGet** | `winget-pkgs` ชี้ URL ผู้พัฒนา (`portable`, `inno` ฯลฯ) | ไม่มีเกณฑ์ดาว/ฟอรก์; ต้องเซ็น CLA, ผ่าน `winget validate` และ SandboxTest | Classic PAT (`public_repo` + `workflow`) สำหรับ `winget-releaser` (ไม่รองรับ OIDC) | ปิด `Needs-Author-Feedback` ใน 8 วัน; หลัง Merge ขึ้นระบบ ~1 ชม.; ไม่ข้าม SmartScreen |
| **SignPath Foundation** | ลงนามไบนารีของตนเอง (ชื่อผู้เผยแพร่: `SignPath Foundation`) | สัญญาอนุญาต OSI, ห้ามเครื่องมือแฮก/สแกนพอร์ต/ช่องโหว่, ต้องมี Code signing policy, MFA + 3 บทบาททีม, ใช้ GitHub-hosted runners | `SIGNPATH_API_TOKEN` + GitHub App (`actions: read`, `contents: read`) | ไม่มี SLA (กรณีศึกษา 2026 รอ 52 วันแล้วถูกปฏิเสธเพราะขาดแรงดึงดูดสาธารณะ); Action รอผล 600 วิ; ระดับ OV ไม่ข้าม SmartScreen ทันที |
| **Eclipse Open VSX** | เฉพาะส่วนขยาย `.vsix` (ไม่รองรับ `.exe`) | ลงนาม Publisher Agreement; เคลม Namespace Owner ด้วยบัญชี GitHub อายุ ≥ 12 เดือน; ชื่อ `publisher` ตรวจ Case-Sensitive | รุ่นแรกใช้ PAT ก่อน แล้วย้ายเป็น OIDC Trusted Publishing (`id-token: write`, Token อายุ 5 นาที) | สแกน Pre-publish (มี.ค. 2026+) ราว 5–10 วินาที; เคลม Namespace กรณีศึกษาใช้ 3 วัน |

**ลำดับลงมือปฏิบัติสำหรับ `thc.exe`:** (1) เปิด Scoop Custom Bucket ทันทีด้วย `thc-beta.json` (`checkver.regex`/`jsonpath`) สำหรับ `rc.1` → (2) ส่ง Manifest `portable` เข้า WinGet หลังปล่อย GitHub Release แบบ Published → (3) สะสมแรงดึงดูดสาธารณะ ตรวจข้อห้ามเครื่องมือแฮก และสร้างหน้า Code signing policy ก่อนยื่น SignPath (หรือประเมินใบรับรอง OV/IV อย่าง Certum €49/ปี) → (4) ยื่น Scoop Main เมื่อครบเกณฑ์ (500 ดาว และ/หรือ 150 ฟอรก์, Non-GUI) และปล่อย `.vsix` บน Open VSX/VS Marketplace ผ่าน OIDC

### (ข) โครงสร้าง `thaicode.lock` แบบเบาและลำดับ Fail-Closed (`DR-V21-02`)

ฟิลด์บังคับใน `thaicode.lock` (จัดเรียงคีย์คงที่ตามแนวทาง PEP 751):
- **ส่วนหัว:** `lock-version = "1.0"`, `resolver` (`"mvs-1"` หรือ `"pubgrub-1"`), `unicode-version = "17.0.0"`, `package-policy` (`"ascii-strict"` หรือ `"nfc-uts39-single-script"`).
- **ส่วน `[registry]`:** `id`, `url`, `meta-version` (เลข monotonic), `snapshot-sha256`, `expires-at`, `root-key-ids`.
- **ส่วน `[[package]]`:** `id` (`@ns/pkg`), `fingerprint` (64-bit ถาวรกัน fork สวมรอย), `version`, `source-kind` (`"registry"` | `"git"` | `"path"`), `commit-id` (บังคับ Full 40-char SHA เมื่อเป็น `"git"`), `size` (ไบต์จริง), `archive-sha256`, `tree-sha256`, `build-policy = "none"`, `depexts` (แจ้งเตือนอย่างเดียว), และ `[package.signature]` (`format = "minisign-ed-v1"`, `key-id`, `trusted-comment` ผูก id/version/fingerprint/แฮชคู่, `minisig-b64`).

**ลำดับตรวจ Fail-Closed 10 ขั้นตอน (ล้มเหลวข้อใดให้หยุดทันทีและห้ามเขียนทับแคช/ไฟล์ล็อก):**
1. **Lock Gate:** ตรวจ `lock-version` และบังคับ `--frozen`/`--locked` ใน CI
2. **Identifier & Confusable Gate:** ปฏิเสธ non-NFC (ห้ามแปลงอัตโนมัติ), เทียบชน `casefold(skeleton(name))` ตาม `unicode-version` และปฏิเสธ `Default_Ignorable_Code_Point`/Bidi controls/เครื่องหมายกำกับซ้ำเกิน 4 ตัว
3. **TUF-lite State Gate:** ตรึง `now` ต้นรอบ, ตรวจลายเซ็น Root/Snapshot/Targets, กัน Rollback (`meta-version`), Freeze (`expires-at`), Mix-and-Match (`snapshot-sha256`)
4. **Origin & Fingerprint Gate:** บังคับ 40-char SHA สำหรับ Git, ปฏิเสธการเปลี่ยน `fingerprint` เว้นแต่ระบุ `--allow-fork-replace`
5. **Single Signed Authority Gate:** ยึดแฮชและรายการ `revoked` จากเมทาดาต้าที่ลงลายเซ็นหรือ `thaicode.lock` เท่านั้น
6. **Transport & Endless-Data Gate:** บังคับ HTTPS, นับไบต์จริงเทียบ `size` (ตัดทันทีหากเกิน), โหมด `--offline` ห้ามเปิดซ็อกเก็ต
7. **Pre-Extraction Crypto Gate:** ตรวจ `archive-sha256`, ลายเซ็น Minisign (`ED` prehashed ด้วย BLAKE2b-512), `trusted-comment`, และรายการ `revoked`
8. **Hardened Extraction Gate:** คลายลง Staging Dir แบบจำกัดขนาด/จำนวนไฟล์; ปฏิเสธ Symlink, Hardlink, Device node, FIFO, `..`, พาธ Absolute, ชื่อมี `\n`, ชื่อชนกันแบบ case-insensitive และเปิดเขียนด้วย `O_NOFOLLOW`
9. **Canonical Tree Hash & Atomic CAS:** คำนวณ `tree-sha256` (`<hex-sha256> <exec-bit-0-or-1> <rel-path>\n` เรียง lexicographical) แล้ว atomic rename เข้า Local CAS แบบ read-only (หรือ `vendor/`)
10. **No-Exec & Audit Gate:** ห้ามรันโค้ดแพ็กเกจใดๆ และตรวจทวนออฟไลน์ด้วย `thc pkg verify` ก่อนบิลด์

### (ค) Pagefind ICU4X + WASM Docs และ .vsix Dual-Store (`DR-V21-03`)

- **Cloudflare Pages (`_headers`):** เขียนแต่ละบรรทัดให้สั้นกว่า 1,000 ตัวอักษร; ตั้ง `Content-Type: application/wasm`, `Content-Security-Policy: script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'`, และ `Cache-Control: public, max-age=31536000, immutable` เฉพาะไฟล์เติมแฮช (ห้ามใส่ `immutable` ให้ HTML); ไม่เปิด `COEP: require-corp` ทั่วเว็บเอกสาร (จำกัดเฉพาะ `/playground/*` หาก `tc_wasm_bg.wasm` ใช้ SharedArrayBuffer จริง)
- **การค้นหาและไฮไลต์ภาษาไทย:** ใช้ Astro Starlight + Pagefind v1.6.0 (`<html lang="th">`, ไบนารี `extended`, ตั้งค่า Include Characters สำหรับสัญลักษณ์ ThaiCode) และทดสอบ Search จาก `npm run build` เสมอ (ค้นหาไม่ทำงานใน `npm run dev`); เอกสาร Static ใช้ Shiki โหลด Grammar ผ่าน `JSON.parse(...)` (ไม่ส่ง Path string), ส่วน Playground ใช้ `createJavaScriptRegexEngine()` ร่วมกับ Debounce/Web Worker และ **ห้ามใช้ `@shikijs/langs-precompiled`**
- **SQLite WASM & ลิงก์แชร์:** ใช้ `opfs-sahpool` ใน Dedicated Web Worker, ตั้งขนาด Pool เผื่อ Journal/Temp, ชื่อไฟล์นำหน้า `/` ให้ตรงกันทั้งนำเข้าและเปิด, และทำ Leader Election ผ่าน `BroadcastChannel` (ห้ามตกไป In-Memory เงียบๆ); ลิงก์ `#code=v1.<payload>` บีบอัดด้วย `CompressionStream` → Base64url (`-_`) และอัปเดตผ่าน `history.replaceState()`
- **การปล่อย `.vsix` สองช่องทาง:** Build `.vsix` ครั้งเดียว (มี `.vscodeignore`, ไอคอน PNG ≥ 128×128 px, ห้าม SVG, ขนาด < 256 MB ตามเพดาน Proxy Open VSX) แล้วเผยแพร่ผ่าน `vsce publish --oidc` และ `ovsx publish --trusted-publishing` พร้อมแนบ SHA-256

### (ง) Cross-Platform CI Matrix (`DR-V21-08`)

| ระยะ | Target Triple | GitHub Runner (พิน Label) | Toolchain / Flags / TLS หลัก | ช่องทางแจกจ่ายและหมายเหตุสำคัญ |
| :--- | :--- | :--- | :--- | :--- |
| **Baseline** | `x86_64-pc-windows-msvc` | `windows-2025` | Rust 1.101.0, `trim-paths = "object"`, `aws-lc-sys` (`prebuilt-nasm` non-FIPS / NASM) | GA; ระวังไดรฟ์ `D:` เปลี่ยนเป็น ReFS (30 พ.ย. 2026) |
| **ระยะที่ 1 (GA)** | `x86_64-unknown-linux-gnu` | `ubuntu-22.04` (คุม floor glibc) | บิลด์เนทีฟ + `trim-paths = "object"`; TLS fallback `webpki` + OS CA | GA; ตรวจ `ldd --version` และ `diffoscope` |
| **ระยะที่ 1 (GA)** | `aarch64-unknown-linux-gnu` | `ubuntu-24.04-arm` | บิลด์เนทีฟ; **ห้ามใช้ `jemalloc`** (เสี่ยงพังข้ามเครื่อง 4 KB / 16 KB) | GA; รัน Smoke test บน Runner ARM64 จริง |
| **ระยะที่ 2 (GA)** | `aarch64-apple-darwin` | `macos-26` (หรือ `macos-15`) | พิน Xcode/Clang/SDKROOT; `ad-hoc signing` ของ linker; TLS `Security.framework` | **Homebrew Formula Tap** + `curl`/`gh` (ไม่ติด quarantine, ต้นทุนศูนย์) |
| **ระยะที่ 3 (Beta→GA)** | `x86_64` & `aarch64-unknown-linux-musl` | `ubuntu-24.04` / `ubuntu-24.04-arm` | `cargo-zigbuild` หรือ Alpine container + `-C target-feature=+crt-static`; วัดเทียบ `mimalloc v3.7.3` | Static binary; ตรวจ `ldd`, panic unwind และ Wasmtime |
| **ระยะที่ 4 (Experimental)** | `aarch64-linux-android` | `ubuntu-24.04` + **NDK r28+** | ปิด `rustls-platform-verifier` (JNI) ใช้ **`webpki-roots`**; ตรวจ `aws-lc-sys` bindgen หรือ `ring` | Termux CLI; บังคับตรวจ `llvm-objdump -p` หา `align 2**14` (16 KB) |
| **ระยะที่ 4+ (Roadmap)** | `wasm32-unknown-unknown` | `ubuntu-24.04` + Emscripten | แยก Crate ไร้ Wasmtime runtime; ใช้ JS engine + SQLite Wasm (OPFS) + `fetch` | Browser / PWA; แยก Release lifecycle จาก Native CLI |

---

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด

**เช็กลิสต์ตรวจรับก่อนส่งมอบ (Acceptance Criteria):**
- ซัพพลายเชน CI/CD: Actions ทุกตัวตรึง Full Commit SHA + `persist-credentials: false` + สแกนด้วย `zizmor`, แยก Build ออกจาก Publish, ผ่าน `cyclonedx-cli validate --fail-on-errors`, `cosign verify-blob`, `gh attestation verify` และ `minisign -Vm -H` ก่อนกด Publish จาก Draft
- ระบบแพ็กเกจ `thc pkg`: ทดสอบ Fail-Closed ทั้ง 10 ขั้นตอน, ตรวจ `thc pkg verify` แบบออฟไลน์ผ่าน, ยืนยันการปฏิเสธ Symlink/Hardlink และ Git tag/branch ที่ไม่ใช่ 40-char SHA
- เว็บเอกสารและ IDE Extension: ตรวจ `npm run build` กับชุดคำค้นไทยปนโค้ดใน `_pagefind/`, ยืนยัน `Content-Type: application/wasm` และ `CF-Cache-Status: HIT` บน Preview URL, ทดสอบ Multi-tab OPFS บนเบราว์เซอร์เป้าหมาย, ยืนยันการย้ายจาก `VSCE_PAT` ไป OIDC ก่อน 27 ม.ค. 2027 และลบ `OVSX_REGISTRATION_CODE` หลังใช้งานครั้งแรก
- บิลด์ข้ามแพลตฟอร์ม: ตรวจ `ldd` บน Linux `musl` ว่าเป็น static binary, ทดสอบ `x86_64-linux-android` บน AVD 16 KB emulator (`align 2**14`), และตรวจความคงที่ของ SHA-256 ระหว่างบิลด์สองครั้ง

**ข้อห้ามเด็ดขาด (Guardrails):**
- ห้ามเก็บกุญแจ Minisign ส่วนตัวหรือไฟล์ `.pfx` ไว้ใน GitHub Secrets และห้ามส่งไฟล์ที่ยังไม่ตั้งใจเผยแพร่สาธารณะขึ้นบริการสแกนหลายเอนจินสาธารณะ
- ห้ามปล่อยให้ `thc pkg` รันสคริปต์ระหว่างติดตั้ง/ดึง/ดูข้อมูล (`build-policy != "none"`) หรือรับเช็กซัมจาก API ที่ไม่ได้ลงลายเซ็น
- ห้ามใช้ `'unsafe-eval'`, `@shikijs/langs-precompiled`, ไฟล์ `.svg` ใน `.vsix`, หรือเปิด `COEP: require-corp` ทั่วทั้งเว็บเอกสารโดยไม่จำเป็น และห้ามให้ OPFS ตกไปใช้ In-Memory แบบเงียบๆ เมื่อเปิดแท็บซ้ำหรืออยู่ในโหมดส่วนตัว
- ห้ามใช้ `rustls-platform-verifier` แบบ JNI บน Termux/Android ไร้ JVM, ห้ามใช้ `jemalloc` บน Linux ARM64, และห้ามคาดหวังให้ Cranelift-Only รันบนสถาปัตยกรรม 32 บิตหรือ `wasm32-wasip1`

---

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

- **SignPath, SmartScreen และช่องทางแพ็กเกจ (`DR-V21-01`, `DR-V21-S1-01`):** `[Information Gap]` การคงอยู่ของเซกชัน `.dep-v0` จาก `cargo-auditable` หลังลงนาม Authenticode บน PE ของ Windows; การรองรับ Predicate URI ของ SPDX 3.0.1 บน `actions/attest@v4` (เอกสารทางการยืนยันเฉพาะ SPDX 2.3); ความขัดแย้งช่องทางส่งตรวจ SmartScreen (บล็อก ToDesktop พ.ค. 2026 vs ฟอรัม Microsoft Q&A ปี 2026); ข้อขัดแย้งอายุใบรับรอง CA/B Forum 458 วัน vs 460 วัน; ฟีเจอร์จริง/สถิติดาว-ฟอรก์ของ `thc.exe` ต่อเกณฑ์ No hacking tools ของ SignPath และเกณฑ์ `AND`/`OR` ของ Scoop Main; SLA ทางการของ SignPath/WinGet/Scoop Extras/Open VSX และการตีความ 3 บทบาททีม SignPath สำหรับนักพัฒนาเดี่ยว
- **ระบบแพ็กเกจ `thc pkg` (`DR-V21-02`):** `[Information Gap]` นโยบายเลือก Resolver ระหว่าง MVS กับ PubGrub, เกณฑ์ชื่อแพ็กเกจ (`ascii-strict` vs `nfc-uts39-single-script`), ระยะเวลา Cooldown และความเข้ากันได้ของ `tree-sha256` ข้าม Windows/POSIX ยังเป็นข้อเสนอออกแบบที่ต้องล็อกสเปกก่อนพัฒนาจริง
- **เว็บเอกสารไทย, WASM และ `.vsix` (`DR-V21-03`):** `[Information Gap]` การรองรับ `COEP: credentialless` บน Safari ปลายปี 2026; การใช้ SharedArrayBuffer จริงใน `tc_wasm_bg.wasm` และขนาดบีบอัด Brotli/Zstd จริง; ขนาดดัชนีภาษาไทยของ Pagefind v1.6.0 และรายละเอียดเต็มของ PR #1383 (เข้าถึง Discussion #1404 ไม่ได้); ความแม่นยำของ Shiki JS Engine กับไวยากรณ์อักษรไทยและขนาดบันเดิล Shiki v4.x; ลายเซ็น API `pauseVfs()`/`unpauseVfs()` ใน `@sqlite.org/sqlite-wasm`; เพดานตัดความยาวลิงก์ `#code=` ในแอปแชทไทยและ `deflate-raw` ข้ามเบราว์เซอร์; ขีดจำกัดขนาด `.vsix` ล่าสุดในเอกสารทางการของ VS Code Marketplace
- **บิลด์ข้ามแพลตฟอร์ม (`DR-V21-08`):** `[Information Gap]` พฤติกรรม Reproducible Build ระดับ Linker/Archive ข้าม OS (`SOURCE_DATE_EPOCH`, `ZERO_AR_DATE`, MSVC `/Brepro` vs `ld.lld`); การต้องใช้ entitlement `com.apple.security.cs.allow-jit` สำหรับ Wasmtime 52.0.1 ภายใต้ macOS Hardened Runtime; นโยบาย SELinux/`PROT_EXEC` สำหรับ JIT, Path ของ CA bundle และการคอมไพล์ `aws-lc-sys` บน Termux Android 14–16; ผลคอมไพล์ SQLite 3.55.0 ร่วมกับ `mimalloc` / NDK r28+ / Emscripten / `wasi-sdk`; ความขัดแย้งสถานะ `macos-26-intel` และกำหนดการบังคับ 16 KB ของ Google Play
