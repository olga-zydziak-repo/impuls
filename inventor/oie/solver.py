"""OIE-Core 6-method solver entrypoint invoked lazily by the opaque evaluation harness."""

from __future__ import annotations

import random
import time
from typing import Any, Sequence

from inventor.oie.archive import CapabilityArchive, FlatMacroBag, compute_delta_phi_niche
from inventor.oie.baselines import run_b0_quotient_forward, run_b1_flat_macro_bag
from inventor.oie.combinators import discover_higher_order_combinators
from inventor.oie.contract import BudgetCounter, SupervisedBatchContract
from inventor.oie.ir import HigherOrderCombinator, SkillNode
from inventor.oie.mdl_guard import CausalMDLGuard
from inventor.oie.rewrite import RewriteEngine, discover_algebraic_rewrite_rules
from inventor.oie.search import run_oie_search

PHASE1_TASK_BUDGET_OPS = 35_000  # strictly <= 60_000 contract Phase I limit
PHASE1_FUZZ_BUDGET_OPS = 200_000
PHASE2_TASK_BUDGET_OPS = 200_000


def _solve_baseline_b0(
    target_contracts: Sequence[SupervisedBatchContract],
    seed: int,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    guard = CausalMDLGuard()
    predictions: dict[str, dict[str, Any]] = {}
    for idx, contract in enumerate(target_contracts):
        out = run_b0_quotient_forward(
            contract,
            budget_limit=PHASE2_TASK_BUDGET_OPS,
            seed=seed,
            guard=guard,
        )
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
            "invented_combinators_count": 0,
            "higher_order_combinators_count": 0,
            "combinator_reuse_rate_on_solved": 0.0,
            "archive_size": 0,
            "algebraic_rewrite_rules_count": 0,
            "phase1_ops_used": 0,
            "wall_sec": round(time.perf_counter() - t0, 4),
        },
    }


def _solve_baseline_b1(
    pool_contracts: Sequence[SupervisedBatchContract],
    target_contracts: Sequence[SupervisedBatchContract],
    seed: int,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    guard = CausalMDLGuard()
    macro_bag = FlatMacroBag(max_size=32)
    phase1_ops = 0

    if pool_contracts:
        rng = random.Random(seed)
        order = list(range(len(pool_contracts)))
        rng.shuffle(order)
        for idx in order:
            out_p1 = run_b0_quotient_forward(
                pool_contracts[idx],
                budget_limit=60_000,
                seed=seed + 1000 + idx,
                guard=guard,
            )
            phase1_ops += out_p1.ops_used
            if out_p1.solved_contract or out_p1.best_eval.cell_accuracy >= 0.70:
                macro_bag.record_program(out_p1.best_expr)

    predictions: dict[str, dict[str, Any]] = {}
    for idx, contract in enumerate(target_contracts):
        out = run_b1_flat_macro_bag(
            contract,
            macro_bag,
            budget_limit=PHASE2_TASK_BUDGET_OPS,
            seed=seed,
            guard=guard,
        )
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
            "invented_combinators_count": 0,
            "higher_order_combinators_count": 0,
            "combinator_reuse_rate_on_solved": 0.0,
            "archive_size": len(macro_bag.top_macros()),
            "algebraic_rewrite_rules_count": 0,
            "phase1_ops_used": phase1_ops,
            "wall_sec": round(time.perf_counter() - t0, 4),
        },
    }


