"""S0 instrument controls (OracleWitness03, EmptyCircuit, LinearCeiling, FakeDestructiveMuteR2_3,
FakeDestructiveMuteR4_2, FakeDestructiveMuteR4_4) and 5-seed noise calibration
(S0_PrimitiveGraphMutator) for NOGA_03_CSD.

WARNING: Belongs to the frozen judges/ zone; must NOT be imported by inventor/.
"""

from __future__ import annotations

import json
import math
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from judges._oracle_witnesses_03 import build_all_witnesses_03  # noqa: E402
from judges.noga03_csd_judge import (  # noqa: E402
    ALL_TASK_IDS,
    CONFIRMATORY_SEEDS_03,
    PHASE1_TASK_IDS,
    PHASE2_TASK_IDS,
    R4_COALITION_TASK_IDS,
    ROUND_IA_NAME,
    ROUND_IA_TASK_IDS,
    ROUND_IB_NAME,
    ROUND_IB_TASK_IDS,
    BudgetExceededError,
    CsdBudgetedSimulator,
    CsdTaskHandle,
    Noga03CsdJudge,
)
from scripts.env_info import collect_env_info  # noqa: E402
from sim.grid import ORTHOGONAL_DELTAS, Circuit, Coord, PhysicsConfig  # noqa: E402

SILENT_PENALTY = 0.25


def _empty_circuit(handle: CsdTaskHandle) -> Circuit:
    return Circuit(
        width=handle.width,
        height=handle.height,
        physics=PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal"),
        inputs=dict(handle.inputs),
        outputs=dict(handle.outputs),
    )


def _manhattan_path(start: Coord, end: Coord, horizontal_first: bool = True) -> list[Coord]:
    pts = [start]
    sx, sy = start
    ex, ey = end
    if horizontal_first:
        if sx != ex:
            pts.append((ex, sy))
        if sy != ey:
            pts.append((ex, ey))
    else:
        if sy != ey:
            pts.append((sx, ey))
        if sx != ex:
            pts.append((ex, ey))
    return pts


def _max_in_degree(circuit: Circuit) -> int:
    deg: dict[Coord, int] = {}
    for _, v in circuit.edges:
        deg[v] = deg.get(v, 0) + 1
    return max(deg.values(), default=0)


