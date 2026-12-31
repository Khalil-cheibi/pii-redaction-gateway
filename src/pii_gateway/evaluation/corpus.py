"""Seeded synthetic corpus: realistic support/ops messages with labelled personal data.

Every value is generated (see ``generators``), and every text is rebuilt from the same
seed, so no data file is ever committed. Names come from Faker's locale lists.
"""

import calendar
import importlib
import random
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Final

from faker import Faker

from pii_gateway.entities import EntityType
from pii_gateway.evaluation import generators as gen
from pii_gateway.evaluation.templates import FAKER_LOCALES, MONTH_NAMES, TEMPLATES

LOCALES: Final = tuple(TEMPLATES)
NEGATIVE_KINDS: Final = (
    "ORDER", "INVOICE", "TIMESTAMP", "DATE", "AMOUNT", "QRREF", "VERSION", "CUSTOMER_NO",
)  # fmt: skip
_SLOT: Final = re.compile(r"\{([A-Z_]+)\}")
_PHONE_REGIONS: Final = (("CH", 6), ("FR", 2), ("DE", 1), ("IT", 1))
_PHONE_STYLES: Final = (
    ("international", 4), ("national", 4), ("e164", 1), ("00", 1),
    ("trunk_in_brackets", 1), ("slash", 1), ("dotted", 1),
)  # fmt: skip
_IBAN_STYLES: Final = (("grouped", 13), ("compact", 5), ("dashes", 1), ("lower", 1))
_IBAN_WEIGHTS: Final = MappingProxyType({"CH": 12, "LI": 1, "DE": 2, "FR": 2, "IT": 2, "AT": 1})
_ORDER_PREFIX: Final = MappingProxyType(
    {"fr_CH": "CMD", "de_CH": "BST", "it_CH": "ORD", "en": "ORD"}
)
_LETTERS: Final = "ABCDEFGHKMNPRSTW"
_IPV6_SHARE: Final = 0.15
_TEXTUAL_DOB_SHARE: Final = 0.4


@dataclass(frozen=True, slots=True)
class Span:
    label: str  # an EntityType value for personal data, a NEGATIVE_KINDS value otherwise
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Sample:
    sample_id: int
    locale: str
    text: str
    entities: tuple[Span, ...]
    negatives: tuple[Span, ...]

    def values(self) -> list[tuple[EntityType, str]]:
        """The gold personal data as (type, surface string) pairs."""
        return [(EntityType(s.label), self.text[s.start : s.end]) for s in self.entities]


def generate_corpus(size: int, seed: int, locales: Sequence[str] = LOCALES) -> tuple[Sample, ...]:
    """Generate ``size`` samples, cycling through ``locales`` (deterministic for a seed)."""
    if size < 1:
        msg = "corpus size must be at least 1"
        raise ValueError(msg)
    rng = random.Random(seed)
    fakers = {locale: Faker(FAKER_LOCALES[locale]) for locale in locales}
    for offset, faker in enumerate(fakers.values()):
        faker.seed_instance(seed + offset)
    samples = []
    for sample_id in range(size):
        locale = locales[sample_id % len(locales)]
        template = rng.choice(TEMPLATES[locale])
        factory = _ValueFactory(rng, locale, fakers[locale])
        samples.append(_render(sample_id, locale, template, factory.value))
    return tuple(samples)


def faker_given_names(locales: Sequence[str] = LOCALES) -> frozenset[str]:
    """Every given name the corpus can contain: the known-entity gazetteer for evaluation."""
    names: set[str] = set()
    for locale in locales:
        module = importlib.import_module(f"faker.providers.person.{FAKER_LOCALES[locale]}")
        names.update(module.Provider.first_names)
    return frozenset(names)


def _render(sample_id: int, locale: str, template: str, value: Callable[[str], str]) -> Sample:
    parts: list[str] = []
    entities: list[Span] = []
    negatives: list[Span] = []
    cursor = position = 0
    for match in _SLOT.finditer(template):
        literal = template[position : match.start()]
        filled = value(match.group(1))
        span = Span(match.group(1), cursor + len(literal), cursor + len(literal) + len(filled))
        (negatives if span.label in NEGATIVE_KINDS else entities).append(span)
        parts += [literal, filled]
        cursor = span.end
        position = match.end()
    parts.append(template[position:])
    return Sample(sample_id, locale, "".join(parts), tuple(entities), tuple(negatives))


