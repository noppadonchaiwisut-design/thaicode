"""Zero-Dependency Handle-Based TOCTOU Guard for Windows NTFS & OneDrive (v1.0.1).

Prevents TOCTOU symlink/junction substitution attacks between path validation
and file I/O in ``LocalTextFileAdapter`` (``มาตรฐาน/ไฟล์``) and
``FileSourceLoader`` (``นำเข้า``):

1. Opens the target file with ``CreateFileW`` + ``FILE_FLAG_OPEN_REPARSE_POINT``
   and inspects ``GetFileInformationByHandleEx(FileAttributeTagInfo)``.
2. Recognizes official Microsoft Cloud Files reparse tags
   (``IO_REPARSE_TAG_CLOUD`` ``0x9000001A``–``0x9000F01A`` used by OneDrive
   Files On-Demand) and re-opens transparently without
   ``FILE_FLAG_OPEN_REPARSE_POINT`` so OneDrive hydrates files normally.
3. For reparse links (``IO_REPARSE_TAG_SYMLINK`` / ``IO_REPARSE_TAG_MOUNT_POINT``)
   and all normal/nested paths, calls ``GetFinalPathNameByHandleW`` directly on
   the ALREADY-OPENED OS file handle and verifies strict containment inside the
   resolved final path of ``project_root`` (and optional ``base_path``) BEFORE
   reading, truncating (``SetEndOfFile``), or writing a single byte.
4. Hands off that exact verified OS handle into a Python file object via
   ``msvcrt.open_osfhandle`` + ``os.fdopen`` — leaving zero TOCTOU window
   between check and use.

Safely degrades to standard POSIX file opening on Linux/macOS/Pyodide without
importing Windows-only APIs at module import time.
"""

from __future__ import annotations

import ctypes
import io
import os
import sys
from pathlib import Path, PureWindowsPath
from typing import IO, Any

# Win32 Access & Share Constants
GENERIC_READ: int = 0x80000000
GENERIC_WRITE: int = 0x40000000
FILE_READ_ATTRIBUTES: int = 0x00000080
DELETE_ACCESS: int = 0x00010000

FILE_SHARE_READ: int = 0x00000001
FILE_SHARE_WRITE: int = 0x00000002
FILE_SHARE_DELETE: int = 0x00000004

CREATE_NEW: int = 1
OPEN_EXISTING: int = 3
OPEN_ALWAYS: int = 4

FILE_ATTRIBUTE_DIRECTORY: int = 0x00000010
FILE_ATTRIBUTE_NORMAL: int = 0x00000080
FILE_ATTRIBUTE_REPARSE_POINT: int = 0x00000400

FILE_FLAG_OPEN_REPARSE_POINT: int = 0x00200000
FILE_FLAG_BACKUP_SEMANTICS: int = 0x02000000

FILE_NAME_NORMALIZED: int = 0x00000000
VOLUME_NAME_DOS: int = 0x00000000

FILE_BEGIN: int = 0
FILE_END: int = 2

FileDispositionInfo: int = 4
FileAttributeTagInfo: int = 9

# Win32 Error Codes
ERROR_FILE_NOT_FOUND: int = 2
ERROR_PATH_NOT_FOUND: int = 3
ERROR_ACCESS_DENIED: int = 5
ERROR_FILE_EXISTS: int = 80
ERROR_ALREADY_EXISTS: int = 183

# NTFS Reparse Tags
IO_REPARSE_TAG_MOUNT_POINT: int = 0xA0000003
IO_REPARSE_TAG_SYMLINK: int = 0xA000000C
IO_REPARSE_TAG_CLOUD: int = 0x9000001A
IO_REPARSE_TAG_CLOUD_MASK: int = 0xFFFF0FFF

_INVALID_HANDLE_VALUE: int = ctypes.c_void_p(-1).value or -1


class SandboxEscapeError(OSError):
    """Raised when handle-level final-path verification detects a sandbox escape."""

    def __init__(self, message: str, *, final_path: str = "", root_path: str = "") -> None:
        super().__init__(message)
        self.final_path: str = final_path
        self.root_path: str = root_path


