"""Autonomous algebraic identity discovery and rewrite engine P_1 -> P_2 over S_0."""

from __future__ import annotations

import random
from dataclasses import dataclass

from inventor.oie.contract import BatchState, BitGrid, BudgetCounter, BudgetExceeded
from inventor.oie.ir import SkillNode, X_NODE, execute_skill, prim

VAR_A = SkillNode(kind="SLOT", op="", params=(0,), args=())
VAR_B = SkillNode(kind="SLOT", op="", params=(1,), args=())


@dataclass(frozen=True)
class RewriteRule:
    """Verified algebraic rewrite rule lhs -> rhs with 0 counterexamples on probe grids."""

    name: str
    lhs: SkillNode
    rhs: SkillNode
    probe_count: int
    mdl_saved_bits: float


def build_probe_batches(seed: int, num_probes: int = 72) -> tuple[list[BatchState], list[BatchState]]:
    """Generate >= 64 diverse rectangular & square probe BitGrids packed into paired batches."""
    rng = random.Random(seed ^ 0x5EED905)
    shapes = (
        (3, 3),
        (3, 5),
        (5, 3),
        (4, 4),
        (4, 6),
        (6, 4),
        (5, 5),
        (6, 6),
        (2, 4),
        (4, 2),
        (5, 7),
        (7, 5),
    )
    grids_a: list[BitGrid] = []
    grids_b: list[BitGrid] = []
    for i in range(num_probes):
        h, w = shapes[i % len(shapes)]
        # Vary density and color palette across probes (including sparse, dense, all-zero, all-color)
        mode = i % 6
        rows_a: list[list[int]] = []
        rows_b: list[list[int]] = []
        for _ in range(h):
            ra: list[int] = []
            rb: list[int] = []
            for _ in range(w):
                if mode == 0:
                    ra.append(0 if rng.random() < 0.72 else rng.randint(1, 3))
                    rb.append(0 if rng.random() < 0.72 else rng.randint(1, 3))
                elif mode == 1:
                    ra.append(0 if rng.random() < 0.35 else rng.randint(1, 5))
                    rb.append(0 if rng.random() < 0.35 else rng.randint(1, 5))
                elif mode == 2:
                    ra.append(rng.randint(0, 2))
                    rb.append(rng.randint(0, 2))
                elif mode == 3:
                    ra.append(0 if rng.random() < 0.85 else rng.randint(1, 2))
                    rb.append(0 if rng.random() < 0.50 else rng.randint(1, 4))
                elif mode == 4:
                    ra.append(rng.randint(1, 4))
                    rb.append(rng.randint(0, 4))
                else:
                    ra.append(0 if rng.random() < 0.55 else rng.choice((1, 2, 7)))
                    rb.append(0 if rng.random() < 0.55 else rng.choice((1, 2, 7)))
            rows_a.append(ra)
            rows_b.append(rb)
        grids_a.append(BitGrid.from_rows(rows_a))
        grids_b.append(BitGrid.from_rows(rows_b))

    # Pack into batches of 8 grids (9 batches = 72 grids)
    batch_size = 8
    batches_a = [BatchState(tuple(grids_a[k : k + batch_size])) for k in range(0, num_probes, batch_size)]
    batches_b = [BatchState(tuple(grids_b[k : k + batch_size])) for k in range(0, num_probes, batch_size)]
    return batches_a, batches_b


def _eval_pattern_on_batch(pattern: SkillNode, batch_a: BatchState, batch_b: BatchState, budget: BudgetCounter) -> BatchState:
    """Evaluate a schematic rule pattern with VAR_A -> batch_a and VAR_B -> batch_b."""
    if pattern.kind == "SLOT":
        idx = int(pattern.params[0])
        return batch_a if idx == 0 else batch_b
    if pattern.kind == "INPUT":
        return batch_a
    if pattern.kind == "PRIM":
        if len(pattern.args) == 1:
            sub = _eval_pattern_on_batch(pattern.args[0], batch_a, batch_b, budget)
            single = SkillNode(kind="PRIM", op=pattern.op, params=pattern.params, args=(X_NODE,))
            return execute_skill(single, sub, budget)
        if len(pattern.args) == 2:
            s0 = _eval_pattern_on_batch(pattern.args[0], batch_a, batch_b, budget)
            s1 = _eval_pattern_on_batch(pattern.args[1], batch_a, batch_b, budget)
            # Combine through substrate via temporary execute_skill wrappers
            # Note: binary ops take two BatchStates directly
            return _exec_binary_pattern(pattern.op, pattern.params, s0, s1, budget)
    raise ValueError(f"Unsupported pattern node in rewrite fuzzing: {pattern}")


