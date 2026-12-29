"""Project Manifest (``thaicode.toml``), Byte-Deterministic Lockfile (``thaicode.lock``),
and 3-Color DFS Static Import Graph for ThaiCode v1.2.0.

Zero-Dependency implementation using ``tomllib`` + ``hashlib``:
- Rooted at ``thaicode.toml`` (no ``.git`` dependency — respects No-Git-In-Sync-Folder)
- 3 namespaces: ``มาตรฐาน/*`` (cannot be shadowed), ``./`` or ``../``, and ``[aliases]``
- Open-Once, Read-Bytes, Verify SHA-256 + Size BEFORE UTF-8 decode
- Deterministic TOML 1.0 lockfile (UTF-8 No-BOM, LF only, sorted by code point)
- 3-Color DFS (UNVISITED / VISITING / VISITED) rejecting circular imports before top-level eval
"""

from __future__ import annotations

import hashlib
import json
import os
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from thaicode.ast_nodes import FromImportStmt, ImportStmt
from thaicode.diagnostics import make_e6xx, make_e8xx
from thaicode.lexer import tokenize
from thaicode.parser import parse
from thaicode.tokens import SourceSpan
from thaicode.unicode_security import check_project_collisions, validate_ntfs_module_path

STDLIB_NAMESPACE: str = "มาตรฐาน/"
_DEFAULT_SPAN = SourceSpan(0, 0, 1, 1, 1, 1, 1)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_bytes_open_once(path: Path, *, root_dir: Path | None = None) -> bytes:
    """Open file once, verify containment (Win32 handle TOCTOU / POSIX O_NOFOLLOW), and read bytes."""
    if root_dir is not None:
        from thaicode._win_fs import SandboxEscapeError, read_verified_bytes

        try:
            return read_verified_bytes(path, root_path=root_dir.resolve())
        except SandboxEscapeError as exc:
            raise make_e6xx(
                "E626",
                reason_th=f"เส้นทางละเมิดขอบเขตแซนด์บ็อกซ์ระหว่างเปิดไฟล์ (TOCTOU): {exc}",
                span=_DEFAULT_SPAN,
                reason_key="win_toctou_escape",
            ) from None

    flags = os.O_RDONLY
    o_nofollow = getattr(os, "O_NOFOLLOW", 0)
    o_binary = getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flags | o_nofollow | o_binary)
    chunks: list[bytes] = []
    try:
        while True:
            buf = os.read(fd, 65_536)
            if not buf:
                break
            chunks.append(buf)
    finally:
        os.close(fd)
    return b"".join(chunks)


@dataclass(frozen=True, slots=True)
class ProjectManifest:
    """Parsed ``thaicode.toml`` project root configuration."""

    root_dir: Path
    name: str
    version: str
    lock_mode: str = "frozen"  # "frozen" | "unlocked"
    aliases: dict[str, str] = field(default_factory=dict)

    def resolve_alias(self, specifier: str, *, span: SourceSpan = _DEFAULT_SPAN) -> str | None:
        """Resolve an alias specifier from ``[aliases]`` without pre-normalizing the raw suffix.

        Preserves raw suffix characters so WTT 2.0 validation still runs BEFORE NFC.
        """
        _ = span
        # Exact match (only normalize for lookup when no slash, preserving raw path otherwise)
        if "/" not in specifier:
            norm_key = unicodedata.normalize("NFC", specifier)
            if norm_key in self.aliases:
                return self.aliases[norm_key]
            return None
        raw_head, raw_rest = specifier.split("/", 1)
        norm_head = unicodedata.normalize("NFC", raw_head)
        if norm_head in self.aliases:
            base = self.aliases[norm_head].rstrip("/")
            return f"{base}/{raw_rest}"
        norm_full = unicodedata.normalize("NFC", specifier)
        if norm_full in self.aliases:
            return self.aliases[norm_full]
        return None


