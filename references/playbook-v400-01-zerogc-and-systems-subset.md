# คู่มือปฏิบัติการ AI Agent (Tier 2): Zero-GC Memory Safety, Escape Analysis / Hybrid Memory และ Systems Subset ภาษาไทยอ่านง่าย (ThaiCode สาย D1)

> **ขอบเขตแหล่งข้อมูล**: สกัด 100% จาก `DR-V40-D1-01-เทียบ-ZeroGC-Rust-Zig-Hylo-Vale.md`, `DR-V40-D1-02-EscapeAnalysis-และ-HybridMemory-ลดภาระ-Lifetime.md` และ `DR-V40-D1-03-ออกแบบ-SystemsSubset-ภาษาไทยอ่านง่าย.md`

---

## 1. สรุปกฎเหล็กและค่าพารามิเตอร์มาตรฐาน

* **เกณฑ์ประสิทธิภาพและภาระทางปัญญาของ Ownership (Rust NLL vs Polonius)**: Rust NLL ทำความเร็วมัธยฐาน **0.99×–1.03×** ของ C และใช้หน่วยความจำสูงสุด (Peak RSS) **1.03×–1.10×** ของ C (ต่างไม่เกิน **1.1 MiB**), แต่นักพัฒนา **83%** พบว่าใช้งานยากและ **42%** กังวลระยะเวลาสร้างผลงาน; ในฝั่ง LLM (Multi-LCB 2026) ค่า **Pass@1** บน Python เกิน **60%** แต่ร่วงต่ำกว่า **30%** บน Rust; ส่วน Polonius Alpha (Nightly ส.ค. 2026) เพิ่มเวลาคอมไพล์เฉลี่ย **1.4%** บน 20,000 crates (75% เพิ่มต่ำกว่า **2%**) (`DR-V40-D1-01-เทียบ-ZeroGC-Rust-Zig-Hylo-Vale.md`)
* **เกณฑ์ความเร็วเทียบกับขอบเขตความปลอดภัยของ Zig และ Vale**: Zig ReleaseSafe ช้ากว่า ReleaseFast **16%–17%** (1.159×–1.173×) และ **ไม่ป้องกัน Use-After-Free (UAF) หรือ Double-Free**; ส่วน Vale Generational References (รายงานผู้พัฒนา พ.ย. 2022) มีต้นทุน CPU **+2% ถึง +10.84%** บน terrain generator และใช้หน่วยความจำเพิ่ม **+8 bytes** ต่อ allocation และต่อ non-owning reference (`DR-V40-D1-01-เทียบ-ZeroGC-Rust-Zig-Hylo-Vale.md`)
* **ค่ามาตรฐานการลดภาระ Lifetime และ Precise RC**: Koka Perceus ช้ากว่า `C++ std::map` **ไม่เกิน 10%** (rbtree 42M insertions) แต่เปิด **Atomic RC** ช้าลง **5%–59%** (rbtree–nqueens) และ `cfold` แบบปิด optimization ใช้หน่วยความจำน้อยกว่าแบบ Reuse เต็มรูปแบบ **11%**; Koka FP² (`fip`) รับประกันเชิงสถิต **0 allocations / 0 deallocations** และสแต็ก **O(1)** (เช็ก dynamic reuse บนข้อมูลแชร์ช้าลง **~1%**); Lean 4 `const_fold` เร็วกว่า OCaml 4.10 **5.11×** และเร็วกว่า Swift 5.1.1 **6.30×**; ตัวตรวจ Linear Types + Lexical Regions ของ Austral ใช้โค้ด OCaml เพียง **~600 บรรทัด** (`DR-V40-D1-02-EscapeAnalysis-และ-HybridMemory-ลดภาระ-Lifetime.md`)
* **กฎคงคำสงวนหลัก 21 คำและหน่วยพิกัดภาษาไทย**: สาย D1 ต้องเป็น **ชุดย่อยภายใต้โหมดคอมไพล์และโปรไฟล์ระดับโมดูล (Compilation-Mode and Module-Contract Subset)** โดยคงจำนวนคำสงวนหลักที่ **21 คำ** อย่างถาวร, ใช้ **กลุ่มอักขระที่ผู้ใช้รับรู้ (Extended Grapheme Clusters)** เป็นหน่วยนับคอลัมน์/Span ของคอมไพเลอร์, และจำกัดตัวอย่างโค้ดในคำสั่ง `--อธิบาย` ไม่เกิน **8–10 บรรทัด** (`DR-V40-D1-03-ออกแบบ-SystemsSubset-ภาษาไทยอ่านง่าย.md`)

---

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ (Decision Table / Workflow Steps)

### 2.1 เปรียบเทียบแบบจำลอง Zero-GC Memory Safety 4 แนวทางหลัก

