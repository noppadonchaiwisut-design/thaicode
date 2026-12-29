//! M4 Integration & Security Hardening Tests for `tc-host-native` & `tc-stdlib`.

use std::net::IpAddr;
use std::path::PathBuf;
use tc_compiler::compiler::compile_source;
use tc_core::host::{DbOp, DbResult, HostEnv, HttpRequestData};
use tc_core::limits::SecurityLimitsConfig;
use tc_core::SourceSpan;
use tc_host_native::fs_native::NativeFsAdapter;
use tc_host_native::http_native::{is_forbidden_ssrf_ip, resolve_and_validate_target, NetPolicy};
use tc_host_native::native_host::NativeHost;
use tc_host_native::shutdown_win::{ShutdownCoordinator, ShutdownState};
use tc_host_native::sqlite_native::NativeSqliteManager;
use tc_stdlib::collation::{thai_sort_key, COLLATION_VER_1, COLLATION_VER_2};
use tc_stdlib::register_all_stdlib;
use tc_vm::Vm;

#[test]
fn test_ssrf_vectors_and_default_deny() {
    let sp = SourceSpan::point(1, 1, 1, 0);

    // 1. Default-Deny (--allow-net false) -> E581
    let deny_policy = NetPolicy::default();
    let err = resolve_and_validate_target("https://example.com/", &deny_policy, sp).unwrap_err();
    assert_eq!(err.code, "E581");

    // 2. All 7+ SSRF vectors MUST be rejected with E572 even when --allow-net is enabled
    let open_policy = NetPolicy::from_flag(true, None);
    let ssrf_urls = [
        "http://127.0.0.1/admin",
        "http://[::ffff:127.0.0.1]/admin",
        "http://[64:ff9b::169.254.169.254]/latest/meta-data/",
        "http://[2002:7f00:0001::]/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/internal",
        "http://0x7f000001/hex-loopback",
        "http://2130706433/decimal-loopback",
        "http://10.0.0.1/rfc1918",
        "http://[::1]/ipv6-loopback",
    ];
    for url in ssrf_urls {
        let res = resolve_and_validate_target(url, &open_policy, sp);
        assert!(res.is_err(), "SSRF URL must be blocked: {}", url);
        let d = res.unwrap_err();
        assert_eq!(d.code, "E572", "SSRF URL {} expected E572 got {}", url, d.code);
    }

    // 3. IPv4-mapped IPv6, NAT64, 6to4 canonicalization
    assert!(is_forbidden_ssrf_ip("::ffff:127.0.0.1".parse::<IpAddr>().unwrap()));
    assert!(is_forbidden_ssrf_ip("64:ff9b::169.254.169.254".parse::<IpAddr>().unwrap()));
    assert!(is_forbidden_ssrf_ip("2002:7f00:0001::".parse::<IpAddr>().unwrap()));
    assert!(!is_forbidden_ssrf_ip("93.184.216.34".parse::<IpAddr>().unwrap()));
}

#[test]
fn test_sqlite_hardening_version_and_authorizer() {
    let ver = NativeSqliteManager::sqlite_version();
    let parts: Vec<u32> = ver.split('.').filter_map(|s| s.parse().ok()).collect();
    assert!(
        parts.len() >= 2 && (parts[0] > 3 || (parts[0] == 3 && parts[1] >= 54)),
        "SQLite must be >= 3.54.0 (CVE-2026-119375), got {}",
        ver
    );

    let tmp = std::env::temp_dir().join(format!("tc_sql_test_{}", std::process::id()));
    let _ = std::fs::create_dir_all(&tmp);
    let fs = NativeFsAdapter::new(tmp.clone());
    let mut mgr = NativeSqliteManager::default();

    let DbResult::Handle(h) = mgr
        .exec(
            DbOp::Open {
                path: String::from(":memory:"),
                read_only: false,
                cloud_mode: false,
                busy_timeout_ms: 2000,
            },
            &fs,
        )
        .expect("open :memory:")
    else {
        panic!("expected Handle");
    };

    // ATTACH DATABASE must be denied by Authorizer (E555)
    let err_attach = mgr
        .exec(
            DbOp::Execute {
                handle_id: h,
                sql: String::from("ATTACH DATABASE ':memory:' AS extra"),
                params: Vec::new(),
            },
            &fs,
        )
        .unwrap_err();
    assert_eq!(err_attach.code, "E555");

    // Multi-statement SQL must be denied (E555)
    let err_multi = mgr
        .exec(
            DbOp::Execute {
                handle_id: h,
                sql: String::from("CREATE TABLE a(x INT); DROP TABLE a"),
                params: Vec::new(),
            },
            &fs,
        )
        .unwrap_err();
    assert_eq!(err_multi.code, "E555");

    // Integrity check returns "ok"
    let ic = mgr.exec(DbOp::IntegrityCheck { handle_id: h }, &fs).expect("integrity");
    match ic {
        DbResult::Text(t) => assert_eq!(t.to_ascii_lowercase(), "ok"),
        other => panic!("expected Text(\"ok\"), got {:?}", other),
    }

    // Cloud mode file DB enforces TRUNCATE journal mode
    let db_path = "cloud_test.db";
    let DbResult::Handle(h_cloud) = mgr
        .exec(
            DbOp::Open {
                path: String::from(db_path),
                read_only: false,
                cloud_mode: true,
                busy_timeout_ms: 2000,
            },
            &fs,
        )
        .expect("open cloud file db")
    else {
        panic!("expected Handle");
    };
    let jm = mgr.exec(DbOp::JournalMode { handle_id: h_cloud }, &fs).expect("journal_mode");
    match jm {
        DbResult::Text(mode) => assert_eq!(mode, "truncate"),
        other => panic!("expected truncate, got {:?}", other),
    }
    let _ = mgr.exec(DbOp::Close { handle_id: h_cloud }, &fs);
    let _ = mgr.exec(DbOp::Close { handle_id: h }, &fs);
    let _ = std::fs::remove_dir_all(&tmp);
}

