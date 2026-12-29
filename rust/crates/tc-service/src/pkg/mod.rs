//! `thc pkg` Lightweight Signed Static Package Engine — 10-Step Fail-Closed Pipeline (`M2`).
//!
//! Enforces `DR-V21-02` & `DR-SEC-E4-05` under `#![forbid(unsafe_code)]`:
//! 1. Lock Gate (`lock-version == "1.0"`, `--frozen`/`--locked`)
//! 2. Identifier & Confusable Gate (pre-NFC, UTS #39 single-script, BiDi/Cf, >4 marks, `thai_skeleton`)
//! 3. TUF-lite State Gate (pinned `now`, root/snapshot signatures, anti-rollback/freeze/mix-and-match)
//! 4. Origin & Fingerprint Gate (40-char Git SHA, permanent 64-bit `fingerprint` unless `--allow-fork-replace`)
//! 5. Single Signed Authority Gate (only signed TUF metadata / verified lockfile)
//! 6. Transport & Endless-Data Gate (HTTPS-only remote, exact `size` cap, `--offline` zero-socket)
//! 7. Pre-Extraction Crypto Gate (`archive-sha256`, Minisign `ED` prehashed BLAKE2b-512 + `trusted-comment`, not revoked)
//! 8. Hardened Extraction Gate (no Symlink/Hardlink/FIFO/Device/Traversal/Case-Collision, `O_NOFOLLOW`)
//! 9. Canonical `tree-sha256` & Atomic Read-Only Local CAS
//! 10. No-Exec (`build-policy = "none"`) & Offline Verification (`thc pkg verify`).

pub mod archive_safe;
pub mod lockfile;
pub mod minisign_verify;
pub mod tuf_lite;

use std::collections::BTreeMap;
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;

use archive_safe::{
    compute_cas_tree_sha256, install_to_atomic_cas, parse_and_validate_tar_gz, sha256_hex,
    SafeExtractLimits,
};
use lockfile::{
    parse_pkg_lockfile, serialize_pkg_lockfile, validate_locked_package_fields,
    LockedPackage, PackageSignature, PkgLockfileV1, RegistrySection, DEFAULT_PACKAGE_POLICY,
    DEFAULT_RESOLVER, LOCK_VERSION_V1,
};
use minisign_verify::{verify_minisign_prehashed, MinisignPublicKey, MinisignSignature};
use tuf_lite::{is_package_revoked, verify_tuf_lite_state};

#[derive(Debug, Clone)]
pub struct PkgFetchOptions {
    pub frozen: bool,
    pub offline: bool,
    pub allow_fork_replace: bool,
    pub now_unix_sec: Option<u64>,
    pub extract_limits: SafeExtractLimits,
}

impl Default for PkgFetchOptions {
    fn default() -> Self {
        Self {
            frozen: false,
            offline: false,
            allow_fork_replace: false,
            now_unix_sec: None,
            extract_limits: SafeExtractLimits::default(),
        }
    }
}

#[derive(Debug, Clone)]
pub struct PkgVerifySummary {
    pub ok: bool,
    pub verified_packages: usize,
    pub cas_paths: BTreeMap<String, PathBuf>,
    pub meta_version: u64,
    pub snapshot_sha256: String,
}

fn current_unix_sec(override_now: Option<u64>) -> u64 {
    override_now.unwrap_or_else(|| {
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0)
    })
}

fn e801(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E801",
        "pkg_lock",
        format!("ละเมิดโหมด --frozen/--locked ของ thaicode.lock ({})", reason),
        "อัปเดตและล็อกไฟล์ thaicode.lock ด้วย thc pkg lock ก่อนรันใน CI",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "frozen_lock_violation", false)
}

fn e804(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E804",
        "pkg_lock",
        format!("แหล่งที่มาแพ็กเกจไม่ปลอดภัย (Git ไม่ใช่ 40-char SHA หรือ fingerprint เปลี่ยน) ({})", reason),
        "ตรึง commit-id เป็นแฮช SHA 40 ตัวอักษรเต็ม และตรวจสอบก่อนใช้ --allow-fork-replace",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "fingerprint_changed", false)
}

