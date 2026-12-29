//! Visual display-width calculation and tab expansion matching `text_width.py` 100%.

use alloc::string::String;

use crate::ucd17_tables::{in_ranges, EAST_ASIAN_WIDE_RANGES, ZERO_WIDTH_RANGES};

pub const DEFAULT_TAB_WIDTH: usize = 4;

/// Configurable width policy (DR-V200-08).
pub trait CharWidthPolicy {
    fn char_width(&self, ch: char) -> usize;
}

/// Canonical ThaiCode v1.x/v2.0 UCD 17.0.0 character width policy:
/// - Categories `Mn`, `Me`, `Cf`, `Cc` -> `0`
/// - East Asian Width `W` or `F` -> `2`
/// - Everything else (including `U+0E33` SARA AM) -> `1`
#[derive(Debug, Clone, Copy, Default)]
pub struct ThaiCodeWidthPolicy;

impl CharWidthPolicy for ThaiCodeWidthPolicy {
    #[inline]
    fn char_width(&self, ch: char) -> usize {
        char_display_width(ch)
    }
}

#[inline]
pub fn char_display_width(ch: char) -> usize {
    let cp = ch as u32;
    if in_ranges(ZERO_WIDTH_RANGES, cp) {
        return 0;
    }
    if in_ranges(EAST_ASIAN_WIDE_RANGES, cp) {
        return 2;
    }
    1
}

#[inline]
pub fn advance_display_col(ch: char, current_display_col: usize, tab_width: usize) -> usize {
    let tw = tab_width.max(1);
    if ch == '\t' {
        let col0 = current_display_col.saturating_sub(1);
        let next_col0 = col0.checked_div(tw).unwrap_or(0).saturating_add(1).saturating_mul(tw);
        next_col0.saturating_add(1)
    } else {
        current_display_col.saturating_add(char_display_width(ch))
    }
}

pub fn text_display_width(text: &str, tab_width: usize, start_display_col: usize) -> usize {
    let mut col = start_display_col;
    for ch in text.chars() {
        col = advance_display_col(ch, col, tab_width);
    }
    col.saturating_sub(start_display_col)
}

pub fn expand_tabs_visual(line: &str, tab_width: usize) -> String {
    let tw = tab_width.max(1);
    let mut out = String::with_capacity(line.len());
    let mut display_col = 1usize;
    for ch in line.chars() {
        if ch == '\t' {
            let next_col = advance_display_col(ch, display_col, tw);
            let spaces = next_col.saturating_sub(display_col);
            for _ in 0..spaces {
                out.push(' ');
            }
            display_col = next_col;
        } else {
            out.push(ch);
            display_col = display_col.saturating_add(char_display_width(ch));
        }
    }
    out
}
