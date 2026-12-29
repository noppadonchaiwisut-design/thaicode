# คู่มือปฏิบัติการพร้อมใช้สำหรับ AI Agent (Tier 2 Distilled Playbook)
**หัวข้อ:** Native AOT (Cranelift vs LLVM), Incremental Compilation (Salsa), Reproducible Linker, PGO และ DWARF/PDB สำหรับ ThaiCode v3.0

---

## 1. สรุปกฎเหล็กและค่าพารามิเตอร์มาตรฐาน

| กฎเหล็ก / พารามิเตอร์ | ค่ามาตรฐานและเกณฑ์บังคับ | แหล่งที่มา |
| :--- | :--- | :--- |
| **ขอบเขต Backend & ISA** | เลือก Backend เดียวเริ่มต้นสำหรับ MVP (Cranelift-only หรือ LLVM Side-car); Cranelift รองรับเฉพาะ 64-bit (`x86-64`, `aarch64`, `riscv64`, `s390x`) และใช้ Bytecode VM เป็น fallback สำหรับ 32-bit | `DR-V30-B2-01-ลดรูปIR-BytecodeVM-ลง-Cranelift.md`, `DR-V30-B2-02-เทียบ-Cranelift-vs-LLVM-RuntimeOpt.md` |
| **ความปลอดภัยเวอร์ชัน Cranelift** | ต้องอัปเดตพ้นช่องโหว่ `CVE-2026-115889`, `CVE-2026-115893`, `RUSTSEC-2026-0379/0380` และ `GHSA-wpp4-fx5c-2pjv` พร้อมรัน `cargo-audit` ใน CI | `DR-V30-B2-01-ลดรูปIR-BytecodeVM-ลง-Cranelift.md` |
| **ขอบเขต ABI & Error** | ตรึงฟังก์ชัน AOT ด้วย `extern "C"` + `#[repr(C)]` + พารามิเตอร์ซ่อน `vmctx: i64`; ใช้ Multi-value Return `(status: i8, value: i64)` แทน `try_call` (เพราะยังไม่รองรับ Windows SEH) | `DR-V30-B2-01-ลดรูปIR-BytecodeVM-ลง-Cranelift.md` |
| **NaN-boxing & Overflow** | NaN-boxing 8 ไบต์แบ่งแท็ก 4 บิต + เพย์โหลด 48 บิต (14 ชนิดหลังหัก ±infinity); `iadd` ใน CLIF ทำงานแบบ wrapping จึงต้องแทรกตรวจ overflow เองหากโปรโมตเป็น BigInt | `DR-V30-B2-01-ลดรูปIR-BytecodeVM-ลง-Cranelift.md` |
| **Salsa & CI Cache** | ปิด Disk Incremental Cache เป็นค่าเริ่มต้นใน CI (ตาม Cargo `#17220`); ตั้ง `Durability::LOW` ให้ไฟล์ผู้ใช้ และ `HIGH` ให้ stdlib/dependency; ตัด comments/whitespace ด้วย `tracked` function + `PartialEq` ก่อนเข้าชั้นความหมาย | `DR-V30-B4-03-IncrementalCompilation-Salsa-RedGreen.md` |
| **Linker & Reproducibility** | ใช้ `LLVM lld` (`lld-link` / `ld.lld`) และ `Apple ld_prime` (macOS) เป็น Release Track; ส่ง `SOURCE_DATE_EPOCH`, `/PDBALTPATH:%_PDB%`, `/Brepro`, `+crt-static` (Windows) และ `musl (+crt-static)` (Linux) | `DR-V30-B2-04-NativeLinker-และ-ReproduciblePipeline.md` |
| **Symbol Stripping** | ใช้ `llvm-strip -g` เป็นค่าเริ่มต้นเพื่อรักษาชื่อสัญลักษณ์สำหรับ Panic Backtrace หรือใช้ `--strip-all` เมื่อมีระบบจับคู่แฮช `.pdb`/`.dSYM` แยกภายนอก | `DR-V30-B2-04-NativeLinker-และ-ReproduciblePipeline.md` |
| **VM / PGO / JIT Gate** | ยึด Rust Bytecode VM + `cargo-pgo` (Instrumented IR PGO, ตัวเลข RustLab 2024: +15% ถึง +20% บน rustc/rust-analyzer) เป็นค่าเริ่มต้น; ห้ามเพิ่ม JIT จนกว่าจะผ่านประตู Go/No-Go 4 ข้อ | `DR-V30-B2-05-PGO-และ-TieredCompilation-VM-JIT-AOT.md` |
| **DAP & Thai Coordinate** | แยก 3 ค่าใน `span`: `byte_offset` (UTF-8, 3 ไบต์/อักขระไทย), `utf16_col` (ส่งให้ DAP), `display_col` (แสดง error, ตัดหมวด `Mn`); ห้ามส่ง `byte_offset` หรือ `display_col` เข้า DAP โดยตรง | `DR-V30-B2-06-DWARF-PDB-SourceMap-สำหรับ-DAP-ภาษาไทย.md` |
| **DWARF & Thai Mangling** | ใช้ DWARF v5 (`gimli v0.34.0` + `object v0.41.1`) บน Linux, macOS และ `x86_64-pc-windows-gnu`; มังเกิลชื่อลิงก์เกอร์เป็น ASCII-safe (`A-Z, a-z, 0-9, _, $`) + เก็บชื่อไทย UTF-8 ใน `DW_AT_name` และ Sidecar Map | `DR-V30-B2-06-DWARF-PDB-SourceMap-สำหรับ-DAP-ภาษาไทย.md` |

