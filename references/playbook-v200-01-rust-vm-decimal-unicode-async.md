# คู่มือปฏิบัติการ ThaiCode v2.0.0: สถาปัตยกรรมแกน Rust VM, Bytecode/Closure, Pure-Rust Decimal, Thai Unicode WTT 2.0 และ Concurrency

เอกสารนี้กลั่นข้อกำหนดเชิงปฏิบัติการสำหรับสร้างเอนจิน `thaicode-rs` (ThaiCode v2.0.0) บนเป้าหมายทั้งเนทีฟวินโดวส์ (Native Windows: `thc.exe`) และเว็บแอสเซมบลี (WebAssembly: `.wasm`) โดยรักษาความเท่าเทียมเชิงความหมาย (Semantic Parity) กับแกน Python v1.x

## 1. ตารางตัดสินใจทางสถาปัตยกรรม (Architectural Decision Matrix)

การตัดสินใจทั้ง 6 แกนหลักมุ่งเน้นความปลอดภัยระดับหน่วยความจำ (`#![forbid(unsafe_code)]` ในแกนกลาง) ความสามารถในการคอมไพล์แบบไม่พึ่งพาไลบรารีมาตรฐาน (`#![no_std]` + `alloc`) สำหรับ `.wasm` และความสอดคล้องกับชุดทดสอบ `conformance/`

