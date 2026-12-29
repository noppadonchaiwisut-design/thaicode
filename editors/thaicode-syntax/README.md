# ThaiCode IDE Extension (`editors/thaicode-syntax/` — `v1.0.0`)

ส่วนเสริมสำหรับ VS Code และ IDE ตระกูล Open VSX ที่รวม **TextMate Syntax Highlighting (`Oniguruma Strategy S6`)** เข้ากับ **Lightweight TypeScript CLI-to-IDE Diagnostics Bridge** (เรียก `thc check --json` แบบ `shell: false` + `AbortController` + แปลงพิกัด Unicode code point เป็น UTF-16 พร้อมลิงก์เปิดหน้าคู่มือ `E101–E507`)

## กติกาการ Build และแพ็ก `.vsix` (ห้ามสร้าง `node_modules/` ในโซนซิงก์คลาวด์)

1. คัดลอกโฟลเดอร์ `editors/thaicode-syntax/` ไปยัง **พื้นที่บิลด์นอกโซนซิงก์ (`Non-Sync Build Zone`)** หรือรันใน CI (`Node.js 22+`)
2. รันคำสั่ง (ใช้ `npm install` เมื่อ Build ครั้งแรกเพื่อสร้าง `package-lock.json` และใช้ `npm ci` ใน CI เมื่อมี `package-lock.json` แล้ว):
   ```powershell
   npm install
   npm run typecheck
   npm run build
   npm run package
   ```
3. **การเผยแพร่สู่สาธารณะ (Dual Publishing — OIDC Trusted Publishing):**
   - **VS Code Marketplace:** ใช้ `@vscode/vsce >= 4.0.0` + `Node.js 22+` ผ่าน **OIDC Trusted Publishing** (ไม่ใช้ Azure DevOps Global PAT ซึ่งปลดระวางวันที่ `2027-01-27`)
   - **Open VSX Registry:** ผูกบัญชี Eclipse + GitHub, เซ็น Publisher Agreement, ขอสิทธิ์ Namespace Owner สำหรับชื่อผู้เผยแพร่, และเผยแพร่คู่กับแนบ `.vsix` ใน GitHub Release สำหรับ Offline Side-Load
