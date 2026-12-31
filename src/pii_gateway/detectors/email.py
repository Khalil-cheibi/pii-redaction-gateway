"""E-mail addresses: a pragmatic subset of RFC 5321, including internationalised ones.

Letters are Unicode letters, so ``jörg.müller@example.ch`` (RFC 6531) and IDN domains
such as ``info@zürich.example`` are found too: an address that is not recognised
would reach the LLM in clear. Quoted local parts and IP-literal domains are not
supported.
"""

import re
from collections.abc import Iterator
from typing import Final

from pii_gateway.entities import Detection, EntityType

_MAX_LOCAL_PART: Final = 64
_MAX_ADDRESS: Final = 254
_SCORE: Final = 0.95

# [^\W_] is a Unicode letter or digit; \w adds the underscore.
_EMAIL = re.compile(
    r"(?<![\w.%+-])"
    r"(?P<local>[^\W_](?:[\w.%+-]*[\w%+-])?)"
    r"@"
    r"(?P<domain>(?:[^\W_](?:(?:[^\W_]|-){0,61}[^\W_])?\.)+[^\W\d_]{2,63})"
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