class FILE_ATTRIBUTE_TAG_INFO(ctypes.Structure):
    _fields_ = [
        ("FileAttributes", ctypes.c_uint32),
        ("ReparseTag", ctypes.c_uint32),
    ]


class FILE_DISPOSITION_INFO(ctypes.Structure):
    _fields_ = [
        ("DeleteFile", ctypes.c_ubyte),
    ]


def is_cloud_files_reparse_tag(reparse_tag: int) -> bool:
    """Return True if ``reparse_tag`` is an official Microsoft Cloud Files (OneDrive) tag.

    Covers ``IO_REPARSE_TAG_CLOUD`` (``0x9000001A``) through
    ``IO_REPARSE_TAG_CLOUD_F`` (``0x9000F01A``).
    """
    return (int(reparse_tag) & IO_REPARSE_TAG_CLOUD_MASK) == IO_REPARSE_TAG_CLOUD


def strip_win32_device_prefix(raw_path: str) -> str:
    """Normalize ``\\\\?\\`` and ``\\\\?\\UNC\\`` prefixes returned by ``GetFinalPathNameByHandleW``."""
    if raw_path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + raw_path[8:]
    if raw_path.startswith("\\\\?\\"):
        return raw_path[4:]
    return raw_path


def is_win32_path_within_root(final_path: str, root_final: str) -> bool:
    """Return True if normalized Windows ``final_path`` is strictly inside ``root_final``.

    Uses 1-to-1 ``.lower()`` (matching NTFS upcase table semantics) rather than
    Unicode ``.casefold()`` (which maps ``ß -> ss`` and ``ﬁ -> fi`` across
    distinct NTFS directories).
    """
    norm_target = strip_win32_device_prefix(final_path).lower()
    norm_root = strip_win32_device_prefix(root_final).lower()
    try:
        return PureWindowsPath(norm_target).is_relative_to(PureWindowsPath(norm_root))
    except ValueError:
        return False


def _get_configured_kernel32() -> Any:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.CreateFileW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    kernel32.CreateFileW.restype = ctypes.c_void_p
    kernel32.GetFileInformationByHandleEx.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    kernel32.GetFileInformationByHandleEx.restype = ctypes.c_int
    kernel32.GetFinalPathNameByHandleW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    kernel32.GetFinalPathNameByHandleW.restype = ctypes.c_uint32
    kernel32.SetFilePointerEx.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int64,
        ctypes.POINTER(ctypes.c_int64),
        ctypes.c_uint32,
    ]
    kernel32.SetFilePointerEx.restype = ctypes.c_int
    kernel32.SetEndOfFile.argtypes = [ctypes.c_void_p]
    kernel32.SetEndOfFile.restype = ctypes.c_int
    kernel32.SetFileInformationByHandle.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    kernel32.SetFileInformationByHandle.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    return kernel32


def _is_valid_handle(handle: Any) -> bool:
    return bool(handle) and int(handle) != _INVALID_HANDLE_VALUE


def _raise_win_oserror(winerr: int, path_str: str) -> None:
    if winerr in (ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND):
        raise FileNotFoundError(winerr, ctypes.FormatError(winerr), path_str)
    if winerr in (ERROR_FILE_EXISTS, ERROR_ALREADY_EXISTS):
        raise FileExistsError(winerr, ctypes.FormatError(winerr), path_str)
    if winerr == ERROR_ACCESS_DENIED:
        raise PermissionError(winerr, ctypes.FormatError(winerr), path_str)
    raise ctypes.WinError(winerr)


def _query_attribute_tag(kernel32: Any, h_file: Any) -> FILE_ATTRIBUTE_TAG_INFO:
    info = FILE_ATTRIBUTE_TAG_INFO()
    ok = kernel32.GetFileInformationByHandleEx(
        h_file,
        FileAttributeTagInfo,
        ctypes.byref(info),
        ctypes.sizeof(info),
    )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    return info


