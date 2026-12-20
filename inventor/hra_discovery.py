"""Phase I curiosity engines:
- Engine A: Berlekamp-Massey over GF(2) + Hankel state-capacity audit -> MemoryBrick (exaptation)
- Engine B: Residual anomaly r(t) = B_sim(t) XOR (h * u)(t) probing -> InhibitBrick
All simulations strictly pass through TaskBoardAdapter / BudgetedSimulator.
"""

from __future__ import annotations

import random
from collections import deque
from typing import Any, Sequence

from inventor.adapter import TaskBoardAdapter
from inventor.library import InhibitBrick, MemoryBrick, OperatorLibrary, RawTraceEntry
from judges.noga01_hra_judge import BudgetExceededError
from sim.grid import ORTHOGONAL_DELTAS, Circuit, Coord, Edge, PhysicsConfig


# ---------------------------------------------------------------------------
# GF(2) Algebra: Berlekamp-Massey, Gaussian rank/inverse, and GF(2) convolution
# ---------------------------------------------------------------------------


def berlekamp_massey_gf2(seq: Sequence[int]) -> tuple[int, list[int]]:
    """Compute minimal linear feedback shift register degree L and polynomial C(z) over GF(2)."""
    n = len(seq)
    c = [0] * n
    b = [0] * n
    c[0] = 1
    b[0] = 1
    L = 0
    m = -1

    for i in range(n):
        d = seq[i] & 1
        for j in range(1, L + 1):
            d ^= c[j] & (seq[i - j] & 1)
        if d == 1:
            t = list(c)
            shift = i - m
            for j in range(n - shift):
                c[j + shift] ^= b[j]
            if 2 * L <= i:
                L = i + 1 - L
                m = i
                b = t
    return L, c[: L + 1]


def gf2_rank_and_inverse(matrix: Sequence[Sequence[int]]) -> tuple[int, list[list[int]] | None]:
    """Exact Gaussian elimination over GF(2): returns (rank, inverse_or_None)."""
    n = len(matrix)
    if n == 0:
        return 0, []
    cols = len(matrix[0])
    aug = [
        [int(x) & 1 for x in row] + ([1 if i == j else 0 for j in range(n)] if n == cols else [])
        for i, row in enumerate(matrix)
    ]

    rank = 0
    for col in range(cols):
        pivot = None
        for r in range(rank, n):
            if aug[r][col] == 1:
                pivot = r
                break
        if pivot is None:
            continue
        aug[rank], aug[pivot] = aug[pivot], aug[rank]
        for r in range(n):
            if r != rank and aug[r][col] == 1:
                aug[r] = [a ^ b for a, b in zip(aug[r], aug[rank])]
        rank += 1
        if rank == n:
            break

    if n == cols and rank == n:
        inv = [row[cols:] for row in aug]
        return rank, inv
    return rank, None


def gf2_matvec(vec: Sequence[int], matrix: Sequence[Sequence[int]]) -> list[int]:
    """Compute row vector `vec @ matrix` over GF(2)."""
    cols = len(matrix[0])
    out = [0] * cols
    for i, bit in enumerate(vec):
        if bit & 1:
            row = matrix[i]
            for j in range(cols):
                out[j] ^= row[j] & 1
    return out


def gf2_convolve(impulse_h: Sequence[int], u: Sequence[int]) -> list[int]:
    """Compute linear GF(2) convolution (h * u)[t] for t = 0..len(u)-1."""
    steps = len(u)
    out = [0] * steps
    active_h = [tau for tau, bit in enumerate(impulse_h) if bit & 1]
    for t, bit in enumerate(u):
        if not (bit & 1):
            continue
        for tau in active_h:
            dst = t + tau
            if dst < steps:
                out[dst] ^= 1
    return out


# ---------------------------------------------------------------------------
# Graph helpers for cycle extraction and local 3-path probe construction
# ---------------------------------------------------------------------------


def _find_directed_cycle_of_length(edges: set[Edge], target_len: int) -> list[Coord] | None:
    """Find a simple directed cycle of exact length `target_len` in `edges`."""
    adj: dict[Coord, list[Coord]] = {}
    for u, v in sorted(edges):
        adj.setdefault(u, []).append(v)

    nodes = sorted(adj.keys())
    for start in nodes:
        stack: list[tuple[Coord, list[Coord], set[Coord]]] = [(start, [start], {start})]
        while stack:
            curr, path, visited = stack.pop()
            if len(path) == target_len:
                if start in adj.get(curr, ()):
                    return path
                continue
            for nxt in adj.get(curr, ()):
                if nxt == start and len(path) == target_len:
                    return path
                if nxt not in visited and nxt >= start:
                    stack.append((nxt, path + [nxt], visited | {nxt}))
    return None


