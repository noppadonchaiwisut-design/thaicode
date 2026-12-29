//! Wasmtime 48.0.x LTS Cranelift Plugin Sandbox Security & Containment Tests (`v2.1.1`).

use tc_host_native::plugin_wasmtime::{
    cwasm_cache_abi_key, validate_wit_package_lockstep, PluginSandboxConfig, WasmtimePluginHost,
    WASMTIME_LTS_EOL, WASMTIME_LTS_LINE,
};

#[test]
fn test_valid_plugin_runs_and_logs() {
    let wat = br#"
        (module
            (import "thaicode_host" "log_i64" (func $log (param i64)))
            (func (export "double_and_log") (param $x i64) (result i64)
                (call $log (local.get $x))
                (i64.mul (local.get $x) (i64.const 2))
            )
        )
    "#;
    let host = WasmtimePluginHost::new(PluginSandboxConfig {
        fuel_limit: Some(100_000),
        ..Default::default()
    });
    let res = host.run_i64_export(wat, "double_and_log", 21).expect("valid plugin");
    assert_eq!(res.return_i64, 42);
    assert_eq!(res.host_logs, vec!["plugin_log:21"]);
    assert!(res.fuel_consumed.unwrap_or(0) > 0);
}

#[test]
fn test_infinite_loop_plugin_contained_by_epoch_e721() {
    let wat = br#"
        (module
            (func (export "spin") (param i64) (result i64)
                (loop $l
                    (br $l)
                )
                (i64.const 0)
            )
        )
    "#;
    let host = WasmtimePluginHost::new(PluginSandboxConfig {
        epoch_timeout_ms: 80,
        fuel_limit: None,
        ..Default::default()
    });
    let t0 = std::time::Instant::now();
    let err = host.run_i64_export(wat, "spin", 0).unwrap_err();
    let elapsed = t0.elapsed();
    assert_eq!(err.code, "E721", "expected E721 epoch timeout, got {:?}", err);
    assert!(elapsed.as_millis() < 2_000, "epoch interrupt must stop loop promptly");
}

#[test]
fn test_fuel_exhaustion_plugin_contained_e723() {
    let wat = br#"
        (module
            (func (export "burn") (param $n i64) (result i64)
                (local $i i64)
                (loop $l
                    (local.set $i (i64.add (local.get $i) (i64.const 1)))
                    (br_if $l (i64.lt_s (local.get $i) (local.get $n)))
                )
                (local.get $i)
            )
        )
    "#;
    let host = WasmtimePluginHost::new(PluginSandboxConfig {
        epoch_timeout_ms: 5_000,
        fuel_limit: Some(500),
        ..Default::default()
    });
    let err = host.run_i64_export(wat, "burn", 10_000_000).unwrap_err();
    assert_eq!(err.code, "E723", "expected E723 out of fuel, got {:?}", err);
}

#[test]
fn test_oom_plugin_contained_by_store_limits_e722() {
    // Request 512 pages = 32 MiB when sandbox cap is 1 MiB -> must trap with E722 without crashing host!
    let wat = br#"
        (module
            (memory 1)
            (func (export "oom") (param i64) (result i64)
                (drop (memory.grow (i32.const 512)))
                (i64.const 1)
            )
        )
    "#;
    let host = WasmtimePluginHost::new(PluginSandboxConfig {
        max_memory_bytes: 1024 * 1024, // 1 MiB strict ceiling
        epoch_timeout_ms: 2_000,
        ..Default::default()
    });
    let err = host.run_i64_export(wat, "oom", 0).unwrap_err();
    assert_eq!(err.code, "E722", "expected E722 OOM containment, got {:?}", err);
}

