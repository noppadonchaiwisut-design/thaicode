"""Comprehensive unittest suite for ThaiCode v0.3 Stage 1 (Lexer & Diagnostics)."""

from __future__ import annotations

import unittest

from thaicode import (
    EXIT_INTERNAL_ERROR,
    EXIT_OK,
    EXIT_RUNTIME_ERROR,
    EXIT_SYNTAX_ERROR,
    KEYWORDS,
    LangError,
    LexicalError,
    SourceSpan,
    TokenType,
    char_display_width,
    expand_tabs_visual,
    tokenize,
)
from thaicode.diagnostics import (
    LangImportError,
    ResolveError,
    make_e101,
    make_e205,
    make_e251,
    make_e252,
    make_e253,
    make_e254,
    make_e255,
    make_e305,
    make_e306,
    make_e307,
    make_e401,
    make_e402,
    make_e403,
    make_e404,
    make_e405,
    make_e406,
    make_e407,
)


class TestTextWidth(unittest.TestCase):
    """Tests for visual display width and Thai combining-mark tab expansion."""

    def test_thai_mn_marks_with_combining_class_zero_have_width_zero(self) -> None:
        # All 9 Thai Mn characters that have unicodedata.combining(ch) == 0
        zero_cc_thai_mn = [
            "\u0e31",  # ั
            "\u0e34",  # ิ
            "\u0e35",  # ี
            "\u0e36",  # ึ
            "\u0e37",  # ื
            "\u0e47",  # ็
            "\u0e4c",  # ์
            "\u0e4d",  # ํ
            "\u0e4e",  # ๎
        ]
        for ch in zero_cc_thai_mn:
            with self.subTest(char=repr(ch), codepoint=f"U+{ord(ch):04X}"):
                self.assertEqual(char_display_width(ch), 0)

    def test_thai_base_sara_am_and_wide_chars(self) -> None:
        cases = [
            ("ก", 1),
            ("เ", 1),
            ("\u0e33", 1),  # ำ (SARA AM is Lo, visual width 1)
            ("ๆ", 1),
            ("\u0e48", 0),  # ่ (Mn)
            ("\u0e38", 0),  # ุ (Mn)
            ("\u200b", 0),  # ZWSP (Cf)
            ("\u202e", 0),  # RLO (Cf)
            ("中", 2),      # East Asian Wide (W)
            ("Ａ", 2),      # East Asian Fullwidth (F)
        ]
        for ch, expected in cases:
            with self.subTest(char=repr(ch), expected=expected):
                self.assertEqual(char_display_width(ch), expected)

    def test_expand_tabs_visual_aligns_after_thai_combining_marks(self) -> None:
        # "ถ้า" has 3 code points (ถ, ้, า) but visual width 2 -> tab adds 2 spaces to reach col 5
        self.assertEqual(expand_tabs_visual("ถ้า\tค่า == * 1", tab_width=4), "ถ้า  ค่า == * 1")
        # str.expandtabs(4) would wrongly add only 1 space because len("ถ้า") == 3
        self.assertNotEqual("ถ้า\tค่า == * 1".expandtabs(4), "ถ้า  ค่า == * 1")


