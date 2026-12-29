# Design by Contract และการฝังตัวแก้ตรรกะ SMT (Z3/CVC5/Rust Solver) บน Windows MSVC และ WASM

คู่มือปฏิบัติการฉบับนี้กลั่นข้อกำหนดสำหรับการผสานสัญญาโปรแกรม (Design by Contract: DbC) และการฝังตัวแก้ตรรกะ (SMT/SAT Solvers) ลงใน `thc.exe` (Windows MSVC `+crt-static`) และ `.wasm` จากเอกสาร `DR-V21-11-สัญญาโปรแกรม-และการพิสูจน์-SMT.md` และ `DR-V21-S1-05-การฝัง-SMT-น้ำหนักเบาใน-Rust-และ-WASM.md` เท่านั้น

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน (Core Invariants & Standard Parameters)

สถาปัตยกรรม DbC และ SMT ของ ThaiCode ยึดหลักการทำงานแบบสมัครใจ (Opt-in) แยกโปรเซสตัวแก้ตรรกะออกจากแกนภาษา และรายงานผลอย่างซื่อสัตย์ต่อหลักฐานเพื่อป้องกันการตีความผลหมดเวลาเป็นความปลอดภัย

*   **สถาปัตยกรรม DbC 4 ระดับ (Opt-in Tiered Verification) (DR-V21-11):** โหมดเริ่มต้นเป็น `Tier 0` (`--contracts=off`) ไร้ภาระรันไทม์และไม่ต้องติดตั้ง Z3/cvc5; `Tier 1` ตรวจ `requires` / `ensures` / `invariant` ขณะรัน; **`Tier 2` (จุดคุ้มค่าที่สุด: Sweet Spot)** แปลงส่วนโค้ดที่ตัดสินได้ (Decidable Fragment) เป็น `SMT-LIB v2.7` แบบแยกโปรเซสร่วมกับการค้นหาเชิงสัญลักษณ์/คอนโคลิก (Symbolic/Concolic Search); `Tier 3` ส่งโมดูลวิกฤตออกไปยัง Lean 4 หรือ Dafny Sidecar
*   **การรายงานผล 4 สถานะ (4-Status Honest Reporting) (DR-V21-11):** แยกขาดระหว่าง `Proved`, `Concrete Native Witness` (ต้องรันซ้ำตัวอย่างแย้งใน `Tier 1` สำเร็จก่อนรายงาน), `Inconclusive` (หมดเวลา/ไม่สมบูรณ์) และ `Unsupported`
*   **ขอบเขตที่ยอมรับใน Tier 2 (Admitted Fragment) (DR-V21-11):** ยอมรับเฉพาะ `QF_LIA`, `QF_BV`, ขอบเขตลิสต์ (List Bounds) และ **Fixed-Scale Decimal** (เข้ารหัสเป็น `Int` คูณ $10^k$ นอก SMT ห้ามใช้ทฤษฎี IEEE 754 `FloatingPoint`); สำหรับสตริงยอมรับเฉพาะ `code_point_len` / `utf8_byte_len` (`QF_SLIA`) ส่วน Dynamic-Scale Decimal GDA, `grapheme_len`, NFC/NFD และเลขไทย `๐–๙` ให้ส่งตรวจ `Tier 1` เท่านั้น
*   **การแยกพอร์ตโฟลิโอและเพดานเวลา DbC (DR-V21-11):** แยกพิสูจน์ทีละเงื่อนไข (`{:isolate_assertions}`), ตั้ง Hard Wall-Clock Timeout **2 วินาที** ต่อเงื่อนไข (ตั้งเป้ามัธยฐาน $< 2$ วินาทีต่อฟังก์ชัน), ทดสอบความแปรปรวนข้าม 3–5 seeds ใน CI (อ้างอิงตัวอย่าง Dafny เกณฑ์ความแปรปรวน 0.20)
*   **เกณฑ์กันสเปก AI หลอกตัวเอง (AI Spec Guardrails) (DR-V21-11):** ล็อกแฮช AST ของฟังก์ชันต้นฉบับ (กันกรณีแอบแก้โค้ด 5.6% ใน Spec-Harness), บังคับ `ensures` ที่ไม่เป็น `true` คงที่และ `requires` ที่เป็นไปได้ (กันกรณีไร้ `ensures` 22.7% และผ่าน `PostHarness@0.75` เพียง 35.6%), ตรวจ `PASSall` / `REJECTall` และจำกัดลูปซ่อมไม่เกิน **3–5 รอบ**
*   **แนวทางฝังตัวแก้ตรรกะหลัก (DR-V21-S1-05):** บน `thc.exe` ใช้ **Z3 แบบแยกโปรเซส (Subprocess SMT-LIB2)** ผ่าน `rsmt2` / `smtlib` คู่กับ Windows Job Objects และ `rlimit`; บน `wasm32-unknown-unknown` (ไร้ COOP/COEP) ใช้ `batsat` (SAT) หรือติดตาม `oxiz v0.3.4` (ระดับทดลอง — ผ่านเทียบ Z3 `170/170` แต่ยังพบแก้บั๊ก Soundness ในปี 2026); บนเว็บที่มี COOP/COEP ใช้ `z3-solver` (npm) หรือ `cvc5 WASM` ใน Web Worker

