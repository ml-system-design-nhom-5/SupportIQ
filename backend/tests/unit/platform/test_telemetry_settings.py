"""Tests of the telemetry settings and of the refusal of `OTEL_*` variables (PY-44).

The exporter decides which endpoint is allowed, the authorization header goes only with
`otlp`, and loading names every refused variable without its value (telemetry export and
dashboards design).
"""

import pytest
from pydantic import SecretStr

from app.composition_root.settings_loading import (
    SettingsInvalidError,
    load_settings,
    refused_open_telemetry_variables,
)
from app.platform import EventName
from app.platform.settings import TelemetryExporter
from tests.unit.platform.fakes import RecordingEventRecorder
from tests.unit.platform.settings_builders import (
    TEST_APP_URL,
    TEST_OTLP_AUTHORIZATION,
    build_test_settings,
)
from tests.unit.platform.settings_environment import (
    ENVIRONMENT,
    HTTPS_OTLP_ENDPOINT,
    REQUIRED_VALUES,
    names_of_invalid_settings,
    use_only_this_environment,
)

LOCAL_OTLP_ENDPOINT = "http://otel-lgtm:4318"
build_settings = build_test_settings


@pytest.mark.parametrize("exporter", ["otlp", "otlp_local"])
def test_settings_require_the_otlp_endpoint_when_an_exporter_is_chosen(exporter: str) -> None:
    names = names_of_invalid_settings(**(REQUIRED_VALUES | {"telemetry_exporter": exporter}))

    assert names == ("otlp_endpoint",)


def test_settings_keep_no_endpoint_when_nothing_is_exported() -> None:
    settings = build_settings(telemetry_exporter="none")

    assert settings.otlp_endpoint is None


def test_settings_accept_the_otlp_exporter_with_an_https_endpoint() -> None:
    settings = build_settings(telemetry_exporter="otlp", otlp_endpoint=HTTPS_OTLP_ENDPOINT)

    assert str(settings.otlp_endpoint) == HTTPS_OTLP_ENDPOINT


@pytest.mark.parametrize(
    "endpoint", ["http://otlp.test/otlp", "http://otel-lgtm:4318", "http://127.0.0.1:4318"]
)
def test_settings_refuse_the_otlp_exporter_with_a_plain_http_endpoint(endpoint: str) -> None:
    names = names_of_invalid_settings(
        **(REQUIRED_VALUES | {"telemetry_exporter": "otlp", "otlp_endpoint": endpoint})
    )

    assert names == ("otlp_endpoint",)


@pytest.mark.parametrize(
    "endpoint",
    [
        LOCAL_OTLP_ENDPOINT,
        "http://127.0.0.1:4318",
        "http://127.0.0.2:4318",
        "http://[::1]:4318",
    ],
)
def test_settings_accept_the_local_exporter_with_a_local_http_endpoint(endpoint: str) -> None:
    settings = build_settings(telemetry_exporter="otlp_local", otlp_endpoint=endpoint)

    assert settings.telemetry_exporter is TelemetryExporter.OTLP_LOCAL


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://otlp.test:4318",
        "http://otel-lgtm.example:4318",
        "http://10.0.0.5:4318",
        "http://localhost:4318",
        "https://otel-lgtm:4318",
        "https://otlp-gateway-prod-eu-west-2.grafana.net/otlp",
    ],
)
def test_settings_refuse_the_local_exporter_with_another_destination(endpoint: str) -> None:
    names = names_of_invalid_settings(
        **(REQUIRED_VALUES | {"telemetry_exporter": "otlp_local", "otlp_endpoint": endpoint})
    )

    assert names == ("otlp_endpoint",)


def test_settings_accept_an_otlp_authorization_header_with_the_otlp_exporter() -> None:
    settings = build_settings(
        telemetry_exporter="otlp",
        otlp_endpoint=HTTPS_OTLP_ENDPOINT,
        otlp_authorization_header=TEST_OTLP_AUTHORIZATION,
    )

    assert settings.otlp_authorization_header == SecretStr(TEST_OTLP_AUTHORIZATION)


@pytest.mark.parametrize(
    ("exporter", "endpoint"),
    [("none", None), ("none", HTTPS_OTLP_ENDPOINT), ("otlp_local", LOCAL_OTLP_ENDPOINT)],
)
def test_settings_refuse_an_otlp_authorization_header_without_the_otlp_exporter(
    exporter: str, endpoint: str | None
) -> None:
    names = names_of_invalid_settings(
        **(
            REQUIRED_VALUES
            | {
                "telemetry_exporter": exporter,
                "otlp_endpoint": endpoint,
                "otlp_authorization_header": TEST_OTLP_AUTHORIZATION,
            }
        )
    )

    assert names == ("otlp_authorization_header",)


