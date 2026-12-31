import random

import phonenumbers
import pytest

from pii_gateway.checksums import ahv_is_valid, iban_is_valid
from pii_gateway.detectors.card import card_scheme
from pii_gateway.evaluation import generators as gen


@pytest.fixture
def rng() -> random.Random:
    return random.Random(7)


def test_fictional_ahv_numbers_have_valid_check_digits(rng: random.Random) -> None:
    numbers = [gen.fictional_ahv(rng) for _ in range(200)]
    assert all(ahv_is_valid(number) for number in numbers)
    assert gen.format_ahv(numbers[0], "dotted").count(".") == 3


@pytest.mark.parametrize("country", gen.iban_countries())
def test_fictional_ibans_pass_mod97(rng: random.Random, country: str) -> None:
    assert all(iban_is_valid(gen.fictional_iban(rng, country)) for _ in range(50))


def test_iban_formats(rng: random.Random) -> None:
    compact = gen.fictional_iban(rng, "CH")
    assert gen.format_iban(compact, "grouped").replace(" ", "") == compact
    assert gen.format_iban(compact, "dashes").replace("-", "") == compact
    assert gen.format_iban(compact, "lower").replace(" ", "") == compact.lower()
    assert gen.format_iban(compact, "compact") == compact


def test_fictional_cards_are_luhn_valid_known_schemes(rng: random.Random) -> None:
    cards = [gen.fictional_card(rng) for _ in range(200)]
    assert {card_scheme(card) for card in cards} <= {"visa", "mastercard"}
    assert gen.format_card(cards[0], "-").count("-") == 3


@pytest.mark.parametrize("region", ["CH", "FR", "DE", "IT"])
def test_fictional_phones_are_valid_numbers(rng: random.Random, region: str) -> None:
    for _ in range(30):
        number = gen.fictional_phone(rng, region)
        assert phonenumbers.is_valid_number(number)
        assert phonenumbers.region_code_for_number(number) == region


@pytest.mark.parametrize(
    ("style", "expected"),
    [
        ("international", "+41 22 123 45 67"),
        ("national", "022 123 45 67"),
        ("e164", "+41221234567"),
        ("00", "0041 22 123 45 67"),
        ("trunk_in_brackets", "+41 (0)22 123 45 67"),
        ("slash", "022/123 45 67"),
        ("dotted", "022.123.45.67"),
    ],
)
def test_phone_formats(style: str, expected: str) -> None:
    assert gen.format_phone(phonenumbers.parse("+41221234567"), style) == expected


def test_ip_and_email_values_are_fictional(rng: random.Random) -> None:
    assert gen.fictional_ipv4(rng).startswith(
        ("192.0.2.", "198.51.100.", "203.0.113.", "10.20.", "192.168.1.", "172.16.5.")
    )
    assert gen.fictional_ipv6(rng).startswith("2001:db8:")
    email = gen.fictional_email(rng, "Zoë", "Müller-Rossi")
    assert email.split("@")[1].lower() in gen.EMAIL_DOMAINS
    assert email.isascii()
