"""Standalone PyInstaller entry point for thc.exe (ThaiCode v1.0.2)."""

from __future__ import annotations

from thaicode.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
