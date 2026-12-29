//! Hardened Fail-Closed `.tar.gz` / `.tar` Extractor & Canonical `tree-sha256` + Atomic CAS (`M2`).
//!
//! Enforces Steps 8 & 9 of `DR-V21-02` under `#![forbid(unsafe_code)]`:
//! - Strict RFC 1952 GZIP + RFC 1951 DEFLATE decompressor with hard uncompressed bomb cap + CRC-32 check
//! - Strict POSIX `ustar` tar reader rejecting ALL Symlinks (`2`), Hardlinks (`1`), Devices (`3`/`4`),
//!   FIFOs (`6`), PAX/GNU link tricks, `..`, absolute paths, `\n`, NTFS reserved names, BiDi/Cf, non-NFC,
//!   and case-insensitive collisions (`E807`)
//! - Canonical `tree-sha256`: `<64-hex-sha256> <exec-bit-0-or-1> <rel-posix-path>\n` sorted lexicographically
//! - Atomic staging-to-CAS installation (`E808`) without ever mutating live CAS on error.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::io::Write;
use std::path::{Component, Path, PathBuf};
use sha2::{Digest, Sha256};
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;
use tc_unicode::normalize_nfc;
use tc_unicode::security::{check_forbidden_cf, check_ntfs_segment};

pub const DEFAULT_MAX_ARCHIVE_FILES: usize = 1_024;
pub const DEFAULT_MAX_UNCOMPRESSED_BYTES: usize = 32 * 1024 * 1024; // 32 MiB

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ExtractedFile {
    pub rel_path: String,
    pub executable: bool,
    pub bytes: Vec<u8>,
    pub sha256_hex: String,
}

#[derive(Debug, Clone)]
pub struct SafeExtractLimits {
    pub max_files: usize,
    pub max_total_bytes: usize,
}

impl Default for SafeExtractLimits {
    fn default() -> Self {
        Self {
            max_files: DEFAULT_MAX_ARCHIVE_FILES,
            max_total_bytes: DEFAULT_MAX_UNCOMPRESSED_BYTES,
        }
    }
}

fn e807(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E807",
        "pkg_lock",
        format!(
            "ตรวจพบรายการต้องห้ามระหว่างคลายอาร์ไคฟ์แบบ Fail-Closed (Symlink/Hardlink/Traversal/ชนชื่อ) ({})",
            reason
        ),
        "ปฏิเสธแพ็กเกจและรายงานปัญหาความปลอดภัยของอาร์ไคฟ์ต้นทาง",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "archive_extract_denied", false)
}

fn e808(reason: &str) -> Diagnostic {
    Diagnostic::new(
        "E808",
        "pkg_lock",
        format!(
            "ค่า tree-sha256 หลังคลายอาร์ไคฟ์ไม่ตรงหรือการย้ายเข้า Local CAS แบบอะตอมล้มเหลว ({})",
            reason
        ),
        "ปฏิเสธการติดตั้งและตรวจความสมบูรณ์ของไฟล์ทั้งหมดด้วย thc pkg verify",
    )
    .with_span(None, SourceSpan::point(1, 1, 1, 0))
    .with_meta("pkg_lock", "tree_hash_or_cas_failed", false)
}

pub fn sha256_hex(data: &[u8]) -> String {
    let mut h = Sha256::new();
    h.update(data);
    h.finalize().iter().map(|b| format!("{:02x}", b)).collect()
}

/// Standard IEEE 802.3 CRC-32 (polynomial `0xEDB88320`) for RFC 1952 GZIP integrity verification.
pub fn crc32_ieee(data: &[u8]) -> u32 {
    let mut crc: u32 = 0xFFFF_FFFF;
    for &byte in data {
        crc ^= byte as u32;
        for _ in 0..8 {
            if (crc & 1) != 0 {
                crc = (crc >> 1) ^ 0xEDB8_8320;
            } else {
                crc >>= 1;
            }
        }
    }
    !crc
}

// =========================================================================
// Pure-Safe RFC 1952 GZIP + RFC 1951 DEFLATE Inflate (Decompression-Bomb Safe)
// =========================================================================

struct BitReader<'a> {
    data: &'a [u8],
    byte_pos: usize,
    bit_buf: u64,
    bit_count: u32,
}

impl<'a> BitReader<'a> {
    fn new(data: &'a [u8]) -> Self {
        Self {
            data,
            byte_pos: 0,
            bit_buf: 0,
            bit_count: 0,
        }
    }

    fn ensure_bits(&mut self, n: u32) -> Result<(), Diagnostic> {
        while self.bit_count < n {
            if self.byte_pos >= self.data.len() {
                return Err(e807("สตรีม DEFLATE จบก่อนกำหนด (truncated)"));
            }
            let b = self.data[self.byte_pos] as u64;
            self.byte_pos = self.byte_pos.saturating_add(1);
            self.bit_buf |= b << self.bit_count;
            self.bit_count = self.bit_count.saturating_add(8);
        }
        Ok(())
    }

    fn read_bits(&mut self, n: u32) -> Result<u32, Diagnostic> {
        if n == 0 {
            return Ok(0);
        }
        self.ensure_bits(n)?;
        let mask = (1u64 << n).saturating_sub(1);
        let val = (self.bit_buf & mask) as u32;
        self.bit_buf >>= n;
        self.bit_count = self.bit_count.saturating_sub(n);
        Ok(val)
    }

    fn align_to_byte(&mut self) {
        let drop_bits = self.bit_count % 8;
        self.bit_buf >>= drop_bits;
        self.bit_count = self.bit_count.saturating_sub(drop_bits);
    }

    fn read_aligned_u16(&mut self) -> Result<u16, Diagnostic> {
        let lo = self.read_bits(8)? as u16;
        let hi = self.read_bits(8)? as u16;
        Ok(lo | (hi << 8))
    }

