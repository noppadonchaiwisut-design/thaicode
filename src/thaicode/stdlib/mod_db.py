"""Built-in standard library module ``มาตรฐาน/ฐานข้อมูล`` (Safe SQLite, WAL/OneDrive & Thai Collation) for ThaiCode v1.1.0.

Zero-Dependency implementation conforming to ``docs/specs/02-thaicode-language-spec-v1.1.md``
and ``references/playbook-02-sqlite-wal-thai-and-pyodide-opfs.md``:
- Lazy ``importlib.import_module("sqlite3")`` (keeps PyInstaller inspection lean).
- ``autocommit=True`` + keyword-only options (no Python 3.16 deprecation warnings).
- Mandatory PRAGMAs: ``foreign_keys=ON``, ``temp_store=MEMORY``, ``auto_vacuum=NONE``,
  ``trusted_schema=OFF``; Local NTFS uses ``WAL+NORMAL`` (``busy_timeout=5000``),
  OneDrive/SMB/UNC auto-switches to ``TRUNCATE+FULL`` (``busy_timeout=10000``).
- Default-Deny ``set_authorizer()`` covering all 33 SQLite action codes.
- ``sqlite3_limit()`` enforcement (10 limits where supported by host Python).
- Strict parameterized queries (blocks multi-statement / ``executescript()`` -> ``E555``),
  duplicate column detection (``E558``), ``i64`` bounds / ``NaN`` / ``NUL`` / ``bool``
  guards (``E556``), and ``GuardedSQLiteHandle`` with 2-phase WAL checkpoint close.
"""

from __future__ import annotations

import importlib
import math
import os
import sys
import threading
from decimal import Decimal
from pathlib import Path
from typing import Any

from thaicode._win_fs import is_cloud_files_reparse_tag
from thaicode.diagnostics import make_e5xx
from thaicode.environment import BuiltinFunction, ThaiCodeModule, ThaiDict, type_name_th
from thaicode.runtime_types import (
    PRIORITY_DB,
    ResourceArena,
    ResourceState,
    ThaiBytes,
    ThaiResource,
)
from thaicode.stdlib._thai_collation import (
    COLLATION_VERSION,
    decimal_sort_key,
    thai_sort_key,
)
from thaicode.stdlib.fs_adapter import LocalTextFileAdapter
from thaicode.stdlib.options import extract_options, opt_bool, opt_int, opt_str
from thaicode.tokens import SourceSpan

MODULE_NAME_DB: str = "มาตรฐาน/ฐานข้อมูล"

I64_MIN: int = -(1 << 63)
I64_MAX: int = (1 << 63) - 1

_OPTS_OPEN: frozenset[str] = frozenset({"อ่านอย่างเดียว", "โหมดคลาวด์", "หมดเวลาล็อก_มิลลิวินาที"})
_OPTS_CLOSE: frozenset[str] = frozenset({"เข้มงวด"})
_OPTS_THAI_KEY: frozenset[str] = frozenset({"รุ่น"})

# Security ceilings (Playbook 02 §2)
SQLITE_LIMIT_SPECS: tuple[tuple[str, int], ...] = (
    ("SQLITE_LIMIT_ATTACHED", 0),
    ("SQLITE_LIMIT_LENGTH", 16_777_216),
    ("SQLITE_LIMIT_SQL_LENGTH", 1_048_576),
    ("SQLITE_LIMIT_VDBE_OP", 1_000_000),
    ("SQLITE_LIMIT_EXPR_DEPTH", 100),
    ("SQLITE_LIMIT_COMPOUND_SELECT", 32),
    ("SQLITE_LIMIT_VARIABLE_NUMBER", 999),
    ("SQLITE_LIMIT_LIKE_PATTERN_LENGTH", 512),
    ("SQLITE_LIMIT_TRIGGER_DEPTH", 16),
    ("SQLITE_LIMIT_WORKER_THREADS", 0),
)

_ALLOWED_PRAGMAS: frozenset[str] = frozenset(
    {"table_info", "integrity_check", "quick_check"}
)
_BLOCKED_FUNCTIONS: frozenset[str] = frozenset({"load_extension"})


