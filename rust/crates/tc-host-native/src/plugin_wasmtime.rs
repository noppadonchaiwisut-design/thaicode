//! Wasmtime 48.0.x LTS Hardened Plugin Sandbox (`Cranelift`-only, Zero `Winch`, DR-V200-18 / DR-V21-10 / DR-V22-WT-01).
//!
//! Enforces:
//! - Explicit Cranelift compiler backend (never Winch — avoids Wasmtime Winch memory-safety CVEs)
//! - Explicit `signals_based_traps(true)` (mitigates disabled-signal SIGSEGV class e.g. `CVE-2026-24116`)
//! - Explicit `WasmBacktraceDetails::Disable` (blocks `WASMTIME_BACKTRACE_DETAILS` env override)
//! - `StoreLimitsBuilder` with `trap_on_grow_failure(true)` (`E722` on OOM / `memory.copy` cap)
//! - Bounded `wasm_backtrace_max_frames` (`<= 32`, prevents OOM-unsafe unbounded Wasm backtraces per DR-V21-10)
//! - Patch-exact `*.cwasm` precompile cache key policy (`cwasm_cache_abi_key` — never reuse across patches)
//! - WIT package version lockstep validation (`E860`)
//! - Epoch Interruption enabled by default (`E721` on infinite loop / wall timeout)
//! - Optional deterministic Fuel Metering (`E723` on fuel exhaustion)
//! - Capability-based Default-Deny host imports (zero implicit network, FS, or env inheritance)
//! - Subprocess JSON-RPC fallback contract (`E725`) for host-native extensions.
//!
//! **Wasmtime Lifecycle Tracking (`v2.1.1` LTS Migration):**
//! Migrated from `wasmtime 52.0.1` (Non-LTS, EOL `2027-02-20`) to `wasmtime 48.0.x LTS`
//! (`>= 48.0.12`, supported until `2028-08-20`) in `v2.1.1`. Next LTS evaluation (`60.x LTS`) is
//! scheduled for Q4 2027.

use std::num::NonZeroUsize;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Duration;
use tc_core::error::Diagnostic;
use tc_core::SourceSpan;
use wasmtime::{
    Config, Engine, Linker, Module, Store, StoreLimits, StoreLimitsBuilder, Strategy, Trap,
    WasmBacktraceDetails,
};

/// Active Wasmtime LTS minor line (`48.0.x`, EOL `2028-08-20`, DR-V22-WT-01).
pub const WASMTIME_LTS_LINE: &str = "48.0";
pub const WASMTIME_LTS_EOL: &str = "2028-08-20";
/// Hard ceiling on captured Wasm backtrace frames (`DR-V21-10` OOM-safe guard).
pub const MAX_BACKTRACE_FRAMES_CEILING: usize = 32;

/// Build a patch-exact cache key for any future `*.cwasm` precompiled artifact (`DR-V22-WT-01`).
/// Precompiled `*.cwasm` files MUST be invalidated and rebuilt on every Wasmtime patch bump.
pub fn cwasm_cache_abi_key(wasmtime_patch_version: &str, target_triple: &str) -> String {
    format!(
        "wasmtime-{}-cranelift-{}",
        wasmtime_patch_version.trim(),
        target_triple.trim()
    )
}

#[derive(Debug, Clone)]
pub struct PluginSandboxConfig {
    pub max_memory_bytes: usize,
    pub max_table_elements: usize,
    pub max_instances: usize,
    pub epoch_timeout_ms: u64,
    pub fuel_limit: Option<u64>,
    pub allow_host_log: bool,
    /// Hard ceiling on captured Wasm backtrace frames (`DR-V21-10` OOM-safe guard).
    pub max_backtrace_frames: usize,
}

impl Default for PluginSandboxConfig {
    fn default() -> Self {
        Self {
            max_memory_bytes: 16 * 1024 * 1024, // 16 MiB default cap
            max_table_elements: 1024,
            max_instances: 4,
            epoch_timeout_ms: 1_000,
            fuel_limit: None,
            allow_host_log: true,
            max_backtrace_frames: 32,
        }
    }
}

