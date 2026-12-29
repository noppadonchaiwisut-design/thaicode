---
title: เริ่มต้นเขียนไทยโค้ดใน 5 นาที
description: ติดตั้ง thc บน Windows ตรวจสภาพแวดล้อมด้วย thc doctor และรันโปรแกรม .thc แรกของคุณ
---

## 1. ตรวจสอบเครื่องด้วย `thc doctor`

หลังติดตั้ง `thc-setup-win-x64.exe` (แบบ Per-User ไม่ต้องใช้สิทธิ์ Admin) เปิด **Windows Terminal** หรือ **PowerShell** แล้วตรวจความพร้อมภาษาไทยทันที:

```powershell
thc version
thc doctor
```

ตรวจดูส่วน **Visual Self-Test** ให้ตัวชี้ `^^` ตรงใต้คำว่า `น้ำ` เพื่อยืนยันว่าเทอร์มินัลแสดงผลสระและวรรณยุกต์ไทยถูกต้อง

## 2. โปรแกรม `.thc` แรกของคุณ

สร้างไฟล์ชื่อ `ทักทาย.thc` (เข้ารหัส UTF-8) แล้วพิมพ์โค้ดนี้:

```thaicode
// หมายเหตุในภาษาไทยโค้ดใช้เครื่องหมาย // เสมอ
ให้ ชื่อ = "ไทยโค้ด"
ให้ รุ่น = "1.0.0"

นิยาม ทักทาย(ผู้รับ)
    คืนค่า "สวัสดี " + ผู้รับ + "!"
จบ

แสดง(ทักทาย(ชื่อ), "รุ่น", รุ่น)
```

รันด้วยคำสั่ง:

```powershell
thc check ทักทาย.thc
thc run ทักทาย.thc
```

หรือทดลองรันบนเบราว์เซอร์ทันทีไม่ต้องลงโปรแกรมผ่าน [เปิดตัวอย่างนี้ใน Web Playground](/playground/#code=4LmB4Liq4LiU4LiHKCLguKrguKfguLHguKrguJTguLUg4LmE4LiX4Lii4LmC4LiE4LmJ4LiUIHYxLjAuMCIpCg)
