# Verified Invariants — IDE Syntax Extension & Static Web Playground (On-Demand)

> ย้ายออกจาก `project-07-thaicode/AGENTS.md` (หมวด 7 และหมวด 8 เดิม) เพื่อให้กติกาชั้น 3 กระชับ โหลดไฟล์นี้เฉพาะเมื่อแก้ไข `editors/thaicode-syntax/`, `web/`, `packaging/`, `src/thaicode/_compat.py`, `src/thaicode/_win_*.py`, `src/thaicode/web_bridge.py`, `scripts/build_web_bundle.py`, หรือ `scripts/serve_web_local.py`

## 1. กฎเหล็กส่วนเสริม TextMate Grammar และสภาพแวดล้อม IDE (`v0.5+` Verified Invariants)

- **แยกเอนจิน Regex ระหว่าง 2 ไฟล์เด็ดขาด:**
  - **`editors/thaicode-syntax/syntaxes/thaicode.tmLanguage.json` (Oniguruma 6.9.8):** ใช้ `Strategy S6` (`(?<![\p{Thai}\p{Mn}A-Za-z0-9_])(?:...)(?![\p{Thai}\p{Mn}A-Za-z0-9_])`), เรียงคำสงวนและฟังก์ชันมาตรฐานแบบ **ยาวไปสั้น (`Longest-First`)**, จับตัวระบุแบบอะตอมมิก (`[ก-ะาเ-ๆA-Za-z_][\p{Thai}\p{Mn}A-Za-z0-9_]*`) เพื่อคงคลัสเตอร์ `Mn` และ `U+0E33`, และ **ห้ามใช้ `\b`**, **ห้ามใช้ Variable-Width Lookbehind**, **ห้ามใช้ `\\uXXXX`** ในแพตเทิร์น Oniguruma (ยกเว้นกฎ `#string-escapes`) เพราะ `vscode-oniguruma` จะล้มเหลวแบบเงียบ (Silent Failure)
  - **`editors/thaicode-syntax/language-configuration.json` (JavaScript `RegExp` ไม่มี `/u`):** **ห้ามใช้ `\p{Thai}` / `\p{Mn}` / `\b`** ใน `wordPattern` หรือ `indentationRules` ให้ใช้ช่วงอักขระ BMP โดยตรง (`\u0E01–\u0E3A`, `\u0E40–\u0E4E`, `\u0E50–\u0E59`) แทน
- **ซิงก์ 100% กับซอร์สโค้ดจริง:** ทุกครั้งที่มีการเพิ่ม/แก้ไขคำสงวนใน `src/thaicode/tokens.py` หรือฟังก์ชันมาตรฐานใน `src/thaicode/builtins.py` ต้องอัปเดต `thaicode.tmLanguage.json` ให้ตรงกัน 100% (ไฮไลต์ Builtin เฉพาะหน้า `(` และไม่หลัง `.`) และยืนยันผ่าน `tests/test_ide_syntax_extension.py`
- **สภาพแวดล้อม IDE บนเครื่องหลัก (`Antigravity 2.0` vs `VS Code`):** เครื่องนี้ติดตั้ง **Antigravity 2.0 (Electron Desktop App)** ไม่ได้มีโฟลเดอร์ส่วนเสริมแบบ VS Code (`.antigravity/extensions` หรือ `.vscode/extensions`) ใต้ `%USERPROFILE%` — ห้ามสร้างโฟลเดอร์ส่วนเสริมจำลองโดยพลการหากตรวจไม่พบจริง ให้รายงานตามจริงและข้ามการคัดลอกอย่างปลอดภัย

## 2. กฎเหล็ก Static Web Playground และความเข้ากันได้ Python 3.14/3.15 (`v0.6+` Verified Invariants)