def get_final_path_by_handle(kernel32: Any, h_file: Any) -> str:
    """Resolve the canonical normalized DOS path of an open Win32 file/directory handle."""
    buf_len = 512
    for _ in range(3):
        buf = ctypes.create_unicode_buffer(buf_len)
        written = int(
            kernel32.GetFinalPathNameByHandleW(
                h_file,
                buf,
                buf_len,
                FILE_NAME_NORMALIZED | VOLUME_NAME_DOS,
            )
        )
        if written == 0:
            raise ctypes.WinError(ctypes.get_last_error())
        if written < buf_len:
            return strip_win32_device_prefix(buf.value)
        buf_len = written + 1
    raise OSError("GetFinalPathNameByHandleW buffer size exceeded")


def _resolve_dir_final_path_win32(kernel32: Any, dir_path: Path) -> str:
    path_str = str(dir_path)
    h_dir = kernel32.CreateFileW(
        path_str,
        0,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        None,
        OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS,
        None,
    )
    if not _is_valid_handle(h_dir):
        _raise_win_oserror(ctypes.get_last_error(), path_str)
    try:
        return get_final_path_by_handle(kernel32, h_dir)
    finally:
        kernel32.CloseHandle(h_dir)


def _mark_handle_delete_on_close(kernel32: Any, h_file: Any) -> None:
    disp = FILE_DISPOSITION_INFO(DeleteFile=1)
    kernel32.SetFileInformationByHandle(
        h_file,
        FileDispositionInfo,
        ctypes.byref(disp),
        ctypes.sizeof(disp),
    )


