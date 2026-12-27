"""S0 positive/negative controls and 5-seed noise calibration for NOGA_04_ARC_CSD.

Belongs to the frozen `judges/` zone protected by `judges/FROZEN_MANIFEST.json`.
Executes:
  1. Positive control `OracleWitness04` (>= 8/8, actual 10/10 = 100.00% `exact_match@1` on `DEV_CALIB_20`),
  2. Negative control 1 `IdentityAndConstBgControl` on `PHASE2_EXAM_100` (0/100 `exact_match@1` and `pass@2`),
  3. Negative control 2 `OverfitMemorizerControl` (100% `train`, 0 `test`, `MDL > sum(outputs)`),
  4. 5-seed noise calibration `S0_RandomAstMutator` on `CONFIRMATORY_SEEDS_04 = (401..405)` across
     `PHASE2_EXAM_100` with `vm_evals_per_sec`, `SD_calibration_04`, and
     `pass_margin_vs_b0_pp = max(5.0, round(2.0 * SD_calibration_04, 2))`,
  5. Writes `artifacts/s0_noga04_calibration.json`.
"""

from __future__ import annotations

import json
import math
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from judges._oracle_witnesses_04 import (  # noqa: E402
    REQUIRED_WITNESS_CLASSES_04,
    WITNESS_CLASS_MAP_04,
    WITNESS_SLOT_IDS_04,
    build_all_witnesses_04,
)
from judges.noga04_arc_judge import (  # noqa: E402
    AXIS_REORIENT_MODES,
    CONFIRMATORY_SEEDS_04,
    COORD_FIELD_MODES,
    ELEM_MINMAX_OPS,
    GEN0_COMBINATORS,
    MAX_AST_NODES,
    REDUCE_STAT_MODES,
    RESAMPLE_AXIS_MODES,
    SHIFT1_DIRECTIONS,
    ArcBudgetedVM,
    ArcExpr,
    ArcGrid,
    ArcTaskHandle,
    Noga04ArcJudge,
    compute_outputs_mdl_baseline,
    compute_program_mdl,
    const_int,
    op_axis_reorient,
    op_coord_field,
    op_elem_minmax,
    op_eq,
    op_fiber_map,
    op_fixpoint,
    op_mask_logic,
    op_reduce_stat,
    op_resample_axis,
    op_shift1,
    op_slice_axis,
    op_where,
    var_fiber_mask,
    var_input,
    var_state,
)
from scripts.env_info import collect_env_info  # noqa: E402

S0_CALIB_VM_BUDGET_PER_TASK = 250


# ---------------------------------------------------------------------------
# OverfitMemorizerControl builder (hardcoded eq/where lookup table over train)
# ---------------------------------------------------------------------------


def _build_grid_literal_expr(grid: ArcGrid) -> ArcExpr:
    counts: dict[int, int] = {}
    for v in grid.cells:
        counts[v] = counts.get(v, 0) + 1
    bg = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]

    by_color: dict[int, list[int]] = {}
    for idx0, v in enumerate(grid.cells):
        if v != bg:
            by_color.setdefault(v, []).append(idx0 + 1)

    lin = op_coord_field(var_input(), "LINEAR_ID_PLUS_1")
    acc: ArcExpr = op_where(op_eq(var_input(), var_input()), bg, bg)
    for col, indices in sorted(by_color.items()):
        mask_expr = op_eq(lin, indices[0])
        for ix in indices[1:]:
            mask_expr = op_mask_logic("OR", mask_expr, op_eq(lin, ix))
        acc = op_where(mask_expr, col, acc)
    return acc


