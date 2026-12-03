"""A tiny stdlib-only client for the OpenAI-compatible endpoint of ``fm serve``.

The client intentionally implements one call only — non-streaming
``POST /chat/completions`` — because that is all fmkit needs and the on-device
model is fast enough that streaming would only add complexity.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from fmkit import __version__
from fmkit.config import Config

__all__ = [
    "FmClient",
    "FmConnectionError",
    "FmContextOverflowError",
    "FmError",
    "FmGuardrailError",
    "FmResponseError",
    "FmTimeoutError",
]

USER_AGENT = f"fmkit/{__version__}"

#: Status codes worth retrying: only ``429`` (rate limited). Everything else is
#: either our bug (400/422) or a decision the server already made — and ``fm
#: serve`` reports guardrail rejections as ``500``, so retrying a 5xx would just
#: burn the same request again. Network/timeout errors are retried separately.
RETRY_STATUS = frozenset({429})

#: Never honour a ``Retry-After`` longer than this; fail fast instead of hanging.
RETRY_AFTER_CAP = 5.0

Transport = Callable[[str, bytes, Mapping[str, str], float], "tuple[int, bytes, Mapping[str, str]]"]


class FmError(Exception):
    """Base class for every error raised by :class:`FmClient`."""


class FmConnectionError(FmError):
    """The endpoint could not be reached at all."""


class FmTimeoutError(FmConnectionError):
    """The endpoint did not answer within the configured timeout."""


class FmResponseError(FmError):
    """The endpoint answered, but not with a usable chat completion."""

    def __init__(self, message: str, *, status: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.body = body


class FmGuardrailError(FmResponseError):
    """``fm serve`` answered ``500``: the model or a guardrail refused the request.

    The on-device model reports guardrail hits as HTTP 500 rather than 400, so a
    500 is treated as a final answer from the model, never as a transient blip.
    """


class FmContextOverflowError(FmResponseError):
    """The transcript no longer fits the model's context window."""


def _looks_like_context_overflow(detail: str) -> bool:
    lowered = detail.lower()
    return "context size" in lowered or "context window" in lowered or "context length" in lowered


def _decode(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return raw.decode("utf-8", "replace")


def _error_detail(raw: bytes) -> str:
    """Pull a human readable message out of an OpenAI-style error body."""
    body = _decode(raw)
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
        if isinstance(error, str):
            return error
        if body.get("message"):
            return str(body["message"])
    if isinstance(body, str) and body.strip():
        return body.strip()[:200]
    return "no error details"


def extract_text(payload: Any) -> str:
    """Return the assistant text from an OpenAI chat-completion payload."""
    if not isinstance(payload, dict):
        raise FmResponseError("response is not a JSON object", body=payload)
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise FmResponseError("response contains no choices", body=payload)
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        raise FmResponseError("response choice has no message", body=payload)
    content = message.get("content")
    if isinstance(content, list):
        # Some servers return structured content parts; concatenate the text ones.
        content = "".join(
            str(part.get("text", ""))
            for part in content
            if isinstance(part, dict) and part.get("text")
        )
    if not isinstance(content, str) or not content.strip():
        raise FmResponseError("model returned an empty message", body=payload)
    return content.strip()


def _urlopen_transport(
    url: str, body: bytes, headers: Mapping[str, str], timeout: float
) -> tuple[int, bytes, Mapping[str, str]]:
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as exc:  # a response, just not a 2xx one
        with exc:
            return exc.code, exc.read(), dict(exc.headers or {})


class FmClient:
    """Minimal chat client for ``fm serve``."""

    def __init__(
        self,
        config: Config | None = None,
        *,
        transport: Transport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        backoff: float = 0.5,
    ) -> None:
        self.config = config or Config.from_env()
        self._transport = transport or _urlopen_transport
        self._sleep = sleep
        self._backoff = backoff

    # -- public API ---------------------------------------------------------
    def chat(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        max_completion_tokens: int | None = None,
        temperature: float | None = None,
        model: str | None = None,
    ) -> str:
        """Send one non-streaming chat completion and return the reply text."""
        if not messages:
            raise ValueError("messages must not be empty")

        payload: dict[str, Any] = {
            "model": model or self.config.model,
            "messages": [dict(message) for message in messages],
            "stream": False,
        }
        if max_completion_tokens is not None:
            # ``fm serve`` ignores ``max_tokens`` and honours
            # ``max_completion_tokens``; sending the OpenAI legacy field would
            # silently drop the limit.
            payload["max_completion_tokens"] = int(max_completion_tokens)
        if temperature is not None:
            payload["temperature"] = float(temperature)

        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        url = self.config.chat_completions_url
        attempts = self.config.max_retries + 1
        last_error: FmError | None = None

        for attempt in range(attempts):
            is_last = attempt + 1 >= attempts
            try:
                status, raw, response_headers = self._safe_transport(
                    url, body, headers, self.config.timeout
                )
            except FmTimeoutError as exc:
                last_error = exc
                if is_last:
                    raise
                self._sleep(self._delay(attempt, None))
                continue
            except FmConnectionError as exc:
                last_error = exc
                if is_last:
                    raise
                self._sleep(self._delay(attempt, None))
                continue

            if status >= 400:
                detail = _error_detail(raw)
                decoded = _decode(raw)
                if _looks_like_context_overflow(detail):
                    raise FmContextOverflowError(
                        "the input is larger than the model's context window "
                        f"(fm serve said: {detail}). Reduce the input — send a smaller diff, "
                        "a narrower file, or split the change — and try again.",
                        status=status,
                        body=decoded,
                    )
                if status == 500:
                    # fm serve uses 500 for guardrail hits, so this is the
                    # model's final answer, not a transient failure: do not retry.
                    raise FmGuardrailError(
                        "fm serve rejected the request with HTTP 500, which is how the "
                        "on-device model reports a guardrail hit or an unsupported "
                        f"request (server said: {detail}). The request was not retried; "
                        "narrow it or remove sensitive-looking content and try again.",
                        status=status,
                        body=decoded,
                    )
                error = FmResponseError(
                    f"HTTP {status} from {url}: {detail}",
                    status=status,
                    body=decoded,
                )
                if status not in RETRY_STATUS or is_last:
                    raise error
                last_error = error
                self._sleep(self._delay(attempt, response_headers))
                continue

            return extract_text(_decode(raw))

        # Unreachable: the loop either returns or raises on the final attempt.
        raise last_error or FmError("request failed")  # pragma: no cover

    # -- internals ----------------------------------------------------------
    def _delay(self, attempt: int, headers: Mapping[str, str] | None) -> float:
        if headers:
            retry_after = headers.get("Retry-After") or headers.get("retry-after")
            if retry_after:
                try:
                    value = float(retry_after)
                except ValueError:
                    value = -1.0
                if 0 <= value <= RETRY_AFTER_CAP:
                    return value
        return self._backoff * (2**attempt)

    def _safe_transport(
        self, url: str, body: bytes, headers: Mapping[str, str], timeout: float
    ) -> tuple[int, bytes, Mapping[str, str]]:
        """Wrap raw urllib/OS errors into fmkit exceptions."""
        try:
            return self._transport(url, body, headers, timeout)
        except TimeoutError as exc:
            raise FmTimeoutError(f"timed out after {timeout:g}s talking to {url}") from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, TimeoutError):
                raise FmTimeoutError(f"timed out after {timeout:g}s talking to {url}") from exc
            raise FmConnectionError(f"cannot reach {url}: {reason}") from exc
        except OSError as exc:
            raise FmConnectionError(f"cannot reach {url}: {exc}") from exc
