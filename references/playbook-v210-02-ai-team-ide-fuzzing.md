# คู่มือปฏิบัติการ ThaiCode v2.1: AI Mastery, ทีมเอเจนต์ 07-Family, Bilingual Inlay Hints และ Continuous Fuzzing

## 1. สรุปกฎเหล็กและค่าพารามิเตอร์มาตรฐาน

| หมวดงาน | กฎเหล็กและค่าพารามิเตอร์มาตรฐาน | แหล่งที่มา |
| :--- | :--- | :--- |
| เอกสารบริบท AI | `llms-compact.md` ≤ 10,000 ไบต์ SI (10,240 ไบต์ KiB), ใช้ ASCII/อังกฤษลดภาษีโทเคนไทย (Thai Token Tax: 1.96× `o200k_base`, 4.35× `cl100k_base`, สูงสุด 8.14× DeepSeek) | `DR-V21-04-พัฒนาความแม่นยำ-AI-และชุดประเมิน.md` |
| วงจรซ่อมโค้ด | จุดหยุดแข็ง (Hard Cap) 2 รอบ (`R1–R2`, รวม ≤ 3 ครั้ง) ที่ `T = 0.1`/`0.0`; ขยาย 3–4 รอบเฉพาะโมเดล 7B–8B กลั่นแบบ Rationale+Code; ค่าใช้จ่ายซ่อมกินโทเคน/เวลาสูงสุด 27% | `DR-V21-04...`, `DR-V21-S1-02...` |
| ถอดรหัสมีไวยากรณ์ (GCD) | ใช้ Think-Then-Constrain (`TagDispatch`) ผ่าน XGrammar 2 (<40 µs/โทเคน) หรือ `llguidance` (~50 µs/โทเคน) ลดข้อผิดพลาดไวยากรณ์ 96.07% | `DR-V21-04...`, `DR-V21-S1-02...` |
| ThaiCode-Bench | ขยาย 60 → 200–300 โจทย์ (Tier 0–3), สิทธิ์ `0o444`, ปิดเครือข่ายออก (Egress Lockdown), Negative Control `0/60`, อัตราฆ่ามิวแทนต์ (Mutation Grounding Ratio) ≥ 70% | `DR-V21-04-พัฒนาความแม่นยำ-AI-และชุดประเมิน.md` |
| ทีมเอเจนต์ 07-Family | แยก 3 บทบาท (Writer → Runner → Auditor) ใต้ Deterministic Orchestrator, ส่งเอกสารย่อ (Distilled Artifact) 1,000–2,000 โทเคน, รองรับ MCP 2026-07-28 (Stateless + Opaque Handle UUIDv4) | `DR-V21-05-ทีมเอเจนต์-07-บน-LSP-DAP-MCP.md` |
| สะพานสองภาษา IDE | ไม่แก้ `.thc` ต้นฉบับ; คุม 94 สัญลักษณ์คงที่ (คำสงวน 21 + ฟังก์ชันกลาง 16 + มาตรฐาน 57) และรหัส `E101–E799` (699 ช่อง), SARIF 2.1.0 (≤ 10 MB, ≤ 20 runs, ≤ 25,000 results) | `DR-V21-06-สะพานสองภาษา-InlayHints-ใน-IDE.md` |
| Continuous Fuzzing | Scheduled GitHub Actions + `cargo-fuzz` (4 targets) + Git Orphan Branch (`fuzz-corpus`); ใช้ 1,580–1,715 นาที/เดือน (เหลือ 285 นาทีจาก 2,000 นาทีฟรี), `actions/cache` เฉพาะ `target/` (10 GB, ลบใน 7 วัน) | `DR-V21-07-ระบบ-Fuzzing-ต่อเนื่องบน-CI.md` |

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ

### (ก) Compiler-in-the-Loop Repair และ Constrained Decoding
* **สถาปัตยกรรม 3 ชั้น (Execution-Grounded 3-Layer Stack):**
  1. ฉีด `llms-compact.md` (≤ 10 KB) พร้อมคู่ตัวอย่างถูก–ผิด (Contrastive Examples) (`DR-V21-04...`)
  2. ปล่อยคิดอิสระ (CoT) แล้วสลับบังคับ EBNF/CFG เฉพาะบล็อกโค้ดด้วย `TagDispatch` (XGrammar 2) หรือ Lazy Patterns (`llama.cpp`) (`DR-V21-S1-02...`)
  3. ป้อนกลับเฉพาะ error ใหม่จาก `thc check --json` เพื่อแก้ชนิดข้อมูลและตรรกะ (`DR-V21-04...`, `DR-V21-S1-02...`)
* **การหยุดก่อนครบเพดาน (Early Stopping):** หยุดทันทีเมื่อ error เดิมซ้ำ 2 รอบติดกัน หรือจำนวนเทสต์ที่ผ่านลดลง (Regression Bug) แล้วคืนค่ารุ่นที่ผ่านมากที่สุด (`DR-V21-S1-02...`)

### (ข) การแยกสิทธิ์ Writer / Runner / Auditor บน LSP, DAP และ MCP
| บทบาท | สิทธิ์ที่อนุญาต (Allow-list) | สิทธิ์ที่บล็อกในโค้ด (Hard Deny) | บริบทและสัญญาผลลัพธ์ |
| :--- | :--- | :--- | :--- |
| **Orchestrator** | คุม stdio, Tool Pinning (SHA-256 `tools/list`), ตรวจ JSON Schema 2020-12 (`additionalProperties: false`), 4-Stage Spotlighting & Redaction | ห้ามส่งข้อมูลดิบก่อนคัดกรอง; ห้ามโหลด `.mcp.json` จาก PR ที่ยังไม่รับรอง | คุม Depth/Turn Cap, Fail-Closed, Append-only Audit Log |
| **Writer** | Hybrid `grep` + `thc lsp` (Diagnostics/Definition/References), อ่านช่วงบรรทัด, เขียน Patch ลง Worktree แยก | ห้ามรัน Shell/Code, ห้ามอ่าน Secret นอก Workspace, ห้าม DAP Mutation | รับโจทย์ที่คัดกรองแล้ว + แผนผังย่อ; ส่ง `writer_patch_manifest` |
| **Runner** | รันเทสต์และ `--engine=python` ใน OS/Container Sandbox ปิดเน็ต, เรียก `thc dap` Read-Only IR ผ่าน Opaque Handle | ห้ามแก้ Source, ห้าม Network Egress, ห้ามแก้ตัวแปรในดีบักเกอร์ | รับ `writer_patch_manifest` + Enum Command; ส่ง `runner_evidence_bundle` |
| **Auditor** | อ่านอย่างเดียว: Diff ล็อก Hash, `thc lsp` (ปิด `workspace/applyEdit`), `runner_evidence_bundle` | **Zero-Write / Zero-Exec:** ปิดเขียนไฟล์, รันคำสั่ง, DAP `evaluate`, ห้าม `Agent(fork)` | **Clean Context ใหม่ (non-fork)**; ออก `auditor_verdict_report` |

* **ขั้นตอน 6 ขั้น (`DR-V21-05...`):** Bootstrap & Pin Hash → Writer Hybrid Search (เลี่ยงภาษีโทเคน +6% ถึง +118% ของ LSP-only) → Pre-Execution Gate (`realpath` กัน Symlink Escape + Canonical Line Ending) → Runner Sandbox & Parity → Deterministic Anchored Redaction + Selective 4-Stage Spotlighting → Clean-Context Auditor Review

