"""Authentication, deadlines, and API access shared by feature services."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Concatenate
from uuid import UUID, uuid4

from pydantic import SecretStr

from staydoma_mcp import auth
from staydoma_mcp.api_client import DomaStayAPIClient
from staydoma_mcp.config import MCPSettings
from staydoma_mcp.errors import AdapterError
from staydoma_mcp.formatters import project
from staydoma_mcp.policy import MCPPolicy
from staydoma_mcp.schemas import PropertySummary

logger = logging.getLogger(__name__)


class Service:
    def __init__(self, settings: MCPSettings, api: DomaStayAPIClient, policy: MCPPolicy):
        self.settings = settings
        self.api = api
        self.policy = policy

    def _credential(self) -> SecretStr:
        auth.current_principal(self.settings)
        return self.settings.access_token

    async def _property(self, property_id: UUID) -> PropertySummary:
        self.policy.require_property(property_id)
        response = await self.api.get_property(property_id, credential=self._credential())
        return project(PropertySummary, response.data, record_id=property_id)


def operation[S: Service, **P, T](
    fn: Callable[Concatenate[S, P], Awaitable[T]],
) -> Callable[Concatenate[S, P], Awaitable[T]]:
    """One deadline and sanitized exception boundary per complete operation."""

    @wraps(fn)
    async def wrapped(self: S, /, *args: P.args, **kwargs: P.kwargs) -> T:
        try:
            async with asyncio.timeout(self.settings.tool_deadline_seconds):
                auth.current_principal(self.settings)
                return await fn(self, *args, **kwargs)
        except AdapterError as exc:
            if exc.data.code == "backend_invalid_response" and exc.request_id is None:
                exc.request_id = str(uuid4())
            raise
        except TimeoutError:
            raise AdapterError("backend_unavailable", retryable=True) from None
        except Exception:
            correlation = str(uuid4())
            logger.error("MCP operation failed; correlation_id=%s", correlation)
            raise AdapterError("internal_error", request_id=correlation) from None

    return wrapped
