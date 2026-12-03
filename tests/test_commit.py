"""Tests for ``fmk commit`` (issue #2): diff selection, budgeting, hook install.

Everything here is hermetic: real temporary git repositories, and the in-process
mock chat-completions server — no real ``fm serve`` is ever contacted.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from fmkit.cli import (
    EXIT_BAD_INPUT,
    EXIT_BAD_OUTPUT,
    EXIT_OK,
    main,
)
from fmkit.commands.commit import _clean_reply, _violation
from fmkit.prompts import MAX_INPUT_CHARS
from tests.mock_server import MockFmServer

MESSAGE = "feat(app): count the frogs\n\nTrack how many frogs the app has seen."


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A throwaway repository with one committed file and a clean worktree."""
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.com")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    (root / "app.py").write_text("print('hello')\n", encoding="utf-8")
    git(root, "add", "app.py")
    git(root, "commit", "-q", "-m", "initial")
    monkeypatch.chdir(root)
    return root


def stage_change(root: Path, body: str = "print('frogs')\n") -> None:
    (root / "app.py").write_text("print('hello')\n" + body, encoding="utf-8")
    git(root, "add", "app.py")


def test_prints_a_conventional_message_and_uses_fm_contract(
    repo: Path, server: MockFmServer, capsys: pytest.CaptureFixture[str]
) -> None:
    stage_change(repo)
    server.reply = MESSAGE

    code = main(["--base-url", server.base_url, "commit", "--no-edit"])

    captured = capsys.readouterr()
    assert code == EXIT_OK
    assert captured.out.strip() == MESSAGE
    assert captured.err == ""

    payload = server.last_request["payload"]
    assert payload["stream"] is False  # fm serve streams by default
    assert payload["temperature"] == 0.0
    assert payload["model"] == "system"
    user = payload["messages"][1]["content"]
    assert "Changed files:" in user and "- app.py" in user
    assert "Diff stat:" in user
    assert "print('frogs')" in user


def test_falls_back_to_the_working_tree_when_nothing_is_staged(
    repo: Path, server: MockFmServer, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "app.py").write_text("print('hello')\nprint('frogs')\n", encoding="utf-8")
    server.reply = MESSAGE

    code = main(["--base-url", server.base_url, "commit", "--no-edit"])

    assert code == EXIT_OK
    assert capsys.readouterr().err.strip().startswith("fmk commit: nothing staged")
    assert server.request_count == 1


def test_staged_only_refuses_to_look_at_the_working_tree(
    repo: Path, server: MockFmServer, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "app.py").write_text("print('hello')\nprint('frogs')\n", encoding="utf-8")

    code = main(["--base-url", server.base_url, "commit", "--staged-only", "--no-edit"])

    captured = capsys.readouterr()
    assert code == EXIT_BAD_INPUT
    assert captured.out == ""
    assert "nothing is staged" in captured.err
    assert server.request_count == 0


def test_clean_repository_is_bad_input(
    repo: Path, server: MockFmServer, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["--base-url", server.base_url, "commit", "--no-edit"])

    captured = capsys.readouterr()
    assert code == EXIT_BAD_INPUT
    assert captured.out == ""
    assert "no changes to describe" in captured.err
    assert server.request_count == 0


def test_huge_diff_is_truncated_with_a_marker(
    repo: Path, server: MockFmServer, capsys: pytest.CaptureFixture[str]
) -> None:
    stage_change(repo, "".join(f"print('frog {index}')\n" for index in range(3000)))
    server.reply = MESSAGE

    code = main(["--base-url", server.base_url, "commit", "--no-edit"])

    assert code == EXIT_OK
    user = server.last_request["payload"]["messages"][1]["content"]
    assert "characters omitted" in user
    assert len(user) <= MAX_INPUT_CHARS + 200
    assert capsys.readouterr().out.strip() == MESSAGE


def test_print_renders_the_request_without_calling_the_model(
    repo: Path, server: MockFmServer, capsys: pytest.CaptureFixture[str]
) -> None:
    stage_change(repo)

    code = main(["--base-url", server.base_url, "commit", "--print"])

    captured = capsys.readouterr()
    assert code == EXIT_OK
    assert "--- system ---" in captured.out
    assert "--- user ---" in captured.out
    assert "app.py" in captured.out
    assert server.request_count == 0


def test_invalid_output_is_repaired_once(
    repo: Path, server: MockFmServer, capsys: pytest.CaptureFixture[str]
) -> None:
    stage_change(repo)
    server.replies = ["Here is the message:\nfeat: add frogs", "feat(app): add frogs"]

    code = main(["--base-url", server.base_url, "commit", "--no-edit"])

    captured = capsys.readouterr()
    assert code == EXIT_OK
    assert captured.out.strip() == "feat(app): add frogs"
    assert server.request_count == 2
    repair_prompt = server.last_request["payload"]["messages"][-1]["content"]
    assert "Your previous answer was rejected" in repair_prompt


def test_invalid_output_after_one_repair_exits_7(
    repo: Path, server: MockFmServer, capsys: pytest.CaptureFixture[str]
) -> None:
    stage_change(repo)
    server.replies = ["I cannot help with that.", "still not a commit message"]

    code = main(["--base-url", server.base_url, "commit", "--no-edit"])

    captured = capsys.readouterr()
    assert code == EXIT_BAD_OUTPUT
    assert captured.out == ""
    assert "valid conventional commit message" in captured.err
    assert server.request_count == 2


