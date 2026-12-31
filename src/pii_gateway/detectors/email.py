"""E-mail addresses (pragmatic ASCII subset of RFC 5321)."""

import re
from collections.abc import Iterator
from typing import Final

from pii_gateway.entities import Detection, EntityType

_MAX_LOCAL_PART: Final = 64
_MAX_ADDRESS: Final = 254
_SCORE: Final = 0.95

_EMAIL = re.compile(
    r"(?<![\w.%+-])"
    r"(?P<local>[A-Za-z0-9](?:[A-Za-z0-9._%+-]*[A-Za-z0-9_%+-])?)"
    r"@"
    r"(?P<domain>(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63})"
    r"(?![\w-])"
)


class EmailDetector:
    name = "email"

    def detect(self, text: str) -> Iterator[Detection]:
        for match in _EMAIL.finditer(text):
            address = match.group()
            if len(match.group("local")) > _MAX_LOCAL_PART or len(address) > _MAX_ADDRESS:
                continue
            yield Detection(
                entity_type=EntityType.EMAIL,
                start=match.start(),
                end=match.end(),
                score=_SCORE,
                detector=self.name,
                text=address,
                normalised=address.lower(),
            )
