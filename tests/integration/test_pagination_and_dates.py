from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest

from staydoma_mcp.errors import AdapterError
from staydoma_mcp.formatters import output_size
from staydoma_mcp.policy import MCPPolicy
from tests.support import (
    END,
    OTHER_PROPERTY,
    PROPERTY,
    START,
    availability_option,
    property_row,
    reservation_row,
)


@pytest.mark.asyncio
async def test_filtered_empty_page_continues_at_raw_offset(runtime, backend):
    runtime.properties.policy = MCPPolicy(
        runtime.settings.model_copy(update={"allowed_property_ids": frozenset([OTHER_PROPERTY])})
    )
    backend.responses["/api/v1/properties"] = [property_row(), property_row()]
    result = await runtime.properties.list_properties(offset=7, limit=2)
    assert result.data == []
    page = result.meta.pagination
    assert (page.scanned_count, page.returned_count, page.has_more, page.next_offset) == (
        2,
        0,
        True,
        9,
    )
    assert len(backend.calls) == 1


@pytest.mark.asyncio
async def test_output_cap_resumes_unconsumed_rows(runtime, backend):
    rows = [property_row(UUID(int=i + 20), name="x" * 300) for i in range(5)]

    async def handler(request):
        offset = int(request.url.params["offset"])
        limit = int(request.url.params["limit"])
        return httpx.Response(200, json=rows[offset : offset + limit])

    backend.handler = handler
    runtime.properties.settings = runtime.settings.model_copy(update={"max_output_bytes": 1600})
    result = await runtime.properties.list_properties(limit=5)
    assert result.meta.truncated
    assert 0 < len(result.data) < 5
    assert output_size(result) <= 1600
    assert result.meta.pagination.next_offset == len(result.data)
    second = await runtime.properties.list_properties(
        offset=result.meta.pagination.next_offset, limit=5
    )
    assert second.data[0].id == UUID(rows[len(result.data)]["id"])
    assert not set(row.id for row in result.data) & set(row.id for row in second.data)


@pytest.mark.asyncio
async def test_oversized_detail_is_error(runtime, backend):
    backend.responses[f"/api/v1/properties/{PROPERTY}"]["name"] = "x" * 10000
    runtime.properties.settings = runtime.settings.model_copy(update={"max_output_bytes": 1000})
    with pytest.raises(AdapterError) as error:
        await runtime.properties.get_property(PROPERTY)
    assert error.value.data.code == "response_too_large"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,start,end",
    [
        ("get_calendar", START, START),
        ("get_calendar", START, START + timedelta(days=32)),
        ("search_availability", START, START - timedelta(days=1)),
        ("search_availability", START, START + timedelta(days=366)),
    ],
)
async def test_date_caps_before_upstream(runtime, backend, method, start, end):
    with pytest.raises(AdapterError) as error:
        await getattr(runtime.inventory, method)(PROPERTY, start, end)
    assert error.value.data.code == "invalid_arguments"
    assert backend.calls == []


@pytest.mark.asyncio
async def test_property_timezone_near_midnight(runtime, backend):
    backend.responses[f"/api/v1/properties/{PROPERTY}"]["timezone"] = "Asia/Bangkok"
    now = datetime(2027, 1, 9, 23, 30, tzinfo=UTC)
    assert await runtime.properties.resolve_local_date(PROPERTY, "today", now=now) == START
    assert await runtime.properties.resolve_local_date(
        PROPERTY, "tomorrow", now=now
    ) == END - timedelta(days=1)


@pytest.mark.asyncio
async def test_departure_on_d_and_cancelled_excluded(runtime, backend):
    day = END
    rows = [
        reservation_row(check_out=day.isoformat()),
        reservation_row(
            UUID(int=40), check_in=day.isoformat(), check_out=(day + timedelta(days=2)).isoformat()
        ),
        reservation_row(UUID(int=41), status="cancelled", check_out=day.isoformat()),
        reservation_row(UUID(int=42), status="no_show", check_out=day.isoformat()),
    ]
    backend.responses[f"/api/v1/properties/{PROPERTY}/reservations"] = rows
    result = await runtime.reservations.arrival_departure_briefing(PROPERTY, day)
    assert len(result.data["departures"]) == 1
    assert len(result.data["arrivals"]) == 1
    query = backend.calls[0].url.params
    assert query["start_date"] == (day - timedelta(days=1)).isoformat()
    assert query["end_date"] == (day + timedelta(days=1)).isoformat()
    # An explicit list continues to expose cancelled/no-show accurately.
    listed = await runtime.reservations.list_reservations(PROPERTY)
    assert {row.status for row in listed.data} == {"confirmed", "cancelled", "no_show"}


@pytest.mark.asyncio
async def test_briefing_page_cap_disclosed(runtime, backend):
    runtime.reservations.settings = runtime.settings.model_copy(update={"max_pages": 2})
    backend.responses[f"/api/v1/properties/{PROPERTY}/reservations"] = [reservation_row()] * 100
    result = await runtime.reservations.arrival_departure_briefing(PROPERTY, END)
    assert result.meta.truncated
    assert "incomplete" in result.meta.warnings[0]
    assert [request.url.params["offset"] for request in backend.calls] == ["0", "100"]


@pytest.mark.asyncio
async def test_complete_quote_options_truncated(runtime, backend):
    backend.responses[f"/api/v1/properties/{PROPERTY}/availability"]["options"] = [
        availability_option()
    ] * 3
    runtime.inventory.settings = runtime.settings.model_copy(update={"max_availability_options": 1})
    result = await runtime.inventory.search_availability(PROPERTY, START, END)
    assert result.meta.truncated
    assert len(result.data.options) == 1
    assert len(result.data.options[0].nightly_prices) == 2
    assert result.model_dump(mode="json")["data"]["options"][0]["total_price"] == "200.00"


@pytest.mark.asyncio
async def test_partial_quote_rejected(runtime, backend):
    backend.responses[f"/api/v1/properties/{PROPERTY}/availability"]["options"][0][
        "nightly_prices"
    ].pop()
    with pytest.raises(AdapterError) as error:
        await runtime.inventory.search_availability(PROPERTY, START, END)
    assert error.value.data.code == "backend_invalid_response"


@pytest.mark.asyncio
async def test_calendar_caps_complete_entries(runtime, backend):
    entries = backend.responses[f"/api/v1/properties/{PROPERTY}/calendar"]
    entries[:] = [{**entries[0], "name": "x" * 250}] * 5
    runtime.inventory.settings = runtime.settings.model_copy(update={"max_output_bytes": 1200})
    result = await runtime.inventory.get_calendar(PROPERTY, START, END)
    assert result.meta.truncated
    assert 0 < len(result.data) < 5
    assert all(len(entry.days) == 2 for entry in result.data)
    assert output_size(result) <= 1200
