# โปรโตคอลการทดลอง Controlled Ablation Study บน `ThaiCode-Bench` (`v1.0.2`)

- **วัตถุประสงค์:** วัดผลเชิงประจักษ์ว่า (1) คู่มือบริบทขนาดกะทัดรัด `docs/ai/llms-compact.md` และ (2) ฟิลด์ **Additive JSON Diagnostics** ใน `thc check --json` รุ่น `v1.0.2` ช่วยเพิ่มความแม่นยำและความบริสุทธิ์ของโค้ด `.thc` บน `ThaiCode-Bench v0.8.0` (`60` โจทย์ / `459` เคส) ได้จริงเท่าใด
- **กติกาห้ามละเมิด (`Anti-Leakage & Hash Lock`):**
  1. ห้ามแก้ไขไฟล์ใดๆ ใน `benchmarks/thaicode-bench/tasks_visible/`, `tests_hidden/`, `reference_solutions/`, หรือ `manifest.sha256` (`189/189` แฮชต้องคงเดิม 100%)
  2. สคริปต์ `scripts/ablation_bench.py --export-prompts` อ่านได้เฉพาะ `tasks_visible/` และ `docs/ai/llms-compact.md` เท่านั้น (ห้ามแตะ `tests_hidden/` หรือ `reference_solutions/`)
  3. ห้ามเก็บ API Keys หรือโทเคนใดๆ ในโฟลเดอร์ซิงก์คลาวด์ — รันการเรียก LLM จากพื้นที่ภายนอก แล้วส่งเฉพาะไฟล์ผลลัพธ์ `submission.jsonl` กลับมาประเมินผ่าน `thc_bench.py --evaluate`

---

## 1. แขนการทดลอง 4 เงื่อนไข (4 Experimental Arms)

| แขน (`Arm`) | ชื่อเงื่อนไข | บริบทที่ให้โมเดล | ลูปซ่อม (`thc check --json`) | สิ่งที่วัดแยกได้ |
| :---: | :--- | :--- | :--- | :--- |
| **`Arm 0`** | `zero-shot-baseline` | โจทย์จาก `tasks_visible/` เท่านั้น | ไม่มี (`1` รอบ) | ฐานความรู้ดิบของโมเดลต่อ ThaiCode |
| **`Arm 1`** | `compact-passive` | โจทย์ + `docs/ai/llms-compact.md` | ไม่มี (`1` รอบ) | ผลสุทธิของ `llms-compact.md` (`Arm 1 - Arm 0`) |
| **`Arm 2`** | `compact-repair-v101` | โจทย์ + `llms-compact.md` | `MAX_ITERS=3` (เฉพาะฟิลด์พื้นฐาน `code`, `span`, `hint`) | ผลของ Check-Repair Loop พื้นฐาน (`Arm 2 - Arm 1`) |
| **`Arm 3`** | `compact-repair-v102-additive` | โจทย์ + `llms-compact.md` | `MAX_ITERS=3` (ฟิลด์ Additive เต็มชุด `summary`, `truncated`, `found`, `expected[]`, `applicability`, `replacement`, `secondary_span`, `doc_ref`) | ผลสุทธิของ Additive JSON Diagnostics (`Arm 3 - Arm 2`) |

---

## 2. การควบคุมตัวแปรและขนาดตัวอย่าง (`n=5` หรือ Pilot `12×5`)

- **ชุด Pilot เชิงชั้นภูมิ (`pilot12` — 12 โจทย์ × `n=5` = 60 รัน/แขน):** คัดเลือกแทร็กละ 2 โจทย์ (`A01, A08, B02, B09, C02, C09, D02, D08, E01, E09, F01, F08`) ครอบคลุมระดับความยาก `L1`–`L3` เพื่อทดสอบเร็วและจูนรอบแรกก่อนขยายเต็มชุด `60` โจทย์ (`full60`)
- **ตัวแปรควบคุม:** ตรึงชื่อโมเดล, `temperature` (`0.0` หรือ `0.2`), `top_p`, `max_tokens`, และ System Prompt Framing เดียวกันทั้ง 4 แขน; บันทึก `tokens_in` / `tokens_out` ทุก attempt ลงใน `submission.jsonl`

