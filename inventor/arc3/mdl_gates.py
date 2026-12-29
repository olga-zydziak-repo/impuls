"""Pure-stdlib Causal-MDL & Godel-MDL gates matching PRE_07_ARC3_OMM v1.0 (no judges import)."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any, Mapping, Sequence


def _conditional_surprisal_bits(groups: Mapping[Any, Sequence[Any]]) -> float:
    """Empirical conditional surprisal sum_g N_g * H(outcome | g) in bits."""
    total_bits = 0.0
    for outcomes in groups.values():
        n = len(outcomes)
        if n <= 1:
            continue
        counts = Counter(outcomes)
        if len(counts) <= 1:
            continue
        ent = 0.0
        for cnt in counts.values():
            p = cnt / n
            ent -= p * math.log2(p)
        total_bits += n * ent
    return total_bits


def evaluate_latent_register_causal_mdl(
    transitions: Sequence[tuple[Any, Any, int]],
    *,
    register_mdl_bits: float = 3.5,
    min_resolved_conflicts: int = 1,
) -> dict[str, Any]:
    """Exact Causal-MDL gate for promoting a latent Moore register (parity with judge_07_arc3)."""
    before_groups: dict[Any, list[Any]] = defaultdict(list)
    after_groups: dict[tuple[Any, int], list[Any]] = defaultdict(list)
    reg_vals_per_ctx: dict[Any, set[int]] = defaultdict(set)

    for ctx, outcome, reg_val in transitions:
        rv = int(reg_val)
        before_groups[ctx].append(outcome)
        after_groups[(ctx, rv)].append(outcome)
        reg_vals_per_ctx[ctx].add(rv)

    surprisal_before = _conditional_surprisal_bits(before_groups)
    surprisal_after = _conditional_surprisal_bits(after_groups)
    gain_bits = surprisal_before - surprisal_after

    conflicts_before = 0
    resolved_conflicts = 0
    unresolved_or_contradicted = 0

    for ctx, outs in before_groups.items():
        is_conflict_before = len(set(outs)) >= 2
        if is_conflict_before:
            conflicts_before += 1
        split_has_conflict = False
        for rv in reg_vals_per_ctx[ctx]:
            if len(set(after_groups[(ctx, rv)])) >= 2:
                split_has_conflict = True
                break
        if split_has_conflict:
            unresolved_or_contradicted += 1
        elif is_conflict_before and len(reg_vals_per_ctx[ctx]) >= 2:
            resolved_conflicts += 1

    promoted = (
        resolved_conflicts >= int(min_resolved_conflicts)
        and unresolved_or_contradicted == 0
        and gain_bits > float(register_mdl_bits)
    )
    return {
        "promoted": promoted,
        "rollback": not promoted,
        "surprisal_before_bits": round(surprisal_before, 6),
        "surprisal_after_bits": round(surprisal_after, 6),
        "gain_bits": round(gain_bits, 6),
        "register_mdl_bits": float(register_mdl_bits),
        "conflicts_before": conflicts_before,
        "resolved_conflicts": resolved_conflicts,
        "unresolved_or_contradicted": unresolved_or_contradicted,
        "transitions_checked": len(transitions),
    }


def evaluate_transfer_godel_mdl(
    ops_before_by_level: Sequence[int],
    ops_after_by_level: Sequence[int],
    *,
    macro_mdl_bits: float = 2.0,
    regressed_levels: int = 0,
    min_paired_levels: int = 1,
) -> dict[str, Any]:
    """Exact Godel-MDL gate for promoting a within-game macro-skill / transfer package."""
    n_pairs = min(len(ops_before_by_level), len(ops_after_by_level))
    gain_bits = 0.0
    per_level_regressions = int(regressed_levels)
    for idx in range(n_pairs):
        b = int(ops_before_by_level[idx])
        a = int(ops_after_by_level[idx])
        if b <= 0 or a <= 0:
            per_level_regressions += 1
            continue
        if a > b:
            per_level_regressions += 1
        gain_bits += math.log2(b / a)

    promoted = (
        n_pairs >= int(min_paired_levels)
        and per_level_regressions == 0
        and gain_bits > float(macro_mdl_bits)
    )
    return {
        "promoted": promoted,
        "rollback": not promoted,
        "paired_levels": n_pairs,
        "regressed_levels": per_level_regressions,
        "gain_bits": round(gain_bits, 6),
        "macro_mdl_bits": float(macro_mdl_bits),
    }
