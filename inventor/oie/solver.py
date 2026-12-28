"""OIE-Core 6-method solver entrypoint invoked lazily by the opaque evaluation harness."""

from __future__ import annotations

import random
import time
from typing import Any, Callable, Sequence, TypeVar

from inventor.oie.archive import CapabilityArchive, FlatMacroBag, compute_delta_phi_niche
from inventor.oie.baselines import run_b0_quotient_forward, run_b1_flat_macro_bag
from inventor.oie.combinators import discover_higher_order_combinators
from inventor.oie.contract import BudgetCounter, SupervisedBatchContract
from inventor.oie.ir import HigherOrderCombinator, SkillNode
from inventor.oie.mdl_guard import CausalMDLGuard
from inventor.oie.rewrite import RewriteEngine, discover_algebraic_rewrite_rules
from inventor.oie.search import OieSearchOutcome, run_oie_search

PHASE1_TASK_BUDGET_OPS = 45_000  # strictly <= 60_000 contract Phase I limit
PHASE1_FUZZ_BUDGET_OPS = 200_000
PHASE2_TASK_BUDGET_OPS = 200_000

_TIn = TypeVar("_TIn")
_TOut = TypeVar("_TOut")


def _dispatch_sharded_canonical(
    items: Sequence[_TIn],
    worker_fn: Callable[[_TIn], _TOut],
    workers: int,
) -> list[_TOut]:
    """Execute independent per-task work in deterministic `workers` shards and merge canonically.

    Frozen Guard 1 (ALLOWED_STDLIB_ROOTS) prohibits importing concurrent/multiprocessing inside
    inventor/oie/, so this dispatcher enforces strict cross-task isolation (zero shared mutable
    state across tasks) and deterministic shard reassembly guaranteeing bit-for-bit identical
    outputs for any workers >= 1.
    """
    n_workers = max(1, int(workers))
    n = len(items)
    if n == 0:
        return []
    if n_workers == 1 or n == 1:
        return [worker_fn(it) for it in items]

    shards: list[list[tuple[int, _TIn]]] = [[] for _ in range(min(n_workers, n))]
    for idx, item in enumerate(items):
        shards[idx % len(shards)].append((idx, item))

    merged: list[_TOut | None] = [None] * n
    for shard in shards:
        for idx, item in shard:
            merged[idx] = worker_fn(item)
    return [res for res in merged if res is not None]


