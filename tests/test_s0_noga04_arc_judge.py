"""Unit tests, 4 Gen0 substrate honesty checks, and AST isolation guard for S0 (NOGA_04_ARC_CSD)."""

from __future__ import annotations

import ast
import gc
import hashlib
import json
import random
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from judges._oracle_witnesses_04 import (
    REQUIRED_WITNESS_CLASSES_04,
    WITNESS_SLOT_IDS_04,
    build_all_witnesses_04,
)
from judges.integrity import canonical_sha256, verify_frozen_judges
from judges.noga04_arc_judge import (
    _COORD_FIELD_CACHE,
    _FROZEN_BUNDLE_SHA256,
    _PRIVATE_BUNDLE_CACHE,
    _SHAPE_BITMASKS,
    AXIS_REORIENT_MODES,
    CONFIRMATORY_SEEDS_04,
    GEN0_COMBINATORS,
    PHASE1_MAX_VM_CALLS,
    PHASE2_MAX_VM_CALLS,
    SHIFT1_DIRECTIONS,
    ArcBudgetedVM,
    ArcGrid,
    ArcTaskHandle,
    BudgetExceededError,
    Noga04ArcJudge,
    op_axis_reorient,
    op_coord_field,
    op_elem_minmax,
    op_eq,
    op_fiber_map,
    op_fixpoint,
    op_mask_logic,
    op_reduce_stat,
    op_shift1,
    op_slice_axis,
    op_where,
    var_fiber_mask,
    var_input,
    var_state,
)
from judges.s0_calibration_04 import (
    build_overfit_memorizer_program,
    run_positive_and_negative_controls_04,
    run_s0_random_ast_mutator_on_task,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

PRIOR_11_FROZEN_SHA256: dict[str, str] = {
    "judges/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "judges/_oracle_witnesses.py": "1fb73dde2052dad4f1dfe5f1b2520674cf42a2990a66959fc4c47bd78f283048",
    "judges/_oracle_witnesses_02.py": "a264f0a8673253b3c102d1cb4c053a50569f0f9ac25869ca3eabbd28713dcd67",
    "judges/_oracle_witnesses_03.py": "f91a0820779c499363d2038b3d5859f35a6e59afd738e910b6f973f8d19a977c",
    "judges/integrity.py": "177b3c2c95daf27599edffae6f41db5e16ace22b3288ac991278fa4da4112200",
    "judges/noga01_hra_judge.py": "5b2bba133c58c5bf2d517a90b211be97aacdb3ac1dff5d7844d141c8f1778b9d",
    "judges/noga02_rsi_judge.py": "cdbaab1a400eecf41e3da193c8e0c345abec070dfde549b003ebab26d7406fa5",
    "judges/noga03_csd_judge.py": "bdb40b5b69b607195efd0c03d54b0a0c50674bd94f1a689082aa6c9a955284bc",
    "judges/s0_calibration.py": "95908a4d72edd8dc67eabe803cba81e47e8eda33f43c46019a13ea5ab9373671",
    "judges/s0_calibration_02.py": "8ea450daef932c8b27e9a50ce9c08cbbfea1b8cfc6c0ec4456f220e15ba965e0",
    "judges/s0_calibration_03.py": "21f5ad3923c8df0c4fa87cfbf560481e1f7e3f452638cffd57eccb075e48ac2f",
}

NEW_NOGA04_FILES: tuple[str, ...] = (
    "judges/_oracle_witnesses_04.py",
    "judges/noga04_arc_judge.py",
    "judges/s0_calibration_04.py",
)

FORBIDDEN_ARC_IMPORT_MODULES: tuple[str, ...] = (
    "_oracle_witnesses",
    "s0_calibration",
    "fetch_arc_agi_1",
    "simulate_bitboard",
    "simulate_reference",
    "inventor.composer",
    "inventor.router",
    "inventor.hra_discovery",
    "pathlib",
    "os",
    "glob",
    "shutil",
    "urllib",
    "subprocess",
    "zlib",
    "gzip",
    "bz2",
    "lzma",
    "zipfile",
    "tarfile",
    "pickle",
    "marshal",
    "shelve",
    "sqlite3",
    "socket",
    "http",
    "ftplib",
    "tempfile",
    "importlib",
    "ctypes",
    "mmap",
    "io",
    "builtins",
    "arc_dsl",
    "arcdsl",
)

FORBIDDEN_ARC_PRIVATE_SUBSTRINGS: tuple[str, ...] = (
    "_eval_expr_raw",
    "_eval_node",
    "_PRIVATE_",
    "_FROZEN_",
    "_private_specs",
    "_verify_and_load_private_specs",
    "_arc_agi_1_frozen_220",
    "raw_archives",
    "provenance_metadata",
    "test_outputs",
    "source_id_sha256",
)

FORBIDDEN_ARC_IDENTIFIERS: frozenset[str] = frozenset(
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
    }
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

FORBIDDEN_ARC_SEMANTIC_ATTRS: frozenset[str] = frozenset(
    {"task_id", "family", "description", "test_outputs", "source_id_sha256"}
)


def _matches_exact_or_dotted_mod(mod_name: str, forbidden: str) -> bool:
    if "." in forbidden or forbidden.startswith(("_oracle_witnesses", "s0_calibration")):
        return forbidden in mod_name
    parts = mod_name.split(".")
    return forbidden in parts


def scan_arc_source_for_violations(source: str, rel_path: str = "<memory>") -> list[str]:
    """Strict AST isolation & anti-arc-dsl guard for future `inventor/arc/` package.

    Blocks:
      1. Imports of `_oracle_witnesses*`, `s0_calibration*`, `fetch_arc_agi_1`, legacy scaffolds.
      2. Private evaluator/judge symbols (`_eval_expr_raw`, `_eval_node`, `_PRIVATE_*`, `_FROZEN_*`).
      3. Filesystem, archive, network, subprocess, and serialization modules/builtins
         (`open`, `Path`, `pathlib`, `os`, `glob`, `shutil`, `urllib`, `subprocess`, `zlib`, `pickle`, ...).
      4. Any reference or string literal pointing to `raw_archives` or `_arc_agi_1_frozen_220`.
      5. Pre-baked `arc-dsl` macro/object function names (`rot90`, `crop_bbox`, `objects`, `flood_fill`, ...)
         and semantic leaks (`.task_id`, `.test_outputs`, `.simulate(...)`).
    """
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            low_name = node.name.lower()
            if node.name in FORBIDDEN_ARC_DSL_NAMES or low_name in FORBIDDEN_ARC_DSL_NAMES:
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden arc-dsl definition {node.name!r}"
                )
            if any(tok in node.name for tok in FORBIDDEN_ARC_PRIVATE_SUBSTRINGS):
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden private definition {node.name!r}"
                )

        elif isinstance(node, ast.Import):
            for alias in node.names:
                if any(
                    _matches_exact_or_dotted_mod(alias.name, fmod)
                    for fmod in FORBIDDEN_ARC_IMPORT_MODULES
                ):
                    violations.append(f"{rel_path}:{node.lineno}: forbidden import {alias.name!r}")
                if alias.asname and (
                    alias.asname in FORBIDDEN_ARC_IDENTIFIERS
                    or alias.asname.lower() in FORBIDDEN_ARC_DSL_NAMES
                ):
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden import alias {alias.asname!r}"
                    )

        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if any(_matches_exact_or_dotted_mod(mod, fmod) for fmod in FORBIDDEN_ARC_IMPORT_MODULES):
                violations.append(f"{rel_path}:{node.lineno}: forbidden import-from {mod!r}")
            if node.level > 0 and mod in ("composer", "router", "hra_discovery"):
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden relative import from {mod!r}"
                )
            for alias in node.names:
                sym = alias.name
                if (
                    any(
                        _matches_exact_or_dotted_mod(sym, fmod)
                        for fmod in FORBIDDEN_ARC_IMPORT_MODULES
                    )
                    or any(tok in sym for tok in FORBIDDEN_ARC_PRIVATE_SUBSTRINGS)
                    or sym in FORBIDDEN_ARC_IDENTIFIERS
                    or sym.lower() in FORBIDDEN_ARC_DSL_NAMES
                ):
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden imported symbol {sym!r}"
                    )
                if alias.asname and (
                    alias.asname in FORBIDDEN_ARC_IDENTIFIERS
                    or alias.asname.lower() in FORBIDDEN_ARC_DSL_NAMES
                    or any(tok in alias.asname for tok in FORBIDDEN_ARC_PRIVATE_SUBSTRINGS)
                ):
                    violations.append(
                        f"{rel_path}:{node.lineno}: forbidden import alias {alias.asname!r}"
                    )

        elif isinstance(node, ast.Attribute):
            attr = node.attr
            if (
                attr in FORBIDDEN_ARC_SEMANTIC_ATTRS
                or attr in FORBIDDEN_ARC_IDENTIFIERS
                or attr.lower() in FORBIDDEN_ARC_DSL_NAMES
                or any(tok in attr for tok in FORBIDDEN_ARC_PRIVATE_SUBSTRINGS)
            ):
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden attribute access .{attr}"
                )

        elif isinstance(node, ast.Name):
            ident = node.id
            if (
                ident in FORBIDDEN_ARC_IDENTIFIERS
                or ident.lower() in FORBIDDEN_ARC_DSL_NAMES
                or any(tok in ident for tok in FORBIDDEN_ARC_PRIVATE_SUBSTRINGS)
            ):
                violations.append(f"{rel_path}:{node.lineno}: forbidden identifier {ident!r}")

        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "simulate":
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden .simulate() call in ARC package"
                )

        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            sval = node.value
            low_s = sval.lower()
            if any(tok.lower() in low_s for tok in FORBIDDEN_ARC_PRIVATE_SUBSTRINGS):
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden string literal {sval!r}"
                )
            if low_s in FORBIDDEN_ARC_DSL_NAMES:
                violations.append(
                    f"{rel_path}:{node.lineno}: forbidden arc-dsl literal {sval!r}"
                )

    return violations


