# โฟลเดอร์รายงานผลประเมิน (`reports/`)

เมื่อรันคำสั่ง:

```powershell
python -B benchmarks\thaicode-bench\harness\thc_bench.py --evaluate <submission.jsonl> --out-dir benchmarks\thaicode-bench\reports\<run_name>
```

ระบบจะสร้างไฟล์รายงาน 3 รูปแบบไว้ในโฟลเดอร์ปลายทาง:
1. `scorecard.json` — สรุปตัวชี้วัดทั้ง 4 แกน อนุกรมวิธานความล้มเหลว 7 หมวด และผลรายข้อแบบละเอียด
2. `per_task.csv` — ตารางผลประเมินรายข้อ (`UTF-8`) พร้อมนำเข้าสเปรดชีตหรือสคริปต์วิเคราะห์
3. `report.md` — รายงานสรุป Markdown Scorecard พร้อมตารางสรุปตัวชี้วัด
