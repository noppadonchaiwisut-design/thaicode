"""4-Stage SemVer Deprecation Lifecycle & Atomic Byte-Span Migrator (``thc check --migrate``).

Zero-Dependency hybrid multi-pass migration engine:
- 4-stage deprecation annotations via comments (``// เลิกใช้:``):
  ``advisory`` -> ``warning`` -> ``hard-deprecation`` -> ``removed`` (v2.0.0 only)
- Edit Patch JSON with ``offset_unit: "utf8_byte"`` half-open ``[start_byte, end_byte)``
- Optimistic Concurrency Guard (``expected_file_sha256`` + ``expected_deleted_utf8``)
- ``atomic_group_id`` all-or-nothing byte-span application sorted descending by ``start_byte``
- ``touches_trivia`` detector downgrading safety to ``MaybeIncorrect``
- 3-Layer Loop Guard: ``--max-passes`` (default 10), Content Hash Cycle Set, Non-Contractive Growth
- NFC applied ONLY to ``inserted_utf8`` after WTT 2.0 validation (never whole-file NFKC/NFKD)
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import tempfile
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

from thaicode.diagnostics import (
    EXIT_CODE_ERROR,
    EXIT_INTERNAL_ERROR,
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_OS_ERROR,
    EXIT_USAGE_ERROR,
    LangError,
    make_cli_diagnostic,
    make_e6xx,
)
from thaicode.formatter import format_source
from thaicode.formatter.trivia import scan_comments, split_lines_strict
from thaicode.lexer import is_id_continue, tokenize
from thaicode.parser import parse
from thaicode.tokens import SourceSpan
from thaicode.unicode_security import validate_wtt2_strict

DEPRECATION_STAGES: tuple[str, ...] = ("advisory", "warning", "hard-deprecation", "removed")
DEFAULT_MAX_PASSES: int = 10
_DEFAULT_SPAN = SourceSpan(0, 0, 1, 1, 1, 1, 1)

_DEPRECATION_RE = re.compile(
    r"^(?://|#)\s*เลิกใช้\s*:\s*(?P<body>.+)$"
)
_KV_RE = re.compile(r'(\w+)\s*=\s*(?:"([^"]*)"|(\S+))')


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True, slots=True)
class DeprecationNotice:
    """Structured deprecation declaration parsed from ``// เลิกใช้:`` comments."""

    line: int
    stage: str  # advisory | warning | hard-deprecation | removed
    since: str
    remove_in: str
    symbol: str | None = None
    replacement: str | None = None
    reason: str = ""
    suppressed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "line": self.line,
            "stage": self.stage,
            "since": self.since,
            "remove_in": self.remove_in,
            "symbol": self.symbol,
            "replacement": self.replacement,
            "reason": self.reason,
            "suppressed": self.suppressed,
        }


def scan_deprecation_notices(
    source: str,
    *,
    ignore_deprecations: bool = False,
    future_incompat: bool = False,
) -> list[DeprecationNotice]:
    """Scan ``// เลิกใช้:`` comments across 4 SemVer stages.

    ``ignore_deprecations`` can suppress bridge warnings, but NEVER hides notices
    when ``future_incompat=True``.
    """
    notices: list[DeprecationNotice] = []
    for comment in scan_comments(source):
        m = _DEPRECATION_RE.match(comment.text.strip())
        if not m:
            continue
        body = m.group("body").strip()
        kv: dict[str, str] = {}
        for km in _KV_RE.finditer(body):
            kv[km.group(1)] = km.group(2) if km.group(2) is not None else km.group(3)
        stage = kv.get("stage", "warning")
        if stage not in DEPRECATION_STAGES:
            stage = "warning"
        suppressed = bool(ignore_deprecations and not future_incompat and stage != "removed")
        notices.append(
            DeprecationNotice(
                line=comment.line,
                stage=stage,
                since=kv.get("since", "1.2.0"),
                remove_in=kv.get("remove", "2.0.0"),
                symbol=kv.get("symbol"),
                replacement=kv.get("replace"),
                reason=kv.get("reason", body),
                suppressed=suppressed,
            )
        )
    return notices


