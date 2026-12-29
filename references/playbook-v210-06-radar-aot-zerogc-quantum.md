# สรุปเรดาร์ตั้งต้นสำหรับ AOT (Cranelift vs LLVM), Zero-GC และ Quantum Circuit DSL (OpenQASM 3 / QIR)

คู่มือปฏิบัติการระดับกลั่นกรอง (Tier 2 Distilled Playbook) จาก `DR-V21-14-เรดาร์-AOT-และ-ZeroGC.md` และ `DR-V21-15-สำรองอุดช่องโหว่-หรือเรดาร์ควอนตัม.md` เท่านั้น

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน (Hard Rules & Standard Parameters)

### 1.1 เรดาร์ AOT Backend และ Zero-GC (`DR-V21-14-เรดาร์-AOT-และ-ZeroGC.md`)
- **ตัวเลือกหลัก Release Binary:** ใช้ **LLVM** (~20M LOC, C++) แทน **Cranelift** (~0.2M LOC, Rust, Apache-2.0) ซึ่งใช้สื่อกลางชั้นเดียว (Single-layer IR) ไม่มี Bitcode และ Assembler/Disassembler
- **ข้อแลกเปลี่ยน Cranelift vs LLVM:** จากกรณีศึกษา Perry, LLVM เพิ่มเวลาคอมไพล์เพียง **20–50 ms (~8–19%)** แต่ Cranelift ขาด Loop Vectorization, LICM, GVN, SCCP, List Scheduling หลัง `aegraph`, ไม่รองรับ **32-bit/`arm64_32`**, SIMD จำกัดกำลังสอง **ไม่เกิน 256** และมีจุดไม่เข้ากันของ ABI บน `arm64` กับ Stack Unwinding
- **บทเรียนรอยต่อรันไทม์ (Runtime Boundary):** หากเรียก Opaque Runtime Call ในลูปหลัก LLVM จะปรับแต่งไม่ได้ (Perry v0.5.0 ช้าลง ~2.3 เท่า: 505 ms → 1,156 ms; `method_calls` ช้ากว่า Cranelift เกือบ **70 เท่า**)
- **สถานะ Zero-GC (ธ.ค. 2026):** ยังไม่มีตัวเลือกเดียวที่ปลอดภัยเชิงสถิต พร้อมใช้ Production และรองรับกราฟครบ
  - **Vale:** ยุติโครงการแล้ว (Archived)
  - **Valen:** Group Borrowing (ปี 2026) ยังไม่รองรับ Closures ใน Borrow Check และไร้ Benchmark
  - **Hylo:** Mutable Value Semantics (MVS) คอมไพเลอร์และ Stdlib ยังอยู่ระยะเริ่มต้น
  - **Zig (0.14–0.16):** ใช้ Arena/Unmanaged `.empty` ตรวจตอนรันผ่าน `DebugAllocator`
  - **Salt:** First-Class Arena ตรวจด้วย Z3 (<1 ms) เฉพาะงาน Allocate-in-Bulk

### 1.2 เรดาร์ Quantum Circuit DSL (`DR-V21-15-สำรองอุดช่องโหว่-หรือเรดาร์ควอนตัม.md`)
- **เป้าหมายหลักและเป้าหมายรอง:** ใช้ Shared Typed Circuit IR ส่งออก **OpenQASM 3.0** (`OPENQASM 3.0;`, `include "stdgates.inc";`, `allow_aliasing=False`) เป็น Primary Target และ **QIR v2 Base Profile** เป็น Secondary Target
- **ขนาดแพ็กเกจ QIR Runtime:** ใช้ Prebuilt Wheels เลี่ยงปัญหา LLVM 14/17/18/20 ไม่ตรงกัน
  - `pyqir` **0.12.9**: 1.9–2.3 MB/ไฟล์ (รวม 12 ไฟล์ 25.0 MB)
  - `qirrunner` **0.9.7**: 16.2–33.4 MB/แพลตฟอร์ม (รวม 6 ไฟล์ 137.0 MB)
- **ข้อกำหนด QIR v2 Base Profile:**
  - บังคับ **4 Basic Blocks** (`entry → body → measurements → output`) เชื่อมด้วย Unconditional `br`
  - อนุญาตเฉพาะ **5 คำสั่ง LLVM IR**: `call`, `br`, `ret`, `inttoptr`, `getelementptr inbounds`
  - Entry Point คืน `i64 0` พร้อม **5 Attributes บังคับ**: `"entry_point"`, `"qir_profiles"="base_profile"`, `"required_num_qubits"`, `"required_num_results"`, `"output_labeling_schema"`
  - ตั้ง `dynamic_qubit_management` และ `dynamic_result_management` เป็น `false`
