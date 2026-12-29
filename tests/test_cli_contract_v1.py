"""CLI Contract v1.0 compliance tests (Zero-Dependency unittest).

Verifies:
- 4 primary subcommands (run, check, repl, version) + help + shorthand.
- Reserved commands/flags returning Exit 64.
- All 8 standard exit codes (0, 64, 65, 66, 70, 71, 101, 124).
- JSON output schemas for version, check, and run (UTF-8 No-BOM, zero ANSI).
- Coordinate accuracy in JSON span (line, end_line, col, end_col, display_col,
  byte_start, byte_end).
- --no-input, non-TTY repl fail-fast (Exit 64), --, - (stdin + UTF-8 BOM),
  --timeout <sec> (Exit 124), and NO_COLOR / FORCE_COLOR precedence.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from thaicode import (
    CLI_CONTRACT_VERSION,
    ENGINE_NAME,
    EXIT_CODE_ERROR,
    EXIT_INTERNAL_ERROR,
    EXIT_IO_ERROR,
    EXIT_OK,
    EXIT_OS_ERROR,
    EXIT_PANIC,
    EXIT_RUNTIME_ERROR,
    EXIT_SYNTAX_ERROR,
    EXIT_TIMEOUT,
    EXIT_USAGE_ERROR,
    LANG_SPEC_VERSION,
    Evaluator,
    __version__,
    cli_main,
)
from thaicode.diagnostics import should_use_color

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"


def _run_cli(
    argv: list[str],
    *,
    stdin_text: str = "",
    environ: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    in_buf = io.StringIO(stdin_text)
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    code = cli_main(
        argv,
        stdin=in_buf,
        stdout=out_buf,
        stderr=err_buf,
        environ=environ if environ is not None else {},
    )
    return code, out_buf.getvalue(), err_buf.getvalue()


class TestCliContractV1(unittest.TestCase):
    """Comprehensive tests for CLI Contract v1.0."""

    def test_exit_code_constants_match_contract_v1(self) -> None:
        self.assertEqual(EXIT_OK, 0)
        self.assertEqual(EXIT_USAGE_ERROR, 64)
        self.assertEqual(EXIT_CODE_ERROR, 65)
        self.assertEqual(EXIT_SYNTAX_ERROR, 65)
        self.assertEqual(EXIT_RUNTIME_ERROR, 65)
        self.assertEqual(EXIT_IO_ERROR, 66)
        self.assertEqual(EXIT_INTERNAL_ERROR, 70)
        self.assertEqual(EXIT_OS_ERROR, 71)
        self.assertEqual(EXIT_PANIC, 101)
        self.assertEqual(EXIT_TIMEOUT, 124)

    def test_version_plain_and_json_schema(self) -> None:
        code, out, err = _run_cli(["version"])
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(err, "")
        self.assertEqual(
            out.strip(),
            f"thc {__version__} (lang {LANG_SPEC_VERSION}, cli-contract {CLI_CONTRACT_VERSION}, engine {ENGINE_NAME})",
        )

        code_j, out_j, err_j = _run_cli(["version", "--json"], environ={"FORCE_COLOR": "1"})
        self.assertEqual(code_j, EXIT_OK)
        self.assertEqual(err_j, "")
        self.assertNotIn("\x1b[", out_j)
        self.assertFalse(out_j.startswith("\ufeff"))
        data = json.loads(out_j)
        self.assertEqual(data["schema_version"], "1.0")
        self.assertEqual(data["tool"]["name"], "thc")
        self.assertEqual(data["tool"]["version"], "2.1.1")
        self.assertEqual(data["tool"]["engine"], "python")
        self.assertTrue(data["tool"]["engine_version"])
        self.assertEqual(data["lang_spec"], "2.0.0")
        self.assertEqual(data["cli_contract"], "1.0")

    def test_help_returns_0(self) -> None:
        for argv in (["-h"], ["--help"], ["help"]):
            with self.subTest(argv=argv):
                code, out, err = _run_cli(argv)
                self.assertEqual(code, EXIT_OK)
                self.assertEqual(err, "")
                self.assertIn("thc run", out)
                self.assertIn("thc check", out)
                self.assertIn("thc repl", out)
                self.assertIn("thc version", out)

    def test_reserved_commands_and_flags_return_64(self) -> None:
        for argv in (
            ["update"],
            ["bugreport"],
            ["run", "--sandbox", "a.thc"],
            ["run", "--allow-read=.", "a.thc"],
            ["run", "--allow-write", "a.thc"],
            ["run", "--max-memory-mb=256", "a.thc"],
        ):
            with self.subTest(argv=argv):
                code, out, err = _run_cli(argv)
                self.assertEqual(code, EXIT_USAGE_ERROR)
                self.assertEqual(out, "")
                self.assertIn("THC-CLI-RESERVED", err)

    def test_repl_non_tty_and_no_input_return_64(self) -> None:
        for argv in (["repl"], ["repl", "--no-input"], []):
            with self.subTest(argv=argv):
                code, out, err = _run_cli(argv)
                self.assertEqual(code, EXIT_USAGE_ERROR)
                self.assertEqual(out, "")
                self.assertIn("THC-CLI-NON-INTERACTIVE", err)

    def test_run_subcommand_shorthand_double_dash_and_stdin_with_bom(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            # File starting with '-' tested via `--`
            dash_file = Path(tmpdir) / "-dash-script.thc"
            dash_file.write_text("\ufeffแสดง('สวัสดี-ขีด')\n", encoding="utf-8")

            code, out, err = _run_cli(["run", "--", str(dash_file)])
            self.assertEqual(code, EXIT_OK, msg=err)
            self.assertEqual(out, "สวัสดี-ขีด\n")
            self.assertEqual(err, "")

            # Shorthand: thc <file.thc>
            normal_file = Path(tmpdir) / "hello.thc"
            normal_file.write_text('แสดง("สวัสดี")\n', encoding="utf-8")
            code_s, out_s, err_s = _run_cli([str(normal_file)])
            self.assertEqual(code_s, EXIT_OK, msg=err_s)
            self.assertEqual(out_s, "สวัสดี\n")
            self.assertEqual(err_s, "")

        # Stdin '-' with leading UTF-8 BOM + --no-input
        code_in, out_in, err_in = _run_cli(
            ["run", "--no-input", "-"],
            stdin_text='\ufeffให้ ก = 7 * 6\nแสดง(ก)\n',
        )
        self.assertEqual(code_in, EXIT_OK, msg=err_in)
        self.assertEqual(out_in, "42\n")
        self.assertEqual(err_in, "")

    def test_check_does_not_execute_code_and_emits_valid_json_span(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            # Valid syntax with side effect that must NOT run during `check`
            valid_file = Path(tmpdir) / "valid.thc"
            valid_file.write_text("แสดง(10 / 0)\n", encoding="utf-8")

            c_ok, out_ok, err_ok = _run_cli(["check", "--json", str(valid_file)])
            self.assertEqual(c_ok, EXIT_OK)
            self.assertEqual(err_ok, "")
            payload_ok = json.loads(out_ok)
            self.assertEqual(payload_ok["schema_version"], "1.0")
            self.assertEqual(payload_ok["command"], "check")
            self.assertTrue(payload_ok["ok"])
            self.assertEqual(payload_ok["exit_code"], 0)
            self.assertEqual(payload_ok["diagnostics"], [])

            # Invalid syntax with Thai combining marks to verify display_col vs col vs UTF-8 bytes
            bad_file = Path(tmpdir) / "bad.thc"
            # "ให้ ค่ำ = 1\nคืนค่า 1\n" -> line 2: "คืนค่า" triggers RESOLVE E251
            source_text = "ให้ ค่ำ = 1\nคืนค่า 1\n"
            bad_file.write_text(source_text, encoding="utf-8")

            c_bad, out_bad, err_bad = _run_cli(
                ["check", "--json", str(bad_file)],
                environ={"FORCE_COLOR": "1"},
            )
            self.assertEqual(c_bad, EXIT_CODE_ERROR)
            self.assertEqual(err_bad, "")
            self.assertNotIn("\x1b[", out_bad)

            payload_bad = json.loads(out_bad)
            self.assertEqual(payload_bad["schema_version"], "1.0")
            self.assertEqual(payload_bad["command"], "check")
            self.assertFalse(payload_bad["ok"])
            self.assertEqual(payload_bad["exit_code"], 65)
            self.assertEqual(payload_bad["target"], str(bad_file))
            self.assertEqual(len(payload_bad["diagnostics"]), 1)

            diag = payload_bad["diagnostics"][0]
            self.assertEqual(diag["code"], "E251")
            self.assertEqual(diag["severity"], "error")
            self.assertEqual(diag["stage"], "resolver")
            self.assertEqual(diag["file"], str(bad_file))
            self.assertTrue(diag["hint"])

            span = diag["span"]
            self.assertEqual(span["line"], 2)
            self.assertEqual(span["end_line"], 2)
            self.assertEqual(span["col"], 1)
            self.assertEqual(span["display_col"], 1)
            expected_byte_start = len("ให้ ค่ำ = 1\n".encode("utf-8"))
            self.assertEqual(span["byte_start"], expected_byte_start)
            self.assertGreater(span["byte_end"], span["byte_start"])

    def test_run_json_captures_stdout_and_runtime_error_exit_65(self) -> None:
        c_ok, out_ok, err_ok = _run_cli(["run", "--json", "-c", 'แสดง("สวัสดีไทยโค้ด")'])
        self.assertEqual(c_ok, EXIT_OK)
        self.assertEqual(err_ok, "")
        data_ok = json.loads(out_ok)
        self.assertTrue(data_ok["ok"])
        self.assertEqual(data_ok["exit_code"], 0)
        self.assertEqual(data_ok["stdout"], "สวัสดีไทยโค้ด\n")
        self.assertEqual(data_ok["diagnostics"], [])

        c_err, out_err, err_err = _run_cli(["run", "--json", "-c", "แสดง(10 / 0)"])
        self.assertEqual(c_err, EXIT_CODE_ERROR)
        self.assertEqual(err_err, "")
        data_err = json.loads(out_err)
        self.assertFalse(data_err["ok"])
        self.assertEqual(data_err["exit_code"], 65)
        self.assertEqual(data_err["diagnostics"][0]["code"], "E303")
        self.assertEqual(data_err["diagnostics"][0]["stage"], "runtime")

    def test_timeout_returns_exit_124(self) -> None:
        # Infinite loop must terminate with Exit 124
        code, out, err = _run_cli(["run", "--timeout", "0.05", "-c", "ขณะที่ จริง\nจบ"])
        self.assertEqual(code, EXIT_TIMEOUT)
        self.assertEqual(out, "")
        self.assertIn("THC-CLI-TIMEOUT", err)

        # JSON mode timeout
        code_j, out_j, err_j = _run_cli(
            ["run", "--json", "--timeout=0.05", "-c", "ขณะที่ จริง\nจบ"]
        )
        self.assertEqual(code_j, EXIT_TIMEOUT)
        self.assertEqual(err_j, "")
        payload = json.loads(out_j)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["exit_code"], 124)
        self.assertEqual(payload["diagnostics"][0]["code"], "THC-CLI-TIMEOUT")

        # Invalid timeout values return Exit 64
        for bad in ("0", "-1", "abc", "nan"):
            with self.subTest(bad_timeout=bad):
                c_bad, _, _ = _run_cli(["run", "--timeout", bad, "-c", "แสดง(1)"])
                self.assertEqual(c_bad, EXIT_USAGE_ERROR)

    def test_permission_error_returns_exit_71(self) -> None:
        with mock.patch.object(Path, "is_dir", return_value=False), mock.patch.object(
            Path, "read_text", side_effect=PermissionError(13, "Permission denied")
        ):
            code, out, err = _run_cli(["run", "protected.thc"])
        self.assertEqual(code, EXIT_OS_ERROR)
        self.assertEqual(out, "")
        self.assertIn("THC-OS-PERMISSION", err)

    def test_internal_bug_returns_exit_70_in_json_and_text(self) -> None:
        with mock.patch.object(Evaluator, "evaluate", side_effect=RuntimeError("boom")):
            code, out, err = _run_cli(["run", "--json", "-c", "แสดง(1)"])
        self.assertEqual(code, EXIT_INTERNAL_ERROR)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["exit_code"], 70)
        self.assertEqual(payload["diagnostics"][0]["code"], "THC-INT-001")

    def test_color_precedence_no_color_force_color_and_json(self) -> None:
        buf = io.StringIO()
        self.assertFalse(should_use_color(buf, json_mode=False, environ={}))
        self.assertTrue(should_use_color(buf, json_mode=False, environ={"FORCE_COLOR": "1"}))
        self.assertFalse(
            should_use_color(
                buf,
                json_mode=False,
                environ={"NO_COLOR": "1", "FORCE_COLOR": "1"},
            )
        )
        self.assertFalse(
            should_use_color(buf, json_mode=True, environ={"FORCE_COLOR": "1"})
        )

        # Verify actual ANSI emission when FORCE_COLOR=1 and suppression when NO_COLOR=1
        _, _, err_color = _run_cli(
            ["run", "-c", "แสดง(10 / 0)"],
            environ={"FORCE_COLOR": "1"},
        )
        self.assertIn("\x1b[", err_color)

        _, _, err_no_color = _run_cli(
            ["run", "-c", "แสดง(10 / 0)"],
            environ={"NO_COLOR": "1", "FORCE_COLOR": "1"},
        )
        self.assertNotIn("\x1b[", err_no_color)

    def test_subprocess_utf8_no_bom_json_output(self) -> None:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC_DIR)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "thaicode", "version", "--json"],
            capture_output=True,
            env=env,
            cwd=str(PROJECT_ROOT),
            check=False,
        )
        self.assertEqual(proc.returncode, EXIT_OK)
        self.assertEqual(proc.stderr, b"")
        self.assertFalse(proc.stdout.startswith(b"\xef\xbb\xbf"))
        data = json.loads(proc.stdout.decode("utf-8"))
        self.assertEqual(data["tool"]["version"], "2.1.1")


if __name__ == "__main__":
    unittest.main()
