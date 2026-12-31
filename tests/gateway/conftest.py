import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from pii_gateway.config import Settings
from pii_gateway.gateway.app import create_app
from pii_gateway.gateway.upstream import UpstreamClient

UPSTREAM_URL = "http://upstream.test/v1"
Responder = Callable[[httpx.Request], httpx.Response]


@dataclass
class FakeUpstream:
    """Scriptable OpenAI-compatible upstream that records what it receives."""

    responder: Responder
    requests: list[httpx.Request] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responder(request)

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(request.content) for request in self.requests if request.content]


def completion(content: str, model: str = "test-model") -> dict[str, Any]:
    return {
        "id": "chatcmpl-1",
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
    }


def echo_responder(request: httpx.Request) -> httpx.Response:
    """Answers with the text of the last message, as a model asked to repeat it would."""
    body = json.loads(request.content)
    return httpx.Response(200, json=completion(f"Echo: {body['messages'][-1]['content']}"))


def chunk(content: str | None, finish_reason: str | None = None) -> dict[str, Any]:
    delta = {} if content is None else {"content": content}
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "test-model",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }


def sse_bytes(events: list[dict[str, Any] | str], done: bool = True) -> bytes:
    lines = [f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in events]
    return ("".join(lines) + ("data: [DONE]\n\n" if done else "")).encode()


def streamed_text(response: httpx.Response) -> tuple[str, list[str]]:
    """Concatenate the delta contents of an SSE response; also return the raw data lines."""
    data = [line[6:] for line in response.iter_lines() if line.startswith("data: ")]
    pieces = []
    for item in data:
        if item == "[DONE]":
            continue
        event = json.loads(item)
        pieces.extend(choice["delta"].get("content") or "" for choice in event.get("choices", []))
    return "".join(pieces), data


@pytest.fixture
def gateway() -> Iterator[Callable[..., tuple[TestClient, FakeUpstream]]]:
    """Factory: build a gateway in front of a FakeUpstream, with optional settings overrides."""
    clients: list[TestClient] = []

    def _build(
        responder: Responder = echo_responder, **overrides: Any
    ) -> tuple[TestClient, FakeUpstream]:
        settings = Settings(upstream_base_url=UPSTREAM_URL, **overrides)
        fake = FakeUpstream(responder)
        upstream = UpstreamClient.from_settings(settings, transport=httpx.MockTransport(fake))
        client = TestClient(create_app(settings, upstream=upstream))
        client.__enter__()
        clients.append(client)
        return client, fake

    yield _build
    for client in clients:
        client.__exit__(None, None, None)
