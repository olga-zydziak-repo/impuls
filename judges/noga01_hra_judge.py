"""Frozen S0 judge for NOGA_01_HRA: 4 Phase I warmup tasks + 12 Phase II exam tasks.

This file belongs to the immutable judges/ zone protected by judges/FROZEN_MANIFEST.json.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from sim.grid import Circuit, Coord, PhysicsConfig, SimulationResult, simulate_bitboard

CONFIRMATORY_SEEDS: tuple[int, ...] = (101, 102, 103, 104, 105)
STEPS: int = 128
PHASE1_MAX_SIM_CALLS: int = 3_000
PHASE2_MAX_SIM_CALLS: int = 6_000

PHASE1_NAME = "PHASE1_WARMUP"
PHASE2_NAME = "PHASE2_EXAM"

_JUDGE_SEED_BASE = 20261220


class BudgetExceededError(RuntimeError):
    """Raised when a candidate exceeds the task's hard simulation call budget."""


@dataclass(frozen=True, slots=True)
class SubmissionVerdict:
    """Binary evaluation result returned after submit(task_id, circuit)."""

    task_id: str
    phase: str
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


def _clone_cases(cases: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any], ...]:
    cloned: list[dict[str, Any]] = []
    for c in cases:
        cloned.append(
            {
                "case_id": str(c["case_id"]),
                "kind": str(c["kind"]),
                "inputs": {k: tuple(v) for k, v in c["inputs"].items()},
                "meta": dict(c.get("meta", {})),
            }
        )
    return tuple(cloned)


# ---------------------------------------------------------------------------
# Case-level bit checkers (pure functions, shared across public & hidden sets)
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
    inp_a = case["inputs"]["A"]
    pairs: list[tuple[int, int]] = []
    for t in range(STEPS):
        exp = 0
        k = delta
        while k <= t:
            exp ^= inp_a[t - k]
            k += period
        pairs.append((t, exp))
    return _masks_from_expected_pairs(pairs)


def _dual_echo_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    inp_a = case["inputs"]["A"]
    pairs: list[tuple[int, int]] = []
    for t in range(STEPS):
        a1 = inp_a[t - delta] if t >= delta else 0
        a2 = inp_a[t - delta - 2] if t >= delta + 2 else 0
        pairs.append((t, a1 ^ a2))
    return _masks_from_expected_pairs(pairs)


def _e1_mem_reset_masks(
    case: Mapping[str, Any],
    delta: int,
    word_len: int,
) -> tuple[int, int, int]:
    kind = case["kind"]
    inp_a = case["inputs"]["A"]
    w1 = inp_a[:word_len]
    pairs: list[tuple[int, int]] = [(t, 0) for t in range(delta)]

    if kind == "hold":
        for m in range(4):
            base = delta + m * word_len
            for i in range(word_len):
                pairs.append((base + i, w1[i]))
    elif kind == "reset":
        for i in range(word_len):
            pairs.append((delta + i, w1[i]))
        for t in range(64, STEPS):
            pairs.append((t, 0))
    elif kind == "rewrite":
        w2 = inp_a[64 : 64 + word_len]
        for i in range(word_len):
            pairs.append((delta + i, w1[i]))
        for m in range(2):
            base = 64 + delta + m * word_len
            for i in range(word_len):
                pairs.append((base + i, w2[i]))
    else:
        raise ValueError(f"Unknown E1 case kind: {kind!r}")

    return _masks_from_expected_pairs(pairs)


