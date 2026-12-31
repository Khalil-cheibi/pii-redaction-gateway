"""Phone numbers, validated with Google's libphonenumber metadata (``phonenumbers``).

National formats are tried for each configured region (Switzerland first), and
numbers written in international format (+41 ..., 0041 ...) are found by any of them.
``Leniency.VALID`` rejects numbers that are not assigned in the numbering plan and
national numbers written without their trunk prefix, which filters out most
timestamps and reference numbers.
"""

from collections.abc import Iterator, Sequence
from typing import Final

import phonenumbers
from phonenumbers import Leniency, PhoneNumberFormat, PhoneNumberMatcher

from pii_gateway.detectors.base import boosted, has_context, keyword_pattern
from pii_gateway.entities import Detection, EntityType

DEFAULT_REGIONS: Final = ("CH", "FR", "DE", "IT")
_INTERNATIONAL_SCORE: Final = 0.9
_NATIONAL_SCORE: Final = 0.75
_CONTEXT_BOOST: Final = 0.09
_CONTEXT_WINDOW: Final = 24
_CONTEXT = keyword_pattern(
    [
        "tel", "tel.", "tél", "tél.", "phone", "telephone", "téléphone", "telefon",
        "telefono", "mobile", "mobil", "natel", "portable", "cellulare", "handy", "fax",
        "call", "appelez", "anrufen", "chiama",
    ]
)  # fmt: skip


class PhoneDetector:
    name = "phone"

    def __init__(self, regions: Sequence[str] = DEFAULT_REGIONS) -> None:
        supported = phonenumbers.SUPPORTED_REGIONS
        unknown = [region for region in regions if region not in supported]
        if unknown or not regions:
            msg = f"unsupported phone region(s): {unknown or 'none given'}"
            raise ValueError(msg)
        self._regions = tuple(regions)

    def detect(self, text: str) -> Iterator[Detection]:
        seen: set[tuple[int, int]] = set()
        for region in self._regions:
            for match in PhoneNumberMatcher(text, region, leniency=Leniency.VALID):
                if (match.start, match.end) in seen:
                    continue
                seen.add((match.start, match.end))
                yield self._to_detection(text, match)

    def _to_detection(self, text: str, match: phonenumbers.PhoneNumberMatch) -> Detection:
        raw = match.raw_string
        international = raw.startswith(("+", "00"))
        score = _INTERNATIONAL_SCORE if international else _NATIONAL_SCORE
        if has_context(text, match.start, _CONTEXT, _CONTEXT_WINDOW):
            score = boosted(score, _CONTEXT_BOOST)
        return Detection(
            entity_type=EntityType.PHONE,
            start=match.start,
            end=match.end,
            score=score,
            detector=self.name,
            text=raw,
            normalised=phonenumbers.format_number(match.number, PhoneNumberFormat.E164),
        )
