"""Frozen S0 Judge and Calibration Harness for NOGA_05_OIE_CORE (PRE_05_OIE_CORE v1.0).

Modes:
  --calibrate-s0 : Runs ONLY S0 controls (S0.2 Positive Control, S0.3 Negative Control)
                   and 5-seed [501..505] calibration of B0 and B1 on POOL05_TRAIN_100
                   with a HARD BLOCK against reading EXAM05_DISJOINT_100 answers.
  --verify-s0    : Read-only verification of FROZEN_MANIFEST.json (prior 14 + NOGA_05)
                   and disjointness of POOL05_TRAIN_100 / EXAM05_DISJOINT_100 vs 220-bundle.
  --confirm      : LOCKED during Stage S0; reserved for the single confirmatory run
                   after S1..Sn completion under PRE_05_OIE_CORE v1.0.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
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
    run_b1_flat_macro_bag,
    run_quotient_forward_search,
)
from inventor.oie.combinators import discover_higher_order_combinators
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

OIE05_BUNDLE_MAGIC = b"OIE5\x00"
OIE05_BUNDLE_SHA256 = "90fad4b44823f0478842b82a74e323b53ec9c72fef0eebbee82d4db117434fcb"

CONFIRMATORY_SEEDS_05: tuple[int, ...] = (501, 502, 503, 504, 505)
PHASE1_TASK_BUDGET_OPS = 60_000
PHASE2_TASK_BUDGET_OPS = 200_000
S0_POS_DISCOVERY_BUDGET_OPS = 120_000
S0_POS_CONTROL_BUDGET_OPS = 2_200
S0_NEG_TASK_BUDGET_OPS = 20_000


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
        # Hard isolation: EXAM05_DISJOINT_100 is stripped completely during S0 calibration
        return {
            "schema": data["schema"],
            "bundle_seed": data["bundle_seed"],
            "POOL05_TRAIN_100": data["POOL05_TRAIN_100"],
        }
    return data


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
    expr: SkillNode,
    test_pairs: list[dict[str, Any]],
    combinators: dict[str, Any] | None = None,
) -> bool:
    """Execute a discovered SkillNode on test inputs and check exact shape+pixel match on all test pairs."""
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
        # Place 7 sparse non-zero cells from colors 1..4 so shifts/dilations/mirrors do not collide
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
    """S0.2 Positive Control: 6 discovery tasks -> anti-unify C(f, g) -> 12 unseen test tasks.

    Requirement: shallow B0 <= 3/12 at S0_POS_CONTROL_BUDGET_OPS;
                 with discovered higher-order combinator C(f, g) >= 10/12 at the same budget.
    """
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
            discovered_programs.append(out.best_expr)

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
# S0.3 Negative Control: 20 permuted-output tasks
# ---------------------------------------------------------------------------
def run_s0_negative_control(pool05_tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """S0.3 Negative Control: 20 tasks with randomly permuted outputs relative to inputs.

    Requirement: 0/20 on test AND overfit_gap_pp <= 5.0 pp under CausalMDLGuard.
    """
    rng = random.Random(20260503)
    selected = pool05_tasks[:20]
    guard = CausalMDLGuard()

    train_solved = 0
    test_solved = 0
    mdl_rejected_total = 0

    for idx, orig in enumerate(selected):
        # Randomly permute cell values within each output grid using independent permutations
        # so input->output has no coherent transformation rule across examples.
        def _permute_grid(rows: list[list[int]]) -> list[list[int]]:
            h = len(rows)
            w = len(rows[0])
            flat = [v for r in rows for v in r]
            if len(set(flat)) <= 1:
                # Ensure non-constant noise grid
                flat = [rng.randint(0, 5) for _ in range(h * w)]
            else:
                rng.shuffle(flat)
            return [flat[r * w : (r + 1) * w] for r in range(h)]

        # Also swap target outputs across distinct examples when possible
        permuted_task = {
            "train": [
                {"input": p["input"], "output": _permute_grid(p["output"])}
                for p in orig["train"]
            ],
            "test": [
                {"input": p["input"], "output": _permute_grid(p["output"])}
                for p in orig["test"]
            ],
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

    train_pct = 100.0 * train_solved / len(selected)
    test_pct = 100.0 * test_solved / len(selected)
    overfit_gap_pp = round(train_pct - test_pct, 4)
    passed = (test_solved == 0) and (overfit_gap_pp <= 5.0)
    return {
        "passed": passed,
        "total_tasks": len(selected),
        "train_solved": train_solved,
        "test_solved": test_solved,
        "overfit_gap_pp": overfit_gap_pp,
        "mdl_rejected_exact": mdl_rejected_total,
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
        "expr_key": out.best_expr.canonical_key if out.solved_contract else "",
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
    # Record solved expressions or high-accuracy partial expressions into flat bag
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
    bag = FlatMacroBag(max_size=32)
    # Rebuild macro list deterministically in exact frequency order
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
    _ = bag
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


def run_s0_calibration(workers: int = 12) -> dict[str, Any]:
    """Run complete S0 controls and 5-seed calibration on POOL05_TRAIN_100 (0 runs on EXAM05)."""
    t_start = time.perf_counter()
    disjoint_info = verify_disjointness_with_220_bundle()
    bundle = _load_oie05_bundle_strict(allow_exam_access=False)
    pool05 = bundle["POOL05_TRAIN_100"]

    # S0.2 Positive Control
    pos_ctrl = run_s0_positive_control()
    # S0.3 Negative Control
    neg_ctrl = run_s0_negative_control(pool05)

    # S0.1 / S0.4 Calibration of B0 and B1 (50/50 CV) on POOL05_TRAIN_100 across seeds [501..505]
    b0_per_seed: dict[str, dict[str, Any]] = {}
    b1_per_seed: dict[str, dict[str, Any]] = {}

    with concurrent.futures.ProcessPoolExecutor(
        max_workers=workers,
        initializer=_init_s0_worker,
    ) as ex:
        for seed in CONFIRMATORY_SEEDS_05:
            # --- B0 on all 100 tasks of POOL05_TRAIN_100 ---
            b0_jobs = [(idx, seed, PHASE2_TASK_BUDGET_OPS) for idx in range(len(pool05))]
            b0_res = list(ex.map(_run_b0_single_task, b0_jobs))
            b0_per_seed[str(seed)] = _aggregate_seed_metrics(b0_res)

            # --- B1 with seed-permuted 50/50 cross-validation split on POOL05_TRAIN_100 ---
            rng = random.Random(seed)
            perm = list(range(len(pool05)))
            rng.shuffle(perm)
            fold_a = perm[:50]
            fold_b = perm[50:]

            # Discover on Fold A (60k ops) -> Eval on Fold B (200k ops)
            disc_a_res = list(
                ex.map(_run_b1_discover_task, [(idx, seed + 1000, PHASE1_TASK_BUDGET_OPS) for idx in fold_a])
            )
            bag_a = FlatMacroBag(max_size=32)
            for item in disc_a_res:
                if item["record_expr"] is not None:
                    bag_a.record_program(_deserialize_skill_node(item["record_expr"]))
            macros_a_wire = [_serialize_skill_node(m) for m in bag_a.top_macros()]

            # Discover on Fold B (60k ops) -> Eval on Fold A (200k ops)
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
    delta_b0_pass_pp = max(4.00, round(2.0 * sigma_b0, 4))
    delta_b1_pass_pp = max(2.50, round(2.0 * sigma_b1, 4))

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

    payload = {
        "schema": "OIE05_S0_CALIBRATION_V1",
        "contract": "docs/legs/PRE_05_OIE_CORE.md",
        "contract_version": "v1.0",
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
        },
        "total_wall_sec": round(time.perf_counter() - t_start, 3),
    }
    return payload


def update_frozen_manifest_append_oie05() -> dict[str, Any]:
    """Append NOGA_05 frozen entries to judges/FROZEN_MANIFEST.json without altering prior 14 entries."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    files = manifest["files"]

    # Record prior 14 hashes before adding judge_05_oie.py
    prior_entries = dict(files)
    judge05_rel = "judges/judge_05_oie.py"
    judge05_path = REPO_ROOT / judge05_rel
    norm_py = judge05_path.read_bytes().replace(b"\r\n", b"\n")
    files[judge05_rel] = {
        "sha256_lf": hashlib.sha256(norm_py).hexdigest(),
        "size_lf_bytes": len(norm_py),
    }

    # Verify every prior entry is unchanged
    for rel, meta in prior_entries.items():
        if rel == judge05_rel:
            continue
        actual = canonical_sha256(REPO_ROOT / rel)
        if actual != meta["sha256_lf"]:
            raise RuntimeError(f"Prior frozen file altered: {rel}")

    artifacts = manifest.get("frozen_artifacts", {})
    bin_raw = OIE05_BUNDLE_PATH.read_bytes()
    artifacts["judges/_arc_agi_1_oie05_frozen_200.bin"] = {
        "sha256": hashlib.sha256(bin_raw).hexdigest(),
        "size_bytes": len(bin_raw),
    }
    cal_raw = S0_CALIBRATION_PATH.read_bytes().replace(b"\r\n", b"\n")
    artifacts["judges/oie05_s0_calibration.json"] = {
        "sha256": hashlib.sha256(cal_raw).hexdigest(),
        "size_lf_bytes": len(cal_raw),
    }
    manifest["frozen_artifacts"] = artifacts

    MANIFEST_PATH.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    ok, errs = verify_frozen_judges(REPO_ROOT)
    if not ok:
        raise RuntimeError(f"Frozen manifest verification failed after update: {errs}")
    return {"verified": ok, "py_files_count": len(files), "frozen_artifacts_count": len(artifacts)}


