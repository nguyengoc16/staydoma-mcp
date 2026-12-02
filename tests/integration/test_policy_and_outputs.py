import json

import httpx
import jsonschema
import pytest
from fastmcp import Client

from staydoma_mcp.errors import AdapterError
from staydoma_mcp.server import create_server
from tests.support import API_TOKEN, OTHER_PROPERTY, PROPERTY, RESERVATION, property_row


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,code",
    [
        (401, "authentication_required"),
        (403, "permission_denied"),
        (404, "not_found"),
        (409, "conflict"),
        (422, "invalid_arguments"),
        (429, "rate_limited"),
    ],
)
async def test_backend_denials_remain_flagged(mock_read_server, backend, principal, status, code):
    path = f"/api/v1/properties/{PROPERTY}/reservations/{RESERVATION}"
    backend.status[path] = status
    backend.responses[path] = {"detail": API_TOKEN, "guest": "private@example.com"}
    async with Client(mock_read_server) as client:
        tool = next(t for t in await client.list_tools() if t.name == "domastay_get_reservation")
        result = await client.call_tool(
            tool.name,
            {
                "property_id": str(PROPERTY),
                "reservation_id": str(RESERVATION),
            },
            raise_on_error=False,
        )
    assert result.is_error
    assert result.structured_content["error"]["code"] == code
    jsonschema.validate(result.structured_content, tool.output_schema)
    assert API_TOKEN not in str(result)
    assert "private@example.com" not in str(result)


@pytest.mark.asyncio
async def test_output_allowlists_and_money(runtime):
    user = (await runtime.properties.get_current_user()).model_dump(mode="json")["data"]
    assert set(user) == {"id", "first_name", "last_name", "is_active"}
    prop = (await runtime.properties.get_property(PROPERTY)).model_dump(mode="json")["data"]
    assert set(prop) == {
        "id",
        "organization_id",
        "name",
        "timezone",
        "currency",
        "status",
        "property_type",
    }
    room_type = (await runtime.inventory.list_room_types(PROPERTY)).model_dump(mode="json")["data"][
        0
    ]
    assert room_type["base_price"] == "100.00"
    assert room_type["currency"] == "VND"
    assert "description" not in room_type
    detail = (await runtime.reservations.get_reservation(PROPERTY, RESERVATION)).model_dump(
        mode="json"
    )["data"]
    assert detail["total"] == "200.00"
    assert detail["rooms"][0]["nightly_prices"][0]["price"] == "100.00"
    for value in ("guests", "special_requests", "private@example.com", "notes", "phone"):
        assert value not in json.dumps(detail)
    balance = (
        await runtime.reservations.get_reservation_balance(PROPERTY, RESERVATION)
    ).model_dump(mode="json")["data"]
    assert balance == {
        "total": "200.00",
        "received": "50.00",
        "refunded": "10.00",
        "net_paid": "40.00",
        "outstanding": "160.00",
        "currency": "VND",
    }


@pytest.mark.asyncio
async def test_allowlist_restricts_tools_and_resource(settings, backend, principal):
    restricted = settings.model_copy(update={"allowed_property_ids": frozenset([PROPERTY])})
    backend.responses["/api/v1/properties"] = [property_row(), property_row(OTHER_PROPERTY)]
    server = create_server(restricted, transport=httpx.MockTransport(backend))
    async with Client(server) as client:
        discovered = await client.call_tool("domastay_list_properties", {})
        assert [row["id"] for row in discovered.structured_content["data"]] == [str(PROPERTY)]
        assert discovered.structured_content["meta"]["pagination"]["scanned_count"] == 2
        before = len(backend.calls)
        denied = await client.call_tool(
            "domastay_get_property", {"property_id": str(OTHER_PROPERTY)}, raise_on_error=False
        )
        assert denied.is_error
        assert denied.structured_content["error"]["code"] == "permission_denied"
        with pytest.raises(Exception, match="unavailable|permissions|Error"):
            await client.read_resource(f"domastay://properties/{OTHER_PROPERTY}/context")
        assert len(backend.calls) == before
        context = await client.read_resource(f"domastay://properties/{PROPERTY}/context")
        assert str(PROPERTY) in context[0].text
        assert "description" not in context[0].text


@pytest.mark.asyncio
async def test_resources_require_principal(mock_read_server):
    async with Client(mock_read_server) as client:
        with pytest.raises(Exception):
            await client.read_resource("domastay://guides/booking-rules")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "endpoint,mutation",
    [
        (f"/api/v1/properties/{PROPERTY}", {"id": str(OTHER_PROPERTY)}),
        (f"/api/v1/properties/{PROPERTY}", {"timezone": "Invalid/Timezone"}),
        (
            f"/api/v1/properties/{PROPERTY}/reservations/{RESERVATION}",
            {"property_id": str(OTHER_PROPERTY)},
        ),
        (f"/api/v1/properties/{PROPERTY}/reservations/{RESERVATION}", {"total": "NaN"}),
        (f"/api/v1/properties/{PROPERTY}/reservations/{RESERVATION}", {"total": "-1.00"}),
    ],
)
async def test_invalid_upstream_schema(runtime, backend, endpoint, mutation):
    backend.responses[endpoint].update(mutation)
    method = (
        runtime.reservations.get_reservation(PROPERTY, RESERVATION)
        if "reservations" in endpoint
        else runtime.properties.get_property(PROPERTY)
    )
    with pytest.raises(AdapterError) as error:
        await method
    assert error.value.data.code == "backend_invalid_response"


@pytest.mark.asyncio
async def test_nested_cross_tenant_room_line_rejected(runtime, backend):
    path = f"/api/v1/properties/{PROPERTY}/reservations/{RESERVATION}"
    backend.responses[path]["rooms"][0]["property_id"] = str(OTHER_PROPERTY)
    with pytest.raises(AdapterError) as error:
        await runtime.reservations.get_reservation(PROPERTY, RESERVATION)
    assert error.value.data.code == "backend_invalid_response"


@pytest.mark.asyncio
async def test_unexpected_failures_are_safe(mock_read_server, backend, principal, caplog):
    async def crashing(request):
        raise RuntimeError(API_TOKEN + " private@example.com")

    async with Client(mock_read_server) as client:
        backend.handler = crashing
        result = await client.call_tool("domastay_get_current_user", {}, raise_on_error=False)
    assert result.is_error
    assert result.structured_content["error"]["code"] == "internal_error"
    assert result.structured_content["meta"]["request_id"]
    assert API_TOKEN not in str(result) + caplog.text
    assert "private@example.com" not in caplog.text