- **Compatibility Shim (`src/thaicode/_compat.py`) และ POSIX `/workspace` Parity:**
  - ทุกจุดที่สร้างพจนานุกรมอ่านอย่างเดียวหรือ sentinel ต้องเรียกผ่าน `make_frozen_dict` / `is_frozen_dict` / `make_sentinel` เพื่อคง `frozendict` (`PEP 814`) และ `sentinel` (`PEP 661`) ของจริงบน Python 3.15+ และสลับเป็น `MappingProxyType` + `_CompatSentinel` อัตโนมัติบน Python 3.14 (`Pyodide 314.0.8`)
  - ใน `LocalTextFileAdapter` และ `FileSourceLoader` ต้องแปลง backslash (`\`) เป็น slash (`/`) ก่อนสร้าง `Path(...)` เพื่อให้พาธสัมพัทธ์ทำงานตรงกันทั้ง Windows และ Emscripten POSIX `/workspace`
- **ES Module Web Worker, Two-Tier Watchdog & XSS-Safe DOM `<mark>`:**
  - `web/pyodide-worker.js` ต้องโหลด `pyodide/v314.0.8/full/pyodide.mjs` ในโหมด ES Module (`type: "module"`) ห้ามใช้ `importScripts`, ส่งซอร์สโค้ดผ่าน `self.thc_source` -> `from js import thc_source` (ห้ามแทรก Template String) และเก็บ `stdout`/`stderr` ผ่าน `io.StringIO` ใน `thaicode.web_bridge`
  - `web/app.js` ต้องคง Watchdog สองชั้น (`5,000 ms` + Soft Interrupt `400 ms` + Fallback `worker.terminate()` & Auto-Reboot) และห้ามใช้ `.innerHTML` กับข้อมูลผู้ใช้/ผลรัน ให้ใช้ `document.createTextNode` + `<mark>` + `Array.from()` (ตัดตาม Code Point) เสมอ
- **ซิงก์แพ็กเกจเว็บทุกครั้งหลังแก้ `src/thaicode/`:** เมื่อแก้ไขไฟล์ใดใน `src/thaicode/` ต้องรัน `python -B scripts/build_web_bundle.py` เพื่ออัปเดต `web/dist/thaicode.zip` ให้สดใหม่เสมอ (ตรวจรับรองอัตโนมัติใน `tests/test_web_playground.py`)

## 3. กฎเหล็กสคริปต์ PowerShell 5.1, เมทริกซ์ Python 3.14/3.15 และ CI Release (`v1.0.0+` Verified Invariants)

- **สคริปต์ `.ps1` ภาษาไทยแบบ Pure ASCII UTF-8 No-BOM:** สคริปต์ PowerShell ใน `packaging/` หรือ `scripts/` ที่มีข้อความทดสอบภาษาไทยต้องเขียนเป็น Pure ASCII UTF-8 No-BOM โดยถอดรหัสสตริงไทยจาก UTF-8 Base64 ตอนรัน (`[System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String(...))`) และเขียนไฟล์รายงานด้วย `[System.IO.File]::WriteAllText(..., [System.Text.UTF8Encoding]::new($false))` เพื่อให้ทำงานตรงกันทั้ง Windows PowerShell `5.1` และ PowerShell `7` โดยไม่สร้าง BOM
- **ความเข้ากันได้ของชุดทดสอบบน `Python 3.14` vs `3.15`:**
  - ทุกการรัน subprocess ด้วย `-I` บน Windows ต้องส่ง `"-I", "-B", "-X", "utf8"` ควบคู่กันเพื่อไม่ให้ Python `3.14` ตกกลับไปใช้ `CP874`
  - ในเทสต์ที่ตรวจ `ThaiCodeModule.exports` ให้ตรวจผ่าน `thaicode._compat.is_frozen_dict(...)` และครอบ `isinstance(..., frozendict)` ด้วย `if HAS_NATIVE_FROZENDICT:` เสมอ
- **เกราะป้องกัน CI Release (`packaging/ci/release.yml`):**
  - จ็อบที่เรียก `gh release` โดยไม่รัน `actions/checkout` ต้องตั้ง `GH_REPO: ${{ github.repository }}` และระบุ `--repo "${GITHUB_REPOSITORY}"` ในทุกคำสั่ง `gh release`
  - ก่อนรัน `vsce package` ใน CI แบบ non-interactive ต้องคัดลอก `LICENSE` รูต (`cp ../../LICENSE ./LICENSE`) เข้า `editors/thaicode-syntax/` เพื่อให้แพ็กไลเซนส์ลง `.vsix` โดยไม่ค้างถามโต้ตอบ
  - จ็อบเผยแพร่ขึ้น Production (`publish-pypi`, `deploy-cloudflare-pages`, `publish-ide-extension`) ต้องใช้เงื่อนไข `if: "!contains(github.ref_name, '-')"` เพื่อกันทุก SemVer pre-release tag (`-alpha`, `-beta`, `-rc`)
- **นโยบาย ExecutionPolicy บนเครื่องหลัก (`PS 5.1` vs `pwsh 7`):** Windows PowerShell `5.1` มี `LocalMachine = Restricted` (ห้ามใช้ `-ExecutionPolicy Bypass` ข้ามนโยบาย) ส่วน `pwsh 7` มี `RemoteSigned` — ให้รันสคริปต์ E2E `.ps1` ผ่าน `pwsh -NoProfile -File ...` และตรวจไวยากรณ์ PS `5.1` ด้วย `[System.Management.Automation.Language.Parser]::ParseFile(...)` + รัน `thc.exe` ตรงบน PS `5.1`

## 4. กฎเหล็ก Win32 Runtime (`ctypes`), Handle TOCTOU, Job Objects และ Web `COEP: require-corp` (`v1.0.1+` Verified Invariants)

- **Win32 `ctypes` ABI ข้ามแพลตฟอร์มและ Private `WinDLL`:**
  - ห้ามใช้ `ctypes.c_wchar` แทน Win32 `WCHAR` ใน `Structure`/`Union` (บน Linux/macOS `sizeof(wchar_t) == 4` จะทำให้ `KEY_EVENT_RECORD`/`INPUT_RECORD` พังบน `ubuntu-latest` CI) — ให้ใช้ `ctypes.c_uint16` คงที่ 2 ไบต์ทุก OS
  - ห้ามตั้ง `argtypes`/`restype` บน `ctypes.windll.kernel32` ระดับ global — ให้สร้าง private instance ผ่าน `ctypes.WinDLL("kernel32", use_last_error=True)` เสมอ และห้าม import `msvcrt` หรือเรียก `WinDLL` ที่ระดับโมดูล (กันพังบน Linux/Pyodide)
- **Win32 Thai REPL (`_win_console.py`):**
  - `WriteConsoleW` นับความยาวเป็น **UTF-16 `WCHAR` units** (`len(text.encode("utf-16-le")) // 2`) ไม่ใช่ `len(text)` เพื่อไม่ให้อักขระ Astral/Emoji ตัดท้าย VT escape sequence ขาด และต้องวนเขียนจนครบเพื่อรองรับ short write
  - คง `INPUT_RECORD` ที่เหลือจาก batch ไว้ใน `collections.deque` (สำเนาอิสระด้วย `ctypes.memmove`) เพื่อรักษาบรรทัดถัดไปเมื่อวางโค้ดหลายบรรทัด (Multiline Paste), รีเซ็ต `SurrogateAccumulator` เมื่อ `code_unit == 0`, และวาง `SetConsoleMode` ทั้งหมดไว้ใน `try...finally`
- **Handle-Based TOCTOU & OneDrive (`_win_fs.py`):**
  - เปิดด้วย `FILE_FLAG_OPEN_REPARSE_POINT` + ตรวจ `FileAttributeTagInfo`: หากเป็น Microsoft Cloud Files (`(tag & 0xFFFF0FFF) == 0x9000001A`) ต้องตรวจ `GetFinalPathNameByHandleW` ให้อยู่ใน `project_root` **ก่อน**ปิดและ re-open เพื่อ hydrate; หากเป็น leaf reparse point ชนิดอื่นให้ **Fail-Closed ทันที** (ห้าม re-open ตาม symlink เพื่อกัน SMB/NTLMv2 leak)
  - เทียบพาธ NTFS ด้วย `.lower()` (ไม่ใช้ `.casefold()` ที่ยุบ `ß -> ss`), ขอสิทธิ์ขั้นต่ำ `FILE_READ_ATTRIBUTES` แทน `GENERIC_READ` ในโหมดเขียน/ต่อท้าย, และเปิดโหมดเขียนทับด้วย `OPEN_ALWAYS` + ตรวจ Handle ก่อน `SetEndOfFile`
  - **ห้ามใช้ `os.fdopen(fd)` คู่ `except: os.close(fd)` บน Python 3.14/3.15** (เกิด `EBADF` double-close เมื่อ `TextIOWrapper` พัง) — ให้สร้างทีละชั้น `io.FileIO(fd, mode, closefd=True)` → `BufferedReader`/`BufferedWriter` → `TextIOWrapper`
- **Windows Job Objects (`_win_sandbox.py`) & CLI Contract v1.0:**
  - เปิดเฉพาะบน Windows เมื่อมี `--timeout` ด้วย `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_JOB_MEMORY` (ห้ามใช้ `JOB_TIME`), ใช้ `CREATE_SUSPENDED → AssignProcessToJobObject → ResumeThread`, รอแบบ interruptible slice (`<= 200 ms`), และแปลง `KeyboardInterrupt` โหมด `--json` (`THC-CLI-INTERRUPTED` Exit `65`) รวมถึง NTSTATUS นอกชุด 8 Exit Codes (`THC-OS-CRASH` Exit `71`) ให้ตรงสัญญา CLI Contract v1.0 เสมอ
- **Web Playground `COEP: require-corp` & Self-Host WOFF2:**
  - ห้ามใส่ลิงก์ Google Fonts CDN ใน `web/index.html` (ใช้ `@font-face` ชี้ `./fonts/*.woff2` + `web/fonts/OFL.txt`), คง `COEP: require-corp` + `CORP: same-origin` ตรงกันทั้ง `web/_headers`, `scripts/serve_web_local.py` (พร้อม MIME `".woff2": "font/woff2"`), และ `packaging/ci/release.yml`

## 5. กฎเหล็ก Out-of-Sync PyInstaller Build, Lean Bundle และ Differential Fuzzing (`v1.0.2+` Verified Invariants)

- **PyInstaller ต้องคัดลอก `src/` ออกนอกโซนซิงก์เสมอ:** ห้ามรัน PyInstaller ชี้ตรงเข้า `src/thaicode/` ในโฟลเดอร์ซิงก์ (จะทิ้ง `__pycache__`/`.pyc` 28+ รายการ); ให้คัดลอก `src/` ไปยัง `$buildRoot\src` ในพื้นที่บิลด์นอกโซนซิงก์ และส่ง `THAICODE_SRC_DIR="$buildRoot\src"` ก่อนบิลด์ เพื่อให้ `DIRTY_COUNT=0`
- **คุมขนาด `dist/thc` แบบ Lean (`excludes=["tzdata", "sqlite3"]`):**
  - ฟังก์ชันตรวจสอบความสามารถโฮสต์ใน `src/thaicode/web_bridge.py` ต้องใช้ lazy `importlib.import_module("sqlite3")` แทน top-level `import sqlite3` เพื่อไม่ให้ PyInstaller ดึง `hook-sqlite3.py` และ `sqlite3.dll` ติดลงไบนารี CLI (`v1.0.2` คง `20` ไฟล์ / `20.92 MB` แทน `627` ไฟล์)
  - คง `excludes=["tzdata", "sqlite3"]` ใน `packaging/pyinstaller/thc.spec` (`mod_date.py` มี fallback `UTC+7` แบบ `_THAI_FIXED_TZ`)
- **Clean-Env Differential Fuzzing (`scripts/fuzz_thaicode.py` Oracle 5):**
  - ตั้ง `PYTHONPATH` เฉพาะคำสั่ง `-m thaicode` ในเวิร์กสเปซเท่านั้น; สำหรับไบนารีภายนอกอย่าง `thc.exe` ต้อง **ลบ `PYTHONPATH`, `PYTHONUTF8`, `PYTHONIOENCODING`** ออกจาก env ของ subprocess ก่อนรัน เพื่อทดสอบพฤติกรรมจริงของผู้ใช้
  - จัดการ `subprocess.TimeoutExpired` และแปลง lone surrogate ด้วย `_escape_surrogates_in_json()` ทั้งในไฟล์ `.meta.json` และ `stdout` ของ `main()` เพื่อไม่ให้ `--save-failures` ล้มเหลว
- **IDE Unsaved Buffer Bridge (`editors/thaicode-syntax/`):**
  - `thaicode.diagnostics.docsBaseUrl` ต้องอยู่ใน `restrictedConfigurations`, ตรวจ `isTrusted`, และผ่าน `sanitizeDocsBaseUrl()` (`https:` / `http://localhost` / `http://127.0.0.1` เท่านั้น)
  - Clamp `timeoutSec` ในรันไทม์ช่วง `[0.5, 30]` และใช้ `clampedEndLine = endLineIdx - 1` เมื่อช่วงหลายบรรทัดมี `rawEnd === 0`

## 6. กฎเหล็ก `v1.2.0` — `concurrent.interpreters` Hygiene, PS 5.1 Policy & IDE `TestController`

> `EXPIRES: 2027-06-27` | แหล่งที่มา: `Session 95dc3307-0a60-49b8-9ccb-ea77674dd5ac` (`v1.2.0` Audit `R1`–`R7`)

- **`concurrent.interpreters` ไม่สืบทอด `-B` (`src/thaicode/testing/runner.py`):** Subinterpreter ที่เปิดผ่าน `concurrent.interpreters` จะ **ไม่** สืบทอดแฟล็ก `python -B` / `PYTHONDONTWRITEBYTECODE=1` ของโปรเซสแม่โดยอัตโนมัติ — ต้องตั้ง `_sys.dont_write_bytecode = True` ภายในฟังก์ชันเริ่มต้นของ subinterpreter **ก่อน** `import thaicode.*` ทุกครั้ง เพื่อป้องกัน `__pycache__/*.pyc` เกิดขึ้นในโฟลเดอร์ซิงก์ (`DIRTY_COUNT=0`)
- **การรันสคริปต์ `.ps1` บน Windows PowerShell 5.1 (`Restricted`):** เรียกสคริปต์ QA ที่ได้รับอนุญาตผ่าน `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ...` และตรวจชื่อพารามิเตอร์จริงในไฟล์ก่อนส่ง (เช่น `e2e-installer.Tests.ps1` ใช้ `-RunUninstall` แบบ opt-in ไม่ใช่ `-SkipUninstall`)
- **IDE `TestController` TypeScript `strict: true` (`editors/thaicode-syntax/src/test_controller.ts`):**
  - ตัดคอมเมนต์ `//` เฉพาะนอกสตริง (`stripLineCommentOutsideStrings`) เพื่อรักษา URL เช่น `"https://..."` ในชื่อเทสต์
  - Regex จับ `ทดสอบ(...)` ต้องใช้ quote backreference `(["'])...\1` และ lookbehind ป้องกันตัวอักษรไทย/อังกฤษต่อท้ายชื่อฟังก์ชันอื่น รวมถึงเช็ก signature Callback (`resolveThcExecutable`) ให้ตรงตาม `tsconfig.json` `strict: true` เสมอ

## 7. กฎเหล็ก `v2.1.0` — IDE LSP Client, Web `CompressionStream` & CI Release OIDC

> `EXPIRES: 2027-06-29` | แหล่งที่มา: `Session 427fc54d-84af-46f8-a923-876417868ae8` (`v2.1.0` Audit `R1`–`R3`)

- **IDE LSP Client Stability & Lockfile Sync (`editors/thaicode-syntax/`):**
  - ใน `lsp_client.ts` ต้องระบาย `stderr` (`child.stderr.resume()`), ผูก error handler ให้ `stdin` และ `spawn`, รีเซ็ต `rxBuf` เมื่อรีสตาร์ต, และคง Crash-Loop Guard (`5` ครั้ง / `180s`) คู่กับ Full LSP Sync + `workspace/inlayHint/refresh`
  - ทุกครั้งที่ปรับรุ่นหรือ dependency ใน `editors/thaicode-syntax/package.json` ต้องซิงก์ `package-lock.json` ให้ตรง 1:1 เพื่อให้ `npm ci` ใน CI ทำงานแบบ deterministic
- **Web Playground Concurrent `CompressionStream` Byte-Cap & Separate Docs Headers (`web/app.js`, `docs/site/public/_headers`):**
  - การแตก `#code=v1.` ผ่าน `DecompressionStream` ต้องอ่านและเขียนพร้อมกัน (concurrent) ภายใต้เพดานไบต์ (`readStreamWithByteCap` + `MAX_DEEPLINK_BYTES`) เพื่อป้องกันทั้ง stream backpressure deadlock และ deflate bomb
  - แยก `docs/site/public/_headers` ออกจาก `web/_headers` — ห้ามเปิด `COEP: require-corp` ทั่วเว็บเอกสาร Astro Starlight (คง `COEP: require-corp` เฉพาะ `web/` Playground)
- **CI Release OIDC & Template-Injection Prevention (`packaging/ci/release.yml`):**
  - พิน `uses:` ทุกตัวเป็น 40-char commit SHA, ตั้ง `permissions: {}` ระดับบนสุด และ `persist-credentials: false` ทุก `actions/checkout`, ใช้ชื่อไฟล์ไบนารีแยกตาม target ไม่ทับกัน + แยก artifact (`dist-pypi`, `dist-vsix`, `dist-sbom`)
  - ในขั้น PowerShell ของ GitHub Actions ให้ส่งค่า tag/ref ผ่าน `env:` (เช่น `$ver = $env:GITHUB_REF_NAME`) ห้ามแทรก `${{ github.ref_name }}` ลงในสคริปต์โดยตรงเพื่อป้องกัน template injection
