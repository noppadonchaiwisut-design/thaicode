# สัญญาอัจฉริยะ Deterministic WASM, การพิสูจน์เชิงรูปนัยการเงิน SMT/Linear Types, บัญชี Merkle/Double-Entry และกรอบกฎหมาย/ภาษีไทย (C5)

คู่มือปฏิบัติการระดับ Tier 2 นี้กลั่นข้อกำหนดเชิงวิศวกรรมและกฎหมายสำหรับชั้นการเงินและสัญญาอัจฉริยะ (Smart Contracts) ของ ThaiCode โดยเชื่อมโยงรันไทม์ `tc-wasm` และ `tc-decimal` เข้ากับระบบพิสูจน์เชิงรูปนัย `C1` (Formal Verification) เครื่องยนต์กฎภาษี `C2` และบัญชีแยกประเภทที่ตรวจสอบการปลอมแปลงได้ `C5` (Verifiable Ledger) บนหลักการผลลัพธ์แน่นอนทุกเครื่อง (Determinism) และความถูกต้องทางกฎหมายไทย

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน (Standard Rules & Parameters)

การออกแบบระบบการเงินที่เชื่อถือได้ต้องตรึงพารามิเตอร์ข้าม 4 แกนหลัก ตั้งแต่ระดับไบต์โค้ด WebAssembly ตัวแก้สมการตรรกะ โครงสร้างบัญชีแยกประเภท ไปจนถึงวันหมดอายุของมาตรการภาษีไทย

### 1.1 แกน Deterministic WASM และ `tc-decimal` (DR-SEC-C5-11)

รันไทม์สัญญาอัจฉริยะต้องกำจัดความไม่แน่นอนของฮาร์ดแวร์และป้องกันการโจมตีเวลาคอมไพล์ (Compile-Time / JIT Bomb) ด้วยการล็อกโปรไฟล์ `tc-wasm-det-v1` และแกนคำนวณ `tc-decimal`

| พารามิเตอร์ / ข้อกำหนด | ค่ามาตรฐานที่บังคับใช้ (Standard Thresholds) | หลักฐานอ้างอิงและข้อจำกัด |
| :--- | :--- | :--- |
| **ชุดคำสั่ง WASM (Feature Gate)** | อนุญาตเฉพาะ `Wasm 1.0 Core + sign-ext + mutable-globals`; ห้าม `f32`/`f64` (รวม `f32.load`), `SIMD`, `relaxed-simd`, `threads/atomics`, `gc`, `start` | กัน NaN ต่างกันระหว่าง x86 (`0xFFF8...`) กับ ARM (`0x7FF8...`) และกัน `serde-value` แอบสร้าง opcode ลอยตัว (`DR-SEC-C5-11`) |
| **เพดาน Anti-JIT-Bomb** | โมดูล <= 256 KB (compact <= 64 KB), body <= 192 KiB, blocks <= 5,000/fn และ 50,000/contract, params <= 64, types <= 1,024, stack <= 8,192 ไบต์, locals <= 1,000,000 และ <= `code_size / 2` | อิง NEAR PV 84–87 (`nearcore 2.14.0`) หลังพบสัญญาโจมตี 128 KB ทำให้ Cranelift ใช้เวลาคอมไพล์ ~7 วินาที เทียบ Winch/NearVM ~9 มิลลิวินาที (`DR-SEC-C5-11`) |
| **ตัวนับเชื้อเพลิง (Fuel Metering)** | `Stable Fuel Metering` 3 มิติ (`compute_fuel`, `io_proof_bytes`, `storage_bytes_deposit`) ปิด `memory_init_cow`; ห้ามใช้ `epoch_interruption` ในฉันทามติ (Consensus) | `epoch_interruption` ใช้เธรดนับเวลาจริงจึงไม่แน่นอน; Issue #4109 พบภาระ fuel 24–34% พร้อม interrupt (10–25% ไม่ interrupt) (`DR-SEC-C5-11`) |
| **หน่วยความจำและตาราง** | บังคับ `min == max` หรือจำกัด `memory.grow` คิด fuel เชิงเส้นต่อหน้า 64 KB; Wasm 3.0 DET (ก.ย. 2025) ยังปล่อย `grow` ไม่แน่นอน | ป้องกันผลลัพธ์ `memory.grow` สำเร็จหรือล้มเหลวต่างกันตาม RAM ของโฮสต์ (`DR-SEC-C5-11`) |
| **แกนตัวเลข `tc-decimal`** | `#![no_std]` ไร้ float; 128 บิต (`10^18` สูงสุด ~340.28 TOKEN ในหน่วย atto) และ 256 บิต (`(2^256 - 1) / 10^18`); บังคับ `overflow-checks = true` และระบุ `Rounding` ทุกจุดหาร | ถอดบทเรียน CWA-2024-002 (CVE-2024-58263) เรื่อง wrapping ใน `pow`/`MIN.neg()` และกฎปฏิเสธ build ที่ปิด `overflow-checks` ของ Soroban (`DR-SEC-C5-11`) |