class _ValueFactory:
    """Fills the slots of one sample; one fictional person per sample."""

    def __init__(self, rng: random.Random, locale: str, faker: Faker) -> None:
        self._rng = rng
        self._locale = locale
        self._first: str = faker.first_name()
        self._last: str = faker.last_name()
        self._makers: Mapping[str, Callable[[], str]] = {
            "PERSON": lambda: f"{self._first} {self._last}",
            "EMAIL": lambda: gen.fictional_email(rng, self._first, self._last),
            "PHONE": self._phone,
            "IBAN": self._iban,
            "AHV": self._ahv,
            "CARD": lambda: gen.format_card(gen.fictional_card(rng), rng.choice(" - ")),
            "IP": self._ip,
            "DOB": lambda: self._date(
                self._random_date(1940, 2005), textual=rng.random() < _TEXTUAL_DOB_SHARE
            ),
            "DATE": lambda: self._date(self._random_date(2019, 2026), textual=False),
            "TIMESTAMP": self._timestamp,
            "ORDER": self._order,
            "INVOICE": self._invoice,
            "AMOUNT": self._amount,
            "QRREF": lambda: " ".join([self._digits(2), *(self._digits(5) for _ in range(5))]),
            "VERSION": lambda: ".".join(str(rng.randint(0, 20)) for _ in range(4)),
            "CUSTOMER_NO": lambda: str(rng.randint(10_000_000, 99_999_999)),
        }

    def value(self, slot: str) -> str:
        return self._makers[slot]()

    def _weighted(self, options: Sequence[tuple[str, int]]) -> str:
        values = [value for value, _ in options]
        return self._rng.choices(values, [weight for _, weight in options])[0]

    def _digits(self, count: int) -> str:
        return "".join(self._rng.choice("0123456789") for _ in range(count))

    def _phone(self) -> str:
        region = self._weighted(_PHONE_REGIONS)
        number = gen.fictional_phone(self._rng, region)
        return gen.format_phone(number, self._weighted(_PHONE_STYLES))

    def _iban(self) -> str:
        country = self._rng.choices(list(_IBAN_WEIGHTS), list(_IBAN_WEIGHTS.values()))[0]
        return gen.format_iban(gen.fictional_iban(self._rng, country), self._weighted(_IBAN_STYLES))

    def _ahv(self) -> str:
        style = self._rng.choices(("dotted", "compact", "spaced"), (8, 1, 1))[0]
        return gen.format_ahv(gen.fictional_ahv(self._rng), style)

    def _ip(self) -> str:
        if self._rng.random() < _IPV6_SHARE:
            return gen.fictional_ipv6(self._rng)
        return gen.fictional_ipv4(self._rng)

    def _random_date(self, first_year: int, last_year: int) -> date:
        year = self._rng.randint(first_year, last_year)
        month = self._rng.randint(1, 12)
        return date(year, month, self._rng.randint(1, calendar.monthrange(year, month)[1]))

    def _date(self, value: date, *, textual: bool) -> str:
        if not textual:
            return value.isoformat() if self._locale == "en" else value.strftime("%d.%m.%Y")
        month = MONTH_NAMES[self._locale][value.month - 1]
        if self._locale == "en":
            return f"{month} {value.day}, {value.year}"
        if self._locale == "de_CH":
            return f"{value.day}. {month} {value.year}"
        day = "1er" if self._locale == "fr_CH" and value.day == 1 else str(value.day)
        return f"{day} {month} {value.year}"

    def _timestamp(self) -> str:
        moment = self._random_date(2022, 2026)
        clock = f"{self._rng.randint(0, 23):02d}:{self._rng.randint(0, 59):02d}"
        seconds = f"{self._rng.randint(0, 59):02d}"
        styles = (
            f"{moment.isoformat()} {clock}:{seconds}",
            f"{moment.isoformat()}T{clock}:{seconds}Z",
            f"{moment.strftime('%d.%m.%Y')} {clock}",
            str(self._rng.randint(1_600_000_000, 1_800_000_000)),
        )
        return self._rng.choice(styles)

    def _order(self) -> str:
        year = self._rng.randint(2020, 2026)
        styles = (
            f"{_ORDER_PREFIX[self._locale]}-{year}-{self._digits(6)}",
            f"#{self._rng.randint(1_000_000, 9_999_999)}",
            "".join(self._rng.choice(_LETTERS) for _ in range(2)) + self._digits(6),
        )
        return self._rng.choice(styles)

    def _invoice(self) -> str:
        year = self._rng.randint(2020, 2026)
        styles = (
            f"RE-{year}-{self._digits(5)}",
            f"INV-{year}{self._digits(4)}",
            f"F{year}/{self._digits(4)}",
        )
        return self._rng.choice(styles)

    def _amount(self) -> str:
        whole = self._rng.randint(5, 25_000)
        grouped = f"{whole:,}".replace(",", "'")
        currency = self._rng.choice(("CHF", "CHF", "EUR"))
        return f"{currency} {grouped}.{self._rng.randint(0, 99):02d}"
