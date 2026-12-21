"""Honesty guards, anonymization proof, and dev-seed discovery tests for S1 (inventor/)."""

from __future__ import annotations

import ast
import json
import time
import unittest
from pathlib import Path
from typing import Any, Mapping, Sequence

from inventor.runner import InventorAgent, MethodConfig
from judges.integrity import verify_frozen_judges
from judges.noga01_hra_judge import (
    PHASE1_TASK_IDS,
    BudgetedSimulator,
    Noga01HraJudge,
    TaskHandle,
    _PortEvalSpec,
)
from sim.grid import Circuit

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_SIM_IMPORTS = ("simulate_bitboard", "simulate_reference")
FORBIDDEN_SEMANTIC_TOKENS = (
    "RESET",
    "MASK",
    "MUTE",
    "SEL",
    "CTRL",
    "C1",
    "C2",
    "A1",
    "A2",
    "E1_1",
    "E1_2",
    "E1_3",
    "E1_4",
    "E2_1",
    "E2_2",
    "E2_3",
    "E2_4",
    "E3_1",
    "E3_2",
    "E3_3",
    "E3_4",
)


def scan_inventor_for_free_simulations(source: str, rel_path: str) -> list[str]:
    """AST guard blocking direct simulator imports or .simulate() calls outside BudgetedSimulator."""
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if any(tok in alias.name for tok in FORBIDDEN_SIM_IMPORTS):
                    violations.append(f"{rel_path}:{node.lineno}: forbidden import {alias.name!r}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if any(tok in mod for tok in FORBIDDEN_SIM_IMPORTS):
                violations.append(f"{rel_path}:{node.lineno}: forbidden import-from {mod!r}")
            for alias in node.names:
                if any(tok in alias.name for tok in FORBIDDEN_SIM_IMPORTS):
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden imported symbol {alias.name!r}"
                    )
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "simulate":
                # Only permitted call site: self._budgeted_sim.simulate(...) inside inventor/adapter.py
                is_allowed_adapter_call = (
                    rel_path == "inventor/adapter.py"
                    and isinstance(node.func.value, ast.Attribute)
                    and isinstance(node.func.value.value, ast.Name)
                    and node.func.value.value.id == "self"
                    and node.func.value.attr == "_budgeted_sim"
                )
                if not is_allowed_adapter_call:
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden .simulate() call outside BudgetedSimulator"
                    )

    return violations


def scan_core_algorithm_for_semantic_leaks(source: str, rel_path: str) -> list[str]:
    """AST guard checking that discovery/search/composer/router never branch on task/port names."""
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value
            if val in FORBIDDEN_SEMANTIC_TOKENS:
                violations.append(f"{rel_path}:{node.lineno}: forbidden semantic literal {val!r}")
        elif isinstance(node, ast.Attribute) and node.attr in ("task_id", "family", "description"):
            violations.append(
                f"{rel_path}:{node.lineno}: forbidden access to semantic attribute .{node.attr}"
            )
    return violations