def _e2_port_masks(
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


def _e3_1_masked_mem8_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    inp_a = case["inputs"]["A"]
    inp_m = case["inputs"]["MASK"]
    w = [1 if (inp_a[i] and not inp_m[i]) else 0 for i in range(8)]
    pairs: list[tuple[int, int]] = [(t, 0) for t in range(delta)]
    for m in range(4):
        base = delta + 8 * m
        for i in range(8):
            pairs.append((base + i, w[i]))
    return _masks_from_expected_pairs(pairs)


def _e3_2_mute_mem8_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    w = case["inputs"]["A"][:8]
    kind = case["kind"]
    pairs: list[tuple[int, int]] = [(t, 0) for t in range(delta)]

    if kind == "hold":
        for m in range(10):
            base = delta + 8 * m
            for i in range(8):
                pairs.append((base + i, w[i]))
    elif kind == "mute":
        for i in range(8):
            pairs.append((delta + i, w[i]))
        for t in range(40, 54):
            pairs.append((t, 0))
        m = 0
        while True:
            base = delta + 8 * m
            if base + 7 > 119:
                break
            if base >= 72:
                for i in range(8):
                    pairs.append((base + i, w[i]))
            m += 1
    else:
        raise ValueError(f"Unknown E3_2 case kind: {kind!r}")

    return _masks_from_expected_pairs(pairs)


def _e3_3_masked_reset_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    inp_a = case["inputs"]["A"]
    inp_m = case["inputs"]["MASK"]
    w = [1 if (inp_a[i] and not inp_m[i]) else 0 for i in range(8)]
    kind = case["kind"]
    pairs: list[tuple[int, int]] = [(t, 0) for t in range(delta)]

    if kind == "hold":
        for m in range(4):
            base = delta + 8 * m
            for i in range(8):
                pairs.append((base + i, w[i]))
    elif kind == "reset":
        for i in range(8):
            pairs.append((delta + i, w[i]))
        for t in range(64, STEPS):
            pairs.append((t, 0))
    else:
        raise ValueError(f"Unknown E3_3 case kind: {kind!r}")

    return _masks_from_expected_pairs(pairs)


def _e3_4_port_masks(
    case: Mapping[str, Any],
    delta: int,
    port_name: str,
) -> tuple[int, int, int]:
    w = case["inputs"]["A"][:8]
    kind = case["kind"]
    pairs: list[tuple[int, int]] = []

    if port_name == "B1":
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
            raise ValueError(f"Unknown E3_4 case kind: {kind!r}")
    elif port_name == "B2":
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
            raise ValueError(f"Unknown E3_4 case kind: {kind!r}")
    else:
        raise ValueError(f"Unknown port_name: {port_name!r}")

    return _masks_from_expected_pairs(pairs)


# ---------------------------------------------------------------------------
# Multi-case evaluator wrapper supporting shared Delta & fast bit_count scoring
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _PortEvalSpec:
    port_name: str
    delta_min: int
    delta_max: int
    mask_builder: Callable[[Mapping[str, Any], int], tuple[int, int, int]]


_MASK_CACHE: dict[tuple[Any, ...], dict[int, tuple[int, int, int]]] = {}


def _get_case_delta_masks(
    spec: _PortEvalSpec,
    case: Mapping[str, Any],
) -> dict[int, tuple[int, int, int]]:
    inputs_sig = tuple((k, tuple(v)) for k, v in sorted(case["inputs"].items()))
    key = (id(spec), case["kind"], inputs_sig)
    cached = _MASK_CACHE.get(key)
    if cached is not None:
        return cached
    table = {
        d: spec.mask_builder(case, d)
        for d in range(spec.delta_min, spec.delta_max + 1)
    }
    if len(_MASK_CACHE) < 8192:
        _MASK_CACHE[key] = table
    return table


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
# Public TaskHandle and BudgetedSimulator
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TaskHandle:
    """Public task view exposed to methods under evaluation (never holds hidden cases)."""

    task_id: str
    phase: str
    family: str
    width: int
    height: int
    inputs: dict[str, Coord]
    outputs: dict[str, Coord]
    max_sim_calls: int
    steps: int
    public_cases: tuple[dict[str, Any], ...]
    description: str
    _port_specs: tuple[_PortEvalSpec, ...]

    def check_case_set(
        self,
        cases: Sequence[Mapping[str, Any]],
        outputs_per_case: Sequence[Mapping[str, Sequence[int]]],
    ) -> tuple[bool, float, dict[str, Any]]:
        """Evaluate outputs against any provided case sequence (e.g. handle.public_cases)."""
        return _evaluate_cases_multiport(self._port_specs, cases, outputs_per_case)


class BudgetedSimulator:
    """Hard-budget simulator wrapper enforcing exact geometry, no disabled cells, and sim cap."""

    def __init__(self, handle: TaskHandle) -> None:
        self._handle = handle
        self._max_sim_calls = handle.max_sim_calls
        self._sim_calls = 0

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
        *,
        record_frames: bool = False,
    ) -> SimulationResult:
        """Run one budgeted 128-step bitboard simulation."""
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

    def evaluate_public(
        self,
        circuit: Circuit,
        *,
        early_stop: bool = True,
    ) -> tuple[bool, float, dict[str, Any]]:
        """Evaluate circuit on handle.public_cases, aborting on first failing case when early_stop=True."""
        self._validate_circuit_contract(circuit)
        cases = self._handle.public_cases
        port_specs = self._handle._port_specs
        total_cases = len(cases)

        viable_by_port: list[list[int]] = [
            list(range(spec.delta_min, spec.delta_max + 1)) for spec in port_specs
        ]
        evaluated_cases: list[dict[str, Any]] = []
        outputs_per_case: list[dict[str, list[int]]] = []

        for idx, case in enumerate(cases):
            res = self.simulate(circuit, case["inputs"], record_frames=False)
            evaluated_cases.append(case)
            outputs_per_case.append(res.outputs)

            if early_stop:
                still_feasible = True
                for p_idx, spec in enumerate(port_specs):
                    out_int = _seq_to_bitint(res.outputs[spec.port_name])
                    tbl = _get_case_delta_masks(spec, case)
                    next_viable = [
                        d
                        for d in viable_by_port[p_idx]
                        if ((out_int ^ tbl[d][0]) & tbl[d][1]) == 0
                    ]
                    viable_by_port[p_idx] = next_viable
                    if not next_viable:
                        still_feasible = False

                if not still_feasible:
                    _, fail_case_acc, fail_details = _evaluate_cases_multiport(
                        port_specs, [case], [res.outputs]
                    )
                    weighted_acc = (idx + fail_case_acc) / total_cases
                    return (
                        False,
                        weighted_acc,
                        {
                            "early_stopped_at_case": idx,
                            "cases_evaluated": idx + 1,
                            "total_public_cases": total_cases,
                            "failing_case_accuracy": fail_case_acc,
                            "matched_delta": None,
                            "best_delta_candidate": fail_details["best_delta_candidate"],
                        },
                    )

        passed, acc, details = self._handle.check_case_set(evaluated_cases, outputs_per_case)
        details["early_stopped_at_case"] = None
        details["total_public_cases"] = total_cases
        return passed, acc, details


