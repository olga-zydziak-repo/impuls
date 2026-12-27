"""Positive S0 control (`OracleWitness04`) for NOGA_04_ARC_CSD (blocked for `inventor/`).

Contains 10 genuine, general witness programs built exclusively from the 12 elementary `Gen0`
combinators (and `ArcMacro` compositions thereof) on tasks from `DEV_CALIB_20`. All 10 programs
achieve 100% on both `train` (`evaluate_train`) and `test` (`Noga04ArcJudge.submit` `exact_match@1 == 1`),
exercise all 12 `Gen0` combinators, and constructively cover all 4 required composition classes:
  (a) 2-axis slicing/cropping via double `slice_axis` or scaling via `resample_axis`,
  (b) composite 90-degree rotation / D4 symmetry from two calls of `axis_reorient`,
  (c) iterative propagation to a fixed point via `fixpoint` + `shift1`,
  (d) connected-component labeling (`coord_field` + `fixpoint` + `shift1` + `elem_minmax`)
      combined with `fiber_map` and `reduce_stat`.
"""

from __future__ import annotations

from judges.noga04_arc_judge import (
    ArcExpr,
    ArcMacro,
    call_macro,
    const_int,
    macro_arg,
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

REQUIRED_WITNESS_CLASSES_04: tuple[str, ...] = (
    "a_slice_or_resample",
    "b_d4_rot90_reorient",
    "c_fixpoint_propagation",
    "d_cc_fiber_reduce",
)

WITNESS_SLOT_IDS_04: tuple[str, ...] = (
    "DEV_00",
    "DEV_03",
    "DEV_04",
    "DEV_06",
    "DEV_08",
    "DEV_09",
    "DEV_12",
    "DEV_13",
    "DEV_15",
    "DEV_19",
)

WITNESS_CLASS_MAP_04: dict[str, tuple[str, ...]] = {
    "DEV_00": ("a_slice_or_resample", "c_fixpoint_propagation"),
    "DEV_03": ("a_slice_or_resample", "b_d4_rot90_reorient"),
    "DEV_04": ("b_d4_rot90_reorient",),
    "DEV_06": ("a_slice_or_resample", "c_fixpoint_propagation", "d_cc_fiber_reduce"),
    "DEV_08": ("c_fixpoint_propagation",),
    "DEV_09": ("b_d4_rot90_reorient", "c_fixpoint_propagation"),
    "DEV_12": ("c_fixpoint_propagation",),
    "DEV_13": ("c_fixpoint_propagation", "d_cc_fiber_reduce"),
    "DEV_15": ("c_fixpoint_propagation",),  # local morphological boundary classification
    "DEV_19": ("a_slice_or_resample", "b_d4_rot90_reorient"),
}


# ---------------------------------------------------------------------------
# Reusable Gen1 macros constructed strictly from the 12 Gen0 combinators
# ---------------------------------------------------------------------------

M_ROT90_CW = ArcMacro(
    "rot90_cw",
    1,
    op_axis_reorient(op_axis_reorient(macro_arg(0), "TRANSPOSE"), "FLIP_COL"),
    generation=1,
)

M_ROT90_CCW = ArcMacro(
    "rot90_ccw",
    1,
    op_axis_reorient(op_axis_reorient(macro_arg(0), "TRANSPOSE"), "FLIP_ROW"),
    generation=1,
)

M_ROT180 = ArcMacro(
    "rot180",
    1,
    op_axis_reorient(op_axis_reorient(macro_arg(0), "FLIP_ROW"), "FLIP_COL"),
    generation=1,
)

M_SLICE_2D = ArcMacro(
    "slice_2d",
    3,
    op_slice_axis(
        op_slice_axis(macro_arg(0), macro_arg(1), 0, True),
        macro_arg(2),
        1,
        True,
    ),
    generation=1,
)

M_FLOOD_ROW = ArcMacro(
    "flood_row",
    1,
    op_fixpoint(
        op_mask_logic(
            "OR",
            var_state(),
            op_mask_logic(
                "OR",
                op_shift1(var_state(), "LEFT", 0),
                op_shift1(var_state(), "RIGHT", 0),
            ),
        ),
        macro_arg(0),
    ),
    generation=1,
)

M_FLOOD_COL = ArcMacro(
    "flood_col",
    1,
    op_fixpoint(
        op_mask_logic(
            "OR",
            var_state(),
            op_mask_logic(
                "OR",
                op_shift1(var_state(), "UP", 0),
                op_shift1(var_state(), "DOWN", 0),
            ),
        ),
        macro_arg(0),
    ),
    generation=1,
)

_CC_NBR_MAX = op_elem_minmax(
    "MAX",
    op_elem_minmax("MAX", op_shift1(var_state(), "UP", 0), op_shift1(var_state(), "DOWN", 0)),
    op_elem_minmax("MAX", op_shift1(var_state(), "LEFT", 0), op_shift1(var_state(), "RIGHT", 0)),
)

M_CC_LABELS_4CONN = ArcMacro(
    "cc_labels_4conn",
    1,
    op_fixpoint(
        op_where(macro_arg(0), op_elem_minmax("MAX", var_state(), _CC_NBR_MAX), 0),
        op_where(macro_arg(0), op_coord_field(macro_arg(0), "LINEAR_ID_PLUS_1"), 0),
    ),
    generation=1,
)

_EXT_DILATE_1 = ArcMacro(
    "ext_dilate1",
    2,
    op_mask_logic(
        "AND",
        macro_arg(0),
        op_mask_logic(
            "OR",
            macro_arg(1),
            op_mask_logic(
                "OR",
                op_mask_logic(
                    "OR",
                    op_shift1(macro_arg(1), "UP", 1),
                    op_shift1(macro_arg(1), "DOWN", 1),
                ),
                op_mask_logic(
                    "OR",
                    op_shift1(macro_arg(1), "LEFT", 1),
                    op_shift1(macro_arg(1), "RIGHT", 1),
                ),
            ),
        ),
    ),
    generation=1,
)

_G0 = macro_arg(0)
_NZ0 = op_mask_logic("NOT", op_eq(_G0, 0))
_HAS_ORTHO = op_mask_logic(
    "OR",
    op_mask_logic("OR", op_shift1(_NZ0, "UP", 0), op_shift1(_NZ0, "DOWN", 0)),
    op_mask_logic("OR", op_shift1(_NZ0, "LEFT", 0), op_shift1(_NZ0, "RIGHT", 0)),
)
_HAS_UL = op_shift1(op_shift1(_NZ0, "DOWN", 0), "RIGHT", 0)
_SE_SPUR = op_mask_logic("AND", op_mask_logic("ANDNOT", _NZ0, _HAS_ORTHO), _HAS_UL)
_SE_RAY = op_fixpoint(
    op_mask_logic("OR", var_state(), op_shift1(op_shift1(var_state(), "DOWN", 0), "RIGHT", 0)),
    _SE_SPUR,
)
_FG_COLOR = op_reduce_stat(_G0, _NZ0, "MAX_VAL")
M_SHOOT_SE_RAY = ArcMacro("shoot_se_spur_ray", 1, op_where(_SE_RAY, _FG_COLOR, _G0), generation=1)


# ---------------------------------------------------------------------------
# Witness builders for 10 DEV_CALIB_20 tasks
# ---------------------------------------------------------------------------


def build_witness_dev_00() -> ArcExpr:
    """Split left/right subpanels across vertical color-1 bar via fixpoint+slice_axis; NOR->8."""
    x = var_input()
    sep = op_eq(x, 1)
    ge_sep = op_fixpoint(
        op_mask_logic("OR", var_state(), op_shift1(var_state(), "RIGHT", 0)),
        sep,
    )
    right_m = op_mask_logic("ANDNOT", ge_sep, sep)
    left_m = op_mask_logic("NOT", ge_sep)
    left_g = op_slice_axis(x, left_m, 1, True)
    right_g = op_slice_axis(x, right_m, 1, True)
    both_zero = op_mask_logic("AND", op_eq(left_g, 0), op_eq(right_g, 0))
    return op_where(both_zero, 8, 0)


def build_witness_dev_03() -> ArcExpr:
    """Stack FLIP_ROW(x) above x via 2x vertical resample_axis(TILE_AXIS) and coord_field."""
    x = var_input()
    tiled = op_resample_axis(x, 0, 2, "TILE_AXIS")
    flipped_tiled = op_resample_axis(op_axis_reorient(x, "FLIP_ROW"), 0, 2, "TILE_AXIS")
    max_r = op_resample_axis(
        op_reduce_stat(op_coord_field(x, "ROW"), None, "MAX_VAL"),
        0,
        2,
        "TILE_AXIS",
    )
    r_idx = op_coord_field(tiled, "ROW")
    is_top_half = op_eq(op_elem_minmax("MIN", r_idx, max_r), r_idx)
    return op_where(is_top_half, flipped_tiled, tiled)


def build_witness_dev_04() -> ArcExpr:
    """180-degree rotation constructed by composing two 90-degree CW rotations (TRANSPOSE + FLIP_COL)."""
    return call_macro(M_ROT90_CW, call_macro(M_ROT90_CW, var_input()))


def build_witness_dev_06() -> ArcExpr:
    """Connected-component block segmentation + fiber_map MOST_FREQ + 2-axis slice_2d compression."""
    x = var_input()
    nz = op_mask_logic("NOT", op_eq(x, 0))
    r_act = call_macro(M_FLOOD_ROW, nz)
    c_act = call_macro(M_FLOOD_COL, nz)
    blk = op_mask_logic("AND", r_act, c_act)
    cc = call_macro(M_CC_LABELS_4CONN, blk)
    fg_in_fiber = op_mask_logic("AND", var_fiber_mask(), nz)
    dom_col = op_reduce_stat(x, fg_in_fiber, "MOST_FREQ")
    filled = op_fiber_map(cc, 0, dom_col, "MASKED_WRITE")
    top_rows = op_mask_logic("ANDNOT", r_act, op_shift1(r_act, "DOWN", 0))
    left_cols = op_mask_logic("ANDNOT", c_act, op_shift1(c_act, "RIGHT", 0))
    return call_macro(M_SLICE_2D, filled, top_rows, left_cols)


def build_witness_dev_08() -> ArcExpr:
    """Boundary-seeded flood-fill via fixpoint+shift1(pad=1): exterior zeros->3, enclosed zeros->2."""
    x = var_input()
    is_zero = op_eq(x, 0)
    s1 = call_macro(_EXT_DILATE_1, is_zero, var_state())
    s2 = call_macro(_EXT_DILATE_1, is_zero, s1)
    s3 = call_macro(_EXT_DILATE_1, is_zero, s2)
    exterior = op_fixpoint(s3, op_where(is_zero, 0, 0))
    return op_where(is_zero, op_where(exterior, 3, 2), x)


def build_witness_dev_09() -> ArcExpr:
    """Diagonal corner-spur ray propagation conjugated across all four 90-degree D4 rotations."""
    x = var_input()
    r0 = call_macro(M_SHOOT_SE_RAY, x)
    r1 = call_macro(M_ROT90_CCW, call_macro(M_SHOOT_SE_RAY, call_macro(M_ROT90_CW, x)))
    r2 = call_macro(M_ROT180, call_macro(M_SHOOT_SE_RAY, call_macro(M_ROT180, x)))
    r3 = call_macro(M_ROT90_CW, call_macro(M_SHOOT_SE_RAY, call_macro(M_ROT90_CCW, x)))
    return op_elem_minmax("MAX", op_elem_minmax("MAX", r0, r1), op_elem_minmax("MAX", r2, r3))


def build_witness_dev_12() -> ArcExpr:
    """Row recoloring driven by column index of marker 5 propagated horizontally via fixpoint."""
    x = var_input()
    is5 = op_eq(x, 5)
    col = op_coord_field(x, "COL")
    c0 = call_macro(M_FLOOD_ROW, op_mask_logic("AND", is5, op_eq(col, 0)))
    c1 = call_macro(M_FLOOD_ROW, op_mask_logic("AND", is5, op_eq(col, 1)))
    return op_where(c0, 2, op_where(c1, 4, 3))


def build_witness_dev_13() -> ArcExpr:
    """4-connected component labeling + fiber_map + reduce_stat(COUNT_NONZERO_MOD10): size 1 -> 1."""
    x = var_input()
    fg = op_eq(x, 2)
    cc = call_macro(M_CC_LABELS_4CONN, fg)
    cnt = op_reduce_stat(var_fiber_mask(), var_fiber_mask(), "COUNT_NONZERO_MOD10")
    recol = op_where(op_eq(cnt, 1), 1, 2)
    return op_fiber_map(cc, 0, recol, "MASKED_WRITE")


def build_witness_dev_15() -> ArcExpr:
    """Morphological rectangle decomposition into interior (2), border edge (4), and corners (1)."""
    x = var_input()
    m = op_eq(x, 5)
    u = op_shift1(m, "DOWN", 0)
    d = op_shift1(m, "UP", 0)
    le = op_shift1(m, "RIGHT", 0)
    ri = op_shift1(m, "LEFT", 0)
    v_int = op_mask_logic("AND", u, d)
    h_int = op_mask_logic("AND", le, ri)
    interior = op_mask_logic("AND", v_int, h_int)
    edge_or_int = op_mask_logic("OR", v_int, h_int)
    recolored = op_where(interior, 2, op_where(edge_or_int, 4, 1))
    return op_where(m, recolored, 0)


def build_witness_dev_19() -> ArcExpr:
    """Alternating column parity row-swap built from FLIP_ROW + 2-axis resample_axis(TILE_AXIS)."""
    x = var_input()
    flipped = op_axis_reorient(x, "FLIP_ROW")
    two_cols = op_resample_axis(const_int(1), 1, 2, "REPEAT_CELL")
    odd_pair = op_shift1(two_cols, "RIGHT", 0)
    odd_cols_1d = op_resample_axis(odd_pair, 1, x, "TILE_AXIS")
    odd_cols_2d = op_resample_axis(odd_cols_1d, 0, x, "TILE_AXIS")
    return op_where(odd_cols_2d, flipped, x)


def build_all_witnesses_04() -> dict[str, ArcExpr]:
    """Return 10 constructive Gen0 witness programs keyed by DEV_CALIB_20 anonymous `slot_id`."""
    return {
        "DEV_00": build_witness_dev_00(),
        "DEV_03": build_witness_dev_03(),
        "DEV_04": build_witness_dev_04(),
        "DEV_06": build_witness_dev_06(),
        "DEV_08": build_witness_dev_08(),
        "DEV_09": build_witness_dev_09(),
        "DEV_12": build_witness_dev_12(),
        "DEV_13": build_witness_dev_13(),
        "DEV_15": build_witness_dev_15(),
        "DEV_19": build_witness_dev_19(),
    }
