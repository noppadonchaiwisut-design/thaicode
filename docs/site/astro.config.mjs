import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "astro/config";
import starlight from "@astrojs/starlight";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const thaicodeGrammarPath = path.resolve(
  __dirname,
  "../../editors/thaicode-syntax/syntaxes/thaicode.tmLanguage.json"
);
const thaicodeGrammar = JSON.parse(fs.readFileSync(thaicodeGrammarPath, "utf-8"));

export default defineConfig({
  site: "https://thaicode.pages.dev",
  integrations: [
    starlight({
      title: "ไทยโค้ด (ThaiCode v2.1.1)",
      description: "คู่มือภาษาโปรแกรมไทยโค้ด (.thc) ฉบับสมบูรณ์ ครบ 8 โมดูลมาตรฐานตามกรอบ Diátaxis พร้อมระบบแพ็กเกจ สะพานสองภาษา และ WASM Playground",
      defaultLocale: "root",
      locales: {
        root: {
          label: "ไทย",
          lang: "th",
        },
      },
      expressiveCode: {
        shiki: {
          langs: [
            {
              ...thaicodeGrammar,
              name: "thaicode",
              aliases: ["thc"],
            },
          ],
        },
      },
      sidebar: [
        {
          label: "บทเรียนเริ่มต้น (Tutorials)",
          items: [
            { label: "เริ่มต้นเขียนไทยโค้ดใน 5 นาที", slug: "tutorials/01-quickstart" },
          ],
        },
        {
          label: "คู่มือทำตามงาน (How-to Guides)",
          items: [
            { label: "คำนวณเงินบาท VAT และวันที่ พ.ศ.", slug: "how-to/01-baht-vat-and-dates" },
            { label: "ใช้งานร่วมกับ AI Agents และ --json", slug: "how-to/02-ai-agents-and-cli-json" },
            { label: "ใช้งาน SQLite และ HTTP v1.1+", slug: "how-to/03-sqlite-and-web-v1.1" },
            { label: "จัดการแพ็กเกจด้วย thc pkg และ thaicode.lock", slug: "how-to/04-pkg-lockfile-v2.1" },
            { label: "สะพานสองภาษาใน IDE และ SARIF 2.1.0", slug: "how-to/05-bilingual-ide-and-sarif" },
            { label: "สลับเอนจิน Rust/Python LTS (Dual-Engine Rollback)", slug: "how-to/06-dual-engine-rollback" },
          ],
        },
        {
          label: "คู่มือ 8 โมดูลมาตรฐาน (Diátaxis)",
          items: [
            {
              label: "1. มาตรฐาน/ไฟล์ (File)",
              collapsed: true,
              items: [
                { label: "บทเรียน", slug: "modules/file/tutorial" },
                { label: "วิธีทำ", slug: "modules/file/how-to" },
                { label: "อ้างอิง API", slug: "modules/file/reference" },
                { label: "แนวคิด", slug: "modules/file/explanation" },
              ],
            },
            {
              label: "2. มาตรฐาน/JSON (RFC 8259)",
              collapsed: true,
              items: [
                { label: "บทเรียน", slug: "modules/json/tutorial" },
                { label: "วิธีทำ", slug: "modules/json/how-to" },
                { label: "อ้างอิง API", slug: "modules/json/reference" },
                { label: "แนวคิด", slug: "modules/json/explanation" },
              ],
            },
            {
              label: "3. มาตรฐาน/วันที่ (Date/Time)",
              collapsed: true,
              items: [
                { label: "บทเรียน", slug: "modules/date/tutorial" },
                { label: "วิธีทำ", slug: "modules/date/how-to" },
                { label: "อ้างอิง API", slug: "modules/date/reference" },
                { label: "แนวคิด", slug: "modules/date/explanation" },
              ],
            },
            {
              label: "4. มาตรฐาน/เงินบาท (Decimal)",
              collapsed: true,
              items: [
                { label: "บทเรียน", slug: "modules/baht/tutorial" },
                { label: "วิธีทำ", slug: "modules/baht/how-to" },
                { label: "อ้างอิง API", slug: "modules/baht/reference" },
                { label: "แนวคิด", slug: "modules/baht/explanation" },
              ],
            },
            {
              label: "5. มาตรฐาน/ไบต์ (Bytes)",
              collapsed: true,
              items: [
                { label: "บทเรียน", slug: "modules/bytes/tutorial" },
                { label: "วิธีทำ", slug: "modules/bytes/how-to" },
                { label: "อ้างอิง API", slug: "modules/bytes/reference" },
                { label: "แนวคิด", slug: "modules/bytes/explanation" },
              ],
            },
            {
              label: "6. มาตรฐาน/ทรัพยากร (Resource)",
              collapsed: true,
              items: [
                { label: "บทเรียน", slug: "modules/resource/tutorial" },
                { label: "วิธีทำ", slug: "modules/resource/how-to" },
                { label: "อ้างอิง API", slug: "modules/resource/reference" },
                { label: "แนวคิด", slug: "modules/resource/explanation" },
              ],
            },
            {
              label: "7. มาตรฐาน/ฐานข้อมูล (SQLite)",
              collapsed: true,
              items: [
                { label: "บทเรียน", slug: "modules/sqlite/tutorial" },
                { label: "วิธีทำ", slug: "modules/sqlite/how-to" },
                { label: "อ้างอิง API", slug: "modules/sqlite/reference" },
                { label: "แนวคิด", slug: "modules/sqlite/explanation" },
              ],
            },
            {
              label: "8. มาตรฐาน/เว็บ (HTTP/1.1)",
              collapsed: true,
              items: [
                { label: "บทเรียน", slug: "modules/http/tutorial" },
                { label: "วิธีทำ", slug: "modules/http/how-to" },
                { label: "อ้างอิง API", slug: "modules/http/reference" },
                { label: "แนวคิด", slug: "modules/http/explanation" },
              ],
            },
          ],
        },
        {
          label: "บทฝึกหัดไล่ระดับ (Exercises)",
          items: [
            { label: "ภาพรวมบทฝึกหัด 5 ระดับ", slug: "exercises" },
            { label: "ระดับ 0: ตัวอย่างสำเร็จรูป", slug: "exercises/level-0-worked" },
            { label: "ระดับ 1: Adaptive 2D Parsons", slug: "exercises/level-1-parsons" },
            { label: "ระดับ 2: Faded Parsons", slug: "exercises/level-2-faded" },
            { label: "ระดับ 3: Fix-Code & Bilingual", slug: "exercises/level-3-fix-bilingual" },
            { label: "ระดับ 4: Capstone 8 โมดูล", slug: "exercises/level-4-capstone" },
          ],
        },
        {
          label: "อ้างอิงภาษาและ CLI (Reference)",
          items: [
            { label: "สเปกภาษาและ CLI Contract v1.0", slug: "reference/language-v1" },
            { label: "ดัชนีรหัสข้อผิดพลาด E101–E899", slug: "reference/errors" },
          ],
        },
        {
          label: "สถาปัตยกรรมและภาพใหญ่ (Explanation)",
          items: [
            { label: "ตึก 3 ชั้นและเส้นทางสู่ Rust/WASM", slug: "explanation/three-story-architecture" },
          ],
        },
      ],
    }),
  ],
});
