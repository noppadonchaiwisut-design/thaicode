# ThaiCode v2.0.0: คู่มือปฏิบัติการความสมมูล, ความปลอดภัย, สมรรถนะ, การปล่อยรุ่น และการเปลี่ยนผ่าน Python สู่ Rust

คู่มือปฏิบัติการระดับ Tier 2 นี้กลั่นข้อกำหนดเชิงสถาปัตยกรรมสำหรับ `thaicode-rs` v2.0.0 จากชุดเอกสารวิจัย `DR-V200-04`, `DR-V200-05`, `DR-V200-10`, `DR-V200-11`, `DR-V200-12`, `DR-V200-13`, `DR-V200-16`, `DR-V200-18` และ `verified-invariants-core-and-unicode.md` เพื่อใช้เป็นเกณฑ์ตัดสินใจและตรวจรับอัตโนมัติก่อนถอดรันไทม์ Python v1.x

## 1. ตารางตัดสินใจทางสถาปัตยกรรม (Architectural Decision Matrix)

ตารางด้านล่างสรุปคำตัดสินหลักใน 6 แกนวิศวกรรมของ `thaicode-rs` v2.0.0 พร้อมทางเลือกที่ตัดออกและไฟล์อ้างอิงที่มา

| แกนสถาปัตยกรรม | คำตัดสินที่แนะนำสำหรับ v2.0.0 | ทางเลือกที่ปฏิเสธ / ข้อแลกเปลี่ยน | ไฟล์ที่มา |
| :--- | :--- | :--- | :--- |
| กลไกเทียบความสมมูล (Differential Harness) | ใช้ Python v1.x เป็นตัวเปรียบเทียบอ้างอิง (Reference Oracle) เทียบกับ `thaicode-rs` ผ่านกรอบข้อมูล JSON แบบกำหนดชนิด (Typed Canonical JSON Envelope); สร้างเคสด้วยตัวสร้างตามไวยากรณ์ (60%) + กลายพันธุ์แบบ LangFuzz (25%) + ขอบเขตบังคับ (15%) และย่อด้วย Choice-Sequence + Perses PNF | ปฏิเสธการเทียบ `stdout`/Regex ดิบ (กลบ `จริง != 1` และ `Decimal` scale) และปฏิเสธ `ddmin` รายบรรทัด (`O(n^2)`) | (`DR-V200-04`) |
| การจำกัดทรัพยากรและสิทธิ์ (Sandbox, Fuel & Capability) | ใช้แบบผสม: การหักเชื้อเพลิงใน VM (Deterministic Fuel Metering) + ตัวจับเวลาภายนอก/Worker Terminate; หน่วยความจำแบบ 3 ชั้น (VM Budget + `GlobalAlloc` ไม่ unwind + Job Object/WASM `memory.grow` Cap); สิทธิ์แบบปฏิเสธโดยปริยาย (Deny-by-Default) และเปิดไฟล์ผ่าน Handle (`cap-std` + `FILE_FLAG_OPEN_REPARSE_POINT`) | ปฏิเสธการตรวจพาธด้วยสตริง (`canonicalize()` แล้ว `open()`) เพราะเสี่ยง TOCTOU และปฏิเสธ `GlobalAlloc` เดี่ยวๆ เพราะ `abort()` จับไม่ได้ | (`DR-V200-05`) |
| การแพ็กเกจบน Windows MSVC (Release Profile) | ใช้ Rust สายเสถียร: `opt-level = "s"`, `lto = "fat"`, `codegen-units = 1`, `strip = "symbols"`, `trim-paths = "object"` (Rust 1.101.0+), `+crt-static` (`/MT`), `cargo-auditable` (`.dep-v0` < 4 KB), `/Brepro`, `/PDBALTPATH` และบีบอัดด้วย Inno Setup LZMA2 โดยไม่ใช้ UPX | ปฏิเสธ UPX (เสี่ยง Defender/Exploit Guard), ปฏิเสธ `-Z build-std` (ผูก nightly) และปฏิเสธ `-crt-static` (พึ่ง `VCRUNTIME140.dll`) | (`DR-V200-10`) |
| คลังแพ็กเกจและความปลอดภัยห่วงโซ่อุปทาน (Registry & Supply Chain) | แยกแหล่งความจริงบน Git (PR-based) เสิร์ฟดัชนีสถิต (Static Sparse Index) บน GitHub Pages (`Cache-Control: must-revalidate`) คู่กับไฟล์ `.thc` บน GitHub Immutable Releases; ลงนามแยกชั้น: Minisign ออฟไลน์สำหรับ `thc` และ PEP 740-style Sigstore Attestations (`cosign` v3.1+ / Rekor v2) สำหรับแพ็กเกจ; `thaicode.lock` แบบ PEP 751 และ SBOM CycloneDX 1.7 (ECMA-424) / SPDX 3.0.1 | ห้ามวางไฟล์ `.thc` บน GitHub Pages (เสี่ยงชนเพดาน 100 GB/เดือน); บังคับชื่อแพ็กเกจเป็น ASCII ตัวพิมพ์เล็ก `[a-z0-9_-]` + `@namespace` แทนชื่อไทยตรงๆ เพื่อตัด Homoglyph | (`DR-V200-16`) |
| ไปป์ไลน์ปล่อยรุ่นข้ามแพลตฟอร์ม (Cross-Platform Release) | ใช้ `release-plz` (v0.4.3) + `cargo-dist` (v0.34.0) (หรือ `GoReleaser` v2.20 โหมดรับไบนารี pre-built) บน Native Runners 5 เป้าหมาย: Windows x64/ARM64 (`msvc`), macOS ARM64/Intel (แยก `tar.gz` ก่อนขยายสู่ Universal/Notarization), Linux `x86_64` Static `musl` 1.2.5 และ `aarch64` `gnu`; เปิด `crates.io` Trusted Publishing (OIDC) และ `SignPath Foundation` (Windows OSS ฟรี) | ห้าม cross-compile Windows MSVC หรือ macOS SDK นอกเครื่อง Apple (ผิดสัญญา Apple SDK 2.2.A); ระวัง `cargo-zigbuild` ชน `rusqlite` bundled | (`DR-V200-18`) |
| แผนเปลี่ยนผ่านสองเอนจิน (Dual-Engine Transition) | ใช้สถาปัตยกรรมลูกผสม 3 ชั้น: Opt-in Canary Channel (`alpha`/`beta`/`rc`) + ไบนารีคู่ขนาน (`thaicode-v1-py` / `thaicode-v2-rs`) + ตัวครอบเดียว (`thaicode`) ที่รองรับสลับ `--engine` และย้อนกลับใน 1 คำสั่ง (`thaicode engine pin python`) | ปฏิเสธ Big-Bang Cutover เพราะ WinGet 1.29.380 ไม่มี `--allow-downgrade` และเสี่ยงกระทบระบบนิเวศผู้ใช้พร้อมกัน | (`DR-V200-13`) |

