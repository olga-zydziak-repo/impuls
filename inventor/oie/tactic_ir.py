"""Hindsight Trace Bank (D_t) and Terminating Tactic-IR (H_t) for NOGA_06_HOOPS_RSI.

Strict compliance:
  - Pure stdlib within ALLOWED_STDLIB_ROOTS.
  - |H_0| == 0 in Python source: zero pre-populated tactics; every InducedTactic is
    synthesized bottom-up from >= 3 distinct POOL05_TRAIN_100 hindsight traces.
  - Terminating Tactic-IR: every tactic executes a bounded finite subgoal plan under
    a shared BudgetCounter and explicit step_budget_ops cap.
  - Zero access to private GoalContract fields or .planes.
"""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from inventor.oie.contract import BatchState
from inventor.oie.ir import SkillNode
from inventor.oie.oe_kernel import OETraceRecord

SHAPE_REGIME_DOMAIN: tuple[str, ...] = (
    "same_shape",
    "swap_axes",
    "shrink_both",
    "shrink_r",
    "shrink_c",
    "grow_both",
    "grow_r",
    "grow_c",
    "mixed_shape",
    "any_shrink",
    "any_shape",
)

PALETTE_SCOPE_DOMAIN: tuple[str, ...] = (
    "same_palette",
    "add_palette",
    "drop_palette",
    "replace_palette",
    "subset_palette",
    "any",
)

CONTROL_FAMILY_DOMAIN: tuple[str, ...] = (
    "fixpoint_node",
    "carrier_map_node",
    "peel_map_node",
    "grow_step_masked",
    "overlay_cover",
)

WITNESS_MODE_DOMAIN: tuple[str, ...] = (
    "ortho_ray",
    "color_carrier_ray",
    "bbox_projection",
    "color_carrier_span",
    "color_layer_factor",
    "carrier_recolor",
    "component_peel",
    "component_peel_compact",
    "grow_from_seed",
    "grow_region_split",
    "residual_overlay",
    "axis_slice_cover",
)

POST_MODE_DOMAIN: tuple[str, ...] = (
    "direct",
    "overlay_x",
    "novel_recolor_overlay",
    "axis_compact_post",
    "d4_recolor_close",
)


def classify_hindsight_pair_invariants(
    x_batch: BatchState,
    y_hat: BatchState,
) -> tuple[str, str, str]:
    """Compute purely public relational invariants (shape_regime, palette_regime, nz_delta) for (X, Y_hat)."""
    shapes = tuple(((gx.height, gx.width), (gy.height, gy.width)) for gx, gy in zip(x_batch.grids, y_hat.grids))
    all_same = all(si == so for si, so in shapes)
    all_swap = all(si[0] == so[1] and si[1] == so[0] and si[0] != si[1] for si, so in shapes)
    all_shrink_both = all(so[0] < si[0] and so[1] < si[1] for si, so in shapes)
    all_shrink_r = all(so[0] < si[0] and so[1] == si[1] for si, so in shapes)
    all_shrink_c = all(so[0] == si[0] and so[1] < si[1] for si, so in shapes)
    all_grow_both = all(so[0] > si[0] and so[1] > si[1] for si, so in shapes)
    all_grow_r = all(so[0] > si[0] and so[1] == si[1] for si, so in shapes)
    all_grow_c = all(so[0] == si[0] and so[1] > si[1] for si, so in shapes)

    if all_same:
        shape_regime = "same_shape"
    elif all_swap:
        shape_regime = "swap_axes"
    elif all_shrink_both:
        shape_regime = "shrink_both"
    elif all_shrink_r:
        shape_regime = "shrink_r"
    elif all_shrink_c:
        shape_regime = "shrink_c"
    elif all_grow_both:
        shape_regime = "grow_both"
    elif all_grow_r:
        shape_regime = "grow_r"
    elif all_grow_c:
        shape_regime = "grow_c"
    else:
        shape_regime = "mixed_shape"

    in_mask = 0
    out_mask = 0
    for gx, gy in zip(x_batch.grids, y_hat.grids):
        in_mask |= gx.active_colors
        out_mask |= gy.active_colors
    in_set = {c for c in range(10) if (in_mask >> c) & 1}
    out_set = {c for c in range(10) if (out_mask >> c) & 1}
    novel_out = {c for c in out_set if c != 0 and c not in in_set}
    vanished_in = {c for c in in_set if c not in out_set}

    if in_set == out_set:
        palette_regime = "same_palette"
    elif novel_out and vanished_in:
        palette_regime = "replace_palette"
    elif novel_out:
        palette_regime = "add_palette"
    elif vanished_in:
        palette_regime = "drop_palette"
    else:
        palette_regime = "subset_palette"

    if not all_same:
        nz_delta = "shape_changed"
    else:
        any_add = False
        any_del = False
        for gx, gy in zip(x_batch.grids, y_hat.grids):
            xnz = gx.nonzero_mask
            ynz = gy.nonzero_mask
            if ynz & ~xnz:
                any_add = True
            if xnz & ~ynz:
                any_del = True
        if any_add and not any_del:
            nz_delta = "grow_nz"
        elif any_del and not any_add:
            nz_delta = "shrink_nz"
        elif not any_add and not any_del:
            nz_delta = "preserve_nz"
        else:
            nz_delta = "mixed_nz"

    return shape_regime, palette_regime, nz_delta


