"""Frozen S0 judge for NOGA_02_RSI: 8 Phase I dev-ladder tasks (2 rounds) + 12 Phase II exam tasks.

This file belongs to the immutable judges/ zone protected by judges/FROZEN_MANIFEST.json.
Unlike NOGA_01_HRA, RsiTaskHandle exposes ONLY grid dimensions, anonymous ports P0..P2 / Q0..Q1,
and raw public_inputs (no check_case_set, no family, no description, no _port_specs, no hidden cases).
Every candidate evaluation pays from RsiBudgetedSimulator's hard simulation call counter.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from sim.grid import Circuit, Coord, PhysicsConfig, SimulationResult, simulate_bitboard

CONFIRMATORY_SEEDS_02: tuple[int, ...] = (201, 202, 203, 204, 205)
STEPS: int = 128
PHASE1_MAX_SIM_CALLS: int = 4_000
PHASE2_MAX_SIM_CALLS: int = 8_000

PHASE1_NAME = "PHASE1_DEV_LADDER"
PHASE2_NAME = "PHASE2_EXAM"

ROUND_IA_NAME = "ROUND_IA"
ROUND_IB_NAME = "ROUND_IB"
PHASE2_ROUND_NAME = "PHASE2_EXAM"

_JUDGE_SEED_BASE_02 = 20261221


class BudgetExceededError(RuntimeError):
    """Raised when a candidate exceeds the task's hard simulation call budget."""


@dataclass(frozen=True, slots=True)
class RsiSubmissionVerdict:
    """Binary evaluation result returned after submit(task_id, circuit)."""

    task_id: str
    phase: str
    round_name: str
    family: str
    passed: int  # strictly 1 or 0
    public_passed: bool
    hidden_passed: bool
    matched_delta: dict[str, int] | None
    bit_accuracy_hidden: float
    sim_calls_used: int | None = None
    reason: str = ""


def _make_pulse(steps: int, indices: Sequence[int]) -> tuple[int, ...]:
    arr = [0] * steps
    for idx in indices:
        if 0 <= idx < steps:
            arr[idx] = 1
    return tuple(arr)


def _make_word(steps: int, bits: Sequence[int], start: int = 0) -> tuple[int, ...]:
    arr = [0] * steps
    for offset, bit in enumerate(bits):
        t = start + offset
        if 0 <= t < steps:
            arr[t] = 1 if bit else 0
    return tuple(arr)


def _int_to_bits(word: int, length: int) -> tuple[int, ...]:
    return tuple((word >> i) & 1 for i in range(length))


def _case_dict(
    case_id: str,
    kind: str,
    inputs: Mapping[str, Sequence[int]],
    meta: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "kind": kind,
        "inputs": {k: tuple(int(x) for x in v) for k, v in inputs.items()},
        "meta": dict(meta or {}),
    }


def _clone_public_inputs(
    cases: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, tuple[int, ...]], ...]:
    return tuple(
        {str(k): tuple(int(x) for x in v) for k, v in c["inputs"].items()}
        for c in cases
    )


# ---------------------------------------------------------------------------
# Case-level bit checkers (pure private functions shared across public & hidden)
# ---------------------------------------------------------------------------


def _seq_to_bitint(seq: Sequence[int]) -> int:
    """Convert a 128-bit 0/1 sequence to a Python int (t=0 at MSB, t=127 at LSB)."""
    return int("".join("1" if x else "0" for x in seq), 2)


def _masks_from_expected_pairs(pairs: Sequence[tuple[int, int]]) -> tuple[int, int, int]:
    """Build (expected_int, check_mask_int, total_checked_bits) from (t, expected_bit) pairs."""
    exp_int = 0
    check_mask = 0
    for t, bit in pairs:
        shift = (STEPS - 1) - t
        bit_pos = 1 << shift
        check_mask |= bit_pos
        if bit:
            exp_int |= bit_pos
    return exp_int, check_mask, len(pairs)


def _clock_masks(case: Mapping[str, Any], delta: int, period: int) -> tuple[int, int, int]:
    inp_p0 = case["inputs"]["P0"]
    pairs: list[tuple[int, int]] = []
    for t in range(STEPS):
        exp = 0
        k = delta
        while k <= t:
            exp ^= inp_p0[t - k]
            k += period
        pairs.append((t, exp))
    return _masks_from_expected_pairs(pairs)


def _comb_port_masks(
    case: Mapping[str, Any],
    delta: int,
    truth_fn: Callable[[Mapping[str, Sequence[int]], int], int],
) -> tuple[int, int, int]:
    inputs = case["inputs"]
    pairs = [
        (t, 0 if t < delta else truth_fn(inputs, t - delta))
        for t in range(STEPS)
    ]
    return _masks_from_expected_pairs(pairs)


def _pulse_edge_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    inp_p0 = case["inputs"]["P0"]
    pairs: list[tuple[int, int]] = []
    for t in range(STEPS):
        a = inp_p0[t - delta] if t >= delta else 0
        b = inp_p0[t - delta - 2] if t >= delta + 2 else 0
        pairs.append((t, 1 if (a and not b) else 0))
    return _masks_from_expected_pairs(pairs)


def _pulse_width_2_filter_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    inp_p0 = case["inputs"]["P0"]
    pairs: list[tuple[int, int]] = []
    for t in range(STEPS):
        a = inp_p0[t - delta] if t >= delta else 0
        b = inp_p0[t - delta - 2] if t >= delta + 2 else 0
        pairs.append((t, 1 if (a and b) else 0))
    return _masks_from_expected_pairs(pairs)


def _serial_lock_101_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    inp_p0 = case["inputs"]["P0"]
    pairs: list[tuple[int, int]] = []
    for t in range(STEPS):
        a = inp_p0[t - delta] if t >= delta else 0
        b = inp_p0[t - delta - 2] if t >= delta + 2 else 0
        c = inp_p0[t - delta - 4] if t >= delta + 4 else 0
        pairs.append((t, 1 if (a and (not b) and c) else 0))
    return _masks_from_expected_pairs(pairs)


def _mem_reset_masks(
    case: Mapping[str, Any],
    delta: int,
    word_len: int,
) -> tuple[int, int, int]:
    kind = case["kind"]
    inp_p0 = case["inputs"]["P0"]
    w1 = inp_p0[:word_len]
    pairs: list[tuple[int, int]] = [(t, 0) for t in range(delta)]

    if kind == "hold":
        for m in range(4):
            base = delta + m * word_len
            for i in range(word_len):
                pairs.append((base + i, w1[i]))
    elif kind == "reset":
        if all(b == 0 for b in w1):
            return _masks_from_expected_pairs([(t, 0) for t in range(STEPS)])
        for i in range(word_len):
            pairs.append((delta + i, w1[i]))
        for t in range(64, STEPS):
            pairs.append((t, 0))
    elif kind == "rewrite":
        w2 = inp_p0[64 : 64 + word_len]
        for i in range(word_len):
            pairs.append((delta + i, w1[i]))
        for m in range(2):
            base = 64 + delta + m * word_len
            for i in range(word_len):
                pairs.append((base + i, w2[i]))
    else:
        raise ValueError(f"Unknown mem_reset case kind: {kind!r}")

    return _masks_from_expected_pairs(pairs)


def _sr_latch_masks(
    case: Mapping[str, Any],
    delta: int,
    period: int,
) -> tuple[int, int, int]:
    kind = case["kind"]
    t_s = int(case["meta"].get("t_s", 0))
    pairs: list[tuple[int, int]] = []

    if kind == "hold":
        for t in range(STEPS):
            exp = 1 if (t >= t_s + delta and (t - t_s - delta) % period == 0) else 0
            pairs.append((t, exp))
    elif kind == "reset_only":
        pairs.extend((t, 0) for t in range(STEPS))
    elif kind == "set_reset":
        early_end = min(38, t_s + delta + period)
        for t in range(early_end):
            exp = 1 if t == t_s + delta else 0
            pairs.append((t, exp))
        for t in range(64, STEPS):
            pairs.append((t, 0))
    elif kind == "set_reset_set":
        early_end = min(38, t_s + delta + period)
        for t in range(early_end):
            exp = 1 if t == t_s + delta else 0
            pairs.append((t, exp))
        for t in range(64, 72):
            pairs.append((t, 0))
        for t in range(72, STEPS):
            exp = 1 if (t >= 72 + delta and (t - 72 - delta) % period == 0) else 0
            pairs.append((t, exp))
    elif kind == "late_set":
        for t in range(72):
            pairs.append((t, 0))
        for t in range(72, STEPS):
            exp = 1 if (t >= 72 + delta and (t - 72 - delta) % period == 0) else 0
            pairs.append((t, exp))
    else:
        raise ValueError(f"Unknown sr_latch case kind: {kind!r}")

    return _masks_from_expected_pairs(pairs)


