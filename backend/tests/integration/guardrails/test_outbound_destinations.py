"""Guardrail: backend connects only to the destinations that its settings name (TEST-26).

The deployment has no network-level filter for outbound connections, so the list of ADR-0010 is
enforced in code: the settings name the database, ai-service, and the telemetry destination,
and no other module of backend imports a network client ([ADR-0016, Outbound connections](
../../../../docs/decisions/0016-hosting-on-free-tiers.md#outbound-connections), item 1; SEC-40).
"""

import ast
import io
from collections.abc import Callable
from pathlib import Path
from typing import get_args

import pytest
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.metrics.export import ConsoleMetricExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import HttpUrl

from app.composition_root.runtime import build_runtime
from app.platform.adapters.telemetry import shut_down_within
from app.platform.settings import Settings, TelemetryExporter
from tests.unit.platform.fakes import FakeClock, RecordingEventRecorder
from tests.unit.platform.settings_builders import build_test_settings

SOURCE_ROOT = Path(__file__).parents[3] / "app"
DESTINATION_SETTINGS = {
    "database_url_app",
    "database_url_owner",
    "ai_service_base_url",
    "otlp_endpoint",
}
DESTINATION_WORDS = ("url", "endpoint", "host")
NETWORK_MODULES = (
    "httpx",
    "requests",
    "urllib3",
    "aiohttp",
    "urllib.request",
    "http.client",
    "socket",
    "ssl",
    "asyncpg",
    "psycopg",
    "psycopg2",
    "smtplib",
    "ftplib",
    "websockets",
    "grpc",
    "opentelemetry.exporter",
)
ENGINE_FACTORIES = ("create_async_engine", "create_engine")
# The client of ai-service and the modules that pass its transport or hold it as a type; the
# driver, the engine, and the verified TLS of the database; and the exporters of telemetry,
# with the HTTP session that they send with.
IMPORTERS = {
    "httpx": {
        "composition_root/runtime.py",
        "composition_root/suggestions_wiring.py",
        "composition_root/web_application.py",
        "suggestions/adapters/ai_service_client.py",
    },
    "asyncpg": {"platform/adapters/database.py"},
    "create_async_engine": {"platform/adapters/database.py"},
    "ssl": {"platform/adapters/database.py"},
    "opentelemetry.exporter": {
        "platform/adapters/telemetry.py",
        "platform/adapters/metrics_export.py",
        "platform/adapters/log_export.py",
    },
    "requests": {"platform/adapters/telemetry.py"},
}
DATABASE_URL = "postgresql+asyncpg://supportiq_app:not-a-password@db.destination.test:6543/demo"
AI_SERVICE_URL = "https://ai.destination.test/"
OTLP_ENDPOINT = "https://otlp.destination.test/otlp"
# The exporter of each signal, and an in-memory stand-in that opens no connection.
EXPORTER_FAKES: dict[str, Callable[[], object]] = {
    "create_otlp_span_exporter": InMemorySpanExporter,
    "create_otlp_metric_exporter": lambda: ConsoleMetricExporter(out=io.StringIO()),
    "create_otlp_log_exporter": InMemoryLogRecordExporter,
}


def network_imports(source: Path) -> set[str]:
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module)
            imported.update(f"{node.module}.{alias.name}" for alias in node.names)
            imported.update(alias.name for alias in node.names if alias.name in ENGINE_FACTORIES)
    return {
        network
        for name in imported
        for network in (*NETWORK_MODULES, *ENGINE_FACTORIES)
        if name == network or name.startswith(f"{network}.")
    }


def test_the_settings_name_exactly_the_outbound_destinations() -> None:
    """The settings that name a destination are exactly the database, ai-service, and telemetry.

    A setting names a destination when its name holds `url`, `endpoint`, or `host`, or its type
    is `HttpUrl`. A destination with another kind of name still meets the import check.
    """
    named = {
        name
        for name, field in Settings.model_fields.items()
        if any(word in name for word in DESTINATION_WORDS)
        or field.annotation is HttpUrl
        or HttpUrl in get_args(field.annotation)
    }

    assert named == DESTINATION_SETTINGS


def test_only_the_clients_of_those_destinations_import_a_network_library() -> None:
    importers: dict[str, set[str]] = {}
    for source in sorted(SOURCE_ROOT.rglob("*.py")):
        for network in network_imports(source):
            importers.setdefault(network, set()).add(source.relative_to(SOURCE_ROOT).as_posix())

    assert importers == IMPORTERS


@pytest.fixture
def exporter_endpoints(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Replace the exporter of each signal with a stand-in that keeps the endpoint it got.

    Args:
        monkeypatch: Replaces the exporter factories of the composition root for the test.

    Returns:
        The endpoint that each factory received, by factory name.
    """
    endpoints: dict[str, str] = {}
    for factory, fake in EXPORTER_FAKES.items():
        monkeypatch.setattr(
            f"app.composition_root.telemetry_wiring.{factory}",
            _recording_factory(factory, fake, endpoints),
        )
    return endpoints


@pytest.mark.anyio
async def test_each_outbound_client_takes_its_destination_from_the_settings(
    exporter_endpoints: dict[str, str],
) -> None:
    settings = build_test_settings(
        database_url_app=DATABASE_URL,
        ai_service_base_url=AI_SERVICE_URL,
        telemetry_exporter=TelemetryExporter.OTLP,
        otlp_endpoint=OTLP_ENDPOINT,
    )

    runtime = build_runtime(settings, RecordingEventRecorder(), FakeClock(), None)

    url = runtime.app_engine.url
    assert (url.host, url.port, url.database) == ("db.destination.test", 6543, "demo")
    assert str(runtime.ai_client.base_url) == AI_SERVICE_URL
    # One destination for the three signals (telemetry export design, Settings of backend).
    assert exporter_endpoints == dict.fromkeys(EXPORTER_FAKES, OTLP_ENDPOINT)
    await runtime.ai_client.aclose()
    await runtime.app_engine.dispose()
    shut_down_within(runtime.telemetry.shutdowns(), runtime.telemetry.shutdown_deadline_ms)


def _recording_factory(
    factory: str, fake: Callable[[], object], endpoints: dict[str, str]
) -> Callable[..., object]:
    def record(endpoint: str, *, timeout_ms: int, authorization: str | None) -> object:
        del timeout_ms, authorization
        endpoints[factory] = endpoint
        return fake()

    return record
