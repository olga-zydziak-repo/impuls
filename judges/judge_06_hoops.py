"""Frozen S0/S1 Judge, Split Manager, Godel-MDL Gate, and Confirm Blocker for NOGA_06_HOOPS_RSI.

Contract: docs/legs/PRE_06_HOOPS_RSI.md (v1.0 — RATYFIKOWANY 2026-12-28).

Modes:
  --calibrate-s0 [--freeze-s0] [--workers N]
      Builds/verifies deterministic splits (DEV06_CALIB_30 + POOL05_80_20, seed=202606),
      runs S0.1 (B1_Flat on DEV_CALIB_20 == 1/20 and DEV06_CALIB_30 reference + AST guard check),
      S0.2 (positive Godel-MDL gate control on 6 synthetic tasks with >= 2x op reduction),
      S0.3 (negative control: permuted (X,Y), injected val regression rollback, CausalMDLGuard memorizer),
      S0.4 (5-seed [61..65] sigma_seed calibration of B1_Flat on POOL05_TRAIN_100),
      saves artifacts/s0_noga06_calibration.json, and with --freeze-s0 writes FROZEN_MANIFEST_06.json
      plus appends judge_06_hoops.py to FROZEN_MANIFEST.json without touching any prior 15 entries.
      HARD BLOCK: allow_exam_access=False -> exam05_runs_executed == 0.
  --verify-s0
      Read-only verification of FROZEN_MANIFEST.json, FROZEN_MANIFEST_06.json,
      4-way dataset disjointness, and S0 calibration artifact.
  --confirm --i-acknowledge-single-shot-exam05
      Strictly blocked until S0 PASS, >= 2 clean DEV06_CALIB_30 artifacts on seeds [61, 62]
      passing all §5 preconditions, 0 AST violations, and explicit single-shot flag.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import importlib
import json
import math
import random
import statistics
import time
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from inventor.oie.contract import (
    BatchState,
    BitGrid,
    BudgetCounter,
    SupervisedBatchContract,
)
from inventor.oie.ir import SkillNode, X_NODE, execute_skill, prim
from inventor.oie.mdl_guard import CausalMDLGuard
from inventor.oie.rewrite import RewriteEngine, discover_algebraic_rewrite_rules
from inventor.oie.search import run_oie_search
from judges.integrity import canonical_sha256, verify_frozen_judges
from judges.judge_05_oie import (
    _load_dev_calib_20,
    _load_oie05_bundle_strict,
    evaluate_expr_on_test_pairs,
    run_s0_negative_control,
    verify_full_oie05_manifest,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
PRIOR_220_BUNDLE_PATH = REPO_ROOT / "judges" / "_arc_agi_1_frozen_220.bin"
OIE05_BUNDLE_PATH = REPO_ROOT / "judges" / "_arc_agi_1_oie05_frozen_200.bin"
DEV30_BUNDLE_PATH = REPO_ROOT / "judges" / "_arc_agi_1_hoops06_dev30.bin"
SPLITS_JSON_PATH = REPO_ROOT / "judges" / "hoops06_splits.json"
MANIFEST_05_PATH = REPO_ROOT / "judges" / "FROZEN_MANIFEST.json"
MANIFEST_06_PATH = REPO_ROOT / "judges" / "FROZEN_MANIFEST_06.json"
S0_CALIBRATION_06_PATH = REPO_ROOT / "artifacts" / "s0_noga06_calibration.json"
CONFIRM_RESULTS_06_PATH = REPO_ROOT / "artifacts" / "s1_noga06_results.json"
RAW_ARC_TRAINING_DIR = REPO_ROOT / "raw_archives" / "arc_agi_1" / "data" / "training"

DEV30_BUNDLE_MAGIC = b"HP06\x00"
HOOPS06_SPLIT_SEED = 202606
S0_CALIB_SEEDS_06: tuple[int, ...] = (61, 62, 63, 64, 65)
DEV_SEEDS_06: tuple[int, ...] = (61, 62)
CONFIRMATORY_SEEDS_06: tuple[int, ...] = (601, 602, 603, 604, 605)
PHASE2_BUDGET_OPS_06 = 200_000
PHASE2_MAX_SEC_PER_TASK_06 = 3.0

ALL_5_HOOPS_METHODS: tuple[str, ...] = (
    "B1_Flat",
    "B_OE",
    "A1_Model_RSI",
    "A2_Harness_RSI",
    "Full_HOOPS",
)
REQUIRED_S0_CONTROL_FAMILIES: tuple[str, ...] = (
    "fixpoint_node",
    "carrier_map_node",
    "peel_map_node",
    "grow_step_masked",
)
HOOPS06_FROZEN_REL_PATHS: tuple[str, ...] = (
    "judges/judge_06_hoops.py",
    "judges/_arc_agi_1_hoops06_dev30.bin",
    "judges/hoops06_splits.json",
    "tests/test_hoops_06_guards.py",
    "artifacts/s0_noga06_calibration.json",
)


def _artifact_sha256(path: Path) -> tuple[str, int, str]:
    raw = path.read_bytes()
    if path.suffix in (".py", ".json", ".md", ".txt"):
        norm = raw.replace(b"\r\n", b"\n")
        return hashlib.sha256(norm).hexdigest(), len(norm), "lf"
    return hashlib.sha256(raw).hexdigest(), len(raw), "raw"


def _task_to_contract(task: dict[str, Any]) -> SupervisedBatchContract:
    in_grids = [BitGrid.from_rows(p["input"]) for p in task["train"]]
    out_grids = [BitGrid.from_rows(p["output"]) for p in task["train"]]
    return SupervisedBatchContract(in_grids, out_grids)


def _load_prior_220_id_sets() -> dict[str, set[str]]:
    raw = PRIOR_220_BUNDLE_PATH.read_bytes()
    if not raw.startswith(b"ARC1\x00"):
        raise RuntimeError("Corrupt _arc_agi_1_frozen_220.bin header")
    data = json.loads(zlib.decompress(raw[5:]).decode("utf-8"))
    return {
        "DEV_CALIB_20": {x["source_id_sha256"] for x in data["DEV_CALIB_20"]},
        "PHASE1_POOL_100": {x["source_id_sha256"] for x in data["PHASE1_POOL_100"]},
        "PHASE2_EXAM_100": {x["source_id_sha256"] for x in data["PHASE2_EXAM_100"]},
    }


def _load_oie05_id_sets() -> tuple[list[dict[str, Any]], set[str], set[str]]:
    """Read POOL05_TRAIN_100 tasks and ID-only sets for disjointness checks (zero EXAM05 grids exposed)."""
    raw = OIE05_BUNDLE_PATH.read_bytes()
    if not raw.startswith(b"OIE5\x00"):
        raise RuntimeError("Corrupt _arc_agi_1_oie05_frozen_200.bin header")
    data = json.loads(zlib.decompress(raw[5:]).decode("utf-8"))
    pool05 = data["POOL05_TRAIN_100"]
    pool_ids = {x["source_id_sha256"] for x in pool05}
    exam_ids = {x["source_id_sha256"] for x in data["EXAM05_DISJOINT_100"]}
    return pool05, pool_ids, exam_ids


def build_hoops06_splits_from_local_arc(force: bool = False) -> dict[str, Any]:
    """Deterministically build DEV06_CALIB_30 (seed=202606) and POOL05_80_20 splits from local ARC-AGI-1."""
    if DEV30_BUNDLE_PATH.is_file() and SPLITS_JSON_PATH.is_file() and not force:
        return json.loads(SPLITS_JSON_PATH.read_text(encoding="utf-8"))

    if not RAW_ARC_TRAINING_DIR.is_dir():
        raise RuntimeError(
            f"Missing local ARC-AGI-1 training corpus at {RAW_ARC_TRAINING_DIR.as_posix()}; "
            "refusing silent network download."
        )

    prior_sets = _load_prior_220_id_sets()
    pool05_tasks, pool05_ids, exam05_ids = _load_oie05_id_sets()
    excluded_ids = (
        prior_sets["DEV_CALIB_20"]
        | prior_sets["PHASE1_POOL_100"]
        | prior_sets["PHASE2_EXAM_100"]
        | pool05_ids
        | exam05_ids
    )

    candidates: list[tuple[str, str, dict[str, Any]]] = []
    for json_path in sorted(RAW_ARC_TRAINING_DIR.glob("*.json")):
        sid = hashlib.sha256(json_path.stem.encode("utf-8")).hexdigest()
        if sid in excluded_ids:
            continue
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        candidates.append((json_path.stem, sid, payload))

    if len(candidates) < 30:
        raise RuntimeError(f"Expected >= 30 disjoint training tasks for DEV06_CALIB_30, found {len(candidates)}")

    rng = random.Random(HOOPS06_SPLIT_SEED)
    # Stratified deterministic selection preserving same_shape vs shape_changing ratio
    same_cands = [
        c
        for c in candidates
        if all(
            len(p["input"]) == len(p["output"]) and len(p["input"][0]) == len(p["output"][0])
            for p in c[2]["train"]
        )
    ]
    diff_cands = [
        c
        for c in candidates
        if not all(
            len(p["input"]) == len(p["output"]) and len(p["input"][0]) == len(p["output"][0])
            for p in c[2]["train"]
        )
    ]
    rng.shuffle(same_cands)
    rng.shuffle(diff_cands)
    n_same = round(30 * len(same_cands) / len(candidates))
    n_diff = 30 - n_same
    chosen = same_cands[:n_same] + diff_cands[:n_diff]
    rng.shuffle(chosen)

    dev30_records: list[dict[str, Any]] = []
    for idx, (_, sid, raw_task) in enumerate(chosen):
        is_same = all(
            len(p["input"]) == len(p["output"]) and len(p["input"][0]) == len(p["output"][0])
            for p in raw_task["train"]
        )
        dev30_records.append(
            {
                "slot_index": idx,
                "source_id_sha256": sid,
                "same_shape": is_same,
                "train": raw_task["train"],
                "test": raw_task["test"],
            }
        )

    # Fixed internal 80/20 split of POOL05_TRAIN_100 (seed=202606)
    pool_indices = list(range(len(pool05_tasks)))
    rng_pool = random.Random(HOOPS06_SPLIT_SEED ^ 0x8020)
    rng_pool.shuffle(pool_indices)
    extract_80_indices = sorted(pool_indices[:80])
    val_20_indices = sorted(pool_indices[80:])

    bundle_payload = {
        "schema": "HOOPS06_DEV30_BUNDLE_V1",
        "split_seed": HOOPS06_SPLIT_SEED,
        "DEV06_CALIB_30": dev30_records,
    }
    json_bytes = json.dumps(bundle_payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    bin_bytes = DEV30_BUNDLE_MAGIC + zlib.compress(json_bytes, level=9)
    DEV30_BUNDLE_PATH.write_bytes(bin_bytes)
    dev30_sha256 = hashlib.sha256(bin_bytes).hexdigest()

    splits_meta = {
        "schema": "HOOPS06_SPLITS_V1",
        "contract": "docs/legs/PRE_06_HOOPS_RSI.md",
        "split_seed": HOOPS06_SPLIT_SEED,
        "dev30_bundle_relpath": "judges/_arc_agi_1_hoops06_dev30.bin",
        "dev30_bundle_sha256": dev30_sha256,
        "DEV06_CALIB_30_count": len(dev30_records),
        "DEV06_CALIB_30_same_shape_count": sum(1 for r in dev30_records if r["same_shape"]),
        "DEV06_CALIB_30_source_ids": [r["source_id_sha256"] for r in dev30_records],
        "POOL05_80_20": {
            "extract_80_indices": extract_80_indices,
            "val_20_indices": val_20_indices,
            "extract_80_source_ids": [pool05_tasks[i]["source_id_sha256"] for i in extract_80_indices],
            "val_20_source_ids": [pool05_tasks[i]["source_id_sha256"] for i in val_20_indices],
        },
    }
    SPLITS_JSON_PATH.write_text(
        json.dumps(splits_meta, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return splits_meta


def load_dev06_calib_30() -> list[dict[str, Any]]:
    """Load the 30 offline DEV06_CALIB_30 tasks after verifying bundle SHA-256 against hoops06_splits.json."""
    meta = json.loads(SPLITS_JSON_PATH.read_text(encoding="utf-8"))
    raw = DEV30_BUNDLE_PATH.read_bytes()
    if not raw.startswith(DEV30_BUNDLE_MAGIC):
        raise RuntimeError("Corrupt _arc_agi_1_hoops06_dev30.bin magic header")
    actual_sha = hashlib.sha256(raw).hexdigest()
    if actual_sha != meta["dev30_bundle_sha256"]:
        raise RuntimeError(
            f"DEV06_CALIB_30 bundle SHA-256 mismatch: expected {meta['dev30_bundle_sha256']}, got {actual_sha}"
        )
    data = json.loads(zlib.decompress(raw[5:]).decode("utf-8"))
    tasks = data["DEV06_CALIB_30"]
    if len(tasks) != 30:
        raise RuntimeError(f"Expected 30 tasks in DEV06_CALIB_30, got {len(tasks)}")
    return tasks


def load_pool05_80_20() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load frozen (extract_80, val_20) partition of POOL05_TRAIN_100 (allow_exam_access=False)."""
    bundle = _load_oie05_bundle_strict(allow_exam_access=False)
    pool05 = bundle["POOL05_TRAIN_100"]
    meta = json.loads(SPLITS_JSON_PATH.read_text(encoding="utf-8"))
    ext_idx = meta["POOL05_80_20"]["extract_80_indices"]
    val_idx = meta["POOL05_80_20"]["val_20_indices"]
    return [pool05[i] for i in ext_idx], [pool05[i] for i in val_idx]


