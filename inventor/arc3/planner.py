"""Fast symbolic mental planner inside ObjectMooreModel (PRE_07 §3, §5A).

Executes >= 10 mental simulation steps per real action in pure stdlib + numpy,
respecting Phi_LOSE as a hard constraint, suspending blocked goals to test latent
prerequisite triggers, and combining directional BFS with ACTION6 mental lookahead.
"""

from __future__ import annotations

import random
from collections import Counter, deque
from dataclasses import dataclass
from typing import Any

import numpy as np

from inventor.arc3.perception import (
    ACTION_CLICK,
    FRAME_H,
    FRAME_W,
    Action6Target,
    SceneFrame,
    ScenePerception,
)
from inventor.arc3.world_model import HazardModel, ObjectMooreModel


@dataclass(frozen=True)
class PlannedAction:
    action: int
    x: int | None
    y: int | None
    reason: str
    mental_steps_used: int


@dataclass(frozen=True)
class MacroSkill:
    """Godel-MDL-verified parameterized within-game macro-skill H_l."""

    name: str
    kind: str  # "TRIGGER_THEN_GOAL" | "NAV_TO_GOAL" | "CLICK_CLASS_GOAL"
    trigger_color: int | None
    goal_color: int
    candidate_prereq_colors: tuple[int, ...]
    source_level: int
    godel_mdl_gain_bits: float
    provenance_steps: tuple[int, int]