def main() -> int:
    parser = argparse.ArgumentParser(description="NOGA_05_OIE_CORE S0 Judge & Calibration Harness")
    parser.add_argument("--calibrate-s0", action="store_true", help="Run S0 controls and POOL05 calibration")
    parser.add_argument("--freeze-s0", action="store_true", help="Write oie05_s0_calibration.json and append to FROZEN_MANIFEST.json")
    parser.add_argument("--verify-s0", action="store_true", help="Read-only verification of manifest and disjointness")
    parser.add_argument("--confirm", action="store_true", help="LOCKED during S0; confirmatory exam runner")
    parser.add_argument("--workers", type=int, default=12, help="ProcessPoolExecutor worker count")
    args = parser.parse_args()

    if args.confirm:
        raise RuntimeError(
            "LOCKED: --confirm (EXAM05_DISJOINT_100) is strictly forbidden during Stage S0. "
            "Complete S1..Sn on DEV_CALIB_20 / POOL05_TRAIN_100 first."
        )

    if args.verify_s0:
        ok, errs = verify_frozen_judges(REPO_ROOT)
        disj = verify_disjointness_with_220_bundle()
        print(json.dumps({"verify_frozen_judges": ok, "errors": errs, "disjointness": disj}, indent=2))
        return 0 if ok else 1

    if args.calibrate_s0:
        result = run_s0_calibration(workers=args.workers)
        print(json.dumps(result, indent=2))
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
