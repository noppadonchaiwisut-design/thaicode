#![no_main]
use libfuzzer_sys::fuzz_target;

fuzz_target!(|data: &[u8]| {
    if let Ok(src) = core::str::from_utf8(data) {
        let parsed = tc_syntax::parser::parse_source_collecting(src);
        let _ = tc_compiler::resolver::resolve_program(&parsed.arena);
    }
});
