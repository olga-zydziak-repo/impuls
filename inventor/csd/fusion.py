"""FuseSubgoalElitesOp: 0-call virtual screening + collision-free 2D planar packing.

Combines complementary subgoal elites from CaseCoalitionArchive via three domain-agnostic
physical graph mechanisms:
- Mode A: Synchronous 2-input merge (branch_A XOR branch_B, or branch_A XOR shifted P_k),
  pre-screened at 0 simulation cost using cached 128-bit output trajectories and empirical
  target bit counts from TaskBaseline.
- Mode B: External gating through a compiled 2-pin hub motif (Motif(branch_A, control_src))
  attached outside cycles of branch_A.
- Mode C: Multi-output port union and non-destructive outgoing causal-cone tapping.
"""

from __future__ import annotations

import random
from typing import Any, Mapping, Sequence

from inventor.csd.adapter import CsdBoardAdapter
from inventor.csd.coalition import EliteEntry, TaskBaseline
from inventor.csd.compiler import (
    CompiledMotif,
    connect_pin_path,
    extract_stripped_core_with_ports,
    get_d4_orientations,
    shortest_directed_dist,
)
from inventor.csd.primitives import (
    ORTHO_DIRS,
    active_nodes_of,
    backward_cone_edges,
    bfs_shortest_path,
    circuit_with_edges,
    cycle_edges_of,
    edge_set_to_adj,
    find_path_with_exact_length,
    node_distances_from_sources,
    path_to_edges,
    preserves_protected_cone,
    prune_dead_ends_edges,
)
from sim.grid import Circuit, Coord, Edge


# ---------------------------------------------------------------------------
# Bit-vector alignment helpers (0-call virtual screening)
# ---------------------------------------------------------------------------


def _shift_bitint_to_zero(val: int, delta: int, steps: int) -> int:
    """Shift a t=0-at-LSB trajectory right by delta so t=0 aligns with input t=0."""
    if delta >= 0:
        return val >> delta
    mask = (1 << steps) - 1
    return (val << (-delta)) & mask


def _shift_input_bitint(val: int, delay_shift: int, steps: int) -> int:
    """Shift an input stream by delay_shift >= 0 (delayed by delay_shift) or < 0 (advanced)."""
    mask = (1 << steps) - 1
    if delay_shift >= 0:
        return (val << delay_shift) & mask
    return val >> (-delay_shift)


def _trim_trailing_output_chain(
    edges: set[Edge],
    inputs: Mapping[str, Coord],
    out_coord: Coord,
    est_delta: int,
) -> tuple[set[Edge], Coord, int]:
    """Strip trailing degree-(1,1) wire into out_coord back to core exit node u_exit."""
    cone = backward_cone_edges(edges, out_coord)
    if not cone:
        return set(), out_coord, est_delta
    out_adj, in_adj = edge_set_to_adj(cone)
    in_set = set(inputs.values())

    cur = out_coord
    trimmed_edges: set[Edge] = set()
    trim_len = 0
    seen = {cur}
    while True:
        ins = in_adj.get(cur, [])
        outs = out_adj.get(cur, [])
        if cur != out_coord and len(outs) != 1:
            break
        if len(ins) != 1 or cur in in_set:
            break
        prev = ins[0]
        if prev in seen or prev in in_set:
            break
        # Stop before stripping into a node with in_deg >= 2 or out_deg >= 2 (keep core intact)
        trimmed_edges.add((prev, cur))
        cur = prev
        seen.add(cur)
        trim_len += 1
        if len(in_adj.get(cur, [])) >= 2 or len(out_adj.get(cur, [])) >= 2:
            break

    core_edges = cone - trimmed_edges
    if not core_edges:
        return cone, out_coord, est_delta
    return core_edges, cur, max(0, est_delta - trim_len)


def _merge_node_candidates(
    width: int,
    height: int,
    out_coord: Coord,
    occupied: set[Coord],
) -> list[Coord]:
    """Return candidate 2-input merge nodes J: out_coord itself first, then nearby free cells."""
    cands: list[Coord] = [out_coord]
    near: list[Coord] = []
    for y in range(height):
        for x in range(width):
            pt = (x, y)
            if pt == out_coord or pt in occupied:
                continue
            d = abs(x - out_coord[0]) + abs(y - out_coord[1])
            if 1 <= d <= 5:
                near.append(pt)
    near.sort(key=lambda p: (abs(p[0] - out_coord[0]) + abs(p[1] - out_coord[1]), abs(p[1] - out_coord[1])))
    cands.extend(near[:18])
    return cands


# ---------------------------------------------------------------------------
# Mode A Packing: Synchronous 2-input XOR merge
# ---------------------------------------------------------------------------


def _route_two_branches_to_merge(
    width: int,
    height: int,
    base_edges: set[Edge],
    u_a: Coord,
    tau_a: int,
    u_b: Coord,
    tau_b: int,
    out_coord: Coord,
    all_ports: set[Coord],
    rng: random.Random,
    *,
    max_total_delta: int = 26,
    protected_nodes: set[Coord] | None = None,
) -> set[Edge] | None:
    """Route u_a -> J (len tau*-tau_a), u_b -> J (len tau*-tau_b), J -> out_coord cleanly."""
    prot_nodes = protected_nodes or set()
    base_nodes = active_nodes_of(base_edges)
    occ_base = base_nodes | all_ports | prot_nodes
    j_cands = _merge_node_candidates(width, height, out_coord, occ_base - {out_coord})

    for j_node in j_cands:
        if j_node in prot_nodes or j_node == u_a or j_node == u_b:
            continue

        # First reserve J -> out_coord if J != out_coord
        if j_node == out_coord:
            out_path: list[Coord] = [out_coord]
        else:
            out_path_opt = bfs_shortest_path(
                width, height, j_node, out_coord, occ_base - {j_node, out_coord}, rng=rng
            )
            if out_path_opt is None:
                continue
            out_path = out_path_opt
        out_len = len(out_path) - 1
        occ_with_out = occ_base | set(out_path)

        manh_a = abs(u_a[0] - j_node[0]) + abs(u_a[1] - j_node[1])
        manh_b = abs(u_b[0] - j_node[0]) + abs(u_b[1] - j_node[1])
        # Parity check: (tau* - tau_a) must have parity manh_a, and (tau* - tau_b) parity manh_b
        par_a = (tau_a + manh_a) % 2
        par_b = (tau_b + manh_b) % 2
        if par_a != par_b:
            continue

        tau_min = max(tau_a + manh_a, tau_b + manh_b)
        if tau_min % 2 != par_a:
            tau_min += 1

        max_tau = max_total_delta - out_len
        for tau_star in range(tau_min, min(max_tau, tau_min + 8) + 1, 2):
            len_a = tau_star - tau_a
            len_b = tau_star - tau_b
            if len_a < manh_a or len_b < manh_b:
                continue

            # Route longer or more constrained branch first
            pa = find_path_with_exact_length(
                width, height, u_a, j_node, len_a, occ_with_out - {u_a, j_node}, rng, trials=5
            )
            if pa is None:
                continue
            occ_a = occ_with_out | set(pa)
            pb = find_path_with_exact_length(
                width, height, u_b, j_node, len_b, occ_a - {u_b, j_node}, rng, trials=6
            )
            if pb is None:
                # Try reversing route order (B first, then A)
                pb2 = find_path_with_exact_length(
                    width, height, u_b, j_node, len_b, occ_with_out - {u_b, j_node}, rng, trials=5
                )
                if pb2 is None:
                    continue
                occ_b = occ_with_out | set(pb2)
                pa2 = find_path_with_exact_length(
                    width, height, u_a, j_node, len_a, occ_b - {u_a, j_node}, rng, trials=6
                )
                if pa2 is None:
                    continue
                pa, pb = pa2, pb2

            # Avoid accidentally arriving on the exact same incoming edge into j_node
            if len(pa) >= 2 and len(pb) >= 2 and pa[-2] == pb[-2]:
                continue

            new_edges = set(base_edges)
            new_edges.update(path_to_edges(pa))
            new_edges.update(path_to_edges(pb))
            if len(out_path) >= 2:
                new_edges.update(path_to_edges(out_path))
            return new_edges
    return None