def load_project_manifest(root_dir: Path, *, span: SourceSpan = _DEFAULT_SPAN) -> ProjectManifest:
    """Load and validate ``thaicode.toml`` (forbidding shadowing of ``มาตรฐาน/*``)."""
    manifest_path = root_dir / "thaicode.toml"
    try:
        raw = _read_bytes_open_once(manifest_path, root_dir=root_dir)
        data = tomllib.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise make_e6xx(
            "E601",
            reason_th=f"อ่าน thaicode.toml ไม่สำเร็จ: {exc}",
            span=span,
            reason_key="manifest_parse_error",
        ) from None

    proj = data.get("project", {})
    if not isinstance(proj, dict) or not isinstance(proj.get("name"), str) or not proj["name"].strip():
        raise make_e6xx(
            "E601",
            reason_th="ต้องระบุ [project] name เป็นข้อความที่ไม่ว่างใน thaicode.toml",
            span=span,
            reason_key="manifest_missing_name",
        )

    proj_name = unicodedata.normalize("NFC", proj["name"].strip())
    if proj_name.startswith(STDLIB_NAMESPACE) or proj_name == "มาตรฐาน":
        raise make_e6xx(
            "E604",
            reason_th=f'ชื่อโปรเจกต์ "{proj_name}" ทับเนมสเปซสงวน มาตรฐาน/*',
            span=span,
            reason_key="shadow_stdlib_project_name",
        )

    version = str(proj.get("version", "0.1.0"))
    raw_lock = data.get("lock", {})
    if not isinstance(raw_lock, dict):
        raise make_e6xx(
            "E601",
            reason_th="ส่วน [lock] ใน thaicode.toml ต้องเป็นตาราง (table)",
            span=span,
            reason_key="manifest_bad_lock_table",
        )
    lock_mode = str(raw_lock.get("mode", "frozen"))
    if lock_mode not in ("frozen", "unlocked"):
        raise make_e6xx(
            "E601",
            reason_th=f'โหมด lock "{lock_mode}" ไม่ถูกต้อง (รองรับ frozen หรือ unlocked)',
            span=span,
            reason_key="manifest_bad_lock_mode",
        )

    raw_aliases = data.get("aliases", {})
    if not isinstance(raw_aliases, dict):
        raise make_e6xx("E601", reason_th="[aliases] ต้องเป็นตาราง key = path", span=span)

    aliases: dict[str, str] = {}
    for k, v in sorted(raw_aliases.items(), key=lambda kv: kv[0]):
        kn = unicodedata.normalize("NFC", str(k))
        if kn.startswith(STDLIB_NAMESPACE) or kn == "มาตรฐาน":
            raise make_e6xx(
                "E604",
                reason_th=f'ห้ามตั้ง alias "{kn}" ทับเนมสเปซสงวน มาตรฐาน/*',
                span=span,
                reason_key="shadow_stdlib_alias",
            )
        if not isinstance(v, str) or not v.strip():
            raise make_e6xx("E601", reason_th=f'ค่าของ alias "{kn}" ต้องเป็นพาธข้อความ', span=span)
        aliases[kn] = validate_ntfs_module_path(v, span=span)

    return ProjectManifest(
        root_dir=root_dir.resolve(),
        name=proj_name,
        version=version,
        lock_mode=lock_mode,
        aliases=aliases,
    )


@dataclass(frozen=True, slots=True)
class LockEntry:
    """Single deterministic file entry inside ``thaicode.lock``."""

    path: str  # POSIX relative path (NFC)
    size: int  # Exact raw byte length
    sha256: str  # 64-char lowercase hex of raw bytes before UTF-8 decode


@dataclass(frozen=True, slots=True)
class Lockfile:
    """In-memory representation of ``thaicode.lock``."""

    lock_version: int
    entries_sha256: str
    modules: tuple[LockEntry, ...]
    assets: tuple[LockEntry, ...] = ()

    def module_map(self) -> dict[str, LockEntry]:
        return {e.path: e for e in self.modules}


