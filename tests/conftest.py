import hashlib

import httpx
import pytest
import pytest_asyncio

from staydoma_mcp.api_client import DomaStayAPIClient
from staydoma_mcp.auth import OperatorTokenVerifier
from staydoma_mcp.config import MCPSettings
from staydoma_mcp.runtime import Runtime
from staydoma_mcp.server import create_server
from tests.support import API_TOKEN, MCP_TOKEN, USER, Backend


@pytest.fixture
def settings():
    return MCPSettings(
        _env_file=None,
        api_base_url="http://127.0.0.1:8001",
        access_token=API_TOKEN,
        operator_user_id=USER,
        token_sha256=hashlib.sha256(MCP_TOKEN.encode()).hexdigest(),
    )


@pytest.fixture
def backend():
    return Backend()


@pytest_asyncio.fixture
async def principal(monkeypatch, settings):
    token = await OperatorTokenVerifier(settings).verify_token(MCP_TOKEN)
    monkeypatch.setattr("staydoma_mcp.auth.get_access_token", lambda: token)
    return token


@pytest.fixture
def mock_read_server(settings, backend):
    return create_server(settings, transport=httpx.MockTransport(backend))


@pytest_asyncio.fixture
async def runtime(settings, backend, principal):
    async with DomaStayAPIClient(settings, transport=httpx.MockTransport(backend)) as api:
        yield Runtime(settings, api)
