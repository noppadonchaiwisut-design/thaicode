"""Unit tests for Stage 2 (Parser, AST & Parse Diagnostics E201–E205) of ThaiCode v0.3."""

from __future__ import annotations

import unittest

from thaicode import (
    EXIT_SYNTAX_ERROR,
    AssignStmt,
    BinaryExpr,
    BreakStmt,
    CallExpr,
    ContinueStmt,
    ElifBranch,
    Expr,
    ExprStmt,
    ForStmt,
    FuncDecl,
    GroupingExpr,
    IdentifierExpr,
    IfStmt,
    IndexExpr,
    LetStmt,
    ListLiteralExpr,
    LiteralExpr,
    LogicalExpr,
    ParseError,
    Parser,
    Program,
    ReturnStmt,
    SourceSpan,
    UnaryExpr,
    WhileStmt,
    merge_spans,
    parse_source,
    tokenize,
)
from thaicode.ast_nodes import (
    DictLiteralExpr,
    FromImportStmt,
    GetAttrExpr,
    ImportItem,
    ImportStmt,
    IndexAssignStmt,
)
from thaicode.parser import MAX_PARSE_DEPTH


def expr_to_sexp(expr: Expr) -> str:
    """Convert an ``Expr`` tree into a canonical S-expression for precedence checks."""
    if isinstance(expr, LiteralExpr):
        if expr.value is True:
            return "จริง"
        if expr.value is False:
            return "เท็จ"
        if expr.value is None:
            return "ว่าง"
        if isinstance(expr.value, str):
            return repr(expr.value)
        return str(expr.value)
    if isinstance(expr, IdentifierExpr):
        return expr.name
    if isinstance(expr, GroupingExpr):
        return f"(group {expr_to_sexp(expr.expr)})"
    if isinstance(expr, ListLiteralExpr):
        items = " ".join(expr_to_sexp(e) for e in expr.elements)
        return f"[list {items}]".replace("[list ]", "[list]")
    if isinstance(expr, DictLiteralExpr):
        items = " ".join(f"{expr_to_sexp(k)}:{expr_to_sexp(v)}" for k, v in expr.pairs)
        return f"{{dict {items}}}".replace("{dict }", "{dict}")
    if isinstance(expr, UnaryExpr):
        return f"({expr.op} {expr_to_sexp(expr.operand)})"
    if isinstance(expr, (BinaryExpr, LogicalExpr)):
        return f"({expr.op} {expr_to_sexp(expr.left)} {expr_to_sexp(expr.right)})"
    if isinstance(expr, CallExpr):
        args = " ".join(expr_to_sexp(a) for a in expr.args)
        return f"(call {expr_to_sexp(expr.callee)}" + (f" {args})" if args else ")")
    if isinstance(expr, IndexExpr):
        return f"(index {expr_to_sexp(expr.target)} {expr_to_sexp(expr.index)})"
    if isinstance(expr, GetAttrExpr):
        return f"(getattr {expr_to_sexp(expr.obj)} {expr.name_token.lexeme})"
    raise AssertionError(f"Unhandled expr type: {type(expr)!r}")


class TestASTProperties(unittest.TestCase):
    """Verify eq=False identity hashing, slots=True, and merge_spans invariants (v0.2 Spec 3.1)."""

    def test_ast_nodes_are_slotted_and_identity_hashed(self) -> None:
        prog = parse_source("ให้ คะแนน = 10 + 5\nแสดง(คะแนน)")
        let_stmt = prog.statements[0]
        assert isinstance(let_stmt, LetStmt)
        assert isinstance(let_stmt.value, BinaryExpr)

        for node in (prog, let_stmt, let_stmt.value, let_stmt.value.left):
            self.assertFalse(hasattr(node, "__dict__"))

        # Two distinct AST nodes with identical fields must NOT collide in dict[ASTNode, int].
        span = SourceSpan(0, 1, 1, 1, 2, 1, 2)
        id1 = IdentifierExpr(name="ก", span=span)
        id2 = IdentifierExpr(name="ก", span=span)
        self.assertNotEqual(id1, id2)
        locals_table = {id1: 0, id2: 2}
        self.assertEqual(len(locals_table), 2)
        self.assertEqual(locals_table[id1], 0)
        self.assertEqual(locals_table[id2], 2)

    def test_merge_spans_single_and_multiline(self) -> None:
        s1 = SourceSpan(0, 2, line=1, col=1, end_col=3, display_col=1, display_end_col=3)
        s2 = SourceSpan(5, 8, line=1, col=6, end_col=9, display_col=5, display_end_col=8)
        merged_same = merge_spans(s1, s2)
        self.assertEqual(
            merged_same,
            SourceSpan(0, 8, line=1, col=1, end_col=9, display_col=1, display_end_col=8),
        )

        s3 = SourceSpan(10, 14, line=2, col=1, end_col=5, display_col=1, display_end_col=4)
        merged_multi = merge_spans(s1, s3)
        self.assertEqual(merged_multi.offset_start, 0)
        self.assertEqual(merged_multi.offset_end, 14)
        self.assertEqual(merged_multi.line, 1)
        self.assertEqual(merged_multi.display_col, 1)
        self.assertEqual(merged_multi.display_end_col, 3)


