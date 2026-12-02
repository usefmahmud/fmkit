"""Shared pytest fixtures.

Every test is hermetic: ``FM_*`` variables from the developer's shell are wiped
so a local ``FM_BASE_URL`` can never leak into the suite, and servers bind to an
ephemeral loopback port.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from tests.mock_server import MockFmServer


@pytest.fixture(autouse=True)
def clean_fm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("FM_"):
            monkeypatch.delenv(name, raising=False)


@pytest.fixture
def server() -> Iterator[MockFmServer]:
    with MockFmServer() as mock:
        yield mock


@pytest.fixture
def failing_server() -> Iterator[MockFmServer]:
    with MockFmServer(failures=2) as mock:
        yield mock
