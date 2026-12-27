"""Two-generation ontology compiler (`ROUND_IA -> Gen1`, `ROUND_IB -> Gen2`) and Level-(b) MetaPolicy."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from inventor.arc.grammar import (
    ALL_REGIMES,
    ROLE_FIELD,
    ROLE_GRID,
    ROLE_MASK,
    canonical_ast_key,
    expr_from_wire,
    format_expr_symbolic,
    infer_expr_role,
    macro_to_wire,
    macros_from_wire_list,
    safe_make_expr,
)
from inventor.arc.mdl_guard import (
    _contains_bound_loop_vars,
    _contains_fiber_var,
    _contains_state_var,
    rewrite_expr_with_macros,
)
from judges.noga04_arc_judge import (
    GEN0_COMBINATORS,
    MAX_MACRO_DEPTH,
    ArcExpr,
    ArcMacro,
    ArcTaskHandle,
    call_macro,
    macro_arg,
    op_axis_reorient,
    op_elem_minmax,
    op_eq,
    op_fiber_map,
    op_fixpoint,
    op_mask_logic,
    op_reduce_stat,
    op_shift1,
    op_slice_axis,
    op_where,
    var_fiber_mask,
    var_state,
)

OPERATOR_FAMILIES: tuple[str, ...] = (
    "macros_gen2",
    "macros_gen1",
    "reorient_sym",
    "slice_crop",
    "resample_scale",
    "morph_shift",
    "fixpoint_flood",
    "cc_fiber",
    "color_where",
)

MAX_GEN1_MACROS = 16
MAX_GEN2_MACROS = 14


# ---------------------------------------------------------------------------
# Level-(b) MetaPolicy: regime-conditional operator priorities & pair_order
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class MetaPolicy:
    """Evolving search meta-policy learned purely from Phase I task outcomes."""

    regime_weights: dict[str, dict[str, float]] = field(default_factory=dict)
    pair_order_mode: str = "default"
    updates_count: int = 0

    def __post_init__(self) -> None:
        if not self.regime_weights:
            self.regime_weights = {
                reg: {fam: 1.0 for fam in OPERATOR_FAMILIES}
                for reg in ALL_REGIMES
            }

    def clone(self) -> MetaPolicy:
        return MetaPolicy(
            regime_weights={
                reg: dict(fmap) for reg, fmap in self.regime_weights.items()
            },
            pair_order_mode=self.pair_order_mode,
            updates_count=self.updates_count,
        )

    def to_wire(self) -> dict[str, Any]:
        return {
            "regime_weights": {
                reg: dict(fmap) for reg, fmap in self.regime_weights.items()
            },
            "pair_order_mode": self.pair_order_mode,
            "updates_count": self.updates_count,
        }

    @classmethod
    def from_wire(cls, data: Mapping[str, Any]) -> MetaPolicy:
        rw = {
            str(reg): {str(k): float(v) for k, v in fmap.items()}
            for reg, fmap in data["regime_weights"].items()
        }
        return cls(
            regime_weights=rw,
            pair_order_mode=str(data["pair_order_mode"]),
            updates_count=int(data["updates_count"]),
        )

    def weight_for(self, regime: str, family_key: str) -> float:
        return self.regime_weights.get(regime, {}).get(family_key, 1.0)

    def choose_pair_order(self, handle: ArcTaskHandle) -> tuple[int, ...]:
        k = len(handle.train_pairs)
        if self.pair_order_mode == "default" or k <= 2:
            return tuple(range(k))

        # Preserve canonical anchor pair 0 for ObservationalBank p0 invariance; order 1..K-1 by ascending area
        rest = sorted(
            range(1, k),
            key=lambda idx: (
                handle.train_pairs[idx][0].height * handle.train_pairs[idx][0].width
                + handle.train_pairs[idx][1].height * handle.train_pairs[idx][1].width,
                idx,
            ),
        )
        return (0, *rest)


@dataclass(frozen=True, slots=True)
class ArcMethodConfig:
    name: str
    run_phase1_ia: bool
    run_phase1_ib: bool
    enable_ontology: bool
    enable_coalition_fusion: bool
    enable_causal_mdl_guard: bool
    enable_meta_policy: bool


ARC_METHOD_CONFIGS: dict[str, ArcMethodConfig] = {
    "B0_ElementarySearch": ArcMethodConfig(
        name="B0_ElementarySearch",
        run_phase1_ia=False,
        run_phase1_ib=False,
        enable_ontology=False,
        enable_coalition_fusion=False,
        enable_causal_mdl_guard=True,
        enable_meta_policy=False,
    ),
    "B1_CSD_NoOntology": ArcMethodConfig(
        name="B1_CSD_NoOntology",
        run_phase1_ia=False,
        run_phase1_ib=False,
        enable_ontology=False,
        enable_coalition_fusion=True,
        enable_causal_mdl_guard=True,
        enable_meta_policy=False,
    ),
    "Inventor_ARC_Gen1": ArcMethodConfig(
        name="Inventor_ARC_Gen1",
        run_phase1_ia=True,
        run_phase1_ib=False,
        enable_ontology=True,
        enable_coalition_fusion=True,
        enable_causal_mdl_guard=True,
        enable_meta_policy=True,
    ),
    "Inventor_ARC_Gen2": ArcMethodConfig(
        name="Inventor_ARC_Gen2",
        run_phase1_ia=True,
        run_phase1_ib=True,
        enable_ontology=True,
        enable_coalition_fusion=True,
        enable_causal_mdl_guard=True,
        enable_meta_policy=True,
    ),
    "Abl_NoCoalitionFusion": ArcMethodConfig(
        name="Abl_NoCoalitionFusion",
        run_phase1_ia=True,
        run_phase1_ib=True,
        enable_ontology=True,
        enable_coalition_fusion=False,
        enable_causal_mdl_guard=True,
        enable_meta_policy=True,
    ),
    "Abl_NoCausalMDLGuard": ArcMethodConfig(
        name="Abl_NoCausalMDLGuard",
        run_phase1_ia=True,
        run_phase1_ib=True,
        enable_ontology=True,
        enable_coalition_fusion=True,
        enable_causal_mdl_guard=False,
        enable_meta_policy=True,
    ),
    "Abl_NoMetaPolicy": ArcMethodConfig(
        name="Abl_NoMetaPolicy",
        run_phase1_ia=True,
        run_phase1_ib=True,
        enable_ontology=True,
        enable_coalition_fusion=True,
        enable_causal_mdl_guard=True,
        enable_meta_policy=False,
    ),
}


@dataclass(slots=True)
class MacroTelemetryMeta:
    name: str
    arity: int
    generation: int
    arg_roles: tuple[str, ...]
    return_role: str
    support_tasks: int
    mdl_gain_score: float
    formula: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "arity": self.arity,
            "generation": self.generation,
            "arg_roles": list(self.arg_roles),
            "return_role": self.return_role,
            "support_tasks": self.support_tasks,
            "mdl_gain_score": round(self.mdl_gain_score, 2),
            "formula": self.formula,
        }


@dataclass(slots=True)
class ArcWorkshop:
    """Mutable ontology & meta-policy state across Phase I rounds (strictly empty at Gen0 start)."""

    config: ArcMethodConfig
    generation: int = 0
    macros: tuple[ArcMacro, ...] = ()
    macro_meta: dict[str, MacroTelemetryMeta] = field(default_factory=dict)
    meta_policy: MetaPolicy = field(default_factory=MetaPolicy)

    def clone(self, override_config: ArcMethodConfig | None = None) -> ArcWorkshop:
        return ArcWorkshop(
            config=override_config if override_config is not None else self.config,
            generation=self.generation,
            macros=tuple(self.macros),
            macro_meta=dict(self.macro_meta),
            meta_policy=self.meta_policy.clone(),
        )

    def macro_map(self) -> dict[str, ArcMacro]:
        return {m.name: m for m in self.macros}

    def to_wire(self) -> dict[str, Any]:
        return {
            "config_name": self.config.name,
            "generation": self.generation,
            "macros": [macro_to_wire(m) for m in self.macros],
            "macro_meta": {k: v.to_dict() for k, v in self.macro_meta.items()},
            "meta_policy": self.meta_policy.to_wire(),
        }

    @classmethod
    def from_wire(cls, data: Mapping[str, Any]) -> ArcWorkshop:
        cfg = ARC_METHOD_CONFIGS[str(data["config_name"])]
        macros = macros_from_wire_list(data["macros"])
        meta_map: dict[str, MacroTelemetryMeta] = {}
        for k, md in data.get("macro_meta", {}).items():
            meta_map[str(k)] = MacroTelemetryMeta(
                name=str(md["name"]),
                arity=int(md["arity"]),
                generation=int(md["generation"]),
                arg_roles=tuple(str(r) for r in md["arg_roles"]),
                return_role=str(md["return_role"]),
                support_tasks=int(md["support_tasks"]),
                mdl_gain_score=float(md["mdl_gain_score"]),
                formula=str(md["formula"]),
            )
        return cls(
            config=cfg,
            generation=int(data["generation"]),
            macros=macros,
            macro_meta=meta_map,
            meta_policy=MetaPolicy.from_wire(data["meta_policy"]),
        )


# ---------------------------------------------------------------------------
# Anti-unification & Compositional Macro Extraction (0 free VM calls!)
# ---------------------------------------------------------------------------


def _combinator_count(expr: ArcExpr) -> int:
    """Count true combinator operations (excluding terminals ARG, CONST, INPUT, STATE, FIBER_MASK)."""
    base = 1 if expr.kind in GEN0_COMBINATORS else 0
    if expr.kind == "CALL_MACRO" and expr.macro is not None:
        base += _combinator_count(expr.macro.body_expr)
    return base + sum(_combinator_count(ch) for ch in expr.children)


def _alpha_normalize_body(body: ArcExpr) -> tuple[ArcExpr, tuple[int, ...]] | None:
    remap: dict[int, int] = {}
    orig_order: list[int] = []

    def _walk(node: ArcExpr) -> ArcExpr | None:
        if node.kind == "ARG":
            old_i = int(node.params[0])
            new_i = remap.get(old_i)
            if new_i is None:
                new_i = len(remap)
                remap[old_i] = new_i
                orig_order.append(old_i)
            return macro_arg(new_i)
        if not node.children:
            return node
        ch_out: list[ArcExpr] = []
        for c in node.children:
            rc = _walk(c)
            if rc is None:
                return None
            ch_out.append(rc)
        return safe_make_expr(ArcExpr, node.kind, tuple(ch_out), node.params, node.macro)

    norm = _walk(body)
    if norm is None or not remap or len(remap) > 3:
        return None
    return norm, tuple(orig_order)


def _contains_free_input(expr: ArcExpr) -> bool:
    if expr.kind == "INPUT":
        return True
    return any(_contains_free_input(c) for c in expr.children)


def _count_direct_macro_calls(expr: ArcExpr) -> int:
    here = 1 if expr.kind == "CALL_MACRO" else 0
    return here + sum(_count_direct_macro_calls(c) for c in expr.children)


def _replace_target_with_arg(
    node: ArcExpr,
    target: ArcExpr,
    arg_idx: int,
) -> ArcExpr | None:
    """Replace all occurrences of loop-free `target` inside `node` (including inside fixpoint/fiber_map)."""
    if _contains_bound_loop_vars(target):
        return None
    if node == target:
        return macro_arg(arg_idx)
    if not node.children:
        return node
    new_ch: list[ArcExpr] = []
    for ch in node.children:
        rc = _replace_target_with_arg(ch, target, arg_idx)
        if rc is None:
            return None
        new_ch.append(rc)
    return safe_make_expr(ArcExpr, node.kind, tuple(new_ch), node.params, node.macro)


def _collect_safe_subtrees(root: ArcExpr) -> list[ArcExpr]:
    found: list[ArcExpr] = []

    def _visit(node: ArcExpr, has_state_scope: bool, has_fiber_scope: bool) -> None:
        if not _contains_bound_loop_vars(node):
            found.append(node)
        for idx, ch in enumerate(node.children):
            st = has_state_scope or (node.kind == "fixpoint" and idx == 0)
            fb = has_fiber_scope or (node.kind == "fiber_map" and idx == 2)
            _visit(ch, st, fb)

    _visit(root, False, False)
    return found


def _calls_gen1_macro(expr: ArcExpr) -> bool:
    return any(m.generation == 1 for m in expr.collect_macros().values())


def _has_tautological_eq(expr: ArcExpr) -> bool:
    if expr.kind == "eq" and expr.children[0] == expr.children[1]:
        return True
    return any(_has_tautological_eq(c) for c in expr.children)


def _count_subtree_occurrences(root: ArcExpr, target: ArcExpr) -> int:
    here = 1 if root == target else 0
    return here + sum(_count_subtree_occurrences(c, target) for c in root.children)


def _is_nontrivial_macro_body(body: ArcExpr, round_gen: int) -> bool:
    if body.kind in ("INPUT", "STATE", "FIBER_MASK", "CONST", "ARG"):
        return False
    max_body_nodes = 52 if round_gen == 1 else 68
    if body.node_count < 3 or body.node_count > max_body_nodes:
        return False
    if body.macro_depth >= MAX_MACRO_DEPTH:
        return False
    if _contains_free_input(body) or _contains_state_var(body) or _contains_fiber_var(body):
        return False
    if _has_tautological_eq(body):
        return False

    # Reject bloated un-abstracted MASK copies repeating NOT(eq(a0, 0)) 3+ times when abstractable to a0
    nz_a0 = op_mask_logic("NOT", op_eq(macro_arg(0), 0))
    if round_gen == 1 and infer_expr_role(body) == ROLE_MASK and _count_subtree_occurrences(body, nz_a0) >= 3:
        return False

    comb_cnt = _combinator_count(body)
    if comb_cnt < 2:
        return False
    if body.kind == "mask_logic" and body.params == ("NOT",) and body.children[0].kind == "eq":
        return False

    if round_gen == 1:
        return (comb_cnt >= 2 and body.expanded_node_count >= 4) or (
            body.kind == "axis_reorient" and body.children[0].kind == "axis_reorient"
        )

    # round_gen == 2: STRICT second-order composition requirement
    if not _calls_gen1_macro(body):
        return False
    if body.kind == "CALL_MACRO" and all(c.kind in ("ARG", "CONST") for c in body.children):
        return False
    direct_calls = _count_direct_macro_calls(body)
    if direct_calls == 1 and body.node_count <= 4 and body.kind in ("eq", "mask_logic", "axis_reorient", "shift1"):
        return False
    return comb_cnt >= 3 and (direct_calls >= 2 or body.node_count >= 5)


def _extract_candidate_templates_from_expr(
    expr: ArcExpr,
    round_gen: int,
) -> list[tuple[ArcExpr, tuple[str, ...]]]:
    results: list[tuple[ArcExpr, tuple[str, ...]]] = []
    subtrees = _collect_safe_subtrees(expr)

    for sub in subtrees:
        if sub.node_count < 3 or sub.node_count > 64:
            continue

        # 1) Abstract INPUT -> ARG(0)
        b_in = _replace_target_with_arg(sub, ArcExpr("INPUT"), 0)
        if b_in is not None and b_in != sub:
            norm_res = _alpha_normalize_body(b_in)
            if norm_res is not None and _is_nontrivial_macro_body(norm_res[0], round_gen):
                results.append((norm_res[0], (ROLE_GRID,)))

            # 1b) Abstract one task-specific color constant CONST(c) (c in 1..9) -> ARG(1)
            consts = [
                c_sub
                for c_sub in _collect_safe_subtrees(sub)
                if c_sub.kind == "CONST" and 1 <= int(c_sub.params[0]) <= 9
            ]
            seen_c: set[int] = set()
            for c_node in consts[:3]:
                cval = int(c_node.params[0])
                if cval in seen_c:
                    continue
                seen_c.add(cval)
                b_in_c = _replace_target_with_arg(b_in, c_node, 1)
                if b_in_c is not None and b_in_c != b_in:
                    norm2 = _alpha_normalize_body(b_in_c)
                    if norm2 is not None and _is_nontrivial_macro_body(norm2[0], round_gen):
                        role_map = {0: ROLE_GRID, 1: "COLOR_CONST"}
                        roles = tuple(role_map[i] for i in norm2[1])
                        results.append((norm2[0], roles))

        # 2) Abstract inner sub-expressions (exclude shift1 wrappers so symmetric neighbor shifts stay whole)
        negated_children = {
            s_n.children[0]
            for s_n in _collect_safe_subtrees(sub)
            if s_n.kind == "mask_logic" and s_n.params == ("NOT",)
        }
        inner_subs = [
            isub
            for isub in _collect_safe_subtrees(sub)
            if isub != sub
            and isub.kind not in ("CONST", "ARG", "shift1")
            and isub not in negated_children
            and isub.node_count >= 2
            and infer_expr_role(isub) in (ROLE_MASK, ROLE_GRID)
        ]
        seen_inner: list[ArcExpr] = []
        for item_s in sorted(inner_subs, key=lambda e: e.node_count):
            if item_s not in seen_inner:
                seen_inner.append(item_s)
        # Keep smallest 8 atomic subtrees; for 2-arg abstraction replace larger subtree BEFORE smaller subtree!
        mask_or_grid_subs = seen_inner[:8]
        desc_subs = sorted(mask_or_grid_subs, key=lambda e: e.node_count, reverse=True)
        for idx_s, isub in enumerate(desc_subs):
            role0 = infer_expr_role(isub)
            b_sub = _replace_target_with_arg(sub, isub, 0)
            if b_sub is None or b_sub == sub:
                continue
            if not _contains_free_input(b_sub):
                norm1 = _alpha_normalize_body(b_sub)
                if norm1 is not None and _is_nontrivial_macro_body(norm1[0], round_gen):
                    results.append((norm1[0], (role0,)))
                continue

            # Abstract a second (smaller or disjoint) mask/grid sub-expression (e.g. `(bseed, is_bg)`)
            for jsub in desc_subs[idx_s + 1 :]:
                role1 = infer_expr_role(jsub)
                b_pair = _replace_target_with_arg(b_sub, jsub, 1)
                if b_pair is not None and b_pair != b_sub and not _contains_free_input(b_pair):
                    norm_pair = _alpha_normalize_body(b_pair)
                    if norm_pair is not None and _is_nontrivial_macro_body(norm_pair[0], round_gen):
                        rmap_p = {0: role0, 1: role1}
                        results.append((norm_pair[0], tuple(rmap_p[i] for i in norm_pair[1])))

            # Or abstract remaining free INPUT -> ARG(1)
            b_two = _replace_target_with_arg(b_sub, ArcExpr("INPUT"), 1)
            if b_two is not None and b_two != b_sub and not _contains_free_input(b_two):
                norm_two = _alpha_normalize_body(b_two)
                if norm_two is not None and _is_nontrivial_macro_body(norm_two[0], round_gen):
                    rmap = {0: role0, 1: ROLE_GRID}
                    results.append((norm_two[0], tuple(rmap[i] for i in norm_two[1])))

    return results


def _uses_shift_dirs(expr: ArcExpr, target_dirs: set[str]) -> bool:
    if expr.kind == "shift1" and str(expr.params[0]) in target_dirs:
        return True
    if expr.kind == "CALL_MACRO" and expr.macro is not None and _uses_shift_dirs(expr.macro.body_expr, target_dirs):
        return True
    return any(_uses_shift_dirs(c, target_dirs) for c in expr.children)


def _is_quarter_turn_reorient(body: ArcExpr) -> bool:
    return (
        body.kind == "axis_reorient"
        and body.children[0].kind == "axis_reorient"
        and "TRANSPOSE" in {str(body.params[0]), str(body.children[0].params[0])}
        and str(body.params[0]) != str(body.children[0].params[0])
    )


def _is_half_turn_reorient(body: ArcExpr) -> bool:
    return (
        body.kind == "axis_reorient"
        and body.children[0].kind == "axis_reorient"
        and {str(body.params[0]), str(body.children[0].params[0])} == {"FLIP_ROW", "FLIP_COL"}
    )


def _synthesize_gen2_compositions_from_round_ib(
    gen1_macros: Sequence[ArcMacro],
    gen1_meta: Mapping[str, MacroTelemetryMeta],
    ib_rewritten_trees: Sequence[ArcExpr],
) -> list[tuple[ArcExpr, tuple[str, ...], int]]:
    """Construct pure second-order Gen2 composites over Gen1 macros validated in ROUND_IB."""
    usage_counts: dict[str, int] = {}
    for tree in ib_rewritten_trees:
        for m_name, m_obj in tree.collect_macros().items():
            if m_obj.generation == 1:
                usage_counts[m_name] = usage_counts.get(m_name, 0) + 1

    ordered_g1 = sorted(
        gen1_macros,
        key=lambda m: (usage_counts.get(m.name, 0), _combinator_count(m.body_expr)),
        reverse=True,
    )

    unary_grid_g1: list[ArcMacro] = []
    mask_to_field_g1: list[ArcMacro] = []
    mask_to_mask_g1: list[ArcMacro] = []
    binary_mask_dil_g1: list[ArcMacro] = []

    for m in ordered_g1:
        mm = gen1_meta.get(m.name)
        roles = mm.arg_roles if mm is not None else (ROLE_GRID,) * m.arity
        ret = mm.return_role if mm is not None else infer_expr_role(m.body_expr)
        if m.arity == 1 and roles == (ROLE_GRID,) and ret == ROLE_GRID:
            unary_grid_g1.append(m)
        elif m.arity == 1 and roles == (ROLE_MASK,) and ret == ROLE_FIELD:
            mask_to_field_g1.append(m)
        elif m.arity == 1 and roles == (ROLE_MASK,) and ret == ROLE_MASK:
            mask_to_mask_g1.append(m)
        elif m.arity == 2 and roles == (ROLE_MASK, ROLE_MASK) and ret == ROLE_MASK:
            binary_mask_dil_g1.append(m)

    synthesized: list[tuple[ArcExpr, tuple[str, ...], int]] = []
    a0 = macro_arg(0)
    a1 = macro_arg(1)

    # 1) D4 symmetry group conjugation g^{-1} o T o g over Gen1 quarter/half turns & directional operators
    q_turns = [m for m in unary_grid_g1 if _is_quarter_turn_reorient(m.body_expr)]
    h_turns = [m for m in unary_grid_g1 if _is_half_turn_reorient(m.body_expr)]
    dir_ops = [
        m
        for m in unary_grid_g1
        if "fixpoint" in m.body_expr.used_combinators()
        and "shift1" in m.body_expr.used_combinators()
        and not ({"slice_axis", "resample_axis"} & m.body_expr.used_combinators())
    ]
    for m_dir in dir_ops[:2]:
        sup_d = max(4, usage_counts.get(m_dir.name, 1) + 2)
        if len(q_turns) >= 2:
            q_a, q_b = q_turns[0], q_turns[1]
            c_ab = safe_make_expr(call_macro, q_b, safe_make_expr(call_macro, m_dir, safe_make_expr(call_macro, q_a, a0)))
            c_ba = safe_make_expr(call_macro, q_a, safe_make_expr(call_macro, m_dir, safe_make_expr(call_macro, q_b, a0)))
            for conj_e in (c_ab, c_ba):
                if conj_e is not None and _is_nontrivial_macro_body(conj_e, 2):
                    synthesized.append((conj_e, (ROLE_GRID,), sup_d))
        elif len(q_turns) == 1:
            q = q_turns[0]
            q1_in = safe_make_expr(call_macro, q, a0)
            d_q1 = safe_make_expr(call_macro, m_dir, q1_in) if q1_in else None
            inv3 = safe_make_expr(
                call_macro, q, safe_make_expr(call_macro, q, safe_make_expr(call_macro, q, d_q1))
            ) if d_q1 else None
            if inv3 is not None and _is_nontrivial_macro_body(inv3, 2):
                synthesized.append((inv3, (ROLE_GRID,), sup_d))
        for mh in h_turns[:1]:
            c_hh = safe_make_expr(call_macro, mh, safe_make_expr(call_macro, m_dir, safe_make_expr(call_macro, mh, a0)))
            if c_hh is not None and _is_nontrivial_macro_body(c_hh, 2):
                synthesized.append((c_hh, (ROLE_GRID,), sup_d))

    # 2) Second-order 2D block segmentation + dominant fiber summary + 2D slice compression
    horiz_floods = [
        m
        for m in mask_to_mask_g1
        if "fixpoint" in m.body_expr.used_combinators()
        and _uses_shift_dirs(m.body_expr, {"LEFT", "RIGHT"})
        and not _uses_shift_dirs(m.body_expr, {"UP", "DOWN"})
    ]
    vert_floods = [
        m
        for m in mask_to_mask_g1
        if "fixpoint" in m.body_expr.used_combinators()
        and _uses_shift_dirs(m.body_expr, {"UP", "DOWN"})
        and not _uses_shift_dirs(m.body_expr, {"LEFT", "RIGHT"})
    ]
    if horiz_floods and vert_floods:
        m_fr = horiz_floods[0]
        m_fc = vert_floods[0]
        blk_m = safe_make_expr(
            op_mask_logic, "AND", safe_make_expr(call_macro, m_fr, a0), safe_make_expr(call_macro, m_fc, a0)
        )
        if blk_m is not None and _is_nontrivial_macro_body(blk_m, 2):
            synthesized.append((blk_m, (ROLE_MASK,), 3))
        for mcc in mask_to_field_g1[:2]:
            nz_a0 = safe_make_expr(op_mask_logic, "NOT", safe_make_expr(op_eq, a0, 0))
            r_act = safe_make_expr(call_macro, m_fr, nz_a0) if nz_a0 else None
            c_act = safe_make_expr(call_macro, m_fc, nz_a0) if nz_a0 else None
            blk_g = safe_make_expr(op_mask_logic, "AND", r_act, c_act) if (r_act and c_act) else None
            cc_blk = safe_make_expr(call_macro, mcc, blk_g) if blk_g else None
            dom_b = safe_make_expr(
                op_reduce_stat, a0, safe_make_expr(op_mask_logic, "AND", var_fiber_mask(), nz_a0), "MOST_FREQ"
            ) if nz_a0 else None
            filled_b = safe_make_expr(op_fiber_map, cc_blk, 0, dom_b, "MASKED_WRITE") if (cc_blk and dom_b) else None
            top_r = safe_make_expr(op_mask_logic, "ANDNOT", r_act, safe_make_expr(op_shift1, r_act, "DOWN", 0)) if r_act else None
            left_c = safe_make_expr(op_mask_logic, "ANDNOT", c_act, safe_make_expr(op_shift1, c_act, "RIGHT", 0)) if c_act else None
            sl0 = safe_make_expr(op_slice_axis, filled_b, top_r, 0, True) if (filled_b and top_r) else None
            sl01 = safe_make_expr(op_slice_axis, sl0, left_c, 1, True) if (sl0 and left_c) else None
            if sl01 is not None and _is_nontrivial_macro_body(sl01, 2):
                synthesized.append((sl01, (ROLE_GRID,), 4))

    # 3) Second-order multi-step boundary flood fixpoint over Gen1 1-step boundary dilator
    for mdil in binary_mask_dil_g1[:2]:
        s1 = safe_make_expr(call_macro, mdil, a0, var_state())
        s2 = safe_make_expr(call_macro, mdil, a0, s1) if s1 is not None else None
        s3 = safe_make_expr(call_macro, mdil, a0, s2) if s2 is not None else None
        fp3 = safe_make_expr(op_fixpoint, s3, safe_make_expr(op_where, a0, 0, 0)) if s3 is not None else None
        if fp3 is not None and _is_nontrivial_macro_body(fp3, 2):
            synthesized.append((fp3, (ROLE_MASK,), 4))

    # 4) Second-order component fiber reducers over Gen1 4-conn CC field macro
    for mcc in mask_to_field_g1[:2]:
        fg_a0 = safe_make_expr(op_mask_logic, "NOT", safe_make_expr(op_eq, a0, 0))
        cc_call = safe_make_expr(call_macro, mcc, fg_a0) if fg_a0 is not None else None
        if cc_call is not None:
            fk = var_fiber_mask()
            cnt1 = safe_make_expr(op_eq, safe_make_expr(op_reduce_stat, fk, fk, "COUNT_NONZERO_MOD10"), 1)
            body_sz1 = safe_make_expr(op_where, cnt1, a1, a0) if cnt1 is not None else None
            fib_sz1 = safe_make_expr(op_fiber_map, cc_call, 0, body_sz1, "MASKED_WRITE") if body_sz1 is not None else None
            if fib_sz1 is not None and _is_nontrivial_macro_body(fib_sz1, 2):
                synthesized.append((fib_sz1, (ROLE_GRID, "COLOR_CONST"), 3))

            dom_c = safe_make_expr(op_reduce_stat, a0, fk, "MOST_FREQ")
            fib_dom = safe_make_expr(op_fiber_map, cc_call, 0, dom_c, "MASKED_WRITE") if dom_c is not None else None
            if fib_dom is not None and _is_nontrivial_macro_body(fib_dom, 2):
                synthesized.append((fib_dom, (ROLE_GRID,), 3))

    # 5) Second-order grid compositions (Kronecker fractal, 2-step chains, symmetry completion)
    rep_g1 = [m for m in unary_grid_g1 if "'REPEAT_CELL'" in format_expr_symbolic(m.body_expr)]
    tile_g1 = [m for m in unary_grid_g1 if "'TILE_AXIS'" in format_expr_symbolic(m.body_expr)]
    for mr in rep_g1[:2]:
        for mt in tile_g1[:2]:
            cr = safe_make_expr(call_macro, mr, a0)
            ct = safe_make_expr(call_macro, mt, a0)
            nz_r = safe_make_expr(op_mask_logic, "NOT", safe_make_expr(op_eq, cr, 0)) if cr else None
            kron = safe_make_expr(op_where, nz_r, ct, 0) if (nz_r and ct) else None
            if kron is not None and _is_nontrivial_macro_body(kron, 2):
                synthesized.append((kron, (ROLE_GRID,), 3))

    for mi in unary_grid_g1[:5]:
        sup_i = max(1, usage_counts.get(mi.name, 1))
        call_i = safe_make_expr(call_macro, mi, a0)
        if call_i is None:
            continue
        if "fixpoint" not in mi.body_expr.used_combinators():
            comp_ii = safe_make_expr(call_macro, mi, call_i)
            if comp_ii is not None and _is_nontrivial_macro_body(comp_ii, 2):
                synthesized.append((comp_ii, (ROLE_GRID,), sup_i + 1))

        sym_fill = safe_make_expr(op_where, safe_make_expr(op_eq, a0, 0), call_i, a0)
        if sym_fill is not None and _is_nontrivial_macro_body(sym_fill, 2):
            synthesized.append((sym_fill, (ROLE_GRID,), sup_i + 1))

        for mj in unary_grid_g1[:4]:
            if mi.name == mj.name:
                continue
            call_j = safe_make_expr(call_macro, mj, a0)
            comp_ij = safe_make_expr(call_macro, mi, call_j) if call_j else None
            if comp_ij is not None and _is_nontrivial_macro_body(comp_ij, 2):
                synthesized.append((comp_ij, (ROLE_GRID,), 2))

    return synthesized


def _classify_expr_families(expr: ArcExpr) -> set[str]:
    fams: set[str] = set()
    for m in expr.collect_macros().values():
        if m.generation == 2:
            fams.add("macros_gen2")
        else:
            fams.add("macros_gen1")
    ops = expr.used_combinators(expand_macros=False)
    if "axis_reorient" in ops:
        fams.add("reorient_sym")
    if "slice_axis" in ops:
        fams.add("slice_crop")
    if "resample_axis" in ops:
        fams.add("resample_scale")
    if "shift1" in ops:
        fams.add("morph_shift")
    if "fixpoint" in ops:
        fams.add("fixpoint_flood")
    if "fiber_map" in ops:
        fams.add("cc_fiber")
    if "where" in ops or "eq" in ops:
        fams.add("color_where")
    return fams


def compile_ontology_and_update_policy(
    workshop: ArcWorkshop,
    round_records: Sequence[Mapping[str, Any]],
    round_gen: int,
) -> dict[str, Any]:
    """Compile role-balanced Gen1 (ROUND_IA) or 2nd-order Gen2 (ROUND_IB) ontology + MetaPolicy."""
    existing_macros = list(workshop.macros)
    macro_map = workshop.macro_map()

    harvested_trees: list[tuple[str, float, ArcExpr]] = []
    regime_family_hits: dict[str, dict[str, float]] = {
        reg: {fam: 0.0 for fam in OPERATOR_FAMILIES}
        for reg in ALL_REGIMES
    }

    for rec in round_records:
        slot_id = str(rec["slot_id"])
        regime = str(rec.get("regime", "same_shape"))
        if bool(rec.get("accepted_train_solution", False)):
            sol_expr = expr_from_wire(rec["attempt_1_wire"], macro_map)
            if round_gen == 2 and existing_macros:
                sol_expr, _ = rewrite_expr_with_macros(sol_expr, existing_macros)
            harvested_trees.append((slot_id, 4.0, sol_expr))
            for fam in _classify_expr_families(sol_expr):
                regime_family_hits.setdefault(regime, {})[fam] = (
                    regime_family_hits.get(regime, {}).get(fam, 0.0) + 2.0
                )

        for sub_w in rec.get("coalition_sub_wires", [])[:4]:
            sub_expr = expr_from_wire(sub_w, macro_map)
            if round_gen == 2 and existing_macros:
                sub_expr, _ = rewrite_expr_with_macros(sub_expr, existing_macros)
            harvested_trees.append((slot_id, 1.2, sub_expr))
            for fam in _classify_expr_families(sub_expr):
                regime_family_hits.setdefault(regime, {})[fam] = (
                    regime_family_hits.get(regime, {}).get(fam, 0.0) + 0.35
                )

        for str_w in rec.get("structural_seed_wires", [])[:16]:
            str_expr = expr_from_wire(str_w, macro_map)
            if round_gen == 2 and existing_macros:
                str_expr, _ = rewrite_expr_with_macros(str_expr, existing_macros)
            harvested_trees.append((slot_id, 0.8, str_expr))

    compiled_new: list[ArcMacro] = []
    if workshop.config.enable_ontology:
        template_stats: dict[Any, tuple[ArcExpr, tuple[str, ...], set[str], float]] = {}

        for slot_id, weight, tree in harvested_trees:
            for body, arg_roles in _extract_candidate_templates_from_expr(tree, round_gen):
                ckey = canonical_ast_key(body)
                prev = template_stats.get(ckey)
                comb_c = _combinator_count(body)
                node_saving = max(2, body.expanded_node_count - (1 + len(arg_roles)))
                diversity_bonus = 1.0 + 0.30 * len(body.used_combinators(expand_macros=True))
                gain = weight * comb_c * node_saving * diversity_bonus
                if prev is None:
                    template_stats[ckey] = (body, arg_roles, {slot_id}, gain)
                else:
                    prev[2].add(slot_id)
                    template_stats[ckey] = (prev[0], prev[1], prev[2], prev[3] + gain)

        if round_gen == 2:
            gen1_only = [m for m in existing_macros if m.generation == 1]
            ib_trees = [t for _, _, t in harvested_trees]
            for body2, roles2, sup_est in _synthesize_gen2_compositions_from_round_ib(
                gen1_only, workshop.macro_meta, ib_trees
            ):
                ckey2 = canonical_ast_key(body2)
                saving2 = max(3, body2.expanded_node_count - (1 + len(roles2)))
                gain2 = 3.0 * sup_est * _combinator_count(body2) * saving2
                prev2 = template_stats.get(ckey2)
                if prev2 is None:
                    template_stats[ckey2] = (
                        body2,
                        roles2,
                        {f"ib_comp_{i}" for i in range(sup_est)},
                        gain2,
                    )
                else:
                    template_stats[ckey2] = (
                        prev2[0],
                        prev2[1],
                        prev2[2] | {f"ib_comp_{i}" for i in range(sup_est)},
                        prev2[3] + gain2,
                    )

        min_sup_req = 2 if (round_gen == 1 and len(round_records) >= 8) else 1
        already_keys = {canonical_ast_key(m.body_expr) for m in existing_macros}
        all_candidates = [
            (body, roles, infer_expr_role(body, roles), len(slots), total_gain)
            for ckey, (body, roles, slots, total_gain) in template_stats.items()
            if ckey not in already_keys and len(slots) >= min_sup_req
        ]
        sort_key = lambda item: (
            item[3] >= 2,
            round(item[4], 3),
            _combinator_count(item[0]),
            -len(item[1]),
            repr(item[0]),
        )

        def _diversify_by_signature(
            cands: list[tuple[ArcExpr, tuple[str, ...], str, int, float]],
            limit: int,
        ) -> list[tuple[ArcExpr, tuple[str, ...], str, int, float]]:
            ranked = sorted(cands, key=sort_key, reverse=True)
            picked: list[tuple[ArcExpr, tuple[str, ...], str, int, float]] = []
            overflow: list[tuple[ArcExpr, tuple[str, ...], str, int, float]] = []
            bucket_counts: dict[Any, int] = {}
            for row in ranked:
                ops_sig = frozenset(row[0].used_combinators(expand_macros=False))
                call_cnt = _count_direct_macro_calls(row[0])
                bkey = (row[1], row[2], ops_sig, call_cnt >= 3)
                if ops_sig == frozenset({"axis_reorient"}) or (round_gen == 2 and call_cnt >= 3):
                    b_cap = 3
                else:
                    b_cap = 2
                if bucket_counts.get(bkey, 0) < b_cap:
                    bucket_counts[bkey] = bucket_counts.get(bkey, 0) + 1
                    picked.append(row)
                else:
                    overflow.append(row)
                if len(picked) >= limit:
                    return picked[:limit]
            if len(picked) < limit:
                picked.extend(overflow[: limit - len(picked)])
            return picked[:limit]

        grid_cands = [c for c in all_candidates if c[2] == ROLE_GRID]
        field_cands = [c for c in all_candidates if c[2] == ROLE_FIELD]
        mask_cands = [c for c in all_candidates if c[2] == ROLE_MASK]

        cap = MAX_GEN1_MACROS if round_gen == 1 else MAX_GEN2_MACROS
        field_quota = min(len(field_cands), 2 if round_gen == 1 else 1)
        mask_quota = min(len(mask_cands), 5 if round_gen == 1 else 3)
        grid_quota = cap - field_quota - mask_quota

        if round_gen == 1:
            # Ensure structural representation of D4 group generators, fixpoint floods, and 2-mask dilators
            reorient_g = sorted(
                [c for c in grid_cands if c[0].used_combinators(expand_macros=False) == {"axis_reorient"}],
                key=sort_key,
                reverse=True,
            )[:3]
            dir_ray_g = sorted(
                [
                    c
                    for c in grid_cands
                    if c[1] == (ROLE_GRID,)
                    and "fixpoint" in c[0].used_combinators(expand_macros=False)
                    and not ({"slice_axis", "resample_axis"} & c[0].used_combinators(expand_macros=False))
                ],
                key=sort_key,
                reverse=True,
            )[:1]
            other_g = [c for c in _diversify_by_signature(grid_cands, grid_quota) if c not in reorient_g and c not in dir_ray_g]
            picked_grids = (reorient_g + dir_ray_g + other_g)[:grid_quota]

            fp_h_mask = sorted(
                [
                    c
                    for c in mask_cands
                    if c[1] == (ROLE_MASK,)
                    and "fixpoint" in c[0].used_combinators(expand_macros=False)
                    and _uses_shift_dirs(c[0], {"LEFT"})
                    and _uses_shift_dirs(c[0], {"RIGHT"})
                    and not _uses_shift_dirs(c[0], {"UP", "DOWN"})
                ],
                key=sort_key,
                reverse=True,
            )[:1]
            fp_v_mask = sorted(
                [
                    c
                    for c in mask_cands
                    if c[1] == (ROLE_MASK,)
                    and "fixpoint" in c[0].used_combinators(expand_macros=False)
                    and _uses_shift_dirs(c[0], {"UP"})
                    and _uses_shift_dirs(c[0], {"DOWN"})
                    and not _uses_shift_dirs(c[0], {"LEFT", "RIGHT"})
                ],
                key=sort_key,
                reverse=True,
            )[:1]
            fp_masks = fp_h_mask + fp_v_mask
            dil2_masks = sorted(
                [
                    c
                    for c in mask_cands
                    if c[1] == (ROLE_MASK, ROLE_MASK)
                    and any(
                        sn.kind == "shift1" and int(sn.params[1]) == 1
                        for sn in _collect_safe_subtrees(c[0])
                    )
                ],
                key=sort_key,
                reverse=True,
            )[:1]
            other_m = [c for c in _diversify_by_signature(mask_cands, mask_quota) if c not in fp_masks and c not in dil2_masks]
            picked_masks = (fp_masks + dil2_masks + other_m)[:mask_quota]
        else:
            picked_grids = _diversify_by_signature(grid_cands, grid_quota)
            picked_masks = _diversify_by_signature(mask_cands, mask_quota)

        selected_rows = (
            picked_grids
            + _diversify_by_signature(field_cands, field_quota)
            + picked_masks
        )
        if len(selected_rows) < cap:
            rem = [
                c
                for c in sorted(all_candidates, key=sort_key, reverse=True)
                if c not in selected_rows
            ]
            selected_rows.extend(rem[: cap - len(selected_rows)])

        prefix = "M1_" if round_gen == 1 else "M2_"
        for idx, (body, roles, ret_role, sup_cnt, score) in enumerate(selected_rows[:cap]):
            m_name = f"{prefix}{idx:02d}"
            mac = ArcMacro(
                name=m_name,
                arity=len(roles),
                body_expr=body,
                generation=round_gen,
            )
            compiled_new.append(mac)
            workshop.macro_meta[m_name] = MacroTelemetryMeta(
                name=m_name,
                arity=mac.arity,
                generation=round_gen,
                arg_roles=roles,
                return_role=ret_role,
                support_tasks=sup_cnt,
                mdl_gain_score=score,
                formula=format_expr_symbolic(body),
            )

        workshop.macros = tuple(existing_macros + compiled_new)

    if workshop.config.enable_meta_policy:
        for reg in ALL_REGIMES:
            hits_map = regime_family_hits.get(reg, {})
            total_h = sum(hits_map.values())
            if total_h > 0:
                for fam in OPERATOR_FAMILIES:
                    share = hits_map.get(fam, 0.0) / total_h
                    old_w = workshop.meta_policy.regime_weights[reg][fam]
                    target_w = min(2.40, max(0.55, 0.75 + 3.00 * share))
                    workshop.meta_policy.regime_weights[reg][fam] = round(
                        0.45 * old_w + 0.55 * target_w, 4
                    )
            if round_gen == 1 and any(m.generation == 1 for m in workshop.macros):
                workshop.meta_policy.regime_weights[reg]["macros_gen1"] = max(
                    1.45, workshop.meta_policy.regime_weights[reg]["macros_gen1"]
                )
            if round_gen == 2 and any(m.generation == 2 for m in workshop.macros):
                workshop.meta_policy.regime_weights[reg]["macros_gen2"] = max(
                    1.65, workshop.meta_policy.regime_weights[reg]["macros_gen2"]
                )

        workshop.meta_policy.pair_order_mode = "informative_first"
        workshop.meta_policy.updates_count += 1

    workshop.generation = round_gen
    return {
        "round_generation": round_gen,
        "new_macros_compiled": len(compiled_new),
        "total_active_macros": len(workshop.macros),
        "new_macro_names": [m.name for m in compiled_new],
        "meta_policy_updates": workshop.meta_policy.updates_count,
    }
