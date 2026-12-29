//! `tc-service` — Shared Facade for `tc-cli`, `thc lsp`, and `thc mcp` (DR-V200-20).

#![forbid(unsafe_code)]

pub mod bilingual;
pub mod doctest;
pub mod pkg;
pub mod policy;
pub mod sarif;
pub mod spotlight;

pub use bilingual::{
    compute_bilingual_inlay_hints, export_canonical_ast_json, lookup_fixed_symbol,
    render_virtual_english_view, BilingualMode, BilingualSymbol, InlayHintEntry, SymbolCategory,
    FIXED_94_SYMBOLS,
};
pub use doctest::{collect_markdown_files, extract_doctest_blocks, run_doctest_suite, DoctestBlock, DoctestSummary, ALL_57_STDLIB_APIS};
pub use policy::PermissionPolicy;
pub use sarif::{format_diagnostic_ascii, render_sarif_210, SARIF_MAX_BYTES, SARIF_MAX_RESULTS, SARIF_MAX_RUNS};
pub use spotlight::{generate_session_nonce, redact_secrets, sanitize_terminal_text, shield_untrusted_output, SpotlightedOutput};

pub const SERVICE_VERSION: &str = tc_core::TOOL_VERSION;
