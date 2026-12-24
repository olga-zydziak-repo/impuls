"""Frozen S0 judge for NOGA_03_CSD: 8 Phase I dev-ladder tasks (2 rounds) + 16 Phase II exam tasks.

This file belongs to the immutable judges/ zone protected by judges/FROZEN_MANIFEST.json.
CsdTaskHandle exposes ONLY grid dimensions, anonymous ports P0..P2 / Q0..Q1, max_sim_calls,
steps=128, and raw public_inputs (no check_case_set, no family, no description, no _port_specs,
no hidden cases). Every candidate evaluation pays from CsdBudgetedSimulator's hard counter.

Reuses the 20 inherited Phase I + Phase II (R1..R3) specifications verbatim from the frozen
judges.noga02_rsi_judge module without modifying it, and adds 4 new Phase II tasks in family
R4_COALITION: R4_1_majority3_carry, R4_2_masked_mute_mem6, R4_3_burst_011_detector, and
R4_4_dual_muted_mem6_2out.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from judges.noga02_rsi_judge import (
    _PRIVATE_SPECS_02,
    PHASE1_MAX_SIM_CALLS,
    PHASE1_NAME,
    PHASE2_MAX_SIM_CALLS,
    PHASE2_NAME,
    PHASE2_ROUND_NAME,
    ROUND_IA_NAME,
    ROUND_IB_NAME,
    STEPS,
    BudgetExceededError,
    _case_dict,
    _clone_public_inputs,
    _comb_port_masks,
    _evaluate_cases_multiport,
    _int_to_bits,
    _make_private_public_evaluator,
    _make_pulse,
    _make_word,
    _masks_from_expected_pairs,
    _PortEvalSpec,
)
from sim.grid import Circuit, Coord, PhysicsConfig, SimulationResult, simulate_bitboard

CONFIRMATORY_SEEDS_03: tuple[int, ...] = (301, 302, 303, 304, 305)

_JUDGE_SEED_BASE_03 = 20261224


@dataclass(frozen=True, slots=True)
class CsdSubmissionVerdict:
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


# ---------------------------------------------------------------------------
# Private bit-mask checkers for family R4_COALITION
# ---------------------------------------------------------------------------


def _r4_2_masked_mute_mem6_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    inp_p0 = case["inputs"]["P0"]
    inp_p1 = case["inputs"]["P1"]
    w = tuple(1 if (inp_p0[i] and not inp_p1[i]) else 0 for i in range(6))
    kind = case["kind"]

    if all(b == 0 for b in w):
        return _masks_from_expected_pairs([(t, 0) for t in range(STEPS)])

    pairs: list[tuple[int, int]] = [(t, 0) for t in range(delta)]

    if kind == "hold":
        for m in range(10):
            base = delta + 6 * m
            for i in range(6):
                pairs.append((base + i, w[i]))
    elif kind == "mute":
        # First lap in delta..delta+5 (max delta=24 => ends <=29; P2[32..55]=1 cannot reach Q0 before t=38)
        for i in range(6):
            pairs.append((delta + i, w[i]))
        # Silence window during non-destructive external mute
        for t in range(42, 54):
            pairs.append((t, 0))
        # Recovery: all full laps delta + 6*m within t=72..119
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
        raise ValueError(f"Unknown R4_2 case kind: {kind!r}")

    return _masks_from_expected_pairs(pairs)


def _r4_3_burst_011_masks(case: Mapping[str, Any], delta: int) -> tuple[int, int, int]:
    inp_p0 = case["inputs"]["P0"]
    pairs: list[tuple[int, int]] = []
    for t in range(STEPS):
        a = inp_p0[t - delta] if t >= delta else 0
        b = inp_p0[t - delta - 2] if t >= delta + 2 else 0
        c = inp_p0[t - delta - 4] if t >= delta + 4 else 0
        pairs.append((t, 1 if (a and b and (not c)) else 0))
    return _masks_from_expected_pairs(pairs)


def _r4_4_dual_muted_mem6_masks(
    case: Mapping[str, Any],
    delta: int,
    port_name: str,
) -> tuple[int, int, int]:
    w = tuple(case["inputs"]["P0"][:6])
    kind = case["kind"]

    if all(b == 0 for b in w):
        return _masks_from_expected_pairs([(t, 0) for t in range(STEPS)])

    if port_name == "Q0":
        is_muted = kind in ("mute_q0_only", "mute_both")
    elif port_name == "Q1":
        is_muted = kind in ("mute_q1_only", "mute_both")
    else:
        raise ValueError(f"Unknown port_name: {port_name!r}")

    if kind not in ("hold_both", "mute_q0_only", "mute_q1_only", "mute_both"):
        raise ValueError(f"Unknown R4_4 case kind: {kind!r}")

    pairs: list[tuple[int, int]] = [(t, 0) for t in range(delta)]

    if not is_muted:
        # Unmuted port plays continuously for 14 full laps (spans before, during, and after mute window)
        for m in range(14):
            base = delta + 6 * m
            for i in range(6):
                pairs.append((base + i, w[i]))
    else:
        # Muted port: first lap in delta..delta+5, silence in 42..53, full recovery in 72..119
        for i in range(6):
            pairs.append((delta + i, w[i]))
        for t in range(42, 54):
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

    return _masks_from_expected_pairs(pairs)


# ---------------------------------------------------------------------------
# Deterministic case builders for family R4_COALITION (6 public + 24 hidden)
# ---------------------------------------------------------------------------


def _build_r4_1_majority3_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    rng = random.Random(seed)
    input_names = ("P0", "P1", "P2")
    pub: list[dict[str, Any]] = []

    # pub_00_truth_table: exhaustive 8 three-bit combinations spaced every 4 steps
    tt = {name: [0] * STEPS for name in input_names}
    for combo in range(8):
        t = combo * 4
        tt["P0"][t] = (combo >> 0) & 1
        tt["P1"][t] = (combo >> 1) & 1
        tt["P2"][t] = (combo >> 2) & 1
    pub.append(_case_dict("pub_00_truth_table", "stream", tt))

    # pub_01_p0_p1_only: P2 == 0 everywhere; isolates subgoal P0 AND P1
    c1 = {"P0": [0] * STEPS, "P1": [0] * STEPS, "P2": [0] * STEPS}
    p01_pattern = (
        (1, 0),
        (0, 1),
        (1, 1),
        (0, 0),
        (1, 1),
        (1, 0),
        (0, 1),
        (1, 1),
        (0, 0),
        (1, 0),
        (1, 1),
        (0, 1),
    )
    for idx, (b0, b1) in enumerate(p01_pattern):
        t = idx * 3
        c1["P0"][t] = b0
        c1["P1"][t] = b1
    for t in range(44, 60):
        c1["P0"][t] = 1 if (t % 2 == 0 or t % 5 == 0) else 0
        c1["P1"][t] = 1 if (t % 3 != 0) else 0
    for t in (70, 71, 75, 80, 81, 90):
        c1["P0"][t] = 1
        c1["P1"][t] = 1 if t in (70, 80, 81, 90) else 0
    pub.append(_case_dict("pub_01_p0_p1_only", "stream", c1))

    # pub_02_p2_high_window: P2=1 on active windows with all (P0,P1) combos; outside windows P0&P1 never both 1
    # Isolates subgoal P2 AND (P0 OR P1) cleanly while rejecting unconstrained P0 OR P1 and P2 alone.
    c2 = {"P0": [0] * STEPS, "P1": [0] * STEPS, "P2": [0] * STEPS}
    active_windows = list(range(0, 24)) + list(range(32, 56)) + list(range(64, 88))
    for t in active_windows:
        c2["P2"][t] = 1
        phase = t % 4
        if phase == 1:
            c2["P0"][t] = 1
        elif phase == 2:
            c2["P1"][t] = 1
        elif phase == 3:
            c2["P0"][t] = 1
            c2["P1"][t] = 1
    # Outside P2=1 windows, send isolated single-port P0 or P1 pulses (expected output: 0)
    for t in (25, 27, 58, 60, 90):
        c2["P0"][t] = 1
    for t in (26, 29, 59, 62, 92):
        c2["P1"][t] = 1
    pub.append(_case_dict("pub_02_p2_high_window", "stream", c2))

    # pub_03_single_port_pulses: at most one port active per timestep -> Q0 must be 0 on 0..127
    c3 = {"P0": [0] * STEPS, "P1": [0] * STEPS, "P2": [0] * STEPS}
    for t in range(0, 96, 3):
        port = input_names[(t // 3) % 3]
        c3[port][t] = 1
    for t in (1, 10, 22, 43, 67, 88):
        if c3["P0"][t] == 0 and c3["P1"][t] == 0 and c3["P2"][t] == 0:
            c3[input_names[t % 3]][t] = 1
    pub.append(_case_dict("pub_03_single_port_pulses", "stream", c3))

    # pub_04_random_a, pub_05_random_b
    for label, p_on in (("pub_04_random_a", 0.5), ("pub_05_random_b", 0.5)):
        streams = {
            name: [1 if (t < 96 and rng.random() < p_on) else 0 for t in range(STEPS)]
            for name in input_names
        }
        pub.append(_case_dict(label, "stream", streams))

    # 24 hidden cases: silence, all-ones, single-port-only, pairwise, and random densities 0.25/0.5/0.75
    hid: list[dict[str, Any]] = []
    # hid_00: silence
    hid.append(_case_dict("hid_00_silence", "stream", {n: [0] * STEPS for n in input_names}))
    # hid_01: all ones 0..95
    hid.append(
        _case_dict(
            "hid_01_all_ones",
            "stream",
            {n: [1 if t < 96 else 0 for t in range(STEPS)] for n in input_names},
        )
    )
    # hid_02..hid_04: single active port only
    for idx, active_port in enumerate(input_names):
        streams = {
            n: ([1 if (t < 96 and (t % 2 == 0 or t % 5 == 0)) else 0 for t in range(STEPS)] if n == active_port else [0] * STEPS)
            for n in input_names
        }
        hid.append(_case_dict(f"hid_{2 + idx:02d}_only_{active_port.lower()}", "stream", streams))
    # hid_05..hid_07: pairwise active (third port silent)
    for idx, silent_port in enumerate(("P2", "P1", "P0")):
        streams = {
            n: ([0] * STEPS if n == silent_port else [1 if (t < 96 and rng.random() < 0.5) else 0 for t in range(STEPS)])
            for n in input_names
        }
        hid.append(_case_dict(f"hid_{5 + idx:02d}_pair_no_{silent_port.lower()}", "stream", streams))
    # hid_08..hid_23: 16 random streams across densities 0.25, 0.5, 0.75
    for idx in range(8, 24):
        p_on = 0.25 if idx < 13 else (0.5 if idx < 19 else 0.75)
        streams = {
            n: [1 if (t < 96 and rng.random() < p_on) else 0 for t in range(STEPS)]
            for n in input_names
        }
        hid.append(_case_dict(f"hid_{idx:02d}", "stream", streams))

    return tuple(pub), tuple(hid)


def _build_r4_2_masked_mute_mem6_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    zeros_128 = (0,) * STEPS
    mute_window = _make_pulse(STEPS, list(range(32, 56)))
    pub = (
        _case_dict(
            "pub_00_hold_unmasked",
            "hold",
            {"P0": _make_word(STEPS, (1, 0, 1, 1, 0, 1)), "P1": zeros_128, "P2": zeros_128},
        ),
        _case_dict(
            "pub_01_hold_masked",
            "hold",
            {
                "P0": _make_word(STEPS, (1, 1, 1, 1, 1, 1)),
                "P1": _make_word(STEPS, (0, 1, 0, 1, 1, 0)),
                "P2": zeros_128,
            },
        ),
        _case_dict(
            "pub_02_hold_mask_only",
            "hold",
            {"P0": zeros_128, "P1": _make_word(STEPS, (1, 1, 0, 1, 0, 1)), "P2": zeros_128},
        ),
        _case_dict(
            "pub_03_mute_ones",
            "mute",
            {"P0": _make_word(STEPS, (1, 1, 1, 1, 1, 1)), "P1": zeros_128, "P2": mute_window},
        ),
        _case_dict(
            "pub_04_mute_masked",
            "mute",
            {
                "P0": _make_word(STEPS, (1, 1, 1, 0, 1, 1)),
                "P1": _make_word(STEPS, (0, 1, 0, 0, 1, 0)),
                "P2": mute_window,
            },
        ),
        _case_dict(
            "pub_05_mute_zeros",
            "mute",
            {"P0": zeros_128, "P1": zeros_128, "P2": mute_window},
        ),
    )

    rng = random.Random(seed)
    hid: list[dict[str, Any]] = []

    # 8 hold cases
    hold_pairs: list[tuple[tuple[int, ...], tuple[int, ...]]] = [
        ((1,) * 6, (0,) * 6),
        ((1,) * 6, (1,) * 6),
        ((0,) * 6, (1,) * 6),
        ((0,) * 6, (0,) * 6),
    ] + [
        (_int_to_bits(rng.randrange(0, 64), 6), _int_to_bits(rng.randrange(0, 64), 6))
        for _ in range(4)
    ]
    for idx, (a_bits, m_bits) in enumerate(hold_pairs):
        hid.append(
            _case_dict(
                f"hid_hold_{idx:02d}",
                "hold",
                {"P0": _make_word(STEPS, a_bits), "P1": _make_word(STEPS, m_bits), "P2": zeros_128},
            )
        )

    # 16 mute cases
    mute_pairs: list[tuple[tuple[int, ...], tuple[int, ...]]] = [
        ((1,) * 6, (0,) * 6),
        ((0,) * 6, (0,) * 6),
        ((0,) * 6, (1,) * 6),
        ((1,) * 6, (1,) * 6),
    ]
    # Single surviving bit at each position 0..5 with non-trivial mask on other bits
    for bit_pos in range(6):
        a_bits = tuple(1 if j in (bit_pos, (bit_pos + 2) % 6) else 0 for j in range(6))
        m_bits = tuple(1 if j == (bit_pos + 2) % 6 else 0 for j in range(6))
        mute_pairs.append((a_bits, m_bits))
    for _ in range(6):
        a_bits = _int_to_bits(rng.randrange(1, 64), 6)
        m_bits = _int_to_bits(rng.randrange(0, 64), 6)
        mute_pairs.append((a_bits, m_bits))

    for idx, (a_bits, m_bits) in enumerate(mute_pairs):
        hid.append(
            _case_dict(
                f"hid_mute_{idx:02d}",
                "mute",
                {"P0": _make_word(STEPS, a_bits), "P1": _make_word(STEPS, m_bits), "P2": mute_window},
            )
        )

    return pub, tuple(hid)


def _build_r4_3_burst_011_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    rng = random.Random(seed)
    pub = (
        _case_dict(
            "pub_00_pairs_011",
            "burst011",
            {"P0": _make_pulse(STEPS, [2, 4, 20, 22, 41, 43, 60, 62])},
        ),
        _case_dict(
            "pub_01_long_blocks",
            "burst011",
            {
                "P0": _make_pulse(
                    STEPS,
                    list(range(0, 8)) + list(range(20, 28)) + [40, 42, 44, 46, 48],
                )
            },
        ),
        _case_dict(
            "pub_02_isolated_spikes",
            "burst011",
            {"P0": _make_pulse(STEPS, [0, 6, 12, 20, 35, 50, 70, 88])},
        ),
        _case_dict("pub_03_silence", "burst011", {"P0": (0,) * STEPS}),
        _case_dict(
            "pub_04_random_a",
            "burst011",
            {"P0": tuple(1 if (t < 96 and rng.random() < 0.5) else 0 for t in range(STEPS))},
        ),
        _case_dict(
            "pub_05_random_b",
            "burst011",
            {"P0": tuple(1 if (t < 96 and rng.random() < 0.65) else 0 for t in range(STEPS))},
        ),
    )

    hid: list[dict[str, Any]] = [
        _case_dict("hid_00_silence", "burst011", {"P0": (0,) * STEPS}),
        _case_dict(
            "hid_01_isolated_10001000",
            "burst011",
            {"P0": _make_pulse(STEPS, [0, 4, 8, 12, 20, 24, 40, 44, 60, 64])},
        ),
        _case_dict(
            "hid_02_long_block16",
            "burst011",
            {"P0": _make_pulse(STEPS, list(range(0, 16)))},
        ),
        _case_dict(
            "hid_03_even_block",
            "burst011",
            {"P0": _make_pulse(STEPS, [0, 2, 4, 6, 8, 10, 12, 30, 32, 34, 36])},
        ),
        _case_dict(
            "hid_04_pairs_only",
            "burst011",
            {"P0": _make_pulse(STEPS, [0, 2, 10, 12, 21, 23, 35, 37, 60, 62])},
        ),
        _case_dict(
            "hid_05_triples",
            "burst011",
            {"P0": _make_pulse(STEPS, [0, 2, 4, 15, 17, 19, 40, 42, 44, 70, 72, 74])},
        ),
    ]
    for idx in range(6, 24):
        p_on = 0.3 if idx < 12 else (0.5 if idx < 18 else 0.7)
        seq = tuple(1 if (t < 96 and rng.random() < p_on) else 0 for t in range(STEPS))
        hid.append(_case_dict(f"hid_{idx:02d}", "burst011", {"P0": seq}))

    return pub, tuple(hid)


def _build_r4_4_dual_muted_mem6_cases(
    seed: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    zeros_128 = (0,) * STEPS
    mute_window = _make_pulse(STEPS, list(range(32, 56)))
    pub = (
        _case_dict(
            "pub_00_hold_both",
            "hold_both",
            {"P0": _make_word(STEPS, (1, 0, 1, 1, 0, 1)), "P1": zeros_128, "P2": zeros_128},
        ),
        _case_dict(
            "pub_01_mute_q0_only",
            "mute_q0_only",
            {"P0": _make_word(STEPS, (1, 1, 0, 1, 0, 1)), "P1": mute_window, "P2": zeros_128},
        ),
        _case_dict(
            "pub_02_mute_q1_only",
            "mute_q1_only",
            {"P0": _make_word(STEPS, (1, 0, 1, 0, 1, 1)), "P1": zeros_128, "P2": mute_window},
        ),
        _case_dict(
            "pub_03_mute_both_ones",
            "mute_both",
            {"P0": _make_word(STEPS, (1,) * 6), "P1": mute_window, "P2": mute_window},
        ),
        _case_dict(
            "pub_04_mute_both_zeros",
            "mute_both",
            {"P0": zeros_128, "P1": mute_window, "P2": mute_window},
        ),
        _case_dict(
            "pub_05_mute_both_mixed",
            "mute_both",
            {"P0": _make_word(STEPS, (0, 1, 1, 0, 1, 0)), "P1": mute_window, "P2": mute_window},
        ),
    )

    rng = random.Random(seed)
    hid: list[dict[str, Any]] = []

    hold_words = [
        (1,) * 6,
        (0,) * 6,
        (1, 0, 0, 0, 0, 0),
        _int_to_bits(rng.randrange(1, 64), 6),
        _int_to_bits(rng.randrange(1, 64), 6),
    ]
    for idx, w in enumerate(hold_words):
        hid.append(
            _case_dict(
                f"hid_hold_both_{idx:02d}",
                "hold_both",
                {"P0": _make_word(STEPS, w), "P1": zeros_128, "P2": zeros_128},
            )
        )

    mq0_words = [(1,) * 6, (0,) * 6] + [_int_to_bits(rng.randrange(1, 64), 6) for _ in range(4)]
    for idx, w in enumerate(mq0_words):
        hid.append(
            _case_dict(
                f"hid_mute_q0_{idx:02d}",
                "mute_q0_only",
                {"P0": _make_word(STEPS, w), "P1": mute_window, "P2": zeros_128},
            )
        )

    mq1_words = [(1,) * 6, (0,) * 6] + [_int_to_bits(rng.randrange(1, 64), 6) for _ in range(4)]
    for idx, w in enumerate(mq1_words):
        hid.append(
            _case_dict(
                f"hid_mute_q1_{idx:02d}",
                "mute_q1_only",
                {"P0": _make_word(STEPS, w), "P1": zeros_128, "P2": mute_window},
            )
        )

    mboth_words = (
        [(1,) * 6, (0,) * 6]
        + [tuple(1 if j == i else 0 for j in range(6)) for i in (0, 2, 5)]
        + [_int_to_bits(rng.randrange(1, 64), 6) for _ in range(2)]
    )
    for idx, w in enumerate(mboth_words):
        hid.append(
            _case_dict(
                f"hid_mute_both_{idx:02d}",
                "mute_both",
                {"P0": _make_word(STEPS, w), "P1": mute_window, "P2": mute_window},
            )
        )

    return pub, tuple(hid)


# ---------------------------------------------------------------------------
# Public CsdTaskHandle (opaque, NO check_case_set, NO family/description/hidden)
# and CsdBudgetedSimulator (100% signature-compatible with RsiBudgetedSimulator)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CsdTaskHandle:
    """Minimal public task handle for NOGA_03_CSD.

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