def _load_sqlite3() -> Any:
    try:
        return importlib.import_module("sqlite3")
    except Exception as exc:  # noqa: BLE001
        raise make_e5xx(
            "E590",
            reason_th=f"ไม่สามารถโหลดโมดูล sqlite3 ในสภาพแวดล้อมนี้ได้: {exc}",
            reason_key="sqlite3_unavailable",
            span=SourceSpan(0, 0, 1, 1, 1, 1, 1),
        ) from None


def _is_onedrive_or_smb_path(db_path: Path) -> bool:
    raw = str(db_path)
    if raw.startswith("\\\\") or raw.startswith("//"):
        return True
    lower_raw = raw.lower()
    for env_key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        env_val = os.environ.get(env_key)
        if env_val and lower_raw.startswith(env_val.lower()):
            return True
    if sys.platform == "win32" and db_path.exists():
        try:
            st = os.lstat(db_path)
            tag = getattr(st, "st_reparse_tag", 0)
            if tag and is_cloud_files_reparse_tag(tag):
                return True
        except OSError:
            pass
    return False


def _has_multiple_sql_statements(sql: str) -> bool:
    """Detect semicolon-separated multiple SQL statements outside quotes/comments."""
    in_single = False
    in_double = False
    in_backtick = False
    in_bracket = False
    in_line_comment = False
    in_block_comment = False
    seen_semicolon = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue
        if in_single:
            if ch == "'" and nxt == "'":
                i += 2
                continue
            if ch == "'":
                in_single = False
            i += 1
            continue
        if in_double:
            if ch == '"' and nxt == '"':
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue
        if in_backtick:
            if ch == "`" and nxt == "`":
                i += 2
                continue
            if ch == "`":
                in_backtick = False
            i += 1
            continue
        if in_bracket:
            if ch == "]":
                in_bracket = False
            i += 1
            continue
        if ch == "-" and nxt == "-":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch == "'":
            in_single = True
            if seen_semicolon:
                return True
            i += 1
            continue
        if ch == '"':
            in_double = True
            if seen_semicolon:
                return True
            i += 1
            continue
        if ch == "`":
            in_backtick = True
            if seen_semicolon:
                return True
            i += 1
            continue
        if ch == "[":
            in_bracket = True
            if seen_semicolon:
                return True
            i += 1
            continue
        if ch == ";":
            if seen_semicolon:
                return True
            seen_semicolon = True
            i += 1
            continue
        if not ch.isspace() and seen_semicolon:
            return True
        i += 1
    return False


def _make_authorizer(sqlite3_mod: Any, *, read_only: bool) -> Any:
    """Build Default-Deny SQLite authorizer (case-insensitive, never returns SQLITE_IGNORE)."""
    ok = sqlite3_mod.SQLITE_OK
    deny = sqlite3_mod.SQLITE_DENY

    act_select = sqlite3_mod.SQLITE_SELECT
    act_read = sqlite3_mod.SQLITE_READ
    act_func = sqlite3_mod.SQLITE_FUNCTION
    act_pragma = sqlite3_mod.SQLITE_PRAGMA
    act_insert = sqlite3_mod.SQLITE_INSERT
    act_update = sqlite3_mod.SQLITE_UPDATE
    act_delete = sqlite3_mod.SQLITE_DELETE
    act_create_table = sqlite3_mod.SQLITE_CREATE_TABLE
    act_create_index = sqlite3_mod.SQLITE_CREATE_INDEX
    act_drop_table = sqlite3_mod.SQLITE_DROP_TABLE
    act_drop_index = sqlite3_mod.SQLITE_DROP_INDEX
    act_alter_table = getattr(sqlite3_mod, "SQLITE_ALTER_TABLE", 26)
    act_transaction = getattr(sqlite3_mod, "SQLITE_TRANSACTION", 22)
    act_savepoint = getattr(sqlite3_mod, "SQLITE_SAVEPOINT", 32)

    base_allowed = {act_select, act_read, act_func, act_pragma}
    rw_allowed = base_allowed | {
        act_insert,
        act_update,
        act_delete,
        act_create_table,
        act_create_index,
        act_drop_table,
        act_drop_index,
        act_alter_table,
        act_transaction,
        act_savepoint,
    }
    allowed_set = base_allowed if read_only else rw_allowed

    def _auth(
        action_code: int,
        arg1: str | None,
        arg2: str | None,
        db_name: str | None,
        _trigger: str | None,
    ) -> int:
        if action_code not in allowed_set:
            return deny
        if action_code == act_read:
            if db_name is not None and db_name.lower() != "main":
                return deny
            return ok
        if action_code == act_func:
            if arg2 is not None and arg2.lower() in _BLOCKED_FUNCTIONS:
                return deny
            return ok
        if action_code == act_pragma:
            pname = (arg1 or "").lower()
            if pname not in _ALLOWED_PRAGMAS:
                return deny
            return ok
        return ok

    return _auth