| แกนสถาปัตยกรรม | คำตัดสินที่เลือกใช้ (v2.0.0) | เหตุผลและทางเลือกที่ตัดออก | แหล่งที่มา |
| :--- | :--- | :--- | :--- |
| โครงสร้างพื้นที่ทำงานและหน่วยความจำ (Workspace & Arena) | พื้นที่ทำงานเสมือน (Virtual Workspace) `edition = "2024"`, `resolver = "3"` แบ่งกราฟอวัฏจักร (DAG) 5 ชั้น (10 crates + `xtask`); อารีนาเวกเตอร์แบน (Flat `Vec<T>`) + ดัชนี `u32`/`NonZeroU32`; อินเทอร์เฟซโฮสต์ (`HostEnv`) แบบ `dyn`-compatible ไม่บังคับ `Send + Sync` ใน `tc-core` | ตัด `Box<Node>`/`Rc<Node>` (เสี่ยงสแตกล้นเมื่อ Drop ลึก), ตัด `bumpalo` (ติด `'bump` และไม่เรียก Drop), แยก `[profile.release-wasm]` (`panic = "abort"`) ออกจาก `[profile.release]` (`panic = "unwind"`) | (DR-V200-06) |
| เอนจิน VM, โครงสร้างค่า, GC และสตริง (VM, Value, GC, UTF-8) | VM แบบเรจิสเตอร์ 32 บิตไร้สแตก (Stackless 32-bit Register VM) ใช้ `while-match`; ค่า `enum Value` ขนาดคงที่ 16 ไบต์ (`ObjId { index: u32, gen: u32 }`); อารีนาแบบดัชนี (Indexed Slot-Arena) + STW Tri-Color Mark-Sweep GC; `ThaiString` ใช้ `FLAG_ASCII`/`FLAG_ALL_3BYTE` + จุดตรวจสอบแบบขี้เกียจ (Lazy `S=64` Checkpoints) + ตัวชี้ 1 ช่อง (1-slot Cursor) | ตัด NaN-boxing 8 ไบต์ (ไม่พอเก็บ `i64` เต็ม 64 บิตและแยก `Bool`/`Int` ยาก), ตัด `Rc<RefCell<T>>` + Bacon-Rajan (เสี่ยง borrow panic ใน D-10), ตัด `ropey` (หนักเกินสำหรับสตริงสคริปต์) | (DR-V200-01) |
| คอมไพเลอร์ Bytecode, `ForStmt`, Closure และ Fuel | `ForStmt` ขอบเขต 2 ชั้น (2-Frame Lexical Scope) ใน `CallFrame` เดียว + วิเคราะห์การหลบหนี (Escape Analysis `is_captured`); ตัวแปรอิสระเปิด/ปิด (Open/Closed Upvalues) เก็บดัชนี `usize` เรียงสูงไปต่ำ; `ModuleRegistry` 2 ระยะ + การย้อนคืนแบบ Tarjan SCC (Rollback); หักเชื้อเพลิง (Fuel Metering) แบบผสม Basic-Block/Back-Edge + Call + Alloc + Builtin โดยปิดการย้ายคำสั่งออกนอกลูป (LICM) | ตัด Open upvalue raw pointer (ไม่ปลอดภัยใน Rust), ตัด Flat env cloning (พังเมื่อกำหนดค่าใหม่), ตัดการเรียกซ้ำบนสแตก OS (OS Stack Recursion) และ `stacker` (ไม่รองรับ `wasm32-unknown-unknown`) | (DR-V200-09) |
| ทศนิยมแม่นยำสูง (Pure-Rust Decimal) | เครื่องคำนวณฐาน 10⁹ แบบกำหนดเองด้วย Rust ล้วน (`Custom Base-10^9 Pure-Rust GDA`) ใช้เส้นทางเร็วบนสแตก `Small([u32; 4])` (36 หลัก) + `Vec<u32>` จำลอง `libmpdec` (`prec=28`, `ROUND_HALF_EVEN`, `Emin=-999999`, `Emax=999999`, `clamp=0`) | ตัด `rust_decimal` (mantissa 96 บิต, ขาด `ROUND_05UP` และช่วง `±999999`, panic เมื่อล้น), ตัด C FFI `libmpdec` (ขัดเป้าหมาย Pure-Rust/WASM และเสี่ยงรุ่น 2.5.1 เทียบ 4.0.1 คลาดเคลื่อน) | (DR-V200-07) |
| ยูนิโค้ดไทย WTT 2.0 และความกว้างแสดงผล (Thai Unicode & Width) | ตรวจลำดับ WTT 2.0 Level 2 **ก่อน** NFC เสมอ; ห้าม NFKC ใน Lexer; แยกนโยบายความกว้างหลัง `CharWidthPolicy` (ตารางคงที่จาก Python `unicodedata` หรือ `unicode-width 0.2.3` + ตารางทับซ้อนภาษาไทย); พิกัดแบบ Newtype + `floor_char_boundary`/`ceil_char_boundary` | ตัดการใช้ `UnicodeWidthStr::width` ตรงๆ โดยไม่ปรับนโยบาย (คิด `\r\n` กว้าง 1 และ Emoji ZWJ กว้าง 2 ต่างจากสูตรรวมรายตัว), ตัดการใช้ `len()` นับคอลัมน์ | (DR-V200-08, verified-invariants-core-and-unicode.md) |
| การทำงานพร้อมกัน (Async & Structured Concurrency) | **ไม่เพิ่มคำสงวน `async`/`await`** ใน v2.0.0; ยึดเธรดเดียวโดยค่าเริ่มต้น (Single-threaded by default) + ไลบรารีมาตรฐาน Structured Concurrency คู่อินเทอร์เฟซบริบทการทำงาน (Execution Context) + ผูกอายุขัย Task Scope กับ `ThaiResource`/Arena แบบย้อนกลับ (LIFO) + การยกเลิกแบบร่วมมือ (Cooperative Cancellation) | หลีกเลี่ยงสีฟังก์ชัน (Function Coloring) และความไม่นิ่งของไวยากรณ์; เปิดทางยกระดับแบบมีเงื่อนไขสู่คำสงวนเดี่ยวสไตล์ `suspend` ของ Kotlin ใน v2.x+ หาก API ไลบรารีซับซ้อนเกินไป | (DR-V200-21) |

## 2. ข้อกำหนดเชิงเทคนิคและสัญญาความเท่าเทียมกับแกน Python v1.x

ข้อกำหนดด้านล่างเป็นสัญญาบังคับระดับโค้ดเพื่อให้ไบนารีเนทีฟวินโดวส์และ `.wasm` ให้ผลลัพธ์ตรงกับ Python v1.x ทุกกรณี

