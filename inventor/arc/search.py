"""Typed bottom-up ObservationalBank synthesis + multi-level operator expansion over Gen0 & ArcMacros."""

from __future__ import annotations

from dataclasses import dataclass
import random
from typing import Any

from inventor.arc.coalition import (
    ArcCoalitionArchive,
    ArcCoalitionEntry,
    TaskBaselineRef,
    build_coalition_entry,
    calibrate_arc_task_baseline,
)
from inventor.arc.fusion import FusionTelemetry, run_coalition_subgoal_fusion
from inventor.arc.grammar import (
    REGIME_SAME_SHAPE,
    REGIME_SCALE_UP,
    REGIME_SHRINK_CROP,
    REGIME_STRIDE_DOWN,
    REGIME_SWAP_AXES,
    ROLE_FIELD,
    ROLE_GRID,
    ROLE_MASK,
    ROLE_SCALAR,
    analyze_task_train_pairs,
    canonical_ast_key,
    expr_to_wire,
    format_expr_symbolic,
    infer_expr_role,
    safe_make_expr,
)
from inventor.arc.mdl_guard import (
    MDLGuardTelemetry,
    SelectedSubmission,
    select_and_evaluate_submissions,
)
from inventor.arc.ontology import ArcWorkshop
from judges.noga04_arc_judge import (
    AXIS_REORIENT_MODES,
    MAX_AST_NODES,
    REDUCE_STAT_MODES,
    SHIFT1_DIRECTIONS,
    ArcBudgetedVM,
    ArcExpr,
    ArcGrid,
    ArcTaskHandle,
    BudgetExceededError,
    call_macro,
    const_int,
    op_axis_reorient,
    op_coord_field,
    op_elem_minmax,
    op_eq,
    op_fiber_map,
    op_fixpoint,
    op_mask_logic,
    op_reduce_stat,
    op_resample_axis,
    op_shift1,
    op_slice_axis,
    op_where,
    var_fiber_mask,
    var_input,
    var_state,
)


@dataclass(slots=True)
class EvaluatedBankItem:
    expr: ArcExpr
    role: str
    p0_grid: ArcGrid
    full_outputs: tuple[ArcGrid, ...] | None
    p0_acc: float
    mdl_nodes: int


class ObservationalBank:
    """Deduplicates candidate expressions by algebraic key and paid `ArcBudgetedVM` outputs."""

    def __init__(
        self,
        handle: ArcTaskHandle,
        vm: ArcBudgetedVM,
        baseline: TaskBaselineRef,
        pair_order: tuple[int, ...],
        archive: ArcCoalitionArchive | None,
        *,
        stop_on_first_raw_win: bool = False,
    ) -> None:
        self.handle = handle
        self.vm = vm
        self.baseline = baseline
        self.pair_order = pair_order
        self.p0 = pair_order[0]
        self.archive = archive
        self.stop_on_first_raw_win = stop_on_first_raw_win

        self.ast_seen: set[Any] = set()
        self.p0_seen: dict[tuple[str, ArcGrid], int] = {}
        self.full_seen: dict[tuple[str, tuple[ArcGrid, ...]], int] = {}

        self.grids: list[EvaluatedBankItem] = []
        self.masks: list[EvaluatedBankItem] = []
        self.fields: list[EvaluatedBankItem] = []
        self.scalars: list[EvaluatedBankItem] = []
        self.predicates: list[tuple[ArcExpr, int]] = []
        self.train_winners: list[ArcCoalitionEntry] = []

        self.ast_dups_skipped = 0
        self.obs_dups_skipped = 0
        self._reserve_calls = 2 * len(handle.test_inputs) + 6

    def has_budget(self, needed: int = 1) -> bool:
        return self.vm.remaining_calls >= needed + self._reserve_calls

    def should_halt(self) -> bool:
        if not self.has_budget(1):
            return True
        if self.stop_on_first_raw_win and self.train_winners:
            return True
        for w in self.train_winners:
            if not w.origin_tag.startswith("fuse_mode_g"):
                return True
        return False

    def probe_candidate(
        self,
        expr: ArcExpr | None,
        *,
        role_hint: str | None = None,
        promote_full: bool = False,
        origin_tag: str = "search",
    ) -> EvaluatedBankItem | None:
        if expr is None or self.should_halt():
            return None
        if expr.node_count > MAX_AST_NODES:
            return None

        ckey = canonical_ast_key(expr)
        if ckey in self.ast_seen:
            self.ast_dups_skipped += 1
            return None
        self.ast_seen.add(ckey)

        if not self.has_budget(1):
            return None

        role = role_hint if role_hint is not None else infer_expr_role(expr)
        try:
            g0, ex0, acc0 = self.vm.probe_pair(expr, self.p0)
        except BudgetExceededError:
            return None

        if role == ROLE_MASK and not promote_full:
            n_cells = g0.height * g0.width
            pop = g0.nonzero_mask.bit_count()
            if pop == 0 or pop == n_cells:
                return None

        obs_key0 = (role, g0)
        prev_nodes = self.p0_seen.get(obs_key0)
        if (
            not promote_full
            and role == ROLE_GRID
            and prev_nodes is not None
            and prev_nodes <= expr.node_count
            and not ex0
        ):
            self.obs_dups_skipped += 1
            return None
        if prev_nodes is None or expr.node_count < prev_nodes:
            self.p0_seen[obs_key0] = expr.node_count

        target_p0 = self.handle.train_pairs[self.p0][1]
        want_full = promote_full or (role == ROLE_GRID and ex0)
        if not want_full and role == ROLE_GRID and g0.shape == target_p0.shape:
            b0_p0 = self.baseline.base_grids[self.p0]
            if b0_p0 is not None and b0_p0.shape == target_p0.shape:
                tp0 = 0
                fp0 = 0
                for pv, tv, bv in zip(g0.cells, target_p0.cells, b0_p0.cells):
                    if pv != bv:
                        if pv == tv:
                            tp0 += 1
                        else:
                            fp0 += 1
                if (tp0 >= 2 and fp0 == 0) or acc0 >= 0.72:
                    want_full = True
            elif acc0 >= 0.60:
                want_full = True

        full_outs: tuple[ArcGrid, ...] | None = None
        k = len(self.handle.train_pairs)
        if want_full and self.has_budget(max(0, k - 1)):
            by_idx: dict[int, ArcGrid] = {self.p0: g0}
            ok_all_eval = True
            for pk in self.pair_order[1:]:
                try:
                    gk, _, _ = self.vm.probe_pair(expr, pk)
                    by_idx[pk] = gk
                except BudgetExceededError:
                    ok_all_eval = False
                    break
            if ok_all_eval and len(by_idx) == k:
                full_outs = tuple(by_idx[i] for i in range(k))
                f_key = (role, full_outs)
                prev_f = self.full_seen.get(f_key)
                if prev_f is not None and prev_f <= expr.node_count and role != ROLE_GRID:
                    self.obs_dups_skipped += 1
                    return None
                self.full_seen[f_key] = expr.node_count

        item = EvaluatedBankItem(
            expr=expr,
            role=role,
            p0_grid=g0,
            full_outputs=full_outs,
            p0_acc=acc0,
            mdl_nodes=expr.node_count,
        )

        if role == ROLE_GRID:
            self.grids.append(item)
            if full_outs is not None:
                entry = build_coalition_entry(
                    expr, full_outs, self.handle, self.baseline, origin_tag=origin_tag
                )
                if self.archive is not None:
                    self.archive.insert(entry)
                if entry.train_passed:
                    self.train_winners.append(entry)
        elif role == ROLE_MASK:
            self.masks.append(item)
        elif role == ROLE_FIELD:
            self.fields.append(item)
        elif role == ROLE_SCALAR:
            self.scalars.append(item)

        return item

    def register_regime_predicate(self, pred_expr: ArcExpr | None) -> None:
        if pred_expr is None or self.should_halt():
            return
        k = len(self.handle.train_pairs)
        if not self.has_budget(k):
            return
        t_mask = 0
        try:
            for idx in range(k):
                g, _, _ = self.vm.probe_pair(pred_expr, idx)
                if g.nonzero_mask != 0 and all(v != 0 for v in g.cells):
                    t_mask |= 1 << idx
        except BudgetExceededError:
            return
        full_m = (1 << k) - 1
        if 0 < t_mask < full_m:
            if all(existing_m != t_mask for _, existing_m in self.predicates):
                self.predicates.append((pred_expr, t_mask))