def _relocate_core_motif_on_board(
    motif: CompiledMotif,
    in_pin_port_names: tuple[str, ...],
    adapter: CsdBoardAdapter,
    occupied_fixed: set[Coord],
    rng: random.Random,
    *,
    prefer_y_band: tuple[int, int] | None = None,
    max_orient_tries: int = 8,
    max_anchor_tries: int = 16,
) -> tuple[set[Edge], Coord, int] | None:
    """Place a stripped core motif on free cells disjoint from occupied_fixed and re-wire inputs."""
    w, h = adapter.width, adapter.height
    in_coords = dict(adapter.inputs)
    all_ports = set(in_coords.values()) | set(adapter.outputs.values())
    in_set = set(in_coords.values())

    orients = list(get_d4_orientations(motif))
    rng.shuffle(orients)

    for me, mi, mo, bw, bh in orients[:max_orient_tries]:
        if bw > w or bh > h:
            continue
        anchors: list[Coord] = []
        for dy in range(h - bh + 1):
            for dx in range(w - bw + 1):
                if prefer_y_band is not None:
                    y_mid = dy + bh // 2
                    if not (prefer_y_band[0] <= y_mid <= prefer_y_band[1]):
                        continue
                anchors.append((dx, dy))
        if not anchors:
            anchors = [(dx, dy) for dy in range(h - bh + 1) for dx in range(w - bw + 1)]
        rng.shuffle(anchors)

        for dx, dy in anchors[:max_anchor_tries]:
            placed_edges = [((p[0] + dx, p[1] + dy), (q[0] + dx, q[1] + dy)) for p, q in me]
            placed_in = [(p[0] + dx, p[1] + dy) for p in mi]
            placed_out = [(p[0] + dx, p[1] + dy) for p in mo]
            placed_nodes = active_nodes_of(placed_edges)

            # Must not touch fixed core (except input ports if directly anchored on an input port)
            if (placed_nodes - in_set) & (occupied_fixed | all_ports):
                continue
            if set(placed_out) & (occupied_fixed | all_ports):
                continue

            occ = set(occupied_fixed) | placed_nodes | all_ports
            wired_edges: set[Edge] = set(placed_edges)

            # Determine synchronous target delay d_u0 across all input pins
            s0 = in_coords[in_pin_port_names[0]]
            u0 = placed_in[0]
            manh0 = abs(s0[0] - u0[0]) + abs(s0[1] - u0[1])
            req_d0 = manh0
            for k in range(1, len(placed_in)):
                sk = in_coords[in_pin_port_names[k]]
                uk = placed_in[k]
                manhk = abs(sk[0] - uk[0]) + abs(sk[1] - uk[1])
                req_d0 = max(req_d0, manhk - motif.sync_offsets[k])
            if (req_d0 - manh0) % 2 != 0:
                req_d0 += 1

            # Verify parity feasibility for all pins before routing
            parity_ok = True
            for k in range(1, len(placed_in)):
                sk = in_coords[in_pin_port_names[k]]
                uk = placed_in[k]
                manhk = abs(sk[0] - uk[0]) + abs(sk[1] - uk[1])
                need_k = req_d0 + motif.sync_offsets[k]
                if need_k < manhk or (need_k - manhk) % 2 != 0:
                    parity_ok = False
                    break
            if not parity_ok:
                continue

            p0 = find_path_with_exact_length(
                w, h, s0, u0, req_d0, occ - {s0, u0}, rng, trials=4
            )
            if p0 is None:
                continue
            wired_edges.update(path_to_edges(p0))
            occ.update(p0)

            all_pins_ok = True
            for k in range(1, len(placed_in)):
                sk = in_coords[in_pin_port_names[k]]
                uk = placed_in[k]
                need_k = req_d0 + motif.sync_offsets[k]
                pk = find_path_with_exact_length(
                    w, h, sk, uk, need_k, occ - {sk, uk}, rng, trials=4
                )
                if pk is None:
                    all_pins_ok = False
                    break
                wired_edges.update(path_to_edges(pk))
                occ.update(pk)
            if not all_pins_ok:
                continue

            out_exit = placed_out[0]
            tau_exit = req_d0 + motif.internal_walk_len
            return wired_edges, out_exit, tau_exit
    return None


def pack_xor_with_input(
    elite_a: EliteEntry,
    port_name: str,
    delay_shift: int,
    out_port: str,
    adapter: CsdBoardAdapter,
    rng: random.Random,
    *,
    protected_edges: set[Edge] | None = None,
) -> Circuit | None:
    """Physically fuse elite_a XOR wire(port_name delayed by delay_shift) into out_port."""
    w, h = adapter.width, adapter.height
    in_coords = adapter.inputs
    out_coord = adapter.outputs[out_port]
    all_ports = set(in_coords.values()) | set(adapter.outputs.values())
    p_coord = in_coords[port_name]
    prot = protected_edges or set()
    prot_nodes = active_nodes_of(prot)

    core_a, u_a, tau_a = _trim_trailing_output_chain(
        set(elite_a.circuit.edges), in_coords, out_coord, elite_a.est_delay[out_port]
    )
    if not core_a:
        return None

    base = core_a | prot
    fused = _route_two_branches_to_merge(
        w,
        h,
        base,
        u_a,
        tau_a,
        p_coord,
        -delay_shift,
        out_coord,
        all_ports,
        rng,
        max_total_delta=26,
        protected_nodes=prot_nodes,
    )
    if (
        fused is not None
        and fused != elite_a.circuit.edges
        and preserves_protected_cone(elite_a.circuit.edges, fused, prot)
    ):
        return circuit_with_edges(elite_a.circuit, fused)

    if not prot:
        ext_a = extract_stripped_core_with_ports(elite_a.circuit)
        if ext_a is not None:
            m_a, in_names_a, _ = ext_a
            reloc = _relocate_core_motif_on_board(m_a, in_names_a, adapter, set(), rng)
            if reloc is not None:
                r_edges, r_u, r_tau = reloc
                fused2 = _route_two_branches_to_merge(
                    w,
                    h,
                    r_edges,
                    r_u,
                    r_tau,
                    p_coord,
                    -delay_shift,
                    out_coord,
                    all_ports,
                    rng,
                    max_total_delta=26,
                )
                if fused2 is not None and fused2 != elite_a.circuit.edges:
                    return circuit_with_edges(elite_a.circuit, fused2)
    return None