---

## 3. ตัวชี้วัดและการทดสอบทางสถิติ (Zero-Dependency)

1. **ตัวชี้วัดหลัก 4 แกน (จาก `scoring.py`):**
   - `Pass@1 (Hidden)` และ `SVR` / `CBER`
   - `LCPR_thc` (อัตราความบริสุทธิ์ภาษาไทยโค้ด) + อนุกรมวิธานความล้มเหลว 7 หมวด
   - `Repair@1..3` และ `Mean Turns-to-Converge`
   - `total_tokens_in`, `total_tokens_out`, `Mean Wall-Clock (ms)`
2. **การทดสอบนัยสำคัญแบบจับคู่ (Paired Non-Parametric):**
   - **McNemar's Exact Two-Sided Test** (`math.comb` ใน stdlib) เทียบอัตราผ่านรายโจทย์แบบจับคู่ (`b`: ผ่านในแขนใหม่แต่ตกในแขนฐาน, `c`: ตกในแขนใหม่แต่ผ่านในแขนฐาน)
   - **Paired Bootstrap 95% Confidence Interval** (`2,000` resamples, deterministic seed) สำหรับค่าต่างเฉลี่ย $\Delta \text{Pass@1}$ และ $\Delta \text{LCPR}_{\text{thc}}$

---

## 4. เกณฑ์ตัดสินใจปรับปรุง `docs/ai/llms-compact.md`

- ปรับแก้เนื้อหาผ่านแหล่งความจริงเดียว `src/thaicode/spec_metadata.py` + `python -B scripts/build_ai_context.py` เท่านั้น (ห้ามแก้ไฟล์ที่สร้างแล้วด้วยมือ และห้ามเกินเพดาน `10,240` ไบต์)
- ยอมรับการปรับจูนเมื่อ **ทั้ง 2 เงื่อนไขเป็นจริง:**
  1. เพิ่ม `Pass@1 (Hidden)` หรือ `LCPR_thc` อย่างมีทิศทางบวกชัดเจนบนชุดทดลองโดยไม่ลดคะแนนแทร็กอื่นอย่างมีนัยสำคัญ
  2. `python -B scripts/build_ai_context.py --check` ผ่านครบ `4 Gates` (`ok: true`)

---

## 5. คำสั่งใช้งานจริง (`scripts/ablation_bench.py`)

```powershell
# 1. ส่งออกชุดพรอมต์แบบปิดบัง tests_hidden (Pilot 12 โจทย์ หรือ Full 60 โจทย์)
$env:PYTHONDONTWRITEBYTECODE = "1"
python -B scripts/ablation_bench.py --export-prompts --arm 0 --subset pilot12 --out benchmarks/thaicode-bench/reports/ablation-v1.0.2/prompts_arm0.jsonl
python -B scripts/ablation_bench.py --export-prompts --arm 1 --subset pilot12 --out benchmarks/thaicode-bench/reports/ablation-v1.0.2/prompts_arm1.jsonl
python -B scripts/ablation_bench.py --export-prompts --arm 2 --subset pilot12 --out benchmarks/thaicode-bench/reports/ablation-v1.0.2/prompts_arm2.jsonl
python -B scripts/ablation_bench.py --export-prompts --arm 3 --subset pilot12 --out benchmarks/thaicode-bench/reports/ablation-v1.0.2/prompts_arm3.jsonl

# 2. หลังรัน LLM ภายนอกได้ไฟล์ scorecard.json หรือ submission.jsonl ของแต่ละแขน ให้วิเคราะห์เปรียบเทียบ:
python -B scripts/ablation_bench.py --analyze `
  --arm-input arm0=benchmarks/thaicode-bench/reports/ablation-v1.0.2/arm0 `
  --arm-input arm1=benchmarks/thaicode-bench/reports/ablation-v1.0.2/arm1 `
  --arm-input arm2=benchmarks/thaicode-bench/reports/ablation-v1.0.2/arm2 `
  --arm-input arm3=benchmarks/thaicode-bench/reports/ablation-v1.0.2/arm3 `
  --out-dir benchmarks/thaicode-bench/reports/ablation-v1.0.2/summary
```
