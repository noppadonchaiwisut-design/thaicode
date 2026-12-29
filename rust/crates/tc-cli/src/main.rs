//! `thc` — ThaiCode v2.0.0 Native Rust CLI (`CLI Contract v1.0`).
//!
//! Subcommands: `run`, `check` (+ `--migrate`), `repl`, `version`, `doctor`, `fmt`,
//! `test`, `doctest`, `lsp`, `dap`, `mcp`, `engine`, plus shorthand `thc <file.thc>`.
//! Exit codes: `0, 64, 65, 66, 70, 71, 101, 124`.

#![forbid(unsafe_code)]

mod dap;
mod engine;
mod lsp;
mod mcp;
mod pkg;

use std::io::{self, BufRead, Read, Write};
use std::num::NonZeroU64;
use std::path::{Path, PathBuf};
use std::process::ExitCode as StdExitCode;
use serde_json::json;
use tc_compiler::compile_source;
use tc_compiler::resolver::resolve_program;
use tc_core::error::Diagnostic;
use tc_core::host::{HostEnv, HttpRequestData, HttpResponseData};
use tc_core::limits::SecurityLimitsConfig;
use tc_core::{ExitCode, CLI_CONTRACT_VERSION, LANG_SPEC_VERSION, TOOL_VERSION, UNICODE_PINNED_VERSION};
use tc_host_native::{NativeHost, NativeSqliteManager, NetPolicy, ShutdownCoordinator};
use tc_service::{
    collect_markdown_files, export_canonical_ast_json, extract_doctest_blocks,
    format_diagnostic_ascii, render_sarif_210, render_virtual_english_view, ALL_57_STDLIB_APIS,
};
use tc_stdlib::register_all_stdlib;
use tc_syntax::fmt::{format_source, EolPolicy, DEFAULT_MAX_WIDTH};
use tc_syntax::migrate::migrate_source;
use tc_syntax::parser::parse_source_collecting;
use tc_vm::Vm;

fn main() -> StdExitCode {
    let result = std::panic::catch_unwind(run_cli);
    match result {
        Ok(code) => StdExitCode::from(code.as_i32() as u8),
        Err(_) => {
            let _ = writeln!(io::stderr(), "THC-INT-PANIC: เกิดข้อผิดพลาดร้ายแรงภายในเอนจิน (Rust Panic)");
            StdExitCode::from(ExitCode::Panic.as_i32() as u8)
        }
    }
}

fn run_cli() -> ExitCode {
    let _ = ShutdownCoordinator::global().install_windows_ctrl_handler();
    let raw_args: Vec<String> = std::env::args().skip(1).collect();

    if raw_args.is_empty() {
        print_help();
        return ExitCode::Ok;
    }

    // Pre-scan `--engine=<val>` and `--engine <val>` anywhere before `--` so both
    // `thc --engine python run ...`, `thc run --engine=python ...`, and `thc --engine python --version` work consistently.
    let mut engine_override: Option<engine::EngineKind> = None;
    let mut cleaned_args: Vec<String> = Vec::with_capacity(raw_args.len());
    {
        let mut idx = 0usize;
        let mut after_dd = false;
        while idx < raw_args.len() {
            let a = &raw_args[idx];
            if !after_dd {
                if a == "--" {
                    after_dd = true;
                    cleaned_args.push(a.clone());
                    idx = idx.saturating_add(1);
                    continue;
                }
                if let Some(eng_str) = a.strip_prefix("--engine=") {
                    match engine::EngineKind::parse(eng_str) {
                        Some(k) => engine_override = Some(k),
                        None => return emit_cli_usage(&format!("ไม่รู้จักเอนจิน \"{}\" (รองรับ rust หรือ python)", eng_str), raw_args.iter().any(|x| x == "--json")),
                    }
                    idx = idx.saturating_add(1);
                    continue;
                }
                if a == "--engine" {
                    if idx.saturating_add(1) >= raw_args.len() {
                        return emit_cli_usage("กรุณาระบุชื่อเอนจินหลัง --engine (rust หรือ python)", raw_args.iter().any(|x| x == "--json"));
                    }
                    match engine::EngineKind::parse(&raw_args[idx.saturating_add(1)]) {
                        Some(k) => engine_override = Some(k),
                        None => return emit_cli_usage(&format!("ไม่รู้จักเอนจิน \"{}\" (รองรับ rust หรือ python)", raw_args[idx.saturating_add(1)]), raw_args.iter().any(|x| x == "--json")),
                    }
                    idx = idx.saturating_add(2);
                    continue;
                }
            }
            cleaned_args.push(a.clone());
            idx = idx.saturating_add(1);
        }
    }

    // Parse leading global flags before subcommand (matches v1.2.0 `--json fmt` / `--allow-net run`)
    let mut json_mode = false;
    let mut no_input = false;
    let mut timeout_sec: Option<f64> = None;
    let mut max_fuel: Option<u64> = None;
    let mut allow_net = false;
    let mut allow_net_csv: Option<String> = None;
    let mut wants_version = false;
    let mut rest: Vec<String> = Vec::new();

    let mut i = 0usize;
    let mut subcmd: Option<String> = None;
    while i < cleaned_args.len() {
        let arg = &cleaned_args[i];
        if subcmd.is_some() {
            rest.push(arg.clone());
            i = i.saturating_add(1);
            continue;
        }
        if arg == "--" {
            rest.extend_from_slice(&cleaned_args[i..]);
            break;
        }
        if arg == "-c" && i.saturating_add(1) < cleaned_args.len() {
            // Top-level inline execution `thc -c "<code>" [--timeout N]`
            rest.extend_from_slice(&cleaned_args[i..]);
            break;
        }
        if arg == "-h" || arg == "--help" {
            print_help();
            return ExitCode::Ok;
        }
        if arg == "--version" || arg == "-V" {
            wants_version = true;
            i = i.saturating_add(1);
            continue;
        }
        if arg == "--json" {
            json_mode = true;
            i = i.saturating_add(1);
            continue;
        }
        if arg == "--no-input" {
            no_input = true;
            i = i.saturating_add(1);
            continue;
        }
        if arg == "--allow-net" {
            allow_net = true;
            i = i.saturating_add(1);
            continue;
        }
        if let Some(csv) = arg.strip_prefix("--allow-net=") {
            allow_net = true;
            allow_net_csv = Some(csv.to_string());
            i = i.saturating_add(1);
            continue;
        }
        if arg == "--timeout" && i.saturating_add(1) < cleaned_args.len() {
            match cleaned_args[i.saturating_add(1)].parse::<f64>() {
                Ok(v) if v > 0.0 && v.is_finite() => timeout_sec = Some(v),
                _ => return emit_cli_usage("ค่า --timeout ไม่ถูกต้อง", json_mode),
            }
            i = i.saturating_add(2);
            continue;
        }
        if arg == "--max-fuel" && i.saturating_add(1) < cleaned_args.len() {
            match cleaned_args[i.saturating_add(1)].parse::<u64>() {
                Ok(v) if v > 0 => max_fuel = Some(v),
                _ => return emit_cli_usage("ค่า --max-fuel ต้องเป็นจำนวนเต็มบวก > 0", json_mode),
            }
            i = i.saturating_add(2);
            continue;
        }
        if arg.starts_with('-') && arg != "-" {
            return emit_cli_usage(&format!("ไม่รู้จักแฟล็ก \"{}\"", arg), json_mode);
        }
        subcmd = Some(arg.clone());
        i = i.saturating_add(1);
    }

    // Handle `thc engine ...` directly before engine delegation so rollback works even when pinned to python
    if subcmd.as_deref() == Some("engine") {
        return engine::cmd_engine(&rest, json_mode);
    }

    // Check Dual-Engine selection (CLI flag > THAICODE_ENGINE > engine.pin > default rust)
    // Applies consistently to `--version`/`-V`, `version`, `run`, `check`, `fmt`, `test`, `doctest`, etc.
    if !matches!(subcmd.as_deref(), Some("lsp" | "dap" | "mcp" | "pkg" | "ast")) {
        let (selected_engine, _) = engine::resolve_engine(engine_override);
        if selected_engine == engine::EngineKind::Python {
            return engine::delegate_to_python_engine(&raw_args);
        }
    }

    if wants_version {
        return cmd_version(json_mode);
    }

    let Some(cmd) = subcmd else {
        if rest.is_empty() {
            print_help();
            return ExitCode::Ok;
        }
        return cmd_run(&rest, json_mode, no_input, timeout_sec, max_fuel, allow_net, allow_net_csv.as_deref());
    };

    match cmd.as_str() {
        "help" => {
            print_help();
            ExitCode::Ok
        }
        "version" => {
            let j = json_mode || rest.iter().any(|a| a == "--json");
            cmd_version(j)
        }
        "doctor" => {
            let j = json_mode || rest.iter().any(|a| a == "--json");
            cmd_doctor(j)
        }
        "run" => cmd_run(&rest, json_mode, no_input, timeout_sec, max_fuel, allow_net, allow_net_csv.as_deref()),
        "check" => cmd_check(&rest, json_mode),
        "fmt" => cmd_fmt(&rest, json_mode),
        "test" => cmd_test(&rest, json_mode, timeout_sec, max_fuel),
        "doctest" => cmd_doctest(&rest, json_mode),
        "repl" => cmd_repl(&rest, no_input),
        "lsp" => lsp::run_lsp_stdio(),
        "dap" => dap::run_dap_stdio(),
        "mcp" => mcp::run_mcp_cli(&rest),
        "pkg" => pkg::cmd_pkg(&rest, json_mode),
        "ast" => cmd_ast(&rest, json_mode),
        "engine" => engine::cmd_engine(&rest, json_mode),
        "update" | "bugreport" => {
            emit_cli_usage(&format!("คำสั่ง \"{}\" จองชื่อไว้สำหรับรุ่นถัดไป", cmd), json_mode)
        }
        _ => {
            // Shorthand: `thc <file.thc> [args...]` -> `thc run <file.thc> [args...]`
            let mut full = Vec::with_capacity(rest.len().saturating_add(1));
            full.push(cmd);
            full.extend(rest);
            cmd_run(&full, json_mode, no_input, timeout_sec, max_fuel, allow_net, allow_net_csv.as_deref())
        }
    }
}