class TestNoga04ManifestAndBundleImmutability(unittest.TestCase):
    def test_prior_11_hashes_preserved_and_14_judge_files_plus_bundle_frozen(self) -> None:
        manifest_path = REPO_ROOT / "judges" / "FROZEN_MANIFEST.json"
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = manifest["files"]

        # 1) All 11 prior frozen judge .py files must be 100% bit-for-bit intact
        self.assertEqual(len(PRIOR_11_FROZEN_SHA256), 11)
        for rel, expected_sha in PRIOR_11_FROZEN_SHA256.items():
            self.assertIn(rel, files, f"Prior frozen file missing from manifest: {rel}")
            self.assertEqual(
                files[rel]["sha256_lf"],
                expected_sha,
                f"Manifest SHA-256 changed for prior frozen file: {rel}",
            )
            self.assertEqual(
                canonical_sha256(REPO_ROOT / rel),
                expected_sha,
                f"On-disk SHA-256 changed for prior frozen file: {rel}",
            )

        # 2) 3 new NOGA_04 files present -> >=14 total .py files in FROZEN_MANIFEST.json
        for rel in NEW_NOGA04_FILES:
            self.assertIn(rel, files, f"New NOGA_04 file missing from manifest: {rel}")
            self.assertEqual(canonical_sha256(REPO_ROOT / rel), files[rel]["sha256_lf"])
        self.assertGreaterEqual(len(files), 14)

        ok, errors = verify_frozen_judges(REPO_ROOT)
        self.assertTrue(ok, f"Frozen manifest verification failed: {errors}")
        self.assertEqual(errors, [])

        # 3) Verify frozen binary 220-task bundle SHA-256 and NUL magic header
        bundle_path = REPO_ROOT / "judges" / "_arc_agi_1_frozen_220.bin"
        self.assertTrue(bundle_path.is_file())
        raw_bundle = bundle_path.read_bytes()
        self.assertTrue(raw_bundle.startswith(b"ARC1\x00"))
        self.assertEqual(hashlib.sha256(raw_bundle).hexdigest(), _FROZEN_BUNDLE_SHA256)

        # 4) Offline operation WITHOUT raw_archives/ + tamper detection on .py and .bin
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_root = Path(tmp_str)
            shutil.copytree(REPO_ROOT / "judges", tmp_root / "judges")
            self.assertFalse((tmp_root / "raw_archives").exists())

            offline_judge = Noga04ArcJudge(repo_root=tmp_root)
            self.assertEqual(len(offline_judge.get_dev_handles()), 20)
            self.assertEqual(len(offline_judge.get_phase1_handles(401, "ROUND_IA")), 100)
            self.assertEqual(len(offline_judge.get_phase2_handles()), 100)

            # Tamper with frozen bundle bytes -> Noga04ArcJudge startup must reject
            tampered_bin = tmp_root / "judges" / "_arc_agi_1_frozen_220.bin"
            tampered_bin.write_bytes(raw_bundle + b"\x00")
            with self.assertRaises(RuntimeError):
                Noga04ArcJudge(repo_root=tmp_root)

            # Tamper with noga04_arc_judge.py -> verify_frozen_judges must reject
            target_py = tmp_root / "judges" / "noga04_arc_judge.py"
            target_py.write_text(
                target_py.read_text(encoding="utf-8") + "\n# tampered\n",
                encoding="utf-8",
            )
            ok_t, err_t = verify_frozen_judges(tmp_root)
            self.assertFalse(ok_t)
            self.assertTrue(any("SHA-256 mismatch" in e for e in err_t))


