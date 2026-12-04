"""The settings of backend: one typed class, validated at startup (ARCH-33 to ARCH-37, PY-43).

Only the composition root creates `Settings` and passes plain values on, so no other code
reads the environment. Every setting is listed with a comment in `backend/.env.example`. The
initial values come from the Settings tables of the backend foundation design and of the
backend ticket workflow design.
"""

import json
import re
from dataclasses import dataclass
from enum import StrEnum
from ipaddress import ip_address
from pathlib import Path
from typing import Annotated, LiteralString, Self

from pydantic import Field, HttpUrl, PositiveInt, SecretStr, field_validator, model_validator
from pydantic_core import PydanticCustomError
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

DATABASE_URL_SCHEME = "postgresql+asyncpg://"
# Relative to the working directory, as the seed file: `backend/` in a clone, the working
# directory of the image. The root certificate authority of Supabase (backend README, TLS).
DEFAULT_DATABASE_CA_FILE = Path("certs/supabase-root-ca.crt")
# An origin as browsers send it: a lowercase scheme and host, an optional port, and no path
# (RFC 6454). Comparison with the `Origin` header is exact.
_ORIGIN_PATTERN = re.compile(r"^https?://([a-z0-9.-]+|\[[0-9a-f:]+\])(:[0-9]{1,5})?$")
# An authorization header that `requests` sends as it is: a scheme and its credentials, visible
# ASCII words with one space between them, such as `Basic <base64>`. `requests` repeats a
# refused value in its error, which a log line could then carry (SEC-09). A single word, such as
# `Basic%20<base64>` copied from a URL-encoded variable, would fail every export.
_HEADER_VALUE_PATTERN = re.compile(r"^[!-~]+( [!-~]+)+$")
_HTTPS_SCHEME = "https"
_HTTP_SCHEME = "http"
# The telemetry container of the local run, the only named destination of `otlp_local`
# (local run design, Observability profile).
_LOCAL_TELEMETRY_HOST = "otel-lgtm"
# The bounds of a password in `CreateSessionRequest` of the contract, so that a seeded
# account can always sign in.
_PASSWORD_MIN_LENGTH = 1
_PASSWORD_MAX_LENGTH = 128

type SeedPassword = Annotated[
    SecretStr | None,
    Field(min_length=_PASSWORD_MIN_LENGTH, max_length=_PASSWORD_MAX_LENGTH),
]


class HandlingModeSetting(StrEnum):
    """The handling mode that new shop tickets get, as the tickets feature names it."""

    ASSISTED = "assisted"
    MANUAL = "manual"


class DatabaseTls(StrEnum):
    """How every connection to PostgreSQL is secured (SEC-28).

    `verify-full` connects over TLS, requires a server certificate signed by the authority of
    `database_ca_file`, and checks that it names the host of the URL. `disable` connects
    without TLS, only to a database on the same host, such as the local one and the one of CI.
    """

    DISABLE = "disable"
    VERIFY_FULL = "verify-full"


class TelemetryExporter(StrEnum):
    """Where spans, metrics, and log records go (ADR-0007, telemetry export design).

    `none` keeps all three in the process, so every request still has a trace ID. `otlp`
    exports them over OTLP/HTTP to `otlp_endpoint`, which must use `https`. `otlp_local`
    exports them over plain HTTP to `otel-lgtm` or a loopback address, for the local run only
    (SEC-28).
    """

    NONE = "none"
    OTLP = "otlp"
    OTLP_LOCAL = "otlp_local"


