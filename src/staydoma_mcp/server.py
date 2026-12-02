"""Factory, lifespan, HTTP options, and status-only operational probes."""

import httpx
from fastmcp import FastMCP
from fastmcp.server.lifespan import lifespan
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from staydoma_mcp.api_client import DomaStayAPIClient
from staydoma_mcp.auth import OperatorTokenVerifier
from staydoma_mcp.config import MCPSettings
from staydoma_mcp.resources import register_resources
from staydoma_mcp.runtime import Runtime
from staydoma_mcp.tools import register_read_tools


def http_options(settings: MCPSettings) -> dict:
    options = {
        "path": "/mcp",
        "stateless_http": True,
        "json_response": False,
        "host_origin_protection": True,
        "allowed_hosts": settings.allowed_hosts,
        "allowed_origins": settings.allowed_origins,
    }
    if settings.allowed_origins:
        options["middleware"] = [
            Middleware(
                CORSMiddleware,
                allow_origins=settings.allowed_origins,
                allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
                allow_headers=[
                    "Authorization",
                    "Content-Type",
                    "Accept",
                    "Last-Event-ID",
                    "Mcp-Protocol-Version",
                    "Mcp-Session-Id",
                    "Mcp-Method",
                    "Mcp-Name",
                ],
                expose_headers=["Mcp-Session-Id", "WWW-Authenticate"],
            )
        ]
    return options


def register_health_routes(mcp: FastMCP, state: dict[str, Runtime]) -> None:
    @mcp.custom_route("/health/live", methods=["GET"])
    async def live(request):
        return JSONResponse({"status": "ok"})

    @mcp.custom_route("/health/ready", methods=["GET"])
    async def ready(request):
        runtime = state.get("runtime")
        healthy = runtime is not None and await runtime.ready()
        return JSONResponse(
            {"status": "ok" if healthy else "unavailable"},
            status_code=200 if healthy else 503,
        )


def create_server(
    settings: MCPSettings | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastMCP:
    settings = settings if settings is not None else MCPSettings()
    state: dict[str, Runtime] = {}

    @lifespan
    async def api_lifespan(server: FastMCP):
        async with DomaStayAPIClient(settings, transport=transport) as api:
            await api.validate_operator()
            runtime = Runtime(settings, api)
            state["runtime"] = runtime
            try:
                yield {"runtime": runtime}
            finally:
                state.clear()

    mcp = FastMCP(
        "DomaStay",
        auth=OperatorTokenVerifier(settings),
        lifespan=api_lifespan,
        mask_error_details=True,
        strict_input_validation=True,
    )
    register_read_tools(mcp)
    register_resources(mcp)
    register_health_routes(mcp, state)
    return mcp