fn e805(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E805",
        "pkg_lock",
        format!("การดาวน์โหลดแพ็กเกจละเมิดโหมด --offline, HTTPS หรือขนาดเกิน size ที่ลงนาม ({})", reason),
        "ตรวจสอบนโยบายเครือข่าย HTTPS หรือใช้แคชออฟไลน์ที่ยืนยันแฮชแล้ว",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "transport_or_endless_data", true)
}

fn e806(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E806",
        "pkg_lock",
        format!("ลายเซ็น Minisign ED (prehashed) หรือ archive-sha256 หรือ trusted-comment ไม่ผ่าน ({})", reason),
        "ปฏิเสธอาร์ไคฟ์ทันทีและตรวจลายเซ็นด้วย Root Public Key แบบ out-of-band",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "pre_extract_crypto_failed", false)
}

/// Step 6 Guard: Validate registry URL policy (rejects plain HTTP, rejects remote URLs in `--offline`).
pub fn validate_registry_transport(url: &str, offline: bool) -> Result<(), Diagnostic> {
    if url.starts_with("http://") {
        return Err(e805("ปฏิเสธการเชื่อมต่อ http:// ที่ไม่เข้ารหัส (บังคับ https:// เท่านั้น)"));
    }
    if url.starts_with("https://") {
        if offline {
            return Err(e805("โหมด --offline ห้ามเปิดการเชื่อมต่อเครือข่ายไปยังรีจิสทรีระยะไกล"));
        }
        return Ok(());
    }
    if url.starts_with("file://") || Path::new(url).exists() {
        return Ok(());
    }
    Err(e805(&format!("รูปแบบ URL ของรีจิสทรีไม่รองรับหรือไม่พบพาธท้องถิ่น: \"{}\"", url)))
}

/// Step 6 Endless-Data Guard: Stream-read a file enforcing exact signed `expected_size` ceiling.
pub fn read_bounded_exact_size(path: &Path, expected_size: u64) -> Result<Vec<u8>, Diagnostic> {
    let mut f = fs::File::open(path)
        .map_err(|e| e805(&format!("เปิดอาร์ไคฟ์ \"{}\" ไม่สำเร็จ: {}", path.display(), e)))?;
    let max_read = expected_size.saturating_add(1);
    let mut buf = Vec::with_capacity((expected_size as usize).min(1024 * 1024));
    let mut limited = (&mut f).take(max_read);
    limited
        .read_to_end(&mut buf)
        .map_err(|e| e805(&format!("อ่านอาร์ไคฟ์ไม่สำเร็จ: {}", e)))?;
    if (buf.len() as u64) > expected_size {
        return Err(e805(&format!(
            "อาร์ไคฟ์มีขนาดเกินค่า size ที่ลงนาม ({} > {} ไบต์ — Endless-Data Guard)",
            buf.len(),
            expected_size
        )));
    }
    if (buf.len() as u64) != expected_size {
        return Err(e805(&format!(
            "อาร์ไคฟ์มีขนาดไม่ตรงกับค่า size ที่ลงนาม ({} != {} ไบต์)",
            buf.len(),
            expected_size
        )));
    }
    Ok(buf)
}