---

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ (Decision Table & Workflow)

### (ก) Cranelift vs LLVM & Value Representation
(`DR-V30-B2-01-ลดรูปIR-BytecodeVM-ลง-Cranelift.md`, `DR-V30-B2-02-เทียบ-Cranelift-vs-LLVM-RuntimeOpt.md`)

1. **การเลือก Backend เดียวเริ่มต้น:**
   - **เลือก Cranelift-only (`cranelift-object`):** เมื่อเน้น Iteration Speed, JIT/REPL latency ต่ำ, บิลด์ Rust ล้วนบน Windows MSVC (โค้ด ~200k LoC เทียบ >20M LoC ของ LLVM, ไม่ต้องใช้ C++ build tree 5–20 GB) และยอมรับ `-Cpanic=abort` ได้
   - **เลือก LLVM Side-car (ส่งออก LLVM IR/bitcode ให้ `clang`/`lld-link` ภายนอก):** เมื่อต้องการ Peak AOT Throughput (CGO 2024: Cranelift รันช้ากว่า LLVM-opt +12.1% บน x86-64 และ +27.1% บน ARM64), ต้องการ Windows SEH unwinding หรือ CodeView/PDB แท้ และห้ามลิงก์ `llvm-sys`/`Inkwell` เข้าไบนารีคอมไพเลอร์โดยตรง
2. **โครงสร้าง IR และการลดรูป 2 เส้นทาง (Dual-Path Lowering):**
   - แทรกชั้น **Structured Typed HIR** ระหว่าง Bytecode VM กับ CLIF เพื่อรักษาข้อมูล loop/array/object และรองรับการติด `MemFlags` (`readonly`, `notrap`, `can_move`) สำหรับ LICM/CSE
   - **Typed Fast Path:** เมื่อทราบชนิดคงที่ (`i64`, `f64`, `bool`) ให้ลดรูปเป็น CLIF unboxed พร้อม inline ลำดับคำสั่งใน hot path (บทเรียน Perry: การผลัก hot path ไป runtime call ทำให้ `method_calls` ช้าลง 67.8×)
   - **Dynamic Fallback:** เริ่มด้วย **Scalarized Tagged Pair** `(tag: i8, payload: i64)` หากต้องการ `i64` เต็มบิตโดยไม่ heap-box และปลอดความเสี่ยง NaN collision; หรือเลือก **NaN-boxing** (64-bit) เมื่อมีเบนช์มาร์กยืนยัน โดยต้องใช้ `u32` Arena/Handle Index แทน raw pointer เพื่อความปลอดภัยด้าน Rust aliasing และเปิด `nan_canonicalization` ทุกจุดที่สร้างทศนิยม

### (ข) Salsa Red-Green Early Cutoff
(`DR-V30-B4-03-IncrementalCompilation-Salsa-RedGreen.md`)