    fn read_aligned_bytes(&mut self, len: usize, out: &mut Vec<u8>, max_out: usize) -> Result<(), Diagnostic> {
        if out.len().saturating_add(len) > max_out {
            return Err(e807("ขนาดข้อมูลหลังคลายเกินเพดานป้องกัน Decompression Bomb"));
        }
        for _ in 0..len {
            let b = self.read_bits(8)? as u8;
            out.push(b);
        }
        Ok(())
    }

    fn remaining_byte_pos(&self) -> usize {
        let unread_bytes = (self.bit_count / 8) as usize;
        self.byte_pos.saturating_sub(unread_bytes)
    }
}

struct HuffmanTree {
    max_bits: usize,
    counts: [u16; 16],
    symbols: Vec<u16>,
}

impl HuffmanTree {
    fn from_lengths(lengths: &[u8]) -> Result<Self, Diagnostic> {
        let mut counts = [0u16; 16];
        let mut max_bits = 0usize;
        for &len in lengths {
            let l = len as usize;
            if l > 15 {
                return Err(e807("ความยาวรหัส Huffman เกิน 15 บิต"));
            }
            if l > 0 {
                counts[l] = counts[l].saturating_add(1);
                if l > max_bits {
                    max_bits = l;
                }
            }
        }
        let mut offsets = [0usize; 16];
        let mut total = 0usize;
        for bits in 1..=15 {
            offsets[bits] = total;
            total = total.saturating_add(counts[bits] as usize);
        }
        let mut symbols = vec![0u16; total];
        for (sym, &len) in lengths.iter().enumerate() {
            let l = len as usize;
            if l > 0 {
                symbols[offsets[l]] = sym as u16;
                offsets[l] = offsets[l].saturating_add(1);
            }
        }
        Ok(Self {
            max_bits,
            counts,
            symbols,
        })
    }

    fn decode(&self, reader: &mut BitReader<'_>) -> Result<u16, Diagnostic> {
        let mut code: i32 = 0;
        let mut first: i32 = 0;
        let mut index: i32 = 0;
        for len in 1..=self.max_bits {
            let bit = reader.read_bits(1)? as i32;
            code |= bit;
            let count = self.counts[len] as i32;
            if code.saturating_sub(count) < first {
                let sym_idx = index.saturating_add(code.saturating_sub(first)) as usize;
                return self
                    .symbols
                    .get(sym_idx)
                    .copied()
                    .ok_or_else(|| e807("รหัส Huffman นอกช่วงตาราง"));
            }
            index = index.saturating_add(count);
            first = first.saturating_add(count).saturating_mul(2);
            code = code.saturating_mul(2);
        }
        Err(e807("พบรหัส Huffman ไม่ถูกต้องในสตรีม DEFLATE"))
    }
}

fn fixed_huffman_trees() -> Result<(HuffmanTree, HuffmanTree), Diagnostic> {
    let mut lit_len = [0u8; 288];
    for item in &mut lit_len[0..144] {
        *item = 8;
    }
    for item in &mut lit_len[144..256] {
        *item = 9;
    }
    for item in &mut lit_len[256..280] {
        *item = 7;
    }
    for item in &mut lit_len[280..288] {
        *item = 8;
    }
    let dist = [5u8; 32];
    Ok((HuffmanTree::from_lengths(&lit_len)?, HuffmanTree::from_lengths(&dist)?))
}

fn read_dynamic_trees(reader: &mut BitReader<'_>) -> Result<(HuffmanTree, HuffmanTree), Diagnostic> {
    const ORDER: [usize; 19] = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15];
    let hlit = (reader.read_bits(5)? as usize).saturating_add(257);
    let hdist = (reader.read_bits(5)? as usize).saturating_add(1);
    let hclen = (reader.read_bits(4)? as usize).saturating_add(4);
    if hlit > 286 || hdist > 30 {
        return Err(e807("ส่วนหัว Dynamic Huffman เกินช่วงมาตรฐาน RFC 1951"));
    }
    let mut cl_lens = [0u8; 19];
    for i in 0..hclen {
        cl_lens[ORDER[i]] = reader.read_bits(3)? as u8;
    }
    let cl_tree = HuffmanTree::from_lengths(&cl_lens)?;
    let total_lens = hlit.saturating_add(hdist);
    let mut all_lens = Vec::with_capacity(total_lens);
    while all_lens.len() < total_lens {
        let sym = cl_tree.decode(reader)?;
        match sym {
            0..=15 => all_lens.push(sym as u8),
            16 => {
                let Some(&prev) = all_lens.last() else {
                    return Err(e807("Dynamic Huffman repeat code 16 ไม่มีค่าก่อนหน้า"));
                };
                let rep = (reader.read_bits(2)? as usize).saturating_add(3);
                for _ in 0..rep {
                    if all_lens.len() >= total_lens {
                        return Err(e807("Dynamic Huffman ความยาวเกินกำหนด"));
                    }
                    all_lens.push(prev);
                }
            }
            17 => {
                let rep = (reader.read_bits(3)? as usize).saturating_add(3);
                for _ in 0..rep {
                    if all_lens.len() >= total_lens {
                        return Err(e807("Dynamic Huffman ความยาวเกินกำหนด"));
                    }
                    all_lens.push(0);
                }
            }
            18 => {
                let rep = (reader.read_bits(7)? as usize).saturating_add(11);
                for _ in 0..rep {
                    if all_lens.len() >= total_lens {
                        return Err(e807("Dynamic Huffman ความยาวเกินกำหนด"));
                    }
                    all_lens.push(0);
                }
            }
            _ => return Err(e807("สัญลักษณ์ Code-Length ไม่ถูกต้อง")),
        }
    }
    let lit_tree = HuffmanTree::from_lengths(&all_lens[..hlit])?;
    let dist_tree = HuffmanTree::from_lengths(&all_lens[hlit..])?;
    Ok((lit_tree, dist_tree))
}

