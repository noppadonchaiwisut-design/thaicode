"""Automated Zero-Dependency verification for ThaiCode v0.5.0 TextMate syntax extension."""

from __future__ import annotations

import io
import json
import re
import unicodedata
import unittest
from pathlib import Path
from typing import Any

from thaicode.builtins import create_default_builtins
from thaicode.lexer import tokenize
from thaicode.runner import Runner
from thaicode.tokens import KEYWORDS

REPO_ROOT = Path(__file__).resolve().parent.parent
EXT_ROOT = REPO_ROOT / "editors" / "thaicode-syntax"
PACKAGE_JSON_PATH = EXT_ROOT / "package.json"
LANG_CONFIG_PATH = EXT_ROOT / "language-configuration.json"
GRAMMAR_PATH = EXT_ROOT / "syntaxes" / "thaicode.tmLanguage.json"
QA_EDGE_CASES_PATH = EXT_ROOT / "qa" / "edge_cases.thc"
SPEC_V05_PATH = REPO_ROOT / "docs" / "specs" / "02-thaicode-ide-syntax-spec-v0.5.md"

LEGACY_REMOVED_KEYWORDS: tuple[str, ...] = (
    "ฟังก์ชัน",
    "มิฉะนั้น",
    "ทำซ้ำ",
    "แสดงผล",
    "รับค่า",
)

# Exact Unicode 14+ Thai script code points (excluding U+0E3F BAHT SIGN which has Script=Common)
_THAI_SCRIPT_CLASS = "\u0e01-\u0e3a\u0e40-\u0e5b"
# Thai combining marks (all 16 Mn marks in Thai block) plus combining diacritical marks for Python re simulation
_THAI_MN_CLASS = "\u0e31\u0e34-\u0e3a\u0e47-\u0e4e\u0300-\u036f"


def _load_json_strict(path: Path) -> Any:
    """Read UTF-8 (without BOM) JSON and fail if any object has duplicate keys."""
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise AssertionError(f"File must not contain UTF-8 BOM: {path}")
    text = raw.decode("utf-8")

    def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise AssertionError(f"Duplicate JSON key {key!r} in {path}")
            result[key] = value
        return result

    return json.loads(text, object_pairs_hook=_no_duplicate_keys)


