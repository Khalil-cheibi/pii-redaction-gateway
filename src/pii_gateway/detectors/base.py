"""The Detector protocol and small helpers shared by the built-in detectors."""

import re
from collections.abc import Iterable, Iterator
from typing import Final, Protocol

from pii_gateway.entities import Detection

MAX_SCORE: Final = 0.99


class Detector(Protocol):
    """Anything that finds personal data in a text. Plugins implement the same protocol."""

    @property
    def name(self) -> str: ...

    def detect(self, text: str) -> Iterator[Detection]: ...


def keyword_pattern(keywords: Iterable[str]) -> re.Pattern[str]:
    """Compile a case-insensitive pattern matching any keyword as a whole word."""
    alternatives = "|".join(re.escape(word) for word in sorted(keywords, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)", re.IGNORECASE)


def has_context(text: str, start: int, pattern: re.Pattern[str], window: int) -> bool:
    """Return True if ``pattern`` occurs within ``window`` characters before ``start``."""
    return pattern.search(text, max(0, start - window), start) is not None


def boosted(score: float, boost: float) -> float:
    """Raise a confidence score without ever reaching certainty."""
    return min(MAX_SCORE, score + boost)
