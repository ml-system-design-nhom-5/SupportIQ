"""Public API of platform for interface layers: requests, responses, pagination, problems.

Only the `api` layers of features and the composition root import it (ARCH-17).
"""

from app.platform.web.exception_handling import install_exception_handling
from app.platform.web.health import build_health_router
from app.platform.web.pagination import (
    CURSOR_MAX_LENGTH,
    CursorTooLongError,
    decode_cursor,
    encode_cursor,
    parse_limit,
)
from app.platform.web.problems import (
    PROBLEM_MEDIA_TYPE,
    build_problem_response,
)
from app.platform.web.request_logging import RequestLoggingMiddleware
from app.platform.web.requests import (
    IDEMPOTENCY_KEY_HEADER,
    RequestDependency,
    WebGuards,
    locations_of,
    parse_json_body,
)
from app.platform.web.responses import (
    NonUtcTimestampError,
    format_optional_timestamp,
    format_timestamp,
    json_response,
    provide,
    render_json,
    stored_json_response,
)

__all__ = [
    "CURSOR_MAX_LENGTH",
    "IDEMPOTENCY_KEY_HEADER",
    "PROBLEM_MEDIA_TYPE",
    "CursorTooLongError",
    "NonUtcTimestampError",
    "RequestDependency",
    "RequestLoggingMiddleware",
    "WebGuards",
    "build_health_router",
    "build_problem_response",
    "decode_cursor",
    "encode_cursor",
    "format_optional_timestamp",
    "format_timestamp",
    "install_exception_handling",
    "json_response",
    "locations_of",
    "parse_json_body",
    "parse_limit",
    "provide",
    "render_json",
    "stored_json_response",
]
