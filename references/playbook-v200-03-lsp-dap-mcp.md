# ThaiCode v2.0.0: Full LSP 3.17, DAP Debugger ภาษาไทย และ Embedded MCP Server (`thc mcp`)

คู่มือปฏิบัติการระดับแก่น (Tier 2 Distilled Playbook) สำหรับเอเจนต์ปัญญาประดิษฐ์ (AI Agent) และวิศวกรระบบในการพัฒนาเครื่องมือพัฒนาโปรแกรมบน Rust ของ ThaiCode v2.0.0 ครอบคลุมเซิร์ฟเวอร์ภาษา (LSP 3.17+), ตัวดีบัก (DAP), และเซิร์ฟเวอร์บริบทแบบฝังตัว (`thc mcp`) โดยยึดหลักฐานจากเอกสารสถาปัตยกรรมและกฎเหล็กของโครงการ

---

## 1. ตารางตัดสินใจทางสถาปัตยกรรม (Architectural Decision Matrix)

การออกแบบเครื่องมือทั้งสามส่วนใช้สถาปัตยกรรมร่วมกันผ่านแกนกลางแบบไม่เปลี่ยนแปลงค่า (Immutable Core) และแยกชั้นโปรโตคอลออกจากรันไทม์อย่างชัดเจนเพื่อป้องกันการค้าง (Deadlock) และคงความถูกต้องของภาษาไทย

| แกนสถาปัตยกรรม | การตัดสินใจหลักที่เลือกใช้ | เหตุผลเชิงวิศวกรรมและทางเลือกที่ตัดออก | เอกสารที่มา |
| :--- | :--- | :--- | :--- |
| **วงรอบเหตุการณ์ LSP (LSP Event Loop)** | **วงรอบซิงโครนัสเธรดเดียว (Single-Threaded Synchronous Loop)** ด้วย `lsp-server` 0.10.x (`crossbeam-channel`) + กลุ่มเธรดทำงาน (Worker Pool) | การันตีลำดับ `didOpen`/`didChange` ไม่ต้องแบก Tokio; ตัด `tower-lsp` v0.20.0 (หยุดดูแลกว่า 3 ปี) และ `ls-types` (Archive 15 ส.ค. 2026 → ใช้ `gen-lsp-types`) | (`DR-V200-03`) |
| **ต้นไม้ไวยากรณ์และแคช LSP (CST & Incremental)** | **ต้นไม้ไร้การสูญเสียข้อมูล (Lossless CST)** (`cstree` v0.14.0 หรือ `rowan` v0.17.0) + Document Snapshot Cache (v2.0) → `salsa` >= 0.28.7 (v2.x) | ตัวพาร์สกู้คืนข้อผิดพลาดได้หลายจุดพร้อมกัน; `salsa` ต้อง >= 0.28.5 เพื่อปิดช่องโหว่ `GHSA-xc3w-55vh-cw3w` และใช้ durability + early cutoff | (`DR-V200-03`) |
| **สถาปัตยกรรมกระบวนการ DAP (DAP Process Model)** | **ไบนารีร่วมแบบแยกโปรเซส (Separate-Process Shared Binary)** (`thaicode lsp` + `thaicode dap` ผ่าน `stdio`) | แยกขอบเขตความเสียหาย (Fault Boundary) ตรงกับ Workspace Trust และรองรับ `DebugMCP` ทันที; ห้ามมัลติเพล็กซ์ LSP/DAP บน `stdio` เดียวกัน | (`DR-V200-17`) |
| **ตัวดักดีบักใน VM (VM Debug Hooks)** | **ลูปกระจายคำสั่งแยกสถานะ (`const DEBUG: bool`)** + ตารางบรรทัด RLE Side Table + `HashSet<PC>` + Safepoint รวมกับตัวนับเชื้อเพลิง (Fuel Guard) | โหมด `DEBUG = false` คอมไพเลอร์ตัดโค้ดดีบักทิ้ง; ตัด `OP_TRAP` (ทำ Bytecode ไม่ immutable) และห้าม `core::arch::breakpoint()` (หยุดโปรเซสโฮสต์) | (`DR-V200-17`) |
| **โปรโตคอลและ Watch/Hover ใน DAP** | **ตัวถอดรหัส `Content-Length` + `serde_json` เขียนตรง** แยกเธรด OS สำหรับ VM + **Read-only Inspection IR บน `FrameSnapshot`** | ตัด `sztomi/dap-rs` (pre-1.0, หยุดอัปเดต ~2023); แยกเธรดกัน Deadlock (บทเรียน NuShell v0.117.0) และกันผลข้างเคียง (Side Effects) ตอนรีเฟรช UI | (`DR-V200-17`) |
| **เซิร์ฟเวอร์ MCP แบบฝัง (`thc mcp`)** | **SDK ทางการ `rmcp v3.16.0`** (`default-features = false` ตัด `chrono` เลี่ยง `RUSTSEC-2026-0543`) ผ่าน Local `stdio` สเปก **2026-07-28** (Dual-Era) | รองรับทั้ง `server/discover` (Stateless 2026-07-28) และถอยกลับ `initialize` (2025-11-25) 100%; เลิกใช้ฟีเจอร์ `Roots`, `Sampling`, `notifications/message` | (`DR-V200-20`) |
| **ผิวหน้าเครื่องมือ MCP (Tool Surface)** | **รวม 5 ความสามารถหลัก** (`check`, `fmt`, `test`, `doc-search` แบบชี้เป้า, `context-select`) + แกนร่วม `thc-service` | ลดการใช้โทเคนด้วย `response_format` ย่อ/ละเอียด, truncation, `ttlMs`/`cacheScope` (SEP-2549) และใช้ `thc-service` ร่วมกับ `thc-cli`/`thc-lsp` | (`DR-V200-20`) |