def build_linear_ceiling_candidates_03(judge: Noga03CsdJudge) -> dict[str, list[Circuit]]:
    """Build representative GF(2)-linear circuits (every cell in-degree <= 2) per Phase II task.

    Covers single-input wires (P0, P1, P2), 2-input and 3-input XOR combinations (including
    exact synchronous 3-input XOR on R1_2 and R4_1), single loops (6/8/12) routed to outputs,
    dual-loop (6 + 8) interference without nonlinear mute on R3_1, and linear temporal echo
    cascades on R3_2, R3_3, and R4_3.
    """
    candidates: dict[str, list[Circuit]] = {}
    for tid in PHASE2_TASK_IDS:
        h = judge.get_task_handle(tid)
        task_cands: list[Circuit] = []
        in_positions = list(h.inputs.values())
        out_positions = list(h.outputs.values())
        first_in = in_positions[0]
        first_out = out_positions[0]

        # 1) Direct wire from each individual input port to all outputs
        for src in in_positions:
            c_wire = _empty_circuit(h)
            for out_pos in out_positions:
                if src != out_pos:
                    c_wire.add_path(_manhattan_path(src, out_pos, horizontal_first=True))
            if _max_in_degree(c_wire) <= 2:
                task_cands.append(c_wire)

        # 2) Pure GF(2) 2-input XOR combiners across all pairs of input ports into Q0
        for i in range(len(in_positions)):
            for j in range(i + 1, len(in_positions)):
                c_xor = _empty_circuit(h)
                c_xor.add_path(_manhattan_path(in_positions[i], first_out, horizontal_first=True))
                c_xor.add_path(_manhattan_path(in_positions[j], first_out, horizontal_first=False))
                if _max_in_degree(c_xor) <= 2:
                    task_cands.append(c_xor)

        # 3) Single memory loops (periods 6, 8, 12) routed to output(s) without any >=3-input node
        ax, ay = first_in
        bx, by = first_out
        for rw, rh in ((2, 1), (2, 2), (3, 3)):
            lx = min(max(ax + 1, 2), h.width - rw - 3)
            ly = min(max(ay, rh + 1), h.height - 2)
            if lx >= 0 and ly - rh >= 0 and lx + rw < h.width:
                c_loop = _empty_circuit(h)
                c_loop.add_path(_manhattan_path((ax, ay), (lx, ly), horizontal_first=True))
                c_loop.add_path(
                    [(lx, ly), (lx, ly - rh), (lx + rw, ly - rh), (lx + rw, ly), (lx, ly)]
                )
                for out_pos in out_positions:
                    c_loop.add_path(_manhattan_path((lx + rw, ly), out_pos, horizontal_first=True))
                if _max_in_degree(c_loop) <= 2:
                    task_cands.append(c_loop)

        # 4) Task-specific strongest linear controls
        if tid == "R1_2_mux_2to1":
            # Exact synchronous 3-input XOR: P0 XOR P1 XOR P2 (all cells in-degree <= 2)
            c_xor3 = _empty_circuit(h)
            c_xor3.add_path([(1, 7), (1, 4)])  # P0 -> (1,4) [3]
            c_xor3.add_path([(1, 1), (1, 4)])  # P1 -> (1,4) [3]
            c_xor3.add_path([(1, 4), (2, 4), (2, 5), (6, 5), (6, 4)])  # delay 3+7=10 (S)
            c_xor3.add_path([(4, 4), (4, 0), (6, 0), (6, 4)])  # P2 -> (6,4) [4+2+4=10] (N)
            c_xor3.add_path([(6, 4), (12, 4)])  # Q0=(12,4), Delta=16
            task_cands.append(c_xor3)
        elif tid == "R4_1_majority3_carry":
            # Exact synchronous 3-input XOR: P0 XOR P1 XOR P2 (all cells in-degree <= 2)
            c_xor3 = _empty_circuit(h)
            c_xor3.add_path([(2, 2), (2, 4)])  # P0 -> (2,4) [2]
            c_xor3.add_path([(2, 6), (2, 4)])  # P1 -> (2,4) [2]
            c_xor3.add_path([(2, 4), (8, 4)])  # delay 2+6=8 (W)
            c_xor3.add_path([(6, 2), (6, 0), (8, 0), (8, 4)])  # P2 -> (8,4) [2+2+4=8] (N)
            c_xor3.add_path([(8, 4), (12, 4)])  # Q0=(12,4), Delta=12
            task_cands.append(c_xor3)

            # Exact synchronous 2-input XOR pairs into Q0 (P0^P1, P0^P2, P1^P2)
            c_p01 = _empty_circuit(h)
            c_p01.add_path([(2, 2), (2, 4)])
            c_p01.add_path([(2, 6), (2, 4)])
            c_p01.add_path([(2, 4), (12, 4)])
            task_cands.append(c_p01)

            c_p02 = _empty_circuit(h)
            c_p02.add_path([(2, 2), (4, 2)])
            c_p02.add_path([(6, 2), (4, 2)])
            c_p02.add_path([(4, 2), (4, 4), (12, 4)])
            task_cands.append(c_p02)

            c_p12 = _empty_circuit(h)
            c_p12.add_path([(2, 6), (6, 6)])  # length 4
            c_p12.add_path([(6, 2), (6, 6)])  # length 4
            c_p12.add_path([(6, 6), (12, 6), (12, 4)])
            task_cands.append(c_p12)
        elif tid == "R3_1_dual_loop_6_8_mute":
            # Full dual-loop (period 6 + period 8) XOR interference WITHOUT nonlinear mute node
            c_dual = _empty_circuit(h)
            c_dual.add_path([(1, 4), (2, 4)])
            c_dual.add_path([(2, 4), (2, 2)])
            c_dual.add_path([(2, 2), (2, 1), (4, 1), (4, 2), (2, 2)])  # 6-step loop
            c_dual.add_path([(4, 2), (6, 2), (6, 4)])
            c_dual.add_path([(2, 4), (2, 5)])
            c_dual.add_path([(2, 5), (2, 7), (4, 7), (4, 5), (2, 5)])  # 8-step loop
            c_dual.add_path([(4, 5), (6, 5), (6, 4)])
            c_dual.add_path([(6, 4), (12, 4)])
            task_cands.append(c_dual)

            # Same dual-loop with a single linear (in-degree 2) path from P1=(9,1)
            c_dual_lin_p1 = _empty_circuit(h)
            c_dual_lin_p1.edges = set(c_dual.edges)
            c_dual_lin_p1.add_path([(9, 1), (9, 4)])
            task_cands.append(c_dual_lin_p1)
        elif tid in ("R3_2_serial_lock_101", "R3_3_pulse_width_2_filter", "R4_3_burst_011_detector"):
            # Linear GF(2) dual-echo: P0(t-d) XOR P0(t-d-2)
            c_echo = _empty_circuit(h)
            c_echo.add_path([(1, 4), (3, 4)])
            c_echo.add_path([(3, 4), (6, 4)])
            c_echo.add_path([(3, 4), (3, 3), (6, 3), (6, 4)])
            c_echo.add_path([(6, 4), (11, 4)])
            task_cands.append(c_echo)

            # Linear GF(2) triple-echo cascade: (P0(t-d) XOR P0(t-d-2)) XOR P0(t-d-4)
            c_triple = _empty_circuit(h)
            c_triple.add_path([(1, 4), (2, 4)])
            c_triple.add_path([(2, 4), (5, 4)])
            c_triple.add_path([(2, 4), (2, 3), (5, 3), (5, 4)])
            c_triple.add_path([(5, 4), (9, 4)])
            c_triple.add_path([(2, 4), (2, 6), (9, 6), (9, 4)])
            c_triple.add_path([(9, 4), (11, 4)])
            task_cands.append(c_triple)
        elif tid == "R4_4_dual_muted_mem6_2out":
            # Shared 6-step memory loop routed linearly to both Q0 and Q1 with linear P1/P2 taps
            c_lin_mem = _empty_circuit(h)
            c_lin_mem.add_path([(1, 4), (2, 4)])
            c_lin_mem.add_path([(2, 4), (2, 3), (4, 3), (4, 4), (2, 4)])
            c_lin_mem.add_path([(4, 4), (5, 4)])
            c_lin_mem.add_path([(5, 4), (5, 2), (12, 2)])
            c_lin_mem.add_path([(5, 4), (5, 6), (12, 6)])
            c_lin_mem.add_path([(8, 1), (8, 2)])
            c_lin_mem.add_path([(8, 7), (8, 6)])
            task_cands.append(c_lin_mem)

        for cand in task_cands:
            assert _max_in_degree(cand) <= 2, f"LinearCeiling candidate exceeded in-degree 2 on {tid}"
        candidates[tid] = task_cands
    return candidates


