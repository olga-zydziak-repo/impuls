"""General graph-mutation primitives shared with 100% parity by all methods in NOGA_02_RSI.

STRICT HONESTY INVARIANT:
Every primitive performs elementary single-path, cycle, edge-toggle, chain-shortening,
or dead-end-pruning graph edits. NO primitive constructs two equal-length arms into a
3-input node in one move, and NO primitive contains task names or hardcoded gate roles.
"""

from __future__ import annotations

import random
from collections import deque
from typing import Callable, Iterable, Mapping, Sequence

from sim.grid import Circuit, Coord, Edge, PhysicsConfig

ORTHO_DIRS: tuple[Coord, ...] = ((1, 0), (-1, 0), (0, 1), (0, -1))


def edge_set_to_adj(
    edges: Iterable[Edge],
) -> tuple[dict[Coord, list[Coord]], dict[Coord, list[Coord]]]:
    out_adj: dict[Coord, list[Coord]] = {}
    in_adj: dict[Coord, list[Coord]] = {}
    for u, v in edges:
        out_adj.setdefault(u, []).append(v)
        in_adj.setdefault(v, []).append(u)
    return out_adj, in_adj


def active_nodes_of(edges: Iterable[Edge]) -> set[Coord]:
    nodes: set[Coord] = set()
    for u, v in edges:
        nodes.add(u)
        nodes.add(v)
    return nodes


def path_to_edges(points: Sequence[Coord]) -> list[Edge]:
    return [(points[i], points[i + 1]) for i in range(len(points) - 1)]


def circuit_with_edges(circuit: Circuit, edges: set[Edge]) -> Circuit:
    return Circuit(
        width=circuit.width,
        height=circuit.height,
        physics=PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal"),
        edges=set(edges),
        inputs=dict(circuit.inputs),
        outputs=dict(circuit.outputs),
    )


def prune_dead_ends_edges(
    edges: Iterable[Edge],
    inputs: Mapping[str, Coord],
    outputs: Mapping[str, Coord],
    *,
    protected_edges: set[Edge] | None = None,
) -> set[Edge]:
    """Keep only edges lying on directed walks from at least one input to at least one output."""
    edge_set = set(edges)
    out_adj, in_adj = edge_set_to_adj(edge_set)

    fwd: set[Coord] = set(inputs.values())
    q: deque[Coord] = deque(fwd)
    while q:
        u = q.popleft()
        for v in out_adj.get(u, ()):
            if v not in fwd:
                fwd.add(v)
                q.append(v)

    bwd: set[Coord] = set(outputs.values())
    q = deque(bwd)
    while q:
        v = q.popleft()
        for u in in_adj.get(v, ()):
            if u not in bwd:
                bwd.add(u)
                q.append(u)

    kept = {(u, v) for u, v in edge_set if u in fwd and v in bwd}
    if protected_edges:
        kept |= protected_edges
    return kept


def backward_cone_edges(edges: Iterable[Edge], target: Coord) -> set[Edge]:
    """Return all edges lying on directed paths reaching target."""
    edge_set = set(edges)
    _, in_adj = edge_set_to_adj(edge_set)
    visited: set[Coord] = {target}
    q: deque[Coord] = deque([target])
    cone: set[Edge] = set()
    while q:
        v = q.popleft()
        for u in in_adj.get(v, ()):
            cone.add((u, v))
            if u not in visited:
                visited.add(u)
                q.append(u)
    return cone


def node_distances_from_sources(
    edges: Iterable[Edge],
    sources: Iterable[Coord],
) -> dict[Coord, int]:
    """Compute shortest directed distance in edges from any source to every reachable node."""
    out_adj, _ = edge_set_to_adj(edges)
    dist: dict[Coord, int] = {}
    q: deque[Coord] = deque()
    for s in sources:
        if s not in dist:
            dist[s] = 0
            q.append(s)
    while q:
        u = q.popleft()
        du = dist[u]
        for v in out_adj.get(u, ()):
            if v not in dist:
                dist[v] = du + 1
                q.append(v)
    return dist


