# คู่มือปฏิบัติการ: no_std Bare-Metal Runtime, QEMU Microkernel/Unikernel, Capability Security (seL4) และ Interrupt-Safe Async (ThaiCode v4.0 สาย D2)

---

## 1. สรุปกฎเหล็กและค่าพารามิเตอร์มาตรฐาน

| หมวดหมู่ | กฎเหล็ก / ค่าพารามิเตอร์มาตรฐาน | ที่มา |
| :--- | :--- | :--- |
| **เป้าหมาย PoC แรก & ISA** | เริ่มที่ `riscv64gc-unknown-none-elf` (`RV64G` + `lp64d`) บน QEMU `-machine virt` โหมด `core`-only (ไร้ Heap) และใช้ `saturating_*`; Cranelift รองรับเฉพาะ 64-bit (`x86_64`, `aarch64`, `s390x`, `riscv64`) และบังคับ G Extension (`IMAFD + Zicsr + Zifencei`) | (`DR-V40-D2-04-no_std-BareMetal-Runtime-และ-LinkerScript.md`) |
| **มาตรฐาน Rust & Codegen** | ใช้ Rust 2024 (`#![no_std]`, `#![no_main]`, `#[unsafe(no_mangle)]`, `#[unsafe(link_section = "...")]`, `unsafe extern "C"`) คู่ `-C panic=abort` และ `--crate-type=staticlib`; แยก `startup.S` ออกจากโค้ด Cranelift IR (ไม่รองรับ `asm!`) | (`DR-V40-D2-04-no_std-BareMetal-Runtime-และ-LinkerScript.md`) |
| **เส้นทางบูตหลัก/รอง** | หลัก (`x86-64`): **Limine** (v12.x / Base Rev 6) บน UEFI/OVMF (ได้ 64-bit Higher-Half `>=0xffffffff80000000`, HHDM, 4 KiB-aligned map); รอง (`riscv64`): **OpenSBI** v1.9 / SBI v3.0 (เข้า S-mode ที่ `0x80200000`, Sv39/Sv48) | (`DR-V40-D2-05-QEMU-Microkernel-Unikernel-UEFI-SerialConsoleไทย.md`) |
| **สถาปัตยกรรมเคอร์เนล** | เริ่มแบบ **Framekernel/Unikernel** กัก `unsafe` ใน `d2-hal` (เทียบแนวคิด OSTD ~14.0% TCB) แล้วขยายสู่ **Shard-isolated Microkernel** (Ring 3 + `W^X`) | (`DR-V40-D2-05-QEMU-Microkernel-Unikernel-UEFI-SerialConsoleไทย.md`) |
| **Serial UTF-8 ไทย & จอภาพ** | NS16550A UART (`0x3f8` PIO / `0x10000000` MMIO) มี Hardware FIFO เพียง **16 ไบต์** แต่อักขระไทย (`U+0E01`–`U+0E5B`) ใช้ **3 ไบต์/ตัว** (เช่น `"สวัสดีครับ"` = 30 ไบต์); ใช้ `uart_16550` ≥ 0.9.0 + Ring Buffer (เช่น 4 KiB) ใต้ IRQ-safe lock; Framebuffer Phase A ใช้ **4-tier Cell-layered Bitmap** บน Shadow Buffer | (`DR-V40-D2-05-QEMU-Microkernel-Unikernel-UEFI-SerialConsoleไทย.md`) |
| **โมเดลสิทธิ์ & Formal Verification** | ใช้ **Static Topology / Fixed-Capacity Handle Table** + Generation Counter (ตัด Dynamic CDT `revoke()` ใน v0.1) คู่ท่อตรวจ 3 ชั้น: **Miri + Kani** (ทุก PR) → **Aeneas + Lean 4** (ตรรกะสิทธิ์/Parser) → **Verus** (Paging/Allocator; สัดส่วน Proof:Exec เชิงประจักษ์ 2.64:1 ใน VeriSMo, ~2 คน-ปี ใน Atmosphere) | (`DR-V40-D2-06-CapabilityBasedSecurity-และ-FormalVerification-seL4.md`) |
| **สถาปัตยกรรม Async ไร้ฮีป** | **Two-Tier Hybrid**: ชั้นล่างใช้ **SRP** (แบบ RTIC v2, สแตกร่วมเดียว, `BASEPRI`/IRQ masking, วงรอบ `<100 µs–1 ms`) + ชั้นบนใช้ **Heapless Static Async Executor** (แบบ Embassy v0.8–v0.10 คำนวณขนาดตอนคอมไพล์; ลด RAM สถิตได้ 84.1% เทียบ FreeRTOS/C บน STM32F446) | (`DR-V40-D2-07-InterruptSafe-Async-Concurrency-BareMetal.md`) |