### สัญญาข้อมูล VM, หน่วยความจำ และความคุมเชื้อเพลิง (`DR-V200-01`, `DR-V200-06`, `DR-V200-09`)
- **โครงร่างค่าคงที่ (Fixed Value Layout)**: ขนาด `Value` ต้องเท่ากับ 16 ไบต์ทั้งบน `x86_64` และ `wasm32` โดยแยก `Bool(bool)` ออกจาก `Int(i64)` เด็ดขาด (`จริง != 1`, `เท็จ != 0`)
- **พจนานุกรมคงลำดับ (`ThaiDict`)**: ใช้ `entries: Vec<Option<DictEntry>>` แบบหลุมศพ (Tombstone) คู่กับ `hashbrown::HashTable<usize>` เพื่อลบแบบ $O(1)$ โดยไม่เสียลำดับ insertion และตรวจ `mutation_version` ระหว่างวนซ้ำ (`E307`)
- **ดัชนีสตริงไทย (`ThaiString`)**: สตริง ASCII ล้วนและไทยล้วน (`FLAG_ALL_3BYTE`) ไม่ต้องสร้างตาราง checkpoint (0 ไบต์) ส่วนสตริงผสมสร้างตาราง `S=64` แบบ lazy ซึ่งใช้พื้นที่ราว 2.1–2.7% (64 ไบต์ต่อข้อความไทย 1,000 code points)
- **ขอบเขต `ForStmt` 2 ชั้น**: เมื่อ `is_captured == true` ในลูปแบบ C-style ต้องรัน `COPY_SLOT(S_hidden, S_iter)` **ก่อน** `CLOSE_UPVALUE(frameB_base)` ใน `continue_epilogue` เพื่อส่งต่อค่าที่แก้ใน body โดยไม่กระทบ closure รอบเดิม
- **การประมวลผลไร้สแตก OS (Stackless Iterative Loop)**: ทั้ง VM และ Compiler ต้องทำงานแบบวนซ้ำบน heap (`Vec<CallFrame>`, `Vec<CompileTask>`) หัก fuel แบบจ่ายล่วงหน้า (Pre-charge) ด้วย `u64` (`checked_sub`) และใช้ `BTreeMap` แทน `HashMap` เพื่อหลบขีดจำกัดสแตก 1 MiB บน Windows และ WASM shadow stack

### สัญญาทศนิยม GDA `prec=28` (`DR-V200-07`)
- **โครงสร้างสามสิ่งอันดับ (Triad Representation)**: เก็บค่าในรูป `[sign, coeff: Base10^9, exp: i32]` พร้อม `Etiny = -1_000_026` และ `Etop = 999_972` คงเลขศูนย์ต่อท้าย (Trailing Zeros) และเครื่องหมาย `-0.0`
- **เลขศูนย์มีเครื่องหมายและสัญกรณ์วิทยาศาสตร์**: `compare_total()` ถือว่า `-0 < +0` และคงกฎเครื่องหมายศูนย์ตาม `ROUND_FLOOR`; การแสดงผล (`str()`) ใช้สัญกรณ์วิทยาศาสตร์ `E` พิมพ์ใหญ่ (`capitals=1`) เฉพาะเมื่อ `exp > 0 || adjusted_exponent < -6`
- **ข้อจำกัดและลำดับปัดเศษ**: คำสั่ง `//`, `%` และ `quantize` ต้องยก `InvalidOperation` เมื่อผลลัพธ์เกิน 28 หลัก และห้ามรวมหรือแยกขั้นตอนการปัดเศษเองเพื่อป้องกันการปัดเศษซ้อน (Double Rounding)

