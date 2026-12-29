# แผนย้าย Wasmtime LTS ก่อน EOL 2027-02-20, WASI Component Model และ Cranelift-Only Sandbox

คู่มือปฏิบัติการระดับ Tier 2 สำหรับการย้ายรันไทม์ปลั๊กอินไม่ไว้ใจ (Untrusted Plugin Runtime) ของ ThaiCode จาก **Wasmtime 52.0.1** ก่อนสิ้นสุดการสนับสนุน (EOL) วันที่ **20 กุมภาพันธ์ 2027** (เหลือเวลา 53 วัน ณ วันที่ 29 ธันวาคม 2026) ไปสู่สาย **48.x LTS** ในโหมด **Cranelift-Only** ควบคู่กับสัญญา **WASI Component Model** (`DR-V22-WT-01-แผนย้าย-Wasmtime-LTS-และ-WASI-Component-Model.md`)

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน

การกำหนดค่ารันไทม์และรอบการปล่อยรุ่นต้องยึดเกณฑ์เชิงปริมาณและข้อกำหนดทางการต่อไปนี้เป็นค่าตั้งต้นในทุกบริการ (`DR-V22-WT-01`):

*   **รอบชีวิตและการย้ายรุ่น LTS:** Wasmtime ออกรุ่นใหญ่ทุกวันที่ 20 ของเดือน (ตัดกิ่ง `release-X.0.0` และ `-rc.1` วันที่ 5); รุ่นปกติ (Non-LTS) สนับสนุนเพียง **2 เดือน** ส่วนรุ่นสนับสนุนระยะยาว (Long-Term Support: LTS) ออกทุก 12 รุ่นใหญ่ (เลขรุ่นหารด้วย 12 ลงตัว) และสนับสนุน **24 เดือน** โดยทีมสนับสนุนพร้อมกันมากสุด 2 สาย LTS + 2 สายปกติ (`DR-V22-WT-01`)
*   **รุ่นเป้าหมายหลัก (`v48.0.12+` LTS):** กิ่ง `48.0.0` ตัดเมื่อ 5 สิงหาคม 2026, ออกรุ่น 20 สิงหาคม 2026, และ **EOL 20 สิงหาคม 2028** ทำให้มีอายุสนับสนุนเหลือราว **18 เดือน** หลังกำหนด EOL ของ 52.x (20 กุมภาพันธ์ 2027); แพตช์ความปลอดภัยถูกพอร์ตย้อนกลับ (Backport) โดยคงความเข้ากันได้ของ API แต่ **ไม่ Backport ฟีเจอร์ใหม่เด็ดขาด** ส่วนการแก้บั๊กที่ไม่ใช่ความปลอดภัยทำตามความสมัครใจ (Best-effort) (`DR-V22-WT-01`)
*   **ความผูกพันของไฟล์คอมไพล์ล่วงหน้า (`*.cwasm`):** ผลลัพธ์จาก `wasmtime compile`, `Module::serialize` และ `Engine::precompile_module` ผูกติดกับเลขรุ่นแพตช์แบบตรงตัว ต้องล้างแคชและสร้างใหม่ทุกครั้งที่ขยับแพตช์ย่อย (`DR-V22-WT-01`)
*   **ความเข้ากันได้และการเปลี่ยนผ่าน WASI 0.2 / 0.3:** Wasmtime 46+ เปิดใช้ **WASI 0.3.0** (รับรอง 11 มิถุนายน 2026) และ `component-model-async` เป็นค่าเริ่มต้น และรุ่น 47 (20 กรกฎาคม 2026) เปิดใช้ **Wasm GC และ Exceptions** เป็นค่าเริ่มต้น (เอกสาร API หมายเหตุว่า `gc` ยังพัฒนาไม่สมบูรณ์เต็มที่); WASI 0.3 **ไม่เข้ากันย้อนหลังระดับอินเทอร์เฟซ** กับ WASI 0.2 (ลบ `wasi:io`, เปลี่ยน `pollable` เป็น owned `future<T>`/`stream<T>` ที่ห้ามยืม, ยุบ `wasi:sockets` จาก 7 เหลือ 2 อินเทอร์เฟซ) แต่ Wasmtime 46+ และ `wasmtime serve` รันทั้งสองรุ่นควบคู่กันได้ (ตกไปใช้ `wasi:http/proxy` เมื่อไม่ส่งออก `service` world) (`DR-V22-WT-01`)
*   **เพดานประสิทธิภาพ WASI 0.3 และ Canonical ABI:** โครงสร้าง async task ข้ามคอมโพเนนต์เพิ่มต้นทุนราว **3.5 เท่า** แม้ในการเรียกซิงโครนัสล้วน (ผลวัด Nick Fitzgerald ที่ Bytecode Alliance อ้างอิง), `cabi_memory_at` **ห้ามใช้หน่วยความจำร่วม (Shared Memory)** โดยสิ้นเชิง (ทดสอบบน 49.0.3), และเธรดร่วมมือ (Cooperative Threads) ไม่ถูกโฮสต์แทรกสลับแบบ Preemptive จึงต้องพึ่ง Epoch/Fuel (`DR-V22-WT-01`)
*   **ค่าจำกัดแซนด์บ็อกซ์ (Sandbox Limits):** คง `signals_based_traps(true)`, ใช้ `Config::wasm_backtrace_max_frames` (ค่าเริ่มต้น **20 เฟรม** หรือ `None`) แทน `wasm_backtrace` ที่เลิกใช้แล้ว, เปิด Epoch Interruption (ซอร์สระบุ benchmark **14.4%**; ผลวัดชุมชน Pinky: ไม่มี gas 6.054 ms, Epoch 7.633 ms หรือ **+26.1%**, Sync Fuel 8.624 ms หรือ **+42.5%**) คู่กับ `StoreLimits` (`DR-V22-WT-01`)

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ (Decision Table & Workflow Steps)

