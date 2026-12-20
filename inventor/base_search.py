"""Shared strengthened graph search engine (common parity baseline across all 5 variants)."""

from __future__ import annotations

import random
from collections import deque
from typing import Any

from inventor.adapter import OperatorRegistry, TaskBoardAdapter
from judges.noga01_hra_judge import BudgetExceededError
from sim.grid import ORTHOGONAL_DELTAS, Circuit, Coord, Edge, PhysicsConfig


def _bfs_shortest_path(
    start: Coord,
    goal: Coord,
    width: int,
    height: int,
    blocked: set[Coord],
    rng: random.Random,
) -> list[Coord] | None:
    if start == goal:
        return [start]
    deltas = list(ORTHOGONAL_DELTAS)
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


def _path_edges(path: list[Coord]) -> list[Edge]:
    return [(path[i], path[i + 1]) for i in range(len(path) - 1)]


def _prune_dead_ends(circuit: Circuit) -> set[Edge]:
    """Keep only edges on directed walks from some input port to some output port."""
    if not circuit.edges:
        return set()
    fwd: dict[Coord, list[Coord]] = {}
    rev: dict[Coord, list[Coord]] = {}
    for u, v in circuit.edges:
        fwd.setdefault(u, []).append(v)
        rev.setdefault(v, []).append(u)

    from_in: set[Coord] = set(circuit.inputs.values())
    q: deque[Coord] = deque(from_in)
    while q:
        u = q.popleft()
        for v in fwd.get(u, ()):
            if v not in from_in:
                from_in.add(v)
                q.append(v)

    to_out: set[Coord] = set(circuit.outputs.values())
    q = deque(to_out)
    while q:
        v = q.popleft()
        for u in rev.get(v, ()):
            if u not in to_out:
                to_out.add(u)
                q.append(u)

    live = from_in & to_out
    return {(u, v) for u, v in circuit.edges if u in live and v in live}


def _select_probe_case_index(public_cases: tuple[dict[str, Any], ...]) -> int:
    """Pick the most informative non-silent public case purely by input pulse count."""
    best_idx = 0
    best_score = -1
    for idx, case in enumerate(public_cases):
        total_pulses = sum(sum(seq) for seq in case["inputs"].values())
        # Prefer cases with small non-zero pulse count (1..16 pulses) for crisp initial gradient
        if total_pulses == 0:
            score = 0
        elif total_pulses <= 16:
            score = 1000 - total_pulses
        else:
            score = 500
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def _build_rectangle_cycle_edges(
    anchor: Coord,
    rw: int,
    rh: int,
    go_up: bool,
    clockwise: bool,
    width: int,
    height: int,
) -> list[Edge] | None:
    ax, ay = anchor
    y_other = ay - rh if go_up else ay + rh
    x_other = ax + rw
    if not (0 <= x_other < width and 0 <= y_other < height):
        x_other = ax - rw
        if not (0 <= x_other < width and 0 <= y_other < height):
            return None

    x0, x1 = min(ax, x_other), max(ax, x_other)
    y0, y1 = min(ay, y_other), max(ay, y_other)
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    if not clockwise:
        corners.reverse()

    edges: list[Edge] = []
    for (sx, sy), (ex, ey) in zip(corners, corners[1:]):
        dx = 0 if sx == ex else (1 if ex > sx else -1)
        dy = 0 if sy == ey else (1 if ey > sy else -1)
        cx, cy = sx, sy
        while (cx, cy) != (ex, ey):
            nx, ny = cx + dx, cy + dy
            edges.append(((cx, cy), (nx, ny)))
            cx, cy = nx, ny
    return edges


