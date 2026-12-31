from collections.abc import Callable

import pytest

from pii_gateway.detectors.base import Detector
from pii_gateway.detectors.email import EmailDetector
from pii_gateway.entities import EntityType

Found = Callable[[Detector, str], list[str]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Write to anna.muster@example.com today", ["anna.muster@example.com"]),
        ("<jean+news@mail.example.org>, then", ["jean+news@mail.example.org"]),
        ("End of sentence: info@corp.test.", ["info@corp.test"]),
        ("two: a.b@example.net;c_d@example.com", ["a.b@example.net", "c_d@example.com"]),
        # Internationalised addresses (RFC 6531 local parts, IDN domains) must not leak.
        ("Mail an jörg.müller@example.ch bitte", ["jörg.müller@example.ch"]),
        ("écrire à info@zürich.example.", ["info@zürich.example"]),
    ],
)
def test_finds_email_addresses(found: Found, text: str, expected: list[str]) -> None:
    assert found(EmailDetector(), text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "no at sign here",
        "user@localhost",
        "@example.com",
        "price 5@10 CHF",
        "<EMAIL_1> again",
        "ratio 3@4.5",
        "handle_@_x.y",
    ],
)
def test_ignores_non_addresses(found: Found, text: str) -> None:
    assert found(EmailDetector(), text) == []


def test_normalises_case_and_reports_type() -> None:
    [detection] = EmailDetector().detect("Mail: Anna.Muster@Example.COM")
    assert detection.entity_type is EntityType.EMAIL
    assert detection.normalised == "anna.muster@example.com"
    assert detection.score >= 0.9


def test_rejects_overlong_local_part(found: Found) -> None:
    assert found(EmailDetector(), "x" * 65 + "@example.com") == []
