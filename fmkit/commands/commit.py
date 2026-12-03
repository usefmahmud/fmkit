"""``fmk commit`` — draft a commit message from the staged diff (issue #2)."""

from __future__ import annotations

import argparse

NAME = "commit"
SUMMARY = "Draft a commit message from the staged diff."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--staged-only",
        action="store_true",
        help="only look at staged changes (default: fall back to the working tree)",
    )
    parser.add_argument(
        "--no-edit",
        action="store_true",
        help="print the message instead of opening $EDITOR",
    )
    parser.add_argument(
        "--install-hook",
        action="store_true",
        help="install a prepare-commit-msg hook in the current repository",
    )


def run(args: argparse.Namespace, client: object) -> int:
    raise NotImplementedError("not implemented yet — tracked as issue #2")
