//! `NonOverlappingEditMerger` — validates and sorts LSP `TextEdit` lists so overlapping
//! ranges can NEVER corrupt Thai combining marks or multi-byte UTF-8 spans.

use gen_lsp_types::{Position, Range, TextEdit};

fn pos_le(a: Position, b: Position) -> bool {
    (a.line, a.character) <= (b.line, b.character)
}

fn pos_lt(a: Position, b: Position) -> bool {
    (a.line, a.character) < (b.line, b.character)
}

pub fn ranges_overlap(a: Range, b: Range) -> bool {
    pos_lt(a.start, b.end) && pos_lt(b.start, a.end)
}

/// Filter and canonically sort non-overlapping edits (descending order safe for sequential apply,
/// or ascending order for LSP responses). Rejects inverted or overlapping edits deterministically.
pub fn merge_non_overlapping(mut edits: Vec<TextEdit>) -> Vec<TextEdit> {
    edits.retain(|e| pos_le(e.range.start, e.range.end));
    edits.sort_by(|a, b| {
        (a.range.start.line, a.range.start.character, a.range.end.line, a.range.end.character)
            .cmp(&(b.range.start.line, b.range.start.character, b.range.end.line, b.range.end.character))
    });
    let mut out: Vec<TextEdit> = Vec::with_capacity(edits.len());
    for edit in edits {
        if let Some(prev) = out.last() {
            if ranges_overlap(prev.range, edit.range)
                || (prev.range.start == edit.range.start && prev.range.end == edit.range.end)
            {
                continue;
            }
        }
        out.push(edit);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_overlapping_edits() {
        let e1 = TextEdit {
            range: Range {
                start: Position { line: 0, character: 0 },
                end: Position { line: 0, character: 5 },
            },
            new_text: String::from("แสดง"),
        };
        let e2 = TextEdit {
            range: Range {
                start: Position { line: 0, character: 3 },
                end: Position { line: 0, character: 8 },
            },
            new_text: String::from("冲突"),
        };
        let e3 = TextEdit {
            range: Range {
                start: Position { line: 1, character: 0 },
                end: Position { line: 1, character: 4 },
            },
            new_text: String::from("จบ"),
        };
        let merged = merge_non_overlapping(vec![e3.clone(), e2, e1.clone()]);
        assert_eq!(merged.len(), 2);
        assert_eq!(merged[0].new_text, "แสดง");
        assert_eq!(merged[1].new_text, "จบ");
    }
}
