"""Dynamic operator library populated strictly through autonomous discovery."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

from sim.grid import Coord, Edge


@dataclass
class RawTraceEntry:
    """Raw subgraph + impulse response kept by B1_RawTraceLib (linear GF(2) predictor only)."""

    edges: frozenset[Edge]
    in_anchor: Coord
    out_anchor: Coord
    impulse_response: tuple[int, ...]
    first_delay: int

    def predict_linear(self, stream: Sequence[int]) -> list[int]:
        steps = len(stream)
        h = self.impulse_response
        out = [0] * steps
        active_h = [tau for tau, bit in enumerate(h) if bit]
        for t, bit in enumerate(stream):
            if not bit:
                continue
            for tau in active_h:
                dst = t + tau
                if dst < steps:
                    out[dst] ^= 1
        return out


@dataclass
class MemoryBrick:
    """Relocatable loop-memory operator exapted via Berlekamp-Massey + Hankel GF(2) rank audit."""

    period: int
    hankel_rank: int
    superposition_verified: bool
    cycle_edges: tuple[Edge, ...]
    data_in_cell: Coord
    data_out_cell: Coord
    loop_gate_cells: tuple[Coord, ...]
    hankel_matrix: tuple[tuple[int, ...], ...]
    hankel_inverse: tuple[tuple[int, ...], ...]

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "kind": "MemoryBrick",
            "period": self.period,
            "hankel_rank": self.hankel_rank,
            "superposition_verified": self.superposition_verified,
            "cycle_length": len(self.cycle_edges),
            "loop_gate_count": len(self.loop_gate_cells),
        }


@dataclass
class InhibitBrick:
    """Relocatable nonlinear INHIBIT gate (X AND NOT Y) extracted from residual collision r(t)."""

    truth_table: dict[str, int]  # keys "00", "10", "01", "11"
    hub_cell: Coord
    data_edge: Edge
    block_edges: tuple[Edge, Edge]
    residual_spikes: int
    probe_delay_offset: int

    def matches_inhibit(self) -> bool:
        return (
            self.truth_table.get("00") == 0
            and self.truth_table.get("10") == 1
            and self.truth_table.get("01") == 0
            and self.truth_table.get("11") == 0
        )

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "kind": "InhibitBrick",
            "truth_table": dict(self.truth_table),
            "residual_spikes": self.residual_spikes,
            "probe_delay_offset": self.probe_delay_offset,
            "verified_x_and_not_y": self.matches_inhibit(),
        }


@dataclass
class OperatorLibrary:
    """Starts strictly empty (len == 0) at the beginning of every seed."""

    raw_traces: list[RawTraceEntry] = field(default_factory=list)
    memory_bricks: dict[int, MemoryBrick] = field(default_factory=dict)
    inhibit_bricks: list[InhibitBrick] = field(default_factory=list)
    parametric_memory: bool = False

    def __len__(self) -> int:
        return len(self.raw_traces) + len(self.memory_bricks) + len(self.inhibit_bricks)

    def add_raw_trace(self, entry: RawTraceEntry) -> None:
        self.raw_traces.append(entry)

    def add_memory_brick(self, brick: MemoryBrick) -> None:
        self.memory_bricks[brick.period] = brick
        # Empirical generalization: once rank(H) == |C| is verified on >=2 distinct even cycle sizes,
        # the agent generalizes rectangular loop memory to arbitrary even periods L >= 4.
        even_verified = [
            p
            for p, b in self.memory_bricks.items()
            if p % 2 == 0 and b.hankel_rank == p and b.superposition_verified
        ]
        if len(even_verified) >= 2:
            self.parametric_memory = True

    def add_inhibit_brick(self, brick: InhibitBrick) -> None:
        if brick.matches_inhibit():
            self.inhibit_bricks.append(brick)

    def has_memory(self) -> bool:
        return len(self.memory_bricks) > 0

    def has_memory_ge6(self) -> bool:
        return any(
            b.hankel_rank >= 6 and b.superposition_verified
            for b in self.memory_bricks.values()
        )

    def has_inhibit(self) -> bool:
        return any(b.matches_inhibit() for b in self.inhibit_bricks)

    def supported_memory_periods(self) -> tuple[int, ...]:
        if not self.memory_bricks:
            return ()
        periods = set(self.memory_bricks.keys())
        if self.parametric_memory:
            periods.update({4, 6, 8, 10, 12, 14, 16})
        return tuple(sorted(periods))

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "total_entries": len(self),
            "raw_trace_count": len(self.raw_traces),
            "has_memory_ge6": self.has_memory_ge6(),
            "has_inhibit": self.has_inhibit(),
            "parametric_memory": self.parametric_memory,
            "supported_memory_periods": list(self.supported_memory_periods()),
            "memory_bricks": [
                self.memory_bricks[p].to_summary_dict() for p in sorted(self.memory_bricks)
            ],
            "inhibit_bricks": [b.to_summary_dict() for b in self.inhibit_bricks],
        }

    def to_viewer_bricks(self) -> list[dict[str, str]]:
        """Format autonomously discovered bricks for the Friendly Viewer library panel."""
        cards: list[dict[str, str]] = []
        if self.memory_bricks:
            periods_str = ", ".join(str(p) for p in sorted(self.memory_bricks))
            max_rank = max(b.hankel_rank for b in self.memory_bricks.values())
            gen_note = (
                " (uogólniono prawo rank(H)=|C| na parzyste pętle L)"
                if self.parametric_memory
                else ""
            )
            cards.append(
                {
                    "id": "discovered_memory_brick",
                    "title": f"Pamięć pętlowa (zweryfikowane L: {periods_str})",
                    "origin": f"Egzaptacja Hankela w Fazie I (max rank={max_rank})",
                    "rule_human": (
                        f"Autonomicznie odkryta pojemność stanowa z macierzy Hankela nad GF(2){gen_note}. "
                        "Wpisane bity krążą po pętli i dają się odtwarzać co L kroków."
                    ),
                }
            )
        if self.has_inhibit():
            cards.append(
                {
                    "id": "discovered_inhibit_brick",
                    "title": "Bramka INHIBIT (X AND NOT Y)",
                    "origin": "Ekstrakcja z anomalii rezydualnej r(t) w Fazie I",
                    "rule_human": (
                        "Autonomicznie zweryfikowana tabela prawdy (00->0, 10->1, 01->0, 11->0) "
                        "na węźle 3-wejściowym (1 ścieżka danych + 2 równe ścieżki blokujące)."
                    ),
                }
            )
        return cards
