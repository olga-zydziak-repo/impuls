"""Airtight offline broker for NOGA_07_ARC3_OMM (PRE_07_ARC3_OMM v1.0).

Security & measurement invariants enforced by this module:
  1. BLIND VAULT: Never reads or inspects game source files; never exposes the raw `env`,
     `Arcade`, `Scorecard`, `game_id`, or human baselines `h_{l,e}` to any agent.
  2. PRIVATE REGISTRY: Live environment handles live strictly inside a module-private
     dictionary keyed by opaque integer tokens; `Arc3EpisodeHandle` has no `env` attribute
     and overrides `__repr__` / `__dir__` to prevent leaking `game_id` or internals.
  3. SINGLE CONTINUOUS RUN (`runs_count == 1`): `env.reset()` is NEVER exposed and calling
     `handle.reset()` raises `PermissionError`. Level resets are routed exclusively through
     `step(0)` / `request_reset()` -> `env.step(GameAction.RESET)`.
  4. IMMUTABLE FRAME COPIES: Every observation delivers freshly copied `list[np.ndarray]`
     arrays of shape `(64, 64)` and `dtype=np.int8` (values in `0..15`).
  5. HARD BUDGETS: Enforces `max_actions_per_game = 1500` and `max_wall_sec_per_game = 45.0`
     per episode.
"""

from __future__ import annotations

import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

# Configure matplotlib cache to a writable temp directory before importing arc_agi.
if "MPLCONFIGDIR" not in os.environ:
    _mpl_dir = Path(tempfile.gettempdir()) / "impuls_mpl_cache"
    _mpl_dir.mkdir(parents=True, exist_ok=True)
    os.environ["MPLCONFIGDIR"] = str(_mpl_dir)

import numpy as np

ACTION_RESET: int = 0
ACTION_MIN_GAME: int = 1
ACTION_MAX_GAME: int = 7
ACTION_CLICK: int = 6

DEFAULT_MAX_ACTIONS: int = 1500
DEFAULT_MAX_WALL_SEC: float = 45.0
FRAME_HEIGHT: int = 64
FRAME_WIDTH: int = 64


@dataclass(frozen=True)
class Arc3Observation:
    """Agent-visible observation snapshot (all frames are fresh int8 copies)."""

    frames: list[np.ndarray]
    available_actions: tuple[int, ...]
    state: str
    levels_completed: int
    win_levels: int
    actions_used: int
    actions_remaining: int
    wall_sec: float
    budget_exhausted: bool = False


@dataclass(frozen=True)
class Arc3EpisodeSummary:
    """Judge-side episode summary returned only after closing an episode."""

    episode_idx: int
    game_id: str
    actions_used: int
    resets_called: int
    game_overs: int
    levels_completed: int
    win_levels: int
    final_state: str
    rhae_score: float
    scorecard_runs_count: int
    scorecard_actions: int
    scorecard_resets: int
    level_actions: list[int]
    level_scores: list[float]
    level_baseline_actions: list[int]
    wall_sec: float
    terminated_by: str


@runtime_checkable
class SyntheticBackendProtocol(Protocol):
    """Protocol for deterministic synthetic Moore games tested through Arc3Broker."""

    game_id: str

    def initial_observation(self) -> tuple[list[np.ndarray], tuple[int, ...], str, int, int]: ...

    def step_action(
        self, action: int, *, x: int | None = None, y: int | None = None
    ) -> tuple[list[np.ndarray], tuple[int, ...], str, int, int]: ...

    def close_and_score(self) -> dict[str, Any]: ...