def bfs_shortest_path(
    width: int,
    height: int,
    start: Coord,
    goal: Coord,
    blocked: set[Coord],
    *,
    rng: random.Random | None = None,
    avoid_edges: set[Edge] | None = None,
) -> list[Coord] | None:
    """Find a shortest orthogonal simple path from start to goal avoiding blocked internal cells."""
    if start == goal:
        return [start]
    dirs = list(ORTHO_DIRS)
    parent: dict[Coord, Coord] = {start: start}
    q: deque[Coord] = deque([start])
    while q:
        cx, cy = q.popleft()
        if rng is not None:
            rng.shuffle(dirs)
        for dx, dy in dirs:
            nx, ny = cx + dx, cy + dy
            if not (0 <= nx < width and 0 <= ny < height):
                continue
            nxt = (nx, ny)
            if nxt in parent:
                continue
            if nxt != goal and nxt in blocked:
                continue
            if avoid_edges is not None and ((cx, cy), nxt) in avoid_edges:
                continue
            parent[nxt] = (cx, cy)
            if nxt == goal:
                path: list[Coord] = [goal]
                cur = goal
                while cur != start:
                    cur = parent[cur]
                    path.append(cur)
                path.reverse()
                return path
            q.append(nxt)
    return None


def _inflate_path_ubends(
    path: list[Coord],
    target_len: int,
    width: int,
    height: int,
    blocked: set[Coord],
    rng: random.Random,
) -> list[Coord] | None:
    """Inflate a simple path by +2 orthogonal U-bends until exact target_len is reached."""
    pts = list(path)
    used = set(pts)
    cur_len = len(pts) - 1
    if cur_len > target_len or (target_len - cur_len) % 2 != 0:
        return None
    while cur_len < target_len:
        indices = list(range(len(pts) - 1))
        rng.shuffle(indices)
        inflated = False
        for i in indices:
            ax, ay = pts[i]
            bx, by = pts[i + 1]
            dx, dy = bx - ax, by - ay
            perps = [(0, 1), (0, -1)] if dx != 0 else [(1, 0), (-1, 0)]
            if rng.random() < 0.5:
                perps.reverse()
            for px, py in perps:
                c1 = (ax + px, ay + py)
                c2 = (bx + px, by + py)
                if (
                    0 <= c1[0] < width
                    and 0 <= c1[1] < height
                    and 0 <= c2[0] < width
                    and 0 <= c2[1] < height
                    and c1 not in blocked
                    and c2 not in blocked
                    and c1 not in used
                    and c2 not in used
                ):
                    pts[i + 1 : i + 1] = [c1, c2]
                    used.add(c1)
                    used.add(c2)
                    cur_len += 2
                    inflated = True
                    break
            if inflated:
                break
        if not inflated:
            return None
    return pts


def find_path_with_exact_length(
    width: int,
    height: int,
    start: Coord,
    goal: Coord,
    target_len: int,
    blocked: set[Coord],
    rng: random.Random,
    *,
    avoid_edges: set[Edge] | None = None,
    trials: int = 8,
) -> list[Coord] | None:
    """Find a vertex-disjoint orthogonal simple path from start to goal of exact target_len."""
    if target_len < 0:
        return None
    if start == goal:
        return [start] if target_len == 0 else None
    manhattan = abs(start[0] - goal[0]) + abs(start[1] - goal[1])
    if target_len < manhattan or (target_len - manhattan) % 2 != 0:
        return None

    for attempt in range(trials):
        if attempt < 4:
            base = bfs_shortest_path(
                width, height, start, goal, blocked, rng=rng, avoid_edges=avoid_edges
            )
            if base is None:
                return None
        else:
            # Randomized waypoint detour to find longer base simple paths
            mx = rng.randrange(width)
            my = rng.randrange(height)
            mid = (mx, my)
            if mid == start or mid == goal or mid in blocked:
                continue
            p1 = bfs_shortest_path(
                width, height, start, mid, blocked | {goal}, rng=rng, avoid_edges=avoid_edges
            )
            if p1 is None or len(p1) - 1 >= target_len:
                continue
            p2 = bfs_shortest_path(
                width,
                height,
                mid,
                goal,
                blocked | set(p1[:-1]),
                rng=rng,
                avoid_edges=avoid_edges,
            )
            if p2 is None:
                continue
            base = p1[:-1] + p2

        if len(base) - 1 == target_len:
            return base
        if len(base) - 1 < target_len:
            inflated = _inflate_path_ubends(base, target_len, width, height, blocked, rng)
            if inflated is not None:
                return inflated
    return None


