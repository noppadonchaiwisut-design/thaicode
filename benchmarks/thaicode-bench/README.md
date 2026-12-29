# ThaiCode-Bench (`v0.8.0`)

ชุดเกณฑ์วัดมาตรฐานเปิดเสรี (`Open Evaluation Benchmark`) และระบบประเมินอัตโนมัติ (`Evaluation Harness`) สำหรับภาษาโปรแกรมไทยโค้ด (**ThaiCode**) รุ่น `v0.9.0+` (`CLI Contract v1.0`, ตัวแปลภาษา 5 ด่าน, 21 คำสงวน, 16 ฟังก์ชันกลาง, ระบบโมดูล `นำเข้า`, และไลบรารีมาตรฐานงานไทย 4 โมดูล 25 ฟังก์ชัน)

> **Canary Notice (`Anti-Contamination`):**
> `THAICODE-BENCH-V0.8-DO-NOT-TRAIN-7f9a2c4e`
> ห้ามนำชุดโจทย์หรือชุดทดสอบในไดเรกทอรีนี้ไปใช้ฝึกสอน (`Pre-training / Fine-tuning`) โมเดลภาษา

---

## 1. โครงสร้างโฟลเดอร์

- `canary.txt` — รหัสเฝ้าระวังข้อมูลรั่วไหล (`Canary String`)
- `manifest.sha256` — ค่าแฮช SHA-256 คุมความสมบูรณ์ของ `tasks_visible/`, `tests_hidden/`, และ `reference_solutions/`
- `tasks_visible/` — ทะเบียนกลาง `index.json` และชุดโจทย์เปิดเผยพร้อมเคสทดสอบเปิดเผย (`visible_tests`)
- `tests_hidden/` — ชุดทดสอบลับ (`hidden_tests`) และคำเฉลยจำแนกความถูกกฎ/วินิจฉัย (ไม่เปิดเผยให้ผู้เข้าทดสอบเห็นระหว่างทำโจทย์)
- `reference_solutions/` — เฉลยอ้างอิงสำหรับตรวจ `--self-check` (ตัดออกเมื่อใช้ `--export-public-bundle`)
- `harness/` — ระบบประเมินอัตโนมัติด้วย Python 3.15 Standard Library ล้วน (`Zero-Dependency`, `Self-Contained`):
  - `foreign_syntax.py` — ตรวจจับไวยากรณ์แปลกปลอม (Python/JS และ Legacy v0.1) เพื่อคำนวณ `LCPR_thc`
  - `scoring.py` — คำนวณตัวชี้วัด 4 แกน (`Correctness`, `Language Fidelity`, `Repair & Diagnostics`, `Efficiency`) และจำแนกอนุกรมวิธานความล้มเหลว 7 หมวด
  - `thc_bench.py` — CLI หลักพร้อม Local Split Verification (Pre/Post SHA-256 Fail-Closed, Per-Case Isolation, `shell=False`, `timeout=5.0s`)
- `tests/` — ชุดยูนิตเทสต์ของระบบประเมิน (`unittest`)
- `reports/` — โฟลเดอร์เก็บผลประเมิน (`scorecard.json`, `per_task.csv`, `report.md`)

---

## 2. คำสั่ง CLI หลัก (`PYTHONDONTWRITEBYTECODE=1` คู่กับ `python -B` เพื่อไม่สร้าง `__pycache__`)

1. **ตรวจความสมบูรณ์ของไฟล์ทั้งหมดเทียบ `manifest.sha256`:**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE = "1"; python -B benchmarks\thaicode-bench\harness\thc_bench.py --check-hash-only
   ```
2. **รัน `--self-check` ตรวจเฉลยอ้างอิงทุกข้อเทียบทั้ง `visible` และ `hidden` (ต้องผ่าน 100%):**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE = "1"; python -B benchmarks\thaicode-bench\harness\thc_bench.py --self-check
   ```
