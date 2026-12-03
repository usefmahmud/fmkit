"""Process exit codes, shared by the CLI and the command modules.

The codes are the public API of the tool (SPEC §8): scripts branch on them, so
they live in one module instead of being duplicated per command.
"""

from __future__ import annotations

EXIT_OK = 0
EXIT_ERROR = 1  # unexpected failure: the endpoint or the reply was unusable
EXIT_USAGE = 2  # bad flags or bad configuration (argparse convention)
EXIT_NOT_IMPLEMENTED = 3  # command exists but is not written yet
EXIT_BAD_INPUT = 3  # nothing staged, empty diff, unreadable file
EXIT_CONTEXT_EXCEEDED = 5  # the request no longer fits the model's window
EXIT_REFUSED = 6  # the model or a guardrail refused the request
EXIT_BAD_OUTPUT = 7  # the reply could not be turned into a valid artifact
EXIT_GIT_FAILED = 8  # git itself rejected the operation
EXIT_INTERRUPTED = 130  # Ctrl-C

__all__ = [
    "EXIT_BAD_INPUT",
    "EXIT_BAD_OUTPUT",
    "EXIT_CONTEXT_EXCEEDED",
    "EXIT_ERROR",
    "EXIT_GIT_FAILED",
    "EXIT_INTERRUPTED",
    "EXIT_NOT_IMPLEMENTED",
    "EXIT_OK",
    "EXIT_REFUSED",
    "EXIT_USAGE",
]
