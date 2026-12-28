"""Stable OIE-Core solver entrypoint invoked lazily by the opaque evaluation harness.

During Stage S0, this module is a clean baseline placeholder (placeholder_s0=True)
delegating to B0/B1 so the frozen evaluation interface is fully wired before S1..Sn.
"""

from __future__ import annotations

import random
import time
from typing import Any, Sequence

from inventor.oie.archive import FlatMacroBag
from inventor.oie.baselines import run_b0_quotient_forward, run_b1_flat_macro_bag
from inventor.oie.contract import SupervisedBatchContract
from inventor.oie.mdl_guard import CausalMDLGuard

PHASE1_BUDGET_OPS = 60_000
PHASE2_BUDGET_OPS = 200_000


def solve_oie_suite(
    method_id: str,
    pool_contracts: Sequence[SupervisedBatchContract],
    target_contracts: Sequence[SupervisedBatchContract],
    seed: int,
    workers: int = 1,
) -> dict[str, Any]:
    """Run a named method over opaque GoalContracts (train pairs only).

    Returns:
      {
        "predictions": {
          "<idx>": {
            "program": SkillNode | None,
            "combinators": dict[str, HigherOrderCombinator],
            "ops_used": int,
            "used_invented_combinator": bool,
            "mdl_rejected": int,
            "rewrite_steps": int,
            "train_solved": bool,
            "budget_utilization_pct": float,
          },
          ...
        },
        "diagnostics": { ... },
      }
    """
    _ = workers
    t0 = time.perf_counter()
    guard = CausalMDLGuard() if method_id != "Abl_NoCausalMDLGuard" else CausalMDLGuard(
        max_mdl_ratio=100.0,
        compact_node_cap=64,
    )

    phase1_ops = 0
    macro_bag = FlatMacroBag(max_size=32)

    if method_id != "B0_QuotientForward_NoInvention" and pool_contracts:
        rng = random.Random(seed)
        order = list(range(len(pool_contracts)))
        rng.shuffle(order)
        for idx in order:
            out_p1 = run_b0_quotient_forward(
                pool_contracts[idx],
                budget_limit=PHASE1_BUDGET_OPS,
                seed=seed + 1000 + idx,
                guard=guard,
            )
            phase1_ops += out_p1.ops_used
            if out_p1.solved_contract or out_p1.best_eval.cell_accuracy >= 0.70:
                macro_bag.record_program(out_p1.best_expr)

    predictions: dict[str, dict[str, Any]] = {}
    for idx, contract in enumerate(target_contracts):
        if method_id == "B0_QuotientForward_NoInvention":
            out = run_b0_quotient_forward(
                contract,
                budget_limit=PHASE2_BUDGET_OPS,
                seed=seed,
                guard=guard,
            )
        else:
            out = run_b1_flat_macro_bag(
                contract,
                macro_bag,
                budget_limit=PHASE2_BUDGET_OPS,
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

    wall_sec = round(time.perf_counter() - t0, 4)
    return {
        "predictions": predictions,
        "diagnostics": {
            "placeholder_s0": True,
            "method_id": method_id,
            "seed": seed,
            "invented_combinators_count": 0,
            "higher_order_combinators_count": 0,
            "combinator_reuse_rate_on_solved": 0.0,
            "archive_size": len(macro_bag.top_macros()),
            "algebraic_rewrite_rules_count": 0,
            "phase1_ops_used": phase1_ops,
            "wall_sec": wall_sec,
        },
    }
