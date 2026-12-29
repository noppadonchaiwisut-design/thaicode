use tc_syntax::cst::CstTree;
use tc_syntax::fmt::{format_source, EolPolicy, DEFAULT_MAX_WIDTH};
use tc_syntax::migrate::migrate_source;
use tc_syntax::parser::{parse_source, parse_source_collecting};

#[test]
fn cst_lossless_roundtrip_thai_and_comments() {
    let src = "// หมายเหตุ\r\nให้ น้ำ = \"สวัสดี\"\r\nแสดง(น้ำ)\r\n";
    let cst = CstTree::from_source(src);
    assert_eq!(cst.reconstruct(src), src);
}

#[test]
fn parser_rejects_chained_cmp_foreign_kw_and_attr_lvalue() {
    assert_eq!(parse_source("แสดง(1 < 2 < 3)\n").unwrap_err().code, "E204");
    assert_eq!(parse_source("def foo()\nจบ\n").unwrap_err().code, "E201");
    assert_eq!(parse_source("ถ้า จริง and เท็จ\nจบ\n").unwrap_err().code, "E201");
    assert_eq!(parse_source("ม.ค่า = 10\n").unwrap_err().code, "E205");
    assert_eq!(parse_source("# comment\n").unwrap_err().code, "E101");
    assert_eq!(parse_source("ให้ ก = ๑๐๐\n").unwrap_err().code, "E104");
}

#[test]
fn parser_collects_multiple_errors_for_lsp() {
    let src = "def f()\nจบ\nแสดง(1 < 2 < 3)\n";
    let out = parse_source_collecting(src);
    assert!(out.errors.len() >= 2);
}

#[test]
fn formatter_preserves_comments_idempotent_and_multi_eol() {
    let src = "// หัวไฟล์\rให้   ก=1+2\rนิยาม บวก(ข,ค)\r    คืนค่า ข+ค\rจบ\r";
    let res1 = format_source(src, DEFAULT_MAX_WIDTH, EolPolicy::Preserve).unwrap();
    assert_eq!(res1.eol, "\r");
    assert!(res1.formatted.contains("// หัวไฟล์"));
    // Idempotence: fmt(fmt(x)) == fmt(x)
    let res2 = format_source(&res1.formatted, DEFAULT_MAX_WIDTH, EolPolicy::Preserve).unwrap();
    assert_eq!(res1.formatted, res2.formatted);
    assert!(!res2.changed);
    // Mixed EOL -> E642
    assert_eq!(format_source("ให้ ก = 1\r\nให้ ข = 2\n", DEFAULT_MAX_WIDTH, EolPolicy::Preserve).unwrap_err().code, "E642");
}

#[test]
fn migrate_show_and_else_with_loop_guard() {
    let src = "ถ้า จริง\n    พิมพ์(1)\nมิฉะนั้น\n    พิมพ์(2)\nจบ\n";
    let res = migrate_source(src, 5).unwrap();
    assert!(res.changed);
    assert!(res.migrated.contains("แสดง(1)"));
    assert!(res.migrated.contains("ไม่งั้น"));
    assert!(parse_source(&res.migrated).is_ok());
}
