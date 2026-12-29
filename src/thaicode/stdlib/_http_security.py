"""Strict SSRF, Pinned-IP DNS, TLS SNI & RFC 9112 HTTP/1.1 Security Layer (v1.1.0).

Zero-Dependency implementation conforming to ``docs/specs/02-thaicode-language-spec-v1.1.md``
and ``references/playbook-01-bytes-resource-http-windows-io.md``:
- Pre-scans URLs for ``\\r \\n \\0 @ %25`` before ``urlsplit``.
- Blocks non-standard IP encodings (octal ``0177.0.0.1``, hex ``0x7f...``, short-int).
- Rejects non-global, loopback, private, link-local, multicast (``224.0.0.1``, ``ff02::1``),
  CGNAT (``100.64.0.0/10``), IMDS (``169.254.169.254``), NAT64 (``64:ff9b::/96``),
  6to4 (``2002::/16``), and IPv4-mapped IPv6 unless explicitly allowlisted via ``--allow-net``.
- Fail-Closed DNS: if ANY returned A/AAAA record is forbidden, rejects the entire set.
- Pinned-IP connect + TLS ``server_hostname`` SNI preserved.
- Strict RFC 9112 framing & streaming ``zlib`` bomb protection (``<= 10 MiB`` decompressed).
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import ssl
import zlib
from dataclasses import dataclass
from urllib.parse import urlsplit

from thaicode.capabilities import NetPermissionPolicy
from thaicode.diagnostics import make_e5xx
from thaicode.tokens import SourceSpan

MAX_REQUEST_LINE_BYTES: int = 8_192
MAX_HEADERS: int = 100
MAX_HEADER_BYTES: int = 65_536
MAX_BODY_BYTES: int = 10 * 1024 * 1024        # 10 MiB
MAX_COMPRESSED_BODY_BYTES: int = 1024 * 1024  # 1 MiB
MAX_DECOMPRESSED_BYTES: int = 10 * 1024 * 1024
MAX_REDIRECTS: int = 5
MAX_100_CONTINUE: int = 4
DEFAULT_HTTP_TIMEOUT: float = 10.0

_FORBIDDEN_METHODS: frozenset[str] = frozenset({"TRACE", "CONNECT"})
_NON_STD_IPV4_PART_RE = re.compile(r"^(?:0[0-7]+|0x[0-9a-fA-F]+)$")

# Special networks where Python ipaddress.is_global can return True on some versions
_EXTRA_BLOCKED_NETS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = (
    ipaddress.ip_network("100.64.0.0/10"),     # CGNAT
    ipaddress.ip_network("169.254.0.0/16"),    # Link-local / IMDS
    ipaddress.ip_network("224.0.0.0/4"),       # IPv4 multicast
    ipaddress.ip_network("240.0.0.0/4"),       # Reserved
    ipaddress.ip_network("0.0.0.0/8"),         # "This network"
    ipaddress.ip_network("192.0.0.0/24"),      # IETF Protocol Assignments
    ipaddress.ip_network("198.18.0.0/15"),     # Benchmarking
    ipaddress.ip_network("64:ff9b::/96"),      # NAT64
    ipaddress.ip_network("64:ff9b:1::/48"),    # NAT64 local-use
    ipaddress.ip_network("2002::/16"),         # 6to4
    ipaddress.ip_network("2001:db8::/32"),     # Documentation
    ipaddress.ip_network("ff00::/8"),          # IPv6 multicast
    ipaddress.ip_network("fe80::/10"),         # IPv6 link-local
    ipaddress.ip_network("fc00::/7"),          # IPv6 ULA
)


@dataclass(frozen=True, slots=True)
class ParsedUrl:
    scheme: str
    host: str
    port: int
    target: str
    origin: str


def is_ip_public_safe(ip_str: str) -> bool:
    """Return True strictly for globally routable unicast IPs safe from SSRF."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return is_ip_public_safe(str(ip.ipv4_mapped))
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    ):
        return False
    for net in _EXTRA_BLOCKED_NETS:
        if ip in net:
            return False
    return True


