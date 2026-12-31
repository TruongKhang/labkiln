"""Safe Git branch isolation, commit-before-verify, diff capture, and reverting."""

from __future__ import annotations

import subprocess
from pathlib import Path


def _run_git(root: Path, args: list[str], check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=check,
    )


def is_git_repo(root: Path) -> bool:
    proc = _run_git(root, ["rev-parse", "--is-inside-work-tree"])
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def is_dirty(root: Path) -> bool:
    if not is_git_repo(root):
        return False
    status = _run_git(root, ["status", "--porcelain"])
    return status.returncode == 0 and bool(status.stdout.strip())


def current_sha(root: Path) -> str | None:
    if not is_git_repo(root):
        return None
    proc = _run_git(root, ["rev-parse", "--short", "HEAD"])
    return proc.stdout.strip() if proc.returncode == 0 else None


def current_branch(root: Path) -> str | None:
    if not is_git_repo(root):
        return None
    proc = _run_git(root, ["rev-parse", "--abbrev-ref", "HEAD"])
    return proc.stdout.strip() if proc.returncode == 0 else None


def ensure_hypothesis_branch(root: Path, branch_name: str, base_ref: str | None = None) -> bool:
    if not is_git_repo(root):
        return False
    exists = _run_git(root, ["show-ref", "--verify", f"refs/heads/{branch_name}"])
    if exists.returncode == 0:
        proc = _run_git(root, ["checkout", branch_name])
        return proc.returncode == 0
    cmd = ["checkout", "-b", branch_name]
    if base_ref:
        cmd.append(base_ref)
    proc = _run_git(root, cmd)
    return proc.returncode == 0


def commit_all(root: Path, message: str) -> str | None:
    if not is_git_repo(root):
        return None
    if not is_dirty(root):
        return current_sha(root)
    _run_git(root, ["add", "-A"])
    commit = _run_git(root, ["commit", "-m", message])
    if commit.returncode != 0:
        return None
    return current_sha(root)


def commit_before_verify(root: Path, hyp_id: str, note: str = "candidate change") -> str | None:
    """Commit atomic candidate changes before executing verification on a hypothesis branch."""
    if not is_git_repo(root):
        return None
    if not is_dirty(root):
        return current_sha(root)
    return commit_all(root, f"labkiln({hyp_id}): {note}")


def revert_working_tree(root: Path, target_ref: str = "HEAD") -> bool:
    if not is_git_repo(root):
        return False
    proc = _run_git(root, ["reset", "--hard", target_ref])
    return proc.returncode == 0


def diff_summary(root: Path) -> str:
    if not is_git_repo(root):
        return ""
    proc = _run_git(root, ["diff", "--stat"])
    return proc.stdout if proc.returncode == 0 else ""
