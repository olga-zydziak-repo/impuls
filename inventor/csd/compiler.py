"""Paid causal minimization, paid local 2-pin superoptimization, and relocatable SpliceMotifOp.

STRICT HONESTY INVARIANT:
Zero manual 3-input symmetry contraction rules. Any compression of a factored 3-input
hub motif MUST come from enumerating small 3x3 2-pin candidate subgraphs and verifying
100% bit-for-bit behavioral equivalence via paid CsdBudgetedSimulator.run_sim calls.
"""

from __future__ import annotations

import hashlib
import itertools
import random
from collections import deque
from dataclasses import dataclass
from typing import Any, Sequence

from inventor.csd.adapter import CsdBoardAdapter
from inventor.csd.primitives import (
    ORTHO_DIRS,
    active_nodes_of,
    backward_cone_edges,
    bfs_shortest_path,
    circuit_with_edges,
    edge_set_to_adj,
    find_path_with_exact_length,
    node_distances_from_sources,
    path_to_edges,
    preserves_protected_cone,
    prune_dead_ends_edges,
)
from judges.noga03_csd_judge import BudgetExceededError
from sim.grid import Circuit, Coord, Edge


# ---------------------------------------------------------------------------
# D4 Grid Isometry Group (4 rotations x 2 reflections)
# ---------------------------------------------------------------------------


def _transform_pt(pt: Coord, rot: int, flip: bool) -> Coord:
    x, y = pt
    if flip:
        x = -x
    for _ in range(rot % 4):
        x, y = -y, x
    return (x, y)


def transform_motif_geometry(
    edges: Sequence[Edge],
    in_pins: Sequence[Coord],
    out_pins: Sequence[Coord],
    rot: int,
    flip: bool,
) -> tuple[tuple[Edge, ...], tuple[Coord, ...], tuple[Coord, ...], int, int]:
    """Apply a D4 isometry and translate bounding box back to origin (0, 0)."""
    raw_edges = [(_transform_pt(u, rot, flip), _transform_pt(v, rot, flip)) for u, v in edges]
    raw_in = [_transform_pt(p, rot, flip) for p in in_pins]
    raw_out = [_transform_pt(p, rot, flip) for p in out_pins]
    all_pts = [p for e in raw_edges for p in e] + raw_in + raw_out
    if not all_pts:
        return (), (), (), 0, 0
    min_x = min(p[0] for p in all_pts)
    min_y = min(p[1] for p in all_pts)
    max_x = max(p[0] for p in all_pts)
    max_y = max(p[1] for p in all_pts)

    norm_edges = tuple(
        sorted(((u[0] - min_x, u[1] - min_y), (v[0] - min_x, v[1] - min_y)) for u, v in raw_edges)
    )
    norm_in = tuple((p[0] - min_x, p[1] - min_y) for p in raw_in)
    norm_out = tuple((p[0] - min_x, p[1] - min_y) for p in raw_out)
    return norm_edges, norm_in, norm_out, (max_x - min_x + 1), (max_y - min_y + 1)


def d4_canonical_key(
    edges: Sequence[Edge],
    in_pins: Sequence[Coord],
    out_pins: Sequence[Coord],
    sync_offsets: Sequence[int],
    *,
    has_cycle: bool = False,
) -> str:
    """Compute a D4-isometry-invariant canonical digest for motif deduplication."""
    best: tuple[Any, ...] | None = None
    key_offsets = () if has_cycle else tuple(sync_offsets)
    for flip in (False, True):
        for rot in range(4):
            ne, ni, no, _, _ = transform_motif_geometry(edges, in_pins, out_pins, rot, flip)
            rep = (ne, ni, no, key_offsets)
            if best is None or rep < best:
                best = rep
    raw = repr(best).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


# ---------------------------------------------------------------------------
# CompiledMotif data structure
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CompiledMotif:
    """Relocatable pin-indexed subgraph motif extracted via causal minimization / superopt."""

    motif_id: str
    motif_class: str  # "stripped_core" or "superopt_hub" or "factored_hub"
    generation: int
    edges: tuple[Edge, ...]
    width: int
    height: int
    in_pins: tuple[Coord, ...]
    out_pins: tuple[Coord, ...]
    sync_offsets: tuple[int, ...]
    internal_walk_len: int
    has_cycle: bool
    has_hub: bool
    cycle_len: int | None
    canonical_key: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "motif_id": self.motif_id,
            "motif_class": self.motif_class,
            "generation": self.generation,
            "edge_count": len(self.edges),
            "bbox": [self.width, self.height],
            "in_pins": [list(p) for p in self.in_pins],
            "out_pins": [list(p) for p in self.out_pins],
            "sync_offsets": list(self.sync_offsets),
            "internal_walk_len": self.internal_walk_len,
            "has_cycle": self.has_cycle,
            "has_hub": self.has_hub,
            "cycle_len": self.cycle_len,
            "canonical_key": self.canonical_key,
        }


# ---------------------------------------------------------------------------
# Structural inspection helpers (pure graph theory)
# ---------------------------------------------------------------------------


def detect_cycle_info(edges: Sequence[Edge]) -> tuple[bool, int | None]:
    out_adj, _ = edge_set_to_adj(edges)
    nodes = sorted(active_nodes_of(edges))
    shortest_cycle: int | None = None
    for start in nodes:
        dist: dict[Coord, int] = {}
        q: deque[Coord] = deque()
        for nxt in out_adj.get(start, ()):
            dist[nxt] = 1
            q.append(nxt)
        while q:
            u = q.popleft()
            du = dist[u]
            if shortest_cycle is not None and du >= shortest_cycle:
                continue
            if u == start:
                shortest_cycle = du
                break
            for v in out_adj.get(u, ()):
                if v not in dist:
                    dist[v] = du + 1
                    q.append(v)
    return (shortest_cycle is not None), shortest_cycle


def max_in_deg(edges: Sequence[Edge]) -> int:
    deg: dict[Coord, int] = {}
    for _, v in edges:
        deg[v] = deg.get(v, 0) + 1
    return max(deg.values(), default=0)


def shortest_directed_dist(edges: Sequence[Edge], start: Coord, goal: Coord) -> int | None:
    if start == goal:
        return 0
    out_adj, _ = edge_set_to_adj(edges)
    dist: dict[Coord, int] = {start: 0}
    q: deque[Coord] = deque([start])
    while q:
        u = q.popleft()
        du = dist[u]
        for v in out_adj.get(u, ()):
            if v == goal:
                return du + 1
            if v not in dist:
                dist[v] = du + 1
                q.append(v)
    return None


def _all_simple_path_lengths(edges: Sequence[Edge], start: Coord, goal: Coord) -> list[int]:
    """Enumerate lengths of all simple directed paths from start to goal in a small acyclic patch."""
    out_adj, _ = edge_set_to_adj(edges)
    lengths: list[int] = []
    stack: list[tuple[Coord, set[Coord], int]] = [(start, {start}, 0)]
    while stack:
        cur, vis, d = stack.pop()
        if cur == goal:
            lengths.append(d)
            continue
        if d >= 10:
            continue
        for nxt in out_adj.get(cur, ()):
            if nxt not in vis:
                stack.append((nxt, vis | {nxt}, d + 1))
    return lengths


def _maximal_11_chains(
    edges: set[Edge],
    ports: set[Coord],
) -> list[list[Coord]]:
    out_adj, in_adj = edge_set_to_adj(edges)
    internal_11 = {
        n
        for n in active_nodes_of(edges)
        if len(in_adj.get(n, ())) == 1
        and len(out_adj.get(n, ())) == 1
        and n not in ports
    }
    chains: list[list[Coord]] = []
    visited: set[Coord] = set()
    for mid in sorted(internal_11):
        if mid in visited:
            continue
        cur = mid
        local = {cur}
        while True:
            prev = in_adj[cur][0]
            if prev in internal_11 and prev not in local:
                cur = prev
                local.add(cur)
            else:
                start = prev
                break
        chain = [start, cur]
        visited.add(cur)
        while True:
            nxt = out_adj[cur][0]
            chain.append(nxt)
            if nxt in internal_11 and nxt not in visited:
                visited.add(nxt)
                cur = nxt
            else:
                break
        chains.append(chain)
    return chains


# ---------------------------------------------------------------------------
# Paid Causal Minimization (Delta Debugging via CsdBoardAdapter)
# ---------------------------------------------------------------------------


