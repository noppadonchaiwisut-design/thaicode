//! 32-bit Register VM Bytecode format, Constant Pool, Upvalue Descriptors, and RLE Line Side-Table.

use alloc::string::String;
use alloc::vec::Vec;
use tc_core::SourceSpan;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum Op {
    LoadConst = 0,     // A = dst, Bx = const_idx
    LoadNull = 1,      // A = dst
    LoadBool = 2,      // A = dst, B = 0|1
    Move = 3,          // A = dst, B = src
    GetGlobal = 4,     // A = dst, Bx = name_const
    SetGlobal = 5,     // A = src, Bx = name_const
    DefineGlobal = 6,  // A = src, Bx = name_const
    GetUpval = 7,      // A = dst, B = upval_idx
    SetUpval = 8,      // A = src, B = upval_idx
    CloseUpvals = 9,   // A = from_reg
    Add = 10,          // A = dst, B = lhs, C = rhs
    Sub = 11,
    Mul = 12,
    Div = 13,
    Mod = 14,
    Pow = 15,
    Eq = 16,
    Neq = 17,
    Lt = 18,
    Gt = 19,
    Lte = 20,
    Gte = 21,
    Neg = 22,          // A = dst, B = src
    Pos = 23,
    Not = 24,
    Jump = 25,         // sBx (signed 16-bit relative offset from next pc)
    JumpIfFalse = 26,  // A = cond_reg, sBx = relative offset
    JumpIfTrue = 27,   // A = cond_reg, sBx = relative offset
    LoopBack = 28,     // Bx = backward jump distance (charges back-edge fuel!)
    NewList = 29,      // A = dst, B = start_reg, C = count
    NewDict = 30,      // A = dst, B = start_reg, C = pair_count
    GetIndex = 31,     // A = dst, B = target, C = index
    SetIndex = 32,     // A = target, B = index, C = value
    GetAttr = 33,      // A = dst, B = target, C = name_const_u8
    GetAttrWide = 34,  // A = dst, B = target; next word = name_const_u32
    Closure = 35,      // A = dst, Bx = proto_idx
    Call = 36,         // A = dst (callee at A, args at A+1..A+1+B), B = argc
    Return = 37,       // A = val_reg, B = has_val (0|1)
    Import = 38,       // A = spec_const_u8, B = alias_const_u8 (or wide via ConstPair)
    FromImport = 39,   // Bx = FromImportSpec const_idx
    ForInit = 40,      // A = hidden_reg (start at A, end at A+1 -> validates strict ints)
    ForCheck = 41,     // A = hidden_reg (checks hidden <= end at A+1), sBx = exit jump
    ForStep = 42,      // A = hidden_reg (hidden = hidden + 1)
    FuelCharge = 43,   // Bx = fuel units (basic-block pre-charge)
}

/// Packed 32-bit Register VM Instruction (`op:8 | a:8 | b:8 | c:8` or `op:8 | a:8 | bx:16`).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Inst(pub u32);

impl Inst {
    #[inline]
    pub const fn abc(op: Op, a: u8, b: u8, c: u8) -> Self {
        Self(
            ((op as u32) << 24)
                | ((a as u32) << 16)
                | ((b as u32) << 8)
                | (c as u32),
        )
    }

    #[inline]
    pub const fn abx(op: Op, a: u8, bx: u16) -> Self {
        Self(((op as u32) << 24) | ((a as u32) << 16) | (bx as u32))
    }

    #[inline]
    pub const fn asbx(op: Op, a: u8, sbx: i16) -> Self {
        Self::abx(op, a, sbx as u16)
    }

    #[inline]
    pub const fn op_byte(self) -> u8 {
        (self.0 >> 24) as u8
    }

    #[inline]
    pub const fn a(self) -> u8 {
        ((self.0 >> 16) & 0xFF) as u8
    }

    #[inline]
    pub const fn b(self) -> u8 {
        ((self.0 >> 8) & 0xFF) as u8
    }

    #[inline]
    pub const fn c(self) -> u8 {
        (self.0 & 0xFF) as u8
    }

    #[inline]
    pub const fn bx(self) -> u16 {
        (self.0 & 0xFFFF) as u16
    }

    #[inline]
    pub const fn sbx(self) -> i16 {
        (self.0 & 0xFFFF) as i16
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum ConstValue {
    Int(i64),
    BigInt(String),
    Float(f64),
    Str(String),
    ImportPair { specifier: String, alias: String },
    FromImportSpec { specifier: String, items: Vec<(String, Option<String>)> },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct UpvalueDesc {
    pub is_local: bool,
    pub index: u8,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RleLineRun {
    pub line: u32,
    pub count: u32,
}

#[derive(Debug, Clone)]
pub struct FunctionProto {
    pub name: String,
    pub params: Vec<String>,
    pub constants: Vec<ConstValue>,
    pub code: Vec<Inst>,
    pub spans: Vec<SourceSpan>,
    pub rle_lines: Vec<RleLineRun>,
    pub upvalues: Vec<UpvalueDesc>,
    pub local_names: Vec<(u8, String)>,
    pub max_regs: u8,
    pub decl_span: SourceSpan,
}

impl FunctionProto {
    pub fn new(name: String, params: Vec<String>, decl_span: SourceSpan) -> Self {
        Self {
            name,
            params,
            constants: Vec::new(),
            code: Vec::new(),
            spans: Vec::new(),
            rle_lines: Vec::new(),
            upvalues: Vec::new(),
            local_names: Vec::new(),
            max_regs: 0,
            decl_span,
        }
    }

    pub fn emit(&mut self, inst: Inst, span: SourceSpan) -> usize {
        let pc = self.code.len();
        self.code.push(inst);
        self.spans.push(span);
        if let Some(last) = self.rle_lines.last_mut() {
            if last.line == span.line {
                last.count = last.count.saturating_add(1);
            } else {
                self.rle_lines.push(RleLineRun { line: span.line, count: 1 });
            }
        } else {
            self.rle_lines.push(RleLineRun { line: span.line, count: 1 });
        }
        pc
    }

    pub fn line_for_pc(&self, pc: usize) -> u32 {
        let mut acc = 0usize;
        for run in &self.rle_lines {
            let next = acc.saturating_add(run.count as usize);
            if pc < next {
                return run.line;
            }
            acc = next;
        }
        self.decl_span.line
    }

    pub fn first_pc_for_line(&self, target_line: u32) -> Option<usize> {
        let mut acc = 0usize;
        for run in &self.rle_lines {
            if run.line == target_line {
                return Some(acc);
            }
            acc = acc.saturating_add(run.count as usize);
        }
        None
    }
}

#[derive(Debug, Clone)]
pub struct CompiledProgram {
    pub protos: Vec<FunctionProto>,
    pub main_proto: usize,
}
