"""OIE-Core Clean Uniform Quotient-Forward, Combinator, and Generic Layer-Fusion Search (S6-CLEAN)."""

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
    SkillNode,
    X_NODE,
    carrier_map_node,
    execute_skill,
    fixpoint_node,
    prim,
)
from inventor.oie.mdl_guard import CausalMDLGuard, compute_dag_mdl_bits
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
    """Outcome of running clean uniform OIE-Core search on one opaque GoalContract."""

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
) -> tuple[bool, bool, tuple[int, ...], tuple[int, ...], int]:
    """Derive general shape regime flags purely from contract.shape_summary()."""
    shapes = contract.shape_summary()
    all_same = all(si == so for si, so in shapes)
    any_shrink = any(so[0] < si[0] or so[1] < si[1] for si, so in shapes)
    r_facs: set[int] = set()
    c_facs: set[int] = set()
    for (ih, iw), (oh, ow) in shapes:
        if oh > ih and oh % ih == 0 and 2 <= (oh // ih) <= 5:
            r_facs.add(oh // ih)
        if ow > iw and ow % iw == 0 and 2 <= (ow // iw) <= 5:
            c_facs.add(ow // iw)
    if all_same:
        s_code = 0
    elif all(si[0] == so[1] and si[1] == so[0] and si[0] != si[1] for si, so in shapes):
        s_code = 1
    elif all(so[0] < si[0] and so[1] < si[1] for si, so in shapes):
        s_code = 4
    elif all(so[0] > si[0] and so[1] > si[1] for si, so in shapes):
        s_code = 7
    else:
        s_code = 8
    return all_same, any_shrink, tuple(sorted(r_facs)), tuple(sorted(c_facs)), s_code


def _uses_combinator_app(node: SkillNode) -> bool:
    if node.kind == "COMBINATOR_APP":
        return True
    return any(_uses_combinator_app(a) for a in node.args)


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
    all_same, any_shrink, r_facs, c_facs, _ = _infer_shape_info(contract)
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


def _build_elementary_slot_fns(
    unary_ops: list[tuple[str, tuple[int | str, ...]]],
    limit: int = 18,
) -> list[SkillNode]:
    """Build depth-1 elementary unary SkillNodes dynamically from contract-derived S_0 descriptors."""
    out: list[SkillNode] = []
    seen: set[int] = set()
    for op_name, params in unary_ops:
        node = prim(op_name, params, X_NODE)
        if node._fast_id not in seen:
            seen.add(node._fast_id)
            out.append(node)
            if len(out) >= limit:
                break
    return out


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
    """Run clean uniform quotient-forward OIE-Core search over atomic S_0 + learned C_HO combinators."""
    mdl_guard = guard if guard is not None else CausalMDLGuard()
    rewriter = rewrite_engine if rewrite_engine is not None else RewriteEngine()
    rw_start = rewriter.total_rewrites
    budget = BudgetCounter(budget_limit)
    x_batch = contract.initial_batch()
    in_pal, out_pal = contract.palette_summary()
    vanished_in = [c for c in in_pal if c not in out_pal]
    all_same, any_shrink, _, _, shape_code = _infer_shape_info(contract)
    lib_size = len(combinators) if combinators else 0

    # seen_sigs maps BatchState.signature -> (best_dag_mdl_bits, best_expr, cached_goal_eval)
    seen_sigs: dict[
        tuple[tuple[int, int, tuple[int, ...]], ...],
        tuple[float, SkillNode, GoalEvaluation],
    ] = {}
    seen_expr_ids: set[int] = set()
    mdl_rejected_exact = 0

    best_expr: SkillNode = X_NODE
    best_eval = contract.evaluate_goal(x_batch, budget)
    x_mdl = compute_dag_mdl_bits(X_NODE, combinator_library_size=lib_size)
    mdl_cache: dict[int, float] = {X_NODE._fast_id: x_mdl}
    pure_tree_ids: set[int] = {X_NODE._fast_id}
    best_mdl = x_mdl
    seen_sigs[x_batch.signature] = (x_mdl, X_NODE, best_eval)
    seen_expr_ids.add(X_NODE._fast_id)

    def _fast_dag_mdl(expr: SkillNode) -> float:
        fid = expr._fast_id
        cached_m = mdl_cache.get(fid)
        if cached_m is not None:
            return cached_m
        if expr.kind == "PRIM" and len(expr.args) == 1:
            c_id = expr.args[0]._fast_id
            if c_id in pure_tree_ids:
                val = mdl_cache[c_id] + 4.2 + 2.0 * len(expr.params)
                mdl_cache[fid] = val
                pure_tree_ids.add(fid)
                return val
        val = compute_dag_mdl_bits(expr, combinator_library_size=lib_size)
        mdl_cache[fid] = val
        return val

    clean_coalition: list[tuple[int, float, SkillNode, BatchState, GoalEvaluation]] = []
    clean_seen_sigs: set[tuple[tuple[int, int, tuple[int, ...]], ...]] = set()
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
            if compute_dag_mdl_bits(shrunk, combinator_library_size=lib_size) < compute_dag_mdl_bits(
                final_expr, combinator_library_size=lib_size
            ):
                final_expr = shrunk
                used_comb = _uses_combinator_app(final_expr)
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
        if (not enforce_mdl_guard) or mdl_guard.check_task_solution(
            X_NODE, contract, best_eval, combinator_library_size=lib_size
        ).accepted:
            return _finish_solution(X_NODE, best_eval)
        mdl_rejected_exact += 1

    def _register_state(
        expr: SkillNode,
        state: BatchState,
        depth: int,
    ) -> OieSearchOutcome | None:
        nonlocal mdl_rejected_exact, best_expr, best_eval, best_mdl, seq_id, frontier, top_pool_min_score
        sig = state.signature
        expr_mdl = _fast_dag_mdl(expr)
        prev = seen_sigs.get(sig)
        if prev is not None:
            prev_mdl, _, prev_ev = prev
            # MDL-competitive collision resolution: keep strictly lower-MDL representation (e.g. C_HO call)
            if expr_mdl >= prev_mdl - 1e-9:
                return None
            seen_sigs[sig] = (expr_mdl, expr, prev_ev)
            ev = prev_ev
        else:
            ev = contract.evaluate_goal(state, budget)
            seen_sigs[sig] = (expr_mdl, expr, ev)

        if ev.exact_all:
            if (not enforce_mdl_guard) or mdl_guard.check_task_solution(
                expr, contract, ev, combinator_library_size=lib_size
            ).accepted:
                best_expr = expr
                best_eval = ev
                best_mdl = expr_mdl
                return _finish_solution(expr, ev)
            mdl_rejected_exact += 1

        if (ev.shape_match_all, ev.cell_accuracy, -expr_mdl) > (
            best_eval.shape_match_all,
            best_eval.cell_accuracy,
            -best_mdl,
        ):
            best_expr = expr
            best_eval = ev
            best_mdl = expr_mdl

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

    def _eval_and_register(expr: SkillNode, depth: int) -> OieSearchOutcome | None:
        rewritten = rewriter.rewrite(expr)
        if rewritten._fast_id in seen_expr_ids:
            return None
        seen_expr_ids.add(rewritten._fast_id)
        st = execute_skill(rewritten, x_batch, budget, combinators)
        return _register_state(rewritten, st, depth=depth)

    def _run_generic_coalition_fusion(depth: int) -> OieSearchOutcome | None:
        """Generic set-cover overlay fusion over clean precision-1.0 expressions found by uniform search."""
        if len(clean_coalition) < 2:
            return None
        ordered = sorted(clean_coalition, key=lambda t: (-t[0], -t[1], t[2].node_count))
        top_clean = ordered[:12]
        bg_c = vanished_in[0] if (0 not in in_pal and vanished_in) else 0

        acc_expr = top_clean[0][2]
        acc_state = top_clean[0][3]
        for _, _, cand_e, cand_s, _ in top_clean[1:8]:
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

        for i in range(min(len(top_clean), 8)):
            _, _, ea, sa, _ = top_clean[i]
            for j in range(i + 1, min(len(top_clean), 8)):
                _, _, eb, sb, _ = top_clean[j]
                s1 = op_mask_overlay(sa, sb, bg_c, budget)
                e1 = rewriter.rewrite(prim("mask_overlay", (bg_c,), ea, eb))
                h1 = _register_state(e1, s1, depth=depth)
                if h1 is not None:
                    return h1
                s2 = op_mask_overlay(sb, sa, bg_c, budget)
                e2 = rewriter.rewrite(prim("mask_overlay", (bg_c,), eb, ea))
                h2 = _register_state(e2, s2, depth=depth)
                if h2 is not None:
                    return h2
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

    arity1_combs: list[HigherOrderCombinator] = []
    arity2_combs: list[HigherOrderCombinator] = []
    if combinators:
        for cname in sorted(combinators):
            c = combinators[cname]
            if c.arity == 1:
                arity1_combs.append(c)
            elif c.arity == 2:
                arity2_combs.append(c)

    try:
        # ===================================================================
        # WAVE 0: Learned Higher-Order Combinators (C_HO) & DeltaPhi Archive
        # ===================================================================
        if arity1_combs or arity2_combs:
            slot_fns = _build_elementary_slot_fns(full_unary_ops, limit=18)
            for comb in arity1_combs:
                for f0 in slot_fns:
                    hit = _eval_and_register(comb.apply((f0,)), depth=1)
                    if hit is not None:
                        return hit
            for comb in arity2_combs:
                for f0 in slot_fns[:6]:
                    for f1 in slot_fns[:6]:
                        hit = _eval_and_register(comb.apply((f0, f1)), depth=1)
                        if hit is not None:
                            return hit

        archive_elites: list[SkillNode] = []
        if archive is not None and archive.niche_count > 0:
            archive_elites = archive.select_for_shape_regime(shape_code, limit=16)
            for elite_expr in archive_elites:
                hit = _eval_and_register(elite_expr, depth=1)
                if hit is not None:
                    return hit

        # ===================================================================
        # WAVE 4: Uniform Quotient-Forward Expansion with C_HO, Control Forms & Rewrite Pruning
        # ===================================================================
        expansions = 0
        binary_cursor = 0
        comb_frontier_budget_calls = 0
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
                cur_is_canon = (not rewriter.rules) or rewriter.is_canonical(cur_expr)
                cur_mdl = _fast_dag_mdl(cur_expr)
                for op_name, params in ops_to_try:
                    if cur_is_canon and not rewriter.has_root_rule("PRIM", op_name, params):
                        # Zero-allocation fast-path: cannot match any rewrite rule; check seen_sigs before SkillNode alloc
                        nxt_state = _apply_unary_fast(op_name, params, cur_state, budget)
                        sig = nxt_state.signature
                        prev = seen_sigs.get(sig)
                        if prev is not None and (cur_mdl + 4.2 + 2.0 * len(params)) >= prev[0] - 1e-9:
                            continue
                        rewritten = prim(op_name, params, cur_expr)
                        if rewritten._fast_id in seen_expr_ids:
                            continue
                        seen_expr_ids.add(rewritten._fast_id)
                        if rewriter.rules:
                            rewriter.rewrite(rewritten)
                        hit = _register_state(rewritten, nxt_state, depth=depth + 1)
                        if hit is not None:
                            return hit
                        continue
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

                # Uniform general control forms (FIXPOINT & CARRIER_MAP) over compact frontier expressions
                if (
                    all_same
                    and depth == 1
                    and cur_expr.kind == "PRIM"
                    and cur_expr.op in ("dilate_step", "shift_step")
                ):
                    fp_e = fixpoint_node(cur_expr, X_NODE, max_steps=32)
                    hit = _eval_and_register(fp_e, depth=2)
                    if hit is not None:
                        return hit
                    cm_e = carrier_map_node(fp_e, X_NODE)
                    hit = _eval_and_register(cm_e, depth=2)
                    if hit is not None:
                        return hit

                # Learned Higher-Order Combinators (arity 1) directly inside Wave 4 over frontier expressions
                if (
                    arity1_combs
                    and 1 <= depth <= 3
                    and cur_expr != X_NODE
                    and cur_expr.node_count <= 10
                    and not cur_expr.uses_slot()
                    and not cur_expr.uses_state()
                    and comb_frontier_budget_calls < 320
                ):
                    for comb in arity1_combs:
                        comb_frontier_budget_calls += 1
                        app = comb.apply((cur_expr,))
                        hit = _eval_and_register(app, depth=depth + 1)
                        if hit is not None:
                            return hit

                # Learned Higher-Order Combinators (arity 2) over top_pool frontier pairs
                if arity2_combs and expansions % 8 == 0 and len(top_pool) >= 2 and comb_frontier_budget_calls < 400:
                    pool_c = [
                        e
                        for _, _, e, _ in sorted(top_pool, key=lambda t: (-t[0], t[1]))
                        if e != X_NODE and e.node_count <= 8 and not e.uses_slot() and not e.uses_state()
                    ][:5]
                    for comb in arity2_combs:
                        for i in range(len(pool_c)):
                            for j in range(i + 1, len(pool_c)):
                                comb_frontier_budget_calls += 2
                                h1 = _eval_and_register(comb.apply((pool_c[i], pool_c[j])), depth=depth + 1)
                                if h1 is not None:
                                    return h1
                                h2 = _eval_and_register(comb.apply((pool_c[j], pool_c[i])), depth=depth + 1)
                                if h2 is not None:
                                    return h2

                if archive_elites and 1 <= depth <= 2 and expansions <= 24:
                    for elite in archive_elites[:6]:
                        comp = rewriter.rewrite(elite.substitute_input(cur_expr))
                        if comp.node_count <= 20 and comp._fast_id not in seen_expr_ids:
                            seen_expr_ids.add(comp._fast_id)
                            st = execute_skill(elite, cur_state, budget, combinators)
                            hit = _register_state(comp, st, depth=depth + 1)
                            if hit is not None:
                                return hit

                if expansions % 12 == 0:
                    hit = _run_generic_coalition_fusion(depth=depth + 1)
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
                                for op_tag, p_val in (
                                    ("axis_slice_mask", (axis, 1)),
                                    ("axis_repeat_to_ref", (axis,)),
                                    ("axis_tile_to_ref", (axis,)),
                                ):
                                    if op_tag == "axis_slice_mask":
                                        cand_e = rewriter.rewrite(prim(op_tag, p_val, X_NODE, ea))
                                    else:
                                        cand_e = rewriter.rewrite(prim(op_tag, p_val, ea, X_NODE))
                                    if cand_e._fast_id in seen_expr_ids:
                                        continue
                                    seen_expr_ids.add(cand_e._fast_id)
                                    if op_tag == "axis_slice_mask":
                                        st_ax = op_axis_slice_mask(x_batch, sa, axis, True, budget)
                                    elif op_tag == "axis_repeat_to_ref":
                                        st_ax = op_axis_repeat_to_ref(sa, x_batch, axis, budget)
                                    else:
                                        st_ax = op_axis_tile_to_ref(sa, x_batch, axis, budget)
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