### 2.1 ตารางตัดสินใจเลือกรุ่น Wasmtime (`48.x LTS` vs `52.x` vs `53.x` vs `60.x LTS` vs `36.x LTS`)

การเลือกสายรุ่นต้องพิจารณาเส้นตาย **2027-02-20** เทียบกับความพร้อมของฟีเจอร์และการบำรุงรักษาระยะยาว (`DR-V22-WT-01`):

| รุ่นรันไทม์ | สถานะและวัน EOL | ผลกระทบ Breaking & WASI | ข้อสรุปการตัดสินใจสำหรับ ThaiCode |
| :--- | :--- | :--- | :--- |
| **Wasmtime 48.x LTS (`v48.0.12+`)** | LTS 24 เดือน; EOL **20 ส.ค. 2028** | ถอยรุ่นใหญ่ 4 รอบจาก 52.x; ตัดกิ่งก่อน WASI 0.3.1 6 วัน; คง WASI 0.3.0, GC, Exceptions | **เป้าหมายหลักที่แนะนำ:** ได้อายุคุ้มครอง 18 เดือนหลังเส้นตาย ลดภาระอัปเกรดและ rebuild `*.cwasm` รายเดือน |
| **Wasmtime 52.x (`v52.0.1`)** | Non-LTS 2 เดือน; EOL **~20 ก.พ. 2027** | สายปัจจุบัน ไม่มี Breaking เพิ่มใน 52.0.x | **ห้ามค้างใช้งาน:** หมดอายุใน 53 วันและหยุดรับแพตช์ความปลอดภัยหลัง 2027-02-20 |
| **Wasmtime 53.x (`53.0.0`)** | Non-LTS 2 เดือน; คาดออก ~20 ม.ค., EOL **~20 มี.ค. 2027** | SemVer-major ใหม่และบังคับ rebuild `*.cwasm` | **เส้นทางสำรองเท่านั้น:** ใช้เฉพาะเมื่อพบ Blocker ที่ถอยกลับ 48.x ไม่ได้ โดยต้องอัปเกรดต่ออีก 7 รุ่นจนถึง 60.x |
| **Wasmtime 60.x LTS** | LTS 24 เดือน; คาดออก **~ส.ค. 2027**, EOL ~ส.ค. 2029 | คาดว่าสะสม Breaking 12 รุ่นใหญ่เทียบ 48.x; อาจได้ Lazy ABI / CM 1.0 ที่นิ่งขึ้น | **เป้าหมายระยะยาว (Q4 2027):** ออกช้ากว่าเส้นตาย 2027-02-20 ราว 6 เดือน ใช้รอบนี้ไม่ได้ |
| **Wasmtime 36.x LTS** | LTS 24 เดือน (36.0.21–36.0.24); คาด EOL **~ส.ค. 2027** | เก่ากว่า 48.x 12 รุ่นใหญ่; ไม่มี WASI 0.3, GC, Exceptions เป็นค่าเริ่มต้น | **ไม่แนะนำ:** เหลืออายุเพียง ~6 เดือนหลังเส้นตายและถอยมาตรฐานไกลเกินไป |

