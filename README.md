# DomaStay MCP

Authenticated, read-only MCP service for the existing DomaStay API. It exposes
twelve staff tools over Streamable HTTP at `http://127.0.0.1:8002/mcp`, plus
booking guidance and authorized property-context resources.

This repository runs independently of the API. It needs an API origin, an
operator API access token/UUID, and a separate MCP bearer digest. It does not
need database credentials, a JWT signing secret, or a model API key.

Follow [the operator guide](docs/mcp-server.md) for credential setup, client
configuration, debugging, renewal, and the optional Docker service.

```bash
uv sync --frozen --extra mcp
cp .env.mcp.example .env.mcp
# Fill in the four required settings, then start the API separately.
uv run --frozen --extra mcp python -m staydoma_mcp
```

To check the implementation:

```bash
uv run --frozen --extra mcp python -m pytest -q
uv run --frozen --extra mcp ruff check src tests examples main.py
uv run --frozen --extra mcp ruff format --check src tests examples main.py
```

The [MCP package](src/staydoma_mcp) keeps FastMCP tool and resource handlers at
the protocol boundary. The feature services handle property discovery,
inventory, and reservations through one DomaStay API client. Tests cover unit
behavior, integration with a mocked API, and the HTTP protocol.

Python 3.13+ and FastMCP 4.2.0 are pinned by the project/lockfile. HTTP tests
exercise MCP 2025-11-25 and 2026-07-28. Write tools and independent-user OAuth
are later milestones in [the plan](docs/mcp-server-plan.md).
