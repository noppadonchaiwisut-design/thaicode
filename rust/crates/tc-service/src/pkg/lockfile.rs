//! Deterministic `thaicode.lock` v1.0 Schema, Serializer, Parser, Package-ID Policy & MVS Resolver (`M2`).
//!
//! Aligned with `DR-V21-02` and Option 1 decisions:
//! - `lock-version = "1.0"`, `resolver = "mvs-1"`, `unicode-version = "17.0.0"`
//! - `package-policy = "nfc-uts39-single-script"` (default; also supports `"ascii-strict"`)
//! - Strict UTF-8 No-BOM, LF-only, lexicographically sorted serialization
//! - Pre-NFC validation (rejects non-NFC, >4 combining marks, BiDi/Cf, Thai-Lao mix, confusable collisions)

use std::collections::{BTreeMap, BTreeSet};
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;
use tc_unicode::grapheme::is_grapheme_extend;
use tc_unicode::normalize_nfc;
use tc_unicode::security::{check_forbidden_cf, check_ntfs_segment, check_script_mixing, thai_skeleton};
use tc_unicode::wtt::validate_thai_identifier;

pub const LOCK_VERSION_V1: &str = "1.0";
pub const DEFAULT_RESOLVER: &str = "mvs-1";
pub const DEFAULT_PACKAGE_POLICY: &str = "nfc-uts39-single-script";
pub const MAX_CONSECUTIVE_COMBINING_MARKS: usize = 4;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RegistrySection {
    pub id: String,
    pub url: String,
    pub meta_version: u64,
    pub snapshot_sha256: String,
    pub expires_at: String,
    pub root_key_ids: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PackageSignature {
    pub format: String, // "minisign-ed-v1"
    pub key_id: String,
    pub trusted_comment: String,
    pub minisig_b64: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LockedPackage {
    pub id: String,
    pub fingerprint: String, // 16-hex 64-bit permanent identity
    pub version: String,
    pub source_kind: String, // "registry" | "git" | "path"
    pub commit_id: Option<String>,
    pub size: u64,
    pub archive_sha256: String,
    pub tree_sha256: String,
    pub build_policy: String, // MUST be "none"
    pub depexts: Vec<String>,
    pub signature: PackageSignature,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PkgLockfileV1 {
    pub lock_version: String,
    pub resolver: String,
    pub unicode_version: String,
    pub package_policy: String,
    pub registry: RegistrySection,
    pub packages: Vec<LockedPackage>,
}

fn e800(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E800",
        "pkg_lock",
        format!("โครงสร้างหรือรุ่นของ thaicode.lock v1.0 ไม่ถูกต้อง ({})", reason),
        "ตรวจสอบฟิลด์บังคับ lock-version = \"1.0\", [registry], และ [[package]] ใน thaicode.lock",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "lockfile_schema_error", false)
}

fn e802(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E802",
        "pkg_lock",
        format!("ชื่อแพ็กเกจละเมิดกฎ Unicode NFC / UTS #39 หรือพบอักขระสับสน ({})", reason),
        "ใช้ชื่อแพ็กเกจ @namespace/name แบบ NFC สคริปต์เดียว ปราศจาก BiDi/Cf หรือการปลอมสับสน",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "pkg_name_confusable", false)
}

fn e804(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E804",
        "pkg_lock",
        format!("แหล่งที่มาแพ็กเกจไม่ปลอดภัย (Git ไม่ใช่ 40-char SHA หรือ fingerprint เปลี่ยน) ({})", reason),
        "ตรึง commit-id เป็นแฮช SHA 40 ตัวอักษรเต็ม และตรวจสอบก่อนใช้ --allow-fork-replace",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "pkg_origin_or_fingerprint", false)
}

fn e809(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E809",
        "pkg_lock",
        format!("ปฏิเสธแพ็กเกจที่พยายามรันสคริปต์หลังติดตั้ง (build-policy != \"none\") ({})", reason),
        "แพ็กเกจ ThaiCode v2.1 บังคับ build-policy = \"none\" โดยห้ามรันสคริปต์อัตโนมัติ",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "build_policy_denied", false)
}

