# ThaiCode v4.0 Playbook: Embedded, Portable SIMD, WebGPU/WGSL, Local Offline LLM+MCP และ Solo-Maintainer OSS Governance

คู่มือปฏิบัติการระดับ Tier 2 สำหรับ AI Agent รวบรวมกฎเหล็ก ตัวเลขพารามิเตอร์ ตารางตัดสินใจ เช็กลิสต์ตรวจรับ และข้อห้ามเชิงสถาปัตยกรรมสำหรับ ThaiCode สาย D3, D4, AI-04 และ OSS-05 (กลั่นจากเอกสารต้นฉบับ 5 ฉบับเท่านั้น)

---

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน (Hard Rules & Baseline Parameters)

| โดเมน | กฎเหล็ก / ค่าพารามิเตอร์มาตรฐาน | เอกสารที่มา |
| :--- | :--- | :--- |
| **D3: Embedded (`no_std`)** | ใช้ Native `no_std` AOT (Rust backend) + `embedded-hal v1.0` + `esp-hal v1.x`; โปรไฟล์ **D3-Tiny** (RAM 64–128 KB, Flash 256–512 KB) ปิด heap และไม่ใช้ VM; **D3-Mid** (RAM 128–256 KB, Flash 512 KB–1 MB) ใช้ `no_std` เป็นหลัก, WAMR/mruby/c เป็น optional; **D3-Connected** (RAM 320–786 KiB, Flash 2–4 MB+) ใช้ `esp-hal`/Embassy | `DR-V40-D3-01` |
| **D3: Logging & CI** | Dual-mode logging: **Dev** ใช้ `defmt` (16-bit LE + `rzcobs` ลดขนาด wire 38%, panic 1.59 KB เทียบ `core::fmt` 13.85 KB) + `disable-blocking-mode`; **Field/OTA** ใช้ `pw_tokenizer` (32-bit hash 65599 + CSV DB + Base64 `$...`, ลดขนาด >50%); ESP32-C3/C6 บน QEMU ต้องใช้ **Espressif QEMU fork + `-icount 3`** เท่านั้น | `DR-V40-D3-01` |
| **D4: Portable SIMD** | คง `#![forbid(unsafe_code)]` ในแกนภาษา แยก SIMD ไว้ใน crate เดียว (`thaicode-d4-kernels`); แยก 2 รางเด็ดขาด: **รางการเงิน** (`Decimal64` `i64` / `Decimal32` `i32` ±21.47M widen เป็น `i64`/`i128`, `round_ties_even`) vs **รางสถิติ** (`f64`/`f32` SoA); ตรึง **Rust ≥ 1.100.0** + `Cargo.lock` + dependency cooldowns (RFC 3923); **Cranelift** จำกัดเวกเตอร์ **128-bit เท่านั้น**; ปิด AVX-512 เป็นค่าเริ่มต้น | `DR-V40-D4-02` |
| **D4: WebGPU / WGSL** | ใช้ **Single Typed Kernel IR → 3 เอาต์พุต** (WGSL, `naga::Module`, Rust/WASM CPU fallback); ค่าใช้จ่ายต่อ 1 dispatch: **24–36 µs (Vulkan)**, **32–71 µs (Metal)** → บังคับ Kernel Fusion (เร่ง 1.56×–1.72×); รองรับผู้ใช้ที่ไม่มี WebGPU **11–11.5%** ด้วย CPU/WASM fallback | `DR-V40-D4-03` |
| **AI-04: Local LLM + MCP** | ออฟไลน์ 100% ด้วย `llama.cpp` (`-DLLAMA_LLGUIDANCE=ON`, `-ngl 99 -fa 1 --cache-type-k q8_0 --cache-type-v q8_0`) หรือ `mistral.rs`; โมเดลหลัก **Qwen3-4B `Q6_K` (3.3 GB)** / `Q4_K_M` (2.5 GB) หรือ **Typhoon 2.5 4B / Typhoon-S-8B**; Constrained Decoding ด้วย **LLGuidance (~50 µs/token)**; `enable_thinking=False` ในรอบ tool call; Repair Loop **4–6 รอบ**; ยุบทีม 07 เป็น **Single Shared LLM + Skill Library** | `DR-V40-AI-04` |
| **OSS-05: Governance & CI** | โมเดล **Bounded Openness**: เปิดรับ AI-assisted PR เฉพาะ Issue ที่ติดป้าย `accepted` + `Assisted-by:` + **DCO (`Signed-off-by:`)** + **GitHub PR Cap**; สัญญาอนุญาต **MIT OR Apache-2.0**; มนุษย์ถือสิทธิ์ Merge, Secrets, Release เพียงผู้เดียว; CI: ลบ `pull_request_target` (fork checkout), `permissions: {}`, pin Action ด้วย **Full Commit SHA**, OIDC + Required Reviewer; ไม่จ่าย Bug Bounty | `DR-V40-OSS-05` |

