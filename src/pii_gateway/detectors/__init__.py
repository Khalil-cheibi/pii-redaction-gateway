"""Built-in detectors and the factory that assembles the default set."""

from collections.abc import Iterable

from pii_gateway.detectors.ahv import AhvDetector
from pii_gateway.detectors.base import Detector
from pii_gateway.detectors.card import CardDetector
from pii_gateway.detectors.dob import DateOfBirthDetector
from pii_gateway.detectors.email import EmailDetector
from pii_gateway.detectors.iban import IbanDetector
from pii_gateway.detectors.ip import IpAddressDetector
from pii_gateway.detectors.person import GazetteerNameDetector
from pii_gateway.detectors.phone import PhoneDetector

__all__ = [
    "AhvDetector",
    "CardDetector",
    "DateOfBirthDetector",
    "Detector",
    "EmailDetector",
    "GazetteerNameDetector",
    "IbanDetector",
    "IpAddressDetector",
    "PhoneDetector",
    "default_detectors",
]


def default_detectors(given_names: Iterable[str] | None = None) -> tuple[Detector, ...]:
    """The deterministic detectors, plus the name plugin when a gazetteer is supplied."""
    detectors: tuple[Detector, ...] = (
        EmailDetector(),
        IbanDetector(),
        AhvDetector(),
        CardDetector(),
        IpAddressDetector(),
        DateOfBirthDetector(),
        PhoneDetector(),
    )
    if given_names is None:
        return detectors
    return (*detectors, GazetteerNameDetector(given_names))
