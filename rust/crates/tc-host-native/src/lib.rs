//! `tc-host-native` — Native Windows/POSIX Host Adapters for ThaiCode v2.0.0.

pub mod fs_native;
pub mod http_native;
pub mod native_host;
pub mod plugin_wasmtime;
pub mod sandbox_win;
pub mod shutdown_win;
pub mod sqlite_native;

pub use fs_native::{read_verified_bytes, NativeFsAdapter};
pub use http_native::{is_forbidden_ssrf_ip, resolve_and_validate_target, NetPolicy};
pub use native_host::NativeHost;
pub use plugin_wasmtime::{PluginSandboxConfig, PluginSandboxResult, WasmtimePluginHost};
pub use shutdown_win::{ShutdownCoordinator, ShutdownState, FAST_CLOSE_BUDGET_MS};
pub use sqlite_native::NativeSqliteManager;

pub const HOST_NATIVE_VERSION: &str = tc_core::TOOL_VERSION;