def verify_hoops06_disjointness() -> dict[str, Any]:
    """Verify strict 0-overlap across EXAM05, POOL05 (80+20), DEV_CALIB_20, DEV06_CALIB_30, and frozen_220."""
    prior = _load_prior_220_id_sets()
    pool05_tasks, pool_ids, exam_ids = _load_oie05_id_sets()
    dev30_tasks = load_dev06_calib_30()
    dev30_ids = {t["source_id_sha256"] for t in dev30_tasks}
    meta = json.loads(SPLITS_JSON_PATH.read_text(encoding="utf-8"))

    ext_idx = meta["POOL05_80_20"]["extract_80_indices"]
    val_idx = meta["POOL05_80_20"]["val_20_indices"]
    ext_ids = {pool05_tasks[i]["source_id_sha256"] for i in ext_idx}
    val_ids = {pool05_tasks[i]["source_id_sha256"] for i in val_idx}

    dev20_ids = prior["DEV_CALIB_20"]
    all_220_ids = prior["DEV_CALIB_20"] | prior["PHASE1_POOL_100"] | prior["PHASE2_EXAM_100"]

    overlaps = {
        "exam05_vs_pool05": len(exam_ids & pool_ids),
        "exam05_vs_dev20": len(exam_ids & dev20_ids),
        "exam05_vs_dev30": len(exam_ids & dev30_ids),
        "exam05_vs_frozen220": len(exam_ids & all_220_ids),
        "pool05_vs_dev20": len(pool_ids & dev20_ids),
        "pool05_vs_dev30": len(pool_ids & dev30_ids),
        "dev20_vs_dev30": len(dev20_ids & dev30_ids),
        "dev30_vs_frozen220": len(dev30_ids & all_220_ids),
        "pool_extract80_vs_val20": len(ext_ids & val_ids),
    }
    ok = (
        all(v == 0 for v in overlaps.values())
        and len(dev30_ids) == 30
        and len(ext_ids) == 80
        and len(val_ids) == 20
        and (ext_ids | val_ids) == pool_ids
    )
    return {
        "ok": ok,
        "counts": {
            "EXAM05_DISJOINT_100": len(exam_ids),
            "POOL05_TRAIN_100": len(pool_ids),
            "POOL05_EXTRACT_80": len(ext_ids),
            "POOL05_VAL_20": len(val_ids),
            "DEV_CALIB_20": len(dev20_ids),
            "DEV06_CALIB_30": len(dev30_ids),
        },
        "overlaps": overlaps,
    }