def _solve_oie_variant(
    method_id: str,
    pool_contracts: Sequence[SupervisedBatchContract],
    target_contracts: Sequence[SupervisedBatchContract],
    seed: int,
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

    # --- Phase I (Task Discovery on pool_contracts): Populate DeltaPhi Archive & Programs ---
    solved_programs: list[SkillNode] = []
    discovered_programs: list[SkillNode] = []
    phase1_solved = 0
    if pool_contracts:
        rng = random.Random(seed)
        order = list(range(len(pool_contracts)))
        rng.shuffle(order)
        for pos, idx in enumerate(order):
            c = pool_contracts[idx]
            out_p1 = run_oie_search(
                c,
                budget_limit=PHASE1_TASK_BUDGET_OPS,
                seed=seed + 1000 + pos,
                guard=guard,
                enforce_mdl_guard=enable_mdl_guard,
                rewrite_engine=rewriter,
                combinators=None,
                archive=archive,
                minimize_solutions=True,
            )
            phase1_ops += out_p1.ops_used
            if out_p1.solved_contract:
                phase1_solved += 1
                solved_programs.append(out_p1.best_expr)
                discovered_programs.append(out_p1.best_expr)
                niche = compute_delta_phi_niche(out_p1.best_expr, c, out_p1.best_eval)
                gain = max(0.5, c.target_entropy_bits() - out_p1.best_expr.mdl_bits)
                archive.try_admit(niche, out_p1.best_expr, support_count=2, mdl_gain_bits=gain)
            # Also admit clean zero-FP partial skills (changed_precision == 1.0, changed_tp >= 2)
            for p_expr, p_ev in out_p1.clean_partials:
                if p_ev.changed_tp >= 2:
                    niche = compute_delta_phi_niche(p_expr, c, p_ev)
                    admitted = archive.try_admit(
                        niche,
                        p_expr,
                        support_count=1,
                        mdl_gain_bits=0.0,
                    )
                    if admitted and p_expr.node_count >= 3:
                        discovered_programs.append(p_expr)

    # --- Phase I (Higher-Order Anti-Unification) ---
    comb_map: dict[str, HigherOrderCombinator] = {}
    if enable_combinators and len(discovered_programs) >= 2:
        combs = discover_higher_order_combinators(
            discovered_programs,
            guard=guard,
            max_combinators=12,
            include_subtrees=True,
            enforce_guard=enable_mdl_guard,
            priority_programs=solved_programs,
        )
        for comb in combs:
            if archive.admit_combinator(comb):
                comb_map[comb.name] = comb

    # --- Phase II: Full-Budget Evaluation on target_contracts ---
    predictions: dict[str, dict[str, Any]] = {}
    solved_count = 0
    solved_with_comb = 0
    total_phase2_rewrites = 0

    for idx, contract in enumerate(target_contracts):
        out = run_oie_search(
            contract,
            budget_limit=PHASE2_TASK_BUDGET_OPS,
            seed=seed,
            guard=guard,
            enforce_mdl_guard=enable_mdl_guard,
            rewrite_engine=rewriter,
            combinators=comb_map if enable_combinators else None,
            archive=archive,
            minimize_solutions=True,
        )
        total_phase2_rewrites += out.rewrite_steps
        if out.solved_contract:
            solved_count += 1
            if out.used_invented_combinator:
                solved_with_comb += 1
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
    return {
        "predictions": predictions,
        "diagnostics": {
            "placeholder_s0": False,
            "method_id": method_id,
            "seed": seed,
            "phase1_solved_count": phase1_solved,
            "invented_combinators_count": len(comb_map),
            "higher_order_combinators_count": len(comb_map),
            "combinator_templates": [c.template.canonical_key for c in comb_map.values()],
            "combinator_reuse_rate_on_solved": reuse_rate,
            "archive_size": archive.niche_count,
            "algebraic_rewrite_rules_count": len(rewriter.rules),
            "phase2_rewrite_steps": total_phase2_rewrites,
            "phase1_ops_used": phase1_ops,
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
    _ = workers
    if method_id == "B0_QuotientForward_NoInvention":
        return _solve_baseline_b0(target_contracts, seed=seed)
    if method_id == "B1_FlatMacroBag_TopFreq":
        return _solve_baseline_b1(pool_contracts, target_contracts, seed=seed)
    if method_id == "OIE_Core_Full":
        return _solve_oie_variant(
            method_id,
            pool_contracts,
            target_contracts,
            seed=seed,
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
            enable_combinators=True,
            enable_rewrite=True,
            enable_mdl_guard=False,
        )
    raise ValueError(f"Unknown method_id: {method_id}")
