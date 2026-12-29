# Quantum Circuit DSL (OpenQASM 3, Linear Types, QIR, Rust/WASM Simulators และ ZX-calculus)

คู่มือปฏิบัติการสำหรับส่วนเสริม C3 ของภาษา ThaiCode v3.0 ออกแบบบนสถาปัตยกรรมส่งออกคู่ขนาน (Dual-Backend Emission Architecture) โดยมีตัวแทนกลางเชิงเส้นแบบมีชนิดข้อมูล (Typed Linear Internal IR) เป็นแหล่งความจริงเดียว ส่งออกสู่ OpenQASM 3 และ Quantum Intermediate Representation (QIR) ควบคู่กับเอนจินจำลอง Pure-Rust และ WebAssembly (.wasm) พร้อมพาสปรับแต่งวงจรแบบแบ่งชั้น (DR-V30-C3-01, DR-V30-C3-02, DR-V30-C3-03, DR-V30-C3-04)

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน

การออกแบบคอมไพเลอร์และรันไทม์สาย C3 ต้องยึดเกณฑ์เชิงปริมาณและข้อกำหนดมาตรฐานต่อไปนี้เป็นค่าตั้งต้นในทุกเป้าหมาย:

*   **การส่งออกคู่ขนานและตัวระบุภาษาไทย:** ยึด `OPENQASM 3.0;` (`include "stdgates.inc";`) เป็นฐานหลัก และแปลงชื่อตัวระบุไทยเป็น ASCII แบบกำหนดผลลัพธ์ได้ (Deterministic ASCII Mangling) พร้อมตารางจับคู่ตำแหน่ง (Source Map) ที่แปลงช่วงไบต์ UTF-8 ของ Rust เป็น UTF-16 ตาม `positionEncoding` ของ LSP 3.17 (`DR-V30-C3-01`)
*   **ชนิดข้อมูลเชิงเส้น (Strict Linear Types):** บังคับใช้คิวบิตแบบ *Exactly Once* ห้ามทิ้งโดยปริยาย (No Implicit Drop) แยกการยืมสิทธิ์ชั่วคราว `&mut` (เกตยูนิทารี) ออกจากการบริโภคสิทธิ์ (Move ใน `measure`/`discard`/`return`) และห้ามสร้างชื่อแฝงบนคิวบิตกายภาพ `$n` (`DR-V30-C3-01`)
*   **โปรไฟล์ QIR v2:** ใช้ `base_profile` รุ่นหลัก 2 แบบพอยน์เตอร์ทึบแสง (`Opaque Pointers: ptr`) จำกัดโครงสร้างเป็น Entry Block ตามด้วย 2 บล็อกหลักที่เชื่อมด้วย Unconditional Branch เพียงอย่างเดียว บังคับโมดูลแฟล็ก `dynamic_qubit_management = false` / `dynamic_result_management = false` (และ `qir_minor_version` แบบ Max) ฟังก์ชัน QIS คืน `void` และฟังก์ชันวัดผลติดแอตทริบิวต์ `irreversible` กับพารามิเตอร์ `writeonly` (`DR-V30-C3-02`)
*   **เครื่องมือตรวจ QIR ใน CI:** ใช้ Prebuilt Wheels ของ `pyqir 0.12.9` (LLVM ≥ 18) และ `qirrunner 0.9.7` พร้อมตรึงแฮช SHA-256 เนื่องจาก PyPI wheels ยังไม่มี provenance attestation (`DR-V30-C3-02`)
*   **เพดานตัวจำลอง Rust/WASM:** ยึดขอบเขตปลอดภัย `WASM32` ไม่เกิน 2 GiB (f64 ≤ 20–22 Qubits แนะนำบนเว็บ, ≤ 24–25 Qubits บนเดสก์ท็อป, มือถือ ≤ 16–18 Qubits) และระดับ Native 16 GB RAM ที่ f64 ≤ 28 Qubits (4.00 GiB) / f32 ≤ 29 Qubits ส่วนโหมด Stabilizer CHP packed รองรับ 10,000 Qubits ด้วย RAM ประมาณ 47.69 MiB (`DR-V30-C3-03`)
*   **ชุดทดสอบและพาสย่อรูป:** ใช้ชุดทดสอบ `MQT Bench` (ลิขสิทธิ์ MIT, 28 อัลกอริทึม, >70,000 วงจร, ขนาด 2–130 Qubits, ตรึง `--seed` และ `--mirror`) และ `QASMBench` (48 วงจร) โดย 98.9% ของเคสทดสอบในระบบนิเวศ Qiskit/PennyLane/Cirq มีขนาด ≤ 20 Qubits (มัธยฐาน 2 Qubits) (`DR-V30-C3-04`)