def _open_verified_win32(
    target_path: Path,
    *,
    root_path: Path,
    base_path: Path | None,
    mode: str,
    encoding: str,
    errors: str,
    newline: str | None,
) -> IO[str]:
    import msvcrt

    if mode not in ("r", "w", "x", "a", "a_existing"):
        raise ValueError(f"Unsupported mode: {mode!r}")

    kernel32 = _get_configured_kernel32()
    root_final = _resolve_dir_final_path_win32(kernel32, root_path)
    base_final = (
        _resolve_dir_final_path_win32(kernel32, base_path)
        if base_path is not None
        else root_final
    )

    path_str = str(target_path)
    if mode == "r":
        access = GENERIC_READ
        share = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
        disposition = OPEN_EXISTING
        os_flags = os.O_RDONLY
        py_mode = "r"
    elif mode == "x":
        access = GENERIC_WRITE | FILE_READ_ATTRIBUTES | DELETE_ACCESS
        share = FILE_SHARE_READ
        disposition = CREATE_NEW
        os_flags = os.O_WRONLY
        py_mode = "w"
    elif mode == "w":
        # NEVER use CREATE_ALWAYS before verifying the opened handle!
        # OPEN_ALWAYS keeps existing content untouched if verification fails.
        access = GENERIC_WRITE | FILE_READ_ATTRIBUTES | DELETE_ACCESS
        share = FILE_SHARE_READ
        disposition = OPEN_ALWAYS
        os_flags = os.O_WRONLY
        py_mode = "w"
    elif mode == "a":
        access = GENERIC_WRITE | FILE_READ_ATTRIBUTES | DELETE_ACCESS
        share = FILE_SHARE_READ
        disposition = OPEN_ALWAYS
        os_flags = os.O_WRONLY | os.O_APPEND
        py_mode = "a"
    else:  # "a_existing"
        access = GENERIC_WRITE | FILE_READ_ATTRIBUTES
        share = FILE_SHARE_READ
        disposition = OPEN_EXISTING
        os_flags = os.O_WRONLY | os.O_APPEND
        py_mode = "a"

    # Step 1: Open with FILE_FLAG_OPEN_REPARSE_POINT to inspect reparse tags safely
    h_file = kernel32.CreateFileW(
        path_str,
        access,
        share,
        None,
        disposition,
        FILE_FLAG_OPEN_REPARSE_POINT | FILE_ATTRIBUTE_NORMAL,
        None,
    )
    last_err = ctypes.get_last_error()
    if not _is_valid_handle(h_file):
        # Windows returns ERROR_ACCESS_DENIED when trying to open a directory with GENERIC_WRITE
        if last_err == ERROR_ACCESS_DENIED and target_path.is_dir():
            raise IsADirectoryError(last_err, "Target is a directory", path_str)
        _raise_win_oserror(last_err, path_str)

    created_new_file = (mode == "x") or (
        mode in ("w", "a") and last_err != ERROR_ALREADY_EXISTS
    )
    transferred = False
    try:
        tag_info = _query_attribute_tag(kernel32, h_file)
        if tag_info.FileAttributes & FILE_ATTRIBUTE_DIRECTORY:
            raise IsADirectoryError(0, "Target is a directory", path_str)

        # Step 2: Handle reparse points strictly (OneDrive Cloud Files vs Symlink/Junction TOCTOU)
        if tag_info.FileAttributes & FILE_ATTRIBUTE_REPARSE_POINT:
            reparse_tag = int(tag_info.ReparseTag)
            if not is_cloud_files_reparse_tag(reparse_tag):
                # Fail-Closed on leaf symlink/junction/unknown reparse point WITHOUT following it
                # (prevents SMB/NTLMv2 outbound leak or device open via TOCTOU leaf swap;
                # legitimate internal links are already resolved by resolve_safe_path/resolve_path).
                raise SandboxEscapeError(
                    f"Leaf reparse point rejected (tag=0x{reparse_tag:08X})",
                    final_path=path_str,
                    root_path=root_final,
                )

            # OneDrive Cloud Files placeholder: verify handle containment BEFORE triggering hydration
            pre_hydrate_path = get_final_path_by_handle(kernel32, h_file)
            if not (
                is_win32_path_within_root(pre_hydrate_path, root_final)
                and is_win32_path_within_root(pre_hydrate_path, base_final)
            ):
                raise SandboxEscapeError(
                    "OneDrive Cloud Files reparse target escaped project_root before hydration",
                    final_path=pre_hydrate_path,
                    root_path=root_final,
                )

            kernel32.CloseHandle(h_file)
            h_file = None

            # Re-open WITHOUT FILE_FLAG_OPEN_REPARSE_POINT so OneDrive hydrates transparently
            reopen_disp = (
                OPEN_EXISTING
                if (mode in ("r", "w", "a", "a_existing") and not created_new_file)
                else disposition
            )
            h_file = kernel32.CreateFileW(
                path_str,
                access,
                share,
                None,
                reopen_disp,
                FILE_ATTRIBUTE_NORMAL,
                None,
            )
            reopen_err = ctypes.get_last_error()
            if not _is_valid_handle(h_file):
                _raise_win_oserror(reopen_err, path_str)

            tag_info = _query_attribute_tag(kernel32, h_file)
            if tag_info.FileAttributes & FILE_ATTRIBUTE_DIRECTORY:
                raise IsADirectoryError(0, "Target resolves to a directory", path_str)

        # Step 3: Verify canonical final path on the ACTUAL opened handle BEFORE any I/O or truncate
        final_path = get_final_path_by_handle(kernel32, h_file)
        if not (
            is_win32_path_within_root(final_path, root_final)
            and is_win32_path_within_root(final_path, base_final)
        ):
            if created_new_file:
                _mark_handle_delete_on_close(kernel32, h_file)
            raise SandboxEscapeError(
                "Handle final path escaped project_root (TOCTOU or reparse escape blocked)",
                final_path=final_path,
                root_path=root_final,
            )

        # Step 4: Only AFTER handle verification succeeds, truncate (for 'w') or seek end (for 'a')
        if mode == "w":
            if not kernel32.SetFilePointerEx(h_file, 0, None, FILE_BEGIN):
                raise ctypes.WinError(ctypes.get_last_error())
            if not kernel32.SetEndOfFile(h_file):
                raise ctypes.WinError(ctypes.get_last_error())
        elif mode in ("a", "a_existing"):
            if not kernel32.SetFilePointerEx(h_file, 0, None, FILE_END):
                raise ctypes.WinError(ctypes.get_last_error())

        # Step 5: Zero-TOCTOU handoff of the verified Win32 HANDLE without double-close risk
        fd = msvcrt.open_osfhandle(int(h_file), os_flags)
        transferred = True
        try:
            raw_io = io.FileIO(fd, py_mode, closefd=True)
        except BaseException:
            os.close(fd)
            raise

        buf_io: Any = None
        try:
            if py_mode == "r":
                buf_io = io.BufferedReader(raw_io)
            else:
                buf_io = io.BufferedWriter(raw_io)
            return io.TextIOWrapper(
                buf_io,
                encoding=encoding,
                errors=errors,
                newline=newline,
            )
        except BaseException:
            if buf_io is not None:
                buf_io.close()
            else:
                raw_io.close()
            raise
    finally:
        if not transferred and _is_valid_handle(h_file):
            kernel32.CloseHandle(h_file)


