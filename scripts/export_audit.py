"""Export an external audit snapshot and clean repository archive into audit_out/."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

try:
    from scripts.env_info import collect_env_info
except ImportError:
    from env_info import collect_env_info  # type: ignore[no-redef]

TEXT_SUFFIXES = frozenset({".py", ".md", ".toml", ".json", ".html", ".css", ".js"})
TEXT_FILENAMES = frozenset({".gitignore"})


def _run_git_text(args: list[str], cwd: Path) -> tuple[int, str, str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc.returncode, proc.stdout.rstrip("\r\n"), proc.stderr.rstrip("\r\n")


def _list_tracked_files(repo_root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=str(repo_root),
        capture_output=True,
        check=True,
    )
    raw_entries = proc.stdout.split(b"\x00")
    files = [entry.decode("utf-8") for entry in raw_entries if entry]
    return sorted(files)


def _is_audit_text_file(rel_path: str) -> bool:
    path = Path(rel_path)
    return path.suffix.lower() in TEXT_SUFFIXES or path.name in TEXT_FILENAMES


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_audit_export(repo_root: Path | None = None) -> tuple[Path, Path]:
    root = repo_root if repo_root is not None else Path(__file__).resolve().parent.parent
    audit_dir = root / "audit_out"
    audit_dir.mkdir(parents=True, exist_ok=True)

    snapshot_path = audit_dir / "AUDIT_SNAPSHOT.txt"
    zip_path = audit_dir / "impuls_repo.zip"

    env_info = collect_env_info(root)
    remote_rc, remote_out, remote_err = _run_git_text(["remote", "-v"], root)
    origin_rc, origin_out, _ = _run_git_text(["rev-parse", "--verify", "origin/main"], root)
    status_rc, status_out, status_err = _run_git_text(["status", "--short", "--branch"], root)
    log_rc, log_out, log_err = _run_git_text(["log", "-n", "5", "--stat"], root)
    tracked_files = _list_tracked_files(root)

    file_records: list[tuple[str, int, str, bytes]] = []
    missing_files: list[str] = []
    for rel_path in tracked_files:
        abs_path = root / rel_path
        if not abs_path.is_file():
            missing_files.append(rel_path)
            continue
        data = abs_path.read_bytes()
        file_records.append((rel_path, len(data), _sha256_bytes(data), data))

    lines: list[str] = []
    lines.append("=== AUDIT SNAPSHOT: impuls ===")
    lines.append("")
    lines.append("=== ENV INFO (scripts/env_info.py) ===")
    lines.append(json.dumps(env_info, indent=2, ensure_ascii=False))
    lines.append("")
    lines.append("=== GIT REMOTE (-v) ===")
    if remote_rc != 0:
        lines.append(f"(git remote failed: {remote_err})")
    elif remote_out:
        lines.append(remote_out)
    else:
        lines.append("(no remotes configured)")
    lines.append("")
    lines.append("=== GIT ORIGIN/MAIN (rev-parse origin/main) ===")
    if origin_rc == 0 and origin_out.strip():
        lines.append(origin_out.strip())
    else:
        lines.append("(origin/main not found)")
    lines.append("")
    lines.append("=== GIT STATUS (--short --branch) ===")
    if status_rc != 0:
        lines.append(f"(git status failed: {status_err})")
    elif status_out:
        lines.append(status_out)
    else:
        lines.append("(clean)")
    lines.append("")
    lines.append("=== GIT LOG (-n 5 --stat) ===")
    if log_rc != 0:
        lines.append(f"(git log unavailable: {log_err})")
    elif log_out:
        lines.append(log_out)
    else:
        lines.append("(no commits)")
    lines.append("")
    lines.append("=== TRACKED FILES (SHA-256, SIZE BYTES, PATH) ===")
    total_bytes = 0
    for rel_path, size_bytes, digest, _ in file_records:
        total_bytes += size_bytes
        lines.append(f"{digest}  {size_bytes:>10d}  {rel_path}")
    for rel_path in missing_files:
        lines.append(f"{'MISSING':<64}  {'-':>10}  {rel_path}")
    lines.append(f"TOTAL_TRACKED_FILES: {len(file_records)} (missing: {len(missing_files)}), TOTAL_BYTES: {total_bytes}")
    lines.append("")
    lines.append("=== TRACKED TEXT FILE CONTENTS ===")

    for rel_path, _, _, data in file_records:
        if not _is_audit_text_file(rel_path):
            continue
        lines.append("")
        lines.append(f"=== FILE: {rel_path} ===")
        text = data.decode("utf-8", errors="replace")
        if text.endswith("\n"):
            lines.append(text[:-1])
        elif text:
            lines.append(text)

    snapshot_text = "\n".join(lines) + "\n"
    snapshot_path.write_text(snapshot_text, encoding="utf-8", newline="\n")

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path, _, _, data in file_records:
            arcname = Path(rel_path).as_posix()
            zf.writestr(arcname, data)
        zf.write(snapshot_path, arcname="AUDIT_SNAPSHOT.txt")

    return snapshot_path, zip_path


def main() -> int:
    snapshot_path, zip_path = build_audit_export()
    summary = {
        "audit_snapshot": str(snapshot_path),
        "audit_snapshot_bytes": snapshot_path.stat().st_size,
        "repo_zip": str(zip_path),
        "repo_zip_bytes": zip_path.stat().st_size,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
