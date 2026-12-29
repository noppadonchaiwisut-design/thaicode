"""Built-in standard library module ``มาตรฐาน/เว็บ`` (Safe HTTP/1.1 Client & Server) for ThaiCode v1.1.0.

Zero-Dependency implementation conforming to ``docs/specs/02-thaicode-language-spec-v1.1.md``:
- Default-Deny via ``--allow-net`` (``E581`` when omitted).
- On Emscripten/Pyodide returns ``E590`` (``EOPNOTSUPP``) Fail-Closed.
- Client uses pinned-IP connect, TLS SNI preservation, strict RFC 9112 framing,
  redirect Authorization/Cookie stripping on origin change, and ``zlib`` bomb guard.
- Server uses ``SO_EXCLUSIVEADDRUSE`` on Windows (never ``allow_reuse_address=True``),
  bounded queue (returns HTTP ``503`` when full), and ``ShutdownCoordinator`` (S0–S7).
"""

from __future__ import annotations

import http.server
import queue
import socket
import sys
import threading
import time
from typing import Any

from thaicode.capabilities import NetPermissionPolicy
from thaicode.diagnostics import make_e5xx
from thaicode.environment import BuiltinFunction, ThaiCodeModule, ThaiDict, type_name_th
from thaicode.runtime_types import ResourceArena, ThaiBytes
from thaicode.stdlib._http_security import (
    DEFAULT_HTTP_TIMEOUT,
    MAX_100_CONTINUE,
    MAX_BODY_BYTES,
    MAX_REDIRECTS,
    build_tls_context,
    parse_strict_headers,
    resolve_and_pin_ip,
    safe_decompress_gzip_or_deflate,
    validate_and_parse_url,
    validate_header_name_value,
    validate_method,
)
from thaicode.stdlib._win_shutdown import (
    FAST_CLOSE_BUDGET_MS,
    ShutdownCoordinator,
    ShutdownState,
)
from thaicode.stdlib.options import extract_options, opt_int, opt_str
from thaicode.tokens import SourceSpan

MODULE_NAME_WEB: str = "มาตรฐาน/เว็บ"

_OPTS_REQ: frozenset[str] = frozenset({"ส่วนหัว", "เนื้อหา", "หมดเวลา"})
_OPTS_SERVER: frozenset[str] = frozenset({"โฮสต์", "พอร์ต", "หยุดหลังจำนวนคำขอ", "ขนาดคิว", "จำนวนเวิร์กเกอร์"})

SO_EXCLUSIVEADDRUSE: int = -5  # Win32 constant (not exposed on POSIX)


def _fail_if_emscripten(span: SourceSpan) -> None:
    if sys.platform == "emscripten":
        raise make_e5xx(
            "E590",
            reason_th="ไม่รองรับเครือข่าย HTTP บนสภาพแวดล้อม Pyodide/เบราว์เซอร์",
            reason_key="http_unsupported_emscripten",
            span=span,
        )


def _read_exact_socket(sock: socket.socket, count: int, *, span: SourceSpan) -> bytes:
    buf = bytearray()
    while len(buf) < count:
        chunk = sock.recv(min(65_536, count - len(buf)))
        if not chunk:
            raise make_e5xx("E575", reason_th="การเชื่อมต่อถูกปิดก่อนได้รับข้อมูลครบ", reason_key="remote_disconnected", span=span)
        buf.extend(chunk)
    return bytes(buf)


def _read_until_header_end(sock: socket.socket, *, span: SourceSpan) -> tuple[bytes, bytes]:
    buf = bytearray()
    while True:
        idx = buf.find(b"\r\n\r\n")
        if idx != -1:
            return bytes(buf[:idx]), bytes(buf[idx + 4 :])
        if len(buf) > 65_536:
            raise make_e5xx("E577", reason_th="ส่วนหัว HTTP เกินขีดจำกัด 64 KiB", reason_key="headers_too_large", span=span)
        chunk = sock.recv(4096)
        if not chunk:
            raise make_e5xx("E575", reason_th="การเชื่อมต่อถูกปิดระหว่างรอส่วนหัว HTTP", reason_key="remote_disconnected", span=span)
        buf.extend(chunk)


