"""Impuls R0 deterministic discrete-circuit simulator."""

from sim.grid import (
    DEFAULT_HEIGHT,
    DEFAULT_STEPS,
    DEFAULT_WIDTH,
    ORTHOGONAL_DELTAS,
    Circuit,
    Coord,
    Edge,
    PhysicsConfig,
    SimulationResult,
    simulate_bitboard,
    simulate_reference,
)
from sim.presets import (
    PresetSpec,
    build_eksploracja_inhibit_clear,
    build_rys1_zegar_pamiec,
    build_str4_dwie_petle,
    get_preset,
    list_presets,
)

__all__ = [
    "DEFAULT_HEIGHT",
    "DEFAULT_STEPS",
    "DEFAULT_WIDTH",
    "ORTHOGONAL_DELTAS",
    "Circuit",
    "Coord",
    "Edge",
    "PhysicsConfig",
    "PresetSpec",
    "SimulationResult",
    "build_eksploracja_inhibit_clear",
    "build_rys1_zegar_pamiec",
    "build_str4_dwie_petle",
    "get_preset",
    "list_presets",
    "simulate_bitboard",
    "simulate_reference",
]
