# ThaiCode v1.1.0: ไบต์ ทรัพยากร HTTP/1.1 ปลอดภัย และยกเลิก I/O บน Windows

คู่มือปฏิบัติการ ThaiCode (`.thc`) `v1.1.0` บน Python `3.14`–`3.15` (Zero-Dependency)
คงสัจพจน์เดิม: 21 คำสงวน, WTT 2.0 ก่อน NFC, `จริง != 1` (`verified-invariants-core-and-unicode`, `DR-V110-01`)

## 1. สรุปการตัดสินใจทางสถาปัตยกรรมและค่าพารามิเตอร์มาตรฐาน

ตารางสรุปแนวทางหลัก เหตุผล และขีดจำกัดความปลอดภัย:

| หัวข้อ | แนวทางหลัก | เหตุผล / Trade-off | ค่าขีดจำกัดความปลอดภัย | ไฟล์ที่มา |
| :--- | :--- | :--- | :--- | :--- |
| ไบต์ (Bytes) | Immutable + `ตัวสร้างไบต์` | คีย์ `ThaiDict` ปลอดภัย | `type(x) is int`, UTF-8 (`E532`/`E533`) | `DR-V110-01` |
| ทรัพยากร | Bracket + Arena LIFO | คง 21 คำสงวน, ไม่พึ่ง GC | 5 สถานะ, `handle_id` uint64 | `DR-V110-01` |
| Evaluator | Fixed Pool + `EvaluatorState` | กัน state bleed, รองรับ `3.15t` | `fuel=200k`, `depth=160/256`, `5s` | `DR-V110-02` |
| SSRF & DNS | Pinned IP + คง TLS SNI | กัน DNS Rebinding (TOCTOU) | บล็อก non-global/NAT64/6to4/IMDS | `DR-V110-03` |
| HTTP/1.1 | Strict RFC 9112 + `zlib` | ปิดช่อง `http.client` | `line=8K`, `hdr=100`, `body=10M/1M` | `DR-V110-03` |
| ปิด Windows | State (S0–S7) + WAL 2 ขั้น | แยกงบ `CTRL_C` vs `CTRL_CLOSE` | `FAST_CLOSE=4500ms` (OS `5000ms`) | `DR-V110-07` |

## 2. ข้อกำหนดเชิงเทคนิคและสัญญา API (API / Invariant Contract)

### 2.1 โครงสร้างข้อมูล "ไบต์ (Bytes)" และ "ทรัพยากร (Resource)" (`DR-V110-01`)

ข้อกำหนดคุมพฤติกรรมข้อมูลและอายุการใช้งาน:

- **ไบต์ (`ไบต์`)**: ความยาว Octet แบบ O(1)
- **เวกเตอร์**: `"สวัสดี"`=18B, `"ก่"`=6B, `"🚀"`=4B
- **ตรวจชนิด**: `type(x) is int` (`0..255`, `True==1`->`E530`)
- **เทียบค่า**: เทียบ `ข้อความ`/`รายการ` คืน `เท็จ`
- **ตัวสร้าง**: `ปิดผนึก()` -> `CONSUMED` (`E536`)
- **สตรีม UTF-8**: เก็บหาง 1–3B (`EOF` -> `E573`)
- **ทรัพยากร**: `__slots__`+`__weakref__`, ห้ามเป็น `ThaiDict`/คีย์
- **5 สถานะ**: `OPEN`, `IN_USE`, `CLOSING`, `CLOSED`, `POISONED`
- **ปิดซ้ำ**: `ปิด()` บน `CLOSED` -> `เท็จ` (strict->`E511`)
- **ปฏิเสธ**: หลังปิด `E510`, `POISONED` `E512`, `IN_USE` `E513`, escape `E514`
- **DB/Web**: ปิด `stmt` ก่อน `conn`, `ROLLBACK` พัง -> `POISONED`
- **Version**: ตรวจ `_mutation_version` ระหว่าง bind/header

### 2.2 การแยกสถานะตัวประเมินผล (Evaluator Isolation) (`DR-V110-02`)