def _validate_param(val: Any, *, span: SourceSpan) -> Any:
    if isinstance(val, bool):
        raise make_e5xx(
            "E556",
            reason_th="ห้ามส่งค่าตรรกะ (จริง/เท็จ) เป็นพารามิเตอร์ตัวเลข SQLite โดยตรง",
            reason_key="sqlite_bool_param_forbidden",
            span=span,
        )
    if type(val) is int:
        if val < I64_MIN or val > I64_MAX:
            raise make_e5xx(
                "E556",
                reason_th=f"จำนวนเต็ม {val} อยู่นอกช่วง signed 64-bit INTEGER",
                reason_key="sqlite_int64_overflow",
                span=span,
            )
        return val
    if isinstance(val, float):
        if not math.isfinite(val):
            raise make_e5xx(
                "E556",
                reason_th="ห้ามส่งค่า NaN หรือ Infinity เข้า SQLite",
                reason_key="sqlite_non_finite_float",
                span=span,
            )
        return 0.0 if val == 0.0 else val
    if isinstance(val, Decimal):
        if not val.is_finite():
            raise make_e5xx(
                "E556",
                reason_th="ห้ามส่งค่า Decimal ที่ไม่จำกัดเข้า SQLite",
                reason_key="sqlite_non_finite_decimal",
                span=span,
            )
        return str(val)
    if isinstance(val, str):
        if "\x00" in val:
            raise make_e5xx(
                "E556",
                reason_th="ห้ามมีอักขระ NUL (\\x00) ในข้อความ SQLite",
                reason_key="sqlite_nul_byte",
                span=span,
            )
        return val
    if isinstance(val, ThaiBytes):
        return val.raw
    if val is None:
        return None
    raise make_e5xx(
        "E556",
        reason_th=f'ชนิดพารามิเตอร์ "{type_name_th(val)}" ไม่รองรับใน SQLite',
        reason_key="sqlite_unsupported_param_type",
        span=span,
    )


def _extract_params(raw_params: Any, *, span: SourceSpan) -> tuple[Any, ...] | dict[str, Any]:
    if raw_params is None:
        return ()
    if isinstance(raw_params, list):
        return tuple(_validate_param(v, span=span) for v in raw_params)
    if isinstance(raw_params, ThaiDict):
        out: dict[str, Any] = {}
        for k in raw_params.keys_list():
            if not isinstance(k, str) or "\x00" in k:
                raise make_e5xx(
                    "E556",
                    reason_th="ชื่อพารามิเตอร์ SQLite ต้องเป็นข้อความที่ไม่มี NUL",
                    reason_key="sqlite_bad_param_name",
                    span=span,
                )
            out[k] = _validate_param(raw_params.get_item(k, span=span), span=span)
        return out
    raise make_e5xx(
        "E556",
        reason_th=f'พารามิเตอร์ SQLite ต้องเป็น "รายการ" หรือ "พจนานุกรม" แต่ได้รับ "{type_name_th(raw_params)}"',
        reason_key="sqlite_bad_params_container",
        span=span,
    )


