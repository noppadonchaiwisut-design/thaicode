#![no_main]
use core::num::NonZeroU64;
use libfuzzer_sys::fuzz_target;

fuzz_target!(|data: &[u8]| {
    if let Ok(src) = core::str::from_utf8(data) {
        if let Ok(prog) = tc_compiler::compiler::compile_source(src) {
            let mut limits = tc_core::limits::SecurityLimitsConfig::wasm_or_lsp_defaults();
            limits.explicit_fuel_limit = NonZeroU64::new(50_000);
            let mut vm = tc_vm::Vm::new(limits);
            tc_stdlib::register_all_stdlib(&mut vm);
            let mut host = tc_core::host::MemoryHost::default();
            let _ = vm.execute_program(prog, Some(String::from("<fuzz>.thc")), &mut host);
        }
    }
});
