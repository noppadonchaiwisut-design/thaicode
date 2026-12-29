# Playbook 02: ตัวติดตั้ง Windows/ลด AV, เว็บเอกสารภาษาไทย, ระบบปล่อยรุ่น และส่วนเสริม IDE (`v1.0.0+`)

> **แหล่งสกัด:** `research/v1.0.0/DR-THC-V1-03`, `DR-THC-V1-04`, `DR-THC-V1-05`, `DR-THC-V1-07` (เทียบโค้ดจริงฐาน `v0.9.0`, อัปเดต `2026-12-25`)
> **การใช้งาน:** โหลดเฉพาะเมื่อลงมือทำ `v1.0.0` ด่าน `W4`–`W5` หรือ `v1.0.1`–`v1.0.2` (ไม่ต้องเปิดไฟล์วิจัยดิบซ้ำ)

---

## 1. ลด AV False Positive และ Clean-VM E2E QA (`V1-03`)

- **กติกาหลักงบ 0 บาท:** **ห้ามใช้ Self-Signed Certificate** (Windows ไม่เชื่อถือและ SmartScreen บล็อกหนักขึ้น) ให้ใช้ 3 มาตรการร่วมกัน:
  1. **ลด Heuristic False Positive:** คง PyInstaller `--onedir --console --noupx --python-option "X utf8=1"` + ฝัง `VSVersionInfo` (`1.0.0.0`), คอมไพล์ Custom Bootloader จากซอร์สด้วย MSVC Build Tools เมื่อพร้อม (`PYINSTALLER_COMPILE_BOOTLOADER=1 pip install --no-binary=PyInstaller PyInstaller`), ตรึง Inno Setup `AppId` เดิมจาก `v0.9.0` + `VersionInfoVersion=1.0.0.0` + `ArchitecturesAllowed=x64compatible` + `HKA\Software\Classes` (ไม่ใช้ `HKCR`), และคุมขนาดตัวติดตั้ง `< 50 MB` (`v0.9.0` อยู่ที่ `8.94 MB`) เพื่อยื่นทบทวน Microsoft Security Intelligence (`wdsi/filesubmission`) ได้หากเกิด False Positive
  2. **Integrity & Provenance ฟรี:** `SHA256SUMS.txt` คู่กับ **GitHub Artifact Attestations** (`actions/attest`, SLSA v1.0 L2 ตรวจด้วย `gh attestation verify`)
  3. **Clean-VM E2E QA (`packaging/qa/`):** สคริปต์ **PowerShell Pester (`e2e-installer.Tests.ps1`)** + เทมเพลต **Windows Sandbox (`sandbox.wsb`)** (`sandbox_in` RO / `sandbox_out` RW / `<Networking>Disable</Networking>`) ตรวจ 6 เคส `E2E-01..06` (Per-User ไร้ UAC, PATH+CLI, `.thc` assoc, อัปเกรดทับ `v0.9.0 → v1.0.0` PATH ไม่ซ้ำ, ถอนติดตั้งสะอาดไร้ wildcard `{app}`, สแกน Windows Defender) *(หมายเหตุ: Windows Sandbox ใช้ได้เฉพาะ Windows Pro/Enterprise; หากเครื่องหลักเป็น Home ให้รัน Pester บน VM หรือ CI `windows-latest`)*
- **ระยะถัดไป:** `v1.0.1` ยื่นทบทวน AV หากพบแจ้งเตือนจริง; `v1.1+/v2.0` สมัคร OSS Code Signing ฟรี (เช่น SignPath Foundation)

---

## 2. เว็บเอกสารภาษาไทยและการค้นหาบน Static Web (`V1-04`)

- **Stack งบ 0 บาท:**
  - **Astro Starlight** จัดเนื้อหา 4 หมวดตาม **Diátaxis** (`Tutorials`, `How-to Guides`, `Reference` รวมหน้าอ้างอิง `E101–E507`, `Explanation`)
  - **Pagefind Extended Build (ICU4X)** ตัดคำไทยช่วง Build (ค้นคำไทยได้แม่นยำโดยไม่ต้องมี Backend Server)
  - **Shiki (Oniguruma WASM ช่วง Build)** โหลด `editors/thaicode-syntax/syntaxes/thaicode.tmLanguage.json` เป็น SSoT ส่ง HTML Zero-JS
  - **Cloudflare Pages Free** โฮสต์ `/` (Docs) คู่ `/playground/` (Web Playground) รองรับ `_headers` ตรงๆ (ไฟล์ ≤ 25 MiB)
