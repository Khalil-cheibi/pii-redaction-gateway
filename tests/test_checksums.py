import pytest

from pii_gateway.checksums import (
    ahv_is_valid,
    ean13_check_digit,
    iban_check_digits,
    iban_is_valid,
    luhn_check_digit,
    luhn_is_valid,
)

# Example IBANs published in the SWIFT IBAN registry (specimens, not real accounts).
REGISTRY_EXAMPLES = [
    "CH9300762011623852957",
    "LI21088100002324013AA",
    "DE89370400440532013000",
    "FR1420041010050500013M02606",
    "IT60X0542811101000000123456",
    "AT611904300234573201",
]


@pytest.mark.parametrize("number", ["4111111111111111", "5555555555554444", "79927398713"])
def test_luhn_accepts_valid_numbers(number: str) -> None:
    assert luhn_is_valid(number)


@pytest.mark.parametrize("number", ["4111111111111112", "79927398710", "", "4111-1111"])
def test_luhn_rejects_invalid_or_non_digit_input(number: str) -> None:
    assert not luhn_is_valid(number)


def test_luhn_check_digit_completes_a_valid_number() -> None:
    assert luhn_check_digit("411111111111111") == "1"
    assert luhn_check_digit("7992739871") == "3"


@pytest.mark.parametrize("iban", REGISTRY_EXAMPLES)
def test_iban_accepts_registry_examples(iban: str) -> None:
    assert iban_is_valid(iban)


@pytest.mark.parametrize(
    ("iban", "reason"),
    [
        ("CH9300762011623852958", "wrong checksum"),
        ("CH930076201162385295", "too short for CH"),
        ("XX9300762011623852957", "unknown country"),
        ("ch9300762011623852957", "not normalised to upper case"),
        ("CH93 0076 2011 6238 5295 7", "not compact"),
    ],
)
def test_iban_rejects_invalid_input(iban: str, reason: str) -> None:
    assert not iban_is_valid(iban), reason


def test_iban_check_digits_reproduce_registry_example() -> None:
    assert iban_check_digits("CH", "00762011623852957") == "93"
    assert iban_check_digits("DE", "370400440532013000") == "89"


def test_ean13_check_digit_matches_known_barcode() -> None:
    # 4006381333931 is a commonly cited EAN-13 example.
    assert ean13_check_digit("400638133393") == "1"


@pytest.mark.parametrize("ahv", ["7561234567897", "7560000000002"])
def test_ahv_accepts_numbers_with_valid_ean13_check_digit(ahv: str) -> None:
    assert ahv_is_valid(ahv)


@pytest.mark.parametrize(
    "ahv",
    [
        "7561234567890",  # wrong check digit
        "7571234567897",  # not the Swiss prefix 756
        "756123456789",  # 12 digits
        "756.1234.5678.97",  # separators must be stripped by the caller
    ],
)
def test_ahv_rejects_invalid_numbers(ahv: str) -> None:
    assert not ahv_is_valid(ahv)
