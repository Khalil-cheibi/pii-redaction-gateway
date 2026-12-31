import asyncio

import httpx
import pytest

from pii_gateway.analyzer import Analyzer
from pii_gateway.detectors import default_detectors
from pii_gateway.entities import EntityType
from pii_gateway.evaluation.corpus import generate_corpus
from pii_gateway.evaluation.detection_eval import evaluate_detection
from pii_gateway.evaluation.e2e import run_end_to_end
from pii_gateway.evaluation.latency import echo_upstream, measure_overhead

LABELS = [entity.value for entity in EntityType if entity is not EntityType.PERSON]


def test_detection_report_structure_and_micro_average() -> None:
    corpus = generate_corpus(80, seed=3)
    report = evaluate_detection(corpus, Analyzer(default_detectors()), LABELS)
    as_dict = report.as_dict()

    assert set(as_dict["per_type"]) == set(LABELS)
    assert report.overall.support == sum(c.support for c in report.per_type.values())
    assert as_dict["overall"]["recall"] > 0.9  # sanity check, not a benchmark
    assert set(as_dict["hard_negatives"]) >= {"ORDER", "TIMESTAMP", "QRREF"}
    assert as_dict["analysis_latency_ms"]["p95"] >= as_dict["analysis_latency_ms"]["p50"] > 0


def test_overhead_benchmark_returns_paired_percentiles() -> None:
    prompts = {"short": "Mail anna.muster@example.com", "plain": "no personal data here"}
    results = asyncio.run(measure_overhead(prompts, requests=5, warmup=1))
    assert [r.label for r in results] == ["short", "plain"]
    for result in results:
        assert result.requests == 5
        assert result.gateway_ms["p50"] > 0
        assert set(result.as_dict()["overhead_ms"]) == {"p50", "p95"}


def _fake_llm(status: int = 200, delay_s: float = 0.0) -> httpx.MockTransport:
    """Stands in for Ollama: repeats the prompt, so placeholders come back intact."""

    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(delay_s)
        if status != 200:
            return httpx.Response(status, json={"error": {"message": "down"}})
        return echo_upstream(request)

    return httpx.MockTransport(handler)


def test_end_to_end_with_a_fake_llm_reports_no_leak() -> None:
    samples = [s for s in generate_corpus(60, seed=4) if s.entities][:12]
    report = asyncio.run(
        run_end_to_end(samples, base_url="http://llm.test/v1", model="fake", transport=_fake_llm())
    ).as_dict()

    card_samples = sum(any(e.label == "CARD" for e in s.entities) for s in samples)
    assert report["blocked_by_policy"] == card_samples
    assert report["answered"] == len(samples) - card_samples
    assert report["leaked_values"] == 0
    assert report["placeholder_fidelity"] == 1.0
    assert report["values_restored_in_answer"] == report["protected_values"] > 0
    assert report["names_sent_in_clear"] > 0  # the name plugin is off by default


@pytest.mark.parametrize("status", [500, 400, 404])
def test_end_to_end_counts_upstream_failures_and_never_as_policy_blocks(status: int) -> None:
    # The gateway relays the upstream's 4xx; only its own pii_policy_blocked is a block.
    corpus = generate_corpus(40, seed=4)
    samples = [s for s in corpus if s.entities and all(e.label != "CARD" for e in s.entities)][:2]
    report = asyncio.run(
        run_end_to_end(
            samples, base_url="http://llm.test/v1", model="fake", transport=_fake_llm(status)
        )
    )
    assert (report.failed, report.blocked, report.answered) == (len(samples), 0, 0)


def test_end_to_end_latency_covers_only_prompts_that_reached_the_llm() -> None:
    corpus = generate_corpus(200, seed=4)
    answered = [s for s in corpus if s.entities and all(e.label != "CARD" for e in s.entities)]
    blocked = [s for s in corpus if any(e.label == "CARD" for e in s.entities)]
    model_delay_ms = 50
    report = asyncio.run(
        run_end_to_end(
            [answered[0], *blocked[:3]],
            base_url="http://llm.test/v1",
            model="fake",
            transport=_fake_llm(delay_s=model_delay_ms / 1000),
        )
    )
    assert (report.answered, report.blocked) == (1, 3)
    # Blocked requests never wait for the model; counting them would halve the median.
    assert report.latency_ms["p50"] >= model_delay_ms
