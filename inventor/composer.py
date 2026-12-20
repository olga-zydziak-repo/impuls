"""Abstract symbolic DAG program synthesizer over discovered OperatorLibrary bricks.

Strict invariants:
- ZERO access to task_id, family, description, or semantic port names.
- ZERO calls to grid physics simulators (pure symbolic evaluation of discovered brick rules).
- Uses ONLY operators currently present in OperatorLibrary (+ base Wire and Xor).
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations
from typing import Any, Mapping, Sequence

from inventor.adapter import TaskBoardAdapter
from inventor.library import OperatorLibrary


@dataclass(frozen=True, slots=True)
class ProgramDAG:
    """Port-name-agnostic symbolic circuit program synthesized from OperatorLibrary."""

    kind: str  # "combinational" | "stateful"
    op_count: int
    # For combinational programs: mapping out_port -> spec dict
    # Spec kinds: ("port", p), ("xor", p1, p2), ("inhibit", p1, p2),
    #             ("dual_inhibit", p_data, p_c1, p_c2), ("and", p1, p2)
    comb_outputs: dict[str, tuple[Any, ...]] | None = None
    # For stateful MemoryBrick programs:
    mem_period: int | None = None
    data_port: str | None = None
    pre_mask_port: str | None = None
    loop_gate_port: str | None = None
    post_mute_port: str | None = None
    post_demux_port: str | None = None
    demux_inhibit_out_port: str | None = None
    demux_and_out_port: str | None = None

    def summary(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "op_count": self.op_count,
            "comb_outputs": {k: list(v) for k, v in self.comb_outputs.items()}
            if self.comb_outputs
            else None,
            "mem_period": self.mem_period,
            "data_port": self.data_port,
            "pre_mask_port": self.pre_mask_port,
            "loop_gate_port": self.loop_gate_port,
            "post_mute_port": self.post_mute_port,
            "post_demux_port": self.post_demux_port,
            "demux_inhibit_out_port": self.demux_inhibit_out_port,
            "demux_and_out_port": self.demux_and_out_port,
        }


def _eval_comb_expr(
    expr: tuple[Any, ...],
    inputs: Mapping[str, Sequence[int]],
    steps: int,
) -> list[int]:
    """Evaluate a combinational symbolic expression with a clean nominal delay of 2 steps."""
    tag = expr[0]
    if tag == "const0":
        return [0] * steps
    if tag == "port":
        seq = inputs[expr[1]]
        return [0, 0] + [int(seq[t - 2]) for t in range(2, steps)]
    if tag == "xor":
        s1 = inputs[expr[1]]
        s2 = inputs[expr[2]]
        return [0, 0] + [int(s1[t - 2]) ^ int(s2[t - 2]) for t in range(2, steps)]
    if tag == "inhibit":
        s1 = inputs[expr[1]]
        s2 = inputs[expr[2]]
        return [0, 0] + [1 if (s1[t - 2] and not s2[t - 2]) else 0 for t in range(2, steps)]
    if tag == "dual_inhibit":
        s0 = inputs[expr[1]]
        s1 = inputs[expr[2]]
        s2 = inputs[expr[3]]
        return [0, 0] + [
            1 if (s0[t - 2] and not s1[t - 2] and not s2[t - 2]) else 0
            for t in range(2, steps)
        ]
    if tag == "and":
        # Synthesized as Xor(p1, Inhibit(p1, p2)) using 1 InhibitBrick + 1 XorMerge
        s1 = inputs[expr[1]]
        s2 = inputs[expr[2]]
        return [0, 0] + [1 if (s1[t - 2] and s2[t - 2]) else 0 for t in range(2, steps)]
    raise ValueError(f"Unknown combinational expr tag: {tag!r}")


def _eval_stateful_program(
    prog: ProgramDAG,
    inputs: Mapping[str, Sequence[int]],
    out_ports: tuple[str, ...],
    steps: int,
) -> dict[str, list[int]]:
    """Evaluate abstract symbolic transfer function of MemoryBrick(L) composed with InhibitBrick."""
    assert prog.mem_period is not None
    assert prog.data_port is not None
    L = prog.mem_period

    data_seq = inputs[prog.data_port]
    mask_seq = inputs[prog.pre_mask_port] if prog.pre_mask_port is not None else None
    gate_seq = inputs[prog.loop_gate_port] if prog.loop_gate_port is not None else None
    mute_seq = inputs[prog.post_mute_port] if prog.post_mute_port is not None else None
    demux_seq = inputs[prog.post_demux_port] if prog.post_demux_port is not None else None

    # Nominal structural pipeline delays representing physical routing:
    # pre-stage delay d_pre = 4, loop ring buffer of length L with LOOP_GATE at slot L//2,
    # loop gate arrival delay d_gate = 3, output wire delay d_out = 4, post-gate control delay d_post = 6.
    d_pre = 4
    d_gate = 3
    d_out = 4
    d_post = 6
    gate_slot = L // 2

    ring = [0] * L
    out_pipe = [0] * d_out
    stream_m = [0] * steps

    for t in range(steps):
        # 1) Pre-loop write signal
        if t >= d_pre:
            d_bit = int(data_seq[t - d_pre])
            if mask_seq is not None:
                m_bit = int(mask_seq[t - d_pre])
                write_bit = 1 if (d_bit and not m_bit) else 0
            else:
                write_bit = d_bit
        else:
            write_bit = 0

        # 2) Loop step: rotate ring, XOR write_bit into slot 0, apply LOOP_GATE INHIBIT at gate_slot
        prev_tail = ring[L - 1]
        new_ring = [0] * L
        new_ring[0] = write_bit ^ prev_tail
        for idx in range(1, L):
            new_ring[idx] = ring[idx - 1]

        if gate_seq is not None and t >= d_gate and gate_seq[t - d_gate]:
            new_ring[gate_slot] = 0

        ring = new_ring

        # 3) Output tap from slot L-1 through output pipe
        out_pipe.append(ring[L - 1])
        stream_m[t] = out_pipe.pop(0)

    if prog.post_demux_port is not None and len(out_ports) == 2:
        assert demux_seq is not None
        assert prog.demux_inhibit_out_port is not None
        assert prog.demux_and_out_port is not None
        out_inh = [0] * steps
        out_and = [0] * steps
        for t in range(steps):
            sel = int(demux_seq[t - d_post]) if t >= d_post else 0
            m_val = stream_m[t]
            out_inh[t] = 1 if (m_val and not sel) else 0
            out_and[t] = 1 if (m_val and sel) else 0
        return {
            prog.demux_inhibit_out_port: out_inh,
            prog.demux_and_out_port: out_and,
        }

    if prog.post_mute_port is not None:
        assert mute_seq is not None
        out_muted = [
            1 if (stream_m[t] and not (mute_seq[t - d_post] if t >= d_post else 0)) else 0
            for t in range(steps)
        ]
        return {out_ports[0]: out_muted}

    return {out_ports[0]: stream_m}


def synthesize_program_dags(
    adapter: TaskBoardAdapter,
    library: OperatorLibrary,
) -> list[ProgramDAG]:
    """Synthesize minimal abstract DAG programs passing handle.public_cases via check_case_set.

    Strictly uses only operators present in `library` (+ base Wire/Xor).
    Returns passing programs ordered by smallest operator count.
    """
    in_ports = adapter.input_ports
    out_ports = adapter.output_ports
    cases = adapter.public_cases
    steps = adapter.steps
    has_inhibit = library.has_inhibit()
    mem_periods = library.supported_memory_periods()

    passing: list[ProgramDAG] = []

    # ------------------------------------------------------------------
    # 1) Combinational DAG synthesis (depth <= 2, size <= 3 operators)
    # ------------------------------------------------------------------
    expr_candidates: list[tuple[int, tuple[Any, ...]]] = []
    for p in in_ports:
        expr_candidates.append((0, ("port", p)))
    for i in range(len(in_ports)):
        for j in range(i + 1, len(in_ports)):
            expr_candidates.append((1, ("xor", in_ports[i], in_ports[j])))

    if has_inhibit:
        for p1, p2 in permutations(in_ports, 2):
            expr_candidates.append((1, ("inhibit", p1, p2)))
        for i in range(len(in_ports)):
            for j in range(i + 1, len(in_ports)):
                expr_candidates.append((2, ("and", in_ports[i], in_ports[j])))
        if len(in_ports) >= 3:
            for p0 in in_ports:
                others = [p for p in in_ports if p != p0]
                for i in range(len(others)):
                    for j in range(i + 1, len(others)):
                        expr_candidates.append((2, ("dual_inhibit", p0, others[i], others[j])))

    # Evaluate each candidate expression per output port
    if len(out_ports) == 1:
        q0 = out_ports[0]
        for cost, expr in expr_candidates:
            outs_per_case = [{q0: _eval_comb_expr(expr, c["inputs"], steps)} for c in cases]
            ok, _, _ = adapter.check_case_set(cases, outs_per_case)
            if ok:
                passing.append(
                    ProgramDAG(kind="combinational", op_count=cost, comb_outputs={q0: expr})
                )
    elif len(out_ports) == 2:
        q0, q1 = out_ports
        # Find best expressions independently per output port using single-port accuracy
        q0_winners: list[tuple[int, tuple[Any, ...]]] = []
        q1_winners: list[tuple[int, tuple[Any, ...]]] = []
        zeros_cases = [[0] * steps for _ in cases]
        for cost, expr in expr_candidates:
            evals = [_eval_comb_expr(expr, c["inputs"], steps) for c in cases]
            # Check port q0 accuracy via public check_case_set
            _, _, det0 = adapter.check_case_set(
                cases, [{q0: ev, q1: z} for ev, z in zip(evals, zeros_cases)]
            )
            if det0.get("per_port_accuracy", {}).get(q0, 0.0) == 1.0:
                q0_winners.append((cost, expr))
            _, _, det1 = adapter.check_case_set(
                cases, [{q0: z, q1: ev} for ev, z in zip(evals, zeros_cases)]
            )
            if det1.get("per_port_accuracy", {}).get(q1, 0.0) == 1.0:
                q1_winners.append((cost, expr))

        for c0, e0 in q0_winners:
            for c1, e1 in q1_winners:
                outs_per_case = [
                    {
                        q0: _eval_comb_expr(e0, c["inputs"], steps),
                        q1: _eval_comb_expr(e1, c["inputs"], steps),
                    }
                    for c in cases
                ]
                ok, _, _ = adapter.check_case_set(cases, outs_per_case)
                if ok:
                    passing.append(
                        ProgramDAG(
                            kind="combinational",
                            op_count=c0 + c1,
                            comb_outputs={q0: e0, q1: e1},
                        )
                    )

    if passing:
        passing.sort(key=lambda d: d.op_count)
        return passing

    # ------------------------------------------------------------------
    # 2) Stateful DAG synthesis using discovered MemoryBrick(L) (+ InhibitBrick)
    # ------------------------------------------------------------------
    if not mem_periods:
        return []

    stateful_candidates: list[ProgramDAG] = []
    for L in mem_periods:
        if len(out_ports) == 1:
            # 2a) Plain memory loop (1 operator)
            for p_data in in_ports:
                stateful_candidates.append(
                    ProgramDAG(kind="stateful", op_count=1, mem_period=L, data_port=p_data)
                )
            if has_inhibit and len(in_ports) >= 2:
                # 2b) 2-operator compositions: loop_gate, pre_mask, or post_mute
                for p_data, p_ctrl in permutations(in_ports, 2):
                    stateful_candidates.append(
                        ProgramDAG(
                            kind="stateful",
                            op_count=2,
                            mem_period=L,
                            data_port=p_data,
                            loop_gate_port=p_ctrl,
                        )
                    )
                    stateful_candidates.append(
                        ProgramDAG(
                            kind="stateful",
                            op_count=2,
                            mem_period=L,
                            data_port=p_data,
                            pre_mask_port=p_ctrl,
                        )
                    )
                    stateful_candidates.append(
                        ProgramDAG(
                            kind="stateful",
                            op_count=2,
                            mem_period=L,
                            data_port=p_data,
                            post_mute_port=p_ctrl,
                        )
                    )
            if has_inhibit and len(in_ports) >= 3:
                # 2c) 3-operator compositions: pre_mask + loop_gate
                for p_data, p_mask, p_gate in permutations(in_ports, 3):
                    stateful_candidates.append(
                        ProgramDAG(
                            kind="stateful",
                            op_count=3,
                            mem_period=L,
                            data_port=p_data,
                            pre_mask_port=p_mask,
                            loop_gate_port=p_gate,
                        )
                    )
        elif len(out_ports) == 2 and has_inhibit and len(in_ports) >= 2:
            q0, q1 = out_ports
            for p_data, p_sel in permutations(in_ports, 2):
                for inh_q, and_q in ((q0, q1), (q1, q0)):
                    stateful_candidates.append(
                        ProgramDAG(
                            kind="stateful",
                            op_count=3,
                            mem_period=L,
                            data_port=p_data,
                            post_demux_port=p_sel,
                            demux_inhibit_out_port=inh_q,
                            demux_and_out_port=and_q,
                        )
                    )

    for prog in stateful_candidates:
        outs_per_case = [
            _eval_stateful_program(prog, c["inputs"], out_ports, steps) for c in cases
        ]
        ok, _, _ = adapter.check_case_set(cases, outs_per_case)
        if ok:
            passing.append(prog)

    passing.sort(key=lambda d: (d.op_count, d.mem_period or 0))
    return passing