class TestArcTaskHandleOpacityAndBudgetedVM(unittest.TestCase):
    def setUp(self) -> None:
        self.judge = Noga04ArcJudge()

    def test_handle_opacity_no_test_outputs_no_json_names_and_phase1_shuffle(self) -> None:
        forbidden_attrs = (
            "task_id",
            "test_outputs",
            "_test_outputs",
            "hidden",
            "_hidden",
            "source_id",
            "source_id_sha256",
            "filename",
            "check_case_set",
        )
        dev_h = self.judge.get_dev_handles()
        p1_a = self.judge.get_phase1_handles(401, "ROUND_IA")
        p1_a_repeat = self.judge.get_phase1_handles(401, "ROUND_IA")
        p1_b = self.judge.get_phase1_handles(401, "ROUND_IB")
        p1_402 = self.judge.get_phase1_handles(402, "ROUND_IA")
        p2_h = self.judge.get_phase2_handles()

        self.assertEqual(len(dev_h), 20)
        self.assertEqual(len(p1_a), 100)
        self.assertEqual(len(p2_h), 100)

        # Deterministic shuffle exclusively by (seed, round_name)
        self.assertEqual([h.slot_id for h in p1_a], [h.slot_id for h in p1_a_repeat])
        self.assertNotEqual([h.slot_id for h in p1_a], [h.slot_id for h in p1_b])
        self.assertNotEqual([h.slot_id for h in p1_a], [h.slot_id for h in p1_402])
        self.assertEqual({h.slot_id for h in p1_a}, {f"P1_{i:03d}" for i in range(100)})
        self.assertEqual([h.slot_id for h in p2_h], [f"E2_{i:03d}" for i in range(100)])
        self.assertEqual([h.slot_id for h in dev_h], [f"DEV_{i:02d}" for i in range(20)])

        for h in (*dev_h, *p1_a[:10], *p2_h[:10]):
            for attr in forbidden_attrs:
                self.assertFalse(hasattr(h, attr), f"ArcTaskHandle leaked attribute {attr!r}")
            for attr in dir(h):
                self.assertNotIn("test_output", attr.lower())
                self.assertNotIn("hidden", attr.lower())
            self.assertNotIn(".json", h.slot_id.lower())
            self.assertGreaterEqual(len(h.train_pairs), 1)
            self.assertGreaterEqual(len(h.test_inputs), 1)

        self.assertTrue(all(h.max_vm_calls == PHASE1_MAX_VM_CALLS for h in p1_a))
        self.assertTrue(all(h.max_vm_calls == PHASE2_MAX_VM_CALLS for h in p2_h))

    def test_vm_accounting_early_stop_and_budget_exceeded(self) -> None:
        dev_map = {h.slot_id: h for h in self.judge.get_dev_handles()}
        h = dev_map["DEV_00"]  # 5 train pairs (5x7 -> 5x3)
        witness = build_all_witnesses_04()["DEV_00"]

        # 1) eval_grid and probe_pair each cost strictly 1 vm_call
        vm = self.judge.make_budgeted_vm(h)
        g_out = vm.eval_grid(witness, h.train_pairs[0][0])
        self.assertEqual(vm.vm_calls, 1)
        self.assertEqual(g_out, h.train_pairs[0][1])

        pred1, ok1, acc1 = vm.probe_pair(witness, 1)
        self.assertEqual(vm.vm_calls, 2)
        self.assertTrue(ok1)
        self.assertEqual(acc1, 1.0)
        self.assertEqual(pred1, h.train_pairs[1][1])

        # Wrong-shape identity prediction gets dimension penalty (< 1.0)
        _, ok_bad, acc_bad = vm.probe_pair(var_input(), 0)
        self.assertEqual(vm.vm_calls, 3)
        self.assertFalse(ok_bad)
        self.assertLess(acc_bad, 1.0)

        # Out-of-range pair_index raises IndexError before charging budget
        with self.assertRaises(IndexError):
            vm.probe_pair(var_input(), 99)
        self.assertEqual(vm.vm_calls, 3)

        # 2) evaluate_train early_stop charges 1 call on immediate fail and K calls on witness
        vm_fail = self.judge.make_budgeted_vm(h)
        ok_f, _, det_f = vm_fail.evaluate_train(var_input(), early_stop=True)
        self.assertFalse(ok_f)
        self.assertEqual(vm_fail.vm_calls, 1)
        self.assertEqual(det_f["early_stopped_at_step"], 0)

        vm_pass = self.judge.make_budgeted_vm(h)
        rev_order = list(reversed(range(len(h.train_pairs))))
        ok_p, acc_p, _ = vm_pass.evaluate_train(witness, pair_order=rev_order, early_stop=True)
        self.assertTrue(ok_p)
        self.assertEqual(acc_p, 1.0)
        self.assertEqual(vm_pass.vm_calls, len(h.train_pairs))

        with self.assertRaises(ValueError):
            vm_pass.evaluate_train(witness, pair_order=[0, 0])
        self.assertEqual(vm_pass.vm_calls, len(h.train_pairs))

        # 3) Hard BudgetExceededError at max_vm_calls and submit over-budget rejection
        tiny_h = ArcTaskHandle(
            slot_id=h.slot_id,
            phase=h.phase,
            train_pairs=h.train_pairs,
            test_inputs=h.test_inputs,
            max_vm_calls=3,
        )
        tiny_vm = ArcBudgetedVM(tiny_h)
        for i in range(3):
            tiny_vm.eval_grid(var_input(), h.train_pairs[0][0])
            self.assertEqual(tiny_vm.vm_calls, i + 1)
        with self.assertRaises(BudgetExceededError):
            tiny_vm.eval_grid(var_input(), h.train_pairs[0][0])
        self.assertEqual(tiny_vm.vm_calls, 3)

        preds = [vm_pass.eval_grid(witness, ti) for ti in h.test_inputs]
        self.assertEqual(self.judge.submit("DEV_00", preds, vm_calls_used=vm_pass.vm_calls).exact_match_at_1, 1)
        over_v = self.judge.submit("DEV_00", preds, vm_calls_used=h.max_vm_calls + 1)
        self.assertEqual(over_v.exact_match_at_1, 0)
        self.assertEqual(over_v.pass_at_2, 0)
        self.assertFalse(over_v.budget_ok)


