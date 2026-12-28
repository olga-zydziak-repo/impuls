"""Unit tests for NOGA_06_HOOPS_RSI Stages S1..S5 (OE-Kernel, Tactic-IR, Godel-MDL gate, 4-variant H-OOPS)."""

from __future__ import annotations

import unittest

from inventor.oie.contract import BatchState, BitGrid, BudgetCounter, SupervisedBatchContract
from inventor.oie.hoops import evaluate_godel_mdl_gate, train_hoops_phase1
from inventor.oie.ir import X_NODE, execute_skill, fixpoint_node, prim
from inventor.oie.mdl_guard import CausalMDLGuard
from inventor.oie.oe_kernel import classify_contract_invariants, run_oe_kernel
from inventor.oie.tactic_ir import (
    HindsightTraceBank,
    InducedTactic,
    classify_hindsight_pair_invariants,
    induce_candidate_tactics,
)
from judges.judge_06_hoops import (
    REQUIRED_S0_CONTROL_FAMILIES,
    verify_full_hoops06_manifest,
    verify_godel_mdl_gate,
)
from tests.test_hoops_06_guards import scan_all_hoops06_guards, validate_tactic_artifact_schema
from tests.test_oie_guards import scan_all_oie_guards


def _make_synthetic_contracts() -> tuple[list[tuple[str, SupervisedBatchContract]], list[tuple[str, SupervisedBatchContract]]]:
    """Build compact synthetic extract & val contracts strictly outside ARC bundles."""
    g1_in = BitGrid.from_rows([[0, 2, 0, 0], [0, 0, 0, 0], [0, 0, 3, 0], [0, 0, 0, 0]])
    g2_in = BitGrid.from_rows([[0, 0, 2, 0], [0, 0, 0, 0], [3, 0, 0, 0], [0, 0, 0, 0]])
    g3_in = BitGrid.from_rows([[1, 0, 0, 1], [0, 0, 0, 0], [0, 2, 0, 0], [0, 0, 0, 0]])

    def _apply_expr(expr, grids):
        st = execute_skill(expr, BatchState(tuple(grids)), BudgetCounter(10_000))
        return list(st.grids)

    e_mirror = prim("frame_mirror_col", (), X_NODE)
    e_overlay_mirror = prim("mask_overlay", (0,), X_NODE, prim("frame_mirror_row", (), X_NODE))
    e_fp_right = fixpoint_node(prim("dilate_step", (0, 1), X_NODE), X_NODE, max_steps=16)
    e_recolor = prim("recolor_one", (2, 5), X_NODE)
    e_compact = prim("axis_compact", (0, 0), prim("axis_compact", (1, 0), X_NODE))

    in_pair = [g1_in, g2_in]
    in_pair_alt = [g2_in, g3_in]

    extract_items = [
        ("pool_syn_001", SupervisedBatchContract(in_pair, _apply_expr(e_mirror, in_pair))),
        ("pool_syn_002", SupervisedBatchContract(in_pair, _apply_expr(e_overlay_mirror, in_pair))),
        ("pool_syn_003", SupervisedBatchContract(in_pair, _apply_expr(e_fp_right, in_pair))),
        ("pool_syn_004", SupervisedBatchContract(in_pair_alt, _apply_expr(e_recolor, in_pair_alt))),
        ("pool_syn_005", SupervisedBatchContract(in_pair, _apply_expr(e_compact, in_pair))),
    ]
    val_items = [
        ("pool_val_001", SupervisedBatchContract(in_pair_alt, _apply_expr(e_mirror, in_pair_alt))),
        ("pool_val_002", SupervisedBatchContract(in_pair_alt, _apply_expr(e_overlay_mirror, in_pair_alt))),
    ]
    return extract_items, val_items


