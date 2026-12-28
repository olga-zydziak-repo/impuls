"""Unit & integrity tests for Stage S1..Sn of NOGA_05_OIE_CORE (free-zone OIE-Core modules)."""

from __future__ import annotations

import ast
import json
import random
import re
import unittest
from pathlib import Path

from inventor.oie.contract import BatchState, BitGrid, BudgetCounter, SupervisedBatchContract
from inventor.oie.ir import (
    STATE_NODE,
    SkillNode,
    X_NODE,
    carrier_map_node,
    execute_skill,
    fixpoint_node,
    peel_map_node,
    prim,
    slot_app,
)
from inventor.oie.rewrite import _eval_pattern_on_batch, discover_algebraic_rewrite_rules
from inventor.oie.solver import solve_oie_suite
from judges.judge_05_oie import verify_full_oie05_manifest
from tests.test_oie_guards import scan_all_oie_guards

REPO_ROOT = Path(__file__).resolve().parent.parent
OIE_DIR = REPO_ROOT / "inventor" / "oie"
FORBIDDEN_CONTRACT_PRIVATES = frozenset(
    {
        "_target",
        "_target_diff_masks",
        "_target_grids",
        "_in_grids",
    }
)


def scan_source_for_private_contract_access(source: str, filename: str = "<mem>") -> list[str]:
    """AST guard ensuring solver/search/archive code never accesses private GoalContract fields."""
    violations: list[str] = []
    tree = ast.parse(source, filename=filename)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_CONTRACT_PRIVATES:
            violations.append(f"{filename}:{node.lineno}: forbidden private contract attribute '.{node.attr}'")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_CONTRACT_PRIVATES:
            violations.append(f"{filename}:{node.lineno}: forbidden private contract name '{node.id}'")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            for tok in FORBIDDEN_CONTRACT_PRIVATES:
                if re.search(rf"(?<![A-Za-z0-9_]){re.escape(tok)}(?![A-Za-z0-9_])", node.value):
                    violations.append(f"{filename}:{node.lineno}: forbidden private contract string '{tok}'")
    return violations


def _reference_fast_id(node: SkillNode) -> int:
    """Uncached reference FNV-1a hash matching the frozen SkillNode._fast_id specification."""
    acc = 2166136261
    for ch in node.kind:
        acc = ((acc ^ ord(ch)) * 16777619) & 0xFFFFFFFFFFFFFFFF
    for ch in node.op:
        acc = ((acc ^ ord(ch)) * 16777619) & 0xFFFFFFFFFFFFFFFF
    for p in node.params:
        for ch in str(p):
            acc = ((acc ^ ord(ch)) * 16777619) & 0xFFFFFFFFFFFFFFFF
    for a in node.args:
        acc = ((acc ^ _reference_fast_id(a)) * 16777619) & 0xFFFFFFFFFFFFFFFF
    return acc


