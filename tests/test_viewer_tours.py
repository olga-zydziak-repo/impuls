"""Physics verification for sim/tours.py and HTTP API tests for /api/tours and rich artifacts."""

from __future__ import annotations

import json
import random
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from scripts.run_viewer import create_server
from sim.grid import DEFAULT_STEPS, simulate_bitboard, simulate_reference
from sim.tours import (
    DEFAULT_DEMO_PATTERN_12,
    TOUR_PROVENANCE,
    TOUR_PROVENANCE_NOTE,
    build_akt1_zegar,
    build_akt2_odkrycie_pamieci,
    build_akt3_hamulec_i_egzamin,
    get_tour,
    list_tours,
)


class TestDiscoveryToursPhysics(unittest.TestCase):
    def test_list_and_get_tours_metadata(self) -> None:
        tours = list_tours()
        self.assertEqual(
            [t.id for t in tours],
            ["akt1_zegar", "akt2_odkrycie_pamieci", "akt3_hamulec_i_egzamin"],
        )
        for tour in tours:
            self.assertEqual(tour.circuit.width, 14)
            self.assertEqual(tour.circuit.height, 8)
            self.assertEqual(tour.provenance, TOUR_PROVENANCE)
            self.assertEqual(tour.provenance_note, TOUR_PROVENANCE_NOTE)
            self.assertTrue(tour.zones)
            self.assertTrue(tour.readout_windows)
            self.assertTrue(tour.story)
            self.assertEqual(get_tour(tour.id).id, tour.id)

        with self.assertRaises(KeyError):
            get_tour("nonexistent_act")

    def test_akt1_zegar_clock_delay_17_period_12(self) -> None:
        act1 = build_akt1_zegar()
        inp = act1.scenarios[0]["inputs"]
        bb = simulate_bitboard(act1.circuit, inp, steps=DEFAULT_STEPS, record_frames=True)
        ref = simulate_reference(act1.circuit, inp, steps=DEFAULT_STEPS, record_frames=True)

        self.assertEqual(bb.outputs, ref.outputs)
        self.assertEqual(bb.active_bitboards, ref.active_bitboards)
        pulses = [t for t, v in enumerate(bb.outputs["B"]) if v == 1]
        self.assertEqual(pulses, [17, 29, 41, 53, 65, 77, 89, 101, 113, 125])

    def test_akt2_uses_identical_circuit_and_repeats_pattern_across_4_laps(self) -> None:
        act1 = build_akt1_zegar()
        act2 = build_akt2_odkrycie_pamieci()

        # Exactly the same circuit as Act 1 (zero arrow changes)
        self.assertEqual(act1.circuit.to_dict(), act2.circuit.to_dict())

        inp = act2.scenarios[0]["inputs"]
        out_b = act2.circuit.simulate(inp, steps=DEFAULT_STEPS).outputs["B"]
        pattern = list(DEFAULT_DEMO_PATTERN_12)
        self.assertEqual(inp["A"][:12], pattern)

        expected_windows = [(17, 28), (29, 40), (41, 52), (53, 64)]
        self.assertEqual(
            [(w["start"], w["end"]) for w in act2.readout_windows],
            expected_windows,
        )
        for start, end in expected_windows:
            self.assertEqual(out_b[start : end + 1], pattern)

        brick_ids = [b["id"] for b in act2.discovered_bricks]
        self.assertIn("brick_mem12", brick_ids)

    def test_akt3_judge_pass_with_reset_and_fail_without_reset(self) -> None:
        act3 = build_akt3_hamulec_i_egzamin()
        self.assertIsNotNone(act3.expected_outputs)
        assert act3.expected_outputs is not None
        expected_b = act3.expected_outputs["B"]

        scenarios_by_id = {sc["id"]: sc for sc in act3.scenarios}
        self.assertIn("with_reset_pass", scenarios_by_id)
        self.assertIn("without_reset_fail", scenarios_by_id)

        # 1) With RESET brake: PASSES Judge across all checked laps and entire 128-step trace
        pass_inputs = scenarios_by_id["with_reset_pass"]["inputs"]
        pass_res = act3.circuit.simulate(pass_inputs, steps=DEFAULT_STEPS, record_frames=True)
        pass_ref = simulate_reference(act3.circuit, pass_inputs, steps=DEFAULT_STEPS, record_frames=True)
        self.assertEqual(pass_res.outputs, pass_ref.outputs)
        self.assertEqual(pass_res.collision_frames, pass_ref.collision_frames)
        self.assertEqual(pass_res.outputs["B"], expected_b)

        # Verify first lap reproduces pattern and laps 2 & 3 are silent zeros
        self.assertEqual(pass_res.outputs["B"][17:29], list(DEFAULT_DEMO_PATTERN_12))
        self.assertEqual(pass_res.outputs["B"][29:41], [0] * 12)
        self.assertEqual(pass_res.outputs["B"][41:53], [0] * 12)

        # Verify collision actually happens at corner (6, 1) during RESET window (t=20..31)
        assert pass_res.collision_frames is not None
        for t in range(20, 32):
            self.assertIn((6, 1), pass_res.collision_frames[t])

        # 2) Without RESET brake: FAILS Judge in laps 2 & 3 (extra copies appear)
        fail_inputs = scenarios_by_id["without_reset_fail"]["inputs"]
        fail_res = act3.circuit.simulate(fail_inputs, steps=DEFAULT_STEPS)
        self.assertEqual(fail_res.outputs["B"][17:29], expected_b[17:29])
        self.assertNotEqual(fail_res.outputs["B"][29:41], expected_b[29:41])
        self.assertNotEqual(fail_res.outputs["B"][41:53], expected_b[41:53])
        self.assertEqual(fail_res.outputs["B"][29:41], list(DEFAULT_DEMO_PATTERN_12))

        # 3) RESET window clears 50 arbitrary unknown 12-bit words (including 0xFFF)
        rng = random.Random(202620)
        reset_seq = pass_inputs["RESET"]
        words = [0xFFF] + [rng.randrange(0, 4096) for _ in range(49)]
        for word in words:
            bits = [(word >> i) & 1 for i in range(12)]
            inp_a = bits + [0] * (DEFAULT_STEPS - 12)
            out_b = act3.circuit.simulate({"A": inp_a, "RESET": reset_seq}, steps=DEFAULT_STEPS).outputs["B"]
            self.assertEqual(out_b[17:29], bits)
            self.assertEqual(out_b[29:128], [0] * (DEFAULT_STEPS - 29))


