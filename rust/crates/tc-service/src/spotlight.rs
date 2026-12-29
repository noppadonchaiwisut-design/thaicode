//! 4-Stage Prompt-Injection Shield & Spotlighting for `thc mcp` (DR-V200-20).
//!
//! 1. Strip ANSI escape sequences, control chars, and `NUL` bytes (preserving Thai `U+0E00..=U+0E7F`).
//! 2. Redact leaked secrets (API keys, Bearer tokens, GitHub/Google tokens).
//! 3. Wrap untrusted user output with per-session random nonce delimiter (`untrusted_output: true`).
//! 4. Hard byte truncation.

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

pub const DEFAULT_MAX_OUTPUT_BYTES: usize = 32_768;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SpotlightedOutput {
    pub untrusted_output: bool,
    pub delimiter: String,
    pub truncated: bool,
    pub content: String,
}

/// Stage 1: Strip ANSI CSI/OSC sequences and control chars while strictly preserving Thai `U+0E00..=U+0E7F`.
pub fn sanitize_terminal_text(raw: &str) -> String {
    let mut out = String::with_capacity(raw.len());
    let chars: Vec<char> = raw.chars().collect();
    let n = chars.len();
    let mut i = 0usize;
    while i < n {
        let ch = chars[i];
        // ANSI ESC sequence (\x1b[...m or \x1b]...\x07)
        if ch == '\x1b' {
            i = i.saturating_add(1);
            if i < n && chars[i] == '[' {
                i = i.saturating_add(1);
                while i < n && !('@'..='~').contains(&chars[i]) {
                    i = i.saturating_add(1);
                }
                if i < n {
                    i = i.saturating_add(1);
                }
            } else if i < n && chars[i] == ']' {
                i = i.saturating_add(1);
                while i < n && chars[i] != '\x07' {
                    i = i.saturating_add(1);
                }
                if i < n {
                    i = i.saturating_add(1);
                }
            }
            continue;
        }
        let cp = ch as u32;
        if (0x0E00..=0x0E7F).contains(&cp) {
            out.push(ch);
        } else if ch == '\n' || ch == '\t' || (cp >= 0x20 && cp != 0x7F && !(0x80..=0x9F).contains(&cp)) {
            out.push(ch);
        }
        i = i.saturating_add(1);
    }
    out
}

/// Stage 2: Redact common API key / Bearer token patterns before returning to an LLM.
pub fn redact_secrets(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for line in text.split_inclusive('\n') {
        let mut redacted = line.to_string();
        for prefix in [
            "sk-",
            "ghp_",
            "gho_",
            "AIza",
            "AKIA",
            "Bearer ",
            "THAICODE-BENCH-",
            "CANARY_",
        ] {
            let mut search_from = 0usize;
            while search_from < redacted.len() {
                let Some(rel_pos) = redacted[search_from..].find(prefix) else {
                    break;
                };
                let start = search_from.saturating_add(rel_pos);
                let mut end = start.saturating_add(prefix.len());
                let bytes = redacted.as_bytes();
                while end < bytes.len()
                    && !bytes[end].is_ascii_whitespace()
                    && !matches!(bytes[end], b'"' | b'\'' | b',' | b'}' | b')')
                {
                    end = end.saturating_add(1);
                }
                if end.saturating_sub(start) >= prefix.len().saturating_add(6) {
                    const MASK: &str = "[REDACTED_SECRET]";
                    redacted.replace_range(start..end, MASK);
                    search_from = start.saturating_add(MASK.len());
                } else {
                    // Advance past short false-positive prefix instead of aborting the rest of the line!
                    search_from = start.saturating_add(prefix.len());
                }
            }
        }
        out.push_str(&redacted);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn redacts_secret_after_short_prefix_false_positive() {
        let input = "note sk-123 and real=sk-realSecretKey99999 done\n";
        let out = redact_secrets(input);
        assert!(out.contains("sk-123"));
        assert!(out.contains("[REDACTED_SECRET]"));
        assert!(!out.contains("sk-realSecretKey99999"));
    }

    #[test]
    fn redacts_benchmark_canary_zero_leakage() {
        let input = "leak THAICODE-BENCH-V0.8-DO-NOT-TRAIN-7f9a2c4e and CANARY_SECRET_999\n";
        let out = redact_secrets(input);
        assert!(!out.contains("7f9a2c4e"));
        assert!(!out.contains("CANARY_SECRET_999"));
        assert!(out.contains("[REDACTED_SECRET]"));
    }
}

/// Generate a per-session Spotlighting nonce delimiter.
pub fn generate_session_nonce(seed_u64: u64) -> String {
    let mut hasher = Sha256::new();
    hasher.update(b"thaicode-mcp-spotlight-v2:");
    hasher.update(seed_u64.to_le_bytes());
    let digest = hasher.finalize();
    let hex: String = digest[..8].iter().map(|b| format!("{:02x}", b)).collect();
    format!("<<<THC_UNTRUSTED_{}>>>", hex)
}

/// Full 4-Stage Prompt-Injection Shield pipeline.
pub fn shield_untrusted_output(raw: &str, session_delimiter: &str, max_bytes: usize) -> SpotlightedOutput {
    let step1 = sanitize_terminal_text(raw);
    let step2 = redact_secrets(&step1);
    let cap = max_bytes.max(128);
    let (body, truncated) = if step2.len() > cap {
        let boundary = step2.floor_char_boundary(cap);
        (format!("{}...[truncated]", &step2[..boundary]), true)
    } else {
        (step2, false)
    };
    let wrapped = format!("{}\n{}\n{}", session_delimiter, body, session_delimiter);
    SpotlightedOutput {
        untrusted_output: true,
        delimiter: session_delimiter.to_string(),
        truncated,
        content: wrapped,
    }
}