def compute_official_rhae_from_levels(
    level_actions: list[int],
    level_baseline_actions: list[int],
    levels_completed: int,
) -> tuple[float, list[float]]:
    """Compute official ARC-AGI-3 RHAE (0..100 scale) and per-level scores (capped at 115.0).

    Formula confirmed in RECON_07_ARC3 and S0.1 against offline arc-agi Scorecard:
      - For each completed level l (0-indexed, weight w_l = l + 1):
          level_scores[l] = 100.0 * min(1.15, (h_l / a_l) ** 2)
      - For uncompleted levels: level_scores[l] = 0.0
      - Overall game RHAE (0..100):
          sum((l + 1) * min(100.0, level_scores[l])) / sum(l + 1 for l in range(L))
    """
    n_levels = len(level_baseline_actions)
    if n_levels <= 0:
        return 0.0, []
    level_scores: list[float] = []
    weighted_sum = 0.0
    weight_total = 0.0
    for idx in range(n_levels):
        w = float(idx + 1)
        weight_total += w
        if idx < levels_completed:
            h_l = float(level_baseline_actions[idx])
            a_l = float(level_actions[idx]) if idx < len(level_actions) else 0.0
            if a_l > 0.0 and h_l > 0.0:
                raw_ratio_sq = (h_l / a_l) ** 2
                lvl_sc = min(115.0, 100.0 * raw_ratio_sq)
            else:
                lvl_sc = 0.0
        else:
            lvl_sc = 0.0
        level_scores.append(lvl_sc)
        weighted_sum += w * min(100.0, lvl_sc)
    game_score = weighted_sum / weight_total if weight_total > 0.0 else 0.0
    return game_score, level_scores


def _copy_frames_int8(raw_frames: Any) -> list[np.ndarray]:
    """Convert raw frame sequence into fresh `(64, 64)` int8 numpy copies."""
    if raw_frames is None or len(raw_frames) == 0:
        raise RuntimeError("Environment returned empty frame list")
    out: list[np.ndarray] = []
    for f in raw_frames:
        arr = np.asarray(f)
        if arr.ndim == 3 and arr.shape[0] == 1:
            arr = arr[0]
        if arr.shape != (FRAME_HEIGHT, FRAME_WIDTH):
            raise RuntimeError(f"Expected frame shape {(FRAME_HEIGHT, FRAME_WIDTH)}, got {arr.shape}")
        cp = np.array(arr, dtype=np.int8, copy=True)
        min_v = int(cp.min())
        max_v = int(cp.max())
        if min_v < 0 or max_v > 15:
            raise RuntimeError(f"Frame color values out of 0..15 range: [{min_v}, {max_v}]")
        out.append(cp)
    return out


def _normalize_state_str(raw_state: Any) -> str:
    if isinstance(raw_state, str):
        s = raw_state.upper()
        if "." in s:
            s = s.split(".")[-1]
        return s
    val = getattr(raw_state, "value", None)
    if isinstance(val, str):
        return val.upper()
    name = getattr(raw_state, "name", None)
    if isinstance(name, str):
        return name.upper()
    return str(raw_state).upper()


def _normalize_available_actions_ints(raw_actions: Any) -> tuple[int, ...]:
    out: list[int] = []
    if not raw_actions:
        return ()
    for item in raw_actions:
        val = int(getattr(item, "value", item))
        if ACTION_MIN_GAME <= val <= ACTION_MAX_GAME:
            out.append(val)
    return tuple(out)


class _PrivateEpisodeRecord:
    """Internal broker state kept strictly outside the agent-visible handle."""

    __slots__ = (
        "token",
        "episode_idx",
        "game_id",
        "backend_kind",
        "arcade",
        "card_id",
        "env",
        "action_map",
        "synth_backend",
        "max_actions",
        "max_wall_sec",
        "t_start",
        "actions_used",
        "resets_called",
        "game_overs",
        "last_frames",
        "last_avail",
        "last_state",
        "last_levels_completed",
        "win_levels",
        "closed",
        "terminated_by",
    )

    def __init__(
        self,
        *,
        token: int,
        episode_idx: int,
        game_id: str,
        backend_kind: str,
        max_actions: int,
        max_wall_sec: float,
        arcade: Any = None,
        card_id: str | None = None,
        env: Any = None,
        action_map: dict[int, Any] | None = None,
        synth_backend: SyntheticBackendProtocol | None = None,
        init_frames: list[np.ndarray],
        init_avail: tuple[int, ...],
        init_state: str,
        init_levels_completed: int,
        win_levels: int,
    ) -> None:
        self.token = token
        self.episode_idx = episode_idx
        self.game_id = game_id
        self.backend_kind = backend_kind
        self.arcade = arcade
        self.card_id = card_id
        self.env = env
        self.action_map = action_map or {}
        self.synth_backend = synth_backend
        self.max_actions = max_actions
        self.max_wall_sec = max_wall_sec
        self.t_start = time.perf_counter()
        self.actions_used = 0
        self.resets_called = 0
        self.game_overs = 0
        self.last_frames = init_frames
        self.last_avail = init_avail
        self.last_state = init_state
        self.last_levels_completed = init_levels_completed
        self.win_levels = win_levels
        self.closed = False
        self.terminated_by = "ACTIVE"


