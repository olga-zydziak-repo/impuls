"""OIE-Core Multi-Wave Quotient-Forward, Layer-Coalition, and Combinator Search Engine (S2)."""

from __future__ import annotations

import hashlib
import heapq
from dataclasses import dataclass
from typing import Mapping

from inventor.oie.archive import CapabilityArchive
from inventor.oie.combinators import minimize_skill_causally
from inventor.oie.contract import (
    BatchState,
    BudgetCounter,
    BudgetExceeded,
    GoalContract,
    GoalEvaluation,
)
from inventor.oie.ir import (
    HigherOrderCombinator,
    STATE_NODE,
    SkillNode,
    X_NODE,
    carrier_map_node,
    execute_skill,
    fixpoint_node,
    peel_map_node,
    prim,
)
from inventor.oie.mdl_guard import CausalMDLGuard
from inventor.oie.rewrite import RewriteEngine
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
class OieSearchOutcome:
    """Outcome of running OIE-Core search on one opaque GoalContract."""

    solved_contract: bool
    best_expr: SkillNode
    best_eval: GoalEvaluation
    ops_used: int
    budget_limit: int
    budget_utilization_pct: float
    used_invented_combinator: bool
    mdl_rejected_exact: int
    rewrite_steps: int
    clean_partials: tuple[tuple[SkillNode, GoalEvaluation], ...]


def _tie_hash_int(seed: int, fast_id: int) -> int:
    x = (fast_id ^ ((seed + 0x9E3779B97F4A7C15) * 0xBF58476D1CE4E5B9)) & 0xFFFFFFFFFFFFFFFF
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    return x ^ (x >> 31)


