"""Honesty guards, primitive invariance tests, and dev-seed-29 unit tests for S1 (inventor/csd/)."""

from __future__ import annotations

import ast
import json
import random
import time
import unittest
from pathlib import Path

from inventor.csd.adapter import CsdBoardAdapter
from inventor.csd.coalition import (
    CaseCoalitionArchive,
    EliteEntry,
    calibrate_task_baseline,
    evaluate_candidate_coalition,
)
from inventor.csd.compiler import (
    _D4_CACHE,
    CompiledMotif,
    enumerate_3x3_2pin_hub_candidates,
    max_in_deg,
)
from inventor.csd.engine import CsdWorkshop, solve_task_with_csd_workshop
from inventor.csd.primitives import (
    PRIMITIVE_OPERATORS,
    PrimitiveOperatorSet,
    preserves_protected_cone,
)
from inventor.csd.runner import (
    CSD_METHOD_CONFIGS,
    _run_csd_phase1_round,
    compute_contract_verdict_03,
    deterministic_task_rng_03,
)
from judges.integrity import verify_frozen_judges
from judges.noga03_csd_judge import (
    ROUND_IA_TASK_IDS,
    ROUND_IB_TASK_IDS,
    Noga03CsdJudge,
)
from sim.grid import Circuit, PhysicsConfig
from tests.test_s0_noga03_csd_judge import scan_csd_source_for_violations
from tests.test_s1_inventor_hra import scan_inventor_for_free_simulations

REPO_ROOT = Path(__file__).resolve().parent.parent

ALGO_CSD_FILES: tuple[str, ...] = (
    "inventor/csd/adapter.py",
    "inventor/csd/primitives.py",
    "inventor/csd/compiler.py",
    "inventor/csd/coalition.py",
    "inventor/csd/fusion.py",
    "inventor/csd/engine.py",
)

FORBIDDEN_CSD_SEMANTIC_LITERALS: tuple[str, ...] = (
    "IA_1",
    "IA_2",
    "IA_3",
    "IA_4",
    "IB_1",
    "IB_2",
    "IB_3",
    "IB_4",
    "R1_1",
    "R1_2",
    "R1_3",
    "R1_4",
    "R2_1",
    "R2_2",
    "R2_3",
    "R2_4",
    "R3_1",
    "R3_2",
    "R3_3",
    "R3_4",
    "R4_1",
    "R4_2",
    "R4_3",
    "R4_4",
    "mux",
    "majority",
    "half_adder",
    "serial_lock",
    "burst",
    "inhibit",
    "pre_mask",
    "loop_gate",
    "post_mute",
    "post_demux",
    "demux",
    "latch",
)


def scan_csd_algo_for_semantic_leaks(source: str, rel_path: str) -> list[str]:
    """AST guard blocking semantic handle attributes, task names, and task-role literals."""
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in (
            "task_id",
            "round_name",
            "family",
            "description",
        ):
            violations.append(f"{rel_path}:{node.lineno}: forbidden semantic attr .{node.attr}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            low = node.value.lower()
            for tok in FORBIDDEN_CSD_SEMANTIC_LITERALS:
                if tok.lower() in low:
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden semantic literal {node.value!r} (matched {tok!r})"
                    )
                    break
    return violations


def _max_in_deg(circuit: Circuit) -> int:
    return max_in_deg(list(circuit.edges))


