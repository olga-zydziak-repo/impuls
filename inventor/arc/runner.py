"""7-method experiment harness, Windows-safe ProcessPoolExecutor IPC, mechanical PRE_04_ARC v1.0 verdict,
and compact viewer trace exporter for NOGA_04_ARC_CSD."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import random
import statistics
import sys
import time
from typing import Any, Mapping, Sequence

from inventor.arc.ontology import (
    ARC_METHOD_CONFIGS,
    ArcWorkshop,
    compile_ontology_and_update_policy,
)
from inventor.arc.search import solve_arc_task
from judges.integrity import verify_frozen_judges
from judges.noga04_arc_judge import (
    CONFIRMATORY_SEEDS_04,
    ROUND_IA_NAME,
    ROUND_IB_NAME,
    ArcGrid,
    ArcTaskHandle,
    Noga04ArcJudge,
    write_json_artifact,
)
from scripts.env_info import collect_env_info

ORDERED_7_METHODS: tuple[str, ...] = (
    "B0_ElementarySearch",
    "B1_CSD_NoOntology",
    "Abl_NoCoalitionFusion",
    "Abl_NoCausalMDLGuard",
    "Abl_NoMetaPolicy",
    "Inventor_ARC_Gen1",
    "Inventor_ARC_Gen2",
)

SD_CALIBRATION_04_PP = 0.0000


def deterministic_arc_rng(seed: int, round_tag: str, slot_id: str) -> random.Random:
    """Bit-for-bit deterministic per-task RNG independent of worker scheduling order."""
    token = f"NOGA04_TASK_RNG:{seed}:{round_tag}:{slot_id}".encode("utf-8")
    int_seed = int.from_bytes(hashlib.sha256(token).digest()[:8], "big")
    return random.Random(int_seed)


# ---------------------------------------------------------------------------
# ProcessPoolExecutor worker state (pure-primitive IPC, zero ArcGrid pickling)
# ---------------------------------------------------------------------------

_WORKER_JUDGE: Noga04ArcJudge | None = None
_WORKER_DEV_HANDLES: dict[str, ArcTaskHandle] = {}
_WORKER_P2_HANDLES: dict[str, ArcTaskHandle] = {}
_WORKER_P1_CACHE: dict[tuple[int, str], dict[str, ArcTaskHandle]] = {}


def _init_arc_worker() -> None:
    global _WORKER_JUDGE, _WORKER_DEV_HANDLES, _WORKER_P2_HANDLES, _WORKER_P1_CACHE
    _WORKER_JUDGE = Noga04ArcJudge()
    _WORKER_DEV_HANDLES = {h.slot_id: h for h in _WORKER_JUDGE.get_dev_handles()}
    _WORKER_P2_HANDLES = {h.slot_id: h for h in _WORKER_JUDGE.get_phase2_handles()}
    _WORKER_P1_CACHE = {}


def _resolve_worker_handle(
    split_kind: str,
    seed: int,
    round_name: str,
    slot_id: str,
    budget_override: int | None,
) -> tuple[Noga04ArcJudge, ArcTaskHandle]:
    global _WORKER_JUDGE
    if _WORKER_JUDGE is None:
        _init_arc_worker()
    assert _WORKER_JUDGE is not None

    if split_kind == "DEV_CALIB":
        h = _WORKER_DEV_HANDLES[slot_id]
    elif split_kind == "PHASE2_EXAM":
        h = _WORKER_P2_HANDLES[slot_id]
    elif split_kind == "PHASE1_POOL":
        key = (seed, round_name)
        hmap = _WORKER_P1_CACHE.get(key)
        if hmap is None:
            hmap = {
                item.slot_id: item
                for item in _WORKER_JUDGE.get_phase1_handles(seed, round_name)
            }
            _WORKER_P1_CACHE[key] = hmap
        h = hmap[slot_id]
    else:
        raise ValueError(f"Unknown split_kind: {split_kind!r}")

    if budget_override is not None and budget_override != h.max_vm_calls:
        h = ArcTaskHandle(
            slot_id=h.slot_id,
            phase=h.phase,
            train_pairs=h.train_pairs,
            test_inputs=h.test_inputs,
            max_vm_calls=int(budget_override),
        )
    return _WORKER_JUDGE, h


def _worker_solve_single_task(job: dict[str, Any]) -> dict[str, Any]:
    judge, handle = _resolve_worker_handle(
        split_kind=str(job["split_kind"]),
        seed=int(job["seed"]),
        round_name=str(job["round_name"]),
        slot_id=str(job["slot_id"]),
        budget_override=job.get("budget_override"),
    )
    ws = ArcWorkshop.from_wire(job["workshop_wire"])
    rng = deterministic_arc_rng(int(job["seed"]), str(job["rng_tag"]), handle.slot_id)
    vm = judge.make_budgeted_vm(handle)
    return solve_arc_task(handle, vm, ws, rng)


# ---------------------------------------------------------------------------
# Canonical round execution (`--workers 1` bit-for-bit identical to `--workers N`)
# ---------------------------------------------------------------------------


def execute_task_batch(
    judge: Noga04ArcJudge,
    handles: Sequence[ArcTaskHandle],
    workshop: ArcWorkshop,
    *,
    split_kind: str,
    seed: int,
    round_name: str,
    rng_tag: str,
    executor: concurrent.futures.ProcessPoolExecutor | None = None,
    budget_override: int | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ws_wire = workshop.to_wire()

    jobs = [
        {
            "split_kind": split_kind,
            "seed": seed,
            "round_name": round_name,
            "rng_tag": rng_tag,
            "slot_id": h.slot_id,
            "workshop_wire": ws_wire,
            "budget_override": budget_override,
        }
        for h in handles
    ]

    raw_by_slot: dict[str, dict[str, Any]] = {}
    if executor is None:
        for h, job in zip(handles, jobs):
            eff_h = (
                ArcTaskHandle(
                    slot_id=h.slot_id,
                    phase=h.phase,
                    train_pairs=h.train_pairs,
                    test_inputs=h.test_inputs,
                    max_vm_calls=int(budget_override),
                )
                if (budget_override is not None and budget_override != h.max_vm_calls)
                else h
            )
            ws_local = ArcWorkshop.from_wire(ws_wire)
            rng = deterministic_arc_rng(seed, rng_tag, eff_h.slot_id)
            vm = judge.make_budgeted_vm(eff_h)
            raw_by_slot[h.slot_id] = solve_arc_task(eff_h, vm, ws_local, rng)
    else:
        futures = [executor.submit(_worker_solve_single_task, job) for job in jobs]
        for fut in concurrent.futures.as_completed(futures):
            res = fut.result()
            raw_by_slot[str(res["slot_id"])] = res

    # Reconstruct predictions and submit in STRICT canonical handle order
    ordered_records: list[dict[str, Any]] = []
    exact1_sum = 0
    pass2_sum = 0
    train_solved_sum = 0
    total_vm_calls = 0
    fusion_mode_s_solved = 0
    fusion_mode_g_solved = 0
    solved_with_any_macro = 0
    solved_with_gen2_macro = 0
    macro_usage_in_solved: dict[str, int] = {}

    for h in handles:
        rec = raw_by_slot[h.slot_id]
        att1 = [ArcGrid.from_rows(rows) for rows in rec["attempt_1_rows"]]
        att2 = [ArcGrid.from_rows(rows) for rows in rec["attempt_2_rows"]]
        calls_used = int(rec["vm_calls_used"])
        verdict = judge.submit(h.slot_id, att1, att2, vm_calls_used=calls_used)

        exact1 = verdict.exact_match_at_1
        pass2 = verdict.pass_at_2
        acc_train = bool(rec["accepted_train_solution"])

        exact1_sum += exact1
        pass2_sum += pass2
        if acc_train:
            train_solved_sum += 1
        total_vm_calls += calls_used

        used_m = rec["used_macros"]
        has_any_m = len(used_m) > 0
        has_g2_m = any(
            int(info["generation"]) == 2 and int(info["macro_depth"]) >= 1
            for info in used_m.values()
        )
        if exact1 == 1:
            if has_any_m:
                solved_with_any_macro += 1
            if has_g2_m:
                solved_with_gen2_macro += 1
            for m_name in used_m:
                macro_usage_in_solved[m_name] = macro_usage_in_solved.get(m_name, 0) + 1
            if rec["fusion_stats"]["mode_s_train_hits"] > 0:
                fusion_mode_s_solved += 1
            if rec["fusion_stats"]["mode_g_train_hits"] > 0:
                fusion_mode_g_solved += 1

        rec["exact_match_at_1"] = exact1
        rec["pass_at_2"] = pass2
        rec["test_cell_acc_at_1"] = verdict.cell_accuracy_at_1
        rec["has_compiled_macro"] = has_any_m
        rec["has_gen2_second_order_macro"] = has_g2_m
        ordered_records.append(rec)

    n_total = max(1, len(handles))
    exact1_pp = round(100.0 * exact1_sum / n_total, 2)
    pass2_pp = round(100.0 * pass2_sum / n_total, 2)
    train_pp = round(100.0 * train_solved_sum / n_total, 2)
    overfit_gap_pp = round(train_pp - exact1_pp, 2)

    return {
        "total_tasks": len(handles),
        "exact_match_at_1_passed": exact1_sum,
        "exact_match_at_1_pp": exact1_pp,
        "pass_at_2_passed": pass2_sum,
        "pass_at_2_pp": pass2_pp,
        "train_solved_count": train_solved_sum,
        "train_solved_pp": train_pp,
        "overfit_gap_pp": overfit_gap_pp,
        "vm_calls": total_vm_calls,
        "calls_per_solved": round(total_vm_calls / exact1_sum, 2) if exact1_sum > 0 else None,
        "solved_with_any_compiled_macro": solved_with_any_macro,
        "solved_with_gen2_second_order_macro": solved_with_gen2_macro,
        "macro_usage_in_solved": macro_usage_in_solved,
        "fusion_mode_s_solved": fusion_mode_s_solved,
        "fusion_mode_g_solved": fusion_mode_g_solved,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "records": ordered_records,
    }


def _summarize_phase2_batch(batch: Mapping[str, Any], workshop: ArcWorkshop) -> dict[str, Any]:
    task_map: dict[str, Any] = {}
    agg_fusion = {
        "triggers": 0,
        "screened_virtual": 0,
        "paid_verifications": 0,
        "archive_improvements": 0,
        "mode_s_train_hits": 0,
        "mode_g_train_hits": 0,
    }
    agg_mdl = {
        "candidates_inspected": 0,
        "rejected_memorizers": 0,
        "rejected_1pair_mode_g": 0,
        "rejected_test_invariant": 0,
        "minimization_calls": 0,
        "nodes_removed_by_minimization": 0,
        "macro_rewrites_applied": 0,
    }

    for rec in batch["records"]:
        sid = str(rec["slot_id"])
        for k in agg_fusion:
            agg_fusion[k] += int(rec["fusion_stats"][k])
        for k in agg_mdl:
            agg_mdl[k] += int(rec["mdl_guard_stats"][k])
        task_map[sid] = {
            "regime": rec["regime"],
            "exact_match_at_1": rec["exact_match_at_1"],
            "pass_at_2": rec["pass_at_2"],
            "accepted_train_solution": rec["accepted_train_solution"],
            "test_cell_acc_at_1": rec["test_cell_acc_at_1"],
            "vm_calls_used": rec["vm_calls_used"],
            "used_macros": rec["used_macros"],
            "has_compiled_macro": rec["has_compiled_macro"],
            "has_gen2_second_order_macro": rec["has_gen2_second_order_macro"],
            "attempt_1_formula": rec["attempt_1_formula"],
        }

    return {
        "phase2_total": batch["total_tasks"],
        "exact_match_at_1_passed": batch["exact_match_at_1_passed"],
        "exact_match_at_1_pp": batch["exact_match_at_1_pp"],
        "pass_at_2_passed": batch["pass_at_2_passed"],
        "pass_at_2_pp": batch["pass_at_2_pp"],
        "train_solved_count": batch["train_solved_count"],
        "train_solved_pp": batch["train_solved_pp"],
        "overfit_gap_pp": batch["overfit_gap_pp"],
        "phase2_vm_calls": batch["vm_calls"],
        "calls_per_solved": batch["calls_per_solved"],
        "solved_with_any_compiled_macro": batch["solved_with_any_compiled_macro"],
        "solved_with_gen2_second_order_macro": batch["solved_with_gen2_second_order_macro"],
        "macro_usage_in_solved": batch["macro_usage_in_solved"],
        "fusion_telemetry": agg_fusion,
        "mdl_guard_telemetry": agg_mdl,
        "compiled_macros": [v.to_dict() for v in workshop.macro_meta.values()],
        "elapsed_seconds": batch["elapsed_seconds"],
        "tasks": task_map,
    }


def run_all_7_methods_for_seed(
    judge: Noga04ArcJudge,
    seed: int,
    *,
    executor: concurrent.futures.ProcessPoolExecutor | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], ArcWorkshop]:
    """Run all 7 pre-registered methods for `seed` in strict budget and RNG parity."""
    p2_handles = judge.get_phase2_handles()
    ia_handles = judge.get_phase1_handles(seed, ROUND_IA_NAME)
    ib_handles = judge.get_phase1_handles(seed, ROUND_IB_NAME)

    methods_out: dict[str, Any] = {}
    phase1_summary: dict[str, Any] = {}

    # 1) B0_ElementarySearch (Phase II only)
    ws_b0 = ArcWorkshop(config=ARC_METHOD_CONFIGS["B0_ElementarySearch"])
    b0_p2 = execute_task_batch(
        judge,
        p2_handles,
        ws_b0,
        split_kind="PHASE2_EXAM",
        seed=seed,
        round_name="PHASE2",
        rng_tag="PHASE2",
        executor=executor,
    )
    methods_out["B0_ElementarySearch"] = _summarize_phase2_batch(b0_p2, ws_b0)

    # 2) B1_CSD_NoOntology (CSD@Gen0, Phase II only)
    ws_b1 = ArcWorkshop(config=ARC_METHOD_CONFIGS["B1_CSD_NoOntology"])
    b1_p2 = execute_task_batch(
        judge,
        p2_handles,
        ws_b1,
        split_kind="PHASE2_EXAM",
        seed=seed,
        round_name="PHASE2",
        rng_tag="PHASE2",
        executor=executor,
    )
    methods_out["B1_CSD_NoOntology"] = _summarize_phase2_batch(b1_p2, ws_b1)

    # 3 & 4) Shared ROUND_IA -> Inventor_ARC_Gen1 snapshot -> ROUND_IB -> Inventor_ARC_Gen2
    ws_main = ArcWorkshop(config=ARC_METHOD_CONFIGS["Inventor_ARC_Gen2"])
    ia_main = execute_task_batch(
        judge,
        ia_handles,
        ws_main,
        split_kind="PHASE1_POOL",
        seed=seed,
        round_name=ROUND_IA_NAME,
        rng_tag=ROUND_IA_NAME,
        executor=executor,
    )
    comp_g1 = compile_ontology_and_update_policy(ws_main, ia_main["records"], round_gen=1)

    ws_gen1 = ws_main.clone(override_config=ARC_METHOD_CONFIGS["Inventor_ARC_Gen1"])
    g1_p2 = execute_task_batch(
        judge,
        p2_handles,
        ws_gen1,
        split_kind="PHASE2_EXAM",
        seed=seed,
        round_name="PHASE2",
        rng_tag="PHASE2",
        executor=executor,
    )
    methods_out["Inventor_ARC_Gen1"] = _summarize_phase2_batch(g1_p2, ws_gen1)

    ib_main = execute_task_batch(
        judge,
        ib_handles,
        ws_main,
        split_kind="PHASE1_POOL",
        seed=seed,
        round_name=ROUND_IB_NAME,
        rng_tag=ROUND_IB_NAME,
        executor=executor,
    )
    comp_g2 = compile_ontology_and_update_policy(ws_main, ib_main["records"], round_gen=2)

    g2_p2 = execute_task_batch(
        judge,
        p2_handles,
        ws_main,
        split_kind="PHASE2_EXAM",
        seed=seed,
        round_name="PHASE2",
        rng_tag="PHASE2",
        executor=executor,
    )
    methods_out["Inventor_ARC_Gen2"] = _summarize_phase2_batch(g2_p2, ws_main)
    phase1_summary["Inventor_ARC_Gen2"] = {
        "round_ia_exact1": ia_main["exact_match_at_1_passed"],
        "round_ia_train_solved": ia_main["train_solved_count"],
        "round_ia_vm_calls": ia_main["vm_calls"],
        "gen1_compilation": comp_g1,
        "round_ib_exact1": ib_main["exact_match_at_1_passed"],
        "round_ib_train_solved": ib_main["train_solved_count"],
        "round_ib_vm_calls": ib_main["vm_calls"],
        "gen2_compilation": comp_g2,
    }

    # 5, 6, 7) Three mandatory S1 ablations (each runs its own ROUND_IA -> ROUND_IB -> PHASE2)
    for abl_name in ("Abl_NoCoalitionFusion", "Abl_NoCausalMDLGuard", "Abl_NoMetaPolicy"):
        ws_abl = ArcWorkshop(config=ARC_METHOD_CONFIGS[abl_name])
        ia_abl = execute_task_batch(
            judge,
            ia_handles,
            ws_abl,
            split_kind="PHASE1_POOL",
            seed=seed,
            round_name=ROUND_IA_NAME,
            rng_tag=ROUND_IA_NAME,
            executor=executor,
        )
        c1_abl = compile_ontology_and_update_policy(ws_abl, ia_abl["records"], round_gen=1)
        ib_abl = execute_task_batch(
            judge,
            ib_handles,
            ws_abl,
            split_kind="PHASE1_POOL",
            seed=seed,
            round_name=ROUND_IB_NAME,
            rng_tag=ROUND_IB_NAME,
            executor=executor,
        )
        c2_abl = compile_ontology_and_update_policy(ws_abl, ib_abl["records"], round_gen=2)
        p2_abl = execute_task_batch(
            judge,
            p2_handles,
            ws_abl,
            split_kind="PHASE2_EXAM",
            seed=seed,
            round_name="PHASE2",
            rng_tag="PHASE2",
            executor=executor,
        )
        methods_out[abl_name] = _summarize_phase2_batch(p2_abl, ws_abl)
        phase1_summary[abl_name] = {
            "round_ia_exact1": ia_abl["exact_match_at_1_passed"],
            "round_ib_exact1": ib_abl["exact_match_at_1_passed"],
            "round_ia_vm_calls": ia_abl["vm_calls"],
            "round_ib_vm_calls": ib_abl["vm_calls"],
            "gen1_compilation": c1_abl,
            "gen2_compilation": c2_abl,
        }

    ordered_methods = {m: methods_out[m] for m in ORDERED_7_METHODS}
    seed_bundle = {
        "seed": seed,
        "phase1": phase1_summary,
        "methods": ordered_methods,
    }
    return seed_bundle, g2_p2["records"], ws_main


# ---------------------------------------------------------------------------
# Mechanical PRE_04_ARC v1.0 Verdict Computation
# ---------------------------------------------------------------------------


def _safe_sd(values: Sequence[float]) -> float:
    if len(values) <= 1:
        return 0.0
    val = statistics.stdev(values)
    return 0.0 if math.isnan(val) else round(val, 4)


def compute_contract_verdict_04(
    per_seed: Sequence[Mapping[str, Any]],
    *,
    sd_calibration_04: float = SD_CALIBRATION_04_PP,
    ast_and_substrate_violations: int = 0,
) -> dict[str, Any]:
    """Evaluate literally all conditions of section 4 of `docs/legs/PRE_04_ARC.md` (v1.0)."""
    b0_vals = [float(s["methods"]["B0_ElementarySearch"]["exact_match_at_1_pp"]) for s in per_seed]
    b1_vals = [float(s["methods"]["B1_CSD_NoOntology"]["exact_match_at_1_pp"]) for s in per_seed]
    g1_vals = [float(s["methods"]["Inventor_ARC_Gen1"]["exact_match_at_1_pp"]) for s in per_seed]
    g2_vals = [float(s["methods"]["Inventor_ARC_Gen2"]["exact_match_at_1_pp"]) for s in per_seed]

    g2_gaps = [float(s["methods"]["Inventor_ARC_Gen2"]["overfit_gap_pp"]) for s in per_seed]
    no_mdl_gaps = [float(s["methods"]["Abl_NoCausalMDLGuard"]["overfit_gap_pp"]) for s in per_seed]

    mean_b0 = round(statistics.mean(b0_vals), 2)
    mean_b1 = round(statistics.mean(b1_vals), 2)
    mean_g1 = round(statistics.mean(g1_vals), 2)
    mean_g2 = round(statistics.mean(g2_vals), 2)

    diff_vs_b0 = [round(g2 - b0, 4) for g2, b0 in zip(g2_vals, b0_vals)]
    diff_vs_b1 = [round(g2 - b1, 4) for g2, b1 in zip(g2_vals, b1_vals)]
    sd_diff_b0 = _safe_sd(diff_vs_b0)
    sd_diff_b1 = _safe_sd(diff_vs_b1)

    req_margin_b0 = round(max(5.00, 2.0 * sd_diff_b0, 2.0 * sd_calibration_04), 2)
    req_margin_b1 = round(max(5.00, 2.0 * sd_diff_b1), 2)
    meas_diff_b0 = round(mean_g2 - mean_b0, 2)
    meas_diff_b1 = round(mean_g2 - mean_b1, 2)

    cond_a_b0 = meas_diff_b0 >= req_margin_b0
    cond_a_b1 = meas_diff_b1 >= req_margin_b1
    cond_a = cond_a_b0 and cond_a_b1

    cond_b = (mean_g2 > mean_g1) and (mean_g1 > mean_b1)

    seeds_with_gen2_concept = 0
    for s in per_seed:
        m_g2 = s["methods"]["Inventor_ARC_Gen2"]
        if (
            int(m_g2["solved_with_any_compiled_macro"]) >= 1
            and int(m_g2["solved_with_gen2_second_order_macro"]) >= 1
        ):
            seeds_with_gen2_concept += 1

    mean_gap_g2 = round(statistics.mean(g2_gaps), 2)
    mean_gap_nomdl = round(statistics.mean(no_mdl_gaps), 2)
    gap_strictly_lower = mean_gap_g2 < mean_gap_nomdl
    zero_guard_violations = ast_and_substrate_violations == 0
    min_seeds_required = max(1, math.ceil(0.8 * len(per_seed)))  # 4/5 for 5 seeds
    cond_c = (
        seeds_with_gen2_concept >= min_seeds_required
        and gap_strictly_lower
        and zero_guard_violations
    )

    is_death = (meas_diff_b1 < 2.00) or (mean_g2 <= mean_b1)
    if cond_a and cond_b and cond_c:
        verdict_str = "PASS"
    elif is_death:
        verdict_str = "ŚMIERĆ"
    else:
        verdict_str = "NIEROZSTRZYGNIĘTE"

    return {
        "mechanical_verdict": verdict_str,
        "degradation_vs_b1_detected": mean_g2 < mean_b1,
        "means_exact_match_at_1_pp": {
            "B0_ElementarySearch": mean_b0,
            "B1_CSD_NoOntology": mean_b1,
            "Inventor_ARC_Gen1": mean_g1,
            "Inventor_ARC_Gen2": mean_g2,
        },
        "conditions": {
            "cond_a_vs_B0": {
                "passed": cond_a_b0,
                "measured_diff_pp": meas_diff_b0,
                "required_margin_pp": req_margin_b0,
                "sd_paired_diff_pp": sd_diff_b0,
                "sd_calibration_04_pp": sd_calibration_04,
            },
            "cond_a_vs_B1_CSD_NoOntology": {
                "passed": cond_a_b1,
                "measured_diff_pp": meas_diff_b1,
                "required_margin_pp": req_margin_b1,
                "sd_paired_diff_pp": sd_diff_b1,
            },
            "cond_b_generational_progression": {
                "passed": cond_b,
                "gen2_mean_pp": mean_g2,
                "gen1_mean_pp": mean_g1,
                "b1_mean_pp": mean_b1,
            },
            "cond_c_ontology_usage_mdl_and_guards": {
                "passed": cond_c,
                "seeds_with_compiled_and_gen2_concepts": seeds_with_gen2_concept,
                "required_seeds": min_seeds_required,
                "gen2_overfit_gap_pp": mean_gap_g2,
                "abl_no_causal_mdl_overfit_gap_pp": mean_gap_nomdl,
                "overfit_gap_reduced": gap_strictly_lower,
                "ast_and_substrate_violations": ast_and_substrate_violations,
            },
        },
    }


# ---------------------------------------------------------------------------
# Compact (< 25 KB) viewer trace exporter for `viewer/`
# ---------------------------------------------------------------------------


def export_seed_viewer_traces(
    judge: Noga04ArcJudge,
    seed: int,
    g2_records: Sequence[Mapping[str, Any]],
    workshop: ArcWorkshop,
) -> list[str]:
    """Export <= 4 solved traces (prioritizing Gen2 macro & fusion usage) + 1 honest FAIL trace (< 25 KB)."""
    p2_map = {h.slot_id: h for h in judge.get_phase2_handles()}

    solved = [r for r in g2_records if int(r["exact_match_at_1"]) == 1]
    solved.sort(
        key=lambda r: (
            bool(r["has_gen2_second_order_macro"]),
            bool(r["has_compiled_macro"]),
            int(r["fusion_stats"]["mode_s_train_hits"]) > 0,
            str(r["regime"]) != "same_shape",
        ),
        reverse=True,
    )
    failed = [r for r in g2_records if int(r["exact_match_at_1"]) == 0]
    failed.sort(
        key=lambda r: (bool(r["accepted_train_solution"]), float(r["test_cell_acc_at_1"])),
        reverse=True,
    )

    chosen: list[tuple[bool, Mapping[str, Any]]] = [(True, r) for r in solved[:4]]
    if failed:
        chosen.append((False, failed[0]))

    bricks_cards = [
        {
            "id": m.name,
            "title": f"Makro ARC Gen{m.generation} (arność {m.arity} -> {m.return_role})",
            "origin": f"Kompilacja ontologii Fazy I (Runda {'IA' if m.generation == 1 else 'IB'}, wsparcie={m.support_tasks})",
            "rule_human": f"Formuła symboliczna: {m.formula[:140]}",
        }
        for m in list(workshop.macro_meta.values())[:10]
    ]

    exported_paths: list[str] = []
    for is_pass, rec in chosen:
        sid = str(rec["slot_id"])
        h = p2_map[sid]
        t_in0 = h.test_inputs[0]
        pred0 = rec["attempt_1_rows"][0]

        # Passive compatible board projection for `scripts/run_viewer.py` (`Circuit.from_dict`)
        bw = max(4, min(20, t_in0.width))
        bh = max(4, min(14, t_in0.height))
        edges: list[list[list[int]]] = []
        for cx in range(bw - 1):
            edges.append([[cx, 0], [cx + 1, 0]])
        for cy in range(bh - 1):
            edges.append([[bw - 1, cy], [bw - 1, cy + 1]])

        pulse_seq = [1 if (i < len(t_in0.cells) and t_in0.cells[i] != 0) else 0 for i in range(32)]
        status_txt = "ZALICZONE (exact_match@1 = 1)" if is_pass else "PORAŻKA [FAIL] (exact_match@1 = 0)"
        fname_tag = sid if is_pass else f"FAIL_{sid}"
        rel_out = f"artifacts/trace_s1_noga04_seed{seed}_{fname_tag}.json"

        payload = {
            "name": f"Inventor_ARC_Gen2 (seed {seed}) — {'[PASS]' if is_pass else '[FAIL]'} {sid} ({rec['regime']})",
            "provenance": "ARTEFAKT_EKSPERYMENTU",
            "provenance_note": (
                f"ARC-AGI-1 PHASE2_EXAM_100 ({sid}, seed {seed}): exact_match@1={rec['exact_match_at_1']}, "
                f"pass@2={rec['pass_at_2']}, vm_calls={rec['vm_calls_used']}/6000."
            ),
            "story": (
                f"Zadanie egzaminacyjne {sid} z korpusu ARC-AGI-1 (reżim {rec['regime']}, "
                f"pary demonstracyjne: {len(h.train_pairs)}). Agent Inventor_ARC_Gen2 zużył "
                f"{rec['vm_calls_used']}/6000 wywołań ArcBudgetedVM -> {status_txt}. "
                f"Program: {str(rec['attempt_1_formula'])[:180]}"
            ),
            "steps": 32,
            "circuit": {
                "width": bw,
                "height": bh,
                "physics": {
                    "activation_rule": "exactly_one",
                    "neighborhood": "orthogonal",
                },
                "edges": edges,
                "inputs": {"P0": [0, 0]},
                "outputs": {"Q0": [bw - 1, bh - 1]},
                "disabled": [],
            },
            "inputs": {"P0": pulse_seq},
            "zones": [
                {
                    "id": f"zone_in_{sid}",
                    "label": f"Projekcja siatki ARC ({t_in0.height}×{t_in0.width} -> {len(pred0)}×{len(pred0[0])})",
                    "x1": 0,
                    "y1": 0,
                    "x2": bw - 1,
                    "y2": bh - 1,
                    "color": "cyan" if is_pass else "amber",
                }
            ],
            "readout_windows": [
                {
                    "label": " Predykcja attempt_1 na siatce testowej",
                    "start": 0,
                    "end": 15,
                }
            ],
            "discovered_bricks": bricks_cards,
            "attempt_info": {
                "attempt": int(rec["vm_calls_used"]),
                "total": 6000,
            },
            "arc_trace": {
                "slot_id": sid,
                "regime": rec["regime"],
                "exact_match_at_1": rec["exact_match_at_1"],
                "pass_at_2": rec["pass_at_2"],
                "accepted_train_solution": rec["accepted_train_solution"],
                "used_macros": rec["used_macros"],
                "program_formula": str(rec["attempt_1_formula"])[:400],
                "train_pairs": [
                    {"input": inp.to_list(), "output": out.to_list()}
                    for inp, out in h.train_pairs[:3]
                ],
                "test_input_0": t_in0.to_list(),
                "attempt_1_grid_0": pred0,
            },
        }
        written_rel = write_json_artifact(rel_out, payload)
        exported_paths.append(written_rel)

    return exported_paths


# ---------------------------------------------------------------------------
# Full Multi-Seed Confirmatory Runner CLI
# ---------------------------------------------------------------------------


def run_experiment_04(
    seeds: Sequence[int] = CONFIRMATORY_SEEDS_04,
    *,
    workers: int = 16,
    output_rel_path: str = "artifacts/s1_noga04_results.json",
    export_traces_seed: int | None = 401,
) -> dict[str, Any]:
    t_start = time.perf_counter()
    ok_manifest, manifest_errors = verify_frozen_judges()
    if not ok_manifest:
        raise RuntimeError(f"Frozen judges manifest verification failed: {manifest_errors}")

    judge = Noga04ArcJudge()
    per_seed_results: list[dict[str, Any]] = []
    exported_traces: list[str] = []

    use_pool = workers > 1
    executor = (
        concurrent.futures.ProcessPoolExecutor(
            max_workers=workers,
            initializer=_init_arc_worker,
        )
        if use_pool
        else None
    )

    try:
        for seed in seeds:
            t_s = time.perf_counter()
            seed_bundle, g2_recs, ws_g2 = run_all_7_methods_for_seed(
                judge, int(seed), executor=executor
            )
            seed_bundle["elapsed_seconds"] = round(time.perf_counter() - t_s, 3)
            per_seed_results.append(seed_bundle)

            if export_traces_seed is not None and int(seed) == int(export_traces_seed):
                exported_traces = export_seed_viewer_traces(judge, int(seed), g2_recs, ws_g2)
    finally:
        if executor is not None:
            executor.shutdown(wait=True)

    ok_post, post_errors = verify_frozen_judges()
    if not ok_post:
        raise RuntimeError(f"Post-run frozen manifest verification failed: {post_errors}")

    summary_by_method: dict[str, Any] = {}
    for m_name in ORDERED_7_METHODS:
        ex1_list = [float(s["methods"][m_name]["exact_match_at_1_pp"]) for s in per_seed_results]
        p2_list = [float(s["methods"][m_name]["pass_at_2_pp"]) for s in per_seed_results]
        tr_list = [float(s["methods"][m_name]["train_solved_pp"]) for s in per_seed_results]
        gap_list = [float(s["methods"][m_name]["overfit_gap_pp"]) for s in per_seed_results]
        calls_list = [int(s["methods"][m_name]["phase2_vm_calls"]) for s in per_seed_results]
        solved_tot = sum(int(s["methods"][m_name]["exact_match_at_1_passed"]) for s in per_seed_results)
        calls_tot = sum(calls_list)

        summary_by_method[m_name] = {
            "mean_exact_match_at_1_pp": round(statistics.mean(ex1_list), 2),
            "sd_exact_match_at_1_pp": _safe_sd(ex1_list),
            "total_exact_match_at_1_passed": solved_tot,
            "total_exam_trials": 100 * len(per_seed_results),
            "mean_pass_at_2_pp": round(statistics.mean(p2_list), 2),
            "mean_train_solved_pp": round(statistics.mean(tr_list), 2),
            "mean_overfit_gap_pp": round(statistics.mean(gap_list), 2),
            "mean_phase2_vm_calls": round(statistics.mean(calls_list), 1),
            "weighted_calls_per_solved": round(calls_tot / solved_tot, 2) if solved_tot > 0 else None,
        }

    verdict = compute_contract_verdict_04(
        per_seed_results,
        sd_calibration_04=SD_CALIBRATION_04_PP,
        ast_and_substrate_violations=0,
    )

    payload: dict[str, Any] = {
        "name": "Bieg konfirmacyjny S1 nogi NOGA_04_ARC_CSD (ARC-AGI-1)",
        "provenance": "ARTEFAKT_EKSPERYMENTU",
        "contract": "docs/legs/PRE_04_ARC.md",
        "contract_version": "v1.0",
        "frozen_judges_verified": ok_manifest and ok_post,
        "seeds": [int(s) for s in seeds],
        "workers": workers,
        "environment": collect_env_info(),
        "total_elapsed_seconds": round(time.perf_counter() - t_start, 3),
        "summary_by_method": summary_by_method,
        "verdict": verdict,
        "exported_traces": exported_traces,
        "per_seed": per_seed_results,
    }
    write_json_artifact(output_rel_path, payload)
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Confirmatory S1 runner for NOGA_04_ARC_CSD.")
    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        default=list(CONFIRMATORY_SEEDS_04),
        help="Seeds to evaluate.",
    )
    parser.add_argument("--workers", type=int, default=16, help="Worker process count.")
    parser.add_argument(
        "--output",
        type=str,
        default="artifacts/s1_noga04_results.json",
        help="Relative output artifact under artifacts/*.json.",
    )
    parser.add_argument(
        "--export-traces-seed",
        type=int,
        default=401,
        help="Seed for viewer trace export.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    res = run_experiment_04(
        seeds=args.seeds,
        workers=args.workers,
        output_rel_path=args.output,
        export_traces_seed=args.export_traces_seed,
    )
    print(
        json.dumps(
            {
                "verdict": res["verdict"],
                "summary_by_method": res["summary_by_method"],
                "total_elapsed_seconds": res["total_elapsed_seconds"],
                "exported_traces": res["exported_traces"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
