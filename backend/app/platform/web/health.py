"""The health checks `checkLiveness`, `checkReadiness`, and `checkReadinessHead` (ERR-18)."""

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.platform import CheckReadiness
from app.platform.web.responses import provide

READINESS_METHODS = ("GET", "HEAD")


def build_health_router(check_readiness: CheckReadiness) -> APIRouter:
    """Build the router of the health checks, which need no session (SEC-14).

    Args:
        check_readiness: The readiness use case.

    Returns:
        The router with `GET /health/live`, and `GET` and `HEAD` on `/health/ready`.
    """
    router = APIRouter()
    readiness = Depends(provide(check_readiness))

    @router.get("/health/live", status_code=HTTPStatus.NO_CONTENT)
    async def handle_check_liveness() -> Response:
        return Response(status_code=HTTPStatus.NO_CONTENT)

    # `HEAD` runs the check of `GET`, for the keep-alive monitor (ADR-0034). uvicorn, which
    # `backend serve` runs, sends no body for `HEAD` (RFC 9110, section 9.3.2).
    @router.api_route(
        "/health/ready", methods=list(READINESS_METHODS), status_code=HTTPStatus.NO_CONTENT
    )
    async def handle_check_readiness(
        use_case: Annotated[CheckReadiness, readiness],
    ) -> Response:
        await use_case.execute()
        return Response(status_code=HTTPStatus.NO_CONTENT)

    return router