@dataclass(frozen=True, slots=True)
class EditPatch:
    """Single UTF-8 byte-span edit with Optimistic Concurrency Guard & trivia safety."""

    rule_id: str
    hop: str
    atomic_group_id: str
    start_byte: int
    end_byte: int
    expected_file_sha256: str
    expected_deleted_utf8: str
    inserted_utf8: str
    safety: str = "Safe"  # "Safe" | "MaybeIncorrect"
    touches_trivia: bool = False
    offset_unit: str = "utf8_byte"

    def to_dict(self) -> dict[str, Any]:
        return {
            "offset_unit": self.offset_unit,
            "rule_id": self.rule_id,
            "hop": self.hop,
            "atomic_group_id": self.atomic_group_id,
            "start_byte": self.start_byte,
            "end_byte": self.end_byte,
            "expected_file_sha256": self.expected_file_sha256,
            "expected_deleted_utf8": self.expected_deleted_utf8,
            "inserted_utf8": self.inserted_utf8,
            "safety": self.safety,
            "touches_trivia": self.touches_trivia,
        }


MigrationRule = Callable[[bytes, str], list[EditPatch]]


def _comment_byte_ranges(source_bytes: bytes) -> list[tuple[int, int]]:
    """Return half-open UTF-8 byte ranges ``[start, end)`` of every ``//`` comment."""
    try:
        text = source_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return []
    ranges: list[tuple[int, int]] = []
    for c in scan_comments(text):
        b_start = len(text[: c.offset_start].encode("utf-8"))
        b_end = b_start + len(text[c.offset_start : c.offset_end].encode("utf-8"))
        ranges.append((b_start, b_end))
    return ranges


def _overlaps_trivia(start_byte: int, end_byte: int, comment_ranges: list[tuple[int, int]]) -> bool:
    for cs, ce in comment_ranges:
        if start_byte < ce and cs < end_byte:
            return True
    return False


def _string_and_comment_byte_ranges(text: str) -> list[tuple[int, int]]:
    """Return UTF-8 byte ranges for all string literals and ``//`` comments (to avoid false rewrites)."""
    ranges: list[tuple[int, int]] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch in ('"', "'"):
            start = i
            q = ch
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == q:
                    i += 1
                    break
                if text[i] in ("\r", "\n"):
                    break
                i += 1
            bs = len(text[:start].encode("utf-8"))
            be = bs + len(text[start:i].encode("utf-8"))
            ranges.append((bs, be))
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            start = i
            i += 2
            while i < n and text[i] not in ("\r", "\n"):
                i += 1
            bs = len(text[:start].encode("utf-8"))
            be = bs + len(text[start:i].encode("utf-8"))
            ranges.append((bs, be))
            continue
        i += 1
    return ranges


def _in_any_range(start_byte: int, end_byte: int, ranges: list[tuple[int, int]]) -> bool:
    for rs, re_ in ranges:
        if start_byte < re_ and rs < end_byte:
            return True
    return False


def _make_validated_patch(
    *,
    raw_bytes: bytes,
    file_sha: str,
    rule_id: str,
    hop: str,
    atomic_group_id: str,
    start_byte: int,
    end_byte: int,
    inserted_raw: str,
    safety: str = "Safe",
    comment_ranges: list[tuple[int, int]],
) -> EditPatch:
    """Construct an EditPatch validating WTT 2.0 + NFC on ``inserted_utf8`` and trivia overlap."""
    # Validate Thai WTT 2.0 before NFC ONLY on inserted text (never NFKC/NFKD on whole file)
    inserted_nfc = validate_wtt2_strict(inserted_raw)
    try:
        deleted_utf8 = raw_bytes[start_byte:end_byte].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise make_e6xx(
            "E665",
            reason_th=f"ช่วงไบต์ [{start_byte}, {end_byte}) ตัดกลางอักขระ UTF-8: {exc}",
            span=_DEFAULT_SPAN,
            reason_key="patch_invalid_utf8_boundary",
        ) from None
    touches = _overlaps_trivia(start_byte, end_byte, comment_ranges)
    effective_safety = "MaybeIncorrect" if touches else safety
    return EditPatch(
        rule_id=rule_id,
        hop=hop,
        atomic_group_id=atomic_group_id,
        start_byte=start_byte,
        end_byte=end_byte,
        expected_file_sha256=file_sha,
        expected_deleted_utf8=deleted_utf8,
        inserted_utf8=inserted_nfc,
        safety=effective_safety,
        touches_trivia=touches,
    )


