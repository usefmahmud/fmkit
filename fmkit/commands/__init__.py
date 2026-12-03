"""Command implementations for fmkit.

Each module exposes the same tiny contract so :mod:`fmkit.cli` can wire it up
without special cases:

``NAME``
    The subcommand name, e.g. ``"commit"``.
``SUMMARY``
    One line shown in ``fmk --help``.
``add_arguments(parser)``
    Register the command's flags on its own argparse subparser.
``run(args, client)``
    Do the work and return a process exit code. The client is a lazy proxy that
    only opens a connection when ``.chat()`` is first called.
"""

from __future__ import annotations

from types import ModuleType

from fmkit.commands import cmd, commit, doc, explain, name

__all__ = ["COMMANDS", "cmd", "commit", "doc", "explain", "name"]

#: Registration order; also the order shown by ``fmk --help``.
COMMANDS: tuple[ModuleType, ...] = (commit, explain, cmd, name, doc)
