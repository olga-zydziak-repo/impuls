"""Minimal S_0 batch bitboard substrate with strict {-1, 0, 1} step deltas and elementary frame morphisms."""

from __future__ import annotations

from typing import Callable

from inventor.oie.contract import MAX_GRID_DIM, NUM_COLORS, BatchState, BitGrid, BudgetCounter

# Strict S_0 neighborhood steps: only orthogonal unit steps in {-1, 0, 1}
UNIT_STEP_DELTAS: tuple[tuple[int, int], ...] = (
    (-1, 0),
    (1, 0),
    (0, -1),
    (0, 1),
)

_ROW_MASK_CACHE: dict[tuple[int, int], tuple[int, int]] = {}
_MIRROR_ROW_INDEX: dict[tuple[int, int], tuple[int, ...]] = {}
_MIRROR_COL_INDEX: dict[tuple[int, int], tuple[int, ...]] = {}
_TRANSPOSE_INDEX: dict[tuple[int, int], tuple[int, ...]] = {}


def _edge_masks(height: int, width: int) -> tuple[int, int]:
    """Return (not_left_col_mask, not_right_col_mask) for bitboard horizontal shifts."""
    key = (height, width)
    cached = _ROW_MASK_CACHE.get(key)
    if cached is not None:
        return cached
    left_col = 0
    right_col = 0
    for r in range(height):
        base = r * width
        left_col |= 1 << base
        right_col |= 1 << (base + width - 1)
    full = (1 << (height * width)) - 1
    res = (full & ~left_col, full & ~right_col)
    _ROW_MASK_CACHE[key] = res
    return res


def _permute_grid_bits(grid: BitGrid, new_h: int, new_w: int, src_to_dst: tuple[int, ...]) -> BitGrid:
    """Remap active bitplanes according to precomputed cell index map."""
    planes = list((0,) * NUM_COLORS)
    active = grid.active_colors
    old_planes = grid.planes
    for c in range(NUM_COLORS):
        if not ((active >> c) & 1):
            continue
        m = old_planes[c]
        dst_m = 0
        while m:
            lsb = m & -m
            idx = lsb.bit_length() - 1
            dst_m |= 1 << src_to_dst[idx]
            m ^= lsb
        planes[c] = dst_m
    return BitGrid(new_h, new_w, tuple(planes))


def _shift_mask_unit(mask: int, height: int, width: int, dr: int, dc: int) -> int:
    """Shift a single bitplane by unit delta (dr, dc) with dr, dc in {-1, 0, 1}."""
    full = (1 << (height * width)) - 1
    if dr == -1 and dc == 0:
        return mask >> width
    if dr == 1 and dc == 0:
        return (mask << width) & full
    not_left, not_right = _edge_masks(height, width)
    if dr == 0 and dc == -1:
        return (mask & not_left) >> 1
    if dr == 0 and dc == 1:
        return ((mask & not_right) << 1) & full
    raise ValueError(f"Step delta {(dr, dc)} violates S_0 unit-step constraint.")


def _validate_unit_delta(dr: int, dc: int) -> None:
    if dr not in (-1, 0, 1) or dc not in (-1, 0, 1) or (abs(dr) + abs(dc)) != 1:
        raise ValueError(f"Invalid S_0 step delta ({dr}, {dc}); only orthogonal unit steps allowed.")


def op_shift_step(batch: BatchState, dr: int, dc: int, pad_color: int, budget: BudgetCounter) -> BatchState:
    """Shift all grids in batch by 1 orthogonal step (dr, dc) in {-1, 0, 1}."""
    _validate_unit_delta(dr, dc)
    budget.charge(1)
    out: list[BitGrid] = []
    for g in batch.grids:
        h, w = g.height, g.width
        full = g.full_mask
        active = g.active_colors
        planes = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        gp = g.planes
        covered = 0
        new_active = 0
        act = active
        while act:
            lsb = act & -act
            c = lsb.bit_length() - 1
            sm = _shift_mask_unit(gp[c], h, w, dr, dc)
            if sm:
                planes[c] = sm
                covered |= sm
                new_active |= lsb
            act ^= lsb
        empty = full & ~covered
        if empty:
            planes[pad_color] |= empty
            new_active |= 1 << pad_color
        out.append(BitGrid(h, w, tuple(planes), active_colors=new_active, full_mask=full))
    return BatchState(tuple(out))


