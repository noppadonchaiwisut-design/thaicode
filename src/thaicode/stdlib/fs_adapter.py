"""Pluggable ``TextFileAdapter`` Protocol & Win32-safe ``LocalTextFileAdapter``.

Implements ThaiCode v0.4 Spec Section 2.1 & Section 3.1:
- ``TextFileAdapter`` Protocol (hook for Pyodide Virtual FS in v0.5.0)
- ``LocalTextFileAdapter`` enforcing the 4-step Windows safe path pipeline:
  1. NFC normalization + reject empty / NUL / control chars (0–31) -> ``E501``
  2. Reject UNC paths, absolute paths, and drive-relative paths (``C:foo``) -> ``E501``
  3. Reject Win32 forbidden chars (``< > : " | ? *``), leading/trailing space,
     trailing dot ``.``, and Win32 reserved device names
     (``CON``, ``PRN``, ``AUX``, ``NUL``, ``COM1–9``, ``COM¹–³``, ``LPT1–9``, ``LPT¹–³``)
     via both ``stem.upper()`` and ``part.split(".", 1)[0].upper()`` -> ``E501``
  4. Resolve ``project_root`` (and optional ``โฟลเดอร์ฐาน`` sub-base strictly inside
     ``project_root``) via ``Path.resolve()`` BEFORE ``is_relative_to()`` -> ``E501`` / ``E502``
- Explicit ``encoding="utf-8-sig"`` / ``"utf-8"`` + ``errors="strict"`` (``E503``)
  and ``newline="\\n"`` on writes (independent of ``PYTHONUTF8=0``).
"""

from __future__ import annotations

import unicodedata
from pathlib import Path, PureWindowsPath
from typing import Protocol

from thaicode._win_fs import SandboxEscapeError, open_verified_text_file
from thaicode.diagnostics import make_e501, make_e502, make_e503
from thaicode.tokens import SourceSpan

_WIN32_FORBIDDEN_CHARS: frozenset[str] = frozenset('<>:"|?*')

_WIN32_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        "COM\u00b9",  # COM¹
        "COM\u00b2",  # COM²
        "COM\u00b3",  # COM³
        *(f"LPT{i}" for i in range(1, 10)),
        "LPT\u00b9",  # LPT¹
        "LPT\u00b2",  # LPT²
        "LPT\u00b3",  # LPT³
    }
)


class TextFileAdapter(Protocol):
    """Abstract text file adapter interface (Pyodide Virtual FS hook for v0.5.0)."""

    project_root: Path

    def resolve_safe_path(
        self,
        raw_path: str,
        *,
        base_subpath: str | None = None,
        must_exist: bool = False,
        span: SourceSpan,
    ) -> tuple[Path, str]: ...

    def file_exists(self, raw_path: str, *, span: SourceSpan) -> bool: ...

    def read_text(
        self,
        raw_path: str,
        *,
        strip_bom: bool = True,
        span: SourceSpan,
    ) -> str: ...

    def write_text(
        self,
        raw_path: str,
        content: str,
        *,
        overwrite: bool = False,
        create_dirs: bool = False,
        span: SourceSpan,
    ) -> str: ...

    def append_text(
        self,
        raw_path: str,
        content: str,
        *,
        create_if_missing: bool = True,
        span: SourceSpan,
    ) -> str: ...


