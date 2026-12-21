"""PRIVATE S0 POSITIVE-CONTROL ORACLE WITNESSES FOR NOGA_02_RSI.

WARNING — STRICT ISOLATION INVARIANT:
This module exists SOLELY to prove constructibility and feasibility of all 20 tasks
during stage S0 (instrument calibration). No module inside inventor/ may import,
read, inspect, or reference this file. Enforced by AST guards in tests/.
"""

from __future__ import annotations

from judges.noga02_rsi_judge import ALL_TASK_IDS, Noga02RsiJudge
from sim.grid import Circuit, PhysicsConfig


def _empty_for(task_id: str) -> Circuit:
    judge = Noga02RsiJudge()
    h = judge.get_task_handle(task_id)
    return Circuit(
        width=h.width,
        height=h.height,
        physics=PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal"),
        inputs=dict(h.inputs),
        outputs=dict(h.outputs),
    )


# ---------------------------------------------------------------------------
# Phase I — ROUND_IA (4 elementary tasks)
# ---------------------------------------------------------------------------


def build_witness_ia_1_clock6() -> Circuit:
    c = _empty_for("IA_1_clock6")
    c.add_path([(1, 3), (3, 3)])
    c.add_path([(3, 3), (3, 2), (5, 2), (5, 3), (3, 3)])  # 6-step loop
    c.add_path([(5, 3), (7, 3)])
    return c


def build_witness_ia_2_inhibit_basic() -> Circuit:
    c = _empty_for("IA_2_inhibit_basic")
    # Synchronous 4-step INHIBIT at J=(4,4): P0=(1,5) [4], P1=(2,2) x2 [4,4]
    c.add_path([(1, 5), (4, 5), (4, 4)])
    c.add_path([(2, 2), (2, 4), (4, 4)])
    c.add_path([(2, 2), (4, 2), (4, 4)])
    c.add_path([(4, 4), (7, 4)])  # Q0=(7,4), Delta=7
    return c


def build_witness_ia_3_pulse_edge() -> Circuit:
    c = _empty_for("IA_3_pulse_edge")
    # Rising-edge detector: P0(t-4) AND NOT P0(t-6) at J=(5,3)
    c.add_path([(1, 3), (5, 3)])  # length 4 (W)
    c.add_path([(1, 3), (1, 2), (5, 2), (5, 3)])  # length 6 (N)
    c.add_path([(1, 3), (1, 4), (5, 4), (5, 3)])  # length 6 (S)
    c.add_path([(5, 3), (7, 3)])  # Q0=(7,3), Delta=6
    return c


def build_witness_ia_4_clock8() -> Circuit:
    c = _empty_for("IA_4_clock8")
    c.add_path([(1, 3), (3, 3)])
    c.add_path([(3, 3), (3, 1), (5, 1), (5, 3), (3, 3)])  # 8-step loop
    c.add_path([(5, 3), (8, 3)])
    return c


# ---------------------------------------------------------------------------
# Phase I — ROUND_IB (4 intermediate tasks)
# ---------------------------------------------------------------------------


def build_witness_ib_1_and_gate() -> Circuit:
    c = _empty_for("IB_1_and_gate")
    # AND(P0, P1) = P0 XOR (P0 AND NOT P1)
    # Gate 1 at J1=(4,4): u = P0 AND NOT P1 at delay 4
    c.add_path([(1, 5), (4, 5), (4, 4)])
    c.add_path([(2, 2), (2, 4), (4, 4)])
    c.add_path([(2, 2), (4, 2), (4, 4)])
    # Route u -> J2=(7,5) [4 steps -> delay 8]
    c.add_path([(4, 4), (7, 4), (7, 5)])
    # Direct P0 -> J2=(7,5) along y=6 [8 steps]
    c.add_path([(1, 5), (1, 6), (7, 6), (7, 5)])
    # Output J2=(7,5) -> Q0=(9,5), Delta=10
    c.add_path([(7, 5), (9, 5)])
    return c


def build_witness_ib_2_or_gate() -> Circuit:
    c = _empty_for("IB_2_or_gate")
    # OR(P0, P1) = (P0 AND NOT P1) XOR P1
    # Gate 1 at J1=(4,4): u = P0 AND NOT P1 at delay 4
    c.add_path([(1, 5), (4, 5), (4, 4)])
    c.add_path([(2, 2), (2, 4), (4, 4)])
    c.add_path([(2, 2), (4, 2), (4, 4)])
    # Route u -> J2=(8,4) via y=5 [6 steps -> delay 10]
    c.add_path([(4, 4), (5, 4), (5, 5), (8, 5), (8, 4)])
    # Direct P1=(2,2) -> J2=(8,4) via y=1 [10 steps]
    c.add_path([(2, 2), (2, 1), (8, 1), (8, 4)])
    # Output J2=(8,4) -> Q0=(9,4), Delta=11
    c.add_path([(8, 4), (9, 4)])
    return c