/// Validate that a WIT interface contract declares the exact expected package lockstep version (`E860`).
pub fn validate_wit_package_lockstep(wit_source: &str, expected_pkg: &str) -> Result<(), Diagnostic> {
    let sp = SourceSpan::point(1, 1, 1, 0);
    let expected_decl = format!("package {};", expected_pkg.trim());
    for line in wit_source.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with("//") {
            continue;
        }
        if trimmed.starts_with("package ") {
            if trimmed == expected_decl {
                return Ok(());
            }
            return Err(Diagnostic::new(
                "E860",
                "crypto_wit",
                format!(
                    "รุ่นสัญญา WIT ไม่ตรงกันตามกฎ Lockstep: พบ \"{}\" แต่คาดหวัง \"{}\"",
                    trimmed, expected_decl
                ),
                "ตรึงรุ่นแพ็กเกจ WIT ในไฟล์ .wit ให้ตรงกับโฮสต์ Wasmtime",
            )
            .with_span(None, sp)
            .with_meta("crypto_wit", "wit_lockstep_mismatch", false));
        }
    }
    Err(Diagnostic::new(
        "E860",
        "crypto_wit",
        format!("ไม่พบการประกาศ package lockstep \"{}\" ในไฟล์ WIT", expected_decl),
        "ประกาศ package <namespace>:<name>@<semver>; ที่ส่วนหัวของไฟล์ .wit",
    )
    .with_span(None, sp)
    .with_meta("crypto_wit", "wit_lockstep_missing", false))
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PluginSandboxResult {
    pub return_i64: i64,
    pub host_logs: Vec<String>,
    pub fuel_consumed: Option<u64>,
}

struct PluginStoreState {
    limits: StoreLimits,
    logs: Vec<String>,
    allow_log: bool,
}

struct EpochTickerGuard {
    stop_flag: Arc<AtomicBool>,
    handle: Option<std::thread::JoinHandle<()>>,
}

impl EpochTickerGuard {
    fn start(engine: Engine, tick_ms: u64) -> Self {
        let stop_flag = Arc::new(AtomicBool::new(false));
        let stop_clone = Arc::clone(&stop_flag);
        let handle = std::thread::spawn(move || {
            while !stop_clone.load(Ordering::Relaxed) {
                std::thread::sleep(Duration::from_millis(tick_ms));
                engine.increment_epoch();
            }
        });
        Self {
            stop_flag,
            handle: Some(handle),
        }
    }
}

impl Drop for EpochTickerGuard {
    fn drop(&mut self) {
        self.stop_flag.store(true, Ordering::Relaxed);
        if let Some(handle) = self.handle.take() {
            let _ = handle.join();
        }
    }
}

pub struct WasmtimePluginHost {
    config: PluginSandboxConfig,
}

impl WasmtimePluginHost {
    pub fn new(config: PluginSandboxConfig) -> Self {
        Self { config }
    }

    fn build_engine(&self, sp: SourceSpan) -> Result<Engine, Diagnostic> {
        let mut wt_cfg = Config::new();
        // STRICTLY Cranelift only (forbid Winch per DR-V200-18 / DR-V22-WT-01)
        wt_cfg.strategy(Strategy::Cranelift);
        wt_cfg.signals_based_traps(true);
        wt_cfg.epoch_interruption(true);
        if self.config.fuel_limit.is_some() {
            wt_cfg.consume_fuel(true);
        }
        wt_cfg.cranelift_nan_canonicalization(true);
        let clamped_frames = self.config.max_backtrace_frames.min(MAX_BACKTRACE_FRAMES_CEILING);
        wt_cfg.wasm_backtrace_max_frames(NonZeroUsize::new(clamped_frames));
        wt_cfg.wasm_backtrace_details(WasmBacktraceDetails::Disable);
        Engine::new(&wt_cfg).map_err(|e| {
            Diagnostic::new(
                "E720",
                "plugin",
                format!("เริ่มต้นเอนจินปลั๊กอิน Wasmtime (Cranelift) ไม่สำเร็จ: {}", e),
                "ตรวจสอบการตั้งค่าแซนด์บ็อกซ์ปลั๊กอิน",
            )
            .with_span(None, sp)
            .with_meta("plugin", "engine_init_failed", false)
        })
    }

