from datetime import date
from uuid import UUID

from fastmcp import Context, FastMCP
from fastmcp.tools import ToolResult

from staydoma_mcp.schemas import (
    BalanceOutput,
    Limit,
    Offset,
    ReservationDetail,
    ReservationStatus,
    ReservationSummary,
)
from staydoma_mcp.tools.common import get_runtime, invoke, read_tool


def register_reservations(mcp: FastMCP) -> None:
    @read_tool(
        mcp,
        list[ReservationSummary],
        description="List reservations overlapping [start_date, end_date), one page. For arrivals/departures on D query [D-1 day, D+1 day), page through bounded results, then select check_in/check_out equal to D. Exclude cancelled/no_show from operational briefings; disclose incomplete paging.",
    )
    async def list_reservations(
        property_id: UUID,
        ctx: Context,
        status: ReservationStatus | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        offset: Offset = 0,
        limit: Limit = 50,
    ) -> ToolResult:
        return await invoke(
            get_runtime(ctx).reservations.list_reservations,
            property_id=property_id,
            status=status,
            start_date=start_date,
            end_date=end_date,
            offset=offset,
            limit=limit,
        )

    @read_tool(
        mcp,
        ReservationDetail,
        description="Read an authorized reservation and complete room lines/prices, omitting guest contacts and notes.",
    )
    async def get_reservation(property_id: UUID, reservation_id: UUID, ctx: Context) -> ToolResult:
        return await invoke(
            get_runtime(ctx).reservations.get_reservation,
            property_id=property_id,
            reservation_id=reservation_id,
        )

    @read_tool(
        mcp,
        BalanceOutput,
        description="Read API-calculated totals, received/refunded funds and outstanding balance as decimal strings. Payments record external funds.",
    )
    async def get_reservation_balance(
        property_id: UUID,
        reservation_id: UUID,
        ctx: Context,
    ) -> ToolResult:
        return await invoke(
            get_runtime(ctx).reservations.get_reservation_balance,
            property_id=property_id,
            reservation_id=reservation_id,
        )