def pack_xor_two_elites(
    elite_a: EliteEntry,
    elite_b: EliteEntry,
    out_port: str,
    adapter: CsdBoardAdapter,
    rng: random.Random,
) -> Circuit | None:
    """Physically pack branch_A XOR branch_B onto the 2D grid without unintended collisions."""
    w, h = adapter.width, adapter.height
    in_coords = adapter.inputs
    in_set = set(in_coords.values())
    out_coord = adapter.outputs[out_port]
    all_ports = in_set | set(adapter.outputs.values())

    core_a, u_a, tau_a = _trim_trailing_output_chain(
        set(elite_a.circuit.edges), in_coords, out_coord, elite_a.est_delay[out_port]
    )
    core_b, u_b, tau_b = _trim_trailing_output_chain(
        set(elite_b.circuit.edges), in_coords, out_coord, elite_b.est_delay[out_port]
    )
    if not core_a or not core_b:
        return None

    nodes_a = active_nodes_of(core_a)
    nodes_b = active_nodes_of(core_b)

    # Attempt 1: Both cores are already vertex-disjoint outside input ports
    if (nodes_a & nodes_b).issubset(in_set):
        fused = _route_two_branches_to_merge(
            w,
            h,
            core_a | core_b,
            u_a,
            tau_a,
            u_b,
            tau_b,
            out_coord,
            all_ports,
            rng,
            max_total_delta=26,
        )
        if fused is not None:
            return circuit_with_edges(elite_a.circuit, fused)

    # Attempt 2: Keep core_a fixed, D4-relocate core_b onto free space
    ext_b = extract_stripped_core_with_ports(elite_b.circuit)
    if ext_b is not None:
        m_b, in_names_b, _ = ext_b
        reloc_b = _relocate_core_motif_on_board(m_b, in_names_b, adapter, nodes_a - in_set, rng)
        if reloc_b is not None:
            rb_edges, rb_u, rb_tau = reloc_b
            fused = _route_two_branches_to_merge(
                w,
                h,
                core_a | rb_edges,
                u_a,
                tau_a,
                rb_u,
                rb_tau,
                out_coord,
                all_ports,
                rng,
                max_total_delta=26,
            )
            if fused is not None:
                return circuit_with_edges(elite_a.circuit, fused)

    # Attempt 3: Keep core_b fixed, D4-relocate core_a onto free space
    ext_a = extract_stripped_core_with_ports(elite_a.circuit)
    if ext_a is not None:
        m_a, in_names_a, _ = ext_a
        reloc_a = _relocate_core_motif_on_board(m_a, in_names_a, adapter, nodes_b - in_set, rng)
        if reloc_a is not None:
            ra_edges, ra_u, ra_tau = reloc_a
            fused = _route_two_branches_to_merge(
                w,
                h,
                ra_edges | core_b,
                ra_u,
                ra_tau,
                u_b,
                tau_b,
                out_coord,
                all_ports,
                rng,
                max_total_delta=26,
            )
            if fused is not None:
                return circuit_with_edges(elite_a.circuit, fused)

    # Attempt 4: Relocate BOTH stripped cores into opposite vertical halves (top vs bottom)
    if ext_a is not None and ext_b is not None:
        m_a, in_names_a, _ = ext_a
        m_b, in_names_b, _ = ext_b
        mid_y = h // 2
        for band_a, band_b in (((0, mid_y), (mid_y, h - 1)), ((mid_y, h - 1), (0, mid_y))):
            ra = _relocate_core_motif_on_board(
                m_a, in_names_a, adapter, set(), rng, prefer_y_band=band_a
            )
            if ra is None:
                continue
            ra_edges, ra_u, ra_tau = ra
            rb = _relocate_core_motif_on_board(
                m_b,
                in_names_b,
                adapter,
                active_nodes_of(ra_edges) - in_set,
                rng,
                prefer_y_band=band_b,
            )
            if rb is None:
                continue
            rb_edges, rb_u, rb_tau = rb
            fused = _route_two_branches_to_merge(
                w,
                h,
                ra_edges | rb_edges,
                ra_u,
                ra_tau,
                rb_u,
                rb_tau,
                out_coord,
                all_ports,
                rng,
                max_total_delta=26,
            )
            if fused is not None:
                return circuit_with_edges(elite_a.circuit, fused)

    return None


# ---------------------------------------------------------------------------
# Mode B Packing: External Gating via Compiled 2-Pin Hub Motif
# ---------------------------------------------------------------------------


