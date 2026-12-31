"""Small test doubles shared by several test modules."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from pii_gateway.entities import Detection, EntityType


@dataclass(frozen=True)
class FixedDetector:
    """Returns pre-defined (type, start, end, score) spans for any text."""

    spans: Sequence[tuple[EntityType, int, int, float]]
    name: str = "fixed"

    def detect(self, text: str) -> Iterator[Detection]:
        for entity_type, start, end, score in self.spans:
            yield Detection(entity_type, start, end, score, self.name, text[start:end])
