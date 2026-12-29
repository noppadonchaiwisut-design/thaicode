//! `tc-syntax` — Lexer, Lossless CST, Flat-Arena AST, Pratt Parser, Formatter (`thc fmt`),
//! and Deprecation Migrator (`thc check --migrate`).

#![no_std]
#![forbid(unsafe_code)]

extern crate alloc;

pub mod ast;
pub mod cst;
pub mod fmt;
pub mod lexer;
pub mod migrate;
pub mod parser;
pub mod tokens;

pub const KEYWORD_COUNT: usize = 21;
