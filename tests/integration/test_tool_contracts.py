import jsonschema
import pytest
from fastmcp import Client

from tests.support import END, PROPERTY, RESERVATION, ROOM_TYPE, START

ARGUMENTS = {
    "get_current_user": {},
    "list_organizations": {},
    "list_properties": {},
    "get_property": {"property_id": str(PROPERTY)},
    "list_room_types": {"property_id": str(PROPERTY)},
    "list_rooms": {"property_id": str(PROPERTY), "room_type_id": str(ROOM_TYPE)},
    "list_rate_plans": {"property_id": str(PROPERTY)},
    "search_availability": {
        "property_id": str(PROPERTY),
        "check_in": START.isoformat(),
        "check_out": END.isoformat(),
    },
    "get_calendar": {
        "property_id": str(PROPERTY),
        "start_date": START.isoformat(),
        "end_date": END.isoformat(),
    },
    "list_reservations": {"property_id": str(PROPERTY)},
    "get_reservation": {"property_id": str(PROPERTY), "reservation_id": str(RESERVATION)},
    "get_reservation_balance": {"property_id": str(PROPERTY), "reservation_id": str(RESERVATION)},
}


@pytest.mark.asyncio
async def test_twelve_explicit_tools(mock_read_server, backend, principal):
    # No HTTP or login runs just by building the factory.
    assert backend.calls == []
    async with Client(mock_read_server) as client:
        tools = await client.list_tools()
        assert {tool.name for tool in tools} == {"domastay_" + name for name in ARGUMENTS}
        for tool in tools:
            assert tool.annotations.read_only_hint is True
            assert tool.annotations.destructive_hint is False
            fields = set(tool.input_schema.get("properties", {}))
            assert not fields & {"ctx", "credential", "user_id", "token", "url", "headers"}
            result = await client.call_tool(
                tool.name, ARGUMENTS[tool.name.removeprefix("domastay_")]
            )
            assert not result.is_error, result.content
            jsonschema.validate(result.structured_content, tool.output_schema)
            assert result.structured_content["error"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tool,changes",
    [
        ("get_property", {"property_id": "invalid"}),
        ("get_property", {"url": "http://attacker"}),
        ("get_current_user", {"credential": "secret"}),
        ("get_current_user", {"ctx": {}}),
        ("list_properties", {"offset": -1}),
        ("list_properties", {"limit": 101}),
        ("list_properties", {"limit": 0}),
        ("list_properties", {"limit": "50"}),
        ("list_properties", {"limit": True}),
        ("list_reservations", {"status": "invalid"}),
        ("search_availability", {"check_in": "tomorrow"}),
        ("search_availability", {"adults": 0}),
        ("search_availability", {"children": -1}),
        ("search_availability", {"quantity": 101}),
    ],
)
async def test_input_validation(mock_read_server, backend, principal, tool, changes):
    async with Client(mock_read_server) as client:
        before = len(backend.calls)
        result = await client.call_tool(
            "domastay_" + tool, ARGUMENTS[tool] | changes, raise_on_error=False
        )
        assert result.is_error
        assert len(backend.calls) == before


@pytest.mark.asyncio
async def test_unregistered_writes_fail(mock_read_server, principal):
    async with Client(mock_read_server) as client:
        for name in (
            "create_manual_reservation",
            "transition_reservation",
            "assign_room",
            "create_availability_block",
            "remove_availability_block",
            "record_payment",
            "record_refund",
        ):
            result = await client.call_tool("domastay_" + name, {}, raise_on_error=False)
            assert result.is_error


@pytest.mark.asyncio
async def test_in_memory_auth_never_falls_back(mock_read_server):
    async with Client(mock_read_server) as client:
        result = await client.call_tool("domastay_get_current_user", {}, raise_on_error=False)
        assert result.is_error
        assert result.structured_content["error"]["code"] == "permission_denied"
