# สเปก CLI Contract & Agent Interface (`v1.0`) — ThaiCode (`thc`)

- **รหัสเอกสาร:** `02-thaicode-cli-contract-spec-v1.0`
- **เป้าหมายรุ่นโปรแกรม:** `v0.9.0` (ระยะที่ 1: Pure Python 3.15/3.14) และคงสัญญาเดิมเมื่อสลับไส้ในเป็น Rust Native (`v2.0+`)
- **สถานะ:** ล็อกขอบเขตพร้อมส่งต่อ Antigravity IDE (ด่านที่ 1 — `L2 HITL`)
- **อ้างอิงร่วม:** `00-thaicode-v0.9.0-charter-and-plan.md`, `07-family-thaicode/AGENTS.md (v2.1)`, `project-07-thaicode/AGENTS.md`

---

## 1. โครงสร้างคำสั่งย่อย (Subcommands & Shorthand)

`thc` รองรับ **4 คำสั่งหลัก** และ **Shorthand** สำหรับมือใหม่ ดังนี้:

| คำสั่ง | รูปแบบการใช้งาน | หน้าที่หลัก |
| :--- | :--- | :--- |
| **`thc run`** | `thc run [options] [--] <file.thc \| -> [args...]` | รันไฟล์ `.thc` หรือรับโค้ดจาก `stdin` (`-`) |
| **`thc check`** | `thc check [options] [--] <file.thc \| ->` | ตรวจไวยากรณ์ (Lexer/Parser/Resolver) โดย **ไม่รันโค้ด** |
| **`thc repl`** | `thc repl [options]` | เปิดโหมดโต้ตอบทีละบรรทัด (Interactive REPL) |
| **`thc version`** | `thc version [--json]` | แสดงรุ่นโปรแกรม รุ่นภาษา รุ่นสัญญา CLI และเอนจิน |
| **Shorthand** | `thc [options] <file.thc> [args...]` | แปลเป็น `thc run <file.thc>` อัตโนมัติ เมื่ออาร์กิวเมนต์แรกไม่ตรงชื่อ subcommand หลัก (`run`, `check`, `repl`, `version`, `help`) |

### คำสั่งและแฟล็กที่จองชื่อไว้สำหรับรุ่นถัดไป (Reserved for `v0.9.1` / `v1.0`)
- คำสั่ง: `thc update`, `thc bugreport`
- แฟล็ก: `--sandbox`, `--allow-read`, `--allow-write`, `--allow-net`, `--max-memory-mb`
- *(หากผู้ใช้เรียกใน `v0.9.0` ให้คืน Exit Code `64` พร้อมแจ้งว่ายังไม่เปิดใช้งานในรุ่นนี้)*

---

## 2. แฟล็กมาตรฐาน (Global & Command Flags)

| แฟล็ก | ใช้ได้กับ | พฤติกรรมที่บังคับ |
| :--- | :--- | :--- |
| `--json` | `run`, `check`, `version` | พิมพ์ผลลัพธ์เป็น **JSON 1 ก้อน (UTF-8 No-BOM, ไร้ ANSI)** ออกทาง `stdout` เท่านั้น |
| `--no-input` | `run`, `repl` | ปิดการรอรับค่าจาก `stdin` (เช่น คำสั่ง `รับค่า()`) — หากโค้ดพยายามรับค่า ให้จบด้วย Exit Code `65` (หรือ `66` หากสตรีมปิด) แทนการค้าง |
| `--timeout <sec>` | `run`, `check` | กำหนดเวลาสูงสุดแบบ Wall-Clock (หน่วยวินาที, รองรับทศนิยมเช่น `2.5`) หากเกินกำหนดให้ยุติโปรเซสและคืน Exit Code `124` |
| `--` | `run`, `check` | ตัวคั่นสิ้นสุดแฟล็ก (End-of-Options) อาร์กิวเมนต์ถัดไปทั้งหมดถือเป็นพาธไฟล์/อาร์กิวเมนต์ของสคริปต์ (บังคับใช้เมื่อเอเจนต์เรียกผ่าน `argv` array, `shell=False`) |
| `-` | `run`, `check` | อ่านซอร์สโค้ด `.thc` จาก `stdin` แทนไฟล์บนดิสก์ |
| `-h`, `--help` | ทุกคำสั่ง | แสดงคู่มือการใช้งานภาษาไทยและคืน Exit Code `0` |

