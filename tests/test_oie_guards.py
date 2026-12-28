"""Four AST/architecture guards and S0 substrate unit tests for NOGA_05_OIE_CORE."""

from __future__ import annotations

import ast
import hashlib
import json
import unittest
import zlib
from pathlib import Path

from inventor.oie.archive import CapabilityArchive, FlatMacroBag
from inventor.oie.baselines import run_b0_quotient_forward, run_b1_flat_macro_bag
from inventor.oie.combinators import anti_unify_pair, discover_higher_order_combinators
from inventor.oie.contract import (
    BatchState,
    BitGrid,
    BudgetCounter,
    BudgetExceeded,
    SupervisedBatchContract,
)
from inventor.oie.ir import SkillNode, X_NODE, execute_skill, prim
from inventor.oie.mdl_guard import CausalMDLGuard
from inventor.oie.substrate import UNIT_STEP_DELTAS, op_shift_step
from judges.integrity import canonical_sha256, verify_frozen_judges

REPO_ROOT = Path(__file__).resolve().parent.parent
OIE_PKG_DIR = REPO_ROOT / "inventor" / "oie"

# All 14 prior frozen .py files (NOGA_01..04) whose SHA-256 hashes must NEVER change
PRIOR_14_FROZEN_SHA256: dict[str, str] = {
    "judges/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "judges/_oracle_witnesses.py": "1fb73dde2052dad4f1dfe5f1b2520674cf42a2990a66959fc4c47bd78f283048",
    "judges/_oracle_witnesses_02.py": "a264f0a8673253b3c102d1cb4c053a50569f0f9ac25869ca3eabbd28713dcd67",
    "judges/_oracle_witnesses_03.py": "f91a0820779c499363d2038b3d5859f35a6e59afd738e910b6f973f8d19a977c",
    "judges/_oracle_witnesses_04.py": "b186c81839e39e3dde65614812881ae83f5807a3528989847da84a4d43db1ba5",
    "judges/integrity.py": "177b3c2c95daf27599edffae6f41db5e16ace22b3288ac991278fa4da4112200",
    "judges/noga01_hra_judge.py": "5b2bba133c58c5bf2d517a90b211be97aacdb3ac1dff5d7844d141c8f1778b9d",
    "judges/noga02_rsi_judge.py": "cdbaab1a400eecf41e3da193c8e0c345abec070dfde549b003ebab26d7406fa5",
    "judges/noga03_csd_judge.py": "bdb40b5b69b607195efd0c03d54b0a0c50674bd94f1a689082aa6c9a955284bc",
    "judges/noga04_arc_judge.py": "36243bf2b927cb3d3ce042cce32ee6b35a709988258c49b7ccf7944cd9aafc5a",
    "judges/s0_calibration.py": "95908a4d72edd8dc67eabe803cba81e47e8eda33f43c46019a13ea5ab9373671",
    "judges/s0_calibration_02.py": "8ea450daef932c8b27e9a50ce9c08cbbfea1b8cfc6c0ec4456f220e15ba965e0",
    "judges/s0_calibration_03.py": "21f5ad3923c8df0c4fa87cfbf560481e1f7e3f452638cffd57eccb075e48ac2f",
    "judges/s0_calibration_04.py": "7bbbb69f51b575dd288ae17f7eefaceeae5862b2cf50b00d9564970f54c4b21b",
}

# ---------------------------------------------------------------------------
# Guard 1: Stdlib & Air-Gap Guard
# ---------------------------------------------------------------------------
ALLOWED_STDLIB_ROOTS: frozenset[str] = frozenset(
    {
        "__future__",
        "abc",
        "collections",
        "copy",
        "dataclasses",
        "enum",
        "functools",
        "hashlib",
        "heapq",
        "itertools",
        "math",
        "operator",
        "random",
        "statistics",
        "typing",
    }
)

