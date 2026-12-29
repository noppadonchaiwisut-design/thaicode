"""Tests for ThaiCode v1.1.0 M4: มาตรฐาน/เว็บ (SSRF, RFC 9112, Decompression Bomb, Default-Deny & Shutdown)."""

from __future__ import annotations

import io
import unittest
import zlib
from unittest.mock import patch

from thaicode.capabilities import NetPermissionPolicy
from thaicode.diagnostics import EXIT_CODE_ERROR, LangStdlibError
from thaicode.runner import Runner
from thaicode.stdlib._http_security import (
    is_ip_public_safe,
    parse_strict_headers,
    resolve_and_pin_ip,
    safe_decompress_gzip_or_deflate,
    validate_and_parse_url,
    validate_method,
)
from thaicode.stdlib._win_shutdown import ShutdownCoordinator, ShutdownState
from thaicode.tokens import SourceSpan

_SPAN = SourceSpan(0, 1, 1, 1, 2, 1, 2)


class TestV110WebSecurityAndShutdown(unittest.TestCase):
    def test_ac07_ac08_ssrf_ip_matrix_and_url_prescan(self) -> None:
        blocked_ips = (
            "127.0.0.1",
            "10.0.0.1",
            "172.16.0.1",
            "192.168.1.1",
            "169.254.169.254",
            "100.64.0.1",
            "224.0.0.1",
            "::1",
            "fe80::1",
            "ff02::1",
            "64:ff9b::1",
            "2002:c000:0201::1",
            "::ffff:127.0.0.1",
        )
        for ip in blocked_ips:
            with self.subTest(ip=ip):
                self.assertFalse(is_ip_public_safe(ip))
        self.assertTrue(is_ip_public_safe("93.184.216.34"))

        # URL hazards
        for bad_url in (
            "http://example.com/\r\nX-Inject: 1",
            "http://user@example.com/",
            "http://[fe80::1%25eth0]/",
            "http://0177.0.0.1/",
            "http://2130706433/",
            "file:///etc/passwd",
        ):
            with self.subTest(url=bad_url):
                with self.assertRaises(LangStdlibError):
                    validate_and_parse_url(bad_url, span=_SPAN)

        # Mixed DNS A+AAAA containing a private IP fails closed
        parsed = validate_and_parse_url("https://mixed.example.com/", span=_SPAN)
        fake_dns = [
            (2, 1, 6, "", ("93.184.216.34", 443)),
            (2, 1, 6, "", ("169.254.169.254", 443)),
        ]
        with patch("socket.getaddrinfo", return_value=fake_dns):
            with self.assertRaises(LangStdlibError) as ctx:
                resolve_and_pin_ip(parsed, NetPermissionPolicy.allow_public(), span=_SPAN)
            self.assertEqual(ctx.exception.code, "E572")

    def test_ac10_ac11_rfc9112_framing_and_zlib_bomb(self) -> None:
        # TE + CL conflict
        with self.assertRaises(LangStdlibError) as ctx1:
            parse_strict_headers(
                b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 5",
                span=_SPAN,
            )
        self.assertEqual(ctx1.exception.code, "E576")

        # obs-fold rejected
        with self.assertRaises(LangStdlibError) as ctx2:
            parse_strict_headers(b"HTTP/1.1 200 OK\r\nX-Test: a\r\n continued", span=_SPAN)
        self.assertEqual(ctx2.exception.code, "E576")

        # bare LF rejected
        with self.assertRaises(LangStdlibError) as ctx3:
            parse_strict_headers(b"HTTP/1.1 200 OK\nContent-Length: 0", span=_SPAN)
        self.assertEqual(ctx3.exception.code, "E576")

        # TRACE rejected
        with self.assertRaises(LangStdlibError) as ctx4:
            validate_method("TRACE", span=_SPAN)
        self.assertEqual(ctx4.exception.code, "E576")

        # zlib bomb blocked with E577
        bomb = zlib.compress(b"A" * (12 * 1024 * 1024))
        with self.assertRaises(LangStdlibError) as ctx5:
            safe_decompress_gzip_or_deflate(bomb, "deflate", span=_SPAN)
        self.assertEqual(ctx5.exception.code, "E577")

    def test_default_deny_without_allow_net(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        runner = Runner(stdout=out, stderr=err)  # default deny
        rc = runner.run_text(
            'นำเข้า "มาตรฐาน/เว็บ" เป็น ว\n'
            'ว.ดึงข้อมูล("https://example.com/")\n'
        )
        self.assertEqual(rc, EXIT_CODE_ERROR)
        self.assertEqual(runner.last_diagnostics[0]["code"], "E581")

    def test_shutdown_coordinator_state_machine(self) -> None:
        coord = ShutdownCoordinator(budget_ms=4500)
        self.assertEqual(coord.state, ShutdownState.S0_RUNNING)
        coord.trigger("CTRL_CLOSE_EVENT")
        self.assertTrue(coord.event.is_set())
        coord.advance(ShutdownState.S7_DONE)
        self.assertEqual(coord.state, ShutdownState.S7_DONE)


if __name__ == "__main__":
    unittest.main()