## 2. เกณฑ์ตรวจความสมมูล, ตัวชี้วัดสมรรถนะ และเช็กลิสต์ความปลอดภัย Embedded Rust VM

การรับรองความถูกต้องและเสถียรภาพของ `thaicode-rs` ต้องผ่านประตูตรวจสอบทั้ง 3 มิติพร้อมกัน โดยไม่อนุญาตให้ลดเกณฑ์ความถูกต้องเพื่อแลกกับความเร็ว

### 2.1 เกณฑ์ตรวจความสมมูลและขอบเขตบังคับ (`DR-V200-04`, `verified-invariants-core-and-unicode.md`)

ตัวเปรียบเทียบความสมมูล (Equivalence Oracle) ต้องตรวจสอบทั้งความถูกต้องของค่าตัวเลข, โครงสร้างข้อมูล, และกฎภาษาไทยระดับไบต์ดังนี้

- **ความเท่าเทียมของตัวเลขและตรรกะ:** คงเครื่องหมาย `-0.0` กับ `+0.0` และ `±inf`, ยุบ `NaN` เป็นแท็กเดียวในคีย์เปรียบเทียบ, เข้ารหัส `int`/`Decimal` เป็นสตริงใน JSON, ตรวจ `Decimal(prec=28)` (`ROUND_HALF_EVEN`, `Emin=-999999`, `Emax=999999`, `clamp=0`) และยืนยัน `จริง != 1` ข้ามชนิดข้อมูล
- **โครงสร้างข้อมูลและสโคป:** `ThaiDict` ต้องรักษาลำดับการแทรก (ordered array) และตรวจ `_mutation_version` (รวมถึง no-op mutation); `ForStmt` ต้องแยกสโคป 2 เฟรมต่อรอบเมื่อมี Closure จับตัวแปร; การเทียบกราฟวนรอบ (D-10) ต้องใช้ Bisimulation ด้วย DFS pre-order ID (`@0`, `@1`) ไม่ใช้ Graph Isomorphism
- **กฎ Unicode และ Diagnostic:** ตรวจลำดับ **WTT 2.0 Level 2 บนสตริงดิบก่อนเรียก `NFC`** เสมอ (ห้ามใช้ `NFKC`), แยก `col` (code point) กับ `display_col` (ความกว้างสายตา `Mn/Me = 0`, `U+0E33 = 1`), ชดเชย UTF-8 BOM ใน `compute_span_json()`, ตรวจ `phase` ภายใต้ D-16 และป้องกัน side-effect ก่อนรันในเคส Parse/Resolution Error

