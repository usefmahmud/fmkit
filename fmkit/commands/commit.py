"""``fmk commit`` — draft a conventional commit message from the diff (issue #2).

Flow: pick the diff (staged first, working tree as a fallback), reduce it into a
prompt that always fits the model's window, ask the model for one
conventional-commit message, validate it, repair once if needed, then print it.
The default mode additionally offers to commit when stdin is a terminal; with
stdin closed (scripts, hooks, CI) it only prints.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from fmkit import gitx
from fmkit.exits import (
    EXIT_BAD_INPUT,
    EXIT_BAD_OUTPUT,
    EXIT_GIT_FAILED,
    EXIT_OK,
)
from fmkit.prompts import MAX_INPUT_CHARS, commit_messages

NAME = "commit"
SUMMARY = "Draft a conventional commit message from the staged diff."

#: Conventional-commit subject: ``type(scope): lowercase summary``.
CONVENTIONAL_RE = re.compile(
    r"^(?P<type>feat|fix|docs|refactor|test|chore|perf|build|ci)"
    r"(?:\((?P<scope>[A-Za-z0-9._/-]+)\))?: (?P<subject>[a-z].*)$"
)

MAX_SUBJECT_CHARS = 72

#: Message sources where git already has a human-authored message: never touch.
HOOK_SKIP_SOURCES = frozenset({"merge", "squash", "commit"})


class CommitInputError(ValueError):
    """The user asked for a message but there is no input to describe."""


class CommitOutputError(ValueError):
    """The model never produced a valid conventional commit message."""


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--staged-only",
        action="store_true",
        help="only look at staged changes (default: fall back to the working tree)",
    )
    parser.add_argument(
        "--no-edit",
        action="store_true",
        help="print the generated message and never prompt to commit",
    )
    parser.add_argument(
        "--print",
        action="store_true",
        help="print the exact request that would be sent, and exit without calling the model",
    )
    parser.add_argument(
        "--install-hook",
        action="store_true",
        help="install a prepare-commit-msg hook in the current repository",
    )
    parser.add_argument(
        "--model",
        metavar="NAME",
        default=argparse.SUPPRESS,
        help="model name for this run (default: the configured model)",
    )
    parser.add_argument(
        "--hook",
        nargs=3,
        metavar=("MSG_FILE", "SOURCE", "SHA"),
        default=None,
        help=argparse.SUPPRESS,
    )


def run(args: argparse.Namespace, client: object) -> int:
    if args.install_hook:
        return _install_hook()
    if args.hook is not None:
        return _hook_mode(args, client)

    try:
        diff, _source, files, stat = _collect_diff(args)
    except CommitInputError as exc:
        print(f"fmk commit: {exc}", file=sys.stderr)
        return EXIT_BAD_INPUT

    messages = commit_messages(diff, files=files, stat=stat, max_chars=MAX_INPUT_CHARS)
    if args.print:
        print(_render(messages))
        return EXIT_OK

    try:
        message = _generate(client, messages, getattr(args, "model", None))
    except CommitOutputError as exc:
        print(f"fmk commit: {exc}", file=sys.stderr)
        return EXIT_BAD_OUTPUT

    print(message)

    if args.no_edit or not _interactive():
        return EXIT_OK
    return _confirm_and_commit(message)


# -- input -------------------------------------------------------------------
def _collect_diff(args: argparse.Namespace) -> tuple[str, str, list[str], str]:
    """Return ``(diff, label, files, stat)`` for staged, else working-tree changes."""
    if not gitx.is_repository():
        raise CommitInputError("not inside a git repository")

    staged = gitx.diff_text(staged=True)
    if staged.strip():
        return staged, "staged", gitx.file_list(staged=True), gitx.diff_stat(staged=True)

    if args.staged_only:
        raise CommitInputError("nothing is staged; run `git add` first (or drop --staged-only)")

    unstaged = gitx.diff_text(staged=False)
    if unstaged.strip():
        print(
            "fmk commit: nothing staged, describing the working tree instead",
            file=sys.stderr,
        )
        return unstaged, "working tree", gitx.file_list(staged=False), gitx.diff_stat(staged=False)

    raise CommitInputError("no changes to describe; stage files with `git add` first")


def _render(messages: Sequence[dict[str, str]]) -> str:
    blocks = [f"--- {message['role']} ---\n{message['content']}" for message in messages]
    return "\n\n".join(blocks)


# -- model call --------------------------------------------------------------
def _generate(client: object, messages: list[dict[str, str]], model: str | None) -> str:
    """Ask for a message and validate it; one repair attempt, then fail."""
    reply = client.chat(messages, model=model, temperature=0.0)  # type: ignore[attr-defined]
    message = _clean_reply(reply)
    violation = _violation(message)
    if violation is None:
        return message

    repair = [dict(item) for item in messages]
    repair[-1]["content"] += (
        f"\n\nYour previous answer was rejected: {violation}. "
        "Reply again with only the corrected commit message."
    )
    reply = client.chat(repair, model=model, temperature=0.0)  # type: ignore[attr-defined]
    message = _clean_reply(reply)
    violation = _violation(message)
    if violation is not None:
        raise CommitOutputError(
            f"the model did not return a valid conventional commit message ({violation}); "
            "run with --print to inspect the request"
        )
    return message


def _clean_reply(reply: str) -> str:
    """Strip code fences, surrounding quotes and whitespace from a model reply."""
    text = reply.strip()
    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    text = text.strip("`").strip()
    if len(text) >= 2 and text.startswith('"') and text.endswith('"') and '"' not in text[1:-1]:
        text = text[1:-1].strip()
    return text


def _violation(message: str) -> str | None:
    """Return why ``message`` is not a valid conventional commit, or ``None``."""
    if not message.strip():
        return "the message is empty"
    if "```" in message:
        return "the message must not contain code fences"
    lines = message.splitlines()
    subject = lines[0].strip()
    if not CONVENTIONAL_RE.match(subject):
        return "the subject must look like 'type(scope): lowercase summary' with an allowed type"
    if len(subject) > MAX_SUBJECT_CHARS:
        return f"the subject is {len(subject)} characters, the limit is {MAX_SUBJECT_CHARS}"
    if subject.endswith("."):
        return "the subject must not end with a period"
    if len(lines) > 1 and lines[1].strip():
        return "put exactly one blank line between the subject and the body"
    return None


# -- interactive commit ------------------------------------------------------
def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _confirm_and_commit(message: str) -> int:
    try:
        answer = input("\nCommit with this message? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("fmk commit: cancelled", file=sys.stderr)
        return EXIT_OK
    if answer not in {"y", "yes"}:
        print("fmk commit: message printed, nothing committed", file=sys.stderr)
        return EXIT_OK

    completed = subprocess.run(
        ["git", "commit", "-F", "-"],
        input=message,
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.stdout:
        print(completed.stdout, end="", file=sys.stderr)
    if completed.returncode != 0:
        if completed.stderr:
            print(completed.stderr, end="", file=sys.stderr)
        return EXIT_GIT_FAILED
    return EXIT_OK


# -- hook installer / hook mode ---------------------------------------------
def _install_hook() -> int:
    try:
        root = gitx.repo_root()
        hook, changed = gitx.write_hook(root)
    except (gitx.GitError, OSError) as exc:
        print(f"fmk commit: cannot install the hook: {exc}", file=sys.stderr)
        return EXIT_BAD_INPUT
    state = "installed" if changed else "already installed"
    print(f"fmk commit: {state} {hook}")
    return EXIT_OK


def _hook_mode(args: argparse.Namespace, client: object) -> int:
    """prepare-commit-msg mode: fill an empty message file, never block a commit."""
    try:
        message_file = Path(args.hook[0])
        source = (args.hook[1] or "").strip()
        if source in HOOK_SKIP_SOURCES:
            return EXIT_OK
        if not message_file.is_file():
            raise OSError(f"message file not found: {message_file}")
        text = message_file.read_text(encoding="utf-8", errors="replace")
        if _has_user_content(text):
            return EXIT_OK

        diff = gitx.diff_text(staged=True)
        if not diff.strip():
            return EXIT_OK
        messages = commit_messages(
            diff,
            files=gitx.file_list(staged=True),
            stat=gitx.diff_stat(staged=True),
            max_chars=MAX_INPUT_CHARS,
        )
        message = _generate(client, messages, getattr(args, "model", None))

        comments = [line for line in text.splitlines() if line.startswith("#")]
        payload = message + ("\n\n" + "\n".join(comments) if comments else "") + "\n"
        message_file.write_text(payload, encoding="utf-8")
    except Exception as exc:  # noqa: BLE001 - a hook must never block `git commit`
        print(f"fmk commit: hook skipped: {exc}", file=sys.stderr)
    return EXIT_OK


def _has_user_content(text: str) -> bool:
    return any(line.strip() and not line.lstrip().startswith("#") for line in text.splitlines())
