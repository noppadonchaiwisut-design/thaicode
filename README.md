# ไทยโค้ด (`ThaiCode v2.1.0`)

ภาษาโปรแกรมภาษาไทยสมรรถนะสูงแบบ **Dual-Engine** (**Native Rust VM + WebAssembly** เป็นค่าเริ่มต้น และ **Python `v1.2 LTS` Zero-Dependency** สำรองผ่าน `--engine=python` / `thc engine pin python`) ที่ออกแบบให้เขียนอ่านเป็นภาษาไทยได้อย่างแม่นยำ ปลอดภัย และพร้อมใช้งานทั้งสำหรับมนุษย์และทีมเอเจนต์ AI

- **แกนภาษา `lang_spec v2.0.0` (Zero-New-Keyword & 100% Backward Compatible):** คง **21 คำสงวน NFC** เดิมทุกคำ, **10 ชนิดข้อมูล** (`ว่าง`, `ตรรกะ`, `ตัวเลข`, `ข้อความ`, `รายการ`, `พจนานุกรม`, `ฟังก์ชัน`, `โมดูล`, `ไบต์`, `ทรัพยากร`), **16 ฟังก์ชันพื้นฐาน**, **8 โมดูลมาตรฐาน (`57` ฟังก์ชัน)** + โมดูล **`มาตรฐาน/พร้อมกัน`** (`เปิดขอบเขตงาน`), และระบบรหัสข้อผิดพลาด **`E101–E899`** (**160 รหัสใช้งานจริง**: `E101–E507` แกนหลัก, `E510–E591` ไลบรารีมาตรฐาน, `E601–E684` เครื่องมือ/Unicode 17, `E701–E783` Rust VM/Wasmtime/Concurrency/LSP-DAP-MCP/Engine, และ **`E800–E899`** `thc pkg`/Bilingual-SARIF/Hardened MCP/Crypto-WIT)
- **เอนจิน Rust 4 ชั้น (`rust/`, `#![forbid(unsafe_code)]` ใน Layers 0–3 + `tc-wasm` + `tc-cli`):**
  - **Unicode 17.0.0 + WTT 2.0 ก่อน NFC (`tc-unicode`)**, Pure-Rust Base-10⁹ GDA `prec=28` Decimal (`tc-decimal`, ครบ 8 โหมดปัดเศษรวม `Round05Up`), Stackless 32-bit Register VM + Slot-Arena STW Tri-Color GC + Deterministic Fuel (`tc-vm`), SQLite `3.55.0` Hardened + `hyper 1.13`/`rustls 0.23` Platform Verifier + SSRF + Win32 `ShutdownCoordinator` `S0–S7` (`tc-host-native`), และ **Wasmtime `52.0.1` Cranelift-Only Plugin Sandbox** (`wasm_backtrace_max_frames`, WIT Lockstep `E860`, `EpochTickerGuard`, `StoreLimits`, Fuel, Capability Default-Deny)
  - **ไบนารีเดี่ยว `thc.exe` (~5.49 MB, Zero UPX, `+crt-static`, `/Brepro`, Reproducible Bit-for-Bit SHA-256)** เร็วกว่าเอนจิน Python `v1.2.0` จริง **25.39x–41.60x**