fn inflate_huffman_block(
    reader: &mut BitReader<'_>,
    lit_tree: &HuffmanTree,
    dist_tree: &HuffmanTree,
    out: &mut Vec<u8>,
    max_out: usize,
) -> Result<(), Diagnostic> {
    const LEN_BASE: [usize; 29] = [
        3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115,
        131, 163, 195, 227, 258,
    ];
    const LEN_EXTRA: [u32; 29] = [
        0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0,
    ];
    const DIST_BASE: [usize; 30] = [
        1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537,
        2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577,
    ];
    const DIST_EXTRA: [u32; 30] = [
        0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12,
        13, 13,
    ];

    loop {
        let sym = lit_tree.decode(reader)?;
        if sym < 256 {
            if out.len() >= max_out {
                return Err(e807("ขนาดข้อมูลหลังคลายเกินเพดานป้องกัน Decompression Bomb"));
            }
            out.push(sym as u8);
        } else if sym == 256 {
            return Ok(());
        } else {
            let l_idx = (sym as usize).saturating_sub(257);
            if l_idx >= LEN_BASE.len() {
                return Err(e807("รหัสความยาว DEFLATE ไม่ถูกต้อง"));
            }
            let extra_len = reader.read_bits(LEN_EXTRA[l_idx])? as usize;
            let copy_len = LEN_BASE[l_idx].saturating_add(extra_len);

            let d_sym = dist_tree.decode(reader)? as usize;
            if d_sym >= DIST_BASE.len() {
                return Err(e807("รหัสระยะทาง DEFLATE ไม่ถูกต้อง"));
            }
            let extra_dist = reader.read_bits(DIST_EXTRA[d_sym])? as usize;
            let dist = DIST_BASE[d_sym].saturating_add(extra_dist);
            if dist == 0 || dist > out.len() {
                return Err(e807("ระยะทางย้อนหลัง DEFLATE อ้างอิงนอกหน้าต่างข้อมูล"));
            }
            if out.len().saturating_add(copy_len) > max_out {
                return Err(e807("ขนาดข้อมูลหลังคลายเกินเพดานป้องกัน Decompression Bomb"));
            }
            for _ in 0..copy_len {
                let src_idx = out.len().saturating_sub(dist);
                let byte = out[src_idx];
                out.push(byte);
            }
        }
    }
}

/// Decompress RFC 1952 GZIP data with hard cap & CRC-32/ISIZE verification.
pub fn gunzip_bounded(gzip_bytes: &[u8], max_out: usize) -> Result<Vec<u8>, Diagnostic> {
    if gzip_bytes.len() < 18 || gzip_bytes[0] != 0x1F || gzip_bytes[1] != 0x8B {
        return Err(e807("ส่วนหัว GZIP ไม่ถูกต้อง (magic != 1F 8B)"));
    }
    if gzip_bytes[2] != 8 {
        return Err(e807("GZIP compression method ต้องเป็น DEFLATE (8)"));
    }
    let flg = gzip_bytes[3];
    if (flg & 0xE0) != 0 {
        return Err(e807("พบ reserved flags ในส่วนหัว GZIP"));
    }
    let mut pos: usize = 10;
    if (flg & 0x04) != 0 {
        // FEXTRA
        if pos.saturating_add(2) > gzip_bytes.len() {
            return Err(e807("GZIP FEXTRA สั้นเกินไป"));
        }
        let xlen = u16::from_le_bytes([gzip_bytes[pos], gzip_bytes[pos.saturating_add(1)]]) as usize;
        pos = pos.saturating_add(2).saturating_add(xlen);
    }
    if (flg & 0x08) != 0 {
        // FNAME
        while pos < gzip_bytes.len() && gzip_bytes[pos] != 0 {
            pos = pos.saturating_add(1);
        }
        pos = pos.saturating_add(1);
    }
    if (flg & 0x10) != 0 {
        // FCOMMENT
        while pos < gzip_bytes.len() && gzip_bytes[pos] != 0 {
            pos = pos.saturating_add(1);
        }
        pos = pos.saturating_add(1);
    }
    if (flg & 0x02) != 0 {
        // FHCRC
        pos = pos.saturating_add(2);
    }
    if pos.saturating_add(8) > gzip_bytes.len() {
        return Err(e807("ส่วนหัว GZIP ถูกตัดขาด"));
    }

    let deflate_slice = &gzip_bytes[pos..gzip_bytes.len().saturating_sub(8)];
    let mut reader = BitReader::new(deflate_slice);
    let mut out = Vec::new();
    loop {
        let bfinal = reader.read_bits(1)?;
        let btype = reader.read_bits(2)?;
        match btype {
            0 => {
                reader.align_to_byte();
                let len = reader.read_aligned_u16()?;
                let nlen = reader.read_aligned_u16()?;
                if len != !nlen {
                    return Err(e807("DEFLATE stored block len/nlen ไม่ตรงกัน"));
                }
                reader.read_aligned_bytes(len as usize, &mut out, max_out)?;
            }
            1 => {
                let (lt, dt) = fixed_huffman_trees()?;
                inflate_huffman_block(&mut reader, &lt, &dt, &mut out, max_out)?;
            }
            2 => {
                let (lt, dt) = read_dynamic_trees(&mut reader)?;
                inflate_huffman_block(&mut reader, &lt, &dt, &mut out, max_out)?;
            }
            _ => return Err(e807("DEFLATE block type = 3 ไม่ถูกต้องตาม RFC 1951")),
        }
        if bfinal != 0 {
            break;
        }
    }
    reader.align_to_byte();
    let consumed = pos.saturating_add(reader.remaining_byte_pos());
    if consumed.saturating_add(8) != gzip_bytes.len() {
        return Err(e807("พบข้อมูลส่วนเกินหรือ multi-member GZIP ที่ไม่อนุญาต"));
    }

    let trailer = &gzip_bytes[consumed..];
    let expected_crc = u32::from_le_bytes([trailer[0], trailer[1], trailer[2], trailer[3]]);
    let expected_isize = u32::from_le_bytes([trailer[4], trailer[5], trailer[6], trailer[7]]);
    let actual_crc = crc32_ieee(&out);
    let actual_isize = (out.len() as u64 & 0xFFFF_FFFF) as u32;
    if actual_crc != expected_crc || actual_isize != expected_isize {
        return Err(e807("ค่า CRC-32 หรือ ISIZE ของไฟล์ GZIP ไม่ตรงกัน"));
    }
    Ok(out)
}

