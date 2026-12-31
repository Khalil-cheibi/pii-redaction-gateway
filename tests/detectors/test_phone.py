from collections.abc import Callable

import pytest

from pii_gateway.detectors.base import Detector
from pii_gateway.detectors.phone import PhoneDetector

Found = Callable[[Detector, str], list[str]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Appelez le +41 22 123 45 67 svp", ["+41 22 123 45 67"]),
        ("Natel 079 123 45 67.", ["079 123 45 67"]),
        ("Büro +41 (0)44 123 45 67", ["+41 (0)44 123 45 67"]),
        ("Ruf 0041 44 123 45 67 an", ["0041 44 123 45 67"]),
        ("Portable: +33 6 12 34 56 78", ["+33 6 12 34 56 78"]),
        ("Mobil +49 151 23456789", ["+49 151 23456789"]),
        ("Festnetz 030 12345678", ["030 12345678"]),
        ("Cellulare +39 347 123 4567", ["+39 347 123 4567"]),
    ],
)
def test_finds_swiss_and_neighbouring_formats(found: Found, text: str, expected: list[str]) -> None:
    assert found(PhoneDetector(), text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Logged at 2024-03-15 14:32:10 by the scheduler",
        "Invoice RE-2024-00917 dated 15.03.2024",
        "Login on 08.06.2025 06:18 from the office",
        "Deployed version 16.4.7.0 yesterday",
        "Amount CHF 13'168.88",
    ],
)
def test_ignores_dates_versions_and_amounts(found: Found, text: str) -> None:
    assert found(PhoneDetector(), text) == []


@pytest.mark.parametrize(
    "text",
    ["Unix time 1710513130", "QR reference 63 23725 18681 16996 07419 44317"],
)
def test_foreign_national_shapes_without_keyword_stay_below_threshold(text: str) -> None:
    assert all(d.score < 0.5 for d in PhoneDetector().detect(text))


def test_foreign_national_number_with_a_keyword_passes_the_threshold() -> None:
    [bare] = PhoneDetector().detect("see 0176 0205884")
    [keyword] = PhoneDetector().detect("Handy 0176 0205884")
    assert bare.score < 0.5 <= keyword.score


def test_same_number_in_two_formats_shares_the_normalised_form() -> None:
    detections = list(PhoneDetector().detect("+41 22 123 45 67 or 022 123 45 67"))
    assert {d.normalised for d in detections} == {"+41221234567"}


def test_international_format_and_context_raise_the_score() -> None:
    [national] = PhoneDetector().detect("number 022 123 45 67")
    [international] = PhoneDetector().detect("number +41 22 123 45 67")
    [with_context] = PhoneDetector().detect("Tel. +41 22 123 45 67")
    assert national.score < international.score < with_context.score <= 1.0


def test_rejects_unknown_region() -> None:
    with pytest.raises(ValueError, match="region"):
        PhoneDetector(regions=("XX",))
