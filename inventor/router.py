"""General vertex-disjoint planar 2D placer and delay-matched orthogonal router.

Turns synthesized ProgramDAGs into physically valid Impuls circuits without hardcoding
coordinates or port names, and verifies every physical layout strictly via TaskBoardAdapter
(BudgetedSimulator).
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass
from typing import Any

from inventor.adapter import OperatorRegistry, TaskBoardAdapter
from inventor.composer import ProgramDAG
from judges.noga01_hra_judge import BudgetExceededError
from sim.grid import ORTHOGONAL_DELTAS, Circuit, Coord, Edge, PhysicsConfig


@dataclass
class RoutingResult:
    circuit: Circuit
    passed: bool
    zones: list[dict[str, Any]]
    calls_used: int
    attempts: int


def _manhattan(a: Coord, b: Coord) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _neighbors(cell: Coord, width: int, height: int) -> list[Coord]:
    x, y = cell
    res: list[Coord] = []
    for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
        nx, ny = x + dx, y + dy
        if 0 <= nx < width and 0 <= ny < height:
            res.append((nx, ny))
    return res


def _bfs_shortest(
    start: Coord,
    goal: Coord,
    blocked: set[Coord],
    width: int,
    height: int,
    rng: random.Random | None = None,
) -> list[Coord] | None:
    if start == goal:
        return [start]
    deltas = [(0, -1), (1, 0), (0, 1), (-1, 0)]
    if rng is not None:
        rng.shuffle(deltas)
    q: deque[Coord] = deque([start])
    parent: dict[Coord, Coord | None] = {start: None}
    while q:
        cx, cy = q.popleft()
        for dx, dy in deltas:
            nx, ny = cx + dx, cy + dy
            nxt = (nx, ny)
            if not (0 <= nx < width and 0 <= ny < height):
                continue
            if nxt != goal and nxt in blocked:
                continue
            if nxt in parent:
                continue
            parent[nxt] = (cx, cy)
            if nxt == goal:
                path: list[Coord] = []
                cur: Coord | None = nxt
                while cur is not None:
                    path.append(cur)
                    cur = parent[cur]
                path.reverse()
                return path
            q.append(nxt)
    return None


def _splice_u_bend(
    path: list[Coord],
    blocked: set[Coord],
    width: int,
    height: int,
    rng: random.Random,
) -> list[Coord] | None:
    """Extend a simple orthogonal path by +2 steps via a vertex-disjoint U-bend."""
    occupied = blocked | set(path)
    indices = list(range(len(path) - 1))
    rng.shuffle(indices)
    for i in indices:
        ax, ay = path[i]
        bx, by = path[i + 1]
        dx, dy = bx - ax, by - ay
        perps = [(-dy, dx), (dy, -dx)]
        rng.shuffle(perps)
        for nx, ny in perps:
            q1 = (ax + nx, ay + ny)
            q2 = (bx + nx, by + ny)
            if (
                0 <= q1[0] < width
                and 0 <= q1[1] < height
                and 0 <= q2[0] < width
                and 0 <= q2[1] < height
                and q1 not in occupied
                and q2 not in occupied
            ):
                return path[: i + 1] + [q1, q2] + path[i + 1 :]
    return None


def _dfs_exact_length(
    start: Coord,
    goal: Coord,
    target_len: int,
    blocked: set[Coord],
    width: int,
    height: int,
    rng: random.Random,
    node_cap: int = 2500,
) -> list[Coord] | None:
    """Bounded DFS fallback finding a simple path of exact length `target_len`."""
    visited = {start}
    path = [start]
    nodes_expanded = 0

    def _rec(curr: Coord, rem: int) -> bool:
        nonlocal nodes_expanded
        nodes_expanded += 1
        if nodes_expanded > node_cap:
            return False
        if rem == 0:
            return curr == goal
        dist = _manhattan(curr, goal)
        if dist > rem or ((rem - dist) & 1) != 0:
            return False

        nbrs = _neighbors(curr, width, height)
        rng.shuffle(nbrs)
        # Prefer moving toward goal when rem is tight, or exploring freely when slack exists
        nbrs.sort(key=lambda c: _manhattan(c, goal) + (0.0 if rem <= dist + 2 else rng.random() * 2.0))
        for nxt in nbrs:
            if nxt in visited:
                continue
            if nxt != goal and nxt in blocked:
                continue
            if nxt == goal and rem != 1:
                continue
            visited.add(nxt)
            path.append(nxt)
            if _rec(nxt, rem - 1):
                return True
            path.pop()
            visited.remove(nxt)
        return False

    return list(path) if _rec(start, target_len) else None


def find_path_exact_length(
    start: Coord,
    goal: Coord,
    target_len: int,
    blocked: set[Coord],
    width: int,
    height: int,
    rng: random.Random,
) -> list[Coord] | None:
    """Find a vertex-disjoint simple orthogonal path of exact length `target_len`."""
    dist = _manhattan(start, goal)
    if target_len < dist or ((target_len - dist) & 1) != 0:
        return None
    if start == goal:
        return [start] if target_len == 0 else None

    shortest = _bfs_shortest(start, goal, blocked, width, height, rng)
    if shortest is None:
        return None
    if len(shortest) - 1 > target_len:
        return None
    if len(shortest) - 1 == target_len:
        return shortest

    cur = list(shortest)
    while len(cur) - 1 < target_len:
        stretched = _splice_u_bend(cur, blocked, width, height, rng)
        if stretched is None:
            return _dfs_exact_length(start, goal, target_len, blocked, width, height, rng)
        cur = stretched
    return cur


def _add_path_edges(edges: set[Edge], path: list[Coord]) -> None:
    for i in range(len(path) - 1):
        edges.add((path[i], path[i + 1]))


def route_two_equal_paths(
    src: Coord,
    n1: Coord,
    n2: Coord,
    target_len: int,
    blocked: set[Coord],
    width: int,
    height: int,
    rng: random.Random,
) -> tuple[list[Coord], list[Coord]] | None:
    """Route two vertex-disjoint paths (src -> n1) and (src -> n2) of identical length."""
    for a, b in ((n1, n2), (n2, n1)):
        p_a = find_path_exact_length(src, a, target_len, blocked | {b}, width, height, rng)
        if p_a is None:
            continue
        p_b = find_path_exact_length(
            src, b, target_len, blocked | set(p_a[1:]), width, height, rng
        )
        if p_b is not None:
            return (p_a, p_b) if a == n1 else (p_b, p_a)
    return None


# ---------------------------------------------------------------------------
# General Inhibit gate router (3-input collision hub: 1 data + 2 equal control)
# ---------------------------------------------------------------------------


def _try_route_inhibit_gate(
    data_src: Coord,
    data_delay: int,
    ctrl_src: Coord,
    ctrl_delay: int,
    hub: Coord,
    exit_target: Coord | None,
    used_cells: set[Coord],
    reserved_ports: set[Coord],
    width: int,
    height: int,
    rng: random.Random,
    *,
    sync_with_data: bool,
    max_hub_delay: int = 18,
    max_ctrl_len: int = 12,
    fixed_data_neighbor: Coord | None = None,
    fixed_exit_neighbor: Coord | None = None,
) -> tuple[set[Edge], set[Coord], int, Coord | None, dict[str, Any]] | None:
    """Route an INHIBIT gate at `hub` (data AND NOT ctrl).

    If `fixed_data_neighbor` is given (e.g. LOOP_GATE corner on an existing loop),
    only routes the 2 equal-length control paths into `hub`.
    """
    nbrs = _neighbors(hub, width, height)
    if fixed_data_neighbor is None and len(nbrs) < 3:
        return None

    base_blocked = (used_cells | reserved_ports) - {data_src, ctrl_src, hub}

    # Case A: LOOP_GATE corner on an existing MemoryBrick loop (data already enters from loop!)
    if fixed_data_neighbor is not None:
        free_nbrs = [n for n in nbrs if n not in used_cells and (n not in reserved_ports or n == ctrl_src)]
        if len(free_nbrs) < 2:
            return None
        pairs = [
            (free_nbrs[i], free_nbrs[j])
            for i in range(len(free_nbrs))
            for j in range(i + 1, len(free_nbrs))
        ]
        pairs.sort(key=lambda ab: _manhattan(ctrl_src, ab[0]) + _manhattan(ctrl_src, ab[1]))
        for n1, n2 in pairs:
            d1 = _manhattan(ctrl_src, n1)
            d2 = _manhattan(ctrl_src, n2)
            min_len = max(d1, d2)
            # Parity check: both n1 and n2 are neighbors of hub, so they ALWAYS share parity!
            for seg_len in range(min_len, min(min_len + 5, max_ctrl_len), 2):
                pair_paths = route_two_equal_paths(
                    ctrl_src, n1, n2, seg_len, base_blocked | {hub}, width, height, rng
                )
                if pair_paths is not None:
                    p1, p2 = pair_paths
                    edges: set[Edge] = set()
                    _add_path_edges(edges, p1 + [hub])
                    _add_path_edges(edges, p2 + [hub])
                    new_cells = set(p1) | set(p2) | {hub}
                    xs = [c[0] for c in new_cells]
                    ys = [c[1] for c in new_cells]
                    zone = {
                        "id": f"zone_inhibit_{hub[0]}_{hub[1]}",
                        "label": "Bramka INHIBIT (bramkowanie pętli)",
                        "x1": min(xs),
                        "y1": min(ys),
                        "x2": max(xs),
                        "y2": max(ys),
                        "color": "violet",
                    }
                    return edges, new_cells, data_delay, None, zone
        return None

    # Case B: Standalone 3-input INHIBIT hub (needs n_data, n_c1, n_c2, plus optional free n_out)
    if hub in used_cells or (hub in reserved_ports and hub != exit_target):
        return None
    if len(nbrs) < (3 if hub == exit_target else 4):
        return None

    free_nbrs = [
        n
        for n in nbrs
        if n not in used_cells and (n not in reserved_ports or n in (data_src, ctrl_src, exit_target))
    ]
    if len(free_nbrs) < (3 if hub == exit_target else 4):
        return None

    # Pick exit neighbor closest to exit_target (if hub != exit_target)
    if fixed_exit_neighbor is not None:
        exit_choices = [fixed_exit_neighbor] if fixed_exit_neighbor in free_nbrs else []
    elif hub == exit_target:
        exit_choices = [None]
    else:
        exit_choices = sorted(
            free_nbrs,
            key=lambda n: _manhattan(n, exit_target) if exit_target is not None else 0,
        )[:2]

    for n_out in exit_choices:
        rem = [n for n in free_nbrs if n != n_out]
        if len(rem) < 3:
            continue
        # Rank which neighbor takes data (closest to data_src)
        rem_sorted = sorted(rem, key=lambda n: _manhattan(n, data_src))
        for n_data in rem_sorted[:2]:
            others = [n for n in rem if n != n_data]
            n_c1, n_c2 = others[0], others[1]

            guard = {hub, n_c1, n_c2}
            if n_out is not None:
                guard.add(n_out)

            # Shortest feasible data path to n_data
            p_data_min = _bfs_shortest(data_src, n_data, base_blocked | guard, width, height, rng)
            if p_data_min is None:
                continue
            min_d_edge = len(p_data_min)  # includes n_data -> hub

            # Shortest feasible control paths
            d_c1_lb = _manhattan(ctrl_src, n_c1) + 1
            d_c2_lb = _manhattan(ctrl_src, n_c2) + 1
            min_c_edge = max(d_c1_lb, d_c2_lb)

            if sync_with_data:
                # Require data_delay + L_d == ctrl_delay + L_c
                # Check parity compatibility first
                if ((data_delay + min_d_edge) - (ctrl_delay + min_c_edge)) % 2 != 0:
                    continue
                target_hub_min = max(data_delay + min_d_edge, ctrl_delay + min_c_edge)
                for target_hub in range(target_hub_min, min(target_hub_min + 7, max_hub_delay + 1), 2):
                    len_d_seg = target_hub - data_delay - 1
                    len_c_seg = target_hub - ctrl_delay - 1
                    if len_c_seg + 1 > max_ctrl_len or len_d_seg < 0 or len_c_seg < 0:
                        continue
                    p_d = find_path_exact_length(
                        data_src, n_data, len_d_seg, base_blocked | guard, width, height, rng
                    )
                    if p_d is None:
                        continue
                    c_blocked = base_blocked | set(p_d[1:]) | {hub}
                    if n_out is not None:
                        c_blocked.add(n_out)
                    pair_paths = route_two_equal_paths(
                        ctrl_src, n_c1, n_c2, len_c_seg, c_blocked, width, height, rng
                    )
                    if pair_paths is not None:
                        p_c1, p_c2 = pair_paths
                        edges = set()
                        _add_path_edges(edges, p_d + [hub])
                        _add_path_edges(edges, p_c1 + [hub])
                        _add_path_edges(edges, p_c2 + [hub])
                        new_cells = set(p_d) | set(p_c1) | set(p_c2) | {hub}
                        ctrl_cells = set(p_c1) | set(p_c2) | {hub}
                        zone = {
                            "id": f"zone_inhibit_{hub[0]}_{hub[1]}",
                            "label": "Bramka INHIBIT (X AND NOT Y)",
                            "x1": min(c[0] for c in ctrl_cells),
                            "y1": min(c[1] for c in ctrl_cells),
                            "x2": max(c[0] for c in ctrl_cells),
                            "y2": max(c[1] for c in ctrl_cells),
                            "color": "violet",
                        }
                        return edges, new_cells, target_hub, n_out, zone
            else:
                # Asynchronous window gate (MUTE / SEL): only two control branches must match each other
                p_d = p_data_min
                c_blocked = base_blocked | set(p_d[1:]) | {hub}
                if n_out is not None:
                    c_blocked.add(n_out)
                for len_c_seg in range(min_c_edge - 1, min(min_c_edge + 5, max_ctrl_len), 2):
                    pair_paths = route_two_equal_paths(
                        ctrl_src, n_c1, n_c2, len_c_seg, c_blocked, width, height, rng
                    )
                    if pair_paths is not None:
                        p_c1, p_c2 = pair_paths
                        edges = set()
                        _add_path_edges(edges, p_d + [hub])
                        _add_path_edges(edges, p_c1 + [hub])
                        _add_path_edges(edges, p_c2 + [hub])
                        new_cells = set(p_d) | set(p_c1) | set(p_c2) | {hub}
                        ctrl_cells = set(p_c1) | set(p_c2) | {hub}
                        zone = {
                            "id": f"zone_inhibit_{hub[0]}_{hub[1]}",
                            "label": "Bramka INHIBIT (bramkowanie wyjścia)",
                            "x1": min(c[0] for c in ctrl_cells),
                            "y1": min(c[1] for c in ctrl_cells),
                            "x2": max(c[0] for c in ctrl_cells),
                            "y2": max(c[1] for c in ctrl_cells),
                            "color": "violet",
                        }
                        return edges, new_cells, data_delay + min_d_edge, n_out, zone

    return None


# ---------------------------------------------------------------------------
# Combinational DAG Router (Inhibit, DualInhibit, AND, DEMUX)
# ---------------------------------------------------------------------------


def _candidate_hubs(
    anchors: list[Coord],
    width: int,
    height: int,
    reserved_ports: set[Coord],
    rng: random.Random,
    *,
    allow_border: bool = False,
) -> list[Coord]:
    cx = sum(a[0] for a in anchors) / len(anchors)
    cy = sum(a[1] for a in anchors) / len(anchors)
    x_lo = 0 if allow_border else 1
    x_hi = width if allow_border else width - 1
    y_lo = 0 if allow_border else 1
    y_hi = height if allow_border else height - 1
    cells = [
        (x, y)
        for y in range(y_lo, y_hi)
        for x in range(x_lo, x_hi)
        if (x, y) not in reserved_ports
    ]
    cells.sort(key=lambda c: abs(c[0] - cx) + abs(c[1] - cy) + rng.random() * 0.35)
    return cells


def _route_combinational_program(
    prog: ProgramDAG,
    adapter: TaskBoardAdapter,
    rng: random.Random,
    max_layouts: int = 36,
) -> list[tuple[Circuit, list[dict[str, Any]]]]:
    """Generate physically valid planar Circuit layouts for a combinational ProgramDAG."""
    assert prog.comb_outputs is not None
    w, h = adapter.width, adapter.height
    in_map = adapter.inputs
    out_map = adapter.outputs
    reserved = set(in_map.values()) | set(out_map.values())
    layouts: list[tuple[Circuit, list[dict[str, Any]]]] = []

    out_items = list(prog.comb_outputs.items())

    # 1) Single-output combinational cases
    if len(out_items) == 1:
        q_port, expr = out_items[0]
        q_pos = out_map[q_port]
        tag = expr[0]

        if tag == "port":
            p = _bfs_shortest(in_map[expr[1]], q_pos, reserved - {in_map[expr[1]], q_pos}, w, h, rng)
            if p:
                c = adapter.empty_circuit()
                _add_path_edges(c.edges, p)
                layouts.append((c, []))
            return layouts

        if tag == "inhibit":
            p_data, p_ctrl = in_map[expr[1]], in_map[expr[2]]
            hubs = _candidate_hubs([p_data, p_ctrl, q_pos], w, h, reserved, rng)
            for hub in hubs[:max_layouts]:
                res = _try_route_inhibit_gate(
                    p_data, 0, p_ctrl, 0, hub, q_pos, set(), reserved, w, h, rng, sync_with_data=True
                )
                if res is None:
                    continue
                edges, used, _, n_out, zone = res
                assert n_out is not None
                p_out = _bfs_shortest(n_out, q_pos, (used | reserved) - {q_pos}, w, h, rng)
                if p_out is None:
                    continue
                c = adapter.empty_circuit()
                c.edges = set(edges)
                _add_path_edges(c.edges, [hub] + p_out)
                layouts.append((c, [zone]))
                if len(layouts) >= 6:
                    break
            return layouts

        if tag == "dual_inhibit":
            p_data, p_c1, p_c2 = in_map[expr[1]], in_map[expr[2]], in_map[expr[3]]
            # Try both gate orders (c1 then c2, and c2 then c1) for best planarity
            for first_c, second_c in ((p_c1, p_c2), (p_c2, p_c1)):
                hubs1 = _candidate_hubs([p_data, first_c], w, h, reserved, rng)
                for h1 in hubs1[:24]:
                    r1 = _try_route_inhibit_gate(
                        p_data, 0, first_c, 0, h1, q_pos, set(), reserved, w, h, rng,
                        sync_with_data=True, max_hub_delay=10,
                    )
                    if r1 is None:
                        continue
                    e1, u1, d1, n_out1, z1 = r1
                    assert n_out1 is not None
                    hubs2 = _candidate_hubs([n_out1, second_c, q_pos], w, h, reserved | u1, rng)
                    for h2 in hubs2[:24]:
                        if h2 in u1 or h2 == n_out1:
                            continue
                        r2 = _try_route_inhibit_gate(
                            n_out1, d1 + 1, second_c, 0, h2, q_pos,
                            u1 | {n_out1}, reserved, w, h, rng,
                            sync_with_data=True, max_hub_delay=18, max_ctrl_len=14,
                        )
                        if r2 is None:
                            continue
                        e2, u2, _, n_out2, z2 = r2
                        assert n_out2 is not None
                        p_out = _bfs_shortest(
                            n_out2, q_pos, (u1 | u2 | reserved) - {q_pos}, w, h, rng
                        )
                        if p_out is None:
                            continue
                        c = adapter.empty_circuit()
                        c.edges = set(e1) | set(e2) | {(h1, n_out1)}
                        _add_path_edges(c.edges, [h2] + p_out)
                        layouts.append((c, [z1, z2]))
                        if len(layouts) >= 6:
                            return layouts
            return layouts

        if tag == "and":
            # AND(a, b) = a XOR INHIBIT(a, b) (also symmetric: b XOR INHIBIT(b, a))
            a_pos, b_pos = in_map[expr[1]], in_map[expr[2]]
            for data_p, ctrl_p in ((a_pos, b_pos), (b_pos, a_pos)):
                hubs1 = _candidate_hubs([data_p, ctrl_p], w, h, reserved, rng)
                for h1 in hubs1[:16]:
                    r1 = _try_route_inhibit_gate(
                        data_p, 0, ctrl_p, 0, h1, q_pos, set(), reserved, w, h, rng,
                        sync_with_data=True, max_hub_delay=10,
                    )
                    if r1 is None:
                        continue
                    e1, u1, d1, n_out1, z1 = r1
                    assert n_out1 is not None
                    # Place XOR merge J2 receiving u (from n_out1, delay d1+1) and direct data_p (delay 0)
                    j2_cands = _candidate_hubs([n_out1, q_pos], w, h, reserved | u1, rng, allow_border=True)
                    for j2 in j2_cands[:18]:
                        if j2 in u1 or j2 == n_out1:
                            continue
                        # Find output path j2 -> q_pos first
                        p_out = _bfs_shortest(j2, q_pos, (u1 | reserved) - {j2, q_pos}, w, h, rng)
                        if p_out is None:
                            continue
                        blocked_j2 = u1 | reserved | set(p_out[1:])
                        # Try matching delay d_merge = d1 + 1 + len_u == len_direct
                        p_u_min = _bfs_shortest(n_out1, j2, (blocked_j2 - {n_out1, j2}), w, h, rng)
                        if p_u_min is None:
                            continue
                        d_merge_min = max(d1 + 1 + (len(p_u_min) - 1), _manhattan(data_p, j2))
                        if (d_merge_min - _manhattan(data_p, j2)) % 2 != 0:
                            continue
                        for d_merge in range(d_merge_min, min(d_merge_min + 7, 18), 2):
                            len_u = d_merge - (d1 + 1)
                            p_u = find_path_exact_length(
                                n_out1, j2, len_u, blocked_j2 - {n_out1, j2}, w, h, rng
                            )
                            if p_u is None:
                                continue
                            p_dir = find_path_exact_length(
                                data_p, j2, d_merge, (blocked_j2 | set(p_u[:-1])) - {data_p, j2}, w, h, rng
                            )
                            if p_dir is None:
                                continue
                            c = adapter.empty_circuit()
                            c.edges = set(e1) | {(h1, n_out1)}
                            _add_path_edges(c.edges, p_u)
                            _add_path_edges(c.edges, p_dir)
                            _add_path_edges(c.edges, p_out)
                            layouts.append((c, [z1]))
                            if len(layouts) >= 6:
                                return layouts
            return layouts

    # 2) Two-output combinational case (shared-subexpression DEMUX: inhibit + AND)
    if len(out_items) == 2:
        inh_port = None
        and_port = None
        inh_expr = None
        for q_p, ex in out_items:
            if ex[0] == "inhibit":
                inh_port = q_p
                inh_expr = ex
            elif ex[0] == "and":
                and_port = q_p
        if inh_port is not None and and_port is not None and inh_expr is not None:
            data_p = in_map[inh_expr[1]]
            sel_p = in_map[inh_expr[2]]
            q_inh = out_map[inh_port]
            q_and = out_map[and_port]
            hubs1 = _candidate_hubs([data_p, sel_p], w, h, reserved, rng)
            for h1 in hubs1[:16]:
                r1 = _try_route_inhibit_gate(
                    data_p, 0, sel_p, 0, h1, q_and, set(), reserved, w, h, rng,
                    sync_with_data=True, max_hub_delay=10,
                )
                if r1 is None:
                    continue
                e1, u1, d1, split_node, z1 = r1
                assert split_node is not None
                # Route split_node -> q_inh (branch 1: A AND NOT SEL)
                p_inh_out = _bfs_shortest(
                    split_node, q_inh, (u1 | reserved) - {split_node, q_inh}, w, h, rng
                )
                if p_inh_out is None:
                    continue
                used_after_inh = u1 | set(p_inh_out)
                # Place XOR merge J2 for branch 2: A XOR (A AND NOT SEL) = A AND SEL -> q_and
                j2_cands = _candidate_hubs(
                    [split_node, q_and], w, h, reserved | used_after_inh, rng, allow_border=True
                )
                for j2 in j2_cands[:18]:
                    p_and_out = _bfs_shortest(
                        j2, q_and, (used_after_inh | reserved) - {j2, q_and}, w, h, rng
                    )
                    if p_and_out is None:
                        continue
                    blocked_j2 = used_after_inh | reserved | set(p_and_out[1:])
                    p_u_min = _bfs_shortest(
                        split_node, j2, blocked_j2 - {split_node, j2}, w, h, rng
                    )
                    if p_u_min is None:
                        continue
                    d_merge_min = max(d1 + 1 + (len(p_u_min) - 1), _manhattan(data_p, j2))
                    if (d_merge_min - _manhattan(data_p, j2)) % 2 != 0:
                        continue
                    for d_merge in range(d_merge_min, min(d_merge_min + 7, 18), 2):
                        len_u = d_merge - (d1 + 1)
                        p_u = find_path_exact_length(
                            split_node, j2, len_u, blocked_j2 - {split_node, j2}, w, h, rng
                        )
                        if p_u is None:
                            continue
                        p_dir = find_path_exact_length(
                            data_p,
                            j2,
                            d_merge,
                            (blocked_j2 | set(p_u[:-1])) - {data_p, j2},
                            w,
                            h,
                            rng,
                        )
                        if p_dir is None:
                            continue
                        c = adapter.empty_circuit()
                        c.edges = set(e1) | {(h1, split_node)}
                        _add_path_edges(c.edges, p_inh_out)
                        _add_path_edges(c.edges, p_u)
                        _add_path_edges(c.edges, p_dir)
                        _add_path_edges(c.edges, p_and_out)
                        layouts.append((c, [z1]))
                        if len(layouts) >= 6:
                            return layouts

    return layouts


# ---------------------------------------------------------------------------
# Stateful MemoryBrick(L) + InhibitBrick Planar 2D Router
# ---------------------------------------------------------------------------


def _enum_rectangle_loops(
    period: int,
    width: int,
    height: int,
    blocked: set[Coord],
) -> list[tuple[list[Coord], tuple[int, int, int, int]]]:
    """Enumerate all valid rectangular directed cycles of perimeter `period` on the grid."""
    if period < 4 or period % 2 != 0:
        return []
    half = period // 2
    dims = [(rw, half - rw) for rw in range(1, half) if rw < width and (half - rw) < height]
    results: list[tuple[list[Coord], tuple[int, int, int, int]]] = []

    for rw, rh in dims:
        for y0 in range(0, height - rh):
            for x0 in range(0, width - rw):
                x1, y1 = x0 + rw, y0 + rh
                corners_cw = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
                nodes_cw: list[Coord] = []
                for idx in range(4):
                    sx, sy = corners_cw[idx]
                    ex, ey = corners_cw[(idx + 1) % 4]
                    dx = 0 if sx == ex else (1 if ex > sx else -1)
                    dy = 0 if sy == ey else (1 if ey > sy else -1)
                    cx, cy = sx, sy
                    while (cx, cy) != (ex, ey):
                        nodes_cw.append((cx, cy))
                        cx += dx
                        cy += dy
                if any(c in blocked for c in nodes_cw):
                    continue
                bbox = (x0, y0, x1, y1)
                results.append((nodes_cw, bbox))
                results.append((list(reversed(nodes_cw)), bbox))
    return results


def _route_stateful_program(
    prog: ProgramDAG,
    adapter: TaskBoardAdapter,
    rng: random.Random,
) -> list[tuple[Circuit, list[dict[str, Any]]]]:
    """Place MemoryBrick(L) and compose pre-mask / loop-gate / post-mute / post-demux cleanly."""
    assert prog.mem_period is not None
    assert prog.data_port is not None

    w, h = adapter.width, adapter.height
    in_map = adapter.inputs
    out_map = adapter.outputs
    reserved = set(in_map.values()) | set(out_map.values())
    L = prog.mem_period

    data_pos = in_map[prog.data_port]
    mask_pos = in_map[prog.pre_mask_port] if prog.pre_mask_port else None
    gate_pos = in_map[prog.loop_gate_port] if prog.loop_gate_port else None
    mute_pos = in_map[prog.post_mute_port] if prog.post_mute_port else None
    demux_pos = in_map[prog.post_demux_port] if prog.post_demux_port else None
    out_ports = adapter.output_ports

    layouts: list[tuple[Circuit, list[dict[str, Any]]]] = []

    # 1) Optional pre-loop INHIBIT(data, mask) stage
    pre_stages: list[tuple[set[Edge], set[Coord], Coord, int, list[dict[str, Any]]]] = []
    if mask_pos is not None:
        out_hint = out_map[out_ports[0]]
        hubs = _candidate_hubs([data_pos, mask_pos], w, h, reserved, rng)
        for h1 in hubs[:24]:
            r1 = _try_route_inhibit_gate(
                data_pos, 0, mask_pos, 0, h1, out_hint, set(), reserved, w, h, rng,
                sync_with_data=True, max_hub_delay=10,
            )
            if r1 is None:
                continue
            e1, u1, d1, n_out1, z1 = r1
            if n_out1 is None:
                continue
            pre_stages.append((set(e1) | {(h1, n_out1)}, u1 | {n_out1}, n_out1, d1 + 1, [z1]))
            if len(pre_stages) >= 8:
                break
    else:
        pre_stages.append((set(), set(), data_pos, 0, []))

    for pre_edges, pre_used, feed_src, feed_delay, pre_zones in pre_stages:
        all_loops = _enum_rectangle_loops(L, w, h, reserved | pre_used)
        if not all_loops:
            continue

        # Geometrically rank loop placements: near feed_src (left), near gate_pos if any,
        # leaving room for downstream mute/demux if needed.
        downstream_target = (
            mute_pos or demux_pos or out_map[out_ports[0]]
        )

        def _loop_rank(item: tuple[list[Coord], tuple[int, int, int, int]]) -> float:
            _, (x0, y0, x1, y1) = item
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            score = abs(cx - feed_src[0]) + abs(cy - feed_src[1])
            if gate_pos is not None:
                score += 1.6 * (abs(cx - gate_pos[0]) + abs(cy - gate_pos[1]))
            if mute_pos is not None or demux_pos is not None:
                # Keep loop slightly upstream of downstream gate control port
                if x1 >= downstream_target[0]:
                    score += 8.0
                score += 0.5 * abs(cx - (feed_src[0] + downstream_target[0]) / 2.0)
            else:
                score += 0.5 * abs(cx - out_map[out_ports[0]][0])
            return score + rng.random() * 0.25

        all_loops.sort(key=_loop_rank)

        for loop_nodes, (x0, y0, x1, y1) in all_loops[:36]:
            loop_set = set(loop_nodes)
            loop_edges: set[Edge] = {
                (loop_nodes[i], loop_nodes[(i + 1) % L]) for i in range(L)
            }
            loop_zone = {
                "id": f"zone_mem_{L}_{x0}_{y0}",
                "label": f"Klocek: Pamięć pętlowa {L}-bit",
                "x1": x0,
                "y1": y0,
                "x2": x1,
                "y2": y1,
                "color": "cyan",
            }
            corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

            # Choose DATA_IN corner closest to feed_src and DATA_OUT corner closest to downstream target
            data_in = min(corners, key=lambda c: _manhattan(c, feed_src))
            other_corners = [c for c in corners if c != data_in]
            out_target = out_map[out_ports[0]] if (mute_pos is None and demux_pos is None) else downstream_target
            data_out_choices = sorted(other_corners, key=lambda c: _manhattan(c, out_target))[:2]

            for data_out in data_out_choices:
                # Route feed_src -> data_in
                p_in = _bfs_shortest(
                    feed_src,
                    data_in,
                    (pre_used | loop_set | reserved) - {feed_src, data_in},
                    w,
                    h,
                    rng,
                )
                if p_in is None:
                    continue
                cur_edges = set(pre_edges) | set(loop_edges)
                _add_path_edges(cur_edges, p_in)
                cur_used = pre_used | loop_set | set(p_in)
                cur_zones = list(pre_zones) + [loop_zone]

                # Distance around loop from data_in to data_out
                idx_in = loop_nodes.index(data_in)
                idx_out = loop_nodes.index(data_out)
                loop_arc = (idx_out - idx_in) % L
                delay_at_out = feed_delay + (len(p_in) - 1) + loop_arc

                # Optional LOOP_GATE (INHIBIT on a free corner of the loop!)
                if gate_pos is not None:
                    gate_corners = [
                        c for c in corners if c != data_in and c != data_out
                    ]
                    gate_corners.sort(key=lambda c: _manhattan(c, gate_pos))
                    gate_routed = False
                    for g_corner in gate_corners:
                        prev_in_loop = loop_nodes[(loop_nodes.index(g_corner) - 1) % L]
                        g_res = _try_route_inhibit_gate(
                            prev_in_loop,
                            0,
                            gate_pos,
                            0,
                            g_corner,
                            None,
                            cur_used,
                            reserved,
                            w,
                            h,
                            rng,
                            sync_with_data=False,
                            max_ctrl_len=7,
                            fixed_data_neighbor=prev_in_loop,
                        )
                        if g_res is not None:
                            g_edges, g_cells, _, _, g_zone = g_res
                            cur_edges |= g_edges
                            cur_used |= g_cells
                            cur_zones.append(g_zone)
                            gate_routed = True
                            break
                    if not gate_routed:
                        continue

                # Downstream stage:
                if mute_pos is None and demux_pos is None:
                    # Direct output wire data_out -> out_port
                    q_pos = out_map[out_ports[0]]
                    p_out = _bfs_shortest(
                        data_out, q_pos, (cur_used | reserved) - {data_out, q_pos}, w, h, rng
                    )
                    if p_out is None:
                        continue
                    total_delay = delay_at_out + (len(p_out) - 1)
                    if total_delay > 24:
                        continue
                    c = adapter.empty_circuit()
                    c.edges = set(cur_edges)
                    _add_path_edges(c.edges, p_out)
                    layouts.append((c, cur_zones))
                    if len(layouts) >= 6:
                        return layouts

                elif mute_pos is not None:
                    # External non-destructive INHIBIT(loop_out, MUTE) -> out_port
                    q_pos = out_map[out_ports[0]]
                    hubs = _candidate_hubs([data_out, mute_pos, q_pos], w, h, reserved | cur_used, rng)
                    for hub in hubs[:14]:
                        r_m = _try_route_inhibit_gate(
                            data_out, delay_at_out, mute_pos, 0, hub, q_pos,
                            cur_used, reserved, w, h, rng,
                            sync_with_data=False, max_ctrl_len=7,
                        )
                        if r_m is None:
                            continue
                        m_edges, m_cells, d_hub, n_out, m_zone = r_m
                        assert n_out is not None
                        p_out = _bfs_shortest(
                            n_out, q_pos, (cur_used | m_cells | reserved) - {q_pos}, w, h, rng
                        )
                        if p_out is None:
                            continue
                        if d_hub + len(p_out) > 22:
                            continue
                        c = adapter.empty_circuit()
                        c.edges = set(cur_edges) | set(m_edges)
                        _add_path_edges(c.edges, [hub] + p_out)
                        layouts.append((c, cur_zones + [m_zone]))
                        if len(layouts) >= 6:
                            return layouts

                elif demux_pos is not None:
                    # External DEMUX(loop_out, SEL) -> B1 (inhibit), B2 (AND = m XOR inhibit)
                    assert prog.demux_inhibit_out_port is not None
                    assert prog.demux_and_out_port is not None
                    q_inh = out_map[prog.demux_inhibit_out_port]
                    q_and = out_map[prog.demux_and_out_port]
                    hubs1 = _candidate_hubs([data_out, demux_pos], w, h, reserved | cur_used, rng)
                    for h1 in hubs1[:14]:
                        r1 = _try_route_inhibit_gate(
                            data_out, delay_at_out, demux_pos, 0, h1, q_and,
                            cur_used, reserved, w, h, rng,
                            sync_with_data=False, max_ctrl_len=7,
                        )
                        if r1 is None:
                            continue
                        e1, u1, d1, split_node, z1 = r1
                        assert split_node is not None
                        p_inh_out = _bfs_shortest(
                            split_node,
                            q_inh,
                            (cur_used | u1 | reserved) - {split_node, q_inh},
                            w,
                            h,
                            rng,
                        )
                        if p_inh_out is None:
                            continue
                        used_after_inh = cur_used | u1 | set(p_inh_out)
                        j2_cands = _candidate_hubs(
                            [split_node, q_and],
                            w,
                            h,
                            reserved | used_after_inh,
                            rng,
                            allow_border=True,
                        )
                        for j2 in j2_cands[:16]:
                            p_and_out = _bfs_shortest(
                                j2, q_and, (used_after_inh | reserved) - {j2, q_and}, w, h, rng
                            )
                            if p_and_out is None:
                                continue
                            blocked_j2 = used_after_inh | reserved | set(p_and_out[1:])
                            p_u_min = _bfs_shortest(
                                split_node, j2, blocked_j2 - {split_node, j2}, w, h, rng
                            )
                            if p_u_min is None:
                                continue
                            # Equal delay from data_out: (d1 - delay_at_out) + 1 + len_u == len_direct
                            u_offset = (d1 - delay_at_out) + 1
                            min_dir = max(u_offset + (len(p_u_min) - 1), _manhattan(data_out, j2))
                            if (min_dir - _manhattan(data_out, j2)) % 2 != 0:
                                continue
                            for len_dir in range(min_dir, min(min_dir + 7, 16), 2):
                                len_u = len_dir - u_offset
                                if len_u < 0:
                                    continue
                                if delay_at_out + len_dir + (len(p_and_out) - 1) > 26:
                                    continue
                                p_u = find_path_exact_length(
                                    split_node, j2, len_u, blocked_j2 - {split_node, j2}, w, h, rng
                                )
                                if p_u is None:
                                    continue
                                p_dir = find_path_exact_length(
                                    data_out,
                                    j2,
                                    len_dir,
                                    (blocked_j2 | set(p_u[:-1])) - {data_out, j2},
                                    w,
                                    h,
                                    rng,
                                )
                                if p_dir is None:
                                    continue
                                c = adapter.empty_circuit()
                                c.edges = set(cur_edges) | set(e1) | {(h1, split_node)}
                                _add_path_edges(c.edges, p_inh_out)
                                _add_path_edges(c.edges, p_u)
                                _add_path_edges(c.edges, p_dir)
                                _add_path_edges(c.edges, p_and_out)
                                layouts.append((c, cur_zones + [z1]))
                                if len(layouts) >= 4:
                                    return layouts

    return layouts


def route_and_verify_programs(
    programs: list[ProgramDAG],
    adapter: TaskBoardAdapter,
    rng: random.Random,
    registry: OperatorRegistry | None = None,
) -> RoutingResult | None:
    """Physically route synthesized ProgramDAGs and verify strictly on BudgetedSimulator."""
    if not programs or adapter.remaining_calls <= 0:
        return None

    start_calls = adapter.sim_calls
    attempts = 0
    best_cand: Circuit | None = None
    best_acc = -1.0
    best_zones: list[dict[str, Any]] = []

    for prog in programs[:6]:
        if adapter.remaining_calls <= 0:
            break
        if prog.kind == "combinational":
            layouts = _route_combinational_program(prog, adapter, rng)
        else:
            layouts = _route_stateful_program(prog, adapter, rng)

        for circuit, zones in layouts:
            if adapter.remaining_calls <= 0:
                break
            calls_before = adapter.sim_calls
            attempts += 1
            try:
                passed, acc, _ = adapter.evaluate_public(circuit, early_stop=True)
            except BudgetExceededError:
                break

            if registry is not None:
                registry.record(
                    f"compose_route_{prog.kind}",
                    calls_spent=adapter.sim_calls - calls_before,
                    improved=passed or (acc > best_acc),
                )

            if passed:
                return RoutingResult(
                    circuit=circuit,
                    passed=True,
                    zones=zones,
                    calls_used=adapter.sim_calls - start_calls,
                    attempts=attempts,
                )
            if acc > best_acc:
                best_acc = acc
                best_cand = circuit
                best_zones = zones

    if best_cand is not None:
        return RoutingResult(
            circuit=best_cand,
            passed=False,
            zones=best_zones,
            calls_used=adapter.sim_calls - start_calls,
            attempts=attempts,
        )
    return None