def pack_external_gating_fusion(
    elite_a: EliteEntry,
    motif: CompiledMotif,
    ctrl_port: str,
    out_port: str,
    adapter: CsdBoardAdapter,
    rng: random.Random,
    *,
    tau_offset: int = 0,
    max_variants: int = 2,
) -> list[Circuit]:
    """Attach compiled 2-pin hub motif outside cycles of elite_a, minimizing control latency."""
    if len(motif.in_pins) != 2 or not motif.out_pins:
        return []
    w, h = adapter.width, adapter.height
    in_coords = adapter.inputs
    in_set = set(in_coords.values())
    out_coord = adapter.outputs[out_port]
    all_ports = in_set | set(adapter.outputs.values())
    ctrl_coord = in_coords[ctrl_port]

    edges_a = set(elite_a.circuit.edges)
    cyc_edges = cycle_edges_of(edges_a)
    cyc_nodes = active_nodes_of(cyc_edges)

    out_adj, in_adj = edge_set_to_adj(edges_a)
    cur = out_coord
    trimmed: set[Edge] = set()
    seen = {cur}
    while cur not in cyc_nodes and cur not in in_set:
        ins = in_adj.get(cur, [])
        if len(ins) != 1:
            break
        prev = ins[0]
        if prev in seen or (prev, cur) in cyc_edges:
            break
        if cur != out_coord and len(out_adj.get(cur, [])) != 1:
            break
        trimmed.add((prev, cur))
        cur = prev
        seen.add(cur)
        if cur in cyc_nodes or len(in_adj.get(cur, [])) >= 2:
            break

    base_edges = edges_a - trimmed
    if not base_edges:
        return []
    u_tap = cur
    detached_preds: list[Coord] | None = None
    if u_tap == out_coord:
        if out_coord in cyc_nodes:
            return []
        preds_out = list(in_adj.get(out_coord, ()))
        if len(preds_out) != 2:
            return []
        # Detach the 2 converging incoming edges from out_coord so they merge cleanly at pin0
        detached_preds = preds_out
        base_edges = base_edges - {(preds_out[0], out_coord), (preds_out[1], out_coord)}
        if not base_edges:
            return []
        u_tap = preds_out[0]

    base_nodes = active_nodes_of(base_edges)
    dist_ins = node_distances_from_sources(base_edges, list(in_coords.values()))
    d_tap = dist_ins.get(u_tap, 0)

    orients = list(get_d4_orientations(motif))
    rng.shuffle(orients)

    built_ranked: list[tuple[int, Circuit]] = []
    seen_sigs: set[frozenset[Edge]] = set()

    for me, mi, mo, bw, bh in orients:
        if bw > w or bh > h:
            continue
        anchors = [(dx, dy) for dy in range(h - bh + 1) for dx in range(w - bw + 1)]
        # Minimize control-path latency (ctrl -> pin1 -> opin -> out_coord) first!
        anchors.sort(
            key=lambda a: (
                abs(a[0] + mi[1][0] - ctrl_coord[0])
                + abs(a[1] + mi[1][1] - ctrl_coord[1])
                + abs(a[0] + mo[0][0] - out_coord[0])
                + abs(a[1] + mo[0][1] - out_coord[1]),
                abs(a[0] + mi[0][0] - u_tap[0]) + abs(a[1] + mi[0][1] - u_tap[1]),
            )
        )
        for dx, dy in anchors[:14]:
            placed_edges = [((p[0] + dx, p[1] + dy), (q[0] + dx, q[1] + dy)) for p, q in me]
            placed_in = [(p[0] + dx, p[1] + dy) for p in mi]
            placed_out = [(p[0] + dx, p[1] + dy) for p in mo]
            placed_nodes = active_nodes_of(placed_edges)

            exempt = {u_tap} if detached_preds is None else set(detached_preds)
            if (placed_nodes - exempt) & (base_nodes | all_ports):
                continue

            occ = base_nodes | placed_nodes | all_ports
            pin0, pin1, opin = placed_in[0], placed_in[1], placed_out[0]

            p_out = bfs_shortest_path(w, h, opin, out_coord, occ - {opin, out_coord}, rng=rng)
            if p_out is None:
                continue
            occ_out = occ | set(p_out)

            extra_data_edges: set[Edge] = set()
            if detached_preds is not None:
                # Route BOTH detached predecessors into pin0 with identical length (preserves dual-loop phase!)
                p1 = bfs_shortest_path(w, h, ctrl_coord, pin1, occ_out - {ctrl_coord, pin1}, rng=rng)
                if p1 is None:
                    continue
                occ_1 = occ_out | set(p1)
                da, db = detached_preds[0], detached_preds[1]
                ma = abs(da[0] - pin0[0]) + abs(da[1] - pin0[1])
                mb = abs(db[0] - pin0[0]) + abs(db[1] - pin0[1])
                if ma % 2 != mb % 2:
                    continue
                l_start = max(ma, mb)
                routed_pair = False
                for l_try in (l_start, l_start + 2):
                    pa = find_path_with_exact_length(w, h, da, pin0, l_try, occ_1 - {da, pin0}, rng, trials=4)
                    if pa is None:
                        continue
                    occ_a = occ_1 | set(pa)
                    pb = find_path_with_exact_length(w, h, db, pin0, l_try, occ_a - {db, pin0}, rng, trials=4)
                    if pb is None:
                        continue
                    if len(pa) >= 2 and len(pb) >= 2 and pa[-2] == pb[-2]:
                        continue
                    extra_data_edges.update(path_to_edges(pa))
                    extra_data_edges.update(path_to_edges(pb))
                    routed_pair = True
                    break
                if not routed_pair:
                    continue
                p0: list[Coord] = []
            elif elite_a.has_cycle:
                p1 = bfs_shortest_path(w, h, ctrl_coord, pin1, occ_out - {ctrl_coord, pin1}, rng=rng)
                if p1 is None:
                    continue
                occ_1 = occ_out | set(p1)
                p0_opt = bfs_shortest_path(w, h, u_tap, pin0, occ_1 - {u_tap, pin0}, rng=rng)
                if p0_opt is None:
                    continue
                p0 = p0_opt
            else:
                manh0 = abs(u_tap[0] - pin0[0]) + abs(u_tap[1] - pin0[1])
                manh1 = abs(ctrl_coord[0] - pin1[0]) + abs(ctrl_coord[1] - pin1[1])
                req_d0 = max(d_tap + manh0, manh1 - motif.sync_offsets[1] - tau_offset)
                need_l0 = req_d0 - d_tap
                if (need_l0 - manh0) % 2 != 0:
                    need_l0 += 1
                need_l1 = (d_tap + need_l0) + motif.sync_offsets[1] + tau_offset
                if need_l1 < manh1 or (need_l1 - manh1) % 2 != 0:
                    continue
                p0_opt = find_path_with_exact_length(
                    w, h, u_tap, pin0, need_l0, occ_out - {u_tap, pin0}, rng, trials=4
                )
                if p0_opt is None:
                    continue
                p0 = p0_opt
                occ_0 = occ_out | set(p0)
                p1 = find_path_with_exact_length(
                    w, h, ctrl_coord, pin1, need_l1, occ_0 - {ctrl_coord, pin1}, rng, trials=4
                )
                if p1 is None:
                    continue

            new_edges = set(base_edges) | set(placed_edges) | extra_data_edges
            if p0:
                new_edges.update(path_to_edges(p0))
            new_edges.update(path_to_edges(p1))
            new_edges.update(path_to_edges(p_out))
            sig = frozenset(new_edges)
            if new_edges != edges_a and sig not in seen_sigs:
                seen_sigs.add(sig)
                ctrl_delay = (len(p1) - 1) + (len(p_out) - 1)
                built_ranked.append((ctrl_delay, circuit_with_edges(elite_a.circuit, new_edges)))
                break

    built_ranked.sort(key=lambda item: (item[0], len(item[1].edges)))
    return [c for _, c in built_ranked[:max_variants]]


# ---------------------------------------------------------------------------
# Mode C Packing: Multi-Output Port Union & Non-Destructive Outgoing Tap
# ---------------------------------------------------------------------------


def pack_multi_output_union(
    elite_a: EliteEntry,
    elite_b: EliteEntry,
    q_a: str,
    q_b: str,
    adapter: CsdBoardAdapter,
    rng: random.Random,
) -> Circuit | None:
    """Combine backward cone of q_a from elite_a with backward cone of q_b from elite_b."""
    in_set = set(adapter.inputs.values())
    cone_a = backward_cone_edges(elite_a.circuit.edges, adapter.outputs[q_a])
    cone_b = backward_cone_edges(elite_b.circuit.edges, adapter.outputs[q_b])
    if not cone_a or not cone_b:
        return None

    # 1) Direct union if no edge in (cone_b - cone_a) enters active_nodes(cone_a)
    #    AND no edge in (cone_a - cone_b) enters active_nodes(cone_b) (safe shared prefix or disjoint!)
    nodes_a = active_nodes_of(cone_a)
    nodes_b = active_nodes_of(cone_b)
    b_only = cone_b - cone_a
    a_only = cone_a - cone_b
    if (not any(v in nodes_a for _, v in b_only)) and (not any(v in nodes_b for _, v in a_only)):
        merged = cone_a | cone_b
        if merged != elite_a.circuit.edges and merged != elite_b.circuit.edges:
            return circuit_with_edges(elite_a.circuit, merged)

    # 2) Relocate cone_b onto free space outside nodes_a
    tmp_b = circuit_with_edges(elite_b.circuit, cone_b)
    ext_b = extract_stripped_core_with_ports(tmp_b)
    if ext_b is not None:
        m_b, in_names_b, _ = ext_b
        reloc = _relocate_core_motif_on_board(m_b, in_names_b, adapter, nodes_a - in_set, rng)
        if reloc is not None:
            rb_edges, rb_u, _ = reloc
            occ = nodes_a | active_nodes_of(rb_edges) | set(adapter.inputs.values()) | set(adapter.outputs.values())
            q_b_coord = adapter.outputs[q_b]
            p_out = bfs_shortest_path(
                adapter.width, adapter.height, rb_u, q_b_coord, occ - {rb_u, q_b_coord}, rng=rng
            )
            if p_out is not None:
                merged = cone_a | rb_edges | set(path_to_edges(p_out))
                if preserves_protected_cone(cone_a, merged, cone_a):
                    return circuit_with_edges(elite_a.circuit, merged)
    return None


