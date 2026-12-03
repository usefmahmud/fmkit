"""Thin, testable wrappers around the git plumbing commands ``fmk`` needs.

Every call goes through :func:`run`, which keeps stderr for error messages and
never raises :class:`subprocess.CalledProcessError` into the command layer.
Only read-only plumbing lives here plus the hook installer; fmkit never rewrites
history.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

__all__ = [
    "GitError",
    "diff_stat",
    "diff_text",
    "file_list",
    "is_repository",
    "repo_root",
    "run",
    "write_hook",
]

#: Marker line that identifies a hook installed by fmkit (used for idempotency).
HOOK_MARKER = "# fmkit: prepare-commit-msg hook"

#: Name of the backup fmkit keeps when a repository already has its own hook.
HOOK_BACKUP_SUFFIX = ".fmk-backup"


class GitError(RuntimeError):
    """A git command failed, or git is not available at all."""


def run(args: list[str], *, cwd: str | Path | None = None) -> str:
    """Run ``git <args>`` and return stdout, raising :class:`GitError` on failure."""
    if shutil.which("git") is None:  # pragma: no cover - git is a hard dependency
        raise GitError("git is not installed or not on PATH")
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=None if cwd is None else str(cwd),
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:  # pragma: no cover - defensive
        raise GitError(f"cannot run git: {exc}") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise GitError(detail or f"git {' '.join(args)} failed")
    return completed.stdout


def is_repository(cwd: str | Path | None = None) -> bool:
    try:
        run(["rev-parse", "--show-toplevel"], cwd=cwd)
    except GitError:
        return False
    return True


def repo_root(cwd: str | Path | None = None) -> Path:
    return Path(run(["rev-parse", "--show-toplevel"], cwd=cwd).strip())


def diff_text(*, staged: bool, cwd: str | Path | None = None) -> str:
    """Return the staged or working-tree diff (tracked files, no colour)."""
    args = ["diff", "--no-color"]
    if staged:
        args.insert(1, "--staged")
    return run(args, cwd=cwd)


def file_list(*, staged: bool, cwd: str | Path | None = None) -> list[str]:
    """Paths touched by the staged or working-tree diff, in git's order."""
    args = ["diff", "--name-only", "--no-color"]
    if staged:
        args.insert(1, "--staged")
    names = [line.strip() for line in run(args, cwd=cwd).splitlines()]
    return [name for name in names if name]


def diff_stat(*, staged: bool, cwd: str | Path | None = None) -> str:
    """``--stat`` summary for the staged or working-tree diff."""
    args = ["diff", "--stat", "--no-color"]
    if staged:
        args.insert(1, "--staged")
    return run(args, cwd=cwd).strip()


def hooks_dir(root: str | Path) -> Path:
    """Resolve the hooks directory (honours ``core.hooksPath`` and worktrees)."""
    path = run(["rev-parse", "--git-path", "hooks"], cwd=root).strip()
    if not path:
        return Path(root) / ".git" / "hooks"
    resolved = Path(path)
    return resolved if resolved.is_absolute() else Path(root) / resolved


def write_hook(root: str | Path) -> tuple[Path, bool]:
    """Install the ``prepare-commit-msg`` hook, preserving any existing one.

    Returns ``(hook_path, changed)``. Running it twice is a no-op the second
    time: an fmkit hook is rewritten only when its content differs, and an
    existing third-party hook is backed up exactly once.
    """
    directory = hooks_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    hook = directory / "prepare-commit-msg"
    backup = hook.with_name(hook.name + HOOK_BACKUP_SUFFIX)

    existing = hook.read_text(encoding="utf-8", errors="replace") if hook.exists() else ""
    if existing and HOOK_MARKER not in existing and not backup.exists():
        shutil.copy2(hook, backup)
        backup.chmod(0o755)

    script = _hook_script(backup.name)
    if existing == script:
        return hook, False
    hook.write_text(script, encoding="utf-8")
    hook.chmod(0o755)
    return hook, True


def _hook_script(backup_name: str) -> str:
    return f"""#!/bin/sh
{HOOK_MARKER} (installed by `fmk commit --install-hook`)
# Git runs this before the editor opens, never blocks a commit, and fmkit
# always exits 0 from hook mode. Delete this file to uninstall.
backup="$(dirname "$0")/{backup_name}"
if [ -x "$backup" ]; then
  "$backup" "$@" || true
fi
if command -v fmk >/dev/null 2>&1; then
  fmk commit --hook "$1" "${{2:-}}" "${{3:-}}" || true
elif command -v python3 >/dev/null 2>&1; then
  # Works when the package is importable (source checkout, venv) but `fmk`
  # has not been installed as a script.
  python3 -m fmkit commit --hook "$1" "${{2:-}}" "${{3:-}}" || true
else
  echo "fmk commit: hook skipped (fmk is not on PATH)" >&2
fi
exit 0
"""
