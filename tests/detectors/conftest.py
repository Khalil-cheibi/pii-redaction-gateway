from collections.abc import Callable

import pytest

from pii_gateway.detectors.base import Detector


@pytest.fixture
def found() -> Callable[[Detector, str], list[str]]:
    """Return the surface strings a detector finds in a text, in order."""

    def _found(detector: Detector, text: str) -> list[str]:
        return [text[d.start : d.end] for d in sorted(detector.detect(text), key=lambda d: d.start)]

    return _found
