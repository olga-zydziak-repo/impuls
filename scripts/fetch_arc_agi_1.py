"""Fetch, validate, and freeze the official fchollet/ARC-AGI-1 corpus (pure Python 3.12 stdlib).

1. Downloads official `fchollet/ARC-AGI` (`data/training/*.json` = 400, `data/evaluation/*.json` = 400)
   into git-ignored `raw_archives/arc_agi_1/`.
2. Validates all 800 tasks: 2D rectangular integer grids, dimensions in 1..30 x 1..30, values in 0..9,
   non-empty `train` and `test` splits.
3. Writes provenance and corpus statistics to `raw_archives/arc_agi_1/provenance_metadata.json`.
4. Deterministically selects (with `_JUDGE_SEED_BASE_04 = 20261227`, stratified by `same_shape` vs
   `shape_changing`):
   - `DEV_CALIB_20`: 20 tasks from `training`,
   - `PHASE1_POOL_100`: 100 tasks from `training` (disjoint from `DEV_CALIB_20`),
   - `PHASE2_EXAM_100`: 100 tasks from `evaluation`.
5. Freezes the 220 tasks into `judges/_arc_agi_1_frozen_220.bin` using format:
   `b"ARC1\\x00" + zlib.compress(json_bytes, level=9)`.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import urllib.request
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_ARC_DIR = REPO_ROOT / "raw_archives" / "arc_agi_1"
FROZEN_BUNDLE_PATH = REPO_ROOT / "judges" / "_arc_agi_1_frozen_220.bin"

ARC_AGI_ZIP_URLS: tuple[str, ...] = (
    "https://codeload.github.com/fchollet/ARC-AGI/zip/refs/heads/master",
    "https://github.com/fchollet/ARC-AGI/archive/refs/heads/master.zip",
)

_JUDGE_SEED_BASE_04 = 20261227
BUNDLE_MAGIC = b"ARC1\x00"


def _validate_grid(grid: Any, ctx: str) -> tuple[int, int]:
    if not isinstance(grid, list) or not (1 <= len(grid) <= 30):
        raise ValueError(f"{ctx}: invalid row count {len(grid) if isinstance(grid, list) else type(grid)}")
    h = len(grid)
    w: int | None = None
    for r_idx, row in enumerate(grid):
        if not isinstance(row, list) or not (1 <= len(row) <= 30):
            raise ValueError(f"{ctx}: row {r_idx} invalid width")
        if w is None:
            w = len(row)
        elif len(row) != w:
            raise ValueError(f"{ctx}: ragged grid at row {r_idx} ({len(row)} != {w})")
        for c_idx, val in enumerate(row):
            if type(val) is not int or not (0 <= val <= 9):
                raise ValueError(f"{ctx}: cell ({r_idx},{c_idx}) invalid value {val!r}")
    assert w is not None
    return h, w


def validate_arc_task(data: Any, ctx: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError(f"{ctx}: root is not a JSON object")
    for split_key in ("train", "test"):
        pairs = data.get(split_key)
        if not isinstance(pairs, list) or len(pairs) < 1:
            raise ValueError(f"{ctx}: missing or empty {split_key!r}")
        for idx, pair in enumerate(pairs):
            if not isinstance(pair, dict) or "input" not in pair or "output" not in pair:
                raise ValueError(f"{ctx}: {split_key}[{idx}] missing input/output")
            _validate_grid(pair["input"], f"{ctx}.{split_key}[{idx}].input")
            _validate_grid(pair["output"], f"{ctx}.{split_key}[{idx}].output")
    return {
        "train": [
            {"input": p["input"], "output": p["output"]}
            for p in data["train"]
        ],
        "test": [
            {"input": p["input"], "output": p["output"]}
            for p in data["test"]
        ],
    }


def is_same_shape_task(task: dict[str, Any]) -> bool:
    """Return True iff every train and test pair preserves exact (H, W) dimensions."""
    for split_key in ("train", "test"):
        for pair in task[split_key]:
            inp = pair["input"]
            out = pair["output"]
            if len(inp) != len(out) or len(inp[0]) != len(out[0]):
                return False
    return True


def download_arc_agi_1(target_dir: Path, force: bool = False) -> dict[str, Any]:
    train_dir = target_dir / "data" / "training"
    eval_dir = target_dir / "data" / "evaluation"

    if (
        not force
        and train_dir.is_dir()
        and eval_dir.is_dir()
        and len(list(train_dir.glob("*.json"))) == 400
        and len(list(eval_dir.glob("*.json"))) == 400
    ):
        zip_path = target_dir / "ARC-AGI-master.zip"
        zip_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest() if zip_path.is_file() else "cached_extracted"
        return {
            "downloaded": False,
            "source_url": ARC_AGI_ZIP_URLS[0],
            "archive_sha256": zip_sha,
        }

    target_dir.mkdir(parents=True, exist_ok=True)
    train_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)

    raw_zip: bytes | None = None
    used_url = ""
    last_err: Exception | None = None
    for url in ARC_AGI_ZIP_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "impuls-s0-fetcher/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw_zip = resp.read()
                used_url = url
                break
        except Exception as exc:
            last_err = exc

    if raw_zip is None:
        raise RuntimeError(f"Failed to download ARC-AGI archive: {last_err}")

    zip_path = target_dir / "ARC-AGI-master.zip"
    zip_path.write_bytes(raw_zip)
    archive_sha256 = hashlib.sha256(raw_zip).hexdigest()

    extracted_train = 0
    extracted_eval = 0
    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            parts = Path(member.filename).parts
            # Expect <root>/data/training/<id>.json or <root>/data/evaluation/<id>.json
            if len(parts) == 4 and parts[1] == "data" and parts[3].endswith(".json"):
                split_name = parts[2]
                fname = parts[3]
                if split_name == "training":
                    (train_dir / fname).write_bytes(zf.read(member))
                    extracted_train += 1
                elif split_name == "evaluation":
                    (eval_dir / fname).write_bytes(zf.read(member))
                    extracted_eval += 1

    if extracted_train != 400 or extracted_eval != 400:
        raise RuntimeError(
            f"Unexpected file counts in archive: training={extracted_train}, evaluation={extracted_eval}"
        )

    return {
        "downloaded": True,
        "source_url": used_url,
        "archive_sha256": archive_sha256,
    }


def load_and_validate_corpus(target_dir: Path) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, Any]]:
    train_dir = target_dir / "data" / "training"
    eval_dir = target_dir / "data" / "evaluation"

    train_files = sorted(train_dir.glob("*.json"), key=lambda p: p.name)
    eval_files = sorted(eval_dir.glob("*.json"), key=lambda p: p.name)
    if len(train_files) != 400 or len(eval_files) != 400:
        raise RuntimeError(
            f"Expected 400 training and 400 evaluation JSON files, found {len(train_files)} and {len(eval_files)}"
        )

    agg_hasher = hashlib.sha256()
    train_tasks: dict[str, dict[str, Any]] = {}
    eval_tasks: dict[str, dict[str, Any]] = {}

    grid_heights: list[int] = []
    grid_widths: list[int] = []
    train_pair_counts: list[int] = []
    test_pair_counts: list[int] = []

    for split_label, files, dest in (
        ("training", train_files, train_tasks),
        ("evaluation", eval_files, eval_tasks),
    ):
        for path in files:
            raw_bytes = path.read_bytes()
            norm_bytes = raw_bytes.replace(b"\r\n", b"\n")
            file_sha = hashlib.sha256(norm_bytes).hexdigest()
            agg_hasher.update(f"{split_label}/{path.name}:{file_sha}\n".encode("utf-8"))

            parsed = json.loads(raw_bytes.decode("utf-8"))
            clean_task = validate_arc_task(parsed, f"{split_label}/{path.name}")
            task_id = path.stem
            dest[task_id] = clean_task

            train_pair_counts.append(len(clean_task["train"]))
            test_pair_counts.append(len(clean_task["test"]))
            for sp in ("train", "test"):
                for pair in clean_task[sp]:
                    for side in ("input", "output"):
                        g = pair[side]
                        grid_heights.append(len(g))
                        grid_widths.append(len(g[0]))

    train_same = sum(1 for t in train_tasks.values() if is_same_shape_task(t))
    eval_same = sum(1 for t in eval_tasks.values() if is_same_shape_task(t))

    stats = {
        "training_count": len(train_tasks),
        "evaluation_count": len(eval_tasks),
        "total_tasks": len(train_tasks) + len(eval_tasks),
        "aggregate_800_lf_sha256": agg_hasher.hexdigest(),
        "training_same_shape": train_same,
        "training_shape_changing": len(train_tasks) - train_same,
        "evaluation_same_shape": eval_same,
        "evaluation_shape_changing": len(eval_tasks) - eval_same,
        "min_grid_dim": [min(grid_heights), min(grid_widths)],
        "max_grid_dim": [max(grid_heights), max(grid_widths)],
        "mean_grid_height": round(sum(grid_heights) / len(grid_heights), 2),
        "mean_grid_width": round(sum(grid_widths) / len(grid_widths), 2),
        "min_train_pairs": min(train_pair_counts),
        "max_train_pairs": max(train_pair_counts),
        "mean_train_pairs": round(sum(train_pair_counts) / len(train_pair_counts), 2),
        "multi_test_pair_tasks": sum(1 for c in test_pair_counts if c > 1),
    }
    return train_tasks, eval_tasks, stats


def _stratified_counts(total_same: int, total_all: int, sample_n: int) -> tuple[int, int]:
    n_same = int(round(sample_n * (total_same / total_all)))
    n_diff = sample_n - n_same
    return n_same, n_diff


def select_stratified_subsets(
    train_tasks: dict[str, dict[str, Any]],
    eval_tasks: dict[str, dict[str, Any]],
    seed: int = _JUDGE_SEED_BASE_04,
) -> tuple[list[str], list[str], list[str]]:
    """Deterministically select DEV_CALIB_20, PHASE1_POOL_100, and PHASE2_EXAM_100
    preserving same_shape vs shape_changing proportions."""
    rng = random.Random(seed)

    train_same_ids = sorted(tid for tid, t in train_tasks.items() if is_same_shape_task(t))
    train_diff_ids = sorted(tid for tid, t in train_tasks.items() if not is_same_shape_task(t))
    rng.shuffle(train_same_ids)
    rng.shuffle(train_diff_ids)

    dev_same_n, dev_diff_n = _stratified_counts(len(train_same_ids), len(train_tasks), 20)
    p1_same_n, p1_diff_n = _stratified_counts(len(train_same_ids), len(train_tasks), 100)

    dev_ids = sorted(train_same_ids[:dev_same_n] + train_diff_ids[:dev_diff_n])
    p1_ids = sorted(
        train_same_ids[dev_same_n : dev_same_n + p1_same_n]
        + train_diff_ids[dev_diff_n : dev_diff_n + p1_diff_n]
    )

    eval_same_ids = sorted(tid for tid, t in eval_tasks.items() if is_same_shape_task(t))
    eval_diff_ids = sorted(tid for tid, t in eval_tasks.items() if not is_same_shape_task(t))
    rng.shuffle(eval_same_ids)
    rng.shuffle(eval_diff_ids)

    p2_same_n, p2_diff_n = _stratified_counts(len(eval_same_ids), len(eval_tasks), 100)
    p2_ids = sorted(eval_same_ids[:p2_same_n] + eval_diff_ids[:p2_diff_n])

    assert len(dev_ids) == 20
    assert len(p1_ids) == 100
    assert len(p2_ids) == 100
    assert set(dev_ids).isdisjoint(set(p1_ids))
    assert set(dev_ids).isdisjoint(set(p2_ids))
    assert set(p1_ids).isdisjoint(set(p2_ids))
    return dev_ids, p1_ids, p2_ids


def write_frozen_220_bundle(
    train_tasks: dict[str, dict[str, Any]],
    eval_tasks: dict[str, dict[str, Any]],
    dev_ids: list[str],
    p1_ids: list[str],
    p2_ids: list[str],
    corpus_stats: dict[str, Any],
    bundle_path: Path = FROZEN_BUNDLE_PATH,
) -> dict[str, Any]:
    payload = {
        "schema": "ARC_AGI_1_FROZEN_220_V1",
        "judge_seed_base_04": _JUDGE_SEED_BASE_04,
        "aggregate_800_lf_sha256": corpus_stats["aggregate_800_lf_sha256"],
        "DEV_CALIB_20": [
            {
                "slot_index": idx,
                "source_id_sha256": hashlib.sha256(tid.encode("utf-8")).hexdigest(),
                "same_shape": is_same_shape_task(train_tasks[tid]),
                "train": train_tasks[tid]["train"],
                "test": train_tasks[tid]["test"],
            }
            for idx, tid in enumerate(dev_ids)
        ],
        "PHASE1_POOL_100": [
            {
                "slot_index": idx,
                "source_id_sha256": hashlib.sha256(tid.encode("utf-8")).hexdigest(),
                "same_shape": is_same_shape_task(train_tasks[tid]),
                "train": train_tasks[tid]["train"],
                "test": train_tasks[tid]["test"],
            }
            for idx, tid in enumerate(p1_ids)
        ],
        "PHASE2_EXAM_100": [
            {
                "slot_index": idx,
                "source_id_sha256": hashlib.sha256(tid.encode("utf-8")).hexdigest(),
                "same_shape": is_same_shape_task(eval_tasks[tid]),
                "train": eval_tasks[tid]["train"],
                "test": eval_tasks[tid]["test"],
            }
            for idx, tid in enumerate(p2_ids)
        ],
    }

    json_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    compressed = zlib.compress(json_bytes, level=9)
    bundle_bytes = BUNDLE_MAGIC + compressed
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    bundle_path.write_bytes(bundle_bytes)
    bundle_sha256 = hashlib.sha256(bundle_bytes).hexdigest()

    return {
        "bundle_path": str(bundle_path.relative_to(REPO_ROOT).as_posix()),
        "bundle_bytes": len(bundle_bytes),
        "bundle_sha256": bundle_sha256,
        "uncompressed_json_bytes": len(json_bytes),
        "dev_same_shape": sum(1 for tid in dev_ids if is_same_shape_task(train_tasks[tid])),
        "dev_shape_changing": sum(1 for tid in dev_ids if not is_same_shape_task(train_tasks[tid])),
        "p1_same_shape": sum(1 for tid in p1_ids if is_same_shape_task(train_tasks[tid])),
        "p1_shape_changing": sum(1 for tid in p1_ids if not is_same_shape_task(train_tasks[tid])),
        "p2_same_shape": sum(1 for tid in p2_ids if is_same_shape_task(eval_tasks[tid])),
        "p2_shape_changing": sum(1 for tid in p2_ids if not is_same_shape_task(eval_tasks[tid])),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch and freeze ARC-AGI-1 220-task bundle.")
    parser.add_argument("--force-download", action="store_true", help="Redownload archive even if cached.")
    args = parser.parse_args()

    dl_meta = download_arc_agi_1(RAW_ARC_DIR, force=args.force_download)
    train_tasks, eval_tasks, corpus_stats = load_and_validate_corpus(RAW_ARC_DIR)
    dev_ids, p1_ids, p2_ids = select_stratified_subsets(train_tasks, eval_tasks, _JUDGE_SEED_BASE_04)
    bundle_meta = write_frozen_220_bundle(train_tasks, eval_tasks, dev_ids, p1_ids, p2_ids, corpus_stats)

    provenance = {
        "fetched_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source_repo": "https://github.com/fchollet/ARC-AGI",
        "download_info": dl_meta,
        "judge_seed_base_04": _JUDGE_SEED_BASE_04,
        "corpus_stats": corpus_stats,
        "frozen_bundle": bundle_meta,
        "subset_ids": {
            "DEV_CALIB_20": dev_ids,
            "PHASE1_POOL_100": p1_ids,
            "PHASE2_EXAM_100": p2_ids,
        },
    }
    meta_path = RAW_ARC_DIR / "provenance_metadata.json"
    meta_path.write_text(json.dumps(provenance, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    print(json.dumps({
        "corpus_stats": corpus_stats,
        "frozen_bundle": bundle_meta,
        "dev_calib_20_ids": dev_ids,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