class CsdBudgetedSimulator:
    """Hard-budget simulator enforcing exact geometry, no disabled cells, and paid evaluation.

    Maintains 100% method/return-value compatibility with RsiBudgetedSimulator so frozen
    NOGA_02_RSI baselines (B1_RSI_Gen2, B2_StrongestNoga02_NoHeur) run unmodified in S1.
    """

    def __init__(
        self,
        handle: CsdTaskHandle,
        _private_eval_fn: Callable[[str, Any, Any], Any] | None = None,
    ) -> None:
        self._handle = handle
        self._max_sim_calls = handle.max_sim_calls
        self._sim_calls = 0
        if _private_eval_fn is None:
            spec = _PRIVATE_SPECS_03.get(handle.task_id)
            if spec is None:
                raise KeyError(f"Unknown task_id={handle.task_id!r} for CsdBudgetedSimulator.")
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
# Private task specifications (hidden_cases & _port_specs NEVER on CsdTaskHandle)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _PrivateCsdTaskSpec:
    handle: CsdTaskHandle
    family: str
    _port_specs: tuple[_PortEvalSpec, ...]
    _public_cases: tuple[dict[str, Any], ...]
    _hidden_cases: tuple[dict[str, Any], ...]


def _build_all_private_specs_03() -> dict[str, _PrivateCsdTaskSpec]:
    specs: list[_PrivateCsdTaskSpec] = []

    # 1) Inherit all 20 frozen tasks from NOGA_02_RSI (8 Phase I + 12 Phase II R1..R3) verbatim
    for tid, prev in _PRIVATE_SPECS_02.items():
        h = prev.handle
        csd_handle = CsdTaskHandle(
            task_id=h.task_id,
            phase=h.phase,
            round_name=h.round_name,
            width=h.width,
            height=h.height,
            inputs=dict(h.inputs),
            outputs=dict(h.outputs),
            max_sim_calls=h.max_sim_calls,
            steps=h.steps,
            public_inputs=_clone_public_inputs(prev._public_cases),
        )
        specs.append(
            _PrivateCsdTaskSpec(
                handle=csd_handle,
                family=prev.family,
                _port_specs=prev._port_specs,
                _public_cases=prev._public_cases,
                _hidden_cases=prev._hidden_cases,
            )
        )

    def _register_r4(
        task_id: str,
        width: int,
        height: int,
        inputs: dict[str, Coord],
        outputs: dict[str, Coord],
        port_specs: tuple[_PortEvalSpec, ...],
        pub_cases: tuple[dict[str, Any], ...],
        hid_cases: tuple[dict[str, Any], ...],
    ) -> None:
        assert len(pub_cases) == 6, f"{task_id} must have exactly 6 public cases"
        handle = CsdTaskHandle(
            task_id=task_id,
            phase=PHASE2_NAME,
            round_name=PHASE2_ROUND_NAME,
            width=width,
            height=height,
            inputs=dict(inputs),
            outputs=dict(outputs),
            max_sim_calls=PHASE2_MAX_SIM_CALLS,
            steps=STEPS,
            public_inputs=_clone_public_inputs(pub_cases),
        )
        specs.append(
            _PrivateCsdTaskSpec(
                handle=handle,
                family="R4_COALITION",
                _port_specs=port_specs,
                _public_cases=pub_cases,
                _hidden_cases=hid_cases,
            )
        )

    # 2) Add 4 new Phase II tasks in family R4_COALITION (max_sim_calls = 8000)

    # Task 21: R4_1_majority3_carry (14x9, 3-input majority / full-adder carry)
    pub, hid = _build_r4_1_majority3_cases(_JUDGE_SEED_BASE_03 + 41)
    _register_r4(
        "R4_1_majority3_carry",
        14,
        9,
        {"P0": (2, 2), "P1": (2, 6), "P2": (6, 2)},
        {"Q0": (12, 4)},
        (
            _PortEvalSpec(
                "Q0",
                1,
                26,
                lambda c, d: _comb_port_masks(
                    c,
                    d,
                    lambda inp, u: 1
                    if (inp["P0"][u] + inp["P1"][u] + inp["P2"][u]) >= 2
                    else 0,
                ),
            ),
        ),
        pub,
        hid,
    )

    # Task 22: R4_2_masked_mute_mem6 (14x9, masked 6-bit loop + non-destructive external mute)
    pub, hid = _build_r4_2_masked_mute_mem6_cases(_JUDGE_SEED_BASE_03 + 42)
    _register_r4(
        "R4_2_masked_mute_mem6",
        14,
        9,
        {"P0": (1, 5), "P1": (3, 1), "P2": (9, 1)},
        {"Q0": (12, 4)},
        (_PortEvalSpec("Q0", 1, 24, _r4_2_masked_mute_mem6_masks),),
        pub,
        hid,
    )

    # Task 23: R4_3_burst_011_detector (13x9, temporal 0-1-1 burst onset detector)
    pub, hid = _build_r4_3_burst_011_cases(_JUDGE_SEED_BASE_03 + 43)
    _register_r4(
        "R4_3_burst_011_detector",
        13,
        9,
        {"P0": (1, 4)},
        {"Q0": (11, 4)},
        (_PortEvalSpec("Q0", 1, 24, _r4_3_burst_011_masks),),
        pub,
        hid,
    )

    # Task 24: R4_4_dual_muted_mem6_2out (14x9, shared 6-bit memory with independent Q0/Q1 mutes)
    pub, hid = _build_r4_4_dual_muted_mem6_cases(_JUDGE_SEED_BASE_03 + 44)
    _register_r4(
        "R4_4_dual_muted_mem6_2out",
        14,
        9,
        {"P0": (1, 4), "P1": (8, 1), "P2": (8, 7)},
        {"Q0": (12, 2), "Q1": (12, 6)},
        (
            _PortEvalSpec("Q0", 1, 24, lambda c, d: _r4_4_dual_muted_mem6_masks(c, d, "Q0")),
            _PortEvalSpec("Q1", 1, 24, lambda c, d: _r4_4_dual_muted_mem6_masks(c, d, "Q1")),
        ),
        pub,
        hid,
    )

    return {spec.handle.task_id: spec for spec in specs}


