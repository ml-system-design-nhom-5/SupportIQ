"""The FastAPI application of an ai-service replica, wired from the settings (ARCH-21).

Creating the application does no I/O. Every operation except the health checks checks the
service token (ADR-0018, Access), and the FastAPI instrumentation gives every request a server
span that continues or starts its trace (LOG-05). The command creates the HTTP clients that
leave the system, and the lifespan closes them at shutdown, after it flushes the telemetry
within one deadline (ARCH-24, SEC-40; telemetry export and dashboards design, Shutdown).
"""

from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass

import httpx
from fastapi import Depends, FastAPI
from starlette.concurrency import run_in_threadpool

from app.composition_root.telemetry_wiring import ReplicaTelemetry, telemetry_without_export
from app.platform import CheckReadiness, Clock, EventName, EventRecorder
from app.platform.adapters.telemetry import instrument_application
from app.platform.adapters.trace_context import OpenTelemetryTraceContext
from app.platform.settings import Settings
from app.platform.web import (
    RequestLoggingMiddleware,
    build_health_router,
    build_service_token_guard,
    install_exception_handling,
)
from app.release import GetAssetVersions, ReleaseReadinessProbe, ReleaseSource
from app.release.api import build_release_router
from app.retrieval import GetKbDocumentVersion, KbDocumentSource
from app.retrieval.api import build_retrieval_router
from app.suggestions import CreateAnalysis, CreateDraft, CreateDraftJudgment, SuggestionPipeline
from app.suggestions.api import build_suggestions_router


@dataclass(frozen=True, slots=True)
class ServicePorts:
    """The ports that the operations of the contract run on.

    Attributes:
        release_source: Where the loaded release comes from.
        pipeline: The pipeline that computes analyses, drafts, and judgments of drafts.
        kb_documents: Where the document versions of the loaded KB come from.
    """

    release_source: ReleaseSource
    pipeline: SuggestionPipeline
    kb_documents: KbDocumentSource


def create_app(
    settings: Settings,
    events: EventRecorder,
    clock: Clock,
    ports: ServicePorts,
    egress_client: httpx.Client,
    *,
    telemetry: ReplicaTelemetry | None = None,
) -> FastAPI:
    """Create the application with every route of the contract and the health checks.

    Args:
        settings: The validated settings.
        events: Where events are recorded.
        clock: The clock of the process.
        ports: The ports that the operations run on.
        egress_client: The client of the egress allow-list, which the lifespan closes.
        telemetry: The telemetry of the replica, which the lifespan flushes and closes; when
            None, as in the gate's route check, spans and metrics stay in the process.

    Returns:
        The application, ready for an ASGI server.
    """
    replica_telemetry = telemetry_without_export() if telemetry is None else telemetry
    app = FastAPI(
        lifespan=_build_lifespan(events, egress_client, replica_telemetry),
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        # The contract defines no redirect, so a trailing slash is an unknown path.
        redirect_slashes=False,
    )
    install_exception_handling(app, events, OpenTelemetryTraceContext())
    app.add_middleware(RequestLoggingMiddleware, events=events, clock=clock)
    # The instrumentation wraps the whole middleware stack, so every log line and error body
    # of a request has its trace.
    instrument_application(app, replica_telemetry.telemetry)
    source = ports.release_source
    app.include_router(build_health_router(CheckReadiness((ReleaseReadinessProbe(source),))))
    service_token = Depends(build_service_token_guard(settings.service_token.get_secret_value()))
    for router in (
        build_suggestions_router(
            CreateAnalysis(source, ports.pipeline),
            CreateDraft(source, ports.pipeline),
            CreateDraftJudgment(source, ports.pipeline),
        ),
        build_retrieval_router(GetKbDocumentVersion(source, ports.kb_documents)),
        build_release_router(GetAssetVersions(source)),
    ):
        app.include_router(router, dependencies=[service_token])
    return app


def _build_lifespan(
    events: EventRecorder, egress_client: httpx.Client, telemetry: ReplicaTelemetry
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        events.record(EventName.STARTUP_COMPLETED)
        yield
        events.record(EventName.SHUTDOWN_STARTED)
        # The command created this client once, before the server started, and the Gemini
        # client of the pipeline sends every LLM call with it. Closing it may close sockets, so
        # it runs off the event loop, as the flush of the telemetry does, which comes last so
        # that it exports the spans and log lines of the shutdown too.
        await run_in_threadpool(egress_client.close)
        await run_in_threadpool(telemetry.shut_down)

    return lifespan
