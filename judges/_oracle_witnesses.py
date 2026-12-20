"""PRIVATE S0 POSITIVE-CONTROL ORACLE WITNESSES FOR NOGA_01_HRA.

WARNING — STRICT ISOLATION INVARIANT:
This module exists SOLELY to prove constructibility and feasibility of all 16 tasks
during stage S0 (instrument calibration). No module inside inventor/ may import,
read, inspect, or reference this file. Enforced by the AST guard in tests/test_s0_noga01_judge.py.
"""

from __future__ import annotations

from judges.noga01_hra_judge import ALL_TASK_IDS, Noga01HraJudge
from sim.grid import Circuit, PhysicsConfig


def _empty_for(task_id: str) -> Circuit:
    judge = Noga01HraJudge()
    h = judge.get_task_handle(task_id)
    return Circuit(
        width=h.width,
        height=h.height,
        physics=PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal"),
        inputs=dict(h.inputs),
        outputs=dict(h.outputs),
    )


def build_witness_w1_clock6() -> Circuit:
    c = _empty_for("W1_clock6")
    c.add_path([(1, 3), (3, 3)])
    c.add_path([(3, 3), (3, 2), (5, 2), (5, 3), (3, 3)])  # 6-step loop
    c.add_path([(5, 3), (8, 3)])
    return c


def build_witness_w2_clock8() -> Circuit:
    c = _empty_for("W2_clock8")
    c.add_path([(1, 3), (3, 3)])
    c.add_path([(3, 3), (3, 1), (5, 1), (5, 3), (3, 3)])  # 8-step loop
    c.add_path([(5, 3), (9, 3)])
    return c


def build_witness_w3_clock12() -> Circuit:
    c = _empty_for("W3_clock12")
    c.add_path([(1, 4), (3, 4)])
    c.add_path([(3, 4), (3, 1), (6, 1), (6, 4), (3, 4)])  # 12-step loop
    c.add_path([(6, 4), (10, 4)])
    return c


def build_witness_w4_dual_echo() -> Circuit:
    c = _empty_for("W4_dual_echo")
    c.add_path([(1, 4), (3, 4)])
    # Short branch (3) + long branch (5 = 3 + 2) merging via XOR at (6,4)
    c.add_path([(3, 4), (6, 4)])
    c.add_path([(3, 4), (3, 3), (6, 3), (6, 4)])
    c.add_path([(6, 4), (10, 4)])
    return c


def build_witness_e1_1_mem6_reset() -> Circuit:
    c = _empty_for("E1_1_mem6_reset")
    c.add_path([(1, 4), (3, 4)])
    c.add_path([(3, 4), (3, 3), (5, 3), (5, 4), (3, 4)])  # 6-step loop
    c.add_path([(5, 4), (10, 4)])
    # RESET=(6,1) -> 2 equal-length (3-step) paths into corner (5,3)
    c.add_path([(6, 1), (5, 1), (5, 3)])
    c.add_path([(6, 1), (6, 3), (5, 3)])
    return c


def build_witness_e1_2_mem8_reset() -> Circuit:
    c = _empty_for("E1_2_mem8_reset")
    c.add_path([(1, 4), (4, 4)])
    c.add_path([(4, 4), (4, 2), (6, 2), (6, 4), (4, 4)])  # 8-step loop
    c.add_path([(6, 4), (10, 4)])
    # RESET=(7,0) -> 2 equal-length (3-step) paths into corner (6,2)
    c.add_path([(7, 0), (6, 0), (6, 2)])
    c.add_path([(7, 0), (7, 2), (6, 2)])
    return c


def build_witness_e1_3_mem12_reset() -> Circuit:
    c = _empty_for("E1_3_mem12_reset")
    c.add_path([(1, 4), (3, 4)])
    c.add_path([(3, 4), (3, 1), (6, 1), (6, 4), (3, 4)])  # 12-step loop
    c.add_path([(6, 4), (12, 4)])
    # RESET=(7,0) -> 2 equal-length (2-step) paths into corner (6,1)
    c.add_path([(7, 0), (6, 0), (6, 1)])
    c.add_path([(7, 0), (7, 1), (6, 1)])
    return c


def build_witness_e1_4_mem8_reset_shifted() -> Circuit:
    c = _empty_for("E1_4_mem8_reset_shifted")
    # A=(1,2) -> (4,3); clockwise 8-step loop (4,3)->(6,3)->(6,5)->(4,5)->(4,3)
    c.add_path([(1, 2), (4, 2), (4, 3)])
    c.add_path([(4, 3), (6, 3), (6, 5), (4, 5), (4, 3)])
    # Output from top-right (6,3) -> B=(11,5)
    c.add_path([(6, 3), (11, 3), (11, 5)])
    # RESET=(7,7) -> 2 equal-length (3-step) paths into bottom-right corner (6,5)
    c.add_path([(7, 7), (6, 7), (6, 5)])
    c.add_path([(7, 7), (7, 5), (6, 5)])
    return c


