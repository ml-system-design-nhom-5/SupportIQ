"""Tests of the lifespan of the web application: the telemetry shutdown never blocks the loop."""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import httpx
import pytest

from app.composition_root import BackgroundWork, create_app, web_application
from app.platform.adapters.telemetry import shut_down_within
from tests.unit.platform.fakes import FakeClock, RecordingEventRecorder
from tests.unit.platform.settings_builders import build_test_settings

EXPORT_TIMEOUT_MS = 2_500
CONNECTION_REFUSED = "ai-service refused the connection"

pytestmark = pytest.mark.anyio


@dataclass(slots=True)
class ShutdownCalls:
    """Each wait for the telemetry shutdowns: its deadline and whether a loop ran in its thread."""

    deadlines_ms: list[int] = field(default_factory=list[int])
    ran_in_a_loop: list[bool] = field(default_factory=list[bool])

    def shut_down_within(self, shutdowns: Sequence[Callable[[], object]], deadline_ms: int) -> None:
        """Record the call, then shut the providers down as the real function does.

        Args:
            shutdowns: The shutdowns of the providers.
            deadline_ms: The deadline that they share.
        """
        self.deadlines_ms.append(deadline_ms)
        self.ran_in_a_loop.append(_has_running_loop())
        shut_down_within(shutdowns, deadline_ms)


def _has_running_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


async def refuse_connection(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(CONNECTION_REFUSED, request=request)


async def test_the_telemetry_shutdown_runs_in_a_worker_thread_with_the_export_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = ShutdownCalls()
    monkeypatch.setattr(web_application, "shut_down_within", calls.shut_down_within)
    app = create_app(
        build_test_settings(otlp_export_timeout_ms=EXPORT_TIMEOUT_MS),
        RecordingEventRecorder(),
        FakeClock(),
        background=BackgroundWork.NONE,
        ai_service_transport=httpx.MockTransport(refuse_connection),
    )

    async with app.router.lifespan_context(app):
        pass

    assert calls.deadlines_ms == [EXPORT_TIMEOUT_MS]
    assert calls.ran_in_a_loop == [False]