FORBIDDEN_AIRGAP_BUILTINS: frozenset[str] = frozenset(
    {
        "open",
        "Path",
        "eval",
        "exec",
        "compile",
        "__import__",
        "getattr",
        "setattr",
        "delattr",
        "globals",
        "locals",
        "vars",
        "simulate",
    }
)

# ---------------------------------------------------------------------------
# Guard 2: No-Seed & No-Recipe Guard
# ---------------------------------------------------------------------------
FORBIDDEN_SEED_RECIPE_SUBSTRINGS: tuple[str, ...] = (
    "_build_spur",
    "_build_stack",
    "structural_seeds",
    "_synthesize_gen2",
    "spur_se",
    "stack_2x",
    "dev_recipe",
    "hardcoded_dev",
)

FORBIDDEN_ARC_DSL_NAMES: frozenset[str] = frozenset(
    {
        "arc_dsl",
        "arcdsl",
        "rot90",
        "rot180",
        "rot270",
        "hmirror",
        "vmirror",
        "dmirror",
        "cmirror",
        "crop_bbox",
        "trim",
        "subgrid",
        "objects",
        "fgpartition",
        "colorfilter",
        "sizefilter",
        "gravitate",
        "inbox",
        "outbox",
        "backdrop",
        "underfill",
        "flood_fill",
        "connected_components",
        "shoot_ray",
        "draw_line",
        "ofcolor",
        "ulcorner",
        "lrcorner",
    }
)

# ---------------------------------------------------------------------------
# Guard 3: Goal-Contract Isolation Guard
# ---------------------------------------------------------------------------
FORBIDDEN_RAW_ARC_ACCESS_TOKENS: frozenset[str] = frozenset(
    {
        "train_pairs",
        "test_inputs",
        "test_outputs",
        "raw_archives",
        "slot_id",
        "task_id",
    }
)

# ---------------------------------------------------------------------------
# Guard 4: Exam Blindness Guard
# ---------------------------------------------------------------------------
FORBIDDEN_EXAM_BLINDNESS_SUBSTRINGS: tuple[str, ...] = (
    "_arc_agi_1_oie05_frozen_200",
    "_arc_agi_1_frozen_220",
    "EXAM05_DISJOINT_100",
    "PHASE2_EXAM_100",
    "test_outputs",
    "source_id_sha256",
    "_hidden",
    "_PRIVATE_",
    "_FROZEN_",
    "judge_05_oie",
    "oie05_s0_calibration",
    "_oracle_witnesses",
    "s0_calibration",
)


