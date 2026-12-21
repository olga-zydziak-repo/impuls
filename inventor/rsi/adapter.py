"""Opaque board adapter and operator telemetry registry for inventor/rsi/.

Routes every physical simulation strictly through RsiBudgetedSimulator via the
shared TaskBoardAdapter gateway in inventor/adapter.py, and never exposes
semantic task identifiers or round names to search, compilation, or heuristics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from inventor.adapter import TaskBoardAdapter
from judges.noga02_rsi_judge import RsiBudgetedSimulator, RsiTaskHandle
from sim.grid import Circuit, Coord, PhysicsConfig, SimulationResult


@dataclass
class RsiOperatorStats:
    """Per-operator effectiveness and pruning telemetry across contexts."""

    name: str
    kind: str = "primitive"  # "primitive", "raw_subgraph", "compiled_motif"
    generation: int = 0
    attempts: int = 0
    calls_spent: int = 0
    improvements: int = 0
    solves: int = 0
    tasks_tried: int = 0
    pruned: bool = False
    prune_reason: str = ""
    context_stats: dict[tuple[int, int], list[int]] = field(default_factory=dict)

    @property
    def success_rate(self) -> float:
        return self.improvements / self.attempts if self.attempts > 0 else 0.0

    @property
    def utility_per_call(self) -> float:
        return (self.improvements + 4.0 * self.solves) / max(1, self.calls_spent)

    def clone(self) -> RsiOperatorStats:
        return RsiOperatorStats(
            name=self.name,
            kind=self.kind,
            generation=self.generation,
            attempts=self.attempts,
            calls_spent=self.calls_spent,
            improvements=self.improvements,
            solves=self.solves,
            tasks_tried=self.tasks_tried,
            pruned=self.pruned,
            prune_reason=self.prune_reason,
            context_stats={k: list(v) for k, v in self.context_stats.items()},
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "generation": self.generation,
            "attempts": self.attempts,
            "calls_spent": self.calls_spent,
            "improvements": self.improvements,
            "solves": self.solves,
            "tasks_tried": self.tasks_tried,
            "success_rate": round(self.success_rate, 4),
            "utility_per_call": round(self.utility_per_call, 5),
            "pruned": self.pruned,
            "prune_reason": self.prune_reason,
            "context_stats": {
                f"{k[0]}in_{k[1]}out": {
                    "attempts": v[0],
                    "calls_spent": v[1],
                    "improvements": v[2],
                    "solves": v[3],
                }
                for k, v in sorted(self.context_stats.items())
            },
        }


@dataclass
class RsiOperatorRegistry:
    """Tracks primitive, raw-subgraph, and compiled-motif operators and pruning state."""

    stats: dict[str, RsiOperatorStats] = field(default_factory=dict)

    def register(
        self,
        name: str,
        *,
        kind: str = "primitive",
        generation: int = 0,
    ) -> RsiOperatorStats:
        if name not in self.stats:
            self.stats[name] = RsiOperatorStats(name=name, kind=kind, generation=generation)
        return self.stats[name]

    def record(
        self,
        name: str,
        *,
        calls_spent: int,
        improved: bool,
        solved: bool = False,
        context: tuple[int, int] | None = None,
    ) -> None:
        entry = self.register(name)
        entry.attempts += 1
        entry.calls_spent += max(0, int(calls_spent))
        if improved:
            entry.improvements += 1
        if solved:
            entry.solves += 1
        if context is not None:
            bucket = entry.context_stats.setdefault(context, [0, 0, 0, 0])
            bucket[0] += 1
            bucket[1] += max(0, int(calls_spent))
            if improved:
                bucket[2] += 1
            if solved:
                bucket[3] += 1

    def mark_task_tried(self, names: Sequence[str]) -> None:
        for name in names:
            if name in self.stats:
                self.stats[name].tasks_tried += 1

    def mark_pruned(self, name: str, reason: str) -> None:
        if name in self.stats:
            self.stats[name].pruned = True
            self.stats[name].prune_reason = reason

    def active_names(self, kind: str | None = None) -> list[str]:
        return [
            name
            for name, st in self.stats.items()
            if not st.pruned and (kind is None or st.kind == kind)
        ]

    def clone(self) -> RsiOperatorRegistry:
        return RsiOperatorRegistry(
            stats={name: st.clone() for name, st in self.stats.items()}
        )

    def to_dict(self) -> dict[str, dict[str, Any]]:
        return {name: st.to_dict() for name, st in sorted(self.stats.items())}


class RsiBoardAdapter:
    """Opaque environment wrapper enforcing paid evaluation and zero semantic leakage."""

    def __init__(
        self,
        handle: RsiTaskHandle,
        budgeted_sim: RsiBudgetedSimulator,
    ) -> None:
        self._handle = handle
        self._budgeted_sim = budgeted_sim
        self._sim_gateway = TaskBoardAdapter(handle, budgeted_sim)  # type: ignore[arg-type]
        self._n_cases = len(handle.public_inputs)
        self._case_evals: list[int] = [0] * self._n_cases
        self._case_early_stops: list[int] = [0] * self._n_cases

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
    def context(self) -> tuple[int, int]:
        return (len(self._handle.inputs), len(self._handle.outputs))

    @property
    def num_public_cases(self) -> int:
        return self._n_cases

    @property
    def public_inputs(self) -> tuple[dict[str, tuple[int, ...]], ...]:
        return self._handle.public_inputs

    @property
    def sim_calls(self) -> int:
        return self._budgeted_sim.sim_calls

    @property
    def max_sim_calls(self) -> int:
        return self._budgeted_sim.max_sim_calls

    @property
    def remaining_calls(self) -> int:
        return self._budgeted_sim.remaining_calls

    @property
    def case_evals(self) -> tuple[int, ...]:
        return tuple(self._case_evals)

    @property
    def case_early_stops(self) -> tuple[int, ...]:
        return tuple(self._case_early_stops)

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
        """Execute one strictly budgeted physical simulation via RsiBudgetedSimulator."""
        return self._sim_gateway.run_sim(
            circuit, input_signals=input_signals, record_frames=record_frames
        )

    def probe_case(
        self,
        circuit: Circuit,
        case_index: int,
    ) -> tuple[SimulationResult, bool, float, dict[str, tuple[int, ...]]]:
        """Run one budgeted probe on public_inputs[case_index]."""
        res, passed, acc, viable = self._budgeted_sim.probe_case(circuit, case_index)
        self._case_evals[case_index] += 1
        if not passed:
            self._case_early_stops[case_index] += 1
        return res, passed, acc, viable

    def evaluate_public(
        self,
        circuit: Circuit,
        case_order: Sequence[int] | None = None,
        *,
        early_stop: bool = True,
    ) -> tuple[bool, float, dict[str, Any]]:
        """Evaluate circuit on public_inputs through RsiBudgetedSimulator."""
        passed, acc, details = self._budgeted_sim.evaluate_public(
            circuit, case_order=case_order, early_stop=early_stop
        )
        order = details.get("case_order", tuple(range(self._n_cases)))
        n_eval = int(details.get("cases_evaluated", 0))
        for idx in order[:n_eval]:
            self._case_evals[idx] += 1
        stopped_case = details.get("early_stopped_at_case")
        if stopped_case is not None:
            self._case_early_stops[int(stopped_case)] += 1
        return passed, acc, details