class TestS1Noga05OieCore(unittest.TestCase):
    def test_no_private_contract_access_outside_contract_py(self) -> None:
        violations: list[str] = []
        for py_path in sorted(OIE_DIR.glob("*.py")):
            if py_path.name == "contract.py":
                continue
            src = py_path.read_text(encoding="utf-8")
            violations.extend(scan_source_for_private_contract_access(src, py_path.name))
        self.assertEqual(violations, [], f"Private GoalContract access violations: {violations}")

        # Self-test: synthetic violation must be caught
        bad_src = "def cheat(c):\n    return c._target, c._target_diff_masks\n"
        caught = scan_source_for_private_contract_access(bad_src, "synthetic.py")
        self.assertGreaterEqual(len(caught), 2)

    def test_skill_node_fast_id_bit_for_bit_parity(self) -> None:
        comp_body = prim("grow_step_masked", (0, 1), STATE_NODE, X_NODE)
        fp = fixpoint_node(comp_body, prim("first_nonzero_seed", (), X_NODE), max_steps=32)
        peel = peel_map_node(fp, prim("recolor_one", (1, 2), X_NODE), X_NODE, max_carriers=16)
        cm = carrier_map_node(prim("dilate_step", (1, 0), X_NODE), X_NODE)
        comb_app = SkillNode(
            kind="COMBINATOR_APP",
            op="C_HO_00",
            params=(),
            args=(prim("frame_mirror_row", (), X_NODE),),
        )
        samples = [
            X_NODE,
            STATE_NODE,
            prim("frame_transpose", (), X_NODE),
            prim("shift_step", (-1, 0, 0), X_NODE),
            prim("mask_overlay", (0,), X_NODE, prim("frame_mirror_col", (), X_NODE)),
            prim("axis_slice_mask", (0, 1), X_NODE, prim("keep_color", (3,), X_NODE)),
            slot_app(0, X_NODE),
            fp,
            peel,
            cm,
            comb_app,
        ]
        for node in samples:
            self.assertEqual(node._fast_id, _reference_fast_id(node), f"_fast_id mismatch on {node.canonical_key}")

    def test_rewrite_rules_zero_counterexamples_on_64_independent_grids(self) -> None:
        fuzz_budget = BudgetCounter(200_000)
        engine, stats = discover_algebraic_rewrite_rules(seed=51, budget=fuzz_budget, num_probes=72)
        self.assertGreaterEqual(len(engine.rules), 10)
        self.assertEqual(stats["rules_discovered"], len(engine.rules))
        self.assertGreater(stats["fuzz_ops_used"], 0)
        self.assertLessEqual(stats["fuzz_ops_used"], 200_000)

        # Verify every discovered rule on 64 fresh independent random grids (completely different seed!)
        rng = random.Random(99991)
        shapes = [(2, 3), (3, 2), (3, 3), (4, 5), (5, 4), (4, 4), (5, 6), (6, 5)]
        grids_a: list[BitGrid] = []
        grids_b: list[BitGrid] = []
        for idx in range(64):
            h, w = shapes[idx % len(shapes)]
            mode = idx % 4
            rows_a: list[list[int]] = []
            rows_b: list[list[int]] = []
            for _ in range(h):
                if mode == 0:
                    rows_a.append([0 for _ in range(w)])
                    rows_b.append([rng.randint(0, 4) for _ in range(w)])
                elif mode == 1:
                    rows_a.append([rng.randint(1, 5) for _ in range(w)])
                    rows_b.append([0 if rng.random() < 0.7 else rng.randint(1, 5) for _ in range(w)])
                else:
                    rows_a.append([0 if rng.random() < 0.5 else rng.randint(1, 6) for _ in range(w)])
                    rows_b.append([0 if rng.random() < 0.5 else rng.randint(1, 6) for _ in range(w)])
            grids_a.append(BitGrid.from_rows(rows_a))
            grids_b.append(BitGrid.from_rows(rows_b))

        batches_a = [BatchState(tuple(grids_a[k : k + 8])) for k in range(0, 64, 8)]
        batches_b = [BatchState(tuple(grids_b[k : k + 8])) for k in range(0, 64, 8)]

        check_budget = BudgetCounter(200_000)
        for rule in engine.rules:
            for ba, bb in zip(batches_a, batches_b):
                st_l = _eval_pattern_on_batch(rule.lhs, ba, bb, check_budget)
                st_r = _eval_pattern_on_batch(rule.rhs, ba, bb, check_budget)
                self.assertEqual(
                    st_l.signature,
                    st_r.signature,
                    f"Counterexample found for rule {rule.name}: {rule.lhs.canonical_key} -> {rule.rhs.canonical_key}",
                )

        # Verify rewrite engine actively shrinks redundant D_4 expressions
        redundant = prim("frame_mirror_row", (), prim("frame_mirror_row", (), X_NODE))
        rewritten = engine.rewrite(redundant)
        self.assertEqual(rewritten, X_NODE)
        self.assertGreaterEqual(engine.total_rewrites, 1)

    def test_all_six_contract_methods_micro_suite(self) -> None:
        # Build a tiny fast synthetic micro-suite (solvable in < 500 ops per task)
        def _make_contract(op_fn) -> SupervisedBatchContract:
            in_g = [
                BitGrid.from_rows([[1, 0, 2], [0, 3, 0], [4, 0, 0]]),
                BitGrid.from_rows([[0, 2, 1], [3, 0, 0], [0, 4, 2]]),
            ]
            out_g = [op_fn(g) for g in in_g]
            return SupervisedBatchContract(in_g, out_g)

        def _mirror_r(g: BitGrid) -> BitGrid:
            return BitGrid.from_rows(list(reversed(g.to_rows())))

        def _mirror_c(g: BitGrid) -> BitGrid:
            return BitGrid.from_rows([list(reversed(r)) for r in g.to_rows()])

        def _rot180(g: BitGrid) -> BitGrid:
            return _mirror_r(_mirror_c(g))

        def _recolor_1_5(g: BitGrid) -> BitGrid:
            return BitGrid.from_rows([[5 if v == 1 else v for v in r] for r in g.to_rows()])

        pool = [
            _make_contract(_mirror_r),
            _make_contract(_mirror_c),
            _make_contract(_rot180),
            _make_contract(_recolor_1_5),
        ]
        targets = [
            _make_contract(_rot180),
            _make_contract(_mirror_r),
        ]

        methods = (
            "B0_QuotientForward_NoInvention",
            "B1_FlatMacroBag_TopFreq",
            "OIE_Core_Full",
            "Abl_NoHigherOrderCombinators",
            "Abl_NoAlgebraicRewrite",
            "Abl_NoCausalMDLGuard",
        )
        for m_id in methods:
            res = solve_oie_suite(m_id, pool, targets, seed=51, workers=1)
            self.assertIn("predictions", res)
            self.assertIn("diagnostics", res)
            diag = res["diagnostics"]
            self.assertIs(diag["placeholder_s0"], False)
            self.assertEqual(diag["method_id"], m_id)
            if m_id == "Abl_NoHigherOrderCombinators":
                self.assertEqual(diag["higher_order_combinators_count"], 0)
            if m_id == "Abl_NoAlgebraicRewrite":
                self.assertEqual(diag["algebraic_rewrite_rules_count"], 0)
            if m_id == "OIE_Core_Full":
                self.assertGreaterEqual(diag["algebraic_rewrite_rules_count"], 10)
            for idx_str, pred in res["predictions"].items():
                prog = pred["program"]
                self.assertIsNotNone(prog, f"{m_id} failed trivial micro target {idx_str}")
                t_contract = targets[int(idx_str)]
                vb = BudgetCounter(20_000)
                st = execute_skill(prog, t_contract.initial_batch(), vb, pred["combinators"])
                ev = t_contract.evaluate_goal(st, vb)
                self.assertTrue(ev.exact_all, f"{m_id} prediction failed verification on micro target {idx_str}")

    def test_frozen_manifest_and_oie_guards_intact(self) -> None:
        ok, issues = verify_full_oie05_manifest()
        self.assertTrue(ok, f"Frozen manifest broken: {issues}")
        self.assertEqual(scan_all_oie_guards(), [])
        cal_path = REPO_ROOT / "judges" / "oie05_s0_calibration.json"
        cal = json.loads(cal_path.read_text(encoding="utf-8"))
        self.assertEqual(cal["exam05_runs_executed"], 0)


if __name__ == "__main__":
    unittest.main()