## 2. ตารางตัดสินใจและขั้นตอนปฏิบัติงาน (Decision Tables & Workflow)

### 2.1 เปรียบเทียบขนาดไบนารี MSVC `+crt-static`, WASM และสัญญาอนุญาต (DR-V21-S1-05)

การเลือกตัวแก้ตรรกะต้องชั่งน้ำหนักระหว่างความพร้อมของทูลเชน MSVC (`/MT`), การรองรับเป้าหมาย WASM โดยตรง และความเข้ากันได้กับสัญญาอนุญาต `MIT / Apache-2.0` ของ `thc.exe`

| ตัวเลือก / แพ็กเกจ | ขนาดที่ปรากฏในหลักฐาน (ไม่ใช่ผลวัดไบนารีจริง) | Windows MSVC (`+crt-static`) | WASM (`wasm32-unknown-unknown` / Emscripten) | สัญญาอนุญาตและข้อจำกัดสำคัญ |
| :--- | :--- | :--- | :--- | :--- |
| **Z3 (`z3-sys v0.14.2`)** | `96.5 KiB`, `4.5K SLoC` (`z3-sys`); `z3-solver PyPI`: `win_amd64.whl` `55.4 MB` (v4.10.2.0) | รองรับผ่าน `vendored` (`z3-src`, C++20 + CMake + Python) แต่ต้องตรวจการส่งต่อ `/MT` | ไม่รองรับ `unknown-unknown`; รองรับ Emscripten (`z3-solver` npm, ต้องมี COOP/COEP + `SharedArrayBuffer`) | **MIT** ไร้ GMP; ระวังเลข enum เปลี่ยนข้ามรุ่น (ขั้นต่ำ Z3 4.13.3); JS API ไม่ครบทุกฟีเจอร์ |
| **CVC5 (`cvc5-rs v0.6` / CLI)** | `cvc5-default.zip` `17.6 MB`, `cvc5-inc.zip` `14.7 MB`; `cvc5-Wasm.zip` `5.27 MB` | **ไม่รองรับ MSVC** (ใช้ MSYS2/MinGW-w64 เสี่ยง C++ ABI/CRT ชน `/MT`) | ไม่รองรับ `unknown-unknown` (ติด GMP); Emscripten ต้องใช้ SDK **6.0.8+** (`--wasm-web`) | **3-clause BSD** เมื่อใช้ `--no-gpl` แต่ลิงก์ **GMP (LGPLv3)** เป็นค่าเริ่มต้น (ภาระ relinking) |
| **`oxiz v0.3.4`** | `17 MB`, `324K SLoC` (เมทาดาทาแพ็กเกจ) | รองรับโดยสถาปัตยกรรม (Pure Rust ไร้ C/C++) | ผู้พัฒนาอ้างพร้อมใช้ `unknown-unknown` (Iterative parser + `num-bigint`) | **Apache-2.0**; ยังไม่นิ่งด้าน Soundness (2026 audit) และเวลาคอมไพล์สูง |
| **`batsat` / `varisat v0.2.2`** | `varisat`: `54.8 KiB`, `4.8K SLoC` (`batsat`: ไม่พบขนาดในหลักฐาน) | รองรับโดยสถาปัตยกรรม (Pure Rust) | `batsat` ยืนยันใช้ใน `wasm32-unknown-unknown` (RustSAT); `varisat` เอื้อเชิงโครงสร้าง | **MIT** (`batsat`) / **MIT OR Apache-2.0** (`varisat`); แก้ได้เฉพาะ SAT (CNF) |
| **`splr v0.19.0`** | `440 KB`, `10K SLoC` | รองรับโดยสถาปัตยกรรม (Pure Rust) | เอื้อเชิงโครงสร้าง | **MPL-2.0 (Weak Copyleft)** — หลีกเลี่ยงหากบังคับ MIT/Apache-2.0 ล้วน |
| **`rsmt2 v0.16.2` (IPC)** | `62.2 KiB`, `3.6K SLoC` (เฉพาะตัวสื่อสารท่อ) | รองรับ (`z3.exe` / `cvc5.exe` แยกโปรเซส) | ไม่รองรับ `Command` ในเบราว์เซอร์ (ต้องต่อ JS Worker) | **Apache-2.0**; ต้องแจกจ่ายไบนารี solver แยกคู่กับ `thc.exe` (`smtlib v0.4.2` รอตรวจไลเซนส์) |

