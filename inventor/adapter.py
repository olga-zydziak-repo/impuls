"""Environment adapter and operator telemetry registry for inventor/ (RSI-ready)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from judges.noga01_hra_judge import BudgetedSimulator, TaskHandle
from sim.grid import Circuit, Coord, PhysicsConfig, SimulationResult


@dataclass
class OperatorStats:
    """Per-operator effectiveness counters (prepared as hooks for future NOGA_02_RSI)."""

    name: str
    attempts: int = 0
    improvements: int = 0
    calls_spent: int = 0

    @property
    def success_rate(self) -> float:
        return self.improvements / self.attempts if self.attempts > 0 else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "attempts": self.attempts,
            "improvements": self.improvements,
            "calls_spent": self.calls_spent,
            "success_rate": round(self.success_rate, 4),
        }


@dataclass
class OperatorRegistry:
    """Tracks registered search/synthesis operators and their runtime effectiveness."""

    stats: dict[str, OperatorStats] = field(default_factory=dict)

    def register(self, name: str) -> OperatorStats:
        if name not in self.stats:
            self.stats[name] = OperatorStats(name=name)
        return self.stats[name]

    def record(self, name: str, *, calls_spent: int, improved: bool) -> None:
        entry = self.register(name)
        entry.attempts += 1
        entry.calls_spent += calls_spent
        if improved:
            entry.improvements += 1

    def to_dict(self) -> dict[str, dict[str, Any]]:
        return {name: st.to_dict() for name, st in sorted(self.stats.items())}


class TaskBoardAdapter:
    """Opaque adapter wrapping TaskHandle and BudgetedSimulator.

    Never exposes semantic task identifiers or descriptions to search/discovery logic,
    and routes every physical simulation strictly through BudgetedSimulator.
    """

    def __init__(self, handle: TaskHandle, budgeted_sim: BudgetedSimulator) -> None:
        self._handle = handle
        self._budgeted_sim = budgeted_sim

    @property
    def width(self) -> int:
        return self._handle.width

    @property
    def height(self) -> int:
        return self._handle.height

    @property
    def steps(self) -> int:
        return self._handle.steps

    @property
    def inputs(self) -> dict[str, Coord]:
        return dict(self._handle.inputs)

    @property
    def outputs(self) -> dict[str, Coord]:
        return dict(self._handle.outputs)

    @property
    def input_ports(self) -> tuple[str, ...]:
        return tuple(self._handle.inputs.keys())

    @property
    def output_ports(self) -> tuple[str, ...]:
        return tuple(self._handle.outputs.keys())

    @property
    def public_cases(self) -> tuple[dict[str, Any], ...]:
        return self._handle.public_cases

    @property
    def sim_calls(self) -> int:
        return self._budgeted_sim.sim_calls

    @property
    def max_sim_calls(self) -> int:
        return self._budgeted_sim.max_sim_calls

    @property
    def remaining_calls(self) -> int:
        return self._budgeted_sim.remaining_calls

    def empty_circuit(self) -> Circuit:
        return Circuit(
            width=self._handle.width,
            height=self._handle.height,
            physics=PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal"),
            inputs=dict(self._handle.inputs),
            outputs=dict(self._handle.outputs),
        )

    def run_sim(
        self,
        circuit: Circuit,
        input_signals: Mapping[str, Sequence[int]] | None = None,
        *,
        record_frames: bool = False,
    ) -> SimulationResult:
        """Execute one strictly budgeted physical simulation via BudgetedSimulator."""
        return self._budgeted_sim.simulate(
            circuit, input_signals=input_signals, record_frames=record_frames
        )

    def evaluate_public(
        self,
        circuit: Circuit,
        *,
        early_stop: bool = True,
    ) -> tuple[bool, float, dict[str, Any]]:
        """Evaluate circuit on public_cases through BudgetedSimulator."""
        return self._budgeted_sim.evaluate_public(circuit, early_stop=early_stop)

    def check_case_set(
        self,
        cases: Sequence[Mapping[str, Any]],
        outputs_per_case: Sequence[Mapping[str, Sequence[int]]],
    ) -> tuple[bool, float, dict[str, Any]]:
        """Invoke the public judge predicate on any output trajectories."""
        return self._handle.check_case_set(cases, outputs_per_case)
