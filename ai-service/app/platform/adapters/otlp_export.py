"""The OTLP/HTTP exporters of spans and metrics, which send only through the telemetry client.

They serialize with the encoders of `opentelemetry-exporter-otlp-proto-common`, which open no
connection, and post the protobuf body with the client that the egress module created for the
telemetry destination (ADR-0039, Destination and egress, statement 3). No exporter library that
opens its own connection is used. A batch that fails, is refused, or outlasts the export timeout
is dropped and never sent again (ADR-0039, Reliability, statement 2): the export raises, and the
processor of the SDK logs the error type through its own logger, which the logging setup writes
to stdout only. The log exporter lives in the telemetry setup module, the only module that
imports the log modules of OpenTelemetry Python (ADR-0039, Signals, statement 4).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import ClassVar, override

import httpx
from opentelemetry.exporter.otlp.proto.common.metrics_encoder import encode_metrics
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.sdk.metrics.export import MetricExporter, MetricExportResult, MetricsData
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

from app.platform import MILLISECONDS_PER_SECOND, AiServiceError, ErrorCode

# The path of each signal under the OTLP base URL (OTLP/HTTP specification).
TRACES_PATH = "/v1/traces"
METRICS_PATH = "/v1/metrics"
LOGS_PATH = "/v1/logs"
PROTOBUF_CONTENT_TYPE = "application/x-protobuf"
_CONTENT_TYPE_HEADER = "Content-Type"
_AUTHORIZATION_HEADER = "Authorization"
_PATH_SEPARATOR = "/"


class TelemetryExportFailedError(AiServiceError):
    """One export failed, was refused, or timed out, so its batch is dropped."""

    code: ClassVar[ErrorCode] = ErrorCode.INTERNAL_ERROR

    def __init__(self, path: str) -> None:
        """Keep the path of the signal, never the endpoint or the body.

        Args:
            path: The path of the signal, such as `/v1/traces`.
        """
        super().__init__(f"The export to {path} failed, so its batch is dropped.")
        self.path = path


@dataclass(frozen=True, slots=True)
class OtlpDestination:
    """Where the exporters send.

    Attributes:
        endpoint: The OTLP base URL that the egress module checked, without a signal path.
        timeout_ms: The longest wait of one export (ERR-09).
        authorization: The value of the `Authorization` header, a secret, or None to send none.
    """

    endpoint: str
    timeout_ms: int
    authorization: str | None = field(default=None, repr=False)


class OtlpSender:
    """Post one encoded OTLP request with the telemetry client, or raise."""

    def __init__(self, client: httpx.Client, destination: OtlpDestination) -> None:
        """Keep the client and the destination.

        Args:
            client: The telemetry client of the egress module, which refuses every other host.
            destination: Where to send, and how long to wait.
        """
        self._client = client
        self._base_url = destination.endpoint.rstrip(_PATH_SEPARATOR)
        self._timeout = httpx.Timeout(destination.timeout_ms / MILLISECONDS_PER_SECOND)
        headers = {_CONTENT_TYPE_HEADER: PROTOBUF_CONTENT_TYPE}
        if destination.authorization is not None:
            headers[_AUTHORIZATION_HEADER] = destination.authorization
        self._headers = headers

    def send(self, path: str, body: bytes) -> None:
        """Post the body to the path of its signal, once.

        Args:
            path: The path of the signal, such as `/v1/traces`.
            body: The serialized OTLP protobuf request.

        Raises:
            TelemetryExportFailedError: The client refused the request, the request failed or
                timed out, or the destination did not answer with a `2xx` status.
        """
        try:
            response = self._client.post(
                f"{self._base_url}{path}",
                content=body,
                headers=self._headers,
                timeout=self._timeout,
            )
        except httpx.HTTPError as error:
            raise TelemetryExportFailedError(path) from error
        if not response.is_success:
            raise TelemetryExportFailedError(path)


class OtlpSpanExporter(SpanExporter):
    """Export finished spans, already redacted, as one OTLP/HTTP request per batch."""

    def __init__(self, sender: OtlpSender) -> None:
        """Keep the sender.

        Args:
            sender: Posts the encoded batch.
        """
        self._sender = sender
        self._is_shut_down = False

    @override
    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        """Encode the batch and post it once; a failure raises and drops the batch.

        Returns:
            Success, or failure after shutdown, when nothing is sent.
        """
        if self._is_shut_down:
            return SpanExportResult.FAILURE
        self._sender.send(TRACES_PATH, encode_spans(spans).SerializeToString())
        return SpanExportResult.SUCCESS

    @override
    def shutdown(self) -> None:
        """Refuse every later export, which the specification requires."""
        self._is_shut_down = True

    @override
    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        """Return at once: the exporter keeps no batch of its own.

        Returns:
            Always True.
        """
        return True


class OtlpMetricExporter(MetricExporter):
    """Export the readings of the periodic reader as one OTLP/HTTP request per collection."""

    def __init__(self, sender: OtlpSender) -> None:
        """Keep the sender; temporality and aggregation stay the defaults of the SDK.

        Args:
            sender: Posts the encoded readings.
        """
        super().__init__()
        self._sender = sender
        self._is_shut_down = False

    @override
    def export(
        self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs: object
    ) -> MetricExportResult:
        """Encode the readings and post them once; a failure raises and drops them.

        The sender applies the export timeout of the settings, so `timeout_millis` is unused.

        Returns:
            Success, or failure after shutdown, when nothing is sent.
        """
        if self._is_shut_down:
            return MetricExportResult.FAILURE
        self._sender.send(METRICS_PATH, encode_metrics(metrics_data).SerializeToString())
        return MetricExportResult.SUCCESS

    @override
    def shutdown(self, timeout_millis: float = 30_000, **kwargs: object) -> None:
        """Refuse every later export, which the specification requires."""
        self._is_shut_down = True

    @override
    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        """Return at once: the exporter keeps no readings of its own.

        Returns:
            Always True.
        """
        return True