class TestViewerToursAndArtifactsApi(unittest.TestCase):
    def test_tours_endpoint_and_rich_artifact_loading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            act3 = build_akt3_hamulec_i_egzamin()
            sample_artifact = {
                "name": "Przykładowy ślad z metadanymi",
                "provenance": "ARTEFAKT_EKSPERYMENTU",
                "story": "Testowy ślad weryfikujący obsługę rozszerzonych pól artefaktu.",
                "circuit": act3.circuit.to_dict(),
                "inputs": act3.scenarios[0]["inputs"],
                "zones": act3.zones,
                "discovered_bricks": act3.discovered_bricks,
                "readout_windows": act3.readout_windows,
                "expected_outputs": act3.expected_outputs,
                "attempt_info": {"attempt": 3, "total": 10},
            }
            (tmp_dir / "sample_trace.json").write_text(
                json.dumps(sample_artifact, ensure_ascii=False), encoding="utf-8"
            )

            server = create_server(host="127.0.0.1", port=0, artifacts_dir=tmp_dir, quiet=True)
            port = server.server_address[1]
            base_url = f"http://127.0.0.1:{port}"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            try:
                # 1) GET /api/tours
                with urllib.request.urlopen(f"{base_url}/api/tours", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    body = json.loads(resp.read().decode("utf-8"))
                    tours = body["tours"]
                    self.assertEqual(
                        [t["id"] for t in tours],
                        ["akt1_zegar", "akt2_odkrycie_pamieci", "akt3_hamulec_i_egzamin"],
                    )
                    for t in tours:
                        self.assertIn("zones", t)
                        self.assertIn("discovered_bricks", t)
                        self.assertIn("readout_windows", t)
                        self.assertIn("story", t)
                        self.assertEqual(t["provenance"], TOUR_PROVENANCE)

                    self.assertTrue(len(tours[1]["discovered_bricks"]) >= 1)
                    self.assertEqual(len(tours[2]["zones"]), 2)
                    self.assertIsNotNone(tours[2]["expected_outputs"])

                # 2) GET /api/artifacts & GET /api/artifacts/sample_trace.json
                with urllib.request.urlopen(f"{base_url}/api/artifacts", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    art_list = json.loads(resp.read().decode("utf-8"))["artifacts"]
                    self.assertEqual(len(art_list), 1)
                    self.assertEqual(art_list[0]["filename"], "sample_trace.json")
                    self.assertTrue(art_list[0]["loadable"])
                    self.assertEqual(art_list[0]["attempt_info"], {"attempt": 3, "total": 10})

                with urllib.request.urlopen(
                    f"{base_url}/api/artifacts/sample_trace.json", timeout=5
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    art_payload = json.loads(resp.read().decode("utf-8"))
                    meta = art_payload["meta"]
                    for field in (
                        "zones",
                        "story",
                        "discovered_bricks",
                        "readout_windows",
                        "expected_outputs",
                        "attempt_info",
                    ):
                        self.assertIn(field, meta)
            finally:
                server.shutdown()
                thread.join(timeout=5)
                server.server_close()


if __name__ == "__main__":
    unittest.main()
