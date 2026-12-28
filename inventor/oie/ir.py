"""SkillIR immutable expression trees, MDL complexity, and budgeted execution over S_0."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from inventor.oie.contract import BatchState, BudgetCounter
from inventor.oie.substrate import (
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
    op_iter_fixpoint,
    op_keep_color,
    op_map_color_carriers,
    op_mask_diff,
    op_mask_intersect,
    op_mask_overlay,
    op_recolor_one,
    op_shift_step,
    op_stat_recolor_nz,
    op_swap_colors,
)

MAX_SKILL_NODES = 64

_HEAD_FAST_ID_CACHE: dict[tuple[str, str, tuple[int | str, ...]], int] = {}


def _head_fast_id(kind: str, op: str, params: tuple[int | str, ...]) -> int:
    key = (kind, op, params)
    cached = _HEAD_FAST_ID_CACHE.get(key)
    if cached is not None:
        return cached
    acc = 2166136261
    for ch in kind:
        acc = ((acc ^ ord(ch)) * 16777619) & 0xFFFFFFFFFFFFFFFF
    for ch in op:
        acc = ((acc ^ ord(ch)) * 16777619) & 0xFFFFFFFFFFFFFFFF
    for p in params:
        s = str(p)
        for ch in s:
            acc = ((acc ^ ord(ch)) * 16777619) & 0xFFFFFFFFFFFFFFFF
    _HEAD_FAST_ID_CACHE[key] = acc
    return acc


@dataclass(frozen=True)
class SkillNode:
    """Immutable SkillIR AST node supporting S_0 ops, 0-arg macros, and higher-order slots."""

    kind: str  # "INPUT", "SLOT", "PRIM", "FIXPOINT", "CARRIER_MAP", "PEEL_MAP", "COMBINATOR_APP"
    op: str = ""
    params: tuple[int | str, ...] = ()
    args: tuple["SkillNode", ...] = ()
    _nc: int = 0
    _fast_id: int = 0

    def __post_init__(self) -> None:
        nc = 1
        acc = _head_fast_id(self.kind, self.op, self.params)
        for a in self.args:
            nc += a._nc
            acc = ((acc ^ a._fast_id) * 16777619) & 0xFFFFFFFFFFFFFFFF
        object.__setattr__(self, "_nc", nc)
        object.__setattr__(self, "_fast_id", acc)

    @property
    def node_count(self) -> int:
        return self._nc

    @property
    def mdl_bits(self) -> float:
        # Compact deterministic coding cost in bits
        base = 1.0 if self.kind in ("INPUT", "SLOT") else 4.2
        if self.kind == "COMBINATOR_APP":
            base = 3.2
        param_cost = 2.0 * len(self.params)
        return base + param_cost + sum(a.mdl_bits for a in self.args)

    @property
    def canonical_key(self) -> str:
        if self.kind == "INPUT":
            return "X"
        if self.kind == "STATE":
            return "S"
        if self.kind == "SLOT":
            if self.args:
                return f"F{self.params[0]}({','.join(a.canonical_key for a in self.args)})"
            return f"F{self.params[0]}"
        p_str = ",".join(str(p) for p in self.params)
        a_str = ",".join(a.canonical_key for a in self.args)
        if self.kind == "PRIM":
            return f"{self.op}[{p_str}]({a_str})" if p_str else f"{self.op}({a_str})"
        return f"{self.kind}:{self.op}[{p_str}]({a_str})"

    def substitute_input(self, replacement: "SkillNode") -> "SkillNode":
        if self.kind == "INPUT":
            return replacement
        if self.kind == "STATE":
            return self
        return SkillNode(
            kind=self.kind,
            op=self.op,
            params=self.params,
            args=tuple(a.substitute_input(replacement) for a in self.args),
        )

    def uses_state(self) -> bool:
        if self.kind == "STATE":
            return True
        return any(a.uses_state() for a in self.args)

    def instantiate_slots(self, slot_fns: tuple["SkillNode", ...]) -> "SkillNode":
        """Replace higher-order SLOT(i)(arg) nodes by applying slot_fns[i] to arg."""
        if self.kind == "SLOT":
            idx = int(self.params[0])
            fn_template = slot_fns[idx]
            if self.args:
                bound_arg = self.args[0].instantiate_slots(slot_fns)
                return fn_template.substitute_input(bound_arg)
            return fn_template
        return SkillNode(
            kind=self.kind,
            op=self.op,
            params=self.params,
            args=tuple(a.instantiate_slots(slot_fns) for a in self.args),
        )

    def uses_slot(self) -> bool:
        if self.kind == "SLOT":
            return True
        return any(a.uses_slot() for a in self.args)


@dataclass(frozen=True)
class HigherOrderCombinator:
    """Higher-order combinator C(f_0, ..., f_{k-1}) extracted via anti-unification."""

    name: str
    arity: int  # number of functional slots (1 or 2)
    template: SkillNode
    support_count: int
    mdl_gain_bits: float

    def apply(self, slot_fns: tuple[SkillNode, ...]) -> SkillNode:
        if len(slot_fns) != self.arity:
            raise ValueError(f"Combinator {self.name} expects {self.arity} slot fns, got {len(slot_fns)}")
        return SkillNode(
            kind="COMBINATOR_APP",
            op=self.name,
            params=(),
            args=slot_fns,
        )


X_NODE = SkillNode(kind="INPUT")
STATE_NODE = SkillNode(kind="STATE")


def prim(op: str, params: tuple[int | str, ...], *args: SkillNode) -> SkillNode:
    return SkillNode(kind="PRIM", op=op, params=params, args=args)


def slot_app(idx: int, arg: SkillNode) -> SkillNode:
    return SkillNode(kind="SLOT", op="", params=(idx,), args=(arg,))


def fixpoint_node(body: SkillNode, init: SkillNode, max_steps: int = 8) -> SkillNode:
    return SkillNode(kind="FIXPOINT", op="fix", params=(max_steps,), args=(body, init))


def carrier_map_node(body: SkillNode, base: SkillNode) -> SkillNode:
    return SkillNode(kind="CARRIER_MAP", op="cmap", params=(), args=(body, base))


def peel_map_node(
    extract_node: SkillNode,
    transform_node: SkillNode,
    base_node: SkillNode,
    max_carriers: int = 16,
) -> SkillNode:
    """Higher-order carrier peeling loop: extract -> transform -> overlay -> subtract until empty."""
    return SkillNode(
        kind="PEEL_MAP",
        op="peel",
        params=(max_carriers,),
        args=(extract_node, transform_node, base_node),
    )


def execute_skill(
    node: SkillNode,
    batch: BatchState,
    budget: BudgetCounter,
    combinators: Mapping[str, HigherOrderCombinator] | None = None,
    state_batch: BatchState | None = None,
) -> BatchState:
    """Execute a SkillNode on a BatchState, charging every S_0 operation to BudgetCounter.

    When a FIXPOINT body references STATE_NODE, `batch` stays bound to the original
    input X while `state_batch` tracks the current fixpoint state `cur`. Legacy
    FIXPOINT bodies referencing only X_NODE keep 100% backwards-compatible behavior.
    """
    kind = node.kind
    if kind == "INPUT":
        return batch
    if kind == "STATE":
        return state_batch if state_batch is not None else batch

    if kind == "COMBINATOR_APP":
        if combinators is None or node.op not in combinators:
            raise ValueError(f"Unknown combinator: {node.op}")
        comb = combinators[node.op]
        expanded = comb.template.instantiate_slots(node.args)
        return execute_skill(expanded, batch, budget, combinators, state_batch)

    if kind == "FIXPOINT":
        body_node, init_node = node.args
        max_steps = int(node.params[0]) if node.params else 8
        init_state = execute_skill(init_node, batch, budget, combinators, state_batch)
        if body_node.uses_state():
            return op_iter_fixpoint(
                lambda cur, b: execute_skill(body_node, batch, b, combinators, cur),
                init_state,
                max_steps,
                budget,
            )
        return op_iter_fixpoint(
            lambda cur, b: execute_skill(body_node, cur, b, combinators, state_batch),
            init_state,
            max_steps,
            budget,
        )

    if kind == "CARRIER_MAP":
        body_node, base_node = node.args
        base_state = execute_skill(base_node, batch, budget, combinators, state_batch)
        return op_map_color_carriers(
            base_state,
            lambda cur, b: execute_skill(body_node, cur, b, combinators, None),
            budget,
        )

    if kind == "PEEL_MAP":
        extract_node, transform_node, base_node = node.args
        max_carriers = min(int(node.params[0]) if node.params else 16, 16)
        rem = execute_skill(base_node, batch, budget, combinators, state_batch)
        acc: BatchState | None = None
        for _ in range(max_carriers):
            budget.tick(1)
            carrier = execute_skill(extract_node, rem, budget, combinators, None)
            if all(g.nonzero_mask == 0 for g in carrier.grids):
                break
            mapped = execute_skill(transform_node, carrier, budget, combinators, None)
            if acc is None:
                acc = mapped
            else:
                acc = op_mask_overlay(acc, mapped, 0, budget)
            next_rem = op_mask_diff(rem, carrier, budget)
            if next_rem.signature == rem.signature:
                break
            rem = next_rem
        return acc if acc is not None else rem

    if kind != "PRIM":
        raise ValueError(f"Cannot execute unresolved SkillNode kind: {kind}")

    op = node.op
    p = node.params
    if op == "shift_step":
        arg0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_shift_step(arg0, int(p[0]), int(p[1]), int(p[2]), budget)
    if op == "dilate_step":
        arg0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_dilate_step(arg0, int(p[0]), int(p[1]), budget)
    if op == "recolor_one":
        arg0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_recolor_one(arg0, int(p[0]), int(p[1]), budget)
    if op == "swap_colors":
        arg0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_swap_colors(arg0, int(p[0]), int(p[1]), budget)
    if op == "keep_color":
        arg0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_keep_color(arg0, int(p[0]), budget)
    if op == "mask_overlay":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        a1 = execute_skill(node.args[1], batch, budget, combinators, state_batch)
        return op_mask_overlay(a0, a1, int(p[0]), budget)
    if op == "mask_intersect":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        a1 = execute_skill(node.args[1], batch, budget, combinators, state_batch)
        return op_mask_intersect(a0, a1, budget)
    if op == "mask_diff":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        a1 = execute_skill(node.args[1], batch, budget, combinators, state_batch)
        return op_mask_diff(a0, a1, budget)
    if op == "frame_mirror_row":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_frame_mirror_row(a0, budget)
    if op == "frame_mirror_col":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_frame_mirror_col(a0, budget)
    if op == "frame_transpose":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_frame_transpose(a0, budget)
    if op == "axis_compact":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_axis_compact(a0, int(p[0]), int(p[1]), budget)
    if op == "axis_repeat":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_axis_repeat(a0, int(p[0]), int(p[1]), budget)
    if op == "axis_tile":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_axis_tile(a0, int(p[0]), int(p[1]), budget)
    if op == "axis_slice_mask":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        a1 = execute_skill(node.args[1], batch, budget, combinators, state_batch)
        return op_axis_slice_mask(a0, a1, int(p[0]), bool(p[1]), budget)
    if op == "axis_repeat_to_ref":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        a1 = execute_skill(node.args[1], batch, budget, combinators, state_batch)
        return op_axis_repeat_to_ref(a0, a1, int(p[0]), budget)
    if op == "axis_tile_to_ref":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        a1 = execute_skill(node.args[1], batch, budget, combinators, state_batch)
        return op_axis_tile_to_ref(a0, a1, int(p[0]), budget)
    if op == "first_nonzero_seed":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_first_nonzero_seed(a0, budget)
    if op == "grow_step_masked":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        a1 = execute_skill(node.args[1], batch, budget, combinators, state_batch)
        return op_grow_step_masked(a0, a1, int(p[0]), int(p[1]), budget)
    if op == "stat_recolor_nz":
        a0 = execute_skill(node.args[0], batch, budget, combinators, state_batch)
        return op_stat_recolor_nz(a0, str(p[0]), budget)

    raise ValueError(f"Unknown S_0 primitive: {op}")
