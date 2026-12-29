---
title: "ใช้งาน SQLite และ HTTP/1.1 อย่างปลอดภัย (ThaiCode v1.1.0)"
description: "คู่มือใช้งาน มาตรฐาน/ฐานข้อมูล, มาตรฐาน/เว็บ, มาตรฐาน/ไบต์ และ มาตรฐาน/ทรัพยากร พร้อมสิทธิ์ --allow-net"
---

ในรุ่น `v1.1.0` ภาษา **ไทยโค้ด (`ThaiCode`)** เพิ่ม 4 โมดูลมาตรฐานใหม่โดยคง **21 คำสงวน** และ **Zero-Dependency** 100%:

- **`"มาตรฐาน/ไบต์"`** — จัดการข้อมูลไบต์แบบเปลี่ยนแปลงค่าไม่ได้ (`UTF-8`, `hex`, `base64`, `ตัวสร้างไบต์`, `ตัวถอดรหัสสตรีม`)
- **`"มาตรฐาน/ทรัพยากร"`** — วงจรชีวิตทรัพยากร 5 สถานะ (`OPEN`/`IN_USE`/`CLOSING`/`CLOSED`/`POISONED`) และ Arena LIFO
- **`"มาตรฐาน/ฐานข้อมูล"`** — SQLite ปลอดภัย (`autocommit=True`, `set_authorizer()` Default-Deny, Local `WAL+NORMAL` / OneDrive `TRUNCATE+FULL`, คีย์เรียงไทย `str_th_key` และคีย์เงินบาท `dec_key`)
- **`"มาตรฐาน/เว็บ"`** — HTTP/1.1 Client & Server พร้อมเกราะป้องกัน SSRF, Pinned-IP DNS, TLS SNI และ `zlib` Bomb Guard

## ตัวอย่างฐานข้อมูล SQLite

```thaicode
นำเข้า "มาตรฐาน/ฐานข้อมูล" เป็น ดบ

ให้ ค = ดบ.เปิด(":memory:")
ดบ.คำสั่ง(ค, "CREATE TABLE ledger (id INTEGER PRIMARY KEY, label TEXT, baht TEXT)")
ดบ.คำสั่ง(ค, "INSERT INTO ledger VALUES (?, ?, ?)", [1, "กาแฟ", "65.50"])
ให้ แถว = ดบ.สอบถามแถวเดียว(ค, "SELECT label, baht FROM ledger WHERE id = ?", [1])
แสดง(แถว["label"], แถว["baht"])
ดบ.ปิด(ค)
```

## ตัวอย่างการเรียก HTTP แบบปลอดภัย (`--allow-net`)

```powershell
# เปิดสิทธิ์เฉพาะโฮสต์ที่อนุญาต (Default-Deny เมื่อไม่ส่ง --allow-net)
thc run --allow-net=example.com:443 app.thc
```

> **หมายเหตุสำหรับ Web Playground:** `"มาตรฐาน/ฐานข้อมูล"` โหลด `sqlite3` แบบ Lazy ในเซสชันเบราว์เซอร์ ส่วน `"มาตรฐาน/เว็บ"` คืนรหัส `E590` (Fail-Closed) เพราะเบราว์เซอร์ไม่เปิด raw socket
