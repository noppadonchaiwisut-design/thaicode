use tc_core::SourceSpan;
use tc_unicode::grapheme::iter_graphemes;
use tc_unicode::position::{ContentByteOffset, LineIndex, LspUtf16Col, strip_leading_bom};
use tc_unicode::security::{check_ntfs_segment, check_script_mixing, thai_skeleton, validate_registry_package_name};
use tc_unicode::width::{char_display_width, expand_tabs_visual, text_display_width, DEFAULT_TAB_WIDTH};
use tc_unicode::wtt::{validate_thai_identifier, validate_wtt2_strict, WTT_CP_MATRIX};

#[test]
fn wtt_matrix_exact_tallies_289() {
    let (mut x, mut a, mut s, mut c, mut r) = (0usize, 0, 0, 0, 0);
    for row in WTT_CP_MATRIX {
        for &cell in row {
            match cell {
                b'X' => x += 1,
                b'A' => a += 1,
                b'S' => s += 1,
                b'C' => c += 1,
                b'R' => r += 1,
                other => panic!("unexpected WTT op: {}", other as char),
            }
        }
    }
    assert_eq!((x, a, s, c, r), (17, 73, 29, 18, 152));
    assert_eq!(x + a + s + c + r, 289);
}

#[test]
fn wtt_pre_nfc_rejects_tone_before_below_vowel() {
    let sp = SourceSpan::point(1, 1, 1, 0);
    // ก + ้ (ccc=107) + ุ (ccc=103) MUST fail BEFORE NFC!
    let bad = "ก\u{0E49}\u{0E38}";
    assert_eq!(validate_thai_identifier(bad, sp).unwrap_err().code, "E102");
    assert_eq!(validate_wtt2_strict(bad, sp).unwrap_err().code, "E621");
    // Double SARA E -> E104 in lexer, E621 in strict
    assert_eq!(validate_thai_identifier("เเบบ", sp).unwrap_err().code, "E104");
    assert_eq!(validate_wtt2_strict("เเบบ", sp).unwrap_err().code, "E621");
    // Decomposed SARA AM -> E104 in lexer, E625 in strict
    assert_eq!(validate_thai_identifier("ก\u{0E4D}\u{0E32}", sp).unwrap_err().code, "E104");
    assert_eq!(validate_wtt2_strict("ก\u{0E4D}\u{0E32}", sp).unwrap_err().code, "E625");
    // Valid Thai with SARA AM + tone
    assert_eq!(validate_thai_identifier("น้ำ", sp).unwrap(), "น้ำ");
    assert_eq!(validate_wtt2_strict("น้ำ", sp).unwrap(), "น้ำ");
}

#[test]
fn width_sara_am_and_visual_tab_expansion() {
    assert_eq!(char_display_width('ก'), 1);
    assert_eq!(char_display_width('\u{0E33}'), 1); // SARA AM width 1
    assert_eq!(char_display_width('\u{0E34}'), 0); // Mn width 0
    assert_eq!(char_display_width('\u{0E49}'), 0); // tone mark width 0
    // "ให้" = ไ(1) + ห(1) + ้(0) = visual width 2 (3 code points)
    assert_eq!(text_display_width("ให้", DEFAULT_TAB_WIDTH, 1), 2);
    // Tab after "ให้" (display_col=3) expands by 2 spaces to display_col=5
    assert_eq!(expand_tabs_visual("ให้\tx", 4), "ให้  x");
}

#[test]
fn grapheme_clusters_flags_thai_emoji() {
    let g = iter_graphemes("🇹🇭น้ำ👨‍👩‍👧‍👦");
    assert_eq!(g, vec!["🇹🇭", "น้ำ", "👨‍👩‍👧‍👦"]);
}

#[test]
fn position_mapper_bom_crlf_thai_emoji_utf16() {
    let raw = "\u{FEFF}ให้ ก = \"😀น้ำ\"\r\nแสดง(ก)";
    let (content, shift) = strip_leading_bom(raw);
    assert_eq!(shift, 3);
    let li = LineIndex::new(raw);
    assert_eq!(li.line_count(), 2);
    // Locate "😀" in content
    let emoji_off = content.find('😀').unwrap() as u32;
    let (l0, u16_before) = li.offset_to_lsp_utf16(content, ContentByteOffset(emoji_off));
    assert_eq!(l0, 0);
    let after_emoji_off = emoji_off + ('😀'.len_utf8() as u32);
    let (_, u16_after) = li.offset_to_lsp_utf16(content, ContentByteOffset(after_emoji_off));
    // Astral emoji MUST consume 2 UTF-16 code units!
    assert_eq!(u16_after.0 - u16_before.0, 2);
    let roundtrip = li.lsp_utf16_to_offset(content, 0, LspUtf16Col(u16_after.0));
    assert_eq!(roundtrip.0, after_emoji_off);
}

#[test]
fn unicode_security_skeleton_ntfs_and_registry() {
    let sp = SourceSpan::point(1, 1, 1, 0);
    // Distinct active Thai consonants MUST NOT fold!
    assert_ne!(thai_skeleton("ด"), thai_skeleton("ต"));
    assert_ne!(thai_skeleton("พ"), thai_skeleton("ผ"));
    assert_ne!(thai_skeleton("ฝ"), thai_skeleton("ฟ"));
    assert_ne!(thai_skeleton("ฎ"), thai_skeleton("ฏ"));
    // Lao -> Thai skeleton collision detected
    assert_eq!(thai_skeleton("ກ"), thai_skeleton("ก"));
    // Thai + Lao script mixing -> E622
    assert_eq!(check_script_mixing("ไทยລາວ", false, sp).unwrap_err().code, "E622");
    // NTFS reserved device -> E624
    assert_eq!(check_ntfs_segment("CON.thc", sp).unwrap_err().code, "E624");
    assert_eq!(check_ntfs_segment("COM\u{00B9}", sp).unwrap_err().code, "E624");
    // Registry ASCII + @namespace
    assert!(validate_registry_package_name("@thai-std/vat_calc", sp).is_ok());
    assert_eq!(validate_registry_package_name("ไทย", sp).unwrap_err().code, "E780");
}
