"""Canonical reference and exploratory presets for Impuls R0 on a 25x15 grid."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from sim.grid import DEFAULT_STEPS, Circuit, Coord, PhysicsConfig


@dataclass(frozen=True, slots=True)
class PresetSpec:
    """Bundled circuit preset with explicit provenance and sample input scenarios."""

    id: str
    name: str
    provenance: str
    description: str
    circuit: Circuit
    control_cell: Coord | None
    scenarios: dict[str, dict[str, list[int]]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "provenance": self.provenance,
            "description": self.description,
            "circuit": self.circuit.to_dict(),
            "control_cell": list(self.control_cell) if self.control_cell is not None else None,
            "scenarios": self.scenarios,
        }


def _pulse_seq(steps: int, indices: list[int]) -> list[int]:
    seq = [0] * steps
    for idx in indices:
        if 0 <= idx < steps:
            seq[idx] = 1
    return seq


def _word12_seq(steps: int, word: int, start: int = 0) -> list[int]:
    seq = [0] * steps
    for bit_idx in range(12):
        t = start + bit_idx
        if 0 <= t < steps and ((word >> bit_idx) & 1):
            seq[t] = 1
    return seq


def build_rys1_zegar_pamiec(steps: int = DEFAULT_STEPS) -> PresetSpec:
    """Preset 1: 12-step clock / 12-bit memory loop on a 25x15 grid."""
    circuit = Circuit(
        width=25,
        height=15,
        physics=PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal"),
        inputs={"A": (1, 8)},
        outputs={"B": (23, 8)},
    )
    # Input path: (1,8) -> ... -> (11,8) (10 E)
    circuit.add_path([(1, 8), (11, 8)])
    # 12-step loop: 3 N, 3 E, 3 S (split at (14,8)), 3 W return
    circuit.add_path([(11, 8), (11, 5), (14, 5), (14, 8), (11, 8)])
    # Output path: (14,8) -> ... -> (23,8) (9 E)
    circuit.add_path([(14, 8), (23, 8)])

    rng = random.Random(202601)
    sample_word = rng.randrange(1, 4096)
    write_and_erase = _word12_seq(steps, sample_word, start=0)
    for bit_idx in range(12):
        if (sample_word >> bit_idx) & 1:
            write_and_erase[12 + bit_idx] = 1

    scenarios: dict[str, dict[str, list[int]]] = {
        "1 impuls (A[0]=1)": {"A": _pulse_seq(steps, [0])},
        "Para impulsów (0 i 3)": {"A": _pulse_seq(steps, [0, 3])},
        "Test OR vs XOR (0 i 12)": {"A": _pulse_seq(steps, [0, 12])},
        f"Losowe słowo 12-bitowe (0x{sample_word:03X})": {
            "A": _word12_seq(steps, sample_word, start=0)
        },
        f"Zapis + kasowanie XOR (0x{sample_word:03X})": {"A": write_and_erase},
    }

    return PresetSpec(
        id="rys1_zegar_pamiec",
        name="Rys. 1 — Zegar / Pamięć 12-bitowa",
        provenance="PRESET_WZORCOWY",
        description=(
            "Pętla 12-krokowa na planszy 25×15 (A=(1,8), B=(23,8), opóźnienie 28 kroków, "
            "okres 12, pole kontrolne (12,8))."
        ),
        circuit=circuit,
        control_cell=(12, 8),
        scenarios=scenarios,
    )


def build_str4_dwie_petle(steps: int = DEFAULT_STEPS) -> PresetSpec:
    """Preset 2: Two parallel loops (periods 12 and 16) interfering at B=(22,7)."""
    circuit = Circuit(
        width=25,
        height=15,
        physics=PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal"),
        inputs={"A": (0, 7)},
        outputs={"B": (22, 7)},
    )
    # North branch (period 12, delay 34):
    # (0,7)->(0,4)->(8,4), loop (8,4)->(8,1)->(11,1)->(11,4)->(8,4), out (11,4)->(22,4)->(22,7)
    circuit.add_path([(0, 7), (0, 4), (8, 4)])
    circuit.add_path([(8, 4), (8, 1), (11, 1), (11, 4), (8, 4)])
    circuit.add_path([(11, 4), (22, 4), (22, 7)])

    # South branch (period 16, delay 34):
    # (0,7)->(0,10)->(7,10), loop (7,10)->(7,13)->(12,13)->(12,10)->(7,10), out (12,10)->(22,10)->(22,7)
    circuit.add_path([(0, 7), (0, 10), (7, 10)])
    circuit.add_path([(7, 10), (7, 13), (12, 13), (12, 10), (7, 10)])
    circuit.add_path([(12, 10), (22, 10), (22, 7)])

    rng = random.Random(9348)
    random_stream = [rng.randint(0, 1) for _ in range(steps)]
    word12 = random.Random(202602).randrange(1, 4096)

    scenarios: dict[str, dict[str, list[int]]] = {
        "1 impuls (A[0]=1)": {"A": _pulse_seq(steps, [0])},
        "Para impulsów (0 i 3)": {"A": _pulse_seq(steps, [0, 3])},
        "Test 0 i 12": {"A": _pulse_seq(steps, [0, 12])},
        f"Losowe słowo 12-bitowe (0x{word12:03X})": {"A": _word12_seq(steps, word12, start=0)},
        "Strumień pseudolosowy (seed 9348)": {"A": random_stream},
    }

    return PresetSpec(
        id="str4_dwie_petle",
        name="Str. 4 — Dwie pętle (okresy 12 i 16)",
        provenance="PRESET_WZORCOWY",
        description=(
            "Dwie równoległe pętle o opóźnieniu czoła 34 kroki (okresy 12 i 16) schodzące się w B=(22,7); "
            "wygaszenie w t=34 i t=82, pierwsze impulsy w t=46 i t=50."
        ),
        circuit=circuit,
        control_cell=None,
        scenarios=scenarios,
    )


def build_eksploracja_inhibit_clear(steps: int = DEFAULT_STEPS) -> PresetSpec:
    """Preset 3 (exploratory): rys1_zegar_pamiec extended with 3-input INHIBIT RESET diamond."""
    base = build_rys1_zegar_pamiec(steps=steps).circuit
    circuit = Circuit(
        width=base.width,
        height=base.height,
        physics=base.physics,
        edges=set(base.edges),
        inputs={"A": base.inputs["A"], "RESET": (15, 4)},
        outputs=dict(base.outputs),
        disabled=set(base.disabled),
    )
    # Diamond of two length-2 paths into loop corner (14,5):
    # (15,4) -> (14,4) -> (14,5) and (15,4) -> (15,5) -> (14,5)
    circuit.add_path([(15, 4), (14, 4), (14, 5)])
    circuit.add_path([(15, 4), (15, 5), (14, 5)])

    rng = random.Random(202603)
    sample_word = rng.randrange(1, 4096)
    zeros = [0] * steps
    reset_window = _pulse_seq(steps, list(range(26, 38)))

    scenarios: dict[str, dict[str, list[int]]] = {
        "1 impuls (A[0]=1)": {"A": _pulse_seq(steps, [0]), "RESET": list(zeros)},
        "Para impulsów (0 i 3)": {"A": _pulse_seq(steps, [0, 3]), "RESET": list(zeros)},
        "Test 0 i 12": {"A": _pulse_seq(steps, [0, 12]), "RESET": list(zeros)},
        f"Losowe słowo 12-bitowe (0x{sample_word:03X})": {
            "A": _word12_seq(steps, sample_word, start=0),
            "RESET": list(zeros),
        },
        f"Zapis + kasowanie RESET (0x{sample_word:03X})": {
            "A": _word12_seq(steps, sample_word, start=0),
            "RESET": list(reset_window),
        },
        "Zapis 111111111111 + kasowanie RESET": {
            "A": _word12_seq(steps, 0xFFF, start=0),
            "RESET": list(reset_window),
        },
    }

    return PresetSpec(
        id="eksploracja_inhibit_clear",
        name="Eksploracja — Bramka INHIBIT / RESET (czyszczenie pamięci)",
        provenance="PRESET_EKSPLORACYJNY",
        description=(
            "Rozszerzenie Rys. 1 o port RESET=(15,4) podłączony rombem 2 ścieżek do (14,5) "
            "(bramka a AND NOT reset). 12 kroków RESET=1 zeruje dowolne słowo 12-bitowe bez jego znajomości."
        ),
        circuit=circuit,
        control_cell=(12, 8),
        scenarios=scenarios,
    )


def list_presets(steps: int = DEFAULT_STEPS) -> list[PresetSpec]:
    return [
        build_rys1_zegar_pamiec(steps=steps),
        build_str4_dwie_petle(steps=steps),
        build_eksploracja_inhibit_clear(steps=steps),
    ]


def get_preset(preset_id: str, steps: int = DEFAULT_STEPS) -> PresetSpec:
    builders = {
        "rys1_zegar_pamiec": build_rys1_zegar_pamiec,
        "str4_dwie_petle": build_str4_dwie_petle,
        "eksploracja_inhibit_clear": build_eksploracja_inhibit_clear,
    }
    builder = builders.get(preset_id)
    if builder is None:
        raise KeyError(f"Unknown preset_id={preset_id!r}; available: {sorted(builders)}.")
    return builder(steps=steps)
