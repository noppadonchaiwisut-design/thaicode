---
title: จัดการแพ็กเกจด้วย thc pkg และ thaicode.lock v1.0
description: แนวทางการดึงแพ็กเกจแบบเบา Fail-Closed 10 ขั้นตอน ไร้สคริปต์หลังติดตั้ง และตรวจทวนออฟไลน์
---

ไทยโค้ดรุ่น `v2.1.0` เพิ่มระบบจัดการแพ็กเกจแบบเบา **`thc pkg`** และไฟล์ล็อก **`thaicode.lock` v1.0** ที่ยึดหลัก Fail-Closed 10 ขั้นตอน (`build-policy = "none"`, ตรวจลายเซ็น Minisign `ED` Prehashed ด้วย BLAKE2b-512, แฮชคู่ `archive-sha256`/`tree-sha256` และ TUF-lite)

## คำสั่งพื้นฐานของ `thc pkg`

```powershell
# 1. สร้างไฟล์ล็อก thaicode.lock v1.0 เริ่มต้น (mvs-1 + nfc-uts39-single-script)
thc pkg init

# 2. ตรวจความสมบูรณ์ไฟล์ล็อกและคลังแคชแบบออฟไลน์ (ไม่เปิดเครือข่าย)
thc pkg verify --offline

# 3. แสดงรายการแพ็กเกจที่ตรึงไว้ใน thaicode.lock
thc pkg list
```

## ตัวอย่างโค้ดตรวจความพร้อมก่อนเรียกโมดูล

```thaicode
นำเข้า "มาตรฐาน/เงินบาท" เป็น ง
ให้ ยอด = ง.เงินบาท("100.00")
แสดง(ง.บวก(ยอด, "7.00"))
```
