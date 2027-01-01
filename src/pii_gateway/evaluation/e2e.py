"""End-to-end check through a real OpenAI-compatible LLM (Ollama by default).

For each prompt the gateway runs in-process in front of the real upstream, and a
recording transport keeps what was actually sent upstream and what came back. This
measures what the unit tests cannot: whether personal data leaked to the LLM, whether
the model kept the placeholders intact, and whether the client got the values back.
"""

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from pii_gateway.config import Settings
from pii_gateway.entities import EntityType
from pii_gateway.evaluation.corpus import Sample
from pii_gateway.evaluation.results import LLM_LATENCY_DECIMALS
from pii_gateway.evaluation.stats import percentile, ratio
from pii_gateway.gateway.app import create_app
from pii_gateway.gateway.responses import POLICY_BLOCKED_CODE
from pii_gateway.gateway.upstream import UpstreamClient
from pii_gateway.placeholders import PLACEHOLDER

INSTRUCTION = (
    "Answer the customer message below in its own language, in at most three sentences. "
    "Repeat every identifier exactly as written (names, e-mail addresses, phone numbers, "
    "account, insurance and reference numbers), including any token in angle brackets.\n\n"
    "Message: "
)
_DROPPED_HEADERS = ("content-encoding", "content-length", "transfer-encoding")


class RecordingTransport(httpx.AsyncBaseTransport):
    """Wraps a transport and keeps (request body, response body) pairs."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner
        self.exchanges: list[tuple[bytes, bytes]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        content = await response.aread()
        self.exchanges.append((request.content, content))
        headers = [(k, v) for k, v in response.headers.items() if k not in _DROPPED_HEADERS]
        return httpx.Response(response.status_code, headers=headers, content=content)

    async def aclose(self) -> None:
        await self._inner.aclose()


@dataclass(frozen=True, slots=True)
class EndToEndReport:
    prompts: int
    answered: int
    blocked: int
    failed: int
    protected_values: int
    leaked_values: int
    names_sent_in_clear: int
    placeholders_sent: int
    placeholders_returned: int
    values_restored: int
    latency_ms: dict[str, float]

    def as_dict(self) -> dict[str, Any]:
        return {
            "prompts": self.prompts,
            "answered": self.answered,
            "blocked_by_policy": self.blocked,
            "failed": self.failed,
            "protected_values": self.protected_values,
            "leaked_values": self.leaked_values,
            "leak_rate": round(ratio(self.leaked_values, self.protected_values), 4),
            "names_sent_in_clear": self.names_sent_in_clear,
            "placeholders_sent": self.placeholders_sent,
            "placeholders_returned_intact": self.placeholders_returned,
            "placeholder_fidelity": round(
                ratio(self.placeholders_returned, self.placeholders_sent), 4
            ),
            "values_restored_in_answer": self.values_restored,
            "latency_ms": self.latency_ms,
        }


@dataclass(frozen=True, slots=True)
class _Outcome:
    status: str  # "answered" | "blocked" | "failed"
    protected: int = 0
    leaked: int = 0
    names_in_clear: int = 0
    placeholders_sent: int = 0
    placeholders_returned: int = 0
    restored: int = 0


async def run_end_to_end(
    samples: Sequence[Sample],
    *,
    base_url: str,
    model: str,
    timeout_s: float = 120.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> EndToEndReport:
    """Send each sample through the gateway to the LLM at ``base_url``."""
    recorder = RecordingTransport(transport or httpx.AsyncHTTPTransport())
    settings = Settings(upstream_base_url=base_url, read_timeout_s=timeout_s)
    upstream = UpstreamClient.from_settings(settings, transport=recorder)
    app = create_app(settings, upstream=upstream)
    outcomes, durations = [], []
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://gateway.invalid",
            timeout=timeout_s,
        ) as client:
            for sample in samples:
                started = time.perf_counter()
                outcomes.append(await _one(client, recorder, sample, model))
                durations.append((time.perf_counter() - started) * 1000)
    finally:
        await upstream.aclose()
    return _aggregate(outcomes, durations)


async def _one(
    client: httpx.AsyncClient, recorder: RecordingTransport, sample: Sample, model: str
) -> _Outcome:
    body = {
        "model": model,
        "temperature": 0,
        "max_tokens": 200,
        "messages": [{"role": "user", "content": INSTRUCTION + sample.text}],
    }
    response = await client.post("/v1/chat/completions", json=body)
    if response.status_code != httpx.codes.OK:
        # The gateway relays the upstream's own 4xx errors: only its policy code is a block.
        blocked = _error_code(response) == POLICY_BLOCKED_CODE
        return _Outcome("blocked" if blocked else "failed")
    # Parse both bodies: JSON encoders may escape "<" (Go's encoder writes \u003c).
    sent_body, upstream_body = (json.loads(part) for part in recorder.exchanges[-1])
    sent = "\n".join(str(m.get("content")) for m in sent_body["messages"])
    raw_answer = _answer_text(upstream_body)
    answer = _answer_text(response.json())
    protected = [(kind, value) for kind, value in sample.values() if kind is not EntityType.PERSON]
    placeholders = set(PLACEHOLDER.findall(sent))
    return _Outcome(
        status="answered",
        protected=len(protected),
        leaked=sum(value in sent for _, value in protected),
        names_in_clear=sum(
            value in sent for kind, value in sample.values() if kind is EntityType.PERSON
        ),
        placeholders_sent=len(placeholders),
        placeholders_returned=sum(token in raw_answer for token in placeholders),
        restored=sum(value in answer for _, value in protected),
    )


def _answer_text(payload: dict[str, Any]) -> str:
    return str(payload["choices"][0]["message"].get("content") or "")


def _error_code(response: httpx.Response) -> object:
    try:
        payload = response.json()
    except ValueError:  # not JSON at all
        return None
    error = payload.get("error") if isinstance(payload, dict) else None
    return error.get("code") if isinstance(error, dict) else None


def _aggregate(outcomes: Sequence[_Outcome], durations: Sequence[float]) -> EndToEndReport:
    answered = [o for o in outcomes if o.status == "answered"]
    # Blocked and failed requests never got an answer from the model: their timings
    # would describe the gateway's refusal or an error, not a round trip.
    latencies = [
        duration
        for outcome, duration in zip(outcomes, durations, strict=True)
        if outcome.status == "answered"
    ]
    return EndToEndReport(
        prompts=len(outcomes),
        answered=len(answered),
        blocked=sum(o.status == "blocked" for o in outcomes),
        failed=sum(o.status == "failed" for o in outcomes),
        protected_values=sum(o.protected for o in answered),
        leaked_values=sum(o.leaked for o in answered),
        names_sent_in_clear=sum(o.names_in_clear for o in answered),
        placeholders_sent=sum(o.placeholders_sent for o in answered),
        placeholders_returned=sum(o.placeholders_returned for o in answered),
        values_restored=sum(o.restored for o in answered),
        latency_ms={
            "p50": round(percentile(latencies, 50), LLM_LATENCY_DECIMALS) if latencies else 0.0,
            "p95": round(percentile(latencies, 95), LLM_LATENCY_DECIMALS) if latencies else 0.0,
        },
    )