/// Build a valid single-member GZIP wrapper (stored DEFLATE blocks) — useful for deterministic packaging & tests.
pub fn gzip_stored(raw: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(raw.len().saturating_add(32));
    // RFC 1952 minimal deterministic header (MTIME=0, OS=Unix/3)
    out.extend_from_slice(&[0x1F, 0x8B, 0x08, 0x00, 0, 0, 0, 0, 0x00, 0x03]);
    if raw.is_empty() {
        out.push(0x01); // BFINAL=1, BTYPE=00
        out.extend_from_slice(&[0x00, 0x00, 0xFF, 0xFF]);
    } else {
        let mut offset = 0usize;
        while offset < raw.len() {
            let remaining = raw.len().saturating_sub(offset);
            let chunk = remaining.min(65_535);
            let is_last = offset.saturating_add(chunk) >= raw.len();
            out.push(if is_last { 0x01 } else { 0x00 });
            let len16 = chunk as u16;
            out.extend_from_slice(&len16.to_le_bytes());
            out.extend_from_slice(&(!len16).to_le_bytes());
            out.extend_from_slice(&raw[offset..offset.saturating_add(chunk)]);
            offset = offset.saturating_add(chunk);
        }
    }
    out.extend_from_slice(&crc32_ieee(raw).to_le_bytes());
    out.extend_from_slice(&((raw.len() as u64 & 0xFFFF_FFFF) as u32).to_le_bytes());
    out
}

// =========================================================================
// Strict POSIX ustar Tar Reader (Fail-Closed on Symlinks/Hardlinks/Traversal)
// =========================================================================

fn parse_octal_field(field: &[u8]) -> Result<u64, Diagnostic> {
    let trimmed = field
        .iter()
        .copied()
        .take_while(|&b| b != 0)
        .collect::<Vec<u8>>();
    let s = std::str::from_utf8(&trimmed)
        .map_err(|_| e807("ฟิลด์ตัวเลขฐานแปดใน tar ไม่ใช่ UTF-8"))?
        .trim();
    if s.is_empty() {
        return Ok(0);
    }
    u64::from_str_radix(s, 8).map_err(|_| e807(&format!("ค่าฐานแปดใน tar ไม่ถูกต้อง: \"{}\"", s)))
}

fn validate_archive_rel_path(raw: &str) -> Result<String, Diagnostic> {
    let sp = SourceSpan::point(1, 1, 1, 0);
    if raw.is_empty() {
        return Err(e807("พบรายการชื่อไฟล์ว่างในอาร์ไคฟ์"));
    }
    if raw.contains('\0') || raw.contains('\n') || raw.contains('\r') {
        return Err(e807("พบอักขระขึ้นบรรทัดใหม่หรือ NUL ในชื่อไฟล์อาร์ไคฟ์"));
    }
    if raw.starts_with('/') || raw.starts_with('\\') || raw.contains('\\') || raw.contains(':') {
        return Err(e807(&format!("ไม่อนุญาตพาธสัมบูรณ์ แบ็กสแลช หรือไดรฟ์: \"{}\"", raw)));
    }
    check_forbidden_cf(raw, sp).map_err(|_| e807("พบอักขระ Cf/BiDi ต้องห้ามในชื่อไฟล์อาร์ไคฟ์"))?;
    if normalize_nfc(raw) != raw {
        return Err(e807(&format!("ชื่อไฟล์ในอาร์ไคฟ์ไม่ใช่ Unicode NFC: \"{}\"", raw)));
    }

    let trimmed = raw.trim_start_matches("./").trim_end_matches('/');
    if trimmed.is_empty() {
        return Ok(String::new());
    }

    let mut clean_parts = Vec::new();
    for comp in Path::new(trimmed).components() {
        match comp {
            Component::CurDir => {}
            Component::ParentDir => {
                return Err(e807(&format!("ไม่อนุญาต Path Traversal (..) ในอาร์ไคฟ์: \"{}\"", raw)));
            }
            Component::Normal(seg) => {
                let s = seg
                    .to_str()
                    .ok_or_else(|| e807("ชื่อไฟล์ในอาร์ไคฟ์ไม่ใช่ UTF-8"))?;
                check_ntfs_segment(s, sp)
                    .map_err(|_| e807(&format!("ชื่อไฟล์ละเมิดกฎ Windows NTFS: \"{}\"", s)))?;
                clean_parts.push(s.to_string());
            }
            _ => return Err(e807(&format!("พาธอาร์ไคฟ์ไม่ปลอดภัย: \"{}\"", raw))),
        }
    }
    Ok(clean_parts.join("/"))
}

