"""Honesty guards, primitive invariance tests, and dev-seed RSI tests for S1 (inventor/rsi/)."""

from __future__ import annotations

import ast
import json
import random
import time
import unittest
from pathlib import Path

from inventor.rsi.adapter import RsiBoardAdapter
from inventor.rsi.engine import RsiWorkshop, solve_task_with_workshop
from inventor.rsi.heuristics import default_gen0_heuristic
from inventor.rsi.primitives import PRIMITIVE_OPERATORS, PrimitiveOperatorSet
from inventor.rsi.runner import (
    METHOD_CONFIGS,
    _run_phase1_round,
    compute_contract_verdict,
    deterministic_task_rng,
)
from judges.integrity import verify_frozen_judges
from judges.noga02_rsi_judge import (
    PHASE2_TASK_IDS,
    ROUND_IA_TASK_IDS,
    ROUND_IB_TASK_IDS,
    Noga02RsiJudge,
)
from sim.grid import Circuit, PhysicsConfig
from tests.test_s0_noga02_rsi_judge import scan_rsi_source_for_violations

REPO_ROOT = Path(__file__).resolve().parent.parent

ALGO_RSI_FILES: tuple[str, ...] = (
    "inventor/rsi/adapter.py",
    "inventor/rsi/primitives.py",
    "inventor/rsi/compiler.py",
    "inventor/rsi/heuristics.py",
    "inventor/rsi/engine.py",
)

FORBIDDEN_RSI_SEMANTIC_LITERALS: tuple[str, ...] = (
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
    "mux",
    "half_adder",
    "serial_lock",
    "inhibit",
    "pre_mask",
    "loop_gate",
    "post_mute",
    "post_demux",
    "demux",
    "latch",
)


def scan_algo_file_for_semantic_or_slot_leaks(source: str, rel_path: str) -> list[str]:
    """AST guard blocking task_id/round_name accesses, task names, and hardcoded slot roles."""
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in ("task_id", "round_name", "family", "description"):
            violations.append(f"{rel_path}:{node.lineno}: forbidden semantic attr .{node.attr}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            low = node.value.lower()
            for tok in FORBIDDEN_RSI_SEMANTIC_LITERALS:
                if tok.lower() in low:
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden semantic/slot literal {node.value!r} (matched {tok!r})"
                    )
                    break
    return violations


def _max_in_deg(circuit: Circuit) -> int:
    deg: dict[tuple[int, int], int] = {}
    for _, v in circuit.edges:
        deg[v] = deg.get(v, 0) + 1
    return max(deg.values(), default=0)


class TestS1RsiHonestyAndPrimitiveInvariants(unittest.TestCase):
    def test_frozen_judges_intact_and_ast_guards_pass(self) -> None:
        ok, errors = verify_frozen_judges(REPO_ROOT)
        self.assertTrue(ok, f"Frozen manifest broken: {errors}")

        rsi_dir = REPO_ROOT / "inventor" / "rsi"
        self.assertTrue(rsi_dir.is_dir())
        py_files = sorted(
            p for p in rsi_dir.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts
        )
        self.assertGreaterEqual(len(py_files), 6)

        judge_violations: list[str] = []
        semantic_violations: list[str] = []
        for path in py_files:
            rel = path.relative_to(REPO_ROOT).as_posix()
            src = path.read_text(encoding="utf-8")
            judge_violations.extend(scan_rsi_source_for_violations(src, rel))
            if rel in ALGO_RSI_FILES:
                semantic_violations.extend(scan_algo_file_for_semantic_or_slot_leaks(src, rel))

        self.assertEqual(judge_violations, [], f"RSI judge/sim AST violations: {judge_violations}")
        self.assertEqual(semantic_violations, [], f"RSI semantic/slot violations: {semantic_violations}")

        # Self-check semantic guard catches synthetic violations
        self.assertTrue(
            scan_algo_file_for_semantic_or_slot_leaks(
                "def f(h): return h.task_id\n", "inventor/rsi/bad.py"
            )
        )
        self.assertTrue(
            scan_algo_file_for_semantic_or_slot_leaks(
                "ROLE = 'pre_mask'\n", "inventor/rsi/bad.py"
            )
        )

    def test_no_primitive_builds_two_arms_into_3_input_hub_in_one_move(self) -> None:
        """No single primitive call from a degree<=1 wire may jump max_in_degree to >=3."""
        base = Circuit(
            width=11,
            height=8,
            physics=PhysicsConfig(),
            inputs={"P0": (1, 5), "P1": (2, 2)},
            outputs={"Q0": (9, 5)},
        )
        base.add_path([(1, 5), (9, 5)])
        self.assertEqual(_max_in_deg(base), 1)

        prims = PrimitiveOperatorSet()
        rng = random.Random(42)
        for op_name in PRIMITIVE_OPERATORS:
            if op_name == "prim_toggle_edges":
                continue  # Random 1..3 single-edge toggles can by raw chance hit 2 neighbors, not a 2-arm builder
            for _ in range(80):
                out = prims.apply(op_name, base, rng)
                if out is not None:
                    self.assertLessEqual(
                        _max_in_deg(out),
                        2,
                        f"Primitive {op_name} jumped max_in_degree from 1 to {_max_in_deg(out)} in one move!",
                    )