def _iter_regex_fields(obj: Any, path: str = "") -> list[tuple[str, str]]:
    """Collect all (json_path, pattern_str) pairs for match/begin/end in a TextMate grammar."""
    found: list[tuple[str, str]] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            child_path = f"{path}.{key}" if path else key
            if key in ("match", "begin", "end") and isinstance(value, str):
                found.append((child_path, value))
            else:
                found.extend(_iter_regex_fields(value, child_path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.extend(_iter_regex_fields(item, f"{path}[{idx}]"))
    return found


def _iter_includes(obj: Any) -> list[str]:
    """Collect all repository #include names referenced in a TextMate grammar."""
    includes: list[str] = []
    if isinstance(obj, dict):
        inc = obj.get("include")
        if isinstance(inc, str) and inc.startswith("#"):
            includes.append(inc[1:])
        for value in obj.values():
            includes.extend(_iter_includes(value))
    elif isinstance(obj, list):
        for item in obj:
            includes.extend(_iter_includes(item))
    return includes


def _extract_non_capturing_alternatives(pattern: str) -> list[str]:
    """Extract the word list from Strategy S6 `(?:w1|w2|...)` alternation."""
    m = re.search(r"\(\?:([^)]+)\)", pattern)
    if not m:
        raise AssertionError(f"Expected non-capturing alternation '(?:...)' in {pattern!r}")
    return m.group(1).split("|")


def _oniguruma_to_python_re(pattern: str) -> re.Pattern[str]:
    """Translate Oniguruma Strategy S6 classes (\\p{Thai}, \\p{Mn}) into Python stdlib regex."""
    translated = pattern.replace(r"\p{Thai}", _THAI_SCRIPT_CLASS).replace(
        r"\p{Mn}", _THAI_MN_CLASS
    )
    return re.compile(translated)


class TestThaiCodeIdeSyntaxExtension(unittest.TestCase):
    """Verify v0.5.0 TextMate grammar, manifest, language config, and QA edge cases."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.package_json = _load_json_strict(PACKAGE_JSON_PATH)
        cls.lang_config = _load_json_strict(LANG_CONFIG_PATH)
        cls.grammar = _load_json_strict(GRAMMAR_PATH)

    def test_required_files_exist_utf8_no_bom(self) -> None:
        required_files = (
            SPEC_V05_PATH,
            PACKAGE_JSON_PATH,
            LANG_CONFIG_PATH,
            GRAMMAR_PATH,
            QA_EDGE_CASES_PATH,
        )
        for file_path in required_files:
            with self.subTest(file=str(file_path)):
                self.assertTrue(file_path.is_file(), f"Missing file: {file_path}")
                raw = file_path.read_bytes()
                self.assertFalse(
                    raw.startswith(b"\xef\xbb\xbf"),
                    f"Unexpected UTF-8 BOM in {file_path}",
                )
                raw.decode("utf-8")

    def test_package_json_manifest_v102(self) -> None:
        pkg = self.package_json
        self.assertEqual(pkg["name"], "thaicode-syntax")
        self.assertEqual(pkg["version"], "2.1.1")
        self.assertEqual(pkg["license"], "MIT OR Apache-2.0")
        self.assertEqual(pkg["main"], "./dist/extension.js")
        self.assertEqual(pkg["engines"]["vscode"], "^1.90.0")

        untrusted = pkg["capabilities"]["untrustedWorkspaces"]
        self.assertEqual(untrusted["supported"], "limited")
        self.assertIn("thaicode.executablePath", untrusted["restrictedConfigurations"])
        self.assertIn("thaicode.diagnostics.docsBaseUrl", untrusted["restrictedConfigurations"])

        contributes = pkg["contributes"]
        cfg_props = contributes["configuration"]["properties"]
        for key in (
            "thaicode.executablePath",
            "thaicode.diagnostics.enabled",
            "thaicode.diagnostics.timeoutSeconds",
            "thaicode.diagnostics.docsBaseUrl",
        ):
            self.assertIn(key, cfg_props)

        languages = contributes["languages"]
        self.assertEqual(len(languages), 1)
        lang = languages[0]
        self.assertEqual(lang["id"], "thaicode")
        self.assertIn(".thc", lang["extensions"])
        config_rel = lang["configuration"]
        self.assertEqual(config_rel, "./language-configuration.json")
        self.assertTrue((EXT_ROOT / config_rel).is_file())

        grammars = contributes["grammars"]
        self.assertEqual(len(grammars), 1)
        gram = grammars[0]
        self.assertEqual(gram["language"], "thaicode")
        self.assertEqual(gram["scopeName"], "source.thaicode")
        grammar_rel = gram["path"]
        self.assertEqual(grammar_rel, "./syntaxes/thaicode.tmLanguage.json")
        self.assertTrue((EXT_ROOT / grammar_rel).is_file())

        snippets = contributes["snippets"]
        self.assertEqual(len(snippets), 1)
        self.assertEqual(snippets[0]["language"], "thaicode")
        self.assertEqual(snippets[0]["path"], "./snippets/thaicode.json")
        self.assertTrue((EXT_ROOT / snippets[0]["path"]).is_file())

    def test_language_configuration_js_regexp_safe(self) -> None:
        cfg = self.lang_config
        self.assertEqual(cfg["comments"], {"lineComment": "//"})
        self.assertEqual(cfg["brackets"], [["{", "}"], ["[", "]"], ["(", ")"]])

        open_pairs = {pair["open"]: pair["close"] for pair in cfg["autoClosingPairs"]}
        for opener, closer in (("{", "}"), ("[", "]"), ("(", ")"), ('"', '"'), ("'", "'")):
            self.assertEqual(open_pairs.get(opener), closer)

        js_patterns = (
            cfg["wordPattern"],
            cfg["indentationRules"]["increaseIndentPattern"],
            cfg["indentationRules"]["decreaseIndentPattern"],
        )
        for pat in js_patterns:
            self.assertNotIn(r"\b", pat)
            self.assertNotIn(r"\p{", pat)
            # Decode JS \uXXXX escapes and confirm regex compiles cleanly
            py_pat = re.sub(
                r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), pat
            )
            re.compile(py_pat)

    def test_keywords_exact_sync_with_tokens_py_and_longest_first(self) -> None:
        keyword_rules = self.grammar["repository"]["keywords"]["patterns"]
        extracted: list[str] = []

        for rule in keyword_rules:
            pat = rule["match"]
            self.assertIn(r"(?<![\p{Thai}\p{Mn}A-Za-z0-9_])", pat)
            self.assertIn(r"(?![\p{Thai}\p{Mn}A-Za-z0-9_])", pat)
            words = _extract_non_capturing_alternatives(pat)
            # Longest-first invariant within each alternation
            lengths = [len(w) for w in words]
            self.assertEqual(
                lengths,
                sorted(lengths, reverse=True),
                f"Keywords not sorted longest-first in {rule['name']}: {words}",
            )
            for w in words:
                self.assertEqual(
                    w, unicodedata.normalize("NFC", w), f"Keyword not NFC: {w!r}"
                )
            extracted.extend(words)

        self.assertEqual(
            len(extracted),
            len(set(extracted)),
            f"Duplicate keywords found in grammar: {extracted}",
        )
        self.assertEqual(len(extracted), 21)
        self.assertEqual(set(extracted), set(KEYWORDS.keys()))

        # Verify critical prefix pairs inside control flow group
        control_words = _extract_non_capturing_alternatives(keyword_rules[0]["match"])
        self.assertLess(control_words.index("หรือถ้า"), control_words.index("ถ้า"))

    def test_builtins_exact_sync_with_registry_and_context_guards(self) -> None:
        builtin_rules = self.grammar["repository"]["builtins"]["patterns"]
        self.assertEqual(len(builtin_rules), 1)
        rule = builtin_rules[0]
        self.assertEqual(rule["name"], "support.function.builtin.thaicode")
        pat = rule["match"]

        # Must reject preceding '.' and require following '('
        self.assertIn(r"(?<![\p{Thai}\p{Mn}A-Za-z0-9_.])", pat)
        self.assertIn(r"(?=[ \t]*\()", pat)

        words = _extract_non_capturing_alternatives(pat)
        lengths = [len(w) for w in words]
        self.assertEqual(
            lengths,
            sorted(lengths, reverse=True),
            f"Builtins not sorted longest-first: {words}",
        )
        for w in words:
            self.assertEqual(
                w, unicodedata.normalize("NFC", w), f"Builtin not NFC: {w!r}"
            )

        expected_builtins = set(create_default_builtins().names())
        self.assertEqual(len(words), 16)
        self.assertEqual(len(words), len(set(words)))
        self.assertEqual(set(words), expected_builtins)

        # Prefix-sensitive ordering check
        self.assertLess(words.index("ตรวจชนิด"), words.index("ชนิด"))
        self.assertLess(words.index("รายการคีย์"), words.index("มีคีย์"))
        self.assertLess(words.index("รายการคีย์"), words.index("ลบคีย์"))

    def test_grammar_forbidden_constructs_and_repository_integrity(self) -> None:
        self.assertEqual(self.grammar["scopeName"], "source.thaicode")

        # Every #include exists and every repository entry is reachable
        repo_keys = set(self.grammar["repository"].keys())
        referenced = set(_iter_includes(self.grammar))
        self.assertEqual(
            referenced,
            repo_keys,
            f"Repository mismatch: missing={referenced - repo_keys}, unused={repo_keys - referenced}",
        )

        # Inspect every regex pattern in the grammar
        regex_fields = _iter_regex_fields(self.grammar)
        self.assertGreater(len(regex_fields), 15)
        for json_path, pat in regex_fields:
            with self.subTest(path=json_path):
                self.assertNotIn(r"\b", pat, f"Forbidden \\b in {json_path}")
                self.assertNotIn("&&", pat, f"Forbidden && in {json_path}")
                self.assertNotIn("||", pat, f"Forbidden || in {json_path}")
                for legacy in LEGACY_REMOVED_KEYWORDS:
                    self.assertNotIn(
                        legacy, pat, f"Legacy keyword {legacy!r} in {json_path}"
                    )
                if "string-escapes" not in json_path:
                    self.assertNotRegex(
                        pat,
                        r"\\u[0-9a-fA-F]{4}",
                        f"Invalid Oniguruma \\uXXXX escape in {json_path}",
                    )
                # Ensure simulated Oniguruma -> Python regex compiles cleanly
                _oniguruma_to_python_re(pat)

        # Operators: ** before *, comparison before assignment
        op_rules = self.grammar["repository"]["operators"]["patterns"]
        arith_pat = next(
            r["match"]
            for r in op_rules
            if r["name"] == "keyword.operator.arithmetic.thaicode"
        )
        self.assertLess(arith_pat.index(r"\*\*"), arith_pat.index("*"))
        op_names = [r["name"] for r in op_rules]
        self.assertLess(
            op_names.index("keyword.operator.comparison.thaicode"),
            op_names.index("keyword.operator.assignment.thaicode"),
        )

    def test_strategy_s6_matching_behavior_and_atomic_identifiers(self) -> None:
        kw_regexes = [
            _oniguruma_to_python_re(r["match"])
            for r in self.grammar["repository"]["keywords"]["patterns"]
        ]
        builtin_re = _oniguruma_to_python_re(
            self.grammar["repository"]["builtins"]["patterns"][0]["match"]
        )
        func_decl_re = _oniguruma_to_python_re(
            self.grammar["repository"]["function-declaration"]["patterns"][0]["match"]
        )
        ident_re = _oniguruma_to_python_re(
            self.grammar["repository"]["identifiers"]["patterns"][0]["match"]
        )
        esc_valid_re = _oniguruma_to_python_re(
            self.grammar["repository"]["string-escapes"]["patterns"][0]["match"]
        )

        # 1. Exact keyword matches vs embedded keyword false positives
        for kw in KEYWORDS:
            self.assertTrue(
                any(rx.fullmatch(kw) for rx in kw_regexes),
                f"Keyword {kw!r} did not match any keyword rule",
            )

        embedded_non_keywords = (
            "ผู้ให้",
            "ถ้าหาก",
            "หรือถ้าไม่",
            "ไม่งั้นนะ",
            "คำนิยาม",
            "นิยามใหม่",
            "จบงาน",
            "ไม่จริง",
            "ถ้า_1",
            "ฟังก์ชัน",
            "มิฉะนั้น",
            "ทำซ้ำ",
        )
        for word in embedded_non_keywords:
            with self.subTest(word=word):
                self.assertFalse(
                    any(rx.search(word) for rx in kw_regexes),
                    f"False keyword match inside identifier {word!r}",
                )
                m = ident_re.fullmatch(word)
                self.assertIsNotNone(m, f"Identifier {word!r} not matched atomically")

        # 2. Atomic identifiers with Mn marks, SARA AM (U+0E33), and Thai digits
        thai_cluster_idents = (
            "น้ำแข็ง",
            "ก้ำกึ่ง",
            "สิทธิ์_พันธุ์",
            "ข้อมูล๑",
            "ปู่น้ำตาล๒๕๖๙",
            "กำไรสุทธิ๑",
        )
        for ident in thai_cluster_idents:
            with self.subTest(ident=ident):
                m = ident_re.fullmatch(ident)
                self.assertIsNotNone(
                    m, f"Thai cluster identifier {ident!r} split or unmatched"
                )

        # 3. Function declaration captures `นิยาม` and function name atomically
        m_decl = func_decl_re.search("นิยาม กำไรสุทธิ๑(ต้นทุน, ราคาขาย)")
        self.assertIsNotNone(m_decl)
        assert m_decl is not None
        self.assertEqual(m_decl.group(1), "นิยาม")
        self.assertEqual(m_decl.group(3), "กำไรสุทธิ๑")
        self.assertIsNone(func_decl_re.search("ให้ คำนิยาม = 10"))

        # 4. Builtin context guards: only before '(' and never after '.'
        self.assertIsNotNone(builtin_re.search("แสดง(123)"))
        self.assertIsNotNone(builtin_re.search("แสดง (123)"))
        self.assertIsNotNone(builtin_re.search("ตรวจชนิด(x, 'ตัวเลข')"))
        self.assertIsNone(builtin_re.search("เงิน.แสดง(123)"))
        self.assertIsNone(builtin_re.search("เงิน.ขนาด(x)"))
        self.assertIsNone(builtin_re.search("แสดงผล(123)"))
        self.assertIsNone(builtin_re.search("การแสดง(123)"))
        self.assertIsNone(builtin_re.search("ให้ ขนาด = 99"))
        self.assertIsNone(builtin_re.search("ให้ ชนิด = 'ข้อความ'"))

        # 5. String escapes align with lexer.py
        for valid_esc in (r"\\", r"\"", r"\'", r"\n", r"\t", r"\r", r"\u0E01", r"\U00000E02"):
            self.assertIsNotNone(esc_valid_re.fullmatch(valid_esc), valid_esc)
        self.assertIsNone(esc_valid_re.fullmatch(r"\q"))
        self.assertIsNone(esc_valid_re.fullmatch(r"\u0E0"))

    def test_qa_edge_cases_thc_covers_all_tokens_and_runs_cleanly(self) -> None:
        source = QA_EDGE_CASES_PATH.read_text(encoding="utf-8")

        # Must cover all 21 keywords and all 16 builtins in real code
        tokens = tokenize(source, filename=str(QA_EDGE_CASES_PATH))
        lexemes = {tok.lexeme for tok in tokens}
        for kw in KEYWORDS:
            self.assertIn(kw, lexemes, f"Keyword {kw!r} missing from edge_cases.thc")
        for fn_name in create_default_builtins().names():
            self.assertIn(
                fn_name, lexemes, f"Builtin {fn_name!r} missing from edge_cases.thc"
            )

        # Must execute cleanly end-to-end with Runner (exit 0)
        out = io.StringIO()
        err = io.StringIO()
        runner = Runner(stdout=out, stderr=err)
        exit_code = runner.run_file(QA_EDGE_CASES_PATH)
        self.assertEqual(exit_code, 0, f"edge_cases.thc failed: {err.getvalue()}")
        self.assertIn("QA_OK", out.getvalue())

    def test_v100_diagnostics_bridge_nls_and_docs_site_invariants(self) -> None:
        # 1. Localization files exist, valid UTF-8 No-BOM JSON, matching keys
        nls_en = _load_json_strict(EXT_ROOT / "package.nls.json")
        nls_th = _load_json_strict(EXT_ROOT / "package.nls.th.json")
        self.assertEqual(set(nls_en.keys()), set(nls_th.keys()))
        self.assertGreaterEqual(len(nls_en), 6)

        # 2. Required TS bridge & packaging files exist without node_modules
        self.assertFalse((EXT_ROOT / "node_modules").exists())
        for rel in ("tsconfig.json", ".vscodeignore", "src/utf16_mapper.ts", "src/extension.ts", "README.md"):
            p = EXT_ROOT / rel
            self.assertTrue(p.is_file(), f"Missing IDE bridge file: {rel}")
            raw = p.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"Unexpected BOM in {rel}")
            raw.decode("utf-8")

        ext_ts = (EXT_ROOT / "src" / "extension.ts").read_text(encoding="utf-8")
        self.assertIn("shell: false", ext_ts)
        self.assertNotIn("shell: true", ext_ts)
        self.assertNotIn("exec(", ext_ts)
        self.assertIn("AbortController", ext_ts)
        self.assertIn("vscode.workspace.isTrusted", ext_ts)
        self.assertIn("resolveThcExecutable(doc.uri)", ext_ts)
        self.assertIn("doc.version !== startVersion", ext_ts)
        self.assertIn("doc.isClosed", ext_ts)
        self.assertIn('stdio: ["pipe", "pipe", "ignore"]', ext_ts)
        self.assertIn('"-",', ext_ts)
        self.assertIn("MAX_STDIN_BYTES", ext_ts)
        self.assertIn('child.stdin.on("error"', ext_ts)
        self.assertIn('child.stdin.end(sourceText, "utf-8")', ext_ts)
        self.assertIn('doc.uri.scheme === "untitled"', ext_ts)
        self.assertIn("onDidChangeTextDocument", ext_ts)
        self.assertIn("secondary_span", ext_ts)
        self.assertIn("DiagnosticRelatedInformation", ext_ts)
        self.assertIn('NoDefaultCurrentDirectoryInExePath: "1"', ext_ts)
        self.assertIn("onDidChangeConfiguration", ext_ts)
        self.assertIn("onDidGrantWorkspaceTrust", ext_ts)
        self.assertIn("codePointColToUtf16Offset", ext_ts)
        self.assertIn("expandZeroWidthSpanForThai", ext_ts)
        self.assertIn("buildErrorDocUrl", ext_ts)
        self.assertIn("sanitizeDocsBaseUrl", ext_ts)
        self.assertIn("Math.max(0.5, Math.min(30", ext_ts)
        self.assertIn("clampedEndLine", ext_ts)

        mapper_ts = (EXT_ROOT / "src" / "utf16_mapper.ts").read_text(encoding="utf-8")
        self.assertIn("sanitizeDocsBaseUrl", mapper_ts)
        self.assertIn('parsed.protocol === "https:"', mapper_ts)
        self.assertIn("codePointAt", mapper_ts)
        self.assertIn("0xffff", mapper_ts)
        self.assertIn("while (start > 0 && start < len && THAI_MN_REGEX.test(lineText[start]))", mapper_ts)
        self.assertIn("0xdc00", mapper_ts)
        self.assertIn("0xd800", mapper_ts)
        self.assertIn("THAI_MN_REGEX", mapper_ts)
        self.assertIn("@vscode/vsce", self.package_json["devDependencies"])

        # 3. Docs site Astro 5 content.config.ts, Diátaxis structure & no node_modules in sync zone
        docs_site = REPO_ROOT / "docs" / "site"
        self.assertFalse((docs_site / "node_modules").exists())
        self.assertTrue((docs_site / "src" / "content.config.ts").is_file())
        self.assertFalse((docs_site / "src" / "content" / "config.ts").exists())
        astro_cfg = (docs_site / "astro.config.mjs").read_text(encoding="utf-8")
        self.assertIn("thaicode.tmLanguage.json", astro_cfg)
        for sub in ("tutorials", "how-to", "reference", "explanation"):
            self.assertTrue(
                any((docs_site / "src" / "content" / "docs" / sub).glob("*.md")),
                f"Missing Diátaxis docs under {sub}/",
            )

    def test_v102_thai_snippets_pass_thc_check_json(self) -> None:
        from thaicode import cli_main

        snippets_path = EXT_ROOT / "snippets" / "thaicode.json"
        snippets = _load_json_strict(snippets_path)
        self.assertGreaterEqual(len(snippets), 8)

        placeholder_re = re.compile(r"\$\{\d+:([^}]*)\}")
        tabstop_re = re.compile(r"\$\d+")

        for name, entry in snippets.items():
            with self.subTest(snippet=name):
                self.assertIn("prefix", entry)
                self.assertIn("body", entry)
                raw_body = "\n".join(entry["body"]) + "\n"
                expanded = placeholder_re.sub(r"\1", raw_body)
                expanded = tabstop_re.sub("", expanded)

                out_buf = io.StringIO()
                err_buf = io.StringIO()
                rc = cli_main(
                    ["check", "--json", "--", "-"],
                    stdin=io.StringIO(expanded),
                    stdout=out_buf,
                    stderr=err_buf,
                    environ={},
                )
                self.assertEqual(rc, 0, msg=f"Snippet {name!r} failed thc check: {out_buf.getvalue()}\n{expanded}")
                payload = json.loads(out_buf.getvalue())
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["diagnostics"], [])


if __name__ == "__main__":
    unittest.main()
