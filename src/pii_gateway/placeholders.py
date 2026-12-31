"""Placeholder syntax, restoration, and incremental restoration for streamed output.

Placeholders look like ``<EMAIL_1>``. Upper-case type, underscore, counter, angle
brackets: short enough for an LLM to copy reliably and unambiguous to find again.
"""

import re
from collections.abc import Iterable, Mapping
from typing import Final

from pii_gateway.entities import EntityType

PLACEHOLDER: Final = re.compile(r"<[A-Z]+_\d+>")
# Every prefix of a placeholder ("<", "<EM", "<EMAIL_", "<EMAIL_1") fully matches this.
_PARTIAL: Final = re.compile(r"<[A-Z]*(?:_\d*)?")
MAX_PENDING_CHARS: Final = 24


def format_placeholder(entity_type: EntityType, index: int) -> str:
    return f"<{entity_type.value}_{index}>"


def redaction_marker(entity_type: EntityType) -> str:
    return f"<{entity_type.value}_REDACTED>"


def find_placeholders(texts: Iterable[str]) -> frozenset[str]:
    """Placeholder-shaped tokens already present in client text (they must not be reused)."""
    return frozenset(token for text in texts for token in PLACEHOLDER.findall(text))


def restore_text(text: str, mapping: Mapping[str, str]) -> str:
    """Replace the placeholders minted for this request; leave anything else untouched."""
    return PLACEHOLDER.sub(lambda match: mapping.get(match.group(), match.group()), text)


class StreamRestorer:
    """Restores placeholders in a text that arrives in fragments (SSE deltas).

    A placeholder can be split across fragments ("<EMA" + "IL_1>"), so the restorer
    holds back the shortest suffix that could still become one. That suffix starts at
    the last "<" and is at most ``MAX_PENDING_CHARS`` long, so buffering is bounded and
    ordinary text such as "a < b" is released as soon as it cannot be a placeholder.
    One instance serves one stream (one choice) of one request.
    """

    def __init__(self, mapping: Mapping[str, str]) -> None:
        self._mapping = mapping
        self._pending = ""

    def feed(self, fragment: str) -> str:
        """Accept the next fragment and return the text that is safe to emit now."""
        buffer = self._pending + fragment
        hold_from = _hold_from(buffer)
        self._pending = buffer[hold_from:]
        return restore_text(buffer[:hold_from], self._mapping)

    def flush(self) -> str:
        """Return whatever is still held back, at the end of the stream."""
        pending, self._pending = self._pending, ""
        return restore_text(pending, self._mapping)


def _hold_from(buffer: str) -> int:
    start = buffer.rfind("<")
    if start == -1:
        return len(buffer)
    tail = buffer[start:]
    if len(tail) <= MAX_PENDING_CHARS and _PARTIAL.fullmatch(tail):
        return start
    return len(buffer)