### 2.2 ตัวชี้วัดสมรรถนะและประตู CI (`DR-V200-11`)

การวัดผลต้องแยกต้นทุนการเปิดโปรเซสออกจากความเร็วของ VM และใช้เกณฑ์สถิติที่ทนต่อสัญญาณรบกวนบน Shared Runner

- **การแยกช่วงเวลา 5 ระยะ (5-Phase Execution Envelope):** แยกวัด `T_spawn`, `T_load` (แยก Cold Compile `.wasm` ออกจาก Warm `.cwasm`), `T_compile`, `T_exec` และ `T_io` บน 7 เวิร์กโหลด (Thai Lexer/WTT 2.0, `dict/list`+GC, `Decimal(prec=28)`, JSON, SQLite `:memory:` vs file, HTTP k6/wrk และ Cold-start); **ห้ามเฉลี่ยรวมข้ามเวิร์กโหลด**
- **ประตูถดถอย 3 ชั้น (3-Tier CI Gates):** Tier 1 (ทุก PR บน Linux) ใช้ `gungraun` (นับ instruction/DHAT) + `divan` (`--test`); Tier 2 (Merge/Nightly) รัน Paired A/B สลับลำดับบนเครื่องเดียวกันด้วย `criterion`/`hyperfine` (`schema_version: 2`) / `k6` (ขอบเขตอ้างอิง Bencher 20% สำหรับ Shared CI); Tier 3 (Bare-Metal ก่อนปล่อย) ขอบเขตอ้างอิง 5% และเก็บหน่วยความจำ Windows ทั้ง `PeakWorkingSetSize` และ `PeakPagefileUsage`
- **โปรโตคอลกักกันความผันผวน (Quarantine Protocol):** ห้าม blind retry-until-green; ย้ายเข้า `noisy_quarantine` (TTL 14 วัน) ได้เฉพาะเมื่อ `gungraun` instruction count และ `alloc_count` คงที่

### 2.3 เช็กลิสต์ความปลอดภัย Embedded Rust VM และ Exit Code Mapping (`DR-V200-12`, `DR-V200-05`, `DR-V200-10`)

ระบบป้องกันภัยต้องทำงานแบบปิดพลาดโดยค่าเริ่มต้น (Fail-Closed) ทั้งในระดับคอมไพเลอร์, ขีดจำกัดรันไทม์, ห่วงโซ่อุปทาน และสัญญา Exit Code