- **ชื่อภาษาไทย (Thai Identifier & Lexing):** LLVM IR/MLIR รับเฉพาะ ASCII (`[a-zA-Z0-9._-]`) จึงต้องใช้ **Deterministic ASCII Name Mangling** (`q_0`, `c_0`, `g_custom_0`, ป้าย `"r0"`) คู่ **Source Map** ฝั่ง Host; Frontend บังคับตัวคั่นชัดเจนและนับ Column Span จาก Grapheme Cluster

## 2. ตารางตัดสินใจและจุดเปลี่ยนสถาปัตยกรรม (Decision Table & Workflow Steps)

### 2.1 จุดเปลี่ยน VM → AOT → Zero-GC (`DR-V21-14-เรดาร์-AOT-และ-ZeroGC.md`)

| ระยะเปลี่ยนผ่าน | เกณฑ์และสถาปัตยกรรมเป้าหมาย | ข้อกำหนดที่ต้องล็อกตั้งแต่วันแรก |
| :--- | :--- | :--- |
| **v1.x–v2.x (VM + Optional Typing)** | คง Static Subset แบบ Unboxed Value Types มี Lexical Scope และจุด Drop ชัดเจน | แยก Dynamic `?` จาก Top Type (`~`); แยก Type จาก `let`/`inout`/`sink`/`set` และ `mut`; แยก Allocator จาก Struct Layout; ตัดฟีเจอร์ทำลาย AOT (เช่น `Symbol.species`); ใส่ตัวนับ Cast Boundary และ Metadata แบบ Stack Maps |
| **v3.0+ (AOT Backend)** | เริ่มต้นแบบบน Cranelift ได้เพื่อวนรอบเร็ว แล้วรวมศูนย์สู่ **LLVM** ตัวเดียวสำหรับ Release | ใช้ Portable Typed HIR; ห้าม Opaque Runtime Call ใน Hot Path; เลี่ยง ABI/Intrinsic เฉพาะ Cranelift |
| **v4.0+ (Zero-GC)** | ใช้ **Region/Arena Allocation** (+ Scope-Check แบบ Salt หรือ `DebugAllocator`) เป็นฐาน | ประเมิน **MVS (Hylo)** หรือ **Group Borrowing (Valen)** ใหม่เมื่อมี Benchmark และ Production Usage |

### 2.2 จุดตั้งต้น Quantum Circuit DSL 3 ระยะ (`DR-V21-15-สำรองอุดช่องโหว่-หรือเรดาร์ควอนตัม.md`)

| ระยะ | สถาปัตยกรรมและโหมดเป้าหมาย | เกณฑ์ตรวจรับ (Acceptance Gate) |
| :--- | :--- | :--- |
| **1. MVP & Portable Core** | Frontend ไทย → Typed Circuit IR (Tier 1: Static Qubits, เกตพกพา 24 เกตอ้างอิง Agentic-MLIR_QIR, `barrier`, Terminal Measure) → ASCII Mangler + Source Map → **OpenQASM 3.0** | Round-trip ผ่าน `qiskit.qasm3` (โหมดปกติ) หรือ `openqasm3_parser` บนวงจร Bell/GHZ และชี้ Error ภาษาไทยตรงตำแหน่ง |
| **2. Dual-Backend QIR v2** | เพิ่ม Backend **QIR v2 Base Profile**; แยกโหมด `portable-base` vs `openqasm3-dynamic` | ผล `pyqir` 0.12.9 + `qir-runner` 0.9.7 ตรงกับ OpenQASM 3.0 ทุกวงจร Tier 1 และปฏิเสธคำสั่ง Dynamic ใน `portable-base` ก่อน Lowering |
| **3. Dynamic & Cloud** | เปิด `openqasm3-dynamic` (`if`/`else`, `for`, `while`, `switch`, `reset`, `delay`) + เชื่อม MQT Core v4.1.0 (ระวัง Flag QIR 2.1 vs 2.0) | แสดงจำนวนเกต/Circuit Depth ก่อน-หลัง Transpile พร้อมแนบข้อจำกัดฮาร์ดแวร์จากผู้ให้บริการโดยตรง |

## 3. เช็กลิสต์ตรวจรับและข้อห้ามเด็ดขาด (Checklist & Guardrails)

### เช็กลิสต์ตรวจรับ (Acceptance Checklist)
- **AOT/HIR:** HIR แยกจาก Backend, ไม่มี Opaque Runtime Call ในลูปหลัก, มีตัวตรวจนับ Boundary Cast และไม่ฝัง Allocator Pointer ใน Core Type (`DR-V21-14-เรดาร์-AOT-และ-ZeroGC.md`)
- **Quantum Frontend:** ตรวจ Static 3 ข้อก่อน Lowering: (1) ห้ามใช้ Qubit ซ้ำในเกตหลาย Qubit, (2) ห้าม Unitary Gate หลัง Measurement ใน `portable-base`, (3) ตรวจขอบเขตดัชนีและจำนวน Qubit คงที่ (`DR-V21-15-สำรองอุดช่องโหว่-หรือเรดาร์ควอนตัม.md`)
- **QIR & Mangling:** ครบ 4 Basic Blocks, 5 Attributes, Output Label เป็น ASCII และ Source Map แปลงคืนชื่อไทยฝั่ง Host ได้ครบ (`DR-V21-15-สำรองอุดช่องโหว่-หรือเรดาร์ควอนตัม.md`)