fn print_help() {
    let _ = writeln!(
        io::stdout(),
        "ไทยโค้ด (ThaiCode) v{} — เอนจิน Rust Native (lang {}, cli-contract {})\n\n\
         การใช้งาน:\n  thc <คำสั่ง> [ตัวเลือก] [--] <ไฟล์.thc | ->\n\n\
         คำสั่งหลัก:\n  \
           run       รันไฟล์ .thc หรืออ่านจาก stdin (-)\n  \
           check     ตรวจไวยากรณ์และขอบเขต (--migrate เพื่อย้ายโค้ด)\n  \
           fmt       จัดรูปแบบโค้ดมาตรฐาน (--check / --write)\n  \
           test      รันชุดทดสอบ (TAP v14 / NDJSON)\n  \
           doctest   ตรวจตัวอย่างโค้ดในเอกสาร Markdown (--show-coverage)\n  \
           repl      เปิดโหมดโต้ตอบทีละบรรทัด\n  \
           doctor    ตรวจสุขภาพสภาพแวดล้อมและรันไทม์\n  \
           version   แสดงรุ่นโปรแกรมและเอนจิน\n  \
           lsp       เปิดเซิร์ฟเวอร์ภาษา LSP 3.17 (stdio)\n  \
           dap       เปิดเซิร์ฟเวอร์ดีบัก DAP ภาษาไทย (stdio)\n  \
           mcp       เปิดเซิร์ฟเวอร์ MCP แบบฝังตัว (stdio)\n  \
           pkg       จัดการแพ็กเกจไฟล์สถิตลงลายเซ็นและ thaicode.lock v1.0 (init|lock|fetch|verify|list)\n  \
           ast       ส่งออก Canonical AST IR (--format=canonical-json | --format=virtual-en)\n  \
           engine    จัดการการสลับเอนจินและย้อนกลับในคำสั่งเดียว (status|pin|unpin)"
        , TOOL_VERSION, LANG_SPEC_VERSION, CLI_CONTRACT_VERSION
    );
}

fn emit_cli_usage(msg: &str, json_mode: bool) -> ExitCode {
    if json_mode {
        let diag = Diagnostic::new("THC-CLI-USAGE", "cli", msg, "รัน thc --help เพื่อดูคู่มือ");
        let payload = json!({
            "schema_version": "1.0",
            "command": "cli",
            "ok": false,
            "exit_code": 64,
            "diagnostics": [diag],
        });
        let _ = writeln!(io::stdout(), "{}", payload);
    } else {
        let _ = writeln!(io::stderr(), "[THC-CLI-USAGE] {}", msg);
    }
    ExitCode::UsageError
}

fn cmd_version(json_mode: bool) -> ExitCode {
    if json_mode {
        let payload = json!({
            "schema_version": "1.0",
            "tool": {
                "name": "thc",
                "version": TOOL_VERSION,
                "engine": "rust",
                "engine_version": "rustc 1.101.0"
            },
            "lang_spec": LANG_SPEC_VERSION,
            "cli_contract": CLI_CONTRACT_VERSION
        });
        let _ = writeln!(io::stdout(), "{}", payload);
    } else {
        let _ = writeln!(
            io::stdout(),
            "thc {} (lang {}, cli-contract {}, engine rust)",
            TOOL_VERSION, LANG_SPEC_VERSION, CLI_CONTRACT_VERSION
        );
    }
    ExitCode::Ok
}