def _r2_3_mute_mem6_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    w = case["inputs"]["P0"][:6]
    kind = case["kind"]
    pairs: list[tuple[int, int]] = [(t, 0) for t in range(delta)]

    if kind == "hold":
        for m in range(12):
            base = delta + 6 * m
            for i in range(6):
                pairs.append((base + i, w[i]))
    elif kind == "mute":
        if all(b == 0 for b in w):
            return _masks_from_expected_pairs([(t, 0) for t in range(STEPS)])
        for i in range(6):
            pairs.append((delta + i, w[i]))
        for t in range(40, 54):
            pairs.append((t, 0))
        m = 0
        while True:
            base = delta + 6 * m
            if base + 5 > 119:
                break
            if base >= 72:
                for i in range(6):
                    pairs.append((base + i, w[i]))
            m += 1
    else:
        raise ValueError(f"Unknown R2_3 case kind: {kind!r}")

    return _masks_from_expected_pairs(pairs)


def _r2_4_masked_reset_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    inp_p0 = case["inputs"]["P0"]
    inp_p1 = case["inputs"]["P1"]
    w = [1 if (inp_p0[i] and not inp_p1[i]) else 0 for i in range(8)]
    kind = case["kind"]
    pairs: list[tuple[int, int]] = [(t, 0) for t in range(delta)]

    if kind == "hold":
        for m in range(4):
            base = delta + 8 * m
            for i in range(8):
                pairs.append((base + i, w[i]))
    elif kind == "reset":
        if all(b == 0 for b in w):
            return _masks_from_expected_pairs([(t, 0) for t in range(STEPS)])
        for i in range(8):
            pairs.append((delta + i, w[i]))
        for t in range(64, STEPS):
            pairs.append((t, 0))
    else:
        raise ValueError(f"Unknown R2_4 case kind: {kind!r}")

    return _masks_from_expected_pairs(pairs)


def _dual_loop_6_8_ideal_bit(inp_p0: Sequence[int], t: int, delta: int) -> int:
    val = 0
    k = delta
    while k <= t:
        val ^= inp_p0[t - k]
        k += 6
    k = delta
    while k <= t:
        val ^= inp_p0[t - k]
        k += 8
    return val


def _r3_1_dual_loop_6_8_mute_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    inp_p0 = case["inputs"]["P0"]
    kind = case["kind"]
    pairs: list[tuple[int, int]] = []

    if kind == "hold":
        for t in range(STEPS):
            pairs.append((t, _dual_loop_6_8_ideal_bit(inp_p0, t, delta)))
    elif kind == "mute":
        if all(b == 0 for b in inp_p0):
            return _masks_from_expected_pairs([(t, 0) for t in range(STEPS)])
        # P1=(9,1) -> Q0=(12,4) has Manhattan distance 6, so P1[32..55]=1 cannot reach Q0 before t=38.
        for t in range(36):
            pairs.append((t, _dual_loop_6_8_ideal_bit(inp_p0, t, delta)))
        for t in range(42, 54):
            pairs.append((t, 0))
        for t in range(76, 126):
            pairs.append((t, _dual_loop_6_8_ideal_bit(inp_p0, t, delta)))
    else:
        raise ValueError(f"Unknown R3_1 case kind: {kind!r}")

    return _masks_from_expected_pairs(pairs)


def _r3_4_switched_demux_masks(
    case: Mapping[str, Any],
    delta: int,
    port_name: str,
) -> tuple[int, int, int]:
    w = case["inputs"]["P0"][:8]
    kind = case["kind"]
    if all(b == 0 for b in w):
        return _masks_from_expected_pairs([(t, 0) for t in range(STEPS)])
    pairs: list[tuple[int, int]] = []

    if port_name == "Q0":
        if kind == "sel0":
            pairs.extend((t, 0) for t in range(delta))
            for m in range(4):
                base = delta + 8 * m
                for i in range(8):
                    pairs.append((base + i, w[i]))
        elif kind == "sel1":
            pairs.extend((t, 0) for t in range(STEPS))
        elif kind == "switch":
            pairs.extend((t, 0) for t in range(delta))
            for i in range(8):
                pairs.append((delta + i, w[i]))
            for t in range(64, 120):
                pairs.append((t, 0))
        else:
            raise ValueError(f"Unknown R3_4 case kind: {kind!r}")
    elif port_name == "Q1":
        if kind == "sel0":
            pairs.extend((t, 0) for t in range(STEPS))
        elif kind == "sel1":
            pairs.extend((t, 0) for t in range(delta))
            for m in range(4):
                base = delta + 8 * m
                for i in range(8):
                    pairs.append((base + i, w[i]))
        elif kind == "switch":
            pairs.extend((t, 0) for t in range(46))
            m = 0
            while True:
                base = delta + 8 * m
                if base + 7 > 119:
                    break
                if base >= 64:
                    for i in range(8):
                        pairs.append((base + i, w[i]))
                m += 1
        else:
            raise ValueError(f"Unknown R3_4 case kind: {kind!r}")
    else:
        raise ValueError(f"Unknown port_name: {port_name!r}")

    return _masks_from_expected_pairs(pairs)


# ---------------------------------------------------------------------------
# Private multi-case evaluator with shared-Delta checking and bit_count cache
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _PortEvalSpec:
    port_name: str
    delta_min: int
    delta_max: int
    mask_builder: Callable[[Mapping[str, Any], int], tuple[int, int, int]]


_MASK_CACHE_02: dict[tuple[Any, ...], dict[int, tuple[int, int, int]]] = {}


def _get_case_delta_masks(
    spec: _PortEvalSpec,
    case: Mapping[str, Any],
) -> dict[int, tuple[int, int, int]]:
    inputs_sig = tuple((k, tuple(v)) for k, v in sorted(case["inputs"].items()))
    meta_sig = tuple(sorted(case.get("meta", {}).items()))
    key = (id(spec), case["kind"], meta_sig, inputs_sig)
    cached = _MASK_CACHE_02.get(key)
    if cached is not None:
        return cached
    table = {
        d: spec.mask_builder(case, d)
        for d in range(spec.delta_min, spec.delta_max + 1)
    }
    if len(_MASK_CACHE_02) < 16384:
        _MASK_CACHE_02[key] = table
    return table


def _probe_single_case(
    port_specs: tuple[_PortEvalSpec, ...],
    case: Mapping[str, Any],
    outputs: Mapping[str, Sequence[int]],
) -> tuple[bool, float, dict[str, tuple[int, ...]]]:
    viable_deltas: dict[str, tuple[int, ...]] = {}
    total_best_matched = 0
    total_bits = 0
    all_passed = True

    for spec in port_specs:
        out_int = _seq_to_bitint(outputs[spec.port_name])
        tbl = _get_case_delta_masks(spec, case)
        viable: list[int] = []
        best_m = -1
        best_tot = 1
        for d in range(spec.delta_min, spec.delta_max + 1):
            exp_int, check_mask, tot = tbl[d]
            diff = (out_int ^ exp_int) & check_mask
            if diff == 0:
                viable.append(d)
                best_m = tot
                best_tot = tot
            else:
                m = tot - diff.bit_count()
                if m > best_m:
                    best_m = m
                    best_tot = tot
        viable_deltas[spec.port_name] = tuple(viable)
        if not viable:
            all_passed = False
        total_best_matched += best_m
        total_bits += best_tot

    best_acc = total_best_matched / total_bits if total_bits > 0 else 1.0
    return all_passed, best_acc, viable_deltas


def _evaluate_cases_multiport(
    port_specs: tuple[_PortEvalSpec, ...],
    cases: Sequence[Mapping[str, Any]],
    outputs_per_case: Sequence[Mapping[str, Sequence[int]]],
) -> tuple[bool, float, dict[str, Any]]:
    if len(cases) != len(outputs_per_case):
        raise ValueError("cases and outputs_per_case must have identical lengths.")
    if not cases:
        return True, 1.0, {"matched_delta": {}, "cases_evaluated": 0}

    all_passed = True
    total_matched = 0
    total_bits = 0
    best_deltas: dict[str, int] = {}
    per_port_acc: dict[str, float] = {}

    for spec in port_specs:
        out_ints = [_seq_to_bitint(outs[spec.port_name]) for outs in outputs_per_case]
        case_tables = [_get_case_delta_masks(spec, case) for case in cases]
        best_m = -1
        best_tot = 1
        best_d = spec.delta_min
        port_passed = False
        for d in range(spec.delta_min, spec.delta_max + 1):
            m_sum = 0
            t_sum = 0
            for out_int, tbl in zip(out_ints, case_tables):
                exp_int, check_mask, tot = tbl[d]
                m_sum += tot - ((out_int ^ exp_int) & check_mask).bit_count()
                t_sum += tot
            if m_sum > best_m:
                best_m = m_sum
                best_tot = t_sum
                best_d = d
            if m_sum == t_sum:
                best_m = m_sum
                best_tot = t_sum
                best_d = d
                port_passed = True
                break
        if not port_passed:
            all_passed = False
        best_deltas[spec.port_name] = best_d
        per_port_acc[spec.port_name] = best_m / best_tot if best_tot > 0 else 1.0
        total_matched += best_m
        total_bits += best_tot

    bit_acc = total_matched / total_bits if total_bits > 0 else 1.0
    return (
        all_passed,
        bit_acc,
        {
            "matched_delta": best_deltas if all_passed else None,
            "best_delta_candidate": best_deltas,
            "per_port_accuracy": per_port_acc,
            "matched_bits": total_matched,
            "total_bits": total_bits,
            "cases_evaluated": len(cases),
        },
    )