def open_verified_text_file(
    target_path: Path,
    *,
    root_path: Path,
    base_path: Path | None = None,
    mode: str = "r",
    encoding: str = "utf-8",
    errors: str = "strict",
    newline: str | None = None,
) -> IO[str]:
    """Open ``target_path`` with handle-based TOCTOU containment verification on Windows.

    Supported ``mode`` values:
    - ``"r"``: read existing UTF-8 text file
    - ``"w"``: write/overwrite UTF-8 text file (truncates ONLY after handle verification)
    - ``"x"``: atomically create new UTF-8 text file
    - ``"a"``: append to UTF-8 text file (creating if missing)
    - ``"a_existing"``: append only to an already-existing UTF-8 text file
    """
    if sys.platform == "win32":
        return _open_verified_win32(
            target_path,
            root_path=root_path,
            base_path=base_path,
            mode=mode,
            encoding=encoding,
            errors=errors,
            newline=newline,
        )

    # POSIX / Emscripten (Pyodide) path: verify canonical containment and open cleanly
    resolved_root = root_path.resolve(strict=True)
    resolved_base = base_path.resolve(strict=True) if base_path is not None else resolved_root
    resolved_target = target_path.resolve(strict=(mode in ("r", "a_existing")))
    if not (
        resolved_target.is_relative_to(resolved_root)
        and resolved_target.is_relative_to(resolved_base)
    ):
        raise SandboxEscapeError(
            "Target path escaped project_root",
            final_path=str(resolved_target),
            root_path=str(resolved_root),
        )
    py_mode = "a" if mode == "a_existing" else mode
    if mode == "a_existing":
        if resolved_target.is_dir():
            raise IsADirectoryError(str(target_path))
        if not resolved_target.is_file():
            raise FileNotFoundError(str(target_path))
    return resolved_target.open(
        py_mode,
        encoding=encoding,
        errors=errors,
        newline=newline,
    )


def read_verified_bytes(
    target_path: Path,
    *,
    root_path: Path,
) -> bytes:
    """Open ``target_path`` once with TOCTOU containment verification and return raw bytes.

    On Windows, verifies the open Win32 handle via ``_open_verified_win32``
    (``FILE_FLAG_OPEN_REPARSE_POINT`` + ``GetFinalPathNameByHandleW``) and reads
    directly from the underlying binary buffer so zero byte mutation occurs.
    On POSIX, opens with ``O_NOFOLLOW`` when available after containment verification.
    """
    if sys.platform == "win32":
        with _open_verified_win32(
            target_path,
            root_path=root_path,
            base_path=None,
            mode="r",
            encoding="latin-1",
            errors="strict",
            newline="",
        ) as fh:
            # Read raw bytes from the underlying BufferedReader wrapped by TextIOWrapper
            raw_buf = getattr(fh, "buffer", None)
            if raw_buf is not None:
                return raw_buf.read()
            return fh.read().encode("latin-1")

    resolved_root = root_path.resolve(strict=True)
    resolved_target = target_path.resolve(strict=True)
    if not resolved_target.is_relative_to(resolved_root):
        raise SandboxEscapeError(
            "Target path escaped project_root",
            final_path=str(resolved_target),
            root_path=str(resolved_root),
        )
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(resolved_target), flags)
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
