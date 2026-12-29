# Zero-Knowledge Proofs, ตัวตนดิจิทัล W3C DID/VC 2.0, ลายเซ็นดิจิทัลไทย ETDA/PKI และการคำนวณลับร่วมกัน FROST/MPC/FHE (E5)

คู่มือปฏิบัติการฉบับย่อสำหรับ AI Agent เพื่อกำหนดกรอบสถาปัตยกรรมและเกณฑ์ตรวจรับระบบความมั่นคงปลอดภัยขั้นสูงใน ThaiCode ตั้งแต่ระยะสั้น (v2.2+) จนถึงงานวิจัยระยะยาว (v4.0+) โดยกลั่นเฉพาะข้อเท็จจริง เกณฑ์ตัวเลข และข้อจำกัดที่ตรวจสอบได้จากเอกสารวิจัยชุด E5 ทั้ง 4 ฉบับ

## 1. กฎเหล็กและค่าพารามิเตอร์มาตรฐาน (Hard Rules & Standard Parameters)

การออกแบบระบบพิสูจน์แบบไม่เปิดเผยข้อมูล (Zero-Knowledge Proofs: ZKP) ตัวตนดิจิทัล (Digital Identity) ลายเซ็นดิจิทัลตามกฎหมายไทย (Legal Digital Signatures) และการคำนวณลับร่วมกัน (Privacy-Enhancing Computation) ต้องยึดค่าพารามิเตอร์และเกณฑ์มาตรฐานที่ยืนยันแล้วในแต่ละสายงานดังต่อไปนี้

### 1.1 Zero-Knowledge Proofs (SNARK / STARK / zkVM & Browser WASM)

ข้อจำกัดหลักของงานพิสูจน์ความถูกต้องแบบไม่เปิดเผยข้อมูลอยู่ที่การแลกเปลี่ยนระหว่างภาระคำนวณฝั่งผู้พิสูจน์ (Prover Overhead) ขนาดหลักฐาน (Proof Size) และเพดานหน่วยความจำบนเว็บเบราว์เซอร์ (`DR-SEC-E5-07`):

* **Client-Side (Browser & Mobile):** ใช้ **Noir + ACIR + Barretenberg (`bb.js` / UltraHonk)** หรือ **Mopro** บนมือถือ; รายงาน `zkFOCIL` (BLS12-381) มีขนาดพิสูจน์ 3,456 B, สร้าง 22,074 ms, ตรวจ 9.8–64.9 ms; ชุด BB บน BN254 (KZG 434 ms / 6,688 B; IPA 1,314 ms / 7,744 B); โหมด Multi-thread ต้องตั้ง Header `COOP`/`COEP` และอิงเส้นโค้งเชิงวงรี (Elliptic Curve) จึง **ไม่ต้านทานควอนตัม**
* **Server-Side zkVM (RV32IM):** **OpenVM v2.x**, **SP1**, และ **RISC Zero v3.1+** ต้องใช้ RAM เซิร์ฟเวอร์ขั้นต่ำ **32 GB** (Jolt ≥ **128 GB**); ตัวพิสูจน์ (Prover) ยังไม่พร้อมรันในเบราว์เซอร์ แต่ตัวตรวจสอบ (Verifier) คอมไพล์เป็น WASM ได้
* **WebAssembly Memory64:** ขยายเพดานเบราว์เซอร์จาก 4 GB เป็น **16 GB** (Baseline ธ.ค. 2026) แต่เพิ่ม Bounds Check ของ Pointer 64 บิตทำให้คำสั่ง Load/Store ช้าลง จึงควรเปิดใช้เฉพาะเมื่อเกิน 4 GB จริง
* **กับดัก STARK-to-SNARK Wrapping:** การห่อ STARK ด้วย Groth16/KZG ดึง Trusted Setup กลับมา (`ppot_0080_23.ptau`), ลดความต้านทานควอนตัม (BN254, เป้าหมาย on-chain **96-bit**) และเพิ่มจุดอ่อน Precompile (`CVE-2026-46669` ใน OpenVM, Plonky2 ค่าเริ่มต้น ~95-bit ต่ำกว่าเป้า 100-bit)

### 1.2 ตัวตนดิจิทัล (W3C DID / VC 2.0 / SD-JWT / mDL & ระบบไทย)