def minimize_circuit_causally(
    circuit: Circuit,
    adapter: CsdBoardAdapter,
    *,
    max_budget: int = 320,
    case_order: Sequence[int] | None = None,
) -> tuple[Circuit, int]:
    """Minimize a solved circuit by paid delta debugging using CsdBudgetedSimulator."""
    start_calls = adapter.sim_calls
    cur = circuit_with_edges(circuit, set(circuit.edges))
    ports = set(cur.inputs.values()) | set(cur.outputs.values())

    def _can_spend() -> bool:
        return (adapter.sim_calls - start_calls) < max_budget and adapter.remaining_calls > 12

    def _check_passes(cand: Circuit) -> bool:
        try:
            ok, _, _ = adapter.evaluate_public(cand, case_order=case_order, early_stop=True)
            return ok
        except BudgetExceededError:
            return False

    pruned = prune_dead_ends_edges(cur.edges, cur.inputs, cur.outputs)
    if pruned != cur.edges and _can_spend():
        cand = circuit_with_edges(cur, pruned)
        if _check_passes(cand):
            cur = cand

    for _pass in range(2):
        before_edges = len(cur.edges)

        two_cycles = [
            (u, v) for (u, v) in sorted(cur.edges) if (v, u) in cur.edges and u < v
        ]
        for u, v in two_cycles:
            if not _can_spend():
                break
            if (u, v) not in cur.edges or (v, u) not in cur.edges:
                continue
            trial_edges = prune_dead_ends_edges(
                cur.edges - {(u, v), (v, u)}, cur.inputs, cur.outputs
            )
            if not trial_edges or len(trial_edges) >= len(cur.edges):
                continue
            cand = circuit_with_edges(cur, trial_edges)
            if _check_passes(cand):
                cur = cand

        # 2a2) Cancelling XOR fork-pair / merge-pair deletion (pure F2 graph reduction)
        oa_pair, ia_pair = edge_set_to_adj(cur.edges)
        for u_node, vs in sorted(oa_pair.items()):
            if len(vs) < 2 or not _can_spend():
                continue
            for i in range(len(vs)):
                for j in range(i + 1, len(vs)):
                    if not _can_spend():
                        break
                    e1, e2 = (u_node, vs[i]), (u_node, vs[j])
                    if e1 not in cur.edges or e2 not in cur.edges:
                        continue
                    trial_edges = prune_dead_ends_edges(
                        cur.edges - {e1, e2}, cur.inputs, cur.outputs
                    )
                    if not trial_edges or len(trial_edges) >= len(cur.edges):
                        continue
                    cand = circuit_with_edges(cur, trial_edges)
                    if _check_passes(cand):
                        cur = cand
                        break

        _, ia_pair = edge_set_to_adj(cur.edges)
        for v_node, us in sorted(ia_pair.items()):
            if len(us) < 2 or not _can_spend():
                continue
            for i in range(len(us)):
                for j in range(i + 1, len(us)):
                    if not _can_spend():
                        break
                    e1, e2 = (us[i], v_node), (us[j], v_node)
                    if e1 not in cur.edges or e2 not in cur.edges:
                        continue
                    trial_edges = prune_dead_ends_edges(
                        cur.edges - {e1, e2}, cur.inputs, cur.outputs
                    )
                    if not trial_edges or len(trial_edges) >= len(cur.edges):
                        continue
                    cand = circuit_with_edges(cur, trial_edges)
                    if _check_passes(cand):
                        cur = cand
                        break

        chains = sorted(_maximal_11_chains(cur.edges, ports), key=len, reverse=True)
        by_endpoints: dict[tuple[Coord, Coord], list[list[Coord]]] = {}
        for ch in chains:
            by_endpoints.setdefault((ch[0], ch[-1]), []).append(ch)
        for ch_list in by_endpoints.values():
            if len(ch_list) < 2:
                continue
            for i in range(len(ch_list)):
                for j in range(i + 1, len(ch_list)):
                    if not _can_spend():
                        break
                    pair_edges = set(path_to_edges(ch_list[i])) | set(path_to_edges(ch_list[j]))
                    if not pair_edges.issubset(cur.edges):
                        continue
                    trial_edges = prune_dead_ends_edges(
                        cur.edges - pair_edges, cur.inputs, cur.outputs
                    )
                    if not trial_edges or len(trial_edges) >= len(cur.edges):
                        continue
                    cand = circuit_with_edges(cur, trial_edges)
                    if _check_passes(cand):
                        cur = cand

        chains = sorted(_maximal_11_chains(cur.edges, ports), key=len, reverse=True)
        for chain in chains:
            if not _can_spend():
                break
            chain_edges = set(path_to_edges(chain))
            if not chain_edges.issubset(cur.edges):
                continue
            trial_edges = prune_dead_ends_edges(cur.edges - chain_edges, cur.inputs, cur.outputs)
            if not trial_edges or len(trial_edges) >= len(cur.edges):
                continue
            cand = circuit_with_edges(cur, trial_edges)
            if _check_passes(cand):
                cur = cand

        non_port_nodes = sorted(active_nodes_of(cur.edges) - ports)
        for v_node in non_port_nodes:
            if not _can_spend():
                break
            inc = {e for e in cur.edges if e[0] == v_node or e[1] == v_node}
            if len(inc) < 2:
                continue
            trial_edges = prune_dead_ends_edges(cur.edges - inc, cur.inputs, cur.outputs)
            if not trial_edges or len(trial_edges) >= len(cur.edges):
                continue
            cand = circuit_with_edges(cur, trial_edges)
            if _check_passes(cand):
                cur = cand

        for edge in sorted(cur.edges):
            if not _can_spend():
                break
            if edge not in cur.edges:
                continue
            trial_edges = prune_dead_ends_edges(cur.edges - {edge}, cur.inputs, cur.outputs)
            if not trial_edges:
                continue
            cand = circuit_with_edges(cur, trial_edges)
            if _check_passes(cand):
                cur = cand

        # 2f) Shorten meandering (1,1) chains inside the minimization pass to tighten bbox
        chains_mid = sorted(_maximal_11_chains(cur.edges, ports), key=len, reverse=True)
        for chain in chains_mid:
            if not _can_spend():
                break
            if len(chain) < 4:
                continue
            chain_edges = set(path_to_edges(chain))
            if not chain_edges.issubset(cur.edges):
                continue
            u, w_end = chain[0], chain[-1]
            old_len = len(chain) - 1
            if abs(u[0] - w_end[0]) + abs(u[1] - w_end[1]) >= old_len:
                continue
            rem = cur.edges - chain_edges
            blocked = active_nodes_of(rem) - {u, w_end}
            shorter = bfs_shortest_path(cur.width, cur.height, u, w_end, blocked)
            if shorter is not None and len(shorter) - 1 < old_len:
                cand = circuit_with_edges(cur, rem | set(path_to_edges(shorter)))
                if _check_passes(cand):
                    cur = cand

        if len(cur.edges) == before_edges:
            break

    chains_after = sorted(_maximal_11_chains(cur.edges, ports), key=len, reverse=True)
    for chain in chains_after:
        if not _can_spend():
            break
        if len(chain) < 4:
            continue
        chain_edges = set(path_to_edges(chain))
        if not chain_edges.issubset(cur.edges):
            continue
        u, w = chain[0], chain[-1]
        old_len = len(chain) - 1
        if abs(u[0] - w[0]) + abs(u[1] - w[1]) >= old_len:
            continue
        rem = cur.edges - chain_edges
        blocked = active_nodes_of(rem) - {u, w}
        shorter = bfs_shortest_path(cur.width, cur.height, u, w, blocked)
        if shorter is not None and len(shorter) - 1 < old_len:
            cand = circuit_with_edges(cur, rem | set(path_to_edges(shorter)))
            if _check_passes(cand):
                cur = cand

    return cur, adapter.sim_calls - start_calls


# ---------------------------------------------------------------------------
# Motif Extraction A: StrippedCoreMotif (contract external (1,1) leads)
# ---------------------------------------------------------------------------


def extract_stripped_core_with_ports(
    min_circuit: Circuit,
) -> tuple[CompiledMotif, tuple[str, ...], tuple[str, ...]] | None:
    """Extract stripped core motif along with the ordered input/output port names feeding its pins."""
    edges = set(min_circuit.edges)
    if not edges:
        return None
    out_adj, in_adj = edge_set_to_adj(edges)
    in_items = sorted(min_circuit.inputs.items())
    out_items = sorted(min_circuit.outputs.items())
    in_set = set(min_circuit.inputs.values())
    out_set = set(min_circuit.outputs.values())

    in_pins_raw: list[Coord] = []
    in_pin_names: list[str] = []
    in_lead_lens: list[int] = []
    stripped_edges: set[Edge] = set()

    for pname, p_pos in in_items:
        if not out_adj.get(p_pos):
            continue
        cur = p_pos
        lead_len = 0
        walk_edges: list[Edge] = []
        seen = {cur}
        while True:
            outs = out_adj.get(cur, [])
            ins = in_adj.get(cur, [])
            if len(outs) != 1 or len(ins) >= 2 or cur in out_set:
                break
            nxt = outs[0]
            if nxt in seen or nxt in in_set:
                break
            if len(in_adj.get(nxt, [])) >= 2:
                if len(in_adj.get(nxt, [])) >= 3:
                    break
                if nxt in in_pins_raw:
                    break
            walk_edges.append((cur, nxt))
            cur = nxt
            seen.add(cur)
            lead_len += 1
        in_pins_raw.append(cur)
        in_pin_names.append(pname)
        in_lead_lens.append(lead_len)
        stripped_edges.update(walk_edges)

    if not in_pins_raw:
        return None

    out_pins_raw: list[Coord] = []
    out_pin_names: list[str] = []
    for qname, q_pos in out_items:
        if not in_adj.get(q_pos):
            continue
        cur = q_pos
        seen = {cur}
        walk_edges = []
        while True:
            ins = in_adj.get(cur, [])
            outs = out_adj.get(cur, [])
            if cur == q_pos and len(outs) > 0:
                break
            if len(ins) != 1 or len(outs) >= 2 or cur in in_set or cur in in_pins_raw:
                break
            prev = ins[0]
            if prev in seen or prev in out_set:
                break
            walk_edges.append((prev, cur))
            cur = prev
            seen.add(cur)
        out_pins_raw.append(cur)
        out_pin_names.append(qname)
        stripped_edges.update(walk_edges)

    if not out_pins_raw:
        return None

    core_edges = edges - stripped_edges
    if not core_edges:
        return None

    core_edges = prune_dead_ends_edges(
        core_edges,
        {f"i{k}": p for k, p in enumerate(in_pins_raw)},
        {f"o{k}": p for k, p in enumerate(out_pins_raw)},
    )
    if not core_edges:
        return None

    norm_edges, norm_in, norm_out, bw, bh = transform_motif_geometry(
        sorted(core_edges), in_pins_raw, out_pins_raw, rot=0, flip=False
    )
    if not norm_edges or not norm_in or not norm_out:
        return None

    l0 = in_lead_lens[0]
    sync_offsets = tuple(l_i - l0 for l_i in in_lead_lens)
    walk_len = shortest_directed_dist(norm_edges, norm_in[0], norm_out[0])
    if walk_len is None:
        return None
    has_cycle, cycle_len = detect_cycle_info(norm_edges)
    has_hub = max_in_deg(norm_edges) >= 3
    ckey = d4_canonical_key(
        norm_edges, norm_in, norm_out, sync_offsets, has_cycle=has_cycle
    )

    motif = CompiledMotif(
        motif_id="tmp_core",
        motif_class="stripped_core",
        generation=0,
        edges=norm_edges,
        width=bw,
        height=bh,
        in_pins=norm_in,
        out_pins=norm_out,
        sync_offsets=sync_offsets,
        internal_walk_len=walk_len,
        has_cycle=has_cycle,
        has_hub=has_hub,
        cycle_len=cycle_len,
        canonical_key=ckey,
    )
    return motif, tuple(in_pin_names), tuple(out_pin_names)