- **สัญญาบรรทัดคำสั่ง `CLI Contract v1.0` (`thc` / `thaicode`):** `run`, `check` (`--migrate`, `--format=sarif`, `--ascii-diagnostics`, `--timeout`), `fmt`, `test` (TAP v14 / NDJSON), `doctest` (`--show-coverage`), `repl`, `version`, `doctor`, **`pkg`** (`init`/`lock`/`fetch`/`verify`/`list` แบบ Fail-Closed 10 ขั้นตอน, `thaicode.lock` v1.0, `build-policy="none"`, Minisign `ED` prehashed + TUF-lite), **`ast`** (`--format=canonical-json|virtual-en`), **`lsp`** (LSP 3.17 + Bilingual Inlay Hints 94 สัญลักษณ์ + `workspace/inlayHint/refresh`), **`dap`** (Separate-Process DAP + Read-Only IR `E762`), **`mcp`** (Local `stdio`-Only Dual-Era MCP ครบ `AC-01..AC-10`: Role Hard-Deny, Tool SHA-256 Pinning `E840`, Strict Schema `E841`, UUIDv4 CSPRNG `thaicode_dap_inspect` `E842`, Lyapunov Budget `E843`, Hash-Chained Audit Log, 0% Canary Leakage), และ **`engine`** (`status`/`pin`/`unpin`) พร้อม 8 Exit Codes (`0, 64, 65, 66, 70, 71, 101, 124`)
- **WebAssembly Playground & Thai Docs (`web/`, `tc-wasm`, `docs/site/`):** รัน Rust WASM (`~307 KB` gzip, `initial=64`/`max=2048` pages) พร้อม Pyodide `v1.2 LTS` (`?engine=pyodide`), `#code=v1.` (`CompressionStream` ไร้ deadlock/deflate-bomb), `BroadcastChannel` Multi-tab OPFS Leader Election (ไม่ตกไป in-memory เงียบๆ), และ Astro Starlight + Pagefind `^1.6.0` (แยก `docs/site/public/_headers` จาก `web/_headers`)
- **IDE Extension `v2.1.0` (`editors/thaicode-syntax/`):** TextMate Highlighting, `14` Thai Snippets, `TestController`, Full LSP 3.17 Client (Document Sync, Bilingual `Native`/`Assist`/`Virtual` `thc-en://`, 5-crash/180s Guard), และ Separate-Process DAP Adapter พร้อมไอคอน PNG 128×128 และ `package-lock.json`
- **AI Mastery & `ThaiCode-Bench` (`120` โจทย์) + Supply-Chain Security:** `llms.txt`, `docs/ai/llms-compact.md` (`9,587 B <= 10 KB`), `docs/ai/thaicode.ebnf`, `docs/ai/errors.md` (`160/160` anchors), `cargo deny --locked`, `cargo-auditable`, Minisign, CycloneDX 1.7 SBOM + SPDX 3.0.1 + **CycloneDX 1.7 CBOM**, Continuous Fuzzing CI 3 ระดับ (`packaging/ci/` 39/39 40-char SHA-pinned `uses:`, `zizmor`, `actions/attest@v4`, `cosign v3.1.7`, Dual-Store OIDC ไร้ PAT), และรากฐานเชิงสัญญา `v2.2` (`rust/wit/thaicode-crypto.wit`, 3 RFC แช่แข็ง + JSON Schema + SQLite 4 ตาราง `STRICT`)
- **สัญญาอนุญาตคู่ (`LICENSE`):** `MIT OR Apache-2.0`

> เริ่มอ่านภาพรวมจากจุดเริ่มต้นถึง `v2.1.0` ได้ที่ [docs/00-thaicode-story-and-roadmap.md](docs/00-thaicode-story-and-roadmap.md), สเปกภาษา [docs/specs/02-thaicode-language-spec-v2.0.md](docs/specs/02-thaicode-language-spec-v2.0.md), สเปก `thc pkg` [docs/specs/02-thaicode-registry-and-supply-chain-v2.1.md](docs/specs/02-thaicode-registry-and-supply-chain-v2.1.md) และสเปกเอเจนต์ [docs/specs/02-thaicode-agent-orchestration-v2.1.md](docs/specs/02-thaicode-agent-orchestration-v2.1.md)

---

## เริ่มใช้งานด่วน (Quick Start)

### 1. รันสคริปต์ `.thc`, ตรวจไวยากรณ์ (JSON / SARIF / ASCII), จัดรูปแบบ, แพ็กเกจ และสลับเอนจิน

```powershell
thc doctor
thc version --json
thc check --json examples/example.thc
thc check --format=sarif examples/example.thc
thc check --ascii-diagnostics examples/example.thc
thc ast --format=canonical-json examples/example.thc
thc fmt --check examples/example.thc
thc run examples/07-thai-stdlib-demo/หลัก.thc
thc -c "แสดง('สวัสดี ไทยโค้ด v2.1.0', 10 + 5 * 2)"
"แสดง(2 + 3)" | thc run -

# Lightweight Package Engine (`thaicode.lock` v1.0, Fail-Closed 10 ขั้นตอน)
thc pkg init
thc pkg verify --offline
thc pkg list

# Dual-Engine Rollback (1-Command Safe Fallback ไป Python LTS)
thc engine status --json
thc --engine=python --version
thc engine pin python     # สลับค่าเริ่มต้นทั้งระบบไป Python LTS
thc engine unpin          # กลับมาใช้ Native Rust v2.1.0
```

