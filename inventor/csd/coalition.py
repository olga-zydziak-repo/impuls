"""Task baseline calibration, two-stage coalition evaluation, and CaseCoalitionArchive.

Purely domain-agnostic: operates strictly on anonymous port coordinates, paid probe_case
outputs, 128-bit activation vectors, and empirical accuracy deltas above the empty baseline.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from inventor.csd.adapter import CsdBoardAdapter
from inventor.csd.compiler import detect_cycle_info, max_in_deg
from inventor.csd.primitives import (
    active_nodes_of,
    backward_cone_edges,
    circuit_with_edges,
    node_distances_from_sources,
    prune_dead_ends_edges,
)
from judges.noga03_csd_judge import BudgetExceededError
from sim.grid import Circuit, Edge


def seq_to_lsb_bitint(seq: Sequence[int]) -> int:
    """Pack a 0/1 sequence into an integer with t=0 at bit 0 (LSB)."""
    val = 0
    for t, bit in enumerate(seq):
        if bit:
            val |= 1 << t
    return val


@dataclass(frozen=True)
class TaskBaseline:
    """Empirical per-case baseline calibrated via 6 paid probe_case(empty) calls."""

    empty_passed: tuple[bool, ...]
    empty_acc: tuple[float, ...]
    est_target_ones: tuple[int, ...]
    active_in_masks: tuple[int, ...]
    input_bitints: dict[str, tuple[int, ...]]
    anchors: tuple[int, int]
    other_cases: tuple[int, ...]
    non_silent_mask: int
    steps: int


def calibrate_task_baseline(adapter: CsdBoardAdapter) -> TaskBaseline:
    """Run one paid probe_case on the empty circuit for each of the 6 public inputs."""
    n_cases = adapter.num_public_cases
    steps = adapter.steps
    empty = adapter.empty_circuit()
    in_ports = sorted(adapter.input_ports)

    empty_passed: list[bool] = []
    empty_acc: list[float] = []
    est_ones: list[int] = []
    active_masks: list[int] = []

    input_bitints: dict[str, list[int]] = {p: [] for p in in_ports}
    for i in range(n_cases):
        inp = adapter.public_inputs[i]
        mask = 0
        for bit_idx, p in enumerate(in_ports):
            seq = inp[p]
            b_int = seq_to_lsb_bitint(seq)
            input_bitints[p].append(b_int)
            if b_int != 0:
                mask |= 1 << bit_idx
        active_masks.append(mask)

        if adapter.remaining_calls > 0:
            _, ok, acc, _ = adapter.probe_case(empty, i)
        else:
            ok, acc = False, 1.0
        empty_passed.append(ok)
        empty_acc.append(acc)
        est_ones.append(max(0, int(round((1.0 - acc) * steps))))

    non_silent = [i for i in range(n_cases) if not empty_passed[i]]
    non_silent_mask = 0
    for i in non_silent:
        non_silent_mask |= 1 << i

    # Choose 2 maximally diverse non-silent anchor cases:
    # - If different cases activate distinct input-port subsets, minimize Jaccard overlap so
    #   both sub-branches are preserved.
    # - If all non-silent cases share the exact same input-port subset (e.g. 1-input tasks),
    #   pick the first canonical non-silent case (index 0) + the densest differentiating case.
    unique_ns_masks = {active_masks[i] for i in non_silent}
    if len(non_silent) >= 2 and len(unique_ns_masks) == 1:
        a0 = non_silent[0]
        b0 = max(
            [i for i in non_silent if i != a0],
            key=lambda i: (est_ones[i], i < 4, -i),
        )
        anchors = (a0, b0)
    elif len(non_silent) >= 2:
        best_pair = (non_silent[0], non_silent[1])
        best_key: tuple[float, ...] | None = None
        for idx_a in range(len(non_silent)):
            for idx_b in range(idx_a + 1, len(non_silent)):
                a = non_silent[idx_a]
                b = non_silent[idx_b]
                ma, mb = active_masks[a], active_masks[b]
                inter = (ma & mb).bit_count()
                union = max(1, (ma | mb).bit_count())
                jaccard = inter / union
                union_cov = (ma | mb).bit_count()
                raw_diff = 0
                for p in in_ports:
                    raw_diff += (input_bitints[p][a] ^ input_bitints[p][b]).bit_count()
                struct_bonus = (1 if a < 4 else 0) + (1 if b < 4 else 0)
                density_score = min(est_ones[a], est_ones[b]) / max(1, steps)
                key = (
                    -jaccard,
                    float(union_cov),
                    float(struct_bonus),
                    density_score,
                    float(raw_diff),
                )
                if best_key is None or key > best_key:
                    best_key = key
                    best_pair = (a, b)
        anchors = best_pair
    elif len(non_silent) == 1:
        other = 0 if non_silent[0] != 0 else 1
        anchors = (non_silent[0], other)
    else:
        anchors = (0, 1)

    anchor_set = set(anchors)
    rem_non_silent = [i for i in non_silent if i not in anchor_set]
    rem_silent = [i for i in range(n_cases) if i not in anchor_set and i not in rem_non_silent]
    other_cases = tuple(rem_non_silent + rem_silent)

    return TaskBaseline(
        empty_passed=tuple(empty_passed),
        empty_acc=tuple(empty_acc),
        est_target_ones=tuple(est_ones),
        active_in_masks=tuple(active_masks),
        input_bitints={p: tuple(v) for p, v in input_bitints.items()},
        anchors=anchors,
        other_cases=other_cases,
        non_silent_mask=non_silent_mask,
        steps=steps,
    )


@dataclass
class EliteEntry:
    """Full 6-case behavioral profile of a candidate stored in CaseCoalitionArchive."""

    circuit: Circuit
    public_passed: bool
    pass_mask: int
    non_silent_pass_mask: int
    pure_sub_mask: int
    silent_clean: bool
    solved_ports: frozenset[str]
    protected_edges: set[Edge]
    viable_by_case: tuple[dict[str, tuple[int, ...]], ...]
    joint_viable: dict[str, tuple[int, ...]]
    out_bitints: dict[str, tuple[int, ...]]
    out_ones_by_case: dict[str, tuple[int, ...]]
    case_accs: tuple[float, ...]
    mean_acc: float
    has_hub: bool
    has_cycle: bool
    edge_count: int
    in_port_mask: int
    est_delay: dict[str, int]
    output_active_bits: int


def _connected_input_mask(circuit: Circuit) -> int:
    in_items = sorted(circuit.inputs.items())
    out_set = set(circuit.outputs.values())
    mask = 0
    for idx, (_, p_coord) in enumerate(in_items):
        dists = node_distances_from_sources(circuit.edges, [p_coord])
        if any(q in dists for q in out_set):
            mask |= 1 << idx
    return mask


def _estimate_port_delay(
    circuit: Circuit,
    port_name: str,
    viable_by_case: Sequence[Mapping[str, tuple[int, ...]]],
    baseline: TaskBaseline,
) -> int:
    """Estimate the output latency Delta of port_name from viable_deltas or graph path lengths."""
    q_coord = circuit.outputs[port_name]
    # 1) Vote over viable_deltas on non-silent passing cases
    counts: dict[int, int] = {}
    for i, vmap in enumerate(viable_by_case):
        if baseline.empty_passed[i]:
            continue
        ds = vmap.get(port_name, ())
        if ds and len(ds) <= 12:
            for d in ds:
                counts[d] = counts.get(d, 0) + 1
    if counts:
        best_d = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
        return best_d

    # 2) Fallback: shortest directed path length from any connected input port to q_coord
    in_coords = list(circuit.inputs.values())
    dists = node_distances_from_sources(circuit.edges, in_coords)
    if q_coord in dists:
        return dists[q_coord]
    return 1


def build_elite_from_full_probes(
    circuit: Circuit,
    adapter: CsdBoardAdapter,
    baseline: TaskBaseline,
    case_results: Mapping[int, tuple[dict[str, list[int]], bool, float, dict[str, tuple[int, ...]]]],
) -> EliteEntry:
    """Assemble an EliteEntry from a complete set of 6 paid probe_case outcomes."""
    n_cases = adapter.num_public_cases
    out_ports = sorted(adapter.output_ports)
    steps = adapter.steps

    pass_mask = 0
    non_silent_pass_mask = 0
    pure_sub_mask = 0
    silent_clean = True

    viable_by_case: list[dict[str, tuple[int, ...]]] = []
    case_accs: list[float] = []
    out_bitints: dict[str, list[int]] = {q: [] for q in out_ports}
    out_ones: dict[str, list[int]] = {q: [] for q in out_ports}
    total_active_bits = 0

    joint_sets: dict[str, set[int] | None] = {q: None for q in out_ports}

    for i in range(n_cases):
        outs_dict, ok, acc, vmap = case_results[i]
        viable_by_case.append(vmap)
        case_accs.append(acc)

        if ok:
            pass_mask |= 1 << i
            if not baseline.empty_passed[i]:
                non_silent_pass_mask |= 1 << i

        case_ones_sum = 0
        for q in out_ports:
            seq = outs_dict[q]
            b_int = seq_to_lsb_bitint(seq)
            ones = b_int.bit_count()
            out_bitints[q].append(b_int)
            out_ones[q].append(ones)
            case_ones_sum += ones
            total_active_bits += ones

            ds = set(vmap.get(q, ()))
            if joint_sets[q] is None:
                joint_sets[q] = ds
            else:
                joint_sets[q].intersection_update(ds)

        if baseline.empty_passed[i] and case_ones_sum > 0:
            silent_clean = False

        # Pure sub-implicant detection on non-silent cases:
        # acc - empty_acc = (TP - FP) / T; require >=2 emitted ones (or exact pass) and >=90% purity
        if not baseline.empty_passed[i] and case_ones_sum > 0:
            net_gain = (acc - baseline.empty_acc[i]) * steps
            avg_ones = case_ones_sum / max(1, len(out_ports))
            if ok or (avg_ones >= 2.0 and net_gain >= 1.5 and net_gain >= 0.90 * avg_ones):
                pure_sub_mask |= 1 << i

    joint_viable: dict[str, tuple[int, ...]] = {
        q: tuple(sorted(joint_sets[q])) if joint_sets[q] else () for q in out_ports
    }
    solved_ports = frozenset(q for q in out_ports if len(joint_viable[q]) > 0)
    public_passed = len(solved_ports) == len(out_ports)

    # Exact 0-cost physical cleanup: dead ends (unreachable from inputs or unable to reach outputs)
    # cannot affect any output bit in strictly directed Impuls physics.
    clean_edges = prune_dead_ends_edges(circuit.edges, adapter.inputs, adapter.outputs)
    clean_circuit = (
        circuit_with_edges(circuit, clean_edges)
        if clean_edges and len(clean_edges) < len(circuit.edges)
        else circuit
    )

    prot_edges: set[Edge] = set()
    if public_passed:
        prot_edges = set(clean_circuit.edges)
    elif len(out_ports) >= 2 and solved_ports:
        for q in solved_ports:
            prot_edges.update(backward_cone_edges(clean_circuit.edges, adapter.outputs[q]))

    has_hub = max_in_deg(list(clean_circuit.edges)) >= 3
    has_cycle, _ = (
        detect_cycle_info(list(clean_circuit.edges))
        if len(clean_circuit.edges) >= 4
        else (False, None)
    )
    in_port_mask = _connected_input_mask(clean_circuit)
    est_delay = {
        q: _estimate_port_delay(clean_circuit, q, viable_by_case, baseline) for q in out_ports
    }
    mean_acc = sum(case_accs) / max(1, len(case_accs))

    return EliteEntry(
        circuit=clean_circuit,
        public_passed=public_passed,
        pass_mask=pass_mask,
        non_silent_pass_mask=non_silent_pass_mask,
        pure_sub_mask=pure_sub_mask,
        silent_clean=silent_clean,
        solved_ports=solved_ports,
        protected_edges=prot_edges,
        viable_by_case=tuple(viable_by_case),
        joint_viable=joint_viable,
        out_bitints={q: tuple(v) for q, v in out_bitints.items()},
        out_ones_by_case={q: tuple(v) for q, v in out_ones.items()},
        case_accs=tuple(case_accs),
        mean_acc=mean_acc,
        has_hub=has_hub,
        has_cycle=has_cycle,
        edge_count=len(clean_circuit.edges),
        in_port_mask=in_port_mask,
        est_delay=est_delay,
        output_active_bits=total_active_bits,
    )


@dataclass
class TwoStageEvalResult:
    """Result of two-stage coalition evaluation (2 calls rejected or 6 calls promoted)."""

    promoted: bool
    calls_used: int
    anchor_mean_acc: float
    anchor_active_bits: int
    anchor_any_passed: bool
    elite: EliteEntry | None


def evaluate_candidate_coalition(
    circuit: Circuit,
    adapter: CsdBoardAdapter,
    baseline: TaskBaseline,
    *,
    best_anchor_mean: float,
    force_full: bool = False,
) -> TwoStageEvalResult:
    """Two-stage budgeted candidate evaluation: 1-2 call anchor screen, +4 calls ONLY if promising."""
    calls_before = adapter.sim_calls
    a_idx, b_idx = baseline.anchors
    out_ports = sorted(adapter.output_ports)
    steps = adapter.steps
    same_in_mask = baseline.active_in_masks[a_idx] == baseline.active_in_masks[b_idx]

    # Stage 1a: probe anchor_a (1 sim_call)
    res_a, ok_a, acc_a, viable_a = adapter.probe_case(circuit, a_idx)
    ones_a = sum(sum(seq) for seq in res_a.outputs.values())

    # Fast 1-call rejection on identical-port-mask tasks (e.g. 1-input tasks) when anchor_a is silent
    # or strictly worse than baseline with no pass and no viable port progress
    if not force_full and same_in_mask and not ok_a:
        delta_a = acc_a - baseline.empty_acc[a_idx]
        avg_ones_a = ones_a / max(1, len(out_ports))
        sub_a = (
            not baseline.empty_passed[a_idx]
            and avg_ones_a >= 2.0
            and delta_a * steps >= 1.5
            and delta_a * steps >= 0.88 * avg_ones_a
        )
        port_ok_a = len(out_ports) >= 2 and any(
            len(viable_a.get(q, ())) > 0 and sum(res_a.outputs[q]) > 0 for q in out_ports
        )
        if ones_a == 0 or (not sub_a and not port_ok_a and acc_a < best_anchor_mean - 0.005):
            return TwoStageEvalResult(
                promoted=False,
                calls_used=adapter.sim_calls - calls_before,
                anchor_mean_acc=acc_a,
                anchor_active_bits=ones_a,
                anchor_any_passed=False,
                elite=None,
            )

    if adapter.remaining_calls <= 0:
        return TwoStageEvalResult(
            promoted=False,
            calls_used=adapter.sim_calls - calls_before,
            anchor_mean_acc=acc_a,
            anchor_active_bits=ones_a,
            anchor_any_passed=ok_a,
            elite=None,
        )

    # Stage 1b: probe anchor_b (2nd sim_call)
    res_b, ok_b, acc_b, viable_b = adapter.probe_case(circuit, b_idx)
    ones_b = sum(sum(seq) for seq in res_b.outputs.values())

    anchor_active = ones_a + ones_b
    anchor_mean = 0.5 * (acc_a + acc_b)
    any_passed = ok_a or ok_b

    # Strict Stage 2 promotion criteria (prevents mediocre noise from burning 6 calls!)
    promote = force_full or any_passed

    if not promote and anchor_active > 0:
        for idx_c, acc_c, ones_c in ((a_idx, acc_a, ones_a), (b_idx, acc_b, ones_b)):
            if not baseline.empty_passed[idx_c] and ones_c > 0:
                delta_acc = acc_c - baseline.empty_acc[idx_c]
                avg_ones = ones_c / max(1, len(out_ports))
                if avg_ones >= 2.0 and delta_acc * steps >= 1.5 and delta_acc * steps >= 0.90 * avg_ones:
                    promote = True
                    break

    if not promote and anchor_active > 0 and len(out_ports) >= 2:
        for q in out_ports:
            q_ones = sum(res_a.outputs[q]) + sum(res_b.outputs[q])
            if q_ones > 0 and (set(viable_a.get(q, ())) & set(viable_b.get(q, ()))):
                promote = True
                break

    if not promote and anchor_active > 0 and anchor_mean > best_anchor_mean + 1e-6:
        promote = True

    if not promote or adapter.remaining_calls < len(baseline.other_cases):
        return TwoStageEvalResult(
            promoted=False,
            calls_used=adapter.sim_calls - calls_before,
            anchor_mean_acc=anchor_mean,
            anchor_active_bits=anchor_active,
            anchor_any_passed=any_passed,
            elite=None,
        )

    # Stage 2: probe remaining 4 cases (+4 sim_calls)
    case_results: dict[int, tuple[dict[str, list[int]], bool, float, dict[str, tuple[int, ...]]]] = {
        a_idx: (res_a.outputs, ok_a, acc_a, viable_a),
        b_idx: (res_b.outputs, ok_b, acc_b, viable_b),
    }
    try:
        for idx_c in baseline.other_cases:
            res_c, ok_c, acc_c, viable_c = adapter.probe_case(circuit, idx_c)
            case_results[idx_c] = (res_c.outputs, ok_c, acc_c, viable_c)
    except BudgetExceededError:
        return TwoStageEvalResult(
            promoted=False,
            calls_used=adapter.sim_calls - calls_before,
            anchor_mean_acc=anchor_mean,
            anchor_active_bits=anchor_active,
            anchor_any_passed=any_passed,
            elite=None,
        )

    elite = build_elite_from_full_probes(circuit, adapter, baseline, case_results)
    return TwoStageEvalResult(
        promoted=True,
        calls_used=adapter.sim_calls - calls_before,
        anchor_mean_acc=anchor_mean,
        anchor_active_bits=anchor_active,
        anchor_any_passed=any_passed,
        elite=elite,
    )


# ---------------------------------------------------------------------------
# CaseCoalitionArchive (MAP-Elites / Lexicase-inspired behavioral niche map)
# ---------------------------------------------------------------------------


@dataclass
class CaseCoalitionArchive:
    """Elite archive indexed by case pass bitmask, sub-implicant bucket, and structural flags.

    Prevents pure nonlinear half-branches (has_hub=True) from being evicted by linear wires
    sharing the same pass_mask, and keeps disjoint subgoals alive simultaneously for fusion.
    """

    max_niches: int = 36
    niches: dict[tuple[Any, ...], EliteEntry] = field(default_factory=dict)
    total_insertions: int = 0
    _seen_edge_sigs: set[frozenset[Edge]] = field(default_factory=set)

    def _niche_keys_for(self, entry: EliteEntry) -> list[tuple[Any, ...]]:
        keys: list[tuple[Any, ...]] = []
        compact_flag = 1 if entry.edge_count <= 28 else 0
        # 1) Pure nonlinear sub-implicant niche stratified by compactness so compact branches
        #    (<=28 edges, packable in 2D fusion) are never evicted by bloated 50-edge variants
        if (
            entry.silent_clean
            and entry.pure_sub_mask.bit_count() >= 2
            and entry.has_hub
            and not entry.has_cycle
        ):
            keys.append(
                (
                    "sub",
                    entry.non_silent_pass_mask,
                    entry.in_port_mask,
                    compact_flag,
                )
            )
        # 2) Passing-case / solved-port coalition niche
        if entry.non_silent_pass_mask != 0 or entry.solved_ports:
            keys.append(
                (
                    "pass",
                    entry.non_silent_pass_mask,
                    entry.solved_ports,
                    1 if entry.has_hub else 0,
                    1 if entry.has_cycle else 0,
                )
            )
        # 3) Stepping-stone niche stratified by (has_hub, has_cycle, in_port_mask)
        if entry.output_active_bits > 0:
            keys.append(
                (
                    "step",
                    1 if entry.has_hub else 0,
                    1 if entry.has_cycle else 0,
                    entry.in_port_mask,
                )
            )
        return keys

    def _entry_rank(self, e: EliteEntry, *, prefer_compact: bool = False) -> tuple[Any, ...]:
        if prefer_compact:
            return (
                1 if e.public_passed else 0,
                len(e.solved_ports),
                e.non_silent_pass_mask.bit_count(),
                1 if e.silent_clean else 0,
                e.pure_sub_mask.bit_count(),
                -(e.edge_count // 3),
                round(e.mean_acc, 4),
                -e.edge_count,
            )
        return (
            1 if e.public_passed else 0,
            len(e.solved_ports),
            e.non_silent_pass_mask.bit_count(),
            1 if e.silent_clean else 0,
            e.pure_sub_mask.bit_count(),
            round(e.mean_acc, 5),
            -e.edge_count,
        )

    def _niche_priority(self, key: tuple[Any, ...], entry: EliteEntry) -> tuple[Any, ...]:
        kind = key[0]
        is_compact_sub = kind == "sub" and len(key) >= 4 and key[3] == 1
        kind_prio = (
            4
            if (entry.solved_ports or is_compact_sub)
            else (3 if kind == "sub" else (2 if kind == "pass" else 1))
        )
        return (
            kind_prio,
            len(entry.solved_ports),
            entry.non_silent_pass_mask.bit_count(),
            entry.pure_sub_mask.bit_count(),
            round(entry.mean_acc, 4),
            -entry.edge_count,
        )

    def insert(self, entry: EliteEntry) -> bool:
        """Insert entry into matching behavioral niches; returns True if archive improved."""
        if entry.output_active_bits == 0 and not entry.public_passed:
            return False
        keys = self._niche_keys_for(entry)
        if not keys:
            return False

        # Insert into primary (most specific) niche key so one circuit doesn't monopolize slots
        primary_key = keys[0]
        inserted = False
        existing = self.niches.get(primary_key)
        pref_c = primary_key[0] == "sub"
        if existing is None or self._entry_rank(entry, prefer_compact=pref_c) > self._entry_rank(
            existing, prefer_compact=pref_c
        ):
            self.niches[primary_key] = entry
            inserted = True

        # Also update the passing-case niche if primary was "sub" and entry passes cases
        if len(keys) >= 2 and keys[0][0] == "sub" and keys[1][0] == "pass":
            ex2 = self.niches.get(keys[1])
            if ex2 is None or self._entry_rank(entry) > self._entry_rank(ex2):
                self.niches[keys[1]] = entry
                inserted = True

        if inserted:
            self.total_insertions += 1
            self._seen_edge_sigs.add(frozenset(entry.circuit.edges))
            self._enforce_capacity()
        return inserted

    def _enforce_capacity(self) -> None:
        while len(self.niches) > self.max_niches:
            worst_key = min(
                self.niches.keys(),
                key=lambda k: self._niche_priority(k, self.niches[k]),
            )
            del self.niches[worst_key]

    def unique_elites(self) -> list[EliteEntry]:
        seen: set[frozenset[Edge]] = set()
        out: list[EliteEntry] = []
        for entry in self.niches.values():
            sig = frozenset(entry.circuit.edges)
            if sig not in seen:
                seen.add(sig)
                out.append(entry)
        out.sort(key=self._entry_rank, reverse=True)
        return out

    def sample_parent(self, rng: random.Random) -> EliteEntry | None:
        if not self.niches:
            return None
        items = list(self.niches.items())
        weights: list[float] = []
        for key, entry in items:
            kind = key[0]
            w = 1.0
            if entry.solved_ports:
                w += 4.0 * len(entry.solved_ports)
            if kind == "sub":
                w += 3.0 + 0.5 * entry.pure_sub_mask.bit_count()
            elif kind == "pass":
                w += 2.5 + 0.6 * entry.non_silent_pass_mask.bit_count()
            if entry.has_hub:
                w += 0.6
            if entry.has_cycle:
                w += 0.5
            weights.append(w)
        chosen_key, chosen_entry = rng.choices(items, weights=weights, k=1)[0]
        del chosen_key
        return chosen_entry

    def summary_stats(self) -> dict[str, int]:
        n_sub = sum(1 for k in self.niches if k[0] == "sub")
        n_pass = sum(1 for k in self.niches if k[0] == "pass")
        n_step = sum(1 for k in self.niches if k[0] == "step")
        return {
            "active_niches": len(self.niches),
            "sub_niches": n_sub,
            "pass_niches": n_pass,
            "step_niches": n_step,
            "total_insertions": self.total_insertions,
        }
