# -*- mode: python ; coding: utf-8 -*-
"""Portable PyInstaller spec for ThaiCode v1.2.0 (--onedir --console --noupx).

Supports running from either the repository root (CI) or an isolated
Non-Sync Build Zone by resolving paths relative to ``SPECPATH`` or via
the optional ``THAICODE_SRC_DIR`` environment variable.
"""

import os
from pathlib import Path

_spec_dir = Path(SPECPATH).resolve()
_src_dir = Path(os.environ.get("THAICODE_SRC_DIR", str(_spec_dir.parent.parent / "src"))).resolve()
_entry_script = _spec_dir / "entry_thc.py"
_version_file = _spec_dir / "version_info.txt"

a = Analysis(
    [str(_entry_script)],
    pathex=[str(_src_dir)],
    binaries=[],
    datas=[],
    hiddenimports=["sqlite3"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tzdata"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [("X utf8=1", None, "OPTION")],
    exclude_binaries=True,
    name="thc",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=str(_version_file),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="thc",
)