def _exec_binary_pattern(
    op: str,
    params: tuple[int | str, ...],
    s0: BatchState,
    s1: BatchState,
    budget: BudgetCounter,
) -> BatchState:
    from inventor.oie.substrate import (
        op_axis_repeat_to_ref,
        op_axis_slice_mask,
        op_axis_tile_to_ref,
        op_mask_diff,
        op_mask_intersect,
        op_mask_overlay,
    )

    if op == "mask_overlay":
        return op_mask_overlay(s0, s1, int(params[0]), budget)
    if op == "mask_intersect":
        return op_mask_intersect(s0, s1, budget)
    if op == "mask_diff":
        return op_mask_diff(s0, s1, budget)
    if op == "axis_slice_mask":
        return op_axis_slice_mask(s0, s1, int(params[0]), bool(params[1]), budget)
    if op == "axis_repeat_to_ref":
        return op_axis_repeat_to_ref(s0, s1, int(params[0]), budget)
    if op == "axis_tile_to_ref":
        return op_axis_tile_to_ref(s0, s1, int(params[0]), budget)
    raise ValueError(f"Unsupported binary op in rewrite fuzzing: {op}")


def _match_pattern(pattern: SkillNode, target: SkillNode, env: dict[int, SkillNode]) -> bool:
    if pattern.kind == "SLOT" and not pattern.args:
        idx = int(pattern.params[0])
        prev = env.get(idx)
        if prev is None:
            env[idx] = target
            return True
        return prev == target
    if (
        pattern.kind != target.kind
        or pattern.op != target.op
        or pattern.params != target.params
        or len(pattern.args) != len(target.args)
    ):
        return False
    return all(_match_pattern(pa, ta, env) for pa, ta in zip(pattern.args, target.args))


def _apply_pattern(pattern: SkillNode, env: dict[int, SkillNode]) -> SkillNode:
    if pattern.kind == "SLOT" and not pattern.args:
        return env[int(pattern.params[0])]
    return SkillNode(
        kind=pattern.kind,
        op=pattern.op,
        params=pattern.params,
        args=tuple(_apply_pattern(a, env) for a in pattern.args),
    )