#[test]
fn test_ungranted_import_capability_denied_e724_and_invalid_bytes_e720() {
    // Unapproved WASI/host import must be denied (E724)
    let wat_unapproved = br#"
        (module
            (import "wasi_snapshot_preview1" "fd_write" (func (param i32 i32 i32 i32) (result i32)))
            (func (export "run") (param i64) (result i64) (i64.const 0))
        )
    "#;
    let host = WasmtimePluginHost::new(PluginSandboxConfig::default());
    let err_cap = host.run_i64_export(wat_unapproved, "run", 0).unwrap_err();
    assert_eq!(err_cap.code, "E724", "expected E724 capability denied, got {:?}", err_cap);

    // Corrupt WASM bytes must fail safely with E720
    let err_bad = host.run_i64_export(b"\x00asm\xff\xff\xff\xff", "run", 0).unwrap_err();
    assert_eq!(err_bad.code, "E720", "expected E720 invalid wasm, got {:?}", err_bad);
}

#[test]
fn test_utf8_thai_json_linear_memory_plugin_abi() {
    // Guest echoes UTF-8 Thai JSON payload back via packed `(ptr << 32) | len`
    let wat = br#"
        (module
            (memory (export "memory") 1)
            (func (export "alloc") (param $len i32) (result i32)
                (i32.const 1024)
            )
            (func (export "invoke") (param $ptr i32) (param $len i32) (result i64)
                (i64.or
                    (i64.shl (i64.extend_i32_u (local.get $ptr)) (i64.const 32))
                    (i64.extend_i32_u (local.get $len))
                )
            )
        )
    "#;
    let host = WasmtimePluginHost::new(PluginSandboxConfig::default());
    let payload = r#"{"msg":"สวัสดีปลั๊กอินไทยโค้ด v2.0.0"}"#;
    let out = host.invoke_utf8_json(wat, "invoke", payload).expect("utf8 json plugin");
    assert_eq!(out, payload);
}

#[test]
fn test_start_and_alloc_infinite_loops_contained_by_epoch_e721() {
    let host = WasmtimePluginHost::new(PluginSandboxConfig {
        epoch_timeout_ms: 80,
        fuel_limit: None,
        ..Default::default()
    });

    // 1. Malicious `(start $spin)` infinite loop during `instantiate()`
    let wat_start_spin = br#"
        (module
            (memory (export "memory") 1)
            (func $spin (loop $l (br $l)))
            (start $spin)
            (func (export "run") (param i64) (result i64) (i64.const 0))
            (func (export "alloc") (param i32) (result i32) (i32.const 0))
            (func (export "invoke") (param i32 i32) (result i64) (i64.const 0))
        )
    "#;
    let t0 = std::time::Instant::now();
    let err_i64 = host.run_i64_export(wat_start_spin, "run", 0).unwrap_err();
    assert_eq!(err_i64.code, "E721", "start() loop must trap E721 in run_i64_export: {:?}", err_i64);
    assert!(t0.elapsed().as_millis() < 2_000);

    let t1 = std::time::Instant::now();
    let err_json = host.invoke_utf8_json(wat_start_spin, "invoke", "{}").unwrap_err();
    assert_eq!(err_json.code, "E721", "start() loop must trap E721 in invoke_utf8_json: {:?}", err_json);
    assert!(t1.elapsed().as_millis() < 2_000);

    // 2. Malicious `alloc()` infinite loop before invoke()
    let wat_alloc_spin = br#"
        (module
            (memory (export "memory") 1)
            (func (export "alloc") (param i32) (result i32)
                (loop $l (br $l))
                (i32.const 0)
            )
            (func (export "invoke") (param i32 i32) (result i64) (i64.const 0))
        )
    "#;
    let t2 = std::time::Instant::now();
    let err_alloc = host.invoke_utf8_json(wat_alloc_spin, "invoke", "{}").unwrap_err();
    assert_eq!(err_alloc.code, "E721", "alloc() loop must trap E721: {:?}", err_alloc);
    assert!(t2.elapsed().as_millis() < 2_000);
}

