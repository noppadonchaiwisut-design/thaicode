# ThaiCode v2.3.0 (C2): Effective-Date Rule Table, Rounding Drift และ RFC 8785 JCS Receipt Versioning

คู่มือปฏิบัติการระดับ Tier 2 สำหรับสถาปัตยกรรม 3 ชั้นของเครื่องยนต์กฎภาษีไทย (C2 Rule Engine) และซองหลักฐานใบเสร็จอิเล็กทรอนิกส์ (Verifiable Audit Envelope) ใน ThaiCode v2.3.0 โดยยึดข้อเท็จจริงและเกณฑ์มาตรฐานจากเอกสารวิจัย `DR-V23-C2-04-RuleTableข้ามปี-RoundingDrift-และ-JCS-Versioning.md` เท่านั้น

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน

การออกแบบฐานข้อมูลกฎภาษี ชั้นคำนวณเลขฐานสิบ และซองหลักฐานดิจิทัล ต้องตรึงค่าพารามิเตอร์และกรอบกฎหมายหลักดังต่อไปนี้เป็นค่าตั้งต้นในทุกสภาพแวดล้อม:

*   **แบบจำลองเวลาสองมิติ (Bi-Temporal Rule Model):** แยกมิติเวลาบังคับใช้ (Valid Time: `valid_from`–`valid_to` แบบช่วงเปิดขวา `[valid_from, valid_to)`) ออกจากเวลาที่ระบบรับรู้ (System / Knowledge Time: `sys_recorded_at`–`sys_superseded_at`) โดยใช้ `PRIMARY KEY (rule_id, valid_period WITHOUT OVERLAPS)` บน PostgreSQL 18 ร่วมกับตารางประวัติแบบเพิ่มต่อท้ายเท่านั้น (Append-Only History Table) และแยกอินพุตเวลา 3 ค่า ได้แก่ `evaluation_date`, `contract_date` และ `as_of_knowledge_at` (`DR-V23-C2-04`)
*   **การหมดอายุแบบปิดกั้นปลอดภัย (Fail-Closed Expiration):** หลังพ้นวันที่ 30 กันยายน 2570 ตามพระราชกฤษฎีกา (ฉบับที่ 807) พ.ศ. 2569 (ขยายเวลาลดอัตราภาษีมูลค่าเพิ่มจากเดิม 30 กันยายน 2569) ห้ามฝังอัตราร้อยละ 7 (6.3% บวกภาษีท้องถิ่น 1 ใน 9) ไว้ในโค้ดหรือสืบทอดแถวเดิมข้าม `valid_to` ต้องคืนสถานะ `rule_expired` พร้อม `expired_on`, `legal_basis_ref` และ `review_trigger` โดยแยกอัตราฐานร้อยละ 10 ตามมาตรา 80 เป็นระเบียนกฎต่างหาก (`DR-V23-C2-04`)
*   **มาตรฐานข้อมูล สพธอ. (ETDA ขมธอ. 3-2569 v2.1):** ประกาศเมื่อ 21 ธันวาคม 2569 แทนที่ ขมธอ. 3-2560 v2.0 กำหนดชนิด `Amount` (`totalDigits: 18`, `fractionDigits: 5`, `minInclusive: 0`), `Quantity` (`totalDigits: 18`, `fractionDigits: 17`) และ `ISODateTime` (`YYYY-MM-DDThh:mm:ss.sss` พร้อม UTC หรือ offset) (`DR-V23-C2-04`)
*   **ความละเอียดเลขฐานสิบและการปัดเศษ (General Decimal Arithmetic):** คำนวณค่ากลางที่ความละเอียดไม่ต่ำกว่า `fractionDigits: 5` หรือ `numeric(18, 6)` เพื่อตัดปัญหา IEEE 754 `binary64` (เช่น `1.005` เป็น `1.00499999999999989342`, `0.1 + 0.2 = 0.30000000000000004`, `round(2.675, 2) = 2.67`) และตรึง `rounding_policy.mode` (`ROUND_HALF_UP` เทียบ `ROUND_HALF_EVEN`) กับ `tax_basis_level` (`CATEGORY_TOTAL`) ลงในใบเสร็จทุกฉบับ (`DR-V23-C2-04`)
*   **การทำ Canonicalization และสคีมาใบเสร็จ (RFC 8785 JCS & JSON Schema 2020-12):** จำกัดโครงสร้างตาม I-JSON (RFC 7493) เรียงคีย์แบบ `UTF-16 code units` (ECMA-262) ใช้ตัวห่อเลขฐานสิบ (Decimal Wrapper Object: `{"v": "1177.57", "scale": 2}`) แทน JSON float ภายใต้ `JSON Schema 2020-12` (`unevaluatedProperties: false`, `unevaluatedItems: false`) และประกาศโปรไฟล์ `canon_version` เช่น `jcs-rfc8785+nfc+th-v1` (`DR-V23-C2-04`)
*   **อายุเก็บรักษาเอกสารและหมุดเวลา PQC (Retention & NIST IR 8547):** เอกสารภาษีไทยต้องเก็บไม่น้อยกว่า 5 ปี (สูงสุด 7 ปีกรณีตรวจภาษี) ทำให้ใบเสร็จปลายปี 2569 (2026) มีอายุถึงปี 2574–2576 (2031–2033) ซึ่งเกินหมุด NIST IR 8547 (Draft พ.ย. 2024) ที่เสนอให้เลิกใช้ (deprecate) กุญแจสาธารณะระดับ 112 บิตหลังปี 2030 และห้ามใช้ (disallow) ทุกระดับ (รวมถึง $\ge$ 128 บิต) หลังปี 2035 จึงต้องรองรับการต่ออายุด้วย Evidence Record Syntax (RFC 4998 / RFC 6283) แบบแยกไฟล์ (`DR-V23-C2-04`)