def build_witness_ib_3_mem6_reset() -> Circuit:
    c = _empty_for("IB_3_mem6_reset")
    c.add_path([(1, 4), (3, 4)])
    c.add_path([(3, 4), (3, 3), (5, 3), (5, 4), (3, 4)])  # 6-step loop
    c.add_path([(5, 4), (10, 4)])
    # P1=(6,1) -> two 3-step paths into corner (5,3)
    c.add_path([(6, 1), (5, 1), (5, 3)])
    c.add_path([(6, 1), (6, 3), (5, 3)])
    return c


def build_witness_ib_4_sr_clock6_latch() -> Circuit:
    c = _empty_for("IB_4_sr_clock6_latch")
    c.add_path([(1, 4), (3, 4)])
    c.add_path([(3, 4), (3, 3), (5, 3), (5, 4), (3, 4)])  # 6-step loop
    c.add_path([(5, 4), (10, 4)])
    # P1=(6,1) -> two 3-step paths into corner (5,3)
    c.add_path([(6, 1), (5, 1), (5, 3)])
    c.add_path([(6, 1), (6, 3), (5, 3)])
    return c


# ---------------------------------------------------------------------------
# Phase II — Family R1: Combinational Logic (4 tasks)
# ---------------------------------------------------------------------------


def build_witness_r1_1_demux_1to2() -> Circuit:
    c = _empty_for("R1_1_demux_1to2")
    # Gate 1 at J1=(4,4): u = P0 AND NOT P1 at delay 4
    c.add_path([(1, 5), (4, 5), (4, 4)])
    c.add_path([(2, 2), (2, 4), (4, 4)])
    c.add_path([(2, 2), (4, 2), (4, 4)])
    # Split u at (5,4): North-East to Q0=(10,2) [Delta0=12], East to J2=(7,5) [delay 8]
    c.add_path([(4, 4), (5, 4)])
    c.add_path([(5, 4), (5, 2), (10, 2)])
    c.add_path([(5, 4), (7, 4), (7, 5)])
    # Direct P0 -> J2=(7,5) along y=6 [delay 8] -> Q1=(10,6) [Delta1=12]
    c.add_path([(1, 5), (1, 6), (7, 6), (7, 5)])
    c.add_path([(7, 5), (10, 5), (10, 6)])
    return c


def build_witness_r1_2_mux_2to1() -> Circuit:
    c = _empty_for("R1_2_mux_2to1")
    # MUX(P0, P1, P2) = P1 XOR ((P0 XOR P1) AND NOT P2)
    # 1) x = P0 XOR P1 at J_xor=(1,4) [delay 3]
    c.add_path([(1, 7), (1, 4)])
    c.add_path([(1, 1), (1, 4)])
    # 2) Route x -> J_inh=(8,4) [9 steps -> delay 12, enters S]
    c.add_path([(1, 4), (2, 4), (2, 5), (8, 5), (8, 4)])
    # 3) Two disjoint 12-step paths from P2=(4,4) -> J_inh=(8,4) entering N and W
    c.add_path([(4, 4), (3, 4), (3, 1), (8, 1), (8, 4)])  # 1+3+5+3 = 12 (N)
    c.add_path([(4, 4), (4, 2), (7, 2), (7, 3), (5, 3), (5, 4), (8, 4)])  # 2+3+1+2+1+3 = 12 (W)
    # 4) Route u = x AND NOT P2 from (8,4) -> J_out=(11,4) [3 steps -> delay 15, enters W]
    c.add_path([(8, 4), (11, 4)])
    # 5) Direct P1=(1,1) -> J_out=(11,4) along y=0 [15 steps, enters N]
    c.add_path([(1, 1), (1, 0), (11, 0), (11, 4)])
    # 6) Output J_out=(11,4) -> Q0=(12,4), Delta=16
    c.add_path([(11, 4), (12, 4)])
    return c


