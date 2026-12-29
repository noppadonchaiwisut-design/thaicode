//! Full LSP 3.17 Server (`thc lsp`) using `lsp-server 0.10.0` + `gen-lsp-types 0.11.0`.
//!
//! Enforces DR-V200-03 & DR-V200-16:
//! - Strictly NO `tower-lsp`, NO `ls-types`, NO `println!` to stdout
//! - Pre-`initialize` request guard -> JSON-RPC `-32002` (`ServerNotInitialized`)
//! - Lowercase `"utf-16"` default position encoding (`"utf-8"` opt-in when negotiated)
//! - `$/cancelRequest` -> `-32800` (`RequestCancelled`)
//! - `NonOverlappingEditMerger` guarding Thai UTF-16/UTF-8 text edits
//! - Completion `triggerCharacters` strictly ASCII `[".", "/"]` (NEVER Thai `Mn` marks!)

pub mod edits;
pub mod handlers;
pub mod server;

pub use server::run_lsp_stdio;