def builtin_migration_rules(raw_bytes: bytes, file_sha: str) -> list[EditPatch]:
    """Built-in safe migration rules (1.0 -> 1.1 -> 1.2) preserving Thai comments and EOLs."""
    text = raw_bytes.decode("utf-8")
    comment_ranges = _comment_byte_ranges(raw_bytes)
    protected = _string_and_comment_byte_ranges(text)
    patches: list[EditPatch] = []

    # Rule 1 (1.0->1.1): Legacy call แสดงผล( -> แสดง(
    # Rule 2 (1.0->1.1): Legacy keyword มิฉะนั้น -> ไม่งั้น
    # Rule 3 (1.1->1.2): Double SARA E เเ -> แ outside strings/comments
    replacements: tuple[tuple[str, str, str, str], ...] = (
        ("MIG-V10-SHOW", "1.0->1.1", "แสดงผล(", "แสดง("),
        ("MIG-V10-ELSE", "1.0->1.1", "มิฉะนั้น", "ไม่งั้น"),
        ("MIG-V12-SARAE", "1.1->1.2", "\u0e40\u0e40", "\u0e41"),
    )

    group_idx = 0
    for rule_id, hop, old_tok, new_tok in replacements:
        start_pos = 0
        while True:
            idx = text.find(old_tok, start_pos)
            if idx == -1:
                break
            b_start = len(text[:idx].encode("utf-8"))
            b_end = b_start + len(old_tok.encode("utf-8"))
            start_pos = idx + len(old_tok)
            if _in_any_range(b_start, b_end, protected):
                continue
            # Boundary guard for word/call tokens (never rewrite user defs, identifiers, or module members!)
            if old_tok == "แสดงผล(":
                prev_ch = text[idx - 1] if idx > 0 else " "
                if prev_ch == "." or is_id_continue(prev_ch):
                    continue
                # Never rewrite function declaration `นิยาม แสดงผล(...)`
                line_start = max(text.rfind("\n", 0, idx), text.rfind("\r", 0, idx)) + 1
                line_prefix = text[line_start:idx].strip(" \t")
                if line_prefix == "นิยาม" or line_prefix.endswith(" นิยาม") or line_prefix.endswith("\tนิยาม"):
                    continue
            elif old_tok == "มิฉะนั้น":
                # Only migrate standalone else-clause line (never variable `ให้ มิฉะนั้น = 1` or expr!)
                line_start = max(text.rfind("\n", 0, idx), text.rfind("\r", 0, idx)) + 1
                if text[line_start:idx].strip(" \t") != "":
                    continue
                after_pos = idx + len(old_tok)
                nl_n = text.find("\n", after_pos)
                nl_r = text.find("\r", after_pos)
                ends = [p for p in (nl_n, nl_r) if p != -1]
                line_end = min(ends) if ends else len(text)
                tail = text[after_pos:line_end].lstrip(" \t")
                if tail != "" and not tail.startswith("//"):
                    continue
            group_idx += 1
            patches.append(
                _make_validated_patch(
                    raw_bytes=raw_bytes,
                    file_sha=file_sha,
                    rule_id=rule_id,
                    hop=hop,
                    atomic_group_id=f"grp-{rule_id}-{group_idx}",
                    start_byte=b_start,
                    end_byte=b_end,
                    inserted_raw=new_tok,
                    safety="Safe",
                    comment_ranges=comment_ranges,
                )
            )
    return patches