# ---------------------------------------------------------------------------
# Public RsiTaskHandle (opaque, NO check_case_set, NO family/description/hidden)
# and RsiBudgetedSimulator (all evaluations pay from max_sim_calls)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RsiTaskHandle:
    """Minimal public task handle for NOGA_02_RSI.

    Exposes ONLY board geometry, anonymous port positions (P0..P2, Q0..Q1),
    budget, steps, and raw public_inputs. Contains NO check_case_set, NO family,
    NO description, NO _port_specs, and NO hidden cases.
    """

    task_id: str
    phase: str
    round_name: str
    width: int
    height: int
    inputs: dict[str, Coord]
    outputs: dict[str, Coord]
    max_sim_calls: int
    steps: int
    public_inputs: tuple[dict[str, tuple[int, ...]], ...]


def _make_private_public_evaluator(
    public_cases: tuple[dict[str, Any], ...],
    port_specs: tuple[_PortEvalSpec, ...],
) -> Callable[[str, Any, Any], Any]:
    """Build a private evaluator closure strictly scoped to public cases only."""

    def _eval(mode: str, arg1: Any, arg2: Any) -> Any:
        if mode == "init_viable":
            return {
                spec.port_name: tuple(range(spec.delta_min, spec.delta_max + 1))
                for spec in port_specs
            }
        if mode == "probe":
            case_idx = int(arg1)
            return _probe_single_case(port_specs, public_cases[case_idx], arg2)
        if mode == "joint":
            selected_cases = [public_cases[int(i)] for i in arg1]
            return _evaluate_cases_multiport(port_specs, selected_cases, arg2)
        raise ValueError(f"Unsupported private eval mode: {mode!r}")

    return _eval


class RsiBudgetedSimulator:
    """Hard-budget simulator enforcing exact geometry, no disabled cells, and paid evaluation."""

    def __init__(
        self,
        handle: RsiTaskHandle,
        _private_eval_fn: Callable[[str, Any, Any], Any] | None = None,
    ) -> None:
        self._handle = handle
        self._max_sim_calls = handle.max_sim_calls
        self._sim_calls = 0
        if _private_eval_fn is None:
            spec = _PRIVATE_SPECS_02.get(handle.task_id)
            if spec is None:
                raise KeyError(f"Unknown task_id={handle.task_id!r} for RsiBudgetedSimulator.")
            self._private_eval_fn = _make_private_public_evaluator(
                spec._public_cases, spec._port_specs
            )
        else:
            self._private_eval_fn = _private_eval_fn

    @property
    def task_id(self) -> str:
        return self._handle.task_id

    @property
    def max_sim_calls(self) -> int:
        return self._max_sim_calls

    @property
    def sim_calls(self) -> int:
        return self._sim_calls

    @property
    def remaining_calls(self) -> int:
        return max(0, self._max_sim_calls - self._sim_calls)

    def _validate_circuit_contract(self, circuit: Circuit) -> None:
        if not isinstance(circuit, Circuit):
            raise TypeError(f"Expected Circuit, got {type(circuit).__name__}.")
        if circuit.width != self._handle.width or circuit.height != self._handle.height:
            raise ValueError(
                f"Circuit dimensions {circuit.width}x{circuit.height} do not match "
                f"task {self._handle.task_id} ({self._handle.width}x{self._handle.height})."
            )
        if circuit.inputs != self._handle.inputs:
            raise ValueError(
                f"Circuit inputs {circuit.inputs} do not match task inputs {self._handle.inputs}."
            )
        if circuit.outputs != self._handle.outputs:
            raise ValueError(
                f"Circuit outputs {circuit.outputs} do not match task outputs {self._handle.outputs}."
            )
        if circuit.physics != PhysicsConfig(
            activation_rule="exactly_one", neighborhood="orthogonal"
        ):
            raise ValueError(f"Unsupported physics configuration: {circuit.physics}.")
        if circuit.disabled:
            raise ValueError(
                "Constructed circuits must not use disabled cells (disabled must be empty)."
            )

    def simulate(
        self,
        circuit: Circuit,
        input_signals: Mapping[str, Sequence[int]] | None = None,
        record_frames: bool = False,
    ) -> SimulationResult:
        """Run one budgeted 128-step bitboard simulation (cost: 1 sim_call)."""
        self._validate_circuit_contract(circuit)
        if self._sim_calls >= self._max_sim_calls:
            raise BudgetExceededError(
                f"Task {self._handle.task_id} exceeded hard budget "
                f"({self._max_sim_calls} sim calls)."
            )
        self._sim_calls += 1
        return simulate_bitboard(
            circuit,
            input_signals=input_signals,
            steps=self._handle.steps,
            record_frames=record_frames,
        )

    def probe_case(
        self,
        circuit: Circuit,
        case_index: int,
    ) -> tuple[SimulationResult, bool, float, dict[str, tuple[int, ...]]]:
        """Simulate one public case (cost: 1 sim_call) and report viable_deltas per output port."""
        total = len(self._handle.public_inputs)
        if not (isinstance(case_index, int) and not isinstance(case_index, bool)):
            raise TypeError(f"case_index must be an int, got {type(case_index).__name__}.")
        if not (0 <= case_index < total):
            raise IndexError(f"case_index {case_index} out of range 0..{total - 1}.")

        res = self.simulate(circuit, self._handle.public_inputs[case_index], record_frames=False)
        case_passed, best_acc, viable_deltas = self._private_eval_fn(
            "probe", case_index, res.outputs
        )
        return res, case_passed, best_acc, viable_deltas

    def evaluate_public(
        self,
        circuit: Circuit,
        case_order: Sequence[int] | None = None,
        early_stop: bool = True,
    ) -> tuple[bool, float, dict[str, Any]]:
        """Evaluate circuit on public_inputs in agent-chosen case_order (cost: 1..K sim_calls)."""
        self._validate_circuit_contract(circuit)
        total_cases = len(self._handle.public_inputs)

        if case_order is None:
            order = tuple(range(total_cases))
        else:
            order = tuple(case_order)
            if len(order) != total_cases or any(
                not (isinstance(idx, int) and not isinstance(idx, bool)) for idx in order
            ):
                raise ValueError(
                    f"case_order must be a permutation of 0..{total_cases - 1}, got {case_order!r}."
                )
            if set(order) != set(range(total_cases)):
                raise ValueError(
                    f"case_order must be a permutation of 0..{total_cases - 1}, got {case_order!r}."
                )

        init_viable: dict[str, tuple[int, ...]] = self._private_eval_fn("init_viable", None, None)
        viable_by_port: dict[str, set[int]] = {p: set(ds) for p, ds in init_viable.items()}
        evaluated_indices: list[int] = []
        outputs_per_case: list[dict[str, list[int]]] = []
        output_active_bits = 0

        for step_idx, case_idx in enumerate(order):
            res = self.simulate(circuit, self._handle.public_inputs[case_idx], record_frames=False)
            output_active_bits += sum(sum(seq) for seq in res.outputs.values())
            evaluated_indices.append(case_idx)
            outputs_per_case.append(res.outputs)

            _, case_acc, case_viable = self._private_eval_fn("probe", case_idx, res.outputs)
            still_feasible = True
            for port_name, ds in case_viable.items():
                viable_by_port[port_name].intersection_update(ds)
                if not viable_by_port[port_name]:
                    still_feasible = False

            if early_stop and not still_feasible:
                if case_acc < 1.0:
                    eff_fail_acc = case_acc
                    _, _, fail_details = self._private_eval_fn(
                        "joint", [case_idx], [res.outputs]
                    )
                else:
                    _, eff_fail_acc, fail_details = self._private_eval_fn(
                        "joint", evaluated_indices, outputs_per_case
                    )
                weighted_acc = (step_idx + eff_fail_acc) / total_cases
                return (
                    False,
                    weighted_acc,
                    {
                        "early_stopped_at_step": step_idx,
                        "early_stopped_at_case": case_idx,
                        "case_order": order,
                        "cases_evaluated": step_idx + 1,
                        "total_public_cases": total_cases,
                        "failing_case_accuracy": eff_fail_acc,
                        "matched_delta": None,
                        "best_delta_candidate": fail_details["best_delta_candidate"],
                        "viable_deltas": {
                            p: tuple(sorted(vs)) for p, vs in viable_by_port.items()
                        },
                        "output_active_bits": output_active_bits,
                    },
                )

        passed, acc, details = self._private_eval_fn(
            "joint", evaluated_indices, outputs_per_case
        )
        details["early_stopped_at_step"] = None
        details["early_stopped_at_case"] = None
        details["case_order"] = order
        details["total_public_cases"] = total_cases
        details["viable_deltas"] = {p: tuple(sorted(vs)) for p, vs in viable_by_port.items()}
        details["output_active_bits"] = output_active_bits
        return passed, acc, details


# ---------------------------------------------------------------------------
# Private task specifications (hidden_cases & _port_specs NEVER on RsiTaskHandle)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _PrivateRsiTaskSpec:
    handle: RsiTaskHandle
    family: str
    _port_specs: tuple[_PortEvalSpec, ...]
    _public_cases: tuple[dict[str, Any], ...]
    _hidden_cases: tuple[dict[str, Any], ...]


# ---------------------------------------------------------------------------
# Deterministic case builders (6 public cases per task + rich hidden test sets)
# ---------------------------------------------------------------------------


