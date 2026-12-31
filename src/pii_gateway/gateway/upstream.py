"""HTTP client for the upstream OpenAI-compatible server, with explicit error mapping."""

import json
import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any, Final

import httpx

from pii_gateway.config import Settings
from pii_gateway.errors import (
    UpstreamProtocolError,
    UpstreamStatusError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)

LOGGER = logging.getLogger(__name__)
_MAX_ERROR_MESSAGE: Final = 300
_CREDENTIALS_REFUSED: Final = "the upstream LLM server refused the gateway's credentials"


class UpstreamClient:
    """Talks to exactly one upstream, configured at start-up (no request-chosen URLs)."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: httpx.Timeout,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout,
            headers=headers,
            transport=transport,
            follow_redirects=False,
        )

    @classmethod
    def from_settings(
        cls, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> "UpstreamClient":
        timeout = httpx.Timeout(settings.read_timeout_s, connect=settings.connect_timeout_s)
        api_key = settings.upstream_api_key
        return cls(
            str(settings.upstream_base_url),
            timeout=timeout,
            api_key=api_key.get_secret_value() if api_key else None,
            transport=transport,
        )

    async def chat_completion(self, body: Mapping[str, Any]) -> dict[str, Any]:
        request = self._client.build_request("POST", "chat/completions", json=body)
        response = await self._send(request, stream=False)
        return _json_object(_checked(response))

    async def open_chat_stream(self, body: Mapping[str, Any]) -> httpx.Response:
        """Start a streaming completion. The caller must ``aclose()`` the response."""
        request = self._client.build_request("POST", "chat/completions", json=body)
        response = await self._send(request, stream=True)
        if response.is_error:
            try:
                with _mapped_transport_errors():
                    await response.aread()
                _checked(response)
            finally:
                await response.aclose()
        return response

    async def list_models(self) -> dict[str, Any]:
        response = await self._send(self._client.build_request("GET", "models"), stream=False)
        return _json_object(_checked(response))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _send(self, request: httpx.Request, *, stream: bool) -> httpx.Response:
        with _mapped_transport_errors():
            return await self._client.send(request, stream=stream)


@contextmanager
def _mapped_transport_errors() -> Iterator[None]:
    """Turn httpx network failures (sending, or reading a body) into gateway errors."""
    try:
        yield
    except httpx.TimeoutException as error:
        msg = "the upstream LLM server did not answer in time"
        raise UpstreamTimeoutError(msg) from error
    except httpx.TransportError as error:
        msg = "the upstream LLM server is unreachable"
        raise UpstreamUnavailableError(msg) from error


def _checked(response: httpx.Response) -> httpx.Response:
    if not response.is_error:
        return response
    error = UpstreamStatusError(response.status_code, _error_message(response))
    if error.refuses_gateway_credentials:
        # The upstream's explanation can quote part of the key: operators only.
        LOGGER.warning("%s (HTTP %d): %s", _CREDENTIALS_REFUSED, error.status_code, error)
        raise UpstreamStatusError(error.status_code, _CREDENTIALS_REFUSED) from error
    raise error


def _error_message(response: httpx.Response) -> str:
    """The upstream's own error message if it sent one (it only ever saw placeholders)."""
    fallback = f"upstream answered HTTP {response.status_code}"
    try:
        payload = response.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return fallback
    error = payload.get("error") if isinstance(payload, dict) else None
    message = error.get("message") if isinstance(error, dict) else error
    return str(message)[:_MAX_ERROR_MESSAGE] if message else fallback


def _json_object(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        msg = "the upstream LLM server returned invalid JSON"
        raise UpstreamProtocolError(msg) from error
    if not isinstance(payload, dict):
        msg = "the upstream LLM server returned a JSON value that is not an object"
        raise UpstreamProtocolError(msg)
    return payload