_GRID_EDGES_CACHE: dict[tuple[int, int], list[Edge]] = {}


def _all_grid_edges(width: int, height: int) -> list[Edge]:
    key = (width, height)
    cached = _GRID_EDGES_CACHE.get(key)
    if cached is not None:
        return cached
    edges: list[Edge] = []
    for y in range(height):
        for x in range(width):
            for dx, dy in ORTHO_DIRS:
                nx, ny = x + dx, y + dy
                if 0 <= nx < width and 0 <= ny < height:
                    edges.append(((x, y), (nx, ny)))
    _GRID_EDGES_CACHE[key] = edges
    return edges


# ---------------------------------------------------------------------------
# Six Elementary Graph Primitives (100% Parity Across All Methods)
# ---------------------------------------------------------------------------


def prim_route_path(
    circuit: Circuit,
    rng: random.Random,
    *,
    protected_edges: set[Edge] | None = None,
) -> Circuit | None:
    """Route a single orthogonal path (shortest or +2 U-bend) between ports or active nodes."""
    del protected_edges
    in_coords = list(circuit.inputs.values())
    out_coords = list(circuit.outputs.values())
    active = active_nodes_of(circuit.edges)
    out_adj, in_adj = edge_set_to_adj(circuit.edges)

    disconnected_ins = [p for p in in_coords if not out_adj.get(p)]
    disconnected_outs = [q for q in out_coords if not in_adj.get(q)]

    if disconnected_ins and rng.random() < 0.7:
        u = rng.choice(disconnected_ins)
    else:
        src_pool = list(set(in_coords) | active)
        u = rng.choice(src_pool) if src_pool else rng.choice(in_coords)

    if disconnected_outs and rng.random() < 0.7:
        v = rng.choice(disconnected_outs)
    else:
        dst_pool = list(set(out_coords) | active)
        v = rng.choice(dst_pool) if dst_pool else rng.choice(out_coords)

    if u == v:
        return None

    blocked = (active | set(in_coords) | set(out_coords)) - {u, v}
    base = bfs_shortest_path(circuit.width, circuit.height, u, v, blocked, rng=rng)
    if base is None:
        # Relax blockage on non-essential nodes if completely enclosed
        base = bfs_shortest_path(circuit.width, circuit.height, u, v, set(), rng=rng)
    if base is None:
        return None

    pts = base
    if rng.random() < 0.35:
        inflated = _inflate_path_ubends(base, len(base) + 1, circuit.width, circuit.height, blocked, rng)
        if inflated is not None:
            pts = inflated

    new_edges = set(circuit.edges)
    added = path_to_edges(pts)
    if all(e in new_edges for e in added):
        return None
    new_edges.update(added)
    return circuit_with_edges(circuit, new_edges)