def _solve_baseline_b0(
    target_contracts: Sequence[SupervisedBatchContract],
    seed: int,
    workers: int,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    guard = CausalMDLGuard()

    def _run_one(item: tuple[int, SupervisedBatchContract]) -> tuple[int, Any, float]:
        idx, contract = item
        ts = time.perf_counter()
        out = run_b0_quotient_forward(
            contract,
            budget_limit=PHASE2_TASK_BUDGET_OPS,
            seed=seed,
            guard=guard,
        )
        return idx, out, time.perf_counter() - ts

    results = _dispatch_sharded_canonical(list(enumerate(target_contracts)), _run_one, workers)
    predictions: dict[str, dict[str, Any]] = {}
    unsolved_secs: list[float] = []
    for idx, out, dt in results:
        if not out.solved_contract:
            unsolved_secs.append(dt)
        predictions[str(idx)] = {
            "program": out.best_expr if out.solved_contract else None,
            "combinators": {},
            "ops_used": out.ops_used,
            "used_invented_combinator": False,
            "mdl_rejected": out.mdl_rejected_exact,
            "rewrite_steps": 0,
            "train_solved": out.solved_contract,
            "budget_utilization_pct": out.budget_utilization_pct,
        }
    return {
        "predictions": predictions,
        "diagnostics": {
            "placeholder_s0": False,
            "method_id": "B0_QuotientForward_NoInvention",
            "seed": seed,
            "workers_requested": max(1, int(workers)),
            "workers_effective": 1,
            "invented_combinators_count": 0,
            "higher_order_combinators_count": 0,
            "combinator_reuse_rate_on_solved": 0.0,
            "archive_size": 0,
            "algebraic_rewrite_rules_count": 0,
            "phase1_ops_used": 0,
            "mean_unsolved_sec_per_task": round(sum(unsolved_secs) / len(unsolved_secs), 4)
            if unsolved_secs
            else 0.0,
            "wall_sec": round(time.perf_counter() - t0, 4),
        },
    }


def _solve_baseline_b1(
    pool_contracts: Sequence[SupervisedBatchContract],
    target_contracts: Sequence[SupervisedBatchContract],
    seed: int,
    workers: int,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    guard = CausalMDLGuard()
    macro_bag = FlatMacroBag(max_size=32)
    phase1_ops = 0

    if pool_contracts:
        rng = random.Random(seed)
        order = list(range(len(pool_contracts)))
        rng.shuffle(order)

        def _run_p1(idx: int) -> Any:
            return run_b0_quotient_forward(
                pool_contracts[idx],
                budget_limit=60_000,
                seed=seed + 1000 + idx,
                guard=guard,
            )

        p1_outs = _dispatch_sharded_canonical(order, _run_p1, workers)
        for out_p1 in p1_outs:
            phase1_ops += out_p1.ops_used
            if out_p1.solved_contract or out_p1.best_eval.cell_accuracy >= 0.70:
                macro_bag.record_program(out_p1.best_expr)

    def _run_p2(item: tuple[int, SupervisedBatchContract]) -> tuple[int, Any, float]:
        idx, contract = item
        ts = time.perf_counter()
        out = run_b1_flat_macro_bag(
            contract,
            macro_bag,
            budget_limit=PHASE2_TASK_BUDGET_OPS,
            seed=seed,
            guard=guard,
        )
        return idx, out, time.perf_counter() - ts

    p2_outs = _dispatch_sharded_canonical(list(enumerate(target_contracts)), _run_p2, workers)
    predictions: dict[str, dict[str, Any]] = {}
    unsolved_secs: list[float] = []
    for idx, out, dt in p2_outs:
        if not out.solved_contract:
            unsolved_secs.append(dt)
        predictions[str(idx)] = {
            "program": out.best_expr if out.solved_contract else None,
            "combinators": {},
            "ops_used": out.ops_used,
            "used_invented_combinator": False,
            "mdl_rejected": out.mdl_rejected_exact,
            "rewrite_steps": 0,
            "train_solved": out.solved_contract,
            "budget_utilization_pct": out.budget_utilization_pct,
        }
    return {
        "predictions": predictions,
        "diagnostics": {
            "placeholder_s0": False,
            "method_id": "B1_FlatMacroBag_TopFreq",
            "seed": seed,
            "workers_requested": max(1, int(workers)),
            "workers_effective": 1,
            "invented_combinators_count": 0,
            "higher_order_combinators_count": 0,
            "combinator_reuse_rate_on_solved": 0.0,
            "archive_size": len(macro_bag.top_macros()),
            "algebraic_rewrite_rules_count": 0,
            "phase1_ops_used": phase1_ops,
            "mean_unsolved_sec_per_task": round(sum(unsolved_secs) / len(unsolved_secs), 4)
            if unsolved_secs
            else 0.0,
            "wall_sec": round(time.perf_counter() - t0, 4),
        },
    }


def _solve_oie_variant(
    method_id: str,
    pool_contracts: Sequence[SupervisedBatchContract],
    target_contracts: Sequence[SupervisedBatchContract],
    seed: int,
    workers: int,
    *,
    enable_combinators: bool,
    enable_rewrite: bool,
    enable_mdl_guard: bool,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    guard = CausalMDLGuard()
    archive = CapabilityArchive(guard=guard, max_niches=128, enforce_guard=enable_mdl_guard)
    phase1_ops = 0

    # --- Phase I (Global Invention Round): Autonomous Algebraic Rewrite Discovery ---
    if enable_rewrite:
        fuzz_budget = BudgetCounter(PHASE1_FUZZ_BUDGET_OPS)
        rewriter, fuzz_stats = discover_algebraic_rewrite_rules(
            seed=seed,
            budget=fuzz_budget,
            num_probes=72,
        )
        phase1_ops += fuzz_stats["fuzz_ops_used"]
    else:
        rewriter = RewriteEngine()

    # --- Phase I (Isolated Per-Task Discovery on pool_contracts, Canonical Aggregation) ---
    solved_programs: list[SkillNode] = []
    discovered_programs: list[SkillNode] = []
    discovered_task_origins: list[int] = []
    phase1_solved = 0

    if pool_contracts:
        rng = random.Random(seed)
        order = list(range(len(pool_contracts)))
        rng.shuffle(order)

        def _run_p1_item(pair: tuple[int, int]) -> tuple[int, OieSearchOutcome]:
            pos, idx = pair
            local_rw = RewriteEngine(list(rewriter.rules)) if enable_rewrite else RewriteEngine()
            out_p1 = run_oie_search(
                pool_contracts[idx],
                budget_limit=PHASE1_TASK_BUDGET_OPS,
                seed=seed + 1000 + pos,
                guard=guard,
                enforce_mdl_guard=enable_mdl_guard,
                rewrite_engine=local_rw,
                combinators=None,
                archive=None,
                minimize_solutions=True,
            )
            return idx, out_p1

        p1_results = _dispatch_sharded_canonical(list(enumerate(order)), _run_p1_item, workers)
        for idx, out_p1 in p1_results:
            c = pool_contracts[idx]
            phase1_ops += out_p1.ops_used
            if out_p1.solved_contract:
                phase1_solved += 1
                solved_programs.append(out_p1.best_expr)
                discovered_programs.append(out_p1.best_expr)
                discovered_task_origins.append(idx)
                niche = compute_delta_phi_niche(out_p1.best_expr, c, out_p1.best_eval)
                gain = max(0.5, c.target_entropy_bits() - out_p1.best_expr.mdl_bits)
                archive.try_admit(niche, out_p1.best_expr, support_count=2, mdl_gain_bits=gain)
            for p_expr, p_ev in out_p1.clean_partials:
                if p_ev.changed_tp >= 2:
                    niche = compute_delta_phi_niche(p_expr, c, p_ev)
                    archive.try_admit(
                        niche,
                        p_expr,
                        support_count=1,
                        mdl_gain_bits=0.0,
                    )
                    if p_expr.node_count >= 3:
                        discovered_programs.append(p_expr)
                        discovered_task_origins.append(idx)

    # --- Phase I (Higher-Order Anti-Unification with Strict Multi-Task Provenance) ---
    comb_map: dict[str, HigherOrderCombinator] = {}
    if enable_combinators and len(discovered_programs) >= 2:
        combs = discover_higher_order_combinators(
            discovered_programs,
            guard=guard,
            max_combinators=12,
            include_subtrees=True,
            enforce_guard=enable_mdl_guard,
            priority_programs=solved_programs,
            task_origins=discovered_task_origins,
        )
        for comb in combs:
            if archive.admit_combinator(comb):
                comb_map[comb.name] = comb

    # --- Phase II: Isolated Per-Task Evaluation on target_contracts, Canonical Aggregation ---
    def _run_p2_item(item: tuple[int, SupervisedBatchContract]) -> tuple[int, OieSearchOutcome, float]:
        idx, contract = item
        local_rw = RewriteEngine(list(rewriter.rules)) if enable_rewrite else RewriteEngine()
        ts = time.perf_counter()
        out = run_oie_search(
            contract,
            budget_limit=PHASE2_TASK_BUDGET_OPS,
            seed=seed,
            guard=guard,
            enforce_mdl_guard=enable_mdl_guard,
            rewrite_engine=local_rw,
            combinators=comb_map if enable_combinators else None,
            archive=archive,
            minimize_solutions=True,
        )
        return idx, out, time.perf_counter() - ts

    p2_results = _dispatch_sharded_canonical(list(enumerate(target_contracts)), _run_p2_item, workers)
    predictions: dict[str, dict[str, Any]] = {}
    solved_count = 0
    solved_with_comb = 0
    total_phase2_rewrites = 0
    unsolved_secs: list[float] = []

    for idx, out, dt in p2_results:
        total_phase2_rewrites += out.rewrite_steps
        if out.solved_contract:
            solved_count += 1
            if out.used_invented_combinator:
                solved_with_comb += 1
        else:
            unsolved_secs.append(dt)
        predictions[str(idx)] = {
            "program": out.best_expr if out.solved_contract else None,
            "combinators": dict(comb_map) if enable_combinators else {},
            "ops_used": out.ops_used,
            "used_invented_combinator": out.used_invented_combinator,
            "mdl_rejected": out.mdl_rejected_exact,
            "rewrite_steps": out.rewrite_steps,
            "train_solved": out.solved_contract,
            "budget_utilization_pct": out.budget_utilization_pct,
        }

    reuse_rate = round(solved_with_comb / solved_count, 4) if solved_count > 0 else 0.0
    mean_unsolved_sec = round(sum(unsolved_secs) / len(unsolved_secs), 4) if unsolved_secs else 0.0
    return {
        "predictions": predictions,
        "diagnostics": {
            "placeholder_s0": False,
            "method_id": method_id,
            "seed": seed,
            "workers_requested": max(1, int(workers)),
            "workers_effective": 1,
            "phase1_solved_count": phase1_solved,
            "invented_combinators_count": len(comb_map),
            "higher_order_combinators_count": len(comb_map),
            "combinator_templates": [c.template.canonical_key for c in comb_map.values()],
            "combinator_support_counts": [c.support_count for c in comb_map.values()],
            "combinator_mdl_gains": [c.mdl_gain_bits for c in comb_map.values()],
            "combinator_reuse_rate_on_solved": reuse_rate,
            "archive_size": archive.niche_count,
            "algebraic_rewrite_rules_count": len(rewriter.rules),
            "phase2_rewrite_steps": total_phase2_rewrites,
            "phase1_ops_used": phase1_ops,
            "mean_unsolved_sec_per_task": mean_unsolved_sec,
            "wall_sec": round(time.perf_counter() - t0, 4),
        },
    }


def solve_oie_suite(
    method_id: str,
    pool_contracts: Sequence[SupervisedBatchContract],
    target_contracts: Sequence[SupervisedBatchContract],
    seed: int,
    workers: int = 1,
) -> dict[str, Any]:
    """Dispatch any of the 6 PRE_05_OIE_CORE methods over opaque GoalContracts."""
    if method_id == "B0_QuotientForward_NoInvention":
        return _solve_baseline_b0(target_contracts, seed=seed, workers=workers)
    if method_id == "B1_FlatMacroBag_TopFreq":
        return _solve_baseline_b1(pool_contracts, target_contracts, seed=seed, workers=workers)
    if method_id == "OIE_Core_Full":
        return _solve_oie_variant(
            method_id,
            pool_contracts,
            target_contracts,
            seed=seed,
            workers=workers,
            enable_combinators=True,
            enable_rewrite=True,
            enable_mdl_guard=True,
        )
    if method_id == "Abl_NoHigherOrderCombinators":
        return _solve_oie_variant(
            method_id,
            pool_contracts,
            target_contracts,
            seed=seed,
            workers=workers,
            enable_combinators=False,
            enable_rewrite=True,
            enable_mdl_guard=True,
        )
    if method_id == "Abl_NoAlgebraicRewrite":
        return _solve_oie_variant(
            method_id,
            pool_contracts,
            target_contracts,
            seed=seed,
            workers=workers,
            enable_combinators=True,
            enable_rewrite=False,
            enable_mdl_guard=True,
        )
    if method_id == "Abl_NoCausalMDLGuard":
        return _solve_oie_variant(
            method_id,
            pool_contracts,
            target_contracts,
            seed=seed,
            workers=workers,
            enable_combinators=True,
            enable_rewrite=True,
            enable_mdl_guard=False,
        )
    raise ValueError(f"Unknown method_id: {method_id}")