### 1.2 แกนการพิสูจน์เชิงรูปนัย SMT, Linear Types และ Financial Invariants (DR-SEC-C5-12)

ระบบชนิดทรัพยากรเชิงเส้น (Linear / Resource Types) เพียงอย่างเดียวไม่สามารถจับข้อบกพร่องเชิงเลขคณิตหรือการเลื่อนบิตได้ ดังกรณีโจมตี Cetus บน Sui Move (22 พ.ค. 2025 เสียหาย ~223 ล้านดอลลาร์สหรัฐ ตาม Sui/Decrypt/Certora หรือ ~200 ล้านดอลลาร์สหรัฐ ตาม Belobog) และ Aftermath Finance (29 เม.ย. 2026 เสียหาย ~1.14 ล้านดอลลาร์สหรัฐ) จึงต้องซ้อนสถาปัตยกรรม `C1` เป็น 4 ชั้น

1. **ชั้นชนิดทรัพยากรและเลขคณิตปลอดภัย:** ใช้ 4 Abilities (`copy`, `drop`, `store`, `key`) และรูปแบบ "Hot Potato" (`Receipt` ที่ตัดทั้ง `drop` และ `store`) แต่ **ยกเว้น linearity ในโหมดข้อกำหนด (Specification Mode)** เพื่ออ้าง `old(...)` และ postcondition ได้ พร้อมห้าม silent bit-shift overflow (`<<`) และห้ามแปลง signed/unsigned โดยไม่ตรวจช่วงค่า (`DR-SEC-C5-12`)
2. **ชั้นเงื่อนไขคงที่ทางการเงิน (Financial Invariants):** รองรับ `requires`, `ensures`, `aborts_if`, `invariant`, `ghost` ที่บังคับ `init_state` คู่แม่แบบ `conserves_value`, `monotonic_share_price`, `no_lossy_shift`, `liquidation_improves_ltv` โดยผสาน Unbounded/Modular (DFCC/`stub_verified`/Boogie/Verus) กับ Bit-Precise Bounded (Kani/CBMC) และติดป้าย `Trusted Computing Base (TCB)` ให้ `axiom`/`assume` (`DR-SEC-C5-12`)
3. **ชั้นตรวจคุณภาพสเปกและตัวแก้ (Vacuity & Portfolio):** บังคับผ่าน `satisfy true` (Vacuity Gate) และ Mutation Testing (Gambit) ก่อนส่งเข้าพอร์ตโฟลิโอ Z3 (519,367 LOC C++), cvc5 (358,294 LOC C++) หรือ Sundance (26–38x เล็กกว่า, สร้างหลักฐาน eDRAT) (`DR-SEC-C5-12`)
4. **ชั้นบูรณาการ IDE (3-State Status):** แยกผลลัพธ์ใน LSP เป็น "พิสูจน์ผ่าน (Verified)" "พบข้อขัดแย้ง (Counterexample)" และ "หมดเวลา/ไม่ทราบผล (Timeout/Unknown)" ภายใต้ `rlimit` คงที่โดยห้ามซ่อน timeout (`DR-SEC-C5-12`)

