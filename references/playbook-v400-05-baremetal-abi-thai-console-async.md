# ABI ระดับ Bare-Metal, Limine/UEFI, คอนโซลภาษาไทย no_std, Capability Microkernel และ Interrupt-Safe Async

คู่มือปฏิบัติการพร้อมใช้ (Tier 2 Distilled Playbook) สำหรับ ThaiCode v4.0 สาย D2 (Bare-Metal OS) นี้สังเคราะห์กฎเหล็ก ตารางตัดสินใจ เช็กลิสต์ตรวจรับ และช่องว่างข้อมูลจากเอกสารวิจัย `DR-V40-D2-08-BareMetal-ABI-Cranelift-RedZone-และ-Limine.md` และ `DR-V40-D2-09-ThaiConsole-no_std-Capability-และ-BareMetal-Async.md` เท่านั้น เพื่อเป็นเกณฑ์ปฏิบัติงานตรงสำหรับ AI Agent โดยไม่ต่อเติมตัวเลขหรือข้อสรุปนอกหลักฐาน

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน

การออกแบบเคอร์เนลไร้ไลบรารีมาตรฐาน (no_std Kernel) คอนโซลภาษาไทย และระบบงานพร้อมกัน (Concurrency) ระดับล่างต้องยึดค่าพารามิเตอร์และข้อจำกัดที่ยืนยันได้จากแหล่งปฐมภูมิในตารางด้านล่างนี้เป็นเกณฑ์บังคับ

| หมวดหมู่ | กฎเหล็กและค่าพารามิเตอร์มาตรฐาน (Standard Parameters) | เอกสารที่มา |
| :--- | :--- | :--- |
| สถาปัตยกรรม 64-bit vs 32-bit | Cranelift รองรับ `x86_64`, `aarch64` (เพิ่ม 128-bit atomics ใน Wasmtime v51.0.0) และ `riscv64`; **ไม่รองรับ 32-bit** (`i686`, `rv32`, ARM32, MIPS, SPARC, PowerPC — ต้องใช้ `pulley`) | `DR-V40-D2-08` |
| ข้อจำกัด Codegen ของ Cranelift | ยังไม่ยืนยันแฟล็ก `disable_red_zone` (System V ABI มี red zone 128 ไบต์), soft-float ปิด SSE และ `extern "x86-interrupt"`; DWARF ไร้ผู้ดูแลหลัก; ไม่รองรับ Windows SEH Funclets และมีบั๊กคืนค่า `i128` บน `x86_64` Windows | `DR-V40-D2-08` |
| ข้อกำหนด RISC-V & `ld.lld` | RVE (`ilp32e`/`lp64e`) มี 16 เรจิสเตอร์ (`x0–x15`), 6 int arg regs, 2 callee-saved, `__riscv_e`; `ILP32E` จัดแนวสแต็ก 4 ไบต์และห้ามใช้ร่วมกับ `D`; `ld.lld` ตั้ง `--no-relax-gp` เป็นค่าเริ่มต้น | `DR-V40-D2-08` |
| สคริปต์เชื่อมโยง (Linker Script) | แยก `PT_LOAD` ด้วย `PHDRS` (`FLAGS(6)` RW, `FLAGS(5)` RX, `FLAGS(4)` R) จัดแนวหน้าหน่วยความจำ `0x1000` (4,096 ไบต์) ที่ Higher-Half `0xffffffff80000000` กันเซกเมนต์ `RWX` | `DR-V40-D2-08` |
| บูตโปรโตคอล (Boot Protocol) | Limine v11.1.0 / v12.x รองรับ `SUPPORTED_BASE_REVISION 6`; ให้สแต็กแรกเข้าอย่างน้อย **64 KiB** (65,536 ไบต์), Memory Map จัดแนว 4,096 ไบต์ และ GDT 7 descriptors | `DR-V40-D2-08` |
| ตัวจัดรูปอักขระไทย `no_std` | `HarfRust` (0.8.3–0.16.2) ช้ากว่า HarfBuzz <25% (ผู้พัฒนาอ้าง) และต้องตรวจ `allocation_successful()` (`alloc`); เพดาน **32 MiB** ใช้เฉพาะโหมดทดลอง `wasm` (`wasmi`); `Swash` ใช้ `Context` ไร้ฮีปชั่วคราว | `DR-V40-D2-09` |
| ตัวจัดสรรคงที่และฟอนต์แรสเตอร์ | `alloc-no-stdlib` v3.0.0 รองรับฟรีลิสต์บนสแตก 64 KiB หรือ `HeapPrealloc` 6 MiB; `ttf-parser` จำกัด 32 variable tuples บนสแตก; `noto-sans-mono-bitmap` 0.4.0 ไร้ฮีปและไร้ทศนิยม | `DR-V40-D2-09` |
| ไมโครเคอร์เนลและการพิสูจน์ | `seL4` IPC 316 ns (Cortex-A9) / 3,180 cycles (Zynq เทียบ FreeRTOS 2,414 cycles); Global worst-case interrupt latency **180,000–200,000 cycles** (~225–250 µs @ 800 MHz); `Atmosphere` (SOSP 2025) ใช้ Rust+Verus | `DR-V40-D2-09` |
| ตัวดำเนินการ Async ระดับล่าง | `Embassy` ไร้ฮีป (ขนาดสแตติกที่ Linker); `InterruptExecutor` รองรับ **Cortex-M และ ARMv7-A/AArch64 GICv1/v2 เท่านั้น** (RISC-V รองรับเฉพาะ ESP32 ผ่าน `esp-rtos`); สูตรสแต็กเผื่อ 256–1,024 ไบต์ | `DR-V40-D2-09` |
| การแก้บั๊ก RP2350 & WFE | Embassy PR #6659 (Load-Before-Atomic-Swap) ลดรอบลูป RP2350 (150 MHz) จาก ~1.1M เหลือ 2.5 รอบ/วินาที (440,000×) และลดกระแสจาก **27.65 mA เหลือ 20.35 mA** (~26.4%) | `DR-V40-D2-09` |

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ

การเลือกเครื่องมือระดับเคอร์เนลต้องแยกแยะความพร้อมใช้งานจริงออกจากจุดเสี่ยงเชิงฮาร์ดแวร์และคอมไพเลอร์ เพื่อให้ทุกชั้นตั้งแต่ Bootloader จนถึง Async Executor ทำงานสอดคล้องกัน

### 2.1 สถาปัตยกรรม ABI ระดับ Bare-Metal และ Limine Rev 6 เทียบ Direct UEFI

เมื่อพัฒนาเคอร์เนล `no_std` บน `x86_64`, `aarch64` หรือ `riscv64` ทีมวิศวกรรมต้องประเมินความพร้อมของแบ็กเอนด์ `Cranelift` และตัวบูตโหลดเดอร์ตามเมทริกซ์ด้านล่าง (`DR-V40-D2-08`)

| แกนการตัดสินใจ | ทางเลือก A | ทางเลือก B | คำตัดสินและเงื่อนไขบังคับ |
| :--- | :--- | :--- | :--- |
| แบ็กเอนด์คอมไพเลอร์เคอร์เนล | `rustc_codegen_cranelift` (`cg_clif`) | `LLVM` / `rustc` มาตรฐาน | ใช้ **LLVM** สำหรับเคอร์เนลผลิตจริง (`x86_64`/`aarch64`) จนกว่า `cg_clif` จะปิดบั๊ก AArch64 HFA (#1525) และยืนยันแฟล็ก `red-zone`/`soft-float`/`x86-interrupt` (`DR-V40-D2-08`) |
| การผ่อนคลายลิงเกอร์ RISC-V | เปิด `--relax-gp` | คงค่าเริ่มต้น `--no-relax-gp` ของ `ld.lld` | คง **`--no-relax-gp`** และไม่นิยาม `__global_pointer$` เพื่อเลี่ยงบั๊ก `llvm-project#72405` (ลบ `LUI` ร่วม) และข้อผิดพลาด `.option norvc` (`DR-V40-D2-08`) |
| โปรโตคอลบูตช่วงต้น | Limine Base Revision 6 (v11.1.0 / v12.x) | บูตตรงผ่าน UEFI (`.efi` / `uefi-rs`) | เลือก **Limine Rev 6** เมื่อต้องการลดความซับซ้อน (ได้ Paging 64-bit, HHDM, GDT, สแต็ก ≥64 KiB, MP parking ข้าม 4 สถาปัตยกรรม); เลือก **Direct UEFI** เมื่อต้องการตัดสเตจกลางและตั้ง PAT Write-Combining (`0x7040600070406` → `0x7010600070106`) ด้วยตนเอง (`DR-V40-D2-08`) |

ขั้นตอนจัดทำอิมเมจเคอร์เนลที่ปลอดภัยจากการละเมิดสิทธิ์หน่วยความจำ (`DR-V40-D2-08`) มี 4 ลำดับดังนี้:
1. กำหนด `PHDRS` ใน Linker Script แยก 4 เซกเมนต์ (`limine_requests` RW, `text` RX, `rodata` R, `data`/`bss` RW) โดยจัดแนว `ALIGN(0x1000)` ทุกขอบเขต
2. วางตำแหน่ง Higher-Half ที่ `0xffffffff80000000` และรักษามาร์กเกอร์ `.limine_requests_start` ด้วย `KEEP(...)`
3. คอมไพล์โดยคง `--no-relax-gp` บน RISC-V (หรือหากจำเป็นต้องเปิด `--relax-gp` ให้จัดแนว `gp` ไม่ต่ำกว่าตัวแปรโกลบอลที่ใหญ่สุด)
4. ตรวจสอบ Program Headers ด้วย `llvm-readelf -l` ทุกครั้งหลังคอมไพล์เพื่อยืนยันว่าไม่มีเซกเมนต์ `RWX`

### 2.2 การจัดรูปและเรนเดอร์คอนโซลภาษาไทยในสภาพแวดล้อม no_std

การจัดรูปข้อความภาษาไทย (Thai Shaping) ที่มีสระบน/ล่าง วรรณยุกต์หมวด `Mn` และสระอำ (`U+0E33`) ต้องแยกความต่างระหว่างการไม่พึ่ง `std` (`no_std`) กับการไม่ใช้ฮีปเลย (`no_alloc`) (`DR-V40-D2-09`)

| คอมโพเนนต์ | สถานะ `no_std` / `alloc` | จุดแข็งที่ยืนยันได้ | ข้อจำกัดและการใช้งานจริง (`DR-V40-D2-09`) |
| :--- | :--- | :--- | :--- |
| `HarfRust` (0.8.3–0.16.2) | `no_std` + `libm` (tracing); OpenType ปกติใช้ `alloc` | ไร้ `unsafe` (เว้น `bytemuck`), `icu_properties 2.3`, มี Bounded Shaping Work | ใช้เมื่อเคอร์เนลมี Fixed-Pool (`alloc-no-stdlib`) และต้องตรวจ `Buffer::allocation_successful()` เสมอ |
| `Swash` (0.2.10–0.2.11) | `libm` (`core_maths`), ป้าย `no-std`; ไร้ฮีปชั่วคราว | เก็บแคชใน `Context` นำพื้นที่ขับออกกลับมาใช้ซ้ำ, รองรับ Universal Shaping Engine | เหมาะกับงานจำกัดการจัดสรรหน่วยความจำ แต่ยังไม่ยืนยันการตัด `alloc` ทั้งหมดหรือผลไทย |
| `noto-sans-mono-bitmap` | `no_std`, `no_alloc`, ไร้เลขทศนิยม | ฟอนต์แรสเตอร์สำเร็จรูป ปลอดภัยสูงสุดใน Early Boot | ใช้แสดงข้อความ ASCII/Debug ช่วง Early Boot ก่อนเปิดคอนโซลไทยเต็มรูป |
| `Flanterm` (C99) | Freestanding ไม่พึ่ง OS | รองรับ `console_codes(4)`, flush callback, `flanterm_fb_set_framebuffer()` | เป็น Terminal Emulator ฐาน แต่ต้องตรวจสอบ `src/flanterm.c` เรื่อง combining marks ก่อนใช้กับไทย |

หมายเหตุสำคัญ: ไลบรารี `utf8proc` (Unicode 18.0.0) และ `c-utf8-valid` ทำหน้าที่ถอดรหัสและทำ Normalization (NFC/NFD) เท่านั้น ไม่สามารถทดแทน OpenType Shaping (`GDEF`/`GSUB`/`GPOS`) ของ `HarfRust` หรือ `Swash` ได้ (`DR-V40-D2-09`)

### 2.3 Capability CDT, Linear DMA Tokens และ Bare-Metal Async (กัน WFE Lost-Wakeup)

การออกแบบระบบจัดการสิทธิ์และวงจร Async ภายใต้พายุการขัดจังหวะ (Interrupt Storm) ต้องเลือกใช้กลไกให้ตรงกับฮาร์ดแวร์และข้อกำหนดเวลาแฝง (`DR-V40-D2-09`)

| เป้าหมายงาน | กลไก / เฟรมเวิร์กที่แนะนำ | แนวทางปฏิบัติและข้อจำกัดที่ต้องคุม (`DR-V40-D2-09`) |
| :--- | :--- | :--- |
| การเพิกถอนสิทธิ์ (CDT) | โมเดล Preemption Points แบบ `seL4_CNode_Revoke()` | ต้องออกแบบจุดแทรกขัดจังหวะ (Preemption Points) เพื่อคุมความหน่วงขัดจังหวะรวม (ฐานเทียบ seL4: 180k–200k cycles) และระวังกรณีขอบที่ `revoke()` ทำลายเธรดผู้เรียกเอง |
| วงรอบควบคุม `< 1 ms` (`< 100 µs`) | `RTIC v2` (Hardware Tasks + Priority Ceilings) | ใช้ฮาร์ดแวร์ทาสก์ลด Lock ซอฟต์แวร์; ใช้ร่วมกับ `Embassy HAL` หรือ `rtic-sync` ได้; ประมาณสแต็กจากผลรวมเฟรม + IRQ overhead + ส่วนเผื่อ 256–1,024 ไบต์ |
| งาน Async I/O `> 1 ms` (Cortex-M) | `Embassy` (`InterruptExecutor` + `SyncExecutor`) | เปิด `unsafe-assume-single-core` สำหรับ `InterruptExecutor`, ตั้ง IRQ priority ก่อนเรียก `start()` และห้ามแก้ภายหลัง; ทาสก์ไม่รับ generic/non-static lifetime |
| งาน Async บน `RISC-V` | `embassy-executor-riscv` (Cooperative เท่านั้น) | **ห้ามพึ่ง `executor-interrupt`** บน RISC-V ทั่วไป (รองรับเฉพาะ Cortex-M และ ESP32 ผ่าน `esp-rtos`); รอมาตรฐาน CLIC (4,096 เส้น, 8-bit priority) เสถียร |
| การกัน WFE Lost-Wakeup & RP2350 | ARM Event Latch (`SCR.SEVONPEND = 1`) + Load-Before-Swap | เปิด `SCR.SEVONPEND = 1` ให้ pending IRQ ปลุก `WFE`; บน RP2350 ตรวจคิวว่างด้วย Plain Load ก่อน `AtomicPtr::swap()` เพื่อเลี่ยง Sticky Event Register จาก `ldrex/strex` |

สำหรับ **Linear DMA Tokens** เพื่อกันการยกเลิก Future กลางคันจนบัฟเฟอร์ถูกใช้งานระหว่างถ่ายโอนข้อมูล ยังไม่มีหลักฐานรูปแบบสำเร็จรูปในไดรเวอร์ Embassy/RTIC โดยมีเพียงหลักการจาก *The Embedonomicon* ให้ใช้ `mem::drop` (แทน `mem::forget`) เพื่อให้ตัวทำลาย (`Drop`) ของ Transfer สั่งหยุดฮาร์ดแวร์ DMA ได้อย่างปลอดภัย (`DR-V40-D2-09`)

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด

ก่อนผนวกรวมโค้ดเคอร์เนลและคอนโซลเข้าสู่สายหลักของ ThaiCode v4.0 D2 เอเจนต์และผู้ตรวจสอบต้องผ่านรายการตรวจรับและปฏิบัติตามข้อห้ามต่อไปนี้อย่างเคร่งครัด

### เช็กลิสต์ตรวจรับ (Verification Checklist)

ผู้ตรวจสอบต้องยืนยันผ่านชุดทดสอบและเครื่องมือวิเคราะห์ระดับไบนารีครบทั้ง 4 รายการต่อไปนี้ก่อนอนุมัติส่งมอบ:
*   **ตรวจเซกเมนต์ ELF (`DR-V40-D2-08`):** รัน `llvm-readelf -l` ยืนยันการแยก `PT_LOAD` 4 เซกเมนต์และไม่มีเซกเมนต์ `RWX` พร้อมเช็ก `--no-relax-gp` บน RISC-V
*   **ตรวจ AArch64 ABI และ Write-Combining (`DR-V40-D2-08`):** หากทดสอบ `cg_clif` บน AArch64 ต้องรัน `abi-cafe` ตรวจ HFA ที่มีอาร์กิวเมนต์อื่นแทรกคั่น และตรวจรีจิสเตอร์ PAT WC บน x86_64 เมื่อเขียน VRAM แบบ Write-only
*   **ตรวจการจัดรูปไทยและการใช้ฮีป (`DR-V40-D2-09`):** ทดสอบ `HarfRust`/`Swash` ด้วยคำที่มีสระบน-ล่าง วรรณยุกต์ `Mn` และ `U+0E33` พร้อมตรวจ `Buffer::allocation_successful()` และวัด Stack Watermark
*   **ตรวจการหลับและปลุกของ CPU (`DR-V40-D2-09`):** ทดสอบลูปว่างบนฮาร์ดแวร์ (เช่น RP2350) ยืนยันว่า `WFE` เข้าโหมดหลับจริงโดยไม่เกิด busy-loop จากคำสั่ง exclusive access

### ข้อห้ามเด็ดขาด (Strict Guardrails)

เพื่อป้องกันความเสียหายเงียบของหน่วยความจำและอาการค้างระดับฮาร์ดแวร์ ห้าม AI Agent ละเมิดข้อห้ามต่อไปนี้ในทุกกรณี:
*   **ห้ามใช้ Cranelift บน 32-bit หรือ Production Kernel โดยไม่ตรวจ (`DR-V40-D2-08`):** ห้ามคอมไพล์ `i686`/`rv32` ด้วย Cranelift, ห้ามพึ่ง DWARF หรือ Windows SEH ของ Cranelift และห้ามใช้ `cg_clif` บน `x86_64-unknown-none` จนกว่าจะยืนยันการปิด red-zone และ SSE
*   **ห้ามสรุปเหมารวมเรื่อง Limine WC และ RISC-V `has_v` (`DR-V40-D2-08`):** ห้ามสมมติว่า Limine Rev 6 ตั้ง PAT/MTRR WC ให้อัตโนมัติบน x86_64 และห้ามบังคับส่วนขยาย `V` บน RISC-V จนกว่าจะตรวจสอบบริบท `RELEASES.md` เต็ม
*   **ห้ามปะปนงบหน่วยความจำและห้ามใช้ `SEV; WFE; WFE` (`DR-V40-D2-09`):** ห้ามนำเพดาน 32 MiB ของ `HarfRust` โหมด `wasm` มาใช้วัด OpenType shaper ปกติ, ห้ามปิด IRQ ผ่าน NVIC `ICER` แล้วคาดหวังให้ปลุก `WFI` (ต้องใช้ `PRIMASK`), และห้ามใช้ลำดับ `SEV; WFE; WFE` ที่เสี่ยงพลาดการปลุกเมื่อ IRQ แทรก

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป ([Information Gap] / [UNVERIFIED — DROP])

หัวข้อต่อไปนี้เป็นช่องว่างข้อมูลที่ขาดหลักฐานปฐมภูมิยืนยันในเอกสารต้นฉบับ จึงห้าม AI Agent คาดเดาหรือแต่งตัวเลขขึ้นมาเติมเต็มโดยเด็ดขาด

| ประเด็นที่ยังขาดข้อสรุป | สถานะและรายละเอียดช่องว่าง (`DR-V40-D2-08`, `DR-V40-D2-09`) | การดำเนินการที่จำเป็นเพื่อปิดช่องว่าง |
| :--- | :--- | :--- |
| แฟล็ก Cranelift `no_std` Kernel | `[Information Gap]` ไม่พบชื่อแฟล็ก/ค่าเริ่มต้นของ `disable_red_zone`, `soft-float` ปิด SSE และ `x86-interrupt` ใน `cranelift-codegen` (`DR-V40-D2-08`) | ตรวจ `isa/x64/settings.rs` และ `abi.rs` ในคลัง Wasmtime โดยตรง |
| RISC-V `LP64E` และบัก `ld.lld` | `[Information Gap]` ไม่พบ `riscv-cc.adoc` ต้นฉบับ (stack alignment ของ LP64E, ตาราง `sp/gp/tp`), สถานะปี 2026 ของ `#72405` และเอกสาร `--warn-rwx-segments` ของ `ld.lld` (`DR-V40-D2-08`) | ตรวจ `riscv-elf-psabi-doc` และ `llvm/llvm-project#72405` |
| Diff Limine Rev 6 & Boot Benchmark | `[Information Gap]` ไม่มี Diff เต็ม Rev 4→5→6, ฟิลด์ `limine_framebuffer`, ค่า PAT x86_64 ของ Rev 6, เอกสาร `uefi-rs` และเวลาบูตเทียบ Limine vs UEFI (`DR-V40-D2-08`) | อ่าน `PROTOCOL.md` / `limine.h` รุ่นปี 2026 และวัดเวลาบูตบน QEMU/OVMF |
| Thai `no_std` RAM/Stack & `Flanterm` | `[Information Gap]` ขาด `Cargo.toml` ไร้ `alloc` ของ `HarfRust`, ขาดขนาด `Context` ของ `Swash`, ขาดผลทดสอบภาษาไทย (`Mn`/`U+0E33`) และไม่พบ `src/flanterm.c` (`DR-V40-D2-09`) | รัน `--no-default-features` วัด Stack/Heap และตรวจ `src/flanterm.c` |
| IPC Benchmark & `seL4_CNode_Revoke()` | `[Information Gap]` ขาดตัวเลข IPC/บทพิสูจน์ของ `Atmosphere` (SOSP '25), `Hubris`, `Zircon`, `Redox OS`, ตัวเลขแยกของ `seL4_CNode_Revoke()` และสถานะ Rust `contracts` `#128044` (`DR-V40-D2-09`) | อ่านบทความ SOSP '25 ฉบับเต็มและรันไมโครเบนช์มาร์ก `seL4_CNode_Revoke()` |
| Interrupt Storm & Linear DMA Tokens | `[UNVERIFIED — DROP]` ขาดผลวัด `p99`/`p99.9` ภายใต้ Interrupt Storm, บันทึก `Embassy v0.8–v0.10`, Memory Ordering ใน PR `#6659` และรูปแบบ Linear DMA Tokens จริงในไดรเวอร์ (`DR-V40-D2-09`) | ตั้งฮาร์ดแวร์เทสต์เบดยิง IRQ ถี่สูงและตรวจ `commit b87d2df` กับโค้ด DMA |
