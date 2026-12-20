"""SHA-256 integrity manifest generator and verifier for the frozen judges/ zone."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_REL_PATH = Path("judges") / "FROZEN_MANIFEST.json"


def canonical_sha256(path: Path) -> str:
    """Compute SHA-256 over LF-normalized UTF-8 bytes so Windows CRLF checkouts verify identically."""
    raw = path.read_bytes()
    normalized = raw.replace(b"\r\n", b"\n")
    return hashlib.sha256(normalized).hexdigest()


def _judge_python_files(repo_root: Path) -> list[Path]:
    judges_dir = repo_root / "judges"
    return sorted(p for p in judges_dir.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts)


def build_frozen_manifest(repo_root: Path | None = None) -> dict[str, Any]:
    root = repo_root if repo_root is not None else REPO_ROOT
    files_map: dict[str, dict[str, Any]] = {}
    for path in _judge_python_files(root):
        rel = path.relative_to(root).as_posix()
        normalized = path.read_bytes().replace(b"\r\n", b"\n")
        files_map[rel] = {
            "sha256_lf": hashlib.sha256(normalized).hexdigest(),
            "size_lf_bytes": len(normalized),
        }
    return {
        "schema_version": 1,
        "contract": "docs/legs/PRE_01_HRA.md",
        "contract_version": "v1.0",
        "line_ending_normalization": "CRLF->LF",
        "frozen_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "files": files_map,
    }


def write_frozen_manifest(repo_root: Path | None = None) -> Path:
    root = repo_root if repo_root is not None else REPO_ROOT
    manifest = build_frozen_manifest(root)
    manifest_path = root / MANIFEST_REL_PATH
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest_path


def verify_frozen_judges(repo_root: Path | None = None) -> tuple[bool, list[str]]:
    """Verify every .py file in judges/ against judges/FROZEN_MANIFEST.json."""
    root = repo_root if repo_root is not None else REPO_ROOT
    manifest_path = root / MANIFEST_REL_PATH
    if not manifest_path.is_file():
        return False, [f"Missing manifest file: {MANIFEST_REL_PATH.as_posix()}"]

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, [f"Failed to parse {MANIFEST_REL_PATH.as_posix()}: {exc}"]

    expected_files = manifest.get("files")
    if not isinstance(expected_files, dict) or not expected_files:
        return False, ["Manifest contains no 'files' entries."]

    errors: list[str] = []
    actual_rel_paths = {p.relative_to(root).as_posix() for p in _judge_python_files(root)}
    expected_rel_paths = set(expected_files.keys())

    for extra in sorted(actual_rel_paths - expected_rel_paths):
        errors.append(f"Unexpected untracked judge file not in manifest: {extra}")
    for missing in sorted(expected_rel_paths - actual_rel_paths):
        errors.append(f"Missing frozen judge file listed in manifest: {missing}")

    for rel in sorted(expected_rel_paths & actual_rel_paths):
        entry = expected_files[rel]
        expected_hash = entry.get("sha256_lf") if isinstance(entry, dict) else str(entry)
        actual_hash = canonical_sha256(root / rel)
        if actual_hash != expected_hash:
            errors.append(
                f"SHA-256 mismatch for {rel}: expected {expected_hash}, actual {actual_hash}"
            )

    return len(errors) == 0, errors


def main() -> int:
    path = write_frozen_manifest()
    ok, errors = verify_frozen_judges()
    print(f"Wrote {path} (verified={ok}, errors={errors})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
