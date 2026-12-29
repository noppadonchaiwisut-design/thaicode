//! Canonical ThaiCode Error Taxonomy (`E101–E799`) & Additive JSON Diagnostics.

use alloc::boxed::Box;
use alloc::format;
use alloc::string::{String, ToString};
use alloc::vec::Vec;
use serde::{Deserialize, Serialize};

use crate::{ExitCode, SourceSpan};

pub const MAX_EXPECTED_ITEMS: usize = 5;
pub const MAX_JSON_DIAGNOSTICS: usize = 5;
pub const MAX_CAUSE_DEPTH: usize = 4;
pub const MAX_SECONDARY_SPANS: usize = 4;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum Applicability {
    MachineApplicable,
    MaybeIncorrect,
    HasPlaceholders,
    Unspecified,
}

impl Default for Applicability {
    fn default() -> Self {
        Self::Unspecified
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SecondarySpan {
    pub file: Option<String>,
    pub span: SourceSpan,
    pub label: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DiagnosticCause {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub code: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reason_key: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub message: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub primary_code: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub cause: Option<Box<DiagnosticCause>>,
}

/// CLI Contract v1.0 + v1.0.2/v1.1/v1.2/v2.0 Additive JSON diagnostic.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Diagnostic {
    pub code: String,
    pub severity: String,
    pub stage: String,
    pub message: String,
    pub file: Option<String>,
    pub span: Option<SourceSpan>,
    pub hint: String,
    pub found: Option<String>,
    pub expected: Vec<String>,
    pub applicability: Applicability,
    pub replacement: Option<String>,
    pub doc_ref: Option<String>,
    pub secondary_span: Option<SecondarySpan>,
    pub secondary_spans: Vec<SecondarySpan>,
    pub reason_key: Option<String>,
    pub category: Option<String>,
    pub retryable: bool,
    pub upstream: Option<serde_json::Value>,
    pub cause: Option<DiagnosticCause>,
}

impl Diagnostic {
    pub fn new(
        code: impl Into<String>,
        stage: impl Into<String>,
        message: impl Into<String>,
        hint: impl Into<String>,
    ) -> Self {
        let code_str = code.into();
        let doc_ref = default_doc_ref_for_code(&code_str);
        Self {
            code: code_str,
            severity: "error".to_string(),
            stage: stage.into(),
            message: message.into(),
            file: None,
            span: None,
            hint: hint.into(),
            found: None,
            expected: Vec::new(),
            applicability: Applicability::Unspecified,
            replacement: None,
            doc_ref,
            secondary_span: None,
            secondary_spans: Vec::new(),
            reason_key: None,
            category: None,
            retryable: false,
            upstream: None,
            cause: None,
        }
    }

    pub fn with_span(mut self, file: Option<String>, span: SourceSpan) -> Self {
        self.file = file;
        self.span = Some(span);
        self
    }

    pub fn with_meta(
        mut self,
        category: impl Into<String>,
        reason_key: impl Into<String>,
        retryable: bool,
    ) -> Self {
        self.category = Some(category.into());
        self.reason_key = Some(reason_key.into());
        self.retryable = retryable;
        self
    }

    pub fn exit_code(&self) -> ExitCode {
        exit_code_for_error(&self.code)
    }
}

/// Validates whether `code` is in the canonical `E101–E899` language/tooling range.
pub fn is_canonical_lang_error_code(code: &str) -> bool {
    let bytes = code.as_bytes();
    if bytes.len() != 4 || bytes[0] != b'E' {
        return false;
    }
    let d1 = bytes[1];
    let d2 = bytes[2];
    let d3 = bytes[3];
    (b'1'..=b'8').contains(&d1) && d2.is_ascii_digit() && d3.is_ascii_digit()
}

pub fn default_doc_ref_for_code(code: &str) -> Option<String> {
    if is_canonical_lang_error_code(code) {
        Some(format!("docs/ai/errors.md#{}", code.to_ascii_lowercase()))
    } else if code.starts_with("THC-") {
        Some("docs/ai/errors.md#cli-io-os--internal-exit-codes".to_string())
    } else {
        None
    }
}

/// Maps any ThaiCode error code (`E101–E899` / `THC-*`) to `CLI Contract v1.0` exit codes.
pub fn exit_code_for_error(code: &str) -> ExitCode {
    match code {
        // Explicit sandbox fuel/timeout & plugin epoch/fuel timeout
        "E701" | "E721" | "E723" | "THC-CLI-TIMEOUT" => ExitCode::Timeout,
        // Formatter fail-closed, VM heap/bytecode internal, plugin OOM/fallback, registry sig,
        // v2.1 Fail-Closed pkg integrity/extraction, grapheme boundary invariant, MCP tool tamper, strict sig fail
        "E640" | "E641" | "E702" | "E703" | "E722" | "E725" | "E781" | "E806" | "E807"
        | "E808" | "E821" | "E840" | "E862" => ExitCode::InternalError,
        // Test runner temp cleanup OS error & dual-engine OS binary missing
        "E655" | "E782" => ExitCode::OsError,
        // Test runner only-flag leak / bailout
        "E653" => ExitCode::Panic,
        c if c.starts_with("THC-CLI-") => ExitCode::UsageError,
        c if c.starts_with("THC-IO-") => ExitCode::IoError,
        c if c.starts_with("THC-INT-PANIC") => ExitCode::Panic,
        c if c.starts_with("THC-INT-") => ExitCode::InternalError,
        c if c.starts_with("THC-OS-") || c.starts_with("THC-SEC-") => ExitCode::OsError,
        // All standard language/stdlib/v1.2/v2.0/v2.1 user code errors (E101–E899) -> 65
        c if is_canonical_lang_error_code(c) => ExitCode::CodeError,
        _ => ExitCode::InternalError,
    }
}

/// v2.0.0 new disjoint error range constants (`E700–E799`).
pub const V20_ERROR_RANGE: (u16, u16) = (700, 799);

/// Active v2.0.0 error code metadata (`code`, `category`, `stage`, `retryable`).
pub const V20_ERROR_CATALOG: &[(&str, &str, &str, bool)] = &[
    ("E701", "vm_runtime", "runtime", false),
    ("E702", "vm_runtime", "runtime", false),
    ("E703", "vm_runtime", "runtime", false),
    ("E720", "plugin", "plugin", false),
    ("E721", "plugin", "plugin", false),
    ("E722", "plugin", "plugin", false),
    ("E723", "plugin", "plugin", true),
    ("E724", "plugin", "plugin", false),
    ("E725", "plugin", "plugin", false),
    ("E740", "concurrency", "runtime", false),
    ("E741", "concurrency", "runtime", false),
    ("E742", "concurrency", "runtime", false),
    ("E743", "concurrency", "runtime", false),
    ("E744", "concurrency", "platform", false),
    ("E760", "protocol", "protocol", false),
    ("E761", "protocol", "protocol", false),
    ("E762", "protocol", "protocol", false),
    ("E763", "protocol", "protocol", false),
    ("E780", "registry_engine", "registry", false),
    ("E781", "registry_engine", "registry", false),
    ("E782", "registry_engine", "engine", false),
    ("E783", "registry_engine", "registry", false),
];

/// v2.1.0 new disjoint error range constants (`E800–E899`; `E880–E899` reserved for v2.2.0).
pub const V21_ERROR_RANGE: (u16, u16) = (800, 899);

/// Active v2.1.0 error code metadata (`code`, `category`, `stage`, `retryable`).
pub const V21_ERROR_CATALOG: &[(&str, &str, &str, bool)] = &[
    ("E800", "pkg_lock", "pkg_lock", false),
    ("E801", "pkg_lock", "pkg_lock", false),
    ("E802", "pkg_lock", "pkg_lock", false),
    ("E803", "pkg_lock", "pkg_lock", false),
    ("E804", "pkg_lock", "pkg_lock", false),
    ("E805", "pkg_lock", "pkg_lock", true),
    ("E806", "pkg_lock", "pkg_lock", false),
    ("E807", "pkg_lock", "pkg_lock", false),
    ("E808", "pkg_lock", "pkg_lock", false),
    ("E809", "pkg_lock", "pkg_lock", false),
    ("E820", "bilingual_ir", "bilingual_ir", false),
    ("E821", "bilingual_ir", "bilingual_ir", false),
    ("E822", "bilingual_ir", "bilingual_ir", true),
    ("E840", "agent_mcp", "agent_mcp", false),
    ("E841", "agent_mcp", "agent_mcp", false),
    ("E842", "agent_mcp", "agent_mcp", false),
    ("E843", "agent_mcp", "agent_mcp", false),
    ("E860", "crypto_wit", "crypto_wit", false),
    ("E861", "crypto_wit", "crypto_wit", false),
    ("E862", "crypto_wit", "crypto_wit", false),
];

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn v20_and_v21_error_ranges_are_disjoint_and_exit_codes_exact() {
        assert_eq!(V20_ERROR_CATALOG.len(), 22);
        assert_eq!(V21_ERROR_CATALOG.len(), 20);
        // Existing E101-E799 critical exit codes remain unchanged
        assert_eq!(exit_code_for_error("E640"), ExitCode::InternalError);
        assert_eq!(exit_code_for_error("E653"), ExitCode::Panic);
        assert_eq!(exit_code_for_error("E655"), ExitCode::OsError);
        assert_eq!(exit_code_for_error("E701"), ExitCode::Timeout);
        assert_eq!(exit_code_for_error("E721"), ExitCode::Timeout);
        assert_eq!(exit_code_for_error("E723"), ExitCode::Timeout);
        assert_eq!(exit_code_for_error("E763"), ExitCode::CodeError);
        assert_eq!(exit_code_for_error("E780"), ExitCode::CodeError);
        assert_eq!(exit_code_for_error("E782"), ExitCode::OsError);
        // New v2.1.0 E800-E862 exit codes
        for &(code, _, _, _) in V21_ERROR_CATALOG {
            assert!(is_canonical_lang_error_code(code), "invalid code {}", code);
            let expected = match code {
                "E806" | "E807" | "E808" | "E821" | "E840" | "E862" => ExitCode::InternalError,
                _ => ExitCode::CodeError,
            };
            assert_eq!(exit_code_for_error(code), expected, "wrong exit code for {}", code);
        }
    }
}
