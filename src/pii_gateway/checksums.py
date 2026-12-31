"""Check-digit algorithms used to validate candidate matches.

Validation is what separates a detector from a regex: a 16-digit order number only
becomes a payment card if it passes Luhn, a string shaped like an IBAN only counts
if it passes ISO 13616 mod-97, and an AHV/AVS number must carry its EAN-13 check digit.
All functions expect *compact* input (no spaces or dots); callers strip separators.
"""

from types import MappingProxyType
from typing import Final

_IBAN_MODULUS: Final = 97
_EAN13_PAYLOAD_LENGTH: Final = 12
_AHV_LENGTH: Final = 13
AHV_PREFIX: Final = "756"

# IBAN lengths for Switzerland, Liechtenstein, the EU/EEA and a few neighbours
# (SWIFT IBAN registry). A country outside this table is not recognised.
IBAN_LENGTHS: Final = MappingProxyType(
    {
        "AD": 24, "AT": 20, "BE": 16, "BG": 22, "CH": 21, "CY": 28, "CZ": 24,
        "DE": 22, "DK": 18, "EE": 20, "ES": 24, "FI": 18, "FR": 27, "GB": 22,
        "GI": 23, "GR": 27, "HR": 21, "HU": 28, "IE": 22, "IS": 26, "IT": 27,
        "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27, "MT": 31, "NL": 18,
        "NO": 15, "PL": 28, "PT": 25, "RO": 24, "SE": 24, "SI": 19, "SK": 24,
        "SM": 27, "VA": 22,
    }
)  # fmt: skip


def luhn_is_valid(number: str) -> bool:
    """Return True if a digit string passes the Luhn (mod 10) check."""
    if not number.isdigit() or not number.isascii():
        return False
    return _luhn_sum(number) % 10 == 0


def luhn_check_digit(payload: str) -> str:
    """Return the digit that makes ``payload + digit`` Luhn-valid."""
    return str((10 - _luhn_sum(payload + "0") % 10) % 10)


def _luhn_sum(number: str) -> int:
    total = 0
    for position, char in enumerate(reversed(number)):
        digit = int(char)
        if position % 2 == 1:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return total


def iban_is_valid(iban: str) -> bool:
    """Validate a compact, upper-case IBAN: known country, exact length and mod-97 == 1."""
    expected_length = IBAN_LENGTHS.get(iban[:2])
    if expected_length is None or len(iban) != expected_length:
        return False
    if not (iban.isascii() and iban.isalnum() and iban.isupper() and iban[2:4].isdigit()):
        return False
    return _iban_numeric(iban[4:] + iban[:4]) % _IBAN_MODULUS == 1


def iban_check_digits(country: str, bban: str) -> str:
    """Compute the two IBAN check digits for a country code and a BBAN."""
    remainder = _iban_numeric(bban + country + "00") % _IBAN_MODULUS
    return f"{98 - remainder:02d}"


def _iban_numeric(value: str) -> int:
    # Letters map to 10..35 (A=10), digits map to themselves: ISO 13616.
    return int("".join(str(int(char, 36)) for char in value))


def ean13_check_digit(payload: str) -> str:
    """Return the EAN-13 check digit for a 12-digit payload (weights 1, 3, 1, 3, ...)."""
    if len(payload) != _EAN13_PAYLOAD_LENGTH or not payload.isdigit():
        msg = "EAN-13 payload must be 12 digits"
        raise ValueError(msg)
    weighted = sum(int(digit) * (3 if index % 2 else 1) for index, digit in enumerate(payload))
    return str((10 - weighted % 10) % 10)


def ahv_is_valid(number: str) -> bool:
    """Validate a compact Swiss AHV/AVS number: 13 digits, prefix 756, EAN-13 check digit."""
    if len(number) != _AHV_LENGTH or not (number.isascii() and number.isdigit()):
        return False
    if not number.startswith(AHV_PREFIX):
        return False
    return ean13_check_digit(number[:-1]) == number[-1]