### 1.3 แกนบัญชีแยกประเภท Merkle Logs, Double-Entry และ SQLite WAL (DR-SEC-C5-13)

การสร้างบัญชีที่ตรวจสอบการปลอมแปลงย้อนหลังได้ (Tamper-Evident Verifiable Ledger) ไม่ต้องใช้บล็อกเชนสาธารณะ แต่ใช้บันทึกแบบเพิ่มต่อท้าย (Append-Only Log) คู่กับระบบบัญชีคู่ (Double-Entry Accounting) และพยานลงนามภายนอก

| องค์ประกอบหลัก | ค่าพารามิเตอร์และเกณฑ์บังคับ | วัตถุประสงค์เชิงวิศวกรรม |
| :--- | :--- | :--- |
| **ต้นไม้เมอร์เคิลและพยาน** | IETF RFC 9162 (SHA-256, `0x00` leaf / `0x01` node, power-of-two split) + C2SP `tlog-tiles` v1.0.0 (256 รายการ/tile); ลงนาม `ed25519-dalek 3.0.0` (อนาคต `mosskeys-witness` / ML-DSA-44) + RFC 3161 TSA | กัน DBA แก้ประวัติย้อนหลังและการสร้างประวัติแยกสาย (Split-View / Equivocation) โดย verifier ต้องตรวจทุก tile ถึง root (`DR-SEC-C5-13`) |
| **บัญชีคู่ (Double-Entry)** | `tx_id: u128` + `idempotency_key`; โหมด SINGLE และ 2-phase (`PENDING`, `POST_PENDING`, `VOID_PENDING`); บังคับ `SUM(debit) == SUM(credit)` ต่อ `ledger_code`; เก็บเงินเป็น `i64` สตางค์ (สูงสุด 92,233,720,368,547,758.07 บาท) หรือ 16-byte BLOB | ถอดแบบ TigerBeetle; ห้าม `UPDATE`/`DELETE` บน `journal_txs` และ `journal_postings` (ใช้ insert-only triggers) (`DR-SEC-C5-13`) |
| **SQLite WAL & PDPA** | `sqlite_version() >= 3.51.3` (หรือ backport 3.44.6 / 3.50.7); ตาราง `STRICT`; `WAL`, `synchronous=FULL`, `foreign_keys=ON`; single-writer actor + Litestream DR; แยก `ledger.db` จาก `pii_vault.db` | รองรับ Crypto-Shredding / Tombstone ตาม PDPA มาตรา 33 และ 37(3) โดยไม่ทำลาย Merkle proof (`DR-SEC-C5-13`) |
| **ข้อความไทย & `tc-decimal`** | UTF-8 ล้วน (ห้าม NECTEC std620), ห้ามตัดกลางสระ/วรรณยุกต์ (`U+0E48`, `U+0E33`); `tc-decimal` ผ่าน `0.1+0.2==0.3`, ปฏิเสธทศนิยมเกินความแม่นยำ, รองรับ `HalfAwayFromZero`/`HalfEven`, ส่งออก JSON plain string | กันความเพี้ยนของ canonical hash จากการเข้ารหัสและปัดเศษเงียบ (`DR-SEC-C5-13`) |

### 1.4 แกนกรอบกฎหมายและภาษีสินทรัพย์ดิจิทัลไทย (DR-SEC-C5-14)

เครื่องยนต์กฎ `C2` และชั้นสัญญา `C5` ต้องยึดตารางกฎแบบผูกช่วงวันที่มีผลบังคับใช้ (Effective-Date Rule Table) ตามบทบัญญัติของ ก.ล.ต., ธปท., กรมสรรพากร และ ETDA