def op_dilate_step(batch: BatchState, dr: int, dc: int, budget: BudgetCounter) -> BatchState:
    """Propagate non-zero colors 1 unit step in (dr, dc) into zero (background) cells."""
    _validate_unit_delta(dr, dc)
    budget.charge(1)
    out: list[BitGrid] = []
    for g in batch.grids:
        h, w = g.height, g.width
        zero_mask = g.planes[0]
        if not zero_mask:
            out.append(g)
            continue
        act = g.active_colors & ~1
        if not act:
            out.append(g)
            continue
        planes = list(g.planes)
        claimed = 0
        while act:
            lsb = act & -act
            c = lsb.bit_length() - 1
            grow = _shift_mask_unit(planes[c], h, w, dr, dc) & zero_mask & ~claimed
            if grow:
                planes[c] |= grow
                claimed |= grow
            act ^= lsb
        if not claimed:
            out.append(g)
        else:
            rem_zero = zero_mask & ~claimed
            planes[0] = rem_zero
            new_act = g.active_colors if rem_zero else (g.active_colors & ~1)
            out.append(BitGrid(h, w, tuple(planes), active_colors=new_act, full_mask=g.full_mask))
    return BatchState(tuple(out))


def op_recolor_one(batch: BatchState, src_color: int, dst_color: int, budget: BudgetCounter) -> BatchState:
    """Map symbol plane src_color into dst_color across batch."""
    budget.charge(1)
    if src_color == dst_color:
        return batch
    out: list[BitGrid] = []
    src_bit = 1 << src_color
    dst_bit = 1 << dst_color
    for g in batch.grids:
        if not (g.active_colors & src_bit):
            out.append(g)
            continue
        planes = list(g.planes)
        planes[dst_color] |= planes[src_color]
        planes[src_color] = 0
        new_act = (g.active_colors & ~src_bit) | dst_bit
        out.append(BitGrid(g.height, g.width, tuple(planes), active_colors=new_act, full_mask=g.full_mask))
    return BatchState(tuple(out))


def op_swap_colors(batch: BatchState, c1: int, c2: int, budget: BudgetCounter) -> BatchState:
    """Swap two symbol planes c1 and c2 across batch."""
    budget.charge(1)
    if c1 == c2:
        return batch
    out: list[BitGrid] = []
    b1 = 1 << c1
    b2 = 1 << c2
    both = b1 | b2
    for g in batch.grids:
        act = g.active_colors
        if not (act & both):
            out.append(g)
            continue
        planes = list(g.planes)
        planes[c1], planes[c2] = planes[c2], planes[c1]
        has1 = bool(act & b1)
        has2 = bool(act & b2)
        new_act = act & ~both
        if has1:
            new_act |= b2
        if has2:
            new_act |= b1
        out.append(BitGrid(g.height, g.width, tuple(planes), active_colors=new_act, full_mask=g.full_mask))
    return BatchState(tuple(out))


def op_keep_color(batch: BatchState, color: int, budget: BudgetCounter) -> BatchState:
    """Retain only plane `color`; clear all other cells to 0."""
    budget.charge(1)
    out: list[BitGrid] = []
    c_bit = 1 << color
    for g in batch.grids:
        keep = g.planes[color]
        planes = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        if color == 0:
            planes[0] = g.full_mask
            new_act = 1
        else:
            planes[color] = keep
            rem = g.full_mask & ~keep
            planes[0] = rem
            new_act = (c_bit if keep else 0) | (1 if rem else 0)
        out.append(BitGrid(g.height, g.width, tuple(planes), active_colors=new_act, full_mask=g.full_mask))
    return BatchState(tuple(out))


