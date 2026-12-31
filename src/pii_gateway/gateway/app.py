"""FastAPI application factory and routes."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from pii_gateway import __version__
from pii_gateway.config import Settings
from pii_gateway.errors import (
    BlockedByPolicyError,
    InvalidRequestError,
    PiiGatewayError,
    RequestTooLargeError,
)
from pii_gateway.factory import build_pseudonymiser
from pii_gateway.gateway.audit import AuditTrail
from pii_gateway.gateway.chat import (
    collect_texts,
    replace_texts,
    restore_completion,
    validate_chat_request,
)
from pii_gateway.gateway.responses import classify, error_payload, error_response
from pii_gateway.gateway.sse import restore_sse, sse_event
from pii_gateway.gateway.upstream import UpstreamClient
from pii_gateway.pseudonymiser import Pseudonymiser

LOGGER = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    pseudonymiser: Pseudonymiser | None = None,
    upstream: UpstreamClient | None = None,
) -> FastAPI:
    """Build the app. Collaborators can be injected (tests, benchmarks)."""
    settings = settings or Settings()
    pseudonymiser = pseudonymiser or build_pseudonymiser(settings)
    upstream = upstream or UpstreamClient.from_settings(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await upstream.aclose()

    app = FastAPI(title="PII redaction gateway", version=__version__, lifespan=lifespan)
    app.include_router(_router(settings, pseudonymiser, upstream))
    return app


def _router(
    settings: Settings, pseudonymiser: Pseudonymiser, upstream: UpstreamClient
) -> APIRouter:
    router = APIRouter()

    @router.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @router.get("/v1/models")
    async def models() -> Response:
        trail = AuditTrail(endpoint="models")
        try:
            payload = await upstream.list_models()
        except PiiGatewayError as error:
            return _failed(error, trail)
        trail.emit(200, "ok")
        return JSONResponse(payload, headers={"x-request-id": trail.request_id})

    proxy = _ChatProxy(settings, pseudonymiser, upstream)

    @router.post("/v1/chat/completions")
    async def chat_completions(request: Request) -> Response:
        return await proxy.handle(request)

    return router


@dataclass(frozen=True, slots=True)
class _ChatProxy:
    """Validate -> pseudonymise -> forward -> restore, auditing whichever stage fails."""

    settings: Settings
    pseudonymiser: Pseudonymiser
    upstream: UpstreamClient

    async def handle(self, request: Request) -> Response:
        trail = AuditTrail(endpoint="chat.completions")
        try:
            body = await read_json_body(request, self.settings.max_request_bytes)
            chat = validate_chat_request(body)
        except PiiGatewayError as error:
            return _failed(error, trail)
        trail = trail.with_request(chat.model, chat.stream)
        messages: list[dict[str, Any]] = body["messages"]
        try:
            # Detection is CPU-bound (regexes, phonenumbers): keep it off the event loop.
            texts = collect_texts(messages)
            batch = await run_in_threadpool(self.pseudonymiser.pseudonymise, texts)
        except BlockedByPolicyError as error:
            return _failed(error, trail.with_counts(error.counts, {}))
        trail = trail.with_counts(batch.entity_counts, batch.action_counts)
        forwarded = {**body, "messages": replace_texts(messages, iter(batch.texts))}
        try:
            return await self._forward(forwarded, chat.stream, batch.restore_map, trail)
        except PiiGatewayError as error:
            return _failed(error, trail)

    async def _forward(
        self, body: dict[str, Any], stream: bool, mapping: Mapping[str, str], trail: AuditTrail
    ) -> Response:
        headers = {"x-request-id": trail.request_id}
        if stream:
            upstream_response = await self.upstream.open_chat_stream(body)
            return StreamingResponse(
                _relay(upstream_response, mapping, trail),
                media_type="text/event-stream",
                headers={**headers, "cache-control": "no-cache"},
            )
        payload = await self.upstream.chat_completion(body)
        trail.emit(200, "ok")
        return JSONResponse(restore_completion(payload, mapping), headers=headers)


async def _relay(
    upstream_response: httpx.Response, mapping: Mapping[str, str], trail: AuditTrail
) -> AsyncIterator[bytes]:
    outcome = "error"  # anything not handled below is a bug, not a disconnect
    try:
        async for event in restore_sse(upstream_response.aiter_lines(), mapping):
            yield event
        outcome = "ok"
    except httpx.RequestError:  # network failures, and undecodable bodies (DecodingError)
        outcome = "stream_error"
        LOGGER.warning("upstream stream interrupted (request_id=%s)", trail.request_id)
        payload = error_payload(
            "the upstream stream was interrupted", "upstream_error", "upstream_stream_error"
        )
        yield sse_event(json.dumps(payload))
    except (asyncio.CancelledError, GeneratorExit):
        outcome = "client_disconnected"
        raise
    finally:
        await upstream_response.aclose()
        trail.emit(200, outcome)


def _failed(error: PiiGatewayError, trail: AuditTrail) -> Response:
    status, _, _, outcome = classify(error)
    trail.emit(status, outcome)
    return error_response(error, trail.request_id)


async def read_json_body(request: Request, limit: int) -> dict[str, Any]:
    """Read at most ``limit`` bytes and parse a JSON object (413 / 400 otherwise)."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise RequestTooLargeError(f"request body exceeds {limit} bytes")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise RequestTooLargeError(f"request body exceeds {limit} bytes")
        chunks.append(chunk)
    try:
        body = json.loads(b"".join(chunks))
    except ValueError as error:  # JSONDecodeError and UnicodeDecodeError
        raise InvalidRequestError("request body must be valid JSON") from error
    if not isinstance(body, dict):
        raise InvalidRequestError("request body must be a JSON object")
    return body
