"""Print reproducible execution environment metadata as JSON."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _run_git(args: list[str], cwd: Path) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        return proc.returncode, proc.stdout.rstrip("\r\n")
    except OSError:
        return 1, ""


def _get_cpu_model() -> str:
    system = platform.system()

    if system == "Windows":
        try:
            import winreg  # type: ignore[import-not-found]

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if isinstance(value, str) and value.strip():
                    return value.strip()
        except OSError:
            pass

    if system == "Linux":
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.is_file():
            try:
                for line in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.lower().startswith("model name"):
                        _, _, val = line.partition(":")
                        if val.strip():
                            return val.strip()
            except OSError:
                pass

    if system == "Darwin":
        try:
            proc = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except OSError:
            pass

    return platform.processor() or platform.machine() or "unknown"


def collect_env_info(repo_root: Path | None = None) -> dict[str, Any]:
    root = repo_root if repo_root is not None else Path(__file__).resolve().parent.parent

    commit_rc, commit_out = _run_git(["rev-parse", "HEAD"], root)
    git_commit: str | None = commit_out.strip() if commit_rc == 0 and commit_out.strip() else None

    origin_rc, origin_out = _run_git(["rev-parse", "--verify", "origin/main"], root)
    git_origin_main: str | None = origin_out.strip() if origin_rc == 0 and origin_out.strip() else None

    status_rc, status_out = _run_git(["status", "--porcelain"], root)
    dirty: bool | None = bool(status_out) if status_rc == 0 else None

    branch_rc, branch_out = _run_git(["status", "--short", "--branch"], root)
    git_branch_status: str | None = (
        branch_out.splitlines()[0] if branch_rc == 0 and branch_out else None
    )

    remote_rc, remote_out = _run_git(["remote", "-v"], root)
    git_remotes: list[str] = remote_out.splitlines() if remote_rc == 0 and remote_out else []

    return {
        "utc_timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "os": platform.platform(),
        "os_system": platform.system(),
        "os_release": platform.release(),
        "os_machine": platform.machine(),
        "cpu_model": _get_cpu_model(),
        "cpu_cores": os.cpu_count(),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "python_executable": sys.executable,
        "git_commit": git_commit,
        "git_origin_main": git_origin_main,
        "git_head_synced_with_origin_main": (
            git_commit is not None and git_origin_main is not None and git_commit == git_origin_main
        ),
        "git_branch_status": git_branch_status,
        "git_remotes": git_remotes,
        "dirty": dirty,
    }


def main() -> int:
    info = collect_env_info()
    print(json.dumps(info, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