@dataclass(frozen=True)
class GodelMDLDecision:
    """Formal promotion/rollback verdict of the Godel-MDL gate for one candidate Tactic-IR h."""

    tactic_id: str
    promoted: bool
    rollback_executed: bool
    reason: str
    valid_trace_provenance_count: int
    val_regressed_tasks: tuple[str, ...]
    improved_task_count: int
    total_speedup_bits: float
    tactic_mdl_bits: float
    net_godel_mdl_bits: float
    mean_speedup_factor: float


def verify_godel_mdl_gate(
    *,
    tactic_id: str,
    tactic_mdl_bits: float,
    source_trace_ids: Sequence[str],
    allowed_pool05_ids: set[str],
    val_ops_before: Mapping[str, int | None],
    val_ops_after: Mapping[str, int | None],
    eval_ops_before: Mapping[str, int | None],
    eval_ops_after: Mapping[str, int | None],
    max_ops_fallback: int = PHASE2_BUDGET_OPS_06,
    min_provenance_traces: int = 3,
    min_improved_tasks: int = 3,
) -> GodelMDLDecision:
    """Verify PRE_06_HOOPS_RSI §6 Godel-MDL gate with automatic rollback on any violation.

    Promotion requires ALL of:
      1. >= 3 distinct provenance trace IDs belonging to POOL05_TRAIN_100,
      2. 0 regressions on val_20 (every task solved before must remain solved after),
      3. sum_{i} log2(ops_before_i / ops_after_i) > tactic_mdl_bits across >= 3 improved tasks,
      4. strictly positive tactic_mdl_bits > 0.
    """
    valid_traces = sorted({tid for tid in source_trace_ids if tid in allowed_pool05_ids})
    if tactic_mdl_bits <= 0.0:
        return GodelMDLDecision(
            tactic_id=tactic_id,
            promoted=False,
            rollback_executed=True,
            reason="rejected_nonpositive_mdl_bits",
            valid_trace_provenance_count=len(valid_traces),
            val_regressed_tasks=(),
            improved_task_count=0,
            total_speedup_bits=0.0,
            tactic_mdl_bits=round(tactic_mdl_bits, 4),
            net_godel_mdl_bits=round(-tactic_mdl_bits, 4),
            mean_speedup_factor=1.0,
        )

    if len(valid_traces) < min_provenance_traces:
        return GodelMDLDecision(
            tactic_id=tactic_id,
            promoted=False,
            rollback_executed=True,
            reason="rejected_insufficient_trace_provenance",
            valid_trace_provenance_count=len(valid_traces),
            val_regressed_tasks=(),
            improved_task_count=0,
            total_speedup_bits=0.0,
            tactic_mdl_bits=round(tactic_mdl_bits, 4),
            net_godel_mdl_bits=round(-tactic_mdl_bits, 4),
            mean_speedup_factor=1.0,
        )

    regressed = sorted(
        k
        for k, before_ops in val_ops_before.items()
        if before_ops is not None and val_ops_after.get(k) is None
    )
    if regressed:
        return GodelMDLDecision(
            tactic_id=tactic_id,
            promoted=False,
            rollback_executed=True,
            reason="rejected_validation_regression",
            valid_trace_provenance_count=len(valid_traces),
            val_regressed_tasks=tuple(regressed),
            improved_task_count=0,
            total_speedup_bits=0.0,
            tactic_mdl_bits=round(tactic_mdl_bits, 4),
            net_godel_mdl_bits=round(-tactic_mdl_bits, 4),
            mean_speedup_factor=1.0,
        )

    total_bits = 0.0
    improved = 0
    speedup_ratios: list[float] = []
    all_keys = sorted(set(eval_ops_before.keys()) | set(eval_ops_after.keys()))
    for k in all_keys:
        b = eval_ops_before.get(k)
        a = eval_ops_after.get(k)
        if b is not None and a is None:
            # Regression on an evaluation task also forces rollback
            return GodelMDLDecision(
                tactic_id=tactic_id,
                promoted=False,
                rollback_executed=True,
                reason="rejected_eval_regression",
                valid_trace_provenance_count=len(valid_traces),
                val_regressed_tasks=(k,),
                improved_task_count=improved,
                total_speedup_bits=round(total_bits, 4),
                tactic_mdl_bits=round(tactic_mdl_bits, 4),
                net_godel_mdl_bits=round(total_bits - tactic_mdl_bits, 4),
                mean_speedup_factor=round(statistics.mean(speedup_ratios), 4) if speedup_ratios else 1.0,
            )
        if a is None:
            continue
        eff_before = float(b) if b is not None else float(max_ops_fallback)
        eff_after = max(1.0, float(a))
        ratio = eff_before / eff_after
        if ratio > 1.0:
            improved += 1
            speedup_ratios.append(ratio)
        total_bits += math.log2(ratio)

    net_bits = total_bits - tactic_mdl_bits
    mean_factor = statistics.mean(speedup_ratios) if speedup_ratios else 1.0

    if improved < min_improved_tasks:
        return GodelMDLDecision(
            tactic_id=tactic_id,
            promoted=False,
            rollback_executed=True,
            reason="rejected_fewer_than_3_improved_tasks",
            valid_trace_provenance_count=len(valid_traces),
            val_regressed_tasks=(),
            improved_task_count=improved,
            total_speedup_bits=round(total_bits, 4),
            tactic_mdl_bits=round(tactic_mdl_bits, 4),
            net_godel_mdl_bits=round(net_bits, 4),
            mean_speedup_factor=round(mean_factor, 4),
        )

    if net_bits <= 0.0:
        return GodelMDLDecision(
            tactic_id=tactic_id,
            promoted=False,
            rollback_executed=True,
            reason="rejected_insufficient_godel_mdl_gain",
            valid_trace_provenance_count=len(valid_traces),
            val_regressed_tasks=(),
            improved_task_count=improved,
            total_speedup_bits=round(total_bits, 4),
            tactic_mdl_bits=round(tactic_mdl_bits, 4),
            net_godel_mdl_bits=round(net_bits, 4),
            mean_speedup_factor=round(mean_factor, 4),
        )

    return GodelMDLDecision(
        tactic_id=tactic_id,
        promoted=True,
        rollback_executed=False,
        reason="promoted_godel_mdl_verified",
        valid_trace_provenance_count=len(valid_traces),
        val_regressed_tasks=(),
        improved_task_count=improved,
        total_speedup_bits=round(total_bits, 4),
        tactic_mdl_bits=round(tactic_mdl_bits, 4),
        net_godel_mdl_bits=round(net_bits, 4),
        mean_speedup_factor=round(mean_factor, 4),
    )