def build_fake_destructive_mute_r2_3(judge: Noga03CsdJudge) -> Circuit:
    """Negative control for R2_3: puts INHIBIT inside the 6-step loop (destroys stored word)."""
    h = judge.get_task_handle("R2_3_non_destructive_mute_mem6")
    c = _empty_circuit(h)
    c.add_path([(1, 5), (4, 5), (4, 4)])
    c.add_path([(4, 4), (4, 3), (6, 3), (6, 4), (4, 4)])  # 6-step loop
    c.add_path([(6, 4), (11, 4)])
    # P1=(7,1) connected as INHIBIT directly into loop corner (6,3) -> wipes loop!
    c.add_path([(7, 1), (6, 1), (6, 3)])
    c.add_path([(7, 1), (7, 3), (6, 3)])
    return c


def build_fake_destructive_mute_r4_2(judge: Noga03CsdJudge) -> Circuit:
    """Negative control for R4_2: keeps valid pre-mask, but puts P2 INHIBIT inside the 6-step loop."""
    h = judge.get_task_handle("R4_2_masked_mute_mem6")
    c = _empty_circuit(h)
    # Valid pre-mask w = P0 AND NOT P1 at J1=(5,4)
    c.add_path([(1, 5), (5, 5), (5, 4)])
    c.add_path([(3, 1), (3, 4), (5, 4)])
    c.add_path([(3, 1), (5, 1), (5, 4)])
    # 6-step loop (6,4)->(6,3)->(8,3)->(8,4)->(6,4)
    c.add_path([(5, 4), (6, 4)])
    c.add_path([(6, 4), (6, 3), (8, 3), (8, 4), (6, 4)])
    # P2=(9,1) wired destructively into loop corner (8,3) -> wipes stored word!
    c.add_path([(9, 1), (8, 1), (8, 3)])
    c.add_path([(9, 1), (9, 3), (8, 3)])
    # Output directly to Q0=(12,4)
    c.add_path([(8, 4), (12, 4)])
    return c


def build_fake_destructive_mute_r4_4(judge: Noga03CsdJudge) -> Circuit:
    """Negative control for R4_4: puts P1 INHIBIT inside the shared 6-step loop (destroys state)."""
    h = judge.get_task_handle("R4_4_dual_muted_mem6_2out")
    c = _empty_circuit(h)
    # 6-step loop (4,4)->(4,3)->(6,3)->(6,4)->(4,4)
    c.add_path([(1, 4), (4, 4)])
    c.add_path([(4, 4), (4, 3), (6, 3), (6, 4), (4, 4)])
    # P1=(8,1) wired destructively into loop corner (6,3) -> erases loop for both Q0 and Q1!
    c.add_path([(8, 1), (6, 1), (6, 3)])
    c.add_path([(8, 1), (8, 3), (6, 3)])
    # Split loop tap (6,4)->(7,4) to Q0 directly and to Q1 through external P2 mute
    c.add_path([(6, 4), (7, 4)])
    c.add_path([(7, 4), (10, 4), (10, 2), (12, 2)])
    c.add_path([(7, 4), (7, 5), (10, 5), (10, 6)])
    c.add_path([(8, 7), (10, 7), (10, 6)])
    c.add_path([(8, 7), (8, 6), (10, 6)])
    c.add_path([(10, 6), (12, 6)])
    return c


