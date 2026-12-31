from collections.abc import Callable
from datetime import date

import pytest

from pii_gateway.detectors.base import Detector
from pii_gateway.detectors.dob import DateOfBirthDetector

Found = Callable[[Detector, str], list[str]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Né le 12.03.1985 à Lausanne", ["12.03.1985"]),
        ("née le 1er mars 1985", ["1er mars 1985"]),
        ("Geburtsdatum: 03.11.1971", ["03.11.1971"]),
        ("geb. 7. März 1960 in Bern", ["7. März 1960"]),
        ("nata il 2 agosto 1990", ["2 agosto 1990"]),
        ("Date of birth: 1979-02-28", ["1979-02-28"]),
        ("born on March 12, 1985", ["March 12, 1985"]),
        ("DOB 05/31/1990", ["05/31/1990"]),
    ],
)
def test_finds_dates_with_birth_context(found: Found, text: str, expected: list[str]) -> None:
    assert found(DateOfBirthDetector(max_year=2026), text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Rendez-vous le 12.03.2025 à 10h",  # date without birth context
        "Invoice dated 1985-03-12",
        "né le 31.02.1985",  # impossible date
        "born on 12.03.1850",  # implausible year
        "ne le 12.03.1985",  # 'ne' (negation) is not 'né'
    ],
)
def test_ignores_dates_without_valid_birth_context(found: Found, text: str) -> None:
    assert found(DateOfBirthDetector(max_year=2026), text) == []


def test_context_must_be_close_to_the_date(found: Found) -> None:
    far = "Born in a small village near the lake, she moved later; on 12.03.1985 she signed."
    assert found(DateOfBirthDetector(max_year=2026), far) == []


def test_normalises_to_iso_date() -> None:
    [detection] = DateOfBirthDetector(max_year=2026).detect("geboren am 7. März 1960")
    assert detection.normalised == "1960-03-07"


def test_default_latest_year_follows_the_calendar_of_a_long_running_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    detector = DateOfBirthDetector()  # created before the new year, as in a running gateway

    class _NewYearsDay(date):
        @classmethod
        def today(cls) -> "_NewYearsDay":
            return cls(2041, 1, 1)

    monkeypatch.setattr("pii_gateway.detectors.dob.date", _NewYearsDay)
    assert [d.text for d in detector.detect("née le 01.01.2041")] == ["01.01.2041"]
    assert list(detector.detect("née le 01.01.2042")) == []