def _screen_where_on_cached_p0(
    mask_grid: ArcGrid,
    fill_grid_or_val: ArcGrid | int,
    base_grid: ArcGrid,
    target_p0: ArcGrid,
) -> tuple[bool, int, int, float]:
    if base_grid.shape != target_p0.shape or mask_grid.shape != target_p0.shape:
        return False, 0, 999, 0.0
    m_bits = mask_grid.nonzero_mask
    if m_bits == 0:
        return False, 0, 999, 0.0

    bc = base_grid.cells
    tc = target_p0.cells
    n = len(tc)

    if isinstance(fill_grid_or_val, int):
        fv = fill_grid_or_val
        tp = 0
        fp = 0
        matches = 0
        for idx in range(n):
            pv = fv if ((m_bits >> idx) & 1) else bc[idx]
            if pv == tc[idx]:
                matches += 1
            if pv != bc[idx]:
                if pv == tc[idx]:
                    tp += 1
                else:
                    fp += 1
        return (matches == n), tp, fp, matches / n

    fg = fill_grid_or_val
    if fg.shape == (1, 1):
        return _screen_where_on_cached_p0(mask_grid, fg.cells[0], base_grid, target_p0)
    if fg.shape != target_p0.shape:
        return False, 0, 999, 0.0
    fc = fg.cells
    tp = 0
    fp = 0
    matches = 0
    for idx in range(n):
        pv = fc[idx] if ((m_bits >> idx) & 1) else bc[idx]
        if pv == tc[idx]:
            matches += 1
        if pv != bc[idx]:
            if pv == tc[idx]:
                tp += 1
            else:
                fp += 1
    return (matches == n), tp, fp, matches / n


def _build_4conn_cc_expr(mask_expr: ArcExpr) -> ArcExpr | None:
    s = var_state()
    u = safe_make_expr(op_shift1, s, "UP", 0)
    d = safe_make_expr(op_shift1, s, "DOWN", 0)
    le = safe_make_expr(op_shift1, s, "LEFT", 0)
    ri = safe_make_expr(op_shift1, s, "RIGHT", 0)
    if u is None or d is None or le is None or ri is None:
        return None
    ud = safe_make_expr(op_elem_minmax, "MAX", u, d)
    lr = safe_make_expr(op_elem_minmax, "MAX", le, ri)
    nbr = safe_make_expr(op_elem_minmax, "MAX", ud, lr) if (ud and lr) else None
    mx = safe_make_expr(op_elem_minmax, "MAX", s, nbr) if nbr else None
    step = safe_make_expr(op_where, mask_expr, mx, 0) if mx else None
    lin = safe_make_expr(op_coord_field, mask_expr, "LINEAR_ID_PLUS_1")
    init = safe_make_expr(op_where, mask_expr, lin, 0) if lin else None
    if step is None or init is None:
        return None
    return safe_make_expr(op_fixpoint, step, init)


def _build_1x1_crop_expr(grid_expr: ArcExpr) -> ArcExpr | None:
    tl = safe_make_expr(op_eq, safe_make_expr(op_coord_field, grid_expr, "LINEAR_ID_PLUS_1"), 1)
    s0 = safe_make_expr(op_slice_axis, grid_expr, tl, 0, True) if tl else None
    return safe_make_expr(op_slice_axis, s0, tl, 1, True) if (s0 and tl) else None


def _build_axis_flood_expr(seed_mask: ArcExpr, axis: int) -> ArcExpr | None:
    s = var_state()
    d1, d2 = ("LEFT", "RIGHT") if axis == 1 else ("UP", "DOWN")
    s1 = safe_make_expr(op_shift1, s, d1, 0)
    s2 = safe_make_expr(op_shift1, s, d2, 0)
    both = safe_make_expr(op_mask_logic, "OR", s1, s2) if (s1 and s2) else None
    step = safe_make_expr(op_mask_logic, "OR", s, both) if both else None
    return safe_make_expr(op_fixpoint, step, seed_mask) if step else None


def _build_spur_se_expr(g_e: ArcExpr, bg_c: int) -> ArcExpr | None:
    nz_e = safe_make_expr(op_mask_logic, "NOT", safe_make_expr(op_eq, g_e, bg_c))
    if nz_e is None:
        return None
    ho = safe_make_expr(
        op_mask_logic,
        "OR",
        safe_make_expr(
            op_mask_logic,
            "OR",
            safe_make_expr(op_shift1, nz_e, "UP", 0),
            safe_make_expr(op_shift1, nz_e, "DOWN", 0),
        ),
        safe_make_expr(
            op_mask_logic,
            "OR",
            safe_make_expr(op_shift1, nz_e, "LEFT", 0),
            safe_make_expr(op_shift1, nz_e, "RIGHT", 0),
        ),
    )
    ul = safe_make_expr(op_shift1, safe_make_expr(op_shift1, nz_e, "DOWN", 0), "RIGHT", 0)
    spur = (
        safe_make_expr(op_mask_logic, "AND", safe_make_expr(op_mask_logic, "ANDNOT", nz_e, ho), ul)
        if (ho and ul)
        else None
    )
    ray = (
        safe_make_expr(
            op_fixpoint,
            safe_make_expr(
                op_mask_logic,
                "OR",
                var_state(),
                safe_make_expr(op_shift1, safe_make_expr(op_shift1, var_state(), "DOWN", 0), "RIGHT", 0),
            ),
            spur,
        )
        if spur
        else None
    )
    fg_c = safe_make_expr(op_reduce_stat, g_e, nz_e, "MAX_VAL")
    return safe_make_expr(op_where, ray, fg_c, g_e) if (ray and fg_c) else None


def _build_stack_2x_expr(first_g: ArcExpr, second_g: ArcExpr, axis: int) -> ArcExpr | None:
    coord_mode = "ROW" if axis == 0 else "COL"
    tiled_a = safe_make_expr(op_resample_axis, first_g, axis, 2, "TILE_AXIS")
    tiled_b = safe_make_expr(op_resample_axis, second_g, axis, 2, "TILE_AXIS")
    max_idx = safe_make_expr(
        op_resample_axis,
        safe_make_expr(op_reduce_stat, safe_make_expr(op_coord_field, first_g, coord_mode), None, "MAX_VAL"),
        axis,
        2,
        "TILE_AXIS",
    )
    cur_idx = safe_make_expr(op_coord_field, tiled_a, coord_mode) if tiled_a else None
    is_first_half = (
        safe_make_expr(op_eq, safe_make_expr(op_elem_minmax, "MIN", cur_idx, max_idx), cur_idx)
        if (cur_idx and max_idx)
        else None
    )
    if is_first_half is None or tiled_a is None or tiled_b is None:
        return None
    return safe_make_expr(op_where, is_first_half, tiled_a, tiled_b)