class TestGen0SubstrateHonestyNoArcDsl(unittest.TestCase):
    """4 constructive proofs that Gen0 contains NO pre-baked arc-dsl shortcuts."""

    def setUp(self) -> None:
        self.assertEqual(len(GEN0_COMBINATORS), 12)

    def _run_expr(self, expr, grid: ArcGrid) -> ArcGrid:
        h = ArcTaskHandle(
            slot_id="TEST",
            phase="DEV_CALIB",
            train_pairs=((grid, grid),),
            test_inputs=(grid,),
            max_vm_calls=50,
        )
        return ArcBudgetedVM(h).eval_grid(expr, grid)

    def test_a_no_single_axis_reorient_produces_90deg_cw_or_ccw(self) -> None:
        asym = ArcGrid.from_rows(
            [
                [1, 2, 3],
                [4, 5, 6],
                [7, 8, 0],
            ]
        )
        rot90_cw = ArcGrid.from_rows(
            [
                [7, 4, 1],
                [8, 5, 2],
                [0, 6, 3],
            ]
        )
        rot90_ccw = ArcGrid.from_rows(
            [
                [3, 6, 0],
                [2, 5, 8],
                [1, 4, 7],
            ]
        )
        for mode in AXIS_REORIENT_MODES:
            out_1 = self._run_expr(op_axis_reorient(var_input(), mode), asym)
            self.assertNotEqual(out_1, rot90_cw, f"Single axis_reorient({mode}) gave 90° CW!")
            self.assertNotEqual(out_1, rot90_ccw, f"Single axis_reorient({mode}) gave 90° CCW!")

        # Composing TWO axis_reorient calls gives exact 90° CW and 90° CCW
        cw_2 = self._run_expr(
            op_axis_reorient(op_axis_reorient(var_input(), "TRANSPOSE"), "FLIP_COL"),
            asym,
        )
        ccw_2 = self._run_expr(
            op_axis_reorient(op_axis_reorient(var_input(), "TRANSPOSE"), "FLIP_ROW"),
            asym,
        )
        self.assertEqual(cw_2, rot90_cw)
        self.assertEqual(ccw_2, rot90_ccw)

    def test_b_no_single_slice_axis_crops_2d_bbox(self) -> None:
        g5 = ArcGrid.from_rows(
            [
                [0, 0, 0, 0, 0],
                [0, 3, 4, 0, 0],
                [0, 5, 6, 0, 0],
                [0, 0, 0, 0, 0],
                [0, 0, 0, 0, 0],
            ]
        )
        expected_2d = ArcGrid.from_rows([[3, 4], [5, 6]])
        nz = op_mask_logic("NOT", op_eq(var_input(), 0))

        for axis in (0, 1):
            for keep in (True, False):
                out_1 = self._run_expr(op_slice_axis(var_input(), nz, axis, keep), g5)
                self.assertNotEqual(out_1.shape, (2, 2))
                self.assertTrue(
                    out_1.height == 5 or out_1.width == 5,
                    f"Single slice_axis(axis={axis}) modified both axes: {out_1.shape}",
                )

        # Composing TWO slice_axis calls (axis=0 then axis=1) produces the 2x2 crop
        s0 = op_slice_axis(var_input(), nz, 0, True)
        s01 = op_slice_axis(s0, op_mask_logic("NOT", op_eq(s0, 0)), 1, True)
        self.assertEqual(self._run_expr(s01, g5), expected_2d)

    def test_c_no_single_shift1_moves_by_ge2_or_draws_segment(self) -> None:
        g5 = ArcGrid.from_rows(
            [
                [0, 0, 0, 0, 0],
                [0, 0, 0, 0, 0],
                [0, 0, 7, 0, 0],
                [0, 0, 0, 0, 0],
                [0, 0, 0, 0, 0],
            ]
        )
        for direction in SHIFT1_DIRECTIONS:
            out_1 = self._run_expr(op_shift1(var_input(), direction, 0), g5)
            nz_coords = [
                (r, c)
                for r in range(5)
                for c in range(5)
                if out_1.at(r, c) != 0
            ]
            # Must remain a single pixel (does NOT draw a line segment) at exact Manhattan distance 1
            self.assertEqual(len(nz_coords), 1, f"shift1({direction}) drew multiple pixels!")
            r, c = nz_coords[0]
            self.assertEqual(abs(r - 2) + abs(c - 2), 1, f"shift1({direction}) moved != 1 step!")

    def test_d_fiber_map_on_raw_input_merges_same_color_blobs_without_fixpoint_cc(self) -> None:
        two_blobs = ArcGrid.from_rows(
            [
                [2, 2, 0, 0, 0],
                [0, 0, 0, 0, 0],
                [0, 0, 0, 2, 0],
                [0, 0, 0, 2, 2],
            ]
        )  # Blob A has area 2; Blob B has area 3; combined color-2 layer has area 5.
        raw_area_prog = op_fiber_map(
            var_input(),
            0,
            op_reduce_stat(var_fiber_mask(), var_fiber_mask(), "COUNT_NONZERO_MOD10"),
            "MASKED_WRITE",
        )
        out_raw = self._run_expr(raw_area_prog, two_blobs)
        # Direct fiber_map sees ONE color layer k=2 of combined size 2 + 3 = 5 on BOTH blobs!
        self.assertEqual(out_raw.at(0, 0), 5)
        self.assertEqual(out_raw.at(3, 4), 5)

        # Only after building connected-component labeling via coord_field + fixpoint + shift1 + elem_minmax
        # are the two blobs separated into distinct fibers of areas 2 and 3:
        fg = op_eq(var_input(), 2)
        nbr = op_elem_minmax(
            "MAX",
            op_elem_minmax("MAX", op_shift1(var_state(), "UP", 0), op_shift1(var_state(), "DOWN", 0)),
            op_elem_minmax("MAX", op_shift1(var_state(), "LEFT", 0), op_shift1(var_state(), "RIGHT", 0)),
        )
        cc = op_fixpoint(
            op_where(fg, op_elem_minmax("MAX", var_state(), nbr), 0),
            op_where(fg, op_coord_field(var_input(), "LINEAR_ID_PLUS_1"), 0),
        )
        cc_area_prog = op_fiber_map(
            cc,
            0,
            op_reduce_stat(var_fiber_mask(), var_fiber_mask(), "COUNT_NONZERO_MOD10"),
            "MASKED_WRITE",
        )
        out_cc = self._run_expr(cc_area_prog, two_blobs)
        self.assertEqual(out_cc.at(0, 0), 2)
        self.assertEqual(out_cc.at(3, 4), 3)