#[test]
fn test_wit_lockstep_validation_e860_and_backtrace_cap() {
    let crypto_wit = include_str!("../../../wit/thaicode-crypto.wit");
    let plugin_wit = include_str!("../../../wit/thaicode-plugin.wit");
    assert!(validate_wit_package_lockstep(crypto_wit, "thaicode:crypto@0.1.0").is_ok());
    assert!(validate_wit_package_lockstep(plugin_wit, "thaicode:plugin@2.0.0").is_ok());

    let mismatch = validate_wit_package_lockstep(crypto_wit, "thaicode:crypto@0.2.0").unwrap_err();
    assert_eq!(mismatch.code, "E860");
    assert_eq!(mismatch.stage, "crypto_wit");
    assert_eq!(mismatch.exit_code().as_i32(), 65);

    let missing = validate_wit_package_lockstep("// no package header\n", "thaicode:crypto@0.1.0").unwrap_err();
    assert_eq!(missing.code, "E860");

    // Verify bounded wasm_backtrace_max_frames initializes engine cleanly
    let cfg = PluginSandboxConfig {
        max_backtrace_frames: 16,
        ..Default::default()
    };
    let host = WasmtimePluginHost::new(cfg);
    let wat = br#"(module (func (export "id") (param i64) (result i64) (local.get 0)))"#;
    assert_eq!(host.run_i64_export(wat, "id", 7).unwrap().return_i64, 7);
}

#[test]
fn test_bulk_memory_copy_and_trap_storm_contained_under_lts() {
    // 1. Verify LTS metadata & patch-exact *.cwasm cache key invalidation policy
    assert_eq!(WASMTIME_LTS_LINE, "48.0");
    assert_eq!(WASMTIME_LTS_EOL, "2028-08-20");
    let k12 = cwasm_cache_abi_key("48.0.12", "x86_64-pc-windows-msvc");
    let k13 = cwasm_cache_abi_key("48.0.13", "x86_64-pc-windows-msvc");
    assert_ne!(k12, k13, "cwasm cache keys must change on every patch bump");

    // 2. Bulk `memory.copy` exceeding linear memory bounds must trap cleanly as E722 without host OOM
    let wat_copy_oob = br#"
        (module
            (memory 1 2)
            (func (export "bad_copy") (param i64) (result i64)
                (memory.copy (i32.const 0) (i32.const 65500) (i32.const 1024))
                (i64.const 0)
            )
        )
    "#;
    let host = WasmtimePluginHost::new(PluginSandboxConfig {
        max_memory_bytes: 2 * 65_536,
        max_backtrace_frames: 8,
        epoch_timeout_ms: 2_000,
        ..Default::default()
    });
    let err_copy = host.run_i64_export(wat_copy_oob, "bad_copy", 0).unwrap_err();
    assert_eq!(
        err_copy.code, "E722",
        "out-of-bounds memory.copy must be contained as E722, got {:?}",
        err_copy
    );

    // 3. Repeated deep-recursion trap storm must be bounded cleanly without crashing host
    let wat_recurse = br#"
        (module
            (func $deep (param $n i32) (result i32)
                (if (result i32) (i32.eqz (local.get $n))
                    (then (unreachable))
                    (else (call $deep (i32.sub (local.get $n) (i32.const 1))))
                )
            )
            (func (export "boom") (param i64) (result i64)
                (drop (call $deep (i32.const 40)))
                (i64.const 0)
            )
        )
    "#;
    for _ in 0..5 {
        let err_trap = host.run_i64_export(wat_recurse, "boom", 0).unwrap_err();
        assert_eq!(err_trap.code, "E720", "trap storm must return structured E720: {:?}", err_trap);
    }

    // 4. L-1 regression: excessive max_backtrace_frames clamps cleanly (<= 32) & OOB packed output rejected pre-alloc
    let host_clamped = WasmtimePluginHost::new(PluginSandboxConfig {
        max_backtrace_frames: 999,
        max_memory_bytes: 16 * 1024 * 1024,
        ..Default::default()
    });
    let wat_oob_len = br#"
        (module
            (memory (export "memory") 1)
            (func (export "alloc") (param i32) (result i32) (i32.const 1024))
            (func (export "invoke") (param i32 i32) (result i64)
                ;; Claim out_ptr = 0, out_len = 8_000_000 on a 64 KiB (1-page) guest memory
                (i64.const 8000000)
            )
        )
    "#;
    let err_oob = host_clamped.invoke_utf8_json(wat_oob_len, "invoke", "{}").unwrap_err();
    assert_eq!(err_oob.code, "E722", "OOB guest output length must fail E722 before host alloc: {:?}", err_oob);
}