## 2. ขั้นตอนปฏิบัติงานและตารางตัดสินใจ (Decision Tables & Workflow Steps)

### 2.1 (ก) Effective-Date Rule Table, Grandfathering และ `rule_expired`

สถาปัตยกรรมฐานข้อมูลและตรรกะตัดสินใจของ C2 Rule Engine ต้องแยก Active Valid-Time ออกจาก Append-Only History และใช้ตรรกะแบบมีข้อยกเว้น (Defeasible Reasoning) เพื่อจัดการบทเฉพาะกาลโดยไม่เกิดการทับซ้อนหรือตกหล่น (`DR-V23-C2-04`):

| สถานการณ์ / เงื่อนไขเวลา | กลไกฐานข้อมูลและตรรกะกฎ (Decision Rule) | ผลลัพธ์และข้อกำหนดการออกแบบ |
| :--- | :--- | :--- |
| บังคับไม่ซ้อนทับและแก้ย้อนหลัง | PostgreSQL 18 `WITHOUT OVERLAPS` บนตาราง Active + ตาราง History (System Time) ผ่าน trigger หรือ `periods` | ห้ามใช้ PostgreSQL 18 `WITHOUT OVERLAPS` เดี่ยวๆ แทน Bi-Temporal เพราะไม่มี native system-versioned tables และยังไม่รองรับ `CASCADE` บน temporal FK (`DR-V23-C2-04`) |
| สัญญาเดิมข้ามวันเปลี่ยนอัตรา | แยก `contract_date` ออกจาก `evaluation_date` ใช้ `grandfather_max_contract_date` ร่วมกับตรรกะข้อยกเว้น (แนวทาง Catala) | คุ้มครองสัญญาเดิมเฉพาะเมื่อบทเฉพาะกาลในกฎหมายระบุชัด และเลี่ยง hit policy `F` (First) ของ DMN โดยใช้ `U` (Unique) หรือ `A` (Any) (`DR-V23-C2-04`) |
| พ้นวันสิ้นสุด `valid_to` (เช่น 2027-10-01) | ถอดค่าพารามิเตอร์ (`rate_value = NULL` แบบ OpenFisca) และคืนสถานะ `rule_expired` | ห้ามสืบทอดแถวล่าสุดหรือสลับใช้อัตราฐาน 10% อัตโนมัติโดยไม่มี rule record แยกและนโยบายอนุมัติล่วงหน้าผ่าน `review_trigger` (`DR-V23-C2-04`) |

### 2.2 (ข) การจัดการ Rounding Drift (`line_item` vs `invoice_total`)

