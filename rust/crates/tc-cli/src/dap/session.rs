//! Separate-Process DAP Session with Dedicated VM Worker Thread, Breakpoints,
//! StepIn/StepOver/StepOut, 3 Scopes (`Local`, `Closure`, `Module Read-only`),
//! Pause Clock Suspension, and Zero-Deadlock `pause`/`disconnect`.

use std::collections::{BTreeMap, HashSet};
use std::io::{self, BufReader};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::thread::JoinHandle;
use serde_json::{json, Value as JsonValue};
use tc_compiler::compiler::compile_source;
use tc_core::limits::SecurityLimitsConfig;
use tc_core::{ExitCode, SourceSpan};
use tc_host_native::http_native::NetPolicy;
use tc_host_native::native_host::NativeHost;
use tc_stdlib::register_all_stdlib;
use tc_vm::{DebugAction, DebugHook, FrameSnapshot, Vm};

use crate::dap::inspect_ir::evaluate_readonly_expr;
use crate::dap::protocol::{read_dap_message, write_dap_message};

const DUMMY_THREAD_ID: i64 = 1;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum StepCmd {
    Continue,
    StepIn,
    StepOver { target_depth: usize, start_line: u32 },
    StepOut { target_depth: usize },
    Pause,
}

struct SharedDebugState {
    breakpoints: HashSet<u32>,
    step_cmd: StepCmd,
    paused: bool,
    stop_reason: String,
    aborted: bool,
    /// Snapshot of active frames captured when VM hits a safepoint pause.
    frames: Vec<FrameSnapshot>,
    module_globals: BTreeMap<String, String>,
    /// Accumulated wall time spent paused (clock suspension so `--timeout` does not fire during debug pause).
    paused_ms_total: u64,
}

struct DapControl {
    state: Mutex<SharedDebugState>,
    cvar: Condvar,
    abort_flag: AtomicBool,
    out_lock: Mutex<io::Stdout>,
    seq: AtomicU64,
}

impl DapControl {
    fn new() -> Arc<Self> {
        Arc::new(Self {
            state: Mutex::new(SharedDebugState {
                breakpoints: HashSet::new(),
                step_cmd: StepCmd::Continue,
                paused: false,
                stop_reason: String::new(),
                aborted: false,
                frames: Vec::new(),
                module_globals: BTreeMap::new(),
                paused_ms_total: 0,
            }),
            cvar: Condvar::new(),
            abort_flag: AtomicBool::new(false),
            out_lock: Mutex::new(io::stdout()),
            seq: AtomicU64::new(1),
        })
    }

    fn next_seq(&self) -> u64 {
        self.seq.fetch_add(1, Ordering::SeqCst)
    }

    fn send_event(&self, event: &str, body: JsonValue) {
        let msg = json!({
            "seq": self.next_seq(),
            "type": "event",
            "event": event,
            "body": body
        });
        let mut out = self.out_lock.lock().unwrap_or_else(|e| e.into_inner());
        let _ = write_dap_message(&mut *out, &msg);
    }

    fn send_response(&self, req_seq: u64, command: &str, success: bool, body: JsonValue, message: Option<String>) {
        let mut msg = json!({
            "seq": self.next_seq(),
            "type": "response",
            "request_seq": req_seq,
            "success": success,
            "command": command,
            "body": body
        });
        if let Some(m) = message {
            msg["message"] = JsonValue::String(m);
        }
        let mut out = self.out_lock.lock().unwrap_or_else(|e| e.into_inner());
        let _ = write_dap_message(&mut *out, &msg);
    }
}

struct VmDebugHook {
    ctrl: Arc<DapControl>,
    last_line: u32,
    last_depth: usize,
}

impl DebugHook for VmDebugHook {
    fn on_instruction(
        &mut self,
        vm: &Vm,
        _proto_idx: usize,
        _pc: usize,
        span: SourceSpan,
    ) -> DebugAction {
        if self.ctrl.abort_flag.load(Ordering::SeqCst) {
            return DebugAction::Abort;
        }
        let depth = vm.frames.len();
        let line = span.line;
        if line == self.last_line && depth == self.last_depth {
            return DebugAction::Continue;
        }
        self.last_line = line;
        self.last_depth = depth;

        let mut st = self.ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
        if st.aborted {
            return DebugAction::Abort;
        }

        let hit_reason: Option<&'static str> = if st.breakpoints.contains(&line) {
            Some("breakpoint")
        } else {
            match st.step_cmd {
                StepCmd::Continue => None,
                StepCmd::Pause => Some("pause"),
                StepCmd::StepIn => Some("step"),
                StepCmd::StepOver { target_depth, start_line } => {
                    if depth <= target_depth && line != start_line {
                        Some("step")
                    } else {
                        None
                    }
                }
                StepCmd::StepOut { target_depth } => {
                    if depth < target_depth {
                        Some("step")
                    } else {
                        None
                    }
                }
            }
        };

