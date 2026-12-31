import json
import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.gateway.conftest import FakeUpstream, completion

Gateway = Callable[..., tuple[TestClient, FakeUpstream]]
EMAIL = "anna.muster@example.com"
IBAN = "CH93 0076 2011 6238 5295 7"
PROMPT = f"Please confirm the refund to {IBAN} and notify {EMAIL}."


def _chat(content: Any, **extra: Any) -> dict[str, Any]:
    return {"model": "test-model", "messages": [{"role": "user", "content": content}], **extra}


def test_upstream_sees_placeholders_and_client_gets_originals(gateway: Gateway) -> None:
    client, upstream = gateway()
    response = client.post("/v1/chat/completions", json=_chat(PROMPT, temperature=0.2))

    assert response.status_code == 200
    [sent] = upstream.bodies
    assert sent["messages"][0]["content"] == (
        "Please confirm the refund to <IBAN_1> and notify <EMAIL_1>."
    )
    assert sent["temperature"] == 0.2  # unknown fields are forwarded untouched
    assert response.json()["choices"][0]["message"]["content"] == f"Echo: {PROMPT}"
    assert response.headers["x-request-id"]


def test_placeholders_are_consistent_across_messages(gateway: Gateway) -> None:
    client, upstream = gateway()
    body = {
        "model": "test-model",
        "messages": [
            {"role": "system", "content": f"The customer is {EMAIL}."},
            {"role": "user", "content": [{"type": "text", "text": f"Write to {EMAIL}"}]},
        ],
    }
    client.post("/v1/chat/completions", json=body)
    [sent] = upstream.bodies
    assert sent["messages"][0]["content"] == "The customer is <EMAIL_1>."
    assert sent["messages"][1]["content"] == [{"type": "text", "text": "Write to <EMAIL_1>"}]


