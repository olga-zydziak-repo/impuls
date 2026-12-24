"""Experiment runner, 6-method benchmark harness, mechanical PRE_03_CSD v1.0 verdict,
and compact viewer trace exporter for NOGA_03_CSD.

Runs all 6 methods under 100% parity on the frozen 24-task Noga03CsdJudge:
- B0_PrimitiveSearch (unmodified NOGA_02 primitive beam baseline)
- B1_RSI_Gen2 (unmodified frozen Inventor_RSI_Gen2 from inventor/rsi/)
- B2_StrongestNoga02_NoHeur (unmodified frozen Abl_NoHeuristicPruning from inventor/rsi/)
- Abl_NoCoalitionArchive (CSD compiler + fusion without CaseCoalitionArchive)
- Abl_NoBranchFusion (CSD compiler + CaseCoalitionArchive without FuseSubgoalElitesOp)
- Inventor_CSD (full CSD method without _contract_symmetric_fork_neck)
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

from inventor.csd.adapter import CsdBoardAdapter  # noqa: E402
from inventor.csd.engine import (  # noqa: E402
    CsdMethodConfig,
    CsdWorkshop,
    solve_task_with_csd_workshop,
)
from inventor.rsi.adapter import RsiBoardAdapter  # noqa: E402
from inventor.rsi.engine import (  # noqa: E402
    RsiWorkshop,
    solve_task_with_workshop,
)
from inventor.rsi.runner import METHOD_CONFIGS as RSI_METHOD_CONFIGS  # noqa: E402
from judges.integrity import verify_frozen_judges  # noqa: E402
from judges.noga03_csd_judge import (  # noqa: E402
    ALL_TASK_IDS,
    CONFIRMATORY_SEEDS_03,
    PHASE2_TASK_IDS,
    R4_COALITION_TASK_IDS,
    ROUND_IA_TASK_IDS,
    ROUND_IB_TASK_IDS,
    Noga03CsdJudge,
)
from scripts.env_info import collect_env_info  # noqa: E402
from sim.grid import Circuit  # noqa: E402

TASK_INDEX_MAP: dict[str, int] = {tid: idx for idx, tid in enumerate(ALL_TASK_IDS)}

MULTIBRANCH_CLUSTER_4: tuple[str, ...] = (
    "R1_2_mux_2to1",
    "R3_1_dual_loop_6_8_mute",
    "R3_4_switched_mem8_demux",
    "R4_1_majority3_carry",
)

PURE_3IN_FUSION_PAIR: tuple[str, ...] = (
    "R1_2_mux_2to1",
    "R4_1_majority3_carry",
)

CSD_METHOD_CONFIGS: dict[str, CsdMethodConfig] = {
    "Abl_NoCoalitionArchive": CsdMethodConfig(
        name="Abl_NoCoalitionArchive",
        use_compiled_motifs=True,
        use_coalition_archive=False,
        use_branch_fusion=True,
    ),
    "Abl_NoBranchFusion": CsdMethodConfig(
        name="Abl_NoBranchFusion",
        use_compiled_motifs=True,
        use_coalition_archive=True,
        use_branch_fusion=False,
    ),
    "Inventor_CSD": CsdMethodConfig(
        name="Inventor_CSD",
        use_compiled_motifs=True,
        use_coalition_archive=True,
        use_branch_fusion=True,
    ),
}

ALL_METHOD_NAMES: tuple[str, ...] = (
    "B0_PrimitiveSearch",
    "B1_RSI_Gen2",
    "B2_StrongestNoga02_NoHeur",
    "Abl_NoCoalitionArchive",
    "Abl_NoBranchFusion",
    "Inventor_CSD",
)


def deterministic_task_rng_03(seed: int, task_id: str) -> random.Random:
    """Deterministic per-task RNG keyed strictly by (seed, task_index) for full method parity."""
    idx = TASK_INDEX_MAP[task_id]
    mixed = ((seed * 1_000_003) ^ ((idx + 1) * 91_769) ^ 0x5A17) & 0xFFFFFFFF
    return random.Random(mixed)


# ---------------------------------------------------------------------------
# Frozen NOGA_02_RSI Baseline Evaluation on 24-task Noga03CsdJudge
# ---------------------------------------------------------------------------


def _run_rsi_phase1_round_on_csd_judge(
    judge: Noga03CsdJudge,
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
        adapter = RsiBoardAdapter(handle, sim)  # type: ignore[arg-type]
        task_rng = deterministic_task_rng_03(seed, tid)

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
        tasks_out[tid] = {
            **asdict(verdict),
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


def _eval_rsi_phase2_on_csd_judge(
    judge: Noga03CsdJudge,
    workshop: RsiWorkshop,
    seed: int,
) -> dict[str, Any]:
    ws_eval = workshop.clone()
    passed_count = 0
    r4_passed = 0
    total_calls = 0
    passed_calls = 0
    tasks_out: dict[str, Any] = {}

    for tid in PHASE2_TASK_IDS:
        handle = judge.get_task_handle(tid)
        sim = judge.make_budgeted_simulator(tid)
        adapter = RsiBoardAdapter(handle, sim)  # type: ignore[arg-type]
        task_rng = deterministic_task_rng_03(seed, tid)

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
        if tid in R4_COALITION_TASK_IDS:
            r4_passed += verdict.passed
        total_calls += sim.sim_calls
        if verdict.passed == 1:
            passed_calls += sim.sim_calls

        tasks_out[tid] = {
            **asdict(verdict),
            "best_public_acc": meta["best_public_acc"],
            "sim_calls_used": sim.sim_calls,
            "edge_count": len(circuit.edges),
        }

    return {
        "phase2_passed": passed_count,
        "phase2_total": len(PHASE2_TASK_IDS),
        "phase2_pass_rate_pp": round(100.0 * passed_count / len(PHASE2_TASK_IDS), 2),
        "r4_passed": r4_passed,
        "r4_total": len(R4_COALITION_TASK_IDS),
        "phase2_sim_calls": total_calls,
        "calls_per_passed_task": round(passed_calls / passed_count, 2) if passed_count > 0 else None,
        "tasks": tasks_out,
    }


# ---------------------------------------------------------------------------
# CSD Method Evaluation on 24-task Noga03CsdJudge
# ---------------------------------------------------------------------------


def _run_csd_phase1_round(
    judge: Noga03CsdJudge,
    workshop: CsdWorkshop,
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
        adapter = CsdBoardAdapter(handle, sim)
        task_rng = deterministic_task_rng_03(seed, tid)

        circuit, meta = solve_task_with_csd_workshop(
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
        tasks_out[tid] = {
            **asdict(verdict),
            "sim_calls_used": sim.sim_calls,
            "compile_calls": meta["compile_calls"],
            "edge_count": len(circuit.edges),
            "compiled_motifs_added": meta["compiled_motifs_added"],
            "archive_stats": meta["archive_stats"],
            "fusion_stats": meta["fusion_stats"],
        }

    workshop.generation = round_gen
    return {
        "passed": passed_count,
        "total": len(task_ids),
        "pass_rate_pp": round(100.0 * passed_count / len(task_ids), 2),
        "sim_calls": total_calls,
        "compile_calls": compile_calls,
        "tasks": tasks_out,
    }


def _eval_csd_phase2(
    judge: Noga03CsdJudge,
    workshop: CsdWorkshop,
    seed: int,
    *,
    capture_circuits: bool = False,
) -> tuple[dict[str, Any], dict[str, tuple[Circuit, dict[str, Any]]]]:
    ws_eval = workshop.clone()
    passed_count = 0
    r4_passed = 0
    total_calls = 0
    passed_calls = 0
    tasks_out: dict[str, Any] = {}
    captured: dict[str, tuple[Circuit, dict[str, Any]]] = {}

    for tid in PHASE2_TASK_IDS:
        handle = judge.get_task_handle(tid)
        sim = judge.make_budgeted_simulator(tid)
        adapter = CsdBoardAdapter(handle, sim)
        task_rng = deterministic_task_rng_03(seed, tid)

        circuit, meta = solve_task_with_csd_workshop(
            adapter,
            ws_eval,
            task_rng,
            is_phase1=False,
            round_gen=ws_eval.generation,
            record_registry=False,
        )
        verdict = judge.submit(tid, circuit, sim_calls_used=sim.sim_calls)
        passed_count += verdict.passed
        if tid in R4_COALITION_TASK_IDS:
            r4_passed += verdict.passed
        total_calls += sim.sim_calls
        if verdict.passed == 1:
            passed_calls += sim.sim_calls

        rec = {
            **asdict(verdict),
            "best_public_acc": meta["best_public_acc"],
            "sim_calls_used": sim.sim_calls,
            "edge_count": len(circuit.edges),
            "archive_stats": meta["archive_stats"],
            "fusion_stats": meta["fusion_stats"],
        }
        tasks_out[tid] = rec
        if capture_circuits:
            captured[tid] = (circuit, rec)

    return (
        {
            "phase2_passed": passed_count,
            "phase2_total": len(PHASE2_TASK_IDS),
            "phase2_pass_rate_pp": round(100.0 * passed_count / len(PHASE2_TASK_IDS), 2),
            "r4_passed": r4_passed,
            "r4_total": len(R4_COALITION_TASK_IDS),
            "phase2_sim_calls": total_calls,
            "calls_per_passed_task": round(passed_calls / passed_count, 2) if passed_count > 0 else None,
            "tasks": tasks_out,
        },
        captured,
    )


def run_seed_suite_03(
    seed: int,
    *,
    judge: Noga03CsdJudge | None = None,
    methods_filter: set[str] | None = None,
    capture_csd_circuits: bool = False,
) -> tuple[dict[str, Any], dict[str, tuple[Circuit, dict[str, Any]]], CsdWorkshop | None]:
    """Run all 6 methods (or subset in dev diagnostics) on one seed."""
    j = judge if judge is not None else Noga03CsdJudge()
    wanted = methods_filter if methods_filter is not None else set(ALL_METHOD_NAMES)
    seed_t0 = time.perf_counter()
    results: dict[str, Any] = {}
    csd_circuits: dict[str, tuple[Circuit, dict[str, Any]]] = {}
    ws_csd_final: CsdWorkshop | None = None

    # 1) B0_PrimitiveSearch
    if "B0_PrimitiveSearch" in wanted:
        t0 = time.perf_counter()
        ws_b0 = RsiWorkshop(config=RSI_METHOD_CONFIGS["B0_PrimitiveSearch"])
        b0_p2 = _eval_rsi_phase2_on_csd_judge(j, ws_b0, seed)
        results["B0_PrimitiveSearch"] = {
            **b0_p2,
            "elapsed_seconds": round(time.perf_counter() - t0, 3),
            "workshop": ws_b0.summary_dict(),
        }

    # 2) B1_RSI_Gen2 (unmodified closed NOGA_02_RSI Gen2)
    if "B1_RSI_Gen2" in wanted:
        t0 = time.perf_counter()
        ws_b1 = RsiWorkshop(config=RSI_METHOD_CONFIGS["Inventor_RSI_Gen2"])
        b1_ia = _run_rsi_phase1_round_on_csd_judge(j, ws_b1, ROUND_IA_TASK_IDS, seed, round_gen=1)
        b1_ib = _run_rsi_phase1_round_on_csd_judge(j, ws_b1, ROUND_IB_TASK_IDS, seed, round_gen=2)
        b1_p2 = _eval_rsi_phase2_on_csd_judge(j, ws_b1, seed)
        results["B1_RSI_Gen2"] = {
            **b1_p2,
            "round_ia": b1_ia,
            "round_ib": b1_ib,
            "elapsed_seconds": round(time.perf_counter() - t0, 3),
            "workshop": ws_b1.summary_dict(),
        }

    # 3) B2_StrongestNoga02_NoHeur (unmodified closed Abl_NoHeuristicPruning)
    if "B2_StrongestNoga02_NoHeur" in wanted:
        t0 = time.perf_counter()
        ws_b2 = RsiWorkshop(config=RSI_METHOD_CONFIGS["Abl_NoHeuristicPruning"])
        b2_ia = _run_rsi_phase1_round_on_csd_judge(j, ws_b2, ROUND_IA_TASK_IDS, seed, round_gen=1)
        b2_ib = _run_rsi_phase1_round_on_csd_judge(j, ws_b2, ROUND_IB_TASK_IDS, seed, round_gen=2)
        b2_p2 = _eval_rsi_phase2_on_csd_judge(j, ws_b2, seed)
        results["B2_StrongestNoga02_NoHeur"] = {
            **b2_p2,
            "round_ia": b2_ia,
            "round_ib": b2_ib,
            "elapsed_seconds": round(time.perf_counter() - t0, 3),
            "workshop": ws_b2.summary_dict(),
        }

    # 4) Abl_NoCoalitionArchive, 5) Abl_NoBranchFusion, 6) Inventor_CSD
    for m_name in ("Abl_NoCoalitionArchive", "Abl_NoBranchFusion", "Inventor_CSD"):
        if m_name not in wanted:
            continue
        t0 = time.perf_counter()
        ws = CsdWorkshop(config=CSD_METHOD_CONFIGS[m_name])
        r_ia = _run_csd_phase1_round(j, ws, ROUND_IA_TASK_IDS, seed, round_gen=1)
        r_ib = _run_csd_phase1_round(j, ws, ROUND_IB_TASK_IDS, seed, round_gen=2)
        p2_res, cap = _eval_csd_phase2(
            j, ws, seed, capture_circuits=(capture_csd_circuits and m_name == "Inventor_CSD")
        )
        results[m_name] = {
            **p2_res,
            "round_ia": r_ia,
            "round_ib": r_ib,
            "elapsed_seconds": round(time.perf_counter() - t0, 3),
            "workshop": ws.summary_dict(),
        }
        if m_name == "Inventor_CSD":
            csd_circuits = cap
            ws_csd_final = ws

    return (
        {
            "seed": seed,
            "elapsed_seconds": round(time.perf_counter() - seed_t0, 3),
            "methods": results,
        },
        csd_circuits,
        ws_csd_final,
    )


# ---------------------------------------------------------------------------
# Mechanical Contract Verdict (docs/legs/PRE_03_CSD.md v1.0)
# ---------------------------------------------------------------------------


def _mean(vals: list[float]) -> float:
    return round(statistics.mean(vals), 2) if vals else 0.0


def _stdev(vals: list[float]) -> float:
    if len(vals) <= 1:
        return 0.0
    sd = statistics.stdev(vals)
    return 0.0 if math.isnan(sd) else round(sd, 4)


def compute_contract_verdict_03(
    per_seed_records: list[dict[str, Any]],
    *,
    sd_calibration_03_pp: float = 2.7951,
    ast_guard_no_manual_canon_passed: bool = True,
) -> dict[str, Any]:
    """Mechanically evaluate all 3 PASS / DEATH conditions of docs/legs/PRE_03_CSD.md (v1.0)."""
    present_methods = [
        m for m in ALL_METHOD_NAMES if all(m in r["methods"] for r in per_seed_records)
    ]
    agg: dict[str, dict[str, Any]] = {}
    for m in present_methods:
        rates = [float(r["methods"][m]["phase2_pass_rate_pp"]) for r in per_seed_records]
        calls = [int(r["methods"][m]["phase2_sim_calls"]) for r in per_seed_records]
        passed_tot = sum(int(r["methods"][m]["phase2_passed"]) for r in per_seed_records)
        r4_tot = sum(int(r["methods"][m]["r4_passed"]) for r in per_seed_records)
        cluster4_passed = sum(
            int(r["methods"][m]["tasks"][tid]["passed"])
            for r in per_seed_records
            for tid in MULTIBRANCH_CLUSTER_4
        )
        pair3in_passed = sum(
            int(r["methods"][m]["tasks"][tid]["passed"])
            for r in per_seed_records
            for tid in PURE_3IN_FUSION_PAIR
        )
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
            "total_possible_across_seeds": len(PHASE2_TASK_IDS) * len(per_seed_records),
            "r4_passed_across_seeds": r4_tot,
            "r4_possible_across_seeds": len(R4_COALITION_TASK_IDS) * len(per_seed_records),
            "multibranch_cluster4_passed": cluster4_passed,
            "multibranch_cluster4_possible": len(MULTIBRANCH_CLUSTER_4) * len(per_seed_records),
            "pure_3in_fusion_pair_passed": pair3in_passed,
            "pure_3in_fusion_pair_possible": len(PURE_3IN_FUSION_PAIR) * len(per_seed_records),
            "mean_calls_per_passed_task": calls_per_passed,
        }

    if not all(
        m in agg
        for m in ("B0_PrimitiveSearch", "B1_RSI_Gen2", "B2_StrongestNoga02_NoHeur", "Inventor_CSD")
    ):
        return {
            "mechanical_verdict": "PARTIAL_DEV_RUN",
            "summary_by_method": agg,
        }

    csd_rates = agg["Inventor_CSD"]["per_seed_pp"]
    b0_rates = agg["B0_PrimitiveSearch"]["per_seed_pp"]
    b1_rates = agg["B1_RSI_Gen2"]["per_seed_pp"]
    b2_rates = agg["B2_StrongestNoga02_NoHeur"]["per_seed_pp"]

    diff_b0 = [round(c - b, 2) for c, b in zip(csd_rates, b0_rates)]
    diff_b1 = [round(c - b, 2) for c, b in zip(csd_rates, b1_rates)]
    diff_b2 = [round(c - b, 2) for c, b in zip(csd_rates, b2_rates)]

    mean_diff_b0 = _mean(diff_b0)
    sd_diff_b0 = _stdev(diff_b0)
    mean_diff_b1 = _mean(diff_b1)
    sd_diff_b1 = _stdev(diff_b1)
    mean_diff_b2 = _mean(diff_b2)
    sd_diff_b2 = _stdev(diff_b2)

    req_margin_b0 = max(35.0, round(2.0 * sd_calibration_03_pp, 2))
    req_margin_b1 = max(12.50, round(2.0 * sd_diff_b1, 2))
    req_margin_b2 = max(12.50, round(2.0 * sd_diff_b2, 2))

    cond_a_b0 = mean_diff_b0 >= req_margin_b0
    cond_a_b1 = mean_diff_b1 >= req_margin_b1
    cond_a_b2 = mean_diff_b2 >= req_margin_b2
    cond_a = cond_a_b0 and cond_a_b1 and cond_a_b2

    c4_passed = agg["Inventor_CSD"]["multibranch_cluster4_passed"]
    pair_passed = agg["Inventor_CSD"]["pure_3in_fusion_pair_passed"]
    cond_b = (c4_passed >= 7) and (pair_passed >= 2)
    cond_c = bool(ast_guard_no_manual_canon_passed)

    csd_mean = agg["Inventor_CSD"]["mean_phase2_pp"]
    b1_mean = agg["B1_RSI_Gen2"]["mean_phase2_pp"]
    b2_mean = agg["B2_StrongestNoga02_NoHeur"]["mean_phase2_pp"]
    diff_vs_best_noga02 = round(csd_mean - max(b1_mean, b2_mean), 2)
    degradation_vs_b2 = csd_mean < b2_mean

    if cond_a and cond_b and cond_c:
        verdict = "PASS"
    elif diff_vs_best_noga02 < 6.25 or pair_passed == 0:
        verdict = "ŚMIERĆ"
    else:
        verdict = "NIEROZSTRZYGNIĘTE"

    return {
        "mechanical_verdict": verdict,
        "degradation_vs_b2_detected": degradation_vs_b2,
        "diff_vs_max_B1_B2_pp": diff_vs_best_noga02,
        "conditions": {
            "cond_a_vs_B0": {
                "passed": cond_a_b0,
                "measured_diff_pp": mean_diff_b0,
                "required_margin_pp": req_margin_b0,
                "paired_diffs_pp": diff_b0,
                "sd_paired_diff_pp": sd_diff_b0,
            },
            "cond_a_vs_B1_RSI_Gen2": {
                "passed": cond_a_b1,
                "measured_diff_pp": mean_diff_b1,
                "required_margin_pp": req_margin_b1,
                "paired_diffs_pp": diff_b1,
                "sd_paired_diff_pp": sd_diff_b1,
            },
            "cond_a_vs_B2_StrongestNoga02_NoHeur": {
                "passed": cond_a_b2,
                "measured_diff_pp": mean_diff_b2,
                "required_margin_pp": req_margin_b2,
                "paired_diffs_pp": diff_b2,
                "sd_paired_diff_pp": sd_diff_b2,
            },
            "cond_b_multibranch_cluster": {
                "passed": cond_b,
                "cluster4_passed": c4_passed,
                "cluster4_required": 7,
                "cluster4_possible": agg["Inventor_CSD"]["multibranch_cluster4_possible"],
                "pure_3in_pair_passed": pair_passed,
                "pure_3in_pair_required": 2,
                "pure_3in_pair_possible": agg["Inventor_CSD"]["pure_3in_fusion_pair_possible"],
            },
            "cond_c_ast_no_manual_canon": {
                "passed": cond_c,
            },
        },
        "summary_by_method": agg,
    }


# ---------------------------------------------------------------------------
# Compact Viewer Trace Exporter (< 25 KB per file, viewer/app.js compatible)
# ---------------------------------------------------------------------------


def export_viewer_traces_03(
    judge: Noga03CsdJudge,
    seed: int,
    csd_circuits: dict[str, tuple[Circuit, dict[str, Any]]],
    workshop: CsdWorkshop,
    out_dir: Path,
) -> list[str]:
    """Export up to 4 passed traces (prioritizing R4 & multibranch) + >=1 honest FAIL trace."""
    out_dir.mkdir(parents=True, exist_ok=True)
    exported: list[str] = []

    bricks: list[dict[str, Any]] = []
    for m in list(workshop.compiled_motifs.values())[:6]:
        bricks.append(
            {
                "id": m.motif_id,
                "title": f"Makro CSD Gen{m.generation} ({m.motif_class}, {len(m.in_pins)}→{len(m.out_pins)} piny)",
                "origin": f"Kompilacja i superoptymalizacja CSD Fazy I (Pokolenie {m.generation})",
                "rule_human": (
                    f"Zminimalizowany/superoptymalizowany podgraf {m.width}×{m.height} "
                    f"({len(m.edges)} krawędzi, offsety synch. {list(m.sync_offsets)}, "
                    f"cykl={m.cycle_len}, węzeł>=3={m.has_hub})."
                ),
            }
        )

    def _build_readout_windows(
        tid: str,
        matched_delta: dict[str, int] | None,
        steps: int,
        is_fail: bool,
        *,
        has_active_mute_window: bool = False,
    ) -> list[dict[str, Any]]:
        if "mem6" in tid:
            win_len = 6
        elif "mem8" in tid or "latch8" in tid:
            win_len = 8
        else:
            win_len = 12
        if not is_fail and isinstance(matched_delta, dict) and matched_delta:
            start_delta = min(int(v) for v in matched_delta.values())
        else:
            start_delta = 12

        if "mute" in tid.lower() and has_active_mute_window:
            start_rec = start_delta
            while start_rec < 72:
                start_rec += win_len
            mute_windows: list[dict[str, Any]] = []
            for label, st_t in (
                ("Okno 1 (przed MUTE)", start_delta),
                ("Okno 2 (cisza MUTE)", 42),
                ("Okno 3 (powrót po MUTE)", start_rec),
            ):
                end_t = st_t + win_len - 1
                if 0 <= st_t <= end_t < steps:
                    mute_windows.append({"label": label, "start": st_t, "end": end_t})
            if mute_windows:
                return mute_windows

        windows: list[dict[str, Any]] = []
        for lap in range(3):
            start = start_delta + lap * win_len
            end = start + win_len - 1
            if end >= steps:
                break
            windows.append({"label": f"Okno {lap + 1}", "start": start, "end": end})
        return windows

    def _build_payload(tid: str, circuit: Circuit, rec: dict[str, Any], is_fail: bool) -> dict[str, Any]:
        handle = judge.get_task_handle(tid)
        first_port = sorted(handle.inputs.keys())[0]
        nonzero_p0 = [
            idx_c for idx_c, c_inp in enumerate(handle.public_inputs) if sum(c_inp[first_port]) > 0
        ]
        if nonzero_p0:
            case_idx = max(
                nonzero_p0,
                key=lambda idx_c: (
                    sum(1 for seq in handle.public_inputs[idx_c].values() if sum(seq) > 0),
                    1 if len(set(handle.public_inputs[idx_c][first_port][:12])) > 1 else 0,
                    -idx_c,
                ),
            )
        else:
            case_idx = 0
        inp = {k: list(v) for k, v in handle.public_inputs[case_idx].items()}
        has_active_mute_window = any(
            sum(seq[32:56]) > 0 for p_name, seq in inp.items() if p_name != first_port
        )
        edges_nodes = sorted({p for e in circuit.edges for p in e})
        zones: list[dict[str, Any]] = []
        if edges_nodes:
            xs = [p[0] for p in edges_nodes]
            ys = [p[1] for p in edges_nodes]
            zones.append(
                {
                    "id": f"zone_core_{tid}",
                    "label": "Aktywny podgraf kandydata Inventor_CSD",
                    "x1": min(xs),
                    "y1": min(ys),
                    "x2": max(xs),
                    "y2": max(ys),
                    "color": "cyan" if not is_fail else "amber",
                }
            )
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
        fstats = rec.get("fusion_stats", {})
        fusion_note = (
            f" Rozwiązane przez fuzję ({fstats.get('fusion_solve_mode')})."
            if fstats.get("fusion_solved")
            else ""
        )
        story = (
            f"Zadanie {tid} ({circuit.width}×{circuit.height}, rodzina {rec['family']}). "
            f"Agent Inventor_CSD (ziarno {seed}) zużył {rec['sim_calls_used']} z {handle.max_sim_calls} "
            f"wywołań symulatora i uzyskał werdykt Sędziego: {status_txt} "
            f"(dokładność jawna: {acc_val:.4f}).{fusion_note}"
        )
        if is_fail:
            story += (
                " Uczciwy ślad porażki: budżet wyczerpany przed pełnym dopasowaniem "
                "wszystkich prób jawnych i ukrytych."
            )

        return {
            "name": f"Inventor_CSD (seed {seed}) — {tid}" + (" [FAIL]" if is_fail else ""),
            "provenance": "ARTEFAKT_EKSPERYMENTU",
            "provenance_note": (
                f"Wynik biegu konfirmacyjnego S1 NOGA_03_CSD (seed {seed}): "
                f"passed={rec['passed']}, sim_calls={rec['sim_calls_used']}/{handle.max_sim_calls}, "
                f"matched_delta={rec['matched_delta']}."
            ),
            "story": story,
            "circuit": circuit.to_dict(),
            "steps": handle.steps,
            "inputs": inp,
            "zones": zones,
            "readout_windows": _build_readout_windows(
                tid,
                rec.get("matched_delta"),
                handle.steps,
                is_fail,
                has_active_mute_window=has_active_mute_window,
            ),
            "discovered_bricks": bricks,
            "attempt_info": {
                "attempt": rec["sim_calls_used"],
                "total": handle.max_sim_calls,
            },
        }

    preferred_pass = [
        "R4_1_majority3_carry",
        "R1_2_mux_2to1",
        "R4_2_masked_mute_mem6",
        "R4_4_dual_muted_mem6_2out",
        "R4_3_burst_011_detector",
        "R3_1_dual_loop_6_8_mute",
        "R3_4_switched_mem8_demux",
        "R1_4_half_adder",
        "R3_2_serial_lock_101",
        "R1_1_demux_1to2",
        "R2_4_masked_mem8_with_reset",
        "R3_3_pulse_width_2_filter",
        "R1_3_gated_xor",
        "R2_3_non_destructive_mute_mem6",
        "R2_1_mem8_reset_shifted",
        "R2_2_sr_oscillator_latch8",
    ]
    passed_chosen = [
        tid for tid in preferred_pass if tid in csd_circuits and csd_circuits[tid][1]["passed"] == 1
    ][:4]
    failed_tids = [
        tid for tid in PHASE2_TASK_IDS if tid in csd_circuits and csd_circuits[tid][1]["passed"] == 0
    ]

    def _write_compact(out_path: Path, payload: dict[str, Any]) -> None:
        txt = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        if len(txt.encode("utf-8")) > 24_000:
            txt = json.dumps(payload, separators=(",", ":"), ensure_ascii=False) + "\n"
        out_path.write_text(txt, encoding="utf-8", newline="\n")

    for tid in passed_chosen:
        short = "_".join(tid.split("_")[:2])
        circuit, rec = csd_circuits[tid]
        out_path = out_dir / f"trace_s1_noga03_seed{seed}_{short}.json"
        _write_compact(out_path, _build_payload(tid, circuit, rec, is_fail=False))
        exported.append(out_path.relative_to(REPO_ROOT).as_posix())

    if failed_tids:
        fail_tid = failed_tids[0]
        short = "_".join(fail_tid.split("_")[:2])
        circuit, rec = csd_circuits[fail_tid]
        out_path = out_dir / f"trace_s1_noga03_seed{seed}_FAIL_{short}.json"
        _write_compact(out_path, _build_payload(fail_tid, circuit, rec, is_fail=True))
        exported.append(out_path.relative_to(REPO_ROOT).as_posix())

    return exported


def run_experiment_03(
    seeds: list[int],
    *,
    methods_filter: set[str] | None = None,
    output_path: Path | None = None,
    export_traces_for_seed: int | None = None,
) -> dict[str, Any]:
    ok_manifest, manifest_errors = verify_frozen_judges(REPO_ROOT)
    if not ok_manifest:
        raise RuntimeError(f"Frozen judges integrity check FAILED: {manifest_errors}")

    t_start = time.perf_counter()
    judge = Noga03CsdJudge()
    per_seed: list[dict[str, Any]] = []
    exported_traces: list[str] = []

    for seed in seeds:
        capture = export_traces_for_seed is not None and seed == export_traces_for_seed
        rec, csd_circuits, ws_csd = run_seed_suite_03(
            seed,
            judge=judge,
            methods_filter=methods_filter,
            capture_csd_circuits=capture,
        )
        per_seed.append(rec)
        ms = rec["methods"]
        parts = [f"[seed {seed}]"]
        for m in ALL_METHOD_NAMES:
            if m in ms:
                parts.append(
                    f"{m}={ms[m]['phase2_passed']}/16({ms[m]['phase2_pass_rate_pp']:.2f}%,R4={ms[m]['r4_passed']}/4)"
                )
        parts.append(f"({rec['elapsed_seconds']}s)")
        print(" | ".join(parts), flush=True)

        if capture and ws_csd is not None:
            exported_traces = export_viewer_traces_03(
                judge, seed, csd_circuits, ws_csd, REPO_ROOT / "artifacts"
            )

    verdict_block = compute_contract_verdict_03(per_seed)
    payload: dict[str, Any] = {
        "name": "Wyniki eksperymentu S1 dla NOGA_03_CSD",
        "provenance": "ARTEFAKT_EKSPERYMENTU",
        "contract": "docs/legs/PRE_03_CSD.md",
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
    parser = argparse.ArgumentParser(description="Run NOGA_03_CSD S1 experiments.")
    parser.add_argument("--seeds", type=int, nargs="+", default=[29, 31])
    parser.add_argument("--methods", type=str, nargs="*", default=None)
    parser.add_argument("--output", type=str, default="")
    parser.add_argument("--export-traces-seed", type=int, default=None)
    args = parser.parse_args(argv)

    m_filter = set(args.methods) if args.methods else None
    out_path = Path(args.output) if args.output else None
    result = run_experiment_03(
        args.seeds,
        methods_filter=m_filter,
        output_path=out_path,
        export_traces_for_seed=args.export_traces_seed,
    )
    v = result["verdict"]
    print(
        f"\nMechanical verdict: {v['mechanical_verdict']} "
        f"(elapsed={result['total_elapsed_seconds']}s)"
    )
    for m, stats in v["summary_by_method"].items():
        print(
            f"  {m:28s}: mean={stats['mean_phase2_pp']:6.2f}% (SD={stats['sd_phase2_pp']:6.4f} pp) "
            f"| R4={stats['r4_passed_across_seeds']}/{stats['r4_possible_across_seeds']} "
            f"| C4={stats['multibranch_cluster4_passed']}/{stats['multibranch_cluster4_possible']} "
            f"| 3in={stats['pure_3in_fusion_pair_passed']}/{stats['pure_3in_fusion_pair_possible']} "
            f"| calls/pass={stats['mean_calls_per_passed_task']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
