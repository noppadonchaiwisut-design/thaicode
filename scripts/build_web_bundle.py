#!/usr/bin/env python3
"""Deterministic Pure-Python bundle builder for ThaiCode v0.6.0 Static Web Playground.

Packages ONLY ``src/thaicode/**/*.py`` into ``web/dist/thaicode.zip`` so the
Pyodide 314.0.8 ES Module Web Worker can fetch and extract it in a single HTTP
request into Emscripten Virtual FS (``/home/pyodide``).

Excludes ``__pycache__``, ``*.pyc``, ``*.pyo``, ``tests/``, and any non-Python
artifacts. Verifies archive integrity via ``ZipFile.testzip()``.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import zipfile
from pathlib import Path
from typing import Any

REPO_ROOT: Path = Path(__file__).resolve().parent.parent
DEFAULT_SRC_PACKAGE: Path = REPO_ROOT / "src" / "thaicode"
DEFAULT_OUTPUT_ZIP: Path = REPO_ROOT / "web" / "dist" / "thaicode.zip"
DETERMINISTIC_TIMESTAMP: tuple[int, int, int, int, int, int] = (2026, 1, 1, 0, 0, 0)
EXCLUDED_DIR_NAMES: frozenset[str] = frozenset({"__pycache__", "tests", ".pytest_cache"})


def collect_package_py_files(src_pkg_dir: Path) -> list[tuple[str, Path]]:
    """Collect sorted ``(arcname, path)`` pairs for Pure-Python files in ``src/thaicode``."""
    resolved_src = src_pkg_dir.resolve(strict=True)
    if not resolved_src.is_dir():
        raise FileNotFoundError(f"Source package directory not found: {resolved_src}")

    entries: list[tuple[str, Path]] = []
    for item in resolved_src.rglob("*.py"):
        if not item.is_file():
            continue
        rel_parts = item.relative_to(resolved_src).parts
        if any(part in EXCLUDED_DIR_NAMES or part.startswith(".") for part in rel_parts[:-1]):
            continue
        if item.suffix.lower() != ".py":
            continue
        arcname = f"thaicode/{'/'.join(rel_parts)}"
        entries.append((arcname, item))

    entries.sort(key=lambda pair: pair[0])
    if not entries:
        raise RuntimeError(f"No .py files found in {resolved_src}")
    return entries


def build_web_bundle(
    *,
    src_pkg_dir: Path = DEFAULT_SRC_PACKAGE,
    output_zip: Path = DEFAULT_OUTPUT_ZIP,
) -> dict[str, Any]:
    """Create a deterministic ``thaicode.zip`` archive and verify it via ``testzip()``."""
    entries = collect_package_py_files(src_pkg_dir)
    output_zip = Path(output_zip)
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = output_zip.with_suffix(".zip.tmp")

    try:
        with zipfile.ZipFile(
            tmp_zip,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as zf:
            for arcname, file_path in entries:
                info = zipfile.ZipInfo(
                    filename=arcname,
                    date_time=DETERMINISTIC_TIMESTAMP,
                )
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3  # Unix (deterministic across OSes)
                info.external_attr = 0o644 << 16
                zf.writestr(info, file_path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)

        with zipfile.ZipFile(tmp_zip, mode="r") as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                raise RuntimeError(f"Corrupt ZIP member detected: {bad_member}")
            archived_names = zf.namelist()

        tmp_zip.replace(output_zip)
    finally:
        if tmp_zip.exists():
            tmp_zip.unlink(missing_ok=True)

    raw_bytes = output_zip.read_bytes()
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    return {
        "output_zip": str(output_zip),
        "file_count": len(archived_names),
        "files": archived_names,
        "size_bytes": len(raw_bytes),
        "sha256": sha256_hex,
        "testzip_bad": None,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build deterministic web/dist/thaicode.zip for ThaiCode Web Playground."
    )
    parser.add_argument(
        "--src",
        type=Path,
        default=DEFAULT_SRC_PACKAGE,
        help="Path to src/thaicode package directory (default: src/thaicode)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_ZIP,
        help="Output ZIP path (default: web/dist/thaicode.zip)",
    )
    args = parser.parse_args(argv)

    summary = build_web_bundle(src_pkg_dir=args.src, output_zip=args.output)
    print(f"Built bundle : {summary['output_zip']}")
    print(f"Files packed : {summary['file_count']}")
    print(f"Size (bytes) : {summary['size_bytes']}")
    print(f"SHA-256      : {summary['sha256']}")
    print(f"testzip()    : OK (bad={summary['testzip_bad']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
