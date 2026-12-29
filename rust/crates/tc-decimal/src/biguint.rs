//! Pure-Rust Base-10^9 unsigned arbitrary-precision integer with inline 36-digit stack fast path.

use alloc::string::String;
use alloc::vec::Vec;
use core::cmp::Ordering;

pub const BASE: u64 = 1_000_000_000;
pub const BASE_U32: u32 = 1_000_000_000;
pub const LIMB_DIGITS: usize = 9;

const POW10_U32: [u32; 10] = [
    1,
    10,
    100,
    1_000,
    10_000,
    100_000,
    1_000_000,
    10_000_000,
    100_000_000,
    1_000_000_000,
];

/// Inline 4-limb (36 decimal digits) fast path + Heap `Vec<u32>` fallback.
/// Little-endian limbs: `limbs[0]` holds the least significant 9 digits.
#[derive(Debug, Clone)]
pub enum BigDecInt {
    Small { limbs: [u32; 4], len: u8 },
    Heap(Vec<u32>),
}

impl Default for BigDecInt {
    fn default() -> Self {
        Self::zero()
    }
}

impl PartialEq for BigDecInt {
    fn eq(&self, other: &Self) -> bool {
        self.as_limbs() == other.as_limbs()
    }
}

impl Eq for BigDecInt {}

impl PartialOrd for BigDecInt {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for BigDecInt {
    fn cmp(&self, other: &Self) -> Ordering {
        let a = self.as_limbs();
        let b = other.as_limbs();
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
}

impl BigDecInt {
    #[inline]
    pub const fn zero() -> Self {
        Self::Small {
            limbs: [0; 4],
            len: 0,
        }
    }

    #[inline]
    pub fn from_u64(mut v: u64) -> Self {
        if v == 0 {
            return Self::zero();
        }
        let mut limbs = [0u32; 4];
        let mut len = 0usize;
        while v > 0 {
            let rem = v.checked_rem(BASE).unwrap_or(0) as u32;
            limbs[len] = rem;
            len = len.saturating_add(1);
            v = v.checked_div(BASE).unwrap_or(0);
        }
        Self::Small {
            limbs,
            len: len as u8,
        }
    }

    #[inline]
    pub fn from_u128(mut v: u128) -> Self {
        if v == 0 {
            return Self::zero();
        }
        let mut out = Vec::with_capacity(5);
        while v > 0 {
            let rem = v.checked_rem(BASE as u128).unwrap_or(0) as u32;
            out.push(rem);
            v = v.checked_div(BASE as u128).unwrap_or(0);
        }
        Self::from_limbs(out)
    }

    pub fn from_limbs(mut limbs: Vec<u32>) -> Self {
        while limbs.last() == Some(&0) {
            limbs.pop();
        }
        if limbs.len() <= 4 {
            let mut arr = [0u32; 4];
            for (i, &v) in limbs.iter().enumerate() {
                arr[i] = v;
            }
            Self::Small {
                limbs: arr,
                len: limbs.len() as u8,
            }
        } else {
            Self::Heap(limbs)
        }
    }

    #[inline]
    pub fn as_limbs(&self) -> &[u32] {
        match self {
            Self::Small { limbs, len } => &limbs[..(*len as usize)],
            Self::Heap(v) => v.as_slice(),
        }
    }

    #[inline]
    pub fn is_zero(&self) -> bool {
        self.as_limbs().is_empty()
    }

    #[inline]
    pub fn is_even(&self) -> bool {
        match self.as_limbs().first() {
            None => true,
            Some(&lo) => (lo & 1) == 0,
        }
    }

    #[inline]
    pub fn last_decimal_digit(&self) -> u8 {
        match self.as_limbs().first() {
            None => 0,
            Some(&lo) => (lo.checked_rem(10).unwrap_or(0)) as u8,
        }
    }

    /// Number of significant base-10 digits (returns `1` for `0`).
    pub fn digit_count(&self) -> usize {
        let limbs = self.as_limbs();
        if limbs.is_empty() {
            return 1;
        }
        let top = limbs[limbs.len().saturating_sub(1)];
        let top_digits = u32_digit_count(top);
        limbs
            .len()
            .saturating_sub(1)
            .saturating_mul(LIMB_DIGITS)
            .saturating_add(top_digits)
    }

