use core::cmp::Ordering;
use tc_core::SourceSpan;
use tc_decimal::baht::{baht_round, baht_split, baht_vat, decimal_sort_key, parse_baht_str};
use tc_decimal::{Decimal, DecimalContext, RoundingMode};

#[test]
fn gda_prec28_and_signed_zero_rules() {
    let mut ctx = DecimalContext::gda_default();
    let a = Decimal::parse_exact("0.1").unwrap();
    let b = Decimal::parse_exact("0.2").unwrap();
    let c = a.add(&b, &mut ctx);
    assert_eq!(c.to_sci_string(), "0.3");

    // compare_total: -0 < +0
    let neg_z = Decimal::parse_exact("-0").unwrap();
    let pos_z = Decimal::parse_exact("0").unwrap();
    assert_eq!(neg_z.compare_numeric(&pos_z), Some(Ordering::Equal));
    assert_eq!(neg_z.compare_total(&pos_z), Ordering::Less);

    // ROUND_FLOOR: 1 - 1 = -0
    let mut fctx = DecimalContext::gda_default();
    fctx.rounding = RoundingMode::Floor;
    let one = Decimal::parse_exact("1").unwrap();
    let diff = one.sub(&one, &mut fctx);
    assert_eq!(diff.to_sci_string(), "-0");
}

#[test]
fn gda_rounding_modes_including_round05up() {
    // 2.5 -> HalfEven = 2, HalfUp = 3
    let d = Decimal::parse_exact("2.5").unwrap();
    let q = Decimal::parse_exact("1").unwrap();
    let mut ctx_even = DecimalContext::gda_default();
    ctx_even.rounding = RoundingMode::HalfEven;
    assert_eq!(d.quantize(&q, &mut ctx_even).to_sci_string(), "2");

    let mut ctx_up = DecimalContext::gda_default();
    ctx_up.rounding = RoundingMode::HalfUp;
    assert_eq!(d.quantize(&q, &mut ctx_up).to_sci_string(), "3");

    // ROUND_05UP: 1.01 -> 1.1 (last kept digit is 0 -> round up!), 1.11 -> 1.1 (last kept digit is 1 -> down)
    let mut ctx_05 = DecimalContext::gda_default();
    ctx_05.rounding = RoundingMode::Round05Up;
    let q1 = Decimal::parse_exact("0.1").unwrap();
    assert_eq!(Decimal::parse_exact("1.01").unwrap().quantize(&q1, &mut ctx_05).to_sci_string(), "1.1");
    assert_eq!(Decimal::parse_exact("1.11").unwrap().quantize(&q1, &mut ctx_05).to_sci_string(), "1.1");
    assert_eq!(Decimal::parse_exact("1.51").unwrap().quantize(&q1, &mut ctx_05).to_sci_string(), "1.6");
}

#[test]
fn gda_div_int_rem_quantize_overflow_prec28() {
    let mut ctx = DecimalContext::gda_default();
    let huge = Decimal::parse_exact("1E+30").unwrap();
    let one = Decimal::parse_exact("1").unwrap();
    let r1 = huge.div_int(&one, &mut ctx);
    assert!(ctx.flags.invalid_operation);
    assert_eq!(r1.to_sci_string(), "NaN");

    let mut ctx2 = DecimalContext::gda_default();
    let r2 = huge.quantize(&one, &mut ctx2);
    assert!(ctx2.flags.invalid_operation);
    assert_eq!(r2.to_sci_string(), "NaN");
}

#[test]
fn baht_vat_split_and_sort_key_parity() {
    let sp = SourceSpan::point(1, 1, 1, 0);
    let price = parse_baht_str("๒๕๖.๕๐", false, "เงินบาท", sp).unwrap();
    assert_eq!(baht_round(&price, true, RoundingMode::HalfUp, sp).unwrap(), "256.50");

    let rate = parse_baht_str("7", false, "คำนวณภาษี_VAT", sp).unwrap();
    let (sub, vat, tot) = baht_vat(&price, &rate, false, RoundingMode::HalfUp, sp).unwrap();
    assert_eq!((sub.as_str(), vat.as_str(), tot.as_str()), ("256.50", "17.96", "274.46"));

    let tot_d = parse_baht_str(&tot, false, "แบ่งเงินบาท", sp).unwrap();
    let shares = baht_split(&tot_d, 3, RoundingMode::HalfUp, sp).unwrap();
    assert_eq!(shares, vec!["91.49", "91.49", "91.48"]);

    // Sort key strict ordering: -10.00 < -2.00 < 0.00 < 2.00 < 10.00
    let keys: Vec<Vec<u8>> = ["-10.00", "-2.00", "0.00", "2.00", "10.00"]
        .iter()
        .map(|s| decimal_sort_key(s).unwrap())
        .collect();
    for w in keys.windows(2) {
        assert!(w[0] < w[1]);
    }
}
