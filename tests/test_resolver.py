"""Unit tests for Stage 3 (Static Lexical Resolver Pass & Environment hops) of ThaiCode v0.3."""

from __future__ import annotations

import unittest

from thaicode import (
    EXIT_SYNTAX_ERROR,
    AssignStmt,
    CallExpr,
    Environment,
    ExprStmt,
    ForStmt,
    FuncDecl,
    IdentifierExpr,
    IfStmt,
    IndexExpr,
    ReturnStmt,
    SourceSpan,
    parse_source,
)
from thaicode.ast_nodes import GetAttrExpr, IndexAssignStmt, LetStmt
from thaicode.diagnostics import ResolveError
from thaicode.resolver import resolve, resolve_collecting


class TestStaticResolverDistances(unittest.TestCase):
    """Verify exact lexical hop distances matching Evaluator frame allocation 1-to-1."""

    def test_show_a_closure_resolves_outer_global_not_later_local(self) -> None:
        src = "\n".join(
            [
                'ให้ ก = "โลก"',
                "ถ้า จริง",
                "    นิยาม แสดงก()",
                "        แสดง(ก)",
                "    จบ",
                "    แสดงก()",
                '    ให้ ก = "ในบล็อก"',
                "    แสดงก()",
                "จบ",
            ]
        )
        prog = parse_source(src)
        locals_map = resolve(prog)

        if_stmt = prog.statements[1]
        assert isinstance(if_stmt, IfStmt)
        fn_decl = if_stmt.then_body[0]
        assert isinstance(fn_decl, FuncDecl)
        call_show = fn_decl.body[0]
        assert isinstance(call_show, ExprStmt)
        assert isinstance(call_show.expr, CallExpr)
        ref_a_in_fn = call_show.expr.args[0]
        assert isinstance(ref_a_in_fn, IdentifierExpr)

        # "ก" inside แสดงก() must NOT be in locals_map -> resolves directly to global_env.
        self.assertNotIn(ref_a_in_fn, locals_map)

        # Both calls to แสดงก() inside the IfStmt block resolve at distance 0.
        first_call = if_stmt.then_body[1]
        second_call = if_stmt.then_body[3]
        assert isinstance(first_call, ExprStmt) and isinstance(first_call.expr, CallExpr)
        assert isinstance(second_call, ExprStmt) and isinstance(second_call.expr, CallExpr)
        self.assertEqual(locals_map[first_call.expr.callee], 0)
        self.assertEqual(locals_map[second_call.expr.callee], 0)

    def test_for_stmt_matches_two_environment_frames(self) -> None:
        src = "\n".join(
            [
                "นิยาม ทดสอบ()",
                "    ให้ นอก = 10",
                "    สำหรับ i = 1 ถึง 3",
                "        ให้ ใน = นอก + i",
                "        แสดง(ใน)",
                "    จบ",
                "จบ",
            ]
        )
        prog = parse_source(src)
        locals_map = resolve(prog)

        fn = prog.statements[0]
        assert isinstance(fn, FuncDecl)
        for_stmt = fn.body[1]
        assert isinstance(for_stmt, ForStmt)
        let_in = for_stmt.body[0]
        from thaicode.ast_nodes import BinaryExpr, LetStmt

        assert isinstance(let_in, LetStmt)
        assert isinstance(let_in.value, BinaryExpr)
        ref_outer = let_in.value.left
        ref_i = let_in.value.right
        assert isinstance(ref_outer, IdentifierExpr)
        assert isinstance(ref_i, IdentifierExpr)

        # From body_env: i is in loop_env (distance 1), นอก is in call_env (distance 2).
        self.assertEqual(locals_map[ref_i], 1)
        self.assertEqual(locals_map[ref_outer], 2)

        show_in = for_stmt.body[1]
        assert isinstance(show_in, ExprStmt) and isinstance(show_in.expr, CallExpr)
        self.assertEqual(locals_map[show_in.expr.args[0]], 0)

    def test_index_assign_stmt_resolves_inner_target_not_stmt_itself(self) -> None:
        src = "\n".join(
            [
                "นิยาม สร้างตัวแก้()",
                '    ให้ ตาราง = {"ก": [1, 2]}',
                "    ให้ ดัชนี = 0",
                "    นิยาม แก้(ค่า)",
                '        ตาราง["ก"][ดัชนี] = ค่า',
                "    จบ",
                "    คืนค่า แก้",
                "จบ",
            ]
        )
        prog = parse_source(src)
        locals_map = resolve(prog)

        outer_fn = prog.statements[0]
        assert isinstance(outer_fn, FuncDecl)
        inner_fn = outer_fn.body[2]
        assert isinstance(inner_fn, FuncDecl)
        idx_assign = inner_fn.body[0]
        assert isinstance(idx_assign, IndexAssignStmt)

        # Rule 3 of Spec Section 4: IndexAssignStmt itself MUST NOT be in locals_map.
        self.assertNotIn(idx_assign, locals_map)

        # Inner IdentifierExpr for ตาราง and ดัชนี are at distance 1; ค่า (param) is at distance 0.
        assert isinstance(idx_assign.target, IndexExpr)
        assert isinstance(idx_assign.target.target, IdentifierExpr)
        assert isinstance(idx_assign.index, IdentifierExpr)
        assert isinstance(idx_assign.value, IdentifierExpr)
        self.assertEqual(locals_map[idx_assign.target.target], 1)
        self.assertEqual(locals_map[idx_assign.index], 1)
        self.assertEqual(locals_map[idx_assign.value], 0)

    def test_recursive_local_function_and_assign_stmt_distance(self) -> None:
        src = "\n".join(
            [
                "นิยาม นอก()",
                "    ให้ นับ = 0",
                "    นิยาม แฟก(น)",
                "        นับ = นับ + 1",
                "        ถ้า น <= 1",
                "            คืนค่า 1",
                "        จบ",
                "        คืนค่า น * แฟก(น - 1)",
                "    จบ",
                "    คืนค่า แฟก(4)",
                "จบ",
            ]
        )
        prog = parse_source(src)
        locals_map = resolve(prog)

        outer_fn = prog.statements[0]
        assert isinstance(outer_fn, FuncDecl)
        inner_fn = outer_fn.body[1]
        assert isinstance(inner_fn, FuncDecl)

        assign_cnt = inner_fn.body[0]
        assert isinstance(assign_cnt, AssignStmt)
        self.assertEqual(locals_map[assign_cnt], 1)

        ret_rec = inner_fn.body[2]
        assert isinstance(ret_rec, ReturnStmt)
        from thaicode.ast_nodes import BinaryExpr

        assert isinstance(ret_rec.value, BinaryExpr)
        assert isinstance(ret_rec.value.right, CallExpr)
        rec_callee = ret_rec.value.right.callee
        assert isinstance(rec_callee, IdentifierExpr)
        # Local recursive function name was declared/defined in outer_fn scope -> distance 1.
        self.assertEqual(locals_map[rec_callee], 1)

    def test_getattr_resolves_only_receiver_not_member_name(self) -> None:
        src = "\n".join(
            [
                "นิยาม ทดสอบ(โมดูล)",
                "    ให้ พาย = โมดูล.พาย",
                "    คืนค่า พาย",
                "จบ",
            ]
        )
        prog = parse_source(src)
        locals_map = resolve(prog)

        fn = prog.statements[0]
        assert isinstance(fn, FuncDecl)
        let_pi = fn.body[0]
        assert isinstance(let_pi, LetStmt)
        ga = let_pi.value
        assert isinstance(ga, GetAttrExpr)
        assert isinstance(ga.obj, IdentifierExpr)
        # Receiver "โมดูล" resolves to param at distance 0; GetAttrExpr itself is not in locals_map,
        # and member name "พาย" does NOT trigger E253 even though LetStmt declares "พาย".
        self.assertEqual(locals_map[ga.obj], 0)
        self.assertNotIn(ga, locals_map)