def run_positive_and_negative_controls_03(judge: Noga03CsdJudge) -> dict[str, Any]:
    # 1) Positive control: OracleWitness03
    witnesses = build_all_witnesses_03()
    oracle_results: dict[str, dict[str, Any]] = {}
    ia_pass = 0
    ib_pass = 0
    p2_pass = 0
    r4_pass = 0
    for tid in ALL_TASK_IDS:
        v = judge.submit(tid, witnesses[tid])
        oracle_results[tid] = {
            "round_name": v.round_name,
            "family": v.family,
            "passed": v.passed,
            "public_passed": v.public_passed,
            "hidden_passed": v.hidden_passed,
            "matched_delta": v.matched_delta,
            "edge_count": len(witnesses[tid].edges),
        }
        if v.passed == 1:
            if v.round_name == ROUND_IA_NAME:
                ia_pass += 1
            elif v.round_name == ROUND_IB_NAME:
                ib_pass += 1
            else:
                p2_pass += 1
                if tid in R4_COALITION_TASK_IDS:
                    r4_pass += 1

    # 2) Negative control 1: EmptyCircuit
    empty_ia = sum(
        judge.submit(tid, _empty_circuit(judge.get_task_handle(tid))).passed
        for tid in ROUND_IA_TASK_IDS
    )
    empty_ib = sum(
        judge.submit(tid, _empty_circuit(judge.get_task_handle(tid))).passed
        for tid in ROUND_IB_TASK_IDS
    )
    empty_p2 = sum(
        judge.submit(tid, _empty_circuit(judge.get_task_handle(tid))).passed
        for tid in PHASE2_TASK_IDS
    )

    # 3) Negative control 2: LinearCeiling (max in-degree <= 2 across all 16 Phase II tasks)
    lin_cands = build_linear_ceiling_candidates_03(judge)
    lin_p2_details: dict[str, int] = {}
    lin_p2_passed = 0
    for tid, cands in lin_cands.items():
        best = max(judge.submit(tid, c).passed for c in cands)
        lin_p2_details[tid] = best
        lin_p2_passed += best

    # 4) Negative controls 3-5: FakeDestructiveMute on R2_3, R4_2, and R4_4
    fake_r2_3 = build_fake_destructive_mute_r2_3(judge)
    fake_r2_3_verdict = judge.submit("R2_3_non_destructive_mute_mem6", fake_r2_3)

    fake_r4_2 = build_fake_destructive_mute_r4_2(judge)
    fake_r4_2_verdict = judge.submit("R4_2_masked_mute_mem6", fake_r4_2)

    fake_r4_4 = build_fake_destructive_mute_r4_4(judge)
    fake_r4_4_verdict = judge.submit("R4_4_dual_muted_mem6_2out", fake_r4_4)

    return {
        "oracle_witness_03": {
            "round_ia_passed": ia_pass,
            "round_ia_total": len(ROUND_IA_TASK_IDS),
            "round_ib_passed": ib_pass,
            "round_ib_total": len(ROUND_IB_TASK_IDS),
            "phase1_passed": ia_pass + ib_pass,
            "phase1_total": len(PHASE1_TASK_IDS),
            "phase2_passed": p2_pass,
            "phase2_total": len(PHASE2_TASK_IDS),
            "r4_coalition_passed": r4_pass,
            "r4_coalition_total": len(R4_COALITION_TASK_IDS),
            "tasks": oracle_results,
        },
        "empty_circuit": {
            "round_ia_passed": empty_ia,
            "round_ib_passed": empty_ib,
            "phase1_passed": empty_ia + empty_ib,
            "phase1_total": len(PHASE1_TASK_IDS),
            "phase2_passed": empty_p2,
            "phase2_total": len(PHASE2_TASK_IDS),
        },
        "linear_ceiling": {
            "phase2_passed": lin_p2_passed,
            "phase2_total": len(PHASE2_TASK_IDS),
            "per_task_best_passed": lin_p2_details,
        },
        "fake_destructive_mute_r2_3": {
            "passed": fake_r2_3_verdict.passed,
            "bit_accuracy_hidden": fake_r2_3_verdict.bit_accuracy_hidden,
        },
        "fake_destructive_mute_r4_2": {
            "passed": fake_r4_2_verdict.passed,
            "bit_accuracy_hidden": fake_r4_2_verdict.bit_accuracy_hidden,
        },
        "fake_destructive_mute_r4_4": {
            "passed": fake_r4_4_verdict.passed,
            "bit_accuracy_hidden": fake_r4_4_verdict.bit_accuracy_hidden,
        },
    }


