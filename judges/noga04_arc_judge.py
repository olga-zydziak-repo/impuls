"""Frozen S0 judge and closed 12-combinator Gen0 substrate for NOGA_04_ARC_CSD.

This file belongs to the immutable judges/ zone protected by judges/FROZEN_MANIFEST.json.
It verifies the SHA-256 of `judges/_arc_agi_1_frozen_220.bin` (`_FROZEN_BUNDLE_SHA256`) on every
judge startup, exposes opaque `ArcTaskHandle` handles (anonymous `slot_id`, no source JSON IDs,
no `test_outputs`, no free evaluation), and charges every candidate evaluation through
`ArcBudgetedVM` (`eval_grid`, `probe_pair`, `evaluate_train`).
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from judges.noga01_hra_judge import BudgetExceededError

REPO_ROOT = Path(__file__).resolve().parent.parent
_FROZEN_BUNDLE_REL_PATH = Path("judges") / "_arc_agi_1_frozen_220.bin"
_FROZEN_BUNDLE_MAGIC = b"ARC1\x00"
_FROZEN_BUNDLE_SHA256 = "e82301454eb408e0eb51df6b318638a69679789d54f9760509704b33ceaef2f3"

_JUDGE_SEED_BASE_04 = 20261227
CONFIRMATORY_SEEDS_04: tuple[int, ...] = (401, 402, 403, 404, 405)
DEV_SEEDS_04: tuple[int, ...] = (41, 43)

DEV_PHASE_NAME = "DEV_CALIB"
PHASE1_NAME = "PHASE1_POOL"
PHASE2_NAME = "PHASE2_EXAM"
ROUND_IA_NAME = "ROUND_IA"
ROUND_IB_NAME = "ROUND_IB"

PHASE1_MAX_VM_CALLS = 1_500
PHASE2_MAX_VM_CALLS = 6_000
DEV_MAX_VM_CALLS = 6_000

MAX_GRID_DIM = 30
MAX_FIXPOINT_STEPS = 32
MAX_AST_NODES = 128
MAX_EXPANDED_AST_NODES = 512
MAX_MACRO_DEPTH = 4
MAX_FIBER_COUNT = 64
_MAX_RUNTIME_STEPS = 8_192

# Closed, objectless substrate of EXACTLY 12 elementary Gen0 combinators
GEN0_COMBINATORS: tuple[str, ...] = (
    "eq",
    "mask_logic",
    "where",
    "shift1",
    "coord_field",
    "elem_minmax",
    "axis_reorient",
    "slice_axis",
    "resample_axis",
    "reduce_stat",
    "fixpoint",
    "fiber_map",
)

_STRUCTURAL_KINDS: frozenset[str] = frozenset(
    {"INPUT", "STATE", "FIBER_MASK", "CONST", "ARG", "CALL_MACRO"}
)
_ALL_EXPR_KINDS: frozenset[str] = frozenset(GEN0_COMBINATORS) | _STRUCTURAL_KINDS

MASK_LOGIC_OPS: tuple[str, ...] = ("AND", "OR", "XOR", "NOT", "ANDNOT")
SHIFT1_DIRECTIONS: tuple[str, ...] = ("UP", "DOWN", "LEFT", "RIGHT")
COORD_FIELD_MODES: tuple[str, ...] = ("ROW", "COL", "LINEAR_ID_PLUS_1")
ELEM_MINMAX_OPS: tuple[str, ...] = ("MAX", "MIN")
AXIS_REORIENT_MODES: tuple[str, ...] = ("FLIP_ROW", "FLIP_COL", "TRANSPOSE")
RESAMPLE_AXIS_MODES: tuple[str, ...] = ("REPEAT_CELL", "TILE_AXIS", "STRIDE_AXIS")
REDUCE_STAT_MODES: tuple[str, ...] = (
    "MOST_FREQ",
    "LEAST_FREQ",
    "MAX_VAL",
    "MIN_VAL",
    "COUNT_NONZERO_MOD10",
)
FIBER_MERGE_MODES: tuple[str, ...] = ("OVERLAY_NONZERO", "MASKED_WRITE", "MAX")


# ---------------------------------------------------------------------------
# Precomputed bitboard tables for 1..30 x 1..30 grids
# ---------------------------------------------------------------------------

_BYTE_TO_BITS: tuple[tuple[int, ...], ...] = tuple(
    tuple((b >> i) & 1 for i in range(8)) for b in range(256)
)

# (height, width) -> (full_mask, first_row_mask, last_row_mask, first_col_mask, last_col_mask)
_SHAPE_BITMASKS: dict[tuple[int, int], tuple[int, int, int, int, int]] = {}


def _get_shape_bitmasks(height: int, width: int) -> tuple[int, int, int, int, int]:
    key = (height, width)
    cached = _SHAPE_BITMASKS.get(key)
    if cached is not None:
        return cached
    total = height * width
    full_mask = (1 << total) - 1
    first_row = (1 << width) - 1
    last_row = first_row << ((height - 1) * width)
    first_col = 0
    for r in range(height):
        first_col |= 1 << (r * width)
    last_col = first_col << (width - 1)
    res = (full_mask, first_row, last_row, first_col, last_col)
    _SHAPE_BITMASKS[key] = res
    return res


# ---------------------------------------------------------------------------
# ArcGrid: immutable 2D grid with cached color/nonzero integer bitboards
# ---------------------------------------------------------------------------


class ArcGrid:
    """Immutable 2D integer grid (1..30 x 1..30) with fast integer bitboards for 0..9 and masks."""

    __slots__ = (
        "height",
        "width",
        "cells",
        "_hash",
        "_nonzero_mask",
        "_color_masks",
        "_is_binary",
    )

    def __init__(
        self,
        height: int,
        width: int,
        cells: Sequence[int],
        *,
        _nonzero_mask: int | None = None,
        _is_binary: bool | None = None,
    ) -> None:
        if not (1 <= height <= MAX_GRID_DIM and 1 <= width <= MAX_GRID_DIM):
            raise ValueError(f"ArcGrid dimensions out of 1..30 bounds: {height}x{width}")
        t_cells = cells if isinstance(cells, tuple) else tuple(int(v) for v in cells)
        if len(t_cells) != height * width:
            raise ValueError(
                f"ArcGrid cells length {len(t_cells)} != {height}*{width} ({height * width})"
            )
        object.__setattr__(self, "height", height)
        object.__setattr__(self, "width", width)
        object.__setattr__(self, "cells", t_cells)
        object.__setattr__(self, "_hash", None)
        object.__setattr__(self, "_nonzero_mask", _nonzero_mask)
        object.__setattr__(self, "_color_masks", None)
        object.__setattr__(self, "_is_binary", _is_binary)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("ArcGrid is immutable")

    @property
    def shape(self) -> tuple[int, int]:
        return (self.height, self.width)

    @classmethod
    def from_rows(cls, rows: Sequence[Sequence[int]]) -> ArcGrid:
        h = len(rows)
        if not (1 <= h <= MAX_GRID_DIM):
            raise ValueError(f"Invalid row count {h}")
        w = len(rows[0])
        if not (1 <= w <= MAX_GRID_DIM):
            raise ValueError(f"Invalid col count {w}")
        flat: list[int] = []
        for row in rows:
            if len(row) != w:
                raise ValueError("Ragged rows in ArcGrid.from_rows")
            for v in row:
                if type(v) is not int and not isinstance(v, int):
                    raise ValueError(f"Non-integer grid value: {v!r}")
                flat.append(int(v))
        return cls(h, w, tuple(flat))

    @classmethod
    def constant(cls, height: int, width: int, value: int) -> ArcGrid:
        v = int(value)
        n = height * width
        if v == 0:
            return cls(height, width, (0,) * n, _nonzero_mask=0, _is_binary=True)
        if v == 1:
            full_mask = (1 << n) - 1
            return cls(height, width, (1,) * n, _nonzero_mask=full_mask, _is_binary=True)
        full_mask = (1 << n) - 1
        return cls(height, width, (v,) * n, _nonzero_mask=full_mask, _is_binary=False)

    @classmethod
    def from_mask(cls, height: int, width: int, mask: int) -> ArcGrid:
        n = height * width
        full_mask = (1 << n) - 1
        clean_mask = mask & full_mask
        if clean_mask == 0:
            return cls(height, width, (0,) * n, _nonzero_mask=0, _is_binary=True)
        if clean_mask == full_mask:
            return cls(height, width, (1,) * n, _nonzero_mask=full_mask, _is_binary=True)
        n_bytes = (n + 7) >> 3
        raw = clean_mask.to_bytes(n_bytes, "little")
        bits: list[int] = []
        extend = bits.extend
        table = _BYTE_TO_BITS
        for b in raw:
            extend(table[b])
        if len(bits) > n:
            del bits[n:]
        return cls(height, width, tuple(bits), _nonzero_mask=clean_mask, _is_binary=True)

    @property
    def nonzero_mask(self) -> int:
        m = self._nonzero_mask
        if m is not None:
            return m
        acc = 0
        for idx, val in enumerate(self.cells):
            if val != 0:
                acc |= 1 << idx
        object.__setattr__(self, "_nonzero_mask", acc)
        return acc

    @property
    def is_binary_mask(self) -> bool:
        b = self._is_binary
        if b is not None:
            return b
        res = all(v == 0 or v == 1 for v in self.cells)
        object.__setattr__(self, "_is_binary", res)
        return res

    @property
    def color_masks(self) -> tuple[int, ...]:
        cm = self._color_masks
        if cm is not None:
            return cm
        masks = [0] * 10
        nz = 0
        is_bin = True
        for idx, val in enumerate(self.cells):
            bit = 1 << idx
            if val != 0:
                nz |= bit
                if val != 1:
                    is_bin = False
            if 0 <= val <= 9:
                masks[val] |= bit
            else:
                is_bin = False
        res = tuple(masks)
        object.__setattr__(self, "_color_masks", res)
        if self._nonzero_mask is None:
            object.__setattr__(self, "_nonzero_mask", nz)
        if self._is_binary is None:
            object.__setattr__(self, "_is_binary", is_bin)
        return res

    def color_mask(self, color: int) -> int:
        if 0 <= color <= 9:
            return self.color_masks[color]
        acc = 0
        for idx, val in enumerate(self.cells):
            if val == color:
                acc |= 1 << idx
        return acc

    def at(self, r: int, c: int) -> int:
        return self.cells[r * self.width + c]

    def to_rows(self) -> tuple[tuple[int, ...], ...]:
        w = self.width
        c = self.cells
        return tuple(c[r * w : (r + 1) * w] for r in range(self.height))

    def to_list(self) -> list[list[int]]:
        w = self.width
        c = self.cells
        return [list(c[r * w : (r + 1) * w]) for r in range(self.height)]

    def is_valid_arc_colors(self) -> bool:
        return all(type(v) is int and 0 <= v <= 9 for v in self.cells)

    def normalize_colors_0_9(self) -> ArcGrid:
        if self.is_valid_arc_colors():
            return self
        norm = tuple(0 if v < 0 else (v if v <= 9 else (v % 10)) for v in self.cells)
        return ArcGrid(self.height, self.width, norm)

    def __eq__(self, other: object) -> bool:
        if self is other:
            return True
        if not isinstance(other, ArcGrid):
            return False
        return (
            self.height == other.height
            and self.width == other.width
            and self.cells == other.cells
        )

    def __hash__(self) -> int:
        h = self._hash
        if h is None:
            h = hash((self.height, self.width, self.cells))
            object.__setattr__(self, "_hash", h)
        return h

    def __repr__(self) -> str:
        return f"ArcGrid({self.height}x{self.width}, {self.to_list()!r})"


_COORD_FIELD_CACHE: dict[tuple[int, int, str], ArcGrid] = {}


def _get_coord_field(height: int, width: int, mode: str) -> ArcGrid:
    key = (height, width, mode)
    cached = _COORD_FIELD_CACHE.get(key)
    if cached is not None:
        return cached
    if mode == "ROW":
        cells = tuple(r for r in range(height) for _ in range(width))
    elif mode == "COL":
        row = tuple(range(width))
        cells = row * height
    elif mode == "LINEAR_ID_PLUS_1":
        cells = tuple(range(1, height * width + 1))
    else:
        raise ValueError(f"Invalid coord_field mode: {mode!r}")
    grid = ArcGrid(height, width, cells)
    _COORD_FIELD_CACHE[key] = grid
    return grid


# ---------------------------------------------------------------------------
# Immutable AST (`ArcExpr`) and compiled macros (`ArcMacro`) over Gen0
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ArcMacro:
    """Compiled macro built strictly from compositions of the 12 Gen0 combinators."""

    name: str
    arity: int
    body_expr: ArcExpr
    generation: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("ArcMacro.name must be a non-empty string")
        if not (0 <= self.arity <= 8):
            raise ValueError(f"ArcMacro.arity out of bounds 0..8: {self.arity}")
        if not isinstance(self.body_expr, ArcExpr):
            raise ValueError("ArcMacro.body_expr must be an ArcExpr")
        if self.body_expr.node_count > MAX_AST_NODES:
            raise ValueError(
                f"ArcMacro {self.name!r} exceeds MAX_AST_NODES ({self.body_expr.node_count} > {MAX_AST_NODES})"
            )
        if self.body_expr.macro_depth >= MAX_MACRO_DEPTH:
            raise ValueError(
                f"ArcMacro {self.name!r} exceeds MAX_MACRO_DEPTH ({self.body_expr.macro_depth + 1} > {MAX_MACRO_DEPTH})"
            )
        if self.body_expr.max_arg_index >= self.arity:
            raise ValueError(
                f"ArcMacro {self.name!r} references ARG({self.body_expr.max_arg_index}) with arity={self.arity}"
            )


class ArcExpr:
    """Immutable AST node over the 12 elementary Gen0 combinators and macro invocations."""

    __slots__ = (
        "kind",
        "children",
        "params",
        "macro",
        "node_count",
        "expanded_node_count",
        "macro_depth",
        "max_arg_index",
        "_hash",
    )

    def __init__(
        self,
        kind: str,
        children: tuple[ArcExpr, ...] = (),
        params: tuple[Any, ...] = (),
        macro: ArcMacro | None = None,
    ) -> None:
        if kind not in _ALL_EXPR_KINDS:
            raise ValueError(f"Unknown or forbidden ArcExpr kind: {kind!r}")
        for ch in children:
            if not isinstance(ch, ArcExpr):
                raise TypeError(f"ArcExpr child must be ArcExpr, got {type(ch)!r}")

        _validate_node_signature(kind, children, params, macro)

        nc = 1 + sum(ch.node_count for ch in children)
        if nc > MAX_AST_NODES:
            raise ValueError(f"ArcExpr exceeds MAX_AST_NODES={MAX_AST_NODES} (got {nc})")

        if kind == "CALL_MACRO":
            assert macro is not None
            exp_nc = macro.body_expr.expanded_node_count + sum(
                ch.expanded_node_count for ch in children
            )
            m_depth = max(
                1 + macro.body_expr.macro_depth,
                max((ch.macro_depth for ch in children), default=0),
            )
        else:
            exp_nc = 1 + sum(ch.expanded_node_count for ch in children)
            m_depth = max((ch.macro_depth for ch in children), default=0)

        if exp_nc > MAX_EXPANDED_AST_NODES:
            raise ValueError(
                f"ArcExpr expanded node count exceeds MAX_EXPANDED_AST_NODES={MAX_EXPANDED_AST_NODES} (got {exp_nc})"
            )
        if m_depth > MAX_MACRO_DEPTH:
            raise ValueError(f"ArcExpr macro nesting exceeds MAX_MACRO_DEPTH={MAX_MACRO_DEPTH}")

        if kind == "ARG":
            max_arg = int(params[0])
        else:
            max_arg = max((ch.max_arg_index for ch in children), default=-1)

        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "children", children)
        object.__setattr__(self, "params", params)
        object.__setattr__(self, "macro", macro)
        object.__setattr__(self, "node_count", nc)
        object.__setattr__(self, "expanded_node_count", exp_nc)
        object.__setattr__(self, "macro_depth", m_depth)
        object.__setattr__(self, "max_arg_index", max_arg)
        object.__setattr__(self, "_hash", None)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("ArcExpr is immutable")

    def collect_macros(self) -> dict[str, ArcMacro]:
        found: dict[str, ArcMacro] = {}

        def _walk(node: ArcExpr) -> None:
            if node.kind == "CALL_MACRO" and node.macro is not None:
                if node.macro.name not in found:
                    found[node.macro.name] = node.macro
                    _walk(node.macro.body_expr)
            for ch in node.children:
                _walk(ch)

        _walk(self)
        return found

    def used_combinators(self, *, expand_macros: bool = True) -> set[str]:
        ops: set[str] = set()

        def _walk(node: ArcExpr) -> None:
            if node.kind in GEN0_COMBINATORS:
                ops.add(node.kind)
            elif expand_macros and node.kind == "CALL_MACRO" and node.macro is not None:
                _walk(node.macro.body_expr)
            for ch in node.children:
                _walk(ch)

        _walk(self)
        return ops

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"kind": self.kind}
        if self.params:
            d["params"] = list(self.params)
        if self.macro is not None:
            d["macro"] = self.macro.name
        if self.children:
            d["children"] = [ch.to_dict() for ch in self.children]
        return d

    def __eq__(self, other: object) -> bool:
        if self is other:
            return True
        if not isinstance(other, ArcExpr):
            return False
        return (
            self.kind == other.kind
            and self.params == other.params
            and self.macro == other.macro
            and self.children == other.children
        )

    def __hash__(self) -> int:
        h = self._hash
        if h is None:
            h = hash((self.kind, self.params, self.macro, self.children))
            object.__setattr__(self, "_hash", h)
        return h

    def __repr__(self) -> str:
        parts: list[str] = []
        if self.macro is not None:
            parts.append(f"macro={self.macro.name}")
        if self.params:
            parts.extend(repr(p) for p in self.params)
        parts.extend(repr(c) for c in self.children)
        return f"{self.kind}({', '.join(parts)})"


def _validate_node_signature(
    kind: str,
    children: tuple[ArcExpr, ...],
    params: tuple[Any, ...],
    macro: ArcMacro | None,
) -> None:
    if macro is not None and kind != "CALL_MACRO":
        raise ValueError(f"Unexpected macro attached to {kind!r}")

    if kind in ("INPUT", "STATE", "FIBER_MASK"):
        if children or params:
            raise ValueError(f"{kind} takes no children or params")
    elif kind == "CONST":
        if children or len(params) != 1 or type(params[0]) is not int:
            raise ValueError(f"CONST requires 1 int param, got {params!r}")
    elif kind == "ARG":
        if children or len(params) != 1 or type(params[0]) is not int or params[0] < 0:
            raise ValueError(f"ARG requires 1 non-negative int param, got {params!r}")
    elif kind == "CALL_MACRO":
        if macro is None or params or len(children) != macro.arity:
            raise ValueError("CALL_MACRO arity mismatch")
    elif kind == "eq":
        if len(children) != 2 or params:
            raise ValueError("eq expects 2 children and no params")
    elif kind == "mask_logic":
        if len(params) != 1 or params[0] not in MASK_LOGIC_OPS:
            raise ValueError(f"Invalid mask_logic op: {params!r}")
        expected_ch = 1 if params[0] == "NOT" else 2
        if len(children) != expected_ch:
            raise ValueError(f"mask_logic({params[0]}) expects {expected_ch} children")
    elif kind == "where":
        if len(children) != 3 or params:
            raise ValueError("where expects 3 children")
    elif kind == "shift1":
        if (
            len(children) != 1
            or len(params) != 2
            or params[0] not in SHIFT1_DIRECTIONS
            or type(params[1]) is not int
        ):
            raise ValueError(f"Invalid shift1 signature: params={params!r}")
    elif kind == "coord_field":
        if len(children) != 1 or len(params) != 1 or params[0] not in COORD_FIELD_MODES:
            raise ValueError(f"Invalid coord_field signature: params={params!r}")
    elif kind == "elem_minmax":
        if len(children) != 2 or len(params) != 1 or params[0] not in ELEM_MINMAX_OPS:
            raise ValueError(f"Invalid elem_minmax signature: params={params!r}")
    elif kind == "axis_reorient":
        if len(children) != 1 or len(params) != 1 or params[0] not in AXIS_REORIENT_MODES:
            raise ValueError(f"Invalid axis_reorient signature: params={params!r}")
    elif kind == "slice_axis":
        if (
            len(children) != 2
            or len(params) != 2
            or params[0] not in (0, 1)
            or type(params[1]) is not bool
        ):
            raise ValueError(f"Invalid slice_axis signature: params={params!r}")
    elif kind == "resample_axis":
        # params = (axis, mode, factor_or_none); children = (grid,) if factor is int else (grid, ref_expr)
        if len(params) != 3 or params[0] not in (0, 1) or params[1] not in RESAMPLE_AXIS_MODES:
            raise ValueError(f"Invalid resample_axis params: {params!r}")
        factor = params[2]
        if factor is not None:
            if type(factor) is not int or factor < 1 or len(children) != 1:
                raise ValueError("resample_axis with int factor expects factor>=1 and 1 child")
        else:
            if len(children) != 2:
                raise ValueError("resample_axis with ref_expr expects 2 children")
    elif kind == "reduce_stat":
        if len(children) not in (1, 2) or len(params) != 1 or params[0] not in REDUCE_STAT_MODES:
            raise ValueError(f"Invalid reduce_stat signature: params={params!r}")
    elif kind == "fixpoint":
        if len(children) != 2 or params:
            raise ValueError("fixpoint expects (step_expr, init_expr)")
    elif kind == "fiber_map":
        if len(children) != 3 or len(params) != 1 or params[0] not in FIBER_MERGE_MODES:
            raise ValueError(f"Invalid fiber_map signature: params={params!r}")
    else:  # pragma: no cover
        raise ValueError(f"Unhandled expression kind: {kind!r}")


# ---------------------------------------------------------------------------
# Public AST constructor helpers for the 12 Gen0 combinators & terminals
# ---------------------------------------------------------------------------


def _as_expr(val: ArcExpr | int) -> ArcExpr:
    if isinstance(val, ArcExpr):
        return val
    if type(val) is int:
        return ArcExpr("CONST", (), (val,))
    raise TypeError(f"Expected ArcExpr or int, got {type(val)!r}")


def var_input() -> ArcExpr:
    return ArcExpr("INPUT")


def var_state() -> ArcExpr:
    return ArcExpr("STATE")


def var_fiber_mask() -> ArcExpr:
    return ArcExpr("FIBER_MASK")


def const_int(val: int) -> ArcExpr:
    if type(val) is not int:
        raise TypeError(f"const_int expects strict int, got {type(val)!r}")
    return ArcExpr("CONST", (), (val,))


def macro_arg(index: int) -> ArcExpr:
    return ArcExpr("ARG", (), (index,))


def call_macro(macro: ArcMacro, *args: ArcExpr | int) -> ArcExpr:
    expr_args = tuple(_as_expr(a) for a in args)
    return ArcExpr("CALL_MACRO", expr_args, (), macro=macro)


def op_eq(a: ArcExpr | int, b_or_const: ArcExpr | int) -> ArcExpr:
    return ArcExpr("eq", (_as_expr(a), _as_expr(b_or_const)))


def op_mask_logic(op: str, m1: ArcExpr | int, m2: ArcExpr | int | None = None) -> ArcExpr:
    if op == "NOT":
        if m2 is not None:
            raise ValueError("mask_logic('NOT', m1) takes only 1 mask operand")
        return ArcExpr("mask_logic", (_as_expr(m1),), (op,))
    if m2 is None:
        raise ValueError(f"mask_logic({op!r}) requires 2 mask operands")
    return ArcExpr("mask_logic", (_as_expr(m1), _as_expr(m2)), (op,))


def op_where(
    cond_mask: ArcExpr | int,
    true_grid: ArcExpr | int,
    false_grid: ArcExpr | int,
) -> ArcExpr:
    return ArcExpr("where", (_as_expr(cond_mask), _as_expr(true_grid), _as_expr(false_grid)))


def op_shift1(grid: ArcExpr | int, direction: str, pad_val: int = 0) -> ArcExpr:
    if type(pad_val) is not int:
        raise TypeError("shift1 pad_val must be int")
    return ArcExpr("shift1", (_as_expr(grid),), (direction, pad_val))


def op_coord_field(grid: ArcExpr | int, mode: str) -> ArcExpr:
    return ArcExpr("coord_field", (_as_expr(grid),), (mode,))


def op_elem_minmax(op: str, a: ArcExpr | int, b: ArcExpr | int) -> ArcExpr:
    return ArcExpr("elem_minmax", (_as_expr(a), _as_expr(b)), (op,))


def op_axis_reorient(grid: ArcExpr | int, mode: str) -> ArcExpr:
    return ArcExpr("axis_reorient", (_as_expr(grid),), (mode,))


def op_slice_axis(
    grid: ArcExpr | int,
    mask_grid: ArcExpr | int,
    axis: int,
    keep_nonempty: bool = True,
) -> ArcExpr:
    if axis not in (0, 1) or type(axis) is not int:
        raise ValueError(f"slice_axis axis must be 0 or 1, got {axis!r}")
    return ArcExpr("slice_axis", (_as_expr(grid), _as_expr(mask_grid)), (axis, bool(keep_nonempty)))


def op_resample_axis(
    grid: ArcExpr | int,
    axis: int,
    factor_or_ref: int | ArcExpr,
    mode: str,
) -> ArcExpr:
    if axis not in (0, 1) or type(axis) is not int:
        raise ValueError(f"resample_axis axis must be 0 or 1, got {axis!r}")
    if type(factor_or_ref) is int:
        return ArcExpr("resample_axis", (_as_expr(grid),), (axis, mode, factor_or_ref))
    if isinstance(factor_or_ref, ArcExpr):
        return ArcExpr("resample_axis", (_as_expr(grid), factor_or_ref), (axis, mode, None))
    raise TypeError(f"factor_or_ref must be int or ArcExpr, got {type(factor_or_ref)!r}")


def op_reduce_stat(
    grid: ArcExpr | int,
    mask_or_none: ArcExpr | None,
    mode: str,
) -> ArcExpr:
    if mask_or_none is None:
        return ArcExpr("reduce_stat", (_as_expr(grid),), (mode,))
    return ArcExpr("reduce_stat", (_as_expr(grid), _as_expr(mask_or_none)), (mode,))


def op_fixpoint(step_expr: ArcExpr, init_expr: ArcExpr | int) -> ArcExpr:
    return ArcExpr("fixpoint", (step_expr, _as_expr(init_expr)))


def op_fiber_map(
    key_expr: ArcExpr,
    base_expr: ArcExpr | int,
    body_expr: ArcExpr,
    merge_mode: str = "OVERLAY_NONZERO",
) -> ArcExpr:
    return ArcExpr("fiber_map", (key_expr, _as_expr(base_expr), body_expr), (merge_mode,))


def compute_program_mdl(expr: ArcExpr) -> dict[str, float]:
    """Compute structural MDL cost in AST nodes and description-length bits."""
    if not isinstance(expr, ArcExpr):
        raise TypeError("compute_program_mdl requires ArcExpr")
    macros = expr.collect_macros()
    macro_body_nodes = sum(m.body_expr.node_count for m in macros.values())
    total_dag_nodes = expr.node_count + macro_body_nodes

    # Information-theoretic bit cost per node: ~4.25 bits for kind (18 kinds) + mode/const bits
    bits_per_kind = math.log2(len(_ALL_EXPR_KINDS))

    def _bits(node: ArcExpr) -> float:
        b = bits_per_kind
        if node.kind == "CONST":
            v = abs(int(node.params[0]))
            b += max(math.log2(10.0), math.log2(v + 2.0))
        elif node.params:
            b += 2.5
        for ch in node.children:
            b += _bits(ch)
        return b

    total_bits = _bits(expr) + sum(_bits(m.body_expr) + 3.0 for m in macros.values())
    return {
        "ast_nodes": float(expr.node_count),
        "dag_nodes_with_macros": float(total_dag_nodes),
        "expanded_ast_nodes": float(expr.expanded_node_count),
        "mdl_bits": round(total_bits, 3),
    }


def compute_outputs_mdl_baseline(grids: Sequence[ArcGrid]) -> dict[str, float]:
    total_cells = sum(g.height * g.width for g in grids)
    raw_bits = total_cells * math.log2(10.0) + len(grids) * (2.0 * math.log2(30.0))
    return {
        "output_cells": float(total_cells),
        "output_raw_bits": round(raw_bits, 3),
    }


# ---------------------------------------------------------------------------
# Private Gen0 combinator interpreter (`_eval_expr_raw` — forbidden in inventor/)
# ---------------------------------------------------------------------------


def _align_grid(grid: ArcGrid, target_h: int, target_w: int) -> ArcGrid:
    if grid.height == target_h and grid.width == target_w:
        return grid
    if grid.height == 1 and grid.width == 1:
        return ArcGrid.constant(target_h, target_w, grid.cells[0])
    # Deterministic non-crashing top-left overlap with 0-padding for mismatched dynamic shapes
    src_h, src_w, src_c = grid.height, grid.width, grid.cells
    out = [0] * (target_h * target_w)
    h_min = target_h if target_h < src_h else src_h
    w_min = target_w if target_w < src_w else src_w
    for r in range(h_min):
        src_off = r * src_w
        dst_off = r * target_w
        out[dst_off : dst_off + w_min] = src_c[src_off : src_off + w_min]
    return ArcGrid(target_h, target_w, tuple(out))


def _align_mask_bits(grid: ArcGrid, target_h: int, target_w: int) -> int:
    if grid.height == target_h and grid.width == target_w:
        return grid.nonzero_mask
    if grid.height == 1 and grid.width == 1:
        return (1 << (target_h * target_w)) - 1 if grid.cells[0] != 0 else 0
    return _align_grid(grid, target_h, target_w).nonzero_mask


def _exec_shift1(grid: ArcGrid, direction: str, pad_val: int) -> ArcGrid:
    h, w = grid.height, grid.width
    if grid.is_binary_mask and (pad_val == 0 or pad_val == 1):
        full_m, first_r, last_r, first_c, last_c = _get_shape_bitmasks(h, w)
        m = grid.nonzero_mask
        if direction == "DOWN":
            res = (m << w) & full_m
            if pad_val == 1:
                res |= first_r
        elif direction == "UP":
            res = m >> w
            if pad_val == 1:
                res |= last_r
        elif direction == "RIGHT":
            res = ((m & (~last_c)) << 1) & full_m
            if pad_val == 1:
                res |= first_c
        elif direction == "LEFT":
            res = (m & (~first_c)) >> 1
            if pad_val == 1:
                res |= last_c
        else:  # pragma: no cover
            raise ValueError(f"Unknown direction: {direction!r}")
        return ArcGrid.from_mask(h, w, res)

    c = grid.cells
    if direction == "DOWN":
        pad_row = (pad_val,) * w
        out_cells = pad_row + c[: (h - 1) * w]
    elif direction == "UP":
        pad_row = (pad_val,) * w
        out_cells = c[w:] + pad_row
    elif direction == "RIGHT":
        rows: list[int] = []
        ext = rows.extend
        app = rows.append
        for r in range(h):
            app(pad_val)
            if w > 1:
                off = r * w
                ext(c[off : off + w - 1])
        out_cells = tuple(rows)
    elif direction == "LEFT":
        rows = []
        ext = rows.extend
        app = rows.append
        for r in range(h):
            if w > 1:
                off = r * w
                ext(c[off + 1 : off + w])
            app(pad_val)
        out_cells = tuple(rows)
    else:  # pragma: no cover
        raise ValueError(f"Unknown direction: {direction!r}")
    return ArcGrid(h, w, out_cells)


def _exec_axis_reorient(grid: ArcGrid, mode: str) -> ArcGrid:
    h, w, c = grid.height, grid.width, grid.cells
    if mode == "FLIP_ROW":
        out: list[int] = []
        ext = out.extend
        for r in range(h - 1, -1, -1):
            off = r * w
            ext(c[off : off + w])
        return ArcGrid(h, w, tuple(out))
    if mode == "FLIP_COL":
        out = []
        ext = out.extend
        for r in range(h):
            off = r * w
            ext(c[off : off + w][::-1])
        return ArcGrid(h, w, tuple(out))
    if mode == "TRANSPOSE":
        out = [c[r * w + col] for col in range(w) for r in range(h)]
        return ArcGrid(w, h, tuple(out))
    raise ValueError(f"Unknown axis_reorient mode: {mode!r}")


def _exec_slice_axis(grid: ArcGrid, mask_grid: ArcGrid, axis: int, keep_nonempty: bool) -> ArcGrid:
    h, w, c = grid.height, grid.width, grid.cells
    if axis == 0:
        # Project rows; if mask_grid has height == h, project across mask_grid's own width cleanly
        m_aligned = mask_grid if mask_grid.height == h else _align_grid(mask_grid, h, w)
        mw = m_aligned.width
        mc = m_aligned.cells
        kept_rows: list[int] = []
        for r in range(h):
            off = r * mw
            has_nz = any(v != 0 for v in mc[off : off + mw])
            if has_nz == keep_nonempty:
                kept_rows.append(r)
        if not kept_rows:
            return grid
        if len(kept_rows) == h:
            return grid
        out: list[int] = []
        ext = out.extend
        for r in kept_rows:
            off = r * w
            ext(c[off : off + w])
        return ArcGrid(len(kept_rows), w, tuple(out))

    # axis == 1: project columns
    m_aligned = mask_grid if mask_grid.width == w else _align_grid(mask_grid, h, w)
    mh, mw, mc = m_aligned.height, m_aligned.width, m_aligned.cells
    kept_cols: list[int] = []
    for col in range(w):
        has_nz = any(mc[r * mw + col] != 0 for r in range(mh))
        if has_nz == keep_nonempty:
            kept_cols.append(col)
    if not kept_cols:
        return grid
    if len(kept_cols) == w:
        return grid
    new_w = len(kept_cols)
    out = [c[r * w + col] for r in range(h) for col in kept_cols]
    return ArcGrid(h, new_w, tuple(out))


def _exec_resample_axis(
    grid: ArcGrid,
    axis: int,
    mode: str,
    factor: int | None,
    ref_grid: ArcGrid | None,
) -> ArcGrid:
    h, w, c = grid.height, grid.width, grid.cells
    src_len = h if axis == 0 else w

    indices: list[int]
    if factor is not None:
        k = max(1, factor)
        if mode == "REPEAT_CELL":
            indices = [i for i in range(src_len) for _ in range(k)][:MAX_GRID_DIM]
        elif mode == "TILE_AXIS":
            indices = (list(range(src_len)) * k)[:MAX_GRID_DIM]
        elif mode == "STRIDE_AXIS":
            indices = list(range(0, src_len, k))[:MAX_GRID_DIM]
        else:  # pragma: no cover
            raise ValueError(f"Unknown resample_axis mode: {mode!r}")
    else:
        assert ref_grid is not None
        target_len = min(MAX_GRID_DIM, max(1, ref_grid.height if axis == 0 else ref_grid.width))
        if mode == "REPEAT_CELL":
            indices = [(idx * src_len) // target_len for idx in range(target_len)]
        elif mode == "TILE_AXIS":
            indices = [idx % src_len for idx in range(target_len)]
        elif mode == "STRIDE_AXIS":
            stride = max(1, src_len // target_len)
            indices = [i * stride for i in range(target_len) if i * stride < src_len]
            if not indices:
                indices = [0]
        else:  # pragma: no cover
            raise ValueError(f"Unknown resample_axis mode: {mode!r}")

    if not indices:
        return grid

    if axis == 0:
        out: list[int] = []
        ext = out.extend
        for r in indices:
            off = r * w
            ext(c[off : off + w])
        return ArcGrid(len(indices), w, tuple(out))

    new_w = len(indices)
    out = [c[r * w + col] for r in range(h) for col in indices]
    return ArcGrid(h, new_w, tuple(out))


def _exec_reduce_stat(grid: ArcGrid, mask_grid: ArcGrid | None, mode: str) -> ArcGrid:
    h, w, c = grid.height, grid.width, grid.cells
    if mask_grid is None:
        vals = c
    else:
        m_bits = _align_mask_bits(mask_grid, h, w)
        if m_bits == 0:
            return ArcGrid.constant(h, w, 0)
        vals = tuple(c[idx] for idx in range(h * w) if (m_bits >> idx) & 1)
        if not vals:
            return ArcGrid.constant(h, w, 0)

    if mode == "MAX_VAL":
        stat = max(vals)
    elif mode == "MIN_VAL":
        stat = min(vals)
    elif mode == "COUNT_NONZERO_MOD10":
        stat = sum(1 for v in vals if v != 0) % 10
    elif mode == "MOST_FREQ":
        counts: dict[int, int] = {}
        for v in vals:
            counts[v] = counts.get(v, 0) + 1
        stat = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    elif mode == "LEAST_FREQ":
        counts = {}
        for v in vals:
            counts[v] = counts.get(v, 0) + 1
        stat = min(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]
    else:  # pragma: no cover
        raise ValueError(f"Unknown reduce_stat mode: {mode!r}")

    return ArcGrid.constant(h, w, stat)


@dataclass(slots=True)
class _EvalContext:
    input_grid: ArcGrid
    state_grid: ArcGrid
    fiber_mask: ArcGrid
    macro_args: tuple[ArcGrid, ...]
    steps_used: int = 0


def _eval_node(expr: ArcExpr, ctx: _EvalContext) -> ArcGrid:
    ctx.steps_used += 1
    if ctx.steps_used > _MAX_RUNTIME_STEPS:
        # Hard safety cap against deeply nested fixpoint x fiber_map blowups; returns current state cleanly
        return ctx.state_grid

    kind = expr.kind
    ch = expr.children
    params = expr.params

    if kind == "INPUT":
        return ctx.input_grid
    if kind == "STATE":
        return ctx.state_grid
    if kind == "FIBER_MASK":
        return ctx.fiber_mask
    if kind == "CONST":
        return ArcGrid.constant(1, 1, params[0])
    if kind == "ARG":
        idx = params[0]
        if idx < len(ctx.macro_args):
            return ctx.macro_args[idx]
        return ctx.input_grid
    if kind == "CALL_MACRO":
        macro = expr.macro
        assert macro is not None
        eval_args = tuple(_eval_node(arg_e, ctx) for arg_e in ch)
        sub_ctx = _EvalContext(
            input_grid=ctx.input_grid,
            state_grid=ctx.state_grid,
            fiber_mask=ctx.fiber_mask,
            macro_args=eval_args,
            steps_used=ctx.steps_used,
        )
        res = _eval_node(macro.body_expr, sub_ctx)
        ctx.steps_used = sub_ctx.steps_used
        return res

    if kind == "eq":
        ga = _eval_node(ch[0], ctx)
        gb = _eval_node(ch[1], ctx)
        if gb.height == 1 and gb.width == 1:
            return ArcGrid.from_mask(ga.height, ga.width, ga.color_mask(gb.cells[0]))
        if ga.height == 1 and ga.width == 1:
            return ArcGrid.from_mask(gb.height, gb.width, gb.color_mask(ga.cells[0]))
        gb_al = _align_grid(gb, ga.height, ga.width)
        ca, cb = ga.cells, gb_al.cells
        mask = 0
        for idx in range(len(ca)):
            if ca[idx] == cb[idx]:
                mask |= 1 << idx
        return ArcGrid.from_mask(ga.height, ga.width, mask)

    if kind == "mask_logic":
        op = params[0]
        m1 = _eval_node(ch[0], ctx)
        if op == "NOT":
            h, w = m1.height, m1.width
            full_m = (1 << (h * w)) - 1
            return ArcGrid.from_mask(h, w, (~m1.nonzero_mask) & full_m)
        m2 = _eval_node(ch[1], ctx)
        if m1.height == 1 and m1.width == 1 and (m2.height != 1 or m2.width != 1):
            h, w = m2.height, m2.width
        else:
            h, w = m1.height, m1.width
        b1 = _align_mask_bits(m1, h, w)
        b2 = _align_mask_bits(m2, h, w)
        if op == "AND":
            res_m = b1 & b2
        elif op == "OR":
            res_m = b1 | b2
        elif op == "XOR":
            res_m = b1 ^ b2
        elif op == "ANDNOT":
            res_m = b1 & (~b2)
        else:  # pragma: no cover
            raise ValueError(f"Unknown mask_logic op: {op!r}")
        return ArcGrid.from_mask(h, w, res_m)

    if kind == "where":
        mc = _eval_node(ch[0], ctx)
        gt = _eval_node(ch[1], ctx)
        gf = _eval_node(ch[2], ctx)
        h, w = 1, 1
        for cand in (mc, gt, gf):
            if cand.height != 1 or cand.width != 1:
                h, w = cand.height, cand.width
                break
        m_bits = _align_mask_bits(mc, h, w)
        if m_bits == 0:
            return _align_grid(gf, h, w)
        full_m = (1 << (h * w)) - 1
        if (m_bits & full_m) == full_m:
            return _align_grid(gt, h, w)
        gt_al = _align_grid(gt, h, w)
        gf_al = _align_grid(gf, h, w)
        ct, cf = gt_al.cells, gf_al.cells
        out = tuple(ct[i] if ((m_bits >> i) & 1) else cf[i] for i in range(h * w))
        return ArcGrid(h, w, out)

    if kind == "shift1":
        g = _eval_node(ch[0], ctx)
        return _exec_shift1(g, params[0], params[1])

    if kind == "coord_field":
        g = _eval_node(ch[0], ctx)
        return _get_coord_field(g.height, g.width, params[0])

    if kind == "elem_minmax":
        op = params[0]
        ga = _eval_node(ch[0], ctx)
        gb = _eval_node(ch[1], ctx)
        if ga.height == 1 and ga.width == 1 and (gb.height != 1 or gb.width != 1):
            h, w = gb.height, gb.width
        else:
            h, w = ga.height, ga.width
        ca = _align_grid(ga, h, w).cells
        cb = _align_grid(gb, h, w).cells
        if op == "MAX":
            out = tuple(a if a >= b else b for a, b in zip(ca, cb))
        else:
            out = tuple(a if a <= b else b for a, b in zip(ca, cb))
        return ArcGrid(h, w, out)

    if kind == "axis_reorient":
        g = _eval_node(ch[0], ctx)
        return _exec_axis_reorient(g, params[0])

    if kind == "slice_axis":
        g = _eval_node(ch[0], ctx)
        mg = _eval_node(ch[1], ctx)
        return _exec_slice_axis(g, mg, params[0], params[1])

    if kind == "resample_axis":
        g = _eval_node(ch[0], ctx)
        axis, mode, factor = params
        ref_g = _eval_node(ch[1], ctx) if factor is None else None
        return _exec_resample_axis(g, axis, mode, factor, ref_g)

    if kind == "reduce_stat":
        g = _eval_node(ch[0], ctx)
        mg = _eval_node(ch[1], ctx) if len(ch) == 2 else None
        return _exec_reduce_stat(g, mg, params[0])

    if kind == "fixpoint":
        step_expr, init_expr = ch
        state = _eval_node(init_expr, ctx)
        prev_state = ctx.state_grid
        for _ in range(MAX_FIXPOINT_STEPS):
            if ctx.steps_used > _MAX_RUNTIME_STEPS:
                break
            ctx.state_grid = state
            nxt = _eval_node(step_expr, ctx)
            if nxt == state:
                state = nxt
                break
            state = nxt
        ctx.state_grid = prev_state
        return state

    if kind == "fiber_map":
        key_expr, base_expr, body_expr = ch
        merge_mode = params[0]
        key_grid = _eval_node(key_expr, ctx)
        base_grid = _eval_node(base_expr, ctx)
        if base_grid.height == 1 and base_grid.width == 1 and (
            key_grid.height != 1 or key_grid.width != 1
        ):
            acc_h, acc_w = key_grid.height, key_grid.width
            acc_cells = list(ArcGrid.constant(acc_h, acc_w, base_grid.cells[0]).cells)
        else:
            acc_h, acc_w = base_grid.height, base_grid.width
            acc_cells = list(base_grid.cells)

        key_masks: dict[int, int] = {}
        for idx, kval in enumerate(key_grid.cells):
            if kval > 0:
                key_masks[kval] = key_masks.get(kval, 0) | (1 << idx)

        unique_keys = sorted(key_masks.keys())[:MAX_FIBER_COUNT]
        prev_fiber = ctx.fiber_mask
        kh, kw = key_grid.height, key_grid.width
        n_acc = acc_h * acc_w

        for k in unique_keys:
            if ctx.steps_used > _MAX_RUNTIME_STEPS:
                break
            f_mask = ArcGrid.from_mask(kh, kw, key_masks[k])
            ctx.fiber_mask = f_mask
            part = _align_grid(_eval_node(body_expr, ctx), acc_h, acc_w)
            p_cells = part.cells
            if merge_mode == "OVERLAY_NONZERO":
                for i in range(n_acc):
                    pv = p_cells[i]
                    if pv != 0:
                        acc_cells[i] = pv
            elif merge_mode == "MASKED_WRITE":
                f_bits = _align_mask_bits(f_mask, acc_h, acc_w)
                for i in range(n_acc):
                    if (f_bits >> i) & 1:
                        acc_cells[i] = p_cells[i]
            elif merge_mode == "MAX":
                for i in range(n_acc):
                    if p_cells[i] > acc_cells[i]:
                        acc_cells[i] = p_cells[i]

        ctx.fiber_mask = prev_fiber
        return ArcGrid(acc_h, acc_w, tuple(acc_cells))

    raise ValueError(f"Unhandled expression kind: {kind!r}")  # pragma: no cover


def _eval_expr_raw(program: ArcExpr, input_grid: ArcGrid) -> ArcGrid:
    """Private raw interpreter over ArcExpr. Strictly blocked in inventor/arc/ by AST guard."""
    if not isinstance(program, ArcExpr):
        raise TypeError(f"Expected ArcExpr program, got {type(program)!r}")
    if not isinstance(input_grid, ArcGrid):
        raise TypeError(f"Expected ArcGrid input_grid, got {type(input_grid)!r}")
    if program.node_count > MAX_AST_NODES:
        raise ValueError(f"Program exceeds MAX_AST_NODES={MAX_AST_NODES}")
    if program.max_arg_index >= 0:
        raise ValueError("Top-level program cannot contain unbound macro ARG nodes")

    default_fiber = ArcGrid.constant(input_grid.height, input_grid.width, 1)
    ctx = _EvalContext(
        input_grid=input_grid,
        state_grid=input_grid,
        fiber_mask=default_fiber,
        macro_args=(),
        steps_used=0,
    )
    return _eval_node(program, ctx)


# ---------------------------------------------------------------------------
# Public opaque handle, paid VM, and submission verdict
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ArcTaskHandle:
    """Opaque task handle handed to agents during Phase I / Phase II / Dev calibration.

    Exposes ONLY anonymous `slot_id`, `phase`, `train_pairs`, `test_inputs`, and `max_vm_calls`.
    Contains NO source JSON `task_id`, NO `test_outputs`, and NO free evaluation callable.
    """

    slot_id: str
    phase: str
    train_pairs: tuple[tuple[ArcGrid, ArcGrid], ...]
    test_inputs: tuple[ArcGrid, ...]
    max_vm_calls: int


@dataclass(frozen=True, slots=True)
class ArcSubmissionVerdict:
    """Binary submission result returned by Noga04ArcJudge.submit(...)."""

    slot_id: str
    phase: str
    exact_match_at_1: int  # strictly 1 or 0 across ALL test pairs
    pass_at_2: int  # strictly 1 or 0 across ALL test pairs (attempt_1 or attempt_2 per pair)
    passed: int  # alias equal to exact_match_at_1 (1 or 0)
    cell_accuracy_at_1: float
    budget_ok: bool
    vm_calls_used: int | None = None
    reason: str = ""


def compute_grid_cell_accuracy(pred: ArcGrid, target: ArcGrid) -> float:
    """Cell accuracy in [0.0, 1.0] with an explicit dimension-mismatch penalty."""
    if pred == target:
        return 1.0
    ph, pw = pred.height, pred.width
    th, tw = target.height, target.width
    if ph == th and pw == tw:
        pc, tc = pred.cells, target.cells
        matches = sum(1 for a, b in zip(pc, tc) if a == b)
        return matches / (th * tw)

    h_min = ph if ph < th else th
    w_min = pw if pw < tw else tw
    h_max = ph if ph > th else th
    w_max = pw if pw > tw else tw
    matches = 0
    pc, tc = pred.cells, target.cells
    for r in range(h_min):
        poff = r * pw
        toff = r * tw
        for c in range(w_min):
            if pc[poff + c] == tc[toff + c]:
                matches += 1
    max_area = h_max * w_max
    shape_ratio = math.sqrt((h_min / h_max) * (w_min / w_max))
    # Guaranteed strictly < 1.0 whenever shape differs
    return min(0.999999, (matches / max_area) * shape_ratio)


class ArcBudgetedVM:
    """Hard-budgeted virtual machine charging 1 `vm_call` per `eval_grid` execution."""

    __slots__ = ("_handle", "_max_vm_calls", "_vm_calls")

    def __init__(self, handle: ArcTaskHandle) -> None:
        if not isinstance(handle, ArcTaskHandle):
            raise TypeError(f"Expected ArcTaskHandle, got {type(handle)!r}")
        self._handle = handle
        self._max_vm_calls = int(handle.max_vm_calls)
        self._vm_calls = 0

    @property
    def handle(self) -> ArcTaskHandle:
        return self._handle

    @property
    def vm_calls(self) -> int:
        return self._vm_calls

    @property
    def max_vm_calls(self) -> int:
        return self._max_vm_calls

    @property
    def remaining_calls(self) -> int:
        return max(0, self._max_vm_calls - self._vm_calls)

    def eval_grid(self, program: ArcExpr, input_grid: ArcGrid) -> ArcGrid:
        """Evaluate `program` on `input_grid` (cost: strictly 1 `vm_call`, output colors in 0..9)."""
        if not isinstance(program, ArcExpr):
            raise TypeError(f"ArcBudgetedVM.eval_grid expects ArcExpr, got {type(program)!r}")
        if not isinstance(input_grid, ArcGrid):
            raise TypeError(f"ArcBudgetedVM.eval_grid expects ArcGrid, got {type(input_grid)!r}")
        if self._vm_calls >= self._max_vm_calls:
            raise BudgetExceededError(
                f"VM budget exhausted on {self._handle.slot_id}: "
                f"vm_calls={self._vm_calls} >= max_vm_calls={self._max_vm_calls}"
            )
        self._vm_calls += 1
        raw_out = _eval_expr_raw(program, input_grid)
        return raw_out.normalize_colors_0_9()

    def probe_pair(self, program: ArcExpr, pair_index: int) -> tuple[ArcGrid, bool, float]:
        """Evaluate `program` on `train_pairs[pair_index][0]` (cost: strictly 1 `vm_call`)."""
        pairs = self._handle.train_pairs
        if not (0 <= pair_index < len(pairs)):
            raise IndexError(
                f"pair_index {pair_index} out of range 0..{len(pairs) - 1} on {self._handle.slot_id}"
            )
        inp, expected = pairs[pair_index]
        pred = self.eval_grid(program, inp)
        exact = pred == expected
        acc = 1.0 if exact else compute_grid_cell_accuracy(pred, expected)
        return pred, exact, acc

    def evaluate_train(
        self,
        program: ArcExpr,
        pair_order: Sequence[int] | None = None,
        early_stop: bool = True,
    ) -> tuple[bool, float, dict[str, Any]]:
        """Evaluate `program` across train pairs (cost: 1..K `vm_calls`, where K = len(train_pairs))."""
        k = len(self._handle.train_pairs)
        if pair_order is None:
            order = tuple(range(k))
        else:
            order = tuple(int(i) for i in pair_order)
            if len(order) != k or sorted(order) != list(range(k)):
                raise ValueError(
                    f"pair_order must be a permutation of 0..{k - 1}, got {list(pair_order)!r}"
                )

        all_passed = True
        accs_by_pair: dict[int, float] = {}
        pass_mask = 0
        early_step: int | None = None
        early_pair: int | None = None

        for step_idx, pair_idx in enumerate(order):
            _, exact, acc = self.probe_pair(program, pair_idx)
            accs_by_pair[pair_idx] = acc
            if exact:
                pass_mask |= 1 << pair_idx
            else:
                all_passed = False
                if early_stop:
                    early_step = step_idx
                    early_pair = pair_idx
                    break

        mean_acc = sum(accs_by_pair.values()) / len(accs_by_pair) if accs_by_pair else 0.0
        details: dict[str, Any] = {
            "evaluated_pairs": len(accs_by_pair),
            "total_train_pairs": k,
            "pass_mask": pass_mask,
            "pair_accuracies": accs_by_pair,
            "early_stopped_at_step": early_step,
            "early_stopped_at_pair": early_pair,
        }
        return all_passed, mean_acc, details


# ---------------------------------------------------------------------------
# Private frozen 220-task bundle loader and Noga04ArcJudge
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _PrivateArcTaskSpec:
    slot_id: str
    phase: str
    same_shape: bool
    source_id_sha256: str
    train_pairs: tuple[tuple[ArcGrid, ArcGrid], ...]
    test_inputs: tuple[ArcGrid, ...]
    test_outputs: tuple[ArcGrid, ...]
    max_vm_calls: int


_PRIVATE_BUNDLE_CACHE: dict[Path, tuple[dict[str, _PrivateArcTaskSpec], tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = {}


def _verify_and_load_private_specs(
    repo_root: Path | None = None,
) -> tuple[dict[str, _PrivateArcTaskSpec], tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    root = (repo_root if repo_root is not None else REPO_ROOT).resolve()
    bundle_path = root / _FROZEN_BUNDLE_REL_PATH
    if not bundle_path.is_file():
        raise FileNotFoundError(f"Missing frozen ARC bundle: {bundle_path}")

    raw_bytes = bundle_path.read_bytes()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if actual_sha != _FROZEN_BUNDLE_SHA256:
        raise RuntimeError(
            f"SHA-256 mismatch on {_FROZEN_BUNDLE_REL_PATH.as_posix()}: "
            f"expected {_FROZEN_BUNDLE_SHA256}, actual {actual_sha}"
        )
    if not raw_bytes.startswith(_FROZEN_BUNDLE_MAGIC):
        raise RuntimeError("Invalid magic header on frozen ARC bundle")

    cached = _PRIVATE_BUNDLE_CACHE.get(bundle_path)
    if cached is not None:
        return cached

    json_bytes = zlib.decompress(raw_bytes[len(_FROZEN_BUNDLE_MAGIC) :])
    payload = json.loads(json_bytes.decode("utf-8"))

    specs: dict[str, _PrivateArcTaskSpec] = {}
    dev_slots: list[str] = []
    p1_slots: list[str] = []
    p2_slots: list[str] = []

    for split_key, phase_name, prefix, width_pad, max_calls, collector in (
        ("DEV_CALIB_20", DEV_PHASE_NAME, "DEV_", 2, DEV_MAX_VM_CALLS, dev_slots),
        ("PHASE1_POOL_100", PHASE1_NAME, "P1_", 3, PHASE1_MAX_VM_CALLS, p1_slots),
        ("PHASE2_EXAM_100", PHASE2_NAME, "E2_", 3, PHASE2_MAX_VM_CALLS, p2_slots),
    ):
        entries = payload[split_key]
        for idx, item in enumerate(entries):
            slot_id = f"{prefix}{idx:0{width_pad}d}"
            train_pairs = tuple(
                (ArcGrid.from_rows(p["input"]), ArcGrid.from_rows(p["output"]))
                for p in item["train"]
            )
            test_inputs = tuple(ArcGrid.from_rows(p["input"]) for p in item["test"])
            test_outputs = tuple(ArcGrid.from_rows(p["output"]) for p in item["test"])
            specs[slot_id] = _PrivateArcTaskSpec(
                slot_id=slot_id,
                phase=phase_name,
                same_shape=bool(item["same_shape"]),
                source_id_sha256=str(item["source_id_sha256"]),
                train_pairs=train_pairs,
                test_inputs=test_inputs,
                test_outputs=test_outputs,
                max_vm_calls=max_calls,
            )
            collector.append(slot_id)

    if len(dev_slots) != 20 or len(p1_slots) != 100 or len(p2_slots) != 100:
        raise RuntimeError("Corrupted frozen ARC bundle task counts")

    result = (specs, tuple(dev_slots), tuple(p1_slots), tuple(p2_slots))
    _PRIVATE_BUNDLE_CACHE[bundle_path] = result
    return result


class Noga04ArcJudge:
    """Frozen S0 judge for NOGA_04_ARC_CSD (20 Dev + 100 Phase I Pool + 100 Phase II Exam)."""

    def __init__(self, repo_root: Path | None = None) -> None:
        # Verify _FROZEN_BUNDLE_SHA256 unconditionally on every judge startup
        specs, dev_slots, p1_slots, p2_slots = _verify_and_load_private_specs(repo_root)
        self._private_specs = specs
        self._dev_slots = dev_slots
        self._p1_slots = p1_slots
        self._p2_slots = p2_slots

    def _to_handle(self, spec: _PrivateArcTaskSpec) -> ArcTaskHandle:
        return ArcTaskHandle(
            slot_id=spec.slot_id,
            phase=spec.phase,
            train_pairs=spec.train_pairs,
            test_inputs=spec.test_inputs,
            max_vm_calls=spec.max_vm_calls,
        )

    def get_phase1_handles(self, seed: int, round_name: str) -> list[ArcTaskHandle]:
        """Return 100 `PHASE1_POOL_100` handles (`P1_000..P1_099`, budget=1,500) in an order
        deterministically shuffled exclusively by `(seed, round_name)`."""
        if type(seed) is not int:
            raise TypeError(f"seed must be int, got {type(seed)!r}")
        if not isinstance(round_name, str) or not round_name:
            raise ValueError("round_name must be a non-empty string")
        token = f"NOGA04_PHASE1:{seed}:{round_name}".encode("utf-8")
        rng_seed = int.from_bytes(hashlib.sha256(token).digest()[:8], "big")
        rng = random.Random(rng_seed)
        slots = list(self._p1_slots)
        rng.shuffle(slots)
        return [self._to_handle(self._private_specs[sid]) for sid in slots]

    def get_phase2_handles(self) -> list[ArcTaskHandle]:
        """Return 100 `PHASE2_EXAM_100` handles (`E2_000..E2_099`, budget=6,000)."""
        return [self._to_handle(self._private_specs[sid]) for sid in self._p2_slots]

    def get_dev_handles(self) -> list[ArcTaskHandle]:
        """Return 20 `DEV_CALIB_20` handles (`DEV_00..DEV_19`, budget=6,000)."""
        return [self._to_handle(self._private_specs[sid]) for sid in self._dev_slots]

    def make_budgeted_vm(self, handle: ArcTaskHandle) -> ArcBudgetedVM:
        return ArcBudgetedVM(handle)

    def submit(
        self,
        slot_id: str,
        attempt_1: Sequence[ArcGrid],
        attempt_2: Sequence[ArcGrid] | None = None,
        *,
        vm_calls_used: int | None = None,
    ) -> ArcSubmissionVerdict:
        """Evaluate candidate test predictions strictly on binary `exact_match_at_1` and `pass_at_2`."""
        if slot_id not in self._private_specs:
            raise KeyError(f"Unknown slot_id: {slot_id!r}")
        spec = self._private_specs[slot_id]

        if vm_calls_used is not None:
            if vm_calls_used < 0 or vm_calls_used > spec.max_vm_calls:
                return ArcSubmissionVerdict(
                    slot_id=slot_id,
                    phase=spec.phase,
                    exact_match_at_1=0,
                    pass_at_2=0,
                    passed=0,
                    cell_accuracy_at_1=0.0,
                    budget_ok=False,
                    vm_calls_used=vm_calls_used,
                    reason=f"budget_exceeded ({vm_calls_used} > {spec.max_vm_calls})",
                )

        expected = spec.test_outputs
        n_test = len(expected)

        def _valid_attempt(seq: Sequence[ArcGrid] | None) -> bool:
            if seq is None or len(seq) != n_test:
                return False
            return all(isinstance(g, ArcGrid) and g.is_valid_arc_colors() for g in seq)

        att1_valid = _valid_attempt(attempt_1)
        att2_valid = _valid_attempt(attempt_2)

        if not att1_valid:
            return ArcSubmissionVerdict(
                slot_id=slot_id,
                phase=spec.phase,
                exact_match_at_1=0,
                pass_at_2=0,
                passed=0,
                cell_accuracy_at_1=0.0,
                budget_ok=True,
                vm_calls_used=vm_calls_used,
                reason="invalid_attempt_1",
            )

        att1_matches = [pred == exp for pred, exp in zip(attempt_1, expected)]
        att1_accs = [compute_grid_cell_accuracy(pred, exp) for pred, exp in zip(attempt_1, expected)]
        cell_acc_1 = round(sum(att1_accs) / n_test, 6)
        exact_1 = 1 if all(att1_matches) else 0

        if exact_1 == 1:
            pass_2 = 1
        elif att2_valid and attempt_2 is not None:
            att2_matches = [pred == exp for pred, exp in zip(attempt_2, expected)]
            pass_2 = 1 if all(m1 or m2 for m1, m2 in zip(att1_matches, att2_matches)) else 0
        else:
            pass_2 = 0

        return ArcSubmissionVerdict(
            slot_id=slot_id,
            phase=spec.phase,
            exact_match_at_1=exact_1,
            pass_at_2=pass_2,
            passed=exact_1,
            cell_accuracy_at_1=cell_acc_1,
            budget_ok=True,
            vm_calls_used=vm_calls_used,
            reason="ok" if exact_1 == 1 else "mismatch",
        )


_PROTECTED_ARTIFACT_NAMES: frozenset[str] = frozenset(
    {
        "bench_r0_sim.json",
        "s0_judge_calibration.json",
        "s0_noga02_calibration.json",
        "s0_noga03_calibration.json",
        "s0_noga04_calibration.json",
        "s1_noga01_results.json",
        "s1_noga02_results.json",
        "s1_noga03_results.json",
    }
)


def write_json_artifact(rel_artifact_path: str, payload: Any) -> str:
    """Write-only JSON exporter confined strictly to `artifacts/*.json` for future I/O-free S1 runners."""
    if not isinstance(rel_artifact_path, str) or not rel_artifact_path:
        raise ValueError("rel_artifact_path must be a non-empty string")
    artifacts_dir = (REPO_ROOT / "artifacts").resolve()
    candidate = (REPO_ROOT / rel_artifact_path).resolve()
    if candidate.parent != artifacts_dir or candidate.suffix != ".json":
        raise ValueError(
            f"write_json_artifact allows only direct children of artifacts/*.json, got {rel_artifact_path!r}"
        )
    if candidate.name in _PROTECTED_ARTIFACT_NAMES:
        raise ValueError(f"Refusing to overwrite protected prior artifact: {candidate.name!r}")
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    candidate.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return candidate.relative_to(REPO_ROOT).as_posix()

