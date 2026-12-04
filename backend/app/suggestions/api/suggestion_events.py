"""The suggestion progress stream of the console (`getSuggestionEvents`, ADR-0022).

The handler checks the role first, reads the current state, and answers `204` when there is
nothing to follow, so every refusal is sent before the stream starts. The stream asks
`EventSource` to reconnect after 3 s, then sends one `suggestion` event per item, or a ping
comment. An event holds only the suggestion ID, the two part statuses, and the status of a
deferred judgment (SEC-01, ADR-0043).
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.sse import EventSourceResponse
from pydantic import MISSING

from app.accounts import AuthenticatedSession
from app.generated import (
    AnalysisStatus,
    DraftJudgmentStatus,
    DraftStatus,
    SuggestionProgressEvent,
)
from app.platform.web import WebGuards, provide
from app.suggestions.application import WatchSuggestionProgress
from app.suggestions.domain import (
    JudgmentStatus,
    SuggestionProgress,
    SuggestionTicketId,
)

SUGGESTION_EVENTS_PATH = "/v1/console/tickets/{ticket_id}/suggestion-events"
RETRY_FRAME = b"retry: 3000\n\n"
PING_FRAME = b": ping\n\n"
# A proxy must neither cache nor buffer the stream (ADR-0022, Context).
STREAM_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


@dataclass(frozen=True, slots=True)
class SuggestionEventsRoutes:
    """What the route of the stream needs from the composition root.

    Attributes:
        watch_progress: The stream.
        guards: The `Origin` check and the session of a request.
    """

    watch_progress: WatchSuggestionProgress
    guards: WebGuards[AuthenticatedSession]


def to_event_frame(progress: SuggestionProgress) -> bytes:
    """Write one `suggestion` event whose data is a `SuggestionProgressEvent`.

    Args:
        progress: The part statuses of the current suggestion, which is never superseded.

    Returns:
        The event in the format of server-sent events.
    """
    data = SuggestionProgressEvent(
        suggestion_id=progress.suggestion_id,
        analysis_status=AnalysisStatus(progress.analysis_status.value),
        draft_status=DraftStatus(progress.draft_status.value),
        judgment_status=_to_judgment_status(progress.judgment_status),
    ).model_dump_json()
    return f"event: suggestion\ndata: {data}\n\n".encode()


def build_suggestion_events_router(routes: SuggestionEventsRoutes) -> APIRouter:
    """Build the router of the stream.

    Args:
        routes: The use case and the session dependency.

    Returns:
        The router.
    """
    router = APIRouter()
    current_session = Depends(routes.guards.current_session)
    watch_progress = Depends(provide(routes.watch_progress))

    @router.get(SUGGESTION_EVENTS_PATH, status_code=HTTPStatus.OK)
    async def handle_get_suggestion_events(
        ticket_id: str,
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[WatchSuggestionProgress, watch_progress],
    ) -> Response:
        use_case.authorize(session.principal)
        stream = await use_case.open(SuggestionTicketId(ticket_id))
        if stream is None:
            return Response(status_code=HTTPStatus.NO_CONTENT)
        return EventSourceResponse(_frames(stream), headers=STREAM_HEADERS)

    return router


async def _frames(stream: AsyncIterator[SuggestionProgress | None]) -> AsyncIterator[bytes]:
    yield RETRY_FRAME
    async for progress in stream:
        yield PING_FRAME if progress is None else to_event_frame(progress)


def _to_judgment_status(status: JudgmentStatus | None) -> DraftJudgmentStatus | MISSING:
    # A stream sends only the current suggestion, whose judgment is never cancelled; a
    # cancelled one would read as `unavailable`, as on the ready draft (ADR-0043).
    if status is None:
        return MISSING
    shown = JudgmentStatus.UNAVAILABLE if status is JudgmentStatus.CANCELLED else status
    return DraftJudgmentStatus(shown.value)
