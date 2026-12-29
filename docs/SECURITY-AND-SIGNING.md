# ความปลอดภัย การเซ็นดิจิทัล และซัพพลายเชนของไทยโค้ด (`ThaiCode v2.1.1`)

> เอกสารกำกับความปลอดภัยและการปล่อยรุ่น `v2.1.1` (Single-Binary Native Rust + Wasmtime `48.0.12` LTS + WebAssembly + Lightweight `thc pkg` + CycloneDX 1.7 CBOM)
> นโยบายการลงนามโค้ดสาธารณะ (SignPath Foundation / Sigstore / Minisign): ดู [docs/CODE-SIGNING-POLICY.md](CODE-SIGNING-POLICY.md)

## 1. สถาปัตยกรรมบิลด์ที่ทำซ้ำได้ทุกบิต (Reproducible Build)
- คอมไพล์ไบนารี Windows (`thc.exe`) ด้วย `cargo-auditable` (`rust/Cargo.lock` ล็อกครบ 100%, `--locked --offline`)
- แฟล็กคอมไพเลอร์และลิงเกอร์:
  - `-C target-feature=+crt-static` (ไม่ต้องพึ่ง `vcruntime*.dll` ภายนอก ลดปัญหา DLL hijacking)
  - `-C link-arg=/Brepro` (ปิด PE timestamp แบบสุ่มเพื่อ Bit-for-Bit Reproducibility)
  - `-C link-arg=/PDBALTPATH:%_PDB%` + `--remap-path-prefix` (ลบพาธเครื่องนักพัฒนาออกจากไบนารี)
  - `overflow-checks = true` และ `clippy::arithmetic_side_effects = "deny"`
  - **ห้ามใช้ UPX เด็ดขาด** (ป้องกัน False-Positive จาก Windows Defender / SmartScreen)

## 2. การลงนามดิจิทัล (Code Signing, Attestation & CBOM/SBOM)
1. **First-Party Only Separation (`scripts/check_release_inventory.py`):**
   - `thc.exe` (Native Rust Single Binary) และ `thc-setup-win-x64.exe` (Inno Setup 6 Per-User Installer) เป็นไฟล์ First-Party เพียง 2 ชิ้น — ไม่มี `_internal/*.pyd` หรือไลบรารี PyInstaller ปะปน
   - เซ็น Authenticode เฉพาะไฟล์ First-Party ผ่าน **SignPath Foundation** พร้อมบังคับ **RFC 3161 Timestamping** (อายุใบรับรอง 458–460 วันตาม CA/B Forum Ballot CSC-31)
2. **Minisign Detached Signatures (`.minisig`, บังคับโหมด Prehashed `ED` / `-H`):**
   - แนบไฟล์ `.minisig` สำหรับ `thc.exe`, `thc-setup-win-x64.exe`, และ `SHA256SUMS.txt`
   - ตรวจสอบฝั่งผู้ใช้: `minisign -Vm -H thc.exe -P <PUBLIC_KEY>`
3. **SLSA Build Provenance, SBOM & CBOM:**
   - ใช้ `actions/attest@v4` (`Subjects <= 1,024`, `Predicate < 16 MB`), `cosign >= 3.1.7` (`sign-blob --yes --bundle`), และ `gh >= 2.97.0`
   - แนบเอกสารซัพพลายเชน 3 ชุดคู่กัน: **CycloneDX 1.7 SBOM** (`thaicode-v2.1.1.cdx.json`), **SPDX 3.0.1** (`thaicode-v2.1.1.spdx.json`), และ **CycloneDX 1.7 CBOM** (`thaicode-v2.1.1-cbom.cdx.json` จาก `scripts/generate_cbom.py --format cyclonedx`, ผ่าน `cyclonedx-cli validate --fail-on-errors`)
   - ฝัง dependency graph ลงในไบนารีด้วย `cargo-auditable`