### 2.2 ขั้นตอนย้ายรุ่น, WIT Lockstep และ Cranelift-Only (8 ขั้นตอนก่อน 2027-02-15)

1.  **สำรวจการพึ่งพาและสแกนช่องโหว่ (29 ธ.ค. 2026 – 5 ม.ค. 2027):** รัน `cargo tree -i wasmtime` เพื่อจับ transitive dependency ทั่ว workspace และรัน `cargo-audit` เทียบ `Cargo.lock` กับฐาน RUSTSEC ปี 2026 (`DR-V22-WT-01`)
2.  **ตรวจเกณฑ์ Blocker การถอยรุ่น (5 – 10 ม.ค. 2027):** ตรวจ `RELEASES.md` ระหว่าง `v48.0.0`–`v52.0.1`, ตรวจ MSRV ของ Rust, และตรวจว่าปลั๊กอินพึ่งพาฟีเจอร์ **WASI 0.3.1/0.3.2** (`map<K, V>`, `implements`, `external-id`, `exit-with-code`) หรือไม่ หากติด Blocker ให้สลับไปเส้นทางสำรอง `53.0.x` (`DR-V22-WT-01`)
3.  **ยืนยันแพตช์ CVE ที่ยังไม่ปิด Gap (ก่อน 12 ม.ค. 2027):** ตรวจ Release Notes / GHSA ของแท็ก `v48.0.12` (หรือแพตช์ `48.0.x` ล่าสุด) ว่าแก้ `CVE-2026-156175`, `GHSA-2fwf-9c8x-wc25`, `RUSTSEC-2026-0422`, `CVE-2026-24116`, `CVE-2025-64345` และ `GHSA-9wmf-xf3h-r8pr` แล้วหรือไม่ (`DR-V22-WT-01`)
4.  **บังคับโหมด Cranelift-Only แบบคงที่:** ตั้ง `default-features = false` ใน `Cargo.toml` แล้วเปิดเฉพาะ feature ที่จำเป็น (เช่น `runtime`, `cranelift`, `async`, `component-model`, `pooling-allocator`) โดย **ไม่เปิด `winch`**, ตรวจ workspace feature unification ไม่ให้เครตอื่นดึง `winch` เข้ามา และทบทวนปิด `wat`, `coredump`, `debug-builtins`, `profiling`, `addr2line` (`DR-V22-WT-01`)
5.  **ล็อกเวอร์ชัน WIT Lockstep และรักษา WASI 0.2 ควบคู่:** ยึดหลักว่าแก้ไข signature ใน WIT คือ Breaking Change ทันที (เพิ่มเมธอดใหม่ปลอดภัย); ตรึงชุด `wasmtime`, `wit-bindgen` (WASI 0.2 ต้อง ≥ 0.34; เป้าหมาย `wasm32-wasip2` เสถียรตั้งแต่ Rust 1.85), `wasm-tools`, `wasmparser`, `wat` ให้ตรงรุ่นใน `Cargo.lock` พร้อม smoke test บน CI; คงปลั๊กอิน WASI 0.2 ไว้ควบคู่กับ WASI 0.3 เพื่อเลี่ยง overhead 3.5 เท่าและข้อจำกัด toolchain ภาษาอื่น (เช่น Go) (`DR-V22-WT-01`)
6.  **เสริมแกร่ง Epoch, OOM และ Backtrace:** เปิด `epoch_interruption`, เรียก `Store::set_epoch_deadline` และ `Store::epoch_deadline_async_yield_and_update` ทุกครั้ง, ครอบ async WASI host functions ด้วย `tokio::time::timeout` เพื่อกัน blocking host call ค้าง, แนบ `StoreLimitsBuilder` ผ่าน `Store::limiter` (และพิจารณา `PoolingAllocationConfig` สำหรับงานพร้อมกันสูง พร้อมเพดาน GC heap) เพื่อปิดจุดบอด `memory.copy` ที่เช็ก epoch แค่ครั้งเดียว, และตั้ง `wasm_backtrace_max_frames` กับ `wasm_backtrace_details` อย่างชัดเจน (`DR-V22-WT-01`)
7.  **Rebuild `*.cwasm` อัตโนมัติและซ้อน OS Sandbox:** ผูกไปป์ไลน์ deploy ให้ล้างแคชและสร้าง `*.cwasm` ใหม่ทุกครั้งที่เลขแพตช์เปลี่ยน แล้วห่อโฮสต์โพรเซสด้วย Podman หรือ systemd (`seccomp`, unprivileged user namespaces, read-only filesystem) ตามคำแนะนำ Red Hat (`DR-V22-WT-01`)
8.  **Canary Cutover (1 – 15 ก.พ. 2027):** ซ้อมโหลด `memory.copy`, blocking I/O timeout และ trap storm บน staging ก่อน cutover ภายใน **15 กุมภาพันธ์ 2027** เพื่อเผื่อเวลา rollback 5 วัน และตั้งวาระประเมิน 60.x LTS ใน Q4 2027 (`DR-V22-WT-01`)

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด (Checklist & Guardrails)