## 2. ตารางตัดสินใจและขั้นตอนปฏิบัติงาน (Decision Tables & Workflow Steps)

### 2.1 (ก) OpenQASM 3 vs QIR Profiles

ตัววิเคราะห์ความสามารถ (Capability Analyzer) บน IR ภายในจะเลือกโปรไฟล์ส่งออกโดยอัตโนมัติตามโครงสร้างควบคุมและข้อกำหนดของเครื่องปลายทาง (`DR-V30-C3-01`, `DR-V30-C3-02`):

| ลักษณะโปรแกรมใน C3 | เป้าหมาย OpenQASM 3 | เป้าหมาย QIR Profile | เงื่อนไขและข้อจำกัดปลายทาง |
| :--- | :--- | :--- | :--- |
| วงจรคงที่ ไร้ MCM และ Branch | `c3-core`: `OPENQASM 3.0;`, `qubit[N]`, `bit[M]` | `base_profile` (v2, `ptr`) + `irreversible`/`writeonly` | ห้ามสเกลาร์ `qubit`/`bit` บน IonQ v0.4; ห้ามเกตหลังวัดผล (`DR-V30-C3-01`, `DR-V30-C3-02`) |
| มี MCM, `if/else` และ Integer | `c3-dynamic`: OpenQASM 3.0/3.1 | `adaptive_profile` ระดับ `RI` (QIR 2.0 static) | รองรับฮาร์ดแวร์ Quantinuum Adaptive RI บน Azure (`DR-V30-C3-02`) |
| มี Float, Bounded Loop หรือ RUS | `c3-dynamic` (+ แปลง `switch-case` เป็น `if/else`) | `adaptive_profile` (`RIF` / `Adaptive` v2.0–2.1) | Azure ยังไม่มีฮาร์ดแวร์ RIF/Adaptive; H2 คลี่ bounded loop ตอนคอมไพล์ (`DR-V30-C3-02`) |
| `switch-case`, `duration`/Pulse, Scalar กว้าง | `c3-timed-pulse` (Opt-in 3.1 + OpenPulse) | ไม่ส่งออกเป็น QIR หลัก (ใช้ OpenQASM 3/jeff) | แจ้งเตือนความเข้ากันได้; Qiskit/IonQ/LabOne Q รองรับบางส่วน (`DR-V30-C3-01`, `DR-V30-C3-02`) |

### 2.2 (ข) Linear/Affine Types กัน No-Cloning

C3 เลือกรูปแบบ **Imperative + Borrow/Move** และบังคับ Linear Types แบบเคร่งครัดด้วย 4 กฎหลัก: (1) เกตยูนิทารียืม `&mut` คิวบิตและห้ามยืมซ้อนในคำสั่งเดียว, (2) `measure`/`discard`/`return` โอนสิทธิ์ขาดและห้ามใช้ซ้ำ, (3) ทุกแขนง `if/else`/`switch` ต้องบริโภคหรือคืนคิวบิตสมดุลกันก่อนปิดขอบเขต, และ (4) การโอนสิทธิ์จากอาร์เรย์ต้องใช้ `.take()` ห้ามวัดผ่านการยืมดัชนี (`DR-V30-C3-01`):