- **ความปลอดภัยหน่วยความจำและ Lint:** บังคับ `#![forbid(unsafe_code)]` ในแกนกลาง, `lints.workspace = true` ในทุก crate สมาชิก, `overflow-checks = true` ใน `[profile.release]`, `clippy::arithmetic_side_effects = "deny"` และห้ามใช้ `debug_assert!` ตรวจข้อมูลภายนอก; ใช้ `panic = "unwind"` สำหรับขอบเขต `LSP`/`.wasm` และใช้ `panic = "abort"` ได้เฉพาะไบนารี CLI เดี่ยว (`thc.exe`) ที่ยืนยันแล้วว่าไม่พึ่ง `catch_unwind`
- **ขีดจำกัด Fail-Closed (`SecurityLimitsConfig`):** ห้ามตีความ `0` เป็นไม่จำกัด, ปิด `archive = None` เป็นค่าเริ่มต้น, ตั้ง `max_json_depth = 32` (LSP/WASM) / `64` (CLI) ด้วย iterative pre-scan ก่อน `serde_json`, ตรวจ `checked_add(a.len(), b.len()) <= max_string_bytes` ก่อนต่อสตริง, คง `HashMap` (SipHash), ใช้ `regex >= 1.5.5` และจำกัด `max_bigint_bits`/`max_decimal_exp` ก่อนจองหน่วยความจำ
- **ห่วงโซ่อุปทานและการสุ่มทดสอบ:** รัน `cargo deny check --locked` (`yanked = "deny"`, `unmaintained = "all"`), อัปเดต `rusqlite >= 0.41` (ปิด RUSTSEC-2026-0459), และรัน `cargo-fuzz` + `arbitrary` 4 เป้าหมายบน Linux/WSL2
- **การแมป Exit Code เข้า CLI Contract v1.0:** คืน `0` (ปกติ), `64` (Flag ผิด), `65` (พาธ `..`/ADS/Device Name/AST depth/Syntax), `66` (ไม่พบอินพุตใต้ preopen root), `70` (ละเมิด `--allow-*`/VM depth/Heap budget), `71` (TOCTOU reparse/Job Object/OS error), `101` (Panic ที่ boundary) และ `124` (VM Fuel หมด หรือ Wall-Clock/Worker Timeout)

## 3. เช็กลิสต์ตรวจรับก่อนถอดนั่งร้าน Python และข้อห้ามเด็ดขาด (Parity Gates, Rollback & Guardrails)

### 3.1 ประตูเข้า-ออกและแผนซ้อม Rollback (`DR-V200-13`, `DR-V200-10`)

การสลับสถานะจาก Release Candidate สู่ GA และแผนปลดระวาง Python v1.x LTS ต้องผ่านเกณฑ์เชิงปริมาณและการซ้อมกู้คืนจริงครบทุกข้อ

- **ชุดรับรองฐาน 100% (Baseline Parity):** `thaicode-v2-rs` บน commit เดียวกับแท็กปล่อยรุ่นต้องผ่าน Unit 305/305, Conformance 52/52, Family 07 55/55 (79/79 เคส), Fuzz 300/300 และ 3-Way Oracle 5 130/130 (0 divergences) พร้อม Meta-Oracle Self-Test (ฉีด fault 10 กรณีต้องจับได้ 10/10)
- **เกณฑ์ Canary และ RC → GA:** รอบ Beta ต้องผ่าน ≥ 500 shadow invocations; รอบ RC ต้องผ่าน Reverse Shadow ≥ 2,000 invocations, 0 P0/P1 ค้าง ≥ 14 วัน, ผ่าน Windows `PYTHONUTF8=0`/BOM, ทดสอบอัปเกรดทับ Inno Setup v1.0.2 (20 ไฟล์) → v2.0.0 โดยไม่เหลือ `_internal`/`*.pyd` ตกค้าง และตรวจ Reproducible Hash 2 รอบต่างพาธ/เวลาตรงกัน
- **Game Day 1-Command Rollback:** ซ้อมสลับกลับภายใน < 60 วินาทีด้วย `thaicode engine pin python` (และ < 1 วินาทีผ่าน `THAICODE_ENGINE=python`), ทดสอบ Bypass ผ่าน `thaicode-v1-py` และตรวจ SHA-256 ของฐานข้อมูล SQLite หลัง Rollback; คง v1.x LTS (รับเฉพาะ security/P0) เป็นเวลา 6–12 เดือนหลัง GA ก่อนถอดตัวครอบ

### 3.2 ข้อห้ามเด็ดขาด (Strict Guardrails)

