# ThaiCode v1.1.0: SQLite มาตรฐาน (ปลอดภัย/WAL/Collation ไทย) และ Pyodide OPFS ใต้ COEP

คู่มือปฏิบัติการโมดูล `"มาตรฐาน/ฐานข้อมูล"` บน Python `3.14`/`3.15` และ `Pyodide 314.0.8` (สมมูล `rusqlite`/`sqlite-wasm-rs` `v2.0.0`) อ้างอิง `DR-V110-05`, `DR-V102-02`, `poc-v1.0.2-sqlite-pyodide`

## 1. การตัดสินใจทางสถาปัตยกรรม (Architectural Decisions)

ตารางสรุปแนวทางหลักเพื่อปิดความต่างข้ามรันไทม์ภายใต้ข้อจำกัด Zero-Dependency

| หัวข้อ | แนวทางหลัก | เหตุผล / Trade-off | ที่มา |
| :--- | :--- | :--- | :--- |
| API & Factory | โรงงานกลาง `autocommit=True`, `keyword-only` (`3.15`) | เลี่ยง `LEGACY_TRANSACTION_CONTROL`; คุม `busy_timeout` เท่า `rusqlite` | `DR-V110-05`, `poc-v1.0.2` |
| Type Affinity | `STRICT` (`ANY`+`v_tag`,`v_val`), `dec_txt`+`dec_key` (`BLOB`) | กัน `จริง==1`, `NaN->NULL`, `i64` ล้น, `Decimal` เพี้ยน | `DR-V110-05` |
| WAL Mode | `WAL+NORMAL` (NTFS โลคัล); `TRUNCATE+FULL` (OneDrive/SMB) + `VACUUM INTO` | `-shm` `mmap` ไม่ล็อกช่วงไบต์บน Win32 เสี่ยงพังในคลาวด์ | `DR-V110-05` |
| Thai Collation | คีย์ล่วงหน้า `str_th_key` (`BLOB`+`BINARY`) คู่ `collation_ver` | `BINARY` ดัน `เ แ โ ใ ไ` หลัง `ฮ`; `NOCASE` ตัด `\x00` | `DR-V110-05` |
| OPFS ใต้ COEP | แยก `Engine Worker` (ES-module) จาก `SQLite Worker` (`opfs`/`opfs-sahpool`) | `WASMFS` เลิกใช้; ห้าม `:memory:` เงียบ | `DR-V102-02` |

## 2. ค่าคงที่และข้อกำหนดความปลอดภัย (Constants & Security)

ทุกการเชื่อมต่อต้องบังคับค่าคงที่และกฎป้องกันต่อไปนี้ (`DR-V110-05`, `DR-V102-02`):

- **Parameterized Query**: ใช้ `?`/`:name` เสมอ; ห้าม `executescript()` (`E509`); ตรวจคอลัมน์ซ้ำ (`poc-v1.0.2`)
- **`set_authorizer()` (`33` รหัส, Default-Deny)**:
  - อนุญาต: `SELECT(21)`, `READ(20)` (`main`), `FUNCTION(31)` (บล็อก `load_extension`), `PRAGMA(19)` (`table_info`/`integrity_check`/`quick_check` `E511`)
  - บล็อก: `ATTACH(24)`/`DETACH(25)` (`E512`), `CREATE_TEMP_*`, `CREATE_VTABLE`, `RECURSIVE(33)`
  - ห้ามคืน `SQLITE_IGNORE` (`READ`/`DELETE`), ห้ามแก้ DB ใน callback, เทียบ case-insensitive, `cached_statements=0`