แบ่งสถานะบน `ThreadingHTTPServer` เป็น 3 ชั้น (ห้าม `sys.intern()` คีย์คำขอ):

- **Shared Immutable**: `ast_root`, `module_exports`, `frozen_closure_env`
- **Request-Local**: `EvaluatorState` (`env`, `call_depth`, `fuel_steps`, `deadline_ns`)
- **Synchronized**: `module_cache` (`Lock`+singleflight), `work_queue(Q)` (เต็ม->`503`)
- **ตรวจร่วมมือ**: ตรวจ `fuel_steps`, `monotonic_ns()`, `shutdown_event` ทุก `512` ก้าว

### 2.3 กลไกปิดระบบและยกเลิก I/O บน Windows (`DR-V110-07`, `DR-V110-02`)

ลำดับสถานะทางเดียว (`S0`–`S7` + `S_FORCE_ABORT`):

- **Signal**: คง `SIGINT` + `ctypes` `SetConsoleCtrlHandler` (`CTRL_CLOSE_EVENT`)
- **Handler**: ตั้งธงอะตอมิกเท่านั้น ห้าม `shutdown()`/lock
- **Accept**: `httpd.shutdown()` จาก coordinator (แยกเธรด `serve_forever(0.2)`)
- **Drain**: ส่ง `Connection: close`; หมดงบ `shutdown(SD_SEND)`+`recv`
- **Interrupt**: `GuardedSQLiteHandle` แยก `_lifecycle_lock` จาก checkpoint
- **WAL 2 ขั้น**: ปิด cursor -> `PASSIVE` -> `TRUNCATE` (`<=800ms`) -> `close()`
- **LIFO**: Workers(10)->Cursors(20)->DB(30)->Client(40)->Listener(50)->Files(60)

### 2.4 ข้อจำกัด Python 3.14 / 3.15 และ Pyodide (`DR-V110-01`–`03`)

ความเข้ากันได้ข้ามรันไทม์แบบ Zero-Dependency:

- **`3.15` vs `3.14`**: ใช้ `collections.abc.Mapping` (`frozendict` != `dict`)
- **Stdlib `3.15`**: `sqlite3.connect()` keyword-only, `urlsafe_b64decode(padded=...)`
- **Free-Threading**: `thread_inherit_context=True`, ตรวจ `sys._is_gil_enabled()`
- **PyInstaller TLS**: โหลด Windows `ROOT` store + `SSL_CERT_FILE` (fail-closed)
- **Pyodide**: เธรดเดียวไร้ socket; `pin_resolved_ip` คืน `E542`

## 3. จุดเสี่ยงด้านความปลอดภัย, Edge Case และข้อห้ามเด็ดขาด

ข้อห้ามหลักเพื่อปิดช่องโหว่ Python stdlib และ Windows:

- **ห้าม check-then-connect (`DR-V110-03`)**: ตรึง IP ก่อน dial
- **IP Filter**: `224.0.0.1`/`ff02::1`/NAT64/6to4 คืน `is_global=True`
- **DNS Fail-Closed**: DNS ปน IP ต้องห้ามปฏิเสธทั้งชุด (`E513`)
- **URL Scan**: ปฏิเสธ `\r\n\0\@%25` ก่อน `urlsplit`
- **Framing**: ปฏิเสธ TE+CL, `CL=-1`, `obs-fold`, bare LF, `TRACE`, `100`>4
- **Bomb & Timeout**: ห้าม `timeout=None`; จำกัด `zlib` (`1008.2x`)
- **GC/AsyncExc**: ห้าม `weakref.finalize` flush, ห้าม `PyThreadState_SetAsyncExc`
- **Windows Bind**: ห้าม `allow_reuse_address=True` (ใช้ `SO_EXCLUSIVEADDRUSE`)
- **Close & DLL**: ห้าม `close()` ก่อน `shutdown()`, ห้าม `conn.close()` แข่ง `interrupt()`
- **Console DLL**: ห้ามโหลด `gdi32.dll`/`user32.dll` ในโหมดเซิร์ฟเวอร์

