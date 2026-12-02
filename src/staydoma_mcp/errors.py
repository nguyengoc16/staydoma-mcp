"""Stable, deliberately non-diagnostic client-facing failures."""

import math
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from staydoma_mcp.schemas import ErrorCode, ErrorData

MESSAGES: dict[str, str] = {
    "authentication_required": "Renew the operator API credential outside the assistant and restart.",
    "permission_denied": "This operation is unavailable to the authenticated operator.",
    "not_found": "The requested record is unavailable or does not exist.",
    "conflict": "The requested operation conflicts with current booking or inventory rules.",
    "invalid_arguments": "Check the supplied identifiers, dates, filters, and limits.",
    "rate_limited": "The API rate limit was reached; retry after the advised delay.",
    "response_too_large": "Narrow the query; a complete result exceeds the configured size limit.",
    "backend_invalid_response": "The API returned an invalid response.",
    "backend_unavailable": "The API is temporarily unavailable or the operation timed out.",
    "internal_error": "The integration could not complete the operation.",
}


class AdapterError(Exception):
    def __init__(
        self,
        code: ErrorCode,
        *,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
        request_id: str | None = None,
    ):
        super().__init__(MESSAGES[code])
        self.data = ErrorData(
            code=code,
            message=MESSAGES[code],
            retryable=retryable,
            retry_after_seconds=retry_after_seconds,
        )
        self.request_id = request_id


def safe_request_id(value: str | None) -> str | None:
    # Only standard opaque correlation IDs, never arbitrary upstream text.
    return value if value and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) else None


def retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            seconds = (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    return min(60.0, max(0.0, seconds)) if math.isfinite(seconds) else None


def http_error(status: int, *, request_id: str | None, delay: float | None) -> AdapterError:
    codes: dict[int, ErrorCode] = {
        401: "authentication_required",
        403: "permission_denied",
        404: "not_found",
        409: "conflict",
        422: "invalid_arguments",
        429: "rate_limited",
    }
    code = codes.get(status, "backend_unavailable")
    return AdapterError(
        code,
        retryable=status == 429 or status >= 500,
        retry_after_seconds=delay if status == 429 else None,
        request_id=request_id,
    )
