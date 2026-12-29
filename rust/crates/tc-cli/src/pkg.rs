//! `thc pkg` Subcommand Handler (`init` | `lock` | `fetch` | `verify` | `list`, `M2`).
//!
//! Enforces `CLI Contract v1.0` exit codes (`0, 64, 65, 66, 70, 71`), `thaicode.lock` v1.0,
//! and the 10-step Fail-Closed static package verification pipeline (`DR-V21-02`).

use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use serde_json::json;
use tc_core::error::Diagnostic;
use tc_core::ExitCode;
use tc_service::pkg::lockfile::{
    parse_pkg_lockfile, DEFAULT_PACKAGE_POLICY, DEFAULT_RESOLVER, LOCK_VERSION_V1,
};
use tc_service::pkg::minisign_verify::MinisignPublicKey;
use tc_service::pkg::{
    fetch_from_static_registry_dir, verify_lockfile_offline, write_lockfile_atomic,
    PkgFetchOptions,
};

fn emit_pkg_usage(msg: &str, json_mode: bool) -> ExitCode {
    if json_mode {
        let diag = Diagnostic::new("THC-CLI-USAGE", "cli", msg, "รัน thc pkg --help เพื่อดูการใช้งาน");
        let payload = json!({
            "schema_version": "1.0",
            "command": "pkg",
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

fn emit_pkg_diag(action: &str, diag: Diagnostic, json_mode: bool) -> ExitCode {
    let ec = diag.exit_code();
    if json_mode {
        let payload = json!({
            "schema_version": "1.0",
            "command": "pkg",
            "action": action,
            "ok": false,
            "exit_code": ec.as_i32(),
            "diagnostics": [diag],
        });
        let _ = writeln!(io::stdout(), "{}", payload);
    } else {
        let _ = writeln!(io::stderr(), "[{}] ({}): {}", diag.code, diag.stage, diag.message);
        if !diag.hint.is_empty() {
            let _ = writeln!(io::stderr(), "  คำแนะนำ: {}", diag.hint);
        }
    }
    ec
}

fn default_cas_root(project_dir: &Path) -> PathBuf {
    if let Ok(custom) = std::env::var("THAICODE_PKG_CAS_DIR") {
        if !custom.trim().is_empty() {
            return PathBuf::from(custom);
        }
    }
    project_dir.join(".thaicode-cas")
}

fn print_pkg_help() {
    let _ = writeln!(
        io::stdout(),
        "thc pkg — ตัวจัดการแพ็กเกจไฟล์สถิตลงลายเซ็นแบบเบา (thaicode.lock v1.0, build-policy=none)\n\n\
         คำสั่งย่อย:\n  \
           thc pkg init [--dir DIR] [--name NAME] [--json]\n  \
           thc pkg lock --registry DIR --root-pubkey FILE [--pkg @ns/name]... [--cas-dir DIR] [--json]\n  \
           thc pkg fetch --registry DIR --root-pubkey FILE [--pkg @ns/name]... [--frozen] [--offline] [--allow-fork-replace] [--cas-dir DIR] [--json]\n  \
           thc pkg verify [--dir DIR] [--cas-dir DIR] [--root-pubkey FILE] [--offline] [--json]\n  \
           thc pkg list [--dir DIR] [--json]"
    );
}

pub fn cmd_pkg(args: &[String], mut json_mode: bool) -> ExitCode {
    if args.is_empty() || args.iter().any(|a| a == "-h" || a == "--help") {
        print_pkg_help();
        return ExitCode::Ok;
    }

    let action = args[0].as_str();
    let mut project_dir = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    let mut registry_dir: Option<PathBuf> = None;
    let mut registry_url: Option<String> = None;
    let mut root_pubkey_path: Option<PathBuf> = None;
    let mut cas_dir: Option<PathBuf> = None;
    let mut pkg_names: Vec<String> = Vec::new();
    let mut project_name = String::from("thaicode-app");
    let mut frozen = false;
    let mut offline = false;
    let mut allow_fork_replace = false;

    let mut i = 1usize;
    while i < args.len() {
        match args[i].as_str() {
            "--json" => json_mode = true,
            "--frozen" | "--locked" => frozen = true,
            "--offline" => offline = true,
            "--allow-fork-replace" => allow_fork_replace = true,
            "--dir" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                project_dir = PathBuf::from(&args[i]);
            }
            "--registry" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                registry_dir = Some(PathBuf::from(&args[i]));
            }
            "--registry-url" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                registry_url = Some(args[i].clone());
            }
            "--root-pubkey" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                root_pubkey_path = Some(PathBuf::from(&args[i]));
            }
            "--cas-dir" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                cas_dir = Some(PathBuf::from(&args[i]));
            }
            "--pkg" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                pkg_names.push(args[i].clone());
            }
            "--name" if i.saturating_add(1) < args.len() => {
                i = i.saturating_add(1);
                project_name = args[i].clone();
            }
            other => {
                return emit_pkg_usage(
                    &format!("ไม่รู้จักตัวเลือก \"{}\" ของ thc pkg {}", other, action),
                    json_mode,
                );
            }
        }
        i = i.saturating_add(1);
    }

    let lock_path = project_dir.join("thaicode.lock");
    let resolved_cas = cas_dir.unwrap_or_else(|| default_cas_root(&project_dir));

    match action {
        "init" => {
            let manifest_path = project_dir.join("thaicode.toml");
            if let Err(e) = fs::create_dir_all(&project_dir) {
                let _ = writeln!(io::stderr(), "[THC-IO-WRITE] สร้างโฟลเดอร์ไม่สำเร็จ: {}", e);
                return ExitCode::IoError;
            }
            if !manifest_path.exists() {
                let toml_body = format!(
                    "[project]\nname = {}\nversion = \"0.1.0\"\n\n[lock]\nmode = \"frozen\"\nlock-version = \"{}\"\nresolver = \"{}\"\npackage-policy = \"{}\"\n",
                    serde_json::to_string(&project_name).unwrap_or_else(|_| String::from("\"thaicode-app\"")),
                    LOCK_VERSION_V1,
                    DEFAULT_RESOLVER,
                    DEFAULT_PACKAGE_POLICY
                );
                if let Err(e) = fs::write(&manifest_path, toml_body.as_bytes()) {
                    let _ = writeln!(io::stderr(), "[THC-IO-WRITE] เขียน thaicode.toml ไม่สำเร็จ: {}", e);
                    return ExitCode::IoError;
                }
            }
            if json_mode {
                let _ = writeln!(
                    io::stdout(),
                    "{}",
                    json!({
                        "schema_version": "1.0",
                        "command": "pkg",
                        "action": "init",
                        "ok": true,
                        "exit_code": 0,
                        "manifest": manifest_path.to_string_lossy()
                    })
                );
            } else {
                let _ = writeln!(io::stdout(), "เตรียมโปรเจกต์แพ็กเกจสำเร็จ: {}", manifest_path.display());
            }
            ExitCode::Ok
        }
        "lock" | "fetch" => {
            let Some(reg_dir) = registry_dir else {
                return emit_pkg_usage("กรุณาระบุ --registry <DIR> สำหรับคลังแพ็กเกจไฟล์สถิต", json_mode);
            };
            let Some(pk_path) = root_pubkey_path else {
                return emit_pkg_usage("กรุณาระบุ --root-pubkey <FILE> (Out-of-Band Root Public Key)", json_mode);
            };
            let pk_text = match fs::read_to_string(&pk_path) {
                Ok(t) => t,
                Err(e) => {
                    let _ = writeln!(io::stderr(), "[THC-IO-READ] อ่านไฟล์กุญแจสาธารณะไม่สำเร็จ: {}", e);
                    return ExitCode::IoError;
                }
            };
            let root_pk = match MinisignPublicKey::parse(&pk_text) {
                Ok(pk) => pk,
                Err(d) => return emit_pkg_diag(action, d, json_mode),
            };
            let existing_lock = if lock_path.is_file() {
                match fs::read(&lock_path).ok().and_then(|b| parse_pkg_lockfile(&b).ok()) {
                    Some(l) => Some(l),
                    None => {
                        let raw = fs::read(&lock_path).unwrap_or_default();
                        match parse_pkg_lockfile(&raw) {
                            Ok(l) => Some(l),
                            Err(d) => return emit_pkg_diag(action, d, json_mode),
                        }
                    }
                }
            } else {
                None
            };

            if pkg_names.is_empty() {
                if let Some(ref existing) = existing_lock {
                    pkg_names = existing.packages.iter().map(|p| p.id.clone()).collect();
                }
            }
            let req_refs: Vec<&str> = pkg_names.iter().map(String::as_str).collect();
            let reg_label = registry_url.unwrap_or_else(|| reg_dir.to_string_lossy().to_string());
            let opts = PkgFetchOptions {
                frozen,
                offline,
                allow_fork_replace,
                ..PkgFetchOptions::default()
            };

            match fetch_from_static_registry_dir(
                &reg_dir,
                &reg_label,
                &[root_pk],
                existing_lock.as_ref(),
                &req_refs,
                &resolved_cas,
                &opts,
            ) {
                Ok((new_lock, summary)) => {
                    if !frozen {
                        if let Err(d) = write_lockfile_atomic(&lock_path, &new_lock) {
                            return emit_pkg_diag(action, d, json_mode);
                        }
                    }
                    if json_mode {
                        let _ = writeln!(
                            io::stdout(),
                            "{}",
                            json!({
                                "schema_version": "1.0",
                                "command": "pkg",
                                "action": action,
                                "ok": true,
                                "exit_code": 0,
                                "verified_packages": summary.verified_packages,
                                "meta_version": summary.meta_version,
                                "snapshot_sha256": summary.snapshot_sha256,
                                "lockfile": lock_path.to_string_lossy(),
                                "cas_dir": resolved_cas.to_string_lossy(),
                            })
                        );
                    } else {
                        let _ = writeln!(
                            io::stdout(),
                            "thc pkg {}: ผ่านครบ 10 ด่าน Fail-Closed ({} แพ็กเกจ, meta-version={})",
                            action, summary.verified_packages, summary.meta_version
                        );
                    }
                    ExitCode::Ok
                }
                Err(d) => emit_pkg_diag(action, d, json_mode),
            }
        }
        "verify" => {
            let signing_keys = if let Some(pk_path) = root_pubkey_path {
                let pk_text = match fs::read_to_string(&pk_path) {
                    Ok(t) => t,
                    Err(e) => {
                        let _ = writeln!(io::stderr(), "[THC-IO-READ] อ่านไฟล์กุญแจสาธารณะไม่สำเร็จ: {}", e);
                        return ExitCode::IoError;
                    }
                };
                match MinisignPublicKey::parse(&pk_text) {
                    Ok(pk) => Some(vec![pk]),
                    Err(d) => return emit_pkg_diag("verify", d, json_mode),
                }
            } else {
                None
            };
            match verify_lockfile_offline(&lock_path, &resolved_cas, signing_keys.as_deref()) {
                Ok(summary) => {
                    if json_mode {
                        let _ = writeln!(
                            io::stdout(),
                            "{}",
                            json!({
                                "schema_version": "1.0",
                                "command": "pkg",
                                "action": "verify",
                                "ok": true,
                                "exit_code": 0,
                                "offline": true,
                                "verified_packages": summary.verified_packages,
                                "meta_version": summary.meta_version,
                                "snapshot_sha256": summary.snapshot_sha256
                            })
                        );
                    } else {
                        let _ = writeln!(
                            io::stdout(),
                            "thc pkg verify: ผ่านการตรวจออฟไลน์ครบ {} แพ็กเกจ (tree-sha256 ตรง 100%)",
                            summary.verified_packages
                        );
                    }
                    ExitCode::Ok
                }
                Err(d) => emit_pkg_diag("verify", d, json_mode),
            }
        }
        "list" => {
            let raw = match fs::read(&lock_path) {
                Ok(b) => b,
                Err(e) => {
                    let _ = writeln!(io::stderr(), "[THC-IO-READ] ไม่พบไฟล์ล็อก {}: {}", lock_path.display(), e);
                    return ExitCode::IoError;
                }
            };
            match parse_pkg_lockfile(&raw) {
                Ok(lock) => {
                    let items: Vec<serde_json::Value> = lock
                        .packages
                        .iter()
                        .map(|p| {
                            json!({
                                "id": p.id,
                                "version": p.version,
                                "fingerprint": p.fingerprint,
                                "source_kind": p.source_kind,
                                "size": p.size,
                                "archive_sha256": p.archive_sha256,
                                "tree_sha256": p.tree_sha256,
                                "build_policy": p.build_policy
                            })
                        })
                        .collect();
                    if json_mode {
                        let _ = writeln!(
                            io::stdout(),
                            "{}",
                            json!({
                                "schema_version": "1.0",
                                "command": "pkg",
                                "action": "list",
                                "ok": true,
                                "exit_code": 0,
                                "lock_version": lock.lock_version,
                                "resolver": lock.resolver,
                                "package_policy": lock.package_policy,
                                "packages": items
                            })
                        );
                    } else {
                        for p in &lock.packages {
                            let _ = writeln!(io::stdout(), "{}@{} [{}] tree={}", p.id, p.version, p.fingerprint, &p.tree_sha256[..12]);
                        }
                    }
                    ExitCode::Ok
                }
                Err(d) => emit_pkg_diag("list", d, json_mode),
            }
        }
        other => emit_pkg_usage(
            &format!("ไม่รู้จักคำสั่งย่อย \"thc pkg {}\" (รองรับ: init | lock | fetch | verify | list)", other),
            json_mode,
        ),
    }
}