def op_mask_overlay(
    base_batch: BatchState,
    top_batch: BatchState,
    bg_color: int,
    budget: BudgetCounter,
) -> BatchState:
    """Overlay non-bg_color cells of top_batch onto base_batch (when dimensions match)."""
    budget.charge(1)
    out: list[BitGrid] = []
    bg_bit = 1 << bg_color
    for g_base, g_top in zip(base_batch.grids, top_batch.grids):
        if g_base.height != g_top.height or g_base.width != g_top.width:
            out.append(g_base)
            continue
        top_fg = g_top.full_mask & ~g_top.planes[bg_color]
        if not top_fg:
            out.append(g_base)
            continue
        inv_fg = g_base.full_mask & ~top_fg
        planes = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        bp = g_base.planes
        tp = g_top.planes
        union_act = g_base.active_colors | (g_top.active_colors & ~bg_bit)
        new_act = 0
        while union_act:
            lsb = union_act & -union_act
            c = lsb.bit_length() - 1
            val = bp[c] & inv_fg
            if c != bg_color:
                val |= tp[c]
            if val:
                planes[c] = val
                new_act |= lsb
            union_act ^= lsb
        out.append(BitGrid(g_base.height, g_base.width, tuple(planes), active_colors=new_act, full_mask=g_base.full_mask))
    return BatchState(tuple(out))


def op_mask_intersect(a_batch: BatchState, b_batch: BatchState, budget: BudgetCounter) -> BatchState:
    """Keep cells of a_batch where b_batch is also non-zero."""
    budget.charge(1)
    out: list[BitGrid] = []
    for ga, gb in zip(a_batch.grids, b_batch.grids):
        if ga.height != gb.height or ga.width != gb.width:
            out.append(ga)
            continue
        keep_mask = gb.nonzero_mask
        planes = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        nz_kept = 0
        new_act = 0
        act = ga.active_colors & ~1
        ap = ga.planes
        while act:
            lsb = act & -act
            c = lsb.bit_length() - 1
            m = ap[c] & keep_mask
            if m:
                planes[c] = m
                nz_kept |= m
                new_act |= lsb
            act ^= lsb
        rem = ga.full_mask & ~nz_kept
        if rem:
            planes[0] = rem
            new_act |= 1
        out.append(BitGrid(ga.height, ga.width, tuple(planes), active_colors=new_act, full_mask=ga.full_mask))
    return BatchState(tuple(out))


def op_mask_diff(a_batch: BatchState, b_batch: BatchState, budget: BudgetCounter) -> BatchState:
    """Keep cells of a_batch where b_batch is zero."""
    budget.charge(1)
    out: list[BitGrid] = []
    for ga, gb in zip(a_batch.grids, b_batch.grids):
        if ga.height != gb.height or ga.width != gb.width:
            out.append(ga)
            continue
        keep_mask = gb.planes[0]
        planes = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        nz_kept = 0
        new_act = 0
        act = ga.active_colors & ~1
        ap = ga.planes
        while act:
            lsb = act & -act
            c = lsb.bit_length() - 1
            m = ap[c] & keep_mask
            if m:
                planes[c] = m
                nz_kept |= m
                new_act |= lsb
            act ^= lsb
        rem = ga.full_mask & ~nz_kept
        if rem:
            planes[0] = rem
            new_act |= 1
        out.append(BitGrid(ga.height, ga.width, tuple(planes), active_colors=new_act, full_mask=ga.full_mask))
    return BatchState(tuple(out))


def op_frame_mirror_row(batch: BatchState, budget: BudgetCounter) -> BatchState:
    """Elementary frame morphism: reverse row order using O(H) bitboard row slices."""
    budget.tick(1)
    out: list[BitGrid] = []
    for g in batch.grids:
        h, w = g.height, g.width
        row_mask = (1 << w) - 1
        planes = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        act = g.active_colors
        gp = g.planes
        while act:
            lsb = act & -act
            c = lsb.bit_length() - 1
            m = gp[c]
            rev = 0
            for r in range(h):
                seg = (m >> (r * w)) & row_mask
                if seg:
                    rev |= seg << ((h - 1 - r) * w)
            planes[c] = rev
            act ^= lsb
        out.append(BitGrid(h, w, tuple(planes), active_colors=g.active_colors, full_mask=g.full_mask))
    return BatchState(tuple(out))


def op_frame_mirror_col(batch: BatchState, budget: BudgetCounter) -> BatchState:
    """Elementary frame morphism: reverse column order."""
    budget.charge(1)
    out: list[BitGrid] = []
    for g in batch.grids:
        key = (g.height, g.width)
        idx_map = _MIRROR_COL_INDEX.get(key)
        if idx_map is None:
            h, w = g.height, g.width
            idx_map = tuple(r * w + (w - 1 - c) for r in range(h) for c in range(w))
            _MIRROR_COL_INDEX[key] = idx_map
        out.append(_permute_grid_bits(g, g.height, g.width, idx_map))
    return BatchState(tuple(out))


