"""Unit tests and AST isolation guard for frozen S0 judge (NOGA_03_CSD)."""

from __future__ import annotations

import ast
import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from inventor.rsi.adapter import RsiBoardAdapter
from judges._oracle_witnesses_03 import build_all_witnesses_03
from judges.integrity import canonical_sha256, verify_frozen_judges
from judges.noga03_csd_judge import (
    ALL_TASK_IDS,
    CONFIRMATORY_SEEDS_03,
    PHASE1_MAX_SIM_CALLS,
    PHASE1_TASK_IDS,
    PHASE2_MAX_SIM_CALLS,
    PHASE2_TASK_IDS,
    R4_COALITION_TASK_IDS,
    ROUND_IA_TASK_IDS,
    ROUND_IB_TASK_IDS,
    BudgetExceededError,
    CsdBudgetedSimulator,
    Noga03CsdJudge,
)
from judges.s0_calibration_03 import (
    build_fake_destructive_mute_r2_3,
    build_fake_destructive_mute_r4_2,
    build_fake_destructive_mute_r4_4,
    build_linear_ceiling_candidates_03,
    run_positive_and_negative_controls_03,
    run_s0_primitive_graph_mutator_on_task,
)
from sim.grid import Circuit, PhysicsConfig, SimulationResult

REPO_ROOT = Path(__file__).resolve().parent.parent

PRIOR_FROZEN_SHA256: dict[str, str] = {
    # 5 original NOGA_01_HRA files
    "judges/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "judges/_oracle_witnesses.py": "1fb73dde2052dad4f1dfe5f1b2520674cf42a2990a66959fc4c47bd78f283048",
    "judges/integrity.py": "177b3c2c95daf27599edffae6f41db5e16ace22b3288ac991278fa4da4112200",
    "judges/noga01_hra_judge.py": "5b2bba133c58c5bf2d517a90b211be97aacdb3ac1dff5d7844d141c8f1778b9d",
    "judges/s0_calibration.py": "95908a4d72edd8dc67eabe803cba81e47e8eda33f43c46019a13ea5ab9373671",
    # 3 frozen NOGA_02_RSI files
    "judges/_oracle_witnesses_02.py": "a264f0a8673253b3c102d1cb4c053a50569f0f9ac25869ca3eabbd28713dcd67",
    "judges/noga02_rsi_judge.py": "cdbaab1a400eecf41e3da193c8e0c345abec070dfde549b003ebab26d7406fa5",
    "judges/s0_calibration_02.py": "8ea450daef932c8b27e9a50ce9c08cbbfea1b8cfc6c0ec4456f220e15ba965e0",
}

NEW_NOGA03_FILES: tuple[str, ...] = (
    "judges/_oracle_witnesses_03.py",
    "judges/noga03_csd_judge.py",
    "judges/s0_calibration_03.py",
)

FORBIDDEN_CSD_IMPORT_TOKENS: tuple[str, ...] = (
    "_oracle_witnesses",
    "s0_calibration",
    "simulate_bitboard",
    "simulate_reference",
    "inventor.composer",
    "inventor.router",
    "inventor.hra_discovery",
)

FORBIDDEN_CSD_LEGACY_MODS: frozenset[str] = frozenset({"composer", "router", "hra_discovery"})

FORBIDDEN_CSD_PRIVATE_TOKENS: tuple[str, ...] = (
    "_hidden",
    "_PRIVATE_SPECS",
    "_private_eval_fn",
    "_port_specs",
)

FORBIDDEN_CSD_MANUAL_CANON_TOKEN = "_contract_symmetric_fork_neck"


