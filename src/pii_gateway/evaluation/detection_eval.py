"""Runs an Analyzer over the synthetic corpus and aggregates the metrics."""

import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import reduce
from typing import Any

from pii_gateway.analyzer import Analyzer
from pii_gateway.evaluation.corpus import NEGATIVE_KINDS, Sample
from pii_gateway.evaluation.metrics import SpanCounts, count_type, flagged_negatives
from pii_gateway.evaluation.results import TIMING_DECIMALS
from pii_gateway.evaluation.stats import percentile


@dataclass(frozen=True, slots=True)
class DetectionReport:
    per_type: dict[str, SpanCounts]
    negatives_total: dict[str, int]
    negatives_flagged: dict[str, int]
    latency_ms: dict[str, float] = field(default_factory=dict)

    @property
    def overall(self) -> SpanCounts:
        """Micro-average over the evaluated entity types."""
        return reduce(SpanCounts.__add__, self.per_type.values(), SpanCounts())

    def as_dict(self) -> dict[str, Any]:
        return {
            "per_type": {label: counts.as_dict() for label, counts in self.per_type.items()},
            "overall": self.overall.as_dict(),
            "hard_negatives": {
                kind: {"total": total, "flagged": self.negatives_flagged.get(kind, 0)}
                for kind, total in self.negatives_total.items()
            },
            "analysis_latency_ms": self.latency_ms,
        }


def evaluate_detection(
    corpus: Sequence[Sample], analyzer: Analyzer, labels: Sequence[str]
) -> DetectionReport:
    """Score ``analyzer`` on ``corpus`` for the entity types in ``labels``."""
    totals = dict.fromkeys(labels, SpanCounts())
    negatives_total: Counter[str] = Counter()
    negatives_flagged: Counter[str] = Counter()
    durations = []
    for sample in corpus:
        started = time.perf_counter()
        predicted = analyzer.analyze(sample.text)
        durations.append((time.perf_counter() - started) * 1000)
        for label in labels:
            totals[label] = totals[label] + count_type(sample.entities, predicted, label)
        negatives_total.update(span.label for span in sample.negatives)
        negatives_flagged.update(flagged_negatives(sample.negatives, predicted))
    return DetectionReport(
        per_type=totals,
        negatives_total={kind: negatives_total[kind] for kind in NEGATIVE_KINDS},
        negatives_flagged=dict(negatives_flagged),
        latency_ms={
            "p50": round(percentile(durations, 50), TIMING_DECIMALS),
            "p95": round(percentile(durations, 95), TIMING_DECIMALS),
        },
    )
