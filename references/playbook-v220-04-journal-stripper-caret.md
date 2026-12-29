# ThaiCode v2.2.0: SQLite NTFS Durability/Replay, Erasable Type Stripper Parity และ Thai Terminal Caret/ICU4X

คู่มือปฏิบัติการระดับ Tier 2 สำหรับวิศวกรและเอเจนต์ AI ในการพัฒนาโมดูล `agent_journal.rs`, ตัวตัดชนิดข้อมูลข้ามเอนจิน (Cross-Engine Type Stripper) Rust ↔ Python และระบบแสดงผลเทอร์มินัลภาษาไทยใน `thc.exe` โดยอ้างอิงเฉพาะข้อกำหนดและหลักฐานจากเอกสารวิจัย `DR-V22-C4-04`, `DR-V22-B1-05` และ `DR-V22-DX-06`

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน

การตั้งค่าพื้นฐานของรันไทม์ คอมไพเลอร์ และตัวแสดงผลต้องยึดค่าพารามิเตอร์มาตรฐานดังต่อไปนี้โดยไม่มีข้อยกเว้น:

*   **รุ่นและค่าความทนทานของฐานข้อมูล (SQLite Durability & Version):** บังคับใช้ **SQLite ≥ 3.54.0** (หรือ 3.54.1+) แบบคอมไพล์รวม (`bundled`, `hooks`) ผ่าน `rusqlite = "=0.44.0"` เพื่อปิดช่องโหว่ `CVE-2026-119377` และ `CVE-2026-119375` / `RUSTSEC-2026-0459` (แม้รุ่น 3.51.3 จะแก้บั๊ก WAL-reset 16 ปีแล้ว) โดยตั้ง `PRAGMA journal_mode = WAL`, `synchronous = FULL`, `foreign_keys = ON`, `recursive_triggers = ON`, `ignore_check_constraints = OFF` และคงค่าจุดตรวจสอบอัตโนมัติ (Auto-Checkpoint) ที่ 1,000 หน้า (`DR-V22-C4-04`)
*   **โครงสร้างข้อมูลและรหัสรับรอง (Schema & Cryptographic Binding):** ใช้ตาราง `STRICT` 4 ตาราง (`runs`, `approval_gates`, `approval_consumptions`, `journal_events`) ที่มี `INTEGER PRIMARY KEY` (3.51.0+ ตรวจ `STRICT` บน generated columns ด้วย), เข้ารหัสเพย์โหลดด้วย Deterministic CBOR (RFC 8949 §4.2.1) ในคอลัมน์ `BLOB`, ผูกห่วงโซ่แฮช `prev_hash` / `self_hash` ขนาด 32 ไบต์, `request_state_mac` ขนาด 32 ไบต์ และ `nonce` จาก CSPRNG ≥ 16 ไบต์ (`DR-V22-C4-04`)
*   **การลบชนิดข้อมูลแบบคงขนาด (Non-Expanding Type Erasure):** ตัวตัดชนิดข้อมูลฝั่ง Python (เป้าหมาย Python 3.12–3.14) ต้องรักษาคุณสมบัติ `len(stripped_utf8) == len(source_utf8)` และจำนวน `\n` เท่าเดิม 100% ด้วยการเว้นว่างไบต์แบบ 1:1 (UTF-8 Byte-for-Byte Space Blanking) พร้อมเติม `pass` (≥ 4 ไบต์) หรือ `...` (3 ไบต์สำหรับ `a:T`) เฉพาะบล็อกว่าง (`DR-V22-B1-05`)
*   **แคชส่วนหัวโมดูล (Two-Tier Interface Cache):** แยก `H_body` (raw UTF-8 + `cased_rel_path` + `grammar_ver` + `checker_ver`) ออกจาก `H_sig` (canonical serialization **ก่อนบีบอัด** เฉพาะ public exports/signatures/bounds และ re-export `H_sig`) พร้อมชั้นความคงทน (Durability Tiers) 3 ระดับ (`HIGH`, `MEDIUM`, `LOW`) และ Tarjan SCC สำหรับวงจรพึ่งพา (`DR-V22-B1-05`)
*   **การคำนวณความกว้างและตัดคำไทย (Thai Width & LineSegmenter):** ใช้ `unicode-width = "0.2.3"` คู่กับข้อยกเว้น `U+0E33 = 1`, `Mn = 0` และ `U+0E4D (0) + U+0E32 (1) = 1` โดยคำนวณ `visual_col` เป็นจำนวนเต็มครั้งเดียว; ใช้ `unicode-segmentation = "1.13"` เฉพาะ slicing/truncation และใช้ `icu_segmenter` (ICU4X 2.3) โหมด **LSTM เฉพาะภาษาไทย** (proxy wasm32 4 ภาษาอาเซียน +0.42 MB / +0.33 MB gz เทียบ Dictionary +1.86 MB) (`DR-V22-DX-06`)
*   **สถานะโปรโตคอลเทอร์มินัล (DEC Mode 2027 Status ณ ธ.ค. 2026):** Windows Terminal 1.22.12111.0–1.25.3131.0 ตอบ `CSI ? 2027;3$y`, Ghostty 1.4.0 ตอบ `1$y`, Contour 0.8.0.9335 และ Rio รองรับ; ส่วน VS Code (xterm.js), tmux 3.6–3.8, iTerm2 3.7.9–3.7.10 และ kitty ≤ 0.51.1 ตอบ `0$y` (`DR-V22-DX-06`)

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ (Decision Tables & Workflows)

