"""Reservation reads, balances, and arrival/departure briefings."""

from datetime import date, timedelta
from uuid import UUID

from staydoma_mcp.api_client import APIResponse
from staydoma_mcp.errors import AdapterError
from staydoma_mcp.formatters import (
    detail_result,
    page_result,
    project,
    require_complete_days,
    require_fits,
    result_meta,
    validate_interval,
)
from staydoma_mcp.schemas import (
    BalanceOutput,
    Envelope,
    ReservationDetail,
    ReservationStatus,
    ReservationSummary,
)
from staydoma_mcp.services.common import Service, operation


class ReservationsService(Service):
    @operation
    async def list_reservations(
        self,
        property_id: UUID,
        status: ReservationStatus | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> Envelope[list[ReservationSummary]]:
        if start_date and end_date:
            validate_interval(start_date, end_date)
        self.policy.require_property(property_id)
        response = await self.api.list_reservations(
            property_id,
            status,
            start_date,
            end_date,
            offset,
            limit,
            credential=self._credential(),
        )
        return page_result(
            ReservationSummary,
            response,
            max_output_bytes=self.settings.max_output_bytes,
            offset=offset,
            limit=limit,
            property_id=property_id,
        )

    @operation
    async def get_reservation(
        self, property_id: UUID, reservation_id: UUID
    ) -> Envelope[ReservationDetail]:
        self.policy.require_property(property_id)
        response = await self.api.get_reservation(
            property_id,
            reservation_id,
            credential=self._credential(),
        )
        result = detail_result(
            ReservationDetail,
            response,
            max_output_bytes=self.settings.max_output_bytes,
            property_id=property_id,
            record_id=reservation_id,
        )
        for line in result.data.rooms:
            if line.property_id != property_id or line.reservation_id != reservation_id:
                raise AdapterError("backend_invalid_response", request_id=response.request_id)
            if line.check_in != result.data.check_in or line.check_out != result.data.check_out:
                raise AdapterError("backend_invalid_response", request_id=response.request_id)
            require_complete_days(line.nightly_prices, line.check_in, line.check_out)
        return result

    @operation
    async def get_reservation_balance(
        self, property_id: UUID, reservation_id: UUID
    ) -> Envelope[BalanceOutput]:
        self.policy.require_property(property_id)
        response = await self.api.get_reservation_balance(
            property_id,
            reservation_id,
            credential=self._credential(),
        )
        return detail_result(
            BalanceOutput,
            response,
            max_output_bytes=self.settings.max_output_bytes,
            property_id=property_id,
        )

    @operation
    async def arrival_departure_briefing(self, property_id: UUID, day: date) -> Envelope:
        """Bounded composition using the API's exclusive overlap filter."""
        self.policy.require_property(property_id)
        arrivals, departures = [], []
        offset = 0
        response = APIResponse([], None)
        incomplete = False
        for page_number in range(self.settings.max_pages):
            response = await self.api.list_reservations(
                property_id,
                start_date=day - timedelta(days=1),
                end_date=day + timedelta(days=1),
                offset=offset,
                limit=100,
                credential=self._credential(),
            )
            if not isinstance(response.data, list) or len(response.data) > 100:
                raise AdapterError("backend_invalid_response", request_id=response.request_id)
            for row in response.data:
                item = project(ReservationSummary, row, property_id=property_id)
                if item.status in {"cancelled", "no_show"}:
                    continue
                if item.check_in == day:
                    arrivals.append(item)
                if item.check_out == day:
                    departures.append(item)
            offset += len(response.data)
            if len(response.data) < 100:
                break
            incomplete = page_number + 1 == self.settings.max_pages
        result = Envelope(
            data={"date": day, "arrivals": arrivals, "departures": departures},
            meta=result_meta(
                response,
                property_id,
                truncated=incomplete,
                warnings=["Page limit reached; briefing is incomplete."] if incomplete else [],
            ),
        )
        return require_fits(result, self.settings.max_output_bytes)
