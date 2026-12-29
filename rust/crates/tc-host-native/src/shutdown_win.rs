//! One-way Graceful Shutdown State Machine (`S0–S7` + `S_FORCE_ABORT`) & Native Windows
//! `SetConsoleCtrlHandler` with `Condvar` Sync Barrier (`<= 4,000 ms`, DR-V200-15).
//!
//! NEVER relies on `tokio::signal::windows::ctrl_close` (#6735).

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex, OnceLock};
use std::time::{Duration, Instant};

pub const FAST_CLOSE_BUDGET_MS: u64 = 4_000;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ShutdownState {
    S0Running,
    S1Signalled,
    S2StopAccept,
    S3Draining,
    S4InterruptDb,
    S5CheckpointWal,
    S6CloseArena,
    S7Done,
    SForceAbort,
}

pub struct ShutdownCoordinator {
    signalled: AtomicBool,
    state: Mutex<ShutdownState>,
    done_pair: (Mutex<bool>, Condvar),
    budget_ms: u64,
}

static GLOBAL_SHUTDOWN: OnceLock<Arc<ShutdownCoordinator>> = OnceLock::new();

impl ShutdownCoordinator {
    pub fn global() -> Arc<Self> {
        GLOBAL_SHUTDOWN
            .get_or_init(|| {
                Arc::new(Self {
                    signalled: AtomicBool::new(false),
                    state: Mutex::new(ShutdownState::S0Running),
                    done_pair: (Mutex::new(false), Condvar::new()),
                    budget_ms: FAST_CLOSE_BUDGET_MS,
                })
            })
            .clone()
    }

    pub fn new_isolated(budget_ms: u64) -> Arc<Self> {
        Arc::new(Self {
            signalled: AtomicBool::new(false),
            state: Mutex::new(ShutdownState::S0Running),
            done_pair: (Mutex::new(false), Condvar::new()),
            budget_ms,
        })
    }

    pub fn is_signalled(&self) -> bool {
        self.signalled.load(Ordering::SeqCst)
    }

    pub fn state(&self) -> ShutdownState {
        *self.state.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn trigger(&self) {
        self.signalled.store(true, Ordering::SeqCst);
        let mut st = self.state.lock().unwrap_or_else(|e| e.into_inner());
        if *st == ShutdownState::S0Running {
            *st = ShutdownState::S1Signalled;
        }
    }

    pub fn advance(&self, next: ShutdownState) {
        let mut st = self.state.lock().unwrap_or_else(|e| e.into_inner());
        *st = next;
        if matches!(next, ShutdownState::S7Done | ShutdownState::SForceAbort) {
            let (lock, cvar) = &self.done_pair;
            let mut done = lock.lock().unwrap_or_else(|e| e.into_inner());
            *done = true;
            cvar.notify_all();
        }
    }

    /// Blocks `CTRL_CLOSE_EVENT` handler thread until `S7Done` or `budget_ms` expires (<= 4s).
    pub fn wait_until_drained(&self) -> bool {
        let (lock, cvar) = &self.done_pair;
        let deadline = Instant::now() + Duration::from_millis(self.budget_ms);
        let mut done = lock.lock().unwrap_or_else(|e| e.into_inner());
        while !*done {
            let now = Instant::now();
            if now >= deadline {
                return false;
            }
            let (guard, timeout_res) = cvar
                .wait_timeout(done, deadline.saturating_duration_since(now))
                .unwrap_or_else(|e| e.into_inner());
            done = guard;
            if timeout_res.timed_out() {
                return *done;
            }
        }
        true
    }

    #[cfg(windows)]
    pub fn install_windows_ctrl_handler(&self) -> bool {
        use windows_sys::Win32::System::Console::{
            SetConsoleCtrlHandler, CTRL_BREAK_EVENT, CTRL_CLOSE_EVENT, CTRL_C_EVENT,
            CTRL_LOGOFF_EVENT, CTRL_SHUTDOWN_EVENT,
        };

        #[allow(unsafe_code)]
        unsafe extern "system" fn handler(ctrl_type: u32) -> i32 {
            let coord = ShutdownCoordinator::global();
            match ctrl_type {
                CTRL_C_EVENT | CTRL_BREAK_EVENT => {
                    coord.trigger();
                    1
                }
                CTRL_CLOSE_EVENT | CTRL_LOGOFF_EVENT | CTRL_SHUTDOWN_EVENT => {
                    coord.trigger();
                    // Block Windows termination via Condvar Sync Barrier (budget <= 4s) until graceful drain finishes
                    let _ = coord.wait_until_drained();
                    1
                }
                _ => 0,
            }
        }

        #[allow(unsafe_code)]
        let ok = unsafe { SetConsoleCtrlHandler(Some(handler), 1) };
        ok != 0
    }

    #[cfg(not(windows))]
    pub fn install_windows_ctrl_handler(&self) -> bool {
        true
    }
}
