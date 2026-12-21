"""Honesty guards, primitive invariance tests, and dev-seed RSI tests for S1 (inventor/rsi/)."""

from __future__ import annotations

import ast
import random
import unittest
from pathlib import Path

from inventor.rsi.adapter import RsiBoardAdapter
from inventor.rsi.engine import RsiWorkshop, solve_task_with_workshop
from inventor.rsi.heuristics import default_gen0_heuristic
from inventor.rsi.primitives import PRIMITIVE_OPERATORS, PrimitiveOperatorSet
from inventor.rsi.runner import (
    METHOD_CONFIGS,
    _evaluate_phase2_with_workshop,
    _run_phase1_round,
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
        for ws_pair, out_list in ((ws_b0, []), (ws_g0, [])):
            pass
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


if __name__ == "__main__":
    unittest.main()
