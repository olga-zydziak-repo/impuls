"""Unit tests for NOGA_07_ARC3_OMM S1..S5 method package (inventor/arc3/).

Verifies:
  1. Zero AST/isolation guard violations across inventor/arc3/ and all 3 frozen manifests intact.
  2. Exact numerical parity of inventor/arc3/mdl_gates.py with frozen judges/judge_07_arc3.py.
  3. ScenePerception tile-stride detection, HUD tracking, and ACTION6 target reduction.
  4. Real A1_OMM_NoRSI vs Full_OMM_RSI on frozen SynthMoore3LevelGame:
     - Level-1 action trajectory bit-for-bit identical,
     - Full_OMM_RSI frame accuracy >= 95.0%,
     - Full_OMM_RSI uses >= 2.0x fewer actions on Levels 2-3 than A1_OMM_NoRSI,
     - runs_count == 1 and non-empty transfer package with provenance.
  5. Saved DEV_ARC3 artifacts (seeds 71, 72) and dry check_confirm_preconditions_07 gate.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import numpy as np

from inventor.arc3.agent import OmmRsiAgent
from inventor.arc3.mdl_gates import (
    evaluate_latent_register_causal_mdl as arc3_causal_mdl,
    evaluate_transfer_godel_mdl as arc3_godel_mdl,
)
from inventor.arc3.perception import ScenePerception, detect_tile_stride
from judges.arc3_broker import Arc3OfflineBroker
from judges.arc3_synth_moore import SynthMoore3LevelGame
from judges.judge_07_arc3 import (
    BUDGET_ACTIONS_07,
    EXAM_VAULT_DIR,
    MAX_WALL_SEC_07,
    check_confirm_preconditions_07,
    evaluate_hidden_register_causal_mdl as judge_causal_mdl,
    evaluate_transfer_godel_mdl as judge_godel_mdl,
    verify_arc3_07_splits_and_isolation,
    verify_full_arc3_07_manifest,
)
from tests.test_arc3_07_guards import scan_arc3_package

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestS1Noga07Arc3OmmRsi(unittest.TestCase):
    """Comprehensive S1..S5 verification suite for inventor/arc3/."""

    def test_01_ast_guards_all_three_manifests_and_exam_isolation_clean(self) -> None:
        ast_res = scan_arc3_package()
        self.assertTrue(ast_res["ok"], f"AST violations in inventor/arc3/: {ast_res['violations']}")
        self.assertFalse(ast_res["s0_clean_absent"])
        self.assertGreaterEqual(ast_res["files_scanned"], 6)

        man_res = verify_full_arc3_07_manifest()
        self.assertTrue(man_res["ok"], f"Manifest errors: {man_res['errors']}")
        self.assertTrue(man_res["prior_manifest_ok"])
        self.assertTrue(man_res["hoops06_manifest_ok"])

        iso_res = verify_arc3_07_splits_and_isolation(allow_exam_vault=False)
        self.assertTrue(iso_res["ok"], f"Isolation errors: {iso_res['errors']}")
        self.assertFalse(EXAM_VAULT_DIR.exists())
        self.assertEqual(iso_res["exam_arc3_runs_executed"], 0)

    def test_02_mdl_gates_exact_parity_with_frozen_judge(self) -> None:
        # Clean Moore conflict resolved by reg_val
        clean_trans = [
            (("gate", "ENTER"), "BLOCKED", 0),
            (("gate", "ENTER"), "BLOCKED", 0),
            (("gate", "ENTER"), "BLOCKED", 0),
            (("gate", "ENTER"), "BLOCKED", 0),
            (("gate", "ENTER"), "LEVEL_WIN", 1),
            (("floor", "ENTER"), "MOVED", 0),
            (("floor", "ENTER"), "MOVED", 1),
        ]
        self.assertEqual(arc3_causal_mdl(clean_trans), judge_causal_mdl(clean_trans))
        self.assertTrue(arc3_causal_mdl(clean_trans)["promoted"])

        # Contradicted transition must be rejected identically
        bad_trans = clean_trans + [(("gate", "ENTER"), "BLOCKED", 1)]
        self.assertEqual(arc3_causal_mdl(bad_trans), judge_causal_mdl(bad_trans))
        self.assertFalse(arc3_causal_mdl(bad_trans)["promoted"])

        # Godel-MDL transfer gate parity (positive & regression)
        self.assertEqual(
            arc3_godel_mdl([30, 35], [12, 14], min_paired_levels=2),
            judge_godel_mdl([30, 35], [12, 14], min_paired_levels=2),
        )
        self.assertTrue(arc3_godel_mdl([30, 35], [12, 14], min_paired_levels=2)["promoted"])
        self.assertEqual(
            arc3_godel_mdl([30, 35], [12, 40], min_paired_levels=2),
            judge_godel_mdl([30, 35], [12, 40], min_paired_levels=2),
        )
        self.assertFalse(arc3_godel_mdl([30, 35], [12, 40], min_paired_levels=2)["promoted"])

    def test_03_perception_tile_stride_objects_and_action6_reduction(self) -> None:
        g = np.zeros((64, 64), dtype=np.int8)
        g[8:12, 8:12] = 2
        g[20:24, 20:24] = 3
        g[20:24, 32:36] = 3
        g[40:44, 40:44] = 5
        self.assertEqual(detect_tile_stride(g), 4)

        perc = ScenePerception()
        scene = perc.extract(g, update_hud=True)
        self.assertEqual(scene.bg_color, 0)
        self.assertEqual(scene.tile_stride, 4)
        self.assertEqual(len(scene.play_objects), 4)

        targets = perc.extract_action6_targets(scene, max_targets=16)
        self.assertEqual(len(targets), 4)
        # Every target click coordinate must lie strictly inside a non-background object
        for t in targets:
            self.assertNotEqual(int(g[t.y, t.x]), 0)

    def test_04_real_agent_passes_synth_moore_5a_with_level1_parity_and_2x_speedup(self) -> None:
        broker = Arc3OfflineBroker(max_actions_per_game=BUDGET_ACTIONS_07, max_wall_sec_per_game=MAX_WALL_SEC_07)

        h_a1 = broker.open_synthetic_episode(SynthMoore3LevelGame("synth-test-a1"), episode_idx=0)
        diag_a1 = OmmRsiAgent(mode="A1_OMM_NoRSI", seed=71).run_episode(h_a1)
        sum_a1 = broker.close_episode(h_a1)

        h_full = broker.open_synthetic_episode(SynthMoore3LevelGame("synth-test-full"), episode_idx=1)
        diag_full = OmmRsiAgent(mode="Full_OMM_RSI", seed=71).run_episode(h_full)
        sum_full = broker.close_episode(h_full)

        # Level-1 constructive parity
        self.assertEqual(diag_a1["level1_action_trace"], diag_full["level1_action_trace"])
        self.assertEqual(sum_a1.scorecard_runs_count, 1)
        self.assertEqual(sum_full.scorecard_runs_count, 1)
        self.assertEqual(sum_a1.final_state, "WIN")
        self.assertEqual(sum_full.final_state, "WIN")

        # §5A synthetic Moore criteria: >= 95% frame accuracy & >= 2.0x fewer actions on Levels 2-3
        self.assertGreaterEqual(diag_full["synth_frame_pred_acc"], 0.95)
        l23_a1 = sum(sum_a1.level_actions[1:])
        l23_full = sum(sum_full.level_actions[1:])
        self.assertGreaterEqual(l23_a1 / max(1, l23_full), 2.0)
        self.assertGreaterEqual(diag_full["mean_mental_steps_per_real_action"], 10.0)
        self.assertGreaterEqual(diag_full["transfer_packages_count"], 1)

    def test_05_dev07_artifacts_5a_status_and_confirm_gate_blocks_without_flag_and_5b(self) -> None:
        p71 = REPO_ROOT / "artifacts" / "dev07_arc3_seed71.json"
        p72 = REPO_ROOT / "artifacts" / "dev07_arc3_seed72.json"
        if not (p71.is_file() and p72.is_file()):
            self.skipTest("DEV07 artifacts not generated yet")

        a71 = json.loads(p71.read_text(encoding="utf-8"))
        a72 = json.loads(p72.read_text(encoding="utf-8"))
        for art in (a71, a72):
            self.assertEqual(art["exam_arc3_runs_executed"], 0)
            self.assertTrue(art["level1_parity_a1_vs_full"])
            # All §5A world-model criteria satisfied on DEV_ARC3 + SynthMoore3LevelGame
            self.assertGreaterEqual(art["dynamic_1step_obj_acc_after_50"], 0.50)
            self.assertGreaterEqual(art["mean_mental_steps_per_real_action"], 10.0)
            self.assertLessEqual(art["max_wall_sec_per_game"], 45.0)
            self.assertTrue(art["nonempty_transfer_pkg_on_all_l1_wins"])
            self.assertGreaterEqual(art["synth_moore_frame_acc"], 0.95)
            self.assertGreaterEqual(art["synth_moore_l23_action_ratio"], 2.0)

        # Confirm gate without single-shot flag MUST refuse cleanly (and reports §5B status honestly)
        pre = check_confirm_preconditions_07(dev_artifacts=[a71, a72], acknowledge_single_shot=False)
        self.assertFalse(pre["allowed"])
        self.assertTrue(any("--i-acknowledge-single-shot-exam-arc3" in r for r in pre["reasons"]))

    def test_06_record_xray_non_invasive_bit_for_bit_parity(self) -> None:
        """Verify record_xray=True causes ZERO disturbance vs record_xray=False on SynthMoore & DEV_ARC3."""
        broker = Arc3OfflineBroker(max_actions_per_game=BUDGET_ACTIONS_07, max_wall_sec_per_game=MAX_WALL_SEC_07)

        # 1) SynthMoore3LevelGame bit-exact parity
        h_off = broker.open_synthetic_episode(SynthMoore3LevelGame("synth-xray-off"), episode_idx=0)
        ag_off = OmmRsiAgent(mode="Full_OMM_RSI", seed=71, record_xray=False)
        d_off = ag_off.run_episode(h_off)
        s_off = broker.close_episode(h_off)

        h_on = broker.open_synthetic_episode(SynthMoore3LevelGame("synth-xray-on"), episode_idx=0)
        ag_on = OmmRsiAgent(mode="Full_OMM_RSI", seed=71, record_xray=True)
        d_on = ag_on.run_episode(h_on)
        s_on = broker.close_episode(h_on)

        self.assertEqual(d_off["level1_action_trace"], d_on["level1_action_trace"])
        self.assertEqual(s_off.actions_used, s_on.actions_used)
        self.assertEqual(s_off.level_actions, s_on.level_actions)
        self.assertAlmostEqual(s_off.rhae_score, s_on.rhae_score, places=9)
        self.assertEqual(len(ag_off.xray_frames), 0)
        self.assertEqual(len(ag_on.xray_frames), s_on.actions_used + 1)

        # 2) Real DEV_ARC3 episode_00 (seed 71, 200 actions) bit-exact parity
        from judges.judge_07_arc3 import DEV_VAULT_DIR, load_arc3_07_splits

        splits = load_arc3_07_splits()
        ep0_gid = splits["DEV_ARC3"][0]
        dev_broker = Arc3OfflineBroker(
            environments_dir=DEV_VAULT_DIR,
            forbidden_game_ids=set(splits["EXAM_ARC3"]),
            max_actions_per_game=200,
            max_wall_sec_per_game=MAX_WALL_SEC_07,
        )
        hd_off = dev_broker.open_offline_episode(ep0_gid, episode_idx=0, seed=71000, max_actions=200)
        agd_off = OmmRsiAgent(mode="Full_OMM_RSI", seed=71000, record_xray=False)
        dd_off = agd_off.run_episode(hd_off)
        sd_off = dev_broker.close_episode(hd_off)

        hd_on = dev_broker.open_offline_episode(ep0_gid, episode_idx=0, seed=71000, max_actions=200)
        agd_on = OmmRsiAgent(mode="Full_OMM_RSI", seed=71000, record_xray=True)
        dd_on = agd_on.run_episode(hd_on)
        sd_on = dev_broker.close_episode(hd_on)

        self.assertEqual(dd_off["level1_action_trace"], dd_on["level1_action_trace"])
        self.assertEqual(sd_off.actions_used, sd_on.actions_used)
        self.assertEqual(sd_off.levels_completed, sd_on.levels_completed)
        self.assertAlmostEqual(sd_off.rhae_score, sd_on.rhae_score, places=9)
        self.assertEqual(len(agd_on.xray_frames), sd_on.actions_used + 1)
        # Verify required X-Ray snapshot fields exist & have exact (64, 64) shapes
        sample = agd_on.xray_frames[-1]
        self.assertEqual(sample["frame_after"].shape, (64, 64))
        self.assertEqual(sample["predicted_next_frame"].shape, (64, 64))
        self.assertEqual(sample["error_mask"].shape, (64, 64))
        self.assertEqual(sample["hud_mask"].shape, (64, 64))
        self.assertIn("Phi_WIN", sample)
        self.assertIn("Phi_LOSE", sample)
        self.assertIn("H_l", sample)
        self.assertIn("hidden_registers", sample)

    def test_07_xray_png_encoder_and_live_http_server_smoke(self) -> None:
        """Verify pure-Python PNG encoder and --live localhost broker API (agent + manual + RESET)."""
        import tempfile
        import threading
        import urllib.request

        from scripts.run_arc3_simulator import create_live_server, draw_text_3x5, write_png_rgb

        with tempfile.TemporaryDirectory() as td:
            img = np.zeros((40, 120, 3), dtype=np.uint8)
            draw_text_3x5(img, 4, 4, "EP00 STEP:42 ERR=0", scale=2)
            out_png = Path(td) / "smoke.png"
            write_png_rgb(out_png, img)
            raw = out_png.read_bytes()
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertIn(b"IHDR", raw)
            self.assertIn(b"IDAT", raw)
            self.assertIn(b"IEND", raw)

        # Smoke-test --live server on ephemeral port 0 using SynthMoore3LevelGame
        srv = create_live_server(port=0)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            def _post(path: str, payload: dict[str, object]) -> dict[str, object]:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5.0) as resp:
                    self.assertEqual(resp.status, 200)
                    return json.loads(resp.read().decode("utf-8"))

            r0 = _post("/api/live/start", {"episode_id": "synth_moore", "seed": 71})
            self.assertEqual(r0["step"]["t"], 0)
            r1 = _post("/api/live/step_agent", {})
            self.assertEqual(r1["step"]["t"], 1)
            r2 = _post("/api/live/step_manual", {"action": 2})
            self.assertEqual(r2["step"]["t"], 2)
            self.assertEqual(r2["step"]["pr"], "manual_human")
            r3 = _post("/api/live/step_manual", {"action": 0})
            self.assertEqual(r3["step"]["t"], 3)
            self.assertEqual(r3["step"]["act"], 0)
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2.0)


if __name__ == "__main__":
    unittest.main()
