//! `ThaiString` with `FLAG_ASCII`, `FLAG_ALL_3BYTE`, and `S=64` UTF-8 Checkpoints (DR-V200-01).
//!
//! Zero `RefCell`, O(1) char count, O(1) indexing for ASCII and pure-Thai strings,
//! and ~2.1% checkpoint overhead for long mixed UTF-8 strings.

use alloc::string::String;
use alloc::vec::Vec;

pub const FLAG_ASCII: u8 = 0x01;
pub const FLAG_ALL_3BYTE: u8 = 0x02;
pub const CHECKPOINT_STRIDE: usize = 64;

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct ThaiString {
    data: String,
    char_len: usize,
    flags: u8,
    checkpoints: Vec<u32>,
}

impl ThaiString {
    pub fn new(data: String) -> Self {
        let mut char_len = 0usize;
        let mut all_ascii = true;
        let mut all_3byte = true;
        let mut checkpoints = Vec::new();

        for (byte_idx, ch) in data.char_indices() {
            let l = ch.len_utf8();
            if l != 1 {
                all_ascii = false;
            }
            if l != 3 {
                all_3byte = false;
            }
            if char_len.checked_rem(CHECKPOINT_STRIDE) == Some(0) && char_len > 0 {
                checkpoints.push(u32::try_from(byte_idx).unwrap_or(u32::MAX));
            }
            char_len = char_len.saturating_add(1);
        }

        let mut flags = 0u8;
        if all_ascii {
            flags |= FLAG_ASCII;
            checkpoints.clear();
            checkpoints.shrink_to_fit();
        } else if all_3byte {
            flags |= FLAG_ALL_3BYTE;
            checkpoints.clear();
            checkpoints.shrink_to_fit();
        } else if char_len <= CHECKPOINT_STRIDE {
            checkpoints.clear();
            checkpoints.shrink_to_fit();
        }

        Self {
            data,
            char_len,
            flags,
            checkpoints,
        }
    }

    #[inline]
    pub fn as_str(&self) -> &str {
        &self.data
    }

    #[inline]
    pub fn len_chars(&self) -> usize {
        self.char_len
    }

    #[inline]
    pub fn len_bytes(&self) -> usize {
        self.data.len()
    }

    #[inline]
    pub fn flags(&self) -> u8 {
        self.flags
    }

    /// Resolve a `0 <= char_idx <= char_len` into its exact UTF-8 byte offset.
    pub fn char_to_byte_offset(&self, char_idx: usize) -> Option<usize> {
        if char_idx > self.char_len {
            return None;
        }
        if char_idx == self.char_len {
            return Some(self.data.len());
        }
        if (self.flags & FLAG_ASCII) != 0 {
            return Some(char_idx);
        }
        if (self.flags & FLAG_ALL_3BYTE) != 0 {
            return Some(char_idx.saturating_mul(3));
        }
        let cp_block = char_idx.checked_div(CHECKPOINT_STRIDE).unwrap_or(0);
        let (mut cur_char, mut byte_pos) = if cp_block == 0 {
            (0usize, 0usize)
        } else {
            let idx = cp_block.saturating_sub(1);
            (
                cp_block.saturating_mul(CHECKPOINT_STRIDE),
                self.checkpoints[idx] as usize,
            )
        };
        for ch in self.data[byte_pos..].chars() {
            if cur_char == char_idx {
                return Some(byte_pos);
            }
            byte_pos = byte_pos.saturating_add(ch.len_utf8());
            cur_char = cur_char.saturating_add(1);
        }
        if cur_char == char_idx {
            Some(byte_pos)
        } else {
            None
        }
    }

    /// Get single Unicode scalar at `index` (supports Python negative indexing).
    pub fn get_char_at(&self, index: i64) -> Option<char> {
        let len = self.char_len as i64;
        let norm = if index < 0 { len.checked_add(index)? } else { index };
        if norm < 0 || norm >= len {
            return None;
        }
        let byte_off = self.char_to_byte_offset(norm as usize)?;
        self.data[byte_off..].chars().next()
    }

    /// Code-point slice `[start, end)` matching `ตัดช่วง(ข้อความ, เริ่ม, จบ)`.
    pub fn slice_chars(&self, start: i64, end: Option<i64>) -> String {
        let len = self.char_len as i64;
        let clamp = |idx: i64| -> usize {
            let adj = if idx < 0 { len.saturating_add(idx) } else { idx };
            adj.clamp(0, len) as usize
        };
        let s = clamp(start);
        let e = match end {
            Some(ev) => clamp(ev),
            None => self.char_len,
        };
        if s >= e {
            return String::new();
        }
        let bs = self.char_to_byte_offset(s).unwrap_or(self.data.len());
        let be = self.char_to_byte_offset(e).unwrap_or(self.data.len());
        String::from(&self.data[bs..be])
    }
}
