"""Host Capabilities & Network Permission Policy (``--allow-net``) for ThaiCode v1.1.0.

Zero-Dependency module providing:
- ``NetPermissionPolicy``: Default-Deny network policy parsed from ``--allow-net``
  (bare = public global IPs for clients + ``127.0.0.1`` bind for servers) or
  ``--allow-net=host[:port],...`` (explicit allowlist permitting loopback or
  custom bind hosts intentionally).
- ``HostCapabilities``: Read-only runtime capability probe supporting Python
  3.14 / 3.15 / 3.15t free-threading and Pyodide Emscripten without top-level
  imports of ``sqlite3`` (preserving lean PyInstaller inspection).
"""

from __future__ import annotations

import importlib
import ipaddress
import sys
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class NetAllowEntry:
    """Single parsed entry inside ``--allow-net=<host[:port],...>``."""

    host: str
    port: int | None = None
    is_wildcard: bool = False

    def matches(self, target_host: str, target_port: int | None) -> bool:
        if self.is_wildcard:
            return self.port is None or self.port == target_port
        norm_target = target_host.strip("[]").lower().rstrip(".")
        if norm_target != self.host:
            return False
        if self.port is not None and target_port is not None and self.port != target_port:
            return False
        return True


def _parse_allow_entry(raw: str) -> NetAllowEntry:
    token = raw.strip()
    if not token:
        raise ValueError("พบรายการ allowlist ว่างใน --allow-net")
    if any(ch in token for ch in ("\r", "\n", "\x00", " ", "\t", "/", "@")):
        raise ValueError(f'รูปแบบรายการ --allow-net ไม่ถูกต้อง: "{token}"')

    host_part = token
    port_val: int | None = None

    if token.startswith("["):
        end_bracket = token.find("]")
        if end_bracket <= 1:
            raise ValueError(f'รูปแบบ IPv6 ใน --allow-net ไม่ถูกต้อง: "{token}"')
        host_part = token[1:end_bracket]
        rest = token[end_bracket + 1 :]
        if rest:
            if not rest.startswith(":") or not rest[1:].isdigit():
                raise ValueError(f'พอร์ตใน --allow-net ไม่ถูกต้อง: "{token}"')
            port_val = int(rest[1:])
    elif token.count(":") == 1:
        h, p = token.split(":", 1)
        if not h or not p.isdigit():
            raise ValueError(f'รูปแบบ host:port ใน --allow-net ไม่ถูกต้อง: "{token}"')
        host_part = h
        port_val = int(p)
    elif token.count(":") > 1:
        # Bare IPv6 address without port
        host_part = token

    if port_val is not None and not (1 <= port_val <= 65535):
        raise ValueError(f"หมายเลขพอร์ตต้องอยู่ในช่วง 1-65535 (ได้รับ {port_val})")

    norm_host = host_part.lower().rstrip(".")
    if norm_host == "*":
        return NetAllowEntry(host="*", port=port_val, is_wildcard=True)

    # Validate IPv4/IPv6 syntax if it parses as an IP literal
    try:
        ip_obj = ipaddress.ip_address(norm_host)
        norm_host = str(ip_obj)
    except ValueError:
        if not norm_host:
            raise ValueError(f'ไม่พบชื่อโฮสต์ใน --allow-net: "{token}"') from None

    return NetAllowEntry(host=norm_host, port=port_val, is_wildcard=False)


@dataclass(frozen=True, slots=True)
class NetPermissionPolicy:
    """Immutable network permission policy enforced by ``มาตรฐาน/เว็บ``."""

    enabled: bool = False
    allow_all_public: bool = False
    allowlist: tuple[NetAllowEntry, ...] = ()

    @classmethod
    def deny_all(cls) -> NetPermissionPolicy:
        """Return Default-Deny policy (no ``--allow-net`` passed)."""
        return cls(enabled=False, allow_all_public=False, allowlist=())

    @classmethod
    def allow_public(cls) -> NetPermissionPolicy:
        """Return bare ``--allow-net`` policy (public global IPs + ``127.0.0.1`` bind)."""
        return cls(enabled=True, allow_all_public=True, allowlist=())

    @classmethod
    def from_allowlist_str(cls, raw: str) -> NetPermissionPolicy:
        """Parse comma-separated ``--allow-net=host[:port],...`` string."""
        if not raw or not raw.strip():
            raise ValueError("ค่า --allow-net= ต้องระบุอย่างน้อย 1 โฮสต์ (เช่น --allow-net=127.0.0.1:8080)")
        entries = tuple(_parse_allow_entry(part) for part in raw.split(","))
        return cls(enabled=True, allow_all_public=False, allowlist=entries)

    def is_client_host_explicitly_allowed(self, host: str, port: int) -> bool:
        """Return True if ``(host, port)`` is explicitly allowlisted (non-wildcard only)."""
        if not self.enabled or not self.allowlist:
            return False
        return any(not entry.is_wildcard and entry.matches(host, port) for entry in self.allowlist)

    def can_client_connect(self, host: str, port: int) -> bool:
        """Return True if outbound client request to ``(host, port)`` is permitted by policy."""
        if not self.enabled:
            return False
        if self.allow_all_public:
            return True
        return any(entry.matches(host, port) for entry in self.allowlist)

    def can_server_bind(self, bind_host: str, bind_port: int) -> bool:
        """Return True if HTTP server is permitted to bind ``(bind_host, bind_port)``."""
        if not self.enabled:
            return False
        norm = bind_host.strip("[]").lower()
        if self.allow_all_public:
            return norm in {"127.0.0.1", "localhost", "::1"}
        return any(entry.matches(norm, bind_port) for entry in self.allowlist)


@dataclass(frozen=True, slots=True)
class HostCapabilities:
    """Snapshot of host runtime capabilities (Tier C)."""

    platform: str
    is_emscripten: bool
    python_version: str
    gil_enabled: bool
    sqlite3_available: bool
    sqlite3_version: str | None
    http_supported: bool
    win_console_available: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "is_emscripten": self.is_emscripten,
            "python_version": self.python_version,
            "gil_enabled": self.gil_enabled,
            "sqlite3_available": self.sqlite3_available,
            "sqlite3_version": self.sqlite3_version,
            "http_supported": self.http_supported,
            "win_console_available": self.win_console_available,
        }


def detect_host_capabilities() -> HostCapabilities:
    """Detect current runtime capabilities safely with zero side effects."""
    is_emscripten = sys.platform == "emscripten"
    gil_fn = getattr(sys, "_is_gil_enabled", None)
    gil_enabled = bool(gil_fn()) if callable(gil_fn) else True

    sqlite_available = False
    sqlite_version: str | None = None
    try:
        sqlite3_mod = importlib.import_module("sqlite3")
        sqlite_available = True
        sqlite_version = getattr(sqlite3_mod, "sqlite_version", None)
    except Exception:  # noqa: BLE001
        pass

    return HostCapabilities(
        platform=sys.platform,
        is_emscripten=is_emscripten,
        python_version=sys.version.split()[0],
        gil_enabled=gil_enabled,
        sqlite3_available=sqlite_available,
        sqlite3_version=sqlite_version,
        http_supported=not is_emscripten,
        win_console_available=sys.platform == "win32",
    )