### 2.1 หมวด C4: Agent Journal, NTFS Durability และ Replay

การจัดการความทนทานบน Windows NTFS และการคุมสิทธิ์แบบ Fail-Closed ต้องแยกบทบาทของกลไกแต่ละชั้นตามตารางตัดสินใจนี้ (`DR-V22-C4-04`):

| สถานการณ์ / ความเสี่ยง | กลไกที่ต้องเลือกใช้ | ข้อจำกัดและการชดเชยบน Windows NTFS |
| :--- | :--- | :--- |
| บันทึกธุรกรรมวิกฤต (`TOOL_INTENT`, `approval_gates`) | ธุรกรรมเดี่ยวภายใต้ `WAL` + `synchronous = FULL` และอ่านค่ากลับมาตรวจ (Read-Back Verify) หลังเปิด connection | `PRAGMA fullfsync` เป็น no-op บน Windows; ต้องพึ่ง `FlushFileBuffers()` ผ่าน write handle (`DR-V22-C4-04`) |
| ส่งออกไฟล์ snapshot / bundle นอก SQLite | เขียน `temp` → `FlushFileBuffers()` → `MoveFileEx(MOVEFILE_WRITE_THROUGH \| MOVEFILE_REPLACE_EXISTING)` | Win32 ไม่มี user-mode API เทียบ `fsync(dirfd)`; ใช้ `FILE_FLAG_OPEN_REPARSE_POINT` และเผื่อ retry/backoff กัน Defender lock (`DR-V22-C4-04`) |
| ป้องกัน SQL tampering / Bypass | `sqlite3_set_authorizer()` แบบ Default-Deny ปลอด panic + `DbConfig` (`DEFENSIVE`, `TRUSTED_SCHEMA=false`, `DQS=false`) + `SQLITE_LIMIT_*` / `SQLITE_DIRECTONLY` | หาก SQLite < 3.54.0 คำสั่ง `RIGHT/FULL JOIN ... USING` ข้าม authorizer ได้; แยก connection `journal_writer` กับ `replay_reader` (`DR-V22-C4-04`) |
| `thc replay --offline` และป้องกัน Taint | จ่ายคืนค่าจาก stub (`CLOCK_TICK`, `RNG_SEED`, LLM, HTTP) + ป้ายปนเปื้อน (Taint Tag) ถาวร (`DECLASSIFIED_HITL` ต้องมี `approval_id`) | โยน `NondeterminismError` ทันทีเมื่อ digest/ลำดับผิด; ตรวจไม่ได้เฉพาะ C2 (implicit control influence) (`DR-V22-C4-04`) |

ขั้นตอนปฏิบัติงานหลักสำหรับ `agent_journal.rs`: (1) ยืนยัน `rusqlite::version_number() >= 3_054_000` และตั้ง `PRAGMA`/`DbConfig` พร้อม read-back verify ทุกครั้ง, (2) สร้าง `idempotency_key` แบบกำหนดผลได้ (Deterministic) จาก `(run_id, step_seq, tool_name, args_digest)` และ commit `TOOL_INTENT` ลงดิสก์ก่อนยิงเครื่องมือภายนอก, (3) ตรวจ `request_state_mac` แบบเวลาคงที่ (Constant-Time) และบันทึก `approval_consumptions` ในธุรกรรมเดียวกัน, และ (4) สำรองไฟล์ผ่าน `VACUUM INTO` หรือ Backup API พร้อมตรวจ `PRAGMA integrity_check` (`DR-V22-C4-04`)

