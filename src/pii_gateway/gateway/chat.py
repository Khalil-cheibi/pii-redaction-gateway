"""Chat-completion payloads: which strings get pseudonymised, and how answers are restored.

Text is taken from ``messages[].content`` (plain string or ``{"type": "text"}`` parts)
and from ``messages[].tool_calls[].function.arguments``, in a fixed traversal order so
that the rewritten strings can be put back where they came from. Payloads are never
mutated: every function returns new dictionaries.
"""

import json
from collections.abc import Iterator, Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from pii_gateway.errors import InvalidRequestError
from pii_gateway.placeholders import restore_text

Json = dict[str, Any]


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: str = Field(min_length=1, max_length=64)
    content: str | list[dict[str, Any]] | None = None


class ChatCompletionRequest(BaseModel):
    """Only the fields the gateway relies on; everything else is forwarded untouched."""

    model_config = ConfigDict(extra="allow")

    model: str = Field(min_length=1, max_length=256)
    messages: list[ChatMessage] = Field(min_length=1)
    # Strict: the body is forwarded as sent, so "true" or 1 must not be read as a boolean
    # here while the upstream interprets it differently.
    stream: StrictBool = False


def validate_chat_request(body: Mapping[str, Any]) -> ChatCompletionRequest:
    try:
        return ChatCompletionRequest.model_validate(body)
    except ValidationError as error:
        # Locations and messages only: pydantic's "input" field could echo personal data.
        details = "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
            for item in error.errors()
        )
        msg = f"invalid chat completion request: {details}"
        raise InvalidRequestError(msg) from error


def collect_texts(messages: list[Json]) -> list[str]:
    return [text for message in messages for text in _message_texts(message)]


def replace_texts(messages: list[Json], texts: Iterator[str]) -> list[Json]:
    """Rebuild the messages with ``texts`` consumed in ``collect_texts`` order."""
    return [_rewrite_message(message, texts) for message in messages]


def restore_completion(payload: Json, mapping: Mapping[str, str]) -> Json:
    """Put the original values back into a non-streaming completion."""
    choices = payload.get("choices")
    if not isinstance(choices, list):
        return dict(payload)
    return {**payload, "choices": [_restore_choice(choice, mapping) for choice in choices]}


def json_escaped(mapping: Mapping[str, str]) -> dict[str, str]:
    """Mapping whose values are safe to insert inside a JSON string (tool-call arguments)."""
    return {key: json.dumps(value, ensure_ascii=False)[1:-1] for key, value in mapping.items()}


def _is_text_part(part: object) -> bool:
    return (
        isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str)
    )


def _arguments(call: object) -> str | None:
    function = call.get("function") if isinstance(call, dict) else None
    arguments = function.get("arguments") if isinstance(function, dict) else None
    return arguments if isinstance(arguments, str) else None


def _message_texts(message: Json) -> Iterator[str]:
    content = message.get("content")
    if isinstance(content, str):
        yield content
    elif isinstance(content, list):
        yield from (part["text"] for part in content if _is_text_part(part))
    for call in _tool_calls(message):
        if (arguments := _arguments(call)) is not None:
            yield arguments


def _rewrite_message(message: Json, texts: Iterator[str]) -> Json:
    rewritten = dict(message)
    content = message.get("content")
    if isinstance(content, str):
        rewritten["content"] = next(texts)
    elif isinstance(content, list):
        rewritten["content"] = [
            {**part, "text": next(texts)} if _is_text_part(part) else part for part in content
        ]
    if calls := _tool_calls(message):
        rewritten["tool_calls"] = [_rewrite_call(call, texts) for call in calls]
    return rewritten


def _tool_calls(message: Json) -> list[Any]:
    calls = message.get("tool_calls")
    return calls if isinstance(calls, list) else []


def _rewrite_call(call: Any, texts: Iterator[str]) -> Any:
    if _arguments(call) is None:
        return call
    return {**call, "function": {**call["function"], "arguments": next(texts)}}


def _restore_choice(choice: Any, mapping: Mapping[str, str]) -> Any:
    message = choice.get("message") if isinstance(choice, dict) else None
    if not isinstance(message, dict):
        return choice
    restored = dict(message)
    if isinstance(message.get("content"), str):
        restored["content"] = restore_text(message["content"], mapping)
    if isinstance(message.get("tool_calls"), list):
        escaped = json_escaped(mapping)
        restored["tool_calls"] = [_restore_call(call, escaped) for call in message["tool_calls"]]
    return {**choice, "message": restored}


def _restore_call(call: Any, escaped: Mapping[str, str]) -> Any:
    arguments = _arguments(call)
    if arguments is None:
        return call
    return {**call, "function": {**call["function"], "arguments": restore_text(arguments, escaped)}}
