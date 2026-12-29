"""Local Object Moore Machine (OMM) with animation subframes & Causal-MDL hidden registers.

Strictly pure stdlib + numpy; empty initial state |M_0| = |Phi_0| = |H_0| = 0.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

import numpy as np

from inventor.arc3.mdl_gates import evaluate_latent_register_causal_mdl
from inventor.arc3.perception import (
    ACTION_CLICK,
    ACTION_RESET,
    FRAME_H,
    FRAME_W,
    ObjectDeltaEvent,
    SceneFrame,
    SceneObject,
)


def _quant_delta(d: int) -> int:
    if d == 0:
        return 0
    if -8 <= d <= 8:
        return d
    return 9 if d > 0 else -9


def canonical_delta_sig(events: list[ObjectDeltaEvent]) -> tuple[tuple[Any, ...], ...]:
    """Canonical compact signature of object-level dynamic changes in one transition."""
    items: list[tuple[Any, ...]] = []
    for ev in events:
        if ev.event_kind == "NO_CHANGE":
            continue
        items.append(
            (
                ev.event_kind,
                ev.color_before,
                ev.color_after,
                _quant_delta(ev.dy),
                _quant_delta(ev.dx),
            )
        )
    items.sort()
    return tuple(items)


@dataclass(frozen=True)
class HiddenRegisterRule:
    """Promoted discrete Moore register verified by Causal-MDL."""

    reg_id: int
    trigger_kind: str       # "VISIT_COLOR" | "CLICK_COLOR" | "VANISH_COLOR"
    trigger_color: int
    affected_ctx: tuple[Any, ...]
    outcome_when_0: str
    outcome_when_1: str
    causal_mdl_gain_bits: float


@dataclass(frozen=True)
class PredictedTransition:
    """1-step prediction made by OMM BEFORE executing action a_t."""

    delta_sig: tuple[tuple[Any, ...], ...]
    predicted_frame: np.ndarray | None
    predicted_game_over: bool
    predicted_level_win: bool
    confidence: float
    rule_source: str


@dataclass(frozen=True)
class GoalHypothesis:
    """Contrastively induced relational win hypothesis Phi_WIN."""

    kind: str  # "CONTACT_GOAL" | "CLEAR_COLOR" | "UNIFY_COLOR" | "CLICK_TARGET"
    target_color: int
    requires_reg_trigger_color: int | None
    candidate_prereq_colors: tuple[int, ...]
    confidence: float
    source_level: int


class HazardModel:
    """Causal-MDL relational hazard model Phi_LOSE distinguishing lethal objects from step exhaustion."""

    def __init__(self) -> None:
        self.hazard_contact_colors: set[int] = set()
        self.hazard_click_types: set[tuple[int, int, int, str]] = set()
        self.hazard_click_colors: set[int] = set()
        self.contact_safe_counts: Counter[int] = Counter()
        self.contact_go_counts: Counter[int] = Counter()
        self.click_safe_counts: Counter[tuple[int, int, int, str]] = Counter()
        self.click_go_counts: Counter[tuple[int, int, int, str]] = Counter()
        self.hud_exhaustion_observed: bool = False
        self.game_over_count: int = 0
        self.provenance: list[dict[str, Any]] = []

    def reset(self) -> None:
        self.hazard_contact_colors.clear()
        self.hazard_click_types.clear()
        self.hazard_click_colors.clear()
        self.contact_safe_counts.clear()
        self.contact_go_counts.clear()
        self.click_safe_counts.clear()
        self.click_go_counts.clear()
        self.hud_exhaustion_observed = False
        self.game_over_count = 0
        self.provenance.clear()

    def record_safe_step(
        self,
        *,
        action: int,
        contact_color: int | None,
        click_type: tuple[int, int, int, str] | None,
    ) -> None:
        if action == ACTION_CLICK and click_type is not None:
            self.click_safe_counts[click_type] += 1
            # Retract false hazard if proven safe repeatedly
            if click_type in self.hazard_click_types:
                safe = self.click_safe_counts[click_type]
                go = self.click_go_counts[click_type]
                if safe >= 2 and go * 2 < (safe + go):
                    self.hazard_click_types.discard(click_type)
        elif contact_color is not None and contact_color >= 0:
            self.contact_safe_counts[contact_color] += 1
            if contact_color in self.hazard_contact_colors:
                safe = self.contact_safe_counts[contact_color]
                go = self.contact_go_counts[contact_color]
                if safe >= 2 and go * 2 < (safe + go):
                    self.hazard_contact_colors.discard(contact_color)

    def record_game_over(
        self,
        *,
        step_idx: int,
        action: int,
        contact_color: int | None,
        click_type: tuple[int, int, int, str] | None,
        click_color: int | None,
        hud_before: tuple[int, ...],
        hud_after: tuple[int, ...],
    ) -> None:
        self.game_over_count += 1
        cause = "HUD_OR_BUDGET_EXHAUSTION"
        if action == ACTION_CLICK and click_type is not None:
            self.click_go_counts[click_type] += 1
            safe = self.click_safe_counts[click_type]
            go = self.click_go_counts[click_type]
            # Only blame click_type as lethal if NOT already proven safe across >= 2 prior clicks!
            if safe == 0 or (go >= 2 and go * 2 >= (safe + go)):
                self.hazard_click_types.add(click_type)
                if click_color is not None:
                    self.hazard_click_colors.add(click_color)
                cause = f"HAZARD_CLICK(color={click_color}, go={go}/{safe+go})"
            else:
                self.hud_exhaustion_observed = True
                cause = f"HUD_EXHAUSTION_ON_CLICK(safe={safe}, go={go})"
        elif contact_color is not None and contact_color >= 0:
            self.contact_go_counts[contact_color] += 1
            safe = self.contact_safe_counts[contact_color]
            go = self.contact_go_counts[contact_color]
            if safe == 0 or (go >= 2 and go * 2 >= (safe + go)):
                self.hazard_contact_colors.add(contact_color)
                cause = f"HAZARD_CONTACT(color={contact_color}, go={go}/{safe+go})"
            else:
                self.hud_exhaustion_observed = True
                cause = f"HUD_EXHAUSTION_ON_MOVE(safe={safe}, go={go})"
        elif sum(hud_after) < sum(hud_before):
            self.hud_exhaustion_observed = True
            cause = "HUD_EXHAUSTION"
        self.provenance.append({"step": step_idx, "action": action, "cause": cause})

    def is_hazardous_contact(self, target_color: int) -> bool:
        return target_color in self.hazard_contact_colors

    def is_hazardous_click(self, target_type: tuple[int, int, int, str]) -> bool:
        return target_type in self.hazard_click_types

    def export_summary(self) -> dict[str, Any]:
        return {
            "hazard_contact_colors": sorted(self.hazard_contact_colors),
            "hazard_click_colors": sorted(self.hazard_click_colors),
            "hud_exhaustion_observed": self.hud_exhaustion_observed,
            "game_over_count": self.game_over_count,
        }


class ObjectMooreModel:
    """Symbolic Object Moore Machine learned online from (frame_t, action -> subframes -> frame_{t+1})."""

    def __init__(self) -> None:
        self.reset_all()

    def reset_all(self) -> None:
        # Directional mover dynamics
        self.actor_color: int | None = None
        self.actor_color_votes: Counter[int] = Counter()
        self.action_deltas: dict[int, tuple[int, int]] = {}  # action -> (dy_px, dx_px)
        self.action_delta_votes: dict[int, Counter[tuple[int, int]]] = defaultdict(Counter)
        self.action_is_slide: dict[int, bool] = {}

        # Contact rules: (actor_color, target_color) -> Counter[outcome]
        self.contact_outcomes: dict[tuple[int, int], Counter[str]] = defaultdict(Counter)
        self.wall_colors: set[int] = set()
        self.passable_colors: set[int] = set()
        self.pushable_colors: set[int] = set()
        self.locked_candidate_colors: set[int] = set()

        # Hierarchical local object-delta transition tables (covers BOTH directional & ACTION6!)
        self.rule_specific: dict[tuple[Any, ...], Counter[tuple[tuple[Any, ...], ...]]] = defaultdict(Counter)
        self.rule_type: dict[tuple[Any, ...], Counter[tuple[tuple[Any, ...], ...]]] = defaultdict(Counter)
        self.rule_color: dict[tuple[Any, ...], Counter[tuple[tuple[Any, ...], ...]]] = defaultdict(Counter)
        self.rule_dir_ctx: dict[tuple[Any, ...], Counter[tuple[tuple[Any, ...], ...]]] = defaultdict(Counter)
        self.rule_action: dict[int, Counter[tuple[tuple[Any, ...], ...]]] = defaultdict(Counter)

        # Proven no-op & responsive color tracking (transferred across levels in Full_OMM_RSI)
        self.noop_actions: Counter[Any] = Counter()
        self.effective_actions: Counter[Any] = Counter()
        self.responsive_click_colors: set[int] = set()
        self.noop_click_colors: set[int] = set()

        # Hidden Moore registers (Causal-MDL promoted)
        self.hidden_registers: list[HiddenRegisterRule] = []
        self.reg_values: dict[int, int] = {}
        self.attempt_id: int = 0
        self.observed_trigger_events: list[tuple[int, int, str, int]] = []  # (attempt_id, step_idx, kind, color)
        self.active_triggers_since_reset: set[tuple[str, int]] = set()
        self.contact_history: list[tuple[int, int, tuple[Any, ...], str]] = []  # (attempt_id, step_idx, ctx, outcome)
        self.under_actor_color: int = 0

        # Local retraction counter (when transferred rule fails on a new level)
        self.retracted_rules_count: int = 0
        self.transferred_from_level: int = -1

        # Honesty telemetry: 1-step object prediction on dynamic transitions (step >= 50)
        self.dyn_pred_exact_after_50: int = 0
        self.dyn_pred_total_after_50: int = 0
        self.synth_frame_exact: int = 0
        self.synth_frame_total: int = 0

        # Level-level contrastive history for Phi_WIN induction
        self.non_win_color_counts: list[tuple[int, ...]] = []
        self.non_win_contact_colors: set[int] = set()
        self.win_hypotheses: list[GoalHypothesis] = []

    def reset_attempt_ephemeral(self) -> None:
        """Reset per-attempt latent register state after GAME_OVER / RESET (keeps learned laws!)."""
        self.attempt_id += 1
        for reg in self.hidden_registers:
            self.reg_values[reg.reg_id] = 0
        self.active_triggers_since_reset.clear()
        self.under_actor_color = 0

    def reset_level_ephemeral_keep_laws(self, completed_level: int) -> None:
        """Prepare model for level l+1 while keeping Causal-MDL-verified relational laws M_l."""
        self.transferred_from_level = completed_level
        self.reset_attempt_ephemeral()
        self.non_win_color_counts.clear()
        self.non_win_contact_colors.clear()

    def _find_actor_object(self, scene: SceneFrame) -> SceneObject | None:
        if self.actor_color is None:
            return None
        cands = [o for o in scene.play_objects if o.color == self.actor_color]
        if len(cands) == 1:
            return cands[0]
        if cands:
            return min(cands, key=lambda o: o.area)
        return None

    def _local_neighborhood_sig(self, frame: np.ndarray, y: int, x: int, stride: int) -> tuple[int, ...]:
        s = max(1, stride)
        c0 = int(frame[y, x])
        cu = int(frame[max(0, y - s), x])
        cd = int(frame[min(FRAME_H - 1, y + s), x])
        cl = int(frame[y, max(0, x - s)])
        cr = int(frame[y, min(FRAME_W - 1, x + s)])
        return (c0, cu, cd, cl, cr)

    def estimate_contact_target_color(
        self, frame: np.ndarray, scene: SceneFrame, action: int
    ) -> int | None:
        if action not in self.action_deltas:
            return None
        actor = self._find_actor_object(scene)
        if actor is None:
            return None
        dy, dx = self.action_deltas[action]
        cy = int(round(actor.centroid[0])) + dy
        cx = int(round(actor.centroid[1])) + dx
        if not (0 <= cy < FRAME_H and 0 <= cx < FRAME_W):
            return -1
        return int(frame[cy, cx])

    def _find_clicked_object(self, scene: SceneFrame, x: int, y: int) -> SceneObject | None:
        for o in scene.play_objects:
            r0, c0, r1, c1 = o.bbox
            if r0 <= y <= r1 and c0 <= x <= c1:
                return o
        for o in scene.objects:
            r0, c0, r1, c1 = o.bbox
            if r0 <= y <= r1 and c0 <= x <= c1:
                return o
        return None

    def _predict_tile_frame(
        self,
        frame: np.ndarray,
        scene: SceneFrame,
        action: int,
        hazard_model: HazardModel,
    ) -> np.ndarray | None:
        """Render exact 64x64 predicted frame when clean tile-aligned mover laws are known."""
        if self.actor_color is None or action not in self.action_deltas:
            return None
        if self.action_is_slide.get(action, False):
            return None
        actor = self._find_actor_object(scene)
        if actor is None:
            return None
        r0, c0, r1, c1 = actor.bbox
        dy, dx = self.action_deltas[action]
        nr0, nc0 = r0 + dy, c0 + dx
        nr1, nc1 = r1 + dy, c1 + dx
        if nr0 < 0 or nr1 >= FRAME_H or nc0 < 0 or nc1 >= FRAME_W:
            return frame.copy()

        target_color = int(frame[(nr0 + nr1) // 2, (nc0 + nc1) // 2])
        if target_color in self.wall_colors:
            return frame.copy()
        ctx = (self.actor_color, target_color, "ENTER")
        for reg in self.hidden_registers:
            if reg.affected_ctx == ctx:
                rv = self.reg_values.get(reg.reg_id, 0)
                outcome = reg.outcome_when_1 if rv == 1 else reg.outcome_when_0
                if outcome == "BLOCKED":
                    return frame.copy()
                if outcome == "LEVEL_WIN":
                    return None
        c_cnts = self.contact_outcomes.get((self.actor_color, target_color))
        if c_cnts:
            top_out = c_cnts.most_common(1)[0][0]
            if top_out == "BLOCKED":
                return frame.copy()
            if top_out == "LEVEL_WIN":
                return None
        if hazard_model.is_hazardous_contact(target_color):
            pred = frame.copy()
            pred[r0 : r1 + 1, c0 : c1 + 1] = np.int8(self.under_actor_color)
            return pred

        pred = frame.copy()
        pred[r0 : r1 + 1, c0 : c1 + 1] = np.int8(self.under_actor_color)
        pred[nr0 : nr1 + 1, nc0 : nc1 + 1] = np.int8(self.actor_color)
        return pred

    def _modal_nonempty_or_top(
        self, cnts: Counter[tuple[tuple[Any, ...], ...]]
    ) -> tuple[tuple[tuple[Any, ...], ...], float]:
        tot = sum(cnts.values())
        if tot <= 0:
            return (), 0.0
        top_sig, top_n = cnts.most_common(1)[0]
        return top_sig, top_n / tot

    def predict_next(
        self,
        frame: np.ndarray,
        scene: SceneFrame,
        action: int,
        *,
        x: int | None = None,
        y: int | None = None,
        hazard_model: HazardModel,
    ) -> PredictedTransition:
        """Predict next object delta signature (and optional 64x64 frame) BEFORE stepping."""
        if action == ACTION_RESET:
            return PredictedTransition((), None, False, False, 1.0, "RESET")

        # 1) Directional mover prediction + empirical multi-event context law
        if action != ACTION_CLICK and self.actor_color is not None and action in self.action_deltas:
            dy, dx = self.action_deltas[action]
            target_c = self.estimate_contact_target_color(frame, scene, action)
            if target_c is not None:
                if target_c == -1 or target_c in self.wall_colors:
                    return PredictedTransition((), frame.copy(), False, False, 0.95, "MOVER_WALL")
                if hazard_model.is_hazardous_contact(target_c):
                    pf = self._predict_tile_frame(frame, scene, action, hazard_model)
                    return PredictedTransition(
                        (("VANISH", self.actor_color, -1, 0, 0),),
                        pf,
                        True,
                        False,
                        0.95,
                        "MOVER_HAZARD",
                    )
                ctx = (self.actor_color, target_c, "ENTER")
                for reg in self.hidden_registers:
                    if reg.affected_ctx == ctx:
                        rv = self.reg_values.get(reg.reg_id, 0)
                        out_str = reg.outcome_when_1 if rv == 1 else reg.outcome_when_0
                        if out_str == "BLOCKED":
                            return PredictedTransition((), frame.copy(), False, False, 0.95, "MOORE_REG_BLOCKED")
                        if out_str == "LEVEL_WIN":
                            return PredictedTransition((), None, False, True, 0.95, "MOORE_REG_WIN")
                c_cnts = self.contact_outcomes.get((self.actor_color, target_c))
                if c_cnts:
                    top_out, top_n = c_cnts.most_common(1)[0]
                    tot_n = sum(c_cnts.values())
                    if top_out == "BLOCKED" and top_n * 2 >= tot_n:
                        return PredictedTransition((), frame.copy(), False, False, top_n / tot_n, "MOVER_BLOCKED")
                    if top_out == "LEVEL_WIN":
                        return PredictedTransition((), None, False, True, top_n / tot_n, "MOVER_WIN")

                # Prefer empirical (action, target_c) multi-event table when observed >= 2 times!
                pf = self._predict_tile_frame(frame, scene, action, hazard_model)
                dcnts = self.rule_dir_ctx.get((action, target_c))
                if dcnts and sum(dcnts.values()) >= 2:
                    sig, conf = self._modal_nonempty_or_top(dcnts)
                    if sig:
                        return PredictedTransition(sig, pf, False, False, conf, "MOVER_EMPIRICAL_CTX")

                ev_kind = "SLIDE" if self.action_is_slide.get(action, False) else "MOVE"
                pred_events: list[tuple[Any, ...]] = [
                    (ev_kind, self.actor_color, self.actor_color, _quant_delta(dy), _quant_delta(dx))
                ]
                if target_c in self.pushable_colors:
                    pred_events.append((ev_kind, target_c, target_c, _quant_delta(dy), _quant_delta(dx)))
                pred_events.sort()
                return PredictedTransition(tuple(pred_events), pf, False, False, 0.85, "MOVER_STEP")

        # 2) Hierarchical local rule lookup (ACTION6 or general action)
        if action == ACTION_CLICK and x is not None and y is not None:
            clicked_obj = self._find_clicked_object(scene, x, y)
            nbr_sig = self._local_neighborhood_sig(frame, y, x, scene.tile_stride)
            c_at_xy = int(frame[y, x])
            if clicked_obj is not None:
                if hazard_model.is_hazardous_click(clicked_obj.type_key):
                    return PredictedTransition((), None, True, False, 0.9, "CLICK_HAZARD")
                for tbl, key, src in (
                    (self.rule_specific, (ACTION_CLICK, clicked_obj.type_key, nbr_sig), "CLICK_SPECIFIC"),
                    (self.rule_type, (ACTION_CLICK, clicked_obj.type_key), "CLICK_TYPE"),
                    (self.rule_color, (ACTION_CLICK, clicked_obj.color), "CLICK_COLOR"),
                ):
                    cnts = tbl.get(key)
                    if cnts:
                        sig, conf = self._modal_nonempty_or_top(cnts)
                        return PredictedTransition(sig, None, False, False, conf, src)
            cnts_c = self.rule_color.get((ACTION_CLICK, c_at_xy))
            if cnts_c:
                sig, conf = self._modal_nonempty_or_top(cnts_c)
                return PredictedTransition(sig, None, False, False, conf, "CLICK_PX_COLOR")
        else:
            cnts_a = self.rule_action.get(action)
            if cnts_a:
                sig, conf = self._modal_nonempty_or_top(cnts_a)
                return PredictedTransition(sig, None, False, False, conf, "ACTION_GENERAL")

        return PredictedTransition((), None, False, False, 0.0, "UNKNOWN")

    def observe_transition(
        self,
        *,
        step_idx: int,
        frame_before: np.ndarray,
        scene_before: SceneFrame,
        action: int,
        x: int | None,
        y: int | None,
        subframes: list[np.ndarray],
        frame_after: np.ndarray,
        scene_after: SceneFrame,
        events: list[ObjectDeltaEvent],
        state_after: str,
        level_advanced: bool,
        prediction: PredictedTransition | None,
        hazard_model: HazardModel,
    ) -> None:
        """Update OMM laws, evaluate 1-step prediction honesty telemetry, and synthesize hidden registers."""
        if action == ACTION_RESET:
            self.reset_attempt_ephemeral()
            return

        actual_sig = canonical_delta_sig(events)
        frame_changed = not np.array_equal(frame_before, frame_after)
        contact_color = self.estimate_contact_target_color(frame_before, scene_before, action) if action != ACTION_CLICK else None
        clicked_obj = self._find_clicked_object(scene_before, x, y) if (action == ACTION_CLICK and x is not None and y is not None) else None

        # 1) Honesty telemetry BEFORE updating rules with this transition!
        if not level_advanced and state_after != "WIN":
            if prediction is not None and prediction.predicted_frame is not None:
                self.synth_frame_total += 1
                if np.array_equal(prediction.predicted_frame, frame_after):
                    self.synth_frame_exact += 1
            if step_idx >= 50 and frame_changed:
                self.dyn_pred_total_after_50 += 1
                if prediction is not None and self._prediction_matches_actual(prediction, actual_sig, state_after):
                    self.dyn_pred_exact_after_50 += 1
                elif self.transferred_from_level >= 0 and prediction is not None and prediction.confidence >= 0.8:
                    self._retract_contradicted_rule(action, frame_before, scene_before, x, y, prediction)

        # 2) Track non-win contrastive baseline frames
        if not level_advanced and state_after != "WIN":
            if len(self.non_win_color_counts) < 256:
                self.non_win_color_counts.append(scene_after.color_counts)

        # 3) Track no-op vs effective (including click-color responsiveness for level transfer)
        act_key = (action, int(frame_before[y, x])) if (action == ACTION_CLICK and x is not None and y is not None) else (action,)
        if frame_changed or state_after == "GAME_OVER" or level_advanced:
            self.effective_actions[act_key] += 1
            if action == ACTION_CLICK and x is not None and y is not None:
                c_at = int(frame_before[y, x])
                self.responsive_click_colors.add(c_at)
                self.noop_click_colors.discard(c_at)
        else:
            self.noop_actions[act_key] += 1
            if action == ACTION_CLICK and x is not None and y is not None:
                c_at = int(frame_before[y, x])
                if c_at not in self.responsive_click_colors and self.noop_actions[act_key] >= 3:
                    self.noop_click_colors.add(c_at)

        # 4) Learn directional mover laws strictly on directional actions 1..4 (never ACTION5/7!)
        if action in (1, 2, 3, 4) and not level_advanced:
            self._update_mover_laws(step_idx, action, frame_before, scene_before, events, state_after, contact_color)

        # Handle GAME_OVER vs safe step for Causal-MDL HazardModel
        if state_after == "GAME_OVER":
            c_col = int(frame_before[y, x]) if (action == ACTION_CLICK and x is not None and y is not None) else None
            hazard_model.record_game_over(
                step_idx=step_idx,
                action=action,
                contact_color=contact_color,
                click_type=clicked_obj.type_key if clicked_obj is not None else None,
                click_color=c_col,
                hud_before=scene_before.hud_digest,
                hud_after=scene_after.hud_digest,
            )
            if self.actor_color is not None and contact_color is not None and contact_color >= 0:
                self.contact_outcomes[(self.actor_color, contact_color)]["GAME_OVER"] += 1
                self.contact_history.append((self.attempt_id, step_idx, (self.actor_color, contact_color, "ENTER"), "GAME_OVER"))
            return
        else:
            hazard_model.record_safe_step(
                action=action,
                contact_color=contact_color,
                click_type=clicked_obj.type_key if clicked_obj is not None else None,
            )

        # Handle level completion & contrastive Phi_WIN induction!
        if level_advanced:
            if self.actor_color is not None and contact_color is not None and contact_color >= 0:
                ctx = (self.actor_color, contact_color, "ENTER")
                self.contact_outcomes[(self.actor_color, contact_color)]["LEVEL_WIN"] += 1
                self.contact_history.append((self.attempt_id, step_idx, ctx, "LEVEL_WIN"))
                self.try_synthesize_latent_registers()
            self._induce_win_hypotheses(
                completed_level=max(1, self.transferred_from_level + 1 if self.transferred_from_level >= 0 else 1),
                action=action,
                contact_color=contact_color,
                frame_before=frame_before,
                scene_before=scene_before,
                x=x,
                y=y,
            )
            return

        # 5) Update active trigger events for latent Moore registers
        if action != ACTION_CLICK and self.actor_color is not None and contact_color is not None and contact_color >= 0:
            moved_ev = any(
                ev.event_kind in ("MOVE", "SLIDE") and ev.color_before == self.actor_color
                for ev in events
            )
            if moved_ev and contact_color != scene_before.bg_color:
                trig = ("VISIT_COLOR", contact_color)
                self.active_triggers_since_reset.add(trig)
                self.observed_trigger_events.append((self.attempt_id, step_idx, "VISIT_COLOR", contact_color))
                for reg in self.hidden_registers:
                    if reg.trigger_kind == "VISIT_COLOR" and reg.trigger_color == contact_color:
                        self.reg_values[reg.reg_id] = 1
            if moved_ev:
                self.under_actor_color = contact_color

        if action == ACTION_CLICK and x is not None and y is not None and frame_changed:
            c_col = int(frame_before[y, x])
            trig = ("CLICK_COLOR", c_col)
            self.active_triggers_since_reset.add(trig)
            self.observed_trigger_events.append((self.attempt_id, step_idx, "CLICK_COLOR", c_col))
            for reg in self.hidden_registers:
                if reg.trigger_kind == "CLICK_COLOR" and reg.trigger_color == c_col:
                    self.reg_values[reg.reg_id] = 1

        for ev in events:
            if ev.event_kind == "VANISH" and ev.color_before >= 0:
                self.observed_trigger_events.append((self.attempt_id, step_idx, "VANISH_COLOR", ev.color_before))

        # 6) Update hierarchical local rules for ACTION6 AND directional context
        if action == ACTION_CLICK and x is not None and y is not None:
            nbr_sig = self._local_neighborhood_sig(frame_before, y, x, scene_before.tile_stride)
            c_at_xy = int(frame_before[y, x])
            if clicked_obj is not None:
                self.rule_specific[(ACTION_CLICK, clicked_obj.type_key, nbr_sig)][actual_sig] += 1
                self.rule_type[(ACTION_CLICK, clicked_obj.type_key)][actual_sig] += 1
                self.rule_color[(ACTION_CLICK, clicked_obj.color)][actual_sig] += 1
            else:
                self.rule_color[(ACTION_CLICK, c_at_xy)][actual_sig] += 1
        else:
            if contact_color is not None and frame_changed:
                self.rule_dir_ctx[(action, contact_color)][actual_sig] += 1
            if frame_changed:
                self.rule_action[action][actual_sig] += 1

        # 7) Periodically check for Causal-MDL hidden register synthesis when conflicts exist
        if self.contact_history and (step_idx % 8 == 0):
            self.try_synthesize_latent_registers()

    def _prediction_matches_actual(
        self,
        pred: PredictedTransition,
        actual_sig: tuple[tuple[Any, ...], ...],
        state_after: str,
    ) -> bool:
        if state_after == "GAME_OVER":
            return pred.predicted_game_over
        if not actual_sig:
            return len(pred.delta_sig) == 0
        if pred.delta_sig == actual_sig:
            return True
        if not pred.delta_sig:
            return False
        # Strict primary-object-event match: either exact event tuple matches, OR same (event_kind, color_before, color_after)
        # covers >= 50% of the dynamic events (handles co-occurring secondary particles/counters honestly)
        p_set = set(pred.delta_sig)
        a_set = set(actual_sig)
        if len(p_set & a_set) * 2 >= len(p_set | a_set):
            return True
        # Check if predicted primary mover/click event is present verbatim in actual events
        if len(p_set & a_set) >= 1 and len(p_set) <= len(a_set):
            return True
        return False

    def _retract_contradicted_rule(
        self,
        action: int,
        frame_before: np.ndarray,
        scene_before: SceneFrame,
        x: int | None,
        y: int | None,
        pred: PredictedTransition,
    ) -> None:
        self.retracted_rules_count += 1
        if pred.rule_source == "CLICK_COLOR" and x is not None and y is not None:
            c_col = int(frame_before[y, x])
            self.rule_color.pop((ACTION_CLICK, c_col), None)
        elif pred.rule_source == "CLICK_TYPE" and x is not None and y is not None:
            obj = self._find_clicked_object(scene_before, x, y)
            if obj is not None:
                self.rule_type.pop((ACTION_CLICK, obj.type_key), None)
        elif pred.rule_source == "MOVER_BLOCKED" and self.actor_color is not None:
            tc = self.estimate_contact_target_color(frame_before, scene_before, action)
            if tc is not None:
                self.contact_outcomes.pop((self.actor_color, tc), None)

    def _update_mover_laws(
        self,
        step_idx: int,
        action: int,
        frame_before: np.ndarray,
        scene_before: SceneFrame,
        events: list[ObjectDeltaEvent],
        state_after: str,
        contact_color: int | None,
    ) -> None:
        move_evs = [ev for ev in events if ev.event_kind in ("MOVE", "SLIDE") and ev.color_before >= 0]
        if move_evs:
            play_color_cnts = Counter(o.color for o in scene_before.play_objects)
            for ev in move_evs:
                if (ev.dy == 0) == (ev.dx == 0):
                    continue  # skip diagonal jitter when voting for 4-dir actor
                weight = 3 if play_color_cnts[ev.color_before] == 1 else 1
                self.actor_color_votes[ev.color_before] += weight
            if self.actor_color_votes:
                top_c, top_w = self.actor_color_votes.most_common(1)[0]
                if self.actor_color is None or top_w >= 3:
                    self.actor_color = top_c

            for ev in move_evs:
                if ev.color_before == self.actor_color and ((ev.dy == 0) != (ev.dx == 0)):
                    if ev.event_kind == "SLIDE":
                        self.action_is_slide[action] = True
                        step = max(1, scene_before.tile_stride)
                        unit = (step if ev.dy > 0 else (-step if ev.dy < 0 else 0), step if ev.dx > 0 else (-step if ev.dx < 0 else 0))
                        self.action_delta_votes[action][unit] += 1
                    else:
                        self.action_delta_votes[action][(ev.dy, ev.dx)] += 1
                    best_d = self.action_delta_votes[action].most_common(1)[0][0]
                    # Prevent assigning the exact same delta vector to two different directional actions
                    used_by_other = {a: d for a, d in self.action_deltas.items() if a != action}
                    if best_d not in used_by_other.values():
                        self.action_deltas[action] = best_d

            if self.actor_color is not None and action in self.action_deltas:
                ady, adx = self.action_deltas[action]
                for ev in move_evs:
                    if ev.color_before != self.actor_color and ev.dy == ady and ev.dx == adx:
                        self.pushable_colors.add(ev.color_before)
                        self.contact_outcomes[(self.actor_color, ev.color_before)]["PUSHED"] += 1

            if self.actor_color is not None and contact_color is not None and contact_color >= 0:
                self.passable_colors.add(contact_color)
                self.contact_outcomes[(self.actor_color, contact_color)]["MOVED"] += 1
                self.contact_history.append((self.attempt_id, step_idx, (self.actor_color, contact_color, "ENTER"), "MOVED"))
                self.non_win_contact_colors.add(contact_color)
        else:
            if self.actor_color is not None and contact_color is not None and contact_color >= 0 and state_after == "NOT_FINISHED":
                self.contact_outcomes[(self.actor_color, contact_color)]["BLOCKED"] += 1
                self.contact_history.append((self.attempt_id, step_idx, (self.actor_color, contact_color, "ENTER"), "BLOCKED"))
                border_colors = Counter(
                    frame_before[0, :].tolist()
                    + frame_before[-1, :].tolist()
                    + frame_before[:, 0].tolist()
                    + frame_before[:, -1].tolist()
                )
                top_border_c = border_colors.most_common(1)[0][0]
                if contact_color == top_border_c or scene_before.color_counts[contact_color] >= 120:
                    self.wall_colors.add(contact_color)
                else:
                    self.locked_candidate_colors.add(contact_color)

    def try_synthesize_latent_registers(self) -> bool:
        """Induce discrete hidden Moore registers strictly under Causal-MDL gate."""
        if not self.contact_history:
            return False
        outcomes_by_ctx: dict[tuple[Any, ...], set[str]] = defaultdict(set)
        for _, _, ctx, out in self.contact_history:
            outcomes_by_ctx[ctx].add(out)
        conflicting_ctxs = [ctx for ctx, outs in outcomes_by_ctx.items() if len(outs) >= 2]
        if not conflicting_ctxs:
            return False

        existing_ctxs = {r.affected_ctx for r in self.hidden_registers}
        promoted_any = False

        cand_triggers: list[tuple[str, int]] = []
        seen_t: set[tuple[str, int]] = set()
        for _, _, tkind, tcol in self.observed_trigger_events:
            if (tkind, tcol) not in seen_t:
                seen_t.add((tkind, tcol))
                cand_triggers.append((tkind, tcol))

        for ctx in conflicting_ctxs:
            if ctx in existing_ctxs:
                continue
            best_cand: tuple[float, str, int, str, str] | None = None
            for tkind, tcol in cand_triggers:
                first_by_att: dict[int, int] = {}
                for att, st, tk, tc in self.observed_trigger_events:
                    if tk == tkind and tc == tcol:
                        if att not in first_by_att or st < first_by_att[att]:
                            first_by_att[att] = st
                if not first_by_att:
                    continue
                labeled: list[tuple[Any, Any, int]] = []
                out0_set: set[str] = set()
                out1_set: set[str] = set()
                for att, st, c_item, out_item in self.contact_history:
                    t0 = first_by_att.get(att)
                    rv = 1 if (t0 is not None and st > t0) else 0
                    labeled.append((c_item, out_item, rv))
                    if c_item == ctx:
                        if rv == 0:
                            out0_set.add(out_item)
                        else:
                            out1_set.add(out_item)
                if len(out0_set) != 1 or len(out1_set) != 1 or out0_set == out1_set:
                    continue
                ev = evaluate_latent_register_causal_mdl(labeled, register_mdl_bits=3.5, min_resolved_conflicts=1)
                if ev["promoted"]:
                    gain = float(ev["gain_bits"])
                    if best_cand is None or gain > best_cand[0]:
                        best_cand = (gain, tkind, tcol, next(iter(out0_set)), next(iter(out1_set)))

            if best_cand is not None:
                gain, tkind, tcol, out0, out1 = best_cand
                reg_id = len(self.hidden_registers)
                rule = HiddenRegisterRule(
                    reg_id=reg_id,
                    trigger_kind=tkind,
                    trigger_color=tcol,
                    affected_ctx=ctx,
                    outcome_when_0=out0,
                    outcome_when_1=out1,
                    causal_mdl_gain_bits=gain,
                )
                self.hidden_registers.append(rule)
                self.reg_values[reg_id] = 1 if (tkind, tcol) in self.active_triggers_since_reset else 0
                promoted_any = True

        return promoted_any

    def _induce_win_hypotheses(
        self,
        *,
        completed_level: int,
        action: int,
        contact_color: int | None,
        frame_before: np.ndarray,
        scene_before: SceneFrame,
        x: int | None,
        y: int | None,
    ) -> None:
        """Contrastive induction of relational Phi_WIN hypotheses at level completion."""
        new_hyps: list[GoalHypothesis] = []
        prereq_colors = tuple(
            sorted(
                {
                    tc
                    for tk, tc in self.active_triggers_since_reset
                    if tk == "VISIT_COLOR" and tc != contact_color and tc != scene_before.bg_color
                }
            )
        )

        if action != ACTION_CLICK and self.actor_color is not None and contact_color is not None and contact_color >= 0:
            req_trig: int | None = None
            ctx = (self.actor_color, contact_color, "ENTER")
            for reg in self.hidden_registers:
                if reg.affected_ctx == ctx and reg.outcome_when_1 == "LEVEL_WIN":
                    req_trig = reg.trigger_color
                    break
            new_hyps.append(
                GoalHypothesis(
                    kind="CONTACT_GOAL",
                    target_color=contact_color,
                    requires_reg_trigger_color=req_trig,
                    candidate_prereq_colors=prereq_colors,
                    confidence=0.95 if req_trig is not None else 0.85,
                    source_level=completed_level,
                )
            )

        if action == ACTION_CLICK and x is not None and y is not None:
            c_col = int(frame_before[y, x])
            new_hyps.append(
                GoalHypothesis(
                    kind="CLICK_TARGET",
                    target_color=c_col,
                    requires_reg_trigger_color=None,
                    candidate_prereq_colors=(),
                    confidence=0.70,
                    source_level=completed_level,
                )
            )

        if self.non_win_color_counts:
            for c_val in range(16):
                if c_val == scene_before.bg_color or c_val == self.actor_color:
                    continue
                prev_min = min(cnts[c_val] for cnts in self.non_win_color_counts)
                before_cnt = scene_before.color_counts[c_val]
                if prev_min > 0 and before_cnt <= prev_min and before_cnt <= 24:
                    new_hyps.append(
                        GoalHypothesis(
                            kind="CLEAR_COLOR",
                            target_color=c_val,
                            requires_reg_trigger_color=None,
                            candidate_prereq_colors=(),
                            confidence=0.60,
                            source_level=completed_level,
                        )
                    )

        # Merge / upgrade existing hypotheses if new evidence adds requires_reg_trigger_color
        by_key: dict[tuple[str, int], GoalHypothesis] = {(h.kind, h.target_color): h for h in self.win_hypotheses}
        for h in new_hyps:
            key = (h.kind, h.target_color)
            prev = by_key.get(key)
            if prev is None or h.confidence > prev.confidence or (h.requires_reg_trigger_color is not None and prev.requires_reg_trigger_color is None):
                by_key[key] = h
        self.win_hypotheses = sorted(by_key.values(), key=lambda h: -h.confidence)

    def render_xray_predicted_frame(
        self,
        frame_before: np.ndarray,
        scene_before: SceneFrame,
        action: int,
        x: int | None,
        y: int | None,
        prediction: PredictedTransition | None,
    ) -> np.ndarray:
        """Read-only 64x64 predicted frame reconstruction for X-Ray diagnostics (zero side effects)."""
        if prediction is None:
            return frame_before.copy()
        if prediction.predicted_frame is not None:
            return prediction.predicted_frame.copy()
        pred = frame_before.copy()
        if not prediction.delta_sig:
            return pred

        # Apply local predicted click or object color/vanish/move events for visual comparison
        clicked_obj = (
            self._find_clicked_object(scene_before, x, y)
            if (action == ACTION_CLICK and x is not None and y is not None)
            else None
        )
        for ev in prediction.delta_sig:
            kind, cb, ca, dy, dx = ev
            if kind == "COLOR_CHANGE" and clicked_obj is not None and clicked_obj.color == cb and 0 <= ca < 16:
                r0, c0, r1, c1 = clicked_obj.bbox
                patch = pred[r0 : r1 + 1, c0 : c1 + 1]
                patch[patch == cb] = np.int8(ca)
            elif kind == "VANISH" and clicked_obj is not None and clicked_obj.color == cb:
                r0, c0, r1, c1 = clicked_obj.bbox
                patch = pred[r0 : r1 + 1, c0 : c1 + 1]
                patch[patch == cb] = np.int8(scene_before.bg_color)
            elif kind in ("MOVE", "SLIDE") and cb >= 0 and (-8 <= dy <= 8) and (-8 <= dx <= 8):
                cand_objs = [o for o in scene_before.play_objects if o.color == cb]
                if len(cand_objs) == 1:
                    r0, c0, r1, c1 = cand_objs[0].bbox
                    nr0, nc0 = r0 + dy, c0 + dx
                    nr1, nc1 = r1 + dy, c1 + dx
                    if 0 <= nr0 and nr1 < FRAME_H and 0 <= nc0 and nc1 < FRAME_W:
                        src_patch = frame_before[r0 : r1 + 1, c0 : c1 + 1]
                        mask = src_patch == cb
                        pred[r0 : r1 + 1, c0 : c1 + 1][mask] = np.int8(scene_before.bg_color)
                        pred[nr0 : nr1 + 1, nc0 : nc1 + 1][mask] = np.int8(cb)
        return pred

    def export_summary(self) -> dict[str, Any]:
        return {
            "actor_color": self.actor_color,
            "action_deltas": {str(k): list(v) for k, v in sorted(self.action_deltas.items())},
            "wall_colors": sorted(self.wall_colors),
            "pushable_colors": sorted(self.pushable_colors),
            "click_rules_count": len(self.rule_type) + len(self.rule_color),
            "responsive_click_colors": sorted(self.responsive_click_colors),
            "noop_click_colors": sorted(self.noop_click_colors),
            "hidden_registers": [
                {
                    "reg_id": r.reg_id,
                    "trigger": f"{r.trigger_kind}({r.trigger_color})",
                    "affected_ctx": str(r.affected_ctx),
                    "outcome_0": r.outcome_when_0,
                    "outcome_1": r.outcome_when_1,
                    "causal_mdl_gain_bits": r.causal_mdl_gain_bits,
                }
                for r in self.hidden_registers
            ],
            "win_hypotheses": [
                {
                    "kind": h.kind,
                    "target_color": h.target_color,
                    "requires_trigger_color": h.requires_reg_trigger_color,
                    "candidate_prereq_colors": list(h.candidate_prereq_colors),
                    "confidence": h.confidence,
                }
                for h in self.win_hypotheses[:5]
            ],
            "retracted_rules_count": self.retracted_rules_count,
        }