- **URI & Path**: `uri=False`; `?mode=ro` บล็อก `immutable=1`, `nolock=1` (`E510`); ห้าม `\x00` (`E526`)
- **PRAGMA บังคับ**:
  - `busy_timeout=5000` (Local/Web) / `10000` (OneDrive); `foreign_keys=ON; temp_store=MEMORY; auto_vacuum=NONE; trusted_schema=OFF;`
  - Local NTFS: `journal_mode=WAL; synchronous=NORMAL; wal_autocheckpoint=1000;` | Web Single-Tab: `locking_mode=EXCLUSIVE;`
  - OneDrive/SMB: `journal_mode=TRUNCATE; synchronous=FULL;` | ธุรกรรม: `BEGIN IMMEDIATE`/`COMMIT`/`ROLLBACK`/`SAVEPOINT` (`poc-v1.0.2`)
- **เพดาน `sqlite3_limit()` (`E514`)**: `ATTACHED=0`, `LENGTH=16_777_216`, `SQL_LENGTH=1_048_576`, `VDBE_OP=1_000_000`, `EXPR_DEPTH=100`, `COMPOUND_SELECT=32`, `VARIABLE_NUMBER=999`, `LIKE_PATTERN_LENGTH=512`, `TRIGGER_DEPTH=16`, `WORKER_THREADS=0`
- **HTTP & Zero-Dependency**: ส่ง `COOP: same-origin`, `COEP: require-corp`, `Permissions-Policy: cross-origin-isolated=(self)`, `CORP`; `.mjs` (`text/javascript`), `.wasm` (`application/wasm`); `pyodide-core-314.0.8` (`6.45 MB`) ไร้ `ICU`

## 3. กรณีขอบและจุดเสี่ยงบน Windows และเบราว์เซอร์ (Edge Cases)

จุดเสี่ยงหลักที่ต้องเขียนเทสต์ดักทั้งฝั่ง OS และ Web Worker:

- **OneDrive WAL (`E543`–`E546`)**: `-shm` `mmap` เสี่ยงพังเมื่อซิงก์คลาวด์; เปิด WAL read-only ไม่ได้เมื่อไร้สิทธิ์ `-shm` (`DR-V110-05`)
- **Defender/Indexer (`E541`)**: จับ handle เกิด `SQLITE_BUSY`; ห้ามกลืน error โดยไม่ `rollback`/`retry` (`DR-V110-05`)
- **Number Traps (`E520`–`E527`)**: `9223372036854775807+1` เป็น `REAL`; `NaN`->`NULL` (`E525`); `Decimal` ใน `TEXT` เรียง `-10.00` ก่อน `-2.00` (`DR-V110-05`)
- **NUL & สระอำ (`U+0E33`)**: `NOCASE`/`length()` ตัด `\x00`; `NFC("กำ") != NFC("ก\u0e4d\u0e32")` ต้องแตก `U+0E33->U+0E4D+U+0E32` ใน `str_th_key` (`DR-V110-05`)
- **Pyodide `314.0.8`**: Classic Worker พัง (ต้อง `{type:'module'}`); ไร้ `threading` และ `enable_load_extension()` (`DR-V102-02`)
- **Safari (`FM-01`)**: `<17` ใช้ `opfs` ไม่ได้ (ใช้ `opfs-sahpool`); `JSPI` ตัด iOS `18.0–18.5`; ITP ล้าง 7 วัน; `WKWebView` โควตา `~15%` (`DR-V102-02`)
- **Multi-Tab & `sahpool` (`FM-02`/`05`)**: `NoModificationAllowedError`/`517` (`ROLLBACK+retry`); `pauseVfs()` error ค้าง `WORKER_UNDEFINED_STATE`; `sahpool` auto-wipe เมื่อ init พัง (`3.54+` ปิดได้) เผื่อสล็อต `>=2x` (`DR-V102-02`)
- **Quota & Cache (`FM-04`)**: `no-cors` โดนเติม `~7 MiB`/ไฟล์; `persist()` เฉพาะ Main Thread; `QuotaExceededError` ให้ Latch หยุดเขียน (`DR-V102-02`)

## 4. เช็กลิสต์ Acceptance Criteria ที่ตรวจอัตโนมัติได้

