from collections.abc import Callable

import pytest

from pii_gateway.detectors.base import Detector
from pii_gateway.detectors.ip import IpAddressDetector

Found = Callable[[Detector, str], list[str]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("client 192.0.2.17 connected.", ["192.0.2.17"]),
        ("from 198.51.100.4:8443", ["198.51.100.4"]),
        ("v6 2001:db8::8a2e:370:7334 seen", ["2001:db8::8a2e:370:7334"]),
        ("prefix 2001:db8:0:0:1:0:0:1/64", ["2001:db8:0:0:1:0:0:1"]),
        ("mapped ::ffff:192.0.2.128 here", ["::ffff:192.0.2.128"]),
    ],
)
def test_finds_ip_addresses(found: Found, text: str, expected: list[str]) -> None:
    assert found(IpAddressDetector(), text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "999.1.1.1",  # octet out of range
        "1.2.3.4.5",  # five parts
        "localhost 127.0.0.1 and ::1",  # loopback is not personal data
        "at 14:32:10 sharp",  # timestamp
        "MAC 00:1A:2B:3C:4D:5E",
        "v1.2.3.4",
    ],
)
def test_ignores_non_addresses(found: Found, text: str) -> None:
    assert found(IpAddressDetector(), text) == []


def test_version_numbers_get_a_low_score() -> None:
    [version] = IpAddressDetector().detect("Version 10.4.2.1")
    [address] = IpAddressDetector().detect("Host 10.4.2.1")
    assert version.score < 0.5 < address.score


def test_normalises_ipv6_to_compressed_form() -> None:
    [detection] = IpAddressDetector().detect("2001:DB8:0:0:0:0:0:1")
    assert detection.normalised == "2001:db8::1"
