# ThaiCode Language-Agnostic Conformance Suite (`v1.0.0`)

ชุดทดสอบความสอดคล้องแบบ **อิสระจากภาษาโฮสต์ (`Language-Agnostic Oracle`)** ตามสเปก `docs/specs/02-thaicode-language-spec-v1.0.md` และ `docs/specs/02-thaicode-cli-contract-spec-v1.0.md` ใช้ตรวจรับรองทั้งตัวแปลภาษา `Python 3.15 / 3.14`, ไบนารี `thc.exe`, และเอนจิน **`Rust Native / WASM`** ในรุ่น `v2.0.0+`

## โครงสร้าง
- `manifest.json` — ทะเบียนเคสทดสอบครบทั้ง 2 หมวด (`normative-core` และ `normative-module`) พร้อมค่าแฮช `SHA-256` รายไฟล์, `exit_code` ตาม `CLI Contract v1.0` (`0` / `65`), `expected_stdout`, และ `(expected_stage, expected_code)`
- `cases/normative-core/` — เคสทดสอบแกนภาษา (21 คำสงวน, 16 ฟังก์ชันกลาง, WTT 2.0/NFC, `ForStmt` per-iteration closure, Floored `%`, `-0.0`, `ThaiDict`, Cycle equality, และรหัสข้อผิดพลาด `E101–E306` + เพดานทรัพยากร)
- `cases/normative-module/` — เคสทดสอบระบบโมดูล (`นำเข้า`, `จาก`, `เป็น`, Diamond dependency, Isolation) + ไลบรารีมาตรฐานงานไทย 4 โมดูล (รวม Proleptic BE `2483/2484`, Decimal `HALF_UP`/`HALF_EVEN`) + รหัสข้อผิดพลาด `E401–E407` และ `E501–E507`

## วิธีรันตรวจ (Zero-Dependency)

```powershell
# ตรวจแฮชและรันเทียบเอนจิน Python อ้างอิง
$env:PYTHONDONTWRITEBYTECODE = "1"; $env:PYTHONPATH = "src"
python -B scripts/run_conformance.py --check-hash --target-python

# รันเทียบไบนารีภายนอก (เช่น thc.exe หรือ thaicode-rs ในอนาคต)
python -B scripts/run_conformance.py --check-hash --thc-cmd "thc.exe"

# ตรวจเฉพาะแฮช SHA-256
python -B scripts/run_conformance.py --check-hash-only
```
