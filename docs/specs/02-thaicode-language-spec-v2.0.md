# สเปกภาษาไทยโค้ด (`ThaiCode Language Specification v2.0.0`)

> **รุ่นสเปก:** `lang_spec v2.0.0` | **เครื่องมือ:** `thc 2.0.0` | **CLI Contract:** `v1.0` | **Unicode:** `UCD 17.0.0 (WTT 2.0 pre-NFC)` | **Dual-Engine:** Native Rust (`default`) + Python `v1.2 LTS` (`--engine=python` / `thc engine pin python`)

---

## 1. หลักการไม่แตกหัก (100% Backward Compatibility & Zero-New-Keyword)
1. **คง 21 คำสงวน NFC เดิมทุกคำ** (`นำเข้า`, `จาก`, `เป็น`, `ให้`, `ถ้า`, `หรือถ้า`, `ไม่งั้น`, `ขณะที่`, `สำหรับ`, `ถึง`, `หยุด`, `ข้าม`, `นิยาม`, `คืนค่า`, `จบ`, `และ`, `หรือ`, `ไม่`, `จริง`, `เท็จ`, `ว่าง`) — **ไม่เพิ่มคำสงวนใหม่** (ไม่เพิ่ม `async`/`await`)
2. **คง 16 ฟังก์ชันพื้นฐาน (`builtins`) และ 10 ชนิดข้อมูลแกนกลาง** (`ว่าง`, `ตรรกะ`, `ตัวเลข`, `ข้อความ`, `รายการ`, `พจนานุกรม`, `ฟังก์ชัน`, `โมดูล`, `ไบต์`, `ทรัพยากร`)
3. **คง 8 โมดูลมาตรฐาน (`57` ฟังก์ชัน)** และเพิ่มโมดูล `มาตรฐาน/พร้อมกัน` (`เปิดขอบเขตงาน`) แบบ Zero-New-Keyword Structured Concurrency (`TaskScope` ผูก `ResourceArena` Priority-LIFO)
4. **คง `CLI Contract v1.0`** ทุกประการ: รหัสจบการทำงาน 8 ค่า (`0, 64, 65, 66, 70, 71, 101, 124`), แยก `stdout`/`stderr`, ห้ามปล่อย traceback ดิบออก `stdout`

---

## 2. สถาปัตยกรรมเอนจิน Rust 4 ชั้น (`rust/crates/tc-*`)
- **Layer 0–3 (`#![forbid(unsafe_code)]`, `#![no_std]` + `alloc`, Zero `RefCell`):**
  - `tc-core`: `Value` ขนาด 16 ไบต์ (compile-time asserted), `ObjId { index, generation }`, `Diagnostic`, `SecurityLimitsConfig`, `HostEnv`
  - `tc-unicode`: UCD 17.0.0, WTT 2.0 `17×17` (`17X, 73A, 29S, 18C, 152R`) ก่อน NFC, UAX #29 graphemes, `display_col` (`U+0E33`), `LineIndex` (`UTF-16`/`UTF-8`), Unicode Security (`E620–E629`)
  - `tc-decimal`: Pure-Rust Base-$10^9$ GDA `prec=28` ครบ 8 โหมดปัดเศษรวม `ROUND_05UP` (ห้ามใช้ `rust_decimal` หรือ `f32`/`f64`)
  - `tc-syntax`: Lexer + Flat-Arena AST + Lossless CST + Pratt Parser (`E201–E205`) + `thc fmt` (Wadler-Lindig + Fail-Closed `E640–E642`) + `thc check --migrate` (3-layer loop guard `E662`)
  - `tc-compiler`: Resolver (`E251–E255`), 32-bit Register Bytecode (`Inst(u32)`), 2-Frame `ForStmt` per-iteration closure capture, Open/Closed Upvalues
  - `tc-vm`: Stackless `while-match` VM (`const DEBUG: bool`), `SignedBigInt` สูงสุด `32,768` บิต, `ThaiString` (`S=64` checkpoints), `ThaiDict` (SipHasher13 + tombstones + `mutation_version`), Indexed Slot-Arena + STW Tri-Color Mark-Sweep GC, Deterministic Fuel Metering, 2-Phase Module Registry SCC Rollback
  - `tc-stdlib`: 8 โมดูลมาตรฐาน (`57` ฟังก์ชัน) + `ทดสอบ(...)` + `มาตรฐาน/พร้อมกัน` + `collation_ver=1` (byte-exact `v1.2.0`) & `collation_ver=2` (CLDR 48 + NECTEC 4-pass opt-in)
