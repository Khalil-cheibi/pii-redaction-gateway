"""Needs a local Ollama with the model below. Run with: uv run pytest -m integration --no-cov"""

import asyncio
import os

import pytest

from pii_gateway.evaluation.corpus import generate_corpus
from pii_gateway.evaluation.e2e import run_end_to_end

BASE_URL = os.environ.get("PII_GATEWAY_EVAL_BASE_URL", "http://localhost:11434/v1")
MODEL = os.environ.get("PII_GATEWAY_EVAL_MODEL", "qwen2.5:7b-instruct")


@pytest.mark.integration
def test_round_trip_through_a_real_model_does_not_leak() -> None:
    corpus = generate_corpus(40, seed=11)
    samples = [s for s in corpus if s.entities and all(e.label != "CARD" for e in s.entities)][:1]
    report = asyncio.run(run_end_to_end(samples, base_url=BASE_URL, model=MODEL))
    assert report.answered == 1
    assert report.leaked_values == 0
    assert report.placeholders_sent > 0