def _map_sqlite_error(exc: Exception, sqlite3_mod: Any, *, span: SourceSpan) -> Exception:
    code_name = getattr(exc, "sqlite_errorname", None) or type(exc).__name__
    upstream = {"primary_code": str(code_name)}
    msg = str(exc)
    if isinstance(exc, sqlite3_mod.IntegrityError):
        return make_e5xx("E553", reason_th=msg, reason_key="sqlite_integrity", span=span, upstream=upstream)
    if isinstance(exc, sqlite3_mod.OperationalError):
        low = msg.lower()
        if "locked" in low or "busy" in low:
            return make_e5xx("E551", reason_th=msg, reason_key="sqlite_busy", span=span, upstream=upstream)
        if "readonly" in low or "attempt to write" in low:
            return make_e5xx("E555", reason_th=msg, reason_key="sqlite_readonly", span=span, upstream=upstream)
        if "interrupted" in low:
            return make_e5xx("E560", reason_th=msg, reason_key="sqlite_interrupted", span=span, upstream=upstream)
        if "too big" in low or "limit" in low:
            return make_e5xx("E557", reason_th=msg, reason_key="sqlite_limit", span=span, upstream=upstream)
        if "not a database" in low or "malformed" in low or "corrupt" in low:
            return make_e5xx("E559", reason_th=msg, reason_key="sqlite_corrupt", span=span, upstream=upstream)
        return make_e5xx("E552", reason_th=msg, reason_key="sqlite_operational", span=span, upstream=upstream)
    if isinstance(exc, sqlite3_mod.DatabaseError):
        low = msg.lower()
        if "not authorized" in low or "authorization" in low or "prohibited" in low:
            return make_e5xx("E555", reason_th=msg, reason_key="sqlite_authorizer_denied", span=span, upstream=upstream)
        if "too big" in low or "string or blob too big" in low:
            return make_e5xx("E557", reason_th=msg, reason_key="sqlite_limit", span=span, upstream=upstream)
        if "malformed" in low or "corrupt" in low:
            return make_e5xx("E559", reason_th=msg, reason_key="sqlite_corrupt", span=span, upstream=upstream)
        return make_e5xx("E552", reason_th=msg, reason_key="sqlite_database_error", span=span, upstream=upstream)
    if isinstance(exc, sqlite3_mod.ProgrammingError):
        if "one statement at a time" in msg.lower():
            return make_e5xx("E555", reason_th=msg, reason_key="sqlite_multi_statement_forbidden", span=span, upstream=upstream)
        return make_e5xx("E552", reason_th=msg, reason_key="sqlite_programming_error", span=span, upstream=upstream)
    return make_e5xx("E550", reason_th=msg, reason_key="sqlite_error", span=span, upstream=upstream)


class GuardedSQLiteHandle(ThaiResource):
    """``ThaiResource`` wrapper enforcing safe locking, authorizer, and 2-phase WAL close."""

    __slots__ = (
        "conn",
        "sqlite3_mod",
        "read_only",
        "cloud_mode",
        "journal_mode",
        "is_memory",
        "_tx_depth",
        "_owner_thread",
        "_lifecycle_lock",
    )

    def __init__(
        self,
        *,
        conn: Any,
        sqlite3_mod: Any,
        read_only: bool,
        cloud_mode: bool,
        journal_mode: str,
        is_memory: bool,
    ) -> None:
        self.conn = conn
        self.sqlite3_mod = sqlite3_mod
        self.read_only = read_only
        self.cloud_mode = cloud_mode
        self.journal_mode = journal_mode
        self.is_memory = is_memory
        self._tx_depth = 0
        self._owner_thread = threading.get_ident()
        self._lifecycle_lock = threading.RLock()
        super().__init__(
            kind="sqlite-db",
            close_fn=self._safe_close_conn,
            priority=PRIORITY_DB,
        )

    def interrupt(self) -> None:
        """Safely interrupt running SQLite operation without racing ``conn.close()``."""
        with self._lifecycle_lock:
            if self.state is not ResourceState.CLOSED and self.conn is not None:
                try:
                    self.conn.interrupt()
                except Exception:  # noqa: BLE001
                    pass

    def _safe_close_conn(self) -> None:
        with self._lifecycle_lock:
            if self.conn is None:
                return
            if threading.get_ident() != self._owner_thread:
                raise make_e5xx(
                    "E533",
                    reason_th="ไม่สามารถปิดการเชื่อมต่อ SQLite ข้ามเธรดได้ (check_same_thread=True)",
                    reason_key="sqlite_cross_thread_close",
                    span=SourceSpan(0, 0, 1, 1, 1, 1, 1),
                )
            try:
                # Clear authorizer strictly during internal 2-phase WAL checkpoint before close
                self.conn.set_authorizer(None)
                if not self.is_memory and not self.read_only and self.journal_mode == "wal":
                    try:
                        self.conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
                        self.conn.execute("PRAGMA busy_timeout = 800")
                        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    except Exception:  # noqa: BLE001
                        pass
            finally:
                try:
                    self.conn.close()
                finally:
                    self.conn = None


