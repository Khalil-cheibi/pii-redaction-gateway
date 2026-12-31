"""Maps internal errors to OpenAI-style error responses with sensible HTTP statuses."""

from typing import Final

import httpx
from fastapi.responses import JSONResponse

from pii_gateway.errors import (
    BlockedByPolicyError,
    InvalidRequestError,
    PiiGatewayError,
    RequestTooLargeError,
    UpstreamError,
    UpstreamProtocolError,
    UpstreamStatusError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)

POLICY_BLOCKED_CODE: Final = "pii_policy_blocked"
_BAD_GATEWAY: Final = 502
_CLIENT_ERROR: Final = "invalid_request_error"
_UPSTREAM_ERROR: Final = "upstream_error"
# (exception type, HTTP status, OpenAI error type, error code, audit outcome); first match wins.
_MAPPING: Final = (
    (BlockedByPolicyError, 400, _CLIENT_ERROR, POLICY_BLOCKED_CODE, "blocked"),
    (RequestTooLargeError, 413, _CLIENT_ERROR, "request_too_large", "rejected"),
    (InvalidRequestError, 400, _CLIENT_ERROR, "invalid_request", "rejected"),
    (UpstreamTimeoutError, 504, _UPSTREAM_ERROR, "upstream_timeout", "upstream_error"),
    (
        UpstreamUnavailableError,
        _BAD_GATEWAY,
        _UPSTREAM_ERROR,
        "upstream_unavailable",
        "upstream_error",
    ),
    (
        UpstreamProtocolError,
        _BAD_GATEWAY,
        _UPSTREAM_ERROR,
        "upstream_protocol_error",
        "upstream_error",
    ),
)


def error_payload(message: str, error_type: str, code: str) -> dict[str, object]:
    return {"error": {"message": message, "type": error_type, "param": None, "code": code}}


def classify(error: PiiGatewayError) -> tuple[int, str, str, str]:
    """Return (HTTP status, error type, code, audit outcome) for an error."""
    if isinstance(error, UpstreamStatusError):
        # Client mistakes reported by the upstream (unknown model, bad parameter) keep their
        # status; upstream failures become 502 Bad Gateway.
        client_error = httpx.codes.is_client_error(error.status_code)
        status = error.status_code if client_error else _BAD_GATEWAY
        return status, _UPSTREAM_ERROR, f"upstream_http_{error.status_code}", "upstream_error"
    for error_class, status, error_type, code, outcome in _MAPPING:
        if isinstance(error, error_class):
            return status, error_type, code, outcome
    fallback_type = _UPSTREAM_ERROR if isinstance(error, UpstreamError) else "server_error"
    return 500, fallback_type, "internal_error", "error"


def error_response(error: PiiGatewayError, request_id: str) -> JSONResponse:
    status, error_type, code, _ = classify(error)
    return JSONResponse(
        error_payload(str(error), error_type, code),
        status_code=status,
        headers={"x-request-id": request_id},
    )