3. **ประเมินไฟล์ส่งคำตอบ (`submission.jsonl` หรือโฟลเดอร์ `.thc`):**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE = "1"; python -B benchmarks\thaicode-bench\harness\thc_bench.py --evaluate path\to\submission.jsonl --out-dir benchmarks\thaicode-bench\reports\run-01
   ```
4. **จำลองหรือสร้าง `manifest.sha256` ภายใต้ `L2 HITL`:**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE = "1"; python -B benchmarks\thaicode-bench\harness\thc_bench.py --generate-manifest --dry-run
   $env:PYTHONDONTWRITEBYTECODE = "1"; python -B benchmarks\thaicode-bench\harness\thc_bench.py --generate-manifest --i-approved-l2-hitl
   ```
5. **ส่งออกชุดเผยแพร่สาธารณะ (ตัด `tests_hidden/` และ `reference_solutions/` ออกเป็นค่าเริ่มต้น):**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE = "1"; python -B benchmarks\thaicode-bench\harness\thc_bench.py --export-public-bundle --out path\to\public_dir --dry-run
   ```

---

## 3. รูปแบบไฟล์ส่งคำตอบ (`submission.jsonl`)

1 บรรทัดต่อ 1 โจทย์ รองรับทั้งรอบเดียว (`attempt_index: 0`) และหลายรอบ (`attempt_index: 0..3`):

```json
{
  "task_id": "A01",
  "model_or_agent_id": "baseline-model",
  "strategy_tag": "zero-shot",
  "attempts": [
    {
      "attempt_index": 0,
      "files": { "main.thc": "แสดง(\"สวัสดี\")\n" },
      "classification_answer": null,
      "diagnosis_answer": null,
      "tokens_in": 1200,
      "tokens_out": 180
    }
  ]
}
```

---

## 4. สัญญารหัสออก (`Exit Codes` — `CLI Contract v1.0`)

| รหัสออก | สถานะ | ความหมาย |
| :---: | :--- | :--- |
| `0` | `PASS` | ผ่านทั้งหมด |
| `64` | `USAGE_ERROR` | เรียกใช้ CLI ผิดพลาด (`THC-CLI-*`) |
| `65` | `CODE_OR_TEST_FAIL` | ข้อผิดพลาดโค้ด `.thc` ทุกระยะ (`LEX / PARSE / RESOLVE / RUNTIME / IMPORT / STDLIB`: `E101–E507`) หรือผลลัพธ์ไม่ตรงเคสทดสอบ |
| `66` | `NOINPUT` | ไฟล์หรืออินพุตผิดพลาด (`THC-IO-*`: ไม่พบไฟล์หลัก, อ่านไม่ได้, หรือ UTF-8 เสียหาย) |
| `70` | `INTERNAL_BUG` | บั๊กภายในตัวแปลภาษา (`THC-INT-*` / Unhandled Python Exception) — หยุดทันทีแบบ `Fail-Closed` |
| `71` | `OS_ERROR` | ข้อผิดพลาดระบบปฏิบัติการหรือสิทธิ์ (`THC-OS-*` / `THC-SEC-*`) |
| `101` | `INTERNAL_HALT` | ระบบประเมินหรือเอนจินขัดข้อง (`Panic / SHA-256 Mismatch / L2 HITL Required`) — หยุดทันทีแบบ `Fail-Closed` |
| `124` | `TIMEOUT` | หมดเวลาประมวลผล (`THC-CLI-TIMEOUT`, เกินกำหนด `--timeout`) |

---

## 5. ตัวชี้วัดมาตรฐาน 4 แกน (`4-Axis Evaluation Metrics`)

1. **ความถูกต้อง (`Correctness`):** `SVR`, `Pass@1 (Visible)`, `Pass@1 (Hidden)`, `CBER = Pass@1 (Hidden) / SVR`
2. **ความบริสุทธิ์ของภาษา (`Language Fidelity`):** `LCPR_thc` และอนุกรมวิธานความล้มเหลว 7 หมวดอัตโนมัติ
3. **การซ่อมและวินิจฉัย (`Repair & Diagnostics`):** `Repair@1`, `Repair@2`, `Repair@3`, `Mean Turns-to-Converge`, `Error-Code Match Rate`, `Exact Line/Col Match Rate`
4. **ทรัพยากรและเวลา (`Efficiency`):** `Mean Wall-Clock (ms)`, `Timeout Rate`, `total_tokens_in`, `total_tokens_out`