#[test]
fn test_thai_collation_v1_and_v2_ordering() {
    // v1 matches Python v1.2.0 _thai_collation.py: เกรง < แกลง < ไก่ (reordered leading vowels)
    let k_ka = thai_sort_key("กา", COLLATION_VER_1).unwrap();
    let k_ke = thai_sort_key("เก", COLLATION_VER_1).unwrap();
    let k_kai = thai_sort_key("ไก่", COLLATION_VER_1).unwrap();
    let k_kha = thai_sort_key("ขา", COLLATION_VER_1).unwrap();
    assert!(k_ka < k_ke);
    assert!(k_ke < k_kai);
    assert!(k_kai < k_kha);

    // v2 opt-in CLDR 48 + NECTEC 4-pass also sorts leading vowels properly and distinguishes case/digits
    let k2_ka = thai_sort_key("กา", COLLATION_VER_2).unwrap();
    let k2_ke = thai_sort_key("เก", COLLATION_VER_2).unwrap();
    let k2_kha = thai_sort_key("ขา", COLLATION_VER_2).unwrap();
    assert!(k2_ka < k2_ke);
    assert!(k2_ke < k2_kha);

    // Unsupported version rejected
    assert!(thai_sort_key("ก", 99).is_err());
}

#[test]
fn test_win32_shutdown_coordinator_s0_to_s7_budget() {
    let coord = ShutdownCoordinator::new_isolated(4_000);
    assert_eq!(coord.state(), ShutdownState::S0Running);
    assert!(!coord.is_signalled());

    let coord_worker = coord.clone();
    let t0 = std::time::Instant::now();
    let handle = std::thread::spawn(move || {
        coord_worker.trigger();
        assert!(coord_worker.is_signalled());
        coord_worker.advance(ShutdownState::S2StopAccept);
        coord_worker.advance(ShutdownState::S3Draining);
        coord_worker.advance(ShutdownState::S4InterruptDb);
        coord_worker.advance(ShutdownState::S5CheckpointWal);
        coord_worker.advance(ShutdownState::S6CloseArena);
        coord_worker.advance(ShutdownState::S7Done);
    });
    let drained = coord.wait_until_drained();
    let elapsed = t0.elapsed();
    handle.join().expect("worker join");

    assert!(drained, "Condvar Sync Barrier must observe S7Done");
    assert_eq!(coord.state(), ShutdownState::S7Done);
    assert!(elapsed.as_millis() < 4_000, "S0-S7 must complete under 4s budget");
}

#[test]
fn test_structured_concurrency_task_scope_and_lifo() {
    let src = r#"
นำเข้า "มาตรฐาน/พร้อมกัน" เป็น พก
นำเข้า "มาตรฐาน/ทรัพยากร" เป็น ท

ให้ ลำดับ = []

นิยาม ปิด_ก()
    เพิ่มท้าย(ลำดับ, "ปิด_ก")
จบ
นิยาม ปิด_ข()
    เพิ่มท้าย(ลำดับ, "ปิด_ข")
จบ

นิยาม งาน_1()
    เพิ่มท้าย(ลำดับ, "งาน_1")
    คืนค่า 10
จบ

นิยาม งาน_2()
    เพิ่มท้าย(ลำดับ, "งาน_2")
    คืนค่า 20
จบ

นิยาม เนื้อหา(ขอบเขต)
    ให้ ก = ท.สร้าง("ก", ปิด_ก, { "ลำดับปิด": 20 })
    ให้ ข = ท.สร้าง("ข", ปิด_ข, { "ลำดับปิด": 10 })
    ขอบเขต["ลงทะเบียนทรัพยากร"](ก)
    ขอบเขต["ลงทะเบียนทรัพยากร"](ข)
    ขอบเขต["เริ่มงาน"](งาน_1)
    ขอบเขต["เริ่มงาน"](งาน_2)
จบ

ให้ ผล = พก.เปิดขอบเขตงาน(เนื้อหา)
แสดง(ผล, ลำดับ)
"#;
    let tmp = PathBuf::from(std::env::temp_dir());
    let mut host = NativeHost::new(tmp, NetPolicy::default(), Some(5.0), true);
    let mut vm = Vm::new(SecurityLimitsConfig::cli_defaults());
    register_all_stdlib(&mut vm);
    let prog = compile_source(src).expect("compile");
    vm.execute_program(prog, Some(String::from("test_scope.thc")), &mut host).expect("run");
    assert_eq!(
        host.captured_stdout.trim(),
        "[10, 20] [\"งาน_1\", \"งาน_2\", \"ปิด_ข\", \"ปิด_ก\"]"
    );
    // Also verify NativeHost rejects default-deny HTTP directly
    let http_err = host
        .http_request(HttpRequestData {
            method: String::from("GET"),
            url: String::from("https://example.com/"),
            headers: Vec::new(),
            body: None,
            timeout_ms: Some(1000),
        })
        .unwrap_err();
    assert_eq!(http_err.code, "E581");
}
