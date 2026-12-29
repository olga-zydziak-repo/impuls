"""Unified A1_OMM_NoRSI & Full_OMM_RSI agent with strict Level-1 parity, Within-Game RSI,
and an optional non-invasive in-memory X-Ray telemetry hook (`record_xray: bool = False`).

Invariants:
  1. Empty initial knowledge at start of every game: |M_0| = |Phi_0| = |H_0| = 0.
  2. Constructive Level-1 parity: A1_OMM_NoRSI and Full_OMM_RSI never branch on `use_rsi`
     during Level 1 (levels_completed == 0), guaranteeing bit-for-bit identical Level-1 action
     trajectories for the same game and seed.
  3. Zero observer disturbance: `record_xray=True` NEVER touches RNG or mutates agent state,
     guaranteeing bit-for-bit identical action trajectories vs `record_xray=False`.
"""

from __future__ import annotations

import random
from typing import Any

import numpy as np

from inventor.arc3.mdl_gates import evaluate_transfer_godel_mdl
from inventor.arc3.perception import ACTION_CLICK, ACTION_RESET, SceneFrame, ScenePerception
from inventor.arc3.planner import MacroSkill, MentalPlanner
from inventor.arc3.world_model import HazardModel, ObjectMooreModel, PredictedTransition


def _normalize_plan_category(raw_reason: str) -> str:
    if raw_reason == "RESET_AFTER_GAME_OVER":
        return "reset_after_game_over"
    if raw_reason == "MANUAL_HUMAN":
        return "manual_human"
    if "MACRO_" in raw_reason or "PREREQ_" in raw_reason:
        return "macro_H_l"
    if "WIN_" in raw_reason or "PHI_WIN" in raw_reason or "MENTAL_WIN" in raw_reason:
        return "pursue_phi_win"
    if "FALLBACK" in raw_reason or "ESCAPE" in raw_reason:
        return "fallback"
    return "explore_interaction"