### 3.1 เช็กลิสต์ตรวจรับก่อนส่งมอบ (Acceptance Checklist)
*   **Cargo & Feature Graph:** `cargo tree -i wasmtime` ไม่พบ `winch` ใน build graph; `cargo-audit` ผ่านเกณฑ์สำหรับ RUSTSEC ปี 2026 และยืนยันว่า `48.0.12+` ปิดช่องโหว่ `CVE-2026-115889`, `CVE-2026-115893`, `CVE-2026-34971`, hostcall fuel bypass (แก้ใน `48.0.11`) และ host function panic DoS (แก้ใน `48.0.9`) (`DR-V22-WT-01`)
*   **Sandbox Limits Runtime Gate:** ทดสอบยืนยันว่าปลั๊กอินที่วนลูป CPU, สั่ง `memory.copy` ขนาดใหญ่, เรียก blocking host I/O, หรือเกิด trap storm ถูกตัดวงจรด้วย Epoch + `tokio::time::timeout` + `StoreLimits` + `wasm_backtrace_max_frames` โดยไม่ทำให้โฮสต์ดับหรือ OOM (`DR-V22-WT-01`)
*   **WIT & WASI 0.3 Compliance:** Smoke test คอมไพล์ปลั๊กอินด้วยชุด `wit-bindgen`/`wasm-tools` ที่ล็อกใน `Cargo.lock` ผ่านครบ และปลั๊กอิน WASI 0.3 ไม่ใช้ shared memory กับ `cabi_memory_at` (`DR-V22-WT-01`)
*   **Artifact & OS Isolation:** ไปป์ไลน์สร้าง `*.cwasm` ใหม่ตรงกับเลขแพตช์ Wasmtime และรันใต้ OS-level sandbox (`seccomp`, read-only filesystem) (`DR-V22-WT-01`)

