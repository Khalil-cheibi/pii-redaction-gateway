"""Span-level precision / recall / F1, plus the privacy-oriented "masked" rate.

* exact match: a prediction is correct when type, start and end all equal a gold span;
* masked: a gold span counts as protected when *any* prediction overlaps it, whatever
  its type. A phone number labelled as an IBAN is wrong for F1 but still hidden from
  the LLM, which is what matters for data minimisation.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from pii_gateway.entities import Detection
from pii_gateway.evaluation.corpus import Span
from pii_gateway.evaluation.stats import ratio


@dataclass(frozen=True, slots=True)
class SpanCounts:
    support: int = 0
    predicted: int = 0
    exact: int = 0
    masked: int = 0

    def __add__(self, other: "SpanCounts") -> "SpanCounts":
        return SpanCounts(
            self.support + other.support,
            self.predicted + other.predicted,
            self.exact + other.exact,
            self.masked + other.masked,
        )

    @property
    def precision(self) -> float:
        return ratio(self.exact, self.predicted)

    @property
    def recall(self) -> float:
        return ratio(self.exact, self.support)

    @property
    def f1(self) -> float:
        total = self.precision + self.recall
        return 2 * self.precision * self.recall / total if total else 0.0

    @property
    def masked_rate(self) -> float:
        return ratio(self.masked, self.support)

    def as_dict(self) -> dict[str, float | int]:
        return {
            "support": self.support,
            "predicted": self.predicted,
            "exact_matches": self.exact,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
            "masked_rate": round(self.masked_rate, 4),
        }


def _overlaps(start: int, end: int, detection: Detection) -> bool:
    return detection.start < end and start < detection.end


def count_type(gold: Sequence[Span], predicted: Sequence[Detection], label: str) -> SpanCounts:
    """Counts for one entity type in one sample."""
    gold_spans = {(s.start, s.end) for s in gold if s.label == label}
    predicted_spans = {(d.start, d.end) for d in predicted if d.entity_type.value == label}
    masked = sum(any(_overlaps(start, end, d) for d in predicted) for start, end in gold_spans)
    return SpanCounts(
        support=len(gold_spans),
        predicted=len(predicted_spans),
        exact=len(gold_spans & predicted_spans),
        masked=masked,
    )


def flagged_negatives(negatives: Iterable[Span], predicted: Sequence[Detection]) -> list[str]:
    """Kinds of the hard negatives that some prediction overlaps (false alarms)."""
    return [s.label for s in negatives if any(_overlaps(s.start, s.end, d) for d in predicted)]