/// Execute Steps 1–10 Fail-Closed against a static local registry directory and install into Local CAS.
pub fn fetch_from_static_registry_dir(
    registry_dir: &Path,
    registry_url_label: &str,
    pinned_root_keys: &[MinisignPublicKey],
    existing_lock: Option<&PkgLockfileV1>,
    requested_packages: &[&str],
    cas_root: &Path,
    opts: &PkgFetchOptions,
) -> Result<(PkgLockfileV1, PkgVerifySummary), Diagnostic> {
    let now = current_unix_sec(opts.now_unix_sec);

    // Step 1: Frozen lock gate
    if opts.frozen && existing_lock.is_none() {
        return Err(e801("โหมด --frozen ต้องมีไฟล์ thaicode.lock อยู่แล้ว"));
    }

    // Step 6: Transport gate
    validate_registry_transport(registry_url_label, opts.offline)?;

    // Step 3: TUF-lite State Gate (root.json + snapshot.json + signatures + anti-rollback/freeze/mix-and-match)
    let root_bytes = fs::read(registry_dir.join("meta").join("root.json"))
        .map_err(|e| e805(&format!("อ่าน meta/root.json ไม่สำเร็จ: {}", e)))?;
    let root_sig = fs::read_to_string(registry_dir.join("meta").join("root.json.minisig"))
        .map_err(|e| e806(&format!("อ่าน meta/root.json.minisig ไม่สำเร็จ: {}", e)))?;
    let snap_bytes = fs::read(registry_dir.join("meta").join("snapshot.json"))
        .map_err(|e| e805(&format!("อ่าน meta/snapshot.json ไม่สำเร็จ: {}", e)))?;
    let snap_sig = fs::read_to_string(registry_dir.join("meta").join("snapshot.json.minisig"))
        .map_err(|e| e806(&format!("อ่าน meta/snapshot.json.minisig ไม่สำเร็จ: {}", e)))?;

    let prev_meta_ver = existing_lock.map(|l| l.registry.meta_version);
    let expected_snap = if opts.frozen {
        existing_lock.map(|l| l.registry.snapshot_sha256.as_str())
    } else {
        None
    };

    let tuf = verify_tuf_lite_state(
        pinned_root_keys,
        &root_bytes,
        &root_sig,
        &snap_bytes,
        &snap_sig,
        prev_meta_ver,
        expected_snap,
        now,
    )?;

    let policy = existing_lock
        .map(|l| l.package_policy.as_str())
        .unwrap_or(DEFAULT_PACKAGE_POLICY);

    let mut locked_packages: Vec<LockedPackage> = Vec::new();
    let mut cas_paths: BTreeMap<String, PathBuf> = BTreeMap::new();

    for &pkg_id in requested_packages {
        // Step 2: Identifier validation
        lockfile::validate_package_id(pkg_id, policy)?;

        // Step 5: Single Signed Authority (lookup target strictly inside verified TUF snapshot)
        let target = tuf
            .snapshot
            .targets
            .get(pkg_id)
            .ok_or_else(|| e806(&format!("ไม่พบแพ็กเกจ \"{}\" ใน snapshot.json ที่ลงนามแล้ว", pkg_id)))?;

        // Revocation check
        if is_package_revoked(&tuf.root, pkg_id, &target.version) {
            return Err(e806(&format!(
                "แพ็กเกจ \"{}@{}\" ถูกเพิกถอนในรายการ revoked แล้ว",
                pkg_id, target.version
            )));
        }

        // Step 4: Fingerprint continuity & frozen lock parity
        if let Some(prev_lock) = existing_lock {
            if let Some(prev_pkg) = prev_lock.packages.iter().find(|p| p.id == pkg_id) {
                if prev_pkg.fingerprint != target.fingerprint && !opts.allow_fork_replace {
                    return Err(e804(&format!(
                        "fingerprint ของ \"{}\" เปลี่ยนจาก {} เป็น {} (ระบุ --allow-fork-replace หากตั้งใจ)",
                        pkg_id, prev_pkg.fingerprint, target.fingerprint
                    )));
                }
                if opts.frozen
                    && (prev_pkg.version != target.version
                        || prev_pkg.archive_sha256 != target.archive_sha256
                        || prev_pkg.tree_sha256 != target.tree_sha256)
                {
                    return Err(e801(&format!(
                        "แพ็กเกจ \"{}\" ในรีจิสทรีไม่ตรงกับ thaicode.lock ในโหมด --frozen",
                        pkg_id
                    )));
                }
            } else if opts.frozen {
                return Err(e801(&format!(
                    "แพ็กเกจใหม่ \"{}\" ไม่มีอยู่ใน thaicode.lock ภายใต้โหมด --frozen",
                    pkg_id
                )));
            }
        }

        let pkg_entry = LockedPackage {
            id: pkg_id.to_string(),
            fingerprint: target.fingerprint.clone(),
            version: target.version.clone(),
            source_kind: String::from("registry"),
            commit_id: None,
            size: target.size,
            archive_sha256: target.archive_sha256.clone(),
            tree_sha256: target.tree_sha256.clone(),
            build_policy: target.build_policy.clone(),
            depexts: Vec::new(),
            signature: PackageSignature {
                format: String::from("minisign-ed-v1"),
                key_id: target.key_id.clone(),
                trusted_comment: target.trusted_comment.clone(),
                minisig_b64: target.minisig_b64.clone(),
            },
        };
        // Step 10 (build-policy == "none") + static field validation
        validate_locked_package_fields(&pkg_entry, policy)?;

        // Step 6: Validate archive_rel_path containment inside registry_dir + endless-data bounded read
        let archive_path = resolve_safe_registry_rel_path(registry_dir, &target.archive_rel_path)?;
        let archive_bytes = read_bounded_exact_size(&archive_path, target.size)?;

        // Step 7: Pre-Extraction Crypto Gate (archive-sha256 + Minisign ED prehashed + trusted-comment)
        let actual_archive_sha = sha256_hex(&archive_bytes);
        if actual_archive_sha != target.archive_sha256 {
            return Err(e806(&format!(
                "archive-sha256 ของ \"{}\" ไม่ตรง (คาดหวัง {}, ได้ {})",
                pkg_id, target.archive_sha256, actual_archive_sha
            )));
        }
        let sig = MinisignSignature::parse(&target.minisig_b64)?;
        let signing_pk = tuf
            .pkg_signing_keys
            .iter()
            .find(|pk| pk.key_id == sig.key_id)
            .ok_or_else(|| e806("ไม่พบกุญแจสาธารณะลงนามแพ็กเกจที่ได้รับอนุญาตจาก root.json"))?;
        let tok_id = format!("id={}", pkg_id);
        let tok_ver = format!("version={}", target.version);
        let tok_fp = format!("fingerprint={}", target.fingerprint);
        let tok_arch = format!("archive-sha256={}", target.archive_sha256);
        let tok_tree = format!("tree-sha256={}", target.tree_sha256);
        verify_minisign_prehashed(
            signing_pk,
            &sig,
            &archive_bytes,
            &[&tok_id, &tok_ver, &tok_fp, &tok_arch, &tok_tree],
        )?;

        // Step 8: Hardened Extraction Gate
        let extracted = parse_and_validate_tar_gz(&archive_bytes, &opts.extract_limits)?;

        // Step 9: Canonical tree-sha256 & Atomic Read-Only CAS
        let cas_dir = install_to_atomic_cas(cas_root, &extracted, &target.tree_sha256)?;
        cas_paths.insert(pkg_id.to_string(), cas_dir);
        locked_packages.push(pkg_entry);
    }

    // Confusable check across all resolved packages
    let id_refs: Vec<&str> = locked_packages.iter().map(|p| p.id.as_str()).collect();
    lockfile::check_confusable_collisions(&id_refs)?;

    let new_lock = PkgLockfileV1 {
        lock_version: String::from(LOCK_VERSION_V1),
        resolver: String::from(DEFAULT_RESOLVER),
        unicode_version: String::from(tc_core::UNICODE_PINNED_VERSION),
        package_policy: policy.to_string(),
        registry: RegistrySection {
            id: tuf.snapshot.registry_id.clone(),
            url: registry_url_label.to_string(),
            meta_version: tuf.snapshot.meta_version,
            snapshot_sha256: tuf.snapshot_sha256.clone(),
            expires_at: tuf.snapshot.expires_at_iso.clone(),
            root_key_ids: pinned_root_keys.iter().map(|k| k.key_id_hex()).collect(),
        },
        packages: locked_packages,
    };

    let summary = PkgVerifySummary {
        ok: true,
        verified_packages: cas_paths.len(),
        cas_paths,
        meta_version: tuf.snapshot.meta_version,
        snapshot_sha256: tuf.snapshot_sha256,
    };
    Ok((new_lock, summary))
}