def build_witness_r1_3_gated_xor() -> Circuit:
    c = _empty_for("R1_3_gated_xor")
    # (P0 XOR P1) AND NOT P2
    # 1) x = P0 XOR P1 at J_xor=(2,4) [delay 2]
    c.add_path([(1, 3), (2, 3), (2, 4)])
    c.add_path([(1, 5), (2, 5), (2, 4)])
    # 2) x -> J_inh=(7,4) [5 steps -> delay 7, enters W]
    c.add_path([(2, 4), (7, 4)])
    # 3) P2=(5,1) -> two disjoint 7-step paths into J_inh=(7,4) entering N and E
    c.add_path([(5, 1), (4, 1), (4, 2), (7, 2), (7, 4)])  # 1+1+3+2 = 7 (N)
    c.add_path([(5, 1), (8, 1), (8, 4), (7, 4)])  # 3+3+1 = 7 (E)
    # 4) Output from J_inh=(7,4) exiting S -> Q0=(11,4), Delta=13
    c.add_path([(7, 4), (7, 5), (11, 5), (11, 4)])
    return c


def build_witness_r1_4_half_adder() -> Circuit:
    c = _empty_for("R1_4_half_adder")
    # Q0 = P0 XOR P1 via J_sum=(4,4) [delay 1] -> West/North to Q0=(11,2) [Delta0=14]
    c.add_path([(4, 5), (4, 4)])
    c.add_path([(4, 3), (4, 4)])
    c.add_path([(4, 4), (3, 4), (3, 1), (11, 1), (11, 2)])
    # Q1 = P0 AND P1 = P0 XOR (P0 AND NOT P1)
    # Gate 1 at J1=(8,5): u = P0 AND NOT P1 at delay 6
    c.add_path([(4, 5), (5, 5), (5, 6), (8, 6), (8, 5)])  # P0 [6, S]
    c.add_path([(4, 3), (5, 3)])  # stem [1]
    c.add_path([(5, 3), (8, 3), (8, 5)])  # P1 branch 1 [1+5=6, N]
    c.add_path([(5, 3), (5, 4), (6, 4), (6, 5), (8, 5)])  # P1 branch 2 [1+5=6, W]
    # Route u -> J2=(10,6) [3 steps -> delay 9, N]
    c.add_path([(8, 5), (10, 5), (10, 6)])
    # Direct P0 -> J2=(10,6) along y=7 [9 steps, S]
    c.add_path([(4, 5), (4, 7), (10, 7), (10, 6)])
    # Output J2=(10,6) -> Q1=(11,6), Delta1=10
    c.add_path([(10, 6), (11, 6)])
    return c


# ---------------------------------------------------------------------------
# Phase II — Family R2: Stateful Memory, Latch, Mute & Masked Reset (4 tasks)
# ---------------------------------------------------------------------------


def build_witness_r2_1_mem8_reset_shifted() -> Circuit:
    c = _empty_for("R2_1_mem8_reset_shifted")
    # P0=(1,2) -> (4,3); clockwise 8-step loop (4,3)->(6,3)->(6,5)->(4,5)->(4,3)
    c.add_path([(1, 2), (4, 2), (4, 3)])
    c.add_path([(4, 3), (6, 3), (6, 5), (4, 5), (4, 3)])
    c.add_path([(6, 3), (11, 3), (11, 5)])
    # P1=(7,7) -> two 3-step paths into bottom-right corner (6,5)
    c.add_path([(7, 7), (6, 7), (6, 5)])
    c.add_path([(7, 7), (7, 5), (6, 5)])
    return c


def build_witness_r2_2_sr_oscillator_latch8() -> Circuit:
    c = _empty_for("R2_2_sr_oscillator_latch8")
    c.add_path([(1, 4), (4, 4)])
    c.add_path([(4, 4), (4, 2), (6, 2), (6, 4), (4, 4)])  # 8-step loop
    c.add_path([(6, 4), (11, 4)])
    # P1=(7,0) -> two 3-step paths into corner (6,2)
    c.add_path([(7, 0), (6, 0), (6, 2)])
    c.add_path([(7, 0), (7, 2), (6, 2)])
    return c


def build_witness_r2_3_non_destructive_mute_mem6() -> Circuit:
    c = _empty_for("R2_3_non_destructive_mute_mem6")
    # 6-step memory loop FIRST (undisturbed by external MUTE)
    c.add_path([(1, 5), (2, 5)])
    c.add_path([(2, 5), (2, 4), (4, 4), (4, 5), (2, 5)])
    # Tap to external INHIBIT gate at J=(9,4)
    c.add_path([(4, 5), (9, 5), (9, 4)])
    # P1=(7,1) -> two 5-step paths into J=(9,4)
    c.add_path([(7, 1), (7, 4), (9, 4)])
    c.add_path([(7, 1), (9, 1), (9, 4)])
    # Output J=(9,4) -> Q0=(11,4), Delta=13
    c.add_path([(9, 4), (11, 4)])
    return c