    /// Parse ASCII decimal digits (`"0012345"` -> `12345`).
    pub fn from_ascii_digits(s: &str) -> Option<Self> {
        let bytes = s.as_bytes();
        if bytes.is_empty() || !bytes.iter().all(|b| b.is_ascii_digit()) {
            return None;
        }
        let trimmed = s.trim_start_matches('0');
        if trimmed.is_empty() {
            return Some(Self::zero());
        }
        let b = trimmed.as_bytes();
        let mut limbs = Vec::with_capacity(
            b.len()
                .saturating_add(LIMB_DIGITS.saturating_sub(1))
                .checked_div(LIMB_DIGITS)
                .unwrap_or(1),
        );
        let mut end = b.len();
        while end > 0 {
            let start = end.saturating_sub(LIMB_DIGITS);
            let mut val: u32 = 0;
            for &ch in &b[start..end] {
                let d = ch.saturating_sub(b'0') as u32;
                val = val.saturating_mul(10).saturating_add(d);
            }
            limbs.push(val);
            end = start;
        }
        Some(Self::from_limbs(limbs))
    }

    pub fn to_decimal_string(&self) -> String {
        let limbs = self.as_limbs();
        if limbs.is_empty() {
            return String::from("0");
        }
        let mut out = String::with_capacity(self.digit_count());
        let last = limbs.len().saturating_sub(1);
        push_u32_plain(&mut out, limbs[last]);
        let mut i = last;
        while i > 0 {
            i = i.saturating_sub(1);
            push_u32_padded9(&mut out, limbs[i]);
        }
        out
    }

    pub fn to_u128(&self) -> Option<u128> {
        let limbs = self.as_limbs();
        let mut acc: u128 = 0;
        let mut i = limbs.len();
        while i > 0 {
            i = i.saturating_sub(1);
            acc = acc.checked_mul(BASE as u128)?;
            acc = acc.checked_add(limbs[i] as u128)?;
        }
        Some(acc)
    }

    pub fn add(&self, other: &Self) -> Self {
        let a = self.as_limbs();
        let b = other.as_limbs();
        let max_len = a.len().max(b.len());
        let mut out = Vec::with_capacity(max_len.saturating_add(1));
        let mut carry: u64 = 0;
        for i in 0..max_len {
            let av = a.get(i).copied().unwrap_or(0) as u64;
            let bv = b.get(i).copied().unwrap_or(0) as u64;
            let sum = av.saturating_add(bv).saturating_add(carry);
            if sum >= BASE {
                out.push(sum.saturating_sub(BASE) as u32);
                carry = 1;
            } else {
                out.push(sum as u32);
                carry = 0;
            }
        }
        if carry > 0 {
            out.push(carry as u32);
        }
        Self::from_limbs(out)
    }

    pub fn add_u32(&self, rhs: u32) -> Self {
        if rhs == 0 {
            return self.clone();
        }
        self.add(&Self::from_u64(rhs as u64))
    }

    /// Assumes `self >= other`.
    pub fn sub(&self, other: &Self) -> Self {
        let a = self.as_limbs();
        let b = other.as_limbs();
        let mut out = Vec::with_capacity(a.len());
        let mut borrow: i64 = 0;
        for i in 0..a.len() {
            let av = a[i] as i64;
            let bv = b.get(i).copied().unwrap_or(0) as i64;
            let diff = av.saturating_sub(bv).saturating_sub(borrow);
            if diff < 0 {
                out.push(diff.saturating_add(BASE as i64) as u32);
                borrow = 1;
            } else {
                out.push(diff as u32);
                borrow = 0;
            }
        }
        Self::from_limbs(out)
    }

    pub fn mul_u32(&self, rhs: u32) -> Self {
        if rhs == 0 || self.is_zero() {
            return Self::zero();
        }
        if rhs == 1 {
            return self.clone();
        }
        let a = self.as_limbs();
        let mut out = Vec::with_capacity(a.len().saturating_add(1));
        let mut carry: u64 = 0;
        let r = rhs as u64;
        for &limb in a {
            let prod = (limb as u64).saturating_mul(r).saturating_add(carry);
            out.push(prod.checked_rem(BASE).unwrap_or(0) as u32);
            carry = prod.checked_div(BASE).unwrap_or(0);
        }
        if carry > 0 {
            out.push(carry as u32);
        }
        Self::from_limbs(out)
    }