| แบบจำลอง / ภาษา | กลไกความปลอดภัยหลัก | ต้นทุน Runtime / Memory | จุดเด่นต่อมนุษย์และ AI/LLM | ข้อจำกัดสำคัญ | แหล่งที่มา |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Ownership & Borrowing** (Rust NLL / Polonius) | บังคับ Ownership/Lifetime เชิงสถิต กัน UAF, Double-Free, Data Race | CPU 0.99×–1.03× C; Peak RSS 1.03×–1.10× C | ไร้ GC เร็วระดับ C แยกบล็อก `unsafe` ชัด | ภาระทางปัญญาสูง (83%); LLM Pass@1 < 30%; เขียน Graph/DLL ยาก | `DR-V40-D1-01` |
| **Region / Explicit Allocator** (Zig ReleaseSafe) | ส่ง `std.mem.Allocator` ชัดเจน + ตรวจ Bounds/Overflow ตอนรัน | ช้ากว่า ReleaseFast 16%–17% (บางเคอร์เนลสูงกว่า) | คุม Memory Layout ตรงไปตรงมา ไม่มี hidden allocation | **ไม่กัน UAF/Double-Free**; ไม่มีเส้นแบ่ง `safe`/`unsafe` | `DR-V40-D1-01` |
| **Mutable Value Semantics (MVS)** (Hylo) | ข้อมูลเป็น Value Type; ใช้ `inout` (&) บังคับ Exclusive Access + Subscripts | ยังขาด Benchmark อิสระ | ตัด `<'a>` และ regions ออกทั้งหมด ไม่เกิด Data Race | ข้อจำกัดสูง (restrictive) ใน Graph/Observer; Tooling ยังพัฒนา | `DR-V40-D1-01` |
| **Generational References / HGM** (Vale) | Single Ownership + ตรวจ Generation ID ตอน dereference; HGM ตัดเช็กซ้ำซ้อน | CPU +2%–10.84% (คำกล่าวอ้างผู้พัฒนา); +8 bytes/ref | ไม่มี Borrow Checker; เขียน Graph/DLL/Observer ได้ตรงๆ | มี Overhead ตอนรัน/หน่วยความจำ; ขาด Benchmark อิสระหลายงาน | `DR-V40-D1-01`, `DR-V40-D1-02` |

### 2.2 สถาปัตยกรรมลูกผสม 3 ชั้น และวิธีลดภาระ Lifetime Annotation

สาย D1 เลือกใช้ **โมเดลลูกผสม 3 ชั้น (Three-Tier Hybrid Model)** ที่ผสานผลลัพธ์จาก `DR-V40-D1-01` และ `DR-V40-D1-02`:
1. **ชั้นเริ่มต้น (Default Path — MVS + Second-Class Values)**: กำหนดให้ข้อมูลทั่วไปเป็น Value Type (MVS) ผ่านพารามิเตอร์ `อ่านอย่างเดียว (read/let)`, `แก้ไขได้ (inout/mut)`, `โอนสิทธิ์ (sink/owned)` และกำหนดให้ Reference/Slice ชั่วคราวเป็น **ค่าชั้นสอง (Second-Class Values `@local`)** ตามกฎ 3 ข้อของ Osvald et al. (ห้ามเก็บใน Heap Struct, ห้ามถูก Escaping Closure จับ, ห้าม Return ออกนอก Scope) เพื่อตัด `<'a>` ทิ้งจากโค้ดทั่วไป (`DR-V40-D1-01`, `DR-V40-D1-02`, `DR-V40-D1-03`)
2. **ชั้นโครงสร้างซับซ้อน (Arena / Generational Handles)**: สำหรับ AST, Graph, Doubly-Linked List หรือ Observer ให้ใช้ **Explicit Arena / Region** ผูก Lexical Scope ของผู้เรียก ร่วมกับ **Safe Generational Handles** (Pointer/Index + Generation ID) เพื่อป้องกัน Dangling Pointer โดยไม่ต้องพึ่ง GC และเลี่ยงต้นทุน Atomic RC (5%–59%) (`DR-V40-D1-01`, `DR-V40-D1-02`)
3. **ชั้นเพิ่มประสิทธิภาพและทรัพยากรระบบ (Opt-in Static Elision + Linear Handles)**: ใช้ **การอนุมานการยืม (Borrow Inference)** แบบ Lean 4/Roc ลบคำสั่ง RC บนพารามิเตอร์อ่านอย่างเดียว, ใช้ `drop-reuse` เฉพาะโหมด Opt-in หรือจำกัดด้วย Frame Bound, ใช้ **Linear Handles** แบบ Austral (~600 บรรทัด) กับ File/Socket/Lock และแยก **บล็อกไม่ปลอดภัยที่ตรวจสอบได้ (Auditable `unsafe`)** ไว้เฉพาะชั้น Platform/Driver (`DR-V40-D1-01`, `DR-V40-D1-02`, `DR-V40-D1-03`)

