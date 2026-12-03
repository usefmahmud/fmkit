"""Configuration for fmkit, resolved from environment variables.

Everything here is deliberately boring: defaults live in this module, and the
only override mechanism is the process environment (plus per-run CLI flags that
the CLI layers on top with :func:`dataclasses.replace`).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

__all__ = [
    "CHARS_PER_TOKEN",
    "DEFAULT_BASE_URL",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_MODEL",
    "DEFAULT_TIMEOUT",
    "MAX_CONTEXT_TOKENS",
    "Config",
    "ConfigError",
]

#: ``fm serve`` speaks the OpenAI chat-completions dialect on loopback.
#: Verified default: ``http://127.0.0.1:1976/v1`` (plus ``/v1/models`` and
#: ``/health``). Loopback-only and unauthenticated; any api_key is ignored.
DEFAULT_BASE_URL = "http://127.0.0.1:1976/v1"

#: Model names accepted by ``fm serve``: ``system`` (on-device, the default)
#: and ``pcc`` (Private Cloud Compute).
DEFAULT_MODEL = "system"

DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_RETRIES = 2

#: Context window of the on-device model. It is not a fixed 8K: 4096 tokens
#: on M1/M2 (AFM 3 Core) and 8192 on M3+ with 12 GB+ of RAM (AFM 3 Core
#: Advanced). The prompt budget is spent from the smaller window so prompts
#: stay valid everywhere; the prompt and the reply share the budget.
MAX_CONTEXT_TOKENS = 4096

#: Rough characters-per-token used for prompt budgeting. English prose with a
#: little code stays between 3 and 4 chars/token, so 4 is the optimistic bound
#: and prompts are budgeted below the real window on purpose.
CHARS_PER_TOKEN = 4


class ConfigError(ValueError):
    """Raised when an environment variable cannot be turned into a config value."""


def _clean(value: str | None) -> str | None:
    """Treat empty/whitespace-only environment values as "not set"."""
    if value is None:
        return None
    value = value.strip()
    return value or None


def _as_float(name: str, raw: str | None, default: float) -> float:
    value = _clean(raw)
    if value is None:
        return default
    try:
        parsed = float(value)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from None
    if parsed <= 0:
        raise ConfigError(f"{name} must be positive, got {raw!r}")
    return parsed


def _as_int(name: str, raw: str | None, default: int) -> int:
    value = _clean(raw)
    if value is None:
        return default
    try:
        parsed = int(value)
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from None
    if parsed < 0:
        raise ConfigError(f"{name} must be zero or positive, got {raw!r}")
    return parsed


@dataclass(frozen=True, slots=True)
class Config:
    """Runtime settings for a single fmkit process."""

    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    api_key: str | None = None
    timeout: float = DEFAULT_TIMEOUT
    max_retries: int = DEFAULT_MAX_RETRIES

    def __post_init__(self) -> None:
        base_url = (self.base_url or "").strip().rstrip("/")
        if not base_url:
            raise ConfigError("base URL must not be empty")
        object.__setattr__(self, "base_url", base_url)
        model = (self.model or "").strip()
        if not model:
            raise ConfigError("model name must not be empty")
        object.__setattr__(self, "model", model)
        key = _clean(self.api_key)
        object.__setattr__(self, "api_key", key)

    @property
    def chat_completions_url(self) -> str:
        """Full URL of the chat-completions endpoint."""
        return f"{self.base_url}/chat/completions"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Config:
        """Build a :class:`Config` from ``FM_*`` environment variables."""
        env = os.environ if env is None else env
        return cls(
            base_url=_clean(env.get("FM_BASE_URL")) or DEFAULT_BASE_URL,
            model=_clean(env.get("FM_MODEL")) or DEFAULT_MODEL,
            api_key=_clean(env.get("FM_API_KEY")),
            timeout=_as_float("FM_TIMEOUT", env.get("FM_TIMEOUT"), DEFAULT_TIMEOUT),
            max_retries=_as_int("FM_MAX_RETRIES", env.get("FM_MAX_RETRIES"), DEFAULT_MAX_RETRIES),
        )
