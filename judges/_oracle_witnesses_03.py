"""PRIVATE S0 POSITIVE-CONTROL ORACLE WITNESSES FOR NOGA_03_CSD.

WARNING — STRICT ISOLATION INVARIANT:
This module exists SOLELY to prove constructibility and feasibility of all 24 tasks
during stage S0 (instrument calibration). No module inside inventor/ may import,
read, inspect, or reference this file. Enforced by AST guards in tests/.
"""

from __future__ import annotations

from judges._oracle_witnesses_02 import WITNESS_BUILDERS_02
from judges.noga03_csd_judge import ALL_TASK_IDS, Noga03CsdJudge
from sim.grid import Circuit, PhysicsConfig


def _empty_for(task_id: str) -> Circuit:
    judge = Noga03CsdJudge()
    h = judge.get_task_handle(task_id)
    return Circuit(
        width=h.width,
        height=h.height,
        physics=PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal"),
        inputs=dict(h.inputs),
        outputs=dict(h.outputs),
    )


# ---------------------------------------------------------------------------
# Phase II — Family R4_COALITION (4 new tasks)
# ---------------------------------------------------------------------------


def build_witness_r4_1_majority3_carry() -> Circuit:
    c = _empty_for("R4_1_majority3_carry")
    # MAJ3(P0, P1, P2) = P1 XOR ((P0 XOR P1) AND NOT (P0 XOR P2))
    # 1) u = P0 XOR P1 at (2,4) [delay 2]
    c.add_path([(2, 2), (2, 4)])
    c.add_path([(2, 6), (2, 4)])
    # 2) v = P0 XOR P2 at (4,2) [delay 2]
    c.add_path([(2, 2), (4, 2)])
    c.add_path([(6, 2), (4, 2)])
    # 3) INHIBIT(u, v) at J=(9,3) with all three arms arriving at delay 12 (length 10 each):
    #    v arm 1 (enters N): (4,2)->(4,0)->(9,0)->(9,3) [2+5+3 = 10]
    c.add_path([(4, 2), (4, 0), (9, 0), (9, 3)])
    #    v arm 2 (enters W): (4,2)->(4,4)->(5,4)->(5,3)->(7,3)->(7,4)->(8,4)->(8,3)->(9,3) [10]
    c.add_path([(4, 2), (4, 4), (5, 4), (5, 3), (7, 3), (7, 4), (8, 4), (8, 3), (9, 3)])
    #    u arm (enters S): (2,4)->(3,4)->(3,5)->(9,5)->(9,3) [1+1+6+2 = 10]
    c.add_path([(2, 4), (3, 4), (3, 5), (9, 5), (9, 3)])
    # 4) Route INHIBIT output from J=(9,3) -> J_out=(10,4) [2 steps -> delay 14, enters N]
    c.add_path([(9, 3), (10, 3), (10, 4)])
    # 5) Direct P1=(2,6) -> J_out=(10,4) along y=8 [2+8+4 = 14 steps, enters S]
    c.add_path([(2, 6), (2, 8), (10, 8), (10, 4)])
    # 6) Output J_out=(10,4) -> Q0=(12,4), Delta=16
    c.add_path([(10, 4), (12, 4)])
    return c


def build_witness_r4_2_masked_mute_mem6() -> Circuit:
    c = _empty_for("R4_2_masked_mute_mem6")
    # 1) Pre-mask w = P0 AND NOT P1 at J1=(5,4) [delay 5]
    c.add_path([(1, 5), (5, 5), (5, 4)])
    c.add_path([(3, 1), (3, 4), (5, 4)])
    c.add_path([(3, 1), (5, 1), (5, 4)])
    # 2) Undisturbed 6-step memory loop (6,4)->(6,3)->(8,3)->(8,4)->(6,4)
    c.add_path([(5, 4), (6, 4)])
    c.add_path([(6, 4), (6, 3), (8, 3), (8, 4), (6, 4)])
    # 3) Tap loop at (8,4) to external non-destructive INHIBIT at J2=(10,4) [4 steps, enters S]
    c.add_path([(8, 4), (8, 5), (10, 5), (10, 4)])
    # 4) P2=(9,1) -> two disjoint 4-step paths into J2=(10,4) [enters W and N]
    c.add_path([(9, 1), (9, 4), (10, 4)])
    c.add_path([(9, 1), (10, 1), (10, 4)])
    # 5) Output J2=(10,4) -> Q0=(12,4), Delta=16, d_mute=6
    c.add_path([(10, 4), (12, 4)])
    return c


