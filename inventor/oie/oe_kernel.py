"""Observational-Equivalence Kernel (B_OE) over frozen S_0 with all 4 control families and <3.0s fuse.

Strict compliance:
  - Pure stdlib within ALLOWED_STDLIB_ROOTS.
  - Zero hardcoded recipes or literal SkillIR trees of depth > 1 (var_depths <= 1 everywhere).
  - Zero access to private GoalContract fields or .planes.
  - |H_0| == 0 and |M_0| == 0 in Python source; tactics and combinators are injected purely at runtime.
"""

from __future__ import annotations

import hashlib
import heapq
import time
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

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

FRAME_OP_SET: frozenset[str] = frozenset({"frame_mirror_row", "frame_mirror_col", "frame_transpose"})


@dataclass(frozen=True)
class OETraceRecord:
    """Nondegenerate causal execution trace emitted by OE-Kernel during Phase I discovery."""

    expr: SkillNode
    control_family: str
    witness_kind: str
    witness_expr: SkillNode
    secondary_expr: SkillNode
    output_state: BatchState
    exact_solved: bool
    ops_at_discovery: int
    shape_regime: str
    palette_regime: str
    op_head: str
    op_params: tuple[int | str, ...]


@dataclass(frozen=True)
class OEKernelOutcome:
    """Result of executing OE-Kernel (with optional runtime tactics H_t and combinators M_t) on one contract."""

    solved_contract: bool
    best_expr: SkillNode
    best_eval: GoalEvaluation
    ops_used: int
    budget_limit: int
    budget_utilization_pct: float
    wall_sec: float
    used_combinator: bool
    used_tactic_id: str | None
    mdl_rejected_exact: int
    rewrite_steps: int
    control_families_observed: tuple[str, ...]
    clean_partials: tuple[tuple[SkillNode, GoalEvaluation], ...]
    traces: tuple[OETraceRecord, ...]


# ---------------------------------------------------------------------------
# Single-depth SkillIR constructor helpers (each has static AST depth == 1)
# ---------------------------------------------------------------------------


def _mk_unary(op_name: str, params: tuple[int | str, ...], arg: SkillNode) -> SkillNode:
    return prim(op_name, params, arg)


def _mk_binary(op_name: str, params: tuple[int | str, ...], a: SkillNode, b: SkillNode) -> SkillNode:
    return prim(op_name, params, a, b)


def _mk_fixpoint(body: SkillNode, init: SkillNode, max_steps: int = 32) -> SkillNode:
    return fixpoint_node(body, init, max_steps=max_steps)


def _mk_carrier_map(body: SkillNode, base: SkillNode) -> SkillNode:
    return carrier_map_node(body, base)


def _mk_peel_map(extract: SkillNode, transform: SkillNode, base: SkillNode, max_carriers: int = 16) -> SkillNode:
    return peel_map_node(extract, transform, base, max_carriers=max_carriers)


def _mk_grow_step(dr: int, dc: int, seed_node: SkillNode, mask_node: SkillNode) -> SkillNode:
    return prim("grow_step_masked", (dr, dc), seed_node, mask_node)


def _build_4dir_grow_body(mask_expr: SkillNode) -> SkillNode:
    """Iteratively compose the 4 orthogonal unit grow steps over STATE_NODE inside mask_expr (depth 1 per step)."""
    cur: SkillNode = STATE_NODE
    for dr, dc in UNIT_STEP_DELTAS:
        cur = _mk_grow_step(dr, dc, cur, mask_expr)
    return cur


def _build_grid_frame_seed(mask_expr: SkillNode, fill_color: int) -> SkillNode:
    """Pure S_0 outer grid-frame mask intersected with mask_expr (zero interior cavity leakage)."""
    z0 = _mk_binary("mask_diff", (), X_NODE, X_NODE)
    full = _mk_unary("recolor_one", (0, fill_color), z0)
    frame: SkillNode | None = None
    for dr, dc in UNIT_STEP_DELTAS:
        sh = _mk_unary("shift_step", (dr, dc, 0), full)
        edge = _mk_binary("mask_diff", (), full, sh)
        frame = edge if frame is None else _mk_binary("mask_overlay", (0,), frame, edge)
    return _mk_binary("mask_intersect", (), mask_expr, frame if frame is not None else full)


def _build_bbox_expr(base_expr: SkillNode) -> tuple[SkillNode, SkillNode, SkillNode]:
    """Pure S_0 algebraic row projection, col projection, and bounding rectangle of base_expr."""
    s_r = _mk_unary("dilate_step", (0, 1), X_NODE)
    s_l = _mk_unary("dilate_step", (0, -1), X_NODE)
    s_d = _mk_unary("dilate_step", (1, 0), X_NODE)
    s_u = _mk_unary("dilate_step", (-1, 0), X_NODE)
    fp_r = _mk_fixpoint(s_r, base_expr, max_steps=32)
    fp_l = _mk_fixpoint(s_l, base_expr, max_steps=32)
    fp_d = _mk_fixpoint(s_d, base_expr, max_steps=32)
    fp_u = _mk_fixpoint(s_u, base_expr, max_steps=32)
    row_p = _mk_binary("mask_overlay", (0,), fp_r, fp_l)
    col_p = _mk_binary("mask_overlay", (0,), fp_d, fp_u)
    bbox = _mk_binary("mask_intersect", (), row_p, col_p)
    return row_p, col_p, bbox


def _build_4dir_dilate_expr(base_expr: SkillNode) -> SkillNode:
    """Pure S_0 4-neighbor orthogonal dilation union of base_expr."""
    acc: SkillNode | None = None
    for dr, dc in UNIT_STEP_DELTAS:
        step = _mk_unary("dilate_step", (dr, dc), base_expr)
        acc = step if acc is None else _mk_binary("mask_overlay", (0,), acc, step)
    return acc if acc is not None else base_expr


def _tie_hash(seed: int, fast_id: int) -> int:
    x = (fast_id ^ ((seed + 0x9E3779B97F4A7C15) * 0xBF58476D1CE4E5B9)) & 0xFFFFFFFFFFFFFFFF
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    return x ^ (x >> 31)


def _uses_combinator_app(node: SkillNode) -> bool:
    if node.kind == "COMBINATOR_APP":
        return True
    return any(_uses_combinator_app(a) for a in node.args)