/// Step 10 Offline Verification (`thc pkg verify --offline`):
/// parses `thaicode.lock` v1.0, validates every package gate & recomputes every CAS `tree-sha256` offline.
pub fn verify_lockfile_offline(
    lock_path: &Path,
    cas_root: &Path,
    pinned_signing_keys: Option<&[MinisignPublicKey]>,
) -> Result<PkgVerifySummary, Diagnostic> {
    let raw = fs::read(lock_path)
        .map_err(|e| e801(&format!("อ่านไฟล์ล็อก \"{}\" ไม่สำเร็จ: {}", lock_path.display(), e)))?;
    let lock = parse_pkg_lockfile(&raw)?;

    let mut cas_paths = BTreeMap::new();
    for pkg in &lock.packages {
        validate_locked_package_fields(pkg, &lock.package_policy)?;
        let tree_dir = cas_root.join("trees").join(&pkg.tree_sha256);
        if !tree_dir.is_dir() {
            return Err(e801(&format!(
                "ไม่พบต้นไม้แพ็กเกจ \"{}\" ใน Local CAS ({})",
                pkg.id,
                tree_dir.display()
            )));
        }
        let actual_tree = compute_cas_tree_sha256(cas_root, &pkg.tree_sha256)?;
        if actual_tree != pkg.tree_sha256 {
            return Err(Diagnostic::new(
                "E808",
                "pkg_lock",
                format!(
                    "ค่า tree-sha256 ใน Local CAS ของ \"{}\" ไม่ตรงกับ thaicode.lock ({} != {})",
                    pkg.id, actual_tree, pkg.tree_sha256
                ),
                "ปฏิเสธการใช้งานและดึงแพ็กเกจที่ลงนามใหม่",
            )
            .with_span(None, SourceSpan::point(1, 1, 1, 0))
            .with_meta("pkg_lock", "cas_tree_mismatch", false));
        }

        // Verify signature metadata structure (and cryptographic global signature if key provided)
        let sig = MinisignSignature::parse(&pkg.signature.minisig_b64)?;
        if &sig.alg != b"ED" {
            return Err(e806("พบลายเซ็นที่ไม่ใช่โหมด ED prehashed ใน thaicode.lock"));
        }
        if let Some(keys) = pinned_signing_keys {
            let pk = keys
                .iter()
                .find(|k| k.key_id == sig.key_id)
                .ok_or_else(|| e806("ไม่พบกุญแจสาธารณะที่ตรงกับ key-id ใน thaicode.lock"))?;
            let verifier = ring::signature::UnparsedPublicKey::new(&ring::signature::ED25519, &pk.ed25519_pk);
            let mut gmsg = Vec::with_capacity(64usize.saturating_add(sig.trusted_comment.len()));
            gmsg.extend_from_slice(&sig.sig);
            gmsg.extend_from_slice(sig.trusted_comment.as_bytes());
            verifier
                .verify(&gmsg, &sig.global_sig)
                .map_err(|_| e806("Global signature ของแพ็กเกจใน thaicode.lock ไม่ผ่านการตรวจ"))?;
        }
        cas_paths.insert(pkg.id.clone(), tree_dir);
    }

    Ok(PkgVerifySummary {
        ok: true,
        verified_packages: cas_paths.len(),
        cas_paths,
        meta_version: lock.registry.meta_version,
        snapshot_sha256: lock.registry.snapshot_sha256,
    })
}

