//! `tc-stdlib` — All 8 Built-in Thai Standard Library Modules (57 functions) +
//! Callable Module `ทดสอบ` + Structured Concurrency `มาตรฐาน/พร้อมกัน`.
//!
//! Strictly `#![no_std]` + `alloc` and `#![forbid(unsafe_code)]`.

#![no_std]
#![forbid(unsafe_code)]

extern crate alloc;

pub mod collation;
pub mod mod_baht;
pub mod mod_bytes;
pub mod mod_date;
pub mod mod_db;
pub mod mod_file;
pub mod mod_json;
pub mod mod_resource;
pub mod mod_test;
pub mod mod_web;
pub mod options;

use tc_core::SourceSpan;
use tc_vm::Vm;

pub const STDLIB_MODULE_COUNT: usize = 8;

/// Registers all 8 standard library modules (`มาตรฐาน/*`), `มาตรฐาน/พร้อมกัน`, and global callable `ทดสอบ`.
pub fn register_all_stdlib(vm: &mut Vm) {
    vm.register_stdlib_module(mod_file::MODULE_NAME_FILE, mod_file::create_file_module);
    vm.register_stdlib_module(mod_json::MODULE_NAME_JSON, mod_json::create_json_module);
    vm.register_stdlib_module(mod_date::MODULE_NAME_DATE, mod_date::create_date_module);
    vm.register_stdlib_module(mod_baht::MODULE_NAME_BAHT, mod_baht::create_baht_module);
    vm.register_stdlib_module(mod_bytes::MODULE_NAME_BYTES, mod_bytes::create_bytes_module);
    vm.register_stdlib_module(mod_resource::MODULE_NAME_RESOURCE, mod_resource::create_resource_module);
    vm.register_stdlib_module(mod_db::MODULE_NAME_DB, mod_db::create_db_module);
    vm.register_stdlib_module(mod_web::MODULE_NAME_WEB, mod_web::create_web_module);
    vm.register_stdlib_module(mod_resource::MODULE_NAME_CONCURRENCY, mod_resource::create_concurrency_module);
    vm.register_stdlib_module(mod_test::MODULE_NAME_TEST, mod_test::create_test_module);

    // Also expose global callable module `ทดสอบ` (Zero-New-Keyword v1.2.0)
    if let Ok(tid) = mod_test::create_test_module(vm, SourceSpan::point(1, 1, 1, 0)) {
        vm.define_global(alloc::string::String::from("ทดสอบ"), tc_core::value::Value::Obj(tid));
    }
}