def _bfs_path(
    start: Coord,
    goal: Coord,
    width: int,
    height: int,
    blocked: set[Coord],
) -> list[Coord] | None:
    if start == goal:
        return [start]
    q: deque[Coord] = deque([start])
    parent: dict[Coord, Coord | None] = {start: None}
    deltas = sorted(ORTHOGONAL_DELTAS)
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
                res: list[Coord] = []
                cur: Coord | None = nxt
                while cur is not None:
                    res.append(cur)
                    cur = parent[cur]
                res.reverse()
                return res
            q.append(nxt)
    return None


def _extend_path_by_two(
    path: list[Coord],
    blocked: set[Coord],
    width: int,
    height: int,
) -> list[Coord] | None:
    """Splice a +2 U-bend onto an orthogonal path without touching blocked cells."""
    occupied = blocked | set(path)
    for i in range(len(path) - 1):
        ax, ay = path[i]
        bx, by = path[i + 1]
        dx, dy = bx - ax, by - ay
        # Two perpendicular directions
        for nx, ny in ((-dy, dx), (dy, -dx)):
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


def _build_local_three_path_probe(
    adapter: TaskBoardAdapter,
    rng: random.Random,
) -> tuple[Circuit, Coord, Edge, tuple[Edge, Edge], int, int] | None:
    """Construct a local 3-path interference probe on the current 1-input board.

    Routes 1 short data path (length d_x) and 2 equal-length delayed paths (length d_y = d_x + tau)
    from the board's primary input port into an interior 3-input hub v*, then to primary output.
    """
    width, height = adapter.width, adapter.height
    in_pos = adapter.inputs[adapter.input_ports[0]]
    out_pos = adapter.outputs[adapter.output_ports[0]]

    hub_candidates = [
        (x, y)
        for y in range(1, height - 1)
        for x in range(1, width - 1)
        if (x, y) != in_pos and (x, y) != out_pos
    ]
    # Prefer hubs roughly between in_pos and out_pos with plenty of breathing room
    mid_x = (in_pos[0] + out_pos[0]) / 2.0
    mid_y = (in_pos[1] + out_pos[1]) / 2.0
    hub_candidates.sort(key=lambda c: abs(c[0] - mid_x) + abs(c[1] - mid_y) + rng.random() * 0.5)

    for hub in hub_candidates[:24]:
        hx, hy = hub
        neighbors = [(hx + dx, hy + dy) for dx, dy in sorted(ORTHOGONAL_DELTAS)]
        if any(not (0 <= nx < width and 0 <= ny < height) for nx, ny in neighbors):
            continue

        # Try picking output neighbor closest to out_pos, and data neighbor closest to in_pos
        n_out = min(neighbors, key=lambda c: abs(c[0] - out_pos[0]) + abs(c[1] - out_pos[1]))
        rem = [n for n in neighbors if n != n_out]
        n_data = min(rem, key=lambda c: abs(c[0] - in_pos[0]) + abs(c[1] - in_pos[1]))
        n_b1, n_b2 = [n for n in rem if n != n_data]

        # 1) Route hub -> n_out -> out_pos
        blocked_out = {hub, in_pos, n_data, n_b1, n_b2}
        p_out = _bfs_path(n_out, out_pos, width, height, blocked_out)
        if p_out is None:
            continue
        out_cells = set(p_out)

        # 2) Route in_pos -> n_data (short data path)
        blocked_data = out_cells | {hub, n_b1, n_b2}
        p_data = _bfs_path(in_pos, n_data, width, height, blocked_data)
        if p_data is None:
            continue
        data_cells = set(p_data[1:])  # exclude in_pos

        # 3) Route in_pos -> n_b1 (blocking path 1)
        blocked_b1 = out_cells | data_cells | {hub, n_b2}
        p_b1 = _bfs_path(in_pos, n_b1, width, height, blocked_b1)
        if p_b1 is None:
            continue
        b1_cells = set(p_b1[1:])

        # 4) Route in_pos -> n_b2 (blocking path 2)
        blocked_b2 = out_cells | data_cells | b1_cells | {hub}
        p_b2 = _bfs_path(in_pos, n_b2, width, height, blocked_b2)
        if p_b2 is None:
            continue

        # Target equal length d_y >= d_x + 2 (same parity guaranteed by 2D checkerboard!)
        d_x = len(p_data)  # edges from in_pos -> n_data -> hub
        d_b1 = len(p_b1)
        d_b2 = len(p_b2)
        d_y = max(d_b1, d_b2, d_x + 2)
        if (d_y - d_x) % 2 != 0:
            d_y += 1
        if (d_y - d_b1) % 2 != 0 or (d_y - d_b2) % 2 != 0:
            continue

        # Stretch p_b1 and p_b2 to exact length d_y - 1 (so +1 edge into hub gives d_y)
        b1_cur = list(p_b1)
        b2_cur = list(p_b2)
        ok = True
        while len(b1_cur) < d_y:
            ext = _extend_path_by_two(
                b1_cur, out_cells | data_cells | set(b2_cur[1:]) | {hub}, width, height
            )
            if ext is None:
                ok = False
                break
            b1_cur = ext
        if not ok:
            continue
        while len(b2_cur) < d_y:
            ext = _extend_path_by_two(
                b2_cur, out_cells | data_cells | set(b1_cur[1:]) | {hub}, width, height
            )
            if ext is None:
                ok = False
                break
            b2_cur = ext
        if not ok:
            continue

        # Assemble valid probe circuit on current board
        circ = adapter.empty_circuit()
        full_data = p_data + [hub]
        full_b1 = b1_cur + [hub]
        full_b2 = b2_cur + [hub]
        full_out = [hub] + p_out
        for path in (full_data, full_b1, full_b2, full_out):
            for i in range(len(path) - 1):
                circ.add_edge(path[i], path[i + 1])

        tau = d_y - d_x
        t0 = d_x + (len(full_out) - 1)
        return circ, hub, (n_data, hub), ((n_b1, hub), (n_b2, hub)), tau, t0

    return None


