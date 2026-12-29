"""Unit tests for ThaiCode v1.0.1 M2 Windows Job Objects & Handle-Based TOCTOU Guard."""

from __future__ import annotations

import ast
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from thaicode import (
    EXIT_OK,
    EXIT_OS_ERROR,
    EXIT_TIMEOUT,
    LangImportError,
    LangStdlibError,
    run_source,
)
from thaicode._win_fs import (
    FILE_ATTRIBUTE_REPARSE_POINT,
    FILE_ATTRIBUTE_TAG_INFO,
    IO_REPARSE_TAG_CLOUD,
    IO_REPARSE_TAG_MOUNT_POINT,
    IO_REPARSE_TAG_SYMLINK,
    SandboxEscapeError,
    is_cloud_files_reparse_tag,
    is_win32_path_within_root,
    open_verified_text_file,
    strip_win32_device_prefix,
)
from thaicode._win_sandbox import (
    DEFAULT_JOB_MEMORY_MB,
    JOB_OBJECT_LIMIT_JOB_MEMORY,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    PROCESS_INFORMATION,
    STARTUPINFOW,
    SUPERVISED_ENV_KEY,
    build_supervised_child_argv,
    resolve_job_memory_limit_bytes,
    should_use_win_job_supervisor,
)
from thaicode.module_loader import FileSourceLoader
from thaicode.stdlib.fs_adapter import LocalTextFileAdapter
from thaicode.tokens import SourceSpan

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
DUMMY_SPAN = SourceSpan(0, 1, 1, 1, 2, 1, 2)


def _subproc_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC_DIR)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop(SUPERVISED_ENV_KEY, None)
    env.pop("THAICODE_DISABLE_JOB_OBJECT", None)
    if extra:
        env.update(extra)
    return env