class BaseGraphSearch:
    """Strengthened topological graph search shared across B0, B1, ablations, and Inventor-HRA."""

    def __init__(self, registry: OperatorRegistry | None = None) -> None:
        self.registry = registry if registry is not None else OperatorRegistry()
        for op_name in (
            "route_connect",
            "attach_even_cycle",
            "add_detour_branch",
            "add_control_tap",
            "toggle_edges",
            "prune_dead_ends",
        ):
            self.registry.register(op_name)

    def _score_candidate(
        self,
        adapter: TaskBoardAdapter,
        cand: Circuit,
        probe_idx: int,
    ) -> tuple[bool, float, dict[str, Any]]:
        """Anti-zero-trap objective using strictly budgeted simulations."""
        public_cases = adapter.public_cases
        probe_case = public_cases[probe_idx]
        res0 = adapter.run_sim(cand, probe_case["inputs"])
        passed0, acc0, _ = adapter.check_case_set([probe_case], [res0.outputs])

        out_pulses = sum(sum(seq) for seq in res0.outputs.values())
        if not passed0:
            # Anti-zero-trap penalty: a silent circuit that fails a non-silent test gets penalized
            # so connected active paths strictly outrank dead empty grids.
            if out_pulses == 0:
                score = acc0 - 0.35
            else:
                # Reward active signal presence + bit accuracy without exceeding passing threshold
                activity_bonus = 0.04 if 1 <= out_pulses <= 96 else 0.01
                score = min(0.995, acc0 + activity_bonus)
            return False, score, {"probe_passed": False, "probe_acc": acc0, "out_pulses": out_pulses}

        # Probe case passed! Check remaining public cases cleanly (reusing res0 for probe_idx)
        outputs_per_case: list[dict[str, list[int]]] = [{} for _ in public_cases]
        outputs_per_case[probe_idx] = res0.outputs
        evaluated_indices = [probe_idx]

        for idx, case in enumerate(public_cases):
            if idx == probe_idx:
                continue
            if adapter.remaining_calls <= 0:
                return False, 0.996, {"probe_passed": True, "budget_cut": True}
            res = adapter.run_sim(cand, case["inputs"])
            outputs_per_case[idx] = res.outputs
            evaluated_indices.append(idx)
            # Quick check on evaluated subset so bad candidates fail fast
            sub_cases = [public_cases[i] for i in evaluated_indices]
            sub_outs = [outputs_per_case[i] for i in evaluated_indices]
            sub_ok, sub_acc, _ = adapter.check_case_set(sub_cases, sub_outs)
            if not sub_ok:
                frac = (len(evaluated_indices) - 1 + sub_acc) / len(public_cases)
                return False, 0.95 + 0.045 * frac, {"probe_passed": True, "sub_acc": sub_acc}

        passed_all, acc_all, details = adapter.check_case_set(public_cases, outputs_per_case)
        if passed_all:
            return True, 2.0, details
        return False, 0.95 + 0.045 * acc_all, details

    def search(
        self,
        adapter: TaskBoardAdapter,
        rng: random.Random,
        *,
        initial_circuits: list[Circuit] | None = None,
        max_budget_to_use: int | None = None,
        collect_high_indegree_pool: list[Circuit] | None = None,
    ) -> tuple[Circuit, bool, dict[str, Any]]:
        """Run budgeted topological search, optionally seeding from initial_circuits."""
        start_calls = adapter.sim_calls
        budget_cap = (
            adapter.remaining_calls
            if max_budget_to_use is None
            else min(adapter.remaining_calls, max_budget_to_use)
        )
        if budget_cap <= 0:
            return adapter.empty_circuit(), False, {"calls_used": 0, "public_passed": False}

        width, height = adapter.width, adapter.height
        in_positions = list(adapter.inputs.values())
        out_positions = list(adapter.outputs.values())
        all_edges: list[Edge] = [
            ((x, y), (x + dx, y + dy))
            for y in range(height)
            for x in range(width)
            for dx, dy in sorted(ORTHOGONAL_DELTAS)
            if 0 <= x + dx < width and 0 <= y + dy < height
        ]
        probe_idx = _select_probe_case_index(adapter.public_cases)

        best_circuit = adapter.empty_circuit()
        best_passed = False
        best_score = -1.0

        def _within_local_cap() -> bool:
            return (adapter.sim_calls - start_calls) < budget_cap and adapter.remaining_calls > 0

        # Evaluate initial seeds first (plus direct wire seed so we break zero-trap immediately)
        seeds: list[Circuit] = []
        if initial_circuits:
            seeds.extend(initial_circuits)
        # Always include a clean direct Manhattan wire from primary input to each output
        direct = adapter.empty_circuit()
        for out_pos in out_positions:
            p = _bfs_shortest_path(in_positions[0], out_pos, width, height, set(), rng)
            if p:
                for e in _path_edges(p):
                    direct.edges.add(e)
        seeds.append(direct)

        for seed_cand in seeds:
            if not _within_local_cap():
                break
            try:
                passed, score, _ = self._score_candidate(adapter, seed_cand, probe_idx)
            except BudgetExceededError:
                break
            if passed or score > best_score:
                best_circuit = Circuit(
                    width=width,
                    height=height,
                    physics=PhysicsConfig(),
                    edges=set(seed_cand.edges),
                    inputs=adapter.inputs,
                    outputs=adapter.outputs,
                )
                best_passed = passed
                best_score = score
                if passed:
                    return best_circuit, True, {
                        "calls_used": adapter.sim_calls - start_calls,
                        "public_passed": True,
                        "best_score": round(best_score, 4),
                    }

        # Structured exploration phase + hill-climbing with restarts
        stagnation = 0
        cycle_dims = [(1, 2), (2, 1), (2, 2), (3, 1), (1, 3), (3, 2), (2, 3), (3, 3), (4, 2), (2, 4)]

        while _within_local_cap():
            calls_before = adapter.sim_calls
            cand = Circuit(
                width=width,
                height=height,
                physics=PhysicsConfig(),
                edges=set(best_circuit.edges),
                inputs=adapter.inputs,
                outputs=adapter.outputs,
            )

            # Periodic restart back to a clean connected backbone if stuck
            if stagnation >= 110:
                cand.edges.clear()
                for out_pos in out_positions:
                    src = rng.choice(in_positions)
                    p = _bfs_shortest_path(src, out_pos, width, height, set(), rng)
                    if p:
                        for e in _path_edges(p):
                            cand.edges.add(e)
                stagnation = 0
                op_name = "route_connect"
            else:
                roll = rng.random()
                active_nodes = list({u for u, _ in cand.edges} | {v for _, v in cand.edges})

                if roll < 0.28 and active_nodes:
                    # Attach a clean even rectangular cycle to an existing backbone cell
                    op_name = "attach_even_cycle"
                    # Start from a clean straight wire half the time so old cycles don't pile up
                    if rng.random() < 0.55:
                        cand.edges.clear()
                        p = _bfs_shortest_path(in_positions[0], out_positions[0], width, height, set(), rng)
                        if p:
                            for e in _path_edges(p):
                                cand.edges.add(e)
                            active_nodes = list(p)
                    # Prefer interior nodes along backbone
                    interior = [c for c in active_nodes if c not in in_positions and c not in out_positions]
                    anchor = rng.choice(interior if interior else active_nodes)
                    rw, rh = rng.choice(cycle_dims)
                    cyc = _build_rectangle_cycle_edges(
                        anchor, rw, rh, rng.random() < 0.5, rng.random() < 0.5, width, height
                    )
                    if cyc:
                        # Remove direct shortcut along the cycle's shared base if it overlaps
                        cyc_nodes = {u for u, _ in cyc}
                        base_in = [u for u, v in cand.edges if u not in cyc_nodes and v in cyc_nodes]
                        base_out = [v for u, v in cand.edges if u in cyc_nodes and v not in cyc_nodes]
                        if base_in and base_out:
                            # Remove internal chord edges between cycle nodes not in cyc
                            cyc_set = set(cyc)
                            cand.edges = {
                                (u, v)
                                for u, v in cand.edges
                                if not (u in cyc_nodes and v in cyc_nodes and (u, v) not in cyc_set)
                            }
                        for e in cyc:
                            cand.edges.add(e)
                elif roll < 0.50 and len(active_nodes) >= 3:
                    # Add a parallel detour branch (+2 or +4 length) creating echoes or merges
                    op_name = "add_detour_branch"
                    if rng.random() < 0.5:
                        cand.edges.clear()
                        p = _bfs_shortest_path(in_positions[0], out_positions[0], width, height, set(), rng)
                        if p and len(p) >= 4:
                            for e in _path_edges(p):
                                cand.edges.add(e)
                            i = rng.randrange(1, len(p) - 2)
                            j = rng.randrange(i + 1, min(len(p) - 1, i + 5))
                            u, v = p[i], p[j]
                            shift = rng.choice([-1, 1])
                            if u[1] == v[1] and 0 <= u[1] + shift < height:
                                det = [(u[0], u[1]), (u[0], u[1] + shift), (v[0], v[1] + shift), (v[0], v[1])]
                                cand.add_path(det)
                            elif u[0] == v[0] and 0 <= u[0] + shift < width:
                                det = [(u[0], u[1]), (u[0] + shift, u[1]), (v[0] + shift, v[1]), (v[0], v[1])]
                                cand.add_path(det)
                    else:
                        u, v = rng.sample(active_nodes, 2)
                        blocked = set(active_nodes) - {u, v}
                        p = _bfs_shortest_path(u, v, width, height, blocked, rng)
                        if p:
                            for e in _path_edges(p):
                                cand.edges.add(e)
                elif roll < 0.68 and len(in_positions) >= 2 and active_nodes:
                    # Wire a secondary input port into an active node (1 or 2 paths)
                    op_name = "add_control_tap"
                    ctrl_pos = rng.choice(in_positions[1:])
                    target = rng.choice(active_nodes)
                    p1 = _bfs_shortest_path(ctrl_pos, target, width, height, set(), rng)
                    if p1:
                        for e in _path_edges(p1):
                            cand.edges.add(e)
                        if rng.random() < 0.5:
                            p2 = _bfs_shortest_path(
                                ctrl_pos, target, width, height, set(p1[1:-1]), rng
                            )
                            if p2:
                                for e in _path_edges(p2):
                                    cand.edges.add(e)
                elif roll < 0.82:
                    # Route a fresh path between a port pair
                    op_name = "route_connect"
                    src = rng.choice(in_positions)
                    dst = rng.choice(out_positions)
                    mid = (rng.randrange(width), rng.randrange(height))
                    p1 = _bfs_shortest_path(src, mid, width, height, set(), rng)
                    p2 = _bfs_shortest_path(mid, dst, width, height, set(), rng)
                    if p1 and p2:
                        for e in _path_edges(p1) + _path_edges(p2):
                            cand.edges.add(e)
                elif roll < 0.94:
                    # Local edge toggle
                    op_name = "toggle_edges"
                    for _ in range(rng.randint(1, 2)):
                        e = rng.choice(all_edges)
                        if e in cand.edges:
                            cand.edges.remove(e)
                        else:
                            cand.edges.add(e)
                else:
                    op_name = "prune_dead_ends"
                    cand.edges = _prune_dead_ends(cand)

            # Record interesting >=3-indegree candidates for residual curiosity pool if requested
            if collect_high_indegree_pool is not None and len(collect_high_indegree_pool) < 8:
                indeg: dict[Coord, int] = {}
                for _, v in cand.edges:
                    indeg[v] = indeg.get(v, 0) + 1
                if any(d >= 3 for d in indeg.values()):
                    collect_high_indegree_pool.append(cand)

            try:
                passed, score, _ = self._score_candidate(adapter, cand, probe_idx)
            except BudgetExceededError:
                break

            improved = passed or (score > best_score + 1e-9)
            self.registry.record(
                op_name,
                calls_spent=adapter.sim_calls - calls_before,
                improved=improved,
            )

            if improved or (abs(score - best_score) <= 1e-9 and len(cand.edges) < len(best_circuit.edges)):
                best_circuit = cand
                best_passed = passed
                best_score = score
                stagnation = 0
                if passed:
                    break
            else:
                stagnation += 1

        return best_circuit, best_passed, {
            "calls_used": adapter.sim_calls - start_calls,
            "public_passed": best_passed,
            "best_score": round(best_score, 4),
            "edge_count": len(best_circuit.edges),
        }
