# คู่มือปฏิบัติการ: Progressive Optional Static Typing และ Safe FFI / Wasm Component Model (WIT)

## 1. สรุปกฎเหล็กและค่าพารามิเตอร์มาตรฐาน

| หมวดหมู่ | กฎเหล็กและค่าพารามิเตอร์มาตรฐาน | แหล่งอ้างอิง |
| :--- | :--- | :--- |
| แบบจำลองชนิดข้อมูลหลัก (Core Typing Model) | ใช้ Progressive Safe-Erasure Optional Typing แบบไม่รับค่าว่างเป็นค่าเริ่มต้น (Non-Nullable by Default), เลือกเปิดรายโมดูล (Opt-in), ไวยากรณ์ลบได้ทั้งหมด (Erasable Syntax) โดยคง 21 คำสงวนไทย NFC เดิม และเร่งความเร็วบน 32-bit Register VM ด้วย Adaptive Quickening | DR-V21-09 |
| การอนุมานและวินิจฉัย (Inference & UX) | ใช้การตรวจสอบชนิดข้อมูลแบบสองทิศทาง (Bidirectional Type Checking) เพื่อจำกัดตำแหน่งข้อผิดพลาด (Error Locality) ผสานข้อความแจ้งข้อผิดพลาดสไตล์ Elm โดยแนบบริบทใน Type Constraints เพื่อลดเวลาอ่านข้อความผิดพลาด (13–25% ของเวลาทำงาน) | DR-V21-S1-03 |
| สถาปัตยกรรมสะพาน FFI (Three-Tier Hybrid FFI) | บังคับ `#![forbid(unsafe_code)]` ใน Layers 0–3, `tc-wasm` และ `tc-cli` แยกปลั๊กอินเป็น 3 ระดับ: (1) Wasmtime 52.0.1 Cranelift-only + `rust/wit/thaicode-plugin.wit`, (2) `tc-native-broker` ข้ามโปรเซส, (3) Leaf Crates ขอบนอก (`tc-ffi-py`, `tc-ffi-c`, `tc-ffi-uniffi`) | DR-V21-10 |
| รุ่น Wasmtime และ WASI Lockstep | WASI 0.3.0 รับรอง 11 มิ.ย. 2026 (เปิดเป็นค่าเริ่มต้นใน Wasmtime 46+); ต้องตรึงรุ่น WIT Snapshot ให้ตรงกันทั้ง `wit-bindgen`, Wasmtime และ `jco` (43–45 ใช้ร่วมกับ 46+ ไม่ได้); Wasmtime 52.0.x EOL 20 ก.พ. 2027 (LTS 48.0.0 ถึง 20 ส.ค. 2028; 60.0.0 LTS ออก 20 ส.ค. 2027 ถึง 20 ส.ค. 2029) | DR-V21-10, DR-V21-S1-04 |

---

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ

### (ก) ขอบเขตความถูกต้องของชนิดข้อมูล (Sound vs Unsound Boundary) และ Type Inference UX

| กลยุทธ์การบังคับใช้ (Enforcement Strategy) | การป้องกันค่าผิดจากโค้ด Untyped | ภาระขณะรัน (Runtime Overhead) | ผลต่อ Object Identity / Resource | การตัดสินใจสำหรับ ThaiCode |
| :--- | :--- | :--- | :--- | :--- |
| ลบป้ายชนิดทั้งหมด (Full Erasure: TypeScript / Luau) | ไม่มี (ตรวจ Static อย่างเดียว; TS จับบั๊กย้อนหลัง ~15%) | 0% (เพิ่ม Soundness เสี่ยงคอมไพเลอร์ช้า 10–100×) | คงเอกลักษณ์เดิมทั้งหมด | ใช้เป็นฐานไวยากรณ์ลบได้ (v2.5) (DR-V21-09, DR-V21-S1-03) |
| ลบป้ายชนิดอย่างปลอดภัย (Safe Erasure: Elixir) | ป้องกันระดับ Type Tag ในคำสั่ง VM พื้นฐาน | ไม่เพิ่มภาระจากการแทรก Wrapper | คงเอกลักษณ์เดิมทั้งหมด | **ใช้เป็นแกนหลัก v2.5** รักษา Gradual Guarantee (DR-V21-09) |
| ตรวจขอบเขตระดับตื้น (Shallow / Transient Guards) | ตรวจ Type Constructor / Tag ชั้นแรกที่ทางเข้าและจุดใช้ | Reticulated: 2.21× ดิบ → 6% หลังกำจัดตรวจซ้ำ; Typed Racket Shallow: มัธยฐานแย่สุด 4.2× | คงเอกลักษณ์เดิม (ไม่ห่อ Proxy) | **Opt-in ใน v3.0** เฉพาะขอบเขต Decimal GDA และทรัพยากร (DR-V21-09, DR-V21-S1-03) |
| ตรวจระดับลึก (Deep / Guarded Proxies) | ตรวจครบเชิงองค์ประกอบ (Higher-Order Contracts) | เฉลี่ย >30× และแย่สุด >100× (บางเคส 16,185×) | กระทบ Handle/Bytes ดิบจาก Proxy | **ห้ามใช้เป็นค่าเริ่มต้น** (DR-V21-09, DR-V21-S1-03) |