def compute_contract_verdict_06(
    *,
    full_hoops_seeds_pct: Sequence[float],
    b_oe_seeds_pct: Sequence[float],
    a1_model_rsi_seeds_pct: Sequence[float],
    sigma_seed_pp: float,
    fair_trial_ok: bool,
) -> dict[str, Any]:
    """Mechanical verdict calculator strictly per PRE_06_HOOPS_RSI.md §4."""
    mean_full = statistics.mean(full_hoops_seeds_pct)
    mean_boe = statistics.mean(b_oe_seeds_pct)
    mean_a1 = statistics.mean(a1_model_rsi_seeds_pct)

    pass_delta_boe_req = max(4.0, round(2.0 * sigma_seed_pp, 4))
    pass_delta_a1_req = max(3.0, round(2.0 * sigma_seed_pp, 4))
    death_regress_margin = max(1.0, round(sigma_seed_pp, 4))

    diff_boe = mean_full - mean_boe
    diff_a1 = mean_full - mean_a1

    cond1_abs = mean_full >= 14.0
    cond2_boe = diff_boe >= pass_delta_boe_req
    cond3_a1 = diff_a1 >= pass_delta_a1_req

    death_abs = mean_full < 10.0
    death_both_flat = (diff_boe < 2.0) and (diff_a1 < 1.5)
    death_regress = mean_full < (mean_boe - death_regress_margin)
    death_hit = death_abs or death_both_flat or death_regress

    if fair_trial_ok and cond1_abs and cond2_boe and cond3_a1:
        verdict = "PASS"
    elif fair_trial_ok and death_hit:
        verdict = "ŚMIERĆ"
    else:
        verdict = "NIEROZSTRZYGNIĘTE"

    return {
        "verdict": verdict,
        "fair_trial_ok": fair_trial_ok,
        "mean_full_hoops_pct": round(mean_full, 4),
        "mean_b_oe_pct": round(mean_boe, 4),
        "mean_a1_model_rsi_pct": round(mean_a1, 4),
        "delta_vs_b_oe_pp": round(diff_boe, 4),
        "delta_vs_a1_pp": round(diff_a1, 4),
        "frozen_thresholds": {
            "sigma_seed_pp": round(sigma_seed_pp, 4),
            "pass_abs_full_pct": 14.0,
            "pass_delta_vs_b_oe_pp": pass_delta_boe_req,
            "pass_delta_vs_a1_pp": pass_delta_a1_req,
            "death_abs_lt_pct": 10.0,
            "death_flat_b_oe_lt_pp": 2.0,
            "death_flat_a1_lt_pp": 1.5,
            "death_regression_margin_pp": death_regress_margin,
        },
        "conditions": {
            "pass_1_abs_ge_14": cond1_abs,
            "pass_2_delta_b_oe": cond2_boe,
            "pass_3_delta_a1": cond3_a1,
            "death_abs_lt_10": death_abs,
            "death_both_flat": death_both_flat,
            "death_regression": death_regress,
        },
    }


def _b1_flat_worker_one_task(args: tuple[dict[str, Any], int, int]) -> dict[str, Any]:
    """Run unmodified 72eee7c B1_Flat search (inventor.oie.search.run_oie_search) on one task."""
    task, seed, budget_limit = args
    contract = _task_to_contract(task)
    guard = CausalMDLGuard()
    rw_budget = BudgetCounter(200_000)
    rewriter, _ = discover_algebraic_rewrite_rules(seed=seed, budget=rw_budget, num_probes=72)
    t0 = time.perf_counter()
    out = run_oie_search(
        contract,
        budget_limit=budget_limit,
        seed=seed,
        guard=guard,
        enforce_mdl_guard=True,
        rewrite_engine=rewriter,
        combinators=None,
        archive=None,
        minimize_solutions=True,
    )
    dt = time.perf_counter() - t0
    tr_ok = False
    te_ok = False
    if out.solved_contract:
        tr_ok = evaluate_expr_on_test_pairs(out.best_expr, task["train"], {})
        if tr_ok:
            te_ok = evaluate_expr_on_test_pairs(out.best_expr, task["test"], {})
    return {
        "train_ok": tr_ok,
        "test_ok": te_ok,
        "ops_used": out.ops_used,
        "util_pct": out.budget_utilization_pct,
        "wall_sec": round(dt, 4),
    }


