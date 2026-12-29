"""Zero-Dependency unittest suite for ThaiCode v0.6.0 Static Web Playground.

Covers:
1. ``thaicode._compat`` (native Python 3.15+ & Python 3.14 fallback paths).
2. ``thaicode.web_bridge`` (Clean State, all 5 pipeline stages, DOM highlight
   indices + Bidi stripping, KeyboardInterrupt, Exception Firewall, /workspace
   file listing/reading/clearing, POSIX backslash parity).
3. ``scripts/build_web_bundle.py`` (deterministic ZIP, testzip(), freshness of
   ``web/dist/thaicode.zip``, real execution from extracted bundle) and
   ``scripts/serve_web_local.py`` (COOP/COEP headers & MIME types).
4. Live execution of Examples 1–5 from ``web/examples.js`` (exit 0) and
   verification of Example 6 (infinite loop Watchdog test).
5. Static asset integrity & XSS/ES-Module safety checks on ``web/``.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from pathlib import Path
from types import MappingProxyType
from typing import Any
from unittest.mock import patch

from thaicode import (
    EXIT_INTERNAL_ERROR,
    EXIT_OK,
    EXIT_RUNTIME_ERROR,
    EXIT_SYNTAX_ERROR,
    ThaiCodeModule,
    clear_workspace,
    list_workspace_files,
    read_workspace_file,
    run_web_source,
    run_web_source_dict,
)
from thaicode._compat import (
    HAS_NATIVE_FROZENDICT,
    HAS_NATIVE_SENTINEL,
    _CompatSentinel,
    is_frozen_dict,
    make_frozen_dict,
    make_sentinel,
)
from thaicode.module_loader import FileSourceLoader
from thaicode.stdlib.fs_adapter import LocalTextFileAdapter
from thaicode.tokens import SourceSpan

REPO_ROOT: Path = Path(__file__).resolve().parent.parent
SCRIPTS_DIR: Path = REPO_ROOT / "scripts"
WEB_DIR: Path = REPO_ROOT / "web"
DIST_ZIP_PATH: Path = WEB_DIR / "dist" / "thaicode.zip"


def _load_script_module(script_path: Path, module_name: str) -> Any:
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load script module from {script_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parse_web_examples(examples_js_path: Path) -> list[dict[str, Any]]:
    """Extract example records from ``web/examples.js`` without Node.js."""
    text = examples_js_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r'id:\s*"([^"]+)"\s*,'
        r'\s*title:\s*"([^"]+)"\s*,'
        r'\s*description:\s*"([^"]+)"\s*,'
        r'\s*expectSuccess:\s*(true|false)\s*,'
        r'\s*code:\s*(\[[\s\S]*?\])\.join\("\\n"\)',
    )
    records: list[dict[str, Any]] = []
    for match in pattern.finditer(text):
        lines = ast.literal_eval(match.group(5))
        records.append(
            {
                "id": match.group(1),
                "title": match.group(2),
                "description": match.group(3),
                "expectSuccess": match.group(4) == "true",
                "code": "\n".join(lines),
            }
        )
    return records


class TestCompatShims(unittest.TestCase):
    """Verify Python 3.15+ native APIs and Python 3.14 (Pyodide) fallback shims."""

    def test_native_frozendict_and_sentinel_on_python_315(self) -> None:
        if sys.version_info >= (3, 15):
            self.assertTrue(HAS_NATIVE_FROZENDICT)
            self.assertTrue(HAS_NATIVE_SENTINEL)
            fd = make_frozen_dict({"ก": 1, "ข": 2})
            self.assertTrue(is_frozen_dict(fd))
            self.assertIsInstance(fd, frozendict)  # type: ignore[name-defined]
            self.assertEqual(fd["ก"], 1)

            s1 = make_sentinel("TEST_NATIVE_SENTINEL")
            self.assertIs(s1, s1)
            self.assertIn("TEST_NATIVE_SENTINEL", repr(s1))

    def test_python_314_fallback_frozendict_and_sentinel(self) -> None:
        source_dict = {"a": 10, "ไทย": 20}
        frozen = make_frozen_dict(source_dict, _force_fallback=True)
        self.assertIsInstance(frozen, MappingProxyType)
        self.assertTrue(is_frozen_dict(frozen, _force_fallback=True))
        self.assertEqual(frozen["ไทย"], 20)

        # Defensive copy: mutating source_dict must NOT mutate frozen proxy
        source_dict["a"] = 999
        self.assertEqual(frozen["a"], 10)

        # Immutability: assigning into MappingProxyType raises TypeError
        with self.assertRaises(TypeError):
            frozen["new"] = 1  # type: ignore[index]

        # Fallback sentinel identity, hashing, and repr
        s1 = make_sentinel("UNINITIALIZED", _force_fallback=True)
        s2 = make_sentinel("UNINITIALIZED", _force_fallback=True)
        self.assertIsInstance(s1, _CompatSentinel)
        self.assertEqual(s1, s1)
        self.assertNotEqual(s1, s2)
        self.assertIsNot(s1, s2)
        self.assertEqual(repr(s1), "<UNINITIALIZED>")
        self.assertEqual(len({s1, s2}), 2)

    def test_thaicode_module_works_under_simulated_python_314_fallback(self) -> None:
        with patch("thaicode._compat.HAS_NATIVE_FROZENDICT", False):
            mod = ThaiCodeModule("ทดสอบ", {"ค่า": 42})
            self.assertIsInstance(mod.exports, MappingProxyType)
            self.assertEqual(mod.exports["ค่า"], 42)
            with self.assertRaises(TypeError):
                mod.exports["ค่า"] = 100


class TestWebBridge(unittest.TestCase):
    """Verify Clean State execution, structured diagnostics, Interrupt, Firewall, and /workspace."""

    def test_clean_state_execution_does_not_leak_between_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            r1 = json.loads(
                run_web_source(
                    'ให้ ข้อความลับ = "สวัสดีไทยโค้ด"\nแสดง(ข้อความลับ)\n',
                    workspace_dir=tmpdir,
                )
            )
            self.assertTrue(r1["ok"])
            self.assertEqual(r1["exit_code"], EXIT_OK)
            self.assertFalse(r1["interrupted"])
            self.assertEqual(r1["stdout"], "สวัสดีไทยโค้ด\n")
            self.assertEqual(r1["stderr"], "")
            self.assertEqual(r1["diagnostics"], [])
            self.assertIsInstance(r1["duration_ms"], (int, float))

            # Run 2 must start clean: ข้อความลับ must be undefined (E301)
            r2 = run_web_source_dict("แสดง(ข้อความลับ)\n", workspace_dir=tmpdir)
            self.assertFalse(r2["ok"])
            self.assertEqual(r2["exit_code"], EXIT_RUNTIME_ERROR)
            self.assertEqual(len(r2["diagnostics"]), 1)
            self.assertEqual(r2["diagnostics"][0]["code"], "E301")
            self.assertEqual(r2["diagnostics"][0]["phase"], "RUNTIME")

    def test_lex_e102_highlight_range_and_bidi_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            # WTT 2.0 violation: tone mark before lower vowel (กุ่)
            src = "ให้ กุ่ = 1\n"
            res = run_web_source_dict(src, workspace_dir=tmpdir)
            self.assertFalse(res["ok"])
            self.assertEqual(res["exit_code"], EXIT_SYNTAX_ERROR)
            self.assertEqual(len(res["diagnostics"]), 1)
            diag = res["diagnostics"][0]
            self.assertEqual(diag["phase"], "LEX")
            self.assertEqual(diag["code"], "E102")
            self.assertEqual(diag["line"], 1)
            highlighted = diag["source_line"][diag["highlight_start"] : diag["highlight_end"]]
            self.assertEqual(highlighted, "กุ่")

            # Bidi spoofing character U+202E should trigger E101 and be stripped safely
            bidi_src = 'ให้ ก = "สวัสดี"\u202e\n'
            res_bidi = run_web_source_dict(bidi_src, workspace_dir=tmpdir)
            self.assertEqual(res_bidi["exit_code"], EXIT_SYNTAX_ERROR)
            diag_bidi = res_bidi["diagnostics"][0]
            self.assertEqual(diag_bidi["code"], "E101")
            self.assertNotIn("\u202e", diag_bidi["source_line"])

    def test_parse_e202_includes_secondary_span(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            src = "ถ้า จริง\n    แสดง(1)\n"
            res = run_web_source_dict(src, workspace_dir=tmpdir)
            self.assertFalse(res["ok"])
            self.assertEqual(res["exit_code"], EXIT_SYNTAX_ERROR)
            diag = res["diagnostics"][0]
            self.assertEqual(diag["phase"], "PARSE")
            self.assertEqual(diag["code"], "E202")
            self.assertIsNotNone(diag["secondary"])
            self.assertEqual(diag["secondary"]["line"], 1)
            sec = diag["secondary"]
            self.assertEqual(
                sec["source_line"][sec["highlight_start"] : sec["highlight_end"]],
                "ถ้า",
            )

    def test_resolve_collects_multiple_errors_in_one_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            src = "คืนค่า 1\nหยุด\n"
            res = run_web_source_dict(src, workspace_dir=tmpdir)
            self.assertFalse(res["ok"])
            self.assertEqual(res["exit_code"], EXIT_SYNTAX_ERROR)
            codes = [d["code"] for d in res["diagnostics"]]
            self.assertEqual(codes, ["E251", "E252"])

    def test_runtime_import_and_stdlib_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            r_div = run_web_source_dict("แสดง(10 / 0)\n", workspace_dir=tmpdir)
            self.assertEqual(r_div["exit_code"], EXIT_RUNTIME_ERROR)
            self.assertEqual(r_div["diagnostics"][0]["code"], "E303")

            r_imp = run_web_source_dict('นำเข้า "../ออกนอก.thc" เป็น ม\n', workspace_dir=tmpdir)
            self.assertEqual(r_imp["exit_code"], EXIT_RUNTIME_ERROR)
            self.assertEqual(r_imp["diagnostics"][0]["code"], "E402")

            r_fs = run_web_source_dict(
                'นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์\nไฟล์.อ่านข้อความ("../ลับ.txt")\n',
                workspace_dir=tmpdir,
            )
            self.assertEqual(r_fs["exit_code"], EXIT_RUNTIME_ERROR)
            self.assertEqual(r_fs["diagnostics"][0]["code"], "E501")

            r_baht = run_web_source_dict(
                'นำเข้า "มาตรฐาน/เงินบาท" เป็น เงิน\nเงิน.เงินบาท(0.1)\n',
                workspace_dir=tmpdir,
            )
            self.assertEqual(r_baht["exit_code"], EXIT_RUNTIME_ERROR)
            self.assertEqual(r_baht["diagnostics"][0]["code"], "E506")

    def test_keyboard_interrupt_returns_interrupted_exit_70(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch(
                "thaicode.web_bridge.Evaluator.evaluate",
                side_effect=KeyboardInterrupt(),
            ):
                res = run_web_source_dict("ให้ ก = 1\n", workspace_dir=tmpdir)
            self.assertFalse(res["ok"])
            self.assertTrue(res["interrupted"])
            self.assertEqual(res["exit_code"], EXIT_RUNTIME_ERROR)
            self.assertIn("ยกเลิกการทำงาน", res["stderr"])

    def test_exception_firewall_returns_101_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch(
                "thaicode.web_bridge.Evaluator.evaluate",
                side_effect=RuntimeError("synthetic internal crash"),
            ):
                res = run_web_source_dict("ให้ ก = 1\n", workspace_dir=tmpdir)
            self.assertFalse(res["ok"])
            self.assertFalse(res["interrupted"])
            self.assertEqual(res["exit_code"], EXIT_INTERNAL_ERROR)
            self.assertEqual(res["diagnostics"][0]["phase"], "INTERNAL")
            self.assertEqual(res["diagnostics"][0]["code"], "THC-INT-001")
            self.assertNotIn("Traceback", res["stderr"])
            self.assertNotIn("synthetic internal crash", res["stderr"])

    def test_workspace_lifecycle_and_posix_backslash_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            src = (
                'นำเข้า "มาตรฐาน/ไฟล์" เป็น ไฟล์\n'
                'ไฟล์.เขียนข้อความ("ย่อย/บันทึก.txt", "ข้อมูลไทย\\n", { "สร้างโฟลเดอร์": จริง, "เขียนทับ": จริง })\n'
            )
            res = run_web_source_dict(src, workspace_dir=tmpdir)
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["workspace_files"]), 1)
            self.assertEqual(res["workspace_files"][0]["path"], "ย่อย/บันทึก.txt")
            self.assertTrue(res["workspace_files"][0]["is_utf8"])

            read_ok = read_workspace_file("ย่อย/บันทึก.txt", workspace_dir=tmpdir)
            self.assertTrue(read_ok["ok"])
            self.assertEqual(read_ok["content"], "ข้อมูลไทย\n")

            # Sandbox escape rejected cleanly
            read_bad = read_workspace_file("../นอกเขต.txt", workspace_dir=tmpdir)
            self.assertFalse(read_bad["ok"])
            self.assertEqual(read_bad["code"], "E501")

            # Backslash-separated relative subpath works consistently in adapter & loader
            span = SourceSpan(0, 0, 1, 1, 1, 1, 1)
            adapter = LocalTextFileAdapter(tmpdir)
            self.assertTrue(adapter.file_exists(r"ย่อย\บันทึก.txt", span=span))

            mod_file = Path(tmpdir) / "ย่อย" / "ช่วย.thc"
            mod_file.write_text("ให้ ค่า = 7\n", encoding="utf-8")
            loader = FileSourceLoader(tmpdir)
            resolved_mod = loader.resolve_path(r"ย่อย\ช่วย.thc", caller_file=None, span=span)
            self.assertEqual(resolved_mod.name, "ช่วย.thc")

            cleared = clear_workspace(workspace_dir=tmpdir)
            self.assertTrue(cleared["ok"])
            self.assertGreaterEqual(cleared["removed"], 1)
            self.assertEqual(list_workspace_files(tmpdir), [])


class TestBuildBundleAndLocalServer(unittest.TestCase):
    """Verify deterministic web/dist/thaicode.zip builder and COOP/COEP local HTTP server."""

    def test_build_web_bundle_deterministic_clean_and_runnable(self) -> None:
        builder = _load_script_module(SCRIPTS_DIR / "build_web_bundle.py", "build_web_bundle")

        with tempfile.TemporaryDirectory() as tmpdir:
            zip1 = Path(tmpdir) / "bundle1.zip"
            zip2 = Path(tmpdir) / "bundle2.zip"
            info1 = builder.build_web_bundle(output_zip=zip1)
            info2 = builder.build_web_bundle(output_zip=zip2)

            self.assertEqual(info1["sha256"], info2["sha256"])
            self.assertEqual(zip1.read_bytes(), zip2.read_bytes())
            self.assertIsNone(info1["testzip_bad"])
            self.assertGreaterEqual(info1["file_count"], 27)

            # Verify no forbidden files inside ZIP
            with zipfile.ZipFile(zip1, "r") as zf:
                names = zf.namelist()
                self.assertIsNone(zf.testzip())
                for name in names:
                    self.assertTrue(name.startswith("thaicode/"), f"Unexpected root: {name}")
                    self.assertTrue(name.endswith(".py"), f"Non-py file in bundle: {name}")
                    self.assertNotIn("__pycache__", name)
                    self.assertNotIn("tests/", name)
                self.assertIn("thaicode/_compat.py", names)
                self.assertIn("thaicode/_win_console.py", names)
                self.assertIn("thaicode/_win_sandbox.py", names)
                self.assertIn("thaicode/_win_fs.py", names)
                self.assertIn("thaicode/web_bridge.py", names)
                self.assertIn("thaicode/stdlib/mod_baht.py", names)

            # Verify committed web/dist/thaicode.zip exists and matches fresh build entries
            # (compare uncompressed payloads so cross-OS zlib/DEFLATE differences do not flake CI)
            self.assertTrue(DIST_ZIP_PATH.is_file(), "web/dist/thaicode.zip is missing")
            with zipfile.ZipFile(DIST_ZIP_PATH, "r") as z_dist, zipfile.ZipFile(zip1, "r") as z_fresh:
                self.assertEqual(
                    z_dist.namelist(),
                    z_fresh.namelist(),
                    "web/dist/thaicode.zip file list is stale — re-run python scripts/build_web_bundle.py",
                )
                for entry_name in z_dist.namelist():
                    self.assertEqual(
                        z_dist.read(entry_name),
                        z_fresh.read(entry_name),
                        f"web/dist/thaicode.zip entry stale ({entry_name}) — re-run python scripts/build_web_bundle.py",
                    )

            # Extract bundle to isolated dir and execute thaicode.web_bridge in clean subprocess
            extract_dir = Path(tmpdir) / "extracted"
            ws_dir = Path(tmpdir) / "ws"
            with zipfile.ZipFile(zip1, "r") as zf:
                zf.extractall(extract_dir)

            code = (
                "import json, sys; "
                f"sys.path.insert(0, {str(extract_dir)!r}); "
                "from thaicode.web_bridge import run_web_source; "
                f"print(run_web_source('แสดง(\"จากซิปสำเร็จ\")', workspace_dir={str(ws_dir)!r}))"
            )
            proc = subprocess.run(
                [sys.executable, "-I", "-B", "-X", "utf8", "-c", code],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            )
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["stdout"], "จากซิปสำเร็จ\n")

    def test_serve_web_local_headers_and_mime_types(self) -> None:
        server_mod = _load_script_module(SCRIPTS_DIR / "serve_web_local.py", "serve_web_local")

        # 1. Default require-corp COOP/COEP mode (v1.0.1+) + self-hosted WOFF2 MIME
        server = server_mod.create_server(
            host="127.0.0.1",
            port=0,
            directory=WEB_DIR,
            quiet=True,
        )
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/index.html", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Cross-Origin-Opener-Policy"), "same-origin")
                self.assertEqual(resp.headers.get("Cross-Origin-Embedder-Policy"), "require-corp")
                self.assertEqual(resp.headers.get("Cross-Origin-Resource-Policy"), "same-origin")
                self.assertIn("text/html", resp.headers.get("Content-Type", ""))

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/pyodide-worker.js", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("javascript", resp.headers.get("Content-Type", ""))

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/fonts/noto-sans-thai-looped-thai-400-normal.woff2",
                timeout=5,
            ) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Content-Type"), "font/woff2")
                self.assertEqual(resp.headers.get("Cross-Origin-Resource-Policy"), "same-origin")
                self.assertEqual(resp.read(4), b"wOF2")

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/dist/thaicode.zip", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Content-Type"), "application/zip")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

        # 2. --coep none disables COOP/COEP headers cleanly
        server_none = server_mod.create_server(
            host="127.0.0.1",
            port=0,
            directory=WEB_DIR,
            coep_mode="none",
            quiet=True,
        )
        port_none = server_none.server_address[1]
        thread_none = threading.Thread(target=server_none.serve_forever, daemon=True)
        thread_none.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port_none}/index.html", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIsNone(resp.headers.get("Cross-Origin-Opener-Policy"))
                self.assertIsNone(resp.headers.get("Cross-Origin-Embedder-Policy"))
        finally:
            server_none.shutdown()
            server_none.server_close()
            thread_none.join(timeout=2)


class TestWebExamplesAndStaticAssets(unittest.TestCase):
    """Run Examples 1–5 live through web_bridge and verify static asset contracts."""

    def test_examples_1_to_5_execute_successfully_and_example_6_is_infinite_loop(self) -> None:
        examples = _parse_web_examples(WEB_DIR / "examples.js")
        self.assertEqual(len(examples), 6, "Expected 5+1 examples in web/examples.js")

        for idx, example in enumerate(examples[:5], start=1):
            with self.subTest(example=example["id"]):
                self.assertTrue(example["expectSuccess"])
                with tempfile.TemporaryDirectory() as tmpdir:
                    res = json.loads(
                        run_web_source(
                            example["code"],
                            filename=f"{example['id']}.thc",
                            workspace_dir=tmpdir,
                        )
                    )
                    self.assertTrue(
                        res["ok"],
                        f"Example {idx} ({example['id']}) failed: {res['stderr']}",
                    )
                    self.assertEqual(res["exit_code"], EXIT_OK)
                    self.assertEqual(res["diagnostics"], [])
                    self.assertTrue(res["stdout"].strip(), f"Example {idx} produced empty stdout")

                    if idx == 5:
                        ws_paths = {item["path"] for item in res["workspace_files"]}
                        self.assertIn("ผลลัพธ์/ใบเสร็จ.json", ws_paths)
                        self.assertIn("ผลลัพธ์/สรุปย่อ.txt", ws_paths)

        # Example 6: infinite loop Watchdog test case (do NOT execute unboundedly)
        ex6 = examples[5]
        self.assertFalse(ex6["expectSuccess"])
        self.assertIn("ขณะที่ จริง", ex6["code"])

    def test_web_static_assets_integrity_and_security_invariants(self) -> None:
        required_files = [
            "index.html",
            "styles.css",
            "app.js",
            "pyodide-worker.js",
            "examples.js",
            "_headers",
        ]
        for rel in required_files:
            path = WEB_DIR / rel
            self.assertTrue(path.is_file(), f"Missing web asset: {rel}")
            raw = path.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"Unexpected UTF-8 BOM in {rel}")
            raw.decode("utf-8")  # Strict UTF-8 check

        index_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script type="module" src="./app.js">', index_html)
        self.assertIn("v2.1.1", index_html)
        self.assertIn('id="share-code-btn"', index_html)
        # v1.0.1: Zero external Google Fonts CDN calls (self-hosted WOFF2 only)
        self.assertNotIn("fonts.googleapis.com", index_html)
        self.assertNotIn("fonts.gstatic.com", index_html)

        expected_fonts = [
            "noto-sans-thai-looped-thai-400-normal.woff2",
            "noto-sans-thai-looped-latin-400-normal.woff2",
            "noto-sans-thai-looped-thai-600-normal.woff2",
            "noto-sans-thai-looped-latin-600-normal.woff2",
            "noto-sans-thai-looped-thai-700-normal.woff2",
            "noto-sans-thai-looped-latin-700-normal.woff2",
            "noto-sans-mono-latin-400-normal.woff2",
            "noto-sans-mono-latin-600-normal.woff2",
        ]
        for font_name in expected_fonts:
            fpath = WEB_DIR / "fonts" / font_name
            self.assertTrue(fpath.is_file(), f"Missing self-hosted font: {font_name}")
            self.assertEqual(fpath.read_bytes()[:4], b"wOF2", f"Invalid WOFF2 magic: {font_name}")
        ofl_path = WEB_DIR / "fonts" / "OFL.txt"
        self.assertTrue(ofl_path.is_file(), "Missing web/fonts/OFL.txt")
        self.assertIn("SIL OPEN FONT LICENSE", ofl_path.read_text(encoding="utf-8"))

        styles_css = (WEB_DIR / "styles.css").read_text(encoding="utf-8")
        self.assertIn("@font-face", styles_css)
        self.assertIn("./fonts/noto-sans-thai-looped-thai-400-normal.woff2", styles_css)
        self.assertIn("./fonts/noto-sans-mono-latin-400-normal.woff2", styles_css)
        self.assertIn("Noto Sans Mono", styles_css)
        self.assertIn("Noto Sans Thai Looped", styles_css)
        self.assertIn("Sarabun", styles_css)
        self.assertIn("@media", styles_css)

        worker_js = (WEB_DIR / "pyodide-worker.js").read_text(encoding="utf-8")
        worker_code = "\n".join(
            line for line in worker_js.splitlines() if not line.lstrip().startswith("//")
        )
        self.assertIn("pyodide/v314.0.8/full/pyodide.mjs", worker_code)
        self.assertNotIn("importScripts", worker_code)
        self.assertIn("self.thc_source", worker_code)
        self.assertIn("from js import thc_source", worker_code)
        self.assertIn("setInterruptBuffer", worker_code)

        app_js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        app_code = "\n".join(
            line for line in app_js.splitlines() if not line.lstrip().startswith("//")
        )
        self.assertIn('type: "module"', app_code)
        self.assertNotIn("innerHTML", app_code)
        self.assertIn("createTextNode", app_code)
        self.assertIn('createElement("mark")', app_code)
        self.assertIn("Array.from", app_code)
        self.assertIn("crossOriginIsolated", app_code)
        self.assertIn("WATCHDOG_TIMEOUT_MS = 5000", app_code)
        self.assertIn("SOFT_INTERRUPT_GRACE_MS = 400", app_code)
        self.assertIn("worker.terminate()", app_code)
        self.assertIn("loadCodeFromUrlHash", app_code)
        self.assertIn("encodeCodeToBase64Url", app_code)
        self.assertIn("decodeBase64UrlToCode", app_code)
        self.assertIn("MAX_DEEPLINK_ENCODED_CHARS = MAX_DEEPLINK_CHARS * 4", app_code)
        self.assertIn("BASE64URL_RE = /^[A-Za-z0-9_-]+$/", app_code)

        headers_txt = (WEB_DIR / "_headers").read_text(encoding="utf-8")
        self.assertIn("Cross-Origin-Opener-Policy: same-origin", headers_txt)
        self.assertIn("Cross-Origin-Embedder-Policy: require-corp", headers_txt)
        self.assertIn("Cross-Origin-Resource-Policy: same-origin", headers_txt)


if __name__ == "__main__":
    unittest.main()