class TestPrecedenceAndAssociativity(unittest.TestCase):
    """Verify all rows of Spec Section 3.1 Pratt Parser Precedence Table."""

    def _parse_expr_sexp(self, expr_src: str) -> str:
        prog = parse_source(expr_src)
        self.assertEqual(len(prog.statements), 1)
        stmt = prog.statements[0]
        self.assertIsInstance(stmt, ExprStmt)
        assert isinstance(stmt, ExprStmt)
        return expr_to_sexp(stmt.expr)

    def test_precedence_and_associativity_table(self) -> None:
        cases: list[tuple[str, str, str]] = [
            ("mul_over_add", "10 + 5 * 2", "(+ 10 (* 5 2))"),
            ("left_assoc_sub", "10 - 3 - 2", "(- (- 10 3) 2)"),
            ("left_assoc_div_mod", "20 / 4 % 3", "(% (/ 20 4) 3)"),
            ("right_assoc_power", "2 ** 3 ** 2", "(** 2 (** 3 2))"),
            ("unary_minus_vs_mul", "-a * b", "(* (- a) b)"),
            ("unary_plus_vs_add", "+a + b", "(+ (+ a) b)"),
            ("unary_minus_vs_power", "-2 ** 2", "(- (** 2 2))"),
            ("power_rhs_unary_minus", "2 ** -3", "(** 2 (- 3))"),
            ("power_rhs_unary_power", "2 ** -3 ** 2", "(** 2 (- (** 3 2)))"),
            ("not_vs_comparison", "ไม่ x > 0", "(ไม่ (> x 0))"),
            ("not_vs_and", "ไม่ จริง และ เท็จ", "(และ (ไม่ จริง) เท็จ)"),
            ("double_not", "ไม่ ไม่ จริง", "(ไม่ (ไม่ จริง))"),
            ("and_over_or", "a หรือ b และ c", "(หรือ a (และ b c))"),
            ("left_assoc_or", "a หรือ b หรือ c", "(หรือ (หรือ a b) c)"),
            ("left_assoc_and", "a และ b และ c", "(และ (และ a b) c)"),
            ("comparison_vs_and", "a < b และ b < c", "(และ (< a b) (< b c))"),
            (
                "grouped_comparison_allowed",
                "(a < b) == จริง",
                "(== (group (< a b)) จริง)",
            ),
            (
                "postfix_chain_call_index",
                "f(1)[0](2, 3)",
                "(call (index (call f 1) 0) 2 3)",
            ),
            (
                "unary_on_postfix",
                "-arr[0]",
                "(- (index arr 0))",
            ),
            (
                "list_and_call_nested",
                "แสดง([1, 2 + 3, []])",
                "(call แสดง [list 1 (+ 2 3) [list]])",
            ),
            (
                "empty_dict_literal",
                "{}",
                "{dict}",
            ),
            (
                "dict_literal_with_trailing_comma",
                '{ "ชื่อ": "ข้าวสาร", "ราคา": 220, }',
                "{dict 'ชื่อ':'ข้าวสาร' 'ราคา':220}",
            ),
            (
                "nested_dict_and_index",
                'ตาราง["แถว1"][0]',
                "(index (index ตาราง 'แถว1') 0)",
            ),
            (
                "getattr_call_chain",
                "คณิต.สร้างตัวนับ()(1)",
                "(call (call (getattr คณิต สร้างตัวนับ)) 1)",
            ),
            (
                "getattr_index_chain",
                'คลัง.ตาราง["ก"][0]',
                "(index (index (getattr คลัง ตาราง) 'ก') 0)",
            ),
            (
                "unary_on_getattr",
                "-คณิต.พาย",
                "(- (getattr คณิต พาย))",
            ),
            (
                "chained_getattr",
                "ก.ข.ค",
                "(getattr (getattr ก ข) ค)",
            ),
        ]
        for label, src, expected in cases:
            with self.subTest(case=label, src=src):
                self.assertEqual(self._parse_expr_sexp(src), expected)

    def test_non_associative_comparisons_rejected(self) -> None:
        bad_cases = [
            "a < b < c",
            "a == b == c",
            "a <= b > c",
            "1 != 2 == เท็จ",
            "ไม่ a < b == จริง",
        ]
        for src in bad_cases:
            with self.subTest(src=src):
                with self.assertRaises(ParseError) as ctx:
                    parse_source(src)
                err = ctx.exception
                self.assertEqual(err.code, "E204")
                self.assertEqual(err.exit_code, EXIT_SYNTAX_ERROR)
                self.assertIsNotNone(err.secondary_span)
                self.assertIn("เปรียบเทียบ", err.message)


