//! Fixed 16-byte `Value` representation and generation-checked `ObjId`.

/// Generation-checked handle into the VM Indexed Slot-Arena.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct ObjId {
    pub index: u32,
    pub generation: u32,
}

impl ObjId {
    pub const fn new(index: u32, generation: u32) -> Self {
        Self { index, generation }
    }
}

/// Fixed 16-byte runtime value across both `x86_64` and `wasm32`.
///
/// - `Bool(bool)` is strictly distinct from `Int(i64)` (`จริง != 1`, `เท็จ != 0`).
/// - Small integers use `Int(i64)`; integers exceeding `i64` auto-promote to
///   heap-allocated `BigInt` (`Obj(ObjId)`) up to `MAX_INT_BITS = 32_768`.
/// - `Float(f64)` is always finite and normalizes `-0.0` to `+0.0`.
#[derive(Debug, Clone, Copy)]
pub enum Value {
    Null,
    Bool(bool),
    Int(i64),
    Float(f64),
    Obj(ObjId),
}

// Compile-time invariant from DR-V200-01: Value MUST be exactly 16 bytes on x86_64 and wasm32.
const _: () = assert!(core::mem::size_of::<Value>() == 16);
const _: () = assert!(core::mem::size_of::<ObjId>() == 8);

impl Value {
    #[inline]
    pub const fn is_null(self) -> bool {
        matches!(self, Self::Null)
    }

    #[inline]
    pub const fn as_bool(self) -> Option<bool> {
        match self {
            Self::Bool(b) => Some(b),
            _ => None,
        }
    }

    #[inline]
    pub const fn as_int(self) -> Option<i64> {
        match self {
            Self::Int(n) => Some(n),
            _ => None,
        }
    }

    #[inline]
    pub const fn as_float(self) -> Option<f64> {
        match self {
            Self::Float(f) => Some(f),
            _ => None,
        }
    }

    #[inline]
    pub const fn as_obj(self) -> Option<ObjId> {
        match self {
            Self::Obj(id) => Some(id),
            _ => None,
        }
    }

    /// Normalize finite float (`-0.0 -> 0.0`); returns `None` for `NaN`/`±inf`.
    #[inline]
    pub fn from_finite_float(v: f64) -> Option<Self> {
        if !v.is_finite() {
            return None;
        }
        if v == 0.0 {
            Some(Self::Float(0.0))
        } else {
            Some(Self::Float(v))
        }
    }
}
