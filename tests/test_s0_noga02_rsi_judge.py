"""Unit tests and AST isolation guard for frozen S0 judge (NOGA_02_RSI)."""

from __future__ import annotations

import ast
import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from judges._oracle_witnesses_02 import build_all_witnesses_02
from judges.integrity import canonical_sha256, verify_frozen_judges
from judges.noga02_rsi_judge import (
    ALL_TASK_IDS,
    CONFIRMATORY_SEEDS_02,
    PHASE1_MAX_SIM_CALLS,
    PHASE1_TASK_IDS,
    PHASE2_MAX_SIM_CALLS,
    PHASE2_TASK_IDS,
    ROUND_IA_TASK_IDS,
    ROUND_IB_TASK_IDS,
    BudgetExceededError,
    Noga02RsiJudge,
    RsiBudgetedSimulator,
)
from judges.s0_calibration_02 import (
    build_fake_destructive_mute_r2_3,
    build_linear_ceiling_candidates_02,
    run_positive_and_negative_controls_02,
    run_s0_primitive_graph_mutator_on_task,
)
from sim.grid import Circuit, PhysicsConfig, SimulationResult

REPO_ROOT = Path(__file__).resolve().parent.parent

ORIGINAL_NOGA01_SHA256: dict[str, str] = {
    "judges/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "judges/_oracle_witnesses.py": "1fb73dde2052dad4f1dfe5f1b2520674cf42a2990a66959fc4c47bd78f283048",
    "judges/integrity.py": "177b3c2c95daf27599edffae6f41db5e16ace22b3288ac991278fa4da4112200",
    "judges/noga01_hra_judge.py": "5b2bba133c58c5bf2d517a90b211be97aacdb3ac1dff5d7844d141c8f1778b9d",
    "judges/s0_calibration.py": "95908a4d72edd8dc67eabe803cba81e47e8eda33f43c46019a13ea5ab9373671",
}

NEW_NOGA02_FILES: tuple[str, ...] = (
    "judges/_oracle_witnesses_02.py",
    "judges/noga02_rsi_judge.py",
    "judges/s0_calibration_02.py",
)

FORBIDDEN_RSI_IMPORT_TOKENS: tuple[str, ...] = (
    "_oracle_witnesses",
    "s0_calibration",
    "simulate_bitboard",
    "simulate_reference",
    "inventor.composer",
    "inventor.router",
    "inventor.hra_discovery",
)

FORBIDDEN_RSI_LEGACY_MODS: frozenset[str] = frozenset({"composer", "router", "hra_discovery"})

FORBIDDEN_RSI_PRIVATE_TOKENS: tuple[str, ...] = (
    "_hidden",
    "_PRIVATE_SPECS",
    "_private_eval_fn",
    "_port_specs",
)


def scan_rsi_source_for_violations(source: str, rel_path: str = "<memory>") -> list[str]:
    """Strict AST guard for future inventor/rsi/ package.

    Blocks:
    - imports of _oracle_witnesses*, s0_calibration*, simulate_bitboard, simulate_reference,
    - imports of legacy scaffold modules inventor.composer, inventor.router, inventor.hra_discovery,
    - private judge attribute/name accesses (_hidden, _PRIVATE_SPECS, _private_eval_fn, _port_specs),
    - direct .simulate(...) calls outside the designated RsiBudgetedSimulator adapter.
    """
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if any(tok in alias.name for tok in FORBIDDEN_RSI_IMPORT_TOKENS):
                    violations.append(f"{rel_path}:{node.lineno}: forbidden import {alias.name!r}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if any(tok in mod for tok in FORBIDDEN_RSI_IMPORT_TOKENS):
                violations.append(f"{rel_path}:{node.lineno}: forbidden import-from {mod!r}")
            # Relative imports like `from ..composer import ...` or `from .. import composer`
            if node.level > 0 and mod in FORBIDDEN_RSI_LEGACY_MODS:
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden relative import from legacy module {mod!r}"
                )
            for alias in node.names:
                if any(tok in alias.name for tok in FORBIDDEN_RSI_IMPORT_TOKENS) or any(
                    tok in alias.name for tok in FORBIDDEN_RSI_PRIVATE_TOKENS
                ):
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden imported symbol {alias.name!r}"
                    )
                if (mod == "inventor" or (node.level > 0 and mod == "")) and (
                    alias.name in FORBIDDEN_RSI_LEGACY_MODS
                ):
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden legacy scaffold import {alias.name!r}"
                    )
        elif isinstance(node, ast.Attribute):
            if any(tok in node.attr for tok in FORBIDDEN_RSI_PRIVATE_TOKENS):
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden private attribute access .{node.attr}"
                )
        elif isinstance(node, ast.Name):
            if any(tok in node.id for tok in FORBIDDEN_RSI_PRIVATE_TOKENS):
                violations.append(f"{rel_path}:{node.lineno}: forbidden private name {node.id!r}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "simulate":
                is_allowed_adapter_call = (
                    rel_path == "inventor/rsi/adapter.py"
                    and isinstance(node.func.value, ast.Attribute)
                    and isinstance(node.func.value.value, ast.Name)
                    and node.func.value.value.id == "self"
                    and node.func.value.attr in ("_budgeted_sim", "_sim")
                )
                if not is_allowed_adapter_call:
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden direct .simulate() call outside RsiBudgetedSimulator adapter"
                    )
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    if any(
                        tok in arg.value
                        for tok in FORBIDDEN_RSI_IMPORT_TOKENS + FORBIDDEN_RSI_PRIVATE_TOKENS
                    ):
                        violations.append(
                            f"{rel_path}:{node.lineno}: forbidden string literal {arg.value!r} in call"
                        )

    return violations


