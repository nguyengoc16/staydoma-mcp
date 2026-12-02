"""Services and client shared for the lifetime of the server."""

from staydoma_mcp.api_client import DomaStayAPIClient
from staydoma_mcp.config import MCPSettings
from staydoma_mcp.policy import MCPPolicy
from staydoma_mcp.services.inventory import InventoryService
from staydoma_mcp.services.properties import PropertiesService
from staydoma_mcp.services.reservations import ReservationsService


class Runtime:
    def __init__(self, settings: MCPSettings, api: DomaStayAPIClient):
        self.settings = settings
        self._api = api
        policy = MCPPolicy(settings)
        self.properties = PropertiesService(settings, api, policy)
        self.inventory = InventoryService(settings, api, policy)
        self.reservations = ReservationsService(settings, api, policy)

    async def ready(self) -> bool:
        return await self._api.ready()
