"""S0 instrument controls (positive, negative, LinearCeiling) and 5-seed noise calibration.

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

from judges._oracle_witnesses import build_all_witnesses  # noqa: E402
from judges.noga01_hra_judge import (  # noqa: E402
    ALL_TASK_IDS,
    CONFIRMATORY_SEEDS,
    PHASE1_NAME,
    PHASE1_TASK_IDS,
    PHASE2_NAME,
    PHASE2_TASK_IDS,
    BudgetedSimulator,
    BudgetExceededError,
    Noga01HraJudge,
    TaskHandle,
)
from scripts.env_info import collect_env_info  # noqa: E402
from sim.grid import ORTHOGONAL_DELTAS, Circuit, Coord, PhysicsConfig  # noqa: E402


def _empty_circuit(handle: TaskHandle) -> Circuit:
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


def build_linear_ceiling_candidates(judge: Noga01HraJudge) -> dict[str, list[Circuit]]:
    """Build representative GF(2)-linear circuits (every cell in-degree <= 2) per Phase II task."""
    candidates: dict[str, list[Circuit]] = {}
    for tid in PHASE2_TASK_IDS:
        h = judge.get_task_handle(tid)
        task_cands: list[Circuit] = []

        # 1) Direct wire from primary input to each output
        c_wire = _empty_circuit(h)
        first_in = next(iter(h.inputs.values()))
        for out_pos in h.outputs.values():
            if first_in != out_pos:
                c_wire.add_path(_manhattan_path(first_in, out_pos, horizontal_first=True))
        if _max_in_degree(c_wire) <= 2:
            task_cands.append(c_wire)

        # 2) Pure GF(2) XOR combiner from first two inputs into first output
        in_positions = list(h.inputs.values())
        first_out = next(iter(h.outputs.values()))
        if len(in_positions) >= 2:
            c_xor = _empty_circuit(h)
            c_xor.add_path(_manhattan_path(in_positions[0], first_out, horizontal_first=True))
            c_xor.add_path(_manhattan_path(in_positions[1], first_out, horizontal_first=False))
            if _max_in_degree(c_xor) <= 2:
                task_cands.append(c_xor)

        # 3) Pure memory loops (periods 6, 8, 12) without any >=3-input nonlinear node
        c_loop = _empty_circuit(h)
        ax, ay = in_positions[0]
        bx, by = first_out
        if tid == "E1_1_mem6_reset":
            c_loop.add_path([(1, 4), (3, 4)])
            c_loop.add_path([(3, 4), (3, 3), (5, 3), (5, 4), (3, 4)])
            c_loop.add_path([(5, 4), (10, 4)])
            # Also try wiring RESET linearly (1 single path -> in-degree 2 only)
            c_loop_r = _empty_circuit(h)
            c_loop_r.edges = set(c_loop.edges)
            c_loop_r.add_path([(6, 1), (5, 1), (5, 3)])
            task_cands.extend([c_loop, c_loop_r])
        elif tid == "E1_3_mem12_reset":
            c_loop.add_path([(1, 4), (3, 4)])
            c_loop.add_path([(3, 4), (3, 1), (6, 1), (6, 4), (3, 4)])
            c_loop.add_path([(6, 4), (12, 4)])
            c_loop_r = _empty_circuit(h)
            c_loop_r.edges = set(c_loop.edges)
            c_loop_r.add_path([(7, 0), (6, 0), (6, 1)])
            task_cands.extend([c_loop, c_loop_r])
        else:
            # Generic 8-step memory loop anchored safely inside the board
            lx = min(max(ax + 1, 2), h.width - 5)
            ly = min(max(ay, 3), h.height - 2)
            c_loop.add_path(_manhattan_path((ax, ay), (lx, ly), horizontal_first=True))
            c_loop.add_path([(lx, ly), (lx, ly - 2), (lx + 2, ly - 2), (lx + 2, ly), (lx, ly)])
            c_loop.add_path(_manhattan_path((lx + 2, ly), (bx, by), horizontal_first=True))
            if _max_in_degree(c_loop) <= 2:
                task_cands.append(c_loop)

        for cand in task_cands:
            assert _max_in_degree(cand) <= 2, f"LinearCeiling candidate exceeded in-degree 2 on {tid}"
        candidates[tid] = task_cands
    return candidates


def build_destructive_reset_for_e3_2(judge: Noga01HraJudge) -> Circuit:
    """Negative control for E3_2: puts INHIBIT inside the loop (destroys memory during MUTE)."""
    h = judge.get_task_handle("E3_2_non_destructive_mute_mem8")
    c = _empty_circuit(h)
    c.add_path([(1, 5), (4, 5), (4, 4)])
    c.add_path([(4, 4), (4, 2), (6, 2), (6, 4), (4, 4)])  # 8-step loop
    c.add_path([(6, 4), (11, 4)])
    # MUTE=(7,1) connected as INHIBIT directly into loop corner (6,2) -> wipes loop!
    c.add_path([(7, 1), (6, 1), (6, 2)])
    c.add_path([(7, 1), (7, 2), (6, 2)])
    return c


def run_positive_and_negative_controls(judge: Noga01HraJudge) -> dict[str, Any]:
    # 1) Positive control: OracleWitness
    witnesses = build_all_witnesses()
    oracle_results: dict[str, dict[str, Any]] = {}
    p1_pass = 0
    p2_pass = 0
    for tid in ALL_TASK_IDS:
        v = judge.submit(tid, witnesses[tid])
        oracle_results[tid] = {
            "passed": v.passed,
            "public_passed": v.public_passed,
            "hidden_passed": v.hidden_passed,
            "matched_delta": v.matched_delta,
            "edge_count": len(witnesses[tid].edges),
        }
        if v.passed == 1:
            if v.phase == PHASE1_NAME:
                p1_pass += 1
            else:
                p2_pass += 1

    # 2) Negative control 1: EmptyCircuit
    empty_p1 = sum(judge.submit(tid, _empty_circuit(judge.get_task_handle(tid))).passed for tid in PHASE1_TASK_IDS)
    empty_p2 = sum(judge.submit(tid, _empty_circuit(judge.get_task_handle(tid))).passed for tid in PHASE2_TASK_IDS)

    # 3) Negative control 2: LinearCeiling (max in-degree <= 2 across all Phase II tasks)
    lin_cands = build_linear_ceiling_candidates(judge)
    lin_p2_details: dict[str, int] = {}
    lin_p2_passed = 0
    for tid, cands in lin_cands.items():
        best = max(judge.submit(tid, c).passed for c in cands)
        lin_p2_details[tid] = best
        lin_p2_passed += best

    # 4) Negative control 3: Destructive-in-loop reset tested on E3_2_non_destructive_mute_mem8
    fake_e3_2 = build_destructive_reset_for_e3_2(judge)
    fake_e3_2_verdict = judge.submit("E3_2_non_destructive_mute_mem8", fake_e3_2)

    return {
        "oracle_witness": {
            "phase1_passed": p1_pass,
            "phase1_total": len(PHASE1_TASK_IDS),
            "phase2_passed": p2_pass,
            "phase2_total": len(PHASE2_TASK_IDS),
            "tasks": oracle_results,
        },
        "empty_circuit": {
            "phase1_passed": empty_p1,
            "phase1_total": len(PHASE1_TASK_IDS),
            "phase2_passed": empty_p2,
            "phase2_total": len(PHASE2_TASK_IDS),
        },
        "linear_ceiling": {
            "phase2_passed": lin_p2_passed,
            "phase2_total": len(PHASE2_TASK_IDS),
            "per_task_best_passed": lin_p2_details,
        },
        "fake_destructive_e3_2": {
            "passed": fake_e3_2_verdict.passed,
            "bit_accuracy_hidden": fake_e3_2_verdict.bit_accuracy_hidden,
        },
    }


# ---------------------------------------------------------------------------
# S0 Noise Calibration: S0_RandomHillClimber (greedy over public bit_accuracy)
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


def _random_l_path_edges(
    rng: random.Random,
    u: Coord,
    v: Coord,
    width: int,
    height: int,
) -> list[tuple[Coord, Coord]]:
    """Build a short random Manhattan path between u and v (1-2 bends)."""
    if u == v:
        return []
    cx, cy = u
    tx, ty = v
    edges: list[tuple[Coord, Coord]] = []
    # Optional midpoint bend inside grid
    if rng.random() < 0.35:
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


def run_s0_random_hill_climber_on_task(
    handle: TaskHandle,
    sim: BudgetedSimulator,
    rng: random.Random,
) -> tuple[Circuit, dict[str, Any]]:
    """Baseline random edge/path greedy hill-climber optimizing public bit_accuracy."""
    all_edges = _all_possible_edges(handle.width, handle.height)
    port_coords = list(handle.inputs.values()) + list(handle.outputs.values())

    best_circuit = _empty_circuit(handle)
    best_passed = False
    best_acc = -1.0

    # Evaluate empty baseline first
    try:
        passed, acc, _ = sim.evaluate_public(best_circuit, early_stop=True)
        best_passed, best_acc = passed, acc
    except BudgetExceededError:
        return best_circuit, {"best_public_acc": 0.0, "public_passed": False, "sim_calls": sim.sim_calls}

    if best_passed:
        return best_circuit, {"best_public_acc": best_acc, "public_passed": True, "sim_calls": sim.sim_calls}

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

        # Periodic restart from scratch if stuck to explore diverse basins
        if stagnation >= 180:
            cand.edges.clear()
            stagnation = 0

        move = rng.random()
        if move < 0.45:
            # Toggle 1..3 random edges
            k = rng.randint(1, 3)
            for _ in range(k):
                e = rng.choice(all_edges)
                if e in cand.edges:
                    cand.edges.remove(e)
                else:
                    cand.edges.add(e)
        elif move < 0.78:
            # Add a random Manhattan path between two ports or random anchor cells
            u = rng.choice(port_coords) if rng.random() < 0.7 else (rng.randrange(handle.width), rng.randrange(handle.height))
            v = rng.choice(port_coords) if rng.random() < 0.7 else (rng.randrange(handle.width), rng.randrange(handle.height))
            for e in _random_l_path_edges(rng, u, v, handle.width, handle.height):
                cand.edges.add(e)
        elif move < 0.92 and cand.edges:
            # Prune 1..4 existing edges
            drop_k = min(len(cand.edges), rng.randint(1, 4))
            for e in rng.sample(list(cand.edges), k=drop_k):
                cand.edges.remove(e)
        else:
            # Add a small random rectangle loop (4..12 perimeter)
            rx = rng.randrange(max(1, handle.width - 3))
            ry = rng.randrange(max(1, handle.height - 3))
            rw = rng.randint(1, min(3, handle.width - 1 - rx))
            rh = rng.randint(1, min(3, handle.height - 1 - ry))
            loop_pts = [(rx, ry), (rx + rw, ry), (rx + rw, ry + rh), (rx, ry + rh), (rx, ry)]
            if rng.random() < 0.5:
                loop_pts.reverse()
            cand.add_path(loop_pts)

        try:
            passed, acc, _ = sim.evaluate_public(cand, early_stop=True)
        except BudgetExceededError:
            break

        if passed or acc > best_acc or (acc == best_acc and len(cand.edges) < len(best_circuit.edges)):
            best_circuit = cand
            best_passed = passed
            best_acc = acc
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


def run_full_s0_calibration(
    output_path: Path | None = None,
    seeds: tuple[int, ...] = CONFIRMATORY_SEEDS,
) -> dict[str, Any]:
    t_start = time.perf_counter()
    judge = Noga01HraJudge()
    controls = run_positive_and_negative_controls(judge)

    per_seed: list[dict[str, Any]] = []
    phase1_rates_pp: list[float] = []
    phase2_rates_pp: list[float] = []

    for seed in seeds:
        seed_t0 = time.perf_counter()
        rng = random.Random(seed)
        p1_passed = 0
        p2_passed = 0
        p1_calls = 0
        p2_calls = 0
        task_records: dict[str, Any] = {}

        for tid in ALL_TASK_IDS:
            handle = judge.get_task_handle(tid)
            sim = judge.make_budgeted_simulator(tid)
            task_rng = random.Random(rng.randrange(1 << 30))
            best_circuit, search_meta = run_s0_random_hill_climber_on_task(handle, sim, task_rng)
            verdict = judge.submit(tid, best_circuit, sim_calls_used=sim.sim_calls)

            task_records[tid] = {
                "phase": verdict.phase,
                "passed": verdict.passed,
                "public_passed": verdict.public_passed,
                "hidden_passed": verdict.hidden_passed,
                "bit_accuracy_hidden": verdict.bit_accuracy_hidden,
                "best_public_acc": search_meta["best_public_acc"],
                "sim_calls_used": sim.sim_calls,
                "edge_count": len(best_circuit.edges),
            }
            if verdict.phase == PHASE1_NAME:
                p1_passed += verdict.passed
                p1_calls += sim.sim_calls
            else:
                p2_passed += verdict.passed
                p2_calls += sim.sim_calls

        p1_pct = round(100.0 * p1_passed / len(PHASE1_TASK_IDS), 2)
        p2_pct = round(100.0 * p2_passed / len(PHASE2_TASK_IDS), 2)
        phase1_rates_pp.append(p1_pct)
        phase2_rates_pp.append(p2_pct)

        per_seed.append(
            {
                "seed": seed,
                "phase1_passed": p1_passed,
                "phase1_total": len(PHASE1_TASK_IDS),
                "phase1_pass_rate_pp": p1_pct,
                "phase2_passed": p2_passed,
                "phase2_total": len(PHASE2_TASK_IDS),
                "phase2_pass_rate_pp": p2_pct,
                "phase1_sim_calls": p1_calls,
                "phase2_sim_calls": p2_calls,
                "elapsed_seconds": round(time.perf_counter() - seed_t0, 3),
                "tasks": task_records,
            }
        )

    p1_mean = round(statistics.mean(phase1_rates_pp), 2)
    p2_mean = round(statistics.mean(phase2_rates_pp), 2)
    sd_cal = round(statistics.stdev(phase2_rates_pp), 4) if len(phase2_rates_pp) > 1 else 0.0
    if math.isnan(sd_cal):
        sd_cal = 0.0
    pass_margin_pp = max(25.0, round(2.0 * sd_cal, 2))

    artifact: dict[str, Any] = {
        "name": "Kalibracja S0 zamrożonego Sędziego NOGA_01_HRA",
        "provenance": "ARTEFAKT_EKSPERYMENTU",
        "contract": "docs/legs/PRE_01_HRA.md",
        "contract_version": "v1.0",
        "seeds": list(seeds),
        "environment": collect_env_info(REPO_ROOT),
        "controls": controls,
        "noise_calibration": {
            "method": "S0_RandomHillClimber",
            "phase1_mean_pass_rate_pp": p1_mean,
            "phase2_mean_pass_rate_pp": p2_mean,
            "sd_calibration_pp": sd_cal,
            "pass_margin_pp": pass_margin_pp,
            "formula": "max(25.0, round(2.0 * SD_calibration, 2))",
            "total_elapsed_seconds": round(time.perf_counter() - t_start, 3),
            "per_seed": per_seed,
        },
    }

    out_file = (
        output_path
        if output_path is not None
        else REPO_ROOT / "artifacts" / "s0_judge_calibration.json"
    )
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        json.dumps(artifact, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return artifact


def main() -> int:
    result = run_full_s0_calibration()
    ctrl = result["controls"]
    nc = result["noise_calibration"]
    print(
        f"OracleWitness: P1={ctrl['oracle_witness']['phase1_passed']}/{ctrl['oracle_witness']['phase1_total']}, "
        f"P2={ctrl['oracle_witness']['phase2_passed']}/{ctrl['oracle_witness']['phase2_total']}"
    )
    print(
        f"EmptyCircuit: P1={ctrl['empty_circuit']['phase1_passed']}/{ctrl['empty_circuit']['phase1_total']}, "
        f"P2={ctrl['empty_circuit']['phase2_passed']}/{ctrl['empty_circuit']['phase2_total']}"
    )
    print(
        f"LinearCeiling: P2={ctrl['linear_ceiling']['phase2_passed']}/{ctrl['linear_ceiling']['phase2_total']} | "
        f"FakeE3_2 passed={ctrl['fake_destructive_e3_2']['passed']}"
    )
    for row in nc["per_seed"]:
        print(
            f"  seed {row['seed']}: P1={row['phase1_passed']}/{row['phase1_total']} ({row['phase1_pass_rate_pp']:.2f}%), "
            f"P2={row['phase2_passed']}/{row['phase2_total']} ({row['phase2_pass_rate_pp']:.2f}%), "
            f"calls={row['phase1_sim_calls'] + row['phase2_sim_calls']}, t={row['elapsed_seconds']}s"
        )
    print(
        f"Summary: P2_mean={nc['phase2_mean_pass_rate_pp']:.2f}%, "
        f"SD_calibration={nc['sd_calibration_pp']:.4f} pp, "
        f"PASS_margin_pp={nc['pass_margin_pp']:.2f} pp"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