---

## 2. ข้อกำหนดเชิงเทคนิคและสัญญาความเข้ากันได้

### 2.1 การแมปพิกัด UTF-16 กับ `display_col` และกฎ Unicode ภาษาไทย

ความคลาดเคลื่อนของตำแหน่งเส้นหยักและเคอร์เซอร์ในโค้ดไทยเกิดจากการผสมหน่วยนับ 4 ระบบ จึงต้องแยกชั้นแปลงพิกัดออกจากชั้นโปรโตคอลอย่างเด็ดขาด

* **หน่วยพิกัดภายในและขอบโปรโตคอล:** แกน Rust เก็บออฟเซ็ตไบต์ UTF-8 (`TextSize`, 0-based) แล้วแปลงผ่าน `PositionMapper` (`LineIndex`) เป็น: (ก) **Unicode Code Point** สำหรับภาษา ThaiCode, (ข) **UTF-16 Code Units** สำหรับ LSP (0-based, ค่าบังคับปริยายของ LSP 3.17+; เปิด `utf-8` เฉพาะเมื่อ client ส่ง `"utf-8"` ตรงตัวใน `general.positionEncodings`) และ DAP (1-based ตาม `linesStartAt1`/`columnsStartAt1` ค่าเริ่มต้น `true`), และ (ค) **`display_col`** สำหรับเทอร์มินัล CLI เท่านั้น (`DR-V200-03`, `DR-V200-17`, `verified-invariants-core-and-unicode.md`)
* **จุดกับดักอักขระไทยและ Emoji:** อักขระไทยหมวด `Mn` 16 ตัว (9 จาก 16 ตัวมี `combining() == 0`) กว้าง `0` ใน `display_col` แต่กิน `1` หน่วยใน UTF-16; สระอำ `U+0E33` (หมวด `Lo`) กว้าง `1` ใน `display_col` และ `1` หน่วยใน UTF-16; อีโมจิพ้นระนาบฐาน (`> U+FFFF`) ใช้ **คู่ตัวแทน (Surrogate Pair = 2 UTF-16 units)** ทำให้ UTF-16 คลาดจาก UTF-32; ต้องใช้ `str::floor_char_boundary`/`ceil_char_boundary` กัน slicing panic (`DR-V200-03`, `DR-V200-17`, `verified-invariants-core-and-unicode.md`)
* **ลำดับ WTT 2.0 ก่อน NFC เสมอ:** ต้องตรวจรูปต้องห้ามและลำดับ WTT 2.0 Level 2 บนสตริงดิบ **ก่อน** แปลงเป็น NFC (`unicodedata.normalize("NFC", raw)`) เพราะ NFC สลับ `วรรณยุกต์ (ccc=107) + สระล่าง (ccc=103)` จนหลุดรอด และ **ห้ามใช้ NFKC/NFKD** เพราะแตก `U+0E33` เป็น `U+0E4D + U+0E32` (`+3` ไบต์ UTF-8, `+1` UTF-16) (`DR-V200-03`, `DR-V200-17`, `verified-invariants-core-and-unicode.md`)

### 2.2 สถาปัตยกรรมร่วม (`thc-service`) และความปลอดภัย `thc mcp`

เพื่อป้องกันความเสี่ยงด้านซัพพลายเชน การขยายสิทธิ์เกินขอบเขต และการฉีดคำสั่งทางอ้อม (Indirect Prompt Injection) `thc mcp` ใช้แกนบริการร่วมกับ CLI และบังคับใช้เกราะป้องกันหลายชั้น