ผลการจำลองเชิงคำนวณสำหรับอัตรา VAT 7% จำนวน 100 รายการพบความต่างสะสมระหว่างผลรวมรายบรรทัดกับยอดคำนวณระดับใบสูงถึง $\pm 0.50$ บาท รวมถึงส่วนต่าง $0.01$ บาทในกรณีขอบ (Tie Cases) จึงต้องเลือกโหมดคำนวณและวิธีเกลี่ยเศษให้สอดคล้องกับคู่ค้าและมาตรฐาน (`DR-V23-C2-04`):

| รูปแบบ / กรณีทดสอบ (VAT 7%) | ฐานคำนวณ / ราคาต่อหน่วย | ผลรวมรายบรรทัด vs ระดับใบ (บาท) | ส่วนต่าง (Drift) และแนวทางปฏิบัติใน C2 |
| :--- | :--- | :--- | :--- |
| VAT-excl 100 รายการ (`HALF_UP`/`HALF_EVEN`) | 10.07 / 10.08 / 0.50 | 70.00 vs 70.49 / 71.00 vs 70.56 / 4.00 vs 3.50 | Drift $-0.49$, $+0.44$, $+0.50$ ตามลำดับ; ยึด `CATEGORY_TOTAL` (EN 16931 BG-23) เป็นฐานหลัก (`DR-V23-C2-04`) |
| VAT-incl 100 รายการ (`net + vat = gross`) | 10.00 / 180.00 / 100.00 | 65.00 vs 65.42 / 1,178.00 vs 1,177.57 / 654.00 vs 654.21 | Drift $-0.42$, $+0.43$, $-0.21$; คำนวณ `net = gross - vat` เพื่อรักษา `net + vat == gross` (`DR-V23-C2-04`) |
| กรณีขอบ (Tie Cases: 1 รายการ) | $p = 1.50$ (0.1050) / $p = 3.50$ (0.2450) | `HALF_UP`: 0.11, 0.25 vs `HALF_EVEN`: 0.10, 0.24 | ต่างกัน $0.01$ บาท (`DOWN` ได้ 0.10, 0.24); ต้องประทับ `rounding_policy.mode` ในใบเสร็จและแยก `rounding_adjustment` หากรับยอดรายบรรทัด (`DR-V23-C2-04`) |
| เฉลี่ยส่วนลดลงรายบรรทัด | $100.00 \div 3$ บรรทัด | $[33.34, 33.33, 33.33]$ vs 100.00 | ใช้ **Largest Remainder (Hamilton)** พร้อมกฎ tie-break ตายตัวให้ Drift เป็น $0.00$ บาท (`DR-V23-C2-04`) |

### 2.3 (ค) ขั้นตอน RFC 8785 JCS, อักขระไทย และการย้าย `canon_version` / PQC-ERS

ซองใบเสร็จ JCS ใน ThaiCode v2.3.0 ทำหน้าที่เป็นซองหลักฐานตรวจสอบภายในและข้ามระบบ (Verifiable Audit Envelope) ควบคู่กับไฟล์ XML XAdES หรือ PDF/A-3 โดยผูกค่า digest ข้ามกันไว้ และปฏิบัติตามลำดับ 4 ขั้นตอน (`DR-V23-C2-04`):

