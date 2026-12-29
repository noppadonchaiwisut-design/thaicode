# เอกสารสเปกหน้าเว็บทดลองเขียนและรันภาษาไทยโค้ด (ThaiCode) รุ่น v0.6

*(ThaiCode Static Web Playground Specification — Pyodide 314.0.8 + Dedicated ES Module Web Worker, v0.6.0)*

| หัวข้อ | รายละเอียด |
| :--- | :--- |
| **ชื่อระบบ** | หน้าเว็บทดลองเขียนและรันภาษาไทยโค้ด (`ThaiCode Static Web Playground`) |
| **รุ่นเป้าหมาย** | `v0.6.0` (ต่อยอดจากฐาน `v0.5.0` ที่ผ่าน `211/211` เทสต์บน Windows + `Python 3.15.2`) |
| **ธงนำสูงสุดอ้างอิง** | `06-thaicode-long-term-vision-and-north-star.md` (หมุดหมายแรกสู่ `ThaiCode-Bench`) |
| **รันไทม์ฝั่งเบราว์เซอร์** | `Pyodide 314.0.8` (`Python 3.14.2`, `Emscripten 5.0.3`) บน **ES Module Dedicated Web Worker** (`type: "module"`) |
| **สถาปัตยกรรมฝั่งเว็บ** | `Zero-Build Vanilla HTML/CSS/JS` ในโฟลเดอร์ `web/` แยกสคริปต์ฝั่งผู้พัฒนาไว้ใน `scripts/` (ไม่ใช้ Node.js / npm / Bundler) |
| **เอกสารอ้างอิงหลัก** | `dr-thai-lang-17.md`, `02-thaicode-language-spec-v0.4.md`, `STATE.md`, `AGENTS.md` |
| **ขอบเขตที่ตัดออกใน v0.6.0** | โหมดแท็บหลายไฟล์ (Multi-File Tabs), Overlay Syntax Highlighting ทับ `textarea`, บทเรียนโต้ตอบ/Auto-Grader, ระบบล็อกอิน/ฐานข้อมูลหลังบ้าน |

---

## 1. เส้นแบ่งข้อเท็จจริง ผลการตรวจโค้ดจริง และช่องว่างข้อมูล

### 1.1 ข้อเท็จจริงที่ยืนยันจากซอร์สโค้ดจริงใน `src/thaicode/` (Verified Local Audit — 22 ไฟล์)
1. **ความเข้ากันได้กับ Python 3.14 (`ast.parse(..., feature_version=(3, 14))`):**
   - ซอร์สโค้ดทั้ง 22 ไฟล์ใน `src/thaicode/` (15 ไฟล์แกนหลัก + 7 ไฟล์ใน `stdlib/`) ผ่านการตรวจไวยากรณ์ระดับ Python 3.14 ทั้งหมด (0 `SyntaxError`)
2. **จุดที่เรียกใช้ API เฉพาะ Python 3.15 (ตรวจพบทั้งหมด 3 จุดใน 2 ไฟล์):**
   - `src/thaicode/environment.py` บรรทัด `431–433` (`ThaiCodeModule.__init__`): ใช้ `frozendict` (`PEP 814`)
   - `src/thaicode/module_loader.py` บรรทัด `45`: ใช้ `sentinel("UNINITIALIZED_MODULE")` (`PEP 661`)
   - `src/thaicode/module_loader.py` บรรทัด `424`: ใช้ `frozendict(...)` สำหรับ `public_exports`
   - *ไม่พบการใช้งาน API เฉพาะ Python 3.15 จุดอื่นอีกในทั้ง 22 ไฟล์*