* **โครงสร้าง 5 เลเยอร์ใช้แกนร่วมกับ CLI:** แยก `thc-core` (lexer/parser/AST/VM ไร้ MCP/Tokio) → `thc-service` (Shared Facade จัดการ workspace cache, snapshots, `PermissionPolicy`, Spotlighting, DTOs) → อะแดปเตอร์บาง `thc-cli`, `thc-lsp`, และ `thc-mcp` (`DR-V200-20`)
* **สิทธิ์เริ่มต้นแบบปฏิเสธไว้ก่อน (Default-Deny) และ Sandbox:** เริ่มต้นในโหมด **Read-Only** โดยปริยาย (ต้องใช้ `--allow-exec` และไม่มี `--readonly` จึงจะเปิด `thc_run`/`thc_test`); เปิดเครือข่ายเฉพาะเมื่อมนุษย์ส่ง `--allow-net=host:port` ตอนสตาร์ต (ห้าม LLM ขยายสิทธิ์ผ่านพารามิเตอร์), บังคับ **`--deny-*` ทับ `--allow-*` เสมอ**, ปฏิเสธไฟล์ความลับ (`.env*`, `~/.ssh`, `.git/config`, `.agents/mcp_config.json`), ปิด spawn subprocess/FFI อิสระ; ครอบการรันด้วย OS Sandbox (`bwrap+seccomp-bpf` / `sandbox-exec` / Win32 Job Object + Restricted Token + `process-wrap`) หรือ Wasmtime `Fuel/Epoch` + `ResourceLimiter` + `tokio::time::timeout` (`DR-V200-20`)
* **เกราะป้องกัน Prompt Injection 4 ขั้น (Prompt-Injection Shield):** (1) กรอง ANSI escape, control chars และ `NUL` bytes (ระวังไม่ตัดช่วงไทย `U+0E00..U+0E7F`), (2) ปกปิดความลับ (Secret Redaction) พวก Token/API Key, (3) ห่อผลลัพธ์ผู้ใช้ (`stdout`, `stderr`, panic, comments) ในฟิลด์ `untrusted_output: true` พร้อมตัวคั่นสุ่มต่อเซสชัน (Spotlighting random nonce delimiter), (4) ตัดทอนขนาด (Hard Byte/Token Truncation) และบันทึก Audit Log ลง `stderr` หรือ OpenTelemetry ตาม SEP-414 (`DR-V200-20`)

---

## 3. เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria) และข้อห้ามเด็ดขาด (Guardrails)

### 3.1 เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria)

ทุกรุ่นย่อยต้องผ่านด่านทดสอบอัตโนมัติทั้ง 3 โปรโตคอลก่อนปล่อยใช้งานจริงบน Windows และ POSIX

* **LSP 3.17 (`thc lsp`):** ตอบ `-32002` ก่อน `initialize`; ส่ง `positionEncoding` เป็น `"utf-16"`/`"utf-8"` ตัวพิมพ์เล็กตรงตัว; คำนวณ `Content-Length` เป็น **ไบต์ UTF-8** บน `\r\n\r\n` ในโหมดไบนารี; คืน `-32800` (`RequestCancelled`) เมื่อได้รับ `$/cancelRequest`; คัดชุดแก้ไขที่ซ้อนทับผ่าน `NonOverlappingEditMerger`; ผ่านทดสอบ `didChange` บน CRLF + Emoji + `U+0E33` โดยไม่ drift (`DR-V200-03`)
* **DAP ภาษาไทย (`thc dap`):** ส่ง `threads` คืน dummy thread เดียวได้; ตั้ง Breakpoint บนบรรทัดภาษาไทยและหยุด `StepInto`/`StepOver`/`StepOut` ตรง `SourceSpan`; แยก 3 Scopes (Local, Closure, Module Read-only) และคืน `evaluateName` รูป NFC; หยุดลูปอนันต์ผ่าน Safepoint และไม่ค้าง Deadlock เมื่อ `pause`/`disconnect` (`DR-V200-17`)
* **MCP Server (`thc mcp`):** ผ่าน Dual-Era conformance (`2026-07-28` และ `2025-11-25`) บน MCP Inspector v2; `stdout` มีเฉพาะ JSON-RPC เดี่ยวไร้ `EF BB BF` และ `\r\n` ส่วน log ทั้งหมดออก `stderr` ไร้ ANSI; ทดสอบเจาะ Path Traversal/Symlink/`CON`/`NUL` ถูกปฏิเสธด้วย `-32602`; ปิดทั้ง process tree เมื่อ EOF หรือเกิน `timeout_ms` (`DR-V200-20`)