class OmmRsiAgent:
    """Symbolic Object Moore Machine agent supporting A1_OMM_NoRSI and Full_OMM_RSI modes."""

    def __init__(self, *, mode: str, seed: int, record_xray: bool = False) -> None:
        if mode not in ("A1_OMM_NoRSI", "Full_OMM_RSI"):
            raise ValueError(f"Unsupported OmmRsiAgent mode: {mode!r}")
        self.mode = mode
        self.use_rsi = mode == "Full_OMM_RSI"
        self.record_xray = bool(record_xray)
        self._rng = random.Random(int(seed))
        self._perception = ScenePerception()
        self._model = ObjectMooreModel()
        self._hazards = HazardModel()
        self._planner = MentalPlanner(rng=self._rng)
        self._macros: list[MacroSkill] = []
        self._transfer_packages: list[dict[str, Any]] = []
        self.xray_frames: list[dict[str, Any]] = []

        # Live interactive session state (used by begin_episode / step_agent / step_manual)
        self._live_obs: Any = None
        self._live_scene: SceneFrame | None = None
        self._live_prev_levels: int = 0
        self._live_step_idx: int = 0
        self._live_level_start_step: int = 0
        self._live_mental_steps_total: int = 0
        self._live_l1_trace: list[tuple[int, int | None, int | None]] = []
        self._acc_dyn_exact: int = 0
        self._acc_dyn_total: int = 0
        self._acc_synth_exact: int = 0
        self._acc_synth_total: int = 0
        self._acc_latent_regs_promoted: int = 0
        self._acc_retracted: int = 0

    def _hard_reset_all_knowledge(self) -> None:
        """Unconditional wipe for A1_OMM_NoRSI on every level transition."""
        self._perception.reset_level()
        self._model.reset_all()
        self._hazards.reset()
        self._planner.reset_level_ephemeral()
        self._macros.clear()

    def _classify_object_roles(self, scene: SceneFrame) -> list[dict[str, Any]]:
        """Read-only classification of perceived objects for X-Ray visualization."""
        goal_colors = {h.target_color for h in self._model.win_hypotheses} | {m.goal_color for m in self._macros}
        trigger_colors = {r.trigger_color for r in self._model.hidden_registers}
        for m in self._macros:
            if m.trigger_color is not None:
                trigger_colors.add(m.trigger_color)
            trigger_colors.update(m.candidate_prereq_colors)

        out: list[dict[str, Any]] = []
        for o in scene.objects:
            if o.zone == "HUD":
                role = "hud"
            elif self._model.actor_color is not None and o.color == self._model.actor_color and o.zone == "PLAY":
                role = "actor"
            elif self._hazards.is_hazardous_contact(o.color) or self._hazards.is_hazardous_click(o.type_key):
                role = "hazard"
            elif o.color in self._model.pushable_colors and o.zone == "PLAY":
                role = "pushable"
            elif o.color in self._model.wall_colors or o.zone == "BORDER":
                role = "wall"
            elif o.color in goal_colors and o.zone == "PLAY":
                role = "goal"
            elif o.color in trigger_colors and o.zone == "PLAY":
                role = "trigger"
            elif (
                o.color in self._model.responsive_click_colors
                or (ACTION_CLICK, o.type_key) in self._model.rule_type
                or o.zone == "PLAY"
            ):
                role = "click_candidate" if o.color not in self._model.noop_click_colors else "static"
            else:
                role = "static"
            out.append(
                {
                    "bbox": [int(o.bbox[0]), int(o.bbox[1]), int(o.bbox[2]), int(o.bbox[3])],
                    "color": int(o.color),
                    "area": int(o.area),
                    "zone": o.zone,
                    "click_xy": [int(o.click_xy[0]), int(o.click_xy[1])],
                    "role": role,
                }
            )
        return out

    def _build_xray_snapshot(
        self,
        *,
        t: int,
        level_before: int,
        level_after: int,
        win_levels: int,
        state_before: str,
        state_after: str,
        action: int | None,
        x: int | None,
        y: int | None,
        plan_reason_raw: str,
        mental_steps: int,
        frame_before: np.ndarray,
        frame_after: np.ndarray,
        subframes: list[np.ndarray],
        scene_for_eyes: SceneFrame,
        prediction: PredictedTransition | None,
        level_advanced: bool,
    ) -> dict[str, Any]:
        """Construct one immutable X-Ray mind snapshot without altering agent state or RNG."""
        if action is None:
            pred_frame = frame_after.copy()
            error_mask = np.zeros_like(frame_after, dtype=np.bool_)
        else:
            pred_frame = self._model.render_xray_predicted_frame(
                frame_before, scene_for_eyes, action, x, y, prediction
            )
            error_mask = (pred_frame != frame_after) if not level_advanced else np.zeros_like(frame_after, dtype=np.bool_)

        changed_px = int(np.count_nonzero(frame_before != frame_after))
        err_px = int(np.count_nonzero(error_mask))
        is_noop = (action is not None) and (action != ACTION_RESET) and (changed_px == 0) and (state_after == "NOT_FINISHED") and (not level_advanced)

        noop_list = sorted(
            [str(k) for k, cnt in self._model.noop_actions.items() if cnt >= 2 and self._model.effective_actions.get(k, 0) == 0]
        )[:16]

        return {
            "t": int(t),
            "level_before": int(level_before),
            "level_after": int(level_after),
            "win_levels": int(win_levels),
            "state_before": state_before,
            "state_after": state_after,
            "level_advanced": bool(level_advanced),
            "game_over": state_after == "GAME_OVER",
            "is_noop": bool(is_noop),
            "action": int(action) if action is not None else -1,
            "x": int(x) if x is not None else None,
            "y": int(y) if y is not None else None,
            "plan_reason": _normalize_plan_category(plan_reason_raw) if action is not None else "init",
            "plan_reason_raw": plan_reason_raw,
            "mental_steps": int(mental_steps),
            "changed_pixels": changed_px,
            "error_pixels": err_px,
            "pred_confidence": round(float(prediction.confidence), 4) if prediction is not None else 0.0,
            "pred_rule_source": prediction.rule_source if prediction is not None else "INIT",
            "tile_stride": int(scene_for_eyes.tile_stride),
            "hud_digest": [int(v) for v in scene_for_eyes.hud_digest],
            "hud_mask": self._perception.hud.hud_mask.copy(),
            "objects": self._classify_object_roles(scene_for_eyes),
            "frame_before": frame_before.copy(),
            "frame_after": frame_after.copy(),
            "subframes": [sf.copy() for sf in subframes],
            "predicted_next_frame": pred_frame,
            "error_mask": error_mask,
            "M_t": self._model.export_summary(),
            "Phi_WIN": [
                {
                    "kind": h.kind,
                    "target_color": h.target_color,
                    "requires_trigger_color": h.requires_reg_trigger_color,
                    "candidate_prereq_colors": list(h.candidate_prereq_colors),
                    "confidence": h.confidence,
                }
                for h in self._model.win_hypotheses[:5]
            ],
            "Phi_LOSE": self._hazards.export_summary(),
            "hidden_registers": [
                {
                    "reg_id": r.reg_id,
                    "trigger": f"{r.trigger_kind}({r.trigger_color})",
                    "affected_ctx": str(r.affected_ctx),
                    "val": int(self._model.reg_values.get(r.reg_id, 0)),
                    "gain_bits": r.causal_mdl_gain_bits,
                }
                for r in self._model.hidden_registers
            ],
            "H_l": [
                {
                    "name": m.name,
                    "kind": m.kind,
                    "goal_color": m.goal_color,
                    "trigger_color": m.trigger_color,
                    "gain_bits": m.godel_mdl_gain_bits,
                }
                for m in self._macros
            ],
            "noop_actions": noop_list,
        }

    def _compile_transfer_package(
        self,
        *,
        completed_level_num: int,
        level_start_step: int,
        level_end_step: int,
    ) -> dict[str, Any]:
        """Compile verified (M_l, Phi_WIN, Phi_LOSE, H_l) transfer package at level completion."""
        level_ops = max(1, level_end_step - level_start_step)
        new_macros: list[MacroSkill] = []

        for hyp in self._model.win_hypotheses:
            if hyp.kind == "CONTACT_GOAL" and hyp.requires_reg_trigger_color is not None:
                est_planned_ops = max(4, level_ops // 3)
                g_eval = evaluate_transfer_godel_mdl(
                    [level_ops], [est_planned_ops], macro_mdl_bits=1.2, regressed_levels=0, min_paired_levels=1
                )
                if g_eval["promoted"]:
                    mac = MacroSkill(
                        name=f"TRIG({hyp.requires_reg_trigger_color})->GOAL({hyp.target_color})",
                        kind="TRIGGER_THEN_GOAL",
                        trigger_color=hyp.requires_reg_trigger_color,
                        goal_color=hyp.target_color,
                        candidate_prereq_colors=hyp.candidate_prereq_colors,
                        source_level=completed_level_num,
                        godel_mdl_gain_bits=float(g_eval["gain_bits"]),
                        provenance_steps=(level_start_step, level_end_step),
                    )
                    new_macros.append(mac)
            elif hyp.kind == "CONTACT_GOAL":
                est_planned_ops = max(4, level_ops // 3)
                g_eval = evaluate_transfer_godel_mdl(
                    [level_ops], [est_planned_ops], macro_mdl_bits=1.0, regressed_levels=0, min_paired_levels=1
                )
                if g_eval["promoted"]:
                    mac = MacroSkill(
                        name=f"NAV_GOAL({hyp.target_color})",
                        kind="NAV_TO_GOAL",
                        trigger_color=None,
                        goal_color=hyp.target_color,
                        candidate_prereq_colors=hyp.candidate_prereq_colors,
                        source_level=completed_level_num,
                        godel_mdl_gain_bits=float(g_eval["gain_bits"]),
                        provenance_steps=(level_start_step, level_end_step),
                    )
                    new_macros.append(mac)
            elif hyp.kind == "CLICK_TARGET":
                est_planned_ops = max(2, level_ops // 3)
                g_eval = evaluate_transfer_godel_mdl(
                    [level_ops], [est_planned_ops], macro_mdl_bits=1.0, regressed_levels=0, min_paired_levels=1
                )
                if g_eval["promoted"]:
                    mac = MacroSkill(
                        name=f"CLICK_GOAL({hyp.target_color})",
                        kind="CLICK_CLASS_GOAL",
                        trigger_color=None,
                        goal_color=hyp.target_color,
                        candidate_prereq_colors=(),
                        source_level=completed_level_num,
                        godel_mdl_gain_bits=float(g_eval["gain_bits"]),
                        provenance_steps=(level_start_step, level_end_step),
                    )
                    new_macros.append(mac)

        existing_names = {m.name for m in self._macros}
        for m in new_macros:
            if m.name not in existing_names:
                self._macros.append(m)
                existing_names.add(m.name)

        pkg = {
            "source_level": completed_level_num,
            "step_provenance": [level_start_step, level_end_step],
            "level_actions": level_ops,
            "M_l": self._model.export_summary(),
            "Phi_LOSE": self._hazards.export_summary(),
            "Phi_WIN": [
                {
                    "kind": h.kind,
                    "target_color": h.target_color,
                    "requires_trigger_color": h.requires_reg_trigger_color,
                    "confidence": h.confidence,
                }
                for h in self._model.win_hypotheses[:5]
            ],
            "H_l": [
                {
                    "name": m.name,
                    "kind": m.kind,
                    "trigger_color": m.trigger_color,
                    "goal_color": m.goal_color,
                    "godel_mdl_gain_bits": m.godel_mdl_gain_bits,
                    "provenance_steps": list(m.provenance_steps),
                }
                for m in self._macros
            ],
        }
        self._transfer_packages.append(pkg)
        return pkg

    def begin_episode(self, handle: Any) -> dict[str, Any] | None:
        """Initialize episode state (used by both run_episode and interactive --live mode)."""
        obs = handle.observe()
        self._live_obs = obs
        self._live_prev_levels = int(obs.levels_completed)
        self._live_scene = self._perception.extract(obs.frames[-1], update_hud=True)
        self._live_step_idx = 0
        self._live_level_start_step = 0
        self._live_mental_steps_total = 0
        self._live_l1_trace = []
        self._acc_dyn_exact = 0
        self._acc_dyn_total = 0
        self._acc_synth_exact = 0
        self._acc_synth_total = 0
        self._acc_latent_regs_promoted = 0
        self._acc_retracted = 0
        self.xray_frames = []

        if self.record_xray:
            snap0 = self._build_xray_snapshot(
                t=0,
                level_before=self._live_prev_levels,
                level_after=self._live_prev_levels,
                win_levels=int(obs.win_levels),
                state_before=obs.state,
                state_after=obs.state,
                action=None,
                x=None,
                y=None,
                plan_reason_raw="INIT",
                mental_steps=0,
                frame_before=obs.frames[-1],
                frame_after=obs.frames[-1],
                subframes=obs.frames,
                scene_for_eyes=self._live_scene,
                prediction=None,
                level_advanced=False,
            )
            self.xray_frames.append(snap0)
            return snap0
        return None

    def _apply_chosen_step(
        self,
        handle: Any,
        *,
        action: int,
        x: int | None,
        y: int | None,
        plan_reason_raw: str,
        mental_steps: int,
    ) -> dict[str, Any] | None:
        obs = self._live_obs
        scene = self._live_scene
        assert obs is not None and scene is not None
        frame_before = obs.frames[-1]
        state_before = obs.state
        prev_levels = self._live_prev_levels

        self._live_mental_steps_total += mental_steps

        if action == ACTION_RESET:
            if prev_levels == 0:
                self._live_l1_trace.append((ACTION_RESET, None, None))
            obs_next = handle.request_reset()
            self._live_step_idx += 1
            self._model.reset_attempt_ephemeral()
            self._planner.reset_attempt_ephemeral()
            next_scene = self._perception.extract(obs_next.frames[-1], update_hud=True)
            snap = None
            if self.record_xray:
                snap = self._build_xray_snapshot(
                    t=self._live_step_idx,
                    level_before=prev_levels,
                    level_after=int(obs_next.levels_completed),
                    win_levels=int(obs_next.win_levels),
                    state_before=state_before,
                    state_after=obs_next.state,
                    action=ACTION_RESET,
                    x=None,
                    y=None,
                    plan_reason_raw=plan_reason_raw,
                    mental_steps=mental_steps,
                    frame_before=frame_before,
                    frame_after=obs_next.frames[-1],
                    subframes=obs_next.frames,
                    scene_for_eyes=next_scene,
                    prediction=None,
                    level_advanced=False,
                )
                self.xray_frames.append(snap)
            self._live_obs = obs_next
            self._live_scene = next_scene
            return snap

        # 1-step prediction BEFORE executing action!
        prediction = self._model.predict_next(
            frame_before,
            scene,
            action,
            x=x,
            y=y,
            hazard_model=self._hazards,
        )
        contact_c = (
            self._model.estimate_contact_target_color(frame_before, scene, action)
            if action not in (ACTION_RESET, ACTION_CLICK)
            else None
        )
        clicked_obj = (
            self._model._find_clicked_object(scene, x, y)
            if (action == ACTION_CLICK and x is not None and y is not None)
            else None
        )

        if prev_levels == 0:
            self._live_l1_trace.append((action, x, y))

        if action == ACTION_CLICK:
            obs_next = handle.step(ACTION_CLICK, x=x, y=y)
        else:
            obs_next = handle.step(action)
        self._live_step_idx += 1

        level_advanced = int(obs_next.levels_completed) > prev_levels
        frame_after = obs_next.frames[-1]
        next_scene = self._perception.extract(frame_after, update_hud=not level_advanced)
        events = (
            []
            if level_advanced
            else self._perception.decompose_transition(scene, next_scene, obs_next.frames)
        )

        # Capture X-Ray snapshot BEFORE post-level reset so we see exact pre-reset model prediction!
        snap = None
        if self.record_xray:
            snap = self._build_xray_snapshot(
                t=self._live_step_idx,
                level_before=prev_levels,
                level_after=int(obs_next.levels_completed),
                win_levels=int(obs_next.win_levels),
                state_before=state_before,
                state_after=obs_next.state,
                action=action,
                x=x,
                y=y,
                plan_reason_raw=plan_reason_raw,
                mental_steps=mental_steps,
                frame_before=frame_before,
                frame_after=frame_after,
                subframes=obs_next.frames,
                scene_for_eyes=scene,
                prediction=prediction,
                level_advanced=level_advanced,
            )

        self._model.observe_transition(
            step_idx=self._live_step_idx,
            frame_before=frame_before,
            scene_before=scene,
            action=action,
            x=x,
            y=y,
            subframes=obs_next.frames,
            frame_after=frame_after,
            scene_after=next_scene,
            events=events,
            state_after=obs_next.state,
            level_advanced=level_advanced,
            prediction=prediction,
            hazard_model=self._hazards,
        )

        changed = (next_scene.frame_hash != scene.frame_hash) or (obs_next.state == "GAME_OVER") or level_advanced
        if not level_advanced:
            self._planner.record_outcome(
                prev_hash=scene.frame_hash,
                action=action,
                x=x,
                y=y,
                target_type_key=clicked_obj.type_key if clicked_obj is not None else None,
                next_scene=next_scene,
                changed=changed,
                state_after=obs_next.state,
                contact_color=contact_c,
            )

        if level_advanced:
            completed_lvl_num = int(obs_next.levels_completed)
            self._acc_dyn_exact += self._model.dyn_pred_exact_after_50
            self._acc_dyn_total += self._model.dyn_pred_total_after_50
            self._acc_synth_exact += self._model.synth_frame_exact
            self._acc_synth_total += self._model.synth_frame_total
            self._acc_latent_regs_promoted = max(self._acc_latent_regs_promoted, len(self._model.hidden_registers))
            self._acc_retracted += self._model.retracted_rules_count
            self._model.dyn_pred_exact_after_50 = 0
            self._model.dyn_pred_total_after_50 = 0
            self._model.synth_frame_exact = 0
            self._model.synth_frame_total = 0
            self._model.retracted_rules_count = 0

            if self.use_rsi:
                self._compile_transfer_package(
                    completed_level_num=completed_lvl_num,
                    level_start_step=self._live_level_start_step,
                    level_end_step=self._live_step_idx,
                )
                self._perception.reset_level()
                self._model.reset_level_ephemeral_keep_laws(completed_lvl_num)
                self._planner.reset_level_ephemeral()
            else:
                self._hard_reset_all_knowledge()

            self._live_prev_levels = completed_lvl_num
            self._live_level_start_step = self._live_step_idx
            self._live_obs = obs_next
            if obs_next.state != "WIN":
                self._live_scene = self._perception.extract(obs_next.frames[-1], update_hud=True)
            else:
                self._live_scene = next_scene
            if snap is not None:
                # Attach updated post-win Phi_WIN / H_l snapshot for inspector clarity
                snap["Phi_WIN"] = [
                    {
                        "kind": h.kind,
                        "target_color": h.target_color,
                        "requires_trigger_color": h.requires_reg_trigger_color,
                        "candidate_prereq_colors": list(h.candidate_prereq_colors),
                        "confidence": h.confidence,
                    }
                    for h in self._model.win_hypotheses[:5]
                ]
                snap["H_l"] = [
                    {
                        "name": m.name,
                        "kind": m.kind,
                        "goal_color": m.goal_color,
                        "trigger_color": m.trigger_color,
                        "gain_bits": m.godel_mdl_gain_bits,
                    }
                    for m in self._macros
                ]
                self.xray_frames.append(snap)
            return snap

        if snap is not None:
            # Refresh inspector summaries after observe_transition (without touching predicted_next_frame!)
            snap["M_t"] = self._model.export_summary()
            snap["Phi_LOSE"] = self._hazards.export_summary()
            self.xray_frames.append(snap)

        self._live_obs = obs_next
        self._live_scene = next_scene
        return snap

    def step_agent(self, handle: Any) -> dict[str, Any] | None:
        """Execute a single agent decision step (used by run_episode and --live agent mode)."""
        obs = self._live_obs
        scene = self._live_scene
        assert obs is not None and scene is not None
        if obs.state == "WIN" or obs.budget_exhausted:
            return None
        if obs.state == "GAME_OVER":
            return self._apply_chosen_step(
                handle,
                action=ACTION_RESET,
                x=None,
                y=None,
                plan_reason_raw="RESET_AFTER_GAME_OVER",
                mental_steps=0,
            )
        avail = obs.available_actions if obs.available_actions else (1,)
        plan = self._planner.plan_next(
            frame=obs.frames[-1],
            scene=scene,
            avail=avail,
            perception=self._perception,
            model=self._model,
            hazards=self._hazards,
            macros=self._macros,
        )
        return self._apply_chosen_step(
            handle,
            action=plan.action,
            x=plan.x,
            y=plan.y,
            plan_reason_raw=plan.reason,
            mental_steps=plan.mental_steps_used,
        )

    def step_manual(
        self, handle: Any, *, action: int, x: int | None = None, y: int | None = None
    ) -> dict[str, Any] | None:
        """Execute a human-selected action while letting OMM perceive & predict it live."""
        obs = self._live_obs
        assert obs is not None
        if obs.state == "WIN" or obs.budget_exhausted:
            return None
        return self._apply_chosen_step(
            handle,
            action=int(action),
            x=int(x) if x is not None else None,
            y=int(y) if y is not None else None,
            plan_reason_raw="MANUAL_HUMAN",
            mental_steps=0,
        )

    def finalize_diagnostics(self) -> dict[str, Any]:
        acc_dyn_exact = self._acc_dyn_exact + self._model.dyn_pred_exact_after_50
        acc_dyn_total = self._acc_dyn_total + self._model.dyn_pred_total_after_50
        acc_synth_exact = self._acc_synth_exact + self._model.synth_frame_exact
        acc_synth_total = self._acc_synth_total + self._model.synth_frame_total
        acc_latent_regs = max(self._acc_latent_regs_promoted, len(self._model.hidden_registers))
        acc_retracted = self._acc_retracted + self._model.retracted_rules_count

        return {
            "policy": self.mode,
            "dynamic_1step_exact_after_50": acc_dyn_exact,
            "dynamic_1step_total_after_50": acc_dyn_total,
            "dynamic_1step_obj_acc_after_50": round(acc_dyn_exact / max(1, acc_dyn_total), 6),
            "synth_frame_pred_exact": acc_synth_exact,
            "synth_frame_pred_total": acc_synth_total,
            "synth_frame_pred_acc": round(acc_synth_exact / max(1, acc_synth_total), 6),
            "mental_steps_total": self._live_mental_steps_total,
            "mean_mental_steps_per_real_action": round(
                self._live_mental_steps_total / max(1, self._live_step_idx), 4
            ),
            "hidden_registers_promoted": acc_latent_regs,
            "macros_promoted": len(self._macros),
            "retracted_rules_count": acc_retracted,
            "transfer_packages_count": len(self._transfer_packages),
            "transfer_packages": self._transfer_packages,
            "final_model_summary": self._model.export_summary(),
            "final_hazards_summary": self._hazards.export_summary(),
            "level1_action_trace": list(self._live_l1_trace),
        }

    def run_episode(self, handle: Any) -> dict[str, Any]:
        self.begin_episode(handle)
        while self._live_obs is not None and self._live_obs.state != "WIN" and not self._live_obs.budget_exhausted:
            self.step_agent(handle)
        return self.finalize_diagnostics()