---

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ (Decision Table / Workflow Steps)

### (ก) Runtime และ Linker Script: `x86_64` vs `RISC-V` (`DR-V40-D2-04-no_std-BareMetal-Runtime-และ-LinkerScript.md`)

| มิติการตัดสินใจ | `x86_64` (`x86_64-unknown-none`) | `RISC-V` (`riscv64gc-unknown-none-elf`) | กฎปฏิบัติการ |
| :--- | :--- | :--- | :--- |
| **สถานะกับ Cranelift** | เกิด **Soft-Float ABI Mismatch** (Cranelift สมมติว่าเปิด SSE/SSE2 เสมอ แต่ target ปิด SSE) | บังคับ **G Extension** (`IMAFD + Zicsr + Zifencei`) และ `lp64d` (ใช้กับ `rv64im`/`rv64imac` ไม่ได้) | ล็อก PoC แรกเป็น `riscv64gc-unknown-none-elf` คู่ Golden Baseline จาก `rustc`/LLVM; ตั้ง `enable_probestack = false`, `use_colocated_libcalls = false` |
| **ABI & Stack / Red Zone** | SysV AMD64 มี **128-byte Red Zone** ใต้ `RSP` (target ปิดให้โดยปริยาย แต่ Cranelift ยังไม่ยืนยันแฟล็กปิด) + ใช้ IST กัน Triple Fault | ใช้ `a0`–`a7`, `gp` (`x3`), `tp` (`x4`), `mtvec`/`stvec`, `mscratch`, `mcause` และ `ECALL` ผ่าน OpenSBI | แยก `startup.S` ตั้ง `sp`, `__global_pointer$`, ล้าง `.bss`, คัดลอก `.data`; หากใช้ `cg_clif` กับ `asm!` ให้ตั้ง `CG_CLIF_FORCE_GNU_AS=1` |
| **Linker Layout & Flags** | ใช้ PIE + `kernel` code model (เอื้อ Remap สู่ Higher-Half); ระวัง segment RWX | ระวังไม่ให้ทับหน่วยความจำ OpenSBI (`fw_jump.elf`) บน QEMU `virt`; ตั้ง `gp` หรือใส่ `--no-relax` เมื่อต้องการลำดับคำสั่งคงที่ | แยก VMA (`> RAM`) และ LMA (`AT > FLASH`) ใน `.ld`; ใส่ `(READONLY)` ใน `.rodata` + `-z max-page-size=0x1000` (GNU `ld`) หรือใช้ `ld.lld` (`-z noseparate-code`) |

### (ข) UEFI/Limine และ Serial Console UTF-8 ภาษาไทย (`DR-V40-D2-05-QEMU-Microkernel-Unikernel-UEFI-SerialConsoleไทย.md`)

1. **Stage 0 (Bootstrap & Headless CI)**: บูต `x86-64` ด้วย **Limine (v12.x / Base Rev 6)** บน QEMU UEFI/OVMF (ปักหมุดเวอร์ชัน QEMU/OVMF กันบั๊กแพ็กเกจ); รันด้วย `-display none -serial stdio -no-reboot -device isa-debug-exit,iobase=0xf4,iosize=0x04 -serial file:serial.log` และหลีกเลี่ยง Multiboot2
2. **Stage 1 (Framekernel Core)**: แยก `d2-hal` (รวม `unsafe` ทั้งหมด) และ `d2-core` (Safe Rust); สร้าง GDT ใหม่ + TSS + IST (เริ่ม 20 KiB) สำหรับ Double Fault; ล้างแฟล็ก `DF` และ `NT` ที่ทางเข้าทุก trap/syscall; ตั้ง 4-level Paging (`PML4 → PT`) ทับสิทธิ์ `-rwx` ของ Limine เป็น **W^X**; เปิด PIT (~1 kHz)
3. **Stage 2 (Thai UTF-8 Serial & Framebuffer)**:
   - **Serial**: ใช้ `uart_16550` ≥ 0.9.0 ปิด interrupt ระหว่าง `init()`, ตรวจ `fifo_enabled()`, ส่งผ่าน Software Ring Buffer (เช่น 4 KiB) ภายใต้ IRQ-safe lock เพื่อไม่ให้สตรีม 3 ไบต์ขาดกลางอักขระ (`U+FFFD`) เมื่อยาวเกิน FIFO 16 ไบต์
   - **Framebuffer**: วาดลง RAM Shadow Buffer + Dirty Rectangles; Phase A ใช้ **4-tier Cell-layered Bitmap** (Mn เป็น zero-width พร้อมยกหลบวรรณยุกต์เหนือสระบน) ก่อนทดสอบ Phase B ด้วย `harfrust` + `read-fonts`