### 2.2 การคุม Timeout/Memory แบบกำหนดได้ 4 ชั้นและขั้นตอนปฏิบัติงาน (DR-V21-S1-05, DR-V21-11)

เนื่องจาก `tlimit` ของ cvc5 ไม่มีผลผ่าน API ในโปรเซส (ทำงานเฉพาะไบนารีเดี่ยวและตรวจเฉพาะช่วง resource step) และ Z3/CVC5 ยังพบปัญหา Crash/Soundness ในฐานโค้ด C++ ขนาดใหญ่ (`>400K` และ `>200K` LoC) การคุมทรัพยากรจึงต้องวางซ้อน 4 ชั้นร่วมกับขั้นตอน DbC

1.  **ชั้นที่ 1 — เพดานเชิงกำหนดแน่นอน (Deterministic Resource Cap):** ตั้ง `rlimit` คงที่ใน Z3 (ค่าเริ่มต้น 0 = ไม่จำกัด) หรือ `--rweight` (เช่น `--rweight=RestartStep=5`) ใน cvc5 เพื่อให้ผล `sat`/`unsat`/`unknown` ตรงกันทุกความเร็ว CPU (DR-V21-S1-05)
2.  **ชั้นที่ 2 — การแยกโปรเซสและกรงขัง OS (OS Isolation):** เรียกผ่านท่อ `SMT-LIB2` แล้วผูกเข้า **Windows Job Object** ด้วย `JOB_OBJECT_LIMIT_PROCESS_MEMORY` (`0x00000100`) และ `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (`0x00002000`) ใน `JOBOBJECT_EXTENDED_LIMIT_INFORMATION`; สำหรับ WASM Sandbox ในโฮสต์ใช้ `Wasmtime` จำกัด CPU/Memory (DR-V21-S1-05)
3.  **ชั้นที่ 3 — ตัวตัดเวลาสำรอง (Hard Backstop Watchdog):** ใช้ตัวจับเวลาใน `thc.exe` (2 วินาทีต่อเงื่อนไขใน DbC) สั่งปิด Job Object แล้วคืน `unknown` / `Inconclusive`; ใน Node.js `z3-solver` เรียก `killThreads(api.em)` (DR-V21-S1-05, DR-V21-11)
4.  **ชั้นที่ 4 — การตรวจรับผลลัพธ์และจุดปรับแผน (Post-Verification & Pivot):** เปิดตรวจแบบจำลอง (`model_validate=true` ใน Z3, `--check-models` ใน cvc5) เมื่อได้ `sat` และตรวจบทพิสูจน์ `unsat` (CPC ของ cvc5, LRAT ของ `varisat`) พร้อมรัน Witness Replay ใน `Tier 1`; หากอัตรา `Inconclusive + Unsupported` บนโค้ดธุรกิจ Decimal เกิน **50%** ให้ลดระดับ static SMT เหลือเฉพาะขอบเขต/เครื่องหมายแล้วโยกงานสู่ `Tier 1` + Concolic Search (DR-V21-S1-05, DR-V21-11)

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด (Acceptance Criteria & Guardrails)

### 3.1 เช็กลิสต์ตรวจรับก่อนส่งมอบ (Acceptance Criteria)

*   **[AC-01] การแยกโปรเซสและ Job Object (DR-V21-S1-05):** ยืนยันการยุติโปรเซสลูกอัตโนมัติเมื่อ `thc.exe` ปิดหรือแครชด้วย `KILL_ON_JOB_CLOSE` และทดสอบตัด OOM ผ่าน `PROCESS_MEMORY` พร้อมเปิด `model_validate=true`
*   **[AC-02] ทดสอบบิลด์จริงและขนาดไบนารี MSVC (DR-V21-S1-05):** รัน `cargo build --release --locked` แบบตัดสัญลักษณ์คู่ `cargo bloat` บน `x86_64-pc-windows-msvc` (`+crt-static`) เพื่อวัดส่วนต่างขนาดและตรวจไม่ให้เกิด error `LNK2038`
*   **[AC-03] เกตความถูกต้อง DbC และ AI Spec (DR-V21-11):** ตรวจ AST Hash Lock, ปฏิเสธสเปกไร้ `ensures`, ทดสอบ Witness Replay ยืนยันทุก `Concrete Native Witness` ใน `Tier 1`, และตรวจให้ `cargo deny` ปราศจากไลเซนส์ต้องห้าม
*   **[AC-04] เสถียรภาพ WASM Worker (DR-V21-S1-05):** สำหรับ Emscripten WASM (`z3-solver` / `cvc5`) ตรวจเฮดเดอร์ COOP/COEP, ตั้ง stack $\ge 8$ MB พร้อม `-sSTACK_OVERFLOW_CHECK=1/2`, และไม่มัด `z3-built.js` รวมใน bundler หลัก

### 3.2 ข้อห้ามเด็ดขาด (Guardrails)

*   **ห้ามลิงก์ CVC5 แบบสแตติกเข้า `thc.exe` (DR-V21-S1-05):** เสี่ยง C++ ABI/CRT ชน (`/MT` vs MinGW-w64) และดึงภาระ **GMP (LGPLv3 relinking)** รวมถึงห้ามเปิดแฟล็ก `--gpl` (`CLN`/`GLPK`/`CoCoA`/`Normaliz`)
*   **ห้ามดึงไลเซนส์ Copyleft หรือไลบรารีไม่ผ่านสิทธิ์ (DR-V21-S1-05):** ห้ามใช้ `splr` (`MPL-2.0`) หากนโยบายบังคับ `MIT/Apache-2.0` ล้วน และห้ามแจกจ่าย MSVC Debug CRT (`/MTd`), ไฟล์ `.lib` เดี่ยว หรือ preview CRT
*   **ห้ามใช้ Emscripten ต่ำกว่า `6.0.8` กับ CVC5 และห้ามใช้ `FloatingPoint` แทน Decimal GDA (DR-V21-S1-05, DR-V21-11):** Emscripten เก่ากว่า `6.0.8` มีบั๊ก `getrusage()` ทำลายหน่วยความจำ; ทฤษฎี `FloatingPoint` ใน SMT-LIB รองรับเฉพาะฐานสอง IEEE 754 เท่านั้น
*   **ห้ามถือ `tlimit` เป็นตัวคุมเวลาในโปรเซส และห้ามรายงาน `Inconclusive` เป็น `Proved` (DR-V21-S1-05, DR-V21-11):** `tlimit` ไม่มีผลในโหมด API และต้องไม่เรียก Z3 ข้ามเธรดโดยไม่เปิด concurrency control

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป ([Information Gap] / [UNVERIFIED — DROP])

รายการต่อไปนี้ไม่มีหลักฐานยืนยันครบถ้วนในเอกสารต้นฉบับทั้งสองฉบับ จึงห้ามสมมติค่าหรืออ้างอิงเป็นข้อเท็จจริงจนกว่าจะตรวจวัดจริง:

*   **[Information Gap] ส่วนต่างขนาดไบนารีหลังคอมไพล์จริง (DR-V21-S1-05):** ไม่พบผลวัดขนาด `thc.exe` (stripped MSVC `+crt-static`) หรือ `.wasm` จริงของ `z3-sys`, `oxiz`, `batsat`, `varisat` และไม่พบขนาดไฟล์ `z3-built.wasm` ใน npm `z3-solver` หรือ `cvc5-Win64-x86_64-shared.zip`
*   **[Information Gap] การส่งต่อ `/MT` และข้อกำหนดทางกฎหมายย่อย (DR-V21-S1-05):** ไม่พบผลทดสอบ CI ยืนยันว่า `z3-sys v0.14.2` โหมด `vendored` ส่งต่อ `+crt-static` เข้า CMake อัตโนมัติ, ไม่พบข้อความสัญญาอนุญาตของ `smtlib v0.4.2` และ `symfpu/LICENSE`, และยังมีประเด็นความชัดเจนของ MSVC REDIST list สำหรับ Visual Studio Community 2026 ต่ออ็อบเจกต์ `/MT`
*   **[Information Gap] ขีดจำกัดหน่วยความจำและการทำงานบน WASM ของ Pure-Rust Solvers (DR-V21-S1-05):** ไม่พบพารามิเตอร์ Hard Memory Cap ใน `varisat`, `batsat`, `oxiz`; ไม่พบผลทดสอบ WASM ยืนยันของ `varisat`; และไม่พบรายละเอียดอาการของ `Z3Prover/z3#11272` บน Z3 5.x
*   **[Information Gap] สเปกภายใน ThaiCode และเครื่องมือ Formal Verification (DR-V21-11):** ไม่พบสเปกสาธารณะของ ThaiCode v2.0.0 ด้าน IR/Bytecode/Decimal GDA, ไม่พบเบนช์มาร์ก SMT บนสตริงภาษาไทย (Combining Marks/Normalization), ไม่พบผลวัดเวลา/annotation ของ `Kani` ใน arXiv และ `Nagini` ปี 2022–2026, ไม่พบรูปแบบข้อความ counterexample ของ `Verus` หรือผลทดลองวัดความเข้าใจ counterexample ของมนุษย์ข้ามเครื่องมือ, และ `[UNVERIFIED — DROP]` สำหรับตัวเลขความเร็วไม่เป็นทางการในชุมชน (เช่น ผู้ใช้ GitHub `#9277` หรือ `TorchLean-Verified-Examples`) ที่ไม่ผ่าน peer review
