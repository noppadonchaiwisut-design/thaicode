# Thai LSP 3.17 Semantic Tokens, Quick-Fix Code Actions และ Browser Thai IME UX (CodeMirror 6 vs Monaco)

คู่มือปฏิบัติการสำหรับส่วนขยายสภาพแวดล้อมพัฒนาแบบเบ็ดเสร็จ (IDE Extension) และสนามทดลองบนเว็บ (Web Playground) ของ ThaiCode ออกแบบบนสถาปัตยกรรม 3 ชั้นที่ใช้เซิร์ฟเวอร์ภาษา (Language Server) แกนกลางชุดเดียวตามข้อกำหนด LSP 3.17 และรองรับร่าง LSP 3.18 โดยแยกพื้นผิวการแสดงผลระหว่าง VS Code ผ่าน `vscode-languageserver-node` กับเว็บผ่าน CodeMirror 6 ร่วมกับตัวแปลงวิเคราะห์ Lezer (`DR-V22-DX-03`)

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน

การจัดการอักษรซ้อนภาษาไทยและการสื่อสารระหว่างไคลเอนต์กับเซิร์ฟเวอร์ต้องยึดเกณฑ์เชิงเทคนิคและข้อกำหนดมาตรฐานต่อไปนี้เป็นค่าตั้งต้นในทุกเป้าหมาย (`DR-V22-DX-03`):