### (ค) สะพานสองภาษา Inlay Hints และ Canonical IR บน IDE
* **โหมดแสดงผล 3 ระดับ (`DR-V21-06...`):**
  * **โหมด 0 Native Thai (ค่าเริ่มต้น):** ปิด Inlay Hints โค้ด `.thc` สะอาด
  * **โหมด 1 Bilingual Assist:** เปิด Hover สองภาษา และสลับเปิด `textDocument/inlayHint` เฉพาะ 94 สัญลักษณ์คงที่ (ไม่แทรกบนชื่อตัวแปรผู้ใช้)
  * **โหมด 2 Virtual English View:** หน้าต่างอ่านอย่างเดียว (`thc-en://...`) หรือส่งออก `thc ast --format=canonical-json` แยก `is_user_ident: boolean`
* **Boundary Invariant พิกัดไทย:** UTF-8 byte offset → ตรวจขอบเขต Extended Grapheme Cluster ตาม UAX #29 (รวม `U+0E33` SARA AM) → แปลงเป็น UTF-16 ตอนส่งออกแบบ LSP พร้อมสลับผลแบบรุ่นเดียว (`inlayHint.refreshSupport`) และคืน `ContentModified` เมื่อคำขอล้าสมัย

### (ง) ระบบ Fuzzing ต่อเนื่องและคลังเมล็ดบน CI
| Workflow | Trigger / Timeout | ขั้นตอนหลัก | Corpus / งบประมาณ |
| :--- | :--- | :--- | :--- |
| **PR Gate** (`pr_fuzz_smoke.yml`) | `pull_request`, 2-core, `15m` | Conformance 3 เอนจิน + Smoke fuzz 4 targets (30–60 วิ/target) | Restore `target/`; shallow clone `fuzz-corpus` (~10 นาที/PR, ~200 นาที/เดือน) |
| **รายวัน** (`fuzz_daily.yml`) | `0 18 * * *` UTC, `35m` | บิลด์ ASan (3m) → Fuzz 4×5m → `cmin` (3m) → `diff_parity_v2.py --delta-dir` 3 เอนจิน (2m) | Push เมล็ดใหม่เข้า `fuzz-corpus`; Deduplicate Crash (~28 นาที/วัน, 840 นาที/เดือน) |
| **รายสัปดาห์ A** (`fuzz_weekly.yml`) | เสาร์ `19:00` UTC, `120m` | Deep fuzz 4×18m + Dictionary (Unicode/Decimal/Fuel) → `cmin` + `coverage` → `fuzz_thaicode.py` + `--full` | Squash `fuzz-corpus` + Coverage HTML บน `gh-pages` (~100 นาที/สัปดาห์, 400 นาที/เดือน) |
| **รายสัปดาห์ B** (`fuzz_weekly.yml`) | ขนาน Job A, `60m` | `cargo +nightly miri test` (Tree Borrows/Strict Provenance, 20m) + Linux MSan `-Z build-std` (15m) | อัปโหลดเฉพาะ Log/Backtrace เมื่อพบ UB (~35 นาที/สัปดาห์, 140 นาที/เดือน) |

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด

* **เช็กลิสต์ตรวจรับ (Acceptance Checklist):**
  * [ ] ตรวจ `manifest.sha256` ก่อน/หลังรัน ThaiCode-Bench, Negative Control ผ่าน `0/60`, รายงาน Wilson 95% CI และ Exact McNemar p-value (Holm–Bonferroni) (`DR-V21-04...`)
  * [ ] ผ่านเกณฑ์ `AC-01` ถึง `AC-10`: MCP 2 เวอร์ชัน (`-32022`/`-32602`), LSP Offset Parity `0 mismatch`, DAP Read-Only, No `applyEdit`, 0 Path/Symlink Escape, Tool Pinning, 0% Canary Leakage (`DR-V21-05...`)
  * [ ] ผ่าน Fuzz ขอบเขต `U+0E33`/สระซ้อน/อีโมจินอก BMP, Golden Snapshot 94 สัญลักษณ์ + `E101–E799`, มี `--format json` และ `--ascii-diagnostics` (`DR-V21-06...`)
  * [ ] ทำ Crash-to-Conformance (`cargo fuzz tmin` → `cargo fuzz fmt` → `tests/conformance/`), เตรียม `.clusterfuzzlite/Dockerfile` + `build.sh` และทดสอบ `wasm32-wasip1` คู่ `wasm32-unknown-unknown` (`DR-V21-07...`)
