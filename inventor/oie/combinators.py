"""Pure structural anti-unification for Higher-Order Combinators C(f, g) in SkillIR."""

from __future__ import annotations

from typing import Callable, Sequence

from inventor.oie.contract import BudgetCounter, BudgetExceeded, GoalContract
from inventor.oie.ir import HigherOrderCombinator, SkillNode, X_NODE, execute_skill, slot_app
from inventor.oie.mdl_guard import CausalMDLGuard, compute_dag_mdl_bits


def minimize_skill_causally(
    expr: SkillNode,
    contract: GoalContract,
    *,
    budget_limit: int = 2_000,
    shared_budget: BudgetCounter | None = None,
) -> SkillNode:
    """Paid delta-debugging minimization of a solved SkillNode under BudgetCounter.

    Eliminates redundant binary/unary wrappers while preserving exact_all on contract.
    When shared_budget is supplied, charges strictly to that shared BudgetCounter (capped
    at budget_limit ops spent in minimization).
    """
    budget = shared_budget if shared_budget is not None else BudgetCounter(budget_limit)
    start_ops = budget.ops
    x_batch = contract.initial_batch()

    def _works(cand: SkillNode) -> bool:
        if (budget.ops - start_ops) >= budget_limit or budget.remaining < 4:
            return False
        try:
            st = execute_skill(cand, x_batch, budget)
            ev = contract.evaluate_goal(st, budget)
            return ev.exact_all
        except (BudgetExceeded, ValueError):
            return False

    def _shrink(node: SkillNode, rebuild: Callable[[SkillNode], SkillNode]) -> SkillNode:
        if (budget.ops - start_ops) >= budget_limit or budget.remaining < 4:
            return node
        if node.args:
            for arg in node.args:
                cand_full = rebuild(arg)
                if _works(cand_full):
                    return _shrink(arg, rebuild)
            cur_args = list(node.args)
            changed = True
            while changed and (budget.ops - start_ops) < budget_limit:
                changed = False
                for i in range(len(cur_args)):
                    def _sub_rebuild(
                        new_child: SkillNode,
                        _i: int = i,
                        _args: list[SkillNode] = cur_args,
                    ) -> SkillNode:
                        nxt_args = list(_args)
                        nxt_args[_i] = new_child
                        return rebuild(
                            SkillNode(kind=node.kind, op=node.op, params=node.params, args=tuple(nxt_args))
                        )

                    shrunk_child = _shrink(cur_args[i], _sub_rebuild)
                    if shrunk_child != cur_args[i]:
                        cur_args[i] = shrunk_child
                        changed = True
            rebuilt = SkillNode(kind=node.kind, op=node.op, params=node.params, args=tuple(cur_args))
            for arg in cur_args:
                if _works(rebuild(arg)):
                    return arg
            return rebuilt
        return node

    cur = expr
    for _ in range(4):
        if (budget.ops - start_ops) >= budget_limit:
            break
        nxt = _shrink(cur, lambda n: n)
        if nxt == cur:
            break
        cur = nxt
    return cur


def _extract_unary_fn_from_diff(sub: SkillNode, common_arg: SkillNode) -> SkillNode | None:
    """If `sub` applies a single-input transformation to `common_arg`, return the unary fn template."""
    if sub == common_arg:
        return X_NODE
    if sub.kind == "PRIM" and len(sub.args) == 1 and sub.args[0] == common_arg:
        return SkillNode(kind="PRIM", op=sub.op, params=sub.params, args=(X_NODE,))
    if sub.kind == "PRIM" and len(sub.args) == 1:
        inner = _extract_unary_fn_from_diff(sub.args[0], common_arg)
        if inner is not None:
            return SkillNode(kind="PRIM", op=sub.op, params=sub.params, args=(inner,))
    if sub.kind == "FIXPOINT" and len(sub.args) == 2 and sub.args[1] == common_arg:
        return SkillNode(kind="FIXPOINT", op=sub.op, params=sub.params, args=(sub.args[0], X_NODE))
    if sub.kind == "CARRIER_MAP" and len(sub.args) == 2 and sub.args[1] == common_arg:
        return SkillNode(kind="CARRIER_MAP", op=sub.op, params=sub.params, args=(sub.args[0], X_NODE))
    return None


def _unary_chain_suffixes(node: SkillNode) -> list[SkillNode]:
    """Return all unary-chain suffixes from node down to its base argument (largest first)."""
    suffixes: list[SkillNode] = [node]
    cur = node
    while cur.kind == "PRIM" and len(cur.args) == 1:
        cur = cur.args[0]
        suffixes.append(cur)
    return suffixes