def extract_stripped_core_motif(
    min_circuit: Circuit,
    *,
    generation: int,
    motif_id: str,
) -> CompiledMotif | None:
    """Contract external (1,1) lead-in/lead-out chains and extract a relocatable core motif."""
    res = extract_stripped_core_with_ports(min_circuit)
    if res is None:
        return None
    m, _, _ = res
    return CompiledMotif(
        motif_id=motif_id,
        motif_class="stripped_core",
        generation=generation,
        edges=m.edges,
        width=m.width,
        height=m.height,
        in_pins=m.in_pins,
        out_pins=m.out_pins,
        sync_offsets=m.sync_offsets,
        internal_walk_len=m.internal_walk_len,
        has_cycle=m.has_cycle,
        has_hub=m.has_hub,
        cycle_len=m.cycle_len,
        canonical_key=m.canonical_key,
    )


# ---------------------------------------------------------------------------
# Motif Extraction B: Paid Local 2-Pin Superoptimization (NO manual canonicalizer!)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Candidate2PinPatch:
    edges: tuple[Edge, ...]
    in_pins: tuple[Coord, Coord]
    out_pin: Coord
    sync_offset: int  # d(in_0 -> out) - d(in_1 -> out)
    d_in0: int
    d_in1: int
    width: int
    height: int
    canonical_key: str


_PATCH_3X3_CACHE: list[_Candidate2PinPatch] | None = None


def enumerate_3x3_2pin_hub_candidates() -> list[_Candidate2PinPatch]:
    """Pure graph enumeration of D4-unique connected acyclic 2-pin 3x3 subgraphs (4..6 edges)
    with an in_deg==3 hub at (1,1) and one completely free orthogonal exit neighbor (2,1).

    Sorted ascending by (edge_count, bbox_area, canonical_key).
    """
    global _PATCH_3X3_CACHE
    if _PATCH_3X3_CACHE is not None:
        return _PATCH_3X3_CACHE

    hub = (1, 1)
    exit_cell = (2, 1)  # kept strictly free so output can exit cleanly
    hub_preds = ((0, 1), (1, 0), (1, 2))
    base_hub_edges: tuple[Edge, ...] = tuple((p, hub) for p in hub_preds)

    # All directed orthogonal edges inside 3x3 that do NOT touch exit_cell, do NOT exit hub,
    # and do NOT enter hub (hub already has its 3 fixed incoming edges).
    extra_pool: list[Edge] = []
    for y in range(3):
        for x in range(3):
            u = (x, y)
            if u == hub or u == exit_cell:
                continue
            for dx, dy in ORTHO_DIRS:
                v = (x + dx, y + dy)
                if not (0 <= v[0] < 3 and 0 <= v[1] < 3):
                    continue
                if v == hub or v == exit_cell:
                    continue
                extra_pool.append((u, v))

    candidates: list[_Candidate2PinPatch] = []
    seen_keys: set[str] = set()

    # Enumerate 1..3 extra edges (total 4..6 edges)
    for extra_k in (1, 2, 3):
        for combo in itertools.combinations(extra_pool, extra_k):
            edge_set = set(base_hub_edges) | set(combo)
            # Reject 2-cycles quickly
            if any((v, u) in edge_set for u, v in edge_set):
                continue
            has_cyc, _ = detect_cycle_info(list(edge_set))
            if has_cyc:
                continue

            out_adj, in_adj = edge_set_to_adj(edge_set)
            nodes = active_nodes_of(edge_set)
            sources = sorted(n for n in nodes if len(in_adj.get(n, ())) == 0)
            if len(sources) != 2:
                continue
            # Every node must reach hub and be reachable from sources (no dead ends)
            pruned = prune_dead_ends_edges(
                edge_set,
                {"s0": sources[0], "s1": sources[1]},
                {"o0": hub},
            )
            if pruned != edge_set:
                continue

            # Compute all simple path lengths from each source to hub; require well-defined
            # arrival delay per source (all paths from source s to hub have identical length)
            l_a = _all_simple_path_lengths(list(edge_set), sources[0], hub)
            l_b = _all_simple_path_lengths(list(edge_set), sources[1], hub)
            if not l_a or not l_b:
                continue
            if len(set(l_a)) != 1 or len(set(l_b)) != 1:
                continue
            da, db = l_a[0], l_b[0]

            # Emit both pin orderings (s0, s1) and (s1, s0)
            for (p0, d0), (p1, d1) in (((sources[0], da), (sources[1], db)), ((sources[1], db), (sources[0], da))):
                sync_off = d0 - d1
                norm_e, norm_in, norm_out, bw, bh = transform_motif_geometry(
                    sorted(edge_set), (p0, p1), (hub,), rot=0, flip=False
                )
                ckey = d4_canonical_key(norm_e, norm_in, norm_out, (0, sync_off))
                if ckey in seen_keys:
                    continue
                seen_keys.add(ckey)
                candidates.append(
                    _Candidate2PinPatch(
                        edges=norm_e,
                        in_pins=(norm_in[0], norm_in[1]),
                        out_pin=norm_out[0],
                        sync_offset=sync_off,
                        d_in0=d0,
                        d_in1=d1,
                        width=bw,
                        height=bh,
                        canonical_key=ckey,
                    )
                )

    candidates.sort(key=lambda c: (len(c.edges), c.width * c.height, abs(c.sync_offset), c.canonical_key))
    _PATCH_3X3_CACHE = candidates
    return candidates