    /// Load & validate a WASM or WAT plugin module and execute an exported `i64 -> i64` entrypoint
    /// inside a memory-bounded, epoch-interrupted, capability-isolated Wasmtime sandbox.
    pub fn run_i64_export(
        &self,
        wasm_or_wat_bytes: &[u8],
        export_name: &str,
        arg: i64,
    ) -> Result<PluginSandboxResult, Diagnostic> {
        let sp = SourceSpan::point(1, 1, 1, 0);
        let engine = self.build_engine(sp)?;

        let module = Module::new(&engine, wasm_or_wat_bytes).map_err(|e| {
            Diagnostic::new(
                "E720",
                "plugin",
                format!("โหลดหรือตรวจโครงสร้างโมดูลปลั๊กอิน WASM ไม่ผ่าน: {}", e),
                "ตรวจสอบความถูกต้องของไฟล์ .wasm หรือ .wit",
            )
            .with_span(None, sp)
            .with_meta("plugin", "invalid_wasm_module", false)
        })?;

        let limits = StoreLimitsBuilder::new()
            .memory_size(self.config.max_memory_bytes)
            .table_elements(self.config.max_table_elements)
            .instances(self.config.max_instances)
            .trap_on_grow_failure(true)
            .build();

        let state = PluginStoreState {
            limits,
            logs: Vec::new(),
            allow_log: self.config.allow_host_log,
        };
        let mut store = Store::new(&engine, state);
        store.limiter(|s| &mut s.limits);

        // Configure Epoch Interruption deadline (1 tick = 10ms)
        let tick_ms = 10u64;
        let deadline_ticks = (self.config.epoch_timeout_ms / tick_ms).max(1);
        store.set_epoch_deadline(deadline_ticks);

        if let Some(fuel) = self.config.fuel_limit {
            store.set_fuel(fuel).map_err(|e| {
                Diagnostic::new("E720", "plugin", format!("ตั้งค่า fuel ปลั๊กอินไม่สำเร็จ: {}", e), "")
                    .with_span(None, sp)
            })?;
        }

        // Minimal capability-based Linker: ONLY explicit `thaicode_host::log_i64` (no network/FS/env)
        let mut linker: Linker<PluginStoreState> = Linker::new(&engine);
        linker
            .func_wrap(
                "thaicode_host",
                "log_i64",
                |mut caller: wasmtime::Caller<'_, PluginStoreState>, code: i64| {
                    if caller.data().allow_log && caller.data().logs.len() < 128 {
                        caller.data_mut().logs.push(format!("plugin_log:{}", code));
                    }
                },
            )
            .map_err(|e| {
                Diagnostic::new("E720", "plugin", format!("ผูก host capability ไม่สำเร็จ: {}", e), "")
                    .with_span(None, sp)
            })?;

        // Start bounded epoch ticker BEFORE instantiate() so `(start ...)` and export calls
        // are both contained under the same epoch deadline (RAII guard stops & joins on exit).
        let _epoch_guard = EpochTickerGuard::start(engine.clone(), tick_ms);

        let instance = linker.instantiate(&mut store, &module).map_err(|e| {
            map_wasmtime_err(e, "E724", "ปลั๊กอินร้องขอสิทธิ์นำเข้า (Import Capability) ที่ไม่ได้รับอนุญาต", sp)
        })?;

        let func = instance
            .get_typed_func::<i64, i64>(&mut store, export_name)
            .map_err(|e| {
                Diagnostic::new(
                    "E720",
                    "plugin",
                    format!("ไม่พบฟังก์ชันส่งออก \"{}\" ในปลั๊กอิน: {}", export_name, e),
                    "ตรวจสอบชื่อฟังก์ชันตามสัญญา thaicode-plugin.wit",
                )
                .with_span(None, sp)
            })?;

        let call_res = func.call(&mut store, arg);
        drop(_epoch_guard);

        let ret_val = call_res.map_err(|e| map_wasmtime_err(e, "E720", "ปลั๊กอินหยุดทำงานผิดปกติ", sp))?;

