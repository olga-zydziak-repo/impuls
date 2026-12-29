"""Deterministic 3-level synthetic 64x64 Moore game for S0.2 and §5A (NOGA_07_ARC3_OMM).

Design:
  - 16x16 logical grid rendered onto 64x64 int8 frames (each logical cell = 4x4 pixels).
  - Palette (colors 0..5):
      0 = background
      1 = impassable wall / border
      2 = player-controlled agent (4-directional: 1=UP, 2=DOWN, 3=LEFT, 4=RIGHT)
      3 = switch tile: stepping onto it flips hidden latent register `gate_open: 0 -> 1`
          (visually persistent, so stepping onto goal gate BEFORE vs AFTER visiting switch
          yields different outcomes from identical local visual adjacency -> requires Moore register).
      4 = hazard tile: stepping onto it triggers `GAME_OVER` (requires `step(0)` RESET).
      5 = goal gate: stepping onto it with `gate_open == 1` completes the level; with
          `gate_open == 0` it blocks entry (staying in place, `NOT_FINISHED`).
  - Levels 1, 2, 3 have distinct shifted/rotated geometries while sharing the exact same
    object dynamics, hidden-register rule, hazard rule, and goal rule.
  - Implements `SyntheticBackendProtocol` for `Arc3OfflineBroker` (`runs_count == 1`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from judges.arc3_broker import ACTION_RESET, FRAME_HEIGHT, FRAME_WIDTH, compute_official_rhae_from_levels

CELL_SIZE: int = 4
GRID_DIM: int = 16  # 16 * 4 = 64

COLOR_BG: int = 0
COLOR_WALL: int = 1
COLOR_PLAYER: int = 2
COLOR_SWITCH: int = 3
COLOR_HAZARD: int = 4
COLOR_GATE: int = 5

ACTION_DELTAS: dict[int, tuple[int, int]] = {
    1: (-1, 0),  # UP
    2: (1, 0),   # DOWN
    3: (0, -1),  # LEFT
    4: (0, 1),   # RIGHT
}


@dataclass(frozen=True)
class SynthLevelSpec:
    start: tuple[int, int]
    switch: tuple[int, int]
    gate: tuple[int, int]
    hazards: tuple[tuple[int, int], ...]
    walls: tuple[tuple[int, int], ...]
    baseline_h: int


SYNTH_LEVELS: tuple[SynthLevelSpec, ...] = (
    # Level 1: player (2,2), switch (5,2), gate (2,6), hazard (2,4) & (3,4)
    # Optimal: (2,2)->(5,2) [3] -> (5,6) [4] -> (2,6) [3] = 10 actions
    SynthLevelSpec(
        start=(2, 2),
        switch=(5, 2),
        gate=(2, 6),
        hazards=((2, 4), (3, 4)),
        walls=((1, 4), (4, 4), (4, 5)),
        baseline_h=10,
    ),
    # Level 2: shifted to bottom-right quadrant with rotated corridor
    # Optimal: (13,13)->(13,9) [4] -> (9,9) [4] -> (9,13) [4] = 12 actions
    SynthLevelSpec(
        start=(13, 13),
        switch=(13, 9),
        gate=(9, 13),
        hazards=((11, 13), (11, 12)),
        walls=((11, 11), (12, 11), (10, 11)),
        baseline_h=12,
    ),
    # Level 3: shifted to bottom-left -> top-right with obstacle corridor
    # Optimal: (13,2)->(7,2) [6] -> (7,10) [8] = 14 actions
    SynthLevelSpec(
        start=(13, 2),
        switch=(7, 2),
        gate=(7, 10),
        hazards=((10, 5), (9, 6), (8, 7)),
        walls=((11, 4), (10, 4), (9, 4), (8, 5), (8, 6)),
        baseline_h=14,
    ),
)


class SynthMoore3LevelGame:
    """3-level deterministic 64x64 Moore game compatible with Arc3OfflineBroker."""

    def __init__(self, game_id: str = "synth-moore-3lvl-v1") -> None:
        self.game_id = game_id
        self._level_idx: int = 0
        self._levels_completed: int = 0
        self._win_levels: int = len(SYNTH_LEVELS)
        self._state: str = "NOT_FINISHED"
        self._player_pos: tuple[int, int] = SYNTH_LEVELS[0].start
        self._gate_open: int = 0
        self._actions_total: int = 0
        self._resets_total: int = 0
        self._level_actions: list[int] = [0 for _ in SYNTH_LEVELS]
        self._load_level(0)

    def _load_level(self, idx: int) -> None:
        spec = SYNTH_LEVELS[idx]
        self._level_idx = idx
        self._player_pos = spec.start
        self._gate_open = 0
        self._state = "NOT_FINISHED"

    def _is_wall(self, r: int, c: int, spec: SynthLevelSpec) -> bool:
        if r <= 0 or r >= GRID_DIM - 1 or c <= 0 or c >= GRID_DIM - 1:
            return True
        return (r, c) in spec.walls

    def _render_frame(self) -> np.ndarray:
        grid = np.zeros((FRAME_HEIGHT, FRAME_WIDTH), dtype=np.int8)
        spec = SYNTH_LEVELS[min(self._level_idx, self._win_levels - 1)]

        def _paint(r: int, c: int, color: int) -> None:
            r0 = r * CELL_SIZE
            c0 = c * CELL_SIZE
            grid[r0 : r0 + CELL_SIZE, c0 : c0 + CELL_SIZE] = color

        # Border walls
        for i in range(GRID_DIM):
            _paint(0, i, COLOR_WALL)
            _paint(GRID_DIM - 1, i, COLOR_WALL)
            _paint(i, 0, COLOR_WALL)
            _paint(i, GRID_DIM - 1, COLOR_WALL)

        for wr, wc in spec.walls:
            _paint(wr, wc, COLOR_WALL)
        for hr, hc in spec.hazards:
            _paint(hr, hc, COLOR_HAZARD)

        _paint(spec.switch[0], spec.switch[1], COLOR_SWITCH)
        _paint(spec.gate[0], spec.gate[1], COLOR_GATE)

        # Draw player last (if on switch, player occupies cell; when player moves off, switch reappears)
        if self._state != "GAME_OVER":
            _paint(self._player_pos[0], self._player_pos[1], COLOR_PLAYER)
        return grid

    def initial_observation(self) -> tuple[list[np.ndarray], tuple[int, ...], str, int, int]:
        return ([self._render_frame()], (1, 2, 3, 4), self._state, self._levels_completed, self._win_levels)

    def step_action(
        self, action: int, *, x: int | None = None, y: int | None = None
    ) -> tuple[list[np.ndarray], tuple[int, ...], str, int, int]:
        if self._state == "WIN":
            return ([self._render_frame()], (1, 2, 3, 4), self._state, self._levels_completed, self._win_levels)

        self._actions_total += 1
        cur_lvl = min(self._level_idx, self._win_levels - 1)
        self._level_actions[cur_lvl] += 1

        if action == ACTION_RESET:
            self._resets_total += 1
            self._load_level(cur_lvl)
            return ([self._render_frame()], (1, 2, 3, 4), self._state, self._levels_completed, self._win_levels)

        if self._state == "GAME_OVER":
            return ([self._render_frame()], (1, 2, 3, 4), self._state, self._levels_completed, self._win_levels)

        delta = ACTION_DELTAS.get(action)
        if delta is None:
            return ([self._render_frame()], (1, 2, 3, 4), self._state, self._levels_completed, self._win_levels)

        spec = SYNTH_LEVELS[cur_lvl]
        nr = self._player_pos[0] + delta[0]
        nc = self._player_pos[1] + delta[1]

        if self._is_wall(nr, nc, spec):
            # Blocked by wall -> stay put
            pass
        elif (nr, nc) in spec.hazards:
            self._player_pos = (nr, nc)
            self._state = "GAME_OVER"
        elif (nr, nc) == spec.gate:
            if self._gate_open == 1:
                self._levels_completed += 1
                if self._levels_completed >= self._win_levels:
                    self._player_pos = (nr, nc)
                    self._state = "WIN"
                else:
                    self._load_level(self._levels_completed)
            else:
                # Gate is locked while hidden register gate_open == 0 -> bounce back
                pass
        else:
            self._player_pos = (nr, nc)
            if self._player_pos == spec.switch:
                self._gate_open = 1

        return ([self._render_frame()], (1, 2, 3, 4), self._state, self._levels_completed, self._win_levels)

    def close_and_score(self) -> dict[str, Any]:
        baselines = [spec.baseline_h for spec in SYNTH_LEVELS]
        rhae, lvl_scores = compute_official_rhae_from_levels(
            self._level_actions, baselines, self._levels_completed
        )
        return {
            "rhae_score": rhae,
            "scorecard_runs_count": 1,
            "scorecard_actions": self._actions_total,
            "scorecard_resets": self._resets_total,
            "levels_completed": self._levels_completed,
            "level_actions": list(self._level_actions),
            "level_scores": lvl_scores,
            "level_baseline_actions": baselines,
        }