### กติกา Stream, Encoding และสี (ANSI)
1. **แยก Stream เด็ดขาด:**
   - `stdout`: ใช้สำหรับผลลัพธ์ของโปรแกรม `.thc` (ใน `thc run`) หรือ JSON payload (เมื่อระบุ `--json`) เท่านั้น
   - `stderr`: ใช้สำหรับข้อความแจ้งเตือน, ข้อผิดพลาดแบบมนุษย์อ่าน (Human-readable diagnostics) และข้อความระบบ
2. **UTF-8 No-BOM:**
   - ขาออก (`stdout`/`stderr`) ต้องเป็น **UTF-8 (No-BOM)** เสมอ ไม่ขึ้นกับ Windows Code Page (`cp874` / `cp1252`)
   - ขาเข้า (`.thc` / `stdin`) ต้องรองรับและ **ตัด UTF-8 BOM (`\ufeff`) อัตโนมัติ** หากพบที่ต้นไฟล์
3. **การควบคุมสี (ANSI Escape Codes):**
   - ปิดสีอัตโนมัติเมื่อ: ระบุ `--json`, หรือ `stdout`/`stderr` ไม่ใช่ TTY (ถูก pipe/redirect), หรือมีตัวแปรแวดล้อม `NO_COLOR` (ค่าไม่ว่าง)
   - บังคับเปิดสีได้เฉพาะโหมดมนุษย์อ่านเมื่อตั้งค่า `FORCE_COLOR=1` (แต่ `--json` ต้องไร้ ANSI เสมอ)

---

## 3. ตาราง Exit Codes มาตรฐาน (`CLI Contract v1.0`)

ยึดมาตรฐาน `sysexits.h` + `DR-THC-P3` เต็มรูปแบบ เพื่อความคงที่จาก `v0.9.0` (Python) สู่ `v2.0+` (Rust):

| Exit Code | ความหมาย | กลุ่มรหัสข้อผิดพลาด | พฤติกรรมที่คาดหวังจากเอเจนต์ |
| :---: | :--- | :--- | :--- |
| **`0`** | สำเร็จ (Success) | — | ทำงานต่อตามแผน |
| **`64`** | เรียกใช้ CLI ผิด (Usage Error: แฟล็กผิด, ขาดอาร์กิวเมนต์) | `THC-CLI-*` | ตรวจคำสั่ง/แฟล็กใหม่ |
| **`65`** | โค้ด `.thc` ผิดพลาด (Lexer, Parser, Resolver, Import, Uncaught Runtime Error) | `E101–E507` | แก้โค้ด `.thc` (ตามเพดาน retry) |
| **`66`** | ไฟล์/อินพุตผิดพลาด (ไม่พบไฟล์, อ่านไม่ได้, UTF-8 เสียหาย) | `THC-IO-*` | ตรวจพาธและสิทธิ์ไฟล์ |
| **`70`** | **บั๊กภายในตัวแปลภาษา** (Unhandled Python Exception) | `THC-INT-*` | **หยุดทันที** และรายงานบั๊ก (ห้ามวนซ่อมโค้ด `.thc`) |
| **`71`** | ข้อผิดพลาดระบบปฏิบัติการ / สภาพแวดล้อม / สิทธิ์ | `THC-SEC-*` / `THC-OS-*` | ตรวจสภาพแวดล้อม/สิทธิ์ OS |
| **`101`** | Fatal Panic / ยุติฉุกเฉินระดับเอนจิน (จองไว้รองรับ Rust Panic) | `THC-INT-PANIC` | **หยุดทันที** และรายงานบั๊ก |
| **`124`** | หมดเวลาการทำงาน (`--timeout <sec>` เกินกำหนด) | `THC-CLI-TIMEOUT` | ตรวจ Infinite Loop หรือเพิ่ม timeout |

---

## 4. สคีมา JSON Output (`--json`)

