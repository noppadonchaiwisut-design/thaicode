//! `tc-compiler` — Static Lexical Resolver (`E251–E255`), Escape Analysis,
//! and 32-bit Register Bytecode Compiler with RLE Line Side-Table.

#![no_std]
#![forbid(unsafe_code)]

extern crate alloc;

pub mod bytecode;
pub mod compiler;
pub mod resolver;

pub use bytecode::{CompiledProgram, ConstValue, FunctionProto, Inst, Op, UpvalueDesc};
pub use compiler::compile_source;
pub use resolver::{resolve_program, ResolvedInfo};

pub const BYTECODE_VERSION: u16 = 1;