class TestS1CsdHonestyGuardsAndPrimitiveInvariants(unittest.TestCase):
    def test_frozen_judges_intact_and_all_three_ast_guards_pass(self) -> None:
        ok, errors = verify_frozen_judges(REPO_ROOT)
        self.assertTrue(ok, f"Frozen manifest broken: {errors}")
        self.assertEqual(errors, [])

        csd_dir = REPO_ROOT / "inventor" / "csd"
        self.assertTrue(csd_dir.is_dir())
        csd_files = sorted(
            p for p in csd_dir.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts
        )
        self.assertGreaterEqual(len(csd_files), 7)

        # Guard 1: NOGA_03 judge/manual-canon AST guard (zero _contract_symmetric_fork_neck)
        guard1_violations: list[str] = []
        # Guard 3: Semantic blindness AST guard on all 6 algorithmic files
        guard3_violations: list[str] = []
        for path in csd_files:
            rel = path.relative_to(REPO_ROOT).as_posix()
            src = path.read_text(encoding="utf-8")
            guard1_violations.extend(scan_csd_source_for_violations(src, rel))
            if rel in ALGO_CSD_FILES:
                guard3_violations.extend(scan_csd_algo_for_semantic_leaks(src, rel))

        self.assertEqual(guard1_violations, [], f"CSD Guard 1 violations: {guard1_violations}")
        self.assertEqual(guard3_violations, [], f"CSD Guard 3 violations: {guard3_violations}")

        # Guard 2: Global inventor/ no-free-simulations AST guard
        inv_dir = REPO_ROOT / "inventor"
        guard2_violations: list[str] = []
        for path in sorted(inv_dir.rglob("*.py")):
            if "__pycache__" in path.parts or not path.is_file():
                continue
            rel = path.relative_to(REPO_ROOT).as_posix()
            guard2_violations.extend(
                scan_inventor_for_free_simulations(path.read_text(encoding="utf-8"), rel)
            )
        self.assertEqual(guard2_violations, [], f"Global Guard 2 violations: {guard2_violations}")

        # Self-check Guard 3 catches synthetic semantic leaks
        for bad_snippet in (
            "def f(h): return h.task_id\n",
            "def f(h): return h.round_name\n",
            "def f(h): return h.family\n",
            "def f(h): return h.description\n",
            "X = 'R4_1_majority3_carry'\n",
            "ROLE = 'post_demux'\n",
            "TAG = 'mux_branch'\n",
            "TAG = 'burst_mode'\n",
        ):
            self.assertTrue(
                scan_csd_algo_for_semantic_leaks(bad_snippet, "inventor/csd/bad.py"),
                f"Semantic guard missed: {bad_snippet!r}",
            )

    def test_no_primitive_builds_two_arms_into_3_input_hub_in_one_move(self) -> None:
        """No single primitive move from a degree<=1 wire may jump max_in_degree to >=3."""
        base = Circuit(
            width=12,
            height=8,
            physics=PhysicsConfig(),
            inputs={"P0": (1, 5), "P1": (2, 2)},
            outputs={"Q0": (10, 5)},
        )
        base.add_path([(1, 5), (10, 5)])
        self.assertEqual(_max_in_deg(base), 1)

        prims = PrimitiveOperatorSet()
        rng = random.Random(29)
        for op_name in PRIMITIVE_OPERATORS:
            if op_name == "prim_toggle_edges":
                continue
            for _ in range(80):
                out = prims.apply(op_name, base, rng)
                if out is not None:
                    self.assertLessEqual(
                        _max_in_deg(out),
                        2,
                        f"Primitive {op_name} jumped max_in_degree from 1 to {_max_in_deg(out)} in one move!",
                    )

    def test_preserves_protected_cone_allows_outgoing_tap_and_blocks_incoming(self) -> None:
        prot = {((1, 4), (2, 4)), ((2, 4), (3, 4)), ((3, 4), (4, 4))}
        # 1) Pure outgoing tap from protected node (2,4) into new nodes is allowed
        with_tap = prot | {((2, 4), (2, 5)), ((2, 5), (3, 5))}
        self.assertTrue(preserves_protected_cone(prot, with_tap, prot))
        # 2) Removing a protected edge is rejected
        self.assertFalse(preserves_protected_cone(prot, prot - {((2, 4), (3, 4))}, prot))
        # 3) Adding a direct incoming edge into a protected node is rejected
        with_incoming = prot | {((2, 3), (2, 4))}
        self.assertFalse(preserves_protected_cone(prot, with_incoming, prot))
        # 4) Outgoing tap that loops back into protected_nodes is rejected
        with_return = prot | {((2, 4), (2, 5)), ((2, 5), (3, 5)), ((3, 5), (3, 4))}
        self.assertFalse(preserves_protected_cone(prot, with_return, prot))