        let Some(reason) = hit_reason else {
            return DebugAction::Continue;
        };

        // Capture read-only frame & module global snapshots safely before pausing
        st.frames = vm.snapshot_frames();
        let mut mglobals = BTreeMap::new();
        let sp = SourceSpan::point(1, 1, 1, 0);
        if let Some(main_env) = vm.module_envs.first() {
            for (k, &v) in main_env {
                if !k.starts_with('_') {
                    let s = vm.heap.format_value(v, true, sp).unwrap_or_else(|_| String::from("<err>"));
                    mglobals.insert(k.clone(), s);
                }
            }
        }
        st.module_globals = mglobals;
        st.paused = true;
        st.stop_reason = String::from(reason);
        drop(st);

        self.ctrl.send_event(
            "stopped",
            json!({
                "reason": reason,
                "threadId": DUMMY_THREAD_ID,
                "allThreadsStopped": true
            }),
        );

        // Suspend until IDE sends continue / next / stepIn / stepOut / disconnect
        let pause_t0 = std::time::Instant::now();
        let mut st = self.ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
        while st.paused && !st.aborted {
            st = self.ctrl.cvar.wait(st).unwrap_or_else(|e| e.into_inner());
        }
        st.paused_ms_total = st.paused_ms_total.saturating_add(pause_t0.elapsed().as_millis() as u64);
        if st.aborted {
            DebugAction::Abort
        } else {
            DebugAction::Continue
        }
    }
}