มาตรฐานตัวตนดิจิทัลสากลและกรอบกำกับดูแลของไทยแบ่งแยกชัดเจนระหว่างข้อกำหนดที่ประกาศใช้จริงแล้วกับมาตรฐานที่ยังอยู่ในสถานะร่าง (`DR-SEC-E5-08`):

* **มาตรฐานหลักที่เสถียร:** **W3C VCDM 2.0** และ **Bitstring Status List v1.0** (ขั้นต่ำ 131,072 บิต / 16 KB, บีบอัด GZIP >90%) เป็น Recommendation (15 พ.ค. 2025), **VC-JOSE-COSE** ปรับปรุง 13 ต.ค. 2026, **SD-JWT** เป็น **RFC 9901** (พ.ย. 2025), **OpenID4VP/VCI 1.0 + HAIP 1.0** เปิด Self-Certification (7 ส.ค. 2026), และ **ISO/IEC 18013-7:2025** (mDL Online)
* **มาตรฐานสถานะร่าง:** `draft-ietf-oauth-sd-jwt-vc-28`, W3C Data Integrity **BBS Cryptosuites v1.0** (CRD 16 ธ.ค. 2026), และ IETF Token Status List (`-22`, RFC Ed Queue)
* **กรอบไทย & PDPA:** **มสพร. 19-2569** เสนอใช้ SD-JWT (`_sd` SHA-256, Ed25519) คู่ `did:web` และ Status List; โครงการ **ETDA 690401** (10 ล้านบาท, 2026–2032) ศึกษา VC/mDL; **ThaID** ใช้ OAuth 2.0/OIDC (ต้องขออนุญาตอธิบดีกรมการปกครอง); **NDID** เป็น Federated RP–IdP–AS; โทษปรับ พ.ร.ฎ. Digital ID (ขมธอ. 18–20-2566) สูงสุด **300,000 บาท + วันละ 10,000 บาท**; ประกาศ **PDPA 2569** กำหนดยืนยัน DSAR **15 วัน** ส่งมอบ **30 วัน** เก็บประวัติ **≥2 ปี** และรูปถ่ายใบหน้าที่แปลงเป็น Face Template เข้าข่ายข้อมูลชีวภาพอ่อนไหว (ม. 26) ต้องขอความยินยอมชัดแจ้ง (Explicit Consent)

### 1.3 ลายเซ็นดิจิทัลตามกฎหมายไทย (พ.ร.บ. ธุรกรรมฯ / ETDA / PKI / LTV)

ระบบลงนามเอกสารธุรกิจและใบกำกับภาษีอิเล็กทรอนิกส์ต้องรองรับหลายโปรไฟล์ตามข้อกำหนดทางกฎหมายและโครงสร้างกุญแจสาธารณะ (`DR-SEC-E5-09`):

* **ระดับกฎหมายไทย:** พ.ร.บ. ธุรกรรมทางอิเล็กทรอนิกส์ **มาตรา 9** (ลายมือชื่อทั่วไป), **มาตรา 26** (ลายมือชื่อที่เชื่อถือได้ 4 องค์ประกอบ: ผูกเจ้าของเดียว ควบคุมแต่ผู้เดียว ตรวจพบการแก้ลายเซ็น และตรวจพบการแก้ข้อความ), และ **มาตรา 28** (หน้าที่ผู้ให้บริการออกใบรับรอง: CA)
* **เกณฑ์ Thailand NRCA SubCA:** นิติบุคคลจดทะเบียนในไทย ทุนชำระแล้ว **≥5 ล้านบาท** ประกันวิชาชีพ **≥10 ล้านบาท** ทำ Key Ceremony **≤90 วัน** และรับ **WebTrust Seal ≤180 วัน**
* **โปรไฟล์เอกสารและการจัดเก็บระยะยาว (LTV):** **XAdES** (Enveloped XML-DSig, ขมธอ. 3-2560 / 3-2569 v2.1, คู่มือสรรพากร 2567 ใช้ **SHA-512**) สำหรับนำส่ง e-Tax ภายในวันที่ 15 ของเดือนถัดไป (เก็บ **5–7 ปี**); **e-Tax by Email** (รายได้ ≤**30 ล้านบาท/ปี**) ใช้ **PDF/A-3** + Time Stamp ของ ETDA; **PAdES B-B → B-LTA** (ETSI EN 319 142-1 V1.3.1, พ.ย. 2026) ใช้ `/ETSI.CAdES.detached` ฝัง `/DSS` และ DocTimeStamp; **CAdES** (EN 319 122-1 / CMS RFC 5652); **RFC 3161** (RFC 5816) + **ขมธอ. 33-2566**; ต้องฝัง OCSP/Partitioned CRL (~9.5 MB ใน DigiCert) ทันที; **ETSI TS 119 312 V2.1.1/V2.2.1** เพิ่ม ML-DSA/SLH-DSA และเลิกแนะนำ RSA <3,000 บิตหลังปี 2026