def build_overfit_memorizer_program(handle: ArcTaskHandle) -> ArcExpr:
    """Build a pure eq/where/coord_field lookup tree memorizing `handle.train_pairs` verbatim."""
    lin = op_coord_field(var_input(), "LINEAR_ID_PLUS_1")
    acc: ArcExpr = op_where(op_eq(var_input(), var_input()), 0, 0)
    all_ins = [inp for inp, _ in handle.train_pairs]

    for rev_offset, (inp, out) in enumerate(reversed(handle.train_pairs)):
        real_idx = len(handle.train_pairs) - 1 - rev_offset
        chosen_cells: list[tuple[int, int]] = []
        for c_i, val in enumerate(inp.cells):
            if all(
                (c_i >= len(other.cells) or other.cells[c_i] != val)
                for o_i, other in enumerate(all_ins)
                if o_i != real_idx
            ):
                chosen_cells.append((c_i + 1, val))
                if len(chosen_cells) == 2:
                    break
        if not chosen_cells:
            chosen_cells = [(1, inp.cells[0]), (len(inp.cells), inp.cells[-1])]

        cond: ArcExpr | None = None
        for idx1, val in chosen_cells:
            cell_eq = op_eq(op_reduce_stat(var_input(), op_eq(lin, idx1), "MAX_VAL"), val)
            cond = cell_eq if cond is None else op_mask_logic("AND", cond, cell_eq)
        assert cond is not None
        out_lit = _build_grid_literal_expr(out)
        acc = op_where(cond, out_lit, acc)

    return acc


# ---------------------------------------------------------------------------
# Positive & Negative Controls S0
# ---------------------------------------------------------------------------