| หน่วยงาน / กฎหมาย | เลขมาตรา / ประกาศและช่วงเวลาบังคับใช้ | ข้อกำหนดปฏิบัติการสำหรับระบบ `C2` และ `C5` |
| :--- | :--- | :--- |
| **ก.ล.ต. (พ.ร.ก. สินทรัพย์ดิจิทัล)** | พ.ร.ก. พ.ศ. 2561 มาตรา 3 และฉบับที่ 2 พ.ศ. 2568; ประกาศ ก.ล.ต. ห้ามใช้ชำระค่าสินค้า/บริการ (มีผล 1 เม.ย. 2565) | ยังไม่มีข้อยกเว้นทางการสำหรับโอเพนซอร์ส/DeFi; ต้องติดป้าย `venue_type` และตรวจสถานะใบอนุญาต ก.ล.ต. ล่าสุด (`DR-SEC-C5-14`) |
| **ธปท. (พ.ร.บ. ระบบการชำระเงิน)** | พ.ร.บ. พ.ศ. 2560 มาตรา 16; ห้ามสนับสนุน Means of Payment (MOP) ทั่วไป (มี TouristDigiPay และ Programmable Payment Sandbox) | ห้ามทำระบบชำระเงินหรือรับฝากเงิน/คีย์แทนลูกค้าโดยไม่มีใบอนุญาตหรืออยู่นอก Sandbox (`DR-SEC-C5-14`) |
| **กรมสรรพากร (PIT & Loss Offset)** | กฎกระทรวง 380 (2565) และ 399 (2568 — ยกเว้นภาษีบุคคลธรรมดา 5 ปี: 1 ม.ค. 2568 – 31 ธ.ค. 2572 ผ่านผู้ประกอบธุรกิจมีใบอนุญาต ก.ล.ต.) | รองรับ `FIFO` และ `Moving Average Cost` ล็อกวิธีตลอดปีภาษี, กันยอดคงเหลือปลายปีออกจากรายได้, แบ่งตาราง 3 ยุค (`DR-SEC-C5-14`) |
| **กรมสรรพากร (WHT & ต่างประเทศ)** | พ.ร.ฎ. 789 (2567) มาตรา 40(4)(ซ) Investment Token; คำสั่ง ป.161/2566 และ ป.162/2566 | เปิดทางเลือกทางภาษี (Legal Tax Election) ระหว่าง Final Tax 15% กับรวมคำนวณ ภ.ง.ด.90 เครดิต WHT 15%; เพิ่ม `remittance_status_flag` (`DR-SEC-C5-14`) |
| **กรมสรรพากร (VAT) & ETDA** | พ.ร.ฎ. 744/745 (2565), 779 (2566), 788 (2567 ยกเว้น VAT Utility Token ถาวร), **พ.ร.ฎ. 799 (2568 ขยาย VAT 7% ถึง 30 ก.ย. 2569)**; ประกาศ ETDA/สรรพากร e-Tax | **ห้าม hardcode VAT 7%** ตั้งแต่วันที่ 1 ต.ค. 2569 เป็นต้นไป; ลายเซ็น Ed25519/Merkle ภายในไม่แทนที่ใบรับรอง CA ของ e-Tax Invoice (`DR-SEC-C5-13`, `DR-SEC-C5-14`) |

## 2. ตารางตัดสินใจสถาปัตยกรรม (Architectural Decision Table)

การเชื่อมประสาน `tc-wasm`, `tc-decimal`, `C1`, `C2` และ `C5` ต้องเลือกทางออกแบบที่รักษาความแน่นอนทางคณิตศาสตร์ คุมขนาดไบนารี และลดความเสี่ยงด้านกฎระเบียบควบคู่กัน