class TestWinJobObjectsSupervisor(unittest.TestCase):
    """Covers Win32 Job Object struct layouts, policy checks, and live --timeout execution."""

    def test_python314_ast_compatibility_and_win64_struct_sizes(self) -> None:
        for mod_name in ("_win_sandbox.py", "_win_fs.py"):
            p = SRC_DIR / "thaicode" / mod_name
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p), feature_version=(3, 14))

        if sys.platform == "win32" and ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION), 144)
            self.assertEqual(ctypes.sizeof(STARTUPINFOW), 104)
            self.assertEqual(ctypes.sizeof(PROCESS_INFORMATION), 24)
        self.assertEqual(ctypes.sizeof(FILE_ATTRIBUTE_TAG_INFO), 8)

    def test_job_supervisor_gating_and_memory_limit_resolution(self) -> None:
        # Only engages on win32 + std streams + run/check + explicit --timeout + not already supervised
        with mock.patch("thaicode._win_sandbox.sys.platform", "win32"):
            self.assertTrue(
                should_use_win_job_supervisor(
                    command="run", timeout=2.0, using_std_streams=True, environ={}
                )
            )
            self.assertTrue(
                should_use_win_job_supervisor(
                    command="check", timeout=2.0, using_std_streams=True, environ={}
                )
            )
            self.assertFalse(
                should_use_win_job_supervisor(
                    command="run", timeout=None, using_std_streams=True, environ={}
                )
            )
            self.assertFalse(
                should_use_win_job_supervisor(
                    command="run", timeout=2.0, using_std_streams=False, environ={}
                )
            )
            self.assertFalse(
                should_use_win_job_supervisor(
                    command="run",
                    timeout=2.0,
                    using_std_streams=True,
                    environ={SUPERVISED_ENV_KEY: "1"},
                )
            )
            self.assertFalse(
                should_use_win_job_supervisor(
                    command="repl", timeout=2.0, using_std_streams=True, environ={}
                )
            )

        with mock.patch("thaicode._win_sandbox.sys.platform", "emscripten"):
            self.assertFalse(
                should_use_win_job_supervisor(
                    command="run", timeout=2.0, using_std_streams=True, environ={}
                )
            )

        # Default 512 MiB and bounded internal override
        self.assertEqual(
            resolve_job_memory_limit_bytes({}),
            DEFAULT_JOB_MEMORY_MB * 1024 * 1024,
        )
        self.assertEqual(
            resolve_job_memory_limit_bytes({"THAICODE_JOB_MEMORY_MB": "256"}),
            256 * 1024 * 1024,
        )
        # Invalid or out-of-range override safely falls back to default 512 MiB
        self.assertEqual(
            resolve_job_memory_limit_bytes({"THAICODE_JOB_MEMORY_MB": "5"}),
            DEFAULT_JOB_MEMORY_MB * 1024 * 1024,
        )
        self.assertEqual(
            resolve_job_memory_limit_bytes({"THAICODE_JOB_MEMORY_MB": "not-a-number"}),
            DEFAULT_JOB_MEMORY_MB * 1024 * 1024,
        )

        # Verify Job Object flags NEVER include JOB_TIME (0x00000002) or PROCESS_TIME (0x00000004)
        flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_JOB_MEMORY
        self.assertEqual(flags & 0x00000002, 0)
        self.assertEqual(flags & 0x00000004, 0)

        # Command builder handles frozen vs module invocation
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertEqual(
                build_supervised_child_argv(["run", "a.thc"]),
                [sys.executable, "run", "a.thc"],
            )

    @unittest.skipUnless(sys.platform == "win32", "Windows Job Objects test")
    def test_live_win32_job_object_timeout_plain_json_and_fast_success(self) -> None:
        # 1. Fast script completes cleanly under Job Object supervisor -> Exit 0
        proc_ok = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-m",
                "thaicode",
                "run",
                "--json",
                "--timeout",
                "5",
                "-c",
                'แสดง("ผ่าน-จ็อบ")',
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=_subproc_env(),
            check=False,
        )
        self.assertEqual(proc_ok.returncode, EXIT_OK, msg=proc_ok.stderr)
        data_ok = json.loads(proc_ok.stdout)
        self.assertTrue(data_ok["ok"])
        self.assertEqual(data_ok["stdout"], "ผ่าน-จ็อบ\n")

        # 2. Infinite loop terminated by Job Object supervisor -> Exit 124 (plain)
        proc_to = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-m",
                "thaicode",
                "run",
                "--timeout",
                "0.6",
                "-c",
                "ขณะที่ จริง\n    ให้ ก = 1\nจบ",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=_subproc_env(),
            check=False,
        )
        self.assertEqual(proc_to.returncode, EXIT_TIMEOUT)
        self.assertIn("THC-CLI-TIMEOUT", proc_to.stderr)

        # 3. Infinite loop terminated under --json -> Exit 124 + single valid UTF-8 JSON object
        proc_to_j = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-m",
                "thaicode",
                "run",
                "--json",
                "--timeout",
                "0.6",
                "-c",
                "ขณะที่ จริง\n    ให้ ก = 1\nจบ",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=_subproc_env(),
            check=False,
        )
        self.assertEqual(proc_to_j.returncode, EXIT_TIMEOUT)
        self.assertEqual(proc_to_j.stderr, "")
        payload = json.loads(proc_to_j.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["exit_code"], 124)
        self.assertEqual(payload["diagnostics"][0]["code"], "THC-CLI-TIMEOUT")

        # 4. Piped stdin ('-') with UTF-8 BOM works cleanly through Job Object supervisor
        proc_stdin = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-m",
                "thaicode",
                "run",
                "--timeout",
                "5",
                "-",
            ],
            input='\ufeffแสดง("ท่อ-จ็อบ")\n',
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=_subproc_env(),
            check=False,
        )
        self.assertEqual(proc_stdin.returncode, EXIT_OK, msg=proc_stdin.stderr)
        self.assertEqual(proc_stdin.stdout, "ท่อ-จ็อบ\n")

        # 5. Unsaved Buffer IDE Bridge: `thc check --json --timeout 5 -- -` via Job Objects supervisor
        proc_chk = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-m",
                "thaicode",
                "check",
                "--json",
                "--timeout",
                "5",
                "--",
                "-",
            ],
            input="ถ้า จริง\n    แสดง(1)\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=_subproc_env(),
            check=False,
        )
        self.assertEqual(proc_chk.returncode, 65, msg=proc_chk.stderr)
        self.assertEqual(proc_chk.stderr, "")
        chk_payload = json.loads(proc_chk.stdout)
        self.assertFalse(chk_payload["ok"])
        self.assertEqual(chk_payload["target"], "<stdin>")
        self.assertEqual(chk_payload["diagnostics"][0]["code"], "E202")
        self.assertIsNotNone(chk_payload["diagnostics"][0]["secondary_span"])
        self.assertEqual(chk_payload["diagnostics"][0]["secondary_span"]["line"], 1)
        self.assertEqual(chk_payload["summary"]["total"], 1)

    def test_memory_error_mapped_to_exit_71_not_exit_70(self) -> None:
        from thaicode import cli_main
        from thaicode.evaluator import Evaluator
        import io

        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(Evaluator, "evaluate", side_effect=MemoryError("oom")):
            rc = cli_main(
                ["run", "--json", "-c", "แสดง(1)"],
                stdin=io.StringIO(""),
                stdout=out,
                stderr=err,
                environ={},
            )
        self.assertEqual(rc, EXIT_OS_ERROR)
        self.assertEqual(err.getvalue(), "")
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["exit_code"], 71)
        self.assertEqual(payload["diagnostics"][0]["code"], "THC-OS-MEMORY")

    def test_supervisor_ntstatus_and_keyboard_interrupt_emit_valid_json(self) -> None:
        import io
        from thaicode.cli import _emit_cli_error
        from thaicode._win_sandbox import WAIT_OBJECT_0, run_supervised_with_job_object

        class _FakeK32:
            def __init__(self, *, wait_exc: BaseException | None = None, exit_code: int = 0) -> None:
                self._wait_exc = wait_exc
                self._exit_code = exit_code

            def CreateJobObjectW(self, _sa: object, _name: object) -> int:
                return 100

            def SetInformationJobObject(self, _h: int, _cls: int, _info: object, _sz: int) -> int:
                return 1

            def CreateProcessW(self, *_args: object) -> int:
                pi_ptr = _args[-1]
                pi_ptr._obj.hProcess = 200
                pi_ptr._obj.hThread = 201
                return 1

            def AssignProcessToJobObject(self, _hj: int, _hp: int) -> int:
                return 1

            def ResumeThread(self, _ht: int) -> int:
                return 1

            def WaitForSingleObject(self, _hp: int, _ms: int) -> int:
                if self._wait_exc is not None:
                    exc = self._wait_exc
                    self._wait_exc = None
                    raise exc
                return WAIT_OBJECT_0

            def TerminateJobObject(self, _hj: int, _rc: int) -> int:
                return 1

            def GetExitCodeProcess(self, _hp: int, out_ptr: object) -> int:
                out_ptr._obj.value = self._exit_code
                return 1

            def CloseHandle(self, _h: int) -> int:
                return 1

        # 1. Non-contract NTSTATUS crash (e.g. 0xC0000142) -> Exit 71 + THC-OS-CRASH JSON
        out1, err1 = io.StringIO(), io.StringIO()
        with mock.patch("thaicode._win_sandbox.sys.platform", "win32"), mock.patch(
            "thaicode._win_sandbox._get_configured_kernel32",
            return_value=_FakeK32(exit_code=0xC0000142),
        ):
            rc1 = run_supervised_with_job_object(
                ["run", "--json", "--timeout", "1", "-c", "แสดง(1)"],
                timeout=1.0,
                command="run",
                target="<command>",
                json_mode=True,
                out_stream=out1,
                err_stream=err1,
                emit_error=_emit_cli_error,
            )
        self.assertEqual(rc1, EXIT_OS_ERROR)
        self.assertEqual(err1.getvalue(), "")
        p1 = json.loads(out1.getvalue())
        self.assertEqual(p1["exit_code"], 71)
        self.assertEqual(p1["diagnostics"][0]["code"], "THC-OS-CRASH")

        # 2. KeyboardInterrupt in --json mode -> Exit 65 + THC-CLI-INTERRUPTED JSON
        out2, err2 = io.StringIO(), io.StringIO()
        with mock.patch("thaicode._win_sandbox.sys.platform", "win32"), mock.patch(
            "thaicode._win_sandbox._get_configured_kernel32",
            return_value=_FakeK32(wait_exc=KeyboardInterrupt()),
        ):
            rc2 = run_supervised_with_job_object(
                ["run", "--json", "--timeout", "5", "-c", "ขณะที่ จริง\nจบ"],
                timeout=5.0,
                command="run",
                target="<command>",
                json_mode=True,
                out_stream=out2,
                err_stream=err2,
                emit_error=_emit_cli_error,
            )
        self.assertEqual(rc2, 65)
        self.assertEqual(err2.getvalue(), "")
        p2 = json.loads(out2.getvalue())
        self.assertEqual(p2["exit_code"], 65)
        self.assertEqual(p2["diagnostics"][0]["code"], "THC-CLI-INTERRUPTED")


