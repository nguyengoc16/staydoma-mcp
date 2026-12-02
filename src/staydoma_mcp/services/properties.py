"""Staff, organization, and property operations."""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from staydoma_mcp.errors import AdapterError
from staydoma_mcp.formatters import detail_result, page_result
from staydoma_mcp.schemas import Envelope, OrganizationSummary, PropertySummary, UserSummary
from staydoma_mcp.services.common import Service, operation


class PropertiesService(Service):
    @operation
    async def get_current_user(self) -> Envelope[UserSummary]:
        response = await self.api.get_current_user(credential=self._credential())
        return detail_result(
            UserSummary,
            response,
            max_output_bytes=self.settings.max_output_bytes,
            record_id=self.settings.operator_user_id,
        )

    @operation
    async def list_organizations(
        self, offset: int = 0, limit: int = 50
    ) -> Envelope[list[OrganizationSummary]]:
        response = await self.api.list_organizations(offset, limit, credential=self._credential())
        return page_result(
            OrganizationSummary,
            response,
            max_output_bytes=self.settings.max_output_bytes,
            offset=offset,
            limit=limit,
        )

    @operation
    async def list_properties(
        self, offset: int = 0, limit: int = 50
    ) -> Envelope[list[PropertySummary]]:
        response = await self.api.list_properties(offset, limit, credential=self._credential())
        return page_result(
            PropertySummary,
            response,
            max_output_bytes=self.settings.max_output_bytes,
            offset=offset,
            limit=limit,
            include=lambda item: self.policy.allows(item.id),
        )

    @operation
    async def get_property(self, property_id: UUID) -> Envelope[PropertySummary]:
        self.policy.require_property(property_id)
        response = await self.api.get_property(property_id, credential=self._credential())
        return detail_result(
            PropertySummary,
            response,
            max_output_bytes=self.settings.max_output_bytes,
            property_id=property_id,
            record_id=property_id,
        )

    @operation
    async def resolve_local_date(
        self, property_id: UUID, relative: str, *, now: datetime | None = None
    ) -> date:
        """For trusted composed workflows; models use ISO dates in the twelve tools."""
        if relative not in {"today", "tomorrow", "yesterday"}:
            raise AdapterError("invalid_arguments")
        prop = await self._property(property_id)
        local = (now or datetime.now(UTC)).astimezone(ZoneInfo(prop.timezone)).date()
        return local + timedelta(days={"today": 0, "tomorrow": 1, "yesterday": -1}[relative])