| มิติการตัดสินใจและโมดูลที่เชื่อมโยง | ทางเลือกหลักที่แนะนำ (Recommended) | ทางเลือกเปรียบเทียบ / เงื่อนไขเปลี่ยนผ่าน | ผลกระทบข้ามชั้น (`tc-wasm` / `tc-decimal` / `C1` / `C2` / `C5`) |
| :--- | :--- | :--- | :--- |
| **เอนจินรันไทม์ (`tc-wasm` + `C5`)** | `Wasmi 2.0` (Interpreter + `Stable Fuel Metering`) | `Wasmtime + Winch` (Single-Pass JIT) เมื่อผ่าน differential fuzzing เทียบ `Wasmi 2.0` | กัน JIT-bomb และ audit ง่าย; ห้ามใช้ Cranelift ตรงกับโค้ดไม่น่าเชื่อถือ (`DR-SEC-C5-11`) |
| **คณิตศาสตร์การเงิน (`tc-decimal` + `C1` + `C2`)** | Guest `#![no_std]` `TcDec128`/`TcDec256` (`checked_*`/`ensure_*` + explicit `Rounding`) | Host-delegated `u256_*`/`i256_*` เฉพาะเมื่อไบนารีเกินเพดาน compact 64 KB | ตรงสัญญาภาษีไทย `HalfAwayFromZero`/`HalfEven`, ป้องกัน CWA-2024-002 และพิสูจน์ `C1` ง่าย (`DR-SEC-C5-11`, `DR-SEC-C5-13`) |
| **การเข้าถึงซ้ำ (`tc-wasm` + `C5`)** | Actor Model / `SubMsg` + ordered reply (sequential ต่อสัญญา) | Synchronous Call + Default Reentrancy Lock (`allow_reentry`) | ตัด classic reentrancy จากราก แต่ต้องตรวจ error handler ของ `reply` และ cross-layer callback (`DR-SEC-C5-11`) |
| **กลไกพิสูจน์ (`C1` + `C5`)** | Hybrid: Linear Types (4 Abilities) + SMT Invariants (DFCC + Bounded BMC + Vacuity/Gambit) | Pure Linear Types หรือ Pure Bounded Model Checking อย่างเดียว | จับทั้งการโอนสินทรัพย์ซ้ำ/หาย และบั๊กเลขคณิต/bit-shift พร้อมส่งเคส Unknown ให้ Fuzzer (`DR-SEC-C5-12`) |
| **บัญชีแยกประเภท (`C5` + `tc-decimal` + `C2`)** | SQLite WAL (`>= 3.51.3`, `STRICT`, `FULL`) + Tiled Merkle (RFC 9162 / `tlog-tiles`) + Witness/TSA | TigerBeetle VSR (6 โหนดข้าม 3 คลาวด์) หรือ Public Blockchain เฉพาะปักหมุด root hash รายวัน | ต้นทุนต่ำ, ไม่ขัด PDPA (แยก `pii_vault.db`), รองรับรายงานภาษี `C2` (`DR-SEC-C5-13`) |
| **โครงสร้างกฎภาษี (`C2` + `C5`)** | Effective-Date Rule Table แยก 3 ยุค + บังคับ `metadata` ธุรกรรม + Legal Tax Election | กฎภาษีแบบ Hardcode หรือเชื่อม API ซื้อขายอัตโนมัติ | กันข้อผิดพลาดหลังหมดอายุ พ.ร.ฎ. 799 (30 ก.ย. 2569) และเลี่ยงขอบเขตธุรกิจที่ต้องขอใบอนุญาต (`DR-SEC-C5-14`) |

## 3. เช็กลิสต์การปฏิบัติตามกฎหมายและข้อห้ามเด็ดขาด (Compliance & Safety Guardrails)

การรักษาสถานะโครงการโอเพนซอร์สให้ปลอดภัยทั้งด้านวิศวกรรมและกฎหมายไทยต้องขีดเส้นแบ่งความรับผิดชอบของซอฟต์แวร์ออกจากกิจการที่ต้องขอใบอนุญาตอย่างชัดเจน

### 3.1 เส้นแบ่ง "ซอฟต์แวร์โอเพนซอร์ส" กับ "ธุรกิจสินทรัพย์ดิจิทัลที่ต้องขอใบอนุญาต" (`DR-SEC-C5-14`)

