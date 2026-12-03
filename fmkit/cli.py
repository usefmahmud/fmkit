"""Command line entry point: ``fmk``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import replace

from fmkit import __version__
from fmkit.client import FmClient, FmContextOverflowError, FmError, FmGuardrailError
from fmkit.commands import COMMANDS
from fmkit.config import Config, ConfigError
from fmkit.exits import (
    EXIT_BAD_INPUT,
    EXIT_BAD_OUTPUT,
    EXIT_CONTEXT_EXCEEDED,
    EXIT_ERROR,
    EXIT_GIT_FAILED,
    EXIT_INTERRUPTED,
    EXIT_NOT_IMPLEMENTED,
    EXIT_OK,
    EXIT_REFUSED,
    EXIT_USAGE,
)

__all__ = [
    "EXIT_BAD_INPUT",
    "EXIT_BAD_OUTPUT",
    "EXIT_CONTEXT_EXCEEDED",
    "EXIT_ERROR",
    "EXIT_GIT_FAILED",
    "EXIT_NOT_IMPLEMENTED",
    "EXIT_OK",
    "EXIT_REFUSED",
    "EXIT_USAGE",
    "build_parser",
    "main",
]


class LazyClient:
    """Builds the real :class:`FmClient` on first use.

    ``fmk --help`` and unimplemented commands must not require a running
    ``fm serve``, so nothing connects until a command actually calls ``.chat()``.
    """

    def __init__(self, config: Config) -> None:
        self.config = config
        self._client: FmClient | None = None

    @property
    def client(self) -> FmClient:
        if self._client is None:
            self._client = FmClient(self.config)
        return self._client

    def chat(self, *args: object, **kwargs: object) -> str:
        return self.client.chat(*args, **kwargs)  # type: ignore[arg-type]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fmk",
        description="Small, focused developer tools powered by the Apple Foundation Model.",
        epilog=(
            "Configuration comes from the environment:\n"
            "  FM_BASE_URL    OpenAI-compatible endpoint (default: "
            "http://127.0.0.1:1976/v1)\n"
            "  FM_MODEL       model name reported by `fm serve`\n"
            "  FM_API_KEY     bearer token, if the endpoint wants one\n"
            "  FM_TIMEOUT     request timeout in seconds (default: 60)\n"
            "  FM_MAX_RETRIES retries for transient failures (default: 2)\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"fmk {__version__}")
    parser.add_argument("--base-url", metavar="URL", help="override FM_BASE_URL")
    parser.add_argument("--model", metavar="NAME", help="override FM_MODEL")
    parser.add_argument("--timeout", type=float, metavar="SECONDS", help="override FM_TIMEOUT")

    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)
    for module in COMMANDS:
        sub = subparsers.add_parser(
            module.NAME,
            help=module.SUMMARY,
            description=module.SUMMARY,
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        module.add_arguments(sub)
        sub.set_defaults(handler=module.run)
    return parser


def _config(args: argparse.Namespace) -> Config:
    config = Config.from_env()
    overrides: dict[str, object] = {}
    if args.base_url:
        overrides["base_url"] = args.base_url
    if args.model:
        overrides["model"] = args.model
    if args.timeout is not None:
        if args.timeout <= 0:
            raise ConfigError("--timeout must be positive")
        overrides["timeout"] = args.timeout
    return replace(config, **overrides) if overrides else config


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        config = _config(args)
    except ConfigError as exc:
        print(f"fmk: configuration error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    client = LazyClient(config)
    try:
        return int(args.handler(args, client) or EXIT_OK)
    except NotImplementedError as exc:
        detail = str(exc) or "not implemented yet"
        print(f"fmk {args.command}: {detail}", file=sys.stderr)
        return EXIT_NOT_IMPLEMENTED
    except FmContextOverflowError as exc:
        print(f"fmk {args.command}: context-exceeded: {exc}", file=sys.stderr)
        return EXIT_CONTEXT_EXCEEDED
    except FmGuardrailError as exc:
        print(f"fmk {args.command}: refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except FmError as exc:
        print(f"fmk {args.command}: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except ConfigError as exc:  # raised from a command, not from argv parsing
        print(f"fmk {args.command}: configuration error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        print("fmk: interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
