"""Unit tests, AST isolation checks, component diagnostics on DEV_CALIB_20 (seed 41),
multi-worker bit-for-bit parity, and contract verdict / artifact checks for Stage S1 (NOGA_04_ARC_CSD)."""

from __future__ import annotations

import concurrent.futures
import gc
import json
import time
import unittest
from pathlib import Path
from typing import Any

from inventor.arc.coalition import (
    ArcCoalitionArchive,
    build_coalition_entry,
    calibrate_arc_task_baseline,
)
from inventor.arc.fusion import FusionTelemetry, run_coalition_subgoal_fusion
from inventor.arc.grammar import ROLE_GRID, analyze_task_train_pairs
from inventor.arc.mdl_guard import (
    MDLGuardTelemetry,
    select_and_evaluate_submissions,
)
from inventor.arc.ontology import (
    ARC_METHOD_CONFIGS,
    ArcWorkshop,
    compile_ontology_and_update_policy,
)
from inventor.arc.runner import (
    ORDERED_7_METHODS,
    _init_arc_worker,
    compute_contract_verdict_04,
    execute_task_batch,
)
from inventor.arc.search import ObservationalBank
from judges.integrity import verify_frozen_judges
from judges.noga04_arc_judge import (
    _COORD_FIELD_CACHE,
    _PRIVATE_BUNDLE_CACHE,
    _SHAPE_BITMASKS,
    CONFIRMATORY_SEEDS_04,
    DEV_SEEDS_04,
    Noga04ArcJudge,
    const_int,
    op_axis_reorient,
    op_coord_field,
    op_eq,
    op_mask_logic,
    op_shift1,
    op_where,
    var_input,
)
from sim.grid import Circuit
from tests.test_s0_noga01_judge import scan_python_source_for_judge_leaks
from tests.test_s0_noga04_arc_judge import scan_arc_source_for_violations
from tests.test_s1_inventor_hra import scan_inventor_for_free_simulations

REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_TRACE_BYTES = 25 * 1024


def tearDownModule() -> None:
    """Release cached grids and trigger cyclic GC so full 10-file unittest run stays fast."""
    _PRIVATE_BUNDLE_CACHE.clear()
    _COORD_FIELD_CACHE.clear()
    _SHAPE_BITMASKS.clear()
    gc.collect()


def _make_synthetic_seed_entry(
    seed: int,
    *,
    b0_pp: float,
    b1_pp: float,
    g1_pp: float,
    g2_pp: float,
    g2_gap: float,
    nomdl_gap: float,
    used_any_m: int = 3,
    used_g2_m: int = 2,
) -> dict[str, Any]:
    methods: dict[str, Any] = {}
    for m_name in ORDERED_7_METHODS:
        if m_name == "B0_ElementarySearch":
            pp, gap = b0_pp, 1.0
        elif m_name == "B1_CSD_NoOntology":
            pp, gap = b1_pp, 1.0
        elif m_name == "Inventor_ARC_Gen1":
            pp, gap = g1_pp, 1.0
        elif m_name == "Inventor_ARC_Gen2":
            pp, gap = g2_pp, g2_gap
        elif m_name == "Abl_NoCausalMDLGuard":
            pp, gap = g2_pp - 1.0, nomdl_gap
        else:
            pp, gap = g1_pp, 1.0
        methods[m_name] = {
            "exact_match_at_1_pp": pp,
            "exact_match_at_1_passed": int(round(pp)),
            "overfit_gap_pp": gap,
            "solved_with_any_compiled_macro": used_any_m if m_name == "Inventor_ARC_Gen2" else 0,
            "solved_with_gen2_second_order_macro": used_g2_m if m_name == "Inventor_ARC_Gen2" else 0,
        }
    return {"seed": seed, "methods": methods}