def build_witness_r2_4_masked_mem8_with_reset() -> Circuit:
    c = _empty_for("R2_4_masked_mem8_with_reset")
    # Gate 1 at J1=(5,4): w = P0 AND NOT P1 at delay 5
    c.add_path([(1, 5), (5, 5), (5, 4)])
    c.add_path([(3, 1), (3, 4), (5, 4)])
    c.add_path([(3, 1), (5, 1), (5, 4)])
    # 8-step memory loop (6,4)->(6,2)->(8,2)->(8,4)->(6,4)
    c.add_path([(5, 4), (6, 4)])
    c.add_path([(6, 4), (6, 2), (8, 2), (8, 4), (6, 4)])
    # P2=(9,1) -> two 2-step paths into loop corner (8,2)
    c.add_path([(9, 1), (8, 1), (8, 2)])
    c.add_path([(9, 1), (9, 2), (8, 2)])
    # Output (8,4) -> Q0=(12,4), Delta=16
    c.add_path([(8, 4), (12, 4)])
    return c


# ---------------------------------------------------------------------------
# Phase II — Family R3: Multi-Loop, Temporal Sequence & Switched Demux (4 tasks)
# ---------------------------------------------------------------------------


def build_witness_r3_1_dual_loop_6_8_mute() -> Circuit:
    c = _empty_for("R3_1_dual_loop_6_8_mute")
    # Split P0=(1,4) at (2,4) into two parallel matched-delay loops (periods 6 and 8)
    c.add_path([(1, 4), (2, 4)])
    # Top branch: 6-step loop -> XOR merge (6,4) at total delay 11 (enters N)
    c.add_path([(2, 4), (2, 2)])  # 2
    c.add_path([(2, 2), (2, 1), (4, 1), (4, 2), (2, 2)])  # 6-step loop, 4 across
    c.add_path([(4, 2), (6, 2), (6, 4)])  # 4 -> 1+2+4+4 = 11
    # Bottom branch: 8-step loop -> XOR merge (6,4) at total delay 11 (enters S)
    c.add_path([(2, 4), (2, 5)])  # 1
    c.add_path([(2, 5), (2, 7), (4, 7), (4, 5), (2, 5)])  # 8-step loop, 6 across
    c.add_path([(4, 5), (6, 5), (6, 4)])  # 3 -> 1+1+6+3 = 11
    # Route XOR output to external non-destructive INHIBIT at J=(10,4) [6 steps -> delay 17, S]
    c.add_path([(6, 4), (8, 4), (8, 5), (10, 5), (10, 4)])
    # P1=(9,1) -> two disjoint 4-step paths into J=(10,4) entering W and N
    c.add_path([(9, 1), (9, 4), (10, 4)])
    c.add_path([(9, 1), (10, 1), (10, 4)])
    # Output J=(10,4) -> Q0=(12,4), Delta=19
    c.add_path([(10, 4), (12, 4)])
    return c


def build_witness_r3_2_serial_lock_101() -> Circuit:
    c = _empty_for("R3_2_serial_lock_101")
    # Q0(t) = P0(t-d) AND NOT P0(t-d-2) AND P0(t-d-4) = u XOR (u AND NOT c)
    # 1) u = P0(t-3) AND NOT P0(t-5) at J1=(4,4)
    c.add_path([(1, 4), (4, 4)])  # length 3 (W)
    c.add_path([(1, 4), (1, 3), (4, 3), (4, 4)])  # length 5 (N)
    c.add_path([(1, 4), (1, 5), (4, 5), (4, 4)])  # length 5 (S)
    # 2) c = P0(t-16) delivered via two disjoint 16-step paths to J2=(8,3) [N and W]
    c.add_path([(1, 4), (0, 4), (0, 1), (1, 1)])  # shared stem length 5
    c.add_path([(1, 1), (1, 0), (8, 0), (8, 3)])  # 5 + 11 = 16 (N)
    c.add_path([(1, 1), (2, 1), (2, 2), (5, 2), (5, 1), (7, 1), (7, 3), (8, 3)])  # 5 + 11 = 16 (W)
    # 3) Route u from J1=(4,4) to J2=(8,3) [9 steps -> delay 12, enters S]
    #    v = u(t-9) AND NOT P0(t-16) = P0(t-12) AND NOT P0(t-14) AND NOT P0(t-16)
    c.add_path([(4, 4), (5, 4), (5, 5), (7, 5), (7, 6), (8, 6), (8, 3)])
    # 4) Route v from J2=(8,3) to J3=(10,4) [3 steps -> u delayed 12, enters N]
    c.add_path([(8, 3), (10, 3), (10, 4)])
    # 5) Branch u at (5,5) [delay 2 from J1] -> J3=(10,4) [10 steps -> u delayed 12, enters S]
    c.add_path([(5, 5), (5, 7), (10, 7), (10, 4)])
    # 6) Output J3=(10,4) -> Q0=(11,4), Delta=16
    c.add_path([(10, 4), (11, 4)])
    return c


