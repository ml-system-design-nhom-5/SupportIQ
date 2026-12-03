"""The console's ticket reads and requests: list, workspace, view, and suggestion.

The staff actions on a ticket, a proposal, a reply, and an escalation, have their routes in
`console_action_routes`. Handlers are thin: the role check runs before the request is parsed,
so another role gets `403` whatever it sent; then each handler parses, calls one use case,
and maps the result (ARCH-14, PY-36).
"""

from dataclasses import dataclass
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import MISSING

from app.accounts import AuthenticatedSession
from app.generated import CreateSuggestionRequest
from app.idempotency import StoredResponse, parse_idempotency_key
from app.platform.web import (
    IDEMPOTENCY_KEY_HEADER,
    WebGuards,
    json_response,
    parse_json_body,
    parse_limit,
    provide,
    render_json,
    stored_json_response,
)
from app.suggestions import (
    ConflictingSuggestionRequestError,
    CreateSuggestion,
    IntentLabel,
    RequestedDraftRetry,
    RequestedFailedRetry,
    RequestedIntentOverride,
    RequestedSuggestion,
    Suggestion,
    SuggestionId,
    SuggestionTicketId,
)
from app.tickets.api.console_queues import (
    parse_console_cursor,
    parse_status_filter,
    to_summary_page,
)
from app.tickets.api.console_suggestion_views import to_pending_suggestion_view
from app.tickets.api.console_view_mappers import ConsoleViewMappers
from app.tickets.api.console_views import to_workspace
from app.tickets.api.developer_details_views import developer_details_body
from app.tickets.application import (
    GetConsoleTicket,
    GetSuggestionDeveloperDetails,
    ListConsoleTickets,
    RecordTicketView,
)
from app.tickets.domain import TicketId


@dataclass(frozen=True, slots=True)
class ConsoleTicketRoutes:
    """What the console's ticket reads and requests need from the composition root.

    Attributes:
        create_suggestion: Intent corrections and retries.
        guards: The `Origin` check and the session of a request.
        views: The mappings of other features that the workspace reuses.
    """

    list_tickets: ListConsoleTickets
    get_ticket: GetConsoleTicket
    record_view: RecordTicketView
    create_suggestion: CreateSuggestion
    guards: WebGuards[AuthenticatedSession]
    views: ConsoleViewMappers
    get_suggestion_developer_details: GetSuggestionDeveloperDetails


def render_created_suggestion(suggestion: Suggestion) -> StoredResponse:
    """Write the `202` response of `createSuggestion`, the one that every repeat returns.

    Args:
        suggestion: The new, pending suggestion.

    Returns:
        The status and the exact body text.
    """
    return StoredResponse(
        HTTPStatus.ACCEPTED.value, render_json(to_pending_suggestion_view(suggestion))
    )


def build_console_tickets_router(routes: ConsoleTicketRoutes) -> APIRouter:
    """Build the router of the console's ticket reads and requests.

    Args:
        routes: The use cases and dependencies.
    """
    router = APIRouter()
    _add_read_routes(router, routes)
    _add_view_route(router, routes)
    _add_suggestion_route(router, routes)
    return router


def _add_read_routes(router: APIRouter, routes: ConsoleTicketRoutes) -> None:
    current_session = Depends(routes.guards.current_session)
    list_tickets = Depends(provide(routes.list_tickets))
    get_ticket = Depends(provide(routes.get_ticket))

    @router.get("/v1/console/tickets", status_code=HTTPStatus.OK)
    async def handle_list_console_tickets(
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[ListConsoleTickets, list_tickets],
        status: Annotated[str | None, Query()] = None,
        limit: Annotated[str | None, Query()] = None,
        cursor: Annotated[str | None, Query()] = None,
    ) -> Response:
        support = use_case.authorize(session.principal)
        queue = parse_status_filter(status)
        page = await use_case.execute(
            support, queue, parse_console_cursor(cursor, queue), parse_limit(limit)
        )
        return json_response(to_summary_page(page))

    @router.get("/v1/console/tickets/{ticket_id}", status_code=HTTPStatus.OK)
    async def handle_get_console_ticket(
        ticket_id: str,
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[GetConsoleTicket, get_ticket],
    ) -> Response:
        workspace = await use_case.execute(session.principal, TicketId(ticket_id))
        return json_response(to_workspace(workspace, routes.views))


def _add_view_route(router: APIRouter, routes: ConsoleTicketRoutes) -> None:
    current_session = Depends(routes.guards.current_session)
    record_view = Depends(provide(routes.record_view))

    @router.post(
        "/v1/console/tickets/{ticket_id}/views",
        status_code=HTTPStatus.NO_CONTENT,
        dependencies=[Depends(routes.guards.check_origin)],
    )
    async def handle_record_ticket_view(
        ticket_id: str,
        request: Request,
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[RecordTicketView, record_view],
    ) -> Response:
        support = use_case.authorize(session.principal)
        key = parse_idempotency_key(request.headers.get(IDEMPOTENCY_KEY_HEADER))
        await use_case.execute(support, TicketId(ticket_id), key)
        return Response(status_code=HTTPStatus.NO_CONTENT)


def _add_suggestion_route(router: APIRouter, routes: ConsoleTicketRoutes) -> None:
    current_session = Depends(routes.guards.current_session)
    create_suggestion = Depends(provide(routes.create_suggestion))

    @router.post(
        "/v1/console/tickets/{ticket_id}/suggestions",
        status_code=HTTPStatus.ACCEPTED,
        dependencies=[Depends(routes.guards.check_origin)],
    )
    async def handle_create_suggestion(
        ticket_id: str,
        request: Request,
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[CreateSuggestion, create_suggestion],
    ) -> Response:
        support = use_case.authorize(session.principal)
        key = parse_idempotency_key(request.headers.get(IDEMPOTENCY_KEY_HEADER))
        body = await parse_json_body(request, CreateSuggestionRequest)
        stored = await use_case.execute(
            support, SuggestionTicketId(ticket_id), _parse_requested_suggestion(body), key
        )
        return stored_json_response(stored.status_code, stored.body)

    @router.get(
        "/v1/console/tickets/{ticket_id}/suggestions/{suggestion_id}/developer-details",
        status_code=HTTPStatus.OK,
    )
    async def handle_get_suggestion_developer_details(
        ticket_id: str,
        suggestion_id: str,
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[
            GetSuggestionDeveloperDetails,
            Depends(provide(routes.get_suggestion_developer_details)),
        ],
    ) -> Response:
        support = use_case.authorize(session.principal)
        details = await use_case.execute(support, TicketId(ticket_id), SuggestionId(suggestion_id))
        return JSONResponse(developer_details_body(details), status_code=HTTPStatus.OK)


def _parse_requested_suggestion(body: CreateSuggestionRequest) -> RequestedSuggestion:
    is_draft_retry = body.is_draft_retry is True
    if body.intent_override is not MISSING:
        if is_draft_retry:
            raise ConflictingSuggestionRequestError
        return RequestedIntentOverride(IntentLabel(body.intent_override.value))
    if is_draft_retry:
        return RequestedDraftRetry()
    return RequestedFailedRetry()