def apply_edit_patches_atomic(
    raw_bytes: bytes,
    patches: Sequence[EditPatch],
    *,
    allow_unsafe: bool = False,
) -> tuple[bytes, list[EditPatch], list[EditPatch]]:
    """Apply grouped ``EditPatch`` objects atomically in descending ``start_byte`` order.

    Returns ``(new_bytes, applied_patches, skipped_unsafe_patches)``.
    Raises ``E664`` if ``expected_file_sha256`` or ``expected_deleted_utf8`` mismatches.
    """
    current_sha = _sha256_bytes(raw_bytes)
    by_group: dict[str, list[EditPatch]] = {}
    for p in patches:
        by_group.setdefault(p.atomic_group_id, []).append(p)

    # All-or-nothing atomic_group_id conflict resolution BEFORE mutating buffer
    accepted_groups: list[list[EditPatch]] = []
    occupied_spans: list[tuple[int, int]] = []
    skipped: list[EditPatch] = []
    for gid, grp in by_group.items():
        _ = gid
        group_unsafe = any(p.touches_trivia or p.safety != "Safe" for p in grp)
        if group_unsafe and not allow_unsafe:
            skipped.extend(grp)
            continue
        # Validate every patch in this atomic group first
        grp_sorted = sorted(grp, key=lambda p: (p.start_byte, p.end_byte))
        internal_overlap = any(
            grp_sorted[k].end_byte > grp_sorted[k + 1].start_byte
            for k in range(len(grp_sorted) - 1)
        )
        if internal_overlap:
            skipped.extend(grp)
            continue
        for p in grp:
            if p.expected_file_sha256 != current_sha:
                raise make_e6xx(
                    "E664",
                    reason_th=f"SHA-256 ไฟล์ไม่ตรงกับแพตช์ {p.rule_id}",
                    span=_DEFAULT_SPAN,
                    reason_key="patch_sha256_mismatch",
                )
            if p.start_byte < 0 or p.end_byte > len(raw_bytes) or p.start_byte > p.end_byte:
                raise make_e6xx(
                    "E665",
                    reason_th=f"ช่วงไบต์ [{p.start_byte}, {p.end_byte}) ออกนอกขอบเขตไฟล์",
                    span=_DEFAULT_SPAN,
                    reason_key="patch_span_oob",
                )
            actual_deleted = raw_bytes[p.start_byte : p.end_byte].decode("utf-8", errors="replace")
            if actual_deleted != p.expected_deleted_utf8:
                raise make_e6xx(
                    "E664",
                    reason_th=f"ข้อความที่จะลบไม่ตรงกับ expected_deleted_utf8 ในกฎ {p.rule_id}",
                    span=_DEFAULT_SPAN,
                    reason_key="patch_deleted_mismatch",
                )
        # Check cross-group overlap: if ANY patch in the group overlaps an already-accepted group,
        # defer the ENTIRE group to the next pass (strict all-or-nothing!).
        overlaps_existing = any(
            p.start_byte < oe and os_ < p.end_byte
            for p in grp
            for os_, oe in occupied_spans
        )
        if overlaps_existing:
            continue
        accepted_groups.append(grp)
        for p in grp:
            occupied_spans.append((p.start_byte, p.end_byte))

    eligible: list[EditPatch] = [p for grp in accepted_groups for p in grp]
    if not eligible:
        return raw_bytes, [], skipped

    # Apply guaranteed non-overlapping patches descending by start_byte
    eligible.sort(key=lambda p: (p.start_byte, p.end_byte), reverse=True)
    buf = bytearray(raw_bytes)
    for p in eligible:
        buf[p.start_byte : p.end_byte] = p.inserted_utf8.encode("utf-8")

    return bytes(buf), eligible, skipped