3. **ความเข้ากันได้กับระบบไฟล์เสมือน POSIX (`/workspace` บน Emscripten MEMFS):**
   - `src/thaicode/stdlib/mod_date.py` มี `UTC+7 Fallback` (`timezone(timedelta(hours=7), name="+07")`) อัตโนมัติเมื่อไม่มี `tzdata`
   - `src/thaicode/stdlib/mod_baht.py` และ `mod_json.py` ใช้ Python Standard Library ล้วน (`decimal`, `json`, `math`, `re`)
   - `src/thaicode/stdlib/fs_adapter.py` (`LocalTextFileAdapter`) และ `src/thaicode/module_loader.py` (`FileSourceLoader`) ใช้ `PureWindowsPath` (Pure Python) และ `os.stat` `(st_dev, st_ino)` ซึ่งทำงานข้ามแพลตฟอร์มได้
   - **จุดปรับปรุงเพื่อความสอดคล้อง POSIX ↔ Windows:** แปลง `\` เป็น `/` ตอนสร้างออบเจ็กต์ `Path(...)` ใน `LocalTextFileAdapter.resolve_safe_path()` และ `FileSourceLoader.resolve_path()` เพื่อไม่ให้ POSIX ตีความ `\` เป็นอักขระชื่อไฟล์แทนตัวคั่นโฟลเดอร์ และให้ `web_bridge.py` สร้างโฟลเดอร์ `/workspace` (`mkdir(parents=True, exist_ok=True)`) ก่อนเรียก `resolve(strict=True)`
4. **ข้อกำหนดความเข้ากันได้กับชุดทดสอบเดิม (`211/211`):**
   - คง `__version__ = "0.4.0"` ใน `src/thaicode/__init__.py` (ตามข้อตรวจสอบใน `tests/test_cli_and_golden.py`)
   - คงการใช้ `frozendict` และ `sentinel` ของจริงบน Python 3.15+ (ตามข้อตรวจสอบ `isinstance(mod.exports, frozendict)` ใน `tests/test_modules.py`)

### 1.2 ข้อกำหนดสถาปัตยกรรมจาก `Pyodide 314.0.8` และ `dr-thai-lang-17.md`
- ตั้งแต่ `Pyodide 314.0.0` เปลี่ยนแกนเป็น `ES Module` (`pyodide.asm.mjs`) จึงต้องรันบน **Dedicated ES Module Web Worker** (`new Worker("./pyodide-worker.js", { type: "module" })`) และนำเข้า `loadPyodide` จาก `pyodide.mjs` (ห้ามใช้ `importScripts()`)
- ส่งซอร์สโค้ด `.thc` จาก JS เข้า Python ผ่าน Global Property ของ Worker (`self.thc_source = source` → `from js import thc_source`) แทนการแทรก Template String
- ดักเอาต์พุตผ่าน `io.StringIO` ฝั่ง Python แล้วคืนค่า JSON เชิงโครงสร้างตรงจาก `web_bridge.py` แทนการพึ่งพา `sys.stdout.flush()` ของ Pyodide เพียงอย่างเดียว
- หยุดลูปไม่รู้จบ (`ขณะที่ จริง`) ด้วย **Two-Tier Watchdog** (5 วินาที): ชั้นที่ 1 Soft Interrupt ผ่าน `pyodide.setInterruptBuffer(SharedArrayBuffer)` (รอ 400 ms เมื่อ `self.crossOriginIsolated === true`) + ชั้นที่ 2 Hard Kill `worker.terminate()` และรีบูต Worker อัตโนมัติ
- ชี้ตำแหน่งข้อผิดพลาดภาษาไทยด้วย **DOM `<mark>`** บน `source_line` แทนการนับช่องว่างนำหน้า `^` (แก้ปัญหาสัดส่วนฟอนต์ไทยและอักขระประสม `Mn`) และใช้เฉพาะ `document.createTextNode()` + `<mark>` (ห้ามใช้ `innerHTML` กับข้อความผู้ใช้หรือผลรัน)

### 1.3 ช่องว่างข้อมูลที่ต้องยืนยันบนเบราว์เซอร์จริง (Information Gaps)
- การทำงานร่วมกันของ `COEP: credentialless` / `require-corp` กับ CDN `jsDelivr` (Pyodide 314.0.8) และ Google Fonts บน Chrome / Edge / Firefox (ทั้งโหมดปกติและ Private Mode)
- ความแม่นยำของเคอร์เซอร์ (Caret) และการจัดวางสระ-วรรณยุกต์ไทยภายใน Native `<textarea>` บน Windows และ Android

---

## 2. โครงสร้างไฟล์และขอบเขตการเปลี่ยนแปลง (File Layout)

```text
project-07-thaicode/
├── 02-thaicode-web-playground-spec-v0.6.md   # [ใหม่] เอกสารสเปกฉบับเต็มรุ่น v0.6.0
├── src/thaicode/
│   ├── _compat.py                            # [ใหม่] Compatibility Shim (Python 3.15+ native vs Python 3.14 fallback)
│   ├── web_bridge.py                         # [ใหม่] ตัวหุ้มรันโค้ดสำหรับเว็บ + JSON เชิงโครงสร้าง + จัดการ /workspace
│   ├── environment.py                        # [แก้เฉพาะจุด] ใช้ is_frozen_dict / make_frozen_dict จาก _compat.py
│   ├── module_loader.py                      # [แก้เฉพาะจุด] ใช้ make_frozen_dict / make_sentinel + POSIX path parity
│   ├── stdlib/fs_adapter.py                  # [แก้เฉพาะจุด] แปลง \ -> / ใน Path(...) เพื่อ POSIX /workspace parity
│   └── __init__.py                           # [แก้เฉพาะจุด] คง API เดิม 100% + ส่งออกฟังก์ชันจาก web_bridge
├── scripts/
│   ├── build_web_bundle.py                   # [ใหม่] สร้าง web/dist/thaicode.zip แบบ Deterministic + ตรวจ testzip()
│   └── serve_web_local.py                    # [ใหม่] HTTP Server ท้องถิ่นแนบ COOP/COEP + MIME type ครบ
├── web/
│   ├── index.html                            # [ใหม่] หน้าเว็บ Static 1 หน้า (Editor + Output + Error DOM + /workspace)
│   ├── styles.css                            # [ใหม่] Responsive Layout + ฟอนต์ไทยมีหัว + สไตล์ <mark>
│   ├── app.js                                # [ใหม่] Main UI Thread + Two-Tier Watchdog (5s) + DOM Renderer ปลอด XSS
│   ├── pyodide-worker.js                     # [ใหม่] ES Module Worker (Singleton Pyodide 314.0.8 + /workspace)
│   ├── examples.js                           # [ใหม่] ตัวอย่าง 5+1 รายการ (5 งานจริง v0.4.0 + 1 ลูปไม่รู้จบ)
│   ├── _headers                              # [ใหม่] เฮดเดอร์ COOP/COEP สำหรับ Static Host
│   └── dist/
│       └── thaicode.zip                      # [สร้างโดยสคริปต์] แพ็กเกจ Pure Python จาก src/thaicode/
└── tests/
    └── test_web_playground.py                # [ใหม่] ชุดเทสต์ unittest (Zero-Dependency) สำหรับ v0.6.0
