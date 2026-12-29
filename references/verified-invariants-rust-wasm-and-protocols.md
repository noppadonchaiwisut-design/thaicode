# Verified Invariants — Rust Native, WASM, Wasmtime, MCP & Dual-Engine (`v2.0.0–v2.1.0`, On-Demand)

> `EXPIRES: 2027-06-29` | แหล่งที่มา: `Session 1f343f7b-0601-40a9-85fd-5ff20fdc0a07` (`v2.0.0` Audit `R1`–`R4`) & `Session 427fc54d-84af-46f8-a923-876417868ae8` (`v2.1.0` Audit `R1`–`R3`)
> โหลดไฟล์นี้เฉพาะเมื่อแก้ไข `rust/`, `scripts/cargo_safe.py`, `scripts/build_ai_context.py`, `scripts/build_wasm_web.py`, หรือ `editors/thaicode-syntax/`

## 1. Wasmtime Plugin Sandbox (`plugin_wasmtime.rs`)
- **เริ่ม `EpochTickerGuard` ก่อน `linker.instantiate()` เสมอ:** ภายใต้ `fuel_limit: None` ต้องเปิด RAII `EpochTickerGuard` (signal stop + `join()` ใน `Drop`) ก่อน `instantiate()` ทั้งใน `run_i64_export` และ `invoke_utf8_json` เพื่อให้ `(start ...)`, `alloc()`, และ target export อยู่ใต้ epoch deadline เดียวกัน (กัน infinite loop ข้าม `E721`)
- **ตรวจ full error chain (`format!("{:#}", err)`):** ห้ามตรวจ `err.to_string()` ตรงๆ ใน `map_wasmtime_err` เพราะ backtrace header อาจบังสาเหตุ `StoreLimits` OOM (`E722`)
- **Cranelift-Only:** ตั้ง `Strategy::Cranelift` และคง `wasmtime-winch`/`wasmtime-internal-winch` ใน `[bans].deny` ของ `rust/deny.toml`

## 2. 3-Way Error-Code & Exit-Code Parity (`E101–E899`, `160` รหัส)
- ทุกครั้งที่เพิ่มหรือแก้รหัสข้อผิดพลาด/Exit Code ต้องซิงก์ตรงกัน 3 ทาง: `src/thaicode/diagnostics.py` (`V12_ERROR_META`/`V21_ERROR_META`) ↔ `scripts/build_ai_context.py` (`docs/ai/errors.md` + `docs/site/src/content/docs/reference/errors.md`) ↔ `rust/crates/tc-core/src/error.rs` (`exit_code_for_error`)
- **ข้อควรระวังเฉพาะ:** `E640`/`E641 -> 70`, `E653 -> 101`, `E655 -> 71`, `E701`/`E721`/`E723 -> 124`, `E782 -> 71`, คง `E763` (MCP exec denied) แยกเด็ดขาดจาก `E780` (Registry package name), ในช่วง `E800–E899` ให้ `E806–E808`/`E821`/`E840`/`E862 -> 70` (ที่เหลือ `-> 65`), ห้ามประกาศ helper ซ้ำใน `diagnostics.py`, และ `--format` ไม่ถูกต้องใน `tc-cli` ต้องคืนโครงสร้าง `E820` Exit `65`

## 3. Out-of-Sync Cargo Guard (`scripts/cargo_safe.py`)
- ต้องสแกน **ทุกตำแหน่งก่อน `--`** สำหรับทั้ง `--target-dir <dir>` และ `--target-dir=<dir>` แล้ว Fail-Closed (Exit `64`) หากไม่ตั้งค่าหรือชี้เข้า repo / โฟลเดอร์ซิงก์คลาวด์ พร้อมตรวจ `target/` ทั้งก่อนและหลังรัน