1. **สถาปัตยกรรม 4 ชั้นแบบผสม (Hybrid):**
   - **ชั้น 1 (VFS & File-Local IR):** ใช้ VFS (`FileId`) แปลง `\r\n`→`\n` และส่ง batch อะตอมมิก (`take_changes` → `Change::apply`) กัน state desync; ตัด comments/whitespace เป็นกำแพง Early Cutoff แรก
   - **ชั้น 2 (Salsa Semantic Queries):** ใช้ `#[salsa::tracked]`, `Durability`, `#[salsa::accumulator]` แยก diagnostics (เช่น warning ที่ผูกเลขบรรทัด) ออกจากค่าคืนหลักเพื่อไม่ให้การเลื่อนบรรทัดบังคับ type-check ปลายน้ำใหม่
   - **ชั้น 3 (Lowered IR / Codegen):** เทียบ 128-bit StableHash/Fingerprint นอก Salsa; **ไม่แคช ephemeral AIR/MIR** (ทิ้งทันทีหลัง codegen/link ตามแนวทาง Zig) และใช้ `cache promotion` เมื่อแคชระดับ CGU/object
   - **ชั้น 4 (Watch Daemon & LSP):** ทำ view-scoped path containment สำหรับ multi-worktree และ budgeted retry เฉพาะ `salsa::Cancelled` จาก pending write
2. **กฎความถูกต้อง Red-Green:**
   - ลำดับการเดินตรวจ `reads(Q)` ใน `try_mark_green` ต้องตรงกับลำดับที่อ่านจริงในรอบก่อนเสมอเพื่อป้องกัน ICE
   - ห้ามสร้าง mutable solver cache นอก query DAG (บทเรียน `rustc#147825` ที่ทำให้ผล trait solver เปลี่ยนจาก `EvaluatedToAmbig` เป็น `EvaluatedToOk`)

### (ค) Linker & Reproducible Pipeline Flags
(`DR-V30-B2-04-NativeLinker-และ-ReproduciblePipeline.md`)

| เป้าหมายแพลตฟอร์ม | Linker สาย Release | Linker สาย Dev (Opt-in) | Flags & กลยุทธ์ Reproducible |
| :--- | :--- | :--- | :--- |
| **Windows (PE/COFF)** | `lld-link` (ล็อกเวอร์ชัน) | `mold 3.1.0` (เฉพาะ Shadow CI, ห้ามใช้ Release) | `+crt-static`, `/PDBALTPATH:%_PDB%`, `/Brepro`, `/pdbsourcepath:`, แยก `.pdb` เป็น Artifact คู่ขนาน; **ห้าม** ใช้ `rustc_codegen_cranelift` ใน Release Windows |
| **Linux (ELF)** | `ld.lld` (Rust 1.90+ default) | `mold` / `wild` (Dev เท่านั้น) | เป้าหมาย `musl (+crt-static)`, `--reproduce=path` (สำหรับจำลอง link), `llvm-strip -g` |
| **macOS (Mach-O)** | `Apple ld_prime` (Xcode 27+) | `ld64.lld` (> patch `#63961` หาก cross-link) | ใช้ hash-based Build UUID ค่าเริ่มต้น; **ห้าม** ใช้ `-random_uuid` หรือ `-no_uuid`; แยก `.dSYM` ด้วย `dsymutil` |

### (ง) Break-even ของ JIT, AOT และ PGO
(`DR-V30-B2-02-เทียบ-Cranelift-vs-LLVM-RuntimeOpt.md`, `DR-V30-B2-05-PGO-และ-TieredCompilation-VM-JIT-AOT.md`)

