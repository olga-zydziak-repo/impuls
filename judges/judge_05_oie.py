"""Frozen Opaque S0/S1 Judge and Calibration Harness for NOGA_05_OIE_CORE (ANEKS_05_OIE-1).

Modes:
  --calibrate-s0 [--freeze-s0] [--workers N]
      Runs ONLY S0 controls (S0.2 Positive Control, S0.3 Negative Control incl. constructive
      tabular memorizer rejection) and 5-seed [501..505] calibration of B0 and B1 on
      POOL05_TRAIN_100 with a HARD BLOCK against reading EXAM05_DISJOINT_100.
  --eval-dev [--method METHOD_ID] [--seed SEED] [--workers N]
      Loads POOL05_TRAIN_100 (allow_exam_access=False) and DEV_CALIB_20, passes ONLY
      SupervisedBatchContract (train pairs) to inventor.oie.solver.solve_oie_suite,
      and privately scores returned (program, combinators) on DEV_CALIB_20 test pairs.
  --confirm --i-acknowledge-single-shot-exam05 [--workers N]
      Single-shot confirmatory exam on EXAM05_DISJOINT_100 across [501..505] and all 6
      contract methods. Refuses without acknowledgement flag, refuses if
      artifacts/s1_noga05_results.json already exists, verifies FROZEN_MANIFEST.json
      (all frozen_judges + frozen_artifacts) and AST guards before execution.
  --verify-s0
      Read-only verification of FROZEN_MANIFEST.json (15 .py + 7 frozen_artifacts) and
      disjointness of POOL05_TRAIN_100 / EXAM05_DISJOINT_100 vs _arc_agi_1_frozen_220.bin.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import importlib
import json
import math
import random
import statistics
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from inventor.oie.archive import FlatMacroBag
from inventor.oie.baselines import (
    run_b0_quotient_forward,
    run_quotient_forward_search,
)
from inventor.oie.combinators import (
    discover_higher_order_combinators,
    minimize_skill_causally,
)
from inventor.oie.contract import (
    BatchState,
    BitGrid,
    BudgetCounter,
    BudgetExceeded,
    SupervisedBatchContract,
)
from inventor.oie.ir import SkillNode, X_NODE, execute_skill, prim
from inventor.oie.mdl_guard import CausalMDLGuard
from judges.integrity import canonical_sha256, verify_frozen_judges

REPO_ROOT = Path(__file__).resolve().parent.parent
OIE05_BUNDLE_PATH = REPO_ROOT / "judges" / "_arc_agi_1_oie05_frozen_200.bin"
PRIOR_220_BUNDLE_PATH = REPO_ROOT / "judges" / "_arc_agi_1_frozen_220.bin"
S0_CALIBRATION_PATH = REPO_ROOT / "judges" / "oie05_s0_calibration.json"
MANIFEST_PATH = REPO_ROOT / "judges" / "FROZEN_MANIFEST.json"
CONFIRM_RESULTS_PATH = REPO_ROOT / "artifacts" / "s1_noga05_results.json"

OIE05_BUNDLE_MAGIC = b"OIE5\x00"
OIE05_BUNDLE_SHA256 = "90fad4b44823f0478842b82a74e323b53ec9c72fef0eebbee82d4db117434fcb"

CONFIRMATORY_SEEDS_05: tuple[int, ...] = (501, 502, 503, 504, 505)
ALL_6_CONTRACT_METHODS: tuple[str, ...] = (
    "B0_QuotientForward_NoInvention",
    "B1_FlatMacroBag_TopFreq",
    "OIE_Core_Full",
    "Abl_NoHigherOrderCombinators",
    "Abl_NoAlgebraicRewrite",
    "Abl_NoCausalMDLGuard",
)
FROZEN_ARTIFACT_REL_PATHS: tuple[str, ...] = (
    "judges/_arc_agi_1_frozen_220.bin",
    "judges/_arc_agi_1_oie05_frozen_200.bin",
    "judges/oie05_s0_calibration.json",
    "tests/test_oie_guards.py",
    "inventor/oie/contract.py",
    "inventor/oie/substrate.py",
    "inventor/oie/baselines.py",
)

PHASE1_TASK_BUDGET_OPS = 60_000
PHASE2_TASK_BUDGET_OPS = 200_000
S0_POS_DISCOVERY_BUDGET_OPS = 120_000
S0_POS_CONTROL_BUDGET_OPS = 2_200
S0_NEG_TASK_BUDGET_OPS = 20_000


def _ceil_01(val: float) -> float:
    return math.ceil(val * 10.0 - 1e-12) / 10.0


def _artifact_sha256(path: Path) -> tuple[str, int, str]:
    raw = path.read_bytes()
    if path.suffix in (".py", ".json", ".md", ".txt"):
        norm = raw.replace(b"\r\n", b"\n")
        return hashlib.sha256(norm).hexdigest(), len(norm), "lf"
    return hashlib.sha256(raw).hexdigest(), len(raw), "raw"


def verify_full_oie05_manifest(repo_root: Path = REPO_ROOT) -> tuple[bool, list[str]]:
    """Verify both all frozen_judges (.py files) and all frozen_artifacts in FROZEN_MANIFEST.json."""
    ok_py, errors = verify_frozen_judges(repo_root)
    all_errors = list(errors)
    manifest_file = repo_root / "judges" / "FROZEN_MANIFEST.json"
    if not manifest_file.is_file():
        return False, all_errors + ["Missing judges/FROZEN_MANIFEST.json"]

    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    artifacts = manifest.get("frozen_artifacts", {})
    for rel in FROZEN_ARTIFACT_REL_PATHS:
        if rel not in artifacts:
            all_errors.append(f"Missing frozen_artifacts entry: {rel}")
            continue
        p = repo_root / rel
        if not p.is_file():
            all_errors.append(f"Missing frozen artifact file on disk: {rel}")
            continue
        actual_sha, _, _ = _artifact_sha256(p)
        expected_sha = artifacts[rel].get("sha256")
        if actual_sha != expected_sha:
            all_errors.append(
                f"frozen_artifacts SHA-256 mismatch for {rel}: expected {expected_sha}, actual {actual_sha}"
            )
    return (ok_py and len(all_errors) == 0), all_errors


def _load_oie05_bundle_strict(allow_exam_access: bool = False) -> dict[str, Any]:
    """Load and SHA-256 verify _arc_agi_1_oie05_frozen_200.bin, stripping EXAM05 unless explicitly allowed."""
    raw = OIE05_BUNDLE_PATH.read_bytes()
    if not raw.startswith(OIE05_BUNDLE_MAGIC):
        raise RuntimeError("Invalid magic header in judges/_arc_agi_1_oie05_frozen_200.bin")
    actual_sha = hashlib.sha256(raw).hexdigest()
    if actual_sha != OIE05_BUNDLE_SHA256:
        raise RuntimeError(
            f"OIE05 bundle SHA-256 mismatch: expected {OIE05_BUNDLE_SHA256}, got {actual_sha}"
        )
    data = json.loads(zlib.decompress(raw[len(OIE05_BUNDLE_MAGIC) :]).decode("utf-8"))
    if not allow_exam_access:
        return {
            "schema": data["schema"],
            "bundle_seed": data["bundle_seed"],
            "POOL05_TRAIN_100": data["POOL05_TRAIN_100"],
        }
    return data


def _load_dev_calib_20() -> list[dict[str, Any]]:
    raw_220 = PRIOR_220_BUNDLE_PATH.read_bytes()
    if not raw_220.startswith(b"ARC1\x00"):
        raise RuntimeError("Invalid magic header in judges/_arc_agi_1_frozen_220.bin")
    data_220 = json.loads(zlib.decompress(raw_220[5:]).decode("utf-8"))
    return list(data_220["DEV_CALIB_20"])


def verify_disjointness_with_220_bundle() -> dict[str, Any]:
    """Verify 0 common IDs across POOL05_TRAIN_100, EXAM05_DISJOINT_100, and _arc_agi_1_frozen_220.bin."""
    raw_220 = PRIOR_220_BUNDLE_PATH.read_bytes()
    d220 = json.loads(zlib.decompress(raw_220[5:]).decode("utf-8"))
    raw_200 = OIE05_BUNDLE_PATH.read_bytes()
    d200 = json.loads(zlib.decompress(raw_200[5:]).decode("utf-8"))

    ids_220 = (
        {x["source_id_sha256"] for x in d220["DEV_CALIB_20"]}
        | {x["source_id_sha256"] for x in d220["PHASE1_POOL_100"]}
        | {x["source_id_sha256"] for x in d220["PHASE2_EXAM_100"]}
    )
    ids_pool = {x["source_id_sha256"] for x in d200["POOL05_TRAIN_100"]}
    ids_exam = {x["source_id_sha256"] for x in d200["EXAM05_DISJOINT_100"]}

    res = {
        "pool05_count": len(ids_pool),
        "exam05_count": len(ids_exam),
        "frozen_220_count": len(ids_220),
        "overlap_pool_exam": len(ids_pool & ids_exam),
        "overlap_pool_220": len(ids_pool & ids_220),
        "overlap_exam_220": len(ids_exam & ids_220),
    }
    if (
        res["pool05_count"] != 100
        or res["exam05_count"] != 100
        or res["overlap_pool_exam"] != 0
        or res["overlap_pool_220"] != 0
        or res["overlap_exam_220"] != 0
    ):
        raise RuntimeError(f"Disjointness verification failed: {res}")
    return res


def evaluate_expr_on_test_pairs(
    expr: SkillNode | None,
    test_pairs: list[dict[str, Any]],
    combinators: dict[str, Any] | None = None,
) -> bool:
    """Privately execute a returned SkillNode on test inputs under a fresh BudgetCounter."""
    if expr is None:
        return False
    in_grids = tuple(BitGrid.from_rows(p["input"]) for p in test_pairs)
    expected_grids = tuple(BitGrid.from_rows(p["output"]) for p in test_pairs)
    eval_budget = BudgetCounter(20_000)
    try:
        pred_batch = execute_skill(expr, BatchState(in_grids), eval_budget, combinators)
    except (BudgetExceeded, ValueError):
        return False
    return all(pred == exp for pred, exp in zip(pred_batch.grids, expected_grids))


def _task_to_contract(task: dict[str, Any]) -> SupervisedBatchContract:
    in_grids = [BitGrid.from_rows(p["input"]) for p in task["train"]]
    out_grids = [BitGrid.from_rows(p["output"]) for p in task["train"]]
    return SupervisedBatchContract(in_grids, out_grids)


# ---------------------------------------------------------------------------
# S0.2 Positive Control: Synthetic relational family (6 discovery -> 12 test)
# ---------------------------------------------------------------------------
def _make_synthetic_relational_task(
    rng: random.Random,
    f_op: SkillNode,
    g_op: SkillNode,
    *,
    n_train: int = 3,
    n_test: int = 2,
) -> dict[str, Any]:
    """Generate a synthetic 7x7 task governed by f(g(frame_mirror_row(frame_transpose(X))))."""
    base_frame = prim("frame_mirror_row", (), prim("frame_transpose", (), X_NODE))
    gt_expr = f_op.substitute_input(g_op.substitute_input(base_frame))

    def _sample_grid() -> BitGrid:
        rows = [[0 for _ in range(7)] for _ in range(7)]
        coords = rng.sample([(r, c) for r in range(1, 6) for c in range(1, 6)], 7)
        for idx, (r, c) in enumerate(coords):
            rows[r][c] = (idx % 4) + 1
        return BitGrid.from_rows(rows)

    def _pair() -> dict[str, Any]:
        g_in = _sample_grid()
        b = BudgetCounter(500)
        g_out = execute_skill(gt_expr, BatchState((g_in,)), b).grids[0]
        return {"input": g_in.to_rows(), "output": g_out.to_rows()}

    return {
        "train": [_pair() for _ in range(n_train)],
        "test": [_pair() for _ in range(n_test)],
        "gt_key": gt_expr.canonical_key,
    }


def run_s0_positive_control() -> dict[str, Any]:
    """S0.2 Positive Control: 6 discovery tasks -> anti-unify C(f, g) -> 12 unseen test tasks."""
    rng = random.Random(20260502)
    f_bank = [
        prim("shift_step", (0, 1, 0), X_NODE),
        prim("shift_step", (0, -1, 0), X_NODE),
        prim("shift_step", (1, 0, 0), X_NODE),
        prim("shift_step", (-1, 0, 0), X_NODE),
        prim("dilate_step", (0, 1), X_NODE),
        prim("dilate_step", (1, 0), X_NODE),
    ]
    g_bank = [
        prim("recolor_one", (1, 5), X_NODE),
        prim("recolor_one", (2, 6), X_NODE),
        prim("recolor_one", (3, 7), X_NODE),
        prim("recolor_one", (4, 8), X_NODE),
        prim("swap_colors", (1, 2), X_NODE),
        prim("swap_colors", (3, 4), X_NODE),
    ]

    discovery_pairs = [(f_bank[i], g_bank[i]) for i in range(6)]
    test_pairs_spec = [
        (f_bank[0], g_bank[1]),
        (f_bank[0], g_bank[2]),
        (f_bank[1], g_bank[0]),
        (f_bank[1], g_bank[3]),
        (f_bank[2], g_bank[0]),
        (f_bank[2], g_bank[4]),
        (f_bank[3], g_bank[1]),
        (f_bank[3], g_bank[5]),
        (f_bank[4], g_bank[2]),
        (f_bank[4], g_bank[5]),
        (f_bank[5], g_bank[3]),
        (f_bank[5], g_bank[4]),
    ]

    disc_tasks = [_make_synthetic_relational_task(rng, f, g) for f, g in discovery_pairs]
    test_tasks = [_make_synthetic_relational_task(rng, f, g) for f, g in test_pairs_spec]

    guard = CausalMDLGuard()
    discovered_programs: list[SkillNode] = []
    disc_solved = 0
    for idx, task in enumerate(disc_tasks):
        contract = _task_to_contract(task)
        out = run_b0_quotient_forward(
            contract,
            budget_limit=S0_POS_DISCOVERY_BUDGET_OPS,
            seed=501 + idx,
            guard=guard,
        )
        if out.solved_contract and evaluate_expr_on_test_pairs(out.best_expr, task["test"]):
            disc_solved += 1
            minimized = minimize_skill_causally(out.best_expr, contract, budget_limit=2_000)
            discovered_programs.append(minimized)

    combs = discover_higher_order_combinators(discovered_programs, guard=guard)
    comb_map = {c.name: c for c in combs}

    shallow_b0_passed = 0
    with_comb_passed = 0
    for idx, task in enumerate(test_tasks):
        contract = _task_to_contract(task)
        out_b0 = run_b0_quotient_forward(
            contract,
            budget_limit=S0_POS_CONTROL_BUDGET_OPS,
            seed=601 + idx,
            guard=guard,
        )
        if out_b0.solved_contract and evaluate_expr_on_test_pairs(out_b0.best_expr, task["test"]):
            shallow_b0_passed += 1

        out_ho = run_quotient_forward_search(
            contract,
            budget_limit=S0_POS_CONTROL_BUDGET_OPS,
            seed=601 + idx,
            guard=guard,
            combinators=comb_map,
        )
        if out_ho.solved_contract and evaluate_expr_on_test_pairs(out_ho.best_expr, task["test"], comb_map):
            with_comb_passed += 1

    passed = (shallow_b0_passed <= 3) and (with_comb_passed >= 10) and (len(combs) >= 1)
    return {
        "passed": passed,
        "discovery_solved": disc_solved,
        "discovery_total": len(disc_tasks),
        "combinators_discovered": len(combs),
        "top_combinator": combs[0].template.canonical_key if combs else None,
        "top_combinator_mdl_gain": combs[0].mdl_gain_bits if combs else 0.0,
        "shallow_b0_test_passed": shallow_b0_passed,
        "with_combinator_test_passed": with_comb_passed,
        "test_total": len(test_tasks),
        "control_budget_ops": S0_POS_CONTROL_BUDGET_OPS,
    }


# ---------------------------------------------------------------------------
# S0.3 Negative Control: 20 permuted-output tasks + constructive memorizer subtest
# ---------------------------------------------------------------------------
def _build_constructive_tabular_memorizer() -> tuple[dict[str, Any], SkillNode]:
    """Construct an executable S_0 SkillNode that memorizes 3/3 shuffled 3x3 train pairs."""
    # Each train example has a distinct key color at (0,0) in {1, 2, 3} and an unrelated target grid.
    train_specs = [
        (
            1,
            [[1, 0, 0], [0, 0, 0], [0, 0, 0]],
            [[0, 5, 0], [6, 0, 7], [0, 8, 0]],
        ),
        (
            2,
            [[2, 0, 0], [0, 0, 0], [0, 0, 0]],
            [[7, 0, 8], [0, 5, 0], [9, 0, 6]],
        ),
        (
            3,
            [[3, 0, 0], [0, 0, 0], [0, 0, 0]],
            [[0, 9, 5], [8, 0, 0], [6, 7, 0]],
        ),
    ]
    test_spec = (
        [[4, 0, 0], [0, 0, 0], [0, 0, 0]],
        [[5, 6, 0], [0, 7, 8], [9, 0, 5]],
    )

    def _paint_cell_from_origin(key_color: int, r: int, c: int, dst_color: int) -> SkillNode:
        expr: SkillNode = prim("keep_color", (key_color,), X_NODE)
        for _ in range(r):
            expr = prim("shift_step", (1, 0, 0), expr)
        for _ in range(c):
            expr = prim("shift_step", (0, 1, 0), expr)
        return prim("recolor_one", (key_color, dst_color), expr)

    branches: list[SkillNode] = []
    for key_color, _, target_rows in train_specs:
        cell_exprs: list[SkillNode] = []
        for r_idx in range(3):
            for c_idx in range(3):
                val = target_rows[r_idx][c_idx]
                if val != 0:
                    cell_exprs.append(_paint_cell_from_origin(key_color, r_idx, c_idx, val))
        branch = cell_exprs[0]
        for nxt in cell_exprs[1:]:
            branch = prim("mask_overlay", (0,), branch, nxt)
        branches.append(branch)

    mem_expr = branches[0]
    for b in branches[1:]:
        mem_expr = prim("mask_overlay", (0,), mem_expr, b)

    task = {
        "train": [{"input": inp, "output": out} for _, inp, out in train_specs],
        "test": [{"input": test_spec[0], "output": test_spec[1]}],
    }
    return task, mem_expr


def run_s0_negative_control(pool05_tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """S0.3 Negative Control: 20 permuted-output tasks + constructive tabular memorizer test."""
    rng = random.Random(20260503)
    selected = pool05_tasks[:20]
    guard = CausalMDLGuard()

    train_solved = 0
    test_solved = 0
    mdl_rejected_total = 0

    for idx, orig in enumerate(selected):
        def _permute_grid(rows: list[list[int]]) -> list[list[int]]:
            h = len(rows)
            w = len(rows[0])
            flat = [v for r in rows for v in r]
            if len(set(flat)) <= 1:
                flat = [rng.randint(0, 5) for _ in range(h * w)]
            else:
                rng.shuffle(flat)
            return [flat[r * w : (r + 1) * w] for r in range(h)]

        permuted_task = {
            "train": [{"input": p["input"], "output": _permute_grid(p["output"])} for p in orig["train"]],
            "test": [{"input": p["input"], "output": _permute_grid(p["output"])} for p in orig["test"]],
        }
        contract = _task_to_contract(permuted_task)
        out = run_b0_quotient_forward(
            contract,
            budget_limit=S0_NEG_TASK_BUDGET_OPS,
            seed=701 + idx,
            guard=guard,
        )
        mdl_rejected_total += out.mdl_rejected_exact
        if out.solved_contract:
            train_solved += 1
            if evaluate_expr_on_test_pairs(out.best_expr, permuted_task["test"]):
                test_solved += 1

    # Constructive tabular memorizer subtest (Usterka S0-D fix)
    mem_task, mem_expr = _build_constructive_tabular_memorizer()
    mem_contract = _task_to_contract(mem_task)
    mem_budget = BudgetCounter(20_000)
    mem_state = execute_skill(mem_expr, mem_contract.initial_batch(), mem_budget)
    mem_eval = mem_contract.evaluate_goal(mem_state, mem_budget)
    mem_verdict = guard.check_task_solution(mem_expr, mem_contract, mem_eval)
    mem_test_ok = evaluate_expr_on_test_pairs(mem_expr, mem_task["test"])

    constructive_memorizer_train_exact = bool(mem_eval.exact_all)
    constructive_memorizer_rejected = bool(mem_eval.exact_all and not mem_verdict.accepted)
    if constructive_memorizer_rejected:
        mdl_rejected_total += 1

    train_pct = 100.0 * train_solved / len(selected)
    test_pct = 100.0 * test_solved / len(selected)
    overfit_gap_pp = round(train_pct - test_pct, 4)
    passed = (
        (test_solved == 0)
        and (overfit_gap_pp <= 5.0)
        and constructive_memorizer_train_exact
        and constructive_memorizer_rejected
        and (not mem_test_ok)
        and (mdl_rejected_total >= 1)
    )
    return {
        "passed": passed,
        "total_tasks": len(selected),
        "train_solved": train_solved,
        "test_solved": test_solved,
        "overfit_gap_pp": overfit_gap_pp,
        "mdl_rejected_exact": mdl_rejected_total,
        "constructive_memorizer_train_exact": constructive_memorizer_train_exact,
        "constructive_memorizer_rejected": constructive_memorizer_rejected,
        "constructive_memorizer_reason": mem_verdict.reason,
        "constructive_memorizer_mdl_bits": round(mem_verdict.mdl_bits, 2),
        "constructive_memorizer_entropy_bits": round(mem_verdict.target_entropy_bits, 2),
        "constructive_memorizer_test_solved": mem_test_ok,
    }


# ---------------------------------------------------------------------------
# S0.1 / S0.4 Worker Functions for Parallel Calibration on POOL05_TRAIN_100
# ---------------------------------------------------------------------------
_WORKER_POOL05: list[dict[str, Any]] = []


def _init_s0_worker() -> None:
    global _WORKER_POOL05
    bundle = _load_oie05_bundle_strict(allow_exam_access=False)
    _WORKER_POOL05 = bundle["POOL05_TRAIN_100"]


def _run_b0_single_task(args: tuple[int, int, int]) -> dict[str, Any]:
    task_idx, seed, budget_limit = args
    task = _WORKER_POOL05[task_idx]
    contract = _task_to_contract(task)
    guard = CausalMDLGuard()
    t0 = time.perf_counter()
    out = run_b0_quotient_forward(contract, budget_limit=budget_limit, seed=seed, guard=guard)
    dt = time.perf_counter() - t0
    test_ok = out.solved_contract and evaluate_expr_on_test_pairs(out.best_expr, task["test"])
    return {
        "task_idx": task_idx,
        "train_solved": out.solved_contract,
        "test_solved": test_ok,
        "ops_used": out.ops_used,
        "budget_limit": out.budget_limit,
        "budget_utilization_pct": out.budget_utilization_pct,
        "elapsed_sec": dt,
    }


def _serialize_skill_node(node: SkillNode) -> dict[str, Any]:
    return {
        "k": node.kind,
        "o": node.op,
        "p": list(node.params),
        "a": [_serialize_skill_node(c) for c in node.args],
    }


def _deserialize_skill_node(data: dict[str, Any]) -> SkillNode:
    return SkillNode(
        kind=str(data["k"]),
        op=str(data["o"]),
        params=tuple(data["p"]),
        args=tuple(_deserialize_skill_node(c) for c in data["a"]),
    )


def _run_b1_discover_task(args: tuple[int, int, int]) -> dict[str, Any]:
    task_idx, seed, budget_limit = args
    task = _WORKER_POOL05[task_idx]
    contract = _task_to_contract(task)
    guard = CausalMDLGuard()
    out = run_b0_quotient_forward(contract, budget_limit=budget_limit, seed=seed, guard=guard)
    record_expr = out.best_expr if (out.solved_contract or out.best_eval.cell_accuracy >= 0.70) else None
    return {
        "task_idx": task_idx,
        "train_solved": out.solved_contract,
        "record_expr": _serialize_skill_node(record_expr) if record_expr is not None else None,
    }


def _run_b1_eval_task(args: tuple[int, int, int, list[dict[str, Any]]]) -> dict[str, Any]:
    task_idx, seed, budget_limit, macro_dicts = args
    task = _WORKER_POOL05[task_idx]
    contract = _task_to_contract(task)
    guard = CausalMDLGuard()
    macros = [_deserialize_skill_node(m) for m in macro_dicts]
    t0 = time.perf_counter()
    out = run_quotient_forward_search(
        contract,
        budget_limit=budget_limit,
        seed=seed,
        guard=guard,
        flat_macros=macros,
        combinators=None,
    )
    dt = time.perf_counter() - t0
    test_ok = out.solved_contract and evaluate_expr_on_test_pairs(out.best_expr, task["test"])
    return {
        "task_idx": task_idx,
        "train_solved": out.solved_contract,
        "test_solved": test_ok,
        "ops_used": out.ops_used,
        "budget_limit": out.budget_limit,
        "budget_utilization_pct": out.budget_utilization_pct,
        "elapsed_sec": dt,
    }


def _aggregate_seed_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(records)
    train_ok = sum(1 for r in records if r["train_solved"])
    test_ok = sum(1 for r in records if r["test_solved"])
    unsolved = [r for r in records if not r["train_solved"]]
    mean_util_unsolved = (
        sum(r["budget_utilization_pct"] for r in unsolved) / len(unsolved) if unsolved else 100.0
    )
    mean_sec = sum(r["elapsed_sec"] for r in records) / n
    train_pct = 100.0 * train_ok / n
    test_pct = 100.0 * test_ok / n
    return {
        "exact_match_at_1_passed": test_ok,
        "exact_match_at_1_pct": round(test_pct, 4),
        "train_solved_passed": train_ok,
        "train_solved_pct": round(train_pct, 4),
        "overfit_gap_pp": round(train_pct - test_pct, 4),
        "budget_utilization_unsolved_pct": round(mean_util_unsolved, 4),
        "mean_sec_per_task": round(mean_sec, 4),
    }


def run_s0_calibration(workers: int = 10) -> dict[str, Any]:
    """Run complete S0 controls and 5-seed calibration on POOL05_TRAIN_100 (0 runs on EXAM05)."""
    t_start = time.perf_counter()
    disjoint_info = verify_disjointness_with_220_bundle()
    bundle = _load_oie05_bundle_strict(allow_exam_access=False)
    pool05 = bundle["POOL05_TRAIN_100"]

    pos_ctrl = run_s0_positive_control()
    neg_ctrl = run_s0_negative_control(pool05)

    b0_per_seed: dict[str, dict[str, Any]] = {}
    b1_per_seed: dict[str, dict[str, Any]] = {}

    with concurrent.futures.ProcessPoolExecutor(
        max_workers=workers,
        initializer=_init_s0_worker,
    ) as ex:
        for seed in CONFIRMATORY_SEEDS_05:
            b0_jobs = [(idx, seed, PHASE2_TASK_BUDGET_OPS) for idx in range(len(pool05))]
            b0_res = list(ex.map(_run_b0_single_task, b0_jobs))
            b0_per_seed[str(seed)] = _aggregate_seed_metrics(b0_res)

            rng = random.Random(seed)
            perm = list(range(len(pool05)))
            rng.shuffle(perm)
            fold_a = perm[:50]
            fold_b = perm[50:]

            disc_a_res = list(
                ex.map(_run_b1_discover_task, [(idx, seed + 1000, PHASE1_TASK_BUDGET_OPS) for idx in fold_a])
            )
            bag_a = FlatMacroBag(max_size=32)
            for item in disc_a_res:
                if item["record_expr"] is not None:
                    bag_a.record_program(_deserialize_skill_node(item["record_expr"]))
            macros_a_wire = [_serialize_skill_node(m) for m in bag_a.top_macros()]

            disc_b_res = list(
                ex.map(_run_b1_discover_task, [(idx, seed + 2000, PHASE1_TASK_BUDGET_OPS) for idx in fold_b])
            )
            bag_b = FlatMacroBag(max_size=32)
            for item in disc_b_res:
                if item["record_expr"] is not None:
                    bag_b.record_program(_deserialize_skill_node(item["record_expr"]))
            macros_b_wire = [_serialize_skill_node(m) for m in bag_b.top_macros()]

            eval_b_res = list(
                ex.map(
                    _run_b1_eval_task,
                    [(idx, seed, PHASE2_TASK_BUDGET_OPS, macros_a_wire) for idx in fold_b],
                )
            )
            eval_a_res = list(
                ex.map(
                    _run_b1_eval_task,
                    [(idx, seed, PHASE2_TASK_BUDGET_OPS, macros_b_wire) for idx in fold_a],
                )
            )
            b1_combined = sorted(eval_a_res + eval_b_res, key=lambda r: r["task_idx"])
            b1_metrics = _aggregate_seed_metrics(b1_combined)
            b1_metrics["fold_a_macros_count"] = len(macros_a_wire)
            b1_metrics["fold_b_macros_count"] = len(macros_b_wire)
            b1_per_seed[str(seed)] = b1_metrics

    b0_scores = [b0_per_seed[str(s)]["exact_match_at_1_pct"] for s in CONFIRMATORY_SEEDS_05]
    b1_scores = [b1_per_seed[str(s)]["exact_match_at_1_pct"] for s in CONFIRMATORY_SEEDS_05]
    sigma_b0 = round(statistics.stdev(b0_scores), 4)
    sigma_b1 = round(statistics.stdev(b1_scores), 4)
    delta_b0_pass_pp = max(6.0, _ceil_01(3.0 * sigma_b0))
    delta_b1_pass_pp = max(4.0, _ceil_01(3.0 * sigma_b1))

    b0_mean_util = round(
        statistics.mean(b0_per_seed[str(s)]["budget_utilization_unsolved_pct"] for s in CONFIRMATORY_SEEDS_05),
        4,
    )
    b1_mean_util = round(
        statistics.mean(b1_per_seed[str(s)]["budget_utilization_unsolved_pct"] for s in CONFIRMATORY_SEEDS_05),
        4,
    )
    b0_mean_sec = round(
        statistics.mean(b0_per_seed[str(s)]["mean_sec_per_task"] for s in CONFIRMATORY_SEEDS_05),
        4,
    )
    b1_mean_sec = round(
        statistics.mean(b1_per_seed[str(s)]["mean_sec_per_task"] for s in CONFIRMATORY_SEEDS_05),
        4,
    )

    s0_passed = (
        bool(pos_ctrl["passed"])
        and bool(neg_ctrl["passed"])
        and (sigma_b0 <= 4.00)
        and (b0_mean_util >= 75.0)
        and (b1_mean_util >= 75.0)
        and (b0_mean_sec <= 3.0)
        and (b1_mean_sec <= 3.0)
    )

    return {
        "schema": "OIE05_S0_CALIBRATION_V2_ANEKS1",
        "contract": "docs/legs/PRE_05_OIE_CORE.md",
        "annex": "docs/legs/ANEKS_05_OIE-1.md",
        "contract_version": "v1.0+ANEKS_05_OIE-1",
        "timestamp_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "exam05_runs_executed": 0,
        "bundle_sha256": OIE05_BUNDLE_SHA256,
        "disjointness": disjoint_info,
        "seeds": list(CONFIRMATORY_SEEDS_05),
        "phase1_task_budget_ops": PHASE1_TASK_BUDGET_OPS,
        "phase2_task_budget_ops": PHASE2_TASK_BUDGET_OPS,
        "s0_verdict": "PASS" if s0_passed else "FAILED",
        "positive_control_s0_2": pos_ctrl,
        "negative_control_s0_3": neg_ctrl,
        "calibration_pool05_train_100": {
            "B0_QuotientForward_NoInvention": {
                "per_seed": b0_per_seed,
                "mean_exact_match_at_1_pct": round(statistics.mean(b0_scores), 4),
                "sigma_B0": sigma_b0,
                "mean_budget_utilization_unsolved_pct": b0_mean_util,
                "mean_sec_per_task": b0_mean_sec,
            },
            "B1_FlatMacroBag_TopFreq": {
                "per_seed": b1_per_seed,
                "mean_exact_match_at_1_pct": round(statistics.mean(b1_scores), 4),
                "sigma_B1": sigma_b1,
                "mean_budget_utilization_unsolved_pct": b1_mean_util,
                "mean_sec_per_task": b1_mean_sec,
            },
        },
        "frozen_thresholds": {
            "sigma_B0": sigma_b0,
            "sigma_B1": sigma_b1,
            "DELTA_B0_PASS_PP": delta_b0_pass_pp,
            "DELTA_B1_PASS_PP": delta_b1_pass_pp,
            "formula_B0": "max(6.0, ceil_01(3 * sigma_B0))",
            "formula_B1": "max(4.0, ceil_01(3 * sigma_B1))",
        },
        "total_wall_sec": round(time.perf_counter() - t_start, 3),
    }


def _evaluate_suite_opaquely(
    method_id: str,
    pool_tasks: list[dict[str, Any]],
    target_tasks: list[dict[str, Any]],
    seed: int,
    workers: int,
) -> dict[str, Any]:
    """Opaque judge evaluation: solver receives ONLY train SupervisedBatchContracts."""
    solver_mod = importlib.import_module("inventor.oie.solver")
    pool_contracts = [_task_to_contract(t) for t in pool_tasks]
    target_contracts = [_task_to_contract(t) for t in target_tasks]

    t0 = time.perf_counter()
    suite_out = solver_mod.solve_oie_suite(
        method_id=method_id,
        pool_contracts=pool_contracts,
        target_contracts=target_contracts,
        seed=seed,
        workers=workers,
    )
    elapsed = round(time.perf_counter() - t0, 4)

    preds = suite_out["predictions"]
    train_ok = 0
    test_ok = 0
    used_comb_on_solved = 0
    mdl_rejected_total = 0
    unsolved_utils: list[float] = []

    for idx, task in enumerate(target_tasks):
        entry = preds.get(str(idx)) or preds.get(idx) or {}
        prog = entry.get("program")
        combs = entry.get("combinators") or {}
        ops_used = int(entry.get("ops_used", 0))
        util_pct = float(entry.get("budget_utilization_pct", 100.0 * ops_used / PHASE2_TASK_BUDGET_OPS))
        mdl_rejected_total += int(entry.get("mdl_rejected", 0))

        # Re-verify train exactness privately inside the Judge under fresh BudgetCounter
        tr_ok = False
        if prog is not None:
            tr_ok = evaluate_expr_on_test_pairs(prog, task["train"], combs)
        if tr_ok:
            train_ok += 1
            te_ok = evaluate_expr_on_test_pairs(prog, task["test"], combs)
            if te_ok:
                test_ok += 1
                if entry.get("used_invented_combinator"):
                    used_comb_on_solved += 1
        else:
            unsolved_utils.append(util_pct)

    n = len(target_tasks)
    train_pct = 100.0 * train_ok / n
    test_pct = 100.0 * test_ok / n
    return {
        "method_id": method_id,
        "seed": seed,
        "target_count": n,
        "exact_match_at_1_passed": test_ok,
        "exact_match_at_1_pct": round(test_pct, 4),
        "train_solved_passed": train_ok,
        "train_solved_pct": round(train_pct, 4),
        "overfit_gap_pp": round(train_pct - test_pct, 4),
        "budget_utilization_unsolved_pct": round(
            sum(unsolved_utils) / len(unsolved_utils), 4
        ) if unsolved_utils else 100.0,
        "used_invented_combinator_on_solved": used_comb_on_solved,
        "mdl_rejected_total": mdl_rejected_total,
        "diagnostics": suite_out.get("diagnostics", {}),
        "wall_sec": elapsed,
    }


def run_eval_dev(method_id: str, seed: int, workers: int) -> dict[str, Any]:
    """Opaque DEV_CALIB_20 diagnostic mode (allow_exam_access=False; 0 EXAM05 reads)."""
    bundle = _load_oie05_bundle_strict(allow_exam_access=False)
    pool05 = bundle["POOL05_TRAIN_100"]
    dev20 = _load_dev_calib_20()
    res = _evaluate_suite_opaquely(method_id, pool05, dev20, seed=seed, workers=workers)
    res["dev_gate_target_pct"] = 35.0
    res["dev_gate_passed"] = res["exact_match_at_1_pct"] >= 35.0
    res["exam05_runs_executed"] = 0
    return res


def compute_contract_verdict_05(
    per_method_seeds: dict[str, list[dict[str, Any]]],
    frozen_thresholds: dict[str, Any],
) -> dict[str, Any]:
    """Compute mechanical verdict PASS / SMIERC / NIEROZSTRZYGNIETE from frozen thresholds."""
    delta_b0_req = float(frozen_thresholds["DELTA_B0_PASS_PP"])
    delta_b1_req = float(frozen_thresholds["DELTA_B1_PASS_PP"])

    b0_vals = [r["exact_match_at_1_pct"] for r in per_method_seeds["B0_QuotientForward_NoInvention"]]
    b1_vals = [r["exact_match_at_1_pct"] for r in per_method_seeds["B1_FlatMacroBag_TopFreq"]]
    full_rows = per_method_seeds["OIE_Core_Full"]
    full_vals = [r["exact_match_at_1_pct"] for r in full_rows]
    full_gaps = [r["overfit_gap_pp"] for r in full_rows]
    full_utils = [r["budget_utilization_unsolved_pct"] for r in full_rows]

    mean_b0 = statistics.mean(b0_vals)
    mean_b1 = statistics.mean(b1_vals)
    mean_full = statistics.mean(full_vals)
    mean_gap = statistics.mean(full_gaps)
    mean_util = statistics.mean(full_utils)
    wins_vs_b0 = sum(1 for f, b in zip(full_vals, b0_vals) if f > b)

    fair_trial_ok = mean_util >= 75.0
    for r in full_rows:
        diag = r.get("diagnostics", {})
        if (
            int(diag.get("higher_order_combinators_count", 0)) < 5
            or int(diag.get("algebraic_rewrite_rules_count", 0)) < 10
            or int(diag.get("archive_size", 0)) < 25
        ):
            fair_trial_ok = False

    cond_a = mean_full >= 8.0
    cond_b = (mean_full - mean_b0) >= delta_b0_req and wins_vs_b0 >= 4
    cond_c = (mean_full - mean_b1) >= delta_b1_req
    cond_d = mean_gap <= 1.5

    death_hit = (
        mean_full < 4.0
        or (mean_full - mean_b0) < 1.5
        or (mean_full - mean_b1) <= 0.0
        or mean_gap > 3.0
    )

    if cond_a and cond_b and cond_c and cond_d and fair_trial_ok:
        verdict = "PASS"
    elif fair_trial_ok and death_hit:
        verdict = "ŚMIERĆ"
    else:
        verdict = "NIEROZSTRZYGNIĘTE"

    return {
        "verdict": verdict,
        "fair_trial_ok": fair_trial_ok,
        "mean_full_pct": round(mean_full, 4),
        "mean_b0_pct": round(mean_b0, 4),
        "mean_b1_pct": round(mean_b1, 4),
        "delta_vs_b0_pp": round(mean_full - mean_b0, 4),
        "delta_vs_b1_pp": round(mean_full - mean_b1, 4),
        "wins_vs_b0": wins_vs_b0,
        "mean_overfit_gap_pp": round(mean_gap, 4),
        "mean_budget_utilization_unsolved_pct": round(mean_util, 4),
        "conditions": {
            "a_abs_ge_8pp": cond_a,
            "b_delta_b0_and_4of5": cond_b,
            "c_delta_b1": cond_c,
            "d_overfit_le_1_5pp": cond_d,
            "death_triggered": death_hit,
        },
    }


def run_confirmatory_exam(acknowledge_single_shot: bool, workers: int) -> dict[str, Any]:
    """Single-shot confirmatory run on EXAM05_DISJOINT_100 across [501..505] and all 6 methods."""
    if not acknowledge_single_shot:
        raise RuntimeError(
            "REFUSED: --confirm requires --i-acknowledge-single-shot-exam05. "
            "0 reads of EXAM05_DISJOINT_100 performed."
        )
    if CONFIRM_RESULTS_PATH.exists():
        raise RuntimeError(
            f"REFUSED: Single-shot confirmatory artifact already exists at {CONFIRM_RESULTS_PATH.as_posix()}."
        )

    ok_manifest, manifest_errors = verify_full_oie05_manifest(REPO_ROOT)
    if not ok_manifest:
        raise RuntimeError(f"REFUSED: Frozen manifest verification failed: {manifest_errors}")

    guards_mod = importlib.import_module("tests.test_oie_guards")
    ast_violations = guards_mod.scan_all_oie_guards()
    if ast_violations:
        raise RuntimeError(f"REFUSED: OIE AST guard violations detected: {ast_violations}")

    cal_data = json.loads(S0_CALIBRATION_PATH.read_text(encoding="utf-8"))
    if cal_data.get("s0_verdict") != "PASS":
        raise RuntimeError("REFUSED: S0 calibration verdict is not PASS.")

    bundle = _load_oie05_bundle_strict(allow_exam_access=True)
    pool05 = bundle["POOL05_TRAIN_100"]
    exam05 = bundle["EXAM05_DISJOINT_100"]

    t_all = time.perf_counter()
    per_method_seeds: dict[str, list[dict[str, Any]]] = {m: [] for m in ALL_6_CONTRACT_METHODS}
    for method_id in ALL_6_CONTRACT_METHODS:
        for seed in CONFIRMATORY_SEEDS_05:
            row = _evaluate_suite_opaquely(method_id, pool05, exam05, seed=seed, workers=workers)
            per_method_seeds[method_id].append(row)

    verdict_block = compute_contract_verdict_05(per_method_seeds, cal_data["frozen_thresholds"])
    payload = {
        "schema": "OIE05_S1_CONFIRMATORY_V1",
        "contract": "docs/legs/PRE_05_OIE_CORE.md",
        "annex": "docs/legs/ANEKS_05_OIE-1.md",
        "timestamp_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "seeds": list(CONFIRMATORY_SEEDS_05),
        "frozen_manifest_verified": True,
        "ast_guard_violations": 0,
        "frozen_thresholds": cal_data["frozen_thresholds"],
        "verdict": verdict_block,
        "per_method_seeds": per_method_seeds,
        "total_wall_sec": round(time.perf_counter() - t_all, 3),
    }
    CONFIRM_RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIRM_RESULTS_PATH.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return payload


def update_frozen_manifest_append_oie05() -> dict[str, Any]:
    """Update judges/FROZEN_MANIFEST.json preserving prior 14 .py hashes and freezing all S0 artifacts."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    files = manifest["files"]
    judge05_rel = "judges/judge_05_oie.py"

    # Verify every prior .py entry is unchanged bit-for-bit
    for rel, meta in files.items():
        if rel == judge05_rel:
            continue
        actual = canonical_sha256(REPO_ROOT / rel)
        if actual != meta["sha256_lf"]:
            raise RuntimeError(f"Prior frozen file altered: {rel}")

    norm_py = (REPO_ROOT / judge05_rel).read_bytes().replace(b"\r\n", b"\n")
    files[judge05_rel] = {
        "sha256_lf": hashlib.sha256(norm_py).hexdigest(),
        "size_lf_bytes": len(norm_py),
    }

    artifacts: dict[str, dict[str, Any]] = {}
    for rel in FROZEN_ARTIFACT_REL_PATHS:
        sha, size_b, mode = _artifact_sha256(REPO_ROOT / rel)
        artifacts[rel] = {
            "sha256": sha,
            "size_bytes": size_b,
            "hash_mode": mode,
        }
    manifest["frozen_artifacts"] = artifacts

    MANIFEST_PATH.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    ok, errs = verify_full_oie05_manifest(REPO_ROOT)
    if not ok:
        raise RuntimeError(f"Frozen manifest verification failed after update: {errs}")
    return {
        "verified": ok,
        "py_files_count": len(files),
        "frozen_artifacts_count": len(artifacts),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="NOGA_05_OIE_CORE Opaque S0/S1 Judge Harness")
    parser.add_argument("--calibrate-s0", action="store_true", help="Run S0 controls and POOL05 calibration")
    parser.add_argument(
        "--freeze-s0",
        action="store_true",
        help="Write oie05_s0_calibration.json and freeze all S0 files in FROZEN_MANIFEST.json",
    )
    parser.add_argument("--eval-dev", action="store_true", help="Opaque evaluation on DEV_CALIB_20")
    parser.add_argument("--method", type=str, default="OIE_Core_Full", help="Method ID for --eval-dev")
    parser.add_argument("--seed", type=int, default=51, help="Dev seed for --eval-dev")
    parser.add_argument("--verify-s0", action="store_true", help="Read-only verification of manifest and disjointness")
    parser.add_argument("--confirm", action="store_true", help="Single-shot confirmatory run on EXAM05_DISJOINT_100")
    parser.add_argument(
        "--i-acknowledge-single-shot-exam05",
        action="store_true",
        help="Explicit safety acknowledgement required for --confirm",
    )
    parser.add_argument("--workers", type=int, default=10, help="Worker count")
    args = parser.parse_args()

    if args.confirm:
        result = run_confirmatory_exam(
            acknowledge_single_shot=args.i_acknowledge_single_shot_exam05,
            workers=args.workers,
        )
        print(json.dumps(result["verdict"], indent=2, ensure_ascii=False))
        return 0

    if args.verify_s0:
        ok, errs = verify_full_oie05_manifest(REPO_ROOT)
        disj = verify_disjointness_with_220_bundle()
        print(json.dumps({"verify_full_manifest": ok, "errors": errs, "disjointness": disj}, indent=2))
        return 0 if ok else 1

    if args.eval_dev:
        res = run_eval_dev(method_id=args.method, seed=args.seed, workers=args.workers)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.calibrate_s0:
        result = run_s0_calibration(workers=args.workers)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if result["s0_verdict"] != "PASS":
            return 2
        if args.freeze_s0:
            S0_CALIBRATION_PATH.write_text(
                json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            freeze_info = update_frozen_manifest_append_oie05()
            print(json.dumps({"frozen": freeze_info}, indent=2))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
