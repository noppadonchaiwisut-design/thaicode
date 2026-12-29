# บันทึกผล PoC: เตรียมฐาน `sqlite3` ใน Pyodide & สัญญา `มาตรฐาน/ฐานข้อมูล` (`v1.0.2` → `v1.1.0`)

- **วันที่ทดสอบ:** 2026-12-26 (UTC+7)
- **ขอบเขต:** พิสูจน์ข้อกำหนดเชิงวิศวกรรมของ `"มาตรฐาน/ฐานข้อมูล"` และ `HostCapabilities` (Playbook 03) โดย **ไม่เพิ่มโมดูลหรือคำสงวนใหม่ใน `lang_spec v1.0.0`**
- **เครื่องมือ PoC ที่สร้างไว้ในรุ่น `v1.0.2`:**
  - `scripts/poc_sqlite_pyodide.py` (8 ด่านตรวจสัญญา SQLite-Rust parity)
  - `src/thaicode/web_bridge.py::probe_host_capabilities()` (ตัวตรวจความสามารถโฮสต์แบบอ่านอย่างเดียว)
  - `web/poc-sqlite.html` (หน้าทดสอบ Pyodide `314.0.8` + `loadPackage("sqlite3")` ใต้ `COEP: require-corp`)

---

## 1. ผลตรวจยืนยันจริงบน CPython 3.15.2 และ CPython 3.14.11 (`-W error::DeprecationWarning`)

| รายการตรวจ (`scripts/poc_sqlite_pyodide.py`) | Python `3.15.2` (`SQLite 3.53.4`) | CPython `3.14.11` (`SQLite 3.55.0`) | หมายเหตุสำหรับ `v1.1.0` |
| :--- | :---: | :---: | :--- |
| `autocommit=True` + `PRAGMA busy_timeout=5000` + `foreign_keys=ON` | **PASS** | **PASS** | หลีกเลี่ยง `LEGACY_TRANSACTION_CONTROL` (Python 3.16+) และปลอด `DeprecationWarning` |
| `BEGIN IMMEDIATE` / `SAVEPOINT` / `ROLLBACK TO` / `COMMIT` | **PASS** | **PASS** | ตรงสัญญา `ทำในทรานแซกชัน(...)` และ `rusqlite` |
| `PRAGMA foreign_keys = ON` บล็อก FK ผิดจริง | **PASS** | **PASS** | คืน `sqlite3.IntegrityError` แมพเป็นรหัสในย่าน `E508–E599` |
| ตรวจจับชื่อคอลัมน์ซ้ำ (`SELECT 1 AS a, 2 AS a`) | **PASS** | **PASS** | ตรวจผ่าน `cursor.description` ก่อนสร้าง `ThaiDict` |
| กัก `i64` bounds, `Decimal -> TEXT`, บล็อก `NaN`/`Inf`/`bool` | **PASS** | **PASS** | รักษาความแม่นยำเงินบาทและกัน `OverflowError` ข้าม Rust `i64` |
| `set_authorizer()` โหมดอ่านอย่างเดียว (`SELECT` ผ่าน / `INSERT`/`DELETE` ถูกบล็อก) | **PASS** | **PASS** | ใช้เสริมชั้น URI `?mode=ro` แบบ Defense-in-Depth |
| ไฟล์ DB โหมด `WAL` + `synchronous=FULL` + `mode=ro` | **PASS** | **PASS** | ใช้งานบน Native OS; บน Emscripten ให้คง `:memory:` เป็นค่าเริ่มต้น |
| `HostCapabilities` (`http_supported = not is_emscripten`) | **PASS** | **PASS** | Fail-Closed HTTP บน Pyodide ไม่แอบแปลงเป็น `pyfetch` |

---

## 2. รายการตรวจบนเบราว์เซอร์จริง (`web/poc-sqlite.html` — Go/No-Go ก่อนเปิดงาน `v1.1.0`)

1. รัน `python -B scripts/serve_web_local.py` (เปิด `COOP: same-origin` + `COEP: require-corp` อัตโนมัติ)
2. เปิด `http://127.0.0.1:8765/poc-sqlite.html` บนเบราว์เซอร์จริง
3. ยืนยันผล JSON บนหน้าจอ (`window.__THAICODE_SQLITE_POC_REPORT__`):
   - `crossOriginIsolated === true` และ `sharedArrayBufferAvailable === true`
   - `pyodide.loadPackage("sqlite3")` โหลดผ่านจาก jsDelivr CDN โดยไม่ถูก `COEP: require-corp` บล็อก
   - `probe.is_emscripten === true`, `probe.sqlite3_available === true`, `probe.sqlite_memory_ok === true`, `probe.http_supported === false`
   - `authorizerReadOnlyBlocked === true`
   - บันทึกค่า `sqlitePackageLoadMs` เพื่อตัดสินใจว่าจะโหลด `sqlite3` แบบ Lazy เฉพาะเมื่อโค้ด `.thc` เรียก `นำเข้า "มาตรฐาน/ฐานข้อมูล"` ใน `v1.1.0`