def test_install_hook_is_idempotent_and_executable(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hook = repo / ".git" / "hooks" / "prepare-commit-msg"

    assert main(["commit", "--install-hook"]) == EXIT_OK
    first = hook.read_text(encoding="utf-8")
    assert os.access(hook, os.X_OK)
    assert "fmk commit --hook" in first

    assert main(["commit", "--install-hook"]) == EXIT_OK
    assert hook.read_text(encoding="utf-8") == first
    assert not hook.with_name("prepare-commit-msg.fmk-backup").exists()
    assert "already installed" in capsys.readouterr().out


def test_install_hook_preserves_an_existing_hook(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hooks = repo / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    hook = hooks / "prepare-commit-msg"
    original = "#!/bin/sh\necho existing-hook\n"
    hook.write_text(original, encoding="utf-8")
    hook.chmod(0o755)

    assert main(["commit", "--install-hook"]) == EXIT_OK

    backup = hooks / "prepare-commit-msg.fmk-backup"
    assert backup.read_text(encoding="utf-8") == original
    assert os.access(backup, os.X_OK)
    assert "prepare-commit-msg.fmk-backup" in hook.read_text(encoding="utf-8")
    capsys.readouterr()


def test_install_hook_outside_a_repository_is_bad_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["commit", "--install-hook"]) == EXIT_BAD_INPUT
    assert "cannot install the hook" in capsys.readouterr().err


def test_hook_mode_fills_an_empty_message_file(
    repo: Path, server: MockFmServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage_change(repo)
    server.reply = MESSAGE
    monkeypatch.setenv("FM_BASE_URL", server.base_url)
    message_file = repo / ".git" / "COMMIT_EDITMSG"
    message_file.write_text("# Please enter the commit message\n", encoding="utf-8")

    code = main(["commit", "--hook", str(message_file), "message", ""])

    assert code == EXIT_OK
    written = message_file.read_text(encoding="utf-8")
    assert written.startswith(MESSAGE)
    assert "# Please enter the commit message" in written  # git's comments survive


def test_hook_mode_never_touches_a_user_message(
    repo: Path, server: MockFmServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage_change(repo)
    monkeypatch.setenv("FM_BASE_URL", server.base_url)
    message_file = repo / ".git" / "COMMIT_EDITMSG"
    message_file.write_text("wip\n", encoding="utf-8")

    assert main(["commit", "--hook", str(message_file), "message", ""]) == EXIT_OK
    assert message_file.read_text(encoding="utf-8") == "wip\n"
    assert server.request_count == 0


@pytest.mark.parametrize("source", ["merge", "squash", "commit"])
def test_hook_mode_skips_git_authored_messages(
    repo: Path, server: MockFmServer, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    stage_change(repo)
    monkeypatch.setenv("FM_BASE_URL", server.base_url)
    message_file = repo / ".git" / "COMMIT_EDITMSG"
    message_file.write_text("", encoding="utf-8")

    assert main(["commit", "--hook", str(message_file), source, ""]) == EXIT_OK
    assert message_file.read_text(encoding="utf-8") == ""
    assert server.request_count == 0


def test_hook_mode_never_blocks_when_the_server_is_down(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    stage_change(repo)
    monkeypatch.setenv("FM_BASE_URL", f"http://127.0.0.1:{port}/v1")
    monkeypatch.setenv("FM_MAX_RETRIES", "0")
    message_file = repo / ".git" / "COMMIT_EDITMSG"
    message_file.write_text("# comments only\n", encoding="utf-8")

    assert main(["commit", "--hook", str(message_file), "message", ""]) == EXIT_OK
    assert message_file.read_text(encoding="utf-8") == "# comments only\n"
    assert "hook skipped" in capsys.readouterr().err


def test_hook_mode_without_changes_leaves_the_file_alone(
    repo: Path, server: MockFmServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FM_BASE_URL", server.base_url)
    message_file = repo / ".git" / "COMMIT_EDITMSG"
    message_file.write_text("", encoding="utf-8")

    assert main(["commit", "--hook", str(message_file), "message", ""]) == EXIT_OK
    assert message_file.read_text(encoding="utf-8") == ""
    assert server.request_count == 0


def test_installed_hook_fills_the_message_on_git_commit(
    repo: Path, server: MockFmServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """End to end: install the hook, then a plain ``git commit`` gets a message."""
    repo_root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("FM_BASE_URL", server.base_url)
    monkeypatch.setenv("GIT_EDITOR", "true")  # no editor in tests; keep the file as-is
    monkeypatch.setenv("PYTHONPATH", str(repo_root))  # the hook runs `python3 -m fmkit`
    server.reply = MESSAGE
    assert main(["commit", "--install-hook"]) == EXIT_OK
    stage_change(repo)

    completed = subprocess.run(
        ["git", "commit"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert server.request_count == 1
    subject = subprocess.run(
        ["git", "log", "-1", "--format=%B"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert subject == MESSAGE


# -- reply cleaning / validation --------------------------------------------
def test_clean_reply_strips_fences_and_quotes() -> None:
    assert _clean_reply("```\nfeat: add frogs\n```") == "feat: add frogs"
    assert _clean_reply('"feat: add frogs"') == "feat: add frogs"


@pytest.mark.parametrize(
    "message",
    [
        "",
        "added some frogs",
        "feat add frogs",
        "feat: Add frogs",
        "feat: add frogs.",
        "feat: " + "x" * 80,
        "feat: add frogs\nbody without a blank line",
        "```\nfeat: add frogs\n```",
    ],
)
def test_violation_flags_bad_messages(message: str) -> None:
    assert _violation(message) is not None


@pytest.mark.parametrize(
    "message",
    [
        "feat: add frogs",
        "fix(app): guard against an empty list",
        "docs(readme): explain the hook mode\n\nKeeps git history consistent.",
        "chore: bump the dev dependencies",
    ],
)
def test_violation_accepts_good_messages(message: str) -> None:
    assert _violation(message) is None
