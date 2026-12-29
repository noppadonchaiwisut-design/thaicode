# ThaiCode Static Thai Docs Site (`docs/site/`)

เว็บคู่มือภาษาไทยของ **ไทยโค้ด (`ThaiCode v1.0.0`)** สร้างด้วย **Astro Starlight** + **Pagefind (ตัดคำไทยช่วง Build)** + **Shiki** (โหลดไวยากรณ์จริงจาก `../../editors/thaicode-syntax/syntaxes/thaicode.tmLanguage.json` เป็น SSoT) จัดโครงสร้าง 4 หมวดตาม **Diátaxis** และเชื่อมลิงก์ไปยัง Static Web Playground (`/playground/#code=...`)

## กติกาการ Build (ห้ามสร้าง `node_modules/` ในโซนซิงก์คลาวด์)

1. คัดลอก `docs/site/` และ `editors/thaicode-syntax/syntaxes/thaicode.tmLanguage.json` (คงโครงสร้างสัมพัทธ์) ไปยัง **พื้นที่บิลด์นอกโซนซิงก์ (`Non-Sync Build Zone`)** หรือรันบน GitHub Actions / Cloudflare Pages
2. รันคำสั่ง (ใช้ `npm install` เมื่อ Build ครั้งแรกเพื่อสร้าง `package-lock.json` และใช้ `npm ci` ใน CI เมื่อมี `package-lock.json` แล้ว):
   ```powershell
   npm install
   npm run build
   ```
3. คัดลอกโฟลเดอร์ `web/` (รวม `web/dist/thaicode.zip` แต่ไม่รวม `web/_headers`) ไปวางที่ `dist/playground/` และวางไฟล์ `_headers` ไว้ที่ **รูตปลายทาง `dist/_headers`** (เพราะ Cloudflare Pages อ่าน `_headers` จากรูตที่เผยแพร่เท่านั้น ไม่อ่านจากโฟลเดอร์ย่อย) โดยกำหนดกติกาเฉพาะเส้นทาง `/playground/*`:
   ```text
   /playground/*
     Cross-Origin-Opener-Policy: same-origin
     Cross-Origin-Embedder-Policy: credentialless
   ```
   (ตรวจขนาดไฟล์รายชิ้น `<= 25 MiB` และคง `COEP: credentialless` จนกว่าจะ Self-host ฟอนต์ WOFF2 ใน `v1.0.1`)