class TestStatementsAndValidPrograms(unittest.TestCase):
    """Verify all 10 EBNF statements (Spec 3.2), T01–T03, T14, and example.thc (Spec 3.3)."""

    def test_empty_and_comment_only_programs(self) -> None:
        for src in ("", "\n\n\r\n", "// คอมเมนต์อย่างเดียว\n\n// อีกบรรทัด"):
            with self.subTest(src=src):
                prog = parse_source(src)
                self.assertIsInstance(prog, Program)
                self.assertEqual(prog.statements, ())

    def test_t01_t02_t03_valid_programs(self) -> None:
        # T01: Valid Program & Precedence
        p1 = parse_source('ให้ คะแนน = 10 + 5 * 2\nถ้า คะแนน == 20\nแสดง("ผ่าน")\nจบ')
        self.assertEqual(len(p1.statements), 2)
        self.assertIsInstance(p1.statements[0], LetStmt)
        self.assertIsInstance(p1.statements[1], IfStmt)
        assert isinstance(p1.statements[0], LetStmt)
        self.assertEqual(p1.statements[0].name, "คะแนน")
        self.assertEqual(expr_to_sexp(p1.statements[0].value), "(+ 10 (* 5 2))")

        # T02 (valid case): Thai digit suffix in identifier
        p2 = parse_source("ให้ ตัวแปร๑ = 10 + 5\nแสดง(ตัวแปร๑)")
        self.assertEqual(len(p2.statements), 2)
        assert isinstance(p2.statements[0], LetStmt)
        self.assertEqual(p2.statements[0].name, "ตัวแปร๑")

        # T03: Maiyamok identifier
        p3 = parse_source("ให้ ซ้ำๆ = 3\nแสดง(ซ้ำๆ * 2)")
        self.assertEqual(len(p3.statements), 2)
        assert isinstance(p3.statements[0], LetStmt)
        self.assertEqual(p3.statements[0].name, "ซ้ำๆ")

    def test_all_statement_kinds(self) -> None:
        src = "\n".join(
            [
                "นิยาม ทดสอบ(ก, ข)",
                "    ให้ ผล = ก + ข",
                "    ถ้า ผล > 10",
                "        คืนค่า ผล",
                "    หรือถ้า ผล == 10",
                "        คืนค่า 0",
                "    หรือถ้า ผล < 0",
                "        คืนค่า",
                "    ไม่งั้น",
                "        ผล = ผล + 1",
                "    จบ",
                "    ขณะที่ ผล < 5",
                "        ถ้า ผล == 2",
                "            ข้าม",
                "        จบ",
                "        ถ้า ผล == 4",
                "            หยุด",
                "        จบ",
                "        ผล = ผล + 1",
                "    จบ",
                "    สำหรับ i = 1 ถึง 3",
                "        แสดง(i)",
                "    จบ",
                "    คืนค่า ผล",
                "จบ",
                "ทดสอบ(1, 2)",
            ]
        )
        prog = parse_source(src)
        self.assertEqual(len(prog.statements), 2)
        fn = prog.statements[0]
        self.assertIsInstance(fn, FuncDecl)
        assert isinstance(fn, FuncDecl)
        self.assertEqual(fn.name, "ทดสอบ")
        self.assertEqual(fn.params, ("ก", "ข"))
        self.assertEqual(len(fn.param_spans), 2)
        self.assertEqual(len(fn.body), 5)

        let_s, if_s, while_s, for_s, ret_s = fn.body
        self.assertIsInstance(let_s, LetStmt)
        self.assertIsInstance(if_s, IfStmt)
        assert isinstance(if_s, IfStmt)
        self.assertEqual(len(if_s.elif_branches), 2)
        self.assertIsInstance(if_s.elif_branches[0], ElifBranch)
        # Bare return inside second elif branch
        bare_ret = if_s.elif_branches[1].body[0]
        self.assertIsInstance(bare_ret, ReturnStmt)
        assert isinstance(bare_ret, ReturnStmt)
        self.assertIsNone(bare_ret.value)
        assert if_s.else_body is not None
        self.assertIsInstance(if_s.else_body[0], AssignStmt)

        self.assertIsInstance(while_s, WhileStmt)
        assert isinstance(while_s, WhileStmt)
        assert isinstance(while_s.body[0], IfStmt)
        self.assertIsInstance(while_s.body[0].then_body[0], ContinueStmt)
        assert isinstance(while_s.body[1], IfStmt)
        self.assertIsInstance(while_s.body[1].then_body[0], BreakStmt)

        self.assertIsInstance(for_s, ForStmt)
        assert isinstance(for_s, ForStmt)
        self.assertEqual(for_s.var_name, "i")

        self.assertIsInstance(ret_s, ReturnStmt)
        assert isinstance(ret_s, ReturnStmt)
        self.assertIsInstance(ret_s.value, IdentifierExpr)

        call_stmt = prog.statements[1]
        self.assertIsInstance(call_stmt, ExprStmt)

    def test_spec_section_3_3_example_program(self) -> None:
        example_src = """// โปรแกรมตัวอย่าง ThaiCode v0.2: ค้นหาจำนวนเฉพาะในช่วง 1 ถึง 10
นิยาม เป็นจำนวนเฉพาะ(เลข)
    ถ้า เลข < 2
        คืนค่า เท็จ
    จบ
    ให้ ตัวหาร = 2
    ขณะที่ ตัวหาร * ตัวหาร <= เลข
        ถ้า เลข % ตัวหาร == 0
            คืนค่า เท็จ
        จบ
        ตัวหาร = ตัวหาร + 1
    จบ
    คืนค่า จริง
จบ

ให้ จำนวนที่พบ = 0
ให้ รายการ = []
สำหรับ ค่า = 1 ถึง 10
    ถ้า เป็นจำนวนเฉพาะ(ค่า) == จริง
        จำนวนที่พบ = จำนวนที่พบ + 1
        เพิ่มท้าย(รายการ, ค่า)
    จบ
จบ

แสดง("พบจำนวนเฉพาะ:", จำนวนที่พบ, "ตัว ได้แก่", รายการ)
"""
        prog = parse_source(example_src)
        self.assertEqual(len(prog.statements), 5)
        self.assertIsInstance(prog.statements[0], FuncDecl)
        self.assertIsInstance(prog.statements[1], LetStmt)
        self.assertIsInstance(prog.statements[2], LetStmt)
        self.assertIsInstance(prog.statements[3], ForStmt)
        self.assertIsInstance(prog.statements[4], ExprStmt)

    def test_t14_multiline_unary_span_line_one(self) -> None:
        # T14: แสดง(-\nจริง) -> UnaryExpr and its op_span anchor on line 1
        prog = parse_source("แสดง(-\nจริง)")
        self.assertEqual(len(prog.statements), 1)
        stmt = prog.statements[0]
        assert isinstance(stmt, ExprStmt)
        call = stmt.expr
        self.assertIsInstance(call, CallExpr)
        assert isinstance(call, CallExpr)
        self.assertEqual(len(call.args), 1)
        unary = call.args[0]
        self.assertIsInstance(unary, UnaryExpr)
        assert isinstance(unary, UnaryExpr)
        self.assertEqual(unary.op, "-")
        self.assertEqual(unary.op_span.line, 1)
        self.assertEqual(unary.span.line, 1)
        self.assertIsInstance(unary.operand, LiteralExpr)
        assert isinstance(unary.operand, LiteralExpr)
        self.assertIs(unary.operand.value, True)
        self.assertEqual(unary.operand.span.line, 2)

    def test_multiline_list_and_func_params(self) -> None:
        src = (
            "นิยาม รวม(\n"
            "    ก,\n"
            "    ข\n"
            ")\n"
            "    ให้ ชุด = [\n"
            "        ก,\n"
            "        ข\n"
            "    ]\n"
            "    คืนค่า ชุด\n"
            "จบ\n"
        )
        prog = parse_source(src)
        fn = prog.statements[0]
        assert isinstance(fn, FuncDecl)
        self.assertEqual(fn.params, ("ก", "ข"))
        let_stmt = fn.body[0]
        assert isinstance(let_stmt, LetStmt)
        self.assertIsInstance(let_stmt.value, ListLiteralExpr)

    def test_v02_dict_literal_multiline_and_index_assign_stmt(self) -> None:
        src = "\n".join(
            [
                "ให้ ตาราง = {",
                '    "แถว1": [10, 20],',
                '    "แถว2": [30, 40],',
                "}",
                "รายการ[0] = 99",
                'ตาราง["แถว1"][1] = 55',
            ]
        )
        prog = parse_source(src)
        self.assertEqual(len(prog.statements), 3)
        let_stmt = prog.statements[0]
        assert isinstance(let_stmt, LetStmt)
        self.assertIsInstance(let_stmt.value, DictLiteralExpr)
        assert isinstance(let_stmt.value, DictLiteralExpr)
        self.assertEqual(len(let_stmt.value.pairs), 2)

        idx_assign_1 = prog.statements[1]
        self.assertIsInstance(idx_assign_1, IndexAssignStmt)
        assert isinstance(idx_assign_1, IndexAssignStmt)
        self.assertIsInstance(idx_assign_1.target, IdentifierExpr)
        self.assertEqual(expr_to_sexp(idx_assign_1.index), "0")
        self.assertEqual(expr_to_sexp(idx_assign_1.value), "99")

        idx_assign_2 = prog.statements[2]
        self.assertIsInstance(idx_assign_2, IndexAssignStmt)
        assert isinstance(idx_assign_2, IndexAssignStmt)
        # Inner indexing remains IndexExpr while outermost becomes IndexAssignStmt
        self.assertIsInstance(idx_assign_2.target, IndexExpr)
        self.assertEqual(expr_to_sexp(idx_assign_2.target), "(index ตาราง 'แถว1')")
        self.assertEqual(expr_to_sexp(idx_assign_2.index), "1")
        self.assertEqual(expr_to_sexp(idx_assign_2.value), "55")

    def test_v03_import_from_import_and_getattr_ast_nodes(self) -> None:
        src = "\n".join(
            [
                'นำเข้า "คณิต.thc" เป็น คณิต',
                'จาก "คณิต.thc" นำเข้า บวก, ลบ เป็น ลบเลข',
                "แสดง(คณิต.บวก(1, 2))",
                "คลัง.รายการ[0] = 99",
            ]
        )
        prog = parse_source(src)
        self.assertEqual(len(prog.statements), 4)

        imp = prog.statements[0]
        self.assertIsInstance(imp, ImportStmt)
        assert isinstance(imp, ImportStmt)
        self.assertEqual(imp.path_token.literal, "คณิต.thc")
        self.assertEqual(imp.alias_token.lexeme, "คณิต")
        self.assertFalse(hasattr(imp, "__dict__"))

        from_imp = prog.statements[1]
        self.assertIsInstance(from_imp, FromImportStmt)
        assert isinstance(from_imp, FromImportStmt)
        self.assertEqual(from_imp.path_token.literal, "คณิต.thc")
        self.assertEqual(len(from_imp.items), 2)
        item0, item1 = from_imp.items
        self.assertIsInstance(item0, ImportItem)
        self.assertEqual(item0.name.lexeme, "บวก")
        self.assertIsNone(item0.alias)
        self.assertEqual(item1.name.lexeme, "ลบ")
        assert item1.alias is not None
        self.assertEqual(item1.alias.lexeme, "ลบเลข")
        self.assertFalse(hasattr(from_imp, "__dict__"))
        self.assertFalse(hasattr(item0, "__dict__"))

        # Identity-based hashing on GetAttrExpr (eq=False, slots=True)
        call_stmt = prog.statements[2]
        assert isinstance(call_stmt, ExprStmt)
        assert isinstance(call_stmt.expr, CallExpr)
        inner_call = call_stmt.expr.args[0]
        assert isinstance(inner_call, CallExpr)
        ga1 = inner_call.callee
        self.assertIsInstance(ga1, GetAttrExpr)
        assert isinstance(ga1, GetAttrExpr)
        self.assertFalse(hasattr(ga1, "__dict__"))
        ga2 = GetAttrExpr(
            obj=ga1.obj,
            name_token=ga1.name_token,
            dot_span=ga1.dot_span,
            span=ga1.span,
        )
        self.assertNotEqual(ga1, ga2)
        self.assertEqual(len({ga1: 1, ga2: 2}), 2)

        # Outermost IndexExpr on GetAttrExpr target still parses as IndexAssignStmt
        idx_assign = prog.statements[3]
        self.assertIsInstance(idx_assign, IndexAssignStmt)
        assert isinstance(idx_assign, IndexAssignStmt)
        self.assertIsInstance(idx_assign.target, GetAttrExpr)