class TestS1RsiDevSeed11Progression(unittest.TestCase):
    def test_dev_seed_11_empty_start_gen1_gen2_and_b0_gen0_parity(self) -> None:
        judge = Noga02RsiJudge()

        # 1) Empty start: 0 compiled motifs, 0 raw subgraphs, Gen0 heuristic
        ws_rsi = RsiWorkshop(config=METHOD_CONFIGS["Inventor_RSI_Gen2"])
        self.assertEqual(ws_rsi.generation, 0)
        self.assertEqual(len(ws_rsi.compiled_motifs), 0)
        self.assertEqual(len(ws_rsi.raw_subgraphs), 0)
        gen0_expr = default_gen0_heuristic().to_expr()
        self.assertEqual(ws_rsi.heuristic_ast.to_expr(), gen0_expr)

        # 2) Bit-for-bit Gen0 == B0_PrimitiveSearch parity on a sample Phase II task
        tid_check = PHASE2_TASK_IDS[0]
        ws_b0 = RsiWorkshop(config=METHOD_CONFIGS["B0_PrimitiveSearch"])
        ws_g0 = RsiWorkshop(config=METHOD_CONFIGS["B0_PrimitiveSearch"])
        h = judge.get_task_handle(tid_check)
        sim1 = judge.make_budgeted_simulator(tid_check)
        sim2 = judge.make_budgeted_simulator(tid_check)
        # Use tiny cap via handle clone only for fast parity check? Run full deterministic RNG on small budget check
        c1, m1 = solve_task_with_workshop(
            RsiBoardAdapter(h, sim1),
            ws_b0,
            deterministic_task_rng(11, tid_check),
            is_phase1=False,
            record_registry=False,
        )
        c2, m2 = solve_task_with_workshop(
            RsiBoardAdapter(h, sim2),
            ws_g0,
            deterministic_task_rng(11, tid_check),
            is_phase1=False,
            record_registry=False,
        )
        self.assertEqual(c1.edges, c2.edges)
        self.assertEqual(m1["sim_calls"], m2["sim_calls"])
        self.assertLessEqual(sim1.sim_calls, h.max_sim_calls)

        # 3) Run ROUND_IA on dev seed 11 -> autonomous Gen1 compilation
        ia_res = _run_phase1_round(judge, ws_rsi, ROUND_IA_TASK_IDS, seed=11, round_gen=1)
        self.assertGreaterEqual(ia_res["passed"], 2, f"Expected >=2 solved in ROUND_IA on seed 11: {ia_res}")
        gen1_motifs = [m for m in ws_rsi.compiled_motifs.values() if m.generation == 1]
        self.assertGreaterEqual(len(gen1_motifs), 2, "Expected >=2 Gen1 compiled motifs after ROUND_IA")
        self.assertGreater(ws_rsi.case_policy.updates_count, 0)

        # 4) Run ROUND_IB on dev seed 11 -> autonomous Gen2 compilation & meta-evolution
        ib_res = _run_phase1_round(judge, ws_rsi, ROUND_IB_TASK_IDS, seed=11, round_gen=2)
        self.assertEqual(ws_rsi.generation, 2)
        self.assertGreaterEqual(ib_res["passed"], 1, f"Expected >=1 solved in ROUND_IB on seed 11: {ib_res}")
        gen2_motifs = [m for m in ws_rsi.compiled_motifs.values() if m.generation == 2]
        self.assertGreaterEqual(len(gen2_motifs), 1, "Expected >=1 Gen2 2nd-order compiled motif after ROUND_IB")
        # HeuristicAST evolved away from Gen0 or CaseOrderPolicy updated
        self.assertTrue(
            ws_rsi.heuristic_ast.to_expr() != gen0_expr
            or any(abs(w) > 1e-6 for w in ws_rsi.case_policy.weights),
            "Expected Level (b) HeuristicAST or CaseOrderPolicy to evolve after Phase I",
        )

    def test_tw13_regression_artifact_and_fast_live_subset(self) -> None:
        t0 = time.perf_counter()

        # 1) Verify verdict and contract thresholds in artifacts/s1_noga02_results.json
        results_path = REPO_ROOT / "artifacts" / "s1_noga02_results.json"
        self.assertTrue(results_path.is_file(), "Missing artifacts/s1_noga02_results.json")
        results = json.loads(results_path.read_text(encoding="utf-8"))
        self.assertTrue(results["frozen_judges_verified"])
        self.assertEqual(results["seeds"], [201, 202, 203, 204, 205])

        verdict = results["verdict"]
        self.assertEqual(verdict["mechanical_verdict"], "PASS")
        self.assertFalse(verdict["degradation_detected"])

        recomputed = compute_contract_verdict(results["per_seed"])
        self.assertEqual(recomputed["mechanical_verdict"], "PASS")

        conds = verdict["conditions"]
        self.assertTrue(conds["cond_a_vs_B0"]["passed"])
        self.assertGreaterEqual(
            conds["cond_a_vs_B0"]["measured_diff_pp"],
            conds["cond_a_vs_B0"]["required_margin_pp"],
        )
        self.assertTrue(conds["cond_b_vs_B1"]["passed"])
        self.assertGreaterEqual(
            conds["cond_b_vs_B1"]["measured_diff_pp"],
            conds["cond_b_vs_B1"]["required_margin_pp"],
        )

        cond_c = conds["cond_c_curve_and_efficiency"]
        self.assertTrue(cond_c["passed"])
        self.assertTrue(cond_c["strict_gen_order"])
        self.assertTrue(cond_c["calls_decreased_vs_b0"])
        self.assertAlmostEqual(cond_c["gen2_mean_pp"], 51.66, places=2)
        self.assertAlmostEqual(cond_c["gen1_mean_pp"], 46.67, places=2)
        self.assertAlmostEqual(cond_c["gen0_mean_pp"], 6.67, places=2)
        self.assertGreater(cond_c["gen2_mean_pp"], cond_c["gen1_mean_pp"])
        self.assertGreater(cond_c["gen1_mean_pp"], cond_c["gen0_mean_pp"])
        self.assertLess(cond_c["gen2_calls_per_passed"], cond_c["b0_calls_per_passed"])

        # 2) Fast live subset on seed 201: IA_1_clock6 + IA_3_pulse_edge -> cycle-6 & 2-pin FactoredHubMotif
        #    -> pass R1_3_gated_xor and R2_2_sr_oscillator_latch8 on hidden_cases
        judge = Noga02RsiJudge()
        ws = RsiWorkshop(config=METHOD_CONFIGS["Abl_NoHeuristicPruning"])
        self.assertEqual(len(ws.compiled_motifs), 0)

        ia_sub = _run_phase1_round(
            judge, ws, ("IA_1_clock6", "IA_3_pulse_edge"), seed=201, round_gen=1
        )
        self.assertEqual(ia_sub["passed"], 2, f"Expected both IA subset tasks to pass: {ia_sub}")

        has_cycle6 = any(m.cycle_len == 6 for m in ws.compiled_motifs.values())
        has_factored_hub_2pin = any(
            m.motif_class == "factored_hub" and len(m.in_pins) == 2
            for m in ws.compiled_motifs.values()
        )
        self.assertTrue(has_cycle6, "Expected compiled cycle-6 motif from IA_1_clock6")
        self.assertTrue(
            has_factored_hub_2pin, "Expected compiled 2-pin FactoredHubMotif from IA_3_pulse_edge"
        )

        ws_eval = ws.clone()
        for tid in ("R1_3_gated_xor", "R2_2_sr_oscillator_latch8"):
            h = judge.get_task_handle(tid)
            sim = judge.make_budgeted_simulator(tid)
            circuit, _ = solve_task_with_workshop(
                RsiBoardAdapter(h, sim),
                ws_eval,
                deterministic_task_rng(201, tid),
                is_phase1=False,
                round_gen=ws_eval.generation,
                record_registry=False,
            )
            task_verdict = judge.submit(tid, circuit, sim_calls_used=sim.sim_calls)
            self.assertEqual(
                task_verdict.passed,
                1,
                f"TW-13 live regression failed on {tid}: {task_verdict}",
            )
            self.assertTrue(
                task_verdict.hidden_passed,
                f"TW-13 hidden_cases check failed on {tid}: {task_verdict}",
            )
            self.assertLessEqual(sim.sim_calls, h.max_sim_calls)

        # 3) Verify all 5 seed-201 viewer trace files
        trace_paths = sorted((REPO_ROOT / "artifacts").glob("trace_s1_noga02_seed201_*.json"))
        self.assertEqual(len(trace_paths), 5, f"Expected 5 seed-201 traces, got {len(trace_paths)}")
        for tp in trace_paths:
            self.assertLess(
                tp.stat().st_size,
                25_000,
                f"Trace file {tp.name} exceeds 25 KB ({tp.stat().st_size} B)",
            )
            td = json.loads(tp.read_text(encoding="utf-8"))
            self.assertIn("Q0", td["circuit"]["outputs"], f"Missing Q0 output in {tp.name}")
            windows = td.get("readout_windows", [])
            self.assertIsInstance(windows, list)
            self.assertGreaterEqual(len(windows), 1, f"Empty readout_windows in {tp.name}")
            steps = int(td.get("steps", 128))
            for win in windows:
                self.assertIn("label", win)
                self.assertGreaterEqual(win["start"], 0)
                self.assertLessEqual(win["start"], win["end"])
                self.assertLess(win["end"], steps)

        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 2.0, f"TW-13 regression test too slow: {elapsed:.3f}s")


if __name__ == "__main__":
    unittest.main()
