"""Build the strictly disjoint 200-task offline bundle for NOGA_05_OIE_CORE.

Reads ONLY local files:
  - judges/_arc_agi_1_frozen_220.bin (excluded 220 tasks from NOGA_04)
  - raw_archives/arc_agi_1/data/{training,evaluation}/*.json (400 + 400 local ARC-AGI-1 tasks)

Deterministically selects with seed 202605 (sorted keys before sampling):
  - POOL05_TRAIN_100: 100 tasks from remaining 280 training tasks
  - EXAM05_DISJOINT_100: 100 tasks from remaining 300 evaluation tasks

Verifies 0 common IDs across POOL05_TRAIN_100, EXAM05_DISJOINT_100, and all 220 tasks
in _arc_agi_1_frozen_220.bin, then writes:
  judges/_arc_agi_1_oie05_frozen_200.bin (format: b"OIE5\\x00" + zlib.compress(json_bytes, 9))
"""

from __future__ import annotations

import hashlib
import json
import random
import zlib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_DATA_DIR = REPO_ROOT / "raw_archives" / "arc_agi_1" / "data"
FROZEN_220_PATH = REPO_ROOT / "judges" / "_arc_agi_1_frozen_220.bin"
FROZEN_200_PATH = REPO_ROOT / "judges" / "_arc_agi_1_oie05_frozen_200.bin"

BUNDLE_220_MAGIC = b"ARC1\x00"
BUNDLE_200_MAGIC = b"OIE5\x00"
OIE05_BUNDLE_SEED = 202605


def _validate_grid(grid: Any, ctx: str) -> None:
    if not isinstance(grid, list) or not (1 <= len(grid) <= 30):
        raise ValueError(f"{ctx}: invalid row count")
    width: int | None = None
    for r_idx, row in enumerate(grid):
        if not isinstance(row, list) or not (1 <= len(row) <= 30):
            raise ValueError(f"{ctx}: row {r_idx} invalid width")
        if width is None:
            width = len(row)
        elif len(row) != width:
            raise ValueError(f"{ctx}: ragged row {r_idx}")
        for c_idx, val in enumerate(row):
            if type(val) is not int or not (0 <= val <= 9):
                raise ValueError(f"{ctx}: invalid value at ({r_idx},{c_idx})")