def _is_obfuscated_ip_host(host: str) -> bool:
    low = host.lower().strip("[]")
    if not low:
        return True
    # Pure integer IPv4 (e.g. 2130706433)
    if low.isdigit():
        return True
    if low.startswith("0x"):
        return True
    parts = low.split(".")
    if len(parts) <= 4 and all(p.isdigit() or _NON_STD_IPV4_PART_RE.match(p) for p in parts if p):
        if any(_NON_STD_IPV4_PART_RE.match(p) for p in parts):
            return True
        if len(parts) < 4:
            return True
    return False


def validate_and_parse_url(raw_url: str, *, span: SourceSpan) -> ParsedUrl:
    """Pre-scan URL for control/injection hazards before ``urlsplit``."""
    if not isinstance(raw_url, str) or not raw_url:
        raise make_e5xx("E570", reason_th="URL ต้องเป็นข้อความที่ไม่ว่าง", reason_key="url_empty", span=span)
    if any(ch in raw_url for ch in ("\r", "\n", "\t", "\x00")):
        raise make_e5xx("E570", reason_th="URL มีอักขระควบคุม CR/LF/TAB/NUL ต้องห้าม", reason_key="url_control_char", span=span)
    if "@" in raw_url:
        raise make_e5xx("E570", reason_th="ไม่อนุญาตให้มี userinfo (@) ใน URL", reason_key="url_userinfo_forbidden", span=span)
    if "%25" in raw_url.lower():
        raise make_e5xx("E570", reason_th="ไม่อนุญาต %25 (zone-id/double-encode) ใน URL", reason_key="url_zone_id_forbidden", span=span)

    parts = urlsplit(raw_url)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise make_e5xx("E570", reason_th=f'รองรับเฉพาะโปรโตคอล http และ https (พบ "{scheme}")', reason_key="url_bad_scheme", span=span)
    host = parts.hostname
    if not host:
        raise make_e5xx("E570", reason_th="ไม่พบชื่อโฮสต์ใน URL", reason_key="url_missing_host", span=span)
    if _is_obfuscated_ip_host(host):
        raise make_e5xx("E572", reason_th=f'บล็อกรูปแบบ IP ที่ไม่เป็นมาตรฐาน: "{host}"', reason_key="ssrf_obfuscated_ip", span=span)
    try:
        port = parts.port if parts.port is not None else (443 if scheme == "https" else 80)
    except ValueError:
        raise make_e5xx("E570", reason_th="หมายเลขพอร์ตใน URL ไม่ถูกต้อง", reason_key="url_bad_port", span=span) from None
    if not (1 <= port <= 65535):
        raise make_e5xx("E570", reason_th="หมายเลขพอร์ตอยู่นอกช่วง 1–65535", reason_key="url_port_range", span=span)

    path = parts.path or "/"
    target = f"{path}?{parts.query}" if parts.query else path
    origin = f"{scheme}://{host}:{port}"
    return ParsedUrl(scheme=scheme, host=host, port=port, target=target, origin=origin)