## 4. MCP Spotlighting & Dual-Engine CLI (`spotlight.rs`, `mcp/tools.rs`, `tc-cli/src/{main,engine}.rs`)
- `thaicode_fmt` ต้องส่งคืนเฉพาะผลที่ผ่าน `spotlight` ห้ามส่ง raw `formatted` คู่กัน
- `redact_secrets()` ต้องขยับ `search_from = start.saturating_add(prefix.len())` เมื่อเจอ prefix ปลอมสั้นๆ เพื่อไม่ให้หลุดความลับจริงที่อยู่บรรทัดเดียวกัน
- Pre-scan ของ `thc` ต้องตรวจ `--engine <val>`, `--engine=<val>`, post-subcommand `--engine`, และ `--version`/`-V` ก่อน dispatch เข้า Rust (แต่คง `thc engine ...` ไว้ก่อน delegation เพื่อให้ rollback ทำงานได้เสมอแม้ pin ไป Python)

## 5. Windows PowerShell `5.1` & Tooling Note
- เมื่อ `npm`/`tsc` ติด ExecutionPolicy บน PowerShell `5.1` ให้เรียก `npm.cmd` / `tsc.cmd` โดยตรง (บิลด์ TypeScript ในพื้นที่นอกโซนซิงก์เท่านั้น)

## 6. กฎเหล็ก `v2.1.0` — `thc pkg` Cross-OS CAS, Bilingual 94 Symbols, Hardened MCP/DAP & CBOM

> `EXPIRES: 2027-06-29` | แหล่งที่มา: `Session 427fc54d-84af-46f8-a923-876417868ae8` (`v2.1.0` Audit `R1`–`R3`)

- **Cross-OS CAS `+x` Parity & Fail-Closed Package Engine (`tc-service/src/pkg/`, `src/thaicode/project_lock.py`):**
  - Windows NTFS ไม่เก็บบิต `+x` (`0o755`) ของ POSIX — ต้องบันทึกและอ่าน `cas_root/meta/<tree_sha256>.exec-manifest` เพื่อให้ `fetch -> verify` คำนวณ `tree-sha256` ตรงกันทั้ง Rust และ Python ข้ามระบบปฏิบัติการ
  - ห้ามฮาร์ดโค้ดค่า `O_NOFOLLOW` เฉพาะ Linux x86_64 ข้ามสถาปัตยกรรม, ตรวจพาธสัมพัทธ์ผ่าน `resolve_safe_registry_rel_path` เสมอ, ตรวจ Minisign `trusted-comment` แบบ exact `key=value` token (ไม่ใช้ `.contains()`), และสลับ `thaicode.lock` แบบ atomic พร้อม rollback `.bak`
- **Bilingual Bridge Strict Scoping (`bilingual.rs`, `lsp/handlers.rs`):**
  - จำกัด `lookup_fixed_symbol` ไว้เฉพาะตาราง `FIXED_94_SYMBOLS` (`21` คำสงวน + `16` ฟังก์ชันกลาง + `57` ฟังก์ชันมาตรฐานที่มีชื่อโมดูลนำหน้า) เพื่อไม่ให้ตัวระบุผู้ใช้ทั่วไป (เช่น `บวก`, `เปิด`) ถูกแปลผิดและต้องคง `is_user_ident: true` เสมอ
- **Hardened MCP/DAP, CBOM & Wasmtime WIT Lockstep (`mcp/{server,tools}.rs`, `spotlight.rs`, `generate_cbom.py`, `plugin_wasmtime.rs`):**
  - สุ่ม session spotlight nonce (`<<<THC_UNTRUSTED_<32hex>>>>`) และ `thaicode_dap_inspect` UUIDv4 opaque handle จาก CSPRNG (`ring::rand::SystemRandom`) เท่านั้น ห้ามใช้ตัวนับ/เวลาแบบคาดเดาได้, ผนวก `ts_ms` เข้าใน hash chain ของ audit log, และคัดกรองความลับครอบคลุมทั้ง stdout, `redact_diagnostic`, `symbols[]`, และ `module_global_keys`
  - `scripts/generate_cbom.py` ต้องส่งออก CycloneDX 1.7 `cryptographic-asset` ที่ถูกต้องและใช้ `.get()` อย่างปลอดภัยเมื่อตรวจคราตต้องห้าม
  - `plugin_wasmtime.rs` ต้องตั้ง `wasm_backtrace_max_frames = 32` และตรวจ WIT lockstep คืน `E860` (`stage = "crypto_wit"`)