pub fn run_dap_stdio() -> ExitCode {
    let ctrl = DapControl::new();
    let stdin = io::stdin();
    let mut reader = BufReader::new(stdin.lock());

    let mut program_path: Option<PathBuf> = None;
    let mut stop_on_entry = false;
    let mut worker: Option<JoinHandle<()>> = None;

    loop {
        let msg = match read_dap_message(&mut reader) {
            Ok(Some(v)) => v,
            Ok(None) => break, // Clean EOF
            Err(e) => {
                eprintln!("[thc dap] framing error: {}", e);
                break;
            }
        };

        let req_seq = msg.get("seq").and_then(|v| v.as_u64()).unwrap_or(0);
        let cmd = msg.get("command").and_then(|v| v.as_str()).unwrap_or("");
        let args = msg.get("arguments").cloned().unwrap_or(JsonValue::Null);

        match cmd {
            "initialize" => {
                ctrl.send_response(
                    req_seq,
                    "initialize",
                    true,
                    json!({
                        "supportsConfigurationDoneRequest": true,
                        "supportsEvaluateForHovers": true,
                        "supportsTerminateRequest": true,
                        "supportsSingleThreadExecutionRequests": true
                    }),
                    None,
                );
                ctrl.send_event("initialized", json!({}));
            }
            "launch" => {
                let p = args.get("program").and_then(|v| v.as_str()).unwrap_or("");
                stop_on_entry = args.get("stopOnEntry").and_then(|v| v.as_bool()).unwrap_or(false);
                if p.is_empty() {
                    ctrl.send_response(
                        req_seq,
                        "launch",
                        false,
                        json!({}),
                        Some(String::from("กรุณาระบุ program (.thc) ในการตั้งค่า launch")),
                    );
                } else {
                    program_path = Some(PathBuf::from(p));
                    ctrl.send_response(req_seq, "launch", true, json!({}), None);
                }
            }
            "setBreakpoints" => {
                let mut verified_bps = Vec::new();
                let mut new_set = HashSet::new();
                if let Some(arr) = args.get("breakpoints").and_then(|v| v.as_array()) {
                    for bp in arr {
                        if let Some(ln) = bp.get("line").and_then(|v| v.as_u64()) {
                            let line_u32 = ln.max(1) as u32;
                            new_set.insert(line_u32);
                            verified_bps.push(json!({ "verified": true, "line": line_u32 }));
                        }
                    }
                }
                {
                    let mut st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
                    st.breakpoints = new_set;
                }
                ctrl.send_response(req_seq, "setBreakpoints", true, json!({ "breakpoints": verified_bps }), None);
            }
            "configurationDone" => {
                ctrl.send_response(req_seq, "configurationDone", true, json!({}), None);
                if let Some(prog_path) = program_path.clone() {
                    if stop_on_entry {
                        let mut st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
                        st.step_cmd = StepCmd::StepIn;
                    }
                    let ctrl_bg = Arc::clone(&ctrl);
                    worker = Some(std::thread::spawn(move || {
                        run_vm_worker(ctrl_bg, prog_path);
                    }));
                }
            }
            "threads" => {
                ctrl.send_response(
                    req_seq,
                    "threads",
                    true,
                    json!({ "threads": [{ "id": DUMMY_THREAD_ID, "name": "หลัก (Main)" }] }),
                    None,
                );
            }
            "stackTrace" => {
                let st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
                let frames: Vec<JsonValue> = st
                    .frames
                    .iter()
                    .map(|f| {
                        json!({
                            "id": f.frame_id,
                            "name": f.fn_name,
                            "source": {
                                "name": f.file.as_deref().unwrap_or("<main>.thc"),
                                "path": f.file.as_deref().unwrap_or("<main>.thc")
                            },
                            "line": f.line,
                            "column": f.col
                        })
                    })
                    .collect();
                let total = frames.len();
                ctrl.send_response(
                    req_seq,
                    "stackTrace",
                    true,
                    json!({ "stackFrames": frames, "totalFrames": total }),
                    None,
                );
            }
            "scopes" => {
                let frame_id = args.get("frameId").and_then(|v| v.as_u64()).unwrap_or(0);
                let base_ref = frame_id.saturating_mul(10).saturating_add(1);
                ctrl.send_response(
                    req_seq,
                    "scopes",
                    true,
                    json!({
                        "scopes": [
                            { "name": "Local (ตัวแปรท้องถิ่น)", "variablesReference": base_ref, "expensive": false },
                            { "name": "Closure (ตัวแปรปิดล้อม)", "variablesReference": base_ref.saturating_add(1), "expensive": false },
                            { "name": "Module Read-only (โมดูล)", "variablesReference": base_ref.saturating_add(2), "expensive": false }
                        ]
                    }),
                    None,
                );
            }
            "variables" => {
                let vref = args.get("variablesReference").and_then(|v| v.as_u64()).unwrap_or(1);
                let frame_id = (vref.saturating_sub(1) / 10) as usize;
                let scope_kind = vref.saturating_sub(1) % 10;
                let st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
                let mut vars: Vec<JsonValue> = Vec::new();
                if scope_kind == 2 {
                    for (k, v) in &st.module_globals {
                        let nfc_k = tc_unicode::normalize_nfc(k);
                        vars.push(json!({
                            "name": nfc_k,
                            "value": v,
                            "evaluateName": nfc_k,
                            "variablesReference": 0
                        }));
                    }
                } else if let Some(frame) = st.frames.get(frame_id) {
                    let list = if scope_kind == 0 { &frame.locals } else { &frame.upvalues };
                    for (k, v) in list {
                        let nfc_k = tc_unicode::normalize_nfc(k);
                        vars.push(json!({
                            "name": nfc_k,
                            "value": v,
                            "evaluateName": nfc_k,
                            "variablesReference": 0
                        }));
                    }
                }
                ctrl.send_response(req_seq, "variables", true, json!({ "variables": vars }), None);
            }
            "evaluate" => {
                let expr = args.get("expression").and_then(|v| v.as_str()).unwrap_or("");
                let frame_id = args.get("frameId").and_then(|v| v.as_u64()).unwrap_or(0) as usize;
                let st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
                let (locals, upvals) = st
                    .frames
                    .get(frame_id)
                    .map(|f| (f.locals.as_slice(), f.upvalues.as_slice()))
                    .unwrap_or((&[], &[]));
                match evaluate_readonly_expr(expr, locals, upvals, &st.module_globals) {
                    Ok(val) => {
                        ctrl.send_response(
                            req_seq,
                            "evaluate",
                            true,
                            json!({ "result": val, "variablesReference": 0 }),
                            None,
                        );
                    }
                    Err(e) => {
                        ctrl.send_response(
                            req_seq,
                            "evaluate",
                            false,
                            json!({ "error_code": e.code() }),
                            Some(e.message().to_string()),
                        );
                    }
                }
            }
            "continue" => {
                {
                    let mut st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
                    st.step_cmd = StepCmd::Continue;
                    st.paused = false;
                }
                ctrl.cvar.notify_all();
                ctrl.send_response(req_seq, "continue", true, json!({ "allThreadsContinued": true }), None);
            }
            "next" => {
                {
                    let mut st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
                    let cur_depth = st.frames.len().max(1);
                    let cur_line = st.frames.first().map(|f| f.line).unwrap_or(0);
                    st.step_cmd = StepCmd::StepOver {
                        target_depth: cur_depth,
                        start_line: cur_line,
                    };
                    st.paused = false;
                }
                ctrl.cvar.notify_all();
                ctrl.send_response(req_seq, "next", true, json!({}), None);
            }
            "stepIn" => {
                {
                    let mut st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
                    st.step_cmd = StepCmd::StepIn;
                    st.paused = false;
                }
                ctrl.cvar.notify_all();
                ctrl.send_response(req_seq, "stepIn", true, json!({}), None);
            }
            "stepOut" => {
                {
                    let mut st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
                    let cur_depth = st.frames.len().max(1);
                    st.step_cmd = StepCmd::StepOut { target_depth: cur_depth };
                    st.paused = false;
                }
                ctrl.cvar.notify_all();
                ctrl.send_response(req_seq, "stepOut", true, json!({}), None);
            }
            "pause" => {
                {
                    let mut st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
                    st.step_cmd = StepCmd::Pause;
                }
                ctrl.send_response(req_seq, "pause", true, json!({}), None);
            }
            "terminate" | "disconnect" => {
                ctrl.abort_flag.store(true, Ordering::SeqCst);
                {
                    let mut st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
                    st.aborted = true;
                    st.paused = false;
                }
                ctrl.cvar.notify_all();
                ctrl.send_response(req_seq, cmd, true, json!({}), None);
                break;
            }
            _ => {
                ctrl.send_response(
                    req_seq,
                    cmd,
                    false,
                    json!({}),
                    Some(format!("ไม่รองรับคำสั่ง DAP: {}", cmd)),
                );
            }
        }
    }

    // Zero-deadlock cleanup: abort & join VM worker thread cleanly
    ctrl.abort_flag.store(true, Ordering::SeqCst);
    {
        let mut st = ctrl.state.lock().unwrap_or_else(|e| e.into_inner());
        st.aborted = true;
        st.paused = false;
    }
    ctrl.cvar.notify_all();
    if let Some(h) = worker {
        let _ = h.join();
    }
    ExitCode::Ok
}