1. **เกณฑ์จุดคุ้มทุน (Break-even Threshold):**
   - **CLI / สคริปต์สั้น / Build Tool / Plugin / `wasm32`:** ใช้ **Bytecode VM + AOT-PGO** เท่านั้น (ไม่มี warm-up, RAM ต่ำ; บทเรียน QuickJS-ng: แม้แต่ IC ยังเพิ่ม instruction +3.9% จนต้องถอดออกในงาน build system; `wasm32` ห้าม dynamic codegen ใน linear memory)
   - **Cranelift vs LLVM-opt (จากข้อมูล CGO 2024 Umbra SF10):** บน **x86-64** LLVM-opt คอมไพล์นานกว่า 10.29 s แต่รันเร็วกว่า 0.50 s/รอบ (คืนทุนที่ ~20.6 รอบ); บน **ARM64 M1** คอมไพล์นานกว่า 5.25 s แต่รันเร็วกว่า 3.49 s/รอบ (คืนทุนเร็วที่ ~1.50 รอบ)
   - **Optimizing JIT (เช่น ZJIT):** ใช้ warm-up สูงถึง 35–45 นาที และกิน RAM เพิ่ม +101–125 MiB (ไม่คุ้มสำหรับระบบที่ deploy บ่อยหรือทีมพัฒนาเดี่ยว)
2. **ลำดับขั้นการปรับจูน (Gated Roadmap):**
   - **ขั้น 0:** ปรับจูน Bytecode VM ด้วย flamegraph (pre-allocated buffers / data layout) ให้เสร็จก่อน แล้วจึงเปิด `cargo-pgo` (Instrumented IR PGO) — บทเรียน `seqpacker`: หากไม่จูนโค้ดก่อน PGO ช่วย +15.2% แต่หลังจูนโค้ดด้วยมือ PGO อาจเปลี่ยนเป็น -1.2% จึงต้องวัดผลซ้ำเสมอ
   - **ขั้น 1:** ฝัง Lightweight Profiling Counters ใน VM เพื่อทำ bytecode quickening/superinstructions (ไม่ปล่อยโค้ดเครื่อง) และคุม guard miss rate ให้ต่ำ
   - **ขั้น 2 (ประตู Go/No-Go 4 ข้อก่อนทำ JIT):** (1) งานหลักเป็น CPU-bound ต่อเนื่องระดับวินาที–นาที, (2) แก้ boxing/VM↔Host boundary แล้วยังช้ากว่าเป้า, (3) เป้าหมายเป็น desktop/server ที่มีงบ code signing (ไม่ใช่ iOS/`wasm32`), (4) ทีมพร้อมดูแล W^X (`MAP_JIT`/ACG/SELinux) และ RAM ของ code cache

### (จ) DWARF / PDB / UTF-8 Column Mapping สำหรับ DAP ภาษาไทย
(`DR-V30-B2-06-DWARF-PDB-SourceMap-สำหรับ-DAP-ภาษาไทย.md`)

1. **การแปลงพิกัด 3 หน่วย (Canonical Coordinate Contract):**
   - อักขระไทยใช้ 3 ไบต์ใน UTF-8 แต่ใช้ 1 หน่วย UTF-16 (ยกเว้นสระ/วรรณยุกต์หมวด `Mn` ที่ไม่เพิ่ม `display_col` แต่เพิ่มทั้ง `byte_offset` และ `utf16_col`)
   - ในบรรทัดตัวอย่าง `"ให้ ที่เก็บ = กำไร + 1"` หากส่ง `byte_offset` เข้า DAP โดยตรง เบรกพอยต์จะเลื่อนขวา **+12 ถึง +28 หน่วย** (เทียบ UTF-16) และ **+15 ถึง +32 หน่วย** (เทียบ `display_col`); ส่วนตัวแปร `"ตัวแปรที่หนึ่ง"` มีผลต่างระหว่าง UTF-16 กับ `display_col` ถึง **5 คอลัมน์**
2. **สถาปัตยกรรม DAP-over-DAP Proxy:**
   - ใช้ Thai DAP เดิมเป็นโพรเซสหน้าด่านห่อหุ้ม **CodeLLDB** หรือ **lldb-dap** (หรือ `gdb -i=dap`)
   - Proxy แปลงคอลัมน์ `setBreakpoints`/`stackTrace` ระหว่าง UTF-16 กับหน่วยที่เก็บจริง, คลายชื่อมังเกิลผ่าน Sidecar Map (`.thaimap`), กรองเฟรมรันไทม์, และแปลนิพจน์ไทยใน `evaluate` เป็นคำขออ่านหน่วยความจำ/ตัวแปรโดยตรงแทนการส่งเข้า Clang expression parser
   - **แพลตฟอร์ม Windows:** ส่งออกเป้าหมาย `x86_64-pc-windows-gnu` (COFF + DWARF) ในระยะแรกเพื่อเลี่ยงปัญหา `rustc_codegen_cranelift` ไม่มี debug info บน MSVC และ `ms-pdb` ไม่รับประกันความเข้ากันได้

