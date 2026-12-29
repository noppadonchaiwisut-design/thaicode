//! TUF-lite Signed Static Registry Metadata Verification (`M2`, `DR-V21-02` & `DR-SEC-E4-05`).
//!
//! Enforces Step 3 (Anti-Rollback, Anti-Freeze, Anti-Mix-and-Match) & Step 5 (Single Signed Authority):
//! - Pins `now_unix_sec` once at operation start
//! - Verifies `/meta/root.json` and `/meta/snapshot.json` signed by out-of-band root Minisign public keys
//! - Rejects `meta-version` rollback (`new < prev`), expired metadata (`now >= expires_at_unix`),
//!   mismatched `snapshot-sha256`, and `revoked` package entries (`E803` / `E806`).

use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;

use crate::pkg::archive_safe::sha256_hex;
use crate::pkg::minisign_verify::{
    verify_minisign_prehashed, MinisignPublicKey, MinisignSignature,
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TufRootMeta {
    pub schema: String, // "thaicode-tuf-root-1.0"
    pub meta_version: u64,
    pub expires_at_unix: u64,
    pub expires_at_iso: String,
    pub root_keys_minisign: Vec<String>,
    pub snapshot_key_minisign: String,
    pub package_signing_keys_minisign: Vec<String>,
    #[serde(default)]
    pub revoked_packages: Vec<String>, // e.g. "@ns/pkg@1.0.0" or "@ns/pkg"
    #[serde(default)]
    pub cooldown_hours: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TufSnapshotTarget {
    pub version: String,
    pub fingerprint: String,
    pub size: u64,
    pub archive_sha256: String,
    pub tree_sha256: String,
    pub archive_rel_path: String,
    pub minisig_b64: String,
    pub key_id: String,
    pub trusted_comment: String,
    #[serde(default = "default_build_policy")]
    pub build_policy: String,
    #[serde(default)]
    pub published_at_unix: u64,
}

fn default_build_policy() -> String {
    String::from("none")
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TufSnapshotMeta {
    pub schema: String, // "thaicode-tuf-snapshot-1.0"
    pub registry_id: String,
    pub meta_version: u64,
    pub expires_at_unix: u64,
    pub expires_at_iso: String,
    pub targets: BTreeMap<String, TufSnapshotTarget>,
}

fn e803(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E803",
        "pkg_lock",
        format!(
            "เมทาดาต้า TUF-lite ไม่ผ่านเกณฑ์ป้องกัน Rollback/Freeze/Mix-and-Match ({})",
            reason
        ),
        "ตรวจสอบ meta-version, expires-at และ snapshot-sha256 จากแหล่งที่ลงนามถูกต้อง",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "tuf_lite_state_failed", false)
}

#[derive(Debug, Clone)]
pub struct VerifiedTufState {
    pub root: TufRootMeta,
    pub snapshot: TufSnapshotMeta,
    pub snapshot_sha256: String,
    pub pkg_signing_keys: Vec<MinisignPublicKey>,
}

/// Verify TUF-lite `root.json` + `snapshot.json` against pinned out-of-band root public keys.
pub fn verify_tuf_lite_state(
    pinned_root_keys: &[MinisignPublicKey],
    root_json_bytes: &[u8],
    root_minisig_text: &str,
    snapshot_json_bytes: &[u8],
    snapshot_minisig_text: &str,
    prev_meta_version: Option<u64>,
    expected_snapshot_sha256: Option<&str>,
    now_unix_sec: u64,
) -> Result<VerifiedTufState, Diagnostic> {
    if pinned_root_keys.is_empty() {
        return Err(e803("ไม่มี Out-of-Band Root Public Key สำหรับตรวจ TUF-lite"));
    }

    // 1. Verify root.json signature with pinned out-of-band root key
    let root_sig = MinisignSignature::parse(root_minisig_text)?;
    let matching_root_pk = pinned_root_keys
        .iter()
        .find(|pk| pk.key_id == root_sig.key_id)
        .ok_or_else(|| e803("ลายเซ็น root.json ไม่ตรงกับ Root Public Key ที่ฝังไว้"))?;
    verify_minisign_prehashed(matching_root_pk, &root_sig, root_json_bytes, &["tuf-root"])?;

    let root: TufRootMeta = serde_json::from_slice(root_json_bytes)
        .map_err(|e| e803(&format!("อ่าน root.json ไม่สำเร็จ: {}", e)))?;
    if root.schema != "thaicode-tuf-root-1.0" {
        return Err(e803("สคีมา root.json ไม่ตรง thaicode-tuf-root-1.0"));
    }
    if now_unix_sec >= root.expires_at_unix {
        return Err(e803("root.json หมดอายุแล้ว (Freeze Attack Guard)"));
    }

    // 2. Verify snapshot.json signature using snapshot_key authorized by verified root
    let snap_pk = MinisignPublicKey::parse(&root.snapshot_key_minisign)?;
    let snap_sig = MinisignSignature::parse(snapshot_minisig_text)?;
    verify_minisign_prehashed(&snap_pk, &snap_sig, snapshot_json_bytes, &["tuf-snapshot"])?;

    let snapshot_sha256 = sha256_hex(snapshot_json_bytes);
    if let Some(exp_snap) = expected_snapshot_sha256 {
        if snapshot_sha256 != exp_snap {
            return Err(e803(&format!(
                "snapshot-sha256 ไม่ตรงกับไฟล์ล็อก (Mix-and-Match Guard: คาดหวัง {}, ได้ {})",
                exp_snap, snapshot_sha256
            )));
        }
    }

    let snapshot: TufSnapshotMeta = serde_json::from_slice(snapshot_json_bytes)
        .map_err(|e| e803(&format!("อ่าน snapshot.json ไม่สำเร็จ: {}", e)))?;
    if snapshot.schema != "thaicode-tuf-snapshot-1.0" {
        return Err(e803("สคีมา snapshot.json ไม่ตรง thaicode-tuf-snapshot-1.0"));
    }
    if now_unix_sec >= snapshot.expires_at_unix {
        return Err(e803("snapshot.json หมดอายุแล้ว (Freeze Attack Guard)"));
    }

    // 3. Monotonic meta-version check (no-downgrade / anti-rollback)
    if let Some(prev) = prev_meta_version {
        if snapshot.meta_version < prev {
            return Err(e803(&format!(
                "ตรวจพบการถอยรุ่นเมทาดาต้า (Rollback Guard: meta-version {} < เดิม {})",
                snapshot.meta_version, prev
            )));
        }
    }

    let mut pkg_signing_keys = Vec::with_capacity(root.package_signing_keys_minisign.len());
    for raw_pk in &root.package_signing_keys_minisign {
        pkg_signing_keys.push(MinisignPublicKey::parse(raw_pk)?);
    }
    if pkg_signing_keys.is_empty() {
        return Err(e803("root.json ไม่มี package_signing_keys_minisign"));
    }

    Ok(VerifiedTufState {
        root,
        snapshot,
        snapshot_sha256,
        pkg_signing_keys,
    })
}

pub fn is_package_revoked(root: &TufRootMeta, pkg_id: &str, version: &str) -> bool {
    let full = format!("{}@{}", pkg_id, version);
    root.revoked_packages
        .iter()
        .any(|r| r == pkg_id || r == &full)
}
