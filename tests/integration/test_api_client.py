import asyncio
import gzip

import httpx
import pytest
from pydantic import SecretStr

from staydoma_mcp.api_client import DomaStayAPIClient
from staydoma_mcp.errors import AdapterError
from tests.support import API_TOKEN, END, PROPERTY, RESERVATION, ROOM_TYPE, START, USER


@pytest.mark.asyncio
async def test_all_fixed_endpoints_and_query_fields(settings, backend):
    root = f"/api/v1/properties/{PROPERTY}"
    credential = settings.access_token
    async with DomaStayAPIClient(settings, transport=httpx.MockTransport(backend)) as api:
        operations = [
            (api.get_current_user, {}, "/api/v1/auth/me", {}),
            (
                api.list_organizations,
                {"offset": 2, "limit": 4},
                "/api/v1/organizations",
                {"offset": "2", "limit": "4"},
            ),
            (
                api.list_properties,
                {"offset": 3, "limit": 5},
                "/api/v1/properties",
                {"offset": "3", "limit": "5"},
            ),
            (api.get_property, {"property_id": PROPERTY}, root, {}),
            (
                api.list_room_types,
                {"property_id": PROPERTY, "offset": 1, "limit": 2},
                root + "/room-types",
                {"offset": "1", "limit": "2"},
            ),
            (
                api.list_rooms,
                {"property_id": PROPERTY, "room_type_id": ROOM_TYPE, "offset": 2, "limit": 3},
                root + "/rooms",
                {"room_type_id": str(ROOM_TYPE), "offset": "2", "limit": "3"},
            ),
            (
                api.list_rate_plans,
                {"property_id": PROPERTY},
                root + "/rate-plans",
                {"offset": "0", "limit": "50"},
            ),
            (
                api.search_availability,
                {
                    "property_id": PROPERTY,
                    "check_in": START,
                    "check_out": END,
                    "adults": 3,
                    "children": 1,
                    "quantity": 2,
                },
                root + "/availability",
                {
                    "check_in": START.isoformat(),
                    "check_out": END.isoformat(),
                    "adults": "3",
                    "children": "1",
                    "quantity": "2",
                },
            ),
            (
                api.get_calendar,
                {
                    "property_id": PROPERTY,
                    "start_date": START,
                    "end_date": END,
                    "room_type_id": ROOM_TYPE,
                },
                root + "/calendar",
                {
                    "start_date": START.isoformat(),
                    "end_date": END.isoformat(),
                    "room_type_id": str(ROOM_TYPE),
                },
            ),
            (
                api.list_reservations,
                {
                    "property_id": PROPERTY,
                    "status": "confirmed",
                    "start_date": START,
                    "end_date": END,
                    "offset": 7,
                    "limit": 8,
                },
                root + "/reservations",
                {
                    "status": "confirmed",
                    "start_date": START.isoformat(),
                    "end_date": END.isoformat(),
                    "offset": "7",
                    "limit": "8",
                },
            ),
            (
                api.get_reservation,
                {"property_id": PROPERTY, "reservation_id": RESERVATION},
                root + f"/reservations/{RESERVATION}",
                {},
            ),
            (
                api.get_reservation_balance,
                {"property_id": PROPERTY, "reservation_id": RESERVATION},
                root + f"/reservations/{RESERVATION}/balance",
                {},
            ),
        ]
        for method, arguments, path, query in operations:
            response = await method(**arguments, credential=credential)
            assert response.request_id == "test-request-id"
            request = backend.calls[-1]
            assert request.url.path == path
            assert dict(request.url.params) == query
        await api.list_rooms(PROPERTY, credential=credential)
        assert "room_type_id" not in backend.calls[-1].url.params
    assert api._client is None


@pytest.mark.asyncio
async def test_credentials_are_explicit_per_request(settings):
    seen = []

    async def handler(request):
        seen.append(request.headers["Authorization"])
        await asyncio.sleep(0)
        return httpx.Response(200, json={})

    async with DomaStayAPIClient(settings, transport=httpx.MockTransport(handler)) as api:
        await asyncio.gather(
            api.get_current_user(credential=SecretStr("operator-a")),
            api.get_current_user(credential=SecretStr("operator-b")),
        )
        assert "Authorization" not in api._client.headers
    assert set(seen) == {"Bearer operator-a", "Bearer operator-b"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,expected_code,attempts",
    [
        (401, "authentication_required", 1),
        (403, "permission_denied", 1),
        (404, "not_found", 1),
        (409, "conflict", 1),
        (422, "invalid_arguments", 1),
        (429, "rate_limited", 1),
        (302, "backend_unavailable", 1),
        (500, "backend_unavailable", 1),
        (502, "backend_unavailable", 2),
        (503, "backend_unavailable", 2),
        (504, "backend_unavailable", 2),
    ],
)
async def test_http_errors_sanitized_bounded(settings, status, expected_code, attempts):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            status,
            json={"detail": API_TOKEN, "sql": "sensitive"},
            headers={
                "Retry-After": "999999",
                "X-Request-ID": "trace-id",
                "Location": "https://attacker",
            },
        )

    async with DomaStayAPIClient(settings, transport=httpx.MockTransport(handler)) as api:
        with pytest.raises(AdapterError) as error:
            await api.get_current_user(credential=settings.access_token)
    assert error.value.data.code == expected_code
    assert error.value.request_id == "trace-id"
    assert API_TOKEN not in str(error.value)
    assert len(calls) == attempts
    if status == 429:
        assert error.value.data.retry_after_seconds == 60