### ข้อห้ามเด็ดขาด (Guardrails)
- **ห้ามดูแลสอง AOT Backend ถาวร:** คูณต้นทุน ABI/บั๊กเป็น 2 เท่า และห้ามผสมออบเจกต์ข้าม Backend บน `arm64` (`DR-V21-14-เรดาร์-AOT-และ-ZeroGC.md`)
- **ห้ามปะ Ownership ทับภาษาที่ Copyable โดยปริยายทีหลัง:** เลี่ยงทางตันแบบ Swift 6 `~Copyable` และห้ามผูกสเปก v4.0+ กับ Vale, Valen หรือ Hylo (`DR-V21-14-เรดาร์-AOT-และ-ZeroGC.md`)
- **ห้ามเชื่อตัวเลข Benchmark บล็อกผู้พัฒนาโดยไม่วัดซ้ำ:** ตัวเลข 24.6x ของ Perry ถูกถอนเองเมื่อ ก.ย. 2026 (`DR-V21-14-เรดาร์-AOT-และ-ZeroGC.md`)
- **ห้ามส่งออกฟีเจอร์ที่ปลายทางไม่รองรับเป็นค่าเริ่มต้น:** ห้าม `allow_aliasing=True`, ห้ามใช้ built-in `pow` (Deprecated ใน 3.1.0), ห้ามส่งออก `defcal` ค่าเริ่มต้น, ห้ามตั้งเป้า OpenQASM 3.2 และห้ามอ้างว่าโค้ดเดียวรันได้ทุก QPU (`DR-V21-15-สำรองอุดช่องโหว่-หรือเรดาร์ควอนตัม.md`)

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป ([Information Gap] / [UNVERIFIED — DROP])

- **[Information Gap — สเปกสาธารณะของ ThaiCode]:** ไม่พบเอกสารสถาปัตยกรรม/ระบบ Type ของ ThaiCode ในแหล่งสาธารณะ (พบเพียงคลัง `Temicide/thcode` ที่ไร้รายละเอียดเทคนิค) (`DR-V21-14-เรดาร์-AOT-และ-ZeroGC.md`)
- **[Information Gap — Benchmark & ฟีเจอร์ Cranelift (2024–2026)]:** ขาดผลเทียบอิสระ Cranelift (`aegraph`+`regalloc2`) vs LLVM `-O2`/`-O3` และขาดเอกสารยืนยัน LTO, PGO, PDB หรือ Auto-Vectorization ของ Cranelift (`DR-V21-14-เรดาร์-AOT-และ-ZeroGC.md`)
- **[Information Gap — Benchmark จริงของ Valen/Hylo/mypyc/Codon/Hermes V1/Roc]:** Valen และ Hylo ยังไร้ผลวัดเทียบ Rust/C++, ไม่มี Benchmark ปี 2024–2026 ของ mypyc/Codon, ไม่พบเอกสารยืนยันสถานะ default ของ Hermes V1 และไร้ตัวเลขทางการเหตุผลย้ายไป Zig ของ Roc (`DR-V21-14-เรดาร์-AOT-และ-ZeroGC.md`)
- **[Information Gap — QIR Adaptive Profile & PennyLane/Catalyst]:** ไม่พบเอกสารต้นฉบับ PennyLane/Catalyst (2023–2026) และเห็นเพียง PR #62 ของ `Adaptive_Profile.md` จึงยังแมป Dynamic QIR ไม่ได้ (`DR-V21-15-สำรองอุดช่องโหว่-หรือเรดาร์ควอนตัม.md`)
- **[Information Gap — Regex Identifier OpenQASM 3, วันเผยแพร่รุ่น & QPU Matrix]:** ไม่พบ Regex ฉบับเต็มใน `qasm3Lexer.g4`/`oq3_lexer` (ยืนยันเฉพาะ `π`, `τ`, `e`), ไม่พบวันเผยแพร่เดิม OpenQASM 3.1.0 กับ Qiskit 0.33–2.2 และขาด Matrix ฟีเจอร์ล่าสุดจาก IBM, AWS Braket, IonQ, Rigetti และ Quantinuum (`DR-V21-15-สำรองอุดช่องโหว่-หรือเรดาร์ควอนตัม.md`)
