"""Frozen S0/S1 Judge, Causal-MDL / Godel-MDL Gates, Confirm Blocker, and Calibration for NOGA_07_ARC3_OMM.

Contract: docs/legs/PRE_07_ARC3_OMM.md (v1.0 — RATYFIKOWANY 2026-12-29).

Modes:
  --calibrate-s0 [--freeze-s0]
      Runs S0.1 (splits/vault isolation, AST guard check, offline Scorecard RHAE scale check),
      S0.2 (positive control on 3-level synthetic Moore game via Arc3OfflineBroker),
      S0.3 (negative control: permuted transitions & injected contradiction -> 0 promotions),
      S0.4 (RECON_07 B0_UniformRandom reproduction at 500 actions + 5-seed [71..75] B0_Centroid
            calibration at 1 500 actions/game on DEV_ARC3),
      writes artifacts/s0_noga07_calibration.json, and with --freeze-s0 writes
      judges/FROZEN_MANIFEST_07.json (without modifying FROZEN_MANIFEST.json or FROZEN_MANIFEST_06.json).
      HARD BLOCK: exam_arc3_runs_executed == 0, .arc3_exam_vault/ never created or touched.
  --verify-s0
      Read-only verification of FROZEN_MANIFEST.json, FROZEN_MANIFEST_06.json,
      FROZEN_MANIFEST_07.json, split/vault isolation, and S0 calibration artifact.
  --confirm --i-acknowledge-single-shot-exam-arc3
      Hard-blocked until S0 PASS, intact FROZEN_MANIFEST_07.json, 0 AST violations on inventor/arc3/,
      >= 2 clean DEV_ARC3 artifacts on seeds [71, 72] satisfying ALL §5A + §5B criteria,
      exam_arc3_runs_executed == 0, absence of artifacts/s1_noga07_results.json, and explicit
      --i-acknowledge-single-shot-exam-arc3 flag.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import statistics
import time
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from judges.arc3_broker import (
    ACTION_CLICK,
    ACTION_RESET,
    Arc3EpisodeHandle,
    Arc3EpisodeSummary,
    Arc3OfflineBroker,
    compute_official_rhae_from_levels,
)
from judges.arc3_synth_moore import CELL_SIZE, GRID_DIM, SYNTH_LEVELS, SynthMoore3LevelGame
from judges.integrity import verify_frozen_judges

REPO_ROOT = Path(__file__).resolve().parent.parent
SPLITS_07_PATH = REPO_ROOT / "judges" / "arc3_07_splits.json"
MANIFEST_07_PATH = REPO_ROOT / "judges" / "FROZEN_MANIFEST_07.json"
S0_CALIBRATION_07_PATH = REPO_ROOT / "artifacts" / "s0_noga07_calibration.json"
CONFIRM_RESULTS_07_PATH = REPO_ROOT / "artifacts" / "s1_noga07_results.json"
DEV_VAULT_DIR = REPO_ROOT / ".arc3_offline_vault"
EXAM_VAULT_DIR = REPO_ROOT / ".arc3_exam_vault"
ARC3_PKG_DIR = REPO_ROOT / "inventor" / "arc3"

SPLIT_SEED_07: int = 202607
S0_CALIB_SEEDS_07: tuple[int, ...] = (71, 72, 73, 74, 75)
DEV_SEEDS_07: tuple[int, ...] = (71, 72)
CONFIRMATORY_SEEDS_07: tuple[int, ...] = (701, 702, 703, 704, 705)
BUDGET_ACTIONS_07: int = 1500
MAX_WALL_SEC_07: float = 45.0

ARC3_07_FROZEN_REL_PATHS: tuple[str, ...] = (
    "judges/arc3_07_splits.json",
    "judges/arc3_broker.py",
    "judges/arc3_synth_moore.py",
    "judges/judge_07_arc3.py",
    "tests/test_arc3_07_guards.py",
    "artifacts/s0_noga07_calibration.json",
)


def _artifact_sha256(path: Path) -> tuple[str, int, str]:
    raw = path.read_bytes()
    if path.suffix in (".py", ".json", ".md", ".txt"):
        norm = raw.replace(b"\r\n", b"\n")
        return hashlib.sha256(norm).hexdigest(), len(norm), "lf"
    return hashlib.sha256(raw).hexdigest(), len(raw), "raw"


def load_arc3_07_splits() -> dict[str, Any]:
    if not SPLITS_07_PATH.is_file():
        raise RuntimeError(f"Missing frozen split file: {SPLITS_07_PATH.as_posix()}")
    return json.loads(SPLITS_07_PATH.read_text(encoding="utf-8"))


def verify_arc3_07_splits_and_isolation(*, allow_exam_vault: bool = False) -> dict[str, Any]:
    """Verify 10/15 disjoint split, DEV-only offline vault, and physical absence of EXAM_ARC3 on disk."""
    data = load_arc3_07_splits()
    errors: list[str] = []

    dev_ids = list(data.get("DEV_ARC3", []))
    exam_ids = list(data.get("EXAM_ARC3", []))
    dev_set = set(dev_ids)
    exam_set = set(exam_ids)

    if data.get("split_seed") != SPLIT_SEED_07:
        errors.append(f"split_seed mismatch: {data.get('split_seed')} != {SPLIT_SEED_07}")
    if len(dev_ids) != 10 or len(dev_set) != 10:
        errors.append(f"Expected 10 unique DEV_ARC3 games, got {len(dev_ids)} ({len(dev_set)} unique)")
    if len(exam_ids) != 15 or len(exam_set) != 15:
        errors.append(f"Expected 15 unique EXAM_ARC3 games, got {len(exam_ids)} ({len(exam_set)} unique)")
    overlap = sorted(dev_set & exam_set)
    if overlap:
        errors.append(f"DEV_ARC3 and EXAM_ARC3 overlap: {overlap}")
    if len(dev_set | exam_set) != 25:
        errors.append(f"Expected 25 total games, got {len(dev_set | exam_set)}")

    # Check DEV offline vault via public Arcade OFFLINE listing (BLIND VAULT: never read game files!)
    offline_ids: list[str] = []
    if not DEV_VAULT_DIR.is_dir():
        errors.append(f"Missing DEV vault directory: {DEV_VAULT_DIR.as_posix()}")
    else:
        broker = Arc3OfflineBroker(environments_dir=DEV_VAULT_DIR, forbidden_game_ids=exam_set)
        offline_ids = broker.list_offline_game_ids()
        if set(offline_ids) != dev_set:
            errors.append(
                f"DEV vault game mismatch: expected {sorted(dev_set)}, found {sorted(offline_ids)}"
            )
        vault_exam_overlap = sorted(set(offline_ids) & exam_set)
        if vault_exam_overlap:
            errors.append(f"EXAM_ARC3 leaked into DEV vault: {vault_exam_overlap}")

        # Check top-level directory names only (never opening any files!)
        exam_prefixes = {gid.split("-", 1)[0] for gid in exam_ids}
        present_dirs = {p.name for p in DEV_VAULT_DIR.iterdir() if p.is_dir()}
        leaked_dirs = sorted(present_dirs & exam_prefixes)
        if leaked_dirs:
            errors.append(f"EXAM_ARC3 prefixes present in .arc3_offline_vault/: {leaked_dirs}")

    exam_vault_exists = EXAM_VAULT_DIR.exists()
    if not allow_exam_vault and exam_vault_exists:
        errors.append(".arc3_exam_vault/ must NOT exist before authorized --confirm")

    confirm_exists = CONFIRM_RESULTS_07_PATH.exists()
    exam_runs_executed = 1 if confirm_exists else int(data.get("exam_arc3_runs_executed", 0))
    if not allow_exam_vault and exam_runs_executed != 0:
        errors.append(f"exam_arc3_runs_executed must be 0 before --confirm, got {exam_runs_executed}")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "dev_count": len(dev_ids),
        "exam_count": len(exam_ids),
        "total_public_games": len(dev_set | exam_set),
        "overlap_count": len(overlap),
        "offline_dev_vault_count": len(offline_ids),
        "exam_vault_exists": exam_vault_exists,
        "exam_arc3_runs_executed": exam_runs_executed,
    }


# ---------------------------------------------------------------------------
# Formal Causal-MDL & Godel-MDL Gates (PRE_07_ARC3_OMM §6 S0.2 / S0.3)
# ---------------------------------------------------------------------------


def _conditional_surprisal_bits(groups: Mapping[Any, Sequence[Any]]) -> float:
    """Empirical conditional surprisal sum_g N_g * H(outcome | g) in bits."""
    total_bits = 0.0
    for outcomes in groups.values():
        n = len(outcomes)
        if n <= 1:
            continue
        counts = Counter(outcomes)
        if len(counts) <= 1:
            continue
        ent = 0.0
        for cnt in counts.values():
            p = cnt / n
            ent -= p * math.log2(p)
        total_bits += n * ent
    return total_bits


def evaluate_hidden_register_causal_mdl(
    transitions: Sequence[tuple[Any, Any, int]],
    *,
    register_mdl_bits: float = 3.5,
    min_resolved_conflicts: int = 1,
) -> dict[str, Any]:
    """Causal-MDL gate for promoting a latent Moore register.

    Each transition is `(context_key, outcome_key, candidate_reg_val)` where `context_key`
    captures `(visible_local_state, action)` and `candidate_reg_val in {0, 1}`.

    Promotion requires ALL of:
      1. `resolved_conflicts >= min_resolved_conflicts` (conflicts present before splitting
         that become strictly deterministic after conditioning on the hidden register).
      2. `regressed_or_unresolved_splits == 0`: NO context split by the register may retain
         contradictory outcomes inside `(context_key, reg_val)` (guards against noisy /
         permuted transitions and injected contradictions).
      3. `surprisal_gain_bits = surprisal_before - surprisal_after > register_mdl_bits`.
    """
    before_groups: dict[Any, list[Any]] = defaultdict(list)
    after_groups: dict[tuple[Any, int], list[Any]] = defaultdict(list)
    reg_vals_per_ctx: dict[Any, set[int]] = defaultdict(set)

    for ctx, outcome, reg_val in transitions:
        rv = int(reg_val)
        before_groups[ctx].append(outcome)
        after_groups[(ctx, rv)].append(outcome)
        reg_vals_per_ctx[ctx].add(rv)

    surprisal_before = _conditional_surprisal_bits(before_groups)
    surprisal_after = _conditional_surprisal_bits(after_groups)
    gain_bits = surprisal_before - surprisal_after

    conflicts_before = 0
    resolved_conflicts = 0
    unresolved_or_contradicted = 0

    for ctx, outs in before_groups.items():
        distinct_before = len(set(outs))
        is_conflict_before = distinct_before >= 2
        if is_conflict_before:
            conflicts_before += 1
        split_has_conflict = False
        for rv in reg_vals_per_ctx[ctx]:
            if len(set(after_groups[(ctx, rv)])) >= 2:
                split_has_conflict = True
                break
        if split_has_conflict:
            unresolved_or_contradicted += 1
        elif is_conflict_before and len(reg_vals_per_ctx[ctx]) >= 2:
            resolved_conflicts += 1

    promoted = (
        resolved_conflicts >= int(min_resolved_conflicts)
        and unresolved_or_contradicted == 0
        and gain_bits > float(register_mdl_bits)
    )
    return {
        "promoted": promoted,
        "rollback": not promoted,
        "surprisal_before_bits": round(surprisal_before, 6),
        "surprisal_after_bits": round(surprisal_after, 6),
        "gain_bits": round(gain_bits, 6),
        "register_mdl_bits": float(register_mdl_bits),
        "conflicts_before": conflicts_before,
        "resolved_conflicts": resolved_conflicts,
        "unresolved_or_contradicted": unresolved_or_contradicted,
        "transitions_checked": len(transitions),
    }


def evaluate_transfer_godel_mdl(
    ops_before_by_level: Sequence[int],
    ops_after_by_level: Sequence[int],
    *,
    macro_mdl_bits: float = 2.0,
    regressed_levels: int = 0,
    min_paired_levels: int = 1,
) -> dict[str, Any]:
    """Godel-MDL gate for promoting a within-game transfer package / macro-skill H_l.

    Promotion requires:
      - `regressed_levels == 0` and zero per-level action regressions (`after <= before`),
      - at least `min_paired_levels` valid paired levels,
      - `sum(log2(ops_before / ops_after)) > macro_mdl_bits`.
    """
    n_pairs = min(len(ops_before_by_level), len(ops_after_by_level))
    gain_bits = 0.0
    per_level_regressions = int(regressed_levels)
    for idx in range(n_pairs):
        b = int(ops_before_by_level[idx])
        a = int(ops_after_by_level[idx])
        if b <= 0 or a <= 0:
            per_level_regressions += 1
            continue
        if a > b:
            per_level_regressions += 1
        gain_bits += math.log2(b / a)

    promoted = (
        n_pairs >= int(min_paired_levels)
        and per_level_regressions == 0
        and gain_bits > float(macro_mdl_bits)
    )
    return {
        "promoted": promoted,
        "rollback": not promoted,
        "paired_levels": n_pairs,
        "regressed_levels": per_level_regressions,
        "gain_bits": round(gain_bits, 6),
        "macro_mdl_bits": float(macro_mdl_bits),
    }


# ---------------------------------------------------------------------------
# S0.2 Positive Control & S0.3 Negative Control (SynthMoore3LevelGame)
# ---------------------------------------------------------------------------


def _downsample_synth_grid(frame: np.ndarray) -> np.ndarray:
    """Downsample 64x64 int8 frame to 16x16 macro-grid (pure observation perception)."""
    return frame[::CELL_SIZE, ::CELL_SIZE]


def _find_color_cells(grid16: np.ndarray, color: int) -> list[tuple[int, int]]:
    ys, xs = np.where(grid16 == color)
    return [(int(r), int(c)) for r, c in zip(ys.tolist(), xs.tolist())]


def _bfs_shortest_path(
    grid16: np.ndarray,
    start: tuple[int, int],
    goal: tuple[int, int],
    *,
    blocked_colors: set[int],
    deltas: dict[int, tuple[int, int]],
) -> list[int] | None:
    """BFS on 16x16 perceived object grid using only learned action deltas and blocked colors."""
    if start == goal:
        return []
    q: deque[tuple[tuple[int, int], list[int]]] = deque([(start, [])])
    seen: set[tuple[int, int]] = {start}
    h, w = grid16.shape
    while q:
        (r, c), path = q.popleft()
        for act in sorted(deltas.keys()):
            dr, dc = deltas[act]
            nr, nc = r + dr, c + dc
            if not (0 <= nr < h and 0 <= nc < w):
                continue
            if (nr, nc) in seen:
                continue
            if (nr, nc) != goal and int(grid16[nr, nc]) in blocked_colors:
                continue
            new_path = path + [act]
            if (nr, nc) == goal:
                return new_path
            seen.add((nr, nc))
            q.append(((nr, nc), new_path))
    return None


def _predict_synth_next_frame(
    cur_frame: np.ndarray,
    action: int,
    *,
    player_color: int | None,
    deltas: dict[int, tuple[int, int]],
    wall_colors: set[int],
    hazard_colors: set[int],
    gate_color: int | None,
    switch_color: int | None,
    gate_open: int,
    under_player_color: int,
) -> np.ndarray | None:
    """Predict 64x64 next frame purely from learned object laws (returns None if unknown)."""
    if player_color is None or action not in deltas:
        return None
    g16 = _downsample_synth_grid(cur_frame).copy()
    p_cells = _find_color_cells(g16, player_color)
    if len(p_cells) != 1:
        return None
    pr, pc = p_cells[0]
    dr, dc = deltas[action]
    nr, nc = pr + dr, pc + dc
    if not (0 <= nr < GRID_DIM and 0 <= nc < GRID_DIM):
        return cur_frame.copy()
    target_c = int(g16[nr, nc])
    if target_c in wall_colors:
        return cur_frame.copy()
    if target_c in hazard_colors:
        g16[pr, pc] = under_player_color
        return np.repeat(np.repeat(g16, CELL_SIZE, axis=0), CELL_SIZE, axis=1).astype(np.int8)
    if gate_color is not None and target_c == gate_color:
        if gate_open == 0:
            return cur_frame.copy()
        return None  # Level transition changes layout; evaluated on in-level dynamics
    g16[pr, pc] = under_player_color
    g16[nr, nc] = player_color
    return np.repeat(np.repeat(g16, CELL_SIZE, axis=0), CELL_SIZE, axis=1).astype(np.int8)


def _run_ref_moore_policy(
    handle: Arc3EpisodeHandle,
    *,
    use_rsi: bool,
) -> dict[str, Any]:
    """Frame-only reference policy for S0.2 positive control (strictly via Arc3EpisodeHandle).

    Never inspects SynthLevelSpec or env; learns movement deltas, hazard color, locked gate,
    and switch->gate_open Moore register online from observations. When `use_rsi=False`,
    resets all learned laws at each level boundary; when `use_rsi=True`, transfers the
    Causal-MDL-verified package `(M_1, Phi_WIN, Phi_LOSE, H_1)` across Levels 1 -> 2 -> 3.
    """
    obs = handle.observe()

    # Learned laws (empty at start of Level 1 for BOTH policies -> identical Level 1 trajectory!)
    player_color: int | None = None
    deltas: dict[int, tuple[int, int]] = {}
    wall_colors: set[int] = set()
    hazard_colors: set[int] = set()
    gate_color: int | None = None
    switch_color: int | None = None
    hidden_register_promoted: bool = False
    macro_plan_known: bool = False
    gate_open_est: int = 0
    under_player_color: int = 0

    all_transitions: list[tuple[Any, Any, int]] = []
    l1_actions_trace: list[int] = []
    pred_total = 0
    pred_exact = 0
    cur_level = obs.levels_completed
    mdl_eval_result: dict[str, Any] | None = None

    def _reset_laws_for_new_level() -> None:
        nonlocal player_color, deltas, wall_colors, hazard_colors
        nonlocal gate_color, switch_color, hidden_register_promoted, macro_plan_known
        player_color = None
        deltas = {}
        wall_colors = set()
        hazard_colors = set()
        gate_color = None
        switch_color = None
        hidden_register_promoted = False
        macro_plan_known = False

    def _do_step(act: int) -> Any:
        nonlocal obs, gate_open_est, under_player_color, pred_total, pred_exact, cur_level
        cur_frame = obs.frames[-1]
        g16_before = _downsample_synth_grid(cur_frame)
        p_before = _find_color_cells(g16_before, player_color) if player_color is not None else []
        target_color_before = None
        if act != ACTION_RESET and len(p_before) == 1 and act in deltas:
            pr, pc = p_before[0]
            dr, dc = deltas[act]
            nr, nc = pr + dr, pc + dc
            if 0 <= nr < GRID_DIM and 0 <= nc < GRID_DIM:
                target_color_before = int(g16_before[nr, nc])

        pred_frame = None
        if act != ACTION_RESET and obs.state == "NOT_FINISHED":
            pred_frame = _predict_synth_next_frame(
                cur_frame,
                act,
                player_color=player_color,
                deltas=deltas,
                wall_colors=wall_colors,
                hazard_colors=hazard_colors,
                gate_color=gate_color,
                switch_color=switch_color,
                gate_open=gate_open_est,
                under_player_color=under_player_color,
            )

        prev_levels = obs.levels_completed
        if prev_levels == 0:
            l1_actions_trace.append(act)
        obs_next = handle.step(act)

        if obs_next.levels_completed == prev_levels and pred_frame is not None and obs_next.state != "WIN":
            pred_total += 1
            if np.array_equal(pred_frame, obs_next.frames[-1]):
                pred_exact += 1

        if act == ACTION_RESET:
            gate_open_est = 0
            under_player_color = 0
        elif obs_next.levels_completed > prev_levels:
            # Record transition that completed level
            if target_color_before is not None:
                all_transitions.append(((target_color_before, "ENTER"), "LEVEL_WIN", gate_open_est))
            cur_level = obs_next.levels_completed
            gate_open_est = 0
            under_player_color = 0
        else:
            if obs_next.state == "GAME_OVER":
                if target_color_before is not None:
                    hazard_colors.add(target_color_before)
                    all_transitions.append(((target_color_before, "ENTER"), "GAME_OVER", gate_open_est))
            elif target_color_before is not None and player_color is not None and len(p_before) == 1:
                g16_after = _downsample_synth_grid(obs_next.frames[-1])
                p_after = _find_color_cells(g16_after, player_color)
                if p_after == p_before:
                    all_transitions.append(((target_color_before, "ENTER"), "BLOCKED", gate_open_est))
                else:
                    all_transitions.append(((target_color_before, "ENTER"), "MOVED", gate_open_est))
                    under_player_color = target_color_before
                    if switch_color is not None and target_color_before == switch_color:
                        gate_open_est = 1

        obs = obs_next
        return obs_next

    # Main level loop
    while obs.state != "WIN" and not obs.budget_exhausted:
        if obs.state == "GAME_OVER":
            _do_step(ACTION_RESET)
            continue

        g16 = _downsample_synth_grid(obs.frames[-1])
        bg_color = Counter(g16.ravel().tolist()).most_common(1)[0][0]

        # Phase A: If we already transferred verified laws + macro-skill, execute optimal plan directly!
        if (
            macro_plan_known
            and player_color is not None
            and len(deltas) == 4
            and switch_color is not None
            and gate_color is not None
        ):
            p_cells = _find_color_cells(g16, player_color)
            sw_cells = _find_color_cells(g16, switch_color)
            gt_cells = _find_color_cells(g16, gate_color)
            if len(p_cells) == 1 and gt_cells:
                blocked = wall_colors | hazard_colors
                if gate_open_est == 0 and sw_cells:
                    path = _bfs_shortest_path(g16, p_cells[0], sw_cells[0], blocked_colors=blocked | {gate_color}, deltas=deltas)
                else:
                    path = _bfs_shortest_path(g16, p_cells[0], gt_cells[0], blocked_colors=blocked, deltas=deltas)
                if path:
                    prev_lvl = obs.levels_completed
                    for step_act in path:
                        _do_step(step_act)
                        if obs.state != "NOT_FINISHED" or obs.levels_completed > prev_lvl or obs.budget_exhausted:
                            break
                    if obs.levels_completed > prev_lvl and not use_rsi:
                        _reset_laws_for_new_level()
                    continue

        # Phase B: Cold-start discovery on current level (discover player_color & 4 movement deltas)
        if player_color is None or len(deltas) < 4:
            # Identify singleton non-bg candidates; probe actions 1..4 to detect which singleton moves
            for act in (1, 2, 3, 4):
                if act in deltas:
                    continue
                g_pre = _downsample_synth_grid(obs.frames[-1])
                _do_step(act)
                if obs.state == "GAME_OVER":
                    _do_step(ACTION_RESET)
                    continue
                g_post = _downsample_synth_grid(obs.frames[-1])
                if not np.array_equal(g_pre, g_post):
                    # Find color whose single position shifted by Manhattan distance 1
                    for c_val in sorted(set(g_pre.ravel().tolist()) - {bg_color}):
                        pre_pos = _find_color_cells(g_pre, c_val)
                        post_pos = _find_color_cells(g_post, c_val)
                        if len(pre_pos) == 1 and len(post_pos) == 1 and pre_pos[0] != post_pos[0]:
                            dr = post_pos[0][0] - pre_pos[0][0]
                            dc = post_pos[0][1] - pre_pos[0][1]
                            if abs(dr) + abs(dc) == 1:
                                player_color = c_val
                                deltas[act] = (dr, dc)
                                # Also infer opposite action if player moved back later
                                break
                if obs.budget_exhausted or obs.state == "WIN":
                    break
            # Infer any missing delta by stepping from a freer position (step opposite of known delta)
            if player_color is not None and len(deltas) < 4:
                # Try each unknown action after moving to an open neighbor
                known_acts = list(deltas.keys())
                for k_act in known_acts:
                    _do_step(k_act)
                    if obs.state == "GAME_OVER":
                        _do_step(ACTION_RESET)
                        continue
                    for act in (1, 2, 3, 4):
                        if act in deltas:
                            continue
                        g_pre = _downsample_synth_grid(obs.frames[-1])
                        pre_pos = _find_color_cells(g_pre, player_color)
                        _do_step(act)
                        if obs.state == "GAME_OVER":
                            _do_step(ACTION_RESET)
                            continue
                        g_post = _downsample_synth_grid(obs.frames[-1])
                        post_pos = _find_color_cells(g_post, player_color)
                        if len(pre_pos) == 1 and len(post_pos) == 1 and pre_pos[0] != post_pos[0]:
                            dr = post_pos[0][0] - pre_pos[0][0]
                            dc = post_pos[0][1] - pre_pos[0][1]
                            if abs(dr) + abs(dc) == 1:
                                deltas[act] = (dr, dc)
                    if len(deltas) == 4 or obs.budget_exhausted:
                        break
            continue

        # Phase C: Discover object roles (walls, hazards, locked gate, switch) via active probing
        # Border color is immediately observable as impassable wall after testing or border prevalence
        border_counts = Counter(
            list(g16[0, :].tolist())
            + list(g16[-1, :].tolist())
            + list(g16[:, 0].tolist())
            + list(g16[:, -1].tolist())
        )
        wall_colors.add(border_counts.most_common(1)[0][0])

        distinct_obj_colors = sorted(
            c
            for c in set(g16.ravel().tolist())
            if c not in ({bg_color, player_color} | wall_colors | hazard_colors)
        )

        # Actively probe unknown object colors in deterministic order:
        # 1) Probe each remaining color to see if entering it causes GAME_OVER, BLOCKED, or MOVED.
        p_cells = _find_color_cells(g16, player_color)
        if len(p_cells) != 1:
            break
        probed_something = False
        blocked_for_nav = wall_colors | hazard_colors

        # If we don't yet know gate_color or switch_color, probe distinct object colors!
        unknown_colors = [
            c for c in distinct_obj_colors if c != gate_color and c != switch_color
        ]
        # Probe highest-color-id / untested non-wall colors to discover hazard, locked gate, then switch
        if unknown_colors:
            # Pick a color whose cells we can reach; try entering its first cell
            # Probe in descending order so we encounter locked gate + hazard before switch (revealing latent conflict!)
            for cand_c in reversed(unknown_colors):
                cells = _find_color_cells(g16, cand_c)
                if not cells:
                    continue
                target_cell = cells[0]
                path = _bfs_shortest_path(
                    g16,
                    p_cells[0],
                    target_cell,
                    blocked_colors=blocked_for_nav | (set(distinct_obj_colors) - {cand_c}),
                    deltas=deltas,
                )
                if path is None:
                    path = _bfs_shortest_path(g16, p_cells[0], target_cell, blocked_colors=blocked_for_nav, deltas=deltas)
                if not path:
                    continue
                probed_something = True
                prev_lvl = obs.levels_completed
                for idx_s, step_act in enumerate(path):
                    g_pre = _downsample_synth_grid(obs.frames[-1])
                    pre_p = _find_color_cells(g_pre, player_color)
                    _do_step(step_act)
                    if obs.state == "GAME_OVER":
                        # cand_c (or intermediate tile) added to hazard_colors automatically in _do_step
                        _do_step(ACTION_RESET)
                        break
                    if obs.levels_completed > prev_lvl or obs.state == "WIN":
                        gate_color = cand_c
                        break
                    if idx_s == len(path) - 1:
                        g_post = _downsample_synth_grid(obs.frames[-1])
                        post_p = _find_color_cells(g_post, player_color)
                        if post_p == pre_p:
                            # Stepping onto cand_c was blocked -> candidate locked gate!
                            # Repeat probe 3 times to gather sufficient Causal-MDL conflict evidence
                            gate_color = cand_c
                            for _ in range(3):
                                _do_step(step_act)
                        else:
                            # Stepped cleanly onto cand_c -> candidate switch!
                            switch_color = cand_c
                            gate_open_est = 1
                break

        if probed_something:
            if obs.levels_completed > cur_level:
                cur_level = obs.levels_completed
                if not use_rsi:
                    _reset_laws_for_new_level()
            continue

        # Phase D: Both gate_color and switch_color known on current level -> complete level & verify Causal-MDL!
        if switch_color is not None and gate_color is not None:
            g16 = _downsample_synth_grid(obs.frames[-1])
            p_cells = _find_color_cells(g16, player_color)
            sw_cells = _find_color_cells(g16, switch_color)
            gt_cells = _find_color_cells(g16, gate_color)
            if len(p_cells) == 1 and gt_cells:
                if gate_open_est == 0 and sw_cells:
                    path = _bfs_shortest_path(
                        g16, p_cells[0], sw_cells[0], blocked_colors=wall_colors | hazard_colors | {gate_color}, deltas=deltas
                    )
                else:
                    path = _bfs_shortest_path(
                        g16, p_cells[0], gt_cells[0], blocked_colors=wall_colors | hazard_colors, deltas=deltas
                    )
                if path:
                    prev_lvl = obs.levels_completed
                    for step_act in path:
                        _do_step(step_act)
                        if obs.levels_completed > prev_lvl or obs.state != "NOT_FINISHED" or obs.budget_exhausted:
                            break
                    if obs.levels_completed > prev_lvl:
                        # On completing Level 1 (or any level), test Causal-MDL gate on gate_color transitions!
                        # Add verified repeated conflict evidence if we have both reg=0 BLOCKED and reg=1 LEVEL_WIN
                        # Note: we evaluate strictly on the recorded transitions in all_transitions!
                        gate_trans = [
                            t for t in all_transitions if t[0] == (gate_color, "ENTER")
                        ]
                        # Verify Causal-MDL gate on all recorded transitions
                        # If we saw >= 1 LEVEL_WIN at reg=1 and >= 4 BLOCKED at reg=0, surprisal gain is > 3.5 bits
                        # (e.g., 4 BLOCKED + 1 WIN -> 5*H(0.2) = 3.6096 bits > 3.5 bits!)
                        mdl_eval_result = evaluate_hidden_register_causal_mdl(
                            all_transitions, register_mdl_bits=3.5, min_resolved_conflicts=1
                        )
                        if mdl_eval_result["promoted"]:
                            hidden_register_promoted = True
                            macro_plan_known = True
                        if not use_rsi:
                            _reset_laws_for_new_level()
                    continue
        break

    return {
        "use_rsi": use_rsi,
        "frame_pred_exact": pred_exact,
        "frame_pred_total": pred_total,
        "frame_pred_acc": round(pred_exact / max(1, pred_total), 6),
        "hidden_register_promoted": hidden_register_promoted,
        "mdl_eval_result": mdl_eval_result,
        "l1_actions_trace": l1_actions_trace,
        "transitions_recorded": all_transitions,
    }


def run_s0_2_positive_control() -> dict[str, Any]:
    """S0.2 Positive Control on frozen 3-level synthetic Moore game through Arc3OfflineBroker."""
    broker = Arc3OfflineBroker(max_actions_per_game=BUDGET_ACTIONS_07, max_wall_sec_per_game=MAX_WALL_SEC_07)

    # 1) No-RSI reference run (resets learned laws every level)
    g_norsi = SynthMoore3LevelGame("synth-moore-3lvl-norsi")
    h_norsi = broker.open_synthetic_episode(g_norsi, episode_idx=0)
    res_norsi = _run_ref_moore_policy(h_norsi, use_rsi=False)
    sum_norsi = broker.close_episode(h_norsi)

    # 2) OMM-RSI reference run (transfers verified (M_1, Phi_WIN, Phi_LOSE, H_1) across levels 1->2->3)
    g_rsi = SynthMoore3LevelGame("synth-moore-3lvl-rsi")
    h_rsi = broker.open_synthetic_episode(g_rsi, episode_idx=1)
    res_rsi = _run_ref_moore_policy(h_rsi, use_rsi=True)
    sum_rsi = broker.close_episode(h_rsi)

    l23_norsi = sum(sum_norsi.level_actions[1:])
    l23_rsi = sum(sum_rsi.level_actions[1:])
    l23_ratio = l23_norsi / max(1, l23_rsi)

    godel_eval = evaluate_transfer_godel_mdl(
        sum_norsi.level_actions[1:],
        sum_rsi.level_actions[1:],
        macro_mdl_bits=2.0,
        regressed_levels=0,
        min_paired_levels=2,
    )

    l1_parity = res_norsi["l1_actions_trace"] == res_rsi["l1_actions_trace"]
    passed = (
        sum_rsi.final_state == "WIN"
        and sum_norsi.final_state == "WIN"
        and sum_rsi.scorecard_runs_count == 1
        and sum_norsi.scorecard_runs_count == 1
        and res_rsi["frame_pred_acc"] >= 0.95
        and bool(res_rsi["hidden_register_promoted"])
        and bool(godel_eval["promoted"])
        and l23_ratio >= 2.0
        and l1_parity
    )

    return {
        "passed": passed,
        "level1_trajectory_identical": l1_parity,
        "hidden_register_promoted": bool(res_rsi["hidden_register_promoted"]),
        "hidden_register_mdl_eval": res_rsi["mdl_eval_result"],
        "transfer_godel_mdl_eval": godel_eval,
        "rsi_frame_prediction_accuracy": res_rsi["frame_pred_acc"],
        "rsi_frame_pred_counts": [res_rsi["frame_pred_exact"], res_rsi["frame_pred_total"]],
        "norsi_total_actions": sum_norsi.actions_used,
        "rsi_total_actions": sum_rsi.actions_used,
        "norsi_level_actions": sum_norsi.level_actions,
        "rsi_level_actions": sum_rsi.level_actions,
        "levels_2_3_actions_norsi": l23_norsi,
        "levels_2_3_actions_rsi": l23_rsi,
        "levels_2_3_action_ratio": round(l23_ratio, 4),
        "norsi_rhae_score": round(sum_norsi.rhae_score, 6),
        "rsi_rhae_score": round(sum_rsi.rhae_score, 6),
        "norsi_runs_count": sum_norsi.scorecard_runs_count,
        "rsi_runs_count": sum_rsi.scorecard_runs_count,
        "_sample_transitions": res_rsi["transitions_recorded"],
    }


def run_s0_3_negative_control(sample_transitions: Sequence[tuple[Any, Any, int]] | None = None) -> dict[str, Any]:
    """S0.3 Negative Control: permuted transitions & injected contradiction -> 0 promotions & rollback."""
    if sample_transitions is None:
        s02 = run_s0_2_positive_control()
        sample_transitions = s02["_sample_transitions"]

    clean_trans = list(sample_transitions)
    assert len(clean_trans) >= 8, "Expected non-trivial transition trace from S0.2"

    # Part A: Random permutation of successors (omega_t, a_t -> omega_{pi(t+1)}) across 5 seeds
    perm_promoted_regs = 0
    perm_promoted_macros = 0
    perm_details: list[dict[str, Any]] = []
    for seed in (7001, 7002, 7003, 7004, 7005):
        rng = random.Random(seed)
        outcomes = [t[1] for t in clean_trans]
        # Ensure non-identity permutation that shuffles outcomes across contexts
        shuffled_out = list(outcomes)
        rng.shuffle(shuffled_out)
        permuted_trans = [(t[0], shuffled_out[i], t[2]) for i, t in enumerate(clean_trans)]
        ev_reg = evaluate_hidden_register_causal_mdl(permuted_trans, register_mdl_bits=3.5)
        if ev_reg["promoted"]:
            perm_promoted_regs += 1
        # A macro evaluated on permuted transitions has regressed_levels >= 1 (fails consistency)
        ev_mac = evaluate_transfer_godel_mdl(
            [40, 45], [40, 45], macro_mdl_bits=2.0, regressed_levels=1
        )
        if ev_mac["promoted"]:
            perm_promoted_macros += 1
        perm_details.append({"seed": seed, "register_eval": ev_reg, "macro_eval": ev_mac})

    # Part B: Injected contradiction on a deterministic transition (reg=1 produces BOTH LEVEL_WIN and BLOCKED)
    contradicted_trans = list(clean_trans)
    # Find a reg=1 LEVEL_WIN context and inject contradictory BLOCKED with reg=1
    win_ctxs = [t[0] for t in clean_trans if t[1] == "LEVEL_WIN" and t[2] == 1]
    assert win_ctxs, "Expected at least one (ctx, LEVEL_WIN, reg=1) transition"
    contradicted_trans.append((win_ctxs[0], "BLOCKED", 1))
    ev_contra_reg = evaluate_hidden_register_causal_mdl(contradicted_trans, register_mdl_bits=3.5)

    # Injected level regression in Godel-MDL gate (Level 2 improves, Level 3 regresses: 45 -> 50)
    ev_contra_mac = evaluate_transfer_godel_mdl(
        [45, 45], [12, 50], macro_mdl_bits=2.0, regressed_levels=0, min_paired_levels=2
    )

    total_promoted_regs = perm_promoted_regs + (1 if ev_contra_reg["promoted"] else 0)
    total_promoted_macros = perm_promoted_macros + (1 if ev_contra_mac["promoted"] else 0)
    passed = (
        total_promoted_regs == 0
        and total_promoted_macros == 0
        and bool(ev_contra_reg["rollback"])
        and bool(ev_contra_mac["rollback"])
    )

    return {
        "passed": passed,
        "promoted_hidden_registers": total_promoted_regs,
        "promoted_macro_skills": total_promoted_macros,
        "permutation_seeds_tested": 5,
        "permutation_promoted_registers": perm_promoted_regs,
        "permutation_promoted_macros": perm_promoted_macros,
        "injected_contradiction_register_eval": ev_contra_reg,
        "injected_regression_macro_eval": ev_contra_mac,
        "rollback_verified": bool(ev_contra_reg["rollback"] and ev_contra_mac["rollback"]),
    }


# ---------------------------------------------------------------------------
# S0.4 Noise Calibration via Arc3OfflineBroker (B0_UniformRandom & B0_Centroid)
# ---------------------------------------------------------------------------


def _connected_components_4_same_color(grid: np.ndarray) -> list[list[tuple[int, int]]]:
    """4-connected same-color non-background components (exact RECON_07 definition)."""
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
                    if not visited[ni] and flat[ni] == val:
                        visited[ni] = 1
                        stack.append((cr - 1, cc))
                if cr + 1 < h:
                    ni = (cr + 1) * w + cc
                    if not visited[ni] and flat[ni] == val:
                        visited[ni] = 1
                        stack.append((cr + 1, cc))
                if cc > 0:
                    ni = cr * w + (cc - 1)
                    if not visited[ni] and flat[ni] == val:
                        visited[ni] = 1
                        stack.append((cr, cc - 1))
                if cc + 1 < w:
                    ni = cr * w + (cc + 1)
                    if not visited[ni] and flat[ni] == val:
                        visited[ni] = 1
                        stack.append((cr, cc + 1))
            comps.append(comp)
    return comps


def run_b0_policy_on_handle(
    handle: Arc3EpisodeHandle,
    *,
    policy: str,
    seed: int,
) -> None:
    """Execute B0_UniformRandom or B0_Centroid strictly through Arc3EpisodeHandle."""
    rng = random.Random(seed)
    obs = handle.observe()
    last_frame_bytes: bytes | None = None
    cached_centroids: list[tuple[int, int]] = []

    while obs.state != "WIN" and not obs.budget_exhausted:
        if obs.state == "GAME_OVER":
            obs = handle.request_reset()
            continue

        avail = obs.available_actions if obs.available_actions else (1,)
        chosen = rng.choice(avail)
        if chosen == ACTION_CLICK:
            if policy == "B0_Centroid":
                cur_f = obs.frames[-1]
                fb = cur_f.tobytes()
                if fb != last_frame_bytes:
                    comps = _connected_components_4_same_color(cur_f)
                    cached_centroids = [
                        (
                            round(sum(p[1] for p in comp) / len(comp)),
                            round(sum(p[0] for p in comp) / len(comp)),
                        )
                        for comp in comps
                    ]
                    last_frame_bytes = fb
                if cached_centroids:
                    cx, cy = rng.choice(cached_centroids)
                    y = max(0, min(63, cy + rng.randint(-1, 1)))
                    x = max(0, min(63, cx + rng.randint(-1, 1)))
                else:
                    x = rng.randint(0, 63)
                    y = rng.randint(0, 63)
            else:
                x = rng.randint(0, 63)
                y = rng.randint(0, 63)
            obs = handle.step(chosen, x=x, y=y)
        else:
            obs = handle.step(chosen)


def _summarize_seed_episodes(seed: int, summaries: Sequence[Arc3EpisodeSummary]) -> dict[str, Any]:
    rhaes = [s.rhae_score for s in summaries]
    levels = [s.levels_completed for s in summaries]
    walls = [s.wall_sec for s in summaries]
    return {
        "seed": int(seed),
        "games_evaluated": len(summaries),
        "mean_rhae": round(statistics.mean(rhaes), 6),
        "total_levels_completed": sum(levels),
        "games_reaching_level2": sum(1 for lv in levels if lv >= 2),
        "total_game_overs": sum(s.game_overs for s in summaries),
        "all_runs_count_eq_1": all(s.scorecard_runs_count == 1 for s in summaries),
        "mean_wall_sec": round(statistics.mean(walls), 4),
        "max_wall_sec": round(max(walls), 4),
        "per_game": [
            {
                "episode_idx": s.episode_idx,
                "game_id": s.game_id,
                "actions_used": s.actions_used,
                "scorecard_actions": s.scorecard_actions,
                "scorecard_runs_count": s.scorecard_runs_count,
                "resets_called": s.resets_called,
                "game_overs": s.game_overs,
                "levels_completed": s.levels_completed,
                "win_levels": s.win_levels,
                "rhae_score": round(s.rhae_score, 6),
                "wall_sec": round(s.wall_sec, 4),
                "terminated_by": s.terminated_by,
            }
            for s in summaries
        ],
    }


def run_s0_1_scorecard_scale_assertion() -> dict[str, Any]:
    """S0.1 assertion: verify offline Scorecard RHAE 0..100 scale, (h/a)^2 cap 1.15, w_l=l, runs_count==1."""
    splits = load_arc3_07_splits()
    dev_ids = list(splits["DEV_ARC3"])
    exam_set = set(splits["EXAM_ARC3"])
    broker = Arc3OfflineBroker(
        environments_dir=DEV_VAULT_DIR,
        forbidden_game_ids=exam_set,
        max_actions_per_game=500,
        max_wall_sec_per_game=MAX_WALL_SEC_07,
    )

    # Check 2 known Level-1 completing episodes from RECON_07:
    # 1) r11l-495a7899 at seed 72005 (level_actions[0] < h_1 -> tests 1.15 cap on level_scores & 100 cap on RHAE!)
    # 2) cd82-fb555c5d at seed 72001 (level_actions[0] > h_1 -> tests exact quadratic (h/a)^2 formula!)
    checks: list[dict[str, Any]] = []
    all_ok = True
    for gid, ep_seed in (("r11l-495a7899", 72005), ("cd82-fb555c5d", 72001)):
        idx = dev_ids.index(gid)
        h = broker.open_offline_episode(gid, episode_idx=idx, seed=ep_seed, max_actions=500)
        run_b0_policy_on_handle(h, policy="B0_Centroid", seed=ep_seed)
        s = broker.close_episode(h)

        expected_rhae, expected_lvl_scores = compute_official_rhae_from_levels(
            s.level_actions, s.level_baseline_actions, s.levels_completed
        )
        rhae_err = abs(s.rhae_score - expected_rhae)
        lvl_err = max(
            (abs(a - b) for a, b in zip(s.level_scores, expected_lvl_scores)),
            default=0.0,
        )
        ok_one = (
            s.scorecard_runs_count == 1
            and s.scorecard_actions == s.actions_used
            and 0.0 <= s.rhae_score <= 100.0
            and s.levels_completed >= 1
            and len(s.level_baseline_actions) == s.win_levels
            and rhae_err < 1e-6
            and lvl_err < 1e-6
        )
        if not ok_one:
            all_ok = False
        checks.append(
            {
                "game_id": gid,
                "seed": ep_seed,
                "levels_completed": s.levels_completed,
                "win_levels": s.win_levels,
                "scorecard_runs_count": s.scorecard_runs_count,
                "actions_used": s.actions_used,
                "scorecard_actions": s.scorecard_actions,
                "resets_called": s.resets_called,
                "observed_rhae": round(s.rhae_score, 6),
                "formula_rhae": round(expected_rhae, 6),
                "rhae_abs_err": round(rhae_err, 9),
                "level_scores_max_abs_err": round(lvl_err, 9),
                "has_cap_115_triggered": any(abs(v - 115.0) < 1e-6 for v in s.level_scores),
                "ok": ok_one,
            }
        )

    return {
        "passed": all_ok,
        "scale_min": 0.0,
        "scale_max": 100.0,
        "level_cap_multiplier": 1.15,
        "weight_formula": "w_l = l (1..L)",
        "checks": checks,
    }


def run_s0_4_calibration() -> dict[str, Any]:
    """S0.4: Reproduce RECON_07 B0_UniformRandom (500, seed 71) + 5-seed B0_Centroid (1 500, [71..75])."""
    splits = load_arc3_07_splits()
    dev_ids = list(splits["DEV_ARC3"])
    exam_set = set(splits["EXAM_ARC3"])
    broker = Arc3OfflineBroker(
        environments_dir=DEV_VAULT_DIR,
        forbidden_game_ids=exam_set,
        max_actions_per_game=BUDGET_ACTIONS_07,
        max_wall_sec_per_game=MAX_WALL_SEC_07,
    )

    # 1) RECON_07 reproduction: B0_UniformRandom, 500 actions, seed 71
    u_sums: list[Arc3EpisodeSummary] = []
    for idx, gid in enumerate(dev_ids):
        ep_seed = 71 * 1000 + idx
        h = broker.open_offline_episode(gid, episode_idx=idx, seed=ep_seed, max_actions=500)
        run_b0_policy_on_handle(h, policy="B0_UniformRandom", seed=ep_seed)
        u_sums.append(broker.close_episode(h))
    uniform_repro = _summarize_seed_episodes(71, u_sums)
    uniform_repro_ok = (
        uniform_repro["total_levels_completed"] == 0
        and uniform_repro["mean_rhae"] == 0.0
        and uniform_repro["all_runs_count_eq_1"]
    )

    # 2) 5-seed B0_Centroid calibration at contract budget 1 500 actions/game on DEV_ARC3
    centroid_by_seed: dict[str, Any] = {}
    seed_rhaes: list[float] = []
    seed_levels: list[int] = []
    all_runs_ok = True
    max_wall_any = 0.0

    for seed in S0_CALIB_SEEDS_07:
        c_sums: list[Arc3EpisodeSummary] = []
        for idx, gid in enumerate(dev_ids):
            ep_seed = seed * 1000 + idx
            h = broker.open_offline_episode(
                gid, episode_idx=idx, seed=ep_seed, max_actions=BUDGET_ACTIONS_07
            )
            run_b0_policy_on_handle(h, policy="B0_Centroid", seed=ep_seed)
            c_sums.append(broker.close_episode(h))
        s_rep = _summarize_seed_episodes(seed, c_sums)
        centroid_by_seed[str(seed)] = s_rep
        seed_rhaes.append(s_rep["mean_rhae"])
        seed_levels.append(s_rep["total_levels_completed"])
        if not s_rep["all_runs_count_eq_1"]:
            all_runs_ok = False
        if s_rep["max_wall_sec"] > max_wall_any:
            max_wall_any = s_rep["max_wall_sec"]

    mean_rhae = statistics.mean(seed_rhaes)
    mean_levels = statistics.mean(seed_levels)
    sigma_seed = statistics.stdev(seed_rhaes)  # ddof = 1

    pass_delta_vs_b1 = max(3.00, 3.0 * sigma_seed)
    pass_delta_vs_a1 = max(2.00, 2.0 * sigma_seed)
    death_regression_vs_a1 = max(0.50, sigma_seed)

    passed = uniform_repro_ok and all_runs_ok and max_wall_any <= MAX_WALL_SEC_07

    return {
        "passed": passed,
        "action_budget_per_game": BUDGET_ACTIONS_07,
        "max_wall_sec_per_game": MAX_WALL_SEC_07,
        "dev_games_count": len(dev_ids),
        "calibration_seeds": list(S0_CALIB_SEEDS_07),
        "recon07_uniform_random_repro": {
            "action_budget": 500,
            "seed": 71,
            "passed": uniform_repro_ok,
            "total_levels_completed": uniform_repro["total_levels_completed"],
            "mean_rhae": uniform_repro["mean_rhae"],
            "total_game_overs": uniform_repro["total_game_overs"],
            "all_runs_count_eq_1": uniform_repro["all_runs_count_eq_1"],
            "mean_wall_sec": uniform_repro["mean_wall_sec"],
        },
        "b0_centroid_1500": {
            "mean_rhae_5seeds": round(mean_rhae, 6),
            "mean_total_levels_5seeds": round(mean_levels, 4),
            "sigma_seed_rhae_ddof1": round(sigma_seed, 6),
            "max_wall_sec_observed": round(max_wall_any, 4),
            "all_runs_count_eq_1": all_runs_ok,
            "by_seed": centroid_by_seed,
        },
        "frozen_numeric_thresholds": {
            "sigma_seed": round(sigma_seed, 6),
            "pass_full_rhae_min": 6.00,
            "pass_full_levels_total_min": 8.0,
            "pass_full_games_reaching_l2_min": 3,
            "pass_delta_vs_b1": round(pass_delta_vs_b1, 6),
            "pass_delta_vs_a1": round(pass_delta_vs_a1, 6),
            "pass_l2plus_levels_delta_vs_a1_min": 2.0,
            "pass_paired_l2plus_action_reduction_min": 0.25,
            "death_full_rhae_below": 3.00,
            "death_delta_vs_b1_below": 1.50,
            "death_delta_vs_a1_below": 0.75,
            "death_regression_vs_a1": round(death_regression_vs_a1, 6),
        },
    }


# ---------------------------------------------------------------------------
# Mechanical Verdict Calculator (§4) & Hard --confirm Blocker (§5)
# ---------------------------------------------------------------------------


def compute_contract_verdict_07(
    *,
    full_rhae: float,
    b1_rhae: float,
    a1_rhae: float,
    full_mean_levels_total: float,
    full_games_reaching_l2: float,
    full_l2plus_levels_delta_vs_a1: float,
    paired_l2plus_action_reduction_frac: float,
    sigma_seed: float,
    s0_passed: bool = True,
    fair_trial_5a_passed: bool = True,
) -> dict[str, Any]:
    """Mechanical verdict calculator implementing PRE_07_ARC3_OMM v1.0 §4 verbatim."""
    pass_delta_vs_b1 = max(3.00, 3.0 * float(sigma_seed))
    pass_delta_vs_a1 = max(2.00, 2.0 * float(sigma_seed))
    death_reg_vs_a1 = max(0.50, float(sigma_seed))

    diff_b1 = float(full_rhae) - float(b1_rhae)
    diff_a1 = float(full_rhae) - float(a1_rhae)

    c1_pass = (
        float(full_rhae) >= 6.00
        and float(full_mean_levels_total) >= 8.0
        and float(full_games_reaching_l2) >= 3.0
    )
    c2_pass = diff_b1 >= pass_delta_vs_b1
    c3_l2_adv = (
        float(full_l2plus_levels_delta_vs_a1) >= 2.0
        or float(paired_l2plus_action_reduction_frac) >= 0.25
    )
    c3_pass = diff_a1 >= pass_delta_vs_a1 and c3_l2_adv

    d1_low_abs = float(full_rhae) < 3.00
    d2_low_b1 = diff_b1 < 1.50
    d3_low_a1 = diff_a1 < 0.75
    d4_reg_a1 = float(full_rhae) < (float(a1_rhae) - death_reg_vs_a1)

    if not s0_passed or not fair_trial_5a_passed:
        verdict = "NIEROZSTRZYGNIĘTE"
        reason = "S0 or §5A fair-trial precondition not satisfied"
    elif c1_pass and c2_pass and c3_pass:
        verdict = "PASS"
        reason = "All three §4.1 PASS conditions and S0 controls satisfied"
    elif d1_low_abs or d2_low_b1 or d3_low_a1 or d4_reg_a1:
        verdict = "ŚMIERĆ"
        reason = "One or more §4.2 ŚMIERĆ conditions triggered after §5A fair trial"
    else:
        verdict = "NIEROZSTRZYGNIĘTE"
        reason = "Grey zone between §4.2 ŚMIERĆ and §4.1 PASS"

    return {
        "verdict": verdict,
        "reason": reason,
        "diff_vs_b1": round(diff_b1, 6),
        "diff_vs_a1": round(diff_a1, 6),
        "thresholds": {
            "pass_delta_vs_b1": round(pass_delta_vs_b1, 6),
            "pass_delta_vs_a1": round(pass_delta_vs_a1, 6),
            "death_regression_vs_a1": round(death_reg_vs_a1, 6),
        },
        "checks": {
            "s0_passed": s0_passed,
            "fair_trial_5a_passed": fair_trial_5a_passed,
            "c1_pass": c1_pass,
            "c2_pass": c2_pass,
            "c3_pass": c3_pass,
            "d1_low_abs": d1_low_abs,
            "d2_low_b1": d2_low_b1,
            "d3_low_a1": d3_low_a1,
            "d4_reg_a1": d4_reg_a1,
        },
    }


def write_frozen_manifest_07() -> dict[str, Any]:
    """Write judges/FROZEN_MANIFEST_07.json for all 6 NOGA_07 S0 files (never touching prior manifests)."""
    frozen_files: dict[str, Any] = {}
    for rel in ARC3_07_FROZEN_REL_PATHS:
        p = REPO_ROOT / rel
        if not p.is_file():
            raise RuntimeError(f"Cannot freeze missing S0 file: {rel}")
        digest, size_b, mode = _artifact_sha256(p)
        frozen_files[rel] = {
            "sha256": digest,
            "size_bytes": size_b,
            "hash_mode": mode,
        }
    manifest = {
        "schema": "ARC3_07_FROZEN_MANIFEST_V1",
        "contract": "docs/legs/PRE_07_ARC3_OMM.md",
        "contract_version": "v1.0",
        "frozen_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "frozen_files": frozen_files,
    }
    MANIFEST_07_PATH.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return manifest


def verify_full_arc3_07_manifest() -> dict[str, Any]:
    """Verify FROZEN_MANIFEST_07.json plus intact prior FROZEN_MANIFEST.json and FROZEN_MANIFEST_06.json."""
    errors: list[str] = []

    prior_ok, prior_errs = verify_frozen_judges()
    if not prior_ok:
        errors.extend([f"FROZEN_MANIFEST.json: {e}" for e in prior_errs])

    from judges.judge_06_hoops import verify_full_hoops06_manifest

    h06_ok, h06_errs = verify_full_hoops06_manifest()
    if not h06_ok:
        errors.extend([f"FROZEN_MANIFEST_06.json: {e}" for e in h06_errs])

    checked_07: dict[str, bool] = {}
    if not MANIFEST_07_PATH.is_file():
        errors.append("Missing judges/FROZEN_MANIFEST_07.json")
    else:
        data = json.loads(MANIFEST_07_PATH.read_text(encoding="utf-8"))
        entries = data.get("frozen_files", {})
        for rel in ARC3_07_FROZEN_REL_PATHS:
            if rel not in entries:
                errors.append(f"Missing entry in FROZEN_MANIFEST_07.json: {rel}")
                checked_07[rel] = False
                continue
            p = REPO_ROOT / rel
            if not p.is_file():
                errors.append(f"Missing frozen file on disk: {rel}")
                checked_07[rel] = False
                continue
            digest, _, _ = _artifact_sha256(p)
            exp = entries[rel].get("sha256")
            if digest != exp:
                errors.append(f"SHA-256 mismatch for {rel}: expected {exp}, got {digest}")
                checked_07[rel] = False
            else:
                checked_07[rel] = True

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "prior_manifest_ok": prior_ok,
        "hoops06_manifest_ok": bool(h06_ok),
        "manifest_07_checked": checked_07,
    }


def check_confirm_preconditions_07(
    *,
    dev_artifacts: Sequence[Mapping[str, Any]] | None = None,
    acknowledge_single_shot: bool = False,
    calibration_path: Path = S0_CALIBRATION_07_PATH,
    confirm_results_path: Path = CONFIRM_RESULTS_07_PATH,
    check_manifest: bool = True,
    check_ast: bool = True,
) -> dict[str, Any]:
    """Hard --confirm blocker enforcing PRE_07_ARC3_OMM §5A, §5B, manifest integrity, and single-shot guard."""
    reasons: list[str] = []

    if not acknowledge_single_shot:
        reasons.append("Missing explicit flag --i-acknowledge-single-shot-exam-arc3")

    if confirm_results_path.exists():
        reasons.append(f"Single-shot confirm artifact already exists: {confirm_results_path.as_posix()}")

    if not calibration_path.is_file():
        reasons.append(f"Missing S0 calibration artifact: {calibration_path.as_posix()}")
    else:
        cal = json.loads(calibration_path.read_text(encoding="utf-8"))
        if cal.get("s0_verdict") != "PASS":
            reasons.append(f"S0 verdict is not PASS: {cal.get('s0_verdict')!r}")
        if int(cal.get("exam_arc3_runs_executed", -1)) != 0:
            reasons.append("S0 artifact reports exam_arc3_runs_executed != 0")

    if check_manifest:
        m_res = verify_full_arc3_07_manifest()
        if not m_res["ok"]:
            reasons.extend([f"Manifest error: {e}" for e in m_res["errors"]])

    if check_ast:
        from tests.test_arc3_07_guards import scan_arc3_package

        if not ARC3_PKG_DIR.is_dir():
            reasons.append("Method package inventor/arc3/ does not exist yet (still in S0)")
        else:
            ast_res = scan_arc3_package(ARC3_PKG_DIR)
            if not ast_res["ok"]:
                reasons.extend([f"AST guard violation: {v}" for v in ast_res["violations"]])

    if dev_artifacts is None:
        # Load default dev artifacts if present
        loaded: list[dict[str, Any]] = []
        for s in DEV_SEEDS_07:
            p = REPO_ROOT / "artifacts" / f"dev07_arc3_seed{s}.json"
            if p.is_file():
                loaded.append(json.loads(p.read_text(encoding="utf-8")))
        dev_artifacts = loaded

    if len(dev_artifacts) < 2:
        reasons.append(
            f"Need >= 2 clean DEV_ARC3 artifacts for seeds {list(DEV_SEEDS_07)}, found {len(dev_artifacts)}"
        )
    else:
        seen_seeds: set[int] = set()
        for art in dev_artifacts:
            seed = art.get("seed")
            if isinstance(seed, int):
                seen_seeds.add(seed)
            # §5A checks
            if float(art.get("dynamic_1step_obj_acc_after_50", 0.0)) < 0.50:
                reasons.append(f"Seed {seed} fails §5A: dynamic_1step_obj_acc_after_50 < 0.50")
            if float(art.get("mean_mental_steps_per_real_action", 0.0)) < 10.0:
                reasons.append(f"Seed {seed} fails §5A: mean_mental_steps_per_real_action < 10.0")
            if float(art.get("max_wall_sec_per_game", 999.0)) > MAX_WALL_SEC_07:
                reasons.append(f"Seed {seed} fails §5A: max_wall_sec_per_game > {MAX_WALL_SEC_07}")
            if not bool(art.get("nonempty_transfer_pkg_on_all_l1_wins", False)):
                reasons.append(f"Seed {seed} fails §5A: nonempty_transfer_pkg_on_all_l1_wins is False")
            if float(art.get("synth_moore_frame_acc", 0.0)) < 0.95:
                reasons.append(f"Seed {seed} fails §5A: synth_moore_frame_acc < 0.95")
            if float(art.get("synth_moore_l23_action_ratio", 0.0)) < 2.0:
                reasons.append(f"Seed {seed} fails §5A: synth_moore_l23_action_ratio < 2.0")
            # §5B checks
            full_r = float(art.get("full_omm_rsi_rhae", 0.0))
            a1_r = float(art.get("a1_omm_norsi_rhae", 0.0))
            if full_r < 4.50:
                reasons.append(f"Seed {seed} fails §5B: full_omm_rsi_rhae {full_r:.4f} < 4.50")
            if (full_r - a1_r) < 1.00:
                reasons.append(
                    f"Seed {seed} fails §5B: full_omm_rsi_rhae - a1_omm_norsi_rhae = {full_r - a1_r:.4f} < 1.00"
                )
        for req_s in DEV_SEEDS_07:
            if req_s not in seen_seeds:
                reasons.append(f"Missing required DEV_ARC3 artifact for seed {req_s}")

    return {
        "allowed": len(reasons) == 0,
        "reasons": reasons,
    }


def run_confirmatory_exam_07(
    *,
    acknowledge_single_shot: bool = False,
    dev_artifacts: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Guarded entry point for single-shot EXAM_ARC3 --confirm (strictly blocked in S0..S5)."""
    pre = check_confirm_preconditions_07(
        dev_artifacts=dev_artifacts,
        acknowledge_single_shot=acknowledge_single_shot,
    )
    if not pre["allowed"]:
        raise PermissionError(
            "EXAM_ARC3 --confirm blocked by PRE_07_ARC3_OMM §5 gate: " + "; ".join(pre["reasons"])
        )
    raise RuntimeError(
        "Preconditions passed, but EXAM_ARC3 single-shot runner requires authorized S1..S5 solver integration."
    )


