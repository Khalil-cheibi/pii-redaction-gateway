import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from pii_gateway.gateway.app import _relay
from pii_gateway.gateway.audit import AuditTrail
from tests.gateway.conftest import FakeUpstream, chunk, sse_bytes, streamed_text

Gateway = Callable[..., tuple[TestClient, FakeUpstream]]
EMAIL = "anna.muster@example.com"
PHONE = "+41 22 123 45 67"
PROMPT = f"Mail {EMAIL} or call {PHONE}."


def _stream_body(content: str = PROMPT) -> dict[str, Any]:
    return {"model": "m", "stream": True, "messages": [{"role": "user", "content": content}]}


def _echo_in_fragments(size: int) -> Callable[[httpx.Request], httpx.Response]:
    """Streams back the pseudonymised prompt in fragments of ``size`` characters."""

    def responder(request: httpx.Request) -> httpx.Response:
        text = json.loads(request.content)["messages"][-1]["content"]
        pieces = [text[i : i + size] for i in range(0, len(text), size)]
        events = [chunk(piece) for piece in pieces] + [chunk(None, "stop")]
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=sse_bytes(events)
        )

    return responder


def test_placeholders_split_across_events_are_restored(gateway: Gateway) -> None:
    for size in (1, 2, 3, 5, 7):
        client, upstream = gateway(_echo_in_fragments(size))
        with client.stream("POST", "/v1/chat/completions", json=_stream_body()) as response:
            text, data = streamed_text(response)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert text == PROMPT, size
        assert data[-1] == "[DONE]"
        assert EMAIL not in upstream.bodies[0]["messages"][0]["content"]


def test_lines_split_across_network_chunks_are_reassembled(gateway: Gateway) -> None:
    payload = sse_bytes([chunk("Hello <EMA"), chunk("IL_1>!"), chunk(None, "stop")])

    async def byte_chunks() -> AsyncIterator[bytes]:
        for start in range(0, len(payload), 7):
            yield payload[start : start + 7]

    client, _ = gateway(lambda _: httpx.Response(200, content=byte_chunks()))
    with client.stream("POST", "/v1/chat/completions", json=_stream_body()) as response:
        text, _ = streamed_text(response)
    assert text == f"Hello {EMAIL}!"


def test_pending_text_is_flushed_when_upstream_omits_finish_and_done(gateway: Gateway) -> None:
    events = [chunk("Bye <EMAIL_1"), chunk(">"), chunk(" <EMAIL_")]
    client, _ = gateway(lambda _: httpx.Response(200, content=sse_bytes(events, done=False)))
    with client.stream("POST", "/v1/chat/completions", json=_stream_body()) as response:
        text, data = streamed_text(response)
    assert text == f"Bye {EMAIL} <EMAIL_"
    assert data[-1] == "[DONE]"


def test_non_json_events_and_comments_are_tolerated(gateway: Gateway) -> None:
    body = b": keep-alive\n\n" + sse_bytes(["not-json", chunk("ok <EMAIL_1>"), chunk(None, "stop")])
    client, _ = gateway(lambda _: httpx.Response(200, content=body))
    with client.stream("POST", "/v1/chat/completions", json=_stream_body()) as response:
        lines = [line for line in response.iter_lines() if line.startswith("data: ")]
    assert lines[0] == "data: not-json"
    assert EMAIL in lines[1]


def test_choices_with_a_malformed_index_are_relayed_unchanged(gateway: Gateway) -> None:
    odd = chunk("<EMAIL_1>")
    odd["choices"][0]["index"] = [0]  # unhashable: cannot key a per-choice restorer
    body = sse_bytes([odd, chunk("ok <EMAIL_1>"), chunk(None, "stop")])
    client, _ = gateway(lambda _: httpx.Response(200, content=body))
    with client.stream("POST", "/v1/chat/completions", json=_stream_body()) as response:
        data = [line[6:] for line in response.iter_lines() if line.startswith("data: ")]
    assert json.loads(data[0])["choices"][0] == odd["choices"][0]
    assert json.loads(data[1])["choices"][0]["delta"]["content"] == f"ok {EMAIL}"
    assert data[-1] == "[DONE]"