### 4.1 `thc version --json`
```json
{
  "schema_version": "1.0",
  "tool": {
    "name": "thc",
    "version": "0.9.0",
    "engine": "python",
    "engine_version": "3.14.x"
  },
  "lang_spec": "0.4.0",
  "cli_contract": "1.0"
}
```
*(หมายเหตุ: โหมดข้อความธรรมดา `thc version` แสดง `thc 0.9.0 (lang 0.4.0, cli-contract 1.0, engine python)`)*

### 4.2 `thc check --json <file.thc>`
```json
{
  "schema_version": "1.0",
  "command": "check",
  "ok": false,
  "exit_code": 65,
  "target": "example.thc",
  "diagnostics": [
    {
      "code": "E201",
      "severity": "error",
      "stage": "parser",
      "message": "คาดว่าจะพบ ':' หลังเงื่อนไข",
      "file": "example.thc",
      "span": {
        "line": 3,
        "end_line": 3,
        "col": 12,
        "end_col": 13,
        "display_col": 10,
        "byte_start": 45,
        "byte_end": 48
      },
      "hint": "เพิ่มเครื่องหมาย ':' ท้ายบรรทัดคำสั่ง ถ้า"
    }
  ]
}
```
- **รหัสข้อผิดพลาด (`code`):** คงรหัสภาษาเดิม **`E101–E507`** สำหรับข้อผิดพลาดโค้ด `.thc` (Exit `65`) และใช้ `THC-CLI-*` / `THC-IO-*` / `THC-INT-*` / `THC-SEC-*` สำหรับข้อผิดพลาดระดับ CLI/OS/Internal
- **พิกัด (`span`):**
  - `line`, `end_line`: 1-based line number
  - `col`, `end_col`: 1-based Unicode Scalar (Python `str` index + 1)
  - `display_col`: 1-based Thai visual column (ไม่นับสระบน/ล่างและวรรณยุกต์)
  - `byte_start`, `byte_end`: 0-based UTF-8 byte offset (สำหรับ IDE/LSP และ Rust `v2.0+`)

---

## 5. แผนย้ายผ่านและรายการปรับปรุงข้ามฝั่ง (Migration Notes — `L2 HITL`)

1. **ปรับปรุงโค้ดใน `project-07-thaicode/src/thaicode/`:**
   - แยก `__version__ = "0.9.0"` (รุ่นโปรแกรม) ออกจาก `LANG_SPEC_VERSION = "0.4.0"` (รุ่นภาษา) โดยเช็กไม่ให้กระทบ `tests/` เดิมที่อ้างอิงรุ่นภาษา
   - ปรับ `cli.py` ให้รองรับ subcommands, shorthand, `--json`, `--no-input`, `--timeout`, `--`, `-`, `NO_COLOR`/`FORCE_COLOR` และ Exit Codes 8 รหัส
   - **บังคับรัน `python scripts/build_web_bundle.py`** หลังแก้ `src/thaicode/` ทุกครั้งตามกติกา `AGENTS.md`
2. **ปรับปรุงเทสต์ CLI เดิม (`tests/`):**
   - เทสต์เดิม (`v0.3–v0.4`) ที่เคยคาดหวัง `Exit 70` สำหรับ Runtime/Import Error ของโค้ด `.thc` ต้องปรับให้คาดหวัง **`Exit 65`** ตาม `CLI Contract v1.0` พร้อมเพิ่มชุดเทสต์ใหม่สำหรับ `--json`, `--no-input`, `--timeout`, UTF-8 BOM และ `Exit 64/66/70/124` (ขออนุมัติ `L2 HITL` ก่อนแก้เทสต์)
3. **คำร้องฝากปรับข้ามฝั่ง (`07-family-thaicode/proposals/`):**
   - หลังด่านที่ 1 เสร็จ ให้สร้าง proposal ปรับข้อความใน `07-family-thaicode/AGENTS.md` หมวด 2 จากเพดานซ่อม `Exit 70 <= 3` เป็น `Exit 65 <= 3` และระบุให้หยุดทันทีเมื่อพบ `Exit 70` (Internal Bug)