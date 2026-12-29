"""Thai Standard Library package (``มาตรฐาน/...``) for ThaiCode v0.4.

Provides ``build_stdlib_modules()`` to construct all 4 built-in Thai standard
library modules for ``ModuleRegistry.builtin_modules``:
- ``มาตรฐาน/ไฟล์`` (Safe UTF-8 Text File I/O on Windows)
- ``มาตรฐาน/JSON`` (RFC 8259 Strict JSON)
- ``มาตรฐาน/วันที่`` (Buddhist Era Dates & Thailand Timezone UTC+7)
- ``มาตรฐาน/เงินบาท`` (Exact Decimal Money & Thai Numerals)
"""

from __future__ import annotations

from pathlib import Path

from thaicode.capabilities import NetPermissionPolicy
from thaicode.environment import ThaiCodeModule
from thaicode.runtime_types import ResourceArena
from thaicode.stdlib.fs_adapter import LocalTextFileAdapter, TextFileAdapter
from thaicode.stdlib.mod_baht import MODULE_NAME_BAHT, create_baht_module
from thaicode.stdlib.mod_bytes import MODULE_NAME_BYTES, create_bytes_module
from thaicode.stdlib.mod_date import MODULE_NAME_DATE, create_date_module
from thaicode.stdlib.mod_db import MODULE_NAME_DB, create_db_module
from thaicode.stdlib.mod_file import MODULE_NAME_FILE, create_file_module
from thaicode.stdlib.mod_web import MODULE_NAME_WEB, create_web_module
from thaicode.stdlib.mod_json import MODULE_NAME_JSON, create_json_module
from thaicode.stdlib.mod_resource import (
    MODULE_NAME_RESOURCE,
    InvokeCallback,
    create_resource_module,
)
from thaicode.stdlib.options import (
    extract_options,
    opt_bool,
    opt_int,
    opt_str,
)


def build_stdlib_modules(
    project_root: Path | str,
    file_adapter: TextFileAdapter | None = None,
    *,
    arena: ResourceArena | None = None,
    invoke_fn: InvokeCallback | None = None,
    net_policy: NetPermissionPolicy | None = None,
) -> dict[str, ThaiCodeModule]:
    """Build built-in ThaiCode standard library modules bound to ``project_root``."""
    adapter: TextFileAdapter = (
        file_adapter
        if file_adapter is not None
        else LocalTextFileAdapter(Path(project_root))
    )
    return {
        MODULE_NAME_FILE: create_file_module(adapter),
        MODULE_NAME_JSON: create_json_module(adapter),
        MODULE_NAME_DATE: create_date_module(),
        MODULE_NAME_BAHT: create_baht_module(),
        MODULE_NAME_BYTES: create_bytes_module(),
        MODULE_NAME_RESOURCE: create_resource_module(arena=arena, invoke_fn=invoke_fn),
        MODULE_NAME_DB: create_db_module(adapter, arena=arena, invoke_fn=invoke_fn),
        MODULE_NAME_WEB: create_web_module(net_policy=net_policy, arena=arena, invoke_fn=invoke_fn),
    }


__all__ = [
    "MODULE_NAME_FILE",
    "MODULE_NAME_JSON",
    "MODULE_NAME_DATE",
    "MODULE_NAME_BAHT",
    "MODULE_NAME_BYTES",
    "MODULE_NAME_RESOURCE",
    "MODULE_NAME_DB",
    "MODULE_NAME_WEB",
    "TextFileAdapter",
    "LocalTextFileAdapter",
    "build_stdlib_modules",
    "create_file_module",
    "create_json_module",
    "create_date_module",
    "create_baht_module",
    "create_bytes_module",
    "create_resource_module",
    "create_db_module",
    "create_web_module",
    "extract_options",
    "opt_bool",
    "opt_int",
    "opt_str",
]