def create_db_module(
    adapter: LocalTextFileAdapter,
    *,
    arena: ResourceArena | None = None,
    invoke_fn: Any = None,
) -> ThaiCodeModule:
    """Create the immutable ``มาตรฐาน/ฐานข้อมูล`` module."""
    active_arena = arena if arena is not None else ResourceArena()

    def _require_handle(val: Any, *, fn_name: str, span: SourceSpan) -> GuardedSQLiteHandle:
        if not isinstance(val, GuardedSQLiteHandle):
            raise make_e5xx(
                "E550",
                reason_th=f'ฟังก์ชัน "{fn_name}" ต้องการตัวจับฐานข้อมูล SQLite แต่ได้รับ "{type_name_th(val)}"',
                reason_key="expected_db_handle",
                span=span,
            )
        val.ensure_usable(span=span)
        return val

    def _validate_sql(sql: Any, *, span: SourceSpan) -> str:
        if not isinstance(sql, str) or not sql.strip():
            raise make_e5xx(
                "E552",
                reason_th="คำสั่ง SQL ต้องเป็นข้อความที่ไม่ว่าง",
                reason_key="empty_sql",
                span=span,
            )
        if "\x00" in sql:
            raise make_e5xx(
                "E556",
                reason_th="ห้ามมีอักขระ NUL (\\x00) ในคำสั่ง SQL",
                reason_key="sqlite_nul_in_sql",
                span=span,
            )
        if _has_multiple_sql_statements(sql):
            raise make_e5xx(
                "E555",
                reason_th="ไม่อนุญาตให้ส่งหลายคำสั่ง SQL คั่นด้วย ; ในครั้งเดียว (ป้องกัน SQL Injection)",
                reason_key="sqlite_multi_statement_forbidden",
                span=span,
            )
        return sql

    def _fn_open(args: list[Any], span: SourceSpan) -> GuardedSQLiteHandle:
        sqlite3_mod = _load_sqlite3()
        raw_path = args[0]
        if not isinstance(raw_path, str):
            raise make_e5xx(
                "E550",
                reason_th=f'เส้นทางฐานข้อมูลต้องเป็นข้อความ แต่ได้รับ "{type_name_th(raw_path)}"',
                reason_key="db_path_not_str",
                span=span,
            )
        if "\x00" in raw_path:
            raise make_e5xx("E556", reason_th="ห้ามมีอักขระ NUL ในเส้นทางฐานข้อมูล", reason_key="sqlite_nul_path", span=span)
        if "immutable=" in raw_path.lower() or "nolock=" in raw_path.lower():
            raise make_e5xx(
                "E555",
                reason_th="ไม่อนุญาตพารามิเตอร์ URI immutable หรือ nolock ในเส้นทางฐานข้อมูล",
                reason_key="sqlite_uri_flag_forbidden",
                span=span,
            )

        opts = extract_options(args, 1, fn_name="เปิด", allowed_keys=_OPTS_OPEN, span=span)
        read_only = opt_bool(opts, "อ่านอย่างเดียว", False, fn_name="เปิด", span=span)
        force_cloud = opt_bool(opts, "โหมดคลาวด์", False, fn_name="เปิด", span=span)
        busy_override = opt_int(
            opts, "หมดเวลาล็อก_มิลลิวินาที", None, fn_name="เปิด", span=span, allow_none=True, min_value=0, max_value=60_000
        )

        is_memory = raw_path == ":memory:"
        is_emscripten = sys.platform == "emscripten"
        use_cloud = force_cloud

        if is_memory:
            connect_target = ":memory:"
            use_uri = False
        else:
            resolved, _rel = adapter.resolve_safe_path(raw_path, must_exist=read_only, span=span)
            use_cloud = force_cloud or _is_onedrive_or_smb_path(resolved)
            if read_only:
                connect_target = resolved.as_uri() + "?mode=ro"
                use_uri = True
            else:
                resolved.parent.mkdir(parents=True, exist_ok=True)
                connect_target = str(resolved)
                use_uri = False

        try:
            conn = sqlite3_mod.connect(
                connect_target,
                uri=use_uri,
                autocommit=True,
                detect_types=0,
                check_same_thread=True,
                cached_statements=0,
            )
        except Exception as exc:  # noqa: BLE001
            raise _map_sqlite_error(exc, sqlite3_mod, span=span) from None

        journal_mode = "memory"
        try:
            busy_ms = busy_override if busy_override is not None else (10_000 if use_cloud else 5_000)
            conn.execute(f"PRAGMA busy_timeout = {busy_ms}")
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA temp_store = MEMORY")
            conn.execute("PRAGMA auto_vacuum = NONE")
            conn.execute("PRAGMA trusted_schema = OFF")

            if not is_memory and not read_only:
                if is_emscripten:
                    conn.execute("PRAGMA locking_mode = EXCLUSIVE")
                if use_cloud:
                    jm = conn.execute("PRAGMA journal_mode = TRUNCATE").fetchone()
                    conn.execute("PRAGMA synchronous = FULL")
                    journal_mode = str(jm[0]).lower() if jm else "truncate"
                else:
                    jm = conn.execute("PRAGMA journal_mode = WAL").fetchone()
                    conn.execute("PRAGMA synchronous = NORMAL")
                    conn.execute("PRAGMA wal_autocheckpoint = 1000")
                    journal_mode = str(jm[0]).lower() if jm else "wal"

            # Apply sqlite3_limit() ceilings if exposed on this CPython build
            setlimit_fn = getattr(conn, "setlimit", None)
            if callable(setlimit_fn):
                for const_name, cap in SQLITE_LIMIT_SPECS:
                    limit_id = getattr(sqlite3_mod, const_name, None)
                    if isinstance(limit_id, int):
                        try:
                            setlimit_fn(limit_id, cap)
                        except Exception:  # noqa: BLE001
                            pass

            conn.set_authorizer(_make_authorizer(sqlite3_mod, read_only=read_only))
        except Exception as exc:  # noqa: BLE001
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
            raise _map_sqlite_error(exc, sqlite3_mod, span=span) from None

        handle = GuardedSQLiteHandle(
            conn=conn,
            sqlite3_mod=sqlite3_mod,
            read_only=read_only,
            cloud_mode=use_cloud,
            journal_mode=journal_mode,
            is_memory=is_memory,
        )
        active_arena.register(handle)
        return handle

    def _fn_close(args: list[Any], span: SourceSpan) -> bool:
        val = args[0]
        if not isinstance(val, GuardedSQLiteHandle):
            raise make_e5xx("E550", reason_th="ต้องการตัวจับฐานข้อมูล SQLite", reason_key="expected_db_handle", span=span)
        if val._tx_depth > 0:
            raise make_e5xx(
                "E533",
                reason_th="ไม่สามารถปิดฐานข้อมูลขณะอยู่ภายในทรานแซกชันได้",
                reason_key="sqlite_close_in_transaction",
                span=span,
            )
        opts = extract_options(args, 1, fn_name="ปิด", allowed_keys=_OPTS_CLOSE, span=span)
        strict = opt_bool(opts, "เข้มงวด", False, fn_name="ปิด", span=span)
        closed = val.close(strict=strict, span=span)
        if closed:
            active_arena.unregister(val)
        return closed

    def _fn_execute(args: list[Any], span: SourceSpan) -> int:
        handle = _require_handle(args[0], fn_name="คำสั่ง", span=span)
        sql = _validate_sql(args[1], span=span)
        params = _extract_params(args[2] if len(args) > 2 else None, span=span)
        try:
            cur = handle.conn.execute(sql, params)
            try:
                return int(cur.rowcount) if cur.rowcount is not None else 0
            finally:
                cur.close()
        except Exception as exc:  # noqa: BLE001
            raise _map_sqlite_error(exc, handle.sqlite3_mod, span=span) from None

    def _rows_to_thai_dicts(cur: Any, *, span: SourceSpan) -> list[ThaiDict]:
        desc = cur.description
        if not desc:
            return []
        col_names: list[str] = []
        seen: set[str] = set()
        for col in desc:
            name = str(col[0])
            if name in seen:
                raise make_e5xx(
                    "E558",
                    reason_th=f'พบชื่อคอลัมน์ผลลัพธ์ซ้ำกัน "{name}" (โปรดใช้ AS ตั้งชื่อแฝง)',
                    reason_key="sqlite_duplicate_column",
                    span=span,
                )
            seen.add(name)
            col_names.append(name)

        result: list[ThaiDict] = []
        for row in cur.fetchall():
            d = ThaiDict()
            for col_name, cell in zip(col_names, row):
                if isinstance(cell, bytes):
                    cell = ThaiBytes(cell)
                d.set_item(col_name, cell, span=span)
            result.append(d)
        return result

    def _fn_query(args: list[Any], span: SourceSpan) -> list[ThaiDict]:
        handle = _require_handle(args[0], fn_name="สอบถาม", span=span)
        sql = _validate_sql(args[1], span=span)
        params = _extract_params(args[2] if len(args) > 2 else None, span=span)
        try:
            cur = handle.conn.execute(sql, params)
            try:
                return _rows_to_thai_dicts(cur, span=span)
            finally:
                cur.close()
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "code", None) == "E558":
                raise
            raise _map_sqlite_error(exc, handle.sqlite3_mod, span=span) from None

    def _fn_query_one(args: list[Any], span: SourceSpan) -> ThaiDict | None:
        rows = _fn_query(args, span)
        return rows[0] if rows else None

    def _fn_transaction(args: list[Any], span: SourceSpan) -> Any:
        handle = _require_handle(args[0], fn_name="ทำในทรานแซกชัน", span=span)
        body_fn = args[1]
        if invoke_fn is None:
            raise make_e5xx("E550", reason_th="รันไทม์ไม่รองรับ callback", reason_key="missing_invoker", span=span)
        nested = handle._tx_depth > 0
        sp_name = f"thc_sp_{handle._tx_depth}"
        try:
            if nested:
                handle.conn.execute(f"SAVEPOINT {sp_name}")
            else:
                handle.conn.execute("BEGIN IMMEDIATE")
            handle._tx_depth += 1
        except Exception as exc:  # noqa: BLE001
            raise _map_sqlite_error(exc, handle.sqlite3_mod, span=span) from None

        try:
            result = invoke_fn(body_fn, [handle], span)
        except BaseException:
            handle._tx_depth = max(0, handle._tx_depth - 1)
            try:
                if nested:
                    handle.conn.execute(f"ROLLBACK TO SAVEPOINT {sp_name}")
                    handle.conn.execute(f"RELEASE SAVEPOINT {sp_name}")
                else:
                    handle.conn.execute("ROLLBACK")
            except Exception as rb_exc:  # noqa: BLE001
                handle.mark_poisoned(f"ROLLBACK failed: {rb_exc}")
            raise
        else:
            handle._tx_depth = max(0, handle._tx_depth - 1)
            try:
                if nested:
                    handle.conn.execute(f"RELEASE SAVEPOINT {sp_name}")
                else:
                    handle.conn.execute("COMMIT")
            except Exception as cm_exc:  # noqa: BLE001
                handle.mark_poisoned(f"COMMIT failed: {cm_exc}")
                raise _map_sqlite_error(cm_exc, handle.sqlite3_mod, span=span) from None
            return result

    def _fn_integrity_check(args: list[Any], span: SourceSpan) -> str:
        handle = _require_handle(args[0], fn_name="ตรวจความสมบูรณ์", span=span)
        try:
            row = handle.conn.execute("PRAGMA integrity_check").fetchone()
            return str(row[0]) if row else "unknown"
        except Exception as exc:  # noqa: BLE001
            raise _map_sqlite_error(exc, handle.sqlite3_mod, span=span) from None

    def _fn_backup(args: list[Any], span: SourceSpan) -> str:
        handle = _require_handle(args[0], fn_name="สำรองฐานข้อมูล", span=span)
        dest_raw = args[1]
        if not isinstance(dest_raw, str):
            raise make_e5xx("E550", reason_th="เส้นทางปลายทางต้องเป็นข้อความ", reason_key="backup_path_not_str", span=span)
        dest_path, rel_posix = adapter.resolve_safe_path(dest_raw, must_exist=False, span=span)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        if dest_path.exists():
            raise make_e5xx("E550", reason_th=f'ไฟล์สำรอง "{rel_posix}" มีอยู่แล้ว', reason_key="backup_exists", span=span)
        try:
            # Online atomic backup via sqlite3.Connection.backup() — works with SQLITE_LIMIT_ATTACHED=0 & authorizer ON
            dest_conn = handle.sqlite3_mod.connect(
                str(dest_path),
                autocommit=True,
                detect_types=0,
                check_same_thread=True,
            )
            try:
                handle.conn.backup(dest_conn)
            finally:
                dest_conn.close()
            return rel_posix
        except Exception as exc:  # noqa: BLE001
            raise _map_sqlite_error(exc, handle.sqlite3_mod, span=span) from None

    def _fn_thai_key(args: list[Any], span: SourceSpan) -> ThaiBytes:
        text = args[0]
        if not isinstance(text, str):
            raise make_e5xx("E556", reason_th="ต้องส่งข้อความเข้า สร้างคีย์เรียงไทย", reason_key="thai_key_not_str", span=span)
        opts = extract_options(args, 1, fn_name="สร้างคีย์เรียงไทย", allowed_keys=_OPTS_THAI_KEY, span=span)
        ver = opt_int(opts, "รุ่น", COLLATION_VERSION, fn_name="สร้างคีย์เรียงไทย", span=span)
        assert ver is not None
        try:
            return ThaiBytes(thai_sort_key(text, version=ver))
        except ValueError as exc:
            raise make_e5xx("E561", reason_th=str(exc), reason_key="collation_version_mismatch", span=span) from None

    def _fn_dec_key(args: list[Any], span: SourceSpan) -> ThaiBytes:
        val = args[0]
        if not isinstance(val, (str, int)) or isinstance(val, bool):
            raise make_e5xx("E556", reason_th="ต้องส่งข้อความตัวเลขหรือจำนวนเต็มเข้า สร้างคีย์ตัวเลขแม่นยำ", reason_key="dec_key_bad_type", span=span)
        try:
            return ThaiBytes(decimal_sort_key(str(val)))
        except ValueError as exc:
            raise make_e5xx("E556", reason_th=str(exc), reason_key="dec_key_invalid", span=span) from None

    def _fn_journal_mode(args: list[Any], span: SourceSpan) -> str:
        return _require_handle(args[0], fn_name="โหมดบันทึก", span=span).journal_mode

    exports = {
        "เปิด": BuiltinFunction("เปิด", None, _fn_open, min_arity=1, max_arity=2),
        "ปิด": BuiltinFunction("ปิด", None, _fn_close, min_arity=1, max_arity=2),
        "คำสั่ง": BuiltinFunction("คำสั่ง", None, _fn_execute, min_arity=2, max_arity=3),
        "สอบถาม": BuiltinFunction("สอบถาม", None, _fn_query, min_arity=2, max_arity=3),
        "สอบถามแถวเดียว": BuiltinFunction("สอบถามแถวเดียว", None, _fn_query_one, min_arity=2, max_arity=3),
        "ทำในทรานแซกชัน": BuiltinFunction("ทำในทรานแซกชัน", 2, _fn_transaction),
        "สำรองฐานข้อมูล": BuiltinFunction("สำรองฐานข้อมูล", 2, _fn_backup),
        "ตรวจความสมบูรณ์": BuiltinFunction("ตรวจความสมบูรณ์", 1, _fn_integrity_check),
        "สร้างคีย์เรียงไทย": BuiltinFunction("สร้างคีย์เรียงไทย", None, _fn_thai_key, min_arity=1, max_arity=2),
        "สร้างคีย์ตัวเลขแม่นยำ": BuiltinFunction("สร้างคีย์ตัวเลขแม่นยำ", 1, _fn_dec_key),
        "โหมดบันทึก": BuiltinFunction("โหมดบันทึก", 1, _fn_journal_mode),
    }
    return ThaiCodeModule(name=MODULE_NAME_DB, exports=exports, path=MODULE_NAME_DB)