### 2. โหมด IDE / Debugger / AI Agent Native (`LSP`, `DAP`, `MCP`)

```powershell
thc lsp                                           # Language Server Protocol 3.17 + Bilingual Inlay Hints (stdio)
thc dap                                           # Debug Adapter Protocol แยกโพรเซส (stdio)
thc mcp                                           # MCP Server (Local stdio เท่านั้น, อ่านอย่างเดียวเป็นค่าเริ่มต้น)
thc mcp --role=auditor                            # โหมด Zero-Write / Zero-Exec แท้จริงในโค้ด (Hard Deny)
thc mcp --role=runner --allow-exec --max-calls 50 # เปิดสิทธิ์รันเทสต์ + thaicode_dap_inspect ใต้ Lyapunov Budget
```

### 3. โหมดโต้ตอบ (REPL) และทางเลือกรันฝั่ง Python `v1.2 LTS` จากซอร์สโค้ด

```powershell
thc repl

# รันตรงจากซอร์ส Python LTS (Zero-Dependency, ตั้ง PYTHONDONTWRITEBYTECODE=1 คู่กับ python -B)
$env:PYTHONDONTWRITEBYTECODE = "1"; $env:PYTHONPATH = "src"
python -B -X utf8 -m thaicode run examples/07-thai-stdlib-demo/หลัก.thc
```

---

## ผลทดสอบประสิทธิภาพจริง (`v2.0.0` Native Rust Release vs Python `v1.2.0` บน Windows 11)

รายละเอียดฉบับเต็มอยู่ที่ [benchmarks/v2-perf/RESULTS-v2.0.0.md](benchmarks/v2-perf/RESULTS-v2.0.0.md):

| งานทดสอบ (Workload) | Python Med (ms) | Rust Med (ms) | ความเร็วที่เพิ่มขึ้น | Python Peak RSS | Rust Peak RSS |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Cold Startup (`thc --version`) | 783.04 | 18.82 | **41.60x** | 32.89 MiB | 5.52 MiB |
| Lex + Parse + Resolve (`thc check`, ~400 บรรทัด) | 760.66 | 20.57 | **36.97x** | 32.84 MiB | 6.23 MiB |
| Tight Arithmetic Loop (50,000 รอบ) | 1113.92 | 43.87 | **25.39x** | 32.85 MiB | 6.09 MiB |
| Recursive Call (`fib(22)`) | 1324.77 | 44.66 | **29.67x** | 32.78 MiB | 6.11 MiB |
| Thai UTF-8 + `ThaiDict` + Collation (500 คีย์) | 661.50 | 20.58 | **32.15x** | 32.78 MiB | 6.27 MiB |
| Exact GDA Decimal VAT 7% (`เงินบาท`, 500 ops) | 683.31 | 25.40 | **26.90x** | 32.60 MiB | 7.26 MiB |
| SQLite `:memory:` CRUD + Query (300 แถว) | 645.99 | 21.91 | **29.49x** | 32.72 MiB | 7.19 MiB |

---

## โครงสร้างภาษาโดยย่อ (`lang_spec v2.0.0`)