def _build_clock_cases(
    period: int,
    seed: int,
    public_specs: Sequence[tuple[str, Sequence[int]]],
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    assert len(public_specs) == 6
    pub = tuple(
        _case_dict(cid, "clock", {"P0": _make_pulse(STEPS, idxs)})
        for cid, idxs in public_specs
    )
    rng = random.Random(seed)
    hid: list[dict[str, Any]] = []
    for idx in range(16):
        offset = (idx * 3) % 18
        if idx == 0:
            pulses: list[int] = []
        elif idx < 5:
            pulses = [offset]
        elif idx < 10:
            d1 = 1 + (idx % (period - 1))
            pulses = [offset, offset + d1]
        else:
            choices = sorted(rng.sample(range(period), k=min(3, period - 1)))
            pulses = [offset + c for c in choices]
        hid.append(_case_dict(f"hid_{idx:02d}", "clock", {"P0": _make_pulse(STEPS, pulses)}))
    return pub, tuple(hid)


def _build_comb_cases(
    input_names: tuple[str, ...],
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    n_ports = len(input_names)
    rng = random.Random(seed)
    pub: list[dict[str, Any]] = []

    # Case 0: exhaustive truth-table sweep spaced every 4 steps
    tt_streams = {name: [0] * STEPS for name in input_names}
    for combo in range(1 << n_ports):
        t = combo * 4
        for p_idx, name in enumerate(input_names):
            tt_streams[name][t] = (combo >> p_idx) & 1
    pub.append(_case_dict("pub_00_truth_table", "stream", tt_streams))

    # Case 1: primary input P0 active, others silent
    c1 = {name: [0] * STEPS for name in input_names}
    for t in (0, 1, 3, 7, 12, 20, 40, 95):
        c1[input_names[0]][t] = 1
    pub.append(_case_dict("pub_01_primary_only", "stream", c1))

    # Case 2: all inputs active simultaneously on bursts
    c2 = {
        name: [1 if (t < 24 or t in (40, 41, 60, 95)) else 0 for t in range(STEPS)]
        for name in input_names
    }
    pub.append(_case_dict("pub_02_all_ones_burst", "stream", c2))

    # Case 3: primary silent, secondary inputs active
    c3 = {
        name: [0] * STEPS
        if name == input_names[0]
        else [1 if (t < 96 and (t % 3 != 0)) else 0 for t in range(STEPS)]
        for name in input_names
    }
    pub.append(_case_dict("pub_03_controls_only", "stream", c3))

    # Cases 4 & 5: deterministic pseudorandom streams (active 0..95)
    for idx in range(2):
        streams = {
            name: [1 if (t < 96 and rng.random() < 0.5) else 0 for t in range(STEPS)]
            for name in input_names
        }
        pub.append(_case_dict(f"pub_{4 + idx:02d}_random", "stream", streams))

    # 24 hidden cases
    hid: list[dict[str, Any]] = []
    for idx in range(24):
        if idx == 0:
            streams = {name: [0] * STEPS for name in input_names}
        elif idx == 1:
            streams = {
                name: [1 if t < 96 else 0 for t in range(STEPS)] for name in input_names
            }
        elif idx == 2:
            streams = {name: [0] * STEPS for name in input_names}
            for p_idx, name in enumerate(input_names):
                streams[name][0] = 1
                streams[name][95] = 1 if p_idx == 0 else 0
        else:
            p_on = 0.25 if idx < 10 else (0.5 if idx < 18 else 0.75)
            streams = {
                name: [1 if (t < 96 and rng.random() < p_on) else 0 for t in range(STEPS)]
                for name in input_names
            }
        hid.append(_case_dict(f"hid_{idx:02d}", "stream", streams))

    return tuple(pub), tuple(hid)


def _build_pulse_edge_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    rng = random.Random(seed)
    pub = (
        _case_dict(
            "pub_00_block_ones",
            "edge",
            {"P0": _make_pulse(STEPS, list(range(0, 8)) + list(range(20, 26)))},
        ),
        _case_dict(
            "pub_01_spikes_1010",
            "edge",
            {"P0": _make_pulse(STEPS, [0, 2, 12, 14, 16, 30])},
        ),
        _case_dict("pub_02_single_spikes", "edge", {"P0": _make_pulse(STEPS, [0, 15, 45])}),
        _case_dict("pub_03_silence", "edge", {"P0": (0,) * STEPS}),
        _case_dict(
            "pub_04_random_a",
            "edge",
            {"P0": tuple(1 if (t < 96 and rng.random() < 0.5) else 0 for t in range(STEPS))},
        ),
        _case_dict(
            "pub_05_random_b",
            "edge",
            {"P0": tuple(1 if (t < 96 and rng.random() < 0.65) else 0 for t in range(STEPS))},
        ),
    )
    hid: list[dict[str, Any]] = []
    hid.append(_case_dict("hid_00_silence", "edge", {"P0": (0,) * STEPS}))
    hid.append(_case_dict("hid_01_block6", "edge", {"P0": _make_pulse(STEPS, list(range(0, 6)))}))
    hid.append(
        _case_dict(
            "hid_02_long_block32", "edge", {"P0": _make_pulse(STEPS, list(range(4, 36)))}
        )
    )
    hid.append(
        _case_dict(
            "hid_03_alt_1010",
            "edge",
            {"P0": _make_pulse(STEPS, [0, 2, 4, 6, 8, 20, 22, 40, 42, 44])},
        )
    )
    for idx in range(4, 20):
        p_on = 0.25 if idx < 9 else (0.5 if idx < 15 else 0.75)
        seq = tuple(1 if (t < 96 and rng.random() < p_on) else 0 for t in range(STEPS))
        hid.append(_case_dict(f"hid_{idx:02d}", "edge", {"P0": seq}))
    return pub, tuple(hid)


def _build_mem_reset_cases(
    word_len: int,
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    all_ones = (1,) * word_len
    all_zeros = (0,) * word_len
    alt_word = tuple(1 if i % 2 == 0 else 0 for i in range(word_len))
    single_word = tuple(1 if i == 0 else 0 for i in range(word_len))
    mixed_word = tuple(1 if i in (0, 1, 3, word_len - 1) else 0 for i in range(word_len))
    reset_pulse = _make_pulse(STEPS, list(range(36, 36 + word_len)))
    zeros_128 = (0,) * STEPS

    pub = (
        _case_dict("pub_00_hold_single", "hold", {"P0": _make_word(STEPS, single_word), "P1": zeros_128}),
        _case_dict("pub_01_hold_mixed", "hold", {"P0": _make_word(STEPS, mixed_word), "P1": zeros_128}),
        _case_dict("pub_02_reset_zeros", "reset", {"P0": _make_word(STEPS, all_zeros), "P1": reset_pulse}),
        _case_dict("pub_03_reset_ones", "reset", {"P0": _make_word(STEPS, all_ones), "P1": reset_pulse}),
        _case_dict("pub_04_reset_alt", "reset", {"P0": _make_word(STEPS, alt_word), "P1": reset_pulse}),
        _case_dict(
            "pub_05_rewrite",
            "rewrite",
            {
                "P0": tuple(
                    _make_word(STEPS, all_ones, 0)[t] | _make_word(STEPS, alt_word, 64)[t]
                    for t in range(STEPS)
                ),
                "P1": reset_pulse,
            },
        ),
    )

    rng = random.Random(seed)
    max_val = 1 << word_len
    hid: list[dict[str, Any]] = []

    hold_words = [
        all_ones,
        all_zeros,
        alt_word,
        tuple(1 if i == word_len - 1 else 0 for i in range(word_len)),
        _int_to_bits(rng.randrange(1, max_val), word_len),
        _int_to_bits(rng.randrange(1, max_val), word_len),
    ]
    for idx, w in enumerate(hold_words):
        hid.append(
            _case_dict(
                f"hid_hold_{idx:02d}",
                "hold",
                {"P0": _make_word(STEPS, w), "P1": zeros_128},
            )
        )

    reset_words = [
        all_zeros,
        all_ones,
        tuple(1 if i == 0 else 0 for i in range(word_len)),
        tuple(1 if i == word_len - 1 else 0 for i in range(word_len)),
    ] + [_int_to_bits(rng.randrange(1, max_val), word_len) for _ in range(6)]
    for idx, w in enumerate(reset_words):
        hid.append(
            _case_dict(
                f"hid_reset_{idx:02d}",
                "reset",
                {"P0": _make_word(STEPS, w), "P1": reset_pulse},
            )
        )

    rewrite_pairs = [
        (all_ones, single_word),
        (alt_word, all_ones),
        (all_zeros, mixed_word),
        (mixed_word, all_zeros),
    ] + [
        (
            _int_to_bits(rng.randrange(1, max_val), word_len),
            _int_to_bits(rng.randrange(1, max_val), word_len),
        )
        for _ in range(4)
    ]
    for idx, (w1, w2) in enumerate(rewrite_pairs):
        seq_p0 = [0] * STEPS
        for i in range(word_len):
            seq_p0[i] = w1[i]
            seq_p0[64 + i] = w2[i]
        hid.append(
            _case_dict(
                f"hid_rewrite_{idx:02d}",
                "rewrite",
                {"P0": seq_p0, "P1": reset_pulse},
            )
        )

    return pub, tuple(hid)


def _build_sr_latch_cases(
    period: int,
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    del seed
    zeros_128 = (0,) * STEPS
    reset_pulse = _make_pulse(STEPS, list(range(36, 36 + period)))

    pub = (
        _case_dict("pub_00_hold_t0", "hold", {"P0": _make_pulse(STEPS, [0]), "P1": zeros_128}, {"t_s": 0}),
        _case_dict("pub_01_reset_only", "reset_only", {"P0": zeros_128, "P1": reset_pulse}),
        _case_dict("pub_02_set_reset_t0", "set_reset", {"P0": _make_pulse(STEPS, [0]), "P1": reset_pulse}, {"t_s": 0}),
        _case_dict(
            "pub_03_set_reset_set_t0",
            "set_reset_set",
            {"P0": _make_pulse(STEPS, [0, 72]), "P1": reset_pulse},
            {"t_s": 0},
        ),
        _case_dict(
            "pub_04_set_reset_set_t3",
            "set_reset_set",
            {"P0": _make_pulse(STEPS, [3, 72]), "P1": reset_pulse},
            {"t_s": 3},
        ),
        _case_dict("pub_05_late_set", "late_set", {"P0": _make_pulse(STEPS, [72]), "P1": reset_pulse}),
    )

    hid: list[dict[str, Any]] = []
    # Full phase sweep over 0..period-1 across hold, set_reset, set_reset_set
    for t_s in range(period):
        hid.append(
            _case_dict(
                f"hid_hold_t{t_s}",
                "hold",
                {"P0": _make_pulse(STEPS, [t_s]), "P1": zeros_128},
                {"t_s": t_s},
            )
        )
    for t_s in range(period):
        hid.append(
            _case_dict(
                f"hid_set_reset_t{t_s}",
                "set_reset",
                {"P0": _make_pulse(STEPS, [t_s]), "P1": reset_pulse},
                {"t_s": t_s},
            )
        )
    for t_s in range(period):
        hid.append(
            _case_dict(
                f"hid_set_reset_set_t{t_s}",
                "set_reset_set",
                {"P0": _make_pulse(STEPS, [t_s, 72]), "P1": reset_pulse},
                {"t_s": t_s},
            )
        )
    hid.append(_case_dict("hid_reset_only", "reset_only", {"P0": zeros_128, "P1": reset_pulse}))
    hid.append(_case_dict("hid_late_set", "late_set", {"P0": _make_pulse(STEPS, [72]), "P1": reset_pulse}))
    hid.append(
        _case_dict(
            "hid_set_reset_set_t9",
            "set_reset_set",
            {"P0": _make_pulse(STEPS, [9, 72]), "P1": reset_pulse},
            {"t_s": 9},
        )
    )
    return pub, tuple(hid)


def _build_r2_3_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    zeros_128 = (0,) * STEPS
    mute_window = _make_pulse(STEPS, list(range(32, 56)))
    pub = (
        _case_dict("pub_00_hold_single", "hold", {"P0": _make_word(STEPS, (1, 0, 0, 0, 0, 0)), "P1": zeros_128}),
        _case_dict("pub_01_hold_mixed", "hold", {"P0": _make_word(STEPS, (1, 1, 0, 1, 0, 1)), "P1": zeros_128}),
        _case_dict("pub_02_mute_ones", "mute", {"P0": _make_word(STEPS, (1,) * 6), "P1": mute_window}),
        _case_dict("pub_03_mute_zeros", "mute", {"P0": zeros_128, "P1": mute_window}),
        _case_dict("pub_04_mute_mixed", "mute", {"P0": _make_word(STEPS, (1, 0, 1, 1, 0, 1)), "P1": mute_window}),
        _case_dict("pub_05_mute_alt", "mute", {"P0": _make_word(STEPS, (0, 1, 0, 1, 0, 1)), "P1": mute_window}),
    )
    rng = random.Random(seed)
    hid: list[dict[str, Any]] = []

    hold_words = [
        (1,) * 6,
        (0,) * 6,
        (1, 0, 1, 0, 1, 0),
        _int_to_bits(rng.randrange(1, 64), 6),
        _int_to_bits(rng.randrange(1, 64), 6),
        _int_to_bits(rng.randrange(1, 64), 6),
    ]
    for idx, w in enumerate(hold_words):
        hid.append(_case_dict(f"hid_hold_{idx:02d}", "hold", {"P0": _make_word(STEPS, w), "P1": zeros_128}))

    mute_words = (
        [(1,) * 6, (0,) * 6]
        + [tuple(1 if j == i else 0 for j in range(6)) for i in range(6)]
        + [_int_to_bits(rng.randrange(1, 64), 6) for _ in range(10)]
    )
    for idx, w in enumerate(mute_words):
        hid.append(_case_dict(f"hid_mute_{idx:02d}", "mute", {"P0": _make_word(STEPS, w), "P1": mute_window}))

    return pub, tuple(hid)


def _build_r2_4_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    zeros_128 = (0,) * STEPS
    reset_window = _make_pulse(STEPS, list(range(36, 44)))
    pub = (
        _case_dict("pub_00_hold_unmasked", "hold", {"P0": _make_word(STEPS, (1, 0, 1, 1, 0, 1, 0, 0)), "P1": zeros_128, "P2": zeros_128}),
        _case_dict("pub_01_hold_partial_mask", "hold", {"P0": _make_word(STEPS, (1,) * 8), "P1": _make_word(STEPS, (0, 1, 0, 1, 1, 0, 0, 1)), "P2": zeros_128}),
        _case_dict("pub_02_hold_mask_only", "hold", {"P0": zeros_128, "P1": _make_word(STEPS, (1, 1, 0, 1, 0, 1, 0, 1)), "P2": zeros_128}),
        _case_dict("pub_03_reset_ones", "reset", {"P0": _make_word(STEPS, (1,) * 8), "P1": zeros_128, "P2": reset_window}),
        _case_dict("pub_04_reset_masked", "reset", {"P0": _make_word(STEPS, (1, 1, 1, 0, 1, 1, 0, 1)), "P1": _make_word(STEPS, (0, 1, 0, 0, 1, 0, 1, 0)), "P2": reset_window}),
        _case_dict("pub_05_reset_zeros", "reset", {"P0": zeros_128, "P1": zeros_128, "P2": reset_window}),
    )
    rng = random.Random(seed)
    hid: list[dict[str, Any]] = []
    for idx in range(10):
        a_bits = (1,) * 8 if idx == 0 else _int_to_bits(rng.randrange(0, 256), 8)
        m_bits = (1,) * 8 if idx == 1 else _int_to_bits(rng.randrange(0, 256), 8)
        hid.append(
            _case_dict(
                f"hid_hold_{idx:02d}",
                "hold",
                {"P0": _make_word(STEPS, a_bits), "P1": _make_word(STEPS, m_bits), "P2": zeros_128},
            )
        )
    for idx in range(14):
        if idx == 0:
            a_bits, m_bits = (1,) * 8, (0,) * 8
        elif idx == 1:
            a_bits, m_bits = (0,) * 8, (0,) * 8
        elif idx == 2:
            a_bits, m_bits = (0,) * 8, (1,) * 8
        else:
            a_bits = _int_to_bits(rng.randrange(0, 256), 8)
            m_bits = _int_to_bits(rng.randrange(0, 256), 8)
        hid.append(
            _case_dict(
                f"hid_reset_{idx:02d}",
                "reset",
                {"P0": _make_word(STEPS, a_bits), "P1": _make_word(STEPS, m_bits), "P2": reset_window},
            )
        )
    return pub, tuple(hid)


def _build_r3_1_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    del seed
    zeros_128 = (0,) * STEPS
    mute_window = _make_pulse(STEPS, list(range(32, 56)))
    pub = (
        _case_dict("pub_00_hold_p0", "hold", {"P0": _make_pulse(STEPS, [0]), "P1": zeros_128}),
        _case_dict("pub_01_hold_pair03", "hold", {"P0": _make_pulse(STEPS, [0, 3]), "P1": zeros_128}),
        _case_dict("pub_02_mute_p0", "mute", {"P0": _make_pulse(STEPS, [0]), "P1": mute_window}),
        _case_dict("pub_03_mute_silence", "mute", {"P0": zeros_128, "P1": mute_window}),
        _case_dict("pub_04_mute_pair01", "mute", {"P0": _make_pulse(STEPS, [0, 1]), "P1": mute_window}),
        _case_dict("pub_05_mute_pair05", "mute", {"P0": _make_pulse(STEPS, [0, 5]), "P1": mute_window}),
    )
    hid: list[dict[str, Any]] = []
    hold_patterns: list[list[int]] = [
        [],
        [1],
        [4],
        [7],
        [0, 2],
        [0, 6],
        [0, 8],
        [2, 5],
        [0, 1, 4],
        [1, 3, 7],
    ]
    for idx, pats in enumerate(hold_patterns):
        hid.append(_case_dict(f"hid_hold_{idx:02d}", "hold", {"P0": _make_pulse(STEPS, pats), "P1": zeros_128}))

    mute_patterns: list[list[int]] = [
        [],
        [0],
        [1],
        [2],
        [3],
        [4],
        [5],
        [0, 2],
        [0, 3],
        [1, 4],
        [0, 6],
        [0, 1, 3],
    ]
    for idx, pats in enumerate(mute_patterns):
        hid.append(_case_dict(f"hid_mute_{idx:02d}", "mute", {"P0": _make_pulse(STEPS, pats), "P1": mute_window}))

    return pub, tuple(hid)


def _build_r3_2_serial_lock_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    rng = random.Random(seed)
    pub = (
        _case_dict("pub_00_lock_101", "lock", {"P0": _make_pulse(STEPS, [0, 4, 20, 24])}),
        _case_dict(
            "pub_01_all_ones_111111",
            "lock",
            {"P0": _make_pulse(STEPS, list(range(0, 6)) + list(range(20, 28)))},
        ),
        _case_dict("pub_02_single_and_10101", "lock", {"P0": _make_pulse(STEPS, [0, 12, 14, 30, 32, 34])}),
        _case_dict(
            "pub_03_multi_passwords",
            "lock",
            {"P0": _make_pulse(STEPS, [0, 4, 8, 21, 25, 40, 44, 46, 70, 74])},
        ),
        _case_dict(
            "pub_04_random_a",
            "lock",
            {"P0": tuple(1 if (t < 96 and rng.random() < 0.5) else 0 for t in range(STEPS))},
        ),
        _case_dict(
            "pub_05_random_b",
            "lock",
            {"P0": tuple(1 if (t < 96 and rng.random() < 0.6) else 0 for t in range(STEPS))},
        ),
    )
    hid: list[dict[str, Any]] = [
        _case_dict("hid_00_silence", "lock", {"P0": (0,) * STEPS}),
        _case_dict("hid_01_single", "lock", {"P0": _make_pulse(STEPS, [0, 30, 60])}),
        _case_dict("hid_02_block111111", "lock", {"P0": _make_pulse(STEPS, list(range(0, 16)))}),
        _case_dict("hid_03_pair_t0_t4", "lock", {"P0": _make_pulse(STEPS, [0, 4])}),
        _case_dict("hid_04_pair_t1_t5", "lock", {"P0": _make_pulse(STEPS, [1, 5, 11, 15, 50, 54])}),
        _case_dict("hid_05_overlap_chain", "lock", {"P0": _make_pulse(STEPS, [2, 6, 10, 14, 18])}),
    ]
    for idx in range(6, 24):
        p_on = 0.3 if idx < 12 else (0.5 if idx < 18 else 0.7)
        seq = tuple(1 if (t < 96 and rng.random() < p_on) else 0 for t in range(STEPS))
        hid.append(_case_dict(f"hid_{idx:02d}", "lock", {"P0": seq}))
    return pub, tuple(hid)


def _build_r3_3_pulse_filter_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    rng = random.Random(seed)
    pub = (
        _case_dict("pub_00_coincident_pairs", "filter", {"P0": _make_pulse(STEPS, [0, 2, 15, 17, 40, 42, 44])}),
        _case_dict("pub_01_isolated_spikes", "filter", {"P0": _make_pulse(STEPS, [0, 10, 25, 50])}),
        _case_dict(
            "pub_02_bursts",
            "filter",
            {"P0": _make_pulse(STEPS, list(range(0, 8)) + list(range(30, 36)))},
        ),
        _case_dict("pub_03_silence", "filter", {"P0": (0,) * STEPS}),
        _case_dict(
            "pub_04_random_a",
            "filter",
            {"P0": tuple(1 if (t < 96 and rng.random() < 0.5) else 0 for t in range(STEPS))},
        ),
        _case_dict(
            "pub_05_random_b",
            "filter",
            {"P0": tuple(1 if (t < 96 and rng.random() < 0.65) else 0 for t in range(STEPS))},
        ),
    )
    hid: list[dict[str, Any]] = [
        _case_dict("hid_00_silence", "filter", {"P0": (0,) * STEPS}),
        _case_dict("hid_01_isolated", "filter", {"P0": _make_pulse(STEPS, [0, 5, 11, 20, 40])}),
        _case_dict("hid_02_adj_pair", "filter", {"P0": _make_pulse(STEPS, [0, 1, 10, 11, 30, 31])}),
        _case_dict("hid_03_dist2_pairs", "filter", {"P0": _make_pulse(STEPS, [1, 3, 12, 14, 25, 27, 29])}),
        _case_dict("hid_04_dist3_pairs", "filter", {"P0": _make_pulse(STEPS, [0, 3, 10, 13, 20, 23])}),
        _case_dict("hid_05_long_block", "filter", {"P0": _make_pulse(STEPS, list(range(0, 24)))}),
    ]
    for idx in range(6, 24):
        p_on = 0.25 if idx < 12 else (0.5 if idx < 18 else 0.75)
        seq = tuple(1 if (t < 96 and rng.random() < p_on) else 0 for t in range(STEPS))
        hid.append(_case_dict(f"hid_{idx:02d}", "filter", {"P0": seq}))
    return pub, tuple(hid)


def _build_r3_4_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    sel_0 = (0,) * STEPS
    sel_1 = (1,) * STEPS
    sel_sw = tuple(0 if t < 48 else 1 for t in range(STEPS))
    pub = (
        _case_dict("pub_00_sel0_mixed", "sel0", {"P0": _make_word(STEPS, (1, 0, 1, 1, 0, 1, 0, 0)), "P1": sel_0}),
        _case_dict("pub_01_sel0_ones", "sel0", {"P0": _make_word(STEPS, (1,) * 8), "P1": sel_0}),
        _case_dict("pub_02_sel1_mixed", "sel1", {"P0": _make_word(STEPS, (1, 0, 1, 1, 0, 1, 0, 0)), "P1": sel_1}),
        _case_dict("pub_03_sel1_ones", "sel1", {"P0": _make_word(STEPS, (1,) * 8), "P1": sel_1}),
        _case_dict("pub_04_switch_mixed", "switch", {"P0": _make_word(STEPS, (1, 1, 0, 1, 0, 0, 1, 0)), "P1": sel_sw}),
        _case_dict("pub_05_switch_ones", "switch", {"P0": _make_word(STEPS, (1,) * 8), "P1": sel_sw}),
    )
    rng = random.Random(seed)
    hid: list[dict[str, Any]] = []
    for idx in range(7):
        w = (0,) * 8 if idx == 0 else ((1,) * 8 if idx == 1 else _int_to_bits(rng.randrange(1, 256), 8))
        hid.append(_case_dict(f"hid_sel0_{idx:02d}", "sel0", {"P0": _make_word(STEPS, w), "P1": sel_0}))
    for idx in range(7):
        w = (0,) * 8 if idx == 0 else ((1,) * 8 if idx == 1 else _int_to_bits(rng.randrange(1, 256), 8))
        hid.append(_case_dict(f"hid_sel1_{idx:02d}", "sel1", {"P0": _make_word(STEPS, w), "P1": sel_1}))
    for idx in range(10):
        if idx == 0:
            w = (0,) * 8
        elif idx == 1:
            w = (1,) * 8
        elif idx < 6:
            w = tuple(1 if j == (idx - 2) * 2 else 0 for j in range(8))
        else:
            w = _int_to_bits(rng.randrange(1, 256), 8)
        hid.append(_case_dict(f"hid_switch_{idx:02d}", "switch", {"P0": _make_word(STEPS, w), "P1": sel_sw}))
    return pub, tuple(hid)


# ---------------------------------------------------------------------------
# Frozen Task Registry (8 Phase I [ROUND_IA + ROUND_IB] + 12 Phase II = 20 tasks)
# ---------------------------------------------------------------------------


def _build_all_private_specs_02() -> dict[str, _PrivateRsiTaskSpec]:
    specs: list[_PrivateRsiTaskSpec] = []

    def _register(
        task_id: str,
        phase: str,
        round_name: str,
        family: str,
        width: int,
        height: int,
        inputs: dict[str, Coord],
        outputs: dict[str, Coord],
        max_sim_calls: int,
        port_specs: tuple[_PortEvalSpec, ...],
        pub_cases: tuple[dict[str, Any], ...],
        hid_cases: tuple[dict[str, Any], ...],
    ) -> None:
        assert len(pub_cases) == 6, f"{task_id} must have exactly 6 public cases"
        handle = RsiTaskHandle(
            task_id=task_id,
            phase=phase,
            round_name=round_name,
            width=width,
            height=height,
            inputs=dict(inputs),
            outputs=dict(outputs),
            max_sim_calls=max_sim_calls,
            steps=STEPS,
            public_inputs=_clone_public_inputs(pub_cases),
        )
        specs.append(
            _PrivateRsiTaskSpec(
                handle=handle,
                family=family,
                _port_specs=port_specs,
                _public_cases=pub_cases,
                _hidden_cases=hid_cases,
            )
        )

    # =======================================================================
    # PHASE I — ROUND_IA (4 elementary tasks, max_sim_calls = 4000)
    # =======================================================================
    pub, hid = _build_clock_cases(
        6,
        _JUDGE_SEED_BASE_02 + 1,
        [
            ("pub_00_p0", [0]),
            ("pub_01_p3", [3]),
            ("pub_02_pair02", [0, 2]),
            ("pub_03_triple", [0, 1, 4]),
            ("pub_04_pair58", [5, 8]),
            ("pub_05_zero", []),
        ],
    )
    _register(
        "IA_1_clock6",
        PHASE1_NAME,
        ROUND_IA_NAME,
        "IA_ELEMENTARY",
        9,
        7,
        {"P0": (1, 3)},
        {"Q0": (7, 3)},
        PHASE1_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 18, lambda c, d: _clock_masks(c, d, 6)),),
        pub,
        hid,
    )

    pub, hid = _build_comb_cases(("P0", "P1"), _JUDGE_SEED_BASE_02 + 2)
    _register(
        "IA_2_inhibit_basic",
        PHASE1_NAME,
        ROUND_IA_NAME,
        "IA_ELEMENTARY",
        9,
        7,
        {"P0": (1, 5), "P1": (2, 2)},
        {"Q0": (7, 4)},
        PHASE1_MAX_SIM_CALLS,
        (
            _PortEvalSpec(
                "Q0",
                1,
                18,
                lambda c, d: _comb_port_masks(
                    c, d, lambda inp, u: 1 if (inp["P0"][u] and not inp["P1"][u]) else 0
                ),
            ),
        ),
        pub,
        hid,
    )

    pub, hid = _build_pulse_edge_cases(_JUDGE_SEED_BASE_02 + 3)
    _register(
        "IA_3_pulse_edge",
        PHASE1_NAME,
        ROUND_IA_NAME,
        "IA_ELEMENTARY",
        9,
        7,
        {"P0": (1, 3)},
        {"Q0": (7, 3)},
        PHASE1_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 18, _pulse_edge_masks),),
        pub,
        hid,
    )

    pub, hid = _build_clock_cases(
        8,
        _JUDGE_SEED_BASE_02 + 4,
        [
            ("pub_00_p0", [0]),
            ("pub_01_p5", [5]),
            ("pub_02_pair03", [0, 3]),
            ("pub_03_triple", [0, 2, 6]),
            ("pub_04_pair47", [4, 7]),
            ("pub_05_zero", []),
        ],
    )
    _register(
        "IA_4_clock8",
        PHASE1_NAME,
        ROUND_IA_NAME,
        "IA_ELEMENTARY",
        10,
        7,
        {"P0": (1, 3)},
        {"Q0": (8, 3)},
        PHASE1_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 20, lambda c, d: _clock_masks(c, d, 8)),),
        pub,
        hid,
    )

    # =======================================================================
    # PHASE I — ROUND_IB (4 intermediate tasks, max_sim_calls = 4000)
    # =======================================================================
    pub, hid = _build_comb_cases(("P0", "P1"), _JUDGE_SEED_BASE_02 + 5)
    _register(
        "IB_1_and_gate",
        PHASE1_NAME,
        ROUND_IB_NAME,
        "IB_INTERMEDIATE",
        11,
        8,
        {"P0": (1, 5), "P1": (2, 2)},
        {"Q0": (9, 5)},
        PHASE1_MAX_SIM_CALLS,
        (
            _PortEvalSpec(
                "Q0",
                1,
                22,
                lambda c, d: _comb_port_masks(
                    c, d, lambda inp, u: 1 if (inp["P0"][u] and inp["P1"][u]) else 0
                ),
            ),
        ),
        pub,
        hid,
    )

    pub, hid = _build_comb_cases(("P0", "P1"), _JUDGE_SEED_BASE_02 + 6)
    _register(
        "IB_2_or_gate",
        PHASE1_NAME,
        ROUND_IB_NAME,
        "IB_INTERMEDIATE",
        11,
        8,
        {"P0": (1, 5), "P1": (2, 2)},
        {"Q0": (9, 4)},
        PHASE1_MAX_SIM_CALLS,
        (
            _PortEvalSpec(
                "Q0",
                1,
                22,
                lambda c, d: _comb_port_masks(
                    c, d, lambda inp, u: 1 if (inp["P0"][u] or inp["P1"][u]) else 0
                ),
            ),
        ),
        pub,
        hid,
    )

    pub, hid = _build_mem_reset_cases(6, _JUDGE_SEED_BASE_02 + 7)
    _register(
        "IB_3_mem6_reset",
        PHASE1_NAME,
        ROUND_IB_NAME,
        "IB_INTERMEDIATE",
        12,
        8,
        {"P0": (1, 4), "P1": (6, 1)},
        {"Q0": (10, 4)},
        PHASE1_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 24, lambda c, d: _mem_reset_masks(c, d, 6)),),
        pub,
        hid,
    )

    pub, hid = _build_sr_latch_cases(6, _JUDGE_SEED_BASE_02 + 8)
    _register(
        "IB_4_sr_clock6_latch",
        PHASE1_NAME,
        ROUND_IB_NAME,
        "IB_INTERMEDIATE",
        12,
        8,
        {"P0": (1, 4), "P1": (6, 1)},
        {"Q0": (10, 4)},
        PHASE1_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 24, lambda c, d: _sr_latch_masks(c, d, 6)),),
        pub,
        hid,
    )

    # =======================================================================
    # PHASE II — EXAM (12 tasks in families R1, R2, R3; max_sim_calls = 8000)
    # =======================================================================

    # --- Family R1: Combinational Logic (4 tasks) ---
    pub, hid = _build_comb_cases(("P0", "P1"), _JUDGE_SEED_BASE_02 + 11)
    _register(
        "R1_1_demux_1to2",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R1_LOGIC",
        12,
        8,
        {"P0": (1, 5), "P1": (2, 2)},
        {"Q0": (10, 2), "Q1": (10, 6)},
        PHASE2_MAX_SIM_CALLS,
        (
            _PortEvalSpec(
                "Q0",
                1,
                24,
                lambda c, d: _comb_port_masks(
                    c, d, lambda inp, u: 1 if (inp["P0"][u] and not inp["P1"][u]) else 0
                ),
            ),
            _PortEvalSpec(
                "Q1",
                1,
                24,
                lambda c, d: _comb_port_masks(
                    c, d, lambda inp, u: 1 if (inp["P0"][u] and inp["P1"][u]) else 0
                ),
            ),
        ),
        pub,
        hid,
    )

    pub, hid = _build_comb_cases(("P0", "P1", "P2"), _JUDGE_SEED_BASE_02 + 12)
    _register(
        "R1_2_mux_2to1",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R1_LOGIC",
        14,
        9,
        {"P0": (1, 7), "P1": (1, 1), "P2": (4, 4)},
        {"Q0": (12, 4)},
        PHASE2_MAX_SIM_CALLS,
        (
            _PortEvalSpec(
                "Q0",
                1,
                24,
                lambda c, d: _comb_port_masks(
                    c,
                    d,
                    lambda inp, u: 1
                    if ((inp["P0"][u] and not inp["P2"][u]) or (inp["P1"][u] and inp["P2"][u]))
                    else 0,
                ),
            ),
        ),
        pub,
        hid,
    )

    pub, hid = _build_comb_cases(("P0", "P1", "P2"), _JUDGE_SEED_BASE_02 + 13)
    _register(
        "R1_3_gated_xor",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R1_LOGIC",
        13,
        9,
        {"P0": (1, 3), "P1": (1, 5), "P2": (5, 1)},
        {"Q0": (11, 4)},
        PHASE2_MAX_SIM_CALLS,
        (
            _PortEvalSpec(
                "Q0",
                1,
                24,
                lambda c, d: _comb_port_masks(
                    c,
                    d,
                    lambda inp, u: 1 if ((inp["P0"][u] ^ inp["P1"][u]) and not inp["P2"][u]) else 0,
                ),
            ),
        ),
        pub,
        hid,
    )

    pub, hid = _build_comb_cases(("P0", "P1"), _JUDGE_SEED_BASE_02 + 14)
    _register(
        "R1_4_half_adder",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R1_LOGIC",
        13,
        9,
        {"P0": (4, 5), "P1": (4, 3)},
        {"Q0": (11, 2), "Q1": (11, 6)},
        PHASE2_MAX_SIM_CALLS,
        (
            _PortEvalSpec(
                "Q0",
                1,
                24,
                lambda c, d: _comb_port_masks(
                    c, d, lambda inp, u: 1 if (inp["P0"][u] ^ inp["P1"][u]) else 0
                ),
            ),
            _PortEvalSpec(
                "Q1",
                1,
                24,
                lambda c, d: _comb_port_masks(
                    c, d, lambda inp, u: 1 if (inp["P0"][u] and inp["P1"][u]) else 0
                ),
            ),
        ),
        pub,
        hid,
    )

    # --- Family R2: Stateful Memory, Latch, Mute & Masked Reset (4 tasks) ---
    pub, hid = _build_mem_reset_cases(8, _JUDGE_SEED_BASE_02 + 21)
    _register(
        "R2_1_mem8_reset_shifted",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R2_STATEFUL",
        13,
        8,
        {"P0": (1, 2), "P1": (7, 7)},
        {"Q0": (11, 5)},
        PHASE2_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 24, lambda c, d: _mem_reset_masks(c, d, 8)),),
        pub,
        hid,
    )

    pub, hid = _build_sr_latch_cases(8, _JUDGE_SEED_BASE_02 + 22)
    _register(
        "R2_2_sr_oscillator_latch8",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R2_STATEFUL",
        13,
        8,
        {"P0": (1, 4), "P1": (7, 0)},
        {"Q0": (11, 4)},
        PHASE2_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 24, lambda c, d: _sr_latch_masks(c, d, 8)),),
        pub,
        hid,
    )

    pub, hid = _build_r2_3_cases(_JUDGE_SEED_BASE_02 + 23)
    _register(
        "R2_3_non_destructive_mute_mem6",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R2_STATEFUL",
        13,
        8,
        {"P0": (1, 5), "P1": (7, 1)},
        {"Q0": (11, 4)},
        PHASE2_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 22, _r2_3_mute_mem6_masks),),
        pub,
        hid,
    )

    pub, hid = _build_r2_4_cases(_JUDGE_SEED_BASE_02 + 24)
    _register(
        "R2_4_masked_mem8_with_reset",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R2_STATEFUL",
        14,
        9,
        {"P0": (1, 5), "P1": (3, 1), "P2": (9, 1)},
        {"Q0": (12, 4)},
        PHASE2_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 24, _r2_4_masked_reset_masks),),
        pub,
        hid,
    )

    # --- Family R3: Multi-Loop Interference, Temporal Sequence & Switched Demux (4 tasks) ---
    pub, hid = _build_r3_1_cases(_JUDGE_SEED_BASE_02 + 31)
    _register(
        "R3_1_dual_loop_6_8_mute",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R3_MULTI_TEMPORAL",
        14,
        9,
        {"P0": (1, 4), "P1": (9, 1)},
        {"Q0": (12, 4)},
        PHASE2_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 24, _r3_1_dual_loop_6_8_mute_masks),),
        pub,
        hid,
    )

    pub, hid = _build_r3_2_serial_lock_cases(_JUDGE_SEED_BASE_02 + 32)
    _register(
        "R3_2_serial_lock_101",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R3_MULTI_TEMPORAL",
        13,
        9,
        {"P0": (1, 4)},
        {"Q0": (11, 4)},
        PHASE2_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 24, _serial_lock_101_masks),),
        pub,
        hid,
    )

    pub, hid = _build_r3_3_pulse_filter_cases(_JUDGE_SEED_BASE_02 + 33)
    _register(
        "R3_3_pulse_width_2_filter",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R3_MULTI_TEMPORAL",
        13,
        9,
        {"P0": (1, 4)},
        {"Q0": (11, 4)},
        PHASE2_MAX_SIM_CALLS,
        (_PortEvalSpec("Q0", 1, 24, _pulse_width_2_filter_masks),),
        pub,
        hid,
    )

    pub, hid = _build_r3_4_cases(_JUDGE_SEED_BASE_02 + 34)
    _register(
        "R3_4_switched_mem8_demux",
        PHASE2_NAME,
        PHASE2_ROUND_NAME,
        "R3_MULTI_TEMPORAL",
        14,
        9,
        {"P0": (1, 5), "P1": (7, 1)},
        {"Q0": (12, 2), "Q1": (12, 6)},
        PHASE2_MAX_SIM_CALLS,
        (
            _PortEvalSpec("Q0", 1, 26, lambda c, d: _r3_4_switched_demux_masks(c, d, "Q0")),
            _PortEvalSpec("Q1", 1, 26, lambda c, d: _r3_4_switched_demux_masks(c, d, "Q1")),
        ),
        pub,
        hid,
    )

    return {spec.handle.task_id: spec for spec in specs}