def resolve_and_pin_ip(
    url: ParsedUrl,
    policy: NetPermissionPolicy,
    *,
    span: SourceSpan,
) -> str:
    """Resolve DNS once and return a pinned IP address (Fail-Closed on mixed A/AAAA)."""
    if not policy.can_client_connect(url.host, url.port):
        if not policy.enabled:
            raise make_e5xx(
                "E581",
                reason_th="ต้องระบุแฟล็ก --allow-net ก่อนเรียกใช้เครือข่าย",
                reason_key="net_permission_denied",
                span=span,
            )
        raise make_e5xx(
            "E581",
            reason_th=f'โฮสต์ "{url.host}:{url.port}" ไม่อยู่ในรายการ --allow-net',
            reason_key="net_host_not_allowlisted",
            span=span,
        )

    explicitly_allowed = policy.is_client_host_explicitly_allowed(url.host, url.port)
    try:
        infos = socket.getaddrinfo(url.host, url.port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise make_e5xx(
            "E571",
            reason_th=f'ไม่สามารถแปลงชื่อโฮสต์ "{url.host}": {exc}',
            reason_key="dns_resolution_failed",
            span=span,
        ) from None
    if not infos:
        raise make_e5xx("E571", reason_th=f'ไม่พบที่อยู่ IP สำหรับ "{url.host}"', reason_key="dns_empty", span=span)

    ips: list[str] = []
    for info in infos:
        ip_str = str(info[4][0])
        if ip_str not in ips:
            ips.append(ip_str)

    if not explicitly_allowed:
        # Fail-Closed: if ANY resolved IP is non-global/SSRF, reject the entire set
        for ip_str in ips:
            if not is_ip_public_safe(ip_str):
                raise make_e5xx(
                    "E572",
                    reason_th=f'บล็อกการเชื่อมต่อสู่ IP ต้องห้าม "{ip_str}" (โฮสต์ "{url.host}")',
                    reason_key="ssrf_blocked_ip",
                    span=span,
                )
    return ips[0]


def build_tls_context() -> ssl.SSLContext:
    """Create strict TLS context honoring ``SSL_CERT_FILE`` and OS trust store."""
    cert_file = os.environ.get("SSL_CERT_FILE")
    if cert_file and os.path.isfile(cert_file):
        ctx = ssl.create_default_context(cafile=cert_file)
    else:
        ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def validate_header_name_value(name: str, value: str, *, span: SourceSpan) -> None:
    if not name or any(c in name for c in ("\r", "\n", "\x00", ":", " ", "\t")):
        raise make_e5xx("E570", reason_th=f'ชื่อส่วนหัว HTTP ไม่ถูกต้อง: "{name}"', reason_key="bad_header_name", span=span)
    if any(c in value for c in ("\r", "\n", "\x00")):
        raise make_e5xx("E570", reason_th=f'ค่าส่วนหัว HTTP "{name}" มีอักขระควบคุมต้องห้าม', reason_key="bad_header_value", span=span)


def validate_method(method: str, *, span: SourceSpan) -> str:
    m = method.strip().upper()
    if not m or m in _FORBIDDEN_METHODS or not m.isascii() or not m.isalpha():
        raise make_e5xx("E576", reason_th=f'เมธอด HTTP "{method}" ไม่ได้รับอนุญาต', reason_key="forbidden_http_method", span=span)
    return m


def safe_decompress_gzip_or_deflate(
    raw: bytes,
    encoding: str,
    *,
    span: SourceSpan,
    max_output: int = MAX_DECOMPRESSED_BYTES,
) -> bytes:
    """Streaming decompression guarding against zip/zlib bombs."""
    if len(raw) > MAX_COMPRESSED_BODY_BYTES:
        raise make_e5xx(
            "E577",
            reason_th=f"ขนาดข้อมูลบีบอัด {len(raw)} ไบต์ เกินเพดาน {MAX_COMPRESSED_BODY_BYTES} ไบต์",
            reason_key="compressed_body_too_large",
            span=span,
        )
    enc = encoding.strip().lower()
    if enc == "gzip":
        decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)
    elif enc == "deflate":
        decomp = zlib.decompressobj(zlib.MAX_WBITS)
    else:
        return raw

    out = bytearray()
    pos = 0
    chunk_size = 16_384
    while pos < len(raw):
        piece = raw[pos : pos + chunk_size]
        pos += chunk_size
        remaining_budget = max_output - len(out) + 1
        try:
            produced = decomp.decompress(piece, remaining_budget)
        except zlib.error as exc:
            raise make_e5xx("E576", reason_th=f"ข้อมูลบีบอัด {enc} เสียหาย: {exc}", reason_key="corrupt_compressed_body", span=span) from None
        out.extend(produced)
        if len(out) > max_output or decomp.unconsumed_tail:
            raise make_e5xx(
                "E577",
                reason_th=f"ข้อมูลหลังคลายบีบอัดเกินเพดานความปลอดภัย {max_output} ไบต์ (ป้องกัน Decompression Bomb)",
                reason_key="decompression_bomb_blocked",
                span=span,
            )
    try:
        tail = decomp.flush()
    except zlib.error as exc:
        raise make_e5xx("E576", reason_th=f"ข้อมูลบีบอัด {enc} เสียหายตอนจบ: {exc}", reason_key="corrupt_compressed_body", span=span) from None
    if len(out) + len(tail) > max_output:
        raise make_e5xx(
            "E577",
            reason_th=f"ข้อมูลหลังคลายบีบอัดเกินเพดานความปลอดภัย {max_output} ไบต์",
            reason_key="decompression_bomb_blocked",
            span=span,
        )
    out.extend(tail)
    return bytes(out)


