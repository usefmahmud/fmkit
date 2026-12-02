"""Tests for configuration resolution."""

from __future__ import annotations

import dataclasses

import pytest

from fmkit.config import (
    DEFAULT_BASE_URL,
    DEFAULT_MAX_RETRIES,
    DEFAULT_MODEL,
    DEFAULT_TIMEOUT,
    Config,
    ConfigError,
)


def test_defaults_when_environment_is_empty() -> None:
    config = Config.from_env({})
    assert config.base_url == DEFAULT_BASE_URL
    assert config.model == DEFAULT_MODEL
    assert config.api_key is None
    assert config.timeout == DEFAULT_TIMEOUT
    assert config.max_retries == DEFAULT_MAX_RETRIES


def test_environment_overrides_every_field() -> None:
    config = Config.from_env(
        {
            "FM_BASE_URL": "http://127.0.0.1:9494/v1/",
            "FM_MODEL": "apple-foundation-7b",
            "FM_API_KEY": "sk-local",
            "FM_TIMEOUT": "12.5",
            "FM_MAX_RETRIES": "0",
        }
    )
    assert config.base_url == "http://127.0.0.1:9494/v1"  # trailing slash trimmed
    assert config.model == "apple-foundation-7b"
    assert config.api_key == "sk-local"
    assert config.timeout == 12.5
    assert config.max_retries == 0


def test_blank_values_fall_back_to_defaults() -> None:
    config = Config.from_env(
        {"FM_BASE_URL": "   ", "FM_MODEL": "", "FM_API_KEY": "  ", "FM_TIMEOUT": " "}
    )
    assert config.base_url == DEFAULT_BASE_URL
    assert config.model == DEFAULT_MODEL
    assert config.api_key is None
    assert config.timeout == DEFAULT_TIMEOUT


def test_chat_completions_url() -> None:
    assert Config(base_url="http://127.0.0.1:8080/v1").chat_completions_url == (
        "http://127.0.0.1:8080/v1/chat/completions"
    )


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"FM_TIMEOUT": "soon"}, "FM_TIMEOUT"),
        ({"FM_TIMEOUT": "-1"}, "FM_TIMEOUT"),
        ({"FM_TIMEOUT": "0"}, "FM_TIMEOUT"),
        ({"FM_MAX_RETRIES": "many"}, "FM_MAX_RETRIES"),
        ({"FM_MAX_RETRIES": "-2"}, "FM_MAX_RETRIES"),
    ],
)
def test_invalid_numbers_raise_config_error(env: dict[str, str], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        Config.from_env(env)


def test_empty_base_url_is_rejected() -> None:
    with pytest.raises(ConfigError):
        Config(base_url="   ")
    with pytest.raises(ConfigError):
        Config(base_url="/")


def test_empty_model_is_rejected() -> None:
    with pytest.raises(ConfigError):
        Config(model="")


def test_config_is_frozen() -> None:
    config = Config()
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.model = "other"  # type: ignore[misc]
