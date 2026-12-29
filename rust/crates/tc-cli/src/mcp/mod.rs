//! Embedded MCP Server (`thc mcp`) over Local `stdio` ONLY (DR-V200-20).
//!
//! Enforces:
//! - Dual-Era Protocol: `2026-07-28` stateless `server/discover` + `2025-11-25` `initialize`
//! - Strictly NO `chrono` dependency, NO HTTP `0.0.0.0` listener, NO `Roots`/`Sampling`/`notifications/message`
//! - 5 core read-only tools + opt-in `thaicode_run` (`--allow-exec` AND NOT `--readonly`/`--deny-exec`)
//! - Shared `tc-service::PermissionPolicy` (`-32602` on path traversal, `CON`/`NUL`, `.env`/secrets)
//! - 4-Stage `tc-service::spotlight` Prompt-Injection Shield on all untrusted outputs
//! - Clean `\n` NDJSON `stdout` (no BOM, no `\r\n`) + clean ANSI-free JSON audit log on `stderr`.

pub mod server;
pub mod tools;

pub use server::run_mcp_cli;