4. **Stage 3 (Shard Isolation & RISC-V)**: เพิ่ม Ring 3 + `W^X` แยกตัวแปลงฟอนต์/UTF-8 ออกจาก Ring 0 แล้วพอร์ต `d2-hal` สู่ `riscv64` ผ่าน **OpenSBI v1.9 (SBI v3.0)**

### (ค) Capability Security และ Formal Verification (`DR-V40-D2-06-CapabilityBasedSecurity-และ-FormalVerification-seL4.md`)

| ชั้นการป้องกัน / ตรวจสอบ | กลไกที่บังคับใช้ | เครื่องมือและขอบเขต | ข้อจำกัดที่ต้องรับมือ |
| :--- | :--- | :--- | :--- |
| **1. Capability Model (v0.1)** | Static Topology + Fixed-Capacity Handle/CNode Table + Generation Counter (กัน ABA); แยกสิทธิ์ใช้งานกับ `TRANSFER`/`DUPLICATE` และลดสิทธิ์ทางเดียว | Safe Rust (`#![forbid(unsafe_code)]`) นอก `os-core`; ปลั๊กอินภายนอกรันใน Userspace ผ่าน WASI 0.3 / Component Model | ตัด Full Dynamic CDT `revoke()` ทิ้งในรุ่นแรกเพื่อคุม Latency และลดต้นทุนบทพิสูจน์ |
| **2. ท่อตรวจ PR (Base CI)** | ตรวจ Aliasing UB (Stacked/Tree Borrows), Overflow, Panic-freedom และ Contracts (`requires`/`ensures`/`loop_invariant`) | **Miri** + **Kani** (CBMC บน Rust MIR) | Kani ไม่ตรวจจับ Aliasing UB, Data Races หรือ Invalid Inline Asm; ฟีเจอร์ `contracts` (`#128044`) ของ Rust ยัง Unstable |
| **3. ท่อพิสูจน์ตรรกะ (Pure Logic)** | แปล Capability State Machine และ IPC Parser สู่ฟังก์ชันบริสุทธิ์เพื่อพิสูจน์ Negative Properties | **Aeneas + Lean 4** (Extrinsic ITP ไม่แก้ซอร์ส Rust) | ต้องแยก Pure Core ออกจาก MMIO/Concurrency และอาศัยผู้เชี่ยวชาญ Lean 4 |
| **4. ท่อพิสูจน์ระดับล่าง (Kernel)** | พิสูจน์ Paging, Memory Allocator และ Lock-free Queue ด้วย Linear Ghost Types | **Verus** (SMT Z3) | เขียน Spec/Lemma ซับซ้อนเมื่อโครงสร้างใหญ่; ต้องทำ Proof Review โดยมนุษย์เสมอ |

### (ง) Static Heap-Free Async Executor (`DR-V40-D2-07-InterruptSafe-Async-Concurrency-BareMetal.md`)