def run_positive_and_negative_controls_04(judge: Noga04ArcJudge | None = None) -> dict[str, Any]:
    j = judge if judge is not None else Noga04ArcJudge()
    dev_map = {h.slot_id: h for h in j.get_dev_handles()}
    p2_handles = j.get_phase2_handles()

    # 1) Positive control: OracleWitness04 on DEV_CALIB_20
    witnesses = build_all_witnesses_04()
    witness_rows: dict[str, Any] = {}
    witness_passed = 0
    witness_train_passed = 0
    covered_ops: set[str] = set()
    covered_classes: set[str] = set()

    for sid in WITNESS_SLOT_IDS_04:
        prog = witnesses[sid]
        h = dev_map[sid]
        vm = j.make_budgeted_vm(h)
        tr_ok, tr_acc, _ = vm.evaluate_train(prog, early_stop=False)
        preds = [vm.eval_grid(prog, ti) for ti in h.test_inputs]
        verdict = j.submit(sid, preds, vm_calls_used=vm.vm_calls)
        mdl = compute_program_mdl(prog)
        out_base = compute_outputs_mdl_baseline([out for _, out in h.train_pairs])
        ops = sorted(prog.used_combinators(expand_macros=True))
        covered_ops.update(ops)
        if tr_ok:
            witness_train_passed += 1
        if tr_ok and verdict.exact_match_at_1 == 1:
            witness_passed += 1
            covered_classes.update(WITNESS_CLASS_MAP_04.get(sid, ()))
        witness_rows[sid] = {
            "train_passed": tr_ok,
            "train_cell_acc": round(tr_acc, 6),
            "exact_match_at_1": verdict.exact_match_at_1,
            "pass_at_2": verdict.pass_at_2,
            "test_cell_acc": verdict.cell_accuracy_at_1,
            "vm_calls_used": vm.vm_calls,
            "ast_nodes": int(mdl["ast_nodes"]),
            "expanded_ast_nodes": int(mdl["expanded_ast_nodes"]),
            "mdl_bits": mdl["mdl_bits"],
            "train_output_raw_bits": out_base["output_raw_bits"],
            "classes": list(WITNESS_CLASS_MAP_04.get(sid, ())),
            "used_combinators": ops,
        }

    # 2) Negative control 1: IdentityAndConstBgControl on PHASE2_EXAM_100
    prog_id = var_input()
    prog_bg = op_reduce_stat(var_input(), None, "MOST_FREQ")
    id_exact_1 = 0
    bg_exact_1 = 0
    combined_pass_2 = 0
    id_mean_accs: list[float] = []
    bg_mean_accs: list[float] = []

    for h in p2_handles:
        vm = j.make_budgeted_vm(h)
        preds_id = [vm.eval_grid(prog_id, ti) for ti in h.test_inputs]
        preds_bg = [vm.eval_grid(prog_bg, ti) for ti in h.test_inputs]
        v_id = j.submit(h.slot_id, preds_id, preds_bg, vm_calls_used=vm.vm_calls)
        v_bg = j.submit(h.slot_id, preds_bg, vm_calls_used=vm.vm_calls)
        id_exact_1 += v_id.exact_match_at_1
        bg_exact_1 += v_bg.exact_match_at_1
        combined_pass_2 += v_id.pass_at_2
        id_mean_accs.append(v_id.cell_accuracy_at_1)
        bg_mean_accs.append(v_bg.cell_accuracy_at_1)

    # 3) Negative control 2: OverfitMemorizerControl (DEV_04 + compact PHASE2_EXAM_100 task)
    memorizer_cases: dict[str, Any] = {}
    targets_for_mem: list[ArcTaskHandle] = [dev_map["DEV_04"]]
    for h in p2_handles:
        is_same_shape = all(inp.shape == out.shape for inp, out in h.train_pairs)
        total_out_cells = sum(out.height * out.width for _, out in h.train_pairs)
        if is_same_shape and len(h.train_pairs) <= 3 and total_out_cells <= 27:
            try:
                cand_mem = build_overfit_memorizer_program(h)
                if cand_mem.node_count <= MAX_AST_NODES:
                    targets_for_mem.append(h)
                    break
            except ValueError:
                continue

    for h in targets_for_mem:
        mem_prog = build_overfit_memorizer_program(h)
        vm = j.make_budgeted_vm(h)
        tr_ok, tr_acc, _ = vm.evaluate_train(mem_prog, early_stop=False)
        preds_test = [vm.eval_grid(mem_prog, ti) for ti in h.test_inputs]
        v_mem = j.submit(h.slot_id, preds_test, vm_calls_used=vm.vm_calls)
        p_mdl = compute_program_mdl(mem_prog)
        o_mdl = compute_outputs_mdl_baseline([out for _, out in h.train_pairs])
        memorizer_cases[h.slot_id] = {
            "train_passed": tr_ok,
            "train_cell_acc": round(tr_acc, 6),
            "test_exact_match_at_1": v_mem.exact_match_at_1,
            "ast_nodes": int(p_mdl["ast_nodes"]),
            "train_output_cells": int(o_mdl["output_cells"]),
            "program_mdl_bits": p_mdl["mdl_bits"],
            "train_output_raw_bits": o_mdl["output_raw_bits"],
            "mdl_exceeds_outputs": bool(
                p_mdl["mdl_bits"] > o_mdl["output_raw_bits"]
                and p_mdl["ast_nodes"] > o_mdl["output_cells"]
            ),
        }

    all_mem_train_ok = all(row["train_passed"] for row in memorizer_cases.values())
    all_mem_test_zero = all(row["test_exact_match_at_1"] == 0 for row in memorizer_cases.values())
    all_mem_mdl_higher = all(row["mdl_exceeds_outputs"] for row in memorizer_cases.values())

    return {
        "oracle_witness_04": {
            "total": len(WITNESS_SLOT_IDS_04),
            "train_passed": witness_train_passed,
            "exact_match_at_1_passed": witness_passed,
            "pass_rate_pp": round(100.0 * witness_passed / len(WITNESS_SLOT_IDS_04), 2),
            "required_classes": list(REQUIRED_WITNESS_CLASSES_04),
            "covered_classes": sorted(covered_classes),
            "all_4_classes_covered": set(REQUIRED_WITNESS_CLASSES_04).issubset(covered_classes),
            "all_12_combinators_exercised": covered_ops == set(GEN0_COMBINATORS),
            "exercised_combinators": sorted(covered_ops),
            "per_task": witness_rows,
        },
        "identity_and_const_bg_control": {
            "phase2_total": len(p2_handles),
            "identity_exact_match_at_1": id_exact_1,
            "const_bg_exact_match_at_1": bg_exact_1,
            "combined_pass_at_2": combined_pass_2,
            "identity_mean_cell_acc": round(statistics.mean(id_mean_accs), 4),
            "const_bg_mean_cell_acc": round(statistics.mean(bg_mean_accs), 4),
        },
        "overfit_memorizer_control": {
            "tested_slots": list(memorizer_cases.keys()),
            "all_train_passed": all_mem_train_ok,
            "all_test_zero": all_mem_test_zero,
            "all_mdl_exceeds_outputs": all_mem_mdl_higher,
            "cases": memorizer_cases,
        },
    }