### 2.3 แนวทางแยก Systems Subset โดยคง 21 คำสงวนหลักและแผนดำเนินการ

* **กลไกเพิ่มคำสงวนเป็นศูนย์ (`Subset, Not a Dialect`)**: ใช้ **แอตทริบิวต์ส่วนหัวโมดูล (Module-Header Attribute)** (เช่น `# [โหมด: D1]` / `# [โปรไฟล์: D1_ห้ามจองฮีป, ห้ามเรียกซ้ำ, ห้ามแพนิก]`) ร่วมกับ **เนมสเปซคอมไพล์ไทม์เดียว (`@builtin` เช่น `@ตรวจตอนคอมไพล์(...)`)** แทนการแตกคำสงวนแบบ `def`/`fn` ใน Mojo (ที่ถูกถอดใน Mojo 1.1) หรือการเปลี่ยนความหมายเลขจำนวนเต็มเงียบๆ แบบ `@micropython.viper` (`DR-V40-D1-03-ออกแบบ-SystemsSubset-ภาษาไทยอ่านง่าย.md`)
* **แผนดำเนินการ 3 ระยะ (Phased Rollout)**: (1) ล็อกแฟล็กโหมด D1, `@builtin`, ชนิดคืนค่า `ผลลัพธ์ (Try/Result)` ไร้ฮีป และตัวนับ Span แบบ Extended Grapheme Cluster พร้อม `UI tests (//~ ERROR)` → (2) เปิดตัวตรวจผลกระทบเชิงคงที่ (**Static Effect Checker**) ทำงานเหมือนกันทั้ง Debug/Release และ **Dual-Layer JSON Diagnostics** → (3) เปิด MVS ไร้ `<'a>`, กั้น AI ไม่ให้ใช้ `unsafe` และวัดผลเชิงประจักษ์เฉพาะภาษาไทย (`DR-V40-D1-03-ออกแบบ-SystemsSubset-ภาษาไทยอ่านง่าย.md`)

---

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด (Checklist & Guardrails)

### 3.1 ตารางบังคับข้อห้าม 3 ประการในโหมด D1 (`DR-V40-D1-03`)

| ข้อห้ามในโหมด D1 | กลไกตรวจสอบเชิงคงที่ (Debug & Release ต้องตรงกัน) | ทางเลือกที่คอมไพเลอร์ต้องแนะนำให้ผู้ใช้/AI |
| :--- | :--- | :--- |
| **ห้ามจองฮีป** | ตรวจเชิงสืบเนื่อง (Transitive Static Effect Check) ปฏิเสธการจองไดนามิกแฝง/Escaping Closure; ต้องประกาศสัญญาใน API สาธารณะ | ใช้บัฟเฟอร์จองล่วงหน้า (`readinto` / Slice คงที่) หรือส่ง Allocator ชัดเจนหากโปรไฟล์อนุญาต |
| **ห้ามเรียกซ้ำ** | บังคับ Profile Restriction ห้ามวัฏจักรการเรียกฟังก์ชันและจำกัด Indirect Call (เว้นแต่มีคำสั่งรับรองขอบเขต Stack) | แปลงเป็นลูปวนซ้ำแบบชัดเจนที่ใช้หน่วยความจำคงที่ |
| **ห้ามแพนิก** | ปฏิเสธตัวดำเนินการดัชนี/เลขคณิตที่อาจ Panic โดยปริยาย; แยก `abort` ออกจาก `panic` ชัดเจน | บังคับใช้เมธอดคืนชนิด `ผลลัพธ์ (Result/Try)` แทนดัชนีตรงๆ หรือ `.unwrap()` |

### 3.2 เช็กลิสต์ตรวจรับ (Acceptance Criteria) และข้อห้ามเด็ดขาด (Guardrails)