ชุดทดสอบต้องผ่านข้าม Python `3.14`/`3.15`, `Pyodide 314.0.8` และ Rust `v2.0.0`:

- **AC-01 (Types)**: แยก `('BOOL',1)` vs `('I64',1)`; `('BOOL',2)` คืน `E520`; เกิน `i64`->`BIGINT`; `Decimal` ตรง `dec_key`; บล็อก `NaN` (`E525`), `\x00` (`E526`) (`DR-V110-05`, `poc-v1.0.2`)
- **AC-02 (Security)**: `executescript()`->`E509`; บล็อก `ATTACH`/`load_extension`/`pragma_table_info`/`writable_schema`; `RW->RO` ไม่หลุดแคช; `zeroblob(50M)`->`E514`; `?immutable=1&nolock=1`->`E510` (`DR-V110-05`, `poc-v1.0.2`)
- **AC-03 (Windows/WAL)**: NTFS โลคัลรัน `WAL` ขนาน; OneDrive/UNC สลับ `TRUNCATE+FULL` (`E540`) ไร้ `*-shm`; `LockFileEx` 500 ms ผ่านใน `busy_timeout=5000`; `VACUUM INTO` ผ่าน `integrity_check` (`DR-V110-05`)
- **AC-04 (Collation)**: `["กา","เก","แก","โก","ใก","ไก","ข","ฮา"]` กลุ่ม `ก` นำ `ข`; `"กำ"` เท่า `"ก\u0e4d\u0e32"`; `collation_ver` ผิด->`E561` (`DR-V110-05`)
- **AC-05 (OPFS/COEP)**: `crossOriginIsolated===true`, ไร้ `opaque` cache; 10k แถว + Hard Reload อยู่ครบ; Kill Worker กลาง `-wal` กู้ได้; 2–8 แท็บ `pauseVfs()` + กู้ `517` ผ่าน; ยืนยันก่อน `:memory:` เทียบ `__THAICODE_SQLITE_POC_REPORT__` (`DR-V102-02`, `poc-v1.0.2`)

## 5. ข้อขัดแย้งและช่องว่างข้อมูล (`[Information Gap]` / `[UNVERIFIED — DROP]`)

รายการต่อไปนี้ห้ามสมมติค่าและต้องวัดยืนยันก่อนล็อกสเปก:

- **ข้อขัดแย้ง Quota**: `instantpwa.com` ระบุ Safari `~1 GB`/Firefox `20%` แต่ MDN ระบุ Firefox `min(10%,10 GiB)` และ Safari `~60%` (`~15%` `WKWebView`) — **ยึด MDN** (`DR-V102-02`)
- `[Information Gap]` **Pyodide `314.0.8`**: ไม่ทราบเวอร์ชัน `libsqlite3`, ขนาด Brotli/gzip `pyodide.asm.*` และ `sqlitePackageLoadMs` (`DR-V102-02`, `poc-v1.0.2`)
- `[Information Gap]` **SQLite/Python 3.15**: ขาด `uri.html` เต็ม, ค่าเริ่มต้น `trusted_schema`/`writable_schema`, `SQLITE_LIMIT_CTES` และ `cached_statements=0` บน `3.15` (`DR-V110-05`)
- `[Information Gap]` **OneDrive & Private**: ไร้เอกสาร MS วัด `OneDrive.exe`/`Defender` ต่อ `-wal`/`-shm`; ไร้ผลทางการ OPFS ใน Firefox/Safari Private และชื่อ flag ปิด auto-wipe ของ `sahpool` (`3.54+`) (`DR-V110-05`, `DR-V102-02`)
- `[Information Gap]` **CLDR 48 & Rust**: ขาด `th.xml` เต็ม, ผลตรวจ `bool`/`f64::NAN` ใน `rusqlite` และขนาดไบนารี `thaicode-rs`+`sqlite-wasm-rs` (`DR-V110-05`, `DR-V102-02`)
