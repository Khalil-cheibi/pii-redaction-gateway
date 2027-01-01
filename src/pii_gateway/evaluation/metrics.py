"""Span-level precision / recall / F1, plus the privacy-oriented "masked" rate.

* exact match: a prediction is correct when type, start and end all equal a gold span;
* masked: a gold span counts as protected when predictions, whatever their type, cover
  every one of its characters. A phone number labelled as an IBAN is wrong for F1 but
  still hidden from the LLM, which is what matters for data minimisation; a value that
  is only partly covered still leaks the rest, so it does not count.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from pii_gateway.entities import Detection
from pii_gateway.evaluation.corpus import Span
from pii_gateway.evaluation.stats import f1_score, ratio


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
        return f1_score(self.precision, self.recall)

    @property
    def masked_rate(self) -> float:
        return ratio(self.masked, self.support)

    def as_dict(self) -> dict[str, float | int]:
        """Every count, then the ratios rounded for readers of the JSON.

        The README renderer computes its ratios from the counts: printing these rounded
        ratios with fewer decimals would round them twice.
        """
        return {
            "support": self.support,
            "predicted": self.predicted,
            "exact_matches": self.exact,
            "masked": self.masked,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
            "masked_rate": round(self.masked_rate, 4),
        }


def _overlaps(start: int, end: int, detection: Detection) -> bool:
    return detection.start < end and start < detection.end


def _covered(start: int, end: int, predicted: Sequence[Detection]) -> bool:
    """True when the predictions together cover every character of ``[start, end)``."""
    reached = start
    for detection in sorted(predicted, key=lambda d: d.start):
        if detection.start > reached:
            break  # a gap: the character at ``reached`` is not covered
        reached = max(reached, detection.end)
        if reached >= end:
            return True
    return False


def count_type(gold: Sequence[Span], predicted: Sequence[Detection], label: str) -> SpanCounts:
    """Counts for one entity type in one sample."""
    gold_spans = {(s.start, s.end) for s in gold if s.label == label}
    predicted_spans = {(d.start, d.end) for d in predicted if d.entity_type.value == label}
    masked = sum(_covered(start, end, predicted) for start, end in gold_spans)
    return SpanCounts(
        support=len(gold_spans),
        predicted=len(predicted_spans),
        exact=len(gold_spans & predicted_spans),
        masked=masked,
    )


def flagged_negatives(negatives: Iterable[Span], predicted: Sequence[Detection]) -> list[str]:
    """Kinds of the hard negatives that some prediction overlaps (false alarms)."""
    return [s.label for s in negatives if any(_overlaps(s.start, s.end, d) for d in predicted)]