def _read_chunked_body(sock: socket.socket, initial: bytes, *, span: SourceSpan) -> bytes:
    buf = bytearray(initial)
    out = bytearray()

    def _ensure_line() -> bytes:
        nonlocal buf
        while True:
            idx = buf.find(b"\r\n")
            if idx != -1:
                if idx > 8_192:
                    raise make_e5xx("E577", reason_th="บรรทัดขนาด chunk HTTP ยาวเกิน 8 KiB", reason_key="http_chunk_line_too_long", span=span)
                line = bytes(buf[:idx])
                del buf[: idx + 2]
                return line
            if len(buf) > 8_192:
                raise make_e5xx("E577", reason_th="บรรทัดขนาด chunk HTTP ยาวเกิน 8 KiB (ไม่พบ CRLF)", reason_key="http_chunk_line_too_long", span=span)
            chunk = sock.recv(4096)
            if not chunk:
                raise make_e5xx("E575", reason_th="การเชื่อมต่อขาดตอนระหว่างอ่าน chunked body", reason_key="remote_disconnected", span=span)
            buf.extend(chunk)

    def _ensure_bytes(n: int) -> bytes:
        nonlocal buf
        while len(buf) < n:
            chunk = sock.recv(min(65_536, n - len(buf)))
            if not chunk:
                raise make_e5xx("E575", reason_th="การเชื่อมต่อขาดตอนระหว่างอ่าน chunked data", reason_key="remote_disconnected", span=span)
            buf.extend(chunk)
        data = bytes(buf[:n])
        del buf[:n]
        return data

    while True:
        size_line = _ensure_line()
        semi = size_line.find(b";")
        if semi != -1:
            size_line = size_line[:semi]
        try:
            chunk_len = int(size_line.strip(), 16)
        except ValueError:
            raise make_e5xx("E576", reason_th="ขนาด chunk HTTP ไม่ถูกต้อง", reason_key="http_bad_chunk_size", span=span) from None
        if chunk_len < 0:
            raise make_e5xx("E576", reason_th="ขนาด chunk HTTP ติดลบ", reason_key="http_negative_chunk", span=span)
        if chunk_len == 0:
            break
        if len(out) + chunk_len > MAX_BODY_BYTES:
            raise make_e5xx("E577", reason_th="ขนาดเนื้อหา HTTP เกินขีดจำกัด 10 MiB", reason_key="http_body_too_large", span=span)
        out.extend(_ensure_bytes(chunk_len))
        crlf = _ensure_bytes(2)
        if crlf != b"\r\n":
            raise make_e5xx("E576", reason_th="chunk HTTP ไม่จบด้วย CRLF", reason_key="http_bad_chunk_end", span=span)
    return bytes(out)


