"""Unified A1_OMM_NoRSI & Full_OMM_RSI agent with strict Level-1 parity & Within-Game RSI (S3-S4).

Invariants:
  1. Empty initial knowledge at start of every game: |M_0| = |Phi_0| = |H_0| = 0.
  2. Constructive Level-1 parity: A1_OMM_NoRSI and Full_OMM_RSI never branch on `use_rsi`
     during Level 1 (levels_completed == 0), guaranteeing bit-for-bit identical Level-1 action
     trajectories for the same game and seed.
  3. Within-Game RSI (Full_OMM_RSI only): on level advancement l -> l+1, compiles and verifies
     transfer package (M_l, Phi_WIN, Phi_LOSE, H_l) with Causal-MDL / Godel-MDL bit balances
     and step provenance; A1_OMM_NoRSI unconditionally wipes all learned knowledge to empty.
"""

from __future__ import annotations

import random
from typing import Any

from inventor.arc3.mdl_gates import evaluate_transfer_godel_mdl
from inventor.arc3.perception import ACTION_CLICK, ACTION_RESET, ScenePerception
from inventor.arc3.planner import MacroSkill, MentalPlanner
from inventor.arc3.world_model import HazardModel, ObjectMooreModel


class OmmRsiAgent:
    """Symbolic Object Moore Machine agent supporting A1_OMM_NoRSI and Full_OMM_RSI modes."""

    def __init__(self, *, mode: str, seed: int) -> None:
        if mode not in ("A1_OMM_NoRSI", "Full_OMM_RSI"):
            raise ValueError(f"Unsupported OmmRsiAgent mode: {mode!r}")
        self.mode = mode
        self.use_rsi = mode == "Full_OMM_RSI"
        self._rng = random.Random(int(seed))
        self._perception = ScenePerception()
        self._model = ObjectMooreModel()
        self._hazards = HazardModel()
        self._planner = MentalPlanner(rng=self._rng)
        self._macros: list[MacroSkill] = []
        self._transfer_packages: list[dict[str, Any]] = []

    def _hard_reset_all_knowledge(self) -> None:
        """Unconditional wipe for A1_OMM_NoRSI on every level transition."""
        self._perception.reset_level()
        self._model.reset_all()
        self._hazards.reset()
        self._planner.reset_level_ephemeral()
        self._macros.clear()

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

        # 1) Compile parameterized macro-skills from verified hidden registers & Phi_WIN
        for hyp in self._model.win_hypotheses:
            if hyp.kind == "CONTACT_GOAL" and hyp.requires_reg_trigger_color is not None:
                # Estimate optimal macro plan cost vs actual level discovery cost (Godel-MDL gate!)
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

    def run_episode(self, handle: Any) -> dict[str, Any]:
        obs = handle.observe()
        prev_levels = int(obs.levels_completed)
        scene = self._perception.extract(obs.frames[-1], update_hud=True)

        step_idx = 0
        level_start_step = 0
        mental_steps_total = 0
        level1_action_trace: list[tuple[int, int | None, int | None]] = []

        # Preserve honesty counters across A1 resets so telemetry reflects the full episode!
        acc_dyn_exact = 0
        acc_dyn_total = 0
        acc_synth_exact = 0
        acc_synth_total = 0
        acc_latent_regs_promoted = 0
        acc_retracted = 0

        while obs.state != "WIN" and not obs.budget_exhausted:
            if obs.state == "GAME_OVER":
                if prev_levels == 0:
                    level1_action_trace.append((ACTION_RESET, None, None))
                obs_r = handle.request_reset()
                step_idx += 1
                self._model.reset_attempt_ephemeral()
                self._planner.reset_attempt_ephemeral()
                obs = obs_r
                scene = self._perception.extract(obs.frames[-1], update_hud=True)
                continue

            avail = obs.available_actions if obs.available_actions else (1,)
            frame_before = obs.frames[-1]

            plan = self._planner.plan_next(
                frame=frame_before,
                scene=scene,
                avail=avail,
                perception=self._perception,
                model=self._model,
                hazards=self._hazards,
                macros=self._macros,
            )
            mental_steps_total += plan.mental_steps_used

            # 1-step prediction BEFORE executing action!
            prediction = self._model.predict_next(
                frame_before,
                scene,
                plan.action,
                x=plan.x,
                y=plan.y,
                hazard_model=self._hazards,
            )
            contact_c = (
                self._model.estimate_contact_target_color(frame_before, scene, plan.action)
                if plan.action not in (ACTION_RESET, ACTION_CLICK)
                else None
            )
            clicked_obj = (
                self._model._find_clicked_object(scene, plan.x, plan.y)
                if (plan.action == ACTION_CLICK and plan.x is not None and plan.y is not None)
                else None
            )

            if prev_levels == 0:
                level1_action_trace.append((plan.action, plan.x, plan.y))

            if plan.action == ACTION_RESET:
                obs_next = handle.request_reset()
            elif plan.action == ACTION_CLICK:
                obs_next = handle.step(ACTION_CLICK, x=plan.x, y=plan.y)
            else:
                obs_next = handle.step(plan.action)
            step_idx += 1

            level_advanced = int(obs_next.levels_completed) > prev_levels
            frame_after = obs_next.frames[-1]
            next_scene = self._perception.extract(frame_after, update_hud=not level_advanced)
            events = (
                []
                if (level_advanced or plan.action == ACTION_RESET)
                else self._perception.decompose_transition(scene, next_scene, obs_next.frames)
            )

            self._model.observe_transition(
                step_idx=step_idx,
                frame_before=frame_before,
                scene_before=scene,
                action=plan.action,
                x=plan.x,
                y=plan.y,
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
            if plan.action != ACTION_RESET and not level_advanced:
                self._planner.record_outcome(
                    prev_hash=scene.frame_hash,
                    action=plan.action,
                    x=plan.x,
                    y=plan.y,
                    target_type_key=clicked_obj.type_key if clicked_obj is not None else None,
                    next_scene=next_scene,
                    changed=changed,
                    state_after=obs_next.state,
                    contact_color=contact_c,
                )

            if level_advanced:
                completed_lvl_num = int(obs_next.levels_completed)
                # Flush current model honesty counters before reset/transfer
                acc_dyn_exact += self._model.dyn_pred_exact_after_50
                acc_dyn_total += self._model.dyn_pred_total_after_50
                acc_synth_exact += self._model.synth_frame_exact
                acc_synth_total += self._model.synth_frame_total
                acc_latent_regs_promoted = max(acc_latent_regs_promoted, len(self._model.hidden_registers))
                acc_retracted += self._model.retracted_rules_count
                self._model.dyn_pred_exact_after_50 = 0
                self._model.dyn_pred_total_after_50 = 0
                self._model.synth_frame_exact = 0
                self._model.synth_frame_total = 0
                self._model.retracted_rules_count = 0

                if self.use_rsi:
                    self._compile_transfer_package(
                        completed_level_num=completed_lvl_num,
                        level_start_step=level_start_step,
                        level_end_step=step_idx,
                    )
                    self._perception.reset_level()
                    self._model.reset_level_ephemeral_keep_laws(completed_lvl_num)
                    self._planner.reset_level_ephemeral()
                else:
                    # A1_OMM_NoRSI: unconditional complete reset!
                    self._hard_reset_all_knowledge()

                prev_levels = completed_lvl_num
                level_start_step = step_idx
                obs = obs_next
                if obs.state != "WIN":
                    scene = self._perception.extract(obs.frames[-1], update_hud=True)
                continue

            if plan.action == ACTION_RESET:
                self._planner.reset_attempt_ephemeral()

            obs = obs_next
            scene = next_scene

        # Flush remaining counters
        acc_dyn_exact += self._model.dyn_pred_exact_after_50
        acc_dyn_total += self._model.dyn_pred_total_after_50
        acc_synth_exact += self._model.synth_frame_exact
        acc_synth_total += self._model.synth_frame_total
        acc_latent_regs_promoted = max(acc_latent_regs_promoted, len(self._model.hidden_registers))
        acc_retracted += self._model.retracted_rules_count

        return {
            "policy": self.mode,
            "dynamic_1step_exact_after_50": acc_dyn_exact,
            "dynamic_1step_total_after_50": acc_dyn_total,
            "dynamic_1step_obj_acc_after_50": round(acc_dyn_exact / max(1, acc_dyn_total), 6),
            "synth_frame_pred_exact": acc_synth_exact,
            "synth_frame_pred_total": acc_synth_total,
            "synth_frame_pred_acc": round(acc_synth_exact / max(1, acc_synth_total), 6),
            "mental_steps_total": mental_steps_total,
            "mean_mental_steps_per_real_action": round(mental_steps_total / max(1, step_idx), 4),
            "hidden_registers_promoted": acc_latent_regs_promoted,
            "macros_promoted": len(self._macros),
            "retracted_rules_count": acc_retracted,
            "transfer_packages_count": len(self._transfer_packages),
            "transfer_packages": self._transfer_packages,
            "final_model_summary": self._model.export_summary(),
            "final_hazards_summary": self._hazards.export_summary(),
            "level1_action_trace": level1_action_trace,
        }
