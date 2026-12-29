---
title: ใช้งานร่วมกับ AI Agents และโหมด --json
description: เชื่อมต่อ ThaiCode เข้ากับ AI Coding Agents ผ่าน llms.txt, llms-compact.md และลูป thc check --json
---

## 1. ชุดไฟล์บริบท AI แบบ Zero-Drift

ThaiCode v1.0.0 มีไฟล์บริบทที่สกัดตรงจากซอร์สโค้ดจริงอัตโนมัติ (ไม่มีวันล้าสมัย):
- **`llms.txt`** (`< 4 KB`): สารบัญนำทางมาตรฐาน `llmstxt.org v2.1`
- **`docs/ai/llms-compact.md`** (`< 10 KB`): บริบทแบบ Always-Load ที่จัดวางแบบ Edge-Pinning (กรอบคำอธิบายภาษาอังกฤษสั้น + โทเคนคำสงวนไทยจริง)
- **`docs/ai/errors.md`**: ตารางรหัสข้อผิดพลาด `E101–E507` สำหรับอ้างอิงซ่อมโค้ด

## 2. ลูปสร้างและตรวจสอบอัตโนมัติ (`Generate -> Check -> Repair`)

```powershell
# ขั้นที่ 1: ตรวจไวยากรณ์และขอบเขต (ไม่รันโค้ด)
thc check --json -- script.thc

# ขั้นที่ 2: รันพร้อมตัด stdin และจำกัดเวลา
thc run --json --no-input --timeout 5 -- script.thc
```

### กติกาการตัดสินใจจาก Exit Code (`CLI Contract v1.0`)
- **`0`**: ผ่าน 100%
- **`65`**: โค้ด `.thc` ผิดพลาด (`E101–E507`) → อ่าน `diagnostics[0]` แล้วซ่อมโค้ด `.thc` (ไม่เกิน 3 รอบ)
- **`70` หรือ `101`**: ข้อผิดพลาดภายในเอนจิน → **หยุดทันที** ห้ามวนซ่อมโค้ด `.thc`
- **`124`**: หมดเวลา `--timeout` → ตรวจสอบลูปไม่รู้จบ
