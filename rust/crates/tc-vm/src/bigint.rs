//! Pure-Rust arbitrary-precision signed integer (`MAX_INT_BITS = 32_768`) with
//! Python-compatible floored division/modulo and anti-DoS exponentiation guards.

use alloc::string::String;
use alloc::vec;
use alloc::vec::Vec;
use core::cmp::Ordering;

/// Little-endian base-2^32 magnitude + sign (`false` = non-negative, `true` = negative).
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct SignedBigInt {
    pub neg: bool,
    pub limbs: Vec<u32>,
}

impl SignedBigInt {
    pub fn zero() -> Self {
        Self { neg: false, limbs: Vec::new() }
    }

    pub fn from_i64(v: i64) -> Self {
        if v == 0 {
            return Self::zero();
        }
        let neg = v < 0;
        let mag = v.unsigned_abs();
        let lo = mag as u32;
        let hi = (mag >> 32) as u32;
        let limbs = if hi != 0 { vec![lo, hi] } else { vec![lo] };
        Self { neg, limbs }
    }

    pub fn from_u64(v: u64) -> Self {
        if v == 0 {
            return Self::zero();
        }
        let lo = v as u32;
        let hi = (v >> 32) as u32;
        let limbs = if hi != 0 { vec![lo, hi] } else { vec![lo] };
        Self { neg: false, limbs }
    }

    pub fn normalize(mut self) -> Self {
        while self.limbs.last() == Some(&0) {
            self.limbs.pop();
        }
        if self.limbs.is_empty() {
            self.neg = false;
        }
        self
    }

    pub fn is_zero(&self) -> bool {
        self.limbs.is_empty()
    }

    pub fn bit_length(&self) -> usize {
        let Some(&top) = self.limbs.last() else {
            return 0;
        };
        let top_bits = 32u32.saturating_sub(top.leading_zeros()) as usize;
        self.limbs.len().saturating_sub(1).saturating_mul(32).saturating_add(top_bits)
    }

    pub fn to_i64(&self) -> Option<i64> {
        if self.limbs.is_empty() {
            return Some(0);
        }
        if self.limbs.len() > 2 {
            return None;
        }
        let lo = self.limbs[0] as u64;
        let hi = self.limbs.get(1).copied().unwrap_or(0) as u64;
        let mag = lo | (hi << 32);
        if self.neg {
            if mag == (i64::MIN as u64) {
                Some(i64::MIN)
            } else if mag <= (i64::MAX as u64) {
                Some((mag as i64).wrapping_neg())
            } else {
                None
            }
        } else if mag <= (i64::MAX as u64) {
            Some(mag as i64)
        } else {
            None
        }
    }

    pub fn to_f64(&self) -> f64 {
        let mut acc = 0.0f64;
        let mut i = self.limbs.len();
        while i > 0 {
            i = i.saturating_sub(1);
            acc = acc * 4_294_967_296.0 + (self.limbs[i] as f64);
        }
        if self.neg { -acc } else { acc }
    }

    pub fn from_decimal_str(s: &str, max_bits: usize) -> Option<Self> {
        let s = s.trim();
        let (neg, body) = if let Some(r) = s.strip_prefix('-') {
            (true, r)
        } else if let Some(r) = s.strip_prefix('+') {
            (false, r)
        } else {
            (false, s)
        };
        if body.is_empty() || !body.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        let mut limbs: Vec<u32> = Vec::new();
        // Process 9 decimal digits at a time (10^9 fits in u32)
        let bytes = body.as_bytes();
        let mut idx = 0usize;
        while idx < bytes.len() {
            let end = idx.saturating_add(9).min(bytes.len());
            let mut chunk: u32 = 0;
            let mut pow10: u64 = 1;
            for &b in &bytes[idx..end] {
                chunk = chunk.saturating_mul(10).saturating_add((b.saturating_sub(b'0')) as u32);
                pow10 = pow10.saturating_mul(10);
            }
            // limbs = limbs * pow10 + chunk
            let mut carry: u64 = chunk as u64;
            for l in &mut limbs {
                let cur = (*l as u64).saturating_mul(pow10).saturating_add(carry);
                *l = cur as u32;
                carry = cur >> 32;
            }
            if carry > 0 {
                limbs.push(carry as u32);
            }
            idx = end;
            if limbs.len().saturating_mul(32) > max_bits.saturating_add(64) {
                return None;
            }
        }
        let out = Self { neg, limbs }.normalize();
        if out.bit_length() > max_bits {
            return None;
        }
        Some(out)
    }