def scan_guard1_stdlib_airgap(source: str, rel_path: str = "<memory>") -> list[str]:
    """Guard 1: Stdlib & Air-Gap Guard for inventor/oie/."""
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []

    def _is_allowed_module(mod_name: str) -> bool:
        if mod_name == "inventor.oie" or mod_name.startswith("inventor.oie."):
            return True
        root = mod_name.split(".")[0]
        return root in ALLOWED_STDLIB_ROOTS

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _is_allowed_module(alias.name):
                    violations.append(f"[G1-AirGap] {rel_path}:{node.lineno}: forbidden import {alias.name!r}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level == 0 and not _is_allowed_module(mod):
                violations.append(f"[G1-AirGap] {rel_path}:{node.lineno}: forbidden import-from {mod!r}")
            elif node.level > 0 and mod and not mod.startswith(("oie", "contract", "substrate", "ir", "mdl_guard", "archive", "combinators", "baselines")):
                violations.append(f"[G1-AirGap] {rel_path}:{node.lineno}: suspicious relative import {mod!r}")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_AIRGAP_BUILTINS:
            violations.append(f"[G1-AirGap] {rel_path}:{node.lineno}: forbidden identifier {node.id!r}")
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_AIRGAP_BUILTINS:
            violations.append(f"[G1-AirGap] {rel_path}:{node.lineno}: forbidden attribute .{node.attr}")
    return violations


def scan_guard2_no_seed_no_recipe(source: str, rel_path: str = "<memory>") -> list[str]:
    """Guard 2: No-Seed & No-Recipe Guard (blocks manual shape generators, DEV recipes, and arc-dsl)."""
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            low = node.name.lower()
            if low in FORBIDDEN_ARC_DSL_NAMES:
                violations.append(f"[G2-NoSeed] {rel_path}:{node.lineno}: forbidden arc-dsl def {node.name!r}")
            if any(tok in low for tok in FORBIDDEN_SEED_RECIPE_SUBSTRINGS):
                violations.append(f"[G2-NoSeed] {rel_path}:{node.lineno}: forbidden seed/recipe def {node.name!r}")
        elif isinstance(node, ast.Name):
            low = node.id.lower()
            if low in FORBIDDEN_ARC_DSL_NAMES:
                violations.append(f"[G2-NoSeed] {rel_path}:{node.lineno}: forbidden arc-dsl name {node.id!r}")
            if any(tok in low for tok in FORBIDDEN_SEED_RECIPE_SUBSTRINGS):
                violations.append(f"[G2-NoSeed] {rel_path}:{node.lineno}: forbidden seed/recipe name {node.id!r}")
        elif isinstance(node, ast.Attribute):
            low = node.attr.lower()
            if low in FORBIDDEN_ARC_DSL_NAMES:
                violations.append(f"[G2-NoSeed] {rel_path}:{node.lineno}: forbidden arc-dsl attr .{node.attr}")
            if any(tok in low for tok in FORBIDDEN_SEED_RECIPE_SUBSTRINGS):
                violations.append(f"[G2-NoSeed] {rel_path}:{node.lineno}: forbidden seed/recipe attr .{node.attr}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            low = node.value.lower()
            if low in FORBIDDEN_ARC_DSL_NAMES:
                violations.append(f"[G2-NoSeed] {rel_path}:{node.lineno}: forbidden arc-dsl literal {node.value!r}")
            if any(tok in low for tok in FORBIDDEN_SEED_RECIPE_SUBSTRINGS):
                violations.append(f"[G2-NoSeed] {rel_path}:{node.lineno}: forbidden seed/recipe literal {node.value!r}")
    return violations


def scan_guard3_goal_contract_isolation(source: str, rel_path: str = "<memory>") -> list[str]:
    """Guard 3: Goal-Contract Isolation Guard (solver talks only via GoalContract, never raw ARC keys)."""
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_RAW_ARC_ACCESS_TOKENS:
            violations.append(f"[G3-GoalIsolation] {rel_path}:{node.lineno}: raw domain attr .{node.attr}")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_RAW_ARC_ACCESS_TOKENS:
            violations.append(f"[G3-GoalIsolation] {rel_path}:{node.lineno}: raw domain name {node.id!r}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value in FORBIDDEN_RAW_ARC_ACCESS_TOKENS:
                violations.append(f"[G3-GoalIsolation] {rel_path}:{node.lineno}: raw domain key {node.value!r}")
    return violations


def scan_guard4_exam_blindness(source: str, rel_path: str = "<memory>") -> list[str]:
    """Guard 4: Exam Blindness Guard (zero references to frozen exam bundles or judge internals)."""
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []

    def _check_text(text: str, lineno: int, ctx: str) -> None:
        for tok in FORBIDDEN_EXAM_BLINDNESS_SUBSTRINGS:
            if tok in text:
                violations.append(f"[G4-ExamBlind] {rel_path}:{lineno}: forbidden token {tok!r} in {ctx}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                _check_text(alias.name, node.lineno, "import")
        elif isinstance(node, ast.ImportFrom):
            _check_text(node.module or "", node.lineno, "import-from")
            for alias in node.names:
                _check_text(alias.name, node.lineno, "imported symbol")
        elif isinstance(node, ast.Name):
            _check_text(node.id, node.lineno, "name")
        elif isinstance(node, ast.Attribute):
            _check_text(node.attr, node.lineno, "attribute")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            _check_text(node.value, node.lineno, "string literal")
    return violations


def scan_all_oie_guards(pkg_dir: Path = OIE_PKG_DIR) -> list[str]:
    """Run all 4 guards across every .py file in inventor/oie/."""
    violations: list[str] = []
    for path in sorted(p for p in pkg_dir.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts):
        rel = path.relative_to(REPO_ROOT).as_posix()
        src = path.read_text(encoding="utf-8")
        violations.extend(scan_guard1_stdlib_airgap(src, rel))
        violations.extend(scan_guard2_no_seed_no_recipe(src, rel))
        violations.extend(scan_guard3_goal_contract_isolation(src, rel))
        violations.extend(scan_guard4_exam_blindness(src, rel))
    return violations


class TestOie05FourAstGuards(unittest.TestCase):
    def test_all_four_guards_zero_violations_on_inventor_oie(self) -> None:
        self.assertTrue(OIE_PKG_DIR.is_dir(), "Missing inventor/oie package")
        py_files = sorted(p for p in OIE_PKG_DIR.rglob("*.py") if "__pycache__" not in p.parts)
        self.assertGreaterEqual(len(py_files), 6)
        violations = scan_all_oie_guards(OIE_PKG_DIR)
        self.assertEqual(violations, [], f"OIE AST guard violations: {violations}")

    def test_synthetic_violations_caught_by_each_of_the_four_guards(self) -> None:
        # Guard 1 catches network/filesystem/foreign imports and forbidden builtins
        self.assertTrue(scan_guard1_stdlib_airgap("import os\n"))
        self.assertTrue(scan_guard1_stdlib_airgap("from pathlib import Path\n"))
        self.assertTrue(scan_guard1_stdlib_airgap("import urllib.request\n"))
        self.assertTrue(scan_guard1_stdlib_airgap("from inventor.arc import search\n"))
        self.assertTrue(scan_guard1_stdlib_airgap("def f(): return open('x')\n"))

        # Guard 2 catches manual shape generators, DEV recipes, and arc-dsl names
        self.assertTrue(scan_guard2_no_seed_no_recipe("def _build_spur_se_expr(x): return x\n"))
        self.assertTrue(scan_guard2_no_seed_no_recipe("structural_seeds = []\n"))
        self.assertTrue(scan_guard2_no_seed_no_recipe("def _synthesize_gen2_recipes(): pass\n"))
        self.assertTrue(scan_guard2_no_seed_no_recipe("def rot90(g): return g\n"))
        self.assertTrue(scan_guard2_no_seed_no_recipe("def crop_bbox(g): return g\n"))
        self.assertTrue(scan_guard2_no_seed_no_recipe("def flood_fill(g): return g\n"))

        # Guard 3 catches raw ARC handle / JSON accesses outside GoalContract
        self.assertTrue(scan_guard3_goal_contract_isolation("def f(h): return h.train_pairs\n"))
        self.assertTrue(scan_guard3_goal_contract_isolation("def f(d): return d['test_inputs']\n"))
        self.assertTrue(scan_guard3_goal_contract_isolation("def f(h): return h.slot_id\n"))

        # Guard 4 catches references to exam bundles, hidden answers, and judge internals
        self.assertTrue(scan_guard4_exam_blindness("x = 'EXAM05_DISJOINT_100'\n"))
        self.assertTrue(scan_guard4_exam_blindness("p = '_arc_agi_1_oie05_frozen_200.bin'\n"))
        self.assertTrue(scan_guard4_exam_blindness("from judges import judge_05_oie\n"))
        self.assertTrue(scan_guard4_exam_blindness("y = obj.test_outputs\n"))


class TestOie05SubstrateAndComponents(unittest.TestCase):
    def test_s0_unit_step_deltas_strictly_in_minus1_0_1(self) -> None:
        for dr, dc in UNIT_STEP_DELTAS:
            self.assertIn(dr, (-1, 0, 1))
            self.assertIn(dc, (-1, 0, 1))
            self.assertEqual(abs(dr) + abs(dc), 1)
        g = BitGrid.from_rows([[0, 1, 0], [0, 0, 0], [0, 0, 0]])
        batch = BatchState((g,))
        budget = BudgetCounter(10)
        with self.assertRaises(ValueError):
            op_shift_step(batch, 2, 0, 0, budget)
        with self.assertRaises(ValueError):
            op_shift_step(batch, 1, 1, 0, budget)

    def test_budget_counter_enforces_hard_limit(self) -> None:
        g = BitGrid.from_rows([[1, 0], [0, 2]])
        c = SupervisedBatchContract([g], [g])
        b = BudgetCounter(2)
        c.evaluate_goal(c.initial_batch(), b)
        op_shift_step(c.initial_batch(), 0, 1, 0, b)
        self.assertEqual(b.ops, 2)
        with self.assertRaises(BudgetExceeded):
            op_shift_step(c.initial_batch(), 0, 1, 0, b)

    def test_archive_requires_causal_mdl_or_novel_delta_phi(self) -> None:
        arch = CapabilityArchive(CausalMDLGuard())
        bad_expr = SkillNode(kind="DISPATCH", op="mem", params=(), args=(X_NODE,))
        self.assertFalse(arch.try_admit((1, 2), bad_expr, support_count=5, mdl_gain_bits=10.0))
        self.assertEqual(arch.niche_count, 0)

        good_expr = prim("recolor_one", (1, 2), X_NODE)
        self.assertTrue(arch.try_admit((1, 2), good_expr, support_count=1, mdl_gain_bits=0.0))
        self.assertEqual(arch.niche_count, 1)
        # Same niche with zero gain and no shorter MDL is rejected
        longer_expr = prim("recolor_one", (2, 3), prim("recolor_one", (1, 2), X_NODE))
        self.assertFalse(arch.try_admit((1, 2), longer_expr, support_count=1, mdl_gain_bits=0.0))

    def test_higher_order_anti_unification_extracts_c_f_g(self) -> None:
        p1 = prim(
            "mask_overlay",
            (0,),
            prim("frame_mirror_row", (), prim("shift_step", (0, 1, 0), X_NODE)),
            prim("frame_mirror_col", (), prim("recolor_one", (1, 2), X_NODE)),
        )
        p2 = prim(
            "mask_overlay",
            (0,),
            prim("frame_mirror_row", (), prim("shift_step", (1, 0, 0), X_NODE)),
            prim("frame_mirror_col", (), prim("recolor_one", (3, 4), X_NODE)),
        )
        p3 = prim(
            "mask_overlay",
            (0,),
            prim("frame_mirror_row", (), prim("dilate_step", (0, -1), X_NODE)),
            prim("frame_mirror_col", (), prim("swap_colors", (1, 5), X_NODE)),
        )
        res = anti_unify_pair(p1, p2, max_slots=2)
        self.assertIsNotNone(res)
        tmpl, a_fns, b_fns = res  # type: ignore[misc]
        self.assertEqual(len(a_fns), 2)
        self.assertEqual(tmpl.instantiate_slots(a_fns), p1)
        self.assertEqual(tmpl.instantiate_slots(b_fns), p2)

        combs = discover_higher_order_combinators([p1, p2, p3])
        self.assertGreaterEqual(len(combs), 1)
        self.assertEqual(combs[0].arity, 2)
        self.assertGreater(combs[0].mdl_gain_bits, 0.0)

    def test_b0_and_b1_smoke_on_synthetic_contract(self) -> None:
        g1_in = BitGrid.from_rows([[1, 0, 0], [0, 0, 0], [0, 0, 0]])
        g1_out = BitGrid.from_rows([[0, 2, 0], [0, 0, 0], [0, 0, 0]])
        g2_in = BitGrid.from_rows([[0, 0, 0], [1, 0, 0], [0, 0, 0]])
        g2_out = BitGrid.from_rows([[0, 0, 0], [0, 2, 0], [0, 0, 0]])
        contract = SupervisedBatchContract([g1_in, g2_in], [g1_out, g2_out])

        out_b0 = run_b0_quotient_forward(contract, budget_limit=2000, seed=501)
        self.assertTrue(out_b0.solved_contract)

        bag = FlatMacroBag(max_size=32)
        bag.record_program(out_b0.best_expr)
        out_b1 = run_b1_flat_macro_bag(contract, bag, budget_limit=2000, seed=501)
        self.assertTrue(out_b1.solved_contract)


class TestOie05BundleDisjointnessAndManifest(unittest.TestCase):
    def test_oie05_bundle_is_strictly_disjoint_from_frozen_220(self) -> None:
        raw_220 = (REPO_ROOT / "judges" / "_arc_agi_1_frozen_220.bin").read_bytes()
        raw_200 = (REPO_ROOT / "judges" / "_arc_agi_1_oie05_frozen_200.bin").read_bytes()
        self.assertTrue(raw_220.startswith(b"ARC1\x00"))
        self.assertTrue(raw_200.startswith(b"OIE5\x00"))

        d220 = json.loads(zlib.decompress(raw_220[5:]).decode("utf-8"))
        d200 = json.loads(zlib.decompress(raw_200[5:]).decode("utf-8"))

        ids_220 = (
            {x["source_id_sha256"] for x in d220["DEV_CALIB_20"]}
            | {x["source_id_sha256"] for x in d220["PHASE1_POOL_100"]}
            | {x["source_id_sha256"] for x in d220["PHASE2_EXAM_100"]}
        )
        ids_pool05 = {x["source_id_sha256"] for x in d200["POOL05_TRAIN_100"]}
        ids_exam05 = {x["source_id_sha256"] for x in d200["EXAM05_DISJOINT_100"]}

        self.assertEqual(len(ids_220), 220)
        self.assertEqual(len(ids_pool05), 100)
        self.assertEqual(len(ids_exam05), 100)
        self.assertEqual(len(ids_pool05 & ids_exam05), 0)
        self.assertEqual(len(ids_pool05 & ids_220), 0)
        self.assertEqual(len(ids_exam05 & ids_220), 0)

    def test_frozen_manifest_preserves_prior_14_and_verifies_oie05(self) -> None:
        manifest_path = REPO_ROOT / "judges" / "FROZEN_MANIFEST.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = manifest["files"]

        for rel, expected_sha in PRIOR_14_FROZEN_SHA256.items():
            self.assertIn(rel, files)
            self.assertEqual(files[rel]["sha256_lf"], expected_sha)
            self.assertEqual(canonical_sha256(REPO_ROOT / rel), expected_sha)

        ok, errors = verify_frozen_judges(REPO_ROOT)
        self.assertTrue(ok, f"verify_frozen_judges failed: {errors}")

        # Verify NOGA_05 judge file and frozen artifacts if frozen
        if "judges/judge_05_oie.py" in files:
            self.assertEqual(
                canonical_sha256(REPO_ROOT / "judges" / "judge_05_oie.py"),
                files["judges/judge_05_oie.py"]["sha256_lf"],
            )
            artifacts = manifest.get("frozen_artifacts", {})
            self.assertIn("judges/_arc_agi_1_oie05_frozen_200.bin", artifacts)
            self.assertIn("judges/oie05_s0_calibration.json", artifacts)
            for rel, meta in artifacts.items():
                raw = (REPO_ROOT / rel).read_bytes()
                if rel.endswith(".json"):
                    actual_sha = hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()
                else:
                    actual_sha = hashlib.sha256(raw).hexdigest()
                self.assertEqual(actual_sha, meta["sha256"], f"Artifact SHA-256 mismatch for {rel}")


if __name__ == "__main__":
    unittest.main()
