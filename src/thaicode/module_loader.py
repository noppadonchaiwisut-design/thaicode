"""Module System, Safe Windows NTFS Path Loader, and Registry for ThaiCode v0.3.

Implements ThaiCode v0.3 Spec Section 5:
- ``SourceLoader`` protocol & ``FileSourceLoader`` (hook for Pyodide Virtual FS in v0.5.0)
  with a 6-step Windows NTFS safe path resolution pipeline:
  1. Unicode NFC normalization + empty/NUL rejection (E402)
  2. Reject absolute paths, Windows drives (``C:...``), and UNC paths (E402)
  3. Resolve relative to ``caller_file.parent`` (or ``project_root`` in REPL/``-c``)
  4. ``Path.resolve(strict=True)`` before ``is_relative_to(project_root)`` containment,
     file check (E401), and ``.thc`` extension enforcement (E406)
  5. Deduplicate NTFS case-insensitive aliases via ``(st_dev, st_ino)``
  6. Read strictly with ``encoding="utf-8-sig", errors="strict"`` (E404)
- ``ModuleRegistry`` with 4-state lifecycle (``UNLOADED``/``LOADING``/``LOADED``/``FAILED``),
  PEP 814 ``frozendict`` exports, PEP 661 ``sentinel`` uninitialized marker,
  Diamond Dependency single evaluation, Fail-Fast Circular Import (E403) with
  trimmed cycle chain, Python ``sys.modules``-style Rollback, and reserved
  ``"มาตรฐาน/..."`` prefix hook for v0.4.0.
"""

from __future__ import annotations

import os
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from pathlib import Path, PureWindowsPath
from typing import Any, Protocol

from thaicode._compat import make_frozen_dict, make_sentinel
from thaicode._win_fs import SandboxEscapeError, open_verified_text_file
from thaicode.diagnostics import (
    make_e401,
    make_e402,
    make_e403,
    make_e404,
    make_e405,
    make_e406,
)
from thaicode.environment import ThaiCodeModule
from thaicode.stdlib.fs_adapter import _WIN32_RESERVED_NAMES
from thaicode.tokens import SourceSpan
from thaicode.unicode_security import FORBIDDEN_CF_CHARS

STDLIB_PREFIX: str = "มาตรฐาน/"
MAX_IMPORT_DEPTH: int = 64

# PEP 661 native sentinel on Python 3.15+ (with Python 3.14 fallback via _compat)
_UNINITIALIZED_MODULE: Any = make_sentinel("UNINITIALIZED_MODULE")


class ModuleState(Enum):
    """Lifecycle states of a module tracked by ``ModuleRegistry`` (v0.3 Spec 5.2)."""

    UNLOADED = "UNLOADED"
    LOADING = "LOADING"
    LOADED = "LOADED"
    FAILED = "FAILED"


@dataclass(slots=True)
class ModuleRecord:
    """Mutable cache record for a single canonical module in ``ModuleRegistry``."""

    canonical_path: Path
    display_name: str
    state: ModuleState = ModuleState.UNLOADED
    module: Any = _UNINITIALIZED_MODULE


class SourceLoader(Protocol):
    """Pluggable module source loader interface (Pyodide Virtual FS hook for v0.5.0)."""

    project_root: Path

    def resolve_path(
        self,
        raw_specifier: str,
        *,
        caller_file: Path | None,
        span: SourceSpan,
    ) -> Path: ...

    def canonicalize_existing(self, file_path: Path) -> Path | None: ...

    def read_source(
        self,
        canonical_path: Path,
        *,
        specifier: str,
        span: SourceSpan,
    ) -> str: ...

    def format_display_name(self, canonical_path: Path) -> str: ...