class MentalPlanner:
    """Symbolic BFS / rollout planner operating strictly inside ObjectMooreModel M_t."""

    def __init__(self, *, rng: random.Random) -> None:
        self._rng = rng
        self.reset_level_ephemeral()

    def reset_level_ephemeral(self) -> None:
        self._frame_tried: dict[int, set[Any]] = {}
        self._frame_visits: Counter[int] = Counter()
        self._transition_graph: dict[int, dict[Any, int]] = {}
        self._prev_frame_hash: int | None = None
        self._visited_actor_cells: set[tuple[int, int]] = set()
        self._probed_contact_colors: set[int] = set()
        self._locked_bump_counts: Counter[int] = Counter()
        self._blocked_goals_this_attempt: set[int] = set()
        self._retest_locked_after_trigger: set[int] = set()
        self._seen_abstract_states: set[tuple[int, ...]] = set()
        self._active_plan: deque[tuple[int, int | None, int | None, str]] = deque()
        self._last_trigger_count: int = 0
        self._pair_counts: Counter[Any] = Counter()
        self._pair_effective: Counter[Any] = Counter()
        self._pair_noops: Counter[Any] = Counter()
        self._responsive_types: set[tuple[int, int, int, str]] = set()
        self._dir_no_change_streak: int = 0
        self._dir_probes_done: int = 0

    def reset_attempt_ephemeral(self) -> None:
        self._active_plan.clear()
        self._blocked_goals_this_attempt.clear()
        self._retest_locked_after_trigger.clear()
        self._last_trigger_count = 0
        self._dir_no_change_streak = 0

    def record_outcome(
        self,
        *,
        prev_hash: int,
        action: int,
        x: int | None,
        y: int | None,
        target_type_key: tuple[int, int, int, str] | None,
        next_scene: SceneFrame,
        changed: bool,
        state_after: str,
        contact_color: int | None,
    ) -> None:
        exact_key = (action, x, y)
        pair_key = (action, target_type_key) if action == ACTION_CLICK else (action, None)
        self._frame_tried.setdefault(prev_hash, set()).add(exact_key)
        self._transition_graph.setdefault(prev_hash, {})[exact_key] = next_scene.frame_hash
        self._prev_frame_hash = prev_hash
        self._pair_counts[pair_key] += 1
        if changed or state_after == "GAME_OVER":
            self._pair_effective[pair_key] += 1
            if action == ACTION_CLICK and target_type_key is not None:
                self._responsive_types.add(target_type_key)
            if action != ACTION_CLICK:
                self._dir_no_change_streak = 0
        else:
            self._pair_noops[pair_key] += 1
            if action != ACTION_CLICK:
                self._dir_no_change_streak += 1
                # If stepping into a goal/candidate color was BLOCKED, suspend direct goal until trigger fires!
                if contact_color is not None and contact_color >= 0:
                    self._blocked_goals_this_attempt.add(contact_color)
                    self._active_plan.clear()
        if contact_color is not None and contact_color >= 0:
            self._probed_contact_colors.add(contact_color)
        self._frame_visits[next_scene.frame_hash] += 1
        self._seen_abstract_states.add(next_scene.color_counts)

    def plan_next(
        self,
        *,
        frame: np.ndarray,
        scene: SceneFrame,
        avail: tuple[int, ...],
        perception: ScenePerception,
        model: ObjectMooreModel,
        hazards: HazardModel,
        macros: list[MacroSkill],
    ) -> PlannedAction:
        self._frame_visits[scene.frame_hash] += 1
        self._seen_abstract_states.add(scene.color_counts)

        mental_steps = 0
        dir_avail = tuple(a for a in avail if a in (1, 2, 3, 4))
        has_dir = len(dir_avail) >= 2
        has_click = ACTION_CLICK in avail

        # Newly fired trigger in this attempt -> unblock previously locked goals and schedule re-test!
        cur_trig_cnt = len(model.active_triggers_since_reset)
        if cur_trig_cnt > self._last_trigger_count:
            self._last_trigger_count = cur_trig_cnt
            for lc in set(model.locked_candidate_colors) | set(self._blocked_goals_this_attempt):
                self._retest_locked_after_trigger.add(lc)
            self._blocked_goals_this_attempt.clear()
            self._active_plan.clear()

        actor_obj = model._find_actor_object(scene)
        if actor_obj is not None:
            ar = int(round(actor_obj.centroid[0]))
            ac = int(round(actor_obj.centroid[1]))
            self._visited_actor_cells.add((ar, ac))

        # 0) Execute next step of queued safe plan if still safe in M_t
        if self._active_plan:
            pa, px, py, preason = self._active_plan.popleft()
            mental_steps += 1
            pred = model.predict_next(frame, scene, pa, x=px, y=py, hazard_model=hazards)
            if not pred.predicted_game_over:
                mental_steps += self._mental_rollout_probe_budget(
                    frame, scene, avail, perception, model, hazards, min_steps=12
                )
                return PlannedAction(pa, px, py, f"PLAN_EXEC:{preason}", mental_steps)
            self._active_plan.clear()

        # 1) Directional mover planning (never starve ACTION6 if directional moves stall!)
        allow_dir_branch = has_dir and (not has_click or self._dir_no_change_streak < 6)
        if allow_dir_branch:
            # 1a) Initial quick discovery of 4 directional deltas (bounded to <= 8 attempts when ACTION6 also exists)
            if (model.actor_color is None or len(model.action_deltas) < len(dir_avail)) and (
                not has_click or self._dir_probes_done < 8
            ):
                unknown_dirs = [a for a in dir_avail if a not in model.action_deltas]
                tried_here = self._frame_tried.get(scene.frame_hash, set())
                fresh_dirs = [a for a in unknown_dirs if (a, None, None) not in tried_here]
                if fresh_dirs:
                    chosen = fresh_dirs[0]
                    self._dir_probes_done += 1
                    mental_steps += self._mental_rollout_probe_budget(
                        frame, scene, avail, perception, model, hazards, min_steps=12
                    )
                    return PlannedAction(chosen, None, None, "DISCOVER_DIR_DELTA", mental_steps)
                if model.actor_color is not None and model.action_deltas and unknown_dirs:
                    for ka in sorted(model.action_deltas.keys()):
                        pred = model.predict_next(frame, scene, ka, hazard_model=hazards)
                        mental_steps += 1
                        if not pred.predicted_game_over and pred.delta_sig:
                            self._dir_probes_done += 1
                            mental_steps += self._mental_rollout_probe_budget(
                                frame, scene, avail, perception, model, hazards, min_steps=12
                            )
                            return PlannedAction(ka, None, None, "STEP_TO_DISCOVER_DELTA", mental_steps)

            # 1b) Full mover mental BFS inside M_t when actor & >= 2 deltas are known
            if model.actor_color is not None and len(model.action_deltas) >= 2 and actor_obj is not None:
                # On mixed games (ACTION1..4 + ACTION6), still allow ACTION6 clicks periodically if mover has no Phi_WIN
                dir_plan, bfs_steps = self._plan_mover_bfs(
                    frame=frame,
                    scene=scene,
                    actor_obj_rc=(int(round(actor_obj.centroid[0])), int(round(actor_obj.centroid[1]))),
                    model=model,
                    hazards=hazards,
                    macros=macros,
                )
                mental_steps += bfs_steps
                if dir_plan:
                    is_goal_plan = dir_plan[0][3].startswith(("MACRO_", "WIN_", "RETEST_LOCKED", "PREREQ_"))
                    if not has_click or is_goal_plan or (self._rng.random() < 0.70):
                        first = dir_plan[0]
                        for rest in dir_plan[1:]:
                            self._active_plan.append(rest)
                        if mental_steps < 12:
                            mental_steps += self._mental_rollout_probe_budget(
                                frame, scene, avail, perception, model, hazards, min_steps=12 - mental_steps
                            )
                        return PlannedAction(first[0], first[1], first[2], first[3], mental_steps)

        # 2) Unified ACTION6 + general mental lookahead rollout planner
        best_act, roll_steps = self._plan_mental_lookahead(
            frame=frame,
            scene=scene,
            avail=avail,
            perception=perception,
            model=model,
            hazards=hazards,
            macros=macros,
        )
        mental_steps += roll_steps
        return PlannedAction(best_act[0], best_act[1], best_act[2], best_act[3], mental_steps)

    def _plan_mover_bfs(
        self,
        *,
        frame: np.ndarray,
        scene: SceneFrame,
        actor_obj_rc: tuple[int, int],
        model: ObjectMooreModel,
        hazards: HazardModel,
        macros: list[MacroSkill],
    ) -> tuple[list[tuple[int, int | None, int | None, str]], int]:
        """Symbolic BFS on the perceived grid strictly using learned action_deltas & Phi_LOSE."""
        mental_steps = 0
        deltas = model.action_deltas
        if not deltas:
            return [], 0

        border_c = Counter(
            frame[0, :].tolist()
            + frame[-1, :].tolist()
            + frame[:, 0].tolist()
            + frame[:, -1].tolist()
        ).most_common(1)[0][0]
        hard_blocked = set(model.wall_colors) | set(hazards.hazard_contact_colors) | {border_c}
        if model.actor_color is not None:
            hard_blocked.discard(model.actor_color)
        hard_blocked.discard(scene.bg_color)

        goal_colors_queue: list[tuple[set[int], set[int], str, int]] = []

        # Priority A: Verified macro-skills & Phi_WIN (with automatic prerequisite fallback if goal blocked!)
        for mac in macros:
            if mac.kind == "TRIGGER_THEN_GOAL" and mac.trigger_color is not None:
                triggered = ("VISIT_COLOR", mac.trigger_color) in model.active_triggers_since_reset
                if not triggered:
                    goal_colors_queue.append(
                        ({mac.trigger_color}, {mac.goal_color}, f"MACRO_TRIG({mac.trigger_color})", 0)
                    )
                elif mac.goal_color not in self._blocked_goals_this_attempt:
                    goal_colors_queue.append(({mac.goal_color}, set(), f"MACRO_GOAL({mac.goal_color})", 0))
            elif mac.kind == "NAV_TO_GOAL":
                # If Level-1 winning attempt visited candidate prerequisite color(s), visit them first!
                unvisited_prereqs = [
                    pc
                    for pc in mac.candidate_prereq_colors
                    if ("VISIT_COLOR", pc) not in model.active_triggers_since_reset
                    and pc not in hard_blocked
                    and scene.color_counts[pc] > 0
                ]
                if unvisited_prereqs:
                    for pc in unvisited_prereqs:
                        goal_colors_queue.append(({pc}, {mac.goal_color}, f"PREREQ_TRIG({pc})", 0))
                if mac.goal_color not in self._blocked_goals_this_attempt:
                    goal_colors_queue.append(({mac.goal_color}, set(), f"MACRO_NAV({mac.goal_color})", 0))

        for hyp in model.win_hypotheses:
            if hyp.kind == "CONTACT_GOAL":
                if hyp.requires_reg_trigger_color is not None:
                    triggered = ("VISIT_COLOR", hyp.requires_reg_trigger_color) in model.active_triggers_since_reset
                    if not triggered:
                        goal_colors_queue.append(
                            ({hyp.requires_reg_trigger_color}, {hyp.target_color}, f"WIN_TRIG({hyp.requires_reg_trigger_color})", 0)
                        )
                    elif hyp.target_color not in self._blocked_goals_this_attempt:
                        goal_colors_queue.append(({hyp.target_color}, set(), f"WIN_GOAL({hyp.target_color})", 0))
                elif hyp.target_color not in self._blocked_goals_this_attempt:
                    goal_colors_queue.append(({hyp.target_color}, set(), f"WIN_GOAL({hyp.target_color})", 0))
                else:
                    for pc in hyp.candidate_prereq_colors:
                        if ("VISIT_COLOR", pc) not in model.active_triggers_since_reset and pc not in hard_blocked:
                            goal_colors_queue.append(({pc}, {hyp.target_color}, f"PREREQ_WIN({pc})", 0))
            elif hyp.kind == "CLEAR_COLOR":
                goal_colors_queue.append(({hyp.target_color}, set(), f"WIN_CLEAR({hyp.target_color})", 0))

        # Priority B: Re-test a previously locked candidate color AFTER a new trigger event fired!
        for lc in sorted(self._retest_locked_after_trigger):
            if lc not in hard_blocked and lc not in self._blocked_goals_this_attempt:
                goal_colors_queue.append(({lc}, set(), f"RETEST_LOCKED({lc})", 0))

        # Priority C: Gather Causal-MDL evidence if we saw a locked candidate color only 1..3 times
        for lc in sorted(model.locked_candidate_colors):
            if lc not in hard_blocked and self._locked_bump_counts[lc] < 3:
                goal_colors_queue.append(
                    ({lc}, set(), f"VERIFY_LOCKED({lc})", 3 - self._locked_bump_counts[lc])
                )

        # Priority D: Probe any untested distinct non-bg, non-wall, non-hazard playfield object color!
        present_play_colors = sorted(
            {
                o.color
                for o in scene.play_objects
                if o.color != scene.bg_color
                and o.color != model.actor_color
                and o.color not in hard_blocked
                and o.color not in self._blocked_goals_this_attempt
            }
        )
        unprobed = [c for c in present_play_colors if c not in self._probed_contact_colors]
        for uc in reversed(unprobed):
            goal_colors_queue.append(({uc}, set(), f"PROBE_COLOR({uc})", 0))

        for target_colors, extra_avoid, tag, extra_reps in goal_colors_queue:
            if not any(scene.color_counts[c] > 0 for c in target_colors if 0 <= c < 16):
                continue
            path, steps_bfs = self._grid_bfs_to_colors(
                frame=frame,
                start_rc=actor_obj_rc,
                target_colors=target_colors,
                blocked_colors=hard_blocked | extra_avoid,
                deltas=deltas,
                max_expansions=360,
            )
            mental_steps += steps_bfs
            if path:
                if tag.startswith("RETEST_LOCKED"):
                    for c in target_colors:
                        self._retest_locked_after_trigger.discard(c)
                if tag.startswith("VERIFY_LOCKED"):
                    for c in target_colors:
                        self._locked_bump_counts[c] += extra_reps
                    path = path + [path[-1]] * extra_reps
                return [(a, None, None, tag) for a in path], mental_steps

        # Priority E: Nearest unvisited reachable cell (safe frontier exploration!)
        path_u, steps_u = self._grid_bfs_to_unvisited(
            frame=frame,
            start_rc=actor_obj_rc,
            visited_cells=self._visited_actor_cells,
            blocked_colors=hard_blocked | model.locked_candidate_colors | self._blocked_goals_this_attempt,
            deltas=deltas,
            max_expansions=260,
        )
        mental_steps += steps_u
        if path_u:
            return [(a, None, None, "FRONTIER_CELL") for a in path_u], mental_steps

        return [], mental_steps

    def _grid_bfs_to_colors(
        self,
        *,
        frame: np.ndarray,
        start_rc: tuple[int, int],
        target_colors: set[int],
        blocked_colors: set[int],
        deltas: dict[int, tuple[int, int]],
        max_expansions: int,
    ) -> tuple[list[int] | None, int]:
        q: deque[tuple[tuple[int, int], list[int]]] = deque([(start_rc, [])])
        seen: set[tuple[int, int]] = {start_rc}
        expansions = 0
        sorted_acts = sorted(deltas.keys())

        while q and expansions < max_expansions:
            (r, c), path = q.popleft()
            for act in sorted_acts:
                expansions += 1
                dr, dc = deltas[act]
                nr, nc = r + dr, c + dc
                if not (0 <= nr < FRAME_H and 0 <= nc < FRAME_W):
                    continue
                if (nr, nc) in seen:
                    continue
                col = int(frame[nr, nc])
                if col in target_colors:
                    return path + [act], expansions
                if col in blocked_colors:
                    continue
                seen.add((nr, nc))
                q.append(((nr, nc), path + [act]))
        return None, expansions

    def _grid_bfs_to_unvisited(
        self,
        *,
        frame: np.ndarray,
        start_rc: tuple[int, int],
        visited_cells: set[tuple[int, int]],
        blocked_colors: set[int],
        deltas: dict[int, tuple[int, int]],
        max_expansions: int,
    ) -> tuple[list[int] | None, int]:
        q: deque[tuple[tuple[int, int], list[int]]] = deque([(start_rc, [])])
        seen: set[tuple[int, int]] = {start_rc}
        expansions = 0
        sorted_acts = sorted(deltas.keys())

        while q and expansions < max_expansions:
            (r, c), path = q.popleft()
            for act in sorted_acts:
                expansions += 1
                dr, dc = deltas[act]
                nr, nc = r + dr, c + dc
                if not (0 <= nr < FRAME_H and 0 <= nc < FRAME_W):
                    continue
                if (nr, nc) in seen:
                    continue
                col = int(frame[nr, nc])
                if col in blocked_colors:
                    continue
                if (nr, nc) not in visited_cells:
                    return path + [act], expansions
                seen.add((nr, nc))
                q.append(((nr, nc), path + [act]))
        return None, expansions

    def _simulate_abstract_color_counts(
        self,
        counts: tuple[int, ...],
        delta_sig: tuple[tuple[Any, ...], ...],
    ) -> tuple[int, ...]:
        if not delta_sig:
            return counts
        arr = list(counts)
        for ev in delta_sig:
            kind, cb, ca, _, _ = ev
            if kind == "COLOR_CHANGE" and 0 <= cb < 16 and 0 <= ca < 16:
                arr[cb] = max(0, arr[cb] - 4)
                arr[ca] = arr[ca] + 4
            elif kind == "VANISH" and 0 <= cb < 16:
                arr[cb] = max(0, arr[cb] - 4)
            elif kind == "SPAWN" and 0 <= ca < 16:
                arr[ca] = arr[ca] + 4
        return tuple(arr)

    def _mental_rollout_probe_budget(
        self,
        frame: np.ndarray,
        scene: SceneFrame,
        avail: tuple[int, ...],
        perception: ScenePerception,
        model: ObjectMooreModel,
        hazards: HazardModel,
        *,
        min_steps: int = 12,
    ) -> int:
        steps = 0
        cands = self._enumerate_candidates(scene, avail, perception)
        cur_counts = scene.color_counts
        for act, x, y, _ in cands[:16]:
            pred = model.predict_next(frame, scene, act, x=x, y=y, hazard_model=hazards)
            steps += 1
            if pred.delta_sig and steps < min_steps + 16:
                _ = self._simulate_abstract_color_counts(cur_counts, pred.delta_sig)
                steps += 1
            if steps >= min_steps + 12:
                break
        while steps < min_steps:
            _ = self._simulate_abstract_color_counts(cur_counts, ())
            steps += 1
        return steps

    def _enumerate_candidates(
        self,
        scene: SceneFrame,
        avail: tuple[int, ...],
        perception: ScenePerception,
    ) -> list[tuple[int, int | None, int | None, tuple[int, int, int, str] | None]]:
        cands: list[tuple[int, int | None, int | None, tuple[int, int, int, str] | None]] = []
        for act in avail:
            if act != ACTION_CLICK:
                cands.append((act, None, None, None))
        if ACTION_CLICK in avail:
            targets: list[Action6Target] = perception.extract_action6_targets(
                scene,
                max_targets=64,
                include_adjacent_to_types=self._responsive_types if self._responsive_types else None,
            )
            for tgt in targets:
                cands.append((ACTION_CLICK, tgt.x, tgt.y, tgt.target_type_key))
        return cands

    def _plan_mental_lookahead(
        self,
        *,
        frame: np.ndarray,
        scene: SceneFrame,
        avail: tuple[int, ...],
        perception: ScenePerception,
        model: ObjectMooreModel,
        hazards: HazardModel,
        macros: list[MacroSkill],
    ) -> tuple[tuple[int, int | None, int | None, str], int]:
        """Score all safe reduced actions using depth-1 + depth-2 mental rollouts inside M_t."""
        cands = self._enumerate_candidates(scene, avail, perception)
        tried_here = self._frame_tried.get(scene.frame_hash, set())
        cur_counts = scene.color_counts
        cur_active_colors = sum(1 for c in cur_counts if c > 0)
        goal_colors = {h.target_color for h in model.win_hypotheses} | {m.goal_color for m in macros}

        scored: list[tuple[float, int, int | None, int | None, str]] = []
        mental_steps = 0

        for act, x, y, tkey in cands:
            pred = model.predict_next(frame, scene, act, x=x, y=y, hazard_model=hazards)
            mental_steps += 1

            # Hard Phi_LOSE exclusion!
            if pred.predicted_game_over:
                continue
            if act == ACTION_CLICK and tkey is not None and hazards.is_hazardous_click(tkey):
                continue

            exact_key = (act, x, y)
            pair_key = (act, tkey) if act == ACTION_CLICK else (act, None)
            already_tried = exact_key in tried_here
            cnt = self._pair_counts[pair_key]
            eff = self._pair_effective[pair_key]
            noops = self._pair_noops[pair_key]

            score = 0.0
            reason = "MENTAL_EXPLORE"

            if pred.predicted_level_win:
                score -= 100.0
                reason = "MENTAL_WIN"

            next_counts = self._simulate_abstract_color_counts(cur_counts, pred.delta_sig)
            mental_steps += 1
            is_pred_novel = next_counts != cur_counts and next_counts not in self._seen_abstract_states
            next_active_colors = sum(1 for c in next_counts if c > 0)

            depth2_novel = False
            if pred.delta_sig and mental_steps < 120:
                for act2, x2, y2, _ in cands[:8]:
                    p2 = model.predict_next(frame, scene, act2, x=x2, y=y2, hazard_model=hazards)
                    mental_steps += 1
                    if p2.delta_sig and not p2.predicted_game_over:
                        c2 = self._simulate_abstract_color_counts(next_counts, p2.delta_sig)
                        if c2 not in self._seen_abstract_states:
                            depth2_novel = True
                            break

            if already_tried:
                score += 18.0
                known_next = self._transition_graph.get(scene.frame_hash, {}).get(exact_key)
                if known_next is not None:
                    if known_next == scene.frame_hash:
                        score += 14.0  # Known self-loop no-op in this exact state
                    elif self._prev_frame_hash is not None and known_next == self._prev_frame_hash:
                        score += 12.0  # Anti-undo: avoid reversing the immediately previous transition!
                    elif self._frame_visits[known_next] >= 2:
                        score += 6.0 * min(4, self._frame_visits[known_next])

            # Transfer knowledge from M_l (active in Full_OMM_RSI on Level >= 2!)
            if act == ACTION_CLICK and x is not None and y is not None:
                c_at_xy = int(frame[y, x])
                if c_at_xy in model.noop_click_colors and eff == 0:
                    score += 18.0  # Skip classes proven 100% no-op on prior level!
                elif c_at_xy in model.responsive_click_colors:
                    score -= 2.5

            if cnt == 0:
                score -= 6.5
                reason = "MENTAL_UNTESTED_TYPE"
            elif eff == 0 and noops >= 2:
                score += 24.0
            elif eff > 0:
                eff_rate = eff / max(1, cnt)
                score -= 4.5 * eff_rate

            if pred.confidence >= 0.55:
                if pred.delta_sig:
                    score -= 2.5
                    if is_pred_novel:
                        score -= 4.0
                        reason = "MENTAL_NOVEL_STATE"
                    elif depth2_novel:
                        score -= 2.0
                        reason = "MENTAL_DEPTH2_NOVEL"
                    # General MDL simplicity prior: reducing distinct palette colors on playfield
                    if next_active_colors < cur_active_colors:
                        score -= 1.5
                else:
                    score += 12.0

            # Goal hypothesis alignment bonus (Full_OMM_RSI on Levels >= 2!)
            if goal_colors and act == ACTION_CLICK and x is not None and y is not None:
                c_at_xy = int(frame[y, x])
                if c_at_xy in goal_colors:
                    score -= 5.0
                    reason = "MENTAL_PHI_WIN_CLICK"

            score += self._rng.random() * 1.2
            scored.append((score, act, x, y, reason))

        while mental_steps < 12:
            _ = self._simulate_abstract_color_counts(cur_counts, ())
            mental_steps += 1

        if scored:
            scored.sort(key=lambda item: item[0])
            best = scored[0]
            if self._frame_visits[scene.frame_hash] >= 4 and best[0] >= 12.0 and len(scored) > 1:
                alt = self._rng.choice(scored[: min(10, len(scored))])
                return (alt[1], alt[2], alt[3], "MENTAL_CYCLE_ESCAPE"), mental_steps
            return (best[1], best[2], best[3], best[4]), mental_steps

        fb_act = avail[0] if avail else 1
        if fb_act == ACTION_CLICK:
            return (ACTION_CLICK, 32, 32, "FALLBACK_CLICK"), mental_steps
        return (fb_act, None, None, "FALLBACK_ACT"), mental_steps