def _compute_entries_sha256(modules: list[LockEntry], assets: list[LockEntry]) -> str:
    canonical_obj = {
        "modules": [{"path": e.path, "sha256": e.sha256, "size": e.size} for e in modules],
        "assets": [{"path": e.path, "sha256": e.sha256, "size": e.size} for e in assets],
    }
    payload = json.dumps(canonical_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256_bytes(payload)


def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def serialize_lockfile(lock: Lockfile) -> str:
    """Render deterministic TOML 1.0 lockfile (UTF-8 No-BOM, LF only, sorted by code point)."""
    lines: list[str] = [
        f"entries_sha256 = {_toml_str(lock.entries_sha256)}",
        f"lock_version = {lock.lock_version}",
    ]
    for entry in sorted(lock.modules, key=lambda e: e.path):
        lines.extend(
            [
                "",
                "[[modules]]",
                f"path = {_toml_str(entry.path)}",
                f"sha256 = {_toml_str(entry.sha256)}",
                f"size = {entry.size}",
            ]
        )
    for entry in sorted(lock.assets, key=lambda e: e.path):
        lines.extend(
            [
                "",
                "[[assets]]",
                f"path = {_toml_str(entry.path)}",
                f"sha256 = {_toml_str(entry.sha256)}",
                f"size = {entry.size}",
            ]
        )
    return "\n".join(lines) + "\n"


def generate_lockfile(
    root_dir: Path,
    *,
    asset_paths: list[str] | None = None,
    span: SourceSpan = _DEFAULT_SPAN,
) -> Lockfile:
    """Scan all ``*.thc`` modules under ``root_dir`` and produce a byte-deterministic ``Lockfile``."""
    root = root_dir.resolve()
    modules: list[LockEntry] = []
    rel_names_for_collision: list[str] = []

    for thc_file in sorted(root.rglob("*.thc"), key=lambda p: p.relative_to(root).as_posix()):
        if not thc_file.is_file():
            continue
        # Pass raw (pre-NFC) path into validate_ntfs_module_path so WTT 2.0 runs BEFORE NFC
        raw_rel_posix = thc_file.relative_to(root).as_posix()
        rel_posix = validate_ntfs_module_path(raw_rel_posix, span=span)
        rel_names_for_collision.append(rel_posix)
        raw = _read_bytes_open_once(thc_file, root_dir=root)
        modules.append(LockEntry(path=rel_posix, size=len(raw), sha256=_sha256_bytes(raw)))

    check_project_collisions(rel_names_for_collision, span=span)

    assets: list[LockEntry] = []
    for raw_asset in sorted(asset_paths or []):
        rel_posix = validate_ntfs_module_path(raw_asset, span=span)
        ap = root / rel_posix
        raw = _read_bytes_open_once(ap, root_dir=root)
        assets.append(LockEntry(path=rel_posix, size=len(raw), sha256=_sha256_bytes(raw)))

    modules.sort(key=lambda e: e.path)
    assets.sort(key=lambda e: e.path)
    digest = _compute_entries_sha256(modules, assets)
    return Lockfile(lock_version=1, entries_sha256=digest, modules=tuple(modules), assets=tuple(assets))


def load_lockfile(lock_path: Path, *, span: SourceSpan = _DEFAULT_SPAN) -> Lockfile:
    """Load and verify integrity (No-BOM, LF, ``entries_sha256``) of ``thaicode.lock``."""
    if not lock_path.is_file():
        raise make_e6xx(
            "E607",
            reason_th=f'ไม่พบไฟล์ล็อก "{lock_path.name}" ในโหมด frozen',
            span=span,
            reason_key="lockfile_missing",
        )
    try:
        raw = _read_bytes_open_once(lock_path, root_dir=lock_path.parent)
    except OSError as exc:
        raise make_e6xx(
            "E602",
            reason_th=f'ไม่สามารถอ่านไฟล์ล็อก "{lock_path.name}" ได้: {exc.strerror or exc}',
            span=span,
            reason_key="lockfile_read_error",
        ) from None
    if raw.startswith(b"\xef\xbb\xbf"):
        raise make_e6xx(
            "E602",
            reason_th="ไฟล์ thaicode.lock มี UTF-8 BOM (ต้องเป็น UTF-8 ไร้ BOM เท่านั้น)",
            span=span,
            reason_key="lockfile_has_bom",
        )
    if b"\r\n" in raw or b"\r" in raw:
        raise make_e6xx(
            "E602",
            reason_th="ไฟล์ thaicode.lock ใช้ตัวจบบรรทัด CRLF/CR (ต้องใช้ LF เท่านั้น)",
            span=span,
            reason_key="lockfile_non_lf",
        )
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise make_e6xx("E602", reason_th=f"อ่าน thaicode.lock ไม่ได้: {exc}", span=span) from None

    lock_ver = data.get("lock_version")
    entries_sha = data.get("entries_sha256")
    if lock_ver != 1 or not isinstance(entries_sha, str) or len(entries_sha) != 64:
        raise make_e6xx("E606", reason_th="โครงสร้างส่วนหัวของ thaicode.lock ไม่ถูกต้อง", span=span)

    def _parse_entries(raw_list: Any) -> list[LockEntry]:
        out: list[LockEntry] = []
        if raw_list is None:
            return out
        if not isinstance(raw_list, list):
            raise make_e6xx("E602", reason_th="รายการใน thaicode.lock ต้องเป็น array of tables", span=span)
        for item in raw_list:
            if not isinstance(item, dict):
                raise make_e6xx("E602", reason_th="สมาชิกใน thaicode.lock ไม่ถูกต้อง", span=span)
            p = str(item.get("path", ""))
            sz = item.get("size")
            h = str(item.get("sha256", ""))
            if not p or type(sz) is not int or sz < 0 or len(h) != 64:
                raise make_e6xx("E602", reason_th=f'รายการล็อกไม่สมบูรณ์: "{p}"', span=span)
            out.append(LockEntry(path=p, size=sz, sha256=h))
        return out

    modules = sorted(_parse_entries(data.get("modules")), key=lambda e: e.path)
    assets = sorted(_parse_entries(data.get("assets")), key=lambda e: e.path)
    expected_digest = _compute_entries_sha256(modules, assets)
    if entries_sha != expected_digest:
        raise make_e6xx(
            "E606",
            reason_th=f"entries_sha256 ไม่ตรง ({entries_sha[:12]} != {expected_digest[:12]})",
            span=span,
            reason_key="entries_sha256_mismatch",
        )
    return Lockfile(lock_version=1, entries_sha256=entries_sha, modules=tuple(modules), assets=tuple(assets))


def read_and_verify_locked_module(
    root_dir: Path,
    rel_posix: str,
    lock: Lockfile,
    *,
    span: SourceSpan = _DEFAULT_SPAN,
) -> str:
    """Open-Once, Read-Bytes, Verify size + SHA-256 against ``lock``, then decode UTF-8."""
    norm_rel = unicodedata.normalize("NFC", rel_posix)
    entry = lock.module_map().get(norm_rel)
    if entry is None:
        raise make_e6xx(
            "E603",
            reason_th=f'โมดูล "{norm_rel}" ไม่ได้อยู่ในรายการ thaicode.lock (โหมด frozen)',
            span=span,
            reason_key="unregistered_module_frozen",
        )

    target = (root_dir.resolve() / norm_rel).resolve()
    if not target.is_relative_to(root_dir.resolve()):
        raise make_e6xx("E626", reason_th=f'โมดูล "{norm_rel}" ออกนอกรากโปรเจกต์', span=span)

    try:
        raw = _read_bytes_open_once(target, root_dir=root_dir)
    except FileNotFoundError:
        raise make_e6xx(
            "E602",
            reason_th=f'ไฟล์โมดูล "{norm_rel}" ที่ระบุใน thaicode.lock หายไปจากดิสก์',
            span=span,
            reason_key="locked_module_missing_on_disk",
        ) from None
    except OSError as exc:
        raise make_e6xx(
            "E602",
            reason_th=f'ไม่สามารถอ่านไฟล์โมดูล "{norm_rel}" ได้: {exc.strerror or exc}',
            span=span,
            reason_key="locked_module_os_error",
        ) from None
    if len(raw) != entry.size:
        raise make_e6xx(
            "E602",
            reason_th=f'ขนาดไฟล์ "{norm_rel}" เปลี่ยนไป ({len(raw)} B != ล็อก {entry.size} B)',
            span=span,
            reason_key="lock_size_mismatch",
        )
    actual_sha = _sha256_bytes(raw)
    if actual_sha != entry.sha256:
        raise make_e6xx(
            "E602",
            reason_th=f'ค่า SHA-256 ของ "{norm_rel}" ไม่ตรงกับ thaicode.lock (อาจมี BOM หรือ CRLF drift)',
            span=span,
            reason_key="lock_sha256_mismatch",
        )
    if raw.startswith(b"\xef\xbb\xbf"):
        raise make_e6xx(
            "E602",
            reason_th=f'ไฟล์โมดูล "{norm_rel}" มี UTF-8 BOM ในโหมด frozen',
            span=span,
            reason_key="module_has_bom",
        )
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise make_e6xx("E602", reason_th=f'ไฟล์ "{norm_rel}" ไม่ใช่ UTF-8 ที่ถูกต้อง: {exc}', span=span) from None


# ---------------------------------------------------------------------------
# 3-Color DFS Static Import Graph (runs BEFORE evaluating top-level code)
# ---------------------------------------------------------------------------
_UNVISITED: int = 0
_VISITING: int = 1
_VISITED: int = 2


def verify_static_import_graph(
    entry_file: Path,
    *,
    root_dir: Path,
    manifest: ProjectManifest | None = None,
    lock: Lockfile | None = None,
    span: SourceSpan = _DEFAULT_SPAN,
) -> list[str]:
    """Build static import graph via 3-Color DFS and reject circular imports before execution.

    Returns topologically ordered list of visited POSIX relative module paths.
    """
    root = root_dir.resolve()
    entry_resolved = entry_file.resolve()
    if not entry_resolved.is_relative_to(root):
        raise make_e6xx("E626", reason_th="ไฟล์เริ่มต้นออกนอกรากโปรเจกต์", span=span)

    entry_rel = unicodedata.normalize("NFC", entry_resolved.relative_to(root).as_posix())
    colors: dict[str, int] = {}
    stack: list[str] = []
    topo_order: list[str] = []

    def _read_module_text(rel_posix: str) -> str:
        if lock is not None:
            return read_and_verify_locked_module(root, rel_posix, lock, span=span)
        try:
            raw = _read_bytes_open_once(root / rel_posix, root_dir=root)
            text = raw.decode("utf-8")
        except FileNotFoundError:
            raise make_e6xx(
                "E602",
                reason_th=f'ไม่พบไฟล์โมดูล "{rel_posix}"',
                span=span,
                reason_key="module_not_found",
            ) from None
        except (OSError, UnicodeDecodeError) as exc:
            raise make_e6xx(
                "E602",
                reason_th=f'ไม่สามารถอ่านไฟล์โมดูล "{rel_posix}" เป็น UTF-8 ได้: {exc}',
                span=span,
                reason_key="module_read_utf8_error",
            ) from None
        return text[1:] if text.startswith("\ufeff") else text

    def _validate_raw_relative_spec(raw_spec: str, cur_dir: Path, imp_span: SourceSpan) -> None:
        """Validate raw import specifier BEFORE NFC or Path.resolve().

        Blocks:
        - Pre-NFC WTT 2.0 violations (e.g. ./ก+่+ุ.thc)
        - Absolute, drive, UNC, and Win32 device paths (even when caller is in a subdir)
        - Reserved NTFS segments collapsed by '..' (e.g. CON/../a.thc)
        - Root escapes via '..'
        """
        from pathlib import PureWindowsPath as _PWP

        from thaicode.unicode_security import check_forbidden_cf

        check_forbidden_cf(raw_spec, span=imp_span)
        if not raw_spec or not raw_spec.strip():
            raise make_e6xx(
                "E624",
                reason_th="เส้นทางโมดูลว่างเปล่า",
                span=imp_span,
                reason_key="empty_path",
            )
        win = _PWP(raw_spec)
        if (
            raw_spec.startswith(("\\\\.\\", "\\\\?\\", "//", "\\\\", "/", "\\"))
            or win.is_absolute()
            or win.drive != ""
            or win.root != ""
        ):
            raise make_e6xx(
                "E626",
                reason_th=f'ห้ามใช้พาธสัมบูรณ์, UNC หรือ device path: "{raw_spec}"',
                span=imp_span,
                reason_key="absolute_or_unc_path",
            )
        rel_base = cur_dir.relative_to(root).as_posix()
        joined_pre = f"{rel_base}/{raw_spec}" if rel_base != "." else raw_spec
        # Validate raw (pre-NFC!) joined path so WTT 2.0 runs BEFORE NFC and '..' depth is exact
        validate_ntfs_module_path(joined_pre, span=imp_span)

    def _resolve_edge(current_rel: str, raw_spec: str, imp_span: SourceSpan) -> str | None:
        # Check stdlib prefix first; keep raw_spec un-normalized until after WTT 2.0 validation!
        if raw_spec.startswith(STDLIB_NAMESPACE):
            return None  # Built-in stdlib has no user-file edges
        if unicodedata.normalize("NFC", raw_spec).startswith(STDLIB_NAMESPACE):
            return None

        cur_dir = (root / current_rel).parent
        if manifest is not None:
            aliased = manifest.resolve_alias(raw_spec, span=imp_span)
            if aliased is not None:
                aliased_nfc = validate_ntfs_module_path(aliased, span=imp_span)
                cand = (root / aliased_nfc).resolve()
            elif raw_spec.startswith(("./", "../")):
                _validate_raw_relative_spec(raw_spec, cur_dir, imp_span)
                spec_nfc = unicodedata.normalize("NFC", raw_spec)
                cand = (cur_dir / spec_nfc).resolve()
            else:
                # Reject absolute/Cf/WTT hazards first if present, else E608 unknown namespace
                if raw_spec.startswith(("/", "\\")) or ":" in raw_spec:
                    _validate_raw_relative_spec(raw_spec, cur_dir, imp_span)
                raise make_e6xx(
                    "E608",
                    reason_th=f'ไม่พบเนมสเปซหรือ alias "{raw_spec}" ใน thaicode.toml (ใช้ ./ หรือ ../ สำหรับพาธสัมพัทธ์)',
                    span=imp_span,
                    reason_key="unknown_module_namespace",
                )
        else:
            _validate_raw_relative_spec(raw_spec, cur_dir, imp_span)
            spec_nfc = unicodedata.normalize("NFC", raw_spec)
            cand = (cur_dir / spec_nfc).resolve()

        if not cand.is_relative_to(root):
            raise make_e6xx(
                "E626",
                reason_th=f'การนำเข้า "{raw_spec}" ออกนอกรากโปรเจกต์',
                span=imp_span,
                reason_key="static_graph_escape",
            )
        rel = unicodedata.normalize("NFC", cand.relative_to(root).as_posix())
        validate_ntfs_module_path(rel, span=imp_span)
        return rel

    def _dfs(node_rel: str) -> None:
        colors[node_rel] = _VISITING
        stack.append(node_rel)
        text = _read_module_text(node_rel)
        prog = parse(tokenize(text, filename=node_rel))

        edges: list[tuple[str, SourceSpan]] = []
        for stmt in prog.statements:
            if isinstance(stmt, (ImportStmt, FromImportStmt)):
                spec = str(stmt.path_token.literal)
                target_rel = _resolve_edge(node_rel, spec, stmt.path_token.span)
                if target_rel is not None:
                    edges.append((target_rel, stmt.path_token.span))

        # Sort edges deterministically by POSIX path so cycle traces are 100% reproducible
        edges.sort(key=lambda item: item[0])

        for target_rel, edge_span in edges:
            state = colors.get(target_rel, _UNVISITED)
            if state == _VISITING:
                cycle_start = stack.index(target_rel)
                cycle_chain = " -> ".join([*stack[cycle_start:], target_rel])
                raise make_e6xx(
                    "E605",
                    reason_th=f"วงจรนำเข้า: {cycle_chain}",
                    span=edge_span,
                    reason_key="static_circular_import",
                )
            if state == _UNVISITED:
                _dfs(target_rel)

        stack.pop()
        colors[node_rel] = _VISITED
        topo_order.append(node_rel)

    _dfs(entry_rel)
    return topo_order


# ---------------------------------------------------------------------------
# v2.1.0 Lightweight Package Lockfile (`thaicode.lock` v1.0) Parity Verifier
# ---------------------------------------------------------------------------

def compute_canonical_tree_sha256(
    root_dir: Path,
    *,
    exec_paths: frozenset[str] | None = None,
) -> str:
    """Compute canonical ``tree-sha256`` matching Rust ``tc-service::pkg`` byte-for-byte.

    Format per file sorted lexicographically by UTF-8 bytes of POSIX relative path:
    ``<64-hex-sha256> <exec-bit-0-or-1> <rel-posix-path>\\n``
    On non-POSIX platforms (Windows), optional ``exec_paths`` loaded from
    ``cas_root/meta/<tree-sha256>.exec-manifest`` preserves archive ``+x`` bits.
    """
    root = root_dir.resolve()
    rows: list[tuple[str, str, str]] = []
    for path in root.rglob("*"):
        if path.is_symlink():
            raise make_e8xx(
                "E807",
                reason_th=f"พบ Symlink ใน Local CAS: {path.name}",
                span=_DEFAULT_SPAN,
                reason_key="cas_symlink",
            )
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        raw = path.read_bytes()
        digest = _sha256_bytes(raw)
        if os.name == "posix":
            exec_bit = "1" if (path.stat().st_mode & 0o111) else "0"
        else:
            exec_bit = "1" if (exec_paths is not None and rel in exec_paths) else "0"
        rows.append((rel, digest, exec_bit))
    rows.sort(key=lambda item: item[0].encode("utf-8"))
    manifest = "".join(f"{digest} {exec_bit} {rel}\n" for rel, digest, exec_bit in rows)
    return _sha256_bytes(manifest.encode("utf-8"))


def load_pkg_lockfile_v1(lock_path: Path, *, span: SourceSpan = _DEFAULT_SPAN) -> dict[str, Any]:
    """Read-only parser & static verifier for ``thaicode.lock`` v1.0 (Dual-Engine parity)."""
    raw = lock_path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise make_e8xx("E800", reason_th="ไฟล์ thaicode.lock v1.0 ห้ามมี UTF-8 BOM", span=span)
    if b"\r" in raw:
        raise make_e8xx("E800", reason_th="ไฟล์ thaicode.lock v1.0 ต้องใช้ LF เท่านั้น", span=span)
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise make_e8xx("E800", reason_th=f"อ่าน thaicode.lock v1.0 ไม่สำเร็จ: {exc}", span=span) from None

    if data.get("lock-version") != "1.0":
        raise make_e8xx("E800", reason_th='lock-version ต้องเป็น "1.0"', span=span)
    if data.get("resolver") not in ("mvs-1", "pubgrub-1"):
        raise make_e8xx("E800", reason_th="resolver ไม่รองรับ", span=span)
    if data.get("package-policy") not in ("nfc-uts39-single-script", "ascii-strict"):
        raise make_e8xx("E800", reason_th="package-policy ไม่รองรับ", span=span)

    reg = data.get("registry")
    if not isinstance(reg, dict) or not isinstance(reg.get("snapshot-sha256"), str) or len(reg["snapshot-sha256"]) != 64:
        raise make_e8xx("E800", reason_th="ส่วน [registry] ไม่ครบหรือ snapshot-sha256 ไม่ถูกต้อง", span=span)

    pkgs = data.get("package", [])
    if not isinstance(pkgs, list):
        raise make_e8xx("E800", reason_th="ส่วน [[package]] ต้องเป็นรายการ", span=span)
    for pkg in pkgs:
        if not isinstance(pkg, dict):
            raise make_e8xx("E800", reason_th="รายการแพ็กเกจต้องเป็นตาราง", span=span)
        if pkg.get("build-policy") != "none":
            raise make_e8xx("E809", reason_th=f'build-policy ต้องเป็น "none" ({pkg.get("id")})', span=span)
        if pkg.get("source-kind") == "git":
            cid = str(pkg.get("commit-id", ""))
            if len(cid) != 40 or not all(ch in "0123456789abcdef" for ch in cid):
                raise make_e8xx("E804", reason_th="source-kind=git ต้องใช้ Full 40-char SHA", span=span)
        pid = str(pkg.get("id", ""))
        if unicodedata.normalize("NFC", pid) != pid:
            raise make_e8xx("E802", reason_th=f'ชื่อแพ็กเกจ "{pid}" ไม่ใช่ NFC', span=span)
    return data


def verify_pkg_lockfile_offline(lock_path: Path, cas_root: Path) -> dict[str, Any]:
    """Verify ``thaicode.lock`` v1.0 against Local CAS offline (Python LTS parity)."""
    data = load_pkg_lockfile_v1(lock_path)
    pkgs = data.get("package", [])
    verified = 0
    for pkg in pkgs:
        expected_tree = str(pkg["tree-sha256"])
        tree_dir = cas_root / "trees" / expected_tree
        if not tree_dir.is_dir():
            raise make_e8xx("E801", reason_th=f'ไม่พบแพ็กเกจ {pkg["id"]} ใน Local CAS', span=_DEFAULT_SPAN)
        exec_paths: frozenset[str] | None = None
        if os.name != "posix":
            exec_manifest = cas_root / "meta" / f"{expected_tree}.exec-manifest"
            if exec_manifest.is_file():
                exec_paths = frozenset(
                    ln.strip() for ln in exec_manifest.read_text(encoding="utf-8").splitlines() if ln.strip()
                )
        actual_tree = compute_canonical_tree_sha256(tree_dir, exec_paths=exec_paths)
        if actual_tree != expected_tree:
            raise make_e8xx("E808", reason_th=f'tree-sha256 ไม่ตรงสำหรับ {pkg["id"]}', span=_DEFAULT_SPAN)
        verified += 1
    return {
        "ok": True,
        "verified_packages": verified,
        "meta_version": int(data["registry"]["meta-version"]),
        "snapshot_sha256": str(data["registry"]["snapshot-sha256"]),
    }