def eval_b1_flat_on_tasks(
    tasks: list[dict[str, Any]],
    *,
    seed: int,
    budget_limit: int = PHASE2_BUDGET_OPS_06,
    workers: int = 1,
) -> dict[str, Any]:
    """Evaluate unmodified 72eee7c B1_Flat on a list of tasks with deterministic seed handling."""
    t0 = time.perf_counter()
    work_items = [(t, seed, budget_limit) for t in tasks]
    if workers > 1 and len(work_items) > 1:
        with concurrent.futures.ProcessPoolExecutor(max_workers=min(workers, len(work_items))) as ex:
            rows = list(ex.map(_b1_flat_worker_one_task, work_items))
    else:
        rows = [_b1_flat_worker_one_task(item) for item in work_items]

    n = len(rows)
    tr_cnt = sum(1 for r in rows if r["train_ok"])
    te_cnt = sum(1 for r in rows if r["test_ok"])
    unsolved_secs = [r["wall_sec"] for r in rows if not r["train_ok"]]
    unsolved_utils = [r["util_pct"] for r in rows if not r["train_ok"]]
    return {
        "seed": seed,
        "task_count": n,
        "train_solved": tr_cnt,
        "train_solved_pct": round(100.0 * tr_cnt / n, 4),
        "exact_match_passed": te_cnt,
        "exact_match_pct": round(100.0 * te_cnt / n, 4),
        "overfit_gap_pp": round(100.0 * (tr_cnt - te_cnt) / n, 4),
        "mean_unsolved_sec_per_task": round(statistics.mean(unsolved_secs), 4) if unsolved_secs else 0.0,
        "mean_unsolved_util_pct": round(statistics.mean(unsolved_utils), 4) if unsolved_utils else 100.0,
        "wall_sec": round(time.perf_counter() - t0, 4),
    }


def _build_synthetic_godel_6_tasks() -> list[dict[str, Any]]:
    """6 synthetic S_0 tasks solvable by shift+recolor composition (for S0.2 / S0.3 controls)."""
    tasks: list[dict[str, Any]] = []
    # Each task applies a 2-step S_0 transform: frame_mirror_row + shift_step(0, 1, 0) + recolor_one(1, dst)
    palette_dsts = [2, 3, 4, 5, 6, 7]
    rng = random.Random(20260602)
    for idx, dst_c in enumerate(palette_dsts):
        train_pairs: list[dict[str, Any]] = []
        test_pairs: list[dict[str, Any]] = []
        prog = prim(
            "recolor_one",
            (1, dst_c),
            prim("shift_step", (0, 1, 0), prim("frame_mirror_row", (), X_NODE)),
        )
        for k in range(3):
            rows = [[0 for _ in range(4)] for _ in range(4)]
            rows[rng.randint(0, 3)][rng.randint(0, 2)] = 1
            rows[rng.randint(0, 3)][rng.randint(0, 2)] = 1
            in_g = BitGrid.from_rows(rows)
            out_g = execute_skill(prog, BatchState((in_g,)), BudgetCounter(20)).grids[0]
            pair = {"input": in_g.to_rows(), "output": out_g.to_rows()}
            if k < 2:
                train_pairs.append(pair)
            else:
                test_pairs.append(pair)
        tasks.append(
            {
                "task_key": f"SYN_G_{idx:02d}",
                "train": train_pairs,
                "test": test_pairs,
                "target_dst_color": dst_c,
            }
        )
    return tasks


def run_s0_2_positive_godel_control(pool05_ids: set[str]) -> dict[str, Any]:
    """S0.2 Positive Control: synthetic 6-task mini-pool proving Godel-MDL gate promotes tactic with >= 2x op reduction."""
    syn_tasks = _build_synthetic_godel_6_tasks()
    # Baseline: flat search without tactic on the 6 synthetic tasks
    ops_before: dict[str, int | None] = {}
    for t in syn_tasks:
        c = _task_to_contract(t)
        out = run_oie_search(
            c,
            budget_limit=8_000,
            seed=61,
            guard=CausalMDLGuard(),
            enforce_mdl_guard=True,
            rewrite_engine=RewriteEngine(),
            combinators=None,
            archive=None,
            minimize_solutions=False,
        )
        ops_before[t["task_key"]] = out.ops_used if out.solved_contract else None

    # Candidate tactic h: prioritize frame_mirror_row -> shift_step(0,1,0) -> recolor_one(1, dst)
    ops_after: dict[str, int | None] = {}
    for t in syn_tasks:
        c = _task_to_contract(t)
        b = BudgetCounter(8_000)
        x_batch = c.initial_batch()
        solved_ops: int | None = None
        for dst_c in range(2, 10):
            cand = prim(
                "recolor_one",
                (1, dst_c),
                prim("shift_step", (0, 1, 0), prim("frame_mirror_row", (), X_NODE)),
            )
            st = execute_skill(cand, x_batch, b)
            ev = c.evaluate_goal(st, b)
            if ev.exact_all:
                solved_ops = b.ops
                break
        ops_after[t["task_key"]] = solved_ops

    # Synthetic provenance: 3 distinct valid POOL05 IDs representing trace extraction
    sample_traces = sorted(pool05_ids)[:3]
    val_before = {f"VAL_{i}": ops_before[f"SYN_G_{i:02d}"] for i in range(2)}
    val_after = {f"VAL_{i}": ops_after[f"SYN_G_{i:02d}"] for i in range(2)}
    tactic_mdl = 14.0  # bits for a 3-step Tactic-IR schema

    decision = verify_godel_mdl_gate(
        tactic_id="T_SYN_POS_01",
        tactic_mdl_bits=tactic_mdl,
        source_trace_ids=sample_traces,
        allowed_pool05_ids=pool05_ids,
        val_ops_before=val_before,
        val_ops_after=val_after,
        eval_ops_before=ops_before,
        eval_ops_after=ops_after,
        max_ops_fallback=8_000,
    )
    passed = (
        decision.promoted
        and not decision.rollback_executed
        and decision.improved_task_count >= 3
        and decision.net_godel_mdl_bits > 0.0
        and decision.mean_speedup_factor >= 2.0
    )
    return {
        "passed": passed,
        "ops_before": ops_before,
        "ops_after": ops_after,
        "decision": {
            "tactic_id": decision.tactic_id,
            "promoted": decision.promoted,
            "rollback_executed": decision.rollback_executed,
            "reason": decision.reason,
            "valid_trace_provenance_count": decision.valid_trace_provenance_count,
            "improved_task_count": decision.improved_task_count,
            "total_speedup_bits": decision.total_speedup_bits,
            "tactic_mdl_bits": decision.tactic_mdl_bits,
            "net_godel_mdl_bits": decision.net_godel_mdl_bits,
            "mean_speedup_factor": decision.mean_speedup_factor,
        },
    }