### 1.4 การคำนวณลับร่วมกัน (FROST / MPC / FHE / TEE)

ความพร้อมใช้งานจริง (Technology Readiness Level: TRL) ของเทคโนโลยีประมวลผลข้อมูลลับในระบบนิเวศ Rust แตกต่างกันอย่างมีนัยสำคัญระหว่างการลงนามแบบเกณฑ์แบ่งส่วนกับ FHE และ MPC (`DR-SEC-E5-10`):

* **FROST (RFC 9591):** มาตรฐาน Schnorr/Ed25519 (TRL **7–8**) สื่อสาร 2 รอบ (`Ne=32`, `Ns=32` B); Crate `frost-ed25519` v3.0.0 ขนาด **428 SLoC / 46.6 KiB** (TRL **6–7**, NCC Group ตรวจเฉพาะ v0.6.0, ไม่มี DKG ในตัว)
* **Threshold ECDSA:** `silence-laboratories/dkls23` (`sl-dkls23`, TRL **6–7**, Trail of Bits ตรวจ commit ก.พ. 2024, แต่ non-constant coeffs ไม่ zeroize และ `PreSign` เป็น `Copy`); `cggmp24` พบช่องโหว่ `RUSTSEC-2025-0128` (presignature + HD derivation เหลือ **85 บิต**); **Threshold PQC** (Mithril / Rambaud et al.) อยู่ระดับวิจัย TRL **3–4** (~8 ฝ่าย)
* **FHE (`TFHE-rs` v1.0–v1.7):** CPU API (TRL **6–7**, 128-bit security) อ้างอิง AWS hpc8a (768 GB RAM, หาร `FheUint64` **5.5 s**); GPU/HPU (TRL **5–6**, 8×H100 ทำ 1,040 ERC-7984/s, add **21.7 ms**)
* **MPC & Hardware TEE:** **MP-SPDZ** (TRL **6**, Python ไม่ใช่ Rust); `mpz` (TRL **4–5**, เฉพาะ TLSNotary ห้ามใช้ผลิต); **Intel TDX / AMD SEV-SNP** (TRL **8–9**, TDX overhead เฉลี่ย **28.6%**, ระวังการโจมตี **BadRAM** DDR4 ต้นทุน 7 ดอลลาร์สหรัฐ)

## 2. ตารางตัดสินใจสถาปัตยกรรม: พร้อมใช้ระยะสั้น (v2.2+) เทียบ งานวิจัยระยะยาว (v4.0+)

เพื่อให้ทีมวิศวกรรมจัดลำดับความสำคัญได้ถูกต้องโดยไม่นำเทคโนโลยีที่ยังขาด Security Audit หรือมาตรฐานที่ยังไม่นิ่งขึ้นระบบผลิต ตารางตัดสินใจด้านล่างจำแนกสถาปัตยกรรมทั้ง 4 สายออกเป็นระยะสั้น (v2.2+ Production / Controlled Pilot) และระยะยาว (v4.0+ R&D)