class Settings(BaseSettings):
    """Every setting of backend, read from environment variables of the same name."""

    # Without `hide_input_in_errors`, the text of a validation error repeats the refused value,
    # which can be a secret (PY-44).
    model_config = SettingsConfigDict(
        case_sensitive=False, extra="forbid", frozen=True, hide_input_in_errors=True
    )

    database_url_app: SecretStr
    database_url_owner: SecretStr | None = None
    database_tls: DatabaseTls = DatabaseTls.VERIFY_FULL
    database_ca_file: Path = DEFAULT_DATABASE_CA_FILE
    database_connect_timeout_ms: PositiveInt = 3_000
    database_statement_timeout_ms: PositiveInt = 5_000
    database_lock_timeout_ms: PositiveInt = 3_000
    database_pool_timeout_ms: PositiveInt = 3_000
    session_idle_timeout_ms: PositiveInt = 1_800_000
    session_absolute_lifetime_ms: PositiveInt = 28_800_000
    session_touch_interval_ms: PositiveInt = 60_000
    session_cookie_secure: bool = True
    allowed_origins: Annotated[tuple[str, ...], NoDecode, Field(min_length=1)]
    sign_in_failure_limit: PositiveInt = 5
    sign_in_failure_window_ms: PositiveInt = 900_000
    sign_in_failure_delay_ms: PositiveInt = 2_000
    idempotency_retention_ms: PositiveInt = 86_400_000
    default_handling_mode: HandlingModeSetting = HandlingModeSetting.ASSISTED
    seed_password_customer: SeedPassword = None
    seed_password_staff: SeedPassword = None
    seed_password_manager: SeedPassword = None
    seed_password_admin: SeedPassword = None
    ai_service_base_url: HttpUrl
    # An empty token would send `Authorization: Bearer ` and fail every call (ERR-17).
    ai_service_token: Annotated[SecretStr, Field(min_length=1)]
    ai_service_analysis_timeout_ms: PositiveInt = 3_000
    ai_service_draft_timeout_ms: PositiveInt = 11_000
    ai_service_read_timeout_ms: PositiveInt = 3_000
    # The caller's timeout of `createDraftJudgment` (ai-service contract 1.2.0, ADR-0043).
    ai_service_judgment_timeout_ms: PositiveInt = 10_000
    # The `backend_version` of `getAdminVersions`, from 1 to 64 characters (backend contract).
    backend_build_version: Annotated[str, Field(min_length=1, max_length=64)]
    suggestion_workers_per_replica: PositiveInt = 5
    suggestion_job_lease_ms: PositiveInt = 15_000
    suggestion_job_max_attempts: PositiveInt = 3
    suggestion_queue_poll_ms: PositiveInt = 500
    suggestion_events_poll_ms: PositiveInt = 1_000
    suggestion_events_max_ms: PositiveInt = 600_000
    # uvicorn takes whole seconds; after this wait it cancels every open response (ADR-0023).
    graceful_shutdown_timeout_ms: Annotated[PositiveInt, Field(multiple_of=1_000)] = 15_000
    telemetry_exporter: TelemetryExporter = TelemetryExporter.NONE
    # The base URL of the destination. Each exporter adds the path of its signal, such as
    # `/v1/traces`.
    otlp_endpoint: HttpUrl | None = None
    # The whole value of the `Authorization` header of every export, such as `Basic <base64>`
    # for Grafana Cloud (ADR-0016, Telemetry on Grafana Cloud, statement 4).
    otlp_authorization_header: SecretStr | None = None
    otlp_export_timeout_ms: PositiveInt = 10_000
    # One data point per series per minute (telemetry export design, Settings of `backend`).
    otlp_metric_export_interval_ms: PositiveInt = 60_000

    @field_validator("database_url_app", "database_url_owner")
    @classmethod
    def _require_asyncpg_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return value
        url = value.get_secret_value()
        if not _is_asyncpg_url(url):
            raise _ASYNCPG_URL_RULE.error()
        # TLS comes only from `database_tls`. SQLAlchemy would pass a query to `asyncpg.connect`:
        # `sslmode` stops it with a TypeError, and the TLS of the engine replaces `ssl` without
        # a word, so a URL that seems to ask for TLS could get another mode.
        if make_url(url).query:
            raise _DATABASE_URL_QUERY_RULE.error()
        return value

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _decode_origins(cls, value: object) -> object:
        # The environment holds text. Decoding it here keeps a malformed value an error of this
        # setting: decoded by pydantic-settings, its error would name no setting (ARCH-34).
        if not isinstance(value, str):
            return value
        try:
            return json.loads(value)
        except ValueError as error:
            raise _ORIGIN_LIST_RULE.error() from error

    @field_validator("allowed_origins")
    @classmethod
    def _require_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        if not all(_ORIGIN_PATTERN.fullmatch(origin) for origin in origins):
            raise _ORIGIN_RULE.error()
        return origins

    @field_validator("otlp_endpoint")
    @classmethod
    def _require_plain_base_url(cls, value: HttpUrl | None) -> HttpUrl | None:
        # A credential in the URL would bypass the checks of the header and reach the logs of
        # an HTTP library; a query or a fragment has no meaning in a base URL of OTLP.
        has_extra_parts = value is not None and (
            value.username is not None
            or value.password is not None
            or value.query is not None
            or value.fragment is not None
        )
        if has_extra_parts:
            raise _OTLP_ENDPOINT_PARTS_RULE.error()
        return value

    @field_validator("otlp_authorization_header")
    @classmethod
    def _require_header_value(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not _HEADER_VALUE_PATTERN.fullmatch(value.get_secret_value()):
            raise _HEADER_VALUE_RULE.error()
        return value

    @model_validator(mode="after")
    def _check_related_settings(self) -> Self:
        _check_telemetry_destination(
            self.telemetry_exporter, self.otlp_endpoint, self.otlp_authorization_header
        )
        if self.session_touch_interval_ms >= self.session_idle_timeout_ms:
            raise _TOUCH_INTERVAL_RULE.error()
        # A lease shorter than the draft call would let a second worker claim a running job
        # (ADR-0011, Suggestion job queue, item 3).
        if self.suggestion_job_lease_ms <= self.ai_service_draft_timeout_ms:
            raise _LEASE_RULE.error()
        # A judgment job holds the same lease while it waits for `createDraftJudgment`.
        if self.suggestion_job_lease_ms <= self.ai_service_judgment_timeout_ms:
            raise _JUDGMENT_LEASE_RULE.error()
        return self


@dataclass(frozen=True, slots=True)
class _SettingRule:
    error_type: LiteralString
    message: LiteralString
    setting_name: str | None = None

    def error(self) -> PydanticCustomError:
        context = None if self.setting_name is None else {"setting": self.setting_name}
        return PydanticCustomError(self.error_type, self.message, context)


_ASYNCPG_URL_RULE = _SettingRule(
    "database_url_format", "The value must be a well-formed URL that uses postgresql+asyncpg"
)
_DATABASE_URL_QUERY_RULE = _SettingRule(
    "database_url_query", "The URL may hold no query; database_tls sets TLS"
)
_ORIGIN_LIST_RULE = _SettingRule("origin_list_format", "The value must be a JSON list of origins")
_ORIGIN_RULE = _SettingRule(
    "origin_format", "Each allowed origin is a lowercase scheme, host, and optional port"
)
_HEADER_VALUE_RULE = _SettingRule(
    "header_value_format",
    "The value must be a scheme and credentials: visible ASCII words separated by single spaces",
)
_OTLP_ENDPOINT_PARTS_RULE = _SettingRule(
    "url_parts", "The base URL may hold no user, password, query, or fragment"
)
# Rules across settings name the setting in their context, because their error has no field.
_OTLP_ENDPOINT_RULE = _SettingRule(
    "setting_required",
    "Required when telemetry_exporter is otlp or otlp_local",
    "otlp_endpoint",
)
_OTLP_ENDPOINT_TLS_RULE = _SettingRule(
    "setting_requires_https", "Must use https when telemetry_exporter is otlp", "otlp_endpoint"
)
_OTLP_LOCAL_ENDPOINT_RULE = _SettingRule(
    "setting_requires_local_destination",
    "Must use http to otel-lgtm or a loopback address when telemetry_exporter is otlp_local",
    "otlp_endpoint",
)
_OTLP_HEADER_RULE = _SettingRule(
    "setting_not_allowed",
    "Allowed only when telemetry_exporter is otlp",
    "otlp_authorization_header",
)
_TOUCH_INTERVAL_RULE = _SettingRule(
    "setting_too_large",
    "Must be shorter than session_idle_timeout_ms",
    "session_touch_interval_ms",
)


_LEASE_RULE = _SettingRule(
    "setting_too_small",
    "Must be longer than ai_service_draft_timeout_ms",
    "suggestion_job_lease_ms",
)
_JUDGMENT_LEASE_RULE = _SettingRule(
    "setting_too_small",
    "Must be longer than ai_service_judgment_timeout_ms",
    "suggestion_job_lease_ms",
)


def _check_telemetry_destination(
    exporter: TelemetryExporter, endpoint: HttpUrl | None, authorization: SecretStr | None
) -> None:
    # The header is a credential, so it goes only to the TLS destination of `otlp` (SEC-28).
    if authorization is not None and exporter is not TelemetryExporter.OTLP:
        raise _OTLP_HEADER_RULE.error()
    if exporter is TelemetryExporter.NONE:
        return
    if endpoint is None:
        raise _OTLP_ENDPOINT_RULE.error()
    if exporter is TelemetryExporter.OTLP and endpoint.scheme != _HTTPS_SCHEME:
        raise _OTLP_ENDPOINT_TLS_RULE.error()
    if exporter is TelemetryExporter.OTLP_LOCAL and not _is_local_destination(endpoint):
        raise _OTLP_LOCAL_ENDPOINT_RULE.error()


def _is_local_destination(endpoint: HttpUrl) -> bool:
    # Plain HTTP stays on this host or in the network of the local run (SEC-28).
    if endpoint.scheme != _HTTP_SCHEME or endpoint.host is None:
        return False
    if endpoint.host == _LOCAL_TELEMETRY_HOST:
        return True
    try:
        return ip_address(endpoint.host.strip("[]")).is_loopback
    except ValueError:
        return False


def _is_asyncpg_url(url: str) -> bool:
    # The error of `make_url` can repeat part of the URL, so it never reaches the caller.
    try:
        make_url(url)
    except ArgumentError, ValueError:
        return False
    return url.startswith(DATABASE_URL_SCHEME)