    /// Formats as decimal string; returns `None` if digit count exceeds `max_digits` (`4_300`).
    pub fn to_decimal_string(&self, max_digits: usize) -> Option<String> {
        if self.is_zero() {
            return Some(String::from("0"));
        }
        // Quick upper-bound check: digits ~= bits * 0.30103
        if self.bit_length() > max_digits.saturating_mul(4) {
            return None;
        }
        let mut tmp = self.limbs.clone();
        let mut chunks: Vec<u32> = Vec::new();
        while !tmp.is_empty() {
            let mut rem: u64 = 0;
            let mut i = tmp.len();
            while i > 0 {
                i = i.saturating_sub(1);
                let cur = (rem << 32) | (tmp[i] as u64);
                tmp[i] = cur.checked_div(1_000_000_000).unwrap_or(0) as u32;
                rem = cur.checked_rem(1_000_000_000).unwrap_or(0);
            }
            while tmp.last() == Some(&0) {
                tmp.pop();
            }
            chunks.push(rem as u32);
            if chunks.len().saturating_mul(9) > max_digits.saturating_add(18) {
                return None;
            }
        }
        let mut out = String::new();
        if self.neg {
            out.push('-');
        }
        let mut i = chunks.len();
        let mut first = true;
        while i > 0 {
            i = i.saturating_sub(1);
            let val = chunks[i];
            if first {
                out.push_str(&alloc::format!("{}", val));
                first = false;
            } else {
                out.push_str(&alloc::format!("{:09}", val));
            }
        }
        let digit_len = if self.neg { out.len().saturating_sub(1) } else { out.len() };
        if digit_len > max_digits {
            return None;
        }
        Some(out)
    }

    pub fn neg_val(&self) -> Self {
        if self.is_zero() {
            Self::zero()
        } else {
            Self {
                neg: !self.neg,
                limbs: self.limbs.clone(),
            }
        }
    }

    pub fn abs_val(&self) -> Self {
        Self {
            neg: false,
            limbs: self.limbs.clone(),
        }
    }

    pub fn cmp_mag(a: &[u32], b: &[u32]) -> Ordering {
        match a.len().cmp(&b.len()) {
            Ordering::Equal => {
                let mut i = a.len();
                while i > 0 {
                    i = i.saturating_sub(1);
                    match a[i].cmp(&b[i]) {
                        Ordering::Equal => continue,
                        ord => return ord,
                    }
                }
                Ordering::Equal
            }
            ord => ord,
        }
    }

    pub fn cmp_signed(&self, other: &Self) -> Ordering {
        match (self.neg, other.neg) {
            (true, false) => Ordering::Less,
            (false, true) => Ordering::Greater,
            (false, false) => Self::cmp_mag(&self.limbs, &other.limbs),
            (true, true) => Self::cmp_mag(&other.limbs, &self.limbs),
        }
    }

    fn add_mag(a: &[u32], b: &[u32]) -> Vec<u32> {
        let len = a.len().max(b.len());
        let mut out = Vec::with_capacity(len.saturating_add(1));
        let mut carry: u64 = 0;
        for i in 0..len {
            let av = a.get(i).copied().unwrap_or(0) as u64;
            let bv = b.get(i).copied().unwrap_or(0) as u64;
            let s = av.saturating_add(bv).saturating_add(carry);
            out.push(s as u32);
            carry = s >> 32;
        }
        if carry > 0 {
            out.push(carry as u32);
        }
        out
    }

    /// Assumes `a >= b`.
    fn sub_mag(a: &[u32], b: &[u32]) -> Vec<u32> {
        let mut out = Vec::with_capacity(a.len());
        let mut borrow: i64 = 0;
        for i in 0..a.len() {
            let av = a[i] as i64;
            let bv = b.get(i).copied().unwrap_or(0) as i64;
            let diff = av.saturating_sub(bv).saturating_sub(borrow);
            if diff < 0 {
                out.push(diff.saturating_add(1i64 << 32) as u32);
                borrow = 1;
            } else {
                out.push(diff as u32);
                borrow = 0;
            }
        }
        out
    }

    pub fn add(&self, other: &Self, max_bits: usize) -> Option<Self> {
        let res = if self.neg == other.neg {
            Self {
                neg: self.neg,
                limbs: Self::add_mag(&self.limbs, &other.limbs),
            }
            .normalize()
        } else {
            match Self::cmp_mag(&self.limbs, &other.limbs) {
                Ordering::Equal => Self::zero(),
                Ordering::Greater => Self {
                    neg: self.neg,
                    limbs: Self::sub_mag(&self.limbs, &other.limbs),
                }
                .normalize(),
                Ordering::Less => Self {
                    neg: other.neg,
                    limbs: Self::sub_mag(&other.limbs, &self.limbs),
                }
                .normalize(),
            }
        };
        if res.bit_length() > max_bits {
            return None;
        }
        Some(res)
    }

    pub fn sub(&self, other: &Self, max_bits: usize) -> Option<Self> {
        self.add(&other.neg_val(), max_bits)
    }