| รหัสข้อผิดพลาด | ความผิดพลาดที่ดักจับขั้นคอมไพล์ | ตำแหน่งประกอบ (RelatedInformation) | แนวทางแก้ไข (Fix Hint) |
| :--- | :--- | :--- | :--- |
| `C3-E001` | ยืมซ้อน / ใช้คิวบิตซ้ำในเกตเดียว (ละเมิด No-Cloning) | อาร์กิวเมนต์ตัวแรกใน `cx(q, q)` | เปลี่ยนคิวบิตเป้าหมายหรือควบคุมไม่ให้ซ้ำกัน |
| `C3-E002` | ใช้คิวบิตซ้ำหลังวัดผลหรือทิ้ง (Use-After-Measure) | จุดเรียก `measure(q)` / `discard(q)` | รีเซ็ตหรือจัดสรรคิวบิตใหม่หลังการวัด |
| `C3-E003` | คิวบิตหลุดขอบเขตโดยไม่บริโภค (Leakage) | จุดประกาศหรือใช้งานครั้งสุดท้าย | เรียก `measure(q)`, `discard(q)` หรือ `return q` |
| `C3-E004` | สถานะความเป็นเจ้าของใน `if/else` ไม่เท่ากัน | แขนงที่บริโภคคิวบิตไปแล้ว | ปรับทุกแขนงให้จัดการคิวบิตสอดคล้องกัน |
| `C3-E005` | Alias คิวบิตกายภาพ `$n` หรือวัดผ่านดัชนีอาร์เรย์ | จุดประกาศ `$0` หรืออาร์เรย์ `qs` | ห้าม alias `$n` และใช้ `qs.take(i)` ก่อนวัด |
| `C3-E006` | ใช้ฟีเจอร์เกินขีดจำกัดโปรไฟล์เป้าหมาย | คำสั่งเลือกโปรไฟล์เป้าหมาย | เปลี่ยนเป็น `c3-dynamic` หรือคลี่ลูปคงที่ |

### 2.3 (ค) ตัวจำลอง Rust/WASM & Qubit Limit

แยกแกนตัวจำลองไว้หลัง Trait กลางแบบ Backend-Agnostic (แนวทาง `EvaluatingBackend` ของ `roqoqo` และแยก UI แบบ `quantsim_core`) โดยคอมไพล์ซอร์สชุดเดียวกันสู่ `thc.exe` (Zero External Runtime Dependency) และ `wasm32-unknown-unknown` ใน Web Worker (`DR-V30-C3-03`):

| เป้าหมาย / วิธีจำลอง | เกณฑ์จำนวน Qubit และ RAM | แนวทางเลือก Crate และสะพานเชื่อมต่อ (DR-V30-C3-03) |
| :--- | :--- | :--- |
| **Web Playground (WASM32)** | f64 ≤ 20–22 Q (16–64 MiB), เดสก์ท็อป ≤ 25 Q (512 MiB), มือถือ ≤ 16–18 Q (1–4 MiB); 27 Q (2.00 GiB) คือเพดานปลอดภัยก่อนหัก buffer | ทำ PoC เทียบ `quantrs2-sim v0.2.2` (minimal feature) กับแกน Pure-Rust Statevector ที่พัฒนาเอง; ปลดล็อก `wasm-memory64` เฉพาะเมื่อเบราว์เซอร์รองรับ |
| **Native 64-bit (`thc.exe`)** | เครื่อง 16 GB: f64 ≤ 28 Q (4.00 GiB), f32 ≤ 29 Q (4.00 GiB); เครื่อง 32 GB: f64 ≤ 30 Q (16.00 GiB) | ใช้ `--features bridge-ibm-rest` (`rustls` แทน OpenSSL) หรือ `--features bridge-ipc` เรียก Qiskit/Cirq/Braket เป็นทางเลือก; คง `oq3_semantics v0.7.0` สำหรับพาร์ส ASG |
| **Stabilizer (Phase 2)** | 10,000 Qubits ใช้ RAM ~47.69 MiB (CHP packed) | พัฒนาก่อน MPS เพื่อรองรับวงจร Clifford/QEC (ศึกษาแนวคิด `chp-sim` MIT) |