def pack_protected_tap_for_second_output(
    elite_a: EliteEntry,
    q_done: str,
    q_todo: str,
    motifs_2pin: Sequence[CompiledMotif],
    adapter: CsdBoardAdapter,
    rng: random.Random,
) -> list[Circuit]:
    """From a solved output cone q_done, generate outgoing-tap candidates targeting q_todo."""
    w, h = adapter.width, adapter.height
    in_coords = adapter.inputs
    in_names = sorted(in_coords.keys())
    in_set = set(in_coords.values())
    out_coords = adapter.outputs
    all_ports = in_set | set(out_coords.values())
    q_done_coord = out_coords[q_done]
    q_todo_coord = out_coords[q_todo]

    prot = backward_cone_edges(elite_a.circuit.edges, q_done_coord)
    if not prot:
        return []
    prot_nodes = active_nodes_of(prot)
    cyc_edges = cycle_edges_of(prot)
    cyc_nodes = active_nodes_of(cyc_edges)
    out_adj, in_adj = edge_set_to_adj(prot)
    p0_dists = node_distances_from_sources(prot, [in_coords[in_names[0]]])
    blocked_all = prot_nodes | all_ports

    def _has_free_neighbor(pt: Coord) -> bool:
        for dx, dy in ORTHO_DIRS:
            nx, ny = pt[0] + dx, pt[1] + dy
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in blocked_all:
                return True
        return False

    hubs_in_prot = [n for n in prot_nodes if len(in_adj.get(n, ())) >= 3 and n != q_done_coord]
    loop_exits = [
        n
        for n in prot_nodes
        if n not in in_set
        and n != q_done_coord
        and n not in hubs_in_prot
        and (n in cyc_nodes or any(p in cyc_nodes for p in in_adj.get(n, ())))
    ]
    unconnected_ins = [p for p, c in in_coords.items() if c not in prot_nodes]

    # Prefer compact 5-edge superopt_hub for gating (C2a), and all 2-pin motifs for fresh C2c
    gating_motifs = [m for m in motifs_2pin if m.motif_class != "superopt_2pin"] or list(motifs_2pin)
    results: list[Circuit] = []

    # Strategy C2a: Tap a protected node through a compiled 2-pin hub motif gated by an unused input port
    if gating_motifs and unconnected_ins:
        raw_taps = loop_exits if loop_exits else [n for n in prot_nodes if n not in in_set and n != q_done_coord]
        tap_sources = [n for n in raw_taps if _has_free_neighbor(n)] or raw_taps
        rng.shuffle(tap_sources)
        ctrl_port = rng.choice(unconnected_ins)
        ctrl_coord = in_coords[ctrl_port]
        motif = gating_motifs[0]
        orients = list(get_d4_orientations(motif))
        rng.shuffle(orients)

        built_c2a: list[tuple[int, Circuit]] = []
        for u_tap in tap_sources[:6]:
            for me, mi, mo, bw, bh in orients:
                if bw > w or bh > h:
                    continue
                anchors = [(dx, dy) for dy in range(h - bh + 1) for dx in range(w - bw + 1)]
                anchors.sort(
                    key=lambda a: (
                        abs(a[0] + mi[1][0] - ctrl_coord[0])
                        + abs(a[1] + mi[1][1] - ctrl_coord[1])
                        + abs(a[0] + mo[0][0] - q_todo_coord[0])
                        + abs(a[1] + mo[0][1] - q_todo_coord[1]),
                        abs(a[0] + mi[0][0] - u_tap[0]) + abs(a[1] + mi[0][1] - u_tap[1]),
                    )
                )
                for dx, dy in anchors[:14]:
                    placed_e = [((p[0] + dx, p[1] + dy), (q[0] + dx, q[1] + dy)) for p, q in me]
                    placed_in = [(p[0] + dx, p[1] + dy) for p in mi]
                    placed_out = [(p[0] + dx, p[1] + dy) for p in mo]
                    pnodes = active_nodes_of(placed_e)
                    if pnodes & (prot_nodes | all_ports):
                        continue
                    occ = prot_nodes | pnodes | all_ports
                    pin0, pin1, opin = placed_in[0], placed_in[1], placed_out[0]
                    p_out = bfs_shortest_path(w, h, opin, q_todo_coord, occ - {opin, q_todo_coord}, rng=rng)
                    if p_out is None:
                        continue
                    occ1 = occ | set(p_out)
                    p1 = bfs_shortest_path(w, h, ctrl_coord, pin1, occ1 - {ctrl_coord, pin1}, rng=rng)
                    if p1 is None:
                        continue
                    occ2 = occ1 | set(p1)
                    p0 = bfs_shortest_path(w, h, u_tap, pin0, occ2 - {u_tap, pin0}, rng=rng)
                    if p0 is None:
                        continue
                    new_edges = set(prot) | set(placed_e) | set(path_to_edges(p0)) | set(path_to_edges(p1)) | set(path_to_edges(p_out))
                    if preserves_protected_cone(prot, new_edges, prot):
                        ctrl_lat = (len(p1) - 1) + (len(p_out) - 1)
                        built_c2a.append((ctrl_lat, circuit_with_edges(elite_a.circuit, new_edges)))
                        break
                if len(built_c2a) >= 4:
                    break
            if len(built_c2a) >= 4:
                break
        built_c2a.sort(key=lambda item: (item[0], len(item[1].edges)))
        results.extend(c for _, c in built_c2a[:2])

    # Strategy C2b: Tap a hub output (or immediate downstream node with a free neighbor) inside prot
    # and XOR-merge it synchronously with an upstream protected node using EXACT directed lag!
    if hubs_in_prot and len(results) < 2:
        partner_nodes: list[Coord] = []
        for n in loop_exits:
            if _has_free_neighbor(n):
                partner_nodes.append(n)
        for p_c in in_coords.values():
            if p_c in prot_nodes:
                partner_nodes.append(p_c)
        rng.shuffle(partner_nodes)

        for hub_u in hubs_in_prot:
            # Find tap point at hub_u or 1..3 steps downstream of hub_u with a free exit neighbor
            tap_hub_opts: list[tuple[Coord, int]] = []
            cur_h = hub_u
            extra_h = 0
            seen_h = {cur_h}
            for _ in range(4):
                if cur_h != q_done_coord and _has_free_neighbor(cur_h):
                    tap_hub_opts.append((cur_h, extra_h))
                outs_h = [v for v in out_adj.get(cur_h, ()) if v not in seen_h and v != q_done_coord]
                if not outs_h:
                    break
                cur_h = outs_h[0]
                seen_h.add(cur_h)
                extra_h += 1
            if not tap_hub_opts:
                continue

            for u_partner in partner_nodes[:6]:
                lag_base = shortest_directed_dist(list(prot), u_partner, hub_u)
                if lag_base is None or lag_base <= 0 or lag_base > 16:
                    continue
                d_base = p0_dists.get(u_partner, 0)
                for h_tap, h_extra in tap_hub_opts[:2]:
                    lag = lag_base + h_extra
                    merged = _route_two_branches_to_merge(
                        w,
                        h,
                        prot,
                        h_tap,
                        d_base + lag,
                        u_partner,
                        d_base,
                        q_todo_coord,
                        all_ports,
                        rng,
                        max_total_delta=26,
                        protected_nodes=prot_nodes,
                    )
                    if merged is not None and preserves_protected_cone(prot, merged, prot):
                        results.append(circuit_with_edges(elite_a.circuit, merged))
                        if len(results) >= 2:
                            break
                if len(results) >= 2:
                    break
            if len(results) >= 2:
                break

    # Strategy C2c: When q_done is solved cleanly with 0 unused inputs and no hub (or C2b failed),
    # mount a compact compiled 2-pin motif outside prot_nodes wired from 2 input ports into q_todo!
    if motifs_2pin and not unconnected_ins and len(in_names) >= 2 and len(results) < 2:
        # Prefer superopt_2pin (e.g. compact 8-edge Gen2 gate) first, then superopt_hub
        c2c_motifs = sorted(
            motifs_2pin,
            key=lambda m: (0 if m.motif_class == "superopt_2pin" else 1, len(m.edges)),
        )
        p_a, p_b = in_names[0], in_names[1]
        for motif in c2c_motifs[:2]:
            for port_pair in ((p_a, p_b), (p_b, p_a)):
                reloc = _relocate_core_motif_on_board(
                    motif, port_pair, adapter, prot_nodes - in_set, rng, max_orient_tries=8, max_anchor_tries=16
                )
                if reloc is None:
                    continue
                rb_edges, rb_u, _ = reloc
                occ = prot_nodes | active_nodes_of(rb_edges) | all_ports
                p_out = bfs_shortest_path(w, h, rb_u, q_todo_coord, occ - {rb_u, q_todo_coord}, rng=rng)
                if p_out is None:
                    continue
                merged = set(prot) | rb_edges | set(path_to_edges(p_out))
                if preserves_protected_cone(prot, merged, prot):
                    results.append(circuit_with_edges(elite_a.circuit, merged))
                    break
            if len(results) >= 2:
                break

    return results


