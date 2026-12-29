# ThaiCode Packaging, Installer QA & Release Templates (`packaging/`)

โฟลเดอร์นี้บรรจุเฉพาะ **เทมเพลตต้นฉบับ** สำหรับสร้างแพ็กเกจและปล่อยรุ่น **ไทยโค้ด (`ThaiCode v1.0.2`)** โดย **ไม่เก็บไบนารี (`.exe`/`.zip`/`.vsix`), `node_modules/`, `.venv/`, หรือไฟล์ความลับใดๆ ในโซนซิงก์คลาวด์**

## โครงสร้างไฟล์

| พาธ | บทบาท |
| :--- | :--- |
| `packaging/pyinstaller/entry_thc.py` | จุดเริ่มต้นแบบ Standalone สำหรับ `thc.exe` |
| `packaging/pyinstaller/version_info.txt` | ข้อมูล `VSVersionInfo` (`1.0.2.0`, UTF-8) เพื่อลด AV False Positive |
| `packaging/pyinstaller/thc.spec` | สเปก PyInstaller `--onedir --console --noupx --python-option "X utf8=1"` |
| `packaging/inno/thc-setup.iss` | ตัวติดตั้ง Windows Per-User (Inno Setup 6, คง `AppId` เดิมของ `v0.9.0`, `PrivilegesRequired=lowest`, `x64compatible`, `HKA\Software\Classes`) |
| `packaging/qa/e2e-installer.Tests.ps1` | ชุดทดสอบ Clean-VM E2E (`E2E-01..06`: Install, PATH+CLI, `.thc` assoc, Upgrade idempotency, Clean Uninstall, Windows Defender Scan) |
| `packaging/qa/sandbox.wsb` | เทมเพลต Windows Sandbox (`<Networking>Disable</Networking>`, `sandbox_in` RO / `sandbox_out` RW) |
| `packaging/ci/release.yml` | เทมเพลต GitHub Actions Release Pipeline (40-char SHA Pinning, Immutable Releases Draft→Publish, OIDC Trusted Publishing สำหรับ PyPI/PEP 740, VS Marketplace `vsce >= 4.0`, Cloudflare Pages, และ `actions/attest-build-provenance`; แนวทางเผยแพร่ Open VSX ระบุใน `editors/thaicode-syntax/README.md`) |

## กติกาการบิลด์บนเครื่อง (Out-of-Sync Build Zone)

1. สร้างโฟลเดอร์ทำงานใน **พื้นที่บิลด์นอกโซนซิงก์ (`Non-Sync Build Zone`)** เสมอ (ห้ามรัน PyInstaller, Inno Setup, `npm`, หรือสร้าง `.git`/`.venv` ในโฟลเดอร์ซิงก์คลาวด์)
2. รัน PyInstaller ด้วย `Python 3.14` พร้อมตั้ง `--distpath` และ `--workpath` ไปยังพื้นที่บิลด์นอกโซนซิงก์ (หรือตั้งตัวแปรสภาพแวดล้อม `THAICODE_SRC_DIR` ชี้ไปยัง `src/`)
3. คอมไพล์ตัวติดตั้งด้วย `ISCC.exe /DSourceDistDir=<dist\thc> /DOutputDistDir=<dist\installer> packaging\inno\thc-setup.iss`
4. ตรวจขนาด `thc-setup-win-x64.exe` (`< 50 MB`), สร้าง `SHA256SUMS.txt`, รัน `scripts/run_conformance.py --thc-cmd <thc.exe>`, รัน `packaging/qa/e2e-installer.Tests.ps1`, และสแกน Windows Defender (`MpCmdRun.exe`) ก่อนส่งขึ้นพื้นที่เผยแพร่