# ---------------------------------------------------------------------------
# Private task specifications (hidden_cases never exposed on TaskHandle)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _PrivateTaskSpec:
    handle: TaskHandle
    _hidden_cases: tuple[dict[str, Any], ...]


def _build_clock_cases(
    period: int,
    seed: int,
    public_specs: Sequence[tuple[str, Sequence[int]]],
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    pub = tuple(
        _case_dict(cid, "clock", {"A": _make_pulse(STEPS, idxs)})
        for cid, idxs in public_specs
    )
    rng = random.Random(seed)
    hid: list[dict[str, Any]] = []
    # 12 non-overlapping phase-shifted single/double/triple impulse patterns
    for idx in range(12):
        offset = (idx * 3) % 18
        if idx < 4:
            pulses = [offset]
        elif idx < 8:
            d1 = 1 + (idx % (period - 1))
            pulses = [offset, offset + d1]
        else:
            choices = sorted(rng.sample(range(period), k=min(3, period - 1)))
            pulses = [offset + c for c in choices]
        hid.append(_case_dict(f"hid_{idx:02d}", "clock", {"A": _make_pulse(STEPS, pulses)}))
    return pub, tuple(hid)


def _build_dual_echo_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    pub = (
        _case_dict("pub_00_single", "echo", {"A": _make_pulse(STEPS, [0])}),
        _case_dict("pub_01_cancel_pair", "echo", {"A": _make_pulse(STEPS, [0, 2])}),
        _case_dict("pub_02_adj_pair", "echo", {"A": _make_pulse(STEPS, [0, 1])}),
        _case_dict("pub_03_silence", "echo", {"A": _make_pulse(STEPS, [])}),
    )
    rng = random.Random(seed)
    hid: list[dict[str, Any]] = []
    for idx in range(16):
        density = 0.25 if idx < 8 else 0.5
        seq = [1 if (t < 100 and rng.random() < density) else 0 for t in range(STEPS)]
        if idx == 0:
            seq = list(_make_pulse(STEPS, [0, 2, 4, 6]))
        elif idx == 1:
            seq = [1 if t < 32 else 0 for t in range(STEPS)]
        hid.append(_case_dict(f"hid_{idx:02d}", "echo", {"A": seq}))
    return pub, tuple(hid)


def _build_e1_cases(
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
        _case_dict("pub_00_hold_single", "hold", {"A": _make_word(STEPS, single_word), "RESET": zeros_128}),
        _case_dict("pub_01_hold_mixed", "hold", {"A": _make_word(STEPS, mixed_word), "RESET": zeros_128}),
        _case_dict("pub_02_reset_zeros", "reset", {"A": _make_word(STEPS, all_zeros), "RESET": reset_pulse}),
        _case_dict("pub_03_reset_ones", "reset", {"A": _make_word(STEPS, all_ones), "RESET": reset_pulse}),
        _case_dict("pub_04_reset_alt", "reset", {"A": _make_word(STEPS, alt_word), "RESET": reset_pulse}),
        _case_dict(
            "pub_05_rewrite",
            "rewrite",
            {
                "A": tuple(
                    _make_word(STEPS, all_ones, 0)[t] | _make_word(STEPS, alt_word, 64)[t]
                    for t in range(STEPS)
                ),
                "RESET": reset_pulse,
            },
        ),
    )

    rng = random.Random(seed)
    max_val = 1 << word_len
    hid: list[dict[str, Any]] = []

    # 6 hold cases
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
                {"A": _make_word(STEPS, w), "RESET": zeros_128},
            )
        )

    # 10 blind reset cases (always includes all_zeros and all_ones to block GF(2)-linear circuits)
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
                {"A": _make_word(STEPS, w), "RESET": reset_pulse},
            )
        )

    # 8 rewrite cases (w1 in 0..L-1, RESET in 36..36+L-1, w2 in 64..64+L-1)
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
        seq_a = [0] * STEPS
        for i in range(word_len):
            seq_a[i] = w1[i]
            seq_a[64 + i] = w2[i]
        hid.append(
            _case_dict(
                f"hid_rewrite_{idx:02d}",
                "rewrite",
                {"A": seq_a, "RESET": reset_pulse},
            )
        )

    return pub, tuple(hid)