---

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ (Workflow & Decision Tables)

### (ก) Embedded ThaiCode สาย D3: MCU Profiles, Logging และ 3-Tier CI (`DR-V40-D3-01`)

| โปรไฟล์ / เป้าหมาย | สเปกอ้างอิง & ชิป Tier | สถาปัตยกรรมรันไทม์ | กลยุทธ์ทดสอบ & CI |
| :--- | :--- | :--- | :--- |
| **D3-Tiny** | RAM 64–128 KB, Flash 256–512 KB (Cortex-M0+/M4/M33 รุ่นเล็ก) | Native `no_std` AOT ล้วน, static buffer, ปิด dynamic heap, ห้ามใส่ VM/Wasm | Tier 1: `cargo test` (mock `embedded-hal`) |
| **D3-Mid** | RAM 128–256 KB, Flash 512 KB–1 MB | Native `no_std` เป็นค่าเริ่มต้น; เปิด WAMR (~85 KB interp / ~50 KB AOT, กิน ~24 KiB heap บน RIOT) หรือ `mruby/c` (<40 KB RAM) เฉพาะงานอัปเดตสคริปต์ | Tier 2: **Renode** (`renode-test`) สำหรับ ARM/RISC-V (ไม่รองรับ Xtensa) |
| **D3-Connected** | RAM 320–786 KiB (ESP32-S2/S3/C6, STM32U5), Flash 2–4 MB+ | **Tier 1 (mainline LLVM):** ARM Cortex-M33/RP2350, RISC-V ESP32-C6/C3; **Tier 2:** ESP32/S3 (`espup`); เสริม WAMR/MicroPython `.mpy` เฉพาะบอร์ดมี PSRAM | Tier 2: **Espressif QEMU fork** (`-icount 3` สำหรับ C3/C6) + Tier 3: HIL ผ่าน `probe-rs run` / `espflash` |

* **ข้อกำหนด Logging ภาษาไทย (Dual-Mode):** ใช้ `defmt` + `rzcobs` ในโหมด Dev (ลด Flash `.rodata` 94–97%, เปิด `drop-on-contention` กันค้างเมื่อสายหลุด) และสลับเป็น `pw_tokenizer` (32-bit hash + CSV ใน Git) ในโหมด Field/OTA พร้อมเตือนระดับคอมไพเลอร์เมื่อส่งสตริงไทยไดนามิกเข้า log buffer (3 B/code point) (`DR-V40-D3-01`)

### (ข) Portable SIMD และ Decimal Track (`DR-V40-D4-02`)

