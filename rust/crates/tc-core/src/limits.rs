//! Fail-Closed `SecurityLimitsConfig` (DR-V200-12 / v1.2.0 Parity).
//!
//! Zero is NEVER interpreted as unlimited; every limit is strictly `NonZero`.

use core::num::{NonZeroU32, NonZeroU64, NonZeroUsize};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SecurityLimitsConfig {
    pub max_call_depth: NonZeroUsize,
    pub max_fuel_steps: NonZeroU64,
    /// When set via `--max-fuel`, exhaustion yields `E701` (Exit `124`);
    /// when `None`, hitting `max_fuel_steps` yields `E302` (Exit `65`) for v1.2.0 parity.
    pub explicit_fuel_limit: Option<NonZeroU64>,
    pub max_int_bits: NonZeroUsize,
    pub max_int_literal_digits: NonZeroUsize,
    pub max_string_length: NonZeroUsize,
    pub max_string_bytes: NonZeroUsize,
    pub max_collection_size: NonZeroUsize,
    pub max_output_chars: NonZeroUsize,
    pub max_heap_bytes: NonZeroUsize,
    pub max_ast_depth: NonZeroUsize,
    pub max_json_depth: NonZeroUsize,
    pub max_import_depth: NonZeroUsize,
    pub max_decimal_exp: NonZeroU32,
    pub max_combining_marks: NonZeroUsize,
    /// Archive extraction disabled by default (Fail-Closed).
    pub allow_archive_extract: bool,
}

impl SecurityLimitsConfig {
    pub const fn cli_defaults() -> Self {
        Self {
            max_call_depth: NonZeroUsize::new(200).unwrap(),
            max_fuel_steps: NonZeroU64::new(5_000_000).unwrap(),
            explicit_fuel_limit: None,
            max_int_bits: NonZeroUsize::new(32_768).unwrap(),
            max_int_literal_digits: NonZeroUsize::new(4_300).unwrap(),
            max_string_length: NonZeroUsize::new(1_000_000).unwrap(),
            max_string_bytes: NonZeroUsize::new(4_000_000).unwrap(),
            max_collection_size: NonZeroUsize::new(100_000).unwrap(),
            max_output_chars: NonZeroUsize::new(1_000_000).unwrap(),
            max_heap_bytes: NonZeroUsize::new(128 * 1024 * 1024).unwrap(),
            max_ast_depth: NonZeroUsize::new(128).unwrap(),
            max_json_depth: NonZeroUsize::new(64).unwrap(),
            max_import_depth: NonZeroUsize::new(64).unwrap(),
            max_decimal_exp: NonZeroU32::new(999_999).unwrap(),
            max_combining_marks: NonZeroUsize::new(8).unwrap(),
            allow_archive_extract: false,
        }
    }

    pub const fn wasm_or_lsp_defaults() -> Self {
        let mut cfg = Self::cli_defaults();
        cfg.max_json_depth = NonZeroUsize::new(32).unwrap();
        cfg.max_heap_bytes = NonZeroUsize::new(64 * 1024 * 1024).unwrap();
        cfg
    }
}

impl Default for SecurityLimitsConfig {
    fn default() -> Self {
        Self::cli_defaults()
    }
}