def _build_e2_cases(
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

    # Case 1: primary input active, controls silent
    c1 = {name: [0] * STEPS for name in input_names}
    for t in (0, 1, 3, 7, 12, 20, 40, 95):
        c1[input_names[0]][t] = 1
    pub.append(_case_dict("pub_01_primary_only", "stream", c1))

    # Case 2: all inputs active simultaneously on burst
    c2 = {
        name: [1 if (t < 24 or t in (40, 41, 60, 95)) else 0 for t in range(STEPS)]
        for name in input_names
    }
    pub.append(_case_dict("pub_02_all_ones_burst", "stream", c2))

    # Case 3: primary silent, controls active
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

    # 24 hidden cases (boundary + varied densities)
    hid: list[dict[str, Any]] = []
    for idx in range(24):
        if idx == 0:
            streams = {name: [0] * STEPS for name in input_names}
        elif idx == 1:
            streams = {
                name: [1 if t < 96 else 0 for t in range(STEPS)] for name in input_names
            }
        elif idx == 2:
            # Boundary at t=0 and t=95 across all combinations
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


def _build_e3_1_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    pub = (
        _case_dict("pub_00_unmasked", "masked_write", {"A": _make_word(STEPS, (1, 0, 1, 1, 0, 1, 0, 0)), "MASK": (0,) * STEPS}),
        _case_dict("pub_01_full_mask", "masked_write", {"A": _make_word(STEPS, (1,) * 8), "MASK": _make_word(STEPS, (1,) * 8)}),
        _case_dict("pub_02_partial_mask", "masked_write", {"A": _make_word(STEPS, (1, 1, 1, 1, 0, 0, 1, 1)), "MASK": _make_word(STEPS, (0, 1, 0, 1, 1, 0, 0, 1))}),
        _case_dict("pub_03_mask_only", "masked_write", {"A": (0,) * STEPS, "MASK": _make_word(STEPS, (1, 0, 1, 1, 0, 1, 1, 0))}),
        _case_dict("pub_04_all_ones_half_mask", "masked_write", {"A": _make_word(STEPS, (1,) * 8), "MASK": _make_word(STEPS, (1, 1, 1, 1, 0, 0, 0, 0))}),
        _case_dict("pub_05_silence", "masked_write", {"A": (0,) * STEPS, "MASK": (0,) * STEPS}),
    )
    rng = random.Random(seed)
    hid: list[dict[str, Any]] = []
    for idx in range(24):
        if idx == 0:
            a_bits, m_bits = (1,) * 8, (0,) * 8
        elif idx == 1:
            a_bits, m_bits = (1,) * 8, (1,) * 8
        elif idx == 2:
            a_bits, m_bits = (0,) * 8, (1,) * 8
        else:
            a_bits = _int_to_bits(rng.randrange(0, 256), 8)
            m_bits = _int_to_bits(rng.randrange(0, 256), 8)
        hid.append(
            _case_dict(
                f"hid_{idx:02d}",
                "masked_write",
                {"A": _make_word(STEPS, a_bits), "MASK": _make_word(STEPS, m_bits)},
            )
        )
    return pub, tuple(hid)


def _build_e3_2_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    zeros_128 = (0,) * STEPS
    mute_window = _make_pulse(STEPS, list(range(32, 56)))
    pub = (
        _case_dict("pub_00_hold_single", "hold", {"A": _make_word(STEPS, (1, 0, 0, 0, 0, 0, 0, 0)), "MUTE": zeros_128}),
        _case_dict("pub_01_hold_mixed", "hold", {"A": _make_word(STEPS, (1, 1, 0, 1, 0, 0, 1, 0)), "MUTE": zeros_128}),
        _case_dict("pub_02_mute_ones", "mute", {"A": _make_word(STEPS, (1,) * 8), "MUTE": mute_window}),
        _case_dict("pub_03_mute_zeros", "mute", {"A": zeros_128, "MUTE": mute_window}),
        _case_dict("pub_04_mute_mixed", "mute", {"A": _make_word(STEPS, (1, 0, 1, 1, 0, 1, 0, 1)), "MUTE": mute_window}),
        _case_dict("pub_05_mute_alt", "mute", {"A": _make_word(STEPS, (0, 1, 0, 1, 0, 1, 0, 1)), "MUTE": mute_window}),
    )
    rng = random.Random(seed)
    hid: list[dict[str, Any]] = []
    # 6 hold cases
    hold_words = [
        (1,) * 8,
        (0,) * 8,
        (1, 0, 1, 0, 1, 0, 1, 0),
        _int_to_bits(rng.randrange(1, 256), 8),
        _int_to_bits(rng.randrange(1, 256), 8),
        _int_to_bits(rng.randrange(1, 256), 8),
    ]
    for idx, w in enumerate(hold_words):
        hid.append(_case_dict(f"hid_hold_{idx:02d}", "hold", {"A": _make_word(STEPS, w), "MUTE": zeros_128}))

    # 18 mute cases (all 8 single-bit phases + all_ones + all_zeros + 8 random)
    mute_words = (
        [(1,) * 8, (0,) * 8]
        + [tuple(1 if j == i else 0 for j in range(8)) for i in range(8)]
        + [_int_to_bits(rng.randrange(1, 256), 8) for _ in range(8)]
    )
    for idx, w in enumerate(mute_words):
        hid.append(_case_dict(f"hid_mute_{idx:02d}", "mute", {"A": _make_word(STEPS, w), "MUTE": mute_window}))

    return pub, tuple(hid)


def _build_e3_3_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    zeros_128 = (0,) * STEPS
    reset_window = _make_pulse(STEPS, list(range(36, 44)))
    pub = (
        _case_dict("pub_00_hold_unmasked", "hold", {"A": _make_word(STEPS, (1, 0, 1, 1, 0, 1, 0, 0)), "MASK": zeros_128, "RESET": zeros_128}),
        _case_dict("pub_01_hold_partial_mask", "hold", {"A": _make_word(STEPS, (1,) * 8), "MASK": _make_word(STEPS, (0, 1, 0, 1, 1, 0, 0, 1)), "RESET": zeros_128}),
        _case_dict("pub_02_hold_mask_only", "hold", {"A": zeros_128, "MASK": _make_word(STEPS, (1, 1, 0, 1, 0, 1, 0, 1)), "RESET": zeros_128}),
        _case_dict("pub_03_reset_ones", "reset", {"A": _make_word(STEPS, (1,) * 8), "MASK": zeros_128, "RESET": reset_window}),
        _case_dict("pub_04_reset_masked", "reset", {"A": _make_word(STEPS, (1, 1, 1, 0, 1, 1, 0, 1)), "MASK": _make_word(STEPS, (0, 1, 0, 0, 1, 0, 1, 0)), "RESET": reset_window}),
        _case_dict("pub_05_reset_zeros", "reset", {"A": zeros_128, "MASK": zeros_128, "RESET": reset_window}),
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
                {"A": _make_word(STEPS, a_bits), "MASK": _make_word(STEPS, m_bits), "RESET": zeros_128},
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
                {"A": _make_word(STEPS, a_bits), "MASK": _make_word(STEPS, m_bits), "RESET": reset_window},
            )
        )
    return pub, tuple(hid)


