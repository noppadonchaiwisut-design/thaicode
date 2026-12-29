# ThaiCode v1.1.0: รหัสข้อผิดพลาด E508–E599, ดัชนีบริบท AI และเกณฑ์ประเมินลูปซ่อม

คู่มือปฏิบัติการ (Tier 2 Playbook) จาก `DR-V110-06`, `DR-V110-04`, `DR-AI-01`, `DR-V102-01`
ภายใต้ Zero-Dependency (Python 3.14/3.15, Pyodide 314.0.8, `thaicode-rs v2.0.0`),
คำสงวน NFC 21 คำ และ CLI Contract v1.0 (`0, 64, 65, 66, 70, 71, 101, 124`)

## 1. อนุกรมวิธานรหัสข้อผิดพลาด E508–E599 และสัญญาการซ่อม

ช่วง E508–E599 (92 ช่อง) ใช้สถาปัตยกรรมสองชั้น (Two-Tier Hybrid Taxonomy) เปิด 46 รหัส สำรอง 46 ช่อง (50%) คู่ `reason_key`, `upstream` และ `cause` <= 4 ชั้น (`DR-V110-06`)

| ช่วงรหัส | หมวด | สาเหตุหลัก (v1.1.0) | Fixability | CLI Exit Code | ที่มา |
| :--- | :--- | :--- | :--- | :--- | :--- |
| E508–E509 | กันชน | กันชน E50x เดิม | Reserved | ตาม CLI v1.0 | `DR-V110-06` |
| E510–E529 | ไบต์ | E510–E516 (สำรอง 13): UTF-8, codec, bounds, limit | `maybe_incorrect` / `has_placeholders` / `none` | `DATA_ERROR` (65) | `DR-V110-06` |
| E530–E549 | ทรัพยากร | E530–E541 (สำรอง 8): ไฟล์/สิทธิ์/ล็อก/ปิด/timeout/EMFILE | `none` (`retry`: E536, E538, E541) | `NO_INPUT` (66), `CANT_CREATE` (73), `IO_ERROR` (74), `TEMP_FAIL` (75) | `DR-V110-06` |
| E550–E569 | ฐานข้อมูล | E550–E562 (สำรอง 7): 26 หลัก + 70 ขยาย SQLite | `none` (`retry`: E551, E554, E560) | `DATA_ERROR`, `TEMP_FAIL` (75), `NO_INPUT` (66), `IO_ERROR` (74) | `DR-V110-06` |
| E570–E589 | เว็บ | E570–E581 (สำรอง 8): URL, DNS, TLS, framing, 4xx/5xx | `maybe_incorrect` (E570, E581) / `none` (`retry`: 408/429/502–504) | `DATA_ERROR`, `UNAVAILABLE` (69), `TEMP_FAIL` (75), `PROTOCOL_ERROR` (76) | `DR-V110-06` |
| E590–E599 | ข้ามโดเมน | E590 Pyodide `EOPNOTSUPP`, E591 unmapped | `none` (`retryable: false`) | `UNAVAILABLE` (69), `INTERNAL_SOFTWARE` (70) | `DR-V110-06` |

กฎบังคับ (`DR-V110-06`, `DR-V102-01`):
- **SemVer**: ห้ามใช้รหัสเดิมซ้ำ, Non-Exhaustive Enum, เพิ่ม `reason_key` ก่อนเปิด E5xx ใหม่, ห้ามเปิด E600+ จนกว่าจะมีโดเมนใหม่หรือ RFC
- **Auto-Apply**: E5xx ใช้ `fixability: "none"` (E570 ใช้ `maybe_incorrect`); Auto-apply เฉพาะ `MachineApplicable` + `auto_apply_safe` + `may_change_runtime_behavior == false` + `preserves_comments` + `span != null` + `expected_old_text` ตรงเป๊ะ
- **คงสาเหตุ**: ดัก `RemoteDisconnected` ก่อน `OSError` (E575), แยก `ENOSPC` (E535) จาก `EMFILE/ENFILE` (E541, `retry: true`), ห้ามคืน `SQLITE_IGNORE`

## 2. สคีมาและกฎคัดเลือกบริบท `context_index.json` (>= 6 โมดูล)

ภาษาไทยกิน UTF-8 3.38×–4.08× ของอังกฤษ (Token Fertility 13.77 vs 1.24 บน LLaMA) โหลดทั้งหมดเกิน 10,000 B (13.8–53.4 KB) จึงใช้ `context_index.json` (`DR-V110-04`)

