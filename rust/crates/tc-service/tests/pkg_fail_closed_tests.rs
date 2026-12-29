//! Comprehensive 10-Step Fail-Closed Verification Tests for `thc pkg` & `thaicode.lock` v1.0 (`M2`).

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use ring::rand::SystemRandom;
use ring::signature::{Ed25519KeyPair, KeyPair};
use tc_service::pkg::archive_safe::{
    build_ustar_tar, compute_canonical_tree_sha256, gzip_stored, parse_and_validate_tar_gz,
    sha256_hex, SafeExtractLimits,
};
use tc_service::pkg::lockfile::{
    check_confusable_collisions, parse_pkg_lockfile, resolve_mvs, serialize_pkg_lockfile,
    validate_package_id,
};
use tc_service::pkg::minisign_verify::{
    base64_encode, blake2b_512, verify_minisign_prehashed, MinisignPublicKey, MinisignSignature,
};
use tc_service::pkg::tuf_lite::{TufRootMeta, TufSnapshotMeta, TufSnapshotTarget};
use tc_service::pkg::{
    fetch_from_static_registry_dir, validate_registry_transport, verify_lockfile_offline,
    write_lockfile_atomic, PkgFetchOptions,
};

struct TestKey {
    key_id: [u8; 8],
    pair: Ed25519KeyPair,
    pub_text: String,
    pub_parsed: MinisignPublicKey,
}

impl TestKey {
    fn generate(key_id: [u8; 8]) -> Self {
        let rng = SystemRandom::new();
        let pkcs8 = Ed25519KeyPair::generate_pkcs8(&rng).unwrap();
        let pair = Ed25519KeyPair::from_pkcs8(pkcs8.as_ref()).unwrap();
        let mut raw_pk = Vec::with_capacity(42);
        raw_pk.extend_from_slice(b"Ed");
        raw_pk.extend_from_slice(&key_id);
        raw_pk.extend_from_slice(pair.public_key().as_ref());
        let pub_b64 = base64_encode(&raw_pk);
        let pub_text = format!("untrusted comment: test minisign public key\n{}\n", pub_b64);
        let pub_parsed = MinisignPublicKey::parse(&pub_text).unwrap();
        Self {
            key_id,
            pair,
            pub_text,
            pub_parsed,
        }
    }

    fn sign_prehashed(&self, data: &[u8], trusted_comment: &str, alg: &[u8; 2]) -> String {
        let payload: Vec<u8> = if alg == b"ED" {
            blake2b_512(data).to_vec()
        } else {
            data.to_vec()
        };
        let sig = self.pair.sign(&payload);
        let mut sig_blob = Vec::with_capacity(74);
        sig_blob.extend_from_slice(alg);
        sig_blob.extend_from_slice(&self.key_id);
        sig_blob.extend_from_slice(sig.as_ref());

        let mut gmsg = Vec::with_capacity(64 + trusted_comment.len());
        gmsg.extend_from_slice(sig.as_ref());
        gmsg.extend_from_slice(trusted_comment.as_bytes());
        let gsig = self.pair.sign(&gmsg);

        format!(
            "untrusted comment: signature from thaicode test\n{}\ntrusted comment: {}\n{}\n",
            base64_encode(&sig_blob),
            trusted_comment,
            base64_encode(gsig.as_ref())
        )
    }
}