# ---------------------------------------------------------------------------
# S0_RandomAstMutator (library-free Gen0 random AST / hill-climber noise probe)
# ---------------------------------------------------------------------------


def _sample_random_gen0_ast(
    rng: random.Random,
    palette: tuple[int, ...],
    depth: int = 0,
) -> ArcExpr:
    if depth >= 3 or (depth >= 1 and rng.random() < 0.35):
        if rng.random() < 0.72:
            return var_input()
        return const_int(rng.choice(palette))

    op_idx = rng.randint(0, 11)
    if op_idx == 0:
        a = _sample_random_gen0_ast(rng, palette, depth + 1)
        b = const_int(rng.choice(palette)) if rng.random() < 0.8 else _sample_random_gen0_ast(rng, palette, depth + 1)
        return op_eq(a, b)
    if op_idx == 1:
        m1 = op_eq(_sample_random_gen0_ast(rng, palette, depth + 1), rng.choice(palette))
        if rng.random() < 0.25:
            return op_mask_logic("NOT", m1)
        m2 = op_eq(_sample_random_gen0_ast(rng, palette, depth + 1), rng.choice(palette))
        return op_mask_logic(rng.choice(("AND", "OR", "XOR", "ANDNOT")), m1, m2)
    if op_idx == 2:
        base = _sample_random_gen0_ast(rng, palette, depth + 1)
        cond = op_eq(base, rng.choice(palette))
        return op_where(cond, rng.choice(palette), base)
    if op_idx == 3:
        return op_shift1(
            _sample_random_gen0_ast(rng, palette, depth + 1),
            rng.choice(SHIFT1_DIRECTIONS),
            rng.choice((0, rng.choice(palette))),
        )
    if op_idx == 4:
        return op_coord_field(
            _sample_random_gen0_ast(rng, palette, depth + 1),
            rng.choice(COORD_FIELD_MODES),
        )
    if op_idx == 5:
        return op_elem_minmax(
            rng.choice(ELEM_MINMAX_OPS),
            _sample_random_gen0_ast(rng, palette, depth + 1),
            _sample_random_gen0_ast(rng, palette, depth + 1),
        )
    if op_idx == 6:
        return op_axis_reorient(
            _sample_random_gen0_ast(rng, palette, depth + 1),
            rng.choice(AXIS_REORIENT_MODES),
        )
    if op_idx == 7:
        g = _sample_random_gen0_ast(rng, palette, depth + 1)
        m = op_mask_logic("NOT", op_eq(g, 0))
        return op_slice_axis(g, m, rng.randint(0, 1), rng.choice((True, False)))
    if op_idx == 8:
        g = _sample_random_gen0_ast(rng, palette, depth + 1)
        return op_resample_axis(
            g,
            rng.randint(0, 1),
            rng.randint(2, 3),
            rng.choice(RESAMPLE_AXIS_MODES),
        )
    if op_idx == 9:
        g = _sample_random_gen0_ast(rng, palette, depth + 1)
        return op_reduce_stat(g, None, rng.choice(REDUCE_STAT_MODES))
    if op_idx == 10:
        d = rng.choice(SHIFT1_DIRECTIONS)
        init = op_eq(var_input(), rng.choice(palette))
        step = op_mask_logic("OR", var_state(), op_shift1(var_state(), d, 0))
        return op_where(op_fixpoint(step, init), rng.choice(palette), var_input())
    # op_idx == 11: fiber_map over input colors
    body = op_where(var_fiber_mask(), rng.choice(palette), 0)
    return op_fiber_map(var_input(), var_input(), body, "OVERLAY_NONZERO")


