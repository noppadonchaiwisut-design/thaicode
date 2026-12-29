//! Strongly-typed Newtype coordinates & `PositionMapper` (`LineIndex`).
//!
//! Strictly strips UTF-8 BOM once (`bom_shift = 0 | 3`), splits lines ONLY on
//! `\r\n`, `\n`, `\r` (never `U+2028`/`U+2029`), and converts cleanly between
//! UTF-8 byte offsets, 1-based Unicode Code Point columns, 1-based `display_col`,
//! and 0-based/1-based UTF-16 code units (for LSP 3.17 and DAP).

use alloc::vec;
use alloc::vec::Vec;
use tc_core::SourceSpan;

use crate::width::{advance_display_col, DEFAULT_TAB_WIDTH};

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct RawByteOffset(pub u32);

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct ContentByteOffset(pub u32);

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct CodePointCol(pub u32);

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct DisplayCol(pub u32);

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct LspUtf16Col(pub u32);

/// Strip a single leading UTF-8 BOM (`\u{FEFF}`) once at byte 0.
#[inline]
pub fn strip_leading_bom(raw: &str) -> (&str, u32) {
    if let Some(rest) = raw.strip_prefix('\u{FEFF}') {
        (rest, 3)
    } else {
        (raw, 0)
    }
}

/// Safe UTF-8 slicing clamped to valid char boundaries (zero slicing panic).
#[inline]
pub fn safe_slice(s: &str, start: usize, end: usize) -> &str {
    let clamped_s = start.min(s.len());
    let clamped_e = end.min(s.len()).max(clamped_s);
    let safe_s = s.floor_char_boundary(clamped_s);
    let safe_e = s.ceil_char_boundary(clamped_e);
    &s[safe_s..safe_e]
}

/// Line index over BOM-stripped source text, splitting strictly on `\r\n`, `\n`, `\r`.
#[derive(Debug, Clone)]
pub struct LineIndex {
    pub bom_shift: u32,
    line_starts: Vec<u32>,
    content_len: u32,
}

impl LineIndex {
    pub fn new(raw_source: &str) -> Self {
        let (content, bom_shift) = strip_leading_bom(raw_source);
        let bytes = content.as_bytes();
        let mut line_starts = vec![0u32];
        let mut i = 0usize;
        while i < bytes.len() {
            match bytes[i] {
                b'\r' => {
                    if bytes.get(i.saturating_add(1)) == Some(&b'\n') {
                        i = i.saturating_add(2);
                    } else {
                        i = i.saturating_add(1);
                    }
                    line_starts.push(u32::try_from(i).unwrap_or(u32::MAX));
                }
                b'\n' => {
                    i = i.saturating_add(1);
                    line_starts.push(u32::try_from(i).unwrap_or(u32::MAX));
                }
                _ => {
                    i = i.saturating_add(1);
                }
            }
        }
        Self {
            bom_shift,
            line_starts,
            content_len: u32::try_from(bytes.len()).unwrap_or(u32::MAX),
        }
    }

    pub fn line_count(&self) -> usize {
        self.line_starts.len()
    }

    /// Returns 0-based line index and start byte offset in BOM-stripped content.
    pub fn line_of_offset(&self, offset: ContentByteOffset) -> (usize, u32) {
        let off = offset.0.min(self.content_len);
        let idx = match self.line_starts.binary_search(&off) {
            Ok(i) => i,
            Err(i) => i.saturating_sub(1),
        };
        (idx, self.line_starts[idx])
    }