---

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด (Checklist & Guardrails)

### เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria)
- **Cranelift & ABI:** ทดสอบ `extern "C"` + `#[repr(C)]` + `vmctx` ข้ามแพลตฟอร์ม (Linux/macOS/Windows), รัน differential fuzzing เทียบ `thaicode-vm` กับ `thaicode-backend-cranelift`, และยืนยัน `cargo-audit` ผ่านพ้น CVE ปี 2026 (`DR-V30-B2-01`)
- **Incremental Determinism:** รัน equivalence harness (แนวทาง Zig `incr-check.zig`) เทียบผล AST, diagnostics และ output artifact ของ incremental build กับ clean build ให้ตรงกัน 100% ทุกขั้นของการแก้ไฟล์; วัด RSS หลังแก้ต่อเนื่อง 100+ ครั้ง (`DR-V30-B4-03`)
- **Reproducible Bit-Exact Build:** รัน Release Build บน 2 โฟลเดอร์, 2 ช่วงเวลา และเครื่องที่มีจำนวนคอร์ CPU ต่างกัน ภายใต้ `SOURCE_DATE_EPOCH` และ `argv[0]` คงที่ แล้วตรวจ SHA-256 ของไฟล์ปฏิบัติการหลักและ `.pdb`/`.dSYM` ให้ตรงกันทุกไบต์ (`DR-V30-B2-04`)
- **Performance & PGO:** แยกวัด 4 คอลัมน์ (parse, HIR, codegen, link), ขนาดไบนารี stripped, cold start และ steady-state execution บน Windows MSVC โดยวัดซ้ำทั้งก่อนและหลังเปิด `cargo-pgo` (`DR-V30-B2-02`, `DR-V30-B2-05`)
- **Thai DAP & DWARF:** ทดสอบ `setBreakpoints`, `stackTrace`, `variables`, `evaluate` กับสตริงที่มีสระบนล่าง/วรรณยุกต์หมวด `Mn` และสระอำ (`ำ`, `U+0E33` หมวด `Lo`) พร้อมเปิด `LLDBDAP_LOG` ตรวจความถูกต้องของ JSON-RPC UTF-8 (`DR-V30-B2-06`)

### ข้อห้ามเด็ดขาด (Guardrails)
- **ห้าม** ดูแล Cranelift และ LLVM ควบคู่กันตั้งแต่วันแรก หรือลิงก์ `llvm-sys`/`Inkwell` เข้าสู่ไบนารีหลัก (`DR-V30-B2-02`)
- **ห้าม** ซ่อน fast-path tag checks หรือ inline allocation ไว้หลัง function call boundary ใน CLIF (`DR-V30-B2-01`, `DR-V30-B2-02`)
- **ห้าม** ใช้ `try_call` ใน Cranelift สำหรับงานข้ามแพลตฟอร์มที่มีเป้าหมาย Windows (`DR-V30-B2-01`)
- **ห้าม** สร้าง mutable solver cache นอก query DAG ของ Salsa หรือเปิด disk incremental cache เป็นค่าเริ่มต้นใน CI (`DR-V30-B4-03`)
- **ห้าม** นำ `mold 3.1.0` (Windows/macOS Beta) หรือ `rustc_codegen_cranelift` เข้า Release Pipeline บน Windows และ **ห้าม** เปิด `-random_uuid` / `-no_uuid` บน macOS (`DR-V30-B2-04`)
- **ห้าม** เปิด JIT compiler ก่อนผ่านประตู Go/No-Go 4 ข้อ หรือดึงโค้ด JIT/Cranelift เข้าสู่ target `wasm32` (`DR-V30-B2-05`)
- **ห้าม** ส่ง `byte_offset` หรือ `display_col` เข้าฟิลด์คอลัมน์ของ DAP โดยไม่แปลงเป็น `utf16_col` และ **ห้าม** ส่งชื่อภาษาไทยดิบเข้า Linker Symbol Table (`DR-V30-B2-06`)

