"""Deployment restrictions that only narrow upstream permissions."""

from uuid import UUID

from staydoma_mcp.config import MCPSettings
from staydoma_mcp.errors import AdapterError


class MCPPolicy:
    def __init__(self, settings: MCPSettings):
        self.allowed_property_ids = settings.allowed_property_ids

    def allows(self, property_id: UUID) -> bool:
        return self.allowed_property_ids is None or property_id in self.allowed_property_ids

    def require_property(self, property_id: UUID) -> None:
        if not self.allows(property_id):
            raise AdapterError("permission_denied")

    def filter_properties(self, rows: list[dict]) -> list[dict]:
        try:
            return [row for row in rows if self.allows(UUID(row["id"]))]
        except (KeyError, ValueError, TypeError):
            raise AdapterError("backend_invalid_response") from None
