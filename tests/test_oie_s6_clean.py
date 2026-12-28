"""Automated verification tests for S6-CLEAN (ANEKS_05_OIE-2.md) without touching frozen test_oie_guards.py."""

from __future__ import annotations

import ast
import math
import time
import unittest
from pathlib import Path

from inventor.oie.combinators import (
    _concrete_op_count,
    _has_rich_combinator_skeleton,
    discover_higher_order_combinators,
)
from inventor.oie.contract import BitGrid, BudgetCounter, SupervisedBatchContract
from inventor.oie.ir import SkillNode, X_NODE, prim, slot_app
from inventor.oie.mdl_guard import CausalMDLGuard, compute_dag_mdl_bits
from inventor.oie.rewrite import RewriteEngine, discover_algebraic_rewrite_rules
from inventor.oie.solver import solve_oie_suite
from judges.judge_05_oie import (
    _load_oie05_bundle_strict,
    run_s0_negative_control,
    verify_full_oie05_manifest,
)
from tests.test_oie_guards import scan_all_oie_guards

REPO_ROOT = Path(__file__).resolve().parent.parent
SEARCH_PY_PATH = REPO_ROOT / "inventor" / "oie" / "search.py"

EXPR_CTOR_NAMES = frozenset(
    {
        "prim",
        "fixpoint_node",
        "carrier_map_node",
        "peel_map_node",
        "SkillNode",
    }
)


def scan_search_for_nested_literal_recipes(
    source: str,
    *,
    max_allowed_depth: int = 2,
    filename: str = "inventor/oie/search.py",
) -> list[str]:
    """AST structural guard: reject any static nested SkillNode constructor tree of depth > max_allowed_depth.

    Blocks disguised hardcoded DEV recipes (e.g. prim(..., prim(..., prim(..., X_NODE))) of depth >= 3)
    in inventor/oie/search.py regardless of helper function names.
    """
    tree = ast.parse(source, filename=filename)
    violations: list[str] = []

    def _call_name(node: ast.Call) -> str | None:
        if isinstance(node.func, ast.Name):
            return node.func.id
        if isinstance(node.func, ast.Attribute):
            return node.func.attr
        return None

    def _expr_ctor_depth(node: ast.AST) -> int:
        if isinstance(node, ast.Call):
            cname = _call_name(node)
            child_depths = [_expr_ctor_depth(a) for a in node.args] + [
                _expr_ctor_depth(kw.value) for kw in node.keywords
            ]
            max_child = max(child_depths, default=0)
            if cname in EXPR_CTOR_NAMES:
                return 1 + max_child
            return max_child
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            return max((_expr_ctor_depth(e) for e in node.elts), default=0)
        return 0

    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # Also track single-assignment variable chains inside the function body
            var_depths: dict[str, int] = {}
            for stmt in ast.walk(fn):
                if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                    vname = stmt.targets[0].id
                    d = _expr_ctor_depth(stmt.value)
                    if d > max_allowed_depth:
                        violations.append(
                            f"{filename}:{stmt.lineno} ({fn.name}): nested static recipe depth {d} > {max_allowed_depth}"
                        )
                    var_depths[vname] = max(var_depths.get(vname, 0), d)
                elif isinstance(stmt, ast.Call) and _call_name(stmt) in EXPR_CTOR_NAMES:
                    d = _expr_ctor_depth(stmt)
                    if d > max_allowed_depth:
                        violations.append(
                            f"{filename}:{stmt.lineno} ({fn.name}): nested constructor depth {d} > {max_allowed_depth}"
                        )
    return violations


