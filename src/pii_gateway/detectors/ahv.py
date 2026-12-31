"""Swiss social security numbers (AHV / AVS / AVS-AI): 756.XXXX.XXXX.XC with EAN-13 check."""

import re
from collections.abc import Iterator
from typing import Final

from pii_gateway.checksums import ahv_is_valid
from pii_gateway.entities import Detection, EntityType

_DOTTED_SCORE: Final = 0.99
_OTHER_SCORE: Final = 0.95
# Separators must be consistent: all dots, all spaces, all dashes (hand-typed) or none.
_AHV = re.compile(r"(?<!\d)756(?P<sep>[. -]?)\d{4}(?P=sep)\d{4}(?P=sep)\d{2}(?!\d)(?![.-]\d)")


class AhvDetector:
    name = "ahv"

    def detect(self, text: str) -> Iterator[Detection]:
        for match in _AHV.finditer(text):
            compact = re.sub(r"\D", "", match.group())
            if not ahv_is_valid(compact):
                continue
            yield Detection(
                entity_type=EntityType.AHV,
                start=match.start(),
                end=match.end(),
                score=_DOTTED_SCORE if match.group("sep") == "." else _OTHER_SCORE,
                detector=self.name,
                text=match.group(),
                normalised=compact,
            )
