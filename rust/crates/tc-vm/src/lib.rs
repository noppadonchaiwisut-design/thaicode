//! `tc-vm` — Stackless 32-bit Register VM (`const DEBUG: bool`), Indexed Slot-Arena +
//! STW Tri-Color Mark-Sweep GC, `ThaiString`, `ThaiDict`, `BigInt` (`32,768` bits),
//! Deterministic Fuel Metering, `ModuleRegistry` SCC Rollback, and `TaskScope`.

#![no_std]
#![forbid(unsafe_code)]

extern crate alloc;

pub mod bigint;
pub mod builtins_core;
pub mod dict;
pub mod heap;
pub mod resource;
pub mod string;
pub mod vm;

pub use heap::{ClosureObj, GcHeap, HeapObject, ModuleObj, UpvalueObj};
pub use vm::{BuiltinFn, DebugAction, DebugHook, FrameSnapshot, Vm};

pub const VM_ENGINE_NAME: &str = "rust";
