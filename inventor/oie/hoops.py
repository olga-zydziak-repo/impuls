"""H-OOPS 3-Round Phase I Loop (D_t -> H_{t+1} -> M_{t+1}) with Godel-MDL Gate & Rollback.

Strict compliance:
  - Pure stdlib within ALLOWED_STDLIB_ROOTS.
  - |H_0| == 0 and |M_0| == 0 in Python source; tactics and combinators are learned exclusively
    from POOL05_TRAIN_100 (extract_80 extraction / val_20 validation).
  - Automatic rollback on any val_20 regression, eval regression, insufficient provenance,
    or non-positive Godel-MDL balance.
  - Exact pipeline and budget parity across B_OE, A1_Model_RSI, A2_Harness_RSI, and Full_HOOPS.
"""

from __future__ import annotations

import math
import statistics
import time
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from inventor.oie.archive import CapabilityArchive, compute_delta_phi_niche
from inventor.oie.combinators import discover_higher_order_combinators
from inventor.oie.contract import BudgetCounter, GoalContract, SupervisedBatchContract
from inventor.oie.ir import HigherOrderCombinator, SkillNode
from inventor.oie.mdl_guard import CausalMDLGuard
from inventor.oie.oe_kernel import OEKernelOutcome, classify_contract_invariants, run_oe_kernel
from inventor.oie.rewrite import RewriteEngine, discover_algebraic_rewrite_rules
from inventor.oie.tactic_ir import HindsightTraceBank, InducedTactic, induce_candidate_tactics

PHASE2_MAX_OPS_REF: int = 200_000


@dataclass(frozen=True)
class GodelGateVerdict:
    """In-package Godel-MDL gate decision matching judges/judge_06_hoops.py::verify_godel_mdl_gate."""

    tactic_id: str
    promoted: bool
    rollback_executed: bool
    reason: str
    valid_trace_provenance_count: int
    val_regressed_hashes: tuple[str, ...]
    improved_count: int
    total_speedup_bits: float
    tactic_mdl_bits: float
    net_godel_mdl_bits: float
    mean_speedup_factor: float