| องค์ประกอบ | `cache_pinned` | `compact_swap` | กฎสคีมา `context_index.json` (`DR-V110-04`) |
| :--- | :--- | :--- | :--- |
| Static / Dynamic | 6,600 B / 2,800 B | 4,800 B / 4,600 B | `compact_swap` ตัด Footer (1,600 B) + ย่อ Header (200 B) |
| Headroom / Cap | 600 B / 10,000 B | 600 B / 10,000 B | `unit: "utf8_bytes"`, `soft_cap_bytes <= 9,600` (แนะนำ 9,400 B) |
| ID & Cards | Dual-ID + Tiered | Dual-ID + Tiered | `id` (`a-z0-9-`) + `symbol_th_nfc`; ตัด `prose`/M |

กฎคัดเลือกเชิงกำหนดผลได้ (Deterministic Pipeline) ไม่ใช้ Vector RAG (`DR-V110-04`):
- **`normalize_match_key`**: เก็บ NFC; ค้นคืนล้าง `U+200B..200D, U+FEFF` -> NFKC + แตก `U+0E33` (`U+0E4D+U+0E32`) -> `thai_reorder_vowel_tone` -> ยุบ `เเ` เป็น `แ` -> `casefold()`
- **คะแนน 5 ระดับ**: `exact_keys` (10) > `error_codes` (8) > `option_keys` (6) > `intent_tags` (4) > `synonyms` (3) (ASCII >= 2, ไทย >= 3); 0 คะแนนไล่ `fuzzy_edit_distance` (1) -> `module_prefix` -> `catalog_plus_core_primitives`
- **กราฟ `G[y]`**: ดึง `requires` ด้วย BFS (`core-resource.with`, `core-bytes.core`); เกิน `soft_cap` ตัด `recommends` -> `neg_contrast` -> `ex_pos`; **ห้ามตัด `sig` ของ `requires`**; เกิน 10,000 B โยน `BUDGET_OVERFLOW`

## 3. ระเบียบวิธี Ablation Study (60 โจทย์) และเกณฑ์ประเมินลูปซ่อม

Naive `N=300` McNemar ดัน FPR เป็น 12.6%–24.0% (`ICC_D = 0.13–0.41`) จึงใช้ **Two-Stage Gate** ระดับโจทย์ (`DR-V102-01`)

| แขน | บริบท | ลูปซ่อม / โปรไฟล์ | `T_max` | สมมติฐานแยกผล (`DR-V102-01`, `DR-AI-01`) |
| :--- | :--- | :--- | :--- | :--- |
| **C0** | ปิด | ปิด (`Pass@k_iso`) | 1 | ฐาน LLM (G0) |
| **C1** | เปิด | ปิด (`Pass@k_iso`) | 1 | `H1: C1 - C0` บริบทนิ่ง (G1) |
| **C2** | เปิด | เปิด (v1.0 ขั้นต่ำ) | 3 | `H2: C2 - C1` ลูป `thc check --json -` (G2) |
| **C3** | เปิด | เปิด (Additive v1.0.2) | 3 | `H3: C3 - C2` `expected[]<=5`, `secondary_spans<=4`, `suggestions<=3` |
| **C4** | เปิด | เปิด + Auto-Apply | 3 | `H4: C4 - C3` auto-fix 0 โทเคน (G3) |

เกณฑ์สถิติ, ลูปซ่อม FSM และ Stop Conditions (`DR-V102-01`, `DR-AI-01`):
- **Two-Stage Gate (`DR-V102-01`)**: Pilot 12×5 (300 runs, MDE 33.4–41.7 pp) ตรวจสัญญาและตั้ง `B_max` (P95 C3) **ห้ามตัดสิน Ship/Kill**; Full 60×5 (1,500 runs, MDE 14.2–16.8 pp) ใช้ **Task-Mean Paired Diff (`mean D_t`, 5 seeds, `temp > 0`)** + Paired t (`df=59`), Sign-flip, Studentized bootstrap-t, Obuchowski, Exact McNemar คุม Holm–Bonferroni `m=4` (`0.0125, 0.0167, 0.0250, 0.0500`)
- **ลูปซ่อม FSM (`DR-AI-01`)**: `max_iterations = 3` (Repair@3 = <= 4 calls), `S4_AUTO_FIX_PREPASS` (0 โทเคน, <= 1/hash), P0 (UTF-8/WTT 2.0) > P1 (Syntax) > P2 (Symbol) > P3 (Type) (<= 3 คลัสเตอร์, ละ P4), Full-file (< ~300 โทเคน) vs Content-Addressed Patch (>= ~300 โทเคน, `anchor_match_count == 1`)
- **Metrics & Stop (`DR-AI-01`)**: Unbiased `Pass@k`, `Compile-Repair@k` vs `Functional-Repair@k`, `Tok-per-Solve`, `Convergence Rate`, `Regression Rate` / `MST`, Pareto Frontier; หยุดเมื่อ `error == 0` + WTT 2.0, `t >= 3`, เต็มงบ, Dual-Hash ซ้ำ (`source_ast`, `strict_error`, `structural_error`), `no_progress_streak >= 2`, Error เพิ่ม >= 2 (Rollback-to-Best)