def op_frame_transpose(batch: BatchState, budget: BudgetCounter) -> BatchState:
    """Elementary frame morphism: swap row and column axes."""
    budget.charge(1)
    out: list[BitGrid] = []
    for g in batch.grids:
        key = (g.height, g.width)
        idx_map = _TRANSPOSE_INDEX.get(key)
        if idx_map is None:
            h, w = g.height, g.width
            idx_map = tuple(c * h + r for r in range(h) for c in range(w))
            _TRANSPOSE_INDEX[key] = idx_map
        out.append(_permute_grid_bits(g, g.width, g.height, idx_map))
    return BatchState(tuple(out))


def op_axis_compact(batch: BatchState, axis: int, bg_color: int, budget: BudgetCounter) -> BatchState:
    """Elementary 1-axis morphism: remove slices along ONE axis that contain only bg_color."""
    if axis not in (0, 1):
        raise ValueError("axis must be 0 or 1")
    budget.charge(1)
    out: list[BitGrid] = []
    for g in batch.grids:
        rows = g.to_rows()
        if axis == 0:
            kept = [row for row in rows if any(v != bg_color for v in row)]
            out.append(BitGrid.from_rows(kept) if kept else g)
        else:
            w = g.width
            kept_cols = [c for c in range(w) if any(row[c] != bg_color for row in rows)]
            if not kept_cols or len(kept_cols) == w:
                out.append(g)
            else:
                out.append(BitGrid.from_rows([[row[c] for c in kept_cols] for row in rows]))
    return BatchState(tuple(out))


def op_axis_repeat(batch: BatchState, axis: int, factor: int, budget: BudgetCounter) -> BatchState:
    """Elementary 1-axis morphism: repeat cells along ONE axis by integer factor (result <= 30)."""
    if axis not in (0, 1) or not (2 <= factor <= 5):
        raise ValueError("Invalid axis or repeat factor")
    budget.charge(1)
    out: list[BitGrid] = []
    for g in batch.grids:
        if axis == 0:
            if g.height * factor > MAX_GRID_DIM:
                out.append(g)
                continue
            rows = g.to_rows()
            scaled = [row for row in rows for _ in range(factor)]
            out.append(BitGrid.from_rows(scaled))
        else:
            if g.width * factor > MAX_GRID_DIM:
                out.append(g)
                continue
            rows = g.to_rows()
            scaled = [[v for v in row for _ in range(factor)] for row in rows]
            out.append(BitGrid.from_rows(scaled))
    return BatchState(tuple(out))


def op_axis_tile(batch: BatchState, axis: int, factor: int, budget: BudgetCounter) -> BatchState:
    """Elementary 1-axis morphism: tile entire grid along ONE axis by integer factor (result <= 30)."""
    if axis not in (0, 1) or not (2 <= factor <= 5):
        raise ValueError("Invalid axis or tile factor")
    budget.charge(1)
    out: list[BitGrid] = []
    for g in batch.grids:
        if axis == 0:
            if g.height * factor > MAX_GRID_DIM:
                out.append(g)
                continue
            rows = g.to_rows()
            out.append(BitGrid.from_rows(rows * factor))
        else:
            if g.width * factor > MAX_GRID_DIM:
                out.append(g)
                continue
            rows = g.to_rows()
            out.append(BitGrid.from_rows([row * factor for row in rows]))
    return BatchState(tuple(out))


def op_stat_recolor_nz(batch: BatchState, mode: str, budget: BudgetCounter) -> BatchState:
    """Recolor all non-zero cells of each grid to its MOST_FREQ_NZ or LEAST_FREQ_NZ symbol."""
    budget.charge(1)
    out: list[BitGrid] = []
    for g in batch.grids:
        nz = g.nonzero_mask
        if not nz:
            out.append(g)
            continue
        counts = [(g.planes[c].bit_count(), c) for c in range(1, NUM_COLORS) if g.planes[c]]
        if not counts:
            out.append(g)
            continue
        if mode == "MOST_FREQ_NZ":
            target_c = max(counts, key=lambda pair: (pair[0], -pair[1]))[1]
        elif mode == "LEAST_FREQ_NZ":
            target_c = min(counts, key=lambda pair: (pair[0], pair[1]))[1]
        else:
            raise ValueError(f"Unknown stat mode: {mode}")
        planes = [0] * NUM_COLORS
        planes[0] = g.planes[0]
        planes[target_c] = nz
        out.append(BitGrid(g.height, g.width, tuple(planes)))
    return BatchState(tuple(out))


