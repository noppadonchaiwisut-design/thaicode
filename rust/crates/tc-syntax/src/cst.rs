//! Lossless Concrete Syntax Tree (CST) for LSP 3.17 incremental queries & formatting.
//!
//! Preserves 100% of source bytes (whitespace, comments, tokens, error spans) in flat
//! indexed vectors without recursive `Box`/`Rc` allocation.

use alloc::string::String;
use alloc::vec::Vec;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum CstKind {
    Root,
    Statement,
    Whitespace,
    Newline,
    Comment,
    Keyword,
    Identifier,
    Number,
    StringLit,
    Operator,
    Delimiter,
    ErrorSpan,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CstToken {
    pub kind: CstKind,
    pub byte_start: u32,
    pub byte_end: u32,
}

#[derive(Debug, Clone)]
pub struct CstTree {
    pub tokens: Vec<CstToken>,
    pub content_len: u32,
}

impl CstTree {
    /// Build a 100% byte-lossless CST stream directly from BOM-stripped source content.
    /// Every byte `[0..content.len()]` is covered contiguously without gaps or overlaps.
    pub fn from_source(content: &str) -> Self {
        let mut tokens = Vec::new();
        let bytes = content.as_bytes();
        let n = bytes.len();
        let mut i = 0usize;

        while i < n {
            let start = i;
            let b = bytes[i];
            if b == b' ' || b == b'\t' {
                while i < n && (bytes[i] == b' ' || bytes[i] == b'\t') {
                    i = i.saturating_add(1);
                }
                tokens.push(CstToken {
                    kind: CstKind::Whitespace,
                    byte_start: start as u32,
                    byte_end: i as u32,
                });
                continue;
            }
            if b == b'\r' || b == b'\n' {
                if b == b'\r' && i.saturating_add(1) < n && bytes[i.saturating_add(1)] == b'\n' {
                    i = i.saturating_add(2);
                } else {
                    i = i.saturating_add(1);
                }
                tokens.push(CstToken {
                    kind: CstKind::Newline,
                    byte_start: start as u32,
                    byte_end: i as u32,
                });
                continue;
            }
            if b == b'/' && i.saturating_add(1) < n && bytes[i.saturating_add(1)] == b'/' {
                i = i.saturating_add(2);
                while i < n && bytes[i] != b'\r' && bytes[i] != b'\n' {
                    i = i.saturating_add(1);
                }
                tokens.push(CstToken {
                    kind: CstKind::Comment,
                    byte_start: start as u32,
                    byte_end: i as u32,
                });
                continue;
            }
            if b == b'"' || b == b'\'' {
                let q = b;
                i = i.saturating_add(1);
                while i < n && bytes[i] != b'\r' && bytes[i] != b'\n' {
                    if bytes[i] == b'\\' && i.saturating_add(1) < n {
                        i = i.saturating_add(2);
                        continue;
                    }
                    if bytes[i] == q {
                        i = i.saturating_add(1);
                        break;
                    }
                    i = i.saturating_add(1);
                }
                tokens.push(CstToken {
                    kind: CstKind::StringLit,
                    byte_start: start as u32,
                    byte_end: i as u32,
                });
                continue;
            }
            if b.is_ascii_digit() {
                while i < n && (bytes[i].is_ascii_digit() || bytes[i] == b'.') {
                    i = i.saturating_add(1);
                }
                tokens.push(CstToken {
                    kind: CstKind::Number,
                    byte_start: start as u32,
                    byte_end: i as u32,
                });
                continue;
            }
            if matches!(b, b'(' | b')' | b'[' | b']' | b'{' | b'}' | b':' | b',' | b'.') {
                i = i.saturating_add(1);
                tokens.push(CstToken {
                    kind: CstKind::Delimiter,
                    byte_start: start as u32,
                    byte_end: i as u32,
                });
                continue;
            }
            if matches!(b, b'+' | b'-' | b'*' | b'/' | b'%' | b'=' | b'!' | b'<' | b'>') {
                i = i.saturating_add(1);
                if i < n && matches!((b, bytes[i]), (b'*', b'*') | (b'=' | b'!' | b'<' | b'>', b'=')) {
                    i = i.saturating_add(1);
                }
                tokens.push(CstToken {
                    kind: CstKind::Operator,
                    byte_start: start as u32,
                    byte_end: i as u32,
                });
                continue;
            }
            // Identifier or Thai word (advance by full UTF-8 chars until separator)
            let rest = &content[start..];
            let mut rel = 0usize;
            for ch in rest.chars() {
                if ch.is_ascii_whitespace()
                    || matches!(
                        ch,
                        '(' | ')' | '[' | ']' | '{' | '}' | ':' | ',' | '.'
                        | '+' | '-' | '*' | '/' | '%' | '=' | '!' | '<' | '>'
                        | '"' | '\''
                    )
                {
                    break;
                }
                rel = rel.saturating_add(ch.len_utf8());
            }
            if rel == 0 {
                // Single unrecognized UTF-8 scalar
                let step = rest.chars().next().map(|c| c.len_utf8()).unwrap_or(1);
                i = start.saturating_add(step);
                tokens.push(CstToken {
                    kind: CstKind::ErrorSpan,
                    byte_start: start as u32,
                    byte_end: i as u32,
                });
            } else {
                i = start.saturating_add(rel);
                let slice = &content[start..i];
                let kind = if crate::tokens::lookup_keyword(slice).is_some() {
                    CstKind::Keyword
                } else {
                    CstKind::Identifier
                };
                tokens.push(CstToken {
                    kind,
                    byte_start: start as u32,
                    byte_end: i as u32,
                });
            }
        }

        Self {
            tokens,
            content_len: u32::try_from(n).unwrap_or(u32::MAX),
        }
    }

    /// Reconstruct exact original text (lossless invariant: `reconstruct(src) == src`).
    pub fn reconstruct(&self, content: &str) -> String {
        let mut out = String::with_capacity(content.len());
        for tok in &self.tokens {
            out.push_str(&content[tok.byte_start as usize..tok.byte_end as usize]);
        }
        out
    }

    /// Find token covering a content byte offset (used by LSP Hover / Go-to-Definition).
    pub fn token_at_offset(&self, byte_offset: u32) -> Option<CstToken> {
        let idx = self
            .tokens
            .binary_search_by(|tok| {
                if byte_offset < tok.byte_start {
                    core::cmp::Ordering::Greater
                } else if byte_offset >= tok.byte_end {
                    core::cmp::Ordering::Less
                } else {
                    core::cmp::Ordering::Equal
                }
            })
            .ok()?;
        Some(self.tokens[idx])
    }
}
