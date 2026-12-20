"""Unit tests and AST isolation guard for frozen S0 judge (NOGA_01_HRA)."""

from __future__ import annotations

import ast
import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from judges._oracle_witnesses import build_all_witnesses
from judges.integrity import verify_frozen_judges
from judges.noga01_hra_judge import (
    ALL_TASK_IDS,
    PHASE1_TASK_IDS,
    PHASE2_TASK_IDS,
    BudgetedSimulator,
    BudgetExceededError,
    Noga01HraJudge,
)
from judges.s0_calibration import (
    build_destructive_reset_for_e3_2,
    build_linear_ceiling_candidates,
    run_positive_and_negative_controls,
    run_s0_random_hill_climber_on_task,
)
from sim.grid import Circuit, PhysicsConfig

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_IMPORT_TOKENS = ("_oracle_witnesses", "s0_calibration")
FORBIDDEN_ATTR_TOKENS = ("_hidden", "_PRIVATE_SPECS")


def scan_python_source_for_judge_leaks(source: str, filename: str = "<memory>") -> list[str]:
    """AST guard catching forbidden imports or private hidden-case accesses."""
    tree = ast.parse(source, filename=filename)
    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if any(tok in alias.name for tok in FORBIDDEN_IMPORT_TOKENS):
                    violations.append(f"{filename}:{node.lineno}: forbidden import {alias.name!r}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if any(tok in mod for tok in FORBIDDEN_IMPORT_TOKENS):
                violations.append(f"{filename}:{node.lineno}: forbidden import-from {mod!r}")
            for alias in node.names:
                if any(tok in alias.name for tok in FORBIDDEN_IMPORT_TOKENS) or any(
                    tok in alias.name for tok in FORBIDDEN_ATTR_TOKENS
                ):
                    violations.append(
                        f"{filename}:{node.lineno}: forbidden imported symbol {alias.name!r}"
                    )
        elif isinstance(node, ast.Attribute):
            if any(tok in node.attr for tok in FORBIDDEN_ATTR_TOKENS):
                violations.append(
                    f"{filename}:{node.lineno}: forbidden private attribute access .{node.attr}"
                )
        elif isinstance(node, ast.Name):
            if any(tok in node.id for tok in FORBIDDEN_ATTR_TOKENS):
                violations.append(f"{filename}:{node.lineno}: forbidden private name {node.id!r}")
        elif isinstance(node, ast.Call):
            # Catch dynamic getattr(..., "_hidden_cases") or import_module("judges._oracle_witnesses")
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    if any(tok in arg.value for tok in FORBIDDEN_IMPORT_TOKENS + FORBIDDEN_ATTR_TOKENS):
                        violations.append(
                            f"{filename}:{node.lineno}: forbidden string literal {arg.value!r} in call"
                        )

    return violations


class TestS0PositiveAndNegativeControls(unittest.TestCase):
    def setUp(self) -> None:
        self.judge = Noga01HraJudge()

    def test_oracle_witnesses_pass_4_of_4_and_12_of_12(self) -> None:
        witnesses = build_all_witnesses()
        self.assertEqual(set(witnesses.keys()), set(ALL_TASK_IDS))

        p1_passed = 0
        p2_passed = 0
        for tid in PHASE1_TASK_IDS:
            verdict = self.judge.submit(tid, witnesses[tid])
            self.assertTrue(verdict.public_passed, f"Public failed for {tid}")
            self.assertTrue(verdict.hidden_passed, f"Hidden failed for {tid}")
            self.assertEqual(verdict.passed, 1, f"Witness failed for {tid}: {verdict}")
            p1_passed += verdict.passed

        for tid in PHASE2_TASK_IDS:
            verdict = self.judge.submit(tid, witnesses[tid])
            self.assertTrue(verdict.public_passed, f"Public failed for {tid}")
            self.assertTrue(verdict.hidden_passed, f"Hidden failed for {tid}")
            self.assertEqual(verdict.passed, 1, f"Witness failed for {tid}: {verdict}")
            p2_passed += verdict.passed

        self.assertEqual(p1_passed, 4)
        self.assertEqual(p2_passed, 12)

    def test_negative_controls_empty_linear_and_destructive_e3_2(self) -> None:
        controls = run_positive_and_negative_controls(self.judge)

        self.assertEqual(controls["empty_circuit"]["phase1_passed"], 0)
        self.assertEqual(controls["empty_circuit"]["phase2_passed"], 0)
        self.assertEqual(controls["linear_ceiling"]["phase2_passed"], 0)
        self.assertEqual(controls["fake_destructive_e3_2"]["passed"], 0)

        # Double-check all LinearCeiling candidates really have in-degree <= 2
        lin_cands = build_linear_ceiling_candidates(self.judge)
        self.assertEqual(set(lin_cands.keys()), set(PHASE2_TASK_IDS))
        for tid, cands in lin_cands.items():
            self.assertTrue(len(cands) >= 1)
            for cand in cands:
                self.assertEqual(self.judge.submit(tid, cand).passed, 0)

        fake_e3_2 = build_destructive_reset_for_e3_2(self.judge)
        self.assertEqual(self.judge.submit("E3_2_non_destructive_mute_mem8", fake_e3_2).passed, 0)


class TestBudgetedSimulatorAndIsolation(unittest.TestCase):
    def setUp(self) -> None:
        self.judge = Noga01HraJudge()

    def test_task_handle_does_not_expose_hidden_cases(self) -> None:
        for tid in ALL_TASK_IDS:
            handle = self.judge.get_task_handle(tid)
            for attr in dir(handle):
                self.assertNotIn("hidden", attr.lower(), f"Leak on TaskHandle.{attr}")
            self.assertFalse(hasattr(handle, "_hidden_cases"))
            self.assertFalse(hasattr(handle, "hidden_cases"))

    def test_budget_enforced_strictly_at_max_sim_calls(self) -> None:
        handle = self.judge.get_task_handle("W1_clock6")
        tiny_handle = type(handle)(
            task_id=handle.task_id,
            phase=handle.phase,
            family=handle.family,
            width=handle.width,
            height=handle.height,
            inputs=dict(handle.inputs),
            outputs=dict(handle.outputs),
            max_sim_calls=5,
            steps=handle.steps,
            public_cases=handle.public_cases,
            description=handle.description,
            _port_specs=handle._port_specs,
        )
        sim = BudgetedSimulator(tiny_handle)
        empty = Circuit(
            width=handle.width,
            height=handle.height,
            physics=PhysicsConfig(),
            inputs=dict(handle.inputs),
            outputs=dict(handle.outputs),
        )
        for i in range(5):
            sim.simulate(empty, {"A": [0] * 128})
            self.assertEqual(sim.sim_calls, i + 1)
            self.assertEqual(sim.remaining_calls, 5 - (i + 1))

        with self.assertRaises(BudgetExceededError):
            sim.simulate(empty, {"A": [0] * 128})
        self.assertEqual(sim.sim_calls, 5)

        # Exceeded sim_calls_used rejected at submit time as well
        witness = build_all_witnesses()["W1_clock6"]
        rejected = self.judge.submit("W1_clock6", witness, sim_calls_used=handle.max_sim_calls + 1)
        self.assertEqual(rejected.passed, 0)

    def test_evaluate_public_early_stop_and_contract_validation(self) -> None:
        handle = self.judge.get_task_handle("E2_1_inhibit")
        sim = self.judge.make_budgeted_simulator("E2_1_inhibit")
        empty = Circuit(
            width=handle.width,
            height=handle.height,
            physics=PhysicsConfig(),
            inputs=dict(handle.inputs),
            outputs=dict(handle.outputs),
        )
        passed, acc, details = sim.evaluate_public(empty, early_stop=True)
        self.assertFalse(passed)
        self.assertLess(acc, 1.0)
        # Failing on case 0 consumes only 1 sim call instead of all 6 public cases
        self.assertEqual(sim.sim_calls, 1)
        self.assertEqual(details["early_stopped_at_case"], 0)

        # Disabled cells are strictly forbidden in constructed circuits
        with_disabled = empty.with_disabled({(2, 2)})
        with self.assertRaises(ValueError):
            sim.simulate(with_disabled, {"A": [0] * 128, "CTRL": [0] * 128})
        self.assertEqual(self.judge.submit("E2_1_inhibit", with_disabled).passed, 0)

    def test_hill_climber_smoke_respects_budget(self) -> None:
        handle = self.judge.get_task_handle("W1_clock6")
        small_handle = type(handle)(
            task_id=handle.task_id,
            phase=handle.phase,
            family=handle.family,
            width=handle.width,
            height=handle.height,
            inputs=dict(handle.inputs),
            outputs=dict(handle.outputs),
            max_sim_calls=40,
            steps=handle.steps,
            public_cases=handle.public_cases,
            description=handle.description,
            _port_specs=handle._port_specs,
        )
        sim = BudgetedSimulator(small_handle)
        cand, meta = run_s0_random_hill_climber_on_task(small_handle, sim, random.Random(101))
        self.assertLessEqual(sim.sim_calls, 40)
        self.assertEqual(meta["sim_calls"], sim.sim_calls)
        self.assertEqual(cand.disabled, set())


class TestFrozenManifestAndAstGuard(unittest.TestCase):
    def test_frozen_manifest_integrity_passes_and_detects_tampering(self) -> None:
        ok, errors = verify_frozen_judges(REPO_ROOT)
        self.assertTrue(ok, f"Frozen manifest verification failed: {errors}")
        self.assertEqual(errors, [])

        # Confirm tampering is detected in an isolated temporary copy
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_root = Path(tmp_str)
            shutil.copytree(REPO_ROOT / "judges", tmp_root / "judges")
            ok_copy, err_copy = verify_frozen_judges(tmp_root)
            self.assertTrue(ok_copy, f"Unmodified copy failed: {err_copy}")

            target = tmp_root / "judges" / "noga01_hra_judge.py"
            target.write_text(target.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8")
            ok_tampered, err_tampered = verify_frozen_judges(tmp_root)
            self.assertFalse(ok_tampered)
            self.assertTrue(any("SHA-256 mismatch" in msg for msg in err_tampered))

    def test_ast_guard_scans_inventor_and_catches_synthetic_leaks(self) -> None:
        inventor_dir = REPO_ROOT / "inventor"
        self.assertTrue(inventor_dir.is_dir())
        py_files = sorted(
            p for p in inventor_dir.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts
        )
        all_violations: list[str] = []
        for path in py_files:
            src = path.read_text(encoding="utf-8")
            all_violations.extend(
                scan_python_source_for_judge_leaks(src, path.relative_to(REPO_ROOT).as_posix())
            )
        self.assertEqual(all_violations, [], f"AST isolation guard violations: {all_violations}")

        # Self-verify that the AST guard catches forbidden imports and private field access
        bad_samples = [
            "import judges._oracle_witnesses\n",
            "from judges import s0_calibration\n",
            "def f(x): return x._hidden_cases\n",
            "from judges.noga01_hra_judge import _PRIVATE_SPECS\n",
            "def g(x): return getattr(x, '_hidden_cases')\n",
        ]
        for snippet in bad_samples:
            found = scan_python_source_for_judge_leaks(snippet, "<synthetic>")
            self.assertTrue(len(found) >= 1, f"AST guard missed violation in: {snippet!r}")

    def test_calibration_artifact_schema_if_present(self) -> None:
        cal_path = REPO_ROOT / "artifacts" / "s0_judge_calibration.json"
        if not cal_path.is_file():
            self.skipTest("Calibration artifact not generated yet.")
        data = json.loads(cal_path.read_text(encoding="utf-8"))
        self.assertEqual(data["controls"]["oracle_witness"]["phase1_passed"], 4)
        self.assertEqual(data["controls"]["oracle_witness"]["phase2_passed"], 12)
        self.assertEqual(data["controls"]["empty_circuit"]["phase2_passed"], 0)
        self.assertEqual(data["controls"]["linear_ceiling"]["phase2_passed"], 0)
        self.assertEqual(data["seeds"], [101, 102, 103, 104, 105])
        self.assertGreaterEqual(data["noise_calibration"]["pass_margin_pp"], 25.0)


if __name__ == "__main__":
    unittest.main()