1. **ซอฟต์แวร์ฝั่งผู้ใช้ (Client-Side OSS):** การเผยแพร่คอมไพเลอร์ `tc-decimal` หรือเครื่องยนต์จำลองภาษี `C2` ไม่เข้าองค์ประกอบธุรกิจตามมาตรา 3 แห่ง พ.ร.ก. 2561 และมาตรา 16 แห่ง พ.ร.บ. 2560 ตราบใดที่ (ก) ไม่จับคู่หรือหาคู่สัญญาแลกเปลี่ยน (ข) ไม่รับฝากคีย์หรือเงินลูกค้า (ค) ไม่เก็บค่าธรรมเนียมจากมูลค่าธุรกรรมเป็นทางค้าปกติ และ (ง) ไม่เชื่อมต่อหรือจูงใจให้ใช้แพลตฟอร์มไร้ใบอนุญาตในไทย
2. **กิจการที่ต้องขอใบอนุญาตหรือเข้า Sandbox:** การขยายเป็น Hosted SaaS Transaction Relayer, Smart Contract Escrow รับ-จ่ายเงินบาทจริง หรือระบบสนับสนุน MOP ทั่วไป มีความเสี่ยงผิดกฎหมายฐานประกอบธุรกิจโดยไม่ได้รับอนุญาตหรือผู้สนับสนุน

### 3.2 เช็กลิสต์ตรวจรับอัตโนมัติและกำกับดูแล (Compliance & Verification Checklist)

1. **รันไทม์และคอมไพเลอร์ (`DR-SEC-C5-11`):** รัน `tc-wasm-check` (`wasmparser`) ปฏิเสธ `f32`/`f64`/SIMD/threads, ตรวจ whitelist `tc_env`, ตรวจเพดาน Anti-JIT-Bomb, บังคับ `overflow-checks = true` และรัน `wasm-validate` ใน CI
2. **การพิสูจน์เชิงรูปนัย (`DR-SEC-C5-12`):** รัน Vacuity Gate (`satisfy true`) และ Mutation Testing (Gambit), ตรวจป้าย TCB บนทุก `axiom`/`assume` และแยกสถานะ 3 ระดับใน LSP
3. **ความสมบูรณ์บัญชี (`DR-SEC-C5-13`):** ตรวจ `sqlite_version() >= 3.51.3`, ทดสอบ `tc-decimal` 6 ข้อ (รวม `0.1+0.2==0.3` และห้าม `"1E-7"`), ทดสอบ crypto-shredding บน `pii_vault.db` แล้วยังตรวจ Merkle proof ของ `ledger.db` ผ่าน, ตรวจทุก tile ถึง root และซ้อมกู้คืน Litestream WAL รายเดือน
4. **กฎหมายและภาษี (`DR-SEC-C5-14`):** บังคับกรอก `taxpayer_type`, `asset_class`, `income_type`, `venue_type`, `tx_timestamp_th`, ให้ผู้ใช้ระบุหลักฐาน `gas_fee_treatment`/`fx_rate_source`/`cost_pool_scope`/`remittance_status_flag` พร้อมป้ายเตือนช่องว่างข้อมูล และตรวจใบอนุญาต ก.ล.ต. ล่าสุด

### 3.3 ข้อห้ามเด็ดขาด (Absolute Guardrails)