class TestS1Noga06HoopsCore(unittest.TestCase):
    def test_01_ast_guards_and_frozen_manifest_06_clean(self) -> None:
        self.assertEqual(scan_all_oie_guards(), [])
        self.assertEqual(scan_all_hoops06_guards(), [])
        ok, errs = verify_full_hoops06_manifest()
        self.assertTrue(ok, f"FROZEN_MANIFEST_06 mismatch: {errs}")

    def test_02_oe_kernel_canonical_bank_all_4_control_families_and_wall_fuse(self) -> None:
        extract_items, _ = _make_synthetic_contracts()
        # Solve mirror & overlay & fixpoint cleanly under < 3.0s fuse
        for _, contract in extract_items[:3]:
            out = run_oe_kernel(contract, budget_limit=25_000, seed=61, collect_traces=True, soft_wall_sec=1.5)
            self.assertTrue(out.solved_contract)
            self.assertLess(out.wall_sec, 3.0)
            self.assertEqual(out.mdl_rejected_exact, 0)

        # Unsolved contract must emit nondegenerate traces across all 4 required S_0 control families
        g_a = BitGrid.from_rows([[0, 1, 0, 2, 0], [0, 1, 0, 2, 0], [0, 0, 0, 0, 0], [3, 3, 0, 4, 0], [0, 0, 0, 0, 0]])
        g_b = BitGrid.from_rows([[2, 0, 1, 0, 0], [2, 0, 1, 0, 0], [0, 0, 0, 0, 0], [0, 4, 4, 0, 3], [0, 0, 0, 0, 0]])
        t_a = BitGrid.from_rows([[5, 0, 0, 0, 6], [0, 0, 7, 0, 0], [0, 8, 0, 8, 0], [0, 0, 9, 0, 0], [6, 0, 0, 0, 5]])
        t_b = BitGrid.from_rows([[6, 0, 0, 0, 5], [0, 8, 0, 8, 0], [0, 0, 7, 0, 0], [0, 0, 9, 0, 0], [5, 0, 0, 0, 6]])
        hard_c = SupervisedBatchContract([g_a, g_b], [t_a, t_b])
        out_h = run_oe_kernel(hard_c, budget_limit=30_000, seed=61, collect_traces=True, soft_wall_sec=1.0)
        self.assertLess(out_h.wall_sec, 3.0)
        for fam in REQUIRED_S0_CONTROL_FAMILIES:
            self.assertIn(fam, out_h.control_families_observed)
        self.assertGreater(len(out_h.traces), 0)

    def test_03_hindsight_trace_bank_and_tactic_ir_schema(self) -> None:
        g_a = BitGrid.from_rows([[0, 1, 0, 2, 0], [0, 1, 0, 2, 0], [0, 0, 0, 0, 0], [3, 3, 0, 4, 0], [0, 0, 0, 0, 0]])
        g_b = BitGrid.from_rows([[2, 0, 1, 0, 0], [2, 0, 1, 0, 0], [0, 0, 0, 0, 0], [0, 4, 4, 0, 3], [0, 0, 0, 0, 0]])
        t_a = BitGrid.from_rows([[5, 0, 0, 0, 6], [0, 0, 7, 0, 0], [0, 8, 0, 8, 0], [0, 0, 9, 0, 0], [6, 0, 0, 0, 5]])
        t_b = BitGrid.from_rows([[6, 0, 0, 0, 5], [0, 8, 0, 8, 0], [0, 0, 7, 0, 0], [0, 0, 9, 0, 0], [5, 0, 0, 0, 6]])
        hard_c = SupervisedBatchContract([g_a, g_b], [t_a, t_b])

        bank = HindsightTraceBank()
        allowed = {"syn_src_1", "syn_src_2", "syn_src_3", "syn_src_4"}
        for idx, sh in enumerate(sorted(allowed)):
            out = run_oe_kernel(hard_c, budget_limit=15_000, seed=61 + idx, collect_traces=True, soft_wall_sec=0.5)
            bank.ingest_traces(source_hash=sh, round_idx=1, x_batch=hard_c.initial_batch(), records=out.traces)
        self.assertGreater(len(bank), 0)
        cands = induce_candidate_tactics(bank, round_idx=1, min_trace_support=3, max_candidates=12)
        self.assertGreaterEqual(len(cands), 4)
        payload = {
            "tactics": [
                c.with_godel_balance(
                    total_speedup_bits=c.tactic_mdl_bits + 3.0,
                    net_godel_mdl_bits=3.0,
                    val20_regressions=0,
                    improved_task_count=3,
                    mean_speedup_factor=4.0,
                ).to_artifact_dict()
                for c in cands
            ]
        }
        self.assertEqual(validate_tactic_artifact_schema(payload, allowed_pool05_ids=allowed), [])
        sr, pr, nzd = classify_hindsight_pair_invariants(hard_c.initial_batch(), hard_c.initial_batch())
        self.assertEqual((sr, pr, nzd), ("same_shape", "same_palette", "preserve_nz"))

    def test_04_godel_mdl_gate_parity_with_frozen_judge_and_rollback(self) -> None:
        allowed = {"p1", "p2", "p3", "p4"}
        val_before = {"v1": 500, "v2": 900}
        val_after_ok = {"v1": 450, "v2": 900}
        val_after_reg = {"v1": None, "v2": 900}
        eval_before = {"e1": 20_000, "e2": 40_000, "e3": None}
        eval_after_ok = {"e1": 1_000, "e2": 2_000, "e3": 1_500}

        # Positive case: both in-package gate and frozen judge promote identically
        v_ok = evaluate_godel_mdl_gate(
            tactic_id="T_test_ok",
            tactic_mdl_bits=12.0,
            source_trace_ids=["p1", "p2", "p3"],
            allowed_pool05_ids=allowed,
            val_ops_before=val_before,
            val_ops_after=val_after_ok,
            eval_ops_before=eval_before,
            eval_ops_after=eval_after_ok,
        )
        j_ok = verify_godel_mdl_gate(
            tactic_id="T_test_ok",
            tactic_mdl_bits=12.0,
            source_trace_ids=["p1", "p2", "p3"],
            allowed_pool05_ids=allowed,
            val_ops_before=val_before,
            val_ops_after=val_after_ok,
            eval_ops_before=eval_before,
            eval_ops_after=eval_after_ok,
        )
        self.assertTrue(v_ok.promoted)
        self.assertTrue(j_ok.promoted)
        self.assertAlmostEqual(v_ok.net_godel_mdl_bits, j_ok.net_godel_mdl_bits, places=3)

        # Regression case: automatic rollback in both
        v_reg = evaluate_godel_mdl_gate(
            tactic_id="T_test_reg",
            tactic_mdl_bits=12.0,
            source_trace_ids=["p1", "p2", "p3"],
            allowed_pool05_ids=allowed,
            val_ops_before=val_before,
            val_ops_after=val_after_reg,
            eval_ops_before=eval_before,
            eval_ops_after=eval_after_ok,
        )
        j_reg = verify_godel_mdl_gate(
            tactic_id="T_test_reg",
            tactic_mdl_bits=12.0,
            source_trace_ids=["p1", "p2", "p3"],
            allowed_pool05_ids=allowed,
            val_ops_before=val_before,
            val_ops_after=val_after_reg,
            eval_ops_before=eval_before,
            eval_ops_after=eval_after_ok,
        )
        self.assertFalse(v_reg.promoted)
        self.assertTrue(v_reg.rollback_executed)
        self.assertEqual(v_reg.reason, j_reg.reason)

    def test_05_four_variant_hoops_micro_suite_parity(self) -> None:
        extract_items, val_items = _make_synthetic_contracts()
        for variant in ("B_OE", "A1_Model_RSI", "A2_Harness_RSI", "Full_HOOPS"):
            trained = train_hoops_phase1(
                variant=variant,
                extract_items=extract_items,
                val_items=val_items,
                seed=61,
                rounds=2,
                phase1_task_budget=20_000,
                phase1_soft_wall_sec=0.25,
                max_candidates_per_round=4,
            )
            self.assertEqual(trained.variant, variant)
            self.assertGreaterEqual(trained.val20_solved, 2)
            out = trained.solve_contract(val_items[0][1], budget_limit=20_000, soft_wall_sec=1.0)
            self.assertTrue(out.solved_contract)
            self.assertLess(out.wall_sec, 3.0)


if __name__ == "__main__":
    unittest.main()