def test_tool_call_arguments_are_pseudonymised_and_restored(gateway: Gateway) -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        payload = completion("")
        payload["choices"][0]["message"]["tool_calls"] = [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "send_mail", "arguments": '{"to": "<EMAIL_1>"}'},
            }
        ]
        return httpx.Response(200, json=payload)

    client, upstream = gateway(responder)
    history = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call_0",
                "type": "function",
                "function": {"name": "lookup", "arguments": json.dumps({"email": EMAIL})},
            }
        ],
    }
    body = {"model": "m", "messages": [{"role": "user", "content": "go"}, history]}
    response = client.post("/v1/chat/completions", json=body)

    sent_arguments = upstream.bodies[0]["messages"][1]["tool_calls"][0]["function"]["arguments"]
    assert EMAIL not in sent_arguments
    returned = response.json()["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
    assert json.loads(returned) == {"to": EMAIL}


def test_block_policy_rejects_before_anything_is_sent(gateway: Gateway) -> None:
    client, upstream = gateway()
    response = client.post("/v1/chat/completions", json=_chat("Card 4111 1111 1111 1111"))

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "pii_policy_blocked"
    assert "CARD" in error["message"]
    assert "4111" not in response.text
    assert upstream.requests == []


def test_request_size_limit(gateway: Gateway) -> None:
    client, upstream = gateway(max_request_bytes=200)
    response = client.post("/v1/chat/completions", json=_chat("x" * 500))
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"
    assert upstream.requests == []


@pytest.mark.parametrize(
    ("raw_body", "fragment"),
    [
        (b"{not json", "valid JSON"),
        (b"[1, 2]", "JSON object"),
        (json.dumps({"model": "m", "messages": []}).encode(), "messages"),
        (json.dumps({"messages": [{"role": "user", "content": "hi"}]}).encode(), "model"),
    ],
)
def test_invalid_requests_get_400(gateway: Gateway, raw_body: bytes, fragment: str) -> None:
    client, upstream = gateway()
    response = client.post(
        "/v1/chat/completions", content=raw_body, headers={"content-type": "application/json"}
    )
    assert response.status_code == 400
    assert fragment in response.json()["error"]["message"]
    assert upstream.requests == []


@pytest.mark.parametrize("flag", ["true", 1, "false"])
def test_stream_flag_must_be_a_json_boolean(gateway: Gateway, flag: object) -> None:
    # A coerced flag could make the gateway and the upstream disagree on streaming.
    client, upstream = gateway()
    response = client.post("/v1/chat/completions", json=_chat("hi", stream=flag))
    assert response.status_code == 400
    assert "stream" in response.json()["error"]["message"]
    assert upstream.requests == []


def _raise(error: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def responder(request: httpx.Request) -> httpx.Response:
        raise error

    return responder


@pytest.mark.parametrize(
    ("responder", "status", "code"),
    [
        (_raise(httpx.ConnectError("refused")), 502, "upstream_unavailable"),
        (_raise(httpx.ReadTimeout("slow")), 504, "upstream_timeout"),
        (lambda _: httpx.Response(500, text="boom"), 502, "upstream_http_500"),
        (lambda _: httpx.Response(200, text="<html>"), 502, "upstream_protocol_error"),
        (lambda _: httpx.Response(200, json=[1]), 502, "upstream_protocol_error"),
        (
            lambda _: httpx.Response(404, json={"error": {"message": "model 'x' not found"}}),
            404,
            "upstream_http_404",
        ),
    ],
)
def test_upstream_errors_are_mapped(
    gateway: Gateway, responder: Callable[[httpx.Request], httpx.Response], status: int, code: str
) -> None:
    client, _ = gateway(responder)
    response = client.post("/v1/chat/completions", json=_chat(PROMPT))
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


@pytest.mark.parametrize("upstream_status", [401, 403, 407])
def test_upstream_refusing_the_gateway_credentials_is_a_bad_gateway(
    gateway: Gateway, upstream_status: int, caplog: pytest.LogCaptureFixture
) -> None:
    # The client's own credentials are never forwarded, so this is the gateway's
    # configuration: a 401 would make OpenAI SDKs blame the client's key, and the
    # upstream's message can quote part of the gateway's key.
    refusal = {"error": {"message": "Incorrect API key provided: sk-...wxyz"}}
    client, _ = gateway(lambda _: httpx.Response(upstream_status, json=refusal))
    with caplog.at_level(logging.WARNING, logger="pii_gateway.gateway.upstream"):
        response = client.post("/v1/chat/completions", json=_chat("hi"))
    assert response.status_code == 502
    assert response.json()["error"]["code"] == f"upstream_http_{upstream_status}"
    assert "wxyz" not in response.text
    assert "wxyz" in caplog.text  # operators still see the upstream's explanation


def test_upstream_error_message_is_relayed_when_present(gateway: Gateway) -> None:
    client, _ = gateway(lambda _: httpx.Response(400, json={"error": "bad temperature"}))
    response = client.post("/v1/chat/completions", json=_chat("hi"))
    assert response.status_code == 400
    assert response.json()["error"]["message"] == "bad temperature"


def test_upstream_is_fixed_by_configuration_and_client_auth_is_not_forwarded(
    gateway: Gateway,
) -> None:
    client, upstream = gateway(upstream_api_key="upstream-secret")
    client.post(
        "/v1/chat/completions",
        json=_chat("hi", base_url="http://attacker.test"),
        headers={"Host": "attacker.test", "Authorization": "Bearer client-token"},
    )
    [request] = upstream.requests
    assert str(request.url) == "http://upstream.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer upstream-secret"


def test_models_passthrough_and_health(gateway: Gateway) -> None:
    models = {"object": "list", "data": [{"id": "qwen2.5:7b-instruct", "object": "model"}]}
    client, upstream = gateway(lambda _: httpx.Response(200, json=models))
    assert client.get("/v1/models").json() == models
    assert str(upstream.requests[0].url) == "http://upstream.test/v1/models"
    assert client.get("/health").json()["status"] == "ok"


def test_models_upstream_failure_is_mapped(gateway: Gateway) -> None:
    client, _ = gateway(_raise(httpx.ConnectError("refused")))
    assert client.get("/v1/models").status_code == 502


def test_audit_log_has_counts_but_no_personal_data(
    gateway: Gateway, caplog: pytest.LogCaptureFixture
) -> None:
    client, _ = gateway()
    # Every logger at DEBUG (root and, explicitly, the audit logger) to catch any leak.
    with caplog.at_level(logging.DEBUG), caplog.at_level(logging.DEBUG, logger="pii_gateway.audit"):
        client.post("/v1/chat/completions", json=_chat(PROMPT))
        client.post("/v1/chat/completions", json=_chat("Card 4111 1111 1111 1111"))

    audit = [json.loads(r.getMessage()) for r in caplog.records if r.name == "pii_gateway.audit"]
    assert [(a["outcome"], a["status"], a["entities"]) for a in audit] == [
        ("ok", 200, {"EMAIL": 1, "IBAN": 1}),
        ("blocked", 400, {"CARD": 1}),
    ]
    for secret in (EMAIL, IBAN, "4111"):
        assert secret not in caplog.text


def test_audit_keeps_model_and_counts_when_a_later_stage_fails(
    gateway: Gateway, caplog: pytest.LogCaptureFixture
) -> None:
    client, _ = gateway(_raise(httpx.ConnectError("refused")))
    with caplog.at_level(logging.INFO, logger="pii_gateway.audit"):
        client.post("/v1/chat/completions", json=_chat(PROMPT))
        client.post("/v1/chat/completions", json=_chat("Card 4111 1111 1111 1111"))

    audit = [json.loads(r.getMessage()) for r in caplog.records if r.name == "pii_gateway.audit"]
    assert [(a["outcome"], a["status"], a["model"], a["entities"]) for a in audit] == [
        ("upstream_error", 502, "test-model", {"EMAIL": 1, "IBAN": 1}),
        ("blocked", 400, "test-model", {"CARD": 1}),
    ]


def test_unexpected_message_shapes_are_forwarded_unchanged(gateway: Gateway) -> None:
    client, upstream = gateway()
    body = {
        "model": "m",
        "messages": [
            {"role": "assistant", "content": None, "tool_calls": {"not": "a list"}},
            {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x"}}]},
            {"role": "user", "content": f"mail {EMAIL}"},
        ],
    }
    response = client.post("/v1/chat/completions", json=body)
    sent = upstream.bodies[0]["messages"]
    assert sent[0]["tool_calls"] == {"not": "a list"}
    assert sent[1] == body["messages"][1]
    assert sent[2]["content"] == "mail <EMAIL_1>"
    assert response.status_code == 200