* **ห้ามใช้ `f32`/`f64` หรือ SQLite `REAL`:** ห้ามผ่านจุดทศนิยมลอยตัว, ห้ามใช้ `serde-value`, และห้ามตัดเศษหรือปัดเศษเงียบเมื่อรับข้อความเกินความแม่นยำ (`DR-SEC-C5-11`, `DR-SEC-C5-13`)
* **ห้ามเปิดช่อง Reentrancy และก๊าซตกหล่น:** ห้ามเปิด reentrancy โดยปริยาย, ห้ามมี host call ไร้ fuel, ห้ามคืน fuel เมื่อ sub-call panic, และห้ามปล่อย guest RNG หรือ `epoch_interruption` เข้าสู่ฉันทามติ (`DR-SEC-C5-11`)
* **ห้ามแก้บัญชีหรือละเลยอักขระไทย:** ห้ามใช้ `UPDATE`/`DELETE` บน `journal_txs`/`journal_postings`, ห้ามใช้ NECTEC std620, และห้ามตัดสตริงกลางสระ/วรรณยุกต์ (`U+0E48`, `U+0E33`) ก่อนทำ canonical hash (`DR-SEC-C5-13`)
* **ห้าม Hardcode ภาษีหรือทำระบบหลบเลี่ยง:** ห้าม hardcode VAT 7% ตั้งแต่วันที่ 1 ต.ค. 2569, ห้ามมีตรรกะแนะนำการหลบเลี่ยงภาษี, และห้ามใช้แฮช Ed25519/Merkle แทนใบรับรอง CA ของ e-Tax Invoice (`DR-SEC-C5-13`, `DR-SEC-C5-14`)

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป ([Information Gap] / [UNVERIFIED — DROP])

ทีมวิศวกรและฝ่ายกฎหมายต้องตรวจสอบข้อเท็จจริงเพิ่มเติมในรายการช่องว่างข้อมูลต่อไปนี้ก่อนนำระบบขึ้นใช้งานจริงในระดับการผลิต

* **ซอร์สโค้ดและสเปกภายใน ThaiCode (`DR-SEC-C5-11`, `DR-SEC-C5-12`, `DR-SEC-C5-13`):** ไม่พบเอกสารสเปก ซอร์สโค้ด หรือไลเซนส์สาธารณะของ `tc-wasm`, `tc-decimal` และรอยต่อ `C1`–`C5` (รวมถึงผลวัด `talc` vs `dlmalloc` vs `lol_alloc` และเบนช์มาร์กอิสระ Wasmi 2.0 vs Wasmtime+Winch บนภาระงานการเงินชุดเดียวกัน)
* **พารามิเตอร์รันไทม์ภายนอกและ VRF (`DR-SEC-C5-11`):** เพดาน 64 KB ของ Soroban มาจากเครต `stellar-zk` และ Arbitrum Stylus ขัดแย้งระหว่าง 96 KB กับ 128–256 KB; ยังไม่พบสเปกภายใน `finite-wasm`, รายละเอียด `CWA-2024-006`/`007`, สถานะ production ของ ink! v6 / PolkaVM ปลายปี 2026 และสเปก VRF สำหรับ `tc-wasm-det-v1`
* **งานวิจัยเครื่องมือพิสูจน์ (`DR-SEC-C5-12`):** ขาดข้อที่ 5 ในบทความ Sui Move ของ Certora (Typus Finance), หลักฐานความเข้ากันของ Aptos Move Prover กับ Move 2, Controlled Human-Factors Study ของ IDE counterexample/caching และสถิติ Vacuous Spec จากเครื่องมือ LLM อย่าง Certora AutoProver หรือ DafnyPro
* **ตัวบทกฎหมายเต็มและภาษีนิติบุคคล (`DR-SEC-C5-14`):** ยังไม่มีประกาศยกเว้นทางการสำหรับโอเพนซอร์ส/DeFi; ขาดตัวบท PDF เต็มของกฎกระทรวง 380/399, พ.ร.ก. ฉบับที่ 2 พ.ศ. 2568 และขอบเขตตลาดแรก/ตลาดรองใน พ.ร.ฎ. 779; ขาดเกณฑ์ภาษีนิติบุคคล, `gas fee`, `fx_rate`, และยังไม่มีประกาศขยายเวลา VAT 7% ฉบับใหม่หลัง พ.ร.ฎ. 799 สิ้นสุด 30 ก.ย. 2569 (**[UNVERIFIED — DROP]** สำหรับการอ้างอัตรา VAT 7% หลังวันดังกล่าวโดยไม่มีประกาศใหม่รองรับ)
