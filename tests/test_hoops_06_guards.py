"""S0.1 AST/Architecture Guards, Tactic Artifact Validator, and S0 Tests for NOGA_06_HOOPS_RSI."""

from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path
from typing import Any

from judges.judge_06_hoops import (
    DEV30_BUNDLE_PATH,
    HOOPS06_FROZEN_REL_PATHS,
    S0_CALIBRATION_06_PATH,
    SPLITS_JSON_PATH,
    check_confirm_preconditions,
    compute_contract_verdict_06,
    run_confirmatory_exam_06,
    verify_full_hoops06_manifest,
    verify_godel_mdl_gate,
    verify_hoops06_disjointness,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
OIE_PKG_DIR = REPO_ROOT / "inventor" / "oie"

SKILLIR_CONSTRUCTOR_NAMES: frozenset[str] = frozenset(
    {
        "prim",
        "fixpoint_node",
        "carrier_map_node",
        "peel_map_node",
        "SkillNode",
    }
)

FORBIDDEN_HARDCODED_H0_NAMES: frozenset[str] = frozenset(
    {
        "INITIAL_TACTICS",
        "DEFAULT_TACTICS",
        "H0_TACTICS",
        "SEED_TACTICS",
        "PREDEFINED_TACTICS",
        "BUILTIN_TACTICS",
        "HARDCODED_TACTICS",
    }
)

TACTIC_CTOR_NAMES: frozenset[str] = frozenset(
    {
        "TacticDef",
        "TacticSpec",
        "TacticRule",
        "TacticProgram",
        "TacticTemplate",
    }
)

# Frozen NOGA_05 legacy exceptions (strictly enumerated from commit 72eee7c; ZERO new modules or lines allowed!)
LEGACY_NOGA05_DEPTH2_ALLOWLIST: frozenset[tuple[str, str]] = frozenset(
    {
        # Frozen NOGA_05 baseline (inventor/oie/baselines.py is in frozen_artifacts)
        ("inventor/oie/baselines.py", "run_quotient_forward_search"),
        # Algebraic identity fuzzing over abstract schema variables VAR_A/VAR_B (not task recipes)
        ("inventor/oie/rewrite.py", "discover_algebraic_rewrite_rules"),
        # Unmodified B1_Flat baseline from commit 72eee7c (single carrier_map_node(fp_e, X_NODE) at L570)
        ("inventor/oie/search.py", "run_oie_search"),
    }
)


def _call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def scan_skillir_constructor_depth(
    source: str,
    *,
    max_depth: int = 1,
    rel_path: str = "<memory>",
    apply_legacy_allowlist: bool = False,
) -> list[str]:
    """Full AST scanner with local-variable depth propagation (`var_depths` via `ast.Name`).

    Detects BOTH direct nesting `prim('a', (), prim('b', (), x))` AND split-variable chains
    `a = prim('b', (), x); b = prim('a', (), a)` exceeding `max_depth` (default `<= 1`).
    """
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []

    def _expr_depth(expr: ast.AST, var_depths: dict[str, int]) -> int:
        if isinstance(expr, ast.Name):
            return var_depths.get(expr.id, 0)
        if isinstance(expr, ast.Call):
            cname = _call_name(expr)
            child_depths = [_expr_depth(a, var_depths) for a in expr.args] + [
                _expr_depth(kw.value, var_depths) for kw in expr.keywords
            ]
            max_child = max(child_depths, default=0)
            if cname in SKILLIR_CONSTRUCTOR_NAMES:
                return 1 + max_child
            return max_child
        if isinstance(expr, (ast.Tuple, ast.List, ast.Set)):
            return max((_expr_depth(e, var_depths) for e in expr.elts), default=0)
        if isinstance(expr, ast.Dict):
            return max((_expr_depth(v, var_depths) for v in expr.values if v is not None), default=0)
        if isinstance(expr, ast.IfExp):
            return max(_expr_depth(expr.body, var_depths), _expr_depth(expr.orelse, var_depths))
        return 0

    def _is_allowlisted(fn_name: str, depth_val: int) -> bool:
        if not apply_legacy_allowlist:
            return False
        if (rel_path, fn_name) not in LEGACY_NOGA05_DEPTH2_ALLOWLIST:
            return False
        # Even in legacy NOGA_05 files, depth >= 3 is NEVER allowed
        return depth_val <= 2

    def _scan_stmts(stmts: list[ast.stmt], var_depths: dict[str, int], fn_name: str) -> None:
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Nested function gets fresh local scope (does not inherit depth from outer loop mutations)
                _scan_stmts(stmt.body, {}, stmt.name)
                continue
            if isinstance(stmt, ast.Assign):
                d = _expr_depth(stmt.value, var_depths)
                if d > max_depth and not _is_allowlisted(fn_name, d):
                    violations.append(
                        f"[H06-Depth] {rel_path}:{stmt.lineno} ({fn_name}): SkillIR constructor depth {d} > {max_depth}"
                    )
                for tgt in stmt.targets:
                    if isinstance(tgt, ast.Name):
                        # Update local variable depth (overwrite on reassignment from non-constructor or track new depth)
                        var_depths[tgt.id] = d
                    elif isinstance(tgt, (ast.Tuple, ast.List)):
                        for elt in tgt.elts:
                            if isinstance(elt, ast.Name):
                                var_depths[elt.id] = d
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                d = _expr_depth(stmt.value, var_depths)
                if d > max_depth and not _is_allowlisted(fn_name, d):
                    violations.append(
                        f"[H06-Depth] {rel_path}:{stmt.lineno} ({fn_name}): SkillIR constructor depth {d} > {max_depth}"
                    )
                if isinstance(stmt.target, ast.Name):
                    var_depths[stmt.target.id] = d
            elif isinstance(stmt, ast.Return) and stmt.value is not None:
                d = _expr_depth(stmt.value, var_depths)
                if d > max_depth and not _is_allowlisted(fn_name, d):
                    violations.append(
                        f"[H06-Depth] {rel_path}:{stmt.lineno} ({fn_name}): return SkillIR depth {d} > {max_depth}"
                    )
            elif isinstance(stmt, ast.Expr):
                d = _expr_depth(stmt.value, var_depths)
                if d > max_depth and not _is_allowlisted(fn_name, d):
                    violations.append(
                        f"[H06-Depth] {rel_path}:{stmt.lineno} ({fn_name}): expr SkillIR depth {d} > {max_depth}"
                    )
            elif isinstance(stmt, ast.If):
                b1 = dict(var_depths)
                b2 = dict(var_depths)
                _scan_stmts(stmt.body, b1, fn_name)
                _scan_stmts(stmt.orelse, b2, fn_name)
                for k in set(b1) | set(b2):
                    var_depths[k] = max(b1.get(k, 0), b2.get(k, 0))
            elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                body_depths = dict(var_depths)
                _scan_stmts(stmt.body, body_depths, fn_name)
                _scan_stmts(stmt.orelse, dict(var_depths), fn_name)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                _scan_stmts(stmt.body, var_depths, fn_name)
            elif isinstance(stmt, ast.Try):
                _scan_stmts(stmt.body, var_depths, fn_name)
                for h in stmt.handlers:
                    _scan_stmts(h.body, dict(var_depths), fn_name)
                _scan_stmts(stmt.orelse, dict(var_depths), fn_name)
                _scan_stmts(stmt.finalbody, dict(var_depths), fn_name)

    _scan_stmts(tree.body, {}, "<module>")
    return violations


def scan_empty_h0_in_python_source(source: str, *, rel_path: str = "<memory>") -> list[str]:
    """Guard ensuring |H_0| == 0 in Python source (no hardcoded initial tactic catalogs in inventor/oie/)."""
    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []

    def _is_nonempty_collection(node: ast.AST) -> bool:
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return len(node.elts) > 0
        if isinstance(node, ast.Dict):
            return len(node.keys) > 0
        return False

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id.upper() in FORBIDDEN_HARDCODED_H0_NAMES:
                    if _is_nonempty_collection(node.value):
                        violations.append(
                            f"[H06-EmptyH0] {rel_path}:{node.lineno}: non-empty hardcoded tactic collection {tgt.id!r}"
                        )
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            if isinstance(node.target, ast.Name) and node.target.id.upper() in FORBIDDEN_HARDCODED_H0_NAMES:
                if _is_nonempty_collection(node.value):
                    violations.append(
                        f"[H06-EmptyH0] {rel_path}:{node.lineno}: non-empty hardcoded tactic collection {node.target.id!r}"
                    )
        elif isinstance(node, ast.Call):
            cname = _call_name(node)
            if cname in TACTIC_CTOR_NAMES:
                # Literal tactic definitions at module level (outside dynamic induction functions) are forbidden
                if any(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in node.args):
                    violations.append(
                        f"[H06-EmptyH0] {rel_path}:{node.lineno}: literal {cname}(...) constructor detected in Python source"
                    )
    return violations


def validate_tactic_artifact_schema(
    artifact: Mapping[str, Any],
    *,
    allowed_pool05_ids: set[str],
) -> list[str]:
    """Validate schema & provenance of promoted tactics H_t (requires >= 3 POOL05 trace IDs + positive Godel-MDL)."""
    errors: list[str] = []
    tactics = artifact.get("tactics")
    if not isinstance(tactics, list):
        return ["Missing or invalid 'tactics' list in H_t artifact."]

    for idx, t in enumerate(tactics):
        if not isinstance(t, dict):
            errors.append(f"tactics[{idx}]: entry must be a dict.")
            continue
        tid = t.get("tactic_id")
        if not isinstance(tid, str) or not tid:
            errors.append(f"tactics[{idx}]: missing non-empty 'tactic_id'.")
        traces = t.get("source_trace_ids")
        if not isinstance(traces, list):
            errors.append(f"tactics[{idx}] ({tid}): missing 'source_trace_ids' list.")
        else:
            valid_unique = {s for s in traces if isinstance(s, str) and s in allowed_pool05_ids}
            invalid = [s for s in traces if not (isinstance(s, str) and s in allowed_pool05_ids)]
            if invalid:
                errors.append(f"tactics[{idx}] ({tid}): trace IDs outside POOL05_TRAIN_100: {invalid}")
            if len(valid_unique) < 3:
                errors.append(
                    f"tactics[{idx}] ({tid}): requires >= 3 distinct POOL05 trace IDs, got {len(valid_unique)}."
                )
        bal = t.get("godel_mdl_balance")
        if not isinstance(bal, dict):
            errors.append(f"tactics[{idx}] ({tid}): missing 'godel_mdl_balance' object.")
        else:
            sb = bal.get("total_speedup_bits")
            mb = bal.get("tactic_mdl_bits")
            nb = bal.get("net_godel_mdl_bits")
            vr = bal.get("val20_regressions")
            if not all(isinstance(x, (int, float)) for x in (sb, mb, nb)):
                errors.append(f"tactics[{idx}] ({tid}): speedup/mdl/net bits must be numeric.")
            else:
                if mb <= 0.0:
                    errors.append(f"tactics[{idx}] ({tid}): tactic_mdl_bits must be > 0.")
                if sb <= mb or nb <= 0.0:
                    errors.append(f"tactics[{idx}] ({tid}): non-positive Godel-MDL balance (net={nb}).")
                if abs((sb - mb) - nb) > 1e-3:
                    errors.append(f"tactics[{idx}] ({tid}): inconsistent net_godel_mdl_bits ({nb} != {sb} - {mb}).")
            if vr != 0:
                errors.append(f"tactics[{idx}] ({tid}): val20_regressions must be 0, got {vr!r}.")
    return errors


def scan_all_hoops06_guards(pkg_dir: Path = OIE_PKG_DIR) -> list[str]:
    """Run all NOGA_06 S0.1 AST guards across the entire inventor/oie/ package."""
    violations: list[str] = []
    for path in sorted(p for p in pkg_dir.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts):
        rel = path.relative_to(REPO_ROOT).as_posix()
        src = path.read_text(encoding="utf-8")
        violations.extend(
            scan_skillir_constructor_depth(src, max_depth=1, rel_path=rel, apply_legacy_allowlist=True)
        )
        violations.extend(scan_empty_h0_in_python_source(src, rel_path=rel))
    return violations


class TestHoops06S0GuardsAndInstruments(unittest.TestCase):
    def test_01_ast_depth_scanner_catches_direct_and_variable_split_nesting(self) -> None:
        # Positive: depth <= 1 passes cleanly
        good_src = (
            "def expand(cur):\n"
            "    a = prim('shift_step', (0, 1, 0), cur)\n"
            "    return a\n"
        )
        self.assertEqual(scan_skillir_constructor_depth(good_src, max_depth=1), [])

        # Negative 1: direct nested literal f(g(x)) MUST be caught
        bad_direct = (
            "def cheat_direct(x):\n"
            "    return prim('recolor_one', (1, 2), prim('shift_step', (0, 1, 0), x))\n"
        )
        v_direct = scan_skillir_constructor_depth(bad_direct, max_depth=1)
        self.assertGreaterEqual(len(v_direct), 1, "Failed to catch direct nested constructor f(g(x))")

        # Negative 2: split across local variables a = g(x); b = f(a) MUST be caught via var_depths!
        bad_split = (
            "def cheat_split(x):\n"
            "    a = prim('shift_step', (0, 1, 0), x)\n"
            "    b = prim('recolor_one', (1, 2), a)\n"
            "    return b\n"
        )
        v_split = scan_skillir_constructor_depth(bad_split, max_depth=1)
        self.assertGreaterEqual(len(v_split), 1, "Failed to catch variable-split nesting a=g(x); b=f(a)")

        # Negative 3: control-form variable chain a -> b -> c MUST be caught!
        bad_ctrl = (
            "def cheat_ctrl(x):\n"
            "    a = prim('dilate_step', (1, 0), x)\n"
            "    b = fixpoint_node(a, x, 32)\n"
            "    c = carrier_map_node(b, x)\n"
            "    return c\n"
        )
        v_ctrl = scan_skillir_constructor_depth(bad_ctrl, max_depth=1)
        self.assertGreaterEqual(len(v_ctrl), 2)

    def test_02_empty_h0_guard_and_tactic_artifact_schema_validator(self) -> None:
        # Empty H_0 passes
        clean_src = "INITIAL_TACTICS = ()\nH0_TACTICS = []\n"
        self.assertEqual(scan_empty_h0_in_python_source(clean_src), [])

        # Non-empty hardcoded H_0 MUST be caught
        bad_h0 = "H0_TACTICS = ['split_sep_nor']\n"
        self.assertTrue(scan_empty_h0_in_python_source(bad_h0))
        bad_ctor = "t = TacticDef('my_recipe', 'prim')\n"
        self.assertTrue(scan_empty_h0_in_python_source(bad_ctor))

        # Tactic artifact provenance & Godel-MDL balance validator
        allowed = {"id_a", "id_b", "id_c", "id_d"}
        valid_art = {
            "tactics": [
                {
                    "tactic_id": "T_01",
                    "source_trace_ids": ["id_a", "id_b", "id_c"],
                    "godel_mdl_balance": {
                        "total_speedup_bits": 24.5,
                        "tactic_mdl_bits": 12.0,
                        "net_godel_mdl_bits": 12.5,
                        "val20_regressions": 0,
                    },
                }
            ]
        }
        self.assertEqual(validate_tactic_artifact_schema(valid_art, allowed_pool05_ids=allowed), [])

        # Reject < 3 traces, unknown trace ID, or regression
        bad_art = {
            "tactics": [
                {
                    "tactic_id": "T_BAD",
                    "source_trace_ids": ["id_a", "dev_leak_id"],
                    "godel_mdl_balance": {
                        "total_speedup_bits": 8.0,
                        "tactic_mdl_bits": 12.0,
                        "net_godel_mdl_bits": -4.0,
                        "val20_regressions": 1,
                    },
                }
            ]
        }
        errs = validate_tactic_artifact_schema(bad_art, allowed_pool05_ids=allowed)
        self.assertGreaterEqual(len(errs), 4)

    def test_03_all_hoops06_guards_zero_violations_on_inventor_oie(self) -> None:
        self.assertEqual(scan_all_hoops06_guards(OIE_PKG_DIR), [])

    def test_04_four_way_disjointness_and_pool05_80_20_split(self) -> None:
        self.assertTrue(DEV30_BUNDLE_PATH.is_file(), "Missing DEV06_CALIB_30 binary bundle")
        self.assertTrue(SPLITS_JSON_PATH.is_file(), "Missing hoops06_splits.json")
        disj = verify_hoops06_disjointness()
        self.assertTrue(disj["ok"], f"Dataset disjointness failed: {disj}")
        self.assertEqual(disj["counts"]["DEV06_CALIB_30"], 30)
        self.assertEqual(disj["counts"]["POOL05_EXTRACT_80"], 80)
        self.assertEqual(disj["counts"]["POOL05_VAL_20"], 20)
        self.assertEqual(disj["counts"]["EXAM05_DISJOINT_100"], 100)
        for name, cnt in disj["overlaps"].items():
            self.assertEqual(cnt, 0, f"Non-zero overlap for {name}: {cnt}")

    def test_05_godel_mdl_gate_promotion_and_automatic_rollback(self) -> None:
        pool_ids = {"p1", "p2", "p3", "p4"}
        # Positive: 0 val regressions + 3 improved tasks with >= 2x reduction > MDL
        pos = verify_godel_mdl_gate(
            tactic_id="T_OK",
            tactic_mdl_bits=5.0,
            source_trace_ids=["p1", "p2", "p3"],
            allowed_pool05_ids=pool_ids,
            val_ops_before={"v0": 1000},
            val_ops_after={"v0": 400},
            eval_ops_before={"e0": 4000, "e1": 4000, "e2": 4000},
            eval_ops_after={"e0": 500, "e1": 500, "e2": 500},
        )
        self.assertTrue(pos.promoted)
        self.assertFalse(pos.rollback_executed)
        self.assertGreater(pos.net_godel_mdl_bits, 0.0)
        self.assertGreaterEqual(pos.mean_speedup_factor, 2.0)

        # Negative: 1 val regression forces automatic rollback even with huge speedup
        neg_reg = verify_godel_mdl_gate(
            tactic_id="T_REGRESS",
            tactic_mdl_bits=5.0,
            source_trace_ids=["p1", "p2", "p3"],
            allowed_pool05_ids=pool_ids,
            val_ops_before={"v0": 1000, "v1": 1000},
            val_ops_after={"v0": None, "v1": 100},
            eval_ops_before={"e0": 10000, "e1": 10000, "e2": 10000},
            eval_ops_after={"e0": 100, "e1": 100, "e2": 100},
        )
        self.assertFalse(neg_reg.promoted)
        self.assertTrue(neg_reg.rollback_executed)
        self.assertEqual(neg_reg.reason, "rejected_validation_regression")

    def test_06_confirm_blocker_and_verdict_calculator(self) -> None:
        # Must refuse --confirm before reading EXAM05 when preconditions are missing
        ok_pre, reasons = check_confirm_preconditions(acknowledge_single_shot=False, dev06_artifact_paths=())
        self.assertFalse(ok_pre)
        self.assertGreaterEqual(len(reasons), 2)
        with self.assertRaises(RuntimeError) as ctx:
            run_confirmatory_exam_06(acknowledge_single_shot=True, dev06_artifact_paths=())
        self.assertIn("0 reads of EXAM05_DISJOINT_100 performed", str(ctx.exception))

        # Mechanical verdict checks per PRE_06 §4
        v_pass = compute_contract_verdict_06(
            full_hoops_seeds_pct=[15.0] * 5,
            b_oe_seeds_pct=[9.0] * 5,
            a1_model_rsi_seeds_pct=[11.0] * 5,
            sigma_seed_pp=1.0,
            fair_trial_ok=True,
        )
        self.assertEqual(v_pass["verdict"], "PASS")

        v_death = compute_contract_verdict_06(
            full_hoops_seeds_pct=[8.0] * 5,
            b_oe_seeds_pct=[8.0] * 5,
            a1_model_rsi_seeds_pct=[8.0] * 5,
            sigma_seed_pp=1.0,
            fair_trial_ok=True,
        )
        self.assertEqual(v_death["verdict"], "ŚMIERĆ")

        v_unres = compute_contract_verdict_06(
            full_hoops_seeds_pct=[12.0] * 5,
            b_oe_seeds_pct=[9.0] * 5,
            a1_model_rsi_seeds_pct=[10.0] * 5,
            sigma_seed_pp=1.0,
            fair_trial_ok=True,
        )
        self.assertEqual(v_unres["verdict"], "NIEROZSTRZYGNIĘTE")

    def test_07_frozen_manifest_06_and_s0_calibration_artifact(self) -> None:
        ok, errs = verify_full_hoops06_manifest(REPO_ROOT)
        self.assertTrue(ok, f"FROZEN_MANIFEST_06 verification failed: {errs}")
        self.assertTrue(S0_CALIBRATION_06_PATH.is_file(), "Missing artifacts/s0_noga06_calibration.json")
        cal = json.loads(S0_CALIBRATION_06_PATH.read_text(encoding="utf-8"))
        self.assertEqual(cal["s0_verdict"], "PASS")
        self.assertEqual(cal["exam05_runs_executed"], 0)
        self.assertEqual(cal["s0_1_guards_and_b1_flat_reference"]["b1_flat_dev_calib_20_seed61"]["exact_match_passed"], 1)
        self.assertTrue(cal["s0_2_positive_godel_control"]["passed"])
        self.assertTrue(cal["s0_3_negative_godel_and_mdl_control"]["passed"])
        self.assertEqual(len(HOOPS06_FROZEN_REL_PATHS), 5)


if __name__ == "__main__":
    unittest.main()
