"""Dates of birth: a valid calendar date *preceded by* a birth keyword.

A bare date is not personal data on its own (invoices and meetings have dates), so
this detector only fires when a keyword such as "né le", "geboren", "nata il" or
"date of birth" appears shortly before the date.
"""

import re
from collections.abc import Iterator
from datetime import date
from types import MappingProxyType
from typing import Final

from pii_gateway.detectors.base import has_context, keyword_pattern
from pii_gateway.entities import Detection, EntityType

MIN_YEAR: Final = 1900
_SCORE: Final = 0.85
_CONTEXT_WINDOW: Final = 32
_CONTEXT = keyword_pattern(
    [
        "born", "birth", "birthdate", "birthday", "dob", "d.o.b.",  # en
        "né", "née", "naissance",  # fr
        "geboren", "geb.", "geburtsdatum", "geburtstag",  # de
        "nato", "nata", "nascita",  # it
    ]
)  # fmt: skip

_MONTHS: Final = MappingProxyType(
    {
        **dict.fromkeys(["january", "jan", "janvier", "januar", "jänner", "gennaio"], 1),
        **dict.fromkeys(["february", "feb", "février", "fevrier", "februar", "febbraio"], 2),
        **dict.fromkeys(["march", "mar", "mars", "märz", "maerz", "marzo"], 3),
        **dict.fromkeys(["april", "apr", "avril", "aprile"], 4),
        **dict.fromkeys(["may", "mai", "maggio"], 5),
        **dict.fromkeys(["june", "jun", "juin", "juni", "giugno"], 6),
        **dict.fromkeys(["july", "jul", "juillet", "juli", "luglio"], 7),
        **dict.fromkeys(["august", "aug", "août", "aout", "agosto"], 8),
        **dict.fromkeys(["september", "sep", "sept", "septembre", "settembre"], 9),
        **dict.fromkeys(["october", "oct", "octobre", "oktober", "ottobre"], 10),
        **dict.fromkeys(["november", "nov", "novembre"], 11),
        **dict.fromkeys(["december", "dec", "décembre", "decembre", "dezember", "dicembre"], 12),
    }
)
_MONTH = "|".join(sorted((re.escape(name) for name in _MONTHS), key=len, reverse=True))
_DATE = re.compile(
    r"(?<![\w.])(?:"
    r"(?P<iso_y>\d{4})-(?P<iso_m>\d{2})-(?P<iso_d>\d{2})"
    r"|(?P<num_a>\d{1,2})[./-](?P<num_b>\d{1,2})[./-](?P<num_y>\d{4})"
    rf"|(?P<dmy_d>\d{{1,2}})(?:er|\.)?\s+(?P<dmy_m>{_MONTH})\.?\s+(?P<dmy_y>\d{{4}})"
    rf"|(?P<mdy_m>{_MONTH})\.?\s+(?P<mdy_d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<mdy_y>\d{{4}})"
    r")(?!\w)",
    re.IGNORECASE,
)


class DateOfBirthDetector:
    name = "dob"

    def __init__(self, max_year: int | None = None) -> None:
        # None: the current year, read at detection time so that a gateway running
        # across New Year accepts birth dates of the new year.
        self._max_year = max_year

    def detect(self, text: str) -> Iterator[Detection]:
        for match in _DATE.finditer(text):
            if not has_context(text, match.start(), _CONTEXT, _CONTEXT_WINDOW):
                continue
            parsed = self._parse(match)
            if parsed is None:
                continue
            yield Detection(
                entity_type=EntityType.DOB,
                start=match.start(),
                end=match.end(),
                score=_SCORE,
                detector=self.name,
                text=match.group(),
                normalised=parsed.isoformat(),
            )

    def _parse(self, match: re.Match[str]) -> date | None:
        groups = match.groupdict()
        if groups["iso_y"]:
            candidates = [(groups["iso_y"], groups["iso_m"], groups["iso_d"])]
        elif groups["num_y"]:
            # Day-first is the Swiss/European convention; month-first covers US input.
            day_first = (groups["num_y"], groups["num_b"], groups["num_a"])
            candidates = [day_first, (groups["num_y"], groups["num_a"], groups["num_b"])]
        elif groups["dmy_y"]:
            month = str(_MONTHS[groups["dmy_m"].lower()])
            candidates = [(groups["dmy_y"], month, groups["dmy_d"])]
        else:
            month = str(_MONTHS[groups["mdy_m"].lower()])
            candidates = [(groups["mdy_y"], month, groups["mdy_d"])]
        return next(filter(None, (self._valid_date(*parts) for parts in candidates)), None)

    def _valid_date(self, year: str, month: str, day: str) -> date | None:
        try:
            parsed = date(int(year), int(month), int(day))
        except ValueError:
            return None
        latest = self._max_year if self._max_year is not None else date.today().year
        return parsed if MIN_YEAR <= parsed.year <= latest else None