    pub fn mul(&self, other: &Self, max_bits: usize) -> Option<Self> {
        if self.is_zero() || other.is_zero() {
            return Some(Self::zero());
        }
        if self.bit_length().saturating_add(other.bit_length()) > max_bits.saturating_add(1) {
            return None;
        }
        let mut acc = vec![0u64; self.limbs.len().saturating_add(other.limbs.len())];
        for (i, &av) in self.limbs.iter().enumerate() {
            let mut carry: u64 = 0;
            for (j, &bv) in other.limbs.iter().enumerate() {
                let idx = i.saturating_add(j);
                let prod = (av as u64)
                    .saturating_mul(bv as u64)
                    .saturating_add(acc[idx])
                    .saturating_add(carry);
                acc[idx] = prod & 0xFFFF_FFFF;
                carry = prod >> 32;
            }
            let tail = i.saturating_add(other.limbs.len());
            if carry > 0 && tail < acc.len() {
                acc[tail] = acc[tail].saturating_add(carry);
            }
        }
        let mut limbs = Vec::with_capacity(acc.len());
        let mut carry: u64 = 0;
        for v in acc {
            let total = v.saturating_add(carry);
            limbs.push(total as u32);
            carry = total >> 32;
        }
        if carry > 0 {
            limbs.push(carry as u32);
        }
        let res = Self {
            neg: self.neg ^ other.neg,
            limbs,
        }
        .normalize();
        if res.bit_length() > max_bits {
            return None;
        }
        Some(res)
    }

    /// Unsigned magnitude division returning `(quotient, remainder)`.
    fn div_rem_mag(a: &[u32], b: &[u32]) -> (Vec<u32>, Vec<u32>) {
        if Self::cmp_mag(a, b) == Ordering::Less {
            return (Vec::new(), a.to_vec());
        }
        let mut q = vec![0u32; a.len()];
        let mut rem: Vec<u32> = Vec::new();
        let total_bits = a.len().saturating_mul(32);
        let mut bit = total_bits;
        while bit > 0 {
            bit = bit.saturating_sub(1);
            let limb_idx = bit >> 5;
            let bit_idx = bit & 31;
            let incoming = (a[limb_idx] >> bit_idx) & 1;
            // rem = (rem << 1) | incoming
            let mut carry = incoming;
            for rl in &mut rem {
                let next_carry = *rl >> 31;
                *rl = (*rl << 1) | carry;
                carry = next_carry;
            }
            if carry != 0 {
                rem.push(carry);
            }
            while rem.last() == Some(&0) {
                rem.pop();
            }
            if Self::cmp_mag(&rem, b) != Ordering::Less {
                rem = Self::sub_mag(&rem, b);
                while rem.last() == Some(&0) {
                    rem.pop();
                }
                q[limb_idx] |= 1u32 << bit_idx;
            }
        }
        while q.last() == Some(&0) {
            q.pop();
        }
        (q, rem)
    }

    /// Python-compatible floored modulo (`-7 % 3 == 2`, `7 % -3 == -2`, `-7 % -3 == -1`).
    pub fn floored_mod(&self, divisor: &Self, max_bits: usize) -> Option<Self> {
        if divisor.is_zero() {
            return None;
        }
        let (_, r_mag) = Self::div_rem_mag(&self.limbs, &divisor.limbs);
        let trunc_rem = Self {
            neg: self.neg && !r_mag.is_empty(),
            limbs: r_mag,
        }
        .normalize();
        if trunc_rem.is_zero() {
            return Some(Self::zero());
        }
        if self.neg != divisor.neg {
            trunc_rem.add(divisor, max_bits)
        } else {
            Some(trunc_rem)
        }
    }

    /// Anti-DoS bounded exponentiation (`base ** exp`, `exp >= 0`).
    pub fn pow_u64(&self, mut exp: u64, max_bits: usize) -> Option<Self> {
        if exp == 0 {
            return Some(Self::from_i64(1));
        }
        if self.is_zero() {
            return Some(Self::zero());
        }
        if self.limbs.len() == 1 && self.limbs[0] == 1 {
            return Some(Self {
                neg: self.neg && (exp & 1) == 1,
                limbs: vec![1],
            });
        }
        // Fail fast BEFORE allocating if estimated bit-length exceeds max_bits!
        let base_bits = self.bit_length().saturating_sub(1).max(1) as u128;
        if base_bits.saturating_mul(exp as u128) > (max_bits as u128).saturating_add(32) {
            return None;
        }
        let mut result = Self::from_i64(1);
        let mut base = self.clone();
        while exp > 0 {
            if (exp & 1) == 1 {
                result = result.mul(&base, max_bits)?;
            }
            exp >>= 1;
            if exp > 0 {
                base = base.mul(&base, max_bits)?;
            }
        }
        Some(result)
    }
}
