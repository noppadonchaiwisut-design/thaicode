//! Exact UAX #29 Extended Grapheme Cluster iterator matching Python 3.15 UCD 17.0.0.

use alloc::vec::Vec;

use crate::ucd17_tables::{
    in_ranges, EXTENDED_PICTOGRAPHIC_RANGES, GRAPHEME_CONTROL_RANGES, GRAPHEME_EXTEND_RANGES,
    SPACING_MARK_RANGES,
};

#[inline]
pub fn is_regional_indicator(ch: char) -> bool {
    let cp = ch as u32;
    (0x1F1E6..=0x1F1FF).contains(&cp)
}

#[inline]
pub fn is_extended_pictographic(ch: char) -> bool {
    let cp = ch as u32;
    cp >= 0x00A9 && in_ranges(EXTENDED_PICTOGRAPHIC_RANGES, cp)
}

#[inline]
pub fn is_grapheme_extend(ch: char) -> bool {
    in_ranges(GRAPHEME_EXTEND_RANGES, ch as u32)
}

#[inline]
pub fn is_spacing_mark(ch: char) -> bool {
    in_ranges(SPACING_MARK_RANGES, ch as u32)
}

#[inline]
pub fn is_grapheme_control(ch: char) -> bool {
    in_ranges(GRAPHEME_CONTROL_RANGES, ch as u32)
}

/// Returns byte-offset spans `(start_byte, end_byte)` for each Extended Grapheme Cluster.
pub fn iter_grapheme_byte_spans(text: &str) -> Vec<(usize, usize)> {
    let chars: Vec<(usize, char)> = text.char_indices().collect();
    let n = chars.len();
    let mut out = Vec::new();
    let mut i = 0usize;

    let end_byte_at = |idx: usize| -> usize {
        if idx < n {
            chars[idx].0
        } else {
            text.len()
        }
    };

    while i < n {
        let start = chars[i].0;
        let ch = chars[i].1;
        if ch == '\r' {
            if let Some(&(_, '\n')) = chars.get(i.saturating_add(1)) {
                i = i.saturating_add(2);
            } else {
                i = i.saturating_add(1);
            }
            out.push((start, end_byte_at(i)));
            continue;
        }
        if ch == '\n' || is_grapheme_control(ch) {
            i = i.saturating_add(1);
            out.push((start, end_byte_at(i)));
            continue;
        }
        if is_regional_indicator(ch) {
            i = i.saturating_add(1);
            if let Some(&(_, c1)) = chars.get(i) {
                if is_regional_indicator(c1) {
                    i = i.saturating_add(1);
                }
            }
            while let Some(&(_, nxt)) = chars.get(i) {
                if is_grapheme_extend(nxt) || is_spacing_mark(nxt) || nxt == '\u{200D}' {
                    i = i.saturating_add(1);
                } else {
                    break;
                }
            }
            out.push((start, end_byte_at(i)));
            continue;
        }

        let mut gb11_ready = is_extended_pictographic(ch);
        i = i.saturating_add(1);
        while let Some(&(_, nxt)) = chars.get(i) {
            if nxt == '\r' || nxt == '\n' || is_grapheme_control(nxt) {
                break;
            }
            if is_grapheme_extend(nxt) {
                i = i.saturating_add(1);
                continue;
            }
            if is_spacing_mark(nxt) {
                gb11_ready = false;
                i = i.saturating_add(1);
                continue;
            }
            if nxt == '\u{200D}' {
                i = i.saturating_add(1);
                if gb11_ready {
                    if let Some(&(_, after_zwj)) = chars.get(i) {
                        if is_extended_pictographic(after_zwj) {
                            i = i.saturating_add(1);
                            gb11_ready = true;
                            continue;
                        }
                    }
                }
                gb11_ready = false;
                continue;
            }
            break;
        }
        out.push((start, end_byte_at(i)));
    }
    out
}

pub fn iter_graphemes(text: &str) -> Vec<&str> {
    iter_grapheme_byte_spans(text)
        .into_iter()
        .map(|(s, e)| &text[s..e])
        .collect()
}