class TestHandleBasedToctouAndOneDrive(unittest.TestCase):
    """Covers OneDrive Cloud Files reparse tags, handle final-path checks, and NTFS Junction TOCTOU."""

    def test_onedrive_cloud_files_reparse_tags_and_path_helpers(self) -> None:
        # All 16 official Microsoft Cloud Files reparse tags (0x9000001A .. 0x9000F01A)
        for nibble in range(16):
            tag = IO_REPARSE_TAG_CLOUD | (nibble << 12)
            self.assertTrue(is_cloud_files_reparse_tag(tag), f"Expected cloud tag: {hex(tag)}")

        # Symlink & Mount Point / Junction are NOT Cloud Files tags
        self.assertFalse(is_cloud_files_reparse_tag(IO_REPARSE_TAG_SYMLINK))
        self.assertFalse(is_cloud_files_reparse_tag(IO_REPARSE_TAG_MOUNT_POINT))
        self.assertFalse(is_cloud_files_reparse_tag(0))

        self.assertEqual(strip_win32_device_prefix(r"\\?\C:\ThaiCode\a.thc"), r"C:\ThaiCode\a.thc")
        self.assertEqual(
            strip_win32_device_prefix(r"\\?\UNC\server\share\a.thc"),
            r"\\server\share\a.thc",
        )
        self.assertTrue(
            is_win32_path_within_root(r"\\?\c:\proj\sub\a.txt", r"\\?\C:\Proj")
        )
        self.assertFalse(
            is_win32_path_within_root(r"\\?\C:\Proj_evil\a.txt", r"\\?\C:\Proj")
        )
        # LOW-1 regression: NTFS uses 1-to-1 case mapping (ß != ss, unlike .casefold())
        self.assertFalse(
            is_win32_path_within_root(r"\\?\C:\strasse\a.txt", r"\\?\C:\straße")
        )

    @unittest.skipUnless(sys.platform == "win32", "Windows NTFS handle TOCTOU test")
    def test_handle_toctou_blocks_junction_escape_without_truncating_outside_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            root = base / "proj"
            outside = base / "outside"
            root.mkdir()
            outside.mkdir()

            secret_txt = outside / "secret.txt"
            secret_txt.write_text("ห้ามแก้ไขเด็ดขาด", encoding="utf-8")
            secret_thc = outside / "secret.thc"
            secret_thc.write_text('ให้ ลับ = "x"\n', encoding="utf-8")

            # Create a real Windows NTFS Directory Junction (no Administrator required!)
            junction = root / "linked_dir"
            mk = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(junction), str(outside)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(mk.returncode, 0, msg=mk.stderr + mk.stdout)
            try:
                # 1. Direct handle-level TOCTOU check (bypassing Path.resolve) must raise SandboxEscapeError
                with self.assertRaises(SandboxEscapeError):
                    with open_verified_text_file(
                        junction / "secret.txt",
                        root_path=root,
                        mode="r",
                        encoding="utf-8",
                    ):
                        pass

                # 2. Overwrite attempt via TOCTOU junction MUST NOT truncate or modify outside file!
                with self.assertRaises(SandboxEscapeError):
                    with open_verified_text_file(
                        junction / "secret.txt",
                        root_path=root,
                        mode="w",
                        encoding="utf-8",
                        newline="\n",
                    ) as fh:
                        fh.write("OVERWRITTEN")
                self.assertEqual(secret_txt.read_text(encoding="utf-8"), "ห้ามแก้ไขเด็ดขาด")

                # 3. Creating a brand-new file through TOCTOU junction must abort & clean up outside dir
                new_outside = outside / "leaked_new.txt"
                with self.assertRaises(SandboxEscapeError):
                    with open_verified_text_file(
                        junction / "leaked_new.txt",
                        root_path=root,
                        mode="x",
                        encoding="utf-8",
                        newline="\n",
                    ) as fh:
                        fh.write("LEAK")
                self.assertFalse(new_outside.exists())

                # 4. LocalTextFileAdapter & FileSourceLoader reject junction escape with E501 / E402
                adapter = LocalTextFileAdapter(root)
                with self.assertRaises(LangStdlibError) as ctx_fs:
                    adapter.read_text("linked_dir/secret.txt", span=DUMMY_SPAN)
                self.assertEqual(ctx_fs.exception.code, "E501")

                loader = FileSourceLoader(root)
                with self.assertRaises(LangImportError) as ctx_mod:
                    loader.read_source(
                        junction / "secret.thc",
                        specifier="linked_dir/secret.thc",
                        span=DUMMY_SPAN,
                    )
                self.assertEqual(ctx_mod.exception.code, "E402")

                # 5. Internal junction pointing strictly INSIDE project_root is allowed safely
                inside_dir = root / "real_sub"
                inside_dir.mkdir()
                (inside_dir / "ok.txt").write_text("ปลอดภัยในโครงการ", encoding="utf-8")
                inner_junction = root / "inner_link"
                mk_in = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(inner_junction), str(inside_dir)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(mk_in.returncode, 0, msg=mk_in.stderr + mk_in.stdout)
                try:
                    self.assertEqual(
                        adapter.read_text("inner_link/ok.txt", span=DUMMY_SPAN),
                        "ปลอดภัยในโครงการ",
                    )
                finally:
                    subprocess.run(["cmd", "/c", "rmdir", str(inner_junction)], check=False)
            finally:
                subprocess.run(["cmd", "/c", "rmdir", str(junction)], check=False)

    @unittest.skipUnless(sys.platform == "win32", "Windows OneDrive cloud reparse simulation")
    def test_onedrive_cloud_reparse_point_reopens_and_reads_normally(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            sample = root / "cloud_doc.txt"
            sample.write_text("ไฟล์จากวันไดรฟ์", encoding="utf-8")

            # Simulate first GetFileInformationByHandleEx reporting OneDrive Cloud Files tag,
            # second call reporting normal hydrated file.
            calls = [
                FILE_ATTRIBUTE_TAG_INFO(
                    FileAttributes=FILE_ATTRIBUTE_REPARSE_POINT,
                    ReparseTag=IO_REPARSE_TAG_CLOUD | 0x1000,
                ),
                FILE_ATTRIBUTE_TAG_INFO(FileAttributes=0x80, ReparseTag=0),
            ]
            with mock.patch("thaicode._win_fs._query_attribute_tag", side_effect=calls):
                with open_verified_text_file(
                    sample, root_path=root, mode="r", encoding="utf-8"
                ) as fh:
                    self.assertEqual(fh.read(), "ไฟล์จากวันไดรฟ์")

            # M1 regression: leaf symlink reparse tag MUST fail-closed without re-opening target
            sym_info = FILE_ATTRIBUTE_TAG_INFO(
                FileAttributes=FILE_ATTRIBUTE_REPARSE_POINT,
                ReparseTag=IO_REPARSE_TAG_SYMLINK,
            )
            with mock.patch("thaicode._win_fs._query_attribute_tag", return_value=sym_info):
                with self.assertRaises(SandboxEscapeError):
                    open_verified_text_file(sample, root_path=root, mode="r", encoding="utf-8")

            # M2 regression: invalid encoding must raise LookupError cleanly without EBADF double-close
            with self.assertRaises(LookupError):
                open_verified_text_file(
                    sample,
                    root_path=root,
                    mode="r",
                    encoding="nonexistent-encoding-xyz",
                )

    def test_posix_emscripten_fallback_works_without_win32_apis(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            sample = root / "hello.txt"
            with mock.patch("thaicode._win_fs.sys.platform", "emscripten"):
                with open_verified_text_file(
                    sample,
                    root_path=root,
                    mode="w",
                    encoding="utf-8",
                    newline="\n",
                ) as fh:
                    fh.write("สวัสดี-Pyodide")
                with open_verified_text_file(
                    sample,
                    root_path=root,
                    mode="r",
                    encoding="utf-8",
                ) as fh:
                    self.assertEqual(fh.read(), "สวัสดี-Pyodide")

                outside = root.parent / "outside_posix_test.txt"
                with self.assertRaises(SandboxEscapeError):
                    open_verified_text_file(
                        outside,
                        root_path=root,
                        mode="w",
                        encoding="utf-8",
                    )


if __name__ == "__main__":
    unittest.main()