# ---------------------------------------------------------------------------
# Engine A & Engine B entry points
# ---------------------------------------------------------------------------


def record_raw_trace_for_b1(
    adapter: TaskBoardAdapter,
    solved_circuit: Circuit,
    library: OperatorLibrary,
) -> dict[str, Any]:
    """For B1_RawTraceLib: store solved subgraph + impulse response (linear GF(2) only)."""
    if adapter.remaining_calls < 1 or not adapter.input_ports or not adapter.output_ports:
        return {"recorded": False}
    in_port = adapter.input_ports[0]
    out_port = adapter.output_ports[0]
    pulse = [1] + [0] * (adapter.steps - 1)
    try:
        res = adapter.run_sim(solved_circuit, {in_port: pulse})
    except BudgetExceededError:
        return {"recorded": False}
    h = tuple(res.outputs[out_port])
    first_t = next((t for t, v in enumerate(h) if v == 1), -1)
    if first_t < 0:
        return {"recorded": False}
    library.add_raw_trace(
        RawTraceEntry(
            edges=frozenset(solved_circuit.edges),
            in_anchor=adapter.inputs[in_port],
            out_anchor=adapter.outputs[out_port],
            impulse_response=h,
            first_delay=first_t,
        )
    )
    return {"recorded": True, "first_delay": first_t, "pulses": sum(h)}