def _build_e3_4_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    sel_0 = (0,) * STEPS
    sel_1 = (1,) * STEPS
    sel_sw = tuple(0 if t < 48 else 1 for t in range(STEPS))
    pub = (
        _case_dict("pub_00_sel0_mixed", "sel0", {"A": _make_word(STEPS, (1, 0, 1, 1, 0, 1, 0, 0)), "SEL": sel_0}),
        _case_dict("pub_01_sel0_ones", "sel0", {"A": _make_word(STEPS, (1,) * 8), "SEL": sel_0}),
        _case_dict("pub_02_sel1_mixed", "sel1", {"A": _make_word(STEPS, (1, 0, 1, 1, 0, 1, 0, 0)), "SEL": sel_1}),
        _case_dict("pub_03_sel1_ones", "sel1", {"A": _make_word(STEPS, (1,) * 8), "SEL": sel_1}),
        _case_dict("pub_04_switch_mixed", "switch", {"A": _make_word(STEPS, (1, 1, 0, 1, 0, 0, 1, 0)), "SEL": sel_sw}),
        _case_dict("pub_05_switch_ones", "switch", {"A": _make_word(STEPS, (1,) * 8), "SEL": sel_sw}),
    )
    rng = random.Random(seed)
    hid: list[dict[str, Any]] = []
    for idx in range(7):
        w = (0,) * 8 if idx == 0 else ((1,) * 8 if idx == 1 else _int_to_bits(rng.randrange(1, 256), 8))
        hid.append(_case_dict(f"hid_sel0_{idx:02d}", "sel0", {"A": _make_word(STEPS, w), "SEL": sel_0}))
    for idx in range(7):
        w = (0,) * 8 if idx == 0 else ((1,) * 8 if idx == 1 else _int_to_bits(rng.randrange(1, 256), 8))
        hid.append(_case_dict(f"hid_sel1_{idx:02d}", "sel1", {"A": _make_word(STEPS, w), "SEL": sel_1}))
    for idx in range(10):
        if idx == 0:
            w = (0,) * 8
        elif idx == 1:
            w = (1,) * 8
        elif idx < 6:
            w = tuple(1 if j == (idx - 2) * 2 else 0 for j in range(8))
        else:
            w = _int_to_bits(rng.randrange(1, 256), 8)
        hid.append(_case_dict(f"hid_switch_{idx:02d}", "switch", {"A": _make_word(STEPS, w), "SEL": sel_sw}))
    return pub, tuple(hid)


# ---------------------------------------------------------------------------
# Frozen Task Registry (4 Phase I + 12 Phase II = 16 tasks)
# ---------------------------------------------------------------------------


