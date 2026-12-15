"""Comprehensive physics verification and viewer API smoke tests for Impuls R0."""

from __future__ import annotations

import json
import random
import threading
import unittest
import urllib.error
import urllib.request

from scripts.run_viewer import create_server
from sim.grid import (
    DEFAULT_STEPS,
    ORTHOGONAL_DELTAS,
    Circuit,
    PhysicsConfig,
    simulate_bitboard,
    simulate_reference,
)
from sim.presets import (
    build_eksploracja_inhibit_clear,
    build_rys1_zegar_pamiec,
    build_str4_dwie_petle,
)


def _pulse(steps: int, indices: list[int]) -> list[int]:
    seq = [0] * steps
    for i in indices:
        seq[i] = 1
    return seq


def _word12_bits(word: int) -> list[int]:
    return [(word >> i) & 1 for i in range(12)]


class TestValidationAndSerialization(unittest.TestCase):
    def test_rejects_self_loop_diagonal_and_out_of_bounds(self) -> None:
        c = Circuit(width=10, height=8)
        with self.assertRaises(ValueError):
            c.add_edge((2, 2), (2, 2))
        with self.assertRaises(ValueError):
            c.add_edge((2, 2), (3, 3))
        with self.assertRaises(ValueError):
            c.add_edge((9, 0), (10, 0))
        with self.assertRaises(ValueError):
            Circuit(width=10, height=8, inputs={"A": (-1, 0)})
        with self.assertRaises(ValueError):
            PhysicsConfig(activation_rule="or")

    def test_circuit_roundtrip_serialization(self) -> None:
        spec = build_eksploracja_inhibit_clear()
        original = spec.circuit.with_disabled({(12, 8)})
        reconstructed = Circuit.from_dict(original.to_dict())
        self.assertEqual(original.to_dict(), reconstructed.to_dict())

        inp = {"A": _pulse(DEFAULT_STEPS, [0, 3]), "RESET": [0] * DEFAULT_STEPS}
        r1 = original.simulate(inp, steps=DEFAULT_STEPS, record_frames=True)
        r2 = reconstructed.simulate(inp, steps=DEFAULT_STEPS, record_frames=True)
        self.assertEqual(r1.outputs, r2.outputs)
        self.assertEqual(r1.active_bitboards, r2.active_bitboards)
        self.assertEqual(r1.collision_bitboards, r2.collision_bitboards)