| ประเภทงาน / เป้าหมาย | การเลือก Backend & Crate | กฎการคำนวณและ Dispatch | ข้อจำกัดที่ต้องคุม |
| :--- | :--- | :--- | :--- |
| **Production Native (AOT)** | **LLVM (`rustc` + LTO)** + `fearless_simd v1.0` (MSRV 1.89+, `no_std`) หรือ `magetypes + archmage` (+ `faer`/`pulp` ในลูป `isa.vectorize(...)`) | ฐาน SSE2 (x86-64) / NEON (AArch64) → runtime dispatch เฉพาะ SSE4.2, AVX2 (+FMA เฉพาะรางสถิติ); overhead dispatch <12 คำสั่ง | **ห้าม `-C target-cpu=native`**; **ปิด AVX-512 เป็นค่าเริ่มต้น** (เลี่ยงบั๊กแบบ `RUSTSEC-2026-0620` และ clock throttling) |
| **Dev / JIT / WASM Sandbox** | **Cranelift (`cg_clif`)** / **Wasmtime** | เร็วคอมไพล์ ~10× (รันช้ากว่า LLVM ~14%); เปิด guard pages ≥4 GiB ใน Wasmtime ตัด bounds-check overhead 1.2×–1.8×; ตั้ง `cranelift_flag_enable` เมื่อ AOT ข้ามเครื่อง | **จำกัดเวกเตอร์ Cranelift ที่ 128-bit เท่านั้น** (ห้าม 256-bit AVX2 YMM); ห้ามเรียกผสม ABI กับ `cg_llvm` |
| **Web (WASM SIMD128)** | Dual build: `app.simd.wasm` + `app.scalar.wasm` | สลับโหลดด้วย `WebAssembly.validate()`; เก็บ Hash Inventory รองรับ WebAssembly CSP; strict `v128` ตรงกันข้าม x86/ARM (ยกเว้น NaN sign/payload) | **ห้ามใช้ WASM `relaxed_simd`, `-ffast-math`, `algebraic_add()` ในรางการเงิน** (ผลต่างข้าม CPU = CPU leak) |

### (ค) WebGPU / WGSL Compute Kernels & Fallback (`DR-V40-D4-03`)

1. **คอมไพล์จาก Typed Kernel IR เดียว:** คงโครงสร้างฟังก์ชัน (เลี่ยง flatten แบบ `rust-gpu` ที่เกิด `OpPhi` บวม) แล้วปล่อย 3 เอาต์พุต: **WGSL** (เว็บ, เสริม WESL เฉพาะแพ็กเกจใช้ซ้ำ), **`naga::Module` / `shaderloom`** (เดสก์ท็อป `wgpu`), และ **Rust/WASM CPU Backend** (`cargo test` เทียบผล CPU↔GPU และรันแทนบนเว็บที่ไม่มี WebGPU ~11–11.5%) (`DR-V40-D4-03`)
2. **เกณฑ์เลือก GPU vs CPU/WASM:**
   * **ติดคอขวด Dispatch / Batch 1 / ข้อมูลเล็ก** (เช่น token-by-token หรือข้อความ/เสียงสั้น): ทำ **Kernel Fusion** ลดจำนวน dispatch (Vulkan 24–36 µs, Metal 32–71 µs) หรือสลับไป **WASM SIMD 16-thread** (หลักฐานชุมชนชี้ว่า EfficientNet/embedding งานเล็กเร็วกว่า WebGPU บนบางการ์ด) (`DR-V40-D4-03`)
   * **งานขนานขนาดใหญ่ / Batched** (เช่น matmul 4096×4096 เร่ง ~45× vs parallel CPU, FFT batching ใน `queue.submit()` เดียวเร่งสูงสุด 7.5×): ใช้ WGSL ที่ทำ tiling + vec4 loads + fusion และไม่พึ่ง `f64` บน GPU (`DR-V40-D4-03`)

### (ง) Local Offline LLM + LLGuidance + `thc mcp` Sandbox (`DR-V40-AI-04`)

