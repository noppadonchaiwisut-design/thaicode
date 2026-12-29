//! Minisign 2.0 Prehashed (`ED`) Ed25519 Verification (`ring::signature::ED25519`) + RFC 7693 BLAKE2b-512.
//!
//! Enforces `DR-V21-02` & `DR-SEC-E4-05`:
//! - Uses audited `ring::signature::ED25519` for Ed25519 verification (`#![forbid(unsafe_code)]`)
//! - Strictly REQUIRES prehashed mode (`alg == b"ED"`); rejects legacy non-prehash (`b"Ed"`) with `E806`
//! - Verifies key_id match against out-of-band root public key
//! - Verifies BOTH primary signature (`BLAKE2b-512(archive)`) AND global signature (`raw_sig || trusted_comment`)
//! - Verifies `trusted_comment` cryptographic binding to package `id`, `version`, `fingerprint`,
//!   `archive-sha256`, and `tree-sha256`.

use ring::signature::{UnparsedPublicKey, ED25519};
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;

const BLAKE2B_IV: [u64; 8] = [
    0x6a09e667f3bcc908,
    0xbb67ae8584caa73b,
    0x3c6ef372fe94f82b,
    0xa54ff53a5f1d36f1,
    0x510e527fade682d1,
    0x9b05688c2b3e6c1f,
    0x1f83d9abfb41bd6b,
    0x5be0cd19137e2179,
];

const BLAKE2B_SIGMA: [[usize; 16]; 12] = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
    [14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3],
    [11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4],
    [7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8],
    [9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13],
    [2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9],
    [12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11],
    [13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10],
    [6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5],
    [10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0],
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
    [14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3],
];

/// Standard RFC 7693 unkeyed BLAKE2b-512 hash (operates strictly on public artifact bytes).
pub fn blake2b_512(input: &[u8]) -> [u8; 64] {
    let mut h = BLAKE2B_IV;
    // Parameter block: digest_len = 64, key_len = 0, fanout = 1, depth = 1 -> 0x01010040
    h[0] ^= 0x0101_0040;

    let mut total: u128 = 0;
    let mut offset: usize = 0;

    if input.is_empty() {
        let block = [0u8; 128];
        blake2b_compress(&mut h, &block, 0, true);
    } else {
        while offset < input.len() {
            let remaining = input.len().saturating_sub(offset);
            let is_last = remaining <= 128;
            let take = remaining.min(128);
            let mut block = [0u8; 128];
            block[..take].copy_from_slice(&input[offset..offset.saturating_add(take)]);
            total = total.wrapping_add(take as u128);
            blake2b_compress(&mut h, &block, total, is_last);
            offset = offset.saturating_add(take);
        }
    }

    let mut out = [0u8; 64];
    for (idx, word) in h.iter().enumerate() {
        let start = idx.saturating_mul(8);
        out[start..start.saturating_add(8)].copy_from_slice(&word.to_le_bytes());
    }
    out
}

#[inline]
fn blake2b_g(v: &mut [u64; 16], a: usize, b: usize, c: usize, d: usize, x: u64, y: u64) {
    v[a] = v[a].wrapping_add(v[b]).wrapping_add(x);
    v[d] = (v[d] ^ v[a]).rotate_right(32);
    v[c] = v[c].wrapping_add(v[d]);
    v[b] = (v[b] ^ v[c]).rotate_right(24);
    v[a] = v[a].wrapping_add(v[b]).wrapping_add(y);
    v[d] = (v[d] ^ v[a]).rotate_right(16);
    v[c] = v[c].wrapping_add(v[d]);
    v[b] = (v[b] ^ v[c]).rotate_right(63);
}

