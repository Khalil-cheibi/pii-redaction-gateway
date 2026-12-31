"""Fictional values with valid checksums, for the synthetic corpus.

Nothing here is real: AHV numbers and IBANs are random digits completed with a valid
check digit, card numbers use scheme prefixes with a Luhn digit, IP addresses come
from the documentation ranges (RFC 5737 / RFC 3849) and private ranges, e-mail
addresses use reserved example domains (RFC 2606).
"""

import random
import string
import unicodedata
from typing import Final

import phonenumbers
from phonenumbers import PhoneNumberFormat

from pii_gateway.checksums import AHV_PREFIX, ean13_check_digit, iban_check_digits, luhn_check_digit

_MAX_ATTEMPTS: Final = 50
_CAPITALISED_EMAIL_SHARE: Final = 0.1
EMAIL_DOMAINS: Final = (
    "example.com", "example.org", "example.net", "mail.example", "bank.test", "shop.example",
)  # fmt: skip
# BBAN layouts: "n" = digit, "c" = upper-case alphanumeric, "a" = upper-case letter.
_BBAN_LAYOUTS: Final = {
    "CH": "nnnnn" + "n" * 12,
    "LI": "nnnnn" + "c" * 12,
    "DE": "n" * 18,
    "FR": "n" * 10 + "c" * 11 + "nn",
    "IT": "a" + "n" * 10 + "c" * 12,
    "AT": "n" * 16,
}
_ALPHABETS: Final = {
    "n": string.digits,
    "c": string.digits + string.ascii_uppercase,
    "a": string.ascii_uppercase,
}
# National significant number prefixes that are valid in each numbering plan.
_PHONE_PREFIXES: Final = {
    "CH": ("21", "22", "24", "26", "27", "31", "32", "41", "43", "44", "61", "71", "91",
           "75", "76", "77", "78", "79"),
    "FR": ("1", "2", "3", "4", "5", "6", "7"),
    "DE": ("30", "40", "69", "89", "151", "160", "170", "176"),
    "IT": ("02", "06", "011", "055", "320", "333", "347", "380"),
}  # fmt: skip
_PHONE_LENGTHS: Final = {"CH": (9,), "FR": (9,), "DE": (10, 11), "IT": (9, 10)}
_TEST_NETS_V4: Final = ("192.0.2", "198.51.100", "203.0.113", "10.20", "192.168.1", "172.16.5")


def _digits(rng: random.Random, count: int) -> str:
    return "".join(rng.choice(string.digits) for _ in range(count))


def fictional_ahv(rng: random.Random) -> str:
    """Compact 13-digit AHV/AVS number with a valid EAN-13 check digit."""
    payload = AHV_PREFIX + _digits(rng, 9)
    return payload + ean13_check_digit(payload)


def format_ahv(compact: str, style: str) -> str:
    if style == "dotted":
        return f"{compact[:3]}.{compact[3:7]}.{compact[7:11]}.{compact[11:]}"
    if style == "spaced":
        return f"{compact[:3]} {compact[3:7]} {compact[7:11]} {compact[11:]}"
    return compact


def fictional_iban(rng: random.Random, country: str) -> str:
    """Compact IBAN with valid mod-97 check digits for a supported country."""
    bban = "".join(rng.choice(_ALPHABETS[kind]) for kind in _BBAN_LAYOUTS[country])
    return country + iban_check_digits(country, bban) + bban


def iban_countries() -> tuple[str, ...]:
    return tuple(_BBAN_LAYOUTS)


def format_iban(compact: str, style: str) -> str:
    """``compact``, ``grouped`` (print format), ``dashes`` or ``lower`` (hand-typed variants)."""
    groups = [compact[i : i + 4] for i in range(0, len(compact), 4)]
    if style == "grouped":
        return " ".join(groups)
    if style == "dashes":
        return "-".join(groups)
    if style == "lower":
        return " ".join(groups).lower()
    return compact


def fictional_card(rng: random.Random) -> str:
    """16-digit Visa- or Mastercard-like number with a valid Luhn digit."""
    prefix = rng.choice(("4", "51", "52", "53", "54", "55", "2221", "2720"))
    payload = prefix + _digits(rng, 15 - len(prefix))
    return payload + luhn_check_digit(payload)


def format_card(digits: str, separator: str) -> str:
    return separator.join(digits[i : i + 4] for i in range(0, len(digits), 4))


def fictional_phone(rng: random.Random, region: str) -> phonenumbers.PhoneNumber:
    """A number that is valid in the region's numbering plan (checked, not assumed)."""
    country_code = phonenumbers.country_code_for_region(region)
    for _ in range(_MAX_ATTEMPTS):
        prefix = rng.choice(_PHONE_PREFIXES[region])
        length = rng.choice(_PHONE_LENGTHS[region])
        candidate = f"+{country_code}{prefix}{_digits(rng, length - len(prefix))}"
        number = phonenumbers.parse(candidate)
        if phonenumbers.is_valid_number(number):
            return number
    msg = f"could not generate a valid {region} phone number"
    raise RuntimeError(msg)


def format_phone(number: phonenumbers.PhoneNumber, style: str) -> str:
    international = phonenumbers.format_number(number, PhoneNumberFormat.INTERNATIONAL)
    if style == "national":
        return phonenumbers.format_number(number, PhoneNumberFormat.NATIONAL)
    if style == "e164":
        return phonenumbers.format_number(number, PhoneNumberFormat.E164)
    if style == "00":
        return "00" + international.removeprefix("+")
    swiss = number.country_code == phonenumbers.country_code_for_region("CH")
    if style == "trunk_in_brackets" and swiss:
        code, _, rest = international.partition(" ")
        return f"{code} (0){rest}"
    if style in {"slash", "dotted"} and swiss:
        # Hand-typed Swiss variants: 079/123 45 67 and 079.123.45.67
        area, *groups = phonenumbers.format_number(number, PhoneNumberFormat.NATIONAL).split(" ")
        return f"{area}/{' '.join(groups)}" if style == "slash" else ".".join([area, *groups])
    return international


def fictional_ipv4(rng: random.Random) -> str:
    network = rng.choice(_TEST_NETS_V4)
    missing = 4 - network.count(".") - 1
    return ".".join([network, *(str(rng.randint(1, 254)) for _ in range(missing))])


def fictional_ipv6(rng: random.Random) -> str:
    groups = [f"{rng.randint(1, 0xFFFF):x}" for _ in range(3)]
    return f"2001:db8:{groups[0]}:{groups[1]}::{groups[2]}"


def fictional_email(rng: random.Random, first: str, last: str) -> str:
    first, last = _ascii_slug(first), _ascii_slug(last)
    styles = (f"{first}.{last}", f"{first[0]}.{last}", f"{first}{last}{rng.randint(1, 99)}")
    local = rng.choice((*styles, f"{last}.{first}"))
    address = f"{local}@{rng.choice(EMAIL_DOMAINS)}"
    return address.title() if rng.random() < _CAPITALISED_EMAIL_SHARE else address


def _ascii_slug(name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", name.lower())
    return "".join(char for char in decomposed if char.isascii() and char.isalnum()) or "user"
