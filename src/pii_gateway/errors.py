"""Exception hierarchy. Messages never contain the personal data being protected."""

from collections.abc import Mapping
from typing import Final

from pydantic import ValidationError

from pii_gateway.entities import EntityType


def describe_validation_error(error: ValidationError) -> str:
    """Field locations and messages only: pydantic's ``input`` could echo personal data."""
    return "; ".join(
        f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in error.errors()
    )


class PiiGatewayError(Exception):
    """Base class for every error raised by this package."""


class ConfigurationError(PiiGatewayError):
    """Invalid settings, policy file or gazetteer: fail fast at start-up."""


class PolicyError(ConfigurationError):
    """The YAML redaction policy is missing, malformed or uses unknown values."""


class BlockedByPolicyError(PiiGatewayError):
    """The request contains an entity type whose policy action is ``block``."""

    def __init__(self, counts: Mapping[EntityType, int]) -> None:
        self.counts = dict(sorted(counts.items()))
        summary = ", ".join(f"{entity.value} x{count}" for entity, count in self.counts.items())
        super().__init__(f"request blocked by the PII policy ({summary})")


class InvalidRequestError(PiiGatewayError):
    """The client request is malformed (bad JSON or missing fields)."""


class RequestTooLargeError(InvalidRequestError):
    """The client request body exceeds the configured size limit."""


class UpstreamError(PiiGatewayError):
    """The upstream LLM server failed or answered with an error."""


class UpstreamUnavailableError(UpstreamError):
    """Connection to the upstream failed."""


class UpstreamTimeoutError(UpstreamError):
    """The upstream did not answer in time."""


class UpstreamProtocolError(UpstreamError):
    """The upstream answered with something that is not a valid OpenAI-style payload."""


class UpstreamStatusError(UpstreamError):
    """The upstream answered with an HTTP error status."""

    # Client credentials are never forwarded: these refusals concern the gateway's own.
    CREDENTIAL_REFUSALS: Final = frozenset({401, 403, 407})

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(message)

    @property
    def refuses_gateway_credentials(self) -> bool:
        return self.status_code in self.CREDENTIAL_REFUSALS

    @property
    def is_client_mistake(self) -> bool:
        """A 4xx caused by the request itself (unknown model, bad parameter)."""
        return 400 <= self.status_code < 500 and not self.refuses_gateway_credentials


class MeasurementError(PiiGatewayError):
    """A measurement cannot produce meaningful results (e.g. the LLM never answered)."""