1. **Pre-Sign Thai Input Linter & NFC:** ตรวจและจัดรูปอักขระไทยเฉพาะก่อนลงนาม (เช่น `U+0E4D`+`U+0E32` $\rightarrow$ `U+0E33`, `เเ` $\rightarrow$ `แ`, ลำดับสระ-วรรณยุกต์ และคำอย่าง "น้ำ" 3 แบบ) ปฏิเสธคีย์ซ้ำหลังทำ Unicode NFC และแปลงตัวเลขทั้งหมดเป็น Decimal Wrapper Object หรือ integer-only (`DR-V23-C2-04`)
2. **Canonicalization & Signing:** ถอด `integrity.payload_digest` และ `integrity.signature` ออก แล้วจัดรูปตาม RFC 8785 (เรียงคีย์ `UTF-16 code units`) ก่อนแฮชและลงนาม พร้อมประทับ `schema_version` และ `canon_version` ห้ามสลับไปใช้ Deterministic CBOR (RFC 8949 ซึ่งเรียง `"z"` ก่อน `"aa"` ใน UTF-8 ต่างจาก JCS) โดยไม่เปลี่ยนป้ายรุ่น (`DR-V23-C2-04`)
3. **Immutable Verification:** ตัวตรวจ (Verifier) อ่าน `canon_version`, `digest_alg`, `sig_alg` แบบไดนามิก และ **ห้ามรัน NFKC หรือ Thai normalizer ซ้ำหลังลงนาม** เพราะการทดสอบยืนยันว่า NFC เพียงอย่างเดียวยุบรวมไบต์ภาษาไทยที่แสดงผลเหมือนกันไม่ได้ (`DR-V23-C2-04`)
4. **Archival Renewal & Migration (PQC-ERS):** ต่ออายุหลักฐานแบบแยกไฟล์ด้วย RFC 4998/6283 (ERS/XMLERS) และประเมินอายุอัลกอริทึมตาม RFC 5698 (DSSC) แทนการเซ็นทับเอกสารเดิม โดยยิง RFC 3161 TSA แบบ batch (กรณี 240,000 ฉบับ แบ่ง batch ละ 1,000 ฉบับ ลดคำขอ TSA จาก 240,000 เหลือราว 240 ครั้ง และเลี่ยงภาระ token ~5.3 KB/ฉบับ) และผูก `prior_chain_hash == SHA3-256(canonicalJSON(prev))` ตามแนวคิด `wathiqa-pqc-ers` โดยหลักฐานรุ่นเก่า (`wire_v < 3`) ต้องรายงานเป็น `LEGACY_UNAUTHENTICATED` และห้ามยกระดับความน่าเชื่อถือโดยเงียบ (`DR-V23-C2-04`)

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด (Checklist & Guardrails)

### 3.1 เกณฑ์ตรวจรับเชิงปฏิบัติ (Pass/Fail Gates)

ก่อนนำ C2 Rule Engine และระบบซองใบเสร็จ JCS ขึ้นใช้งานจริง ต้องผ่านการทดสอบทั้ง 3 หมวดต่อไปนี้ครบถ้วน (`DR-V23-C2-04`):

*   **Bi-Temporal & Expiration:** `c2_tax_rules` ปฏิเสธช่วงทับซ้อนและช่วงว่างระดับฐานข้อมูล; การจำลอง query `as_of_knowledge_at` ก่อน 24 ส.ค. 2569 คืนค่าเดิมได้ตรงทุกฟิลด์; `evaluation_date = 2027-10-01` คืน `rule_expired` แบบ fail-closed; ชุดกฎผ่าน DMN `U`/`A` (`DR-V23-C2-04`)
*   **Decimal & Drift Parity:** Static analysis ยืนยันไร้ float/double; ผ่านเคสทดสอบ `1.005`, `0.1+0.2`, `100.5*0.07`, `2.675`, ชุด 100 รายการทั้ง 5 กรณี (ดริฟต์ $-0.49$ ถึง $+0.50$), tie cases `1.50`/`3.50`, Largest Remainder $100.00 \div 3$, `net + vat == gross` และรองรับความละเอียด `18/5` กับ `18/17` ของ ขมธอ. 3-2569 (`DR-V23-C2-04`)
*   **JCS, Thai Unicode & Migration:** ค่า SHA-256 ของ Canonical JCS ตรงกันทุกบิตอย่างน้อย 2 รันไทม์; ผ่านชุดทดสอบ 4 คู่อักขระไทยโดยตัวตรวจไม่รัน NFKC ซ้ำ; JSON Schema 2020-12 บล็อกฟิลด์แปลกปลอมด้วย `unevaluatedProperties: false` และ parser ปฏิเสธ duplicate keys; Verifier ไม่ silent upgrade หลักฐานเก่าและผูก reference digest กับ XML XAdES ของ ขมธอ. 3-2569 (`DR-V23-C2-04`)

### 3.2 ข้อห้ามเด็ดขาด (Guardrails)

การละเมิดข้อห้ามด้านกฎหมายและรหัสวิทยาต่อไปนี้ถือเป็นข้อบกพร่องร้ายแรงและห้ามปล่อยผ่านสู่รุ่นผลิตโดยเด็ดขาด (`DR-V23-C2-04`):

