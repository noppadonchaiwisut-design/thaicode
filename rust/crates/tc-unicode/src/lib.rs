//! `tc-unicode` — Thai Unicode WTT 2.0 (pre-NFC), UCD 17.0.0 Display Width,
//! UAX #29 Grapheme Clusters, Multi-Coordinate `PositionMapper`, and Security Checks.

#![no_std]
#![forbid(unsafe_code)]

extern crate alloc;

pub mod grapheme;
pub mod position;
pub mod security;
pub mod ucd17_tables;
pub mod width;
pub mod wtt;

pub const UNICODE_VERSION: &str = ucd17_tables::GENERATED_UCD_VERSION;

pub fn normalize_nfc(s: &str) -> alloc::string::String {
    use unicode_normalization::UnicodeNormalization;
    if s.is_ascii() {
        alloc::string::String::from(s)
    } else {
        s.nfc().collect()
    }
}

// Compile-time check that pinned core version matches generated UCD tables.
const _: () = {
    let a = tc_core::UNICODE_PINNED_VERSION.as_bytes();
    let b = ucd17_tables::GENERATED_UCD_VERSION.as_bytes();
    assert!(a.len() == b.len());
    let mut i = 0;
    while i < a.len() {
        assert!(a[i] == b[i]);
        i = i.saturating_add(1);
    }
};