**แนวปฏิบัติ Dual-Engine (Rust VM + Python LTS) และ Type Inference UX (DR-V21-S1-03):**
* แยกตัวตรวจชนิดข้อมูลเป็น 2 เฟสแบบสองทิศทาง: Checking Phase (ส่งจากลายเซ็นลงนิพจน์ย่อย) และ Synthesis Phase (ส่งจากนิพจน์ย่อยขึ้นบน) เพื่อให้แจ้งผิดพลาด ณ อาร์กิวเมนต์ต้นเหตุทันที
* คุมความเสี่ยง 6 มิติบนเอนจินคู่:
  * ความไม่สมมาตรของ `cast` ระหว่างคอมไพล์กับตีความ และภาวะค่าล้นขอบเขต (Overflow) ของ Unboxed Value Types
  * การถอยกลับหรือแปลงรูปไวยากรณ์เงียบ และมาตรฐานพิกัด `utf-16` ของโปรโตคอล LSP 3.17
  * รูปแบบข้อความวินิจฉัย JSON กลางกับแฟล็กตัวแก้สมการที่ตรงกัน และงบประมาณเวลาคอมไพล์คู่กับ Boundary Profiler (แทน Statistical Profiler)

### (ข) Wasm Component Model (WIT) เทียบกับ Sandboxed C ABI

| แนวทางสะพาน FFI | รูปแบบ ABI / การสื่อสาร | ขอบเขตความปลอดภัยและการกักความล้มเหลว | เกณฑ์การเลือกใช้ใน ThaiCode (DR-V21-10) |
| :--- | :--- | :--- | :--- |
| Tier 1: Wasmtime Component Model (Cranelift-only, WASI 0.2/0.3) | `thaicode-plugin.wit` + Canonical ABI (`record`, `map`, `borrow<T>`, `stream`, `future`); Guest หลักคือ Rust และ C (`wasi-sdk` Stable); C++ ยัง Experimental | Linear Memory + 2 GB Guard + Default-Deny Linker + EpochTickerGuard + Fuel + StoreLimits; คง `#![forbid(unsafe_code)]` ใน `tc-wasm` | **ค่าเริ่มต้นสำหรับปลั๊กอินหลักในโปรเซส** ออกแบบ API แบบ Coarse-Grained Batching ลดการเรียกข้ามขอบเขตในลูป |
| Wasm Core Module + UTF-8 JSON ABI (แนว Extism) | Pointer/Offset บน Linear Memory + Parse JSON 2 ฝั่ง | กักใน Core Wasm Sandbox แต่ผิดพลาดด้าน Schema/UTF-8 เกิดตอนรัน | ไม่แนะนำเป็นหลัก (Proxy benchmark ชี้ JSON อ่านช้ากว่า FlatBuffers 10.89×–18.18× และ Protobuf 1.40×–1.78×) |
| Tier 2: Out-of-Process Native Broker (`tc-native-broker`) | Control Plane: `AF_UNIX` (`SOCK_SEQPACKET` + `SCM_RIGHTS` + `SO_PEERCRED`) + Protobuf; Data Plane (>64 KB): Host สร้างและ Seal `memfd` + FlatBuffers / Copy-and-Validate | กัก Crash/Segfault/OOM ข้าม Virtual Address Space + OS Sandbox (Linux: Landlock v3 + seccomp-bpf + cgroups v2 + `PR_SET_PDEATHSIG`; macOS: Seatbelt; Windows: AppContainer + Job Objects) | **บังคับใช้เมื่อเรียกไลบรารี C/C++/Rust/GPU** ที่คอมไพล์เป็น Wasm ไม่ได้ หรือต้องการ Multi-core เต็มรูปแบบ |
| Tier 3: Edge Leaf Crates (`tc-ffi-py`, `tc-ffi-c`, `tc-ffi-uniffi`) | PyO3 v0.30.1 (`abi3`/`abi3t` รองรับ Python 3.15+ NoGIL/GIL), `safer-ffi`/`diplomat`, CXX, UniFFI | กัก `unsafe` นอกแกนหลัก; **ไม่มี Crash/Memory Isolation** จากโค้ด Native ที่ฝังร่วมโปรเซส | ใช้เฉพาะให้โฮสต์ภายนอก (Python, C/C++, ภาษาอื่น) เรียก `.thc` กลับเข้ามา |