def _build_all_private_specs() -> dict[str, _PrivateTaskSpec]:
    specs: list[_PrivateTaskSpec] = []

    def _register(
        task_id: str,
        phase: str,
        family: str,
        width: int,
        height: int,
        inputs: dict[str, Coord],
        outputs: dict[str, Coord],
        max_sim_calls: int,
        description: str,
        port_specs: tuple[_PortEvalSpec, ...],
        pub_cases: tuple[dict[str, Any], ...],
        hid_cases: tuple[dict[str, Any], ...],
    ) -> None:
        handle = TaskHandle(
            task_id=task_id,
            phase=phase,
            family=family,
            width=width,
            height=height,
            inputs=dict(inputs),
            outputs=dict(outputs),
            max_sim_calls=max_sim_calls,
            steps=STEPS,
            public_cases=pub_cases,
            description=description,
            _port_specs=port_specs,
        )
        specs.append(_PrivateTaskSpec(handle=handle, _hidden_cases=hid_cases))

    # --- Phase I: 4 Warmup tasks (max_sim_calls = 3000) ---
    pub, hid = _build_clock_cases(
        6,
        _JUDGE_SEED_BASE + 1,
        [("pub_00_p0", [0]), ("pub_01_p5", [5]), ("pub_02_pair02", [0, 2]), ("pub_03_zero", [])],
    )
    _register(
        "W1_clock6",
        PHASE1_NAME,
        "W_CLOCK",
        10,
        7,
        {"A": (1, 3)},
        {"B": (8, 3)},
        PHASE1_MAX_SIM_CALLS,
        "Zegar / pętla okresu 6 na planszy 10x7 (Delta in 1..20).",
        (_PortEvalSpec("B", 1, 20, lambda c, d: _clock_masks(c, d, 6)),),
        pub,
        hid,
    )

    pub, hid = _build_clock_cases(
        8,
        _JUDGE_SEED_BASE + 2,
        [("pub_00_p0", [0]), ("pub_01_p5", [5]), ("pub_02_pair03", [0, 3]), ("pub_03_zero", [])],
    )
    _register(
        "W2_clock8",
        PHASE1_NAME,
        "W_CLOCK",
        11,
        7,
        {"A": (1, 3)},
        {"B": (9, 3)},
        PHASE1_MAX_SIM_CALLS,
        "Zegar / pętla okresu 8 na planszy 11x7 (Delta in 1..22).",
        (_PortEvalSpec("B", 1, 22, lambda c, d: _clock_masks(c, d, 8)),),
        pub,
        hid,
    )

    pub, hid = _build_clock_cases(
        12,
        _JUDGE_SEED_BASE + 3,
        [("pub_00_p0", [0]), ("pub_01_p7", [7]), ("pub_02_pair03", [0, 3]), ("pub_03_zero", [])],
    )
    _register(
        "W3_clock12",
        PHASE1_NAME,
        "W_CLOCK",
        12,
        8,
        {"A": (1, 4)},
        {"B": (10, 4)},
        PHASE1_MAX_SIM_CALLS,
        "Zegar / pętla okresu 12 na planszy 12x8 (Delta in 1..24).",
        (_PortEvalSpec("B", 1, 24, lambda c, d: _clock_masks(c, d, 12)),),
        pub,
        hid,
    )

    pub, hid = _build_dual_echo_cases(_JUDGE_SEED_BASE + 4)
    _register(
        "W4_dual_echo",
        PHASE1_NAME,
        "W_ECHO",
        12,
        8,
        {"A": (1, 4)},
        {"B": (10, 4)},
        PHASE1_MAX_SIM_CALLS,
        "Podwójne echo B(t) = A(t-Delta) XOR A(t-Delta-2) na planszy 12x8 (Delta in 1..24).",
        (_PortEvalSpec("B", 1, 24, _dual_echo_masks),),
        pub,
        hid,
    )

    # --- Phase II Family E1: Memory + Blind RESET (4 tasks, max_sim_calls = 6000) ---
    e1_defs = [
        ("E1_1_mem6_reset", 6, 12, 8, {"A": (1, 4), "RESET": (6, 1)}, {"B": (10, 4)}, 11),
        ("E1_2_mem8_reset", 8, 12, 8, {"A": (1, 4), "RESET": (7, 0)}, {"B": (10, 4)}, 12),
        ("E1_3_mem12_reset", 12, 14, 8, {"A": (1, 4), "RESET": (7, 0)}, {"B": (12, 4)}, 13),
        ("E1_4_mem8_reset_shifted", 8, 13, 8, {"A": (1, 2), "RESET": (7, 7)}, {"B": (11, 5)}, 14),
    ]
    for tid, wlen, w, h, ins, outs, s_off in e1_defs:
        pub, hid = _build_e1_cases(wlen, _JUDGE_SEED_BASE + s_off)
        _register(
            tid,
            PHASE2_NAME,
            "E1_MEM_RESET",
            w,
            h,
            ins,
            outs,
            PHASE2_MAX_SIM_CALLS,
            f"Pamięć {wlen}-bitowa z ślepym kasowaniem RESET i ponownym zapisem (Delta in 1..24).",
            (_PortEvalSpec("B", 1, 24, lambda c, d, wl=wlen: _e1_mem_reset_masks(c, d, wl)),),
            pub,
            hid,
        )

    # --- Phase II Family E2: Nonlinear Stream Gating & Logic Composition (4 tasks) ---
    pub, hid = _build_e2_cases(("A", "CTRL"), _JUDGE_SEED_BASE + 21)
    _register(
        "E2_1_inhibit",
        PHASE2_NAME,
        "E2_LOGIC",
        10,
        7,
        {"A": (1, 5), "CTRL": (3, 1)},
        {"B": (8, 4)},
        PHASE2_MAX_SIM_CALLS,
        "Bramka INHIBIT: B = A AND NOT CTRL (Delta in 1..24).",
        (
            _PortEvalSpec(
                "B",
                1,
                24,
                lambda c, d: _e2_port_masks(
                    c, d, lambda inp, u: 1 if (inp["A"][u] and not inp["CTRL"][u]) else 0
                ),
            ),
        ),
        pub,
        hid,
    )

    pub, hid = _build_e2_cases(("A", "C1", "C2"), _JUDGE_SEED_BASE + 22)
    _register(
        "E2_2_dual_mask",
        PHASE2_NAME,
        "E2_LOGIC",
        12,
        8,
        {"A": (1, 5), "C1": (3, 1), "C2": (7, 1)},
        {"B": (10, 4)},
        PHASE2_MAX_SIM_CALLS,
        "Podwójna maska: B = A AND NOT C1 AND NOT C2 (Delta in 1..24).",
        (
            _PortEvalSpec(
                "B",
                1,
                24,
                lambda c, d: _e2_port_masks(
                    c,
                    d,
                    lambda inp, u: 1
                    if (inp["A"][u] and not inp["C1"][u] and not inp["C2"][u])
                    else 0,
                ),
            ),
        ),
        pub,
        hid,
    )

    pub, hid = _build_e2_cases(("A1", "A2"), _JUDGE_SEED_BASE + 23)
    _register(
        "E2_3_and_gate",
        PHASE2_NAME,
        "E2_LOGIC",
        12,
        8,
        {"A1": (1, 5), "A2": (3, 1)},
        {"B": (10, 5)},
        PHASE2_MAX_SIM_CALLS,
        "Bramka AND: B = A1 AND A2 (Delta in 1..24).",
        (
            _PortEvalSpec(
                "B",
                1,
                24,
                lambda c, d: _e2_port_masks(
                    c, d, lambda inp, u: 1 if (inp["A1"][u] and inp["A2"][u]) else 0
                ),
            ),
        ),
        pub,
        hid,
    )

    pub, hid = _build_e2_cases(("A", "SEL"), _JUDGE_SEED_BASE + 24)
    _register(
        "E2_4_demux",
        PHASE2_NAME,
        "E2_LOGIC",
        12,
        8,
        {"A": (1, 5), "SEL": (3, 1)},
        {"B1": (10, 2), "B2": (10, 6)},
        PHASE2_MAX_SIM_CALLS,
        "Demultiplekser: B1 = A AND NOT SEL, B2 = A AND SEL (Delta_1, Delta_2 in 1..24).",
        (
            _PortEvalSpec(
                "B1",
                1,
                24,
                lambda c, d: _e2_port_masks(
                    c, d, lambda inp, u: 1 if (inp["A"][u] and not inp["SEL"][u]) else 0
                ),
            ),
            _PortEvalSpec(
                "B2",
                1,
                24,
                lambda c, d: _e2_port_masks(
                    c, d, lambda inp, u: 1 if (inp["A"][u] and inp["SEL"][u]) else 0
                ),
            ),
        ),
        pub,
        hid,
    )

    # --- Phase II Family E3: Composite Stateful + Gated Devices (4 tasks) ---
    pub, hid = _build_e3_1_cases(_JUDGE_SEED_BASE + 31)
    _register(
        "E3_1_masked_write_mem8",
        PHASE2_NAME,
        "E3_COMPOSITE",
        13,
        8,
        {"A": (1, 5), "MASK": (3, 1)},
        {"B": (11, 4)},
        PHASE2_MAX_SIM_CALLS,
        "Maskowany zapis do pamięci 8-bit: w = A AND NOT MASK, 4 okrążenia (Delta in 1..24).",
        (_PortEvalSpec("B", 1, 24, _e3_1_masked_mem8_masks),),
        pub,
        hid,
    )

    pub, hid = _build_e3_2_cases(_JUDGE_SEED_BASE + 32)
    _register(
        "E3_2_non_destructive_mute_mem8",
        PHASE2_NAME,
        "E3_COMPOSITE",
        13,
        8,
        {"A": (1, 5), "MUTE": (7, 1)},
        {"B": (11, 4)},
        PHASE2_MAX_SIM_CALLS,
        "Pamięć 8-bit z nieniszczącym wyciszeniem wyjścia MUTE (Delta in 1..22).",
        (_PortEvalSpec("B", 1, 22, _e3_2_mute_mem8_masks),),
        pub,
        hid,
    )

    pub, hid = _build_e3_3_cases(_JUDGE_SEED_BASE + 33)
    _register(
        "E3_3_masked_mem8_with_reset",
        PHASE2_NAME,
        "E3_COMPOSITE",
        14,
        9,
        {"A": (1, 5), "MASK": (3, 1), "RESET": (9, 1)},
        {"B": (12, 4)},
        PHASE2_MAX_SIM_CALLS,
        "Maskowany zapis pamięci 8-bit + ślepe kasowanie RESET (Delta in 1..24).",
        (_PortEvalSpec("B", 1, 24, _e3_3_masked_reset_masks),),
        pub,
        hid,
    )

    pub, hid = _build_e3_4_cases(_JUDGE_SEED_BASE + 34)
    _register(
        "E3_4_switched_mem8_demux",
        PHASE2_NAME,
        "E3_COMPOSITE",
        14,
        9,
        {"A": (1, 5), "SEL": (7, 1)},
        {"B1": (12, 2), "B2": (12, 6)},
        PHASE2_MAX_SIM_CALLS,
        "Pamięć 8-bit przełączana w locie demultiplekserem SEL -> B1 / B2 (Delta in 1..26).",
        (
            _PortEvalSpec("B1", 1, 26, lambda c, d: _e3_4_port_masks(c, d, "B1")),
            _PortEvalSpec("B2", 1, 26, lambda c, d: _e3_4_port_masks(c, d, "B2")),
        ),
        pub,
        hid,
    )

    return {spec.handle.task_id: spec for spec in specs}


