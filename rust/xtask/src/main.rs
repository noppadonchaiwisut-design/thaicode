//! Workspace automation `xtask` for ThaiCode v2.0.0 (`parity`, `wasm-isolation`, `inventory`).

#![forbid(unsafe_code)]

use std::process::{Command, ExitCode};

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("parity") => {
            let status = Command::new("python")
                .args(["-B", "-X", "utf8", "scripts/diff_parity_v2.py", "--seed", "20261227", "--count", "130"])
                .status();
            match status {
                Ok(s) if s.success() => ExitCode::SUCCESS,
                _ => ExitCode::from(1),
            }
        }
        Some("bench") => {
            let status = Command::new("python")
                .args(["-B", "-X", "utf8", "benchmarks/v2-perf/run_benchmarks.py"])
                .status();
            match status {
                Ok(s) if s.success() => ExitCode::SUCCESS,
                _ => ExitCode::from(1),
            }
        }
        _ => {
            println!("ThaiCode v2.0.0 xtask — subcommands: parity | bench");
            ExitCode::SUCCESS
        }
    }
}