def scan_csd_source_for_violations(source: str, rel_path: str = "<memory>") -> list[str]:
    """Strict AST guard for future inventor/csd/ package.

    Blocks:
    - imports of _oracle_witnesses*, s0_calibration*, simulate_bitboard, simulate_reference,
    - imports of legacy scaffold modules inventor.composer, inventor.router, inventor.hra_discovery,
    - private judge attribute/name accesses (_hidden, _PRIVATE_SPECS, _private_eval_fn, _port_specs),
    - direct .simulate(...) calls outside the designated CsdBudgetedSimulator adapter,
    - ANY import, definition, attribute, name, call, or string literal referencing
      _contract_symmetric_fork_neck.
    """
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []
    all_forbidden_tokens = (
        FORBIDDEN_CSD_IMPORT_TOKENS
        + FORBIDDEN_CSD_PRIVATE_TOKENS
        + (FORBIDDEN_CSD_MANUAL_CANON_TOKEN,)
    )

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if FORBIDDEN_CSD_MANUAL_CANON_TOKEN in node.name:
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden manual canonicalizer definition {node.name!r}"
                )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if any(tok in alias.name for tok in FORBIDDEN_CSD_IMPORT_TOKENS) or (
                    FORBIDDEN_CSD_MANUAL_CANON_TOKEN in alias.name
                ):
                    violations.append(f"{rel_path}:{node.lineno}: forbidden import {alias.name!r}")
                if alias.asname and FORBIDDEN_CSD_MANUAL_CANON_TOKEN in alias.asname:
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden import alias {alias.asname!r}"
                    )
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if any(tok in mod for tok in FORBIDDEN_CSD_IMPORT_TOKENS) or (
                FORBIDDEN_CSD_MANUAL_CANON_TOKEN in mod
            ):
                violations.append(f"{rel_path}:{node.lineno}: forbidden import-from {mod!r}")
            if node.level > 0 and mod in FORBIDDEN_CSD_LEGACY_MODS:
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden relative import from legacy module {mod!r}"
                )
            for alias in node.names:
                if any(tok in alias.name for tok in all_forbidden_tokens):
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden imported symbol {alias.name!r}"
                    )
                if alias.asname and FORBIDDEN_CSD_MANUAL_CANON_TOKEN in alias.asname:
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden imported alias {alias.asname!r}"
                    )
                if (mod == "inventor" or (node.level > 0 and mod == "")) and (
                    alias.name in FORBIDDEN_CSD_LEGACY_MODS
                ):
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden legacy scaffold import {alias.name!r}"
                    )
        elif isinstance(node, ast.Attribute):
            if any(tok in node.attr for tok in FORBIDDEN_CSD_PRIVATE_TOKENS) or (
                FORBIDDEN_CSD_MANUAL_CANON_TOKEN in node.attr
            ):
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden attribute access .{node.attr}"
                )
        elif isinstance(node, ast.Name):
            if any(tok in node.id for tok in FORBIDDEN_CSD_PRIVATE_TOKENS) or (
                FORBIDDEN_CSD_MANUAL_CANON_TOKEN in node.id
            ):
                violations.append(f"{rel_path}:{node.lineno}: forbidden identifier {node.id!r}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "simulate":
                is_allowed_adapter_call = (
                    rel_path == "inventor/csd/adapter.py"
                    and isinstance(node.func.value, ast.Attribute)
                    and isinstance(node.func.value.value, ast.Name)
                    and node.func.value.value.id == "self"
                    and node.func.value.attr in ("_budgeted_sim", "_sim")
                )
                if not is_allowed_adapter_call:
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden direct .simulate() call outside CsdBudgetedSimulator adapter"
                    )
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    if any(tok in arg.value for tok in all_forbidden_tokens):
                        violations.append(
                            f"{rel_path}:{node.lineno}: forbidden string literal {arg.value!r} in call"
                        )
            for kw in node.keywords:
                if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    if any(tok in kw.value.value for tok in all_forbidden_tokens):
                        violations.append(
                            f"{rel_path}:{node.lineno}: forbidden string literal {kw.value.value!r} in keyword arg"
                        )

    return violations


