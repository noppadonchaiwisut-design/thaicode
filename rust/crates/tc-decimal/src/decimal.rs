//! General Decimal Arithmetic (GDA) `prec=28` engine matching `libmpdec` (Python `decimal`).

use alloc::format;
use alloc::string::String;
use core::cmp::Ordering;

use crate::biguint::BigDecInt;
use crate::{DECIMAL_EMAX, DECIMAL_EMIN, DECIMAL_PREC};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RoundingMode {
    HalfEven,
    HalfUp,
    HalfDown,
    Up,
    Down,
    Ceiling,
    Floor,
    Round05Up,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct SignalFlags {
    pub clamped: bool,
    pub division_by_zero: bool,
    pub inexact: bool,
    pub invalid_operation: bool,
    pub overflow: bool,
    pub rounded: bool,
    pub subnormal: bool,
    pub underflow: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct DecimalContext {
    pub prec: usize,
    pub emax: i32,
    pub emin: i32,
    pub rounding: RoundingMode,
    pub clamp: bool,
    pub flags: SignalFlags,
}

impl DecimalContext {
    pub const fn new(prec: usize, emax: i32, emin: i32, rounding: RoundingMode) -> Self {
        Self {
            prec,
            emax,
            emin,
            rounding,
            clamp: false,
            flags: SignalFlags {
                clamped: false,
                division_by_zero: false,
                inexact: false,
                invalid_operation: false,
                overflow: false,
                rounded: false,
                subnormal: false,
                underflow: false,
            },
        }
    }

    pub const fn gda_default() -> Self {
        Self::new(DECIMAL_PREC, DECIMAL_EMAX, DECIMAL_EMIN, RoundingMode::HalfEven)
    }

    pub const fn baht_default() -> Self {
        Self::new(DECIMAL_PREC, DECIMAL_EMAX, DECIMAL_EMIN, RoundingMode::HalfUp)
    }

    #[inline]
    pub const fn etiny(&self) -> i32 {
        self.emin.saturating_sub((self.prec as i32).saturating_sub(1))
    }

    #[inline]
    pub const fn etop(&self) -> i32 {
        self.emax.saturating_sub((self.prec as i32).saturating_sub(1))
    }
}

impl Default for DecimalContext {
    fn default() -> Self {
        Self::gda_default()
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DecimalKind {
    Finite {
        sign: bool,
        coeff: BigDecInt,
        exp: i32,
    },
    Inf {
        sign: bool,
    },
    QuietNaN,
    SignalingNaN,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Decimal {
    pub kind: DecimalKind,
}

impl Decimal {
    pub fn zero(sign: bool, exp: i32) -> Self {
        Self {
            kind: DecimalKind::Finite {
                sign,
                coeff: BigDecInt::zero(),
                exp,
            },
        }
    }

    pub fn from_i64(v: i64) -> Self {
        let sign = v < 0;
        let mag = v.unsigned_abs();
        Self {
            kind: DecimalKind::Finite {
                sign,
                coeff: BigDecInt::from_u64(mag),
                exp: 0,
            },
        }
    }

    pub fn from_i128(v: i128) -> Self {
        let sign = v < 0;
        let mag = v.unsigned_abs();
        Self {
            kind: DecimalKind::Finite {
                sign,
                coeff: BigDecInt::from_u128(mag),
                exp: 0,
            },
        }
    }

    pub fn satang_quantum() -> Self {
        Self {
            kind: DecimalKind::Finite {
                sign: false,
                coeff: BigDecInt::from_u64(1),
                exp: -2,
            },
        }
    }

    pub fn is_finite(&self) -> bool {
        matches!(self.kind, DecimalKind::Finite { .. })
    }

    pub fn is_zero(&self) -> bool {
        matches!(self.kind, DecimalKind::Finite { ref coeff, .. } if coeff.is_zero())
    }

    pub fn is_negative(&self) -> bool {
        match self.kind {
            DecimalKind::Finite { sign, .. } | DecimalKind::Inf { sign } => sign,
            _ => false,
        }
    }

    pub fn negate(&self) -> Self {
        match &self.kind {
            DecimalKind::Finite { sign, coeff, exp } => Self {
                kind: DecimalKind::Finite {
                    sign: !*sign,
                    coeff: coeff.clone(),
                    exp: *exp,
                },
            },
            DecimalKind::Inf { sign } => Self {
                kind: DecimalKind::Inf { sign: !*sign },
            },
            other => Self { kind: other.clone() },
        }
    }

    pub fn abs(&self) -> Self {
        match &self.kind {
            DecimalKind::Finite { coeff, exp, .. } => Self {
                kind: DecimalKind::Finite {
                    sign: false,
                    coeff: coeff.clone(),
                    exp: *exp,
                },
            },
            DecimalKind::Inf { .. } => Self {
                kind: DecimalKind::Inf { sign: false },
            },
            other => Self { kind: other.clone() },
        }
    }

    /// Parse standard GDA decimal string without context rounding (like Python `Decimal("...")`).
    pub fn parse_exact(input: &str) -> Option<Self> {
        let s = input.trim();
        if s.is_empty() {
            return None;
        }
        let (sign, rest) = if let Some(r) = s.strip_prefix('-') {
            (true, r)
        } else if let Some(r) = s.strip_prefix('+') {
            (false, r)
        } else {
            (false, s)
        };
        if rest.is_empty() {
            return None;
        }
        let lower = rest.to_ascii_lowercase();
        if lower == "inf" || lower == "infinity" {
            return Some(Self {
                kind: DecimalKind::Inf { sign },
            });
        }
        if lower == "nan" {
            return Some(Self {
                kind: DecimalKind::QuietNaN,
            });
        }
        if lower == "snan" {
            return Some(Self {
                kind: DecimalKind::SignalingNaN,
            });
        }

        let (mant_part, exp_part) = match rest.find(['e', 'E']) {
            Some(idx) => (&rest[..idx], Some(&rest[idx.saturating_add(1)..])),
            None => (rest, None),
        };
        let explicit_exp: i64 = match exp_part {
            None => 0,
            Some(ep) => {
                if ep.is_empty() {
                    return None;
                }
                ep.parse::<i64>().ok()?
            }
        };

        let (int_part, frac_part) = match mant_part.find('.') {
            Some(dot) => {
                let f = &mant_part[dot.saturating_add(1)..];
                if f.contains('.') {
                    return None;
                }
                (&mant_part[..dot], f)
            }
            None => (mant_part, ""),
        };
        if int_part.is_empty() && frac_part.is_empty() {
            return None;
        }
        if !int_part.bytes().all(|b| b.is_ascii_digit())
            || !frac_part.bytes().all(|b| b.is_ascii_digit())
        {
            return None;
        }

        let mut combined = String::with_capacity(int_part.len().saturating_add(frac_part.len()));
        combined.push_str(int_part);
        combined.push_str(frac_part);
        let coeff = BigDecInt::from_ascii_digits(&combined)?;
        let exp64 = explicit_exp.checked_sub(frac_part.len() as i64)?;
        let exp = i32::try_from(exp64).ok()?;
        Some(Self {
            kind: DecimalKind::Finite { sign, coeff, exp },
        })
    }

    /// Parse using GDA context (applies `prec` / `Emin` / `Emax` rounding).
    pub fn parse_with_context(input: &str, ctx: &mut DecimalContext) -> Self {
        match Self::parse_exact(input) {
            Some(d) => d.finalize(ctx),
            None => {
                ctx.flags.invalid_operation = true;
                Self {
                    kind: DecimalKind::QuietNaN,
                }
            }
        }
    }

    pub fn finalize(self, ctx: &mut DecimalContext) -> Self {
        match self.kind {
            DecimalKind::Finite { sign, coeff, exp } => {
                finalize_finite(sign, coeff, exp as i64, ctx)
            }
            DecimalKind::SignalingNaN => {
                ctx.flags.invalid_operation = true;
                Self {
                    kind: DecimalKind::QuietNaN,
                }
            }
            other => Self { kind: other },
        }
    }

    /// GDA `adjusted_exponent = exp + digits - 1`.
    pub fn adjusted_exponent(&self) -> Option<i64> {
        match &self.kind {
            DecimalKind::Finite { coeff, exp, .. } => {
                let d = coeff.digit_count() as i64;
                Some((*exp as i64).saturating_add(d.saturating_sub(1)))
            }
            _ => None,
        }
    }

    /// Numeric comparison (`-0 == +0`). Returns `None` for `NaN`.
    pub fn compare_numeric(&self, other: &Self) -> Option<Ordering> {
        match (&self.kind, &other.kind) {
            (DecimalKind::QuietNaN | DecimalKind::SignalingNaN, _)
            | (_, DecimalKind::QuietNaN | DecimalKind::SignalingNaN) => None,
            (DecimalKind::Inf { sign: s1 }, DecimalKind::Inf { sign: s2 }) => {
                Some(match (*s1, *s2) {
                    (true, false) => Ordering::Less,
                    (false, true) => Ordering::Greater,
                    _ => Ordering::Equal,
                })
            }
            (DecimalKind::Inf { sign }, _) => {
                Some(if *sign { Ordering::Less } else { Ordering::Greater })
            }
            (_, DecimalKind::Inf { sign }) => {
                Some(if *sign { Ordering::Greater } else { Ordering::Less })
            }
            (
                DecimalKind::Finite { sign: s1, coeff: c1, exp: e1 },
                DecimalKind::Finite { sign: s2, coeff: c2, exp: e2 },
            ) => {
                if c1.is_zero() && c2.is_zero() {
                    return Some(Ordering::Equal);
                }
                if c1.is_zero() {
                    return Some(if *s2 { Ordering::Greater } else { Ordering::Less });
                }
                if c2.is_zero() {
                    return Some(if *s1 { Ordering::Less } else { Ordering::Greater });
                }
                if s1 != s2 {
                    return Some(if *s1 { Ordering::Less } else { Ordering::Greater });
                }
                let mag_ord = compare_finite_mag(c1, *e1, c2, *e2);
                Some(if *s1 { mag_ord.reverse() } else { mag_ord })
            }
        }
    }

    /// GDA `compare_total()` where `-0 < +0` and different exponents are ordered by quantum.
    pub fn compare_total(&self, other: &Self) -> Ordering {
        let rank = |d: &Self| -> (u8, i32) {
            match &d.kind {
                DecimalKind::Inf { sign: true } => (1, 0),
                DecimalKind::Finite { sign: true, .. } => (2, 0),
                DecimalKind::Finite { sign: false, .. } => (3, 0),
                DecimalKind::Inf { sign: false } => (4, 0),
                DecimalKind::SignalingNaN => (5, 0),
                DecimalKind::QuietNaN => (6, 0),
            }
        };
        let r1 = rank(self);
        let r2 = rank(other);
        if r1 != r2 {
            return r1.cmp(&r2);
        }
        match (&self.kind, &other.kind) {
            (
                DecimalKind::Finite { sign, coeff: c1, exp: e1 },
                DecimalKind::Finite { coeff: c2, exp: e2, .. },
            ) => {
                let mag_ord = if c1.is_zero() && c2.is_zero() {
                    Ordering::Equal
                } else {
                    compare_finite_mag(c1, *e1, c2, *e2)
                };
                if mag_ord != Ordering::Equal {
                    return if *sign { mag_ord.reverse() } else { mag_ord };
                }
                if *sign {
                    e2.cmp(e1)
                } else {
                    e1.cmp(e2)
                }
            }
            _ => Ordering::Equal,
        }
    }

    pub fn add(&self, other: &Self, ctx: &mut DecimalContext) -> Self {
        if let Some(sp) = handle_special_add(self, other, ctx) {
            return sp;
        }
        let (
            DecimalKind::Finite { sign: s1, coeff: c1, exp: e1 },
            DecimalKind::Finite { sign: s2, coeff: c2, exp: e2 },
        ) = (&self.kind, &other.kind)
        else {
            unreachable!()
        };

        // Fast exact exponent alignment with clamping for huge exponent gap
        let (mut a_s, mut a_c, mut a_e) = (*s1, c1.clone(), *e1 as i64);
        let (mut b_s, mut b_c, mut b_e) = (*s2, c2.clone(), *e2 as i64);
        if a_e < b_e {
            core::mem::swap(&mut a_s, &mut b_s);
            core::mem::swap(&mut a_c, &mut b_c);
            core::mem::swap(&mut a_e, &mut b_e);
        }

        // If both zero: sign is negative iff both negative (or ROUND_FLOOR and opposite signs)
        if a_c.is_zero() && b_c.is_zero() {
            let z_sign = if a_s == b_s {
                a_s
            } else {
                ctx.rounding == RoundingMode::Floor
            };
            return finalize_finite(z_sign, BigDecInt::zero(), b_e, ctx);
        }

        let diff = a_e.saturating_sub(b_e);
        let max_shift = (ctx.prec.saturating_add(b_c.digit_count()).saturating_add(4)) as i64;
        if diff > max_shift && !a_c.is_zero() {
            // b is tiny relative to a: replace b with sticky 1 at (a_e - prec - 3)
            let sticky_exp = a_e.saturating_sub((ctx.prec as i64).saturating_add(3));
            let a_shifted = a_c.mul_pow10(a_e.saturating_sub(sticky_exp) as usize);
            let b_sticky = if b_c.is_zero() {
                BigDecInt::zero()
            } else {
                BigDecInt::from_u64(1)
            };
            return combine_aligned(a_s, a_shifted, b_s, b_sticky, sticky_exp, ctx);
        }

        let a_shifted = a_c.mul_pow10(diff as usize);
        combine_aligned(a_s, a_shifted, b_s, b_c, b_e, ctx)
    }

    pub fn sub(&self, other: &Self, ctx: &mut DecimalContext) -> Self {
        let neg_other = match &other.kind {
            DecimalKind::QuietNaN | DecimalKind::SignalingNaN => other.clone(),
            _ => other.negate(),
        };
        self.add(&neg_other, ctx)
    }

    pub fn mul(&self, other: &Self, ctx: &mut DecimalContext) -> Self {
        match (&self.kind, &other.kind) {
            (DecimalKind::SignalingNaN, _) | (_, DecimalKind::SignalingNaN) => {
                ctx.flags.invalid_operation = true;
                return Self { kind: DecimalKind::QuietNaN };
            }
            (DecimalKind::QuietNaN, _) | (_, DecimalKind::QuietNaN) => {
                return Self { kind: DecimalKind::QuietNaN };
            }
            (DecimalKind::Inf { sign: s1 }, DecimalKind::Inf { sign: s2 }) => {
                return Self { kind: DecimalKind::Inf { sign: s1 ^ s2 } };
            }
            (DecimalKind::Inf { sign: s1 }, DecimalKind::Finite { sign: s2, coeff, .. })
            | (DecimalKind::Finite { sign: s2, coeff, .. }, DecimalKind::Inf { sign: s1 }) => {
                if coeff.is_zero() {
                    ctx.flags.invalid_operation = true;
                    return Self { kind: DecimalKind::QuietNaN };
                }
                return Self { kind: DecimalKind::Inf { sign: s1 ^ s2 } };
            }
            (
                DecimalKind::Finite { sign: s1, coeff: c1, exp: e1 },
                DecimalKind::Finite { sign: s2, coeff: c2, exp: e2 },
            ) => {
                let sign = s1 ^ s2;
                let prod = c1.mul(c2);
                let exp = (*e1 as i64).saturating_add(*e2 as i64);
                finalize_finite(sign, prod, exp, ctx)
            }
        }
    }

    pub fn div(&self, other: &Self, ctx: &mut DecimalContext) -> Self {
        match (&self.kind, &other.kind) {
            (DecimalKind::SignalingNaN, _) | (_, DecimalKind::SignalingNaN) => {
                ctx.flags.invalid_operation = true;
                return Self { kind: DecimalKind::QuietNaN };
            }
            (DecimalKind::QuietNaN, _) | (_, DecimalKind::QuietNaN) => {
                return Self { kind: DecimalKind::QuietNaN };
            }
            (DecimalKind::Inf { .. }, DecimalKind::Inf { .. }) => {
                ctx.flags.invalid_operation = true;
                return Self { kind: DecimalKind::QuietNaN };
            }
            (DecimalKind::Inf { sign: s1 }, DecimalKind::Finite { sign: s2, .. }) => {
                return Self { kind: DecimalKind::Inf { sign: s1 ^ s2 } };
            }
            (DecimalKind::Finite { sign: s1, .. }, DecimalKind::Inf { sign: s2 }) => {
                return Self::zero(s1 ^ s2, 0);
            }
            (
                DecimalKind::Finite { sign: s1, coeff: c1, exp: e1 },
                DecimalKind::Finite { sign: s2, coeff: c2, exp: e2 },
            ) => {
                let sign = s1 ^ s2;
                if c2.is_zero() {
                    if c1.is_zero() {
                        ctx.flags.invalid_operation = true;
                        return Self { kind: DecimalKind::QuietNaN };
                    }
                    ctx.flags.division_by_zero = true;
                    return Self { kind: DecimalKind::Inf { sign } };
                }
                let ideal_exp = (*e1 as i64).saturating_sub(*e2 as i64);
                if c1.is_zero() {
                    return finalize_finite(sign, BigDecInt::zero(), ideal_exp, ctx);
                }

                // Scale dividend so quotient has at least `prec + 1` digits (or stops early when exact)
                let d1 = c1.digit_count() as i64;
                let d2 = c2.digit_count() as i64;
                // Desired extra precision digits
                let mut shift = (ctx.prec as i64).saturating_add(2).saturating_add(d2.saturating_sub(d1));
                if shift < 0 {
                    shift = 0;
                }
                let scaled_num = c1.mul_pow10(shift as usize);
                let (mut q, rem) = scaled_num.div_rem(c2);
                let mut q_exp = ideal_exp.saturating_sub(shift);

                if rem.is_zero() {
                    // Exact quotient: trim trailing zeros back toward ideal_exp
                    while q_exp < ideal_exp && q.last_decimal_digit() == 0 && !q.is_zero() {
                        let (nq, _, _) = q.div_pow10_with_round_info(1);
                        q = nq;
                        q_exp = q_exp.saturating_add(1);
                    }
                    return finalize_finite(sign, q, q_exp, ctx);
                }

                // Non-zero remainder: append sticky digit 1 (single-rounding without double rounding!)
                let q_sticky = q.mul_pow10(1).add_u32(1);
                finalize_finite(sign, q_sticky, q_exp.saturating_sub(1), ctx)
            }
        }
    }

    /// GDA integer division `//` (raises `InvalidOperation` if integer quotient exceeds `prec` digits).
    pub fn div_int(&self, other: &Self, ctx: &mut DecimalContext) -> Self {
        let Some((q, _rem, q_sign, _rem_sign, _rem_exp)) = div_int_rem_core(self, other, ctx) else {
            return Self { kind: DecimalKind::QuietNaN };
        };
        if q.digit_count() > ctx.prec {
            ctx.flags.invalid_operation = true;
            return Self { kind: DecimalKind::QuietNaN };
        }
        Self {
            kind: DecimalKind::Finite {
                sign: q_sign,
                coeff: q,
                exp: 0,
            },
        }
    }

    /// GDA remainder `%` (raises `InvalidOperation` if integer quotient exceeds `prec` digits).
    pub fn rem(&self, other: &Self, ctx: &mut DecimalContext) -> Self {
        let Some((q, rem, _q_sign, rem_sign, rem_exp)) = div_int_rem_core(self, other, ctx) else {
            return Self { kind: DecimalKind::QuietNaN };
        };
        if q.digit_count() > ctx.prec {
            ctx.flags.invalid_operation = true;
            return Self { kind: DecimalKind::QuietNaN };
        }
        finalize_finite(rem_sign, rem, rem_exp, ctx)
    }

    /// GDA `quantize(quantum, ctx)` (raises `InvalidOperation` if result exceeds `prec` digits).
    pub fn quantize(&self, quantum: &Self, ctx: &mut DecimalContext) -> Self {
        match (&self.kind, &quantum.kind) {
            (DecimalKind::SignalingNaN, _) | (_, DecimalKind::SignalingNaN) => {
                ctx.flags.invalid_operation = true;
                Self { kind: DecimalKind::QuietNaN }
            }
            (DecimalKind::QuietNaN, _) | (_, DecimalKind::QuietNaN) => {
                Self { kind: DecimalKind::QuietNaN }
            }
            (DecimalKind::Inf { sign }, DecimalKind::Inf { .. }) => {
                Self { kind: DecimalKind::Inf { sign: *sign } }
            }
            (DecimalKind::Inf { .. }, _) | (_, DecimalKind::Inf { .. }) => {
                ctx.flags.invalid_operation = true;
                Self { kind: DecimalKind::QuietNaN }
            }
            (
                DecimalKind::Finite { sign, coeff, exp },
                DecimalKind::Finite { exp: target_exp, .. },
            ) => {
                if *target_exp < ctx.etiny() || *target_exp > ctx.emax {
                    ctx.flags.invalid_operation = true;
                    return Self { kind: DecimalKind::QuietNaN };
                }
                let cur_exp = *exp as i64;
                let tgt = *target_exp as i64;
                let new_coeff = if cur_exp == tgt {
                    coeff.clone()
                } else if cur_exp > tgt {
                    let shift = cur_exp.saturating_sub(tgt) as usize;
                    if !coeff.is_zero() && coeff.digit_count().saturating_add(shift) > ctx.prec {
                        ctx.flags.invalid_operation = true;
                        return Self { kind: DecimalKind::QuietNaN };
                    }
                    coeff.mul_pow10(shift)
                } else {
                    let shift = tgt.saturating_sub(cur_exp) as usize;
                    let (q, first_d, tail) = coeff.div_pow10_with_round_info(shift);
                    let inexact = first_d != 0 || tail;
                    ctx.flags.rounded = true;
                    if inexact {
                        ctx.flags.inexact = true;
                    }
                    if should_round_up(*sign, &q, first_d, tail, ctx.rounding) {
                        q.add_u32(1)
                    } else {
                        q
                    }
                };
                if new_coeff.digit_count() > ctx.prec {
                    ctx.flags.invalid_operation = true;
                    return Self { kind: DecimalKind::QuietNaN };
                }
                Self {
                    kind: DecimalKind::Finite {
                        sign: *sign,
                        coeff: new_coeff,
                        exp: *target_exp,
                    },
                }
            }
        }
    }

    /// GDA canonical `str()` (`capitals=1`: scientific `E` iff `exp > 0 || adjusted_exp < -6`).
    pub fn to_sci_string(&self) -> String {
        match &self.kind {
            DecimalKind::QuietNaN => String::from("NaN"),
            DecimalKind::SignalingNaN => String::from("sNaN"),
            DecimalKind::Inf { sign } => {
                if *sign { String::from("-Infinity") } else { String::from("Infinity") }
            }
            DecimalKind::Finite { sign, coeff, exp } => {
                let digits = coeff.to_decimal_string();
                let dlen = digits.len() as i64;
                let exp64 = *exp as i64;
                let adj = exp64.saturating_add(dlen.saturating_sub(1));
                let prefix = if *sign { "-" } else { "" };

                if exp64 <= 0 && adj >= -6 {
                    // Fixed-point form
                    if exp64 == 0 {
                        return format!("{}{}", prefix, digits);
                    }
                    let frac_len = exp64.unsigned_abs() as usize;
                    if frac_len < digits.len() {
                        let split = digits.len().saturating_sub(frac_len);
                        format!("{}{}.{}", prefix, &digits[..split], &digits[split..])
                    } else {
                        let zeros = frac_len.saturating_sub(digits.len());
                        let mut out = String::with_capacity(digits.len().saturating_add(zeros).saturating_add(4));
                        out.push_str(prefix);
                        out.push_str("0.");
                        for _ in 0..zeros {
                            out.push('0');
                        }
                        out.push_str(&digits);
                        out
                    }
                } else {
                    // Scientific notation with uppercase 'E'
                    let exp_sign = if adj >= 0 { '+' } else { '-' };
                    let abs_adj = adj.unsigned_abs();
                    if digits.len() == 1 {
                        format!("{}{}E{}{}", prefix, digits, exp_sign, abs_adj)
                    } else {
                        format!("{}{}.{}E{}{}", prefix, &digits[..1], &digits[1..], exp_sign, abs_adj)
                    }
                }
            }
        }
    }

    /// Fixed-point string matching Python `mod_baht._format_decimal` (`format(d, "f")`, `-0 -> +0`).
    pub fn to_fixed_baht_string(&self) -> String {
        match &self.kind {
            DecimalKind::Finite { sign, coeff, exp } => {
                let eff_sign = if coeff.is_zero() { false } else { *sign };
                let digits = coeff.to_decimal_string();
                let prefix = if eff_sign { "-" } else { "" };
                if *exp == 0 {
                    format!("{}{}", prefix, digits)
                } else if *exp > 0 {
                    let zeros = *exp as usize;
                    let mut out = String::with_capacity(digits.len().saturating_add(zeros).saturating_add(1));
                    out.push_str(prefix);
                    out.push_str(&digits);
                    for _ in 0..zeros {
                        out.push('0');
                    }
                    out
                } else {
                    let frac_len = exp.unsigned_abs() as usize;
                    if frac_len < digits.len() {
                        let split = digits.len().saturating_sub(frac_len);
                        format!("{}{}.{}", prefix, &digits[..split], &digits[split..])
                    } else {
                        let zeros = frac_len.saturating_sub(digits.len());
                        let mut out = String::with_capacity(digits.len().saturating_add(zeros).saturating_add(4));
                        out.push_str(prefix);
                        out.push_str("0.");
                        for _ in 0..zeros {
                            out.push('0');
                        }
                        out.push_str(&digits);
                        out
                    }
                }
            }
            _ => self.to_sci_string(),
        }
    }
}

fn compare_finite_mag(c1: &BigDecInt, e1: i32, c2: &BigDecInt, e2: i32) -> Ordering {
    let a1 = (e1 as i64).saturating_add(c1.digit_count() as i64).saturating_sub(1);
    let a2 = (e2 as i64).saturating_add(c2.digit_count() as i64).saturating_sub(1);
    if a1 != a2 {
        return a1.cmp(&a2);
    }
    if e1 == e2 {
        c1.cmp(c2)
    } else if e1 > e2 {
        let diff = (e1 as i64).saturating_sub(e2 as i64) as usize;
        c1.mul_pow10(diff).cmp(c2)
    } else {
        let diff = (e2 as i64).saturating_sub(e1 as i64) as usize;
        c1.cmp(&c2.mul_pow10(diff))
    }
}

fn combine_aligned(
    a_s: bool,
    a_c: BigDecInt,
    b_s: bool,
    b_c: BigDecInt,
    exp: i64,
    ctx: &mut DecimalContext,
) -> Decimal {
    if a_s == b_s {
        let sum = a_c.add(&b_c);
        finalize_finite(a_s, sum, exp, ctx)
    } else {
        match a_c.cmp(&b_c) {
            Ordering::Equal => {
                let z_sign = ctx.rounding == RoundingMode::Floor;
                finalize_finite(z_sign, BigDecInt::zero(), exp, ctx)
            }
            Ordering::Greater => finalize_finite(a_s, a_c.sub(&b_c), exp, ctx),
            Ordering::Less => finalize_finite(b_s, b_c.sub(&a_c), exp, ctx),
        }
    }
}

fn handle_special_add(a: &Decimal, b: &Decimal, ctx: &mut DecimalContext) -> Option<Decimal> {
    match (&a.kind, &b.kind) {
        (DecimalKind::SignalingNaN, _) | (_, DecimalKind::SignalingNaN) => {
            ctx.flags.invalid_operation = true;
            Some(Decimal { kind: DecimalKind::QuietNaN })
        }
        (DecimalKind::QuietNaN, _) | (_, DecimalKind::QuietNaN) => {
            Some(Decimal { kind: DecimalKind::QuietNaN })
        }
        (DecimalKind::Inf { sign: s1 }, DecimalKind::Inf { sign: s2 }) => {
            if s1 != s2 {
                ctx.flags.invalid_operation = true;
                Some(Decimal { kind: DecimalKind::QuietNaN })
            } else {
                Some(Decimal { kind: DecimalKind::Inf { sign: *s1 } })
            }
        }
        (DecimalKind::Inf { sign }, _) | (_, DecimalKind::Inf { sign }) => {
            Some(Decimal { kind: DecimalKind::Inf { sign: *sign } })
        }
        _ => None,
    }
}

fn div_int_rem_core(
    a: &Decimal,
    b: &Decimal,
    ctx: &mut DecimalContext,
) -> Option<(BigDecInt, BigDecInt, bool, bool, i64)> {
    match (&a.kind, &b.kind) {
        (
            DecimalKind::Finite { sign: s1, coeff: c1, exp: e1 },
            DecimalKind::Finite { sign: s2, coeff: c2, exp: e2 },
        ) => {
            if c2.is_zero() {
                ctx.flags.invalid_operation = true;
                return None;
            }
            let q_sign = s1 ^ s2;
            let rem_sign = *s1;
            let min_exp = (*e1).min(*e2) as i64;
            if c1.is_zero() {
                return Some((BigDecInt::zero(), BigDecInt::zero(), q_sign, rem_sign, min_exp));
            }
            let a_adj = (*e1 as i64).saturating_add(c1.digit_count() as i64).saturating_sub(1);
            let b_adj = (*e2 as i64).saturating_add(c2.digit_count() as i64).saturating_sub(1);
            if a_adj.saturating_sub(b_adj) > ctx.prec as i64 {
                ctx.flags.invalid_operation = true;
                return None;
            }
            let (a_scaled, b_scaled) = if *e1 >= *e2 {
                (c1.mul_pow10((*e1 as i64).saturating_sub(*e2 as i64) as usize), c2.clone())
            } else {
                (c1.clone(), c2.mul_pow10((*e2 as i64).saturating_sub(*e1 as i64) as usize))
            };
            let (q, rem) = a_scaled.div_rem(&b_scaled);
            Some((q, rem, q_sign, rem_sign, min_exp))
        }
        _ => {
            ctx.flags.invalid_operation = true;
            None
        }
    }
}

fn should_round_up(
    sign: bool,
    kept: &BigDecInt,
    first_dropped: u8,
    tail_nonzero: bool,
    mode: RoundingMode,
) -> bool {
    let any_dropped = first_dropped != 0 || tail_nonzero;
    if !any_dropped {
        return false;
    }
    match mode {
        RoundingMode::Down => false,
        RoundingMode::Up => true,
        RoundingMode::Ceiling => !sign,
        RoundingMode::Floor => sign,
        RoundingMode::HalfUp => first_dropped >= 5,
        RoundingMode::HalfDown => first_dropped > 5 || (first_dropped == 5 && tail_nonzero),
        RoundingMode::HalfEven => {
            first_dropped > 5 || (first_dropped == 5 && (tail_nonzero || !kept.is_even()))
        }
        RoundingMode::Round05Up => {
            let ld = kept.last_decimal_digit();
            ld == 0 || ld == 5
        }
    }
}

fn finalize_finite(
    sign: bool,
    mut coeff: BigDecInt,
    mut exp: i64,
    ctx: &mut DecimalContext,
) -> Decimal {
    let etiny = ctx.etiny() as i64;
    let etop = ctx.etop() as i64;
    let emin = ctx.emin as i64;
    let emax = ctx.emax as i64;

    if coeff.is_zero() {
        if exp < etiny {
            exp = etiny;
            ctx.flags.clamped = true;
        } else if ctx.clamp && exp > etop {
            exp = etop;
            ctx.flags.clamped = true;
        } else if exp > emax {
            exp = emax;
            ctx.flags.clamped = true;
        }
        return Decimal::zero(sign, exp as i32);
    }

    let mut digits = coeff.digit_count();
    let mut drop: usize = 0;

    if digits > ctx.prec {
        drop = digits.saturating_sub(ctx.prec);
    }
    let after_exp = exp.saturating_add(drop as i64);
    let subnormal_before = exp.saturating_add((digits as i64).saturating_sub(1)) < emin;
    if after_exp < etiny {
        let extra = etiny.saturating_sub(after_exp) as usize;
        drop = drop.saturating_add(extra);
    }

    if drop > 0 {
        let (mut q, first_d, tail) = coeff.div_pow10_with_round_info(drop);
        let inexact = first_d != 0 || tail;
        ctx.flags.rounded = true;
        if inexact {
            ctx.flags.inexact = true;
        }
        if subnormal_before {
            ctx.flags.subnormal = true;
            if inexact {
                ctx.flags.underflow = true;
            }
        }
        if should_round_up(sign, &q, first_d, tail, ctx.rounding) {
            q = q.add_u32(1);
            if q.digit_count() > ctx.prec {
                // Carry pushed 999..9 -> 1000..0: drop one zero
                let (nq, _, _) = q.div_pow10_with_round_info(1);
                q = nq;
                exp = exp.saturating_add(1);
            }
        }
        coeff = q;
        exp = exp.saturating_add(drop as i64);
        digits = coeff.digit_count();
    } else if subnormal_before {
        ctx.flags.subnormal = true;
    }

    if coeff.is_zero() {
        if exp < etiny {
            exp = etiny;
            ctx.flags.clamped = true;
        }
        return Decimal::zero(sign, exp as i32);
    }

    let adj = exp.saturating_add((digits as i64).saturating_sub(1));
    if adj > emax {
        ctx.flags.overflow = true;
        ctx.flags.inexact = true;
        ctx.flags.rounded = true;
        let to_inf = match ctx.rounding {
            RoundingMode::Down => false,
            RoundingMode::Ceiling => !sign,
            RoundingMode::Floor => sign,
            _ => true,
        };
        if to_inf {
            return Decimal {
                kind: DecimalKind::Inf { sign },
            };
        }
        // Largest finite number with `prec` 9s at `etop`
        let mut nines = String::with_capacity(ctx.prec);
        for _ in 0..ctx.prec {
            nines.push('9');
        }
        let max_coeff = BigDecInt::from_ascii_digits(&nines).unwrap_or_else(BigDecInt::zero);
        return Decimal {
            kind: DecimalKind::Finite {
                sign,
                coeff: max_coeff,
                exp: etop as i32,
            },
        };
    }

    if ctx.clamp && exp > etop {
        let shift = exp.saturating_sub(etop) as usize;
        if digits.saturating_add(shift) <= ctx.prec {
            coeff = coeff.mul_pow10(shift);
            exp = etop;
            ctx.flags.clamped = true;
        }
    }

    Decimal {
        kind: DecimalKind::Finite {
            sign,
            coeff,
            exp: exp as i32,
        },
    }
}