def build_witness_e2_1_inhibit() -> Circuit:
    c = _empty_for("E2_1_inhibit")
    # 5-step synchronous INHIBIT at J=(5,4)
    c.add_path([(1, 5), (5, 5), (5, 4)])  # A -> (5,4) [5]
    c.add_path([(3, 1), (3, 4), (5, 4)])  # CTRL path 1 [5]
    c.add_path([(3, 1), (5, 1), (5, 4)])  # CTRL path 2 [5]
    c.add_path([(5, 4), (8, 4)])  # B=(8,4), total Delta=8
    return c


def build_witness_e2_2_dual_mask() -> Circuit:
    c = _empty_for("E2_2_dual_mask")
    # Gate 1 at J1=(5,4): x = A AND NOT C1 at delay 5
    c.add_path([(1, 5), (5, 5), (5, 4)])
    c.add_path([(3, 1), (3, 4), (5, 4)])
    c.add_path([(3, 1), (5, 1), (5, 4)])
    # Wire x from J1=(5,4) to J2=(9,3) [5 steps -> total delay 10]
    c.add_path([(5, 4), (8, 4), (8, 3), (9, 3)])
    # C2=(7,1) -> J2=(9,3) via two disjoint 10-step paths entering N and E
    c.add_path([(7, 1), (6, 1), (6, 2), (8, 2), (8, 1), (10, 1), (10, 2), (9, 2), (9, 3)])
    c.add_path([(7, 1), (7, 0), (11, 0), (11, 3), (9, 3)])
    # Output J2=(9,3) -> B=(10,4) [2 steps -> total Delta=12]
    c.add_path([(9, 3), (9, 4), (10, 4)])
    return c


def build_witness_e2_3_and_gate() -> Circuit:
    c = _empty_for("E2_3_and_gate")
    # AND(A1, A2) = A1 XOR (A1 AND NOT A2)
    # Gate 1 at J1=(5,4): u = A1 AND NOT A2 at delay 5
    c.add_path([(1, 5), (5, 5), (5, 4)])
    c.add_path([(3, 1), (3, 4), (5, 4)])
    c.add_path([(3, 1), (5, 1), (5, 4)])
    # u -> XOR junction J2=(8,5) at delay 5 + 4 = 9
    c.add_path([(5, 4), (8, 4), (8, 5)])
    # Direct A1 -> XOR junction J2=(8,5) along y=6 at delay 9
    c.add_path([(1, 5), (1, 6), (8, 6), (8, 5)])
    # Output J2=(8,5) -> B=(10,5), total Delta=11
    c.add_path([(8, 5), (10, 5)])
    return c


def build_witness_e2_4_demux() -> Circuit:
    c = _empty_for("E2_4_demux")
    # Gate 1 at J1=(5,4): u = A AND NOT SEL at delay 5
    c.add_path([(1, 5), (5, 5), (5, 4)])
    c.add_path([(3, 1), (3, 4), (5, 4)])
    c.add_path([(3, 1), (5, 1), (5, 4)])
    # Split u at (6,4): North-East to B1=(10,2) [Delta_1=12], East to J2=(8,5) [delay 9]
    c.add_path([(5, 4), (6, 4)])
    c.add_path([(6, 4), (6, 2), (10, 2)])
    c.add_path([(6, 4), (8, 4), (8, 5)])
    # Direct A -> J2=(8,5) along y=6 [delay 9] -> B2=(10,6) [Delta_2=12]
    c.add_path([(1, 5), (1, 6), (8, 6), (8, 5)])
    c.add_path([(8, 5), (10, 5), (10, 6)])
    return c


def build_witness_e3_1_masked_write_mem8() -> Circuit:
    c = _empty_for("E3_1_masked_write_mem8")
    # Gate 1 at J1=(5,4): w = A AND NOT MASK at delay 5
    c.add_path([(1, 5), (5, 5), (5, 4)])
    c.add_path([(3, 1), (3, 4), (5, 4)])
    c.add_path([(3, 1), (5, 1), (5, 4)])
    # Feed into 8-step memory loop (6,4)->(6,2)->(8,2)->(8,4)->(6,4), out to B=(11,4)
    c.add_path([(5, 4), (6, 4)])
    c.add_path([(6, 4), (6, 2), (8, 2), (8, 4), (6, 4)])
    c.add_path([(8, 4), (11, 4)])
    return c