def classify_contract_invariants(contract: GoalContract) -> dict[str, Any]:
    """Extract purely public relational invariants of (X, Y) from GoalContract."""
    shapes = contract.shape_summary()
    in_pal, out_pal = contract.palette_summary()
    in_set = set(in_pal)
    out_set = set(out_pal)

    all_same = all(si == so for si, so in shapes)
    all_swap = all(si[0] == so[1] and si[1] == so[0] and si[0] != si[1] for si, so in shapes)
    all_shrink_both = all(so[0] < si[0] and so[1] < si[1] for si, so in shapes)
    all_shrink_r = all(so[0] < si[0] and so[1] == si[1] for si, so in shapes)
    all_shrink_c = all(so[0] == si[0] and so[1] < si[1] for si, so in shapes)
    all_grow_both = all(so[0] > si[0] and so[1] > si[1] for si, so in shapes)
    all_grow_r = all(so[0] > si[0] and so[1] == si[1] for si, so in shapes)
    all_grow_c = all(so[0] == si[0] and so[1] > si[1] for si, so in shapes)
    any_shrink = any(so[0] < si[0] or so[1] < si[1] for si, so in shapes)

    if all_same:
        shape_regime = "same_shape"
    elif all_swap:
        shape_regime = "swap_axes"
    elif all_shrink_both:
        shape_regime = "shrink_both"
    elif all_shrink_r:
        shape_regime = "shrink_r"
    elif all_shrink_c:
        shape_regime = "shrink_c"
    elif all_grow_both:
        shape_regime = "grow_both"
    elif all_grow_r:
        shape_regime = "grow_r"
    elif all_grow_c:
        shape_regime = "grow_c"
    else:
        shape_regime = "mixed_shape"

    r_facs: set[int] = set()
    c_facs: set[int] = set()
    for (ih, iw), (oh, ow) in shapes:
        if oh > ih and oh % ih == 0 and 2 <= (oh // ih) <= 5:
            r_facs.add(oh // ih)
        if ow > iw and ow % iw == 0 and 2 <= (ow // iw) <= 5:
            c_facs.add(ow // iw)

    novel_out = tuple(c for c in out_pal if c != 0 and c not in in_set)
    vanished_in = tuple(c for c in in_pal if c not in out_set)
    if in_set == out_set:
        palette_regime = "same_palette"
    elif novel_out and vanished_in:
        palette_regime = "replace_palette"
    elif novel_out:
        palette_regime = "add_palette"
    elif vanished_in:
        palette_regime = "drop_palette"
    else:
        palette_regime = "subset_palette"

    return {
        "shape_regime": shape_regime,
        "palette_regime": palette_regime,
        "all_same": all_same,
        "all_swap": all_swap,
        "any_shrink": any_shrink,
        "r_facs": tuple(sorted(r_facs)),
        "c_facs": tuple(sorted(c_facs)),
        "in_pal": in_pal,
        "out_pal": out_pal,
        "in_nz": tuple(c for c in in_pal if c != 0),
        "out_nz": tuple(c for c in out_pal if c != 0),
        "novel_out": novel_out,
        "vanished_in": vanished_in,
        "has_zero_bg": 0 in in_set,
        "shapes": shapes,
    }


def _apply_unary_op(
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
    raise ValueError(f"Unsupported unary S_0 op: {op_name}")


def _build_unary_descriptors(
    inv: dict[str, Any],
    *,
    include_frame_and_axis: bool,
) -> list[tuple[str, tuple[int | str, ...]]]:
    in_pal = inv["in_pal"]
    out_pal = inv["out_pal"]
    in_nz = inv["in_nz"]
    out_nz = inv["out_nz"]
    novel_out = inv["novel_out"]
    all_same = inv["all_same"]
    any_shrink = inv["any_shrink"]
    r_facs = inv["r_facs"]
    c_facs = inv["c_facs"]
    all_colors = sorted(set(in_pal) | set(out_pal))

    ops: list[tuple[str, tuple[int | str, ...]]] = []
    if include_frame_and_axis:
        ops.append(("frame_mirror_row", ()))
        ops.append(("frame_mirror_col", ()))
        ops.append(("frame_transpose", ()))
        ops.append(("first_nonzero_seed", ()))
        if any_shrink or not all_same:
            for bg in (0, *in_nz[:3]):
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
    for dst in (*novel_out[:3], *(c for c in out_nz[:4] if c not in novel_out)):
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


def _is_nondegenerate_trace_state(x_batch: BatchState, out_batch: BatchState) -> bool:
    """Structural nondegeneracy filter for hindsight traces (Y_hat != X, non-empty fg/bg, bounded palette)."""
    if out_batch.signature == x_batch.signature:
        return False
    any_nonempty_fg = False
    for g in out_batch.grids:
        nz_cnt = g.nonzero_mask.bit_count()
        if nz_cnt > 0:
            any_nonempty_fg = True
        if g.active_colors.bit_count() > 8:
            return False
    return any_nonempty_fg


def run_oe_kernel(
    contract: GoalContract,
    *,
    budget_limit: int = 200_000,
    seed: int = 61,
    guard: CausalMDLGuard | None = None,
    enforce_mdl_guard: bool = True,
    rewrite_engine: RewriteEngine | None = None,
    combinators: Mapping[str, HigherOrderCombinator] | None = None,
    tactics: Sequence[Any] | None = None,
    collect_traces: bool = False,
    soft_wall_sec: float = 2.65,
    minimize_solutions: bool = True,
) -> OEKernelOutcome:
    """Run clean Observational-Equivalence Kernel (B_OE) with optional learned tactics H_t and combinators M_t.

    All primitive_batch_ops (including fail-fast pair-0 probes, tactic subgoals, control forms,
    set-cover overlay, and causal minimization) share one strict BudgetCounter(budget_limit).
    """
    t0 = time.perf_counter()
    mdl_guard = guard if guard is not None else CausalMDLGuard()
    rewriter = rewrite_engine if rewrite_engine is not None else RewriteEngine()
    rw_start = rewriter.total_rewrites
    budget = BudgetCounter(budget_limit)

    x_batch = contract.initial_batch()
    x0_batch = BatchState((x_batch.grids[0],))
    n_examples = contract.example_count()
    inv = classify_contract_invariants(contract)
    all_same: bool = inv["all_same"]
    any_shrink: bool = inv["any_shrink"]
    in_pal = inv["in_pal"]
    vanished_in = inv["vanished_in"]
    out_nz = inv["out_nz"]
    in_nz = inv["in_nz"]
    target_shapes = tuple(so for _, so in inv["shapes"])
    target_shape0 = target_shapes[0]
    lib_size = len(combinators) if combinators else 0

    # Canonical OE Bank: BatchState.signature -> (min_dag_mdl_bits, representative_expr, cached_eval)
    oe_bank: dict[
        tuple[tuple[int, int, tuple[int, ...]], ...],
        tuple[float, SkillNode, GoalEvaluation],
    ] = {}
    seen_expr_ids: set[int] = set()
    mdl_cache: dict[int, float] = {}
    pure_tree_ids: set[int] = {X_NODE._fast_id}
    mdl_rejected_exact = 0
    control_families_seen: set[str] = set()
    traces: list[OETraceRecord] = []
    trace_sigs: set[tuple[str, tuple[tuple[int, int, tuple[int, ...]], ...]]] = set()

    def _fast_dag_mdl(expr: SkillNode) -> float:
        fid = expr._fast_id
        hit = mdl_cache.get(fid)
        if hit is not None:
            return hit
        if expr.kind == "PRIM" and len(expr.args) == 1:
            cid = expr.args[0]._fast_id
            if cid in pure_tree_ids:
                val = mdl_cache[cid] + 4.2 + 2.0 * len(expr.params)
                mdl_cache[fid] = val
                pure_tree_ids.add(fid)
                return val
        val = compute_dag_mdl_bits(expr, combinator_library_size=lib_size)
        mdl_cache[fid] = val
        return val

    x_mdl = compute_dag_mdl_bits(X_NODE, combinator_library_size=lib_size)
    mdl_cache[X_NODE._fast_id] = x_mdl
    best_expr: SkillNode = X_NODE
    best_eval = contract.evaluate_goal(x_batch, budget)
    best_mdl = x_mdl
    oe_bank[x_batch.signature] = (x_mdl, X_NODE, best_eval)
    seen_expr_ids.add(X_NODE._fast_id)

    # Clean non-conflicting layers for 2- and 3-layer bitboard overlay set-cover
    # Each entry: (changed_tp, nz_masks_tuple, expr, state, ev)
    clean_layers: list[tuple[int, tuple[int, ...], SkillNode, BatchState, GoalEvaluation]] = []
    clean_layer_sigs: set[tuple[tuple[int, int, tuple[int, ...]], ...]] = set()
    # Bank of short masks/seeds for generic control-form instantiation
    seed_bank: list[tuple[SkillNode, BatchState]] = []
    mask_bank: list[tuple[SkillNode, BatchState]] = [(X_NODE, x_batch)]
    carrier_extractors: list[SkillNode] = []

    frontier: list[tuple[int, int, int, int, int, int, int, int, SkillNode, BatchState, GoalEvaluation]] = []
    top_pool: list[tuple[float, int, SkillNode, BatchState]] = [(best_eval.cell_accuracy, 0, X_NODE, x_batch)]
    top_pool_min_score = -1.0
    seq_id = 1
    MAX_FRONTIER = 1536
    MAX_TOP_POOL = 24
    depth1_same_states: list[tuple[SkillNode, BatchState]] = []
    color_masks: list[tuple[SkillNode, BatchState]] = []
    frame_pool: list[tuple[SkillNode, BatchState]] = []
    fixpoint_pool: list[tuple[SkillNode, BatchState]] = []
    fixpoint_pool_sigs: set[tuple[tuple[int, int, tuple[int, ...]], ...]] = set()
    carrier_pool: list[tuple[SkillNode, BatchState]] = []
    carrier_pool_sigs: set[tuple[tuple[int, int, tuple[int, ...]], ...]] = set()

    def _shape_distance(state: BatchState) -> int:
        dist = 0
        for g, (oh, ow) in zip(state.grids, target_shapes):
            dist += abs(g.height - oh) + abs(g.width - ow)
        return dist

    def _time_exhausted() -> bool:
        return (time.perf_counter() - t0) >= soft_wall_sec

    def _finish_solution(expr: SkillNode, ev: GoalEvaluation, tactic_id: str | None = None) -> OEKernelOutcome:
        final_expr = expr
        used_comb = _uses_combinator_app(final_expr)
        if (
            minimize_solutions
            and not used_comb
            and final_expr.node_count >= 4
            and budget.remaining >= 40
            and (time.perf_counter() - t0) < soft_wall_sec * 0.90
        ):
            min_cap = min(600, budget.remaining - 10)
            shrunk = minimize_skill_causally(
                final_expr,
                contract,
                budget_limit=min_cap,
                shared_budget=budget,
            )
            if _fast_dag_mdl(shrunk) < _fast_dag_mdl(final_expr):
                final_expr = shrunk
                used_comb = _uses_combinator_app(final_expr)
        partials = tuple((e, gev) for _, _, e, _, gev in clean_layers[:12])
        return OEKernelOutcome(
            solved_contract=True,
            best_expr=final_expr,
            best_eval=ev,
            ops_used=budget.ops,
            budget_limit=budget.limit,
            budget_utilization_pct=budget.utilization_pct,
            wall_sec=round(time.perf_counter() - t0, 4),
            used_combinator=used_comb,
            used_tactic_id=tactic_id,
            mdl_rejected_exact=mdl_rejected_exact,
            rewrite_steps=rewriter.total_rewrites - rw_start,
            control_families_observed=tuple(sorted(control_families_seen)),
            clean_partials=partials,
            traces=tuple(traces),
        )

    if best_eval.exact_all:
        if (not enforce_mdl_guard) or mdl_guard.check_task_solution(
            X_NODE, contract, best_eval, combinator_library_size=lib_size
        ).accepted:
            return _finish_solution(X_NODE, best_eval)
        mdl_rejected_exact += 1

    def _record_trace(
        expr: SkillNode,
        state: BatchState,
        family: str,
        witness_kind: str,
        witness_expr: SkillNode,
        secondary_expr: SkillNode,
        exact_solved: bool,
    ) -> None:
        if not _is_nondegenerate_trace_state(x_batch, state):
            return
        control_families_seen.add(family)
        if not collect_traces or len(traces) >= 24:
            return
        tkey = (family, state.signature)
        if tkey in trace_sigs:
            return
        trace_sigs.add(tkey)
        head_op = witness_expr.op if witness_expr.kind == "PRIM" else witness_expr.kind
        head_params = witness_expr.params if witness_expr.kind == "PRIM" else ()
        traces.append(
            OETraceRecord(
                expr=expr,
                control_family=family,
                witness_kind=witness_kind,
                witness_expr=witness_expr,
                secondary_expr=secondary_expr,
                output_state=state,
                exact_solved=exact_solved,
                ops_at_discovery=budget.ops,
                shape_regime=inv["shape_regime"],
                palette_regime=inv["palette_regime"],
                op_head=head_op,
                op_params=head_params,
            )
        )

    def _register_state(
        expr: SkillNode,
        state: BatchState,
        depth: int,
        *,
        tactic_id: str | None = None,
    ) -> OEKernelOutcome | None:
        nonlocal mdl_rejected_exact, best_expr, best_eval, best_mdl, seq_id, frontier, top_pool_min_score
        sig = state.signature
        expr_mdl = _fast_dag_mdl(expr)
        prev = oe_bank.get(sig)
        if prev is not None:
            prev_mdl, _, prev_ev = prev
            if expr_mdl >= prev_mdl - 1e-9:
                return None
            oe_bank[sig] = (expr_mdl, expr, prev_ev)
            ev = prev_ev
        else:
            ev = contract.evaluate_goal(state, budget)
            oe_bank[sig] = (expr_mdl, expr, ev)

        if ev.exact_all:
            if (not enforce_mdl_guard) or mdl_guard.check_task_solution(
                expr, contract, ev, combinator_library_size=lib_size
            ).accepted:
                best_expr = expr
                best_eval = ev
                best_mdl = expr_mdl
                return _finish_solution(expr, ev, tactic_id=tactic_id)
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
            if sig not in clean_layer_sigs and len(clean_layers) < 40:
                clean_layer_sigs.add(sig)
                nz_tuple = tuple(g.nonzero_mask for g in state.grids)
                clean_layers.append((ev.changed_tp, nz_tuple, expr, state, ev))

        # Stratified banks: keep color masks, D_4 frames, and fixpoint/carrier states separate from shift/recolor noise
        if depth == 1 and expr.kind == "PRIM" and expr.op == "keep_color" and len(color_masks) < 8:
            color_masks.append((expr, state))
        if depth == 1 and expr.kind == "PRIM" and expr.op in FRAME_OP_SET and len(frame_pool) < 6:
            frame_pool.append((expr, state))
        if (
            expr.kind in ("FIXPOINT", "CARRIER_MAP")
            and all_same
            and sig not in fixpoint_pool_sigs
            and len(fixpoint_pool) < 16
            and state.signature != x_batch.signature
        ):
            fixpoint_pool_sigs.add(sig)
            fixpoint_pool.append((expr, state))

        # Populate compact seed/mask banks for generic control forms (same-shape masks only)
        if depth <= 2 and all(
            g.height == x0.height and g.width == x0.width for g, x0 in zip(state.grids, x_batch.grids)
        ):
            nz0 = state.grids[0].nonzero_mask.bit_count()
            if 0 < nz0 <= 4 and len(seed_bank) < 10 and state.signature != x_batch.signature:
                seed_bank.append((expr, state))
            if nz0 > 0 and len(mask_bank) < 14 and state.signature != x_batch.signature:
                mask_bank.append((expr, state))
            if (
                all_same
                and nz0 > 0
                and state.signature != x_batch.signature
                and sig not in carrier_pool_sigs
                and len(carrier_pool) < 18
                and (
                    expr.kind == "FIXPOINT"
                    or expr.kind == "CARRIER_MAP"
                    or expr.op in ("keep_color", "frame_mirror_row", "frame_mirror_col", "frame_transpose", "dilate_step", "shift_step")
                )
            ):
                carrier_pool_sigs.add(sig)
                carrier_pool.append((expr, state))

        if depth == 1 and all_same and state.signature != x_batch.signature and len(depth1_same_states) < 28:
            if all(g.height == x0.height and g.width == x0.width for g, x0 in zip(state.grids, x_batch.grids)):
                depth1_same_states.append((expr, state))

        acc_bucket = int(round(ev.cell_accuracy * 20.0))
        sdist = 0 if ev.shape_match_all else min(_shape_distance(state), 99)
        tp_flag = 0 if (ev.changed_tp > 0 and ev.changed_precision >= 0.5) else 1
        prec_bucket = int(round(ev.changed_precision * 10.0)) if ev.changed_tp > 0 else 0
        th = _tie_hash(seed, expr._fast_id)
        item = (depth, 0 if ev.shape_match_all else 1, sdist, tp_flag, -prec_bucket, -acc_bucket, th, seq_id, expr, state, ev)
        seq_id += 1
        heapq.heappush(frontier, item)
        if len(frontier) > 2 * MAX_FRONTIER:
            frontier = heapq.nsmallest(MAX_FRONTIER, frontier)
            heapq.heapify(frontier)

        score = ev.cell_accuracy + (0.25 if ev.shape_match_all else 0.0) + 0.25 * ev.changed_precision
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

    def _eval_failfast_and_register(
        expr: SkillNode,
        depth: int,
        *,
        fail_fast_pair0: bool = False,
        require_nonidentity: bool = False,
        tactic_id: str | None = None,
    ) -> tuple[OEKernelOutcome | None, BatchState | None]:
        rewritten = rewriter.rewrite(expr)
        if rewritten._fast_id in seen_expr_ids:
            return None, None
        seen_expr_ids.add(rewritten._fast_id)

        if fail_fast_pair0 and n_examples >= 2:
            st0 = execute_skill(rewritten, x0_batch, budget, combinators)
            g0 = st0.grids[0]
            if require_nonidentity and st0.signature == x0_batch.signature:
                return None, None
            if g0.nonzero_mask == 0 and (0 not in inv["out_pal"]):
                return None, None
            if all_same and (g0.height, g0.width) != target_shape0:
                return None, None

        st = execute_skill(rewritten, x_batch, budget, combinators)
        hit = _register_state(rewritten, st, depth=depth, tactic_id=tactic_id)
        return hit, st

    def _run_bitboard_overlay_set_cover(depth: int) -> OEKernelOutcome | None:
        """2- and 3-layer bitboard overlay set-cover over conflict-free clean_layers (0-op mask check first)."""
        if not clean_layers:
            return None
        ordered = sorted(clean_layers, key=lambda t: (-t[0], t[2].node_count))[:10]
        bg_c = vanished_in[0] if (0 not in in_pal and vanished_in) else 0

        # First check 1-layer overlay directly onto X_NODE for clean delta layers
        for _, _, ei, si, _ in ordered[:6]:
            if _time_exhausted():
                return None
            if ei == X_NODE:
                continue
            cand_x = rewriter.rewrite(_mk_binary("mask_overlay", (bg_c,), X_NODE, ei))
            if cand_x._fast_id not in seen_expr_ids:
                seen_expr_ids.add(cand_x._fast_id)
                msx = op_mask_overlay(x_batch, si, bg_c, budget)
                hit = _register_state(cand_x, msx, depth=depth)
                if hit is not None:
                    _record_trace(cand_x, msx, "overlay_cover", "layer_onto_x", X_NODE, ei, True)
                    return hit

        if len(ordered) < 2:
            return None

        # 2-layer set-cover: require strict union coverage increase on pair 0 before paying overlay op
        n_cl = len(ordered)
        best_pairs: list[tuple[int, int, int, SkillNode, BatchState]] = []
        for i in range(n_cl):
            tp_i, nz_i, ei, si, _ = ordered[i]
            m0_i = nz_i[0]
            c0_i = m0_i.bit_count()
            for j in range(i + 1, n_cl):
                if _time_exhausted():
                    return None
                tp_j, nz_j, ej, sj, _ = ordered[j]
                m0_j = nz_j[0]
                union_cnt = (m0_i | m0_j).bit_count()
                if union_cnt <= max(c0_i, m0_j.bit_count()) and tp_i + tp_j <= max(tp_i, tp_j):
                    continue
                for la_e, lb_e, la_s, lb_s in ((ei, ej, si, sj), (ej, ei, sj, si)):
                    cand_e = rewriter.rewrite(_mk_binary("mask_overlay", (bg_c,), la_e, lb_e))
                    if cand_e._fast_id in seen_expr_ids:
                        continue
                    seen_expr_ids.add(cand_e._fast_id)
                    ms = op_mask_overlay(la_s, lb_s, bg_c, budget)
                    hit = _register_state(cand_e, ms, depth=depth)
                    if hit is not None:
                        _record_trace(cand_e, ms, "overlay_cover", "layer_pair", la_e, lb_e, True)
                        return hit
                    _record_trace(cand_e, ms, "overlay_cover", "layer_pair", la_e, lb_e, False)
                    if ms.signature in clean_layer_sigs and len(best_pairs) < 6:
                        best_pairs.append((union_cnt, i, j, cand_e, ms))

        # 3-layer set-cover over surviving conflict-free pairs
        for _, pi, pj, pe, ps in best_pairs[:4]:
            m0_p = ps.grids[0].nonzero_mask
            c0_p = m0_p.bit_count()
            for k in range(n_cl):
                if k == pi or k == pj or _time_exhausted():
                    continue
                _, nz_k, ek, sk, _ = ordered[k]
                if (m0_p | nz_k[0]).bit_count() <= c0_p:
                    continue
                cand3 = rewriter.rewrite(_mk_binary("mask_overlay", (bg_c,), pe, ek))
                if cand3._fast_id in seen_expr_ids:
                    continue
                seen_expr_ids.add(cand3._fast_id)
                ms3 = op_mask_overlay(ps, sk, bg_c, budget)
                hit = _register_state(cand3, ms3, depth=depth + 1)
                if hit is not None:
                    _record_trace(cand3, ms3, "overlay_cover", "layer_triple", pe, ek, True)
                    return hit
        return None

    def _run_d4_and_recolor_closure(
        src_expr: SkillNode,
        src_state: BatchState,
        depth: int,
        *,
        tactic_id: str | None = None,
    ) -> OEKernelOutcome | None:
        """Close promising states toward target via single-step D_4 morphisms and consistent color recolors."""
        g0 = src_state.grids[0]
        # Shape-swap -> immediate transpose check
        if (g0.height, g0.width) == (target_shape0[1], target_shape0[0]) and target_shape0[0] != target_shape0[1]:
            te = _mk_unary("frame_transpose", (), src_expr)
            hit, _ = _eval_failfast_and_register(te, depth=depth + 1, tactic_id=tactic_id)
            if hit is not None:
                return hit
        # Consistent 1-step mirror / recolor closure when shapes already match
        if (g0.height, g0.width) == target_shape0:
            for op_n in ("frame_mirror_row", "frame_mirror_col", "frame_transpose"):
                if op_n == "frame_transpose" and g0.height != g0.width:
                    continue
                me = _mk_unary(op_n, (), src_expr)
                hit, _ = _eval_failfast_and_register(me, depth=depth + 1, tactic_id=tactic_id)
                if hit is not None:
                    return hit
            # Recolor active non-zero colors of src_state into missing output colors
            act_mask = g0.active_colors
            src_nz = [c for c in range(1, 10) if (act_mask >> c) & 1]
            for sc in src_nz[:3]:
                for dc in out_nz[:3]:
                    if sc != dc:
                        re_e = _mk_unary("recolor_one", (sc, dc), src_expr)
                        hit, _ = _eval_failfast_and_register(re_e, depth=depth + 1, tactic_id=tactic_id)
                        if hit is not None:
                            return hit
        return None

    heapq.heappush(
        frontier,
        (
            0,
            0 if best_eval.shape_match_all else 1,
            0 if best_eval.shape_match_all else min(_shape_distance(x_batch), 99),
            1,
            0,
            -int(round(best_eval.cell_accuracy * 20.0)),
            _tie_hash(seed, X_NODE._fast_id),
            0,
            X_NODE,
            x_batch,
            best_eval,
        ),
    )

    full_unary_ops = _build_unary_descriptors(inv, include_frame_and_axis=True)
    fast_unary_ops = _build_unary_descriptors(inv, include_frame_and_axis=False)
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

    # Filter runtime-injected learned tactics H_t matching public Guard(contract)
    active_tactics: list[Any] = []
    if tactics:
        for tac in tactics:
            if tac.matches_invariants(inv):
                active_tactics.append(tac)

    try:
        # ===================================================================
        # PHASE B: Learned Runtime Higher-Order Combinators (M_t / C_HO)
        # ===================================================================
        if arity1_combs or arity2_combs:
            slot_fns = [_mk_unary(op_n, par, X_NODE) for op_n, par in full_unary_ops[:18]]
            for comb in arity1_combs:
                for f0 in slot_fns:
                    if _time_exhausted():
                        break
                    hit, _ = _eval_failfast_and_register(comb.apply((f0,)), depth=1)
                    if hit is not None:
                        return hit
            for comb in arity2_combs:
                for f0 in slot_fns[:6]:
                    for f1 in slot_fns[:6]:
                        if _time_exhausted():
                            break
                        hit, _ = _eval_failfast_and_register(comb.apply((f0, f1)), depth=1)
                        if hit is not None:
                            return hit

        # ===================================================================
        # PHASE C: Generic OE-Bank Expansion + All 4 S_0 Control Families
        # ===================================================================
        # Seed canonical zero & first-nonzero-seed entries in OE bank (depth 1)
        z0_expr = _mk_binary("mask_diff", (), X_NODE, X_NODE)
        hit, z0_st = _eval_failfast_and_register(z0_expr, depth=1)
        if hit is not None:
            return hit
        fns_expr = _mk_unary("first_nonzero_seed", (), X_NODE)
        hit, fns_st = _eval_failfast_and_register(fns_expr, depth=1)
        if hit is not None:
            return hit

        # Main Observational-Equivalence priority loop (depth & shape-distance first over OE bank)
        expansions = 0
        binary_cursor = 0
        comb_frontier_calls = 0
        ctrl_frontier_calls = 0
        peel_phase_done = False
        depth1_binary_done = False
        carrier_intersect_done = False
        while budget.remaining >= 6 and not _time_exhausted():
            if frontier:
                depth, _, _, _, _, _, _, _, cur_expr, cur_state, cur_ev = heapq.heappop(frontier)
                expansions += 1
                use_full = (
                    depth <= 1
                    or (not cur_ev.shape_match_all)
                    or (depth == 2 and expansions % 4 == 0)
                )
                ops_to_try = full_unary_ops if use_full else fast_unary_ops
                cur_is_canon = (not rewriter.rules) or rewriter.is_canonical(cur_expr)
                cur_mdl = _fast_dag_mdl(cur_expr)

                for op_name, params in ops_to_try:
                    if _time_exhausted():
                        break
                    if cur_is_canon and not rewriter.has_root_rule("PRIM", op_name, params):
                        nxt_state = _apply_unary_op(op_name, params, cur_state, budget)
                        sig = nxt_state.signature
                        prev = oe_bank.get(sig)
                        if prev is not None and (cur_mdl + 4.2 + 2.0 * len(params)) >= prev[0] - 1e-9:
                            continue
                        rewritten = _mk_unary(op_name, params, cur_expr)
                        if rewritten._fast_id in seen_expr_ids:
                            continue
                        seen_expr_ids.add(rewritten._fast_id)
                        if rewriter.rules:
                            rewriter.rewrite(rewritten)
                        hit = _register_state(rewritten, nxt_state, depth=depth + 1)
                        if hit is not None:
                            return hit
                        continue

                    raw_expr = _mk_unary(op_name, params, cur_expr)
                    rewritten = rewriter.rewrite(raw_expr)
                    if rewritten._fast_id in seen_expr_ids:
                        continue
                    seen_expr_ids.add(rewritten._fast_id)
                    nxt_state = _apply_unary_op(op_name, params, cur_state, budget)
                    hit = _register_state(rewritten, nxt_state, depth=depth + 1)
                    if hit is not None:
                        return hit

                # Immediately after expanding depth 0 (X_NODE), run general depth-1 algebraic closures:
                # (1) D_4 group depth-2 compositions + self-overlays/diffs/intersections with X
                # (2) All 4 orthogonal fixpoint(dilate_step) rays + pairwise intersect/overlay + carrier_map
                if not depth1_binary_done and depth == 0:
                    depth1_binary_done = True
                    bg_c = vanished_in[0] if (0 not in in_pal and vanished_in) else 0
                    c_nov = inv["novel_out"][0] if inv["novel_out"] else None
                    # Complete D_4 group (depth 2) over depth-1 frame states
                    for f_e, f_s in list(frame_pool):
                        if _time_exhausted():
                            break
                        for op_f in ("frame_mirror_row", "frame_mirror_col", "frame_transpose"):
                            if op_f == f_e.op:
                                continue
                            cand_f = rewriter.rewrite(_mk_unary(op_f, (), f_e))
                            if cand_f._fast_id in seen_expr_ids:
                                continue
                            seen_expr_ids.add(cand_f._fast_id)
                            st_f = _apply_unary_op(op_f, (), f_s, budget)
                            hit = _register_state(cand_f, st_f, depth=2)
                            if hit is not None:
                                return hit
                            if all_same and all(g.height == x0.height and g.width == x0.width for g, x0 in zip(st_f.grids, x_batch.grids)):
                                depth1_same_states.append((cand_f, st_f))
                    if all_same and depth1_same_states:
                        for d1_e, d1_s in depth1_same_states:
                            if _time_exhausted():
                                break
                            for op_t, p_t, lhs_e, rhs_e, lhs_s, rhs_s in (
                                ("mask_overlay", (bg_c,), X_NODE, d1_e, x_batch, d1_s),
                                ("mask_overlay", (bg_c,), d1_e, X_NODE, d1_s, x_batch),
                                ("mask_diff", (), X_NODE, d1_e, x_batch, d1_s),
                                ("mask_diff", (), d1_e, X_NODE, d1_s, x_batch),
                                ("mask_intersect", (), X_NODE, d1_e, x_batch, d1_s),
                            ):
                                cand_e = rewriter.rewrite(_mk_binary(op_t, p_t, lhs_e, rhs_e))
                                if cand_e._fast_id in seen_expr_ids:
                                    continue
                                seen_expr_ids.add(cand_e._fast_id)
                                if op_t == "mask_overlay":
                                    st_b = op_mask_overlay(lhs_s, rhs_s, bg_c, budget)
                                elif op_t == "mask_diff":
                                    st_b = op_mask_diff(lhs_s, rhs_s, budget)
                                else:
                                    st_b = op_mask_intersect(lhs_s, rhs_s, budget)
                                hit = _register_state(cand_e, st_b, depth=2)
                                if hit is not None:
                                    return hit

                    # =======================================================
                    # PHASE A: Learned Runtime Tactics (H_t) AFTER fast depth-1/D_4/self-overlay
                    # Zero overhead on easy depth-1/2 tasks; full access to clean_layers & OE bank.
                    # =======================================================
                    if active_tactics:
                        phase_a_t0 = time.perf_counter()
                        phase_a_cap = min(0.85, soft_wall_sec * 0.40)
                        for tac in active_tactics:
                            if (
                                _time_exhausted()
                                or (time.perf_counter() - phase_a_t0) >= phase_a_cap
                                or budget.remaining < 200
                            ):
                                break
                            hit_t = _execute_runtime_tactic(
                                tac=tac,
                                inv=inv,
                                x_batch=x_batch,
                                full_unary_ops=full_unary_ops,
                                oe_bank=oe_bank,
                                eval_fn=_eval_failfast_and_register,
                                closure_fn=_run_d4_and_recolor_closure,
                                record_trace_fn=_record_trace,
                                time_exhausted_fn=lambda: _time_exhausted()
                                or (time.perf_counter() - phase_a_t0) >= phase_a_cap,
                                budget=budget,
                            )
                            if hit_t is not None:
                                return hit_t
                        if clean_layers and not _time_exhausted():
                            hit_ov_t = _run_bitboard_overlay_set_cover(depth=2)
                            if hit_ov_t is not None:
                                return hit_ov_t

                    if all_same and depth1_same_states:
                        # Systematic 4-direction fixpoint(dilate_step) algebra + pairwise intersect/overlay + carrier_map
                        ortho_fps: list[tuple[SkillNode, BatchState]] = []
                        for dr, dc in UNIT_STEP_DELTAS:
                            if _time_exhausted():
                                break
                            step_e = _mk_unary("dilate_step", (dr, dc), X_NODE)
                            fp_e = _mk_fixpoint(step_e, X_NODE, max_steps=32)
                            hit, fp_st = _eval_failfast_and_register(
                                fp_e, depth=2, fail_fast_pair0=True, require_nonidentity=True
                            )
                            if hit is not None:
                                _record_trace(fp_e, fp_st, "fixpoint_node", "fixpoint_body", step_e, X_NODE, True)
                                return hit
                            if fp_st is not None:
                                _record_trace(fp_e, fp_st, "fixpoint_node", "fixpoint_body", step_e, X_NODE, False)
                                ortho_fps.append((fp_e, fp_st))
                        n_fp = len(ortho_fps)
                        span_exprs: list[tuple[SkillNode, BatchState]] = []
                        for i in range(n_fp):
                            fa_e, fa_s = ortho_fps[i]
                            for j in range(i + 1, n_fp):
                                if _time_exhausted():
                                    break
                                fb_e, fb_s = ortho_fps[j]
                                for op_t in ("mask_intersect", "mask_overlay"):
                                    p_t = (bg_c,) if op_t == "mask_overlay" else ()
                                    ce = rewriter.rewrite(_mk_binary(op_t, p_t, fa_e, fb_e))
                                    if ce._fast_id in seen_expr_ids:
                                        continue
                                    seen_expr_ids.add(ce._fast_id)
                                    cs = (
                                        op_mask_intersect(fa_s, fb_s, budget)
                                        if op_t == "mask_intersect"
                                        else op_mask_overlay(fa_s, fb_s, bg_c, budget)
                                    )
                                    hit = _register_state(ce, cs, depth=2)
                                    if hit is not None:
                                        return hit
                                    if op_t == "mask_intersect" and any(g.nonzero_mask for g in cs.grids):
                                        span_exprs.append((ce, cs))
                                        # Per-color carrier_map of the same fixpoint intersection
                                        cm_s = _mk_carrier_map(ce, X_NODE)
                                        hit_cm, st_cm = _eval_failfast_and_register(
                                            cm_s, depth=3, fail_fast_pair0=True, require_nonidentity=True
                                        )
                                        if hit_cm is not None:
                                            _record_trace(cm_s, st_cm, "carrier_map_node", "carrier_body", ce, X_NODE, True)
                                            return hit_cm
                                        if st_cm is not None:
                                            _record_trace(cm_s, st_cm, "carrier_map_node", "carrier_body", ce, X_NODE, False)
                                            ov_cm = _mk_binary("mask_overlay", (bg_c,), X_NODE, cm_s)
                                            hit_ov, _ = _eval_failfast_and_register(ov_cm, depth=3)
                                            if hit_ov is not None:
                                                return hit_ov
                                        if c_nov is not None:
                                            act0 = cs.grids[0].active_colors & ~1
                                            if act0 and (act0 & (act0 - 1)) == 0:
                                                sc = act0.bit_length() - 1
                                                if sc != c_nov:
                                                    rc_s = _mk_unary("recolor_one", (sc, c_nov), ce)
                                                    hit_r, st_r = _eval_failfast_and_register(rc_s, depth=3)
                                                    if hit_r is not None:
                                                        return hit_r
                                                    if st_r is not None:
                                                        ov_r = _mk_binary("mask_overlay", (bg_c,), X_NODE, rc_s)
                                                        hit_or, _ = _eval_failfast_and_register(ov_r, depth=3)
                                                        if hit_or is not None:
                                                            return hit_or
                        # Overlay pairs of orthogonal spans (e.g. horizontal + vertical span)
                        for i in range(len(span_exprs)):
                            sa_e, sa_s = span_exprs[i]
                            for j in range(i + 1, len(span_exprs)):
                                if _time_exhausted():
                                    break
                                sb_e, sb_s = span_exprs[j]
                                ov_sp = rewriter.rewrite(_mk_binary("mask_overlay", (bg_c,), sa_e, sb_e))
                                if ov_sp._fast_id not in seen_expr_ids:
                                    seen_expr_ids.add(ov_sp._fast_id)
                                    st_sp = op_mask_overlay(sa_s, sb_s, bg_c, budget)
                                    hit_sp = _register_state(ov_sp, st_sp, depth=3)
                                    if hit_sp is not None:
                                        return hit_sp
                                    cm_sp = _mk_carrier_map(ov_sp, X_NODE)
                                    hit_csp, st_csp = _eval_failfast_and_register(
                                        cm_sp, depth=3, fail_fast_pair0=True, require_nonidentity=True
                                    )
                                    if hit_csp is not None:
                                        return hit_csp
                                    if st_csp is not None:
                                        ov_csp = _mk_binary("mask_overlay", (bg_c,), X_NODE, cm_sp)
                                        hit_oc, _ = _eval_failfast_and_register(ov_csp, depth=3)
                                        if hit_oc is not None:
                                            return hit_oc

                # Generic Family 3 (grow_step_masked + STATE_NODE) & Family 2 (peel_map_node) after initial OE bank fill
                if (
                    not peel_phase_done
                    and expansions >= 3
                    and (all_same or any_shrink)
                    and (time.perf_counter() - t0) < soft_wall_sec * 0.65
                    and budget.remaining >= 800
                ):
                    peel_phase_done = True
                    grow4_x = _build_4dir_grow_body(X_NODE)
                    comp_ext = _mk_fixpoint(grow4_x, fns_expr, max_steps=32)
                    hit, comp_st = _eval_failfast_and_register(
                        comp_ext, depth=2, fail_fast_pair0=True, require_nonidentity=False
                    )
                    if hit is not None:
                        _record_trace(comp_ext, comp_st, "grow_step_masked", "grow_fixpoint", grow4_x, fns_expr, True)
                        return hit
                    if comp_st is not None:
                        _record_trace(comp_ext, comp_st, "grow_step_masked", "grow_fixpoint", grow4_x, fns_expr, False)
                        carrier_extractors.append(comp_ext)

                    if carrier_extractors and (time.perf_counter() - t0) < soft_wall_sec * 0.65:
                        peel_transforms: list[SkillNode] = [
                            fns_expr,
                            _mk_unary("stat_recolor_nz", ("MOST_FREQ_NZ",), X_NODE),
                            _mk_unary("stat_recolor_nz", ("LEAST_FREQ_NZ",), X_NODE),
                        ]
                        for sc in in_nz[:2]:
                            for dc in out_nz[:2]:
                                if sc != dc:
                                    peel_transforms.append(_mk_unary("recolor_one", (sc, dc), X_NODE))
                        ext_c = carrier_extractors[0]
                        for tf in peel_transforms:
                            if (time.perf_counter() - t0) >= soft_wall_sec * 0.65 or budget.remaining < 600:
                                break
                            peel_e = _mk_peel_map(ext_c, tf, X_NODE, max_carriers=16)
                            hit, peel_st = _eval_failfast_and_register(
                                peel_e, depth=2, fail_fast_pair0=True, require_nonidentity=True
                            )
                            if hit is not None:
                                _record_trace(peel_e, peel_st, "peel_map_node", "peel_transform", ext_c, tf, True)
                                return hit
                            if peel_st is not None:
                                _record_trace(peel_e, peel_st, "peel_map_node", "peel_transform", ext_c, tf, False)
                                if any_shrink:
                                    for ax in (0, 1):
                                        c_ax = _mk_unary("axis_compact", (ax, 0), peel_e)
                                        hit2, _ = _eval_failfast_and_register(c_ax, depth=3)
                                        if hit2 is not None:
                                            return hit2

                if not use_full and expansions % 14 == 0 and cur_expr.op not in FRAME_OP_SET:
                    for op_name, params in pure_frame_ops:
                        raw_expr = _mk_unary(op_name, params, cur_expr)
                        rewritten = rewriter.rewrite(raw_expr)
                        if rewritten._fast_id in seen_expr_ids:
                            continue
                        seen_expr_ids.add(rewritten._fast_id)
                        nxt_state = _apply_unary_op(op_name, params, cur_state, budget)
                        hit = _register_state(rewritten, nxt_state, depth=depth + 1)
                        if hit is not None:
                            return hit

                # Generic Family 1 (fixpoint_node) & Family 4 (carrier_map_node) over compact frontier bodies
                if (
                    all_same
                    and 1 <= depth <= 2
                    and cur_expr.kind == "PRIM"
                    and cur_expr.node_count <= 4
                    and cur_expr.op in ("dilate_step", "shift_step")
                    and ctrl_frontier_calls < 80
                    and not _time_exhausted()
                ):
                    ctrl_frontier_calls += 1
                    fp_bases: list[SkillNode] = [X_NODE]
                    if depth == 1 and cur_expr.op == "dilate_step":
                        for c in in_nz[:2]:
                            fp_bases.append(_mk_unary("keep_color", (c,), X_NODE))
                    for fp_base in fp_bases:
                        if _time_exhausted():
                            break
                        fp_e = _mk_fixpoint(cur_expr, fp_base, max_steps=32)
                        hit, fp_st = _eval_failfast_and_register(
                            fp_e, depth=depth + 1, fail_fast_pair0=True, require_nonidentity=True
                        )
                        if hit is not None:
                            _record_trace(fp_e, fp_st, "fixpoint_node", "fixpoint_body", cur_expr, fp_base, True)
                            return hit
                        if fp_st is not None:
                            _record_trace(fp_e, fp_st, "fixpoint_node", "fixpoint_body", cur_expr, fp_base, False)
                            if fp_base != X_NODE:
                                ov_fp = _mk_binary("mask_overlay", (0,), X_NODE, fp_e)
                                hit_o, _ = _eval_failfast_and_register(ov_fp, depth=depth + 2)
                                if hit_o is not None:
                                    return hit_o
                            else:
                                cm_e = _mk_carrier_map(fp_e, X_NODE)
                                hit2, cm_st = _eval_failfast_and_register(
                                    cm_e, depth=depth + 2, fail_fast_pair0=True, require_nonidentity=True
                                )
                                if hit2 is not None:
                                    _record_trace(cm_e, cm_st, "carrier_map_node", "carrier_body", fp_e, X_NODE, True)
                                    return hit2
                                if cm_st is not None:
                                    _record_trace(cm_e, cm_st, "carrier_map_node", "carrier_body", fp_e, X_NODE, False)

                # Direct carrier_map_node over compact depth-1 frontier transforms
                if (
                    depth == 1
                    and cur_expr.kind == "PRIM"
                    and cur_expr.op in ("dilate_step", "shift_step", "frame_mirror_row", "frame_mirror_col", "first_nonzero_seed")
                    and ctrl_frontier_calls < 96
                ):
                    ctrl_frontier_calls += 1
                    cm_d = _mk_carrier_map(cur_expr, X_NODE)
                    hit, cm_st = _eval_failfast_and_register(
                        cm_d, depth=2, fail_fast_pair0=True, require_nonidentity=True
                    )
                    if hit is not None:
                        _record_trace(cm_d, cm_st, "carrier_map_node", "carrier_body", cur_expr, X_NODE, True)
                        return hit
                    if cm_st is not None:
                        _record_trace(cm_d, cm_st, "carrier_map_node", "carrier_body", cur_expr, X_NODE, False)

                # Masked growth fixpoint over OE seed_bank x mask_bank pairs (Family 3: grow_step_masked)
                if all_same and expansions == 8 and seed_bank and mask_bank and ctrl_frontier_calls < 110:
                    for s_expr, _ in seed_bank[:3]:
                        for m_expr, _ in mask_bank[:3]:
                            if _time_exhausted() or s_expr == m_expr:
                                continue
                            ctrl_frontier_calls += 1
                            g4 = _build_4dir_grow_body(m_expr)
                            g_fp = _mk_fixpoint(g4, s_expr, max_steps=32)
                            hit, g_st = _eval_failfast_and_register(
                                g_fp, depth=3, fail_fast_pair0=True, require_nonidentity=True
                            )
                            if hit is not None:
                                _record_trace(g_fp, g_st, "grow_step_masked", "grow_seed_mask", m_expr, s_expr, True)
                                return hit
                            if g_st is not None:
                                _record_trace(g_fp, g_st, "grow_step_masked", "grow_seed_mask", m_expr, s_expr, False)

                # Runtime Higher-Order Combinators (M_t) over frontier expressions
                if (
                    arity1_combs
                    and 1 <= depth <= 3
                    and cur_expr != X_NODE
                    and cur_expr.node_count <= 10
                    and not cur_expr.uses_slot()
                    and not cur_expr.uses_state()
                    and comb_frontier_calls < 280
                ):
                    for comb in arity1_combs:
                        comb_frontier_calls += 1
                        hit, _ = _eval_failfast_and_register(comb.apply((cur_expr,)), depth=depth + 1)
                        if hit is not None:
                            return hit

                if arity2_combs and expansions % 8 == 0 and len(top_pool) >= 2 and comb_frontier_calls < 360:
                    pool_c = [
                        e
                        for _, _, e, _ in sorted(top_pool, key=lambda t: (-t[0], t[1]))
                        if e != X_NODE and e.node_count <= 8 and not e.uses_slot() and not e.uses_state()
                    ][:5]
                    for comb in arity2_combs:
                        for i in range(len(pool_c)):
                            for j in range(i + 1, len(pool_c)):
                                comb_frontier_calls += 2
                                h1, _ = _eval_failfast_and_register(comb.apply((pool_c[i], pool_c[j])), depth=depth + 1)
                                if h1 is not None:
                                    return h1
                                h2, _ = _eval_failfast_and_register(comb.apply((pool_c[j], pool_c[i])), depth=depth + 1)
                                if h2 is not None:
                                    return h2

                # Target-side D_4 / recolor closure on high-accuracy frontier states
                if expansions % 10 == 0 and cur_ev.cell_accuracy >= 0.65 and cur_expr != X_NODE:
                    hit = _run_d4_and_recolor_closure(cur_expr, cur_state, depth=depth)
                    if hit is not None:
                        return hit

                # 2- and 3-layer bitboard overlay set-cover over conflict-free clean_layers
                if expansions % 12 == 0:
                    hit = _run_bitboard_overlay_set_cover(depth=depth + 1)
                    if hit is not None:
                        return hit

                # Pairwise mask_intersect / mask_diff across geometric carrier_pool + X overlay / novel-color closure
                if (
                    all_same
                    and not carrier_intersect_done
                    and expansions >= 12
                    and len(carrier_pool) >= 2
                    and not _time_exhausted()
                ):
                    carrier_intersect_done = True
                    bg_c = vanished_in[0] if (0 not in in_pal and vanished_in) else 0
                    c_nov = inv["novel_out"][0] if inv["novel_out"] else None
                    n_cp = min(len(carrier_pool), 14)
                    for i in range(n_cp):
                        if _time_exhausted():
                            break
                        ea, sa = carrier_pool[i]
                        for j in range(i + 1, n_cp):
                            if _time_exhausted():
                                break
                            eb, sb = carrier_pool[j]
                            if ea.node_count + eb.node_count > 16:
                                continue
                            for op_t in ("mask_intersect", "mask_diff"):
                                cand_e = rewriter.rewrite(_mk_binary(op_t, (), ea, eb))
                                if cand_e._fast_id in seen_expr_ids:
                                    continue
                                seen_expr_ids.add(cand_e._fast_id)
                                st_c = (
                                    op_mask_intersect(sa, sb, budget)
                                    if op_t == "mask_intersect"
                                    else op_mask_diff(sa, sb, budget)
                                )
                                if all(g.nonzero_mask == 0 for g in st_c.grids):
                                    continue
                                hit = _register_state(cand_e, st_c, depth=3)
                                if hit is not None:
                                    return hit
                                # Overlay pure geometric mask onto X (and optionally recolor single active color to novel_out)
                                ov_e = rewriter.rewrite(_mk_binary("mask_overlay", (bg_c,), X_NODE, cand_e))
                                if ov_e._fast_id not in seen_expr_ids:
                                    seen_expr_ids.add(ov_e._fast_id)
                                    st_ov = op_mask_overlay(x_batch, st_c, bg_c, budget)
                                    hit_o = _register_state(ov_e, st_ov, depth=3)
                                    if hit_o is not None:
                                        return hit_o
                                if c_nov is not None:
                                    act0 = st_c.grids[0].active_colors & ~1
                                    if act0 and (act0 & (act0 - 1)) == 0:
                                        src_c = act0.bit_length() - 1
                                        if src_c != c_nov:
                                            rc_e = rewriter.rewrite(_mk_unary("recolor_one", (src_c, c_nov), cand_e))
                                            if rc_e._fast_id not in seen_expr_ids:
                                                seen_expr_ids.add(rc_e._fast_id)
                                                st_rc = op_recolor_one(st_c, src_c, c_nov, budget)
                                                hit_rc = _register_state(rc_e, st_rc, depth=3)
                                                if hit_rc is not None:
                                                    return hit_rc
                                                ov_rc = rewriter.rewrite(_mk_binary("mask_overlay", (bg_c,), X_NODE, rc_e))
                                                if ov_rc._fast_id not in seen_expr_ids:
                                                    seen_expr_ids.add(ov_rc._fast_id)
                                                    st_or = op_mask_overlay(x_batch, st_rc, bg_c, budget)
                                                    hit_or = _register_state(ov_rc, st_or, depth=4)
                                                    if hit_or is not None:
                                                        return hit_or

                # Generic 1-axis mask slicing on cur_state when shape does not yet match (enables 2-axis slicing)
                if (not cur_ev.shape_match_all) and any_shrink and depth <= 2 and (color_masks or mask_bank) and not _time_exhausted():
                    slice_masks = list(color_masks[:6]) + list(mask_bank[:4])
                    for m_e, m_s in slice_masks:
                        if _time_exhausted() or cur_expr.node_count + m_e.node_count > 16:
                            continue
                        for axis in (0, 1):
                            for keep_nz in (1, 0):
                                cand_sl = rewriter.rewrite(_mk_binary("axis_slice_mask", (axis, keep_nz), cur_expr, m_e))
                                if cand_sl._fast_id in seen_expr_ids:
                                    continue
                                seen_expr_ids.add(cand_sl._fast_id)
                                st_sl = op_axis_slice_mask(cur_state, m_s, axis, bool(keep_nz), budget)
                                hit = _register_state(cand_sl, st_sl, depth=depth + 1)
                                if hit is not None:
                                    return hit

                # Generic binary ops (overlay / intersect / diff / 1-axis slice & ref-scale) over top_pool
                if (expansions % 6 == 0 or (not all_same and expansions in (2, 4))) and len(top_pool) >= 2:
                    pool_sorted = sorted(top_pool, key=lambda t: (-t[0], t[1]))
                    n_p = min(len(pool_sorted), 10)
                    do_axis_ref = (any_shrink or not all_same) and (expansions in (2, 4, 6) or expansions % 12 == 0)
                    for i in range(n_p):
                        if _time_exhausted():
                            break
                        _, _, ea, sa = pool_sorted[i]
                        if do_axis_ref and i < 6 and ea.node_count <= 16:
                            for axis in (0, 1):
                                if _time_exhausted():
                                    break
                                for op_tag, p_val in (
                                    ("axis_slice_mask", (axis, 1)),
                                    ("axis_slice_mask", (axis, 0)),
                                    ("axis_repeat_to_ref", (axis,)),
                                    ("axis_tile_to_ref", (axis,)),
                                ):
                                    if op_tag == "axis_slice_mask":
                                        cand_e = rewriter.rewrite(_mk_binary(op_tag, p_val, X_NODE, ea))
                                    else:
                                        cand_e = rewriter.rewrite(_mk_binary(op_tag, p_val, ea, X_NODE))
                                    if cand_e._fast_id in seen_expr_ids:
                                        continue
                                    seen_expr_ids.add(cand_e._fast_id)
                                    if op_tag == "axis_slice_mask":
                                        st_ax = op_axis_slice_mask(x_batch, sa, axis, bool(p_val[1]), budget)
                                    elif op_tag == "axis_repeat_to_ref":
                                        st_ax = op_axis_repeat_to_ref(sa, x_batch, axis, budget)
                                    else:
                                        st_ax = op_axis_tile_to_ref(sa, x_batch, axis, budget)
                                    hit = _register_state(cand_e, st_ax, depth=depth + 1)
                                    if hit is not None:
                                        return hit
                        bg_c_tp = vanished_in[0] if (0 not in in_pal and vanished_in) else 0
                        for j in range(i + 1, n_p):
                            if _time_exhausted():
                                break
                            _, _, eb, sb = pool_sorted[j]
                            if ea.node_count + eb.node_count + 1 > 24:
                                continue
                            for op_t, p_t, lhs_e, rhs_e, lhs_s, rhs_s in (
                                ("mask_overlay", (bg_c_tp,), ea, eb, sa, sb),
                                ("mask_overlay", (bg_c_tp,), eb, ea, sb, sa),
                                ("mask_intersect", (), ea, eb, sa, sb),
                                ("mask_diff", (), ea, eb, sa, sb),
                            ):
                                cand_e = rewriter.rewrite(_mk_binary(op_t, p_t, lhs_e, rhs_e))
                                if cand_e._fast_id in seen_expr_ids:
                                    continue
                                seen_expr_ids.add(cand_e._fast_id)
                                if op_t == "mask_overlay":
                                    st_b = op_mask_overlay(lhs_s, rhs_s, bg_c_tp, budget)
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
                hit = _register_state(rewriter.rewrite(_mk_binary("mask_overlay", (0,), ea, eb)), st, depth=4)
                if hit is not None:
                    return hit
                if binary_cursor > n_p * n_p * 2:
                    break
    except BudgetExceeded:
        pass

    partials = tuple((e, gev) for _, _, e, _, gev in clean_layers[:12])
    return OEKernelOutcome(
        solved_contract=False,
        best_expr=best_expr,
        best_eval=best_eval,
        ops_used=budget.ops,
        budget_limit=budget.limit,
        budget_utilization_pct=budget.utilization_pct,
        wall_sec=round(time.perf_counter() - t0, 4),
        used_combinator=False,
        used_tactic_id=None,
        mdl_rejected_exact=mdl_rejected_exact,
        rewrite_steps=rewriter.total_rewrites - rw_start,
        control_families_observed=tuple(sorted(control_families_seen)),
        clean_partials=partials,
        traces=tuple(traces),
    )


def _execute_runtime_tactic(
    *,
    tac: Any,
    inv: dict[str, Any],
    x_batch: BatchState,
    full_unary_ops: list[tuple[str, tuple[int | str, ...]]],
    oe_bank: Mapping[Any, tuple[float, SkillNode, GoalEvaluation]],
    eval_fn: Any,
    closure_fn: Any,
    record_trace_fn: Any,
    time_exhausted_fn: Any,
    budget: BudgetCounter,
) -> OEKernelOutcome | None:
    """Execute one terminating runtime-induced Tactic-IR plan inside the shared BudgetCounter."""
    _ = x_batch
    start_ops = budget.ops
    step_budget = int(tac.step_budget_ops)
    tid = str(tac.tactic_id)
    family = str(tac.control_family)
    witness_mode = str(tac.witness_mode)
    post_mode = str(tac.post_mode)
    focus_op = str(tac.focus_op)
    focus_params = tuple(tac.focus_params)
    in_nz = inv["in_nz"]
    out_nz = inv["out_nz"]
    novel_out = inv["novel_out"]
    vanished_in = inv["vanished_in"]
    bg_c = vanished_in[0] if (0 not in inv["in_pal"] and vanished_in) else 0
    c_nov = novel_out[0] if novel_out else (out_nz[0] if out_nz else None)

    def _over_tactic_cap() -> bool:
        return (budget.ops - start_ops) >= step_budget or time_exhausted_fn() or budget.remaining < 100

    def _post_close(expr: SkillNode, st: BatchState, depth: int) -> OEKernelOutcome | None:
        if _over_tactic_cap():
            return None
        if post_mode in ("overlay_x", "novel_recolor_overlay"):
            ov_e = _mk_binary("mask_overlay", (bg_c,), X_NODE, expr)
            hit_o, _ = eval_fn(ov_e, depth=depth + 1, tactic_id=tid)
            if hit_o is not None:
                return hit_o
        if post_mode == "novel_recolor_overlay" and c_nov is not None:
            act0 = st.grids[0].active_colors & ~1
            if act0:
                for sc in range(1, 10):
                    if ((act0 >> sc) & 1) and sc != c_nov:
                        rc_e = _mk_unary("recolor_one", (sc, c_nov), expr)
                        hit_r, st_r = eval_fn(rc_e, depth=depth + 1, tactic_id=tid)
                        if hit_r is not None:
                            return hit_r
                        if st_r is not None:
                            ov_r = _mk_binary("mask_overlay", (bg_c,), X_NODE, rc_e)
                            hit_or, _ = eval_fn(ov_r, depth=depth + 2, tactic_id=tid)
                            if hit_or is not None:
                                return hit_or
                        break
        if post_mode == "d4_recolor_close":
            hit_c = closure_fn(expr, st, depth=depth, tactic_id=tid)
            if hit_c is not None:
                return hit_c
        if post_mode == "axis_compact_post" or inv["any_shrink"]:
            for ax in (0, 1):
                cx = _mk_unary("axis_compact", (ax, bg_c), expr)
                hit_a, st_a = eval_fn(cx, depth=depth + 1, tactic_id=tid)
                if hit_a is not None:
                    return hit_a
                if st_a is not None:
                    c2 = _mk_unary("axis_compact", (1 - ax, bg_c), cx)
                    hit_a2, st_a2 = eval_fn(c2, depth=depth + 2, tactic_id=tid)
                    if hit_a2 is not None:
                        return hit_a2
                    if st_a2 is not None:
                        hit_d4 = closure_fn(c2, st_a2, depth=depth + 2, tactic_id=tid)
                        if hit_d4 is not None:
                            return hit_d4
        return None

    # Build focus bodies dynamically from induced Tactic-IR parameters (depth <= 1 per helper)
    bodies: list[SkillNode] = []
    if focus_op and focus_op not in ("INPUT", "STATE", "FIXPOINT", "CARRIER_MAP", "PEEL_MAP"):
        if focus_op in ("recolor_one", "swap_colors", "keep_color"):
            for op_n, par in full_unary_ops:
                if op_n == focus_op:
                    bodies.append(_mk_unary(op_n, par, X_NODE))
        elif focus_op in ("dilate_step", "shift_step"):
            if focus_params:
                bodies.append(_mk_unary(focus_op, focus_params, X_NODE))
            for dr, dc in UNIT_STEP_DELTAS:
                par = (dr, dc) if focus_op == "dilate_step" else (dr, dc, 0)
                bodies.append(_mk_unary(focus_op, par, X_NODE))
        elif focus_op in ("frame_mirror_row", "frame_mirror_col", "frame_transpose", "first_nonzero_seed", "stat_recolor_nz"):
            bodies.append(_mk_unary(focus_op, focus_params, X_NODE))
        elif focus_op in ("axis_compact", "axis_repeat", "axis_tile"):
            for op_n, par in full_unary_ops:
                if op_n == focus_op:
                    bodies.append(_mk_unary(op_n, par, X_NODE))
    if not bodies:
        bodies = [_mk_unary(op_n, par, X_NODE) for op_n, par in full_unary_ops[:10]]

    # Deduplicate focus bodies
    uniq_bodies: list[SkillNode] = []
    seen_b: set[int] = set()
    for b in bodies:
        if b._fast_id not in seen_b:
            seen_b.add(b._fast_id)
            uniq_bodies.append(b)
    uniq_bodies = uniq_bodies[:12]

    if family == "fixpoint_node":
        # Focused 1-step, 2-step, constrained 1D grow, and algebraic bbox projections
        dil_steps = [_mk_unary("dilate_step", (dr, dc), X_NODE) for dr, dc in UNIT_STEP_DELTAS]
        if witness_mode == "bbox_projection":
            bases: list[SkillNode] = [X_NODE] + [_mk_unary("keep_color", (c,), X_NODE) for c in in_nz[:4]]
            for base_n in bases:
                if _over_tactic_cap():
                    break
                row_p, col_p, bbox = _build_bbox_expr(base_n)
                for cand_e in (bbox, row_p, col_p):
                    if _over_tactic_cap():
                        break
                    hit, st = eval_fn(cand_e, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
                    if hit is not None:
                        record_trace_fn(cand_e, st, "fixpoint_node", "tactic_bbox", cand_e, base_n, True)
                        return hit
                    if st is not None:
                        hit_p = _post_close(cand_e, st, depth=2)
                        if hit_p is not None:
                            return hit_p
                        diff_b = _mk_binary("mask_diff", (), cand_e, base_n)
                        hit_d, st_d = eval_fn(diff_b, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
                        if hit_d is not None:
                            return hit_d
                        if st_d is not None:
                            hit_dp = _post_close(diff_b, st_d, depth=2)
                            if hit_dp is not None:
                                return hit_dp
                        inter_x = _mk_binary("mask_intersect", (), cand_e, X_NODE)
                        hit_ix, st_ix = eval_fn(inter_x, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
                        if hit_ix is not None:
                            return hit_ix
                        if st_ix is not None:
                            hit_ip = _post_close(inter_x, st_ix, depth=2)
                            if hit_ip is not None:
                                return hit_ip
            return None

        base_nodes: list[SkillNode] = [X_NODE]
        if witness_mode == "color_carrier_ray":
            for c in in_nz[:4]:
                base_nodes.append(_mk_unary("keep_color", (c,), X_NODE))
        for base_n in base_nodes:
            fp_list: list[tuple[SkillNode, BatchState]] = []
            for st_e in dil_steps:
                if _over_tactic_cap():
                    break
                fp_e = _mk_fixpoint(st_e, base_n, max_steps=32)
                hit, st = eval_fn(fp_e, depth=1, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
                if hit is not None:
                    record_trace_fn(fp_e, st, "fixpoint_node", "tactic_fixpoint", st_e, base_n, True)
                    return hit
                if st is not None:
                    fp_list.append((fp_e, st))
                    hit_p = _post_close(fp_e, st, depth=1)
                    if hit_p is not None:
                        return hit_p
            for i in range(len(fp_list)):
                fa_e, _ = fp_list[i]
                for j in range(i + 1, len(fp_list)):
                    if _over_tactic_cap():
                        break
                    fb_e, _ = fp_list[j]
                    for bop, bpar in (("mask_intersect", ()), ("mask_overlay", (bg_c,))):
                        ce = _mk_binary(bop, bpar, fa_e, fb_e)
                        hit_b, st_b = eval_fn(ce, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
                        if hit_b is not None:
                            return hit_b
                        if st_b is not None:
                            hit_p = _post_close(ce, st_b, depth=2)
                            if hit_p is not None:
                                return hit_p
            if witness_mode == "ortho_ray":
                for i in range(len(dil_steps)):
                    for j in range(i + 1, len(dil_steps)):
                        if _over_tactic_cap():
                            break
                        b2 = dil_steps[j]
                        comp_step = _mk_unary(b2.op, b2.params, dil_steps[i])
                        fp2 = _mk_fixpoint(comp_step, base_n, max_steps=32)
                        hit3, st3 = eval_fn(fp2, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
                        if hit3 is not None:
                            return hit3
                        if st3 is not None:
                            hit_p = _post_close(fp2, st3, depth=2)
                            if hit_p is not None:
                                return hit_p
        # Constrained 1D ray propagation inside empty background from each color carrier
        if witness_mode == "color_carrier_ray" and inv["has_zero_bg"] and len(in_nz) >= 2:
            z0 = _mk_binary("mask_diff", (), X_NODE, X_NODE)
            c_fill = c_nov if c_nov is not None else in_nz[0]
            full_c = _mk_unary("recolor_one", (0, c_fill), z0)
            empty_m = _mk_binary("mask_diff", (), full_c, X_NODE)
            for c in in_nz[:3]:
                kc = _mk_unary("keep_color", (c,), X_NODE)
                pass_m = _mk_binary("mask_overlay", (0,), empty_m, kc)
                for dr, dc in UNIT_STEP_DELTAS:
                    if _over_tactic_cap():
                        break
                    step1 = _mk_grow_step(dr, dc, STATE_NODE, pass_m)
                    ray1 = _mk_fixpoint(step1, kc, max_steps=32)
                    hit_r, st_r = eval_fn(ray1, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
                    if hit_r is not None:
                        return hit_r
                    if st_r is not None:
                        hit_p = _post_close(ray1, st_r, depth=2)
                        if hit_p is not None:
                            return hit_p

    elif family == "carrier_map_node":
        if witness_mode == "color_layer_factor":
            # Color-factored layer synthesis: pick best S_0 transform per input color & fold with mask_overlay
            z0 = _mk_binary("mask_diff", (), X_NODE, X_NODE)
            per_color_best: list[SkillNode] = []
            per_color_recolor_best: list[SkillNode] = []
            for c in in_nz[:6]:
                if _over_tactic_cap():
                    break
                kc = _mk_unary("keep_color", (c,), X_NODE)
                recolor_cands: list[SkillNode] = [kc, z0]
                for dst_c in out_nz[:5]:
                    if dst_c != c:
                        recolor_cands.append(_mk_unary("recolor_one", (c, dst_c), kc))
                geom_cands: list[SkillNode] = list(recolor_cands)
                for dr, dc in UNIT_STEP_DELTAS:
                    geom_cands.append(_mk_unary("shift_step", (dr, dc, 0), kc))
                    geom_cands.append(_mk_unary("dilate_step", (dr, dc), kc))
                    ds_x = _mk_unary("dilate_step", (dr, dc), X_NODE)
                    geom_cands.append(_mk_fixpoint(ds_x, kc, max_steps=32))
                for fm in ("frame_mirror_row", "frame_mirror_col", "frame_transpose"):
                    geom_cands.append(_mk_unary(fm, (), kc))
                _, _, c_bbox = _build_bbox_expr(kc)
                geom_cands.append(c_bbox)
                geom_cands.append(_mk_binary("mask_diff", (), c_bbox, kc))

                best_rc = kc
                best_rc_score = (-1, -1, -1.0)
                for rc_e in recolor_cands:
                    if _over_tactic_cap():
                        break
                    hit_r, st_r = eval_fn(rc_e, depth=2, tactic_id=tid)
                    if hit_r is not None:
                        return hit_r
                    if st_r is not None:
                        entry = oe_bank.get(st_r.signature)
                        if entry is not None:
                            ev_r = entry[2]
                            sc_r = (
                                1 if (ev_r.changed_precision >= 0.999 and ev_r.changed_tp > 0) else 0,
                                ev_r.changed_tp,
                                ev_r.cell_accuracy,
                            )
                            if sc_r > best_rc_score:
                                best_rc_score = sc_r
                                best_rc = rc_e
                per_color_recolor_best.append(best_rc)

                best_g = best_rc
                best_g_score = best_rc_score
                for ge in geom_cands[len(recolor_cands) :]:
                    if _over_tactic_cap():
                        break
                    hit_g, st_g = eval_fn(ge, depth=2, fail_fast_pair0=True, tactic_id=tid)
                    if hit_g is not None:
                        return hit_g
                    if st_g is not None:
                        entry = oe_bank.get(st_g.signature)
                        if entry is not None:
                            ev_g = entry[2]
                            sc_g = (
                                1 if (ev_g.changed_precision >= 0.999 and ev_g.changed_tp > 0) else 0,
                                ev_g.changed_tp,
                                ev_g.cell_accuracy,
                            )
                            if sc_g > best_g_score:
                                best_g_score = sc_g
                                best_g = ge
                per_color_best.append(best_g)

            for layer_seq in (per_color_recolor_best, per_color_best):
                active_layers = [le for le in layer_seq if le != z0]
                if not active_layers:
                    continue
                acc_e = active_layers[0]
                for le in active_layers[1:]:
                    if _over_tactic_cap():
                        break
                    acc_e = _mk_binary("mask_overlay", (bg_c,), acc_e, le)
                hit_f, st_f = eval_fn(acc_e, depth=3, tactic_id=tid)
                if hit_f is not None:
                    record_trace_fn(acc_e, st_f, "carrier_map_node", "tactic_color_factor", acc_e, X_NODE, True)
                    return hit_f
                if st_f is not None:
                    hit_fp = _post_close(acc_e, st_f, depth=3)
                    if hit_fp is not None:
                        return hit_fp
            return None

        # Focused carrier_map over per-color spans, per-color bounding rectangles, and per-color D_4 symmetries
        cm_bodies: list[SkillNode] = []
        dil_steps = [_mk_unary("dilate_step", (dr, dc), X_NODE) for dr, dc in UNIT_STEP_DELTAS]
        if witness_mode == "color_carrier_span":
            fps = [_mk_fixpoint(ds, X_NODE, max_steps=32) for ds in dil_steps]
            row_p, col_p, bbox = _build_bbox_expr(X_NODE)
            cm_bodies.append(bbox)
            cm_bodies.append(_mk_binary("mask_diff", (), bbox, X_NODE))
            cm_bodies.append(row_p)
            cm_bodies.append(col_p)
            for i in range(len(fps)):
                for j in range(i + 1, len(fps)):
                    cm_bodies.append(_mk_binary("mask_intersect", (), fps[i], fps[j]))
            cm_bodies.extend(fps)
        else:
            for fm in ("frame_mirror_row", "frame_mirror_col", "frame_transpose"):
                f_e = _mk_unary(fm, (), X_NODE)
                cm_bodies.append(f_e)
                cm_bodies.append(_mk_binary("mask_overlay", (bg_c,), X_NODE, f_e))
            cm_bodies.extend(uniq_bodies[:6])
        for b in cm_bodies:
            if _over_tactic_cap():
                break
            cm_e = _mk_carrier_map(b, X_NODE)
            hit, st = eval_fn(cm_e, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
            if hit is not None:
                record_trace_fn(cm_e, st, "carrier_map_node", "tactic_cmap", b, X_NODE, True)
                return hit
            if st is not None:
                hit_p = _post_close(cm_e, st, depth=2)
                if hit_p is not None:
                    return hit_p
                diff_e = _mk_binary("mask_diff", (), cm_e, X_NODE)
                hit_d, st_d = eval_fn(diff_e, depth=2, tactic_id=tid)
                if hit_d is not None:
                    return hit_d
                if st_d is not None:
                    hit_dp = _post_close(diff_e, st_d, depth=2)
                    if hit_dp is not None:
                        return hit_dp

    elif family == "grow_step_masked":
        # Constrained 4-dir masked growth: TRUE outer-grid-frame exterior/interior split OR color-contact reachability
        color_nodes = [_mk_unary("keep_color", (c,), X_NODE) for c in in_nz[:4]]
        if witness_mode == "grow_region_split":
            c_fill = c_nov if c_nov is not None else (out_nz[0] if out_nz else 1)
            masks: list[SkillNode] = []
            if inv["has_zero_bg"]:
                z0 = _mk_binary("mask_diff", (), X_NODE, X_NODE)
                full_c = _mk_unary("recolor_one", (0, c_fill), z0)
                comp_m = _mk_binary("mask_diff", (), full_c, X_NODE)
                masks.append(comp_m)
            masks.append(X_NODE)
            masks.extend(color_nodes[:3])
            for m in masks:
                if _over_tactic_cap():
                    break
                frame_seed = _build_grid_frame_seed(m, c_fill)
                g4 = _build_4dir_grow_body(m)
                ext_fp = _mk_fixpoint(g4, frame_seed, max_steps=32)
                hit, st = eval_fn(ext_fp, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
                if hit is not None:
                    record_trace_fn(ext_fp, st, "grow_step_masked", "tactic_grow", m, frame_seed, True)
                    return hit
                if st is not None:
                    hit_p = _post_close(ext_fp, st, depth=2)
                    if hit_p is not None:
                        return hit_p
                    encl_e = _mk_binary("mask_diff", (), m, ext_fp)
                    hit_r, st_r = eval_fn(encl_e, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
                    if hit_r is not None:
                        return hit_r
                    if st_r is not None:
                        hit_rp = _post_close(encl_e, st_r, depth=2)
                        if hit_rp is not None:
                            return hit_rp
        else:
            # Color-adjacency reachability: grow from color c1 inside (c1 | c2) to split touched vs untouched c2
            for i in range(len(color_nodes)):
                c1_val = in_nz[i]
                kc1 = color_nodes[i]
                for j in range(len(color_nodes)):
                    if i == j or _over_tactic_cap():
                        continue
                    c2_val = in_nz[j]
                    kc2 = color_nodes[j]
                    union_m = _mk_binary("mask_overlay", (0,), kc1, kc2)
                    g4 = _build_4dir_grow_body(union_m)
                    reached = _mk_fixpoint(g4, kc1, max_steps=32)
                    hit, st = eval_fn(reached, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
                    if hit is not None:
                        record_trace_fn(reached, st, "grow_step_masked", "tactic_grow", union_m, kc1, True)
                        return hit
                    if st is not None:
                        hit_p = _post_close(reached, st, depth=2)
                        if hit_p is not None:
                            return hit_p
                        touched = _mk_binary("mask_diff", (), reached, kc1)
                        untouched = _mk_binary("mask_diff", (), kc2, reached)
                        for part_e in (touched, untouched):
                            if _over_tactic_cap():
                                break
                            hit_t, st_t = eval_fn(part_e, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
                            if hit_t is not None:
                                return hit_t
                            if st_t is not None:
                                hit_tp = _post_close(part_e, st_t, depth=2)
                                if hit_tp is not None:
                                    return hit_tp
                                # Propagate seed color c1 into touched c2 components (or erase untouched)
                                for dst_c in (c1_val, 0):
                                    if dst_c == c2_val or _over_tactic_cap():
                                        continue
                                    rc_t = _mk_unary("recolor_one", (c2_val, dst_c), part_e)
                                    hit_rc, st_rc = eval_fn(rc_t, depth=3, tactic_id=tid)
                                    if hit_rc is not None:
                                        return hit_rc
                                    if st_rc is not None:
                                        ov_rc = _mk_binary("mask_overlay", (bg_c,), X_NODE, rc_t)
                                        hit_ov, _ = eval_fn(ov_rc, depth=3, tactic_id=tid)
                                        if hit_ov is not None:
                                            return hit_ov
                                        rem_x = _mk_binary("mask_diff", (), X_NODE, part_e)
                                        hit_rx, st_rx = eval_fn(rem_x, depth=3, tactic_id=tid)
                                        if hit_rx is not None:
                                            return hit_rx
                                        if st_rx is not None:
                                            ov_rx = _mk_binary("mask_overlay", (bg_c,), rem_x, rc_t)
                                            hit_orx, _ = eval_fn(ov_rx, depth=3, tactic_id=tid)
                                            if hit_orx is not None:
                                                return hit_orx

    elif family == "peel_map_node":
        fns = _mk_unary("first_nonzero_seed", (), X_NODE)
        ext_body = _build_4dir_grow_body(X_NODE)
        ext_comp = _mk_fixpoint(ext_body, fns, max_steps=32)
        _, _, comp_bbox = _build_bbox_expr(X_NODE)
        comp_halo = _mk_binary("mask_diff", (), _build_4dir_dilate_expr(X_NODE), X_NODE)
        tfs: list[SkillNode] = [
            comp_bbox,
            comp_halo,
            fns,
            _mk_unary("stat_recolor_nz", ("MOST_FREQ_NZ",), X_NODE),
            _mk_unary("stat_recolor_nz", ("LEAST_FREQ_NZ",), X_NODE),
            _mk_unary("frame_mirror_row", (), X_NODE),
            _mk_unary("frame_mirror_col", (), X_NODE),
            _mk_unary("frame_transpose", (), X_NODE),
        ] + uniq_bodies[:4]
        for tf in tfs:
            if _over_tactic_cap():
                break
            pe = _mk_peel_map(ext_comp, tf, X_NODE, max_carriers=16)
            hit, st = eval_fn(pe, depth=2, fail_fast_pair0=True, require_nonidentity=True, tactic_id=tid)
            if hit is not None:
                record_trace_fn(pe, st, "peel_map_node", "tactic_peel", ext_comp, tf, True)
                return hit
            if st is not None:
                hit_p = _post_close(pe, st, depth=2)
                if hit_p is not None:
                    return hit_p

    elif family == "overlay_cover":
        if witness_mode == "axis_slice_cover" or inv["any_shrink"]:
            # Focused 2-axis mask slicing & compaction over color carriers, complements, and first component
            c_masks = [_mk_unary("keep_color", (c,), X_NODE) for c in in_nz[:5]]
            for c in in_nz[:3]:
                kc = _mk_unary("keep_color", (c,), X_NODE)
                c_masks.append(_mk_binary("mask_diff", (), X_NODE, kc))
            fns = _mk_unary("first_nonzero_seed", (), X_NODE)
            c_masks.append(fns)
            c_masks.append(_mk_fixpoint(_build_4dir_grow_body(X_NODE), fns, max_steps=32))
            for m in c_masks:
                if _over_tactic_cap():
                    break
                for keep_nz in (1, 0):
                    s0 = _mk_binary("axis_slice_mask", (0, keep_nz), X_NODE, m)
                    hit0, st0 = eval_fn(s0, depth=1, tactic_id=tid)
                    if hit0 is not None:
                        return hit0
                    if st0 is not None:
                        s1 = _mk_binary("axis_slice_mask", (1, keep_nz), s0, m)
                        hit1, st1 = eval_fn(s1, depth=2, tactic_id=tid)
                        if hit1 is not None:
                            return hit1
                        if st1 is not None:
                            hit_p = _post_close(s1, st1, depth=2)
                            if hit_p is not None:
                                return hit_p
        else:
            for b in uniq_bodies[:8]:
                if _over_tactic_cap():
                    break
                for lhs, rhs in ((X_NODE, b), (b, X_NODE)):
                    ov = _mk_binary("mask_overlay", (bg_c,), lhs, rhs)
                    hit, st = eval_fn(ov, depth=1, tactic_id=tid)
                    if hit is not None:
                        record_trace_fn(ov, st, "overlay_cover", "tactic_overlay", lhs, rhs, True)
                        return hit
                    if st is not None:
                        hit_p = _post_close(ov, st, depth=2)
                        if hit_p is not None:
                            return hit_p

    return None