@dataclass(slots=True)
class MigrateResult:
    """Outcome of migrating a single source buffer through multi-pass convergence."""

    original_bytes: bytes
    final_bytes: bytes
    passes: int
    applied_patches: list[EditPatch] = field(default_factory=list)
    skipped_patches: list[EditPatch] = field(default_factory=list)
    deprecations: list[DeprecationNotice] = field(default_factory=list)
    rolled_back: bool = False
    rollback_reason: str | None = None

    @property
    def changed(self) -> bool:
        return self.final_bytes != self.original_bytes


def migrate_source_bytes(
    raw_bytes: bytes,
    *,
    rules: Sequence[MigrationRule] | None = None,
    max_passes: int = DEFAULT_MAX_PASSES,
    allow_unsafe: bool = False,
    run_format: bool = False,
    ignore_deprecations: bool = False,
    future_incompat: bool = False,
    filename: str = "<input>",
) -> MigrateResult:
    """Run hybrid multi-pass migration with 3-Layer Loop Guard & atomic rollback."""
    active_rules = list(rules) if rules is not None else [builtin_migration_rules]
    orig_len = len(raw_bytes)
    # Non-contractive growth bound: prevents unbounded expansion (e.g., a+b -> ((a+b)))
    growth_cap = max(orig_len * 3 + 256, 65_536)

    current = raw_bytes
    seen_hashes: set[str] = {_sha256_bytes(current)}
    all_applied: list[EditPatch] = []
    all_skipped: list[EditPatch] = []
    consecutive_growth = 0
    passes_done = 0

    for step in range(1, max_passes + 1):
        cur_sha = _sha256_bytes(current)
        proposed: list[EditPatch] = []
        for rule_fn in active_rules:
            proposed.extend(rule_fn(current, cur_sha))

        if not proposed:
            break

        next_bytes, applied, skipped = apply_edit_patches_atomic(
            current,
            proposed,
            allow_unsafe=allow_unsafe,
        )
        all_skipped.extend(skipped)
        if not applied or next_bytes == current:
            break

        passes_done = step
        all_applied.extend(applied)
        next_sha = _sha256_bytes(next_bytes)

        # Layer 2 Loop Guard: Content Hash Cycle Set (A <-> B)
        if next_sha in seen_hashes:
            raise make_e6xx(
                "E662",
                reason_th=f"ตรวจพบวงจรวนซ้ำ (Cycle) ที่รอบ {step} — ย้อนกลับทั้งไฟล์แล้ว",
                span=_DEFAULT_SPAN,
                reason_key="migrate_cycle_detected",
            )

        # Layer 3 Loop Guard: Non-Contractive Growth Guard
        if len(next_bytes) > len(current):
            consecutive_growth += 1
        else:
            consecutive_growth = 0
        if len(next_bytes) > growth_cap or consecutive_growth >= 4:
            raise make_e6xx(
                "E662",
                reason_th=f"ตรวจพบการขยายขนาดไฟล์ไม่ลู่เข้า (Non-Contractive Growth: {len(current)} -> {len(next_bytes)} B) — ย้อนกลับทั้งไฟล์แล้ว",
                span=_DEFAULT_SPAN,
                reason_key="migrate_non_contractive_growth",
            )

        seen_hashes.add(next_sha)
        current = next_bytes
    else:
        # Exhausted max_passes while still producing changes -> Layer 1 Loop Guard
        cur_sha = _sha256_bytes(current)
        still_pending: list[EditPatch] = []
        for rule_fn in active_rules:
            still_pending.extend(rule_fn(current, cur_sha))
        safe_pending = [
            p for p in still_pending if allow_unsafe or (not p.touches_trivia and p.safety == "Safe")
        ]
        if safe_pending:
            raise make_e6xx(
                "E662",
                reason_th=f"ไม่ลู่เข้าภายใน {max_passes} รอบ (--max-passes) — ย้อนกลับทั้งไฟล์แล้ว",
                span=_DEFAULT_SPAN,
                reason_key="migrate_max_passes_exceeded",
            )

    final_text = current.decode("utf-8")
    # Verify syntax validity of final output before optional formatting
    parse(tokenize(final_text, filename=filename))

    if run_format:
        fmt_res = format_source(final_text, filename=filename)
        current = fmt_res.formatted.encode("utf-8")
        final_text = fmt_res.formatted

    deprecations = scan_deprecation_notices(
        final_text,
        ignore_deprecations=ignore_deprecations,
        future_incompat=future_incompat,
    )
    return MigrateResult(
        original_bytes=raw_bytes,
        final_bytes=current,
        passes=passes_done,
        applied_patches=all_applied,
        skipped_patches=all_skipped,
        deprecations=deprecations,
    )