### สัญญา Thai Unicode, พิกัด และตัวเรนเดอร์ (`DR-V200-08`, `verified-invariants-core-and-unicode.md`)
- **ลำดับการตรวจสอบและ BOM**: ตัด UTF-8 BOM (`\u{FEFF}`) ครั้งเดียวที่ไบต์ 0 (`bom_shift = 0 | 3`), ตัดบรรทัดเฉพาะ `\r\n`, `\n`, `\r` (ห้ามตัด `U+2028`/`U+2029`) และรัน WTT 2.0 Level 2 (ปฏิเสธ `R` และ `S`) **ก่อน** NFC เพื่อกัน Canonical Ordering สลับ `วรรณยุกต์ (ccc=107) + สระล่าง (ccc=103)`
- **ความกว้างการแสดงผล (Display Width)**: กำหนดอักขระหมวด `Mn`/`Me`/`Cf`/`Cc` กว้าง 0 และสระอำ `U+0E33` กว้าง 1; ขยาย `\t` ตามคอลัมน์สายตา (`tab_width.max(1)`)
- **ระบบพิกัดและตัวเรนเดอร์ (Coordinate & Sink)**: แยกพิกัด `RawByteOffset`, `ContentByteOffset`, `CodePointCol`, `DisplayCol` และ `LspUtf16Col` (แปลงเฉพาะขอบ LSP 3.17) และเขียนผลลัพธ์ลง `core::fmt::Write` (`DiagnosticSink`)

### สัญญา Concurrency และขอบเขต Workspace (`DR-V200-06`, `DR-V200-21`)
- **การแยกฟีเจอร์แบบบวกเพิ่ม (Additive Features)**: ชั้น Layers 0–3 (`tc-core` ถึง `tc-stdlib`) ต้องตั้ง `default = []` และคอมไพล์ผ่าน `--no-default-features`
- **การปิดงานแบบ LIFO และรูปแบบป้องกันการยกเลิก**: เมื่อออกจาก Task Scope ที่ผูกกับ `ThaiResource`/Arena ต้อง (1) ส่งสัญญาณยกเลิกแบบร่วมมือ (2) รอให้งานย่อยทั้งหมดหยุดสมบูรณ์ แล้วจึง (3) คืนหน่วยความจำ Arena; ใช้รูปแบบจองล่วงหน้า (Reserve Pattern) สำหรับงานแข่งที่ไม่ cancel-safe และกำหนดสัญญาข้อผิดพลาดรวม (Error Group) ให้ชัดตั้งแต่ v2.0.0

## 3. เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria) และข้อห้ามเด็ดขาด (Guardrails)

### เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria)
- **เกตแยกแกน WASM (WASM Core Isolation Gate)**: รัน `cargo check -p tc-core -p tc-unicode -p tc-syntax -p tc-compiler -p tc-vm -p tc-stdlib --target wasm32-unknown-unknown --no-default-features` ผ่านโดยไร้ `std` และ `tc-host-native` (`DR-V200-06`)
- **เกตความเท่าเทียมข้ามแพลตฟอร์ม (Cross-Platform Parity Gate)**: ชุดทดสอบ `conformance/` (52/52), `dectest.zip` v2.62 (ส่วน `prec=28`), ฟัซซิงเงินบาทแบบลูกโซ่ (VAT/ดอกเบี้ยทบต้น/แบ่งยอด), `ForStmt` 2-frame closure capture และ `ModuleRegistry` SCC rollback ต้องได้ผลลัพธ์ (`str`, triad, `SignalFlags`, `E302`, Exit Code) ตรงกัน 0 divergences ทั้ง Python v1.x (ตรึงรุ่น `libmpdec` อ้างอิง), Native Windows และ `.wasm` (`DR-V200-01`, `DR-V200-07`, `DR-V200-09`)
- **เกตความแน่นอนของเชื้อเพลิง (Fuel Determinism Gate)**: โค้ดและอินพุตเดียวกันต้องมียอด `fuel_used` และจุดหยุด `OutOfFuel` เท่ากันทุกครั้งทั้งบน Windows และ `.wasm` (`DR-V200-09`)
- **เกต Thai Unicode และความกว้าง (Unicode & Width Gate)**: ผ่านกรณีทดสอบ `U+0E33` เทียบ `U+0E4D+U+0E32`, ลำดับผิด `ก + ้ + ุ`, แท็บนำหน้าอักษรไทย และปักหมุด `unidata_version` ให้ CI ล้มเหลวทันทีเมื่อรุ่น Unicode คลาดเคลื่อน (`DR-V200-08`, `verified-invariants-core-and-unicode.md`)

