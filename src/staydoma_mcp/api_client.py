"""Fixed HTTP reads, per-request credentials, and bounded transport behavior."""

import asyncio
import json
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

import httpx
from pydantic import SecretStr

from staydoma_mcp.config import MCPSettings
from staydoma_mcp.errors import AdapterError, http_error, retry_after, safe_request_id
from staydoma_mcp.schemas import ReservationStatus


@dataclass(frozen=True)
class APIResponse:
    data: Any
    request_id: str | None


class DomaStayAPIClient:
    def __init__(self, settings: MCPSettings, *, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self):
        self._client = httpx.AsyncClient(
            base_url=self.settings.api_base_url,
            transport=self._transport,
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(self.settings.request_timeout_seconds, connect=3),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        return self

    async def __aexit__(self, *exc):
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _request(
        self,
        path: str,
        *,
        credential: SecretStr | None,
        params: dict[str, Any] | None = None,
    ) -> APIResponse:
        if self._client is None:
            raise AdapterError("backend_unavailable")
        query = {
            key: value.isoformat() if isinstance(value, date) else str(value)
            for key, value in (params or {}).items()
            if value is not None
        }
        headers = {"Authorization": "Bearer " + credential.get_secret_value()} if credential else {}
        for attempt in range(2):
            request_id = None
            try:
                async with self._client.stream(
                    "GET", path, params=query, headers=headers
                ) as response:
                    request_id = safe_request_id(response.headers.get("X-Request-ID"))
                    if not 200 <= response.status_code < 300:
                        error = http_error(
                            response.status_code,
                            request_id=request_id,
                            delay=retry_after(response.headers.get("Retry-After")),
                        )
                        if response.status_code not in {502, 503, 504} or attempt:
                            raise error
                    else:
                        payload = bytearray()
                        async for chunk in response.aiter_bytes():
                            if len(payload) + len(chunk) > self.settings.max_response_bytes:
                                raise AdapterError("response_too_large", request_id=request_id)
                            payload.extend(chunk)
                        try:
                            data = json.loads(payload)
                        except (ValueError, UnicodeError):
                            raise AdapterError(
                                "backend_invalid_response", request_id=request_id
                            ) from None
                        return APIResponse(data=data, request_id=request_id)
            except httpx.DecodingError:
                raise AdapterError("backend_invalid_response", request_id=request_id) from None
            except httpx.TransportError:
                if attempt:
                    raise AdapterError("backend_unavailable", retryable=True) from None
            await asyncio.sleep(0.1)
        raise AdapterError("backend_unavailable", retryable=True)

    async def validate_operator(self) -> None:
        async with asyncio.timeout(self.settings.tool_deadline_seconds):
            response = await self.get_current_user(credential=self.settings.access_token)
            try:
                identity = UUID(response.data["id"])
                active = response.data["is_active"] is True
            except (ValueError, TypeError, KeyError):
                raise AdapterError(
                    "backend_invalid_response", request_id=response.request_id
                ) from None
            if identity != self.settings.operator_user_id or not active:
                raise AdapterError("authentication_required", request_id=response.request_id)

    async def ready(self) -> bool:
        try:
            async with asyncio.timeout(3):
                await self._request("/health/ready", credential=None)
                await self.validate_operator()
            return True
        except Exception:
            # Probes expose status only, including on unexpected adapter failures.
            # CancelledError inherits BaseException and continues to propagate.
            return False

    async def get_current_user(self, *, credential: SecretStr) -> APIResponse:
        return await self._request("/api/v1/auth/me", credential=credential)

    async def list_organizations(self, offset=0, limit=50, *, credential: SecretStr) -> APIResponse:
        return await self._request(
            "/api/v1/organizations",
            credential=credential,
            params={"offset": offset, "limit": limit},
        )

    async def list_properties(self, offset=0, limit=50, *, credential: SecretStr) -> APIResponse:
        return await self._request(
            "/api/v1/properties",
            credential=credential,
            params={"offset": offset, "limit": limit},
        )

    async def get_property(self, property_id: UUID, *, credential: SecretStr) -> APIResponse:
        return await self._request(f"/api/v1/properties/{property_id}", credential=credential)

    async def list_room_types(
        self,
        property_id: UUID,
        offset=0,
        limit=50,
        *,
        credential: SecretStr,
    ) -> APIResponse:
        return await self._request(
            f"/api/v1/properties/{property_id}/room-types",
            credential=credential,
            params={"offset": offset, "limit": limit},
        )

    async def list_rooms(
        self,
        property_id: UUID,
        room_type_id: UUID | None = None,
        offset=0,
        limit=50,
        *,
        credential: SecretStr,
    ) -> APIResponse:
        return await self._request(
            f"/api/v1/properties/{property_id}/rooms",
            credential=credential,
            params={"room_type_id": room_type_id, "offset": offset, "limit": limit},
        )

    async def list_rate_plans(
        self,
        property_id: UUID,
        offset=0,
        limit=50,
        *,
        credential: SecretStr,
    ) -> APIResponse:
        return await self._request(
            f"/api/v1/properties/{property_id}/rate-plans",
            credential=credential,
            params={"offset": offset, "limit": limit},
        )

    async def search_availability(
        self,
        property_id: UUID,
        check_in: date,
        check_out: date,
        adults=2,
        children=0,
        quantity=1,
        *,
        credential: SecretStr,
    ) -> APIResponse:
        return await self._request(
            f"/api/v1/properties/{property_id}/availability",
            credential=credential,
            params={
                "check_in": check_in,
                "check_out": check_out,
                "adults": adults,
                "children": children,
                "quantity": quantity,
            },
        )

    async def get_calendar(
        self,
        property_id: UUID,
        start_date: date,
        end_date: date,
        room_type_id: UUID | None = None,
        *,
        credential: SecretStr,
    ) -> APIResponse:
        return await self._request(
            f"/api/v1/properties/{property_id}/calendar",
            credential=credential,
            params={"start_date": start_date, "end_date": end_date, "room_type_id": room_type_id},
        )

    async def list_reservations(
        self,
        property_id: UUID,
        status: ReservationStatus | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        offset=0,
        limit=50,
        *,
        credential: SecretStr,
    ) -> APIResponse:
        return await self._request(
            f"/api/v1/properties/{property_id}/reservations",
            credential=credential,
            params={
                "status": status,
                "start_date": start_date,
                "end_date": end_date,
                "offset": offset,
                "limit": limit,
            },
        )

    async def get_reservation(
        self,
        property_id: UUID,
        reservation_id: UUID,
        *,
        credential: SecretStr,
    ) -> APIResponse:
        return await self._request(
            f"/api/v1/properties/{property_id}/reservations/{reservation_id}",
            credential=credential,
        )

    async def get_reservation_balance(
        self,
        property_id: UUID,
        reservation_id: UUID,
        *,
        credential: SecretStr,
    ) -> APIResponse:
        return await self._request(
            f"/api/v1/properties/{property_id}/reservations/{reservation_id}/balance",
            credential=credential,
        )
