"""CapabilityArchive (DeltaPhi Quality-Diversity) and FlatMacroBag (Top-32 0-arg baseline)."""

from __future__ import annotations

from dataclasses import dataclass

from inventor.oie.ir import HigherOrderCombinator, SkillNode
from inventor.oie.mdl_guard import CausalMDLGuard


@dataclass(frozen=True)
class ArchiveEntry:
    """One skill stored in the DeltaPhi CapabilityArchive."""

    niche_key: tuple[int, ...]
    expr: SkillNode
    support_count: int
    mdl_gain_bits: float


class CapabilityArchive:
    """Quality-Diversity archive indexed by behavioral DeltaPhi niche signatures.

    Every admission MUST pass CausalMDLGuard.check_library_admission(...).
    """

    def __init__(self, guard: CausalMDLGuard | None = None, max_niches: int = 128) -> None:
        self.guard = guard if guard is not None else CausalMDLGuard()
        self.max_niches = max_niches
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
        if not self.guard.check_library_admission(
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
                # Evict lowest-value niche only if candidate beats it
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

        # Replace niche elite only if strictly shorter MDL or strictly higher MDL gain
        if (mdl_gain_bits, -expr.mdl_bits) > (existing.mdl_gain_bits, -existing.expr.mdl_bits):
            self._niches[niche_key] = ArchiveEntry(niche_key, expr, support_count, mdl_gain_bits)
            return True
        return False

    def admit_combinator(self, comb: HigherOrderCombinator) -> bool:
        if not self.guard.check_library_admission(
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