### 2.4 (ง) Gate Cancellation & Equivalence Checking

แบ่งการปรับแต่งและการตรวจความเท่าเทียม (ซึ่งโดยทั่วไปมีความซับซ้อนระดับ NQP-hard) ออกเป็นสายพาน 3 ชั้น (`DR-V30-C3-04`):

1. **ชั้น In-Tree Peephole Pass (ในคอมไพเลอร์ C3):** ยกเลิกเกตส่วนกลับติดกัน ($HH = I$, $XX = I$), ยุบมุมหมุนแกนเดียวกัน ($R_z(\theta_1)R_z(\theta_2) \rightarrow R_z(\theta_1+\theta_2)$) และ Commutation Rules เพื่อให้ได้เวลาคอมไพล์ระดับมิลลิวินาที
2. **ชั้น Opt-In External Optimizer:** เรียกไบนารี Rust `quizx opt` (ZX-calculus ลด T-count; anecdotal 1M Z-spider 17 ms เทียบ PyZX 98 s) หรือ `tzap -O1/-O3` (Phase Folding + Superoptimization ที่มีพอร์ตพิสูจน์ใน Lean) ผ่าน OpenQASM โดยพิจารณาเพิ่มฮิวริสติกนับ Hadamard wires (แนวทาง Staudacher et al. 2023) เพื่อลดเกต 2 คิวบิต
3. **ชั้นตรวจความเท่าเทียม 3 ด่าน (CI Verification):** ด่าน 1 ใช้ Stabilizer Tableau (แนวทาง `Stim`) สำหรับ Clifford → ด่าน 2 ใช้ `MQT QCEC` (`DD + ZX + Random Stimuli`) → ด่าน 3 ใช้ State-vector Simulation สำหรับวงจร ≤ 16–20 Qubits และกรณีมี MCM

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด (Checklist & Guardrails)

### 3.1 เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria)
*   **Round-Trip & Conformance (`DR-V30-C3-01`, `DR-V30-C3-04`):** ส่งออก OpenQASM 3.0 ผ่านตัวตรวจ `qiskit.qasm3` / `oqi-parse` และผ่าน `qasmtools lint --format json` (QAS001–QAS012); ผ่านวงจรทดสอบจาก `MQT Bench` (2–16 Qubits, `--seed` คงที่, `--mirror`) และ dependency-contract tests (global phase, ลำดับบิตผลลัพธ์, scientific notation angles, boolean phase mod $2\pi$)
*   **Dual-Backend QIR Parity (`DR-V30-C3-02`):** `pyqir 0.12.9` + `qirrunner 0.9.7` (ตรวจ `measure_all`) + `MQT Core` ตรวจ exact LLVM signatures ผ่านครบ และค่าการแจกแจงความน่าจะเป็นของผลลัพธ์ตรงกันระหว่างสาย OpenQASM 3 กับ QIR
*   **Simulator & Sandbox (`DR-V30-C3-03`):** รัน Differential Verification วงจร Bell, GHZ, Grover, QFT, Bernstein–Vazirani เทียบกับ `Qiskit StatevectorSampler` ตรงกัน 100% ทั้งลำดับบิตและเฟส; Web Playground รัน `.wasm` ใน Web Worker ภายใต้ `Content-Security-Policy: connect-src 'none'` และแสดงผลแบบ sparse/paginated

