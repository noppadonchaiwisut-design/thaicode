# การลดรูป Unboxed/StackMap บน Cranelift, Salsa Persistence/MSVC Linker และ DWARF/PDB ภาษาไทย

คู่มือปฏิบัติการระดับ Tier 2 สำหรับวิศวกรและตัวแทนปัญญาประดิษฐ์ (AI Agent) ในการพัฒนาส่วนต่อขยายระบบคอมไพล์ล่วงหน้า (Ahead-of-Time Compilation: AOT), การจัดเก็บแคชแบบเพิ่มส่วน (Incremental Persistence), การเชื่อมโยงไบนารีบนวินโดวส์ที่ทำซ้ำได้ (Reproducible MSVC Linker) และการดีบักซอร์สภาษาไทยผ่านโปรโตคอลผู้ปรับต่อการดีบัก (Debug Adapter Protocol: DAP) สำหรับ ThaiCode v3.0 (DR-V30-B2-07, DR-V30-B4-04, DR-V30-B2-08)

## 1. สรุปกฎเหล็กและค่าพารามิเตอร์มาตรฐาน

การกำหนดค่าฐานรากของรันไทม์และทูลเชนต้องยึดตามตัวเลข แฟล็ก และข้อจำกัดที่ตรวจสอบได้จากเอกสารปฐมภูมิเท่านั้น เพื่อป้องกันความคลาดเคลื่อนของหน่วยความจำ ตัวชี้ และพิกัดภาษาไทย

*   **แผนที่สแต็กฝั่งผู้ใช้ (User Stack Maps) บน Cranelift:** ใช้กลไก `stack_map = [...]` ในส่วนหน้า (Frontend: `cranelift-frontend`) ร่วมกับคำสั่ง `store.i64 notrap` และ `load.i64 notrap` บนสล็อตสแต็กเสมือน (`ss0`) เพื่อรองรับการอ้างอิงตัวเก็บขยะ (GC Reference) ขนาด 32 บิตบนสถาปัตยกรรม 64 บิต และตัดภาระแฝงในโหมดไร้ตัวเก็บขยะ (Zero-GC) โดยข้ามรอบ `emit_stackmaps` เมื่อไม่มีชนิดอ้างอิง (DR-V30-B2-07)
*   **ประสิทธิภาพและการเร่งความเร็ว Cranelift AOT:** Cranelift คอมไพล์เร็วกว่า LLVM `-O0` เพียง 20–35% และช้ากว่าตัวคอมไพล์ผ่านรอบเดียว (Single-Pass Compiler) ถึง 16 เท่า จึงเหมาะกับโหมด AOT มากกว่าการเป็นตัวคอมไพล์ขณะรันขั้นต้น (Tier-1 JIT) ขณะที่ Wasmtime ใช้หน้ากันชน (Guard Pages) ขนาด 32 MiB หรือ 4 GiB ร่วมกับการดักจับสัญญาณ (Signals-Based Traps) แทนการตรวจขอบเขตแบบชัดแจ้งซึ่งทำให้ช้าลง 1.2–1.8 เท่า และ Wasmtime 47 เปิดใช้ Wasm GC กับข้อยกเว้น (Exceptions) โดยปริยาย (DR-V30-B2-07)
*   **ความคงทนของ Salsa และตัวเปรียบเทียบ:** ฟีเจอร์ทางเลือก `persistence` ของ `salsa` (ล็อกรุ่นตรงกับ `salsa-macros` / `salsa-macro-rules` 0.28.5, Rust Edition 2024, `rust-version = "1.95"`) ผูกกับ `serde` 1.0.219 และ `erased-serde` 0.4.62 ในรูปแบบภาพรวมหน่วยความจำก่อน (Memory-First Snapshot) ส่วน `comemo` เก็บแฮช SipHash 1-3 ขนาด 128 บิตในสถานะระดับโพรเซส (Global Cache) และขับออกตามอายุ (เช่น `evictAge` = 1 หรือ 10) โดยไม่มีการแคชลงดิสก์ (DR-V30-B4-04)
*   **แฟล็กเชื่อมโยงไบนารีบน Windows MSVC:** ใช้แฟล็ก `"/DEBUG"` และ `"/PDBALTPATH:%_PDB%"` (มีเอกสารทางการบน Microsoft Learn) ร่วมกับ `--remap-path-prefix` ของ `rustc` ที่ไม่แก้พาธ `.pdb` ด้วยตนเอง สำหรับ `lld-link` รองรับ `/Brepro` (ใช้แฮช `xxHash64` เป็น `TimeDateStamp` และเขียน `IMAGE_DEBUG_TYPE_REPRO` ขนาด 0 ไบต์) และ `/TIMESTAMP:<val>` (ตั้งแต่ `lld-link` >= 18.1 เคารพ `SOURCE_DATE_EPOCH` โดยลำดับ `/timestamp:` > `/Brepro`) พร้อมกำหนด `codegen-units = 1` ในโปรไฟล์รีลีส (DR-V30-B4-04)
*   **หน่วยคอลัมน์มาตรฐานและตัวดีบักภาษาไทย:** มาตรฐาน `ECMA-426` ฉบับที่ 1 (`"version": 3`) กำหนดคอลัมน์โค้ดปลายทางเป็นหน่วยรหัส UTF-16 (UTF-16 Code Units) สำหรับ JS/CSS และดัชนีไบต์ (Byte Indices) สำหรับ WebAssembly เนื่องจากอักขระไทยอยู่ในระนาบพื้นฐาน (BMP: `U+0E00`–`U+0E7F`) จึงกิน 3 ไบต์ UTF-8 ต่อ 1 หน่วย UTF-16 (ต่างกัน 3 เท่า) และหากสระอำ `U+0E33` ถูกแตกเป็น `U+0E4D`+`U+0E32` จะเพิ่มอีก +3 ไบต์ และ +1 หน่วย UTF-16 (DR-V30-B2-08)
*   **ข้อจำกัดตัวดีบักเบื้องหลัง (Backend Debugger):** `gdb -i=dap` (ตั้งแต่รุ่น 14.x) บังคับพึ่งพา CPython ซึ่งถูกตัดออกจากทูลเชน Windows GNU ขนาดเล็กอย่าง `w64devkit` (หากลิงก์ Python 3.10 จะเพิ่มขนาด `gdb.exe` จากประมาณ 13 MB เป็น 36 MB และเพิ่มไฟล์ราว 5,200 ไฟล์) จึงต้องใช้ `lldb-dap` หรือตัวแปลงสาย GDB/MI (`-i=mi3`) บน Windows GNU (DR-V30-B2-08)

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ

### 2.1 การแทนค่า Unboxed, UserStackMap และ Tail Calls บน Cranelift

การเลือกรูปแบบแทนค่าข้อมูล (Value Representation) และการลดรูปคำสั่งลง Cranelift IR (CLIF) ต้องเชื่อมโยงกับความสามารถของ `stack_map` และการแยกเส้นทางเย็น (Cold Blocks) เพื่อไม่ให้ตัวปรับแต่งกลาง (Mid-end) ย้ายคำสั่งข้ามจุดปลอดภัย (Safepoint) (DR-V30-B2-07)

| ทางเลือก / กลไก | หลักการและบิตที่ใช้งาน | ข้อดีต่อเส้นทางเร็ว (Fast-Path) และ `stack_map` | ข้อจำกัดและความเสี่ยงหลัก | คำแนะนำสำหรับ ThaiCode v3.0 |
| :--- | :--- | :--- | :--- | :--- |
| **Unboxed Typed Layout** | ใช้ `i32`/`i64` หรือทศนิยมดิบ และใช้ `i32` สำหรับอ้างอิง GC บน 64-bit | ไม่ต้องตัดแท็ก แปลงตรงเป็น CLIF ระบุเฉพาะสล็อตตัวชี้ GC ลง `stack_map` | ใช้ได้เฉพาะจุดที่อนุมานหรือกำกับชนิดข้อมูลได้แน่นอน | **แนะนำหลัก** สำหรับตัวแปรที่ทราบชนิดคงตัว (Type-Directed Lowering) |
| **Low-bit Tagging** | แบบ Erlang (60-bit int + 4-bit tag) หรือ Wasmtime `i31ref` (`I31_DISCRIMINANT`) | ประมวลผลในรีจิสเตอร์ทันที คัดกรอง `i31ref` ออกจากรูทได้ | สูญเสียช่วงบิตจำนวนเต็ม และต้องล้างบิตแท็ก (`and -16`) | **ทางเลือกรอง** สำหรับสล็อตค่าพลวัตที่เน้นจำนวนเต็มขนาดเล็ก |
| **NaN-boxing** | วางแท็กในช่อง `f64` (เช่น `(0x1FFF0 \| type) << 47` ของ SpiderMonkey) | บรรจุค่าในคำเดียว 64 บิต โดย `stack_map` ใหม่ขจัดตัวขวางเดิม | `stack_map` ยังไร้มาตรฐานติดตามสล็อตยูเนียน และขัดกับแอดเดรส > 48 บิต / CHERI 128-bit | **ชะลอ/ระวัง** หากเปิดใช้ต้องตรวจแท็กที่ Safepoint เอง |
| **AArch64 Upper-Byte TBI** | เปิด 8 บิตบนผ่าน `prctl(PR_SET_TAGGED_ADDR_CTRL, ...)` บน Linux | ฮาร์ดแวร์ละเลยไบต์บน ลดคำสั่ง mask ก่อนเข้าถึงหน่วยความจำ | ห้ามแท็ก `sp`/`x29`/PC และแท็กหายใน `sigcontext.fault_address` | **ใช้เฉพาะ ARM64 Linux** ห้ามแตะเรกิสเตอร์เฟรมสแต็ก |
| **Cold Blocks + `return_call`** | แยกเส้นทางช้าเข้า Cold Block และใช้ `return_call` ใน CLIF | มิดเอนด์ไม่ยกงานช้าเข้าเส้นทางร้อน ("Never hoist out of a cold block") | `return_call` บังคับ Tail CC ทั้งสองฝั่ง ไม่แก้ Parallel Move (Wasmtime #6530) และหลบ `max_wasm_stack` | **ใช้ Cold Block** สำหรับ IC/Fallback และบังคับนับเชื้อเพลิง (Fuel Metering) คู่ `return_call` |

ขั้นตอนการปล่อย `stack_map` ใน `cranelift-frontend`: (1) คำนวณการวิเคราะห์ความเป็นอยู่ของค่าแบบย้อนกลับ (Backwards Data-Flow Liveness Analysis) โดยยึดนิยามการไหลย้อนกลับมาตรฐานแทนสมการที่พิมพ์สลับ `live_in`/`live_out` ในบทความต้นฉบับ (2) เดินย้อนคำสั่ง CLIF ในแต่ละบล็อก เมื่อพบตัวชี้ GC ที่ยังมีชีวิตข้าม Safepoint ให้จองสล็อต `ss0` แทรก `store`/`load` แบบ `notrap` และบันทึกสล็อตลง `stack_map` เพื่อเปิดทางให้ Alias Analysis กำจัดโหลดซ้ำได้อัตโนมัติ (DR-V30-B2-07)

### 2.2 Salsa Persistence เทียบกับ comemo และ Reproducible MSVC Linker

การออกแบบแคชข้ามเซสชันและการสร้างไบนารีบน Windows ต้องแยกความรับผิดชอบระหว่างตัวจัดการคิวรีในหน่วยความจำกับแฟล็กของตัวเชื่อมโยงอย่างชัดเจน (DR-V30-B4-04)

| แกนตัดสินใจ | ตัวเลือกที่ 1 | ตัวเลือกที่ 2 | เงื่อนไขตัดสินใจและข้อควรระวัง |
| :--- | :--- | :--- | :--- |
| **Incremental Engine** | **Salsa `#[tracked(persist)]`**: ใช้ `serde`/`erased-serde` เก็บเป็นทูเพิล (หรือกำหนดฟังก์ชันเอง) รองรับการบันทึก/โหลด Snapshot ลงดิสก์ | **comemo (`#[memoize]` / `#[track]`)**: เก็บ SipHash 128-bit ใน Global Cache คุมขนาดด้วย `evictAge` ไม่ต้องผูกกับฐานข้อมูลกลาง | เลือก **Salsa** เมื่อต้องการบันทึกรูปภาพสถานะข้ามการเปิดปิดโปรเซส (โดยต้องเขียนตัวตรวจ Schema Version เอง) เลือก **comemo** หากต้องการแฮชเมมโมรีเบาและไม่แคชลงดิสก์ (DR-V30-B4-04) |
| **Linker บน Windows** | **`lld-link` + `/Brepro` / `/TIMESTAMP:`**: รองรับ `SOURCE_DATE_EPOCH` (>= 18.1) และกำหนด TimeDateStamp เป็นแฮช xxHash64 | **MSVC `link.exe` + `/PDBALTPATH:%_PDB%`**: เป็นแฟล็กที่มีเอกสารทางการรองรับบน Microsoft Learn | ใช้ `/PDBALTPATH:%_PDB%` คู่ `--remap-path-prefix` เสมอ หลีกเลี่ยงการพึ่ง `/NOCOFFGRPINFO` และ `/NOVCFEATURE` โดยไม่ตรวจผลไบนารีจริง เพราะไร้ HelpText ยืนยันการทำงานใน `Options.td` (DR-V30-B4-04) |
| **ความนิ่งของ Build** | **กำหนด `codegen-units = 1`** + ตรึง `RUSTFLAGS` + `--locked` | **ค่าเริ่มต้นหลายคอร์ (`-Z threads=8`)**: เสี่ยงผลผลิตเปลี่ยนตามจำนวนคอร์ | `--locked` ล็อกเพียงเวอร์ชันใน `Cargo.lock` ไม่การันตีแฮชไบนารีเท่ากันข้ามเครื่อง จึงต้องคุม `codegen-units = 1` และระวังบั๊กค้างใน `rustc` (`.natvis`, `-Clto=fat`, `LF_BUILDINFO`) (DR-V30-B4-04) |

### 2.3 Sidecar `.thaimap` และสถาปัตยกรรม DAP-over-DAP Proxy

เนื่องจาก DWARF, CodeView/PDB และ ECMA-426 ไม่มีนิยามแผนผังซอร์สภาษาไทยสำเร็จรูป ตัวกลางโปรโตคอล (DAP-over-DAP Proxy) ต้องทำงานคั่นกลางระหว่าง IDE กับ `lldb-dap` หรือ `gdb -i=dap` โดยอ้างอิงไฟล์ข้างเคียง `.thaimap` ที่ต่อยอดจาก ECMA-426 v3 (DR-V30-B2-08)

| องค์ประกอบ / คำสั่ง DAP | โครงสร้างและการแปลงขาไป (IDE -> Debugger) | การแปลงขากลับ (Debugger -> IDE) และกรณีขอบ |
| :--- | :--- | :--- |
| **สคีมา `.thaimap`** | ต่อยอดฟิลด์ `version: 3`, `file`, `sources`, `names`, `mappings` ด้วย `debugId` (กันผิดรุ่น), `x_columnBasis` (`utf16`/`utf8-bytes`/`grapheme`), `x_normalizationForm` (`NFC`/`raw`) และ `x_symbolTable`/`x_manglingScopes` | แคชตารางแปลงพิกัดต่อบรรทัด (`lineMetricsCache`) เฉพาะบรรทัดที่ไม่ใช่ ASCII และตรวจรูป `U+0E33` เทียบ `U+0E4D`+`U+0E32` ณ จุดทางเข้าก่อนค้นหาชื่อ (DR-V30-B2-08) |
| **`initialize` / `setBreakpoints`** | แยกจัดการฐานเลข (`columnsStartAt1 = true` ใน DAP vs 0-based ใน ECMA-426) และแปลงพิกัดซอร์สไทยเป็นพิกัดเป้าหมาย | แปลงพิกัดยืนยันกลับเป็นซอร์สไทย หากพิกัดตกกลางอักขระหมวด `Mn` ให้ยึดขอบต้นคลัสเตอร์ (DR-V30-B2-08) |
| **`stackTrace` / `scopes` / `variables`** | ส่งต่อคำขอและผูก `variablesReference` เข้ากับขอบเขต `x_manglingScopes` ของตำแหน่งหยุดปัจจุบัน | แปลงชื่อ ASCII ที่ mangle กลับเป็นชื่อไทยใน `name` และ `evaluateName` (บน Wasmtime < v44.0.0 ตัวแปรอาจยังขึ้น "no location" จากข้อจำกัด DWARF) (DR-V30-B2-08) |
| **`evaluate` / `setVariable`** | แปลงตัวระบุไทยในนิพจน์เป็นชื่อ ASCII ตามขอบเขตปัจจุบัน (ยกเว้นในสตริงลิเทอรัล) | แปลงชื่อสัญลักษณ์ในผลลัพธ์และข้อผิดพลาดกลับเป็นไทย รองรับคำขอ `cancel` บน GDB DAP (DR-V30-B2-08) |

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด

### 3.1 เช็กลิสต์ตรวจรับอัตโนมัติ (Acceptance Criteria)

ผู้พัฒนาและตัวแทนอัตโนมัติต้องตรวจสอบเกณฑ์ทั้ง 6 รายการนี้ให้ผ่านครบถ้วนก่อนรวมโค้ดเข้าสู่สาขาหลัก

1.  **ตรวจความถูกต้องของ Stack Map และ Safepoint:** ทดสอบฟังก์ชันที่มีการย้ายวัตถุข้ามจุด `call` และตรวจสอบไบนารีโหมด Zero-GC เพื่อยืนยันว่าไม่มีการแทรกคำสั่งพัก/โหลดสล็อต `ss0` หรือสร้างตาราง `stack_map` ส่วนเกิน (DR-V30-B2-07)
2.  **ตรวจสมรรถนะ Fuel Metering ร่วมกับ Tail Call:** ทดสอบวงรอบ `return_call` ไม่รู้จบเพื่อยืนยันว่าตัวนับเชื้อเพลิงตัดการทำงานได้ทันก่อนระบบค้างแม้ความลึกสแต็กไม่เพิ่มขึ้น (DR-V30-B2-07)
3.  **ตรวจความสอดคล้องของ Salsa Persistence:** ยืนยันการตั้งค่า `Configuration::PERSIST` เพื่อไม่ให้เกิดการแพนิกขณะเรียก `serialize` และทดสอบการตรวจจับเวอร์ชันโครงสร้างข้อมูล (Schema Mismatch) ที่ชั้นแอปพลิเคชันก่อนถอดรหัส Snapshot (DR-V30-B4-04)
4.  **ตรวจ Bit-Exact Reproducibility บน Windows:** คอมไพล์สองรอบในต่างไดเรกทอรีด้วย `codegen-units = 1`, `SOURCE_DATE_EPOCH` และ `"/PDBALTPATH:%_PDB%"` แล้วใช้ `llvm-pdbutil -l` หรือเครื่องมือตรวจแฮชเพื่อยืนยันว่าไม่มีพาธเครื่องผู้สร้างหลงเหลือในไฟล์ PE (DR-V30-B4-04)
5.  **ตรวจตารางพิกัด `.thaimap` กับอักขระไทย:** ทดสอบสตริง `"ค่า"`, `"น้ำ"` (รูป `U+0E33` เทียบ `U+0E4D`+`U+0E32`) และอีโมจินอก BMP `"🔥"` เพื่อยืนยันค่าความต่าง UTF-8 เทียบ UTF-16 และการถอดรหัส VLQ ที่ไม่มีข้อผิดพลาดช่วง `2^30`, `names[0]` ตกหล่น หรือคอลัมน์ติดลบ (DR-V30-B2-08)
6.  **ตรวจการทำงานของ DAP Proxy บน Windows GNU:** ยืนยันว่า Proxy สลับใช้ `lldb-dap` หรือ `-i=mi3` ได้อัตโนมัติเมื่อไม่พบ `gdb -i=dap` ในสภาพแวดล้อม `w64devkit` (DR-V30-B2-08)

### 3.2 ข้อห้ามเด็ดขาด (Guardrails)

*   **ห้ามใช้สมการ `live_in`/`live_out` ที่พิมพ์สลับในบทความต้นฉบับ** และห้ามปล่อยให้ `rustc` ใช้คีย์เวิร์ด `become` (RFC 3407) ในโค้ดผลิตเนื่องจากยังเป็นฟีเจอร์ทดลองที่ไม่สมบูรณ์และมีปัญหา UB (#144820) (DR-V30-B2-07)
*   **ห้ามแท็กบิตบน `sp`, `x29`, เฟรมเรกคอร์ด หรือ `PC`** เมื่อเปิดใช้ AArch64 TBI บน Linux เพราะจะทำให้การคลายสแต็กและการทำโปรไฟล์เสียหาย (DR-V30-B2-07)
*   **ห้ามสรุปว่า `--locked` หรือ `/NOCOFFGRPINFO` / `/NOVCFEATURE` ให้ผลลัพธ์ Bit-Exact หรือแก้ปัญหา Defender False Positive** โดยปราศจากการตรวจสอบไบนารีจริง และห้ามเชื่อมโยงแฟล็ก Linker เป็นสาเหตุโดยตรงของผลบวกลวง Windows Defender เนื่องจากยังขาดหลักฐานเชิงปริมาณ (DR-V30-B4-04)
*   **ห้ามสันนิษฐานว่า `gdb -i=dap` มีให้ใช้งานบนทูลเชน Windows GNU ขนาดเล็ก** และห้ามพึ่งพาการรักษารูปยูนิโคด (Unicode Normalization) จากสเปก ECMA-426 โดยไม่ประกาศ `x_normalizationForm` ใน `.thaimap` เอง (DR-V30-B2-08)

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

รายการต่อไปนี้คือช่องว่างข้อมูลที่ยังไม่มีหลักฐานปฐมภูมิยืนยันในเอกสารทั้ง 3 ฉบับ จึงห้ามนำไปอ้างอิงเป็นข้อกำหนดตายตัวจนกว่าจะทดสอบเชิงประจักษ์เพิ่มเติม

*   **`[Information Gap]` การแยก Base/Derived Pointers และ Union Slot บน Cranelift:** บทความ Bytecode Alliance ยังไม่ระบุกฎแยก Base vs. Derived Pointers, รูปแบบเมทาดาทาอ็อบเจกต์ AOT, ตำแหน่ง Write Barrier (Inline CLIF vs C-ABI) หรือมาตรฐานสล็อตยูเนียนสำหรับ NaN-boxing/`i31ref` คู่กับ `stack_map` รวมถึง Issue #2281 (Stack Maps + Tail Calls) ยังเปิดค้างอยู่ (DR-V30-B2-07)
*   **`[UNVERIFIED — DROP]` เบนช์มาร์กควบคุมตัวแปร 4 มิติและภาษา Roc/Deegen:** ไม่มีชุดทดสอบที่วัดครบ Compile Time, Peak RAM, Steady-State และ Binary Size พร้อมกันระหว่าง Rust Register Bytecode VM, Copy-and-Patch และ Cranelift AOT และไม่พบหลักฐานเชิงประจักษ์สำหรับภาษา Roc หรือตัวเลขวัดผลของ Deegen รวมถึงสถานะระงับงาน CPython JIT (มิ.ย. 2026) เป็นเพียงแหล่งทุติยภูมิ (DR-V30-B2-07)
*   **`[Information Gap]` Salsa Schema Versioning, Lazy Loading และ RAM Overhead:** Salsa `persistence` ไม่มีเอกสารทางการเรื่อง Schema Versioning หรือการโหลดแบบขี้เกียจรายคิวรีเทียบเท่า `LazyTable` ของ `rustc` และไม่มีการทดสอบเปรียบเทียบต้นทุน RAM ระหว่าง Salsa, `comemo` และ `rustc` (DR-V30-B4-04)
*   **`[Information Gap]` พฤติกรรมจริงของ `/NOCOFFGRPINFO`, `/NOVCFEATURE` และ Defender FP:** ไม่พบเอกสาร Microsoft Learn สำหรับสองแฟล็กดังกล่าวและ `/Brepro`, ไม่ทราบแน่ชัดว่า `lld-link` บังคับใช้หรือละเว้น `/NOCOFFGRPINFO` กับ `/NOVCFEATURE` รวมถึงไม่มีสถิติอัตราผลบวกลวงเชิงปริมาณของ `lld-link`, `+crt-static` หรือ `llvm-strip` บน Windows Defender (DR-V30-B4-04)
*   **`[Information Gap]` นิยามคอลัมน์ DWARF v5/v6, `CV_Column_t` และ Wasmtime v44.0.0 บน x86_64:** ยังไม่พบข้อความบรรทัดฐานฉบับเต็มของ DWARF v5 (มาตรา 2.14, 6.2) / DWARF v6 และโครงสร้าง `CV_Column_t` ใน `cvinfo.h` ที่ระบุหน่วยนับคอลัมน์สำหรับอักขระหลายไบต์ รวมถึงยังขาดผลทดสอบเชิงประจักษ์ของ `WinDbg`, `lldb-dap` กับชื่อตัวแปรไทยบน PDB/DWARF และผลยืนยันการกู้คืนตัวแปรของ Wasmtime PR #12779 (v44.0.0) บน `x86_64` (DR-V30-B2-08)