def _is_git_tree_dirty(target_path: Path) -> bool:
    """Return True iff target lies inside a Git repo with uncommitted changes.

    Projects outside Git (per No-Git-In-Sync-Folder) cleanly return False.
    """
    cur = target_path.resolve().parent if target_path.is_file() else target_path.resolve()
    git_root: Path | None = None
    for parent in (cur, *cur.parents):
        if (parent / ".git").exists():
            git_root = parent
            break
    if git_root is None:
        return False

    import subprocess  # Lazy import (never run on Pyodide or non-git dirs)

    try:
        proc = subprocess.run(
            ["git", "-C", str(git_root), "status", "--porcelain"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=5,
            shell=False,
        )
        return proc.returncode == 0 and bool(proc.stdout.strip())
    except OSError:
        return False


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=".thc-mig-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def cli_check_migrate(
    args: Sequence[str],
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    environ: Mapping[str, str],
) -> int:
    """CLI handler for ``thc check --migrate`` obeying CLI Contract v1.0 (8 exit codes)."""
    _ = (stdin, environ)
    check_mode = False
    dry_run = False
    diff_mode = False
    apply_mode = False
    run_format = False
    allow_dirty = False
    allow_unsafe = False
    exit_non_zero_on_fix = False
    future_incompat = False
    ignore_deprecations = False
    json_mode = False
    max_passes = DEFAULT_MAX_PASSES
    targets: list[str] = []

    tokens = list(args)
    if "--json" in tokens:
        idx_dd = tokens.index("--") if "--" in tokens else len(tokens)
        if "--json" in tokens[:idx_dd]:
            json_mode = True

    def _emit_err(code: str, msg: str, hint: str, exit_code: int, file_lbl: str | None = None) -> int:
        diag = make_cli_diagnostic(code=code, stage="migrate", message=msg, hint=hint, file=file_lbl)
        if json_mode:
            stdout.write(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "command": "check",
                        "migrate": True,
                        "ok": False,
                        "exit_code": exit_code,
                        "diagnostics": [diag],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            stdout.flush()
        else:
            stderr.write(f"ข้อผิดพลาด [MIGRATE {code}] {msg}\n  คำแนะนำ: {hint}\n")
            stderr.flush()
        return exit_code

    i = 0
    n = len(tokens)
    after_dd = False
    while i < n:
        tok = tokens[i]
        if after_dd:
            targets.append(tok)
            i += 1
            continue
        if tok == "--":
            after_dd = True
            i += 1
            continue
        if tok == "--migrate":
            i += 1
            continue
        if tok == "--check":
            check_mode = True
            i += 1
            continue
        if tok == "--dry-run":
            dry_run = True
            i += 1
            continue
        if tok == "--diff":
            diff_mode = True
            i += 1
            continue
        if tok == "--apply":
            apply_mode = True
            i += 1
            continue
        if tok == "--format":
            run_format = True
            i += 1
            continue
        if tok == "--allow-dirty":
            allow_dirty = True
            i += 1
            continue
        if tok == "--unsafe":
            allow_unsafe = True
            i += 1
            continue
        if tok == "--exit-non-zero-on-fix":
            exit_non_zero_on_fix = True
            i += 1
            continue
        if tok == "--future-incompat":
            future_incompat = True
            i += 1
            continue
        if tok == "--ignore-deprecations":
            ignore_deprecations = True
            i += 1
            continue
        if tok == "--json":
            json_mode = True
            i += 1
            continue
        if tok == "--max-passes":
            if i + 1 >= n:
                return _emit_err("THC-CLI-USAGE", "แฟล็ก --max-passes ต้องการจำนวนเต็มบวก", "เช่น --max-passes 10", EXIT_USAGE_ERROR)
            try:
                max_passes = int(tokens[i + 1])
                if max_passes < 1:
                    raise ValueError
            except ValueError:
                return _emit_err("THC-CLI-USAGE", f'ค่า --max-passes "{tokens[i + 1]}" ไม่ถูกต้อง', "ระบุจำนวนเต็ม >= 1", EXIT_USAGE_ERROR)
            i += 2
            continue
        if tok.startswith("--max-passes="):
            raw_m = tok.split("=", 1)[1]
            try:
                max_passes = int(raw_m)
                if max_passes < 1:
                    raise ValueError
            except ValueError:
                return _emit_err("THC-CLI-USAGE", f'ค่า --max-passes "{raw_m}" ไม่ถูกต้อง', "ระบุจำนวนเต็ม >= 1", EXIT_USAGE_ERROR)
            i += 1
            continue
        if tok.startswith("-"):
            return _emit_err("THC-CLI-USAGE", f'ไม่รู้จักตัวเลือก "{tok}" สำหรับ thc check --migrate', "ตรวจตัวเลือกอีกครั้ง", EXIT_USAGE_ERROR)
        targets.append(tok)
        i += 1

    if not targets:
        return _emit_err("THC-CLI-USAGE", "ต้องระบุไฟล์ .thc หรือโฟลเดอร์เป้าหมายสำหรับ --migrate", "ตัวอย่าง: thc check --migrate --dry-run app.thc", EXIT_USAGE_ERROR)

    if apply_mode and (check_mode or dry_run):
        return _emit_err(
            "THC-CLI-USAGE",
            "ไม่สามารถระบุ --apply ร่วมกับ --dry-run หรือ --check ได้",
            "เลือกอย่างใดอย่างหนึ่งระหว่าง --dry-run/--check หรือ --apply",
            EXIT_USAGE_ERROR,
        )

    if not (check_mode or dry_run or diff_mode or apply_mode):
        check_mode = True

    # Collect target files
    files: list[Path] = []
    for raw_t in targets:
        p = Path(raw_t)
        if not p.exists():
            return _emit_err("THC-IO-NOT-FOUND", f'ไม่พบไฟล์หรือโฟลเดอร์ "{raw_t}"', "ตรวจสอบเส้นทางไฟล์", EXIT_IO_ERROR, raw_t)
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            files.extend(sorted(p.rglob("*.thc"), key=lambda x: x.as_posix()))

    # Dirty Git working tree guard when applying writes -> Exit 64 (Decision #2 Option 1)
    if apply_mode and not allow_dirty and files:
        if _is_git_tree_dirty(files[0]):
            return _emit_err(
                "THC-CLI-DIRTY-TREE",
                "พบการแก้ไขค้างใน Git working tree โดยไม่ได้ระบุ --allow-dirty",
                "commit การเปลี่ยนแปลงก่อน หรือระบุ --allow-dirty / --dry-run",
                EXIT_USAGE_ERROR,
            )

    file_reports: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    worst_exit = EXIT_OK

    for fpath in files:
        label = str(fpath)
        try:
            raw_bytes = fpath.read_bytes()
            raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            worst_exit = EXIT_IO_ERROR
            diagnostics.append(
                make_cli_diagnostic(code="THC-IO-UTF8", stage="io", message=f'ไฟล์ "{label}" ไม่ใช่ UTF-8: {exc}', file=label)
            )
            continue
        except OSError as exc:
            worst_exit = EXIT_IO_ERROR
            diagnostics.append(
                make_cli_diagnostic(code="THC-IO-READ", stage="io", message=f'อ่านไฟล์ "{label}" ไม่ได้: {exc}', file=label)
            )
            continue

        try:
            res = migrate_source_bytes(
                raw_bytes,
                max_passes=max_passes,
                allow_unsafe=allow_unsafe,
                run_format=run_format,
                ignore_deprecations=ignore_deprecations,
                future_incompat=future_incompat,
                filename=label,
            )
        except LangError as exc:
            if worst_exit == EXIT_OK:
                worst_exit = exc.exit_code
            diagnostics.append(exc.to_cli_diagnostic(raw_bytes.decode("utf-8", errors="replace"), fallback_filename=label))
            if not json_mode:
                stderr.write(exc.format_for_user(raw_bytes.decode("utf-8", errors="replace"), filename=label) + "\n")
            continue
        except Exception as exc:
            worst_exit = EXIT_INTERNAL_ERROR
            diagnostics.append(
                make_cli_diagnostic(code="THC-INT-MIGRATE", stage="internal", message=str(exc), file=label)
            )
            continue

        written = False
        if apply_mode and res.changed:
            try:
                _atomic_write_bytes(fpath, res.final_bytes)
                written = True
            except OSError as exc:
                worst_exit = EXIT_OS_ERROR
                diagnostics.append(
                    make_cli_diagnostic(code="THC-OS-WRITE", stage="os", message=str(exc), file=label)
                )
                continue

        pending_or_fixed_nonzero = res.changed and (
            check_mode
            or dry_run
            or (diff_mode and not apply_mode)
            or (apply_mode and exit_non_zero_on_fix)
        )
        if pending_or_fixed_nonzero:
            if worst_exit == EXIT_OK:
                worst_exit = EXIT_CODE_ERROR
            diagnostics.append(
                make_cli_diagnostic(
                    code="E660",
                    stage="migrate",
                    message=f'พบการย้ายโค้ด {len(res.applied_patches)} จุดใน "{label}"',
                    hint="รัน thc check --migrate --apply เพื่อนำแพตช์ที่ปลอดภัยไปใช้",
                    file=label,
                    applicability="MaybeIncorrect",
                )
            )

        diff_str: str | None = None
        if diff_mode and res.changed:
            orig_lines = [ln + eol for ln, eol in split_lines_strict(raw_bytes.decode("utf-8")) if (ln or eol)]
            new_lines = [ln + eol for ln, eol in split_lines_strict(res.final_bytes.decode("utf-8")) if (ln or eol)]
            diff_str = "".join(
                difflib.unified_diff(
                    orig_lines,
                    new_lines,
                    fromfile=label,
                    tofile=f"{label} (migrated)",
                )
            )
            if not json_mode:
                stdout.write(diff_str)

        file_reports.append(
            {
                "file": label,
                "changed": res.changed,
                "written": written,
                "passes": res.passes,
                "patches": [p.to_dict() for p in res.applied_patches],
                "skipped_patches": [p.to_dict() for p in res.skipped_patches],
                "deprecations": [d.to_dict() for d in res.deprecations],
                "diff": diff_str,
            }
        )

    if json_mode:
        stdout.write(
            json.dumps(
                {
                    "schema_version": "1.0",
                    "command": "check",
                    "migrate": True,
                    "ok": worst_exit == EXIT_OK,
                    "exit_code": worst_exit,
                    "files": file_reports,
                    "diagnostics": diagnostics,
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        stdout.flush()
    else:
        stdout.flush()
        stderr.flush()
    return worst_exit


__all__ = [
    "DEFAULT_MAX_PASSES",
    "DEPRECATION_STAGES",
    "DeprecationNotice",
    "EditPatch",
    "MigrateResult",
    "apply_edit_patches_atomic",
    "builtin_migration_rules",
    "cli_check_migrate",
    "migrate_source_bytes",
    "scan_deprecation_notices",
]