class TestS1CsdMechanismsAndDevSeed29(unittest.TestCase):
    def test_paid_2pin_superoptimization_coalition_archive_and_fusion_on_dev_seed_29(self) -> None:
        _D4_CACHE.clear()
        t0 = time.perf_counter()
        judge = Noga03CsdJudge()

        # 1) Pure 3x3 2-pin hub candidate enumeration is compact and non-empty
        cands = enumerate_3x3_2pin_hub_candidates()
        self.assertGreaterEqual(len(cands), 4)
        self.assertEqual(len(cands[0].edges), 5)

        # 2) Paid local 2-pin superoptimization on dev seed 29 (Gen1 IA_3 -> Gen2 IB_1)
        ws = CsdWorkshop(config=CSD_METHOD_CONFIGS["Inventor_CSD"])
        self.assertEqual(len(ws.compiled_motifs), 0)
        ia_sub = _run_csd_phase1_round(judge, ws, ("IA_3_pulse_edge",), seed=29, round_gen=1)
        self.assertEqual(ia_sub["passed"], 1, f"IA_3_pulse_edge failed on dev seed 29: {ia_sub}")
        self.assertGreaterEqual(ws.superopt_attempts, 1)
        self.assertGreaterEqual(ws.superopt_replaced, 1)
        self.assertGreater(ws.superopt_calls, 0)
        hub_motifs = [
            m
            for m in ws.compiled_motifs.values()
            if m.motif_class == "superopt_hub" and len(m.edges) == 5 and len(m.in_pins) == 2
        ]
        self.assertGreaterEqual(len(hub_motifs), 1, "Expected 5-edge superopt_hub from paid superopt")

        ib_sub = _run_csd_phase1_round(judge, ws, ("IB_1_and_gate",), seed=29, round_gen=2)
        self.assertEqual(ib_sub["passed"], 1, f"IB_1_and_gate failed on dev seed 29: {ib_sub}")
        so2_motifs = [
            m
            for m in ws.compiled_motifs.values()
            if m.motif_class == "superopt_2pin" and len(m.edges) <= 8 and len(m.in_pins) == 2
        ]
        self.assertGreaterEqual(len(so2_motifs), 1, "Expected 8-edge 3x3 superopt_2pin from IB_1")

        # 3) CaseCoalitionArchive preserves compact nonlinear sub-implicant alongside linear wire
        arch = CaseCoalitionArchive(max_niches=16)
        h_mux = judge.get_task_handle("R1_2_mux_2to1")
        sim_mux = judge.make_budgeted_simulator("R1_2_mux_2to1")
        ad_mux = CsdBoardAdapter(h_mux, sim_mux)
        base_mux = calibrate_task_baseline(ad_mux)
        self.assertEqual(ad_mux.sim_calls, 6)

        from inventor.csd.primitives import bfs_shortest_path, path_to_edges

        c_lin = ad_mux.empty_circuit()
        p0_c = ad_mux.inputs["P0"]
        q0_c = ad_mux.outputs["Q0"]
        path_lin = bfs_shortest_path(
            ad_mux.width, ad_mux.height, p0_c, q0_c, set(ad_mux.inputs.values()) - {p0_c}
        )
        assert path_lin is not None
        c_lin.edges.update(path_to_edges(path_lin))
        ev_lin = evaluate_candidate_coalition(
            c_lin, ad_mux, base_mux, best_anchor_mean=0.0, force_full=True
        )
        self.assertIsNotNone(ev_lin.elite)
        assert ev_lin.elite is not None
        self.assertGreater(ev_lin.elite.output_active_bits, 0)
        self.assertTrue(arch.insert(ev_lin.elite))

        # Construct a synthetic nonlinear sub-implicant EliteEntry with same pass_mask & verify non-eviction
        sub_entry = EliteEntry(
            circuit=c_lin,
            public_passed=False,
            pass_mask=ev_lin.elite.pass_mask,
            non_silent_pass_mask=ev_lin.elite.non_silent_pass_mask,
            pure_sub_mask=0b111111,
            silent_clean=True,
            solved_ports=frozenset(),
            protected_edges=set(),
            viable_by_case=ev_lin.elite.viable_by_case,
            joint_viable=ev_lin.elite.joint_viable,
            out_bitints=ev_lin.elite.out_bitints,
            out_ones_by_case=ev_lin.elite.out_ones_by_case,
            case_accs=ev_lin.elite.case_accs,
            mean_acc=ev_lin.elite.mean_acc - 0.05,
            has_hub=True,
            has_cycle=False,
            edge_count=16,
            in_port_mask=0b101,
            est_delay=ev_lin.elite.est_delay,
            output_active_bits=ev_lin.elite.output_active_bits,
        )
        self.assertTrue(arch.insert(sub_entry))
        self.assertGreaterEqual(arch.summary_stats()["sub_niches"], 1)
        self.assertGreaterEqual(len(arch.niches), 2)

        # 4) Live FuseSubgoalElitesOp verification on dev seed 29 (R1_4_half_adder + R3_3_pulse_width_2_filter)
        for tid in ("R1_4_half_adder", "R3_3_pulse_width_2_filter"):
            h = judge.get_task_handle(tid)
            sim = judge.make_budgeted_simulator(tid)
            ad = CsdBoardAdapter(h, sim)
            circ, meta = solve_task_with_csd_workshop(
                ad,
                ws.clone(),
                deterministic_task_rng_03(29, tid),
                is_phase1=False,
                round_gen=2,
                record_registry=False,
            )
            verdict = judge.submit(tid, circ, sim_calls_used=sim.sim_calls)
            self.assertEqual(verdict.passed, 1, f"Dev seed 29 live check failed on {tid}: {verdict}")
            self.assertTrue(verdict.hidden_passed)
            self.assertLessEqual(sim.sim_calls, h.max_sim_calls)
            self.assertGreaterEqual(meta["archive_stats"]["total_insertions"], 1)

        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 8.0, f"Dev seed 29 CSD unit test too slow: {elapsed:.2f}s")

    def test_compute_contract_verdict_03_thresholds_and_death_rules(self) -> None:
        def _mk_seed(
            seed: int,
            b0: float,
            b1: float,
            b2: float,
            csd: float,
            c4_hits: int,
            pair_hits: int,
        ) -> dict:
            tasks_csd = {}
            from judges.noga03_csd_judge import PHASE2_TASK_IDS

            c4_ids = (
                "R1_2_mux_2to1",
                "R4_1_majority3_carry",
                "R3_1_dual_loop_6_8_mute",
                "R3_4_switched_mem8_demux",
            )
            for idx_t, tid in enumerate(PHASE2_TASK_IDS):
                p = 0
                if tid in c4_ids[:2] and c4_ids.index(tid) < pair_hits:
                    p = 1
                elif tid in c4_ids[2:] and (2 + c4_ids[2:].index(tid)) < c4_hits:
                    p = 1
                tasks_csd[tid] = {"passed": p, "sim_calls_used": 500}

            def _mk_method(rate: float, tasks: dict | None = None) -> dict:
                tmap = tasks if tasks is not None else {
                    tid: {"passed": 0, "sim_calls_used": 8000} for tid in PHASE2_TASK_IDS
                }
                return {
                    "phase2_pass_rate_pp": rate,
                    "phase2_passed": int(round(rate * 16 / 100.0)),
                    "r4_passed": 0,
                    "phase2_sim_calls": 50000,
                    "tasks": tmap,
                }

            return {
                "seed": seed,
                "methods": {
                    "B0_PrimitiveSearch": _mk_method(b0),
                    "B1_RSI_Gen2": _mk_method(b1),
                    "B2_StrongestNoga02_NoHeur": _mk_method(b2),
                    "Inventor_CSD": _mk_method(csd, tasks_csd),
                },
            }

        # Case 1: Clean PASS (diff >= 12.50 & 2*SD, vs B0 >= 35, C4=10/20, 3in=5/10)
        pass_seeds = [_mk_seed(301 + i, 6.25, 43.75, 50.0, 75.0, 4, 1) for i in range(5)]
        v_pass = compute_contract_verdict_03(pass_seeds)
        self.assertEqual(v_pass["mechanical_verdict"], "PASS")
        self.assertFalse(v_pass["degradation_vs_b2_detected"])

        # Case 2: ŚMIERĆ because 3-input pair == 0/10 even with high mean
        death_pair = [_mk_seed(301 + i, 6.25, 43.75, 50.0, 75.0, 4, 0) for i in range(5)]
        v_dp = compute_contract_verdict_03(death_pair)
        self.assertEqual(v_dp["mechanical_verdict"], "ŚMIERĆ")

        # Case 3: ŚMIERĆ with degradation_vs_b2_detected == True
        death_deg = [_mk_seed(301 + i, 6.25, 43.75, 56.25, 50.0, 4, 1) for i in range(5)]
        v_deg = compute_contract_verdict_03(death_deg)
        self.assertEqual(v_deg["mechanical_verdict"], "ŚMIERĆ")
        self.assertTrue(v_deg["degradation_vs_b2_detected"])

        # Case 4: NIEROZSTRZYGNIĘTE (diff = 9.38 pp between 6.25 and 12.50, pair >= 2)
        grey = [_mk_seed(301 + i, 6.25, 43.75, 50.0, 59.38, 4, 1) for i in range(5)]
        v_grey = compute_contract_verdict_03(grey)
        self.assertEqual(v_grey["mechanical_verdict"], "NIEROZSTRZYGNIĘTE")

    def test_s1_noga03_artifact_verdict_and_seed301_traces(self) -> None:
        results_path = REPO_ROOT / "artifacts" / "s1_noga03_results.json"
        if not results_path.is_file():
            self.skipTest("artifacts/s1_noga03_results.json not present yet")
        results = json.loads(results_path.read_text(encoding="utf-8"))
        self.assertTrue(results["frozen_judges_verified"])
        self.assertEqual(results["seeds"], [301, 302, 303, 304, 305])

        verdict = results["verdict"]
        self.assertEqual(verdict["mechanical_verdict"], "PASS")
        self.assertFalse(verdict["degradation_vs_b2_detected"])
        recomputed = compute_contract_verdict_03(results["per_seed"])
        self.assertEqual(recomputed["mechanical_verdict"], "PASS")

        conds = verdict["conditions"]
        self.assertTrue(conds["cond_a_vs_B0"]["passed"])
        self.assertTrue(conds["cond_a_vs_B1_RSI_Gen2"]["passed"])
        self.assertTrue(conds["cond_a_vs_B2_StrongestNoga02_NoHeur"]["passed"])
        self.assertTrue(conds["cond_b_multibranch_cluster"]["passed"])
        self.assertTrue(conds["cond_c_ast_no_manual_canon"]["passed"])
        self.assertGreaterEqual(conds["cond_b_multibranch_cluster"]["cluster4_passed"], 7)
        self.assertGreaterEqual(conds["cond_b_multibranch_cluster"]["pure_3in_pair_passed"], 2)

        trace_paths = sorted((REPO_ROOT / "artifacts").glob("trace_s1_noga03_seed301_*.json"))
        self.assertGreaterEqual(len(trace_paths), 4)
        self.assertTrue(
            any("FAIL" in tp.name for tp in trace_paths),
            "Expected at least one honest FAIL viewer trace for seed 301",
        )
        for tp in trace_paths:
            self.assertLess(tp.stat().st_size, 25_000, f"Trace {tp.name} exceeds 25 KB")
            td = json.loads(tp.read_text(encoding="utf-8"))
            self.assertIn("Q0", td["circuit"]["outputs"])
            self.assertGreaterEqual(len(td.get("readout_windows", [])), 1)
            self.assertGreaterEqual(len(td.get("zones", [])), 1)
            self.assertGreaterEqual(len(td.get("discovered_bricks", [])), 1)

    def test_tw15_regression_live_subset(self) -> None:
        """Fast live regression for TW-15 with clean _D4_CACHE isolation (< 18 s):
        1) Seed 302 Phase I (ROUND_IA + ROUND_IB): compiles 5-edge superopt_hub and two 8-edge
           superopt_2pin motifs without _contract_symmetric_fork_neck.
        2) Seed 304 live Phase II pure 3-input fusion pair (R1_2_mux_2to1 + R4_1_majority3_carry):
           both pass public + hidden with fusion_solved=True.
        3) All 5 seed-301 viewer traces (< 25 KB) expose >= 2 active input ports on multi-input
           tasks (R1_2, R4_2, R4_4, FAIL_R3_1) and 3 MUTE readout windows on mute tasks.
        """
        t0 = time.perf_counter()
        judge = Noga03CsdJudge()

        # 1) Seed 302 Phase I: full ROUND_IA + ROUND_IB compiles superopt_hub + 2x superopt_2pin
        _D4_CACHE.clear()
        ws302 = CsdWorkshop(config=CSD_METHOD_CONFIGS["Inventor_CSD"])
        ia_302 = _run_csd_phase1_round(judge, ws302, ROUND_IA_TASK_IDS, seed=302, round_gen=1)
        ib_302 = _run_csd_phase1_round(judge, ws302, ROUND_IB_TASK_IDS, seed=302, round_gen=2)
        self.assertGreaterEqual(ia_302["passed"], 3)
        self.assertEqual(ib_302["passed"], 4)
        hubs_302 = [
            m
            for m in ws302.compiled_motifs.values()
            if m.motif_class == "superopt_hub" and len(m.edges) == 5 and len(m.in_pins) == 2
        ]
        so2_302 = [
            m
            for m in ws302.compiled_motifs.values()
            if m.motif_class == "superopt_2pin" and len(m.edges) == 8 and len(m.in_pins) == 2
        ]
        self.assertGreaterEqual(len(hubs_302), 1, "Expected 5-edge superopt_hub on seed 302")
        self.assertGreaterEqual(len(so2_302), 2, "Expected two 8-edge superopt_2pin motifs on seed 302")

        # 2) Seed 304 live pure 3-input fusion pair {R1_2_mux_2to1, R4_1_majority3_carry}
        _D4_CACHE.clear()
        ws304 = CsdWorkshop(config=CSD_METHOD_CONFIGS["Inventor_CSD"])
        _run_csd_phase1_round(
            judge,
            ws304,
            ("IA_1_clock6", "IA_3_pulse_edge", "IA_4_clock8"),
            seed=304,
            round_gen=1,
        )
        _run_csd_phase1_round(judge, ws304, ROUND_IB_TASK_IDS, seed=304, round_gen=2)
        for tid in ("R1_2_mux_2to1", "R4_1_majority3_carry"):
            h = judge.get_task_handle(tid)
            sim = judge.make_budgeted_simulator(tid)
            ad = CsdBoardAdapter(h, sim)
            circ, meta = solve_task_with_csd_workshop(
                ad,
                ws304.clone(),
                deterministic_task_rng_03(304, tid),
                is_phase1=False,
                round_gen=2,
                record_registry=False,
            )
            verdict = judge.submit(tid, circ, sim_calls_used=sim.sim_calls)
            self.assertEqual(verdict.passed, 1, f"TW-15 live regression failed on {tid}: {verdict}")
            self.assertTrue(verdict.hidden_passed, f"TW-15 hidden check failed on {tid}: {verdict}")
            self.assertTrue(
                meta["fusion_stats"]["fusion_solved"],
                f"Expected FuseSubgoalElitesOp to solve {tid}: {meta['fusion_stats']}",
            )
            self.assertLessEqual(sim.sim_calls, h.max_sim_calls)

        # 3) Verify all 5 seed-301 viewer traces have active control ports and valid MUTE windows
        expected_multi_in = {
            "trace_s1_noga03_seed301_R1_2.json",
            "trace_s1_noga03_seed301_R4_2.json",
            "trace_s1_noga03_seed301_R4_4.json",
            "trace_s1_noga03_seed301_FAIL_R3_1.json",
        }
        expected_mute_traces = {
            "trace_s1_noga03_seed301_R4_2.json",
            "trace_s1_noga03_seed301_R4_4.json",
            "trace_s1_noga03_seed301_FAIL_R3_1.json",
        }
        trace_paths = sorted((REPO_ROOT / "artifacts").glob("trace_s1_noga03_seed301_*.json"))
        self.assertEqual(len(trace_paths), 5, f"Expected 5 seed-301 traces, got {len(trace_paths)}")
        for tp in trace_paths:
            self.assertLess(tp.stat().st_size, 25_000, f"Trace {tp.name} exceeds 25 KB")
            td = json.loads(tp.read_text(encoding="utf-8"))
            inputs_map = td.get("inputs", {})
            active_in_ports = sum(1 for seq in inputs_map.values() if sum(seq) > 0)
            if tp.name in expected_multi_in:
                self.assertGreaterEqual(
                    active_in_ports,
                    2,
                    f"Multi-input trace {tp.name} must have >=2 active input ports, got {active_in_ports}",
                )
            else:
                self.assertGreaterEqual(active_in_ports, 1)
            if tp.name in expected_mute_traces:
                windows = td.get("readout_windows", [])
                self.assertEqual(len(windows), 3, f"Expected 3 MUTE windows in {tp.name}")
                self.assertIn("MUTE", windows[1]["label"])
                self.assertEqual(windows[1]["start"], 42)

        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 18.0, f"TW-15 live regression test too slow: {elapsed:.2f}s")


if __name__ == "__main__":
    unittest.main()
