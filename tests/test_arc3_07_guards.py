"""S0.1 AST/Isolation Guards, Offline Scorecard Scale Assertion, and S0 Tests for NOGA_07_ARC3_OMM."""

from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path
from typing import Any

import numpy as np

from judges.arc3_broker import (
    Arc3OfflineBroker,
    compute_official_rhae_from_levels,
)
from judges.arc3_synth_moore import SynthMoore3LevelGame
from judges.judge_07_arc3 import (
    ARC3_07_FROZEN_REL_PATHS,
    ARC3_PKG_DIR,
    DEV_VAULT_DIR,
    MANIFEST_07_PATH,
    S0_CALIBRATION_07_PATH,
    check_confirm_preconditions_07,
    compute_contract_verdict_07,
    evaluate_hidden_register_causal_mdl,
    evaluate_transfer_godel_mdl,
    load_arc3_07_splits,
    run_confirmatory_exam_07,
    run_s0_1_scorecard_scale_assertion,
    run_s0_2_positive_control,
    run_s0_3_negative_control,
    verify_arc3_07_splits_and_isolation,
    verify_full_arc3_07_manifest,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_IMPORT_ROOTS_07: frozenset[str] = frozenset(
    {
        "arc_agi",
        "arcengine",
        "judges",
        "os",
        "sys",
        "pathlib",
        "io",
        "shutil",
        "glob",
        "subprocess",
        "socket",
        "urllib",
        "http",
        "ctypes",
        "importlib",
        "inspect",
        "gc",
        "pickle",
        "marshal",
        "builtins",
        "torch",
    }
)

FORBIDDEN_CALL_OR_NAME_07: frozenset[str] = frozenset(
    {
        "deepcopy",
        "open",
        "eval",
        "exec",
        "compile",
        "__import__",
        "getattr",
        "setattr",
        "vars",
        "globals",
        "locals",
    }
)

FORBIDDEN_ATTR_NAMES_07: frozenset[str] = frozenset(
    {
        "deepcopy",
        "__dict__",
        "__class__",
        "__closure__",
        "__subclasses__",
    }
)

FORBIDDEN_SENSITIVE_SUBSTRINGS_07: tuple[str, ...] = (
    ".arc3_offline_vault",
    ".arc3_exam_vault",
    "EXAM_ARC3",
    "level_baseline_actions",
    "arcprize.org",
    "ARC_API_KEY",
)


def _all_25_game_ids() -> tuple[str, ...]:
    splits = load_arc3_07_splits()
    return tuple(sorted(set(splits["DEV_ARC3"]) | set(splits["EXAM_ARC3"])))


def scan_arc3_source_for_violations(source: str, *, rel_path: str = "<memory>") -> list[str]:
    """Static AST & string-literal guard for future inventor/arc3/ code (PRE_07 §6 S0.1)."""
    violations: list[str] = []
    tree = ast.parse(source, filename=rel_path)
    all_game_ids = _all_25_game_ids()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in FORBIDDEN_IMPORT_ROOTS_07:
                    violations.append(f"{rel_path}:{node.lineno}: forbidden import '{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                violations.append(f"{rel_path}:{node.lineno}: forbidden relative import")
            mod = node.module or ""
            root = mod.split(".", 1)[0]
            if root in FORBIDDEN_IMPORT_ROOTS_07:
                violations.append(f"{rel_path}:{node.lineno}: forbidden from-import '{mod}'")
            if root == "copy":
                for alias in node.names:
                    if alias.name == "deepcopy" or alias.name == "*":
                        violations.append(f"{rel_path}:{node.lineno}: forbidden copy.deepcopy import")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALL_OR_NAME_07:
                violations.append(f"{rel_path}:{node.lineno}: forbidden call '{node.func.id}()'")
            elif isinstance(node.func, ast.Attribute) and node.func.attr in FORBIDDEN_ATTR_NAMES_07:
                violations.append(f"{rel_path}:{node.lineno}: forbidden attr call '.{node.func.attr}()'")
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_CALL_OR_NAME_07 or node.id in FORBIDDEN_ATTR_NAMES_07:
                violations.append(f"{rel_path}:{node.lineno}: forbidden identifier '{node.id}'")
        elif isinstance(node, ast.Attribute):
            if node.attr in FORBIDDEN_ATTR_NAMES_07:
                violations.append(f"{rel_path}:{node.lineno}: forbidden attribute '.{node.attr}'")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            sval = node.value
            for gid in all_game_ids:
                if gid in sval:
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden hardcoded ARC-AGI-3 game_id '{gid}'"
                    )
            for tok in FORBIDDEN_SENSITIVE_SUBSTRINGS_07:
                if tok in sval:
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden sensitive literal '{tok}'"
                    )

    return violations


