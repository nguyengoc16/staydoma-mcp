"""Room inventory, availability, and pricing operations."""

from datetime import date
from uuid import UUID

from staydoma_mcp.errors import AdapterError
from staydoma_mcp.formatters import (
    cap_items,
    page_result,
    project,
    require_complete_days,
    result_meta,
    validate_interval,
)
from staydoma_mcp.schemas import (
    AvailabilityOutput,
    CalendarEntry,
    Envelope,
    RatePlanSummary,
    RoomSummary,
    RoomTypeSummary,
)
from staydoma_mcp.services.common import Service, operation


class InventoryService(Service):
    @operation
    async def list_room_types(
        self, property_id: UUID, offset: int = 0, limit: int = 50
    ) -> Envelope[list[RoomTypeSummary]]:
        prop = await self._property(property_id)
        response = await self.api.list_room_types(
            property_id, offset, limit, credential=self._credential()
        )
        return page_result(
            RoomTypeSummary,
            response,
            max_output_bytes=self.settings.max_output_bytes,
            offset=offset,
            limit=limit,
            property_id=property_id,
            currency=prop.currency,
        )

    @operation
    async def list_rooms(
        self,
        property_id: UUID,
        room_type_id: UUID | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> Envelope[list[RoomSummary]]:
        self.policy.require_property(property_id)
        response = await self.api.list_rooms(
            property_id,
            room_type_id,
            offset,
            limit,
            credential=self._credential(),
        )
        result = page_result(
            RoomSummary,
            response,
            max_output_bytes=self.settings.max_output_bytes,
            offset=offset,
            limit=limit,
            property_id=property_id,
        )
        if room_type_id and any(row.room_type_id != room_type_id for row in result.data):
            raise AdapterError("backend_invalid_response", request_id=response.request_id)
        return result

    @operation
    async def list_rate_plans(
        self, property_id: UUID, offset: int = 0, limit: int = 50
    ) -> Envelope[list[RatePlanSummary]]:
        self.policy.require_property(property_id)
        response = await self.api.list_rate_plans(
            property_id, offset, limit, credential=self._credential()
        )
        return page_result(
            RatePlanSummary,
            response,
            max_output_bytes=self.settings.max_output_bytes,
            offset=offset,
            limit=limit,
            property_id=property_id,
        )

    @operation
    async def search_availability(
        self,
        property_id: UUID,
        check_in: date,
        check_out: date,
        adults: int = 2,
        children: int = 0,
        quantity: int = 1,
    ) -> Envelope[AvailabilityOutput]:
        validate_interval(check_in, check_out)
        self.policy.require_property(property_id)
        response = await self.api.search_availability(
            property_id,
            check_in,
            check_out,
            adults,
            children,
            quantity,
            credential=self._credential(),
        )
        data = project(AvailabilityOutput, response.data)
        if data.check_in != check_in or data.check_out != check_out:
            raise AdapterError("backend_invalid_response", request_id=response.request_id)
        for option in data.options:
            require_complete_days(option.nightly_prices, check_in, check_out)
            require_complete_days(option.daily_inventory, check_in, check_out)
            if option.quantity != quantity or option.available_quantity < quantity:
                raise AdapterError("backend_invalid_response", request_id=response.request_id)
        result = Envelope[AvailabilityOutput](
            data=data,
            meta=result_meta(
                response,
                property_id,
                warnings=[
                    "Availability is a quote, subject to online-booking rules and current inventory."
                ],
            ),
        )
        return cap_items(
            result,
            data.options,
            self.settings.max_output_bytes,
            count_limit=self.settings.max_availability_options,
        )

    @operation
    async def get_calendar(
        self,
        property_id: UUID,
        start_date: date,
        end_date: date,
        room_type_id: UUID | None = None,
    ) -> Envelope[list[CalendarEntry]]:
        validate_interval(start_date, end_date, maximum=self.settings.max_calendar_days)
        self.policy.require_property(property_id)
        response = await self.api.get_calendar(
            property_id,
            start_date,
            end_date,
            room_type_id,
            credential=self._credential(),
        )
        if not isinstance(response.data, list):
            raise AdapterError("backend_invalid_response", request_id=response.request_id)
        data = [project(CalendarEntry, row) for row in response.data]
        for entry in data:
            require_complete_days(entry.days, start_date, end_date)
            if room_type_id and entry.room_type_id != room_type_id:
                raise AdapterError("backend_invalid_response", request_id=response.request_id)
        result = Envelope[list[CalendarEntry]](data=data, meta=result_meta(response, property_id))
        return cap_items(result, result.data, self.settings.max_output_bytes)