    /// Maps a content byte range `[start, end)` to a `SourceSpan`.
    pub fn span_for_range(&self, content: &str, start: ContentByteOffset, end: ContentByteOffset) -> SourceSpan {
        let s = (start.0 as usize).min(content.len());
        let e = (end.0 as usize).min(content.len()).max(s);
        let s_safe = content.floor_char_boundary(s);
        let e_safe = content.ceil_char_boundary(e);

        let (start_line0, start_line_byte) = self.line_of_offset(ContentByteOffset(s_safe as u32));
        let (end_line0, end_line_byte) = self.line_of_offset(ContentByteOffset(e_safe as u32));

        let mut col = 1u32;
        let mut dcol = 1usize;
        for ch in content[start_line_byte as usize..s_safe].chars() {
            col = col.saturating_add(1);
            dcol = advance_display_col(ch, dcol, DEFAULT_TAB_WIDTH);
        }

        let mut end_col = 1u32;
        for _ in content[end_line_byte as usize..e_safe].chars() {
            end_col = end_col.saturating_add(1);
        }

        SourceSpan {
            line: (start_line0 as u32).saturating_add(1),
            end_line: (end_line0 as u32).saturating_add(1),
            col,
            end_col,
            display_col: u32::try_from(dcol).unwrap_or(u32::MAX),
            byte_start: u32::try_from(s_safe).unwrap_or(u32::MAX),
            byte_end: u32::try_from(e_safe).unwrap_or(u32::MAX),
        }
    }

    /// Convert a content byte offset to LSP 0-based `(line, utf16_col)`.
    pub fn offset_to_lsp_utf16(&self, content: &str, offset: ContentByteOffset) -> (u32, LspUtf16Col) {
        let off = content.floor_char_boundary((offset.0 as usize).min(content.len()));
        let (line0, line_byte) = self.line_of_offset(ContentByteOffset(off as u32));
        let mut utf16 = 0u32;
        for ch in content[line_byte as usize..off].chars() {
            utf16 = utf16.saturating_add(ch.len_utf16() as u32);
        }
        (line0 as u32, LspUtf16Col(utf16))
    }

    /// Convert LSP 0-based `(line0, utf16_col)` back to a valid UTF-8 `ContentByteOffset`.
    pub fn lsp_utf16_to_offset(&self, content: &str, line0: u32, utf16_col: LspUtf16Col) -> ContentByteOffset {
        let idx = (line0 as usize).min(self.line_starts.len().saturating_sub(1));
        let line_start = self.line_starts[idx] as usize;
        let line_end = self
            .line_starts
            .get(idx.saturating_add(1))
            .copied()
            .map(|x| x as usize)
            .unwrap_or(content.len());
        let line_slice = &content[line_start..line_end];
        let trimmed = line_slice.trim_end_matches(['\r', '\n']);

        let mut acc_utf16 = 0u32;
        for (rel_byte, ch) in trimmed.char_indices() {
            if acc_utf16 >= utf16_col.0 {
                return ContentByteOffset(u32::try_from(line_start.saturating_add(rel_byte)).unwrap_or(u32::MAX));
            }
            acc_utf16 = acc_utf16.saturating_add(ch.len_utf16() as u32);
        }
        ContentByteOffset(u32::try_from(line_start.saturating_add(trimmed.len())).unwrap_or(u32::MAX))
    }
}

/// Split lines strictly on `\r\n`, `\n`, or `\r` (never `U+2028`/`U+2029`).
pub fn split_lines_strict(text: &str) -> Vec<&str> {
    let bytes = text.as_bytes();
    let mut lines = Vec::new();
    let mut start = 0usize;
    let mut i = 0usize;
    while i < bytes.len() {
        match bytes[i] {
            b'\r' => {
                lines.push(&text[start..i]);
                if bytes.get(i.saturating_add(1)) == Some(&b'\n') {
                    i = i.saturating_add(2);
                } else {
                    i = i.saturating_add(1);
                }
                start = i;
            }
            b'\n' => {
                lines.push(&text[start..i]);
                i = i.saturating_add(1);
                start = i;
            }
            _ => {
                i = i.saturating_add(1);
            }
        }
    }
    if start <= bytes.len() {
        lines.push(&text[start..]);
    }
    lines
}