fn cmd_doctor(json_mode: bool) -> ExitCode {
    let sqlite_ver = NativeSqliteManager::sqlite_version();
    if json_mode {
        let payload = json!({
            "schema_version": "1.0",
            "command": "doctor",
            "ok": true,
            "exit_code": 0,
            "engine": "rust",
            "tool_version": TOOL_VERSION,
            "lang_spec": LANG_SPEC_VERSION,
            "unicode_version": UNICODE_PINNED_VERSION,
            "sqlite_version": sqlite_ver,
            "os": std::env::consts::OS,
            "arch": std::env::consts::ARCH
        });
        let _ = writeln!(io::stdout(), "{}", payload);
    } else {
        let _ = writeln!(
            io::stdout(),
            "ThaiCode Doctor (v{} / engine rust)\n  OS/Arch:  {}/{}\n  Unicode:  UCD {} (WTT 2.0 pre-NFC)\n  SQLite:   {}\n  Thai Ruler: ก ข ค | น้ำ ปู่ กี่ | [OK]",
            TOOL_VERSION,
            std::env::consts::OS,
            std::env::consts::ARCH,
            UNICODE_PINNED_VERSION,
            sqlite_ver
        );
    }
    ExitCode::Ok
}

fn read_source_target(target: &str, json_mode: bool, command: &str) -> Result<(String, PathBuf, String), ExitCode> {
    if target == "-" {
        let mut buf = Vec::new();
        if io::stdin().read_to_end(&mut buf).is_err() {
            return Err(emit_io_error("ไม่สามารถอ่านซอร์สโค้ดจาก stdin ได้", target, json_mode, command));
        }
        let text = String::from_utf8(buf).map_err(|_| {
            emit_io_error("ข้อมูลจาก stdin ไม่ใช่ UTF-8 ที่ถูกต้อง", target, json_mode, command)
        })?;
        let cwd = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
        return Ok((text, cwd, String::from("<stdin>")));
    }

    let path = PathBuf::from(target);
    if !path.exists() {
        return Err(emit_io_error(&format!("ไม่พบไฟล์ \"{}\"", target), target, json_mode, command));
    }
    if path.is_dir() {
        return Err(emit_io_error(&format!("\"{}\" เป็นโฟลเดอร์ ไม่ใช่ไฟล์ .thc", target), target, json_mode, command));
    }
    let bytes = std::fs::read(&path).map_err(|e| {
        emit_io_error(&format!("อ่านไฟล์ \"{}\" ไม่สำเร็จ: {}", target, e), target, json_mode, command)
    })?;
    let text = String::from_utf8(bytes).map_err(|_| {
        emit_io_error(&format!("ไฟล์ \"{}\" ไม่ใช่การเข้ารหัส UTF-8", target), target, json_mode, command)
    })?;
    let root = path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .map(Path::to_path_buf)
        .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")));
    Ok((text, root, target.to_string()))
}

fn emit_io_error(msg: &str, target: &str, json_mode: bool, command: &str) -> ExitCode {
    if json_mode {
        let diag = Diagnostic::new("THC-IO-READ", "io", msg, "ตรวจสอบพาธไฟล์และการเข้ารหัส UTF-8");
        let payload = json!({
            "schema_version": "1.0",
            "command": command,
            "ok": false,
            "exit_code": 66,
            "target": target,
            "diagnostics": [diag],
        });
        let _ = writeln!(io::stdout(), "{}", payload);
    } else {
        let _ = writeln!(io::stderr(), "[THC-IO-READ] {}", msg);
    }
    ExitCode::IoError
}

fn emit_diagnostic_human(d: &Diagnostic) {
    if let Some(sp) = d.span {
        let file = d.file.as_deref().unwrap_or("<input>");
        let _ = writeln!(
            io::stderr(),
            "[{}] {}:{}:{} ({}): {}",
            d.code, file, sp.line, sp.display_col, d.stage, d.message
        );
    } else {
        let _ = writeln!(io::stderr(), "[{}] ({}): {}", d.code, d.stage, d.message);
    }
    if !d.hint.is_empty() {
        let _ = writeln!(io::stderr(), "  คำแนะนำ: {}", d.hint);
    }
}