def prim_attach_cycle(
    circuit: Circuit,
    rng: random.Random,
    *,
    protected_edges: set[Edge] | None = None,
) -> Circuit | None:
    """Attach an even rectangular cycle (perimeter 4, 6, 8, or 12) onto an existing wire segment."""
    prot = protected_edges or set()
    w, h = circuit.width, circuit.height
    rect_shapes: list[tuple[int, int]] = [
        (1, 1),  # 4
        (2, 1),  # 6
        (1, 2),  # 6
        (2, 2),  # 8
        (3, 1),  # 8
        (1, 3),  # 8
        (3, 3),  # 12
        (4, 2),  # 12
        (2, 4),  # 12
    ]
    # Bias toward common even loop sizes 6 and 8 while supporting 4 and 12
    shape_weights = [1.0, 3.0, 2.5, 3.5, 1.5, 1.5, 1.2, 0.8, 0.8]
    rw, rh = rng.choices(rect_shapes, weights=shape_weights, k=1)[0]

    edges = set(circuit.edges)
    active = active_nodes_of(edges)
    out_adj, _ = edge_set_to_adj(edges)
    all_ports = set(circuit.inputs.values()) | set(circuit.outputs.values())

    # Try anchoring a side of the cycle onto an existing straight segment of length rw or rh
    candidates = list(edges - prot)
    rng.shuffle(candidates)
    for (ax, ay), (bx, by) in candidates[:24]:
        dx, dy = bx - ax, by - ay
        if dy == 0:
            # Horizontal segment of length rw starting at (ax, ay) in direction dx
            chord_pts = [(ax + i * dx, ay) for i in range(rw + 1)]
            if not all(0 <= px < w and 0 <= py < h for px, py in chord_pts):
                continue
            chord_edges = path_to_edges(chord_pts)
            if not all(e in edges and e not in prot for e in chord_edges):
                continue
            if any(p in all_ports for p in chord_pts[1:-1]):
                continue
            # Build loop on side sy in {-rh, +rh}
            sides = [-rh, rh]
            rng.shuffle(sides)
            for sy in sides:
                ny = ay + sy
                if not (0 <= ny < h):
                    continue
                x0, x1 = chord_pts[0][0], chord_pts[-1][0]
                # Loop path: start -> (x0, ny) -> (x1, ny) -> end -> back along chord to start
                side1 = [(x0, ay + step * (1 if sy > 0 else -1)) for step in range(abs(sy) + 1)]
                top = [(x0 + i * dx, ny) for i in range(rw + 1)]
                side2 = [(x1, ny - step * (1 if sy > 0 else -1)) for step in range(abs(sy) + 1)]
                back = list(reversed(chord_pts))
                loop_nodes = set(side1[1:]) | set(top) | set(side2[:-1])
                if loop_nodes & (active | all_ports):
                    continue
                new_edges = set(edges)
                for ce in chord_edges:
                    new_edges.discard(ce)
                for seg in (side1, top, side2, back):
                    new_edges.update(path_to_edges(seg))
                return circuit_with_edges(circuit, new_edges)
        else:
            # Vertical segment of length rh starting at (ax, ay) in direction dy
            chord_pts = [(ax, ay + i * dy) for i in range(rh + 1)]
            if not all(0 <= px < w and 0 <= py < h for px, py in chord_pts):
                continue
            chord_edges = path_to_edges(chord_pts)
            if not all(e in edges and e not in prot for e in chord_edges):
                continue
            if any(p in all_ports for p in chord_pts[1:-1]):
                continue
            sides = [-rw, rw]
            rng.shuffle(sides)
            for sx in sides:
                nx = ax + sx
                if not (0 <= nx < w):
                    continue
                y0, y1 = chord_pts[0][1], chord_pts[-1][1]
                side1 = [(ax + step * (1 if sx > 0 else -1), y0) for step in range(abs(sx) + 1)]
                outer = [(nx, y0 + i * dy) for i in range(rh + 1)]
                side2 = [(nx - step * (1 if sx > 0 else -1), y1) for step in range(abs(sx) + 1)]
                back = list(reversed(chord_pts))
                loop_nodes = set(side1[1:]) | set(outer) | set(side2[:-1])
                if loop_nodes & (active | all_ports):
                    continue
                new_edges = set(edges)
                for ce in chord_edges:
                    new_edges.discard(ce)
                for seg in (side1, outer, side2, back):
                    new_edges.update(path_to_edges(seg))
                return circuit_with_edges(circuit, new_edges)

    # Fallback: attach a rectangle anchored at an active node
    if w - 1 < rw or h - 1 < rh:
        return None
    if active and rng.random() < 0.75:
        ax, ay = rng.choice(list(active))
        rx = max(0, min(w - 1 - rw, ax - (rw if rng.random() < 0.5 else 0)))
        ry = max(0, min(h - 1 - rh, ay - (rh if rng.random() < 0.5 else 0)))
    else:
        rx = rng.randrange(w - rw)
        ry = rng.randrange(h - rh)

    corners = [(rx, ry), (rx + rw, ry), (rx + rw, ry + rh), (rx, ry + rh), (rx, ry)]
    if rng.random() < 0.5:
        corners.reverse()
    cand = circuit_with_edges(circuit, set(edges))
    cand.add_path(corners)
    if cand.edges == circuit.edges:
        return None
    return cand


