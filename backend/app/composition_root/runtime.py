"""The long-lived resources of a `backend` replica and the routers wired on them (ARCH-21)."""

from dataclasses import dataclass
from pathlib import Path

import httpx
from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncEngine

from app.composition_root.accounts_wiring import wire_accounts
from app.composition_root.commerce_wiring import wire_commerce
from app.composition_root.reports_wiring import wire_reports
from app.composition_root.shared_ports import build_shared_ports
from app.composition_root.suggestions_wiring import wire_suggestions
from app.composition_root.telemetry_wiring import Telemetry, build_telemetry
from app.composition_root.tickets_wiring import wire_tickets
from app.platform import CheckReadiness, Clock, EventRecorder
from app.platform.adapters.database import (
    DatabaseReadinessProbe,
    DatabaseTimeouts,
    create_database_engine,
    create_session_factory,
)
from app.platform.settings import DatabaseTls, Settings
from app.suggestions import ClaimLoop


@dataclass(frozen=True, slots=True)
class Runtime:
    """What one replica creates at startup and closes at shutdown.

    Attributes:
        telemetry: The telemetry providers of the process, never installed as globals.
        app_engine: The engine that connects as `supportiq_app`.
        routers: The routers of every feature.
        ai_client: The HTTP client of ai-service, closed at shutdown.
        claim_loop: The claim loop of suggestion jobs, run by the lifespan.
    """

    telemetry: Telemetry
    app_engine: AsyncEngine
    check_readiness: CheckReadiness
    routers: tuple[APIRouter, ...]
    ai_client: httpx.AsyncClient
    claim_loop: ClaimLoop


def database_timeouts(settings: Settings) -> DatabaseTimeouts:
    """Collect the timeout settings of every database call (ERR-09)."""
    return DatabaseTimeouts(
        connect_ms=settings.database_connect_timeout_ms,
        statement_ms=settings.database_statement_timeout_ms,
        lock_ms=settings.database_lock_timeout_ms,
        pool_ms=settings.database_pool_timeout_ms,
    )


def database_ca_file(settings: Settings) -> Path | None:
    """Return the certificate authority that every database connection checks (SEC-28).

    Returns:
        `database_ca_file` when `database_tls` is `verify-full`; None, so no TLS, when it is
        `disable`.
    """
    if settings.database_tls is DatabaseTls.VERIFY_FULL:
        return settings.database_ca_file
    return None


def build_runtime(
    settings: Settings,
    events: EventRecorder,
    clock: Clock,
    ai_service_transport: httpx.AsyncBaseTransport | None,
) -> Runtime:
    """Create the resources of a replica and wire every feature on them.

    Args:
        settings: The validated settings.
        events: Where events are recorded.
        clock: The clock of the process.
        ai_service_transport: The transport of the ai-service client; None for the network.

    Returns:
        The runtime. Nothing here opens a connection.

    Raises:
        DatabaseCaFileError: `database_tls` is `verify-full`, and `database_ca_file` holds no
            certificate authority, so the replica stops at startup.
    """
    engine = create_database_engine(
        settings.database_url_app.get_secret_value(),
        database_timeouts(settings),
        ca_file=database_ca_file(settings),
    )
    session_factory = create_session_factory(engine)
    telemetry = build_telemetry(settings)
    shared = build_shared_ports(settings, events, clock, telemetry)
    accounts = wire_accounts(settings, session_factory, shared)
    suggestions = wire_suggestions(
        settings, session_factory, shared, accounts, ai_service_transport
    )
    return Runtime(
        telemetry=telemetry,
        app_engine=engine,
        check_readiness=CheckReadiness((DatabaseReadinessProbe(engine),)),
        routers=(
            *accounts.routers,
            wire_commerce(session_factory, accounts),
            *wire_tickets(settings, session_factory, shared, accounts, suggestions),
            *suggestions.routers,
            wire_reports(session_factory, shared, accounts),
        ),
        ai_client=suggestions.ai_client,
        claim_loop=suggestions.claim_loop,
    )
