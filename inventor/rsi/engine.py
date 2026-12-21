"""Unified beam-search engine and two-level RSI workshop for NOGA_02_RSI.

100% parity across B0_PrimitiveSearch (Gen0), B1_StaticBagSubgraphs, ablations,
Inventor_RSI_Gen1, and Inventor_RSI_Gen2: identical beam search (beam_size=4),
identical primitive set, identical paid adapter. Zero task names or hardcoded slots.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from inventor.rsi.adapter import RsiBoardAdapter, RsiOperatorRegistry
from inventor.rsi.compiler import (
    CompiledMotif,
    RawSubgraph,
    apply_paste_raw_subgraph_op,
    apply_splice_motif_op,
    build_raw_subgraph,
    extract_factored_hub_motifs,
    extract_stripped_core_motif,
    minimize_circuit_causally,
)
from inventor.rsi.heuristics import (
    ASTNode,
    CaseOrderPolicy,
    OperatorBanditPolicy,
    default_gen0_heuristic,
    evolve_heuristic_ast,
    extract_candidate_features,
)
from inventor.rsi.primitives import (
    PrimitiveOperatorSet,
    active_nodes_of,
    backward_cone_edges,
    bfs_shortest_path,
    circuit_with_edges,
    path_to_edges,
    prune_dead_ends_edges,
)
from judges.noga02_rsi_judge import BudgetExceededError
from sim.grid import Circuit, Edge

BEAM_SIZE = 4
COMPILE_BUDGET_CAP = 520


@dataclass(frozen=True)
class RsiMethodConfig:
    """Configuration toggle defining each method/baseline/ablation cleanly."""

    name: str
    use_compiled_motifs: bool
    use_raw_subgraphs: bool
    evolve_heuristics_and_prune: bool


@dataclass
class BeamState:
    circuit: Circuit
    passed: bool
    eval_acc: float
    eval_details: dict[str, Any]
    features: dict[str, float]
    score: float
    protected_edges: set[Edge] = field(default_factory=set)
    solved_ports: frozenset[str] = field(default_factory=frozenset)
    lineage_features: list[dict[str, float]] = field(default_factory=list)


@dataclass
class RsiWorkshop:
    """Mutable workshop state carried across Phase I rounds and snapshotted for Gen1/Gen2."""

    config: RsiMethodConfig
    generation: int = 0
    primitives: PrimitiveOperatorSet = field(default_factory=PrimitiveOperatorSet)
    registry: RsiOperatorRegistry = field(default_factory=RsiOperatorRegistry)
    compiled_motifs: dict[str, CompiledMotif] = field(default_factory=dict)
    raw_subgraphs: dict[str, RawSubgraph] = field(default_factory=dict)
    canonical_keys: set[str] = field(default_factory=set)
    heuristic_ast: ASTNode = field(default_factory=default_gen0_heuristic)
    case_policy: CaseOrderPolicy = field(default_factory=CaseOrderPolicy)
    bandit: OperatorBanditPolicy = field(default_factory=OperatorBanditPolicy)
    archive_pairs: list[tuple[dict[str, float], dict[str, float]]] = field(default_factory=list)
    heuristic_fitness: float = 0.0
    pruned_history: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        for pname in self.primitives.names:
            self.registry.register(pname, kind="primitive", generation=0)
        self.case_policy.enabled = self.config.evolve_heuristics_and_prune
        self.bandit.adaptive = self.config.evolve_heuristics_and_prune

    def clone(self, *, new_config: RsiMethodConfig | None = None) -> RsiWorkshop:
        cfg = new_config if new_config is not None else self.config
        ws = RsiWorkshop(
            config=cfg,
            generation=self.generation,
            primitives=PrimitiveOperatorSet(),
            registry=self.registry.clone(),
            compiled_motifs=dict(self.compiled_motifs),
            raw_subgraphs=dict(self.raw_subgraphs),
            canonical_keys=set(self.canonical_keys),
            heuristic_ast=self.heuristic_ast.clone(),
            case_policy=self.case_policy.clone(),
            bandit=self.bandit.clone(),
            archive_pairs=[(dict(a), dict(b)) for a, b in self.archive_pairs],
            heuristic_fitness=self.heuristic_fitness,
            pruned_history=[dict(x) for x in self.pruned_history],
        )
        ws.case_policy.enabled = cfg.evolve_heuristics_and_prune
        ws.bandit.adaptive = cfg.evolve_heuristics_and_prune
        return ws

    def active_operator_names(self) -> list[str]:
        return self.registry.active_names()

    def apply_operator(
        self,
        op_name: str,
        circuit: Circuit,
        rng: random.Random,
        *,
        protected_edges: set[Edge] | None = None,
    ) -> Circuit | None:
        if op_name in self.primitives.names:
            return self.primitives.apply(op_name, circuit, rng, protected_edges=protected_edges)
        if op_name in self.compiled_motifs:
            return apply_splice_motif_op(
                self.compiled_motifs[op_name], circuit, rng, protected_edges=protected_edges
            )
        if op_name in self.raw_subgraphs:
            return apply_paste_raw_subgraph_op(
                self.raw_subgraphs[op_name], circuit, rng, protected_edges=protected_edges
            )
        return None

    def register_compiled_motif(self, motif: CompiledMotif) -> bool:
        edge_cap = 24 if motif.generation <= 1 else 28
        if len(motif.edges) > edge_cap:
            return False
        if motif.canonical_key in self.canonical_keys:
            return False
        self.canonical_keys.add(motif.canonical_key)
        self.compiled_motifs[motif.motif_id] = motif
        self.registry.register(
            motif.motif_id, kind="compiled_motif", generation=motif.generation
        )
        return True

    def register_raw_subgraph(self, sg: RawSubgraph) -> bool:
        self.raw_subgraphs[sg.subgraph_id] = sg
        self.registry.register(sg.subgraph_id, kind="raw_subgraph", generation=sg.generation)
        return True

    def evolve_after_round(self, round_gen: int, rng: random.Random) -> dict[str, Any]:
        """Run Level (b) meta-evolution (AST heuristic + pruning) after a Phase I round."""
        self.generation = round_gen
        pruned_now: list[str] = []
        if self.config.evolve_heuristics_and_prune:
            if self.archive_pairs:
                new_tree, fit = evolve_heuristic_ast(self.archive_pairs, self.heuristic_ast, rng)
                self.heuristic_ast = new_tree
                self.heuristic_fitness = fit
            pruned_now = self.bandit.prune_low_yield(
                self.registry, current_gen=round_gen, motifs=self.compiled_motifs
            )
            if pruned_now:
                self.pruned_history.append(
                    {
                        "generation": round_gen,
                        "pruned": list(pruned_now),
                        "reasons": {
                            name: self.registry.stats[name].prune_reason for name in pruned_now
                        },
                    }
                )
        return {
            "generation": self.generation,
            "active_motifs": len(self.registry.active_names("compiled_motif")),
            "active_raw_subgraphs": len(self.registry.active_names("raw_subgraph")),
            "pruned_now": pruned_now,
            "heuristic_expr": self.heuristic_ast.to_expr(),
            "heuristic_fitness": self.heuristic_fitness,
            "case_policy": self.case_policy.to_dict(),
        }

    def summary_dict(self) -> dict[str, Any]:
        return {
            "generation": self.generation,
            "compiled_motifs_total": len(self.compiled_motifs),
            "compiled_motifs_active": len(self.registry.active_names("compiled_motif")),
            "compiled_motifs_by_gen": {
                "gen1": sum(1 for m in self.compiled_motifs.values() if m.generation == 1),
                "gen2": sum(1 for m in self.compiled_motifs.values() if m.generation == 2),
            },
            "raw_subgraphs_total": len(self.raw_subgraphs),
            "heuristic_expr": self.heuristic_ast.to_expr(),
            "heuristic_fitness": self.heuristic_fitness,
            "case_policy": self.case_policy.to_dict(),
            "pruned_history": list(self.pruned_history),
            "motifs": [m.to_dict() for m in self.compiled_motifs.values()],
            "operator_registry": self.registry.to_dict(),
        }


# ---------------------------------------------------------------------------
# Beam Search & Multi-Output Partial Preservation (Shared Across All Methods)
# ---------------------------------------------------------------------------


def _score_candidate(
    heuristic_ast: ASTNode,
    passed: bool,
    features: dict[str, float],
) -> float:
    if passed:
        return 2.0
    return float(heuristic_ast.evaluate(features))


def _diversity_niche(state: BeamState) -> tuple[int, int, int, frozenset[str]]:
    in_bucket = int(round(state.features["f_in_connected_frac"] * 3))
    has_hub = 1 if state.features["f_has_hub"] >= 0.5 else 0
    has_cycle = 1 if state.features["f_has_cycle"] >= 0.5 else 0
    return (in_bucket, has_hub, has_cycle, state.solved_ports)


def _is_clean_stepping_stone(state: BeamState) -> bool:
    return (
        state.features["f_is_silent"] < 0.5
        and state.features["f_in_connected_frac"] >= 0.99
        and state.features["f_dead_end_ratio"] <= 0.2
        and len(state.circuit.edges) <= 34
    )


def _insert_into_beam(beam: list[BeamState], cand: BeamState, max_size: int = BEAM_SIZE) -> bool:
    """Insert cand into diverse beam; preserves slot 0 (best) and a clean connected stepping-stone slot."""
    cand_sig = frozenset(cand.circuit.edges)
    for idx, existing in enumerate(beam):
        if frozenset(existing.circuit.edges) == cand_sig:
            if cand.score > existing.score or len(cand.solved_ports) > len(existing.solved_ports):
                beam[idx] = cand
                beam.sort(key=lambda s: (s.passed, len(s.solved_ports), s.score, -len(s.circuit.edges)), reverse=True)
                return True
            return False

    if len(beam) < max_size:
        beam.append(cand)
        beam.sort(key=lambda s: (s.passed, len(s.solved_ports), s.score, -len(s.circuit.edges)), reverse=True)
        return True

    cand_niche = _diversity_niche(cand)
    cand_key = (cand.passed, len(cand.solved_ports), cand.score, -len(cand.circuit.edges))

    # Protect a clean, compact, all-inputs-connected non-silent stepping stone (prevents bloated-tangle takeover)
    clean_indices = [i for i, st in enumerate(beam) if _is_clean_stepping_stone(st)]
    protected_clean_idx: int | None = clean_indices[0] if len(clean_indices) == 1 else None
    hub_indices = [i for i, st in enumerate(beam) if st.features["f_has_hub"] >= 0.5]

    if _is_clean_stepping_stone(cand) and not clean_indices:
        # Admit first clean connected stepping stone into the worst tail slot
        worst_tail = min(
            range(1, len(beam)),
            key=lambda i: (beam[i].passed, len(beam[i].solved_ports), beam[i].score, -len(beam[i].circuit.edges)),
        )
        beam[worst_tail] = cand
        beam.sort(key=lambda s: (s.passed, len(s.solved_ports), s.score, -len(s.circuit.edges)), reverse=True)
        return True

    if (
        cand.features["f_has_hub"] >= 0.5
        and cand.features["f_is_silent"] < 0.5
        and len(cand.circuit.edges) <= 36
        and not hub_indices
    ):
        # Admit first compact non-silent nonlinear hub stepping stone into worst replaceable tail slot
        cand_slots = [i for i in range(1, len(beam)) if i != protected_clean_idx] or list(range(1, len(beam)))
        worst_tail = min(
            cand_slots,
            key=lambda i: (beam[i].passed, len(beam[i].solved_ports), beam[i].score, -len(beam[i].circuit.edges)),
        )
        beam[worst_tail] = cand
        beam.sort(key=lambda s: (s.passed, len(s.solved_ports), s.score, -len(s.circuit.edges)), reverse=True)
        return True

    # Replace worst member sharing the same structural niche if strictly better
    same_niche = [i for i, st in enumerate(beam) if _diversity_niche(st) == cand_niche]
    if same_niche:
        worst_i = min(
            same_niche,
            key=lambda i: (beam[i].passed, len(beam[i].solved_ports), beam[i].score, -len(beam[i].circuit.edges)),
        )
        worst_key = (
            beam[worst_i].passed,
            len(beam[worst_i].solved_ports),
            beam[worst_i].score,
            -len(beam[worst_i].circuit.edges),
        )
        if cand_key > worst_key:
            beam[worst_i] = cand
            beam.sort(key=lambda s: (s.passed, len(s.solved_ports), s.score, -len(s.circuit.edges)), reverse=True)
            return True
        return False

    # Different structural niche: protect slot 0 and sole clean stepping stone
    replaceable = [i for i in range(1, len(beam)) if i != protected_clean_idx]
    if not replaceable:
        replaceable = list(range(1, len(beam)))
    worst_tail = min(
        replaceable,
        key=lambda i: (beam[i].passed, len(beam[i].solved_ports), beam[i].score, -len(beam[i].circuit.edges)),
    )
    tail_key = (
        beam[worst_tail].passed,
        len(beam[worst_tail].solved_ports),
        beam[worst_tail].score,
        -len(beam[worst_tail].circuit.edges),
    )
    if cand_key > tail_key or (
        cand.score >= beam[worst_tail].score - 0.04
        and (
            cand.features["f_in_connected_frac"] > beam[worst_tail].features["f_in_connected_frac"]
            or cand.features["f_has_hub"] > beam[worst_tail].features["f_has_hub"]
            or cand.features["f_has_cycle"] > beam[worst_tail].features["f_has_cycle"]
        )
    ):
        beam[worst_tail] = cand
        beam.sort(key=lambda s: (s.passed, len(s.solved_ports), s.score, -len(s.circuit.edges)), reverse=True)
        return True
    return False


def _make_initial_seed_circuits(adapter: RsiBoardAdapter, rng: random.Random) -> list[Circuit]:
    """Create 2 simple primitive starting wires (P0 -> outputs, and P0+P1 -> outputs if multi-input)."""
    seeds: list[Circuit] = []
    in_coords = list(adapter.inputs.values())
    out_coords = list(adapter.outputs.values())

    # Seed 1: simple vertex-disjoint wires from P0 to each output
    c1 = adapter.empty_circuit()
    occ: set[tuple[int, int]] = set(in_coords) | set(out_coords)
    for q in out_coords:
        p = bfs_shortest_path(adapter.width, adapter.height, in_coords[0], q, occ - {in_coords[0], q}, rng=rng)
        if p is None:
            p = bfs_shortest_path(adapter.width, adapter.height, in_coords[0], q, set(), rng=rng)
        if p:
            c1.edges.update(path_to_edges(p))
            occ.update(p)
    seeds.append(c1)

    # Seed 2: if >= 2 inputs, also seed a simple wire connecting both P0 and P1 to Q0
    if len(in_coords) >= 2:
        c2 = adapter.empty_circuit()
        p0 = bfs_shortest_path(adapter.width, adapter.height, in_coords[0], out_coords[0], set(), rng=rng)
        if p0:
            c2.edges.update(path_to_edges(p0))
            blocked = set(p0[1:-1])
            p1 = bfs_shortest_path(
                adapter.width, adapter.height, in_coords[1], out_coords[0], blocked, rng=rng
            )
            if p1:
                c2.edges.update(path_to_edges(p1))
        if c2.edges and c2.edges != c1.edges:
            seeds.append(c2)

    return seeds


def _check_partial_output_locks(
    cand: Circuit,
    adapter: RsiBoardAdapter,
    eval_details: dict[str, Any],
    checked_port_sigs: set[tuple[frozenset[Edge], str]],
) -> tuple[frozenset[str], set[Edge]]:
    """For multi-output tasks, verify if any single output port passes ALL 6 public cases (paid)."""
    if len(adapter.output_ports) < 2:
        return frozenset(), set()
    viable_map = eval_details.get("viable_deltas", {})
    candidate_ports = [q for q in adapter.output_ports if len(viable_map.get(q, ())) > 0]
    if not candidate_ports:
        return frozenset(), set()

    # Only spend the full 6-case verification once per distinct port backward-cone subgraph
    need_verify = False
    for q in candidate_ports:
        cone = frozenset(backward_cone_edges(cand.edges, adapter.outputs[q]))
        if cone and (cone, q) not in checked_port_sigs:
            need_verify = True
            checked_port_sigs.add((cone, q))
    if not need_verify or adapter.remaining_calls < adapter.num_public_cases + 2:
        return frozenset(), set()

    try:
        _, _, full_det = adapter.evaluate_public(cand, early_stop=False)
    except BudgetExceededError:
        return frozenset(), set()

    full_viable = full_det.get("viable_deltas", {})
    solved_ports: list[str] = []
    prot_edges: set[Edge] = set()
    for q in adapter.output_ports:
        if len(full_viable.get(q, ())) > 0:
            cone = backward_cone_edges(cand.edges, adapter.outputs[q])
            if cone:
                solved_ports.append(q)
                prot_edges.update(cone)
    return frozenset(solved_ports), prot_edges


def solve_task_with_workshop(
    adapter: RsiBoardAdapter,
    workshop: RsiWorkshop,
    rng: random.Random,
    *,
    is_phase1: bool = False,
    round_gen: int = 0,
    record_registry: bool = True,
) -> tuple[Circuit, dict[str, Any]]:
    """Run the unified beam search on a single task strictly via RsiBoardAdapter."""
    context = adapter.context
    beam: list[BeamState] = []
    seen_edge_sigs: set[frozenset[Edge]] = set()
    checked_port_sigs: set[tuple[frozenset[Edge], str]] = set()
    trap_pool: list[dict[str, float]] = []
    ops_tried_this_task: set[str] = set()

    # Reserve small compilation headroom only when Phase I causal minimization is enabled
    reserve_calls = 0
    if is_phase1 and workshop.config.use_compiled_motifs:
        reserve_calls = min(140, adapter.max_sim_calls // 20)

    def _current_case_order() -> tuple[int, ...]:
        return workshop.case_policy.get_order(
            adapter.public_inputs,
            adapter.case_evals,
            adapter.case_early_stops,
        )

    # Evaluate initial seed circuits
    best_overall: BeamState | None = None
    for init_c in _make_initial_seed_circuits(adapter, rng):
        if adapter.remaining_calls <= reserve_calls:
            break
        sig = frozenset(init_c.edges)
        if sig in seen_edge_sigs:
            continue
        seen_edge_sigs.add(sig)
        try:
            passed, acc, details = adapter.evaluate_public(
                init_c, case_order=_current_case_order(), early_stop=True
            )
        except BudgetExceededError:
            break
        feats = extract_candidate_features(init_c, adapter, passed, acc, details)
        sc = _score_candidate(workshop.heuristic_ast, passed, feats)
        solved_ports, prot_edges = (
            (frozenset(adapter.output_ports), set(init_c.edges))
            if passed
            else _check_partial_output_locks(init_c, adapter, details, checked_port_sigs)
        )
        st = BeamState(
            circuit=init_c,
            passed=passed,
            eval_acc=acc,
            eval_details=details,
            features=feats,
            score=sc,
            protected_edges=prot_edges,
            solved_ports=solved_ports,
            lineage_features=[feats],
        )
        _insert_into_beam(beam, st)
        if best_overall is None or (st.passed, len(st.solved_ports), st.score) > (
            best_overall.passed,
            len(best_overall.solved_ports),
            best_overall.score,
        ):
            best_overall = st
        if passed:
            break

    if best_overall is None:
        empty = adapter.empty_circuit()
        return empty, {
            "public_passed": False,
            "best_public_acc": 0.0,
            "sim_calls": adapter.sim_calls,
            "edge_count": 0,
            "compiled_motifs_added": [],
            "compile_calls": 0,
        }

    # Main unified beam-search loop
    stagnation = 0
    consecutive_skips = 0
    loop_steps = 0
    max_loop_steps = int(adapter.max_sim_calls * 2.5)
    while (
        not best_overall.passed
        and adapter.remaining_calls > reserve_calls
        and loop_steps < max_loop_steps
    ):
        loop_steps += 1
        # Periodic diversity re-seed if beam stagnates or repeated skips occur (keeps slot 0 untouched)
        if (stagnation >= 200 or consecutive_skips >= 18) and len(beam) >= 2:
            fresh = adapter.empty_circuit()
            p_src = rng.choice(list(adapter.inputs.values()))
            p_dst = rng.choice(list(adapter.outputs.values()))
            p_wire = bfs_shortest_path(adapter.width, adapter.height, p_src, p_dst, set(), rng=rng)
            if p_wire:
                fresh.edges.update(path_to_edges(p_wire))
            sig_f = frozenset(fresh.edges)
            if sig_f not in seen_edge_sigs and adapter.remaining_calls > reserve_calls:
                seen_edge_sigs.add(sig_f)
                try:
                    fp, fa, fd = adapter.evaluate_public(
                        fresh, case_order=_current_case_order(), early_stop=True
                    )
                    ff = extract_candidate_features(fresh, adapter, fp, fa, fd)
                    fs = _score_candidate(workshop.heuristic_ast, fp, ff)
                    beam[-1] = BeamState(
                        circuit=fresh,
                        passed=fp,
                        eval_acc=fa,
                        eval_details=fd,
                        features=ff,
                        score=fs,
                        lineage_features=[ff],
                    )
                    if fp:
                        best_overall = beam[-1]
                        break
                except BudgetExceededError:
                    break
            stagnation = 0
            consecutive_skips = 0

        # Choose parent from beam (biased toward top states, preserving exploration of all 4 slots)
        beam_weights = [4.0, 2.5, 1.5, 1.0][: len(beam)]
        parent = rng.choices(beam, weights=beam_weights, k=1)[0]

        active_ops = workshop.active_operator_names()
        if consecutive_skips >= 6:
            op_name = rng.choice(workshop.primitives.names)
        else:
            op_name = workshop.bandit.select_operator(workshop.registry, active_ops, context, rng)

        cand = workshop.apply_operator(
            op_name,
            parent.circuit,
            rng,
            protected_edges=parent.protected_edges if parent.protected_edges else None,
        )
        max_board_edges = int(adapter.width * adapter.height * 0.58)
        if cand is None or not cand.edges or len(cand.edges) > max_board_edges:
            consecutive_skips += 1
            stagnation += 1
            if record_registry:
                ops_tried_this_task.add(op_name)
                workshop.registry.record(
                    op_name, calls_spent=1, improved=False, solved=False, context=context
                )
            continue

        sig = frozenset(cand.edges)
        if sig in seen_edge_sigs:
            consecutive_skips += 1
            stagnation += 1
            continue
        seen_edge_sigs.add(sig)
        consecutive_skips = 0

        calls_before = adapter.sim_calls
        try:
            passed, acc, details = adapter.evaluate_public(
                cand, case_order=_current_case_order(), early_stop=True
            )
        except BudgetExceededError:
            break
        calls_used = adapter.sim_calls - calls_before

        feats = extract_candidate_features(cand, adapter, passed, acc, details)
        sc = _score_candidate(workshop.heuristic_ast, passed, feats)

        # Check multi-output partial port preservation if candidate made progress on any output port
        solved_ports = parent.solved_ports
        prot_edges = set(parent.protected_edges)
        if not passed and len(adapter.output_ports) >= 2:
            # Verify if previously locked ports are still intact or new port got solved
            new_solved, new_prot = _check_partial_output_locks(
                cand, adapter, details, checked_port_sigs
            )
            if len(new_solved) > len(solved_ports):
                solved_ports = new_solved
                prot_edges = new_prot
        elif passed:
            solved_ports = frozenset(adapter.output_ports)
            prot_edges = set(cand.edges)

        cand_state = BeamState(
            circuit=cand,
            passed=passed,
            eval_acc=acc,
            eval_details=details,
            features=feats,
            score=sc,
            protected_edges=prot_edges,
            solved_ports=solved_ports,
            lineage_features=(parent.lineage_features[-5:] + [feats]),
        )

        improved_global = (
            passed
            or len(solved_ports) > len(best_overall.solved_ports)
            or sc > best_overall.score + 1e-9
            or (
                abs(sc - best_overall.score) <= 1e-9
                and acc > best_overall.eval_acc + 1e-9
            )
        )
        entered_beam = _insert_into_beam(beam, cand_state)
        improved_local = improved_global or (sc > parent.score + 1e-6 and entered_beam)

        if record_registry:
            ops_tried_this_task.add(op_name)
            workshop.registry.record(
                op_name,
                calls_spent=calls_used,
                improved=improved_local,
                solved=passed,
                context=context,
            )

        if improved_global:
            best_overall = cand_state
            stagnation = 0
        else:
            stagnation += 1
            if is_phase1 and stagnation >= 1 and len(trap_pool) < 40 and rng.random() < 0.25:
                trap_pool.append(feats)

    # -----------------------------------------------------------------------
    # Phase I post-solve learning: causal minimization, motif compilation, logs
    # -----------------------------------------------------------------------
    compiled_added: list[str] = []
    compile_calls = 0
    final_circuit = best_overall.circuit

    if is_phase1:
        if record_registry and ops_tried_this_task:
            workshop.registry.mark_task_tried(sorted(ops_tried_this_task))
        # Update CaseOrderPolicy weights from observed early-stop telemetry
        workshop.case_policy.learn_from_task_logs(
            adapter.public_inputs,
            adapter.case_evals,
            adapter.case_early_stops,
        )

        if best_overall.passed:
            if workshop.config.use_compiled_motifs and adapter.remaining_calls > 10:
                min_c, min_calls = minimize_circuit_causally(
                    best_overall.circuit,
                    adapter,
                    max_budget=COMPILE_BUDGET_CAP,
                    case_order=_current_case_order(),
                )
                compile_calls += min_calls
                final_circuit = min_c

                # 1) StrippedCoreMotif
                core_id = f"M{round_gen}_core_{len(workshop.compiled_motifs)}"
                core_motif = extract_stripped_core_motif(
                    min_c, generation=round_gen, motif_id=core_id
                )
                if core_motif is not None and workshop.register_compiled_motif(core_motif):
                    compiled_added.append(core_motif.motif_id)

                # 2) FactoredHubMotif (1 paid record_frames=True run)
                hub_prefix = f"M{round_gen}_hub_{len(workshop.compiled_motifs)}"
                hub_motifs, hub_calls = extract_factored_hub_motifs(
                    min_c, adapter, generation=round_gen, id_prefix=hub_prefix
                )
                compile_calls += hub_calls
                for hm in hub_motifs:
                    if workshop.register_compiled_motif(hm):
                        compiled_added.append(hm.motif_id)

            elif workshop.config.use_raw_subgraphs:
                sg_id = f"Raw{round_gen}_{len(workshop.raw_subgraphs)}"
                sg = build_raw_subgraph(
                    best_overall.circuit, subgraph_id=sg_id, generation=round_gen
                )
                if sg is not None and workshop.register_raw_subgraph(sg):
                    compiled_added.append(sg.subgraph_id)

            # Record balanced per-task quota (<= 16 pairs/task) of minimized solved + improving ancestors vs traps
            if workshop.config.evolve_heuristics_and_prune and trap_pool:
                solved_feats = extract_candidate_features(
                    final_circuit, adapter, True, 1.0, best_overall.eval_details
                )
                pos_states = [solved_feats] + [
                    f for f in best_overall.lineage_features[1:]
                ]
                task_pairs: list[tuple[dict[str, float], dict[str, float]]] = []
                for pos_f in pos_states:
                    for neg_f in rng.sample(trap_pool, k=min(4, len(trap_pool))):
                        p_eq = dict(pos_f)
                        n_eq = dict(neg_f)
                        mid_acc = 0.5 * (pos_f["f_eval_acc"] + neg_f["f_eval_acc"])
                        p_eq["f_eval_acc"] = mid_acc
                        n_eq["f_eval_acc"] = mid_acc
                        task_pairs.append((p_eq, n_eq))
                if len(task_pairs) > 16:
                    task_pairs = rng.sample(task_pairs, k=16)
                workshop.archive_pairs.extend(task_pairs)
                if len(workshop.archive_pairs) > 256:
                    workshop.archive_pairs = workshop.archive_pairs[-256:]

    return final_circuit, {
        "public_passed": best_overall.passed,
        "best_public_acc": round(best_overall.eval_acc, 6),
        "best_score": round(best_overall.score, 6),
        "sim_calls": adapter.sim_calls,
        "compile_calls": compile_calls,
        "edge_count": len(final_circuit.edges),
        "compiled_motifs_added": compiled_added,
        "solved_ports": sorted(best_overall.solved_ports),
    }
