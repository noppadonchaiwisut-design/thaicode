use std::path::PathBuf;
use tc_compiler::compile_source;
use tc_core::host::MemoryHost;
use tc_core::limits::SecurityLimitsConfig;
use tc_vm::Vm;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .to_path_buf()
}

#[test]
fn conformance_normative_core_all_33_cases() {
    let root = repo_root();
    let manifest_path = root.join("conformance").join("manifest.json");
    let raw = std::fs::read_to_string(&manifest_path).expect("read manifest.json");
    let manifest: serde_json::Value = serde_json::from_str(&raw).expect("parse manifest.json");
    let cases = manifest["cases"].as_array().expect("cases array");

    let mut tested = 0usize;
    let mut failures: Vec<String> = Vec::new();

    for case in cases {
        if case["tier"].as_str() != Some("normative-core") {
            continue;
        }
        tested += 1;
        let id = case["id"].as_str().unwrap();
        let entry = case["entry"].as_str().unwrap();
        let expected_exit = case["expected_exit_code"].as_i64().unwrap() as i32;
        let expected_stdout = case["expected_stdout"].as_str();
        let expected_code = case["expected_code"].as_str();

        let src_path = root.join("conformance").join("cases").join(entry);
        let src = std::fs::read_to_string(&src_path)
            .unwrap_or_else(|e| panic!("Failed reading {}: {}", src_path.display(), e));

        let mut host = MemoryHost::default();
        let mut vm = Vm::new(SecurityLimitsConfig::cli_defaults());

        let result = compile_source(&src)
            .and_then(|prog| vm.execute_program(prog, Some(entry.to_string()), &mut host));

        match result {
            Ok(_) => {
                if expected_exit != 0 {
                    failures.push(format!(
                        "[{}] expected error {:?} (exit {}), but succeeded with stdout={:?}",
                        id, expected_code, expected_exit, host.stdout
                    ));
                } else if let Some(exp_out) = expected_stdout {
                    if host.stdout != exp_out {
                        failures.push(format!(
                            "[{}] stdout mismatch:\n  expected: {:?}\n  actual:   {:?}",
                            id, exp_out, host.stdout
                        ));
                    }
                }
            }
            Err(diag) => {
                let actual_exit = diag.exit_code().as_i32();
                if expected_exit == 0 {
                    failures.push(format!(
                        "[{}] expected success, got {} ({}): {}",
                        id, diag.code, actual_exit, diag.message
                    ));
                } else if let Some(exp_code) = expected_code {
                    if diag.code != exp_code {
                        failures.push(format!(
                            "[{}] expected code {}, got {} ({})",
                            id, exp_code, diag.code, diag.message
                        ));
                    }
                }
                if actual_exit != expected_exit {
                    failures.push(format!(
                        "[{}] expected exit {}, got {} (code={})",
                        id, expected_exit, actual_exit, diag.code
                    ));
                }
            }
        }
    }

    assert_eq!(tested, 33, "Expected all 33 normative-core cases");
    assert!(
        failures.is_empty(),
        "normative-core conformance failures ({}/33):\n{}",
        failures.len(),
        failures.join("\n")
    );
}

#[test]
fn fuel_determinism_and_explicit_fuel_exit_124() {
    let src = "ให้ รวม = 0\nสำหรับ ก = 1 ถึง 50\n    รวม = รวม + ก\nจบ\nแสดง(รวม)\n";
    let mut h1 = MemoryHost::default();
    let mut vm1 = Vm::new(SecurityLimitsConfig::cli_defaults());
    vm1.execute_program(compile_source(src).unwrap(), None, &mut h1).unwrap();

    let mut h2 = MemoryHost::default();
    let mut vm2 = Vm::new(SecurityLimitsConfig::cli_defaults());
    vm2.execute_program(compile_source(src).unwrap(), None, &mut h2).unwrap();

    assert_eq!(h1.stdout, "1275\n");
    assert_eq!(h1.stdout, h2.stdout);
    assert_eq!(vm1.fuel_used, vm2.fuel_used);
    assert!(vm1.fuel_used > 50);

    // Explicit --max-fuel -> E701 (Exit 124)
    let mut lim = SecurityLimitsConfig::cli_defaults();
    lim.explicit_fuel_limit = core::num::NonZeroU64::new(10);
    let mut h3 = MemoryHost::default();
    let mut vm3 = Vm::new(lim);
    let err = vm3
        .execute_program(compile_source("ขณะที่ จริง\nจบ\n").unwrap(), None, &mut h3)
        .unwrap_err();
    assert_eq!(err.code, "E701");
    assert_eq!(err.exit_code().as_i32(), 124);

    // Default language fuel cap -> E302 (Exit 65) for v1.2.0 parity
    let mut lim2 = SecurityLimitsConfig::cli_defaults();
    lim2.max_fuel_steps = core::num::NonZeroU64::new(50).unwrap();
    let mut h4 = MemoryHost::default();
    let mut vm4 = Vm::new(lim2);
    let err2 = vm4
        .execute_program(compile_source("ขณะที่ จริง\nจบ\n").unwrap(), None, &mut h4)
        .unwrap_err();
    assert_eq!(err2.code, "E302");
    assert_eq!(err2.exit_code().as_i32(), 65);
}

#[test]
fn for_loop_continue_epilogue_and_nested_closures() {
    let src = "\
ให้ ฟ = []
สำหรับ ก = 1 ถึง 4
    ถ้า ก == 2
        ข้าม
    จบ
    นิยาม ดึง()
        คืนค่า ก * 10
    จบ
    เพิ่มท้าย(ฟ, ดึง)
จบ
แสดง(ฟ[0](), ฟ[1](), ฟ[2]())
";
    let mut host = MemoryHost::default();
    let mut vm = Vm::new(SecurityLimitsConfig::cli_defaults());
    vm.execute_program(compile_source(src).unwrap(), None, &mut host).unwrap();
    assert_eq!(host.stdout, "10 30 40\n");
}

#[test]
fn deep_recursion_hits_e302_without_os_stack_overflow() {
    let src = "นิยาม วน(น)\n    คืนค่า วน(น + 1)\nจบ\nวน(0)\n";
    let mut host = MemoryHost::default();
    let mut vm = Vm::new(SecurityLimitsConfig::cli_defaults());
    let err = vm
        .execute_program(compile_source(src).unwrap(), None, &mut host)
        .unwrap_err();
    assert_eq!(err.code, "E302");
    assert_eq!(err.exit_code().as_i32(), 65);
}
