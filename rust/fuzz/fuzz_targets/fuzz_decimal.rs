#![no_main]
use libfuzzer_sys::fuzz_target;

fuzz_target!(|data: &[u8]| {
    if let Ok(s) = core::str::from_utf8(data) {
        if let Ok(a) = tc_decimal::Decimal::parse(s) {
            let _ = a.add(&a);
            let _ = a.mul(&a);
            let _ = tc_decimal::baht::decimal_sort_key(s);
        }
    }
});
