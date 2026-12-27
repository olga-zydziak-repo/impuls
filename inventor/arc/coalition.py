"""ArcCoalitionArchive: behavioral niche archive protecting partial spatial & regime sub-implicants."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from judges.noga04_arc_judge import (
    ArcBudgetedVM,
    ArcExpr,
    ArcGrid,
    ArcTaskHandle,
    BudgetExceededError,
    compute_grid_cell_accuracy,
    compute_program_mdl,
    op_reduce_stat,
    var_input,
)


@dataclass(frozen=True, slots=True)
class TaskBaselineRef:
    """Paid reference baseline B_0(X_k) computed once per task via ArcBudgetedVM."""

    base_expr: ArcExpr | None
    base_grids: tuple[ArcGrid | None, ...]
    target_shapes: tuple[tuple[int, int], ...]
    total_delta_pixels: int


@dataclass(frozen=True, slots=True)
class ArcCoalitionEntry:
    """Evaluated partial or full candidate stored with its paid train outputs `(P(X_0)..P(X_{K-1}))`."""

    expr: ArcExpr
    outputs: tuple[ArcGrid, ...]
    train_passed: bool
    pair_pass_mask: int
    shape_match_mask: int
    all_shapes_match: bool
    clean_color_layer_mask: int
    delta_tp: int
    delta_fp: int
    delta_precision: float
    mean_acc: float
    mdl_nodes: float
    mdl_bits: float
    uses_fixpoint_or_macro: bool
    origin_tag: str = "search"


def calibrate_arc_task_baseline(
    handle: ArcTaskHandle,
    vm: ArcBudgetedVM,
) -> TaskBaselineRef:
    """Pay via ArcBudgetedVM to establish baseline grids B_0(X_k) for spatial delta accounting."""
    k = len(handle.train_pairs)
    target_shapes = tuple(out.shape for _, out in handle.train_pairs)

    id_expr = var_input()
    bg_expr = op_reduce_stat(var_input(), None, "MOST_FREQ")

    id_grids: list[ArcGrid] = []
    bg_grids: list[ArcGrid] = []
    id_acc_sum = 0.0
    bg_acc_sum = 0.0
    same_shape_all = all(inp.shape == out.shape for inp, out in handle.train_pairs)

    if same_shape_all and vm.remaining_calls >= 2 * k + 4:
        try:
            for idx in range(k):
                g_id, _, acc_id = vm.probe_pair(id_expr, idx)
                id_grids.append(g_id)
                id_acc_sum += acc_id
            for idx in range(k):
                g_bg, _, acc_bg = vm.probe_pair(bg_expr, idx)
                bg_grids.append(g_bg)
                bg_acc_sum += acc_bg
        except BudgetExceededError:
            same_shape_all = False

    if same_shape_all and len(id_grids) == k and len(bg_grids) == k:
        if id_acc_sum >= bg_acc_sum:
            chosen_expr: ArcExpr | None = id_expr
            chosen_grids: tuple[ArcGrid | None, ...] = tuple(id_grids)
        else:
            chosen_expr = bg_expr
            chosen_grids = tuple(bg_grids)
    else:
        chosen_expr = None
        chosen_grids = (None,) * k

    total_delta = 0
    for idx, (_, out) in enumerate(handle.train_pairs):
        b_grid = chosen_grids[idx]
        if b_grid is not None and b_grid.shape == out.shape:
            total_delta += sum(1 for a, b in zip(b_grid.cells, out.cells) if a != b)
        else:
            total_delta += sum(1 for v in out.cells if v != 0)

    return TaskBaselineRef(
        base_expr=chosen_expr,
        base_grids=chosen_grids,
        target_shapes=target_shapes,
        total_delta_pixels=max(1, total_delta),
    )


def build_coalition_entry(
    expr: ArcExpr,
    outputs: Sequence[ArcGrid],
    handle: ArcTaskHandle,
    baseline: TaskBaselineRef,
    *,
    origin_tag: str = "search",
) -> ArcCoalitionEntry:
    """Characterize an already-evaluated candidate against train targets and B_0(X_k) (0 vm_calls)."""
    out_tuple = tuple(outputs)
    pairs = handle.train_pairs
    k = len(pairs)

    pair_pass_mask = 0
    shape_match_mask = 0
    acc_sum = 0.0
    delta_tp = 0
    delta_fp = 0

    # Track per-color precision/recall across shape-matching pairs
    color_tp = [0] * 10
    color_fp = [0] * 10
    color_fn = [0] * 10

    for idx in range(k):
        pred = out_tuple[idx]
        target = pairs[idx][1]
        if pred == target:
            pair_pass_mask |= 1 << idx
            shape_match_mask |= 1 << idx
            acc_sum += 1.0
        else:
            acc_sum += compute_grid_cell_accuracy(pred, target)
            if pred.shape == target.shape:
                shape_match_mask |= 1 << idx

        if pred.shape == target.shape:
            b_grid = baseline.base_grids[idx]
            pc = pred.cells
            tc = target.cells
            if b_grid is not None and b_grid.shape == target.shape:
                bc = b_grid.cells
                for pi, ti, bi in zip(pc, tc, bc):
                    if pi != bi:
                        if pi == ti:
                            delta_tp += 1
                        else:
                            delta_fp += 1
            else:
                for pi, ti in zip(pc, tc):
                    if pi != 0:
                        if pi == ti:
                            delta_tp += 1
                        else:
                            delta_fp += 1

            for c in range(1, 10):
                p_cm = pred.color_mask(c)
                t_cm = target.color_mask(c)
                if p_cm or t_cm:
                    color_tp[c] += (p_cm & t_cm).bit_count()
                    color_fp[c] += (p_cm & (~t_cm)).bit_count()
                    color_fn[c] += ((~p_cm) & t_cm).bit_count()

    full_mask = (1 << k) - 1
    all_shapes_match = shape_match_mask == full_mask
    train_passed = pair_pass_mask == full_mask

    clean_color_layer_mask = 0
    if all_shapes_match:
        for c in range(1, 10):
            # Pure zero-FP sub-layer for target color c across all train pairs
            if color_tp[c] >= 1 and color_fp[c] == 0:
                clean_color_layer_mask |= 1 << c

    denom = delta_tp + delta_fp
    delta_precision = (delta_tp / denom) if denom > 0 else 0.0
    mdl = compute_program_mdl(expr)
    ops = expr.used_combinators(expand_macros=False)
    uses_fp_or_macro = ("fixpoint" in ops) or ("fiber_map" in ops) or bool(expr.collect_macros())

    return ArcCoalitionEntry(
        expr=expr,
        outputs=out_tuple,
        train_passed=train_passed,
        pair_pass_mask=pair_pass_mask,
        shape_match_mask=shape_match_mask,
        all_shapes_match=all_shapes_match,
        clean_color_layer_mask=clean_color_layer_mask,
        delta_tp=delta_tp,
        delta_fp=delta_fp,
        delta_precision=round(delta_precision, 6),
        mean_acc=round(acc_sum / max(1, k), 6),
        mdl_nodes=mdl["dag_nodes_with_macros"],
        mdl_bits=mdl["mdl_bits"],
        uses_fixpoint_or_macro=uses_fp_or_macro,
        origin_tag=origin_tag,
    )


class ArcCoalitionArchive:
    """MAP-Elites / lexicase style niche archive preserving complementary spatial & pair-subset elites."""

    def __init__(self, max_niches: int = 72) -> None:
        self.max_niches = max_niches
        self.niches: dict[tuple[int, int, int, int, bool], ArcCoalitionEntry] = {}
        self.total_insertions = 0
        self.spatial_sub_insertions = 0

    def _is_eligible(self, entry: ArcCoalitionEntry) -> bool:
        if entry.train_passed or entry.pair_pass_mask > 0:
            return True
        if not entry.all_shapes_match:
            return False
        if entry.clean_color_layer_mask > 0:
            return True
        if entry.delta_tp >= 1 and entry.delta_fp == 0:
            return True
        if entry.delta_tp >= 2 and entry.delta_precision >= 0.92:
            return True
        return False

    def _niche_key(self, entry: ArcCoalitionEntry) -> tuple[int, int, int, int, bool]:
        if entry.delta_tp <= 0:
            tp_bucket = 0
        elif entry.delta_tp <= 3:
            tp_bucket = 1
        elif entry.delta_tp <= 9:
            tp_bucket = 2
        elif entry.delta_tp <= 24:
            tp_bucket = 3
        else:
            tp_bucket = 4
        # Preserve spatially disjoint zero-FP layers (e.g., 4 D4-rotated rays of the same color & size!)
        spatial_sig = 0
        if entry.delta_fp == 0 and entry.delta_tp >= 1 and entry.outputs:
            g0 = entry.outputs[0]
            b_cells = g0.cells
            acc_h = 0
            for idx_c, val_c in enumerate(b_cells):
                if val_c != 0:
                    acc_h = ((acc_h * 131) + idx_c + 1) & 0xFFFF
            spatial_sig = acc_h & 0x1F
        return (
            entry.pair_pass_mask,
            entry.clean_color_layer_mask,
            tp_bucket,
            spatial_sig,
            entry.uses_fixpoint_or_macro,
        )

    def _entry_rank(self, entry: ArcCoalitionEntry) -> tuple[float, ...]:
        return (
            1.0 if entry.train_passed else 0.0,
            float(entry.clean_color_layer_mask > 0 and entry.delta_fp == 0),
            float(entry.delta_precision >= 0.98),
            round(entry.delta_precision, 3),
            float(entry.delta_tp),
            round(entry.mean_acc, 4),
            -entry.mdl_nodes,
            -entry.mdl_bits,
        )

    def insert(self, entry: ArcCoalitionEntry) -> bool:
        if not self._is_eligible(entry):
            return False
        key = self._niche_key(entry)
        existing = self.niches.get(key)
        if existing is not None:
            if self._entry_rank(entry) <= self._entry_rank(existing):
                return False
            self.niches[key] = entry
            self.total_insertions += 1
            return True

        if len(self.niches) >= self.max_niches:
            # Evict the lowest-ranked niche that does not cover a unique train pair bit
            worst_key = min(self.niches.keys(), key=lambda nk: self._entry_rank(self.niches[nk]))
            if self._entry_rank(entry) <= self._entry_rank(self.niches[worst_key]):
                return False
            del self.niches[worst_key]

        self.niches[key] = entry
        self.total_insertions += 1
        if entry.pair_pass_mask == 0 and (entry.delta_tp >= 2 or entry.clean_color_layer_mask > 0):
            self.spatial_sub_insertions += 1
        return True

    def sorted_elites(self) -> list[ArcCoalitionEntry]:
        return sorted(self.niches.values(), key=self._entry_rank, reverse=True)

    def best_Shape_anchor(self) -> ArcCoalitionEntry | None:
        shape_ok = [e for e in self.niches.values() if e.all_shapes_match]
        if not shape_ok:
            return None
        return max(shape_ok, key=lambda e: (e.mean_acc, -e.mdl_nodes))

    def summary_stats(self) -> dict[str, Any]:
        return {
            "active_niches": len(self.niches),
            "total_insertions": self.total_insertions,
            "spatial_sub_insertions": self.spatial_sub_insertions,
        }