        let fuel_consumed = self.config.fuel_limit.map(|initial| {
            let rem = store.get_fuel().unwrap_or(0);
            initial.saturating_sub(rem)
        });
        let logs = store.into_data().logs;
        Ok(PluginSandboxResult {
            return_i64: ret_val,
            host_logs: logs,
            fuel_consumed,
        })
    }

    /// Execute a UTF-8 JSON transform export following the `thaicode:plugin@2.0.0` linear-memory ABI:
    /// guest exports `memory`, `alloc(len: i32) -> i32`, and `<export_name>(ptr: i32, len: i32) -> i64`
    /// where the returned `i64` packs `(out_ptr << 32) | out_len`.
    pub fn invoke_utf8_json(
        &self,
        wasm_or_wat_bytes: &[u8],
        export_name: &str,
        payload_utf8: &str,
    ) -> Result<String, Diagnostic> {
        let sp = SourceSpan::point(1, 1, 1, 0);
        let engine = self.build_engine(sp)?;
        let module = Module::new(&engine, wasm_or_wat_bytes).map_err(|e| {
            Diagnostic::new("E720", "plugin", format!("โหลดโมดูลปลั๊กอิน WASM ไม่ผ่าน: {}", e), "")
                .with_span(None, sp)
        })?;
        let limits = StoreLimitsBuilder::new()
            .memory_size(self.config.max_memory_bytes)
            .table_elements(self.config.max_table_elements)
            .instances(self.config.max_instances)
            .trap_on_grow_failure(true)
            .build();
        let mut store = Store::new(
            &engine,
            PluginStoreState {
                limits,
                logs: Vec::new(),
                allow_log: self.config.allow_host_log,
            },
        );
        store.limiter(|s| &mut s.limits);
        let tick_ms = 10u64;
        store.set_epoch_deadline((self.config.epoch_timeout_ms / tick_ms).max(1));
        if let Some(fuel) = self.config.fuel_limit {
            store.set_fuel(fuel).map_err(|e| {
                Diagnostic::new("E720", "plugin", format!("ตั้งค่า fuel ไม่สำเร็จ: {}", e), "")
                    .with_span(None, sp)
            })?;
        }
        // Start bounded epoch ticker BEFORE instantiate() and alloc() so `(start ...)`,
        // guest `alloc`, and the target export are all contained under one epoch deadline.
        let _epoch_guard = EpochTickerGuard::start(engine.clone(), tick_ms);

        let linker: Linker<PluginStoreState> = Linker::new(&engine);
        let instance = linker.instantiate(&mut store, &module).map_err(|e| {
            map_wasmtime_err(e, "E724", "ปลั๊กอินร้องขอสิทธิ์นำเข้าที่ไม่ได้รับอนุญาต", sp)
        })?;
        let memory = instance.get_memory(&mut store, "memory").ok_or_else(|| {
            Diagnostic::new("E720", "plugin", "ปลั๊กอินไม่ส่งออก linear memory", "").with_span(None, sp)
        })?;
        let alloc_fn = instance
            .get_typed_func::<i32, i32>(&mut store, "alloc")
            .map_err(|e| {
                Diagnostic::new("E720", "plugin", format!("ปลั๊กอินไม่มีฟังก์ชัน alloc: {}", e), "")
                    .with_span(None, sp)
            })?;
        let invoke_fn = instance
            .get_typed_func::<(i32, i32), i64>(&mut store, export_name)
            .map_err(|e| {
                Diagnostic::new("E720", "plugin", format!("ไม่พบฟังก์ชันส่งออก \"{}\": {}", export_name, e), "")
                    .with_span(None, sp)
            })?;

        let in_bytes = payload_utf8.as_bytes();
        let in_len = i32::try_from(in_bytes.len()).map_err(|_| {
            Diagnostic::new("E722", "plugin", "ขนาดอินพุตปลั๊กอินเกินขีดจำกัด i32", "").with_span(None, sp)
        })?;
        let ptr = alloc_fn
            .call(&mut store, in_len)
            .map_err(|e| map_wasmtime_err(e, "E722", "จัดสรรหน่วยความจำในปลั๊กอินไม่สำเร็จ", sp))?;
        let ptr_usize = usize::try_from(ptr).map_err(|_| {
            Diagnostic::new("E722", "plugin", "ตำแหน่งหน่วยความจำอินพุตจาก alloc ติดลบไม่ถูกต้อง", "").with_span(None, sp)
        })?;
        memory
            .write(&mut store, ptr_usize, in_bytes)
            .map_err(|e| Diagnostic::new("E722", "plugin", format!("เขียนอินพุตลง memory ปลั๊กอินไม่สำเร็จ: {}", e), "").with_span(None, sp))?;

        let packed = invoke_fn.call(&mut store, (ptr, in_len));
        drop(_epoch_guard);

        let packed_u64 = packed.map_err(|e| map_wasmtime_err(e, "E720", "ปลั๊กอินหยุดทำงานผิดปกติ", sp))? as u64;
        let out_ptr = (packed_u64 >> 32) as usize;
        let out_len = (packed_u64 & 0xFFFF_FFFF) as usize;
        let mem_size = memory.data_size(&store);
        let out_end = out_ptr.checked_add(out_len);
        if out_len > self.config.max_memory_bytes || out_end.is_none_or(|end| end > mem_size) {
            return Err(
                Diagnostic::new("E722", "plugin", "ขนาดหรือช่วงเอาต์พุตปลั๊กอินเกินขีดจำกัดหน่วยความจำ", "")
                    .with_span(None, sp),
            );
        }
        let mut out_buf = vec![0u8; out_len];
        memory
            .read(&store, out_ptr, &mut out_buf)
            .map_err(|e| Diagnostic::new("E722", "plugin", format!("อ่านเอาต์พุตจาก memory ปลั๊กอินไม่สำเร็จ: {}", e), "").with_span(None, sp))?;
        String::from_utf8(out_buf).map_err(|_| {
            Diagnostic::new("E720", "plugin", "เอาต์พุตจากปลั๊กอินไม่ใช่ UTF-8 ที่ถูกต้อง", "").with_span(None, sp)
        })
    }
}

