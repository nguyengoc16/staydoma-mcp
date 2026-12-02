"""Response projection, pagination, and output limits."""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any, TypeVar, get_args, get_origin
from uuid import UUID

from pydantic import BaseModel, ValidationError

from staydoma_mcp.api_client import APIResponse
from staydoma_mcp.errors import AdapterError
from staydoma_mcp.schemas import Envelope, Pagination, ResultMeta

T = TypeVar("T")
M = TypeVar("M", bound=BaseModel)


def _select(model: type[BaseModel], value: Any) -> dict:
    if not isinstance(value, dict):
        raise AdapterError("backend_invalid_response")
    selected = {}
    for name, field in model.model_fields.items():
        if name not in value:
            continue
        item = value[name]
        annotation = field.annotation
        if get_origin(annotation) is list:
            inner = get_args(annotation)[0]
            if isinstance(inner, type) and issubclass(inner, BaseModel):
                if not isinstance(item, list):
                    raise AdapterError("backend_invalid_response")
                item = [_select(inner, row) for row in item]
        elif isinstance(annotation, type) and issubclass(annotation, BaseModel):
            item = _select(annotation, item)
        selected[name] = item
    return selected


def project(
    model: type[M],
    value: Any,
    *,
    property_id: UUID | None = None,
    record_id: UUID | None = None,
) -> M:
    try:
        result = model.model_validate(_select(model, value))
    except ValidationError:
        raise AdapterError("backend_invalid_response") from None
    if property_id is not None and getattr(result, "property_id", property_id) != property_id:
        raise AdapterError("backend_invalid_response")
    if record_id is not None and getattr(result, "id", None) != record_id:
        raise AdapterError("backend_invalid_response")
    return result


def output_size(envelope: Envelope) -> int:
    # Match JSON structured content serialization, including default JSON whitespace.
    return len(json.dumps(envelope.model_dump(mode="json"), ensure_ascii=True).encode("utf-8"))


def require_fits(envelope: Envelope[T], limit: int) -> Envelope[T]:
    if output_size(envelope) > limit:
        raise AdapterError("response_too_large", request_id=envelope.meta.request_id)
    return envelope


def validate_interval(start: date, end: date, *, maximum: int = 365) -> None:
    if not 1 <= (end - start).days <= maximum:
        raise AdapterError("invalid_arguments")


def require_complete_days(days: list, start: date, end: date) -> None:
    expected = [start + timedelta(days=i) for i in range((end - start).days)]
    if [day.date for day in days] != expected:
        raise AdapterError("backend_invalid_response")


def result_meta(response: APIResponse, property_id: UUID | None = None, **kwargs) -> ResultMeta:
    return ResultMeta(
        retrieved_at=datetime.now(UTC),
        property_id=property_id,
        request_id=response.request_id,
        **kwargs,
    )


def detail_result(
    model: type[M],
    response: APIResponse,
    *,
    max_output_bytes: int,
    property_id: UUID | None = None,
    record_id: UUID | None = None,
) -> Envelope[M]:
    try:
        data = project(model, response.data, property_id=property_id, record_id=record_id)
    except AdapterError as exc:
        exc.request_id = response.request_id
        raise
    result = Envelope[model](data=data, meta=result_meta(response, property_id))
    return require_fits(result, max_output_bytes)


def page_result(
    model: type[M],
    response: APIResponse,
    *,
    max_output_bytes: int,
    offset: int,
    limit: int,
    property_id: UUID | None = None,
    include: Callable[[M], bool] | None = None,
    currency: str | None = None,
) -> Envelope[list[M]]:
    rows = response.data
    if not isinstance(rows, list) or len(rows) > limit:
        raise AdapterError("backend_invalid_response", request_id=response.request_id)
    # Validate all rows before disclosing any result.
    projected = []
    for row in rows:
        if currency is not None:
            if not isinstance(row, dict):
                raise AdapterError("backend_invalid_response", request_id=response.request_id)
            row = {**row, "currency": currency}
        try:
            item = project(model, row, property_id=property_id)
        except AdapterError as exc:
            exc.request_id = response.request_id
            raise
        projected.append(item)
    page = Pagination(
        offset=offset,
        limit=limit,
        returned_count=0,
        scanned_count=0,
        has_more=len(rows) == limit,
        next_offset=offset + len(rows) if len(rows) == limit else None,
    )
    result = Envelope[list[model]](
        data=[],
        meta=result_meta(response, property_id, pagination=page),
    )
    for item in projected:
        if include is not None and not include(item):
            page.scanned_count += 1
            continue
        result.data.append(item)
        page.scanned_count += 1
        page.returned_count += 1
        # Reserve the truncation metadata while measuring candidate rows.
        result.meta.truncated = True
        result.meta.warnings = ["Output capped; continue from next_offset."]
        page.has_more = True
        page.next_offset = offset + page.scanned_count
        if output_size(result) > max_output_bytes:
            result.data.pop()
            page.scanned_count -= 1
            page.returned_count -= 1
            page.next_offset = offset + page.scanned_count
            if not result.data:
                raise AdapterError("response_too_large", request_id=response.request_id)
            return require_fits(result, max_output_bytes)
    result.meta.truncated = False
    result.meta.warnings = []
    page.has_more = len(rows) == limit
    page.next_offset = offset + page.scanned_count if page.has_more else None
    return require_fits(result, max_output_bytes)


def cap_items(
    result: Envelope[T], items: list, max_output_bytes: int, *, count_limit: int | None = None
) -> Envelope[T]:
    if count_limit is not None and len(items) > count_limit:
        del items[count_limit:]
        result.meta.truncated = True
    if result.meta.truncated or output_size(result) > max_output_bytes:
        result.meta.truncated = True
        result.meta.warnings.append("Output capped; narrow the query for remaining entries.")
        while items and output_size(result) > max_output_bytes:
            items.pop()
    return require_fits(result, max_output_bytes)
