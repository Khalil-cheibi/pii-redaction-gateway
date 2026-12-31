from collections.abc import Callable

import pytest

from pii_gateway.detectors.base import Detector
from pii_gateway.detectors.card import CardDetector

Found = Callable[[Detector, str], list[str]]


# Public test numbers from card-scheme documentation, not real cards.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Visa 4111 1111 1111 1111 exp 12/29", ["4111 1111 1111 1111"]),
        ("MC 5555-5555-5555-4444.", ["5555-5555-5555-4444"]),
        ("Amex 3782 822463 10005", ["3782 822463 10005"]),
        ("compact 4111111111111111", ["4111111111111111"]),
        ("trailing group 4111 1111 1111 1111 2029", ["4111 1111 1111 1111"]),
        ("leading group 12 4111 1111 1111 1111", ["4111 1111 1111 1111"]),
    ],
)
def test_finds_luhn_valid_cards_of_known_schemes(
    found: Found, text: str, expected: list[str]
) -> None:
    assert found(CardDetector(), text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "4111 1111 1111 1112",  # Luhn fails
        "Order 1234 5678 9012 3452",  # Luhn-valid but no known card scheme
        "Ref 41111111111111112024",  # 22 digits: too long for a card
        "QR 21 00000 00003 13947 14300 09017",
        "QR 65 41995 33109 61428 91860 93728",  # groups of five: a QR-bill reference
    ],
)
def test_rejects_invalid_or_unknown_numbers(found: Found, text: str) -> None:
    assert found(CardDetector(), text) == []


def test_context_words_raise_the_score() -> None:
    [plain] = CardDetector().detect("number 4111 1111 1111 1111")
    [context] = CardDetector().detect("credit card 4111 1111 1111 1111")
    assert plain.score < context.score
    assert plain.normalised == "4111111111111111"