class FileSourceLoader:
    """Windows NTFS-safe filesystem source loader implementing the 6-step path pipeline."""

    def __init__(self, project_root: Path | str) -> None:
        self.project_root: Path = Path(project_root)
        self._identity_map: dict[tuple[int, int] | str, Path] = {}

    def _resolved_root(self, *, specifier: str, span: SourceSpan) -> Path:
        try:
            return self.project_root.resolve(strict=True)
        except OSError as exc:
            raise make_e405(
                specifier=specifier,
                reason_th=f"ไม่สามารถคลี่พาธโฟลเดอร์โครงการหลักได้: {exc.strerror or exc}",
                span=span,
                internal_ctx={"rule": "project_root_resolve_failed", "root": str(self.project_root)},
            ) from None

    def _deduplicate_path(
        self,
        resolved: Path,
        *,
        specifier: str,
        span: SourceSpan,
    ) -> Path:
        try:
            st = os.stat(resolved)
        except OSError as exc:
            raise make_e405(
                specifier=specifier,
                reason_th=exc.strerror or str(exc),
                span=span,
                internal_ctx={"rule": "module_stat_failed", "path": str(resolved)},
            ) from None

        file_key: tuple[int, int] | str = (
            (st.st_dev, st.st_ino)
            if st.st_ino != 0
            else os.path.normcase(str(resolved))
        )
        existing = self._identity_map.get(file_key)
        if existing is not None:
            return existing
        self._identity_map[file_key] = resolved
        return resolved

    def canonicalize_existing(self, file_path: Path) -> Path | None:
        """Canonicalize an already-existing entry script path for cycle tracking."""
        try:
            resolved = file_path.resolve(strict=True)
            if not resolved.is_file():
                return None
            st = os.stat(resolved)
        except (OSError, RuntimeError):
            return None

        file_key: tuple[int, int] | str = (
            (st.st_dev, st.st_ino)
            if st.st_ino != 0
            else os.path.normcase(str(resolved))
        )
        existing = self._identity_map.get(file_key)
        if existing is not None:
            return existing
        self._identity_map[file_key] = resolved
        return resolved

    def resolve_path(
        self,
        raw_specifier: str,
        *,
        caller_file: Path | None,
        span: SourceSpan,
    ) -> Path:
        """Execute Steps 1–5 of the safe path pipeline and return a canonical ``Path``."""
        # Step 1: Unicode NFC normalization + empty/NUL/control-char/Cf-BiDi guard (never NFKC)
        if any(ch in FORBIDDEN_CF_CHARS for ch in raw_specifier):
            raise make_e402(
                specifier=raw_specifier,
                reason_th="พาธมีอักขระควบคุม Cf หรือ BiDi ต้องห้าม (Trojan Source)",
                span=span,
                internal_ctx={"rule": "forbidden_cf_bidi_specifier"},
            )
        specifier = unicodedata.normalize("NFC", raw_specifier)
        if not specifier or not specifier.strip() or any(ord(ch) < 32 for ch in specifier):
            raise make_e402(
                specifier=raw_specifier,
                reason_th="พาธว่างเปล่าหรือมีอักขระควบคุมต้องห้าม (รวม NUL)",
                span=span,
                internal_ctx={"rule": "empty_or_control_specifier"},
            )

        # Step 2: Reject absolute paths, Windows drives (C:\..., C:a.thc), and UNC paths
        win_path = PureWindowsPath(specifier)
        if (
            win_path.is_absolute()
            or win_path.drive != ""
            or specifier.startswith(("/", "\\"))
        ):
            raise make_e402(
                specifier=specifier,
                reason_th="ไม่อนุญาตให้ใช้พาธสัมบูรณ์ ไดรฟ์ Windows หรือพาธเครือข่าย",
                span=span,
                internal_ctx={"rule": "absolute_or_drive_path", "specifier": specifier},
            )

        # Step 2.5 (v1.0.0 W1): Reject NTFS ADS (':'), trailing space/dot, and Win32 reserved device names
        # (OS-level invalid filename characters like '*' intentionally reach resolve() -> E405)
        if ":" in specifier:
            raise make_e402(
                specifier=specifier,
                reason_th="ไม่อนุญาตเครื่องหมาย ':' (NTFS Alternate Data Stream) ในพาธโมดูล",
                span=span,
                internal_ctx={"rule": "module_win32_ads_colon"},
            )
        for seg in specifier.replace("\\", "/").split("/"):
            if not seg or seg in (".", ".."):
                continue
            if seg != seg.strip(" ") or seg.endswith("."):
                raise make_e402(
                    specifier=specifier,
                    reason_th="ชื่อไฟล์หรือโฟลเดอร์ห้ามมีช่องว่างนำหน้า/ต่อท้าย หรือลงท้ายด้วยจุด '.'",
                    span=span,
                    internal_ctx={"rule": "module_win32_trailing_space_or_dot", "segment": seg},
                )
            base_upper = seg.upper()
            stem_upper = PureWindowsPath(seg).stem.upper()
            head_upper = seg.split(".", 1)[0].upper()
            if (
                base_upper in _WIN32_RESERVED_NAMES
                or stem_upper in _WIN32_RESERVED_NAMES
                or head_upper in _WIN32_RESERVED_NAMES
            ):
                raise make_e402(
                    specifier=specifier,
                    reason_th=f'ชื่อ "{seg}" เป็นชื่ออุปกรณ์สงวนของ Windows (เช่น CON, NUL, COM1)',
                    span=span,
                    internal_ctx={"rule": "module_win32_reserved_name", "segment": seg},
                )

        # Step 3: Resolve relative to caller_file.parent (or project_root in REPL/-c)
        base_dir = caller_file.parent if caller_file is not None else self.project_root
        candidate = base_dir / Path(specifier.replace("\\", "/"))

        # Step 4: resolve(strict=True) BEFORE containment check (blocks CWE-22, sibling prefix, symlinks)
        root_resolved = self._resolved_root(specifier=specifier, span=span)
        try:
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError:
            # Even when the target does not exist, still flag traversal escaping project_root as E402.
            try:
                non_strict = candidate.resolve(strict=False)
                if not non_strict.is_relative_to(root_resolved):
                    raise make_e402(
                        specifier=specifier,
                        reason_th="พาธพยายามออกนอกขอบเขตโฟลเดอร์โครงการหลัก",
                        span=span,
                        internal_ctx={
                            "rule": "path_escape_missing",
                            "candidate": str(non_strict),
                            "root": str(root_resolved),
                        },
                    ) from None
            except (OSError, RuntimeError):
                pass
            raise make_e401(
                specifier=specifier,
                span=span,
                internal_ctx={"rule": "module_file_not_found", "candidate": str(candidate)},
            ) from None
        except (OSError, RuntimeError) as exc:
            raise make_e405(
                specifier=specifier,
                reason_th=getattr(exc, "strerror", None) or str(exc),
                span=span,
                internal_ctx={"rule": "module_resolve_oserror", "candidate": str(candidate)},
            ) from None

        if not resolved.is_relative_to(root_resolved):
            raise make_e402(
                specifier=specifier,
                reason_th="พาธปลายทางออกนอกขอบเขตโฟลเดอร์โครงการหลักหรือผ่าน Symlink Escape",
                span=span,
                internal_ctx={
                    "rule": "path_escape",
                    "resolved": str(resolved),
                    "root": str(root_resolved),
                },
            )

        if not resolved.is_file():
            raise make_e401(
                specifier=specifier,
                span=span,
                message_override=f'พาธ "{specifier}" ไม่ใช่ไฟล์โมดูล (เป็นโฟลเดอร์)',
                hint_override='ระบุพาธไปยังไฟล์สคริปต์นามสกุล ".thc"',
                internal_ctx={"rule": "module_is_directory", "resolved": str(resolved)},
            )

        if resolved.suffix.lower() != ".thc":
            raise make_e406(
                specifier=specifier,
                span=span,
                internal_ctx={
                    "rule": "module_non_thc_extension",
                    "suffix": resolved.suffix,
                },
            )

        # Step 5: Deduplicate NTFS case-insensitive aliases via (st_dev, st_ino)
        return self._deduplicate_path(resolved, specifier=specifier, span=span)

    def read_source(
        self,
        canonical_path: Path,
        *,
        specifier: str,
        span: SourceSpan,
    ) -> str:
        """Step 6: Read module source strictly as UTF-8 via handle-verified TOCTOU check."""
        root_resolved = self._resolved_root(specifier=specifier, span=span)
        try:
            with open_verified_text_file(
                canonical_path,
                root_path=root_resolved,
                mode="r",
                encoding="utf-8-sig",
                errors="strict",
            ) as fh:
                return fh.read()
        except SandboxEscapeError:
            raise make_e402(
                specifier=specifier,
                reason_th="ตรวจพบเส้นทางปลายทางของ Handle ออกนอกขอบเขตโฟลเดอร์โครงการหลัก (TOCTOU / Symlink Escape)",
                span=span,
                internal_ctx={"rule": "module_handle_toctou_escape", "path": str(canonical_path)},
            ) from None
        except UnicodeDecodeError as exc:
            raise make_e404(
                specifier=specifier,
                span=span,
                internal_ctx={
                    "rule": "module_invalid_utf8",
                    "path": str(canonical_path),
                    "start": exc.start,
                },
            ) from None
        except OSError as exc:
            raise make_e405(
                specifier=specifier,
                reason_th=exc.strerror or str(exc),
                span=span,
                internal_ctx={"rule": "module_read_oserror", "path": str(canonical_path)},
            ) from None

    def format_display_name(self, canonical_path: Path) -> str:
        """Return a concise project-relative POSIX display name for diagnostics and repr."""
        try:
            root_resolved = self.project_root.resolve(strict=False)
            return canonical_path.relative_to(root_resolved).as_posix()
        except ValueError:
            return canonical_path.name