def op_axis_slice_mask(
    grid_batch: BatchState,
    mask_batch: BatchState,
    axis: int,
    keep_nonzero: bool,
    budget: BudgetCounter,
) -> BatchState:
    """Elementary 1-axis morphism: slice rows (axis=0) or columns (axis=1) selected by mask_batch."""
    if axis not in (0, 1):
        raise ValueError("axis must be 0 or 1")
    budget.tick(1)
    out: list[BitGrid] = []
    for g, m in zip(grid_batch.grids, mask_batch.grids):
        if axis == 0:
            if g.height != m.height:
                out.append(g)
                continue
            m_nz = m.nonzero_mask
            mw = m.width
            row_mask_base = (1 << mw) - 1
            kept_indices: list[int] = []
            for r in range(g.height):
                has_nz = bool((m_nz >> (r * mw)) & row_mask_base)
                if has_nz == keep_nonzero:
                    kept_indices.append(r)
            if not kept_indices or len(kept_indices) == g.height:
                out.append(g)
            else:
                rows = g.to_rows()
                out.append(BitGrid.from_rows([rows[r] for r in kept_indices]))
        else:
            if g.width != m.width:
                out.append(g)
                continue
            m_rows = m.to_rows()
            kept_cols: list[int] = []
            for c in range(g.width):
                has_nz = any(m_rows[r][c] != 0 for r in range(m.height))
                if has_nz == keep_nonzero:
                    kept_cols.append(c)
            if not kept_cols or len(kept_cols) == g.width:
                out.append(g)
            else:
                rows = g.to_rows()
                out.append(BitGrid.from_rows([[row[c] for c in kept_cols] for row in rows]))
    return BatchState(tuple(out))