class TestKeywordsAndOperators(unittest.TestCase):
    """Tests for all 21 locked keywords, Maximal Munch, operators, and delimiters."""

    def test_all_21_keywords(self) -> None:
        expected_keywords = [
            ("ให้", TokenType.LET, None),
            ("ถ้า", TokenType.IF, None),
            ("หรือถ้า", TokenType.ELIF, None),
            ("ไม่งั้น", TokenType.ELSE, None),
            ("จบ", TokenType.END, None),
            ("ขณะที่", TokenType.WHILE, None),
            ("สำหรับ", TokenType.FOR, None),
            ("ถึง", TokenType.TO, None),
            ("หยุด", TokenType.BREAK, None),
            ("ข้าม", TokenType.CONTINUE, None),
            ("นิยาม", TokenType.FUNC, None),
            ("คืนค่า", TokenType.RETURN, None),
            ("และ", TokenType.AND, None),
            ("หรือ", TokenType.OR, None),
            ("ไม่", TokenType.NOT, None),
            ("จริง", TokenType.TRUE, True),
            ("เท็จ", TokenType.FALSE, False),
            ("ว่าง", TokenType.NIL, None),
            ("นำเข้า", TokenType.IMPORT, None),
            ("จาก", TokenType.FROM, None),
            ("เป็น", TokenType.AS, None),
        ]
        self.assertEqual(len(KEYWORDS), 21)
        self.assertEqual(len(expected_keywords), 21)

        for word, expected_type, expected_literal in expected_keywords:
            with self.subTest(keyword=word):
                tokens = tokenize(word)
                self.assertEqual([t.type for t in tokens], [expected_type, TokenType.EOF])
                self.assertEqual(tokens[0].lexeme, word)
                self.assertEqual(tokens[0].literal, expected_literal)

    def test_v01_deprecated_keywords_are_plain_identifiers_in_v02(self) -> None:
        for legacy_word in ("ฟังก์ชัน", "มิฉะนั้น"):
            with self.subTest(legacy_word=legacy_word):
                tokens = tokenize(legacy_word)
                self.assertEqual([t.type for t in tokens], [TokenType.IDENT, TokenType.EOF])
                self.assertEqual(tokens[0].lexeme, legacy_word)

    def test_maximal_munch_keyword_prefixes_are_identifiers(self) -> None:
        words = [
            "ให้ค่า",
            "ถ้าหาก",
            "หรือถ้าไม่",
            "จบงาน",
            "จริงใจ",
            "ค่าว่าง",
            "นำเข้าข้อมูล",
            "จากนั้น",
            "เป็นจริง",
        ]
        for word in words:
            with self.subTest(ident=word):
                tokens = tokenize(word)
                self.assertEqual([t.type for t in tokens], [TokenType.IDENT, TokenType.EOF])
                self.assertEqual(tokens[0].lexeme, word)

    def test_all_operators_and_delimiters(self) -> None:
        source = "** == != <= >= + - * / % = < > ( ) [ ] { } : , ."
        tokens = tokenize(source)
        expected = [
            TokenType.STAR_STAR,
            TokenType.EQ,
            TokenType.NEQ,
            TokenType.LTE,
            TokenType.GTE,
            TokenType.PLUS,
            TokenType.MINUS,
            TokenType.STAR,
            TokenType.SLASH,
            TokenType.PERCENT,
            TokenType.ASSIGN,
            TokenType.LT,
            TokenType.GT,
            TokenType.LPAREN,
            TokenType.RPAREN,
            TokenType.LBRACKET,
            TokenType.RBRACKET,
            TokenType.LBRACE,
            TokenType.RBRACE,
            TokenType.COLON,
            TokenType.COMMA,
            TokenType.DOT,
            TokenType.EOF,
        ]
        self.assertEqual([t.type for t in tokens], expected)

    def test_standalone_bang_is_e101(self) -> None:
        with self.assertRaises(LexicalError) as ctx:
            tokenize("ให้ ก = !จริง")
        self.assertEqual(ctx.exception.code, "E101")
        self.assertEqual(ctx.exception.exit_code, EXIT_SYNTAX_ERROR)


