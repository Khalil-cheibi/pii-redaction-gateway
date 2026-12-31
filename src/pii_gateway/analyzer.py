"""Runs every detector over a text and resolves overlapping detections."""

from bisect import bisect_left
from collections.abc import Iterable, Sequence

from pii_gateway.detectors.base import Detector
from pii_gateway.entities import Detection

DEFAULT_MIN_SCORE = 0.5


def resolve_overlaps(detections: Iterable[Detection]) -> tuple[Detection, ...]:
    """Keep a set of non-overlapping detections, preferring confidence, then length.

    Greedy selection in priority order. When an IBAN validated by mod-97 (0.99) overlaps
    a phone number found inside its digits (0.75), the IBAN wins; when two detections are
    equally confident, the longer one covers more of the personal data.

    The kept spans are disjoint and sorted by start, so a candidate only has to be
    compared with its two neighbours (binary search): a request with tens of thousands
    of detections stays fast instead of quadratic.
    """
    ranked = sorted(detections, key=lambda d: (-d.score, -d.length, d.start))
    starts: list[int] = []
    kept: list[Detection] = []
    for candidate in ranked:
        index = bisect_left(starts, candidate.start)
        overlaps_previous = index > 0 and kept[index - 1].end > candidate.start
        overlaps_next = index < len(kept) and kept[index].start < candidate.end
        if not (overlaps_previous or overlaps_next):
            starts.insert(index, candidate.start)
            kept.insert(index, candidate)
    return tuple(kept)


class Analyzer:
    """Combines detectors; detections below ``min_score`` are discarded before resolution."""

    def __init__(
        self, detectors: Sequence[Detector], *, min_score: float = DEFAULT_MIN_SCORE
    ) -> None:
        if not 0.0 <= min_score <= 1.0:
            msg = f"min_score must be within [0, 1], got {min_score}"
            raise ValueError(msg)
        self._detectors = tuple(detectors)
        self._min_score = min_score

    @property
    def detector_names(self) -> tuple[str, ...]:
        return tuple(detector.name for detector in self._detectors)

    def analyze(self, text: str) -> tuple[Detection, ...]:
        candidates = (
            detection
            for detector in self._detectors
            for detection in detector.detect(text)
            if detection.score >= self._min_score
        )
        return resolve_overlaps(candidates)
