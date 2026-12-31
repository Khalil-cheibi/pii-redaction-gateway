"""Runs every detector over a text and resolves overlapping detections."""

from collections.abc import Iterable, Sequence
from typing import Final

from pii_gateway.detectors.base import Detector
from pii_gateway.entities import Detection

DEFAULT_MIN_SCORE = 0.5
_CLAIMED: Final = 1


def resolve_overlaps(detections: Iterable[Detection]) -> tuple[Detection, ...]:
    """Keep a set of non-overlapping detections, preferring confidence, then length.

    Greedy selection in priority order. When an IBAN validated by mod-97 (0.99) overlaps
    a phone number found inside its digits (0.75), the IBAN wins; when two detections are
    equally confident, the longer one covers more of the personal data.

    Characters taken by a kept detection are marked in a byte array, so each candidate
    costs one scan of its own span: the work grows with the number of detections and the
    text length, not with their product, even for tens of thousands of matches.
    """
    ranked = sorted(detections, key=lambda d: (-d.score, -d.length, d.start))
    if not ranked:
        return ()
    claimed = bytearray(max(d.end for d in ranked))
    kept: list[Detection] = []
    for candidate in ranked:
        if claimed.find(_CLAIMED, candidate.start, candidate.end) == -1:
            claimed[candidate.start : candidate.end] = bytes([_CLAIMED]) * candidate.length
            kept.append(candidate)
    return tuple(sorted(kept, key=lambda d: d.start))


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