def _perform_http_request(
    *,
    method: str,
    raw_url: str,
    headers_in: dict[str, str],
    body_bytes: bytes,
    timeout: float,
    policy: NetPermissionPolicy,
    span: SourceSpan,
) -> ThaiDict:
    _fail_if_emscripten(span)
    safe_method = validate_method(method, span=span)
    timeout_sec = max(0.1, min(60.0, float(timeout)))
    current_url = raw_url
    cur_headers = dict(headers_in)
    prev_origin: str | None = None

    for _hop in range(MAX_REDIRECTS + 1):
        parsed = validate_and_parse_url(current_url, span=span)
        if prev_origin is not None and parsed.origin != prev_origin:
            # Strip sensitive headers on cross-origin redirect
            for key in list(cur_headers.keys()):
                if key.lower() in ("authorization", "cookie"):
                    del cur_headers[key]

        pinned_ip = resolve_and_pin_ip(parsed, policy, span=span)
        sock: socket.socket | None = None
        try:
            family = socket.AF_INET6 if ":" in pinned_ip else socket.AF_INET
            raw_sock = socket.socket(family, socket.SOCK_STREAM)
            raw_sock.settimeout(timeout_sec)
            raw_sock.connect((pinned_ip, parsed.port))
            if parsed.scheme == "https":
                ctx = build_tls_context()
                try:
                    sock = ctx.wrap_socket(raw_sock, server_hostname=parsed.host)
                except OSError as exc:
                    raw_sock.close()
                    raise make_e5xx("E573", reason_th=f"TLS Handshake ล้มเหลว: {exc}", reason_key="tls_error", span=span) from None
            else:
                sock = raw_sock

            req_headers: dict[str, str] = {}
            for k, v in cur_headers.items():
                validate_header_name_value(k, v, span=span)
                req_headers[k] = v
            if not any(k.lower() == "host" for k in req_headers):
                default_port = 443 if parsed.scheme == "https" else 80
                req_headers["Host"] = parsed.host if parsed.port == default_port else f"{parsed.host}:{parsed.port}"
            req_headers["Connection"] = "close"
            if body_bytes:
                req_headers["Content-Length"] = str(len(body_bytes))

            lines = [f"{safe_method} {parsed.target} HTTP/1.1"]
            for k, v in req_headers.items():
                lines.append(f"{k}: {v}")
            try:
                head_bytes = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1", errors="strict")
            except UnicodeEncodeError:
                raise make_e5xx("E570", reason_th="URL หรือส่วนหัว HTTP มีอักขระนอกช่วง Latin-1", reason_key="http_header_non_latin1", span=span) from None
            sock.sendall(head_bytes + body_bytes)

            continue_count = 0
            while True:
                raw_hdr, leftover = _read_until_header_end(sock, span=span)
                status_line, resp_headers = parse_strict_headers(raw_hdr, span=span)
                parts = status_line.split(" ", 2)
                if len(parts) < 2 or not parts[0].startswith("HTTP/1.") or not parts[1].isdigit():
                    raise make_e5xx("E576", reason_th=f'บรรทัดสถานะ HTTP ไม่ถูกต้อง: "{status_line}"', reason_key="http_bad_status_line", span=span)
                status_code = int(parts[1])
                if status_code == 100:
                    continue_count += 1
                    if continue_count > MAX_100_CONTINUE:
                        raise make_e5xx("E576", reason_th="ได้รับ 100 Continue เกิน 4 ครั้ง", reason_key="http_too_many_100", span=span)
                    continue
                break

            if safe_method == "HEAD" or status_code in (204, 304):
                body_raw = b""
            elif resp_headers.get("transfer-encoding", "").lower() == "chunked":
                body_raw = _read_chunked_body(sock, leftover, span=span)
            elif "content-length" in resp_headers:
                expected_len = int(resp_headers["content-length"])
                if expected_len > MAX_BODY_BYTES:
                    raise make_e5xx("E577", reason_th="ขนาดเนื้อหาตอบกลับเกิน 10 MiB", reason_key="http_body_too_large", span=span)
                if len(leftover) >= expected_len:
                    body_raw = leftover[:expected_len]
                else:
                    body_raw = leftover + _read_exact_socket(sock, expected_len - len(leftover), span=span)
            else:
                buf = bytearray(leftover)
                while True:
                    chunk = sock.recv(65_536)
                    if not chunk:
                        break
                    if len(buf) + len(chunk) > MAX_BODY_BYTES:
                        raise make_e5xx("E577", reason_th="ขนาดเนื้อหาตอบกลับเกิน 10 MiB", reason_key="http_body_too_large", span=span)
                    buf.extend(chunk)
                body_raw = bytes(buf)

            content_enc = resp_headers.get("content-encoding", "")
            if content_enc:
                body_raw = safe_decompress_gzip_or_deflate(body_raw, content_enc, span=span)

            if status_code in (301, 302, 303, 307, 308) and "location" in resp_headers:
                prev_origin = parsed.origin
                loc = resp_headers["location"]
                if loc.startswith("/"):
                    current_url = f"{parsed.origin}{loc}"
                else:
                    current_url = loc
                if status_code == 303:
                    safe_method = "GET"
                    body_bytes = b""
                continue

            hdr_dict = ThaiDict()
            for hk, hv in resp_headers.items():
                hdr_dict.set_item(hk, hv, span=span)
            out_dict = ThaiDict()
            out_dict.set_item("สถานะ", status_code, span=span)
            out_dict.set_item("ส่วนหัว", hdr_dict, span=span)
            out_dict.set_item("เนื้อหาไบต์", ThaiBytes(body_raw), span=span)
            try:
                body_text = body_raw.decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                body_text = ""
            out_dict.set_item("เนื้อหาข้อความ", body_text, span=span)
            return out_dict
        except TimeoutError:
            raise make_e5xx("E574", reason_th=f"หมดเวลาเชื่อมต่อ HTTP ({timeout_sec:g}s)", reason_key="http_timeout", span=span) from None
        except OSError as exc:
            if getattr(exc, "code", None):
                raise
            raise make_e5xx("E575", reason_th=f"ข้อผิดพลาดการเชื่อมต่อ HTTP: {exc}", reason_key="http_connection_error", span=span) from None
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass

    raise make_e5xx("E576", reason_th=f"เปลี่ยนเส้นทาง (redirect) เกิน {MAX_REDIRECTS} ครั้ง", reason_key="http_too_many_redirects", span=span)


