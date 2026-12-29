//! 5-State `ThaiResource` lifecycle (`E530–E534`), Priority-LIFO `ResourceArena`,
//! and Zero-New-Keyword Structured Concurrency `TaskScope` (`E740–E744`).

use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;
use tc_core::error::Diagnostic;
use tc_core::value::{ObjId, Value};
use tc_core::SourceSpan;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ResourceState {
    Open,
    InUse,
    Closing,
    Closed,
    Poisoned,
}

impl ResourceState {
    pub const fn as_thai_str(self) -> &'static str {
        match self {
            Self::Open => "OPEN",
            Self::InUse => "IN_USE",
            Self::Closing => "CLOSING",
            Self::Closed => "CLOSED",
            Self::Poisoned => "POISONED",
        }
    }
}

#[derive(Debug, Clone)]
pub struct ResourceObj {
    pub handle_id: u64,
    pub kind_name: String,
    pub state: ResourceState,
    pub close_priority: i32,
    pub closer: Option<Value>,
    pub owner_scope_id: Option<u64>,
}

impl ResourceObj {
    pub fn ensure_usable(&self, span: SourceSpan) -> Result<(), Diagnostic> {
        match self.state {
            ResourceState::Open => Ok(()),
            ResourceState::Closed | ResourceState::Closing => Err(Diagnostic::new(
                "E530",
                "stdlib",
                format!("ไม่สามารถใช้งานทรัพยากรที่ปิดไปแล้ว ({} #{})", self.kind_name, self.handle_id),
                "เปิดทรัพยากรใหม่หรือย้ายการทำงานเข้าในขอบเขต ใช้ทรัพยากร(...)",
            )
            .with_span(None, span)
            .with_meta("resource", "resource_use_after_close", false)),
            ResourceState::Poisoned => Err(Diagnostic::new(
                "E532",
                "stdlib",
                format!("ทรัพยากรอยู่ในสถานะเสียหาย (POISONED) ({} #{})", self.kind_name, self.handle_id),
                "ปิดทรัพยากรและเปิดการเชื่อมต่อหรือไฟล์ใหม่",
            )
            .with_span(None, span)
            .with_meta("resource", "resource_poisoned", false)),
            ResourceState::InUse => Err(Diagnostic::new(
                "E533",
                "stdlib",
                format!("ทรัพยากรถูกใช้งานอยู่ (IN_USE) ({} #{})", self.kind_name, self.handle_id),
                "รอให้การทำงานเดิมเสร็จสิ้นก่อนปิดหรือใช้งานซ้ำ",
            )
            .with_span(None, span)
            .with_meta("resource", "resource_in_use", false)),
        }
    }
}

/// Priority-LIFO Resource Arena (Workers 10 -> Cursors 20 -> DB 30 -> Client 40 -> Listener 50 -> Files 60).
#[derive(Debug, Clone, Default)]
pub struct ResourceArena {
    pub scope_id: u64,
    /// `(priority, insertion_seq, resource_obj_id)`
    pub handles: Vec<(i32, u64, ObjId)>,
}

impl ResourceArena {
    pub fn new(scope_id: u64) -> Self {
        Self {
            scope_id,
            handles: Vec::new(),
        }
    }

    pub fn register(&mut self, priority: i32, seq: u64, id: ObjId) {
        self.handles.push((priority, seq, id));
    }

    /// Returns handles sorted by ascending priority, then LIFO descending sequence within same priority.
    pub fn drain_close_order(&mut self) -> Vec<ObjId> {
        let mut items = core::mem::take(&mut self.handles);
        items.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| b.1.cmp(&a.1)));
        items.into_iter().map(|(_, _, id)| id).collect()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TaskStatus {
    Pending,
    Running,
    Completed,
    Cancelled,
    Failed,
}

#[derive(Debug, Clone)]
pub struct StructuredTask {
    pub task_id: u64,
    pub callable: Value,
    pub status: TaskStatus,
    pub result: Option<Value>,
    pub error: Option<Diagnostic>,
}

/// Single-threaded Structured Concurrency Scope (DR-V200-21, Zero-New-Keyword).
/// Bound to a `ResourceArena`: on exit -> (1) cooperative cancel -> (2) await children -> (3) close Arena LIFO.
#[derive(Debug, Clone)]
pub struct TaskScopeObj {
    pub scope_id: u64,
    pub cancelled: bool,
    pub closed: bool,
    pub tasks: Vec<StructuredTask>,
    pub arena: ResourceArena,
    pub errors: Vec<Diagnostic>,
}

impl TaskScopeObj {
    pub fn new(scope_id: u64) -> Self {
        Self {
            scope_id,
            cancelled: false,
            closed: false,
            tasks: Vec::new(),
            arena: ResourceArena::new(scope_id),
            errors: Vec::new(),
        }
    }

    pub fn request_cancel(&mut self) {
        self.cancelled = true;
        for t in &mut self.tasks {
            if t.status == TaskStatus::Pending {
                t.status = TaskStatus::Cancelled;
            }
        }
    }

    /// Build `ErrorGroup` (`E741`) if any child tasks failed inside the scope.
    pub fn into_error_group(&self, span: SourceSpan) -> Option<Diagnostic> {
        if self.errors.is_empty() {
            return None;
        }
        if self.errors.len() == 1 {
            return Some(self.errors[0].clone());
        }
        Some(
            Diagnostic::new(
                "E741",
                "runtime",
                format!("เกิดข้อผิดพลาดพร้อมกัน {} รายการภายในขอบเขตงานพร้อมกัน (TaskScope ErrorGroup)", self.errors.len()),
                "ตรวจสอบข้อผิดพลาดย่อยของงานแต่ละตัวและจัดการยกเลิกงานอย่างถูกต้อง",
            )
            .with_span(None, span)
            .with_meta("concurrency", "task_scope_error_group", false),
        )
    }
}
