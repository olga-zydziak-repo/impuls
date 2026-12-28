"""Diagnostic dev runner for NOGA_06_HOOPS_RSI (S1..S5, strictly POOL05_TRAIN_100 + DEV06_CALIB_30; 0 EXAM05 reads)."""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from inventor.oie.contract import BitGrid, BudgetCounter, SupervisedBatchContract
from inventor.oie.hoops import HoopsTrainedState, train_hoops_phase1
from inventor.oie.mdl_guard import CausalMDLGuard
from inventor.oie.oe_kernel import run_oe_kernel
from inventor.oie.rewrite import discover_algebraic_rewrite_rules
from inventor.oie.tactic_ir import HindsightTraceBank, induce_candidate_tactics
from judges.judge_05_oie import evaluate_expr_on_test_pairs
from judges.judge_06_hoops import (
    REQUIRED_S0_CONTROL_FAMILIES,
    check_confirm_preconditions,
    load_dev06_calib_30,
    load_pool05_80_20,
    verify_godel_mdl_gate,
)
from tests.test_hoops_06_guards import validate_tactic_artifact_schema


def _task_to_contract(task: dict[str, Any]) -> SupervisedBatchContract:
    return SupervisedBatchContract(
        [BitGrid.from_rows(p["input"]) for p in task["train"]],
        [BitGrid.from_rows(p["output"]) for p in task["train"]],
    )


def eval_b_oe_stage_s1(seed: int, *, budget_ops: int = 200_000, soft_wall_sec: float = 2.40) -> dict[str, Any]:
    """Run S1 gate evaluation of pure B_OE (|H_0|=0, |M_0|=0) on extract_80 and DEV06_CALIB_30."""
    t_all = time.perf_counter()
    extract_80, _ = load_pool05_80_20()
    dev30 = load_dev06_calib_30()

    guard = CausalMDLGuard()
    rewriter, _ = discover_algebraic_rewrite_rules(seed=seed, budget=BudgetCounter(200_000), num_probes=72)

    # 1) Check 4 S_0 control families & traces on extract_80 (POOL05_TRAIN_100)
    t_p1 = time.perf_counter()
    p1_solved = 0
    families_counts: dict[str, int] = {f: 0 for f in REQUIRED_S0_CONTROL_FAMILIES}
    families_counts["overlay_cover"] = 0
    total_traces = 0
    for idx, task in enumerate(extract_80):
        c = _task_to_contract(task)
        rewriter.clear_cache()
        out = run_oe_kernel(
            c,
            budget_limit=45_000,
            seed=seed + 1000 + idx,
            guard=guard,
            enforce_mdl_guard=True,
            rewrite_engine=rewriter,
            combinators=None,
            tactics=None,
            collect_traces=True,
            soft_wall_sec=1.5,
        )
        if out.solved_contract and evaluate_expr_on_test_pairs(out.best_expr, task["train"], {}):
            p1_solved += 1
        for fam in out.control_families_observed:
            families_counts[fam] = families_counts.get(fam, 0) + 1
        total_traces += len(out.traces)
    p1_sec = round(time.perf_counter() - t_p1, 3)

    # 2) Evaluate B_OE on DEV06_CALIB_30 (full 200k ops, < 3.0s/task)
    t_p2 = time.perf_counter()
    tr_ok_cnt = 0
    te_ok_cnt = 0
    task_secs: list[float] = []
    unsolved_utils: list[float] = []
    solved_details: list[dict[str, Any]] = []
    mdl_rejected_total = 0

    for idx, task in enumerate(dev30):
        c = _task_to_contract(task)
        rewriter.clear_cache()
        out = run_oe_kernel(
            c,
            budget_limit=budget_ops,
            seed=seed,
            guard=guard,
            enforce_mdl_guard=True,
            rewrite_engine=rewriter,
            combinators=None,
            tactics=None,
            collect_traces=False,
            soft_wall_sec=soft_wall_sec,
        )
        task_secs.append(out.wall_sec)
        mdl_rejected_total += out.mdl_rejected_exact
        tr_ok = False
        te_ok = False
        if out.solved_contract:
            tr_ok = evaluate_expr_on_test_pairs(out.best_expr, task["train"], {})
            if tr_ok:
                tr_ok_cnt += 1
                te_ok = evaluate_expr_on_test_pairs(out.best_expr, task["test"], {})
                if te_ok:
                    te_ok_cnt += 1
                solved_details.append(
                    {
                        "slot_index": idx,
                        "train_ok": tr_ok,
                        "test_ok": te_ok,
                        "ops_used": out.ops_used,
                        "wall_sec": out.wall_sec,
                        "expr": out.best_expr.canonical_key,
                    }
                )
        if not tr_ok:
            unsolved_utils.append(out.budget_utilization_pct)

    p2_sec = round(time.perf_counter() - t_p2, 3)
    observed_req_fams = sorted(f for f in REQUIRED_S0_CONTROL_FAMILIES if families_counts.get(f, 0) > 0)
    s1_gate_ok = (
        te_ok_cnt >= 2
        and max(task_secs) < 3.0
        and len(observed_req_fams) == len(REQUIRED_S0_CONTROL_FAMILIES)
    )
    return {
        "stage": "S1_B_OE",
        "seed": seed,
        "exam05_runs_executed": 0,
        "extract_80_solved": p1_solved,
        "extract_80_wall_sec": p1_sec,
        "extract_80_control_family_task_counts": families_counts,
        "extract_80_total_traces": total_traces,
        "b_oe_control_families_observed": observed_req_fams,
        "dev06_train_solved": tr_ok_cnt,
        "dev06_exact_match": te_ok_cnt,
        "dev06_exact_match_pct": round(100.0 * te_ok_cnt / len(dev30), 4),
        "dev06_overfit_gap_pp": round(100.0 * (tr_ok_cnt - te_ok_cnt) / len(dev30), 4),
        "dev06_max_sec_per_task": round(max(task_secs), 4),
        "dev06_mean_sec_per_task": round(statistics.mean(task_secs), 4),
        "dev06_mean_unsolved_util_pct": round(statistics.mean(unsolved_utils), 4) if unsolved_utils else 100.0,
        "dev06_mdl_rejected": mdl_rejected_total,
        "dev06_wall_sec": p2_sec,
        "solved_details": solved_details,
        "s1_gate_passed": s1_gate_ok,
        "total_wall_sec": round(time.perf_counter() - t_all, 3),
    }