### 2.2 หมวด B1: Type Stripper และ Module-Interface Cache

สถาปัตยกรรมสองเอนจิน (Rust ↔ Python) ต้องเลือกใช้แนวทางที่ไม่พึ่งพารันไทม์สะท้อนชนิดข้อมูลและลดต้นทุน Cold-Build ตามตารางนี้ (`DR-V22-B1-05`):

| มิติการออกแบบ | ทางเลือกที่ต้องใช้ | ทางเลือกที่ตัดทิ้งและเหตุผล |
| :--- | :--- | :--- |
| กลไกการลบชนิดข้อมูลฝั่ง Python | ตัวตัดคำรอบเดียว (Single-Pass Lexer) + bounded Pratt parser แบบ Pure-Stdlib ผ่าน `importlib` loader + `compile()` | ตัด `PEP 563` (เลิกใช้หลัง Python 3.13 EOL) และ `PEP 649/749` (เกิด `NameError` ใน REPL ทีละบรรทัดและเลื่อนการประเมิน) (`DR-V22-B1-05`) |
| การกัน Drift ระหว่าง Rust กับ Python | ประตูสัญญา (Contract Gate) ตรวจ `thai_code_grammar_version` + ชุดทดสอบเปรียบเทียบ AST/`compile()` ข้ามเอนจิน | ห้ามกลืน error เป็น `ERR_MODULE_NOT_FOUND`; ต้องตรวจ UTF-8 `col_offset` และปฏิเสธ `U+0085` (`DR-V22-B1-05`) |
| แคชส่วนหัวโมดูลและการสกัด `H_sig` | แคชสองชั้น (Two-Tier Cache ไม่พึ่ง Salsa) + บังคับ explicit export types (`isolatedDeclarations`) เพื่อสกัด `H_sig` แบบขนาน | ไม่ใช้ Salsa เต็มรูปแบบเพื่อเลี่ยง race condition และ `lifetime 'db`; แฮช `H_sig` จาก canonical bytes ก่อนบีบอัดเสมอ (`DR-V22-B1-05`) |

ขั้นตอนปฏิบัติงานหลัก: (1) ล็อกชุดไวยากรณ์ Erasable Subset และรายการคำสงวน 21 คำ NFC, (2) พัฒนาตัวตัดชนิดข้อมูลที่คง `exact on-disk casing` และแคช `directory listing snapshot`, (3) คำนวณ `H_body` (ใช้ `size`/`mtime_ns` เป็นเพียง pre-filter) และ `H_sig` พร้อมเก็บ `(verified_epoch, sig_changed_epoch)` เพื่อตัดรอบเร็ว (Early Cutoff), และ (4) ยุบวงจร import ด้วย iterative Tarjan SCC เพื่อคำนวณ `H_scc` (`DR-V22-B1-05`)

### 2.3 หมวด DX: Thai Terminal Caret และ ICU4X ขนาดเล็ก