def _find_common_leaf_arg(a: SkillNode, b: SkillNode) -> SkillNode | None:
    """Find the largest (highest) common unary-chain suffix shared by two differing subtrees."""
    suf_a = _unary_chain_suffixes(a)
    set_b = set(_unary_chain_suffixes(b))
    for cand in suf_a:
        if cand in set_b:
            return cand
    return None


def _has_unbound_state(node: SkillNode, in_fixpoint_body: bool = False) -> bool:
    """Return True if STATE_NODE appears outside the step-body of a FIXPOINT node."""
    if node.kind == "STATE":
        return not in_fixpoint_body
    if node.kind == "FIXPOINT" and len(node.args) == 2:
        return _has_unbound_state(node.args[0], True) or _has_unbound_state(node.args[1], in_fixpoint_body)
    return any(_has_unbound_state(c, in_fixpoint_body) for c in node.args)


def _concrete_op_count(n: SkillNode) -> int:
    if n.kind in ("INPUT", "STATE"):
        return 0
    if n.kind == "SLOT":
        return sum(_concrete_op_count(c) for c in n.args)
    return 1 + sum(_concrete_op_count(c) for c in n.args)


def _has_rich_combinator_skeleton(tmpl: SkillNode) -> bool:
    """Reject degenerate wrappers (C(x)=x, C(f)=f(x)); require real concrete skeleton ops."""
    if tmpl.kind in ("INPUT", "STATE"):
        return False
    if tmpl.kind == "SLOT" and _concrete_op_count(tmpl) == 0:
        return False
    if _concrete_op_count(tmpl) >= 2:
        return True
    if tmpl.kind in ("FIXPOINT", "CARRIER_MAP", "PEEL_MAP"):
        return True
    if tmpl.kind == "PRIM" and tmpl.op in (
        "mask_overlay",
        "mask_diff",
        "mask_intersect",
        "axis_slice_mask",
        "axis_repeat_to_ref",
        "axis_tile_to_ref",
        "grow_step_masked",
    ):
        return any(a.kind == "PRIM" or a.kind == "INPUT" for a in tmpl.args)
    return False


def anti_unify_pair(
    a: SkillNode,
    b: SkillNode,
    *,
    max_slots: int = 2,
    allow_rich_binary_skeleton: bool = False,
) -> tuple[SkillNode, tuple[SkillNode, ...], tuple[SkillNode, ...]] | None:
    """Plotkin-style higher-order anti-unification of two SkillNode trees.

    Identical structural constructors are preserved; differing unary operator subtrees
    over a shared argument are abstracted into functional slots SLOT(0), SLOT(1).
    Returns (template, a_slot_fns, b_slot_fns) or None if no valid higher-order template exists.
    """
    slot_map: dict[tuple[str, str], int] = {}
    a_fns: list[SkillNode] = []
    b_fns: list[SkillNode] = []

    def _lgg(n1: SkillNode, n2: SkillNode) -> SkillNode | None:
        if n1 == n2:
            return n1
        if (
            n1.kind == n2.kind
            and n1.op == n2.op
            and n1.params == n2.params
            and len(n1.args) == len(n2.args)
            and n1.args
        ):
            rec_args: list[SkillNode] = []
            for c1, c2 in zip(n1.args, n2.args):
                merged = _lgg(c1, c2)
                if merged is None:
                    return None
                rec_args.append(merged)
            return SkillNode(kind=n1.kind, op=n1.op, params=n1.params, args=tuple(rec_args))

        common_base = _find_common_leaf_arg(n1, n2)
        if common_base is None:
            return None
        if (
            n1.kind == "PRIM"
            and n2.kind == "PRIM"
            and len(n1.args) == 1
            and len(n2.args) == 1
            and n1.args[0].kind == "PRIM"
            and n2.args[0].kind == "PRIM"
            and len(n1.args[0].args) == 1
            and len(n2.args[0].args) == 1
            and n1.args[0].args[0] == common_base
            and n2.args[0].args[0] == common_base
            and common_base != X_NODE
            and len(a_fns) + 2 <= max_slots
        ):
            outer1 = SkillNode(kind="PRIM", op=n1.op, params=n1.params, args=(X_NODE,))
            outer2 = SkillNode(kind="PRIM", op=n2.op, params=n2.params, args=(X_NODE,))
            inner1 = SkillNode(kind="PRIM", op=n1.args[0].op, params=n1.args[0].params, args=(X_NODE,))
            inner2 = SkillNode(kind="PRIM", op=n2.args[0].op, params=n2.args[0].params, args=(X_NODE,))
            idx_in = len(a_fns)
            a_fns.append(inner1)
            b_fns.append(inner2)
            idx_out = len(a_fns)
            a_fns.append(outer1)
            b_fns.append(outer2)
            return slot_app(idx_out, slot_app(idx_in, common_base))

        fn1 = _extract_unary_fn_from_diff(n1, common_base)
        fn2 = _extract_unary_fn_from_diff(n2, common_base)
        if fn1 is None or fn2 is None:
            return None
        if fn1 == X_NODE and fn2 == X_NODE:
            return common_base
        pair_key = (fn1.canonical_key, fn2.canonical_key)
        idx = slot_map.get(pair_key)
        if idx is None:
            if len(a_fns) >= max_slots:
                return None
            idx = len(a_fns)
            slot_map[pair_key] = idx
            a_fns.append(fn1)
            b_fns.append(fn2)
        return slot_app(idx, common_base)

    tmpl = _lgg(a, b)
    if tmpl is None or not a_fns:
        return None
    if _has_unbound_state(tmpl):
        return None
    if any(_has_unbound_state(fn) for fn in a_fns) or any(_has_unbound_state(fn) for fn in b_fns):
        return None
    if allow_rich_binary_skeleton:
        if not _has_rich_combinator_skeleton(tmpl):
            return None
    else:
        if _concrete_op_count(tmpl) < 2:
            return None
    if tmpl.instantiate_slots(tuple(a_fns)) != a or tmpl.instantiate_slots(tuple(b_fns)) != b:
        return None
    return tmpl, tuple(a_fns), tuple(b_fns)


