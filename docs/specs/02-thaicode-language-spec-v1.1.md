# สเปกภาษาไทยโค้ด รุ่น `v1.1.0` (`ThaiCode Language Specification v1.1.0` — Additive Extension)

> **สถานะ:** ล็อกขอบเขต (`Spec Freeze v1.1.0`) — **ส่วนขยายแบบ Additive** ต่อเนื่องจาก [02-thaicode-language-spec-v1.0.md](02-thaicode-language-spec-v1.0.md) (ไม่แก้ไขเอกสาร `v1.0.0` เดิม และคงความเข้ากันได้ย้อนหลัง `100%`)
> **วันที่ล็อกสเปก:** 27 ธันวาคม 2569 (`2026-12-27`, `UTC+7`)

| หัวข้อ | ข้อกำหนดหลัก (`v1.1.0`) |
| :--- | :--- |
| **สัญญาเวอร์ชัน 3 ชั้น** | `tool = 1.1.0`, `lang_spec = 1.1.0`, `cli_contract = 1.0`, `engine = python` (`Python 3.15` หลัก / รองรับ `3.14` ผ่าน `_compat.py`) |
| **คำสงวน & ฟังก์ชันกลาง** | คง **21 คำสงวน NFC** และ **16 ฟังก์ชันกลาง** เดิม (ไม่เพิ่มคำสงวนใหม่) |
| **ชนิดข้อมูล (`10 ชนิด`)** | 8 ชนิดเดิม + **`"ไบต์"`** (Immutable octet sequence) + **`"ทรัพยากร"`** (5-state LIFO handle, ห้ามใช้เป็นคีย์ `ThaiDict`) |
| **โมดูลมาตรฐาน (`8 โมดูล`)** | 4 โมดูลเดิม + **`"มาตรฐาน/ไบต์"`** + **`"มาตรฐาน/ทรัพยากร"`** + **`"มาตรฐาน/ฐานข้อมูล"`** (SQLite) + **`"มาตรฐาน/เว็บ"`** (HTTP/1.1) |
| **รหัสข้อผิดพลาด (`E101–E599`)** | `E101–E507` (35 รหัสเดิม) + **46 รหัสใหม่** ในช่วง `E508–E599` (กันชน `E508–E509` + สำรอง 44 ช่อง = **46 ช่องสำรอง**) |
| **CLI Exit Code** | คง **`CLI Contract v1.0`** (`0, 64, 65, 66, 70, 71, 101, 124`) — รหัสภาษา `E101–E599` ทุกตัวคืน **`65`** |
| **สิทธิ์เครือข่าย** | **`--allow-net`** แบบ **Default-Deny** (เปิด Public Global IP เท่านั้น / Server bind `127.0.0.1`) หรือ `--allow-net=host[:port],...` |

---

## 1. อนุกรมวิธานรหัสข้อผิดพลาด `E508–E599` (Two-Tier Hybrid Taxonomy — 46 Active / 46 Reserved)

| ช่วงรหัส | หมวด | รหัสใช้งาน (`46`) | ช่องสำรอง (`46`) | หมายเหตุ `retryable` / `applicability` |
| :--- | :--- | :---: | :---: | :--- |
| `E508–E509` | กันชน | `—` | `E508–E509` (`2`) | กันชนต่อจาก `E507` เดิม |
| `E510–E529` | ไบต์ (`bytes`) | `E510–E516` (`7`) | `E517–E529` (`13`) | `Unspecified` (`none`), Exit `65` |
| `E530–E549` | ทรัพยากร (`resource`) | `E530–E541` (`12`) | `E542–E549` (`8`) | `retryable`: `E536`, `E538`, `E541` |
| `E550–E569` | ฐานข้อมูล (`database`) | `E550–E562` (`13`) | `E563–E569` (`7`) | `retryable`: `E551`, `E554`, `E560` |
| `E570–E589` | เว็บ (`web`) | `E570–E581` (`12`) | `E582–E589` (`8`) | `MaybeIncorrect`: `E570`, `E581`; `retryable`: `E574`, `E575`, `E579` |
| `E590–E599` | ข้ามโดเมน (`platform`) | `E590–E591` (`2`) | `E592–E599` (`8`) | `E590` = Pyodide `EOPNOTSUPP`, `E591` = unmapped |

