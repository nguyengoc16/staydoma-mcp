"""Reference bearer-authenticated HTTP client. Run with the MCP extra installed."""

import asyncio
import os

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport


async def main() -> None:
    transport = StreamableHttpTransport(
        os.environ.get("DOMASTAY_MCP_URL", "http://127.0.0.1:8002/mcp"),
        auth=os.environ["DOMASTAY_MCP_CLIENT_TOKEN"],
    )
    async with Client(transport, timeout=30) as client:
        tools = await client.list_tools()
        assert len(tools) == 12
        result = await client.call_tool("domastay_get_current_user", {})
        print(result.structured_content)


if __name__ == "__main__":
    asyncio.run(main())