def _match_template(template: SkillNode, target: SkillNode) -> tuple[SkillNode, ...] | None:
    """Check if `target` is an instance of higher-order `template`; return slot bindings if so."""
    bindings: dict[int, SkillNode] = {}

    def _match(tmpl: SkillNode, tgt: SkillNode) -> bool:
        if tmpl.kind == "SLOT":
            idx = int(tmpl.params[0])
            expected_arg = tmpl.args[0]
            if expected_arg.kind == "SLOT":
                if tgt.kind != "PRIM" or len(tgt.args) != 1:
                    return False
                outer_fn = SkillNode(kind="PRIM", op=tgt.op, params=tgt.params, args=(X_NODE,))
                prev = bindings.get(idx)
                if prev is not None and prev != outer_fn:
                    return False
                bindings[idx] = outer_fn
                return _match(expected_arg, tgt.args[0])
            fn = _extract_unary_fn_from_diff(tgt, expected_arg)
            if fn is None:
                return False
            prev = bindings.get(idx)
            if prev is not None:
                return prev == fn
            bindings[idx] = fn
            return True
        if (
            tmpl.kind != tgt.kind
            or tmpl.op != tgt.op
            or tmpl.params != tgt.params
            or len(tmpl.args) != len(tgt.args)
        ):
            return False
        return all(_match(tc, gc) for tc, gc in zip(tmpl.args, tgt.args))

    if not _match(template, target):
        return None
    arity = len(bindings)
    if any(i not in bindings for i in range(arity)):
        return None
    return tuple(bindings[i] for i in range(arity))


def _collect_subtrees_with_origins(
    programs: list[SkillNode],
    origins: list[int],
) -> list[tuple[SkillNode, frozenset[int]]]:
    """Collect programs and non-trivial subtrees (node_count 3..24) tracking distinct origin task indices."""
    bag: dict[str, tuple[SkillNode, set[int]]] = {}

    def _walk(node: SkillNode, origin_id: int) -> None:
        if node.uses_slot() or node.kind in ("INPUT", "STATE"):
            return
        if 3 <= node.node_count <= 24 and not _has_unbound_state(node):
            key = node.canonical_key
            if key not in bag:
                bag[key] = (node, {origin_id})
            else:
                bag[key][1].add(origin_id)
        for c in node.args:
            _walk(c, origin_id)

    for prog, orig in zip(programs, origins):
        _walk(prog, orig)
    return [(n, frozenset(ids)) for n, ids in bag.values()]


def _skeleton_signature(node: SkillNode) -> str:
    """Coarse structural skeleton key (ignoring concrete color/axis numeric params) for diversity."""
    if node.kind == "INPUT":
        return "X"
    if node.kind == "SLOT":
        args_s = ",".join(_skeleton_signature(a) for a in node.args)
        return f"F({args_s})" if args_s else "F"
    args_s = ",".join(_skeleton_signature(a) for a in node.args)
    return f"{node.kind}:{node.op}({args_s})"


