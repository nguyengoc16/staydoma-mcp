"""Isolated configuration for the HTTP adapter."""

import ipaddress
import math
import re
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def validate_origin(value: str, *, private_http: bool = False) -> str:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ValueError("Expected an HTTP(S) origin") from None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or "?" in value
        or "#" in value
        or any(c.isspace() for c in value)
        or "*" in value
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise ValueError("Expected a fixed HTTP(S) origin without credentials or a path")
    if private_http and parsed.scheme == "http":
        host = parsed.hostname
        try:
            address = ipaddress.ip_address(host)
            local = address.is_loopback or (
                address.is_private and not address.is_unspecified and not address.is_reserved
            )
        except ValueError:
            # Single-label service names support a private Compose network.
            local = host == "localhost" or bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", host))
        if not local:
            raise ValueError("Untrusted API origins require HTTPS")
    return value.rstrip("/")


class MCPSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DOMASTAY_MCP_",
        env_file=".env.mcp",
        extra="ignore",
        hide_input_in_errors=True,
        frozen=True,
    )

    api_base_url: str
    access_token: SecretStr = Field(repr=False)
    operator_user_id: UUID
    token_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", repr=False)
    host: str = "127.0.0.1"
    port: int = Field(default=8002, ge=1, le=65535)
    allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1", "localhost"])
    allowed_origins: list[str] = Field(default_factory=list)
    allowed_property_ids: frozenset[UUID] | None = None
    enable_writes: bool = False
    request_timeout_seconds: float = Field(default=10, gt=0)
    tool_deadline_seconds: float = Field(default=20, gt=0)
    max_response_bytes: int = Field(default=2097152, gt=0)
    max_output_bytes: int = Field(default=524288, gt=0)
    max_calendar_days: int = Field(default=31, ge=1, le=365)
    max_pages: int = Field(default=10, ge=1, le=100)
    max_availability_options: int = Field(default=50, gt=0)

    @field_validator("api_base_url")
    @classmethod
    def api_origin(cls, value: str) -> str:
        return validate_origin(value, private_http=True)

    @field_validator("access_token")
    @classmethod
    def credential(cls, value: SecretStr) -> SecretStr:
        token = value.get_secret_value()
        if not token or any(c.isspace() for c in token):
            raise ValueError("A nonempty API credential without whitespace is required")
        return value

    @field_validator("allowed_hosts")
    @classmethod
    def trusted_hosts(cls, values: list[str]) -> list[str]:
        if not values or any(
            not re.fullmatch(r"(?:[a-zA-Z0-9][a-zA-Z0-9.-]*|\[[0-9a-fA-F:]+\])", v) for v in values
        ):
            raise ValueError("Explicit Host names without wildcards or ports are required")
        return values

    @field_validator("allowed_origins")
    @classmethod
    def trusted_origins(cls, values: list[str]) -> list[str]:
        return [validate_origin(value) for value in values]

    @field_validator("request_timeout_seconds", "tool_deadline_seconds")
    @classmethod
    def finite_timeout(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Timeout must be finite")
        return value

    @model_validator(mode="after")
    def reads_only(self):
        if self.enable_writes:
            raise ValueError("Write tools require a later approval implementation")
        return self