_PRIVATE_REGISTRY: dict[int, _PrivateEpisodeRecord] = {}
_NEXT_TOKEN: int = 100_000


def _allocate_token() -> int:
    global _NEXT_TOKEN
    _NEXT_TOKEN += 1
    return _NEXT_TOKEN


def _make_obs_from_record(rec: _PrivateEpisodeRecord, *, budget_exhausted: bool = False) -> Arc3Observation:
    elapsed = time.perf_counter() - rec.t_start
    return Arc3Observation(
        frames=[np.array(f, dtype=np.int8, copy=True) for f in rec.last_frames],
        available_actions=rec.last_avail,
        state=rec.last_state,
        levels_completed=rec.last_levels_completed,
        win_levels=rec.win_levels,
        actions_used=rec.actions_used,
        actions_remaining=max(0, rec.max_actions - rec.actions_used),
        wall_sec=elapsed,
        budget_exhausted=budget_exhausted,
    )


class Arc3EpisodeHandle:
    """Opaque agent-facing handle to one anonymized ARC-AGI-3 episode.

    Exposes NO reference to `env`, `Arcade`, `Scorecard`, `game_id`, or `h_{l,e}`.
    """

    __slots__ = ("_token", "_episode_idx", "_max_actions", "_max_wall_sec")

    def __init__(self, token: int, episode_idx: int, max_actions: int, max_wall_sec: float) -> None:
        object.__setattr__(self, "_token", int(token))
        object.__setattr__(self, "_episode_idx", int(episode_idx))
        object.__setattr__(self, "_max_actions", int(max_actions))
        object.__setattr__(self, "_max_wall_sec", float(max_wall_sec))

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("Arc3EpisodeHandle is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("Arc3EpisodeHandle is immutable")

    def __dir__(self) -> list[str]:
        return [
            "actions_remaining",
            "actions_used",
            "episode_idx",
            "is_closed",
            "max_actions",
            "max_wall_sec",
            "observe",
            "request_reset",
            "step",
            "wall_sec",
        ]

    def __repr__(self) -> str:
        rec = _PRIVATE_REGISTRY.get(self._token)
        used = rec.actions_used if rec is not None else -1
        return f"Arc3EpisodeHandle(episode_idx={self._episode_idx}, actions={used}/{self._max_actions})"

    @property
    def episode_idx(self) -> int:
        return self._episode_idx

    @property
    def max_actions(self) -> int:
        return self._max_actions

    @property
    def max_wall_sec(self) -> float:
        return self._max_wall_sec

    @property
    def actions_used(self) -> int:
        rec = _PRIVATE_REGISTRY.get(self._token)
        if rec is None:
            raise RuntimeError("Episode handle is closed")
        return rec.actions_used

    @property
    def actions_remaining(self) -> int:
        rec = _PRIVATE_REGISTRY.get(self._token)
        if rec is None:
            raise RuntimeError("Episode handle is closed")
        return max(0, rec.max_actions - rec.actions_used)

    @property
    def wall_sec(self) -> float:
        rec = _PRIVATE_REGISTRY.get(self._token)
        if rec is None:
            raise RuntimeError("Episode handle is closed")
        return time.perf_counter() - rec.t_start

    @property
    def is_closed(self) -> bool:
        rec = _PRIVATE_REGISTRY.get(self._token)
        return rec is None or rec.closed

    def reset(self) -> Any:
        """Explicitly blocked: env.reset() would spawn a second run with zero actions."""
        raise PermissionError(
            "env.reset() is strictly blocked by Arc3Broker (would break runs_count == 1). "
            "Use handle.request_reset() or handle.step(0) to execute GameAction.RESET."
        )

    def observe(self) -> Arc3Observation:
        rec = _PRIVATE_REGISTRY.get(self._token)
        if rec is None or rec.closed:
            raise RuntimeError("Cannot observe a closed episode handle")
        exhausted = rec.actions_used >= rec.max_actions or (time.perf_counter() - rec.t_start) >= rec.max_wall_sec
        return _make_obs_from_record(rec, budget_exhausted=exhausted)

    def request_reset(self) -> Arc3Observation:
        """Reset current level inside the same run via GameAction.RESET (charges +1 action)."""
        return self.step(ACTION_RESET)

    def step(self, action: int, *, x: int | None = None, y: int | None = None) -> Arc3Observation:
        """Execute one environment step (or GameAction.RESET for action == 0) within budget."""
        rec = _PRIVATE_REGISTRY.get(self._token)
        if rec is None or rec.closed:
            raise RuntimeError("Cannot step a closed episode handle")

        if rec.last_state == "WIN":
            rec.terminated_by = "WIN"
            return _make_obs_from_record(rec, budget_exhausted=False)

        elapsed = time.perf_counter() - rec.t_start
        if rec.actions_used >= rec.max_actions:
            rec.terminated_by = "ACTION_BUDGET"
            return _make_obs_from_record(rec, budget_exhausted=True)
        if elapsed >= rec.max_wall_sec:
            rec.terminated_by = "WALL_TIME"
            return _make_obs_from_record(rec, budget_exhausted=True)

        act_int = int(action)
        if act_int < ACTION_RESET or act_int > ACTION_MAX_GAME:
            raise ValueError(f"Invalid action integer {act_int}; expected 0..7")

        if act_int == ACTION_CLICK:
            if x is None or y is None:
                raise ValueError("ACTION6 requires integer coordinates x and y in 0..63")
            xi = int(x)
            yi = int(y)
            if not (0 <= xi < FRAME_WIDTH and 0 <= yi < FRAME_HEIGHT):
                raise ValueError(f"ACTION6 coordinates out of bounds: ({xi}, {yi})")
        else:
            xi = None
            yi = None

        if rec.backend_kind == "offline_arc3":
            game_action = rec.action_map[act_int]
            if act_int == ACTION_CLICK:
                raw_obs = rec.env.step(game_action, data={"x": xi, "y": yi})
            else:
                raw_obs = rec.env.step(game_action)
            if raw_obs is None:
                rec.terminated_by = "ENV_NONE"
                return _make_obs_from_record(rec, budget_exhausted=True)
            frames = _copy_frames_int8(raw_obs.frame)
            avail = _normalize_available_actions_ints(raw_obs.available_actions)
            state_str = _normalize_state_str(raw_obs.state)
            levels_completed = int(raw_obs.levels_completed)
            win_levels = int(raw_obs.win_levels)
        else:
            assert rec.synth_backend is not None
            raw_frames, avail, state_str, levels_completed, win_levels = rec.synth_backend.step_action(
                act_int, x=xi, y=yi
            )
            frames = _copy_frames_int8(raw_frames)
            state_str = _normalize_state_str(state_str)

        rec.actions_used += 1
        if act_int == ACTION_RESET:
            rec.resets_called += 1
        if state_str == "GAME_OVER":
            rec.game_overs += 1

        rec.last_frames = frames
        rec.last_avail = tuple(int(a) for a in avail if ACTION_MIN_GAME <= int(a) <= ACTION_MAX_GAME)
        rec.last_state = state_str
        rec.last_levels_completed = max(rec.last_levels_completed, int(levels_completed))
        rec.win_levels = int(win_levels)

        exhausted = False
        if rec.last_state == "WIN":
            rec.terminated_by = "WIN"
        elif rec.actions_used >= rec.max_actions:
            rec.terminated_by = "ACTION_BUDGET"
            exhausted = True
        elif (time.perf_counter() - rec.t_start) >= rec.max_wall_sec:
            rec.terminated_by = "WALL_TIME"
            exhausted = True

        return _make_obs_from_record(rec, budget_exhausted=exhausted)


class Arc3OfflineBroker:
    """Judge-controlled broker managing offline ARC-AGI-3 and synthetic episodes."""

    def __init__(
        self,
        *,
        environments_dir: str | Path | None = None,
        forbidden_game_ids: set[str] | frozenset[str] = frozenset(),
        max_actions_per_game: int = DEFAULT_MAX_ACTIONS,
        max_wall_sec_per_game: float = DEFAULT_MAX_WALL_SEC,
    ) -> None:
        self._environments_dir = Path(environments_dir) if environments_dir is not None else None
        self._forbidden_game_ids = frozenset(forbidden_game_ids)
        self._max_actions = int(max_actions_per_game)
        self._max_wall_sec = float(max_wall_sec_per_game)
        self._arcade: Any = None
        self._action_map: dict[int, Any] | None = None

    def _ensure_arcade(self) -> tuple[Any, dict[int, Any]]:
        if self._arcade is None:
            if self._environments_dir is None:
                raise RuntimeError("environments_dir is required for offline ARC-AGI-3 episodes")
            from arc_agi import Arcade, OperationMode
            from arcengine import GameAction

            self._arcade = Arcade(
                operation_mode=OperationMode.OFFLINE,
                environments_dir=str(self._environments_dir),
            )
            self._action_map = {int(a.value): a for a in GameAction}
        assert self._action_map is not None
        return self._arcade, self._action_map

    def list_offline_game_ids(self) -> list[str]:
        arcade, _ = self._ensure_arcade()
        return sorted({e.game_id for e in arcade.get_environments()})

    def open_offline_episode(
        self,
        game_id: str,
        *,
        episode_idx: int,
        seed: int,
        max_actions: int | None = None,
        max_wall_sec: float | None = None,
    ) -> Arc3EpisodeHandle:
        if game_id in self._forbidden_game_ids:
            raise PermissionError(f"Access to forbidden game_id={game_id!r} blocked by Arc3OfflineBroker")
        arcade, action_map = self._ensure_arcade()
        card_id = arcade.create_scorecard()
        env = arcade.make(game_id, seed=int(seed), scorecard_id=card_id, save_recording=False)
        if env is None:
            try:
                arcade.close_scorecard(card_id)
            except Exception:
                pass
            raise RuntimeError(f"Offline arcade.make({game_id!r}) returned None")

        obs0 = env.observation_space
        if obs0 is None:
            raise RuntimeError(
                f"env.observation_space was None after make({game_id!r}); refusing env.reset() to keep runs_count==1"
            )

        init_frames = _copy_frames_int8(obs0.frame)
        init_avail = _normalize_available_actions_ints(obs0.available_actions)
        init_state = _normalize_state_str(obs0.state)
        init_levels = int(obs0.levels_completed)
        win_levels = int(obs0.win_levels)

        tok = _allocate_token()
        m_act = self._max_actions if max_actions is None else int(max_actions)
        m_sec = self._max_wall_sec if max_wall_sec is None else float(max_wall_sec)
        rec = _PrivateEpisodeRecord(
            token=tok,
            episode_idx=int(episode_idx),
            game_id=game_id,
            backend_kind="offline_arc3",
            max_actions=m_act,
            max_wall_sec=m_sec,
            arcade=arcade,
            card_id=card_id,
            env=env,
            action_map=action_map,
            init_frames=init_frames,
            init_avail=init_avail,
            init_state=init_state,
            init_levels_completed=init_levels,
            win_levels=win_levels,
        )
        _PRIVATE_REGISTRY[tok] = rec
        return Arc3EpisodeHandle(tok, int(episode_idx), m_act, m_sec)

    def open_synthetic_episode(
        self,
        backend: SyntheticBackendProtocol,
        *,
        episode_idx: int = 0,
        max_actions: int | None = None,
        max_wall_sec: float | None = None,
    ) -> Arc3EpisodeHandle:
        raw_frames, avail, state_str, levels_completed, win_levels = backend.initial_observation()
        init_frames = _copy_frames_int8(raw_frames)
        init_avail = tuple(int(a) for a in avail if ACTION_MIN_GAME <= int(a) <= ACTION_MAX_GAME)
        tok = _allocate_token()
        m_act = self._max_actions if max_actions is None else int(max_actions)
        m_sec = self._max_wall_sec if max_wall_sec is None else float(max_wall_sec)
        rec = _PrivateEpisodeRecord(
            token=tok,
            episode_idx=int(episode_idx),
            game_id=backend.game_id,
            backend_kind="synthetic",
            max_actions=m_act,
            max_wall_sec=m_sec,
            synth_backend=backend,
            init_frames=init_frames,
            init_avail=init_avail,
            init_state=_normalize_state_str(state_str),
            init_levels_completed=int(levels_completed),
            win_levels=int(win_levels),
        )
        _PRIVATE_REGISTRY[tok] = rec
        return Arc3EpisodeHandle(tok, int(episode_idx), m_act, m_sec)

    def close_episode(self, handle: Arc3EpisodeHandle) -> Arc3EpisodeSummary:
        tok = object.__getattribute__(handle, "_token")
        rec = _PRIVATE_REGISTRY.pop(tok, None)
        if rec is None:
            raise RuntimeError("Episode handle already closed or unknown")
        rec.closed = True
        wall_sec = time.perf_counter() - rec.t_start
        if rec.terminated_by == "ACTIVE":
            rec.terminated_by = "WIN" if rec.last_state == "WIN" else "EARLY_STOP"

        if rec.backend_kind == "offline_arc3":
            sc_closed = rec.arcade.close_scorecard(rec.card_id)
            rhae_score = float(getattr(sc_closed, "score", 0.0) or 0.0)
            sc_runs_count = 0
            sc_actions = rec.actions_used
            sc_resets = rec.resets_called
            level_actions: list[int] = []
            level_scores: list[float] = []
            level_baselines: list[int] = []
            levels_completed = rec.last_levels_completed
            if sc_closed is not None and getattr(sc_closed, "environments", None):
                runs = sc_closed.environments[0].runs or []
                sc_runs_count = len(runs)
                if runs:
                    r_last = runs[-1]
                    if getattr(r_last, "actions", None) is not None:
                        sc_actions = int(r_last.actions)
                    if getattr(r_last, "resets", None) is not None:
                        sc_resets = int(r_last.resets)
                    if getattr(r_last, "levels_completed", None) is not None:
                        levels_completed = max(levels_completed, int(r_last.levels_completed))
                    level_actions = [int(x) for x in (getattr(r_last, "level_actions", None) or [])]
                    level_scores = [float(x) for x in (getattr(r_last, "level_scores", None) or [])]
                    level_baselines = [int(x) for x in (getattr(r_last, "level_baseline_actions", None) or [])]
            if sc_runs_count != 1:
                raise RuntimeError(
                    f"Single-run invariant violated for {rec.game_id}: scorecard_runs_count={sc_runs_count} != 1"
                )
        else:
            assert rec.synth_backend is not None
            info = rec.synth_backend.close_and_score()
            rhae_score = float(info["rhae_score"])
            sc_runs_count = int(info["scorecard_runs_count"])
            sc_actions = int(info["scorecard_actions"])
            sc_resets = int(info["scorecard_resets"])
            level_actions = [int(x) for x in info["level_actions"]]
            level_scores = [float(x) for x in info["level_scores"]]
            level_baselines = [int(x) for x in info["level_baseline_actions"]]
            levels_completed = max(rec.last_levels_completed, int(info["levels_completed"]))

        return Arc3EpisodeSummary(
            episode_idx=rec.episode_idx,
            game_id=rec.game_id,
            actions_used=rec.actions_used,
            resets_called=rec.resets_called,
            game_overs=rec.game_overs,
            levels_completed=levels_completed,
            win_levels=rec.win_levels,
            final_state=rec.last_state,
            rhae_score=rhae_score,
            scorecard_runs_count=sc_runs_count,
            scorecard_actions=sc_actions,
            scorecard_resets=sc_resets,
            level_actions=level_actions,
            level_scores=level_scores,
            level_baseline_actions=level_baselines,
            wall_sec=wall_sec,
            terminated_by=rec.terminated_by,
        )