ฟิลด์ Additive เพิ่มเติมใน JSON Diagnostics (`thc check/run --json`):
- `reason_key`: รหัสเหตุผลเชิงโครงสร้างแบบ ASCII snake_case
- `category`: `"bytes"` / `"resource"` / `"database"` / `"web"` / `"platform"`
- `retryable`: `bool`
- `upstream`: `dict | null` (เช่น `{ "primary_code": "SQLITE_BUSY" }`)
- `cause`: `dict | null` (โซ่สาเหตุจำกัดความลึก **`<= 4` ชั้น**)
- `secondary_spans`: อาร์เรย์สูงสุด `4` รายการ (คง `secondary_span` เดิมไว้คู่กัน)

---

## 2. สัญญาชนิดข้อมูล `"ไบต์"` และ `"ทรัพยากร"`

- **`"ไบต์"` (`ThaiBytes`):** Immutable sequence of octets (`0..255`), ความยาว O(1), คีย์ `ThaiDict` ปลอดภัย, `b == str` / `b == list` คืน `เท็จ`, ตรวจชนิดองค์ประกอบ `type(x) is int` (`จริง` -> `E512`), `ขนาด(b)` และ `ตัดช่วง(b, s, e)` และ `b[i]` รองรับตรงในแกนภาษา
- **`"ทรัพยากร"` (`ThaiResource`):** `__slots__` + `__weakref__`, `__hash__ = None` (ห้ามเป็นคีย์ `ThaiDict` -> `E302`), `handle_id` uint64, **5 สถานะ** (`OPEN`, `IN_USE`, `CLOSING`, `CLOSED`, `POISONED`), ปิดซ้ำบน `CLOSED` คืน `เท็จ` (strict -> `E531`), ปฏิเสธหลังปิด (`E530`), `POISONED` (`E532`), `IN_USE` (`E533`), escape (`E534`), Arena LIFO (`Workers 10 -> Cursors 20 -> DB 30 -> Client 40 -> Listener 50 -> Files 60`)

---

## 3. สัญญา `"มาตรฐาน/ฐานข้อมูล"`, `"มาตรฐาน/เว็บ"` และ `--allow-net`

- **`"มาตรฐาน/ฐานข้อมูล"` (SQLite):** `autocommit=True` + `keyword-only`, `PRAGMA foreign_keys=ON; temp_store=MEMORY; auto_vacuum=NONE; trusted_schema=OFF;`, Local NTFS `WAL+NORMAL` (`busy_timeout=5000`), OneDrive/SMB `TRUNCATE+FULL` (`busy_timeout=10000`), `set_authorizer()` Default-Deny 33 รหัส, `sqlite3_limit()` 10 รายการ, Parameterized `?`/`:name` (ห้าม `executescript`), คีย์เรียงไทย `str_th_key` (`collation_ver=1`) และคีย์เงินบาท `dec_key`
- **`"มาตรฐาน/เว็บ"` (HTTP/1.1):** Default-Deny ผ่าน `--allow-net`, Pinned-IP DNS (กัน DNS Rebinding), บล็อก SSRF (loopback/private/link-local/multicast/CGNAT/IMDS/NAT64/6to4/IPv4-mapped) เว้นแต่ allowlist ระบุเจาะจง, คง TLS SNI บน Pinned IP, RFC 9112 framing strict (`line<=8K`, `hdr<=100`, `body<=10M/1M`, `zlib` bomb guard), `SO_EXCLUSIVEADDRUSE` บน Windows, Graceful Shutdown `S0–S7` (`FAST_CLOSE=4500ms`), บน Pyodide คืน `E590` Fail-Closed
- **CLI `--allow-net`:**
  - ไม่ระบุแฟล็ก = Default-Deny (คืน `E581` เมื่อเรียกฟังก์ชันเครือข่าย)
  - `--allow-net` = อนุญาต Client สู่ Public Global IP เท่านั้น (ยังบล็อก SSRF) + Server bind เฉพาะ `127.0.0.1`
  - `--allow-net=host1:port,127.0.0.1:8080` = Allowlist เจาะจง (อนุญาต loopback client หรือ bind นอก loopback ตามที่ระบุ)