### ข้อห้ามเด็ดขาด (Guardrails)
- **ห้ามใช้ `unsafe` ในแกน VM/Heap** (`#![forbid(unsafe_code)]`) และ **ห้ามใช้ `RefCell`** กับออบเจ็กต์ใน VM เพื่อป้องกัน borrow panic ระหว่างตรวจ D-10 (`DR-V200-01`, `DR-V200-06`)
- **ห้ามใช้ `rust_decimal` และห้ามใช้ `f32`/`f64`** ภายในเครต `thaicode-decimal` (`DR-V200-07`)
- **ห้ามใช้ `NFKC`/`NFKD`** ใน Lexer, **ห้ามทำ NFC ก่อน WTT 2.0**, และ **ห้ามใช้ `UnicodeWidthStr::width`** โดยตรงโดยไม่ผูกนโยบาย `\r\n`/ZWJ ให้ตรง v1.x (`DR-V200-08`, `verified-invariants-core-and-unicode.md`)
- **ห้ามดึง `tc-host-native`, `tokio`, `windows-sys` หรือ `libsqlite3-sys`** เข้ากราฟของ `tc-wasm` หรือ `tc-core` (`DR-V200-06`)
- **ห้ามใช้ OS stack recursion** ใน VM/Compiler, **ห้ามเปิด `LICM`** ข้ามจุดหัก fuel (`DR-V200-09`), และ **ห้ามเพิ่มคำสงวน `async`/`await`** หรือคำสั่งแตกงานไร้ขอบเขต (Unbounded `spawn`) ใน v2.0.0 (`DR-V200-21`)

## 4. รายการจุดที่ต้นฉบับยังขัดแย้งหรือไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

- **ไม่พบไฟล์ `02-thaicode-cli-contract-spec-v1.0.md` ในแหล่งข้อมูล**: `[UNVERIFIED — DROP]` สำหรับนิยามแฟล็กและรายละเอียดสัญญาฉบับเต็มจากไฟล์ดังกล่าว (พบเพียงการอ้างถึงชุด Exit Codes 8 ค่า `0, 64, 65, 66, 70, 71, 101, 124` ในเอกสารชุด `DR-V200-*`)
- **สเปกภายใน v1.x ที่ยังไม่ปรากฏในชุดหลักฐาน**: `[Information Gap]` สำหรับนิยามฉบับเต็มของ `D-01..D-18`, `E302`/`D-05`, กฎ `ForStmt` ระดับจุลภาค (C-style vs iterator และลำดับ increment เทียบ ECMAScript), นโยบาย `ModuleRegistry` (live binding vs snapshot copy), สเปก `ThaiResource`/Arena ใน v1.1 และทางเลือก parser ของ `mod_baht` (`Decimal()` vs `create_decimal()` รวมถึงเลขไทย `'๑๒๓'`) (`DR-V200-01`, `DR-V200-07`, `DR-V200-09`, `DR-V200-21`)
- **รายละเอียดตารางและรุ่น Unicode ฝั่ง Python/Rust**: `[Information Gap]` สำหรับค่า `UNICODE_VERSION` แน่นอนของ `unicode-width 0.2.3` (และคำยืนยันทางการของ `unicode-normalization 0.1.25`), ตาราง 17 ประเภทของ WTT 2.0 ฉบับเต็มจาก `libthai`, รวมถึงสูตร `tab_width` และ Emoji ZWJ ใน Python v1.x (`DR-V200-08`)
- **ข้อมูลสมรรถนะ ขนาดไบนารี และข้อจำกัดเบราว์เซอร์**: `[Information Gap]` สำหรับผล benchmark บน `wasm32`, ขนาด `.wasm` จริง, เวลา STW GC pause, สถานะ `no_std` ของ `la-arena`, การรองรับ `ROUND_05UP` ของ `bigdecimal 0.4.11` และสถานะ WASI 0.3 / Java Structured Concurrency หลัง JDK 26 รวมถึง **WASM Browser Trilemma** ที่ฟังก์ชันปกติยังไม่สามารถหยุดพักรอ JS `Promise` ได้ครบทุกเบราว์เซอร์จนกว่า JSPI และ WasmFX จะเปิดใช้เป็นค่าเริ่มต้น (`DR-V200-01`, `DR-V200-06`, `DR-V200-07`, `DR-V200-21`)
