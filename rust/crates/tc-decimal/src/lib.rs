//! `tc-decimal` — Pure-Rust Base-10^9 General Decimal Arithmetic (`prec=28`) & Thai Baht Engine.
//!
//! Strictly `#![no_std]` + `alloc`, `#![forbid(unsafe_code)]`, ZERO `rust_decimal`,
//! and ZERO `f32`/`f64` floating-point arithmetic (DR-V200-07).

#![no_std]
#![forbid(unsafe_code)]

extern crate alloc;

pub mod baht;
pub mod biguint;
pub mod decimal;

pub use decimal::{Decimal, DecimalContext, RoundingMode, SignalFlags};

pub const DECIMAL_PREC: usize = 28;
pub const DECIMAL_EMAX: i32 = 999_999;
pub const DECIMAL_EMIN: i32 = -999_999;
pub const DECIMAL_ETINY: i32 = -1_000_026;
pub const DECIMAL_ETOP: i32 = 999_972;
