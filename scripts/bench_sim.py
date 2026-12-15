"""CPU throughput benchmark for Impuls R0 simulator (bitboard vs reference)."""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.env_info import collect_env_info  # noqa: E402
from sim.grid import (  # noqa: E402
    DEFAULT_STEPS,
    Circuit,
    PhysicsConfig,
    SimulationResult,
    simulate_bitboard,
    simulate_reference,
)
from sim.presets import build_rys1_zegar_pamiec  # noqa: E402

REPEATS = 5
SIMS_PER_REPEAT = 2000
WARMUP_SIMS = 50
STEPS = DEFAULT_STEPS
WORKLOAD_WORD12 = 0b101101001101  # 7 active bits circulating continuously in the 12-step loop


def _build_10x8_loop_circuit() -> Circuit:
    """Compact 10x8 benchmark circuit with an analogous 12-step memory loop."""
    circuit = Circuit(
        width=10,
        height=8,
        physics=PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal"),
        inputs={"A": (0, 4)},
        outputs={"B": (9, 4)},
    )
    circuit.add_path([(0, 4), (3, 4)])
    circuit.add_path([(3, 4), (3, 1), (6, 1), (6, 4), (3, 4)])
    circuit.add_path([(6, 4), (9, 4)])
    return circuit


def _make_workload_input(steps: int = STEPS) -> dict[str, list[int]]:
    seq = [0] * steps
    for bit_idx in range(12):
        seq[bit_idx] = (WORKLOAD_WORD12 >> bit_idx) & 1
    return {"A": seq}


def _bench_engine(
    engine_fn: Callable[..., SimulationResult],
    circuit: Circuit,
    inp: dict[str, list[int]],
    *,
    repeats: int,
    sims_per_repeat: int,
    warmup_sims: int,
    steps: int,
) -> dict[str, Any]:
    for _ in range(warmup_sims):
        engine_fn(circuit, inp, steps=steps, record_frames=False)

    repeat_seconds: list[float] = []
    repeat_sims_per_sec: list[float] = []

    for _ in range(repeats):
        t0 = time.perf_counter()
        for _ in range(sims_per_repeat):
            engine_fn(circuit, inp, steps=steps, record_frames=False)
        elapsed = time.perf_counter() - t0
        repeat_seconds.append(elapsed)
        repeat_sims_per_sec.append(sims_per_repeat / elapsed)

    med_sec = statistics.median(repeat_seconds)
    min_sec = min(repeat_seconds)
    max_sec = max(repeat_seconds)
    med_sps = statistics.median(repeat_sims_per_sec)
    min_sps = min(repeat_sims_per_sec)
    max_sps = max(repeat_sims_per_sec)

    return {
        "repeats": repeats,
        "sims_per_repeat": sims_per_repeat,
        "steps": steps,
        "repeat_seconds": [round(x, 6) for x in repeat_seconds],
        "repeat_sims_per_sec": [round(x, 2) for x in repeat_sims_per_sec],
        "median_seconds": round(med_sec, 6),
        "min_seconds": round(min_sec, 6),
        "max_seconds": round(max_sec, 6),
        "range_seconds": round(max_sec - min_sec, 6),
        "stdev_seconds": round(statistics.stdev(repeat_seconds), 6) if repeats > 1 else 0.0,
        "median_sims_per_sec": round(med_sps, 2),
        "min_sims_per_sec": round(min_sps, 2),
        "max_sims_per_sec": round(max_sps, 2),
        "range_sims_per_sec": round(max_sps - min_sps, 2),
        "median_us_per_sim": round((med_sec / sims_per_repeat) * 1_000_000.0, 2),
    }


def run_benchmark(output_path: Path | None = None) -> dict[str, Any]:
    out_file = (
        output_path if output_path is not None else REPO_ROOT / "artifacts" / "bench_r0_sim.json"
    )
    out_file.parent.mkdir(parents=True, exist_ok=True)

    inp = _make_workload_input(STEPS)
    boards: list[tuple[str, str, Circuit]] = [
        ("25x15_rys1_zegar_pamiec", "Plansza 25x15 (rys1_zegar_pamiec)", build_rys1_zegar_pamiec().circuit),
        ("10x8_loop12", "Plansza 10x8 (pętla 12-krokowa)", _build_10x8_loop_circuit()),
    ]

    benchmarks: dict[str, Any] = {}
    for key, label, circuit in boards:
        # Sanity check exact engine agreement before timing
        ref_check = simulate_reference(circuit, inp, steps=STEPS, record_frames=False)
        bb_check = simulate_bitboard(circuit, inp, steps=STEPS, record_frames=False)
        if ref_check.outputs != bb_check.outputs:
            raise RuntimeError(f"Engine output mismatch on {key}!")

        bb_stats = _bench_engine(
            simulate_bitboard,
            circuit,
            inp,
            repeats=REPEATS,
            sims_per_repeat=SIMS_PER_REPEAT,
            warmup_sims=WARMUP_SIMS,
            steps=STEPS,
        )
        ref_stats = _bench_engine(
            simulate_reference,
            circuit,
            inp,
            repeats=REPEATS,
            sims_per_repeat=SIMS_PER_REPEAT,
            warmup_sims=WARMUP_SIMS,
            steps=STEPS,
        )
        speedup = bb_stats["median_sims_per_sec"] / ref_stats["median_sims_per_sec"]
        benchmarks[key] = {
            "label": label,
            "width": circuit.width,
            "height": circuit.height,
            "edge_count": len(circuit.edges),
            "output_pulses_B": sum(bb_check.outputs["B"]),
            "simulate_bitboard": bb_stats,
            "simulate_reference": ref_stats,
            "speedup_bitboard_over_reference": round(speedup, 2),
        }

    artifact: dict[str, Any] = {
        "name": "Benchmark przepustowości CPU symulatora Impuls R0",
        "provenance": "ARTEFAKT_EKSPERYMENTU",
        "protocol": {
            "repeats": REPEATS,
            "sims_per_repeat": SIMS_PER_REPEAT,
            "warmup_sims": WARMUP_SIMS,
            "steps": STEPS,
            "record_frames": False,
            "workload_word12_hex": f"0x{WORKLOAD_WORD12:03X}",
            "workload_active_bits": bin(WORKLOAD_WORD12).count("1"),
        },
        "environment": collect_env_info(REPO_ROOT),
        "benchmarks": benchmarks,
    }

    out_file.write_text(
        json.dumps(artifact, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return artifact


def main() -> int:
    result = run_benchmark()
    print(f"Zapisano: {REPO_ROOT / 'artifacts' / 'bench_r0_sim.json'}")
    for key, entry in result["benchmarks"].items():
        bb = entry["simulate_bitboard"]
        ref = entry["simulate_reference"]
        print(
            f"[{key}] bitboard: median {bb['median_seconds']:.4f}s "
            f"(range {bb['range_seconds']:.4f}s, {bb['median_sims_per_sec']:.1f} sims/s, "
            f"{bb['median_us_per_sim']:.2f} us/sim) | "
            f"reference: median {ref['median_seconds']:.4f}s "
            f"(range {ref['range_seconds']:.4f}s, {ref['median_sims_per_sec']:.1f} sims/s, "
            f"{ref['median_us_per_sim']:.2f} us/sim) | "
            f"speedup: {entry['speedup_bitboard_over_reference']:.2f}x"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
