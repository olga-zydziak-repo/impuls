"""DEV_ARC3 & SynthMoore3LevelGame evaluation runner for NOGA_07_ARC3_OMM (S1..S5 only).

Strict hygiene:
  - Operates ONLY on DEV_ARC3 (10 games via Arc3OfflineBroker) and SynthMoore3LevelGame.
  - NEVER touches EXAM_ARC3 or .arc3_exam_vault/ (`exam_arc3_runs_executed == 0`).
  - Logs diagnostics strictly with anonymous `episode_idx` (0..9) — never prints game_ids in
    per-episode diagnostic traces so method engineering remains game-blind.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any

from inventor.arc3.baseline_b1 import B1NoveltyProbeAgent
from judges.arc3_broker import Arc3EpisodeSummary, Arc3OfflineBroker
from judges.arc3_synth_moore import SynthMoore3LevelGame
from judges.judge_07_arc3 import (
    BUDGET_ACTIONS_07,
    DEV_SEEDS_07,
    DEV_VAULT_DIR,
    MAX_WALL_SEC_07,
    load_arc3_07_splits,
    run_b0_policy_on_handle,
)
from tests.test_arc3_07_guards import scan_arc3_package

REPO_ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS_DIR = REPO_ROOT / "artifacts"


def _make_agent(variant: str, seed: int) -> Any:
    if variant == "B1_NoveltyProbe":
        return B1NoveltyProbeAgent(seed=seed)
    if variant in ("A1_OMM_NoRSI", "Full_OMM_RSI"):
        from inventor.arc3.agent import OmmRsiAgent

        return OmmRsiAgent(mode=variant, seed=seed)
    raise ValueError(f"Unknown variant: {variant}")


def evaluate_variant_on_dev(
    variant: str,
    *,
    seed: int,
    max_actions: int = BUDGET_ACTIONS_07,
    max_wall_sec: float = MAX_WALL_SEC_07,
) -> dict[str, Any]:
    splits = load_arc3_07_splits()
    dev_ids = list(splits["DEV_ARC3"])
    exam_set = set(splits["EXAM_ARC3"])

    broker = Arc3OfflineBroker(
        environments_dir=DEV_VAULT_DIR,
        forbidden_game_ids=exam_set,
        max_actions_per_game=max_actions,
        max_wall_sec_per_game=max_wall_sec,
    )

    per_episode: list[dict[str, Any]] = []
    summaries: list[Arc3EpisodeSummary] = []
    l1_traces: dict[int, list[Any]] = {}

    for ep_idx, gid in enumerate(dev_ids):
        ep_seed = int(seed) * 1000 + ep_idx
        handle = broker.open_offline_episode(
            gid,
            episode_idx=ep_idx,
            seed=ep_seed,
            max_actions=max_actions,
            max_wall_sec=max_wall_sec,
        )
        if variant == "B0_Centroid":
            run_b0_policy_on_handle(handle, policy="B0_Centroid", seed=ep_seed)
            diag: dict[str, Any] = {
                "policy": "B0_Centroid",
                "dynamic_1step_obj_acc_after_50": 0.0,
                "mean_mental_steps_per_real_action": 0.0,
            }
        else:
            agent = _make_agent(variant, ep_seed)
            diag = agent.run_episode(handle)
        summary = broker.close_episode(handle)
        summaries.append(summary)

        if "level1_action_trace" in diag:
            l1_traces[ep_idx] = list(diag.pop("level1_action_trace"))

        per_episode.append(
            {
                "episode_idx": ep_idx,
                "actions_used": summary.actions_used,
                "scorecard_actions": summary.scorecard_actions,
                "scorecard_runs_count": summary.scorecard_runs_count,
                "resets_called": summary.resets_called,
                "game_overs": summary.game_overs,
                "levels_completed": summary.levels_completed,
                "win_levels": summary.win_levels,
                "level_actions": summary.level_actions,
                "rhae_score": round(summary.rhae_score, 6),
                "wall_sec": round(summary.wall_sec, 4),
                "terminated_by": summary.terminated_by,
                "diag": diag,
            }
        )

    rhaes = [s.rhae_score for s in summaries]
    levels = [s.levels_completed for s in summaries]
    walls = [s.wall_sec for s in summaries]
    game_overs = [s.game_overs for s in summaries]

    dyn_accs = [
        float(e["diag"].get("dynamic_1step_obj_acc_after_50", 0.0))
        for e in per_episode
        if int(e["diag"].get("dynamic_1step_total_after_50", 0)) > 0
    ]
    dyn_exact_sum = sum(int(e["diag"].get("dynamic_1step_exact_after_50", 0)) for e in per_episode)
    dyn_total_sum = sum(int(e["diag"].get("dynamic_1step_total_after_50", 0)) for e in per_episode)
    dyn_weighted_acc = (dyn_exact_sum / dyn_total_sum) if dyn_total_sum > 0 else 0.0

    mental_total = sum(int(e["diag"].get("mental_steps_total", 0)) for e in per_episode)
    real_total = sum(s.actions_used for s in summaries)
    mean_mental_ratio = mental_total / max(1, real_total)

    l1_wins_ep = [e for e in per_episode if e["levels_completed"] >= 1]
    nonempty_pkg_all_l1 = (
        len(l1_wins_ep) > 0
        and all(bool(e["diag"].get("transfer_packages_count", 0) > 0) for e in l1_wins_ep)
    )

    return {
        "variant": variant,
        "seed": int(seed),
        "games_evaluated": len(summaries),
        "mean_rhae": round(statistics.mean(rhaes), 6),
        "total_levels_completed": sum(levels),
        "games_reaching_level2": sum(1 for lv in levels if lv >= 2),
        "total_game_overs": sum(game_overs),
        "all_runs_count_eq_1": all(s.scorecard_runs_count == 1 for s in summaries),
        "mean_wall_sec": round(statistics.mean(walls), 4),
        "max_wall_sec": round(max(walls), 4),
        "dynamic_1step_obj_acc_after_50_micro": round(dyn_weighted_acc, 6),
        "dynamic_1step_obj_acc_after_50_macro": round(statistics.mean(dyn_accs), 6) if dyn_accs else 0.0,
        "dynamic_1step_counts_after_50": [dyn_exact_sum, dyn_total_sum],
        "mean_mental_steps_per_real_action": round(mean_mental_ratio, 4),
        "nonempty_transfer_pkg_on_all_l1_wins": nonempty_pkg_all_l1,
        "per_episode": per_episode,
        "_l1_traces": l1_traces,
    }


def evaluate_on_synth_moore(seed: int = 71) -> dict[str, Any]:
    """Evaluate real A1_OMM_NoRSI vs Full_OMM_RSI on frozen SynthMoore3LevelGame."""
    broker = Arc3OfflineBroker(max_actions_per_game=BUDGET_ACTIONS_07, max_wall_sec_per_game=MAX_WALL_SEC_07)
    out: dict[str, Any] = {}
    traces: dict[str, list[Any]] = {}
    for variant in ("A1_OMM_NoRSI", "Full_OMM_RSI"):
        g = SynthMoore3LevelGame(f"synth-{variant}")
        h = broker.open_synthetic_episode(g, episode_idx=0)
        agent = _make_agent(variant, seed)
        diag = agent.run_episode(h)
        s = broker.close_episode(h)
        traces[variant] = list(diag.pop("level1_action_trace", []))
        out[variant] = {
            "final_state": s.final_state,
            "levels_completed": s.levels_completed,
            "actions_used": s.actions_used,
            "level_actions": s.level_actions,
            "levels_2_3_actions": sum(s.level_actions[1:]),
            "rhae_score": round(s.rhae_score, 6),
            "scorecard_runs_count": s.scorecard_runs_count,
            "wall_sec": round(s.wall_sec, 4),
            "diag": diag,
        }
    l23_a1 = out["A1_OMM_NoRSI"]["levels_2_3_actions"]
    l23_full = out["Full_OMM_RSI"]["levels_2_3_actions"]
    out["level1_trajectory_identical"] = traces["A1_OMM_NoRSI"] == traces["Full_OMM_RSI"]
    out["levels_2_3_action_ratio"] = round(l23_a1 / max(1, l23_full), 4)
    out["full_synth_frame_acc"] = float(out["Full_OMM_RSI"]["diag"].get("synth_frame_pred_acc", 0.0))
    return out


def write_audit_snapshot_07_preconfirm() -> Path:
    """Generate artifacts/AUDIT_SNAPSHOT_07_PRECONFIRM.txt cleanly from saved DEV artifacts."""
    import subprocess
    from judges.judge_07_arc3 import (
        EXAM_VAULT_DIR,
        check_confirm_preconditions_07,
        verify_arc3_07_splits_and_isolation,
        verify_full_arc3_07_manifest,
    )

    a71 = json.loads((ARTIFACTS_DIR / "dev07_arc3_seed71.json").read_text(encoding="utf-8"))
    a72 = json.loads((ARTIFACTS_DIR / "dev07_arc3_seed72.json").read_text(encoding="utf-8"))
    ast_res = scan_arc3_package()
    man_res = verify_full_arc3_07_manifest()
    iso_res = verify_arc3_07_splits_and_isolation(allow_exam_vault=False)
    pre_res = check_confirm_preconditions_07(dev_artifacts=[a71, a72], acknowledge_single_shot=False)

    g_status = subprocess.check_output(["git", "status", "-sb"], cwd=str(REPO_ROOT), text=True).strip()
    g_log = subprocess.check_output(["git", "log", "-n", "5", "--oneline"], cwd=str(REPO_ROOT), text=True).strip()
    arc3_files = sorted((REPO_ROOT / "inventor" / "arc3").rglob("*.py"))

    lines: list[str] = [
        "=" * 78,
        "AUDIT_SNAPSHOT_07_PRECONFIRM — NOGA_07_ARC3_OMM (PRE_07_ARC3_OMM v1.0)",
        "=" * 78,
        "",
        "1. GIT STATUS & LOG (TOP 5)",
        "---------------------------",
        g_status,
        "",
        g_log,
        "",
        "2. INVENTOR/ARC3/ FILE INVENTORY",
        "--------------------------------",
    ]
    for f in arc3_files:
        rel = f.relative_to(REPO_ROOT).as_posix()
        n_lines = len(f.read_text(encoding="utf-8").splitlines())
        lines.append(f"  - {rel}: {f.stat().st_size} bytes ({n_lines} lines)")

    lines.extend(
        [
            "",
            "3. AST GUARD, THREE FROZEN MANIFESTS & EXAM_ARC3 PHYSICAL ISOLATION",
            "-------------------------------------------------------------------",
            "AST Guard: " + json.dumps(ast_res, ensure_ascii=False),
            "Manifests: " + json.dumps(man_res, ensure_ascii=False),
            "Isolation: " + json.dumps(iso_res, ensure_ascii=False),
            f".arc3_exam_vault exists: {EXAM_VAULT_DIR.exists()}",
            f"exam_arc3_runs_executed: {iso_res['exam_arc3_runs_executed']}",
            "",
            "4. SYNTHETIC 3-LEVEL MOORE GAME (S0.2 / §5A — Full_OMM_RSI vs A1_OMM_NoRSI)",
            "---------------------------------------------------------------------------",
        ]
    )
    sm = a71["synth_moore"]
    for vn in ("A1_OMM_NoRSI", "Full_OMM_RSI"):
        v = sm[vn]
        lines.append(
            f"  {vn}: state={v['final_state']}, levels={v['levels_completed']}, "
            f"actions={v['actions_used']} (per_level={v['level_actions']}, L2+L3={v['levels_2_3_actions']}), "
            f"RHAE={v['rhae_score']}, runs={v['scorecard_runs_count']}, "
            f"frame_acc={v['diag']['synth_frame_pred_acc']}, "
            f"mental/real={v['diag']['mean_mental_steps_per_real_action']}"
        )
    lines.extend(
        [
            f"  level1_trajectory_identical: {sm['level1_trajectory_identical']}",
            f"  levels_2_3_action_ratio:     {sm['levels_2_3_action_ratio']}x (required >= 2.0x)",
            f"  full_synth_frame_acc:        {sm['full_synth_frame_acc']} (required >= 0.95)",
            "",
            "5. FULL 4-VARIANT LADDER ON DEV_ARC3 (10 GAMES, 1 500 ACTIONS/GAME, SEEDS 71 & 72)",
            "----------------------------------------------------------------------------------",
        ]
    )
    hdr = f"{'Variant':<18} {'Seed':>4} {'RHAE':>10} {'Lvls':>5} {'L2+':>4} {'GO':>5} {'DynAcc>50':>10} {'Ment/Act':>9} {'MaxSec':>8} {'L1Par':>6}"
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for seed_art in (a71, a72):
        s = seed_art["seed"]
        l1p = seed_art["level1_parity_a1_vs_full"]
        for vn in ("B0_Centroid", "B1_NoveltyProbe", "A1_OMM_NoRSI", "Full_OMM_RSI"):
            r = seed_art["variants"][vn]
            par_str = str(l1p) if vn in ("A1_OMM_NoRSI", "Full_OMM_RSI") else "-"
            lines.append(
                f"{vn:<18} {s:>4} {r['mean_rhae']:>10.6f} {r['total_levels_completed']:>5} "
                f"{r['games_reaching_level2']:>4} {r['total_game_overs']:>5} "
                f"{r['dynamic_1step_obj_acc_after_50_micro']:>10.4f} "
                f"{r['mean_mental_steps_per_real_action']:>9.2f} {r['max_wall_sec']:>8.4f} {par_str:>6}"
            )

    lines.extend(
        [
            "",
            "6. SAMPLE TRANSFER PACKAGES (M_l, Phi_WIN, Phi_LOSE, H_l) — ANONYMOUS EPISODE_IDX ONLY",
            "--------------------------------------------------------------------------------------",
            "  [A] SynthMoore3LevelGame (Full_OMM_RSI transfer packages):",
            json.dumps(sm["Full_OMM_RSI"]["diag"]["transfer_packages"], indent=2, ensure_ascii=False),
            "",
            "  [B] DEV_ARC3 Seed 71 Full_OMM_RSI episodes with completed Level >= 1 (anonymous episode_idx):",
        ]
    )
    for ep in a71["variants"]["Full_OMM_RSI"]["per_episode"]:
        pkgs = ep["diag"].get("transfer_packages", [])
        if pkgs:
            lines.append(
                f"  -- episode_idx={ep['episode_idx']}, levels_completed={ep['levels_completed']}, "
                f"rhae={ep['rhae_score']}, dyn_acc={ep['diag']['dynamic_1step_obj_acc_after_50']}:"
            )
            lines.append(json.dumps(pkgs, indent=2, ensure_ascii=False))

    lines.extend(
        [
            "",
            "7. RAW RESULT OF check_confirm_preconditions_07 (WITHOUT --i-acknowledge-single-shot-exam-arc3)",
            "-----------------------------------------------------------------------------------------------",
            json.dumps(pre_res, indent=2, ensure_ascii=False),
            "",
        ]
    )
    out_p = ARTIFACTS_DIR / "AUDIT_SNAPSHOT_07_PRECONFIRM.txt"
    out_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_p


def main() -> int:
    parser = argparse.ArgumentParser(description="DEV_ARC3 evaluation runner for NOGA_07 S1..S5")
    parser.add_argument(
        "--variants",
        nargs="+",
        default=["B1_NoveltyProbe"],
        choices=["B0_Centroid", "B1_NoveltyProbe", "A1_OMM_NoRSI", "Full_OMM_RSI"],
    )
    parser.add_argument("--seeds", nargs="+", type=int, default=list(DEV_SEEDS_07))
    parser.add_argument("--budget", type=int, default=BUDGET_ACTIONS_07)
    parser.add_argument("--synth", action="store_true", help="Also run SynthMoore3LevelGame test")
    parser.add_argument("--save-dev-artifacts", action="store_true", help="Save artifacts/dev07_arc3_seed{s}.json")
    parser.add_argument("--write-audit-snapshot", action="store_true", help="Write AUDIT_SNAPSHOT_07_PRECONFIRM.txt only")
    args = parser.parse_args()

    if args.write_audit_snapshot:
        p = write_audit_snapshot_07_preconfirm()
        print(f"Wrote {p.as_posix()} ({p.stat().st_size} bytes)")
        return 0

    ast_res = scan_arc3_package()
    if not ast_res["ok"]:
        raise RuntimeError(f"AST guard failed before run: {ast_res['violations']}")

    t0 = time.perf_counter()
    synth_res = evaluate_on_synth_moore(seed=args.seeds[0]) if args.synth else None

    all_runs: dict[str, dict[str, Any]] = {}
    for seed in args.seeds:
        seed_out: dict[str, Any] = {}
        l1_by_var: dict[str, dict[int, list[Any]]] = {}
        for var in args.variants:
            rep = evaluate_variant_on_dev(var, seed=seed, max_actions=args.budget)
            l1_by_var[var] = rep.pop("_l1_traces")
            seed_out[var] = rep

        l1_parity = None
        if "A1_OMM_NoRSI" in l1_by_var and "Full_OMM_RSI" in l1_by_var:
            l1_parity = l1_by_var["A1_OMM_NoRSI"] == l1_by_var["Full_OMM_RSI"]
        seed_out["level1_parity_a1_vs_full"] = l1_parity
        all_runs[str(seed)] = seed_out

        if args.save_dev_artifacts and "Full_OMM_RSI" in seed_out and "A1_OMM_NoRSI" in seed_out:
            full_rep = seed_out["Full_OMM_RSI"]
            a1_rep = seed_out["A1_OMM_NoRSI"]
            dev_art = {
                "schema": "ARC3_07_DEV_EVAL_V1",
                "seed": int(seed),
                "exam_arc3_runs_executed": 0,
                "level1_parity_a1_vs_full": l1_parity,
                "dynamic_1step_obj_acc_after_50": full_rep["dynamic_1step_obj_acc_after_50_micro"],
                "mean_mental_steps_per_real_action": full_rep["mean_mental_steps_per_real_action"],
                "max_wall_sec_per_game": full_rep["max_wall_sec"],
                "nonempty_transfer_pkg_on_all_l1_wins": full_rep["nonempty_transfer_pkg_on_all_l1_wins"],
                "synth_moore_frame_acc": synth_res["full_synth_frame_acc"] if synth_res else 0.0,
                "synth_moore_l23_action_ratio": synth_res["levels_2_3_action_ratio"] if synth_res else 0.0,
                "full_omm_rsi_rhae": full_rep["mean_rhae"],
                "a1_omm_norsi_rhae": a1_rep["mean_rhae"],
                "b1_novelty_probe_rhae": seed_out.get("B1_NoveltyProbe", {}).get("mean_rhae"),
                "b0_centroid_rhae": seed_out.get("B0_Centroid", {}).get("mean_rhae"),
                "variants": seed_out,
                "synth_moore": synth_res,
            }
            ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
            out_path = ARTIFACTS_DIR / f"dev07_arc3_seed{seed}.json"
            out_path.write_text(json.dumps(dev_art, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    summary = {
        "ast_guard": ast_res,
        "synth_moore": synth_res,
        "dev_runs_summary": {
            s_key: {
                v_name: {
                    k: v_rep[k]
                    for k in (
                        "mean_rhae",
                        "total_levels_completed",
                        "games_reaching_level2",
                        "total_game_overs",
                        "all_runs_count_eq_1",
                        "mean_wall_sec",
                        "max_wall_sec",
                        "dynamic_1step_obj_acc_after_50_micro",
                        "mean_mental_steps_per_real_action",
                        "nonempty_transfer_pkg_on_all_l1_wins",
                    )
                }
                for v_name, v_rep in s_val.items()
                if isinstance(v_rep, dict) and "mean_rhae" in v_rep
            }
            for s_key, s_val in all_runs.items()
        },
        "level1_parity": {s_key: s_val["level1_parity_a1_vs_full"] for s_key, s_val in all_runs.items()},
        "wall_sec_total": round(time.perf_counter() - t0, 3),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
