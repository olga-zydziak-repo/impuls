"""Export an external audit snapshot and clean repository archive into audit_out/."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from scripts.env_info import collect_env_info
except ImportError:
    from env_info import collect_env_info  # type: ignore[no-redef]

ARTIFACT_TRUNCATE_THRESHOLD_BYTES = 120_000
ARTIFACT_HEAD_LINES = 120
ARTIFACT_TAIL_LINES = 40
UNITTEST_TIMEOUT_SECONDS = 120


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


def _decode_utf8_text_if_valid(data: bytes) -> str | None:
    """Return decoded UTF-8 text iff data is non-empty, contains no NUL byte, and is valid UTF-8."""
    if not data or b"\x00" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _run_live_audit_verification(repo_root: Path) -> list[str]:
    """Run full unittest suite and frozen judges manifest check before emitting snapshot."""
    section: list[str] = []

    # 1) Live unittest execution
    cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=UNITTEST_TIMEOUT_SECONDS,
            check=False,
        )
        section.append(f"unittest_command: {' '.join(cmd)}")
        section.append(f"unittest_returncode: {proc.returncode}")
        section.append(f"unittest_status: {'PASS' if proc.returncode == 0 else 'FAIL'}")
        combined = "\n".join(
            part.rstrip("\r\n") for part in (proc.stdout, proc.stderr) if part.strip()
        )
        if combined:
            section.append("--- unittest output ---")
            section.append(combined)
    except subprocess.TimeoutExpired:
        section.append(f"unittest_command: {' '.join(cmd)}")
        section.append("unittest_returncode: TIMEOUT")
        section.append(f"unittest_status: FAIL (timeout > {UNITTEST_TIMEOUT_SECONDS}s)")

    section.append("")

    # 2) Frozen judges SHA-256 manifest verification
    manifest_path = repo_root / "judges" / "FROZEN_MANIFEST.json"
    if not manifest_path.is_file():
        section.append("judges_manifest: NOT_PRESENT (judges/FROZEN_MANIFEST.json not found)")
    else:
        try:
            from judges.integrity import verify_frozen_judges

            ok, errors = verify_frozen_judges(repo_root)
            section.append("judges_manifest: PRESENT (judges/FROZEN_MANIFEST.json)")
            section.append(f"judges_manifest_status: {'PASS' if ok else 'FAIL'}")
            if errors:
                section.append("judges_manifest_errors:")
                for err in errors:
                    section.append(f"  - {err}")
            else:
                section.append("judges_manifest_errors: none")
        except Exception as exc:  # pragma: no cover - defensive audit capture
            section.append("judges_manifest: PRESENT (judges/FROZEN_MANIFEST.json)")
            section.append(f"judges_manifest_status: ERROR ({type(exc).__name__}: {exc})")

    return section


def build_audit_export(repo_root: Path | None = None) -> tuple[Path, Path]:
    root = repo_root if repo_root is not None else REPO_ROOT
    audit_dir = root / "audit_out"
    audit_dir.mkdir(parents=True, exist_ok=True)

    snapshot_path = audit_dir / "AUDIT_SNAPSHOT.txt"
    zip_path = audit_dir / "impuls_repo.zip"

    env_info = collect_env_info(root)
    remote_rc, remote_out, remote_err = _run_git_text(["remote", "-v"], root)
    origin_rc, origin_out, _ = _run_git_text(["rev-parse", "--verify", "origin/main"], root)
    status_rc, status_out, status_err = _run_git_text(["status", "--short", "--branch"], root)
    porcelain_rc, porcelain_out, porcelain_err = _run_git_text(
        ["status", "--porcelain=v1", "-uall"], root
    )
    log_rc, log_out, log_err = _run_git_text(["log", "-n", "5", "--stat"], root)
    log_full_rc, log_full_out, log_full_err = _run_git_text(
        ["log", "--oneline", "--decorate"], root
    )
    live_verification_lines = _run_live_audit_verification(root)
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
    lines.append("=== UNTRACKED / DIRTY CHECK (git status --porcelain=v1 -uall) ===")
    if porcelain_rc != 0:
        lines.append(f"(git status --porcelain failed: {porcelain_err})")
    elif porcelain_out:
        lines.append(porcelain_out)
    else:
        lines.append("(clean — no modified or untracked files)")
    lines.append("")
    lines.append("=== GIT LOG FULL (--oneline --decorate) ===")
    if log_full_rc != 0:
        lines.append(f"(git log --oneline unavailable: {log_full_err})")
    elif log_full_out:
        lines.append(log_full_out)
    else:
        lines.append("(no commits)")
    lines.append("")
    lines.append("=== GIT LOG (-n 5 --stat) ===")
    if log_rc != 0:
        lines.append(f"(git log unavailable: {log_err})")
    elif log_out:
        lines.append(log_out)
    else:
        lines.append("(no commits)")
    lines.append("")
    lines.append("=== LIVE AUDIT VERIFICATION (UNITTEST + JUDGES MANIFEST) ===")
    lines.extend(live_verification_lines)
    lines.append("")
    lines.append("=== TRACKED FILES (SHA-256, SIZE BYTES, PATH) ===")
    total_bytes = 0
    for rel_path, size_bytes, digest, _ in file_records:
        total_bytes += size_bytes
        lines.append(f"{digest}  {size_bytes:>10d}  {rel_path}")
    for rel_path in missing_files:
        lines.append(f"{'MISSING':<64}  {'-':>10}  {rel_path}")
    lines.append(
        f"TOTAL_TRACKED_FILES: {len(file_records)} (missing: {len(missing_files)}), "
        f"TOTAL_BYTES: {total_bytes}"
    )
    lines.append("")
    lines.append("=== TRACKED UTF-8 TEXT FILE CONTENTS ===")

    for rel_path, size_bytes, digest, data in file_records:
        text = _decode_utf8_text_if_valid(data)
        if text is None:
            continue

        posix_rel = Path(rel_path).as_posix()
        lines.append("")
        lines.append(f"=== FILE: {posix_rel} ===")

        if posix_rel.startswith("artifacts/") and size_bytes > ARTIFACT_TRUNCATE_THRESHOLD_BYTES:
            all_lines = text.splitlines()
            lines.append(
                f"[LARGE ARTIFACT PREVIEW: size={size_bytes} bytes, sha256={digest}, "
                f"total_lines={len(all_lines)} — showing first {ARTIFACT_HEAD_LINES} and "
                f"last {ARTIFACT_TAIL_LINES} lines; full file included in impuls_repo.zip]"
            )
            if len(all_lines) <= ARTIFACT_HEAD_LINES + ARTIFACT_TAIL_LINES:
                lines.extend(all_lines)
            else:
                lines.extend(all_lines[:ARTIFACT_HEAD_LINES])
                omitted = len(all_lines) - ARTIFACT_HEAD_LINES - ARTIFACT_TAIL_LINES
                lines.append(f"... [{omitted} lines omitted from AUDIT_SNAPSHOT.txt] ...")
                lines.extend(all_lines[-ARTIFACT_TAIL_LINES:])
        else:
            if text.endswith("\n"):
                lines.append(text[:-1])
            else:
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