- **Layer 4 (Hosts & Protocols):**
  - `tc-service`: `PermissionPolicy`, 4-Stage `spotlight.rs`, `doctest` parser
  - `tc-host-native`: Hardened SQLite (`rusqlite 0.44.0` / SQLite `3.55.0 >= 3.54.0`), `hyper 1.13` + `rustls 0.23` Platform Verifier + SSRF Defense, Win32 `ShutdownCoordinator` (`S0–S7 <= 4s`), Wasmtime `52.0.1` Cranelift-Only Plugin Sandbox
  - `tc-wasm`: WebAssembly (`wasm32-unknown-unknown`, `dlmalloc`, `wasm-opt -Oz`, `306 KB` gzip, initial `64` / max `2048` pages, `opfs-sahpool` bridge)
  - `tc-cli`: `thc` Single Binary (`run`, `check`, `fmt`, `test`, `doctest`, `repl`, `doctor`, `version`, `lsp`, `dap`, `mcp`, `engine`)

---

## 3. ตารางรหัสข้อผิดพลาดเพิ่มเติม `v2.0.0` (`E700–E799`, Disjoint จาก `E101–E699`)
| ช่วงรหัส | หมวด | รายละเอียด | Exit Code |
| :--- | :--- | :--- | :---: |
| `E700–E719` | Rust VM / Fuel | `E701` Explicit `--max-fuel` exhausted (Exit `124`), `E702` Heap OOM Cap (Exit `70`), `E703` Internal Bytecode Guard (Exit `70`) | `65` / `70` / `124` |
| `E720–E739` | Wasmtime Plugin | `E720` Invalid WASM (`65`), `E721` Epoch Timeout (`124`), `E722` `StoreLimits` OOM (`70`), `E723` Plugin Fuel (`124`), `E724` Capability Denied (`65`), `E725` Subprocess Fallback (`70`) | `65` / `70` / `124` |
| `E740–E759` | Structured Concurrency | `E740` Cancelled, `E741` `ErrorGroup`, `E742` Task Escape Scope | `65` |
| `E760–E779` | LSP / DAP / MCP | `E761` MCP Path/Policy Denied (`-32602`), `E762` DAP Read-Only Inspection IR Side-Effect Denied, `E763` MCP `thaicode_run` Disabled (`--readonly`) | `65` |
| `E780–E799` | Registry & Dual-Engine | `E780` Invalid Static Registry Package Name, `E781` Registry Signature/Integrity Error (`70`), `E782` Dual-Engine Fallback Missing (`71`), `E783` Engine Pin Error | `65` / `70` / `71` |

*(หมายเหตุ: เพดานเชื้อเพลิงค่าเริ่มต้น `DEFAULT_MAX_FUEL_STEPS = 5,000,000` คืน `E302` / Exit `65` เพื่อ Parity 100% กับ `v1.2.0`; เฉพาะ `--timeout` หรือ `--max-fuel` แบบระบุชัดเจนเท่านั้นที่คืน Exit `124`)*

---

## 4. โปรโตคอล IDE & AI Native (`LSP 3.17`, `DAP`, `MCP`)
- **`thc lsp` (LSP 3.17):** `lsp-server 0.10.0` + `gen-lsp-types 0.11.0`, pre-`initialize` `-32002`, `"utf-16"` default (`"utf-8"` opt-in), `$/cancelRequest` `-32800`, `NonOverlappingEditMerger`, ASCII-only completion triggers `[".", "/"]` (ห้าม `Mn` ไทย), live diagnostics/hover/definition/semanticTokens/formatting/codeActions
- **`thc dap` (Separate-Process DAP):** แยกโปรเซส `stdio` เด็ดขาด (ห้าม multiplex กับ LSP), custom `Content-Length` + `serde_json`, `execute_program_debug`, 3 Scopes (`Local`, `Closure`, `Module Read-only`), NFC `evaluateName`, Read-Only Inspection IR (`E762`), zero deadlock
- **`thc mcp` (Embedded MCP):** Local `stdio` ONLY (ห้าม HTTP `0.0.0.0`), Dual-Era (`2026-07-28` `server/discover` + `2025-11-25` `initialize`), zero `chrono`, 5 core read-only tools + opt-in `thaicode_run` (`--allow-exec`), `PermissionPolicy`, 4-Stage `spotlight.rs`