def op_axis_repeat_to_ref(
    grid_batch: BatchState,
    ref_batch: BatchState,
    axis: int,
    budget: BudgetCounter,
) -> BatchState:
    """Elementary 1-axis morphism: proportionally resize grid_batch along ONE axis to match ref_batch."""
    if axis not in (0, 1):
        raise ValueError("axis must be 0 or 1")
    budget.tick(1)
    out: list[BitGrid] = []
    for g, ref in zip(grid_batch.grids, ref_batch.grids):
        if axis == 0:
            tgt = min(MAX_GRID_DIM, ref.height)
            cur = g.height
            if tgt <= 0 or tgt == cur:
                out.append(g)
                continue
            rows = g.to_rows()
            scaled = [rows[(i * cur) // tgt] for i in range(tgt)]
            out.append(BitGrid.from_rows(scaled))
        else:
            tgt = min(MAX_GRID_DIM, ref.width)
            cur = g.width
            if tgt <= 0 or tgt == cur:
                out.append(g)
                continue
            rows = g.to_rows()
            col_map = [(i * cur) // tgt for i in range(tgt)]
            scaled = [[row[c] for c in col_map] for row in rows]
            out.append(BitGrid.from_rows(scaled))
    return BatchState(tuple(out))


def op_axis_tile_to_ref(
    grid_batch: BatchState,
    ref_batch: BatchState,
    axis: int,
    budget: BudgetCounter,
) -> BatchState:
    """Elementary 1-axis morphism: cyclically tile grid_batch along ONE axis to match ref_batch."""
    if axis not in (0, 1):
        raise ValueError("axis must be 0 or 1")
    budget.tick(1)
    out: list[BitGrid] = []
    for g, ref in zip(grid_batch.grids, ref_batch.grids):
        if axis == 0:
            tgt = min(MAX_GRID_DIM, ref.height)
            cur = g.height
            if tgt <= 0 or tgt == cur:
                out.append(g)
                continue
            rows = g.to_rows()
            tiled = [rows[i % cur] for i in range(tgt)]
            out.append(BitGrid.from_rows(tiled))
        else:
            tgt = min(MAX_GRID_DIM, ref.width)
            cur = g.width
            if tgt <= 0 or tgt == cur:
                out.append(g)
                continue
            rows = g.to_rows()
            col_map = [i % cur for i in range(tgt)]
            tiled = [[row[c] for c in col_map] for row in rows]
            out.append(BitGrid.from_rows(tiled))
    return BatchState(tuple(out))


def op_first_nonzero_seed(batch: BatchState, budget: BudgetCounter) -> BatchState:
    """Select the single lowest-bit non-zero cell (nz & -nz) in each grid in its original color."""
    budget.tick(1)
    out: list[BitGrid] = []
    for g in batch.grids:
        nz = g.nonzero_mask
        if not nz:
            out.append(
                BitGrid(
                    g.height,
                    g.width,
                    (g.full_mask, 0, 0, 0, 0, 0, 0, 0, 0, 0),
                    active_colors=1,
                    full_mask=g.full_mask,
                )
            )
            continue
        lsb = nz & -nz
        planes = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        act = g.active_colors & ~1
        gp = g.planes
        found_c = 1
        while act:
            c_bit = act & -act
            c = c_bit.bit_length() - 1
            if gp[c] & lsb:
                found_c = c
                break
            act ^= c_bit
        planes[found_c] = lsb
        rem = g.full_mask & ~lsb
        planes[0] = rem
        new_act = (1 << found_c) | (1 if rem else 0)
        out.append(BitGrid(g.height, g.width, tuple(planes), active_colors=new_act, full_mask=g.full_mask))
    return BatchState(tuple(out))


def op_grow_step_masked(
    seed_batch: BatchState,
    mask_batch: BatchState,
    dr: int,
    dc: int,
    budget: BudgetCounter,
) -> BatchState:
    """Grow seed_batch by 1 orthogonal unit step (|dr|+|dc|==1) intersected with non-zero mask_batch."""
    _validate_unit_delta(dr, dc)
    budget.tick(1)
    out: list[BitGrid] = []
    for gs, gm in zip(seed_batch.grids, mask_batch.grids):
        if gs.height != gm.height or gs.width != gm.width:
            out.append(gs)
            continue
        seed_nz = gs.nonzero_mask
        if not seed_nz:
            out.append(gs)
            continue
        shifted = _shift_mask_unit(seed_nz, gs.height, gs.width, dr, dc)
        newly = shifted & gm.nonzero_mask & ~seed_nz
        if not newly:
            out.append(gs)
            continue
        planes = list(gs.planes)
        new_act = gs.active_colors
        act_m = gm.active_colors & ~1
        mp = gm.planes
        while act_m:
            c_bit = act_m & -act_m
            c = c_bit.bit_length() - 1
            add_bits = mp[c] & newly
            if add_bits:
                planes[c] |= add_bits
                new_act |= c_bit
            act_m ^= c_bit
        rem_zero = planes[0] & ~newly
        planes[0] = rem_zero
        if rem_zero:
            new_act |= 1
        else:
            new_act &= ~1
        out.append(BitGrid(gs.height, gs.width, tuple(planes), active_colors=new_act, full_mask=gs.full_mask))
    return BatchState(tuple(out))


def op_iter_fixpoint(
    step_fn: Callable[[BatchState, BudgetCounter], BatchState],
    init_batch: BatchState,
    max_steps: int,
    budget: BudgetCounter,
) -> BatchState:
    """Iterate step_fn until fixed point or max_steps (capped at 32 for 30x30 grids)."""
    cur = init_batch
    capped = min(max_steps, 32)
    for _ in range(capped):
        budget.tick(1)
        nxt = step_fn(cur, budget)
        if nxt.signature == cur.signature:
            return cur
        cur = nxt
    return cur


def op_map_color_carriers(
    batch: BatchState,
    body_fn: Callable[[BatchState, BudgetCounter], BatchState],
    budget: BudgetCounter,
) -> BatchState:
    """Project each non-zero color carrier separately, apply body_fn, and overlay results."""
    budget.charge(1)
    active_union = 0
    for g in batch.grids:
        active_union |= g.active_colors & ~1
    if not active_union:
        return batch
    accum = BatchState(
        tuple(BitGrid(g.height, g.width, (g.full_mask,) + (0,) * (NUM_COLORS - 1)) for g in batch.grids)
    )
    for c in range(1, NUM_COLORS):
        if not ((active_union >> c) & 1):
            continue
        carrier = op_keep_color(batch, c, budget)
        transformed = body_fn(carrier, budget)
        accum = op_mask_overlay(accum, transformed, 0, budget)
    return accum
