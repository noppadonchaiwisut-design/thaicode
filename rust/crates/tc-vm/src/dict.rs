//! Insertion-ordered `ThaiDict` with Tombstones, Keyed SipHash `hashbrown::HashTable`,
//! strict `Bool` vs `Int` separation, NFC string key fast-path, and `mutation_version` (`E307`).

use alloc::string::String;
use alloc::vec::Vec;
use core::hash::{Hash, Hasher};
use hashbrown::HashTable;
use siphasher::sip::SipHasher13;
use tc_core::value::Value;

use crate::bigint::SignedBigInt;

/// Canonical hashable key inside `ThaiDict`.
/// - `Bool` NEVER collides with `Int` (`จริง != 1`, `เท็จ != 0`).
/// - `Int(i64)` / `BigInt` / `Float(f64)` share numeric equality (`1 == 1.0`, `-0.0 == 0.0 == 0`).
/// - `Str` is stored strictly in NFC form.
#[derive(Debug, Clone)]
pub enum DictKey {
    Null,
    Bool(bool),
    Int(i64),
    BigInt(SignedBigInt),
    /// Non-integral finite float (integral floats within i64 canonicalize to `Int`!).
    FloatBits(u64),
    Str(String),
    Bytes(Vec<u8>),
}

impl DictKey {
    pub fn from_str_nfc(s: &str) -> Self {
        Self::Str(tc_unicode::normalize_nfc(s))
    }

    /// Canonicalize finite float so `1.0` hashes and compares equal to `Int(1)`.
    pub fn from_finite_float(f: f64) -> Self {
        let norm = if f == 0.0 { 0.0 } else { f };
        if norm >= (i64::MIN as f64) && norm < 9_223_372_036_854_775_808.0 {
            let as_i64 = norm as i64;
            if (as_i64 as f64) == norm {
                return Self::Int(as_i64);
            }
        }
        Self::FloatBits(norm.to_bits())
    }

    pub fn from_bigint(b: SignedBigInt) -> Self {
        if let Some(i) = b.to_i64() {
            Self::Int(i)
        } else {
            Self::BigInt(b)
        }
    }

    fn hash_with_seed(&self, k0: u64, k1: u64) -> u64 {
        let mut h = SipHasher13::new_with_keys(k0, k1);
        match self {
            Self::Null => 0u8.hash(&mut h),
            Self::Bool(b) => {
                1u8.hash(&mut h);
                b.hash(&mut h);
            }
            Self::Int(n) => {
                2u8.hash(&mut h);
                n.hash(&mut h);
            }
            Self::BigInt(bi) => {
                3u8.hash(&mut h);
                bi.hash(&mut h);
            }
            Self::FloatBits(bits) => {
                4u8.hash(&mut h);
                bits.hash(&mut h);
            }
            Self::Str(s) => {
                5u8.hash(&mut h);
                s.hash(&mut h);
            }
            Self::Bytes(bs) => {
                6u8.hash(&mut h);
                bs.hash(&mut h);
            }
        }
        h.finish()
    }
}

impl PartialEq for DictKey {
    fn eq(&self, other: &Self) -> bool {
        match (self, other) {
            (Self::Null, Self::Null) => true,
            (Self::Bool(a), Self::Bool(b)) => a == b,
            (Self::Int(a), Self::Int(b)) => a == b,
            (Self::BigInt(a), Self::BigInt(b)) => a == b,
            (Self::FloatBits(a), Self::FloatBits(b)) => a == b,
            (Self::Str(a), Self::Str(b)) => a == b,
            (Self::Bytes(a), Self::Bytes(b)) => a == b,
            _ => false,
        }
    }
}

impl Eq for DictKey {}

#[derive(Debug, Clone)]
pub struct DictEntry {
    pub key: DictKey,
    pub value: Value,
}

#[derive(Debug, Clone)]
pub struct ThaiDict {
    pub entries: Vec<Option<DictEntry>>,
    table: HashTable<usize>,
    live_len: usize,
    pub mutation_version: u64,
    seed0: u64,
    seed1: u64,
}

impl ThaiDict {
    pub fn new(seed0: u64, seed1: u64) -> Self {
        Self {
            entries: Vec::new(),
            table: HashTable::new(),
            live_len: 0,
            mutation_version: 0,
            seed0,
            seed1,
        }
    }

    #[inline]
    pub fn len(&self) -> usize {
        self.live_len
    }

    #[inline]
    pub fn is_empty(&self) -> bool {
        self.live_len == 0
    }

    pub fn get(&self, key: &DictKey) -> Option<Value> {
        let h = key.hash_with_seed(self.seed0, self.seed1);
        let &idx = self.table.find(h, |&i| {
            self.entries[i].as_ref().is_some_and(|e| e.key == *key)
        })?;
        self.entries[idx].as_ref().map(|e| e.value)
    }

    pub fn contains_key(&self, key: &DictKey) -> bool {
        self.get(key).is_some()
    }

    /// Insert or update; bumps `mutation_version` ONLY on new key insertion (matching v1.2.0 invariant!).
    pub fn insert(&mut self, key: DictKey, value: Value) {
        let h = key.hash_with_seed(self.seed0, self.seed1);
        if let Some(&idx) = self.table.find(h, |&i| {
            self.entries[i].as_ref().is_some_and(|e| e.key == key)
        }) {
            if let Some(entry) = self.entries[idx].as_mut() {
                entry.value = value;
            }
            return;
        }
        let new_idx = self.entries.len();
        self.entries.push(Some(DictEntry { key, value }));
        let s0 = self.seed0;
        let s1 = self.seed1;
        let entries_ref = &self.entries;
        self.table.insert_unique(h, new_idx, |&i| {
            entries_ref[i]
                .as_ref()
                .map(|e| e.key.hash_with_seed(s0, s1))
                .unwrap_or(0)
        });
        self.live_len = self.live_len.saturating_add(1);
        self.mutation_version = self.mutation_version.saturating_add(1);
    }

    /// Tombstone O(1) delete preserving insertion order; bumps `mutation_version`.
    pub fn remove(&mut self, key: &DictKey) -> Option<Value> {
        let h = key.hash_with_seed(self.seed0, self.seed1);
        let entry = self.table.find_entry(h, |&i| {
            self.entries[i].as_ref().is_some_and(|e| e.key == *key)
        }).ok()?;
        let (idx, _) = entry.remove();
        let old = self.entries[idx].take()?;
        self.live_len = self.live_len.saturating_sub(1);
        self.mutation_version = self.mutation_version.saturating_add(1);
        Some(old.value)
    }

    pub fn iter_live(&self) -> impl Iterator<Item = &DictEntry> {
        self.entries.iter().filter_map(|e| e.as_ref())
    }
}