def solve_arc_task(
    handle: ArcTaskHandle,
    vm: ArcBudgetedVM,
    workshop: ArcWorkshop,
    rng: random.Random,
) -> dict[str, Any]:
    """Solve one ARC task strictly within `vm` budget via multi-level operator expansion & CSD fusion."""
    cfg = workshop.config
    profile = analyze_task_train_pairs(handle)
    pair_order = (
        workshop.meta_policy.choose_pair_order(handle)
        if cfg.enable_meta_policy
        else tuple(range(len(handle.train_pairs)))
    )

    baseline = calibrate_arc_task_baseline(handle, vm)
    archive = ArcCoalitionArchive(max_niches=72) if cfg.enable_coalition_fusion else None
    fusion_tel = FusionTelemetry()
    mdl_tel = MDLGuardTelemetry()

    bank = ObservationalBank(
        handle,
        vm,
        baseline,
        pair_order,
        archive,
        stop_on_first_raw_win=not cfg.enable_causal_mdl_guard,
    )

    x_in = var_input()
    bg_c = profile.bg_color
    target_p0 = handle.train_pairs[bank.p0][1]

    fill_colors: list[int] = list(profile.novel_out_colors)
    for oc in profile.out_colors:
        if oc not in fill_colors:
            fill_colors.append(oc)
    fill_colors = fill_colors[:7]

    # Collect clean structural Gen0 seeds discovered during this task for Phase I ontology compilation
    structural_seeds: list[ArcExpr] = []

    # ------------------------------------------------------------------
    # Wave 0: Base grids, pixelwise color map, atomic masks & regime predicates
    # ------------------------------------------------------------------
    base_item_x = bank.probe_candidate(x_in, role_hint=ROLE_GRID, promote_full=True)
    bg_stat_expr = op_reduce_stat(x_in, None, "MOST_FREQ")
    base_item_bg = bank.probe_candidate(bg_stat_expr, role_hint=ROLE_GRID, promote_full=True)
    zero_base_expr = op_where(op_eq(x_in, x_in), bg_c, bg_c)
    base_item_zero = bank.probe_candidate(
        zero_base_expr, role_hint=ROLE_GRID, promote_full=(profile.regime == REGIME_SAME_SHAPE)
    )
    novel_canvas_items: list[EvaluatedBankItem] = []
    if profile.regime == REGIME_SAME_SHAPE:
        for nc in profile.novel_out_colors[:3]:
            nc_it = bank.probe_candidate(
                safe_make_expr(op_where, op_eq(x_in, x_in), nc, nc),
                role_hint=ROLE_GRID,
                promote_full=True,
            )
            if nc_it is not None:
                novel_canvas_items.append(nc_it)

    if profile.color_map_table is not None and not bank.should_halt():
        acc_cm: ArcExpr | None = x_in
        for ci, co in profile.color_map_table:
            if acc_cm is not None:
                acc_cm = safe_make_expr(op_where, safe_make_expr(op_eq, x_in, ci), co, acc_cm)
        bank.probe_candidate(acc_cm, role_hint=ROLE_GRID, promote_full=True)

    is_bg_expr = op_eq(x_in, bg_c)
    fg_mask_expr = op_mask_logic("NOT", is_bg_expr)
    bank.probe_candidate(is_bg_expr, role_hint=ROLE_MASK, promote_full=True)
    bank.probe_candidate(fg_mask_expr, role_hint=ROLE_MASK, promote_full=True)
    for ic in profile.in_colors[:7]:
        if ic != bg_c:
            bank.probe_candidate(op_eq(x_in, ic), role_hint=ROLE_MASK, promote_full=True)

    for smode in ("LEAST_FREQ", "MOST_FREQ", "MAX_VAL", "MIN_VAL"):
        st_all = safe_make_expr(op_reduce_stat, x_in, None, smode)
        st_fg = safe_make_expr(op_reduce_stat, x_in, fg_mask_expr, smode)
        if st_all is not None:
            bank.probe_candidate(st_all, role_hint=ROLE_SCALAR)
            bank.probe_candidate(safe_make_expr(op_eq, x_in, st_all), role_hint=ROLE_MASK)
        if st_fg is not None:
            bank.probe_candidate(st_fg, role_hint=ROLE_SCALAR)
            bank.probe_candidate(safe_make_expr(op_eq, x_in, st_fg), role_hint=ROLE_MASK)

    # Rich 1x1 scalar global predicates for Mode G regime partitioning (broadcasts cleanly to ANY output shape!)
    if cfg.enable_coalition_fusion and len(handle.train_pairs) >= 2 and not bank.should_halt():
        r_max_1 = _build_1x1_crop_expr(op_reduce_stat(op_coord_field(x_in, "ROW"), None, "MAX_VAL"))
        c_max_1 = _build_1x1_crop_expr(op_reduce_stat(op_coord_field(x_in, "COL"), None, "MAX_VAL"))
        for inp_k, _ in handle.train_pairs[:4]:
            if r_max_1 is not None:
                bank.register_regime_predicate(safe_make_expr(op_eq, r_max_1, inp_k.height - 1))
            if c_max_1 is not None:
                bank.register_regime_predicate(safe_make_expr(op_eq, c_max_1, inp_k.width - 1))
        for ic in profile.in_colors[:4]:
            ic_m = op_eq(x_in, ic)
            has_c_1 = _build_1x1_crop_expr(op_reduce_stat(ic_m, None, "MAX_VAL"))
            if has_c_1 is not None:
                bank.register_regime_predicate(safe_make_expr(op_eq, has_c_1, 1))
            if ic != bg_c:
                ic_mod_1 = _build_1x1_crop_expr(op_reduce_stat(ic_m, ic_m, "COUNT_NONZERO_MOD10"))
                if ic_mod_1 is not None:
                    for cm_v in {sum(1 for v in inp.cells if v == ic) % 10 for inp, _ in handle.train_pairs}:
                        bank.register_regime_predicate(safe_make_expr(op_eq, ic_mod_1, cm_v))
        nz_mod_1 = _build_1x1_crop_expr(op_reduce_stat(fg_mask_expr, fg_mask_expr, "COUNT_NONZERO_MOD10"))
        if nz_mod_1 is not None:
            for mval in {sum(1 for v in inp.cells if v != bg_c) % 10 for inp, _ in handle.train_pairs}:
                bank.register_regime_predicate(safe_make_expr(op_eq, nz_mod_1, mval))
        tl_pix_1 = _build_1x1_crop_expr(x_in)
        if tl_pix_1 is not None:
            for tl_v in {inp.cells[0] for inp, _ in handle.train_pairs}:
                bank.register_regime_predicate(safe_make_expr(op_eq, tl_pix_1, tl_v))

    # ------------------------------------------------------------------
    # Wave 1: 1-Step Active Compiled Ontology Macros (Gen2 prioritized, then Gen1)
    # ------------------------------------------------------------------
    macro_grid_outputs: list[EvaluatedBankItem] = []
    macro_field_outputs: list[EvaluatedBankItem] = []

    if cfg.enable_ontology and workshop.macros and not bank.should_halt():
        ordered_macros = sorted(
            workshop.macros,
            key=lambda m: (
                m.generation,
                workshop.meta_policy.weight_for(
                    profile.regime, "macros_gen2" if m.generation == 2 else "macros_gen1"
                ),
                workshop.macro_meta[m.name].mdl_gain_score if m.name in workshop.macro_meta else 1.0,
            ),
            reverse=True,
        )
        seed_masks: list[ArcExpr] = [is_bg_expr, fg_mask_expr]
        for mit_s in bank.masks[:6]:
            if mit_s.expr not in seed_masks:
                seed_masks.append(mit_s.expr)

        for mac in ordered_macros:
            if bank.should_halt():
                break
            m_meta = workshop.macro_meta.get(mac.name)
            arg_roles = m_meta.arg_roles if m_meta is not None else (ROLE_GRID,) * mac.arity
            ret_role = m_meta.return_role if m_meta is not None else infer_expr_role(mac.body_expr)

            if mac.arity == 1:
                r0 = arg_roles[0]
                if r0 == ROLE_GRID:
                    m_call = safe_make_expr(call_macro, mac, x_in)
                    it = bank.probe_candidate(
                        m_call,
                        role_hint=ret_role,
                        promote_full=(ret_role == ROLE_GRID),
                        origin_tag=f"macro_g{mac.generation}",
                    )
                    if it is not None and ret_role == ROLE_GRID:
                        macro_grid_outputs.append(it)
                    elif it is not None and ret_role == ROLE_MASK and m_call is not None:
                        bank.probe_candidate(
                            safe_make_expr(op_mask_logic, "ANDNOT", is_bg_expr, m_call),
                            role_hint=ROLE_MASK,
                        )
                elif r0 == ROLE_MASK:
                    for sm in seed_masks[:5]:
                        m_call = safe_make_expr(call_macro, mac, sm)
                        it = bank.probe_candidate(
                            m_call,
                            role_hint=ret_role,
                            promote_full=False,
                            origin_tag=f"macro_g{mac.generation}",
                        )
                        if it is not None and ret_role == ROLE_FIELD:
                            macro_field_outputs.append(it)
                        elif it is not None and ret_role == ROLE_MASK and m_call is not None:
                            # Register background-complement mask (e.g., enclosed holes vs exterior flood!)
                            bank.probe_candidate(
                                safe_make_expr(op_mask_logic, "ANDNOT", sm, m_call),
                                role_hint=ROLE_MASK,
                            )
            elif mac.arity == 2:
                if arg_roles == (ROLE_GRID, "COLOR_CONST"):
                    cand_cols = list(dict.fromkeys(list(fill_colors[:4]) + list(profile.in_colors[:3])))[:5]
                    for col_c in cand_cols:
                        if col_c == bg_c and len(cand_cols) > 1:
                            continue
                        it = bank.probe_candidate(
                            safe_make_expr(call_macro, mac, x_in, col_c),
                            role_hint=ret_role,
                            promote_full=(ret_role == ROLE_GRID),
                            origin_tag=f"macro_g{mac.generation}",
                        )
                        if it is not None and ret_role == ROLE_GRID:
                            macro_grid_outputs.append(it)
                elif arg_roles == (ROLE_MASK, ROLE_GRID):
                    for sm in seed_masks[:3]:
                        it = bank.probe_candidate(
                            safe_make_expr(call_macro, mac, sm, x_in),
                            role_hint=ret_role,
                            promote_full=(ret_role == ROLE_GRID),
                            origin_tag=f"macro_g{mac.generation}",
                        )
                        if it is not None and ret_role == ROLE_GRID:
                            macro_grid_outputs.append(it)
                elif arg_roles == (ROLE_GRID, ROLE_MASK):
                    for sm in seed_masks[:3]:
                        it = bank.probe_candidate(
                            safe_make_expr(call_macro, mac, x_in, sm),
                            role_hint=ret_role,
                            promote_full=(ret_role == ROLE_GRID),
                            origin_tag=f"macro_g{mac.generation}",
                        )
                        if it is not None and ret_role == ROLE_GRID:
                            macro_grid_outputs.append(it)

        # Light 1-op Gen0 projections on top of 1-step macro outputs (no quadratic macro chains!)
        for mit in macro_grid_outputs[:10]:
            if bank.should_halt():
                break
            if profile.regime == REGIME_SAME_SHAPE and mit.p0_grid.shape == target_p0.shape:
                bank.probe_candidate(
                    safe_make_expr(op_where, is_bg_expr, mit.expr, x_in),
                    role_hint=ROLE_GRID,
                )
                bank.probe_candidate(
                    safe_make_expr(op_elem_minmax, "MAX", x_in, mit.expr),
                    role_hint=ROLE_GRID,
                )
            elif profile.regime in (REGIME_SHRINK_CROP, REGIME_SWAP_AXES):
                for rmode in AXIS_REORIENT_MODES:
                    bank.probe_candidate(
                        safe_make_expr(op_axis_reorient, mit.expr, rmode),
                        role_hint=ROLE_GRID,
                    )

        for fit in macro_field_outputs[:4]:
            if bank.should_halt():
                break
            fk = var_fiber_mask()
            for rstat_mode in ("MOST_FREQ", "LEAST_FREQ"):
                st_f = safe_make_expr(
                    op_reduce_stat,
                    x_in,
                    safe_make_expr(op_mask_logic, "AND", fk, fg_mask_expr),
                    rstat_mode,
                )
                if st_f is not None:
                    bank.probe_candidate(
                        safe_make_expr(op_fiber_map, fit.expr, 0, st_f, "MASKED_WRITE"),
                        role_hint=ROLE_GRID,
                        promote_full=True,
                    )
            cnt_f = safe_make_expr(op_reduce_stat, fk, fk, "COUNT_NONZERO_MOD10")
            if cnt_f is not None:
                for fc in fill_colors[:2]:
                    if fc != bg_c:
                        b_sz1 = safe_make_expr(op_where, safe_make_expr(op_eq, cnt_f, 1), fc, x_in)
                        if b_sz1 is not None:
                            bank.probe_candidate(
                                safe_make_expr(op_fiber_map, fit.expr, x_in, b_sz1, "MASKED_WRITE"),
                                role_hint=ROLE_GRID,
                            )
                # Component size field via compiled CC macro (select largest / smallest / outlier-size object!)
                sz_field = safe_make_expr(op_fiber_map, fit.expr, 0, cnt_f, "MASKED_WRITE")
                sz_nz = safe_make_expr(op_mask_logic, "NOT", safe_make_expr(op_eq, sz_field, 0)) if sz_field else None
                if sz_field is not None and sz_nz is not None and not bank.should_halt():
                    for sz_stat in ("MAX_VAL", "MIN_VAL", "LEAST_FREQ"):
                        tgt_sz = safe_make_expr(op_reduce_stat, sz_field, sz_nz, sz_stat)
                        sel_m = (
                            safe_make_expr(op_mask_logic, "AND", sz_nz, safe_make_expr(op_eq, sz_field, tgt_sz))
                            if tgt_sz
                            else None
                        )
                        if sel_m is None:
                            continue
                        bank.probe_candidate(sel_m, role_hint=ROLE_MASK)
                        if profile.regime == REGIME_SAME_SHAPE:
                            bank.probe_candidate(
                                safe_make_expr(op_where, sel_m, x_in, bg_c),
                                role_hint=ROLE_GRID,
                            )
                        elif profile.regime == REGIME_SHRINK_CROP:
                            sl0 = safe_make_expr(op_slice_axis, x_in, sel_m, 0, True)
                            sl01 = (
                                safe_make_expr(
                                    op_slice_axis,
                                    sl0,
                                    safe_make_expr(op_slice_axis, sel_m, sel_m, 0, True),
                                    1,
                                    True,
                                )
                                if sl0
                                else None
                            )
                            bank.probe_candidate(sl01, role_hint=ROLE_GRID, promote_full=True)

    # ------------------------------------------------------------------
    # Wave 2: Elementary Gen0 Level-1 & Level-2 Operators (Parity Baseline + Seed Harvest)
    # ------------------------------------------------------------------
    base_p0_acc = base_item_x.p0_acc if base_item_x is not None else 0.0

    def _run_family_reorient() -> None:
        p0_in = handle.train_pairs[bank.p0][0]
        is_square_p0 = p0_in.height == p0_in.width
        for mode1 in AXIS_REORIENT_MODES:
            e1 = safe_make_expr(op_axis_reorient, x_in, mode1)
            bank.probe_candidate(e1, role_hint=ROLE_GRID)
            for mode2 in AXIS_REORIENT_MODES:
                if mode1 == mode2:
                    continue
                e2 = safe_make_expr(op_axis_reorient, e1, mode2) if e1 else None
                if e2 is not None:
                    it2 = bank.probe_candidate(e2, role_hint=ROLE_GRID)
                    if it2 is not None and it2.p0_grid.shape == target_p0.shape:
                        if is_square_p0 or profile.regime == REGIME_SWAP_AXES or it2.p0_acc > base_p0_acc:
                            structural_seeds.append(e2)
                        if profile.regime == REGIME_SAME_SHAPE:
                            bank.probe_candidate(
                                safe_make_expr(op_where, is_bg_expr, e2, x_in),
                                role_hint=ROLE_GRID,
                            )
                            bank.probe_candidate(
                                safe_make_expr(op_elem_minmax, "MAX", x_in, e2),
                                role_hint=ROLE_GRID,
                            )

    def _run_family_slice_crop() -> None:
        slice_masks = [it.expr for it in bank.masks[:7]]
        ax0_slices: list[ArcExpr] = []
        for sm in slice_masks:
            if bank.should_halt():
                break
            for keep in (True, False):
                s0 = safe_make_expr(op_slice_axis, x_in, sm, 0, keep)
                if s0 is not None:
                    bank.probe_candidate(s0, role_hint=ROLE_GRID)
                    ax0_slices.append(s0)
                s1 = safe_make_expr(op_slice_axis, x_in, sm, 1, keep)
                bank.probe_candidate(s1, role_hint=ROLE_GRID)

        # 2-step foreground slice
        s_fg0 = safe_make_expr(op_slice_axis, x_in, fg_mask_expr, 0, True)
        nz1 = safe_make_expr(op_mask_logic, "NOT", safe_make_expr(op_eq, s_fg0, bg_c)) if s_fg0 else None
        s_fg01 = safe_make_expr(op_slice_axis, s_fg0, nz1, 1, True) if (s_fg0 and nz1) else None
        if s_fg01 is not None:
            it_fg = bank.probe_candidate(s_fg01, role_hint=ROLE_GRID)
            if it_fg is not None and it_fg.p0_grid.shape == target_p0.shape:
                structural_seeds.append(s_fg01)

        # 2-step color-projected bounding rectangle slice via axis floods
        if profile.regime == REGIME_SHRINK_CROP:
            for ic in profile.in_colors[:3]:
                if ic == bg_c or bank.should_halt():
                    continue
                cm_ic = op_eq(x_in, ic)
                fr_ic = _build_axis_flood_expr(cm_ic, 1)
                fc_ic = _build_axis_flood_expr(cm_ic, 0)
                sl_r = safe_make_expr(op_slice_axis, x_in, fr_ic, 0, True) if fr_ic else None
                sl_rc = safe_make_expr(op_slice_axis, sl_r, fc_ic, 1, True) if (sl_r and fc_ic) else None
                bank.probe_candidate(sl_rc, role_hint=ROLE_GRID)

        for s0_e in ax0_slices[:4]:
            if bank.should_halt():
                break
            nz_s = safe_make_expr(op_mask_logic, "NOT", safe_make_expr(op_eq, s0_e, bg_c))
            if nz_s is not None:
                bank.probe_candidate(safe_make_expr(op_slice_axis, s0_e, nz_s, 1, True), role_hint=ROLE_GRID)

        # Separator half-plane splitting & separator-line deletion
        for c_sep in profile.separator_colors[:2]:
            if bank.should_halt():
                break
            sep_m = safe_make_expr(op_eq, x_in, c_sep)
            if sep_m is None:
                continue
            if c_sep != bg_c and profile.regime == REGIME_SHRINK_CROP:
                del0 = safe_make_expr(op_slice_axis, x_in, sep_m, 0, False)
                del01 = (
                    safe_make_expr(op_slice_axis, del0, safe_make_expr(op_eq, del0, c_sep), 1, False)
                    if del0
                    else None
                )
                bank.probe_candidate(del01, role_hint=ROLE_GRID)

            for prop_dir, slice_ax in (("RIGHT", 1), ("DOWN", 0)):
                ge_m = safe_make_expr(
                    op_fixpoint,
                    safe_make_expr(
                        op_mask_logic,
                        "OR",
                        var_state(),
                        safe_make_expr(op_shift1, var_state(), prop_dir, 0),
                    ),
                    sep_m,
                )
                if ge_m is None:
                    continue
                side_a_m = safe_make_expr(op_mask_logic, "NOT", ge_m)
                side_b_m = safe_make_expr(op_mask_logic, "ANDNOT", ge_m, sep_m)
                pa = safe_make_expr(op_slice_axis, x_in, side_a_m, slice_ax, True) if side_a_m else None
                pb = safe_make_expr(op_slice_axis, x_in, side_b_m, slice_ax, True) if side_b_m else None
                if pa is None or pb is None:
                    continue
                ita = bank.probe_candidate(pa, role_hint=ROLE_GRID)
                itb = bank.probe_candidate(pb, role_hint=ROLE_GRID)
                if ita is None or itb is None or ita.p0_grid.shape != target_p0.shape or itb.p0_grid.shape != target_p0.shape:
                    continue
                bank.probe_candidate(
                    safe_make_expr(op_where, safe_make_expr(op_eq, pa, bg_c), pb, pa),
                    role_hint=ROLE_GRID,
                )
                nza = safe_make_expr(op_mask_logic, "NOT", safe_make_expr(op_eq, pa, bg_c))
                nzb = safe_make_expr(op_mask_logic, "NOT", safe_make_expr(op_eq, pb, bg_c))
                za = safe_make_expr(op_eq, pa, bg_c)
                zb = safe_make_expr(op_eq, pb, bg_c)
                for bmask in (
                    safe_make_expr(op_mask_logic, "AND", nza, nzb) if (nza and nzb) else None,
                    safe_make_expr(op_mask_logic, "OR", nza, nzb) if (nza and nzb) else None,
                    safe_make_expr(op_mask_logic, "XOR", nza, nzb) if (nza and nzb) else None,
                    safe_make_expr(op_mask_logic, "ANDNOT", nza, nzb) if (nza and nzb) else None,
                    safe_make_expr(op_mask_logic, "AND", za, zb) if (za and zb) else None,
                ):
                    if bmask is not None:
                        for fc in fill_colors[:3]:
                            if fc != bg_c:
                                bank.probe_candidate(safe_make_expr(op_where, bmask, fc, bg_c), role_hint=ROLE_GRID)

        if profile.fixed_out_shape == (1, 1) and not bank.should_halt():
            for smode in REDUCE_STAT_MODES:
                st_fg_1 = safe_make_expr(op_reduce_stat, x_in, fg_mask_expr, smode)
                st_all_1 = safe_make_expr(op_reduce_stat, x_in, None, smode)
                if st_fg_1 is not None:
                    bank.probe_candidate(_build_1x1_crop_expr(st_fg_1), role_hint=ROLE_GRID, promote_full=True)
                if st_all_1 is not None:
                    bank.probe_candidate(_build_1x1_crop_expr(st_all_1), role_hint=ROLE_GRID, promote_full=True)

    def _run_family_resample() -> None:
        factors_h = [profile.scale_h] if profile.scale_h else ([profile.stride_h] if profile.stride_h else [2, 3])
        factors_w = [profile.scale_w] if profile.scale_w else ([profile.stride_w] if profile.stride_w else [2, 3])

        for rmode in ("REPEAT_CELL", "TILE_AXIS", "STRIDE_AXIS"):
            for fh in factors_h[:2]:
                if fh and fh > 1 and not bank.should_halt():
                    g_h = safe_make_expr(op_resample_axis, x_in, 0, fh, rmode)
                    bank.probe_candidate(g_h, role_hint=ROLE_GRID)
                    for fw in factors_w[:2]:
                        if fw and fw > 1 and g_h is not None:
                            g_hw = safe_make_expr(op_resample_axis, g_h, 1, fw, rmode)
                            if g_hw is not None:
                                it_hw = bank.probe_candidate(g_hw, role_hint=ROLE_GRID)
                                if it_hw is not None and it_hw.p0_grid.shape == target_p0.shape:
                                    structural_seeds.append(g_hw)
            for fw in factors_w[:2]:
                if fw and fw > 1 and not bank.should_halt():
                    bank.probe_candidate(safe_make_expr(op_resample_axis, x_in, 1, fw, rmode), role_hint=ROLE_GRID)

        # Self-reference scaling (for quadratic N*N self-fractal tasks -> seeds M1_rep_self & M1_tile_self!)
        if profile.self_fractal_scale and not bank.should_halt():
            rep_self = safe_make_expr(
                op_resample_axis, safe_make_expr(op_resample_axis, x_in, 0, x_in, "REPEAT_CELL"), 1, x_in, "REPEAT_CELL"
            )
            tile_self = safe_make_expr(
                op_resample_axis, safe_make_expr(op_resample_axis, x_in, 0, x_in, "TILE_AXIS"), 1, x_in, "TILE_AXIS"
            )
            for sf_e in (rep_self, tile_self):
                it_sf = bank.probe_candidate(sf_e, role_hint=ROLE_GRID)
                if it_sf is not None and sf_e is not None:
                    structural_seeds.append(sf_e)

        # 1-axis mirror-unfolding stacks (2H x W or H x 2W -> seeds M1_mirror_v & M1_mirror_h!)
        if profile.scale_h == 2 and not bank.should_halt():
            fl_r = op_axis_reorient(x_in, "FLIP_ROW")
            for sv in (_build_stack_2x_expr(fl_r, x_in, 0), _build_stack_2x_expr(x_in, fl_r, 0)):
                it_sv = bank.probe_candidate(sv, role_hint=ROLE_GRID)
                if it_sv is not None and sv is not None and it_sv.p0_grid.shape == target_p0.shape:
                    structural_seeds.append(sv)
        if profile.scale_w == 2 and not bank.should_halt():
            fl_c = op_axis_reorient(x_in, "FLIP_COL")
            for sh in (_build_stack_2x_expr(fl_c, x_in, 1), _build_stack_2x_expr(x_in, fl_c, 1)):
                it_sh = bank.probe_candidate(sh, role_hint=ROLE_GRID)
                if it_sh is not None and sh is not None and it_sh.p0_grid.shape == target_p0.shape:
                    structural_seeds.append(sh)

        if profile.regime == REGIME_SAME_SHAPE and not bank.should_halt():
            two_c = safe_make_expr(op_resample_axis, const_int(1), 1, 2, "REPEAT_CELL")
            odd_1x2 = safe_make_expr(op_shift1, two_c, "RIGHT", 0) if two_c else None
            odd_w = safe_make_expr(op_resample_axis, odd_1x2, 1, x_in, "TILE_AXIS") if odd_1x2 else None
            odd_hw = safe_make_expr(op_resample_axis, odd_w, 0, x_in, "TILE_AXIS") if odd_w else None
            if odd_hw is not None:
                bank.probe_candidate(odd_hw, role_hint=ROLE_MASK)

    def _run_family_morph_shift() -> None:
        for d in SHIFT1_DIRECTIONS:
            bank.probe_candidate(safe_make_expr(op_shift1, x_in, d, bg_c), role_hint=ROLE_GRID)

        core_masks = [fg_mask_expr] + [
            op_eq(x_in, c) for c in profile.in_colors[:3] if c != bg_c
        ]
        for cm in core_masks[:3]:
            if bank.should_halt():
                break
            u = safe_make_expr(op_shift1, cm, "DOWN", 0)
            dn = safe_make_expr(op_shift1, cm, "UP", 0)
            le = safe_make_expr(op_shift1, cm, "RIGHT", 0)
            ri = safe_make_expr(op_shift1, cm, "LEFT", 0)
            for nb in (u, dn, le, ri):
                bank.probe_candidate(nb, role_hint=ROLE_MASK)
            if u and dn and le and ri:
                v_int = safe_make_expr(op_mask_logic, "AND", u, dn)
                h_int = safe_make_expr(op_mask_logic, "AND", le, ri)
                v_or = safe_make_expr(op_mask_logic, "OR", u, dn)
                h_or = safe_make_expr(op_mask_logic, "OR", le, ri)
                interior = safe_make_expr(op_mask_logic, "AND", v_int, h_int) if (v_int and h_int) else None
                axis_int = safe_make_expr(op_mask_logic, "OR", v_int, h_int) if (v_int and h_int) else None
                dil4 = safe_make_expr(op_mask_logic, "OR", v_or, h_or) if (v_or and h_or) else None
                it_int = bank.probe_candidate(interior, role_hint=ROLE_MASK)
                if it_int is not None and interior is not None:
                    structural_seeds.append(interior)
                for m_cand in (
                    v_int,
                    h_int,
                    axis_int,
                    dil4,
                    safe_make_expr(op_mask_logic, "AND", cm, interior) if interior else None,
                    safe_make_expr(op_mask_logic, "ANDNOT", cm, interior) if interior else None,
                    safe_make_expr(op_mask_logic, "ANDNOT", cm, axis_int) if axis_int else None,
                    safe_make_expr(
                        op_mask_logic,
                        "ANDNOT",
                        safe_make_expr(op_mask_logic, "AND", cm, axis_int),
                        interior,
                    )
                    if (axis_int and interior)
                    else None,
                    safe_make_expr(op_mask_logic, "ANDNOT", dil4, cm) if dil4 else None,
                    safe_make_expr(op_mask_logic, "AND", is_bg_expr, interior) if interior else None,
                ):
                    bank.probe_candidate(m_cand, role_hint=ROLE_MASK)

    def _run_family_fixpoint_flood() -> None:
        seed_masks = [fg_mask_expr] + [
            op_eq(x_in, c) for c in profile.in_colors[:2] if c != bg_c
        ]
        for idx_sm, sm in enumerate(seed_masks[:2]):
            if bank.should_halt():
                break
            fl_r = _build_axis_flood_expr(sm, 1)
            fl_c = _build_axis_flood_expr(sm, 0)
            it_fr = bank.probe_candidate(fl_r, role_hint=ROLE_MASK)
            it_fc = bank.probe_candidate(fl_c, role_hint=ROLE_MASK)
            if idx_sm == 0:
                if it_fr is not None and fl_r is not None:
                    structural_seeds.append(fl_r)
                if it_fc is not None and fl_c is not None:
                    structural_seeds.append(fl_c)
            for d in SHIFT1_DIRECTIONS:
                ray = safe_make_expr(
                    op_fixpoint,
                    safe_make_expr(op_mask_logic, "OR", var_state(), safe_make_expr(op_shift1, var_state(), d, 0)),
                    sm,
                )
                bank.probe_candidate(ray, role_hint=ROLE_MASK)

        # Coordinate-indexed row/column marker floods (e.g., column index of marker determines row flood!)
        if profile.regime == REGIME_SAME_SHAPE and not bank.should_halt():
            col_f = op_coord_field(x_in, "COL")
            row_f = op_coord_field(x_in, "ROW")
            for mc in [c for c in profile.in_colors[:2] if c != bg_c]:
                is_mc = op_eq(x_in, mc)
                for c_idx in (0, 1, 2):
                    m_col_seed = safe_make_expr(op_mask_logic, "AND", is_mc, safe_make_expr(op_eq, col_f, c_idx))
                    if m_col_seed is not None:
                        bank.probe_candidate(_build_axis_flood_expr(m_col_seed, 1), role_hint=ROLE_MASK)
                for r_idx in (0, 1):
                    m_row_seed = safe_make_expr(op_mask_logic, "AND", is_mc, safe_make_expr(op_eq, row_f, r_idx))
                    if m_row_seed is not None:
                        bank.probe_candidate(_build_axis_flood_expr(m_row_seed, 0), role_hint=ROLE_MASK)

            # 1-direction SE corner-spur ray in Gen0 (D4 4-direction completion emerges in Gen2!)
            spur_se = _build_spur_se_expr(x_in, bg_c)
            if spur_se is not None:
                it_sp = bank.probe_candidate(spur_se, role_hint=ROLE_GRID, promote_full=True)
                p0_fg_cnt = sum(1 for v in handle.train_pairs[bank.p0][0].cells if v != bg_c)
                if it_sp is not None and p0_fg_cnt >= 3:
                    structural_seeds.append(spur_se)

        # 1-step boundary-seeded exterior flood in Gen0 (32 steps; 3-step 96-step fixpoint emerges in Gen2!)
        if profile.regime == REGIME_SAME_SHAPE and not bank.should_halt():
            st = var_state()
            u1 = safe_make_expr(op_shift1, st, "UP", 1)
            d1 = safe_make_expr(op_shift1, st, "DOWN", 1)
            l1 = safe_make_expr(op_shift1, st, "LEFT", 1)
            r1 = safe_make_expr(op_shift1, st, "RIGHT", 1)
            nb1 = (
                safe_make_expr(
                    op_mask_logic,
                    "OR",
                    safe_make_expr(op_mask_logic, "OR", u1, d1),
                    safe_make_expr(op_mask_logic, "OR", l1, r1),
                )
                if (u1 and d1 and l1 and r1)
                else None
            )
            dil1_step = (
                safe_make_expr(
                    op_mask_logic,
                    "AND",
                    is_bg_expr,
                    safe_make_expr(op_mask_logic, "OR", st, nb1),
                )
                if nb1
                else None
            )
            if dil1_step is not None:
                ext1 = safe_make_expr(op_fixpoint, dil1_step, const_int(0))
                it_ext1 = bank.probe_candidate(ext1, role_hint=ROLE_MASK)
                if ext1 is not None:
                    bank.probe_candidate(
                        safe_make_expr(op_mask_logic, "ANDNOT", is_bg_expr, ext1),
                        role_hint=ROLE_MASK,
                    )
                    # Harvest closed 2-mask boundary dilator template whenever exterior bg flood is non-empty
                    if it_ext1 is not None:
                        bseed = safe_make_expr(
                            op_mask_logic, "AND", is_bg_expr, safe_make_expr(op_eq, op_coord_field(x_in, "ROW"), 0)
                        )
                        if bseed is not None:
                            bu = safe_make_expr(op_shift1, bseed, "UP", 1)
                            bd = safe_make_expr(op_shift1, bseed, "DOWN", 1)
                            bl = safe_make_expr(op_shift1, bseed, "LEFT", 1)
                            br = safe_make_expr(op_shift1, bseed, "RIGHT", 1)
                            bnb = (
                                safe_make_expr(
                                    op_mask_logic,
                                    "OR",
                                    safe_make_expr(op_mask_logic, "OR", bu, bd),
                                    safe_make_expr(op_mask_logic, "OR", bl, br),
                                )
                                if (bu and bd and bl and br)
                                else None
                            )
                            dil_seed = (
                                safe_make_expr(
                                    op_mask_logic,
                                    "AND",
                                    is_bg_expr,
                                    safe_make_expr(op_mask_logic, "OR", bseed, bnb),
                                )
                                if bnb
                                else None
                            )
                            if dil_seed is not None and bank.probe_candidate(dil_seed, role_hint=ROLE_MASK) is not None:
                                structural_seeds.append(dil_seed)

    def _run_family_cc_fiber() -> None:
        p0_area = handle.train_pairs[bank.p0][0].height * handle.train_pairs[bank.p0][0].width
        if p0_area > 256 and vm.max_vm_calls <= 1500:
            return
        cc = _build_4conn_cc_expr(fg_mask_expr)
        if cc is not None and not bank.should_halt():
            it_cc = bank.probe_candidate(cc, role_hint=ROLE_FIELD)
            if it_cc is not None and len(set(it_cc.p0_grid.cells) - {0}) >= 2:
                structural_seeds.append(cc)
            fk = var_fiber_mask()
            cnt_mod10 = safe_make_expr(op_reduce_stat, fk, fk, "COUNT_NONZERO_MOD10")
            if cnt_mod10 is not None:
                for fc in fill_colors[:2]:
                    if fc != bg_c:
                        body_1 = safe_make_expr(op_where, safe_make_expr(op_eq, cnt_mod10, 1), fc, x_in)
                        if body_1 is not None:
                            bank.probe_candidate(
                                safe_make_expr(op_fiber_map, cc, x_in, body_1, "MASKED_WRITE"),
                                role_hint=ROLE_GRID,
                            )

    # Execute deterministic Wave 2 families in canonical order (MetaPolicy guides Wave 1 & Wave 4 weights)
    family_runners: list[tuple[str, Any]] = [
        ("reorient_sym", _run_family_reorient),
        ("slice_crop", _run_family_slice_crop),
        ("resample_scale", _run_family_resample),
        ("morph_shift", _run_family_morph_shift),
        ("fixpoint_flood", _run_family_fixpoint_flood),
        ("cc_fiber", _run_family_cc_fiber),
    ]
    for _, fn_run in family_runners:
        if bank.should_halt():
            break
        fn_run()

    # ------------------------------------------------------------------
    # Wave 3: Full Zero-Cost Cached-Grid Pre-Screened `where` Layer Painting + CSD Fusion
    # ------------------------------------------------------------------
    if not bank.should_halt():
        base_candidates: list[EvaluatedBankItem] = []
        for bit in (base_item_x, base_item_zero, base_item_bg, *novel_canvas_items):
            if bit is not None and bit.p0_grid.shape == target_p0.shape:
                base_candidates.append(bit)
        for git in sorted(bank.grids, key=lambda g: g.p0_acc, reverse=True)[:5]:
            if git.p0_grid.shape == target_p0.shape and git not in base_candidates:
                base_candidates.append(git)

        # Also probe target-sized uniform constant grids as Mode G / layer anchors when CSD enabled
        if cfg.enable_coalition_fusion and profile.fixed_out_shape is not None:
            for fc in fill_colors[:3]:
                if base_candidates:
                    b_ref = base_candidates[0].expr
                    c_grid_e = safe_make_expr(op_where, safe_make_expr(op_eq, b_ref, b_ref), fc, fc)
                    bank.probe_candidate(c_grid_e, role_hint=ROLE_GRID, promote_full=True)

        grid_fills: list[EvaluatedBankItem] = []
        for git in sorted(bank.grids, key=lambda g: (g.expr.node_count <= 3, g.p0_acc), reverse=True):
            if git.p0_grid.shape == target_p0.shape and len(grid_fills) < 16:
                grid_fills.append(git)

        # Screen ALL masks in bank.masks (zero VM cost — deduplicated by virtual p0 outcome!)
        # Screen ALL masks in bank.masks (zero VM cost — cap 2 bases per (mask, fill) so pure layers never starve!)
        where_dedup: dict[tuple[int, Any, ArcGrid], tuple[int, int, int, float, int, ArcExpr]] = {}
        pair_mc_counts: dict[tuple[int, Any], int] = {}
        for mit in bank.masks:
            if mit.p0_grid.shape != target_p0.shape:
                continue
            m_nz = mit.p0_grid.nonzero_mask
            if m_nz == 0:
                continue
            for bit in base_candidates[:6]:
                for fc in fill_colors:
                    if pair_mc_counts.get((m_nz, fc), 0) >= 2:
                        continue
                    ex_p0, tp0, fp0, acc_w = _screen_where_on_cached_p0(
                        mit.p0_grid, fc, bit.p0_grid, target_p0
                    )
                    if ex_p0 or (tp0 >= 2 and fp0 == 0) or (acc_w > bit.p0_acc + 0.04 and fp0 <= 1):
                        we = safe_make_expr(op_where, mit.expr, fc, bit.expr)
                        if we is not None:
                            pure_flag = 1 if (tp0 >= 2 and fp0 == 0) else 0
                            row_w = (1 if ex_p0 else 0, pure_flag, tp0 - 3 * fp0, acc_w, -we.node_count, we)
                            vkey = (m_nz, fc, bit.p0_grid)
                            prev_w = where_dedup.get(vkey)
                            if prev_w is None:
                                pair_mc_counts[(m_nz, fc)] = pair_mc_counts.get((m_nz, fc), 0) + 1
                                where_dedup[vkey] = row_w
                            elif row_w[:5] > prev_w[:5]:
                                where_dedup[vkey] = row_w
                for gfill in grid_fills[:12]:
                    if gfill.expr == bit.expr:
                        continue
                    if pair_mc_counts.get((m_nz, gfill.p0_grid), 0) >= 2:
                        continue
                    ex_p0, tp0, fp0, acc_w = _screen_where_on_cached_p0(
                        mit.p0_grid, gfill.p0_grid, bit.p0_grid, target_p0
                    )
                    if ex_p0 or (tp0 >= 2 and fp0 == 0) or (acc_w > max(bit.p0_acc, gfill.p0_acc) + 0.03):
                        we = safe_make_expr(op_where, mit.expr, gfill.expr, bit.expr)
                        if we is not None:
                            pure_flag = 1 if (tp0 >= 2 and fp0 == 0) else 0
                            row_w = (1 if ex_p0 else 0, pure_flag, tp0 - 3 * fp0, acc_w, -we.node_count, we)
                            vkey_g = (m_nz, gfill.p0_grid, bit.p0_grid)
                            prev_wg = where_dedup.get(vkey_g)
                            if prev_wg is None:
                                pair_mc_counts[(m_nz, gfill.p0_grid)] = pair_mc_counts.get((m_nz, gfill.p0_grid), 0) + 1
                                where_dedup[vkey_g] = row_w
                            elif row_w[:5] > prev_wg[:5]:
                                where_dedup[vkey_g] = row_w

        where_proposals = sorted(where_dedup.values(), key=lambda r: r[:5], reverse=True)
        for _, _, _, _, _, we in where_proposals[:72]:
            if bank.should_halt():
                break
            bank.probe_candidate(we, role_hint=ROLE_GRID, promote_full=True)

    extra_anchors: list[tuple[ArcExpr, tuple[ArcGrid, ...]]] = []
    for bit in (base_item_x, base_item_zero, base_item_bg, *novel_canvas_items):
        if bit is not None and bit.full_outputs is not None:
            extra_anchors.append((bit.expr, bit.full_outputs))

    last_fused_insertions = 0
    if cfg.enable_coalition_fusion and archive is not None and not bank.should_halt():
        winners = run_coalition_subgoal_fusion(
            archive,
            handle,
            vm,
            baseline,
            profile,
            bank.predicates,
            fusion_tel,
            extra_anchors=extra_anchors,
        )
        bank.train_winners.extend(winners)
        last_fused_insertions = archive.total_insertions

    # ------------------------------------------------------------------
    # Wave 4: Fast Multi-Step Guided Beam Search over Active Light Operators + Coalition Elites
    # ------------------------------------------------------------------
    beam_pool = sorted(
        [g for g in bank.grids if g.p0_grid.shape == target_p0.shape] or bank.grids,
        key=lambda g: (g.p0_acc, -g.mdl_nodes),
        reverse=True,
    )[:10]

    # Exclude heavy fixpoint/fiber_map macros from inner stochastic beam loop (already evaluated in Wave 1!)
    active_fast_unary_macros = [
        m
        for m in (workshop.macros if cfg.enable_ontology else ())
        if m.arity == 1
        and (workshop.macro_meta.get(m.name).arg_roles if m.name in workshop.macro_meta else (ROLE_GRID,)) == (ROLE_GRID,)
        and (workshop.macro_meta.get(m.name).return_role if m.name in workshop.macro_meta else ROLE_GRID) == ROLE_GRID
        and not ({"fixpoint", "fiber_map"} & m.body_expr.used_combinators(expand_macros=True))
    ]

    max_beam_iters = 72 if vm.max_vm_calls <= 1500 else 144
    if cfg.enable_meta_policy:
        mp = workshop.meta_policy
        w_mac = (
            mp.weight_for(profile.regime, "macros_gen2") + mp.weight_for(profile.regime, "macros_gen1")
            if active_fast_unary_macros
            else 0.0
        )
        w_reo = mp.weight_for(profile.regime, "reorient_sym")
        w_shf = mp.weight_for(profile.regime, "morph_shift")
        w_whr = mp.weight_for(profile.regime, "color_where") if bank.masks else 0.0
        w_slc = mp.weight_for(profile.regime, "slice_crop")
    else:
        w_mac = 1.10 if active_fast_unary_macros else 0.0
        w_reo = 0.80
        w_shf = 0.70
        w_whr = 1.00 if bank.masks else 0.0
        w_slc = 0.65
    w_tot = max(1e-6, w_mac + w_reo + w_shf + w_whr + w_slc)
    t_mac = w_mac / w_tot
    t_reo = t_mac + w_reo / w_tot
    t_shf = t_reo + w_shf / w_tot
    t_whr = t_shf + w_whr / w_tot

    beam_steps = 0
    while not bank.should_halt() and beam_pool and bank.has_budget(len(handle.train_pairs) * 5 + 32):
        beam_steps += 1
        if beam_steps > max_beam_iters:
            break
        parent_it = rng.choice(beam_pool[: min(8, len(beam_pool))])
        p_expr = parent_it.expr
        roll = rng.random()

        cand_e: ArcExpr | None = None
        if active_fast_unary_macros and roll < t_mac:
            mac = rng.choice(active_fast_unary_macros)
            cand_e = safe_make_expr(call_macro, mac, p_expr)
        elif roll < t_reo:
            cand_e = safe_make_expr(op_axis_reorient, p_expr, rng.choice(AXIS_REORIENT_MODES))
        elif roll < t_shf:
            cand_e = safe_make_expr(op_shift1, p_expr, rng.choice(SHIFT1_DIRECTIONS), bg_c)
        elif bank.masks and roll < t_whr:
            mit = rng.choice(bank.masks[: min(32, len(bank.masks))])
            fc = rng.choice(fill_colors) if fill_colors else 1
            cand_e = safe_make_expr(op_where, mit.expr, fc, p_expr)
        else:
            nz_p = safe_make_expr(op_mask_logic, "NOT", safe_make_expr(op_eq, p_expr, bg_c))
            if nz_p is not None:
                cand_e = safe_make_expr(op_slice_axis, p_expr, nz_p, rng.randint(0, 1), True)

        res_it = bank.probe_candidate(cand_e, role_hint=ROLE_GRID)
        if res_it is not None and res_it.p0_grid.shape == target_p0.shape:
            beam_pool.append(res_it)
            beam_pool.sort(key=lambda g: (g.p0_acc, -g.mdl_nodes), reverse=True)
            del beam_pool[10:]

        if (
            cfg.enable_coalition_fusion
            and archive is not None
            and beam_steps == 72
            and archive.total_insertions > last_fused_insertions
            and not bank.should_halt()
        ):
            winners = run_coalition_subgoal_fusion(
                archive,
                handle,
                vm,
                baseline,
                profile,
                bank.predicates,
                fusion_tel,
                extra_anchors=extra_anchors,
            )
            bank.train_winners.extend(winners)
            last_fused_insertions = archive.total_insertions

    if (
        cfg.enable_coalition_fusion
        and archive is not None
        and not bank.train_winners
        and bank.has_budget(len(handle.train_pairs) * 3 + 16)
    ):
        k_pairs = len(handle.train_pairs)
        for git_s in sorted(
            [g for g in bank.grids if g.full_outputs is None and g.p0_grid.shape == target_p0.shape],
            key=lambda g: (g.p0_acc, -g.mdl_nodes),
            reverse=True,
        )[:10]:
            if not bank.has_budget(k_pairs + 8):
                break
            outs_s: list[ArcGrid] = []
            ok_s = True
            for pk in range(k_pairs):
                if pk == bank.p0:
                    outs_s.append(git_s.p0_grid)
                    continue
                try:
                    g_pk, _, _ = vm.probe_pair(git_s.expr, pk)
                    outs_s.append(g_pk)
                except BudgetExceededError:
                    ok_s = False
                    break
            if ok_s and len(outs_s) == k_pairs:
                git_s.full_outputs = tuple(outs_s)
                archive.insert(build_coalition_entry(git_s.expr, outs_s, handle, baseline))

        # Small fixed-output canvas & sparse cell-patch sweep (1x1..4x4 regimes; filtered by CausalMDLGuard!)
        if profile.fixed_out_shape is not None and (profile.fixed_out_shape[0] * profile.fixed_out_shape[1] <= 16):
            fh_s, fw_s = profile.fixed_out_shape
            for oc in profile.out_colors[:5]:
                if not bank.has_budget(k_pairs + 6):
                    break
                c_fixed: ArcExpr | None = const_int(oc)
                if fh_s > 1 and c_fixed is not None:
                    c_fixed = safe_make_expr(op_resample_axis, c_fixed, 0, fh_s, "REPEAT_CELL")
                if fw_s > 1 and c_fixed is not None:
                    c_fixed = safe_make_expr(op_resample_axis, c_fixed, 1, fw_s, "REPEAT_CELL")
                if c_fixed is not None:
                    bank.probe_candidate(c_fixed, role_hint=ROLE_GRID, promote_full=True)

            covered_bits = 0
            for e_cov in archive.niches.values():
                covered_bits |= e_cov.pair_pass_mask
            for pk, (_, tgt_pk) in enumerate(handle.train_pairs):
                if (covered_bits >> pk) & 1 or not bank.has_budget(k_pairs + 6):
                    continue
                if tgt_pk.shape != (fh_s, fw_s):
                    continue
                val_counts: dict[int, int] = {}
                for cv in tgt_pk.cells:
                    val_counts[cv] = val_counts.get(cv, 0) + 1
                maj_c = max(val_counts.items(), key=lambda kv: kv[1])[0]
                base_sp: ArcExpr | None = const_int(maj_c)
                if fh_s > 1 and base_sp is not None:
                    base_sp = safe_make_expr(op_resample_axis, base_sp, 0, fh_s, "REPEAT_CELL")
                if fw_s > 1 and base_sp is not None:
                    base_sp = safe_make_expr(op_resample_axis, base_sp, 1, fw_s, "REPEAT_CELL")
                cur_sp = base_sp
                sim_cells = [maj_c] * (fh_s * fw_s)
                if fh_s >= 2 and fw_s >= 2 and cur_sp is not None and base_sp is not None:
                    t_rows = tgt_pk.to_rows()
                    row_cf = safe_make_expr(op_coord_field, base_sp, "ROW")
                    for r_i, row_vals in enumerate(t_rows):
                        rc_cnt: dict[int, int] = {}
                        for rv in row_vals:
                            rc_cnt[rv] = rc_cnt.get(rv, 0) + 1
                        r_maj, r_freq = max(rc_cnt.items(), key=lambda kv: kv[1])
                        if r_maj != maj_c and r_freq >= 2 and row_cf is not None and cur_sp is not None:
                            cur_sp = safe_make_expr(op_where, safe_make_expr(op_eq, row_cf, r_i), r_maj, cur_sp)
                            for c_i in range(fw_s):
                                sim_cells[r_i * fw_s + c_i] = r_maj
                diff_cells = [
                    (idx1 + 1, cv) for idx1, (cv, sv) in enumerate(zip(tgt_pk.cells, sim_cells)) if cv != sv
                ]
                max_patch_cells = 6 if k_pairs <= 2 else (4 if k_pairs == 3 else 3)
                if len(diff_cells) <= max_patch_cells and cur_sp is not None and base_sp is not None:
                    lin_sp = safe_make_expr(op_coord_field, base_sp, "LINEAR_ID_PLUS_1")
                    if lin_sp is not None:
                        for lin_id, cell_v in diff_cells:
                            if cur_sp is not None:
                                cur_sp = safe_make_expr(
                                    op_where, safe_make_expr(op_eq, lin_sp, lin_id), cell_v, cur_sp
                                )
                    if cur_sp is not None:
                        bank.probe_candidate(cur_sp, role_hint=ROLE_GRID, promote_full=True)

        if archive.total_insertions > last_fused_insertions:
            winners = run_coalition_subgoal_fusion(
                archive,
                handle,
                vm,
                baseline,
                profile,
                bank.predicates,
                fusion_tel,
                extra_anchors=extra_anchors,
            )
            bank.train_winners.extend(winners)

    ranked_fallbacks = [
        it.expr
        for it in sorted(
            bank.grids,
            key=lambda g: (
                1 if g.p0_grid.shape == target_p0.shape else 0,
                g.p0_acc,
                -g.mdl_nodes,
            ),
            reverse=True,
        )[:4]
    ]
    if not ranked_fallbacks:
        ranked_fallbacks = [x_in, bg_stat_expr]

    selected: SelectedSubmission = select_and_evaluate_submissions(
        bank.train_winners,
        ranked_fallbacks,
        handle,
        vm,
        baseline,
        profile,
        workshop.macros if cfg.enable_ontology else (),
        mdl_tel,
        enable_causal_mdl_guard=cfg.enable_causal_mdl_guard,
    )

    coalition_sub_wires: list[dict[str, Any]] = []
    if archive is not None:
        for ce in archive.sorted_elites()[:5]:
            if (
                ce.expr.node_count <= 22
                and not ce.origin_tag.startswith("fuse")
                and ((ce.delta_tp >= 2 and ce.delta_fp == 0) or ce.clean_color_layer_mask > 0)
            ):
                coalition_sub_wires.append(expr_to_wire(ce.expr))

    dedup_seeds: list[ArcExpr] = []
    seen_seed_keys: set[Any] = set()
    for se in structural_seeds:
        sk = canonical_ast_key(se)
        if sk not in seen_seed_keys:
            seen_seed_keys.add(sk)
            dedup_seeds.append(se)
    structural_seed_wires = [expr_to_wire(se) for se in dedup_seeds[:16]]

    used_macros_dict = {
        m.name: {"generation": m.generation, "macro_depth": m.body_expr.macro_depth}
        for m in selected.attempt_1_expr.collect_macros().values()
    }

    return {
        "slot_id": handle.slot_id,
        "regime": profile.regime,
        "accepted_train_solution": selected.accepted_train_solution,
        "raw_train_winner_count": len(bank.train_winners),
        "attempt_1_rows": [g.to_list() for g in selected.attempt_1_grids],
        "attempt_2_rows": [g.to_list() for g in selected.attempt_2_grids],
        "attempt_1_wire": expr_to_wire(selected.attempt_1_expr),
        "attempt_1_formula": format_expr_symbolic(selected.attempt_1_expr),
        "used_macros": used_macros_dict,
        "coalition_sub_wires": coalition_sub_wires,
        "structural_seed_wires": structural_seed_wires,
        "vm_calls_used": vm.vm_calls,
        "bank_stats": {
            "grids": len(bank.grids),
            "masks": len(bank.masks),
            "fields": len(bank.fields),
            "ast_dups_skipped": bank.ast_dups_skipped,
            "obs_dups_skipped": bank.obs_dups_skipped,
        },
        "archive_stats": archive.summary_stats() if archive is not None else {"active_niches": 0},
        "fusion_stats": fusion_tel.to_dict(),
        "mdl_guard_stats": mdl_tel.to_dict(),
    }