---

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

- **[Information Gap] เบนช์มาร์กตรงของภาษา Bytecode พลวัตบน Cranelift AOT vs Interpreter:** ยังไม่มีตัวเลขเทียบตรง (apples-to-apples) สำหรับเวลาคอมไพล์ AOT, RAM และ steady-state บนชุดทดสอบเปิดเผยของภาษาพลวัต; รวมถึงขาดวิธีมาตรฐานในเอกสารทางการสำหรับการจัดการ NaN-boxed GC Roots ใน `stack_map` (`DR-V30-B2-01`)
- **[Information Gap] ขนาดไบนารีปลายทาง (Binary Size) & ฟีเจอร์ปี 2025–2026:** ไม่มีตารางเปรียบเทียบขนาดไฟล์ `.exe`/`.wasm` ระหว่าง Cranelift กับ LLVM บน workload เดียวกัน, ไม่มีตัวเลข Benchmark ของ single-pass regalloc (Wasmtime 28.0) และ LLVM 22 Speculative Devirtualization, และไม่มีผลวัด hash reproducibility ระหว่าง `cargo build --locked` กับ LLVM บน Windows MSVC (`DR-V30-B2-02`)
- **[Information Gap] ประสิทธิภาพ Salsa `#[tracked(persist)]` & Head-to-Head RAM:** ยังไม่มีผล benchmark อิสระ, การจัดการ schema versioning, หรือการรองรับ lazy per-query loading ของ `persistence` ใน Salsa รวมถึงขาดผลวัด RAM เชิงปริมาณระหว่าง Salsa, `comemo v0.5` และ `rustc` บนชุดทดสอบเดียวกัน (`DR-V30-B4-03`)
- **[Information Gap] Reproducible Linker Flags & Defender FP:** ไม่พบเอกสาร Microsoft Learn ยืนยันขอบเขต `/Brepro`, `/NOCOFFGRPINFO`, `/NOVCFEATURE` อย่างเป็นทางการ, ไม่พบผลทดสอบ Bit-exact multi-thread (`--threads=1` vs `N`) ของ `mold 3.1.0`/`wild`, และไม่มีการศึกษาควบคุมตัวแปรผลของ `lld-link`/`+crt-static`/`llvm-strip` ต่อ Windows Defender False Positives (`DR-V30-B2-04`)
- **[Information Gap] จุดคุ้มทุน Rust VM & JIT RWX vs Defender:** ไม่มีตัวเลข crossover iterations เฉพาะของ Rust Bytecode VM เทียบ Copy-and-Patch/Winch/Cranelift, ไม่พบผลทดสอบผลกระทบของ JIT RWX (`VirtualProtect`) ต่อ Windows Defender ML false positives, และยังไม่ยืนยันผล `become` (`explicit_tail_calls`) บน `rustc` ปี 2026 หรือ IR PGO บน `wasm32` (`DR-V30-B2-05`)
- **[Information Gap] DWARF v5 / ECMA-426 / PDB กับอักขระไทย Mn:** เอกสาร DWARF v5/v6 และ ECMA-426 ที่ตรวจสอบได้ยังไม่ระบุประโยคบรรทัดฐานเรื่องหน่วยคอลัมน์สำหรับอักขระไทยหมวด `Mn` (`DW_AT_decl_column` / `DW_LNS_set_column` / VLQ), CodeView/PDB ไม่มีหลักฐานยืนยันการตีความ UTF-8 ภาษาไทย, และ Wasmtime `#12677` (ตัวแปรท้องถิ่นแสดง `"no location"`) ยังเปิดค้างอยู่ (`DR-V30-B2-06`)
- **[UNVERIFIED — DROP] โมดูลภายนอกที่ยังไม่พบซอร์สโค้ดอ้างอิง:** สถาปัตยกรรมภายใน 4 ชั้นจริงของ ThaiCode, ตัวตนของ `pdbgen`, และรายงาน Rust Debugging Working Group (2022–2026) ไม่พบหลักฐานยืนยันในเอกสารชุดนี้ จึงไม่นำมาอ้างอิงเป็นข้อกำหนด (`DR-V30-B4-03`, `DR-V30-B2-06`)