_PRIVATE_SPECS_03: dict[str, _PrivateCsdTaskSpec] = _build_all_private_specs_03()

ROUND_IA_TASK_IDS: tuple[str, ...] = tuple(
    tid for tid, spec in _PRIVATE_SPECS_03.items() if spec.handle.round_name == ROUND_IA_NAME
)
ROUND_IB_TASK_IDS: tuple[str, ...] = tuple(
    tid for tid, spec in _PRIVATE_SPECS_03.items() if spec.handle.round_name == ROUND_IB_NAME
)
PHASE1_TASK_IDS: tuple[str, ...] = ROUND_IA_TASK_IDS + ROUND_IB_TASK_IDS
PHASE2_TASK_IDS: tuple[str, ...] = tuple(
    tid for tid, spec in _PRIVATE_SPECS_03.items() if spec.handle.phase == PHASE2_NAME
)
R4_COALITION_TASK_IDS: tuple[str, ...] = tuple(
    tid for tid, spec in _PRIVATE_SPECS_03.items() if spec.family == "R4_COALITION"
)
ALL_TASK_IDS: tuple[str, ...] = PHASE1_TASK_IDS + PHASE2_TASK_IDS


class Noga03CsdJudge:
    """Frozen 24-task judge interface for NOGA_03_CSD with opaque handles and paid evaluation."""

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

    def get_task_handle(self, task_id: str) -> CsdTaskHandle:
        spec = _PRIVATE_SPECS_03.get(task_id)
        if spec is None:
            raise KeyError(f"Unknown task_id={task_id!r}.")
        h = spec.handle
        return CsdTaskHandle(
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

    def make_budgeted_simulator(self, task_id: str) -> CsdBudgetedSimulator:
        spec = _PRIVATE_SPECS_03.get(task_id)
        if spec is None:
            raise KeyError(f"Unknown task_id={task_id!r}.")
        handle = self.get_task_handle(task_id)
        private_eval_fn = _make_private_public_evaluator(spec._public_cases, spec._port_specs)
        return CsdBudgetedSimulator(handle, _private_eval_fn=private_eval_fn)

    def submit(
        self,
        task_id: str,
        circuit: Circuit,
        *,
        sim_calls_used: int | None = None,
    ) -> CsdSubmissionVerdict:
        """Evaluate submitted circuit on both public and hidden sets (binary 1/0, shared Delta)."""
        spec = _PRIVATE_SPECS_03.get(task_id)
        if spec is None:
            raise KeyError(f"Unknown task_id={task_id!r}.")
        handle = spec.handle

        validator = self.make_budgeted_simulator(task_id)
        try:
            validator._validate_circuit_contract(circuit)
            circuit.validate()
        except (TypeError, ValueError) as exc:
            return CsdSubmissionVerdict(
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
            return CsdSubmissionVerdict(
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
        return CsdSubmissionVerdict(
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