* **ข้อห้ามเด็ดขาด (Guardrails):**
  * **ห้าม** ให้ Writer รัน Shell, Runner แก้ Source, Auditor เขียนไฟล์/รับ `Agent(fork)` และ **ห้าม** รัน `.mcp.json` จาก PR ที่ยังไม่รับรอง (`DR-V21-05...`)
  * **ห้าม** แทรก Inlay Hint กลาง Extended Grapheme Cluster หรือสั่งรันโค้ดผู้ใช้อัตโนมัติใน `thc lsp` และกันเซิร์ฟเวอร์ Crash ≥ 5 ครั้งใน 180 วินาที (`DR-V21-06...`)
  * **ห้าม** เก็บ Corpus ระยะยาวใน `actions/cache`, **ห้าม** เปิด `cflite_build.yml` บน Private Repo โควต้าฟรี และ **ห้าม** เก็บเพียง Raw RNG Bytes แทน Conformance Test (`DR-V21-07...`)

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

* **AI Eval & Repair (`DR-V21-04...`, `DR-V21-S1-02...`):** `[Information Gap]` ตารางช่องว่างหัวข้อ 3.4 ของ `DR-V21-04`, โครงสร้าง 5 องค์ประกอบของ Error Feedback และช่องว่าง 4 ประการของ `DR-V21-S1-02` ไม่ปรากฏรายละเอียดครบในบริบทที่ดึงได้ และยังไม่มีเส้นโค้ง Pareto เฉพาะ ThaiCode ยืนยันรอบซ่อมที่ 3–4 บน LRPL
* **ทีมเอเจนต์ 07-Family (`DR-V21-05...`):** `[Information Gap]` ไม่มีเอกสารสาธารณะของ `thc.exe v2.0.0`, `thc lsp`, `thc dap`, `thc mcp`, `--engine=python`, นิยามทางการ "4-Stage Spotlighting" (Microsoft มี 3 รูปแบบ), สเปก DAP 1.71.0 และ MCP 2026-07-28 ฉบับเต็ม (สถานะเมธอด Deprecated ขัดแย้งระหว่าง `mcptest.io` กับบล็อก RC), ตาราง SWElsp/debug-gym และผล Benchmark บนโค้ดไทย
* **สะพานสองภาษา IDE (`DR-V21-06...`):** `[Information Gap]` ไม่พบรายการคำสงวน 21 คำ, API 73 ฟังก์ชัน, ตาราง `E101–E799` จริงของ v2.0.0, รายละเอียด `InlayHint.paddingLeft/Right`, `Diagnostic.codeDescription/data`, `TextDocumentContentProvider`, สมรรถนะ `DecorationRenderOptions` และงานวิจัย Program Comprehension บนโค้ดไทยเทียบ Virtual Buffer
* **Continuous Fuzzing (`DR-V21-07...`):** `[Information Gap]` ไม่มีโครงสร้างภายใน `rust/fuzz/`, `diff_parity_v2.py`, `fuzz_thaicode.py`, เกณฑ์ตัวเลข OSS-Fuzz, รายละเอียด Deduplication/Retention ของ ClusterFuzzLite, Benchmark `libafl_libfuzzer` vs `libFuzzer`, สถานะ Atheris บน Python 3.12+/LTS, Sanitizer บน `wasm32`, Slowdown ของ Miri และงานวิจัย peer-reviewed เรื่อง Differential Fuzzing สำหรับ Thai Unicode/Decimal/Fuel