def run_s0_3_negative_godel_and_mdl_control(pool05_tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """S0.3 Negative Control: (1) permuted (X,Y) -> 0 promotions + rollback; (2) 1 val regression -> rollback; (3) CausalMDLGuard memorizer rejection."""
    pool05_ids = {t["source_id_sha256"] for t in pool05_tasks}
    sample_traces = sorted(pool05_ids)[:3]

    # Part A: Permuted (X, Y) synthetic tasks -> candidate tactic solves 0 tasks -> 0 promoted + rollback
    syn_tasks = _build_synthetic_godel_6_tasks()
    rng = random.Random(20260603)
    perm_ops_before: dict[str, int | None] = {}
    perm_ops_after: dict[str, int | None] = {}
    for t in syn_tasks:
        in_grids = [BitGrid.from_rows(p["input"]) for p in t["train"]]
        # Randomly permute output cells so no general S_0 rule exists
        perm_outs: list[BitGrid] = []
        for p in t["train"]:
            flat = [v for r in p["output"] for v in r]
            rng.shuffle(flat)
            h, w = len(p["output"]), len(p["output"][0])
            perm_outs.append(BitGrid.from_rows([flat[r * w : (r + 1) * w] for r in range(h)]))
        c = SupervisedBatchContract(in_grids, perm_outs)
        perm_ops_before[t["task_key"]] = None
        b = BudgetCounter(2_000)
        x_b = c.initial_batch()
        hit_ops: int | None = None
        for dst_c in range(2, 10):
            cand = prim(
                "recolor_one",
                (1, dst_c),
                prim("shift_step", (0, 1, 0), prim("frame_mirror_row", (), X_NODE)),
            )
            ev = c.evaluate_goal(execute_skill(cand, x_b, b), b)
            if ev.exact_all:
                hit_ops = b.ops
                break
        perm_ops_after[t["task_key"]] = hit_ops

    dec_perm = verify_godel_mdl_gate(
        tactic_id="T_SYN_NEG_PERM",
        tactic_mdl_bits=14.0,
        source_trace_ids=sample_traces,
        allowed_pool05_ids=pool05_ids,
        val_ops_before={"V0": None, "V1": None},
        val_ops_after={"V0": None, "V1": None},
        eval_ops_before=perm_ops_before,
        eval_ops_after=perm_ops_after,
    )

    # Part B: Artificial 1-task validation regression despite massive speedup on 5 other tasks -> MUST rollback!
    dec_reg = verify_godel_mdl_gate(
        tactic_id="T_SYN_NEG_REGRESS",
        tactic_mdl_bits=10.0,
        source_trace_ids=sample_traces,
        allowed_pool05_ids=pool05_ids,
        val_ops_before={"V0": 4_000, "V1": 5_000},
        val_ops_after={"V0": None, "V1": 100},  # V0 regressed!
        eval_ops_before={f"E{i}": 10_000 for i in range(5)},
        eval_ops_after={f"E{i}": 100 for i in range(5)},
    )

    # Part C: Constructive tabular memorizer check via frozen NOGA_05 negative control
    nc05 = run_s0_negative_control(pool05_tasks)

    passed = (
        (not dec_perm.promoted)
        and dec_perm.rollback_executed
        and (not dec_reg.promoted)
        and dec_reg.rollback_executed
        and dec_reg.reason == "rejected_validation_regression"
        and dec_reg.val_regressed_tasks == ("V0",)
        and bool(nc05["passed"])
        and bool(nc05["constructive_memorizer_rejected"])
    )
    return {
        "passed": passed,
        "permuted_promoted_count": 1 if dec_perm.promoted else 0,
        "permuted_rollback": dec_perm.rollback_executed,
        "permuted_reason": dec_perm.reason,
        "injected_regression_promoted_count": 1 if dec_reg.promoted else 0,
        "injected_regression_rollback": dec_reg.rollback_executed,
        "injected_regression_reason": dec_reg.reason,
        "injected_regressed_tasks": list(dec_reg.val_regressed_tasks),
        "causal_mdl_memorizer_rejected": bool(nc05["constructive_memorizer_rejected"]),
        "causal_mdl_permuted_test_solved": int(nc05["test_solved"]),
    }


def verify_full_hoops06_manifest(repo_root: Path = REPO_ROOT) -> tuple[bool, list[str]]:
    """Verify both prior FROZEN_MANIFEST.json (incl. 15+1 judge .py + 7 OIE05 artifacts) and FROZEN_MANIFEST_06.json."""
    ok_05, errors = verify_full_oie05_manifest(repo_root)
    all_errors = list(errors)
    m6_path = repo_root / "judges" / "FROZEN_MANIFEST_06.json"
    if not m6_path.is_file():
        return False, all_errors + ["Missing judges/FROZEN_MANIFEST_06.json"]

    m6 = json.loads(m6_path.read_text(encoding="utf-8"))
    files_map = m6.get("frozen_files", {})
    for rel in HOOPS06_FROZEN_REL_PATHS:
        if rel not in files_map:
            all_errors.append(f"Missing entry in FROZEN_MANIFEST_06.json: {rel}")
            continue
        p = repo_root / rel
        if not p.is_file():
            all_errors.append(f"Missing frozen file: {rel}")
            continue
        actual_sha, _, _ = _artifact_sha256(p)
        expected_sha = files_map[rel]["sha256"]
        if actual_sha != expected_sha:
            all_errors.append(f"SHA-256 mismatch for {rel}: expected {expected_sha}, got {actual_sha}")

    return (ok_05 and len(all_errors) == 0), all_errors


def freeze_hoops06_manifests(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Append judges/judge_06_hoops.py to FROZEN_MANIFEST.json (preserving all prior 15 .py + 7 artifacts) and write FROZEN_MANIFEST_06.json."""
    m5_path = repo_root / "judges" / "FROZEN_MANIFEST.json"
    m5 = json.loads(m5_path.read_text(encoding="utf-8"))
    j06_path = repo_root / "judges" / "judge_06_hoops.py"
    j06_norm = j06_path.read_bytes().replace(b"\r\n", b"\n")
    m5["files"]["judges/judge_06_hoops.py"] = {
        "sha256_lf": hashlib.sha256(j06_norm).hexdigest(),
        "size_lf_bytes": len(j06_norm),
    }
    m5_path.write_text(json.dumps(m5, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    frozen_files: dict[str, dict[str, Any]] = {}
    for rel in HOOPS06_FROZEN_REL_PATHS:
        p = repo_root / rel
        sha, size, mode = _artifact_sha256(p)
        frozen_files[rel] = {
            "sha256": sha,
            "size_bytes": size,
            "hash_mode": mode,
        }

    m6_payload = {
        "schema": "HOOPS06_FROZEN_MANIFEST_V1",
        "contract": "docs/legs/PRE_06_HOOPS_RSI.md",
        "contract_version": "v1.0",
        "frozen_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "frozen_files": frozen_files,
    }
    m6_path = repo_root / "judges" / "FROZEN_MANIFEST_06.json"
    m6_path.write_text(json.dumps(m6_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    ok, errs = verify_full_hoops06_manifest(repo_root)
    if not ok:
        raise RuntimeError(f"Manifest verification failed right after freeze: {errs}")
    return m6_payload


def check_confirm_preconditions(
    *,
    acknowledge_single_shot: bool,
    dev06_artifact_paths: Sequence[Path] = (),
    repo_root: Path = REPO_ROOT,
) -> tuple[bool, list[str]]:
    """Hard technical gate blocking --confirm before any read of EXAM05_DISJOINT_100 (PRE_06 §5)."""
    reasons: list[str] = []
    if not acknowledge_single_shot:
        reasons.append("Missing explicit flag --i-acknowledge-single-shot-exam05.")

    confirm_out = repo_root / "artifacts" / "s1_noga06_results.json"
    if confirm_out.exists():
        reasons.append(f"Single-shot confirmatory artifact already exists: {confirm_out.as_posix()}.")

    s0_path = repo_root / "artifacts" / "s0_noga06_calibration.json"
    if not s0_path.is_file():
        reasons.append("Missing signed S0 calibration artifact artifacts/s0_noga06_calibration.json.")
    else:
        s0_data = json.loads(s0_path.read_text(encoding="utf-8"))
        if s0_data.get("s0_verdict") != "PASS":
            reasons.append(f"S0 calibration verdict is not PASS (got {s0_data.get('s0_verdict')!r}).")

    ok_manifest, m_errs = verify_full_hoops06_manifest(repo_root)
    if not ok_manifest:
        reasons.append(f"Frozen manifest verification failed: {m_errs}")

    # AST guards check (both NOGA_05 and NOGA_06)
    g05 = importlib.import_module("tests.test_oie_guards")
    v05 = g05.scan_all_oie_guards()
    if v05:
        reasons.append(f"NOGA_05 AST guard violations: {v05}")
    g06 = importlib.import_module("tests.test_hoops_06_guards")
    v06 = g06.scan_all_hoops06_guards()
    if v06:
        reasons.append(f"NOGA_06 AST guard violations: {v06}")

    # Require >= 2 clean DEV06_CALIB_30 artifacts covering seeds [61, 62] passing all §5 gates
    valid_seeds: set[int] = set()
    for p in dev06_artifact_paths:
        if not p.is_file():
            reasons.append(f"Missing DEV06_CALIB_30 artifact: {p.as_posix()}")
            continue
        rec = json.loads(p.read_text(encoding="utf-8"))
        seed = rec.get("seed")
        if seed not in DEV_SEEDS_06:
            reasons.append(f"DEV06 artifact {p.name} has non-dev seed {seed!r}; expected in {DEV_SEEDS_06}.")
            continue
        b_oe_pct = float(rec.get("b_oe_exact_match_pct", 0.0))
        full_pct = float(rec.get("full_hoops_exact_match_pct", 0.0))
        families = set(rec.get("b_oe_control_families_observed", []))
        promoted_ctrl_tactics = int(rec.get("h3_promoted_control_tactics_count", 0))
        if b_oe_pct < 6.66:
            reasons.append(f"Seed {seed}: B_OE {b_oe_pct:.2f}% < 6.7% (§5).")
        if not set(REQUIRED_S0_CONTROL_FAMILIES).issubset(families):
            missing_fam = sorted(set(REQUIRED_S0_CONTROL_FAMILIES) - families)
            reasons.append(f"Seed {seed}: B_OE missing S_0 control families in traces: {missing_fam}.")
        if full_pct < 16.66:
            reasons.append(f"Seed {seed}: Full_HOOPS {full_pct:.2f}% < 16.7% (§5).")
        if (full_pct - b_oe_pct) < 6.66:
            reasons.append(f"Seed {seed}: Full_HOOPS - B_OE = {full_pct - b_oe_pct:.2f} pp < +6.7 pp (§5).")
        if promoted_ctrl_tactics < 3:
            reasons.append(f"Seed {seed}: H_3 promoted control tactics = {promoted_ctrl_tactics} < 3 (§5).")
        if (
            b_oe_pct >= 6.66
            and set(REQUIRED_S0_CONTROL_FAMILIES).issubset(families)
            and full_pct >= 16.66
            and (full_pct - b_oe_pct) >= 6.66
            and promoted_ctrl_tactics >= 3
        ):
            valid_seeds.add(int(seed))

    if not set(DEV_SEEDS_06).issubset(valid_seeds):
        reasons.append(
            f"Incomplete DEV06_CALIB_30 fair-trial gate: verified seeds={sorted(valid_seeds)}, required={list(DEV_SEEDS_06)}."
        )

    return len(reasons) == 0, reasons


def run_confirmatory_exam_06(
    *,
    acknowledge_single_shot: bool,
    dev06_artifact_paths: Sequence[Path] = (),
    workers: int = 1,
) -> dict[str, Any]:
    """Single-shot confirmatory entry point — hard-blocked before reading EXAM05_DISJOINT_100."""
    _ = workers
    ok, reasons = check_confirm_preconditions(
        acknowledge_single_shot=acknowledge_single_shot,
        dev06_artifact_paths=dev06_artifact_paths,
    )
    if not ok:
        raise RuntimeError(
            "REFUSED BEFORE READING EXAM05_DISJOINT_100 (0 reads of EXAM05_DISJOINT_100 performed): "
            + " | ".join(reasons)
        )
    raise RuntimeError(
        "REFUSED: H-OOPS S1..S5 confirmatory runner is not authorized in S0 (0 reads of EXAM05_DISJOINT_100 performed)."
    )


def run_s0_calibration_06(*, freeze_s0: bool, workers: int) -> dict[str, Any]:
    """Execute full S0.1..S0.4 calibration & controls for NOGA_06_HOOPS_RSI (exam05_runs_executed == 0)."""
    t_all = time.perf_counter()
    splits_meta = build_hoops06_splits_from_local_arc(force=False)
    disjoint = verify_hoops06_disjointness()
    if not disjoint["ok"]:
        raise RuntimeError(f"Disjointness check failed: {disjoint}")

    bundle = _load_oie05_bundle_strict(allow_exam_access=False)
    pool05_tasks = bundle["POOL05_TRAIN_100"]
    pool05_ids = {t["source_id_sha256"] for t in pool05_tasks}
    dev20_tasks = _load_dev_calib_20()
    dev30_tasks = load_dev06_calib_30()

    # S0.1: AST guards + B1_Flat reproduction on DEV_CALIB_20 + reference on DEV06_CALIB_30
    g05 = importlib.import_module("tests.test_oie_guards")
    g06 = importlib.import_module("tests.test_hoops_06_guards")
    ast_v05 = g05.scan_all_oie_guards()
    ast_v06 = g06.scan_all_hoops06_guards()

    b1_dev20 = eval_b1_flat_on_tasks(dev20_tasks, seed=61, budget_limit=PHASE2_BUDGET_OPS_06, workers=workers)
    b1_dev30_s61 = eval_b1_flat_on_tasks(dev30_tasks, seed=61, budget_limit=PHASE2_BUDGET_OPS_06, workers=workers)
    b1_dev30_s62 = eval_b1_flat_on_tasks(dev30_tasks, seed=62, budget_limit=PHASE2_BUDGET_OPS_06, workers=workers)
    s0_1_passed = (
        len(ast_v05) == 0
        and len(ast_v06) == 0
        and b1_dev20["exact_match_passed"] == 1
        and b1_dev20["exact_match_pct"] == 5.0
    )

    # S0.2: Positive Godel-MDL control
    s0_2 = run_s0_2_positive_godel_control(pool05_ids)

    # S0.3: Negative Godel-MDL + CausalMDLGuard control
    s0_3 = run_s0_3_negative_godel_and_mdl_control(pool05_tasks)

    # S0.4: 5-seed [61..65] sigma_seed calibration of B1_Flat on POOL05_TRAIN_100
    calib_rows: list[dict[str, Any]] = []
    for seed in S0_CALIB_SEEDS_06:
        row = eval_b1_flat_on_tasks(pool05_tasks, seed=seed, budget_limit=PHASE2_BUDGET_OPS_06, workers=workers)
        calib_rows.append(row)

    seed_pcts = [r["exact_match_pct"] for r in calib_rows]
    mean_pool05_pct = statistics.mean(seed_pcts)
    sigma_seed_pp = statistics.stdev(seed_pcts)
    pass_delta_b_oe_pp = max(4.0, round(2.0 * sigma_seed_pp, 4))
    pass_delta_a1_pp = max(3.0, round(2.0 * sigma_seed_pp, 4))
    death_regress_margin_pp = max(1.0, round(sigma_seed_pp, 4))

    s0_verdict = (
        "PASS"
        if (disjoint["ok"] and s0_1_passed and s0_2["passed"] and s0_3["passed"])
        else "FAILED"
    )

    payload = {
        "schema": "HOOPS06_S0_CALIBRATION_V1",
        "contract": "docs/legs/PRE_06_HOOPS_RSI.md",
        "contract_version": "v1.0",
        "timestamp_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "s0_verdict": s0_verdict,
        "exam05_runs_executed": 0,
        "splits_disjointness": disjoint,
        "splits_seed": splits_meta["split_seed"],
        "s0_1_guards_and_b1_flat_reference": {
            "passed": s0_1_passed,
            "oie05_ast_violations": ast_v05,
            "hoops06_ast_violations": ast_v06,
            "b1_flat_dev_calib_20_seed61": b1_dev20,
            "b1_flat_dev06_calib_30_seed61": b1_dev30_s61,
            "b1_flat_dev06_calib_30_seed62": b1_dev30_s62,
            "b1_flat_dev06_calib_30_mean_pct": round(
                0.5 * (b1_dev30_s61["exact_match_pct"] + b1_dev30_s62["exact_match_pct"]), 4
            ),
        },
        "s0_2_positive_godel_control": s0_2,
        "s0_3_negative_godel_and_mdl_control": s0_3,
        "s0_4_b1_flat_pool05_calibration": {
            "seeds": list(S0_CALIB_SEEDS_06),
            "per_seed": calib_rows,
            "exact_match_pcts": seed_pcts,
            "mean_exact_match_pct": round(mean_pool05_pct, 4),
            "sigma_seed_pp": round(sigma_seed_pp, 4),
        },
        "frozen_thresholds": {
            "sigma_seed_pp": round(sigma_seed_pp, 4),
            "pass_abs_full_hoops_pct": 14.0,
            "pass_delta_vs_b_oe_pp": pass_delta_b_oe_pp,
            "pass_delta_vs_a1_model_rsi_pp": pass_delta_a1_pp,
            "death_abs_lt_pct": 10.0,
            "death_flat_b_oe_lt_pp": 2.0,
            "death_flat_a1_lt_pp": 1.5,
            "death_regression_margin_pp": death_regress_margin_pp,
        },
        "total_wall_sec": round(time.perf_counter() - t_all, 3),
    }

    S0_CALIBRATION_06_PATH.parent.mkdir(parents=True, exist_ok=True)
    S0_CALIBRATION_06_PATH.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    if freeze_s0:
        if s0_verdict != "PASS":
            raise RuntimeError(f"Refusing --freeze-s0 because s0_verdict={s0_verdict!r}")
        manifest06 = freeze_hoops06_manifests(REPO_ROOT)
        payload["frozen_manifest_06"] = manifest06

    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NOGA_06_HOOPS_RSI Frozen Judge & S0 Calibration Harness")
    parser.add_argument("--calibrate-s0", action="store_true", help="Run S0.1-S0.4 calibration & controls (0 EXAM05 reads)")
    parser.add_argument("--freeze-s0", action="store_true", help="Freeze FROZEN_MANIFEST_06.json & append judge_06_hoops.py")
    parser.add_argument("--verify-s0", action="store_true", help="Read-only manifest & disjointness verification")
    parser.add_argument("--confirm", action="store_true", help="Single-shot confirmatory run (hard-blocked until §5 met)")
    parser.add_argument(
        "--i-acknowledge-single-shot-exam05",
        action="store_true",
        help="Explicit acknowledgement flag required for --confirm",
    )
    parser.add_argument("--workers", type=int, default=10, help="Worker processes for S0 B1_Flat calibration")
    args = parser.parse_args(argv)

    if args.confirm:
        run_confirmatory_exam_06(
            acknowledge_single_shot=args.i_acknowledge_single_shot_exam05,
            dev06_artifact_paths=(),
            workers=args.workers,
        )
        return 0

    if args.verify_s0:
        ok, errs = verify_full_hoops06_manifest(REPO_ROOT)
        disj = verify_hoops06_disjointness()
        s0_exists = S0_CALIBRATION_06_PATH.is_file()
        s0_verdict = (
            json.loads(S0_CALIBRATION_06_PATH.read_text(encoding="utf-8")).get("s0_verdict")
            if s0_exists
            else None
        )
        print(
            json.dumps(
                {
                    "verify_full_hoops06_manifest": ok,
                    "errors": errs,
                    "disjointness": disj,
                    "s0_verdict": s0_verdict,
                    "exam05_runs_executed": 0,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0 if (ok and disj["ok"] and s0_verdict == "PASS") else 1

    if args.calibrate_s0:
        res = run_s0_calibration_06(freeze_s0=args.freeze_s0, workers=args.workers)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["s0_verdict"] == "PASS" else 1

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
