"""Payment card numbers: Luhn check, card-scheme prefix (IIN) and length."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Final

from pii_gateway.checksums import luhn_is_valid
from pii_gateway.detectors.base import boosted, has_context, keyword_pattern
from pii_gateway.entities import Detection, EntityType

_SCORE: Final = 0.9
_CONTEXT_BOOST: Final = 0.09
_CONTEXT_WINDOW: Final = 32
_MIN_DIGITS: Final = 13
_MAX_DIGITS: Final = 19
_GROUP: Final = 4
_CANDIDATE = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?!\d)")
_SEPARATOR = re.compile(r"[ -]")
_CONTEXT = keyword_pattern(
    [
        "card", "credit card", "carte", "carte de crédit", "karte", "kreditkarte",
        "carta", "carta di credito", "visa", "mastercard", "amex", "cvv", "cvc",
    ]
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class _Scheme:
    name: str
    prefix_ranges: tuple[tuple[str, str], ...]
    lengths: frozenset[int]

    def matches(self, digits: str) -> bool:
        if len(digits) not in self.lengths:
            return False
        return any(low <= digits[: len(low)] <= high for low, high in self.prefix_ranges)


_SCHEMES: Final = (
    _Scheme("visa", (("4", "4"),), frozenset({13, 16, 19})),
    _Scheme("mastercard", (("51", "55"), ("2221", "2720")), frozenset({16})),
    _Scheme("amex", (("34", "34"), ("37", "37")), frozenset({15})),
    _Scheme("discover", (("6011", "6011"), ("644", "649"), ("65", "65")), frozenset(range(16, 20))),
    _Scheme("jcb", (("3528", "3589"),), frozenset(range(16, 20))),
    _Scheme("diners", (("300", "305"), ("36", "36"), ("38", "39")), frozenset(range(14, 20))),
    _Scheme("unionpay", (("62", "62"),), frozenset(range(16, 20))),
)


def card_scheme(digits: str) -> str | None:
    """Return the card scheme of a Luhn-valid number, or None if it is not a card."""
    if not luhn_is_valid(digits):
        return None
    return next((scheme.name for scheme in _SCHEMES if scheme.matches(digits)), None)


def _card_grouping(sizes: list[int]) -> bool:
    """Printed cards use groups of four (Amex/Diners: 4-6-5 / 4-6-4); Swiss QR-bill
    references use groups of five, which is how most false positives would look."""
    if len(sizes) == 1:
        return True
    if sizes in ([4, 6, 5], [4, 6, 4]):
        return True
    return all(size == _GROUP for size in sizes[:-1]) and 1 <= sizes[-1] <= _GROUP


class CardDetector:
    name = "card"

    def detect(self, text: str) -> Iterator[Detection]:
        position = 0
        while (match := _CANDIDATE.search(text, position)) is not None:
            detection = self._longest_valid_prefix(text, match.start(), match.group())
            if detection is None:
                position = match.start() + 1
                continue
            yield detection
            position = detection.end

    def _longest_valid_prefix(self, text: str, start: int, candidate: str) -> Detection | None:
        # "4111 1111 1111 1111 2029" is a card followed by a year: try whole groups, longest first.
        groups = _SEPARATOR.split(candidate)
        for count in range(len(groups), 0, -1):
            digits = "".join(groups[:count])
            if not _MIN_DIGITS <= len(digits) <= _MAX_DIGITS or card_scheme(digits) is None:
                continue
            if not _card_grouping([len(group) for group in groups[:count]]):
                continue
            surface_length = sum(len(group) for group in groups[:count]) + count - 1
            return self._detection(text, start, candidate[:surface_length], digits)
        return None

    def _detection(self, text: str, start: int, surface: str, digits: str) -> Detection:
        score = _SCORE
        if has_context(text, start, _CONTEXT, _CONTEXT_WINDOW):
            score = boosted(score, _CONTEXT_BOOST)
        return Detection(
            entity_type=EntityType.CARD,
            start=start,
            end=start + len(surface),
            score=score,
            detector=self.name,
            text=surface,
            normalised=digits,
        )