fn blake2b_compress(h: &mut [u64; 8], block: &[u8; 128], t: u128, last: bool) {
    let mut m = [0u64; 16];
    for i in 0usize..16 {
        let base = i.saturating_mul(8);
        m[i] = u64::from_le_bytes([
            block[base],
            block[base.saturating_add(1)],
            block[base.saturating_add(2)],
            block[base.saturating_add(3)],
            block[base.saturating_add(4)],
            block[base.saturating_add(5)],
            block[base.saturating_add(6)],
            block[base.saturating_add(7)],
        ]);
    }

    let mut v = [0u64; 16];
    v[..8].copy_from_slice(h);
    v[8..16].copy_from_slice(&BLAKE2B_IV);
    v[12] ^= t as u64;
    v[13] ^= (t >> 64) as u64;
    if last {
        v[14] = !v[14];
    }

    for s in &BLAKE2B_SIGMA {
        blake2b_g(&mut v, 0, 4, 8, 12, m[s[0]], m[s[1]]);
        blake2b_g(&mut v, 1, 5, 9, 13, m[s[2]], m[s[3]]);
        blake2b_g(&mut v, 2, 6, 10, 14, m[s[4]], m[s[5]]);
        blake2b_g(&mut v, 3, 7, 11, 15, m[s[6]], m[s[7]]);
        blake2b_g(&mut v, 0, 5, 10, 15, m[s[8]], m[s[9]]);
        blake2b_g(&mut v, 1, 6, 11, 12, m[s[10]], m[s[11]]);
        blake2b_g(&mut v, 2, 7, 8, 13, m[s[12]], m[s[13]]);
        blake2b_g(&mut v, 3, 4, 9, 14, m[s[14]], m[s[15]]);
    }

    for i in 0..8 {
        h[i] ^= v[i] ^ v[i.saturating_add(8)];
    }
}

/// Strict RFC 4648 Standard Base64 decoder (zero external deps, rejects garbage/bad padding).
pub fn base64_decode_strict(input: &str) -> Result<Vec<u8>, String> {
    let bytes = input.trim().as_bytes();
    if bytes.len() % 4 != 0 {
        return Err(String::from("ความยาว Base64 ไม่เป็นพหุคูณของ 4"));
    }
    let val_of = |b: u8| -> Option<u8> {
        match b {
            b'A'..=b'Z' => Some(b.saturating_sub(b'A')),
            b'a'..=b'z' => Some(b.saturating_sub(b'a').saturating_add(26)),
            b'0'..=b'9' => Some(b.saturating_sub(b'0').saturating_add(52)),
            b'+' => Some(62),
            b'/' => Some(63),
            _ => None,
        }
    };
    let mut out = Vec::with_capacity((bytes.len() / 4).saturating_mul(3));
    let mut i = 0usize;
    while i < bytes.len() {
        let b0 = bytes[i];
        let b1 = bytes[i.saturating_add(1)];
        let b2 = bytes[i.saturating_add(2)];
        let b3 = bytes[i.saturating_add(3)];
        let v0 = val_of(b0).ok_or_else(|| String::from("พบอักขระ Base64 ไม่ถูกต้อง"))?;
        let v1 = val_of(b1).ok_or_else(|| String::from("พบอักขระ Base64 ไม่ถูกต้อง"))?;
        out.push((v0 << 2) | (v1 >> 4));
        if b2 == b'=' {
            if b3 != b'=' || i.saturating_add(4) != bytes.len() {
                return Err(String::from("padding Base64 ไม่ถูกต้อง"));
            }
            if (v1 & 0x0F) != 0 {
                return Err(String::from("non-canonical Base64 trailing bits"));
            }
        } else {
            let v2 = val_of(b2).ok_or_else(|| String::from("พบอักขระ Base64 ไม่ถูกต้อง"))?;
            out.push((v1 << 4) | (v2 >> 2));
            if b3 == b'=' {
                if i.saturating_add(4) != bytes.len() {
                    return Err(String::from("padding Base64 ไม่ถูกต้อง"));
                }
                if (v2 & 0x03) != 0 {
                    return Err(String::from("non-canonical Base64 trailing bits"));
                }
            } else {
                let v3 = val_of(b3).ok_or_else(|| String::from("พบอักขระ Base64 ไม่ถูกต้อง"))?;
                out.push((v2 << 6) | v3);
            }
        }
        i = i.saturating_add(4);
    }
    Ok(out)
}