def build_witness_r4_3_burst_011_detector() -> Circuit:
    c = _empty_for("R4_3_burst_011_detector")
    # Q0(t) = P0(t-d) AND P0(t-d-2) AND NOT P0(t-d-4) = u_2 XOR INHIBIT(u_2, a)
    # 1) u = P0(t-3) AND NOT P0(t-5) at J1=(4,4)
    c.add_path([(1, 4), (4, 4)])  # length 3 (W)
    c.add_path([(1, 4), (1, 3), (4, 3), (4, 4)])  # length 5 (N)
    c.add_path([(1, 4), (1, 5), (4, 5), (4, 4)])  # length 5 (S)
    # 2) a = P0(t-14) delivered via two disjoint 14-step paths into J2=(8,3) [N and W]
    c.add_path([(1, 4), (0, 4), (0, 1), (1, 1)])  # shared stem length 5
    c.add_path([(1, 1), (8, 1), (8, 3)])  # 5 + 9 = 14 (N)
    c.add_path([(1, 1), (1, 2), (6, 2), (6, 3), (8, 3)])  # 5 + 9 = 14 (W)
    # 3) Route u -> J2=(8,3) [13 steps -> b at delay 16, c at delay 18, enters S]
    #    v = u_2 AND NOT a = (P0(t-16) AND NOT P0(t-18)) AND NOT P0(t-14)
    c.add_path([(4, 4), (5, 4), (5, 7), (6, 7), (6, 6), (7, 6), (7, 7), (8, 7), (8, 3)])
    # 4) Route v from J2=(8,3) -> J3=(10,4) [3 steps -> a@17, b@19, c@21, enters N]
    c.add_path([(8, 3), (10, 3), (10, 4)])
    # 5) Tap u at (5,6) [length 3 from J1] -> J3=(10,4) [13 steps -> total 16 -> b@19, c@21, S]
    c.add_path([(5, 6), (4, 6), (4, 8), (10, 8), (10, 4)])
    # 6) Output J3=(10,4) -> Q0=(11,4), Delta=18
    c.add_path([(10, 4), (11, 4)])
    return c


def build_witness_r4_4_dual_muted_mem6_2out() -> Circuit:
    c = _empty_for("R4_4_dual_muted_mem6_2out")
    # 1) Shared undisturbed 6-step memory loop on left
    c.add_path([(1, 4), (2, 4)])
    c.add_path([(2, 4), (2, 3), (4, 3), (4, 4), (2, 4)])  # 6-step loop
    # 2) Common tap (4,4)->(5,4) splitting to two independent external MUTE gates
    c.add_path([(4, 4), (5, 4)])
    # 3) Top branch: J0=(10,2) muted by P1=(8,1) -> Q0=(12,2) [Delta0=15, d_mute0=5]
    c.add_path([(5, 4), (5, 3), (10, 3), (10, 2)])
    c.add_path([(8, 1), (10, 1), (10, 2)])
    c.add_path([(8, 1), (8, 2), (10, 2)])
    c.add_path([(10, 2), (12, 2)])
    # 4) Bottom branch: J1=(10,6) muted by P2=(8,7) -> Q1=(12,6) [Delta1=15, d_mute1=5]
    c.add_path([(5, 4), (5, 5), (10, 5), (10, 6)])
    c.add_path([(8, 7), (10, 7), (10, 6)])
    c.add_path([(8, 7), (8, 6), (10, 6)])
    c.add_path([(10, 6), (12, 6)])
    return c


WITNESS_BUILDERS_03 = {
    **WITNESS_BUILDERS_02,
    "R4_1_majority3_carry": build_witness_r4_1_majority3_carry,
    "R4_2_masked_mute_mem6": build_witness_r4_2_masked_mute_mem6,
    "R4_3_burst_011_detector": build_witness_r4_3_burst_011_detector,
    "R4_4_dual_muted_mem6_2out": build_witness_r4_4_dual_muted_mem6_2out,
}


def build_all_witnesses_03() -> dict[str, Circuit]:
    return {tid: WITNESS_BUILDERS_03[tid]() for tid in ALL_TASK_IDS}