fn cmd_run(
    args: &[String],
    mut json_mode: bool,
    mut no_input: bool,
    mut timeout_sec: Option<f64>,
    mut max_fuel: Option<u64>,
    mut allow_net: bool,
    allow_net_csv_init: Option<&str>,
) -> ExitCode {
    let mut allow_net_csv = allow_net_csv_init.map(String::from);
    let mut target: Option<String> = None;
    let mut inline_code: Option<String> = None;
    let mut i = 0usize;
    let mut after_dd = false;

    while i < args.len() {
        let a = &args[i];
        if !after_dd {
            if a == "--" {
                after_dd = true;
                i = i.saturating_add(1);
                continue;
            }
            if a == "-c" && i.saturating_add(1) < args.len() {
                inline_code = Some(args[i.saturating_add(1)].clone());
                i = i.saturating_add(2);
                continue;
            }
            if a == "-h" || a == "--help" {
                print_help();
                return ExitCode::Ok;
            }
            if a == "--json" {
                json_mode = true;
                i = i.saturating_add(1);
                continue;
            }
            if a == "--no-input" {
                no_input = true;
                i = i.saturating_add(1);
                continue;
            }
            if a == "--allow-net" {
                allow_net = true;
                i = i.saturating_add(1);
                continue;
            }
            if let Some(csv) = a.strip_prefix("--allow-net=") {
                allow_net = true;
                allow_net_csv = Some(csv.to_string());
                i = i.saturating_add(1);
                continue;
            }
            if a == "--timeout" && i.saturating_add(1) < args.len() {
                match args[i.saturating_add(1)].parse::<f64>() {
                    Ok(v) if v > 0.0 && v.is_finite() => timeout_sec = Some(v),
                    _ => return emit_cli_usage("ค่า --timeout ไม่ถูกต้อง", json_mode),
                }
                i = i.saturating_add(2);
                continue;
            }
            if a == "--max-fuel" && i.saturating_add(1) < args.len() {
                match args[i.saturating_add(1)].parse::<u64>() {
                    Ok(v) if v > 0 => max_fuel = Some(v),
                    _ => return emit_cli_usage("ค่า --max-fuel ต้องมากกว่า 0", json_mode),
                }
                i = i.saturating_add(2);
                continue;
            }
            if a.starts_with('-') && a != "-" {
                return emit_cli_usage(&format!("ไม่รู้จักตัวเลือก \"{}\" ของ thc run", a), json_mode);
            }
        }
        if target.is_none() {
            target = Some(a.clone());
        }
        i = i.saturating_add(1);
    }

    let (src, project_root, display_name, target_str) = if let Some(code_str) = inline_code {
        let cwd = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
        (code_str, cwd, String::from("<inline>"), String::from("-c"))
    } else {
        let Some(t_str) = target else {
            return emit_cli_usage("กรุณาระบุไฟล์ .thc, '-c <code>' หรือ '-' สำหรับ thc run", json_mode);
        };
        match read_source_target(&t_str, json_mode, "run") {
            Ok((s, r, d)) => (s, r, d, t_str),
            Err(code) => return code,
        }
    };

    let mut limits = SecurityLimitsConfig::cli_defaults();
    if let Some(mf) = max_fuel {
        limits.explicit_fuel_limit = NonZeroU64::new(mf);
    } else if timeout_sec.is_some() {
        // When user explicitly specifies `--timeout` without `--max-fuel`, let wall-clock
        // `--timeout` govern termination (Exit 124) rather than tripping the 5M step cap early
        // because native Rust executes >100M steps/sec.
        limits.max_fuel_steps = NonZeroU64::new(u64::MAX).unwrap();
    }

    let net_policy = NetPolicy::from_flag(allow_net, allow_net_csv.as_deref());
    let mut host = NativeHost::new(project_root, net_policy, timeout_sec, json_mode);
    host.no_input = no_input;

    let mut vm = Vm::new(limits);
    register_all_stdlib(&mut vm);

    let res = compile_source(&src).and_then(|prog| vm.execute_program(prog, Some(display_name.clone()), &mut host));

    match res {
        Ok(_) => {
            if json_mode {
                let payload = json!({
                    "schema_version": "1.0",
                    "command": "run",
                    "ok": true,
                    "exit_code": 0,
                    "target": target_str,
                    "stdout": host.captured_stdout,
                    "stderr": host.captured_stderr,
                    "diagnostics": []
                });
                let _ = writeln!(io::stdout(), "{}", payload);
            }
            ExitCode::Ok
        }
        Err(mut diag) => {
            if diag.file.is_none() {
                diag.file = Some(display_name);
            }
            let ec = diag.exit_code();
            if json_mode {
                let payload = json!({
                    "schema_version": "1.0",
                    "command": "run",
                    "ok": false,
                    "exit_code": ec.as_i32(),
                    "target": target_str,
                    "stdout": host.captured_stdout,
                    "stderr": host.captured_stderr,
                    "diagnostics": [diag]
                });
                let _ = writeln!(io::stdout(), "{}", payload);
            } else {
                emit_diagnostic_human(&diag);
            }
            ec
        }
    }
}

fn emit_format_e820(cmd: &str, msg: &str, json_mode: bool) -> ExitCode {
    let d = Diagnostic::new(
        "E820",
        "bilingual_ir",
        msg,
        "ระบุค่า --format ที่รองรับตามสัญญา CLI v1.0 / v2.1",
    )
    .with_span(None, tc_core::SourceSpan::point(1, 1, 1, 0))
    .with_meta("bilingual_ir", "invalid_output_format", false);
    if json_mode {
        let payload = json!({
            "schema_version": "1.0",
            "command": cmd,
            "ok": false,
            "exit_code": 65,
            "diagnostics": [d]
        });
        let _ = writeln!(io::stdout(), "{}", payload);
    } else {
        emit_diagnostic_human(&d);
    }
    ExitCode::CodeError
}

