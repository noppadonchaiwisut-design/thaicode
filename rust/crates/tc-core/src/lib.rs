//! `tc-core` — Layer 0 Pure Core for ThaiCode v2.1.1 (`#![no_std]` + `alloc`).
//!
//! Contains fixed-layout 16-byte `Value`, `ObjId`, `SourceSpan`, `Diagnostic`
//! (CLI Contract v1.0 + v1.0.2/v1.1/v1.2/v2.0/v2.1 additive fields), `ErrorCode`
//! taxonomy (`E101–E899`, `160` active codes), Fail-Closed `SecurityLimitsConfig`,
//! and the `dyn`-compatible `HostEnv` interface.

#![no_std]
#![forbid(unsafe_code)]

extern crate alloc;

pub mod error;
pub mod host;
pub mod limits;
pub mod value;

pub const TOOL_VERSION: &str = "2.1.1";
pub const LANG_SPEC_VERSION: &str = "2.0.0";
pub const CLI_CONTRACT_VERSION: &str = "1.0";
pub const DOCS_BASE_URL: &str = "https://thaicode.pages.dev";
pub const UNICODE_PINNED_VERSION: &str = "17.0.0";

/// Standard cross-platform exit codes (CLI Contract v1.0).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
#[repr(i32)]
pub enum ExitCode {
    Ok = 0,
    UsageError = 64,
    CodeError = 65,
    IoError = 66,
    InternalError = 70,
    OsError = 71,
    Panic = 101,
    Timeout = 124,
}

impl ExitCode {
    pub const fn as_i32(self) -> i32 {
        self as i32
    }
}

/// 1-based line/col/display_col and 0-based UTF-8 byte offsets (relative to BOM-stripped source).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default, serde::Serialize, serde::Deserialize)]
pub struct SourceSpan {
    pub line: u32,
    pub end_line: u32,
    pub col: u32,
    pub end_col: u32,
    pub display_col: u32,
    pub byte_start: u32,
    pub byte_end: u32,
}

impl SourceSpan {
    pub const fn point(line: u32, col: u32, display_col: u32, byte_offset: u32) -> Self {
        Self {
            line,
            end_line: line,
            col,
            end_col: col.saturating_add(1),
            display_col,
            byte_start: byte_offset,
            byte_end: byte_offset,
        }
    }
}