# ---------------------------------------------------------------------------
# S0 Noise Calibration: S0_PrimitiveGraphMutator (evaluate_public only, no lib)
# ---------------------------------------------------------------------------


def _all_possible_edges(width: int, height: int) -> list[tuple[Coord, Coord]]:
    deltas = sorted(ORTHOGONAL_DELTAS)
    edges: list[tuple[Coord, Coord]] = []
    for y in range(height):
        for x in range(width):
            for dx, dy in deltas:
                nx, ny = x + dx, y + dy
                if 0 <= nx < width and 0 <= ny < height:
                    edges.append(((x, y), (nx, ny)))
    return edges


def _random_manhattan_edges(
    rng: random.Random,
    u: Coord,
    v: Coord,
    width: int,
    height: int,
    *,
    allow_bend: bool = True,
) -> list[tuple[Coord, Coord]]:
    if u == v:
        return []
    cx, cy = u
    tx, ty = v
    edges: list[tuple[Coord, Coord]] = []
    if allow_bend and rng.random() < 0.35:
        mx = rng.randrange(width)
        my = rng.randrange(height)
        waypoints = [(mx, my), (tx, ty)]
    else:
        waypoints = [(tx, ty)]
    for wx, wy in waypoints:
        horiz_first = rng.random() < 0.5
        axes = ("x", "y") if horiz_first else ("y", "x")
        for axis in axes:
            if axis == "x":
                while cx != wx:
                    nx = cx + (1 if wx > cx else -1)
                    edges.append(((cx, cy), (nx, cy)))
                    cx = nx
            else:
                while cy != wy:
                    ny = cy + (1 if wy > cy else -1)
                    edges.append(((cx, cy), (cx, ny)))
                    cy = ny
    return edges


def _random_fork_edges(
    rng: random.Random,
    u: Coord,
    v: Coord,
    width: int,
    height: int,
) -> list[tuple[Coord, Coord]]:
    """Create a 2-branch split/reconvergent fork between u and v."""
    if u == v:
        return []
    ux, uy = u
    vx, vy = v
    edges: list[tuple[Coord, Coord]] = []
    if ux != vx and uy != vy:
        for a, b in zip(_manhattan_path(u, v, True), _manhattan_path(u, v, True)[1:]):
            edges.extend(_random_manhattan_edges(rng, a, b, width, height, allow_bend=False))
        for a, b in zip(_manhattan_path(u, v, False), _manhattan_path(u, v, False)[1:]):
            edges.extend(_random_manhattan_edges(rng, a, b, width, height, allow_bend=False))
    else:
        edges.extend(_random_manhattan_edges(rng, u, v, width, height, allow_bend=False))
        if uy == vy:
            dy = 1 if (uy + 1 < height and (uy == 0 or rng.random() < 0.5)) else -1
            my = max(0, min(height - 1, uy + dy))
            if my != uy:
                for p1, p2 in [(u, (ux, my)), ((ux, my), (vx, my)), ((vx, my), v)]:
                    edges.extend(_random_manhattan_edges(rng, p1, p2, width, height, allow_bend=False))
        else:
            dx = 1 if (ux + 1 < width and (ux == 0 or rng.random() < 0.5)) else -1
            mx = max(0, min(width - 1, ux + dx))
            if mx != ux:
                for p1, p2 in [(u, (mx, uy)), ((mx, uy), (mx, vy)), ((mx, vy), v)]:
                    edges.extend(_random_manhattan_edges(rng, p1, p2, width, height, allow_bend=False))
    return edges


def _score_with_silent_penalty(passed: bool, acc: float, details: dict[str, Any]) -> float:
    if passed:
        return 2.0
    active_bits = int(details.get("output_active_bits", 0))
    return acc - (SILENT_PENALTY if active_bits == 0 else 0.0)


