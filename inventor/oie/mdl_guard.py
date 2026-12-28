"""CausalMDLGuard: anti-memorization and compression gate for OIE-Core."""

from __future__ import annotations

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


class CausalMDLGuard:
    """Rejects per-example memorizers and bloated programs lacking causal compression.

    Rules:
      1. Any piecewise conditional dispatch with branch support < 2 when example_count >= 2
         is rejected as a memorizer.
      2. A task solution is accepted if either:
         - it is compact (node_count <= compact_node_cap and mdl_bits <= max_mdl_ratio * entropy + margin),
         - OR it achieves genuine description-length compression (mdl_bits < max_mdl_ratio * target_entropy_bits).
      3. For tasks with tiny targets (e.g., 1x1 outputs where entropy is tiny), compact general
         programs (node_count <= 10) without per-example branching are still permitted ONLY if
         their color/shape rule is uniform across >= 2 examples.
      4. A library / archive candidate requires either positive CausalMDL gain (mdl_gain_bits > 0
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
    def _has_piecewise_memorizer_structure(expr: SkillNode) -> bool:
        """Detect brittle per-example dispatch chains or excessive literal recolor chains."""
        if expr.kind == "DISPATCH":
            return True
        if expr.node_count > 36:
            return True
        return any(CausalMDLGuard._has_piecewise_memorizer_structure(a) for a in expr.args)

    @staticmethod
    def _count_overlay_intersect_nodes(expr: SkillNode) -> int:
        own = 1 if (expr.kind == "PRIM" and expr.op in ("mask_overlay", "mask_intersect")) else 0
        return own + sum(CausalMDLGuard._count_overlay_intersect_nodes(a) for a in expr.args)

    def check_task_solution(
        self,
        expr: SkillNode,
        contract: GoalContract,
        evaluation: GoalEvaluation,
    ) -> MDLVerdict:
        mdl = expr.mdl_bits
        entropy = max(1.0, contract.target_entropy_bits())
        ratio = mdl / entropy

        if not evaluation.exact_all:
            return MDLVerdict(False, "not_exact_all", mdl, entropy, ratio)

        if self._has_piecewise_memorizer_structure(expr):
            return MDLVerdict(False, "piecewise_memorizer_rejected", mdl, entropy, ratio)

        n_ex = contract.example_count()
        overlay_cnt = self._count_overlay_intersect_nodes(expr)
        # Reject deep conditional overlay/intersect cascades exceeding raw target entropy bits
        if n_ex >= 2 and overlay_cnt >= 2 and mdl >= entropy:
            return MDLVerdict(False, "overlay_memorizer_exceeds_entropy", mdl, entropy, ratio)

        # Reject trivial identity memorization if entropy is tiny and program is overly bloated
        if n_ex >= 2 and expr.node_count > self.compact_node_cap and ratio > self.max_mdl_ratio:
            return MDLVerdict(False, "mdl_ratio_exceeded", mdl, entropy, ratio)

        # On very small outputs (entropy < 16 bits), disallow deep chains that overfit 1-2 cells
        if entropy < 16.0 and expr.node_count > 6:
            return MDLVerdict(False, "small_target_overfit_rejected", mdl, entropy, ratio)

        if ratio > 1.25 and expr.node_count > 8:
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