class RewriteEngine:
    """Applies verified algebraic rewrite rules P_1 -> P_2 bottom-up with O(1) _fast_id memoization."""

    def __init__(self, rules: list[RewriteRule] | None = None) -> None:
        self.rules: tuple[RewriteRule, ...] = tuple(rules or ())
        self._by_root: dict[tuple[str, str, tuple[int | str, ...]], list[RewriteRule]] = {}
        for r in self.rules:
            k = (r.lhs.kind, r.lhs.op, r.lhs.params)
            self._by_root.setdefault(k, []).append(r)
        self.total_rewrites = 0
        # Pure deterministic memo table: _fast_id -> (canonical_node, rewrites_applied)
        self._memo: dict[int, tuple[SkillNode, int]] = {}
        self._canonical_ids: set[int] = {X_NODE._fast_id}
        self._max_memo_entries = 262_144

    def clear_cache(self) -> None:
        self._memo.clear()
        self._canonical_ids = {X_NODE._fast_id}

    def has_root_rule(self, kind: str, op: str, params: tuple[int | str, ...]) -> bool:
        return (kind, op, params) in self._by_root

    def is_canonical(self, node: SkillNode) -> bool:
        return node._fast_id in self._canonical_ids

    def rewrite(self, expr: SkillNode, *, max_passes: int = 4) -> SkillNode:
        if not self.rules:
            return expr
        fid = expr._fast_id
        canon_ids = self._canonical_ids
        if fid in canon_ids:
            return expr
        memo = self._memo
        cached = memo.get(fid)
        if cached is not None:
            canon, rw = cached
            if rw:
                self.total_rewrites += rw
            return canon

        # O(1) allocation-free fast-path when immediate children are already canonical
        args = expr.args
        nargs = len(args)
        if nargs == 1:
            children_canon = args[0]._fast_id in canon_ids
        elif nargs == 2:
            children_canon = args[0]._fast_id in canon_ids and args[1]._fast_id in canon_ids
        elif nargs == 0:
            children_canon = True
        else:
            children_canon = all(a._fast_id in canon_ids for a in args)

        if children_canon:
            candidates = self._by_root.get((expr.kind, expr.op, expr.params))
            if not candidates:
                if len(canon_ids) >= self._max_memo_entries:
                    self.clear_cache()
                    canon_ids = self._canonical_ids
                canon_ids.add(fid)
                return expr
            for rule in candidates:
                env: dict[int, SkillNode] = {}
                if _match_pattern(rule.lhs, expr, env):
                    reduced = _apply_pattern(rule.rhs, env)
                    self.total_rewrites += 1
                    sub_rw_before = self.total_rewrites
                    final = self.rewrite(reduced, max_passes=max_passes - 1) if max_passes > 1 else reduced
                    sub_rw = self.total_rewrites - sub_rw_before
                    if len(memo) >= self._max_memo_entries:
                        self.clear_cache()
                        memo = self._memo
                        canon_ids = self._canonical_ids
                    memo[fid] = (final, 1 + sub_rw)
                    canon_ids.add(final._fast_id)
                    return final
            if len(canon_ids) >= self._max_memo_entries:
                self.clear_cache()
                canon_ids = self._canonical_ids
            canon_ids.add(fid)
            return expr

        cur = expr
        total_rw = 0
        for _ in range(max_passes):
            nxt, step_rw = self._rewrite_once(cur)
            total_rw += step_rw
            if nxt == cur:
                break
            cur = nxt
            if cur._fast_id in canon_ids:
                break
            sub_hit = memo.get(cur._fast_id)
            if sub_hit is not None:
                cur, sub_rw = sub_hit
                total_rw += sub_rw
                break

        if len(memo) >= self._max_memo_entries or len(canon_ids) >= self._max_memo_entries:
            self.clear_cache()
            memo = self._memo
            canon_ids = self._canonical_ids
        if total_rw == 0:
            canon_ids.add(fid)
        else:
            memo[fid] = (cur, total_rw)
            canon_ids.add(cur._fast_id)
            self.total_rewrites += total_rw
        return cur

    def _rewrite_once(self, node: SkillNode) -> tuple[SkillNode, int]:
        fid = node._fast_id
        if fid in self._canonical_ids:
            return node, 0
        cached = self._memo.get(fid)
        if cached is not None:
            return cached

        rw_acc = 0
        if node.args:
            new_args_list: list[SkillNode] = []
            changed = False
            for a in node.args:
                ra, a_rw = self._rewrite_once(a)
                rw_acc += a_rw
                if ra != a:
                    changed = True
                new_args_list.append(ra)
            if changed:
                node = SkillNode(kind=node.kind, op=node.op, params=node.params, args=tuple(new_args_list))

        candidates = self._by_root.get((node.kind, node.op, node.params))
        if candidates:
            for rule in candidates:
                env: dict[int, SkillNode] = {}
                if _match_pattern(rule.lhs, node, env):
                    return _apply_pattern(rule.rhs, env), rw_acc + 1
        return node, rw_acc