## 4. เช็กลิสต์ Acceptance Criteria / เทสต์ที่ตรวจอัตโนมัติได้

ชุดทดสอบอัตโนมัติที่ต้องผ่านครบทุกข้อก่อนปล่อย `v1.1.0`:

- **AC-01 (Bytes)**: `[จริง]`->`E530`; `"ไบต์"`=12B (`DR-V110-01`)
- **AC-02 (UTF-8)**: `"สวัสดี"` ตัด `b[:1]`->`E532` (`DR-V110-01`)
- **AC-03 (Thai Cluster)**: `"ก่"` ตัด `b[:3]`/`b[3:]` แยกวรรณยุกต์ (`DR-V110-01`)
- **AC-04 (Resource)**: escape->`E514`; หลังปิด->`E510`; `IN_USE`->`E513` (`DR-V110-01`)
- **AC-05 (Close/Arena)**: ปิดซ้ำ->`เท็จ`; Error คู่->`E516`; Arena LIFO (`DR-V110-01`)
- **AC-06 (Evaluator)**: รันขนาน `3.14`/`3.15t` ไร้ bleed; คิวเต็ม->`503` (`DR-V110-02`)
- **AC-07 (SSRF)**: บล็อก `127.0.0.1`/`169.254.169.254`/`100.64.0.1`/NAT64/6to4 (`DR-V110-03`)
- **AC-08 (DNS/IP)**: บล็อก `0177.0.0.1`, DNS TTL=0, mixed A+AAAA (`DR-V110-03`)
- **AC-09 (Redirect/TLS)**: คง SNI pinned IP; ตัด `Authorization`/`Cookie` (`DR-V110-03`)
- **AC-10 (Framing)**: ปฏิเสธ TE+CL/`CL=-1`/`obs-fold`/bare LF/`TRACE` (`DR-V110-03`)
- **AC-11 (DoS)**: ตัด Slowloris `1B/s` และ zlib `1MiB` bomb (`DR-V110-03`)
- **AC-12 (Windows)**: ชนพอร์ต `10048`/`10013`; `CTRL_CLOSE`<=`4500ms`; `-wal`=0B (`DR-V110-07`)

## 5. จุดที่ต้นฉบับขัดแย้งกันหรือยังไม่สรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

รายการขัดแย้งและช่องว่างหลักฐานก่อน Spec Freeze:

- **ขัดแย้ง `E508–E543`**: `DR-V110-01` ให้ `ทรัพยากร`/`ไบต์` แต่ `DR-V110-03` ใช้สำหรับ HTTP/1.1
- **ขัดแย้ง `daemon_threads`**: `DR-V110-02` ใช้หลัง grace แต่ `DR-V110-07` จำกัดใน `S_FORCE_ABORT`
- **`[Information Gap]` Exit Code**: ขาด `CLI Contract v1.0` (`130`/`143` vs `0xC000013A`) (`DR-V110-07`)
- **`[Information Gap]` Benchmark**: ขาดผลวัด `stride_k`/`max_call_depth`/`W`/`Q` บน `3.15t` (`DR-V110-02`)
- **`[Information Gap]` Runtime `3.14`/`3.15`**: ขาดผลทดสอบ `ipaddress`/`http.client` จริง (`DR-V110-03`)
- **`[Information Gap]` Winsock/Pyodide**: ขาด `SO_EXCLUSIVEADDRUSE`/`TIME_WAIT` และ Pyodide `314.0.8` GC
- **`[Information Gap]` OneDrive/Interrupt**: ขาดกลไก `OneDrive.exe` ล็อก `.db-wal` และ `busy_handler`
- **`[UNVERIFIED — DROP]`**: `Bun #25964` (`EBUSY` หลังปิด WAL บน Windows) ยังไม่ยืนยัน (`DR-V110-07`)
- **`[Information Gap]` Rust `v2.0.0`**: ขาดเอกสาร `rustls #184`/`rusqlite`/`windows-sys` (`DR-V110-03`, `DR-V110-07`)
