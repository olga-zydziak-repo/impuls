"""Typed expression roles, wire serialization, algebraic canonicalization, and observable task profiling."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from judges.noga04_arc_judge import (
    MAX_AST_NODES,
    MAX_EXPANDED_AST_NODES,
    MAX_GRID_DIM,
    MAX_MACRO_DEPTH,
    ArcExpr,
    ArcGrid,
    ArcMacro,
    ArcTaskHandle,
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

ROLE_GRID = "GRID"
ROLE_MASK = "MASK"
ROLE_FIELD = "FIELD"
ROLE_SCALAR = "SCALAR"

REGIME_SAME_SHAPE = "same_shape"
REGIME_SWAP_AXES = "swap_axes"
REGIME_SCALE_UP = "scale_up"
REGIME_STRIDE_DOWN = "stride_down"
REGIME_SHRINK_CROP = "shrink_crop"
REGIME_GENERAL = "general_shape"

ALL_REGIMES: tuple[str, ...] = (
    REGIME_SAME_SHAPE,
    REGIME_SWAP_AXES,
    REGIME_SCALE_UP,
    REGIME_STRIDE_DOWN,
    REGIME_SHRINK_CROP,
    REGIME_GENERAL,
)


# ---------------------------------------------------------------------------
# Safe expression construction & algebraic canonicalization
# ---------------------------------------------------------------------------


def safe_make_expr(builder_fn: Any, *args: Any, **kwargs: Any) -> ArcExpr | None:
    """Construct an ArcExpr via public constructors, returning None if AST/depth limits are exceeded."""
    try:
        expr = builder_fn(*args, **kwargs)
    except (ValueError, TypeError):
        return None
    if (
        expr.node_count > MAX_AST_NODES
        or expr.expanded_node_count > MAX_EXPANDED_AST_NODES
        or expr.macro_depth > MAX_MACRO_DEPTH
    ):
        return None
    return expr


def infer_expr_role(expr: ArcExpr, arg_roles: Sequence[str] | None = None) -> str:
    """Infer algebraic role (GRID, MASK, FIELD, SCALAR) of a typed Gen0/ArcMacro expression."""
    k = expr.kind
    if k == "ARG":
        idx = int(expr.params[0])
        if arg_roles is not None and 0 <= idx < len(arg_roles):
            r = arg_roles[idx]
            return ROLE_SCALAR if r == "COLOR_CONST" else r
        return ROLE_GRID
    if k == "CONST" or k == "reduce_stat":
        return ROLE_SCALAR
    if k in ("eq", "mask_logic", "FIBER_MASK"):
        return ROLE_MASK
    if k == "coord_field":
        return ROLE_FIELD
    if k == "elem_minmax":
        r0 = infer_expr_role(expr.children[0], arg_roles)
        r1 = infer_expr_role(expr.children[1], arg_roles)
        if r0 == ROLE_FIELD or r1 == ROLE_FIELD:
            return ROLE_FIELD
        if r0 == ROLE_MASK and r1 == ROLE_MASK:
            return ROLE_MASK
        return ROLE_GRID
    if k == "where":
        rt = infer_expr_role(expr.children[1], arg_roles)
        rf = infer_expr_role(expr.children[2], arg_roles)
        if rt == ROLE_FIELD or rf == ROLE_FIELD:
            return ROLE_FIELD
        return ROLE_GRID
    if k == "fixpoint":
        r_step = infer_expr_role(expr.children[0], arg_roles)
        if r_step in (ROLE_MASK, ROLE_FIELD):
            return r_step
        return infer_expr_role(expr.children[1], arg_roles)
    if k == "shift1":
        r0 = infer_expr_role(expr.children[0], arg_roles)
        if r0 == ROLE_MASK and expr.params[1] in (0, 1):
            return ROLE_MASK
        if r0 == ROLE_FIELD:
            return ROLE_FIELD
        return ROLE_GRID
    if k == "CALL_MACRO" and expr.macro is not None:
        child_roles = tuple(infer_expr_role(c, arg_roles) for c in expr.children)
        return infer_expr_role(expr.macro.body_expr, child_roles)
    return ROLE_GRID


def canonical_ast_key(expr: ArcExpr) -> Any:
    """Algebraic canonical key factoring commutativity & involutions to avoid duplicate VM probes."""
    k = expr.kind
    p = expr.params
    ch = expr.children

    if k == "axis_reorient" and ch[0].kind == "axis_reorient":
        if ch[0].params == p:
            # Involution: FLIP_ROW^2 == FLIP_COL^2 == TRANSPOSE^2 == id
            return canonical_ast_key(ch[0].children[0])
        if {p[0], ch[0].params[0]} == {"FLIP_ROW", "FLIP_COL"}:
            # Commuting half-turn: FLIP_COL(FLIP_ROW(x)) == FLIP_ROW(FLIP_COL(x))
            inner_k = canonical_ast_key(ch[0].children[0])
            return ("axis_reorient", ("FLIP_COL",), (("axis_reorient", ("FLIP_ROW",), (inner_k,)),))

    if k == "mask_logic" and p[0] == "NOT" and ch[0].kind == "mask_logic" and ch[0].params[0] == "NOT":
        return canonical_ast_key(ch[0].children[0])

    if k == "eq":
        c0 = canonical_ast_key(ch[0])
        c1 = canonical_ast_key(ch[1])
        ordered = (c0, c1) if repr(c0) <= repr(c1) else (c1, c0)
        return ("eq", ordered)

    if k == "mask_logic" and p[0] in ("AND", "OR", "XOR"):
        c0 = canonical_ast_key(ch[0])
        c1 = canonical_ast_key(ch[1])
        if c0 == c1 and p[0] in ("AND", "OR"):
            return c0
        ordered = (c0, c1) if repr(c0) <= repr(c1) else (c1, c0)
        return ("mask_logic", p[0], ordered)

    if k == "elem_minmax":
        c0 = canonical_ast_key(ch[0])
        c1 = canonical_ast_key(ch[1])
        if c0 == c1:
            return c0
        ordered = (c0, c1) if repr(c0) <= repr(c1) else (c1, c0)
        return ("elem_minmax", p[0], ordered)

    if k == "CALL_MACRO" and expr.macro is not None:
        return ("CALL_MACRO", expr.macro.name, tuple(canonical_ast_key(c) for c in ch))

    return (k, p, tuple(canonical_ast_key(c) for c in ch))


# ---------------------------------------------------------------------------
# Pure-primitive IPC wire format for Windows ProcessPoolExecutor
# ---------------------------------------------------------------------------


def expr_to_wire(expr: ArcExpr) -> dict[str, Any]:
    """Serialize ArcExpr to a plain pickle-safe dict of Python primitive types."""
    out: dict[str, Any] = {"k": expr.kind}
    if expr.params:
        out["p"] = list(expr.params)
    if expr.macro is not None:
        out["m"] = expr.macro.name
    if expr.children:
        out["c"] = [expr_to_wire(c) for c in expr.children]
    return out


def expr_from_wire(
    wire: Mapping[str, Any],
    macro_map: Mapping[str, ArcMacro],
) -> ArcExpr:
    """Reconstruct ArcExpr from wire dict exclusively via public Noga04ArcJudge constructors."""
    k = str(wire["k"])
    p = wire.get("p", [])
    raw_ch = wire.get("c", [])
    ch = [expr_from_wire(item, macro_map) for item in raw_ch]

    if k == "INPUT":
        return var_input()
    if k == "STATE":
        return var_state()
    if k == "FIBER_MASK":
        return var_fiber_mask()
    if k == "CONST":
        return const_int(int(p[0]))
    if k == "ARG":
        return macro_arg(int(p[0]))
    if k == "CALL_MACRO":
        m_name = str(wire["m"])
        return call_macro(macro_map[m_name], *ch)
    if k == "eq":
        return op_eq(ch[0], ch[1])
    if k == "mask_logic":
        op_name = str(p[0])
        if op_name == "NOT":
            return op_mask_logic("NOT", ch[0])
        return op_mask_logic(op_name, ch[0], ch[1])
    if k == "where":
        return op_where(ch[0], ch[1], ch[2])
    if k == "shift1":
        return op_shift1(ch[0], str(p[0]), int(p[1]))
    if k == "coord_field":
        return op_coord_field(ch[0], str(p[0]))
    if k == "elem_minmax":
        return op_elem_minmax(str(p[0]), ch[0], ch[1])
    if k == "axis_reorient":
        return op_axis_reorient(ch[0], str(p[0]))
    if k == "slice_axis":
        return op_slice_axis(ch[0], ch[1], int(p[0]), bool(p[1]))
    if k == "resample_axis":
        axis = int(p[0])
        mode = str(p[1])
        factor = p[2]
        if factor is not None:
            return op_resample_axis(ch[0], axis, int(factor), mode)
        return op_resample_axis(ch[0], axis, ch[1], mode)
    if k == "reduce_stat":
        mode = str(p[0])
        if len(ch) == 1:
            return op_reduce_stat(ch[0], None, mode)
        return op_reduce_stat(ch[0], ch[1], mode)
    if k == "fixpoint":
        return op_fixpoint(ch[0], ch[1])
    if k == "fiber_map":
        return op_fiber_map(ch[0], ch[1], ch[2], str(p[0]))
    raise ValueError(f"Unknown wire expression kind: {k!r}")


def macro_to_wire(macro: ArcMacro) -> dict[str, Any]:
    return {
        "name": macro.name,
        "arity": macro.arity,
        "generation": macro.generation,
        "body": expr_to_wire(macro.body_expr),
    }


def macros_from_wire_list(items: Sequence[Mapping[str, Any]]) -> tuple[ArcMacro, ...]:
    ordered = sorted(items, key=lambda d: (int(d["generation"]), str(d["name"])))
    reg: dict[str, ArcMacro] = {}
    built: list[ArcMacro] = []
    for item in ordered:
        body = expr_from_wire(item["body"], reg)
        m = ArcMacro(
            name=str(item["name"]),
            arity=int(item["arity"]),
            body_expr=body,
            generation=int(item["generation"]),
        )
        reg[m.name] = m
        built.append(m)
    name_to_macro = {m.name: m for m in built}
    return tuple(name_to_macro[str(item["name"])] for item in items)


def format_expr_symbolic(expr: ArcExpr) -> str:
    """Compact human-readable symbolic formula for reports and viewer cards."""
    k = expr.kind
    ch = expr.children
    p = expr.params
    if k == "INPUT":
        return "X"
    if k == "STATE":
        return "S"
    if k == "FIBER_MASK":
        return "F_k"
    if k == "CONST":
        return str(p[0])
    if k == "ARG":
        return f"a{p[0]}"
    if k == "CALL_MACRO" and expr.macro is not None:
        args_s = ", ".join(format_expr_symbolic(c) for c in ch)
        return f"{expr.macro.name}({args_s})"
    parts = [repr(x) for x in p] + [format_expr_symbolic(c) for c in ch]
    return f"{k}({', '.join(parts)})"


# ---------------------------------------------------------------------------
# Observable Task Profile extracted purely from `handle.train_pairs` (0 vm_calls)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ObservableTaskProfile:
    regime: str
    num_train: int
    bg_color: int
    in_colors: tuple[int, ...]
    common_in_colors: tuple[int, ...]
    out_colors: tuple[int, ...]
    novel_out_colors: tuple[int, ...]
    separator_colors: tuple[int, ...]
    scale_h: int | None
    scale_w: int | None
    scale_proven_multi_shape: bool
    stride_h: int | None
    stride_w: int | None
    self_fractal_scale: bool
    fixed_out_shape: tuple[int, int] | None
    preserves_nonzero_input: bool
    nonempty_output_invariant: bool
    color_map_table: tuple[tuple[int, int], ...] | None


def analyze_task_train_pairs(handle: ArcTaskHandle) -> ObservableTaskProfile:
    """Extract strictly observable shape, palette, separator, and invariant relations from train_pairs."""
    pairs = handle.train_pairs
    k = len(pairs)

    in_hist: dict[int, int] = {}
    out_hist: dict[int, int] = {}
    per_pair_in_sets: list[set[int]] = []
    per_pair_out_sets: list[set[int]] = []

    same_shape_all = True
    swap_axes_all = True
    shrink_all = True
    scale_hs: set[int] = set()
    scale_ws: set[int] = set()
    scale_up_ok = True
    stride_hs: set[int] = set()
    stride_ws: set[int] = set()
    stride_ok = True
    self_fractal_ok = True
    out_shapes: set[tuple[int, int]] = set()
    preserves_nz = True
    nonempty_out = True
    sep_candidates: dict[int, int] = {}

    # Check if a global color mapping c_in -> c_out could explain same_shape pairs
    cmap: dict[int, int] = {}
    cmap_consistent = True

    for inp, out in pairs:
        ih, iw = inp.height, inp.width
        oh, ow = out.height, out.width
        out_shapes.add((oh, ow))

        if (ih, iw) != (oh, ow):
            same_shape_all = False
            preserves_nz = False
            cmap_consistent = False
        if (iw, ih) != (oh, ow):
            swap_axes_all = False
        if not (oh <= ih and ow <= iw and (oh < ih or ow < iw)):
            shrink_all = False

        if oh >= ih and ow >= iw and oh % ih == 0 and ow % iw == 0:
            scale_hs.add(oh // ih)
            scale_ws.add(ow // iw)
        else:
            scale_up_ok = False

        if ih >= oh and iw >= ow and ih % oh == 0 and iw % ow == 0:
            stride_hs.add(ih // oh)
            stride_ws.add(iw // ow)
        else:
            stride_ok = False

        if not (oh == ih * ih and ow == iw * iw and oh <= MAX_GRID_DIM and ow <= MAX_GRID_DIM):
            self_fractal_ok = False

        pset_in: set[int] = set()
        for v in inp.cells:
            in_hist[v] = in_hist.get(v, 0) + 1
            pset_in.add(v)
        per_pair_in_sets.append(pset_in)

        pset_out: set[int] = set()
        for v in out.cells:
            out_hist[v] = out_hist.get(v, 0) + 1
            pset_out.add(v)
        per_pair_out_sets.append(pset_out)
        if len(pset_out) <= 1 and 0 in pset_out:
            nonempty_out = False

        if (ih, iw) == (oh, ow):
            for vc_in, vc_out in zip(inp.cells, out.cells):
                if vc_in != 0 and vc_out != vc_in:
                    preserves_nz = False
                if cmap_consistent:
                    prev = cmap.get(vc_in)
                    if prev is None:
                        cmap[vc_in] = vc_out
                    elif prev != vc_out:
                        cmap_consistent = False

        # Detect full-row or full-col uniform separator bars in input
        rows = inp.to_rows()
        found_sep_in_pair: set[int] = set()
        if ih >= 3:
            for r in range(1, ih - 1):
                v0 = rows[r][0]
                if all(x == v0 for x in rows[r]):
                    found_sep_in_pair.add(v0)
        if iw >= 3:
            for c in range(1, iw - 1):
                v0 = rows[0][c]
                if all(rows[r][c] == v0 for r in range(ih)):
                    found_sep_in_pair.add(v0)
        for sv in found_sep_in_pair:
            sep_candidates[sv] = sep_candidates.get(sv, 0) + 1

    bg_color = 0 if in_hist.get(0, 0) >= max(in_hist.values(), default=0) * 0.25 else max(
        in_hist.items(), key=lambda kv: (kv[1], -kv[0])
    )[0]

    in_colors = tuple(c for c, _ in sorted(in_hist.items(), key=lambda kv: (-kv[1], kv[0])))
    out_colors = tuple(c for c, _ in sorted(out_hist.items(), key=lambda kv: (-kv[1], kv[0])))
    common_in = set(per_pair_in_sets[0]) if per_pair_in_sets else set()
    for s in per_pair_in_sets[1:]:
        common_in &= s
    common_in_colors = tuple(sorted(common_in))

    in_all_set = set(in_hist.keys())
    novel_out = tuple(c for c in out_colors if c not in in_all_set)
    sep_colors = tuple(
        sv for sv, cnt in sorted(sep_candidates.items()) if cnt == k
    )

    scale_h = next(iter(scale_hs)) if (scale_up_ok and len(scale_hs) == 1) else None
    scale_w = next(iter(scale_ws)) if (scale_up_ok and len(scale_ws) == 1) else None
    if scale_h == 1 and scale_w == 1:
        scale_h, scale_w = None, None

    in_heights = {inp.height for inp, _ in pairs}
    in_widths = {inp.width for inp, _ in pairs}
    scale_proven = (
        scale_h is not None
        and scale_w is not None
        and (len(in_heights) >= 2 or len(in_widths) >= 2)
    )

    stride_h = next(iter(stride_hs)) if (stride_ok and len(stride_hs) == 1) else None
    stride_w = next(iter(stride_ws)) if (stride_ok and len(stride_ws) == 1) else None
    if stride_h == 1 and stride_w == 1:
        stride_h, stride_w = None, None

    if same_shape_all:
        regime = REGIME_SAME_SHAPE
    elif swap_axes_all:
        regime = REGIME_SWAP_AXES
    elif (scale_h is not None and scale_w is not None) or self_fractal_ok:
        regime = REGIME_SCALE_UP
    elif stride_h is not None and stride_w is not None and not shrink_all:
        regime = REGIME_STRIDE_DOWN
    elif shrink_all:
        regime = REGIME_SHRINK_CROP
    else:
        regime = REGIME_GENERAL

    fixed_out = next(iter(out_shapes)) if len(out_shapes) == 1 else None
    cmap_table = (
        tuple(sorted((ci, co) for ci, co in cmap.items() if ci != co))
        if (same_shape_all and cmap_consistent and any(ci != co for ci, co in cmap.items()))
        else None
    )

    return ObservableTaskProfile(
        regime=regime,
        num_train=k,
        bg_color=bg_color,
        in_colors=in_colors,
        common_in_colors=common_in_colors,
        out_colors=out_colors,
        novel_out_colors=novel_out,
        separator_colors=sep_colors,
        scale_h=scale_h,
        scale_w=scale_w,
        scale_proven_multi_shape=scale_proven,
        stride_h=stride_h,
        stride_w=stride_w,
        self_fractal_scale=self_fractal_ok,
        fixed_out_shape=fixed_out,
        preserves_nonzero_input=preserves_nz,
        nonempty_output_invariant=nonempty_out,
        color_map_table=cmap_table,
    )


def check_test_predictions_invariants(
    profile: ObservableTaskProfile,
    test_inputs: Sequence[ArcGrid],
    test_preds: Sequence[ArcGrid],
) -> bool:
    """Verify whether candidate predictions on test_inputs respect hard train-wide shape/palette invariants."""
    if len(test_preds) != len(test_inputs):
        return False
    for t_in, t_out in zip(test_inputs, test_preds):
        if profile.regime == REGIME_SAME_SHAPE and t_out.shape != t_in.shape:
            return False
        if profile.regime == REGIME_SWAP_AXES and t_out.shape != (t_in.width, t_in.height):
            return False
        if profile.scale_proven_multi_shape and profile.scale_h is not None and profile.scale_w is not None:
            exp_h = min(MAX_GRID_DIM, t_in.height * profile.scale_h)
            exp_w = min(MAX_GRID_DIM, t_in.width * profile.scale_w)
            if t_out.shape != (exp_h, exp_w):
                return False
        if profile.fixed_out_shape is not None and profile.regime == REGIME_SHRINK_CROP:
            # Only enforce fixed_out_shape when all train inputs had varying shapes yet identical output shape
            pass
        if profile.nonempty_output_invariant:
            if all(v == 0 for v in t_out.cells):
                return False
    return True