def _mutate_gen0_ast(expr: ArcExpr, rng: random.Random, palette: tuple[int, ...]) -> ArcExpr:
    roll = rng.random()
    try:
        if roll < 0.30 and expr.node_count + 1 <= MAX_AST_NODES:
            return op_axis_reorient(expr, rng.choice(AXIS_REORIENT_MODES))
        if roll < 0.55 and expr.node_count + 1 <= MAX_AST_NODES:
            return op_shift1(expr, rng.choice(SHIFT1_DIRECTIONS), 0)
        if roll < 0.80 and (2 * expr.node_count + 4) <= MAX_AST_NODES:
            c_src = rng.choice(palette)
            c_dst = rng.choice(palette)
            return op_where(op_eq(expr, c_src), c_dst, expr)
    except ValueError:
        pass
    return _sample_random_gen0_ast(rng, palette, depth=0)


def run_s0_random_ast_mutator_on_task(
    handle: ArcTaskHandle,
    vm: ArcBudgetedVM,
    rng: random.Random,
    *,
    max_calls_cap: int | None = None,
) -> tuple[ArcExpr, ArcExpr, dict[str, Any]]:
    """Run library-free random Gen0 AST mutator strictly within `vm` budget."""
    palette_set: set[int] = {0}
    for inp, out in handle.train_pairs:
        palette_set.update(inp.cells)
        palette_set.update(out.cells)
    palette = tuple(sorted(c for c in palette_set if 0 <= c <= 9)) or (0, 1)

    n_train = len(handle.train_pairs)
    n_test = len(handle.test_inputs)
    reserve_for_test = 2 * n_test
    effective_cap = min(
        vm.max_vm_calls,
        max_calls_cap if max_calls_cap is not None else vm.max_vm_calls,
    )

    best_prog = var_input()
    second_prog = op_reduce_stat(var_input(), None, "MOST_FREQ")
    best_score = -1.0
    second_score = -1.0
    best_train_passed = False

    if vm.vm_calls + n_train + reserve_for_test <= effective_cap:
        ok0, acc0, _ = vm.evaluate_train(best_prog, early_stop=True)
        best_score = (1.0 if ok0 else 0.0) + acc0
        best_train_passed = ok0

    while vm.vm_calls + n_train + reserve_for_test <= effective_cap:
        if best_train_passed:
            break
        if rng.random() < 0.55:
            cand = _sample_random_gen0_ast(rng, palette, depth=0)
        else:
            cand = _mutate_gen0_ast(best_prog, rng, palette)
        if cand.node_count > MAX_AST_NODES:
            continue
        ok, acc, _ = vm.evaluate_train(cand, early_stop=True)
        if ok and n_train > 1:
            # Verify across all train pairs without early_stop leak
            if vm.vm_calls + n_train + reserve_for_test <= effective_cap:
                ok_full, acc_full, _ = vm.evaluate_train(cand, early_stop=False)
                ok, acc = ok_full, acc_full
            else:
                ok = False
        score = (1.0 if ok else 0.0) + acc
        if score > best_score:
            second_prog, second_score = best_prog, best_score
            best_prog, best_score = cand, score
            if ok:
                best_train_passed = True
        elif score > second_score and cand != best_prog:
            second_prog, second_score = cand, score

    return (
        best_prog,
        second_prog,
        {
            "train_solved": best_train_passed,
            "best_train_score": round(best_score, 6),
            "vm_calls_train": vm.vm_calls,
        },
    )