### (ค) ตัวเลข Overhead และข้อจำกัด Async/Epoch ใน Wasmtime (DR-V21-10, DR-V21-S1-04)

1. **ความหน่วง Canonical ABI:** ชนิดสเกลาร์ (`u32`, `flags`, `result<u32>`) อยู่ที่ 1.5–12.8 µs และชนิดอื่นใน Tier 1 (ยกเว้น `list<string>`) อยู่ที่ 3.7–14.4 µs ส่วน `list<string>` พุ่งเป็น 60.3–680↑ µs; การหลีกเลี่ยงการยกข้อมูลข้ามขอบเขตโดยไม่จำเป็น (Tier 1) ลดความหน่วง `list<string>` จาก 275↑–479↑ µs เหลือ 60.3–76.0 µs และใช้ WASI 0.3 `stream`/`future` (Completion-based) ลดการค้างสำเนา
2. **ขนาดโมดูลและหน่วยความจำ:** ตัวแปลง `wasi_snapshot_preview1.reactor.wasm` มีขนาด 50.6 KB; เกสต์ 64-bit Linear Memory ขยายได้ถึง 128 GiB จึงต้องคุมฮีปรวม (Linear Memory + GC) ด้วย `ResourceLimiter` และจำกัด `Config::wasm_backtrace_max_frames` หรือปิดไว้เพราะ Wasm Backtrace ยังไม่ OOM-safe
3. **Epoch Interruption vs Fuel Metering:** จากผล PolkaVM Benchmark พบว่า Epoch เพิ่มเวลาประมวลผล +12.7% ถึง +13.9% และเวลาคอมไพล์ +10.7% ถึง +19.0% เทียบกับ Fuel ที่เพิ่มเวลาประมวลผล +14.1% ถึง +44.1% และเวลาคอมไพล์ +24.5% ถึง +69.9% (ข้อมูลประวัติศาสตร์ Wasmtime #4109: Fuel+interrupts 24–34%, Fuel ไม่ขัดจังหวะ 10–25%, Epoch+Fuel 28–40%)
4. **ข้อจำกัด Epoch และ `forbid(unsafe_code)`:** Epoch ไม่หยุดกลางคำสั่ง `memory.copy` (สูงสุด 128 GiB บน 64-bit) และไม่หยุด Blocking Host Calls (เช่น `wasi:io/poll.poll`) จึงต้องซ้อน Outer Async Timeout คู่ EpochTickerGuard; นอกจากนี้ `Component::deserialize_raw` (โหลด AOT ไร้การคัดลอก) และเส้นทาง `unchecked` ถูกประกาศเป็น `unsafe` จึงใช้ตรงในเครต `#![forbid(unsafe_code)]` ไม่ได้

---

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด

**เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria):**
1. ยืนยัน `#![forbid(unsafe_code)]` และ `[workspace.lints]` ใน Layers 0–3, `tc-wasm` และ `tc-cli` พร้อมปิด Feature `winch` และ `call-hook` ใน `tc-wasm` (DR-V21-10)
2. ผ่านทดสอบ DoS และ Fault Containment: Infinite Loop, LICM Fuel Amplification, Hostcall ZST Bypass, Oversized Allocation และ Inject `SIGSEGV`/OOM/Path Traversal ใน `tc-native-broker` โดย `tc-cli` ไม่ล่ม (DR-V21-10)
3. ผ่านชุดทดสอบความปลอดภัยหลายชั้น: **Miri** บนตรรกะ Rust บริสุทธิ์ของ Safe Wrapper/Codec, **ASan/Valgrind** ข้าม C ABI ใน Leaf Crates, **Fuzzing** บน Wrapper/IPC Parser และ **`cargo-vet`** ตรวจ Supply Chain (DR-V21-10)
4. ทดสอบ Leaf Crates ภายใต้กติกา Rust Edition 2024 (`unsafe extern`, `#[unsafe(no_mangle)]`, `unsafe_op_in_unsafe_fn`, คอมเมนต์ `// SAFETY:`, ห่อ Entrypoint ด้วย `catch_unwind`) และทดสอบ Panic Crossing ไม่ให้หลุดข้าม `extern "C"` (DR-V21-10)
5. ตรวจรุ่น WIT Snapshot Lockstep และ Pin เวอร์ชัน Wasmtime ให้ตรงกันทั้ง Runtime และ AOT Artifacts (`deserialize_file`) พร้อมวางแผนอัปเกรดก่อน Wasmtime 52.0.x EOL วันที่ 20 ก.พ. 2027 (DR-V21-10, DR-V21-S1-04)