class LocalTextFileAdapter:
    """Windows-safe local filesystem adapter sandboxed strictly to ``project_root``."""

    def __init__(self, project_root: Path | str) -> None:
        self.project_root: Path = Path(project_root)

    def _validate_relative_str(
        self,
        raw_path: str,
        *,
        span: SourceSpan,
        allow_trailing_slash: bool = False,
    ) -> str:
        """Execute Steps 1–3 of the Win32 safe path pipeline and return NFC path string."""
        # Step 1: NFC normalization + non-empty + reject control chars 0..31
        path_nfc = unicodedata.normalize("NFC", raw_path)
        if not path_nfc or not path_nfc.strip():
            raise make_e501(
                path=raw_path,
                reason_th="เส้นทางไฟล์ว่างเปล่า",
                span=span,
                internal_ctx={"rule": "file_empty_path"},
            )
        for ch in path_nfc:
            if ord(ch) < 32:
                raise make_e501(
                    path=raw_path,
                    reason_th=f"พบอักขระควบคุมต้องห้าม (รหัส U+{ord(ch):04X})",
                    span=span,
                    internal_ctx={"rule": "file_control_char", "codepoint": ord(ch)},
                )

        # Step 2: Reject UNC paths, absolute paths, and drive-relative paths (e.g. C:foo.txt)
        win_path = PureWindowsPath(path_nfc)
        if (
            path_nfc.startswith(("/", "\\"))
            or win_path.is_absolute()
            or win_path.drive != ""
        ):
            raise make_e501(
                path=path_nfc,
                reason_th="ไม่อนุญาตให้ใช้พาธสัมบูรณ์ ไดรฟ์ Windows หรือพาธเครือข่าย UNC",
                span=span,
                internal_ctx={"rule": "file_absolute_or_drive_or_unc", "path": path_nfc},
            )

        # Step 3: Validate every path component against Win32 naming rules
        raw_parts = path_nfc.replace("\\", "/").split("/")
        if allow_trailing_slash:
            while len(raw_parts) > 1 and raw_parts[-1] == "":
                raw_parts.pop()

        for part in raw_parts:
            if part == "":
                raise make_e501(
                    path=path_nfc,
                    reason_th="พบองค์ประกอบเส้นทางว่างเปล่า (เช่น เครื่องหมาย / ซ้อนกันหรือลงท้ายด้วย /)",
                    span=span,
                    internal_ctx={"rule": "file_empty_segment", "path": path_nfc},
                )
            if part in {".", ".."}:
                continue

            for ch in part:
                if ch in _WIN32_FORBIDDEN_CHARS:
                    raise make_e501(
                        path=path_nfc,
                        reason_th=f'พบอักขระต้องห้ามบน Windows ({ch!r}) ในชื่อ "{part}"',
                        span=span,
                        internal_ctx={
                            "rule": "file_win32_forbidden_char",
                            "char": ch,
                            "part": part,
                        },
                    )

            if part.startswith(" ") or part.endswith(" "):
                raise make_e501(
                    path=path_nfc,
                    reason_th=f'ชื่อไฟล์หรือโฟลเดอร์ "{part}" ห้ามมีช่องว่างนำหน้าหรือต่อท้าย',
                    span=span,
                    internal_ctx={"rule": "file_leading_or_trailing_space", "part": part},
                )

            if part.endswith("."):
                raise make_e501(
                    path=path_nfc,
                    reason_th=f'ชื่อไฟล์หรือโฟลเดอร์ "{part}" ห้ามลงท้ายด้วยจุด "."',
                    span=span,
                    internal_ctx={"rule": "file_trailing_dot", "part": part},
                )

            stem_upper = Path(part).stem.upper()
            before_first_dot_upper = part.split(".", 1)[0].upper()
            if (
                stem_upper in _WIN32_RESERVED_NAMES
                or before_first_dot_upper in _WIN32_RESERVED_NAMES
            ):
                raise make_e501(
                    path=path_nfc,
                    reason_th=f'ชื่อ "{part}" เป็นชื่ออุปกรณ์สงวนของระบบ Windows (Win32 Reserved Device Name)',
                    span=span,
                    internal_ctx={
                        "rule": "file_win32_reserved_name",
                        "part": part,
                        "stem": stem_upper,
                        "prefix": before_first_dot_upper,
                    },
                )

        return path_nfc

    def _resolve_root(self, *, path_label: str, span: SourceSpan) -> Path:
        try:
            return self.project_root.resolve(strict=True)
        except OSError as exc:
            raise make_e502(
                path=path_label,
                reason_th=f"ไม่สามารถคลี่พาธโฟลเดอร์โครงการหลักได้: {exc.strerror or exc}",
                span=span,
                internal_ctx={
                    "rule": "file_project_root_resolve_failed",
                    "root": str(self.project_root),
                },
            ) from None

    def resolve_safe_path(
        self,
        raw_path: str,
        *,
        base_subpath: str | None = None,
        must_exist: bool = False,
        span: SourceSpan,
    ) -> tuple[Path, str]:
        """Validate ``raw_path`` and return ``(resolved_path, project_relative_posix)``."""
        rel_nfc = self._validate_relative_str(raw_path, span=span, allow_trailing_slash=False)
        root = self._resolve_root(path_label=rel_nfc, span=span)

        # Step 4: Resolve optional sub-base strictly inside project_root
        if base_subpath is not None:
            sub_nfc = self._validate_relative_str(
                base_subpath,
                span=span,
                allow_trailing_slash=True,
            )
            try:
                base = (root / Path(sub_nfc.replace("\\", "/"))).resolve(strict=False)
            except (OSError, RuntimeError) as exc:
                raise make_e501(
                    path=base_subpath,
                    reason_th=f"ไม่สามารถคลี่โฟลเดอร์ฐานย่อยได้: {getattr(exc, 'strerror', None) or exc}",
                    span=span,
                    internal_ctx={"rule": "file_base_subpath_resolve_failed"},
                ) from None
            if not base.is_relative_to(root):
                raise make_e501(
                    path=base_subpath,
                    reason_th="โฟลเดอร์ฐานย่อยพยายามออกนอกขอบเขตโฟลเดอร์โครงการหลัก",
                    span=span,
                    internal_ctx={
                        "rule": "file_base_subpath_escape",
                        "base": str(base),
                        "root": str(root),
                    },
                )
        else:
            base = root

        candidate = base / Path(rel_nfc.replace("\\", "/"))
        try:
            target = candidate.resolve(strict=must_exist)
        except FileNotFoundError:
            # Always check sandbox escape BEFORE reporting file-not-found (E501 > E502)
            try:
                non_strict = candidate.resolve(strict=False)
                if not non_strict.is_relative_to(base) or not non_strict.is_relative_to(root):
                    raise make_e501(
                        path=rel_nfc,
                        reason_th="เส้นทางพยายามออกนอกขอบเขตโฟลเดอร์โครงการหลัก",
                        span=span,
                        internal_ctx={
                            "rule": "file_escape_missing",
                            "candidate": str(non_strict),
                            "base": str(base),
                            "root": str(root),
                        },
                    ) from None
            except (OSError, RuntimeError):
                pass
            raise make_e502(
                path=rel_nfc,
                reason_th="ไม่พบไฟล์หรือโฟลเดอร์ตามเส้นทางที่ระบุ",
                span=span,
                internal_ctx={"rule": "file_not_found", "candidate": str(candidate)},
            ) from None
        except (OSError, RuntimeError) as exc:
            raise make_e502(
                path=rel_nfc,
                reason_th=getattr(exc, "strerror", None) or str(exc),
                span=span,
                internal_ctx={"rule": "file_resolve_oserror", "candidate": str(candidate)},
            ) from None

        if not target.is_relative_to(base) or not target.is_relative_to(root):
            raise make_e501(
                path=rel_nfc,
                reason_th="เส้นทางปลายทางออกนอกขอบเขตโฟลเดอร์โครงการหลักหรือผ่าน Symlink Escape",
                span=span,
                internal_ctx={
                    "rule": "file_sandbox_escape",
                    "target": str(target),
                    "base": str(base),
                    "root": str(root),
                },
            )

        rel_posix = "." if target == root else target.relative_to(root).as_posix()
        return target, rel_posix

    def file_exists(self, raw_path: str, *, span: SourceSpan) -> bool:
        """Validate ``raw_path`` (raising ``E501`` if unsafe) and return ``target.is_file()``."""
        target, _ = self.resolve_safe_path(raw_path, must_exist=False, span=span)
        try:
            return target.is_file()
        except OSError:
            return False

    def read_text(
        self,
        raw_path: str,
        *,
        strip_bom: bool = True,
        span: SourceSpan,
    ) -> str:
        """Read UTF-8 text file safely (stripping UTF-8 BOM when ``strip_bom=True``)."""
        target, rel_posix = self.resolve_safe_path(raw_path, must_exist=True, span=span)
        root = self._resolve_root(path_label=rel_posix, span=span)
        if not target.is_file():
            raise make_e502(
                path=rel_posix,
                reason_th="เป้าหมายไม่ใช่ไฟล์ปกติ (อาจเป็นโฟลเดอร์)",
                span=span,
                internal_ctx={"rule": "file_read_not_a_file", "target": str(target)},
            )
        encoding = "utf-8-sig" if strip_bom else "utf-8"
        try:
            with open_verified_text_file(
                target,
                root_path=root,
                mode="r",
                encoding=encoding,
                errors="strict",
            ) as fh:
                return fh.read()
        except SandboxEscapeError:
            raise make_e501(
                path=rel_posix,
                reason_th="ตรวจพบเส้นทางปลายทางของ Handle ออกนอกขอบเขตโฟลเดอร์โครงการหลัก (TOCTOU / Symlink Escape)",
                span=span,
                internal_ctx={"rule": "file_handle_toctou_escape", "target": str(target)},
            ) from None
        except IsADirectoryError:
            raise make_e502(
                path=rel_posix,
                reason_th="เป้าหมายไม่ใช่ไฟล์ปกติ (อาจเป็นโฟลเดอร์)",
                span=span,
                internal_ctx={"rule": "file_read_not_a_file", "target": str(target)},
            ) from None
        except UnicodeDecodeError as exc:
            raise make_e503(
                path=rel_posix,
                reason_th=f"พบไบต์ที่ไม่ใช่รหัส UTF-8 ที่ตำแหน่ง {exc.start}",
                span=span,
                internal_ctx={
                    "rule": "file_invalid_utf8",
                    "target": str(target),
                    "start": exc.start,
                },
            ) from None
        except OSError as exc:
            raise make_e502(
                path=rel_posix,
                reason_th=exc.strerror or str(exc),
                span=span,
                internal_ctx={"rule": "file_read_oserror", "target": str(target)},
            ) from None

    def write_text(
        self,
        raw_path: str,
        content: str,
        *,
        overwrite: bool = False,
        create_dirs: bool = False,
        span: SourceSpan,
    ) -> str:
        """Write UTF-8 text without BOM (``newline="\\n"``); returns relative POSIX path."""
        target, rel_posix = self.resolve_safe_path(raw_path, must_exist=False, span=span)
        root = self._resolve_root(path_label=rel_posix, span=span)

        if target == root or target.is_dir():
            raise make_e502(
                path=rel_posix,
                reason_th="ไม่สามารถเขียนทับโฟลเดอร์เป็นไฟล์ได้",
                span=span,
                internal_ctx={"rule": "file_write_is_dir", "target": str(target)},
            )

        if create_dirs:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise make_e502(
                    path=rel_posix,
                    reason_th=f"ไม่สามารถสร้างโฟลเดอร์ปลายทางได้: {exc.strerror or exc}",
                    span=span,
                    internal_ctx={"rule": "file_mkdir_failed", "parent": str(target.parent)},
                ) from None

            # Re-verify resolved parent stays inside project_root
            try:
                resolved_parent = target.parent.resolve(strict=True)
            except OSError as exc:
                raise make_e502(
                    path=rel_posix,
                    reason_th=exc.strerror or str(exc),
                    span=span,
                    internal_ctx={"rule": "file_parent_resolve_failed"},
                ) from None
            if not resolved_parent.is_relative_to(root):
                raise make_e501(
                    path=rel_posix,
                    reason_th="โฟลเดอร์ปลายทางออกนอกขอบเขตโฟลเดอร์โครงการหลัก",
                    span=span,
                    internal_ctx={"rule": "file_parent_escape"},
                )

        mode = "w" if overwrite else "x"
        try:
            with open_verified_text_file(
                target,
                root_path=root,
                mode=mode,
                encoding="utf-8",
                errors="strict",
                newline="\n",
            ) as fh:
                fh.write(content)
        except SandboxEscapeError:
            raise make_e501(
                path=rel_posix,
                reason_th="ตรวจพบเส้นทางปลายทางของ Handle ออกนอกขอบเขตโฟลเดอร์โครงการหลัก (TOCTOU / Symlink Escape)",
                span=span,
                internal_ctx={"rule": "file_write_handle_toctou_escape", "target": str(target)},
            ) from None
        except IsADirectoryError:
            raise make_e502(
                path=rel_posix,
                reason_th="ไม่สามารถเขียนทับโฟลเดอร์เป็นไฟล์ได้",
                span=span,
                internal_ctx={"rule": "file_write_is_dir", "target": str(target)},
            ) from None
        except FileExistsError:
            raise make_e502(
                path=rel_posix,
                reason_th='ไฟล์ปลายทางมีอยู่แล้วและไม่ได้เปิดใช้ตัวเลือก "เขียนทับ": จริง',
                span=span,
                hint_override='ส่งตัวเลือก { "เขียนทับ": จริง } หากต้องการเขียนทับไฟล์เดิม',
                internal_ctx={"rule": "file_exists_no_overwrite", "target": str(target)},
            ) from None
        except FileNotFoundError:
            raise make_e502(
                path=rel_posix,
                reason_th='ไม่พบโฟลเดอร์ปลายทางและไม่ได้เปิดใช้ตัวเลือก "สร้างโฟลเดอร์": จริง',
                span=span,
                hint_override='ส่งตัวเลือก { "สร้างโฟลเดอร์": จริง } หรือสร้างโฟลเดอร์ก่อนเขียนไฟล์',
                internal_ctx={"rule": "file_parent_missing", "target": str(target)},
            ) from None
        except OSError as exc:
            raise make_e502(
                path=rel_posix,
                reason_th=exc.strerror or str(exc),
                span=span,
                internal_ctx={"rule": "file_write_oserror", "target": str(target)},
            ) from None

        return rel_posix

    def append_text(
        self,
        raw_path: str,
        content: str,
        *,
        create_if_missing: bool = True,
        span: SourceSpan,
    ) -> str:
        """Append UTF-8 text (``newline="\\n"``); returns relative POSIX path."""
        target, rel_posix = self.resolve_safe_path(
            raw_path,
            must_exist=not create_if_missing,
            span=span,
        )
        root = self._resolve_root(path_label=rel_posix, span=span)

        if target == root or target.is_dir():
            raise make_e502(
                path=rel_posix,
                reason_th="ไม่สามารถต่อท้ายข้อความลงในโฟลเดอร์ได้",
                span=span,
                internal_ctx={"rule": "file_append_is_dir", "target": str(target)},
            )
        if not create_if_missing and not target.is_file():
            raise make_e502(
                path=rel_posix,
                reason_th='ไม่พบไฟล์ปลายทาง (ตั้งค่า "สร้างใหม่ถ้าไม่มี": เท็จ)',
                span=span,
                internal_ctx={"rule": "file_append_missing", "target": str(target)},
            )

        append_mode = "a" if create_if_missing else "a_existing"
        try:
            with open_verified_text_file(
                target,
                root_path=root,
                mode=append_mode,
                encoding="utf-8",
                errors="strict",
                newline="\n",
            ) as fh:
                fh.write(content)
        except SandboxEscapeError:
            raise make_e501(
                path=rel_posix,
                reason_th="ตรวจพบเส้นทางปลายทางของ Handle ออกนอกขอบเขตโฟลเดอร์โครงการหลัก (TOCTOU / Symlink Escape)",
                span=span,
                internal_ctx={"rule": "file_append_handle_toctou_escape", "target": str(target)},
            ) from None
        except IsADirectoryError:
            raise make_e502(
                path=rel_posix,
                reason_th="ไม่สามารถต่อท้ายข้อความลงในโฟลเดอร์ได้",
                span=span,
                internal_ctx={"rule": "file_append_is_dir", "target": str(target)},
            ) from None
        except FileNotFoundError:
            raise make_e502(
                path=rel_posix,
                reason_th="ไม่พบโฟลเดอร์ปลายทางสำหรับต่อท้ายไฟล์",
                span=span,
                internal_ctx={"rule": "file_append_parent_missing", "target": str(target)},
            ) from None
        except OSError as exc:
            raise make_e502(
                path=rel_posix,
                reason_th=exc.strerror or str(exc),
                span=span,
                internal_ctx={"rule": "file_append_oserror", "target": str(target)},
            ) from None

        return rel_posix