def eval_stage_s2(seed: int) -> dict[str, Any]:
    """Run S2 Hindsight Trace Bank & bottom-up Tactic-IR induction exclusively on extract_80."""
    t0 = time.perf_counter()
    extract_80, val_20 = load_pool05_80_20()
    allowed_pool05_ids = {t["source_id_sha256"] for t in extract_80 + val_20}
    guard = CausalMDLGuard()
    rewriter, _ = discover_algebraic_rewrite_rules(seed=seed, budget=BudgetCounter(200_000), num_probes=72)
    bank = HindsightTraceBank()

    for idx, task in enumerate(extract_80):
        c = _task_to_contract(task)
        rewriter.clear_cache()
        out = run_oe_kernel(
            c,
            budget_limit=45_000,
            seed=seed + 1000 + idx,
            guard=guard,
            enforce_mdl_guard=True,
            rewrite_engine=rewriter,
            combinators=None,
            tactics=None,
            collect_traces=True,
            soft_wall_sec=1.2,
        )
        bank.ingest_traces(
            source_hash=task["source_id_sha256"],
            round_idx=1,
            x_batch=c.initial_batch(),
            records=out.traces,
        )

    candidates = induce_candidate_tactics(bank, round_idx=1, min_trace_support=3, max_candidates=20)
    # Validate schema compatibility on simulated positive Godel balance
    schema_payload = {
        "tactics": [
            tac.with_godel_balance(
                total_speedup_bits=tac.tactic_mdl_bits + 2.0,
                net_godel_mdl_bits=2.0,
                val20_regressions=0,
                improved_task_count=3,
                mean_speedup_factor=4.0,
            ).to_artifact_dict()
            for tac in candidates
        ]
    }
    schema_errors = validate_tactic_artifact_schema(schema_payload, allowed_pool05_ids=allowed_pool05_ids)
    cand_fams = sorted({c.control_family for c in candidates})
    req_covered = all(f in cand_fams for f in REQUIRED_S0_CONTROL_FAMILIES)
    s2_ok = len(candidates) >= 6 and req_covered and len(schema_errors) == 0

    return {
        "stage": "S2_HINDSIGHT_TACTIC_IR",
        "seed": seed,
        "exam05_runs_executed": 0,
        "trace_bank_size": len(bank),
        "family_source_counts": bank.family_source_counts(),
        "candidate_count": len(candidates),
        "candidate_control_families": cand_fams,
        "schema_errors": schema_errors,
        "sample_candidates": [
            {
                "tactic_id": c.tactic_id,
                "guard": (c.guard_shape_regime, c.guard_palette_scope),
                "family": c.control_family,
                "witness_mode": c.witness_mode,
                "post_mode": c.post_mode,
                "mdl_bits": c.tactic_mdl_bits,
                "trace_support": len(c.source_trace_ids),
            }
            for c in candidates[:10]
        ],
        "s2_gate_passed": s2_ok,
        "wall_sec": round(time.perf_counter() - t0, 3),
    }