def evaluate_godel_mdl_gate(
    *,
    tactic_id: str,
    tactic_mdl_bits: float,
    source_trace_ids: Sequence[str],
    allowed_pool05_ids: set[str],
    val_ops_before: Mapping[str, int | None],
    val_ops_after: Mapping[str, int | None],
    eval_ops_before: Mapping[str, int | None],
    eval_ops_after: Mapping[str, int | None],
    max_ops_fallback: int = PHASE2_MAX_OPS_REF,
    min_provenance_traces: int = 3,
    min_improved_count: int = 3,
) -> GodelGateVerdict:
    """Evaluate formal Godel-MDL promotion condition with automatic rollback on violation."""
    valid_traces = sorted({tid for tid in source_trace_ids if tid in allowed_pool05_ids})
    if tactic_mdl_bits <= 0.0:
        return GodelGateVerdict(
            tactic_id=tactic_id,
            promoted=False,
            rollback_executed=True,
            reason="rejected_nonpositive_mdl_bits",
            valid_trace_provenance_count=len(valid_traces),
            val_regressed_hashes=(),
            improved_count=0,
            total_speedup_bits=0.0,
            tactic_mdl_bits=round(tactic_mdl_bits, 4),
            net_godel_mdl_bits=round(-tactic_mdl_bits, 4),
            mean_speedup_factor=1.0,
        )
    if len(valid_traces) < min_provenance_traces:
        return GodelGateVerdict(
            tactic_id=tactic_id,
            promoted=False,
            rollback_executed=True,
            reason="rejected_insufficient_trace_provenance",
            valid_trace_provenance_count=len(valid_traces),
            val_regressed_hashes=(),
            improved_count=0,
            total_speedup_bits=0.0,
            tactic_mdl_bits=round(tactic_mdl_bits, 4),
            net_godel_mdl_bits=round(-tactic_mdl_bits, 4),
            mean_speedup_factor=1.0,
        )

    regressed = sorted(
        k for k, b_ops in val_ops_before.items() if b_ops is not None and val_ops_after.get(k) is None
    )
    if regressed:
        return GodelGateVerdict(
            tactic_id=tactic_id,
            promoted=False,
            rollback_executed=True,
            reason="rejected_validation_regression",
            valid_trace_provenance_count=len(valid_traces),
            val_regressed_hashes=tuple(regressed),
            improved_count=0,
            total_speedup_bits=0.0,
            tactic_mdl_bits=round(tactic_mdl_bits, 4),
            net_godel_mdl_bits=round(-tactic_mdl_bits, 4),
            mean_speedup_factor=1.0,
        )

    total_bits = 0.0
    improved = 0
    speedup_ratios: list[float] = []
    for k in sorted(set(eval_ops_before.keys()) | set(eval_ops_after.keys())):
        b = eval_ops_before.get(k)
        a = eval_ops_after.get(k)
        if b is not None and a is None:
            return GodelGateVerdict(
                tactic_id=tactic_id,
                promoted=False,
                rollback_executed=True,
                reason="rejected_eval_regression",
                valid_trace_provenance_count=len(valid_traces),
                val_regressed_hashes=(k,),
                improved_count=improved,
                total_speedup_bits=round(total_bits, 4),
                tactic_mdl_bits=round(tactic_mdl_bits, 4),
                net_godel_mdl_bits=round(total_bits - tactic_mdl_bits, 4),
                mean_speedup_factor=round(statistics.mean(speedup_ratios), 4) if speedup_ratios else 1.0,
            )
        if a is None:
            continue
        eff_b = float(b) if b is not None else float(max_ops_fallback)
        eff_a = max(1.0, float(a))
        ratio = eff_b / eff_a
        if ratio > 1.0:
            improved += 1
            speedup_ratios.append(ratio)
        total_bits += math.log2(ratio)

    net_bits = total_bits - tactic_mdl_bits
    mean_sp = statistics.mean(speedup_ratios) if speedup_ratios else 1.0
    if improved < min_improved_count:
        return GodelGateVerdict(
            tactic_id=tactic_id,
            promoted=False,
            rollback_executed=True,
            reason="rejected_insufficient_improved_tasks",
            valid_trace_provenance_count=len(valid_traces),
            val_regressed_hashes=(),
            improved_count=improved,
            total_speedup_bits=round(total_bits, 4),
            tactic_mdl_bits=round(tactic_mdl_bits, 4),
            net_godel_mdl_bits=round(net_bits, 4),
            mean_speedup_factor=round(mean_sp, 4),
        )
    if net_bits <= 0.0:
        return GodelGateVerdict(
            tactic_id=tactic_id,
            promoted=False,
            rollback_executed=True,
            reason="rejected_negative_net_mdl_bits",
            valid_trace_provenance_count=len(valid_traces),
            val_regressed_hashes=(),
            improved_count=improved,
            total_speedup_bits=round(total_bits, 4),
            tactic_mdl_bits=round(tactic_mdl_bits, 4),
            net_godel_mdl_bits=round(net_bits, 4),
            mean_speedup_factor=round(mean_sp, 4),
        )
    return GodelGateVerdict(
        tactic_id=tactic_id,
        promoted=True,
        rollback_executed=False,
        reason="promoted",
        valid_trace_provenance_count=len(valid_traces),
        val_regressed_hashes=(),
        improved_count=improved,
        total_speedup_bits=round(total_bits, 4),
        tactic_mdl_bits=round(tactic_mdl_bits, 4),
        net_godel_mdl_bits=round(net_bits, 4),
        mean_speedup_factor=round(mean_sp, 4),
    )