class ModuleRegistry:
    """Caches loaded modules, prevents circular imports, and manages rollback."""

    def __init__(
        self,
        project_root: Path | str | None = None,
        *,
        loader: SourceLoader | None = None,
        builtin_modules: dict[str, ThaiCodeModule] | None = None,
        max_import_depth: int = MAX_IMPORT_DEPTH,
    ) -> None:
        self.loader: SourceLoader = (
            loader
            if loader is not None
            else FileSourceLoader(project_root if project_root is not None else Path.cwd())
        )
        self.builtin_modules: dict[str, ThaiCodeModule] = (
            dict(builtin_modules) if builtin_modules is not None else {}
        )
        self.max_import_depth: int = max(1, max_import_depth)
        self._records: dict[Path, ModuleRecord] = {}
        self._load_stack: list[Path] = []
        self._manifest_loaded: bool = False
        self._project_manifest: Any = None
        self._project_lock: Any = None

    def _ensure_project_manifest(self, span: SourceSpan) -> tuple[Any, Any]:
        """Lazily load ``thaicode.toml`` & ``thaicode.lock`` when present in ``project_root``."""
        if self._manifest_loaded:
            return self._project_manifest, self._project_lock
        manifest_path = self.project_root / "thaicode.toml"
        if not manifest_path.is_file():
            self._manifest_loaded = True
            return None, None
        from thaicode.project_lock import load_lockfile, load_project_manifest

        # Only cache after both manifest and lockfile succeed (never cache None on error!)
        manifest = load_project_manifest(self.project_root, span=span)
        lock = None
        if manifest.lock_mode == "frozen":
            lock = load_lockfile(self.project_root / "thaicode.lock", span=span)
        self._project_manifest = manifest
        self._project_lock = lock
        self._manifest_loaded = True
        return manifest, lock

    @property
    def project_root(self) -> Path:
        return self.loader.project_root

    @contextmanager
    def track_entry_file(self, entry_file: Path | None) -> Iterator[None]:
        """Temporarily register an entry script as ``LOADING`` so cycles back to it raise E403."""
        if entry_file is None:
            yield
            return

        canonical = self.loader.canonicalize_existing(entry_file)
        if canonical is None or canonical in self._records:
            yield
            return

        display_name = self.loader.format_display_name(canonical)
        record = ModuleRecord(
            canonical_path=canonical,
            display_name=display_name,
            state=ModuleState.LOADING,
        )
        self._records[canonical] = record
        self._load_stack.append(canonical)
        try:
            yield
        finally:
            if self._load_stack and self._load_stack[-1] == canonical:
                self._load_stack.pop()
            elif canonical in self._load_stack:
                self._load_stack.remove(canonical)
            self._records.pop(canonical, None)

    def load_module(
        self,
        raw_specifier: str,
        *,
        caller_file: Path | None,
        span: SourceSpan,
        execute_module: Callable[[str, Path, str], dict[str, Any]],
    ) -> ThaiCodeModule:
        """Load (or return cached) ``ThaiCodeModule`` for ``raw_specifier``."""
        specifier = unicodedata.normalize("NFC", raw_specifier)

        # Reserved standard library hook ("มาตรฐาน/...") — never touches disk
        if specifier.startswith(STDLIB_PREFIX):
            builtin_mod = self.builtin_modules.get(specifier)
            if builtin_mod is not None:
                return builtin_mod
            raise make_e401(
                specifier=specifier,
                span=span,
                message_override=f'ไม่พบโมดูลมาตรฐาน "{specifier}"',
                hint_override=(
                    'โมดูลมาตรฐานที่รองรับคือ: "มาตรฐาน/ไฟล์", "มาตรฐาน/JSON", '
                    '"มาตรฐาน/วันที่", "มาตรฐาน/เงินบาท", "มาตรฐาน/ไบต์", '
                    '"มาตรฐาน/ทรัพยากร", "มาตรฐาน/ฐานข้อมูล", "มาตรฐาน/เว็บ" '
                    'หรือใช้พาธสัมพัทธ์ไปยังไฟล์ ".thc" ของโครงการ'
                ),
                internal_ctx={"rule": "unknown_stdlib_module", "specifier": specifier},
            )

        manifest, lock = self._ensure_project_manifest(span)
        effective_specifier = specifier
        effective_caller = caller_file
        if manifest is not None:
            aliased = manifest.resolve_alias(specifier, span=span)
            if aliased is not None:
                effective_specifier = aliased
                effective_caller = None  # Resolve alias relative to project_root
            elif not specifier.startswith(("./", "../")):
                from thaicode.diagnostics import make_e6xx

                raise make_e6xx(
                    "E608",
                    reason_th=f'ไม่พบเนมสเปซหรือ alias "{specifier}" ใน thaicode.toml (ใช้ ./ หรือ ../ สำหรับพาธสัมพัทธ์)',
                    span=span,
                    reason_key="unknown_module_namespace",
                )

        canonical = self.loader.resolve_path(
            effective_specifier,
            caller_file=effective_caller,
            span=span,
        )

        existing = self._records.get(canonical)
        if existing is not None:
            if existing.state is ModuleState.LOADED:
                return existing.module
            if existing.state is ModuleState.LOADING:
                cycle_start = (
                    self._load_stack.index(canonical)
                    if canonical in self._load_stack
                    else 0
                )
                cycle_paths = [*self._load_stack[cycle_start:], canonical]
                cycle_chain = " -> ".join(
                    self.loader.format_display_name(p) for p in cycle_paths
                )
                raise make_e403(
                    cycle_chain=cycle_chain,
                    span=span,
                    internal_ctx={
                        "rule": "circular_import",
                        "cycle": [str(p) for p in cycle_paths],
                    },
                )

        if len(self._load_stack) >= self.max_import_depth:
            raise make_e402(
                specifier=specifier,
                reason_th=(
                    f"ความลึกของการนำเข้าโมดูลซ้อนกันเกินขีดจำกัดสูงสุด ({self.max_import_depth} ชั้น)"
                ),
                span=span,
                internal_ctx={
                    "rule": "max_import_depth",
                    "depth": len(self._load_stack),
                    "limit": self.max_import_depth,
                },
            )

        if lock is not None:
            from thaicode.project_lock import read_and_verify_locked_module

            rel_posix = unicodedata.normalize(
                "NFC", canonical.relative_to(self.project_root.resolve()).as_posix()
            )
            source = read_and_verify_locked_module(
                self.project_root, rel_posix, lock, span=span
            )
        else:
            source = self.loader.read_source(canonical, specifier=effective_specifier, span=span)
        display_name = self.loader.format_display_name(canonical)

        record = ModuleRecord(
            canonical_path=canonical,
            display_name=display_name,
            state=ModuleState.LOADING,
        )
        self._records[canonical] = record
        self._load_stack.append(canonical)
        try:
            raw_exports = execute_module(source, canonical, display_name)
            public_exports = make_frozen_dict(
                {k: v for k, v in raw_exports.items() if not k.startswith("_")}
            )
            mod = ThaiCodeModule(
                name=display_name,
                exports=public_exports,
                path=str(canonical),
            )
            record.module = mod
            record.state = ModuleState.LOADED
            return mod
        except BaseException:
            # Python sys.modules-style Rollback: remove only this failed module,
            # leaving previously LOADED dependencies intact.
            record.state = ModuleState.FAILED
            self._records.pop(canonical, None)
            raise
        finally:
            if self._load_stack and self._load_stack[-1] == canonical:
                self._load_stack.pop()
            elif canonical in self._load_stack:
                self._load_stack.remove(canonical)
