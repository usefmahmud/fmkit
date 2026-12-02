"""``fmk explain`` — explain a compiler or runtime error (issue #3)."""

from __future__ import annotations

import argparse

NAME = "explain"
SUMMARY = "Explain a compiler or runtime error in plain language."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "source",
        nargs="?",
        default="-",
        help="file with the error output, or '-' for stdin (default: stdin)",
    )
    parser.add_argument(
        "--clip",
        action="store_true",
        help="read the error from the clipboard instead of a file",
    )


def run(args: argparse.Namespace, client: object) -> int:
    raise NotImplementedError("not implemented yet — tracked as issue #3")
