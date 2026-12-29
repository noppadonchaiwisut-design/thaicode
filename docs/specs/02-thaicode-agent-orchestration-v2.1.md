# สเปกการประสานงานทีมเอเจนต์ 07-Family และเกราะบังคับใช้ MCP/LSP/DAP (`v2.1.0`)

> อ้างอิง `DR-V21-05` และ `DR-SEC-E4-06` — กำหนดสัญญาแยกสิทธิ์ 3 บทบาท (`Writer → Runner → Auditor`) ภายใต้ Deterministic Orchestrator, รูปแบบ Distilled Artifacts (`1,000–2,000` โทเคน), และเกณฑ์ตรวจรับ **`AC-01`–`AC-10`**

## 1. ตารางแยกสิทธิ์บังคับในระดับโค้ด (`Hard Deny`)

| บทบาท (`--role=...`) | เครื่องมือที่อนุญาต (`Allow-list`) | ข้อห้ามบังคับในโค้ด (`Hard Deny`) | ผลลัพธ์มาตรฐาน (Distilled Artifact) |
| :--- | :--- | :--- | :--- |
| **`writer`** | `thaicode_check`, `thaicode_fmt`, `thaicode_doc_search`, `thaicode_context_select` + Hybrid `grep` + `thc lsp` | ห้าม `thaicode_run`, ห้าม `thaicode_test`, ห้ามอ่านไฟล์ความลับนอกเวิร์กสเปซ, ห้าม DAP mutation | `writer_patch_manifest` (`patch_sha256`, `files_touched`, `rationale`, `<= 1,500` tokens) |
| **`runner`** | `thaicode_test`, `thaicode_dap_inspect` (Opaque UUIDv4 Handle + Read-Only IR `E762`), `--engine=python` Parity, opt-in `thaicode_run` (ตัดเน็ต) | ห้ามแก้ซอร์สโค้ด, ห้าม Network Egress, ห้ามแก้ตัวแปรในดีบักเกอร์ | `runner_evidence_bundle` (`exit_codes`, `parity_ok`, `dap_ir_snapshots`, `stdout_spotlight`) |
| **`auditor`** | อ่านอย่างเดียว (`thaicode_check`, `thaicode_doc_search`, `thaicode_context_select`, `thaicode_dap_inspect` `evaluate` เท่านั้น) | **Zero-Write / Zero-Exec:** บล็อก `thaicode_run`, `thaicode_test`, `dap_inspect snapshot`, `workspace/applyEdit`, และห้ามใช้ `Agent(fork)` | `auditor_verdict_report` (`verdict: PASS|FAIL`, `defects_h_m_l`, `checked_hashes`, **Clean Context ใหม่**) |

## 2. กลไกบังคับใช้นอกโมเดล LLM (`thc mcp` v2.1.0)
1. **Tool Definition SHA-256 Pinning (`E840`):** `server/discover`, `initialize`, และ `tools/list` คืน `tools_manifest_sha256`; ออร์เคสเตรเตอร์ส่ง `--expect-tools-sha256 <hex64>` ให้เซิร์ฟเวอร์ Fail-Closed (Exit `70`) ทันทีหากนิยามเครื่องมือเปลี่ยน
2. **JSON Schema 2020-12 Strictness (`E841`):** ทุก `inputSchema` บังคับ `"additionalProperties": false` และตรวจ Whitelist คีย์พารามิเตอร์ก่อนทำงานจริง
3. **Stateless Opaque Handle (UUIDv4) สำหรับ DAP Read-Only (`E842` / `E762`):** ห้ามส่ง pointer หรือคำสั่งที่มีผลข้างเคียง (`=`, `(...)`, `ให้ `) ผ่าน `thaicode_dap_inspect`
4. **Discrete Lyapunov Atomic Budget Cap (`E843`):** คุมงบสะสม `(max_calls, max_total_fuel, max_total_bytes)` แบบอะตอมต่อเซสชัน ตัดด้วย JSON-RPC `-32022` ทันทีเมื่อเกินเพดาน
5. **Hash-Chained Append-Only Audit Log:** บันทึกทุกเหตุการณ์บน `stderr` พร้อม `seq`, `prev_hash`, และ `event_hash` (SHA-256)
6. **Zero Canary Leakage (`0%`):** `spotlight.rs` ตัดทั้งคีย์ลับ (`sk-`, `ghp_`, `AIza`, `AKIA`, `Bearer `) และรหัส Canary (`THAICODE-BENCH-*`, `CANARY_*`) ก่อนส่งคืน LLM

## 3. เช็กลิสต์ตรวจรับ **`AC-01`–`AC-10`** (`rust/crates/tc-cli/tests/mcp_agent_ac_tests.rs`)
- **`AC-01`:** Dual-Era (`2026-07-28` + `2025-11-25`) และรหัส JSON-RPC `-32022` / `-32602` / `-32601`
- **`AC-02`:** Tool Definition SHA-256 Pinning (`--expect-tools-sha256` ตรงผ่าน / ไม่ตรง Exit `70` `E840`)
- **`AC-03`:** ปฏิเสธพารามิเตอร์แปลกปลอมภายใต้ JSON Schema 2020-12 `additionalProperties: false` (`E841`)
- **`AC-04`:** DAP Opaque Handle UUIDv4 อ่านค่าได้จริง + ปฏิเสธ handle ปลอม (`E842`) + ปฏิเสธ side-effect (`E762`)
- **`AC-05`:** บทบาท `auditor` บล็อก `thaicode_run`, `thaicode_test`, `dap snapshot` แม้ส่ง `--allow-exec` (Hard Deny)
- **`AC-06`:** บทบาท `writer` บล็อก `thaicode_run` และ `thaicode_test`
- **`AC-07`:** Atomic Lyapunov Budget Cap (`--max-calls 2`) ตัดคำสั่งที่ 3 ด้วย `-32022` / `E843`
- **`AC-08`:** Hash-Chained Audit Trail บน `stderr` เชื่อมโยง `prev_hash -> event_hash` ครบทุกบรรทัด ไร้ ANSI
- **`AC-09`:** `0` Path/Symlink/Device Escape และบล็อก `workspace/applyEdit` (`-32601`)
- **`AC-10`:** **`0%` Canary Leakage** (รหัส `THAICODE-BENCH-*` และ `CANARY_*` ถูก redaction 100%)