class TestGoldenParseErrors(unittest.TestCase):
    """Verify Golden Tests T05, T06, T11, T12, T13, T19 and E201–E204 diagnostics."""

    def test_t05_combining_marks_and_caret_alignment(self) -> None:
        src = "ถ้า ค่าเฉลี่ย == * 2\nจบ"
        with self.assertRaises(ParseError) as ctx:
            parse_source(src)
        err = ctx.exception
        self.assertEqual(err.phase, "PARSE")
        self.assertEqual(err.code, "E204")
        self.assertEqual(err.exit_code, EXIT_SYNTAX_ERROR)
        self.assertEqual(err.span.line, 1)
        self.assertEqual(err.span.display_col, 14)
        self.assertEqual(err.span.display_end_col, 15)

        rendered = err.format_for_user(src, filename="t05.thc")
        self.assertIn("[PARSE E204]", rendered)
        # Line 1 gutter is "  1 | ", caret line is "    | " + 13 spaces + "^"
        self.assertIn("    | " + (" " * 13) + "^", rendered)

    def test_t06_mixed_tab_and_thai_marks_caret(self) -> None:
        src = "ถ้า\tค่า == * 1"
        with self.assertRaises(ParseError) as ctx:
            parse_source(src)
        err = ctx.exception
        self.assertEqual(err.phase, "PARSE")
        self.assertEqual(err.code, "E204")
        self.assertEqual(err.exit_code, EXIT_SYNTAX_ERROR)
        self.assertEqual(err.span.line, 1)
        self.assertEqual(err.span.display_col, 11)
        self.assertEqual(err.span.display_end_col, 12)

        rendered = err.format_for_user(src, filename="t06.thc")
        # Visual tab expansion: "ถ้า" (width 2) + 2 spaces -> col 5, then "ค่า == * 1"
        self.assertIn("  1 | ถ้า  ค่า == * 1", rendered)
        self.assertIn("    | " + (" " * 10) + "^", rendered)

    def test_t11_misspelled_keyword_e201(self) -> None:
        src = "ถ้ 1 == 1\nแสดง(1)\nจบ"
        with self.assertRaises(ParseError) as ctx:
            parse_source(src)
        err = ctx.exception
        self.assertEqual(err.phase, "PARSE")
        self.assertEqual(err.code, "E201")
        self.assertEqual(err.exit_code, EXIT_SYNTAX_ERROR)
        self.assertEqual(err.span.line, 1)
        self.assertEqual(err.span.display_col, 1)
        self.assertIn("ถ้", err.message)
        self.assertIn('"ถ้า"', err.hint)

    def test_more_misspelled_keywords_e201(self) -> None:
        cases: list[tuple[str, str]] = [
            ("ให x = 1", "ให้"),
            ("นิยม ทดสอบ()\nจบ", "นิยาม"),
            ("คืนคา 42", "คืนค่า"),
            ("สำรับ i = 1 ถึง 5\nจบ", "สำหรับ"),
            ("สำหรับ i = 1 ถง 5\nจบ", "ถึง"),
            ("ถ้า ก แล ข\nจบ", "และ"),
            ("ถ้า ก หรอ ข\nจบ", "หรือ"),
        ]
        for src, expected_suggestion in cases:
            with self.subTest(src=src, expected=expected_suggestion):
                with self.assertRaises(ParseError) as ctx:
                    parse_source(src)
                err = ctx.exception
                self.assertEqual(err.code, "E201")
                self.assertIn(f'"{expected_suggestion}"', err.hint)

    def test_t12_missing_block_end_e202_with_secondary_span(self) -> None:
        src = "ถ้า จริง\nแสดง(1)"
        with self.assertRaises(ParseError) as ctx:
            parse_source(src)
        err = ctx.exception
        self.assertEqual(err.phase, "PARSE")
        self.assertEqual(err.code, "E202")
        self.assertEqual(err.exit_code, EXIT_SYNTAX_ERROR)
        self.assertEqual(err.span.line, 2)
        self.assertIsNotNone(err.secondary_span)
        assert err.secondary_span is not None
        self.assertEqual(err.secondary_span.line, 1)
        self.assertEqual(err.secondary_span.display_col, 1)
        self.assertIn("บรรทัด 1", err.hint)

        rendered = err.format_for_user(src)
        self.assertIn("อ้างอิงตำแหน่งที่เกี่ยวข้อง (บรรทัด 1 คอลัมน์ 1)", rendered)

    def test_missing_closers_all_constructs_e202(self) -> None:
        cases: list[tuple[str, str, int]] = [
            ("ขณะที่ จริง\nแสดง(1)", "ขณะที่", 1),
            ("สำหรับ i = 1 ถึง 5\nแสดง(i)", "สำหรับ", 1),
            ("นิยาม ก()\nคืนค่า 1", "นิยาม", 1),
            ("ถ้า จริง", "ถ้า", 1),
            ("ให้ x = [1, 2", "[", 1),
            ("ให้ x = arr[0", "[", 1),
            ('ให้ d = {"ก": 1', "{", 1),
            ("แสดง(1, 2", "(", 1),
            ("นิยาม ก(x, y\nจบ", "(", 1),
        ]
        for src, opener_fragment, opener_line in cases:
            with self.subTest(src=src):
                with self.assertRaises(ParseError) as ctx:
                    parse_source(src)
                err = ctx.exception
                self.assertEqual(err.code, "E202")
                self.assertIsNotNone(err.secondary_span)
                assert err.secondary_span is not None
                self.assertEqual(err.secondary_span.line, opener_line)
                self.assertIn(opener_fragment, err.message)

    def test_t13_control_flow_ordering_e203(self) -> None:
        src = "ถ้า จริง\nแสดง(1)\nไม่งั้น\nแสดง(2)\nหรือถ้า จริง\nแสดง(3)\nจบ"
        tokens = tokenize(src)
        parser = Parser(tokens)
        _, errors = parser.parse_collecting()
        # Clean recovery through the misplaced branch: exactly 1 error, no fake missing-จบ
        self.assertEqual(len(errors), 1)
        err = errors[0]
        self.assertEqual(err.phase, "PARSE")
        self.assertEqual(err.code, "E203")
        self.assertEqual(err.exit_code, EXIT_SYNTAX_ERROR)
        self.assertEqual(err.span.line, 5)
        self.assertIsNotNone(err.secondary_span)
        assert err.secondary_span is not None
        self.assertEqual(err.secondary_span.line, 3)
        self.assertIn('"หรือถ้า"', err.message)
        self.assertIn('"ไม่งั้น"', err.message)

    def test_duplicate_else_and_stray_block_keywords_e203(self) -> None:
        dup_else = "ถ้า จริง\nแสดง(1)\nไม่งั้น\nแสดง(2)\nไม่งั้น\nแสดง(3)\nจบ"
        with self.assertRaises(ParseError) as ctx:
            parse_source(dup_else)
        self.assertEqual(ctx.exception.code, "E203")
        self.assertEqual(ctx.exception.span.line, 5)
        assert ctx.exception.secondary_span is not None
        self.assertEqual(ctx.exception.secondary_span.line, 3)

        for stray in ("หรือถ้า จริง\nจบ", "ไม่งั้น\nจบ", "จบ"):
            with self.subTest(stray=stray):
                with self.assertRaises(ParseError) as ctx2:
                    parse_source(stray)
                self.assertEqual(ctx2.exception.code, "E203")

    def test_t19_exception_firewall_unclosed_paren(self) -> None:
        src = "ให้ x = (1 +\nแสดง(ไม่มีตัวแปร)"
        with self.assertRaises(ParseError) as ctx:
            parse_source(src)
        err = ctx.exception
        self.assertEqual(err.phase, "PARSE")
        self.assertEqual(err.code, "E202")
        self.assertEqual(err.exit_code, EXIT_SYNTAX_ERROR)
        self.assertIsNotNone(err.secondary_span)
        assert err.secondary_span is not None
        self.assertEqual(err.secondary_span.line, 1)


