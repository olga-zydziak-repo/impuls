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
    execute_skill,
    fixpoint_node,
    prim,
)
from inventor.oie.mdl_guard import CausalMDLGuard
from inventor.oie.substrate import (
    UNIT_STEP_DELTAS,
    op_axis_compact,
    op_axis_repeat,
    op_axis_repeat_to_ref,
    op_axis_slice_mask,
    op_axis_tile,
    op_axis_tile_to_ref,
    op_dilate_step,
    op_first_nonzero_seed,
    op_frame_mirror_col,
    op_frame_mirror_row,
    op_frame_transpose,
    op_grow_step_masked,
    op_keep_color,
    op_mask_diff,
    op_mask_intersect,
    op_mask_overlay,
    op_recolor_one,
    op_shift_step,
    op_stat_recolor_nz,
    op_swap_colors,
)

FRAME_OPS: frozenset[str] = frozenset({"frame_mirror_row", "frame_mirror_col", "frame_transpose"})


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
        ops.append(("first_nonzero_seed", ()))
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

    # Strict S_0 unit step shifts (pad_color from {0} plus observed input background color if non-zero)
    pad_colors: list[int] = [0]
    if 0 not in in_pal and in_nz:
        pad_colors.append(in_nz[0])
    elif include_frame_and_axis and len(in_nz) == 1:
        pad_colors.append(in_nz[0])
    for pad_c in pad_colors:
        for dr, dc in UNIT_STEP_DELTAS:
            ops.append(("shift_step", (dr, dc, pad_c)))
    for dr, dc in UNIT_STEP_DELTAS:
        ops.append(("dilate_step", (dr, dc)))

    # Color recolorings and swaps restricted to observed palette
    for src in in_nz[:6]:
        for dst in out_nz[:6]:
            if src != dst:
                ops.append(("recolor_one", (src, dst)))
    if 0 in out_pal:
        for src in in_nz[:5]:
            ops.append(("recolor_one", (src, 0)))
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
    if op_name == "first_nonzero_seed":
        return op_first_nonzero_seed(state, budget)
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
    for dr, dc in UNIT_STEP_DELTAS:
        cands.append(prim("shift_step", (dr, dc, 0), X_NODE))
    for dr, dc in UNIT_STEP_DELTAS:
        cands.append(prim("dilate_step", (dr, dc), X_NODE))
    for src in in_nz[:4]:
        for dst in novel_out[:3]:
            cands.append(prim("recolor_one", (src, dst), X_NODE))
    for i in range(len(in_nz[:4])):
        for j in range(i + 1, len(in_nz[:4])):
            cands.append(prim("swap_colors", (in_nz[i], in_nz[j]), X_NODE))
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
    - Proper heap pruning via heapq.nsmallest when frontier exceeds 2 * MAX_FRONTIER.
    - Frame morphisms and 1-axis S_0 ops remain reachable above depth 1 with controlled branching.
    """
    mdl_guard = guard if guard is not None else CausalMDLGuard()
    budget = BudgetCounter(budget_limit)
    x_batch = contract.initial_batch()
    all_same_shape, any_shrink, _, _ = _infer_shape_factors(contract)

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

    frontier: list[tuple[int, int, int, int, int, SkillNode, BatchState, GoalEvaluation]] = []
    top_pool: list[tuple[float, int, SkillNode, BatchState]] = [(best_eval.cell_accuracy, 0, X_NODE, x_batch)]
    seq_id = 1
    MAX_FRONTIER = 2048
    MAX_TOP_POOL = 24
    top_pool_min_score = -1.0

    def _register_candidate(
        expr: SkillNode,
        state: BatchState,
        depth: int,
    ) -> SearchOutcome | None:
        nonlocal quotient_dedups, mdl_rejected_exact, best_expr, best_eval, seq_id, frontier, top_pool_min_score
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

        acc_bucket = int(round(ev.cell_accuracy * 20.0))
        th = _tie_hash_int(seed, expr._fast_id)
        item = (depth, -acc_bucket, 0 if ev.shape_match_all else 1, th, seq_id, expr, state, ev)
        seq_id += 1
        heapq.heappush(frontier, item)
        if len(frontier) > 2 * MAX_FRONTIER:
            frontier = heapq.nsmallest(MAX_FRONTIER, frontier)
            heapq.heapify(frontier)

        score = ev.cell_accuracy + (0.25 if ev.shape_match_all else 0.0) + 0.15 * ev.changed_precision
        if len(top_pool) < MAX_TOP_POOL:
            top_pool.append((score, th, expr, state))
            if len(top_pool) == MAX_TOP_POOL:
                top_pool_min_score = min(t[0] for t in top_pool)
        elif score > top_pool_min_score:
            min_idx = min(range(len(top_pool)), key=lambda idx: (top_pool[idx][0], -top_pool[idx][1]))
            if score > top_pool[min_idx][0]:
                top_pool[min_idx] = (score, th, expr, state)
                top_pool_min_score = min(t[0] for t in top_pool)
        return None

    heapq.heappush(
        frontier,
        (
            0,
            -int(round(best_eval.cell_accuracy * 20.0)),
            0 if best_eval.shape_match_all else 1,
            _tie_hash_int(seed, X_NODE._fast_id),
            0,
            X_NODE,
            x_batch,
            best_eval,
        ),
    )

    full_unary_ops = _build_unary_op_descriptors(contract, include_frame_and_axis=True)
    fast_unary_ops = _build_unary_op_descriptors(contract, include_frame_and_axis=False)
    pure_frame_ops: list[tuple[str, tuple[int | str, ...]]] = [
        ("frame_mirror_row", ()),
        ("frame_mirror_col", ()),
        ("frame_transpose", ()),
    ]

    def _op_hash(op_d: tuple[str, tuple[int | str, ...]]) -> int:
        digest = hashlib.blake2b(f"{seed}:{op_d[0]}:{op_d[1]}".encode("utf-8"), digest_size=8).digest()
        return int.from_bytes(digest, "little")

    full_unary_ops.sort(key=_op_hash)
    fast_unary_ops.sort(key=_op_hash)
    pure_frame_ops.sort(key=_op_hash)

    try:
        # 1. Higher-order combinators (when supplied)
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

        # 2. B1 flat 0-arg macros on INPUT
        if flat_macros:
            for macro in flat_macros:
                st = execute_skill(macro, x_batch, budget, combinators)
                hit = _register_candidate(macro, st, depth=1)
                if hit is not None:
                    return hit

        # 3. Closure probes from INPUT: fixpoints of unit dilations + seed growth
        for dr, dc in UNIT_STEP_DELTAS:
            fp_expr = fixpoint_node(prim("dilate_step", (dr, dc), X_NODE), X_NODE, max_steps=16)
            st = execute_skill(fp_expr, x_batch, budget, combinators)
            hit = _register_candidate(fp_expr, st, depth=1)
            if hit is not None:
                return hit

        # 4. Full-budget Quotient-Forward expansion loop
        expansions = 0
        binary_cursor = 0
        while budget.remaining >= 4:
            if frontier:
                depth, _, _, _, _, cur_expr, cur_state, cur_ev = heapq.heappop(frontier)
                expansions += 1
                # Frame/1-axis morphisms enabled at depth <= 2, whenever shape does not match,
                # and periodically at depth >= 3 (controlled branching for <= 3.0 s/task wall fuse)
                use_full = (
                    depth <= 1
                    or (depth == 2 and expansions % 8 == 0)
                    or (depth >= 3 and (not cur_ev.shape_match_all) and expansions % 16 == 0)
                )
                ops_to_try = full_unary_ops if use_full else fast_unary_ops
                for op_name, params in ops_to_try:
                    # Avoid immediate involution frame_op(frame_op(x))
                    if op_name in FRAME_OPS and cur_expr.kind == "PRIM" and cur_expr.op == op_name:
                        continue
                    nxt_state = _apply_unary_fast(op_name, params, cur_state, budget)
                    nxt_expr = prim(op_name, params, cur_expr)
                    hit = _register_candidate(nxt_expr, nxt_state, depth=depth + 1)
                    if hit is not None:
                        return hit

                # Also allow composing frame morphisms on top of deeper non-frame states
                if not use_full and expansions % 16 == 0 and cur_expr.op not in FRAME_OPS:
                    for op_name, params in pure_frame_ops:
                        nxt_state = _apply_unary_fast(op_name, params, cur_state, budget)
                        nxt_expr = prim(op_name, params, cur_expr)
                        hit = _register_candidate(nxt_expr, nxt_state, depth=depth + 1)
                        if hit is not None:
                            return hit

                # B1 flat 0-arg macros expanded also above depth == 1 (depths 1..3)
                if flat_macros and 1 <= depth <= 3 and expansions <= 48:
                    macro_slice = flat_macros[:12] if depth == 1 else flat_macros[:6]
                    for macro in macro_slice:
                        composed = macro.substitute_input(cur_expr)
                        if composed.node_count <= 28:
                            st = execute_skill(macro, cur_state, budget, combinators)
                            hit = _register_candidate(composed, st, depth=depth + 1)
                            if hit is not None:
                                return hit

                # Periodic binary quotient combinations & 1-axis mask/ref morphisms on top_pool
                if expansions % 6 == 0 and len(top_pool) >= 2:
                    pool_sorted = sorted(top_pool, key=lambda t: (-t[0], t[1]))
                    n_p = min(len(pool_sorted), 12)
                    do_axis_ref = (any_shrink or not all_same_shape) and (expansions % 24 == 0)
                    for i in range(n_p):
                        _, _, e_a, s_a = pool_sorted[i]
                        # 1-axis mask slicing and reference resizing when shapes vary
                        if do_axis_ref and i < 3 and e_a.node_count <= 16:
                            for axis in (0, 1):
                                st_sl = op_axis_slice_mask(x_batch, s_a, axis, True, budget)
                                h_sl = _register_candidate(
                                    prim("axis_slice_mask", (axis, 1), X_NODE, e_a),
                                    st_sl,
                                    depth=depth + 1,
                                )
                                if h_sl is not None:
                                    return h_sl
                                st_rp = op_axis_repeat_to_ref(s_a, x_batch, axis, budget)
                                h_rp = _register_candidate(
                                    prim("axis_repeat_to_ref", (axis,), e_a, X_NODE),
                                    st_rp,
                                    depth=depth + 1,
                                )
                                if h_rp is not None:
                                    return h_rp
                                st_tl = op_axis_tile_to_ref(s_a, x_batch, axis, budget)
                                h_tl = _register_candidate(
                                    prim("axis_tile_to_ref", (axis,), e_a, X_NODE),
                                    st_tl,
                                    depth=depth + 1,
                                )
                                if h_tl is not None:
                                    return h_tl
                        for j in range(i + 1, n_p):
                            _, _, e_b, s_b = pool_sorted[j]
                            if e_a.node_count + e_b.node_count + 1 > 28:
                                continue
                            st1 = op_mask_overlay(s_a, s_b, 0, budget)
                            h1 = _register_candidate(prim("mask_overlay", (0,), e_a, e_b), st1, depth=depth + 1)
                            if h1 is not None:
                                return h1
                            st2 = op_mask_overlay(s_b, s_a, 0, budget)
                            h2 = _register_candidate(prim("mask_overlay", (0,), e_b, e_a), st2, depth=depth + 1)
                            if h2 is not None:
                                return h2
                            st_i = op_mask_intersect(s_a, s_b, budget)
                            hi = _register_candidate(prim("mask_intersect", (), e_a, e_b), st_i, depth=depth + 1)
                            if hi is not None:
                                return hi
                            st_d = op_mask_diff(s_a, s_b, budget)
                            hd = _register_candidate(prim("mask_diff", (), e_a, e_b), st_d, depth=depth + 1)
                            if hd is not None:
                                return hd
                            if i == 0 and j <= 2:
                                for dr, dc in UNIT_STEP_DELTAS[:2]:
                                    st_g = op_grow_step_masked(s_a, s_b, dr, dc, budget)
                                    hg = _register_candidate(
                                        prim("grow_step_masked", (dr, dc), e_a, e_b),
                                        st_g,
                                        depth=depth + 1,
                                    )
                                    if hg is not None:
                                        return hg
            else:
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