def prim_parallel_detour(
    circuit: Circuit,
    rng: random.Random,
    *,
    protected_edges: set[Edge] | None = None,
) -> Circuit | None:
    """Add ONE single alternate/bridge path between two nodes (never builds two arms in one move)."""
    prot = protected_edges or set()
    in_coords = list(circuit.inputs.values())
    out_coords = list(circuit.outputs.values())
    active = active_nodes_of(circuit.edges)
    if not active:
        return prim_route_path(circuit, rng, protected_edges=prot)

    out_adj, _ = edge_set_to_adj(circuit.edges)
    prot_nodes = active_nodes_of(prot)

    # Pick source u (balanced between input ports and active internal nodes) and target v
    src_pool = list(set(in_coords) | active)
    u = rng.choice(in_coords) if rng.random() < 0.50 else rng.choice(src_pool)
    dst_candidates = [n for n in (active | set(out_coords)) if n != u and n not in prot_nodes]
    if not dst_candidates:
        dst_candidates = [n for n in (active | set(out_coords)) if n != u]
    if not dst_candidates:
        return None

    dist_from_ins = node_distances_from_sources(circuit.edges, in_coords)
    downstream_dsts = [n for n in dst_candidates if dist_from_ins.get(n, 0) >= 4]
    if downstream_dsts and rng.random() < 0.65:
        v = rng.choice(downstream_dsts)
    else:
        v = rng.choice(dst_candidates)

    blocked = (active | set(in_coords) | set(out_coords)) - {u, v}
    avoid_edges = set(circuit.edges)

    dist_from_u = node_distances_from_sources(circuit.edges, [u])
    manhattan = abs(u[0] - v[0]) + abs(u[1] - v[1])

    pts: list[Coord] | None = None
    target_choices: list[int] = []
    if v in dist_from_u:
        d_uv = dist_from_u[v]
        if d_uv >= manhattan:
            target_choices.extend([d_uv, d_uv + 2])
    if u in in_coords and v in dist_from_ins and dist_from_ins[v] >= manhattan:
        d_in_v = dist_from_ins[v]
        if (d_in_v - manhattan) % 2 == 0:
            target_choices.extend([d_in_v, d_in_v + 2])

    if target_choices and rng.random() < 0.80:
        target_len = rng.choice(target_choices)
        pts = find_path_with_exact_length(
            circuit.width,
            circuit.height,
            u,
            v,
            target_len,
            blocked,
            rng,
            avoid_edges=avoid_edges,
            trials=3,
        )

    if pts is None:
        base = bfs_shortest_path(
            circuit.width, circuit.height, u, v, blocked, rng=rng, avoid_edges=avoid_edges
        )
        if base is None:
            return None
        pts = base
        if rng.random() < 0.45:
            inflated = _inflate_path_ubends(
                base, len(base) + 1, circuit.width, circuit.height, blocked, rng
            )
            if inflated is not None:
                pts = inflated

    added = path_to_edges(pts)
    new_edges = set(circuit.edges)
    if all(e in new_edges for e in added):
        return None
    new_edges.update(added)
    return circuit_with_edges(circuit, new_edges)


def prim_toggle_edges(
    circuit: Circuit,
    rng: random.Random,
    *,
    protected_edges: set[Edge] | None = None,
) -> Circuit | None:
    """Toggle 1..3 orthogonal edges (never removing protected_edges)."""
    prot = protected_edges or set()
    w, h = circuit.width, circuit.height
    all_edges = _all_grid_edges(w, h)
    active_list = list(
        active_nodes_of(circuit.edges) | set(circuit.inputs.values()) | set(circuit.outputs.values())
    )

    new_edges = set(circuit.edges)
    k = rng.randint(1, 3)
    for _ in range(k):
        if active_list and rng.random() < 0.75:
            ux, uy = rng.choice(active_list)
            dx, dy = rng.choice(ORTHO_DIRS)
            nx, ny = ux + dx, uy + dy
            if 0 <= nx < w and 0 <= ny < h:
                e = ((ux, uy), (nx, ny)) if rng.random() < 0.65 else ((nx, ny), (ux, uy))
            else:
                e = rng.choice(all_edges)
        else:
            e = rng.choice(all_edges)
        if e in new_edges:
            if e not in prot:
                new_edges.remove(e)
        else:
            new_edges.add(e)

    if new_edges == circuit.edges:
        return None
    return circuit_with_edges(circuit, new_edges)


