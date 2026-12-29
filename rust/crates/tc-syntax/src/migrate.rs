//! Deprecation & Source Migration (`thc check --migrate`) with UTF-8 Byte-Span Patches
//! and 3-Layer Loop Guard (`max_passes`, Content Hash Cycle Set, Non-Contractive Rollback `E662`).

use alloc::collections::BTreeSet;
use alloc::format;
use alloc::string::{String, ToString};
use alloc::vec::Vec;
use serde::{Deserialize, Serialize};
use tc_core::error::{Applicability, Diagnostic};
use tc_core::SourceSpan;

use crate::cst::{CstKind, CstTree};

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct EditPatch {
    pub rule_id: String,
    pub byte_start: usize,
    pub byte_end: usize,
    pub expected_old: String,
    pub replacement: String,
    pub applicability: Applicability,
    pub touches_trivia: bool,
    pub atomic_group_id: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MigrateResult {
    pub migrated: String,
    pub changed: bool,
    pub passes: usize,
    pub patches: Vec<EditPatch>,
}

/// Detect boundary-safe migration patches (`MIG-V10-SHOW`, `MIG-V10-ELSE`) via Lossless CST.
pub fn find_migration_patches(content: &str) -> Vec<EditPatch> {
    let cst = CstTree::from_source(content);
    let mut patches = Vec::new();
    for (idx, tok) in cst.tokens.iter().enumerate() {
        if tok.kind != CstKind::Identifier {
            continue;
        }
        let s = tok.byte_start as usize;
        let e = tok.byte_end as usize;
        let word = &content[s..e];
        if word == "พิมพ์" {
            // Only replace when followed by '(' (ignoring horizontal whitespace)
            let mut next_idx = idx.saturating_add(1);
            while next_idx < cst.tokens.len() && cst.tokens[next_idx].kind == CstKind::Whitespace {
                next_idx = next_idx.saturating_add(1);
            }
            if let Some(nt) = cst.tokens.get(next_idx) {
                if nt.kind == CstKind::Delimiter && &content[nt.byte_start as usize..nt.byte_end as usize] == "(" {
                    patches.push(EditPatch {
                        rule_id: String::from("MIG-V10-SHOW"),
                        byte_start: s,
                        byte_end: e,
                        expected_old: String::from("พิมพ์"),
                        replacement: String::from("แสดง"),
                        applicability: Applicability::MachineApplicable,
                        touches_trivia: false,
                        atomic_group_id: format!("mig-show-{}", s),
                    });
                }
            }
        } else if word == "มิฉะนั้น" {
            patches.push(EditPatch {
                rule_id: String::from("MIG-V10-ELSE"),
                byte_start: s,
                byte_end: e,
                expected_old: String::from("มิฉะนั้น"),
                replacement: String::from("ไม่งั้น"),
                applicability: Applicability::MachineApplicable,
                touches_trivia: false,
                atomic_group_id: format!("mig-else-{}", s),
            });
        }
    }
    patches
}

/// Apply migration rules with 3-Layer Loop Guard (`max_passes`, Seen-State Cycle Set,
/// Non-Contractive Growth Rollback -> `E662`).
pub fn migrate_source(content: &str, max_passes: usize) -> Result<MigrateResult, Diagnostic> {
    let limit = max_passes.max(1);
    let max_growth_bytes = content.len().saturating_mul(2).saturating_add(4096);
    let mut current = content.to_string();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    seen.insert(current.clone());
    let mut all_patches = Vec::new();
    let mut passes = 0usize;

    loop {
        let patches = find_migration_patches(&current);
        if patches.is_empty() {
            break;
        }
        if passes >= limit {
            return Err(Diagnostic::new(
                "E662",
                "migrate",
                format!("ตัวแปลงโค้ดตรวจพบวงจรวนซ้ำหรือไม่ลู่เข้าภายใน {} รอบ จึงย้อนกลับทั้งไฟล์แล้ว", limit),
                "ตรวจสอบกฎ migration ที่ขัดกันและรายงานพร้อมตัวอย่าง",
            )
            .with_span(None, SourceSpan::point(1, 1, 1, 0)));
        }

        // Apply non-overlapping patches from end to start (all-or-nothing)
        let mut sorted = patches.clone();
        sorted.sort_by(|a, b| b.byte_start.cmp(&a.byte_start));
        let mut next = current.clone();
        for p in &sorted {
            if p.touches_trivia || p.applicability != Applicability::MachineApplicable {
                continue;
            }
            if next.get(p.byte_start..p.byte_end) != Some(p.expected_old.as_str()) {
                return Err(Diagnostic::new(
                    "E664",
                    "migrate",
                    "แฮชไฟล์หรือข้อความที่คาดหวังเปลี่ยนไประหว่างย้ายโค้ด (Optimistic Lock)",
                    "บันทึกไฟล์ให้เรียบร้อยแล้วรัน thc check --migrate ใหม่อีกครั้ง",
                )
                .with_span(None, SourceSpan::point(1, 1, 1, 0)));
            }
            next.replace_range(p.byte_start..p.byte_end, &p.replacement);
        }

        if next.len() > max_growth_bytes || seen.contains(&next) {
            return Err(Diagnostic::new(
                "E662",
                "migrate",
                "ตัวแปลงโค้ดตรวจพบวงจรวนซ้ำหรือไม่ลู่เข้า (Cycle/Growth Guard) จึงย้อนกลับทั้งไฟล์แล้ว",
                "ตรวจสอบกฎ migration ที่ขัดกัน",
            )
            .with_span(None, SourceSpan::point(1, 1, 1, 0)));
        }

        seen.insert(next.clone());
        all_patches.extend(patches);
        current = next;
        passes = passes.saturating_add(1);
    }

    let changed = current != content;
    Ok(MigrateResult {
        migrated: current,
        changed,
        passes,
        patches: all_patches,
    })
}