/// Standard RFC 4648 Base64 encoder (used for serialization and tests).
pub fn base64_encode(input: &[u8]) -> String {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(input.len().saturating_add(2) / 3 * 4);
    let mut i = 0usize;
    while i < input.len() {
        let b0 = input[i];
        let has1 = i.saturating_add(1) < input.len();
        let has2 = i.saturating_add(2) < input.len();
        let b1 = if has1 { input[i.saturating_add(1)] } else { 0 };
        let b2 = if has2 { input[i.saturating_add(2)] } else { 0 };
        let n = ((b0 as u32) << 16) | ((b1 as u32) << 8) | (b2 as u32);
        out.push(TABLE[((n >> 18) & 0x3F) as usize] as char);
        out.push(TABLE[((n >> 12) & 0x3F) as usize] as char);
        if has1 {
            out.push(TABLE[((n >> 6) & 0x3F) as usize] as char);
        } else {
            out.push('=');
        }
        if has2 {
            out.push(TABLE[(n & 0x3F) as usize] as char);
        } else {
            out.push('=');
        }
        i = i.saturating_add(3);
    }
    out
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MinisignPublicKey {
    pub key_id: [u8; 8],
    pub ed25519_pk: [u8; 32],
}

impl MinisignPublicKey {
    pub fn key_id_hex(&self) -> String {
        self.key_id.iter().map(|b| format!("{:02X}", b)).collect()
    }

    /// Parse a Minisign public key from either 2-line `.pub` text or raw base64 `RW...` line.
    pub fn parse(raw_text: &str) -> Result<Self, Diagnostic> {
        let b64_line = raw_text
            .lines()
            .map(str::trim)
            .find(|l| !l.is_empty() && !l.starts_with("untrusted comment:"))
            .ok_or_else(|| e806("ไม่พบบรรทัดกุญแจสาธารณะ Minisign"))?;
        let decoded = base64_decode_strict(b64_line)
            .map_err(|e| e806(&format!("ถอดรหัส Base64 กุญแจสาธารณะไม่สำเร็จ: {}", e)))?;
        if decoded.len() != 42 {
            return Err(e806(&format!(
                "ขนาดกุญแจสาธารณะ Minisign ไม่ถูกต้อง ({} ไบต์, คาดหวัง 42 ไบต์)",
                decoded.len()
            )));
        }
        if &decoded[0..2] != b"Ed" {
            return Err(e806("อัลกอริทึมกุญแจสาธารณะ Minisign ต้องเป็น Ed (Ed25519)"));
        }
        let mut key_id = [0u8; 8];
        let mut ed25519_pk = [0u8; 32];
        key_id.copy_from_slice(&decoded[2..10]);
        ed25519_pk.copy_from_slice(&decoded[10..42]);
        Ok(Self { key_id, ed25519_pk })
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MinisignSignature {
    pub alg: [u8; 2],
    pub key_id: [u8; 8],
    pub sig: [u8; 64],
    pub trusted_comment: String,
    pub global_sig: [u8; 64],
}

impl MinisignSignature {
    /// Parse standard 4-line `.minisig` text (accepts raw text or base64-encoded `.minisig` blob).
    pub fn parse(raw: &str) -> Result<Self, Diagnostic> {
        let text = if raw.contains("trusted comment:") {
            raw.to_string()
        } else {
            let bytes = base64_decode_strict(raw)
                .map_err(|e| e806(&format!("ถอดรหัส minisig-b64 ไม่สำเร็จ: {}", e)))?;
            String::from_utf8(bytes)
                .map_err(|_| e806("ข้อมูล minisig ไม่ใช่ UTF-8 ที่ถูกต้อง"))?
        };

        let lines: Vec<&str> = text
            .lines()
            .map(|l| l.trim_end_matches('\r'))
            .filter(|l| !l.is_empty())
            .collect();
        if lines.len() != 4 {
            return Err(e806(&format!(
                "โครงสร้างไฟล์ .minisig ต้องมี 4 บรรทัด (พบ {} บรรทัด)",
                lines.len()
            )));
        }
        if !lines[0].starts_with("untrusted comment:") {
            return Err(e806("บรรทัดแรกของ .minisig ต้องขึ้นต้นด้วย untrusted comment:"));
        }
        let sig_blob = base64_decode_strict(lines[1])
            .map_err(|e| e806(&format!("ถอดรหัสลายเซ็นหลัก Minisign ไม่สำเร็จ: {}", e)))?;
        if sig_blob.len() != 74 {
            return Err(e806(&format!(
                "ขนาดลายเซ็นหลัก Minisign ไม่ถูกต้อง ({} ไบต์, คาดหวัง 74 ไบต์)",
                sig_blob.len()
            )));
        }
        let Some(trusted_comment) = lines[2].strip_prefix("trusted comment: ") else {
            return Err(e806("บรรทัดที่ 3 ของ .minisig ต้องขึ้นต้นด้วย 'trusted comment: '"));
        };
        let gsig_blob = base64_decode_strict(lines[3])
            .map_err(|e| e806(&format!("ถอดรหัส global signature ของ Minisign ไม่สำเร็จ: {}", e)))?;
        if gsig_blob.len() != 64 {
            return Err(e806("ขนาด global signature ของ Minisign ไม่ถูกต้อง (คาดหวัง 64 ไบต์)"));
        }

        let mut alg = [0u8; 2];
        let mut key_id = [0u8; 8];
        let mut sig = [0u8; 64];
        let mut global_sig = [0u8; 64];
        alg.copy_from_slice(&sig_blob[0..2]);
        key_id.copy_from_slice(&sig_blob[2..10]);
        sig.copy_from_slice(&sig_blob[10..74]);
        global_sig.copy_from_slice(&gsig_blob[0..64]);

        Ok(Self {
            alg,
            key_id,
            sig,
            trusted_comment: trusted_comment.to_string(),
            global_sig,
        })
    }
}

/// Verify a Minisign 2.0 prehashed (`ED`) signature using `ring::signature::ED25519`.
///
/// Rejects non-prehash (`Ed`) signatures (`DR-SEC-E4-05`), mismatched key IDs,
/// tampered archive bytes, or tampered `trusted_comment`.
pub fn verify_minisign_prehashed(
    pubkey: &MinisignPublicKey,
    sig: &MinisignSignature,
    message_bytes: &[u8],
    required_trusted_tokens: &[&str],
) -> Result<(), Diagnostic> {
    // Mandatory prehashed mode (`ED` = 0x45 0x44); refuse non-prehash (`Ed`)
    if &sig.alg != b"ED" {
        return Err(e806(
            "ปฏิเสธลายเซ็น Minisign แบบไม่ pre-hash (บังคับโหมด ED / -H เท่านั้นตาม DR-SEC-E4-05)",
        ));
    }
    if sig.key_id != pubkey.key_id {
        return Err(e806("key_id ของลายเซ็นไม่ตรงกับ Root Public Key แบบ out-of-band"));
    }

    let verifier = UnparsedPublicKey::new(&ED25519, &pubkey.ed25519_pk);

    // 1. Primary prehashed signature: Ed25519_verify(pk, BLAKE2b-512(message), sig)
    let digest = blake2b_512(message_bytes);
    verifier
        .verify(&digest, &sig.sig)
        .map_err(|_| e806("ลายเซ็นหลัก Minisign ED ไม่ผ่านการตรวจสอบทางคริปโตกราฟี"))?;

    // 2. Global signature binding trusted comment: Ed25519_verify(pk, sig || trusted_comment, global_sig)
    let mut global_msg = Vec::with_capacity(64usize.saturating_add(sig.trusted_comment.len()));
    global_msg.extend_from_slice(&sig.sig);
    global_msg.extend_from_slice(sig.trusted_comment.as_bytes());
    verifier
        .verify(&global_msg, &sig.global_sig)
        .map_err(|_| e806("Global signature ผูก trusted comment ของ Minisign ไม่ผ่านการตรวจสอบ"))?;

    // 3. Exact whitespace/tab-delimited trusted comment token binding (prevents prefix confusion)
    let comment_tokens: Vec<&str> = sig.trusted_comment.split_whitespace().collect();
    for token in required_trusted_tokens {
        if !comment_tokens.iter().any(|&field| field == *token) {
            return Err(e806(&format!(
                "trusted comment ขาดข้อมูลผูกมัดที่บังคับแบบตรงตัว: \"{}\"",
                token
            )));
        }
    }
    Ok(())
}

fn e806(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E806",
        "pkg_lock",
        format!(
            "ลายเซ็น Minisign ED (prehashed) หรือ archive-sha256 หรือ trusted-comment ไม่ผ่าน ({})",
            reason
        ),
        "ปฏิเสธอาร์ไคฟ์ทันทีและตรวจลายเซ็นด้วย Root Public Key แบบ out-of-band",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "minisign_verify_failed", false)
}