def run_s0_primitive_graph_mutator_on_task(
    handle: CsdTaskHandle,
    sim: CsdBudgetedSimulator,
    rng: random.Random,
) -> tuple[Circuit, dict[str, Any]]:
    """Simple library-free mutator (Manhattan paths, cycles, forks, edge toggles) with silent penalty.

    Uses strictly CsdBudgetedSimulator.evaluate_public(..., early_stop=True).
    """
    all_edges = _all_possible_edges(handle.width, handle.height)
    in_coords = list(handle.inputs.values())
    out_coords = list(handle.outputs.values())
    port_coords = in_coords + out_coords

    best_circuit = _empty_circuit(handle)
    best_passed = False
    best_acc = 0.0
    best_score = -1.0

    # Seed initial candidate with direct wires from P0 to each output so search starts non-silent
    init_cand = _empty_circuit(handle)
    for out_c in out_coords:
        for e in _random_manhattan_edges(rng, in_coords[0], out_c, handle.width, handle.height, allow_bend=False):
            init_cand.edges.add(e)

    try:
        passed, acc, details = sim.evaluate_public(init_cand, early_stop=True)
        best_circuit = init_cand
        best_passed = passed
        best_acc = acc
        best_score = _score_with_silent_penalty(passed, acc, details)
    except BudgetExceededError:
        return best_circuit, {
            "best_public_acc": 0.0,
            "public_passed": False,
            "sim_calls": sim.sim_calls,
            "edge_count": len(best_circuit.edges),
        }

    if best_passed:
        return best_circuit, {
            "best_public_acc": round(best_acc, 6),
            "public_passed": True,
            "sim_calls": sim.sim_calls,
            "edge_count": len(best_circuit.edges),
        }

    stagnation = 0
    while sim.remaining_calls > 0:
        cand = Circuit(
            width=handle.width,
            height=handle.height,
            physics=PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal"),
            edges=set(best_circuit.edges),
            inputs=dict(handle.inputs),
            outputs=dict(handle.outputs),
        )

        # Periodic restart when trapped in a local basin
        if stagnation >= 180:
            cand.edges.clear()
            for out_c in out_coords:
                src = rng.choice(in_coords)
                for e in _random_manhattan_edges(rng, src, out_c, handle.width, handle.height):
                    cand.edges.add(e)
            stagnation = 0

        active_nodes = list({u for u, _ in cand.edges} | {v for _, v in cand.edges})
        move = rng.random()

        if move < 0.34:
            # Primitive 1: toggle 1..3 orthogonal edges
            k = rng.randint(1, 3)
            for _ in range(k):
                e = rng.choice(all_edges)
                if e in cand.edges:
                    cand.edges.remove(e)
                else:
                    cand.edges.add(e)
        elif move < 0.62:
            # Primitive 2: add a Manhattan path between ports or active/random cells
            pool = port_coords + (active_nodes if active_nodes and rng.random() < 0.5 else [])
            u = rng.choice(pool) if rng.random() < 0.75 else (rng.randrange(handle.width), rng.randrange(handle.height))
            v = rng.choice(pool) if rng.random() < 0.75 else (rng.randrange(handle.width), rng.randrange(handle.height))
            for e in _random_manhattan_edges(rng, u, v, handle.width, handle.height):
                cand.edges.add(e)
        elif move < 0.78:
            # Primitive 3: add a small rectangular cycle (perimeter 4..12)
            rx = rng.randrange(max(1, handle.width - 3))
            ry = rng.randrange(max(1, handle.height - 3))
            rw = rng.randint(1, min(3, handle.width - 1 - rx))
            rh = rng.randint(1, min(3, handle.height - 1 - ry))
            loop_pts = [(rx, ry), (rx + rw, ry), (rx + rw, ry + rh), (rx, ry + rh), (rx, ry)]
            if rng.random() < 0.5:
                loop_pts.reverse()
            cand.add_path(loop_pts)
        elif move < 0.90:
            # Primitive 4: add a 2-branch fork / reconvergent split-merge
            u = rng.choice(in_coords) if rng.random() < 0.65 else (
                rng.choice(active_nodes) if active_nodes else rng.choice(port_coords)
            )
            v = (
                rng.choice(active_nodes)
                if active_nodes and rng.random() < 0.55
                else (rng.randrange(handle.width), rng.randrange(handle.height))
            )
            for e in _random_fork_edges(rng, u, v, handle.width, handle.height):
                cand.edges.add(e)
        elif cand.edges:
            # Primitive 5: prune 1..4 existing edges
            drop_k = min(len(cand.edges), rng.randint(1, 4))
            for e in rng.sample(list(cand.edges), k=drop_k):
                cand.edges.remove(e)

        try:
            passed, acc, details = sim.evaluate_public(cand, early_stop=True)
        except BudgetExceededError:
            break

        cand_score = _score_with_silent_penalty(passed, acc, details)
        if (
            passed
            or cand_score > best_score
            or (cand_score == best_score and len(cand.edges) < len(best_circuit.edges))
        ):
            best_circuit = cand
            best_passed = passed
            best_acc = acc
            best_score = cand_score
            stagnation = 0
            if passed:
                break
        else:
            stagnation += 1

    return best_circuit, {
        "best_public_acc": round(best_acc, 6),
        "public_passed": best_passed,
        "sim_calls": sim.sim_calls,
        "edge_count": len(best_circuit.edges),
    }


