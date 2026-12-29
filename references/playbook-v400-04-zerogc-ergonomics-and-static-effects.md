# โมเดลหน่วยความจำ Zero-GC แบบอ่านง่ายและตัวตรวจ Static Effect / Call-Graph (No-Heap, No-Panic, No-Recursion)

คู่มือปฏิบัติการระดับ Tier 2 สำหรับสถาปัตยกรรมสาย D1 ของ ThaiCode v4.0 มุ่งลดภาระการเขียนคำกำกับอายุขัย (Lifetime Annotation) โดยไม่ใช้ตัวเก็บขยะ (Zero-GC) ควบคู่กับการรับประกันสัญญา No-Heap, No-Panic และ No-Recursion ให้คงตัวทั้งในโหมดพัฒนา (Debug Mode) และโหมดผลิต (Release Mode) (DR-V40-D1-04, DR-V40-D1-05)

## 1. สรุปกฎเหล็กและค่าพารามิเตอร์มาตรฐาน

การออกแบบระบบหน่วยความจำและตัวตรวจผลข้างเคียงเชิงคงที่ (Static Effect Verifier) ต้องยึดตัวเลขเกณฑ์มาตรฐานและข้อเท็จจริงเชิงประจักษ์ต่อไปนี้เป็นกรอบอ้างอิงหลัก