@dataclass
class HoopsTrainedState:
    """Learned Phase I state (H_R, M_R, RewriteEngine) produced exclusively on POOL05_TRAIN_100."""

    variant: str
    seed: int
    rewrite_engine: RewriteEngine
    promoted_tactics: tuple[InducedTactic, ...]
    combinators: dict[str, HigherOrderCombinator]
    archive: CapabilityArchive
    trace_bank: HindsightTraceBank
    round_logs: tuple[dict[str, Any], ...]
    promotion_audit_records: tuple[dict[str, Any], ...]
    phase1_ops_used: int
    phase1_wall_sec: float
    extract80_solved: int
    val20_solved: int
    pool05_solved: int
    control_families_observed: tuple[str, ...]

    def solve_contract(
        self,
        contract: GoalContract,
        *,
        budget_limit: int = PHASE2_MAX_OPS_REF,
        soft_wall_sec: float = 2.40,
        guard: CausalMDLGuard | None = None,
    ) -> OEKernelOutcome:
        """Execute Phase II inference under the shared OE-Kernel with learned (H_R, M_R)."""
        self.rewrite_engine.clear_cache()
        return run_oe_kernel(
            contract,
            budget_limit=budget_limit,
            seed=self.seed,
            guard=guard if guard is not None else CausalMDLGuard(),
            enforce_mdl_guard=True,
            rewrite_engine=self.rewrite_engine,
            combinators=self.combinators if self.combinators else None,
            tactics=self.promoted_tactics if self.promoted_tactics else None,
            collect_traces=False,
            soft_wall_sec=soft_wall_sec,
            minimize_solutions=True,
        )