def _build_2pin_testbench(
    edges: Sequence[Edge],
    in_pins: tuple[Coord, Coord],
    out_pin: Coord,
    d_in0: int,
    d_in1: int,
    adapter: CsdBoardAdapter,
    *,
    rel_offset: int = 2,
) -> tuple[Circuit, int] | None:
    """Mount a 2-pin subgraph on adapter.empty_circuit() with P0 driving pin0 and pin1 at rel_offset.

    Enforces (L1 + d_in1) - (L0 + d_in0) == rel_offset so a single pulse train on P0
    probes all 4 input pairs (0,0), (1,0), (0,1), (1,1). Supports both exterior placement
    and pin-anchored placement (when pin0 lies inside an enclosed 2-arm fork cavity).
    """
    w, h = adapter.width, adapter.height
    in_names = sorted(adapter.inputs.keys())
    out_names = sorted(adapter.outputs.keys())
    p0_coord = adapter.inputs[in_names[0]]
    q0_coord = adapter.outputs[out_names[0]]
    sync_offset = d_in0 - d_in1  # L1 = L0 + sync_offset + rel_offset

    norm_e, norm_in, norm_out, bw, bh = transform_motif_geometry(
        list(edges), list(in_pins), [out_pin], rot=0, flip=False
    )
    if bw > w or bh > h:
        return None

    rng = random.Random(1337)
    cx_pref = max(0, min(w - bw, (w - bw) // 2))
    cy_pref = max(0, min(h - bh, (h - bh) // 2))

    # Pass 1: standard exterior placement; Pass 2: pin1 anchored directly on p0_coord (handles enclosed cavities)
    for anchor_pin1_on_p0 in (False, True):
        for flip in (False, True):
            for rot in range(4):
                me, mi, mo, obw, obh = transform_motif_geometry(norm_e, norm_in, norm_out, rot, flip)
                if obw > w or obh > h:
                    continue
                if anchor_pin1_on_p0:
                    dx0 = p0_coord[0] - mi[1][0]
                    dy0 = p0_coord[1] - mi[1][1]
                    if not (0 <= dx0 and dx0 + obw <= w and 0 <= dy0 and dy0 + obh <= h):
                        continue
                    anchors: list[Coord] = [(dx0, dy0)]
                else:
                    anchors = [
                        (dx, dy)
                        for dy in range(h - obh + 1)
                        for dx in range(w - obw + 1)
                    ]
                    anchors.sort(key=lambda a: abs(a[0] - cx_pref) + abs(a[1] - cy_pref))
                    anchors = anchors[:20]

                for dx, dy in anchors:
                    placed_e = [((u[0] + dx, u[1] + dy), (v[0] + dx, v[1] + dy)) for u, v in me]
                    pin0 = (mi[0][0] + dx, mi[0][1] + dy)
                    pin1 = (mi[1][0] + dx, mi[1][1] + dy)
                    opin = (mo[0][0] + dx, mo[0][1] + dy)
                    pnodes = active_nodes_of(placed_e)
                    if q0_coord in pnodes or pin0 == pin1 or opin in (pin0, pin1):
                        continue
                    if not anchor_pin1_on_p0 and p0_coord in pnodes:
                        continue
                    if anchor_pin1_on_p0 and (p0_coord != pin1 or pin0 == p0_coord):
                        continue

                    occ = set(pnodes) | {p0_coord, q0_coord}
                    out_path = bfs_shortest_path(w, h, opin, q0_coord, occ - {opin, q0_coord})
                    if out_path is None:
                        continue
                    occ.update(out_path)

                    manh0 = abs(p0_coord[0] - pin0[0]) + abs(p0_coord[1] - pin0[1])
                    manh1 = abs(p0_coord[0] - pin1[0]) + abs(p0_coord[1] - pin1[1])

                    if anchor_pin1_on_p0:
                        # L1 == 0 => L0 = -sync_offset - rel_offset = d_in1 - d_in0 - rel_offset
                        l0 = -sync_offset - rel_offset
                        if l0 < manh0 or (l0 - manh0) % 2 != 0:
                            continue
                        p0_path = find_path_with_exact_length(
                            w, h, p0_coord, pin0, l0, occ - {p0_coord, pin0}, rng, trials=6
                        )
                        if p0_path is None:
                            continue
                        cand = adapter.empty_circuit()
                        cand.edges.update(placed_e)
                        cand.edges.update(path_to_edges(out_path))
                        cand.edges.update(path_to_edges(p0_path))
                        total_delay = l0 + d_in0 + (len(out_path) - 1)
                        return cand, total_delay

                    l0_min = max(manh0, manh1 - sync_offset - rel_offset)
                    if (l0_min - manh0) % 2 != 0:
                        l0_min += 1
                    l1_min = l0_min + sync_offset + rel_offset
                    if (l1_min - manh1) % 2 != 0:
                        continue

                    for extra in (0, 2, 4):
                        l0 = l0_min + extra
                        l1 = l0 + sync_offset + rel_offset
                        p0_path = find_path_with_exact_length(
                            w, h, p0_coord, pin0, l0, occ - {p0_coord, pin0}, rng, trials=4
                        )
                        if p0_path is None:
                            continue
                        occ_with_p0 = occ | set(p0_path)
                        p1_path = find_path_with_exact_length(
                            w, h, p0_coord, pin1, l1, occ_with_p0 - {p0_coord, pin1}, rng, trials=4
                        )
                        if p1_path is None:
                            continue

                        cand = adapter.empty_circuit()
                        cand.edges.update(placed_e)
                        cand.edges.update(path_to_edges(out_path))
                        cand.edges.update(path_to_edges(p0_path))
                        cand.edges.update(path_to_edges(p1_path))
                        total_delay = l0 + d_in0 + (len(out_path) - 1)
                        return cand, total_delay
    return None


def _run_2pin_signature(
    test_circuit: Circuit,
    total_delay: int,
    adapter: CsdBoardAdapter,
) -> tuple[int, ...] | None:
    """Spend 1 paid run_sim call to measure delay-normalized truth-table response on Q0."""
    steps = adapter.steps
    in_names = sorted(adapter.inputs.keys())
    out_names = sorted(adapter.outputs.keys())
    p0_name = in_names[0]
    q0_name = out_names[0]

    # Pulse train covering (0,0), (1,0), (0,1), and (1,1) at +2 relative offset
    probe_pulses = (2, 12, 14, 26, 28, 30, 42, 46, 54, 56, 62, 64, 66)
    p0_sig = [0] * steps
    for t in probe_pulses:
        if t < steps:
            p0_sig[t] = 1
    signals: dict[str, list[int]] = {name: [0] * steps for name in in_names}
    signals[p0_name] = p0_sig

    res = adapter.run_sim(test_circuit, signals, record_frames=False)
    q_out = res.outputs[q0_name]
    window_len = 80
    if total_delay + window_len >= steps:
        window_len = max(0, steps - total_delay - 1)
    if window_len < 40:
        return None
    # Verify no pre-delay spurious output
    if any(q_out[t] != 0 for t in range(min(total_delay, steps))):
        return None
    return tuple(q_out[total_delay : total_delay + window_len])


def _build_cone_ref_signature(
    min_circuit: Circuit,
    n0: Coord,
    fork: Coord,
    hub: Coord,
    arm_len: int,
    adapter: CsdBoardAdapter,
) -> tuple[tuple[int, ...], int] | None:
    """Measure ref signature directly from min_circuit's backward cone into hub (1 paid run_sim).

    Handles enclosed cavities, shared-prefix forks, and fork == n0 cleanly without any
    manual graph canonicalization.
    """
    cone = backward_cone_edges(min_circuit.edges, hub)
    if not cone:
        return None
    in_names = sorted(adapter.inputs.keys())
    out_names = sorted(adapter.outputs.keys())
    q0_name = out_names[0]
    q0_coord = adapter.outputs[q0_name]
    w, h = adapter.width, adapter.height

    cone_nodes = active_nodes_of(cone)
    connected_ins = [p for p in in_names if adapter.inputs[p] in cone_nodes]
    if not connected_ins:
        return None

    # Route hub -> q0_coord cleanly (preferring original path from min_circuit if still clear)
    orig_out = bfs_shortest_path(w, h, hub, q0_coord, (cone_nodes - {hub, q0_coord}))
    if orig_out is None:
        return None

    bench = adapter.empty_circuit()
    bench.edges.update(cone)
    bench.edges.update(path_to_edges(orig_out))
    out_len = len(orig_out) - 1

    # Determine arrival delays of pin0 (via n0) and pin1 (via fork) at hub
    steps = adapter.steps
    probe_pulses = (2, 12, 14, 26, 28, 30, 42, 46, 54, 56, 62, 64, 66)

    if len(connected_ins) == 1:
        p0_name = connected_ins[0]
        p0_coord = adapter.inputs[p0_name]
        d_n0 = shortest_directed_dist(list(cone), p0_coord, n0)
        d_fork = shortest_directed_dist(list(cone), p0_coord, fork)
        if d_n0 is None or d_fork is None:
            return None
        d_hub_0 = d_n0 + 1
        d_hub_1 = d_fork + arm_len
        rel_offset = d_hub_1 - d_hub_0
        if rel_offset == 0 or rel_offset % 2 != 0 or abs(rel_offset) > 8:
            return None
        total_delay = d_hub_0 + out_len
        signals: dict[str, list[int]] = {name: [0] * steps for name in in_names}
        for t in probe_pulses:
            if t < steps:
                signals[p0_name][t] = 1
    else:
        # Two input ports drive cone: find which port drives n0 and which drives fork
        d_by_p = {p: node_distances_from_sources(cone, [adapter.inputs[p]]) for p in connected_ins}
        p_n0_cands = [p for p in connected_ins if n0 in d_by_p[p]]
        p_fk_cands = [p for p in connected_ins if fork in d_by_p[p]]
        if not p_n0_cands or not p_fk_cands:
            return None
        p_a = p_n0_cands[0]
        p_b = next((p for p in p_fk_cands if p != p_a), p_fk_cands[0])
        if p_a == p_b:
            d_hub_0 = d_by_p[p_a][n0] + 1
            d_hub_1 = d_by_p[p_a][fork] + arm_len
            rel_offset = d_hub_1 - d_hub_0
            if rel_offset == 0 or rel_offset % 2 != 0 or abs(rel_offset) > 8:
                return None
            total_delay = d_hub_0 + out_len
            signals = {name: [0] * steps for name in in_names}
            for t in probe_pulses:
                if t < steps:
                    signals[p_a][t] = 1
        else:
            d_hub_0 = d_by_p[p_a][n0] + 1
            d_hub_1 = d_by_p[p_b][fork] + arm_len
            rel_offset = 2
            # Shift p_b input pulses so pin1 arrives at hub at +rel_offset relative to pin0
            # arrival_1 = t_b + d_hub_1 == t_a + d_hub_0 + rel_offset => t_b = t_a + (d_hub_0 - d_hub_1 + rel_offset)
            t_shift = d_hub_0 - d_hub_1 + rel_offset
            base_shift = max(0, -t_shift)
            total_delay = base_shift + d_hub_0 + out_len
            signals = {name: [0] * steps for name in in_names}
            for t in probe_pulses:
                ta = t + base_shift
                tb = ta + t_shift
                if 0 <= ta < steps:
                    signals[p_a][ta] = 1
                if 0 <= tb < steps:
                    signals[p_b][tb] = 1

    res = adapter.run_sim(bench, signals, record_frames=False)
    q_out = res.outputs[q0_name]
    window_len = min(80, max(0, steps - total_delay - 1))
    if window_len < 40:
        return None
    if any(q_out[t] != 0 for t in range(min(total_delay, steps))):
        return None
    sig = tuple(q_out[total_delay : total_delay + window_len])
    if sum(sig) == 0:
        return None
    return sig, rel_offset


def superoptimize_2pin_hub_motif(
    raw_edges: set[Edge],
    in_pins: tuple[Coord, Coord],
    out_pin: Coord,
    d_in0: int,
    d_in1: int,
    adapter: CsdBoardAdapter,
    *,
    min_circuit: Circuit | None = None,
    max_candidates: int = 8,
) -> tuple[tuple[Edge, ...], tuple[Coord, Coord], Coord, int, int, bool, int]:
    """Paid local superoptimization of a 2-pin 3-input-hub subgraph.

    Measures the raw motif's behavior in 1 paid simulation (via standalone testbench or
    backward cone of min_circuit when enclosed), then tests up to max_candidates enumerated
    3x3 2-pin subgraphs (sorted ascending by edge count) via paid equivalence simulations.
    Accepts the smallest candidate with 100% identical normalized I/O response.

    Returns: (edges, in_pins, out_pin, d_in0, d_in1, was_superoptimized, sim_calls_spent).
    """
    calls_before = adapter.sim_calls
    raw_tuple = tuple(sorted(raw_edges))
    if adapter.remaining_calls < 3:
        return raw_tuple, in_pins, out_pin, d_in0, d_in1, False, 0

    ref_sig: tuple[int, ...] | None = None
    rel_offset = 2

    if in_pins[0] != in_pins[1]:
        ref_bench = _build_2pin_testbench(
            raw_tuple, in_pins, out_pin, d_in0, d_in1, adapter, rel_offset=rel_offset
        )
        if ref_bench is not None:
            try:
                ref_sig = _run_2pin_signature(ref_bench[0], ref_bench[1], adapter)
            except BudgetExceededError:
                return raw_tuple, in_pins, out_pin, d_in0, d_in1, False, adapter.sim_calls - calls_before

    if (ref_sig is None or sum(ref_sig) == 0) and min_circuit is not None and adapter.remaining_calls >= 3:
        try:
            cone_res = _build_cone_ref_signature(
                min_circuit, in_pins[0], in_pins[1], out_pin, d_in1, adapter
            )
            if cone_res is not None:
                ref_sig, rel_offset = cone_res
        except BudgetExceededError:
            return raw_tuple, in_pins, out_pin, d_in0, d_in1, False, adapter.sim_calls - calls_before

    if ref_sig is None or sum(ref_sig) == 0:
        return raw_tuple, in_pins, out_pin, d_in0, d_in1, False, adapter.sim_calls - calls_before

    all_cands = enumerate_3x3_2pin_hub_candidates()
    tested = 0
    for cand in all_cands:
        if tested >= max_candidates or adapter.remaining_calls <= 2:
            break
        if len(cand.edges) > len(raw_edges) and in_pins[0] != in_pins[1]:
            break
        bench = _build_2pin_testbench(
            cand.edges,
            cand.in_pins,
            cand.out_pin,
            cand.d_in0,
            cand.d_in1,
            adapter,
            rel_offset=rel_offset,
        )
        if bench is None:
            continue
        tested += 1
        try:
            cand_sig = _run_2pin_signature(bench[0], bench[1], adapter)
        except BudgetExceededError:
            break
        if cand_sig is None:
            continue
        min_len = min(len(ref_sig), len(cand_sig))
        if min_len >= 40 and ref_sig[:min_len] == cand_sig[:min_len]:
            return (
                cand.edges,
                cand.in_pins,
                cand.out_pin,
                cand.d_in0,
                cand.d_in1,
                True,
                adapter.sim_calls - calls_before,
            )

    return raw_tuple, in_pins, out_pin, d_in0, d_in1, False, adapter.sim_calls - calls_before


def _find_shortest_symmetric_fork_in_graph(
    edges: set[Edge],
    n1: Coord,
    n2: Coord,
    hub: Coord,
) -> tuple[Coord, list[Coord], list[Coord]] | None:
    """Find the lowest common ancestor F in edges having equal-length disjoint paths to n1 and n2."""
    _, in_adj = edge_set_to_adj(edges)

    def _bwd_paths(start: Coord, max_d: int = 12) -> dict[Coord, list[Coord]]:
        paths: dict[Coord, list[Coord]] = {start: [start]}
        q: deque[Coord] = deque([start])
        while q:
            cur = q.popleft()
            p_cur = paths[cur]
            if len(p_cur) - 1 >= max_d:
                continue
            for prev in in_adj.get(cur, ()):
                if prev == hub or prev in paths:
                    continue
                paths[prev] = [prev] + p_cur
                q.append(prev)
        return paths

    p1_map = _bwd_paths(n1)
    p2_map = _bwd_paths(n2)
    common = sorted(
        set(p1_map.keys()) & set(p2_map.keys()),
        key=lambda node: len(p1_map[node]) + len(p2_map[node]),
    )
    for fork in common:
        arm1 = p1_map[fork]
        arm2 = p2_map[fork]
        if len(arm1) != len(arm2):
            continue
        if set(arm1[1:]) & set(arm2[1:]):
            continue
        return fork, arm1 + [hub], arm2 + [hub]
    return None


def extract_factored_hub_motifs(
    min_circuit: Circuit,
    adapter: CsdBoardAdapter,
    *,
    generation: int,
    id_prefix: str,
) -> tuple[list[CompiledMotif], int, dict[str, int]]:
    """Factor trace-equivalent 3-input hubs and compress via paid local 2-pin superoptimization."""
    edges = set(min_circuit.edges)
    _, in_adj = edge_set_to_adj(edges)
    hubs = [v for v, preds in sorted(in_adj.items()) if len(preds) >= 3]
    superopt_stats = {"attempts": 0, "replaced": 0, "superopt_calls": 0}
    if not hubs or adapter.remaining_calls <= 2:
        return [], 0, superopt_stats

    best_inp = max(
        adapter.public_inputs,
        key=lambda inp: sum(sum(seq) for seq in inp.values()),
    )
    calls_before = adapter.sim_calls
    try:
        res = adapter.run_sim(min_circuit, best_inp, record_frames=True)
    except BudgetExceededError:
        return [], adapter.sim_calls - calls_before, superopt_stats

    if res.active_frames is None:
        return [], adapter.sim_calls - calls_before, superopt_stats

    traces: dict[Coord, int] = {}
    for t, frame in enumerate(res.active_frames):
        bit = 1 << t
        for coord in frame:
            traces[coord] = traces.get(coord, 0) | bit

    motifs: list[CompiledMotif] = []
    seen_keys: set[str] = set()

    for hub in hubs:
        preds = sorted(in_adj[hub])
        by_trace: dict[int, list[Coord]] = {}
        for p in preds:
            tr = traces.get(p, 0)
            if tr != 0:
                by_trace.setdefault(tr, []).append(p)

        pair_traces = [tr for tr, grp in by_trace.items() if len(grp) >= 2]
        if not pair_traces:
            continue

        for p_tr in pair_traces:
            n1, n2 = by_trace[p_tr][0], by_trace[p_tr][1]
            other_preds = [p for p in preds if traces.get(p, 0) != p_tr and traces.get(p, 0) != 0]
            if not other_preds:
                continue
            n0 = other_preds[0]

            fork_info = _find_shortest_symmetric_fork_in_graph(edges, n1, n2, hub)
            if fork_info is None:
                continue
            fork, arm1, arm2 = fork_info

            raw_sub_edges = {(n0, hub)} | set(path_to_edges(arm1)) | set(path_to_edges(arm2))
            arm_len = len(arm1) - 1

            superopt_stats["attempts"] += 1
            opt_edges, opt_in, opt_out, d0, d1, was_opt, so_calls = superoptimize_2pin_hub_motif(
                raw_sub_edges,
                (n0, fork),
                hub,
                1,
                arm_len,
                adapter,
                min_circuit=min_circuit,
            )
            superopt_stats["superopt_calls"] += so_calls
            if was_opt:
                superopt_stats["replaced"] += 1
            elif opt_in[0] == opt_in[1]:
                # Cannot emit a 2-pin motif if superopt could not decouple fork == n0
                continue

            sync_offsets = (0, d0 - d1)
            norm_edges, norm_in, norm_out, bw, bh = transform_motif_geometry(
                opt_edges, opt_in, (opt_out,), rot=0, flip=False
            )
            ckey = d4_canonical_key(norm_edges, norm_in, norm_out, sync_offsets)
            if ckey in seen_keys:
                continue
            seen_keys.add(ckey)
            motifs.append(
                CompiledMotif(
                    motif_id=f"{id_prefix}_{len(motifs)}",
                    motif_class="superopt_hub" if was_opt else "factored_hub",
                    generation=generation,
                    edges=norm_edges,
                    width=bw,
                    height=bh,
                    in_pins=norm_in,
                    out_pins=norm_out,
                    sync_offsets=sync_offsets,
                    internal_walk_len=d0,
                    has_cycle=False,
                    has_hub=True,
                    cycle_len=None,
                    canonical_key=ckey,
                )
            )

    return motifs, adapter.sim_calls - calls_before, superopt_stats


# ---------------------------------------------------------------------------
# Motif Extraction C: Paid Local Gen2 2-Pin Compositional Superoptimization
# ---------------------------------------------------------------------------


def _enumerate_3x3_bypass_extensions(
    base_hub: CompiledMotif,
) -> list[_Candidate2PinPatch]:
    """Enumerate acyclic 3x3 2-pin bypass extensions built on top of a discovered 2-pin hub motif.

    Pure graph enumeration: places base_hub inside 3x3 with its hub at (1,1) and exit edge
    (1,1) -> (2,1), then adds a single 2-edge bypass path through one free cell in 3x3 into (2,1)
    such that all simple directed paths from each input pin to (2,1) have identical length.
    """
    if len(base_hub.in_pins) != 2 or len(base_hub.out_pins) != 1 or base_hub.has_cycle:
        return []
    if base_hub.width > 3 or base_hub.height > 3:
        return []

    # Locate an orientation of base_hub that fits in 3x3 with out_pin at (1,1) and (2,1) free
    hub = (1, 1)
    exit_cell = (2, 1)
    anchored: tuple[tuple[Edge, ...], Coord, Coord] | None = None
    for me, mi, mo, bw, bh in get_d4_orientations(base_hub):
        dx = hub[0] - mo[0][0]
        dy = hub[1] - mo[0][1]
        shifted_e = tuple(sorted(((u[0] + dx, u[1] + dy), (v[0] + dx, v[1] + dy)) for u, v in me))
        shifted_nodes = active_nodes_of(shifted_e)
        if not all(0 <= x < 3 and 0 <= y < 3 for x, y in shifted_nodes):
            continue
        if exit_cell in shifted_nodes:
            continue
        p0 = (mi[0][0] + dx, mi[0][1] + dy)
        p1 = (mi[1][0] + dx, mi[1][1] + dy)
        anchored = (shifted_e, p0, p1)
        break
    if anchored is None:
        return []

    base_e, p0_base, p1_base = anchored
    base_nodes = active_nodes_of(base_e)
    free_cells = [
        (x, y)
        for y in range(3)
        for x in range(3)
        if (x, y) not in base_nodes and (x, y) != exit_cell
    ]
    exit_neighbors = {
        (exit_cell[0] + dx, exit_cell[1] + dy)
        for dx, dy in ORTHO_DIRS
        if 0 <= exit_cell[0] + dx < 3 and 0 <= exit_cell[1] + dy < 3
    }

    candidates: list[_Candidate2PinPatch] = []
    seen_keys: set[str] = set()

    for mid in free_cells:
        if mid not in exit_neighbors:
            continue
        for dx, dy in ORTHO_DIRS:
            src = (mid[0] + dx, mid[1] + dy)
            if src not in base_nodes or src == hub:
                continue
            ext_edges = set(base_e) | {(hub, exit_cell), (src, mid), (mid, exit_cell)}
            has_cyc, _ = detect_cycle_info(list(ext_edges))
            if has_cyc:
                continue
            l0 = _all_simple_path_lengths(list(ext_edges), p0_base, exit_cell)
            l1 = _all_simple_path_lengths(list(ext_edges), p1_base, exit_cell)
            if not l0 or not l1 or len(set(l0)) != 1 or len(set(l1)) != 1:
                continue
            d0, d1 = l0[0], l1[0]
            for (pa, da), (pb, db) in (((p0_base, d0), (p1_base, d1)), ((p1_base, d1), (p0_base, d0))):
                sync_off = da - db
                norm_e, norm_in, norm_out, bw, bh = transform_motif_geometry(
                    sorted(ext_edges), (pa, pb), (exit_cell,), rot=0, flip=False
                )
                ckey = d4_canonical_key(norm_e, norm_in, norm_out, (0, sync_off))
                if ckey in seen_keys:
                    continue
                seen_keys.add(ckey)
                candidates.append(
                    _Candidate2PinPatch(
                        edges=norm_e,
                        in_pins=(norm_in[0], norm_in[1]),
                        out_pin=norm_out[0],
                        sync_offset=sync_off,
                        d_in0=da,
                        d_in1=db,
                        width=bw,
                        height=bh,
                        canonical_key=ckey,
                    )
                )

    candidates.sort(key=lambda c: (len(c.edges), c.width * c.height, abs(c.sync_offset), c.canonical_key))
    return candidates


def _build_two_port_testbench(
    edges: Sequence[Edge],
    in_pins: tuple[Coord, Coord],
    out_pin: Coord,
    d_in0: int,
    d_in1: int,
    adapter: CsdBoardAdapter,
) -> tuple[Circuit, int] | None:
    """Mount a 2-pin acyclic patch on a 2-input board (P0->pin0, P1->pin1, out_pin->Q0) with exact sync."""
    in_names = sorted(adapter.inputs.keys())
    out_names = sorted(adapter.outputs.keys())
    if len(in_names) < 2 or not out_names:
        return None
    w, h = adapter.width, adapter.height
    p0_c = adapter.inputs[in_names[0]]
    p1_c = adapter.inputs[in_names[1]]
    q0_c = adapter.outputs[out_names[0]]
    all_ports = set(adapter.inputs.values()) | set(adapter.outputs.values())
    sync_off = d_in0 - d_in1  # L1 - L0 == d_in0 - d_in1
    rng = random.Random(2026)

    for flip in (False, True):
        for rot in range(4):
            me, mi, mo, bw, bh = transform_motif_geometry(edges, in_pins, (out_pin,), rot, flip)
            if bw > w or bh > h:
                continue
            anchors = [(dx, dy) for dy in range(h - bh + 1) for dx in range(w - bw + 1)]
            cx, cy = (w - bw) // 2, (h - bh) // 2
            anchors.sort(key=lambda a: abs(a[0] - cx) + abs(a[1] - cy))
            for dx, dy in anchors[:18]:
                placed_e = [((u[0] + dx, u[1] + dy), (v[0] + dx, v[1] + dy)) for u, v in me]
                pin0 = (mi[0][0] + dx, mi[0][1] + dy)
                pin1 = (mi[1][0] + dx, mi[1][1] + dy)
                opin = (mo[0][0] + dx, mo[0][1] + dy)
                pnodes = active_nodes_of(placed_e)
                if pnodes & all_ports:
                    continue

                manh0 = abs(p0_c[0] - pin0[0]) + abs(p0_c[1] - pin0[1])
                manh1 = abs(p1_c[0] - pin1[0]) + abs(p1_c[1] - pin1[1])
                l0_min = max(manh0, manh1 - sync_off)
                if (l0_min - manh0) % 2 != 0:
                    l0_min += 1
                l1_min = l0_min + sync_off
                if l1_min < manh1 or (l1_min - manh1) % 2 != 0:
                    continue

                occ = set(pnodes) | all_ports
                out_path = bfs_shortest_path(w, h, opin, q0_c, occ - {opin, q0_c})
                if out_path is None:
                    continue
                occ_o = occ | set(out_path)
                for extra in (0, 2):
                    l0 = l0_min + extra
                    l1 = l1_min + extra
                    pa = find_path_with_exact_length(w, h, p0_c, pin0, l0, occ_o - {p0_c, pin0}, rng, trials=4)
                    if pa is None:
                        continue
                    occ_a = occ_o | set(pa)
                    pb = find_path_with_exact_length(w, h, p1_c, pin1, l1, occ_a - {p1_c, pin1}, rng, trials=4)
                    if pb is None:
                        continue
                    cand = adapter.empty_circuit()
                    cand.edges.update(placed_e)
                    cand.edges.update(path_to_edges(out_path))
                    cand.edges.update(path_to_edges(pa))
                    cand.edges.update(path_to_edges(pb))
                    total_delay = l0 + d_in0 + (len(out_path) - 1)
                    return cand, total_delay
    return None


def _run_two_port_signature(
    test_circuit: Circuit,
    total_delay: int,
    adapter: CsdBoardAdapter,
) -> tuple[int, ...] | None:
    """Measure 2-input truth-table signature (covering all 4 bit pairs) in 1 paid run_sim call."""
    steps = adapter.steps
    in_names = sorted(adapter.inputs.keys())
    out_names = sorted(adapter.outputs.keys())
    if len(in_names) < 2 or not out_names:
        return None
    p0_name, p1_name = in_names[0], in_names[1]
    q0_name = out_names[0]

    signals: dict[str, list[int]] = {name: [0] * steps for name in in_names}
    # Covers (1,0) at 4,20,36; (0,1) at 8,24,40; (1,1) at 12,28,44,52; (0,0) elsewhere
    for t in (4, 12, 20, 28, 36, 44, 52):
        if t < steps:
            signals[p0_name][t] = 1
    for t in (8, 12, 24, 28, 40, 44, 52):
        if t < steps:
            signals[p1_name][t] = 1

    res = adapter.run_sim(test_circuit, signals, record_frames=False)
    q_out = res.outputs[q0_name]
    window_len = min(72, max(0, steps - total_delay - 1))
    if window_len < 56:
        return None
    if any(q_out[t] != 0 for t in range(min(total_delay, steps))):
        return None
    return tuple(q_out[total_delay : total_delay + window_len])


def superoptimize_2pin_acyclic_circuit(
    min_circuit: Circuit,
    base_hub_motifs: Sequence[CompiledMotif],
    adapter: CsdBoardAdapter,
    *,
    generation: int,
    motif_id: str,
) -> tuple[CompiledMotif | None, int, dict[str, int]]:
    """Paid local Gen2 superoptimization: compress a solved 2-input acyclic circuit into a
    3x3 bypass extension of an already-discovered 2-pin hub motif via paid equivalence checks.
    """
    stats = {"attempts": 0, "replaced": 0, "superopt_calls": 0}
    in_names = sorted(adapter.inputs.keys())
    out_names = sorted(adapter.outputs.keys())
    if len(in_names) != 2 or len(out_names) != 1 or not base_hub_motifs:
        return None, 0, stats
    has_cyc, _ = detect_cycle_info(list(min_circuit.edges))
    if has_cyc or len(min_circuit.edges) <= 10 or adapter.remaining_calls < 6:
        return None, 0, stats

    # Reference delay from P0/P1 to Q0 in min_circuit
    q0_c = adapter.outputs[out_names[0]]
    d_p0 = shortest_directed_dist(list(min_circuit.edges), adapter.inputs[in_names[0]], q0_c)
    d_p1 = shortest_directed_dist(list(min_circuit.edges), adapter.inputs[in_names[1]], q0_c)
    if d_p0 is None or d_p1 is None:
        return None, 0, stats
    ref_delay = min(d_p0, d_p1)

    calls_before = adapter.sim_calls
    try:
        ref_sig = _run_two_port_signature(min_circuit, ref_delay, adapter)
    except BudgetExceededError:
        stats["superopt_calls"] = adapter.sim_calls - calls_before
        return None, adapter.sim_calls - calls_before, stats
    if ref_sig is None or sum(ref_sig) == 0:
        stats["superopt_calls"] = adapter.sim_calls - calls_before
        return None, adapter.sim_calls - calls_before, stats

    stats["attempts"] = 1
    # Enumerate bypass extensions of the smallest discovered 2-pin hub motif
    hub_sorted = sorted(base_hub_motifs, key=lambda m: (len(m.edges), m.width * m.height))
    cands = _enumerate_3x3_bypass_extensions(hub_sorted[0])
    for cand in cands[:6]:
        if adapter.remaining_calls <= 2:
            break
        bench = _build_two_port_testbench(
            cand.edges, cand.in_pins, cand.out_pin, cand.d_in0, cand.d_in1, adapter
        )
        if bench is None:
            continue
        try:
            cand_sig = _run_two_port_signature(bench[0], bench[1], adapter)
        except BudgetExceededError:
            break
        if cand_sig is None:
            continue
        mlen = min(len(ref_sig), len(cand_sig))
        if mlen >= 56 and ref_sig[:mlen] == cand_sig[:mlen]:
            stats["replaced"] = 1
            stats["superopt_calls"] = adapter.sim_calls - calls_before
            sync_offsets = (0, cand.sync_offset)
            norm_e, norm_in, norm_out, bw, bh = transform_motif_geometry(
                cand.edges, cand.in_pins, (cand.out_pin,), rot=0, flip=False
            )
            ckey = d4_canonical_key(norm_e, norm_in, norm_out, sync_offsets)
            motif = CompiledMotif(
                motif_id=motif_id,
                motif_class="superopt_2pin",
                generation=generation,
                edges=norm_e,
                width=bw,
                height=bh,
                in_pins=norm_in,
                out_pins=norm_out,
                sync_offsets=sync_offsets,
                internal_walk_len=cand.d_in0,
                has_cycle=False,
                has_hub=True,
                cycle_len=None,
                canonical_key=ckey,
            )
            return motif, adapter.sim_calls - calls_before, stats

    stats["superopt_calls"] = adapter.sim_calls - calls_before
    return None, adapter.sim_calls - calls_before, stats


# ---------------------------------------------------------------------------
# General Relocatable Graph-Rewriting Operator: SpliceMotifOp (CSD-enhanced)
# ---------------------------------------------------------------------------

_D4_CACHE: dict[str, list[tuple[tuple[Edge, ...], tuple[Coord, ...], tuple[Coord, ...], int, int]]] = {}


def get_d4_orientations(
    motif: CompiledMotif,
) -> list[tuple[tuple[Edge, ...], tuple[Coord, ...], tuple[Coord, ...], int, int]]:
    cached = _D4_CACHE.get(motif.canonical_key)
    if cached is not None:
        return cached
    out = [
        transform_motif_geometry(motif.edges, motif.in_pins, motif.out_pins, rot, flip)
        for flip in (False, True)
        for rot in range(4)
    ]
    if len(_D4_CACHE) < 1024:
        _D4_CACHE[motif.canonical_key] = out
    return out


def _find_directed_spans(
    edges: set[Edge],
    length: int,
    *,
    protected_edges: set[Edge],
    protected_nodes: set[Coord],
    rng: random.Random,
    max_spans: int = 8,
) -> list[list[Coord]]:
    if length <= 0:
        return []
    if length == 1:
        unprot = [
            list(e)
            for e in edges
            if e not in protected_edges and e[0] not in protected_nodes and e[1] not in protected_nodes
        ]
        if len(unprot) <= max_spans:
            rng.shuffle(unprot)
            return unprot
        return rng.sample(unprot, k=max_spans)

    out_adj, _ = edge_set_to_adj(edges)
    starts = [n for n in out_adj.keys() if n not in protected_nodes]
    rng.shuffle(starts)
    spans: list[list[Coord]] = []
    for start in starts[: max_spans * 3]:
        if len(spans) >= max_spans:
            break
        path = [start]
        ok = True
        for _ in range(length):
            u = path[-1]
            cands = [
                v
                for v in out_adj.get(u, ())
                if v not in path and (u, v) not in protected_edges and v not in protected_nodes
            ]
            if not cands:
                ok = False
                break
            path.append(rng.choice(cands))
        if ok:
            spans.append(path)
    return spans


def connect_pin_path(
    width: int,
    height: int,
    src: Coord,
    pin: Coord,
    *,
    target_len: int | None,
    blocked: set[Coord],
    rng: random.Random,
    avoid_edges: set[Edge] | None = None,
) -> list[Coord] | None:
    """Connect src -> pin with exact target_len when parity permits, falling back to shortest BFS."""
    if src == pin:
        return [src] if (target_len is None or target_len == 0) else None
    if target_len is not None and target_len >= 0:
        exact = find_path_with_exact_length(
            width,
            height,
            src,
            pin,
            target_len,
            blocked,
            rng,
            avoid_edges=avoid_edges,
            trials=3,
        )
        if exact is not None:
            return exact
    return bfs_shortest_path(width, height, src, pin, blocked, rng=rng, avoid_edges=avoid_edges)


def apply_splice_motif_op(
    motif: CompiledMotif,
    circuit: Circuit,
    rng: random.Random,
    *,
    protected_edges: set[Edge] | None = None,
) -> Circuit | None:
    """Apply a compiled relocatable motif via In-line path splice or Stage/bridge splice.

    Enhancements over baseline:
    - Extended same-source temporal phase offsets taus = (0, 2, -2, 4, -4) in BOTH Mode 1 and Mode 2.
    - When protected_edges is non-empty (multi-output partial lock), preferentially taps s0
      from internal nodes of the protected cone (~0.65) while forbidding incoming edges to
      protected_nodes.
    """
    prot = protected_edges or set()
    prot_nodes = active_nodes_of(prot)
    w, h = circuit.width, circuit.height
    in_coords = list(circuit.inputs.values())
    out_coords = list(circuit.outputs.values())
    all_ports = set(in_coords) | set(out_coords)
    in_set = set(in_coords)

    chord_len = (
        abs(motif.out_pins[0][0] - motif.in_pins[0][0])
        + abs(motif.out_pins[0][1] - motif.in_pins[0][1])
        if (motif.in_pins and motif.out_pins)
        else 0
    )
    can_inline = bool(circuit.edges) and len(motif.out_pins) == 1 and 1 <= chord_len <= 4
    prefer_inline = can_inline and (
        (chord_len == 1 and rng.random() < 0.56)
        or (motif.has_cycle and rng.random() < 0.65)
        or rng.random() < 0.34
    )

    cached_orients = list(get_d4_orientations(motif))
    rng.shuffle(cached_orients)

    dist_from_ins = node_distances_from_sources(circuit.edges, in_coords)
    dist_by_in = {p: node_distances_from_sources(circuit.edges, [p]) for p in in_coords}
    circuit_has_cycle, _ = (
        detect_cycle_info(list(circuit.edges)) if len(circuit.edges) >= 4 else (False, None)
    )
    async_mode = circuit_has_cycle or motif.has_cycle or (rng.random() < 0.35)

    # -----------------------------------------------------------------------
    # Mode 1: In-line path splice
    # -----------------------------------------------------------------------
    if prefer_inline:
        spans = _find_directed_spans(
            circuit.edges,
            chord_len,
            protected_edges=prot,
            protected_nodes=prot_nodes,
            rng=rng,
            max_spans=8,
        )
        for span in spans:
            a, b = span[0], span[-1]
            span_dx, span_dy = b[0] - a[0], b[1] - a[1]
            span_edges = set(path_to_edges(span))
            base_edges = circuit.edges - span_edges
            base_nodes = active_nodes_of(base_edges)
            d_a = dist_from_ins.get(a)
            a_sources = [p for p in in_coords if a in dist_by_in[p]]
            primary_src = a_sources[0] if len(a_sources) == 1 else None

            for me, mi, mo, _, _ in cached_orients:
                u0, w0 = mi[0], mo[0]
                if (w0[0] - u0[0], w0[1] - u0[1]) != (span_dx, span_dy):
                    continue
                dx = a[0] - u0[0]
                dy = a[1] - u0[1]

                placed_edges = [
                    ((p[0] + dx, p[1] + dy), (q[0] + dx, q[1] + dy)) for p, q in me
                ]
                placed_in = [(p[0] + dx, p[1] + dy) for p in mi]
                placed_nodes = active_nodes_of(placed_edges)

                if not all(0 <= x < w and 0 <= y < h for x, y in placed_nodes):
                    continue
                if placed_nodes & prot_nodes:
                    continue
                internal_new = placed_nodes - {a, b} - set(placed_in[1:])
                if internal_new & (base_nodes | all_ports):
                    continue
                extra_in_conflict = (set(placed_in[1:]) & (base_nodes - in_set)) - {a, b}
                if extra_in_conflict:
                    continue

                new_edges = set(base_edges) | set(placed_edges)
                occupied = base_nodes | placed_nodes | all_ports | prot_nodes

                wire_ok = True
                for k in range(1, len(placed_in)):
                    pin_k = placed_in[k]
                    other_ins = [p for p in in_coords if p != primary_src]
                    if other_ins and rng.random() < 0.85:
                        src_k = rng.choice(other_ins)
                    elif in_coords and rng.random() < 0.85:
                        src_k = rng.choice(in_coords)
                    else:
                        pool = [n for n in (base_nodes | in_set) if n != pin_k and n != b]
                        if not pool:
                            wire_ok = False
                            break
                        src_k = rng.choice(pool)

                    src_delay = 0 if src_k in in_set else dist_from_ins.get(src_k, 0)
                    target_len: int | None = None
                    if (
                        d_a is not None
                        and not async_mode
                        and abs(motif.sync_offsets[k]) <= 6
                    ):
                        tau = (
                            rng.choice((0, 2, -2, 4, -4))
                            if (src_k == primary_src or len(in_coords) == 1)
                            else 0
                        )
                        cand_len = d_a + motif.sync_offsets[k] + tau - src_delay
                        if cand_len >= 0:
                            target_len = cand_len

                    blocked = occupied - {src_k, pin_k}
                    path_k = connect_pin_path(
                        w, h, src_k, pin_k, target_len=target_len, blocked=blocked, rng=rng
                    )
                    if path_k is None:
                        wire_ok = False
                        break
                    new_edges.update(path_to_edges(path_k))
                    occupied.update(path_k)

                if (
                    wire_ok
                    and new_edges != circuit.edges
                    and preserves_protected_cone(circuit.edges, new_edges, prot)
                ):
                    return circuit_with_edges(circuit, new_edges)

    # -----------------------------------------------------------------------
    # Mode 2: Stage / bridge splice (place motif on free cells, connect pins)
    # -----------------------------------------------------------------------
    fresh_prob = 0.60 if (not prot and len(motif.edges) >= 14) else 0.35
    keep_existing = bool(circuit.edges) and (bool(prot) or rng.random() >= fresh_prob)
    base_edges = set(circuit.edges) if keep_existing else set(prot)
    base_nodes = active_nodes_of(base_edges)

    max_orients = 4 if prot else 3
    n_anchors = 8 if prot else 5
    for me, mi, mo, bw, bh in cached_orients[:max_orients]:
        if bw > w or bh > h:
            continue

        anchors: list[Coord] = [
            (rng.randrange(w - bw + 1), rng.randrange(h - bh + 1)) for _ in range(n_anchors)
        ]
        for dx, dy in anchors:
            placed_edges = [((p[0] + dx, p[1] + dy), (q[0] + dx, q[1] + dy)) for p, q in me]
            placed_in = [(p[0] + dx, p[1] + dy) for p in mi]
            placed_out = [(p[0] + dx, p[1] + dy) for p in mo]
            placed_nodes = active_nodes_of(placed_edges)

            if placed_nodes & prot_nodes:
                continue
            internal = placed_nodes - set(placed_in) - set(placed_out)
            if internal & (base_nodes | all_ports):
                continue
            if (set(placed_in) & (base_nodes - in_set)) or (set(placed_out) & base_nodes):
                continue

            new_edges = set(base_edges) | set(placed_edges)
            occupied = base_nodes | placed_nodes | all_ports | prot_nodes

            chosen_srcs: list[Coord] = []
            avail_ins = list(in_coords)
            rng.shuffle(avail_ins)
            prot_internal = [n for n in prot_nodes if n not in out_coords and n not in in_set]
            active_non_out = [n for n in base_nodes if n not in out_coords and n not in placed_nodes]

            for k in range(len(placed_in)):
                if k == 0 and prot_internal and rng.random() < 0.65:
                    # Non-destructive tap from protected cone (e.g. loop exit or hub output)
                    chosen_srcs.append(rng.choice(prot_internal))
                elif k == 0 and active_non_out and rng.random() < 0.35:
                    chosen_srcs.append(rng.choice(active_non_out))
                elif k < len(avail_ins) and (not active_non_out or rng.random() < 0.78):
                    chosen_srcs.append(avail_ins[k])
                elif active_non_out and rng.random() < 0.50:
                    chosen_srcs.append(rng.choice(active_non_out))
                else:
                    chosen_srcs.append(rng.choice(in_coords))

            s0, u0 = chosen_srcs[0], placed_in[0]
            s0_base_d = 0 if s0 in in_set else dist_from_ins.get(s0, 0)
            taus: list[int] = [0]
            for k in range(1, len(placed_in)):
                sk = chosen_srcs[k]
                taus.append(
                    rng.choice((0, 2, -2, 4, -4)) if (sk == s0 or len(in_coords) == 1) else 0
                )

            manh0 = abs(s0[0] - u0[0]) + abs(s0[1] - u0[1])
            req_d_u0 = s0_base_d + manh0
            use_sync = (
                (not motif.has_cycle)
                and (not (circuit_has_cycle and keep_existing and rng.random() < 0.65))
                and all(abs(off) <= 12 for off in motif.sync_offsets)
            )
            if use_sync and len(placed_in) >= 2:
                for k in range(1, len(placed_in)):
                    sk, uk = chosen_srcs[k], placed_in[k]
                    sk_base_d = 0 if sk in in_set else dist_from_ins.get(sk, 0)
                    manhk = abs(sk[0] - uk[0]) + abs(sk[1] - uk[1])
                    min_d0_for_k = sk_base_d + manhk - motif.sync_offsets[k] - taus[k]
                    if min_d0_for_k > req_d_u0:
                        req_d_u0 = min_d0_for_k
                need_p0_len = req_d_u0 - s0_base_d
                if (need_p0_len - manh0) % 2 != 0:
                    need_p0_len += 1
                if rng.random() < 0.25:
                    need_p0_len += 2
                p0 = connect_pin_path(
                    w, h, s0, u0, target_len=need_p0_len, blocked=occupied - {s0, u0}, rng=rng
                )
            else:
                p0_base = connect_pin_path(
                    w, h, s0, u0, target_len=None, blocked=occupied - {s0, u0}, rng=rng
                )
                p0 = p0_base
                if p0_base is not None and rng.random() < 0.30:
                    p0_ext = find_path_with_exact_length(
                        w, h, s0, u0, len(p0_base) + 1, occupied - {s0, u0}, rng, trials=2
                    )
                    if p0_ext is not None:
                        p0 = p0_ext
            if p0 is None:
                continue
            new_edges.update(path_to_edges(p0))
            occupied.update(p0)
            d_u0 = s0_base_d + (len(p0) - 1)

            pins_ok = True
            for k in range(1, len(placed_in)):
                sk, uk = chosen_srcs[k], placed_in[k]
                sk_base_d = 0 if sk in in_set else dist_from_ins.get(sk, 0)
                if use_sync:
                    cand_len = d_u0 + motif.sync_offsets[k] + taus[k] - sk_base_d
                    target_len_k: int | None = cand_len if cand_len >= 0 else None
                else:
                    target_len_k = None
                pk = connect_pin_path(
                    w,
                    h,
                    sk,
                    uk,
                    target_len=target_len_k,
                    blocked=occupied - {sk, uk},
                    rng=rng,
                )
                if pk is None:
                    pins_ok = False
                    break
                new_edges.update(path_to_edges(pk))
                occupied.update(pk)
            if not pins_ok:
                continue

            unprot_outs = [q for q in out_coords if q not in prot_nodes]
            target_outs = unprot_outs if unprot_outs else list(out_coords)
            rng.shuffle(target_outs)
            merge_pool = [
                n
                for n in (base_nodes | set(target_outs))
                if n not in prot_nodes and n not in placed_nodes and n in dist_from_ins
            ]
            out_merge_pool = [q for q in target_outs if q in dist_from_ins and q not in prot_nodes]

            outs_ok = True
            for j, wj in enumerate(placed_out):
                if keep_existing and merge_pool and rng.random() < 0.65:
                    if out_merge_pool and rng.random() < 0.55:
                        dst = rng.choice(out_merge_pool)
                    else:
                        merge_pool.sort(key=lambda n: dist_from_ins.get(n, 0), reverse=True)
                        dst = rng.choice(merge_pool[: min(6, len(merge_pool))])
                    d_wj = d_u0 + motif.internal_walk_len
                    d_dst = dist_from_ins.get(dst)
                    manh_out = abs(wj[0] - dst[0]) + abs(wj[1] - dst[1])
                    if (
                        d_dst is not None
                        and d_dst >= d_wj + manh_out
                        and (d_dst - d_wj - manh_out) % 2 == 0
                    ):
                        target_out_len: int | None = d_dst - d_wj
                    else:
                        target_out_len = None
                else:
                    dst = target_outs[j % len(target_outs)]
                    d_wj = d_u0 + motif.internal_walk_len
                    d_dst = dist_from_ins.get(dst) if keep_existing else None
                    manh_out = abs(wj[0] - dst[0]) + abs(wj[1] - dst[1])
                    if (
                        d_dst is not None
                        and (not circuit_has_cycle or motif.has_cycle)
                        and d_dst >= d_wj + manh_out
                        and (d_dst - d_wj - manh_out) % 2 == 0
                    ):
                        target_out_len = d_dst - d_wj
                    else:
                        target_out_len = None

                if dst in prot_nodes:
                    outs_ok = False
                    break

                pq = connect_pin_path(
                    w,
                    h,
                    wj,
                    dst,
                    target_len=target_out_len,
                    blocked=occupied - {wj, dst},
                    rng=rng,
                )
                if pq is None:
                    outs_ok = False
                    break
                new_edges.update(path_to_edges(pq))
                occupied.update(pq)

                if (
                    keep_existing
                    and not circuit_has_cycle
                    and not motif.has_cycle
                    and d_dst is not None
                    and target_out_len is None
                ):
                    new_arr = d_wj + (len(pq) - 1)
                    delta = new_arr - d_dst
                    if 0 < delta <= 10 and delta % 2 == 0:
                        base_out_adj, base_in_adj = edge_set_to_adj(base_edges)
                        preds = [
                            p for p in base_in_adj.get(dst, ()) if (p, dst) not in prot
                        ]
                        if len(preds) == 1:
                            chain_rev = [dst, preds[0]]
                            cur_n = preds[0]
                            while (
                                cur_n not in all_ports
                                and cur_n not in prot_nodes
                                and len(base_in_adj.get(cur_n, ())) == 1
                                and len(base_out_adj.get(cur_n, ())) == 1
                            ):
                                prv = base_in_adj[cur_n][0]
                                if prv in chain_rev or (prv, cur_n) in prot:
                                    break
                                chain_rev.append(prv)
                                cur_n = prv
                            chain_pts = list(reversed(chain_rev))
                            old_len = len(chain_pts) - 1
                            if old_len >= 2:
                                old_chain_edges = set(path_to_edges(chain_pts))
                                if old_chain_edges.issubset(new_edges) and not (old_chain_edges & prot):
                                    start_c = chain_pts[0]
                                    internal_c = set(chain_pts[1:-1])
                                    infl_blocked = (occupied - internal_c) - {start_c, dst}
                                    inflated_chain = find_path_with_exact_length(
                                        w,
                                        h,
                                        start_c,
                                        dst,
                                        old_len + delta,
                                        infl_blocked,
                                        rng,
                                        trials=3,
                                    )
                                    if inflated_chain is not None:
                                        new_edges.difference_update(old_chain_edges)
                                        new_edges.update(path_to_edges(inflated_chain))
                                        occupied.difference_update(internal_c)
                                        occupied.update(inflated_chain)

            if (
                outs_ok
                and new_edges != circuit.edges
                and preserves_protected_cone(circuit.edges, new_edges, prot)
            ):
                return circuit_with_edges(circuit, new_edges)

    return None
