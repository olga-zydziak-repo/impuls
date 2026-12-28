"""Full-budget Quotient-Forward Search baselines B0 and B1 (plus combinator search helper for S0.2)."""

from __future__ import annotations

import hashlib
import heapq
from dataclasses import dataclass
from typing import Mapping, Sequence

from inventor.oie.archive import FlatMacroBag
from inventor.oie.contract import (
    BatchState,
    BudgetCounter,
    BudgetExceeded,
    GoalContract,
    GoalEvaluation,
)
from inventor.oie.ir import (
    HigherOrderCombinator,
    SkillNode,
    X_NODE,
    carrier_map_node,
    execute_skill,
    fixpoint_node,
    prim,
)
from inventor.oie.mdl_guard import CausalMDLGuard
from inventor.oie.substrate import (
    UNIT_STEP_DELTAS,
    op_axis_compact,
    op_axis_repeat,
    op_axis_tile,
    op_dilate_step,
    op_frame_mirror_col,
    op_frame_mirror_row,
    op_frame_transpose,
    op_keep_color,
    op_mask_diff,
    op_mask_intersect,
    op_mask_overlay,
    op_recolor_one,
    op_shift_step,
    op_stat_recolor_nz,
    op_swap_colors,
)


@dataclass(frozen=True)
class SearchOutcome:
    """Result of solving one GoalContract under a strict primitive_batch_ops budget."""

    solved_contract: bool
    best_expr: SkillNode
    best_eval: GoalEvaluation
    ops_used: int
    budget_limit: int
    budget_utilization_pct: float
    quotient_states: int
    quotient_dedups: int
    mdl_rejected_exact: int


def _tie_hash_int(seed: int, fast_id: int) -> int:
    """Fast deterministic 64-bit splitmix64 tie-breaker controlled exclusively by seed."""
    x = ((fast_id ^ ((seed + 0x9E3779B97F4A7C15) * 0xBF58476D1CE4E5B9)) & 0xFFFFFFFFFFFFFFFF)
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    return x ^ (x >> 31)