class TestValidProgramsAndLineContinuation(unittest.TestCase):
    """Tests for valid semi-international ThaiCode programs, comments, and line continuation."""

    def test_t01_valid_program_tokens(self) -> None:
        source = 'ให้ คะแนน = 10 + 5 * 2\nถ้า คะแนน == 20\nแสดง("ผ่าน")\nจบ'
        tokens = tokenize(source)
        types = [t.type for t in tokens]
        self.assertEqual(
            types,
            [
                TokenType.LET, TokenType.IDENT, TokenType.ASSIGN,
                TokenType.NUMBER, TokenType.PLUS, TokenType.NUMBER, TokenType.STAR, TokenType.NUMBER,
                TokenType.NEWLINE,
                TokenType.IF, TokenType.IDENT, TokenType.EQ, TokenType.NUMBER,
                TokenType.NEWLINE,
                TokenType.IDENT, TokenType.LPAREN, TokenType.STRING, TokenType.RPAREN,
                TokenType.NEWLINE,
                TokenType.END,
                TokenType.EOF,
            ],
        )
        self.assertEqual(tokens[1].lexeme, "คะแนน")
        self.assertEqual(tokens[16].literal, "ผ่าน")

    def test_spec_example_program_tokenizes_cleanly(self) -> None:
        source = (
            "// โปรแกรมตัวอย่าง ThaiCode v0.2: ค้นหาจำนวนเฉพาะในช่วง 1 ถึง 10\n"
            "นิยาม เป็นจำนวนเฉพาะ(เลข)\n"
            "    ถ้า เลข < 2\n"
            "        คืนค่า เท็จ\n"
            "    จบ\n"
            "    ให้ ตัวหาร = 2\n"
            "    ขณะที่ ตัวหาร * ตัวหาร <= เลข\n"
            "        ถ้า เลข % ตัวหาร == 0\n"
            "            คืนค่า เท็จ\n"
            "        จบ\n"
            "        ตัวหาร = ตัวหาร + 1\n"
            "    จบ\n"
            "    คืนค่า จริง\n"
            "จบ\n"
        )
        tokens = tokenize(source)
        self.assertEqual(tokens[0].type, TokenType.NEWLINE)
        self.assertEqual(tokens[1].type, TokenType.FUNC)
        self.assertEqual(tokens[2].lexeme, "เป็นจำนวนเฉพาะ")
        self.assertEqual(tokens[-1].type, TokenType.EOF)

    def test_comments_and_newlines(self) -> None:
        source = "ให้ ก = 1 // คอมเมนต์ท้ายบรรทัด\r\n// คอมเมนต์เต็มบรรทัด\rให้ ข = 2"
        tokens = tokenize(source)
        self.assertEqual(
            [t.type for t in tokens],
            [
                TokenType.LET, TokenType.IDENT, TokenType.ASSIGN, TokenType.NUMBER, TokenType.NEWLINE,
                TokenType.NEWLINE,
                TokenType.LET, TokenType.IDENT, TokenType.ASSIGN, TokenType.NUMBER, TokenType.EOF,
            ],
        )
        # \r\n must be counted as a single NEWLINE token
        self.assertEqual(tokens[4].lexeme, "\r\n")
        self.assertEqual(tokens[6].span.line, 3)

    def test_line_continuation_inside_parens_and_brackets(self) -> None:
        cases = [
            (
                "parens",
                "ให้ ผล = (\n  1 +\n  2\n)\n",
                [
                    TokenType.LET, TokenType.IDENT, TokenType.ASSIGN,
                    TokenType.LPAREN, TokenType.NUMBER, TokenType.PLUS, TokenType.NUMBER, TokenType.RPAREN,
                    TokenType.NEWLINE, TokenType.EOF,
                ],
            ),
            (
                "brackets",
                "ให้ รายการ = [\n  10,\n  20,\n]\n",
                [
                    TokenType.LET, TokenType.IDENT, TokenType.ASSIGN,
                    TokenType.LBRACKET, TokenType.NUMBER, TokenType.COMMA, TokenType.NUMBER, TokenType.COMMA,
                    TokenType.RBRACKET, TokenType.NEWLINE, TokenType.EOF,
                ],
            ),
            (
                "braces_dict_multiline",
                'ให้ สินค้า = {\n  "ชื่อ": "ข้าวสาร",\n  "ราคา": 220,\n}\n',
                [
                    TokenType.LET, TokenType.IDENT, TokenType.ASSIGN,
                    TokenType.LBRACE,
                    TokenType.STRING, TokenType.COLON, TokenType.STRING, TokenType.COMMA,
                    TokenType.STRING, TokenType.COLON, TokenType.NUMBER, TokenType.COMMA,
                    TokenType.RBRACE, TokenType.NEWLINE, TokenType.EOF,
                ],
            ),
            (
                "t14_multiline_call",
                "แสดง(-\nจริง)",
                [
                    TokenType.IDENT, TokenType.LPAREN, TokenType.MINUS, TokenType.TRUE, TokenType.RPAREN,
                    TokenType.EOF,
                ],
            ),
        ]
        for name, source, expected in cases:
            with self.subTest(case=name):
                tokens = tokenize(source)
                self.assertEqual([t.type for t in tokens], expected)

        # Verify line tracking stays accurate even while NEWLINE is suppressed (T14)
        t14_tokens = tokenize("แสดง(-\nจริง)")
        self.assertEqual(t14_tokens[2].span.line, 1)  # '-'
        self.assertEqual(t14_tokens[3].span.line, 2)  # 'จริง'


