"""Level (a) RSI compiler: paid causal minimization, motif extraction, D4 deduplication,
relocatable SpliceMotifOp, and passive PasteRawSubgraphOp control.

Pure graph-theoretic operations + 1 paid record_frames=True simulation for hub factorization.
Zero hardcoded gate templates, zero task names, zero hardcoded slot roles.
"""

from __future__ import annotations

import hashlib
import random
from collections import deque
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from inventor.rsi.adapter import RsiBoardAdapter
from inventor.rsi.primitives import (
    active_nodes_of,
    bfs_shortest_path,
    circuit_with_edges,
    edge_set_to_adj,
    find_path_with_exact_length,
    node_distances_from_sources,
    path_to_edges,
    prune_dead_ends_edges,
)
from judges.noga02_rsi_judge import BudgetExceededError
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
# CompiledMotif and RawSubgraph data structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CompiledMotif:
    """Relocatable pin-indexed subgraph motif extracted via causal minimization."""

    motif_id: str
    motif_class: str  # "stripped_core" or "factored_hub"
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


@dataclass(frozen=True)
class RawSubgraph:
    """Passive unminimized solved circuit snapshot for B1_StaticBagSubgraphs."""

    subgraph_id: str
    generation: int
    edges: tuple[Edge, ...]
    width: int
    height: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "subgraph_id": self.subgraph_id,
            "generation": self.generation,
            "edge_count": len(self.edges),
            "bbox": [self.width, self.height],
        }


# ---------------------------------------------------------------------------
# Structural inspection helpers (pure graph theory)
# ---------------------------------------------------------------------------


def _detect_cycle_info(edges: Sequence[Edge]) -> tuple[bool, int | None]:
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


def _max_in_deg(edges: Sequence[Edge]) -> int:
    deg: dict[Coord, int] = {}
    for _, v in edges:
        deg[v] = deg.get(v, 0) + 1
    return max(deg.values(), default=0)


def _shortest_directed_dist(edges: Sequence[Edge], start: Coord, goal: Coord) -> int | None:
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
# Paid Causal Minimization (Delta Debugging via RsiBoardAdapter)
# ---------------------------------------------------------------------------


def minimize_circuit_causally(
    circuit: Circuit,
    adapter: RsiBoardAdapter,
    *,
    max_budget: int = 350,
    case_order: Sequence[int] | None = None,
) -> tuple[Circuit, int]:
    """Minimize a solved circuit by paid delta debugging using RsiBudgetedSimulator."""
    start_calls = adapter.sim_calls
    cur = circuit_with_edges(circuit, set(circuit.edges))
    ports = set(cur.inputs.values()) | set(cur.outputs.values())

    def _can_spend() -> bool:
        return (adapter.sim_calls - start_calls) < max_budget and adapter.remaining_calls > 10

    def _check_passes(cand: Circuit) -> bool:
        try:
            ok, _, _ = adapter.evaluate_public(cand, case_order=case_order, early_stop=True)
            return ok
        except BudgetExceededError:
            return False

    # Step 1: Prune dead-end edges outside input->output walks
    pruned = prune_dead_ends_edges(cur.edges, cur.inputs, cur.outputs)
    if pruned != cur.edges and _can_spend():
        cand = circuit_with_edges(cur, pruned)
        if _check_passes(cand):
            cur = cand

    # Step 2 & 3: Up to 2 passes of 2-cycle, parallel-chain-pair, chain, vertex, and edge delta debugging
    for _pass in range(2):
        before_edges = len(cur.edges)

        # 2a) Remove redundant bidirectional 2-cycles {(u, v), (v, u)} as an atomic pair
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

        # 2b) Remove cancelling pairs of parallel (1,1) chains sharing endpoints (u, w)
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

        # 2c) Single (1,1) chain deletion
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

        # 2d) Whole non-port vertex deletion (eliminates redundant local tangles/diamonds in 1 check)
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

        # 2e) Single-edge deletion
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

        if len(cur.edges) == before_edges:
            break

    # Step 4: Shorten meandering (1,1) chains (preserving functionality via paid check)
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