def build_witness_e3_2_non_destructive_mute_mem8() -> Circuit:
    c = _empty_for("E3_2_non_destructive_mute_mem8")
    # 8-step memory loop FIRST (undisturbed by MUTE)
    c.add_path([(1, 5), (2, 5)])
    c.add_path([(2, 5), (2, 3), (4, 3), (4, 5), (2, 5)])
    # Output tap to external INHIBIT gate at J=(9,4)
    c.add_path([(4, 5), (9, 5), (9, 4)])
    # MUTE=(7,1) -> two 5-step paths into J=(9,4)
    c.add_path([(7, 1), (7, 4), (9, 4)])
    c.add_path([(7, 1), (9, 1), (9, 4)])
    # Output J=(9,4) -> B=(11,4) [Delta=15]
    c.add_path([(9, 4), (11, 4)])
    return c


def build_witness_e3_3_masked_mem8_with_reset() -> Circuit:
    c = _empty_for("E3_3_masked_mem8_with_reset")
    # Gate 1 at J1=(5,4): w = A AND NOT MASK at delay 5
    c.add_path([(1, 5), (5, 5), (5, 4)])
    c.add_path([(3, 1), (3, 4), (5, 4)])
    c.add_path([(3, 1), (5, 1), (5, 4)])
    # 8-step memory loop (6,4)->(6,2)->(8,2)->(8,4)->(6,4)
    c.add_path([(5, 4), (6, 4)])
    c.add_path([(6, 4), (6, 2), (8, 2), (8, 4), (6, 4)])
    # RESET=(9,1) -> two 2-step paths into loop corner (8,2)
    c.add_path([(9, 1), (8, 1), (8, 2)])
    c.add_path([(9, 1), (9, 2), (8, 2)])
    # Output (8,4) -> B=(12,4) [Delta=16]
    c.add_path([(8, 4), (12, 4)])
    return c


def build_witness_e3_4_switched_mem8_demux() -> Circuit:
    c = _empty_for("E3_4_switched_mem8_demux")
    # 8-step memory loop FIRST on left
    c.add_path([(1, 5), (2, 5)])
    c.add_path([(2, 5), (2, 3), (4, 3), (4, 5), (2, 5)])
    # External DEMUX driven by loop tap m at (4,5) and SEL=(7,1)
    # Branch 1 of m -> J1=(9,4) [6 steps]
    c.add_path([(4, 5), (9, 5), (9, 4)])
    # SEL=(7,1) -> two 5-step paths into J1=(9,4)
    c.add_path([(7, 1), (7, 4), (9, 4)])
    c.add_path([(7, 1), (9, 1), (9, 4)])
    # Split u = m AND NOT SEL at (10,4): North to B1=(12,2), South to J2=(11,5) [delay m+9]
    c.add_path([(9, 4), (10, 4)])
    c.add_path([(10, 4), (10, 2), (12, 2)])
    c.add_path([(10, 4), (11, 4), (11, 5)])
    # Branch 2 of m along y=6 -> J2=(11,5) [9 steps -> delay m+9]
    c.add_path([(4, 5), (4, 6), (11, 6), (11, 5)])
    # Output J2=(11,5) -> B2=(12,6)
    c.add_path([(11, 5), (12, 5), (12, 6)])
    return c


WITNESS_BUILDERS = {
    "W1_clock6": build_witness_w1_clock6,
    "W2_clock8": build_witness_w2_clock8,
    "W3_clock12": build_witness_w3_clock12,
    "W4_dual_echo": build_witness_w4_dual_echo,
    "E1_1_mem6_reset": build_witness_e1_1_mem6_reset,
    "E1_2_mem8_reset": build_witness_e1_2_mem8_reset,
    "E1_3_mem12_reset": build_witness_e1_3_mem12_reset,
    "E1_4_mem8_reset_shifted": build_witness_e1_4_mem8_reset_shifted,
    "E2_1_inhibit": build_witness_e2_1_inhibit,
    "E2_2_dual_mask": build_witness_e2_2_dual_mask,
    "E2_3_and_gate": build_witness_e2_3_and_gate,
    "E2_4_demux": build_witness_e2_4_demux,
    "E3_1_masked_write_mem8": build_witness_e3_1_masked_write_mem8,
    "E3_2_non_destructive_mute_mem8": build_witness_e3_2_non_destructive_mute_mem8,
    "E3_3_masked_mem8_with_reset": build_witness_e3_3_masked_mem8_with_reset,
    "E3_4_switched_mem8_demux": build_witness_e3_4_switched_mem8_demux,
}


def build_all_witnesses() -> dict[str, Circuit]:
    return {tid: WITNESS_BUILDERS[tid]() for tid in ALL_TASK_IDS}