def run_engine_a_hankel_exaptation(
    adapter: TaskBoardAdapter,
    solved_circuit: Circuit,
    library: OperatorLibrary,
    rng: random.Random,
) -> dict[str, Any]:
    """Engine A: Berlekamp-Massey GF(2) period detection + Hankel rank audit -> MemoryBrick."""
    if not adapter.input_ports or not adapter.output_ports or adapter.remaining_calls < 8:
        return {"discovered": False, "reason": "insufficient_budget_or_ports"}

    in_port = adapter.input_ports[0]
    out_port = adapter.output_ports[0]
    steps = adapter.steps

    # 1) Measure single-pulse impulse response
    pulse = [1] + [0] * (steps - 1)
    try:
        res_h = adapter.run_sim(solved_circuit, {in_port: pulse})
    except BudgetExceededError:
        return {"discovered": False, "reason": "budget_exceeded"}
    y_h = res_h.outputs[out_port]
    first_t = next((t for t, v in enumerate(y_h) if v == 1), None)
    if first_t is None or first_t + 16 >= steps:
        return {"discovered": False, "reason": "no_output_pulse"}

    # 2) Berlekamp-Massey over GF(2) on post-delay tail
    tail = y_h[first_t : min(steps, first_t + 64)]
    degree_L, poly = berlekamp_massey_gf2(tail)
    if degree_L < 4 or first_t + 3 * degree_L >= steps:
        return {"discovered": False, "reason": "non_periodic_or_short_L", "L": degree_L}

    # Confirm periodic persistence past first revolution (excludes finite echoes like W4)
    if not any(y_h[first_t + degree_L :]):
        return {"discovered": False, "reason": "transient_response", "L": degree_L}

    # Check if we have enough remaining budget for L basis probes + 3 superposition probes
    if adapter.remaining_calls < degree_L + 3:
        return {"discovered": False, "reason": "insufficient_budget_for_hankel", "L": degree_L}

    # 3) Build empirical Hankel matrix H in GF(2)^{L x L} from basis pulses e_0..e_{L-1}
    hankel_rows: list[list[int]] = []
    for j in range(degree_L):
        ej = [0] * steps
        ej[j] = 1
        try:
            res_j = adapter.run_sim(solved_circuit, {in_port: ej})
        except BudgetExceededError:
            return {"discovered": False, "reason": "budget_exceeded_hankel"}
        out_j = res_j.outputs[out_port]
        row = [out_j[first_t + degree_L + k] for k in range(degree_L)]
        hankel_rows.append(row)

    rank, inv = gf2_rank_and_inverse(hankel_rows)
    if rank < 6 or rank != degree_L or inv is None:
        return {
            "discovered": False,
            "reason": "rank_below_threshold",
            "L": degree_L,
            "hankel_rank": rank,
        }

    # 4) Verify multi-bit GF(2) superposition on 3 random L-bit words
    superposition_ok = True
    for w_idx in range(3):
        if w_idx == 0:
            word = [1] * degree_L
        else:
            word = [rng.randint(0, 1) for _ in range(degree_L)]
        seq = word + [0] * (steps - degree_L)
        try:
            res_w = adapter.run_sim(solved_circuit, {in_port: seq})
        except BudgetExceededError:
            superposition_ok = False
            break
        out_w = res_w.outputs[out_port]
        expected_rev = gf2_matvec(word, hankel_rows)
        rev2 = out_w[first_t + degree_L : first_t + 2 * degree_L]
        rev3 = out_w[first_t + 2 * degree_L : first_t + 3 * degree_L]
        if rev2 != expected_rev or rev3 != expected_rev:
            superposition_ok = False
            break

    if not superposition_ok:
        return {
            "discovered": False,
            "reason": "superposition_failed",
            "L": degree_L,
            "hankel_rank": rank,
        }

    # 5) Extract directed cycle of length L and topological ports from solved_circuit
    cycle_nodes = _find_directed_cycle_of_length(solved_circuit.edges, degree_L)
    if cycle_nodes is None:
        return {"discovered": False, "reason": "cycle_not_found_in_graph", "L": degree_L}

    cycle_edges = tuple(
        (cycle_nodes[i], cycle_nodes[(i + 1) % degree_L]) for i in range(degree_L)
    )
    cycle_set = set(cycle_nodes)
    data_in_cell = cycle_nodes[0]
    data_out_cell = cycle_nodes[0]
    for u, v in solved_circuit.edges:
        if u not in cycle_set and v in cycle_set:
            data_in_cell = v
        if u in cycle_set and v not in cycle_set:
            data_out_cell = u

    # Identify cycle corners with >=2 free external orthogonal neighbors (LOOP_GATE ports)
    gate_cells: list[Coord] = []
    for node in cycle_nodes:
        if node == data_in_cell or node == data_out_cell:
            continue
        nx, ny = node
        free_ext = sum(
            1
            for dx, dy in ORTHOGONAL_DELTAS
            if 0 <= nx + dx < adapter.width
            and 0 <= ny + dy < adapter.height
            and (nx + dx, ny + dy) not in cycle_set
        )
        if free_ext >= 2:
            gate_cells.append(node)

    brick = MemoryBrick(
        period=degree_L,
        hankel_rank=rank,
        superposition_verified=True,
        cycle_edges=cycle_edges,
        data_in_cell=data_in_cell,
        data_out_cell=data_out_cell,
        loop_gate_cells=tuple(gate_cells),
        hankel_matrix=tuple(tuple(r) for r in hankel_rows),
        hankel_inverse=tuple(tuple(r) for r in inv),
    )
    library.add_memory_brick(brick)
    return {
        "discovered": True,
        "period": degree_L,
        "hankel_rank": rank,
        "poly_degree": len(poly) - 1,
        "parametric_memory": library.parametric_memory,
    }


