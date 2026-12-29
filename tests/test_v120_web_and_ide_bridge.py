"""Tests for ThaiCode v1.2.0 M7: Live Docs Runner, Pyodide Bridge (fmt/test) & IDE TestController."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from thaicode.diagnostics import EXIT_OK
from thaicode.web_bridge import format_web_source_json, run_web_tests_json

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
EXT_SRC = REPO_ROOT / "editors" / "thaicode-syntax" / "src"


class TestV120WebAndIdeBridge(unittest.TestCase):
    def test_web_bridge_format_and_eval_test_runner(self) -> None:
        raw_fmt = format_web_source_json("ให้   ก=1+2\n")
        pf = json.loads(raw_fmt)
        self.assertTrue(pf["ok"])
        self.assertEqual(pf["exit_code"], EXIT_OK)
        self.assertTrue(pf["changed"])
        self.assertEqual(pf["formatted"], "ให้ ก = 1 + 2\n")

        with tempfile.TemporaryDirectory() as tmpdir:
            raw_test = run_web_tests_json(
                'นิยาม ต()\n    ยืนยันเท่ากับ(1 + 1, 2)\nจบ\nทดสอบ("บวก", ต)\n',
                workspace_dir=tmpdir,
            )
            pt = json.loads(raw_test)
            self.assertTrue(pt["ok"])
            self.assertEqual(pt["exit_code"], EXIT_OK)
            self.assertEqual(pt["backend"], "eval")
            self.assertEqual(pt["parallel_jobs"], 1)
            self.assertFalse(pt["can_hard_kill"])
            self.assertEqual(pt["summary"]["passed"], 1)

    def test_live_docs_runner_xss_safe_and_opfs_sahpool(self) -> None:
        runner_js = (WEB_DIR / "live-docs-runner.js").read_text(encoding="utf-8")
        # Must NEVER assign .innerHTML (XSS-safe DOM invariant)
        self.assertNotIn(".innerHTML", runner_js)
        self.assertIn("createTextNode", runner_js)
        # Must support opfs-sahpool default + capacity/pause/unpause + #code= share URL
        self.assertIn("opfs-sahpool", runner_js)
        self.assertIn("addCapacity", runner_js)
        self.assertIn("pauseVfs", runner_js)
        self.assertIn("unpauseVfs", runner_js)
        self.assertIn("#code=", runner_js)

        worker_js = (WEB_DIR / "pyodide-worker.js").read_text(encoding="utf-8")
        non_comment_worker = "\n".join(
            ln for ln in worker_js.splitlines() if not ln.lstrip().startswith("//")
        )
        self.assertNotIn("importScripts", non_comment_worker)
        self.assertIn("format_web_source_json", worker_js)
        self.assertIn("run_web_tests_json", worker_js)

    def test_ide_test_controller_contracts(self) -> None:
        tc_ts = (EXT_SRC / "test_controller.ts").read_text(encoding="utf-8")
        self.assertIn("createTestController", tc_ts)
        self.assertIn("canResolveChildren = true", tc_ts)
        self.assertIn("resolveHandler", tc_ts)
        self.assertIn("StringDecoder", tc_ts)
        self.assertIn('\\r\\n', tc_ts)
        self.assertIn("expectedOutput", tc_ts)
        self.assertIn("stackTrace", tc_ts)
        self.assertIn("thaicode.test.v1", tc_ts)
        self.assertIn("shell: false", tc_ts)

        ext_ts = (EXT_SRC / "extension.ts").read_text(encoding="utf-8")
        self.assertIn("registerThaiCodeTestController", ext_ts)


if __name__ == "__main__":
    unittest.main()