class TestEdgeCasesAndPanicModeSync(unittest.TestCase):
    """Verify edge cases, assignment-in-condition hints, depth guard, and Panic-Mode Sync."""

    def test_assign_in_condition_gives_equality_hint(self) -> None:
        for src in ("ถ้า x = 1\nจบ", "ขณะที่ x = 1\nจบ", "ให้ y = (x = 1)"):
            with self.subTest(src=src):
                with self.assertRaises(ParseError) as ctx:
                    parse_source(src)
                err = ctx.exception
                self.assertEqual(err.code, "E204")
                self.assertIn("==", err.hint)

    def test_t24_invalid_lvalue_raises_e205(self) -> None:
        invalid_lvalues = [
            "ก + ข = 1",
            "(ก) = 1",
            "ฟ() = 1",
            "1 = 2",
            '{"ก": 1} = 2',
            "คณิต.พาย = 0",
            "ก.ข.ค = 1",
        ]
        for src in invalid_lvalues:
            with self.subTest(src=src):
                with self.assertRaises(ParseError) as ctx:
                    parse_source(src)
                err = ctx.exception
                self.assertEqual(err.phase, "PARSE")
                self.assertEqual(err.code, "E205")
                self.assertEqual(err.exit_code, EXIT_SYNTAX_ERROR)

    def test_v03_import_syntax_errors_wildcard_and_invalid_getattr(self) -> None:
        e202_cases = [
            ("wildcard_import", 'จาก "คณิต.thc" นำเข้า *'),
            ("missing_as_in_import", 'นำเข้า "คณิต.thc"'),
            ("missing_path_in_import", "นำเข้า คณิต เป็น ก"),
            ("missing_alias_in_import", 'นำเข้า "คณิต.thc" เป็น'),
            ("missing_path_in_from", "จาก คณิต นำเข้า บวก"),
            ("missing_import_in_from", 'จาก "คณิต.thc" บวก'),
            ("missing_item_in_from", 'จาก "คณิต.thc" นำเข้า'),
            ("trailing_comma_in_from", 'จาก "คณิต.thc" นำเข้า บวก,'),
            ("missing_alias_after_as_in_from", 'จาก "คณิต.thc" นำเข้า บวก เป็น'),
            ("getattr_missing_ident", "คณิต."),
            ("getattr_number_after_dot", "คณิต.123"),
            ("getattr_keyword_after_dot", "คณิต.ถ้า"),
        ]
        for name, src in e202_cases:
            with self.subTest(case=name, src=src):
                with self.assertRaises(ParseError) as ctx:
                    parse_source(src)
                self.assertEqual(ctx.exception.phase, "PARSE")
                self.assertIn(ctx.exception.code, ("E201", "E202"))
                self.assertEqual(ctx.exception.exit_code, EXIT_SYNTAX_ERROR)

        # Misspelled 'เป็น' in import -> E201 suggestion
        with self.assertRaises(ParseError) as ctx_as:
            parse_source('นำเข้า "คณิต.thc" เปน คณิต')
        self.assertEqual(ctx_as.exception.code, "E201")
        self.assertIn('"เป็น"', ctx_as.exception.hint)

        # Misspelled 'นำเข้า' after จาก -> E201 suggestion
        with self.assertRaises(ParseError) as ctx_imp:
            parse_source('จาก "คณิต.thc" นำเข้ บวก')
        self.assertEqual(ctx_imp.exception.code, "E201")
        self.assertIn('"นำเข้า"', ctx_imp.exception.hint)

    def test_invalid_dict_syntax_and_trailing_tokens(self) -> None:
        bad_cases = [
            'ให้ d = {"ก" 1}',
            "ให้ d = {,}",
            "ให้ x = 1 ให้ y = 2",
            "หยุด 123",
            "ข้าม 123",
            "ให้ x = [1, ]",
            "แสดง(1, )",
            "นิยาม ก(x, )\nจบ",
            "ให้ ถ้า = 1",
            "ถ้า จริง แสดง(1)\nจบ",
        ]
        for src in bad_cases:
            with self.subTest(src=src):
                with self.assertRaises(ParseError) as ctx:
                    parse_source(src)
                self.assertEqual(ctx.exception.code, "E204")
                self.assertEqual(ctx.exception.exit_code, EXIT_SYNTAX_ERROR)

    def test_recursion_depth_guard_raises_parse_error(self) -> None:
        depth = MAX_PARSE_DEPTH + 10
        deep_src = ("(" * depth) + "1" + (")" * depth)
        with self.assertRaises(ParseError) as ctx:
            parse_source(deep_src)
        err = ctx.exception
        self.assertEqual(err.code, "E204")
        self.assertIn(str(MAX_PARSE_DEPTH), err.message)

    def test_panic_mode_sync_collects_multiple_errors_without_hanging(self) -> None:
        src = "\n".join(
            [
                "ให้ ก = * 1",
                "ให้ ข = 20",
                "ถ้ ข == 20",
                "ให้ ค = 30",
                "ถ้า ค == / 2",
                "    แสดง(ค)",
                "จบ",
            ]
        )
        parser = Parser(tokenize(src))
        prog, errors = parser.parse_collecting()
        self.assertGreaterEqual(len(errors), 3)
        codes = [e.code for e in errors]
        self.assertIn("E204", codes)
        self.assertIn("E201", codes)
        # Valid statements between errors are still recovered into the AST
        let_names = [s.name for s in prog.statements if isinstance(s, LetStmt)]
        self.assertIn("ข", let_names)
        self.assertIn("ค", let_names)


if __name__ == "__main__":
    unittest.main()
