"""Unified CSD search engine, CsdWorkshop, and ablation configurations for NOGA_03_CSD.

Supports clean ablations over the same primitive set and superoptimizing compiler:
- Inventor_CSD: CaseCoalitionArchive + FuseSubgoalElitesOp + paid 2-pin superoptimization
- Abl_NoBranchFusion: CaseCoalitionArchive + paid 2-pin superoptimization (fusion disabled)
- Abl_NoCoalitionArchive: scalar beam + FuseSubgoalElitesOp + paid 2-pin superoptimization
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from inventor.csd.adapter import CsdBoardAdapter, CsdOperatorRegistry
from inventor.csd.coalition import (
    CaseCoalitionArchive,
    EliteEntry,
    TaskBaseline,
    build_elite_from_full_probes,
    calibrate_task_baseline,
    evaluate_candidate_coalition,
)
from inventor.csd.compiler import (
    CompiledMotif,
    apply_splice_motif_op,
    detect_cycle_info,
    extract_factored_hub_motifs,
    extract_stripped_core_motif,
    max_in_deg,
    minimize_circuit_causally,
    superoptimize_2pin_acyclic_circuit,
)
from inventor.csd.fusion import generate_fusion_candidates
from inventor.csd.primitives import (
    PrimitiveOperatorSet,
    active_nodes_of,
    backward_cone_edges,
    bfs_shortest_path,
    circuit_with_edges,
    path_to_edges,
    prune_dead_ends_edges,
)
from judges.noga03_csd_judge import BudgetExceededError
from sim.grid import Circuit, Edge

BEAM_SIZE = 4
COMPILE_BUDGET_CAP = 480
SILENT_PENALTY = 0.25


@dataclass(frozen=True)
class CsdMethodConfig:
    """Configuration toggle defining Inventor_CSD and its mandatory ablations."""

    name: str
    use_compiled_motifs: bool = True
    use_coalition_archive: bool = True
    use_branch_fusion: bool = True


@dataclass
class BeamState:
    circuit: Circuit
    passed: bool
    eval_acc: float
    score: float
    has_hub: bool
    has_cycle: bool
    is_silent: bool
    in_connected_frac: float
    dead_end_ratio: float
    protected_edges: set[Edge] = field(default_factory=set)
    solved_ports: frozenset[str] = field(default_factory=frozenset)
    elite: EliteEntry | None = None


@dataclass
class CsdWorkshop:
    """Mutable CSD workshop carried across Phase I rounds (ROUND_IA -> ROUND_IB -> PHASE2)."""

    config: CsdMethodConfig
    generation: int = 0
    primitives: PrimitiveOperatorSet = field(default_factory=PrimitiveOperatorSet)
    registry: CsdOperatorRegistry = field(default_factory=CsdOperatorRegistry)
    compiled_motifs: dict[str, CompiledMotif] = field(default_factory=dict)
    canonical_keys: set[str] = field(default_factory=set)
    superopt_attempts: int = 0
    superopt_replaced: int = 0
    superopt_calls: int = 0

    def __post_init__(self) -> None:
        for pname in self.primitives.names:
            self.registry.register(pname, kind="primitive", generation=0)
        if self.config.use_branch_fusion:
            self.registry.register("FuseSubgoalElitesOp", kind="fusion", generation=0)

    def clone(self, *, new_config: CsdMethodConfig | None = None) -> CsdWorkshop:
        cfg = new_config if new_config is not None else self.config
        ws = CsdWorkshop(
            config=cfg,
            generation=self.generation,
            primitives=PrimitiveOperatorSet(),
            registry=self.registry.clone(),
            compiled_motifs=dict(self.compiled_motifs),
            canonical_keys=set(self.canonical_keys),
            superopt_attempts=self.superopt_attempts,
            superopt_replaced=self.superopt_replaced,
            superopt_calls=self.superopt_calls,
        )
        return ws

    def register_compiled_motif(self, motif: CompiledMotif) -> bool:
        edge_cap = 28 if motif.generation <= 1 else 30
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

    def select_mutation_operator(self, rng: random.Random) -> str:
        """Select a primitive or compiled motif operator with balanced weights (no brittle pruning)."""
        prim_names = list(self.primitives.names)
        motif_names = list(self.compiled_motifs.keys()) if self.config.use_compiled_motifs else []
        if not motif_names:
            return rng.choice(prim_names)

        # Balanced 44% primitives / 56% compiled motifs; favor compact superoptimized motifs
        if rng.random() < 0.44:
            return rng.choice(prim_names)

        weights: list[float] = []
        for name in motif_names:
            m = self.compiled_motifs[name]
            w = 1.0
            if m.motif_class == "superopt_hub" or (len(m.in_pins) == 2 and m.has_hub and len(m.edges) <= 7):
                w = 2.6
            elif m.motif_class == "superopt_2pin":
                w = 2.4
            elif m.has_cycle and len(m.edges) <= 12:
                w = 1.7
            elif m.generation >= 2 and len(m.edges) <= 26:
                w = 1.6
            weights.append(w)
        return rng.choices(motif_names, weights=weights, k=1)[0]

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
        return None

    def summary_dict(self) -> dict[str, Any]:
        return {
            "generation": self.generation,
            "compiled_motifs_total": len(self.compiled_motifs),
            "compiled_motifs_by_gen": {
                "gen1": sum(1 for m in self.compiled_motifs.values() if m.generation == 1),
                "gen2": sum(1 for m in self.compiled_motifs.values() if m.generation == 2),
            },
            "superopt_attempts": self.superopt_attempts,
            "superopt_replaced": self.superopt_replaced,
            "superopt_calls": self.superopt_calls,
            "motifs": [m.to_dict() for m in self.compiled_motifs.values()],
            "operator_registry": self.registry.to_dict(),
        }


# ---------------------------------------------------------------------------
# Structural features & Beam maintenance
# ---------------------------------------------------------------------------


def _structural_stats(circuit: Circuit) -> tuple[bool, bool, float, float]:
    edges = circuit.edges
    n_edges = len(edges)
    has_hub = max_in_deg(list(edges)) >= 3 if n_edges >= 3 else False
    has_cycle, _ = detect_cycle_info(list(edges)) if n_edges >= 4 else (False, None)
    if n_edges == 0:
        return False, False, 0.0, 0.0
    in_coords = list(circuit.inputs.values())
    active = active_nodes_of(edges)
    connected_in = sum(1 for p in in_coords if p in active)
    in_frac = connected_in / max(1, len(in_coords))
    useful = prune_dead_ends_edges(edges, circuit.inputs, circuit.outputs)
    dead_ratio = (n_edges - len(useful)) / max(1, n_edges)
    return has_hub, has_cycle, in_frac, dead_ratio


def _is_clean_stepping_stone(st: BeamState) -> bool:
    return (
        (not st.is_silent)
        and st.in_connected_frac >= 0.99
        and st.dead_end_ratio <= 0.2
        and len(st.circuit.edges) <= 36
    )


def _beam_sort_key(st: BeamState) -> tuple[Any, ...]:
    n_pass = st.elite.non_silent_pass_mask.bit_count() if st.elite is not None else 0
    return (st.passed, len(st.solved_ports), n_pass, round(st.score, 6), -len(st.circuit.edges))


def _insert_into_beam(beam: list[BeamState], cand: BeamState, max_size: int = BEAM_SIZE) -> bool:
    cand_sig = frozenset(cand.circuit.edges)
    for idx, ex in enumerate(beam):
        if frozenset(ex.circuit.edges) == cand_sig:
            if _beam_sort_key(cand) > _beam_sort_key(ex):
                beam[idx] = cand
                beam.sort(key=_beam_sort_key, reverse=True)
                return True
            return False

    if len(beam) < max_size:
        beam.append(cand)
        beam.sort(key=_beam_sort_key, reverse=True)
        return True

    cand_key = _beam_sort_key(cand)
    clean_indices = [i for i, st in enumerate(beam) if _is_clean_stepping_stone(st)]
    prot_clean_idx = clean_indices[0] if len(clean_indices) == 1 else None
    hub_indices = [i for i, st in enumerate(beam) if st.has_hub]

    if _is_clean_stepping_stone(cand) and not clean_indices:
        worst_tail = min(range(1, len(beam)), key=lambda i: _beam_sort_key(beam[i]))
        beam[worst_tail] = cand
        beam.sort(key=_beam_sort_key, reverse=True)
        return True

    if cand.has_hub and (not cand.is_silent) and len(cand.circuit.edges) <= 38 and not hub_indices:
        slots = [i for i in range(1, len(beam)) if i != prot_clean_idx] or list(range(1, len(beam)))
        worst_tail = min(slots, key=lambda i: _beam_sort_key(beam[i]))
        beam[worst_tail] = cand
        beam.sort(key=_beam_sort_key, reverse=True)
        return True

    replaceable = [i for i in range(1, len(beam)) if i != prot_clean_idx] or list(range(1, len(beam)))
    worst_tail = min(replaceable, key=lambda i: _beam_sort_key(beam[i]))
    if cand_key > _beam_sort_key(beam[worst_tail]):
        beam[worst_tail] = cand
        beam.sort(key=_beam_sort_key, reverse=True)
        return True
    return False


def _make_initial_seed_circuits(adapter: CsdBoardAdapter, rng: random.Random) -> list[Circuit]:
    """Create symmetric domain-agnostic primitive wire seeds (including Y-junction midpoints)."""
    seeds: list[Circuit] = []
    in_coords = list(adapter.inputs.values())
    out_coords = list(adapter.outputs.values())
    all_ports = set(in_coords) | set(out_coords)
    w, h = adapter.width, adapter.height

    # Seed 1: P0 -> all outputs
    c1 = adapter.empty_circuit()
    occ: set[tuple[int, int]] = set(in_coords) | set(out_coords)
    for q in out_coords:
        p = bfs_shortest_path(w, h, in_coords[0], q, occ - {in_coords[0], q}, rng=rng)
        if p is None:
            p = bfs_shortest_path(w, h, in_coords[0], q, set(), rng=rng)
        if p:
            c1.edges.update(path_to_edges(p))
            occ.update(p)
    if c1.edges:
        seeds.append(c1)

    # Seed 2+: for multi-input tasks, symmetric Y-junctions merging pairs (P_a, P_b) at an
    # equal-distance interior midpoint before routing to Q0 (gives clean internal 2-input wires!)
    if len(in_coords) >= 2:
        pairs = [(0, 1)] if len(in_coords) == 2 else [(0, 1), (0, 2), (1, 2)]
        q0 = out_coords[0]
        for ia, ib in pairs:
            pa_c, pb_c = in_coords[ia], in_coords[ib]
            cp = adapter.empty_circuit()
            built = False
            # Try equal-distance interior merge cell near geometric midpoint when parities match
            if (pa_c[0] + pa_c[1]) % 2 == (pb_c[0] + pb_c[1]) % 2:
                mx = (pa_c[0] + pb_c[0]) // 2
                my = (pa_c[1] + pb_c[1]) // 2
                mid_cands = [
                    (x, y)
                    for y in range(h)
                    for x in range(w)
                    if (x, y) not in all_ports
                    and abs(x - pa_c[0]) + abs(y - pa_c[1]) == abs(x - pb_c[0]) + abs(y - pb_c[1])
                ]
                mid_cands.sort(key=lambda pt: (abs(pt[0] - mx) + abs(pt[1] - my), abs(pt[0] - q0[0]) + abs(pt[1] - q0[1])))
                for mid in mid_cands[:6]:
                    p_a = bfs_shortest_path(w, h, pa_c, mid, all_ports - {pa_c}, rng=rng)
                    if p_a is None:
                        continue
                    occ_m = all_ports | set(p_a)
                    p_b = bfs_shortest_path(w, h, pb_c, mid, occ_m - {pb_c, mid}, rng=rng)
                    if p_b is None or len(p_b) != len(p_a):
                        continue
                    occ_m2 = occ_m | set(p_b)
                    p_out = bfs_shortest_path(w, h, mid, q0, occ_m2 - {mid, q0}, rng=rng)
                    if p_out is None:
                        continue
                    cp.edges.update(path_to_edges(p_a))
                    cp.edges.update(path_to_edges(p_b))
                    cp.edges.update(path_to_edges(p_out))
                    built = True
                    break
            if not built:
                pa = bfs_shortest_path(w, h, pa_c, q0, set(), rng=rng)
                if pa:
                    cp.edges.update(path_to_edges(pa))
                    pb = bfs_shortest_path(w, h, pb_c, q0, set(pa[1:-1]), rng=rng)
                    if pb:
                        cp.edges.update(path_to_edges(pb))
            if cp.edges and all(cp.edges != s.edges for s in seeds):
                seeds.append(cp)

    return seeds


def _check_partial_output_locks_scalar(
    cand: Circuit,
    adapter: CsdBoardAdapter,
    eval_details: dict[str, Any],
    checked_port_sigs: set[tuple[frozenset[Edge], str]],
) -> tuple[frozenset[str], set[Edge]]:
    """For scalar ablation (Abl_NoCoalitionArchive), verify single-port full pass on 2-output tasks."""
    if len(adapter.output_ports) < 2:
        return frozenset(), set()
    viable_map = eval_details.get("viable_deltas", {})
    candidate_ports = [q for q in adapter.output_ports if len(viable_map.get(q, ())) > 0]
    if not candidate_ports:
        return frozenset(), set()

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


def _evaluate_circuit_full_for_beam_fusion(
    cand: Circuit,
    adapter: CsdBoardAdapter,
    baseline: TaskBaseline,
) -> EliteEntry | None:
    """In Abl_NoCoalitionArchive, gather 6-case probe profile for a top scalar beam member."""
    if adapter.remaining_calls < adapter.num_public_cases:
        return None
    case_results: dict[int, tuple[dict[str, list[int]], bool, float, dict[str, tuple[int, ...]]]] = {}
    try:
        for i in range(adapter.num_public_cases):
            res, ok, acc, vmap = adapter.probe_case(cand, i)
            case_results[i] = (res.outputs, ok, acc, vmap)
    except BudgetExceededError:
        return None
    return build_elite_from_full_probes(cand, adapter, baseline, case_results)


# ---------------------------------------------------------------------------
# Main Task Solver: solve_task_with_csd_workshop
# ---------------------------------------------------------------------------


def solve_task_with_csd_workshop(
    adapter: CsdBoardAdapter,
    workshop: CsdWorkshop,
    rng: random.Random,
    *,
    is_phase1: bool = False,
    round_gen: int = 0,
    record_registry: bool = True,
) -> tuple[Circuit, dict[str, Any]]:
    """Run CSD search (coalition archive + branch fusion + superopt compiler) strictly via adapter."""
    context = adapter.context
    cfg = workshop.config
    beam: list[BeamState] = []
    archive = CaseCoalitionArchive(max_niches=36)
    seen_edge_sigs: set[frozenset[Edge]] = set()
    checked_port_sigs: set[tuple[frozenset[Edge], str]] = set()
    tried_fusion_keys: set[tuple[Any, ...]] = set()
    ops_tried_this_task: set[str] = set()

    fusion_stats = {
        "fusion_triggers": 0,
        "fusion_candidates_evaluated": 0,
        "fusion_archive_inserts": 0,
        "fusion_solved": False,
        "fusion_solve_mode": "",
    }

    reserve_calls = 0
    if is_phase1 and cfg.use_compiled_motifs:
        reserve_calls = min(160, adapter.max_sim_calls // 18)

    # Calibrate 6-case empty baseline when coalition archive or branch fusion is enabled
    baseline: TaskBaseline | None = None
    if cfg.use_coalition_archive or cfg.use_branch_fusion:
        if adapter.remaining_calls > reserve_calls + adapter.num_public_cases:
            baseline = calibrate_task_baseline(adapter)

    best_overall: BeamState | None = None
    best_anchor_mean: float = 0.0

    def _eval_and_register(
        cand: Circuit,
        parent: BeamState | None,
        op_name: str,
        *,
        force_full: bool = False,
    ) -> tuple[BeamState | None, bool, bool, int]:
        """Evaluate cand under active mode; return (state, entered_beam, entered_archive, calls)."""
        nonlocal best_overall, best_anchor_mean
        has_hub, has_cycle, in_frac, dead_ratio = _structural_stats(cand)
        calls_before = adapter.sim_calls

        if cfg.use_coalition_archive and baseline is not None:
            try:
                ev = evaluate_candidate_coalition(
                    cand,
                    adapter,
                    baseline,
                    best_anchor_mean=best_anchor_mean,
                    force_full=force_full,
                )
            except BudgetExceededError:
                return None, False, False, adapter.sim_calls - calls_before

            calls_used = ev.calls_used
            if ev.anchor_active_bits > 0 and ev.anchor_mean_acc > best_anchor_mean:
                best_anchor_mean = ev.anchor_mean_acc

            if ev.elite is not None:
                el = ev.elite
                is_sil = el.output_active_bits == 0
                passed = el.public_passed
                # Rich coalition-aware scalar score for beam ordering
                pass_bonus = 0.08 * el.non_silent_pass_mask.bit_count()
                sub_bonus = 0.05 * el.pure_sub_mask.bit_count() if (el.silent_clean and el.has_hub) else 0.0
                sc = 2.0 if passed else (el.mean_acc + pass_bonus + sub_bonus - (SILENT_PENALTY if is_sil else 0.0))
                st = BeamState(
                    circuit=cand,
                    passed=passed,
                    eval_acc=el.mean_acc,
                    score=sc,
                    has_hub=has_hub,
                    has_cycle=has_cycle,
                    is_silent=is_sil,
                    in_connected_frac=in_frac,
                    dead_end_ratio=dead_ratio,
                    protected_edges=set(el.protected_edges),
                    solved_ports=el.solved_ports,
                    elite=el,
                )
                entered_arch = archive.insert(el)
                entered_beam = _insert_into_beam(beam, st)
            else:
                is_sil = ev.anchor_active_bits == 0
                sc = ev.anchor_mean_acc - (SILENT_PENALTY if is_sil else 0.0)
                st = BeamState(
                    circuit=cand,
                    passed=False,
                    eval_acc=ev.anchor_mean_acc,
                    score=sc,
                    has_hub=has_hub,
                    has_cycle=has_cycle,
                    is_silent=is_sil,
                    in_connected_frac=in_frac,
                    dead_end_ratio=dead_ratio,
                    protected_edges=set(parent.protected_edges) if parent else set(),
                    solved_ports=parent.solved_ports if parent else frozenset(),
                    elite=None,
                )
                entered_arch = False
                entered_beam = _insert_into_beam(beam, st)
        else:
            # Scalar evaluation mode (Abl_NoCoalitionArchive or primitive baseline)
            try:
                passed, acc, details = adapter.evaluate_public(cand, early_stop=True)
            except BudgetExceededError:
                return None, False, False, adapter.sim_calls - calls_before
            calls_used = adapter.sim_calls - calls_before
            active_bits = int(details.get("output_active_bits", 0))
            is_sil = active_bits == 0
            sc = 2.0 if passed else (acc - (SILENT_PENALTY if is_sil else 0.0))

            solved_ports = parent.solved_ports if parent else frozenset()
            prot_edges = set(parent.protected_edges) if parent else set()
            if passed:
                solved_ports = frozenset(adapter.output_ports)
                prot_edges = set(cand.edges)
            elif len(adapter.output_ports) >= 2:
                ns, np = _check_partial_output_locks_scalar(cand, adapter, details, checked_port_sigs)
                if len(ns) > len(solved_ports):
                    solved_ports = ns
                    prot_edges = np

            st = BeamState(
                circuit=cand,
                passed=passed,
                eval_acc=acc,
                score=sc,
                has_hub=has_hub,
                has_cycle=has_cycle,
                is_silent=is_sil,
                in_connected_frac=in_frac,
                dead_end_ratio=dead_ratio,
                protected_edges=prot_edges,
                solved_ports=solved_ports,
                elite=None,
            )
            entered_arch = False
            entered_beam = _insert_into_beam(beam, st)

        if best_overall is None or _beam_sort_key(st) > _beam_sort_key(best_overall):
            best_overall = st

        if record_registry:
            ops_tried_this_task.add(op_name)
            workshop.registry.record(
                op_name,
                calls_spent=calls_used,
                improved=(entered_beam or entered_arch or st.passed),
                solved=st.passed,
                context=context,
            )

        return st, entered_beam, entered_arch, calls_used

    # Evaluate initial seed circuits
    for init_c in _make_initial_seed_circuits(adapter, rng):
        if adapter.remaining_calls <= reserve_calls + 2:
            break
        sig = frozenset(init_c.edges)
        if sig in seen_edge_sigs:
            continue
        seen_edge_sigs.add(sig)
        st, _, _, _ = _eval_and_register(init_c, None, "prim_route_path", force_full=cfg.use_coalition_archive)
        if st is not None and st.passed:
            break

    if best_overall is None:
        empty = adapter.empty_circuit()
        return empty, {
            "public_passed": False,
            "best_public_acc": 0.0,
            "sim_calls": adapter.sim_calls,
            "compile_calls": 0,
            "edge_count": 0,
            "compiled_motifs_added": [],
            "solved_ports": [],
            "archive_stats": archive.summary_stats(),
            "fusion_stats": fusion_stats,
        }

    # Main CSD search loop
    stagnation = 0
    consecutive_skips = 0
    steps_since_fusion = 0
    pending_fusion_trigger = False
    loop_steps = 0
    max_loop_steps = int(adapter.max_sim_calls * 2.5)
    max_board_edges = int(adapter.width * adapter.height * 0.62)

    while (
        not best_overall.passed
        and adapter.remaining_calls > reserve_calls + 2
        and loop_steps < max_loop_steps
    ):
        loop_steps += 1
        steps_since_fusion += 1

        # -------------------------------------------------------------------
        # Trigger FuseSubgoalElitesOp when a new elite arrives or periodically
        # -------------------------------------------------------------------
        if (
            cfg.use_branch_fusion
            and baseline is not None
            and adapter.remaining_calls > reserve_calls + 10
            and (pending_fusion_trigger or steps_since_fusion >= 18)
        ):
            pending_fusion_trigger = False
            steps_since_fusion = 0

            if cfg.use_coalition_archive:
                fusion_pool = archive.unique_elites()
            else:
                # Abl_NoCoalitionArchive: build temporary elite profiles strictly for the 4-slot scalar beam
                fusion_pool = []
                for bst in beam:
                    if bst.elite is None and (bst.has_hub or bst.has_cycle or bst.solved_ports):
                        bst.elite = _evaluate_circuit_full_for_beam_fusion(bst.circuit, adapter, baseline)
                    if bst.elite is not None:
                        fusion_pool.append(bst.elite)

            if fusion_pool and adapter.remaining_calls > reserve_calls + 6:
                fusion_stats["fusion_triggers"] += 1
                f_cands = generate_fusion_candidates(
                    fusion_pool,
                    workshop.compiled_motifs if cfg.use_compiled_motifs else {},
                    adapter,
                    baseline,
                    rng,
                    tried_keys=tried_fusion_keys,
                    max_candidates=3,
                )
                for f_circ, f_mode in f_cands:
                    if best_overall.passed or adapter.remaining_calls <= reserve_calls + 2:
                        break
                    if not f_circ.edges or len(f_circ.edges) > max_board_edges:
                        continue
                    fsig = frozenset(f_circ.edges)
                    if fsig in seen_edge_sigs:
                        continue
                    seen_edge_sigs.add(fsig)
                    fusion_stats["fusion_candidates_evaluated"] += 1
                    st_f, _, ent_a, _ = _eval_and_register(
                        f_circ,
                        None,
                        "FuseSubgoalElitesOp",
                        force_full=cfg.use_coalition_archive,
                    )
                    if ent_a:
                        fusion_stats["fusion_archive_inserts"] += 1
                        pending_fusion_trigger = True
                    if st_f is not None and st_f.passed:
                        fusion_stats["fusion_solved"] = True
                        fusion_stats["fusion_solve_mode"] = f_mode
                        break
                if best_overall.passed:
                    break

        # Periodic diversity re-seed if beam stagnates (keeps slot 0 untouched)
        if (stagnation >= 190 or consecutive_skips >= 18) and len(beam) >= 2:
            fresh = adapter.empty_circuit()
            in_list = list(adapter.inputs.values())
            out_list = list(adapter.outputs.values())
            p_src = rng.choice(in_list)
            p_dst = rng.choice(out_list)
            p_wire = bfs_shortest_path(adapter.width, adapter.height, p_src, p_dst, set(), rng=rng)
            if p_wire:
                fresh.edges.update(path_to_edges(p_wire))
                if len(in_list) >= 2 and rng.random() < 0.5:
                    p_src2 = rng.choice([x for x in in_list if x != p_src])
                    p_wire2 = bfs_shortest_path(
                        adapter.width, adapter.height, p_src2, p_dst, set(p_wire[1:-1]), rng=rng
                    )
                    if p_wire2:
                        fresh.edges.update(path_to_edges(p_wire2))
            sig_f = frozenset(fresh.edges)
            if fresh.edges and sig_f not in seen_edge_sigs and adapter.remaining_calls > reserve_calls + 2:
                seen_edge_sigs.add(sig_f)
                st_r, _, _, _ = _eval_and_register(fresh, None, "prim_route_path")
                if st_r is not None:
                    beam[-1] = st_r
                    if st_r.passed:
                        break
            stagnation = 0
            consecutive_skips = 0

        # Choose parent: blend beam exploitation (55%) and CaseCoalitionArchive diversity (45%)
        parent_state: BeamState
        if cfg.use_coalition_archive and archive.niches and rng.random() < 0.45:
            sampled_el = archive.sample_parent(rng)
            assert sampled_el is not None
            parent_state = BeamState(
                circuit=sampled_el.circuit,
                passed=sampled_el.public_passed,
                eval_acc=sampled_el.mean_acc,
                score=sampled_el.mean_acc,
                has_hub=sampled_el.has_hub,
                has_cycle=sampled_el.has_cycle,
                is_silent=(sampled_el.output_active_bits == 0),
                in_connected_frac=1.0,
                dead_end_ratio=0.0,
                protected_edges=set(sampled_el.protected_edges),
                solved_ports=sampled_el.solved_ports,
                elite=sampled_el,
            )
        else:
            beam_weights = [4.0, 2.5, 1.5, 1.0][: len(beam)]
            parent_state = rng.choices(beam, weights=beam_weights, k=1)[0]

        if consecutive_skips >= 6:
            op_name = rng.choice(workshop.primitives.names)
        else:
            op_name = workshop.select_mutation_operator(rng)

        cand = workshop.apply_operator(
            op_name,
            parent_state.circuit,
            rng,
            protected_edges=parent_state.protected_edges if parent_state.protected_edges else None,
        )
        if cand is None or not cand.edges or len(cand.edges) > max_board_edges:
            consecutive_skips += 1
            stagnation += 1
            continue

        sig = frozenset(cand.edges)
        if sig in seen_edge_sigs:
            consecutive_skips += 1
            stagnation += 1
            continue
        seen_edge_sigs.add(sig)
        consecutive_skips = 0

        prev_best_key = _beam_sort_key(best_overall)
        st, entered_beam, entered_arch, _ = _eval_and_register(cand, parent_state, op_name)
        if st is None:
            break

        if entered_arch:
            pending_fusion_trigger = True

        if _beam_sort_key(best_overall) > prev_best_key or entered_arch:
            stagnation = 0
        else:
            stagnation += 1

    # -----------------------------------------------------------------------
    # Phase I post-solve learning: causal minimization + paid 2-pin superopt
    # -----------------------------------------------------------------------
    compiled_added: list[str] = []
    compile_calls = 0
    final_circuit = best_overall.circuit

    if is_phase1:
        if record_registry and ops_tried_this_task:
            workshop.registry.mark_task_tried(sorted(ops_tried_this_task))

        if best_overall.passed and cfg.use_compiled_motifs and adapter.remaining_calls > 12:
            min_c, min_calls = minimize_circuit_causally(
                best_overall.circuit,
                adapter,
                max_budget=COMPILE_BUDGET_CAP,
            )
            compile_calls += min_calls
            final_circuit = min_c

            # 1) Paid local Gen2 2-pin compositional superoptimization (on top of discovered Gen1 hub)
            base_hubs = [
                m
                for m in workshop.compiled_motifs.values()
                if m.motif_class == "superopt_hub" and len(m.in_pins) == 2 and not m.has_cycle
            ]
            so2_registered = False
            if round_gen >= 2 and base_hubs and adapter.remaining_calls > 12:
                so2_id = f"M{round_gen}_so2_{len(workshop.compiled_motifs)}"
                so2_motif, so2_calls, so2_stats = superoptimize_2pin_acyclic_circuit(
                    min_c, base_hubs, adapter, generation=round_gen, motif_id=so2_id
                )
                compile_calls += so2_calls
                workshop.superopt_attempts += so2_stats["attempts"]
                workshop.superopt_replaced += so2_stats["replaced"]
                workshop.superopt_calls += so2_stats["superopt_calls"]
                if so2_motif is not None and workshop.register_compiled_motif(so2_motif):
                    compiled_added.append(so2_motif.motif_id)
                    so2_registered = True

            # 2) StrippedCoreMotif (skip bloated acyclic core when compact 3x3 superopt_2pin succeeded)
            if not so2_registered:
                core_id = f"M{round_gen}_core_{len(workshop.compiled_motifs)}"
                core_motif = extract_stripped_core_motif(
                    min_c, generation=round_gen, motif_id=core_id
                )
                if core_motif is not None and workshop.register_compiled_motif(core_motif):
                    compiled_added.append(core_motif.motif_id)

            # 3) Factored + Paid Local Superoptimized 2-Pin Hub Motif
            hub_prefix = f"M{round_gen}_hub_{len(workshop.compiled_motifs)}"
            hub_motifs, hub_calls, so_stats = extract_factored_hub_motifs(
                min_c, adapter, generation=round_gen, id_prefix=hub_prefix
            )
            compile_calls += hub_calls
            workshop.superopt_attempts += so_stats["attempts"]
            workshop.superopt_replaced += so_stats["replaced"]
            workshop.superopt_calls += so_stats["superopt_calls"]
            for hm in hub_motifs:
                if workshop.register_compiled_motif(hm):
                    compiled_added.append(hm.motif_id)

    return final_circuit, {
        "public_passed": best_overall.passed,
        "best_public_acc": round(best_overall.eval_acc, 6),
        "best_score": round(best_overall.score, 6),
        "sim_calls": adapter.sim_calls,
        "compile_calls": compile_calls,
        "edge_count": len(final_circuit.edges),
        "compiled_motifs_added": compiled_added,
        "solved_ports": sorted(best_overall.solved_ports),
        "archive_stats": archive.summary_stats(),
        "fusion_stats": fusion_stats,
    }