* **เช็กลิสต์ตรวจรับอัตโนมัติ**:
  * [ ] คอมไพเลอร์โหมด D1 ให้ผลลัพธ์เชิงอรรถศาสตร์ (Semantics) เหมือนโหมดปกติทุกประการ (`DR-V40-D1-03`)
  * [ ] ตัวตรวจข้อห้าม 3 ประการทำงานสม่ำเสมอทั้งโหมด Debug และ Release (`DR-V40-D1-03`)
  * [ ] สัญญา **Dual-Layer Diagnostics** ส่งออกช่องทางมนุษย์ (ไทยกระชับ + ศัพท์อังกฤษในวงเล็บ + `--อธิบาย` ≤ 8–10 บรรทัด) และช่องทางเครื่อง (`--รูปแบบ=json` มีฟิลด์ `code`, `severity`, `violated_contract`, `primary_span`, `cause_chain`, `repair_applicability`, `suggested_patches`) โดยนับตำแหน่ง Span ด้วย **Extended Grapheme Clusters** (`DR-V40-D1-03`)
  * [ ] ตั้ง **ชุดทดสอบภายใน (Internal Eval Harness)** วัด 4 เมตริก: `allocs/op`, จำนวน `inc/dec` & Reuse Hit Rate, Peak Working Set (เปิด vs ปิด Reuse), และ First-pass Compile Success Rate / `Pass@1` ของ AI บนโจทย์ Buffer, Parser, Graph/DLL/Tree (`DR-V40-D1-01`, `DR-V40-D1-02`)
* **ข้อห้ามเด็ดขาด (Guardrails)**:
  * **ห้าม** ใช้การพิสูจน์ระดับ Linker/Optimizer แบบ `dtolnay/no-panic` เป็นฟีเจอร์หลักของภาษา (พังใน Debug Mode, ไม่เสถียรข้ามรุ่นคอมไพเลอร์, ไม่แน่นอนกับ `abort`) (`DR-V40-D1-03`)
  * **ห้าม** แนะนำ `unsafe` หรือ Escape Hatch เป็นทางแก้แรกในข้อความวินิจฉัยหรือ `suggested_patches` และห้ามเปิด `unsafe` แบบไร้ขอบเขตระดับโมดูล (`DR-V40-D1-03`)
  * **ห้าม** เปลี่ยนพฤติกรรมเลขจำนวนเต็มล้นรอบเงียบๆ (แบบ `@micropython.viper`), ห้ามเพิ่มคำสงวนเกิน 21 คำ และห้ามใช้คำกำกวมเช่น `"illegal"` หรือชื่อสมมติ `foo`/`bar` ในข้อความ Error (`DR-V40-D1-03`)

---

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

* **`[Information Gap]` รายละเอียดภาษาและฮาร์ดแวร์เป้าหมาย ThaiCode D1**: ยังไม่มีรายชื่อจริงของ **21 คำสงวนหลัก**, ข้อกำหนดฮาร์ดแวร์เป้าหมาย (ขนาด RAM / สถาปัตยกรรม CPU), กลไกตรวจ **Call Graph** สำหรับการห้ามเรียกซ้ำในหัวข้อ 3.5, และผลวัดเชิงประจักษ์เฉพาะภาษาไทยสำหรับ LLM ต่อภาษาของข้อความแจ้งข้อผิดพลาด (`DR-V40-D1-03-ออกแบบ-SystemsSubset-ภาษาไทยอ่านง่าย.md`)
* **`[Information Gap]` ข้อมูล Benchmark อิสระและตัวเลขดิบของทางเลือก Zero-GC**: ขาด Benchmark ข้ามแพลตฟอร์มอิสระสำหรับ Hylo (CPU/Memory/Binary Size) และ Vale (มีเพียงบล็อกผู้พัฒนาบน terrain generator เดียว จึงห้ามเทียบตรงกับชุด 14 งานของ Rust/Zig ปี 2026); ขาด Binary Size/Compile Time ในงาน *Rust Without Shortcuts* (ม.ค. 2026); ขาดผล **LLM Pass@1** ของ Hylo, Vale, Zig; ขาดรายละเอียด `let`/`sink` ของ Hylo และสถานะเชิงประจักษ์ของ Mojo Item-Regions กับ Swift SE-0446/0447 (`DR-V40-D1-01-เทียบ-ZeroGC-Rust-Zig-Hylo-Vale.md`, `DR-V40-D1-02-EscapeAnalysis-และ-HybridMemory-ลดภาระ-Lifetime.md`)
* **`[Information Gap]` / `[UNVERIFIED — DROP]` คำกล่าวอ้างเรื่อง RC และ Frame-Limited Reuse**: ไม่พบหลักฐานอิสระยืนยันคำกล่าวอ้างเรื่อง **การลบ RC 95% ของ Lobster**, ไม่พบตัวเลข % ลดคำสั่ง RC ดิบ (`inc`/`dec` หรือ `malloc`/`free`) ใน Production Corpus ของ Lean 4/Koka/Roc, และพบเพียงสรุปแนวคิดทุติยภูมิของ Frame-Limited Reuse (ไม่มีตัวเลข Peak Memory จากเปเปอร์ต้นฉบับ) (`DR-V40-D1-02-EscapeAnalysis-และ-HybridMemory-ลดภาระ-Lifetime.md`)
