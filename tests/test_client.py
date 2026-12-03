"""Tests for the HTTP client, exercised against a loopback mock server."""

from __future__ import annotations

import socket

import pytest

from fmkit.client import (
    FmClient,
    FmConnectionError,
    FmContextOverflowError,
    FmGuardrailError,
    FmResponseError,
    FmTimeoutError,
    extract_text,
)
from fmkit.config import Config
from tests.mock_server import MockFmServer

MESSAGES = [{"role": "user", "content": "hello"}]


def make_client(server: MockFmServer, **overrides: object) -> FmClient:
    options: dict[str, object] = {
        "base_url": server.base_url,
        "model": "foundation",
        "api_key": None,
        "timeout": 5.0,
        "max_retries": 2,
    }
    options.update(overrides)
    return FmClient(Config(**options), sleep=lambda _seconds: None)  # type: ignore[arg-type]


def test_chat_returns_model_text(server: MockFmServer) -> None:
    server.reply = "feat: add frog counter"
    assert make_client(server).chat(MESSAGES) == "feat: add frog counter"


def test_request_body_matches_openai_chat_completions(server: MockFmServer) -> None:
    client = make_client(server)
    client.chat(MESSAGES, max_completion_tokens=128, temperature=0.2)

    request = server.last_request
    assert request["path"] == "/v1/chat/completions"
    payload = request["payload"]
    assert payload["model"] == "foundation"
    assert payload["messages"] == MESSAGES
    assert payload["stream"] is False
    assert payload["max_completion_tokens"] == 128
    assert "max_tokens" not in payload  # fm serve ignores the legacy field
    assert payload["temperature"] == 0.2
    assert request["headers"]["content-type"] == "application/json"
    assert "authorization" not in request["headers"]


def test_optional_sampling_fields_are_omitted(server: MockFmServer) -> None:
    make_client(server).chat(MESSAGES)
    payload = server.last_request["payload"]
    assert "max_completion_tokens" not in payload
    assert "max_tokens" not in payload
    assert "temperature" not in payload
    assert payload["stream"] is False


def test_api_key_is_sent_as_bearer_token(server: MockFmServer) -> None:
    make_client(server, api_key="sk-local-123").chat(MESSAGES)
    assert server.last_request["headers"]["authorization"] == "Bearer sk-local-123"


def test_model_override_per_call(server: MockFmServer) -> None:
    make_client(server).chat(MESSAGES, model="other-model")
    assert server.last_request["payload"]["model"] == "other-model"


def test_retries_transient_failures_then_succeeds() -> None:
    sleeps: list[float] = []
    with MockFmServer(failures=2, failure_status=429) as server:
        client = FmClient(
            Config(base_url=server.base_url, max_retries=2),
            sleep=sleeps.append,
        )
        assert client.chat(MESSAGES) == "mock reply"
        assert server.request_count == 3
    assert sleeps == [0.5, 1.0]  # exponential backoff between attempts


def test_retries_are_capped_by_max_retries() -> None:
    with MockFmServer(failures=5, failure_status=429) as server:
        client = FmClient(
            Config(base_url=server.base_url, max_retries=1),
            sleep=lambda _seconds: None,
        )
        with pytest.raises(FmResponseError) as excinfo:
            client.chat(MESSAGES)
        assert excinfo.value.status == 429
        assert server.request_count == 2


def test_http_500_is_a_guardrail_error_and_is_not_retried() -> None:
    with MockFmServer(failures=3, failure_status=500) as server:
        client = make_client(server)
        with pytest.raises(FmGuardrailError) as excinfo:
            client.chat(MESSAGES)
    assert excinfo.value.status == 500
    assert "guardrail" in str(excinfo.value)
    assert "not retried" in str(excinfo.value)
    assert server.request_count == 1


@pytest.mark.parametrize("status", [400, 500])
def test_context_overflow_is_reported_as_such(status: int) -> None:
    message = "The session's transcript exceeded the model's context size"
    with MockFmServer(failures=1, failure_status=status, error_message=message) as server:
        client = make_client(server)
        with pytest.raises(FmContextOverflowError) as excinfo:
            client.chat(MESSAGES)
    assert excinfo.value.status == status
    assert "context window" in str(excinfo.value)
    assert "Reduce the input" in str(excinfo.value)
    assert server.request_count == 1


def test_client_errors_are_not_retried() -> None:
    with MockFmServer(failures=3, failure_status=400) as server:
        client = make_client(server)
        with pytest.raises(FmResponseError) as excinfo:
            client.chat(MESSAGES)
        assert excinfo.value.status == 400
        assert "injected failure" in str(excinfo.value)
        assert server.request_count == 1


def test_retry_after_header_is_honoured() -> None:
    sleeps: list[float] = []
    with MockFmServer(failures=1, failure_status=429, retry_after="1") as server:
        client = FmClient(Config(base_url=server.base_url), sleep=sleeps.append)
        assert client.chat(MESSAGES) == "mock reply"
    assert sleeps == [1.0]


def test_structured_content_parts_are_joined(server: MockFmServer) -> None:
    server.content_is_list = True
    server.reply = "part one"
    assert make_client(server).chat(MESSAGES) == "part one"


def test_malformed_json_raises_response_error(server: MockFmServer) -> None:
    server.raw_body = b"not json at all"
    with pytest.raises(FmResponseError, match="not a JSON object|no choices"):
        make_client(server).chat(MESSAGES)


def test_empty_choices_raise_response_error(server: MockFmServer) -> None:
    server.raw_body = b'{"choices": []}'
    with pytest.raises(FmResponseError, match="no choices"):
        make_client(server).chat(MESSAGES)


def test_unreachable_endpoint_raises_connection_error() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    client = FmClient(
        Config(base_url=f"http://127.0.0.1:{port}/v1", max_retries=0),
        sleep=lambda _seconds: None,
    )
    with pytest.raises(FmConnectionError):
        client.chat(MESSAGES)


def test_slow_endpoint_raises_timeout_error() -> None:
    with MockFmServer(delay=1.0) as server:
        client = FmClient(
            Config(base_url=server.base_url, timeout=0.2, max_retries=0),
            sleep=lambda _seconds: None,
        )
        with pytest.raises(FmTimeoutError):
            client.chat(MESSAGES)


def test_empty_messages_are_rejected(server: MockFmServer) -> None:
    with pytest.raises(ValueError):
        make_client(server).chat([])
    assert server.request_count == 0


def test_injected_transport_can_fake_a_reply() -> None:
    calls: list[bytes] = []

    def transport(url: str, body: bytes, headers: object, timeout: float):
        calls.append(body)
        payload = b'{"choices":[{"message":{"content":"from transport"}}]}'
        return 200, payload, {}

    client = FmClient(Config(), transport=transport)  # type: ignore[arg-type]
    assert client.chat(MESSAGES) == "from transport"
    assert calls


@pytest.mark.parametrize(
    "payload",
    [
        {"choices": [{"message": {"content": "   "}}]},
        {"choices": [{"message": {}}]},
        {"choices": [{}]},
        {},
        [],
    ],
)
def test_extract_text_rejects_unusable_payloads(payload: object) -> None:
    with pytest.raises(FmResponseError):
        extract_text(payload)


def test_extract_text_strips_whitespace() -> None:
    payload = {"choices": [{"message": {"content": "\n  hi  \n"}}]}
    assert extract_text(payload) == "hi"
