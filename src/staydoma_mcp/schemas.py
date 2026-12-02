"""Model-visible contracts and minimal allowlisted upstream projections."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Offset = Annotated[int, Field(ge=0, description="Raw upstream row offset")]
Limit = Annotated[int, Field(ge=1, le=100, description="Page size (maximum 100)")]
Adults = Annotated[int, Field(ge=1, le=100)]
Children = Annotated[int, Field(ge=0, le=100)]
Quantity = Annotated[int, Field(ge=1, le=100)]
Money = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
ReservationStatus = Literal[
    "pending", "confirmed", "checked_in", "checked_out", "cancelled", "no_show"
]
ErrorCode = Literal[
    "authentication_required",
    "permission_denied",
    "not_found",
    "conflict",
    "invalid_arguments",
    "rate_limited",
    "response_too_large",
    "backend_invalid_response",
    "backend_unavailable",
    "internal_error",
]


class Projection(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Principal(Projection):
    model_config = ConfigDict(extra="forbid", frozen=True)
    user_id: UUID


class Pagination(Projection):
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    returned_count: int = Field(ge=0)
    scanned_count: int = Field(ge=0)
    has_more: bool
    next_offset: int | None = None


class ResultMeta(Projection):
    retrieved_at: datetime
    property_id: UUID | None = None
    request_id: str | None = None
    pagination: Pagination | None = None
    truncated: bool = False
    warnings: list[str] = Field(default_factory=list)


class ErrorData(Projection):
    code: ErrorCode
    message: str
    retryable: bool = False
    retry_after_seconds: float | None = None


T = TypeVar("T")


class Envelope(Projection, Generic[T]):
    data: T | None = None
    error: ErrorData | None = None
    meta: ResultMeta

    @model_validator(mode="after")
    def one_outcome(self):
        if (self.data is None) == (self.error is None):
            raise ValueError("Exactly one of data or error must be non-null")
        return self


class UserSummary(Projection):
    id: UUID
    first_name: str
    last_name: str
    is_active: bool


class OrganizationSummary(Projection):
    id: UUID
    name: str
    slug: str
    status: Literal["trial", "active", "suspended", "cancelled"]
    default_currency: Currency


class PropertySummary(Projection):
    id: UUID
    organization_id: UUID
    name: str
    timezone: str
    currency: Currency
    status: Literal["draft", "published", "inactive"]
    property_type: Literal[
        "homestay", "hotel", "resort", "apartment", "villa", "hostel", "guesthouse"
    ]

    @field_validator("timezone")
    @classmethod
    def iana_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Expected an IANA property timezone") from None
        return value


class RoomTypeSummary(Projection):
    id: UUID
    property_id: UUID
    name: str
    status: Literal["active", "inactive"]
    max_adults: Adults
    max_children: Children
    max_occupancy: int = Field(ge=1, le=100)
    base_price: Money
    currency: Currency


class RoomSummary(Projection):
    id: UUID
    property_id: UUID
    room_type_id: UUID
    room_number: str
    name: str | None
    floor: str | None
    status: Literal["active", "maintenance", "inactive"]


class RatePlanSummary(Projection):
    id: UUID
    property_id: UUID
    name: str
    code: str
    meal_plan: Literal["room_only", "breakfast", "half_board", "full_board", "all_inclusive"]
    is_refundable: bool
    status: Literal["active", "inactive"]


class InventoryDay(Projection):
    date: date
    inventory: int = Field(ge=0)
    reserved: int = Field(ge=0)
    blocked: int = Field(ge=0)
    available: int


class NightPrice(Projection):
    date: date
    price: Money


class AvailabilityOption(Projection):
    room_type_id: UUID
    rate_plan_id: UUID
    room_type_name: str
    rate_plan_name: str
    available_quantity: int = Field(ge=0)
    quantity: Quantity
    currency: Currency
    nightly_prices: list[NightPrice]
    unit_price: Money
    total_price: Money
    daily_inventory: list[InventoryDay]


class AvailabilityOutput(Projection):
    check_in: date
    check_out: date
    options: list[AvailabilityOption]


class CalendarEntry(Projection):
    room_type_id: UUID
    name: str
    days: list[InventoryDay]


class ReservationSummary(Projection):
    id: UUID
    property_id: UUID
    confirmation_code: str
    status: ReservationStatus
    source: Literal["direct", "manual", "booking_com", "airbnb", "expedia", "api"]
    check_in: date
    check_out: date
    adults: int = Field(ge=1)
    children: int = Field(ge=0)
    total: Money
    currency: Currency
    expires_at: datetime | None

    @model_validator(mode="after")
    def stay(self):
        if not 1 <= (self.check_out - self.check_in).days <= 365:
            raise ValueError("Invalid reservation interval")
        return self


class ReservationLine(Projection):
    id: UUID
    property_id: UUID
    reservation_id: UUID
    room_type_id: UUID
    room_id: UUID | None
    rate_plan_id: UUID
    check_in: date
    check_out: date
    quantity: Quantity
    adults: Adults
    children: Children
    unit_price: Money
    total_price: Money
    nightly_prices: list[NightPrice]


class ReservationDetail(ReservationSummary):
    rooms: list[ReservationLine]


class BalanceOutput(Projection):
    total: Money
    received: Money
    refunded: Money
    net_paid: Money
    outstanding: Money
    currency: Currency