class TestNoga03ManifestAndImmutability(unittest.TestCase):
    def test_prior_8_hashes_preserved_and_noga03_files_frozen(self) -> None:
        manifest_path = REPO_ROOT / "judges" / "FROZEN_MANIFEST.json"
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = manifest["files"]

        # 1) All 8 prior hashes (5 NOGA_01_HRA + 3 NOGA_02_RSI) must be 100% unchanged
        self.assertEqual(len(PRIOR_FROZEN_SHA256), 8)
        for rel, expected_sha in PRIOR_FROZEN_SHA256.items():
            self.assertIn(rel, files, f"Prior frozen file missing from manifest: {rel}")
            self.assertEqual(
                files[rel]["sha256_lf"],
                expected_sha,
                f"Manifest hash changed for prior frozen file: {rel}",
            )
            self.assertEqual(
                canonical_sha256(REPO_ROOT / rel),
                expected_sha,
                f"On-disk hash changed for prior frozen file: {rel}",
            )

        # 2) All 3 new NOGA_03_CSD files must be present and verified (at least 11 files)
        for rel in NEW_NOGA03_FILES:
            self.assertIn(rel, files, f"New NOGA_03 file missing from manifest: {rel}")
            self.assertEqual(canonical_sha256(REPO_ROOT / rel), files[rel]["sha256_lf"])
        self.assertGreaterEqual(len(files), 11)

        ok, errors = verify_frozen_judges(REPO_ROOT)
        self.assertTrue(ok, f"Frozen manifest verification failed: {errors}")
        self.assertEqual(errors, [])

        # 3) Tampering with noga03_csd_judge.py must be detected
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_root = Path(tmp_str)
            shutil.copytree(REPO_ROOT / "judges", tmp_root / "judges")
            ok_copy, err_copy = verify_frozen_judges(tmp_root)
            self.assertTrue(ok_copy, f"Unmodified copy failed: {err_copy}")

            target = tmp_root / "judges" / "noga03_csd_judge.py"
            target.write_text(target.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8")
            ok_tampered, err_tampered = verify_frozen_judges(tmp_root)
            self.assertFalse(ok_tampered)
            self.assertTrue(any("SHA-256 mismatch" in msg for msg in err_tampered))


class TestNoga03PositiveAndNegativeControls(unittest.TestCase):
    def setUp(self) -> None:
        self.judge = Noga03CsdJudge()

    def test_oracle_witnesses_pass_8_of_8_and_16_of_16(self) -> None:
        witnesses = build_all_witnesses_03()
        self.assertEqual(len(ROUND_IA_TASK_IDS), 4)
        self.assertEqual(len(ROUND_IB_TASK_IDS), 4)
        self.assertEqual(len(PHASE1_TASK_IDS), 8)
        self.assertEqual(len(PHASE2_TASK_IDS), 16)
        self.assertEqual(len(R4_COALITION_TASK_IDS), 4)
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
        self.assertEqual(p2_passed, 16)

    def test_negative_controls_empty_linear_and_three_fake_destructive_mutes(self) -> None:
        controls = run_positive_and_negative_controls_03(self.judge)
        self.assertEqual(controls["oracle_witness_03"]["phase1_passed"], 8)
        self.assertEqual(controls["oracle_witness_03"]["phase2_passed"], 16)
        self.assertEqual(controls["oracle_witness_03"]["r4_coalition_passed"], 4)
        self.assertEqual(controls["empty_circuit"]["phase1_passed"], 0)
        self.assertEqual(controls["empty_circuit"]["phase2_passed"], 0)
        self.assertEqual(controls["linear_ceiling"]["phase2_passed"], 0)
        self.assertEqual(controls["fake_destructive_mute_r2_3"]["passed"], 0)
        self.assertEqual(controls["fake_destructive_mute_r4_2"]["passed"], 0)
        self.assertEqual(controls["fake_destructive_mute_r4_4"]["passed"], 0)

        lin_cands = build_linear_ceiling_candidates_03(self.judge)
        self.assertEqual(set(lin_cands.keys()), set(PHASE2_TASK_IDS))
        self.assertGreaterEqual(len(lin_cands["R1_2_mux_2to1"]), 8)
        self.assertGreaterEqual(len(lin_cands["R4_1_majority3_carry"]), 10)
        self.assertGreaterEqual(len(lin_cands["R3_1_dual_loop_6_8_mute"]), 6)
        self.assertGreaterEqual(len(lin_cands["R4_3_burst_011_detector"]), 5)
        for tid, cands in lin_cands.items():
            for cand in cands:
                self.assertEqual(self.judge.submit(tid, cand).passed, 0)

        self.assertEqual(
            self.judge.submit(
                "R2_3_non_destructive_mute_mem6",
                build_fake_destructive_mute_r2_3(self.judge),
            ).passed,
            0,
        )
        self.assertEqual(
            self.judge.submit(
                "R4_2_masked_mute_mem6",
                build_fake_destructive_mute_r4_2(self.judge),
            ).passed,
            0,
        )
        self.assertEqual(
            self.judge.submit(
                "R4_4_dual_muted_mem6_2out",
                build_fake_destructive_mute_r4_4(self.judge),
            ).passed,
            0,
        )


class TestCsdTaskHandleOpacityAndBudgetedSimulator(unittest.TestCase):
    def setUp(self) -> None:
        self.judge = Noga03CsdJudge()

    def test_csd_task_handle_has_no_check_case_set_or_leaky_fields(self) -> None:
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
                self.assertFalse(hasattr(handle, attr), f"CsdTaskHandle must not expose {attr}")
            for attr in dir(handle):
                self.assertNotIn("hidden", attr.lower(), f"Leak on CsdTaskHandle.{attr}")
                self.assertNotIn("check_case_set", attr.lower())
            self.assertTrue(set(handle.inputs.keys()).issubset(allowed_in))
            self.assertTrue(set(handle.outputs.keys()).issubset(allowed_out))
            self.assertEqual(len(handle.public_inputs), 6)
            expected_budget = PHASE1_MAX_SIM_CALLS if tid in PHASE1_TASK_IDS else PHASE2_MAX_SIM_CALLS
            self.assertEqual(handle.max_sim_calls, expected_budget)

    def test_probe_case_and_evaluate_public_accounting_and_rsi_baseline_compat(self) -> None:
        tid = "R4_1_majority3_carry"
        witness = build_all_witnesses_03()[tid]
        handle = self.judge.get_task_handle(tid)
        empty = Circuit(
            width=handle.width,
            height=handle.height,
            physics=PhysicsConfig(),
            inputs=dict(handle.inputs),
            outputs=dict(handle.outputs),
        )

        # 1) probe_case charges strictly 1 sim_call and reports accurate viable_deltas
        sim = self.judge.make_budgeted_simulator(tid)
        res, ok_case, best_acc, viable = sim.probe_case(witness, 0)
        self.assertIsInstance(res, SimulationResult)
        self.assertTrue(ok_case)
        self.assertEqual(best_acc, 1.0)
        self.assertIn("Q0", viable)
        self.assertIn(16, viable["Q0"])
        self.assertEqual(sim.sim_calls, 1)

        # Case 3 is single-port pulses (expected all-zero): empty passes case 3 (1 sim_call)
        _, ok_single, acc_single, viable_single = sim.probe_case(empty, 3)
        self.assertTrue(ok_single)
        self.assertEqual(acc_single, 1.0)
        self.assertEqual(len(viable_single["Q0"]), 26)
        self.assertEqual(sim.sim_calls, 2)

        # Out-of-range case_index rejected before charging budget
        with self.assertRaises(IndexError):
            sim.probe_case(empty, 6)
        self.assertEqual(sim.sim_calls, 2)

        # 2) evaluate_public respects case_order and exact executed call count
        sim_a = self.judge.make_budgeted_simulator(tid)
        passed_a, acc_a, det_a = sim_a.evaluate_public(empty, case_order=[0, 1, 2, 3, 4, 5], early_stop=True)
        self.assertFalse(passed_a)
        self.assertLess(acc_a, 1.0)
        self.assertEqual(sim_a.sim_calls, 1)
        self.assertEqual(det_a["early_stopped_at_step"], 0)
        self.assertEqual(det_a["early_stopped_at_case"], 0)
        self.assertEqual(det_a["output_active_bits"], 0)

        sim_b = self.judge.make_budgeted_simulator(tid)
        passed_b, _, det_b = sim_b.evaluate_public(empty, case_order=[3, 0, 1, 2, 4, 5], early_stop=True)
        self.assertFalse(passed_b)
        self.assertEqual(sim_b.sim_calls, 2)
        self.assertEqual(det_b["early_stopped_at_step"], 1)
        self.assertEqual(det_b["early_stopped_at_case"], 0)

        sim_w = self.judge.make_budgeted_simulator(tid)
        passed_w, acc_w, det_w = sim_w.evaluate_public(witness, case_order=[5, 4, 3, 2, 1, 0], early_stop=True)
        self.assertTrue(passed_w)
        self.assertEqual(acc_w, 1.0)
        self.assertEqual(sim_w.sim_calls, 6)
        self.assertEqual(det_w["matched_delta"], {"Q0": 16})

        with self.assertRaises(ValueError):
            sim_w.evaluate_public(witness, case_order=[0, 1])
        with self.assertRaises(ValueError):
            sim_w.evaluate_public(witness, case_order=[0, 0, 1, 2, 3, 4])
        self.assertEqual(sim_w.sim_calls, 6)

        # 3) Unmodified RsiBoardAdapter works cleanly with CsdTaskHandle & CsdBudgetedSimulator
        sim_compat = self.judge.make_budgeted_simulator("R4_4_dual_muted_mem6_2out")
        handle_compat = self.judge.get_task_handle("R4_4_dual_muted_mem6_2out")
        adapter = RsiBoardAdapter(handle_compat, sim_compat)  # type: ignore[arg-type]
        ok_compat, acc_compat, _ = adapter.evaluate_public(
            build_all_witnesses_03()["R4_4_dual_muted_mem6_2out"], early_stop=True
        )
        self.assertTrue(ok_compat)
        self.assertEqual(acc_compat, 1.0)
        self.assertEqual(adapter.sim_calls, 6)

    def test_hard_budget_and_disabled_cell_enforcement(self) -> None:
        handle = self.judge.get_task_handle("R4_3_burst_011_detector")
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
        sim = CsdBudgetedSimulator(tiny_handle)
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
        with_disabled = empty.with_disabled({(4, 4)})
        sim2 = self.judge.make_budgeted_simulator("R4_3_burst_011_detector")
        with self.assertRaises(ValueError):
            sim2.probe_case(with_disabled, 0)
        self.assertEqual(self.judge.submit("R4_3_burst_011_detector", with_disabled).passed, 0)

        # Over-budget submit rejected
        witness = build_all_witnesses_03()["R4_3_burst_011_detector"]
        over = self.judge.submit(
            "R4_3_burst_011_detector", witness, sim_calls_used=handle.max_sim_calls + 1
        )
        self.assertEqual(over.passed, 0)

    def test_s0_mutator_smoke_respects_budget(self) -> None:
        handle = self.judge.get_task_handle("R4_2_masked_mute_mem6")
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
        sim = CsdBudgetedSimulator(small_handle)
        cand, meta = run_s0_primitive_graph_mutator_on_task(small_handle, sim, random.Random(301))
        self.assertLessEqual(sim.sim_calls, 35)
        self.assertEqual(meta["sim_calls"], sim.sim_calls)
        self.assertEqual(cand.disabled, set())


class TestCsdAstGuardAndCalibrationArtifact(unittest.TestCase):
    def test_ast_guard_for_inventor_csd_and_synthetic_violations(self) -> None:
        csd_dir = REPO_ROOT / "inventor" / "csd"
        if csd_dir.is_dir():
            py_files = sorted(
                p for p in csd_dir.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts
            )
            all_violations: list[str] = []
            for path in py_files:
                rel = path.relative_to(REPO_ROOT).as_posix()
                src = path.read_text(encoding="utf-8")
                all_violations.extend(scan_csd_source_for_violations(src, rel))
            self.assertEqual(all_violations, [], f"CSD AST guard violations: {all_violations}")

        bad_samples = [
            ("import judges._oracle_witnesses_03\n", "inventor/csd/engine.py"),
            ("from judges import _oracle_witnesses_02\n", "inventor/csd/engine.py"),
            ("from judges import s0_calibration_03\n", "inventor/csd/engine.py"),
            ("from sim.grid import simulate_bitboard\n", "inventor/csd/engine.py"),
            ("from sim.grid import simulate_reference\n", "inventor/csd/engine.py"),
            ("import inventor.composer\n", "inventor/csd/engine.py"),
            ("from inventor import router\n", "inventor/csd/engine.py"),
            ("from inventor.hra_discovery import discover\n", "inventor/csd/engine.py"),
            ("from .. import composer\n", "inventor/csd/engine.py"),
            ("from ..router import route\n", "inventor/csd/engine.py"),
            ("def f(s): return s._private_eval_fn('probe', 0, {})\n", "inventor/csd/engine.py"),
            ("def f(x): return x._hidden_cases\n", "inventor/csd/engine.py"),
            ("from judges.noga03_csd_judge import _PRIVATE_SPECS_03\n", "inventor/csd/engine.py"),
            ("def f(c): return c.simulate({'P0': [1]})\n", "inventor/csd/engine.py"),
            ("def g(x): return getattr(x, '_private_eval_fn')\n", "inventor/csd/engine.py"),
            # Manual 3-input canonicalizer strictly forbidden in inventor/csd/
            (
                "from inventor.rsi.compiler import _contract_symmetric_fork_neck\n",
                "inventor/csd/compiler.py",
            ),
            (
                "def _contract_symmetric_fork_neck(a, b):\n    return a, b\n",
                "inventor/csd/compiler.py",
            ),
            (
                "def f(a, b): return _contract_symmetric_fork_neck(a, b)\n",
                "inventor/csd/compiler.py",
            ),
            (
                "def f(mod): return mod._contract_symmetric_fork_neck()\n",
                "inventor/csd/compiler.py",
            ),
            (
                "def g(mod): return getattr(mod, '_contract_symmetric_fork_neck')\n",
                "inventor/csd/compiler.py",
            ),
        ]
        for snippet, rel in bad_samples:
            found = scan_csd_source_for_violations(snippet, rel)
            self.assertTrue(len(found) >= 1, f"AST guard missed violation in: {snippet!r}")

        # Legitimate adapter call inside inventor/csd/adapter.py is permitted
        ok_adapter = (
            "class CsdAdapter:\n"
            "    def run(self, c, inp):\n"
            "        return self._budgeted_sim.simulate(c, inp)\n"
        )
        self.assertEqual(
            scan_csd_source_for_violations(ok_adapter, "inventor/csd/adapter.py"),
            [],
        )

    def test_calibration_artifact_03_schema_and_controls(self) -> None:
        cal_path = REPO_ROOT / "artifacts" / "s0_noga03_calibration.json"
        self.assertTrue(cal_path.is_file(), "Missing artifacts/s0_noga03_calibration.json")
        data = json.loads(cal_path.read_text(encoding="utf-8"))
        self.assertEqual(data["seeds"], list(CONFIRMATORY_SEEDS_03))
        self.assertEqual(data["controls"]["oracle_witness_03"]["phase1_passed"], 8)
        self.assertEqual(data["controls"]["oracle_witness_03"]["phase2_passed"], 16)
        self.assertEqual(data["controls"]["oracle_witness_03"]["r4_coalition_passed"], 4)
        self.assertEqual(data["controls"]["empty_circuit"]["phase1_passed"], 0)
        self.assertEqual(data["controls"]["empty_circuit"]["phase2_passed"], 0)
        self.assertEqual(data["controls"]["linear_ceiling"]["phase2_passed"], 0)
        self.assertEqual(data["controls"]["fake_destructive_mute_r2_3"]["passed"], 0)
        self.assertEqual(data["controls"]["fake_destructive_mute_r4_2"]["passed"], 0)
        self.assertEqual(data["controls"]["fake_destructive_mute_r4_4"]["passed"], 0)
        self.assertGreaterEqual(data["noise_calibration"]["pass_margin_vs_b0_pp"], 35.0)
        self.assertEqual(len(data["noise_calibration"]["per_seed"]), 5)


if __name__ == "__main__":
    unittest.main()
