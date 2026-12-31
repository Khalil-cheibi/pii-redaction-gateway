"""Core value types shared by detectors, the pseudonymiser and the gateway."""

from dataclasses import dataclass, field
from enum import StrEnum


class EntityType(StrEnum):
    """Kinds of personal data the gateway recognises. Values appear in placeholders."""

    EMAIL = "EMAIL"
    PHONE = "PHONE"
    IBAN = "IBAN"
    AHV = "AHV"
    CARD = "CARD"
    IP = "IP"
    DOB = "DOB"
    PERSON = "PERSON"


@dataclass(frozen=True, slots=True)
class Detection:
    """A span of personal data found in a text.

    ``text`` and ``normalised`` hold the personal data itself, so they are excluded
    from ``repr`` to keep them out of logs and tracebacks by accident.
    """

    entity_type: EntityType
    start: int
    end: int
    score: float
    detector: str
    text: str = field(repr=False)
    normalised: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        if not 0 <= self.start < self.end:
            msg = f"invalid span [{self.start}, {self.end})"
            raise ValueError(msg)
        if not 0.0 <= self.score <= 1.0:
            msg = f"score must be within [0, 1], got {self.score}"
            raise ValueError(msg)

    @property
    def length(self) -> int:
        return self.end - self.start

    @property
    def canonical(self) -> str:
        """Value used to give equal data (e.g. two spellings of one IBAN) one placeholder."""
        return self.normalised or self.text
