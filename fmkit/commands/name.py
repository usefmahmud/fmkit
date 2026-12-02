"""``fmk name`` — suggest names for variables, functions and branches (issue #5)."""

from __future__ import annotations

import argparse

NAME = "name"
SUMMARY = "Suggest names for variables, functions and branches."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("kind", choices=("var", "fn", "branch"), help="what to name")
    parser.add_argument("description", nargs="+", help="what the thing does")
    parser.add_argument(
        "--style",
        choices=("camel", "snake", "kebab"),
        default=None,
        help="naming style (default: snake for var/fn, kebab for branch)",
    )


def run(args: argparse.Namespace, client: object) -> int:
    raise NotImplementedError("not implemented yet — tracked as issue #5")