fn cmd_check(args: &[String], mut json_mode: bool) -> ExitCode {
    let mut migrate = false;
    let mut apply = false;
    let mut sarif_mode = false;
    let mut ascii_diag = false;
    let mut target: Option<String> = None;
    let mut inline_code: Option<String> = None;
    let mut after_dd = false;
    let mut i = 0usize;

    while i < args.len() {
        let a = &args[i];
        if !after_dd {
            if a == "--" {
                after_dd = true;
                i = i.saturating_add(1);
                continue;
            }
            if a == "-c" && i.saturating_add(1) < args.len() {
                inline_code = Some(args[i.saturating_add(1)].clone());
                i = i.saturating_add(2);
                continue;
            }
            if a == "--json" {
                json_mode = true;
                i = i.saturating_add(1);
                continue;
            }
            if a == "--ascii-diagnostics" {
                ascii_diag = true;
                i = i.saturating_add(1);
                continue;
            }
            if let Some(fmt_val) = a.strip_prefix("--format=") {
                match fmt_val {
                    "json" => json_mode = true,
                    "sarif" => sarif_mode = true,
                    "text" => {}
                    other => {
                        return emit_format_e820(
                            "check",
                            &format!("ไม่รองรับรูปแบบ --format=\"{}\" (รองรับ text, json, sarif)", other),
                            json_mode,
                        );
                    }
                }
                i = i.saturating_add(1);
                continue;
            }
            if a == "--format" && i.saturating_add(1) < args.len() {
                match args[i.saturating_add(1)].as_str() {
                    "json" => json_mode = true,
                    "sarif" => sarif_mode = true,
                    "text" => {}
                    other => {
                        return emit_format_e820(
                            "check",
                            &format!("ไม่รองรับรูปแบบ --format \"{}\" (รองรับ text, json, sarif)", other),
                            json_mode,
                        );
                    }
                }
                i = i.saturating_add(2);
                continue;
            }
            if let Some(t_val) = a.strip_prefix("--timeout=") {
                if t_val.parse::<f64>().ok().filter(|v| v.is_finite() && *v > 0.0).is_none() {
                    return emit_cli_usage("ค่า --timeout ต้องเป็นตัวเลขมากกว่า 0", json_mode);
                }
                i = i.saturating_add(1);
                continue;
            }
            if a == "--timeout" && i.saturating_add(1) < args.len() {
                if args[i.saturating_add(1)]
                    .parse::<f64>()
                    .ok()
                    .filter(|v| v.is_finite() && *v > 0.0)
                    .is_none()
                {
                    return emit_cli_usage("ค่า --timeout ต้องเป็นตัวเลขมากกว่า 0", json_mode);
                }
                i = i.saturating_add(2);
                continue;
            }
            if a == "--migrate" {
                migrate = true;
                i = i.saturating_add(1);
                continue;
            }
            if a == "--apply" {
                apply = true;
                i = i.saturating_add(1);
                continue;
            }
            if a == "--dry-run" || a == "--check" || a == "--diff" || a == "--future-incompat" {
                i = i.saturating_add(1);
                continue;
            }
            if a.starts_with('-') && a != "-" {
                return emit_cli_usage(&format!("ไม่รู้จักตัวเลือก \"{}\" ของ thc check", a), json_mode);
            }
        }
        if target.is_none() {
            target = Some(a.clone());
        }
        i = i.saturating_add(1);
    }

    let (src, display_name, target_str) = if let Some(code_str) = inline_code {
        (code_str, String::from("<inline>"), String::from("-c"))
    } else {
        let Some(t_str) = target else {
            return emit_cli_usage("กรุณาระบุไฟล์ .thc, '-c <code>' หรือ '-' สำหรับ thc check", json_mode);
        };
        match read_source_target(&t_str, json_mode, "check") {
            Ok((s, _, d)) => (s, d, t_str),
            Err(code) => return code,
        }
    };

    if migrate {
        return match migrate_source(&src, 10) {
            Ok(mres) => {
                if apply && mres.changed && target_str != "-" {
                    if let Err(e) = std::fs::write(&target_str, mres.migrated.as_bytes()) {
                        return emit_io_error(&format!("เขียนไฟล์หลังย้ายโค้ดไม่สำเร็จ: {}", e), &target_str, json_mode, "check");
                    }
                }
                let pending = mres.changed && !apply;
                let ec = if pending { ExitCode::CodeError } else { ExitCode::Ok };
                if json_mode {
                    let payload = json!({
                        "schema_version": "1.0",
                        "command": "check",
                        "migrate": true,
                        "ok": !pending,
                        "exit_code": ec.as_i32(),
                        "target": target_str,
                        "changed": mres.changed,
                        "passes": mres.passes,
                        "patches": mres.patches,
                        "diagnostics": []
                    });
                    let _ = writeln!(io::stdout(), "{}", payload);
                } else if mres.changed {
                    let _ = writeln!(io::stdout(), "พบแพตช์ย้ายโค้ด {} รายการ ({} รอบ)", mres.patches.len(), mres.passes);
                }
                ec
            }
            Err(d) => {
                let ec = d.exit_code();
                if json_mode {
                    let payload = json!({
                        "schema_version": "1.0",
                        "command": "check",
                        "ok": false,
                        "exit_code": ec.as_i32(),
                        "target": target_str,
                        "diagnostics": [d]
                    });
                    let _ = writeln!(io::stdout(), "{}", payload);
                } else {
                    emit_diagnostic_human(&d);
                }
                ec
            }
        };
    }

    let parsed = parse_source_collecting(&src);
    let mut diags: Vec<Diagnostic> = parsed.errors;
    if diags.is_empty() {
        let resolved = resolve_program(&parsed.arena);
        diags.extend(resolved.errors);
    }
    for d in &mut diags {
        if d.file.is_none() {
            d.file = Some(display_name.clone());
        }
    }

    let ok = diags.is_empty();
    let ec = if ok { ExitCode::Ok } else { ExitCode::CodeError };
    if sarif_mode {
        match render_sarif_210(&target_str, &diags, ascii_diag) {
            Ok(sarif_json) => {
                let _ = writeln!(io::stdout(), "{}", sarif_json);
                return ec;
            }
            Err(d) => {
                emit_diagnostic_human(&d);
                return d.exit_code();
            }
        }
    }
    if json_mode {
        let payload = json!({
            "schema_version": "1.0",
            "command": "check",
            "ok": ok,
            "exit_code": ec.as_i32(),
            "target": target_str,
            "diagnostics": diags
        });
        let _ = writeln!(io::stdout(), "{}", payload);
    } else if !ok {
        for d in &diags {
            if ascii_diag {
                let _ = writeln!(io::stderr(), "{}", format_diagnostic_ascii(d));
            } else {
                emit_diagnostic_human(d);
            }
        }
    }
    ec
}

fn cmd_ast(args: &[String], mut json_mode: bool) -> ExitCode {
    let mut format_kind = String::from("canonical-json");
    let mut target: Option<String> = None;
    let mut inline_code: Option<String> = None;
    let mut after_dd = false;
    let mut i = 0usize;

    while i < args.len() {
        let a = &args[i];
        if !after_dd {
            if a == "--" {
                after_dd = true;
                i = i.saturating_add(1);
                continue;
            }
            if a == "-c" && i.saturating_add(1) < args.len() {
                inline_code = Some(args[i.saturating_add(1)].clone());
                i = i.saturating_add(2);
                continue;
            }
            if a == "--json" {
                json_mode = true;
                i = i.saturating_add(1);
                continue;
            }
            if let Some(v) = a.strip_prefix("--format=") {
                format_kind = v.to_string();
                i = i.saturating_add(1);
                continue;
            }
            if a == "--format" && i.saturating_add(1) < args.len() {
                format_kind = args[i.saturating_add(1)].clone();
                i = i.saturating_add(2);
                continue;
            }
            if a.starts_with('-') && a != "-" {
                return emit_cli_usage(&format!("ไม่รู้จักตัวเลือก \"{}\" ของ thc ast", a), json_mode);
            }
        }
        if target.is_none() {
            target = Some(a.clone());
        }
        i = i.saturating_add(1);
    }

    if format_kind != "canonical-json" && format_kind != "virtual-en" {
        return emit_format_e820(
            "ast",
            &format!("ไม่รองรับรูปแบบ \"{}\" ของ thc ast (รองรับ canonical-json หรือ virtual-en)", format_kind),
            json_mode,
        );
    }

    let (src, display_name, target_str) = if let Some(code_str) = inline_code {
        (code_str, String::from("<inline>"), String::from("-c"))
    } else {
        let Some(t_str) = target else {
            return emit_cli_usage("กรุณาระบุไฟล์ .thc, '-c <code>' หรือ '-' สำหรับ thc ast", json_mode);
        };
        match read_source_target(&t_str, json_mode, "ast") {
            Ok((s, _, d)) => (s, d, t_str),
            Err(code) => return code,
        }
    };

    if format_kind == "virtual-en" {
        let rendered = render_virtual_english_view(&src);
        let _ = write!(io::stdout(), "{}", rendered);
        return ExitCode::Ok;
    }

    match export_canonical_ast_json(&src, &display_name) {
        Ok(ir) => {
            let _ = writeln!(io::stdout(), "{}", ir);
            ExitCode::Ok
        }
        Err(diags) => {
            if json_mode || format_kind == "canonical-json" {
                let payload = json!({
                    "schema_version": "1.0",
                    "command": "ast",
                    "ok": false,
                    "exit_code": 65,
                    "target": target_str,
                    "diagnostics": diags
                });
                let _ = writeln!(io::stdout(), "{}", payload);
            } else {
                for d in &diags {
                    emit_diagnostic_human(d);
                }
            }
            ExitCode::CodeError
        }
    }
}

