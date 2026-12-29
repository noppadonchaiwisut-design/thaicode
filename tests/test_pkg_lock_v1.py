"""M2 Parity & Offline Lockfile v1.0 Tests (Python LTS <-> Rust `tc-service::pkg`)."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from thaicode.diagnostics import LangV12Error
from thaicode.project_lock import (
    compute_canonical_tree_sha256,
    load_pkg_lockfile_v1,
    verify_pkg_lockfile_offline,
)


def _sample_lock_v1(tree_sha: str, *, build_policy: str = "none", source_kind: str = "registry", commit_id: str | None = None) -> str:
    extra = f'commit-id = "{commit_id}"\n' if commit_id is not None else ""
    return (
        'lock-version = "1.0"\n'
        'package-policy = "nfc-uts39-single-script"\n'
        'resolver = "mvs-1"\n'
        'unicode-version = "17.0.0"\n'
        "\n"
        "[registry]\n"
        'expires-at = "2027-12-31T00:00:00Z"\n'
        'id = "thaicode-static"\n'
        "meta-version = 3\n"
        'root-key-ids = ["1122334455667788"]\n'
        f'snapshot-sha256 = "{"a" * 64}"\n'
        'url = "https://pkg.thaicode.pages.dev"\n'
        "\n"
        "[[package]]\n"
        f'archive-sha256 = "{"b" * 64}"\n'
        f'build-policy = "{build_policy}"\n'
        f"{extra}"
        "depexts = []\n"
        'fingerprint = "0123456789abcdef"\n'
        'id = "@ไทย/การเงิน"\n'
        "size = 512\n"
        f'source-kind = "{source_kind}"\n'
        f'tree-sha256 = "{tree_sha}"\n'
        'version = "1.0.0"\n'
        "[package.signature]\n"
        'format = "minisign-ed-v1"\n'
        'key-id = "3132333435363738"\n'
        'minisig-b64 = "dGVzdA=="\n'
        'trusted-comment = "id=@ไทย/การเงิน version=1.0.0"\n'
    )


class TestPkgLockV1Parity(unittest.TestCase):
    def test_canonical_tree_sha256_and_offline_verify(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cas_root = root / ".thaicode-cas"
            pkg_src = root / "staging"
            pkg_src.mkdir()
            (pkg_src / "README.md").write_bytes(b"# Demo\n")
            (pkg_src / "lib.thc").write_bytes("แสดง(1)\n".encode("utf-8"))

            tree_sha = compute_canonical_tree_sha256(pkg_src)
            # Independently verify canonical manifest formula
            h_readme = hashlib.sha256(b"# Demo\n").hexdigest()
            h_lib = hashlib.sha256("แสดง(1)\n".encode("utf-8")).hexdigest()
            expected_manifest = f"{h_readme} 0 README.md\n{h_lib} 0 lib.thc\n".encode("utf-8")
            self.assertEqual(tree_sha, hashlib.sha256(expected_manifest).hexdigest())

            cas_tree = cas_root / "trees" / tree_sha
            cas_tree.mkdir(parents=True)
            (cas_tree / "README.md").write_bytes(b"# Demo\n")
            (cas_tree / "lib.thc").write_bytes("แสดง(1)\n".encode("utf-8"))

            lock_path = root / "thaicode.lock"
            lock_path.write_bytes(_sample_lock_v1(tree_sha).encode("utf-8"))
            summary = verify_pkg_lockfile_offline(lock_path, cas_root)
            self.assertTrue(summary["ok"])
            self.assertEqual(summary["verified_packages"], 1)

            # Tamper CAS file -> E808 Fail-Closed
            (cas_tree / "lib.thc").write_bytes("แสดง(2)\n".encode("utf-8"))
            with self.assertRaises(LangV12Error) as ctx:
                verify_pkg_lockfile_offline(lock_path, cas_root)
            self.assertEqual(ctx.exception.code, "E808")

    def test_fail_closed_rejections_bom_crlf_postinstall_git_branch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p = root / "thaicode.lock"
            valid = _sample_lock_v1("c" * 64)

            # BOM -> E800
            p.write_bytes(b"\xef\xbb\xbf" + valid.encode("utf-8"))
            with self.assertRaises(LangV12Error) as c1:
                load_pkg_lockfile_v1(p)
            self.assertEqual(c1.exception.code, "E800")

            # CRLF -> E800
            p.write_bytes(valid.replace("\n", "\r\n").encode("utf-8"))
            with self.assertRaises(LangV12Error) as c2:
                load_pkg_lockfile_v1(p)
            self.assertEqual(c2.exception.code, "E800")

            # build-policy != "none" -> E809
            p.write_bytes(_sample_lock_v1("c" * 64, build_policy="script").encode("utf-8"))
            with self.assertRaises(LangV12Error) as c3:
                load_pkg_lockfile_v1(p)
            self.assertEqual(c3.exception.code, "E809")

            # git branch instead of 40-char SHA -> E804
            p.write_bytes(_sample_lock_v1("c" * 64, source_kind="git", commit_id="main").encode("utf-8"))
            with self.assertRaises(LangV12Error) as c4:
                load_pkg_lockfile_v1(p)
            self.assertEqual(c4.exception.code, "E804")


if __name__ == "__main__":
    unittest.main()