class TestStaticResolverErrors(unittest.TestCase):
    """Verify E251–E254 static error detection and error accumulation (exit code 65)."""

    def test_e251_return_outside_function(self) -> None:
        with self.assertRaises(ResolveError) as ctx:
            resolve(parse_source("คืนค่า 42"))
        err = ctx.exception
        self.assertEqual((err.phase, err.code, err.exit_code), ("RESOLVE", "E251", EXIT_SYNTAX_ERROR))

    def test_e252_break_continue_outside_loop_and_nested_function_in_loop(self) -> None:
        cases = [
            ("top_level_break", "หยุด"),
            ("top_level_continue", "ข้าม"),
            ("break_in_fn_inside_while", "ขณะที่ จริง\n    นิยาม ก()\n        หยุด\n    จบ\nจบ"),
            ("continue_in_fn_inside_for", "สำหรับ i = 1 ถึง 3\n    นิยาม ก()\n        ข้าม\n    จบ\nจบ"),
        ]
        for label, src in cases:
            with self.subTest(case=label):
                with self.assertRaises(ResolveError) as ctx:
                    resolve(parse_source(src))
                err = ctx.exception
                self.assertEqual((err.phase, err.code, err.exit_code), ("RESOLVE", "E252", EXIT_SYNTAX_ERROR))

    def test_e253_read_local_in_own_initializer(self) -> None:
        src = "ให้ ก = 10\nถ้า จริง\n    ให้ ก = ก\nจบ"
        with self.assertRaises(ResolveError) as ctx:
            resolve(parse_source(src))
        err = ctx.exception
        self.assertEqual((err.phase, err.code, err.exit_code), ("RESOLVE", "E253", EXIT_SYNTAX_ERROR))
        self.assertIsNotNone(err.secondary_span)

    def test_e254_duplicate_local_variable_and_duplicate_params(self) -> None:
        cases = [
            ("dup_in_if_block", "ถ้า จริง\n    ให้ ก = 1\n    ให้ ก = 2\nจบ"),
            ("dup_func_params", "นิยาม ฟ(x, x)\n    คืนค่า x\nจบ"),
            ("let_shadows_param_same_scope", "นิยาม ฟ(x)\n    ให้ x = 2\nจบ"),
        ]
        for label, src in cases:
            with self.subTest(case=label):
                with self.assertRaises(ResolveError) as ctx:
                    resolve(parse_source(src))
                err = ctx.exception
                self.assertEqual((err.phase, err.code, err.exit_code), ("RESOLVE", "E254", EXIT_SYNTAX_ERROR))
                self.assertIsNotNone(err.secondary_span)

    def test_resolver_collects_all_errors_in_single_pass(self) -> None:
        src = "\n".join(
            [
                "คืนค่า 1",
                "หยุด",
                "ถ้า จริง",
                '    นำเข้า "ก.thc" เป็น ก',
                "    ให้ ก = ก",
                "    ให้ ข = 1",
                "    ให้ ข = 2",
                "จบ",
            ]
        )
        _, errors = resolve_collecting(parse_source(src))
        self.assertEqual([e.code for e in errors], ["E251", "E252", "E255", "E253", "E254"])

    def test_e255_import_outside_top_level(self) -> None:
        cases = [
            ("import_in_func", 'นิยาม ฟ()\n    นำเข้า "ก.thc" เป็น ก\nจบ'),
            ("from_import_in_func", 'นิยาม ฟ()\n    จาก "ก.thc" นำเข้า บวก\nจบ'),
            ("import_in_if", 'ถ้า จริง\n    นำเข้า "ก.thc" เป็น ก\nจบ'),
            ("from_import_in_else", 'ถ้า เท็จ\n    แสดง(1)\nไม่งั้น\n    จาก "ก.thc" นำเข้า บวก\nจบ'),
            ("import_in_while", 'ขณะที่ เท็จ\n    นำเข้า "ก.thc" เป็น ก\nจบ'),
            ("import_in_for", 'สำหรับ i = 1 ถึง 2\n    นำเข้า "ก.thc" เป็น ก\nจบ'),
        ]
        for label, src in cases:
            with self.subTest(case=label):
                with self.assertRaises(ResolveError) as ctx:
                    resolve(parse_source(src))
                err = ctx.exception
                self.assertEqual(
                    (err.phase, err.code, err.exit_code),
                    ("RESOLVE", "E255", EXIT_SYNTAX_ERROR),
                )

    def test_e254_duplicate_names_in_from_import_stmt(self) -> None:
        cases = [
            ("dup_via_alias", 'จาก "ก.thc" นำเข้า บวก, ลบ เป็น บวก'),
            ("dup_same_name", 'จาก "ก.thc" นำเข้า บวก, บวก'),
            ("dup_both_aliases", 'จาก "ก.thc" นำเข้า ก เป็น ซ้ำ, ข เป็น ซ้ำ'),
        ]
        for label, src in cases:
            with self.subTest(case=label):
                with self.assertRaises(ResolveError) as ctx:
                    resolve(parse_source(src))
                err = ctx.exception
                self.assertEqual(
                    (err.phase, err.code, err.exit_code),
                    ("RESOLVE", "E254", EXIT_SYNTAX_ERROR),
                )
                self.assertIsNotNone(err.secondary_span)

    def test_top_level_imports_allowed_by_resolver(self) -> None:
        src = "\n".join(
            [
                'นำเข้า "คณิต.thc" เป็น คณิต',
                'จาก "คณิต.thc" นำเข้า บวก, ลบ เป็น ลบเลข',
                "แสดง(คณิต.พาย, บวก(1, 2), ลบเลข(5, 2))",
            ]
        )
        _, errors = resolve_collecting(parse_source(src))
        self.assertEqual(errors, [])

    def test_global_scope_not_rejected_for_e253_or_e254_by_resolver(self) -> None:
        # Global declarations remain dynamically managed (for REPL allow_redefine & script runtime check).
        _, errors = resolve_collecting(parse_source("ให้ ก = 1\nให้ ก = 2"))
        self.assertEqual(errors, [])


class TestEnvironmentAncestorHops(unittest.TestCase):
    """Verify Environment.ancestor / get_at / assign_at iterative hop operations."""

    def test_ancestor_get_at_and_assign_at(self) -> None:
        span = SourceSpan(0, 1, 1, 1, 2, 1, 2)
        env0 = Environment()
        env0.define("ก", "โลก", span=span)
        env1 = Environment(enclosing=env0)
        env1.define("ก", "ชั้น1", span=span)
        env2 = Environment(enclosing=env1)
        env2.define("ข", 42, span=span)

        self.assertIs(env2.ancestor(0), env2)
        self.assertIs(env2.ancestor(1), env1)
        self.assertIs(env2.ancestor(2), env0)
        self.assertEqual(env2.get_at(0, "ข", span=span), 42)
        self.assertEqual(env2.get_at(1, "ก", span=span), "ชั้น1")
        self.assertEqual(env2.get_at(2, "ก", span=span), "โลก")

        env2.assign_at(1, "ก", "แก้แล้ว", span=span)
        self.assertEqual(env1.values["ก"], "แก้แล้ว")
        self.assertEqual(env0.values["ก"], "โลก")


if __name__ == "__main__":
    unittest.main()