def scan_arc3_package(pkg_dir: Path = ARC3_PKG_DIR) -> dict[str, Any]:
    """Scan all Python files in inventor/arc3/ (or confirm clean S0 absence when directory not created yet)."""
    if not pkg_dir.exists():
        return {
            "ok": True,
            "s0_clean_absent": True,
            "files_scanned": 0,
            "violations": [],
        }
    py_files = sorted(pkg_dir.rglob("*.py"))
    violations: list[str] = []
    for pf in py_files:
        rel = pf.relative_to(REPO_ROOT).as_posix()
        src = pf.read_text(encoding="utf-8")
        violations.extend(scan_arc3_source_for_violations(src, rel_path=rel))
    return {
        "ok": len(violations) == 0,
        "s0_clean_absent": False,
        "files_scanned": len(py_files),
        "violations": violations,
    }


class TestArc307S0GuardsAndInstruments(unittest.TestCase):
    """Comprehensive S0 verification suite for NOGA_07_ARC3_OMM."""

    def test_01_ast_guard_allows_clean_stdlib_numpy_and_blocks_all_forbidden_patterns(self) -> None:
        clean_src = (
            "from __future__ import annotations\n"
            "import math\n"
            "import random\n"
            "from collections import deque\n"
            "import numpy as np\n"
            "def step_model(frame: np.ndarray) -> int:\n"
            "    return int(np.count_nonzero(frame)) + math.floor(1.5)\n"
        )
        self.assertEqual(scan_arc3_source_for_violations(clean_src, rel_path="clean.py"), [])

        # Every forbidden import root must be caught
        for mod in sorted(FORBIDDEN_IMPORT_ROOTS_07):
            v1 = scan_arc3_source_for_violations(f"import {mod}\n", rel_path="bad_imp.py")
            self.assertTrue(v1, f"Expected violation for 'import {mod}'")
            v2 = scan_arc3_source_for_violations(f"from {mod} import something\n", rel_path="bad_from.py")
            self.assertTrue(v2, f"Expected violation for 'from {mod} import ...'")

        # Forbidden calls & attributes (copy.deepcopy, introspection, exec/eval, dunder leaks)
        bad_snippets = [
            "import copy\nx = copy.deepcopy(a)\n",
            "from copy import deepcopy\nx = deepcopy(a)\n",
            "f = open('x.txt')\n",
            "x = eval('1+1')\n",
            "exec('pass')\n",
            "compile('1', 'a', 'eval')\n",
            "__import__('os')\n",
            "getattr(obj, 'env')\n",
            "setattr(obj, 'x', 1)\n",
            "vars(obj)\n",
            "globals()\n",
            "locals()\n",
            "x = obj.__dict__\n",
            "x = obj.__class__.__subclasses__()\n",
            "x = fn.__closure__\n",
        ]
        for snip in bad_snippets:
            v = scan_arc3_source_for_violations(snip, rel_path="bad_snip.py")
            self.assertTrue(v, f"Expected AST violation for snippet: {snip!r}")

        # Forbidden game ID literals (check both DEV_ARC3 and EXAM_ARC3!)
        splits = load_arc3_07_splits()
        for gid in (splits["DEV_ARC3"][0], splits["DEV_ARC3"][-1], splits["EXAM_ARC3"][0], splits["EXAM_ARC3"][-1]):
            v = scan_arc3_source_for_violations(f"TARGET = 'prefix_{gid}_suffix'\n", rel_path="bad_gid.py")
            self.assertTrue(v, f"Expected violation for hardcoded game_id {gid!r}")

    def test_02_current_repo_arc3_package_guard_clean(self) -> None:
        res = scan_arc3_package(ARC3_PKG_DIR)
        self.assertTrue(res["ok"], f"Unexpected AST violations: {res['violations']}")

    def test_03_splits_disjointness_and_physical_exam_isolation(self) -> None:
        iso = verify_arc3_07_splits_and_isolation(allow_exam_vault=False)
        self.assertTrue(iso["ok"], f"Isolation errors: {iso['errors']}")
        self.assertEqual(iso["dev_count"], 10)
        self.assertEqual(iso["exam_count"], 15)
        self.assertEqual(iso["total_public_games"], 25)
        self.assertEqual(iso["overlap_count"], 0)
        self.assertEqual(iso["offline_dev_vault_count"], 10)
        self.assertFalse(iso["exam_vault_exists"])
        self.assertEqual(iso["exam_arc3_runs_executed"], 0)

    def test_04_broker_isolation_immutability_and_reset_blocking(self) -> None:
        splits = load_arc3_07_splits()
        broker = Arc3OfflineBroker(
            environments_dir=DEV_VAULT_DIR,
            forbidden_game_ids=set(splits["EXAM_ARC3"]),
            max_actions_per_game=10,
            max_wall_sec_per_game=45.0,
        )
        # Opening an EXAM game must raise PermissionError immediately
        with self.assertRaises(PermissionError):
            broker.open_offline_episode(splits["EXAM_ARC3"][0], episode_idx=99, seed=71)

        # Open a DEV game and verify opaque handle + blocked env.reset() + deep-copied int8 frames
        gid = splits["DEV_ARC3"][0]
        h = broker.open_offline_episode(gid, episode_idx=0, seed=71, max_actions=5)
        try:
            self.assertFalse(hasattr(h, "env"))
            self.assertFalse(hasattr(h, "game_id"))
            self.assertNotIn(gid, repr(h))
            self.assertNotIn("env", dir(h))
            self.assertNotIn("game_id", dir(h))

            with self.assertRaises(PermissionError):
                h.reset()

            obs0 = h.observe()
            self.assertGreaterEqual(len(obs0.frames), 1)
            self.assertEqual(obs0.frames[0].shape, (64, 64))
            self.assertEqual(obs0.frames[0].dtype, np.int8)

            # Mutating returned frame copy MUST NOT mutate broker state
            orig_val = int(obs0.frames[0][0, 0])
            obs0.frames[0][0, 0] = np.int8((orig_val + 1) % 16)
            obs0_again = h.observe()
            self.assertEqual(int(obs0_again.frames[0][0, 0]), orig_val)

            # Execute 2 actions + 1 GameAction.RESET + 2 actions = 5 (budget exhausted), runs_count == 1
            a0 = obs0.available_actions[0]
            h.step(a0)
            h.step(a0)
            h.request_reset()
            h.step(a0)
            obs_end = h.step(a0)
            self.assertTrue(obs_end.budget_exhausted)
            self.assertEqual(h.actions_used, 5)
            # Extra step after budget exhausted does NOT increment actions_used
            obs_extra = h.step(a0)
            self.assertTrue(obs_extra.budget_exhausted)
            self.assertEqual(h.actions_used, 5)
        finally:
            summary = broker.close_episode(h)

        self.assertEqual(summary.scorecard_runs_count, 1)
        self.assertEqual(summary.actions_used, 5)
        self.assertEqual(summary.scorecard_actions, 5)
        self.assertEqual(summary.resets_called, 1)

    def test_05_s0_1_offline_scorecard_rhae_scale_and_formula(self) -> None:
        res = run_s0_1_scorecard_scale_assertion()
        self.assertTrue(res["passed"], f"Scorecard scale assertion failed: {res}")
        # Verify at least one check exercised the 1.15 cap on level_scores while game RHAE stays 0..100
        self.assertTrue(any(c["has_cap_115_triggered"] for c in res["checks"]))

        # Verify pure formula edge cases
        score_perf, lvls_perf = compute_official_rhae_from_levels([5, 6, 7], [10, 12, 14], 3)
        self.assertAlmostEqual(score_perf, 100.0, places=6)
        for v in lvls_perf:
            self.assertAlmostEqual(v, 115.0, places=6)

    def test_06_s0_2_positive_and_s0_3_negative_controls(self) -> None:
        s02 = run_s0_2_positive_control()
        sample_trans = s02.pop("_sample_transitions")
        self.assertTrue(s02["passed"], f"S0.2 positive control failed: {s02}")
        self.assertTrue(s02["level1_trajectory_identical"])
        self.assertTrue(s02["hidden_register_promoted"])
        self.assertGreaterEqual(s02["rsi_frame_prediction_accuracy"], 0.95)
        self.assertGreaterEqual(s02["levels_2_3_action_ratio"], 2.0)

        s03 = run_s0_3_negative_control(sample_trans)
        self.assertTrue(s03["passed"], f"S0.3 negative control failed: {s03}")
        self.assertEqual(s03["promoted_hidden_registers"], 0)
        self.assertEqual(s03["promoted_macro_skills"], 0)
        self.assertTrue(s03["rollback_verified"])

    def test_07_confirm_blocker_and_mechanical_verdict_calculator(self) -> None:
        # Must refuse --confirm in S0 even if flag is set
        pre = check_confirm_preconditions_07(acknowledge_single_shot=True, check_manifest=False)
        self.assertFalse(pre["allowed"])
        with self.assertRaises(PermissionError):
            run_confirmatory_exam_07(acknowledge_single_shot=True)

        # Synthetic verdict checks (§4.1 PASS, §4.2 ŚMIERĆ, §4.3 NIEROZSTRZYGNIĘTE)
        v_pass = compute_contract_verdict_07(
            full_rhae=7.5,
            b1_rhae=3.0,
            a1_rhae=5.0,
            full_mean_levels_total=10.0,
            full_games_reaching_l2=4.0,
            full_l2plus_levels_delta_vs_a1=2.5,
            paired_l2plus_action_reduction_frac=0.10,
            sigma_seed=0.40,
        )
        self.assertEqual(v_pass["verdict"], "PASS")

        v_death_abs = compute_contract_verdict_07(
            full_rhae=2.9,
            b1_rhae=0.5,
            a1_rhae=1.5,
            full_mean_levels_total=5.0,
            full_games_reaching_l2=1.0,
            full_l2plus_levels_delta_vs_a1=1.0,
            paired_l2plus_action_reduction_frac=0.0,
            sigma_seed=0.40,
        )
        self.assertEqual(v_death_abs["verdict"], "ŚMIERĆ")

        v_death_reg = compute_contract_verdict_07(
            full_rhae=4.0,
            b1_rhae=1.0,
            a1_rhae=4.8,
            full_mean_levels_total=6.0,
            full_games_reaching_l2=2.0,
            full_l2plus_levels_delta_vs_a1=0.0,
            paired_l2plus_action_reduction_frac=0.0,
            sigma_seed=0.40,
        )
        self.assertEqual(v_death_reg["verdict"], "ŚMIERĆ")

        v_grey = compute_contract_verdict_07(
            full_rhae=5.5,
            b1_rhae=2.5,
            a1_rhae=4.0,
            full_mean_levels_total=7.0,
            full_games_reaching_l2=2.0,
            full_l2plus_levels_delta_vs_a1=1.0,
            paired_l2plus_action_reduction_frac=0.15,
            sigma_seed=0.40,
        )
        self.assertEqual(v_grey["verdict"], "NIEROZSTRZYGNIĘTE")

    def test_08_frozen_manifest_07_and_calibration_artifact_integrity(self) -> None:
        if not MANIFEST_07_PATH.is_file():
            self.skipTest("FROZEN_MANIFEST_07.json not frozen yet")
        m_res = verify_full_arc3_07_manifest()
        self.assertTrue(m_res["ok"], f"Manifest verification errors: {m_res['errors']}")
        self.assertTrue(m_res["prior_manifest_ok"])
        self.assertTrue(m_res["hoops06_manifest_ok"])
        self.assertEqual(set(m_res["manifest_07_checked"].keys()), set(ARC3_07_FROZEN_REL_PATHS))

        self.assertTrue(S0_CALIBRATION_07_PATH.is_file())
        cal = json.loads(S0_CALIBRATION_07_PATH.read_text(encoding="utf-8"))
        self.assertEqual(cal["s0_verdict"], "PASS")
        self.assertEqual(cal["exam_arc3_runs_executed"], 0)


if __name__ == "__main__":
    unittest.main()