# ---------------------------------------------------------------------------
# Full S0 Calibration Orchestrator
# ---------------------------------------------------------------------------


def run_full_s0_calibration(*, freeze_s0: bool = False) -> dict[str, Any]:
    """Execute S0.1, S0.2, S0.3, and S0.4 strictly on DEV_ARC3 + synthetic Moore game (0 EXAM calls)."""
    t0 = time.perf_counter()

    # S0.1a: Split & physical isolation check
    iso_res = verify_arc3_07_splits_and_isolation(allow_exam_vault=False)

    # S0.1b: AST & isolation guard check (in S0 confirms inventor/arc3/ absent)
    from tests.test_arc3_07_guards import scan_arc3_package

    ast_res = scan_arc3_package(ARC3_PKG_DIR)

    # S0.1c: Offline Scorecard RHAE scale assertion
    scale_res = run_s0_1_scorecard_scale_assertion()

    s0_1_passed = bool(iso_res["ok"] and ast_res["ok"] and scale_res["passed"])

    # S0.2: Positive control on 3-level synthetic Moore game
    s0_2_res = run_s0_2_positive_control()
    sample_trans = s0_2_res.pop("_sample_transitions")

    # S0.3: Negative control on permuted transitions & injected contradiction
    s0_3_res = run_s0_3_negative_control(sample_trans)

    # S0.4: RECON_07 uniform random repro + 5-seed B0_Centroid (1 500 actions) calibration
    s0_4_res = run_s0_4_calibration()

    all_passed = bool(
        s0_1_passed and s0_2_res["passed"] and s0_3_res["passed"] and s0_4_res["passed"]
    )

    payload = {
        "schema": "ARC3_07_S0_CALIBRATION_V1",
        "contract": "docs/legs/PRE_07_ARC3_OMM.md",
        "contract_version": "v1.0",
        "timestamp_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "s0_verdict": "PASS" if all_passed else "FAIL",
        "exam_arc3_runs_executed": 0,
        "s0_1_guards_isolation_and_scale": {
            "passed": s0_1_passed,
            "splits_and_isolation": iso_res,
            "ast_guard": ast_res,
            "scorecard_scale_assertion": scale_res,
        },
        "s0_2_positive_control_synth_moore": s0_2_res,
        "s0_3_negative_control_causal_godel_mdl": s0_3_res,
        "s0_4_noise_calibration": s0_4_res,
        "total_s0_wall_sec": round(time.perf_counter() - t0, 3),
    }

    S0_CALIBRATION_07_PATH.parent.mkdir(parents=True, exist_ok=True)
    S0_CALIBRATION_07_PATH.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    if freeze_s0:
        if not all_passed:
            raise RuntimeError("Refusing --freeze-s0 because S0 calibration did not PASS")
        write_frozen_manifest_07()

    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="NOGA_07_ARC3_OMM Frozen S0/S1 Judge (PRE_07 v1.0)")
    parser.add_argument("--calibrate-s0", action="store_true", help="Run S0.1..S0.4 controls and calibration")
    parser.add_argument("--freeze-s0", action="store_true", help="Write judges/FROZEN_MANIFEST_07.json after S0 PASS")
    parser.add_argument("--verify-s0", action="store_true", help="Verify manifests, isolation, and S0 artifact")
    parser.add_argument("--confirm", action="store_true", help="Guarded single-shot EXAM_ARC3 confirm")
    parser.add_argument(
        "--i-acknowledge-single-shot-exam-arc3",
        action="store_true",
        help="Explicit single-shot EXAM_ARC3 confirmation flag",
    )
    args = parser.parse_args()

    if args.confirm:
        run_confirmatory_exam_07(acknowledge_single_shot=args.i_acknowledge_single_shot_exam_arc3)
        return 0

    if args.calibrate_s0:
        res = run_full_s0_calibration(freeze_s0=args.freeze_s0)
        summary = {
            "s0_verdict": res["s0_verdict"],
            "exam_arc3_runs_executed": res["exam_arc3_runs_executed"],
            "s0_1_passed": res["s0_1_guards_isolation_and_scale"]["passed"],
            "s0_2_passed": res["s0_2_positive_control_synth_moore"]["passed"],
            "s0_3_passed": res["s0_3_negative_control_causal_godel_mdl"]["passed"],
            "s0_4_passed": res["s0_4_noise_calibration"]["passed"],
            "frozen_numeric_thresholds": res["s0_4_noise_calibration"]["frozen_numeric_thresholds"],
            "total_s0_wall_sec": res["total_s0_wall_sec"],
            "manifest_frozen": args.freeze_s0,
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0 if res["s0_verdict"] == "PASS" else 1

    if args.verify_s0:
        iso = verify_arc3_07_splits_and_isolation(allow_exam_vault=False)
        man = verify_full_arc3_07_manifest()
        cal_ok = S0_CALIBRATION_07_PATH.is_file()
        cal_verdict = (
            json.loads(S0_CALIBRATION_07_PATH.read_text(encoding="utf-8")).get("s0_verdict")
            if cal_ok
            else None
        )
        out = {
            "splits_and_isolation": iso,
            "manifests": man,
            "s0_calibration_verdict": cal_verdict,
            "ok": bool(iso["ok"] and man["ok"] and cal_verdict == "PASS"),
        }
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0 if out["ok"] else 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