## 4. เช็กลิสต์ Acceptance Criteria และข้อห้ามเด็ดขาด

เกณฑ์ตรวจรับอัตโนมัติก่อนปล่อย v1.1.0/v2.0.0 (`DR-V110-06`, `DR-V110-04`, `DR-AI-01`, `DR-V102-01`):
- **[AC-01] E508–E599**: เปิด 46 รหัส, กัน E508–E509, ไม่ชน E101–E507, ผ่าน 4 กฎข้ามฟิลด์, Python/Rust คืน `code`, `reason_key`, `upstream.primary_code` ตรงกัน
- **[AC-02] Thai Unicode**: ทดสอบ "ก่ำ" และ `พิมพ์("😀น้ำที่"); ข = 1` (18 cp / 19 UTF-16 / 43 UTF-8 B), แยก E510 vs E511, พัง NFC/WTT 2.0 = 0
- **[AC-03] Context Budget**: CI ตรวจ `utf8_bytes <= 10000`, `sha256_8`, NFC parity, `G[y]` คง `sig` ของ `requires`
- **[AC-04] Eval Gates**: `manifest.sha256` (189 ไฟล์) คงเดิม, `apply_failed`/`cycle == 0%`, G3 ไม่แพ้ Pareto ต่อ G1/G2, `Semantic Regression` <= 3.3% (`n=60`, Wilson CI) หรือขอบบน <= 5% (`n>=120`), `token_exhausted <= 10%`
- **ข้อห้ามเด็ดขาด**: ห้ามทำลาย CLI Contract v1.0 (`additionalProperties: true`), ห้ามเพิ่มคำสงวนเกิน 21 คำ, ห้ามใช้ไลบรารีภายนอกใน Python, ห้ามใช้ Naive `N=300`/`temp=0.0` อนุมานผล, ห้ามใช้ `line-numbered unified diff` ดิบหรือ fuzzy anchor

## 5. ข้อขัดแย้งและช่องว่างข้อมูล

สรุปข้อขัดแย้งเชิงสัญญาและช่องว่างหลักฐานปฐมภูมิจากทั้ง 4 เอกสาร:
- **หน่วย Span (`DR-V102-01` vs `DR-V110-06`, `DR-AI-01`)**: `DR-V102-01` ใช้ `"utf16CodeUnits"` บน IDE bridge ส่วน `DR-V110-06`/`DR-AI-01` ใช้ UTF-8 `byte_start`/`byte_end` + `col_display` (`wtt2-mn0-0e33w1`) แล้วแปลง UTF-16 เฉพาะ LSP 3.17
- **`secondary_span` vs `secondary_spans[]` (`DR-V102-01`, `DR-V110-06`)**: เปลี่ยนเป็นอาร์เรย์ (<= 4) โดย `secondary_spans[0]` เทียบเท่าค่าเดิม
- **`[Information Gap]` สเปก v1.0.1 & CLI v1.0**: ขาด E101–E507 (35 รหัส), ชื่อ key เดิมใน `thc check --json -`, ฐาน 0/1 ของ UTF-16 และเลข exit code จริงใน CLI v1.0
- **`[Information Gap]` รันไทม์ & ส่วนขยาย**: ไม่ยืนยันรหัสคืน `SQLITE_LIMIT_CTES` (3.55.0), ขาดตาราง errno Pyodide 314.0.8, ไม่พบ `expected[]<=5`/`suppressed_codes[]` ใน Biome/Ruff
- **`[Information Gap]` เบนช์มาร์กไทย**: ขาด ablation `ex_pos+neg_contrast` บนคีย์ไทย, token inflation จริงของ 21 คำสงวน, และ `Repair@k` บน DSL ไทย (~300 โทเคนและ 19.2%–69.2% มาจากภาษาอื่น ต้องสอบเทียบใน Pilot 12×5)
