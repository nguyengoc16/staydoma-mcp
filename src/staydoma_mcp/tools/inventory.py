from datetime import date
from uuid import UUID

from fastmcp import Context, FastMCP
from fastmcp.tools import ToolResult

from staydoma_mcp.schemas import (
    Adults,
    AvailabilityOutput,
    CalendarEntry,
    Children,
    Limit,
    Offset,
    Quantity,
    RatePlanSummary,
    RoomSummary,
    RoomTypeSummary,
)
from staydoma_mcp.tools.common import get_runtime, invoke, read_tool


def register_inventory(mcp: FastMCP) -> None:
    @read_tool(
        mcp,
        list[RoomTypeSummary],
        description="List room types and per-room occupancy limits. Prices use the property's currency.",
    )
    async def list_room_types(
        property_id: UUID,
        ctx: Context,
        offset: Offset = 0,
        limit: Limit = 50,
    ) -> ToolResult:
        return await invoke(
            get_runtime(ctx).inventory.list_room_types,
            property_id=property_id,
            offset=offset,
            limit=limit,
        )

    @read_tool(
        mcp,
        list[RoomSummary],
        description="List physical rooms, optionally filtered by room type, one page.",
    )
    async def list_rooms(
        property_id: UUID,
        ctx: Context,
        room_type_id: UUID | None = None,
        offset: Offset = 0,
        limit: Limit = 50,
    ) -> ToolResult:
        return await invoke(
            get_runtime(ctx).inventory.list_rooms,
            property_id=property_id,
            room_type_id=room_type_id,
            offset=offset,
            limit=limit,
        )

    @read_tool(
        mcp,
        list[RatePlanSummary],
        description="List authorized rate plans and meal/refund attributes, one page.",
    )
    async def list_rate_plans(
        property_id: UUID,
        ctx: Context,
        offset: Offset = 0,
        limit: Limit = 50,
    ) -> ToolResult:
        return await invoke(
            get_runtime(ctx).inventory.list_rate_plans,
            property_id=property_id,
            offset=offset,
            limit=limit,
        )

    @read_tool(
        mcp,
        AvailabilityOutput,
        description="Obtain an API-calculated availability quote for ISO property-local dates, checkout exclusive, at most 365 nights. Adults and children apply to each room. Online-booking rules apply; this does not guarantee a reservation.",
    )
    async def search_availability(
        property_id: UUID,
        check_in: date,
        check_out: date,
        ctx: Context,
        adults: Adults = 2,
        children: Children = 0,
        quantity: Quantity = 1,
    ) -> ToolResult:
        return await invoke(
            get_runtime(ctx).inventory.search_availability,
            property_id=property_id,
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            children=children,
            quantity=quantity,
        )

    @read_tool(
        mcp,
        list[CalendarEntry],
        description="Read room inventory for ISO property-local dates, end exclusive, default maximum 31 days. Use reservation lists for arrivals and departures.",
    )
    async def get_calendar(
        property_id: UUID,
        start_date: date,
        end_date: date,
        ctx: Context,
        room_type_id: UUID | None = None,
    ) -> ToolResult:
        return await invoke(
            get_runtime(ctx).inventory.get_calendar,
            property_id=property_id,
            start_date=start_date,
            end_date=end_date,
            room_type_id=room_type_id,
        )