เนื่องจาก `U+0E33` (สระอำ) มี `General_Category = Lo` แต่ `Grapheme_Cluster_Break = SpacingMark` (UAX #29 ยุบเป็น 1 คลัสเตอร์ ขณะที่ `wcwidth` บน kitty/tmux/xterm.js วาดเป็น 2 คอลัมน์) และ PSReadLine 2.4.5 นับหน่วยรหัส UTF-16 โดยไม่คืน 0 ให้ `Mn` จึงต้องแยกโมเดลคำนวณใน `thc.exe` ดังนี้ (`DR-V22-DX-06`):

| ส่วนประกอบใน `thc.exe` | ทางเลือกที่แนะนำ | ทางเลือกที่หลีกเลี่ยงและเหตุผล |
| :--- | :--- | :--- |
| โมเดลความกว้างเส้นชี้ (Caret Width) | **Hybrid Width Engine**: `unicode-width = "0.2.3"` + override `U+0E33 = 1`, `Mn = 0` เก็บ `visual_col` เป็นจำนวนเต็มครั้งเดียว | ห้ามใช้ `.graphemes(true).count()` นับความกว้าง (เพี้ยน -1 คอลัมน์ต่อ `U+0E33` แบบ `gemini-cli#25369`) (`DR-V22-DX-06`) |
| การตัดบรรทัดคำอธิบาย (Line Breaking) | `icu_segmenter` (ICU4X 2.3) โหมด **LSTM เฉพาะภาษาไทย** + non-complex constructor เมื่อไร้ข้อความไทย | เลี่ยง `compiled_data` เริ่มต้น (พก 4 ภาษาอาเซียน + ญี่ปุ่น ~2.1 MB) และเลี่ยง Dictionary (+1.86 MB on wasm32) (`DR-V22-DX-06`) |
| การปรับมาตรฐานอักขระ (Normalization) | **ไม่ฝัง `icu_normalizer`**; คงไบต์ต้นฉบับและคำนวณ `U+0E33 = 1` เท่า `U+0E4D(0)+U+0E32(1)` | `NFC`/`NFD` ไม่แตกหรือรวม `U+0E33 ↔ U+0E4D+U+0E32` และ `NFKC` เสี่ยงเปลี่ยนความหมาย string literal (`DR-V22-DX-06`) |

ขั้นตอนปฏิบัติงานหลัก: (1) แยก feature flag `thai-wrap` เพื่อวัดขนาดไบนารีก่อน/หลังตัดข้อมูลด้วย `BakeSize`, (2) ใช้ `unicode-segmentation = "1.13"` เฉพาะการตัด/แบ่งสตริง, (3) แยกคำสั่ง `--diagnose-terminal` (timeout 50–100 ms ในเครื่อง / 500 ms–5 s ผ่าน SSH, แคชผลตาม `TERM_PROGRAM`/`WT_SESSION`) แทนการ probe ทุกรอบคอมไพล์, และ (4) จัดเตรียม `--ascii-diagnostic` กับ `--diagnostic-format json` สำหรับผู้ใช้ PowerShell 5.1 / PSReadLine 2.4.5 และ tmux (`DR-V22-DX-06`)

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด

### 3.1 เช็กลิสต์ตรวจรับก่อนส่งมอบ (Acceptance Checklist)

*   **C4 Build & Durability:** ตรวจ `rusqlite::version_number() >= 3_054_000`, ตรวจ `cargo deny check advisories`, ยิงทดสอบ `INSERT OR REPLACE` ชน `UNIQUE` (ต้องถูก trigger บล็อก), ทดสอบ `RIGHT/FULL JOIN ... USING`, `DROP TRIGGER`, `ATTACH DATABASE` และ `PRAGMA writable_schema=ON` ผ่าน authorizer (ต้องล้มเหลวทั้งหมด) (`DR-V22-C4-04`)
*   **C4 Replay & Taint:** ทดสอบ `thc replay --offline` กับ payload ที่มีจำนวนเต็มเกิน 53 บิต, ตรวจความต่อเนื่อง `prev_hash`/`self_hash` ทั้งเส้น, และทดสอบเคส taint laundering ข้าม checkpoint (ต้องถูกบล็อกหรือบังคับผ่าน `approval_gates`) (`DR-V22-C4-04`)
*   **B1 Stripper & Cache:** รันชุดทดสอบเปรียบเทียบ AST/`compile()` (Rust vs CPython `ast.parse()`/`compileall`) ตรวจ UTF-8 `col_offset` และ `len(out) == len(in)`, ทดสอบ fuzzing กรณี nested tuples/parens, ทดสอบ Early Cutoff เมื่อแก้ body/comment และทดสอบ fail-closed เมื่อไฟล์แคช checksum เสีย (`DR-V22-B1-05`)
*   **DX Terminal & ICU4X:** ทดสอบ unit test ค่าความกว้างของ `"กำ"`, `"น้ำ"`, `"กี้"`, `"ผู้"`, `"ก + ํ + า"` ใน `unicode-width 0.2.3`, ตรวจขนาดข้อมูล baked เฉพาะภาษาไทยด้วย `BakeSize` และรัน Golden Caret Test ผ่าน CPR (`ESC[6n`) (`DR-V22-DX-06`)

### 3.2 ข้อห้ามเด็ดขาด (Guardrails)

*   **ห้ามพึ่งพา `winsqlite3.dll` หรือลดระดับความทนทาน:** ห้ามใช้ `PRAGMA synchronous=NORMAL/OFF`, ห้ามตกกลับไป `journal_mode=DELETE` อัตโนมัติ, ห้ามคัดลอกไฟล์ `.db` โดด ๆ ขณะ `-wal` ค้าง หรือลบ `-wal`/`-shm` ด้วยมือ, ห้ามใช้ `SQLITE_IGNORE` บน `SQLITE_READ`/`SQLITE_DELETE`, และห้ามปล่อย panic ข้ามขอบเขต `extern "C"` (`DR-V22-C4-04`)
*   **ห้ามใช้ Deterministic UUID ในงานรหัสลับและห้ามเก็บกุญแจร่วมกับเอเจนต์:** กุญแจ HMAC/ลายเซ็นต้องแยกพ้นขอบเขตที่ LLM อ่านได้ และมนุษย์ผู้อนุมัติต้องเห็น provenance ดิบ + diff แทนสรุปของเอเจนต์ (`DR-V22-C4-04`)
*   **ห้ามเปลี่ยนความยาวไบต์/บรรทัดเมื่อ Strip ชนิดข้อมูล:** ห้ามใช้ `PEP 563`/`649`/`749` แทน pure erasure, ห้ามใส่ decorator หน้าประกาศ `type-only`, ห้ามแทรก comment/บรรทัดว่างกลาง multi-line return type, ห้ามใช้ `T` ที่ expression call-site, ห้ามใช้ `mtime` เป็นตัวตัดสินแคชเดี่ยว ๆ และห้ามบีบอัดข้อมูลก่อนคำนวณ `H_sig` (`DR-V22-B1-05`)
*   **ห้ามสับสนระหว่าง Segmenter กับ Width และห้ามเดาจาก Mode 2027:** ห้ามใช้ `.graphemes(true).count()` วางตำแหน่งเคอร์เซอร์ และห้ามถือว่าคำตอบ Mode 2027 (`CSI ? 2027;1$y` หรือ `3$y`) รับประกันความกว้าง `U+0E33` ข้ามเทอร์มินัล (`DR-V22-DX-06`)

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป ([Information Gap] / [UNVERIFIED — DROP])

*   **หมวด C4 (`DR-V22-C4-04`):** [Information Gap] ยังไม่ยืนยันรุ่น SQLite ภายใน `rusqlite 0.44.0` (3.54.x vs 3.55.0) และกลไก `catch_unwind` ใน trampoline ของ `set_authorizer`; ไม่มีผล benchmark ไฟดับจริงบน Windows NTFS (NVMe/4K AF) เทียบ `FlushFileBuffers()` กับ `FILE_FLAG_WRITE_THROUGH` หรือตัวเลข latency จาก Defender; ไม่มี RFC กลางสำหรับ `request_state_mac` และไม่มีผลเทียบ crate CBOR กับ `serde_json arbitrary_precision`
*   **หมวด B1 (`DR-V22-B1-05`):** [Information Gap] ไม่มี RFC อย่างเป็นทางการของ Luau เรื่องอัลกอริทึมลบ `Type?` ระดับรันไทม์; ขาดรายการคำสงวน 21 คำ NFC และ BNF จริงของ ThaiCode v2.2.0 เพื่อตรวจการชนของ `T` ณ call-site; และไม่มี benchmark อิสระเทียบความเร็ว Pure-Stdlib Python stripper กับ Rust หรือตัวเลข cold/warm build time จริงของแคช
*   **หมวด DX (`DR-V22-DX-06`):** [Information Gap] ไม่มีผลวัด CPR (`ESC[6n`) จริงของคำไทยทดสอบ (`น้ำ`, `กี้`, `กำ`, `ผู้`, `U+0E33` vs `U+0E4D+U+0E32`) ข้าม Windows Terminal 1.22–1.25, PowerShell 5.1/7, VS Code (default/11/15-g), Terminal.app, iTerm2 3.7.10, Ghostty 1.4.0, xterm 414 และ Contour 0.8.0; ไม่ทราบค่า DECRQM 2027 ของ Terminal.app และ xterm 414; ไม่มีขนาด stripped `.text`/`.rodata` บน `thc.exe` ของ `unicode-width 0.2.3` และ `icu_segmenter 2.3` (Thai-only x86_64 release); และขาด `GraphemeBreakProperty.txt` ของ Unicode 16.0/17.0 สำหรับ `U+0E30`, `U+0E32`, `U+0E45`, `U+0E40`
