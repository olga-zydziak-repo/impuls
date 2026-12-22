"""Experiment runner, generational evaluation (Gen0/Gen1/Gen2), baselines, ablations,
and viewer trace exporter for NOGA_02_RSI.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import math
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from inventor.rsi.adapter import RsiBoardAdapter  # noqa: E402
from inventor.rsi.engine import (  # noqa: E402
    RsiMethodConfig,
    RsiWorkshop,
    solve_task_with_workshop,
)
from judges.integrity import verify_frozen_judges  # noqa: E402
from judges.noga02_rsi_judge import (  # noqa: E402
    ALL_TASK_IDS,
    CONFIRMATORY_SEEDS_02,
    PHASE1_TASK_IDS,
    PHASE2_TASK_IDS,
    ROUND_IA_TASK_IDS,
    ROUND_IB_TASK_IDS,
    Noga02RsiJudge,
)
from scripts.env_info import collect_env_info  # noqa: E402
from sim.grid import Circuit  # noqa: E402

TASK_INDEX_MAP: dict[str, int] = {tid: idx for idx, tid in enumerate(ALL_TASK_IDS)}

METHOD_CONFIGS: dict[str, RsiMethodConfig] = {
    "B0_PrimitiveSearch": RsiMethodConfig(
        name="B0_PrimitiveSearch",
        use_compiled_motifs=False,
        use_raw_subgraphs=False,
        evolve_heuristics_and_prune=False,
    ),
    "B1_StaticBagSubgraphs": RsiMethodConfig(
        name="B1_StaticBagSubgraphs",
        use_compiled_motifs=False,
        use_raw_subgraphs=True,
        evolve_heuristics_and_prune=False,
    ),
    "Abl_NoMacroMinimization": RsiMethodConfig(
        name="Abl_NoMacroMinimization",
        use_compiled_motifs=False,
        use_raw_subgraphs=True,
        evolve_heuristics_and_prune=True,
    ),
    "Abl_NoHeuristicPruning": RsiMethodConfig(
        name="Abl_NoHeuristicPruning",
        use_compiled_motifs=True,
        use_raw_subgraphs=False,
        evolve_heuristics_and_prune=False,
    ),
    "Inventor_RSI_Gen1": RsiMethodConfig(
        name="Inventor_RSI_Gen1",
        use_compiled_motifs=True,
        use_raw_subgraphs=False,
        evolve_heuristics_and_prune=True,
    ),
    "Inventor_RSI_Gen2": RsiMethodConfig(
        name="Inventor_RSI_Gen2",
        use_compiled_motifs=True,
        use_raw_subgraphs=False,
        evolve_heuristics_and_prune=True,
    ),
}


def deterministic_task_rng(seed: int, task_id: str) -> random.Random:
    """Deterministic per-task RNG keyed strictly by (seed, task_index) for Gen0 == B0 parity."""
    idx = TASK_INDEX_MAP[task_id]
    mixed = ((seed * 1_000_003) ^ ((idx + 1) * 91_769) ^ 0x5A17) & 0xFFFFFFFF
    return random.Random(mixed)


def _evaluate_phase2_with_workshop(
    judge: Noga02RsiJudge,
    workshop: RsiWorkshop,
    seed: int,
    *,
    capture_circuits: bool = False,
) -> tuple[dict[str, Any], dict[str, tuple[Circuit, dict[str, Any]]]]:
    """Evaluate a frozen workshop snapshot on all 12 Phase II tasks without mutating it."""
    ws_eval = workshop.clone()
    passed_count = 0
    total_calls = 0
    passed_calls = 0
    tasks_out: dict[str, Any] = {}
    captured: dict[str, tuple[Circuit, dict[str, Any]]] = {}

    for tid in PHASE2_TASK_IDS:
        handle = judge.get_task_handle(tid)
        sim = judge.make_budgeted_simulator(tid)
        adapter = RsiBoardAdapter(handle, sim)
        task_rng = deterministic_task_rng(seed, tid)

        circuit, meta = solve_task_with_workshop(
            adapter,
            ws_eval,
            task_rng,
            is_phase1=False,
            round_gen=ws_eval.generation,
            record_registry=False,
        )
        verdict = judge.submit(tid, circuit, sim_calls_used=sim.sim_calls)
        passed_count += verdict.passed
        total_calls += sim.sim_calls
        if verdict.passed == 1:
            passed_calls += sim.sim_calls

        v_dict = asdict(verdict)
        rec = {
            **v_dict,
            "best_public_acc": meta["best_public_acc"],
            "sim_calls_used": sim.sim_calls,
            "edge_count": len(circuit.edges),
        }
        tasks_out[tid] = rec
        if capture_circuits:
            captured[tid] = (circuit, rec)

    pass_rate_pp = round(100.0 * passed_count / len(PHASE2_TASK_IDS), 2)
    calls_per_pass = round(passed_calls / passed_count, 2) if passed_count > 0 else None
    summary = {
        "phase2_passed": passed_count,
        "phase2_total": len(PHASE2_TASK_IDS),
        "phase2_pass_rate_pp": pass_rate_pp,
        "phase2_sim_calls": total_calls,
        "calls_per_passed_task": calls_per_pass,
        "tasks": tasks_out,
    }
    return summary, captured


def _run_phase1_round(
    judge: Noga02RsiJudge,
    workshop: RsiWorkshop,
    task_ids: tuple[str, ...],
    seed: int,
    round_gen: int,
) -> dict[str, Any]:
    passed_count = 0
    total_calls = 0
    compile_calls = 0
    tasks_out: dict[str, Any] = {}

    for tid in task_ids:
        handle = judge.get_task_handle(tid)
        sim = judge.make_budgeted_simulator(tid)
        adapter = RsiBoardAdapter(handle, sim)
        task_rng = deterministic_task_rng(seed, tid)

        circuit, meta = solve_task_with_workshop(
            adapter,
            workshop,
            task_rng,
            is_phase1=True,
            round_gen=round_gen,
            record_registry=True,
        )
        verdict = judge.submit(tid, circuit, sim_calls_used=sim.sim_calls)
        passed_count += verdict.passed
        total_calls += sim.sim_calls
        compile_calls += meta["compile_calls"]
        v_dict = asdict(verdict)
        tasks_out[tid] = {
            **v_dict,
            "sim_calls_used": sim.sim_calls,
            "compile_calls": meta["compile_calls"],
            "edge_count": len(circuit.edges),
            "compiled_motifs_added": meta["compiled_motifs_added"],
        }

    meta_rng = random.Random((seed * 7919) ^ (round_gen * 104729))
    evolve_report = workshop.evolve_after_round(round_gen, meta_rng)

    return {
        "passed": passed_count,
        "total": len(task_ids),
        "pass_rate_pp": round(100.0 * passed_count / len(task_ids), 2),
        "sim_calls": total_calls,
        "compile_calls": compile_calls,
        "evolve_report": evolve_report,
        "tasks": tasks_out,
    }


def run_seed_suite(
    seed: int,
    *,
    judge: Noga02RsiJudge | None = None,
    capture_gen2_circuits: bool = False,
) -> tuple[dict[str, Any], dict[str, tuple[Circuit, dict[str, Any]]], RsiWorkshop]:
    """Run all 6 methods (B0/Gen0, B1, Abl_NoMacro, Abl_NoHeur, Gen1, Gen2) on one seed."""
    j = judge if judge is not None else Noga02RsiJudge()
    seed_t0 = time.perf_counter()
    results: dict[str, Any] = {}

    # 1) B0_PrimitiveSearch (identical to Gen0 before Phase I)
    t0 = time.perf_counter()
    ws_b0 = RsiWorkshop(config=METHOD_CONFIGS["B0_PrimitiveSearch"])
    b0_p2, _ = _evaluate_phase2_with_workshop(j, ws_b0, seed)
    results["B0_PrimitiveSearch"] = {
        **b0_p2,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "workshop": ws_b0.summary_dict(),
    }

    # 2) B1_StaticBagSubgraphs
    t0 = time.perf_counter()
    ws_b1 = RsiWorkshop(config=METHOD_CONFIGS["B1_StaticBagSubgraphs"])
    b1_ia = _run_phase1_round(j, ws_b1, ROUND_IA_TASK_IDS, seed, round_gen=1)
    b1_ib = _run_phase1_round(j, ws_b1, ROUND_IB_TASK_IDS, seed, round_gen=2)
    b1_p2, _ = _evaluate_phase2_with_workshop(j, ws_b1, seed)
    results["B1_StaticBagSubgraphs"] = {
        **b1_p2,
        "round_ia": b1_ia,
        "round_ib": b1_ib,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "workshop": ws_b1.summary_dict(),
    }

    # 3) Abl_NoMacroMinimization
    t0 = time.perf_counter()
    ws_nomac = RsiWorkshop(config=METHOD_CONFIGS["Abl_NoMacroMinimization"])
    nomac_ia = _run_phase1_round(j, ws_nomac, ROUND_IA_TASK_IDS, seed, round_gen=1)
    nomac_ib = _run_phase1_round(j, ws_nomac, ROUND_IB_TASK_IDS, seed, round_gen=2)
    nomac_p2, _ = _evaluate_phase2_with_workshop(j, ws_nomac, seed)
    results["Abl_NoMacroMinimization"] = {
        **nomac_p2,
        "round_ia": nomac_ia,
        "round_ib": nomac_ib,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "workshop": ws_nomac.summary_dict(),
    }

    # 4) Abl_NoHeuristicPruning
    t0 = time.perf_counter()
    ws_noheur = RsiWorkshop(config=METHOD_CONFIGS["Abl_NoHeuristicPruning"])
    noheur_ia = _run_phase1_round(j, ws_noheur, ROUND_IA_TASK_IDS, seed, round_gen=1)
    noheur_ib = _run_phase1_round(j, ws_noheur, ROUND_IB_TASK_IDS, seed, round_gen=2)
    noheur_p2, _ = _evaluate_phase2_with_workshop(j, ws_noheur, seed)
    results["Abl_NoHeuristicPruning"] = {
        **noheur_p2,
        "round_ia": noheur_ia,
        "round_ib": noheur_ib,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "workshop": ws_noheur.summary_dict(),
    }

    # 5) Inventor_RSI_Gen1 (frozen after ROUND_IA) & 6) Inventor_RSI_Gen2 (after ROUND_IA + ROUND_IB)
    t0 = time.perf_counter()
    ws_rsi = RsiWorkshop(config=METHOD_CONFIGS["Inventor_RSI_Gen2"])
    rsi_ia = _run_phase1_round(j, ws_rsi, ROUND_IA_TASK_IDS, seed, round_gen=1)
    ws_gen1_snapshot = ws_rsi.clone(new_config=METHOD_CONFIGS["Inventor_RSI_Gen1"])
    t_g1 = time.perf_counter()
    gen1_p2, _ = _evaluate_phase2_with_workshop(j, ws_gen1_snapshot, seed)
    results["Inventor_RSI_Gen1"] = {
        **gen1_p2,
        "round_ia": rsi_ia,
        "elapsed_seconds": round(time.perf_counter() - t_g1, 3),
        "workshop": ws_gen1_snapshot.summary_dict(),
    }

    t_g2 = time.perf_counter()
    rsi_ib = _run_phase1_round(j, ws_rsi, ROUND_IB_TASK_IDS, seed, round_gen=2)
    gen2_p2, gen2_circuits = _evaluate_phase2_with_workshop(
        j, ws_rsi, seed, capture_circuits=capture_gen2_circuits
    )
    results["Inventor_RSI_Gen2"] = {
        **gen2_p2,
        "round_ia": rsi_ia,
        "round_ib": rsi_ib,
        "elapsed_seconds": round(time.perf_counter() - t_g2, 3),
        "total_rsi_elapsed_seconds": round(time.perf_counter() - t0, 3),
        "workshop": ws_rsi.summary_dict(),
    }

    return (
        {
            "seed": seed,
            "elapsed_seconds": round(time.perf_counter() - seed_t0, 3),
            "methods": results,
        },
        gen2_circuits,
        ws_rsi,
    )


def _mean(vals: list[float]) -> float:
    return round(statistics.mean(vals), 2) if vals else 0.0


def _stdev(vals: list[float]) -> float:
    if len(vals) <= 1:
        return 0.0
    sd = statistics.stdev(vals)
    return 0.0 if math.isnan(sd) else round(sd, 4)


def compute_contract_verdict(
    per_seed_records: list[dict[str, Any]],
    sd_calibration_02_pp: float = 6.9730,
) -> dict[str, Any]:
    """Mechanically evaluate the 3 PASS / DEATH conditions of docs/legs/PRE_02_RSI.md (v1.0)."""
    method_names = (
        "B0_PrimitiveSearch",
        "B1_StaticBagSubgraphs",
        "Abl_NoMacroMinimization",
        "Abl_NoHeuristicPruning",
        "Inventor_RSI_Gen1",
        "Inventor_RSI_Gen2",
    )
    agg: dict[str, dict[str, Any]] = {}
    for m in method_names:
        rates = [float(r["methods"][m]["phase2_pass_rate_pp"]) for r in per_seed_records]
        calls = [int(r["methods"][m]["phase2_sim_calls"]) for r in per_seed_records]
        passed_tot = sum(int(r["methods"][m]["phase2_passed"]) for r in per_seed_records)
        passed_calls_list = [
            float(r["methods"][m]["calls_per_passed_task"])
            for r in per_seed_records
            if r["methods"][m]["calls_per_passed_task"] is not None
        ]
        # True weighted calls per passed task across all 5 seeds
        weighted_passed_calls = 0
        for r in per_seed_records:
            for tinfo in r["methods"][m]["tasks"].values():
                if tinfo["passed"] == 1:
                    weighted_passed_calls += int(tinfo["sim_calls_used"])
        calls_per_passed = round(weighted_passed_calls / passed_tot, 2) if passed_tot > 0 else None
        agg[m] = {
            "mean_phase2_pp": _mean(rates),
            "sd_phase2_pp": _stdev(rates),
            "per_seed_pp": rates,
            "mean_phase2_sim_calls": round(statistics.mean(calls), 1),
            "total_passed_across_seeds": passed_tot,
            "total_possible_across_seeds": 12 * len(per_seed_records),
            "mean_calls_per_passed_task": calls_per_passed,
            "per_seed_calls_per_passed_mean": _mean(passed_calls_list) if passed_calls_list else None,
        }

    gen0_rates = agg["B0_PrimitiveSearch"]["per_seed_pp"]
    b1_rates = agg["B1_StaticBagSubgraphs"]["per_seed_pp"]
    gen1_rates = agg["Inventor_RSI_Gen1"]["per_seed_pp"]
    gen2_rates = agg["Inventor_RSI_Gen2"]["per_seed_pp"]

    diff_vs_b0 = [round(g2 - b0, 2) for g2, b0 in zip(gen2_rates, gen0_rates)]
    diff_vs_b1 = [round(g2 - b1, 2) for g2, b1 in zip(gen2_rates, b1_rates)]

    mean_diff_b0 = _mean(diff_vs_b0)
    sd_diff_b0 = _stdev(diff_vs_b0)
    mean_diff_b1 = _mean(diff_vs_b1)
    sd_diff_b1 = _stdev(diff_vs_b1)

    req_margin_b0 = max(25.0, round(2.0 * sd_calibration_02_pp, 2))
    req_margin_b1 = max(16.67, round(2.0 * sd_diff_b1, 2))

    cond_a = mean_diff_b0 >= req_margin_b0
    cond_b = mean_diff_b1 >= req_margin_b1

    gen0_mean = agg["B0_PrimitiveSearch"]["mean_phase2_pp"]
    gen1_mean = agg["Inventor_RSI_Gen1"]["mean_phase2_pp"]
    gen2_mean = agg["Inventor_RSI_Gen2"]["mean_phase2_pp"]
    b0_cpp = agg["B0_PrimitiveSearch"]["mean_calls_per_passed_task"]
    g2_cpp = agg["Inventor_RSI_Gen2"]["mean_calls_per_passed_task"]
    calls_improved = (g2_cpp is not None) and (b0_cpp is None or g2_cpp < b0_cpp)
    cond_c = (gen2_mean > gen1_mean > gen0_mean) and calls_improved

    degradation = (gen2_mean < agg["B1_StaticBagSubgraphs"]["mean_phase2_pp"]) or (
        gen2_mean < gen1_mean
    )

    if cond_a and cond_b and cond_c:
        verdict = "PASS"
    elif mean_diff_b1 < 8.33 or mean_diff_b0 < 12.5:
        verdict = "ŚMIERĆ"
    else:
        verdict = "NIEROZSTRZYGNIĘTE"

    return {
        "mechanical_verdict": verdict,
        "degradation_detected": degradation,
        "conditions": {
            "cond_a_vs_B0": {
                "passed": cond_a,
                "measured_diff_pp": mean_diff_b0,
                "required_margin_pp": req_margin_b0,
                "paired_diffs_pp": diff_vs_b0,
                "sd_paired_diff_pp": sd_diff_b0,
            },
            "cond_b_vs_B1": {
                "passed": cond_b,
                "measured_diff_pp": mean_diff_b1,
                "required_margin_pp": req_margin_b1,
                "paired_diffs_pp": diff_vs_b1,
                "sd_paired_diff_pp": sd_diff_b1,
            },
            "cond_c_curve_and_efficiency": {
                "passed": cond_c,
                "gen0_mean_pp": gen0_mean,
                "gen1_mean_pp": gen1_mean,
                "gen2_mean_pp": gen2_mean,
                "strict_gen_order": (gen2_mean > gen1_mean > gen0_mean),
                "b0_calls_per_passed": b0_cpp,
                "gen2_calls_per_passed": g2_cpp,
                "calls_decreased_vs_b0": calls_improved,
            },
        },
        "summary_by_method": agg,
    }


def export_viewer_traces(
    judge: Noga02RsiJudge,
    seed: int,
    gen2_circuits: dict[str, tuple[Circuit, dict[str, Any]]],
    workshop: RsiWorkshop,
    out_dir: Path,
) -> list[str]:
    """Export compact (<25 KB) viewer JSON traces for up to 4 passed tasks + >=1 honest FAIL trace."""
    out_dir.mkdir(parents=True, exist_ok=True)
    exported: list[str] = []

    # Build discovered_bricks cards from compiled Gen1/Gen2 motifs
    bricks: list[dict[str, Any]] = []
    for m in list(workshop.compiled_motifs.values())[:6]:
        st = workshop.registry.stats.get(m.motif_id)
        status_note = "przycięty" if (st and st.pruned) else "aktywny"
        bricks.append(
            {
                "id": m.motif_id,
                "title": f"Makro Gen{m.generation} ({m.motif_class}, {len(m.in_pins)}→{len(m.out_pins)} piny)",
                "origin": f"Kompilacja RSI Fazy I (Pokolenie {m.generation}, {status_note})",
                "rule_human": (
                    f"Zminimalizowany przyczynowo podgraf {m.width}×{m.height} ({len(m.edges)} krawędzi, "
                    f"offsety synch. {list(m.sync_offsets)}, cykl={m.cycle_len}, węzeł>=3={m.has_hub})."
                ),
            }
        )

    def _build_readout_windows(
        tid: str,
        matched_delta: dict[str, int] | None,
        steps: int,
        is_fail: bool,
    ) -> list[dict[str, Any]]:
        win_len = 8 if ("mem8" in tid or "latch8" in tid) else 12
        if not is_fail and isinstance(matched_delta, dict) and matched_delta:
            start_delta = min(int(v) for v in matched_delta.values())
        else:
            start_delta = 12
        windows: list[dict[str, Any]] = []
        for lap in range(3):
            start = start_delta + lap * win_len
            end = start + win_len - 1
            if end >= steps:
                break
            windows.append({"label": f"Okrążenie {lap + 1}", "start": start, "end": end})
        return windows

    def _build_trace_payload(tid: str, circuit: Circuit, rec: dict[str, Any], is_fail: bool) -> dict[str, Any]:
        handle = judge.get_task_handle(tid)
        # Pick the most informative public input (first case with non-zero activity across ports)
        case_idx = 0
        for idx_c, c_inp in enumerate(handle.public_inputs):
            if sum(sum(v) for v in c_inp.values()) > 0:
                case_idx = idx_c
                break
        inp = {k: list(v) for k, v in handle.public_inputs[case_idx].items()}
        edges_nodes = sorted({p for e in circuit.edges for p in e})
        if edges_nodes:
            xs = [p[0] for p in edges_nodes]
            ys = [p[1] for p in edges_nodes]
            zones = [
                {
                    "id": f"zone_core_{tid}",
                    "label": "Aktywny podgraf kandydata RSI (Gen2)",
                    "x1": min(xs),
                    "y1": min(ys),
                    "x2": max(xs),
                    "y2": max(ys),
                    "color": "cyan" if not is_fail else "amber",
                }
            ]
        else:
            zones = []

        # Highlight hub cells (>=3 incoming) as violet zone if present
        deg: dict[tuple[int, int], int] = {}
        for _, v in circuit.edges:
            deg[v] = deg.get(v, 0) + 1
        hubs = [v for v, d in deg.items() if d >= 3]
        if hubs:
            hx = [p[0] for p in hubs]
            hy = [p[1] for p in hubs]
            zones.append(
                {
                    "id": f"zone_hub_{tid}",
                    "label": "Węzeł nieliniowy (stopień wej. >= 3)",
                    "x1": max(0, min(hx) - 1),
                    "y1": max(0, min(hy) - 1),
                    "x2": min(circuit.width - 1, max(hx) + 1),
                    "y2": min(circuit.height - 1, max(hy) + 1),
                    "color": "violet",
                }
            )

        status_txt = "ZALICZONE (1/1)" if rec["passed"] == 1 else "NIEZALICZONE (0/1)"
        acc_val = float(rec.get("best_public_acc", 0.0))
        story = (
            f"Zadanie {tid} ({circuit.width}×{circuit.height}, rodzina {rec['family']}). "
            f"Agent Inventor_RSI (Gen2, ziarno {seed}) zużył {rec['sim_calls_used']} z {handle.max_sim_calls} "
            f"wywołań symulatora i uzyskał werdykt Sędziego: {status_txt} "
            f"(dokładność jawna: {acc_val:.4f})."
        )
        if is_fail:
            story += (
                " Uczciwy ślad porażki: budżet wyczerpany przed pełnym dopasowaniem "
                "wszystkich prób jawnych i ukrytych."
            )

        readout_windows = _build_readout_windows(
            tid, rec.get("matched_delta"), handle.steps, is_fail
        )

        return {
            "name": f"Inventor_RSI Gen2 (seed {seed}) — {tid}" + (" [FAIL]" if is_fail else ""),
            "provenance": "ARTEFAKT_EKSPERYMENTU",
            "provenance_note": (
                f"Wynik biegu konfirmacyjnego S1 NOGA_02_RSI (seed {seed}): "
                f"passed={rec['passed']}, sim_calls={rec['sim_calls_used']}/{handle.max_sim_calls}, "
                f"matched_delta={rec['matched_delta']}."
            ),
            "story": story,
            "circuit": circuit.to_dict(),
            "steps": handle.steps,
            "inputs": inp,
            "zones": zones,
            "readout_windows": readout_windows,
            "discovered_bricks": bricks,
            "attempt_info": {
                "attempt": rec["sim_calls_used"],
                "total": handle.max_sim_calls,
            },
        }

    # Prefer interesting passed tasks across families R1/R2/R3
    preferred_pass = [
        "R1_4_half_adder",
        "R1_2_mux_2to1",
        "R3_1_dual_loop_6_8_mute",
        "R3_2_serial_lock_101",
        "R3_3_pulse_width_2_filter",
        "R1_1_demux_1to2",
        "R1_3_gated_xor",
        "R2_4_masked_mem8_with_reset",
        "R3_4_switched_mem8_demux",
        "R2_3_non_destructive_mute_mem6",
        "R2_1_mem8_reset_shifted",
        "R2_2_sr_oscillator_latch8",
    ]
    passed_chosen: list[str] = [
        tid for tid in preferred_pass if tid in gen2_circuits and gen2_circuits[tid][1]["passed"] == 1
    ][:4]
    failed_tids: list[str] = [
        tid for tid in PHASE2_TASK_IDS if tid in gen2_circuits and gen2_circuits[tid][1]["passed"] == 0
    ]

    def _write_compact_trace(out_path: Path, payload: dict[str, Any]) -> None:
        txt = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        if len(txt.encode("utf-8")) > 24_000:
            txt = json.dumps(payload, separators=(",", ":"), ensure_ascii=False) + "\n"
        out_path.write_text(txt, encoding="utf-8", newline="\n")

    for tid in passed_chosen:
        short = "_".join(tid.split("_")[:2])
        circuit, rec = gen2_circuits[tid]
        payload = _build_trace_payload(tid, circuit, rec, is_fail=False)
        out_path = out_dir / f"trace_s1_noga02_seed{seed}_{short}.json"
        _write_compact_trace(out_path, payload)
        exported.append(out_path.relative_to(REPO_ROOT).as_posix())

    if failed_tids:
        fail_tid = failed_tids[0]
        short = "_".join(fail_tid.split("_")[:2])
        circuit, rec = gen2_circuits[fail_tid]
        payload = _build_trace_payload(fail_tid, circuit, rec, is_fail=True)
        out_path = out_dir / f"trace_s1_noga02_seed{seed}_FAIL_{short}.json"
        _write_compact_trace(out_path, payload)
        exported.append(out_path.relative_to(REPO_ROOT).as_posix())

    return exported


def run_experiment(
    seeds: list[int],
    *,
    output_path: Path | None = None,
    export_traces_for_seed: int | None = None,
) -> dict[str, Any]:
    ok_manifest, manifest_errors = verify_frozen_judges(REPO_ROOT)
    if not ok_manifest:
        raise RuntimeError(f"Frozen judges integrity check FAILED: {manifest_errors}")

    t_start = time.perf_counter()
    judge = Noga02RsiJudge()
    per_seed: list[dict[str, Any]] = []
    exported_traces: list[str] = []

    for seed in seeds:
        capture = export_traces_for_seed is not None and seed == export_traces_for_seed
        rec, gen2_circuits, ws_gen2 = run_seed_suite(
            seed, judge=judge, capture_gen2_circuits=capture
        )
        per_seed.append(rec)
        ms = rec["methods"]
        print(
            f"[seed {seed}] "
            f"B0={ms['B0_PrimitiveSearch']['phase2_pass_rate_pp']:.2f}% | "
            f"B1={ms['B1_StaticBagSubgraphs']['phase2_pass_rate_pp']:.2f}% | "
            f"NoMac={ms['Abl_NoMacroMinimization']['phase2_pass_rate_pp']:.2f}% | "
            f"NoHeur={ms['Abl_NoHeuristicPruning']['phase2_pass_rate_pp']:.2f}% | "
            f"Gen1={ms['Inventor_RSI_Gen1']['phase2_pass_rate_pp']:.2f}% | "
            f"Gen2={ms['Inventor_RSI_Gen2']['phase2_pass_rate_pp']:.2f}% "
            f"({rec['elapsed_seconds']}s)",
            flush=True,
        )
        if capture:
            exported_traces = export_viewer_traces(
                judge, seed, gen2_circuits, ws_gen2, REPO_ROOT / "artifacts"
            )

    verdict_block = compute_contract_verdict(per_seed)
    payload: dict[str, Any] = {
        "name": "Wyniki eksperymentu S1 dla NOGA_02_RSI",
        "provenance": "ARTEFAKT_EKSPERYMENTU",
        "contract": "docs/legs/PRE_02_RSI.md",
        "contract_version": "v1.0",
        "seeds": list(seeds),
        "frozen_judges_verified": ok_manifest,
        "environment": collect_env_info(REPO_ROOT),
        "total_elapsed_seconds": round(time.perf_counter() - t_start, 3),
        "exported_traces": exported_traces,
        "verdict": verdict_block,
        "per_seed": per_seed,
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run NOGA_02_RSI S1 experiments.")
    parser.add_argument("--seeds", type=int, nargs="+", default=[11, 17])
    parser.add_argument("--output", type=str, default="")
    parser.add_argument("--export-traces-seed", type=int, default=None)
    args = parser.parse_args(argv)

    out_path = Path(args.output) if args.output else None
    result = run_experiment(
        args.seeds,
        output_path=out_path,
        export_traces_for_seed=args.export_traces_seed,
    )
    v = result["verdict"]
    print(f"\nMechanical verdict: {v['mechanical_verdict']} (elapsed={result['total_elapsed_seconds']}s)")
    for m, stats in v["summary_by_method"].items():
        print(
            f"  {m:26s}: mean={stats['mean_phase2_pp']:6.2f}% (SD={stats['sd_phase2_pp']:6.4f} pp) "
            f"| calls/pass={stats['mean_calls_per_passed_task']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