- **คำสงวน 21 คำ (`NFC`):** `นำเข้า`, `จาก`, `เป็น`, `ให้`, `ถ้า`, `หรือถ้า`, `ไม่งั้น`, `ขณะที่`, `สำหรับ`, `ถึง`, `หยุด`, `ข้าม`, `นิยาม`, `คืนค่า`, `จบ`, `และ`, `หรือ`, `ไม่`, `จริง`, `เท็จ`, `ว่าง`
- **ชนิดข้อมูล 10 ชนิด (`ชนิด()`):** `"ว่าง"`, `"ตรรกะ"`, `"ตัวเลข"`, `"ข้อความ"`, `"รายการ"`, `"พจนานุกรม"`, `"ฟังก์ชัน"`, `"โมดูล"`, `"ไบต์"`, `"ทรัพยากร"` (`จริง != 1`, `เท็จ != 0`, มีเพียง `ว่าง` และ `เท็จ` เท่านั้นที่เป็นเท็จ)
- **ฟังก์ชันมาตรฐานกลาง 16 ตัว:** `แสดง`, `ข้อความ`, `ชนิด`, `ตรวจชนิด`, `ตัวเลข`, `ขนาด`, `เพิ่มท้าย`, `ดึงท้าย`, `ตัดช่วง`, `ค่าสัมบูรณ์`, `รากที่สอง`, `ปัดลง`, `เวลา`, `มีคีย์`, `รายการคีย์`, `ลบคีย์`
- **โมดูลมาตรฐานงานไทย 8 โมดูล (`57` ฟังก์ชัน) + โมดูลพร้อมกัน:**

| โมดูล | ฟังก์ชันที่ส่งออก |
| :--- | :--- |
| **`"มาตรฐาน/ไฟล์"`** | `ตรวจเส้นทางปลอดภัย`, `มีไฟล์`, `อ่านข้อความ`, `เขียนข้อความ`, `ต่อท้ายข้อความ` |
| **`"มาตรฐาน/JSON"`** | `แปลงเป็น_JSON`, `อ่าน_JSON`, `อ่านไฟล์_JSON`, `เขียนไฟล์_JSON` |
| **`"มาตรฐาน/วันที่"`** | `เวลาไทยตอนนี้`, `ตรวจปีอธิกสุรทิน_พศ`, `สร้างวันที่_พศ`, `สร้างวันเวลา_พศ`, `จัดรูปแบบวันที่ไทย`, `อ่าน_ISO8601`, `แปลงเป็น_ISO8601` |
| **`"มาตรฐาน/เงินบาท"`** | `แปลงเลขอารบิก`, `แปลงเลขไทย`, `แปลงตัวเลข`, `เงินบาท`, `บวก`, `ลบ`, `คูณ`, `คำนวณภาษี_VAT`, `แบ่งเงินบาท` |
| **`"มาตรฐาน/ไบต์"`** | `จากข้อความ`, `เป็นข้อความ`, `จากรายการ`, `เป็นรายการ`, `จากฐานสิบหก`, `เป็นฐานสิบหก`, `จากฐานหกสิบสี่`, `เป็นฐานหกสิบสี่`, `ต่อ`, `สร้างตัวสร้างไบต์`, `ตัวถอดรหัสสตรีม` |
| **`"มาตรฐาน/ทรัพยากร"`** | `สร้าง`, `ใช้ทรัพยากร`, `เปิดขอบเขต`, `ปิด`, `สถานะ`, `ยังไม่ปิด` |
| **`"มาตรฐาน/ฐานข้อมูล"`** | `เปิด`, `ปิด`, `คำสั่ง`, `สอบถาม`, `สอบถามแถวเดียว`, `ทำในทรานแซกชัน`, `สำรองฐานข้อมูล`, `ตรวจความสมบูรณ์`, `สร้างคีย์เรียงไทย`, `สร้างคีย์ตัวเลขแม่นยำ`, `โหมดบันทึก` |
| **`"มาตรฐาน/เว็บ"`** | `ส่งคำขอ`, `ดึงข้อมูล`, `ส่งข้อมูล`, `เริ่มเซิร์ฟเวอร์` |
| **`"มาตรฐาน/พร้อมกัน"`** *(v2.0)* | `เปิดขอบเขตงาน` (Structured Concurrency `TaskScope` ผูก Priority-LIFO `ResourceArena`) |

---

## ตาราง Exit Codes มาตรฐาน (`CLI Contract v1.0`)