def parse_strict_headers(raw_header_bytes: bytes, *, span: SourceSpan) -> tuple[str, dict[str, str]]:
    """Parse HTTP/1.1 status line + headers strictly per RFC 9112."""
    if len(raw_header_bytes) > MAX_HEADER_BYTES:
        raise make_e5xx("E577", reason_th="ขนาดส่วนหัว HTTP เกินขีดจำกัด 64 KiB", reason_key="headers_too_large", span=span)
    # Reject bare LF (must be CRLF)
    stripped_crlf = raw_header_bytes.replace(b"\r\n", b"")
    if b"\n" in stripped_crlf or b"\r" in stripped_crlf:
        raise make_e5xx("E576", reason_th="พบ bare LF/CR ในข้อความ HTTP/1.1 (ละเมิด RFC 9112)", reason_key="http_bare_lf", span=span)

    lines = raw_header_bytes.split(b"\r\n")
    if not lines or not lines[0]:
        raise make_e5xx("E576", reason_th="ไม่พบบรรทัดสถานะ HTTP", reason_key="http_missing_status_line", span=span)
    if len(lines[0]) > MAX_REQUEST_LINE_BYTES:
        raise make_e5xx("E577", reason_th="บรรทัดสถานะ HTTP ยาวเกิน 8 KiB", reason_key="http_line_too_long", span=span)

    status_line = lines[0].decode("latin-1")
    header_lines = lines[1:]
    if len(header_lines) > MAX_HEADERS:
        raise make_e5xx("E577", reason_th=f"จำนวนส่วนหัว HTTP เกิน {MAX_HEADERS} รายการ", reason_key="http_too_many_headers", span=span)

    headers: dict[str, str] = {}
    has_te = False
    has_cl = False
    for raw_ln in header_lines:
        if not raw_ln:
            continue
        if raw_ln[:1] in (b" ", b"\t"):
            raise make_e5xx("E576", reason_th="ไม่อนุญาต obs-fold ในส่วนหัว HTTP/1.1", reason_key="http_obs_fold", span=span)
        if b":" not in raw_ln:
            raise make_e5xx("E576", reason_th="รูปแบบส่วนหัว HTTP ไม่มีเครื่องหมาย :", reason_key="http_bad_header_line", span=span)
        k_b, v_b = raw_ln.split(b":", 1)
        if k_b != k_b.strip():
            raise make_e5xx("E576", reason_th="พบช่องว่างหน้าหรือหลังชื่อส่วนหัว HTTP", reason_key="http_header_whitespace", span=span)
        key = k_b.decode("latin-1").lower()
        val = v_b.strip().decode("latin-1")
        if key == "transfer-encoding":
            has_te = True
        elif key == "content-length":
            if not val.isdigit() or (has_cl and headers.get("content-length") != val):
                raise make_e5xx("E576", reason_th="ค่า Content-Length ไม่ถูกต้องหรือขัดแย้งกัน", reason_key="http_bad_content_length", span=span)
            has_cl = True
        headers[key] = val

    if has_te and has_cl:
        raise make_e5xx(
            "E576",
            reason_th="พบทั้ง Transfer-Encoding และ Content-Length พร้อมกัน (ป้องกัน Request/Response Smuggling)",
            reason_key="http_te_and_cl_conflict",
            span=span,
        )
    return status_line, headers