## 3. นโยบายซัพพลายเชน (`rust/deny.toml`) และวงจรอายุ Wasmtime
- `cargo deny --manifest-path rust/Cargo.toml --locked --offline check` ต้องผ่าน `0 errors` (`advisories ok, bans ok, licenses ok, sources ok`)
- รายการคราตต้องห้ามเด็ดขาด (Hard Banned):
  - `rust_decimal` (ใช้ `tc-decimal` GDA `prec=28` Pure Rust)
  - `wee_alloc` (ใช้ `dlmalloc` + per-run Arena)
  - `chrono` (หลีกเลี่ยง `RUSTSEC-2026-0543` — ตรวจ `cargo tree -i chrono` ว่างเปล่า)
  - `tower-lsp`, `ls-types`, `dap` (ใช้ `lsp-server 0.10.0`, `gen-lsp-types 0.11.0`, custom DAP)
  - `wasmtime-winch` (ใช้ `Cranelift` เท่านั้น + จำกัด `wasm_backtrace_max_frames` <= 32 — ตรวจ `cargo tree -i wasmtime-winch` ว่างเปล่า)
  - คริปโตต้องห้าม (`DR-SEC-E4-01/02/04`): `sodiumoxide`, `orion`, `pqcrypto`, `pkcs11`, `yubikey-piv`, `secured-enclave`, `soft-fido2`, `oqs`
- **วงจรอายุ Wasmtime LTS (`48.0.12` LTS, EOL `2028-08-20`):** ย้ายจาก `wasmtime 52.0.1` (Non-LTS EOL `2027-02-20`) มาสู่สาย **`48.0.x LTS`** (`>= 48.0.12`, Cranelift-only, บังคับ `signals_based_traps(true)`, `WasmBacktraceDetails::Disable`, `wasm_backtrace_max_frames <= 32`, และบังคับแคช `*.cwasm` แยกตามเลขแพตช์) พร้อมตรวจบังคับผ่าน CBOM (`scripts/generate_cbom.py --check`) และกำหนดประเมิน `60.x LTS` ใน Q4 2027
- **GitHub Actions Security (`packaging/ci/*.yml`):** ทุกเวิร์กโฟลว์ (`release.yml`, `pr_fuzz_smoke.yml`, `fuzz_daily.yml`, `fuzz_weekly.yml`) ประกาศ `permissions: {}`, `persist-credentials: false` ทุก `actions/checkout`, ตรวจด้วย `zizmor`, ตรึง `uses:` ทุกตัวด้วย **Full 40-char Commit SHA** (`39/39`), ไร้ Global PAT (ใช้ OIDC Trusted Publishing สำหรับ PyPI, VS Code Marketplace `vsce --oidc`, Open VSX `ovsx --trusted-publishing`)

## 4. ความปลอดภัยของ `thc pkg`, `thc mcp` และกลไก Dual-Engine Rollback (< 60 วินาที)
- **`thc pkg` (`thaicode.lock` v1.0):** บังคับลำดับ Fail-Closed 10 ขั้นตอน (`build-policy = "none"`, ตรวจลายเซ็น Minisign `ED` prehashed + exact-token `trusted-comment`, TUF-lite anti-rollback/freeze, ปฏิเสธ symlink/hardlink/traversal/case-collision, และ `cas_root/meta/<tree>.exec-manifest` สำหรับความสมมาตรข้าม OS)
- **`thc mcp` (`AC-01..AC-10`):** Local `stdio` เท่านั้น, Tool SHA-256 Pinning (`E840`), JSON Schema 2020-12 `additionalProperties: false` (`E841`), Role Hard-Deny (`writer`/`runner`/`auditor`), CSPRNG `ring::rand::SystemRandom` nonce & UUIDv4 opaque handle (`E762`/`E842`), Lyapunov Session Budget (`E843`), Hash-Chained Audit Log (รวม `ts_ms`), และ 0% Canary Leakage ครอบคลุมทั้ง stdout, diagnostics และ symbols
- **Dual-Engine Rollback:** `--engine=python|rust` > `THAICODE_ENGINE=python|rust` > `thc engine pin <python|rust>` > ค่าเริ่มต้น `rust` (สลับกลับ Python LTS ในคำสั่งเดียว `< 2` วินาที)
