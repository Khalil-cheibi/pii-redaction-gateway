"""Gateway overhead: the same request sent to a fake upstream directly and through the proxy.

Both paths run in-process (httpx ``MockTransport`` for the upstream, ``ASGITransport``
for the gateway), so the difference is the gateway's own work: body limit, validation,
detection, pseudonymisation, forwarding and restoration. Network and HTTP-server costs
are excluded on purpose; they depend on the deployment, not on this code.
"""

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from pii_gateway.config import Settings
from pii_gateway.evaluation.results import TIMING_DECIMALS
from pii_gateway.evaluation.stats import percentile
from pii_gateway.gateway.app import create_app
from pii_gateway.gateway.upstream import UpstreamClient

FAKE_UPSTREAM = "http://upstream.invalid/v1"
GATEWAY = "http://gateway.invalid"


@dataclass(frozen=True, slots=True)
class OverheadResult:
    label: str
    prompt_chars: int
    requests: int
    direct_ms: dict[str, float]
    gateway_ms: dict[str, float]
    overhead_ms: dict[str, float]

    def as_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "prompt_chars": self.prompt_chars,
            "requests": self.requests,
            "direct_ms": self.direct_ms,
            "gateway_ms": self.gateway_ms,
            "overhead_ms": self.overhead_ms,
        }


def echo_upstream(request: httpx.Request) -> httpx.Response:
    """Fake LLM: answers instantly with the last message, placeholders included."""
    body = json.loads(request.content)
    message = {"role": "assistant", "content": body["messages"][-1]["content"]}
    return httpx.Response(
        200,
        json={
            "id": "fake",
            "object": "chat.completion",
            "created": 0,
            "model": body["model"],
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        },
    )


async def measure_overhead(
    prompts: Mapping[str, str], *, requests: int, warmup: int
) -> list[OverheadResult]:
    """Paired measurements: each iteration times the direct call and the proxied call."""
    transport = httpx.MockTransport(echo_upstream)
    settings = Settings(upstream_base_url=FAKE_UPSTREAM)
    upstream = UpstreamClient.from_settings(settings, transport=transport)
    app = create_app(settings, upstream=upstream)
    try:
        async with (
            httpx.AsyncClient(transport=transport, base_url=FAKE_UPSTREAM) as direct,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=GATEWAY) as proxy,
        ):
            return [
                await _measure(direct, proxy, label, prompt, requests, warmup)
                for label, prompt in prompts.items()
            ]
    finally:
        await upstream.aclose()


async def _measure(
    direct: httpx.AsyncClient,
    proxy: httpx.AsyncClient,
    label: str,
    prompt: str,
    requests: int,
    warmup: int,
) -> OverheadResult:
    body = {"model": "fake-model", "messages": [{"role": "user", "content": prompt}]}
    direct_times, proxy_times = [], []
    for iteration in range(warmup + requests):
        # Alternate the order so that neither path always runs on a warmer cache.
        pair = [(direct, "chat/completions"), (proxy, "/v1/chat/completions")]
        timings = {}
        for client, path in pair if iteration % 2 == 0 else reversed(pair):
            started = time.perf_counter()
            response = await client.post(path, json=body)
            timings[path] = (time.perf_counter() - started) * 1000
            response.raise_for_status()
        if iteration >= warmup:
            direct_times.append(timings["chat/completions"])
            proxy_times.append(timings["/v1/chat/completions"])
    overheads = [p - d for p, d in zip(proxy_times, direct_times, strict=True)]
    return OverheadResult(
        label=label,
        prompt_chars=len(prompt),
        requests=requests,
        direct_ms=_summary(direct_times),
        gateway_ms=_summary(proxy_times),
        overhead_ms=_summary(overheads),
    )


def _summary(values: list[float]) -> dict[str, float]:
    return {
        "p50": round(percentile(values, 50), TIMING_DECIMALS),
        "p95": round(percentile(values, 95), TIMING_DECIMALS),
    }
