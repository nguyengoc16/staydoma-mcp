"""Actual loopback HTTP tests; request principals are never monkeypatched."""

import asyncio
import json
import socket
from dataclasses import dataclass

import httpx
import pytest
import pytest_asyncio
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from staydoma_mcp.server import create_server, http_options
from tests.support import API_TOKEN, MCP_TOKEN, PROPERTY, USER


class TrackingTransport(httpx.MockTransport):
    closed = False

    async def aclose(self):
        self.closed = True
        await super().aclose()


@dataclass
class RunningServer:
    url: str
    server: uvicorn.Server
    task: asyncio.Task
    transport: TrackingTransport
    json_response: bool = False

    async def stop(self):
        self.server.should_exit = True
        await asyncio.wait_for(self.task, 5)


@pytest_asyncio.fixture
async def http_server(settings, backend, request):
    settings = settings.model_copy(update={"allowed_origins": ["http://localhost:3000"]})
    transport = TrackingTransport(backend)
    mcp = create_server(settings, transport=transport)
    json_response = getattr(request, "param", False)
    app = mcp.http_app(**(http_options(settings) | {"json_response": json_response}))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical", lifespan="on"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    running = RunningServer(f"http://127.0.0.1:{port}", server, task, transport, json_response)
    try:
        async with asyncio.timeout(5):
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("HTTP server did not start")
                await asyncio.sleep(0.01)
        yield running
    finally:
        if not task.done():
            await running.stop()
        sock.close()
        assert transport.closed


def legacy_request(method, arguments=None):
    if method == "initialize":
        params = {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        }
    else:
        params = arguments or {}
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}


def parse_response(response):
    if response.headers["content-type"].startswith("application/json"):
        return response.json()
    assert response.headers["content-type"].startswith("text/event-stream")
    lines = [
        line.removeprefix("data: ")
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    return json.loads(lines[-1])


@pytest.mark.asyncio
@pytest.mark.parametrize("token", [None, "wrong" * 10, API_TOKEN])
async def test_http_auth_401_before_business_calls(http_server, backend, token):
    headers = {"Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = "Bearer " + token
    async with httpx.AsyncClient() as http:
        before = len(backend.calls)
        response = await http.post(
            http_server.url + "/mcp", headers=headers, json=legacy_request("initialize")
        )
    assert response.status_code == 401
    assert len(backend.calls) == before
    assert API_TOKEN not in response.text


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,version", [("legacy", "2025-11-25"), ("2026-07-28", "2026-07-28")])
async def test_http_client_reconnects_stateless(http_server, mode, version):
    for _ in range(2):
        async with Client(
            StreamableHttpTransport(http_server.url + "/mcp", auth=MCP_TOKEN), mode=mode, timeout=3
        ) as client:
            assert client.protocol_version == version
            assert len(await client.list_tools()) == 12
            result = await client.call_tool("domastay_get_current_user", {})
            assert not result.is_error
            assert result.structured_content["data"]["id"] == str(USER)


@pytest.mark.asyncio
@pytest.mark.parametrize("http_server", [False, True], indirect=True)
async def test_json_and_sse_forms(http_server):
    headers = {
        "Authorization": "Bearer " + MCP_TOKEN,
        "Accept": "application/json, text/event-stream",
        "Mcp-Protocol-Version": "2025-11-25",
    }
    async with httpx.AsyncClient() as http:
        initialized = await http.post(
            http_server.url + "/mcp", headers=headers, json=legacy_request("initialize")
        )
        assert initialized.status_code == 200
        assert parse_response(initialized)["result"]["protocolVersion"] == "2025-11-25"
        called = await http.post(
            http_server.url + "/mcp",
            headers=headers,
            json=legacy_request(
                "tools/call",
                {
                    "name": "domastay_get_current_user",
                    "arguments": {},
                },
            ),
        )
        assert called.status_code == 200
        expected_type = "application/json" if http_server.json_response else "text/event-stream"
        assert called.headers["content-type"].startswith(expected_type)
        assert parse_response(called)["result"]["isError"] is False
        rejected = await http.post(
            http_server.url + "/mcp",
            headers={"Accept": headers["Accept"]},
            json=legacy_request("initialize"),
        )
        assert rejected.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "header,value", [("Host", "attacker.example"), ("Origin", "https://attacker.example")]
)
async def test_untrusted_host_origin_blocked(http_server, backend, header, value):
    async with httpx.AsyncClient() as http:
        before = len(backend.calls)
        response = await http.post(
            http_server.url + "/mcp",
            headers={
                "Authorization": "Bearer " + MCP_TOKEN,
                "Accept": "application/json, text/event-stream",
                header: value,
            },
            json=legacy_request("initialize"),
        )
    assert response.status_code in {400, 403, 421}
    assert len(backend.calls) == before


@pytest.mark.asyncio
async def test_trusted_browser_cors(http_server):
    async with httpx.AsyncClient() as http:
        response = await http.options(
            http_server.url + "/mcp",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization,Mcp-Protocol-Version",
            },
        )
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:3000"