| สายงาน | พร้อมใช้จริงระยะสั้น (v2.2+ Production / Controlled Pilot) | เก็บเป็นงานวิจัยระยะยาว (v4.0+ R&D) | เหตุผลและเงื่อนไขการเชื่อมต่อใน ThaiCode | แหล่งอ้างอิง |
| :--- | :--- | :--- | :--- | :--- |
| **Zero-Knowledge Proofs (ZKP)** | **Client:** Noir + ACIR + `@aztec/bb.js` (UltraHonk) / Mopro; **Server:** OpenVM v2.0/v2.1 (Core STARK/SWIRL ไม่ห่อ KZG เมื่อตรวจ Off-chain), SP1, RISC Zero v3.1+ | **PQ Client:** Binius64, Stwo (Circle STARKs + WebGPU), Spartan-WHIR, Provekit; **ไม่พร้อมผลิต:** Flock (ไร้ ZK), Jolt (Alpha), Pico (ไร้ Audit), zkWasm | แยก Abstraction Layer เหนือ ACIR เพื่อสลับ Backend ต้านควอนตัมในอนาคต; ปิด `licm` ใน LLVM สำหรับ zkVM | `(DR-SEC-E5-07)` |
| **ตัวตนดิจิทัล (DID / VC)** | **SD-JWT (RFC 9901)** + **SD-JWT VC** ผ่าน OpenID4VP/VCI 1.0 + HAIP 1.0; `did:web` (Issuer) + `did:key`/`did:jwk` (Holder); **Bitstring Status List v1.0** / TSL; เชื่อม **ThaID/NDID** แบบ OIDC | **Unlinkable ZKP & mDL:** Data Integrity BBS v1.0 / JWP Modular BBS (รอเป็น Rec/RFC), SD-JWT ZK Policy, AnonCreds v2.0 (`credx`), `did:webvh`, ISO 18013-5/7 mDL (รอ ETDA 690401) | แยก Adapter ตามเลขร่าง SD-JWT VC (`-15` มสพร. 19-2569 กับ `-28`); ฝั่งตรวจ mDL ห้ามสร้าง Face Template บนเซิร์ฟเวอร์ | `(DR-SEC-E5-08)` |
| **ลายเซ็นดิจิทัลไทย (e-Signature)** | **Hybrid Architecture:** แกน Rust (`x509-parser` v0.18.1, `cms`, `rcgen`) ประสาน **Sidecar / External Service** ที่ผ่านชุดทดสอบ ETDA/สรรพากร สำหรับ **XAdES**, **PDF/A-3**, **PAdES B-LT/LTA** และ **HSM (PKCS#11)** | **Pure Rust & PQC:** เอนจิน XAdES / PDF/A-3 / PAdES / RFC 3161 ที่เขียนด้วย Rust ล้วนและผ่าน Audit อิสระ, การใช้ PQC Hybrid (`ML-DSA` + `ECDSA`) ตาม ETSI TS 119 312 V2.2.1 และ eIDAS 2.0 | ยังไม่มี Pure Rust crate ที่ผ่าน Audit สำหรับ XAdES ไทย, PDF/A-3 หรือ `cryptoki`; Sidecar ช่วยป้องกันเอกสารภาษีถูกปฏิเสธและคุมกุญแจตามมาตรา 26 | `(DR-SEC-E5-09)` |
| **การคำนวณลับ (Confidential Compute)** | **Threshold + TEE Hybrid:** `frost-core`/`frost-ed25519` v3.0.0 หรือ `sl-dkls23` รันในโปรเซสแยกครอบด้วย **Intel TDX / AMD SEV-SNP** หรือ HSM; **TFHE-rs CPU** เฉพาะ Batch/Async PoC | **MPC & Threshold PQC:** General-purpose Rust MPC, `mpz` (TLSNotary เท่านั้น), Threshold ML-DSA (Mithril / Rambaud et al.), ChillDKG (รอ Audit), FHE Real-time บน 8×H100 / V80 | การวางโหนด FROST/DKLs23 บน Intel TDX ปิดจุดอ่อนที่ Rust ไม่รับประกัน Zeroize บน Stack/Register และกัน Single-Node Memory Leak | `(DR-SEC-E5-10)` |

## 3. เช็กลิสต์ตรวจรับก่อนส่งมอบและข้อห้ามเด็ดขาด (Acceptance Checklist & Guardrails)

ก่อนนำคอมโพเนนต์ในสาย E5 ขึ้นใช้งานจริงในระบบผลิตหรือ Controlled Pilot ทีมพัฒนาและ AI Agent ต้องผ่านเกณฑ์ตรวจรับและยึดข้อห้ามเชิงสถาปัตยกรรมต่อไปนี้โดยไม่มีข้อยกเว้น

### 3.1 เกณฑ์ตรวจรับก่อนส่งมอบ (Acceptance Checklist)

รายการตรวจสอบต่อไปนี้ต้องได้รับการยืนยันด้วยชุดทดสอบอัตโนมัติ รายงาน Audit หรือเอกสารกำกับดูแลก่อนเปิดใช้งานจริง:

1. **ZKP & Browser Constraints:** ยืนยัน Header `COOP`/`COEP` สำหรับ `bb.js` Multi-thread พร้อมโหมด Single-thread สำรอง; ปิด STARK-to-SNARK Groth16 Wrapper บน Server zkVM เมื่อตรวจ Off-chain เพื่อรักษาคุณสมบัติ Post-Quantum และไร้ Trusted Setup `(DR-SEC-E5-07)`
2. **Digital Identity & PDPA Compliance:** ผ่านชุดทดสอบ OIDF Self-Certification (OpenID4VP 1.0 + HAIP 1.0); บังคับ Whitelist `alg`/`_sd_alg`; จัดการสถานะเพิกถอน `Unknown` แบบ **Fail-Closed** (ปฏิเสธหรือ Escalate ทันที); เก็บ Audit Log ไร้ PII ดิบ ≥2 ปี และจัดทำ DPIA/RoPA รวมถึง DPA กับผู้ให้บริการแคชในประเทศ `(DR-SEC-E5-08)`
3. **Thai e-Signature & LTV Readiness:** ผ่านการตรวจไฟล์ XAdES และ PDF/A-3 กับ Sandbox/เครื่องมือตรวจของ ETDA และกรมสรรพากร; ฝังหลักฐานเพิกถอน (OCSP/Partitioned CRL) และ RFC 3161 Timestamp ลงเอกสาร (`/DSS` สำหรับ PAdES B-LT/LTA) ทันที ณ เวลาลงนามเพื่อรองรับอายุ 5–7 ปี `(DR-SEC-E5-09)`
4. **FROST/MPC/FHE Operational Safety:** ล็อกวงจรชีวิต Pre-signature ใน DKLs23 แบบ Atomic (`Generated` → `Available` → `Consumed` → `Destroyed`); ผูก `session_id` กับ Message Hash และทำ Message Verification เป็น Trait ตาม Audit ของ Least Authority บน FROST; ล็อก `Cargo.lock` และสแกนด้วย `cargo-audit` + `cargo cryptaudit` `(DR-SEC-E5-08, DR-SEC-E5-10)`

### 3.2 ข้อห้ามเด็ดขาด (Hard Guardrails)

ข้อห้ามต่อไปนี้ถูกกำหนดขึ้นจากช่องโหว่จริงและข้อจำกัดทางกฎหมายที่พบในหลักฐานปี 2024–2026:

* **ห้ามนำต้นแบบ ZKP ที่ยังไม่สมบูรณ์ขึ้น Production:** ห้ามใช้ **Jolt** (Alpha), **Pico** (ไร้ Audit สาธารณะ), **Flock** (ไม่มี Zero-Knowledge) หรือรัน zkVM Prover ในเบราว์เซอร์; และห้ามเปิด **Memory64** โดยไม่จำเป็นเพราะทำให้ Load/Store ช้าลง `(DR-SEC-E5-07)`
* **ห้ามใช้ `did:ion` และห้ามประมวลผลชีวมิติบนเซิร์ฟเวอร์โดยไร้ฐานกฎหมาย:** ห้ามเลือก `did:ion` ในระบบใหม่ (Entra Verified ID ถอดออกแล้ว ธ.ค. 2023 และเสี่ยง PDPA ม. 28–29); ห้ามแปลงภาพถ่ายใบหน้าจาก mDL/Face Check เป็น Face Template บนเซิร์ฟเวอร์โดยไม่มี Explicit Consent, DPIA และทางเลือกที่ไม่ใช่ชีวมิติ (PDPA ม. 26/84) `(DR-SEC-E5-08)`
* **ห้ามเก็บกุญแจลงนามมาตรา 26 ในไฟล์ `.p12`/`.pfx` เปล่าบนดิสก์:** การลงนามที่อ้างอิงมาตรา 26(2) ("ควบคุมแต่ผู้เดียว") ห้ามปล่อยกุญแจไว้ในซอฟต์แวร์ไฟล์เดี่ยวโดยไร้ HSM/Remote Signing; ห้ามใช้ `x509-certificate` v0.25.0 (ไม่ผ่าน Audit/Fuzzing) หรือ `rustls-webpki` เดี่ยวๆ ที่ติด `RUSTSEC-2026-0382` `(DR-SEC-E5-09)`
* **ห้ามใช้ `mpz`, `frostd` หรือ Threshold ML-DSA ในระบบผลิต:** ห้ามนำ `mpz`/`mpz2` (เฉพาะ TLSNotary) และ `frostd` (โค้ดสาธิตมีจุดอ่อนเก็บ secret/ลบ nonce) ขึ้นระบบผลิต; ห้ามทำ HD Derivation บน Presignature ใน `cggmp24` (`RUSTSEC-2025-0128`); และห้ามรัน Threshold Signing นอกโปรเซสแยกหรือไร้ HSM/TEE `(DR-SEC-E5-10)`

## 4. รายการจุดที่ต้นฉบับยังไม่มีข้อสรุป (`[Information Gap]` / `[UNVERIFIED — DROP]`)

ประเด็นต่อไปนี้ยังไม่พบหลักฐานปฐมภูมิยืนยัน ณ เดือนธันวาคม 2026 ห้ามคาดเดาตัวเลข สถานะ Audit หรือข้อกำหนดทางกฎหมายเองในระหว่างออกแบบ และต้องปิดช่องว่างก่อนล็อกสเปกจริง:

* **ZKP (`DR-SEC-E5-07`):** ขาด Benchmark บนเบราว์เซอร์/มือถือภายใต้ Circuit เดียวกันระหว่าง `bb.js`, `Circom/snarkjs`, `Halo2`, `Arkworks`, `Plonky3` และ `Binius64`; ไม่พบข้อมูล IPA ใน `@aztec/bb.js`, Overhead ของการรันตัวแปลภาษาซ้อนใน zkVM, ขนาด/เวลาของ WASM Verifier ใน OpenVM v2.x/SP1/RISC Zero v3.1+, สถานะ Trusted Setup/PQ ของ Jolt (Twist & Shout) และ Audit ของ `zkWasm` กับ `Pico`
* **ตัวตนดิจิทัล (`DR-SEC-E5-08`):** ไม่พบ Security Audit ยุค 2023–2026 ของ `ssi` 0.16.0 (มีเฉพาะ 2022), `ssi-sd-jwt` 0.6.0, `sd-jwt-payload`, `zkryptium` 0.6.0 (ค้าง draft-09), `bbs_plus` 0.25.0, `oid4vc-core` 0.10.0 และ `spruceid/isomdl` (18013-7/BLE/NFC); ขาด Benchmark Rust ล้วนเทียบ SD-JWT vs BBS2023 vs mdoc vs AnonCreds; ยังไม่พบผลการศึกษาฉบับเต็มของ ETDA 690401, แผนรองรับ VC/mDL ของ ThaID/NDID, ประกาศรับรอง Certification โอนข้อมูลข้ามแดนตาม PDPA ม. 28–29 และคำวินิจฉัย สคส. เรื่อง `_sd`/ZKP กับ Anonymization
* **ลายเซ็นดิจิทัลไทย (`DR-SEC-E5-09`):** ไม่พบตัวบทกฎหมายรวมเล่มฉบับกฤษฎีการับรองถ้อยคำล่าสุดของ พ.ร.บ. ธุรกรรมฯ มาตรา 9(2), 26(2)–(4), 28(3)–(6); ไม่พบรายละเอียดตัวเลข/OID ฉบับเต็มของ ขมธอ. 15-2566 v2.0, ขมธอ. 23-2563 ตารางที่ 1, ขมธอ. 33-2566 (clock-skew) และวันบังคับใช้ ขมธอ. 3-2569 v2.1; ไม่พบประกาศสรรพากรปี 2568–2569 เรื่อง e-Tax by Email, รายชื่อ SubCA ของ NRCA ปี 2026, สถานะรีโปฯ `ETDA/etax-xades`/`PdfAConverter` และ Audit ของ `pdf_signer`, `xml-sec` v0.11.0, `cryptoki`
* **FROST/MPC/FHE/TEE (`DR-SEC-E5-10`):** ขาด Benchmark อิสระ (latency ms, RAM, network bytes) ของ `frost-ed25519` v3.0.0, `sl-dkls23`, `cggmp24`, `Mithril`, `MP-SPDZ`, `mpz`, `Concrete` และ `TFHE-rs` v1.4/v1.7 (ตัวเลข TFHE-rs เกือบทั้งหมดมาจากผู้พัฒนา/บทความรอง และขนาด Server Key/Ciphertext ยังไม่เปิดเผยครบ); พบ Audit Gap ใน `frost-ed25519` v3.0.0 (NCC ตรวจเฉพาะ v0.6.0) และ `sl-dkls23` 1.0.1-beta (Trail of Bits ตรวจ commit ก.พ. 2024); ไม่มีหลักฐานยืนยันโปรโตคอล ROAST, Overhead ของ AMD SEV-SNP และ Rust crate พร้อมผลิตสำหรับ Threshold ML-DSA