| Exit Code | ระยะ (`Stage`) | รหัสข้อผิดพลาด | ความหมาย |
| :---: | :--- | :--- | :--- |
| **`0`** | — | — | ทำงานสำเร็จ (`Success`) |
| **`64`** | `cli` | `THC-CLI-*` | เรียกใช้ CLI ผิด, แฟล็กไม่ถูกต้อง, หรือเปิด `repl` บน non-TTY / `--no-input` |
| **`65`** | `lexer`–`crypto_wit` | `E101–E899` | ข้อผิดพลาดในโค้ด `.thc`, ไลบรารีมาตรฐาน, แพ็กเกจ, สะพานสองภาษา, โปรโตคอล, หรือสัญญา WIT |
| **`66`** | `io` | `THC-IO-*` | ไม่พบไฟล์, พาธเป็นโฟลเดอร์, หรือไฟล์/`stdin` ไม่ใช่ UTF-8 ที่ถูกต้อง |
| **`70`** | `internal` | `THC-INT-*` / `E640–E641` / `E702–E703` / `E722` / `E725` / `E781` / `E806–E808` / `E821` / `E840` / `E862` | ข้อผิดพลาดภายใน, Fail-Closed Formatter/CAS/Signature/Pinning, Heap/Plugin OOM, หรือละเมิด UAX #29 |
| **`71`** | `os` / `sec` | `THC-OS-*` / `THC-SEC-*` / `E655` / `E782` | ข้อผิดพลาดระบบปฏิบัติการ สิทธิ์เข้าถึง หรือไม่พบเอนจินสำรอง |
| **`101`** | `panic` | `THC-INT-PANIC` / `E653` | ยุติฉุกเฉินระดับเอนจิน หรือพบ `เฉพาะ: จริง` ค้างในชุดทดสอบ |
| **`124`** | `timeout` | `THC-CLI-TIMEOUT` / `E701` / `E721` / `E723` | ทำงานเกินเวลา (`--timeout`), เกินงบ `--max-fuel`, หรือปลั๊กอินถูกตัดด้วย Epoch/Fuel |

ดูคู่มือรหัสข้อผิดพลาดครบทั้ง `160` รหัส (`E101–E899`) ได้ที่ [docs/ai/errors.md](docs/ai/errors.md), ไวยากรณ์ EBNF ที่ [docs/ai/thaicode.ebnf](docs/ai/thaicode.ebnf), คู่มือความปลอดภัยและซัพพลายเชนที่ [docs/SECURITY-AND-SIGNING.md](docs/SECURITY-AND-SIGNING.md), และนโยบายลงนามโค้ดที่ [docs/CODE-SIGNING-POLICY.md](docs/CODE-SIGNING-POLICY.md)

---

## ชุดทดสอบและการตรวจรับรอง (Verification Suite)

```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"; $env:PYTHONPATH = "src"

# 1. เอนจิน Rust Workspace (47/47) + Supply-Chain Audit + CBOM (บิลด์นอกโซนซิงก์ผ่าน cargo_safe.py)
python -B scripts/cargo_safe.py test --manifest-path rust/Cargo.toml --workspace --exclude tc-wasm --exclude xtask --locked --offline
python -B scripts/cargo_safe.py deny --manifest-path rust/Cargo.toml --locked --offline check
python -B -X utf8 scripts/generate_cbom.py --check

# 2. WASM Conformance (52/52 + 100/100 UTF-8 Stress) และ 3-Way Differential Parity (130/130 + Meta-Oracle 10/10)
node scripts/run_wasm_conformance.mjs
python -B -X utf8 scripts/diff_parity_v2.py --seed 20261229 --count 130

# 3. ชุดยูนิตเทสต์ฝั่ง Python LTS (386/386 ผ่านทั้ง Python 3.15 และ 3.14) + Conformance + Doctest 100% + Fuzzer
python -B -X utf8 -W error::EncodingWarning -m unittest discover -s tests
python -B scripts/run_conformance.py --check-hash --target-python
python -B scripts/build_ai_context.py --check
python -B -X utf8 -m thaicode doctest --show-coverage --min-coverage 100 docs/site/src/content/docs/
python -B scripts/fuzz_thaicode.py --seed 20261229 --iterations 500 --mode all

# 4. ชุดเกณฑ์วัด ThaiCode-Bench v2.1.0 (20/20 เทสต์ + แฮช 369 ไฟล์ + 120 โจทย์ + Negative Control 0/120)
python -B -m unittest discover -s benchmarks/thaicode-bench/tests
python -B benchmarks/thaicode-bench/harness/thc_bench.py --check-hash-only
python -B benchmarks/thaicode-bench/harness/thc_bench.py --negative-control --engine rust
```
