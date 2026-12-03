"""A tiny in-process mock of an OpenAI-compatible chat-completions server.

Tests must never touch the network, so they talk to this loopback server
instead. It records every request so assertions can look at the wire payload
(model, ``stream`` flag, auth header, truncation, ...).
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

CHAT_PATH = "/v1/chat/completions"
MODELS_PATH = "/v1/models"


def completion_payload(
    text: str,
    *,
    model: str = "foundation",
    content_is_list: bool = False,
) -> dict[str, Any]:
    content: Any = [{"type": "text", "text": text}] if content_is_list else text
    return {
        "id": "chatcmpl-mock",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


class MockFmServer:
    """Context manager that serves ``POST /v1/chat/completions`` on loopback.

    Parameters
    ----------
    reply:
        Text placed in ``choices[0].message.content``.
    failures:
        How many requests to answer with ``failure_status`` before succeeding.
    failure_status:
        HTTP status used for those injected failures.
    delay:
        Seconds to sleep before answering (used to exercise timeouts).
    retry_after:
        Value for the ``Retry-After`` header on injected failures.
    raw_body:
        When set, sent verbatim instead of the normal JSON body.
    """

    def __init__(
        self,
        *,
        reply: str = "mock reply",
        replies: Sequence[str] | None = None,
        failures: int = 0,
        failure_status: int = 500,
        error_message: str = "injected failure",
        delay: float = 0.0,
        retry_after: str | None = None,
        raw_body: bytes | None = None,
        content_is_list: bool = False,
        model: str = "foundation",
    ) -> None:
        self.reply = reply
        self.replies = list(replies) if replies is not None else None
        self.failures = failures
        self.failure_status = failure_status
        self.error_message = error_message
        self.delay = delay
        self.retry_after = retry_after
        self.raw_body = raw_body
        self.content_is_list = content_is_list
        self.model = model
        self.requests: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # -- lifecycle ----------------------------------------------------------
    def start(self) -> MockFmServer:
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"
            server_version = "MockFm/1.0"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - http.server API
                return

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                if self.path == MODELS_PATH:
                    server._write_json(
                        self,
                        200,
                        {"object": "list", "data": [{"id": server.model, "object": "model"}]},
                    )
                else:
                    server._write_json(self, 404, {"error": {"message": "not found"}})

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    payload = json.loads(raw.decode("utf-8")) if raw else {}
                except (UnicodeDecodeError, json.JSONDecodeError):
                    payload = None

                with server._lock:
                    server.requests.append(
                        {
                            "path": self.path,
                            "payload": payload,
                            "headers": {k.lower(): v for k, v in self.headers.items()},
                            "raw": raw,
                        }
                    )
                    failing = server.failures > 0
                    if failing:
                        server.failures -= 1

                if server.delay:
                    time.sleep(server.delay)

                if self.path != CHAT_PATH:
                    server._write_json(self, 404, {"error": {"message": "unknown path"}})
                    return

                if failing:
                    headers = {}
                    if server.retry_after is not None:
                        headers["Retry-After"] = server.retry_after
                    server._write_json(
                        self,
                        server.failure_status,
                        {"error": {"message": server.error_message, "type": "mock_error"}},
                        extra_headers=headers,
                    )
                    return

                if server.raw_body is not None:
                    server._write_bytes(self, 200, server.raw_body)
                    return

                reply = server.reply
                if server.replies:
                    index = min(len(server.requests) - 1, len(server.replies) - 1)
                    reply = server.replies[index]

                server._write_json(
                    self,
                    200,
                    completion_payload(
                        reply,
                        model=server.model,
                        content_is_list=server.content_is_list,
                    ),
                )

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def __enter__(self) -> MockFmServer:
        return self.start()

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    # -- helpers ------------------------------------------------------------
    @property
    def port(self) -> int:
        assert self._httpd is not None, "server is not running"
        return self._httpd.server_port

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    @property
    def request_count(self) -> int:
        return len(self.requests)

    @property
    def last_request(self) -> dict[str, Any]:
        assert self.requests, "no request was recorded"
        return self.requests[-1]

    def _write_json(
        self,
        handler: BaseHTTPRequestHandler,
        status: int,
        body: dict[str, Any],
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self._write_bytes(handler, status, json.dumps(body).encode("utf-8"), extra_headers)

    def _write_bytes(
        self,
        handler: BaseHTTPRequestHandler,
        status: int,
        body: bytes,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        try:
            handler.send_response(status)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Content-Length", str(len(body)))
            for key, value in (extra_headers or {}).items():
                handler.send_header(key, value)
            handler.end_headers()
            handler.wfile.write(body)
        except OSError:
            # The client may have given up already (timeout tests).
            pass
