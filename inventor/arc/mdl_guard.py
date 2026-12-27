"""CausalMDLGuard: paid delta-debugging minimization, DAG macro rewriting, and LOO-MDL anti-memorization."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from inventor.arc.coalition import ArcCoalitionEntry, TaskBaselineRef, build_coalition_entry
from inventor.arc.grammar import (
    ObservableTaskProfile,
    check_test_predictions_invariants,
    safe_make_expr,
)
from judges.noga04_arc_judge import (
    ArcBudgetedVM,
    ArcExpr,
    ArcGrid,
    ArcMacro,
    ArcTaskHandle,
    BudgetExceededError,
    call_macro,
    compute_outputs_mdl_baseline,
    compute_program_mdl,
)


@dataclass(slots=True)
class MDLGuardTelemetry:
    candidates_inspected: int = 0
    rejected_memorizers: int = 0
    rejected_1pair_mode_g: int = 0
    rejected_test_invariant: int = 0
    minimization_calls: int = 0
    nodes_removed_by_minimization: int = 0
    macro_rewrites_applied: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "candidates_inspected": self.candidates_inspected,
            "rejected_memorizers": self.rejected_memorizers,
            "rejected_1pair_mode_g": self.rejected_1pair_mode_g,
            "rejected_test_invariant": self.rejected_test_invariant,
            "minimization_calls": self.minimization_calls,
            "nodes_removed_by_minimization": self.nodes_removed_by_minimization,
            "macro_rewrites_applied": self.macro_rewrites_applied,
        }


# ---------------------------------------------------------------------------
# Syntactic macro matching & DAG compression
# ---------------------------------------------------------------------------


def _contains_bound_loop_vars(expr: ArcExpr) -> bool:
    """Return True iff `expr` has free occurrences of STATE or FIBER_MASK."""
    if expr.kind in ("STATE", "FIBER_MASK"):
        return True
    if expr.kind == "fixpoint":
        # init_expr is evaluated in outer state; step_expr binds STATE
        return _contains_bound_loop_vars(expr.children[1]) or _contains_fiber_var(expr.children[0])
    if expr.kind == "fiber_map":
        # key & base evaluated in outer fiber; body binds FIBER_MASK
        return (
            _contains_bound_loop_vars(expr.children[0])
            or _contains_bound_loop_vars(expr.children[1])
            or _contains_state_var(expr.children[2])
        )
    return any(_contains_bound_loop_vars(ch) for ch in expr.children)


def _contains_state_var(expr: ArcExpr) -> bool:
    if expr.kind == "STATE":
        return True
    if expr.kind == "fixpoint":
        return _contains_state_var(expr.children[1])
    return any(_contains_state_var(ch) for ch in expr.children)


def _contains_fiber_var(expr: ArcExpr) -> bool:
    if expr.kind == "FIBER_MASK":
        return True
    if expr.kind == "fiber_map":
        return _contains_fiber_var(expr.children[0]) or _contains_fiber_var(expr.children[1])
    return any(_contains_fiber_var(ch) for ch in expr.children)


def _match_pattern(
    pattern: ArcExpr,
    target: ArcExpr,
    bindings: dict[int, ArcExpr],
    *,
    inside_loop: bool = False,
) -> bool:
    if pattern.kind == "ARG":
        arg_idx = int(pattern.params[0])
        if inside_loop and _contains_bound_loop_vars(target):
            return False
        prev = bindings.get(arg_idx)
        if prev is not None:
            return prev == target
        bindings[arg_idx] = target
        return True

    if (
        pattern.kind != target.kind
        or pattern.params != target.params
        or pattern.macro != target.macro
        or len(pattern.children) != len(target.children)
    ):
        return False

    for idx, (pch, tch) in enumerate(zip(pattern.children, target.children)):
        child_in_loop = inside_loop or (
            (pattern.kind == "fixpoint" and idx == 0)
            or (pattern.kind == "fiber_map" and idx == 2)
        )
        if not _match_pattern(pch, tch, bindings, inside_loop=child_in_loop):
            return False
    return True


def _expand_to_tuple(expr: ArcExpr, arg_env: tuple[Any, ...] | None = None) -> Any:
    """Expand all CALL_MACRO nodes to a pure tuple tree (unbounded by MAX_AST_NODES=128)."""
    if expr.kind == "ARG":
        idx = int(expr.params[0])
        if arg_env is not None and 0 <= idx < len(arg_env):
            return arg_env[idx]
        return ("ARG", (idx,), ())
    if expr.kind == "CALL_MACRO" and expr.macro is not None:
        ev_args = tuple(_expand_to_tuple(c, arg_env) for c in expr.children)
        return _expand_to_tuple(expr.macro.body_expr, ev_args)
    return (
        expr.kind,
        expr.params,
        tuple(_expand_to_tuple(c, arg_env) for c in expr.children),
        expr if (arg_env is None and not expr.collect_macros()) else None,
    )


def _match_expanded_tuple(
    pat_tup: Any,
    tgt_tup: Any,
    tgt_origin_expr: ArcExpr | None,
    bindings: dict[int, ArcExpr],
    *,
    inside_loop: bool = False,
) -> bool:
    pk, pp, pch = pat_tup[0], pat_tup[1], pat_tup[2]
    if pk == "ARG":
        arg_idx = int(pp[0])
        orig_e = tgt_tup[3] if len(tgt_tup) > 3 else None
        if orig_e is None:
            return False
        if inside_loop and _contains_bound_loop_vars(orig_e):
            return False
        prev = bindings.get(arg_idx)
        if prev is not None:
            return prev == orig_e
        bindings[arg_idx] = orig_e
        return True

    tk, tp, tch = tgt_tup[0], tgt_tup[1], tgt_tup[2]
    if pk != tk or pp != tp or len(pch) != len(tch):
        return False
    for idx, (pc, tc) in enumerate(zip(pch, tch)):
        child_loop = inside_loop or (
            (pk == "fixpoint" and idx == 0)
            or (pk == "fiber_map" and idx == 2)
        )
        if not _match_expanded_tuple(pc, tc, None, bindings, inside_loop=child_loop):
            return False
    return True


def _rewrite_single_pass(
    expr: ArcExpr,
    ordered_macros: Sequence[ArcMacro],
    *,
    allow_expanded_match: bool = False,
) -> tuple[ArcExpr, int]:
    if not ordered_macros:
        return expr, 0
    expanded_patterns = (
        {mac.name: _expand_to_tuple(mac.body_expr) for mac in ordered_macros}
        if allow_expanded_match
        else {}
    )
    rewrites = 0

    def _walk(node: ArcExpr) -> ArcExpr:
        nonlocal rewrites
        if node.children:
            new_ch = tuple(_walk(c) for c in node.children)
            if new_ch != node.children:
                cand_node = safe_make_expr(ArcExpr, node.kind, new_ch, node.params, node.macro)
                if cand_node is not None:
                    node = cand_node

        exp_tgt: Any = None
        for mac in ordered_macros:
            if node.kind == "CALL_MACRO" and node.macro == mac:
                continue
            bindings: dict[int, ArcExpr] = {}
            matched = _match_pattern(mac.body_expr, node, bindings)
            if not matched and allow_expanded_match:
                bindings = {}
                if exp_tgt is None:
                    exp_tgt = _expand_to_tuple(node)
                matched = _match_expanded_tuple(expanded_patterns[mac.name], exp_tgt, node, bindings)
            if matched and all(i in bindings for i in range(mac.arity)):
                args = tuple(bindings[i] for i in range(mac.arity))
                replaced = safe_make_expr(call_macro, mac, *args)
                if replaced is None:
                    continue
                upgrades_to_gen2 = (
                    mac.generation == 2
                    and replaced.node_count <= node.node_count
                    and all(m.generation < 2 for m in node.collect_macros().values())
                )
                if replaced.node_count < node.node_count or upgrades_to_gen2:
                    rewrites += 1
                    return replaced
        return node

    out = _walk(expr)
    return out, rewrites


def rewrite_expr_with_macros(
    expr: ArcExpr,
    macros: Sequence[ArcMacro],
) -> tuple[ArcExpr, int]:
    """Two-stage bottom-up DAG compression: fold Gen1 subtrees first, then fold 2nd-order Gen2 composites."""
    if not macros:
        return expr, 0

    gen1_macros = sorted(
        [m for m in macros if m.generation == 1],
        key=lambda m: (m.body_expr.expanded_node_count, -m.arity),
        reverse=True,
    )
    gen2_macros = sorted(
        [m for m in macros if m.generation == 2],
        key=lambda m: (m.body_expr.expanded_node_count, -m.arity),
        reverse=True,
    )

    cur, rw1 = _rewrite_single_pass(expr, gen1_macros, allow_expanded_match=False)
    total_rw = rw1
    if gen2_macros:
        for _ in range(2):
            nxt, rw2 = _rewrite_single_pass(cur, gen2_macros, allow_expanded_match=True)
            total_rw += rw2
            cur = nxt
            if rw2 == 0:
                break
    return cur, total_rw


# ---------------------------------------------------------------------------
# Paid causal delta-debugging minimization
# ---------------------------------------------------------------------------


def _replace_at_path(root: ArcExpr, path: tuple[int, ...], replacement: ArcExpr) -> ArcExpr | None:
    if not path:
        return replacement
    idx = path[0]
    ch = list(root.children)
    sub = _replace_at_path(ch[idx], path[1:], replacement)
    if sub is None:
        return None
    ch[idx] = sub
    return safe_make_expr(ArcExpr, root.kind, tuple(ch), root.params, root.macro)


def _propose_single_reductions(root: ArcExpr) -> list[ArcExpr]:
    proposals: list[ArcExpr] = []
    seen: set[ArcExpr] = {root}

    def _visit(node: ArcExpr, path: tuple[int, ...]) -> None:
        k = node.kind
        ch = node.children
        cands_here: list[ArcExpr] = []
        if k == "where":
            cands_here.extend([ch[1], ch[2]])
        elif k in ("elem_minmax", "mask_logic") and len(ch) == 2:
            cands_here.extend([ch[0], ch[1]])
        elif k in ("axis_reorient", "shift1", "slice_axis"):
            cands_here.append(ch[0])
        elif k == "fixpoint":
            cands_here.append(ch[1])
        elif k == "CALL_MACRO" and len(ch) >= 1:
            cands_here.append(ch[0])

        for rep in cands_here:
            built = _replace_at_path(root, path, rep)
            if built is not None and built.node_count < root.node_count and built not in seen:
                seen.add(built)
                proposals.append(built)

        for idx, child in enumerate(ch):
            _visit(child, path + (idx,))

    _visit(root, ())
    proposals.sort(key=lambda e: e.node_count)
    return proposals


def minimize_and_compress_paid(
    expr: ArcExpr,
    handle: ArcTaskHandle,
    vm: ArcBudgetedVM,
    active_macros: Sequence[ArcMacro],
    telemetry: MDLGuardTelemetry,
    *,
    max_min_calls: int = 220,
) -> ArcExpr:
    """Causally minimize `expr` via paid `vm.evaluate_train` delta-debugging + DAG macro compression."""
    reserve = 2 * len(handle.test_inputs) + 2
    budget_limit = min(max_min_calls, max(0, vm.remaining_calls - reserve))
    if budget_limit < len(handle.train_pairs):
        return expr

    spent_start = vm.vm_calls
    current = expr
    orig_nodes = expr.node_count

    # Pass 1: try macro compression first (verified by paid evaluate_train)
    if active_macros and (vm.vm_calls - spent_start + len(handle.train_pairs) <= budget_limit):
        rewritten, n_rw = rewrite_expr_with_macros(current, active_macros)
        if n_rw > 0 and rewritten != current:
            try:
                ok_rw, _, _ = vm.evaluate_train(rewritten, early_stop=True)
                if ok_rw:
                    current = rewritten
                    telemetry.macro_rewrites_applied += n_rw
            except BudgetExceededError:
                telemetry.minimization_calls += vm.vm_calls - spent_start
                return current

    # Pass 2: greedy causal subtree elimination
    improved = True
    while improved and (vm.vm_calls - spent_start + len(handle.train_pairs) <= budget_limit):
        improved = False
        for cand in _propose_single_reductions(current):
            if vm.vm_calls - spent_start + len(handle.train_pairs) > budget_limit:
                break
            try:
                ok_c, _, _ = vm.evaluate_train(cand, early_stop=True)
            except BudgetExceededError:
                break
            if ok_c:
                current = cand
                improved = True
                break

    # Pass 3: final macro rewrite on minimized tree
    if active_macros and (vm.vm_calls - spent_start + len(handle.train_pairs) <= budget_limit):
        rewritten2, n_rw2 = rewrite_expr_with_macros(current, active_macros)
        if n_rw2 > 0 and rewritten2 != current:
            try:
                ok_rw2, _, _ = vm.evaluate_train(rewritten2, early_stop=True)
                if ok_rw2:
                    current = rewritten2
                    telemetry.macro_rewrites_applied += n_rw2
            except BudgetExceededError:
                pass

    telemetry.minimization_calls += vm.vm_calls - spent_start
    if current.node_count < orig_nodes:
        telemetry.nodes_removed_by_minimization += orig_nodes - current.node_count
    return current


# ---------------------------------------------------------------------------
# Anti-memorization & LOO-MDL Guard
# ---------------------------------------------------------------------------


def _count_linear_id_point_queries(expr: ArcExpr) -> int:
    cnt = 0
    if expr.kind == "eq":
        c0, c1 = expr.children
        if (
            c0.kind == "coord_field"
            and c0.params == ("LINEAR_ID_PLUS_1",)
            and c1.kind == "CONST"
        ) or (
            c1.kind == "coord_field"
            and c1.params == ("LINEAR_ID_PLUS_1",)
            and c0.kind == "CONST"
        ):
            cnt += 1
    for ch in expr.children:
        cnt += _count_linear_id_point_queries(ch)
    return cnt


def _is_memorization_lookup_tree(
    entry: ArcCoalitionEntry,
    handle: ArcTaskHandle,
    telemetry: MDLGuardTelemetry,
) -> bool:
    k = len(handle.train_pairs)
    # Rule (i): Mode G conditional patch with single-pair branch support (no LOO support)
    if k >= 2 and entry.origin_tag == "fuse_mode_g_minsup1":
        telemetry.rejected_1pair_mode_g += 1
        telemetry.rejected_memorizers += 1
        return True

    # Rule (ii): Pointwise LINEAR_ID_PLUS_1 lookup cascade exceeding MDL cell bound
    lin_queries = _count_linear_id_point_queries(entry.expr)
    if lin_queries >= 3:
        out_base = compute_outputs_mdl_baseline([out for _, out in handle.train_pairs])
        mdl = compute_program_mdl(entry.expr)
        cell_bound = max(2.2 * out_base["output_cells"], 44.0)
        if mdl["dag_nodes_with_macros"] > cell_bound:
            telemetry.rejected_memorizers += 1
            return True

    return False


def _structural_loo_stability_score(entry: ArcCoalitionEntry, num_train: int) -> float:
    """Higher score for unified single-law mechanisms covering all K pairs without regime branching."""
    if entry.origin_tag.startswith("fuse_mode_g"):
        if entry.origin_tag.endswith("minsup1") and num_train >= 2:
            return 0.0
        return 0.5
    return 1.0


@dataclass(frozen=True, slots=True)
class SelectedSubmission:
    attempt_1_expr: ArcExpr
    attempt_2_expr: ArcExpr
    attempt_1_grids: tuple[ArcGrid, ...]
    attempt_2_grids: tuple[ArcGrid, ...]
    accepted_train_solution: bool


def select_and_evaluate_submissions(
    train_winners: Sequence[ArcCoalitionEntry],
    fallback_candidates: Sequence[ArcExpr],
    handle: ArcTaskHandle,
    vm: ArcBudgetedVM,
    baseline: TaskBaselineRef,
    profile: ObservableTaskProfile,
    active_macros: Sequence[ArcMacro],
    telemetry: MDLGuardTelemetry,
    *,
    enable_causal_mdl_guard: bool = True,
) -> SelectedSubmission:
    """Apply CausalMDLGuard (or raw pass-through in Abl_NoCausalMDLGuard) and pay VM for test_inputs."""
    n_test = len(handle.test_inputs)

    if not enable_causal_mdl_guard:
        # Abl_NoCausalMDLGuard: no paid causal minimization before submission, no anti-memorizer/LOO filter
        if train_winners:
            first_w = train_winners[0]
            second_expr = (
                train_winners[1].expr
                if len(train_winners) > 1
                else (fallback_candidates[0] if fallback_candidates else first_w.expr)
            )
            att1_g = _paid_eval_on_test_inputs(first_w.expr, handle, vm)
            att2_g = _paid_eval_on_test_inputs(second_expr, handle, vm, fallback=att1_g)
            return SelectedSubmission(
                attempt_1_expr=first_w.expr,
                attempt_2_expr=second_expr,
                attempt_1_grids=att1_g,
                attempt_2_grids=att2_g,
                accepted_train_solution=True,
            )

        fb1 = fallback_candidates[0]
        fb2 = fallback_candidates[1] if len(fallback_candidates) > 1 else fb1
        g1 = _paid_eval_on_test_inputs(fb1, handle, vm)
        g2 = _paid_eval_on_test_inputs(fb2, handle, vm, fallback=g1)
        return SelectedSubmission(fb1, fb2, g1, g2, accepted_train_solution=False)

    # Full CausalMDLGuard enabled
    surviving_entries: list[ArcCoalitionEntry] = []
    for w in train_winners:
        telemetry.candidates_inspected += 1
        if _is_memorization_lookup_tree(w, handle, telemetry):
            continue
        surviving_entries.append(w)

    if not surviving_entries:
        fb1 = fallback_candidates[0]
        fb2 = fallback_candidates[1] if len(fallback_candidates) > 1 else fb1
        g1 = _paid_eval_on_test_inputs(fb1, handle, vm)
        g2 = _paid_eval_on_test_inputs(fb2, handle, vm, fallback=g1)
        return SelectedSubmission(fb1, fb2, g1, g2, accepted_train_solution=False)

    # Deduplicate and rank up to 3 top surviving train winners, minimize paid, and check test invariants
    ranked_raw = sorted(
        surviving_entries,
        key=lambda e: (
            _structural_loo_stability_score(e, profile.num_train),
            -e.mdl_nodes,
            -e.mdl_bits,
        ),
        reverse=True,
    )

    minimized_pool: list[tuple[bool, float, float, float, ArcExpr, tuple[ArcGrid, ...]]] = []
    seen_min: set[ArcExpr] = set()
    for entry in ranked_raw[:3]:
        # Reserve enough calls for evaluating at least 2 candidates on test_inputs
        per_cand_min_cap = max(0, min(180, vm.remaining_calls - 3 * n_test - 2))
        min_expr = minimize_and_compress_paid(
            entry.expr,
            handle,
            vm,
            active_macros,
            telemetry,
            max_min_calls=per_cand_min_cap,
        )
        if min_expr in seen_min:
            continue
        seen_min.add(min_expr)
        if vm.remaining_calls < n_test:
            break
        t_preds = _paid_eval_on_test_inputs(min_expr, handle, vm)
        inv_ok = check_test_predictions_invariants(profile, handle.test_inputs, t_preds)
        if not inv_ok:
            telemetry.rejected_test_invariant += 1
        mdl = compute_program_mdl(min_expr)
        loo_s = _structural_loo_stability_score(
            build_coalition_entry(min_expr, entry.outputs, handle, baseline, origin_tag=entry.origin_tag),
            profile.num_train,
        )
        minimized_pool.append(
            (inv_ok, loo_s, -mdl["dag_nodes_with_macros"], -mdl["mdl_bits"], min_expr, t_preds)
        )

    if not minimized_pool:
        fb1 = surviving_entries[0].expr
        g1 = _paid_eval_on_test_inputs(fb1, handle, vm)
        return SelectedSubmission(fb1, fb1, g1, g1, accepted_train_solution=False)

    minimized_pool.sort(key=lambda row: row[:4], reverse=True)
    best_inv_ok, _, _, _, best_expr, best_grids = minimized_pool[0]

    if not best_inv_ok:
        # Rule (iii): all train solutions violated hard test-input shape/nonempty invariant -> reject as overfit
        fb1_expr = fallback_candidates[0] if fallback_candidates else best_expr
        fb1_grids = (
            best_grids
            if fb1_expr == best_expr
            else _paid_eval_on_test_inputs(fb1_expr, handle, vm, fallback=best_grids)
        )
        return SelectedSubmission(
            attempt_1_expr=fb1_expr,
            attempt_2_expr=best_expr,
            attempt_1_grids=fb1_grids,
            attempt_2_grids=best_grids,
            accepted_train_solution=False,
        )

    if len(minimized_pool) >= 2:
        sec_expr = minimized_pool[1][4]
        sec_grids = minimized_pool[1][5]
    else:
        sec_expr = fallback_candidates[0] if (fallback_candidates and fallback_candidates[0] != best_expr) else best_expr
        sec_grids = (
            best_grids
            if sec_expr == best_expr
            else _paid_eval_on_test_inputs(sec_expr, handle, vm, fallback=best_grids)
        )

    return SelectedSubmission(
        attempt_1_expr=best_expr,
        attempt_2_expr=sec_expr,
        attempt_1_grids=best_grids,
        attempt_2_grids=sec_grids,
        accepted_train_solution=True,
    )


def _paid_eval_on_test_inputs(
    expr: ArcExpr,
    handle: ArcTaskHandle,
    vm: ArcBudgetedVM,
    *,
    fallback: tuple[ArcGrid, ...] | None = None,
) -> tuple[ArcGrid, ...]:
    preds: list[ArcGrid] = []
    for idx, t_in in enumerate(handle.test_inputs):
        if vm.remaining_calls <= 0:
            if fallback is not None and idx < len(fallback):
                preds.append(fallback[idx])
            else:
                preds.append(t_in)
            continue
        try:
            preds.append(vm.eval_grid(expr, t_in))
        except BudgetExceededError:
            if fallback is not None and idx < len(fallback):
                preds.append(fallback[idx])
            else:
                preds.append(t_in)
    return tuple(preds)