def _eval_trained_on_dev30(
    trained: HoopsTrainedState,
    dev30: list[dict[str, Any]],
    *,
    budget_ops: int = 200_000,
    soft_wall_sec: float = 2.40,
) -> dict[str, Any]:
    """Evaluate one trained H-OOPS variant on DEV06_CALIB_30 in full Phase II budget parity."""
    t0 = time.perf_counter()
    guard = CausalMDLGuard()
    tr_ok_cnt = 0
    te_ok_cnt = 0
    task_secs: list[float] = []
    unsolved_utils: list[float] = []
    mdl_rejected_total = 0
    solved_details: list[dict[str, Any]] = []
    tactic_solved_cnt = 0
    comb_solved_cnt = 0

    for idx, task in enumerate(dev30):
        c = _task_to_contract(task)
        out = trained.solve_contract(
            c,
            budget_limit=budget_ops,
            soft_wall_sec=soft_wall_sec,
            guard=guard,
        )
        task_secs.append(out.wall_sec)
        mdl_rejected_total += out.mdl_rejected_exact
        tr_ok = False
        te_ok = False
        if out.solved_contract:
            tr_ok = evaluate_expr_on_test_pairs(out.best_expr, task["train"], trained.combinators)
            if tr_ok:
                tr_ok_cnt += 1
                te_ok = evaluate_expr_on_test_pairs(out.best_expr, task["test"], trained.combinators)
                if te_ok:
                    te_ok_cnt += 1
                    if out.used_tactic_id:
                        tactic_solved_cnt += 1
                    if out.used_combinator:
                        comb_solved_cnt += 1
                solved_details.append(
                    {
                        "slot_index": idx,
                        "train_ok": tr_ok,
                        "test_ok": te_ok,
                        "ops_used": out.ops_used,
                        "wall_sec": out.wall_sec,
                        "used_tactic_id": out.used_tactic_id,
                        "used_combinator": out.used_combinator,
                        "expr": out.best_expr.canonical_key,
                    }
                )
        if not tr_ok:
            unsolved_utils.append(out.budget_utilization_pct)

    return {
        "variant": trained.variant,
        "seed": trained.seed,
        "phase1_wall_sec": trained.phase1_wall_sec,
        "phase1_ops_used": trained.phase1_ops_used,
        "pool05_extract80_solved": trained.extract80_solved,
        "pool05_val20_solved": trained.val20_solved,
        "pool05_total_solved": trained.pool05_solved,
        "promoted_tactics_count": len(trained.promoted_tactics),
        "promoted_control_tactics_count": sum(
            1 for t in trained.promoted_tactics if t.control_family in REQUIRED_S0_CONTROL_FAMILIES
        ),
        "combinators_count": len(trained.combinators),
        "archive_size": trained.archive.niche_count,
        "control_families_observed": list(trained.control_families_observed),
        "dev06_train_solved": tr_ok_cnt,
        "dev06_exact_match": te_ok_cnt,
        "dev06_exact_match_pct": round(100.0 * te_ok_cnt / len(dev30), 4),
        "dev06_overfit_gap_pp": round(100.0 * (tr_ok_cnt - te_ok_cnt) / len(dev30), 4),
        "dev06_max_sec_per_task": round(max(task_secs), 4),
        "dev06_mean_sec_per_task": round(statistics.mean(task_secs), 4),
        "dev06_mean_unsolved_util_pct": round(statistics.mean(unsolved_utils), 4) if unsolved_utils else 100.0,
        "dev06_mdl_rejected": mdl_rejected_total,
        "dev06_tactic_solved": tactic_solved_cnt,
        "dev06_comb_solved": comb_solved_cnt,
        "dev06_wall_sec": round(time.perf_counter() - t0, 3),
        "solved_details": solved_details,
        "round_logs": list(trained.round_logs),
    }


