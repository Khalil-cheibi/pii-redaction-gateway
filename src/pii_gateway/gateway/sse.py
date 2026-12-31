"""Restores placeholders in an OpenAI-style server-sent-event stream.

Each ``data:`` event carries a fragment of the answer in ``choices[i].delta.content``.
A placeholder may be split over several events, so every choice gets its own
``StreamRestorer``; anything still held back is flushed with the event that carries
``finish_reason``, or before ``[DONE]`` at the latest.
"""

import json
import logging
from collections.abc import AsyncIterable, AsyncIterator, Mapping
from typing import Any

from pii_gateway.placeholders import StreamRestorer

LOGGER = logging.getLogger(__name__)
_DONE = "[DONE]"
_TEMPLATE_KEYS = ("id", "object", "created", "model")


def sse_event(data: str) -> bytes:
    return f"data: {data}\n\n".encode()


async def restore_sse(
    lines: AsyncIterable[str], mapping: Mapping[str, str]
) -> AsyncIterator[bytes]:
    """Re-emit upstream SSE lines with placeholders restored, ending with ``[DONE]``."""
    restorer = _EventRestorer(mapping)
    async for line in lines:
        if not line.startswith("data:"):
            continue  # blank separators and ": keep-alive" comments
        data = line.removeprefix("data:").strip()
        if data == _DONE:
            break
        yield sse_event(restorer.restore(data))
    for tail_event in restorer.flush():
        yield sse_event(tail_event)
    yield sse_event(_DONE)


class _EventRestorer:
    def __init__(self, mapping: Mapping[str, str]) -> None:
        self._mapping = mapping
        self._restorers: dict[Any, StreamRestorer] = {}
        self._template: dict[str, Any] = {"object": "chat.completion.chunk"}

    def restore(self, data: str) -> str:
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            LOGGER.warning("upstream sent a non-JSON stream event; relayed unchanged")
            return data
        if not isinstance(event, dict) or not isinstance(event.get("choices"), list):
            return data
        self._template = {key: event[key] for key in _TEMPLATE_KEYS if key in event}
        choices = [self._restore_choice(choice) for choice in event["choices"]]
        return json.dumps({**event, "choices": choices}, ensure_ascii=False)

    def flush(self) -> list[str]:
        """Events for text still held back when the upstream stream ended."""
        events = []
        for index, restorer in self._restorers.items():
            if tail := restorer.flush():
                choice = {"index": index, "delta": {"content": tail}, "finish_reason": None}
                events.append(json.dumps({**self._template, "choices": [choice]}))
        return events

    def _restore_choice(self, choice: Any) -> Any:
        delta = choice.get("delta") if isinstance(choice, dict) else None
        index = choice.get("index", 0) if isinstance(choice, dict) else None
        if not isinstance(delta, dict) or not isinstance(index, int):
            return choice  # not an OpenAI chunk choice: relayed as received
        restorer = self._restorers.setdefault(index, StreamRestorer(self._mapping))
        restored = dict(delta)
        if isinstance(delta.get("content"), str):
            restored["content"] = restorer.feed(delta["content"])
        if choice.get("finish_reason") is not None and (tail := restorer.flush()):
            restored["content"] = (restored.get("content") or "") + tail
        return {**choice, "delta": restored}