fn cmd_fmt(args: &[String], mut json_mode: bool) -> ExitCode {
    let mut check_only = false;
    let mut write_file = false;
    let mut eol = EolPolicy::Lf;
    let mut max_width = DEFAULT_MAX_WIDTH;
    let mut targets: Vec<String> = Vec::new();
    let mut i = 0usize;

    while i < args.len() {
        let a = &args[i];
        match a.as_str() {
            "--json" => json_mode = true,
            "--check" => check_only = true,
            "--write" | "-w" => write_file = true,
            "--eol" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                eol = match args[i].as_str() {
                    "lf" => EolPolicy::Lf,
                    "crlf" => EolPolicy::Crlf,
                    "preserve" => EolPolicy::Preserve,
                    other => return emit_cli_usage(&format!("ไม่รู้จัก --eol {}", other), json_mode),
                };
            }
            "--max-width" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                max_width = args[i].parse().unwrap_or(DEFAULT_MAX_WIDTH);
            }
            "--" => {
                targets.extend_from_slice(&args[i.saturating_add(1)..]);
                break;
            }
            _ if a.starts_with('-') && a != "-" => {
                return emit_cli_usage(&format!("ไม่รู้จักตัวเลือก \"{}\" ของ thc fmt", a), json_mode);
            }
            _ => targets.push(a.clone()),
        }
        i = i.saturating_add(1);
    }

    if targets.is_empty() {
        return emit_cli_usage("กรุณาระบุไฟล์ .thc หรือ '-' สำหรับ thc fmt", json_mode);
    }

    let mut any_needs_fmt = false;
    for t in &targets {
        let (src, _, _) = match read_source_target(t, json_mode, "fmt") {
            Ok(v) => v,
            Err(ec) => return ec,
        };
        match format_source(&src, max_width, eol) {
            Ok(res) => {
                if res.changed {
                    any_needs_fmt = true;
                }
                if write_file && t != "-" && res.changed {
                    if let Err(e) = std::fs::write(t, res.formatted.as_bytes()) {
                        return emit_io_error(&format!("เขียนไฟล์ \"{}\" ไม่สำเร็จ: {}", t, e), t, json_mode, "fmt");
                    }
                } else if !check_only && !write_file && !json_mode {
                    let _ = io::stdout().write_all(res.formatted.as_bytes());
                }
            }
            Err(d) => {
                let ec = d.exit_code();
                if json_mode {
                    let _ = writeln!(io::stdout(), "{}", json!({"schema_version":"1.0","command":"fmt","ok":false,"exit_code":ec.as_i32(),"diagnostics":[d]}));
                } else {
                    emit_diagnostic_human(&d);
                }
                return ec;
            }
        }
    }

    if check_only && any_needs_fmt {
        if json_mode {
            let _ = writeln!(io::stdout(), "{}", json!({"schema_version":"1.0","command":"fmt","ok":false,"exit_code":65,"code":"E643"}));
        }
        return ExitCode::CodeError;
    }
    if json_mode {
        let _ = writeln!(io::stdout(), "{}", json!({"schema_version":"1.0","command":"fmt","ok":true,"exit_code":0,"changed":any_needs_fmt}));
    }
    ExitCode::Ok
}

fn cmd_test(args: &[String], mut json_mode: bool, timeout_sec: Option<f64>, max_fuel: Option<u64>) -> ExitCode {
    let mut ndjson = false;
    let mut targets: Vec<PathBuf> = Vec::new();
    for a in args {
        match a.as_str() {
            "--json" => json_mode = true,
            "--ndjson" | "--format=ndjson" => ndjson = true,
            "--tap" | "--format=tap" => {}
            _ if a.starts_with('-') => {}
            _ => targets.push(PathBuf::from(a)),
        }
    }
    if targets.is_empty() {
        targets.push(PathBuf::from("."));
    }

    let mut files: Vec<PathBuf> = Vec::new();
    for t in &targets {
        if t.is_file() {
            files.push(t.clone());
        } else if t.is_dir() {
            collect_thc_tests(t, &mut files);
        }
    }
    files.sort();
    if files.is_empty() {
        if json_mode {
            let _ = writeln!(io::stdout(), "{}", json!({"schema_version":"1.0","command":"test","ok":false,"exit_code":65,"code":"E651"}));
        } else {
            let _ = writeln!(io::stderr(), "[E651] ไม่พบไฟล์ทดสอบ .thc");
        }
        return ExitCode::CodeError;
    }

    if !json_mode && !ndjson {
        let _ = writeln!(io::stdout(), "TAP version 14\n1..{}", files.len());
    }

    let mut passed = 0usize;
    let mut failed = 0usize;
    let mut saw_only_panic = false;
    for (idx, f) in files.iter().enumerate() {
        let name = f.to_string_lossy().replace('\\', "/");
        let Ok(src) = std::fs::read_to_string(f) else {
            failed = failed.saturating_add(1);
            continue;
        };
        let root = f.parent().unwrap_or_else(|| Path::new(".")).to_path_buf();
        let mut limits = SecurityLimitsConfig::cli_defaults();
        if let Some(mf) = max_fuel {
            limits.explicit_fuel_limit = NonZeroU64::new(mf);
        }
        let mut host = NativeHost::new(root, NetPolicy::default(), timeout_sec, true);
        let mut vm = Vm::new(limits);
        register_all_stdlib(&mut vm);
        let res = compile_source(&src).and_then(|p| vm.execute_program(p, Some(name.clone()), &mut host));
        match res {
            Ok(_) => {
                passed = passed.saturating_add(1);
                if ndjson {
                    let _ = writeln!(io::stdout(), "{}", json!({"schema":"thaicode.test.v1","event":"pass","file":name}));
                } else if !json_mode {
                    let _ = writeln!(io::stdout(), "ok {} - {}", idx.saturating_add(1), name);
                }
            }
            Err(d) => {
                if d.code == "E653" {
                    saw_only_panic = true;
                }
                failed = failed.saturating_add(1);
                if ndjson {
                    let _ = writeln!(io::stdout(), "{}", json!({"schema":"thaicode.test.v1","event":"fail","file":name,"code":d.code,"message":d.message}));
                } else if !json_mode {
                    let _ = writeln!(io::stdout(), "not ok {} - {} ([{}] {})", idx.saturating_add(1), name, d.code, d.message);
                }
            }
        }
    }

    let ec = if saw_only_panic {
        ExitCode::Panic
    } else if failed > 0 {
        ExitCode::CodeError
    } else {
        ExitCode::Ok
    };
    if json_mode {
        let _ = writeln!(io::stdout(), "{}", json!({"schema_version":"1.0","command":"test","ok":failed==0,"exit_code":ec.as_i32(),"passed":passed,"failed":failed}));
    }
    ec
}