class TestNoga02ManifestAndImmutability(unittest.TestCase):
    def test_noga01_hashes_preserved_and_noga02_files_frozen(self) -> None:
        manifest_path = REPO_ROOT / "judges" / "FROZEN_MANIFEST.json"
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = manifest["files"]

        # 1) All 5 original NOGA_01_HRA hashes must be 100% unchanged in manifest and on disk
        for rel, expected_sha in ORIGINAL_NOGA01_SHA256.items():
            self.assertIn(rel, files, f"Original NOGA_01 file missing from manifest: {rel}")
            self.assertEqual(
                files[rel]["sha256_lf"],
                expected_sha,
                f"Manifest hash changed for original NOGA_01 file: {rel}",
            )
            self.assertEqual(
                canonical_sha256(REPO_ROOT / rel),
                expected_sha,
                f"On-disk hash changed for original NOGA_01 file: {rel}",
            )

        # 2) All 3 new NOGA_02_RSI files must be present and verified
        for rel in NEW_NOGA02_FILES:
            self.assertIn(rel, files, f"New NOGA_02 file missing from manifest: {rel}")
            self.assertEqual(canonical_sha256(REPO_ROOT / rel), files[rel]["sha256_lf"])

        ok, errors = verify_frozen_judges(REPO_ROOT)
        self.assertTrue(ok, f"Frozen manifest verification failed: {errors}")
        self.assertEqual(errors, [])

        # 3) Tampering with noga02_rsi_judge.py must be caught
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_root = Path(tmp_str)
            shutil.copytree(REPO_ROOT / "judges", tmp_root / "judges")
            ok_copy, err_copy = verify_frozen_judges(tmp_root)
            self.assertTrue(ok_copy, f"Unmodified copy failed: {err_copy}")

            target = tmp_root / "judges" / "noga02_rsi_judge.py"
            target.write_text(target.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8")
            ok_tampered, err_tampered = verify_frozen_judges(tmp_root)
            self.assertFalse(ok_tampered)
            self.assertTrue(any("SHA-256 mismatch" in msg for msg in err_tampered))


class TestNoga02PositiveAndNegativeControls(unittest.TestCase):
    def setUp(self) -> None:
        self.judge = Noga02RsiJudge()

    def test_oracle_witnesses_pass_8_of_8_and_12_of_12(self) -> None:
        witnesses = build_all_witnesses_02()
        self.assertEqual(len(ROUND_IA_TASK_IDS), 4)
        self.assertEqual(len(ROUND_IB_TASK_IDS), 4)
        self.assertEqual(len(PHASE1_TASK_IDS), 8)
        self.assertEqual(len(PHASE2_TASK_IDS), 12)
        self.assertEqual(set(witnesses.keys()), set(ALL_TASK_IDS))

        p1_passed = 0
        p2_passed = 0
        for tid in PHASE1_TASK_IDS:
            v = self.judge.submit(tid, witnesses[tid])
            self.assertTrue(v.public_passed, f"Public failed for {tid}")
            self.assertTrue(v.hidden_passed, f"Hidden failed for {tid}")
            self.assertEqual(v.passed, 1, f"Witness failed for {tid}: {v}")
            p1_passed += v.passed

        for tid in PHASE2_TASK_IDS:
            v = self.judge.submit(tid, witnesses[tid])
            self.assertTrue(v.public_passed, f"Public failed for {tid}")
            self.assertTrue(v.hidden_passed, f"Hidden failed for {tid}")
            self.assertEqual(v.passed, 1, f"Witness failed for {tid}: {v}")
            p2_passed += v.passed

        self.assertEqual(p1_passed, 8)
        self.assertEqual(p2_passed, 12)

    def test_negative_controls_empty_linear_and_fake_destructive_mute_r2_3(self) -> None:
        controls = run_positive_and_negative_controls_02(self.judge)
        self.assertEqual(controls["oracle_witness_02"]["phase1_passed"], 8)
        self.assertEqual(controls["oracle_witness_02"]["phase2_passed"], 12)
        self.assertEqual(controls["empty_circuit"]["phase1_passed"], 0)
        self.assertEqual(controls["empty_circuit"]["phase2_passed"], 0)
        self.assertEqual(controls["linear_ceiling"]["phase2_passed"], 0)
        self.assertEqual(controls["fake_destructive_mute_r2_3"]["passed"], 0)

        lin_cands = build_linear_ceiling_candidates_02(self.judge)
        self.assertEqual(set(lin_cands.keys()), set(PHASE2_TASK_IDS))
        # Verify R3_1 dual-loop without nonlinear mute fails
        self.assertGreaterEqual(len(lin_cands["R3_1_dual_loop_6_8_mute"]), 4)
        for tid, cands in lin_cands.items():
            for cand in cands:
                self.assertEqual(self.judge.submit(tid, cand).passed, 0)

        fake_r2_3 = build_fake_destructive_mute_r2_3(self.judge)
        self.assertEqual(self.judge.submit("R2_3_non_destructive_mute_mem6", fake_r2_3).passed, 0)


class TestRsiTaskHandleOpacityAndBudgetedSimulator(unittest.TestCase):
    def setUp(self) -> None:
        self.judge = Noga02RsiJudge()

    def test_rsi_task_handle_has_no_check_case_set_or_leaky_fields(self) -> None:
        allowed_in = {"P0", "P1", "P2"}
        allowed_out = {"Q0", "Q1"}
        forbidden_attrs = (
            "check_case_set",
            "_port_specs",
            "family",
            "description",
            "hidden",
            "_hidden_cases",
            "hidden_cases",
            "public_cases",
        )
        for tid in ALL_TASK_IDS:
            handle = self.judge.get_task_handle(tid)
            for attr in forbidden_attrs:
                self.assertFalse(hasattr(handle, attr), f"RsiTaskHandle must not expose {attr}")
            for attr in dir(handle):
                self.assertNotIn("hidden", attr.lower(), f"Leak on RsiTaskHandle.{attr}")
                self.assertNotIn("check_case_set", attr.lower())
            self.assertTrue(set(handle.inputs.keys()).issubset(allowed_in))
            self.assertTrue(set(handle.outputs.keys()).issubset(allowed_out))
            self.assertEqual(len(handle.public_inputs), 6)
            expected_budget = PHASE1_MAX_SIM_CALLS if tid in PHASE1_TASK_IDS else PHASE2_MAX_SIM_CALLS
            self.assertEqual(handle.max_sim_calls, expected_budget)

    def test_probe_case_and_evaluate_public_case_order_accounting(self) -> None:
        tid = "IA_1_clock6"
        witness = build_all_witnesses_02()[tid]
        handle = self.judge.get_task_handle(tid)
        empty = Circuit(
            width=handle.width,
            height=handle.height,
            physics=PhysicsConfig(),
            inputs=dict(handle.inputs),
            outputs=dict(handle.outputs),
        )

        # 1) probe_case costs strictly 1 sim_call and reports accurate viable_deltas
        sim = self.judge.make_budgeted_simulator(tid)
        res, ok_case, best_acc, viable = sim.probe_case(witness, 0)
        self.assertIsInstance(res, SimulationResult)
        self.assertTrue(ok_case)
        self.assertEqual(best_acc, 1.0)
        self.assertIn("Q0", viable)
        self.assertIn(8, viable["Q0"])
        self.assertEqual(sim.sim_calls, 1)

        # Case 5 is all-zero silence: empty circuit passes case 5 (1 sim_call)
        _, ok_sil, acc_sil, viable_sil = sim.probe_case(empty, 5)
        self.assertTrue(ok_sil)
        self.assertEqual(acc_sil, 1.0)
        self.assertEqual(len(viable_sil["Q0"]), 18)
        self.assertEqual(sim.sim_calls, 2)

        # Out-of-range case_index raises IndexError without charging budget
        with self.assertRaises(IndexError):
            sim.probe_case(empty, 6)
        self.assertEqual(sim.sim_calls, 2)

        # 2) evaluate_public respects case_order and charges exact executed calls
        # Put failing case 0 first -> stops at step 0 (1 call)
        sim_a = self.judge.make_budgeted_simulator(tid)
        passed_a, acc_a, det_a = sim_a.evaluate_public(empty, case_order=[0, 1, 2, 3, 4, 5], early_stop=True)
        self.assertFalse(passed_a)
        self.assertLess(acc_a, 1.0)
        self.assertEqual(sim_a.sim_calls, 1)
        self.assertEqual(det_a["early_stopped_at_step"], 0)
        self.assertEqual(det_a["early_stopped_at_case"], 0)
        self.assertEqual(det_a["output_active_bits"], 0)

        # Put silence case 5 first, failing case 0 second -> passes step 0, stops at step 1 (2 calls)
        sim_b = self.judge.make_budgeted_simulator(tid)
        passed_b, acc_b, det_b = sim_b.evaluate_public(empty, case_order=[5, 0, 1, 2, 3, 4], early_stop=True)
        self.assertFalse(passed_b)
        self.assertEqual(sim_b.sim_calls, 2)
        self.assertEqual(det_b["early_stopped_at_step"], 1)
        self.assertEqual(det_b["early_stopped_at_case"], 0)

        # Witness passes all 6 cases and consumes 6 sim_calls
        sim_w = self.judge.make_budgeted_simulator(tid)
        passed_w, acc_w, det_w = sim_w.evaluate_public(witness, case_order=[5, 4, 3, 2, 1, 0], early_stop=True)
        self.assertTrue(passed_w)
        self.assertEqual(acc_w, 1.0)
        self.assertEqual(sim_w.sim_calls, 6)
        self.assertEqual(det_w["matched_delta"], {"Q0": 8})

        # Invalid case_order (partial or duplicate) rejected before spending calls
        with self.assertRaises(ValueError):
            sim_w.evaluate_public(witness, case_order=[0, 1])
        with self.assertRaises(ValueError):
            sim_w.evaluate_public(witness, case_order=[0, 0, 1, 2, 3, 4])
        self.assertEqual(sim_w.sim_calls, 6)

    def test_hard_budget_and_disabled_cell_enforcement(self) -> None:
        handle = self.judge.get_task_handle("IA_2_inhibit_basic")
        tiny_handle = type(handle)(
            task_id=handle.task_id,
            phase=handle.phase,
            round_name=handle.round_name,
            width=handle.width,
            height=handle.height,
            inputs=dict(handle.inputs),
            outputs=dict(handle.outputs),
            max_sim_calls=4,
            steps=handle.steps,
            public_inputs=handle.public_inputs,
        )
        sim = RsiBudgetedSimulator(tiny_handle)
        empty = Circuit(
            width=handle.width,
            height=handle.height,
            physics=PhysicsConfig(),
            inputs=dict(handle.inputs),
            outputs=dict(handle.outputs),
        )
        for i in range(4):
            sim.probe_case(empty, i % 6)
            self.assertEqual(sim.sim_calls, i + 1)
            self.assertEqual(sim.remaining_calls, 4 - (i + 1))

        with self.assertRaises(BudgetExceededError):
            sim.probe_case(empty, 0)
        self.assertEqual(sim.sim_calls, 4)

        # Disabled cells rejected
        with_disabled = empty.with_disabled({(3, 3)})
        sim2 = self.judge.make_budgeted_simulator("IA_2_inhibit_basic")
        with self.assertRaises(ValueError):
            sim2.probe_case(with_disabled, 0)
        self.assertEqual(self.judge.submit("IA_2_inhibit_basic", with_disabled).passed, 0)

        # Over-budget submit rejected
        witness = build_all_witnesses_02()["IA_2_inhibit_basic"]
        over = self.judge.submit("IA_2_inhibit_basic", witness, sim_calls_used=handle.max_sim_calls + 1)
        self.assertEqual(over.passed, 0)

    def test_s0_mutator_smoke_respects_budget(self) -> None:
        handle = self.judge.get_task_handle("IA_1_clock6")
        small_handle = type(handle)(
            task_id=handle.task_id,
            phase=handle.phase,
            round_name=handle.round_name,
            width=handle.width,
            height=handle.height,
            inputs=dict(handle.inputs),
            outputs=dict(handle.outputs),
            max_sim_calls=35,
            steps=handle.steps,
            public_inputs=handle.public_inputs,
        )
        sim = RsiBudgetedSimulator(small_handle)
        cand, meta = run_s0_primitive_graph_mutator_on_task(small_handle, sim, random.Random(201))
        self.assertLessEqual(sim.sim_calls, 35)
        self.assertEqual(meta["sim_calls"], sim.sim_calls)
        self.assertEqual(cand.disabled, set())


class TestRsiAstGuardAndCalibrationArtifact(unittest.TestCase):
    def test_ast_guard_for_inventor_rsi_and_synthetic_violations(self) -> None:
        rsi_dir = REPO_ROOT / "inventor" / "rsi"
        if rsi_dir.is_dir():
            py_files = sorted(
                p for p in rsi_dir.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts
            )
            all_violations: list[str] = []
            for path in py_files:
                rel = path.relative_to(REPO_ROOT).as_posix()
                src = path.read_text(encoding="utf-8")
                all_violations.extend(scan_rsi_source_for_violations(src, rel))
            self.assertEqual(all_violations, [], f"RSI AST guard violations: {all_violations}")

        bad_samples = [
            ("import judges._oracle_witnesses_02\n", "inventor/rsi/engine.py"),
            ("from judges import _oracle_witnesses\n", "inventor/rsi/engine.py"),
            ("from judges import s0_calibration_02\n", "inventor/rsi/engine.py"),
            ("from sim.grid import simulate_bitboard\n", "inventor/rsi/engine.py"),
            ("from sim.grid import simulate_reference\n", "inventor/rsi/engine.py"),
            ("import inventor.composer\n", "inventor/rsi/engine.py"),
            ("from inventor import router\n", "inventor/rsi/engine.py"),
            ("from inventor.hra_discovery import discover\n", "inventor/rsi/engine.py"),
            ("from .. import composer\n", "inventor/rsi/engine.py"),
            ("from ..router import route\n", "inventor/rsi/engine.py"),
            ("def f(s): return s._private_eval_fn('probe', 0, {})\n", "inventor/rsi/engine.py"),
            ("def f(x): return x._hidden_cases\n", "inventor/rsi/engine.py"),
            ("from judges.noga02_rsi_judge import _PRIVATE_SPECS_02\n", "inventor/rsi/engine.py"),
            ("def f(c): return c.simulate({'P0': [1]})\n", "inventor/rsi/engine.py"),
            ("def g(x): return getattr(x, '_private_eval_fn')\n", "inventor/rsi/engine.py"),
        ]
        for snippet, rel in bad_samples:
            found = scan_rsi_source_for_violations(snippet, rel)
            self.assertTrue(len(found) >= 1, f"AST guard missed violation in: {snippet!r}")

        # Legitimate adapter call inside inventor/rsi/adapter.py is permitted
        ok_adapter = (
            "class RsiAdapter:\n"
            "    def run(self, c, inp):\n"
            "        return self._budgeted_sim.simulate(c, inp)\n"
        )
        self.assertEqual(
            scan_rsi_source_for_violations(ok_adapter, "inventor/rsi/adapter.py"),
            [],
        )

    def test_calibration_artifact_02_schema_and_controls(self) -> None:
        cal_path = REPO_ROOT / "artifacts" / "s0_noga02_calibration.json"
        self.assertTrue(cal_path.is_file(), "Missing artifacts/s0_noga02_calibration.json")
        data = json.loads(cal_path.read_text(encoding="utf-8"))
        self.assertEqual(data["seeds"], list(CONFIRMATORY_SEEDS_02))
        self.assertEqual(data["controls"]["oracle_witness_02"]["phase1_passed"], 8)
        self.assertEqual(data["controls"]["oracle_witness_02"]["phase2_passed"], 12)
        self.assertEqual(data["controls"]["empty_circuit"]["phase1_passed"], 0)
        self.assertEqual(data["controls"]["empty_circuit"]["phase2_passed"], 0)
        self.assertEqual(data["controls"]["linear_ceiling"]["phase2_passed"], 0)
        self.assertEqual(data["controls"]["fake_destructive_mute_r2_3"]["passed"], 0)
        self.assertGreaterEqual(data["noise_calibration"]["pass_margin_vs_b0_pp"], 25.0)
        self.assertEqual(len(data["noise_calibration"]["per_seed"]), 5)


if __name__ == "__main__":
    unittest.main()
