# ThaiCode v2.1.1 Diagnostic & Error Reference (`E101–E899`)

> Canonical anchored reference generated from `src/thaicode/spec_metadata.py`, `src/thaicode/diagnostics.py`, and `rust/crates/tc-core/src/error.rs` (lang_spec `2.0.0`, CLI Contract `1.0`).

## Quick Index
- **Lexer (`E101–E104`, Exit `65`):** [`E101`](#e101), [`E102`](#e102), [`E103`](#e103), [`E104`](#e104)
- **Parser (`E201–E205`, Exit `65`):** [`E201`](#e201), [`E202`](#e202), [`E203`](#e203), [`E204`](#e204), [`E205`](#e205)
- **Resolver (`E251–E255`, Exit `65`):** [`E251`](#e251), [`E252`](#e252), [`E253`](#e253), [`E254`](#e254), [`E255`](#e255)
- **Runtime (`E301–E307`, Exit `65`):** [`E301`](#e301), [`E302`](#e302), [`E303`](#e303), [`E304`](#e304), [`E305`](#e305), [`E306`](#e306), [`E307`](#e307)
- **Import (`E401–E407`, Exit `65`):** [`E401`](#e401), [`E402`](#e402), [`E403`](#e403), [`E404`](#e404), [`E405`](#e405), [`E406`](#e406), [`E407`](#e407)
- **Stdlib Core (`E501–E507`, Exit `65`):** [`E501`](#e501), [`E502`](#e502), [`E503`](#e503), [`E504`](#e504), [`E505`](#e505), [`E506`](#e506), [`E507`](#e507)
- **Stdlib Extended v1.1 (`E510–E591`, Exit `65`):** [`E510`](#e510), [`E511`](#e511), [`E512`](#e512), [`E513`](#e513), [`E514`](#e514), [`E515`](#e515), [`E516`](#e516), [`E530`](#e530), [`E531`](#e531), [`E532`](#e532), [`E533`](#e533), [`E534`](#e534), [`E535`](#e535), [`E536`](#e536), [`E537`](#e537), [`E538`](#e538), [`E539`](#e539), [`E540`](#e540), [`E541`](#e541), [`E550`](#e550), [`E551`](#e551), [`E552`](#e552), [`E553`](#e553), [`E554`](#e554), [`E555`](#e555), [`E556`](#e556), [`E557`](#e557), [`E558`](#e558), [`E559`](#e559), [`E560`](#e560), [`E561`](#e561), [`E562`](#e562), [`E570`](#e570), [`E571`](#e571), [`E572`](#e572), [`E573`](#e573), [`E574`](#e574), [`E575`](#e575), [`E576`](#e576), [`E577`](#e577), [`E578`](#e578), [`E579`](#e579), [`E580`](#e580), [`E581`](#e581), [`E590`](#e590), [`E591`](#e591)
- **Tooling / Modules / Unicode 17 v1.2 (`E601–E684`, Exit `65`/`70`/`71`/`101`):** [`E601`](#e601), [`E602`](#e602), [`E603`](#e603), [`E604`](#e604), [`E605`](#e605), [`E606`](#e606), [`E607`](#e607), [`E608`](#e608), [`E620`](#e620), [`E621`](#e621), [`E622`](#e622), [`E623`](#e623), [`E624`](#e624), [`E625`](#e625), [`E626`](#e626), [`E627`](#e627), [`E640`](#e640), [`E641`](#e641), [`E642`](#e642), [`E643`](#e643), [`E650`](#e650), [`E651`](#e651), [`E652`](#e652), [`E653`](#e653), [`E654`](#e654), [`E655`](#e655), [`E660`](#e660), [`E661`](#e661), [`E662`](#e662), [`E663`](#e663), [`E664`](#e664), [`E665`](#e665), [`E680`](#e680), [`E681`](#e681), [`E682`](#e682), [`E683`](#e683), [`E684`](#e684)
- **Rust VM / Wasmtime / Concurrency / LSP-DAP-MCP / Registry v2.0 (`E701–E783`, Exit `65`/`70`/`71`/`124`):** [`E701`](#e701), [`E702`](#e702), [`E703`](#e703), [`E720`](#e720), [`E721`](#e721), [`E722`](#e722), [`E723`](#e723), [`E724`](#e724), [`E725`](#e725), [`E740`](#e740), [`E741`](#e741), [`E742`](#e742), [`E743`](#e743), [`E744`](#e744), [`E760`](#e760), [`E761`](#e761), [`E762`](#e762), [`E763`](#e763), [`E780`](#e780), [`E781`](#e781), [`E782`](#e782), [`E783`](#e783)
- **Package Lock / Bilingual IR / Agent MCP / Crypto WIT v2.1 (`E800–E862`, Exit `65`/`70`):** [`E800`](#e800), [`E801`](#e801), [`E802`](#e802), [`E803`](#e803), [`E804`](#e804), [`E805`](#e805), [`E806`](#e806), [`E807`](#e807), [`E808`](#e808), [`E809`](#e809), [`E820`](#e820), [`E821`](#e821), [`E822`](#e822), [`E840`](#e840), [`E841`](#e841), [`E842`](#e842), [`E843`](#e843), [`E860`](#e860), [`E861`](#e861), [`E862`](#e862)

---

<a id="e101"></a>
## E101
- **Stage:** `lexer` | **Exit Code:** `65`
- **Cause:** Unsupported char, Bidi control, U+2028/U+2029, or lone UTF-16 surrogate
- **How to Fix:** Remove invisible/control/non-Thai non-ASCII chars; use // comments and ASCII whitespace.

<a id="e102"></a>
## E102
- **Stage:** `lexer` | **Exit Code:** `65`
- **Cause:** Invalid Thai WTT 2.0 combining-mark order or orphan mark
- **How to Fix:** Ensure base consonant precedes above/below vowel before tone mark (checked before NFC).

<a id="e103"></a>
## E103
- **Stage:** `lexer` | **Exit Code:** `65`
- **Cause:** Unterminated string literal
- **How to Fix:** Close the string with matching quotes before end of line or EOF.

<a id="e104"></a>
## E104
- **Stage:** `lexer` | **Exit Code:** `65`
- **Cause:** Malformed number/identifier, Thai digit literal, decomposed SARA AM, or lexer limit
- **How to Fix:** Use ASCII 0-9 literals, single U+0E33, <= 4,300 integer digits, and valid identifier start.

<a id="e201"></a>
## E201
- **Stage:** `parser` | **Exit Code:** `65`
- **Cause:** Unknown/misspelled statement or foreign keyword (e.g. def, if, and)
- **How to Fix:** Replace with canonical Thai keyword (นิยาม, ถ้า, ให้, และ, หรือ, etc.).

<a id="e202"></a>
## E202
- **Stage:** `parser` | **Exit Code:** `65`
- **Cause:** Missing closing delimiter or block terminator จบ
- **How to Fix:** Close every ถ้า/ขณะที่/สำหรับ/นิยาม with จบ and match (), [], {}.

<a id="e203"></a>
## E203
- **Stage:** `parser` | **Exit Code:** `65`
- **Cause:** Misplaced control-flow clause (e.g. หรือถ้า/ไม่งั้น after ไม่งั้น or stray จบ)
- **How to Fix:** Place หรือถ้า before ไม่งั้น and only inside ถ้า ... จบ.

<a id="e204"></a>
## E204
- **Stage:** `parser` | **Exit Code:** `65`
- **Cause:** Incomplete expression, chained comparison (a < b < c), trailing comma in []/(), or AST cap
- **How to Fix:** Complete the expression, split comparisons with และ, remove trailing commas in []/().

<a id="e205"></a>
## E205
- **Stage:** `parser` | **Exit Code:** `65`
- **Cause:** Invalid assignment target L-Value (including module.member = val)
- **How to Fix:** Assign only to variable name or list/dict index; modules are immutable.

<a id="e251"></a>
## E251
- **Stage:** `resolver` | **Exit Code:** `65`
- **Cause:** คืนค่า (return) used outside นิยาม ... จบ
- **How to Fix:** Move คืนค่า inside a function body.

<a id="e252"></a>
## E252
- **Stage:** `resolver` | **Exit Code:** `65`
- **Cause:** หยุด/ข้าม (break/continue) used outside ขณะที่/สำหรับ loop
- **How to Fix:** Use หยุด/ข้าม only directly inside a loop (not across a nested function boundary).

<a id="e253"></a>
## E253
- **Stage:** `resolver` | **Exit Code:** `65`
- **Cause:** Local variable read in its own initializer (ให้ x = x)
- **How to Fix:** Rename or initialize the local variable before referencing it.

<a id="e254"></a>
## E254
- **Stage:** `resolver` | **Exit Code:** `65`
- **Cause:** Duplicate declaration in the same local scope
- **How to Fix:** Use x = ... for reassignment instead of ให้ x = ... in the same block.

<a id="e255"></a>
## E255
- **Stage:** `resolver` | **Exit Code:** `65`
- **Cause:** นำเข้า / จาก ... นำเข้า used outside file top level
- **How to Fix:** Move all imports to top-level statements outside functions/branches/loops.

<a id="e301"></a>
## E301
- **Stage:** `runtime` | **Exit Code:** `65`
- **Cause:** Undefined variable or function name
- **How to Fix:** Declare with ให้ ชื่อ = ... first or use Thai built-ins (e.g. แสดง instead of print).

<a id="e302"></a>
## E302
- **Stage:** `runtime` | **Exit Code:** `65`
- **Cause:** Type mismatch, non-finite float overflow, resource/fuel cap, or call depth exceeded
- **How to Fix:** Check operand types (bool != int), avoid overflow/infinite loops, and validate bounds.

<a id="e303"></a>
## E303
- **Stage:** `runtime` | **Exit Code:** `65`
- **Cause:** Division, modulo, or 0 ** negative by zero
- **How to Fix:** Ensure divisor is non-zero before /, %, or negative exponent.

<a id="e304"></a>
## E304
- **Stage:** `runtime` | **Exit Code:** `65`
- **Cause:** Function arity mismatch
- **How to Fix:** Pass the exact number of arguments required by the function definition.

<a id="e305"></a>
## E305
- **Stage:** `runtime` | **Exit Code:** `65`
- **Cause:** List or string index out of range
- **How to Fix:** Check ขนาด(ชุด) before indexing.

<a id="e306"></a>
## E306
- **Stage:** `runtime` | **Exit Code:** `65`
- **Cause:** Key not found in ThaiDict
- **How to Fix:** Check with มีคีย์(พจนานุกรม, คีย์) before reading.

<a id="e307"></a>
## E307
- **Stage:** `runtime` | **Exit Code:** `65`
- **Cause:** ThaiDict structurally mutated during active iteration
- **How to Fix:** Snapshot keys with รายการคีย์(พจนานุกรม) before adding/deleting keys.

<a id="e401"></a>
## E401
- **Stage:** `import` | **Exit Code:** `65`
- **Cause:** Module file or stdlib module not found
- **How to Fix:** Verify relative .thc path or supported มาตรฐาน/... name.

<a id="e402"></a>
## E402
- **Stage:** `import` | **Exit Code:** `65`
- **Cause:** Unsafe import path (root escape, absolute/drive, ADS ':', Win32 device, or import depth)
- **How to Fix:** Use clean relative paths strictly inside project_root.

<a id="e403"></a>
## E403
- **Stage:** `import` | **Exit Code:** `65`
- **Cause:** Circular module import detected
- **How to Fix:** Extract shared helpers into a third module to break the cycle.

<a id="e404"></a>
## E404
- **Stage:** `import` | **Exit Code:** `65`
- **Cause:** Module file is not valid UTF-8
- **How to Fix:** Re-save module file as UTF-8.

<a id="e405"></a>
## E405
- **Stage:** `import` | **Exit Code:** `65`
- **Cause:** OS/filesystem error while resolving or reading module
- **How to Fix:** Check file permissions and OS-valid path characters.

<a id="e406"></a>
## E406
- **Stage:** `import` | **Exit Code:** `65`
- **Cause:** Imported file does not have .thc extension
- **How to Fix:** Rename module file to end with .thc.

<a id="e407"></a>
## E407
- **Stage:** `import` | **Exit Code:** `65`
- **Cause:** Missing member, private '_' member access, or local import alias collision
- **How to Fix:** Import only public exports (not starting with _) and use เป็น to avoid name collisions.

<a id="e501"></a>
## E501
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** Unsafe file path in มาตรฐาน/ไฟล์ (Win32 device, ADS, control char, or root escape)
- **How to Fix:** Use a safe relative path inside project_root.

<a id="e502"></a>
## E502
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** File missing, overwrite blocked (เขียนทับ=เท็จ), or write error
- **How to Fix:** Pass { "เขียนทับ": จริง, "สร้างโฟลเดอร์": จริง } when overwriting or creating directories.

<a id="e503"></a>
## E503
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** Target text file is not valid UTF-8
- **How to Fix:** Convert input file from CP874/TIS-620 to UTF-8.

<a id="e504"></a>
## E504
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** JSON RFC 8259 violation (syntax, NaN/Inf/1e500, dup key, non-str key, cycle, or size/depth cap)
- **How to Fix:** Ensure strict RFC 8259 JSON with string keys, finite numbers, and indent <= 64.

<a id="e505"></a>
## E505
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** Invalid Buddhist Era date/time or naive ISO 8601 timestamp
- **How to Fix:** Use BE years 544-10542 and timezone-aware ISO 8601 (e.g. +07:00 or Z).

<a id="e506"></a>
## E506
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** Invalid number/baht input (float/bool rejected, non-whitelisted digits, or length cap)
- **How to Fix:** Pass integer or string digits ('0'-'9' or '๐'-'๙') instead of float.

<a id="e507"></a>
## E507
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** Invalid stdlib option key, rounding mode, negative VAT, or split count
- **How to Fix:** Use documented Thai option keys, 'HALF_UP'/'HALF_EVEN', and 1 <= parts <= 100,000.

<a id="e510"></a>
## E510
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** การถอดรหัสข้อความ UTF-8 จากไบต์ไม่ถูกต้อง
- **How to Fix:** ตรวจสอบว่าข้อมูลไบต์เป็นการเข้ารหัส UTF-8 ที่สมบูรณ์และไม่มีไบต์ขาดตอน

<a id="e511"></a>
## E511
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** รูปแบบการเข้ารหัสไบต์ไม่ถูกต้อง
- **How to Fix:** ตรวจสอบรูปแบบฐานสิบหก (hex) หรือฐานหกสิบสี่ (base64) ให้ถูกต้อง

<a id="e512"></a>
## E512
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ชนิดหรือช่วงค่าของสมาชิกไบต์ไม่ถูกต้อง
- **How to Fix:** ใช้จำนวนเต็มในช่วง 0 ถึง 255 เท่านั้น (ห้ามใช้ตรรกะ จริง/เท็จ)

<a id="e513"></a>
## E513
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ดัชนีหรือช่วงของไบต์ออกนอกขอบเขต
- **How to Fix:** ตรวจสอบความยาวด้วย ขนาด(ไบต์) ก่อนเข้าถึงหรือตัดช่วง

<a id="e514"></a>
## E514
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ขนาดข้อมูลไบต์เกินขีดจำกัดสูงสุด
- **How to Fix:** ลดขนาดข้อมูลไบต์ให้อยู่ภายใต้เพดานความปลอดภัย

<a id="e515"></a>
## E515
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ไม่สามารถแก้ไขข้อมูลไบต์ที่เปลี่ยนแปลงค่าไม่ได้
- **How to Fix:** สร้างไบต์ชุดใหม่หรือใช้ ตัวสร้างไบต์ แทน

<a id="e516"></a>
## E516
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ตัวสร้างไบต์ถูกปิดผนึกใช้งานไปแล้ว
- **How to Fix:** สร้าง ตัวสร้างไบต์ ใหม่ก่อนเขียนข้อมูลเพิ่ม

<a id="e530"></a>
## E530
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ไม่สามารถใช้งานทรัพยากรที่ปิดไปแล้ว
- **How to Fix:** เปิดทรัพยากรใหม่หรือย้ายการทำงานเข้าในขอบเขต ใช้ทรัพยากร(...)

<a id="e531"></a>
## E531
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ทรัพยากรถูกปิดไปแล้ว
- **How to Fix:** หลีกเลี่ยงการปิดทรัพยากรซ้ำในโหมดเข้มงวด

<a id="e532"></a>
## E532
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ทรัพยากรอยู่ในสถานะเสียหาย (POISONED)
- **How to Fix:** ปิดทรัพยากรและเปิดการเชื่อมต่อหรือไฟล์ใหม่

<a id="e533"></a>
## E533
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ทรัพยากรกำลังถูกใช้งานอยู่ (IN_USE)
- **How to Fix:** รอให้การทำงานเดิมเสร็จสิ้นก่อนปิดหรือใช้งานซ้ำ

<a id="e534"></a>
## E534
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ทรัพยากรหลุดออกนอกขอบเขตการใช้งานอย่างปลอดภัย
- **How to Fix:** ห้ามส่งคืนหรือเก็บอ้างอิงทรัพยากรออกนอกบล็อก ใช้ทรัพยากร(...)

<a id="e535"></a>
## E535
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** พื้นที่จัดเก็บข้อมูลเต็ม (ENOSPC)
- **How to Fix:** เพิ่มพื้นที่ว่างบนดิสก์หรือลดขนาดไฟล์ที่เขียน

<a id="e536"></a>
## E536
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ทรัพยากรไฟล์หรือระบบถูกล็อกชั่วคราว
- **How to Fix:** ลองใหม่อีกครั้งหลังจากกระบวนการอื่นปล่อยล็อก

<a id="e537"></a>
## E537
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ไม่มีสิทธิ์เข้าถึงทรัพยากร
- **How to Fix:** ตรวจสอบสิทธิ์การอ่าน/เขียนไฟล์หรือการตั้งค่า OS

<a id="e538"></a>
## E538
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** หมดเวลารอทรัพยากร
- **How to Fix:** ตรวจสอบการล็อกหรือเพิ่มค่าเวลาหมดอายุ

<a id="e539"></a>
## E539
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ไม่พบทรัพยากรหรือไฟล์เป้าหมาย
- **How to Fix:** ตรวจสอบเส้นทางไฟล์หรือชื่อทรัพยากร

<a id="e540"></a>
## E540
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** เกิดข้อผิดพลาด I/O ระดับระบบ
- **How to Fix:** ตรวจสอบสถานะดิสก์ เครือข่าย หรือระบบไฟล์

<a id="e541"></a>
## E541
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ตัวชี้ไฟล์หรือ handle ในระบบเต็มชั่วคราว (EMFILE/ENFILE)
- **How to Fix:** ปิดทรัพยากรที่ไม่ได้ใช้และลองใหม่อีกครั้ง

<a id="e550"></a>
## E550
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ข้อผิดพลาดในการเชื่อมต่อหรือเปิดฐานข้อมูล
- **How to Fix:** ตรวจสอบเส้นทางไฟล์ฐานข้อมูลและพารามิเตอร์การเปิด

<a id="e551"></a>
## E551
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ฐานข้อมูลไม่ว่างหรือถูกล็อกชั่วคราว (SQLITE_BUSY/LOCKED)
- **How to Fix:** รอสักครู่แล้วลองใหม่ หรือใช้โหมด WAL/TRUNCATE ที่เหมาะสม

<a id="e552"></a>
## E552
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** คำสั่ง SQL ไม่ถูกต้องหรือถูกปฏิเสธ
- **How to Fix:** ตรวจสอบไวยากรณ์ SQL และใช้พารามิเตอร์ ? หรือ :name เสมอ

<a id="e553"></a>
## E553
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ละเมิดข้อกำหนดความถูกต้องของข้อมูล (Constraint/FK)
- **How to Fix:** ตรวจสอบค่าซ้ำ NOT NULL CHECK และ Foreign Key

<a id="e554"></a>
## E554
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** การเปลี่ยนแปลงฐานข้อมูลถูกยกเลิกชั่วคราว (Transaction Retry)
- **How to Fix:** เริ่มทรานแซกชันใหม่และลองดำเนินการอีกครั้ง

<a id="e555"></a>
## E555
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ฐานข้อมูลถูกจำกัดสิทธิ์โดย Authorizer หรือโหมดอ่านอย่างเดียว
- **How to Fix:** ใช้เฉพาะคำสั่งที่ได้รับอนุญาต (ห้าม ATTACH/load_extension/multi-statement)

<a id="e556"></a>
## E556
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ค่าพารามิเตอร์หรือผลลัพธ์ SQLite ไม่รองรับ
- **How to Fix:** ตรวจสอบช่วง int64, ห้าม NaN/Inf/NUL, และแยก ตรรกะ ออกจาก ตัวเลข

<a id="e557"></a>
## E557
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** เกินขีดจำกัดความปลอดภัยของ SQLite
- **How to Fix:** ลดความยาว SQL ความลึกนิพจน์ หรือขนาด BLOB

<a id="e558"></a>
## E558
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** โครงสร้างตารางหรือชื่อคอลัมน์ผลลัพธ์ผิดพลาด
- **How to Fix:** ตรวจสอบชื่อคอลัมน์ซ้ำใน SELECT โดยตั้งชื่อแฝงด้วย AS

<a id="e559"></a>
## E559
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ไฟล์ฐานข้อมูลเสียหายหรืออ่านไม่ได้
- **How to Fix:** ตรวจสอบความสมบูรณ์ด้วย ตรวจความสมบูรณ์() หรือกู้คืนจากไฟล์สำรอง

<a id="e560"></a>
## E560
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** คำสั่ง SQLite ถูกขัดจังหวะหรือหมดเวลา
- **How to Fix:** ลดความซับซ้อนของคำสั่งหรือลองใหม่อีกครั้ง

<a id="e561"></a>
## E561
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** รุ่นคีย์เรียงลำดับภาษาไทย (collation_ver) ไม่ตรงกัน
- **How to Fix:** สร้างคีย์ str_th_key ใหม่ด้วยรุ่นปัจจุบัน

<a id="e562"></a>
## E562
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** โหมดจัดการบันทึกฐานข้อมูลไม่รองรับสภาพแวดล้อมนี้
- **How to Fix:** สลับเป็นโหมด TRUNCATE สำหรับ OneDrive/SMB หรือใช้ :memory: บนเว็บ

<a id="e570"></a>
## E570
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** รูปแบบ URL หรือส่วนหัว HTTP ไม่ถูกต้อง
- **How to Fix:** ตรวจสอบ URL ให้เป็น http/https และไม่มีอักขระควบคุม CR/LF/NUL/@/%25

<a id="e571"></a>
## E571
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ไม่สามารถแปลงชื่อโดเมน (DNS) หรือพบ IP ต้องห้าม
- **How to Fix:** ตรวจสอบชื่อโฮสต์และหลีกเลี่ยง IP ภายใน/non-global

<a id="e572"></a>
## E572
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** การเชื่อมต่อถูกบล็อกตามนโยบายความปลอดภัย SSRF
- **How to Fix:** ใช้เฉพาะ Public Global IP หรือระบุโฮสต์ใน --allow-net=<allowlist>

<a id="e573"></a>
## E573
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ข้อผิดพลาดในการตรวจสอบ TLS/ใบรับรอง
- **How to Fix:** ตรวจสอบใบรับรองเซิร์ฟเวอร์ เวลาในเครื่อง หรือ SSL_CERT_FILE

<a id="e574"></a>
## E574
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** หมดเวลาในการเชื่อมต่อหรือรับส่งข้อมูล HTTP
- **How to Fix:** ตรวจสอบการเชื่อมต่อเครือข่ายหรือลองใหม่อีกครั้ง

<a id="e575"></a>
## E575
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** การเชื่อมต่อ HTTP ขาดตอนชั่วคราว
- **How to Fix:** ลองส่งคำขอใหม่อีกครั้ง

<a id="e576"></a>
## E576
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** โครงสร้างข้อความ HTTP/1.1 ไม่เป็นไปตามมาตรฐาน RFC 9112
- **How to Fix:** ตรวจสอบความขัดแย้งระหว่าง Transfer-Encoding/Content-Length หรือ CRLF

<a id="e577"></a>
## E577
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ขนาดข้อมูล HTTP หรืออัตราขยายการบีบอัดเกินขีดจำกัด
- **How to Fix:** ลดขนาดเนื้อหาหรือปฏิเสธไฟล์บีบอัดที่ผิดปกติ

<a id="e578"></a>
## E578
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** เซิร์ฟเวอร์ปลายทางตอบกลับด้วยสถานะข้อผิดพลาด 4xx
- **How to Fix:** ตรวจสอบคำขอ พารามิเตอร์ และการยืนยันตัวตน

<a id="e579"></a>
## E579
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** เซิร์ฟเวอร์ปลายทางตอบกลับด้วยสถานะข้อผิดพลาด 5xx
- **How to Fix:** ลองส่งคำขอใหม่อีกครั้งภายหลัง

<a id="e580"></a>
## E580
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ไม่สามารถเปิดพอร์ตเซิร์ฟเวอร์ HTTP ได้
- **How to Fix:** ตรวจสอบว่าพอร์ตไม่ถูกใช้งาน (10048) และมีสิทธิ์เปิดพอร์ต (10013)

<a id="e581"></a>
## E581
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ไม่ได้รับอนุญาตให้ใช้เครือข่าย (ขาดแฟล็ก --allow-net)
- **How to Fix:** เพิ่มแฟล็ก --allow-net หรือ --allow-net=<host:port> เมื่อรัน thc run

<a id="e590"></a>
## E590
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** สภาพแวดล้อมนี้ไม่รองรับการทำงานที่ร้องขอ (EOPNOTSUPP)
- **How to Fix:** ฟังก์ชันเครือข่าย HTTP ไม่รองรับบน Pyodide/เบราว์เซอร์

<a id="e591"></a>
## E591
- **Stage:** `stdlib` | **Exit Code:** `65`
- **Cause:** ข้อผิดพลาดข้ามโดเมนที่ยังไม่ได้จัดหมวด
- **How to Fix:** ตรวจสอบสาเหตุต้นทางในฟิลด์ upstream และ cause

<a id="e601"></a>
## E601
- **Stage:** `modlock` | **Exit Code:** `65`
- **Cause:** รูปแบบไฟล์โครงสร้างโปรเจกต์ thaicode.toml ไม่ถูกต้อง
- **How to Fix:** ตรวจสอบไวยากรณ์ TOML 1.0 และคีย์มาตรฐานใน thaicode.toml

<a id="e602"></a>
## E602
- **Stage:** `modlock` | **Exit Code:** `65`
- **Cause:** ข้อมูลไฟล์ล็อก thaicode.lock ไม่ตรงกับไฟล์จริง
- **How to Fix:** ตรวจสอบความสมบูรณ์ของไฟล์ (BOM/CRLF/SHA-256) หรือสร้าง thaicode.lock ใหม่

<a id="e603"></a>
## E603
- **Stage:** `modlock` | **Exit Code:** `65`
- **Cause:** พบโมดูลนอกรายการล็อกในโหมด frozen
- **How to Fix:** ลงทะเบียนโมดูลใน thaicode.lock ก่อนรันในโหมด frozen

<a id="e604"></a>
## E604
- **Stage:** `modlock` | **Exit Code:** `65`
- **Cause:** ห้ามตั้งชื่อโปรเจกต์หรือนามแฝงทับเนมสเปซ มาตรฐาน/*
- **How to Fix:** เปลี่ยนชื่อ alias ใน [aliases] ไม่ให้ขึ้นต้นด้วย มาตรฐาน/

<a id="e605"></a>
## E605
- **Stage:** `modlock` | **Exit Code:** `65`
- **Cause:** ตรวจพบวงจรการนำเข้าเชิงสถิต (3-Color DFS)
- **How to Fix:** แยกโค้ดที่ใช้ร่วมกันออกเป็นโมดูลกลางเพื่อตัดวงจรนำเข้า

<a id="e606"></a>
## E606
- **Stage:** `modlock` | **Exit Code:** `65`
- **Cause:** ค่าตรวจสอบรวม entries_sha256 ใน thaicode.lock ไม่ตรง
- **How to Fix:** สร้าง thaicode.lock ใหม่จากคำสั่งที่เชื่อถือได้ ห้ามแก้ไขไฟล์ล็อกด้วยมือ

<a id="e607"></a>
## E607
- **Stage:** `modlock` | **Exit Code:** `65`
- **Cause:** ไม่พบไฟล์ล็อก thaicode.lock ในโหมด frozen
- **How to Fix:** สร้างไฟล์ thaicode.lock หรือสลับโหมดการโหลดโมดูลตามที่กำหนด

<a id="e608"></a>
## E608
- **Stage:** `modlock` | **Exit Code:** `65`
- **Cause:** ไม่พบเนมสเปซหรือ alias ของโมดูลที่อ้างถึง
- **How to Fix:** ตรวจสอบ [aliases] ใน thaicode.toml หรือใช้พาธสัมพัทธ์ ./ / ../

<a id="e620"></a>
## E620
- **Stage:** `unicode` | **Exit Code:** `65`
- **Cause:** พบอักขระควบคุม Cf หรือ BiDi ต้องห้าม
- **How to Fix:** ลบอักขระล่องหน (ZWSP/ZWJ/BiDi/BOM) ออกจากชื่อโมดูลหรือเส้นทาง

<a id="e621"></a>
## E621
- **Stage:** `unicode` | **Exit Code:** `65`
- **Cause:** ลำดับสระ/วรรณยุกต์ไทยผิดกฎ WTT 2.0 CP(a,b)
- **How to Fix:** จัดเรียงพยัญชนะฐาน + สระ + วรรณยุกต์ให้ถูกต้องก่อนแปลง NFC

<a id="e622"></a>
## E622
- **Stage:** `unicode` | **Exit Code:** `65`
- **Cause:** ตรวจพบการผสมสคริปต์ต้องห้าม (Thai-Lao หรือหลายสคริปต์ในชื่อโมดูล)
- **How to Fix:** ใช้สคริปต์เดียวต่อชื่อโมดูล และหลีกเลี่ยงอักขระลาวปนไทย

<a id="e623"></a>
## E623
- **Stage:** `unicode` | **Exit Code:** `65`
- **Cause:** ชื่อไฟล์หรือตัวระบุชนกันเชิงภาพ (Homoglyph skeleton collision)
- **How to Fix:** เปลี่ยนชื่อให้แตกต่างชัดเจนทั้งระดับอักขระและรูปลักษณ์

<a id="e624"></a>
## E624
- **Stage:** `unicode` | **Exit Code:** `65`
- **Cause:** ชื่อไฟล์หรือเส้นทางละเมิดกฎ Windows NTFS
- **How to Fix:** หลีกเลี่ยงอักขระต้องห้าม ชื่ออุปกรณ์สงวน CON/PRN/AUX/NUL/COM/LPT รูปแบบ 8.3 และจุด/ช่องว่างท้ายชื่อ

<a id="e625"></a>
## E625
- **Stage:** `unicode` | **Exit Code:** `65`
- **Cause:** ตรวจพบรูปแบบสลายสระอำหรือรูปต้องห้าม NFKC
- **How to Fix:** ใช้สระอำรูปเดี่ยว U+0E33 และห้ามทำ NFKC/NFKD กับซอร์สโค้ด

<a id="e626"></a>
## E626
- **Stage:** `unicode` | **Exit Code:** `65`
- **Cause:** เส้นทางนำเข้าพยายามออกนอกรากโปรเจกต์หรือใช้ UNC/Absolute Path
- **How to Fix:** ใช้พาธสัมพัทธ์ภายในราก thaicode.toml เท่านั้น

<a id="e627"></a>
## E627
- **Stage:** `unicode` | **Exit Code:** `65`
- **Cause:** ความแตกต่างของรุ่น Unicode (UCD) ส่งผลต่อการตรวจชื่อ
- **How to Fix:** ตรวจสอบความเข้ากันได้ของอักขระระหว่าง Python 3.14 (UCD 16) และ 3.15 (UCD 17)

<a id="e640"></a>
## E640
- **Stage:** `fmt` | **Exit Code:** `70`
- **Cause:** ตัวจัดรูปแบบไม่สามารถรักษาคอมเมนต์ครบถ้วน (I1 Fail-Closed)
- **How to Fix:** ยกเลิกการเขียนทับไฟล์แล้ว กรุณารายงานบั๊กพร้อมโค้ดตัวอย่าง

<a id="e641"></a>
## E641
- **Stage:** `fmt` | **Exit Code:** `70`
- **Cause:** ต้นไม้ไวยากรณ์หลังจัดรูปแบบไม่สมมูลกับต้นฉบับ (I3 Fail-Closed)
- **How to Fix:** ยกเลิกการเขียนทับไฟล์แล้ว กรุณารายงานบั๊กพร้อมโค้ดตัวอย่าง

<a id="e642"></a>
## E642
- **Stage:** `fmt` | **Exit Code:** `65`
- **Cause:** ตรวจพบตัวจบบรรทัดผสมกัน (Mixed EOL) ในโหมด --eol preserve
- **How to Fix:** ปรับตัวจบบรรทัดให้สม่ำเสมอ หรือใช้ --eol lf (ค่าเริ่มต้น)

<a id="e643"></a>
## E643
- **Stage:** `fmt` | **Exit Code:** `65`
- **Cause:** ไฟล์โค้ดยังไม่ตรงรูปแบบมาตรฐาน (thc fmt --check)
- **How to Fix:** รัน thc fmt --write เพื่อจัดรูปแบบไฟล์อัตโนมัติ

<a id="e650"></a>
## E650
- **Stage:** `test` | **Exit Code:** `65`
- **Cause:** พบชื่อเทสต์ซ้ำกันหลังทำ NFC
- **How to Fix:** ตั้งชื่อกรณีทดสอบแต่ละข้อให้ไม่ซ้ำกันภายในไฟล์เดียวกัน

<a id="e651"></a>
## E651
- **Stage:** `test` | **Exit Code:** `65`
- **Cause:** ไม่พบกรณีทดสอบที่ถูกเลือกให้รัน (selected_tests == 0)
- **How to Fix:** ตรวจสอบตัวกรองหรือเพิ่มกรณีทดสอบ (หรือระบุ --allow-empty หากตั้งใจ)

<a id="e652"></a>
## E652
- **Stage:** `test` | **Exit Code:** `65`
- **Cause:** การทดสอบล้มเหลวหรือยืนยันเงื่อนไขไม่ผ่าน
- **How to Fix:** ตรวจสอบค่าจริงเทียบกับค่าที่คาดหวังในรายงานความต่าง

<a id="e653"></a>
## E653
- **Stage:** `test` | **Exit Code:** `101`
- **Cause:** พบกรณีทดสอบที่เปิดโหมด เฉพาะ: จริง (only) ค้างอยู่
- **How to Fix:** นำตัวเลือก เฉพาะ: จริง ออกก่อนส่งงานหรือรัน CI

<a id="e654"></a>
## E654
- **Stage:** `test` | **Exit Code:** `65`
- **Cause:** การทดสอบถูกยุติฉุกเฉิน (Bail out!)
- **How to Fix:** ตรวจสอบสาเหตุการหยุดฉุกเฉินในรายงาน TAP/NDJSON

<a id="e655"></a>
## E655
- **Stage:** `test` | **Exit Code:** `71`
- **Cause:** การล้างโฟลเดอร์ชั่วคราวหลังทดสอบไม่สำเร็จ
- **How to Fix:** ตรวจสอบว่าปิดทรัพยากร/ไฟล์ทั้งหมดภายในเทสต์แล้ว

<a id="e660"></a>
## E660
- **Stage:** `migrate` | **Exit Code:** `65`
- **Cause:** พบการย้ายโค้ดที่ค้างอยู่ (--check/--dry-run/--diff)
- **How to Fix:** รัน thc check --migrate --apply เพื่อนำแพตช์ที่ปลอดภัยไปใช้

<a id="e661"></a>
## E661
- **Stage:** `migrate` | **Exit Code:** `65`
- **Cause:** แพตช์ย้ายโค้ดแตะช่วงคอมเมนต์หรือทริเวีย (touches_trivia)
- **How to Fix:** ตรวจสอบด้วยตนเองก่อนยืนยันการแก้ไข (ลดระดับเป็น MaybeIncorrect)

<a id="e662"></a>
## E662
- **Stage:** `migrate` | **Exit Code:** `65`
- **Cause:** ตัวแปลงโค้ดตรวจพบวงจรวนซ้ำหรือไม่ลู่เข้า จึงย้อนกลับทั้งไฟล์แล้ว
- **How to Fix:** ตรวจสอบกฎ migration ที่ขัดกันและรายงานพร้อมตัวอย่าง

<a id="e663"></a>
## E663
- **Stage:** `migrate` | **Exit Code:** `65`
- **Cause:** พบการใช้งานรายการที่ถูกประกาศเลิกใช้ (Deprecation)
- **How to Fix:** ปรับปรุงโค้ดตามคำแนะนำหรือใช้ thc check --migrate

<a id="e664"></a>
## E664
- **Stage:** `migrate` | **Exit Code:** `65`
- **Cause:** แฮชไฟล์หรือข้อความที่คาดหวังเปลี่ยนไประหว่างย้ายโค้ด (Optimistic Lock)
- **How to Fix:** บันทึกไฟล์ให้เรียบร้อยแล้วรัน thc check --migrate ใหม่อีกครั้ง

<a id="e665"></a>
## E665
- **Stage:** `migrate` | **Exit Code:** `65`
- **Cause:** โครงสร้างหรือเส้นทางแพตช์ย้ายโค้ดไม่ถูกต้อง
- **How to Fix:** ตรวจสอบรุ่นต้นทาง/ปลายทางของ hop และรูปแบบ Edit Patch JSON

<a id="e680"></a>
## E680
- **Stage:** `doctest` | **Exit Code:** `65`
- **Cause:** ผลลัพธ์ของตัวอย่างโค้ดในเอกสารไม่ตรงกับที่คาดหวัง
- **How to Fix:** ตรวจสอบความต่างแบบ REPORT_NDIFF และปรับปรุงโค้ดหรือผลลัพธ์ในเอกสาร

<a id="e681"></a>
## E681
- **Stage:** `doctest` | **Exit Code:** `65`
- **Cause:** ตัวอย่าง compile_fail ผ่านเทียมหรือไม่ตรงรหัสข้อผิดพลาดที่ระบุ
- **How to Fix:** ระบุรหัสข้อผิดพลาดจริงที่คาดหวังและยืนยันว่าโค้ดล้มเหลวจริง

<a id="e682"></a>
## E682
- **Stage:** `doctest` | **Exit Code:** `65`
- **Cause:** ตัวอย่าง should_panic ไม่เกิดข้อผิดพลาดตามที่คาดหวัง
- **How to Fix:** ตรวจสอบโค้ดตัวอย่างหรือเปลี่ยนแอตทริบิวต์บล็อกให้ถูกต้อง

<a id="e683"></a>
## E683
- **Stage:** `doctest` | **Exit Code:** `65`
- **Cause:** สัดส่วนความครอบคลุมตัวอย่างเอกสารต่ำกว่าเกณฑ์ขั้นต่ำ
- **How to Fix:** เพิ่มตัวอย่างโค้ดที่รันได้จริงในคู่มืออ้างอิงสำหรับฟังก์ชันสาธารณะที่ยังขาด

<a id="e684"></a>
## E684
- **Stage:** `doctest` | **Exit Code:** `65`
- **Cause:** บล็อกโค้ดในเอกสารละเมิดรูปแบบ Unicode NFC หรือแอตทริบิวต์ไม่ถูกต้อง
- **How to Fix:** ใช้ป้ายภาษา thaicode คงรูปแบบ NFC และตรวจสอบแอตทริบิวต์ที่รองรับ

<a id="e701"></a>
## E701
- **Stage:** `runtime` | **Exit Code:** `124`
- **Cause:** ใช้งบเชื้อเพลิง (--max-fuel) ที่กำหนดไว้ล่วงหน้าจนหมด
- **How to Fix:** เพิ่มค่า --max-fuel หรือลดจำนวนรอบการคำนวณ

<a id="e702"></a>
## E702
- **Stage:** `runtime` | **Exit Code:** `70`
- **Cause:** หน่วยความจำฮีปของ Rust VM เกินขีดจำกัดความปลอดภัย (Heap OOM Cap)
- **How to Fix:** ลดขนาดโครงสร้างข้อมูลในหน่วยความจำหรือแบ่งประมวลผลเป็นช่วง

<a id="e703"></a>
## E703
- **Stage:** `runtime` | **Exit Code:** `70`
- **Cause:** ตรวจพบความผิดปกติภายในไบต์โค้ดหรือสถานะ VM (Internal Bytecode Guard)
- **How to Fix:** หยุดทันทีและรายงานบั๊กพร้อมไฟล์ตัวอย่าง (Exit 70)

<a id="e720"></a>
## E720
- **Stage:** `plugin` | **Exit Code:** `65`
- **Cause:** โครงสร้างไฟล์ปลั๊กอิน WASM/WIT ไม่ถูกต้องหรือขาดฟังก์ชันส่งออกที่จำเป็น
- **How to Fix:** ตรวจสอบความถูกต้องของไฟล์ .wasm และสัญญา thaicode-plugin.wit

<a id="e721"></a>
## E721
- **Stage:** `plugin` | **Exit Code:** `124`
- **Cause:** ปลั๊กอินทำงานเกินกำหนดเวลาและถูกตัดโดย Epoch Interruption
- **How to Fix:** ตรวจสอบลูปไม่รู้จบภายในปลั๊กอิน (รวมฟังก์ชัน start และ alloc)

<a id="e722"></a>
## E722
- **Stage:** `plugin` | **Exit Code:** `70`
- **Cause:** ปลั๊กอินใช้หน่วยความจำเกินขีดจำกัด StoreLimits (OOM Contained)
- **How to Fix:** ลดขนาดหน่วยความจำที่ปลั๊กอินร้องขอให้อยู่ภายใต้เพดานแซนด์บ็อกซ์

<a id="e723"></a>
## E723
- **Stage:** `plugin` | **Exit Code:** `124`
- **Cause:** ปลั๊กอินใช้งบเชื้อเพลิง (Fuel) เกินขีดจำกัดที่กำหนด
- **How to Fix:** ลดความซับซ้อนการคำนวณภายในปลั๊กอิน

<a id="e724"></a>
## E724
- **Stage:** `plugin` | **Exit Code:** `65`
- **Cause:** ปลั๊กอินร้องขอสิทธิ์นำเข้า (Import Capability) ที่ไม่ได้รับอนุญาต
- **How to Fix:** ใช้เฉพาะ host capability ที่ได้รับอนุญาตตามนโยบาย Default-Deny

<a id="e725"></a>
## E725
- **Stage:** `plugin` | **Exit Code:** `70`
- **Cause:** ช่องทางสำรอง Subprocess JSON-RPC ของปลั๊กอินล้มเหลว
- **How to Fix:** ตรวจสอบโพรเซสปลั๊กอินภายนอกและสคีมา JSON-RPC

<a id="e740"></a>
## E740
- **Stage:** `runtime` | **Exit Code:** `65`
- **Cause:** งานย่อยในขอบเขตพร้อมกันถูกยกเลิก (TaskScope Cancelled)
- **How to Fix:** จัดการสถานะยกเลิกงานและปล่อยทรัพยากรอย่างเรียบร้อย

<a id="e741"></a>
## E741
- **Stage:** `runtime` | **Exit Code:** `65`
- **Cause:** เกิดข้อผิดพลาดกลุ่มในงานพร้อมกัน (ErrorGroup)
- **How to Fix:** ตรวจสอบข้อผิดพลาดย่อยทุกตัวที่เกิดขึ้นภายใน เปิดขอบเขตงาน

<a id="e742"></a>
## E742
- **Stage:** `runtime` | **Exit Code:** `65`
- **Cause:** อ้างอิงงานย่อยหลุดออกนอกขอบเขต เปิดขอบเขตงาน (Task Escape Scope)
- **How to Fix:** ใช้งานและรอผลของงานย่อยทั้งหมดภายในบล็อก เปิดขอบเขตงาน เท่านั้น

<a id="e743"></a>
## E743
- **Stage:** `runtime` | **Exit Code:** `65`
- **Cause:** จำนวนงานพร้อมกันเกินขีดจำกัดความปลอดภัยของขอบเขตงาน
- **How to Fix:** ลดจำนวนงานที่แตกพร้อมกันหรือจำกัดความขนาน

<a id="e744"></a>
## E744
- **Stage:** `platform` | **Exit Code:** `65`
- **Cause:** ฟีเจอร์การทำงานพร้อมกันบางส่วนไม่รองรับบนแพลตฟอร์มนี้
- **How to Fix:** ใช้การทำงานแบบลำดับหรือรันบน Native Rust Runtime

<a id="e760"></a>
## E760
- **Stage:** `protocol` | **Exit Code:** `65`
- **Cause:** คำขอโปรโตคอล LSP/DAP/MCP ไม่ถูกต้องหรือไม่สอดคล้องสถานะวงจรชีวิต
- **How to Fix:** ตรวจสอบลำดับ initialize และรูปแบบ JSON-RPC / Content-Length

<a id="e761"></a>
## E761
- **Stage:** `protocol` | **Exit Code:** `65`
- **Cause:** คำขอ MCP ถูกละเมิดนโยบายเส้นทางหรือสิทธิ์ (PermissionPolicy Denied)
- **How to Fix:** ใช้เส้นทางสัมพัทธ์ภายในรากโปรเจกต์ที่ได้รับอนุญาตเท่านั้น

<a id="e762"></a>
## E762
- **Stage:** `protocol` | **Exit Code:** `65`
- **Cause:** คำสั่งประเมินค่าใน DAP มีผลข้างเคียง (Read-Only Inspection IR Denied)
- **How to Fix:** ใช้เฉพาะนิพจน์อ่านค่าแบบไม่มีผลข้างเคียงในแผง Watch/Evaluate ของ DAP

<a id="e763"></a>
## E763
- **Stage:** `protocol` | **Exit Code:** `65`
- **Cause:** เครื่องมือ MCP thaicode_run ถูกปิดใช้งาน (โหมดอ่านอย่างเดียว --readonly)
- **How to Fix:** เปิดสิทธิ์รันด้วยแฟล็ก --allow-exec อย่างตั้งใจเฉพาะในสภาพแวดล้อมที่เชื่อถือได้

<a id="e780"></a>
## E780
- **Stage:** `registry` | **Exit Code:** `65`
- **Cause:** ชื่อแพ็กเกจรีจิสทรีไม่ถูกต้องตามกฎ Unicode Security (Static Registry Name)
- **How to Fix:** ใช้ชื่อแพ็กเกจ NFC ที่ปลอดภัย ปราศจากอักขระควบคุมหรือการผสมสคริปต์ต้องห้าม

<a id="e781"></a>
## E781
- **Stage:** `registry` | **Exit Code:** `70`
- **Cause:** ลายเซ็นดิจิทัลหรือแฮช SHA-256 ของแพ็กเกจไม่ผ่านการตรวจสอบ (Integrity Error)
- **How to Fix:** ปฏิเสธการติดตั้งและตรวจสอบลายเซ็น Minisign/Sigstore ของแหล่งที่มา

<a id="e782"></a>
## E782
- **Stage:** `engine` | **Exit Code:** `71`
- **Cause:** ไม่พบเอนจินสำรอง Python LTS ที่ร้องขอผ่าน --engine=python หรือ thc engine pin
- **How to Fix:** ติดตั้งหรือตั้งค่า Python 3.14+/3.15 และ PYTHONPATH ให้พร้อม หรือสลับกลับด้วย thc engine unpin

<a id="e783"></a>
## E783
- **Stage:** `registry` | **Exit Code:** `65`
- **Cause:** การตั้งค่าปักหมุดเอนจิน (thc engine pin) หรือรีจิสทรีไม่ถูกต้อง
- **How to Fix:** ระบุค่าเอนจินที่รองรับ (rust หรือ python) และตรวจสอบสิทธิ์เขียนไฟล์ตั้งค่า

<a id="e800"></a>
## E800
- **Stage:** `pkg_lock` | **Exit Code:** `65`
- **Cause:** โครงสร้างหรือรุ่นของ thaicode.lock v1.0 ไม่ถูกต้อง
- **How to Fix:** ตรวจสอบฟิลด์บังคับ lock-version = "1.0", [registry], และ [[package]] ใน thaicode.lock

<a id="e801"></a>
## E801
- **Stage:** `pkg_lock` | **Exit Code:** `65`
- **Cause:** ละเมิดโหมด --frozen/--locked ของ thaicode.lock
- **How to Fix:** อัปเดตและล็อกไฟล์ thaicode.lock ด้วย thc pkg lock ก่อนรันใน CI

<a id="e802"></a>
## E802
- **Stage:** `pkg_lock` | **Exit Code:** `65`
- **Cause:** ชื่อแพ็กเกจละเมิดกฎ Unicode NFC / UTS #39 หรือพบอักขระสับสน
- **How to Fix:** ใช้ชื่อแพ็กเกจ @namespace/name แบบ NFC สคริปต์เดียว ปราศจาก BiDi/Cf หรือการปลอมสับสน

<a id="e803"></a>
## E803
- **Stage:** `pkg_lock` | **Exit Code:** `65`
- **Cause:** เมทาดาต้า TUF-lite ไม่ผ่านเกณฑ์ป้องกัน Rollback/Freeze/Mix-and-Match
- **How to Fix:** ตรวจสอบ meta-version, expires-at และ snapshot-sha256 จากแหล่งที่ลงนามถูกต้อง

<a id="e804"></a>
## E804
- **Stage:** `pkg_lock` | **Exit Code:** `65`
- **Cause:** แหล่งที่มาแพ็กเกจไม่ปลอดภัย (Git ไม่ใช่ 40-char SHA หรือ fingerprint เปลี่ยน)
- **How to Fix:** ตรึง commit-id เป็นแฮช SHA 40 ตัวอักษรเต็ม และตรวจสอบก่อนใช้ --allow-fork-replace

<a id="e805"></a>
## E805
- **Stage:** `pkg_lock` | **Exit Code:** `65`
- **Cause:** การดาวน์โหลดแพ็กเกจละเมิดโหมด --offline, HTTPS หรือขนาดเกิน size ที่ลงนาม
- **How to Fix:** ตรวจสอบนโยบายเครือข่าย HTTPS หรือใช้แคชออฟไลน์ที่ยืนยันแฮชแล้ว

<a id="e806"></a>
## E806
- **Stage:** `pkg_lock` | **Exit Code:** `70`
- **Cause:** ลายเซ็น Minisign ED (prehashed) หรือ archive-sha256 หรือ trusted-comment ไม่ผ่าน
- **How to Fix:** ปฏิเสธอาร์ไคฟ์ทันทีและตรวจลายเซ็นด้วย Root Public Key แบบ out-of-band

<a id="e807"></a>
## E807
- **Stage:** `pkg_lock` | **Exit Code:** `70`
- **Cause:** ตรวจพบรายการต้องห้ามระหว่างคลายอาร์ไคฟ์แบบ Fail-Closed (Symlink/Hardlink/Traversal/ชนชื่อ)
- **How to Fix:** ปฏิเสธแพ็กเกจและรายงานปัญหาความปลอดภัยของอาร์ไคฟ์ต้นทาง

<a id="e808"></a>
## E808
- **Stage:** `pkg_lock` | **Exit Code:** `70`
- **Cause:** ค่า tree-sha256 หลังคลายอาร์ไคฟ์ไม่ตรงหรือการย้ายเข้า Local CAS แบบอะตอมล้มเหลว
- **How to Fix:** ปฏิเสธการติดตั้งและตรวจความสมบูรณ์ของไฟล์ทั้งหมดด้วย thc pkg verify

<a id="e809"></a>
## E809
- **Stage:** `pkg_lock` | **Exit Code:** `65`
- **Cause:** ปฏิเสธแพ็กเกจที่พยายามรันสคริปต์หลังติดตั้ง (build-policy != "none")
- **How to Fix:** แพ็กเกจ ThaiCode v2.1 บังคับ build-policy = "none" โดยห้ามรันสคริปต์อัตโนมัติ

<a id="e820"></a>
## E820
- **Stage:** `bilingual_ir` | **Exit Code:** `65`
- **Cause:** รูปแบบผลลัพธ์ --format ไม่รองรับหรือเกินเพดานความปลอดภัย SARIF 2.1.0
- **How to Fix:** ใช้รูปแบบ json หรือ sarif และคุมขนาดผลลัพธ์ไม่เกิน 10 MB / 25,000 รายการ

<a id="e821"></a>
## E821
- **Stage:** `bilingual_ir` | **Exit Code:** `70`
- **Cause:** ตรวจพบความคลาดเคลื่อนของขอบเขต Extended Grapheme Cluster ระหว่างคำนวณ Inlay Hint
- **How to Fix:** หยุดและรายงานบั๊กพร้อมซอร์สโค้ดที่มีสระ/วรรณยุกต์ไทยหรืออีโมจินอก BMP

<a id="e822"></a>
## E822
- **Stage:** `bilingual_ir` | **Exit Code:** `65`
- **Cause:** เอกสารเปลี่ยนรุ่นระหว่างประมวลผล Inlay Hint หรือ Canonical AST
- **How to Fix:** ส่งคำขอใหม่ด้วยรุ่นเอกสารล่าสุด (LSP ContentModified)

<a id="e840"></a>
## E840
- **Stage:** `agent_mcp` | **Exit Code:** `70`
- **Cause:** แฮช SHA-256 ของนิยามเครื่องมือ MCP ไม่ตรงกับค่าที่ปักหมุด (Tool Pinning Mismatch)
- **How to Fix:** หยุดการเชื่อมต่อทันทีเพื่อป้องกันการสับเปลี่ยนสคีมาเครื่องมือ (Tool Rug-Pull)

<a id="e841"></a>
## E841
- **Stage:** `agent_mcp` | **Exit Code:** `65`
- **Cause:** พารามิเตอร์คำขอ MCP ละเมิด JSON Schema 2020-12 (additionalProperties: false)
- **How to Fix:** ส่งเฉพาะฟิลด์ที่กำหนดไว้ใน inputSchema ของเครื่องมือเท่านั้น

<a id="e842"></a>
## E842
- **Stage:** `agent_mcp` | **Exit Code:** `65`
- **Cause:** Opaque Handle ของเซสชัน DAP Read-Only ไม่ถูกต้องหรือหมดอายุ
- **How to Fix:** สร้างเซสชันตรวจค่าแบบอ่านอย่างเดียวใหม่ผ่าน Opaque Handle UUIDv4

<a id="e843"></a>
## E843
- **Stage:** `agent_mcp` | **Exit Code:** `65`
- **Cause:** เซสชันเอเจนต์เกินเพดานงบประมาณอะตอม (Lyapunov Budget Cap)
- **How to Fix:** ลดจำนวนคำสั่ง/เชื้อเพลิง/ขนาดข้อมูล หรือเปิดเซสชันใหม่ภายใต้ขอบเขตที่อนุมัติ

<a id="e860"></a>
## E860
- **Stage:** `crypto_wit` | **Exit Code:** `65`
- **Cause:** สัญญา WIT ไม่ตรงรุ่น lockstep หรือไม่ผ่านการตรวจสคีมา
- **How to Fix:** ตรวจสอบรุ่น thaicode-plugin.wit / thaicode-crypto.wit ให้ตรงรุ่นเอนจิน

<a id="e861"></a>
## E861
- **Stage:** `crypto_wit` | **Exit Code:** `65`
- **Cause:** โครงสร้างซองเข้ารหัส (Sealed Envelope) ไม่ถูกต้องหรือ AAD เกินขนาดสูงสุด
- **How to Fix:** ใช้ซองปิดผนึกมาตรฐานโดยไม่ระบุ nonce ดิบเองและคุมขนาด AAD ตามสัญญา

<a id="e862"></a>
## E862
- **Stage:** `crypto_wit` | **Exit Code:** `70`
- **Cause:** การตรวจลายเซ็นแบบเข้มงวด (verify_strict) ไม่ผ่าน
- **How to Fix:** ปฏิเสธลายเซ็นที่ไม่สมบูรณ์หรือมีคุณสมบัติ malleable และตรวจแหล่งที่มา

---

## CLI, I/O, OS & Internal Exit Codes
| Exit Code | Stage | Meaning | Recommended Agent Action |
| :---: | :--- | :--- | :--- |
| `0` | `ok` | Success | Proceed |
| `64` | `cli` | CLI usage / reserved flag / non-TTY REPL | Fix CLI flags or use run/check |
| `65` | `code` | Any .thc code error (E101-E507) | Repair .thc code (max 3 iterations) |
| `66` | `io` | File missing, is directory, or invalid UTF-8 input | Fix file path or UTF-8 encoding |
| `70` | `internal` | Interpreter internal bug (THC-INT-*) | STOP immediately and report bug (do NOT loop-edit .thc) |
| `71` | `os` | OS / permission / environment failure | Inspect OS permissions/environment |
| `101` | `panic` | Fatal engine panic (reserved for Rust) | STOP immediately and report bug |
| `124` | `timeout` | Wall-clock --timeout exceeded | Inspect infinite loop or raise --timeout |