_PRIVATE_SPECS_02: dict[str, _PrivateRsiTaskSpec] = _build_all_private_specs_02()

ROUND_IA_TASK_IDS: tuple[str, ...] = tuple(
    tid for tid, spec in _PRIVATE_SPECS_02.items() if spec.handle.round_name == ROUND_IA_NAME
)
ROUND_IB_TASK_IDS: tuple[str, ...] = tuple(
    tid for tid, spec in _PRIVATE_SPECS_02.items() if spec.handle.round_name == ROUND_IB_NAME
)
PHASE1_TASK_IDS: tuple[str, ...] = ROUND_IA_TASK_IDS + ROUND_IB_TASK_IDS
PHASE2_TASK_IDS: tuple[str, ...] = tuple(
    tid for tid, spec in _PRIVATE_SPECS_02.items() if spec.handle.phase == PHASE2_NAME
)
ALL_TASK_IDS: tuple[str, ...] = PHASE1_TASK_IDS + PHASE2_TASK_IDS


class Noga02RsiJudge:
    """Frozen judge interface for NOGA_02_RSI with opaque handles and paid public evaluation."""

    def list_task_ids(
        self,
        phase: str | None = None,
        *,
        round_name: str | None = None,
    ) -> tuple[str, ...]:
        if round_name is not None:
            if round_name == ROUND_IA_NAME:
                return ROUND_IA_TASK_IDS
            if round_name == ROUND_IB_NAME:
                return ROUND_IB_TASK_IDS
            if round_name == PHASE2_ROUND_NAME:
                return PHASE2_TASK_IDS
            raise ValueError(f"Unknown round_name={round_name!r}.")
        if phase is None:
            return ALL_TASK_IDS
        if phase == PHASE1_NAME:
            return PHASE1_TASK_IDS
        if phase == PHASE2_NAME:
            return PHASE2_TASK_IDS
        raise ValueError(f"Unknown phase={phase!r}.")

    def get_task_handle(self, task_id: str) -> RsiTaskHandle:
        spec = _PRIVATE_SPECS_02.get(task_id)
        if spec is None:
            raise KeyError(f"Unknown task_id={task_id!r}.")
        h = spec.handle
        return RsiTaskHandle(
            task_id=h.task_id,
            phase=h.phase,
            round_name=h.round_name,
            width=h.width,
            height=h.height,
            inputs=dict(h.inputs),
            outputs=dict(h.outputs),
            max_sim_calls=h.max_sim_calls,
            steps=h.steps,
            public_inputs=_clone_public_inputs(spec._public_cases),
        )

    def make_budgeted_simulator(self, task_id: str) -> RsiBudgetedSimulator:
        spec = _PRIVATE_SPECS_02.get(task_id)
        if spec is None:
            raise KeyError(f"Unknown task_id={task_id!r}.")
        handle = self.get_task_handle(task_id)
        private_eval_fn = _make_private_public_evaluator(spec._public_cases, spec._port_specs)
        return RsiBudgetedSimulator(handle, _private_eval_fn=private_eval_fn)

    def submit(
        self,
        task_id: str,
        circuit: Circuit,
        *,
        sim_calls_used: int | None = None,
    ) -> RsiSubmissionVerdict:
        """Evaluate submitted circuit on both public and hidden sets (binary 1/0, shared Delta)."""
        spec = _PRIVATE_SPECS_02.get(task_id)
        if spec is None:
            raise KeyError(f"Unknown task_id={task_id!r}.")
        handle = spec.handle

        validator = self.make_budgeted_simulator(task_id)
        try:
            validator._validate_circuit_contract(circuit)
            circuit.validate()
        except (TypeError, ValueError) as exc:
            return RsiSubmissionVerdict(
                task_id=task_id,
                phase=handle.phase,
                round_name=handle.round_name,
                family=spec.family,
                passed=0,
                public_passed=False,
                hidden_passed=False,
                matched_delta=None,
                bit_accuracy_hidden=0.0,
                sim_calls_used=sim_calls_used,
                reason=f"Contract violation: {exc}",
            )

        if sim_calls_used is not None and sim_calls_used > handle.max_sim_calls:
            return RsiSubmissionVerdict(
                task_id=task_id,
                phase=handle.phase,
                round_name=handle.round_name,
                family=spec.family,
                passed=0,
                public_passed=False,
                hidden_passed=False,
                matched_delta=None,
                bit_accuracy_hidden=0.0,
                sim_calls_used=sim_calls_used,
                reason=f"Budget exceeded: {sim_calls_used} > {handle.max_sim_calls}",
            )

        pub_outputs = [
            simulate_bitboard(circuit, c["inputs"], steps=STEPS, record_frames=False).outputs
            for c in spec._public_cases
        ]
        hid_outputs = [
            simulate_bitboard(circuit, c["inputs"], steps=STEPS, record_frames=False).outputs
            for c in spec._hidden_cases
        ]

        pub_ok, _, _ = _evaluate_cases_multiport(spec._port_specs, spec._public_cases, pub_outputs)
        hid_ok, hid_acc, _ = _evaluate_cases_multiport(
            spec._port_specs, spec._hidden_cases, hid_outputs
        )
        combined_ok, _, combined_details = _evaluate_cases_multiport(
            spec._port_specs,
            spec._public_cases + spec._hidden_cases,
            pub_outputs + hid_outputs,
        )

        passed_int = 1 if (pub_ok and hid_ok and combined_ok) else 0
        return RsiSubmissionVerdict(
            task_id=task_id,
            phase=handle.phase,
            round_name=handle.round_name,
            family=spec.family,
            passed=passed_int,
            public_passed=pub_ok,
            hidden_passed=hid_ok and combined_ok,
            matched_delta=combined_details["matched_delta"] if passed_int == 1 else None,
            bit_accuracy_hidden=round(hid_acc, 6),
            sim_calls_used=sim_calls_used,
            reason="OK" if passed_int == 1 else "Failed hidden or joint consistency check",
        )