class TestNumbersAndThaiIdentifiers(unittest.TestCase):
    """Tests for Arabic numbers, Thai digits policy (T02), Maiyamok (T03), and E104 cases."""

    def test_valid_arabic_numbers(self) -> None:
        cases = [
            ("0", 0, int),
            ("42", 42, int),
            ("3.14", 3.14, float),
            ("0.5", 0.5, float),
        ]
        for src, expected_val, expected_type in cases:
            with self.subTest(src=src):
                tokens = tokenize(src)
                self.assertEqual(tokens[0].type, TokenType.NUMBER)
                self.assertIsInstance(tokens[0].literal, expected_type)
                self.assertEqual(tokens[0].literal, expected_val)

    def test_t02_thai_digits_allowed_in_ident_rejected_as_literal(self) -> None:
        # Part 1: Thai digit suffix in identifier -> valid
        tokens = tokenize("ให้ ตัวแปร๑ = 10 + 5\nแสดง(ตัวแปร๑)")
        self.assertEqual(tokens[1].type, TokenType.IDENT)
        self.assertEqual(tokens[1].lexeme, "ตัวแปร๑")

        # Part 2: Thai digit as number literal -> E104 ("ให้" has 3 code points, visual width 2)
        with self.assertRaises(LexicalError) as ctx:
            tokenize("ให้ ก = ๑๐")
        self.assertEqual(ctx.exception.code, "E104")
        self.assertEqual(ctx.exception.span.line, 1)
        self.assertEqual(ctx.exception.span.col, 9)
        self.assertEqual(ctx.exception.span.display_col, 8)

    def test_t03_maiyamok_identifier(self) -> None:
        tokens = tokenize("ให้ ซ้ำๆ = 3\nแสดง(ซ้ำๆ * 2)")
        self.assertEqual(tokens[1].type, TokenType.IDENT)
        self.assertEqual(tokens[1].lexeme, "ซ้ำๆ")

    def test_malformed_numbers_and_leading_digit_identifiers_raise_e104(self) -> None:
        # "ให้" has 3 code points (ใ, ห, ้) but display width 2
        cases = [
            ("t10_leading_digit_ident", "ให้ 1ตัวแปร = 5", 1, 5, 4),
            ("leading_thai_digit_ident", "ให้ ๑ตัวแปร = 5", 1, 5, 4),
            ("ascii_suffix_on_number", "ให้ x = 123abc", 1, 9, 8),
            ("thai_suffix_on_number", "ให้ x = 123ก", 1, 9, 8),
            ("double_decimal_point", "ให้ x = 12.3.4", 1, 9, 8),
            ("trailing_dot", "ให้ x = 12.", 1, 9, 8),
            ("leading_dot", "ให้ x = .5", 1, 9, 8),
        ]
        for name, src, exp_line, exp_col, exp_dcol in cases:
            with self.subTest(case=name, src=src):
                with self.assertRaises(LexicalError) as ctx:
                    tokenize(src)
                self.assertEqual(ctx.exception.code, "E104")
                self.assertEqual(ctx.exception.span.line, exp_line)
                self.assertEqual(ctx.exception.span.col, exp_col)
                self.assertEqual(ctx.exception.span.display_col, exp_dcol)

    def test_dot_operator_vs_decimal_numbers(self) -> None:
        # Standalone and attribute-access dots emit TokenType.DOT
        tokens = tokenize('คณิต.บวก(3.14, คลัง.รายการ[0])')
        self.assertEqual(
            [t.type for t in tokens],
            [
                TokenType.IDENT,
                TokenType.DOT,
                TokenType.IDENT,
                TokenType.LPAREN,
                TokenType.NUMBER,
                TokenType.COMMA,
                TokenType.IDENT,
                TokenType.DOT,
                TokenType.IDENT,
                TokenType.LBRACKET,
                TokenType.NUMBER,
                TokenType.RBRACKET,
                TokenType.RPAREN,
                TokenType.EOF,
            ],
        )
        self.assertEqual(tokens[4].literal, 3.14)

        # Dot after closing paren and standalone dot also emit DOT (Parser handles syntax)
        call_dot = tokenize("ฟ().ก")
        self.assertEqual(
            [t.type for t in call_dot],
            [
                TokenType.IDENT,
                TokenType.LPAREN,
                TokenType.RPAREN,
                TokenType.DOT,
                TokenType.IDENT,
                TokenType.EOF,
            ],
        )
        standalone_dot = tokenize("ให้ x = .")
        self.assertEqual(standalone_dot[3].type, TokenType.DOT)
        self.assertEqual(standalone_dot[3].lexeme, ".")

        # Import statement tokens
        imp_tokens = tokenize('นำเข้า "คณิต.thc" เป็น คณิต\nจาก "คณิต.thc" นำเข้า บวก, ลบ เป็น ลบเลข')
        self.assertEqual(
            [t.type for t in imp_tokens],
            [
                TokenType.IMPORT,
                TokenType.STRING,
                TokenType.AS,
                TokenType.IDENT,
                TokenType.NEWLINE,
                TokenType.FROM,
                TokenType.STRING,
                TokenType.IMPORT,
                TokenType.IDENT,
                TokenType.COMMA,
                TokenType.IDENT,
                TokenType.AS,
                TokenType.IDENT,
                TokenType.EOF,
            ],
        )