/// Step 2 Gate: Validate `@namespace/name` under `nfc-uts39-single-script` or `ascii-strict`.
/// Strictly rejects non-NFC (NEVER auto-normalizes), BiDi/Cf, >4 combining marks, mixed scripts, and NTFS devices.
pub fn validate_package_id(raw_id: &str, policy: &str) -> Result<(), Diagnostic> {
    let sp = SourceSpan::point(1, 1, 1, 0);
    if raw_id.is_empty() {
        return Err(e802("ชื่อแพ็กเกจว่าง"));
    }
    // Reject non-NFC BEFORE anything else (never auto-normalize!)
    if normalize_nfc(raw_id) != raw_id {
        return Err(e802(&format!(
            "ชื่อแพ็กเกจ \"{}\" ไม่ใช่รูป Unicode NFC (ห้ามแปลงอัตโนมัติ)",
            raw_id
        )));
    }
    check_forbidden_cf(raw_id, sp).map_err(|_| e802("พบอักขระ Default_Ignorable / Cf / BiDi ต้องห้าม"))?;

    let Some(rest) = raw_id.strip_prefix('@') else {
        return Err(e802("ชื่อแพ็กเกจต้องขึ้นต้นด้วย @namespace/name"));
    };
    let Some((ns, pkg)) = rest.split_once('/') else {
        return Err(e802("ชื่อแพ็กเกจต้องมีรูปแบบ @namespace/name"));
    };
    if ns.is_empty() || pkg.is_empty() || pkg.contains('/') {
        return Err(e802("namespace หรือ name ว่างหรือมี / ซ้อน"));
    }

    for seg in [ns, pkg] {
        if seg.chars().count() > 64 {
            return Err(e802("ความยาว segment เกิน 64 อักขระ"));
        }
        check_ntfs_segment(seg, sp).map_err(|_| e802(&format!("segment \"{}\" ละเมิดกฎ NTFS", seg)))?;

        // Reject > 4 consecutive combining marks (anti-Zalgo)
        let mut run = 0usize;
        for ch in seg.chars() {
            if is_grapheme_extend(ch) {
                run = run.saturating_add(1);
                if run > MAX_CONSECUTIVE_COMBINING_MARKS {
                    return Err(e802(&format!(
                        "พบเครื่องหมายกำกับซ้อนติดกันเกิน {} ตัวใน \"{}\"",
                        MAX_CONSECUTIVE_COMBINING_MARKS, seg
                    )));
                }
            } else {
                run = 0;
            }
        }

        if policy == "ascii-strict" {
            let b = seg.as_bytes();
            let ok = !b.is_empty()
                && b[0].is_ascii_lowercase()
                && b.iter()
                    .all(|&c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-' || c == b'_');
            if !ok {
                return Err(e802(&format!(
                    "นโยบาย ascii-strict อนุญาตเฉพาะ [a-z0-9_-] ขึ้นต้นด้วย [a-z]: \"{}\"",
                    seg
                )));
            }
        } else if policy == "nfc-uts39-single-script" {
            let scripts = check_script_mixing(seg, true, sp)
                .map_err(|_| e802(&format!("พบการผสมสคริปต์ต้องห้ามใน \"{}\"", seg)))?;
            if scripts.contains("Thai") {
                if validate_thai_identifier(seg, sp).is_err() {
                    return Err(e802(&format!(
                        "ลำดับสระ/วรรณยุกต์ไทยไม่ผ่าน WTT 2.0 ใน \"{}\"",
                        seg
                    )));
                }
            } else if scripts.contains("Latn") {
                let first = seg.chars().next().unwrap_or(' ');
                if !first.is_ascii_lowercase() {
                    return Err(e802(&format!(
                        "segment ภาษาอังกฤษต้องขึ้นต้นด้วย [a-z]: \"{}\"",
                        seg
                    )));
                }
                if !seg
                    .chars()
                    .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-' || c == '_')
                {
                    return Err(e802(&format!(
                        "segment ภาษาอังกฤษอนุญาตเฉพาะ [a-z0-9_-]: \"{}\"",
                        seg
                    )));
                }
            } else {
                return Err(e802(&format!(
                    "segment \"{}\" ต้องเป็นสคริปต์ไทยหรืออังกฤษตัวพิมพ์เล็กเท่านั้น",
                    seg
                )));
            }
        } else {
            return Err(e800(&format!("ไม่รู้จัก package-policy \"{}\"", policy)));
        }
    }
    Ok(())
}

/// Detect confusable collisions across package IDs using `casefold(skeleton(id))`.
pub fn check_confusable_collisions(ids: &[&str]) -> Result<(), Diagnostic> {
    let mut seen: BTreeMap<String, &str> = BTreeMap::new();
    for &id in ids {
        let skel = thai_skeleton(id).to_lowercase();
        if let Some(&existing) = seen.get(&skel) {
            if existing != id {
                return Err(e802(&format!(
                    "ชื่อแพ็กเกจ \"{}\" ชนรูปแบบสับสน (confusable skeleton) กับ \"{}\"",
                    id, existing
                )));
            }
        } else {
            seen.insert(skel, id);
        }
    }
    Ok(())
}

pub fn is_valid_hex(s: &str, expected_len: usize) -> bool {
    s.len() == expected_len
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// Validate a locked package's static invariants (Steps 2, 4, 10).
pub fn validate_locked_package_fields(pkg: &LockedPackage, policy: &str) -> Result<(), Diagnostic> {
    validate_package_id(&pkg.id, policy)?;
    if !is_valid_hex(&pkg.fingerprint, 16) {
        return Err(e804(&format!(
            "fingerprint ของ \"{}\" ต้องเป็นเลขฐานสิบหก 16 ตัว (64-bit)",
            pkg.id
        )));
    }
    if parse_semver(&pkg.version).is_none() {
        return Err(e800(&format!("รุ่น \"{}\" ของ \"{}\" ไม่ใช่ SemVer X.Y.Z", pkg.version, pkg.id)));
    }
    match pkg.source_kind.as_str() {
        "registry" | "path" => {}
        "git" => {
            let Some(cid) = &pkg.commit_id else {
                return Err(e804("source-kind = \"git\" ต้องระบุ commit-id (40-char SHA)"));
            };
            if !is_valid_hex(cid, 40) {
                return Err(e804(&format!(
                    "commit-id \"{}\" ไม่ใช่ Full 40-char lowercase hex SHA (ห้ามใช้ branch/tag)",
                    cid
                )));
            }
        }
        other => {
            return Err(e800(&format!("source-kind \"{}\" ไม่รองรับ", other)));
        }
    }
    if pkg.build_policy != "none" {
        return Err(e809(&format!(
            "แพ็กเกจ \"{}\" กำหนด build-policy = \"{}\"",
            pkg.id, pkg.build_policy
        )));
    }
    if !is_valid_hex(&pkg.archive_sha256, 64) || !is_valid_hex(&pkg.tree_sha256, 64) {
        return Err(e800(&format!(
            "archive-sha256 หรือ tree-sha256 ของ \"{}\" ไม่ใช่ SHA-256 64 ตัวอักษร",
            pkg.id
        )));
    }
    if pkg.signature.format != "minisign-ed-v1" {
        return Err(e800(&format!(
            "signature.format ของ \"{}\" ต้องเป็น \"minisign-ed-v1\"",
            pkg.id
        )));
    }
    Ok(())
}

/// Parse `X.Y.Z` SemVer tuple for deterministic `mvs-1` Minimal Version Selection.
pub fn parse_semver(ver: &str) -> Option<(u64, u64, u64)> {
    let core = ver.split('-').next()?;
    let mut parts = core.split('.');
    let major = parts.next()?.parse::<u64>().ok()?;
    let minor = parts.next()?.parse::<u64>().ok()?;
    let patch = parts.next()?.parse::<u64>().ok()?;
    if parts.next().is_some() {
        return None;
    }
    Some((major, minor, patch))
}

/// Deterministic `mvs-1` Minimal Version Selection:
/// given package -> list of minimum required versions, returns the exact minimal satisfying version
/// (maximum of lower bounds) for each package without backtracking.
pub fn resolve_mvs(
    requirements: &[(String, String)],
    available: &BTreeMap<String, Vec<String>>,
) -> Result<BTreeMap<String, String>, Diagnostic> {
    let mut min_req: BTreeMap<String, (u64, u64, u64)> = BTreeMap::new();
    for (pkg_id, ver_str) in requirements {
        let Some(parsed) = parse_semver(ver_str) else {
            return Err(e800(&format!("รุ่นที่ร้องขอ \"{}\" ไม่ถูกต้อง", ver_str)));
        };
        let entry = min_req.entry(pkg_id.clone()).or_insert(parsed);
        if parsed > *entry {
            *entry = parsed;
        }
    }

    let mut selected = BTreeMap::new();
    for (pkg_id, lower) in min_req {
        let Some(versions) = available.get(&pkg_id) else {
            return Err(e800(&format!("ไม่พบแพ็กเกจ \"{}\" ในคลัง", pkg_id)));
        };
        let mut candidates: Vec<((u64, u64, u64), &String)> = versions
            .iter()
            .filter_map(|v| parse_semver(v).map(|t| (t, v)))
            .filter(|(t, _)| t.0 == lower.0 && *t >= lower)
            .collect();
        candidates.sort_by_key(|(t, _)| *t);
        let Some((_, chosen)) = candidates.first() else {
            return Err(e800(&format!(
                "ไม่พบรุ่นที่เข้ากันได้ (>= {}.{}.{} บน major {}) สำหรับ \"{}\"",
                lower.0, lower.1, lower.2, lower.0, pkg_id
            )));
        };
        selected.insert(pkg_id, (*chosen).clone());
    }
    Ok(selected)
}

fn toml_quote(s: &str) -> String {
    serde_json::to_string(s).unwrap_or_else(|_| String::from("\"\""))
}

fn toml_str_array(items: &[String]) -> String {
    let mut sorted = items.to_vec();
    sorted.sort();
    let inner: Vec<String> = sorted.iter().map(|s| toml_quote(s)).collect();
    format!("[{}]", inner.join(", "))
}

/// Deterministic TOML 1.0 serializer for `thaicode.lock` v1.0 (UTF-8 No-BOM, LF only, sorted keys).
pub fn serialize_pkg_lockfile(lock: &PkgLockfileV1) -> String {
    let mut out = String::new();
    out.push_str(&format!("lock-version = {}\n", toml_quote(&lock.lock_version)));
    out.push_str(&format!("package-policy = {}\n", toml_quote(&lock.package_policy)));
    out.push_str(&format!("resolver = {}\n", toml_quote(&lock.resolver)));
    out.push_str(&format!("unicode-version = {}\n", toml_quote(&lock.unicode_version)));
    out.push('\n');
    out.push_str("[registry]\n");
    out.push_str(&format!("expires-at = {}\n", toml_quote(&lock.registry.expires_at)));
    out.push_str(&format!("id = {}\n", toml_quote(&lock.registry.id)));
    out.push_str(&format!("meta-version = {}\n", lock.registry.meta_version));
    out.push_str(&format!("root-key-ids = {}\n", toml_str_array(&lock.registry.root_key_ids)));
    out.push_str(&format!("snapshot-sha256 = {}\n", toml_quote(&lock.registry.snapshot_sha256)));
    out.push_str(&format!("url = {}\n", toml_quote(&lock.registry.url)));

    let mut pkgs = lock.packages.clone();
    pkgs.sort_by(|a, b| a.id.cmp(&b.id).then_with(|| a.version.cmp(&b.version)));
    for p in pkgs {
        out.push('\n');
        out.push_str("[[package]]\n");
        out.push_str(&format!("archive-sha256 = {}\n", toml_quote(&p.archive_sha256)));
        out.push_str(&format!("build-policy = {}\n", toml_quote(&p.build_policy)));
        if let Some(cid) = &p.commit_id {
            out.push_str(&format!("commit-id = {}\n", toml_quote(cid)));
        }
        out.push_str(&format!("depexts = {}\n", toml_str_array(&p.depexts)));
        out.push_str(&format!("fingerprint = {}\n", toml_quote(&p.fingerprint)));
        out.push_str(&format!("id = {}\n", toml_quote(&p.id)));
        out.push_str(&format!("size = {}\n", p.size));
        out.push_str(&format!("source-kind = {}\n", toml_quote(&p.source_kind)));
        out.push_str(&format!("tree-sha256 = {}\n", toml_quote(&p.tree_sha256)));
        out.push_str(&format!("version = {}\n", toml_quote(&p.version)));
        out.push_str("[package.signature]\n");
        out.push_str(&format!("format = {}\n", toml_quote(&p.signature.format)));
        out.push_str(&format!("key-id = {}\n", toml_quote(&p.signature.key_id)));
        out.push_str(&format!("minisig-b64 = {}\n", toml_quote(&p.signature.minisig_b64)));
        out.push_str(&format!("trusted-comment = {}\n", toml_quote(&p.signature.trusted_comment)));
    }
    out
}

fn parse_toml_value_str(raw: &str) -> Result<String, Diagnostic> {
    serde_json::from_str::<String>(raw.trim())
        .map_err(|e| e800(&format!("ค่าสตริงใน thaicode.lock ไม่ถูกต้อง: {}", e)))
}

fn parse_toml_value_str_array(raw: &str) -> Result<Vec<String>, Diagnostic> {
    serde_json::from_str::<Vec<String>>(raw.trim())
        .map_err(|e| e800(&format!("ค่าอาเรย์ใน thaicode.lock ไม่ถูกต้อง: {}", e)))
}

/// Strict parser for `thaicode.lock` v1.0 (rejects UTF-8 BOM, CRLF, unknown lock-version, duplicate keys).
pub fn parse_pkg_lockfile(raw_bytes: &[u8]) -> Result<PkgLockfileV1, Diagnostic> {
    if raw_bytes.starts_with(&[0xEF, 0xBB, 0xBF]) {
        return Err(e800("ไฟล์ thaicode.lock ห้ามมี UTF-8 BOM"));
    }
    if raw_bytes.contains(&b'\r') {
        return Err(e800("ไฟล์ thaicode.lock ต้องใช้ตัวจบบรรทัด LF เท่านั้น (ห้าม CRLF/CR)"));
    }
    let text = std::str::from_utf8(raw_bytes)
        .map_err(|_| e800("ไฟล์ thaicode.lock ไม่ใช่ UTF-8 ที่ถูกต้อง"))?;

    #[derive(Clone, Copy, PartialEq, Eq)]
    enum Section {
        Root,
        Registry,
        Package,
        PackageSig,
    }

    let mut sec = Section::Root;
    let mut root_map: BTreeMap<String, String> = BTreeMap::new();
    let mut reg_map: BTreeMap<String, String> = BTreeMap::new();
    let mut pkg_maps: Vec<(BTreeMap<String, String>, BTreeMap<String, String>)> = Vec::new();

    for (lineno, line_raw) in text.lines().enumerate() {
        let line = line_raw.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        if line == "[registry]" {
            sec = Section::Registry;
            continue;
        }
        if line == "[[package]]" {
            pkg_maps.push((BTreeMap::new(), BTreeMap::new()));
            sec = Section::Package;
            continue;
        }
        if line == "[package.signature]" {
            if pkg_maps.is_empty() {
                return Err(e800("พบ [package.signature] โดยไม่มี [[package]] นำหน้า"));
            }
            sec = Section::PackageSig;
            continue;
        }
        if line.starts_with('[') {
            return Err(e800(&format!("ไม่รู้จักหัวข้อ \"{}\" ที่บรรทัด {}", line, lineno.saturating_add(1))));
        }
        let Some((k_raw, v_raw)) = line.split_once('=') else {
            return Err(e800(&format!("ไวยากรณ์ไม่ถูกต้องที่บรรทัด {}", lineno.saturating_add(1))));
        };
        let key = k_raw.trim().to_string();
        let val = v_raw.trim().to_string();
        let target_map = match sec {
            Section::Root => &mut root_map,
            Section::Registry => &mut reg_map,
            Section::Package => &mut pkg_maps.last_mut().ok_or_else(|| e800("โครงสร้าง [[package]] ไม่สมบูรณ์"))?.0,
            Section::PackageSig => &mut pkg_maps.last_mut().ok_or_else(|| e800("โครงสร้าง [package.signature] ไม่สมบูรณ์"))?.1,
        };
        if target_map.insert(key.clone(), val).is_some() {
            return Err(e800(&format!("พบคีย์ซ้ำ \"{}\" ใน thaicode.lock", key)));
        }
    }

    let req_str = |map: &BTreeMap<String, String>, k: &str| -> Result<String, Diagnostic> {
        let raw = map
            .get(k)
            .ok_or_else(|| e800(&format!("ขาดฟิลด์บังคับ \"{}\"", k)))?;
        parse_toml_value_str(raw)
    };
    let req_u64 = |map: &BTreeMap<String, String>, k: &str| -> Result<u64, Diagnostic> {
        let raw = map
            .get(k)
            .ok_or_else(|| e800(&format!("ขาดฟิลด์บังคับ \"{}\"", k)))?;
        raw.trim()
            .parse::<u64>()
            .map_err(|_| e800(&format!("ฟิลด์ \"{}\" ต้องเป็นจำนวนเต็มไม่ติดลบ", k)))
    };

    let lock_version = req_str(&root_map, "lock-version")?;
    if lock_version != LOCK_VERSION_V1 {
        return Err(e800(&format!(
            "ไม่รองรับ lock-version = \"{}\" (คาดหวัง \"{}\")",
            lock_version, LOCK_VERSION_V1
        )));
    }
    let resolver = req_str(&root_map, "resolver")?;
    if resolver != "mvs-1" && resolver != "pubgrub-1" {
        return Err(e800(&format!("ไม่รองรับ resolver = \"{}\"", resolver)));
    }
    let unicode_version = req_str(&root_map, "unicode-version")?;
    let package_policy = req_str(&root_map, "package-policy")?;
    if package_policy != "nfc-uts39-single-script" && package_policy != "ascii-strict" {
        return Err(e800(&format!("ไม่รู้จัก package-policy = \"{}\"", package_policy)));
    }

    let registry = RegistrySection {
        id: req_str(&reg_map, "id")?,
        url: req_str(&reg_map, "url")?,
        meta_version: req_u64(&reg_map, "meta-version")?,
        snapshot_sha256: req_str(&reg_map, "snapshot-sha256")?,
        expires_at: req_str(&reg_map, "expires-at")?,
        root_key_ids: parse_toml_value_str_array(
            reg_map
                .get("root-key-ids")
                .ok_or_else(|| e800("ขาดฟิลด์บังคับ \"root-key-ids\" ใน [registry]"))?,
        )?,
    };

    if !is_valid_hex(&registry.snapshot_sha256, 64) {
        return Err(e800("snapshot-sha256 ใน [registry] ต้องเป็น SHA-256 64 ตัวอักษร"));
    }

    let mut packages = Vec::with_capacity(pkg_maps.len());
    let mut seen_ids = BTreeSet::new();
    for (pmap, smap) in pkg_maps {
        let id = req_str(&pmap, "id")?;
        if !seen_ids.insert(id.clone()) {
            return Err(e800(&format!("พบแพ็กเกจซ้ำ \"{}\" ใน thaicode.lock", id)));
        }
        let commit_id = match pmap.get("commit-id") {
            Some(v) => Some(parse_toml_value_str(v)?),
            None => None,
        };
        let depexts = match pmap.get("depexts") {
            Some(v) => parse_toml_value_str_array(v)?,
            None => Vec::new(),
        };
        let pkg = LockedPackage {
            id,
            fingerprint: req_str(&pmap, "fingerprint")?,
            version: req_str(&pmap, "version")?,
            source_kind: req_str(&pmap, "source-kind")?,
            commit_id,
            size: req_u64(&pmap, "size")?,
            archive_sha256: req_str(&pmap, "archive-sha256")?,
            tree_sha256: req_str(&pmap, "tree-sha256")?,
            build_policy: req_str(&pmap, "build-policy")?,
            depexts,
            signature: PackageSignature {
                format: req_str(&smap, "format")?,
                key_id: req_str(&smap, "key-id")?,
                trusted_comment: req_str(&smap, "trusted-comment")?,
                minisig_b64: req_str(&smap, "minisig-b64")?,
            },
        };
        validate_locked_package_fields(&pkg, &package_policy)?;
        packages.push(pkg);
    }

    let id_refs: Vec<&str> = packages.iter().map(|p| p.id.as_str()).collect();
    check_confusable_collisions(&id_refs)?;

    Ok(PkgLockfileV1 {
        lock_version,
        resolver,
        unicode_version,
        package_policy,
        registry,
        packages,
    })
}
