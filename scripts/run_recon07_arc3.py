"""RECON_07_ARC3 technical probe for ARC-AGI-3 in OperationMode.OFFLINE.

Strict research hygiene invariants:
  - BLIND VAULT: Never reads, opens, parses, or inspects any file inside environments_dir
    or game source definitions; never uses inspect.getsource, env.__dict__, or copy.deepcopy.
  - EXAM ISOLATION: When full public pool (>= 20 games) is available, performs deterministic
    40%/60% split (seed=202607) into DEV_ARC3 and EXAM_ARC3 and NEVER invokes make()/reset()/step()
    on any EXAM_ARC3 game (exam_arc3_runs_executed == 0).
  - Two-phase CLI:
      --sync-dev-vault : fetches public catalog, saves candidate split, caches ONLY DEV_ARC3
                         into .arc3_offline_vault/ (network step).
      --probe-offline  : runs strictly in OperationMode.OFFLINE on .arc3_offline_vault/
                         (works completely without network access) and writes
                         artifacts/recon07_arc3_probe.json.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import random
import statistics
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

# Ensure matplotlib uses a writable temp dir before arc_agi imports it
if "MPLCONFIGDIR" not in os.environ:
    _mpl_dir = Path(tempfile.gettempdir()) / "impuls_mpl_cache"
    _mpl_dir.mkdir(parents=True, exist_ok=True)
    os.environ["MPLCONFIGDIR"] = str(_mpl_dir)

import arc_agi
import arcengine
import numpy as np
from arc_agi import Arcade, OperationMode
from arcengine import GameAction, GameState

REPO_ROOT = Path(__file__).resolve().parent.parent
VAULT_DIR = REPO_ROOT / ".arc3_offline_vault"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"
SPLITS_PATH = ARTIFACTS_DIR / "recon07_arc3_candidate_splits.json"
PROBE_PATH = ARTIFACTS_DIR / "recon07_arc3_probe.json"

SPLIT_SEED: int = 202607
DEV_FRACTION: float = 0.40
ACTION_MAP: dict[int, GameAction] = {int(a.value): a for a in GameAction}


def _check_api_key_presence() -> dict[str, bool]:
    """Check presence of ARC_API_KEY in environment or .env without ever exposing its value."""
    in_env = bool(os.environ.get("ARC_API_KEY", "").strip())
    dotenv_path = REPO_ROOT / ".env"
    dotenv_exists = dotenv_path.exists()
    in_dotenv = False
    if dotenv_exists:
        for line in dotenv_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and stripped.startswith("ARC_API_KEY="):
                val = stripped.split("=", 1)[1].strip().strip('"').strip("'")
                if val:
                    in_dotenv = True
                    break
    return {
        "arc_api_key_in_env": in_env,
        "dotenv_exists": dotenv_exists,
        "arc_api_key_in_dotenv": in_dotenv,
    }


def _versions_info() -> dict[str, str]:
    return {
        "python": sys.version.split()[0],
        "arc_agi": importlib.metadata.version("arc-agi"),
        "arcengine": importlib.metadata.version("arcengine"),
        "numpy": importlib.metadata.version("numpy"),
    }


def _normalize_available_actions(raw_actions: Any) -> list[GameAction]:
    """Normalize FrameDataRaw.available_actions (list of int or GameAction) into non-RESET GameActions."""
    out: list[GameAction] = []
    if not raw_actions:
        return out
    for item in raw_actions:
        if isinstance(item, GameAction):
            act = item
        else:
            act = ACTION_MAP.get(int(item))
        if act is not None and act != GameAction.RESET:
            out.append(act)
    return out


def _extract_last_frame(obs: Any) -> np.ndarray | None:
    """Return latest 64x64 uint8/int numpy array from obs.frame sequence."""
    frames = getattr(obs, "frame", None)
    if frames is None or len(frames) == 0:
        return None
    arr = np.asarray(frames[-1])
    if arr.ndim == 3 and arr.shape[0] == 1:
        arr = arr[0]
    return arr


def _connected_components_4(grid: np.ndarray, *, same_color: bool) -> list[list[tuple[int, int]]]:
    """Extract 4-connected non-background components after subtracting modal background color."""
    h, w = grid.shape
    flat = grid.ravel().tolist()
    bg_color = Counter(flat).most_common(1)[0][0]
    visited = bytearray(h * w)
    comps: list[list[tuple[int, int]]] = []
    for r in range(h):
        row_off = r * w
        for c in range(w):
            idx = row_off + c
            if visited[idx]:
                continue
            val = flat[idx]
            if val == bg_color:
                visited[idx] = 1
                continue
            stack = [(r, c)]
            visited[idx] = 1
            comp: list[tuple[int, int]] = []
            while stack:
                cr, cc = stack.pop()
                comp.append((cr, cc))
                if cr > 0:
                    ni = (cr - 1) * w + cc
                    if not visited[ni] and (flat[ni] == val if same_color else flat[ni] != bg_color):
                        visited[ni] = 1
                        stack.append((cr - 1, cc))
                if cr + 1 < h:
                    ni = (cr + 1) * w + cc
                    if not visited[ni] and (flat[ni] == val if same_color else flat[ni] != bg_color):
                        visited[ni] = 1
                        stack.append((cr + 1, cc))
                if cc > 0:
                    ni = cr * w + (cc - 1)
                    if not visited[ni] and (flat[ni] == val if same_color else flat[ni] != bg_color):
                        visited[ni] = 1
                        stack.append((cr, cc - 1))
                if cc + 1 < w:
                    ni = cr * w + (cc + 1)
                    if not visited[ni] and (flat[ni] == val if same_color else flat[ni] != bg_color):
                        visited[ni] = 1
                        stack.append((cr, cc + 1))
            comps.append(comp)
    return comps


def sync_dev_vault() -> dict[str, Any]:
    """Fetch public game list, compute blind 40/60 split (seed=202607), and cache ONLY DEV_ARC3 games."""
    VAULT_DIR.mkdir(parents=True, exist_ok=True)
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

    key_info = _check_api_key_presence()
    arcade_norm = Arcade(
        operation_mode=OperationMode.NORMAL,
        environments_dir=str(VAULT_DIR),
    )
    public_envs = arcade_norm.get_environments()
    all_ids = sorted({e.game_id for e in public_envs})
    n_total = len(all_ids)
    full_public_set = n_total >= 20

    if full_public_set:
        rng = random.Random(SPLIT_SEED)
        shuffled = list(all_ids)
        rng.shuffle(shuffled)
        n_dev = round(n_total * DEV_FRACTION)
        dev_ids = sorted(shuffled[:n_dev])
        exam_ids = sorted(shuffled[n_dev:])
        split_payload = {
            "split_seed": SPLIT_SEED,
            "dev_fraction": DEV_FRACTION,
            "full_public_set_available": True,
            "total_public_games": n_total,
            "dev_count": len(dev_ids),
            "exam_count": len(exam_ids),
            "DEV_ARC3": dev_ids,
            "EXAM_ARC3": exam_ids,
            "exam_arc3_runs_executed": 0,
            "note": "Blind split computed strictly from lexicographically sorted public game IDs; EXAM_ARC3 never instantiated.",
        }
        SPLITS_PATH.write_text(json.dumps(split_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        games_to_cache = dev_ids
    else:
        dev_ids = all_ids
        exam_ids = []
        games_to_cache = all_ids

    # Cache ONLY DEV_ARC3 (never calling make() on EXAM_ARC3!)
    cached_ok: list[str] = []
    for gid in games_to_cache:
        wrapper = arcade_norm.make(gid, save_recording=False)
        if wrapper is not None:
            cached_ok.append(gid)
    # Close the sync scorecard cleanly
    try:
        arcade_norm.close_scorecard()
    except Exception:
        pass

    # Verify offline visibility without network
    arcade_off = Arcade(operation_mode=OperationMode.OFFLINE, environments_dir=str(VAULT_DIR))
    offline_ids = sorted({e.game_id for e in arcade_off.get_environments()})

    return {
        "phase": "sync_dev_vault",
        "versions": _versions_info(),
        "api_key_presence": key_info,
        "total_public_games": n_total,
        "full_public_set_available": full_public_set,
        "dev_arc3_count": len(dev_ids),
        "exam_arc3_count": len(exam_ids),
        "dev_cached_ok": len(cached_ok),
        "offline_vault_game_ids": offline_ids,
        "exam_arc3_overlap_in_vault": len(set(offline_ids) & set(exam_ids)),
        "exam_arc3_runs_executed": 0,
        "splits_file": str(SPLITS_PATH) if full_public_set else None,
    }


def _probe_api_and_scorecard_offline(arcade_off: Arcade, sample_gid: str) -> dict[str, Any]:
    """Probe exact FrameDataRaw contract, ACTION6 data format, and offline Scorecard reset/step accounting."""
    card_id = arcade_off.create_scorecard()
    env = arcade_off.make(sample_gid, scorecard_id=card_id, save_recording=False)
    if env is None:
        raise RuntimeError(f"Offline make({sample_gid}) returned None")

    # 1) Inspect observation available immediately after make() (before any reset)
    obs0 = env.observation_space
    if obs0 is None:
        obs0 = env.reset()
    if obs0 is None:
        raise RuntimeError(f"Offline initial observation returned None for {sample_gid}")
    sc_after_make = arcade_off.get_scorecard(card_id)

    frames0 = obs0.frame
    arr0 = _extract_last_frame(obs0)
    assert arr0 is not None
    avail0 = _normalize_available_actions(obs0.available_actions)

    # 2) Execute 3 concrete steps (including ACTION6 if available)
    step_subframe_counts: list[int] = []
    action6_tested = False
    action6_ok = False
    for s_idx in range(3):
        if GameAction.ACTION6 in avail0 and not action6_tested:
            action6_tested = True
            obs_s = env.step(GameAction.ACTION6, data={"x": 32, "y": 32})
            action6_ok = obs_s is not None
        elif avail0:
            obs_s = env.step(avail0[s_idx % len(avail0)])
        else:
            obs_s = env.step(GameAction.ACTION1)
        if obs_s is not None:
            step_subframe_counts.append(len(obs_s.frame))

    sc_after_3steps = arcade_off.get_scorecard(card_id)

    # 3) Test in-level reset via step(GameAction.RESET)
    _ = env.step(GameAction.RESET)
    sc_after_step_reset = arcade_off.get_scorecard(card_id)

    # 4) Test full wrapper reset via env.reset()
    _ = env.reset()
    sc_after_env_reset = arcade_off.get_scorecard(card_id)
    sc_closed = arcade_off.close_scorecard(card_id)

    def _extract_run_counters(sc: Any) -> dict[str, Any]:
        if sc is None:
            return {"scorecard_is_none": True}
        env_entries = getattr(sc, "environments", None) or []
        run_info: dict[str, Any] = {
            "scorecard_score": getattr(sc, "score", None),
            "environments_count": len(env_entries),
        }
        if env_entries:
            e0 = env_entries[0]
            runs = getattr(e0, "runs", None) or []
            run_info["runs_count"] = len(runs)
            if runs:
                r_last = runs[-1]
                run_info.update(
                    {
                        "score": getattr(r_last, "score", None),
                        "levels_completed": getattr(r_last, "levels_completed", None),
                        "actions": getattr(r_last, "actions", None),
                        "resets": getattr(r_last, "resets", None),
                        "state": str(getattr(r_last, "state", None)),
                        "completed": getattr(r_last, "completed", None),
                        "level_scores": getattr(r_last, "level_scores", None),
                        "level_actions": getattr(r_last, "level_actions", None),
                        "level_baseline_actions": getattr(r_last, "level_baseline_actions", None),
                    }
                )
        return run_info

    c_mk = _extract_run_counters(sc_after_make)
    c_s3 = _extract_run_counters(sc_after_3steps)
    c_sr = _extract_run_counters(sc_after_step_reset)
    c_er = _extract_run_counters(sc_after_env_reset)
    c_cl = _extract_run_counters(sc_closed)

    step_reset_counts_as_action = (
        isinstance(c_s3.get("actions"), int)
        and isinstance(c_sr.get("actions"), int)
        and (c_sr["actions"] == c_s3["actions"] + 1)
    )
    env_reset_spawns_new_run = (
        isinstance(c_sr.get("runs_count"), int)
        and isinstance(c_er.get("runs_count"), int)
        and (c_er["runs_count"] == c_sr["runs_count"] + 1)
        and c_er.get("actions") == 0
    )
    baseline_h = c_cl.get("level_baseline_actions")
    offline_has_human_baselines = bool(baseline_h and isinstance(baseline_h, list) and len(baseline_h) > 0)

    return {
        "probed_game_id": sample_gid,
        "obs_type": type(obs0).__name__,
        "obs_model_fields": list(type(obs0).model_fields.keys()) if hasattr(type(obs0), "model_fields") else [],
        "frame_container_type": type(frames0).__name__,
        "frame_element_type": type(frames0[0]).__name__ if frames0 else None,
        "frame_shape": list(arr0.shape),
        "frame_dtype": str(arr0.dtype),
        "frame_min_value": int(arr0.min()),
        "frame_max_value": int(arr0.max()),
        "initial_subframes_count": len(frames0),
        "step_subframe_counts_sample": step_subframe_counts,
        "available_actions_raw_type": type(obs0.available_actions).__name__,
        "available_actions_element_type": type(obs0.available_actions[0]).__name__ if obs0.available_actions else None,
        "available_actions_sample": [int(a.value) for a in avail0],
        "action6_tested_on_sample": action6_tested,
        "action6_data_dict_ok": action6_ok,
        "game_state_enum_values": [s.value for s in GameState],
        "initial_state": str(obs0.state),
        "initial_levels_completed": int(obs0.levels_completed),
        "initial_win_levels": int(obs0.win_levels),
        "scorecard_after_make": c_mk,
        "scorecard_after_3steps": c_s3,
        "scorecard_after_step_reset": c_sr,
        "scorecard_after_env_reset": c_er,
        "scorecard_closed": c_cl,
        "step_reset_counts_as_action": step_reset_counts_as_action,
        "env_reset_spawns_new_run_with_zero_actions": env_reset_spawns_new_run,
        "offline_has_human_baselines_h_le": offline_has_human_baselines,
        "offline_computes_rhae_score": c_cl.get("scorecard_score") is not None,
    }


def _run_random_baseline_game(
    arcade_off: Arcade,
    game_id: str,
    *,
    policy: str,
    seed: int,
    action_budget: int = 500,
    record_step_timings: bool = False,
) -> dict[str, Any]:
    """Run one zero-model baseline (B0_UniformRandom or B0_ObjectCentroidRandom) for action_budget steps."""
    rng = random.Random(seed)
    card_id = arcade_off.create_scorecard()
    env = arcade_off.make(game_id, seed=seed, scorecard_id=card_id, save_recording=False)
    if env is None:
        raise RuntimeError(f"Offline make({game_id}) returned None")

    t_game0 = time.perf_counter()
    # Use initial observation from make() directly (single continuous run, n_runs == 1)
    obs = env.observation_space
    if obs is None:
        obs = env.reset()
    if obs is None:
        raise RuntimeError(f"Offline initial observation returned None for {game_id}")

    # Level-1 perceptual profile from initial frame
    init_frame = _extract_last_frame(obs)
    assert init_frame is not None
    init_comps_same = _connected_components_4(init_frame, same_color=True)
    init_comps_fg = _connected_components_4(init_frame, same_color=False)
    init_palette_size = len(set(init_frame.ravel().tolist()))
    init_avail = _normalize_available_actions(obs.available_actions)
    has_action6 = GameAction.ACTION6 in init_avail

    step_latencies_ms: list[float] = []
    multiframe_steps = 0
    max_subframes = len(obs.frame)
    game_overs = 0
    resets_called = 0
    max_levels_completed = int(obs.levels_completed)
    win_levels = int(obs.win_levels)
    action6_calls = 0
    action6_ok_calls = 0
    steps_done = 0

    for _ in range(action_budget):
        if obs.state == GameState.WIN:
            break
        if obs.state == GameState.GAME_OVER:
            game_overs += 1
            # In-level reset via step(GameAction.RESET): keeps single continuous run & charges +1 action!
            obs_r = env.step(GameAction.RESET)
            resets_called += 1
            if obs_r is None:
                break
            obs = obs_r
            continue

        avail = _normalize_available_actions(obs.available_actions)
        if not avail:
            avail = [GameAction.ACTION1]
        chosen = rng.choice(avail)
        data: dict[str, Any] | None = None
        if chosen == GameAction.ACTION6:
            action6_calls += 1
            if policy == "B0_ObjectCentroidRandom":
                cur_frame = _extract_last_frame(obs)
                comps = _connected_components_4(cur_frame, same_color=True) if cur_frame is not None else []
                if comps:
                    comp = rng.choice(comps)
                    cy = round(sum(p[0] for p in comp) / len(comp)) + rng.randint(-1, 1)
                    cx = round(sum(p[1] for p in comp) / len(comp)) + rng.randint(-1, 1)
                    x = max(0, min(63, cx))
                    y = max(0, min(63, cy))
                else:
                    x = rng.randint(0, 63)
                    y = rng.randint(0, 63)
            else:
                x = rng.randint(0, 63)
                y = rng.randint(0, 63)
            data = {"x": x, "y": y}

        t_s0 = time.perf_counter()
        obs_next = env.step(chosen, data=data) if data is not None else env.step(chosen)
        dt_ms = (time.perf_counter() - t_s0) * 1000.0
        if record_step_timings:
            step_latencies_ms.append(dt_ms)
        steps_done += 1
        if obs_next is None:
            break
        if chosen == GameAction.ACTION6:
            action6_ok_calls += 1
        obs = obs_next
        nf = len(obs.frame)
        if nf > 1:
            multiframe_steps += 1
        if nf > max_subframes:
            max_subframes = nf
        if int(obs.levels_completed) > max_levels_completed:
            max_levels_completed = int(obs.levels_completed)

    wall_sec = time.perf_counter() - t_game0
    sc_closed = arcade_off.close_scorecard(card_id)

    sc_score = getattr(sc_closed, "score", None) if sc_closed is not None else None
    sc_actions = None
    sc_resets = None
    sc_runs_count = 0
    sc_level_baselines = None
    sc_level_actions = None
    sc_levels_completed = max_levels_completed
    if sc_closed is not None and sc_closed.environments:
        runs = sc_closed.environments[0].runs
        sc_runs_count = len(runs)
        if runs:
            r_last = runs[-1]
            sc_actions = getattr(r_last, "actions", None)
            sc_resets = getattr(r_last, "resets", None)
            sc_level_baselines = getattr(r_last, "level_baseline_actions", None)
            sc_level_actions = getattr(r_last, "level_actions", None)
            if getattr(r_last, "levels_completed", None) is not None:
                sc_levels_completed = max(sc_levels_completed, int(r_last.levels_completed))

    res: dict[str, Any] = {
        "game_id": game_id,
        "policy": policy,
        "seed": seed,
        "steps_executed": steps_done,
        "resets_called": resets_called,
        "levels_completed": sc_levels_completed,
        "win_levels": win_levels,
        "game_overs": game_overs,
        "final_state": str(obs.state),
        "rhae_score": round(float(sc_score), 6) if sc_score is not None else None,
        "scorecard_runs_count": sc_runs_count,
        "scorecard_actions": sc_actions,
        "scorecard_resets": sc_resets,
        "scorecard_level_actions": sc_level_actions,
        "has_baseline_h_le": bool(sc_level_baselines),
        "baseline_h_le_len": len(sc_level_baselines) if sc_level_baselines else 0,
        "wall_sec": round(wall_sec, 4),
        "has_action6": has_action6,
        "action6_calls": action6_calls,
        "action6_ok_calls": action6_ok_calls,
        "multiframe_steps": multiframe_steps,
        "multiframe_step_frac": round(multiframe_steps / max(1, steps_done), 4),
        "max_subframes": max_subframes,
        "init_palette_size": init_palette_size,
        "init_components_4_same_color": len(init_comps_same),
        "init_components_4_fg_mask": len(init_comps_fg),
    }
    if record_step_timings and step_latencies_ms:
        sorted_ms = sorted(step_latencies_ms)
        p95_idx = min(len(sorted_ms) - 1, int(round(0.95 * (len(sorted_ms) - 1))))
        res["step_ms_mean"] = round(statistics.mean(sorted_ms), 4)
        res["step_ms_p95"] = round(sorted_ms[p95_idx], 4)
        res["steps_per_sec"] = round(steps_done / max(1e-6, sum(sorted_ms) / 1000.0), 2)
        res["_raw_latencies_ms"] = step_latencies_ms
    return res


def probe_offline(*, action_budget: int = 500, seeds: tuple[int, ...] = (71, 72)) -> dict[str, Any]:
    """Run all KROK 3 technical probes strictly in OperationMode.OFFLINE on DEV_ARC3 (0 EXAM_ARC3 calls)."""
    t_all = time.perf_counter()
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    arcade_off = Arcade(operation_mode=OperationMode.OFFLINE, environments_dir=str(VAULT_DIR))
    offline_envs = arcade_off.get_environments()
    offline_ids = sorted({e.game_id for e in offline_envs})
    if not offline_ids:
        raise RuntimeError(
            "Offline vault .arc3_offline_vault/ is empty. Run --sync-dev-vault once before --probe-offline."
        )

    exam_ids: set[str] = set()
    full_public_set_available = False
    total_public_games = len(offline_ids)
    if SPLITS_PATH.exists():
        split_meta = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))
        exam_ids = set(split_meta.get("EXAM_ARC3", []))
        dev_from_split = set(split_meta.get("DEV_ARC3", []))
        full_public_set_available = bool(split_meta.get("full_public_set_available", False))
        total_public_games = int(split_meta.get("total_public_games", len(offline_ids)))
        # Hard guard: NEVER touch any game in EXAM_ARC3
        leaked = sorted(set(offline_ids) & exam_ids)
        if leaked:
            raise RuntimeError(f"EXAM_ARC3 isolation violated in vault: {leaked}")
        work_ids = sorted(gid for gid in offline_ids if gid in dev_from_split)
    else:
        work_ids = offline_ids

    # 1) API & Scorecard contract probe on first DEV game (plus check ACTION6 explicitly)
    api_probe = _probe_api_and_scorecard_offline(arcade_off, work_ids[0])

    # 2) CPU throughput & perceptual profile + B0_UniformRandom & B0_ObjectCentroidRandom (seeds 71, 72)
    baselines_summary: dict[str, Any] = {}
    all_step_latencies_ms: list[float] = []
    perceptual_per_game: list[dict[str, Any]] = []
    multiframe_total = 0
    steps_total_for_profile = 0

    for policy in ("B0_UniformRandom", "B0_ObjectCentroidRandom"):
        seed_summaries: dict[str, Any] = {}
        for seed in seeds:
            per_game: list[dict[str, Any]] = []
            record_timings = policy == "B0_UniformRandom" and seed == seeds[0]
            for g_idx, gid in enumerate(work_ids):
                g_res = _run_random_baseline_game(
                    arcade_off,
                    gid,
                    policy=policy,
                    seed=seed * 1000 + g_idx,
                    action_budget=action_budget,
                    record_step_timings=record_timings,
                )
                if record_timings:
                    raw_lat = g_res.pop("_raw_latencies_ms", [])
                    all_step_latencies_ms.extend(raw_lat)
                    multiframe_total += g_res["multiframe_steps"]
                    steps_total_for_profile += g_res["steps_executed"]
                    perceptual_per_game.append(
                        {
                            "game_id": gid,
                            "win_levels": g_res["win_levels"],
                            "has_action6": g_res["has_action6"],
                            "init_palette_size": g_res["init_palette_size"],
                            "init_components_4_same_color": g_res["init_components_4_same_color"],
                            "init_components_4_fg_mask": g_res["init_components_4_fg_mask"],
                            "multiframe_step_frac": g_res["multiframe_step_frac"],
                            "max_subframes": g_res["max_subframes"],
                            "steps_per_sec": g_res.get("steps_per_sec"),
                            "step_ms_mean": g_res.get("step_ms_mean"),
                            "step_ms_p95": g_res.get("step_ms_p95"),
                        }
                    )
                per_game.append(g_res)

            rhae_vals = [g["rhae_score"] for g in per_game if g["rhae_score"] is not None]
            seed_summaries[str(seed)] = {
                "seed": seed,
                "games_evaluated": len(per_game),
                "total_levels_completed": sum(g["levels_completed"] for g in per_game),
                "mean_levels_completed": round(statistics.mean(g["levels_completed"] for g in per_game), 4),
                "total_game_overs": sum(g["game_overs"] for g in per_game),
                "mean_rhae_score": round(statistics.mean(rhae_vals), 6) if rhae_vals else None,
                "mean_wall_sec_per_game": round(statistics.mean(g["wall_sec"] for g in per_game), 4),
                "per_game": per_game,
            }

        lvl_totals = [seed_summaries[str(s)]["total_levels_completed"] for s in seeds]
        rhae_means = [
            seed_summaries[str(s)]["mean_rhae_score"]
            for s in seeds
            if seed_summaries[str(s)]["mean_rhae_score"] is not None
        ]
        wall_means = [seed_summaries[str(s)]["mean_wall_sec_per_game"] for s in seeds]
        go_totals = [seed_summaries[str(s)]["total_game_overs"] for s in seeds]
        baselines_summary[policy] = {
            "action_budget_per_game": action_budget,
            "seeds": list(seeds),
            "mean_total_levels_completed": round(statistics.mean(lvl_totals), 4),
            "spread_total_levels_completed": max(lvl_totals) - min(lvl_totals),
            "mean_total_game_overs": round(statistics.mean(go_totals), 4),
            "mean_rhae_score": round(statistics.mean(rhae_means), 6) if rhae_means else None,
            "spread_rhae_score": round(max(rhae_means) - min(rhae_means), 6) if rhae_means else None,
            "mean_wall_sec_per_game": round(statistics.mean(wall_means), 4),
            "by_seed": seed_summaries,
        }

    # Verify ACTION6 data dict succeeded on at least one ACTION6-enabled game in DEV_ARC3
    a6_games = [g for g in perceptual_per_game if g["has_action6"]]
    a6_calls_total = sum(
        g["action6_calls"] for g in baselines_summary["B0_UniformRandom"]["by_seed"][str(seeds[0])]["per_game"]
    )
    a6_ok_total = sum(
        g["action6_ok_calls"] for g in baselines_summary["B0_UniformRandom"]["by_seed"][str(seeds[0])]["per_game"]
    )
    api_probe["action6_verified_across_dev_games"] = a6_calls_total > 0 and a6_calls_total == a6_ok_total
    api_probe["action6_calls_verified"] = a6_ok_total

    sorted_all_ms = sorted(all_step_latencies_ms)
    p95_all = sorted_all_ms[min(len(sorted_all_ms) - 1, int(round(0.95 * (len(sorted_all_ms) - 1))))]
    same_comp_counts = [g["init_components_4_same_color"] for g in perceptual_per_game]
    fg_comp_counts = [g["init_components_4_fg_mask"] for g in perceptual_per_game]
    pal_sizes = [g["init_palette_size"] for g in perceptual_per_game]

    payload = {
        "stage": "RECON_07_ARC3",
        "operation_mode": "OFFLINE",
        "versions": _versions_info(),
        "api_key_presence": _check_api_key_presence(),
        "total_public_games": total_public_games,
        "full_public_set_available": full_public_set_available,
        "full_public_set_cached": full_public_set_available,
        "dev_arc3_game_ids": work_ids,
        "dev_arc3_count": len(work_ids),
        "exam_arc3_count": len(exam_ids),
        "exam_arc3_runs_executed": 0,
        "api_and_scorecard_contract": api_probe,
        "cpu_throughput_single_thread": {
            "total_timed_steps": len(sorted_all_ms),
            "steps_per_sec": round(len(sorted_all_ms) / max(1e-6, sum(sorted_all_ms) / 1000.0), 2),
            "ms_per_step_mean": round(statistics.mean(sorted_all_ms), 4),
            "ms_per_step_p95": round(p95_all, 4),
            "ms_per_step_median": round(statistics.median(sorted_all_ms), 4),
        },
        "perceptual_profile_level1": {
            "games_profiled": len(perceptual_per_game),
            "fraction_games_with_action6": round(len(a6_games) / max(1, len(perceptual_per_game)), 4),
            "games_with_action6_count": len(a6_games),
            "fraction_multiframe_steps": round(multiframe_total / max(1, steps_total_for_profile), 4),
            "components_4_same_color_stats": {
                "min": min(same_comp_counts),
                "median": round(statistics.median(same_comp_counts), 2),
                "mean": round(statistics.mean(same_comp_counts), 2),
                "max": max(same_comp_counts),
            },
            "components_4_fg_mask_stats": {
                "min": min(fg_comp_counts),
                "median": round(statistics.median(fg_comp_counts), 2),
                "mean": round(statistics.mean(fg_comp_counts), 2),
                "max": max(fg_comp_counts),
            },
            "active_palette_size_stats": {
                "min": min(pal_sizes),
                "median": round(statistics.median(pal_sizes), 2),
                "mean": round(statistics.mean(pal_sizes), 2),
                "max": max(pal_sizes),
            },
            "per_game": perceptual_per_game,
        },
        "zero_baselines": baselines_summary,
        "total_probe_wall_sec": round(time.perf_counter() - t_all, 3),
    }
    PROBE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="RECON_07_ARC3 offline probe (strict blind vault, 0 EXAM calls)")
    parser.add_argument("--sync-dev-vault", action="store_true", help="Fetch public catalog, save split, cache DEV_ARC3 only")
    parser.add_argument("--probe-offline", action="store_true", help="Run all technical probes strictly in OperationMode.OFFLINE")
    parser.add_argument("--budget", type=int, default=500, help="Actions per game for B0 baselines")
    args = parser.parse_args()

    if not args.sync_dev_vault and not args.probe_offline:
        args.probe_offline = True

    if args.sync_dev_vault:
        res_sync = sync_dev_vault()
        print(json.dumps(res_sync, indent=2, ensure_ascii=False))
    if args.probe_offline:
        res_probe = probe_offline(action_budget=args.budget)
        print(json.dumps(res_probe, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