def run_engine_b_residual_discovery(
    adapter: TaskBoardAdapter,
    library: OperatorLibrary,
    rng: random.Random,
    *,
    high_indegree_pool: list[Circuit] | None = None,
) -> dict[str, Any]:
    """Engine B: Probe collision residual r(t) = B_sim(t) XOR (h * u)(t) -> extract InhibitBrick."""
    if library.has_inhibit():
        return {"discovered": False, "reason": "already_discovered"}
    if not adapter.input_ports or not adapter.output_ports or adapter.remaining_calls < 10:
        return {"discovered": False, "reason": "insufficient_budget"}

    in_port = adapter.input_ports[0]
    out_port = adapter.output_ports[0]
    steps = adapter.steps

    # First probe any rejected >=3-indegree candidate from search to see if it yields a residual
    residual_observed_pool = 0
    if high_indegree_pool:
        for cand in high_indegree_pool[:2]:
            if adapter.remaining_calls < 10:
                break
            try:
                u0 = [1] + [0] * (steps - 1)
                h = adapter.run_sim(cand, {in_port: u0}).outputs[out_port]
                u_pair = [0] * steps
                u_pair[0] = 1
                u_pair[2] = 1
                y_pair = adapter.run_sim(cand, {in_port: u_pair}).outputs[out_port]
                lin = gf2_convolve(h, u_pair)
                r_count = sum(a ^ b for a, b in zip(y_pair, lin))
                residual_observed_pool += r_count
            except BudgetExceededError:
                return {"discovered": False, "reason": "budget_exceeded"}

    # Build a clean local 3-path interference probe on the current Phase I board
    probe_spec = _build_local_three_path_probe(adapter, rng)
    if probe_spec is None:
        return {"discovered": False, "reason": "no_probe_geometry"}
    probe_circuit, hub, data_edge, block_edges, tau, t0 = probe_spec

    if t0 + tau >= steps or adapter.remaining_calls < 6:
        return {"discovered": False, "reason": "probe_timing_or_budget"}

    try:
        # 1) Measure impulse response h(t) for single pulse u(0)=1
        u_0 = [1] + [0] * (steps - 1)
        h_seq = adapter.run_sim(probe_circuit, {in_port: u_0}).outputs[out_port]

        # 2) Send synchronized pair u(0)=1, u(tau)=1 and compute GF(2) residual r(t)
        u_pair = [0] * steps
        u_pair[0] = 1
        u_pair[tau] = 1
        y_pair = adapter.run_sim(probe_circuit, {in_port: u_pair}).outputs[out_port]
        lin_pred = gf2_convolve(h_seq, u_pair)
        residual = [a ^ b for a, b in zip(y_pair, lin_pred)]
        r_spikes = sum(residual)

        if r_spikes == 0 or residual[t0 + tau] != 1:
            return {
                "discovered": False,
                "reason": "no_residual_anomaly",
                "residual_spikes": r_spikes,
            }

        # 3) Verify complete 4-entry local truth table (X=u(tau), Y=u(0)) -> Z=B(t0+tau)
        # Note: (X=0, Y=1) was already measured in h_seq, (X=1, Y=1) in y_pair!
        u_00 = [0] * steps
        y_00 = adapter.run_sim(probe_circuit, {in_port: u_00}).outputs[out_port]

        u_10 = [0] * steps
        u_10[tau] = 1
        y_10 = adapter.run_sim(probe_circuit, {in_port: u_10}).outputs[out_port]

        truth_table = {
            "00": int(y_00[t0 + tau]),
            "10": int(y_10[t0 + tau]),
            "01": int(h_seq[t0 + tau]),
            "11": int(y_pair[t0 + tau]),
        }
    except BudgetExceededError:
        return {"discovered": False, "reason": "budget_exceeded"}

    brick = InhibitBrick(
        truth_table=truth_table,
        hub_cell=hub,
        data_edge=data_edge,
        block_edges=block_edges,
        residual_spikes=r_spikes + residual_observed_pool,
        probe_delay_offset=tau,
    )
    if not brick.matches_inhibit():
        return {
            "discovered": False,
            "reason": "truth_table_mismatch",
            "truth_table": truth_table,
        }

    library.add_inhibit_brick(brick)
    return {
        "discovered": True,
        "truth_table": truth_table,
        "residual_spikes": brick.residual_spikes,
        "probe_delay_offset": tau,
    }
