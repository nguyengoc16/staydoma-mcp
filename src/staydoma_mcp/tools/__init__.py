from fastmcp import FastMCP

from staydoma_mcp.tools.inventory import register_inventory
from staydoma_mcp.tools.properties import register_properties
from staydoma_mcp.tools.reservations import register_reservations


def register_read_tools(mcp: FastMCP) -> None:
    register_properties(mcp)
    register_inventory(mcp)
    register_reservations(mcp)
