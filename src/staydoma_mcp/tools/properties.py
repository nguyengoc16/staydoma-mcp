from uuid import UUID

from fastmcp import Context, FastMCP
from fastmcp.tools import ToolResult

from staydoma_mcp.schemas import Limit, Offset, OrganizationSummary, PropertySummary, UserSummary
from staydoma_mcp.tools.common import get_runtime, invoke, read_tool


def register_properties(mcp: FastMCP) -> None:
    @read_tool(
        mcp, UserSummary, description="Read the authenticated staff operator's minimal profile."
    )
    async def get_current_user(ctx: Context) -> ToolResult:
        return await invoke(get_runtime(ctx).properties.get_current_user)

    @read_tool(
        mcp, list[OrganizationSummary], description="List the operator's organizations, one page."
    )
    async def list_organizations(ctx: Context, offset: Offset = 0, limit: Limit = 50) -> ToolResult:
        return await invoke(
            get_runtime(ctx).properties.list_organizations, offset=offset, limit=limit
        )

    @read_tool(
        mcp,
        list[PropertySummary],
        description="Discover accessible properties, one raw page. Continue at next_offset even when data is empty.",
    )
    async def list_properties(ctx: Context, offset: Offset = 0, limit: Limit = 50) -> ToolResult:
        return await invoke(get_runtime(ctx).properties.list_properties, offset=offset, limit=limit)

    @read_tool(
        mcp,
        PropertySummary,
        description="Read authorized property metadata, including its IANA timezone and currency.",
    )
    async def get_property(property_id: UUID, ctx: Context) -> ToolResult:
        return await invoke(get_runtime(ctx).properties.get_property, property_id=property_id)