class TestOieS6Clean(unittest.TestCase):
    def test_01_structural_ast_guard_blocks_depth3_recipes_in_search_py(self) -> None:
        src = SEARCH_PY_PATH.read_text(encoding="utf-8")
        violations = scan_search_for_nested_literal_recipes(src, max_allowed_depth=2)
        self.assertEqual(violations, [], f"Disallowed static recipes in search.py: {violations}")

        # Synthetic self-test: depth-3 hardcoded recipe MUST be caught
        bad_src = (
            "def _fake_helper(x):\n"
            "    return prim('a', (), prim('b', (), prim('c', (), x)))\n"
        )
        caught = scan_search_for_nested_literal_recipes(bad_src, max_allowed_depth=2, filename="bad.py")
        self.assertTrue(len(caught) >= 1, "Structural AST guard failed to catch depth-3 recipe")

    def test_02_non_degenerate_ontogenesis_and_honest_dag_mdl(self) -> None:
        # Degenerate wrappers C(x)=x or C(f)=f(x) must never pass skeleton check
        self.assertFalse(_has_rich_combinator_skeleton(X_NODE))
        self.assertFalse(_has_rich_combinator_skeleton(slot_app(0, X_NODE)))
        self.assertEqual(_concrete_op_count(slot_app(0, X_NODE)), 0)

        # Two programs from the SAME task origin must NOT yield a combinator (requires >= 2 distinct tasks)
        p1 = prim(
            "mask_overlay",
            (0,),
            prim("frame_mirror_row", (), prim("shift_step", (0, 1, 0), X_NODE)),
            prim("frame_mirror_col", (), prim("recolor_one", (1, 2), X_NODE)),
        )
        p2 = prim(
            "mask_overlay",
            (0,),
            prim("frame_mirror_row", (), prim("shift_step", (1, 0, 0), X_NODE)),
            prim("frame_mirror_col", (), prim("recolor_one", (3, 4), X_NODE)),
        )
        same_task = discover_higher_order_combinators([p1, p2], task_origins=[7, 7])
        self.assertEqual(same_task, [], "Single-task programs must not produce a combinator")

        # Programs from >= 2 distinct tasks yield non-degenerate combinators with positive MDL gain
        distinct = discover_higher_order_combinators([p1, p2], task_origins=[1, 2])
        self.assertGreaterEqual(len(distinct), 1)
        for comb in distinct:
            self.assertGreaterEqual(comb.support_count, 2)
            self.assertGreater(comb.mdl_gain_bits, 0.0)
            self.assertGreaterEqual(_concrete_op_count(comb.template), 1)

        # Honest DAG-MDL bitwise accounting: unique primitive pays full cost; reuse pays ceil(log2(dag_nc+1))
        shared = prim("shift_step", (0, 1, 0), X_NODE)
        reused_dag = prim("mask_overlay", (0,), shared, shared)
        # Unique nodes: reused_dag (4.2 + 2.0 = 6.2), shared (4.2 + 6.0 = 10.2), X_NODE (1.0) => dag_nc = 3
        # Pointer cost = ceil(log2(3 + 1)) = 2.0 bits for the second reference to `shared`
        expected_bits = (4.2 + 2.0) + (4.2 + 6.0) + 1.0 + float(math.ceil(math.log2(3 + 1)))
        self.assertAlmostEqual(compute_dag_mdl_bits(reused_dag), expected_bits, places=6)

        # Verify S0.3 constructive tabular memorizer is still strictly rejected by CausalMDLGuard
        bundle = _load_oie05_bundle_strict(allow_exam_access=False)
        nc = run_s0_negative_control(bundle["POOL05_TRAIN_100"])
        self.assertTrue(nc["passed"])
        self.assertTrue(nc["constructive_memorizer_rejected"])
        self.assertGreaterEqual(nc["mdl_rejected_exact"], 1)

    def test_03_workers_1_vs_workers_4_bit_for_bit_parity(self) -> None:
        def _mk(fn) -> SupervisedBatchContract:
            ins = [
                BitGrid.from_rows([[1, 0, 2], [0, 3, 0], [4, 0, 0]]),
                BitGrid.from_rows([[0, 2, 1], [3, 0, 0], [0, 4, 2]]),
            ]
            return SupervisedBatchContract(ins, [fn(g) for g in ins])

        mr = lambda g: BitGrid.from_rows(list(reversed(g.to_rows())))
        mc = lambda g: BitGrid.from_rows([list(reversed(r)) for r in g.to_rows()])
        tr = lambda g: BitGrid.from_rows([list(col) for col in zip(*g.to_rows())])
        rot180 = lambda g: mr(mc(g))
        rot90 = lambda g: mr(tr(g))
        rc15 = lambda g: BitGrid.from_rows([[5 if v == 1 else v for v in r] for r in g.to_rows()])

        pool = [_mk(mr), _mk(mc), _mk(tr), _mk(rot180), _mk(rot90), _mk(rc15)]
        targets = [_mk(rot180), _mk(rot90), _mk(mr)]

        r1 = solve_oie_suite("OIE_Core_Full", pool, targets, seed=51, workers=1)
        r4 = solve_oie_suite("OIE_Core_Full", pool, targets, seed=51, workers=4)

        self.assertEqual(r1["diagnostics"]["workers_requested"], 1)
        self.assertEqual(r4["diagnostics"]["workers_requested"], 4)
        for key in (
            "phase1_solved_count",
            "invented_combinators_count",
            "higher_order_combinators_count",
            "combinator_templates",
            "combinator_support_counts",
            "combinator_mdl_gains",
            "combinator_reuse_rate_on_solved",
            "archive_size",
            "algebraic_rewrite_rules_count",
            "phase2_rewrite_steps",
            "phase1_ops_used",
        ):
            self.assertEqual(r1["diagnostics"][key], r4["diagnostics"][key], f"Mismatch on diagnostics[{key!r}]")

        self.assertEqual(set(r1["predictions"].keys()), set(r4["predictions"].keys()))
        for k in sorted(r1["predictions"]):
            p1, p4 = r1["predictions"][k], r4["predictions"][k]
            self.assertEqual(
                p1["program"].canonical_key if p1["program"] else None,
                p4["program"].canonical_key if p4["program"] else None,
            )
            self.assertEqual(p1["ops_used"], p4["ops_used"])
            self.assertEqual(p1["used_invented_combinator"], p4["used_invented_combinator"])
            self.assertEqual(p1["rewrite_steps"], p4["rewrite_steps"])
            self.assertEqual(p1["train_solved"], p4["train_solved"])

    def test_04_memoized_rewrite_engine_equivalence_and_speedup(self) -> None:
        engine, _ = discover_algebraic_rewrite_rules(seed=51, budget=BudgetCounter(200_000), num_probes=72)
        self.assertGreaterEqual(len(engine.rules), 10)

        # Build a chain of depth-8 expressions with redundant D_4 & mask subtrees
        ops = [
            ("frame_mirror_row", ()),
            ("frame_mirror_col", ()),
            ("frame_transpose", ()),
            ("keep_color", (1,)),
            ("recolor_one", (1, 2)),
            ("swap_colors", (1, 2)),
        ]
        exprs: list[SkillNode] = [X_NODE]
        cur = X_NODE
        for depth in range(1, 7):
            next_level: list[SkillNode] = []
            for base in exprs[-min(len(exprs), 18):]:
                for op_n, par in ops:
                    next_level.append(prim(op_n, par, base))
            exprs.extend(next_level[:40])
            cur = prim("frame_mirror_row", (), prim("frame_mirror_col", (), cur))
            exprs.append(cur)

        # Reference uncached run (clearing memo before every call)
        ref_engine = RewriteEngine(list(engine.rules))
        t0 = time.perf_counter()
        ref_outputs: list[SkillNode] = []
        for _ in range(3):
            for e in exprs:
                ref_engine.clear_cache()
                ref_outputs.append(ref_engine.rewrite(e))
        t_uncached = time.perf_counter() - t0

        # Memoized run
        memo_engine = RewriteEngine(list(engine.rules))
        t1 = time.perf_counter()
        memo_outputs: list[SkillNode] = []
        for _ in range(3):
            for e in exprs:
                memo_outputs.append(memo_engine.rewrite(e))
        t_memo = time.perf_counter() - t1

        self.assertEqual(memo_outputs, ref_outputs, "Memoized RewriteEngine diverged from uncached reference")
        self.assertLess(
            t_memo,
            t_uncached,
            f"Expected memoized rewrite ({t_memo:.4f}s) to be faster than uncached ({t_uncached:.4f}s)",
        )

    def test_05_frozen_zone_and_all_oie_guards_clean(self) -> None:
        ok, errs = verify_full_oie05_manifest()
        self.assertTrue(ok, f"Frozen manifest broken: {errs}")
        self.assertEqual(scan_all_oie_guards(), [])


if __name__ == "__main__":
    unittest.main()
