"""IPv4 and IPv6 addresses, validated with the standard ``ipaddress`` module."""

import ipaddress
import re
from collections.abc import Iterator
from typing import Final

from pii_gateway.detectors.base import has_context, keyword_pattern
from pii_gateway.entities import Detection, EntityType

_SCORE: Final = 0.9
_VERSION_SCORE: Final = 0.3  # "version 1.2.3.4" is almost never an address
_VERSION_WINDOW: Final = 12
_MIN_IPV6_HEX_DIGITS: Final = 4
_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?!\w)(?!\.\d)")
_IPV6 = re.compile(
    r"(?<![\w:.])(?:[0-9A-Fa-f]{0,4}:){2,7}"
    r"(?:(?:\d{1,3}\.){3}\d{1,3}|[0-9A-Fa-f]{1,4})?(?![\w:])"
)
_VERSION_CONTEXT = keyword_pattern(["version", "versione", "release", "build", "v", "ver"])

IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class IpAddressDetector:
    name = "ip"

    def detect(self, text: str) -> Iterator[Detection]:
        ipv6 = list(self._scan(text, _IPV6, ipaddress.IPv6Address))
        yield from ipv6
        for detection in self._scan(text, _IPV4, ipaddress.IPv4Address):
            # Skip the IPv4 tail of an IPv4-mapped IPv6 address such as ::ffff:192.0.2.1.
            if not any(v6.start <= detection.start < v6.end for v6 in ipv6):
                yield detection

    def _scan(
        self, text: str, pattern: re.Pattern[str], parse: type[IpAddress]
    ) -> Iterator[Detection]:
        for match in pattern.finditer(text):
            address = _parse(parse, match.group())
            if address is None or address.is_loopback or address.is_unspecified:
                continue
            if isinstance(address, ipaddress.IPv6Address) and not _enough_hex(match.group()):
                continue
            versioned = has_context(text, match.start(), _VERSION_CONTEXT, _VERSION_WINDOW)
            yield Detection(
                entity_type=EntityType.IP,
                start=match.start(),
                end=match.end(),
                score=_VERSION_SCORE if versioned else _SCORE,
                detector=self.name,
                text=match.group(),
                normalised=str(address),
            )


def _parse(parse: type[IpAddress], candidate: str) -> IpAddress | None:
    try:
        return parse(candidate)
    except ValueError:
        return None


def _enough_hex(candidate: str) -> bool:
    return sum(char not in ":." for char in candidate) >= _MIN_IPV6_HEX_DIGITS