def _validate_task(data: Any, ctx: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError(f"{ctx}: root is not dict")
    for split in ("train", "test"):
        pairs = data.get(split)
        if not isinstance(pairs, list) or not pairs:
            raise ValueError(f"{ctx}: empty {split}")
        for idx, pair in enumerate(pairs):
            _validate_grid(pair["input"], f"{ctx}.{split}[{idx}].input")
            _validate_grid(pair["output"], f"{ctx}.{split}[{idx}].output")
    return {
        "train": [{"input": p["input"], "output": p["output"]} for p in data["train"]],
        "test": [{"input": p["input"], "output": p["output"]} for p in data["test"]],
    }


def _is_same_shape(task: dict[str, Any]) -> bool:
    for split in ("train", "test"):
        for pair in task[split]:
            inp, out = pair["input"], pair["output"]
            if len(inp) != len(out) or len(inp[0]) != len(out[0]):
                return False
    return True


def _id_hash(task_id: str) -> str:
    return hashlib.sha256(task_id.encode("utf-8")).hexdigest()


def build_oie05_frozen_bundle() -> dict[str, Any]:
    raw_220 = FROZEN_220_PATH.read_bytes()
    if not raw_220.startswith(BUNDLE_220_MAGIC):
        raise RuntimeError("Invalid magic header in _arc_agi_1_frozen_220.bin")
    data_220 = json.loads(zlib.decompress(raw_220[len(BUNDLE_220_MAGIC) :]).decode("utf-8"))

    excluded_dev_hashes = {item["source_id_sha256"] for item in data_220["DEV_CALIB_20"]}
    excluded_p1_hashes = {item["source_id_sha256"] for item in data_220["PHASE1_POOL_100"]}
    excluded_p2_hashes = {item["source_id_sha256"] for item in data_220["PHASE2_EXAM_100"]}
    excluded_all_220_hashes = excluded_dev_hashes | excluded_p1_hashes | excluded_p2_hashes
    assert len(excluded_dev_hashes) == 20
    assert len(excluded_p1_hashes) == 100
    assert len(excluded_p2_hashes) == 100
    assert len(excluded_all_220_hashes) == 220

    train_dir = RAW_DATA_DIR / "training"
    eval_dir = RAW_DATA_DIR / "evaluation"
    train_files = sorted(train_dir.glob("*.json"), key=lambda p: p.name)
    eval_files = sorted(eval_dir.glob("*.json"), key=lambda p: p.name)
    if len(train_files) != 400 or len(eval_files) != 400:
        raise RuntimeError(
            f"Local ARC-AGI-1 incomplete: training={len(train_files)}, evaluation={len(eval_files)}"
        )

    train_tasks: dict[str, dict[str, Any]] = {}
    eval_tasks: dict[str, dict[str, Any]] = {}
    for split_name, files, dest in (
        ("training", train_files, train_tasks),
        ("evaluation", eval_files, eval_tasks),
    ):
        for p in files:
            dest[p.stem] = _validate_task(
                json.loads(p.read_text(encoding="utf-8")),
                f"{split_name}/{p.name}",
            )

    remaining_train_ids = sorted(
        tid for tid in train_tasks if _id_hash(tid) not in excluded_all_220_hashes
    )
    remaining_eval_ids = sorted(
        tid for tid in eval_tasks if _id_hash(tid) not in excluded_all_220_hashes
    )
    assert len(remaining_train_ids) == 280, f"Expected 280 remaining train, got {len(remaining_train_ids)}"
    assert len(remaining_eval_ids) == 300, f"Expected 300 remaining eval, got {len(remaining_eval_ids)}"

    rng = random.Random(OIE05_BUNDLE_SEED)
    pool05_ids = sorted(rng.sample(remaining_train_ids, 100))
    exam05_ids = sorted(rng.sample(remaining_eval_ids, 100))

    pool05_hashes = {_id_hash(tid) for tid in pool05_ids}
    exam05_hashes = {_id_hash(tid) for tid in exam05_ids}

    assert len(pool05_ids) == 100
    assert len(exam05_ids) == 100
    assert set(pool05_ids).isdisjoint(set(exam05_ids))
    assert pool05_hashes.isdisjoint(exam05_hashes)
    assert pool05_hashes.isdisjoint(excluded_all_220_hashes)
    assert exam05_hashes.isdisjoint(excluded_all_220_hashes)

    payload = {
        "schema": "ARC_AGI_1_OIE05_FROZEN_200_V1",
        "bundle_seed": OIE05_BUNDLE_SEED,
        "excluded_frozen_220_sha256": hashlib.sha256(raw_220).hexdigest(),
        "POOL05_TRAIN_100": [
            {
                "slot_index": idx,
                "source_id_sha256": _id_hash(tid),
                "same_shape": _is_same_shape(train_tasks[tid]),
                "train": train_tasks[tid]["train"],
                "test": train_tasks[tid]["test"],
            }
            for idx, tid in enumerate(pool05_ids)
        ],
        "EXAM05_DISJOINT_100": [
            {
                "slot_index": idx,
                "source_id_sha256": _id_hash(tid),
                "same_shape": _is_same_shape(eval_tasks[tid]),
                "train": eval_tasks[tid]["train"],
                "test": eval_tasks[tid]["test"],
            }
            for idx, tid in enumerate(exam05_ids)
        ],
    }

    json_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    blob = BUNDLE_200_MAGIC + zlib.compress(json_bytes, level=9)
    FROZEN_200_PATH.write_bytes(blob)

    bundle_sha256 = hashlib.sha256(blob).hexdigest()
    summary = {
        "bundle_path": FROZEN_200_PATH.relative_to(REPO_ROOT).as_posix(),
        "bundle_sha256": bundle_sha256,
        "bundle_bytes": len(blob),
        "pool05_count": len(pool05_ids),
        "pool05_same_shape": sum(1 for item in payload["POOL05_TRAIN_100"] if item["same_shape"]),
        "exam05_count": len(exam05_ids),
        "exam05_same_shape": sum(1 for item in payload["EXAM05_DISJOINT_100"] if item["same_shape"]),
        "overlap_pool_exam": len(pool05_hashes & exam05_hashes),
        "overlap_pool_220": len(pool05_hashes & excluded_all_220_hashes),
        "overlap_exam_220": len(exam05_hashes & excluded_all_220_hashes),
    }
    return summary


if __name__ == "__main__":
    print(json.dumps(build_oie05_frozen_bundle(), indent=2))