*   **ห้ามใช้ JCS JSON แทน XML XAdES ยื่นกรมสรรพากร:** ยังไม่มีประกาศทางการรับรอง JSON+JCS แทน XML XAdES ตาม e-Tax Invoice & e-Receipt (`DR-V23-C2-04`)
*   **ห้ามใช้ `binary64` (float/double) และห้าม Hardcode อัตราภาษี:** ห้ามเก็บเงินตราเป็น JSON float ห้ามสืบทอดอัตรา 7% ข้ามวันหมดอายุโดยไม่มีกฎหมายรองรับ และห้ามนำกฎยกเว้นเศษของบาทใน พ.ร.ฎ. ฉบับที่ 10 ม.5 (สำหรับการนำเข้า/ชำระภาษี) มาปัดยอด VAT ขายบนใบกำกับภาษีเป็นบาทเต็ม (`DR-V23-C2-04`)
*   **ห้าม Normalize ข้อความหลังลงนามและห้าม Re-Sign ทับเอกสารเดิม:** ห้ามรัน NFKC/Thai normalizer ใน Verifier และห้ามเซ็นทับใบเสร็จต้นฉบับเมื่อต่ออายุหรือสลับอัลกอริทึม PQC (`DR-V23-C2-04`)

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป ([Information Gap] / [UNVERIFIED — DROP])

ก่อนเปิดใช้งานจริงในระบบผลิต ต้องดำเนินการตรวจสอบเอกสารปฐมภูมิเพื่อปิดช่องว่างข้อมูล 7 รายการต่อไปนี้ (`DR-V23-C2-04`):

*   **[Information Gap] เนื้อหาเต็ม ขมธอ. 3-2569 เวอร์ชัน 2.1:** ขาด field-by-field changelog, กฎปัดเศษ, สเปก `RoundingAmount`/`TaxTotalAmount`/`LineTotalAmount`, ไฟล์ XSD/Schematron, สเปกเทคนิค XAdES และระยะเวลาเก็บรักษาในตัวมาตรฐาน (รวมถึงประเด็น `Amount` `minInclusive: 0` กับใบลดหนี้ยอดลบเทียบ EN 16931)
*   **[Information Gap] ข้อความเต็มข้อ 10 คำสั่ง ป. 86/2542 และข้อหารือ RD:** อ่านได้เฉพาะส่วนทศนิยม $< 5$ และ VAT สูงกว่าคำนวณ ขาดข้อความเต็มกรณี $\ge 5$, ขอบเขต tolerance, เกณฑ์ `line_item` vs `invoice_total` และคำวินิจฉัยเต็ม กค 0811/2548, กค 0811/6268
*   **[Information Gap] ราชกิจจานุเบกษาฉบับเต็ม พ.ร.ฎ. (ฉบับที่ 807) พ.ศ. 2569:** ขาดตัวบทเต็มเพื่อยืนยันอัตราตัวเลขและบทเฉพาะกาล (Grandfathering) สำหรับสัญญาหรือมัดจำข้ามปีหลัง 30 ก.ย. 2570
*   **[Information Gap] ข้อความแก้และ Test Vectors ของ RFC 8785 Erratum 7920:** ยืนยันสถานะ Verified (15 พ.ค. 2024) ต่อ Section 5 แต่ยังขาดเนื้อหาคำแก้จริงและชุดทดสอบทางการครบถ้วน
*   **[Information Gap] มาตรฐาน RFC กลางสำหรับ Decimal Wrapper Object:** ยังไม่มี IETF RFC กำหนดโครงสร้าง Decimal object ใน JCS จึงเป็นข้อตกลงระดับแอปพลิเคชันที่ต้องคุมด้วย JSON Schema 2020-12 และ `canon_version`
*   **[Information Gap] การรับรองกฎหมายไทยต่อ JSON+JCS และแผน PQC ไทย:** ยังไม่พบประกาศทางการให้ใช้ JCS JSON แทน XML XAdES และยังไม่มีกรอบเวลา PQC (ML-DSA/SLH-DSA) ของ Thai TSA/CA
*   **[UNVERIFIED — DROP] สถานะ Formal Specification ของ OMG DMN 1.6:** หน้าทางการ OMG พบเพียง DMN 1.5 (ส.ค. 2024) และ DMN 1.6 Beta1 (ก.ย. 2024) ส่วนคำกล่าวอ้าง DMN 1.6 ปี 2026 มาจากเอกสารผู้ขายจึงห้ามอ้างอิง schema 1.6 จนกว่าจะตรวจหน้าทางการ OMG