/// Extract & validate all entries from `.tar.gz` (or raw `.tar` if magic != gzip) strictly in memory first.
pub fn parse_and_validate_tar_gz(
    archive_bytes: &[u8],
    limits: &SafeExtractLimits,
) -> Result<Vec<ExtractedFile>, Diagnostic> {
    let tar_bytes = if archive_bytes.len() >= 2 && archive_bytes[0] == 0x1F && archive_bytes[1] == 0x8B {
        gunzip_bounded(archive_bytes, limits.max_total_bytes)?
    } else {
        if archive_bytes.len() > limits.max_total_bytes {
            return Err(e807("ขนาดอาร์ไคฟ์เกินเพดานความปลอดภัย"));
        }
        archive_bytes.to_vec()
    };

    if tar_bytes.len() % 512 != 0 {
        return Err(e807("ขนาดไฟล์ tar ไม่เป็นพหุคูณของ 512 ไบต์"));
    }

    let mut files: Vec<ExtractedFile> = Vec::new();
    let mut seen_case_insensitive: BTreeSet<String> = BTreeSet::new();
    let mut total_payload_bytes: usize = 0;
    let mut pos: usize = 0;

    while pos.saturating_add(512) <= tar_bytes.len() {
        let header = &tar_bytes[pos..pos.saturating_add(512)];
        if header.iter().all(|&b| b == 0) {
            break;
        }

        // Verify tar header checksum (RFC/POSIX ustar)
        let expected_chk = parse_octal_field(&header[148..156])?;
        let mut unsigned_sum: u64 = 0;
        for (i, &b) in header.iter().enumerate() {
            let val = if (148..156).contains(&i) { b' ' } else { b };
            unsigned_sum = unsigned_sum.saturating_add(val as u64);
        }
        if unsigned_sum != expected_chk {
            return Err(e807("Checksum ส่วนหัวของ tar ไม่ตรงกัน"));
        }

        let typeflag = header[156];
        match typeflag {
            b'0' | 0 => {} // Regular file
            b'5' => {}     // Directory
            b'1' => return Err(e807("ปฏิเสธ Hardlink (typeflag=1) ในอาร์ไคฟ์")),
            b'2' => return Err(e807("ปฏิเสธ Symlink (typeflag=2) ในอาร์ไคฟ์")),
            b'3' | b'4' => return Err(e807("ปฏิเสธ Device Node (typeflag=3/4) ในอาร์ไคฟ์")),
            b'6' => return Err(e807("ปฏิเสธ FIFO (typeflag=6) ในอาร์ไคฟ์")),
            other => {
                return Err(e807(&format!(
                    "ปฏิเสธรายการ tar ชนิดไม่อนุญาต (typeflag=0x{:02X})",
                    other
                )));
            }
        }

        let name_raw = std::str::from_utf8(
            &header[0..100]
                .iter()
                .copied()
                .take_while(|&b| b != 0)
                .collect::<Vec<u8>>(),
        )
        .map_err(|_| e807("ชื่อไฟล์ใน tar ไม่ใช่ UTF-8"))?
        .to_string();

        let prefix_raw = std::str::from_utf8(
            &header[345..500]
                .iter()
                .copied()
                .take_while(|&b| b != 0)
                .collect::<Vec<u8>>(),
        )
        .map_err(|_| e807("prefix ใน tar ไม่ใช่ UTF-8"))?
        .to_string();

        let full_raw = if prefix_raw.is_empty() {
            name_raw
        } else {
            format!("{}/{}", prefix_raw, name_raw)
        };
        let rel_path = validate_archive_rel_path(&full_raw)?;
        let mode = parse_octal_field(&header[100..108])?;
        let size = parse_octal_field(&header[124..136])? as usize;

        pos = pos.saturating_add(512);
        let padded_size = size.saturating_add(511) / 512 * 512;
        if pos.saturating_add(padded_size) > tar_bytes.len() {
            return Err(e807("ขนาดข้อมูลรายการใน tar เกินขนาดอาร์ไคฟ์จริง"));
        }

        if typeflag == b'5' {
            if size != 0 {
                return Err(e807("รายการโฟลเดอร์ใน tar ต้องมีขนาด 0 ไบต์"));
            }
            pos = pos.saturating_add(padded_size);
            continue;
        }

        if rel_path.is_empty() {
            return Err(e807("พบไฟล์ปกติที่มีพาธว่างหลังตัด ./"));
        }
        if files.len() >= limits.max_files {
            return Err(e807("จำนวนไฟล์ในอาร์ไคฟ์เกินเพดานความปลอดภัย"));
        }
        total_payload_bytes = total_payload_bytes.saturating_add(size);
        if total_payload_bytes > limits.max_total_bytes {
            return Err(e807("ขนาดไฟล์รวมในอาร์ไคฟ์เกินเพดานความปลอดภัย"));
        }

        let lower_key = rel_path.to_lowercase();
        if !seen_case_insensitive.insert(lower_key) {
            return Err(e807(&format!(
                "พบชื่อไฟล์ชนกันแบบ case-insensitive ในอาร์ไคฟ์: \"{}\"",
                rel_path
            )));
        }

        let content = tar_bytes[pos..pos.saturating_add(size)].to_vec();
        let digest = sha256_hex(&content);
        let executable = (mode & 0o111) != 0;
        files.push(ExtractedFile {
            rel_path,
            executable,
            bytes: content,
            sha256_hex: digest,
        });
        pos = pos.saturating_add(padded_size);
    }

    files.sort_by(|a, b| a.rel_path.cmp(&b.rel_path));
    Ok(files)
}

/// Compute canonical `tree-sha256` (`DR-V21-02` Step 9):
/// `<64-hex-sha256> <exec-bit-0-or-1> <rel-posix-path>\n` sorted lexicographically.
pub fn compute_canonical_tree_sha256(files: &[ExtractedFile]) -> String {
    let mut ordered: Vec<&ExtractedFile> = files.iter().collect();
    ordered.sort_by(|a, b| a.rel_path.as_bytes().cmp(b.rel_path.as_bytes()));
    let mut manifest = String::new();
    for f in ordered {
        let exec_bit = if f.executable { '1' } else { '0' };
        manifest.push_str(&format!("{} {} {}\n", f.sha256_hex, exec_bit, f.rel_path));
    }
    sha256_hex(manifest.as_bytes())
}