- **สิ่งที่ต้องปรับใน `web/` (`v1.0.0 W4`):**
  - อัปเดต `web/index.html` จาก `v0.6.0` เป็น `v1.0.0`
  - เพิ่มตัวอ่าน URL fragment **`#code=...`** ใน `web/app.js` (UTF-8 Base64URL ปลอด XSS ไร้ `innerHTML`) ให้กดปุ่ม "ลองรันใน Playground" จากเอกสารได้ทันที
  - **ข้อควรระวัง `COEP`:** `web/index.html` ยังโหลด Google Fonts CDN จึงต้องคง `COEP: credentialless` ไว้ใน `v1.0.0` — เมื่อทำ **Self-host WOFF2 ฟอนต์ไทยมีหัว (`IBM Plex Sans Thai` / `Sarabun` / `Noto Sans Thai Looped`)** ใน `v1.0.1` แล้วจึงอัปเกรดเป็น `COEP: require-corp` เต็มรูปแบบ
- **สุขอนามัยโซนซิงก์:** เก็บเฉพาะซอร์สใน `docs/site/` — **ห้ามติดตั้ง `node_modules/` ในโฟลเดอร์ซิงก์คลาวด์** (รัน `npm ci`/`astro build` ใน **พื้นที่บิลด์นอกโซนซิงก์ (`Non-Sync Build Zone`)** หรือ CI เท่านั้น)

---

## 3. ระบบอัตโนมัติปล่อยรุ่นและการแจกจ่ายแพ็กเกจ (`V1-05`)

- **Out-of-Sync Git Staging Mirror:** รักษากฎ `No-Git-In-Sync-Folder` โดยสร้าง Git Repo สาธารณะใน **พื้นที่ Git Mirror นอกโซนซิงก์ (`Non-Sync Git Staging`)** แล้วซิงก์เฉพาะชุดงานที่คัดกรองแล้ว (ตัด `research/`, `archive/`, ความลับ, `__pycache__`, `node_modules/`)
- **`pyproject.toml` (`v1.0.0 W5`):** ปรับ `version = "1.0.0"`, เพิ่ม metadata ตาม PEP 639 (`license`, `readme`, `urls`, `classifiers`), และปรับ `requires-python = ">=3.14"` (ตามที่อนุมัติ ให้สอดคล้อง `_compat.py` และ CI Matrix `3.14`/`3.15`)
- **เทมเพลต CI (`packaging/ci/release.yml`):**
  - `push: tags: ['v*']` → `validate-and-test` (Matrix `{ubuntu, windows} × Py {3.14, 3.15}`) → บิลด์ขนาน 3 สาย (Python `.whl`/`.tar.gz`, Windows `thc-win-x64-portable.zip` + `thc-setup-win-x64.exe`, Web `thaicode.zip` + Docs) → `SHA256SUMS.txt` + `actions/attest` → **Draft → Upload → Publish** (รองรับ Immutable Releases)
  - บังคับ **40-char Full-Length Commit SHA Pinning** ทุก Action, `permissions: {}` ระดับไฟล์, แยก Environments (`testpypi`, `pypi`, `cloudflare-prod`, `winget-submit`), ห้ามใช้ `pull_request_target`
  - **OIDC Trusted Publishing:** เผยแพร่ PyPI/TestPyPI ผ่าน `pypa/gh-action-pypi-publish v1.11.0+` (แนบ PEP 740 อัตโนมัติ, ห้ามรันใน Reusable Workflow)
