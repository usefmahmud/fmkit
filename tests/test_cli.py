"""Tests for the argparse layer: help, version, exit codes, lazy client."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from fmkit import __version__
from fmkit.cli import EXIT_NOT_IMPLEMENTED, EXIT_OK, EXIT_USAGE, build_parser, main

REPO_ROOT = Path(__file__).resolve().parents[1]

COMMAND_LINES = {
    "commit": ["commit"],
    "explain": ["explain"],
    "cmd": ["cmd", "find", "files", "modified", "today"],
    "name": ["name", "var", "user", "login", "attempts", "counter"],
    "doc": ["doc", "example.py"],
}

#: Commands that are still stubs; ``commit`` is implemented and has its own tests.
STUB_COMMANDS = {name: argv for name, argv in COMMAND_LINES.items() if name != "commit"}


def test_version_flag_prints_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == EXIT_OK
    assert capsys.readouterr().out.strip() == f"fmk {__version__}"


def test_help_lists_every_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == EXIT_OK
    out = capsys.readouterr().out
    for name in COMMAND_LINES:
        assert name in out
    assert "FM_BASE_URL" in out


def test_no_arguments_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main([])
    assert excinfo.value.code == EXIT_USAGE
    assert "usage:" in capsys.readouterr().err


def test_unknown_command_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["frobnicate"])
    assert excinfo.value.code == EXIT_USAGE
    assert "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize(("name", "argv"), list(STUB_COMMANDS.items()))
def test_skeleton_commands_exit_politely(
    name: str, argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    # No server is running: registering the command must not open a connection.
    assert main(argv) == EXIT_NOT_IMPLEMENTED
    err = capsys.readouterr().err
    assert err.startswith(f"fmk {name}: not implemented yet")
    assert "Traceback" not in err


@pytest.mark.parametrize(("name", "argv"), list(COMMAND_LINES.items()))
def test_each_command_has_its_own_help(name: str, argv: list[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main([argv[0], "--help"])
    assert excinfo.value.code == EXIT_OK


def test_commit_flags_are_registered() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["commit", "--staged-only", "--no-edit", "--print", "--install-hook", "--model", "pcc"]
    )
    assert (args.staged_only, args.no_edit, args.print) == (True, True, True)
    assert (args.install_hook, args.model) == (True, "pcc")


def test_commit_model_flag_does_not_clobber_the_global_one() -> None:
    from fmkit.cli import _config

    args = build_parser().parse_args(["--model", "system", "commit", "--no-edit"])
    assert _config(args).model == "system"
    args = build_parser().parse_args(["commit", "--model", "pcc", "--no-edit"])
    assert _config(args).model == "pcc"


def test_explain_defaults_to_stdin() -> None:
    args = build_parser().parse_args(["explain"])
    assert args.source == "-"
    assert args.clip is False


def test_cmd_defaults_are_safe() -> None:
    args = build_parser().parse_args(["cmd", "list", "big", "files"])
    assert args.exec is False
    assert args.description == ["list", "big", "files"]


def test_name_kind_is_validated(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["name", "database", "users"])
    assert excinfo.value.code == EXIT_USAGE
    assert "invalid choice" in capsys.readouterr().err


def test_doc_defaults_to_google_and_no_write() -> None:
    args = build_parser().parse_args(["doc", "a.py"])
    assert args.style == "google"
    assert args.write is False


def test_bad_environment_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FM_TIMEOUT", "soon")
    assert main(["commit"]) == EXIT_USAGE
    assert "configuration error" in capsys.readouterr().err


def test_non_positive_timeout_flag_is_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--timeout", "0", "commit"]) == EXIT_USAGE
    assert "--timeout" in capsys.readouterr().err


def test_flags_override_environment() -> None:
    from fmkit.cli import _config

    args = build_parser().parse_args(
        ["--base-url", "http://127.0.0.1:9999/v1", "--model", "m", "--timeout", "3", "commit"]
    )
    config = _config(args)
    assert config.chat_completions_url == "http://127.0.0.1:9999/v1/chat/completions"
    assert config.model == "m"
    assert config.timeout == 3.0


def test_module_entry_point_runs() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "fmkit", "--version"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == EXIT_OK, result.stderr
    assert __version__ in result.stdout