class TestDualEngineEquivalence(unittest.TestCase):
    def test_bitboard_matches_reference_on_50_random_circuits(self) -> None:
        rng = random.Random(2026)
        deltas = sorted(ORTHOGONAL_DELTAS)
        observed_collision_degrees: set[int] = set()

        for trial in range(50):
            width = 10 if trial % 2 == 0 else 25
            height = 8 if trial % 2 == 0 else 15
            # Vary edge density from sparse (0.15) to very dense (0.85) so 0..4 incoming collisions occur
            density = 0.15 + 0.70 * (trial / 49.0)

            edges: set[tuple[tuple[int, int], tuple[int, int]]] = set()
            for y in range(height):
                for x in range(width):
                    for dx, dy in deltas:
                        nx, ny = x + dx, y + dy
                        if 0 <= nx < width and 0 <= ny < height and rng.random() < density:
                            edges.add(((x, y), (nx, ny)))

            # Guarantee at least one explicit 4-way fan-in hub on dense trials
            if trial >= 25:
                cx, cy = width // 2, height // 2
                for dx, dy in deltas:
                    edges.add(((cx + dx, cy + dy), (cx, cy)))

            all_cells = [(x, y) for y in range(height) for x in range(width)]
            n_disabled = rng.randint(0, max(2, len(all_cells) // 12))
            disabled = set(rng.sample(all_cells, n_disabled))

            in_a = (rng.randrange(width), rng.randrange(height))
            in_b = (rng.randrange(width), rng.randrange(height))
            out_1 = (rng.randrange(width), rng.randrange(height))
            out_2 = (rng.randrange(width), rng.randrange(height))

            circuit = Circuit(
                width=width,
                height=height,
                edges=edges,
                inputs={"A": in_a, "AUX": in_b},
                outputs={"B": out_1, "C": out_2},
                disabled=disabled,
            )

            steps = 48 if width == 25 else 64
            inp = {
                "A": [rng.randint(0, 1) for _ in range(steps)],
                "AUX": [rng.randint(0, 1) for _ in range(steps)],
            }

            ref = simulate_reference(circuit, inp, steps=steps, record_frames=True)
            bb = simulate_bitboard(circuit, inp, steps=steps, record_frames=True)

            self.assertEqual(ref.outputs, bb.outputs, f"Outputs mismatch at trial {trial}")
            self.assertEqual(
                ref.active_bitboards,
                bb.active_bitboards,
                f"Active bitboards mismatch at trial {trial}",
            )
            self.assertEqual(
                ref.collision_bitboards,
                bb.collision_bitboards,
                f"Collision bitboards mismatch at trial {trial}",
            )
            self.assertEqual(
                ref.active_frames,
                bb.active_frames,
                f"Active frames mismatch at trial {trial}",
            )
            self.assertEqual(
                ref.collision_frames,
                bb.collision_frames,
                f"Collision frames mismatch at trial {trial}",
            )

            # Verify fast path (record_frames=False, 1 input / 1 output) as well
            single_io = Circuit(
                width=width,
                height=height,
                edges=edges,
                inputs={"A": in_a},
                outputs={"B": out_1},
                disabled=disabled,
            )
            ref_single = simulate_reference(single_io, {"A": inp["A"]}, steps=steps)
            bb_single = simulate_bitboard(single_io, {"A": inp["A"]}, steps=steps)
            self.assertEqual(ref_single.outputs, bb_single.outputs)

            # Track incoming fan-in degrees actually hit during simulation
            if ref.active_frames is not None:
                in_edges: dict[tuple[int, int], list[tuple[int, int]]] = {}
                for u, v in edges:
                    in_edges.setdefault(v, []).append(u)
                prev_set: set[tuple[int, int]] = set()
                for t in range(steps):
                    for v, srcs in in_edges.items():
                        deg = sum(1 for u in srcs if u in prev_set)
                        if v == in_a and inp["A"][t]:
                            deg += 1
                        if v == in_b and inp["AUX"][t]:
                            deg += 1
                        if deg <= 4:
                            observed_collision_degrees.add(deg)
                    prev_set = set(ref.active_frames[t])

        self.assertTrue({0, 1, 2, 3, 4}.issubset(observed_collision_degrees))


class TestPreset1Rys1ZegarPamiec(unittest.TestCase):
    def setUp(self) -> None:
        self.spec = build_rys1_zegar_pamiec()
        self.circuit = self.spec.circuit

    def test_single_pulse_clock_period_12(self) -> None:
        res = self.circuit.simulate({"A": _pulse(128, [0])}, steps=128)
        pulses = [t for t, v in enumerate(res.outputs["B"]) if v == 1]
        self.assertEqual(pulses, [28, 40, 52, 64, 76, 88, 100, 112, 124])

    def test_pulse_pair_0_and_3(self) -> None:
        res = self.circuit.simulate({"A": _pulse(128, [0, 3])}, steps=128)
        pulses = [t for t, v in enumerate(res.outputs["B"]) if v == 1]
        expected = [28, 31, 40, 43, 52, 55, 64, 67, 76, 79, 88, 91, 100, 103, 112, 115, 124, 127]
        self.assertEqual(pulses, expected)

    def test_control_disabled_cell_12_8(self) -> None:
        broken = self.circuit.with_disabled({(12, 8)})
        res = broken.simulate({"A": _pulse(128, [0])}, steps=128)
        pulses = [t for t, v in enumerate(res.outputs["B"]) if v == 1]
        self.assertEqual(pulses, [28])

    def test_or_vs_xor_collision_at_11_8_step_22(self) -> None:
        res = self.circuit.simulate({"A": _pulse(128, [0, 12])}, steps=128, record_frames=True)
        pulses = [t for t, v in enumerate(res.outputs["B"]) if v == 1]
        self.assertEqual(pulses, [28])
        self.assertEqual(res.outputs["B"][40:128], [0] * 88)
        assert res.collision_frames is not None
        self.assertIn((11, 8), res.collision_frames[22])
        # Verify reference engine agrees identically on collision frame
        ref = simulate_reference(self.circuit, {"A": _pulse(128, [0, 12])}, steps=128, record_frames=True)
        self.assertEqual(res.collision_frames, ref.collision_frames)

    def test_full_4096_12bit_memory_and_xor_erase(self) -> None:
        broken = self.circuit.with_disabled({(12, 8)})
        second_read_intact: set[tuple[int, ...]] = set()
        second_read_broken: set[tuple[int, ...]] = set()

        for word in range(4096):
            bits = _word12_bits(word)
            # 1) Write once in t=0..11
            inp_write = bits + [0] * (128 - 12)
            out_b = self.circuit.simulate({"A": inp_write}, steps=128).outputs["B"]

            self.assertEqual(out_b[0:28], [0] * 28)
            for start in range(28, 124, 12):
                self.assertEqual(out_b[start : start + 12], bits)
            self.assertEqual(out_b[124:128], bits[:4])
            second_read_intact.add(tuple(out_b[40:52]))

            # 2) Write again in t=12..23 -> erases copies from t=40 onward
            inp_erase = bits + bits + [0] * (128 - 24)
            out_erase = self.circuit.simulate({"A": inp_erase}, steps=128).outputs["B"]
            self.assertEqual(out_erase[28:40], bits)
            self.assertEqual(out_erase[40:128], [0] * 88)

            # 3) Broken loop control
            out_broken = broken.simulate({"A": inp_write}, steps=128).outputs["B"]
            self.assertEqual(out_broken[28:40], bits)
            second_read_broken.add(tuple(out_broken[40:52]))

        self.assertEqual(len(second_read_intact), 4096)
        self.assertEqual(len(second_read_broken), 1)
        self.assertEqual(second_read_broken, {(0,) * 12})


class TestPreset2Str4DwiePetle(unittest.TestCase):
    def setUp(self) -> None:
        self.spec = build_str4_dwie_petle()
        self.circuit = self.spec.circuit

    @staticmethod
    def _model1_start34_p12_p16(inp_a: list[int]) -> list[int]:
        steps = len(inp_a)
        out = [0] * steps
        for t in range(steps):
            acc = 0
            k = 34
            while k <= t:
                acc ^= inp_a[t - k]
                k += 12
            m = 34
            while m <= t:
                acc ^= inp_a[t - m]
                m += 16
            out[t] = acc
        return out

    @staticmethod
    def _model2_start46_p12_xor_start50_p16(inp_a: list[int]) -> list[int]:
        steps = len(inp_a)
        out = [0] * steps
        for t in range(steps):
            acc = 0
            k = 46
            while k <= t:
                acc ^= inp_a[t - k]
                k += 12
            m = 50
            while m <= t:
                acc ^= inp_a[t - m]
                m += 16
            out[t] = acc
        return out

    @staticmethod
    def _gf2_convolution(inp_a: list[int], impulse_response: list[int]) -> list[int]:
        steps = len(inp_a)
        out = [0] * steps
        for t in range(steps):
            acc = 0
            for tau in range(t + 1):
                if inp_a[tau] and impulse_response[t - tau]:
                    acc ^= 1
            out[t] = acc
        return out

    def test_single_pulse_extinguishment_and_first_pulses(self) -> None:
        res = self.circuit.simulate({"A": _pulse(128, [0])}, steps=128, record_frames=True)
        out_b = res.outputs["B"]
        assert res.collision_frames is not None

        self.assertEqual(out_b[34], 0)
        self.assertEqual(out_b[82], 0)
        self.assertIn((22, 7), res.collision_frames[34])
        self.assertIn((22, 7), res.collision_frames[82])

        pulses = [t for t, v in enumerate(out_b) if v == 1]
        self.assertEqual(pulses[:2], [46, 50])
        self.assertEqual(pulses, [46, 50, 58, 66, 70, 94, 98, 106, 114, 118])

    def test_256_pseudorandom_inputs_match_models_and_gf2_convolution(self) -> None:
        impulse_h = self.circuit.simulate({"A": _pulse(128, [0])}, steps=128).outputs["B"]
        rng = random.Random(9348)

        matches = 0
        for idx in range(256):
            inp_a = [rng.randint(0, 1) for _ in range(128)]
            sim_out = self.circuit.simulate({"A": inp_a}, steps=128).outputs["B"]
            m1_out = self._model1_start34_p12_p16(inp_a)
            m2_out = self._model2_start46_p12_xor_start50_p16(inp_a)
            conv_out = self._gf2_convolution(inp_a, impulse_h)

            self.assertEqual(sim_out, m1_out, f"Model 1 mismatch on sample {idx}")
            self.assertEqual(sim_out, m2_out, f"Model 2 mismatch on sample {idx}")
            self.assertEqual(sim_out, conv_out, f"GF(2) convolution mismatch on sample {idx}")
            matches += 1

        self.assertEqual(matches, 256)


class TestNonlinearityAndInhibitClear(unittest.TestCase):
    def test_three_simultaneous_signals_break_xor(self) -> None:
        # Center (2, 2) receives 3 orthogonal incoming arrows from N, W, E
        circuit = Circuit(
            width=5,
            height=5,
            edges={((2, 1), (2, 2)), ((1, 2), (2, 2)), ((3, 2), (2, 2))},
            inputs={"N": (2, 1), "W": (1, 2), "E": (3, 2)},
            outputs={"OUT": (2, 2)},
        )
        inp = {"N": [1, 0, 0], "W": [1, 0, 0], "E": [1, 0, 0]}

        ref = simulate_reference(circuit, inp, steps=3, record_frames=True)
        bb = simulate_bitboard(circuit, inp, steps=3, record_frames=True)

        # At t=1, all 3 arrive at (2, 2): pure XOR would give 1^1^1=1, Impuls gives 0 + collision
        self.assertEqual(ref.outputs["OUT"], [0, 0, 0])
        self.assertEqual(bb.outputs["OUT"], [0, 0, 0])
        assert ref.collision_frames is not None and bb.collision_frames is not None
        self.assertIn((2, 2), ref.collision_frames[1])
        self.assertIn((2, 2), bb.collision_frames[1])

    def test_inhibit_clear_erases_100_unknown_12bit_words(self) -> None:
        spec = build_eksploracja_inhibit_clear()
        circuit = spec.circuit
        rng = random.Random(202612)

        words = [0xFFF]
        while len(words) < 100:
            words.append(rng.randrange(0, 4096))

        # RESET=1 for 12 consecutive steps t=26..37 clears loop right after first readout 28..39
        reset_26_37 = _pulse(128, list(range(26, 38)))
        # Also test unaligned 12-step window t=31..42
        reset_31_42 = _pulse(128, list(range(31, 43)))

        for word in words:
            bits = _word12_bits(word)
            inp_a = bits + [0] * (128 - 12)

            out_1 = circuit.simulate({"A": inp_a, "RESET": reset_26_37}, steps=128).outputs["B"]
            self.assertEqual(out_1[28:40], bits)
            self.assertEqual(out_1[40:128], [0] * 88)

            out_2 = circuit.simulate({"A": inp_a, "RESET": reset_31_42}, steps=128).outputs["B"]
            self.assertEqual(out_2[45:128], [0] * (128 - 45))


class TestViewerHttpApiSmoke(unittest.TestCase):
    def test_viewer_endpoints_start_and_shutdown_cleanly(self) -> None:
        server = create_server(host="127.0.0.1", port=0, quiet=True)
        port = server.server_address[1]
        base_url = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        try:
            # 1) GET /
            with urllib.request.urlopen(f"{base_url}/", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                html = resp.read().decode("utf-8")
                self.assertIn("IMPULS", html)
                self.assertIn("grid-canvas", html)
                self.assertIn("scope-canvas", html)

            # 2) GET /api/presets
            with urllib.request.urlopen(f"{base_url}/api/presets", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                presets_body = json.loads(resp.read().decode("utf-8"))
                preset_ids = [p["id"] for p in presets_body["presets"]]
                self.assertEqual(
                    preset_ids,
                    ["rys1_zegar_pamiec", "str4_dwie_petle", "eksploracja_inhibit_clear"],
                )
                first_preset = presets_body["presets"][0]

            # 3) GET /api/artifacts
            with urllib.request.urlopen(f"{base_url}/api/artifacts", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                art_body = json.loads(resp.read().decode("utf-8"))
                self.assertIn("artifacts", art_body)

            # 4) POST /api/simulate
            payload = json.dumps(
                {
                    "circuit": first_preset["circuit"],
                    "inputs": {"A": _pulse(128, [0])},
                    "steps": 128,
                    "engine": "bitboard",
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                f"{base_url}/api/simulate",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                sim_body = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(sim_body["steps"], 128)
                self.assertEqual(
                    sim_body["stats"]["output_pulse_steps"]["B"],
                    [28, 40, 52, 64, 76, 88, 100, 112, 124],
                )
                self.assertEqual(len(sim_body["active_frames"]), 128)
                self.assertEqual(len(sim_body["collision_frames"]), 128)

            # 5) POST /api/simulate rejects invalid input with HTTP 400
            bad_req = urllib.request.Request(
                f"{base_url}/api/simulate",
                data=b'{"circuit": {"width": -5}}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad_req, timeout=5)
            self.assertEqual(ctx.exception.code, 400)
            ctx.exception.close()
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()


if __name__ == "__main__":
    unittest.main()
