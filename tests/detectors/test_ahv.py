from collections.abc import Callable

import pytest

from pii_gateway.detectors.ahv import AhvDetector
from pii_gateway.detectors.base import Detector

Found = Callable[[Detector, str], list[str]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("AHV-Nr. 756.1234.5678.97.", ["756.1234.5678.97"]),
        ("No AVS 7561234567897 ok", ["7561234567897"]),
        ("spaced 756 1234 5678 97", ["756 1234 5678 97"]),
        ("hand-typed 756-1234-5678-97 ok", ["756-1234-5678-97"]),
        ("Nr.756.0000.0000.02", ["756.0000.0000.02"]),
    ],
)
def test_finds_valid_ahv_numbers(found: Found, text: str, expected: list[str]) -> None:
    assert found(AhvDetector(), text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "756.1234.5678.90",  # wrong EAN-13 check digit
        "756.1234 5678.97",  # mixed separators
        "756-1234.5678-97",  # mixed separators
        "17561234567897",  # part of a longer number
        "757.1234.5678.97",  # wrong prefix
    ],
)
def test_rejects_invalid_numbers(found: Found, text: str) -> None:
    assert found(AhvDetector(), text) == []


def test_canonical_dotted_format_scores_highest() -> None:
    [dotted] = AhvDetector().detect("756.1234.5678.97")
    [compact] = AhvDetector().detect("7561234567897")
    assert dotted.normalised == compact.normalised == "7561234567897"
    assert dotted.score > compact.score
