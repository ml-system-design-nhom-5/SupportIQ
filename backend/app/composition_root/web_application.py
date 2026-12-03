"""The FastAPI application of the `backend` replicas, wired from the settings (ARCH-21).

Creating the application does no I/O. The engine connects on the first request, and the
lifespan closes the engine and the telemetry providers at shutdown (ARCH-24, PY-34).
"""

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from enum import StrEnum

import httpx
from fastapi import FastAPI
from opentelemetry.trace import Tracer

from app.composition_root.runtime import Runtime, build_runtime
from app.platform import Clock, EventName, EventRecorder
from app.platform.adapters.log_export import EXPORTED_LOGGER_NAME
from app.platform.adapters.logging_setup import JsonLogHandler
from app.platform.adapters.telemetry import (
    OpenTelemetryTraceContext,
    instrument_application,
    instrument_engine,
    shut_down_within,
    uninstrument_engines,
)
from app.platform.settings import Settings
from app.platform.web import (
    RequestLoggingMiddleware,
    build_health_router,
    install_exception_handling,
)

TRACER_NAME = "app"
START_SPAN = "start_backend"
STOP_SPAN = "stop_backend"


class BackgroundWork(StrEnum):
    """What a replica runs beside its requests (ARCH-41).

    A replica runs the claim loop of suggestion jobs. Tests of the HTTP operations run without
    it, so no job runs behind their back; the tests of the queue run the loop themselves.
    """

    SUGGESTION_JOBS = "suggestion_jobs"
    NONE = "none"


def create_app(
    settings: Settings,
    events: EventRecorder,
    clock: Clock,
    *,
    background: BackgroundWork = BackgroundWork.SUGGESTION_JOBS,
    ai_service_transport: httpx.AsyncBaseTransport | None = None,
    log_handler: JsonLogHandler | None = None,
) -> FastAPI:
    """Create the application with every route of the contract and the health checks.

    Args:
        settings: The validated settings.
        events: Where events are recorded.
        clock: The clock of the process.
        background: What the replica runs beside its requests.
        ai_service_transport: The transport of the ai-service client; None for the network.
            Tests pass an in-memory one, so no test opens a socket to ai-service.
        log_handler: The handler of the process's log lines. The lifespan starts its export
            when the settings export telemetry, and stops it before the providers shut down.
            None exports no log record.

    Returns:
        The application, ready for an ASGI server.
    """
    runtime = build_runtime(settings, events, clock, ai_service_transport)
    app = FastAPI(
        lifespan=_build_lifespan(runtime, events, background, log_handler),
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        # The contract defines no redirect, so a trailing slash is an unknown path.
        redirect_slashes=False,
    )
    install_exception_handling(app, events, OpenTelemetryTraceContext())
    app.add_middleware(RequestLoggingMiddleware, events=events, clock=clock)
    app.include_router(build_health_router(runtime.check_readiness))
    for router in runtime.routers:
        app.include_router(router)
    instrument_application(app, runtime.telemetry.tracer_provider, runtime.telemetry.meter_provider)
    return app


def _build_lifespan(
    runtime: Runtime,
    events: EventRecorder,
    background: BackgroundWork,
    log_handler: JsonLogHandler | None,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        logger_provider = runtime.telemetry.logger_provider
        if log_handler is not None and logger_provider is not None:
            log_handler.start_export(logger_provider.get_logger(EXPORTED_LOGGER_NAME))
        tracer = runtime.telemetry.tracer_provider.get_tracer(TRACER_NAME)
        with tracer.start_as_current_span(START_SPAN):
            instrument_engine(runtime.app_engine, runtime.telemetry.tracer_provider)
            events.record(EventName.STARTUP_COMPLETED)
        try:
            # The claim loop is owned by a task group, so it is awaited at shutdown (PY-33).
            async with asyncio.TaskGroup() as group:
                if background is BackgroundWork.SUGGESTION_JOBS:
                    group.create_task(runtime.claim_loop.run())
                try:
                    yield
                finally:
                    runtime.claim_loop.stop()
        finally:
            await _shut_down(runtime, events, tracer, log_handler)

    return lifespan


async def _shut_down(
    runtime: Runtime, events: EventRecorder, tracer: Tracer, log_handler: JsonLogHandler | None
) -> None:
    # Runs even when the server stops with an error. The telemetry providers are shut down last,
    # and even when releasing another resource fails, so the spans, readings, and log records of
    # the shutdown are exported. The three share one deadline, after which the rest is dropped
    # (telemetry design, Shutdown).
    try:
        with tracer.start_as_current_span(STOP_SPAN):
            events.record(EventName.SHUTDOWN_STARTED)
            await runtime.ai_client.aclose()
            uninstrument_engines()
            await runtime.app_engine.dispose()
    finally:
        if log_handler is not None:
            log_handler.stop_export()
        telemetry = runtime.telemetry
        # Waiting for the shutdowns blocks up to the deadline, so it runs in a worker thread and
        # the event loop keeps serving its other tasks (PY-30).
        await asyncio.to_thread(
            shut_down_within, telemetry.shutdowns(), telemetry.shutdown_deadline_ms
        )