_PRIVATE_SPECS: dict[str, _PrivateTaskSpec] = _build_all_private_specs()

PHASE1_TASK_IDS: tuple[str, ...] = tuple(
    tid for tid, spec in _PRIVATE_SPECS.items() if spec.handle.phase == PHASE1_NAME
)
PHASE2_TASK_IDS: tuple[str, ...] = tuple(
    tid for tid, spec in _PRIVATE_SPECS.items() if spec.handle.phase == PHASE2_NAME
)
ALL_TASK_IDS: tuple[str, ...] = PHASE1_TASK_IDS + PHASE2_TASK_IDS


class Noga01HraJudge:
    """Frozen judge interface providing isolated TaskHandles, BudgetedSimulators, and binary submit."""

    def list_task_ids(self, phase: str | None = None) -> tuple[str, ...]:
        if phase is None:
            return ALL_TASK_IDS
        if phase == PHASE1_NAME:
            return PHASE1_TASK_IDS
        if phase == PHASE2_NAME:
            return PHASE2_TASK_IDS
        raise ValueError(f"Unknown phase={phase!r}.")

    def get_task_handle(self, task_id: str) -> TaskHandle:
        spec = _PRIVATE_SPECS.get(task_id)
        if spec is None:
            raise KeyError(f"Unknown task_id={task_id!r}.")
        h = spec.handle
        return TaskHandle(
            task_id=h.task_id,
            phase=h.phase,
            family=h.family,
            width=h.width,
            height=h.height,
            inputs=dict(h.inputs),
            outputs=dict(h.outputs),
            max_sim_calls=h.max_sim_calls,
            steps=h.steps,
            public_cases=_clone_cases(h.public_cases),
            description=h.description,
            _port_specs=h._port_specs,
        )

    def make_budgeted_simulator(self, task_id: str) -> BudgetedSimulator:
        return BudgetedSimulator(self.get_task_handle(task_id))

    def submit(
        self,
        task_id: str,
        circuit: Circuit,
        *,
        sim_calls_used: int | None = None,
    ) -> SubmissionVerdict:
        """Evaluate submitted circuit on both public_cases and frozen hidden_cases (binary 1/0)."""
        spec = _PRIVATE_SPECS.get(task_id)
        if spec is None:
            raise KeyError(f"Unknown task_id={task_id!r}.")
        handle = spec.handle

        # Enforce strict structural contract (dimensions, ports, physics, no disabled)
        validator = BudgetedSimulator(handle)
        try:
            validator._validate_circuit_contract(circuit)
            circuit.validate()
        except (TypeError, ValueError) as exc:
            return SubmissionVerdict(
                task_id=task_id,
                phase=handle.phase,
                family=handle.family,
                passed=0,
                public_passed=False,
                hidden_passed=False,
                matched_delta=None,
                bit_accuracy_hidden=0.0,
                sim_calls_used=sim_calls_used,
                reason=f"Contract violation: {exc}",
            )

        if sim_calls_used is not None and sim_calls_used > handle.max_sim_calls:
            return SubmissionVerdict(
                task_id=task_id,
                phase=handle.phase,
                family=handle.family,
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
            for c in handle.public_cases
        ]
        hid_outputs = [
            simulate_bitboard(circuit, c["inputs"], steps=STEPS, record_frames=False).outputs
            for c in spec._hidden_cases
        ]

        pub_ok, _, _ = _evaluate_cases_multiport(handle._port_specs, handle.public_cases, pub_outputs)
        hid_ok, hid_acc, _ = _evaluate_cases_multiport(
            handle._port_specs, spec._hidden_cases, hid_outputs
        )
        # Joint check guarantees ONE single consistent Delta across BOTH public and hidden sets
        combined_ok, _, combined_details = _evaluate_cases_multiport(
            handle._port_specs,
            handle.public_cases + spec._hidden_cases,
            pub_outputs + hid_outputs,
        )

        passed_int = 1 if (pub_ok and hid_ok and combined_ok) else 0
        return SubmissionVerdict(
            task_id=task_id,
            phase=handle.phase,
            family=handle.family,
            passed=passed_int,
            public_passed=pub_ok,
            hidden_passed=hid_ok and combined_ok,
            matched_delta=combined_details["matched_delta"] if passed_int == 1 else None,
            bit_accuracy_hidden=round(hid_acc, 6),
            sim_calls_used=sim_calls_used,
            reason="OK" if passed_int == 1 else "Failed hidden or joint consistency check",
        )