### 3.2 ข้อห้ามเด็ดขาด (Guardrails)
*   **ห้ามเปิด Winch สำหรับปลั๊กอินไม่ไว้ใจ:** ห้ามเปิด feature `winch` หรือ `-Ccompiler=winch` (มีประวัติ `CVE-2026-34987` sandbox escape บน aarch64) และห้ามปล่อยให้ workspace feature unification เปิด `winch` โดยอ้อม (`DR-V22-WT-01`)
*   **ห้ามละเลยขีดจำกัด Epoch/Fuel และ Backtrace:** ห้ามปิด `signals_based_traps(true)` (เสี่ยง `CVE-2026-24116` SIGSEGV), ห้ามพึ่ง Epoch/Fuel โดยไม่ใส่ `tokio::time::timeout` บน async host call หรือไม่ใส่ `StoreLimits` กัน `memory.copy`, ห้ามเรียก `WasmBacktrace::force_capture` ในเส้นทาง error ที่ปลั๊กอินกระตุ้นได้, และห้ามปล่อย `WasmBacktraceDetails::Environment` ผ่าน `WASMTIME_BACKTRACE_DETAILS` โดยไม่ตั้งใจ (`DR-V22-WT-01`)
*   **ห้ามใช้ Shared Memory ใน WASI 0.3 และห้ามนำ `*.cwasm` ข้ามแพตช์:** ห้ามเปิด shared memory บน WASI 0.3 (`cabi_memory_at` ปฏิเสธโดยตรง) และห้ามโหลดไฟล์ `*.cwasm` จากรุ่นแพตช์อื่น (`DR-V22-WT-01`)
*   **ห้ามอ้างอิงข้อมูลทุติยภูมิที่คลาดเคลื่อน:** `[UNVERIFIED — DROP]` บล็อกภายนอกที่ระบุว่า WASI 0.3 เปิดตัวในเดือนกุมภาพันธ์ 2026 (วันรับรองทางการที่ถูกต้องคือ **11 มิถุนายน 2026**) (`DR-V22-WT-01`)

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

*   **Diff Breaking Changes และ MSRV (`DR-V22-WT-01`):** `[Information Gap]` ขาดรายการ `RELEASES.md` ครบถ้วนระหว่าง `v48.0.0` ถึง `v52.0.1` และ MSRV แยกตามสาย (บนกิ่ง `main` พบคอมมิตปรับเป็น Rust 1.95.0 แต่ยังไม่ยืนยันว่าตรงกับ `48.x` หรือ `49.x–52.x`)
*   **วันที่ EOL ทางการของ `36.x` และกำหนดออก `60.x LTS` (`DR-V22-WT-01`):** `[Information Gap]` ตารางบนหน้า `stability-release.html` เรนเดอร์ด้วย JavaScript จึงยังไม่ได้ตัวเลขวันที่ทางการตรงๆ (ตัวเลข ส.ค. 2027 และ ส.ค. 2029 มาจากการคำนวณตามกฎ 12 รุ่นใหญ่)
*   **สถานะแพตช์ CVE และบั๊ก Winch (`DR-V22-WT-01`):** `[Information Gap]` ยังไม่ยืนยันเลขรุ่นแก้ไขบน `48.0.12`/`52.0.1` สำหรับ `CVE-2026-156175` (บน `48.0.12`), `GHSA-2fwf-9c8x-wc25`, `RUSTSEC-2026-0422`, `CVE-2026-24116`, `CVE-2025-64345`, `GHSA-9wmf-xf3h-r8pr`, รหัส CVE ของบั๊ก Winch `table.copy`/`fill`/`init` และการจับคู่ 1:1 ของ `RUSTSEC-2026-0379`/`0380` กับ `CVE-2026-115889`/`115893`; รวมถึงข้อขัดแย้งเรื่อง PoC ของ `CVE-2026-115889` ระหว่าง DevGuard กับ SOCRadar/Tenable
*   **Lockstep Matrix และ WASI 0.3.2/0.3.3 (`DR-V22-WT-01`):** `[Information Gap]` ขาดตารางจับคู่เวอร์ชันทางการของ `wasm-tools`/`wit-bindgen` สำหรับ `48.x`/`52.x`, ขาด changelog ทางการของ WASI 0.3.2 (13 ต.ค. 2026) และผลปล่อยจริงของ WASI 0.3.3 (แผน 8 ธ.ค. 2026)
*   **ค่าคงที่เริ่มต้นของ Sandbox และบริบท Benchmark (`DR-V22-WT-01`):** `[Information Gap]` ขาดตัวเลขค่าคงที่ `DEFAULT_INSTANCE_LIMIT`, `DEFAULT_MEMORY_LIMIT`, `DEFAULT_TABLE_LIMIT`, `max_wasm_stack`, เพดาน `ResourceTable` และบริบทเปรียบเทียบ Fuel vs Epoch ที่ถูกตัดตอนใน `config.rs.html`