/// Defense-in-depth containment guard for `target.archive_rel_path` inside `registry_dir` (`E807`).
fn resolve_safe_registry_rel_path(registry_dir: &Path, rel: &str) -> Result<PathBuf, Diagnostic> {
    let sp = SourceSpan::point(1, 1, 1, 0);
    if rel.is_empty()
        || rel.contains('\0')
        || rel.contains('\\')
        || rel.starts_with('/')
        || rel.contains(':')
    {
        return Err(Diagnostic::new(
            "E807",
            "pkg_lock",
            format!("พาธอาร์ไคฟ์ \"{}\" ละเมิดขอบเขตคลังแพ็กเกจ (ปฏิเสธ absolute/drive/backslash)", rel),
            "ใช้พาธสัมพัทธ์ POSIX ภายในคลังแพ็กเกจเท่านั้น",
        )
        .with_span(None, sp));
    }
    let mut safe_rel = PathBuf::new();
    for seg in rel.split('/') {
        if seg.is_empty() || seg == "." || seg == ".." {
            return Err(Diagnostic::new(
                "E807",
                "pkg_lock",
                format!("พาธอาร์ไคฟ์ \"{}\" มีการไต่พาธหรือเซกเมนต์ต้องห้าม (..)", rel),
                "ใช้พาธสัมพัทธ์ปกติภายในคลังแพ็กเกจเท่านั้น",
            )
            .with_span(None, sp));
        }
        safe_rel.push(seg);
    }
    let candidate = registry_dir.join(&safe_rel);
    let canon_root = fs::canonicalize(registry_dir).map_err(|e| {
        Diagnostic::new("E805", "pkg_lock", format!("ไม่พบโฟลเดอร์คลังแพ็กเกจ: {}", e), "")
            .with_span(None, sp)
    })?;
    let canon_cand = fs::canonicalize(&candidate).map_err(|e| {
        Diagnostic::new("E805", "pkg_lock", format!("ไม่พบไฟล์อาร์ไคฟ์ \"{}\": {}", rel, e), "")
            .with_span(None, sp)
    })?;
    if !canon_cand.starts_with(&canon_root) {
        return Err(Diagnostic::new(
            "E807",
            "pkg_lock",
            format!("พาธอาร์ไคฟ์ \"{}\" ชี้ออกนอกขอบเขตคลังแพ็กเกจ (Symlink/Path Escape)", rel),
            "ห้ามใช้ symlink หรือพาธออกนอกโฟลเดอร์คลังแพ็กเกจ",
        )
        .with_span(None, sp));
    }
    Ok(canon_cand)
}

