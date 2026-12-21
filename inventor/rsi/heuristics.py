"""Level (b) RSI meta-policies: safe HeuristicAST evolution, CaseOrderPolicy, and
context-aware OperatorBanditPolicy with active low-yield pruning.

Zero simulator calls, zero task names, zero hardcoded gate templates.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from inventor.rsi.adapter import RsiBoardAdapter, RsiOperatorRegistry
from inventor.rsi.primitives import (
    active_nodes_of,
    edge_set_to_adj,
    node_distances_from_sources,
    prune_dead_ends_edges,
)
from sim.grid import Circuit, Coord

FEATURE_NAMES: tuple[str, ...] = (
    "f_eval_acc",
    "f_is_silent",
    "f_ports_viable_frac",
    "f_active_out_frac",
    "f_in_connected_frac",
    "f_dead_end_ratio",
    "f_edge_parsimony",
    "f_has_hub",
    "f_has_cycle",
)

BIN_OPS: tuple[str, ...] = ("Add", "Sub", "Mul", "Max", "Min")
MAX_AST_DEPTH = 4


# ---------------------------------------------------------------------------
# Candidate Feature Extraction (normalized [0.0, 1.0], purely observable)
# ---------------------------------------------------------------------------


def _has_directed_cycle(edges: set[tuple[Coord, Coord]]) -> bool:
    if len(edges) < 4:
        return False
    out_adj, _ = edge_set_to_adj(edges)
    # 3-color DFS cycle detection (0=unvisited, 1=visiting, 2=done)
    color: dict[Coord, int] = {}
    for start in out_adj:
        if color.get(start, 0) != 0:
            continue
        stack: list[tuple[Coord, int]] = [(start, 0)]
        color[start] = 1
        while stack:
            u, idx = stack[-1]
            nbrs = out_adj.get(u, ())
            if idx < len(nbrs):
                stack[-1] = (u, idx + 1)
                v = nbrs[idx]
                c = color.get(v, 0)
                if c == 1:
                    return True
                if c == 0:
                    color[v] = 1
                    stack.append((v, 0))
            else:
                color[u] = 2
                stack.pop()
    return False


def extract_candidate_features(
    circuit: Circuit,
    adapter: RsiBoardAdapter,
    eval_passed: bool,
    eval_acc: float,
    eval_details: Mapping[str, Any],
) -> dict[str, float]:
    """Extract 9 normalized [0, 1] structural and paid-evaluation features."""
    del eval_passed
    edges = circuit.edges
    n_edges = len(edges)
    in_coords = list(adapter.inputs.values())
    out_coords = list(adapter.outputs.values())
    n_in = max(1, len(in_coords))
    n_out = max(1, len(out_coords))

    is_silent = 1.0 if int(eval_details.get("output_active_bits", 0)) == 0 else 0.0

    # Per-output viable_deltas fraction scaled by progress across tested public cases
    viable_map = eval_details.get("viable_deltas", {})
    cases_eval = int(eval_details.get("cases_evaluated", 1))
    total_cases = max(1, int(eval_details.get("total_public_cases", adapter.num_public_cases)))
    viable_ports = sum(1 for q in adapter.output_ports if len(viable_map.get(q, ())) > 0)
    # Credit viable ports even at step 0 (crucial for 2-output partial progress)
    ports_viable_frac = (viable_ports / n_out) * (0.5 + 0.5 * (cases_eval / total_cases))

    # Connectivity from inputs to outputs
    clean_edges = prune_dead_ends_edges(edges, circuit.inputs, circuit.outputs)
    clean_nodes = active_nodes_of(clean_edges)
    active_outs = sum(1 for q in out_coords if q in clean_nodes)
    active_out_frac = active_outs / n_out

    in_connected = sum(1 for p in in_coords if p in clean_nodes)
    in_connected_frac = in_connected / n_in

    dead_end_ratio = (n_edges - len(clean_edges)) / n_edges if n_edges > 0 else 0.0
    # Hinge-scaled parsimony: 1.0 for clean circuits (<= 40 edges), penalizing spaghetti bloat > 40 edges
    edge_parsimony = 1.0 - min(1.0, max(0, n_edges - 40) / 30.0)

    # Structural presence of >=3-input hub and directed cycle on active input->output core
    deg: dict[Coord, int] = {}
    for _, v in clean_edges:
        deg[v] = deg.get(v, 0) + 1
    has_hub = 1.0 if max(deg.values(), default=0) >= 3 else 0.0
    has_cycle = 1.0 if _has_directed_cycle(clean_edges) else 0.0

    return {
        "f_eval_acc": max(0.0, min(1.0, float(eval_acc))),
        "f_is_silent": is_silent,
        "f_ports_viable_frac": max(0.0, min(1.0, ports_viable_frac)),
        "f_active_out_frac": active_out_frac,
        "f_in_connected_frac": in_connected_frac,
        "f_dead_end_ratio": dead_end_ratio,
        "f_edge_parsimony": edge_parsimony,
        "f_has_hub": has_hub,
        "f_has_cycle": has_cycle,
    }


# ---------------------------------------------------------------------------
# Safe Depth-Bounded HeuristicAST (Add, Sub, Mul, Max, Min, Clamp)
# ---------------------------------------------------------------------------


class ASTNode:
    """Base node for safe bounded-depth heuristic feature expressions."""

    def evaluate(self, features: Mapping[str, float]) -> float:
        raise NotImplementedError

    def depth(self) -> int:
        raise NotImplementedError

    def size(self) -> int:
        raise NotImplementedError

    def to_expr(self) -> str:
        raise NotImplementedError

    def clone(self) -> ASTNode:
        raise NotImplementedError


@dataclass(frozen=True)
class FeatureNode(ASTNode):
    name: str

    def evaluate(self, features: Mapping[str, float]) -> float:
        return float(features.get(self.name, 0.0))

    def depth(self) -> int:
        return 1

    def size(self) -> int:
        return 1

    def to_expr(self) -> str:
        return self.name

    def clone(self) -> ASTNode:
        return FeatureNode(self.name)


@dataclass(frozen=True)
class ConstNode(ASTNode):
    value: float

    def evaluate(self, features: Mapping[str, float]) -> float:
        del features
        return self.value

    def depth(self) -> int:
        return 1

    def size(self) -> int:
        return 1

    def to_expr(self) -> str:
        return f"{self.value:.3f}"

    def clone(self) -> ASTNode:
        return ConstNode(self.value)


@dataclass(frozen=True)
class ClampNode(ASTNode):
    child: ASTNode
    lo: float = -2.0
    hi: float = 2.0

    def evaluate(self, features: Mapping[str, float]) -> float:
        v = self.child.evaluate(features)
        return max(self.lo, min(self.hi, v))

    def depth(self) -> int:
        return 1 + self.child.depth()

    def size(self) -> int:
        return 1 + self.child.size()

    def to_expr(self) -> str:
        return f"Clamp({self.child.to_expr()}, {self.lo:.2f}, {self.hi:.2f})"

    def clone(self) -> ASTNode:
        return ClampNode(self.child.clone(), self.lo, self.hi)


@dataclass(frozen=True)
class BinOpNode(ASTNode):
    op: str
    left: ASTNode
    right: ASTNode

    def evaluate(self, features: Mapping[str, float]) -> float:
        a = self.left.evaluate(features)
        b = self.right.evaluate(features)
        if self.op == "Add":
            return a + b
        if self.op == "Sub":
            return a - b
        if self.op == "Mul":
            return a * b
        if self.op == "Max":
            return a if a >= b else b
        if self.op == "Min":
            return a if a <= b else b
        raise ValueError(f"Unsupported AST op: {self.op!r}")

    def depth(self) -> int:
        return 1 + max(self.left.depth(), self.right.depth())

    def size(self) -> int:
        return 1 + self.left.size() + self.right.size()

    def to_expr(self) -> str:
        return f"{self.op}({self.left.to_expr()}, {self.right.to_expr()})"

    def clone(self) -> ASTNode:
        return BinOpNode(self.op, self.left.clone(), self.right.clone())


def default_gen0_heuristic() -> ASTNode:
    """Frozen Gen0 baseline heuristic: f_eval_acc - 0.25 * f_is_silent."""
    return BinOpNode(
        "Sub",
        FeatureNode("f_eval_acc"),
        BinOpNode("Mul", ConstNode(0.25), FeatureNode("f_is_silent")),
    )


def _random_term(rng: random.Random, max_depth: int) -> ASTNode:
    if max_depth <= 1 or rng.random() < 0.45:
        if rng.random() < 0.72:
            return FeatureNode(rng.choice(FEATURE_NAMES))
        return ConstNode(round(rng.uniform(0.05, 0.55), 3))
    r = rng.random()
    if r < 0.14:
        return ClampNode(_random_term(rng, max_depth - 1), -1.0, 1.5)
    op = rng.choice(BIN_OPS)
    return BinOpNode(op, _random_term(rng, max_depth - 1), _random_term(rng, max_depth - 1))


def _mutate_ast(node: ASTNode, rng: random.Random, max_depth: int = MAX_AST_DEPTH) -> ASTNode:
    if max_depth <= 1:
        if isinstance(node, ConstNode):
            return ConstNode(round(max(-1.0, min(1.5, node.value + rng.gauss(0.0, 0.08))), 3))
        return FeatureNode(rng.choice(FEATURE_NAMES))

    choice = rng.random()
    if choice < 0.22:
        # Wrap current node with an additive/subtractive weighted feature term (staying within depth)
        if node.depth() + 2 <= max_depth:
            op = rng.choice(("Add", "Sub"))
            term = BinOpNode(
                "Mul",
                ConstNode(round(rng.uniform(0.05, 0.35), 3)),
                FeatureNode(rng.choice(FEATURE_NAMES)),
            )
            return BinOpNode(op, node.clone(), term)
        if node.depth() + 1 <= max_depth:
            return ClampNode(node.clone(), -1.0, 1.5)

    if isinstance(node, ConstNode):
        if rng.random() < 0.75:
            return ConstNode(round(max(-1.0, min(1.5, node.value + rng.gauss(0.0, 0.1))), 3))
        return FeatureNode(rng.choice(FEATURE_NAMES))
    if isinstance(node, FeatureNode):
        if rng.random() < 0.65:
            return FeatureNode(rng.choice(FEATURE_NAMES))
        return _random_term(rng, min(2, max_depth))
    if isinstance(node, ClampNode):
        if rng.random() < 0.25:
            return node.child.clone()
        return ClampNode(_mutate_ast(node.child, rng, max_depth - 1), node.lo, node.hi)
    if isinstance(node, BinOpNode):
        r = rng.random()
        if r < 0.18:
            return BinOpNode(rng.choice(BIN_OPS), node.left.clone(), node.right.clone())
        if r < 0.56:
            return BinOpNode(node.op, _mutate_ast(node.left, rng, max_depth - 1), node.right.clone())
        if r < 0.94:
            return BinOpNode(node.op, node.left.clone(), _mutate_ast(node.right, rng, max_depth - 1))
        return node.left.clone()
    return node.clone()


def _ast_ranking_fitness(
    tree: ASTNode,
    archive_pairs: Sequence[tuple[dict[str, float], dict[str, float]]],
) -> float:
    if tree.depth() > MAX_AST_DEPTH:
        return -1e9
    if not archive_pairs:
        return 0.0
    total = 0.0
    for pos_f, neg_f in archive_pairs:
        diff = tree.evaluate(pos_f) - tree.evaluate(neg_f)
        z = max(-20.0, min(20.0, 10.0 * diff))
        total += 1.0 / (1.0 + math.exp(-z))
    avg = total / len(archive_pairs)
    return avg - 0.002 * tree.size()


def _random_shaping_subtree(rng: random.Random, max_depth: int = 2) -> ASTNode:
    """Build a small depth<=2 structural shaping expression over non-accuracy features."""
    shaping_feats = tuple(f for f in FEATURE_NAMES if f != "f_eval_acc")
    if max_depth <= 1 or rng.random() < 0.35:
        return FeatureNode(rng.choice(shaping_feats))
    op = rng.choice(BIN_OPS)
    if rng.random() < 0.5:
        left: ASTNode = ConstNode(round(rng.uniform(0.05, 0.30), 3))
        right: ASTNode = FeatureNode(rng.choice(shaping_feats))
    else:
        left = FeatureNode(rng.choice(shaping_feats))
        right = FeatureNode(rng.choice(shaping_feats))
    return BinOpNode(op, left, right)


def _mutate_shaping(node: ASTNode, rng: random.Random, max_depth: int = 2) -> ASTNode:
    shaping_feats = tuple(f for f in FEATURE_NAMES if f != "f_eval_acc")
    if max_depth <= 1:
        if isinstance(node, ConstNode):
            return ConstNode(round(max(-0.4, min(0.4, node.value + rng.gauss(0.0, 0.06))), 3))
        return FeatureNode(rng.choice(shaping_feats))
    if isinstance(node, ConstNode):
        return ConstNode(round(max(-0.4, min(0.4, node.value + rng.gauss(0.0, 0.06))), 3))
    if isinstance(node, FeatureNode):
        if rng.random() < 0.55:
            return FeatureNode(rng.choice(shaping_feats))
        return _random_shaping_subtree(rng, max_depth)
    if isinstance(node, BinOpNode):
        r = rng.random()
        if r < 0.25:
            return BinOpNode(rng.choice(BIN_OPS), node.left.clone(), node.right.clone())
        if r < 0.62:
            return BinOpNode(node.op, _mutate_shaping(node.left, rng, max_depth - 1), node.right.clone())
        return BinOpNode(node.op, node.left.clone(), _mutate_shaping(node.right, rng, max_depth - 1))
    return _random_shaping_subtree(rng, max_depth)


def _wrap_bounded_heuristic(shaping: ASTNode) -> ASTNode:
    """Wrap evolved depth<=2 shaping term in Clamp(-0.08, 0.16) atop base H_0 (total depth<=4)."""
    base = default_gen0_heuristic()  # depth 3
    clamped = ClampNode(shaping.clone(), -0.08, 0.16)  # depth <= 3
    return BinOpNode("Add", base, clamped)  # total depth <= 4


def evolve_heuristic_ast(
    archive_pairs: Sequence[tuple[dict[str, float], dict[str, float]]],
    base_tree: ASTNode,
    rng: random.Random,
    *,
    pop_size: int = 36,
    generations: int = 20,
) -> tuple[ASTNode, float]:
    """Evolve a depth<=4 AST combining H_0 with a bounded structural shaping subtree.

    Preserves monotonicity in f_eval_acc while letting evolution learn which structural
    and port-viability cues best separate winning ancestors from stagnant traps.
    """
    if not archive_pairs:
        return base_tree.clone(), 0.0

    # Extract existing shaping subtree if base_tree is already wrapped, else seed fresh
    shaping_feats = tuple(f for f in FEATURE_NAMES if f != "f_eval_acc")
    shaping_pop: list[ASTNode] = []
    if (
        isinstance(base_tree, BinOpNode)
        and base_tree.op == "Add"
        and isinstance(base_tree.right, ClampNode)
    ):
        shaping_pop.append(base_tree.right.child.clone())

    for fname in shaping_feats:
        shaping_pop.append(BinOpNode("Mul", ConstNode(0.15), FeatureNode(fname)))
        shaping_pop.append(BinOpNode("Sub", ConstNode(0.0), BinOpNode("Mul", ConstNode(0.15), FeatureNode(fname))) if False else BinOpNode("Sub", FeatureNode("f_ports_viable_frac"), FeatureNode(fname)))
    for f1 in ("f_ports_viable_frac", "f_in_connected_frac", "f_edge_parsimony"):
        for f2 in ("f_dead_end_ratio", "f_is_silent"):
            shaping_pop.append(BinOpNode("Sub", FeatureNode(f1), FeatureNode(f2)))
    while len(shaping_pop) < pop_size:
        shaping_pop.append(_random_shaping_subtree(rng, max_depth=2))
    shaping_pop = shaping_pop[:pop_size]

    best_tree = base_tree.clone()
    best_fit = _ast_ranking_fitness(best_tree, archive_pairs)

    for _ in range(generations):
        scored = [
            (sh, _wrap_bounded_heuristic(sh), _ast_ranking_fitness(_wrap_bounded_heuristic(sh), archive_pairs))
            for sh in shaping_pop
        ]
        scored.sort(key=lambda item: item[2], reverse=True)
        if scored[0][2] > best_fit:
            best_tree = scored[0][1].clone()
            best_fit = scored[0][2]
        elites = [sh for sh, _, _ in scored[: max(6, pop_size // 4)]]
        next_pop: list[ASTNode] = [e.clone() for e in elites]
        while len(next_pop) < pop_size:
            parent = rng.choice(elites)
            child = _mutate_shaping(parent, rng, max_depth=2)
            if child.depth() <= 2:
                next_pop.append(child)
        shaping_pop = next_pop

    return best_tree, round(best_fit, 5)


# ---------------------------------------------------------------------------
# CaseOrderPolicy: Observable Input-Feature Prior + Online Fail-First Ordering
# ---------------------------------------------------------------------------


def extract_case_input_features(case_inputs: Mapping[str, Sequence[int]]) -> tuple[float, float, float, float]:
    """Compute observable input-only features (density, all_zero, multi_port_coincidence, max_run_len)."""
    seqs = list(case_inputs.values())
    if not seqs:
        return (0.0, 1.0, 0.0, 0.0)
    steps = len(seqs[0])
    total_bits = len(seqs) * max(1, steps)
    ones = sum(sum(seq) for seq in seqs)
    density = ones / total_bits
    all_zero = 1.0 if ones == 0 else 0.0

    coinc = 0
    if len(seqs) >= 2:
        for t in range(steps):
            if sum(seq[t] for seq in seqs) >= 2:
                coinc += 1
    multi_port_coincidence = coinc / max(1, steps)

    max_run = 0
    for seq in seqs:
        cur = 0
        for b in seq:
            if b:
                cur += 1
                if cur > max_run:
                    max_run = cur
            else:
                cur = 0
    max_run_norm = min(1.0, max_run / 32.0)
    return (density, all_zero, multi_port_coincidence, max_run_norm)


@dataclass
class CaseOrderPolicy:
    """Learns diagnostic probe_case / evaluate_public ordering from early-stop logs."""

    enabled: bool = False
    weights: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0, 0.0])
    updates_count: int = 0

    def clone(self) -> CaseOrderPolicy:
        return CaseOrderPolicy(
            enabled=self.enabled,
            weights=list(self.weights),
            updates_count=self.updates_count,
        )

    def learn_from_task_logs(
        self,
        public_inputs: Sequence[Mapping[str, Sequence[int]]],
        case_evals: Sequence[int],
        case_early_stops: Sequence[int],
    ) -> None:
        """Update input-feature falsification weights strictly from evaluated cases (no index-0 bias)."""
        if not self.enabled:
            return
        feats = [extract_case_input_features(inp) for inp in public_inputs]
        evaluated = [i for i, ev in enumerate(case_evals) if ev >= 3]
        if len(evaluated) >= 2:
            rates = {i: case_early_stops[i] / case_evals[i] for i in evaluated}
            mean_rate = sum(rates.values()) / len(evaluated)
            lr = 0.35
            for i in evaluated:
                err = rates[i] - mean_rate
                f_vec = feats[i]
                for j in range(4):
                    self.weights[j] = max(-2.0, min(2.0, self.weights[j] + lr * err * f_vec[j]))
        # Penalize all-zero cases that never falsified any non-silent candidate
        for f_vec, ev, st in zip(feats, case_evals, case_early_stops):
            if f_vec[1] >= 0.5 and ev > 0 and st == 0:
                self.weights[1] = max(-2.5, self.weights[1] - 0.6)
        self.updates_count += 1

    def get_order(
        self,
        public_inputs: Sequence[Mapping[str, Sequence[int]]],
        online_evals: Sequence[int] | None = None,
        online_early_stops: Sequence[int] | None = None,
    ) -> tuple[int, ...]:
        n = len(public_inputs)
        if not self.enabled:
            return tuple(range(n))

        scored: list[tuple[float, int]] = []
        for idx, inp in enumerate(public_inputs):
            f = extract_case_input_features(inp)
            prior = sum(w * x for w, x in zip(self.weights, f))
            # Prefer cases with multi-port coincidence / non-zero activity over empty/single-port silence traps
            online = 0.0
            if online_evals is not None and online_early_stops is not None:
                # Gentle fail-first tie-breaking that preserves stepping-stone evaluation order
                online = 0.20 * (online_early_stops[idx] / (online_evals[idx] + 5.0))
            scored.append((prior + online - idx * 0.04, idx))
        scored.sort(key=lambda item: item[0], reverse=True)
        return tuple(idx for _, idx in scored)

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "weights": {
                "density": round(self.weights[0], 4),
                "all_zero": round(self.weights[1], 4),
                "multi_port_coincidence": round(self.weights[2], 4),
                "max_run_len": round(self.weights[3], 4),
            },
            "updates_count": self.updates_count,
        }


# ---------------------------------------------------------------------------
# OperatorBanditPolicy + Active Low-Yield Pruning
# ---------------------------------------------------------------------------


@dataclass
class OperatorBanditPolicy:
    """Context-aware operator sampling and low-yield pruning over RsiOperatorRegistry."""

    adaptive: bool = False
    alpha0: float = 1.5
    beta0: float = 12.0
    max_active_motifs: int = 8

    def clone(self) -> OperatorBanditPolicy:
        return OperatorBanditPolicy(
            adaptive=self.adaptive,
            alpha0=self.alpha0,
            beta0=self.beta0,
            max_active_motifs=self.max_active_motifs,
        )

    def utility(
        self,
        registry: RsiOperatorRegistry,
        name: str,
        context: tuple[int, int],
    ) -> float:
        st = registry.stats[name]
        ctx = st.context_stats.get(context, [0, 0, 0, 0])
        ctx_calls, ctx_imp, ctx_solves = ctx[1], ctx[2], ctx[3]
        g_calls, g_imp, g_solves = st.calls_spent, st.improvements, st.solves

        num = (ctx_imp + 0.35 * g_imp) + 4.0 * (ctx_solves + 0.35 * g_solves) + self.alpha0
        den = (ctx_calls + 0.35 * g_calls) + self.beta0
        base_u = num / den

        # Moderate exploration bonus for compiled motifs (prevents cold-start starvation without domination)
        if st.kind == "compiled_motif":
            explore = 1.45 if st.attempts < 15 else (1.20 if st.generation >= 2 else 1.15)
            return base_u * explore
        return base_u

    def select_operator(
        self,
        registry: RsiOperatorRegistry,
        candidate_names: Sequence[str],
        context: tuple[int, int],
        rng: random.Random,
    ) -> str:
        if not self.adaptive:
            # Uniform fixed weights across all registered active operators (B0, B1, Abl_NoHeuristicPruning)
            return rng.choice(list(candidate_names))

        raw_utils = [self.utility(registry, name, context) for name in candidate_names]
        sorted_u = sorted(raw_utils)
        ref_u = sorted_u[len(sorted_u) // 2] if sorted_u else 1.0
        if ref_u <= 1e-9:
            ref_u = sum(raw_utils) / max(1, len(raw_utils))
        weights: list[float] = []
        for name, u in zip(candidate_names, raw_utils):
            # Median-normalized bounded multiplier [0.55, 2.2] prevents single-outlier starvation
            rel = u / ref_u if ref_u > 1e-9 else 1.0
            bounded = max(0.55, min(2.2, rel))
            st = registry.stats[name]
            # Slight prior bonus for compact compiled motifs vs raw primitives
            prior = 1.25 if st.kind == "compiled_motif" else 1.0
            weights.append(bounded * prior)
        return rng.choices(list(candidate_names), weights=weights, k=1)[0]

    def prune_low_yield(
        self,
        registry: RsiOperatorRegistry,
        *,
        current_gen: int = 2,
        motifs: Mapping[str, Any] | None = None,
    ) -> list[str]:
        """Prune low-yield non-primitive operators while preserving unique elementary structural classes."""
        if not self.adaptive:
            return []

        pruned_now: list[str] = []
        active_macros = [
            st
            for st in registry.stats.values()
            if st.kind in ("compiled_motif", "raw_subgraph") and not st.pruned
        ]
        if not active_macros:
            return []

        # Protect the single most compact representative of each distinct elementary structural class
        # (pure cycle of a given period <= 12 edges, or factored collision hub) against small-round starvation
        protected_names: set[str] = set()
        if motifs:
            best_by_class: dict[tuple[Any, ...], tuple[int, str]] = {}
            for st in active_macros:
                m = motifs.get(st.name)
                if m is None:
                    continue
                cls_key: tuple[Any, ...] | None = None
                if m.motif_class == "factored_hub":
                    cls_key = ("factored_hub", len(m.in_pins))
                elif m.has_cycle and not m.has_hub and m.cycle_len is not None and len(m.edges) <= 12:
                    cls_key = ("pure_cycle", m.cycle_len)
                if cls_key is not None:
                    cand_pair = (len(m.edges), st.name)
                    if cls_key not in best_by_class or cand_pair < best_by_class[cls_key]:
                        best_by_class[cls_key] = cand_pair
            protected_names = {name for _, name in best_by_class.values()}

        # Rule 1: Prune non-protected macros with zero improvements and zero solves after thorough testing
        for st in active_macros:
            if st.name in protected_names:
                continue
            if (
                st.tasks_tried >= 3
                and st.improvements == 0
                and st.solves == 0
                and (
                    (st.generation < current_gen and st.attempts >= 30)
                    or st.attempts >= 80
                )
            ):
                registry.mark_pruned(st.name, "zero_yield_across_tasks")
                pruned_now.append(st.name)

        # Rule 2: Relative utility pruning for earlier-generation non-protected tested macros
        remaining = [
            st
            for st in registry.stats.values()
            if st.kind in ("compiled_motif", "raw_subgraph") and not st.pruned
        ]
        if len(remaining) >= 3:
            tested = [
                st
                for st in remaining
                if st.name not in protected_names
                and st.generation < current_gen
                and st.tasks_tried >= 2
                and st.attempts >= 20
            ]
            if tested:
                all_tested = [st for st in remaining if st.attempts >= 15]
                utils = sorted(st.utility_per_call for st in all_tested)
                median_u = utils[len(utils) // 2] if utils else 0.0
                max_u = utils[-1] if utils else 0.0
                thresh = max(0.55 * median_u, 0.35 * max_u)
                if thresh > 0.0:
                    for st in tested:
                        if st.solves == 0 and st.utility_per_call < thresh:
                            registry.mark_pruned(st.name, "below_relative_utility_threshold")
                            pruned_now.append(st.name)

        # Rule 3: Workshop capacity cap (keep protected elementary classes, newest-gen, and highest-utility)
        remaining = [
            st
            for st in registry.stats.values()
            if st.kind in ("compiled_motif", "raw_subgraph") and not st.pruned
        ]
        if len(remaining) > self.max_active_motifs:
            remaining.sort(
                key=lambda s: (
                    s.name in protected_names,
                    s.generation == current_gen,
                    s.solves > 0,
                    s.utility_per_call,
                    -s.calls_spent,
                ),
                reverse=True,
            )
            for st in remaining[self.max_active_motifs :]:
                registry.mark_pruned(st.name, "workshop_capacity_cap")
                pruned_now.append(st.name)

        return pruned_now
