//! Separate-Process Debug Adapter Protocol (DAP) Server (`thc dap`, DR-V200-17).
//!
//! Enforces:
//! - Process isolation over `stdio` (NEVER multiplexed with `thc lsp`)
//! - Custom `Content-Length: <utf8-bytes>\r\n\r\n` + `serde_json` framing (NO unmaintained `dap` crate)
//! - Dedicated VM worker thread running `execute_program_debug` (`const DEBUG: bool = true`)
//! - 3 Scopes (`Local`, `Closure`, `Module Read-only`), NFC `evaluateName`, Read-Only Inspection IR (`E762`)
//! - Pause clock suspension & zero-deadlock `pause`/`disconnect`/`terminate`.

pub mod inspect_ir;
pub mod protocol;
pub mod session;

pub use session::run_dap_stdio;