@pytest.mark.asyncio
async def test_transport_retry_success_and_failure(settings):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError(API_TOKEN)
        return httpx.Response(200, json={"result": "ok"})

    async with DomaStayAPIClient(settings, transport=httpx.MockTransport(handler)) as api:
        assert (await api.get_current_user(credential=settings.access_token)).data == {
            "result": "ok"
        }
    assert calls == 2

    calls = 0

    def failing(request):
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout(API_TOKEN)

    async with DomaStayAPIClient(settings, transport=httpx.MockTransport(failing)) as api:
        with pytest.raises(AdapterError) as error:
            await api.get_current_user(credential=settings.access_token)
        assert error.value.data.code == "backend_unavailable"
    assert calls == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("compressed", [False, True])
async def test_decoded_response_size_limit(settings, compressed):
    payload = b'"' + b"x" * 1000 + b'"'
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=gzip.compress(payload) if compressed else payload,
            headers={"Content-Encoding": "gzip"} if compressed else {},
        )
    )
    async with DomaStayAPIClient(
        settings.model_copy(update={"max_response_bytes": 100}), transport=transport
    ) as api:
        with pytest.raises(AdapterError) as error:
            await api.get_current_user(credential=settings.access_token)
        assert error.value.data.code == "response_too_large"


@pytest.mark.asyncio
async def test_invalid_json_and_request_id(settings):
    async with DomaStayAPIClient(
        settings,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                content=b"not json",
                headers={"X-Request-ID": "SQL: select sensitive data"},
            )
        ),
    ) as api:
        with pytest.raises(AdapterError) as error:
            await api.get_current_user(credential=settings.access_token)
        assert error.value.data.code == "backend_invalid_response"
        assert error.value.request_id is None


@pytest.mark.asyncio
async def test_invalid_compression_is_safe_failure(settings):
    class InvalidCompressedStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"invalid gzip payload"

    async with DomaStayAPIClient(
        settings,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                stream=InvalidCompressedStream(),
                headers={"Content-Encoding": "gzip"},
            )
        ),
    ) as api:
        with pytest.raises(AdapterError) as error:
            await api.get_current_user(credential=settings.access_token)
        assert error.value.data.code == "backend_invalid_response"


@pytest.mark.asyncio
async def test_overall_deadline_includes_retry(runtime, backend):
    runtime.properties.settings = runtime.settings.model_copy(
        update={"tool_deadline_seconds": 0.02}
    )

    async def failure(request):
        return httpx.Response(503, json={})

    backend.handler = failure
    with pytest.raises(AdapterError) as error:
        await runtime.properties.get_current_user()
    assert error.value.data.code == "backend_unavailable"
    assert len(backend.calls) == 1


@pytest.mark.asyncio
async def test_cancellation_propagates_and_client_closes(settings):
    entered, cancelled = asyncio.Event(), asyncio.Event()

    async def handler(request):
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async with DomaStayAPIClient(settings, transport=httpx.MockTransport(handler)) as api:
        client = api._client
        task = asyncio.create_task(api.get_current_user(credential=settings.access_token))
        await asyncio.wait_for(entered.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert cancelled.is_set()
    assert client.is_closed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response,status,code",
    [
        ({"id": str(USER), "is_active": True}, 200, None),
        (
            {"id": "00000000-0000-0000-0000-000000000002", "is_active": True},
            200,
            "authentication_required",
        ),
        ({"id": str(USER), "is_active": False}, 200, "authentication_required"),
        ({"id": "invalid", "is_active": True}, 200, "backend_invalid_response"),
        ({"detail": API_TOKEN}, 401, "authentication_required"),
    ],
)
async def test_startup_identity(settings, response, status, code):
    async with DomaStayAPIClient(
        settings,
        transport=httpx.MockTransport(lambda request: httpx.Response(status, json=response)),
    ) as api:
        if code:
            with pytest.raises(AdapterError) as error:
                await api.validate_operator()
            assert error.value.data.code == code
            assert API_TOKEN not in str(error.value)
        else:
            await api.validate_operator()