fn collect_thc_tests(dir: &Path, out: &mut Vec<PathBuf>) {
    let Ok(entries) = std::fs::read_dir(dir) else { return };
    for e in entries.flatten() {
        let p = e.path();
        if p.is_dir() {
            collect_thc_tests(&p, out);
        } else if p.extension().and_then(|s| s.to_str()) == Some("thc") {
            let fname = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
            if fname.contains("test") || fname.contains("ทดสอบ") {
                out.push(p);
            }
        }
    }
}

struct DoctestHost {
    inner: NativeHost,
    clock_fixed: bool,
    mock_http: bool,
    _temp_dir: Option<PathBuf>,
}

impl Drop for DoctestHost {
    fn drop(&mut self) {
        if let Some(td) = &self._temp_dir {
            let _ = std::fs::remove_dir_all(td);
        }
    }
}

impl HostEnv for DoctestHost {
    fn write_stdout(&mut self, text: &str) -> Result<(), Diagnostic> {
        self.inner.write_stdout(text)
    }
    fn write_stderr(&mut self, text: &str) -> Result<(), Diagnostic> {
        self.inner.write_stderr(text)
    }
    fn monotonic_seconds(&self) -> f64 {
        if self.clock_fixed { 100.0 } else { self.inner.monotonic_seconds() }
    }
    fn now_unix_millis(&self) -> i64 {
        // Fixed 2026-12-27T12:00:00+07:00 (= 2026-12-27T05:00:00Z = 1798347600s)
        if self.clock_fixed { 1_798_347_600_000 } else { self.inner.now_unix_millis() }
    }
    fn load_module(&mut self, s: &str, f: Option<&str>) -> Result<tc_core::host::LoadedModuleSource, Diagnostic> {
        self.inner.load_module(s, f)
    }
    fn fs_exec(&mut self, op: tc_core::host::FsOp) -> Result<tc_core::host::FsResult, Diagnostic> {
        self.inner.fs_exec(op)
    }
    fn db_exec(&mut self, op: tc_core::host::DbOp) -> Result<tc_core::host::DbResult, Diagnostic> {
        self.inner.db_exec(op)
    }
    fn http_request(&mut self, req: HttpRequestData) -> Result<HttpResponseData, Diagnostic> {
        if self.mock_http {
            let path = req
                .url
                .strip_prefix("http://127.0.0.1:18080")
                .or_else(|| req.url.strip_prefix("http://mock.thaicode.local"))
                .unwrap_or("/");
            let body_json = if req.method.eq_ignore_ascii_case("POST") {
                let echo = String::from_utf8_lossy(req.body.as_deref().unwrap_or(&[])).into_owned();
                json!({ "ok": true, "path": path, "echo": echo }).to_string()
            } else {
                json!({ "ok": true, "path": path, "message": "สวัสดีจาก Mock HTTP" }).to_string()
            };
            return Ok(HttpResponseData {
                status: 200,
                headers: vec![(String::from("content-type"), String::from("application/json; charset=utf-8"))],
                body: body_json.into_bytes(),
            });
        }
        self.inner.http_request(req)
    }
    fn check_interrupt(&self) -> Option<tc_core::host::InterruptReason> {
        self.inner.check_interrupt()
    }
}