| ระดับฮาร์ดแวร์ | โมเดล & Quantization แนะนำ | การตั้งค่า Constrained Decoding & Repair Loop | มาตรการ Sandbox & Supply Chain (`thc mcp`) |
| :--- | :--- | :--- | :--- |
| **เริ่มต้น / CPU-only** (RAM 8–16 GB, VRAM 4–6 GB) | **Qwen3-4B** `Q4_K_M` (2.5 GB) หรือ `Q6_K` (3.3 GB) / **Typhoon 2.5 4B**; Context 4K–8K | `LLGuidance` (`~50 µs/token`), `enable_thinking=False` รอบ tool call, Qwen3 (`presence_penalty=1.5`, `T=0.7` ห้าม greedy); จำกัด Repair Loop **1–2 รอบ** | ผูก LLM server เฉพาะ **`127.0.0.1`**, ปิด built-in shell/python/web tools; ครอบ `thc mcp` ด้วย **OS Sandbox** (`bwrap`+Landlock/seccomp บน Linux, Seatbelt บน macOS, AppContainer/`cap-std` บน Windows) |
| **นักพัฒนาเดี่ยว** (VRAM 8–12 GB / Mac 16–24 GB) | **Qwen3-4B `Q6_K` (3.3 GB)** (หลัก) หรือ **Qwen3-8B `Q4_K_M`** (~5 GB) / **Typhoon-S-8B** | `thc check --json` คืน 4 ฟิลด์บังคับ: `location`, `observed`, `expected_rule`, `admissible_alternatives` (≤12 รายการ); งบ Repair Loop **4–6 รอบ** | `--network none`, read-only root, ซ่อน `~/.ssh` และ `.env`; **SHA-256 pin** ทั้งไฟล์ GGUF (ใช้ `llama.cpp` built-in Jinja renderer กัน Jinja2 RCE) และ tool schemas (`tools/list` ลำดับคงที่) |
| **สเปกสูง** (VRAM 16 GB+ / Mac 24–32 GB+) | **Qwen3-14B** / **Qwen2.5-Coder-14B** (8.8 GB RAM) | ยุบทีม 07 เป็น **Single Shared LLM + Skill Library** + Deterministic Orchestrator; ย่อชุดเครื่องมือเหลือ `thc_check`, `thc_symbols`, `thc_apply_patch` | แยกข้อมูลภายนอก (README/issue) ออกจากคำสั่งระบบ, ตรวจเอาต์พุตด้วย Schema/AST และขอมนุษย์อนุมัติทีละคำสั่งที่มีผลข้างเคียง |

### (จ) Solo-Maintainer OSS Governance & CI Hardening (`DR-V40-OSS-05`)

1. **ประตูรับ PR และสัญญาอนุญาต:** ระบุสถานะ "Best-effort" และ **Non-Goals ≥ 3–5 ข้อ** ใน `GOVERNANCE.md`/`README.md`; เปิด Issue เสรี แต่รับ AI-assisted PR **เฉพาะ Issue ที่ติดป้าย `accepted`** พร้อม `Assisted-by:`, DCO `Signed-off-by:`, และ **GitHub PR Cap**; ใช้ **MIT OR Apache-2.0**, Single Active Branch, SHA-256 checksums, GitHub PVR + `SECURITY.md` และ **งดจ่าย Bug Bounty** (`DR-V40-OSS-05`)
2. **แยกสิทธิ์ Agent vs Human & ป้องกัน CI:** AI Agent ทำได้เฉพาะ triage/repro; **มนุษย์ถือสิทธิ์ Merge, Secrets และ Release** (`git-cliff` + `release-please` สร้าง Release PR ให้คนกดอนุมัติ); CI ต้อง **ลบ `pull_request_target` (fork checkout)**, ตั้ง `permissions: {}`, pin Action ด้วย **Full Commit SHA**, ย้าย `${{ github.event.* }}` เข้า `env:`, ใช้ **OIDC + Environment Required Reviewer**, เปิด `osv-scanner` + OpenSSF Scorecard, และจัดกลุ่มอัปเดต dependency **รายสัปดาห์** (`DR-V40-OSS-05`)
3. **กันหมดไฟ & สืบทอด:** ทำ `SUCCESSION.md` มอบสิทธิ์กู้คืนให้ผู้ไว้วางใจ 1 คน + Git Mirror นอก GitHub; กระจายทุนนอก GitHub Sponsors; ประเมิน **CHAOSS Project Burnout** รายไตรมาส และตั้งเพดานเวลา triage (เช่น **≤25%** ของเวลาดูแลต่อสัปดาห์) หากเกินให้เข้าโหมด critical/security-only และประกาศพัก (`DR-V40-OSS-05`)

---

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด (Checklist & Guardrails)

### เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria)
* [ ] **D3:** ยืนยันโปรไฟล์ D3-Tiny ปิด heap/VM; ทดสอบ PoC ภาษาไทย UTF-8 วรรณยุกต์ซ้อนผ่าน `defmt` + `rzcobs` → `probe-rs run`; ผูก 3-Tier CI (`cargo test`, Renode, Espressif QEMU `-icount 3`) (`DR-V40-D3-01`)
* [ ] **D4 SIMD:** ยืนยัน `#![forbid(unsafe_code)]` ผ่านบนแกนภาษา, ทดสอบ property-test เทียบผล SIMD กับ scalar บน SoA/AoS, aligned/unaligned, ขอบ overflow และตรวจ assembly หลัง LTO (`DR-V40-D4-02`)
* [ ] **D4 WebGPU:** ยืนยัน 3 เอาต์พุต (WGSL, `naga::Module`, CPU/WASM) ให้ผลตรงกันใน `cargo test`, มี Fusion pass ลด dispatch และมี fallback ทำงานได้เมื่อปิด WebGPU (`DR-V40-D4-03`)
* [ ] **AI-04:** ยืนยัน `thc check --json` คืน 4 ฟิลด์ครบ (`admissible_alternatives` ≤12), `thc mcp` รันใน OS sandbox ปิดเน็ต/ซ่อน `.ssh`/`.env`, ตรวจ SHA-256 ของ GGUF และ tool schema ผ่าน (`DR-V40-AI-04`)
* [ ] **OSS-05:** ยืนยัน `GOVERNANCE.md` (Non-Goals), `CONTRIBUTING.md` (DCO + AI rules), `SUCCESSION.md`, GitHub Actions ไม่มี `pull_request_target` + pin Full Commit SHA + `permissions: {}` (`DR-V40-OSS-05`)

### ข้อห้ามเด็ดขาด (Guardrails)
* **ห้าม (D3):** ใช้ `qemu-system-riscv` มาตรฐานรัน ESP32-C3/C6 (ต้องใช้ Espressif QEMU fork + `-icount 3`); ห้ามปล่อย `defmt-rtt` blocking mode ค้างบนบอร์ดที่ถอดสายดีบักได้ (`DR-V40-D3-01`)
* **ห้าม (D4 SIMD):** ใช้ `packed_simd` (archived), `std::simd` (nightly), Cranelift 256-bit AVX2 YMM, `-C target-cpu=native`, เปิด AVX-512 เป็นค่าเริ่มต้น หรือใช้ `f32`/`f64`/`relaxed_simd`/`-ffast-math`/`algebraic_add()` ในรางการเงิน (`DR-V40-D4-02`)
* **ห้าม (D4 WebGPU):** ยึด `rust-gpu` (nightly), Taichi, หรือใช้ WebGL2 แทน WebGPU Compute; ห้ามเทียบประสิทธิภาพ WGSL `f32` กับ CUDA `f16` แบบปนเปื้อนชนิดข้อมูล (`DR-V40-D4-03`)
* **ห้าม (AI-04):** โหลดโมเดล 7 ตัวพร้อมกันในทีม 07; ห้ามผูก LLM server กับ `0.0.0.0`, ห้ามโหลด Pickle (`.pt`/`.pth`) หรือเปิด shell/python tool ให้ LLM เรียกตรง, ห้ามใช้ Qwen2.5-Coder-3B ในเชิงพาณิชย์ (Research License) (`DR-V40-AI-04`)
* **ห้าม (OSS-05):** ให้ AI Agent ถือสิทธิ์ Merge/Secrets/Release, ห้ามใช้ `pull_request_target` ที่ checkout fork, ห้ามเขียน untrusted input ลง `$GITHUB_ENV`/`$GITHUB_PATH`, ห้ามเปิด paid Bug Bounty (`DR-V40-OSS-05`)

---

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป (`[Information Gap]`)