fn map_wasmtime_err(err: wasmtime::Error, default_code: &str, prefix: &str, sp: SourceSpan) -> Diagnostic {
    if let Some(trap) = err.downcast_ref::<Trap>() {
        match trap {
            Trap::Interrupt => {
                return Diagnostic::new(
                    "E721",
                    "plugin",
                    "ปลั๊กอินทำงานเกินกำหนดเวลาและถูกตัดโดย Epoch Interruption",
                    "ตรวจสอบลูปไม่รู้จบภายในปลั๊กอิน",
                )
                .with_span(None, sp)
                .with_meta("plugin", "epoch_timeout", false);
            }
            Trap::OutOfFuel => {
                return Diagnostic::new(
                    "E723",
                    "plugin",
                    "ปลั๊กอินใช้งบเชื้อเพลิง (Fuel) เกินขีดจำกัดที่กำหนด",
                    "ลดความซับซ้อนการคำนวณในปลั๊กอิน",
                )
                .with_span(None, sp)
                .with_meta("plugin", "out_of_fuel", false);
            }
            Trap::MemoryOutOfBounds | Trap::AllocationTooLarge => {
                return Diagnostic::new(
                    "E722",
                    "plugin",
                    "ปลั๊กอินใช้หน่วยความจำเกินขีดจำกัด StoreLimits (OOM Contained)",
                    "ลดขนาดหน่วยความจำที่ปลั๊กอินร้องขอ",
                )
                .with_span(None, sp)
                .with_meta("plugin", "memory_limit_exceeded", false);
            }
            _ => {}
        }
    }
    let msg = format!("{:#}", err);
    let lower = msg.to_ascii_lowercase();
    if lower.contains("memory")
        || lower.contains("resource limiter")
        || lower.contains("allocation")
        || lower.contains("grow")
    {
        return Diagnostic::new(
            "E722",
            "plugin",
            format!("ปลั๊กอินใช้หน่วยความจำเกินขีดจำกัด StoreLimits: {}", msg),
            "ลดขนาดหน่วยความจำที่ปลั๊กอินร้องขอ",
        )
        .with_span(None, sp)
        .with_meta("plugin", "memory_limit_exceeded", false);
    }
    Diagnostic::new(default_code, "plugin", format!("{}: {}", prefix, msg), "ตรวจสอบสิทธิ์และโค้ดปลั๊กอิน")
        .with_span(None, sp)
}