def extract_stripped_core_motif(
    min_circuit: Circuit,
    *,
    generation: int,
    motif_id: str,
) -> CompiledMotif | None:
    """Contract external (1,1) lead-in/lead-out chains and extract a relocatable core motif."""
    edges = set(min_circuit.edges)
    if not edges:
        return None
    out_adj, in_adj = edge_set_to_adj(edges)
    in_items = sorted(min_circuit.inputs.items())
    out_items = sorted(min_circuit.outputs.items())
    in_set = set(min_circuit.inputs.values())
    out_set = set(min_circuit.outputs.values())

    in_pins_raw: list[Coord] = []
    in_lead_lens: list[int] = []
    stripped_edges: set[Edge] = set()

    for _, p_pos in in_items:
        if not out_adj.get(p_pos):
            continue
        cur = p_pos
        lead_len = 0
        walk_edges: list[Edge] = []
        seen = {cur}
        while True:
            outs = out_adj.get(cur, [])
            ins = in_adj.get(cur, [])
            # Stop at branch/merge/output/other-input
            if len(outs) != 1 or len(ins) >= 2 or cur in out_set:
                break
            nxt = outs[0]
            if nxt in seen or nxt in in_set:
                break
            # Stop 1 step BEFORE entering a multi-input hub (>=2 incoming) so the pin->hub edge stays in core!
            if len(in_adj.get(nxt, [])) >= 2:
                # Exception: if nxt is a cycle entry where cur is the only external feeder (in_deg == 2),
                # walking into nxt isolates the pure loop! Keep 1-step-before for in_deg >= 3 hubs.
                if len(in_adj.get(nxt, [])) >= 3:
                    break
                # For in_deg == 2, stop before nxt if another input pin already claimed nxt
                if nxt in in_pins_raw:
                    break
            walk_edges.append((cur, nxt))
            cur = nxt
            seen.add(cur)
            lead_len += 1
        in_pins_raw.append(cur)
        in_lead_lens.append(lead_len)
        stripped_edges.update(walk_edges)

    if not in_pins_raw:
        return None

    out_pins_raw: list[Coord] = []
    for _, q_pos in out_items:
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
        stripped_edges.update(walk_edges)

    if not out_pins_raw:
        return None

    core_edges = edges - stripped_edges
    if not core_edges:
        return None

    # Keep only core edges reachable from in_pins_raw and reaching out_pins_raw
    core_edges = prune_dead_ends_edges(
        core_edges,
        {f"i{k}": p for k, p in enumerate(in_pins_raw)},
        {f"o{k}": p for k, p in enumerate(out_pins_raw)},
    )
    if not core_edges:
        return None

    # Compute normalized local geometry
    norm_edges, norm_in, norm_out, bw, bh = transform_motif_geometry(
        sorted(core_edges), in_pins_raw, out_pins_raw, rot=0, flip=False
    )
    if not norm_edges or not norm_in or not norm_out:
        return None

    l0 = in_lead_lens[0]
    sync_offsets = tuple(l_i - l0 for l_i in in_lead_lens)
    walk_len = _shortest_directed_dist(norm_edges, norm_in[0], norm_out[0])
    if walk_len is None:
        return None
    has_cycle, cycle_len = _detect_cycle_info(norm_edges)
    has_hub = _max_in_deg(norm_edges) >= 3
    ckey = d4_canonical_key(
        norm_edges, norm_in, norm_out, sync_offsets, has_cycle=has_cycle
    )

    return CompiledMotif(
        motif_id=motif_id,
        motif_class="stripped_core",
        generation=generation,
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


# ---------------------------------------------------------------------------
# Motif Extraction B: FactoredHubMotif (trace-equivalence hub factorization)
# ---------------------------------------------------------------------------


def _find_shortest_symmetric_fork_in_graph(
    edges: set[Edge],
    n1: Coord,
    n2: Coord,
    hub: Coord,
) -> tuple[Coord, list[Coord], list[Coord]] | None:
    """Find the lowest common ancestor F in edges having equal-length disjoint paths to n1 and n2."""
    _, in_adj = edge_set_to_adj(edges)

    def _bwd_paths(start: Coord, max_d: int = 12) -> dict[Coord, list[Coord]]:
        # BFS backwards storing one shortest simple path from node -> start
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
        # Internal vertices of the two arms must be disjoint
        if set(arm1[1:]) & set(arm2[1:]):
            continue
        return fork, arm1 + [hub], arm2 + [hub]
    return None


_D4_CACHE: dict[str, list[tuple[tuple[Edge, ...], tuple[Coord, ...], tuple[Coord, ...], int, int]]] = {}


def _get_d4_orientations(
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


def _contract_symmetric_fork_neck(
    n0: Coord,
    n1: Coord,
    n2: Coord,
    hub: Coord,
    arm1: list[Coord],
    arm2: list[Coord],
) -> tuple[Coord, list[Coord], list[Coord]]:
    """Contract redundant parallel neck length of a verified symmetric fork to its minimal tight fork.

    Guarantees pin_1 != n0 and keeps the 4th (exit) neighbor of hub completely free.
    """
    dx1, dy1 = n1[0] - hub[0], n1[1] - hub[1]
    dx2, dy2 = n2[0] - hub[0], n2[1] - hub[1]

    # Case 1: n1 and n2 are adjacent orthogonal neighbors of hub -> unique 2-step corner fork
    if dx1 + dx2 != 0 and dy1 + dy2 != 0:
        corner = (hub[0] + dx1 + dx2, hub[1] + dy1 + dy2)
        if corner != n0:
            return corner, [corner, n1, hub], [corner, n2, hub]

    # Case 2: n1 and n2 are opposite neighbors of hub -> canonicalize by local 3-input permutation
    # symmetry of exactly_one(n0, n1, n2) to an adjacent-corner 2-step symmetric fork so the
    # 4th (exit) neighbor of hub stays free and pin_1 != n0.
    if dx1 + dx2 == 0 and dy1 + dy2 == 0:
        vx, vy = n0[0] - hub[0], n0[1] - hub[1]  # incoming direction of n0 (opposite exit)
        # Keep exit = (hub - v) strictly free; use n1 and n0_side=(hub+v) for the 2-step corner fork,
        # and assign the remaining opposite neighbor n2 as the single-edge data pin!
        adj_a = n1
        adj_b = (hub[0] + vx, hub[1] + vy)
        new_n0 = n2
        corner = (hub[0] + dx1 + vx, hub[1] + dy1 + vy)
        if corner != new_n0:
            return corner, [corner, adj_a, hub], [corner, adj_b, hub]

    return arm1[0], arm1, arm2


def extract_factored_hub_motifs(
    min_circuit: Circuit,
    adapter: RsiBoardAdapter,
    *,
    generation: int,
    id_prefix: str,
) -> tuple[list[CompiledMotif], int]:
    """Factor verified trace-equivalent 3-input collision hubs into relocatable 2-pin motifs.

    Costs at most 1 paid simulation with record_frames=True.
    """
    edges = set(min_circuit.edges)
    _, in_adj = edge_set_to_adj(edges)
    hubs = [v for v, preds in sorted(in_adj.items()) if len(preds) >= 3]
    if not hubs or adapter.remaining_calls <= 1:
        return [], 0

    # Pick the richest public input case (highest total pulse count) for 1 paid trace simulation
    best_inp = max(
        adapter.public_inputs,
        key=lambda inp: sum(sum(seq) for seq in inp.values()),
    )
    calls_before = adapter.sim_calls
    try:
        res = adapter.run_sim(min_circuit, best_inp, record_frames=True)
    except BudgetExceededError:
        return [], adapter.sim_calls - calls_before

    if res.active_frames is None:
        return [], adapter.sim_calls - calls_before

    # Build 128-bit integer activation trace per grid cell from active_frames
    traces: dict[Coord, int] = {}
    for t, frame in enumerate(res.active_frames):
        bit = 1 << t
        for coord in frame:
            traces[coord] = traces.get(coord, 0) | bit

    motifs: list[CompiledMotif] = []
    seen_keys: set[str] = set()

    for hub in hubs:
        preds = sorted(in_adj[hub])
        # Group incoming neighbors by non-zero activation trace
        by_trace: dict[int, list[Coord]] = {}
        for p in preds:
            tr = traces.get(p, 0)
            if tr != 0:
                by_trace.setdefault(tr, []).append(p)

        # Look for an identical-trace pair (n1, n2) and a distinct-trace neighbor n0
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

            # Emit the tightened minimal 2-pin hub motif (pin_0 = n0, pin_1 = F', out = hub)
            tight_f, tight_arm1, tight_arm2 = _contract_symmetric_fork_neck(
                n0, n1, n2, hub, arm1, arm2
            )
            # Determine actual single-edge data pin (may swap to n2 when opposite neighbors canonicalized)
            arm_ends = {tight_arm1[-2], tight_arm2[-2]}
            data_pin = n0 if n0 not in arm_ends else (n2 if n2 not in arm_ends else n1)
            if tight_f == data_pin:
                continue
            sub_edges = {(data_pin, hub)} | set(path_to_edges(tight_arm1)) | set(path_to_edges(tight_arm2))
            arm_len = len(tight_arm1) - 1
            sync_offsets = (0, 1 - arm_len)
            norm_edges, norm_in, norm_out, bw, bh = transform_motif_geometry(
                sorted(sub_edges), (data_pin, tight_f), (hub,), rot=0, flip=False
            )
            ckey = d4_canonical_key(norm_edges, norm_in, norm_out, sync_offsets)
            if ckey in seen_keys:
                continue
            seen_keys.add(ckey)
            motifs.append(
                CompiledMotif(
                    motif_id=f"{id_prefix}_{len(motifs)}",
                    motif_class="factored_hub",
                    generation=generation,
                    edges=norm_edges,
                    width=bw,
                    height=bh,
                    in_pins=norm_in,
                    out_pins=norm_out,
                    sync_offsets=sync_offsets,
                    internal_walk_len=1,
                    has_cycle=False,
                    has_hub=True,
                    cycle_len=None,
                    canonical_key=ckey,
                )
            )

    return motifs, adapter.sim_calls - calls_before


# ---------------------------------------------------------------------------
# General Relocatable Graph-Rewriting Operator: SpliceMotifOp
# ---------------------------------------------------------------------------


def _find_directed_spans(
    edges: set[Edge],
    length: int,
    *,
    protected_edges: set[Edge],
    rng: random.Random,
    max_spans: int = 8,
) -> list[list[Coord]]:
    """Sample directed simple paths of exact length in edges not touching protected_edges (O(1) fast)."""
    if length <= 0:
        return []
    if length == 1:
        unprot = [list(e) for e in edges if e not in protected_edges]
        if len(unprot) <= max_spans:
            rng.shuffle(unprot)
            return unprot
        return rng.sample(unprot, k=max_spans)

    out_adj, _ = edge_set_to_adj(edges)
    starts = list(out_adj.keys())
    rng.shuffle(starts)
    spans: list[list[Coord]] = []
    for start in starts[: max_spans * 3]:
        if len(spans) >= max_spans:
            break
        path = [start]
        ok = True
        for _ in range(length):
            u = path[-1]
            cands = [v for v in out_adj.get(u, ()) if v not in path and (u, v) not in protected_edges]
            if not cands:
                ok = False
                break
            path.append(rng.choice(cands))
        if ok:
            spans.append(path)
    return spans


def _connect_pin_path(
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
    """Apply a compiled relocatable motif via In-line path splice or Stage/bridge splice."""
    prot = protected_edges or set()
    w, h = circuit.width, circuit.height
    in_coords = list(circuit.inputs.values())
    out_coords = list(circuit.outputs.values())
    all_ports = set(in_coords) | set(out_coords)
    in_set = set(in_coords)

    # Choose between Mode 1 (In-line path splice) and Mode 2 (Stage / bridge splice)
    chord_len = (
        abs(motif.out_pins[0][0] - motif.in_pins[0][0])
        + abs(motif.out_pins[0][1] - motif.in_pins[0][1])
        if (motif.in_pins and motif.out_pins)
        else 0
    )
    can_inline = bool(circuit.edges) and len(motif.out_pins) == 1 and 1 <= chord_len <= 4
    prefer_inline = can_inline and (
        (chord_len == 1 and rng.random() < 0.58)
        or (motif.has_cycle and rng.random() < 0.65)
        or rng.random() < 0.35
    )

    cached_orients = list(_get_d4_orientations(motif))
    rng.shuffle(cached_orients)

    # Precompute input reachability maps and cycle presence once per operator call
    dist_from_ins = node_distances_from_sources(circuit.edges, in_coords)
    dist_by_in = {p: node_distances_from_sources(circuit.edges, [p]) for p in in_coords}
    circuit_has_cycle, _ = _detect_cycle_info(list(circuit.edges)) if len(circuit.edges) >= 4 else (False, None)
    # Use async shortest BFS for extra control pins when splicing onto a cyclic circuit (or 35% async mode)
    async_mode = circuit_has_cycle or motif.has_cycle or (rng.random() < 0.35)

    # -----------------------------------------------------------------------
    # Mode 1: In-line path splice (replace a chord span a -> ... -> b of length chord_len)
    # -----------------------------------------------------------------------
    if prefer_inline:
        spans = _find_directed_spans(
            circuit.edges, chord_len, protected_edges=prot, rng=rng, max_spans=8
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
                internal_new = placed_nodes - {a, b} - set(placed_in[1:])
                if internal_new & (base_nodes | all_ports):
                    continue
                extra_in_conflict = (set(placed_in[1:]) & (base_nodes - in_set)) - {a, b}
                if extra_in_conflict:
                    continue

                new_edges = set(base_edges) | set(placed_edges)
                occupied = base_nodes | placed_nodes | all_ports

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
                    path_k = _connect_pin_path(
                        w, h, src_k, pin_k, target_len=target_len, blocked=blocked, rng=rng
                    )
                    if path_k is None:
                        wire_ok = False
                        break
                    new_edges.update(path_to_edges(path_k))
                    occupied.update(path_k)

                if wire_ok and new_edges != circuit.edges:
                    return circuit_with_edges(circuit, new_edges)

    # -----------------------------------------------------------------------
    # Mode 2: Stage / bridge splice (place motif on free cells, connect pins)
    # -----------------------------------------------------------------------
    prot_nodes = active_nodes_of(prot)

    # Prefer fresh placement for large 2nd-order motifs when no output is locked yet;
    # keep existing edges when an output is locked or for compact 1st-order splicing/merging
    fresh_prob = 0.65 if (not prot and len(motif.edges) >= 14) else 0.38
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
            occupied = base_nodes | placed_nodes | all_ports

            chosen_srcs: list[Coord] = []
            avail_ins = list(in_coords)
            rng.shuffle(avail_ins)
            active_non_out = [n for n in base_nodes if n not in out_coords and n not in placed_nodes]

            for k in range(len(placed_in)):
                if k < len(avail_ins) and (not active_non_out or rng.random() < 0.78):
                    chosen_srcs.append(avail_ins[k])
                elif active_non_out and rng.random() < 0.55:
                    chosen_srcs.append(rng.choice(active_non_out))
                else:
                    chosen_srcs.append(rng.choice(in_coords))

            s0, u0 = chosen_srcs[0], placed_in[0]
            s0_base_d = 0 if s0 in in_set else dist_from_ins.get(s0, 0)
            taus: list[int] = [0]
            for k in range(1, len(placed_in)):
                sk = chosen_srcs[k]
                taus.append(
                    rng.choice((0, 2, -2, 4)) if (sk == s0 or len(in_coords) == 1) else 0
                )

            # Precompute feasible synchronous arrival delay d_u0 so ALL pins satisfy target_len >= manhattan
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
                # Align req_d_u0 parity with manh0
                need_p0_len = req_d_u0 - s0_base_d
                if (need_p0_len - manh0) % 2 != 0:
                    need_p0_len += 1
                if rng.random() < 0.25:
                    need_p0_len += 2
                p0 = _connect_pin_path(
                    w, h, s0, u0, target_len=need_p0_len, blocked=occupied - {s0, u0}, rng=rng
                )
            else:
                p0_base = _connect_pin_path(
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
                pk = _connect_pin_path(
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

            # Connect out_pins: either direct to an output port or symmetrically delay-matched merge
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
                        and not circuit_has_cycle
                        and d_dst >= d_wj + manh_out
                        and (d_dst - d_wj - manh_out) % 2 == 0
                    ):
                        target_out_len = d_dst - d_wj
                    else:
                        target_out_len = None

                pq = _connect_pin_path(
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

                # Symmetric delay matching: if the new motif branch arrives LATER than dst's existing
                # incoming wire (by an even positive delta), inflate that unprotected (1,1) lead-in chain!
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
                            # Trace unprotected (1,1) chain back from dst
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

            if outs_ok and new_edges != circuit.edges:
                return circuit_with_edges(circuit, new_edges)

    return None


# ---------------------------------------------------------------------------
# Passive Control Operator: PasteRawSubgraphOp (B1_StaticBagSubgraphs)
# ---------------------------------------------------------------------------


def build_raw_subgraph(circuit: Circuit, *, subgraph_id: str, generation: int) -> RawSubgraph | None:
    """Store the full unminimized solved circuit edge set translated to (0, 0)."""
    if not circuit.edges:
        return None
    pts = [p for e in circuit.edges for p in e]
    min_x = min(p[0] for p in pts)
    min_y = min(p[1] for p in pts)
    max_x = max(p[0] for p in pts)
    max_y = max(p[1] for p in pts)
    norm_edges = tuple(
        sorted(((u[0] - min_x, u[1] - min_y), (v[0] - min_x, v[1] - min_y)) for u, v in circuit.edges)
    )
    return RawSubgraph(
        subgraph_id=subgraph_id,
        generation=generation,
        edges=norm_edges,
        width=max_x - min_x + 1,
        height=max_y - min_y + 1,
    )


def apply_paste_raw_subgraph_op(
    subgraph: RawSubgraph,
    circuit: Circuit,
    rng: random.Random,
    *,
    protected_edges: set[Edge] | None = None,
) -> Circuit | None:
    """Translate raw unminimized subgraph onto the grid without pin extraction or delay matching."""
    prot = protected_edges or set()
    w, h = circuit.width, circuit.height
    dx = rng.randint(0, max(0, w - subgraph.width))
    dy = rng.randint(0, max(0, h - subgraph.height))

    pasted: set[Edge] = set()
    for (ux, uy), (vx, vy) in subgraph.edges:
        nu = (ux + dx, uy + dy)
        nv = (vx + dx, vy + dy)
        if 0 <= nu[0] < w and 0 <= nu[1] < h and 0 <= nv[0] < w and 0 <= nv[1] < h:
            pasted.add((nu, nv))
    if not pasted:
        return None

    new_edges = (set(circuit.edges) if rng.random() < 0.5 else set(prot)) | pasted
    # Plain naive single-wire bridge if an input/output is disconnected (no pin or delay alignment)
    pasted_nodes = list(active_nodes_of(pasted))
    if pasted_nodes:
        in_c = rng.choice(list(circuit.inputs.values()))
        out_c = rng.choice(list(circuit.outputs.values()))
        nearest_in = min(pasted_nodes, key=lambda p: abs(p[0] - in_c[0]) + abs(p[1] - in_c[1]))
        nearest_out = min(pasted_nodes, key=lambda p: abs(p[0] - out_c[0]) + abs(p[1] - out_c[1]))
        p_in = bfs_shortest_path(w, h, in_c, nearest_in, set(), rng=rng)
        p_out = bfs_shortest_path(w, h, nearest_out, out_c, set(), rng=rng)
        if p_in:
            new_edges.update(path_to_edges(p_in))
        if p_out:
            new_edges.update(path_to_edges(p_out))

    if new_edges == circuit.edges:
        return None
    return circuit_with_edges(circuit, new_edges)