/// Compute canonical `tree-sha256` directly from an on-disk directory.
pub fn compute_dir_tree_sha256(root: &Path) -> Result<String, Diagnostic> {
    let mut entries: BTreeMap<String, (String, bool)> = BTreeMap::new();
    collect_dir_entries(root, root, &mut entries)?;
    let mut manifest = String::new();
    for (rel_path, (digest, exec)) in entries {
        let exec_bit = if exec { '1' } else { '0' };
        manifest.push_str(&format!("{} {} {}\n", digest, exec_bit, rel_path));
    }
    Ok(sha256_hex(manifest.as_bytes()))
}

/// Compute canonical `tree-sha256` of a Local CAS tree (`cas_root/trees/<expected>`),
/// preserving verified executable bits via `cas_root/meta/<expected>.exec-manifest` on non-Unix
/// hosts where the filesystem has no POSIX `+x` mode bit (`R2-M-1`).
pub fn compute_cas_tree_sha256(cas_root: &Path, expected_tree_sha256: &str) -> Result<String, Diagnostic> {
    let tree_dir = cas_root.join("trees").join(expected_tree_sha256);
    #[cfg(unix)]
    {
        compute_dir_tree_sha256(&tree_dir)
    }
    #[cfg(not(unix))]
    {
        let mut entries: BTreeMap<String, (String, bool)> = BTreeMap::new();
        collect_dir_entries(&tree_dir, &tree_dir, &mut entries)?;
        let exec_manifest = cas_root
            .join("meta")
            .join(format!("{}.exec-manifest", expected_tree_sha256));
        let mut exec_paths: BTreeSet<String> = BTreeSet::new();
        if exec_manifest.is_file() {
            let raw = fs::read_to_string(&exec_manifest)
                .map_err(|e| e808(&format!("อ่าน exec-manifest ใน CAS ไม่สำเร็จ: {}", e)))?;
            for ln in raw.lines() {
                let t = ln.trim();
                if !t.is_empty() {
                    exec_paths.insert(t.to_string());
                }
            }
        }
        let mut manifest = String::new();
        for (rel_path, (digest, _)) in entries {
            let exec_bit = if exec_paths.contains(&rel_path) { '1' } else { '0' };
            manifest.push_str(&format!("{} {} {}\n", digest, exec_bit, rel_path));
        }
        Ok(sha256_hex(manifest.as_bytes()))
    }
}

fn persist_exec_manifest(cas_root: &Path, expected_tree_sha256: &str, files: &[ExtractedFile]) -> Result<(), Diagnostic> {
    let mut exec_paths: Vec<&str> = files
        .iter()
        .filter(|f| f.executable)
        .map(|f| f.rel_path.as_str())
        .collect();
    if exec_paths.is_empty() {
        return Ok(());
    }
    exec_paths.sort_unstable();
    let meta_dir = cas_root.join("meta");
    fs::create_dir_all(&meta_dir)
        .map_err(|e| e808(&format!("สร้างโฟลเดอร์ CAS meta ไม่สำเร็จ: {}", e)))?;
    let manifest_path = meta_dir.join(format!("{}.exec-manifest", expected_tree_sha256));
    let mut content = String::new();
    for p in exec_paths {
        content.push_str(p);
        content.push('\n');
    }
    let tmp = meta_dir.join(format!(".exec-{}-{}.tmp", std::process::id(), &expected_tree_sha256[..12.min(expected_tree_sha256.len())]));
    fs::write(&tmp, content.as_bytes())
        .map_err(|e| e808(&format!("เขียน exec-manifest ชั่วคราวไม่สำเร็จ: {}", e)))?;
    if fs::rename(&tmp, &manifest_path).is_err() {
        let _ = fs::remove_file(&manifest_path);
        fs::rename(&tmp, &manifest_path).map_err(|e| {
            let _ = fs::remove_file(&tmp);
            e808(&format!("ย้าย exec-manifest เข้า CAS ไม่สำเร็จ: {}", e))
        })?;
    }
    Ok(())
}

fn collect_dir_entries(
    root: &Path,
    current: &Path,
    out: &mut BTreeMap<String, (String, bool)>,
) -> Result<(), Diagnostic> {
    let read_dir = fs::read_dir(current)
        .map_err(|e| e808(&format!("อ่านโฟลเดอร์ CAS ไม่สำเร็จ: {}", e)))?;
    for item in read_dir {
        let entry = item.map_err(|e| e808(&format!("อ่านรายการไฟล์ไม่สำเร็จ: {}", e)))?;
        let path = entry.path();
        let meta = fs::symlink_metadata(&path)
            .map_err(|e| e808(&format!("ตรวจ metadata ไฟล์ไม่สำเร็จ: {}", e)))?;
        if meta.file_type().is_symlink() {
            return Err(e807(&format!("พบ Symlink ใน Local CAS: {}", path.display())));
        }
        if meta.is_dir() {
            collect_dir_entries(root, &path, out)?;
        } else if meta.is_file() {
            let rel = path
                .strip_prefix(root)
                .map_err(|_| e808("คำนวณพาธสัมพัทธ์ไม่สำเร็จ"))?
                .to_string_lossy()
                .replace('\\', "/");
            let bytes = fs::read(&path)
                .map_err(|e| e808(&format!("อ่านไฟล์ใน CAS ไม่สำเร็จ: {}", e)))?;
            let exec = is_file_executable(&meta);
            out.insert(rel, (sha256_hex(&bytes), exec));
        }
    }
    Ok(())
}

#[cfg(unix)]
fn is_file_executable(meta: &fs::Metadata) -> bool {
    use std::os::unix::fs::PermissionsExt;
    (meta.permissions().mode() & 0o111) != 0
}

