"""Unified experiment runner for all 5 NOGA_01_HRA variants and viewer trace exporter.

Methods (strict budget and search-operator parity per PRE_01_HRA.md v1.0):
  1. B0_ScratchSearch  (empty library, full budget on BaseGraphSearch)
  2. B1_RawTraceLib    (Phase I raw subgraphs + linear GF(2) predictor only)
  3. Abl_NoExapt       (enable_exapt=False, enable_residual=True)
  4. Abl_NoResidual    (enable_exapt=True, enable_residual=False)
  5. Inventor_HRA      (enable_exapt=True, enable_residual=True)
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from inventor.adapter import OperatorRegistry, TaskBoardAdapter  # noqa: E402
from inventor.base_search import BaseGraphSearch  # noqa: E402
from inventor.composer import synthesize_program_dags  # noqa: E402
from inventor.hra_discovery import (  # noqa: E402
    record_raw_trace_for_b1,
    run_engine_a_hankel_exaptation,
    run_engine_b_residual_discovery,
)
from inventor.library import OperatorLibrary  # noqa: E402
from inventor.router import route_and_verify_programs  # noqa: E402
from judges.integrity import verify_frozen_judges  # noqa: E402
from judges.noga01_hra_judge import (  # noqa: E402
    CONFIRMATORY_SEEDS,
    PHASE1_NAME,
    PHASE1_TASK_IDS,
    PHASE2_NAME,
    PHASE2_TASK_IDS,
    BudgetedSimulator,
    Noga01HraJudge,
    TaskHandle,
)
from scripts.env_info import collect_env_info  # noqa: E402
from sim.grid import Circuit, PhysicsConfig  # noqa: E402


@dataclass(frozen=True, slots=True)
class MethodConfig:
    name: str
    mode: str  # "b0" | "b1" | "hra"
    enable_exapt: bool
    enable_residual: bool


ALL_METHODS: tuple[MethodConfig, ...] = (
    MethodConfig("B0_ScratchSearch", "b0", enable_exapt=False, enable_residual=False),
    MethodConfig("B1_RawTraceLib", "b1", enable_exapt=False, enable_residual=False),
    MethodConfig("Abl_NoExapt", "hra", enable_exapt=False, enable_residual=True),
    MethodConfig("Abl_NoResidual", "hra", enable_exapt=True, enable_residual=False),
    MethodConfig("Inventor_HRA", "hra", enable_exapt=True, enable_residual=True),
)


def _relocate_raw_trace_for_b1(
    adapter: TaskBoardAdapter,
    library: OperatorLibrary,
) -> list[Circuit]:
    """B1_RawTraceLib: rank stored Phase I subgraphs by linear GF(2) convolution on public_cases."""
    if not library.raw_traces or not adapter.input_ports or not adapter.output_ports:
        return []
    in_port = adapter.input_ports[0]
    out_port = adapter.output_ports[0]
    cases = adapter.public_cases

    scored: list[tuple[float, int]] = []
    for idx, entry in enumerate(library.raw_traces):
        preds = [
            {
                q: entry.predict_linear(c["inputs"][in_port]) if q == out_port else [0] * adapter.steps
                for q in adapter.output_ports
            }
            for c in cases
        ]
        _, acc, _ = adapter.check_case_set(cases, preds)
        scored.append((acc, idx))

    scored.sort(reverse=True)
    seeds: list[Circuit] = []
    w, h = adapter.width, adapter.height
    dst_in = adapter.inputs[in_port]

    for _, idx in scored[:2]:
        entry = library.raw_traces[idx]
        dx = dst_in[0] - entry.in_anchor[0]
        dy = dst_in[1] - entry.in_anchor[1]
        shifted = adapter.empty_circuit()
        for (ux, uy), (vx, vy) in entry.edges:
            nu = (ux + dx, uy + dy)
            nv = (vx + dx, vy + dy)
            if 0 <= nu[0] < w and 0 <= nu[1] < h and 0 <= nv[0] < w and 0 <= nv[1] < h:
                shifted.add_edge(nu, nv)
        if shifted.edges:
            seeds.append(shifted)
    return seeds


class InventorAgent:
    """Single-seed agent instance starting strictly with an empty OperatorLibrary."""

    def __init__(self, config: MethodConfig, seed: int) -> None:
        self.config = config
        self.seed = seed
        self.rng = random.Random(seed)
        self.library = OperatorLibrary()
        self.registry = OperatorRegistry()
        self.base_search = BaseGraphSearch(self.registry)

    def solve_phase1_task(
        self,
        handle: TaskHandle,
        budgeted_sim: BudgetedSimulator,
    ) -> tuple[Circuit, dict[str, Any]]:
        """Solve one Phase I warmup task and run allowed curiosity engines inside remaining budget."""
        adapter = TaskBoardAdapter(handle, budgeted_sim)
        task_rng = random.Random(self.rng.randrange(1 << 30))
        high_indeg_pool: list[Circuit] = []

        # 1) Solve the Phase I task via shared BaseGraphSearch (keep small headroom if HRA enabled)
        search_cap = (
            max(1, adapter.max_sim_calls - 60)
            if self.config.mode == "hra"
            else adapter.max_sim_calls
        )
        circuit, pub_passed, search_meta = self.base_search.search(
            adapter,
            task_rng,
            max_budget_to_use=search_cap,
            collect_high_indegree_pool=high_indeg_pool if self.config.enable_residual else None,
        )

        discovery_log: dict[str, Any] = {}
        # 2) Post-solve curiosity strictly paid out of the SAME BudgetedSimulator
        if self.config.mode == "b1" and pub_passed:
            discovery_log["b1_raw_trace"] = record_raw_trace_for_b1(adapter, circuit, self.library)
        elif self.config.mode == "hra":
            if self.config.enable_exapt and pub_passed:
                discovery_log["engine_a_exapt"] = run_engine_a_hankel_exaptation(
                    adapter, circuit, self.library, task_rng
                )
            if self.config.enable_residual and not self.library.has_inhibit():
                discovery_log["engine_b_residual"] = run_engine_b_residual_discovery(
                    adapter, self.library, task_rng, high_indegree_pool=high_indeg_pool
                )

        return circuit, {
            "search": search_meta,
            "discovery": discovery_log,
            "sim_calls_used": adapter.sim_calls,
            "zones": [],
        }

    def solve_phase2_task(
        self,
        handle: TaskHandle,
        budgeted_sim: BudgetedSimulator,
    ) -> tuple[Circuit, dict[str, Any]]:
        """Solve one Phase II exam task using strictly the current OperatorLibrary + BaseGraphSearch."""
        adapter = TaskBoardAdapter(handle, budgeted_sim)
        task_rng = random.Random(self.rng.randrange(1 << 30))

        if self.config.mode == "b0":
            circuit, pub_passed, search_meta = self.base_search.search(adapter, task_rng)
            return circuit, {
                "strategy": "base_search",
                "public_passed": pub_passed,
                "search": search_meta,
                "sim_calls_used": adapter.sim_calls,
                "zones": [],
            }

        if self.config.mode == "b1":
            initial_seeds = _relocate_raw_trace_for_b1(adapter, self.library)
            circuit, pub_passed, search_meta = self.base_search.search(
                adapter, task_rng, initial_circuits=initial_seeds
            )
            return circuit, {
                "strategy": "b1_raw_trace_plus_base_search",
                "raw_seeds_tried": len(initial_seeds),
                "public_passed": pub_passed,
                "search": search_meta,
                "sim_calls_used": adapter.sim_calls,
                "zones": [],
            }

        # HRA / Ablation mode: compositional DAG synthesis + planar 2D routing, then BaseGraphSearch fallback
        programs = synthesize_program_dags(adapter, self.library)
        routed = route_and_verify_programs(programs, adapter, task_rng, self.registry)
        if routed is not None and routed.passed:
            return routed.circuit, {
                "strategy": "compositional_dag_router",
                "programs_synthesized": len(programs),
                "routing_attempts": routed.attempts,
                "public_passed": True,
                "sim_calls_used": adapter.sim_calls,
                "zones": routed.zones,
            }

        fallback_seeds = [routed.circuit] if routed is not None else None
        circuit, pub_passed, search_meta = self.base_search.search(
            adapter, task_rng, initial_circuits=fallback_seeds
        )
        return circuit, {
            "strategy": "dag_fallback_base_search",
            "programs_synthesized": len(programs),
            "routing_attempts": routed.attempts if routed is not None else 0,
            "public_passed": pub_passed,
            "search": search_meta,
            "sim_calls_used": adapter.sim_calls,
            "zones": [],
        }


def run_single_seed_for_method(
    judge: Noga01HraJudge,
    config: MethodConfig,
    seed: int,
    *,
    capture_circuits: bool = False,
) -> dict[str, Any]:
    """Run Phase I + Phase II for one (method, seed) pair starting from empty library."""
    t0 = time.perf_counter()
    agent = InventorAgent(config, seed)
    assert len(agent.library) == 0, "Library MUST start strictly empty at seed start."

    phase1_records: dict[str, Any] = {}
    phase2_records: dict[str, Any] = {}
    captured: dict[str, dict[str, Any]] = {}

    p1_passed = 0
    p1_calls = 0
    for tid in PHASE1_TASK_IDS:
        handle = judge.get_task_handle(tid)
        sim = judge.make_budgeted_simulator(tid)
        circuit, meta = agent.solve_phase1_task(handle, sim)
        verdict = judge.submit(tid, circuit, sim_calls_used=sim.sim_calls)
        p1_passed += verdict.passed
        p1_calls += sim.sim_calls
        phase1_records[tid] = {
            "passed": verdict.passed,
            "public_passed": verdict.public_passed,
            "hidden_passed": verdict.hidden_passed,
            "matched_delta": verdict.matched_delta,
            "sim_calls_used": sim.sim_calls,
            "edge_count": len(circuit.edges),
            "discovery": meta.get("discovery", {}),
        }

    library_after_phase1 = agent.library.to_summary_dict()
    discovered_both = bool(agent.library.has_memory_ge6() and agent.library.has_inhibit())

    p2_passed = 0
    p2_calls = 0
    for tid in PHASE2_TASK_IDS:
        handle = judge.get_task_handle(tid)
        sim = judge.make_budgeted_simulator(tid)
        circuit, meta = agent.solve_phase2_task(handle, sim)
        verdict = judge.submit(tid, circuit, sim_calls_used=sim.sim_calls)
        p2_passed += verdict.passed
        p2_calls += sim.sim_calls
        phase2_records[tid] = {
            "family": verdict.family,
            "passed": verdict.passed,
            "public_passed": verdict.public_passed,
            "hidden_passed": verdict.hidden_passed,
            "matched_delta": verdict.matched_delta,
            "sim_calls_used": sim.sim_calls,
            "max_sim_calls": handle.max_sim_calls,
            "edge_count": len(circuit.edges),
            "strategy": meta.get("strategy", ""),
        }
        if capture_circuits:
            captured[tid] = {
                "circuit": circuit,
                "handle": handle,
                "verdict": verdict,
                "sim_calls_used": sim.sim_calls,
                "zones": meta.get("zones", []),
                "viewer_bricks": agent.library.to_viewer_bricks(),
            }

    p1_pct = round(100.0 * p1_passed / len(PHASE1_TASK_IDS), 2)
    p2_pct = round(100.0 * p2_passed / len(PHASE2_TASK_IDS), 2)

    out: dict[str, Any] = {
        "method": config.name,
        "seed": seed,
        "phase1_passed": p1_passed,
        "phase1_total": len(PHASE1_TASK_IDS),
        "phase1_pass_rate_pp": p1_pct,
        "phase1_sim_calls": p1_calls,
        "phase2_passed": p2_passed,
        "phase2_total": len(PHASE2_TASK_IDS),
        "phase2_pass_rate_pp": p2_pct,
        "phase2_sim_calls": p2_calls,
        "discovered_memory_ge6": agent.library.has_memory_ge6(),
        "discovered_inhibit": agent.library.has_inhibit(),
        "discovered_both_bricks": discovered_both,
        "library_after_phase1": library_after_phase1,
        "operator_stats": agent.registry.to_dict(),
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "phase1_tasks": phase1_records,
        "phase2_tasks": phase2_records,
    }
    if capture_circuits:
        out["_captured"] = captured
    return out


def _export_viewer_traces_seed101(
    captured: dict[str, dict[str, Any]],
    artifacts_dir: Path,
) -> list[str]:
    """Export compact (<25 KB) viewer-ready traces from seed 101 (successes + any failure)."""
    target_map = {
        "E1_3_mem12_reset": ("trace_s1_seed101_E1_3.json", 12),
        "E2_4_demux": ("trace_s1_seed101_E2_4.json", 12),
        "E3_3_masked_mem8_with_reset": ("trace_s1_seed101_E3_3.json", 8),
        "E3_4_switched_mem8_demux": ("trace_s1_seed101_E3_4.json", 8),
    }
    exported: list[str] = []

    def _pick_representative_case(handle: TaskHandle) -> dict[str, Any]:
        primary_port = next(iter(handle.inputs.keys()))
        best_case = handle.public_cases[-1]
        best_rank: tuple[int, int, int, int] = (-1, -1, -1, -1)
        for idx, c in enumerate(handle.public_cases):
            primary_seq = c["inputs"][primary_port]
            primary_ones = sum(primary_seq)
            has_primary = 1 if primary_ones > 0 else 0
            # Prefer a visually rich mixed bit pattern (both 0s and 1s in the opening window)
            window_12 = primary_seq[:12]
            is_mixed = 1 if (any(window_12) and not all(window_12)) else 0
            active_ports = sum(1 for seq in c["inputs"].values() if any(seq))
            preferred_kind = 1 if c["kind"] in ("reset", "switch", "mute", "stream") else 0
            # Prefer non-trivial patterns over all-ones when both ports are active
            rank = (has_primary, preferred_kind, active_ports, is_mixed)
            if rank > best_rank or (rank == best_rank and idx == 0 and c["kind"] == "stream"):
                best_rank = rank
                best_case = c
        return best_case

    def _build_readout_windows(
        matched_delta: dict[str, int] | None,
        window_len: int,
        steps: int,
    ) -> list[dict[str, Any]]:
        if not matched_delta:
            return []
        delta = min(matched_delta.values())
        windows: list[dict[str, Any]] = []
        for lap in range(3):
            start = delta + lap * window_len
            end = start + window_len - 1
            if end >= steps:
                break
            windows.append({"label": f"Okrążenie {lap + 1}", "start": start, "end": end})
        return windows

    def _write_trace(tid: str, filename: str, window_len: int) -> None:
        item = captured[tid]
        handle: TaskHandle = item["handle"]
        circuit: Circuit = item["circuit"]
        verdict = item["verdict"]
        rep_case = _pick_representative_case(handle)
        readout_windows = _build_readout_windows(
            verdict.matched_delta, window_len, handle.steps
        )

        payload: dict[str, Any] = {
            "name": f"Inventor-HRA (seed 101) — {tid}",
            "provenance": "ARTEFAKT_EKSPERYMENTU",
            "provenance_note": (
                f"Wynik biegu konfirmacyjnego S1 (seed 101): passed={verdict.passed}, "
                f"sim_calls={item['sim_calls_used']}/{handle.max_sim_calls}, "
                f"case={rep_case['case_id']}."
            ),
            "story": (
                f"Zadanie {tid} ({handle.width}x{handle.height}, rodzina {verdict.family}). "
                f"Agent Inventor-HRA zużył {item['sim_calls_used']} z {handle.max_sim_calls} wywołań symulatora "
                f"i uzyskał werdykt Sędziego: {'ZALICZONE (1/1)' if verdict.passed == 1 else 'NIEZALICZONE (0/1)'} "
                f"(status testów ukrytych: {'PASS' if verdict.hidden_passed else 'FAIL'})."
            ),
            "circuit": circuit.to_dict(),
            "inputs": {k: list(v) for k, v in rep_case["inputs"].items()},
            "zones": item["zones"],
            "readout_windows": readout_windows,
            "discovered_bricks": item["viewer_bricks"],
            "attempt_info": {
                "attempt": item["sim_calls_used"],
                "total": handle.max_sim_calls,
            },
        }
        out_path = artifacts_dir / filename
        out_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        exported.append(f"artifacts/{filename}")

    for tid, (fname, wlen) in target_map.items():
        if tid in captured:
            _write_trace(tid, fname, wlen)

    # Honest demo rule: if ANY Phase II task on seed 101 failed, export its failure trace too
    for tid in PHASE2_TASK_IDS:
        if tid in captured and captured[tid]["verdict"].passed == 0:
            _write_trace(tid, f"trace_s1_seed101_FAIL_{tid}.json", 8)

    return exported


def run_benchmark_suite(
    seeds: tuple[int, ...] = CONFIRMATORY_SEEDS,
    methods: tuple[MethodConfig, ...] = ALL_METHODS,
    *,
    output_path: Path | None = None,
    export_seed101_traces: bool = False,
) -> dict[str, Any]:
    """Run all specified methods on all specified seeds and evaluate PRE_01_HRA thresholds."""
    ok_manifest, manifest_errors = verify_frozen_judges(REPO_ROOT)
    if not ok_manifest:
        raise RuntimeError(f"Frozen judge integrity check FAILED: {manifest_errors}")

    t_all = time.perf_counter()
    judge = Noga01HraJudge()

    # Load frozen S0 calibration SD if available
    s0_cal_path = REPO_ROOT / "artifacts" / "s0_judge_calibration.json"
    s0_sd_cal = 0.0
    if s0_cal_path.is_file():
        s0_data = json.loads(s0_cal_path.read_text(encoding="utf-8"))
        s0_sd_cal = float(s0_data.get("noise_calibration", {}).get("sd_calibration_pp", 0.0))

    method_results: dict[str, dict[str, Any]] = {}
    exported_traces: list[str] = []

    for cfg in methods:
        seed_runs: list[dict[str, Any]] = []
        for seed in seeds:
            capture = bool(export_seed101_traces and cfg.name == "Inventor_HRA" and seed == 101)
            run_rec = run_single_seed_for_method(judge, cfg, seed, capture_circuits=capture)
            if capture and "_captured" in run_rec:
                exported_traces = _export_viewer_traces_seed101(
                    run_rec.pop("_captured"), REPO_ROOT / "artifacts"
                )
            seed_runs.append(run_rec)
            print(
                f"[{cfg.name} | seed={seed}] P1={run_rec['phase1_passed']}/4 "
                f"({run_rec['phase1_pass_rate_pp']:.1f}%), "
                f"P2={run_rec['phase2_passed']}/12 ({run_rec['phase2_pass_rate_pp']:.2f}%), "
                f"both_bricks={run_rec['discovered_both_bricks']}, "
                f"calls={run_rec['phase1_sim_calls']}+{run_rec['phase2_sim_calls']}, "
                f"t={run_rec['elapsed_seconds']}s",
                flush=True,
            )

        p1_rates = [r["phase1_pass_rate_pp"] for r in seed_runs]
        p2_rates = [r["phase2_pass_rate_pp"] for r in seed_runs]
        both_count = sum(1 for r in seed_runs if r["discovered_both_bricks"])
        mem_count = sum(1 for r in seed_runs if r["discovered_memory_ge6"])
        inh_count = sum(1 for r in seed_runs if r["discovered_inhibit"])

        method_results[cfg.name] = {
            "phase1_mean_pp": round(statistics.mean(p1_rates), 2),
            "phase1_sd_pp": round(statistics.stdev(p1_rates), 4) if len(p1_rates) > 1 else 0.0,
            "phase2_mean_pp": round(statistics.mean(p2_rates), 2),
            "phase2_sd_pp": round(statistics.stdev(p2_rates), 4) if len(p2_rates) > 1 else 0.0,
            "phase2_per_seed_pp": p2_rates,
            "discovered_memory_ge6_seeds": mem_count,
            "discovered_inhibit_seeds": inh_count,
            "discovered_both_bricks_seeds": both_count,
            "total_seeds": len(seed_runs),
            "per_seed": seed_runs,
        }

    # Mechanical contract verdict per PRE_01_HRA.md v1.0
    verdict_block: dict[str, Any] = {}
    if all(m in method_results for m in ("Inventor_HRA", "B0_ScratchSearch", "B1_RawTraceLib")):
        hra_rates = method_results["Inventor_HRA"]["phase2_per_seed_pp"]
        b0_rates = method_results["B0_ScratchSearch"]["phase2_per_seed_pp"]
        b1_rates = method_results["B1_RawTraceLib"]["phase2_per_seed_pp"]

        diff_b0 = [round(a - b, 4) for a, b in zip(hra_rates, b0_rates)]
        diff_b1 = [round(a - b, 4) for a, b in zip(hra_rates, b1_rates)]

        mean_diff_b0 = round(statistics.mean(diff_b0), 2)
        mean_diff_b1 = round(statistics.mean(diff_b1), 2)
        sd_diff_b0 = round(statistics.stdev(diff_b0), 4) if len(diff_b0) > 1 else 0.0
        sd_diff_b1 = round(statistics.stdev(diff_b1), 4) if len(diff_b1) > 1 else 0.0

        min_advantage = min(mean_diff_b0, mean_diff_b1)
        pass_margin_s0 = max(25.0, round(2.0 * s0_sd_cal, 2))
        pass_margin_paired = max(25.0, round(2.0 * max(s0_sd_cal, sd_diff_b0, sd_diff_b1), 2))

        both_seeds = method_results["Inventor_HRA"]["discovered_both_bricks_seeds"]
        cond_a = min_advantage >= pass_margin_s0
        cond_a_paired_strict = min_advantage >= pass_margin_paired
        cond_b = both_seeds >= 4 if len(seeds) == 5 else both_seeds == len(seeds)

        if min_advantage < 0.0:
            contract_verdict = "ŚMIERĆ (DEGRADACJA)"
        elif min_advantage < 12.5:
            contract_verdict = "ŚMIERĆ"
        elif cond_a and cond_b:
            contract_verdict = "PASS"
        else:
            contract_verdict = "NIEROZSTRZYGNIĘTE"

        verdict_block = {
            "contract": "docs/legs/PRE_01_HRA.md (v1.0)",
            "s0_sd_calibration_pp": s0_sd_cal,
            "frozen_pass_margin_pp": pass_margin_s0,
            "strict_paired_pass_margin_pp": pass_margin_paired,
            "paired_diff_hra_minus_b0_pp": diff_b0,
            "paired_diff_hra_minus_b1_pp": diff_b1,
            "mean_advantage_over_b0_pp": mean_diff_b0,
            "sd_diff_over_b0_pp": sd_diff_b0,
            "mean_advantage_over_b1_pp": mean_diff_b1,
            "sd_diff_over_b1_pp": sd_diff_b1,
            "min_advantage_over_baselines_pp": round(min_advantage, 2),
            "condition_a_margin_met": cond_a,
            "condition_a_paired_strict_met": cond_a_paired_strict,
            "condition_b_discovery_4_of_5_met": cond_b,
            "discovered_both_bricks_seeds": f"{both_seeds}/{len(seeds)}",
            "mechanical_verdict": contract_verdict,
        }

    artifact: dict[str, Any] = {
        "name": "Wyniki eksperymentu S1 NOGA_01_HRA",
        "provenance": "ARTEFAKT_EKSPERYMENTU",
        "contract": "docs/legs/PRE_01_HRA.md",
        "contract_version": "v1.0",
        "seeds": list(seeds),
        "judges_manifest_verified": ok_manifest,
        "total_elapsed_seconds": round(time.perf_counter() - t_all, 3),
        "environment": collect_env_info(REPO_ROOT),
        "methods": method_results,
        "verdict": verdict_block,
        "exported_viewer_traces": exported_traces,
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(artifact, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return artifact


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Runner eksperymentu NOGA_01_HRA (S1).")
    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        default=[7],
        help="Lista ziaren (domyślnie dev seed 7; dla konfirmacji: 101 102 103 104 105).",
    )
    parser.add_argument(
        "--methods",
        nargs="+",
        default=[m.name for m in ALL_METHODS],
        help="Lista nazw metod do uruchomienia.",
    )
    parser.add_argument("--output", type=Path, default=None, help="Ścieżka zapisu pliku JSON.")
    parser.add_argument(
        "--export-seed101-traces",
        action="store_true",
        help="Eksportuj ślady z ziarna 101 dla Inventor_HRA do artifacts/ dla wizualizatora.",
    )
    args = parser.parse_args(argv)

    cfg_map = {m.name: m for m in ALL_METHODS}
    selected = tuple(cfg_map[name] for name in args.methods)
    result = run_benchmark_suite(
        seeds=tuple(args.seeds),
        methods=selected,
        output_path=args.output,
        export_seed101_traces=args.export_seed101_traces,
    )
    if result.get("verdict"):
        print(json.dumps(result["verdict"], indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