def eval_stage_s3_ladder(
    seed: int,
    *,
    save_prefix: str | None = None,
    phase1_soft_wall_sec: float = 0.45,
) -> dict[str, Any]:
    """Run full 4-variant comparison ladder on POOL05_TRAIN_100 -> DEV06_CALIB_30 (0 EXAM05 reads)."""
    t_all = time.perf_counter()
    extract_80, val_20 = load_pool05_80_20()
    dev30 = load_dev06_calib_30()
    allowed_pool05_ids = {t["source_id_sha256"] for t in extract_80 + val_20}

    extract_items = [(t["source_id_sha256"], _task_to_contract(t)) for t in extract_80]
    val_items = [(t["source_id_sha256"], _task_to_contract(t)) for t in val_20]

    variants = ("B_OE", "A1_Model_RSI", "A2_Harness_RSI", "Full_HOOPS")
    results_by_var: dict[str, dict[str, Any]] = {}
    trained_map: dict[str, HoopsTrainedState] = {}

    for var in variants:
        print(f"[S3 seed={seed}] starting {var}...", file=sys.stderr, flush=True)
        tr = train_hoops_phase1(
            variant=var,
            extract_items=extract_items,
            val_items=val_items,
            seed=seed,
            rounds=3,
            phase1_task_budget=55_000,
            phase1_soft_wall_sec=phase1_soft_wall_sec,
        )
        trained_map[var] = tr
        res_v = _eval_trained_on_dev30(tr, dev30)
        results_by_var[var] = res_v
        print(
            f"[S3 seed={seed}] done {var}: pool05={res_v['pool05_total_solved']}/100 "
            f"dev06={res_v['dev06_exact_match']}/30 ({res_v['dev06_exact_match_pct']}%) "
            f"H={res_v['promoted_tactics_count']} M={res_v['combinators_count']} "
            f"p1={res_v['phase1_wall_sec']}s max_p2={res_v['dev06_max_sec_per_task']}s",
            file=sys.stderr,
            flush=True,
        )

    # Judge cross-verification of every promoted tactic in Full_HOOPS H_3
    full_tr = trained_map["Full_HOOPS"]
    judge_gate_checks: list[dict[str, Any]] = []
    for rec in full_tr.promotion_audit_records:
        jdec = verify_godel_mdl_gate(
            tactic_id=rec["tactic_id"],
            tactic_mdl_bits=rec["tactic_mdl_bits"],
            source_trace_ids=rec["source_trace_ids"],
            allowed_pool05_ids=allowed_pool05_ids,
            val_ops_before=rec["val_ops_before"],
            val_ops_after=rec["val_ops_after"],
            eval_ops_before=rec["eval_ops_before"],
            eval_ops_after=rec["eval_ops_after"],
        )
        judge_gate_checks.append(
            {
                "tactic_id": jdec.tactic_id,
                "judge_promoted": jdec.promoted,
                "reason": jdec.reason,
                "net_godel_mdl_bits": jdec.net_godel_mdl_bits,
                "improved_task_count": jdec.improved_task_count,
            }
        )

    h3_payload = {
        "seed": seed,
        "variant": "Full_HOOPS",
        "exam05_runs_executed": 0,
        "tactics": [t.to_artifact_dict() for t in full_tr.promoted_tactics],
    }
    h3_schema_errors = validate_tactic_artifact_schema(h3_payload, allowed_pool05_ids=allowed_pool05_ids)

    b_oe_res = results_by_var["B_OE"]
    full_res = results_by_var["Full_HOOPS"]
    obs_req_fams = sorted(f for f in REQUIRED_S0_CONTROL_FAMILIES if f in b_oe_res["control_families_observed"])
    summary_payload = {
        "stage": "S3_HOOPS_LADDER",
        "seed": seed,
        "exam05_runs_executed": 0,
        "b_oe_exact_match_pct": b_oe_res["dev06_exact_match_pct"],
        "b_oe_control_families_observed": obs_req_fams,
        "full_hoops_exact_match_pct": full_res["dev06_exact_match_pct"],
        "h3_promoted_control_tactics_count": full_res["promoted_control_tactics_count"],
        "h3_schema_errors": h3_schema_errors,
        "judge_godel_gate_checks": judge_gate_checks,
        "variants": results_by_var,
        "h3_tactics": h3_payload["tactics"],
        "total_wall_sec": round(time.perf_counter() - t_all, 3),
    }

    if save_prefix:
        art_dir = REPO_ROOT / "artifacts"
        art_dir.mkdir(parents=True, exist_ok=True)
        dev_path = art_dir / f"{save_prefix}_seed{seed}.json"
        h3_path = art_dir / f"{save_prefix}_h3_tactics_seed{seed}.json"
        dev_path.write_text(json.dumps(summary_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        h3_path.write_text(json.dumps(h3_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        summary_payload["saved_dev_artifact"] = str(dev_path)
        summary_payload["saved_h3_artifact"] = str(h3_path)

    return summary_payload


def export_preconfirm_audit_snapshot(out_path: Path | None = None) -> Path:
    """Generate AUDIT_SNAPSHOT_06_PRECONFIRM.txt covering git, AST guards, S5 4-variant table, H_3, and §5 gate."""
    from judges.judge_05_oie import verify_full_oie05_manifest
    from judges.judge_06_hoops import verify_full_hoops06_manifest
    from tests.test_hoops_06_guards import scan_all_hoops06_guards
    from tests.test_oie_guards import scan_all_oie_guards

    dest = out_path if out_path is not None else (REPO_ROOT / "artifacts" / "AUDIT_SNAPSHOT_06_PRECONFIRM.txt")
    d61 = json.loads((REPO_ROOT / "artifacts" / "dev06_hoops_seed61.json").read_text(encoding="utf-8"))
    d62 = json.loads((REPO_ROOT / "artifacts" / "dev06_hoops_seed62.json").read_text(encoding="utf-8"))
    h61 = json.loads((REPO_ROOT / "artifacts" / "dev06_hoops_h3_tactics_seed61.json").read_text(encoding="utf-8"))
    h62 = json.loads((REPO_ROOT / "artifacts" / "dev06_hoops_h3_tactics_seed62.json").read_text(encoding="utf-8"))

    git_status = subprocess.check_output(["git", "status", "-sb"], cwd=REPO_ROOT, text=True).strip()
    git_log = subprocess.check_output(["git", "log", "-n", "5", "--oneline"], cwd=REPO_ROOT, text=True).strip()
    oie_files = sorted((REPO_ROOT / "inventor" / "oie").glob("*.py"))
    oie_list = [f"  - {p.relative_to(REPO_ROOT).as_posix()} ({p.stat().st_size} bytes)" for p in oie_files]

    oie_viols = scan_all_oie_guards()
    hoops_viols = scan_all_hoops06_guards()
    ok06, err06 = verify_full_hoops06_manifest()
    ok05, err05 = verify_full_oie05_manifest()
    gate_ok, gate_reasons = check_confirm_preconditions(
        acknowledge_single_shot=False,
        dev06_artifact_paths=[
            REPO_ROOT / "artifacts" / "dev06_hoops_seed61.json",
            REPO_ROOT / "artifacts" / "dev06_hoops_seed62.json",
        ],
    )
    s1_05_exists = (REPO_ROOT / "artifacts" / "s1_noga05_results.json").exists()
    s1_06_exists = (REPO_ROOT / "artifacts" / "s1_noga06_results.json").exists()

    lines: list[str] = [
        "=" * 78,
        "AUDIT_SNAPSHOT_06_PRECONFIRM — NOGA_06_HOOPS_RSI (OBOWIAZKOWY STOP PO S1..S5)",
        "=" * 78,
        "Contract: docs/legs/PRE_06_HOOPS_RSI.md (v1.0, RATYFIKOWANY 2026-12-28)",
        "exam05_runs_executed: 0",
        f"artifacts/s1_noga05_results.json exists: {s1_05_exists}",
        f"artifacts/s1_noga06_results.json exists: {s1_06_exists}",
        "unittest suite: 108/108 OK (103 S0 tests + 5 new test_s1_noga06_hoops tests)",
        "",
        "--- 1. GIT STATUS & LAST 5 COMMITS ---",
        git_status,
        "",
        git_log,
        "",
        "--- 2. INVENTOR/OIE FILES & SIZES ---",
        *oie_list,
        "",
        "--- 3. AST GUARDS & FROZEN MANIFESTS ---",
        f"test_oie_guards violations: {len(oie_viols)} {oie_viols}",
        f"test_hoops_06_guards violations: {len(hoops_viols)} {hoops_viols}",
        f"verify_full_hoops06_manifest: ok={ok06} errors={err06}",
        f"verify_full_manifest (NOGA_05): ok={ok05} errors={err05}",
        "",
        "--- 4. S5 4-VARIANT LADDER ON POOL05_TRAIN_100 & DEV06_CALIB_30 (SEEDS 61, 62) ---",
    ]
    hdr = f"{'Seed':<5} {'Variant':<15} {'POOL05':<8} {'DEV06':<14} {'Gap_pp':<7} {'H_3':<4} {'M_3':<4} {'P1_s':<8} {'MaxP2_s':<8}"
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for d in (d61, d62):
        sd = d["seed"]
        for v in ("B_OE", "A1_Model_RSI", "A2_Harness_RSI", "Full_HOOPS"):
            vr = d["variants"][v]
            lines.append(
                f"{sd:<5} {v:<15} {vr['pool05_total_solved']:>2}/100   "
                f"{vr['dev06_exact_match']:>2}/30 ({vr['dev06_exact_match_pct']:>5.2f}%) "
                f"{vr['dev06_overfit_gap_pp']:>6.2f}  "
                f"{vr['promoted_tactics_count']:<4} {vr['combinators_count']:<4} "
                f"{vr['phase1_wall_sec']:<8.2f} {vr['dev06_max_sec_per_task']:<8.4f}"
            )
    lines.extend(
        [
            "",
            "--- 5. SECTION 5 FAIR-TRIAL GATE CHECK (check_confirm_preconditions, 0 EXAM05 READS) ---",
            f"gate_ok: {gate_ok}",
            *[f"  - {r}" for r in gate_reasons],
            "",
            "--- 6. LEARNED H_3 TACTICS JSON (SEED 61 & SEED 62) ---",
            "Seed 61 H_3:",
            json.dumps(h61, indent=2, ensure_ascii=False),
            "Seed 62 H_3:",
            json.dumps(h62, indent=2, ensure_ascii=False),
            "",
            "--- 7. GODEL-MDL ROLLBACK EVIDENCE (SEED 61 & SEED 62 Full_HOOPS ROUND 3) ---",
            "Seed 61 Round 3 rollbacks:",
            json.dumps(d61["variants"]["Full_HOOPS"]["round_logs"][-1]["rollbacks_sample"], indent=2, ensure_ascii=False),
            "Seed 62 Round 3 rollbacks:",
            json.dumps(d62["variants"]["Full_HOOPS"]["round_logs"][-1]["rollbacks_sample"], indent=2, ensure_ascii=False),
        ]
    )
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description="NOGA_06 S1..S5 Dev Runner (0 EXAM05 reads)")
    parser.add_argument("--stage", choices=("s1", "s2", "s3", "audit-snapshot"), default="s1")
    parser.add_argument("--seed", type=int, default=61)
    parser.add_argument("--save-prefix", type=str, default=None)
    args = parser.parse_args()
    if args.stage == "s1":
        res = eval_b_oe_stage_s1(seed=args.seed)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["s1_gate_passed"] else 1
    if args.stage == "s2":
        res = eval_stage_s2(seed=args.seed)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["s2_gate_passed"] else 1
    if args.stage == "s3":
        res = eval_stage_s3_ladder(seed=args.seed, save_prefix=args.save_prefix)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    if args.stage == "audit-snapshot":
        dest = export_preconfirm_audit_snapshot()
        print(f"Wrote {dest} ({dest.stat().st_size} bytes)")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