    pub fn mul(&self, other: &Self) -> Self {
        let a = self.as_limbs();
        let b = other.as_limbs();
        if a.is_empty() || b.is_empty() {
            return Self::zero();
        }
        let mut acc = alloc::vec![0u128; a.len().saturating_add(b.len())];
        for (i, &av) in a.iter().enumerate() {
            let au = av as u128;
            for (j, &bv) in b.iter().enumerate() {
                let idx = i.saturating_add(j);
                acc[idx] = acc[idx].saturating_add(au.saturating_mul(bv as u128));
            }
        }
        let mut out = Vec::with_capacity(acc.len().saturating_add(1));
        let mut carry: u128 = 0;
        for v in acc {
            let total = v.saturating_add(carry);
            out.push(total.checked_rem(BASE as u128).unwrap_or(0) as u32);
            carry = total.checked_div(BASE as u128).unwrap_or(0);
        }
        while carry > 0 {
            out.push(carry.checked_rem(BASE as u128).unwrap_or(0) as u32);
            carry = carry.checked_div(BASE as u128).unwrap_or(0);
        }
        Self::from_limbs(out)
    }

    /// Multiply by `10^k`.
    pub fn mul_pow10(&self, k: usize) -> Self {
        if k == 0 || self.is_zero() {
            return self.clone();
        }
        let whole_limbs = k.checked_div(LIMB_DIGITS).unwrap_or(0);
        let rem_digits = k.checked_rem(LIMB_DIGITS).unwrap_or(0);
        let scaled = if rem_digits > 0 {
            self.mul_u32(POW10_U32[rem_digits])
        } else {
            self.clone()
        };
        if whole_limbs == 0 {
            return scaled;
        }
        let src = scaled.as_limbs();
        let mut out = Vec::with_capacity(src.len().saturating_add(whole_limbs));
        out.resize(whole_limbs, 0);
        out.extend_from_slice(src);
        Self::from_limbs(out)
    }

    /// Divide by `10^k`, returning `(quotient, first_dropped_digit, has_nonzero_tail)`.
    /// Enables exact single-rounding for all 8 GDA rounding modes without double rounding.
    pub fn div_pow10_with_round_info(&self, k: usize) -> (Self, u8, bool) {
        if k == 0 {
            return (self.clone(), 0, false);
        }
        if self.is_zero() {
            return (Self::zero(), 0, false);
        }
        let limbs = self.as_limbs();
        let whole_limbs = k.checked_div(LIMB_DIGITS).unwrap_or(0);
        let rem_digits = k.checked_rem(LIMB_DIGITS).unwrap_or(0);

        if whole_limbs >= limbs.len() {
            // Entire number is dropped; check if k == digit_count or more
            let digits = self.digit_count();
            if k > digits {
                return (Self::zero(), 0, true);
            }
            // k == digits: most significant digit is first_dropped_digit
            let s = self.to_decimal_string();
            let bytes = s.as_bytes();
            let first = bytes[0].saturating_sub(b'0');
            let tail = bytes[1..].iter().any(|&b| b != b'0');
            return (Self::zero(), first, tail);
        }

        let mut tail_nonzero = limbs[..whole_limbs].iter().any(|&l| l != 0);

        if rem_digits == 0 {
            // Cut falls cleanly on limb boundary
            let top_dropped_limb = limbs[whole_limbs.saturating_sub(1)];
            let first_digit = top_dropped_limb.checked_div(100_000_000).unwrap_or(0) as u8;
            let rest_of_dropped = top_dropped_limb.checked_rem(100_000_000).unwrap_or(0);
            let lower_nonzero = limbs[..whole_limbs.saturating_sub(1)]
                .iter()
                .any(|&l| l != 0);
            let tail = rest_of_dropped != 0 || lower_nonzero;
            let q = Self::from_limbs(limbs[whole_limbs..].to_vec());
            return (q, first_digit, tail);
        }

        // Shift right by rem_digits within limbs[whole_limbs..]
        let div_pow = POW10_U32[rem_digits] as u64;
        let mul_pow = POW10_U32[LIMB_DIGITS.saturating_sub(rem_digits)] as u64;
        let slice = &limbs[whole_limbs..];
        let mut q_limbs = alloc::vec![0u32; slice.len()];
        let mut rem: u64 = 0;
        let mut i = slice.len();
        while i > 0 {
            i = i.saturating_sub(1);
            let cur = slice[i] as u64;
            let q_part = cur.checked_div(div_pow).unwrap_or(0);
            let next_rem = cur.checked_rem(div_pow).unwrap_or(0);
            q_limbs[i] = q_part.saturating_add(rem.saturating_mul(mul_pow)) as u32;
            rem = next_rem;
        }
        // `rem` holds the top `rem_digits` dropped digits (0 <= rem < 10^rem_digits)
        let first_div = POW10_U32[rem_digits.saturating_sub(1)] as u64;
        let first_digit = rem.checked_div(first_div).unwrap_or(0) as u8;
        let lower_in_rem = rem.checked_rem(first_div).unwrap_or(0);
        if lower_in_rem != 0 {
            tail_nonzero = true;
        }
        (Self::from_limbs(q_limbs), first_digit, tail_nonzero)
    }