fn cmd_doctest(args: &[String], mut json_mode: bool) -> ExitCode {
    let mut show_coverage = false;
    let mut min_coverage: Option<f64> = None;
    let mut sandbox = String::from("native");
    let mut paths: Vec<PathBuf> = Vec::new();
    let mut i = 0usize;

    while i < args.len() {
        let a = &args[i];
        match a.as_str() {
            "--json" => json_mode = true,
            "--show-coverage" => show_coverage = true,
            "--min-coverage" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                min_coverage = args[i].parse::<f64>().ok();
            }
            "--timeout" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
            }
            "--" => {
                for p in &args[i.saturating_add(1)..] {
                    paths.push(PathBuf::from(p));
                }
                break;
            }
            _ if a.starts_with("--sandbox=") => {
                sandbox = a.strip_prefix("--sandbox=").unwrap_or("native").to_string();
            }
            _ if a.starts_with('-') => {
                return emit_cli_usage(&format!("ไม่รู้จักตัวเลือก \"{}\" ของ thc doctest", a), json_mode);
            }
            _ => paths.push(PathBuf::from(a)),
        }
        i = i.saturating_add(1);
    }

    if paths.is_empty() {
        return emit_cli_usage("กรุณาระบุไฟล์หรือโฟลเดอร์เอกสารสำหรับ thc doctest", json_mode);
    }

    let files = collect_markdown_files(&paths);
    let mut passed = 0usize;
    let mut failed = 0usize;
    let mut skipped = 0usize;
    let mut covered_apis: std::collections::BTreeSet<String> = std::collections::BTreeSet::new();
    let mut failure_msgs: Vec<String> = Vec::new();
    let mut seq = 0u64;

    for path in &files {
        let display = path.to_string_lossy().replace('\\', "/");
        let Ok(content) = std::fs::read_to_string(path) else { continue };
        for blk in extract_doctest_blocks(&content, &display) {
            if blk.mode != "ignore" && blk.mode != "compile_fail" {
                for &(mod_name, fn_name) in ALL_57_STDLIB_APIS {
                    if blk.executable_code.contains(mod_name) && blk.executable_code.contains(fn_name) {
                        covered_apis.insert(format!("{}.{}", mod_name, fn_name));
                    }
                }
            }
            if blk.mode == "ignore" || (blk.sandbox != "any" && blk.sandbox != sandbox) {
                skipped = skipped.saturating_add(1);
                continue;
            }
            if blk.mode == "no_run" {
                if let Err(e) = compile_source(&blk.executable_code) {
                    failed = failed.saturating_add(1);
                    failure_msgs.push(format!("{}:{} [no_run] {}: {}", blk.file, blk.start_line, e.code, e.message));
                } else {
                    passed = passed.saturating_add(1);
                }
                continue;
            }
            let exec_code = if blk.mock_http {
                blk.executable_code.replace("{{MOCK_HTTP_URL}}", "http://127.0.0.1:18080")
            } else {
                blk.executable_code.clone()
            };

            if blk.mode == "compile_fail" {
                let allow_runtime_stage = blk
                    .expected_error_code
                    .as_deref()
                    .map(|c| {
                        let b = c.as_bytes();
                        b.len() >= 2 && b[0] == b'E' && matches!(b[1], b'3' | b'4' | b'5' | b'6')
                    })
                    .unwrap_or(false);
                let check_res = compile_source(&exec_code);
                let err_opt = match check_res {
                    Err(e) => Some(e),
                    Ok(prog) if allow_runtime_stage => {
                        seq = seq.saturating_add(1);
                        let tmp_dir = std::env::temp_dir().join(format!("thc_doctest_{}_{}", std::process::id(), seq));
                        let _ = std::fs::create_dir_all(&tmp_dir);
                        let mut host = DoctestHost {
                            inner: NativeHost::new(tmp_dir.clone(), NetPolicy::from_flag(blk.mock_http, None), Some(5.0), true),
                            clock_fixed: blk.clock_fixed,
                            mock_http: blk.mock_http,
                            _temp_dir: Some(tmp_dir),
                        };
                        let mut vm = Vm::new(SecurityLimitsConfig::cli_defaults());
                        register_all_stdlib(&mut vm);
                        vm.execute_program(prog, Some(blk.file.clone()), &mut host).err()
                    }
                    Ok(_) => None,
                };
                match err_opt {
                    None => {
                        failed = failed.saturating_add(1);
                        failure_msgs.push(format!("{}:{} [compile_fail] E681 passed unexpectedly", blk.file, blk.start_line));
                    }
                    Some(e) => {
                        if blk.expected_error_code.as_deref().map(|c| c == e.code).unwrap_or(true) {
                            passed = passed.saturating_add(1);
                        } else {
                            failed = failed.saturating_add(1);
                            failure_msgs.push(format!("{}:{} [compile_fail] expected {:?} got {}", blk.file, blk.start_line, blk.expected_error_code, e.code));
                        }
                    }
                }
                continue;
            }

            seq = seq.saturating_add(1);
            let tmp_dir = std::env::temp_dir().join(format!("thc_doctest_{}_{}", std::process::id(), seq));
            let _ = std::fs::create_dir_all(&tmp_dir);
            let mut host = DoctestHost {
                inner: NativeHost::new(tmp_dir.clone(), NetPolicy::from_flag(blk.mock_http, None), Some(5.0), true),
                clock_fixed: blk.clock_fixed,
                mock_http: blk.mock_http,
                _temp_dir: Some(tmp_dir),
            };
            let mut vm = Vm::new(SecurityLimitsConfig::cli_defaults());
            register_all_stdlib(&mut vm);
            let run_res = compile_source(&exec_code)
                .and_then(|prog| vm.execute_program(prog, Some(blk.file.clone()), &mut host));

            if blk.mode == "should_panic" {
                match run_res {
                    Ok(_) => {
                        failed = failed.saturating_add(1);
                        failure_msgs.push(format!("{}:{} [should_panic] E682 did not error", blk.file, blk.start_line));
                    }
                    Err(e) => {
                        if blk.expected_error_code.as_deref().map(|c| c == e.code).unwrap_or(true) {
                            passed = passed.saturating_add(1);
                        } else {
                            failed = failed.saturating_add(1);
                            failure_msgs.push(format!("{}:{} [should_panic] expected {:?} got {}", blk.file, blk.start_line, blk.expected_error_code, e.code));
                        }
                    }
                }
            } else {
                match run_res {
                    Err(e) => {
                        failed = failed.saturating_add(1);
                        failure_msgs.push(format!("{}:{} [runnable] {}: {}", blk.file, blk.start_line, e.code, e.message));
                    }
                    Ok(_) => {
                        if !blk.expected_output_lines.is_empty() {
                            let expected = blk.expected_output_lines.join("\n");
                            let actual_norm = host.inner.captured_stdout.replace("\r\n", "\n");
                            let actual = actual_norm.trim_end_matches(['\r', '\n']);
                            if actual != expected {
                                failed = failed.saturating_add(1);
                                failure_msgs.push(format!(
                                    "{}:{} [E680] output mismatch\n  expected: {:?}\n  actual:   {:?}",
                                    blk.file, blk.start_line, expected, actual
                                ));
                                continue;
                            }
                        }
                        passed = passed.saturating_add(1);
                    }
                }
            }
        }
    }

    let api_total = ALL_57_STDLIB_APIS.len();
    let api_covered = covered_apis.len();
    let cov_pct = (api_covered as f64) * 100.0 / (api_total as f64);
    let cov_ok = min_coverage.map(|m| cov_pct >= m).unwrap_or(true);
    let ok = failed == 0 && cov_ok;
    let ec = if ok { ExitCode::Ok } else { ExitCode::CodeError };

    if json_mode {
        let payload = json!({
            "schema_version": "1.0",
            "command": "doctest",
            "ok": ok,
            "exit_code": ec.as_i32(),
            "files_scanned": files.len(),
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "api_covered": api_covered,
            "api_total": api_total,
            "api_coverage_pct": cov_pct,
            "failures": failure_msgs
        });
        let _ = writeln!(io::stdout(), "{}", payload);
    } else {
        for fm in &failure_msgs {
            let _ = writeln!(io::stderr(), "FAIL {}", fm);
        }
        let _ = writeln!(
            io::stdout(),
            "doctest: {}/{} บล็อกผ่าน ({} ไฟล์, ข้าม {})",
            passed,
            passed.saturating_add(failed),
            files.len(),
            skipped
        );
        if show_coverage || min_coverage.is_some() {
            let _ = writeln!(
                io::stdout(),
                "API Coverage: {}/{} ({:.1}%)",
                api_covered, api_total, cov_pct
            );
        }
    }
    ec
}

fn cmd_repl(args: &[String], mut no_input: bool) -> ExitCode {
    for a in args {
        if a == "--no-input" {
            no_input = true;
        }
    }
    if no_input {
        return emit_cli_usage("ไม่สามารถเปิด REPL เมื่อเปิด --no-input", false);
    }
    let cwd = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    let mut host = NativeHost::new(cwd, NetPolicy::default(), None, false);
    let mut vm = Vm::new(SecurityLimitsConfig::cli_defaults());
    register_all_stdlib(&mut vm);

    let _ = writeln!(io::stdout(), "ไทยโค้ด REPL v{} (engine rust) — พิมพ์ ออก เพื่อจบ", TOOL_VERSION);
    let stdin = io::stdin();
    for line_res in stdin.lock().lines() {
        let Ok(line) = line_res else { break };
        if line.trim() == "ออก" || line.trim() == "exit" {
            break;
        }
        if line.trim().is_empty() {
            continue;
        }
        match compile_source(&format!("{}\n", line))
            .and_then(|p| vm.execute_program(p, Some(String::from("<repl>")), &mut host))
        {
            Ok(_) => {}
            Err(d) => emit_diagnostic_human(&d),
        }
    }
    ExitCode::Ok
}
