"""Phone numbers, validated with Google's libphonenumber metadata (``phonenumbers``).

National formats are tried for each configured region (Switzerland first), and numbers
in international format (+41 ..., 0041 ...) are found by any of them. Validity alone is
not enough: in the Italian and German numbering plans a date such as 07.06.2019 or a
Unix timestamp is a "valid" number. So matches are also filtered structurally (dates,
version strings, fewer than 8 digits), and a national number that only parses in a
*foreign* plan needs a phone keyword nearby to pass the default score threshold.
"""

import re
from collections.abc import Iterator, Sequence
from typing import Final

import phonenumbers
from phonenumbers import Leniency, PhoneNumberFormat, PhoneNumberMatcher

from pii_gateway.detectors.base import boosted, has_context, keyword_pattern
from pii_gateway.entities import Detection, EntityType

DEFAULT_REGIONS: Final = ("CH", "FR", "DE", "IT")
INTERNATIONAL_SCORE: Final = 0.9
HOME_NATIONAL_SCORE: Final = 0.75
FOREIGN_NATIONAL_SCORE: Final = 0.4
CONTEXT_BOOST: Final = 0.2
_CONTEXT_WINDOW: Final = 32
_MIN_DIGITS: Final = 8
_DATE_PREFIX: Final = re.compile(r"\d{1,2}[./]\d{1,2}[./]\d{2,4}")
_GROUP_SEPARATORS: Final = re.compile(r"[\s./()-]+")
_CONTEXT = keyword_pattern(
    [
        "tel", "tel.", "tél", "tél.", "phone", "telephone", "téléphone", "telefon",
        "telefono", "telefonnummer", "mobile", "mobil", "natel", "portable", "cellulare",
        "handy", "fax", "whatsapp", "call", "ring", "appelez", "appeler", "rappeler",
        "joindre", "joignable", "anrufen", "zurückrufen", "erreichbar", "chiama",
        "chiamare", "richiamare",
    ]
)  # fmt: skip


class PhoneDetector:
    name = "phone"

    def __init__(self, regions: Sequence[str] = DEFAULT_REGIONS) -> None:
        unknown = [region for region in regions if region not in phonenumbers.SUPPORTED_REGIONS]
        if unknown or not regions:
            msg = f"unsupported phone region(s): {unknown or 'none given'}"
            raise ValueError(msg)
        self._regions = tuple(regions)

    def detect(self, text: str) -> Iterator[Detection]:
        seen: set[tuple[int, int]] = set()
        for region in self._regions:
            for match in PhoneNumberMatcher(text, region, leniency=Leniency.VALID):
                if (match.start, match.end) in seen or not _plausible(match.raw_string):
                    continue
                seen.add((match.start, match.end))
                yield self._to_detection(text, match, home=region == self._regions[0])

    def _to_detection(
        self, text: str, match: phonenumbers.PhoneNumberMatch, *, home: bool
    ) -> Detection:
        raw = match.raw_string
        if raw.startswith(("+", "00")):
            score = INTERNATIONAL_SCORE
        else:
            score = HOME_NATIONAL_SCORE if home else FOREIGN_NATIONAL_SCORE
        if has_context(text, match.start, _CONTEXT, _CONTEXT_WINDOW):
            score = boosted(score, CONTEXT_BOOST)
        return Detection(
            entity_type=EntityType.PHONE,
            start=match.start,
            end=match.end,
            score=score,
            detector=self.name,
            text=raw,
            normalised=phonenumbers.format_number(match.number, PhoneNumberFormat.E164),
        )


def _plausible(raw: str) -> bool:
    """Reject shapes that numbering plans accept but people do not write as phone numbers."""
    if sum(char.isdigit() for char in raw) < _MIN_DIGITS:
        return False
    if _DATE_PREFIX.match(raw):
        return False  # 07.06.2019, 08.06.2025 06(:18)
    groups = [group for group in _GROUP_SEPARATORS.split(raw) if group]
    return not ("." in raw and any(len(group) == 1 for group in groups))  # 16.4.7.0