@dataclass(frozen=True)
class HindsightEntry:
    """One nondegenerate hindsight execution trace (X -> Y_hat = p(X)) recorded from POOL05 extract_80."""

    source_hash: str
    round_idx: int
    control_family: str
    witness_kind: str
    op_head: str
    op_params: tuple[int | str, ...]
    hindsight_shape_regime: str
    hindsight_palette_regime: str
    monotone_nz_delta: str
    contract_shape_regime: str
    contract_palette_regime: str
    exact_solved: bool
    ops_at_discovery: int
    expr: SkillNode
    x_batch: BatchState
    y_hat: BatchState


@dataclass(frozen=True)
class InducedTactic:
    """Typed, guaranteed-terminating Tactic-IR object induced bottom-up from POOL05 traces."""

    tactic_id: str
    round_induced: int
    guard_shape_regime: str
    guard_palette_scope: str
    control_family: str
    witness_mode: str
    focus_op: str
    focus_params: tuple[int | str, ...]
    post_mode: str
    step_budget_ops: int
    tactic_mdl_bits: float
    source_trace_ids: tuple[str, ...]
    exact_support_count: int
    godel_mdl_balance: dict[str, Any]

    @property
    def semantic_key(self) -> tuple[str, str, str, str, str]:
        return (
            self.guard_shape_regime,
            self.guard_palette_scope,
            self.control_family,
            self.witness_mode,
            self.post_mode,
        )

    def matches_invariants(self, inv: Mapping[str, Any]) -> bool:
        """Evaluate public Guard(contract) without accessing private contract fields."""
        sr = str(inv.get("shape_regime", ""))
        pr = str(inv.get("palette_regime", ""))
        if self.guard_shape_regime == "any_shape":
            shape_ok = True
        elif self.guard_shape_regime == "any_shrink":
            shape_ok = bool(inv.get("any_shrink", False))
        else:
            shape_ok = sr == self.guard_shape_regime
        if not shape_ok:
            return False
        if self.guard_palette_scope == "any":
            return True
        return pr == self.guard_palette_scope

    def with_godel_balance(
        self,
        *,
        total_speedup_bits: float,
        net_godel_mdl_bits: float,
        val20_regressions: int,
        improved_task_count: int,
        mean_speedup_factor: float,
    ) -> "InducedTactic":
        return InducedTactic(
            tactic_id=self.tactic_id,
            round_induced=self.round_induced,
            guard_shape_regime=self.guard_shape_regime,
            guard_palette_scope=self.guard_palette_scope,
            control_family=self.control_family,
            witness_mode=self.witness_mode,
            focus_op=self.focus_op,
            focus_params=self.focus_params,
            post_mode=self.post_mode,
            step_budget_ops=self.step_budget_ops,
            tactic_mdl_bits=self.tactic_mdl_bits,
            source_trace_ids=self.source_trace_ids,
            exact_support_count=self.exact_support_count,
            godel_mdl_balance={
                "total_speedup_bits": round(float(total_speedup_bits), 4),
                "tactic_mdl_bits": round(float(self.tactic_mdl_bits), 4),
                "net_godel_mdl_bits": round(float(net_godel_mdl_bits), 4),
                "val20_regressions": int(val20_regressions),
                "improved_task_count": int(improved_task_count),
                "mean_speedup_factor": round(float(mean_speedup_factor), 4),
            },
        )

    def to_artifact_dict(self) -> dict[str, Any]:
        """Serialize to JSON-compatible schema checked by validate_tactic_artifact_schema."""
        return {
            "tactic_id": self.tactic_id,
            "round_induced": self.round_induced,
            "guard": {
                "shape_regime": self.guard_shape_regime,
                "palette_scope": self.guard_palette_scope,
            },
            "subgoal": {
                "control_family": self.control_family,
                "witness_mode": self.witness_mode,
                "focus_op": self.focus_op,
                "focus_params": list(self.focus_params),
                "post_mode": self.post_mode,
                "step_budget_ops": self.step_budget_ops,
            },
            "tactic_mdl_bits": round(float(self.tactic_mdl_bits), 4),
            "exact_support_count": self.exact_support_count,
            "source_trace_ids": list(self.source_trace_ids),
            "godel_mdl_balance": dict(self.godel_mdl_balance),
        }