def test_upstream_error_before_streaming_is_a_json_error(gateway: Gateway) -> None:
    client, _ = gateway(lambda _: httpx.Response(503, json={"error": {"message": "overloaded"}}))
    response = client.post("/v1/chat/completions", json=_stream_body())
    assert response.status_code == 502
    assert response.json()["error"]["message"] == "overloaded"


def test_mid_stream_failure_ends_with_an_error_event(gateway: Gateway) -> None:
    async def broken() -> AsyncIterator[bytes]:
        yield sse_bytes([chunk("partial ")], done=False)
        raise httpx.ReadError("connection reset")

    client, _ = gateway(lambda _: httpx.Response(200, content=broken()))
    with client.stream("POST", "/v1/chat/completions", json=_stream_body()) as response:
        data = [line[6:] for line in response.iter_lines() if line.startswith("data: ")]
    assert json.loads(data[0])["choices"][0]["delta"]["content"] == "partial "
    assert json.loads(data[-1])["error"]["code"] == "upstream_stream_error"


def test_undecodable_stream_ends_with_an_error_event_and_is_audited(
    gateway: Gateway, caplog: pytest.LogCaptureFixture
) -> None:
    # httpx.DecodingError is a RequestError but not a TransportError.
    async def not_gzip() -> AsyncIterator[bytes]:
        yield b"this body claims to be gzip"

    gzip_header = {"content-encoding": "gzip"}
    client, _ = gateway(lambda _: httpx.Response(200, headers=gzip_header, content=not_gzip()))
    with (
        caplog.at_level(logging.INFO, logger="pii_gateway.audit"),
        client.stream("POST", "/v1/chat/completions", json=_stream_body()) as response,
    ):
        data = [line[6:] for line in response.iter_lines() if line.startswith("data: ")]
    assert json.loads(data[-1])["error"]["code"] == "upstream_stream_error"
    assert _audit_outcomes(caplog) == ["stream_error"]


def test_unexpected_stream_failure_is_audited_as_an_error(
    gateway: Gateway, caplog: pytest.LogCaptureFixture
) -> None:
    async def failing() -> AsyncIterator[bytes]:
        yield sse_bytes([chunk("partial ")], done=False)
        raise RuntimeError("bug in the relay")

    client, _ = gateway(lambda _: httpx.Response(200, content=failing()))
    with (
        caplog.at_level(logging.INFO, logger="pii_gateway.audit"),
        pytest.raises(RuntimeError),
        client.stream("POST", "/v1/chat/completions", json=_stream_body()) as response,
    ):
        list(response.iter_lines())
    assert _audit_outcomes(caplog) == ["error"]


def test_error_body_read_failure_before_streaming_is_mapped(gateway: Gateway) -> None:
    async def stalled() -> AsyncIterator[bytes]:
        raise httpx.ReadTimeout("error body never arrived")
        yield b""  # pragma: no cover - makes this an async generator

    client, _ = gateway(lambda _: httpx.Response(503, content=stalled()))
    response = client.post("/v1/chat/completions", json=_stream_body())
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "upstream_timeout"


def test_client_disconnect_is_audited_as_such(caplog: pytest.LogCaptureFixture) -> None:
    async def upstream_body() -> AsyncIterator[bytes]:
        yield sse_bytes([chunk("first ")], done=False)
        yield sse_bytes([chunk("second")])

    async def client_leaves_after_the_first_event() -> None:
        trail = AuditTrail(endpoint="chat.completions")
        relay = _relay(httpx.Response(200, content=upstream_body()), {}, trail)
        await anext(relay)
        await relay.aclose()  # what the server does when the client goes away

    with caplog.at_level(logging.INFO, logger="pii_gateway.audit"):
        asyncio.run(client_leaves_after_the_first_event())
    assert _audit_outcomes(caplog) == ["client_disconnected"]


def _audit_outcomes(caplog: pytest.LogCaptureFixture) -> list[str]:
    records = [r for r in caplog.records if r.name == "pii_gateway.audit"]
    return [json.loads(record.getMessage())["outcome"] for record in records]


def test_streaming_respects_the_block_policy(gateway: Gateway) -> None:
    client, upstream = gateway(_echo_in_fragments(4))
    response = client.post("/v1/chat/completions", json=_stream_body("4111 1111 1111 1111"))
    assert response.status_code == 400
    assert upstream.requests == []