def run_full_s0_calibration_04(
    seeds: Sequence[int] = CONFIRMATORY_SEEDS_04,
    output_path: Path | None = None,
    *,
    task_vm_budget: int = S0_CALIB_VM_BUDGET_PER_TASK,
) -> dict[str, Any]:
    t_total_start = time.perf_counter()
    judge = Noga04ArcJudge()
    controls = run_positive_and_negative_controls_04(judge)

    p2_handles = judge.get_phase2_handles()
    per_seed: list[dict[str, Any]] = []
    exact1_rates_pp: list[float] = []
    pass2_rates_pp: list[float] = []
    train_rates_pp: list[float] = []
    overfit_gaps_pp: list[float] = []

    total_mutator_calls = 0
    t_mutator_start = time.perf_counter()

    for seed in seeds:
        t_seed = time.perf_counter()
        exact1_passed = 0
        pass2_passed = 0
        train_solved_cnt = 0
        seed_vm_calls = 0
        solved_slots: list[str] = []
        train_solved_slots: list[str] = []

        for h in p2_handles:
            task_rng = random.Random((seed * 1_000_003) ^ int(h.slot_id.split("_")[1]))
            vm = judge.make_budgeted_vm(h)
            best_p, second_p, meta = run_s0_random_ast_mutator_on_task(
                h,
                vm,
                task_rng,
                max_calls_cap=task_vm_budget,
            )
            att1 = [vm.eval_grid(best_p, ti) for ti in h.test_inputs]
            att2 = [vm.eval_grid(second_p, ti) for ti in h.test_inputs]
            verdict = judge.submit(h.slot_id, att1, att2, vm_calls_used=vm.vm_calls)

            seed_vm_calls += vm.vm_calls
            if meta["train_solved"]:
                train_solved_cnt += 1
                train_solved_slots.append(h.slot_id)
            if verdict.exact_match_at_1 == 1:
                exact1_passed += 1
                solved_slots.append(h.slot_id)
            if verdict.pass_at_2 == 1:
                pass2_passed += 1

        seed_dt = max(1e-9, time.perf_counter() - t_seed)
        total_mutator_calls += seed_vm_calls

        n_p2 = len(p2_handles)
        ex1_pp = round(100.0 * exact1_passed / n_p2, 2)
        p2_pp = round(100.0 * pass2_passed / n_p2, 2)
        tr_pp = round(100.0 * train_solved_cnt / n_p2, 2)
        gap_pp = round(tr_pp - ex1_pp, 2)

        exact1_rates_pp.append(ex1_pp)
        pass2_rates_pp.append(p2_pp)
        train_rates_pp.append(tr_pp)
        overfit_gaps_pp.append(gap_pp)

        per_seed.append(
            {
                "seed": int(seed),
                "phase2_total": n_p2,
                "exact_match_at_1_passed": exact1_passed,
                "exact_match_at_1_pp": ex1_pp,
                "pass_at_2_passed": pass2_passed,
                "pass_at_2_pp": p2_pp,
                "train_solved_count": train_solved_cnt,
                "train_solved_pp": tr_pp,
                "overfit_gap_pp": gap_pp,
                "solved_slots": solved_slots,
                "train_solved_slots": train_solved_slots,
                "vm_calls": seed_vm_calls,
                "elapsed_seconds": round(seed_dt, 3),
                "vm_evals_per_sec": round(seed_vm_calls / seed_dt, 1),
            }
        )

    mutator_dt = max(1e-9, time.perf_counter() - t_mutator_start)
    overall_evals_per_sec = round(total_mutator_calls / mutator_dt, 1)

    mean_ex1 = round(statistics.mean(exact1_rates_pp), 2)
    mean_p2 = round(statistics.mean(pass2_rates_pp), 2)
    mean_tr = round(statistics.mean(train_rates_pp), 2)
    mean_gap = round(statistics.mean(overfit_gaps_pp), 2)
    sd_cal_04 = round(statistics.stdev(exact1_rates_pp), 4) if len(exact1_rates_pp) > 1 else 0.0
    if math.isnan(sd_cal_04):
        sd_cal_04 = 0.0
    pass_margin_vs_b0_pp = max(5.0, round(2.0 * sd_cal_04, 2))

    artifact: dict[str, Any] = {
        "name": "Kalibracja S0 zamrożonego Sędziego NOGA_04_ARC_CSD (ARC-AGI-1)",
        "provenance": "ARTEFAKT_EKSPERYMENTU",
        "contract": "docs/legs/PRE_04_ARC.md",
        "contract_version": "v1.0",
        "seeds": [int(s) for s in seeds],
        "environment": collect_env_info(REPO_ROOT),
        "controls": controls,
        "noise_calibration": {
            "method": "S0_RandomAstMutator",
            "target_split": "PHASE2_EXAM_100",
            "s0_task_vm_budget": task_vm_budget,
            "phase2_full_task_vm_budget": 6000,
            "mean_exact_match_at_1_pp": mean_ex1,
            "mean_pass_at_2_pp": mean_p2,
            "mean_train_solved_pp": mean_tr,
            "mean_overfit_gap_pp": mean_gap,
            "sd_calibration_04_pp": sd_cal_04,
            "pass_margin_vs_b0_pp": pass_margin_vs_b0_pp,
            "formula": "max(5.0, round(2.0 * SD_calibration_04, 2))",
            "total_vm_calls": total_mutator_calls,
            "mutator_elapsed_seconds": round(mutator_dt, 3),
            "vm_evals_per_sec": overall_evals_per_sec,
            "total_elapsed_seconds": round(time.perf_counter() - t_total_start, 3),
            "per_seed": per_seed,
        },
    }

    out_file = (
        output_path
        if output_path is not None
        else REPO_ROOT / "artifacts" / "s0_noga04_calibration.json"
    )
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        json.dumps(artifact, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return artifact


def main() -> int:
    result = run_full_s0_calibration_04()
    ctrl = result["controls"]
    ow = ctrl["oracle_witness_04"]
    id_bg = ctrl["identity_and_const_bg_control"]
    mem = ctrl["overfit_memorizer_control"]
    nc = result["noise_calibration"]

    print(
        f"OracleWitness04: {ow['exact_match_at_1_passed']}/{ow['total']} ({ow['pass_rate_pp']:.2f}%), "
        f"all_4_classes={ow['all_4_classes_covered']}, all_12_ops={ow['all_12_combinators_exercised']}"
    )
    print(
        f"IdentityAndConstBg (PHASE2_EXAM_100): identity={id_bg['identity_exact_match_at_1']}/{id_bg['phase2_total']}, "
        f"const_bg={id_bg['const_bg_exact_match_at_1']}/{id_bg['phase2_total']}, "
        f"pass@2={id_bg['combined_pass_at_2']}/{id_bg['phase2_total']}"
    )
    print(
        f"OverfitMemorizer: slots={mem['tested_slots']}, train_ok={mem['all_train_passed']}, "
        f"test_zero={mem['all_test_zero']}, mdl_exceeds_outputs={mem['all_mdl_exceeds_outputs']}"
    )
    for row in nc["per_seed"]:
        print(
            f"  seed {row['seed']}: exact@1={row['exact_match_at_1_passed']}/{row['phase2_total']} "
            f"({row['exact_match_at_1_pp']:.2f}%), pass@2={row['pass_at_2_passed']}/{row['phase2_total']} "
            f"({row['pass_at_2_pp']:.2f}%), train={row['train_solved_count']}/{row['phase2_total']}, "
            f"calls={row['vm_calls']}, speed={row['vm_evals_per_sec']} evals/s, t={row['elapsed_seconds']}s"
        )
    print(
        f"Summary: mean_exact@1={nc['mean_exact_match_at_1_pp']:.2f}%, "
        f"SD_calibration_04={nc['sd_calibration_04_pp']:.4f} pp, "
        f"pass_margin_vs_b0_pp={nc['pass_margin_vs_b0_pp']:.2f} pp, "
        f"speed={nc['vm_evals_per_sec']} evals/s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