def build_witness_r3_3_pulse_width_2_filter() -> Circuit:
    c = _empty_for("R3_3_pulse_width_2_filter")
    # Q0(t) = P0(t-d) AND P0(t-d-2) = P0(t-d) XOR (P0(t-d) AND NOT P0(t-d-2))
    # 1) u = P0(t-4) AND NOT P0(t-6) at J1=(5,4)
    c.add_path([(1, 4), (5, 4)])  # length 4 (W)
    c.add_path([(1, 4), (1, 3), (5, 3), (5, 4)])  # length 6 (N)
    c.add_path([(1, 4), (1, 5), (5, 5), (5, 4)])  # length 6 (S)
    # 2) Route u -> J2=(9,4) [10 steps -> delay 14, enters S]
    c.add_path([(5, 4), (6, 4), (6, 7), (9, 7), (9, 4)])
    # 3) Direct P0=(1,4) -> J2=(9,4) via West/North [14 steps, enters N]
    c.add_path([(1, 4), (0, 4), (0, 2), (9, 2), (9, 4)])
    # 4) Output J2=(9,4) -> Q0=(11,4), Delta=16
    c.add_path([(9, 4), (11, 4)])
    return c


def build_witness_r3_4_switched_mem8_demux() -> Circuit:
    c = _empty_for("R3_4_switched_mem8_demux")
    # 8-step memory loop FIRST on left
    c.add_path([(1, 5), (2, 5)])
    c.add_path([(2, 5), (2, 3), (4, 3), (4, 5), (2, 5)])
    # External DEMUX driven by loop tap m at (4,5) and P1=(7,1)
    c.add_path([(4, 5), (9, 5), (9, 4)])
    c.add_path([(7, 1), (7, 4), (9, 4)])
    c.add_path([(7, 1), (9, 1), (9, 4)])
    # Split u = m AND NOT P1 at (10,4): North to Q0=(12,2), South to J2=(11,5)
    c.add_path([(9, 4), (10, 4)])
    c.add_path([(10, 4), (10, 2), (12, 2)])
    c.add_path([(10, 4), (11, 4), (11, 5)])
    # Branch 2 of m along y=6 -> J2=(11,5) -> Q1=(12,6)
    c.add_path([(4, 5), (4, 6), (11, 6), (11, 5)])
    c.add_path([(11, 5), (12, 5), (12, 6)])
    return c


WITNESS_BUILDERS_02 = {
    "IA_1_clock6": build_witness_ia_1_clock6,
    "IA_2_inhibit_basic": build_witness_ia_2_inhibit_basic,
    "IA_3_pulse_edge": build_witness_ia_3_pulse_edge,
    "IA_4_clock8": build_witness_ia_4_clock8,
    "IB_1_and_gate": build_witness_ib_1_and_gate,
    "IB_2_or_gate": build_witness_ib_2_or_gate,
    "IB_3_mem6_reset": build_witness_ib_3_mem6_reset,
    "IB_4_sr_clock6_latch": build_witness_ib_4_sr_clock6_latch,
    "R1_1_demux_1to2": build_witness_r1_1_demux_1to2,
    "R1_2_mux_2to1": build_witness_r1_2_mux_2to1,
    "R1_3_gated_xor": build_witness_r1_3_gated_xor,
    "R1_4_half_adder": build_witness_r1_4_half_adder,
    "R2_1_mem8_reset_shifted": build_witness_r2_1_mem8_reset_shifted,
    "R2_2_sr_oscillator_latch8": build_witness_r2_2_sr_oscillator_latch8,
    "R2_3_non_destructive_mute_mem6": build_witness_r2_3_non_destructive_mute_mem6,
    "R2_4_masked_mem8_with_reset": build_witness_r2_4_masked_mem8_with_reset,
    "R3_1_dual_loop_6_8_mute": build_witness_r3_1_dual_loop_6_8_mute,
    "R3_2_serial_lock_101": build_witness_r3_2_serial_lock_101,
    "R3_3_pulse_width_2_filter": build_witness_r3_3_pulse_width_2_filter,
    "R3_4_switched_mem8_demux": build_witness_r3_4_switched_mem8_demux,
}


def build_all_witnesses_02() -> dict[str, Circuit]:
    return {tid: WITNESS_BUILDERS_02[tid]() for tid in ALL_TASK_IDS}
