"""CausalMDLGuard: anti-memorization and principled bitwise DAG-MDL compression gate for OIE-Core."""

from __future__ import annotations

import math
from dataclasses import dataclass

from inventor.oie.contract import GoalContract, GoalEvaluation
from inventor.oie.ir import SkillNode


@dataclass(frozen=True)
class MDLVerdict:
    """Result of checking a SkillNode or library candidate under CausalMDLGuard."""

    accepted: bool
    reason: str
    mdl_bits: float
    target_entropy_bits: float
    compression_ratio: float


def compute_dag_mdl_bits(expr: SkillNode, combinator_library_size: int = 0) -> float:
    """Compute honest bitwise description length with DAG sharing.

    - Each unique node pays its true SkillNode / COMB_CALL cost on first occurrence:
        * INPUT / STATE / SLOT: 1.0 bit
        * COMBINATOR_APP: log2(max(2, combinator_library_size + 1)) bits
        * PRIM / FIXPOINT / CARRIER_MAP / PEEL_MAP / DISPATCH: 4.2 + 2.0 * len(params) bits
    - Each subsequent reference to an already-encoded DAG node pays a pointer cost of
      ceil(log2(dag_nc + 1)) bits (never below 1.0 bit).
    """
    unique_ids: set[int] = set()

    def _collect(node: SkillNode) -> None:
        fid = node._fast_id
        if fid in unique_ids:
            return
        unique_ids.add(fid)
        for a in node.args:
            _collect(a)

    _collect(expr)
    dag_nc = len(unique_ids)
    ptr_bits = float(max(1, math.ceil(math.log2(dag_nc + 1))))
    comb_call_bits = math.log2(max(2, combinator_library_size + 1))

    encoded: set[int] = set()

    def _cost(node: SkillNode) -> float:
        fid = node._fast_id
        if fid in encoded:
            return ptr_bits
        encoded.add(fid)
        if node.kind in ("INPUT", "STATE", "SLOT"):
            base = 1.0
        elif node.kind == "COMBINATOR_APP":
            base = comb_call_bits
        else:
            base = 4.2 + 2.0 * len(node.params)
        return base + sum(_cost(a) for a in node.args)

    return _cost(expr)


class CausalMDLGuard:
    """Rejects per-example memorizers and bloated programs lacking causal compression.

    Rules:
      1. Any piecewise conditional dispatch with branch support < 2 when example_count >= 2
         is rejected as a memorizer.
      2. Program description length is computed honestly via `compute_dag_mdl_bits`
         (full node cost for unique nodes + ceil(log2(dag_nc + 1)) pointer cost for DAG reuse).
      3. A task solution is accepted if either:
         - it is compact (dag_nc <= compact_node_cap and mdl_bits < entropy or ratio <= 1.25),
         - OR it achieves genuine description-length compression (mdl_bits <= max_mdl_ratio * entropy).
      4. For tasks with tiny targets (entropy < 16 bits), deep trees (dag_nc > 10) are rejected.
      5. A library / archive candidate requires either positive CausalMDL gain (mdl_gain_bits > 0
         and support_count >= min_support) OR opening a genuinely novel DeltaPhi niche with
         bounded node complexity.
    """

    def __init__(
        self,
        *,
        max_mdl_ratio: float = 0.85,
        compact_node_cap: int = 12,
        min_library_support: int = 2,
        max_library_nodes: int = 24,
    ) -> None:
        self.max_mdl_ratio = max_mdl_ratio
        self.compact_node_cap = compact_node_cap
        self.min_library_support = min_library_support
        self.max_library_nodes = max_library_nodes

    @staticmethod
    def _dag_node_count(expr: SkillNode) -> int:
        seen: set[int] = set()

        def _walk(node: SkillNode) -> None:
            if node._fast_id in seen:
                return
            seen.add(node._fast_id)
            for a in node.args:
                _walk(a)

        _walk(expr)
        return len(seen)

    @staticmethod
    def _has_piecewise_memorizer_structure(expr: SkillNode) -> bool:
        """Detect brittle per-example dispatch chains or excessive DAG bloat."""
        if expr.kind == "DISPATCH":
            return True
        if CausalMDLGuard._dag_node_count(expr) > 48:
            return True
        return any(a.kind == "DISPATCH" for a in expr.args)

    @staticmethod
    def _count_overlay_intersect_nodes(expr: SkillNode) -> int:
        seen: set[int] = set()
        count = 0

        def _walk(node: SkillNode) -> None:
            nonlocal count
            if node._fast_id in seen:
                return
            seen.add(node._fast_id)
            if node.kind == "PRIM" and node.op in ("mask_overlay", "mask_intersect"):
                count += 1
            for a in node.args:
                _walk(a)

        _walk(expr)
        return count

    def check_task_solution(
        self,
        expr: SkillNode,
        contract: GoalContract,
        evaluation: GoalEvaluation,
        *,
        combinator_library_size: int = 0,
    ) -> MDLVerdict:
        dag_nc = self._dag_node_count(expr)
        mdl = compute_dag_mdl_bits(expr, combinator_library_size=combinator_library_size)
        entropy = max(1.0, contract.target_entropy_bits())
        ratio = mdl / entropy

        if not evaluation.exact_all:
            return MDLVerdict(False, "not_exact_all", mdl, entropy, ratio)

        if self._has_piecewise_memorizer_structure(expr):
            return MDLVerdict(False, "piecewise_memorizer_rejected", mdl, entropy, ratio)

        n_ex = contract.example_count()
        overlay_cnt = self._count_overlay_intersect_nodes(expr)
        if n_ex >= 2 and overlay_cnt >= 2 and mdl >= entropy:
            return MDLVerdict(False, "overlay_memorizer_exceeds_entropy", mdl, entropy, ratio)

        if n_ex >= 2 and dag_nc > self.compact_node_cap and ratio > self.max_mdl_ratio:
            return MDLVerdict(False, "mdl_ratio_exceeded", mdl, entropy, ratio)

        if entropy < 16.0 and dag_nc > 10:
            return MDLVerdict(False, "small_target_overfit_rejected", mdl, entropy, ratio)

        if ratio > 1.25 and dag_nc > self.compact_node_cap:
            return MDLVerdict(False, "no_compression_gain", mdl, entropy, ratio)

        return MDLVerdict(True, "accepted", mdl, entropy, ratio)

    def check_library_admission(
        self,
        expr: SkillNode,
        *,
        support_count: int,
        mdl_gain_bits: float,
        delta_phi_is_novel: bool,
    ) -> bool:
        """Gate every admission into CapabilityArchive via CausalMDL or novel DeltaPhi niche."""
        if expr.node_count < 2 or expr.node_count > self.max_library_nodes:
            return False
        if self._has_piecewise_memorizer_structure(expr):
            return False
        if support_count >= self.min_library_support and mdl_gain_bits > 0.0:
            return True
        if delta_phi_is_novel and expr.node_count <= self.compact_node_cap:
            return True
        return False
