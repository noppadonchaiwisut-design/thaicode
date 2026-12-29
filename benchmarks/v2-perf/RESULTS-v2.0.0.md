# ThaiCode v2.0.0 — 5-Phase x 7-Workload Real Benchmark Report

- **Platform:** `Windows-11-10.0.26300-SP0`
- **Python Reference:** `v1.2.0` (`Python 3.15.2`)
- **Rust Native Release Binary:** `thc.exe` (`5,160,960` bytes)
- **Methodology:** 1 warmup + measured iterations per workload; each workload reported separately (never averaged across workloads); Windows `GetProcessMemoryInfo` (`PeakWorkingSetSize` & `PeakPagefileUsage`).

| Workload | Python Med (ms) | Rust Med (ms) | Speedup | Python Peak RSS (MiB) | Rust Peak RSS (MiB) | Rust Peak Commit (MiB) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cold Startup (`thc --version`) | 783.04 | 18.82 | **41.60x** | 32.89 | 5.52 | 0.99 |
| Lex + Parse + Resolve (`thc check`, ~400 lines Thai) | 760.66 | 20.57 | **36.97x** | 32.84 | 6.23 | 1.85 |
| Tight Arithmetic Loop (50,000 iterations) | 1113.92 | 43.87 | **25.39x** | 32.85 | 6.09 | 1.02 |
| Recursive Call Overhead (`fib(22)`) | 1324.77 | 44.66 | **29.67x** | 32.78 | 6.11 | 1.03 |
| Thai UTF-8 String + ThaiDict + Collation (500 keys) | 661.50 | 20.58 | **32.15x** | 32.78 | 6.27 | 1.45 |
| Exact GDA Decimal VAT 7% (`มาตรฐาน/เงินบาท`, 500 ops) | 683.31 | 25.40 | **26.90x** | 32.60 | 7.26 | 2.78 |
| SQLite `:memory:` CRUD + Query (`มาตรฐาน/ฐานข้อมูล`, 300 rows) | 645.99 | 21.91 | **29.49x** | 32.72 | 7.19 | 1.54 |