def discover_higher_order_combinators(
    programs: list[SkillNode],
    *,
    guard: CausalMDLGuard | None = None,
    max_combinators: int = 12,
    include_subtrees: bool = False,
    enforce_guard: bool = True,
    priority_programs: list[SkillNode] | None = None,
    task_origins: Sequence[int] | None = None,
) -> list[HigherOrderCombinator]:
    """Extract diverse, non-degenerate higher-order combinators C(f) and C(f, g) via anti-unification.

    Every admitted combinator MUST:
      - be supported by >= 2 DISTINCT origin tasks (when `task_origins` is provided; otherwise each
        input program is treated as a distinct task index),
      - yield strictly positive bitwise MDL compression gain (mdl_gain_bits > 0.0),
      - contain real concrete skeleton operations (never degenerate C(x)=x or C(f)=f(x)).
    """
    mdl_guard = guard if guard is not None else CausalMDLGuard()
    prio_keys = {p.canonical_key for p in (priority_programs or ())}
    origins = list(task_origins) if task_origins is not None else list(range(len(programs)))
    if len(origins) != len(programs):
        raise ValueError("task_origins length must match programs length")

    if include_subtrees:
        items = _collect_subtrees_with_origins(programs, origins)
    else:
        grouped: dict[str, tuple[SkillNode, set[int]]] = {}
        for p, orig in zip(programs, origins):
            if p.node_count >= 3 and not _has_unbound_state(p):
                k = p.canonical_key
                if k not in grouped:
                    grouped[k] = (p, {orig})
                else:
                    grouped[k][1].add(orig)
        items = [(n, frozenset(ids)) for n, ids in grouped.values()]

    items.sort(
        key=lambda item: (
            0 if item[0].canonical_key in prio_keys else 1,
            0 if 4 <= item[0].node_count <= 10 else 1,
            -len(item[1]),
            item[0].node_count,
            item[0].canonical_key,
        )
    )
    if len(items) > 140:
        items = items[:140]

    candidate_templates: dict[str, tuple[SkillNode, int]] = {}
    for i in range(len(items)):
        pi, orig_i = items[i]
        for j in range(i + 1, len(items)):
            pj, orig_j = items[j]
            # Require pairs coming from at least 2 distinct source tasks
            if len(orig_i | orig_j) < 2:
                continue
            res = anti_unify_pair(
                pi,
                pj,
                max_slots=2,
                allow_rich_binary_skeleton=include_subtrees,
            )
            if res is None:
                continue
            tmpl, a_fns, _ = res
            t_key = tmpl.canonical_key
            if t_key not in candidate_templates:
                candidate_templates[t_key] = (tmpl, len(a_fns))

    discovered: list[HigherOrderCombinator] = []
    for _, (tmpl, arity) in sorted(candidate_templates.items()):
        supporting_tasks: set[int] = set()
        # Keep the highest compression saving per distinct task so one task cannot inflate gain
        best_task_saving: dict[int, float] = {}
        prio_hits = 0
        for prog, orig_set in items:
            matched = _match_template(tmpl, prog)
            if matched is None:
                continue
            raw_bits = compute_dag_mdl_bits(prog, combinator_library_size=0)
            call_node = SkillNode(kind="COMBINATOR_APP", op="C", params=(), args=matched)
            comp_bits = compute_dag_mdl_bits(call_node, combinator_library_size=max_combinators)
            saving = raw_bits - comp_bits
            if saving <= 0.0:
                continue
            if prog.canonical_key in prio_keys:
                prio_hits += 1
            for tid in orig_set:
                supporting_tasks.add(tid)
                prev_s = best_task_saving.get(tid, 0.0)
                if saving > prev_s:
                    best_task_saving[tid] = saving

        distinct_support = len(supporting_tasks)
        if distinct_support < 2:
            continue
        tmpl_bits = compute_dag_mdl_bits(tmpl, combinator_library_size=0)
        mdl_gain = sum(best_task_saving.values()) - (tmpl_bits * 0.5)
        if mdl_gain <= 0.0:
            continue
        if enforce_guard and not mdl_guard.check_library_admission(
            tmpl,
            support_count=distinct_support,
            mdl_gain_bits=mdl_gain,
            delta_phi_is_novel=False,
        ):
            continue
        discovered.append(
            HigherOrderCombinator(
                name=f"C_HO_{len(discovered):02d}",
                arity=arity,
                template=tmpl,
                support_count=distinct_support,
                mdl_gain_bits=round(mdl_gain, 4),
            )
        )

    discovered.sort(
        key=lambda c: (-c.support_count, -c.mdl_gain_bits, -c.template.node_count, c.template.canonical_key)
    )
    selected: list[HigherOrderCombinator] = []
    skel_counts: dict[str, int] = {}
    for comb in discovered:
        sk = _skeleton_signature(comb.template)
        if skel_counts.get(sk, 0) >= 2:
            continue
        skel_counts[sk] = skel_counts.get(sk, 0) + 1
        selected.append(
            HigherOrderCombinator(
                name=f"C_HO_{len(selected):02d}",
                arity=comb.arity,
                template=comb.template,
                support_count=comb.support_count,
                mdl_gain_bits=comb.mdl_gain_bits,
            )
        )
        if len(selected) >= max_combinators:
            break
    return selected