fn make_temp_dir(tag: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("thc_m2_{}_{}", tag, std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    dir
}

struct FixtureRegistry {
    dir: PathBuf,
    root_key: TestKey,
    pkg_key: TestKey,
    archive_sha256: String,
    tree_sha256: String,
}

fn build_fixture_registry(
    tag: &str,
    pkg_id: &str,
    version: &str,
    fingerprint: &str,
    meta_version: u64,
    expires_at_unix: u64,
    build_policy: &str,
    revoked: Vec<String>,
    archive_override: Option<Vec<u8>>,
) -> FixtureRegistry {
    let dir = make_temp_dir(tag);
    fs::create_dir_all(dir.join("meta")).unwrap();
    fs::create_dir_all(dir.join("archives")).unwrap();

    let root_key = TestKey::generate([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88]);
    let snap_key = TestKey::generate([0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28]);
    let pkg_key = TestKey::generate([0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38]);

    let archive_bytes = archive_override.unwrap_or_else(|| {
        let tar = build_ustar_tar(&[
            ("lib.thc", b'0', 0o644, "นิยาม ทักทาย()\n    คืนค่า \"สวัสดี\"\nจบ\n".as_bytes()),
            ("README.md", b'0', 0o644, b"# Demo Package\n"),
        ]);
        gzip_stored(&tar)
    });

    let archive_sha256 = sha256_hex(&archive_bytes);
    let tree_sha256 = match parse_and_validate_tar_gz(&archive_bytes, &SafeExtractLimits::default()) {
        Ok(files) => compute_canonical_tree_sha256(&files),
        Err(_) => "0".repeat(64),
    };
    let archive_size = archive_bytes.len() as u64;

    let archive_rel = "archives/pkg.tar.gz";
    fs::write(dir.join(archive_rel), &archive_bytes).unwrap();

    let trusted_comment = format!(
        "id={} version={} fingerprint={} archive-sha256={} tree-sha256={}",
        pkg_id, version, fingerprint, archive_sha256, tree_sha256
    );
    let pkg_sig = pkg_key.sign_prehashed(&archive_bytes, &trusted_comment, b"ED");
    let pkg_sig_b64 = base64_encode(pkg_sig.as_bytes());

    let root = TufRootMeta {
        schema: String::from("thaicode-tuf-root-1.0"),
        meta_version,
        expires_at_unix,
        expires_at_iso: String::from("2027-12-31T00:00:00Z"),
        root_keys_minisign: vec![root_key.pub_text.clone()],
        snapshot_key_minisign: snap_key.pub_text.clone(),
        package_signing_keys_minisign: vec![pkg_key.pub_text.clone()],
        revoked_packages: revoked,
        cooldown_hours: 24,
    };
    let root_bytes = serde_json::to_vec_pretty(&root).unwrap();
    let root_sig = root_key.sign_prehashed(&root_bytes, "tuf-root version=1", b"ED");
    fs::write(dir.join("meta").join("root.json"), &root_bytes).unwrap();
    fs::write(dir.join("meta").join("root.json.minisig"), &root_sig).unwrap();

    let mut targets = BTreeMap::new();
    targets.insert(
        pkg_id.to_string(),
        TufSnapshotTarget {
            version: version.to_string(),
            fingerprint: fingerprint.to_string(),
            size: archive_size,
            archive_sha256: archive_sha256.clone(),
            tree_sha256: tree_sha256.clone(),
            archive_rel_path: archive_rel.to_string(),
            minisig_b64: pkg_sig_b64,
            key_id: pkg_key.pub_parsed.key_id_hex(),
            trusted_comment,
            build_policy: build_policy.to_string(),
            published_at_unix: 1_798_000_000,
        },
    );
    let snap = TufSnapshotMeta {
        schema: String::from("thaicode-tuf-snapshot-1.0"),
        registry_id: String::from("thaicode-test-registry"),
        meta_version,
        expires_at_unix,
        expires_at_iso: String::from("2027-12-31T00:00:00Z"),
        targets,
    };
    let snap_bytes = serde_json::to_vec_pretty(&snap).unwrap();
    let snap_sig = snap_key.sign_prehashed(&snap_bytes, "tuf-snapshot version=1", b"ED");
    fs::write(dir.join("meta").join("snapshot.json"), &snap_bytes).unwrap();
    fs::write(dir.join("meta").join("snapshot.json.minisig"), &snap_sig).unwrap();

    FixtureRegistry {
        dir,
        root_key,
        pkg_key,
        archive_sha256,
        tree_sha256,
    }
}

#[test]
fn test_rfc7693_blake2b_vectors_and_minisign_prehash_enforcement() {
    // Official RFC 7693 test vectors
    let empty_hex: String = blake2b_512(b"").iter().map(|b| format!("{:02x}", b)).collect();
    assert_eq!(
        empty_hex,
        "786a02f742015903c6c6fd852552d272912f4740e15847618a86e217f71f5419d25e1031afee585313896444934eb04b903a685b1448b755d56f701afe9be2ce"
    );
    let abc_hex: String = blake2b_512(b"abc").iter().map(|b| format!("{:02x}", b)).collect();
    assert_eq!(
        abc_hex,
        "ba80a53f981c4d0d6a2797b69f12f6e94c212f14685ac4b74b12bb6fdbffa2d17d87c5392aab792dc252d5de4533cc9518d38aa8dbf1925ab92386edd4009923"
    );

    let key = TestKey::generate([1, 2, 3, 4, 5, 6, 7, 8]);
    let data = b"hello thaicode v2.1";
    let tc = "id=@thai/demo version=1.0.0";
    // Prehashed `ED` passes
    let sig_ed = MinisignSignature::parse(&key.sign_prehashed(data, tc, b"ED")).unwrap();
    assert!(verify_minisign_prehashed(&key.pub_parsed, &sig_ed, data, &["id=@thai/demo"]).is_ok());

    // Non-prehash `Ed` MUST fail-closed with E806 (DR-SEC-E4-05)
    let sig_legacy = MinisignSignature::parse(&key.sign_prehashed(data, tc, b"Ed")).unwrap();
    let err = verify_minisign_prehashed(&key.pub_parsed, &sig_legacy, data, &["id=@thai/demo"]).unwrap_err();
    assert_eq!(err.code, "E806");

    // Tampered message MUST fail E806
    let err2 = verify_minisign_prehashed(&key.pub_parsed, &sig_ed, b"tampered", &["id=@thai/demo"]).unwrap_err();
    assert_eq!(err2.code, "E806");
}

#[test]
fn test_all_10_fail_closed_gates_end_to_end() {
    let now = 1_800_000_000u64;
    let future = now + 86_400;
    let pkg_id = "@ไทย/การเงิน";
    let fp = "0123456789abcdef";

    // Happy path: full 10-step fetch -> deterministic lockfile -> offline verify
    let fix = build_fixture_registry("happy", pkg_id, "1.2.0", fp, 5, future, "none", vec![], None);
    let cas = make_temp_dir("happy_cas");
    let lock_dir = make_temp_dir("happy_proj");
    let lock_path = lock_dir.join("thaicode.lock");

    let opts = PkgFetchOptions {
        now_unix_sec: Some(now),
        ..PkgFetchOptions::default()
    };
    let (lock, summary) = fetch_from_static_registry_dir(
        &fix.dir,
        &fix.dir.to_string_lossy(),
        &[fix.root_key.pub_parsed.clone()],
        None,
        &[pkg_id],
        &cas,
        &opts,
    )
    .expect("happy path 10-step fetch must pass");
    assert_eq!(summary.verified_packages, 1);
    assert_eq!(lock.packages[0].archive_sha256, fix.archive_sha256);
    assert_eq!(lock.packages[0].tree_sha256, fix.tree_sha256);

    // Deterministic serialization round-trip
    write_lockfile_atomic(&lock_path, &lock).unwrap();
    let raw1 = fs::read(&lock_path).unwrap();
    assert!(!raw1.starts_with(&[0xEF, 0xBB, 0xBF]));
    assert!(!raw1.contains(&b'\r'));
    let parsed = parse_pkg_lockfile(&raw1).unwrap();
    assert_eq!(serialize_pkg_lockfile(&parsed), String::from_utf8(raw1).unwrap());

    // Step 10: Offline verification with pinned signing key
    let off = verify_lockfile_offline(&lock_path, &cas, Some(&[fix.pkg_key.pub_parsed.clone()])).unwrap();
    assert!(off.ok);
    assert_eq!(off.verified_packages, 1);

    // Gate 1: --frozen without lockfile -> E801
    let frozen_no_lock = PkgFetchOptions { frozen: true, now_unix_sec: Some(now), ..PkgFetchOptions::default() };
    let e1 = fetch_from_static_registry_dir(
        &fix.dir, &fix.dir.to_string_lossy(), &[fix.root_key.pub_parsed.clone()], None, &[pkg_id], &cas, &frozen_no_lock
    ).unwrap_err();
    assert_eq!(e1.code, "E801");

    // Gate 2: Mixed script in segment, Non-NFC, BiDi, Thai-Lao mix, >4 combining marks, confusable collision -> E802
    assert_eq!(validate_package_id("@ไทย/การเงินa", "nfc-uts39-single-script").unwrap_err().code, "E802"); // mixed Thai+Latn in segment
    assert_eq!(validate_package_id("@ไทย/น\u{0E4D}\u{0E32}", "nfc-uts39-single-script").unwrap_err().code, "E802"); // non-NFC decomposed SARA AM
    assert_eq!(validate_package_id("@ไทย/ก\u{202E}ข", "nfc-uts39-single-script").unwrap_err().code, "E802"); // BiDi
    assert_eq!(validate_package_id("@ไทย/กກ", "nfc-uts39-single-script").unwrap_err().code, "E802"); // Thai-Lao mix
    assert_eq!(validate_package_id("@thai/a\u{0301}\u{0301}\u{0301}\u{0301}\u{0301}", "nfc-uts39-single-script").unwrap_err().code, "E802"); // >4 combining marks
    assert_eq!(check_confusable_collisions(&["@ไทย/ก0", "@ไทย/ก๐"]).unwrap_err().code, "E802");

    // Gate 3: Rollback (meta_version 4 < 5) & Freeze (expired) -> E803
    let fix_rollback = build_fixture_registry("rollback", pkg_id, "1.2.0", fp, 4, future, "none", vec![], None);
    let e3_rb = fetch_from_static_registry_dir(
        &fix_rollback.dir, &fix_rollback.dir.to_string_lossy(), &[fix_rollback.root_key.pub_parsed.clone()],
        Some(&lock), &[pkg_id], &cas, &opts
    ).unwrap_err();
    assert_eq!(e3_rb.code, "E803");

    let fix_expired = build_fixture_registry("expired", pkg_id, "1.2.0", fp, 6, now - 10, "none", vec![], None);
    let e3_exp = fetch_from_static_registry_dir(
        &fix_expired.dir, &fix_expired.dir.to_string_lossy(), &[fix_expired.root_key.pub_parsed.clone()],
        Some(&lock), &[pkg_id], &cas, &opts
    ).unwrap_err();
    assert_eq!(e3_exp.code, "E803");

    // Gate 4: Fingerprint changed without --allow-fork-replace -> E804
    let fix_fork = build_fixture_registry("fork", pkg_id, "1.2.1", "fedcba9876543210", 6, future, "none", vec![], None);
    let e4 = fetch_from_static_registry_dir(
        &fix_fork.dir, &fix_fork.dir.to_string_lossy(), &[fix_fork.root_key.pub_parsed.clone()],
        Some(&lock), &[pkg_id], &cas, &opts
    ).unwrap_err();
    assert_eq!(e4.code, "E804");

    // Gate 4b: Git commit-id non-40-char SHA -> E804
    let mut bad_git_lock = lock.clone();
    bad_git_lock.packages[0].source_kind = String::from("git");
    bad_git_lock.packages[0].commit_id = Some(String::from("main"));
    let bad_git_toml = serialize_pkg_lockfile(&bad_git_lock);
    assert_eq!(parse_pkg_lockfile(bad_git_toml.as_bytes()).unwrap_err().code, "E804");

    // Gate 5/7: Revoked package -> E806
    let fix_revoked = build_fixture_registry("revoked", pkg_id, "1.2.0", fp, 6, future, "none", vec![format!("{}@1.2.0", pkg_id)], None);
    let e5 = fetch_from_static_registry_dir(
        &fix_revoked.dir, &fix_revoked.dir.to_string_lossy(), &[fix_revoked.root_key.pub_parsed.clone()],
        None, &[pkg_id], &cas, &opts
    ).unwrap_err();
    assert_eq!(e5.code, "E806");

    // Gate 6: Plain HTTP & --offline remote URL & Endless-Data overflow -> E805
    assert_eq!(validate_registry_transport("http://registry.example.com", false).unwrap_err().code, "E805");
    assert_eq!(validate_registry_transport("https://registry.example.com", true).unwrap_err().code, "E805");
    // Append extra bytes to archive on disk to trigger endless-data size guard
    let fix_endless = build_fixture_registry("endless", pkg_id, "1.2.0", fp, 6, future, "none", vec![], None);
    let mut bloated = fs::read(fix_endless.dir.join("archives/pkg.tar.gz")).unwrap();
    bloated.extend_from_slice(b"EXTRA_BYTES");
    fs::write(fix_endless.dir.join("archives/pkg.tar.gz"), &bloated).unwrap();
    let e6 = fetch_from_static_registry_dir(
        &fix_endless.dir, &fix_endless.dir.to_string_lossy(), &[fix_endless.root_key.pub_parsed.clone()],
        None, &[pkg_id], &cas, &opts
    ).unwrap_err();
    assert_eq!(e6.code, "E805");

    // Gate 8: Hardened Extraction rejects Symlink, Hardlink, Traversal `..`, Case-Collision -> E807
    let tar_symlink = gzip_stored(&build_ustar_tar(&[("evil", b'2', 0o777, b"")]));
    assert_eq!(parse_and_validate_tar_gz(&tar_symlink, &SafeExtractLimits::default()).unwrap_err().code, "E807");
    let tar_hardlink = gzip_stored(&build_ustar_tar(&[("evil", b'1', 0o644, b"")]));
    assert_eq!(parse_and_validate_tar_gz(&tar_hardlink, &SafeExtractLimits::default()).unwrap_err().code, "E807");
    let tar_trav = gzip_stored(&build_ustar_tar(&[("../escape.thc", b'0', 0o644, b"x")]));
    assert_eq!(parse_and_validate_tar_gz(&tar_trav, &SafeExtractLimits::default()).unwrap_err().code, "E807");
    let tar_case = gzip_stored(&build_ustar_tar(&[
        ("Mod.thc", b'0', 0o644, b"a"),
        ("mod.thc", b'0', 0o644, b"b"),
    ]));
    assert_eq!(parse_and_validate_tar_gz(&tar_case, &SafeExtractLimits::default()).unwrap_err().code, "E807");

    // Gate 10: build-policy != "none" -> E809
    let fix_script = build_fixture_registry("script", pkg_id, "1.2.0", fp, 6, future, "post-install", vec![], None);
    let e10 = fetch_from_static_registry_dir(
        &fix_script.dir, &fix_script.dir.to_string_lossy(), &[fix_script.root_key.pub_parsed.clone()],
        None, &[pkg_id], &cas, &opts
    ).unwrap_err();
    assert_eq!(e10.code, "E809");

    // M-1 + R2-M-1 regression: archive with executable mode 0o755 must succeed in BOTH
    // `install_to_atomic_cas` AND `verify_lockfile_offline` on Windows & Unix
    let exec_tar = gzip_stored(&build_ustar_tar(&[
        ("bin/tool.thc", b'0', 0o755, b"let x = 1\n"),
    ]));
    let exec_files = parse_and_validate_tar_gz(&exec_tar, &SafeExtractLimits::default()).unwrap();
    assert!(exec_files[0].executable);
    let exec_tree = compute_canonical_tree_sha256(&exec_files);
    let exec_arch_sha = sha256_hex(&exec_tar);
    let exec_cas = std::env::temp_dir().join(format!("thc_pkg_exec_cas_{}", std::process::id()));
    let _ = fs::remove_dir_all(&exec_cas);
    let installed_exec = tc_service::pkg::archive_safe::install_to_atomic_cas(&exec_cas, &exec_files, &exec_tree).unwrap();
    assert!(installed_exec.is_dir());

    let exec_tc = format!(
        "id=@thai/exectool version=1.0.0 fingerprint=1122334455667788 archive-sha256={} tree-sha256={}",
        exec_arch_sha, exec_tree
    );
    let exec_sig = fix.pkg_key.sign_prehashed(&exec_tar, &exec_tc, b"ED");
    let exec_lock_obj = tc_service::pkg::lockfile::PkgLockfileV1 {
        lock_version: "1.0".into(),
        resolver: "mvs-1".into(),
        unicode_version: "17.0.0".into(),
        package_policy: "nfc-uts39-single-script".into(),
        registry: tc_service::pkg::lockfile::RegistrySection {
            id: "test-reg".into(),
            url: "https://registry.example.test".into(),
            meta_version: 1,
            snapshot_sha256: "a".repeat(64),
            expires_at: future.to_string(),
            root_key_ids: vec![fix.root_key.pub_parsed.key_id_hex()],
        },
        packages: vec![tc_service::pkg::lockfile::LockedPackage {
            id: "@thai/exectool".into(),
            fingerprint: "1122334455667788".into(),
            version: "1.0.0".into(),
            source_kind: "registry".into(),
            commit_id: None,
            size: exec_tar.len() as u64,
            archive_sha256: exec_arch_sha,
            tree_sha256: exec_tree,
            build_policy: "none".into(),
            depexts: Vec::new(),
            signature: tc_service::pkg::lockfile::PackageSignature {
                format: "minisign-ed-v1".into(),
                key_id: fix.pkg_key.pub_parsed.key_id_hex(),
                trusted_comment: exec_tc,
                minisig_b64: exec_sig,
            },
        }],
    };
    let exec_lock_path = exec_cas.join("thaicode.lock");
    write_lockfile_atomic(&exec_lock_path, &exec_lock_obj).unwrap();
    let exec_verified = verify_lockfile_offline(
        &exec_lock_path,
        &exec_cas,
        Some(&[fix.pkg_key.pub_parsed.clone()]),
    )
    .unwrap();
    assert_eq!(exec_verified.verified_packages, 1);
    let _ = fs::remove_dir_all(&exec_cas);

    // M-3 regression: trusted_comment token prefix must NOT satisfy exact token check
    let prefix_sig_str = fix.pkg_key.sign_prehashed(
        b"hello",
        "id=@thai/foobar version=1.0.0-beta",
        b"ED",
    );
    let prefix_sig = MinisignSignature::parse(&prefix_sig_str).unwrap();
    let prefix_err = verify_minisign_prehashed(
        &fix.pkg_key.pub_parsed,
        &prefix_sig,
        b"hello",
        &["id=@thai/foo", "version=1.0.0"],
    ).unwrap_err();
    assert_eq!(prefix_err.code, "E806");

    // MVS-1 deterministic resolver
    let mut avail = BTreeMap::new();
    avail.insert(String::from("@thai/math"), vec!["1.0.0".into(), "1.2.0".into(), "1.5.0".into(), "2.0.0".into()]);
    let resolved = resolve_mvs(
        &[("@thai/math".into(), "1.0.0".into()), ("@thai/math".into(), "1.2.0".into())],
        &avail,
    ).unwrap();
    assert_eq!(resolved.get("@thai/math").map(String::as_str), Some("1.2.0"));

    for d in [
        &fix.dir, &cas, &lock_dir, &fix_rollback.dir, &fix_expired.dir,
        &fix_fork.dir, &fix_revoked.dir, &fix_endless.dir, &fix_script.dir,
    ] {
        let _ = fs::remove_dir_all(d);
    }
    let _ = Path::new(".");
}