#[cfg(not(unix))]
fn is_file_executable(_meta: &fs::Metadata) -> bool {
    false
}

/// Remove a staging directory cleanly even if files were marked read-only on Windows.
fn remove_dir_all_writable(dir: &Path) {
    fn clear_readonly_recursive(path: &Path) {
        if let Ok(meta) = fs::symlink_metadata(path) {
            if meta.file_type().is_symlink() {
                return;
            }
            if meta.is_dir() {
                if let Ok(rd) = fs::read_dir(path) {
                    for ent in rd.flatten() {
                        clear_readonly_recursive(&ent.path());
                    }
                }
            }
            let mut perms = meta.permissions();
            if perms.readonly() {
                #[allow(clippy::permissions_set_readonly_false)]
                perms.set_readonly(false);
                let _ = fs::set_permissions(path, perms);
            }
        }
    }
    clear_readonly_recursive(dir);
    let _ = fs::remove_dir_all(dir);
}

/// Verify on-disk staged/CAS directory files match `files` byte-for-byte (plus POSIX `+x` on Unix).
fn verify_dir_matches_extracted_files(
    dir: &Path,
    files: &[ExtractedFile],
    expected_tree_sha256: &str,
) -> Result<(), Diagnostic> {
    #[cfg(unix)]
    {
        let _ = files;
        let on_disk = compute_dir_tree_sha256(dir)?;
        if on_disk != expected_tree_sha256 {
            return Err(e808("tree-sha256 หลังเขียนลง Staging/CAS ไม่ตรงกับที่คาดหวัง"));
        }
        Ok(())
    }
    #[cfg(not(unix))]
    {
        // Re-read every written file from disk and recompute canonical tree-sha256
        // preserving recorded archive exec bits (NTFS has no POSIX +x mode bit).
        let mut disk_paths: Vec<String> = Vec::new();
        collect_dir_rel_paths(dir, dir, &mut disk_paths)?;
        if disk_paths.len() != files.len() {
            return Err(e808("จำนวนไฟล์ใน Staging/CAS ไม่ตรงกับอาร์ไคฟ์ที่ตรวจสอบ"));
        }
        let mut reread = Vec::with_capacity(files.len());
        for f in files {
            let p = dir.join(&f.rel_path);
            let bytes = fs::read(&p)
                .map_err(|e| e808(&format!("อ่านไฟล์กลับจาก Staging/CAS ไม่สำเร็จ: {}", e)))?;
            let digest = sha256_hex(&bytes);
            reread.push(ExtractedFile {
                rel_path: f.rel_path.clone(),
                executable: f.executable,
                sha256_hex: digest,
                bytes,
            });
        }
        let recomputed = compute_canonical_tree_sha256(&reread);
        if recomputed != expected_tree_sha256 {
            return Err(e808("tree-sha256 หลังเขียนลง Staging/CAS ไม่ตรงกับที่คาดหวัง"));
        }
        Ok(())
    }
}

#[cfg(not(unix))]
fn collect_dir_rel_paths(base: &Path, current: &Path, out: &mut Vec<String>) -> Result<(), Diagnostic> {
    let rd = fs::read_dir(current)
        .map_err(|e| e808(&format!("อ่านโฟลเดอร์ Staging/CAS ไม่สำเร็จ: {}", e)))?;
    for entry in rd {
        let entry = entry.map_err(|e| e808(&format!("อ่านรายการไฟล์ไม่สำเร็จ: {}", e)))?;
        let path = entry.path();
        let meta = fs::symlink_metadata(&path)
            .map_err(|e| e808(&format!("อ่าน metadata ไม่สำเร็จ: {}", e)))?;
        if meta.file_type().is_symlink() {
            return Err(e807("ตรวจพบ Symlink ภายใน Staging/CAS"));
        }
        if meta.is_dir() {
            collect_dir_rel_paths(base, &path, out)?;
        } else if meta.is_file() {
            let rel = path
                .strip_prefix(base)
                .map_err(|_| e808("คำนวณพาธสัมพัทธ์ไม่สำเร็จ"))?
                .to_string_lossy()
                .replace('\\', "/");
            out.push(rel);
        }
    }
    Ok(())
}

