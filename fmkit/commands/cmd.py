"""``fmk cmd`` — natural language to a single shell command (issue #4)."""

from __future__ import annotations

import argparse

NAME = "cmd"
SUMMARY = "Turn a description into a shell command (asks before running)."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("description", nargs="+", help="what you want to do, in plain words")
    parser.add_argument(
        "--exec",
        action="store_true",
        help="run the command after an explicit confirmation (off by default)",
    )
    parser.add_argument(
        "--shell",
        choices=("bash", "zsh", "fish", "sh"),
        default=None,
        help="shell dialect to target (default: $SHELL, else bash)",
    )


def run(args: argparse.Namespace, client: object) -> int:
    raise NotImplementedError("not implemented yet — tracked as issue #4")
