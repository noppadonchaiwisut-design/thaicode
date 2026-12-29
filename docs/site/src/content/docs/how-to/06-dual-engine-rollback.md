---
title: สลับเอนจิน Rust และ Python LTS (Dual-Engine Rollback)
description: วิธีสลับกลับไปใช้เอนจินอ้างอิง Python v1.2 LTS ด้วยแฟล็กเดียวเมื่อต้องตรวจเทียบ Parity หรือแก้ไขปัญหาหน้างาน
---

ไทยโค้ดคงสถาปัตยกรรม **Dual-Engine** เพื่อให้ผู้ใช้สามารถสลับจากเอนจินเนทีฟ Rust (`thc.exe`) กลับไปใช้เอนจินอ้างอิง Python LTS (`src/thaicode`) ได้ทันทีด้วยคำสั่งเดียวโดยไม่ต้องแก้โค้ด `.thc`:

```powershell
# รันด้วยเอนจินเนทีฟ Rust (ค่าเริ่มต้น)
thc run app.thc

# สลับไปใช้เอนจิน Python LTS ทันทีผ่านแฟล็ก CLI หรือตัวแปรสภาพแวดล้อม
thc --engine=python run app.thc
$env:THAICODE_ENGINE = "python"; thc run app.thc
```

## ตัวอย่างโค้ดที่รับประกัน Parity 100% ข้ามทั้ง 3 เอนจิน (Rust, WASM, Python)

```thaicode
นำเข้า "มาตรฐาน/วันที่" เป็น ว
ให้ วันที่ = ว.สร้างวันที่_พศ(2569, 12, 29)
แสดง(วันที่["iso"])
```
