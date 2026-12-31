"""Runtime settings, read from ``PII_GATEWAY_*`` environment variables."""

from pathlib import Path

from pydantic import Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_UPSTREAM = "http://localhost:11434/v1"  # Ollama's OpenAI-compatible API


class Settings(BaseSettings):
    """Gateway configuration. The upstream is fixed here and never taken from a request."""

    model_config = SettingsConfigDict(env_prefix="PII_GATEWAY_", frozen=True, extra="ignore")

    upstream_base_url: HttpUrl = HttpUrl(DEFAULT_UPSTREAM)
    upstream_api_key: SecretStr | None = None
    policy_path: Path | None = None
    names_gazetteer_path: Path | None = None
    max_request_bytes: int = Field(default=1_048_576, gt=0)
    connect_timeout_s: float = Field(default=5.0, gt=0)
    read_timeout_s: float = Field(default=120.0, gt=0)
