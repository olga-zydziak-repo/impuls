"""FuseArcSubgoalsOp: zero-cost cached-grid screening + paid VM verification for Mode S and Mode G."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from inventor.arc.coalition import (
    ArcCoalitionArchive,
    ArcCoalitionEntry,
    TaskBaselineRef,
    build_coalition_entry,
)
from inventor.arc.grammar import ObservableTaskProfile, safe_make_expr
from judges.noga04_arc_judge import (
    ArcBudgetedVM,
    ArcExpr,
    ArcGrid,
    ArcTaskHandle,
    BudgetExceededError,
    op_elem_minmax,
    op_eq,
    op_mask_logic,
    op_where,
)


@dataclass(slots=True)
class FusionTelemetry:
    triggers: int = 0
    screened_virtual: int = 0
    paid_verifications: int = 0
    archive_improvements: int = 0
    mode_s_train_hits: int = 0
    mode_g_train_hits: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "triggers": self.triggers,
            "screened_virtual": self.screened_virtual,
            "paid_verifications": self.paid_verifications,
            "archive_improvements": self.archive_improvements,
            "mode_s_train_hits": self.mode_s_train_hits,
            "mode_g_train_hits": self.mode_g_train_hits,
        }


def _virtual_overlay_delta(
    a_grids: Sequence[ArcGrid],
    b_grids: Sequence[ArcGrid],
    base_grids: Sequence[ArcGrid | None],
) -> list[ArcGrid] | None:
    out: list[ArcGrid] = []
    for ga, gb, b0 in zip(a_grids, b_grids, base_grids):
        if ga.shape != gb.shape or b0 is None or b0.shape != ga.shape:
            return None
        cells = tuple(
            vb if vb != vb0 else va
            for va, vb, vb0 in zip(ga.cells, gb.cells, b0.cells)
        )
        out.append(ArcGrid(ga.height, ga.width, cells))
    return out


def _virtual_overlay_nonbg(
    a_grids: Sequence[ArcGrid],
    b_grids: Sequence[ArcGrid],
    bg_color: int,
) -> list[ArcGrid] | None:
    out: list[ArcGrid] = []
    for ga, gb in zip(a_grids, b_grids):
        if ga.shape != gb.shape:
            return None
        cells = tuple(vb if vb != bg_color else va for va, vb in zip(ga.cells, gb.cells))
        out.append(ArcGrid(ga.height, ga.width, cells))
    return out


def _virtual_graft_color(
    a_grids: Sequence[ArcGrid],
    b_grids: Sequence[ArcGrid],
    color: int,
) -> list[ArcGrid] | None:
    out: list[ArcGrid] = []
    for ga, gb in zip(a_grids, b_grids):
        if ga.shape != gb.shape:
            return None
        cells = tuple(color if vb == color else va for va, vb in zip(ga.cells, gb.cells))
        out.append(ArcGrid(ga.height, ga.width, cells))
    return out


def _virtual_elem_max(
    a_grids: Sequence[ArcGrid],
    b_grids: Sequence[ArcGrid],
) -> list[ArcGrid] | None:
    out: list[ArcGrid] = []
    for ga, gb in zip(a_grids, b_grids):
        if ga.shape != gb.shape:
            return None
        cells = tuple(vb if vb >= va else va for va, vb in zip(ga.cells, gb.cells))
        out.append(ArcGrid(ga.height, ga.width, cells))
    return out


def _score_virtual_grids(
    v_grids: Sequence[ArcGrid],
    targets: Sequence[ArcGrid],
    base_grids: Sequence[ArcGrid | None],
) -> tuple[bool, int, int]:
    """Return (all_exact, delta_tp, delta_fp) over cached ArcGrids (0 vm_calls)."""
    all_exact = True
    tp = 0
    fp = 0
    for vg, tg, b0 in zip(v_grids, targets, base_grids):
        if vg != tg:
            all_exact = False
        if vg.shape != tg.shape:
            return False, 0, 999999
        if b0 is not None and b0.shape == tg.shape:
            for pv, tv, bv in zip(vg.cells, tg.cells, b0.cells):
                if pv != bv:
                    if pv == tv:
                        tp += 1
                    else:
                        fp += 1
        else:
            for pv, tv in zip(vg.cells, tg.cells):
                if pv != 0:
                    if pv == tv:
                        tp += 1
                    else:
                        fp += 1
    return all_exact, tp, fp


def _paid_verify_full_train(
    expr: ArcExpr,
    handle: ArcTaskHandle,
    vm: ArcBudgetedVM,
    baseline: TaskBaselineRef,
    origin_tag: str,
) -> ArcCoalitionEntry | None:
    """Evaluate `expr` across ALL K train pairs via paid `vm.probe_pair` calls."""
    k = len(handle.train_pairs)
    if vm.remaining_calls < k + 2 * len(handle.test_inputs):
        return None
    outs: list[ArcGrid] = []
    try:
        for idx in range(k):
            g, _, _ = vm.probe_pair(expr, idx)
            outs.append(g)
    except BudgetExceededError:
        return None
    return build_coalition_entry(expr, outs, handle, baseline, origin_tag=origin_tag)


def run_coalition_subgoal_fusion(
    archive: ArcCoalitionArchive,
    handle: ArcTaskHandle,
    vm: ArcBudgetedVM,
    baseline: TaskBaselineRef,
    profile: ObservableTaskProfile,
    evaluated_predicates: Sequence[tuple[ArcExpr, int]],
    telemetry: FusionTelemetry,
    *,
    extra_anchors: Sequence[tuple[ArcExpr, tuple[ArcGrid, ...]]] = (),
) -> list[ArcCoalitionEntry]:
    """Screen Mode S (spatial layers, 2-way & 3-way) and Mode G (STUN regime partition) in memory,
    paying `ArcBudgetedVM` strictly for top winning AST fusions."""
    telemetry.triggers += 1
    elites = archive.sorted_elites()
    if not elites and not extra_anchors:
        return []

    targets = tuple(out for _, out in handle.train_pairs)
    k = len(targets)
    full_train_mask = (1 << k) - 1
    discovered_winners: list[ArcCoalitionEntry] = []

    # ------------------------------------------------------------------
    # 1) Mode S: Spatial Layer & Clean Color-Graft Fusion (no fixpoint/fiber block!)
    # ------------------------------------------------------------------
    all_shape_elites = [e for e in elites if e.all_shapes_match and not e.train_passed]
    shape_elites = all_shape_elites[:18]
    anchor_pool: list[tuple[ArcExpr, tuple[ArcGrid, ...], int, int]] = [
        (e.expr, e.outputs, e.delta_tp, e.delta_fp) for e in shape_elites
    ]
    for a_expr, a_outs in extra_anchors[:4]:
        if len(a_outs) == k and all(g.shape == t.shape for g, t in zip(a_outs, targets)):
            _, atp, afp = _score_virtual_grids(a_outs, targets, baseline.base_grids)
            anchor_pool.append((a_expr, a_outs, atp, afp))

    # Candidate proposals: (exact_flag, gain_tp, -fp, -node_count, expr, virtual_outs)
    mode_s_proposals: list[tuple[int, int, int, int, ArcExpr, list[ArcGrid]]] = []
    seen_exprs: set[ArcExpr] = set()

    for idx_b, eb in enumerate(shape_elites):
        for idx_a, (a_expr, a_outs, a_tp, a_fp) in enumerate(anchor_pool):
            if eb.expr == a_expr:
                continue

            # Variant S1: delta overlay where(not eq(P_b, B_0), P_b, P_a)
            if baseline.base_expr is not None:
                v_delta = _virtual_overlay_delta(a_outs, eb.outputs, baseline.base_grids)
                if v_delta is not None:
                    telemetry.screened_virtual += 1
                    ex, tp, fp = _score_virtual_grids(v_delta, targets, baseline.base_grids)
                    if ex or (tp > max(a_tp, eb.delta_tp) + 1 and fp <= min(a_fp, eb.delta_fp)):
                        cond = safe_make_expr(
                            op_mask_logic,
                            "NOT",
                            safe_make_expr(op_eq, eb.expr, baseline.base_expr),
                        )
                        fused = safe_make_expr(op_where, cond, eb.expr, a_expr) if cond is not None else None
                        if fused is not None and fused not in seen_exprs:
                            seen_exprs.add(fused)
                            mode_s_proposals.append((1 if ex else 0, tp, -fp, -fused.node_count, fused, v_delta))

            # Variant S2: non-background overlay where(not eq(P_b, bg), P_b, P_a)
            v_nbg = _virtual_overlay_nonbg(a_outs, eb.outputs, profile.bg_color)
            if v_nbg is not None:
                telemetry.screened_virtual += 1
                ex, tp, fp = _score_virtual_grids(v_nbg, targets, baseline.base_grids)
                if ex or (tp > max(a_tp, eb.delta_tp) + 1 and fp == 0):
                    cond = safe_make_expr(
                        op_mask_logic,
                        "NOT",
                        safe_make_expr(op_eq, eb.expr, profile.bg_color),
                    )
                    fused = safe_make_expr(op_where, cond, eb.expr, a_expr) if cond is not None else None
                    if fused is not None and fused not in seen_exprs:
                        seen_exprs.add(fused)
                        mode_s_proposals.append((1 if ex else 0, tp, -fp, -fused.node_count, fused, v_nbg))

            # Variant S3: clean color-layer graft where(eq(P_b, c), c, P_a)
            if eb.clean_color_layer_mask:
                cm = eb.clean_color_layer_mask
                for c in range(1, 10):
                    if not ((cm >> c) & 1):
                        continue
                    v_col = _virtual_graft_color(a_outs, eb.outputs, c)
                    if v_col is None:
                        continue
                    telemetry.screened_virtual += 1
                    ex, tp, fp = _score_virtual_grids(v_col, targets, baseline.base_grids)
                    if ex or (tp > a_tp + 1 and fp <= a_fp):
                        eq_c = safe_make_expr(op_eq, eb.expr, c)
                        fused = safe_make_expr(op_where, eq_c, c, a_expr) if eq_c is not None else None
                        if fused is not None and fused not in seen_exprs:
                            seen_exprs.add(fused)
                            mode_s_proposals.append((1 if ex else 0, tp, -fp, -fused.node_count, fused, v_col))

            # Variant S4: pointwise MAX overlay (symmetric ray / D4 union)
            if idx_b < idx_a and profile.bg_color == 0:
                v_mx = _virtual_elem_max(a_outs, eb.outputs)
                if v_mx is not None:
                    telemetry.screened_virtual += 1
                    ex, tp, fp = _score_virtual_grids(v_mx, targets, baseline.base_grids)
                    if ex or (tp > max(a_tp, eb.delta_tp) + 1 and fp == 0):
                        fused = safe_make_expr(op_elem_minmax, "MAX", a_expr, eb.expr)
                        if fused is not None and fused not in seen_exprs:
                            seen_exprs.add(fused)
                            mode_s_proposals.append((1 if ex else 0, tp, -fp, -fused.node_count, fused, v_mx))

    mode_s_proposals.sort(key=lambda row: row[:4], reverse=True)

    # Greedy multi-layer (up to 5 layers) zero-FP spatial cover across clean sub-implicants (0 VM cost!)
    has_exact_2way = any(row[0] == 1 for row in mode_s_proposals)
    clean_elites = [
        e
        for e in all_shape_elites
        if (e.delta_fp == 0 and e.delta_tp >= 1) or e.clean_color_layer_mask != 0
    ][:24]
    if not has_exact_2way and len(clean_elites) >= 2:
        seed_starts: list[tuple[ArcExpr, list[ArcGrid], int]] = []
        for a_expr, a_outs in extra_anchors[:2]:
            if len(a_outs) == k and all(g.shape == t.shape for g, t in zip(a_outs, targets)):
                _, atp0, afp0 = _score_virtual_grids(a_outs, targets, baseline.base_grids)
                if afp0 == 0:
                    seed_starts.append((a_expr, list(a_outs), atp0))
        for ce in clean_elites[:5]:
            if ce.delta_fp == 0 and ce.delta_tp >= 1:
                seed_starts.append((ce.expr, list(ce.outputs), ce.delta_tp))

        for cur_e, cur_outs, cur_tp in seed_starts:
            acc_e = cur_e
            acc_outs = cur_outs
            acc_tp = cur_tp
            for _step in range(4):
                best_step: tuple[int, ArcExpr, list[ArcGrid], bool] | None = None
                for ce in clean_elites:
                    if ce.expr == acc_e:
                        continue
                    if profile.bg_color == 0 and ce.delta_fp == 0:
                        vmx = _virtual_elem_max(acc_outs, ce.outputs)
                        if vmx is not None:
                            telemetry.screened_virtual += 1
                            ex_m, tp_m, fp_m = _score_virtual_grids(vmx, targets, baseline.base_grids)
                            if fp_m == 0 and tp_m > acc_tp:
                                fe_m = safe_make_expr(op_elem_minmax, "MAX", acc_e, ce.expr)
                                if fe_m is not None and (best_step is None or tp_m > best_step[0]):
                                    best_step = (tp_m, fe_m, vmx, ex_m)
                    if ce.delta_fp == 0:
                        vnb = _virtual_overlay_nonbg(acc_outs, ce.outputs, profile.bg_color)
                        if vnb is not None:
                            telemetry.screened_virtual += 1
                            ex_n, tp_n, fp_n = _score_virtual_grids(vnb, targets, baseline.base_grids)
                            if fp_n == 0 and tp_n > acc_tp:
                                cnd = safe_make_expr(
                                    op_mask_logic, "NOT", safe_make_expr(op_eq, ce.expr, profile.bg_color)
                                )
                                fe_n = safe_make_expr(op_where, cnd, ce.expr, acc_e) if cnd else None
                                if fe_n is not None and (best_step is None or tp_n > best_step[0]):
                                    best_step = (tp_n, fe_n, vnb, ex_n)
                    if ce.clean_color_layer_mask:
                        for col_c in range(1, 10):
                            if not ((ce.clean_color_layer_mask >> col_c) & 1):
                                continue
                            vcg = _virtual_graft_color(acc_outs, ce.outputs, col_c)
                            if vcg is not None:
                                telemetry.screened_virtual += 1
                                ex_c, tp_c, fp_c = _score_virtual_grids(vcg, targets, baseline.base_grids)
                                if fp_c == 0 and tp_c > acc_tp:
                                    fe_c = safe_make_expr(
                                        op_where, safe_make_expr(op_eq, ce.expr, col_c), col_c, acc_e
                                    )
                                    if fe_c is not None and (best_step is None or tp_c > best_step[0]):
                                        best_step = (tp_c, fe_c, vcg, ex_c)
                if best_step is None:
                    break
                acc_tp, acc_e, acc_outs, reached_ex = best_step
                if acc_e not in seen_exprs:
                    seen_exprs.add(acc_e)
                    mode_s_proposals.insert(
                        0, (1 if reached_ex else 0, acc_tp, 0, -acc_e.node_count, acc_e, acc_outs)
                    )
                if reached_ex:
                    break

    # 3-way lookahead on top clean 2-way partial layers if still no exact match
    has_exact_multi = any(row[0] == 1 for row in mode_s_proposals)
    if not has_exact_multi and mode_s_proposals:
        top_partials = [row for row in mode_s_proposals[:6] if row[2] == 0]
        for _, tp2, _, _, expr2, outs2 in top_partials:
            for ec in shape_elites[:10]:
                v3 = _virtual_overlay_nonbg(outs2, ec.outputs, profile.bg_color)
                if v3 is not None:
                    telemetry.screened_virtual += 1
                    ex3, tp3, fp3 = _score_virtual_grids(v3, targets, baseline.base_grids)
                    if ex3:
                        cond3 = safe_make_expr(
                            op_mask_logic,
                            "NOT",
                            safe_make_expr(op_eq, ec.expr, profile.bg_color),
                        )
                        fused3 = safe_make_expr(op_where, cond3, ec.expr, expr2) if cond3 is not None else None
                        if fused3 is not None and fused3 not in seen_exprs:
                            seen_exprs.add(fused3)
                            mode_s_proposals.insert(
                                0, (1, tp3, -fp3, -fused3.node_count, fused3, v3)
                            )
                if ec.clean_color_layer_mask:
                    for c in range(1, 10):
                        if not ((ec.clean_color_layer_mask >> c) & 1):
                            continue
                        vc3 = _virtual_graft_color(outs2, ec.outputs, c)
                        if vc3 is None:
                            continue
                        telemetry.screened_virtual += 1
                        ex3, tp3, fp3 = _score_virtual_grids(vc3, targets, baseline.base_grids)
                        if ex3 and tp3 > tp2:
                            eq_c = safe_make_expr(op_eq, ec.expr, c)
                            fused3 = safe_make_expr(op_where, eq_c, c, expr2) if eq_c is not None else None
                            if fused3 is not None and fused3 not in seen_exprs:
                                seen_exprs.add(fused3)
                                mode_s_proposals.insert(
                                    0, (1, tp3, -fp3, -fused3.node_count, fused3, vc3)
                                )

    mode_s_proposals.sort(key=lambda row: row[:4], reverse=True)

    for _, _, _, _, cand_expr, _ in mode_s_proposals[:6]:
        verified = _paid_verify_full_train(cand_expr, handle, vm, baseline, "fuse_mode_s")
        if verified is None:
            break
        telemetry.paid_verifications += 1
        if archive.insert(verified):
            telemetry.archive_improvements += 1
        if verified.train_passed:
            telemetry.mode_s_train_hits += 1
            discovered_winners.append(verified)

    # ------------------------------------------------------------------
    # 2) Mode G: Regime / STUN Partition Fusion across complementary pair subsets (2-way & 3-way)
    # ------------------------------------------------------------------
    subset_elites = [e for e in elites if 0 < e.pair_pass_mask < full_train_mask][:18]
    if len(subset_elites) >= 2 and evaluated_predicates:
        found_mode_g = False
        # 2-way STUN partition
        for i, ea in enumerate(subset_elites):
            if found_mode_g:
                break
            for eb in subset_elites[i + 1 :]:
                if (ea.pair_pass_mask | eb.pair_pass_mask) != full_train_mask:
                    continue
                need_a = full_train_mask & (~eb.pair_pass_mask)
                need_b = full_train_mask & (~ea.pair_pass_mask)
                for pred_expr, pred_true_mask in evaluated_predicates:
                    telemetry.screened_virtual += 1
                    if (pred_true_mask & need_a) == need_a and (pred_true_mask & need_b) == 0:
                        left_e, right_e = ea, eb
                        t_mask = pred_true_mask
                    elif ((~pred_true_mask & full_train_mask) & need_a) == need_a and (
                        (~pred_true_mask & full_train_mask) & need_b
                    ) == 0:
                        left_e, right_e = eb, ea
                        t_mask = pred_true_mask
                    else:
                        continue

                    fused_g = safe_make_expr(op_where, pred_expr, left_e.expr, right_e.expr)
                    if fused_g is None or fused_g in seen_exprs:
                        continue
                    seen_exprs.add(fused_g)
                    true_cnt = t_mask.bit_count()
                    false_cnt = k - true_cnt
                    min_branch_support = min(true_cnt, false_cnt)
                    tag = f"fuse_mode_g_minsup{min_branch_support}"
                    verified_g = _paid_verify_full_train(fused_g, handle, vm, baseline, tag)
                    if verified_g is None:
                        return discovered_winners
                    telemetry.paid_verifications += 1
                    if archive.insert(verified_g):
                        telemetry.archive_improvements += 1
                    if verified_g.train_passed:
                        telemetry.mode_g_train_hits += 1
                        discovered_winners.append(verified_g)
                        found_mode_g = True
                        break

        # Greedy m-way (up to 5 branches) STUN decision-list partition over remaining uncovered pairs
        if not found_mode_g and k >= 2 and len(subset_elites) >= 2:
            union_cov = 0
            for se in subset_elites:
                union_cov |= se.pair_pass_mask
            if union_cov == full_train_mask:
                rem = full_train_mask
                branches: list[tuple[ArcExpr, bool, ArcExpr, int]] = []
                leaf_expr: ArcExpr | None = None
                branch_counts: list[int] = []
                for _bstep in range(5):
                    direct = next(
                        (se for se in subset_elites if (se.pair_pass_mask & rem) == rem),
                        None,
                    )
                    if direct is not None:
                        leaf_expr = direct.expr
                        branch_counts.append(rem.bit_count())
                        break
                    best_split: tuple[int, ArcExpr, bool, ArcExpr, int] | None = None
                    for pe, pm in evaluated_predicates:
                        telemetry.screened_virtual += 1
                        for pol, sub_m in ((True, pm & rem), (False, (~pm) & rem)):
                            cnt = sub_m.bit_count()
                            if cnt == 0 or sub_m == rem:
                                continue
                            cov_e = next(
                                (se for se in subset_elites if (se.pair_pass_mask & sub_m) == sub_m),
                                None,
                            )
                            if cov_e is not None:
                                if best_split is None or cnt > best_split[0]:
                                    best_split = (cnt, pe, pol, cov_e.expr, sub_m)
                    if best_split is None:
                        break
                    cnt_s, pe_s, pol_s, e_s, sub_s = best_split
                    branches.append((pe_s, pol_s, e_s, cnt_s))
                    branch_counts.append(cnt_s)
                    rem &= ~sub_s

                if leaf_expr is not None and branches:
                    cur_dl: ArcExpr | None = leaf_expr
                    for pe_b, pol_b, e_b, _ in reversed(branches):
                        if cur_dl is None:
                            break
                        if pol_b:
                            cur_dl = safe_make_expr(op_where, pe_b, e_b, cur_dl)
                        else:
                            cur_dl = safe_make_expr(op_where, pe_b, cur_dl, e_b)
                    if cur_dl is not None and cur_dl not in seen_exprs:
                        seen_exprs.add(cur_dl)
                        min_sup_dl = min(branch_counts)
                        verified_dl = _paid_verify_full_train(
                            cur_dl, handle, vm, baseline, f"fuse_mode_g_minsup{min_sup_dl}"
                        )
                        if verified_dl is None:
                            return discovered_winners
                        telemetry.paid_verifications += 1
                        if archive.insert(verified_dl):
                            telemetry.archive_improvements += 1
                        if verified_dl.train_passed:
                            telemetry.mode_g_train_hits += 1
                            discovered_winners.append(verified_dl)

    return discovered_winners
