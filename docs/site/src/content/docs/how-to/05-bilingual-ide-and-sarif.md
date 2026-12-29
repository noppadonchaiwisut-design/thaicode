---
title: สะพานสองภาษาใน IDE และรายงาน SARIF 2.1.0
description: การใช้งานโหมด Bilingual Assist, หน้าต่าง Virtual English View (thc-en://) และเอาต์พุต SARIF 2.1.0 สำหรับ CI
---

โหมดสะพานสองภาษาใน `v2.1.0` ออกแบบให้ **ไม่แตะต้องไฟล์ `.thc` ต้นฉบับ** และรองรับการแสดงผล 3 ระดับในส่วนขยาย IDE (`thaicode.bilingual.mode`):

1. **`native` (ค่าเริ่มต้น):** ปิด Inlay Hints โค้ดไทยสะอาดตา
2. **`assist`:** แสดง Inlay Hints เฉพาะ 94 สัญลักษณ์คงที่ของภาษา (คำสงวน 21 + ฟังก์ชันกลาง 16 + API มาตรฐาน 57) โดยไม่ทับชื่อตัวแปรผู้ใช้ และรักษากฎขอบเขต UAX #29 (ไม่ตัดกลางสระอำ `U+0E33` หรือสระซ้อน)
3. **`virtual`:** เปิดหน้าต่างอ่านอย่างเดียว `thc-en://...` ผ่านคำสั่ง **ไทยโค้ด: เปิดมุมมองภาษาอังกฤษแบบอ่านอย่างเดียว**

## ส่งออก Canonical AST และรายงาน SARIF 2.1.0 สำหรับ CI

```powershell
# ส่งออก Canonical AST JSON แยกแฟล็ก is_user_ident
thc ast --format=canonical-json app.thc

# ตรวจโค้ดพร้อมส่งออก SARIF 2.1.0 หรือข้อความวินิจฉัยแบบ ASCII ล้วน
thc check --format=sarif app.thc
thc check --ascii-diagnostics app.thc
```

```thaicode
ให้ ราคาสุทธิ = 100 + 7
ถ้า ราคาสุทธิ > 100
    แสดง(ราคาสุทธิ)
จบ
```