def compute_tactic_mdl_bits(
    guard_shape_regime: str,
    guard_palette_scope: str,
    control_family: str,
    witness_mode: str,
    focus_op: str,
    focus_params: tuple[int | str, ...],
    post_mode: str,
) -> float:
    """Compute honest information-theoretic bit length MDL(h) > 0 of an InducedTactic."""
    bits = 0.0
    bits += math.log2(len(SHAPE_REGIME_DOMAIN))
    bits += 1.0 if guard_palette_scope == "any" else math.log2(len(PALETTE_SCOPE_DOMAIN))
    bits += math.log2(len(CONTROL_FAMILY_DOMAIN))
    bits += math.log2(len(WITNESS_MODE_DOMAIN))
    bits += 2.0 if not focus_op else 3.5 + 0.75 * len(focus_params)
    bits += math.log2(len(POST_MODE_DOMAIN))
    _ = (guard_shape_regime, control_family, witness_mode, post_mode)
    return round(bits, 4)


def _infer_witness_and_post_modes(entry: HindsightEntry) -> tuple[tuple[str, str], ...]:
    """Derive generic (witness_mode, post_mode) hypotheses purely from an observed HindsightEntry."""
    fam = entry.control_family
    wk = entry.witness_kind
    nz = entry.monotone_nz_delta
    c_pr = entry.contract_palette_regime
    c_sr = entry.contract_shape_regime

    modes: list[tuple[str, str]] = []
    if fam == "fixpoint_node":
        p_fix = "novel_recolor_overlay" if c_pr in ("add_palette", "replace_palette") else "overlay_x"
        modes.append(("bbox_projection", p_fix))
        modes.append(("color_carrier_ray", p_fix))
        modes.append(("ortho_ray", p_fix))
    elif fam == "carrier_map_node":
        p_cm = "novel_recolor_overlay" if c_pr in ("add_palette", "replace_palette") else "overlay_x"
        modes.append(("color_layer_factor", p_cm))
        modes.append(("color_carrier_span", p_cm))
        modes.append(("carrier_recolor", "d4_recolor_close"))
    elif fam == "grow_step_masked":
        p_gr = "novel_recolor_overlay" if c_pr in ("add_palette", "replace_palette") else "overlay_x"
        modes.append(("grow_region_split", p_gr))
        modes.append(("grow_from_seed", p_gr))
        if c_sr in ("shrink_both", "shrink_r", "shrink_c"):
            modes.append(("grow_from_seed", "axis_compact_post"))
    elif fam == "peel_map_node":
        if c_sr in ("shrink_both", "shrink_r", "shrink_c"):
            modes.append(("component_peel_compact", "axis_compact_post"))
        else:
            p_pl = "novel_recolor_overlay" if c_pr in ("add_palette", "replace_palette") else "d4_recolor_close"
            modes.append(("component_peel", p_pl))
    elif fam == "overlay_cover":
        if c_sr in ("shrink_both", "shrink_r", "shrink_c"):
            modes.append(("axis_slice_cover", "axis_compact_post"))
        else:
            modes.append(("residual_overlay", "overlay_x"))
    return tuple(modes)