### 3.2 ข้อห้ามเด็ดขาด (Guardrails)

กฎเหล็กด้านล่างเป็นข้อห้ามระดับโครงสร้างที่ละเมิดไม่ได้ในทุกกรณี

* **ห้ามส่ง `display_col` เข้า LSP/DAP หรือใช้ `str.expandtabs()` / `str.splitlines()`:** ต้องแปลงผ่าน `PositionMapper` เป็น UTF-16 และตัดบรรทัดเฉพาะ `\r\n`, `\n`, `\r` (`DR-V200-03`, `DR-V200-17`, `verified-invariants-core-and-unicode.md`)
* **ห้ามใช้ NFKC/NFKD บนตัวระบุหรือซอร์สโค้ด และห้ามใส่สระ/วรรณยุกต์ `Mn` ใน `triggerCharacters`:** เพื่อรักษา `U+0E33` และป้องกัน IME composition พัง (`DR-V200-03`, `DR-V200-17`)
* **ห้ามมัลติเพล็กซ์ LSP กับ DAP บนท่อ `stdio` เดียวกัน และห้าม `println!` ลง `stdout` ใน `thc mcp`/`thc lsp`/`thc dap`:** เสี่ยงทำลายเฟรม `Content-Length` หรือ JSON-RPC stream ถาวร (`DR-V200-03`, `DR-V200-17`, `DR-V200-20`)
* **ห้ามเปิด `thc mcp` บน HTTP `0.0.0.0` โดยไร้ OAuth 2.1 + Origin validation และห้ามใช้ `chrono` ใน `rmcp`:** ใช้ Local `stdio` เท่านั้นใน v2.0.0 และตรวจ `cargo tree -i chrono` ให้ปลอด `RUSTSEC-2026-0543` (`DR-V200-20`)

---

## 4. รายการจุดที่ต้นฉบับยังขัดแย้งหรือไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

รายการต่อไปนี้คือช่องว่างหลักฐานที่ยังต้องทดสอบหรือตรวจสอบกับต้นฉบับก่อนตรึงสเปก v2.0.0 โดยห้ามคาดเดาตัวเลขหรือพฤติกรรมแทนหลักฐาน

* **ขาดเอกสาร `02-thaicode-cli-contract-spec-v1.0.md` ในคลังแหล่งข้อมูล:** ไม่พบไฟล์สเปกดังกล่าวในสมุดโน้ตนี้ การแมป Exit Code และสถานะ `--json` ของ CLI จึงอ้างอิงเฉพาะส่วนที่ระบุใน `DR-V200-03`, `DR-V200-17` และ `DR-V200-20` (`[Information Gap]`)
* **พฤติกรรมจริงของ Google Antigravity IDE และ Hover ภาษาไทยไร้ช่องว่าง:** ไม่มีเอกสาร DAP เฉพาะทางของ Antigravity IDE (v2.0+) และไม่มีกรณีศึกษาการจับขอบคำ Hover ภาษาไทยที่ไม่มีช่องว่างคั่นคำใน VS Code/Antigravity (`DR-V200-17`: `[Information Gap]`)
* **การจัดการ Fuel Guard ขณะดีบักเกอร์หยุด Pause/ประเมิน Watch:** เอกสาร Rhai/Wasmtime ไม่ได้ระบุวิธีพักหรือหัก Fuel ขณะ `stopped` จึงต้องทำ Design Spike แยกงบ Fuel เฉพาะกิจและพักนาฬิกา Timeout (`DR-V200-17`: `[Information Gap]`)
* **เกณฑ์วัดขนาดและสมรรถนะจริงบน Windows (`[UNVERIFIED — DROP]`):** ยังไม่มีผล benchmark อิสระเทียบ `const DEBUG: bool` vs `OP_TRAP` ใน Rust VM, ขนาดไบนารี `rmcp v3.16.0` บน Windows (รวมทั้งค่า MSRV ทางการใน README), อัตราการขยายโทเคนภาษาไทย (Thai Tokenization Inflation), และประสิทธิผลของ Spotlighting บน error ภาษาไทย (`DR-V200-17`, `DR-V200-20`)
* **พฤติกรรม Windows `_O_BINARY` ของ Rust `stdio` และสเปก DAP UTF-16 ฉบับเต็ม:** หลักฐาน `_O_BINARY` มาจาก C++/runtime อื่น จึงต้องทดสอบ `std::io::stdin()/stdout()` บน Windows pipe จริง และตรวจสอบ `debugAdapterProtocol.json` สำหรับข้อยกเว้น `columnsStartAt1: false` (`DR-V200-03`, `DR-V200-17`: `[Information Gap]`)
