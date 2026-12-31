"""IBANs for Switzerland, Liechtenstein and EU/EEA countries, validated with mod-97."""

import re
from collections.abc import Iterator
from typing import Final

from pii_gateway.checksums import IBAN_LENGTHS, iban_is_valid
from pii_gateway.entities import Detection, EntityType

_SCORE: Final = 0.99
# Country code, check digits, then 10-30 alphanumerics, optionally separated by single
# spaces (print format) or dashes (hand-typed).
_CANDIDATE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2}\d{2}(?:[ -]?[A-Za-z0-9]){10,30}")
_SEPARATORS = re.compile(r"[ -]")


class IbanDetector:
    name = "iban"

    def detect(self, text: str) -> Iterator[Detection]:
        position = 0
        while (match := _CANDIDATE.search(text, position)) is not None:
            detection = self._validate(text, match.start(), match.group())
            if detection is None:
                # The candidate may have swallowed a real IBAN that starts later.
                position = match.start() + 1
                continue
            yield detection
            position = detection.end

    def _validate(self, text: str, start: int, candidate: str) -> Detection | None:
        length = IBAN_LENGTHS.get(candidate[:2].upper())
        if length is None:
            return None
        end = _end_after_n_alnum(candidate, length)
        if end is None:
            return None
        absolute_end = start + end
        if absolute_end < len(text) and text[absolute_end].isalnum():
            return None
        surface = candidate[:end]
        compact = _SEPARATORS.sub("", surface).upper()
        if not iban_is_valid(compact):
            return None
        return Detection(
            entity_type=EntityType.IBAN,
            start=start,
            end=absolute_end,
            score=_SCORE,
            detector=self.name,
            text=surface,
            normalised=compact,
        )


def _end_after_n_alnum(candidate: str, count: int) -> int | None:
    """Index just after the ``count``-th alphanumeric character, or None if too short."""
    seen = 0
    for index, char in enumerate(candidate):
        if char.isalnum():
            seen += 1
            if seen == count:
                return index + 1
    return None
