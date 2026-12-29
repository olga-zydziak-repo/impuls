"""B1_NoveltyProbe baseline using shared ScenePerception & ACTION6 reduction (PRE_07 §3).

Strictly no transition model M_t, no mental planning, and no within-game RSI transfer.
Probes least-explored (action, target_type_key) interactions while pruning proven no-ops.
"""

from __future__ import annotations

import random
from collections import Counter
from typing import Any

from inventor.arc3.perception import (
    ACTION_CLICK,
    Action6Target,
    SceneFrame,
    ScenePerception,
)


class B1NoveltyProbeAgent:
    """Shared-perception novelty explorer without world model M_t or level transfer."""

    def __init__(self, *, seed: int) -> None:
        self._rng = random.Random(int(seed))
        self._perception = ScenePerception()
        self._reset_level_memory()

    def _reset_level_memory(self) -> None:
        self._perception.reset_level()
        self._pair_counts: Counter[Any] = Counter()
        self._pair_effective: Counter[Any] = Counter()
        self._pair_noops: Counter[Any] = Counter()
        self._frame_tried: dict[int, set[Any]] = {}
        self._frame_visits: Counter[int] = Counter()
        self._responsive_types: set[tuple[int, int, int, str]] = set()
        self._noops_count: int = 0
        self._effective_steps: int = 0

    def run_episode(self, handle: Any) -> dict[str, Any]:
        obs = handle.observe()
        prev_levels = int(obs.levels_completed)
        self._reset_level_memory()
        scene = self._perception.extract(obs.frames[-1], update_hud=True)
        self._frame_visits[scene.frame_hash] += 1

        while obs.state != "WIN" and not obs.budget_exhausted:
            if obs.state == "GAME_OVER":
                obs = handle.request_reset()
                scene = self._perception.extract(obs.frames[-1], update_hud=True)
                self._frame_visits[scene.frame_hash] += 1
                continue

            avail = obs.available_actions if obs.available_actions else (1,)
            choice = self._select_action(scene, avail)
            act_int, x, y, pair_key, exact_key = choice

            prev_hash = scene.frame_hash
            if act_int == ACTION_CLICK:
                obs_next = handle.step(act_int, x=x, y=y)
            else:
                obs_next = handle.step(act_int)

            # Reset all per-level novelty tables on level advance (no within-game RSI!)
            if int(obs_next.levels_completed) > prev_levels:
                prev_levels = int(obs_next.levels_completed)
                self._reset_level_memory()
                obs = obs_next
                if obs.state != "WIN":
                    scene = self._perception.extract(obs.frames[-1], update_hud=True)
                    self._frame_visits[scene.frame_hash] += 1
                continue

            next_scene = self._perception.extract(obs_next.frames[-1], update_hud=True)
            self._frame_tried.setdefault(prev_hash, set()).add(exact_key)
            self._pair_counts[pair_key] += 1

            changed = (next_scene.frame_hash != prev_hash) or (obs_next.state == "GAME_OVER")
            if changed:
                self._pair_effective[pair_key] += 1
                self._effective_steps += 1
                if act_int == ACTION_CLICK and isinstance(pair_key[1], tuple):
                    self._responsive_types.add(pair_key[1])
            else:
                self._pair_noops[pair_key] += 1
                self._noops_count += 1

            obs = obs_next
            scene = next_scene
            self._frame_visits[scene.frame_hash] += 1

        return {
            "policy": "B1_NoveltyProbe",
            "effective_steps": self._effective_steps,
            "noops_count": self._noops_count,
            "unique_frames_seen": len(self._frame_visits),
            "dynamic_1step_obj_acc_after_50": 0.0,
            "mean_mental_steps_per_real_action": 0.0,
        }

    def _select_action(
        self, scene: SceneFrame, avail: tuple[int, ...]
    ) -> tuple[int, int | None, int | None, Any, Any]:
        tried_here = self._frame_tried.get(scene.frame_hash, set())
        candidates: list[tuple[float, int, int | None, int | None, Any, Any]] = []

        # Non-click actions
        for act in avail:
            if act == ACTION_CLICK:
                continue
            pair_key = (act, None)
            exact_key = (act, None, None)
            if exact_key in tried_here:
                continue
            cnt = self._pair_counts[pair_key]
            noops = self._pair_noops[pair_key]
            eff = self._pair_effective[pair_key]
            # Penalize actions that have been pure no-ops repeatedly
            noop_ratio = noops / max(1, cnt)
            score = cnt * 1.0 + noop_ratio * 8.0 - (0.35 if eff > 0 else 0.0) + self._rng.random() * 0.25
            candidates.append((score, act, None, None, pair_key, exact_key))

        # ACTION6 targets reduced via ScenePerception
        if ACTION_CLICK in avail:
            targets: list[Action6Target] = self._perception.extract_action6_targets(
                scene,
                max_targets=48,
                include_adjacent_to_types=self._responsive_types if self._responsive_types else None,
            )
            for tgt in targets:
                pair_key = (ACTION_CLICK, tgt.target_type_key)
                exact_key = (ACTION_CLICK, tgt.x, tgt.y)
                if exact_key in tried_here:
                    continue
                cnt = self._pair_counts[pair_key]
                noops = self._pair_noops[pair_key]
                eff = self._pair_effective[pair_key]
                # Prune target types proven pure no-op across >= 3 distinct tries unless nothing else exists
                noop_pen = 20.0 if (eff == 0 and noops >= 3) else (noops / max(1, cnt)) * 6.0
                # Strongly favor completely untried object types first, then responsive types
                novelty = 0.0 if cnt == 0 else (1.5 + cnt * 0.4 - (1.2 if eff > 0 else 0.0))
                score = novelty + noop_pen + self._rng.random() * 0.3
                candidates.append((score, ACTION_CLICK, tgt.x, tgt.y, pair_key, exact_key))

        if candidates:
            candidates.sort(key=lambda item: item[0])
            best = candidates[0]
            return best[1], best[2], best[3], best[4], best[5]

        # All candidates in this exact frame already tried -> pick random available action (escape or trigger)
        act = self._rng.choice(avail)
        if act == ACTION_CLICK:
            targets = self._perception.extract_action6_targets(scene, max_targets=32)
            if targets:
                tgt = self._rng.choice(targets)
                return ACTION_CLICK, tgt.x, tgt.y, (ACTION_CLICK, tgt.target_type_key), (ACTION_CLICK, tgt.x, tgt.y)
            rx = self._rng.randint(0, 63)
            ry = self._rng.randint(0, 63)
            return ACTION_CLICK, rx, ry, (ACTION_CLICK, None), (ACTION_CLICK, rx, ry)
        return act, None, None, (act, None), (act, None, None)