@pytest.mark.asyncio
async def test_api_token_expiry_and_recovery(http_server, backend):
    async with Client(
        StreamableHttpTransport(http_server.url + "/mcp", auth=MCP_TOKEN), timeout=3
    ) as client:
        backend.status[f"/api/v1/properties/{PROPERTY}"] = 401
        result = await client.call_tool(
            "domastay_get_property", {"property_id": str(PROPERTY)}, raise_on_error=False
        )
        assert result.is_error
        assert result.structured_content["error"]["code"] == "authentication_required"
        backend.status[f"/api/v1/properties/{PROPERTY}"] = 403
        result = await client.call_tool(
            "domastay_get_property", {"property_id": str(PROPERTY)}, raise_on_error=False
        )
        assert result.is_error
        assert result.structured_content["error"]["code"] == "permission_denied"
        backend.status[f"/api/v1/properties/{PROPERTY}"] = 200
        assert not (
            await client.call_tool("domastay_get_property", {"property_id": str(PROPERTY)})
        ).is_error


@pytest.mark.asyncio
async def test_health_only_status_and_shutdown(http_server, backend):
    async with httpx.AsyncClient() as http:
        live = await http.get(http_server.url + "/health/live")
        ready = await http.get(http_server.url + "/health/ready")
        assert live.json() == ready.json() == {"status": "ok"}
        backend.status["/api/v1/auth/me"] = 401
        expired = await http.get(http_server.url + "/health/ready")
        assert expired.status_code == 503
        assert expired.json() == {"status": "unavailable"}
        backend.status["/api/v1/auth/me"] = 200
        backend.status["/health/ready"] = 503
        unavailable = await http.get(http_server.url + "/health/ready")
        assert unavailable.status_code == 503
        assert unavailable.json() == {"status": "unavailable"}
    await http_server.stop()
    assert http_server.transport.closed


@pytest.mark.asyncio
async def test_readiness_without_lifespan_is_unavailable(settings, backend):
    mcp = create_server(settings, transport=httpx.MockTransport(backend))
    app = mcp.http_app(**http_options(settings))
    # HTTPX's ASGI transport does not start the application lifespan.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://localhost"
    ) as http:
        ready = await http.get("/health/ready")
        assert ready.status_code == 503
        assert ready.json() == {"status": "unavailable"}
        assert backend.calls == []


@pytest.mark.asyncio
async def test_http_cancellation_keeps_service_usable(http_server, backend):
    entered = asyncio.Event()
    finished = asyncio.Event()
    root = f"/api/v1/properties/{PROPERTY}"

    async def delayed(request):
        if request.url.path == root:
            entered.set()
            try:
                await asyncio.sleep(0.2)
            finally:
                finished.set()
        return httpx.Response(200, json=backend.responses[request.url.path])

    backend.handler = delayed
    async with Client(
        StreamableHttpTransport(http_server.url + "/mcp", auth=MCP_TOKEN), timeout=3
    ) as client:
        task = asyncio.create_task(
            client.call_tool("domastay_get_property", {"property_id": str(PROPERTY)})
        )
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(finished.wait(), 2)
        assert not (await client.call_tool("domastay_get_current_user", {})).is_error