def _infer_shape_factors(contract: GoalContract) -> tuple[bool, bool, tuple[int, ...], tuple[int, ...]]:
    """Inspect only contract.shape_summary() to detect same-shape, shrink, or integer scale factors."""
    shapes = contract.shape_summary()
    all_same = all(si == so for si, so in shapes)
    any_shrink = any(so[0] < si[0] or so[1] < si[1] for si, so in shapes)
    row_factors: set[int] = set()
    col_factors: set[int] = set()
    for (ih, iw), (oh, ow) in shapes:
        if oh > ih and oh % ih == 0 and 2 <= (oh // ih) <= 5:
            row_factors.add(oh // ih)
        if ow > iw and ow % iw == 0 and 2 <= (ow // iw) <= 5:
            col_factors.add(ow // iw)
    return all_same, any_shrink, tuple(sorted(row_factors)), tuple(sorted(col_factors))


def _build_unary_op_descriptors(
    contract: GoalContract,
    *,
    include_frame_and_axis: bool,
) -> list[tuple[str, tuple[int | str, ...]]]:
    """Generate elementary S_0 unary operations tailored strictly to contract observables."""
    in_pal, out_pal = contract.palette_summary()
    all_same, any_shrink, r_facs, c_facs = _infer_shape_factors(contract)
    in_nz = [c for c in in_pal if c != 0]
    out_nz = [c for c in out_pal if c != 0]
    all_colors = sorted(set(in_pal) | set(out_pal))

    ops: list[tuple[str, tuple[int | str, ...]]] = []

    if include_frame_and_axis:
        ops.append(("frame_mirror_row", ()))
        ops.append(("frame_mirror_col", ()))
        ops.append(("frame_transpose", ()))
        if any_shrink or not all_same:
            for bg in (0, *in_nz[:2]):
                ops.append(("axis_compact", (0, bg)))
                ops.append(("axis_compact", (1, bg)))
        for f in r_facs:
            ops.append(("axis_repeat", (0, f)))
            ops.append(("axis_tile", (0, f)))
        for f in c_facs:
            ops.append(("axis_repeat", (1, f)))
            ops.append(("axis_tile", (1, f)))

    # Strict S_0 unit step shifts and dilations (deltas in {-1, 0, 1})
    for dr, dc in UNIT_STEP_DELTAS:
        ops.append(("shift_step", (dr, dc, 0)))
    for dr, dc in UNIT_STEP_DELTAS:
        ops.append(("dilate_step", (dr, dc)))

    # Color recolorings and swaps restricted to observed palette
    for src in in_nz[:6]:
        for dst in out_nz[:6]:
            if src != dst:
                ops.append(("recolor_one", (src, dst)))
    # Also allow clearing an observed input color to background 0 if 0 is in output
    if 0 in out_pal:
        for src in in_nz[:5]:
            ops.append(("recolor_one", (src, 0)))
    # Also allow filling 0 -> novel color when novel colors appear
    novel_out = [c for c in out_nz if c not in in_nz]
    for dst in novel_out[:3]:
        ops.append(("recolor_one", (0, dst)))

    for i in range(len(in_nz[:5])):
        for j in range(i + 1, len(in_nz[:5])):
            ops.append(("swap_colors", (in_nz[i], in_nz[j])))

    for c in in_nz[:6]:
        ops.append(("keep_color", (c,)))

    if len(all_colors) >= 2:
        ops.append(("stat_recolor_nz", ("MOST_FREQ_NZ",)))
        ops.append(("stat_recolor_nz", ("LEAST_FREQ_NZ",)))

    return ops


def _apply_unary_fast(
    op_name: str,
    params: tuple[int | str, ...],
    state: BatchState,
    budget: BudgetCounter,
) -> BatchState:
    if op_name == "shift_step":
        return op_shift_step(state, int(params[0]), int(params[1]), int(params[2]), budget)
    if op_name == "dilate_step":
        return op_dilate_step(state, int(params[0]), int(params[1]), budget)
    if op_name == "recolor_one":
        return op_recolor_one(state, int(params[0]), int(params[1]), budget)
    if op_name == "swap_colors":
        return op_swap_colors(state, int(params[0]), int(params[1]), budget)
    if op_name == "keep_color":
        return op_keep_color(state, int(params[0]), budget)
    if op_name == "frame_mirror_row":
        return op_frame_mirror_row(state, budget)
    if op_name == "frame_mirror_col":
        return op_frame_mirror_col(state, budget)
    if op_name == "frame_transpose":
        return op_frame_transpose(state, budget)
    if op_name == "axis_compact":
        return op_axis_compact(state, int(params[0]), int(params[1]), budget)
    if op_name == "axis_repeat":
        return op_axis_repeat(state, int(params[0]), int(params[1]), budget)
    if op_name == "axis_tile":
        return op_axis_tile(state, int(params[0]), int(params[1]), budget)
    if op_name == "stat_recolor_nz":
        return op_stat_recolor_nz(state, str(params[0]), budget)
    raise ValueError(f"Unsupported fast unary op: {op_name}")


def _build_combinator_slot_candidates(contract: GoalContract) -> list[SkillNode]:
    """Compact elementary unary functions F(X) eligible for filling higher-order slots."""
    in_pal, out_pal = contract.palette_summary()
    in_nz = [c for c in in_pal if c != 0]
    out_nz = [c for c in out_pal if c != 0]
    novel_out = [c for c in out_nz if c not in in_nz]
    cands: list[SkillNode] = []
    # Unit spatial steps first
    for dr, dc in UNIT_STEP_DELTAS:
        cands.append(prim("shift_step", (dr, dc, 0), X_NODE))
    for dr, dc in UNIT_STEP_DELTAS:
        cands.append(prim("dilate_step", (dr, dc), X_NODE))
    # Novel output recolorings (high information signal)
    for src in in_nz[:4]:
        for dst in novel_out[:3]:
            cands.append(prim("recolor_one", (src, dst), X_NODE))
    # Within-palette swaps
    for i in range(len(in_nz[:4])):
        for j in range(i + 1, len(in_nz[:4])):
            cands.append(prim("swap_colors", (in_nz[i], in_nz[j]), X_NODE))
    # Elementary frame morphisms first, then unit spatial steps and color transforms
    cands.append(prim("frame_mirror_row", (), X_NODE))
    cands.append(prim("frame_mirror_col", (), X_NODE))
    cands.append(prim("frame_transpose", (), X_NODE))
    return cands[:18]


def run_quotient_forward_search(
    contract: GoalContract,
    *,
    budget_limit: int,
    seed: int,
    guard: CausalMDLGuard | None = None,
    flat_macros: Sequence[SkillNode] = (),
    combinators: Mapping[str, HigherOrderCombinator] | None = None,
) -> SearchOutcome:
    """Full-budget Quotient-Forward Search over S_0 bitboard states.

    - Exact bitboard quotient table merges observationally equivalent states.
    - Deterministic seed-controlled tie-breaking orders equal-cost frontier nodes.
    - Works up to budget_limit (~95-100% utilization on unsolved tasks) without premature cutoff.
    """
    mdl_guard = guard if guard is not None else CausalMDLGuard()
    budget = BudgetCounter(budget_limit)
    x_batch = contract.initial_batch()

    # Quotient map: BatchState.signature -> (node_count, expr)
    seen: dict[tuple[tuple[int, int, tuple[int, ...]], ...], tuple[int, SkillNode]] = {}
    quotient_dedups = 0
    mdl_rejected_exact = 0

    best_expr: SkillNode = X_NODE
    best_eval = contract.evaluate_goal(x_batch, budget)
    seen[x_batch.signature] = (X_NODE.node_count, X_NODE)

    if best_eval.exact_all:
        verdict = mdl_guard.check_task_solution(X_NODE, contract, best_eval)
        if verdict.accepted:
            return SearchOutcome(
                solved_contract=True,
                best_expr=X_NODE,
                best_eval=best_eval,
                ops_used=budget.ops,
                budget_limit=budget.limit,
                budget_utilization_pct=budget.utilization_pct,
                quotient_states=len(seen),
                quotient_dedups=quotient_dedups,
                mdl_rejected_exact=mdl_rejected_exact,
            )
        mdl_rejected_exact += 1

    # Priority frontier: (depth, -acc_bucket, -shape_ok, tie_hash, expr, batch, eval_res)
    # Using a counter secondary key avoids comparing SkillNode / BatchState objects
    frontier: list[tuple[int, int, int, int, int, SkillNode, BatchState, GoalEvaluation]] = []
    # Keep top distinct high-value states for binary mask_overlay / mask_intersect / mask_diff
    top_pool: list[tuple[float, int, SkillNode, BatchState]] = [(best_eval.cell_accuracy, 0, X_NODE, x_batch)]
    seq_id = 1
    MAX_FRONTIER = 2500
    MAX_TOP_POOL = 48

    def _register_candidate(
        expr: SkillNode,
        state: BatchState,
        depth: int,
    ) -> SearchOutcome | None:
        nonlocal quotient_dedups, mdl_rejected_exact, best_expr, best_eval, seq_id
        sig = state.signature
        nc = expr.node_count
        prev = seen.get(sig)
        if prev is not None:
            quotient_dedups += 1
            if nc < prev[0]:
                seen[sig] = (nc, expr)
            return None

        seen[sig] = (nc, expr)
        ev = contract.evaluate_goal(state, budget)

        if ev.exact_all:
            verdict = mdl_guard.check_task_solution(expr, contract, ev)
            if verdict.accepted:
                best_expr = expr
                best_eval = ev
                return SearchOutcome(
                    solved_contract=True,
                    best_expr=expr,
                    best_eval=ev,
                    ops_used=budget.ops,
                    budget_limit=budget.limit,
                    budget_utilization_pct=budget.utilization_pct,
                    quotient_states=len(seen),
                    quotient_dedups=quotient_dedups,
                    mdl_rejected_exact=mdl_rejected_exact,
                )
            mdl_rejected_exact += 1

        if (ev.shape_match_all, ev.cell_accuracy, -nc) > (
            best_eval.shape_match_all,
            best_eval.cell_accuracy,
            -best_expr.node_count,
        ):
            best_expr = expr
            best_eval = ev

        # Insert into bounded frontier with seed-controlled tie breaking
        acc_bucket = int(round(ev.cell_accuracy * 20.0))
        th = _tie_hash_int(seed, expr._fast_id)
        item = (depth, -acc_bucket, 0 if ev.shape_match_all else 1, th, seq_id, expr, state, ev)
        seq_id += 1
        if len(frontier) < MAX_FRONTIER:
            heapq.heappush(frontier, item)
        elif item[:4] < frontier[-1][:4]:
            heapq.heappush(frontier, item)

        # Update top pool for binary mask fusion
        score = ev.cell_accuracy + (0.25 if ev.shape_match_all else 0.0) + 0.15 * ev.changed_precision
        if len(top_pool) < MAX_TOP_POOL:
            top_pool.append((score, th, expr, state))
        else:
            min_idx = min(range(len(top_pool)), key=lambda idx: (top_pool[idx][0], -top_pool[idx][1]))
            if score > top_pool[min_idx][0]:
                top_pool[min_idx] = (score, th, expr, state)
        return None

    heapq.heappush(
        frontier,
        (0, -int(round(best_eval.cell_accuracy * 20.0)), 0 if best_eval.shape_match_all else 1, _tie_hash_int(seed, X_NODE._fast_id), 0, X_NODE, x_batch, best_eval),
    )

    shallow_unary_ops = _build_unary_op_descriptors(contract, include_frame_and_axis=True)
    fast_unary_ops = _build_unary_op_descriptors(contract, include_frame_and_axis=False)

    # Seed-ordered operator lists so tie-breaking is deterministic per seed
    def _op_hash(op_d: tuple[str, tuple[int | str, ...]]) -> int:
        digest = hashlib.blake2b(f"{seed}:{op_d[0]}:{op_d[1]}".encode("utf-8"), digest_size=8).digest()
        return int.from_bytes(digest, "little")

    shallow_unary_ops.sort(key=_op_hash)
    fast_unary_ops.sort(key=_op_hash)

    try:
        # 1. If higher-order combinators are provided (e.g. S0.2 Positive Control / OIE), probe them first!
        if combinators:
            slot_cands = _build_combinator_slot_candidates(contract)
            slot_cands.sort(key=lambda c: _tie_hash_int(seed, c._fast_id))
            for comb_name in sorted(combinators):
                comb = combinators[comb_name]
                if comb.arity == 1:
                    for f0 in slot_cands:
                        app = comb.apply((f0,))
                        st = execute_skill(app, x_batch, budget, combinators)
                        hit = _register_candidate(app, st, depth=1)
                        if hit is not None:
                            return hit
                elif comb.arity == 2:
                    for f0 in slot_cands:
                        for f1 in slot_cands:
                            app = comb.apply((f0, f1))
                            st = execute_skill(app, x_batch, budget, combinators)
                            hit = _register_candidate(app, st, depth=1)
                            if hit is not None:
                                return hit

        # 2. If B1 flat 0-arg macros are supplied, evaluate them on INPUT first
        if flat_macros:
            for macro in flat_macros:
                st = execute_skill(macro, x_batch, budget, combinators)
                hit = _register_candidate(macro, st, depth=1)
                if hit is not None:
                    return hit

        # 3. Closure probes from INPUT: fixpoints of unit dilations
        for dr, dc in UNIT_STEP_DELTAS:
            fp_expr = fixpoint_node(prim("dilate_step", (dr, dc), X_NODE), X_NODE, max_steps=10)
            st = execute_skill(fp_expr, x_batch, budget, combinators)
            hit = _register_candidate(fp_expr, st, depth=1)
            if hit is not None:
                return hit

        # 4. Main full-budget Quotient-Forward expansion loop
        expansions = 0
        binary_cursor = 0
        while budget.remaining >= 4:
            if frontier:
                depth, _, _, _, _, cur_expr, cur_state, _ = heapq.heappop(frontier)
                expansions += 1
                ops_to_try = shallow_unary_ops if depth <= 1 else fast_unary_ops
                for op_name, params in ops_to_try:
                    nxt_state = _apply_unary_fast(op_name, params, cur_state, budget)
                    nxt_expr = prim(op_name, params, cur_expr)
                    hit = _register_candidate(nxt_expr, nxt_state, depth=depth + 1)
                    if hit is not None:
                        return hit

                # Apply top flat macros on shallow frontier states (B1 only)
                if flat_macros and depth == 1 and expansions <= 16:
                    for macro in flat_macros[:12]:
                        composed = macro.substitute_input(cur_expr)
                        if composed.node_count <= 24:
                            st = execute_skill(macro, cur_state, budget, combinators)
                            hit = _register_candidate(composed, st, depth=depth + 1)
                            if hit is not None:
                                return hit

                # Periodically perform binary quotient combinations on top_pool states
                if expansions % 6 == 0 and len(top_pool) >= 2:
                    pool_sorted = sorted(top_pool, key=lambda t: (-t[0], t[1]))
                    n_p = min(len(pool_sorted), 14)
                    for i in range(n_p):
                        _, _, e_a, s_a = pool_sorted[i]
                        for j in range(i + 1, n_p):
                            _, _, e_b, s_b = pool_sorted[j]
                            if e_a.node_count + e_b.node_count + 1 > 28:
                                continue
                            for bin_op in ("mask_overlay", "mask_intersect", "mask_diff"):
                                if bin_op == "mask_overlay":
                                    st1 = op_mask_overlay(s_a, s_b, 0, budget)
                                    h1 = _register_candidate(prim("mask_overlay", (0,), e_a, e_b), st1, depth=depth + 1)
                                    if h1 is not None:
                                        return h1
                                    st2 = op_mask_overlay(s_b, s_a, 0, budget)
                                    h2 = _register_candidate(prim("mask_overlay", (0,), e_b, e_a), st2, depth=depth + 1)
                                    if h2 is not None:
                                        return h2
                                elif bin_op == "mask_intersect":
                                    st = op_mask_intersect(s_a, s_b, budget)
                                    h = _register_candidate(prim("mask_intersect", (), e_a, e_b), st, depth=depth + 1)
                                    if h is not None:
                                        return h
                                else:
                                    st = op_mask_diff(s_a, s_b, budget)
                                    h = _register_candidate(prim("mask_diff", (), e_a, e_b), st, depth=depth + 1)
                                    if h is not None:
                                        return h
            else:
                # Frontier temporarily drained on small state space: expand binary combinations
                # among top_pool to utilize remaining search budget honestly
                pool_sorted = sorted(top_pool, key=lambda t: (-t[0], t[1]))
                if len(pool_sorted) < 2:
                    break
                n_p = len(pool_sorted)
                i = binary_cursor % n_p
                j = (binary_cursor // n_p) % n_p
                binary_cursor += 1
                if i == j:
                    continue
                _, _, e_a, s_a = pool_sorted[i]
                _, _, e_b, s_b = pool_sorted[j]
                st = op_mask_overlay(s_a, s_b, 0, budget)
                hit = _register_candidate(prim("mask_overlay", (0,), e_a, e_b), st, depth=4)
                if hit is not None:
                    return hit
                if binary_cursor > n_p * n_p * 2:
                    # Exhausted finite quotient space; probe remaining fast shifts on top_pool
                    for _, _, e_a, s_a in pool_sorted:
                        for op_name, params in fast_unary_ops:
                            st = _apply_unary_fast(op_name, params, s_a, budget)
                            hit = _register_candidate(prim(op_name, params, e_a), st, depth=5)
                            if hit is not None:
                                return hit
                    break
    except BudgetExceeded:
        pass

    return SearchOutcome(
        solved_contract=False,
        best_expr=best_expr,
        best_eval=best_eval,
        ops_used=budget.ops,
        budget_limit=budget.limit,
        budget_utilization_pct=budget.utilization_pct,
        quotient_states=len(seen),
        quotient_dedups=quotient_dedups,
        mdl_rejected_exact=mdl_rejected_exact,
    )


def run_b0_quotient_forward(
    contract: GoalContract,
    *,
    budget_limit: int,
    seed: int,
    guard: CausalMDLGuard | None = None,
) -> SearchOutcome:
    """Baseline B0_QuotientForward_NoInvention: Archive=empty, no combinators, no rewrite rules."""
    return run_quotient_forward_search(
        contract,
        budget_limit=budget_limit,
        seed=seed,
        guard=guard,
        flat_macros=(),
        combinators=None,
    )


def run_b1_flat_macro_bag(
    contract: GoalContract,
    macro_bag: FlatMacroBag,
    *,
    budget_limit: int,
    seed: int,
    guard: CausalMDLGuard | None = None,
) -> SearchOutcome:
    """Baseline B1_FlatMacroBag_TopFreq: Top-32 0-arg macros ranked by raw frequency."""
    return run_quotient_forward_search(
        contract,
        budget_limit=budget_limit,
        seed=seed,
        guard=guard,
        flat_macros=macro_bag.top_macros(),
        combinators=None,
    )