def _infer_shape_info(
    contract: GoalContract,
) -> tuple[bool, bool, bool, bool, tuple[int, ...], tuple[int, ...], int]:
    """Derive general shape regime flags purely from contract.shape_summary()."""
    shapes = contract.shape_summary()
    all_same = all(si == so for si, so in shapes)
    all_swap = all(si[0] == so[1] and si[1] == so[0] and si[0] != si[1] for si, so in shapes)
    any_shrink = any(so[0] < si[0] or so[1] < si[1] for si, so in shapes)
    all_1x1 = all(so == (1, 1) for _, so in shapes)
    r_facs: set[int] = set()
    c_facs: set[int] = set()
    for (ih, iw), (oh, ow) in shapes:
        if oh > ih and oh % ih == 0 and 2 <= (oh // ih) <= 5:
            r_facs.add(oh // ih)
        if ow > iw and ow % iw == 0 and 2 <= (ow // iw) <= 5:
            c_facs.add(ow // iw)
    if all_same:
        s_code = 0
    elif all_swap:
        s_code = 1
    elif all(so[0] < si[0] and so[1] < si[1] for si, so in shapes):
        s_code = 4
    elif all(so[0] > si[0] and so[1] > si[1] for si, so in shapes):
        s_code = 7
    else:
        s_code = 8
    return all_same, all_swap, any_shrink, all_1x1, tuple(sorted(r_facs)), tuple(sorted(c_facs)), s_code


def _uses_combinator_app(node: SkillNode) -> bool:
    if node.kind == "COMBINATOR_APP":
        return True
    return any(_uses_combinator_app(a) for a in node.args)


def _build_d4_transforms() -> list[SkillNode]:
    """Return the 7 non-identity dihedral frame transforms composed from elementary S_0 frame ops."""
    mr = prim("frame_mirror_row", (), X_NODE)
    mc = prim("frame_mirror_col", (), X_NODE)
    tr = prim("frame_transpose", (), X_NODE)
    return [
        mr,
        mc,
        tr,
        prim("frame_mirror_row", (), mc),
        prim("frame_transpose", (), mr),
        prim("frame_transpose", (), mc),
        prim("frame_mirror_row", (), prim("frame_transpose", (), mr)),
    ]


def _build_4dir_grow_step(mask_expr: SkillNode) -> SkillNode:
    """One 4-neighbor orthogonal growth step of STATE_NODE inside mask_expr(X) using |dr|+|dc|==1."""
    cur: SkillNode = STATE_NODE
    for dr, dc in UNIT_STEP_DELTAS:
        cur = prim("grow_step_masked", (dr, dc), cur, mask_expr)
    return cur


def _build_shift_k(dr: int, dc: int, k: int, pad_c: int, arg: SkillNode) -> SkillNode:
    """Compose k unit shifts (dr, dc) in {-1, 0, 1}."""
    cur = arg
    for _ in range(k):
        cur = prim("shift_step", (dr, dc, pad_c), cur)
    return cur


def _build_diag_step(dr: int, dc: int, pad_c: int, arg: SkillNode) -> SkillNode:
    """Compose two orthogonal unit shifts into a 1-step diagonal shift (dr, dc in {-1, 1})."""
    return prim("shift_step", (dr, 0, pad_c), prim("shift_step", (0, dc, pad_c), arg))


def _build_4diag_step(arg: SkillNode) -> SkillNode:
    """One 4-diagonal unit-step overlay composed strictly of orthogonal unit shifts {-1, 0, 1}."""
    d_nw = _build_diag_step(-1, -1, 0, arg)
    d_ne = _build_diag_step(-1, 1, 0, arg)
    d_sw = _build_diag_step(1, -1, 0, arg)
    d_se = _build_diag_step(1, 1, 0, arg)
    ov_n = prim("mask_overlay", (0,), d_nw, d_ne)
    ov_s = prim("mask_overlay", (0,), d_sw, d_se)
    return prim("mask_overlay", (0,), arg, prim("mask_overlay", (0,), ov_n, ov_s))


def _build_enclosed_holes_expr(c_ref: int) -> tuple[SkillNode, SkillNode, SkillNode]:
    """Build (bg_mask_expr, ext_bg_expr, holes_expr) purely from S_0 unit shifts + FIXPOINT."""
    z0_expr = prim("mask_diff", (), X_NODE, X_NODE)
    b_top = prim("shift_step", (1, 0, c_ref), z0_expr)
    b_bot = prim("shift_step", (-1, 0, c_ref), z0_expr)
    b_left = prim("shift_step", (0, 1, c_ref), z0_expr)
    b_right = prim("shift_step", (0, -1, c_ref), z0_expr)
    border_expr = prim(
        "mask_overlay",
        (0,),
        prim("mask_overlay", (0,), b_top, b_bot),
        prim("mask_overlay", (0,), b_left, b_right),
    )
    full_c_expr = prim("recolor_one", (0, c_ref), z0_expr)
    bg_mask_expr = prim("mask_diff", (), full_c_expr, X_NODE)
    ext_seed = prim("mask_intersect", (), border_expr, bg_mask_expr)
    ext_bg_expr = fixpoint_node(_build_4dir_grow_step(bg_mask_expr), ext_seed, max_steps=32)
    holes_expr = prim("mask_diff", (), bg_mask_expr, ext_bg_expr)
    return bg_mask_expr, ext_bg_expr, holes_expr


def _build_axis_half_masks_expr(axis: int, tiled_ref: SkillNode) -> tuple[SkillNode, SkillNode]:
    """Pure S_0 construction of exact first-half and second-half masks along `axis` for 2x tiled_ref."""
    z0 = prim("mask_diff", (), X_NODE, X_NODE)
    dr, dc = (1, 0) if axis == 0 else (0, 1)
    # Row/col 0 = 1
    s0 = prim("shift_step", (dr, dc, 1), z0)
    # Row/col 0 = 2, row/col 1 = 1
    s01 = prim("mask_overlay", (0,), s0, prim("shift_step", (dr, dc, 2), s0))
    # Compact along `axis` -> exact length-2 strip with slice 0 = color 2, slice 1 = color 1
    strip2 = prim("axis_compact", (axis, 0), s01)
    first_slice = prim("keep_color", (2,), strip2)
    second_slice = prim("keep_color", (1,), strip2)
    first_half = prim("axis_repeat_to_ref", (axis,), first_slice, tiled_ref)
    second_half = prim("axis_repeat_to_ref", (axis,), second_slice, tiled_ref)
    return first_half, second_half


def _build_axis_concat_expr(axis: int, top_expr: SkillNode, bot_expr: SkillNode) -> SkillNode:
    """Pure S_0 concatenation [top_expr; bot_expr] (axis=0) or [top_expr | bot_expr] (axis=1)."""
    t_top = prim("axis_tile", (axis, 2), top_expr)
    t_bot = prim("axis_tile", (axis, 2), bot_expr)
    h1_mask, h2_mask = _build_axis_half_masks_expr(axis, t_top)
    part1 = prim("mask_intersect", (), t_top, h1_mask)
    part2 = prim("mask_intersect", (), t_bot, h2_mask)
    return prim("mask_overlay", (0,), part1, part2)


def _build_slot_candidates(contract: GoalContract) -> list[SkillNode]:
    """Elementary unary functions F(X) for instantiating higher-order combinators."""
    in_pal, out_pal = contract.palette_summary()
    in_nz = [c for c in in_pal if c != 0]
    out_nz = [c for c in out_pal if c != 0]
    novel_out = [c for c in out_nz if c not in in_nz]
    cands: list[SkillNode] = [
        X_NODE,
        prim("frame_mirror_row", (), X_NODE),
        prim("frame_mirror_col", (), X_NODE),
        prim("frame_transpose", (), X_NODE),
        prim("first_nonzero_seed", (), X_NODE),
        prim("axis_compact", (0, 0), X_NODE),
        prim("axis_compact", (1, 0), X_NODE),
        prim("stat_recolor_nz", ("MOST_FREQ_NZ",), X_NODE),
    ]
    for dr, dc in UNIT_STEP_DELTAS:
        cands.append(prim("shift_step", (dr, dc, 0), X_NODE))
    for dr, dc in UNIT_STEP_DELTAS:
        cands.append(prim("dilate_step", (dr, dc), X_NODE))
    for src in in_nz[:4]:
        for dst in (novel_out + out_nz)[:3]:
            if src != dst:
                cands.append(prim("recolor_one", (src, dst), X_NODE))
    for i in range(len(in_nz[:3])):
        for j in range(i + 1, len(in_nz[:3])):
            cands.append(prim("swap_colors", (in_nz[i], in_nz[j]), X_NODE))
    for c in in_nz[:3]:
        cands.append(prim("keep_color", (c,), X_NODE))
    uniq = list({c.canonical_key: c for c in cands}.values())
    return uniq[:22]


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
    raise ValueError(f"Unsupported unary op: {op_name}")


def _build_unary_op_descriptors(
    contract: GoalContract,
    *,
    include_frame_and_axis: bool,
) -> list[tuple[str, tuple[int | str, ...]]]:
    in_pal, out_pal = contract.palette_summary()
    all_same, _, any_shrink, _, r_facs, c_facs, _ = _infer_shape_info(contract)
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

    pad_colors = [0]
    if 0 not in in_pal and in_nz:
        pad_colors.append(in_nz[0])
    for pad_c in pad_colors:
        for dr, dc in UNIT_STEP_DELTAS:
            ops.append(("shift_step", (dr, dc, pad_c)))
    for dr, dc in UNIT_STEP_DELTAS:
        ops.append(("dilate_step", (dr, dc)))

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


def run_oie_search(
    contract: GoalContract,
    *,
    budget_limit: int,
    seed: int,
    guard: CausalMDLGuard | None = None,
    enforce_mdl_guard: bool = True,
    rewrite_engine: RewriteEngine | None = None,
    combinators: Mapping[str, HigherOrderCombinator] | None = None,
    archive: CapabilityArchive | None = None,
    minimize_solutions: bool = True,
) -> OieSearchOutcome:
    """Run full OIE-Core multi-wave search on a single opaque GoalContract."""
    mdl_guard = guard if guard is not None else CausalMDLGuard()
    rewriter = rewrite_engine if rewrite_engine is not None else RewriteEngine()
    rw_start = rewriter.total_rewrites
    budget = BudgetCounter(budget_limit)
    x_batch = contract.initial_batch()
    in_pal, out_pal = contract.palette_summary()
    in_nz = [c for c in in_pal if c != 0]
    out_nz = [c for c in out_pal if c != 0]
    novel_out = [c for c in out_nz if c not in in_nz]
    vanished_in = [c for c in in_pal if c not in out_pal]
    all_same, all_swap, any_shrink, all_1x1, r_facs, c_facs, shape_code = _infer_shape_info(contract)
    shapes = contract.shape_summary()

    seen_sigs: dict[tuple[tuple[int, int, tuple[int, ...]], ...], tuple[int, SkillNode]] = {}
    seen_expr_ids: set[int] = set()
    mdl_rejected_exact = 0

    best_expr: SkillNode = X_NODE
    best_eval = contract.evaluate_goal(x_batch, budget)
    seen_sigs[x_batch.signature] = (X_NODE.node_count, X_NODE)
    seen_expr_ids.add(X_NODE._fast_id)

    clean_coalition: list[tuple[int, float, SkillNode, BatchState, GoalEvaluation]] = []
    clean_seen_sigs: set[tuple[tuple[int, int, tuple[int, ...]], ...]] = set()
    clean_deltas: list[tuple[int, int, SkillNode, BatchState]] = []
    clean_delta_sigs: set[tuple[tuple[int, int, tuple[int, ...]], ...]] = set()
    frontier: list[tuple[int, int, int, int, int, SkillNode, BatchState, GoalEvaluation]] = []
    top_pool: list[tuple[float, int, SkillNode, BatchState]] = [(best_eval.cell_accuracy, 0, X_NODE, x_batch)]
    top_pool_min_score = -1.0
    seq_id = 1
    MAX_FRONTIER = 2048
    MAX_TOP_POOL = 24

    def _finish_solution(expr: SkillNode, ev: GoalEvaluation) -> OieSearchOutcome:
        final_expr = expr
        used_comb = _uses_combinator_app(final_expr)
        if minimize_solutions and not used_comb and final_expr.node_count >= 4 and budget.remaining >= 40:
            min_cap = min(800, budget.remaining - 10)
            shrunk = minimize_skill_causally(
                final_expr,
                contract,
                budget_limit=min_cap,
                shared_budget=budget,
            )
            if shrunk.node_count <= final_expr.node_count:
                final_expr = shrunk
        partials = tuple((e, gev) for _, _, e, _, gev in clean_coalition[:12])
        return OieSearchOutcome(
            solved_contract=True,
            best_expr=final_expr,
            best_eval=ev,
            ops_used=budget.ops,
            budget_limit=budget.limit,
            budget_utilization_pct=budget.utilization_pct,
            used_invented_combinator=used_comb,
            mdl_rejected_exact=mdl_rejected_exact,
            rewrite_steps=rewriter.total_rewrites - rw_start,
            clean_partials=partials,
        )

    if best_eval.exact_all:
        if (not enforce_mdl_guard) or mdl_guard.check_task_solution(X_NODE, contract, best_eval).accepted:
            return _finish_solution(X_NODE, best_eval)
        mdl_rejected_exact += 1

    def _register_state(
        expr: SkillNode,
        state: BatchState,
        depth: int,
    ) -> OieSearchOutcome | None:
        nonlocal mdl_rejected_exact, best_expr, best_eval, seq_id, frontier, top_pool_min_score
        sig = state.signature
        nc = expr.node_count
        prev = seen_sigs.get(sig)
        if prev is not None:
            if nc < prev[0]:
                seen_sigs[sig] = (nc, expr)
            return None

        seen_sigs[sig] = (nc, expr)
        ev = contract.evaluate_goal(state, budget)

        if ev.exact_all:
            if (not enforce_mdl_guard) or mdl_guard.check_task_solution(expr, contract, ev).accepted:
                best_expr = expr
                best_eval = ev
                return _finish_solution(expr, ev)
            mdl_rejected_exact += 1

        if (ev.shape_match_all, ev.cell_accuracy, -nc) > (
            best_eval.shape_match_all,
            best_eval.cell_accuracy,
            -best_expr.node_count,
        ):
            best_expr = expr
            best_eval = ev

        if ev.shape_match_all and ev.changed_tp > 0 and ev.changed_precision >= 0.999:
            if sig not in clean_seen_sigs and len(clean_coalition) < 48:
                clean_seen_sigs.add(sig)
                clean_coalition.append((ev.changed_tp, ev.cell_accuracy, expr, state, ev))

        acc_bucket = int(round(ev.cell_accuracy * 20.0))
        th = _tie_hash_int(seed, expr._fast_id)
        item = (depth, -acc_bucket, 0 if ev.shape_match_all else 1, th, seq_id, expr, state, ev)
        seq_id += 1
        heapq.heappush(frontier, item)
        if len(frontier) > 2 * MAX_FRONTIER:
            frontier = heapq.nsmallest(MAX_FRONTIER, frontier)
            heapq.heapify(frontier)

        score = ev.cell_accuracy + (0.25 if ev.shape_match_all else 0.0) + 0.20 * ev.changed_precision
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

    def _eval_and_register(expr: SkillNode, depth: int) -> tuple[OieSearchOutcome | None, BatchState | None]:
        rewritten = rewriter.rewrite(expr)
        if rewritten._fast_id in seen_expr_ids:
            return None, None
        seen_expr_ids.add(rewritten._fast_id)
        st = execute_skill(rewritten, x_batch, budget, combinators)
        hit = _register_state(rewritten, st, depth=depth)
        return hit, st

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

    def _register_overlay_delta(
        delta_e: SkillNode,
        delta_s: BatchState,
        bg_c: int,
        depth: int,
    ) -> OieSearchOutcome | None:
        """Overlay a sparse delta layer onto X and record it in clean_deltas if precision == 1.0."""
        ov_s = op_mask_overlay(x_batch, delta_s, bg_c, budget)
        ov_e = prim("mask_overlay", (bg_c,), X_NODE, delta_e)
        hit = _register_state(ov_e, ov_s, depth=depth)
        if hit is not None:
            return hit
        if ov_s.signature in clean_seen_sigs and delta_s.signature not in clean_delta_sigs:
            # Retrieve tp from the most recently recorded matching clean_coalition entry
            tp_val = 1
            for tp, _, _, cs, _ in reversed(clean_coalition):
                if cs.signature == ov_s.signature:
                    tp_val = tp
                    break
            if len(clean_deltas) < 48:
                clean_delta_sigs.add(delta_s.signature)
                clean_deltas.append((tp_val, bg_c, delta_e, delta_s))
        return None

    def _run_clean_coalition_fusion(depth: int) -> OieSearchOutcome | None:
        # 0. Non-clobbering sparse delta stacking onto X (handles multi-layer recoloring cleanly!)
        if len(clean_deltas) >= 2:
            ord_d = sorted(clean_deltas, key=lambda t: (-t[0], t[2].node_count))[:16]
            acc_e: SkillNode = X_NODE
            acc_s: BatchState = x_batch
            for _, d_bg, de, ds in ord_d[:12]:
                nxt_s = op_mask_overlay(acc_s, ds, d_bg, budget)
                if nxt_s.signature == acc_s.signature:
                    continue
                nxt_e = rewriter.rewrite(prim("mask_overlay", (d_bg,), acc_e, de))
                hit = _register_state(nxt_e, nxt_s, depth=depth)
                if hit is not None:
                    return hit
                if nxt_s.signature in clean_seen_sigs:
                    acc_e = nxt_e
                    acc_s = nxt_s
            # Also pairwise delta combinations onto X
            for i in range(min(len(ord_d), 8)):
                _, bg_i, ei, si = ord_d[i]
                base_s = op_mask_overlay(x_batch, si, bg_i, budget)
                base_e = prim("mask_overlay", (bg_i,), X_NODE, ei)
                for j in range(i + 1, min(len(ord_d), 8)):
                    _, bg_j, ej, sj = ord_d[j]
                    m_s = op_mask_overlay(base_s, sj, bg_j, budget)
                    m_e = rewriter.rewrite(prim("mask_overlay", (bg_j,), base_e, ej))
                    hit = _register_state(m_e, m_s, depth=depth)
                    if hit is not None:
                        return hit

        if len(clean_coalition) < 2:
            return None
        ordered = sorted(clean_coalition, key=lambda t: (-t[0], -t[1], t[2].node_count))
        top_clean = ordered[:16]
        bg_c = vanished_in[0] if (0 not in in_pal and vanished_in) else 0
        # 1. Greedy progressive overlay stacking (supports both bg=0 and disappeared bg color)
        acc_expr = top_clean[0][2]
        acc_state = top_clean[0][3]
        for _, _, cand_e, cand_s, _ in top_clean[1:10]:
            merged_s = op_mask_overlay(acc_state, cand_s, bg_c, budget)
            if merged_s.signature == acc_state.signature:
                continue
            merged_e = rewriter.rewrite(prim("mask_overlay", (bg_c,), acc_expr, cand_e))
            hit = _register_state(merged_e, merged_s, depth=depth)
            if hit is not None:
                return hit
            if merged_s.signature in clean_seen_sigs:
                acc_expr = merged_e
                acc_state = merged_s

        # 2. Pairwise overlay across top clean layers
        for i in range(min(len(top_clean), 10)):
            _, _, ea, sa, _ = top_clean[i]
            for j in range(i + 1, min(len(top_clean), 10)):
                _, _, eb, sb, _ = top_clean[j]
                s1 = op_mask_overlay(sa, sb, bg_c, budget)
                h1 = _register_state(rewriter.rewrite(prim("mask_overlay", (bg_c,), ea, eb)), s1, depth=depth)
                if h1 is not None:
                    return h1
                s2 = op_mask_overlay(sb, sa, bg_c, budget)
                h2 = _register_state(rewriter.rewrite(prim("mask_overlay", (bg_c,), eb, ea)), s2, depth=depth)
                if h2 is not None:
                    return h2
        return None

    try:
        # ===================================================================
        # WAVE 0A: Learned Higher-Order Combinators + Top DeltaPhi Elites FIRST
        # ===================================================================
        if combinators:
            slot_cands = _build_slot_candidates(contract)
            slot_cands.sort(key=lambda c: _tie_hash_int(seed, c._fast_id))
            for comb_name in sorted(combinators):
                comb = combinators[comb_name]
                if comb.arity == 1:
                    for f0 in slot_cands:
                        app = comb.apply((f0,))
                        hit, _ = _eval_and_register(app, depth=1)
                        if hit is not None:
                            return hit
                elif comb.arity == 2:
                    for f0 in slot_cands[:10]:
                        for f1 in slot_cands[:10]:
                            app = comb.apply((f0, f1))
                            hit, _ = _eval_and_register(app, depth=1)
                            if hit is not None:
                                return hit

        archive_elites: list[SkillNode] = []
        if archive is not None and archive.niche_count > 0:
            archive_elites = archive.select_for_shape_regime(shape_code, limit=18)
            for elite_expr in archive_elites:
                hit, _ = _eval_and_register(elite_expr, depth=1)
                if hit is not None:
                    return hit

        # ===================================================================
        # WAVE 0B: General S_0 Algebraic Basis (D_4, vanished-color repair, cavities)
        # ===================================================================
        d4_list = _build_d4_transforms()
        d4_states: list[tuple[SkillNode, BatchState]] = []
        for d4_e in d4_list:
            hit, st = _eval_and_register(d4_e, depth=1)
            if hit is not None:
                return hit
            if st is not None:
                d4_states.append((d4_e, st))

        # Symmetry completion AND occluded-color symmetry repair (general bg_color!)
        if all_same:
            overlay_bgs = [0] + [c for c in vanished_in if c != 0][:2]
            for bg_c in overlay_bgs:
                for d4_e, d4_s in d4_states:
                    st_ov1 = op_mask_overlay(x_batch, d4_s, bg_c, budget)
                    hit = _register_state(rewriter.rewrite(prim("mask_overlay", (bg_c,), X_NODE, d4_e)), st_ov1, depth=2)
                    if hit is not None:
                        return hit
                    st_ov2 = op_mask_overlay(d4_s, x_batch, bg_c, budget)
                    hit = _register_state(rewriter.rewrite(prim("mask_overlay", (bg_c,), d4_e, X_NODE)), st_ov2, depth=2)
                    if hit is not None:
                        return hit
                # Also 2-step symmetry repair: overlay(d4_a, overlay(d4_b, X, bg_c), bg_c) for vanished occlusion color!
                if bg_c != 0 and len(d4_states) >= 2:
                    for i in range(min(len(d4_states), 4)):
                        ea, sa = d4_states[i]
                        rep1_s = op_mask_overlay(sa, x_batch, bg_c, budget)
                        rep1_e = prim("mask_overlay", (bg_c,), ea, X_NODE)
                        for j in range(i + 1, min(len(d4_states), 5)):
                            eb, sb = d4_states[j]
                            rep2_s = op_mask_overlay(sb, rep1_s, bg_c, budget)
                            hit = _register_state(prim("mask_overlay", (bg_c,), eb, rep1_e), rep2_s, depth=3)
                            if hit is not None:
                                return hit
                    # Periodic translation repair along rows/cols AND 2-axis composition for vanished occlusion color bg_c
                    for axis_dr, axis_dc in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                        for period in range(2, 7):
                            sh_e = _build_shift_k(axis_dr, axis_dc, period, bg_c, STATE_NODE)
                            rep_fp = fixpoint_node(prim("mask_overlay", (bg_c,), sh_e, STATE_NODE), X_NODE, max_steps=10)
                            hit, st_p = _eval_and_register(rep_fp, depth=2)
                            if hit is not None:
                                return hit
                            if st_p is not None and period <= 5:
                                # Also compose opposite direction to repair patches near either border
                                sh_opp = _build_shift_k(-axis_dr, -axis_dc, period, bg_c, STATE_NODE)
                                rep_both = fixpoint_node(prim("mask_overlay", (bg_c,), sh_opp, STATE_NODE), rep_fp, max_steps=10)
                                hit2, _ = _eval_and_register(rep_both, depth=3)
                                if hit2 is not None:
                                    return hit2
                    # 2-axis periodic occlusion repair (horizontal then vertical) + optional color-swap / D4
                    for period in range(2, 6):
                        sh_r = _build_shift_k(0, 1, period, bg_c, STATE_NODE)
                        sh_l = _build_shift_k(0, -1, period, bg_c, STATE_NODE)
                        sh_d = _build_shift_k(1, 0, period, bg_c, STATE_NODE)
                        sh_u = _build_shift_k(-1, 0, period, bg_c, STATE_NODE)
                        rep_h1 = fixpoint_node(prim("mask_overlay", (bg_c,), sh_r, STATE_NODE), X_NODE, max_steps=10)
                        rep_h = fixpoint_node(prim("mask_overlay", (bg_c,), sh_l, STATE_NODE), rep_h1, max_steps=10)
                        rep_v1 = fixpoint_node(prim("mask_overlay", (bg_c,), sh_d, STATE_NODE), rep_h, max_steps=10)
                        rep_vh = fixpoint_node(prim("mask_overlay", (bg_c,), sh_u, STATE_NODE), rep_v1, max_steps=10)
                        hit, st_vh = _eval_and_register(rep_vh, depth=3)
                        if hit is not None:
                            return hit
                        if st_vh is not None:
                            for i_c in range(min(len(out_nz), 3)):
                                for j_c in range(i_c + 1, min(len(out_nz), 3)):
                                    sw_e = prim("swap_colors", (out_nz[i_c], out_nz[j_c]), rep_vh)
                                    sw_s = op_swap_colors(st_vh, out_nz[i_c], out_nz[j_c], budget)
                                    hit_sw = _register_state(sw_e, sw_s, depth=3)
                                    if hit_sw is not None:
                                        return hit_sw
                            for d4_e in d4_list[:4]:
                                hit_d4, _ = _eval_and_register(d4_e.substitute_input(rep_vh), depth=3)
                                if hit_d4 is not None:
                                    return hit_d4
                    # Single-step orthogonal neighbor fill of vanished occlusion color
                    for dr, dc in UNIT_STEP_DELTAS:
                        sh_1 = prim("shift_step", (dr, dc, bg_c), X_NODE)
                        hit, _ = _eval_and_register(prim("mask_overlay", (bg_c,), sh_1, X_NODE), depth=2)
                        if hit is not None:
                            return hit

        # Pure S_0 interior cavities, exterior background, and 1-cell enclosed holes
        z0_expr = prim("mask_diff", (), X_NODE, X_NODE)
        bg_fill_colors = list(dict.fromkeys(novel_out[:4] + out_nz[:4]))[:5]
        if all_same and (0 in in_pal) and bg_fill_colors:
            c_ref = bg_fill_colors[0]
            bg_mask_expr, ext_bg_expr, holes_expr = _build_enclosed_holes_expr(c_ref)

            ext_bg_state = execute_skill(ext_bg_expr, x_batch, budget, combinators)
            bg_mask_state = execute_skill(bg_mask_expr, x_batch, budget, combinators)
            holes_state = op_mask_diff(bg_mask_state, ext_bg_state, budget)

            # 1-cell enclosed holes (background cells whose 4 orthogonal neighbors are all non-zero)
            sh_u = op_shift_step(x_batch, -1, 0, 0, budget)
            sh_d = op_shift_step(x_batch, 1, 0, 0, budget)
            sh_l = op_shift_step(x_batch, 0, -1, 0, budget)
            sh_r = op_shift_step(x_batch, 0, 1, 0, budget)
            n4_s = op_mask_intersect(op_mask_intersect(sh_u, sh_d, budget), op_mask_intersect(sh_l, sh_r, budget), budget)
            hole1_s = op_mask_intersect(bg_mask_state, n4_s, budget)
            n4_e = prim(
                "mask_intersect",
                (),
                prim("mask_intersect", (), prim("shift_step", (-1, 0, 0), X_NODE), prim("shift_step", (1, 0, 0), X_NODE)),
                prim("mask_intersect", (), prim("shift_step", (0, -1, 0), X_NODE), prim("shift_step", (0, 1, 0), X_NODE)),
            )
            hole1_e = prim("mask_intersect", (), bg_mask_expr, n4_e)

            # Register holes, exterior, and 1-cell holes for EVERY candidate fill color
            holes_layers: list[tuple[int, SkillNode, BatchState]] = []
            ext_layers: list[tuple[int, SkillNode, BatchState]] = []
            for dst_c in bg_fill_colors:
                if dst_c == c_ref:
                    he, hs = holes_expr, holes_state
                    ee, es = ext_bg_expr, ext_bg_state
                    h1e, h1s = hole1_e, hole1_s
                else:
                    he = prim("recolor_one", (c_ref, dst_c), holes_expr)
                    hs = op_recolor_one(holes_state, c_ref, dst_c, budget)
                    ee = prim("recolor_one", (c_ref, dst_c), ext_bg_expr)
                    es = op_recolor_one(ext_bg_state, c_ref, dst_c, budget)
                    h1e = prim("recolor_one", (c_ref, dst_c), hole1_e)
                    h1s = op_recolor_one(hole1_s, c_ref, dst_c, budget)
                holes_layers.append((dst_c, he, hs))
                ext_layers.append((dst_c, ee, es))
                for layer_e, layer_s in ((he, hs), (ee, es), (h1e, h1s)):
                    hit = _register_overlay_delta(layer_e, layer_s, 0, depth=2)
                    if hit is not None:
                        return hit
            # Pairwise holes + exterior fill (for tasks where 0 disappears into 2 distinct region colors)
            if 0 in vanished_in:
                for ch, he, hs in holes_layers[:3]:
                    ov_h = op_mask_overlay(x_batch, hs, 0, budget)
                    ov_h_e = prim("mask_overlay", (0,), X_NODE, he)
                    for ce, ee, es in ext_layers[:3]:
                        if ce == ch:
                            continue
                        both_s = op_mask_overlay(ov_h, es, 0, budget)
                        hit = _register_state(prim("mask_overlay", (0,), ov_h_e, ee), both_s, depth=3)
                        if hit is not None:
                            return hit

        # ===================================================================
        # WAVE 1: Shape-Regime & General Closure Algebra
        # ===================================================================
        comp_extract = fixpoint_node(
            _build_4dir_grow_step(X_NODE),
            prim("first_nonzero_seed", (), X_NODE),
            max_steps=32,
        )

        if not all_same:
            # 1a. 1x1 reduction via stat_recolor_nz + first_nonzero_seed + 2-axis compact
            if all_1x1:
                for mode in ("MOST_FREQ_NZ", "LEAST_FREQ_NZ"):
                    stat_e = prim("stat_recolor_nz", (mode,), X_NODE)
                    red_e = prim(
                        "axis_compact",
                        (0, 0),
                        prim("axis_compact", (1, 0), prim("first_nonzero_seed", (), stat_e)),
                    )
                    hit, _ = _eval_and_register(red_e, depth=2)
                    if hit is not None:
                        return hit
                for c in in_nz[:6]:
                    # Remove one color then take stat
                    sub_e = prim("recolor_one", (c, 0), X_NODE)
                    for mode in ("MOST_FREQ_NZ", "LEAST_FREQ_NZ"):
                        red_e = prim(
                            "axis_compact",
                            (0, 0),
                            prim("axis_compact", (1, 0), prim("first_nonzero_seed", (), prim("stat_recolor_nz", (mode,), sub_e))),
                        )
                        hit, _ = _eval_and_register(red_e, depth=3)
                        if hit is not None:
                            return hit

            # 1b. Separator-line half-grid split & merge (vertical or horizontal separator)
            if any_shrink:
                for axis in (0, 1):
                    # Check if output length on `axis` is roughly half of input length
                    if axis == 0:
                        half_match = all(oh * 2 <= ih <= oh * 2 + 2 for (ih, _), (oh, _) in shapes)
                    else:
                        half_match = all(ow * 2 <= iw <= ow * 2 + 2 for (_, iw), (_, ow) in shapes)
                    if not half_match:
                        continue
                    dr, dc = (1, 0) if axis == 0 else (0, 1)
                    for sep_c in (vanished_in[:3] + in_nz[:3])[:4]:
                        sep_e = prim("keep_color", (sep_c,), X_NODE)
                        full1_e = prim("recolor_one", (0, 1), z0_expr)
                        not_sep_e = prim("mask_diff", (), full1_e, sep_e)
                        seed_a = prim("shift_step", (dr, dc, 1), z0_expr)
                        seed_b = prim("shift_step", (-dr, -dc, 1), z0_expr)
                        mask_a_e = fixpoint_node(prim("grow_step_masked", (dr, dc), STATE_NODE, not_sep_e), seed_a, max_steps=32)
                        mask_b_e = fixpoint_node(prim("grow_step_masked", (-dr, -dc), STATE_NODE, not_sep_e), seed_b, max_steps=32)
                        half_a_e = prim("axis_slice_mask", (axis, 1), X_NODE, mask_a_e)
                        half_b_e = prim("axis_slice_mask", (axis, 1), X_NODE, mask_b_e)
                        half_a_s = execute_skill(half_a_e, x_batch, budget, combinators)
                        half_b_s = execute_skill(half_b_e, x_batch, budget, combinators)
                        # Verify both halves have matching dimensions
                        if any(
                            ga.height != gb.height or ga.width != gb.width
                            for ga, gb in zip(half_a_s.grids, half_b_s.grids)
                        ):
                            continue
                        ov_ab_s = op_mask_overlay(half_a_s, half_b_s, 0, budget)
                        ov_ab_e = prim("mask_overlay", (0,), half_a_e, half_b_e)
                        ov_ba_s = op_mask_overlay(half_b_s, half_a_s, 0, budget)
                        ov_ba_e = prim("mask_overlay", (0,), half_b_e, half_a_e)
                        in_ab_s = op_mask_intersect(half_a_s, half_b_s, budget)
                        in_ab_e = prim("mask_intersect", (), half_a_e, half_b_e)
                        df_ab_s = op_mask_diff(half_a_s, half_b_s, budget)
                        df_ab_e = prim("mask_diff", (), half_a_e, half_b_e)
                        df_ba_s = op_mask_diff(half_b_s, half_a_s, budget)
                        df_ba_e = prim("mask_diff", (), half_b_e, half_a_e)
                        xor_s = op_mask_overlay(df_ab_s, df_ba_s, 0, budget)
                        xor_e = prim("mask_overlay", (0,), df_ab_e, df_ba_e)
                        # NOR = non-zero where BOTH halves are 0
                        z_half_e = prim("mask_diff", (), half_a_e, half_a_e)
                        z_half_s = op_mask_diff(half_a_s, half_a_s, budget)
                        c_nor = out_nz[0] if out_nz else 1
                        nor_s = op_mask_diff(op_recolor_one(z_half_s, 0, c_nor, budget), ov_ab_s, budget)
                        nor_e = prim("mask_diff", (), prim("recolor_one", (0, c_nor), z_half_e), ov_ab_e)

                        merge_cands = [
                            (half_a_e, half_a_s),
                            (half_b_e, half_b_s),
                            (ov_ab_e, ov_ab_s),
                            (ov_ba_e, ov_ba_s),
                            (in_ab_e, in_ab_s),
                            (df_ab_e, df_ab_s),
                            (df_ba_e, df_ba_s),
                            (xor_e, xor_s),
                            (nor_e, nor_s),
                        ]
                        for me, ms in merge_cands:
                            hit = _register_state(me, ms, depth=2)
                            if hit is not None:
                                return hit
                            # Also try uniform recoloring of non-zero result to each observed output color
                            for dst_c in out_nz[:3]:
                                stat_s = op_stat_recolor_nz(ms, "MOST_FREQ_NZ", budget)
                                stat_e = prim("stat_recolor_nz", ("MOST_FREQ_NZ",), me)
                                # Find active non-zero colors via in_nz to recolor uniformly
                                cur_s = stat_s
                                cur_e = stat_e
                                for src_c in in_nz[:3]:
                                    if src_c != dst_c:
                                        cur_s = op_recolor_one(cur_s, src_c, dst_c, budget)
                                        cur_e = prim("recolor_one", (src_c, dst_c), cur_e)
                                hit2 = _register_state(cur_e, cur_s, depth=3)
                                if hit2 is not None:
                                    return hit2

                # 1c. Block-matrix compression via PEEL_MAP (both multi-color and per-color CARRIER_MAP) + 2-axis compact
                peeled_seeds_e = peel_map_node(
                    comp_extract,
                    prim("first_nonzero_seed", (), X_NODE),
                    X_NODE,
                    max_carriers=16,
                )
                comp_blk_e = prim("axis_compact", (0, 0), prim("axis_compact", (1, 0), peeled_seeds_e))
                hit, _ = _eval_and_register(comp_blk_e, depth=2)
                if hit is not None:
                    return hit
                # Same-color connected-component block compression (works even when different-colored blocks touch!)
                cm_peeled_e = carrier_map_node(peeled_seeds_e, X_NODE)
                hit, _ = _eval_and_register(
                    prim("axis_compact", (0, 0), prim("axis_compact", (1, 0), cm_peeled_e)),
                    depth=2,
                )
                if hit is not None:
                    return hit
                for sep_c in vanished_in[:2]:
                    cleared = prim("recolor_one", (sep_c, 0), X_NODE)
                    peeled_c = peel_map_node(
                        comp_extract,
                        prim("first_nonzero_seed", (), X_NODE),
                        cleared,
                        max_carriers=16,
                    )
                    for base_p in (peeled_c, carrier_map_node(peeled_seeds_e, cleared)):
                        hit, _ = _eval_and_register(
                            prim("axis_compact", (0, 0), prim("axis_compact", (1, 0), base_p)),
                            depth=3,
                        )
                        if hit is not None:
                            return hit
                # Enclosed-cavity subgrid crop (extract interior of a closed border frame!)
                if 0 in in_pal:
                    _, _, shrink_holes_e = _build_enclosed_holes_expr(1)
                    sh_r = prim("axis_slice_mask", (0, 1), X_NODE, shrink_holes_e)
                    sh_m = prim("axis_slice_mask", (0, 1), shrink_holes_e, shrink_holes_e)
                    hit, _ = _eval_and_register(prim("axis_slice_mask", (1, 1), sh_r, sh_m), depth=3)
                    if hit is not None:
                        return hit
                    # Also crop to interior of each single-color closed frame
                    for frame_c in in_nz[:4]:
                        kc_f = prim("keep_color", (frame_c,), X_NODE)
                        _, _, fc_holes_e = _build_enclosed_holes_expr(1)
                        fc_holes_on_c = fc_holes_e.substitute_input(kc_f)
                        fr_r = prim("axis_slice_mask", (0, 1), X_NODE, fc_holes_on_c)
                        fr_m = prim("axis_slice_mask", (0, 1), fc_holes_on_c, fc_holes_on_c)
                        hit, _ = _eval_and_register(prim("axis_slice_mask", (1, 1), fr_r, fr_m), depth=3)
                        if hit is not None:
                            return hit
                        # Also crop to bounding box of color frame_c and strip its 1-cell border
                        bb_c = prim(
                            "axis_slice_mask",
                            (1, 1),
                            prim("axis_slice_mask", (0, 1), X_NODE, kc_f),
                            prim("axis_slice_mask", (0, 1), kc_f, kc_f),
                        )
                        hit, _ = _eval_and_register(bb_c, depth=2)
                        if hit is not None:
                            return hit
                        # Strip frame_c border via recolor(frame_c, 0) + 2-axis compact
                        hit, _ = _eval_and_register(
                            prim("axis_compact", (0, 0), prim("axis_compact", (1, 0), prim("recolor_one", (frame_c, 0), bb_c))),
                            depth=3,
                        )
                        if hit is not None:
                            return hit

            # 1d. 1-axis & 2-axis compacting / mask slicing
            bg_cands = [0] + in_nz[:3]
            for bg in bg_cands:
                c0_e = prim("axis_compact", (0, bg), X_NODE)
                c1_e = prim("axis_compact", (1, bg), X_NODE)
                c01_e = prim("axis_compact", (1, bg), c0_e)
                for expr in (c0_e, c1_e, c01_e):
                    hit, st = _eval_and_register(expr, depth=1)
                    if hit is not None:
                        return hit
                    if st is not None:
                        for d4_e in d4_list[:3]:
                            hit2, _ = _eval_and_register(d4_e.substitute_input(expr), depth=2)
                            if hit2 is not None:
                                return hit2

            for col in in_nz[:5]:
                kc = prim("keep_color", (col,), X_NODE)
                for keep_flag in (1, 0):
                    s0 = prim("axis_slice_mask", (0, keep_flag), X_NODE, kc)
                    s1 = prim("axis_slice_mask", (1, keep_flag), X_NODE, kc)
                    s01 = prim("axis_slice_mask", (1, keep_flag), s0, prim("axis_slice_mask", (0, keep_flag), kc, kc))
                    for expr in (s0, s1, s01):
                        hit, _ = _eval_and_register(expr, depth=2)
                        if hit is not None:
                            return hit

            # 1e. 2x mirror/symmetry axis concatenation when factor == 2
            if 2 in r_facs:
                for d4_e in [X_NODE] + d4_list[:4]:
                    for a_e, b_e in ((X_NODE, d4_e), (d4_e, X_NODE)):
                        stk_e = _build_axis_concat_expr(0, a_e, b_e)
                        hit, _ = _eval_and_register(stk_e, depth=2)
                        if hit is not None:
                            return hit
            if 2 in c_facs:
                for d4_e in [X_NODE] + d4_list[:4]:
                    for a_e, b_e in ((X_NODE, d4_e), (d4_e, X_NODE)):
                        stk_e = _build_axis_concat_expr(1, a_e, b_e)
                        hit, _ = _eval_and_register(stk_e, depth=2)
                        if hit is not None:
                            return hit
            # 2x2 quad concatenation (r_fac == 2 and c_fac == 2)
            if 2 in r_facs and 2 in c_facs:
                mc_e = prim("frame_mirror_col", (), X_NODE)
                mr_e = prim("frame_mirror_row", (), X_NODE)
                row_top = _build_axis_concat_expr(1, X_NODE, mc_e)
                quad_e = _build_axis_concat_expr(0, row_top, mr_e.substitute_input(row_top))
                hit, _ = _eval_and_register(quad_e, depth=3)
                if hit is not None:
                    return hit

            # 1f. 1-axis & 2-axis scaling / tiling + fractal self-tiling
            for rf in r_facs:
                for op_r in ("axis_repeat", "axis_tile"):
                    er = prim(op_r, (0, rf), X_NODE)
                    hit, _ = _eval_and_register(er, depth=1)
                    if hit is not None:
                        return hit
                    for cf in c_facs:
                        for op_c in ("axis_repeat", "axis_tile"):
                            erc = prim(op_c, (1, cf), er)
                            hit2, _ = _eval_and_register(erc, depth=2)
                            if hit2 is not None:
                                return hit2
                            for d4_e in d4_list[:4]:
                                hit3, _ = _eval_and_register(prim(op_c, (1, cf), prim(op_r, (0, rf), d4_e)), depth=3)
                                if hit3 is not None:
                                    return hit3
            for cf in c_facs:
                for op_c in ("axis_repeat", "axis_tile"):
                    hit, _ = _eval_and_register(prim(op_c, (1, cf), X_NODE), depth=1)
                    if hit is not None:
                        return hit
            for f in set(r_facs) & set(c_facs):
                rep2d = prim("axis_repeat", (1, f), prim("axis_repeat", (0, f), X_NODE))
                tile2d = prim("axis_tile", (1, f), prim("axis_tile", (0, f), X_NODE))
                for fe in (
                    prim("mask_intersect", (), rep2d, tile2d),
                    prim("mask_intersect", (), tile2d, rep2d),
                ):
                    hit, _ = _eval_and_register(fe, depth=3)
                    if hit is not None:
                        return hit
                if out_nz:
                    rep_nz_bg = prim("mask_diff", (), prim("recolor_one", (0, out_nz[0]), prim("mask_diff", (), rep2d, rep2d)), rep2d)
                    hit, _ = _eval_and_register(prim("mask_intersect", (), tile2d, rep_nz_bg), depth=3)
                    if hit is not None:
                        return hit
        else:
            # Same-shape closures: 4 orthogonal directional dilations + bidirectional axes + bridges
            for dr, dc in UNIT_STEP_DELTAS:
                fp_e = fixpoint_node(prim("dilate_step", (dr, dc), X_NODE), X_NODE, max_steps=32)
                hit, _ = _eval_and_register(fp_e, depth=1)
                if hit is not None:
                    return hit
            horiz_step = prim("dilate_step", (0, 1), prim("dilate_step", (0, -1), X_NODE))
            vert_step = prim("dilate_step", (1, 0), prim("dilate_step", (-1, 0), X_NODE))
            for step_e in (horiz_step, vert_step, prim("dilate_step", (1, 0), prim("dilate_step", (-1, 0), horiz_step))):
                hit, _ = _eval_and_register(fixpoint_node(step_e, X_NODE, max_steps=32), depth=2)
                if hit is not None:
                    return hit
            # Straight-line bridges between matching-color markers along rows & cols (per color carrier)
            bridge_h_body = prim(
                "mask_intersect",
                (),
                fixpoint_node(prim("dilate_step", (0, 1), X_NODE), X_NODE, max_steps=32),
                fixpoint_node(prim("dilate_step", (0, -1), X_NODE), X_NODE, max_steps=32),
            )
            bridge_v_body = prim(
                "mask_intersect",
                (),
                fixpoint_node(prim("dilate_step", (1, 0), X_NODE), X_NODE, max_steps=32),
                fixpoint_node(prim("dilate_step", (-1, 0), X_NODE), X_NODE, max_steps=32),
            )
            bridge_hv_body = prim("mask_overlay", (0,), bridge_h_body, bridge_v_body)
            for b_body in (bridge_h_body, bridge_v_body, bridge_hv_body):
                cm_b = carrier_map_node(b_body, X_NODE)
                hit, st_b = _eval_and_register(cm_b, depth=2)
                if hit is not None:
                    return hit
                if st_b is not None:
                    ov_b = op_mask_overlay(x_batch, st_b, 0, budget)
                    hit2 = _register_state(prim("mask_overlay", (0,), X_NODE, cm_b), ov_b, depth=2)
                    if hit2 is not None:
                        return hit2
                    # Also try recoloring bridge interior (diff with X) to novel colors
                    if novel_out:
                        br_only_s = op_mask_diff(st_b, x_batch, budget)
                        br_only_e = prim("mask_diff", (), cm_b, X_NODE)
                        for dst_c in novel_out[:2]:
                            cur_s = br_only_s
                            cur_e = br_only_e
                            for src_c in in_nz[:3]:
                                if src_c != dst_c:
                                    cur_s = op_recolor_one(cur_s, src_c, dst_c, budget)
                                    cur_e = prim("recolor_one", (src_c, dst_c), cur_e)
                            ov_r = op_mask_overlay(x_batch, cur_s, 0, budget)
                            hit3 = _register_state(prim("mask_overlay", (0,), X_NODE, cur_e), ov_r, depth=3)
                            if hit3 is not None:
                                return hit3
            # Per-carrier directional rays and 2D bounding-box completion
            for dr, dc in UNIT_STEP_DELTAS:
                cm_e = carrier_map_node(fixpoint_node(prim("dilate_step", (dr, dc), X_NODE), X_NODE, max_steps=32), X_NODE)
                hit, _ = _eval_and_register(cm_e, depth=2)
                if hit is not None:
                    return hit
            bbox_body = prim(
                "mask_intersect",
                (),
                fixpoint_node(horiz_step, X_NODE, max_steps=32),
                fixpoint_node(vert_step, X_NODE, max_steps=32),
            )
            hit, _ = _eval_and_register(peel_map_node(comp_extract, bbox_body, X_NODE, max_carriers=12), depth=2)
            if hit is not None:
                return hit

            # 4-neighbor morphological degree partition (deg4==4 interior, deg4==3 edge, deg4==2 corner, boundary)
            sh_u = op_shift_step(x_batch, -1, 0, 0, budget)
            sh_d = op_shift_step(x_batch, 1, 0, 0, budget)
            sh_l = op_shift_step(x_batch, 0, -1, 0, budget)
            sh_r = op_shift_step(x_batch, 0, 1, 0, budget)
            sh_u_e = prim("shift_step", (-1, 0, 0), X_NODE)
            sh_d_e = prim("shift_step", (1, 0, 0), X_NODE)
            sh_l_e = prim("shift_step", (0, -1, 0), X_NODE)
            sh_r_e = prim("shift_step", (0, 1, 0), X_NODE)
            ud_s = op_mask_intersect(sh_u, sh_d, budget)
            lr_s = op_mask_intersect(sh_l, sh_r, budget)
            ud_e = prim("mask_intersect", (), sh_u_e, sh_d_e)
            lr_e = prim("mask_intersect", (), sh_l_e, sh_r_e)
            ud_or_s = op_mask_overlay(sh_u, sh_d, 0, budget)
            lr_or_s = op_mask_overlay(sh_l, sh_r, 0, budget)
            ud_or_e = prim("mask_overlay", (0,), sh_u_e, sh_d_e)
            lr_or_e = prim("mask_overlay", (0,), sh_l_e, sh_r_e)

            int4_s = op_mask_intersect(x_batch, op_mask_intersect(ud_s, lr_s, budget), budget)
            int4_e = prim("mask_intersect", (), X_NODE, prim("mask_intersect", (), ud_e, lr_e))
            ge3_mask_s = op_mask_overlay(
                op_mask_intersect(ud_s, lr_or_s, budget),
                op_mask_intersect(lr_s, ud_or_s, budget),
                0,
                budget,
            )
            ge3_mask_e = prim(
                "mask_overlay",
                (0,),
                prim("mask_intersect", (), ud_e, lr_or_e),
                prim("mask_intersect", (), lr_e, ud_or_e),
            )
            ge3_s = op_mask_intersect(x_batch, ge3_mask_s, budget)
            ge3_e = prim("mask_intersect", (), X_NODE, ge3_mask_e)
            edge3_s = op_mask_diff(ge3_s, int4_s, budget)
            edge3_e = prim("mask_diff", (), ge3_e, int4_e)
            adj2_s = op_mask_intersect(x_batch, op_mask_intersect(ud_or_s, lr_or_s, budget), budget)
            adj2_e = prim("mask_intersect", (), X_NODE, prim("mask_intersect", (), ud_or_e, lr_or_e))
            corner2_s = op_mask_diff(adj2_s, ge3_s, budget)
            corner2_e = prim("mask_diff", (), adj2_e, ge3_e)
            bnd4_s = op_mask_diff(x_batch, int4_s, budget)
            bnd4_e = prim("mask_diff", (), X_NODE, int4_e)

            morph_dst_colors = list(dict.fromkeys(novel_out[:4] + out_nz[:4]))[:5]
            for part_e, part_s in ((int4_e, int4_s), (bnd4_e, bnd4_s), (edge3_e, edge3_s), (corner2_e, corner2_s)):
                hit = _register_state(part_e, part_s, depth=2)
                if hit is not None:
                    return hit
                for dst_c in morph_dst_colors:
                    cur_s = part_s
                    cur_e = part_e
                    for src_c in in_nz[:2]:
                        if src_c != dst_c:
                            cur_s = op_recolor_one(cur_s, src_c, dst_c, budget)
                            cur_e = prim("recolor_one", (src_c, dst_c), cur_e)
                    hit2 = _register_overlay_delta(cur_e, cur_s, 0, depth=3)
                    if hit2 is not None:
                        return hit2

            # Diagonal unit-step ray closures & 4-diagonal parity closure (pure S_0 unit shifts)
            diag_deltas = ((-1, -1), (-1, 1), (1, -1), (1, 1))
            for dr, dc in diag_deltas:
                diag_body = prim("mask_overlay", (0,), STATE_NODE, _build_diag_step(dr, dc, 0, STATE_NODE))
                hit, _ = _eval_and_register(fixpoint_node(diag_body, X_NODE, max_steps=32), depth=2)
                if hit is not None:
                    return hit
            # Bidirectional diagonal lines (NW+SE and NE+SW) + full 4-diagonal parity closure
            diag_nwse = prim(
                "mask_overlay",
                (0,),
                STATE_NODE,
                prim("mask_overlay", (0,), _build_diag_step(-1, -1, 0, STATE_NODE), _build_diag_step(1, 1, 0, STATE_NODE)),
            )
            diag_nesw = prim(
                "mask_overlay",
                (0,),
                STATE_NODE,
                prim("mask_overlay", (0,), _build_diag_step(-1, 1, 0, STATE_NODE), _build_diag_step(1, -1, 0, STATE_NODE)),
            )
            diag4_fp = fixpoint_node(_build_4diag_step(STATE_NODE), X_NODE, max_steps=32)
            for d_fp in (
                fixpoint_node(diag_nwse, X_NODE, max_steps=32),
                fixpoint_node(diag_nesw, X_NODE, max_steps=32),
                diag4_fp,
                carrier_map_node(diag4_fp, X_NODE),
            ):
                hit, _ = _eval_and_register(d_fp, depth=2)
                if hit is not None:
                    return hit

            # Origin-seeded parity masks (checkerboard (r+c)%2, row r%2, col c%2) + parity-conditional transform
            full1_e = prim("recolor_one", (0, 1), z0_expr)
            origin_seed_e = prim("first_nonzero_seed", (), full1_e)
            parity0_e = fixpoint_node(_build_4diag_step(STATE_NODE), origin_seed_e, max_steps=32)
            parity1_e = prim("mask_diff", (), full1_e, parity0_e)
            row0_e = prim("shift_step", (1, 0, 1), z0_expr)
            even_rows_e = fixpoint_node(
                prim("mask_overlay", (0,), STATE_NODE, _build_shift_k(1, 0, 2, 0, STATE_NODE)),
                row0_e,
                max_steps=16,
            )
            odd_rows_e = prim("mask_diff", (), full1_e, even_rows_e)
            col0_e = prim("shift_step", (0, 1, 1), z0_expr)
            even_cols_e = fixpoint_node(
                prim("mask_overlay", (0,), STATE_NODE, _build_shift_k(0, 1, 2, 0, STATE_NODE)),
                col0_e,
                max_steps=16,
            )
            odd_cols_e = prim("mask_diff", (), full1_e, even_cols_e)

            parity_transforms: list[tuple[SkillNode, BatchState]] = list(d4_states[:3])
            for i_c in range(min(len(in_nz), 2)):
                for j_c in range(i_c + 1, min(len(in_nz), 3)):
                    sw_e = prim("swap_colors", (in_nz[i_c], in_nz[j_c]), X_NODE)
                    sw_s = op_swap_colors(x_batch, in_nz[i_c], in_nz[j_c], budget)
                    parity_transforms.append((sw_e, sw_s))

            for pa_e, pb_e in ((parity0_e, parity1_e), (even_rows_e, odd_rows_e), (even_cols_e, odd_cols_e)):
                pa_s = execute_skill(pa_e, x_batch, budget, combinators)
                pb_s = execute_skill(pb_e, x_batch, budget, combinators)
                xa_s = op_mask_intersect(x_batch, pa_s, budget)
                xb_s = op_mask_intersect(x_batch, pb_s, budget)
                xa_e = prim("mask_intersect", (), X_NODE, pa_e)
                xb_e = prim("mask_intersect", (), X_NODE, pb_e)
                for te, ts in parity_transforms:
                    tb_s = op_mask_intersect(ts, pb_s, budget)
                    tb_e = prim("mask_intersect", (), te, pb_e)
                    hit = _register_state(
                        prim("mask_overlay", (0,), xa_e, tb_e),
                        op_mask_overlay(xa_s, tb_s, 0, budget),
                        depth=3,
                    )
                    if hit is not None:
                        return hit
                    ta_s = op_mask_intersect(ts, pa_s, budget)
                    ta_e = prim("mask_intersect", (), te, pa_e)
                    hit = _register_state(
                        prim("mask_overlay", (0,), xb_e, ta_e),
                        op_mask_overlay(xb_s, ta_s, 0, budget),
                        depth=3,
                    )
                    if hit is not None:
                        return hit
            # Border/interior row and column slice projections (pure S_0 unit-shift coordinate bands)
            if len(in_nz) <= 2 and len(out_nz) >= 2 and in_nz:
                row_last_e = prim("shift_step", (-1, 0, 1), z0_expr)
                row_mid_e = prim("mask_diff", (), prim("mask_diff", (), full1_e, row0_e), row_last_e)
                col_last_e = prim("shift_step", (0, -1, 1), z0_expr)
                col_mid_e = prim("mask_diff", (), prim("mask_diff", (), full1_e, col0_e), col_last_e)
                src_p = in_nz[0]
                for band_masks, dil_e in (
                    ((col0_e, col_last_e, col_mid_e), horiz_step),
                    ((row0_e, row_last_e, row_mid_e), vert_step),
                ):
                    for bm_e in band_masks:
                        bm_s = execute_skill(bm_e, x_batch, budget, combinators)
                        masked_s = op_mask_intersect(x_batch, bm_s, budget)
                        masked_e = prim("mask_intersect", (), X_NODE, bm_e)
                        proj_base_e = fixpoint_node(dil_e, masked_e, max_steps=32)
                        proj_base_s = execute_skill(proj_base_e, x_batch, budget, combinators)
                        for dst_c in out_nz[:4]:
                            if dst_c == src_p:
                                pe, ps = proj_base_e, proj_base_s
                            else:
                                pe = prim("recolor_one", (src_p, dst_c), proj_base_e)
                                ps = op_recolor_one(proj_base_s, src_p, dst_c, budget)
                            hit = _register_overlay_delta(pe, ps, 0, depth=3)
                            if hit is not None:
                                return hit

            # Connected-component cardinality layers via PEEL_MAP (pure S_0: first_nonzero_seed + mask_diff + grow)
            if len(in_nz) <= 2 and len(out_nz) >= 2:
                s1 = prim("first_nonzero_seed", (), X_NODE)
                r1 = prim("mask_diff", (), X_NODE, s1)
                ge2 = fixpoint_node(_build_4dir_grow_step(X_NODE), r1, max_steps=32)
                s2 = prim("first_nonzero_seed", (), r1)
                r2 = prim("mask_diff", (), r1, s2)
                ge3 = fixpoint_node(_build_4dir_grow_step(X_NODE), r2, max_steps=32)
                s3 = prim("first_nonzero_seed", (), r2)
                r3 = prim("mask_diff", (), r2, s3)
                ge4 = fixpoint_node(_build_4dir_grow_step(X_NODE), r3, max_steps=32)
                eq1 = prim("mask_diff", (), X_NODE, ge2)
                eq2 = prim("mask_diff", (), ge2, ge3)
                eq3 = prim("mask_diff", (), ge3, ge4)
                size_buckets = (eq1, eq2, eq3, ge4)
                src_base = in_nz[0] if in_nz else 1
                for b_expr in size_buckets:
                    peel_b = peel_map_node(comp_extract, b_expr, X_NODE, max_carriers=16)
                    peel_b_s = execute_skill(peel_b, x_batch, budget, combinators)
                    hit = _register_state(peel_b, peel_b_s, depth=2)
                    if hit is not None:
                        return hit
                    for dst_c in out_nz[:4]:
                        if dst_c == src_base:
                            rc_e, rc_s = peel_b, peel_b_s
                        else:
                            rc_e = prim("recolor_one", (src_base, dst_c), peel_b)
                            rc_s = op_recolor_one(peel_b_s, src_base, dst_c, budget)
                        # Both isolated layer (for coalition stacking) and overlaid onto X
                        hit1 = _register_state(rc_e, rc_s, depth=2)
                        if hit1 is not None:
                            return hit1
                        hit2 = _register_overlay_delta(rc_e, rc_s, 0, depth=3)
                        if hit2 is not None:
                            return hit2

            # Disjoint binary-palette remapping (e.g. (0, c_fg) -> 2..3 novel output colors via symmetry/overlay)
            if len(in_pal) == 2 and (0 in in_pal) and in_nz and not (set(in_pal) & set(out_pal)) and len(out_nz) >= 2:
                fg_c = in_nz[0]
                for c_bg in out_nz[:3]:
                    for c_fg in out_nz[:3]:
                        if c_bg == c_fg:
                            continue
                        base_map_e = prim("recolor_one", (0, c_bg), prim("recolor_one", (fg_c, c_fg), X_NODE))
                        base_map_s = op_recolor_one(op_recolor_one(x_batch, fg_c, c_fg, budget), 0, c_bg, budget)
                        hit = _register_state(base_map_e, base_map_s, depth=2)
                        if hit is not None:
                            return hit
                        rem_cols = [c for c in out_nz if c not in (c_bg, c_fg)]
                        for c_ov in rem_cols[:2]:
                            for d4_e, d4_s in d4_states[:4]:
                                d4_rc_s = op_recolor_one(d4_s, fg_c, c_ov, budget)
                                d4_rc_e = prim("recolor_one", (fg_c, c_ov), d4_e)
                                # Overlay where d4(X) is fg and X is 0
                                add_s = op_mask_diff(d4_rc_s, x_batch, budget)
                                add_e = prim("mask_diff", (), d4_rc_e, X_NODE)
                                ov_s = op_mask_overlay(base_map_s, add_s, 0, budget)
                                hit2 = _register_state(prim("mask_overlay", (0,), base_map_e, add_e), ov_s, depth=3)
                                if hit2 is not None:
                                    return hit2
                                # Or overlay intersection where BOTH X and d4(X) are fg
                                both_s = op_mask_intersect(d4_rc_s, x_batch, budget)
                                both_e = prim("mask_intersect", (), d4_rc_e, X_NODE)
                                ov_b = op_mask_overlay(base_map_s, both_s, 0, budget)
                                hit3 = _register_state(prim("mask_overlay", (0,), base_map_e, both_e), ov_b, depth=3)
                                if hit3 is not None:
                                    return hit3

            # Neighbor-based singletons / boundary / 1-step outline (4-neighbor + 8-neighbor)
            nb_union_s = op_shift_step(x_batch, -1, 0, 0, budget)
            nb_union_e: SkillNode = prim("shift_step", (-1, 0, 0), X_NODE)
            for dr, dc in UNIT_STEP_DELTAS[1:]:
                sh_s = op_shift_step(x_batch, dr, dc, 0, budget)
                sh_e = prim("shift_step", (dr, dc, 0), X_NODE)
                nb_union_s = op_mask_overlay(nb_union_s, sh_s, 0, budget)
                nb_union_e = prim("mask_overlay", (0,), nb_union_e, sh_e)
            iso_s = op_mask_diff(x_batch, nb_union_s, budget)
            iso_e = prim("mask_diff", (), X_NODE, nb_union_e)
            hit = _register_state(iso_e, iso_s, depth=2)
            if hit is not None:
                return hit
            # Symmetric 4-diagonal tip-continuation ray closure: isolated tip cells preceded along (dr, dc) by X
            ray_union_e: SkillNode | None = None
            ray_union_s: BatchState | None = None
            for dr, dc in diag_deltas:
                prev_e = _build_diag_step(dr, dc, 0, X_NODE)
                seed_e = prim("mask_intersect", (), iso_e, prev_e)
                ray_e = fixpoint_node(
                    prim("mask_overlay", (0,), STATE_NODE, _build_diag_step(dr, dc, 0, STATE_NODE)),
                    seed_e,
                    max_steps=32,
                )
                ray_s = execute_skill(ray_e, x_batch, budget, combinators)
                hit = _register_overlay_delta(ray_e, ray_s, 0, depth=3)
                if hit is not None:
                    return hit
                if ray_union_e is None or ray_union_s is None:
                    ray_union_e = ray_e
                    ray_union_s = ray_s
                else:
                    ray_union_e = prim("mask_overlay", (0,), ray_union_e, ray_e)
                    ray_union_s = op_mask_overlay(ray_union_s, ray_s, 0, budget)
            if ray_union_e is not None and ray_union_s is not None:
                hit = _register_overlay_delta(ray_union_e, ray_union_s, 0, depth=3)
                if hit is not None:
                    return hit
            no_iso_s = op_mask_diff(x_batch, iso_s, budget)
            no_iso_e = prim("mask_diff", (), X_NODE, iso_e)
            hit = _register_state(no_iso_e, no_iso_s, depth=2)
            if hit is not None:
                return hit
            ring_s = op_mask_diff(nb_union_s, x_batch, budget)
            ring_e = prim("mask_diff", (), nb_union_e, X_NODE)
            hit = _register_state(prim("mask_overlay", (0,), X_NODE, ring_e), op_mask_overlay(x_batch, ring_s, 0, budget), depth=2)
            if hit is not None:
                return hit
            if in_nz:
                r_stat_s = op_stat_recolor_nz(ring_s, "MOST_FREQ_NZ", budget)
                r_stat_e = prim("stat_recolor_nz", ("MOST_FREQ_NZ",), ring_e)
                for dst_c in (novel_out[:2] + out_nz[:2])[:3]:
                    for src_c in in_nz[:2]:
                        if src_c != dst_c:
                            r_col_s = op_recolor_one(r_stat_s, src_c, dst_c, budget)
                            r_col_e = prim("recolor_one", (src_c, dst_c), r_stat_e)
                            ov_r = op_mask_overlay(x_batch, r_col_s, 0, budget)
                            hit = _register_state(prim("mask_overlay", (0,), X_NODE, r_col_e), ov_r, depth=3)
                            if hit is not None:
                                return hit

        # ===================================================================
        # WAVE 2B: Active Combinator Instantiation over Discovered Carriers
        # ===================================================================
        if combinators:
            carrier_pool: list[SkillNode] = []
            for _, _, de, _ in sorted(clean_deltas, key=lambda t: (-t[0], t[2].node_count))[:6]:
                if de != X_NODE and de.node_count <= 20:
                    carrier_pool.append(de)
            for _, _, pe, _ in sorted(top_pool, key=lambda t: (-t[0], t[1]))[:6]:
                if pe != X_NODE and pe.node_count <= 16:
                    carrier_pool.append(pe)
            uniq_carriers = list({c.canonical_key: c for c in carrier_pool}.values())[:8]
            for comb_name in sorted(combinators):
                comb = combinators[comb_name]
                if comb.arity == 1:
                    for f0 in uniq_carriers:
                        app = comb.apply((f0,))
                        hit, _ = _eval_and_register(app, depth=2)
                        if hit is not None:
                            return hit

        # ===================================================================
        # WAVE 3: Early Precision-1.0 Layer Coalition Fusion
        # ===================================================================
        hit = _run_clean_coalition_fusion(depth=2)
        if hit is not None:
            return hit

        # ===================================================================
        # WAVE 4: Full-Budget Quotient-Forward Expansion with Rewrite Pruning
        # ===================================================================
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

        expansions = 0
        binary_cursor = 0
        while budget.remaining >= 6:
            if frontier:
                depth, _, _, _, _, cur_expr, cur_state, cur_ev = heapq.heappop(frontier)
                expansions += 1
                use_full = (
                    depth <= 1
                    or (depth == 2 and expansions % 8 == 0)
                    or (depth >= 3 and (not cur_ev.shape_match_all) and expansions % 16 == 0)
                )
                ops_to_try = full_unary_ops if use_full else fast_unary_ops
                for op_name, params in ops_to_try:
                    raw_expr = prim(op_name, params, cur_expr)
                    rewritten = rewriter.rewrite(raw_expr)
                    if rewritten._fast_id in seen_expr_ids:
                        continue
                    seen_expr_ids.add(rewritten._fast_id)
                    nxt_state = _apply_unary_fast(op_name, params, cur_state, budget)
                    hit = _register_state(rewritten, nxt_state, depth=depth + 1)
                    if hit is not None:
                        return hit

                if not use_full and expansions % 16 == 0 and cur_expr.op not in FRAME_OPS:
                    for op_name, params in pure_frame_ops:
                        raw_expr = prim(op_name, params, cur_expr)
                        rewritten = rewriter.rewrite(raw_expr)
                        if rewritten._fast_id in seen_expr_ids:
                            continue
                        seen_expr_ids.add(rewritten._fast_id)
                        nxt_state = _apply_unary_fast(op_name, params, cur_state, budget)
                        hit = _register_state(rewritten, nxt_state, depth=depth + 1)
                        if hit is not None:
                            return hit

                if archive_elites and 1 <= depth <= 2 and expansions <= 24:
                    for elite in archive_elites[:6]:
                        comp = rewriter.rewrite(elite.substitute_input(cur_expr))
                        if comp.node_count <= 26 and comp._fast_id not in seen_expr_ids:
                            seen_expr_ids.add(comp._fast_id)
                            st = execute_skill(elite, cur_state, budget, combinators)
                            hit = _register_state(comp, st, depth=depth + 1)
                            if hit is not None:
                                return hit

                if expansions % 12 == 0:
                    hit = _run_clean_coalition_fusion(depth=depth + 1)
                    if hit is not None:
                        return hit

                if expansions % 6 == 0 and len(top_pool) >= 2:
                    pool_sorted = sorted(top_pool, key=lambda t: (-t[0], t[1]))
                    n_p = min(len(pool_sorted), 12)
                    do_axis_ref = (any_shrink or not all_same) and (expansions % 24 == 0)
                    for i in range(n_p):
                        _, _, ea, sa = pool_sorted[i]
                        if do_axis_ref and i < 3 and ea.node_count <= 16:
                            for axis in (0, 1):
                                for op_fn, op_tag, p_val in (
                                    (lambda a, b, ax, bg: op_axis_slice_mask(a, b, ax, True, bg), "axis_slice_mask", (axis, 1)),
                                    (lambda a, b, ax, bg: op_axis_repeat_to_ref(b, a, ax, bg), "axis_repeat_to_ref", (axis,)),
                                    (lambda a, b, ax, bg: op_axis_tile_to_ref(b, a, ax, bg), "axis_tile_to_ref", (axis,)),
                                ):
                                    if op_tag == "axis_slice_mask":
                                        cand_e = rewriter.rewrite(prim(op_tag, p_val, X_NODE, ea))
                                    else:
                                        cand_e = rewriter.rewrite(prim(op_tag, p_val, ea, X_NODE))
                                    if cand_e._fast_id in seen_expr_ids:
                                        continue
                                    seen_expr_ids.add(cand_e._fast_id)
                                    st_ax = op_fn(x_batch, sa, axis, budget)
                                    hit = _register_state(cand_e, st_ax, depth=depth + 1)
                                    if hit is not None:
                                        return hit
                        for j in range(i + 1, n_p):
                            _, _, eb, sb = pool_sorted[j]
                            if ea.node_count + eb.node_count + 1 > 28:
                                continue
                            for op_t, p_t, lhs_e, rhs_e, lhs_s, rhs_s in (
                                ("mask_overlay", (0,), ea, eb, sa, sb),
                                ("mask_overlay", (0,), eb, ea, sb, sa),
                                ("mask_intersect", (), ea, eb, sa, sb),
                                ("mask_diff", (), ea, eb, sa, sb),
                            ):
                                cand_e = rewriter.rewrite(prim(op_t, p_t, lhs_e, rhs_e))
                                if cand_e._fast_id in seen_expr_ids:
                                    continue
                                seen_expr_ids.add(cand_e._fast_id)
                                if op_t == "mask_overlay":
                                    st_b = op_mask_overlay(lhs_s, rhs_s, 0, budget)
                                elif op_t == "mask_intersect":
                                    st_b = op_mask_intersect(lhs_s, rhs_s, budget)
                                else:
                                    st_b = op_mask_diff(lhs_s, rhs_s, budget)
                                hit = _register_state(cand_e, st_b, depth=depth + 1)
                                if hit is not None:
                                    return hit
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
                _, _, ea, sa = pool_sorted[i]
                _, _, eb, sb = pool_sorted[j]
                st = op_mask_overlay(sa, sb, 0, budget)
                hit = _register_state(rewriter.rewrite(prim("mask_overlay", (0,), ea, eb)), st, depth=4)
                if hit is not None:
                    return hit
                if binary_cursor > n_p * n_p * 2:
                    for _, _, ea, sa in pool_sorted:
                        for op_name, params in fast_unary_ops:
                            st = _apply_unary_fast(op_name, params, sa, budget)
                            hit = _register_state(rewriter.rewrite(prim(op_name, params, ea)), st, depth=5)
                            if hit is not None:
                                return hit
                    break
    except BudgetExceeded:
        pass

    partials = tuple((e, gev) for _, _, e, _, gev in clean_coalition[:12])
    return OieSearchOutcome(
        solved_contract=False,
        best_expr=best_expr,
        best_eval=best_eval,
        ops_used=budget.ops,
        budget_limit=budget.limit,
        budget_utilization_pct=budget.utilization_pct,
        used_invented_combinator=False,
        mdl_rejected_exact=mdl_rejected_exact,
        rewrite_steps=rewriter.total_rewrites - rw_start,
        clean_partials=partials,
    )