class TestNoga04ControlsAstGuardAndS0Invariants(unittest.TestCase):
    def test_ast_guard_for_future_inventor_arc_and_synthetic_violations(self) -> None:
        # Stage S0 invariant: inventor/arc/ must NOT exist yet and KSIEGA_PREDYKCJI.md has no NOGA_04 entry
        arc_dir = REPO_ROOT / "inventor" / "arc"
        if arc_dir.is_dir():
            py_files = sorted(
                p for p in arc_dir.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts
            )
            all_v: list[str] = []
            for p in py_files:
                rel = p.relative_to(REPO_ROOT).as_posix()
                all_v.extend(scan_arc_source_for_violations(p.read_text(encoding="utf-8"), rel))
            self.assertEqual(all_v, [], f"ARC AST guard violations: {all_v}")

        bad_snippets = [
            "import judges._oracle_witnesses_04\n",
            "from judges import _oracle_witnesses_04\n",
            "from judges import s0_calibration_04\n",
            "from judges.noga04_arc_judge import _eval_expr_raw\n",
            "from judges.noga04_arc_judge import _FROZEN_BUNDLE_SHA256\n",
            "from judges.noga04_arc_judge import _PRIVATE_BUNDLE_CACHE\n",
            "def f(x): return x._private_specs\n",
            "import os\n",
            "import pathlib\n",
            "from pathlib import Path\n",
            "import glob\n",
            "import shutil\n",
            "import urllib.request\n",
            "import subprocess\n",
            "import zlib\n",
            "import pickle\n",
            "def f(): return open('data.json')\n",
            "X = 'raw_archives/arc_agi_1/data/evaluation'\n",
            "Y = '_arc_agi_1_frozen_220.bin'\n",
            "import arc_dsl\n",
            "def rot90(g): return g\n",
            "def crop_bbox(g): return g\n",
            "def connected_components(g): return g\n",
            "def flood_fill(g): return g\n",
            "def f(h): return h.test_outputs\n",
            "def f(h): return h.task_id\n",
            "def f(o): return getattr(o, '_eval_expr_raw')\n",
            "def f(vm, g): return vm.simulate(g)\n",
        ]
        for snippet in bad_snippets:
            found = scan_arc_source_for_violations(snippet, "inventor/arc/engine.py")
            self.assertGreaterEqual(
                len(found),
                1,
                f"scan_arc_source_for_violations missed violation in: {snippet!r}",
            )

        clean_sample = (
            "from judges.noga04_arc_judge import (\n"
            "    ArcBudgetedVM, ArcExpr, ArcMacro, Noga04ArcJudge,\n"
            "    op_axis_reorient, op_fixpoint, op_shift1, op_slice_axis, var_input,\n"
            "    write_json_artifact,\n"
            ")\n"
            "def evaluate_candidate(vm: ArcBudgetedVM, expr: ArcExpr):\n"
            "    return vm.evaluate_train(expr, early_stop=True)\n"
        )
        self.assertEqual(
            scan_arc_source_for_violations(clean_sample, "inventor/arc/engine.py"),
            [],
        )

    def test_oracle_witnesses_negative_controls_and_calibration_artifact(self) -> None:
        t0 = time.perf_counter()
        judge = Noga04ArcJudge()

        # 1) Live verification of all 10 OracleWitness04 witnesses (100% >= 8/8) + OverfitMemorizer
        witnesses = build_all_witnesses_04()
        self.assertGreaterEqual(len(witnesses), 8)
        dev_map = {h.slot_id: h for h in judge.get_dev_handles()}
        for sid in WITNESS_SLOT_IDS_04:
            h = dev_map[sid]
            vm = judge.make_budgeted_vm(h)
            tr_ok, tr_acc, _ = vm.evaluate_train(witnesses[sid], early_stop=False)
            self.assertTrue(tr_ok, f"Witness train failed on {sid}")
            self.assertEqual(tr_acc, 1.0)
            preds = [vm.eval_grid(witnesses[sid], ti) for ti in h.test_inputs]
            v = judge.submit(sid, preds, vm_calls_used=vm.vm_calls)
            self.assertEqual(v.exact_match_at_1, 1, f"Witness test failed on {sid}: {v}")

        # Live OverfitMemorizer check on DEV_04
        h04 = dev_map["DEV_04"]
        mem_p = build_overfit_memorizer_program(h04)
        vm_m = judge.make_budgeted_vm(h04)
        mem_tr_ok, _, _ = vm_m.evaluate_train(mem_p, early_stop=False)
        self.assertTrue(mem_tr_ok)
        mem_preds = [vm_m.eval_grid(mem_p, ti) for ti in h04.test_inputs]
        self.assertEqual(judge.submit("DEV_04", mem_preds, vm_calls_used=vm_m.vm_calls).exact_match_at_1, 0)

        # Live Identity + ConstBg negative control on PHASE2_EXAM_100 + mutator budget smoke
        controls = run_positive_and_negative_controls_04(judge)
        self.assertEqual(controls["oracle_witness_04"]["pass_rate_pp"], 100.0)
        self.assertTrue(controls["oracle_witness_04"]["all_4_classes_covered"])
        self.assertEqual(
            set(controls["oracle_witness_04"]["covered_classes"]),
            set(REQUIRED_WITNESS_CLASSES_04),
        )
        self.assertTrue(controls["oracle_witness_04"]["all_12_combinators_exercised"])
        self.assertEqual(
            controls["identity_and_const_bg_control"]["identity_exact_match_at_1"],
            0,
        )
        self.assertEqual(
            controls["identity_and_const_bg_control"]["const_bg_exact_match_at_1"],
            0,
        )
        self.assertEqual(controls["identity_and_const_bg_control"]["combined_pass_at_2"], 0)
        self.assertTrue(controls["overfit_memorizer_control"]["all_train_passed"])
        self.assertTrue(controls["overfit_memorizer_control"]["all_test_zero"])
        self.assertTrue(controls["overfit_memorizer_control"]["all_mdl_exceeds_outputs"])

        # S0 mutator smoke test respects hard budget cap
        p2_0 = judge.get_phase2_handles()[0]
        vm_s = judge.make_budgeted_vm(p2_0)
        p1_best, p2_sec, _ = run_s0_random_ast_mutator_on_task(
            p2_0, vm_s, random.Random(401), max_calls_cap=40
        )
        for ti in p2_0.test_inputs:
            vm_s.eval_grid(p1_best, ti)
            vm_s.eval_grid(p2_sec, ti)
        self.assertLessEqual(vm_s.vm_calls, 40)

        # Verify saved artifacts/s0_noga04_calibration.json schema
        cal_path = REPO_ROOT / "artifacts" / "s0_noga04_calibration.json"
        self.assertTrue(cal_path.is_file(), "Missing artifacts/s0_noga04_calibration.json")
        cal = json.loads(cal_path.read_text(encoding="utf-8"))
        self.assertEqual(cal["seeds"], list(CONFIRMATORY_SEEDS_04))
        self.assertGreaterEqual(cal["controls"]["oracle_witness_04"]["exact_match_at_1_passed"], 8)
        self.assertEqual(
            cal["controls"]["identity_and_const_bg_control"]["identity_exact_match_at_1"],
            0,
        )
        self.assertEqual(
            cal["controls"]["identity_and_const_bg_control"]["const_bg_exact_match_at_1"],
            0,
        )
        self.assertTrue(cal["controls"]["overfit_memorizer_control"]["all_mdl_exceeds_outputs"])
        self.assertGreaterEqual(cal["noise_calibration"]["pass_margin_vs_b0_pp"], 5.0)
        self.assertGreater(cal["noise_calibration"]["vm_evals_per_sec"], 100.0)
        self.assertEqual(len(cal["noise_calibration"]["per_seed"]), 5)

        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 10.0, f"NOGA_04 S0 test file too slow: {elapsed:.2f}s")


def tearDownModule() -> None:
    """Release cached ARC grids before subsequent S1 regression tests to prevent Gen-2 GC drag."""
    _PRIVATE_BUNDLE_CACHE.clear()
    _COORD_FIELD_CACHE.clear()
    _SHAPE_BITMASKS.clear()
    gc.collect()


if __name__ == "__main__":
    unittest.main()
