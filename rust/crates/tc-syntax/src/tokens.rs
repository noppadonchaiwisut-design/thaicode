//! Token definitions and the 21 locked NFC ThaiCode keywords.

use alloc::string::String;
use tc_core::SourceSpan;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum TokenKind {
    // 21 locked NFC Thai keywords
    Let,      // ให้
    If,       // ถ้า
    Elif,     // หรือถ้า
    Else,     // ไม่งั้น
    While,    // ขณะที่
    For,      // สำหรับ
    To,       // ถึง
    Break,    // หยุด
    Continue, // ข้าม
    Func,     // นิยาม
    Return,   // คืนค่า
    End,      // จบ
    And,      // และ
    Or,       // หรือ
    Not,      // ไม่
    True,     // จริง
    False,    // เท็จ
    Nil,      // ว่าง
    Import,   // นำเข้า
    From,     // จาก
    As,       // เป็น

    // Identifiers and literals
    Ident,
    IntLit,
    FloatLit,
    StringLit,

    // Operators (13)
    Plus,     // +
    Minus,    // -
    Star,     // *
    Slash,    // /
    Percent,  // %
    StarStar, // **
    Assign,   // =
    Eq,       // ==
    Neq,      // !=
    Lt,       // <
    Gt,       // >
    Lte,      // <=
    GTE,      // >=

    // Delimiters (9)
    LParen,   // (
    RParen,   // )
    LBracket, // [
    RBracket, // ]
    LBrace,   // {
    RBrace,   // }
    Colon,    // :
    Comma,    // ,
    Dot,      // .

    // Structure
    Newline,
    Eof,
}

#[derive(Debug, Clone, PartialEq)]
pub enum LiteralValue {
    None,
    Bool(bool),
    Int(i64),
    /// Arbitrary-precision decimal digits for integers exceeding i64 (up to 4,300 digits).
    BigInt(String),
    Float(f64),
    Str(String),
}

#[derive(Debug, Clone, PartialEq)]
pub struct Token {
    pub kind: TokenKind,
    pub lexeme: String,
    pub literal: LiteralValue,
    pub span: SourceSpan,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CommentTrivia {
    pub text: String,
    pub span: SourceSpan,
    pub is_trailing: bool,
}

/// Exact lookup of the 21 locked canonical NFC keywords.
pub fn lookup_keyword(nfc_ident: &str) -> Option<TokenKind> {
    match nfc_ident {
        "ให้" => Some(TokenKind::Let),
        "ถ้า" => Some(TokenKind::If),
        "หรือถ้า" => Some(TokenKind::Elif),
        "ไม่งั้น" => Some(TokenKind::Else),
        "ขณะที่" => Some(TokenKind::While),
        "สำหรับ" => Some(TokenKind::For),
        "ถึง" => Some(TokenKind::To),
        "หยุด" => Some(TokenKind::Break),
        "ข้าม" => Some(TokenKind::Continue),
        "นิยาม" => Some(TokenKind::Func),
        "คืนค่า" => Some(TokenKind::Return),
        "จบ" => Some(TokenKind::End),
        "และ" => Some(TokenKind::And),
        "หรือ" => Some(TokenKind::Or),
        "ไม่" => Some(TokenKind::Not),
        "จริง" => Some(TokenKind::True),
        "เท็จ" => Some(TokenKind::False),
        "ว่าง" => Some(TokenKind::Nil),
        "นำเข้า" => Some(TokenKind::Import),
        "จาก" => Some(TokenKind::From),
        "เป็น" => Some(TokenKind::As),
        _ => None,
    }
}

pub const ALL_KEYWORDS: [&str; 21] = [
    "ให้", "ถ้า", "หรือถ้า", "ไม่งั้น", "ขณะที่", "สำหรับ", "ถึง", "หยุด", "ข้าม",
    "นิยาม", "คืนค่า", "จบ", "และ", "หรือ", "ไม่", "จริง", "เท็จ", "ว่าง", "นำเข้า",
    "จาก", "เป็น",
];