* **`DR-V40-D3-01`:** ไม่มีขนาดไฟล์ `ReleaseSmall` จริงของ Zig และ `.elf`/RAM ของ Embedded Swift; ไม่มีตารางขนาดไบนารีทางการของ `esp-hal 1.0–1.3` แยกตามชิปและสถานะ `ESP32-S31`; ไม่มีขนาดจริงล่าสุดของ MicroPython v1.27–v1.29 และ `mruby/c` Flash; ไม่มีผลวัด Wasmtime Pulley/Wasm3 Custom Page Sizes บน MCU ≤128 KB; **ไม่มีผลทดสอบสระ/วรรณยุกต์ไทย UTF-8 บน `defmt-decoder`/`probe-rs`/GDB/LLDB/`rustfmt`**; ไม่มีผลวัด RTT throughput บน ESP32 USB-JTAG และไม่พบตัวบทเปเปอร์ EMSOFT/LCTES 2022–2026
* **`DR-V40-D4-02`:** ไม่มี benchmark อิสระสำหรับ SIMD Decimal Batch (`i32`/`i64`/`i128`); ไม่มีตารางวัด loop auto-vectorization ของ `cg_clif` เทียบ LLVM โดยตรง; ยังไม่ยืนยันการขยายมาโครของ `fearless_simd`/`pulp` ภายใต้ `#![forbid(unsafe_code)]`; ไม่พบหลักฐาน WASM ของ `archmage`/`magetypes`; ขาด benchmark อิสระหัวชนหัว `fearless_simd` vs `pulp` vs `wide` และ alignment 32/64-byte; ไม่มีผลทดสอบ bit-for-bit reproducibility ของ LTO+SIMD ข้าม CI builders
* **`DR-V40-D4-03`:** ไม่มีตัวเลข recursion และขีดจำกัดเริ่มต้นครบถ้วนจาก W3C WGSL ฉบับเต็ม; ขาดหลักฐานปฐมภูมิเรื่อง `shader-f16`/subgroups/compatibility mode บน Safari 26 และ Firefox Linux/Android รวมถึง `wgpu` หลัง v29.0.1; ไม่มีตัวเลข dispatch overhead บน D3D12 และ benchmark GB/s ระหว่าง `writeBuffer` กับ `mapAsync`; ไม่ยืนยันสถานะ Wasm memory-control และผลกระทบ COOP/COEP
* **`DR-V40-AI-04`:** ไม่มีผลทดสอบอิสระของ Local Small LLM + Constrained Decoding + `stdio` MCP บน **ThaiCode DSL**; ขาดผลวัดอิสระ Coding/Tool Calling (HumanEval/LiveCodeBench/BFCL) ของโมเดลไทยอธิปไตย (`ThaiLLM-8B`, `Typhoon-S-8B`, `Pathumma 4.0`, `THaLLE-0.2`, `OpenThaiGPT v7.2`); ขาด Tokenizer Fertility ไทย/อังกฤษของ Qwen3/Qwen2.5-Coder/Phi-4-mini/ThaiLLM-8B; ขาด benchmark อิสระของ `mistral.rs`/Candle เทียบ `llama.cpp` และขนาด GGUF ทางการของ Qwen3-14B; ไม่ยืนยัน XGrammar ใน `llama.cpp` และ arbitrary CFG ใน Ollama; ขัดแย้งเรื่องความพร้อมของ ONNX Runtime GenAI; กฎ `Q6_K` vs `Q4_K_M` และเพดานดาวน์โหลดผู้ใช้ไทยยังไม่มีผลวิจัยยืนยัน
* **`DR-V40-OSS-05`:** ผลสำรวจ Tidelift Burnout ล่าสุดอยู่ที่ปี 2024 (ยังไม่มี 2025–2026); ดึงเนื้อหาเต็มของ `lua.org` ("not open development"), `ripgrep`/`fd` `CONTRIBUTING.md` และบันทึก Zig ยุคก่อน ZSF ไม่ได้; ไม่มีการวัดชั่วโมงที่ประหยัดได้จริงจาก `git-cliff`/`release-plz`/`release-please` หรือเทียบ Dependabot vs Renovate; ไม่มีสถิติรายได้มัธยฐาน GitHub Sponsors หรือกองทุนสาธารณะไทยเทียบเท่า Sovereign Tech Agency; `arXiv:2607.04003v1` และ `2611.15159v1` ยังเป็น Preprint และยังไม่มีบันทึกยืนยันหลังกำหนดการบล็อก `pull_request_target` วันที่ 2 ธ.ค. 2026