### 3.2 ข้อห้ามเด็ดขาด (Guardrails)
*   **ห้ามทิ้งหรือคัดลอกคิวบิต:** ห้ามมี Implicit Drop, ห้ามใช้ `openqasm3_parser` ที่หยุดบำรุงรักษาเป็นแกน AST หลัก, และห้ามพึ่ง `qat`, `qcor` หรือ `nwqsim` ที่หยุดอัปเดตแล้ว (`DR-V30-C3-01`, `DR-V30-C3-02`)
*   **ห้ามสับสนชื่อโปรเจกต์และไลบรารี:** ห้ามเลือก `quantumlib/qsim` (เป็น C++/Python), `spq` (เป็นยูทิลิตี SPIR-V), `q1tsim` (หยุดอัปเดต ~7 ปี), `Spinoza` (หยุดอัปเดต ก.ค. 2024), `quantr` (ไม่มี MCM) หรือ `qasmsim` (รองรับแค่ OpenQASM 2.0) เป็นแกนจำลองระยะยาว (`DR-V30-C3-03`)
*   **ห้ามเปิดช่องโหว่เบราว์เซอร์และ API Key:** ห้ามฝัง Cloud API Key ลงใน `.wasm` หรือ client code, ห้ามเปิด `wasm-memory64` เป็นค่าเริ่มต้นโดยไม่ตรวจความสามารถ Safari/iOS, และห้ามปล่อย Optimize Pass ที่ไม่ผ่าน Equivalence Check เข้าสู่โหมดผลิต (`DR-V30-C3-03`, `DR-V30-C3-04`)

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป ([Information Gap] / [UNVERIFIED — DROP])

*   **OpenQASM 3 & Linear Types (`DR-V30-C3-01`):** ยังไม่พบตารางคุณสมบัติฉบับเต็มของ IBM Qiskit, รายละเอียดฉบับเต็มของ `qiskit-qasm3-import v0.6.0` เรื่องการพาร์ส `duration`/`stretch`, และยังไม่มีผลประเมินอิสระ/UX สำหรับครีเอต `oqi-*`/`qxide`/`qleisli` หรือข้อความแจ้งเตือน Linear Types ภาษาไทย
*   **QIR Adaptive Profile & Full QIR (`DR-V30-C3-02`):** ยังไม่พบข้อความปฐมภูมิฉบับเต็มของ `Adaptive_Profile.md`, สเปก ABI ของ `qir-full` (CUDA-Q), ชุด Conformance Test Suite ทางการในคลัง QIR Alliance, การรองรับ `switch-case` ใน `oq3_semantics`/`qasmtools`, และ benchmark อิสระเทียบเวลาคอมไพล์ OpenQASM 3 กับ QIR bitcode
*   **Rust/WASM Simulators & Cloud APIs (`DR-V30-C3-03`):** ยังไม่พบขนาดไฟล์ `.wasm` จริงที่คอมไพล์จาก `quantrs2-sim`/`oq3_semantics`/`quantsim_core`, สถานะ `LICENSE` ต้นฉบับของ `oq3_semantics`/`roqoqo`/`quantr`/`qblaze`/`rust-qec`, ข้อมูลอัลกอริทึมและ WASM build ของ `qblaze`, สเปก OpenAPI ล่าสุดของ IBM Runtime (2026-04-15)/Braket/Cirq แบบไร้ Python และความขัดแย้งเรื่อง `wasm-memory64` บน Safari iOS
*   **ZX-Calculus & Benchmarks (`DR-V30-C3-04`):** [UNVERIFIED — DROP] สำหรับตัวเลขเปรียบเทียบ T-count/CNOT/Depth ที่เป็น peer-reviewed ของ `QuiZX` และ `tzap` (มีเพียง anecdotal 17 ms vs 98 s ของ `QuiZX`), อัตราเร่งความเร็วเชิงปริมาณของ Tensor Network RL / FeynmanDD, และสถานะลิขสิทธิ์/การบำรุงรักษาในปี 2026 ของ `RevLib` และ `QASMBench`