class TestUnicodeAndWTT2(unittest.TestCase):
    """Tests for NFC + WTT 2.0 Level 2 validation, BOM, ZWSP, and Trojan Source Bidi."""

    def test_valid_complex_thai_identifiers(self) -> None:
        valid_words = [
            "น้ำ",
            "ซ้ำๆ",
            "ค่าเฉลี่ย",
            "สิทธิ์",
            "พันธุ์",
            "สวัสดิ์",
            "เต็ม",
            "กษัตริย์",
            "ตัวแปร_๑๒๓",
            "_x1",
        ]
        for word in valid_words:
            with self.subTest(word=word):
                tokens = tokenize(word)
                self.assertEqual(tokens[0].type, TokenType.IDENT)
                self.assertEqual(tokens[0].lexeme, word)

    def test_t04_decomposed_sara_am_and_double_sara_e_raise_e104(self) -> None:
        cases = [
            ("t04_decomposed_sara_am", "ให้ ค\u0e4d\u0e32 = 10"),
            ("decomposed_sara_am_with_tone", "ให้ น\u0e49\u0e4d\u0e32 = 1"),
            ("decomposed_sara_am_tone_middle", "ให้ น\u0e4d\u0e49\u0e32 = 1"),
            ("double_sara_e", "ให้ \u0e40\u0e40ดง = 1"),
        ]
        for name, src in cases:
            with self.subTest(case=name):
                with self.assertRaises(LexicalError) as ctx:
                    tokenize(src)
                self.assertEqual(ctx.exception.code, "E104")

    def test_wtt2_violations_and_orphan_marks_raise_e102(self) -> None:
        cases = [
            ("t08_orphan_tone", "ให้ \u0e49า = 1"),
            ("orphan_above_vowel", "ให้ \u0e34ก = 1"),
            ("orphan_sara_am", "ให้ \u0e33 = 1"),
            ("tone_before_above_vowel", "ให้ ล\u0e48\u0e35 = 1"),
            ("tone_before_below_vowel", "ให้ ค\u0e48\u0e38 = 1"),
            ("double_above_vowel", "ให้ ก\u0e34\u0e35 = 1"),
            ("double_below_vowel", "ให้ ก\u0e38\u0e39 = 1"),
            ("double_tone", "ให้ ก\u0e48\u0e49 = 1"),
            ("sara_am_after_above_vowel", "ให้ ค\u0e34\u0e33 = 1"),
            ("sara_am_after_vowel_and_tone", "ให้ น\u0e34\u0e49\u0e33 = 1"),
            ("sara_am_after_leading_vowel", "ให้ เ\u0e33 = 1"),
            ("tone_on_leading_vowel", "ให้ เ\u0e49า = 1"),
        ]
        for name, src in cases:
            with self.subTest(case=name):
                with self.assertRaises(LexicalError) as ctx:
                    tokenize(src)
                self.assertEqual(ctx.exception.code, "E102")

    def test_utf8_bom_policy(self) -> None:
        # BOM at index 0 is silently skipped without advancing col/display_col
        tokens = tokenize("\ufeffให้ ก = 1")
        self.assertEqual(tokens[0].type, TokenType.LET)
        self.assertEqual(tokens[0].span.offset_start, 1)
        self.assertEqual(tokens[0].span.col, 1)
        self.assertEqual(tokens[0].span.display_col, 1)

        # BOM at index > 0 raises E101
        with self.assertRaises(LexicalError) as ctx:
            tokenize("ให้ \ufeffก = 1")
        self.assertEqual(ctx.exception.code, "E101")
        self.assertIn("U+FEFF", ctx.exception.message)

    def test_t07_invisible_spaces_and_bidi_controls_raise_e101(self) -> None:
        cases = [
            ("t07_zwsp_in_code", "ให้ ค่า\u200bรวม = 5", "U+200B"),
            ("nbsp", "ให้\u00a0ก = 1", "U+00A0"),
            ("line_separator_u2028", "ให้ ก = 1\u2028ให้ ข = 2", "U+2028"),
            ("paragraph_separator_u2029", "ให้ ก = 1\u2029ให้ ข = 2", "U+2029"),
            ("t22_u2028_in_comment", "// คอมเมนต์\u2028อันตราย\nให้ ก = 1", "U+2028"),
            ("t22_u2029_in_comment", "// คอมเมนต์\u2029อันตราย\nให้ ก = 1", "U+2029"),
            ("t22_u2028_in_string", 'ให้ ส = "สวัสดี\u2028โลก"', "U+2028"),
            ("t22_u2029_in_string", 'ให้ ส = "สวัสดี\u2029โลก"', "U+2029"),
            ("t22_u2028_after_backslash", 'ให้ ส = "สวัสดี\\\u2028โลก"', "U+2028"),
            ("bidi_in_code", "ให้ ก = 1 \u202e", "U+202E"),
            ("bidi_in_comment", "// ปกติ \u2066 อันตราย\nให้ ก = 1", "U+2066"),
            ("bidi_in_raw_string", 'ให้ ส = "สวัสดี\u202eโลก"', "U+202E"),
        ]
        for name, src, expected_hex in cases:
            with self.subTest(case=name, expected=expected_hex):
                with self.assertRaises(LexicalError) as ctx:
                    tokenize(src)
                self.assertEqual(ctx.exception.code, "E101")
                self.assertIn(expected_hex, ctx.exception.message)


