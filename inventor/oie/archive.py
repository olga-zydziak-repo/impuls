"""CapabilityArchive (multi-dimensional DeltaPhi Quality-Diversity) and FlatMacroBag (Top-32 B1)."""

from __future__ import annotations

from dataclasses import dataclass

from inventor.oie.contract import GoalContract, GoalEvaluation
from inventor.oie.ir import HigherOrderCombinator, SkillNode
from inventor.oie.mdl_guard import CausalMDLGuard


@dataclass(frozen=True)
class ArchiveEntry:
    """One skill stored in the DeltaPhi CapabilityArchive."""

    niche_key: tuple[int, ...]
    expr: SkillNode
    support_count: int
    mdl_gain_bits: float


def compute_delta_phi_niche(
    expr: SkillNode,
    contract: GoalContract,
    evaluation: GoalEvaluation,
) -> tuple[int, ...]:
    """Compute a compact, domain-agnostic 6-tuple behavioral DeltaPhi niche signature.

    Dimensions:
      0: shape_regime (0=same, 1=swap_hw, 2=shrink_r, 3=shrink_c, 4=shrink_both,
                       5=grow_r, 6=grow_c, 7=grow_both, 8=mixed)
      1: palette_regime (0=same_palette, 1=subset_recolor, 2=novel_color_added, 3=reduced)
      2: nz_balance_mode (from evaluation.delta_phi summary)
      3: structural_op_mask (bitmask: frame=1, shift/dilate=2, mask_bin=4, axis=8,
                             fixpoint=16, carrier/peel=32, combinator=64)
      4: precision_tier (2=exact_all, 1=clean_prec1_partial, 0=other)
      5: depth_bucket (min(4, expr.node_count // 3))
    """
    shapes = contract.shape_summary()
    if all(si == so for si, so in shapes):
        s_code = 0
    elif all(si[0] == so[1] and si[1] == so[0] and si[0] != si[1] for si, so in shapes):
        s_code = 1
    elif all(so[0] < si[0] and so[1] < si[1] for si, so in shapes):
        s_code = 4
    elif all(so[0] < si[0] and so[1] == si[1] for si, so in shapes):
        s_code = 2
    elif all(so[0] == si[0] and so[1] < si[1] for si, so in shapes):
        s_code = 3
    elif all(so[0] > si[0] and so[1] > si[1] for si, so in shapes):
        s_code = 7
    elif all(so[0] > si[0] and so[1] == si[1] for si, so in shapes):
        s_code = 5
    elif all(so[0] == si[0] and so[1] > si[1] for si, so in shapes):
        s_code = 6
    else:
        s_code = 8

    in_pal, out_pal = contract.palette_summary()
    in_set = set(in_pal)
    out_set = set(out_pal)
    if in_set == out_set:
        p_code = 0
    elif out_set - in_set:
        p_code = 2
    elif in_set - out_set:
        p_code = 3
    else:
        p_code = 1

    # Summarize behavioral delta_phi parity/sign across examples
    dphi = evaluation.delta_phi
    if len(dphi) >= 2:
        nz_signs = {dphi[i] for i in range(1, len(dphi), 2)}
        nz_code = next(iter(nz_signs)) if len(nz_signs) == 1 else 3
    else:
        nz_code = 0

    op_mask = 0

    def _walk_ops(n: SkillNode) -> None:
        nonlocal op_mask
        if n.kind == "FIXPOINT":
            op_mask |= 16
        elif n.kind in ("CARRIER_MAP", "PEEL_MAP"):
            op_mask |= 32
        elif n.kind == "COMBINATOR_APP":
            op_mask |= 64
        elif n.kind == "PRIM":
            if n.op.startswith("frame_"):
                op_mask |= 1
            elif n.op in ("shift_step", "dilate_step", "grow_step_masked", "first_nonzero_seed"):
                op_mask |= 2
            elif n.op.startswith("mask_"):
                op_mask |= 4
            elif n.op.startswith("axis_"):
                op_mask |= 8
        for ch in n.args:
            _walk_ops(ch)

    _walk_ops(expr)
    prec_tier = 2 if evaluation.exact_all else (1 if evaluation.changed_precision >= 0.999 and evaluation.changed_tp >= 2 else 0)
    depth_b = min(4, expr.node_count // 3)
    return (s_code, p_code, nz_code, op_mask, prec_tier, depth_b)


class CapabilityArchive:
    """Quality-Diversity archive indexed by behavioral DeltaPhi niche signatures.

    Every admission MUST pass CausalMDLGuard.check_library_admission(...) when guard is enabled.
    """

    def __init__(
        self,
        guard: CausalMDLGuard | None = None,
        max_niches: int = 128,
        enforce_guard: bool = True,
    ) -> None:
        self.guard = guard if guard is not None else CausalMDLGuard()
        self.max_niches = max_niches
        self.enforce_guard = enforce_guard
        self._niches: dict[tuple[int, ...], ArchiveEntry] = {}
        self._combinators: dict[str, HigherOrderCombinator] = {}
        self.rejected_count = 0

    def try_admit(
        self,
        niche_key: tuple[int, ...],
        expr: SkillNode,
        *,
        support_count: int,
        mdl_gain_bits: float,
    ) -> bool:
        is_novel = niche_key not in self._niches
        if self.enforce_guard and not self.guard.check_library_admission(
            expr,
            support_count=support_count,
            mdl_gain_bits=mdl_gain_bits,
            delta_phi_is_novel=is_novel,
        ):
            self.rejected_count += 1
            return False

        existing = self._niches.get(niche_key)
        if existing is None:
            if len(self._niches) >= self.max_niches:
                worst_key = min(
                    self._niches,
                    key=lambda k: (self._niches[k].mdl_gain_bits, -self._niches[k].expr.mdl_bits),
                )
                worst = self._niches[worst_key]
                if (mdl_gain_bits, -expr.mdl_bits) <= (worst.mdl_gain_bits, -worst.expr.mdl_bits):
                    self.rejected_count += 1
                    return False
                del self._niches[worst_key]
            self._niches[niche_key] = ArchiveEntry(niche_key, expr, support_count, mdl_gain_bits)
            return True

        if (mdl_gain_bits, -expr.mdl_bits) > (existing.mdl_gain_bits, -existing.expr.mdl_bits):
            self._niches[niche_key] = ArchiveEntry(niche_key, expr, support_count, mdl_gain_bits)
            return True
        return False

    def admit_combinator(self, comb: HigherOrderCombinator) -> bool:
        if self.enforce_guard and not self.guard.check_library_admission(
            comb.template,
            support_count=comb.support_count,
            mdl_gain_bits=comb.mdl_gain_bits,
            delta_phi_is_novel=False,
        ):
            self.rejected_count += 1
            return False
        self._combinators[comb.name] = comb
        return True

    @property
    def niche_count(self) -> int:
        return len(self._niches)

    @property
    def combinators(self) -> dict[str, HigherOrderCombinator]:
        return dict(self._combinators)

    def entries(self) -> list[ArchiveEntry]:
        return sorted(
            self._niches.values(),
            key=lambda e: (-e.mdl_gain_bits, e.expr.mdl_bits, e.expr.canonical_key),
        )

    def select_for_shape_regime(self, shape_code: int, limit: int = 16) -> list[SkillNode]:
        """Return deduplicated archive elites prioritizing matching shape_regime_code."""
        ranked = sorted(
            self._niches.values(),
            key=lambda e: (
                0 if (e.niche_key and e.niche_key[0] == shape_code) else 1,
                -e.mdl_gain_bits,
                e.expr.mdl_bits,
                e.expr.canonical_key,
            ),
        )
        out: list[SkillNode] = []
        seen: set[str] = set()
        for entry in ranked:
            k = entry.expr.canonical_key
            if k not in seen and not entry.expr.uses_slot():
                seen.add(k)
                out.append(entry.expr)
                if len(out) >= limit:
                    break
        return out


class FlatMacroBag:
    """Baseline B1_FlatMacroBag_TopFreq: Top-32 0-arg macros ranked purely by raw frequency.

    Explicitly has NO higher-order functional slots, NO DeltaPhi niche indexing,
    and NO algebraic rewrite rules.
    """

    def __init__(self, max_size: int = 32) -> None:
        self.max_size = max_size
        self._counts: dict[str, int] = {}
        self._nodes: dict[str, SkillNode] = {}

    def record_program(self, expr: SkillNode) -> None:
        """Record non-trivial 0-arg subtrees (node_count 2..8) by raw occurrence frequency."""
        seen_in_task: set[str] = set()

        def _walk(node: SkillNode) -> None:
            if node.kind == "INPUT" or node.uses_slot():
                return
            nc = node.node_count
            if 2 <= nc <= 8:
                key = node.canonical_key
                if key not in seen_in_task:
                    seen_in_task.add(key)
                    self._counts[key] = self._counts.get(key, 0) + 1
                    self._nodes[key] = node
            for child in node.args:
                _walk(child)

        _walk(expr)

    def top_macros(self) -> list[SkillNode]:
        ranked = sorted(
            self._counts.items(),
            key=lambda kv: (-kv[1], self._nodes[kv[0]].node_count, kv[0]),
        )
        return [self._nodes[k] for k, _ in ranked[: self.max_size]]
