---
title: "บทเรียน: เริ่มใช้งาน มาตรฐาน/ฐานข้อมูล (SQLite)"
description: "สร้างตาราง เพิ่มแถว และคิวรีสรุปยอดในฐานข้อมูล SQLite หน่วยความจำ (:memory:)"
diataxis: "tutorial"
module: "มาตรฐาน/ฐานข้อมูล"
---

> **หมวด Diátaxis:** บทเรียน (Tutorial) | **โมดูล:** `"มาตรฐาน/ฐานข้อมูล"` | **สภาพแวดล้อม:** `Native`, `WASM (OPFS-SAHPool)`

โมดูล `"มาตรฐาน/ฐานข้อมูล"` มอบฐานข้อมูล **SQLite** แบบ Zero-Dependency พร้อมเกราะป้องกัน SQL Injection, Authorizer และคีย์เรียงลำดับภาษาไทย

## ขั้นตอนที่ 1: เปิดฐานข้อมูล สร้างตาราง และคิวรี

```thaicode runnable
นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ

ให้ ฐาน = ดบ.เปิด(":memory:")
ดบ.คำสั่ง(ฐาน, "CREATE TABLE menu (id INTEGER PRIMARY KEY, name TEXT NOT NULL, price TEXT NOT NULL)")
ดบ.คำสั่ง(ฐาน, "INSERT INTO menu (id, name, price) VALUES (?, ?, ?)", [1, "กาแฟดำ", "55.00"])
ดบ.คำสั่ง(ฐาน, "INSERT INTO menu (id, name, price) VALUES (?, ?, ?)", [2, "ชาไทย", "45.00"])

ให้ รายการ = ดบ.สอบถาม(ฐาน, "SELECT name, price FROM menu ORDER BY id")
แสดง(ขนาด(รายการ), รายการ[0]["name"], รายการ[1]["price"])
ดบ.ปิด(ฐาน)
//=> 2 กาแฟดำ 45.00
```

## ขั้นตอนถัดไป
- เรียนรู้การใช้ธุรกรรม (Transaction), โหมดคลาวด์ OneDrive และการสำรองข้อมูลใน [คู่มือวิธีทำ](./how-to/)
- ตรวจสอบเมทริกซ์ VFS และ API ทั้งหมดใน [เอกสารอ้างอิง มาตรฐาน/ฐานข้อมูล](./reference/)