class TestStrings(unittest.TestCase):
    """Tests for string literals, escape sequences, and E103 unclosed strings."""

    def test_valid_strings_and_escapes(self) -> None:
        cases = [
            ('"สวัสดี"', "สวัสดี"),
            ("'ไทยโค้ด'", "ไทยโค้ด"),
            (r'"a\\b\"c\'d\ne\tf\rg"', "a\\b\"c'd\ne\tf\rg"),
            (r'"\u0E01\u0E33"', "กำ"),
            (r'"\U0001F600"', "\U0001F600"),
            # Escaped Bidi via \uXXXX is visible in source, unlike raw Bidi
            (r'"\u202E"', "\u202e"),
            # Strings must NOT be NFKC-normalized (e.g., superscript ² stays ²)
            ('"x² + \u0e4d\u0e32"', "x² + \u0e4d\u0e32"),
        ]
        for src, expected in cases:
            with self.subTest(src=src):
                tokens = tokenize(src)
                self.assertEqual(tokens[0].type, TokenType.STRING)
                self.assertEqual(tokens[0].literal, expected)

    def test_t09_unclosed_string_with_crlf_and_eof(self) -> None:
        source = 'ให้ ข้อความ = "สวัสดี\r\nแสดง(ข้อความ)'
        with self.assertRaises(LexicalError) as ctx:
            tokenize(source)
        err = ctx.exception
        self.assertEqual(err.code, "E103")
        self.assertEqual(err.span.line, 1)
        # "ให้ ข้อความ = " -> display width 12, so opening '"' is at display_col=13
        self.assertEqual(err.span.display_col, 13)
        self.assertEqual(err.span.display_end_col, 14)

        rendered = err.format_for_user(source, filename="t09.thc")
        self.assertNotIn("\r", rendered)
        self.assertNotIn("Traceback", rendered)
        self.assertIn('  1 | ให้ ข้อความ = "สวัสดี', rendered)
        self.assertIn("    |             ^", rendered)

        # Unclosed single-quoted string at EOF
        with self.assertRaises(LexicalError) as eof_ctx:
            tokenize("ให้ ชื่อ = 'ยังไม่ปิด")
        self.assertEqual(eof_ctx.exception.code, "E103")
        self.assertIn("'", eof_ctx.exception.message)

    def test_invalid_string_escapes_raise_e101(self) -> None:
        cases = [
            ("unknown_escape", r'"\q"'),
            ("truncated_u4", r'"\u0E"'),
            ("non_hex_u4", r'"\u0EZZ"'),
            ("surrogate_u4", r'"\uD800"'),
            ("out_of_range_U8", r'"\U00110000"'),
        ]
        for name, src in cases:
            with self.subTest(case=name):
                with self.assertRaises(LexicalError) as ctx:
                    tokenize(src)
                self.assertEqual(ctx.exception.code, "E101")