    /// Exact integer division `self / divisor`, returning `(quotient, remainder)`.
    /// Caller must ensure `!divisor.is_zero()`.
    pub fn div_rem(&self, divisor: &Self) -> (Self, Self) {
        if divisor.is_zero() {
            return (Self::zero(), Self::zero());
        }
        match self.cmp(divisor) {
            Ordering::Less => return (Self::zero(), self.clone()),
            Ordering::Equal => return (Self::from_u64(1), Self::zero()),
            Ordering::Greater => {}
        }
        // Fast path: single-limb divisor
        if divisor.as_limbs().len() == 1 {
            let d = divisor.as_limbs()[0] as u64;
            let a = self.as_limbs();
            let mut q = alloc::vec![0u32; a.len()];
            let mut rem: u64 = 0;
            let mut i = a.len();
            while i > 0 {
                i = i.saturating_sub(1);
                let cur = rem.saturating_mul(BASE).saturating_add(a[i] as u64);
                q[i] = cur.checked_div(d).unwrap_or(0) as u32;
                rem = cur.checked_rem(d).unwrap_or(0);
            }
            return (Self::from_limbs(q), Self::from_u64(rem));
        }

        // General long division in Base 10^9 using binary search per quotient limb
        // (guaranteed exact, immune to Knuth q-hat edge bugs, fast for prec=28..64).
        let a = self.as_limbs();
        let mut q = alloc::vec![0u32; a.len()];
        let mut rem = Self::zero();
        let mut i = a.len();
        while i > 0 {
            i = i.saturating_sub(1);
            // rem = rem * BASE + a[i]
            rem = rem.shift_left_limb_add(a[i]);
            if rem >= *divisor {
                let mut lo: u32 = 1;
                let mut hi: u32 = BASE_U32.saturating_sub(1);
                let mut best: u32 = 0;
                while lo <= hi {
                    let mid = lo.saturating_add(hi.saturating_sub(lo).checked_div(2).unwrap_or(0));
                    let prod = divisor.mul_u32(mid);
                    match prod.cmp(&rem) {
                        Ordering::Less => {
                            best = mid;
                            lo = mid.saturating_add(1);
                        }
                        Ordering::Equal => {
                            best = mid;
                            break;
                        }
                        Ordering::Greater => {
                            if mid == 0 {
                                break;
                            }
                            hi = mid.saturating_sub(1);
                        }
                    }
                }
                q[i] = best;
                if best > 0 {
                    let sub_val = divisor.mul_u32(best);
                    rem = rem.sub(&sub_val);
                }
            }
        }
        (Self::from_limbs(q), rem)
    }

    fn shift_left_limb_add(&self, low: u32) -> Self {
        let src = self.as_limbs();
        if src.is_empty() {
            return Self::from_u64(low as u64);
        }
        let mut out = Vec::with_capacity(src.len().saturating_add(1));
        out.push(low);
        out.extend_from_slice(src);
        Self::from_limbs(out)
    }
}

#[inline]
fn u32_digit_count(v: u32) -> usize {
    if v >= 100_000_000 { 9 }
    else if v >= 10_000_000 { 8 }
    else if v >= 1_000_000 { 7 }
    else if v >= 100_000 { 6 }
    else if v >= 10_000 { 5 }
    else if v >= 1_000 { 4 }
    else if v >= 100 { 3 }
    else if v >= 10 { 2 }
    else { 1 }
}

fn push_u32_plain(out: &mut String, mut v: u32) {
    if v == 0 {
        out.push('0');
        return;
    }
    let mut buf = [0u8; 10];
    let mut len = 0usize;
    while v > 0 {
        buf[len] = b'0'.saturating_add(v.checked_rem(10).unwrap_or(0) as u8);
        len = len.saturating_add(1);
        v = v.checked_div(10).unwrap_or(0);
    }
    while len > 0 {
        len = len.saturating_sub(1);
        out.push(buf[len] as char);
    }
}

fn push_u32_padded9(out: &mut String, mut v: u32) {
    let mut buf = [b'0'; 9];
    let mut idx = 9usize;
    while idx > 0 {
        idx = idx.saturating_sub(1);
        buf[idx] = b'0'.saturating_add(v.checked_rem(10).unwrap_or(0) as u8);
        v = v.checked_div(10).unwrap_or(0);
    }
    for b in buf {
        out.push(b as char);
    }
}