**ข้อห้ามเด็ดขาด (Guardrails):**
* **ห้ามใช้ Deep/Guarded Proxies เป็นค่าเริ่มต้น** ใน Optional Typing และห้ามใช้ Statistical Profiler แทน Boundary Profiler ในการหาคอขวดรอยต่อ (DR-V21-09, DR-V21-S1-03)
* **ห้ามเปิด `compile_time_builtins` + unsafe intrinsics** หรือ `Component::deserialize_raw` ในแกนหลักที่บังคับ `#![forbid(unsafe_code)]` (DR-V21-10, DR-V21-S1-04)
* **ห้ามใช้ Fuel เพียงอย่างเดียว** กัน DoS โดยไม่มี EpochTickerGuard, Outer Async Timeout, StoreLimits และการนับ Byte/Count ใน Hostcall (DR-V21-10)
* **ห้ามปล่อย C++ Exception ไหลเข้า Rust** หรือปล่อย Rust Panic ข้าม `extern "C"` และห้ามสร้าง Reference ไปยัง `static mut` (DR-V21-10)
* **ห้ามยึดฟีเจอร์ที่ยังไม่นิ่งเป็นค่าตายตัว:** ระบบ Wasm GC ใน Wasmtime ยังไม่สมบูรณ์/ไม่เก็บกวาด Continuations; Stream Splicing และ Cooperative Threads ยังเลื่อนไป WASI P3 Minor Release (DR-V21-10)

---

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

* **[Information Gap — Optional Typing & Benchmarks]:** ไม่พบค่ามัธยฐานภาระ (Median Overhead) จากชุดทดลองดั้งเดิมของ Takikawa et al. (2016), ไม่พบข้อมูลแยกต้นทุน Boxing/Unboxing รายชนิดใน Static Python, ไม่พบผลวัดอิสระของ Dropbox 4× ใน Mypyc, ไม่พบผลวัด Runtime Soundness Overhead อิสระของ Luau และไม่พบชื่อชุดทดสอบย่อยของการตั้งค่า 16,185× ใน Hejduk et al. (DR-V21-S1-03)
* **[Information Gap — Canonical ABI & Wasmtime Footprint]:** ยังไม่มี Independent Microbenchmark เทียบตรง Canonical ABI (Wasmtime 52.0.1) กับ UTF-8 JSON ABI บน Linear Memory หรือตัวเลข Throughput (ns/byte, GB/s) ใน `benches/call.rs` ของ Wasmtime, ไม่มีตารางปฐมภูมิขนาดไบนารี Wasmtime Runtime / Per-Instance RSS ปี 2025–2026, ไม่มีผลทดสอบสมรรถนะ WASI 0.3 Native Async/Streams จริง และขาดสเปกภายในของไฟล์ `.thc` (DR-V21-10, DR-V21-S1-04)
* **[Information Gap — IPC & Edge FFI]:** ขาดตารางตัวเลขจริงของ Sealed `memfd` เทียบ UDS จากบทความ `@a21ai` และหัวตารางขนาดข้อความใน `unix-ipc-benchmarks`, ขาดตัวเลข % Overhead ของ RLBox, Mozilla ไม่เคยทำ Benchmark อย่างเป็นทางการของ UniFFI และขาดรายละเอียด Caveats ฉบับเต็มของ `diplomat/safety.html` (DR-V21-10)
* **[UNVERIFIED — DROP]:** ข้อกล่าวอ้างจากบล็อก/ฟอรัมที่ไม่ยืนยันเชิงวิชาการหรือปฐมภูมิ เช่น TypeScript มี commit แก้บั๊กเพิ่ม 60%, ตัวเลข cold-start <0.5–5 ms ของ Component Model, echo_i32 ของ UniFFI 1,416 ns และ UDS/iceoryx2 จากกระทู้ฟอรัม ให้ตัดออกจากการตั้ง SLA จนกว่าจะวัดบนฮาร์ดแวร์เป้าหมายจริง (DR-V21-S1-03, DR-V21-10)