def test_loading_names_an_endpoint_with_a_credential_and_never_shows_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_only_this_environment(
        monkeypatch,
        ENVIRONMENT
        | {
            "TELEMETRY_EXPORTER": "otlp",
            "OTLP_ENDPOINT": "https://instance:otlp-url-secret@otlp.test/otlp",
        },
    )
    events = RecordingEventRecorder()

    with pytest.raises(SettingsInvalidError) as caught:
        load_settings(events)

    assert events.of(EventName.SETTINGS_INVALID)[0].attributes == {"setting_names": "otlp_endpoint"}
    assert "otlp-url-secret" not in f"{caught.value} {caught.value!r}"
    assert "otlp-url-secret" not in f"{caught.value.__cause__} {caught.value.__cause__!r}"


def test_loading_names_a_refused_local_endpoint_and_never_shows_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refused_endpoint = "http://otlp-refused.test:4318"
    use_only_this_environment(
        monkeypatch,
        ENVIRONMENT | {"TELEMETRY_EXPORTER": "otlp_local", "OTLP_ENDPOINT": refused_endpoint},
    )
    events = RecordingEventRecorder()

    with pytest.raises(SettingsInvalidError) as caught:
        load_settings(events)

    assert events.of(EventName.SETTINGS_INVALID)[0].attributes == {"setting_names": "otlp_endpoint"}
    assert "otlp-refused" not in f"{caught.value} {caught.value!r}"


def test_loading_names_a_malformed_otlp_authorization_header_and_never_shows_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_only_this_environment(
        monkeypatch, ENVIRONMENT | {"OTLP_AUTHORIZATION_HEADER": f"{TEST_OTLP_AUTHORIZATION}\n"}
    )
    events = RecordingEventRecorder()

    with pytest.raises(SettingsInvalidError) as caught:
        load_settings(events)

    assert events.of(EventName.SETTINGS_INVALID)[0].attributes == {
        "setting_names": "otlp_authorization_header"
    }
    assert TEST_OTLP_AUTHORIZATION not in f"{caught.value} {caught.value!r}"
    assert TEST_OTLP_AUTHORIZATION not in f"{caught.value.__cause__} {caught.value.__cause__!r}"


def test_loading_names_every_open_telemetry_variable_in_order_and_never_its_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_only_this_environment(
        monkeypatch,
        ENVIRONMENT
        | {
            "OTEL_SDK_DISABLED": "true",
            "OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Basic otel-header-secret",
            "OTEL_SERVICE_NAME": "",
        },
    )
    events = RecordingEventRecorder()

    with pytest.raises(SettingsInvalidError) as caught:
        load_settings(events)

    assert events.of(EventName.SETTINGS_INVALID)[0].attributes == {
        "setting_names": "OTEL_EXPORTER_OTLP_HEADERS,OTEL_SDK_DISABLED,OTEL_SERVICE_NAME"
    }
    assert events.of(EventName.SETTINGS_LOADED) == ()
    assert "otel-header-secret" not in f"{caught.value} {caught.value!r}"


def test_loading_names_open_telemetry_variables_after_the_invalid_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_only_this_environment(
        monkeypatch,
        ENVIRONMENT
        | {
            "DATABASE_URL_APP": f"{TEST_APP_URL}?sslmode=require",
            "OTEL_RESOURCE_ATTRIBUTES": "a=b",
        },
    )
    events = RecordingEventRecorder()

    with pytest.raises(SettingsInvalidError) as caught:
        load_settings(events)

    assert caught.value.setting_names == ("database_url_app", "OTEL_RESOURCE_ATTRIBUTES")
    assert events.of(EventName.SETTINGS_INVALID)[0].attributes == {
        "setting_names": "database_url_app,OTEL_RESOURCE_ATTRIBUTES"
    }


def test_loading_accepts_the_stable_conventions_variable_that_backend_sets_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_only_this_environment(monkeypatch, ENVIRONMENT | {"OTEL_SEMCONV_STABILITY_OPT_IN": "http"})
    events = RecordingEventRecorder()

    load_settings(events)

    assert len(events.of(EventName.SETTINGS_LOADED)) == 1
    assert events.of(EventName.SETTINGS_INVALID) == ()


@pytest.mark.parametrize(
    ("names", "refused"),
    [
        ((), ()),
        (("OTEL_SEMCONV_STABILITY_OPT_IN",), ()),
        (("OTEL_",), ("OTEL_",)),
        (("MY_OTEL_HEADERS", "OTELX", "otel_service_name"), ()),
        (
            ("OTEL_TRACES_EXPORTER", "OTEL_LOGS_EXPORTER"),
            ("OTEL_LOGS_EXPORTER", "OTEL_TRACES_EXPORTER"),
        ),
    ],
)
def test_only_variables_that_start_with_otel_are_refused(
    names: tuple[str, ...], refused: tuple[str, ...]
) -> None:
    assert refused_open_telemetry_variables(dict.fromkeys(names, "value")) == refused