def _anonymize_task_handle(handle: TaskHandle) -> tuple[TaskHandle, dict[str, str], dict[str, str]]:
    """Clone TaskHandle with opaque anonymized task_id, family, description, and P*/Q* port keys."""
    in_map = {orig: f"P{i}" for i, orig in enumerate(handle.inputs.keys())}
    out_map = {orig: f"Q{i}" for i, orig in enumerate(handle.outputs.keys())}
    inv_in = {anon: orig for orig, anon in in_map.items()}

    anon_inputs = {in_map[k]: v for k, v in handle.inputs.items()}
    anon_outputs = {out_map[k]: v for k, v in handle.outputs.items()}

    anon_cases = tuple(
        {
            "case_id": f"anon_{idx:02d}",
            "kind": c["kind"],
            "inputs": {in_map[k]: tuple(v) for k, v in c["inputs"].items()},
            "meta": {},
        }
        for idx, c in enumerate(handle.public_cases)
    )

    def _wrap_mask_builder(orig_builder: Any) -> Any:
        def _wrapped(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
            restored = {
                "case_id": case["case_id"],
                "kind": case["kind"],
                "inputs": {inv_in[k]: v for k, v in case["inputs"].items()},
                "meta": case.get("meta", {}),
            }
            return orig_builder(restored, delta)

        return _wrapped

    anon_specs = tuple(
        _PortEvalSpec(
            port_name=out_map[sp.port_name],
            delta_min=sp.delta_min,
            delta_max=sp.delta_max,
            mask_builder=_wrap_mask_builder(sp.mask_builder),
        )
        for sp in handle._port_specs
    )

    anon_handle = TaskHandle(
        task_id="ANON",
        phase=handle.phase,
        family="ANON",
        width=handle.width,
        height=handle.height,
        inputs=anon_inputs,
        outputs=anon_outputs,
        max_sim_calls=handle.max_sim_calls,
        steps=handle.steps,
        public_cases=anon_cases,
        description="",
        _port_specs=anon_specs,
    )
    return anon_handle, in_map, out_map


def _de_anonymize_circuit(
    circuit: Circuit,
    in_map: dict[str, str],
    out_map: dict[str, str],
) -> Circuit:
    inv_in = {anon: orig for orig, anon in in_map.items()}
    inv_out = {anon: orig for orig, anon in out_map.items()}
    return Circuit(
        width=circuit.width,
        height=circuit.height,
        physics=circuit.physics,
        edges=set(circuit.edges),
        inputs={inv_in[k]: v for k, v in circuit.inputs.items()},
        outputs={inv_out[k]: v for k, v in circuit.outputs.items()},
        disabled=set(circuit.disabled),
    )


class TestS1HonestyGuards(unittest.TestCase):
    def test_ast_guard_no_free_simulations_and_no_semantic_leaks(self) -> None:
        inventor_dir = REPO_ROOT / "inventor"
        py_files = sorted(
            p for p in inventor_dir.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts
        )
        self.assertTrue(len(py_files) >= 6)

        sim_violations: list[str] = []
        sem_violations: list[str] = []
        core_algo_files = {
            "inventor/adapter.py",
            "inventor/base_search.py",
            "inventor/hra_discovery.py",
            "inventor/composer.py",
            "inventor/router.py",
        }

        for path in py_files:
            rel = path.relative_to(REPO_ROOT).as_posix()
            src = path.read_text(encoding="utf-8")
            sim_violations.extend(scan_inventor_for_free_simulations(src, rel))
            if rel in core_algo_files:
                sem_violations.extend(scan_core_algorithm_for_semantic_leaks(src, rel))

        self.assertEqual(sim_violations, [], f"Free simulation violations: {sim_violations}")
        self.assertEqual(sem_violations, [], f"Semantic leakage violations: {sem_violations}")

        # Self-test that guard catches synthetic violations
        self.assertTrue(
            scan_inventor_for_free_simulations(
                "from sim.grid import simulate_bitboard\n", "inventor/bad.py"
            )
        )
        self.assertTrue(
            scan_inventor_for_free_simulations(
                "def f(c): return c.simulate({'A': [1]})\n", "inventor/bad.py"
            )
        )

    def test_frozen_judges_remain_intact(self) -> None:
        ok, errors = verify_frozen_judges(REPO_ROOT)
        self.assertTrue(ok, f"Frozen manifest broken: {errors}")


class TestS1DevSeedDiscoveryAndAnonymization(unittest.TestCase):
    def test_empty_start_and_autonomous_phase1_discovery_on_dev_seed_7(self) -> None:
        judge = Noga01HraJudge()

        cfg_hra = MethodConfig("Inventor_HRA", "hra", enable_exapt=True, enable_residual=True)
        cfg_no_exapt = MethodConfig("Abl_NoExapt", "hra", enable_exapt=False, enable_residual=True)
        cfg_no_res = MethodConfig("Abl_NoResidual", "hra", enable_exapt=True, enable_residual=False)

        agent_hra = InventorAgent(cfg_hra, seed=7)
        agent_no_exapt = InventorAgent(cfg_no_exapt, seed=7)
        agent_no_res = InventorAgent(cfg_no_res, seed=7)

        # Strictly empty start
        self.assertEqual(len(agent_hra.library), 0)
        self.assertEqual(len(agent_no_exapt.library), 0)
        self.assertEqual(len(agent_no_res.library), 0)

        for agent in (agent_hra, agent_no_exapt, agent_no_res):
            for tid in PHASE1_TASK_IDS:
                h = judge.get_task_handle(tid)
                sim = judge.make_budgeted_simulator(tid)
                agent.solve_phase1_task(h, sim)

        # Inventor_HRA autonomously discovers BOTH MemoryBrick (rank >= 6) and InhibitBrick
        self.assertTrue(agent_hra.library.has_memory_ge6())
        self.assertTrue(agent_hra.library.has_inhibit())

        # Ablations strictly lack their disabled curiosity engine's brick
        self.assertFalse(agent_no_exapt.library.has_memory())
        self.assertTrue(agent_no_exapt.library.has_inhibit())

        self.assertTrue(agent_no_res.library.has_memory_ge6())
        self.assertFalse(agent_no_res.library.has_inhibit())

        # Anonymization test: rename task_id/family/description and all port names to P0/P1/Q0/Q1
        for tid in ("E1_2_mem8_reset", "E2_1_inhibit", "E2_4_demux", "E3_2_non_destructive_mute_mem8"):
            orig_handle = judge.get_task_handle(tid)
            anon_handle, in_map, out_map = _anonymize_task_handle(orig_handle)
            anon_sim = BudgetedSimulator(anon_handle)
            anon_circuit, meta = agent_hra.solve_phase2_task(anon_handle, anon_sim)
            self.assertTrue(
                meta["public_passed"],
                f"Inventor_HRA failed anonymized public check on {tid}: {meta}",
            )
            restored = _de_anonymize_circuit(anon_circuit, in_map, out_map)
            verdict = judge.submit(tid, restored, sim_calls_used=anon_sim.sim_calls)
            self.assertEqual(
                verdict.passed,
                1,
                f"Inventor_HRA failed hidden judge on anonymized {tid}: {verdict}",
            )

    def test_tw03_regression_seed101_subset(self) -> None:
        t0 = time.perf_counter()
        judge = Noga01HraJudge()
        cfg_hra = MethodConfig("Inventor_HRA", "hra", enable_exapt=True, enable_residual=True)
        agent = InventorAgent(cfg_hra, seed=101)
        self.assertEqual(len(agent.library), 0)

        for tid in PHASE1_TASK_IDS:
            h = judge.get_task_handle(tid)
            sim = judge.make_budgeted_simulator(tid)
            agent.solve_phase1_task(h, sim)

        self.assertTrue(agent.library.has_memory_ge6())
        self.assertTrue(agent.library.has_inhibit())

        e1_3_delta: int | None = None
        for tid in ("E1_3_mem12_reset", "E2_4_demux", "E3_3_masked_mem8_with_reset"):
            h = judge.get_task_handle(tid)
            sim = judge.make_budgeted_simulator(tid)
            circuit, _ = agent.solve_phase2_task(h, sim)
            verdict = judge.submit(tid, circuit, sim_calls_used=sim.sim_calls)
            self.assertEqual(verdict.passed, 1, f"TW-03 regression failed on {tid}: {verdict}")
            if tid == "E1_3_mem12_reset" and verdict.matched_delta is not None:
                e1_3_delta = verdict.matched_delta["B"]

        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 1.5, f"TW-03 regression test too slow: {elapsed:.3f}s")

        trace_path = REPO_ROOT / "artifacts" / "trace_s1_seed101_E1_3.json"
        self.assertTrue(trace_path.is_file(), "Missing trace_s1_seed101_E1_3.json")
        trace_data = json.loads(trace_path.read_text(encoding="utf-8"))
        seq_a = trace_data["inputs"]["A"]
        self.assertGreater(sum(seq_a), 0, "trace_s1_seed101_E1_3.json must have non-zero bits on A")

        windows = trace_data.get("readout_windows", [])
        self.assertEqual(len(windows), 3)
        self.assertIsNotNone(e1_3_delta)
        for idx, win in enumerate(windows):
            expected_start = e1_3_delta + idx * 12
            self.assertEqual(win["start"], expected_start)
            self.assertEqual(win["end"], expected_start + 11)


if __name__ == "__main__":
    unittest.main()