def train_hoops_phase1(
    *,
    variant: str,
    extract_items: Sequence[tuple[str, GoalContract]],
    val_items: Sequence[tuple[str, GoalContract]],
    seed: int,
    rounds: int = 3,
    phase1_task_budget: int = 55_000,
    phase1_soft_wall_sec: float = 0.50,
    max_candidates_per_round: int = 10,
    max_promoted_total: int = 6,
) -> HoopsTrainedState:
    """Train one of the 4 comparison-ladder variants strictly on POOL05 (extract_80 / val_20).

    Variants:
      - B_OE:           |H|=0, |M|=0 (pure OE-Kernel baseline)
      - A1_Model_RSI:   |H|=0, M_3   (3 rounds of C_HO anti-unification only)
      - A2_Harness_RSI: H_3,   |M|=0 (3 rounds of Tactic-IR under Godel-MDL gate only)
      - Full_HOOPS:     H_3,   M_3   (3 rounds of joint D_t -> H_{t+1} -> M_{t+1})
    """
    if variant not in ("B_OE", "A1_Model_RSI", "A2_Harness_RSI", "Full_HOOPS"):
        raise ValueError(f"Unsupported H-OOPS variant: {variant}")

    t_start = time.perf_counter()
    enable_harness = variant in ("A2_Harness_RSI", "Full_HOOPS")
    enable_model = variant in ("A1_Model_RSI", "Full_HOOPS")
    effective_rounds = 1 if variant == "B_OE" else max(1, int(rounds))

    guard = CausalMDLGuard()
    rw_budget = BudgetCounter(200_000)
    rewriter, _ = discover_algebraic_rewrite_rules(seed=seed, budget=rw_budget, num_probes=72)
    phase1_ops = rw_budget.ops

    allowed_pool05_ids = {h for h, _ in extract_items} | {h for h, _ in val_items}
    ext_invs = {h: classify_contract_invariants(c) for h, c in extract_items}
    val_invs = {h: classify_contract_invariants(c) for h, c in val_items}
    ext_index_map = {h: idx for idx, (h, _) in enumerate(extract_items)}

    trace_bank = HindsightTraceBank()
    archive = CapabilityArchive(guard=guard)
    promoted_tactics: list[InducedTactic] = []
    tried_tactic_ids: set[str] = set()
    tried_semantic_keys: set[tuple[str, str, str, str, str]] = set()
    combinators: dict[str, HigherOrderCombinator] = {}
    round_logs: list[dict[str, Any]] = []
    promotion_audit_records: list[dict[str, Any]] = []
    observed_fams: set[str] = set()

    # Accumulated solved & clean-partial programs from extract_80 for Model-RSI (C_HO)
    solved_progs_by_src: dict[str, SkillNode] = {}
    partial_progs_by_src: dict[str, list[SkillNode]] = {}

    val_ops_cur: dict[str, int | None] = {h: None for h, _ in val_items}
    ext_ops_cur: dict[str, int | None] = {h: None for h, _ in extract_items}
    hs_items: list[tuple[str, GoalContract]] = []
    hs_invs: dict[str, dict[str, Any]] = {}
    hs_ops_cur: dict[str, int | None] = {}
    promoted_per_family: dict[str, int] = {}

    for r_idx in range(1, effective_rounds + 1):
        r_t0 = time.perf_counter()
        # 1) Discovery pass on extract_80 + baseline snapshot on val_20 with current (H_{t-1}, M_{t-1})
        for idx, (src_h, contract) in enumerate(extract_items):
            rewriter.clear_cache()
            out = run_oe_kernel(
                contract,
                budget_limit=phase1_task_budget,
                seed=seed + 1000 + idx,
                guard=guard,
                enforce_mdl_guard=True,
                rewrite_engine=rewriter,
                combinators=combinators if combinators else None,
                tactics=promoted_tactics if promoted_tactics else None,
                collect_traces=True,
                soft_wall_sec=phase1_soft_wall_sec,
                minimize_solutions=True,
            )
            phase1_ops += out.ops_used
            observed_fams.update(out.control_families_observed)
            trace_bank.ingest_traces(
                source_hash=src_h,
                round_idx=r_idx,
                x_batch=contract.initial_batch(),
                records=out.traces,
            )
            if out.solved_contract:
                ext_ops_cur[src_h] = out.ops_used
                solved_progs_by_src[src_h] = out.best_expr
                archive.try_admit(
                    compute_delta_phi_niche(out.best_expr, contract, out.best_eval),
                    out.best_expr,
                    support_count=1,
                    mdl_gain_bits=0.0,
                )
            else:
                ext_ops_cur[src_h] = None
            if out.clean_partials:
                plist = partial_progs_by_src.setdefault(src_h, [])
                seen_k = {p.canonical_key for p in plist}
                for pe, pev in out.clean_partials[:4]:
                    if pe.canonical_key not in seen_k and pe.node_count >= 3:
                        plist.append(pe)
                        seen_k.add(pe.canonical_key)
                        archive.try_admit(
                            compute_delta_phi_niche(pe, contract, pev),
                            pe,
                            support_count=1,
                            mdl_gain_bits=0.0,
                        )

        for idx, (src_h, contract) in enumerate(val_items):
            rewriter.clear_cache()
            out = run_oe_kernel(
                contract,
                budget_limit=phase1_task_budget,
                seed=seed + 2000 + idx,
                guard=guard,
                enforce_mdl_guard=True,
                rewrite_engine=rewriter,
                combinators=combinators if combinators else None,
                tactics=promoted_tactics if promoted_tactics else None,
                collect_traces=False,
                soft_wall_sec=phase1_soft_wall_sec,
                minimize_solutions=True,
            )
            phase1_ops += out.ops_used
            val_ops_cur[src_h] = out.ops_used if out.solved_contract else None

        promoted_this_round: list[str] = []
        rollbacks_this_round: list[dict[str, Any]] = []

        # 2) Harness-RSI: induce candidate tactics from D_t and verify each under Godel-MDL gate
        #    Evaluation combines: (a) 0 regressions on all 20 real val_20 tasks,
        #    (b) 0 regressions + speedups on all 100 real POOL05 tasks, and
        #    (c) hindsight inversion verification on extract_80 traces (X -> Y_hat = p(X)).
        if enable_harness and len(promoted_tactics) < max_promoted_total:
            if not hs_items:
                hs_entries = trace_bank.select_hindsight_verification_entries(per_family=3)
                for h_idx, he in enumerate(hs_entries):
                    hk = f"hs:{he.control_family}:{he.source_hash[:12]}:{h_idx}"
                    hc = SupervisedBatchContract(he.x_batch.grids, he.y_hat.grids)
                    hs_items.append((hk, hc))
                    hs_invs[hk] = classify_contract_invariants(hc)
            for h_idx, (hk, hc) in enumerate(hs_items):
                rewriter.clear_cache()
                out_h = run_oe_kernel(
                    hc,
                    budget_limit=45_000,
                    seed=seed + 3000 + h_idx,
                    guard=guard,
                    enforce_mdl_guard=True,
                    rewrite_engine=rewriter,
                    combinators=combinators if combinators else None,
                    tactics=promoted_tactics if promoted_tactics else None,
                    collect_traces=False,
                    soft_wall_sec=0.22,
                    minimize_solutions=False,
                )
                phase1_ops += out_h.ops_used
                hs_ops_cur[hk] = out_h.ops_used if out_h.solved_contract else None

            candidates = induce_candidate_tactics(
                trace_bank,
                round_idx=r_idx,
                existing_tactic_ids=tried_tactic_ids,
                existing_semantic_keys=tried_semantic_keys,
                min_trace_support=3,
                max_candidates=max_candidates_per_round,
            )
            for cand in candidates:
                if len(promoted_tactics) >= max_promoted_total:
                    break
                if promoted_per_family.get(cand.control_family, 0) >= 2:
                    continue
                tried_tactic_ids.add(cand.tactic_id)
                tried_semantic_keys.add(cand.semantic_key)
                trial_tactics = list(promoted_tactics) + [cand]

                # Only re-evaluate contracts matching cand.matches_invariants(inv); others are bit-identical.
                # Previously solved tasks always receive full Phase I budget/wall for exact regression checks;
                # previously unsolved tasks probe the candidate tactic + immediate follow-up concisely.
                val_ops_after = dict(val_ops_cur)
                early_val_regressed = False
                for idx, (src_h, contract) in enumerate(val_items):
                    if not cand.matches_invariants(val_invs[src_h]):
                        continue
                    was_solved = val_ops_cur[src_h] is not None
                    t_bud = phase1_task_budget if was_solved else min(phase1_task_budget, cand.step_budget_ops + 8_000)
                    t_wall = phase1_soft_wall_sec if was_solved else min(phase1_soft_wall_sec, 0.14)
                    rewriter.clear_cache()
                    out_v = run_oe_kernel(
                        contract,
                        budget_limit=t_bud,
                        seed=seed + 2000 + idx,
                        guard=guard,
                        enforce_mdl_guard=True,
                        rewrite_engine=rewriter,
                        combinators=combinators if combinators else None,
                        tactics=trial_tactics,
                        collect_traces=False,
                        soft_wall_sec=t_wall,
                        minimize_solutions=True,
                    )
                    phase1_ops += out_v.ops_used
                    val_ops_after[src_h] = out_v.ops_used if out_v.solved_contract else None
                    if val_ops_cur[src_h] is not None and val_ops_after[src_h] is None:
                        early_val_regressed = True
                        break

                ext_ops_after = dict(ext_ops_cur)
                hs_ops_after = dict(hs_ops_cur)
                trial_solved_exprs: dict[str, SkillNode] = {}
                early_eval_regressed = False
                if not early_val_regressed:
                    for idx, (src_h, contract) in enumerate(extract_items):
                        if not cand.matches_invariants(ext_invs[src_h]):
                            continue
                        was_solved = ext_ops_cur[src_h] is not None
                        t_bud = phase1_task_budget if was_solved else min(phase1_task_budget, cand.step_budget_ops + 8_000)
                        t_wall = phase1_soft_wall_sec if was_solved else min(phase1_soft_wall_sec, 0.14)
                        rewriter.clear_cache()
                        out_e = run_oe_kernel(
                            contract,
                            budget_limit=t_bud,
                            seed=seed + 1000 + idx,
                            guard=guard,
                            enforce_mdl_guard=True,
                            rewrite_engine=rewriter,
                            combinators=combinators if combinators else None,
                            tactics=trial_tactics,
                            collect_traces=False,
                            soft_wall_sec=t_wall,
                            minimize_solutions=True,
                        )
                        phase1_ops += out_e.ops_used
                        if out_e.solved_contract:
                            ext_ops_after[src_h] = out_e.ops_used
                            trial_solved_exprs[src_h] = out_e.best_expr
                        else:
                            ext_ops_after[src_h] = None
                        if ext_ops_cur[src_h] is not None and ext_ops_after[src_h] is None:
                            early_eval_regressed = True
                            break

                if not early_val_regressed and not early_eval_regressed:
                    for h_idx, (hk, hc) in enumerate(hs_items):
                        if not cand.matches_invariants(hs_invs[hk]):
                            continue
                        rewriter.clear_cache()
                        out_h2 = run_oe_kernel(
                            hc,
                            budget_limit=45_000,
                            seed=seed + 3000 + h_idx,
                            guard=guard,
                            enforce_mdl_guard=True,
                            rewrite_engine=rewriter,
                            combinators=combinators if combinators else None,
                            tactics=trial_tactics,
                            collect_traces=False,
                            soft_wall_sec=0.22,
                            minimize_solutions=False,
                        )
                        phase1_ops += out_h2.ops_used
                        hs_ops_after[hk] = out_h2.ops_used if out_h2.solved_contract else None
                        if hs_ops_cur[hk] is not None and hs_ops_after[hk] is None:
                            break

                eval_before_all = {**ext_ops_cur, **val_ops_cur, **hs_ops_cur}
                eval_after_all = {**ext_ops_after, **val_ops_after, **hs_ops_after}
                verdict = evaluate_godel_mdl_gate(
                    tactic_id=cand.tactic_id,
                    tactic_mdl_bits=cand.tactic_mdl_bits,
                    source_trace_ids=cand.source_trace_ids,
                    allowed_pool05_ids=allowed_pool05_ids,
                    val_ops_before=val_ops_cur,
                    val_ops_after=val_ops_after,
                    eval_ops_before=eval_before_all,
                    eval_ops_after=eval_after_all,
                    max_ops_fallback=PHASE2_MAX_OPS_REF,
                    min_provenance_traces=3,
                    min_improved_count=3,
                )
                if verdict.promoted:
                    promoted_tac = cand.with_godel_balance(
                        total_speedup_bits=verdict.total_speedup_bits,
                        net_godel_mdl_bits=verdict.net_godel_mdl_bits,
                        val20_regressions=len(verdict.val_regressed_hashes),
                        improved_task_count=verdict.improved_count,
                        mean_speedup_factor=verdict.mean_speedup_factor,
                    )
                    promoted_tactics.append(promoted_tac)
                    promoted_per_family[promoted_tac.control_family] = (
                        promoted_per_family.get(promoted_tac.control_family, 0) + 1
                    )
                    promoted_this_round.append(promoted_tac.tactic_id)
                    promotion_audit_records.append(
                        {
                            "tactic_id": promoted_tac.tactic_id,
                            "tactic_mdl_bits": promoted_tac.tactic_mdl_bits,
                            "source_trace_ids": list(promoted_tac.source_trace_ids),
                            "val_ops_before": dict(val_ops_cur),
                            "val_ops_after": dict(val_ops_after),
                            "eval_ops_before": dict(eval_before_all),
                            "eval_ops_after": dict(eval_after_all),
                        }
                    )
                    val_ops_cur = val_ops_after
                    ext_ops_cur = ext_ops_after
                    hs_ops_cur = hs_ops_after
                    for sh, expr in trial_solved_exprs.items():
                        solved_progs_by_src[sh] = expr
                else:
                    rollbacks_this_round.append(
                        {
                            "tactic_id": cand.tactic_id,
                            "family": cand.control_family,
                            "witness_mode": cand.witness_mode,
                            "reason": verdict.reason,
                            "improved_count": verdict.improved_count,
                            "total_speedup_bits": verdict.total_speedup_bits,
                            "tactic_mdl_bits": verdict.tactic_mdl_bits,
                            "net_godel_mdl_bits": verdict.net_godel_mdl_bits,
                        }
                    )

        # 3) Model-RSI: anti-unify solved + clean-partial programs from extract_80 into C_HO (M_t)
        if enable_model:
            progs_for_comb: list[SkillNode] = []
            origins_for_comb: list[int] = []
            prio_progs: list[SkillNode] = []
            for sh in sorted(solved_progs_by_src):
                p = solved_progs_by_src[sh]
                progs_for_comb.append(p)
                origins_for_comb.append(ext_index_map[sh])
                prio_progs.append(p)
            for sh in sorted(partial_progs_by_src):
                orig = ext_index_map[sh]
                for pe in partial_progs_by_src[sh][:4]:
                    progs_for_comb.append(pe)
                    origins_for_comb.append(orig)
            if len(progs_for_comb) >= 2:
                found_combs = discover_higher_order_combinators(
                    progs_for_comb,
                    guard=guard,
                    max_combinators=10,
                    include_subtrees=True,
                    enforce_guard=True,
                    priority_programs=prio_progs,
                    task_origins=origins_for_comb,
                )
                combinators = {c.name: c for c in found_combs}
                for c in found_combs:
                    archive.try_admit(
                        (9, c.arity, c.support_count, int(round(c.mdl_gain_bits)), 2, min(4, c.template.node_count // 3)),
                        c.template,
                        support_count=c.support_count,
                        mdl_gain_bits=c.mdl_gain_bits,
                    )

        ext_solved_r = sum(1 for v in ext_ops_cur.values() if v is not None)
        val_solved_r = sum(1 for v in val_ops_cur.values() if v is not None)
        round_logs.append(
            {
                "round": r_idx,
                "extract80_solved": ext_solved_r,
                "val20_solved": val_solved_r,
                "pool05_solved": ext_solved_r + val_solved_r,
                "trace_bank_size": len(trace_bank),
                "promoted_tactics_this_round": promoted_this_round,
                "total_promoted_tactics": len(promoted_tactics),
                "rollbacks_count": len(rollbacks_this_round),
                "rollbacks_sample": rollbacks_this_round[:8],
                "combinators_count": len(combinators),
                "archive_size": archive.niche_count,
                "round_wall_sec": round(time.perf_counter() - r_t0, 3),
            }
        )

    ext_final = sum(1 for v in ext_ops_cur.values() if v is not None)
    val_final = sum(1 for v in val_ops_cur.values() if v is not None)
    return HoopsTrainedState(
        variant=variant,
        seed=seed,
        rewrite_engine=rewriter,
        promoted_tactics=tuple(promoted_tactics),
        combinators=dict(combinators),
        archive=archive,
        trace_bank=trace_bank,
        round_logs=tuple(round_logs),
        promotion_audit_records=tuple(promotion_audit_records),
        phase1_ops_used=phase1_ops,
        phase1_wall_sec=round(time.perf_counter() - t_start, 3),
        extract80_solved=ext_final,
        val20_solved=val_final,
        pool05_solved=ext_final + val_final,
        control_families_observed=tuple(sorted(observed_fams)),
    )