def run_full_s0_calibration_03(
    output_path: Path | None = None,
    seeds: tuple[int, ...] = CONFIRMATORY_SEEDS_03,
) -> dict[str, Any]:
    t_start = time.perf_counter()
    judge = Noga03CsdJudge()
    controls = run_positive_and_negative_controls_03(judge)

    per_seed: list[dict[str, Any]] = []
    ia_rates_pp: list[float] = []
    ib_rates_pp: list[float] = []
    p1_rates_pp: list[float] = []
    p2_rates_pp: list[float] = []
    r4_rates_pp: list[float] = []

    for seed in seeds:
        seed_t0 = time.perf_counter()
        rng = random.Random(seed)
        ia_passed = 0
        ib_passed = 0
        p2_passed = 0
        r4_passed = 0
        ia_calls = 0
        ib_calls = 0
        p2_calls = 0
        task_records: dict[str, Any] = {}

        for tid in ALL_TASK_IDS:
            handle = judge.get_task_handle(tid)
            sim = judge.make_budgeted_simulator(tid)
            task_rng = random.Random(rng.randrange(1 << 30))
            best_circuit, search_meta = run_s0_primitive_graph_mutator_on_task(
                handle, sim, task_rng
            )
            verdict = judge.submit(tid, best_circuit, sim_calls_used=sim.sim_calls)

            task_records[tid] = {
                "phase": verdict.phase,
                "round_name": verdict.round_name,
                "family": verdict.family,
                "passed": verdict.passed,
                "public_passed": verdict.public_passed,
                "hidden_passed": verdict.hidden_passed,
                "bit_accuracy_hidden": verdict.bit_accuracy_hidden,
                "best_public_acc": search_meta["best_public_acc"],
                "sim_calls_used": sim.sim_calls,
                "edge_count": len(best_circuit.edges),
            }
            if verdict.round_name == ROUND_IA_NAME:
                ia_passed += verdict.passed
                ia_calls += sim.sim_calls
            elif verdict.round_name == ROUND_IB_NAME:
                ib_passed += verdict.passed
                ib_calls += sim.sim_calls
            else:
                p2_passed += verdict.passed
                p2_calls += sim.sim_calls
                if tid in R4_COALITION_TASK_IDS:
                    r4_passed += verdict.passed

        p1_passed = ia_passed + ib_passed
        ia_pct = round(100.0 * ia_passed / len(ROUND_IA_TASK_IDS), 2)
        ib_pct = round(100.0 * ib_passed / len(ROUND_IB_TASK_IDS), 2)
        p1_pct = round(100.0 * p1_passed / len(PHASE1_TASK_IDS), 2)
        p2_pct = round(100.0 * p2_passed / len(PHASE2_TASK_IDS), 2)
        r4_pct = round(100.0 * r4_passed / len(R4_COALITION_TASK_IDS), 2)

        ia_rates_pp.append(ia_pct)
        ib_rates_pp.append(ib_pct)
        p1_rates_pp.append(p1_pct)
        p2_rates_pp.append(p2_pct)
        r4_rates_pp.append(r4_pct)

        per_seed.append(
            {
                "seed": seed,
                "round_ia_passed": ia_passed,
                "round_ia_total": len(ROUND_IA_TASK_IDS),
                "round_ia_pass_rate_pp": ia_pct,
                "round_ib_passed": ib_passed,
                "round_ib_total": len(ROUND_IB_TASK_IDS),
                "round_ib_pass_rate_pp": ib_pct,
                "phase1_passed": p1_passed,
                "phase1_total": len(PHASE1_TASK_IDS),
                "phase1_pass_rate_pp": p1_pct,
                "phase2_passed": p2_passed,
                "phase2_total": len(PHASE2_TASK_IDS),
                "phase2_pass_rate_pp": p2_pct,
                "r4_coalition_passed": r4_passed,
                "r4_coalition_total": len(R4_COALITION_TASK_IDS),
                "r4_coalition_pass_rate_pp": r4_pct,
                "round_ia_sim_calls": ia_calls,
                "round_ib_sim_calls": ib_calls,
                "phase1_sim_calls": ia_calls + ib_calls,
                "phase2_sim_calls": p2_calls,
                "elapsed_seconds": round(time.perf_counter() - seed_t0, 3),
                "tasks": task_records,
            }
        )

    ia_mean = round(statistics.mean(ia_rates_pp), 2)
    ib_mean = round(statistics.mean(ib_rates_pp), 2)
    p1_mean = round(statistics.mean(p1_rates_pp), 2)
    p2_mean = round(statistics.mean(p2_rates_pp), 2)
    r4_mean = round(statistics.mean(r4_rates_pp), 2)
    sd_cal_03 = round(statistics.stdev(p2_rates_pp), 4) if len(p2_rates_pp) > 1 else 0.0
    if math.isnan(sd_cal_03):
        sd_cal_03 = 0.0
    pass_margin_vs_b0_pp = max(35.0, round(2.0 * sd_cal_03, 2))

    artifact: dict[str, Any] = {
        "name": "Kalibracja S0 zamrożonego Sędziego NOGA_03_CSD",
        "provenance": "ARTEFAKT_EKSPERYMENTU",
        "contract": "docs/legs/PRE_03_CSD.md",
        "contract_version": "v1.0",
        "seeds": list(seeds),
        "environment": collect_env_info(REPO_ROOT),
        "controls": controls,
        "noise_calibration": {
            "method": "S0_PrimitiveGraphMutator",
            "round_ia_mean_pass_rate_pp": ia_mean,
            "round_ib_mean_pass_rate_pp": ib_mean,
            "phase1_mean_pass_rate_pp": p1_mean,
            "phase2_mean_pass_rate_pp": p2_mean,
            "r4_coalition_mean_pass_rate_pp": r4_mean,
            "sd_calibration_03_pp": sd_cal_03,
            "pass_margin_vs_b0_pp": pass_margin_vs_b0_pp,
            "formula": "max(35.0, round(2.0 * SD_calibration_03, 2))",
            "total_elapsed_seconds": round(time.perf_counter() - t_start, 3),
            "per_seed": per_seed,
        },
    }

    out_file = (
        output_path
        if output_path is not None
        else REPO_ROOT / "artifacts" / "s0_noga03_calibration.json"
    )
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        json.dumps(artifact, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return artifact


def main() -> int:
    result = run_full_s0_calibration_03()
    ctrl = result["controls"]
    nc = result["noise_calibration"]
    ow = ctrl["oracle_witness_03"]
    print(
        f"OracleWitness03: IA={ow['round_ia_passed']}/{ow['round_ia_total']}, "
        f"IB={ow['round_ib_passed']}/{ow['round_ib_total']} "
        f"(P1={ow['phase1_passed']}/{ow['phase1_total']}), "
        f"P2={ow['phase2_passed']}/{ow['phase2_total']} "
        f"(R4={ow['r4_coalition_passed']}/{ow['r4_coalition_total']})"
    )
    print(
        f"EmptyCircuit: P1={ctrl['empty_circuit']['phase1_passed']}/{ctrl['empty_circuit']['phase1_total']}, "
        f"P2={ctrl['empty_circuit']['phase2_passed']}/{ctrl['empty_circuit']['phase2_total']}"
    )
    print(
        f"LinearCeiling: P2={ctrl['linear_ceiling']['phase2_passed']}/{ctrl['linear_ceiling']['phase2_total']} | "
        f"FakeDestructiveMute R2_3={ctrl['fake_destructive_mute_r2_3']['passed']} "
        f"(hid_acc={ctrl['fake_destructive_mute_r2_3']['bit_accuracy_hidden']}), "
        f"R4_2={ctrl['fake_destructive_mute_r4_2']['passed']} "
        f"(hid_acc={ctrl['fake_destructive_mute_r4_2']['bit_accuracy_hidden']}), "
        f"R4_4={ctrl['fake_destructive_mute_r4_4']['passed']} "
        f"(hid_acc={ctrl['fake_destructive_mute_r4_4']['bit_accuracy_hidden']})"
    )
    for row in nc["per_seed"]:
        print(
            f"  seed {row['seed']}: IA={row['round_ia_passed']}/{row['round_ia_total']} ({row['round_ia_pass_rate_pp']:.2f}%), "
            f"IB={row['round_ib_passed']}/{row['round_ib_total']} ({row['round_ib_pass_rate_pp']:.2f}%), "
            f"P2={row['phase2_passed']}/{row['phase2_total']} ({row['phase2_pass_rate_pp']:.2f}%, "
            f"R4={row['r4_coalition_passed']}/{row['r4_coalition_total']}), "
            f"calls={row['phase1_sim_calls'] + row['phase2_sim_calls']}, t={row['elapsed_seconds']}s"
        )
    print(
        f"Summary: IA_mean={nc['round_ia_mean_pass_rate_pp']:.2f}%, "
        f"IB_mean={nc['round_ib_mean_pass_rate_pp']:.2f}%, "
        f"P2_mean={nc['phase2_mean_pass_rate_pp']:.2f}%, "
        f"R4_mean={nc['r4_coalition_mean_pass_rate_pp']:.2f}%, "
        f"SD_calibration_03={nc['sd_calibration_03_pp']:.4f} pp, "
        f"PASS_margin_vs_B0_pp={nc['pass_margin_vs_b0_pp']:.2f} pp"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