/// Write `thaicode.lock` safely (temp file -> atomic swap with rollback backup) so a failed run never loses the lockfile.
pub fn write_lockfile_atomic(lock_path: &Path, lock: &PkgLockfileV1) -> Result<(), Diagnostic> {
    let sp = SourceSpan::point(1, 1, 1, 0);
    let serialized = serialize_pkg_lockfile(lock);
    let tmp = lock_path.with_extension(format!("lock.{}.tmp", std::process::id()));
    let mut f = fs::File::create(&tmp).map_err(|e| {
        Diagnostic::new(
            "E808",
            "pkg_lock",
            format!("สร้างไฟล์ชั่วคราวสำหรับ thaicode.lock ไม่สำเร็จ: {}", e),
            "ตรวจสอบสิทธิ์การเขียนในโฟลเดอร์โปรเจกต์",
        )
        .with_span(None, sp)
    })?;
    std::io::Write::write_all(&mut f, serialized.as_bytes()).map_err(|e| {
        let _ = fs::remove_file(&tmp);
        Diagnostic::new(
            "E808",
            "pkg_lock",
            format!("เขียนไฟล์ชั่วคราวสำหรับ thaicode.lock ไม่สำเร็จ: {}", e),
            "ตรวจสอบสิทธิ์การเขียนในโฟลเดอร์โปรเจกต์",
        )
        .with_span(None, sp)
    })?;
    let _ = f.sync_all();
    drop(f);

    // Direct rename works atomically on POSIX and when target doesn't exist on Windows
    if fs::rename(&tmp, lock_path).is_ok() {
        return Ok(());
    }

    // Windows replacement fallback: preserve existing lockfile in `.bak` until new file is safely moved
    let bak = lock_path.with_extension(format!("lock.{}.bak", std::process::id()));
    let _ = fs::remove_file(&bak);
    fs::rename(lock_path, &bak).map_err(|e| {
        let _ = fs::remove_file(&tmp);
        Diagnostic::new(
            "E808",
            "pkg_lock",
            format!("สำรอง thaicode.lock เดิมก่อนย้ายทับไม่สำเร็จ: {}", e),
            "ตรวจสอบสิทธิ์การเขียนหรือไฟล์ที่ถูกล็อก",
        )
        .with_span(None, sp)
    })?;

    match fs::rename(&tmp, lock_path) {
        Ok(()) => {
            let _ = fs::remove_file(&bak);
            Ok(())
        }
        Err(e) => {
            // Rollback original lockfile so user never loses both files
            let _ = fs::rename(&bak, lock_path);
            let _ = fs::remove_file(&tmp);
            Err(Diagnostic::new(
                "E808",
                "pkg_lock",
                format!("ย้าย thaicode.lock แบบอะตอมไม่สำเร็จ (ย้อนคืนไฟล์เดิมแล้ว): {}", e),
                "ตรวจสอบสิทธิ์การเขียนในโฟลเดอร์โปรเจกต์",
            )
            .with_span(None, sp))
        }
    }
}