def prim_shorten_chain(
    circuit: Circuit,
    rng: random.Random,
    *,
    protected_edges: set[Edge] | None = None,
) -> Circuit | None:
    """Shorten a meandering internal chain of degree (1,1) nodes via shorter BFS path."""
    prot = protected_edges or set()
    if len(circuit.edges) < 4:
        return None
    out_adj, in_adj = edge_set_to_adj(circuit.edges)
    ports = set(circuit.inputs.values()) | set(circuit.outputs.values())
    prot_nodes = active_nodes_of(prot)

    # Identify internal degree (1,1) vertices
    internal_11 = {
        n
        for n in active_nodes_of(circuit.edges)
        if len(in_adj.get(n, ())) == 1
        and len(out_adj.get(n, ())) == 1
        and n not in ports
        and n not in prot_nodes
    }
    if not internal_11:
        return None

    # Extract maximal chains u -> v1 -> ... -> vk -> w
    chains: list[list[Coord]] = []
    visited_mid: set[Coord] = set()
    for mid in internal_11:
        if mid in visited_mid:
            continue
        # Walk back to start of chain
        cur = mid
        seen_local = {cur}
        while True:
            prev = in_adj[cur][0]
            if prev in internal_11 and prev not in seen_local:
                cur = prev
                seen_local.add(cur)
            else:
                start = prev
                break
        chain = [start, cur]
        visited_mid.add(cur)
        while True:
            nxt = out_adj[cur][0]
            chain.append(nxt)
            if nxt in internal_11 and nxt not in visited_mid:
                visited_mid.add(nxt)
                cur = nxt
            else:
                break
        if len(chain) >= 4:
            chains.append(chain)

    if not chains:
        return None

    rng.shuffle(chains)
    for chain in chains:
        chain_edges = path_to_edges(chain)
        if any(e in prot for e in chain_edges):
            continue
        old_len = len(chain) - 1
        u, w = chain[0], chain[-1]
        if abs(u[0] - w[0]) + abs(u[1] - w[1]) >= old_len:
            continue
        remaining_edges = set(circuit.edges) - set(chain_edges)
        blocked = active_nodes_of(remaining_edges) - {u, w}
        shorter = bfs_shortest_path(circuit.width, circuit.height, u, w, blocked, rng=rng)
        if shorter is None or len(shorter) - 1 >= old_len:
            continue
        new_edges = remaining_edges | set(path_to_edges(shorter))
        if new_edges != circuit.edges:
            return circuit_with_edges(circuit, new_edges)
    return None


def prim_prune_dead_ends(
    circuit: Circuit,
    rng: random.Random,
    *,
    protected_edges: set[Edge] | None = None,
) -> Circuit | None:
    """Keep only edges lying on directed walks from inputs to outputs."""
    del rng
    cleaned = prune_dead_ends_edges(
        circuit.edges, circuit.inputs, circuit.outputs, protected_edges=protected_edges
    )
    if cleaned == circuit.edges:
        return None
    return circuit_with_edges(circuit, cleaned)


PrimitiveOpFn = Callable[..., Circuit | None]

PRIMITIVE_OPERATORS: dict[str, PrimitiveOpFn] = {
    "prim_route_path": prim_route_path,
    "prim_attach_cycle": prim_attach_cycle,
    "prim_parallel_detour": prim_parallel_detour,
    "prim_toggle_edges": prim_toggle_edges,
    "prim_shorten_chain": prim_shorten_chain,
    "prim_prune_dead_ends": prim_prune_dead_ends,
}


class PrimitiveOperatorSet:
    """Identical starting operator set shared by B0, B1, ablations, and Inventor_RSI."""

    def __init__(self) -> None:
        self._ops: dict[str, PrimitiveOpFn] = dict(PRIMITIVE_OPERATORS)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._ops.keys())

    def apply(
        self,
        name: str,
        circuit: Circuit,
        rng: random.Random,
        *,
        protected_edges: set[Edge] | None = None,
    ) -> Circuit | None:
        return self._ops[name](circuit, rng, protected_edges=protected_edges)