class TestS1Noga04Arc(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._t0 = time.perf_counter()
        cls.judge = Noga04ArcJudge()
        cls.dev_handles = cls.judge.get_dev_handles()
        cls.dev_map = {h.slot_id: h for h in cls.dev_handles}

    def test_01_frozen_manifest_14_files_and_zero_ast_violations(self) -> None:
        ok, errors = verify_frozen_judges()
        self.assertTrue(ok, f"Frozen judges manifest broken: {errors}")

        manifest_path = REPO_ROOT / "judges" / "FROZEN_MANIFEST.json"
        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(manifest_data["files"]), 14)

        arc_dir = REPO_ROOT / "inventor" / "arc"
        self.assertTrue(arc_dir.is_dir(), "Missing inventor/arc package")
        py_files = sorted(p for p in arc_dir.rglob("*.py") if "__pycache__" not in p.parts)
        self.assertGreaterEqual(len(py_files), 7)

        all_violations: list[str] = []
        for p in py_files:
            rel = p.relative_to(REPO_ROOT).as_posix()
            src = p.read_text(encoding="utf-8")
            all_violations.extend(scan_arc_source_for_violations(src, rel))
            all_violations.extend(scan_python_source_for_judge_leaks(src, rel))
            all_violations.extend(scan_inventor_for_free_simulations(src, rel))

        self.assertEqual(all_violations, [], f"AST guard violations in inventor/arc/: {all_violations}")

    def test_02_empty_library_start_and_observational_bank_deduplication(self) -> None:
        for m_name in ORDERED_7_METHODS:
            ws = ArcWorkshop(config=ARC_METHOD_CONFIGS[m_name])
            self.assertEqual(ws.generation, 0)
            self.assertEqual(len(ws.macros), 0)
            self.assertEqual(len(ws.macro_meta), 0)

        h = self.dev_map["DEV_04"]
        vm = self.judge.make_budgeted_vm(h)
        baseline = calibrate_arc_task_baseline(h, vm)
        bank = ObservationalBank(h, vm, baseline, (0, 1), archive=None)

        x = var_input()
        # Involution FLIP_ROW(FLIP_ROW(X)) canonicalizes algebraically to X (0 extra VM calls!)
        it_x = bank.probe_candidate(x, role_hint=ROLE_GRID)
        self.assertIsNotNone(it_x)
        calls_after_x = vm.vm_calls
        it_inv = bank.probe_candidate(
            op_axis_reorient(op_axis_reorient(x, "FLIP_ROW"), "FLIP_ROW"),
            role_hint=ROLE_GRID,
        )
        self.assertIsNone(it_inv)
        self.assertEqual(bank.ast_dups_skipped, 1)
        self.assertEqual(vm.vm_calls, calls_after_x)

        # Non-canonical observational duplicate (shifting all-zero grid vs constant zero grid)
        z1 = op_where(op_eq(x, x), 0, 0)
        z2 = op_shift1(z1, "RIGHT", 0)
        bank.probe_candidate(z1, role_hint=ROLE_GRID)
        self.assertIsNone(bank.probe_candidate(z2, role_hint=ROLE_GRID))
        self.assertGreaterEqual(bank.obs_dups_skipped, 1)

        # Commuting 180-deg reorientations canonicalize to the same AST key (0 extra VM calls!)
        r180_a = op_axis_reorient(op_axis_reorient(x, "FLIP_ROW"), "FLIP_COL")
        r180_b = op_axis_reorient(op_axis_reorient(x, "FLIP_COL"), "FLIP_ROW")
        bank.probe_candidate(r180_a, role_hint=ROLE_GRID)
        calls_after_a = vm.vm_calls
        self.assertIsNone(bank.probe_candidate(r180_b, role_hint=ROLE_GRID))
        self.assertEqual(vm.vm_calls, calls_after_a)

    def test_03_gen1_and_second_order_gen2_compilation_on_dev_subset_seed_41(self) -> None:
        self.assertIn(41, DEV_SEEDS_04)
        subset = [
            self.dev_map[sid]
            for sid in ("DEV_04", "DEV_12", "DEV_13", "DEV_15", "DEV_19")
        ]
        ws = ArcWorkshop(config=ARC_METHOD_CONFIGS["Inventor_ARC_Gen2"])
        self.assertEqual(len(ws.macros), 0)

        ia = execute_task_batch(
            self.judge,
            subset,
            ws,
            split_kind="DEV_CALIB",
            seed=41,
            round_name="DEV_IA",
            rng_tag="DEV_IA",
            executor=None,
            budget_override=700,
        )
        c1 = compile_ontology_and_update_policy(ws, ia["records"], round_gen=1)
        self.assertGreater(c1["new_macros_compiled"], 0)
        self.assertTrue(all(m.generation == 1 for m in ws.macros))

        ib = execute_task_batch(
            self.judge,
            subset,
            ws,
            split_kind="DEV_CALIB",
            seed=41,
            round_name="DEV_IB",
            rng_tag="DEV_IB",
            executor=None,
            budget_override=700,
        )
        c2 = compile_ontology_and_update_policy(ws, ib["records"], round_gen=2)
        self.assertGreater(c2["new_macros_compiled"], 0)
        gen2_macros = [m for m in ws.macros if m.generation == 2]
        self.assertGreater(len(gen2_macros), 0)
        for m2 in gen2_macros:
            self.assertGreaterEqual(m2.body_expr.macro_depth, 1)
            called_gens = {cm.generation for cm in m2.body_expr.collect_macros().values()}
            self.assertIn(1, called_gens)

    def test_04_coalition_archive_mode_s_fusion_and_causal_mdl_guard(self) -> None:
        # 1) Constructive Mode S fusion on DEV_15 from 3 disjoint morphological color layers
        h15 = self.dev_map["DEV_15"]
        vm15 = self.judge.make_budgeted_vm(h15)
        base15 = calibrate_arc_task_baseline(h15, vm15)
        prof15 = analyze_task_train_pairs(h15)
        arch15 = ArcCoalitionArchive()

        x = var_input()
        m5 = op_eq(x, 5)
        u = op_shift1(m5, "DOWN", 0)
        d = op_shift1(m5, "UP", 0)
        le = op_shift1(m5, "RIGHT", 0)
        ri = op_shift1(m5, "LEFT", 0)
        v_int = op_mask_logic("AND", u, d)
        h_int = op_mask_logic("AND", le, ri)
        interior = op_mask_logic("AND", v_int, h_int)
        axis_int = op_mask_logic("OR", v_int, h_int)
        edges_only = op_mask_logic("ANDNOT", op_mask_logic("AND", m5, axis_int), interior)
        corners_only = op_mask_logic("ANDNOT", m5, axis_int)
        zero_canvas = op_where(op_eq(x, x), 0, 0)

        for layer_expr in (
            op_where(interior, 2, x),
            op_where(edges_only, 4, x),
            op_where(corners_only, 1, x),
        ):
            outs = [vm15.probe_pair(layer_expr, i)[0] for i in range(len(h15.train_pairs))]
            entry = build_coalition_entry(layer_expr, outs, h15, base15)
            self.assertFalse(entry.train_passed)
            self.assertEqual(entry.delta_fp, 0)
            self.assertTrue(arch15.insert(entry))

        ftel = FusionTelemetry()
        x_outs = tuple(vm15.probe_pair(x, i)[0] for i in range(len(h15.train_pairs)))
        winners = run_coalition_subgoal_fusion(
            arch15,
            h15,
            vm15,
            base15,
            prof15,
            (),
            ftel,
            extra_anchors=[(x, x_outs)],
        )
        self.assertGreaterEqual(len(winners), 1)
        self.assertGreaterEqual(ftel.mode_s_train_hits, 1)

        # 2) CausalMDLGuard rejects 1-pair Mode G conditional patch & LINEAR_ID_PLUS_1 lookup cascade
        h04 = self.dev_map["DEV_04"]
        vm04 = self.judge.make_budgeted_vm(h04)
        base04 = calibrate_arc_task_baseline(h04, vm04)
        prof04 = analyze_task_train_pairs(h04)

        # Build a synthetic Mode G 1-pair tagged winner and a pointwise LINEAR_ID_PLUS_1 cascade
        true_rot = op_axis_reorient(op_axis_reorient(x, "FLIP_ROW"), "FLIP_COL")
        rot_outs = [vm04.probe_pair(true_rot, i)[0] for i in range(len(h04.train_pairs))]
        fake_1pair_g = build_coalition_entry(
            true_rot, rot_outs, h04, base04, origin_tag="fuse_mode_g_minsup1"
        )

        lin = op_coord_field(x, "LINEAR_ID_PLUS_1")
        bloated_lin = true_rot
        for idx1 in range(1, 16):
            bloated_lin = op_where(op_eq(lin, idx1), bloated_lin, const_int(0))
        lin_outs = [vm04.probe_pair(bloated_lin, i)[0] for i in range(len(h04.train_pairs))]
        fake_lin_lookup = build_coalition_entry(bloated_lin, lin_outs, h04, base04)

        mtel_guard = MDLGuardTelemetry()
        sel_guarded = select_and_evaluate_submissions(
            [fake_1pair_g, fake_lin_lookup],
            [x],
            h04,
            vm04,
            base04,
            prof04,
            (),
            mtel_guard,
            enable_causal_mdl_guard=True,
        )
        self.assertFalse(sel_guarded.accepted_train_solution)
        self.assertEqual(mtel_guard.rejected_1pair_mode_g, 1)
        self.assertEqual(mtel_guard.rejected_memorizers, 2)

        mtel_noguard = MDLGuardTelemetry()
        sel_unguarded = select_and_evaluate_submissions(
            [fake_1pair_g],
            [x],
            h04,
            vm04,
            base04,
            prof04,
            (),
            mtel_noguard,
            enable_causal_mdl_guard=False,
        )
        self.assertTrue(sel_unguarded.accepted_train_solution)

    def test_05_workers_1_vs_workers_2_bit_for_bit_parity_on_4_dev_tasks(self) -> None:
        four_tasks = [self.dev_map[sid] for sid in ("DEV_00", "DEV_04", "DEV_13", "DEV_19")]
        ws = ArcWorkshop(config=ARC_METHOD_CONFIGS["B1_CSD_NoOntology"])

        res_w1 = execute_task_batch(
            self.judge,
            four_tasks,
            ws,
            split_kind="DEV_CALIB",
            seed=41,
            round_name="DEV_PARITY",
            rng_tag="DEV_PARITY",
            executor=None,
            budget_override=450,
        )
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=2, initializer=_init_arc_worker
        ) as pool:
            res_w2 = execute_task_batch(
                self.judge,
                four_tasks,
                ws,
                split_kind="DEV_CALIB",
                seed=41,
                round_name="DEV_PARITY",
                rng_tag="DEV_PARITY",
                executor=pool,
                budget_override=450,
            )

        self.assertEqual(
            [r["attempt_1_rows"] for r in res_w1["records"]],
            [r["attempt_1_rows"] for r in res_w2["records"]],
        )
        self.assertEqual(
            [r["attempt_1_formula"] for r in res_w1["records"]],
            [r["attempt_1_formula"] for r in res_w2["records"]],
        )
        self.assertEqual(
            [r["vm_calls_used"] for r in res_w1["records"]],
            [r["vm_calls_used"] for r in res_w2["records"]],
        )

    def test_06_contract_verdict_04_and_confirmatory_artifacts_validation(self) -> None:
        # 1) Synthetic PASS
        pass_seeds = [
            _make_synthetic_seed_entry(
                s, b0_pp=5.0, b1_pp=8.0, g1_pp=11.0, g2_pp=15.0, g2_gap=1.0, nomdl_gap=4.0
            )
            for s in CONFIRMATORY_SEEDS_04
        ]
        v_pass = compute_contract_verdict_04(pass_seeds)
        self.assertEqual(v_pass["mechanical_verdict"], "PASS")
        self.assertTrue(v_pass["conditions"]["cond_a_vs_B0"]["passed"])
        self.assertTrue(v_pass["conditions"]["cond_a_vs_B1_CSD_NoOntology"]["passed"])
        self.assertTrue(v_pass["conditions"]["cond_b_generational_progression"]["passed"])
        self.assertTrue(v_pass["conditions"]["cond_c_ontology_usage_mdl_and_guards"]["passed"])

        # 2) Synthetic ŚMIERĆ (Gen2 - B1 < 2.00 pp)
        death_seeds = [
            _make_synthetic_seed_entry(
                s, b0_pp=5.0, b1_pp=9.0, g1_pp=9.5, g2_pp=10.0, g2_gap=1.0, nomdl_gap=4.0
            )
            for s in CONFIRMATORY_SEEDS_04
        ]
        v_death = compute_contract_verdict_04(death_seeds)
        self.assertEqual(v_death["mechanical_verdict"], "ŚMIERĆ")

        # 3) Synthetic NIEROZSTRZYGNIĘTE (+3.00 pp >= 2.00 pp over B1, but < 5.00 pp PASS margin)
        gray_seeds = [
            _make_synthetic_seed_entry(
                s, b0_pp=5.0, b1_pp=8.0, g1_pp=9.5, g2_pp=11.0, g2_gap=1.0, nomdl_gap=4.0
            )
            for s in CONFIRMATORY_SEEDS_04
        ]
        v_gray = compute_contract_verdict_04(gray_seeds)
        self.assertEqual(v_gray["mechanical_verdict"], "NIEROZSTRZYGNIĘTE")

        # 4) Validate confirmatory artifacts if already generated
        res_path = REPO_ROOT / "artifacts" / "s1_noga04_results.json"
        if res_path.is_file():
            data = json.loads(res_path.read_text(encoding="utf-8"))
            self.assertEqual(data["seeds"], list(CONFIRMATORY_SEEDS_04))
            self.assertTrue(data["frozen_judges_verified"])
            for m_name in ORDERED_7_METHODS:
                self.assertIn(m_name, data["summary_by_method"])
            self.assertIn(
                data["verdict"]["mechanical_verdict"],
                ("PASS", "ŚMIERĆ", "NIEROZSTRZYGNIĘTE"),
            )

            traces = list(data.get("exported_traces", []))
            self.assertGreaterEqual(len(traces), 2)
            self.assertLessEqual(len(traces), 5)
            has_fail_trace = False
            for rel_t in traces:
                tp = REPO_ROOT / rel_t
                self.assertTrue(tp.is_file(), f"Missing exported trace {rel_t}")
                self.assertLess(tp.stat().st_size, MAX_TRACE_BYTES, f"Trace {rel_t} exceeds 25 KB")
                tdata = json.loads(tp.read_text(encoding="utf-8"))
                self.assertIn("circuit", tdata)
                self.assertIn("arc_trace", tdata)
                self.assertIn("discovered_bricks", tdata)
                # Ensure frozen viewer's Circuit.from_dict loads the board projection cleanly
                cir = Circuit.from_dict(tdata["circuit"])
                self.assertGreaterEqual(cir.width, 2)
                self.assertGreaterEqual(cir.height, 2)
                if "FAIL_" in tp.name:
                    has_fail_trace = True
            self.assertTrue(has_fail_trace, "Expected at least 1 honest FAIL trace for seed 401")

        elapsed = time.perf_counter() - self._t0
        self.assertLess(elapsed, 15.0, f"TestS1Noga04Arc took {elapsed:.2f}s (>= 15s limit)")


if __name__ == "__main__":
    unittest.main()