ข้อห้ามต่อไปนี้เป็นกฎเหล็กที่ห้ามละเมิดในทุกสภาพแวดล้อมการพัฒนาและ CI/CD

- **ห้ามใช้ NFKC/NFKD** บนตัวระบุหรือสตริงภาษาไทยใน Lexer/Oracle และ **ห้ามทำ NFC ก่อน WTT 2.0**
- **ห้ามใช้ `rust_decimal`** เป็นแกนหลักของ `Decimal(prec=28)` (ตันที่ 96 บิต ขาด `ROUND_05UP` และ `Emin/Emax`)
- **ห้ามใช้ UPX** บีบอัด `thc.exe` และ **ห้ามแนะนำให้ผู้ใช้ปิด Windows SmartScreen หรือ macOS Gatekeeper ทั้งเครื่อง**
- **ห้ามวางไฟล์ `.thc` บน GitHub Pages**, **ห้ามใช้ `--offline` ใน `cargo deny` Release Gate**, และ **ห้ามใช้ Tag ลอยใน GitHub Actions** (ต้องปักหมุด Full Commit SHA)
- **ห้ามใช้ `cargo-zigbuild` กับ Apple SDK นอกเครื่อง Apple** และ **ห้ามรัน `PeakJobMemoryUsed <= JobMemoryLimit` เป็น assertion** ในเทสต์ Windows Job Object

## 4. จุดที่ต้นฉบับขัดแย้งหรือไม่มีข้อสรุป ([Information Gap] / [UNVERIFIED — DROP])

รายการต่อไปนี้เป็นช่องว่างข้อมูลที่ยังไม่มีหลักฐานยืนยันครบถ้วนในแหล่งข้อมูลรอบนี้ ซึ่งต้องตรวจยืนยันก่อนตรึงสเปกขั้นสุดท้าย

- **ขาดไฟล์ต้นฉบับในสมุดโน้ต:** ไม่พบไฟล์ `02-thaicode-cli-contract-spec-v1.0.md` ในคลังข้อมูล จึงอ้างอิงชุดรหัสออก 8 ค่า (`0, 64, 65, 66, 70, 71, 101, 124`) ผ่านการอ้างอิงข้ามไฟล์ใน `DR-V200-05` เท่านั้น
- **ตัวเลขสมรรถนะและขนาดไบนารี (`[PENDING BENCHMARK RUN]` / `[TBD BY OWNER]`):** ยังไม่มีผลวัดจริงของ `thaicode-rs` เทียบ Python (อัตราส่วนเวลา `t_py/t_rs`, ขนาด `thc.exe` MSVC, `memory_peak_resident` บน Windows ของ `hyperfine` 2.0-alpha และผล `overflow-checks = true` overhead) (`DR-V200-04`, `DR-V200-10`, `DR-V200-11`, `DR-V200-12`)
- **กฎภาษาและ Unicode ฉบับเต็ม:** ยังไม่มีตาราง `CP(a,b)` ฉบับเต็มของ WTT 2.0 / TIS 1566, ค่า `max_combining_marks` จาก UAX #15, ฐานข้อมูล Thai Homoglyphs (UTS #39) สำหรับชื่อแพ็กเกจ, และกติกา `_mutation_version` กรณี no-op mutation (`DR-V200-04`, `DR-V200-12`, `DR-V200-16`)
- **นโยบายและระบบนิเวศภายนอกที่ขัดแย้งหรือรอตรวจ:** ข้อมูลช่องทางส่งทบทวน SmartScreen แบบ manual ขัดแย้งกันระหว่าง Microsoft Q&A กับบล็อก ToDesktop; สิทธิ์ประเทศไทยใน Azure Artifact Signing ยังไม่รองรับ Public Trust; รายละเอียด breaking changes ของ Rust 1.93 `musl 1.2.5`, สถานะ Azure signing สำหรับ ARM64 Windows บน `cargo-dist` v0.34.0, และค่า `max_bigint_bits`/`max_decimal_exp` ระดับมาตรฐานยังไม่มีข้อยืนยัน (`DR-V200-12`, `DR-V200-18`)