class TestSourceSpanAndDiagnostics(unittest.TestCase):
    """Tests for T05/T06 visual column precision, caret rendering, exit codes, and internal_ctx."""

    def test_t05_combining_marks_display_col_and_caret(self) -> None:
        source = "ถ้า ค่าเฉลี่ย == * 2\nจบ"
        tokens = tokenize(source)
        star_tok = next(t for t in tokens if t.type is TokenType.STAR)
        self.assertEqual(star_tok.span.line, 1)
        self.assertEqual(star_tok.span.display_col, 14)
        self.assertEqual(star_tok.span.display_end_col, 15)

        # Verify visual caret rendering aligns at column 14 (13 spaces before '^')
        err = make_e101(char_label="'*'", codepoint_hex="U+002A", span=star_tok.span)
        rendered = err.format_for_user(source)
        self.assertIn("  1 | ถ้า ค่าเฉลี่ย == * 2", rendered)
        self.assertIn("    |              ^", rendered)

    def test_t06_mixed_tab_and_thai_marks_display_col_and_caret(self) -> None:
        source = "ถ้า\tค่า == * 1"
        tokens = tokenize(source)
        star_tok = next(t for t in tokens if t.type is TokenType.STAR)
        self.assertEqual(star_tok.span.line, 1)
        self.assertEqual(star_tok.span.display_col, 11)
        self.assertEqual(star_tok.span.display_end_col, 12)

        err = make_e101(char_label="'*'", codepoint_hex="U+002A", span=star_tok.span)
        rendered = err.format_for_user(source)
        self.assertIn("  1 | ถ้า  ค่า == * 1", rendered)
        self.assertIn("    |           ^", rendered)

    def test_exit_codes_secondary_span_and_internal_ctx(self) -> None:
        self.assertEqual((EXIT_OK, EXIT_SYNTAX_ERROR, EXIT_RUNTIME_ERROR, EXIT_INTERNAL_ERROR), (0, 65, 65, 70))

        # Verify secondary_span rendering and internal_ctx isolation
        primary = SourceSpan(0, 1, 2, 1, 2, 1, 2)
        secondary = SourceSpan(0, 3, 1, 1, 4, 1, 3)
        err = LangError(
            code="E101",
            phase="LEX",
            message="ข้อความทดสอบ",
            hint="คำแนะนำทดสอบ",
            span=primary,
            exit_code=EXIT_SYNTAX_ERROR,
            secondary_span=secondary,
            secondary_label="ตำแหน่งอ้างอิง",
            internal_ctx={"debug_key": "secret_internal_detail"},
        )
        rendered = err.format_for_user("ถ้า จริง\n!", filename="demo.thc")
        self.assertIn("บรรทัด 2 คอลัมน์ 1", rendered)
        self.assertIn("อ้างอิงตำแหน่งที่เกี่ยวข้อง (บรรทัด 1 คอลัมน์ 1)", rendered)
        self.assertIn("ตำแหน่งอ้างอิง", rendered)
        self.assertNotIn("secret_internal_detail", rendered)
        self.assertNotIn("Traceback", rendered)
        self.assertEqual(err.internal_ctx["debug_key"], "secret_internal_detail")

    def test_v02_diagnostic_factories_and_exit_codes(self) -> None:
        span = SourceSpan(0, 1, 1, 1, 2, 1, 2)
        e205 = make_e205(span=span)
        self.assertEqual((e205.phase, e205.code, e205.exit_code), ("PARSE", "E205", EXIT_SYNTAX_ERROR))

        for err, code in (
            (make_e251(span=span), "E251"),
            (make_e252(kw="หยุด", span=span), "E252"),
            (make_e253(name="ก", span=span), "E253"),
            (make_e254(name="ก", span=span), "E254"),
        ):
            self.assertIsInstance(err, ResolveError)
            self.assertEqual((err.phase, err.code, err.exit_code), ("RESOLVE", code, EXIT_SYNTAX_ERROR))

        for err, code in (
            (make_e305(index=5, length=2, target_type="รายการ", span=span), "E305"),
            (make_e306(key_repr='"ชื่อ"', span=span), "E306"),
            (make_e307(span=span), "E307"),
        ):
            self.assertEqual((err.phase, err.code, err.exit_code), ("RUNTIME", code, EXIT_RUNTIME_ERROR))

    def test_v03_diagnostic_factories_and_exit_codes(self) -> None:
        span = SourceSpan(0, 1, 1, 1, 2, 1, 2)
        e255 = make_e255(span=span)
        self.assertIsInstance(e255, ResolveError)
        self.assertEqual((e255.phase, e255.code, e255.exit_code), ("RESOLVE", "E255", EXIT_SYNTAX_ERROR))

        import_errors = (
            (make_e401(specifier="หาย.thc", span=span), "E401"),
            (make_e402(specifier="../ลับ.thc", reason_th="ออกนอกโฟลเดอร์หลัก", span=span), "E402"),
            (make_e403(cycle_chain="ก.thc -> ข.thc -> ก.thc", span=span), "E403"),
            (make_e404(specifier="เก่า.thc", span=span), "E404"),
            (make_e405(specifier="วน.thc", reason_th="Symlink Loop", span=span), "E405"),
            (make_e406(specifier="ลับ.env", span=span), "E406"),
            (make_e407(name="_ลับ", reason_th="เป็นสมาชิกส่วนตัว", span=span), "E407"),
        )
        for err, code in import_errors:
            with self.subTest(code=code):
                self.assertIsInstance(err, LangImportError)
                self.assertIsInstance(err, LangError)
                self.assertEqual((err.phase, err.code, err.exit_code), ("IMPORT", code, EXIT_RUNTIME_ERROR))


if __name__ == "__main__":
    unittest.main()