- **ช่องทางและจังหวะการปล่อย:**
  - **Release-Ready Local First (`v1.0.0`):** เตรียมและตรวจทุกชิ้นบนเครื่อง + Staging ให้ครบ 100% ก่อน
  - **เมื่อกดปล่อยสาธารณะ (`v1.0.0`):** ซ้อม `v1.0.0-rc.1` (`TestPyPI` + Cloudflare Preview, งดส่ง WinGet) → ปล่อยจริงบน **GitHub Releases + PyPI + Cloudflare Pages** (หากพบปัญหาหลังปล่อยให้ใช้ Forward-Fix `v1.0.1` + PyPI Yank ห้ามลบ Tag)
  - **`v1.0.1`:** ส่ง PR **WinGet (`microsoft/winget-pkgs`)** ผ่าน `wingetcreate` จากเครื่องผู้ดูแล (Multi-file YAML, `Scope: user`, ตัด `InstallerLocale`, ไม่เก็บ Classic PAT ใน CI) + เปิด **Personal Scoop Bucket** ชี้ **`thc-win-x64-portable.zip`** (เลี่ยง `innounp` พังกับ Inno 6.x)

---

## 4. ส่วนเสริม IDE และเส้นหยักแจ้งเตือนภาษาไทย (`V1-07`)

- **สถาปัตยกรรม `v1.0.0` (`editors/thaicode-syntax/`):** อัปเกรดเป็น **Lightweight TypeScript CLI-to-IDE Diagnostics Bridge** บันเดิลด้วย `esbuild` (`dist/extension.js`, CJS, Node, `external: ['vscode']`, ตัด `node_modules/` ด้วย `.vscodeignore`; รัน `npm`/`esbuild`/`vsce` ใน Build Dir นอกโซนซิงก์เท่านั้น)
- **พฤติกรรมและ Security:**
  - เรียก `thc check --json --timeout ...` บน `onDidOpen`/`onDidSave` ด้วย `child_process.spawn(..., { shell: false, signal })` + `AbortController` + Debounce `300–500 ms`
  - ประกาศ `capabilities.untrustedWorkspaces: "limited"` + `restrictedConfigurations: ["thaicode.executablePath"]` (คง Syntax Highlighting ใน Restricted Mode)
  - **Graceful Degradation:** ค้นหา `thaicode.executablePath` → `PATH` → `%LOCALAPPDATA%\Programs\ThcLang\bin\thc.exe` (หากไม่พบยังไฮไลต์สีได้ไม่แครช)
- **ความแม่นยำพิกัด UTF-16 ภาษาไทย:**
  - VS Code นับ **0-based UTF-16 code units** → แปลงจาก `span.col` / `span.end_col` (1-based inclusive/exclusive Unicode scalar) ด้วย `codePointColToUtf16Offset()` (**ห้ามใช้ `display_col` ตรงๆ**) และขยายช่วงความกว้าง 0 บนอักขระ `Mn` ให้คลุมคลัสเตอร์
  - ผูก `diagnostic.code = { value, target }` ชี้ไปหน้าเอกสารอ้างอิง `E101–E507` (ต้องสร้างหน้า `E101–E507` ใน Docs ให้เสร็จก่อนล็อก URL)
- **Dual Publishing & เดดไลน์ 27 ม.ค. 2027:**
  - Microsoft ปลดระวาง Azure DevOps Global PATs วันที่ **`2027-01-27`** → ใช้ **OIDC Trusted Publishing** ทั้ง **VS Code Marketplace** (`@vscode/vsce >= 4.0.0`, **Node.js 22+**) และ **Open VSX Registry** (เช็กชื่อ `publisher` ว่างทั้ง 2 ตลาด + ขอ Open VSX Namespace Owner) พร้อมแนบ `.vsix` ใน GitHub Release สำหรับ Offline Side-Load
- **หมายเหตุเครื่องหลัก:** Antigravity 2.0 (Electron) ไม่มีโฟลเดอร์ `.vscode/extensions` — ห้ามสร้างจำลองเอง; รันทดสอบ `@vscode/test-cli` และตรวจเส้นหยักบน VS Code จริงหรือ CI `windows-latest`
- **ต่อยอดใน `v1.0.2` / `v2.0`:** `v1.0.2` เพิ่ม Thai Snippets + Unsaved Buffer (`thc check --json -`) + `secondary_span` (`DiagnosticRelatedInformation`); `v2.0` ย้ายสู่ Full LSP 3.17 คู่แกน Rust