```

---

## 3. สัญญาของ Compatibility Shim (`src/thaicode/_compat.py`)

| สัญลักษณ์ที่ส่งออก | พฤติกรรมบน Python 3.15+ (Windows Host) | พฤติกรรมบน Python 3.14 (Pyodide 314.0.8) |
| :--- | :--- | :--- |
| `HAS_NATIVE_FROZENDICT` | `True` | `False` |
| `HAS_NATIVE_SENTINEL` | `True` | `False` |
| `make_frozen_dict(mapping=())` | คืน `frozendict(mapping)` ของจริง (`PEP 814`) | คืน `types.MappingProxyType(dict(mapping))` (Read-Only + Defensive Copy) |
| `is_frozen_dict(obj)` | `isinstance(obj, frozendict)` | `isinstance(obj, MappingProxyType)` |
| `make_sentinel(name)` | คืน `sentinel(name)` ของจริง (`PEP 661`) | คืนออบเจ็กต์ `_CompatSentinel(name)` ที่เทียบด้วยเอกลักษณ์ (`is`), hash ได้, `__repr__` ชัดเจน |

- รองรับพารามิเตอร์ทดสอบภายใน `_force_fallback: bool = False` เพื่อให้ชุดทดสอบบน Python 3.15 สามารถยืนยันเส้นทาง Fallback ของ Python 3.14 ได้ครบทุกกรณีโดยไม่เปลี่ยนแปลงพฤติกรรมปกติ

---

## 4. สัญญาของตัวหุ้มฝั่งเว็บ (`src/thaicode/web_bridge.py`)

### 4.1 ฟังก์ชันสาธารณะ
- `run_web_source_dict(source, *, filename="<playground>.thc", workspace_dir="/workspace", tab_width=4, max_call_depth=...) -> dict[str, Any]`
- `run_web_source(...) -> str` — คืน JSON UTF-8 (`ensure_ascii=False`) จาก `run_web_source_dict`
- `list_workspace_files(workspace_dir="/workspace", *, max_preview_chars=4096) -> list[dict[str, Any]]` และ `list_workspace_files_json(...) -> str`
- `read_workspace_file(rel_path, *, workspace_dir="/workspace") -> dict[str, Any]` และ `read_workspace_file_json(...) -> str`
- `clear_workspace(workspace_dir="/workspace") -> dict[str, Any]` และ `clear_workspace_json(...) -> str`

### 4.2 คุณสมบัติการรันแบบ Clean State ต่อรอบ
1. สร้างโฟลเดอร์ `workspace_dir` อัตโนมัติหากยังไม่มี (`mkdir(parents=True, exist_ok=True)`)
2. สร้าง `io.StringIO()` ใหม่สำหรับ `stdout` และ `stderr` ทุกครั้ง
3. สร้าง `ModuleRegistry` + `build_stdlib_modules(workspace_dir)` + `Evaluator(is_repl=False)` ใหม่ทุกครั้ง (ไม่เก็บตัวแปรหรือแคชโมดูลค้างข้ามการกดรัน แต่คงไฟล์ที่ผู้ใช้เขียนไว้ใน `/workspace` จนกว่าผู้ใช้กดล้าง)
4. รันครบ 5 ด่าน: `parse_source` (Stage 1–2) → `resolve_collecting` (Stage 3, เก็บข้อผิดพลาดได้หลายข้อในรอบเดียว) → `evaluator.evaluate` (Stage 4–5)
5. Exception Firewall:
   - `LangError` (LEX / PARSE / RESOLVE / RUNTIME / IMPORT / STDLIB) → บันทึกข้อความลง `stderr`, แปลงเป็นรายการใน `diagnostics[]`, คืน `exit_code` (`65` หรือ `70`)
   - `KeyboardInterrupt` → ตั้ง `interrupted = True`, `exit_code = 70`, เขียนข้อความภาษาไทยลง `stderr`
   - `Exception` อื่นที่ไม่คาดคิด → คืน `exit_code = 101` พร้อมรายการ `INTERNAL 101` (ห้ามปล่อย Python Traceback ดิบออกสู่ผู้ใช้)

### 4.3 โครงสร้าง JSON ผลลัพธ์ (`run_web_source`)
```json
{
  "ok": false,
  "exit_code": 65,
  "stdout": "",
  "stderr": "ข้อผิดพลาด [LEX E102] ...",
  "interrupted": false,
  "duration_ms": 1.42,
  "diagnostics": [
    {
      "code": "E102",
      "phase": "LEX",
      "filename": "<playground>.thc",
      "message": "พบเครื่องหมายประกอบอักษรไทย ...",
      "hint": "ตรวจสอบพยัญชนะฐานและลำดับสระ-วรรณยุกต์ (WTT 2.0)",
      "line": 1,
      "col": 5,
      "end_col": 8,
      "display_col": 5,
      "display_end_col": 7,
      "source_line": "ให้ กุ่ = 1",
      "highlight_start": 4,
      "highlight_end": 7,
      "formatted": "ข้อผิดพลาด [LEX E102] ...",
      "secondary": null
    }
  ],
  "workspace_files": [
    {
      "path": "รายงาน.txt",
      "size": 42,
      "preview": "...",
      "truncated": false,
      "is_utf8": true
    }
  ]
}
```
- **หมายเหตุพิกัด `highlight_start` / `highlight_end`:** เป็นดัชนี 0-based แบบครึ่งเปิด `[start, end)` ตามหน่วย Code Point บน `source_line` (ตัดอักขระ Bidi spoofing พร้อมปรับชดเชยดัชนีอัตโนมัติ และแทน `\u2028`/`\u2029` ด้วยช่องว่าง 1 ตัว) ฝั่ง JavaScript ต้องตัดด้วย `Array.from(sourceLine).slice(...)` เพื่อความแม่นยำ 100% กับทั้งภาษาไทยและอักขระนอก BMP

---

## 5. สคริปต์ฝั่งผู้พัฒนา (`scripts/`)

1. **`scripts/build_web_bundle.py`:**
   - บีบอัดเฉพาะ `src/thaicode/**/*.py` ลง `web/dist/thaicode.zip` โดยคงพาธภายใน ZIP เป็น `thaicode/...`
   - ตัด `__pycache__/`, `*.pyc`, `*.pyo`, และไฟล์นอก `src/thaicode/` ออกทั้งหมด
   - สร้างแบบกำหนดแน่นอน (Deterministic ZIP): เรียงรายชื่อไฟล์ตามลำดับตัวอักษร POSIX, กำหนด Timestamp คงที่ `(2026, 1, 1, 0, 0, 0)`, สิทธิ์ไฟล์คงที่ `0o644`, และตรวจรับรองด้วย `ZipFile.testzip() is None`
   - ใช้ `ZIP_DEFLATED` (`compresslevel=9`) เพื่อขนาดดาวน์โหลดที่เล็กที่สุด
2. **`scripts/serve_web_local.py`:**
   - ใช้ `http.server.ThreadingHTTPServer` + `SimpleHTTPRequestHandler` (Zero-Dependency) ให้บริการโฟลเดอร์ `web/` ที่พอร์ตเริ่มต้น `8765` (`127.0.0.1`)
   - แนบเฮดเดอร์ความปลอดภัยทุกคำตอบ:
     - `Cross-Origin-Opener-Policy: same-origin`
     - `Cross-Origin-Embedder-Policy: credentialless` (ปรับได้ด้วยแฟล็ก `--coep credentialless|require-corp|none`)
     - `Cache-Control: no-store` สำหรับการพัฒนาท้องถิ่น
   - ตั้งค่า MIME Type ครบถ้วน: `.html`, `.css`, `.js`, `.mjs` (`application/javascript; charset=utf-8`), `.json`, `.wasm` (`application/wasm`), `.zip` (`application/zip`)

---

## 6. หน้าเว็บ Static Web Playground (`web/`)

1. **Pyodide 314.0.8 ES Module Web Worker (`web/pyodide-worker.js`):**
   - นำเข้า `loadPyodide` จาก `https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs` (ไม่ใช้ `importScripts`)
   - คงอินสแตนซ์ Pyodide แบบ Singleton ภายใน Worker, โหลด `./dist/thaicode.zip` ด้วย `fetch()`, เขียนเข้า `/home/pyodide/thaicode.zip`, แตกไฟล์ลง `/home/pyodide`, สร้าง `/workspace`, และ `import thaicode`
   - ผูก `pyodide.setInterruptBuffer(interruptView)` เมื่อได้รับ `SharedArrayBuffer`
   - รับคำสั่ง: `init`, `run`, `list_files`, `read_file`, `clear_workspace`
2. **Main UI Thread & Two-Tier Watchdog (`web/app.js`):**
   - Watchdog เริ่มนับ **5,000 ms** ทุกครั้งที่กดรัน (และผู้ใช้กดปุ่ม "หยุด" เองได้ตลอดเวลา):
     - **ชั้นที่ 1 (Soft Interrupt):** หาก `self.crossOriginIsolated === true` และมี `SharedArrayBuffer` ให้เขียน `Atomics.store(interruptView, 0, 2)` แล้วรอผลตอบกลับสูงสุด **400 ms**
     - **ชั้นที่ 2 (Hard Kill & Auto-Reboot):** หากเกิน 400 ms แล้วยังไม่ตอบ หรือ `self.crossOriginIsolated === false` ให้เรียก `worker.terminate()` ทันที แจ้งสถานะภาษาไทย และรีบูต Worker ใหม่ให้อัตโนมัติ
   - **DOM `<mark>` Highlighting ปลอด XSS:** ใช้ `document.createElement` + `document.createTextNode` ล้วนในการสร้างการ์ดข้อผิดพลาด (ไม่ใช้ `innerHTML` กับข้อความจากผู้ใช้/ตัวแปลภาษา) พร้อมปุ่มคลิกกระโดดไปยังบรรทัดที่ผิดใน `<textarea>`
   - **Editor:** Native `<textarea>` + คอลัมน์เลขบรรทัดซิงก์การเลื่อน (Scroll Sync), รองรับ `Tab` 4 ช่องว่าง, ปุ่มลัด `Ctrl+Enter` / `Cmd+Enter` เพื่อรัน, คู่ฟอนต์ไทยมีหัว (`'Noto Sans Mono', 'Noto Sans Thai Looped', 'Sarabun', monospace`)
   - **แผง `/workspace`:** แสดงรายการไฟล์ ขนาดไฟล์ ดูเนื้อหาไฟล์ และปุ่มล้างพื้นที่ไฟล์เสมือน
3. **ชุดตัวอย่าง 5+1 รายการ (`web/examples.js`):**
   1. สวัสดีไทยโค้ดและตัวแปรภาษาไทย (พื้นฐาน + ฟังก์ชัน + ลูป)
   2. พจนานุกรมภาษาไทยและการคำนวณตะกร้าสินค้า
   3. คำนวณเงินบาทแม่นยำและภาษี VAT 7% (`มาตรฐาน/เงินบาท`)
   4. วันที่ พ.ศ. และเวลาไทย UTC+7 (`มาตรฐาน/วันที่`)
   5. บันทึกและอ่านไฟล์ JSON ใน `/workspace` (`มาตรฐาน/ไฟล์` + `มาตรฐาน/JSON`)
   6. *(เคสทดสอบ Watchdog)* ลูปไม่รู้จบ (`ขณะที่ จริง`) พร้อมคำอธิบายชัดเจนว่ามีไว้ทดสอบระบบหยุดอัตโนมัติ 5 วินาที
4. **`web/_headers`:** กำหนด `Cross-Origin-Opener-Policy: same-origin` และ `Cross-Origin-Embedder-Policy: credentialless` สำหรับโฮสต์ Static (Cloudflare Pages / Netlify)

---

## 7. เมทริกซ์การตรวจรับรอง (Verification Matrix)

### 7.1 การทดสอบอัตโนมัติ (`tests/test_web_playground.py` — Zero-Dependency `unittest`)
1. ทดสอบ `_compat.py` ทั้งโหมด Native Python 3.15+ (`frozendict`, `sentinel`) และโหมด Fallback Python 3.14 (`MappingProxyType`, `_CompatSentinel`, immutability, identity, defensive copy)
2. ทดสอบ `web_bridge.py`: รันสำเร็จ (`exit_code=0`, Clean State ไม่รั่วตัวแปรข้ามรอบ), ข้อผิดพลาดทุกด่าน (`LEX E102`, `PARSE E202` พร้อม `secondary`, `RESOLVE E251–E255` หลายข้อพร้อมกัน, `RUNTIME E301/E303`, `IMPORT E401/E402`, `STDLIB E501–E506`), พิกัด `highlight_start`/`highlight_end` กับอักขระไทยและ Bidi, `KeyboardInterrupt` (`interrupted=True`, `exit_code=70`), Exception Firewall (`exit_code=101`), และการสร้าง/ดู/อ่าน/ล้างไฟล์ในพื้นที่จำลอง `/workspace`
3. ทดสอบ `scripts/build_web_bundle.py`: สร้าง `thaicode.zip` แบบ Deterministic, `testzip() is None`, ไม่มี `__pycache__`/`.pyc`/`tests/`, และสามารถ `import` / รันจาก ZIP ได้จริง
4. ทดสอบรันตัวอย่างที่ 1–5 จาก `web/examples.js` ผ่าน `web_bridge.run_web_source` จริงทุกข้อ (`exit_code == 0`, มี `stdout` ถูกต้อง) และตรวจว่าตัวอย่างที่ 6 มีลูป `ขณะที่ จริง`
5. ตรวจความสมบูรณ์เชิงโครงสร้างของไฟล์ใน `web/` (UTF-8 ไร้ BOM, ใช้ ES Module `pyodide.mjs` รุ่น `314.0.8`, ไม่ใช้ `importScripts`, ไม่ใช้ `innerHTML` กับข้อความผู้ใช้, มี `_headers` ครบ COOP/COEP)

### 7.2 เช็กลิสต์ทดสอบด้วยสายตาบนเบราว์เซอร์จริง (หลังเปิดด้วย `python scripts/serve_web_local.py`)
1. เปิด `http://127.0.0.1:8765/` ตรวจสถานะ `Cross-Origin Isolated: พร้อม (Soft Interrupt)`
2. เลือกและรันตัวอย่างที่ 1–5 ยืนยันเอาต์พุตภาษาไทยและไฟล์ที่เกิดขึ้นในแผง `/workspace` (โดยเฉพาะตัวอย่างที่ 5)
3. ทดสอบแก้โค้ดให้ผิด (เช่น `ให้ กุ่ = 1` หรือลืม `จบ`) ตรวจว่า DOM `<mark>` ไฮไลต์ตรงตัวอักษรไทย
4. เลือกตัวอย่างที่ 6 (`ขณะที่ จริง`) กดรัน ตรวจว่าหน้าเว็บไม่ค้าง และ Watchdog หยุดการทำงานให้อัตโนมัติภายใน ~5 วินาที (หรือกดปุ่ม "หยุด" เองได้ทันที) แล้วรันตัวอย่างที่ 1 ต่อได้โดยไม่รีเฟรชหน้าเว็บ
5. ทดสอบเปิดโหมด Responsive มือถือ (Android) ตรวจการเรียงเลย์เอาต์และปุ่มควบคุม