/// Write validated files into a temporary staging dir, verify `tree-sha256`, and atomically rename into CAS.
pub fn install_to_atomic_cas(
    cas_root: &Path,
    files: &[ExtractedFile],
    expected_tree_sha256: &str,
) -> Result<PathBuf, Diagnostic> {
    let actual_tree = compute_canonical_tree_sha256(files);
    if actual_tree != expected_tree_sha256 {
        return Err(e808(&format!(
            "tree-sha256 ไม่ตรง (คาดหวัง {}, ได้ {})",
            expected_tree_sha256, actual_tree
        )));
    }

    let trees_dir = cas_root.join("trees");
    fs::create_dir_all(&trees_dir)
        .map_err(|e| e808(&format!("สร้างโฟลเดอร์ CAS ไม่สำเร็จ: {}", e)))?;

    let final_dir = trees_dir.join(expected_tree_sha256);
    if final_dir.exists() {
        verify_dir_matches_extracted_files(&final_dir, files, expected_tree_sha256)?;
        persist_exec_manifest(cas_root, expected_tree_sha256, files)?;
        return Ok(final_dir);
    }

    let stage_name = format!(
        ".staging-{}-{}",
        std::process::id(),
        &expected_tree_sha256[..12.min(expected_tree_sha256.len())]
    );
    let stage_dir = trees_dir.join(stage_name);
    if stage_dir.exists() {
        remove_dir_all_writable(&stage_dir);
    }
    fs::create_dir_all(&stage_dir)
        .map_err(|e| e808(&format!("สร้าง Staging Dir ไม่สำเร็จ: {}", e)))?;

    let write_res: Result<(), Diagnostic> = (|| {
        for f in files {
            let dest = stage_dir.join(&f.rel_path);
            if let Some(parent) = dest.parent() {
                fs::create_dir_all(parent)
                    .map_err(|e| e808(&format!("สร้างโฟลเดอร์ย่อยไม่สำเร็จ: {}", e)))?;
                if let Ok(pmeta) = fs::symlink_metadata(parent) {
                    if pmeta.file_type().is_symlink() {
                        return Err(e807("ตรวจพบ Symlink ระหว่างสร้างโฟลเดอร์ Staging"));
                    }
                }
            }
            let mut file = create_file_nofollow(&dest)?;
            file.write_all(&f.bytes)
                .map_err(|e| e808(&format!("เขียนไฟล์ลง Staging ไม่สำเร็จ: {}", e)))?;
            file.sync_all()
                .map_err(|e| e808(&format!("sync ไฟล์ลง Staging ไม่สำเร็จ: {}", e)))?;
            drop(file);
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let mode = if f.executable { 0o755 } else { 0o644 };
                let _ = fs::set_permissions(&dest, fs::Permissions::from_mode(mode));
            }
        }
        Ok(())
    })();

    if let Err(err) = write_res {
        remove_dir_all_writable(&stage_dir);
        return Err(err);
    }

    // Re-verify staged bytes before locking permissions & atomic rename
    if let Err(err) = verify_dir_matches_extracted_files(&stage_dir, files, expected_tree_sha256) {
        remove_dir_all_writable(&stage_dir);
        return Err(err);
    }

    // Apply read-only permissions ONLY after verification passes (prevents Windows cleanup failures)
    for f in files {
        let dest = stage_dir.join(&f.rel_path);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = if f.executable { 0o555 } else { 0o444 };
            let _ = fs::set_permissions(&dest, fs::Permissions::from_mode(mode));
        }
        #[cfg(not(unix))]
        if let Ok(mut perms) = fs::metadata(&dest).map(|m| m.permissions()) {
            perms.set_readonly(true);
            let _ = fs::set_permissions(&dest, perms);
        }
    }

    fs::rename(&stage_dir, &final_dir).map_err(|e| {
        remove_dir_all_writable(&stage_dir);
        e808(&format!("ย้ายเข้า Local CAS แบบอะตอมไม่สำเร็จ: {}", e))
    })?;

    persist_exec_manifest(cas_root, expected_tree_sha256, files)?;

    Ok(final_dir)
}

#[cfg(unix)]
fn create_file_nofollow(path: &Path) -> Result<fs::File, Diagnostic> {
    use std::os::unix::fs::OpenOptionsExt;
    #[cfg(all(target_os = "linux", any(target_arch = "x86_64", target_arch = "x86")))]
    const O_NOFOLLOW_FLAG: i32 = 0x20000;
    #[cfg(all(target_os = "linux", any(target_arch = "aarch64", target_arch = "arm")))]
    const O_NOFOLLOW_FLAG: i32 = 0x8000;
    #[cfg(target_os = "macos")]
    const O_NOFOLLOW_FLAG: i32 = 0x0100;
    #[cfg(not(any(
        all(target_os = "linux", any(target_arch = "x86_64", target_arch = "x86", target_arch = "aarch64", target_arch = "arm")),
        target_os = "macos"
    )))]
    const O_NOFOLLOW_FLAG: i32 = 0;

    let mut opts = fs::OpenOptions::new();
    opts.write(true).create_new(true);
    if O_NOFOLLOW_FLAG != 0 {
        opts.custom_flags(O_NOFOLLOW_FLAG);
    }
    opts.open(path)
        .map_err(|e| e807(&format!("เปิดไฟล์ปลายทางแบบ O_NOFOLLOW ไม่สำเร็จ: {}", e)))
}

#[cfg(not(unix))]
fn create_file_nofollow(path: &Path) -> Result<fs::File, Diagnostic> {
    // create_new(true) fails atomically if a file or reparse point already exists at `path`.
    fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)
        .map_err(|e| e807(&format!("สร้างไฟล์ปลายทางแบบไม่ตาม Symlink ไม่สำเร็จ: {}", e)))
}

/// Helper to construct a deterministic POSIX ustar `.tar` archive in memory (for `thc pkg` & tests).
pub fn build_ustar_tar(entries: &[(&str, u8, u32, &[u8])]) -> Vec<u8> {
    let mut out = Vec::new();
    for &(name, typeflag, mode, data) in entries {
        let mut header = [0u8; 512];
        let name_bytes = name.as_bytes();
        let copy_len = name_bytes.len().min(100);
        header[..copy_len].copy_from_slice(&name_bytes[..copy_len]);
        let mode_str = format!("{:07o}\0", mode);
        header[100..108].copy_from_slice(mode_str.as_bytes());
        header[108..116].copy_from_slice(b"0000000\0");
        header[116..124].copy_from_slice(b"0000000\0");
        let size_str = format!("{:011o}\0", data.len());
        header[124..136].copy_from_slice(size_str.as_bytes());
        header[136..148].copy_from_slice(b"00000000000\0");
        header[148..156].copy_from_slice(b"        ");
        header[156] = typeflag;
        header[257..263].copy_from_slice(b"ustar\0");
        header[263..265].copy_from_slice(b"00");

        let chk: u32 = header.iter().map(|&b| b as u32).sum();
        let chk_str = format!("{:06o}\0 ", chk);
        header[148..156].copy_from_slice(chk_str.as_bytes());

        out.extend_from_slice(&header);
        out.extend_from_slice(data);
        let rem = data.len() % 512;
        if rem != 0 {
            let pad = 512usize.saturating_sub(rem);
            out.extend(std::iter::repeat_n(0u8, pad));
        }
    }
    // Two zero 512-byte EOF blocks
    out.extend(std::iter::repeat_n(0u8, 1024));
    out
}
