from collections.abc import Callable

import pytest

from pii_gateway.detectors.base import Detector
from pii_gateway.detectors.iban import IbanDetector

Found = Callable[[Detector, str], list[str]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("IBAN: CH93 0076 2011 6238 5295 7, merci", ["CH93 0076 2011 6238 5295 7"]),
        ("compact CH9300762011623852957.", ["CH9300762011623852957"]),
        ("lower ch93 0076 2011 6238 5295 7 too", ["ch93 0076 2011 6238 5295 7"]),
        ("dashes CH93-0076-2011-6238-5295-7", ["CH93-0076-2011-6238-5295-7"]),
        ("LI21 0881 0000 2324 013A A", ["LI21 0881 0000 2324 013A A"]),
        (
            "DE89 3704 0044 0532 0130 00 und FR14 2004 1010 0505 0001 3M02 606",
            [
                "DE89 3704 0044 0532 0130 00",
                "FR14 2004 1010 0505 0001 3M02 606",
            ],
        ),
        ("Trailing words CH93 0076 2011 6238 5295 7 AND MORE", ["CH93 0076 2011 6238 5295 7"]),
        ("Ref AB12 CH93 0076 2011 6238 5295 7", ["CH93 0076 2011 6238 5295 7"]),
    ],
)
def test_finds_valid_ibans(found: Found, text: str, expected: list[str]) -> None:
    assert found(IbanDetector(), text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "CH93 0076 2011 6238 5295 8",  # checksum fails
        "CH9300762011623852957X",  # glued to a letter
        "XX93 0076 2011 6238 5295 7",  # unknown country
        "Order CH12-2024-000123",
    ],
)
def test_rejects_invalid_candidates(found: Found, text: str) -> None:
    assert found(IbanDetector(), text) == []


def test_normalises_to_compact_upper_case() -> None:
    [detection] = IbanDetector().detect("ch93 0076 2011 6238 5295 7")
    assert detection.normalised == "CH9300762011623852957"
    assert detection.score >= 0.95