1. **Static Task Tree & Intrusive Queue**: บังคับ Scoped Nursery ในระดับคอมไพเลอร์ (งานลูกจบก่อนงานแม่) และคำนวณขนาด state machine + ลิงก์คิวแบบ intrusive ลงหน่วยความจำ static (จับ RAM ล้นตั้งแต่ตอน link)
2. **ISR → Waker Safe Path**: ใช้ `enable_and_hlt` กัน lost wakeup; **เช็คหัวคิวด้วย load ธรรมดาก่อนเรียก `AtomicPtr::swap` (`take_all`)** เพื่อกันคำสั่ง `ldrex`/`strex` ทำให้ WFE หลุดตื่นค้าง (อาการ RP2350 Issue #4818); บนชิปไร้ CAS (`thumbv6m`, `riscv32i`) ใช้ `critical-section` v1.0 single link-time provider + `portable-atomic`
3. **Type-Safe Cancellation & No Futurelock**: ห้ามถือ lock/`critical-section` ข้าม `.await`; ห้ามส่ง `&mut future` เข้า `select!`; บังคับตัวจัดการฮาร์ดแวร์/DMA เป็น **Linear / Undroppable Types** (ต้องเรียก `abort_and_wait` ก่อนออกจาก scope) และใช้ Bounded Actor (`ector` style) ส่ง offset/pointer แทนการคัดลอก payload ใหญ่
4. **การตรวจ 3 ระดับ (Host → QEMU → Silicon)** (เลี่ยง "The Emulation Trap" ของ QEMU TCG):

| ระดับการตรวจ | เครื่องมือแนะนำ | สิ่งที่ยืนยันได้ | สิ่งที่ห้ามใช้รับรอง |
| :--- | :--- | :--- | :--- |
| **1. Host** | `futures-concurrency`, `embedded-hal-mock`, Miri | State machine, ตรรกะโปรโตคอล, Cancellation ที่ checkpoint, UB ไร้ฮาร์ดแวร์ | พฤติกรรมรีจิสเตอร์จริง, Memory barrier หรือเวลาทำงาน |
| **2. QEMU** | `probe-rs` / `qemu-system-*` (ระวัง S-mode/OpenSBI) | Startup (`.data`/`.bss`), Linker script, Fault/MPU isolation | Interrupt latency, Jitter, `DMB` ordering (x86_64 TSO บัง) และ MMIO delay |
| **3. Silicon จริง** | `DWT->CYCCNT` (`volatile` + `__DSB()`), `SysTick`, GPIO + Oscilloscope | Ground-truth latency, Jitter, Deep-sleep wake, การหลุดหลับ WFE, Interrupt storm/DMA | ต้องระวังผลจาก flash wait-states, cache และ AHB/DMA bus contention |

---

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด (Checklist & Guardrails)

### เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria)
- **ELF & Linker**: ไม่มี `LOAD` segment ที่มีสิทธิ์ `RWX` พร้อมกัน; ไม่ทับพื้นที่ OpenSBI บน QEMU `virt`; ทดสอบ `cargo clean` เมื่อแก้ `naked_asm` (`DR-V40-D2-04-no_std-BareMetal-Runtime-และ-LinkerScript.md`)
- **QEMU CI & Faults**: บูตและปิดอัตโนมัติผ่าน `isa-debug-exit`; Stack Overflow ถูกจับโดย IST Double Fault Handler โดยไม่เกิด Triple Fault; `W^X` กระตุ้น Page Fault เมื่อเขียน `.text` หรือรัน `.rodata`/`.data`/stack (`DR-V40-D2-05-QEMU-Microkernel-Unikernel-UEFI-SerialConsoleไทย.md`)
- **Thai UTF-8 & Rendering**: ส่ง `"สวัสดีครับ"` (30 ไบต์), `"ภาษาไทย"` (21 ไบต์), `"กี้"` (9 ไบต์ / 1 คอลัมน์), `"ปุ๋ย"`, `"ก็"`, `"ญู"`, `"ฐุ"`, `"อำ"` (`U+0E33`) ผ่าน Ring Buffer แล้วตรวจ `serial.log` ว่า valid UTF-8 100% ไร้ `U+FFFD`; Shadow Buffer นับ `"กี้"` เป็น 1 คอลัมน์และวรรณยุกต์ไม่ทับสระบน (`DR-V40-D2-05-QEMU-Microkernel-Unikernel-UEFI-SerialConsoleไทย.md`)
- **Hardware Traps & TCB**: ล้าง `NT`, `DF` และรีจิสเตอร์ผู้ใช้ทุก Trap/Syscall; ล้างสล็อต PMP/MMU ที่ไม่ใช้เมื่อสลับ Context; ตรวจ Miri + Kani ผ่านทุก PR (`DR-V40-D2-06-CapabilityBasedSecurity-และ-FormalVerification-seL4.md`)
- **Concurrency & Silicon**: ทดสอบ Host → QEMU → Silicon จริงด้วย `DWT->CYCCNT` ภายใต้ interrupt storm และ DMA burst (`DR-V40-D2-07-InterruptSafe-Async-Concurrency-BareMetal.md`)

### ข้อห้ามเด็ดขาด (Guardrails)
- **ห้าม** ใช้ Cranelift คอมไพล์ลงเป้าหมาย 32-bit (`rv32`, `i686`) หรือ `rv64im`/`rv64imac` และห้ามรันโค้ด `x86_64` ของ Cranelift โดยไม่ปิด Red Zone/ตรวจ SSE (`DR-V40-D2-04-no_std-BareMetal-Runtime-และ-LinkerScript.md`)
- **ห้าม** ใช้ Multiboot2 สำหรับต้นแบบ 64-bit ใหม่, ห้ามใช้ `ttf-parser` (unmaintained) หรือ C++ HarfBuzz ในเคอร์เนล `no_std`, และ **ห้าม** สร้าง Rust `&T` ชี้ไปยัง MMIO หรือ Framebuffer โดยตรง (`DR-V40-D2-05-QEMU-Microkernel-Unikernel-UEFI-SerialConsoleไทย.md`)
- **ห้าม** พึ่ง Formal Verification เพียงอย่างเดียวโดยไม่ตรวจจุดบอดฮาร์ดแวร์ (flags/PMP/IOMMU/FPU) และห้ามนำ `nostd_async` v0.8.0 หรือ custom `RawWaker` vtable ที่ไม่ปลอดภัยมาใช้ (`DR-V40-D2-06-CapabilityBasedSecurity-และ-FormalVerification-seL4.md`, `DR-V40-D2-07-InterruptSafe-Async-Concurrency-BareMetal.md`)
- **ห้าม** ถือ lock/`critical-section` ข้าม `.await`, ห้ามดรอป DMA/Hardware Future แบบเงียบ (`Drop != rollback`), และ **ห้าม** ใช้ผลสีเขียวจาก QEMU TCG มารับรอง interrupt latency, jitter, `DMB` memory ordering หรือ MMIO delay (`DR-V40-D2-07-InterruptSafe-Async-Concurrency-BareMetal.md`)

---

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

- **[Information Gap — Runtime & Linker]** ไม่พบแฟล็ก `disable_red_zone` ของ Cranelift บน `x86_64`; ไม่มีผล `abi-cafe` หรือ Benchmark บน `no_std`; สเปก `riscv-cc.adoc` ส่วนที่เข้าถึงได้ไม่ระบุตัวเลข 16-byte stack alignment และ LP64E ครบถ้วน; ไม่ยืนยันสถานะ GP-relaxation ใน `ld.lld` ปี 2026 (`DR-V40-D2-04-no_std-BareMetal-Runtime-และ-LinkerScript.md`)
- **[Information Gap — Boot & Thai Console]** ไม่พบสเปกเต็มของ Limine Base Rev 6, ค่า PAT/cache ของ Framebuffer `x86-64` และการรองรับภาษาไทยของ Flanterm; ไม่มี Benchmark อิสระเทียบเวลาบูต UEFI Direct vs Limine; ไม่เห็นสูตร bit-shift เต็มของ `isa-debug-exit`; OpenSBI v3.0 ยังไม่มีส่วนขยาย Framebuffer มาตรฐาน; ยังไม่มีตัวเลขงบ RAM/Stack และความถูกต้องภาษาไทยของ `harfrust` บน `no_std` (`DR-V40-D2-05-QEMU-Microkernel-Unikernel-UEFI-SerialConsoleไทย.md`)
- **[Information Gap — Capability & Verification]** ไม่พบ Worst-Case Latency (cycles/µs) ของ seL4 CDT `revoke()`; ไม่มี IPC Benchmark อิสระข้ามระบบ (seL4/Zircon/Redox/Hubris/Atmosphere/Unikraft) บนฮาร์ดแวร์เดียวกัน; ไม่ยืนยันขอบเขตล่าสุดของ Atmosphere (SOSP 2025) ด้าน CDT/Binary/Non-interference และกำหนดการเสถียรของ Rust `contracts` (`#128044`) (`DR-V40-D2-06-CapabilityBasedSecurity-และ-FormalVerification-seL4.md`)
- **[Information Gap — Bare-Metal Async]** ไม่มี Benchmark ควบคุมตัวแปรเดียวกันเทียบ RTIC v2 vs Embassy v0.8–v0.10 vs FreeRTOS 11.x; ขาดข้อมูล `executor-interrupt` บน RISC-V (Embassy ยังไม่รองรับ); ไม่มีตัวเลขภาคสนามของ Linear DMA Tokens / `futures-concurrency` ใต้ interrupt storm และ `AsyncDrop` ABI ยังไม่นิ่ง (`DR-V40-D2-07-InterruptSafe-Async-Concurrency-BareMetal.md`)