# ---------------------------------------------------------------------------
# Top-level FuseSubgoalElitesOp Dispatcher (0-call screen -> top candidates)
# ---------------------------------------------------------------------------


def generate_fusion_candidates(
    elites: Sequence[EliteEntry],
    compiled_motifs: Mapping[str, CompiledMotif],
    adapter: CsdBoardAdapter,
    baseline: TaskBaseline,
    rng: random.Random,
    *,
    tried_keys: set[tuple[Any, ...]],
    max_candidates: int = 3,
) -> list[tuple[Circuit, str]]:
    """Screen elites in 0 simulation calls and pack up to max_candidates physical fusion circuits."""
    if not elites:
        return []

    steps = adapter.steps
    in_ports = sorted(adapter.input_ports)
    out_ports = sorted(adapter.output_ports)
    motifs_2pin = [
        m for m in compiled_motifs.values() if len(m.in_pins) == 2 and m.has_hub and not m.has_cycle
    ]
    motifs_2pin.sort(key=lambda m: (len(m.edges), m.width * m.height))

    candidates_out: list[tuple[Circuit, str]] = []

    # =======================================================================
    # MODE C: Multi-output port union and causal-cone tapping (2+ output ports)
    # =======================================================================
    if len(out_ports) >= 2:
        q0, q1 = out_ports[0], out_ports[1]
        elites_q0 = [e for e in elites if q0 in e.solved_ports and q1 not in e.solved_ports]
        elites_q1 = [e for e in elites if q1 in e.solved_ports and q0 not in e.solved_ports]

        # C1) Direct union of separately solved Q0 and Q1 elites
        if elites_q0 and elites_q1:
            ea = elites_q0[0]
            eb = elites_q1[0]
            fkey = ("C1", frozenset(ea.circuit.edges), frozenset(eb.circuit.edges))
            if fkey not in tried_keys:
                tried_keys.add(fkey)
                c = pack_multi_output_union(ea, eb, q0, q1, adapter, rng)
                if c is not None:
                    candidates_out.append((c, "fuse_mode_c_union"))

        # C2) Outgoing tap from a single-port-solved elite toward the unsolved port (capped per elite)
        for q_done, q_todo, pool in ((q0, q1, elites_q0), (q1, q0, elites_q1)):
            if len(candidates_out) >= max_candidates:
                break
            if not pool:
                continue
            ea = None
            slot_idx = -1
            for cand_e in pool[: min(4, len(pool))]:
                esig = frozenset(cand_e.circuit.edges)
                for s_i in range(3):
                    if ("C2_slot", esig, q_done, s_i) not in tried_keys:
                        ea = cand_e
                        slot_idx = s_i
                        break
                if ea is not None:
                    break
            if ea is None:
                continue
            tried_keys.add(("C2_slot", frozenset(ea.circuit.edges), q_done, slot_idx))
            tapped = pack_protected_tap_for_second_output(
                ea, q_done, q_todo, motifs_2pin, adapter, rng
            )
            for tc in tapped:
                fkey = ("C2", frozenset(tc.edges))
                if fkey not in tried_keys:
                    tried_keys.add(fkey)
                    candidates_out.append((tc, "fuse_mode_c_tap"))
                    if len(candidates_out) >= max_candidates:
                        break

        # C3) On 2-output tasks where one output port is solved and the other has an acyclic hub,
        # also allow Mode A1 (XOR with input port) strictly preserving the solved port's cone!
        if len(candidates_out) < max_candidates:
            for q_done, q_todo, pool in ((q0, q1, elites_q0), (q1, q0, elites_q1)):
                for ea in pool[:4]:
                    if len(candidates_out) >= max_candidates:
                        break
                    if ea.has_cycle or not ea.has_hub:
                        continue
                    q_bits = ea.out_bitints[q_todo]
                    if sum(b.bit_count() for b in q_bits) == 0:
                        continue
                    prot = backward_cone_edges(ea.circuit.edges, adapter.outputs[q_done])
                    d_e = ea.est_delay[q_todo]
                    al_a = tuple(_shift_bitint_to_zero(b, d_e, steps) for b in q_bits)
                    for p_name in in_ports:
                        p_bits = baseline.input_bitints[p_name]
                        fkey = ("C3_A1", frozenset(ea.circuit.edges), q_todo, p_name)
                        if fkey in tried_keys:
                            continue
                        # Require silent on empty_passed cases and non-trivial output
                        y_seq = [al_a[i] ^ p_bits[i] for i in range(len(al_a))]
                        if any(baseline.empty_passed[i] and y_seq[i] != 0 for i in range(len(y_seq))):
                            continue
                        if sum(y.bit_count() for y in y_seq) == 0:
                            continue
                        tried_keys.add(fkey)
                        c = pack_xor_with_input(
                            ea, p_name, 0, q_todo, adapter, rng, protected_edges=prot
                        )
                        if c is not None:
                            candidates_out.append((c, "fuse_mode_c_xor"))
                            if len(candidates_out) >= max_candidates:
                                break

    # =======================================================================
    # MODE A: 0-call Virtual Screener for Synchronous XOR Fusion (single-output)
    # =======================================================================
    if len(out_ports) == 1 and len(candidates_out) < max_candidates:
        q0 = out_ports[0]
        acyclic_elites = [
            e
            for e in elites
            if not e.has_cycle and e.output_active_bits > 0 and (e.has_hub or e.non_silent_pass_mask != 0 or e.in_port_mask.bit_count() >= 2)
        ]

        # Pre-align each acyclic elite's 6 output trajectories to t=0
        aligned_cache: dict[int, tuple[int, ...]] = {}
        err_cache: dict[int, int] = {}
        for idx_e, e in enumerate(acyclic_elites):
            d_e = e.est_delay[q0]
            al = tuple(_shift_bitint_to_zero(b, d_e, steps) for b in e.out_bitints[q0])
            aligned_cache[idx_e] = al
            err_cache[idx_e] = sum(
                abs(al[i].bit_count() - baseline.est_target_ones[i]) for i in range(len(al))
            )

        virtual_hits: list[tuple[tuple[Any, ...], str, Any]] = []

        # A2) Pair of elites (A XOR B) — supports exact union, disjoint subgoal union,
        #     multi-step sub-implicant fusion, and silent-cleaning complementation
        for i in range(len(acyclic_elites)):
            ea = acyclic_elites[i]
            al_a = aligned_cache[i]
            err_a = err_cache[i]
            for j in range(i + 1, len(acyclic_elites)):
                eb = acyclic_elites[j]
                if not (ea.has_hub or eb.has_hub):
                    continue
                al_b = aligned_cache[j]
                err_b = err_cache[j]
                if al_a == al_b:
                    continue

                silent_ok = True
                overlap = 0
                count_err = 0
                exact_ns_cases = 0
                for c_idx in range(len(al_a)):
                    y_c = al_a[c_idx] ^ al_b[c_idx]
                    if baseline.empty_passed[c_idx] and y_c != 0:
                        silent_ok = False
                        break
                    overlap += (al_a[c_idx] & al_b[c_idx]).bit_count()
                    dc = abs(y_c.bit_count() - baseline.est_target_ones[c_idx])
                    count_err += dc
                    if not baseline.empty_passed[c_idx] and dc == 0 and y_c != 0:
                        exact_ns_cases += 1
                if not silent_ok:
                    continue

                union_pass = ea.non_silent_pass_mask | eb.non_silent_pass_mask
                best_single_pass = max(
                    ea.non_silent_pass_mask.bit_count(), eb.non_silent_pass_mask.bit_count()
                )
                union_in = ea.in_port_mask | eb.in_port_mask
                best_single_in = max(ea.in_port_mask.bit_count(), eb.in_port_mask.bit_count())
                both_sub = (ea.pure_sub_mask.bit_count() >= 2) and (eb.pure_sub_mask.bit_count() >= 2)
                cleaned_silence = (not ea.silent_clean or not eb.silent_clean) and any(baseline.empty_passed)

                promising = (
                    count_err == 0
                    or (
                        overlap == 0
                        and (
                            union_pass.bit_count() > best_single_pass
                            or (both_sub and union_in.bit_count() > best_single_in)
                        )
                        and count_err < min(err_a, err_b)
                    )
                    or (
                        both_sub
                        and union_in.bit_count() > best_single_in
                        and count_err + 2 < min(err_a, err_b)
                    )
                    or (cleaned_silence and (ea.has_hub != eb.has_hub) and count_err < min(err_a, err_b))
                    or (count_err <= 2 and count_err < min(err_a, err_b))
                )
                if not promising:
                    continue

                sig_pair = tuple(
                    sorted(
                        (frozenset(ea.circuit.edges), frozenset(eb.circuit.edges)),
                        key=lambda s: (len(s), sorted(s)),
                    )
                )
                fkey = ("A2", sig_pair)
                if fkey in tried_keys:
                    continue
                score = (
                    0 if count_err == 0 else (1 if exact_ns_cases >= 2 else 2),
                    count_err,
                    0 if overlap == 0 else 1,
                    overlap,
                    -union_pass.bit_count(),
                    ea.edge_count + eb.edge_count,
                )
                virtual_hits.append((score, "A2", (ea, eb, fkey)))

        # A3) 0-call 3-way XOR lookahead (ea ^ eb ^ ec == exact target count):
        #     Emits the most compact 2-way intermediate pair so a 3-branch coalition
        #     synthesizes cleanly in 2 physical fusion steps!
        compact_hub_idxs = [
            idx_e
            for idx_e, e in enumerate(acyclic_elites)
            if e.has_hub and e.edge_count <= 34 and e.silent_clean
        ]
        compact_hub_idxs.sort(key=lambda idx_e: (acyclic_elites[idx_e].edge_count, err_cache[idx_e]))
        top_k = compact_hub_idxs[:10]
        existing_trajs = set(aligned_cache.values())
        for a_pos in range(len(top_k)):
            ia = top_k[a_pos]
            al_a = aligned_cache[ia]
            for b_pos in range(a_pos + 1, len(top_k)):
                ib = top_k[b_pos]
                al_b = aligned_cache[ib]
                ab_xor = tuple(al_a[c] ^ al_b[c] for c in range(len(al_a)))
                for c_pos in range(b_pos + 1, len(top_k)):
                    ic = top_k[c_pos]
                    al_c = aligned_cache[ic]
                    silent_ok = True
                    count_err3 = 0
                    for c_idx in range(len(al_a)):
                        y3 = ab_xor[c_idx] ^ al_c[c_idx]
                        if baseline.empty_passed[c_idx] and y3 != 0:
                            silent_ok = False
                            break
                        count_err3 += abs(y3.bit_count() - baseline.est_target_ones[c_idx])
                    if not silent_ok or count_err3 > 0:
                        continue
                    # Pick the most compact pair whose XOR is not already present in the archive
                    pair_opts = [
                        (ia, ib, ab_xor),
                        (ia, ic, tuple(al_a[c] ^ al_c[c] for c in range(len(al_a)))),
                        (ib, ic, tuple(al_b[c] ^ al_c[c] for c in range(len(al_a)))),
                    ]
                    pair_opts.sort(
                        key=lambda item: (
                            acyclic_elites[item[0]].edge_count + acyclic_elites[item[1]].edge_count
                        )
                    )
                    for px, py, p_traj in pair_opts:
                        if p_traj in existing_trajs:
                            continue
                        ex, ey = acyclic_elites[px], acyclic_elites[py]
                        sig_pair = tuple(
                            sorted(
                                (frozenset(ex.circuit.edges), frozenset(ey.circuit.edges)),
                                key=lambda s: (len(s), sorted(s)),
                            )
                        )
                        fkey = ("A2", sig_pair)
                        if fkey in tried_keys:
                            continue
                        score = (
                            0,
                            1,
                            0,
                            0,
                            -(ex.non_silent_pass_mask | ey.non_silent_pass_mask).bit_count(),
                            ex.edge_count + ey.edge_count,
                        )
                        virtual_hits.append((score, "A2", (ex, ey, fkey)))
                        break

        # A1) Nonlinear elite A XOR shifted input port wire P_k
        #     Detects both full exact solutions (count_err == 0) AND clean sub-implicant
        #     transformations (e.g. silent-cleaning or exact match on >=1 non-silent case!).
        shifts = (0, 2, -2, 4, -4) if len(in_ports) == 1 else (0,)
        has_any_silent_case = any(baseline.empty_passed)
        for i, ea in enumerate(acyclic_elites):
            if not ea.has_hub:
                continue
            al_a = aligned_cache[i]
            err_a = err_cache[i]
            a_exact_ns = sum(
                1
                for c_idx in range(len(al_a))
                if not baseline.empty_passed[c_idx]
                and al_a[c_idx].bit_count() == baseline.est_target_ones[c_idx]
            )
            for p_name in in_ports:
                p_bits = baseline.input_bitints[p_name]
                for sh in shifts:
                    silent_ok = True
                    count_err = 0
                    nonzero_xor = False
                    exact_ns_cases = 0
                    for c_idx in range(len(al_a)):
                        pb = _shift_input_bitint(p_bits[c_idx], sh, steps)
                        y_c = al_a[c_idx] ^ pb
                        if y_c != 0:
                            nonzero_xor = True
                        if baseline.empty_passed[c_idx] and y_c != 0:
                            silent_ok = False
                            break
                        dc = abs(y_c.bit_count() - baseline.est_target_ones[c_idx])
                        count_err += dc
                        if not baseline.empty_passed[c_idx] and dc == 0 and y_c != 0:
                            exact_ns_cases += 1
                    if not silent_ok or not nonzero_xor:
                        continue

                    cleaned_silence = has_any_silent_case and (not ea.silent_clean)
                    subgoal_match = (exact_ns_cases >= 1 and exact_ns_cases > a_exact_ns) or (
                        exact_ns_cases >= 2 and count_err <= err_a + 12
                    )
                    if (
                        count_err == 0
                        or (count_err <= 2 and count_err < err_a)
                        or (cleaned_silence and ea.edge_count <= 34)
                        or (subgoal_match and ea.edge_count <= 34)
                    ):
                        fkey = ("A1", frozenset(ea.circuit.edges), p_name, sh)
                        if fkey in tried_keys:
                            continue
                        tier = 0 if count_err == 0 else (1 if (cleaned_silence or exact_ns_cases >= 2) else 2)
                        score = (
                            tier,
                            count_err if tier == 0 else -exact_ns_cases,
                            0 if cleaned_silence else 1,
                            count_err,
                            -ea.non_silent_pass_mask.bit_count(),
                            ea.edge_count + 4,
                        )
                        virtual_hits.append((score, "A1", (ea, p_name, sh, fkey)))

        virtual_hits.sort(key=lambda item: item[0])
        for _, kind, payload in virtual_hits[:6]:
            if len(candidates_out) >= max_candidates:
                break
            if kind == "A2":
                ea, eb, fkey = payload
                tried_keys.add(fkey)
                c = pack_xor_two_elites(ea, eb, q0, adapter, rng)
                if c is not None:
                    candidates_out.append((c, "fuse_mode_a_elites"))
            else:
                ea, p_name, sh, fkey = payload
                tried_keys.add(fkey)
                c = pack_xor_with_input(ea, p_name, sh, q0, adapter, rng)
                if c is not None:
                    candidates_out.append((c, "fuse_mode_a_wire"))

    # =======================================================================
    # MODE B: External Gating via Compiled 2-Pin Hub Motif
    # =======================================================================
    if len(out_ports) == 1 and motifs_2pin and len(candidates_out) < max_candidates:
        q0 = out_ports[0]
        gating_pool: list[tuple[tuple[Any, ...], EliteEntry, str, int]] = []
        for ea in elites:
            if ea.non_silent_pass_mask == 0 and not ea.has_cycle:
                continue
            failing_cases = [
                c_idx for c_idx in range(adapter.num_public_cases) if (ea.pass_mask & (1 << c_idx)) == 0
            ]
            if not failing_cases:
                continue
            failing_in_mask = 0
            for c_idx in failing_cases:
                failing_in_mask |= baseline.active_in_masks[c_idx]
            disconnected = [
                p for idx_p, p in enumerate(in_ports) if (ea.in_port_mask & (1 << idx_p)) == 0
            ]
            ctrl_cands: list[tuple[str, int]] = []
            for p in disconnected:
                p_idx = in_ports.index(p)
                if failing_in_mask & (1 << p_idx):
                    ctrl_cands.append((p, 0))
            if not ctrl_cands and disconnected and ea.non_silent_pass_mask != 0:
                ctrl_cands.append((disconnected[0], 0))
            if not ctrl_cands and not ea.has_cycle and ea.non_silent_pass_mask != 0:
                for tau in (0, 2, -2, 4, -4):
                    ctrl_cands.append((in_ports[0], tau))

            for ctrl_p, tau in ctrl_cands:
                fkey = ("B", frozenset(ea.circuit.edges), ctrl_p, tau, motifs_2pin[0].canonical_key)
                if fkey in tried_keys:
                    continue
                prio = (
                    0 if ctrl_p in disconnected else 1,
                    -ea.non_silent_pass_mask.bit_count(),
                    len(failing_cases),
                    ea.edge_count,
                )
                gating_pool.append((prio, ea, ctrl_p, tau))

        gating_pool.sort(key=lambda x: x[0])
        for _, ea, ctrl_p, tau in gating_pool[:4]:
            if len(candidates_out) >= max_candidates:
                break
            m2 = motifs_2pin[0]
            fkey = ("B", frozenset(ea.circuit.edges), ctrl_p, tau, m2.canonical_key)
            tried_keys.add(fkey)
            variants = pack_external_gating_fusion(
                ea, m2, ctrl_p, q0, adapter, rng, tau_offset=tau, max_variants=2
            )
            for c in variants:
                candidates_out.append((c, "fuse_mode_b_gate"))
                if len(candidates_out) >= max_candidates:
                    break

    return candidates_out