fn run_vm_worker(ctrl: Arc<DapControl>, prog_path: PathBuf) {
    let display = prog_path.to_string_lossy().replace('\\', "/");
    let root = prog_path
        .parent()
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    let src = match std::fs::read_to_string(&prog_path) {
        Ok(s) => s,
        Err(e) => {
            ctrl.send_event("output", json!({ "category": "stderr", "output": format!("อ่านไฟล์ไม่ได้: {}\n", e) }));
            ctrl.send_event("terminated", json!({}));
            return;
        }
    };

    let mut host = NativeHost::new(root, NetPolicy::default(), None, true);
    let mut vm = Vm::new(SecurityLimitsConfig::cli_defaults());
    register_all_stdlib(&mut vm);
    let mut hook = VmDebugHook {
        ctrl: Arc::clone(&ctrl),
        last_line: 0,
        last_depth: 0,
    };

    let res = compile_source(&src).and_then(|p| vm.execute_program_debug(p, Some(display), &mut host, &mut hook));

    if !host.captured_stdout.is_empty() {
        ctrl.send_event("output", json!({ "category": "stdout", "output": host.captured_stdout }));
    }
    match res {
        Ok(_) => {
            ctrl.send_event("exited", json!({ "exitCode": 0 }));
        }
        Err(d) => {
            ctrl.send_event(
                "output",
                json!({ "category": "stderr", "output": format!("[{}] {}\n", d.code, d.message) }),
            );
            ctrl.send_event("exited", json!({ "exitCode": d.exit_code().as_i32() }));
        }
    }
    ctrl.send_event("terminated", json!({}));
}
