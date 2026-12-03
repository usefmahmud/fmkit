"""``fmk doc`` — write short docstrings for public symbols (issue #6)."""

from __future__ import annotations

import argparse

NAME = "doc"
SUMMARY = "Write short docstrings for the public symbols in a file."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", help="file to document")
    parser.add_argument(
        "--style",
        choices=("google", "numpy", "jsdoc"),
        default="google",
        help="docstring style (default: google)",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="apply the changes instead of printing a diff",
    )


def run(args: argparse.Namespace, client: object) -> int:
    raise NotImplementedError("not implemented yet — tracked as issue #6")