* **สถาปัตยกรรมแยกสองชั้น (Two-Layer Verification):** ชั้นที่ 1 ตรวจเอฟเฟกต์แบบส่งผ่าน (Transitive Effect Checker) บนตัวแทนกลางเชิงชนิดข้อมูลก่อนปรับปรุงประสิทธิภาพ (Typed Pre-Optimization IR) เพื่อตรึงผลผ่านหรือตกให้เท่ากันทั้งโหมด Debug และ Release ส่วนชั้นที่ 2 คำนวณขนาดสแต็กจริงระดับไบต์ (Physical Stack Sizing) จากไบนารี ELF ส่วน `.stack_sizes` ของโหมด Release ร่วมกับกราฟการเรียกฟังก์ชัน (Call Graph) แบบส่วนประกอบเชื่อมโยงอย่างเข้มของ Tarjan (Tarjan's SCC) ความซับซ้อนเชิงพื้นที่ $O(V)$ (DR-V40-D1-05)
* **อัตราการลดการนับอ้างอิงและการนำหน่วยความจำกลับมาใช้ซ้ำ (RC & Reuse Benchmarks):** ข้อมูล Peer-Reviewed ของ Lean 4 (IFL'19) ชี้ว่าเมื่อปิดการหลีกเลี่ยงตัวนับแบบอะตอมมิก (`-ST`) เวลารันเฉลี่ยเรขาคณิตช้าลง 1.52× (จาก 1.24 เป็น 1.89) เมื่อปิดการนำหน่วยความจำกลับมาใช้ซ้ำ (`-reuse`) ช้าลง 1.40× (เป็น 1.74; เฉพาะงาน `rbmap` ช้าลง 3.23×) และเมื่อปิดการอนุมานการยืม (`-borrow`) ช้าลงราว 1.02× (เป็น 1.27~) โดย `const_fold` เสียเวลาคืนหน่วยความจำเพียง 17% เทียบกับ OCaml ที่เสียเวลาใน Tracing GC ถึง 90% (เร็วกว่า 5×) (DR-V40-D1-04)
* **ขอบเขตหน่วยความจำแบบ Perceus และ Frame-Limited Reuse:** Koka Perceus (PLDI'21) ทำงาน `rbtree` (แทรก 42 ล้านครั้ง) อยู่ในช่วงไม่เกิน 10% ของ `std::map` ใน C++ ด้วยหน่วยความจำสูงสุดไม่เกิน 300 MiB (จัดแนว 8B vs 16B) และงาน FLReuse (ICFP'22) พิสูจน์ขอบเขตการใช้หน่วยความจำเพิ่มไม่เกินค่าคงที่ $c$ ต่อหนึ่งเฟรมฟังก์ชัน (DR-V40-D1-04)
* **ต้นทุนของ Generational References (Vale):** พอยน์เตอร์ที่ไม่ใช่เจ้าของ (Non-owning Reference) เพิ่มพื้นที่ส่วนเกิน 8 ไบต์ (บันทึกทุติยภูมิระบุหัวการจัดสรรเพิ่มอีก 8 ไบต์ต่อวัตถุ) ยกเว้นวัตถุไม่เปลี่ยนค่าขนาดเล็ก ($\le 32$ ไบต์) ที่ใช้การคัดลอก โดยผลวัดของผู้สร้างภาษาเอง (ฉบับล้าสมัย v1) บน BenchmarkRL ชี้ว่า `resilient-v3` ช้ากว่า `unsafe-fast` ราว +10.84% (+4.75 วินาที) แต่เร็วกว่า `naive-rc` 2.3× (DR-V40-D1-04)
* **ภาระการแปลงเป็นรูปเดียวที่รับรู้เอฟเฟกต์ (Effect-Aware Monomorphization):** แนวทางของภาษา Flix (ECOOP 2023) ใช้ Boolean Unification ร่วมกับการปฏิเสธตัวแปรเอฟเฟกต์ที่ยังไม่ได้กำหนดค่าอย่างอนุรักษนิยม (Conservative Rejection) โดยมีภาระเวลาคอมไพล์เพิ่มเพียง 0% ถึง +1.8% และขนาดโค้ดเพิ่ม 0% ถึง +5% (DR-V40-D1-05)
* **อัตราความสำเร็จของ LLM บน Rust (Baseline Pass@1):** งาน CRUST-Bench (2025) แปลง C เป็น safe Rust ระดับคลังโค้ดได้ OpenAI o1 ที่ 15% Pass@1 (LLaMA-3-8B ได้ 0%) งาน RustRepoTrans (2024) พบว่าบริบทระดับคลังโค้ดทำให้ Pass@1 ลดลง 16.2%–30.8% (DeepSeek-R1 ลดจาก 73.7% เหลือ 51.5%) ขณะที่ NumPy-to-Rust ได้ 86.0% และ RustAssistant ได้ความแม่นยำสูงสุด ~74% จากการวนซ้ำหลายรอบ (ไม่ใช่ Pass@1) (DR-V40-D1-04, DR-V40-D1-05)
* **เครื่องมือวัดสแต็กและการตรวจรันไทม์ (ELF Stack Sizing):** ใช้ `cargo-call-stack` (v0.1.16) ร่วมกับแฟล็ก `-Z emit-stack-sizes` บนไฟล์ ELF (ตัวอย่าง super-loop ไร้ interrupt คำนวณได้ 1,152 ไบต์ และทวนสอบด้วยรูปแบบ `0xfeedc0de` ในส่วน `.fill`) (DR-V40-D1-05)

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ

### 2.1 เปรียบเทียบโมเดลหน่วยความจำ Zero-GC (Hylo / Vale / Mojo / Swift / Rust)

การลดภาระคำกำกับอายุขัยเลือกใช้กลไกควบคุมคนละชั้นกันตามความเหมาะสมของโครงสร้างข้อมูลและขอบเขตการทำงานของระบบ (DR-V40-D1-04)

| แบบจำลอง / ภาษา | หน่วยควบคุมหลัก | พฤติกรรมเมื่อผิดอายุขัย | การจัดการกราฟและ Aliasing | ข้อจำกัดและเงื่อนไขใช้งาน |
| :--- | :--- | :--- | :--- | :--- |
| **Rust (เกณฑ์อ้างอิง)** | Lifetime ระดับวัตถุ (`'a`) + Aliasing xor Mutability | ปฏิเสธขณะคอมไพล์ | ต้องใช้ `Rc`/`RefCell`/ดัชนีสำหรับกราฟอ้างอิงย้อนกลับ | ภาระ Lifetime Annotation สูงในโครงสร้างกราฟและ Observer |
| **Hylo / แกน MVS** | การอ้างอิงชั้นสอง (Second-Class Refs) + Stack/CoW (`let`/`inout`/`sink`) | ปฏิเสธเชิงโครงสร้าง (เก็บลงฟิลด์ไม่ได้) | แยกสถานะเด็ดขาด ไม่มี Shared Mutable State | เอื้อต่อรูป SSA ในคอมไพเลอร์ แต่ยังขาดข้อกำหนดทางการฉบับเต็มของ Hylo |
| **Vale** | Single Ownership + Generational Refs + Region Borrow Checker | Panic ณ เวลาทำงานเมื่อเลขรุ่นไม่ตรง | รองรับกราฟและ Back-ref ด้วย Non-owning Ref (+8 ไบต์) | ตัวจัดสรรรุ่นแรกไม่คืน RAM ให้ OS จนจบโปรแกรม; HGM ยังไม่เสร็จสมบูรณ์ |
| **Mojo (24.6 → 1.0)** | `Origin` (เซตตัวแปร) + Item-Regions / Interior Origins + Mutation Effect | ปฏิเสธขณะคอมไพล์ (ยกเลิกสิทธิ์เมื่อแก้คอนเทนเนอร์) | อนุญาต Alias ภายใน Region เดียวกันได้อิสระมากขึ้น | การรวม Origin ยืดอายุเจ้าของทุกตัวพร้อมกัน; กฎโต้ตอบกับ Type System ซับซ้อน |
| **Swift 6.2 (SE-0446/0447)** | `~Escapable` + Scoped Context (`Span` family) | ปฏิเสธขณะคอมไพล์ (ต้องทำลาย consuming parameter ในฟังก์ชัน) | ห้ามใช้กับ `class`, `global`/`static`, `Any`, `Task` escaping capture | `Span` ไม่เป็น Self-slicing; ซับสคริปต์ `unchecked:` ติด `@unsafe`; ต้องพึ่ง Lifetime Dependencies เพิ่ม |

### 2.2 กลไกตรวจ Transitive Effects และ Call-Graph Bounded Stack

การรับประกัน No-Heap, No-Panic และ No-Recursion ต้องทำงานเป็นลำดับขั้นตั้งแต่ชั้น Frontend จนถึงการวิเคราะห์กราฟการเรียกฟังก์ชันบนไบนารีปลายทาง (DR-V40-D1-05)

1. **นิยาม Multi-Domain Effect Lattice บน Typed Pre-Opt IR:** แยก 3 โดเมนตั้งฉากคือ `Heap`, `Panic` และ `Recursion` โดยฟังก์ชันบริสุทธิ์มีค่าเป็น $\bot$ แยกลูกศรแบบเอฟเฟกต์เดี่ยว (`=>`, ค่าปริยาย $\bot$) จากลูกศรพหุรูป (`->`, รวมเอฟเฟกต์ของอาร์กิวเมนต์) และนับจุดแทรกแฝงของคอมไพเลอร์ (Implicit `Drop`, Array Bounds Check, Arithmetic Overflow) เป็นเอฟเฟกต์แฝงก่อนผ่านขั้นตอน Optimization
2. **ปิดชุดเป้าหมายการเรียกทางอ้อม (Indirect Calls):** ใช้ Effect-Aware Monomorphization แบบ Flix สำหรับ Higher-Order Functions แปลงโคลเชอร์เป็น Non-Escaping Monomorphized Closures แทนที่ตัวชี้ฟังก์ชันทั่วไปด้วย Tagged Enum (Defunctionalization) และประกาศจุดเข้าทำงาน (Call-Graph Roots) ของ RTOS/ISR ผ่านไฟล์ควบคุม (แนวทาง `#pragma call_graph_root="task"`)
3. **คัดกรองวัฏจักรด้วย Tarjan's SCC:** แยกวัฏจักร 3 ประเภท ได้แก่ Unbounded Cycle (ปฏิเสธทันทีบน Typed IR), Annotated Bounded Cycle (เช่น `max recursion depth _GLCD_SendCmd : 3;` ใช้ได้เฉพาะเมื่อรับรองรอบสูงสุด) และ Zero-Stack Tail-Call Cycle (ต้องห้ามหรือบังคับแปลงเป็นลูปเชิงคงที่ใน Frontend เพื่อไม่ให้ผ่านใน Release แต่ล้นสแต็กใน Debug)

| แนวทางการแก้การเรียกทางอ้อม / เอฟเฟกต์ | กลไกหลักและขอบเขตกราฟ | ความสม่ำเสมอ Debug vs. Release | ข้อบกพร่องและความเสี่ยงสำคัญ |
| :--- | :--- | :--- | :--- |
| **Effect-Aware Monomorphization (Flix)** | แปลงฟังก์ชันอันดับสูงตามคู่ชนิดและเอฟเฟกต์รูปธรรม | สูงในเชิงความหมาย (ตรวจก่อน Optimization) | ต้องใช้ Defunctionalization ร่วมด้วยสำหรับ raw FFI function pointer |
| **Pessimistic Signature Matching (`cargo-call-stack`)** | จับคู่ซิกเนเจอร์ LLVM-IR และใช้ `.stack_sizes` | ผูกติดกับ Release LTO (`lto = "fat"`) เท่านั้น | LLVM ลบความต่าง `u32`/`i32` และ `dyn Trait`; พังเมื่อเจอ `core::fmt` หรือ `std` |
| **SPARK/Ada (GNATprove + GNATstack)** | ห้าม Controlled Types และ Backward `goto`; ใช้ `.stack_sizes` สองระยะ | กฎพิสูจน์คงตัวข้ามโหมด; สแต็กอิงไบนารีจริง | ไม่มีการรองรับเฉพาะสำหรับ `No_Recursion` และ `No_Reentrancy` ในตัวพิสูจน์ |
| **Manual Annotation / Binary (IAR, AbsInt)** | ไฟล์ควบคุม / ภาษา AIS2 + Abstract Interpretation บน `.elf` | วิเคราะห์ไบนารีผลิตจริง ไม่รับประกัน Debug parity | เสี่ยงความผิดพลาดของมนุษย์หากระบุขอบเขตลูปหรือความลึกไม่ครบ |

### 2.3 โครงสร้าง Diagnostics JSON เพื่อการซ่อมรอบแรก (LLM Pass@1)

โครงสร้าง JSON ของ `rustc` ยังไม่เสถียรและขาดข้อมูลระดับสัญญา จึงต้องขยายสคีมาสังเคราะห์ (`schema_version: "1.0-draft"`) เพื่อส่งหลักฐานเชิงคงที่ให้ LLM ซ่อมได้ในรอบแรกโดยไม่ละเมิดสัญญาอื่น (DR-V40-D1-05)

| องค์ประกอบของสคีมาส่วนต่อขยาย | หน้าที่และโครงสร้างข้อมูล | บทบาทต่อการซ่อมรอบแรก (LLM Pass@1) |
| :--- | :--- | :--- |
| **`violated_contract`** | ระบุ `domain` (`heap`/`panic`/`recursion`/`stack_bound`), `required`, `observed`, `stack_impact_bytes` (`null` ในชั้น Typed IR) | แยกข้อผิดพลาดละเมิดสัญญาออกจากไวยากรณ์ ป้องกัน LLM เติม Heap หรือ `panic!` กลบอาการ |
| **`cause_chain`** | อาร์เรย์เรียงลำดับ `contract_root` → `intermediate_call` → `sink` พร้อม `edge_kind` (`direct`, `closure_monomorph`, `implicit_drop`, `scc_cycle`) | ชี้จุดตัดที่ดีที่สุด (Cut Vertex) และเปิดเผยจุดเรียกแฝงพร้อม `def_site_span` ทันที |
| **`suggested_patches`** | ชุดแก้ไขแบบอะตอมมิก แยก `applicability` ออกจาก `effect_delta` (`removed`/`added`), `estimated_stack_delta_bytes` และ `tradeoff` | ป้องกัน LLM เลือกทางลัดผ่อนคลายสัญญา (เช่น `#[effects(allow_heap)]`) แทนการแก้ด้วย Fixed Buffer |
| **`repair_limit` & `finality`** | ตำแหน่งสุดท้ายที่การแก้ต่อท้ายยังสกัด error ได้ (`repair_limit`), `finality`, และ `invalidates_deps` | ลดการแก้ผิดบรรทัดเมื่อจุดเกิดเหตุแยกจากจุดแก้ และเชื่อมต่อไปยังมาตรฐาน SARIF ได้ (แนวทาง `sarif-ada`) |

ทั้งนี้ ระบบต้องทำ Deduplication และจำกัดจำนวนข้อผิดพลาด (แนวทาง `with_limit` ของ `diag-lang`) โดยยุบข้อผิดพลาดที่มี `sink` เดียวกันและจัดลำดับจากรากสาเหตุ เพื่อไม่ให้ล้นหน้าต่างบริบทของ LLM (DR-V40-D1-05)

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด

### 3.1 เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria)

* **Parity ข้ามโหมดคอมไพล์ (Debug = Release):** ทดสอบโปรแกรมชุดเดียวกันที่มี Tail-Call Cycle, Implicit `Drop` และ Closure บนโหมด Debug และ Release ผลผ่าน/ตกของตัวตรวจ No-Heap, No-Panic และ No-Recursion ต้องตรงกัน 100% บน Typed Pre-Opt IR (DR-V40-D1-05)
* **Conservative Rejection & Monomorphization:** ยืนยันว่าตัวแปรเอฟเฟกต์ที่ยังไม่ได้กำหนดค่าเป็นรูปธรรมถูกปฏิเสธทุกกรณี และโคลเชอร์ในโหมด Systems Subset ไม่หลุดออกนอกสโคป (Non-Escaping) (DR-V40-D1-05)
* **การตรวจสแต็กและการล็อกสคีมา JSON:** คำนวณสแต็กสูงสุดระดับไบต์จาก ELF `.stack_sizes` ร่วมกับไฟล์ควบคุม Root ของ ISR/Task, ยืนยันการห่อหุ้มด้วย SCC แบบไร้ Dynamic Linking, และตรวจ Diagnostics JSON ให้มี `violated_contract`, `cause_chain` และ `suggested_patches` ครบพร้อม Deduplication/Budgeting เพื่อไม่ให้ล้นหน้าต่างบริบท LLM (DR-V40-D1-05)

### 3.2 ข้อห้ามเด็ดขาด (Guardrails)

* **ห้ามใช้ Linker-Trick (`dtolnay/no-panic`) หรือ Post-Opt IR เป็นเกณฑ์ผ่าน/ตก:** เนื่องจากการ Inline และ LTO เปลี่ยนรูปร่าง Call Graph ทำให้ผลตรวจระหว่าง Debug กับ Release ไม่สมมาตร (DR-V40-D1-05)
* **ห้ามอนุญาต Controlled Types, Implicit Calls ไร้ตำแหน่ง และ Backward `goto`:** เพื่อไม่ให้ตัวตรวจพลาดการเรียกแฝงที่ไม่มีพิกัดในซอร์สโค้ด (DR-V40-D1-05)
* **ห้ามรวม `core::fmt`, `std`, Dynamic Linking หรือ `asm!` ที่ขยับ SP โดยไม่กักบริเวณ:** เพราะทำให้ `cargo-call-stack` และตัววิเคราะห์ LLVM ลบความต่างชนิดข้อมูลหรือขาดขอบการเรียกจนค่าสแต็กผิดพลาด (DR-V40-D1-05)
* **ห้ามฉีด Runtime Diagnostic Probing (แนวทาง TraceRepair) ในโหมด Systems Subset:** การแทรก I/O logging หรือ `try-catch` ขัดต่อข้อกำหนด No-Heap และ No-Panic โดยตรง (DR-V40-D1-05)
* **ห้ามอ้างอิงข้อมูลที่ยังขาดการตรวจสอบอิสระเป็นข้อเท็จจริง:** ห้ามนำตัวเลข ~95% RC ของ Lobster หรือคำกล่าวอ้าง Bun Zig→Rust (ลด 3–8 MB) มาตั้งเป็นเกณฑ์ตัดสินทางวิศวกรรม (DR-V40-D1-04)

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป ([Information Gap] / [UNVERIFIED — DROP])

ประเด็นต่อไปนี้ยังไม่ปรากฏหลักฐานปฐมภูมิครบถ้วนในเอกสารต้นฉบับ จึงต้องแยกไว้รอการพิสูจน์หรือทดสอบวัดผลจริงก่อนตัดสินใจขั้นสุดท้าย

| ประเด็นที่ยังไม่มีข้อสรุป | สถานะและเหตุผลจากต้นฉบับ | เอกสารที่มา |
| :--- | :--- | :--- |
| **Benchmark อิสระข้ามภาษา (Hylo / Vale / Mojo / Zig / Rust)** | `[Information Gap]` ขาดผลวัดอิสระเทียบ CPU, Peak RAM, Binary Size และ Compile Time บนโจทย์ระบบเดียวกัน; ตัวเลข Vale (+10.84%) และ Lobster (~95%) วัดโดยผู้สร้างเอง (`[UNVERIFIED — DROP]` สำหรับการจัดอันดับ) | DR-V40-D1-04 |
| **สเปกทางการ Hylo (`let`/`inout`/`sink`), Vale HGM และ Mojo 1.0** | `[Information Gap]` ไม่พบบทความ OOPSLA/สเปกทางการฉบับเต็มของ Hylo, ไม่พบผลวัด/วิธีกัน Generation Overflow และการคืน RAM ของ Vale HGM, และไม่พบเอกสารฉบับเต็มของ Mojo 1.0 Interior Origins (`arXiv:2612.39998v1`) รวมถึง Swift Lifetime Dependencies | DR-V40-D1-04 |
| **สถิติคำสั่ง `inc`/`dec` ดิบที่ตัดทิ้งได้จริง** | `[Information Gap]` ทั้ง Lean 4 (IFL'19), Koka (PLDI'21/ICFP'22) และ Roc รายงานเวลารันหรือขอบเขตทฤษฎี $c$ แต่ไม่รายงานร้อยละคำสั่ง `inc`/`dec` ดิบที่กำจัดได้ | DR-V40-D1-04 |
| **LLM Pass@1 ข้ามภาษาแบบควบคุม (Borrow-Checker Tax)** | `[Information Gap]` ยังไม่มีงานวิจัยที่ให้ LLM ตัวเดียวกันเขียนโจทย์ระบบเดียวกันเทียบระหว่าง Rust กับ MVS/Vale/Zig/Swift `~Escapable` | DR-V40-D1-04 |
| **เกณฑ์มาตรฐาน Pass@1 ของสคีมา Diagnostics JSON ส่วนต่อขยาย** | `[Information Gap]` ยังไม่มีผลวัด Ablation เทียบ `rustc` JSON เดิม กับ `violated_contract` + `cause_chain` + `suggested_patches` บนชุดโจทย์ No-Heap/No-Panic/No-Recursion (RustAssistant ~74% เป็นแบบวนซ้ำหลายรอบ) | DR-V40-D1-05 |
| **ตัวเลขคอมไพล์ 3 โดเมนเต็ม และสแต็กจริงเทียบ Interrupt Nesting** | `[Information Gap]` Koka ICFP'21 ไม่รายงานเวลาคอมไพล์, Flix ECOOP'23 วัดเฉพาะ Pure/Impure 2 สถานะ, `cargo-call-stack` ยังไม่รวม SysTick/Interrupt Nesting และ Rust Effects Initiative ยังอยู่ขั้น pre-RFC | DR-V40-D1-05 |
| **เอกสารปฐมภูมิ AbsInt AIS2, MISRA C และ Regehr et al. (2005)** | `[Information Gap]` ข้อมูล AbsInt/MISRA C มาจากหน้าผู้จัดจำหน่าย/อบรม และบทความ Regehr et al. (2005) ปรากฏเพียงการอ้างอิงทุติยภูมิ | DR-V40-D1-05 |