class HindsightTraceBank:
    """Append-only hindsight trace repository populated exclusively from POOL05 extract_80."""

    def __init__(self) -> None:
        self._entries: list[HindsightEntry] = []
        self._dedup_keys: set[tuple[str, str, int]] = set()

    @property
    def entries(self) -> tuple[HindsightEntry, ...]:
        return tuple(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    def ingest_traces(
        self,
        *,
        source_hash: str,
        round_idx: int,
        x_batch: BatchState,
        records: Sequence[OETraceRecord],
    ) -> int:
        """Ingest nondegenerate OETraceRecord objects emitted on one POOL05 extract_80 contract."""
        added = 0
        for rec in records:
            dkey = (source_hash, rec.control_family, rec.expr._fast_id)
            if dkey in self._dedup_keys:
                continue
            self._dedup_keys.add(dkey)
            h_sr, h_pr, nz_d = classify_hindsight_pair_invariants(x_batch, rec.output_state)
            self._entries.append(
                HindsightEntry(
                    source_hash=source_hash,
                    round_idx=round_idx,
                    control_family=rec.control_family,
                    witness_kind=rec.witness_kind,
                    op_head=rec.op_head,
                    op_params=rec.op_params,
                    hindsight_shape_regime=h_sr,
                    hindsight_palette_regime=h_pr,
                    monotone_nz_delta=nz_d,
                    contract_shape_regime=rec.shape_regime,
                    contract_palette_regime=rec.palette_regime,
                    exact_solved=rec.exact_solved,
                    ops_at_discovery=rec.ops_at_discovery,
                    expr=rec.expr,
                    x_batch=x_batch,
                    y_hat=rec.output_state,
                )
            )
            added += 1
        return added

    def select_hindsight_verification_entries(
        self,
        *,
        families: Sequence[str] = ("fixpoint_node", "carrier_map_node", "peel_map_node", "grow_step_masked"),
        per_family: int = 3,
    ) -> list[HindsightEntry]:
        """Select diverse nondegenerate extract_80 hindsight traces (distinct source_hash per family)."""
        selected: list[HindsightEntry] = []
        for fam in families:
            fam_entries = [
                e
                for e in self._entries
                if e.control_family == fam and e.expr.node_count >= 3 and len(e.x_batch.grids) >= 2
            ]
            # Prefer traces with richer structure and higher discovery ops (non-trivial to invert)
            fam_entries.sort(
                key=lambda e: (
                    -int(e.exact_solved),
                    -e.ops_at_discovery,
                    -e.expr.node_count,
                    e.source_hash,
                    e.expr._fast_id,
                )
            )
            used_sources: set[str] = set()
            cnt = 0
            for e in fam_entries:
                if e.source_hash in used_sources:
                    continue
                used_sources.add(e.source_hash)
                selected.append(e)
                cnt += 1
                if cnt >= per_family:
                    break
        return selected

    def family_source_counts(self) -> dict[str, int]:
        by_fam: dict[str, set[str]] = defaultdict(set)
        for e in self._entries:
            by_fam[e.control_family].add(e.source_hash)
        return {fam: len(ids) for fam, ids in sorted(by_fam.items())}


def induce_candidate_tactics(
    bank: HindsightTraceBank,
    *,
    round_idx: int,
    existing_tactic_ids: set[str] | None = None,
    existing_semantic_keys: set[tuple[str, str, str, str, str]] | None = None,
    min_trace_support: int = 3,
    max_candidates: int = 24,
) -> list[InducedTactic]:
    """Induce candidate terminating Tactic-IR plans purely bottom-up from HindsightTraceBank.

    Each candidate requires >= min_trace_support (default 3) distinct POOL05 extract_80
    provenance hashes and receives an explicit positive MDL bit length.
    """
    skip_ids = existing_tactic_ids if existing_tactic_ids is not None else set()
    skip_sem = existing_semantic_keys if existing_semantic_keys is not None else set()

    # Group trace provenance IDs by (guard_shape, guard_palette, family, witness_mode, focus_op, post_mode)
    bucket_sources: dict[tuple[str, str, str, str, str, str], set[str]] = defaultdict(set)
    bucket_exact: dict[tuple[str, str, str, str, str, str], set[str]] = defaultdict(set)
    bucket_params: dict[tuple[str, str, str, str, str, str], dict[tuple[int | str, ...], int]] = defaultdict(
        lambda: defaultdict(int)
    )

    for entry in bank.entries:
        modes = _infer_witness_and_post_modes(entry)
        shape_guards: list[str] = [entry.contract_shape_regime]
        if entry.contract_shape_regime in ("shrink_both", "shrink_r", "shrink_c"):
            shape_guards.append("any_shrink")
        pal_guards: list[str] = [entry.contract_palette_regime, "any"]
        focus_op = entry.op_head if entry.op_head not in ("FIXPOINT", "CARRIER_MAP", "PEEL_MAP", "INPUT", "STATE") else ""

        for w_mode, p_mode in modes:
            for sg in shape_guards:
                for pg in pal_guards:
                    key = (sg, pg, entry.control_family, w_mode, focus_op, p_mode)
                    bucket_sources[key].add(entry.source_hash)
                    if entry.exact_solved:
                        bucket_exact[key].add(entry.source_hash)
                    bucket_params[key][entry.op_params] += 1

    # Also aggregate family-level broad candidates (focus_op="") so tactics generalize across ops
    for entry in bank.entries:
        modes = _infer_witness_and_post_modes(entry)
        shape_guards = [entry.contract_shape_regime]
        if entry.contract_shape_regime in ("shrink_both", "shrink_r", "shrink_c"):
            shape_guards.append("any_shrink")
        for w_mode, p_mode in modes:
            for sg in shape_guards:
                for pg in (entry.contract_palette_regime, "any"):
                    key = (sg, pg, entry.control_family, w_mode, "", p_mode)
                    bucket_sources[key].add(entry.source_hash)
                    if entry.exact_solved:
                        bucket_exact[key].add(entry.source_hash)

    candidates: list[tuple[tuple[int, int, float, str], InducedTactic]] = []
    seen_semantic: set[tuple[str, str, str, str, str]] = set()

    for key, src_set in bucket_sources.items():
        if len(src_set) < min_trace_support:
            continue
        sg, pg, fam, w_mode, focus_op, p_mode = key
        # Avoid redundant near-duplicate tactics for the same (sg, pg, fam, w_mode, p_mode)
        sem_key = (sg, pg, fam, w_mode, p_mode)
        if sem_key in skip_sem:
            continue
        if focus_op != "" and sem_key in seen_semantic:
            continue

        top_params: tuple[int | str, ...] = ()
        if focus_op and bucket_params[key]:
            top_params = max(bucket_params[key].items(), key=lambda kv: (kv[1], -len(kv[0])))[0]

        sig_str = f"{sg}|{pg}|{fam}|{w_mode}|{focus_op}|{top_params}|{p_mode}"
        short_h = hashlib.sha256(sig_str.encode("utf-8")).hexdigest()[:8]
        tid = f"T_R{round_idx}_{fam[:4]}_{w_mode[:8]}_{short_h}"
        if tid in skip_ids:
            continue

        mdl_bits = compute_tactic_mdl_bits(sg, pg, fam, w_mode, focus_op, top_params, p_mode)
        # Bounded subgoal budget per tactic (terminating and leaving ample budget for general OE search)
        if fam in ("peel_map_node", "grow_step_masked"):
            step_budget = 22_000
        elif fam == "carrier_map_node":
            step_budget = 18_000
        else:
            step_budget = 14_000

        tac = InducedTactic(
            tactic_id=tid,
            round_induced=round_idx,
            guard_shape_regime=sg,
            guard_palette_scope=pg,
            control_family=fam,
            witness_mode=w_mode,
            focus_op=focus_op,
            focus_params=top_params,
            post_mode=p_mode,
            step_budget_ops=step_budget,
            tactic_mdl_bits=mdl_bits,
            source_trace_ids=tuple(sorted(src_set)[:12]),
            exact_support_count=len(bucket_exact[key]),
            godel_mdl_balance={
                "total_speedup_bits": 0.0,
                "tactic_mdl_bits": mdl_bits,
                "net_godel_mdl_bits": -mdl_bits,
                "val20_regressions": 0,
                "improved_task_count": 0,
                "mean_speedup_factor": 1.0,
            },
        )
        # Prefer broad family-general tactics; interleave specific palette/shrink guards across rounds
        is_non_same_shape = 1 if sg in ("any_shrink", "shrink_both", "shrink_r", "shrink_c") else 0
        is_specific_pal = 1 if pg != "any" else 0
        priority = (
            1 if focus_op == "" else 0,
            len(bucket_exact[key]),
            is_non_same_shape if round_idx == 1 else is_specific_pal,
            len(src_set),
            -mdl_bits,
            tid,
        )
        candidates.append((priority, tac))
        if focus_op == "":
            seen_semantic.add(sem_key)

    # Sort descending, ensuring balanced diversity across control families & shape/palette regimes
    candidates.sort(key=lambda item: (-item[0][0], -item[0][1], -item[0][2], -item[0][3], -item[0][4], item[0][5]))

    selected: list[InducedTactic] = []
    per_family_cap = max(2, max_candidates // len(CONTROL_FAMILY_DOMAIN) + 1)
    fam_counts: dict[str, int] = defaultdict(int)
    seen_final: set[tuple[str, str, str, str, str]] = set()
    for _, tac in candidates:
        fkey = tac.semantic_key
        if fkey in seen_final or fkey in skip_sem:
            continue
        if fam_counts[tac.control_family] >= per_family_cap:
            continue
        seen_final.add(fkey)
        fam_counts[tac.control_family] += 1
        selected.append(tac)
        if len(selected) >= max_candidates:
            break
    return selected