## 7. กฎเหล็ก `v2.1.1` — Wasmtime LTS, Strict SemVer CBOM & Fail-Closed Release Pipeline

> `EXPIRES: 2027-06-29` | แหล่งที่มา: `Session bca0f342-63f0-4be5-8997-e5a45bcc9f56` (`v2.1.1` Audit `R1`–`R2`)

- **Wasmtime LTS & Sandbox Bounds (`plugin_wasmtime.rs`, `tc-host-native/Cargo.toml`):**
  - ตรึงสาย LTS ด้วย tilde requirement (`version = "~48.0.12"`) เพื่อกัน minor drift อัตโนมัติ, ตั้ง `signals_based_traps(true)` และ `WasmBacktraceDetails::Disable` เสมอ (กัน `WASMTIME_BACKTRACE_DETAILS` env override), และ clamp `max_backtrace_frames` ด้วย `MAX_BACKTRACE_FRAMES_CEILING = 32`
  - ใน `invoke_utf8_json` ต้องแปลง `ptr` ด้วย `usize::try_from(ptr)` และตรวจ `out_ptr.checked_add(out_len) <= Some(memory.data_size(&store))` **ก่อน**จัดสรร `vec![0u8; out_len]` เสมอ (กันเกสต์ 1 หน้าบังคับโฮสต์จองบัฟเฟอร์ใหญ่ชั่วคราว)
  - ห้ามนำไฟล์คอมไพล์ล่วงหน้า `*.cwasm` ข้ามเลขแพตช์ย่อย — ใช้ `cwasm_cache_abi_key(wasmtime_patch_version, target_triple)` ผูกแคชเสมอ
- **Strict SemVer CBOM & Mirrored Deny Policy (`generate_cbom.py`, `rust/deny.toml`):**
  - ห้ามใช้ `ver.split("-", 1)[0]` ตัด prerelease ทิ้งก่อนเทียบเวอร์ชันขั้นต่ำ — ต้องตรวจด้วย `SEMVER_STRICT_RE` และ **Fail-Closed ทันที** เมื่อพบ `-alpha`/`-beta`/`-rc`, minor drift (`48.1.0`), Non-LTS (`52.0.1`, `60.0.0`), หรือ lockfile ที่มีหลายรุ่นปนกัน
  - รายการอัลกอริทึมต้องห้าม (`md-5`, `md5`, คราตคริปโตต้องห้าม) ต้องมิเรอร์ตรงกันทั้ง `generate_cbom.py` และ `rust/deny.toml`
- **Fail-Closed Release Pipeline (`build_release_v2.py`, `check_release_inventory.py`):**
  - ทุกการเรียก `generate_cbom.py` จากสคริปต์ Release ต้องส่ง `--lockfile <path> --format cyclonedx --check` และพิมพ์ทั้ง `stderr`/`stdout` เมื่อ exit != 0 (ห้ามเรียกแบบ fail-open)
  - `check_release_inventory.py` ต้องบังคับ First-Party ครบ 2 ไฟล์ (`thc.exe`, `thc-setup-win-x64.exe`), ไร้ `_internal/`/`*.pyd`/`python3*.dll`, และรัน `thc.exe version --json` แบบ clean env เทียบ `--expected-version`
  - ห้ามฝังพาธสัมบูรณ์ของพื้นที่บิลด์นอกโซนซิงก์ลงใน docstring หรือโค้ดในคลังซิงก์คลาวด์ — ใช้ `<NON_SYNC_BUILD_ROOT>` / `$THAICODE_BUILD_ROOT` เสมอ