def discover_algebraic_rewrite_rules(
    *,
    seed: int,
    budget: BudgetCounter,
    num_probes: int = 72,
) -> tuple[RewriteEngine, dict[str, int]]:
    """Autonomously discover and verify algebraic rewrite rules P_1 -> P_2 over >= 64 probe grids.

    All evaluations are strictly charged to the provided Phase I global BudgetCounter.
    """
    batches_a, batches_b = build_probe_batches(seed, num_probes=num_probes)

    # 1. Enumerate small schematic S_0 expressions over VAR_A (and VAR_B for binary laws)
    frame_ops = ("frame_mirror_row", "frame_mirror_col", "frame_transpose")
    unary_patterns: list[SkillNode] = [VAR_A]
    # Depth 1 frame ops + elementary idempotent ops
    d1_frame = [prim(op, (), VAR_A) for op in frame_ops]
    unary_patterns.extend(d1_frame)
    # Depth 2 frame compositions (9)
    d2_frame = [prim(op2, (), n1) for n1 in d1_frame for op2 in frame_ops]
    unary_patterns.extend(d2_frame)
    # Depth 3 frame compositions (27) — yields full D_4 dihedral reduction table!
    d3_frame = [prim(op3, (), n2) for n2 in d2_frame for op3 in frame_ops]
    unary_patterns.extend(d3_frame)

    # Idempotence & involution checks for first_nonzero_seed, axis_compact, stat_recolor_nz, keep_color, swap_colors, recolor_one
    for op_name, p in (
        ("first_nonzero_seed", ()),
        ("axis_compact", (0, 0)),
        ("axis_compact", (1, 0)),
        ("stat_recolor_nz", ("MOST_FREQ_NZ",)),
        ("stat_recolor_nz", ("LEAST_FREQ_NZ",)),
        ("keep_color", (1,)),
        ("keep_color", (2,)),
        ("recolor_one", (1, 2)),
        ("recolor_one", (2, 1)),
        ("swap_colors", (1, 2)),
    ):
        n1 = prim(op_name, p, VAR_A)
        n2 = prim(op_name, p, n1)
        unary_patterns.append(n1)
        unary_patterns.append(n2)

    # Mask self-identities over VAR_A
    zero_a = prim("mask_diff", (), VAR_A, VAR_A)
    unary_patterns.extend(
        [
            zero_a,
            prim("mask_overlay", (0,), VAR_A, VAR_A),
            prim("mask_intersect", (), VAR_A, VAR_A),
            prim("mask_overlay", (0,), VAR_A, zero_a),
            prim("mask_overlay", (0,), zero_a, VAR_A),
            prim("mask_intersect", (), VAR_A, zero_a),
            prim("mask_intersect", (), zero_a, VAR_A),
            prim("mask_diff", (), VAR_A, zero_a),
            prim("mask_diff", (), zero_a, VAR_A),
            prim("first_nonzero_seed", (), zero_a),
            prim("frame_mirror_row", (), zero_a),
            prim("frame_mirror_col", (), zero_a),
        ]
    )

    # Binary laws over (VAR_A, VAR_B)
    binary_patterns: list[SkillNode] = [
        VAR_A,
        VAR_B,
        prim("mask_overlay", (0,), VAR_A, VAR_B),
        prim("mask_overlay", (0,), VAR_A, prim("mask_overlay", (0,), VAR_A, VAR_B)),
        prim("mask_overlay", (0,), prim("mask_overlay", (0,), VAR_A, VAR_B), VAR_B),
        prim("mask_intersect", (), VAR_A, VAR_B),
        prim("mask_intersect", (), prim("mask_intersect", (), VAR_A, VAR_B), VAR_B),
        prim("mask_intersect", (), prim("mask_intersect", (), VAR_A, VAR_B), VAR_A),
        prim("mask_diff", (), VAR_A, VAR_B),
        prim("mask_diff", (), prim("mask_diff", (), VAR_A, VAR_B), VAR_B),
        prim("axis_repeat_to_ref", (0,), VAR_A, VAR_A),
        prim("axis_repeat_to_ref", (1,), VAR_A, VAR_A),
        prim("axis_tile_to_ref", (0,), VAR_A, VAR_A),
        prim("axis_tile_to_ref", (1,), VAR_A, VAR_A),
    ]

    rules: list[RewriteRule] = []
    seen_lhs: set[str] = set()
    ops_before = budget.ops

    def _collect_group(patterns: list[SkillNode], group_tag: str) -> None:
        # Deduplicate pattern ASTs
        unique_pats = list({p.canonical_key: p for p in patterns}.values())
        sig_groups: dict[tuple[tuple[tuple[int, int, tuple[int, ...]], ...], ...], list[SkillNode]] = {}
        for pat in unique_pats:
            if budget.remaining < len(batches_a) * 4:
                break
            try:
                sigs = tuple(
                    _eval_pattern_on_batch(pat, ba, bb, budget).signature
                    for ba, bb in zip(batches_a, batches_b)
                )
            except BudgetExceeded:
                break
            sig_groups.setdefault(sigs, []).append(pat)

        for members in sig_groups.values():
            if len(members) < 2:
                continue
            members.sort(key=lambda n: (n.node_count, n.mdl_bits, n.canonical_key))
            canon = members[0]
            for other in members[1:]:
                # Only orient rules strictly reducing node_count or mdl_bits (guarantees termination!)
                if (other.node_count, other.mdl_bits) <= (canon.node_count, canon.mdl_bits):
                    continue
                lhs_key = other.canonical_key
                if lhs_key in seen_lhs:
                    continue
                seen_lhs.add(lhs_key)
                rules.append(
                    RewriteRule(
                        name=f"R_{group_tag}_{len(rules):02d}",
                        lhs=other,
                        rhs=canon,
                        probe_count=num_probes,
                        mdl_saved_bits=round(other.mdl_bits - canon.mdl_bits, 4),
                    )
                )

    _collect_group(unary_patterns, "U")
    _collect_group(binary_patterns, "B")

    # Sort rules so larger/more specific LHS patterns match first
    rules.sort(key=lambda r: (-r.lhs.node_count, -r.mdl_saved_bits, r.lhs.canonical_key))
    stats = {
        "rules_discovered": len(rules),
        "probe_count": num_probes,
        "fuzz_ops_used": budget.ops - ops_before,
    }
    return RewriteEngine(rules), stats