class _ExclusiveThreadingHTTPServer(http.server.ThreadingHTTPServer):
    """ThreadingHTTPServer enforcing ``SO_EXCLUSIVEADDRUSE`` on Windows."""

    allow_reuse_address = False
    daemon_threads = False

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def create_web_module(
    *,
    net_policy: NetPermissionPolicy | None = None,
    arena: ResourceArena | None = None,
    invoke_fn: Any = None,
) -> ThaiCodeModule:
    """Create the immutable ``มาตรฐาน/เว็บ`` module."""
    policy = net_policy if net_policy is not None else NetPermissionPolicy.deny_all()

    def _extract_headers(opts: dict[str, Any], *, span: SourceSpan) -> dict[str, str]:
        raw = opts.get("ส่วนหัว")
        if raw is None:
            return {}
        if not isinstance(raw, ThaiDict):
            raise make_e5xx("E570", reason_th='ตัวเลือก "ส่วนหัว" ต้องเป็นพจนานุกรม', reason_key="bad_headers_type", span=span)
        out: dict[str, str] = {}
        for k in raw.keys_list():
            v = raw.get_item(k, span=span)
            if not isinstance(k, str) or not isinstance(v, str):
                raise make_e5xx("E570", reason_th="คีย์และค่าในส่วนหัว HTTP ต้องเป็นข้อความ", reason_key="bad_header_kv_type", span=span)
            out[k] = v
        return out

    def _extract_body_bytes(raw_body: Any, *, span: SourceSpan) -> bytes:
        if raw_body is None:
            return b""
        if isinstance(raw_body, ThaiBytes):
            return raw_body.raw
        if isinstance(raw_body, str):
            return raw_body.encode("utf-8")
        raise make_e5xx("E570", reason_th='เนื้อหาคำขอต้องเป็น "ข้อความ" หรือ "ไบต์"', reason_key="bad_body_type", span=span)

    def _fn_request(args: list[Any], span: SourceSpan) -> ThaiDict:
        method = args[0]
        url = args[1]
        if not isinstance(method, str) or not isinstance(url, str):
            raise make_e5xx("E570", reason_th="เมธอดและ URL ต้องเป็นข้อความ", reason_key="bad_method_or_url", span=span)
        opts = extract_options(args, 2, fn_name="ส่งคำขอ", allowed_keys=_OPTS_REQ, span=span)
        timeout = opts.get("หมดเวลา", DEFAULT_HTTP_TIMEOUT)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            timeout = DEFAULT_HTTP_TIMEOUT
        headers = _extract_headers(opts, span=span)
        body = _extract_body_bytes(opts.get("เนื้อหา"), span=span)
        return _perform_http_request(
            method=method,
            raw_url=url,
            headers_in=headers,
            body_bytes=body,
            timeout=float(timeout),
            policy=policy,
            span=span,
        )

    def _fn_get(args: list[Any], span: SourceSpan) -> ThaiDict:
        url = args[0]
        if not isinstance(url, str):
            raise make_e5xx("E570", reason_th="URL ต้องเป็นข้อความ", reason_key="bad_url_type", span=span)
        opts = extract_options(args, 1, fn_name="ดึงข้อมูล", allowed_keys=_OPTS_REQ, span=span)
        timeout = opts.get("หมดเวลา", DEFAULT_HTTP_TIMEOUT)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            timeout = DEFAULT_HTTP_TIMEOUT
        headers = _extract_headers(opts, span=span)
        return _perform_http_request(
            method="GET",
            raw_url=url,
            headers_in=headers,
            body_bytes=b"",
            timeout=float(timeout),
            policy=policy,
            span=span,
        )

    def _fn_post(args: list[Any], span: SourceSpan) -> ThaiDict:
        url = args[0]
        if not isinstance(url, str):
            raise make_e5xx("E570", reason_th="URL ต้องเป็นข้อความ", reason_key="bad_url_type", span=span)
        body = _extract_body_bytes(args[1], span=span)
        opts = extract_options(args, 2, fn_name="ส่งข้อมูล", allowed_keys=_OPTS_REQ, span=span)
        timeout = opts.get("หมดเวลา", DEFAULT_HTTP_TIMEOUT)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            timeout = DEFAULT_HTTP_TIMEOUT
        headers = _extract_headers(opts, span=span)
        return _perform_http_request(
            method="POST",
            raw_url=url,
            headers_in=headers,
            body_bytes=body,
            timeout=float(timeout),
            policy=policy,
            span=span,
        )

    def _fn_start_server(args: list[Any], span: SourceSpan) -> ThaiDict:
        _fail_if_emscripten(span)
        handler_fn = args[0]
        opts = extract_options(args, 1, fn_name="เริ่มเซิร์ฟเวอร์", allowed_keys=_OPTS_SERVER, span=span)
        host = opt_str(opts, "โฮสต์", "127.0.0.1", fn_name="เริ่มเซิร์ฟเวอร์", span=span) or "127.0.0.1"
        port = opt_int(opts, "พอร์ต", 8080, fn_name="เริ่มเซิร์ฟเวอร์", span=span, min_value=0, max_value=65535)
        max_reqs = opt_int(opts, "หยุดหลังจำนวนคำขอ", None, fn_name="เริ่มเซิร์ฟเวอร์", span=span, allow_none=True, min_value=1)
        queue_cap = opt_int(opts, "ขนาดคิว", 32, fn_name="เริ่มเซิร์ฟเวอร์", span=span, min_value=1, max_value=1024)
        assert port is not None and queue_cap is not None

        if not policy.can_server_bind(host, port):
            if not policy.enabled:
                raise make_e5xx("E581", reason_th="ต้องระบุแฟล็ก --allow-net ก่อนเปิดเซิร์ฟเวอร์ HTTP", reason_key="net_permission_denied", span=span)
            raise make_e5xx("E581", reason_th=f'ไม่ได้รับอนุญาตให้เปิดพอร์ต "{host}:{port}"', reason_key="server_bind_denied", span=span)

        if invoke_fn is None:
            raise make_e5xx("E580", reason_th="รันไทม์ไม่รองรับ callback เซิร์ฟเวอร์", reason_key="missing_invoker", span=span)

        coord = ShutdownCoordinator(budget_ms=FAST_CLOSE_BUDGET_MS)
        req_count = 0
        req_lock = threading.Lock()
        handler_lock = threading.Lock()
        in_flight = queue.Queue(maxsize=queue_cap)

        class _ThaiHandler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format: str, *_args: Any) -> None:
                return

            def _handle_any(self) -> None:
                nonlocal req_count
                if self.command.upper() in ("TRACE", "CONNECT"):
                    self.send_response(405)
                    self.send_header("Connection", "close")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                try:
                    in_flight.put_nowait(1)
                except queue.Full:
                    self.send_response(503)
                    self.send_header("Connection", "close")
                    self.send_header("Content-Length", "19")
                    self.end_headers()
                    self.wfile.write(b"Service Unavailable")
                    return
                try:
                    cl_raw = self.headers.get("Content-Length")
                    te_raw = self.headers.get("Transfer-Encoding", "")
                    if te_raw:
                        code_err = 400 if cl_raw is not None else 501
                        self.send_response(code_err)
                        self.send_header("Connection", "close")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    if cl_raw is None:
                        body_len = 0
                    elif not cl_raw.strip().isdigit():
                        self.send_response(400)
                        self.send_header("Connection", "close")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    else:
                        body_len = int(cl_raw.strip())
                    if body_len > MAX_BODY_BYTES:
                        self.send_response(413)
                        self.send_header("Connection", "close")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    raw_body = self.rfile.read(body_len) if body_len > 0 else b""
                    req_dict = ThaiDict()
                    req_dict.set_item("เมธอด", self.command, span=span)
                    req_dict.set_item("เส้นทาง", self.path, span=span)
                    req_dict.set_item("เนื้อหาไบต์", ThaiBytes(raw_body), span=span)
                    req_dict.set_item("เนื้อหาข้อความ", raw_body.decode("utf-8", errors="replace"), span=span)
                    with handler_lock:
                        resp = invoke_fn(handler_fn, [req_dict], span)
                    status = 200
                    resp_body = b""
                    content_type = "text/plain; charset=utf-8"
                    if isinstance(resp, ThaiDict):
                        if resp.has_key("สถานะ", span=span):
                            sv = resp.get_item("สถานะ", span=span)
                            if type(sv) is int:
                                status = sv
                        if resp.has_key("เนื้อหา", span=span):
                            rv = resp.get_item("เนื้อหา", span=span)
                            resp_body = rv.raw if isinstance(rv, ThaiBytes) else str(rv).encode("utf-8")
                        if resp.has_key("ชนิดเนื้อหา", span=span):
                            ct = resp.get_item("ชนิดเนื้อหา", span=span)
                            if isinstance(ct, str):
                                content_type = ct
                    elif isinstance(resp, str):
                        resp_body = resp.encode("utf-8")
                    self.send_response(status)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Connection", "close")
                    self.send_header("Content-Length", str(len(resp_body)))
                    self.end_headers()
                    self.wfile.write(resp_body)
                finally:
                    try:
                        in_flight.get_nowait()
                    except queue.Empty:
                        pass
                    with req_lock:
                        req_count += 1
                        if max_reqs is not None and req_count >= max_reqs:
                            coord.trigger("max_requests")

            def do_GET(self) -> None:
                self._handle_any()

            def do_POST(self) -> None:
                self._handle_any()

            def do_PUT(self) -> None:
                self._handle_any()

            def do_DELETE(self) -> None:
                self._handle_any()

        try:
            httpd = _ExclusiveThreadingHTTPServer((host, port), _ThaiHandler)
        except OSError as exc:
            winerr = getattr(exc, "winerror", None)
            reason = f"ไม่สามารถเปิดพอร์ต {host}:{port} (winerror={winerr}): {exc}"
            raise make_e5xx(
                "E580",
                reason_th=reason,
                reason_key="server_bind_failed",
                span=span,
                upstream={"primary_code": f"WINERR_{winerr}" if winerr else type(exc).__name__},
            ) from None

        actual_port = int(httpd.server_address[1])
        coord.install_signal_handlers()
        serve_thread = threading.Thread(
            target=lambda: httpd.serve_forever(poll_interval=0.1),
            name="thc-http-serve",
            daemon=True,
        )
        serve_thread.start()
        try:
            while not coord.event.is_set():
                time.sleep(0.05)
            start_ns = time.monotonic_ns()
            coord.advance(ShutdownState.S2_STOP_ACCEPT)
            httpd.shutdown()
            coord.advance(ShutdownState.S3_DRAINING)
            serve_thread.join(timeout=max(0.5, coord.budget_ms / 1000.0))
            if coord.is_budget_exceeded(start_ns):
                coord.advance(ShutdownState.S_FORCE_ABORT)
            else:
                coord.advance(ShutdownState.S7_DONE)
        finally:
            httpd.server_close()
            coord.uninstall_signal_handlers()

        summary = ThaiDict()
        summary.set_item("พอร์ต", actual_port, span=span)
        summary.set_item("จำนวนคำขอ", req_count, span=span)
        summary.set_item("สถานะปิด", coord.state.value, span=span)
        return summary

    exports = {
        "ส่งคำขอ": BuiltinFunction("ส่งคำขอ", None, _fn_request, min_arity=2, max_arity=3),
        "ดึงข้อมูล": BuiltinFunction("ดึงข้อมูล", None, _fn_get, min_arity=1, max_arity=2),
        "ส่งข้อมูล": BuiltinFunction("ส่งข้อมูล", None, _fn_post, min_arity=2, max_arity=3),
        "เริ่มเซิร์ฟเวอร์": BuiltinFunction("เริ่มเซิร์ฟเวอร์", None, _fn_start_server, min_arity=1, max_arity=2),
    }
    return ThaiCodeModule(name=MODULE_NAME_WEB, exports=exports, path=MODULE_NAME_WEB)