*   **การเจรจาเข้ารหัสตำแหน่ง (Position Encoding):** กำหนด `positionEncoding: "utf-16"` เป็นค่าเริ่มต้นปลอดภัยตาม LSP 3.17/3.18 และเปลี่ยนเป็น `"utf-8"` เฉพาะเมื่อทั้งสองฝั่งผ่านชุดทดสอบแปลงตำแหน่งแล้ว อักขระไทยอยู่ในกลุ่ม Basic Multilingual Plane (`U+0E00–U+0E7F`) จึงมีขนาด 1 หน่วยใน UTF-16 และ UTF-32 แต่เท่ากับ 3 ไบต์ใน UTF-8 หากเซิร์ฟเวอร์ UTF-8 ไม่แปลงหน่วย จะเกิดความคลาดเคลื่อนสะสม `+2` หน่วยต่อ 1 code point ไทย ตัวอย่าง `aกำb` มีตำแหน่ง `b` เท่ากับ `3` ใน UTF-16/UTF-32 แต่เป็น `7` ใน UTF-8 ส่วน `aกําb` (`U+0E4D + U+0E32`) ตำแหน่ง `b` เลื่อนเป็น `4` ใน UTF-16 และ `10` ใน UTF-8 และ `a😀กำb` ให้ค่าต่างกันทั้ง 3 ระบบ (`5` ใน UTF-16, `4` ใน UTF-32, `11` ใน UTF-8) (`DR-V22-DX-03`)
*   **ข้อบังคับระดับโปรโตคอล JSON-RPC:** ส่วนหัว `Content-Length` ต้องนับเป็นจำนวนไบต์ (Bytes) ของเนื้อหา UTF-8 JSON ไม่ใช่นับจำนวนตัวอักษร ห้ามส่งคำขอแบบ JSON-RPC batch และต้องรองรับทั้งค่า `"utf-8"` และค่าเก่า `"utf8"` โดยยึดหลักหนึ่งเซิร์ฟเวอร์ให้บริการหนึ่งเครื่องมือ (One server serves one tool) เพราะ LSP ยังไม่มีโปรโตคอลล็อกเอกสารร่วมกัน (`DR-V22-DX-03`)
*   **การแบ่งคลัสเตอร์อักษร (UAX #29 & `U+0E33`):** แยกชั้นการประมวลผลระหว่างหน่วยอักษรกราฟีม (Extended Grapheme Cluster สำหรับข้อความวินิจฉัยและเคอร์เซอร์บนฐาน NFC), UTF-16 (สายโปรโตคอล), และ UTF-8 (คอมไพเลอร์ภายใน) เพราะ LSP 3.17/3.18 ไม่มี `grapheme` เป็น `PositionEncodingKind` ฝั่งเว็บต้องใช้ `Intl.Segmenter` (`{ granularity: "grapheme" }`) ซึ่งอยู่ในสถานะ Baseline ตั้งแต่เมษายน 2024 โดยมีค่าใช้จ่ายบันเดิล `0 KB` และดักจับความแตกต่างระหว่าง `U+0E33` (สระอำรูปสำเร็จ) กับ `U+0E4D + U+0E32` ในตัวตรวจสอบโค้ดโดยตรง (`DR-V22-DX-03`)
*   **วงจรการประกอบคำ (Composition Events) และ `EditContext API`:** แม้ข้อสังเกต CM6 `#686` ระบุว่าไทยเดสก์ท็อปมักไม่เข้าวงจร Composition เต็มรูป แต่คีย์บอร์ดคาดเดาคำบนมือถือและ Linux/WSL ยังพึ่ง Composition หรือการจัดวางอักขระจริง (เช่น VS Code `#309507` รุ่น `1.115.0` ที่สระบน-ล่างและวรรณยุกต์หายขณะพิมพ์ใน Integrated Terminal WSL จนกว่าจะกด Enter) ส่วน `W3C EditContext API` มีหลักฐานขัดแย้งระหว่างแหล่งอ้างอิงที่ระบุว่า Safari 26.2 รองรับ กับ Monaco `#5390` (Playwright WebKit 26.5) ที่ยืนยันว่า Safari/WKWebView ยังตกกลับไปใช้ `<textarea>` (`DR-V22-DX-03`)
*   **งบประมาณบันเดิลและฟอนต์ (Bundle Budget & Fonts):** CodeMirror 6 แกนหลักมีขนาดประมาณ `~50 KB` และขยายเป็น `~150 KB` เมื่อรวมภาษาและ autocomplete (ยังไม่ gzip) โดยเมตาแพ็กเกจ `codemirror` บน Bundlephobia อยู่ที่ `56.00 kB` (Min + Gzip) ด้านเว็บฟอนต์ไทยเลือก `IBM Plex Sans Thai` (Static WOFF2 `40–42 KB`/น้ำหนัก, รุ่น `Looped` `42–45 KB`/น้ำหนัก หรือรวมราว `~130 KB` สำหรับ Regular/Medium/Bold ภายใต้สัญญาอนุญาต OFL) หรือ `Noto Sans Thai` (Variable Font `wght 100–900`, `wdth 62.5–100` พร้อมรุ่น `UI`) โดยต้องตั้ง CSS Fonts Level 4 (`ascent-override`, `descent-override`, `line-gap-override`) และจอง `line-height` ให้ครบ 3 ระดับการซ้อน (`DR-V22-DX-03`)

## 2. ตารางตัดสินใจและขั้นตอนปฏิบัติงาน (Decision Tables & Workflow Steps)

### 2.1 เปรียบเทียบ CodeMirror 6 vs Monaco Editor สำหรับ Web Playground และ IDE

การเลือกเอดิเตอร์บนเว็บต้องชั่งน้ำหนักระหว่างความเข้ากันได้บนมือถือ ความเสถียรของตัวรับข้อมูลภาษาไทย (Thai IME) และภาระการเชื่อมต่อส่วนขยาย LSP ฝั่งไคลเอนต์ (`DR-V22-DX-03`):

| มิติการตัดสินใจ | CodeMirror 6 + Lezer (แนะนำสำหรับ Web Playground) | Monaco Editor (ใช้ใน VS Code Extension / Desktop-Only Fallback) |
| :--- | :--- | :--- |
| **การรองรับมือถือและหน้าจอสัมผัส (Mobile/Touch)** | รองรับหน้าจอสัมผัสและอุปกรณ์พกพาได้คล่องตัวกว่า (มีแพตช์ edit delta บน Android แก้ปัญหา autocomplete ค้างและกด Enter ไม่ได้) | ไม่ได้ออกแบบมาเพื่อมือถือและขาดตัวจับเลือกข้อความ (Text Selection Handles) มาตรฐานแพลตฟอร์ม (`#4860`, `#5538`, `#2480`, `#1504`) |
| **พฤติกรรม IME และ EditContext** | เคยมีสวิตช์ทดลอง `EditorView.EDIT_CONTEXT = false` (kludge); ในสาย `6.28.0+` พบปัญหา `compositionstart` หยุดยิง (`#1396`), `readOnly` พัง (`#1411`), แครชบน SwiftKey (`#1450`) และปัญหา IME ปลายปี 2025 (`#1650`, `#1654`) | VS Code `1.100` เปิด `editor.editContext` เป็นค่าเริ่มต้น (เปลี่ยนชื่อใน `1.102.0`) แต่พบปัญหา IME/Vim จนต้องปิด; การปิดใน Monaco ทำให้การเลือกย้อนกลับ (RTL selection) พัง (`#5207`) และ Safari fallback ตกคีย์แรก (`#5390`) |
| **ไคลเอนต์ LSP และการกู้คืนข้อผิดพลาด (Error Recovery)** | ใช้ `@codemirror/lsp-client` ร่วมกับ `Lezer` (กู้คืนโครงสร้างขณะพิมพ์ค้าง); คลัง `codemirror/dev` ถูกเก็บถาวร `15 เม.ย. 2026` ย้ายไป `code.haverbeke.berlin` | IDE Extension ใช้ `vscode-languageserver-node` (`protocol/3.18.7`, `server/11.0.2`, `jsonrpc/10.0.2`) รองรับ LSP 3.17/3.18 ครบสุด (ยกเว้นฟีเจอร์ proposed gate เช่น `#1795`) |
| **การควบคุมขนาดบันเดิล (Bundle Size)** | โมดูลาร์สูง (~50 KB core ถึง ~150 KB ไม่ gzip); มี `0 KB` overhead เมื่อใช้ `Intl.Segmenter` | ตัวเลข `28.12 kB` Min+Gzip บน Bundlephobia ต่ำผิดปกติเพราะไม่รวม Web Workers, runtime และ CSS |

### 2.2 ขั้นตอนปฏิบัติงาน Semantic Tokens, Inlay Hints และ Quick-Fix Code Actions

เพื่อให้ฟีเจอร์สลับมุมมองสองภาษาไทย-อังกฤษทำงานแม่นยำโดยไม่เพิ่มภาระทางปัญญา (Extraneous Cognitive Load) ให้ปฏิบัติตามลำดับ 4 ขั้นตอนนี้ (`DR-V22-DX-03`):

1. **ติดตั้งแกนไคลเอนต์ LSP ฝั่งเว็บ:** ใช้ `@codemirror/lsp-client` เป็นแกนหลักเสริม `codemirror-lsp-inlay-hints` แทนการผสมข้ามไคลเอนต์กับ `@marimo-team/codemirror-languageserver` (`v1.16.12`) โดยสร้างตัวจัดการ `requestHandlers` เพิ่มเองและสั่ง `refreshInlayHints(view)` เมื่อได้รับ `publishDiagnostics` เพื่อเลี่ยงข้อจำกัดที่ `@codemirror/lsp-client` ตอบ `"method not found"` ต่อคำขอ `workspace/inlayHint/refresh` และ `workspace/semanticTokens/refresh`
2. **เปิดใช้โทเค็นเชิงความหมาย (Semantic Tokens) แบบเสริม:** กำหนด `augmentsSyntaxTokens: true` (`@since 3.17.0`) เพื่อให้เซิร์ฟเวอร์เติมสีเชิงความหมายลงบนตัวแปรและคำสั่งไทยเสริมจากตัวเน้นไวยากรณ์ (Syntax Highlighter) ของ Lezer โดยไม่เขียนทับทั้งหมด และวางแผนรองรับตัวเลือก `deltas` สำหรับ `semanticTokens/full` (`@since 3.18.0`) เมื่อสเปกเสถียร
3. **แยกโหมดตัวชี้นำแทรกในบรรทัด (Inlay Hints) สองภาษา:** แสดงคำแปลไทย/อังกฤษจาง ๆ ผ่าน `inlayHint` และ `inlayHint/resolve` (ค่าเริ่มต้นของส่วนขยายดึงทั้งเอกสารที่ดีเลย์ `300 ms`) โดยแยกการตั้งค่าสำหรับผู้ใช้มือใหม่กับผู้เชี่ยวชาญเพื่อลดอาการข้อความล้นบรรทัด
4. **ส่งชุดแก้ด่วน (Quick-Fix Code Actions) ที่มี `CodeAction#isPreferred`:** ดันตัวเลือกแก้ไขอัตโนมัติคลิกเดียวขึ้นอันดับแรกสำหรับข้อผิดพลาดที่พบบ่อยในภาษาไทย เช่น การสลับแป้นพิมพ์ไทย-อังกฤษผิด หรือการใช้ `U+0E4D + U+0E32` แทน `U+0E33` พร้อมสร้างส่วนติดต่อผู้ใช้เมนู Quick-Fix บน CodeMirror 6 ให้รองรับ `Ctrl/Cmd + .`

สำหรับการประเมินผลประสบการณ์ผู้ใช้ (UX) ภายใน ให้เก็บตัวชี้วัด Telemetry 3 ชุดตามแนวทาง DSL-Lab ได้แก่ `Time-to-First-Valid-Run` และ `Repeated Error Rate` (แยกกลุ่มผู้ใช้ไทย-ต่างชาติ), `Keystroke-to-Visual-Paint` และ `LSP Round-Trip Latency` (อ้างอิงตัวอย่าง trace จริง `15 ms` บน `vscode-languageserver-node#576` เป็นแนวทางคร่าว ๆ ไม่ใช่ SLA), และ `Bilingual Toggle Recovery Rate` ที่เคอร์เซอร์ไม่หลุดตำแหน่งภายใน `3 วินาที` หลังสลับมุมมอง (`DR-V22-DX-03`)

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด (Checklist & Guardrails)

### 3.1 เช็กลิสต์ตรวจรับอัตโนมัติก่อนส่งมอบ (Automated Acceptance Gates)

ก่อนเปิดทดสอบด้วยสายตามนุษย์ ระบบจะต้องผ่านเกณฑ์ตรวจรับอัตโนมัติ 3 รายการนี้ (`DR-V22-DX-03`):

*   **ชุดทดสอบแปลงตำแหน่ง (Offset Conversion Suite):** ยืนยันความถูกต้องระหว่าง UTF-8, UTF-16 และ UTF-32 บนข้อความ `a😀b`, `aกำb`, `aกําb` และ `a😀กำb` โดยไม่เกิดความคลาดเคลื่อนสะสม `+2` ต่ออักขระไทย
*   **สัญญาแบ่งคลัสเตอร์ (Intl.Segmenter Admission Contract):** ทดสอบว่าการต่อ segment จาก `Intl.Segmenter` (`granularity: "grapheme"`) กลับคืนได้เท่าสตริงต้นฉบับทุกประการ และสระไทยเกาะอยู่กับพยัญชนะฐาน
*   **สวิตช์ควบคุมและ Telemetry (Platform Feature Flags):** ยืนยันว่ามีสวิตช์เปิด-ปิด `EditContext` แยกตามแพลตฟอร์มและระบบเก็บตัวชี้วัด Telemetry 3 ชุดพร้อมใช้งาน

### 3.2 เช็กลิสต์ทดสอบด้วยสายตามนุษย์สำหรับ Thai IME (Visual & Behavioral QA)

ผู้ทดสอบทั้งชาวไทยและต่างชาติต้องตรวจครบทั้ง 12 รายการบน Chrome, Edge, Firefox, Safari (macOS/iOS), Android Chrome (Gboard/SwiftKey) และ VS Code Extension โดยแยกทดสอบทั้งกรณีเปิดและปิด `EditContext` (`DR-V22-DX-03`):

*   **การซ้อน 3 ระดับและ Clipping:** พิมพ์ `ปุ๊`, `กิ๊`, `น้ำ`, `ผู้ใหญ่`, `ก๋ง`, `สวัสดีครับ` ที่บรรทัดแรก บรรทัดสุดท้าย ใน Hover tooltip, Autocomplete popup และ Quick-Fix menu ต้องไม่ถูกตัดขอบบน-ล่าง
*   **ความสอดคล้องของ `U+0E33` (สระอำ):** ทดสอบ `aกำb` เทียบกับ `aกําb` และ `a😀กำb` ยืนยันว่า Semantic Tokens ทาสีตรงขอบคำและ Quick-Fix TextEdit ไม่เลื่อนคอลัมน์
*   **เคอร์เซอร์และการลบ:** กด ArrowLeft/ArrowRight, Backspace และ Delete บน `ดี`, `กั้`, `กำ` เคอร์เซอร์ต้องไม่ค้างกลางคลัสเตอร์และไม่ทิ้งวงกลมประ (`dotted circle`)
*   **การเลือกข้อความย้อนกลับ (Backward Selection):** ลากคลุมจากขวาไปซ้ายหรือกด `Shift+ArrowLeft` บน `ตัวแปร_abc123` แล้วพิมพ์ไทยทับ 1 ครั้งบน Safari/WKWebView (`#5390`) และ Chrome ที่ปิด EditContext (`#5207`) คีย์แรกต้องไม่หาย
*   **Composition ข้าง Decorator/Widget:** พิมพ์ไทยสลับอังกฤษบนมือถือและ Linux/Windows ชิดกับ Syntax Highlighting, Inline Diagnostic squiggles และ InlayHints ข้อความรอบข้างต้องไม่เพี้ยนหรือซ้ำ (`#1650`, `#1654`, `#1069`)
*   **การซิงก์ความสูงบรรทัด (Line Height Sync):** เปิดไฟล์ยาวเกิน 200 บรรทัดสลับบรรทัดอังกฤษกับไทย 3 ระดับ ซูม `100%`, `125%`, `150%`, `200%` เลขบรรทัดด้านซ้ายต้องตรงแนวถึงบรรทัดสุดท้าย (`#89`)
*   **`letter-spacing` และตัวหนาเทียม:** ตรวจตัวแปรไทยที่เน้นสีหรือน้ำหนักว่าไม่เกิดช่องว่างแตกกลางสระ (`HarfBuzz#224`) และวรรณยุกต์ไม่เชื่อมเป็นก้อนทึบ
*   **ความลื่นไหลของ Quick-Fix (`Ctrl/Cmd + .`):** เมนูต้องแสดง `isPreferred` บนสุด ไม่บังเคอร์เซอร์ และปุ่ม Enter/Esc ต้องไม่ขัดกับวงจร IME
*   **แยกแยะ Editor กับ Terminal:** พิมพ์ `สวัสดีครับ` ช้า ๆ ใน VS Code Editor และ Integrated Terminal (Windows + WSL) เพื่อบันทึกแนวทางรับมือกรณีสระหาย (`#309507`)
*   **การเข้าถึง (Accessibility):** ทดสอบ NVDA (Windows) และ VoiceOver (macOS/iOS) บนบรรทัดที่มี Error, InlayHints สองภาษา และปุ่มสลับภาษา ต้องอ่านต่อเนื่องเป็นคำ
*   **การสัมผัสบนมือถือ (Touch Selection & Enter):** ลาก selection handles บน Android Chrome (SwiftKey/Gboard) และ iOS Safari กด Backspace รัว ๆ แล้วกด Enter ต้องไม่ค้าง (`#1450`, `#5538`)
*   **การวัดผลผู้ใช้จริงสองกลุ่ม:** ทดลองแบบ think-aloud กับผู้ใช้ไทยมือใหม่และผู้ใช้ต่างชาติ เพื่อปรับค่าตั้งต้นของ Inlay Hints และ Quick-Fix ก่อนเปิดใช้งานจริง

### 3.3 ข้อห้ามเด็ดขาด (Guardrails)

*   **ห้ามใช้ `String.prototype.split(" ")` แบ่งคำภาษาไทย:** ต้องใช้ `Intl.Segmenter` (`granularity: "grapheme"` หรือ `"word"`) พร้อมชุดทดสอบ Admission Contract ยืนยันว่าสระเกาะพยัญชนะฐานครบถ้วน (`DR-V22-DX-03`)
*   **ห้ามนำ `28.12 kB` มาอ้างเป็นขนาดโหลดจริงของ Monaco:** และห้ามบวกขนาด `@codemirror/lang-*` ตรง ๆ เพราะจะนับ `@codemirror/view` และ `@codemirror/state` ซ้ำ (`DR-V22-DX-03`)
*   **ห้ามปล่อย fallback ฟอนต์ OS หรือเปิด `letter-spacing` ที่ไม่เป็นศูนย์:** เนื่องจาก `monospace` ใน CSS ไม่รับประกันขอบเขตอักษรไทย และ `HarfBuzz #224` ชี้ความเสี่ยงของ `unsafe-to-break` บนการแนบเครื่องหมายไทย (`DR-V22-DX-03`)
*   **ห้ามเปิดหรือปิด `EditContext` แบบตายตัวทุกแพลตฟอร์ม:** ต้องมี Feature Flag แยกตามเบราว์เซอร์/OS พร้อมสวิตช์ปิดฉุกเฉินให้ผู้ใช้ และห้ามสมมติว่า LSP เซิร์ฟเวอร์เดียวล็อกเอกสารข้ามเครื่องมือได้ (`DR-V22-DX-03`)

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

*   **ผลทดสอบ Thai IME และ `U+0E33` แบบคุมตัวแปร:** ยังไม่มีผลทดสอบเปรียบเทียบเชิงประจักษ์สาธารณะระหว่าง CodeMirror 6 กับ Monaco Editor บน Windows, macOS, Linux (IBus/Fcitx), iOS และ Android (`DR-V22-DX-03`)
*   **ขนาดบันเดิลเต็มของ Monaco Editor:** ยังไม่พบตัวเลขขนาดโหลดจริง (Min + Gzip) ที่รวม Web Workers, CSS และ `monaco-languageclient` ที่ตรวจสอบอิสระได้ (`DR-V22-DX-03`)
*   **เบนช์มาร์กฟอนต์ Monospace ภาษาไทย:** ยังไม่พบเบนช์มาร์กฟอนต์โค้ดความกว้างเท่ากันที่มีอักษรไทย ตาราง OpenType `mark`/`mkmk` และ `GDEF` ครบทุกน้ำหนัก รวมถึงขาดตัวเลข KB เฉพาะของ Variable Font `Noto Sans Thai` (`DR-V22-DX-03`)
*   **ผลทดสอบ Screen Reader และ UX สองภาษา:** ยังไม่พบผลการทดสอบ NVDA/VoiceOver/TalkBack กับโค้ดภาษาไทยที่มี InlayHints และไม่พบตัวชี้วัด Onboarding เชิงปริมาณของการสลับมุมมองสองภาษา รวมถึงขาดตัวเลขผลสำรวจรายเปอร์เซ็นต์ในงาน *The Hidden Burden of Keywords* (เมษายน 2026) (`DR-V22-DX-03`)
*   **ความขัดแย้งและสถานะร่างมาตรฐาน:** `[UNVERIFIED — DROP]` สำหรับการอ้างว่า Safari 26.2 รองรับ `EditContext` (ขัดแย้งกับ Monaco `#5390` บน WebKit 26.5) และสถานะฟีเจอร์ LSP 3.18 บางรายการใน `vscode-languageserver-node` (`#1795`) ที่ยังติด proposed gate (`DR-V22-DX-03`)
