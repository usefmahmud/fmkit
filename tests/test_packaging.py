"""Guards for the packaging promises in issue #1 (zero deps, one entry point)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import fmkit

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def load_pyproject() -> dict:
    with PYPROJECT.open("rb") as handle:
        return tomllib.load(handle)


def test_project_metadata() -> None:
    data = load_pyproject()["project"]
    assert data["name"] == "fmkit"
    assert data["requires-python"] == ">=3.11"
    assert data["license"] == "MIT"


def test_runtime_has_no_dependencies() -> None:
    assert load_pyproject()["project"]["dependencies"] == []


def test_single_console_script() -> None:
    assert load_pyproject()["project"]["scripts"] == {"fmk": "fmkit.cli:main"}


def test_version_is_single_sourced() -> None:
    hatch = load_pyproject()["tool"]["hatch"]["version"]
    assert hatch["path"] == "fmkit/__init__.py"
    assert fmkit.__version__.count(".") == 2
