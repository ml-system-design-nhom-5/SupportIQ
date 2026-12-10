"""Startup reads the settings from the environment and stops on invalid ones (ARCH-34)."""

from pathlib import Path

import pytest

from app.composition_root.settings_loading import (
    SettingsInvalidError,
    load_settings,
)
from app.platform import EventName
from app.platform.settings import TelemetryExporter
from tests.unit.platform.fakes import LLM_ENVIRONMENT, RecordingEventRecorder

SERVICE_TOKEN_VARIABLE = "SERVICE_TOKEN"
SERVICE_TOKEN = "service-token-for-unit-tests"
RELEASE_MANIFEST_PATH_VARIABLE = "RELEASE_MANIFEST_PATH"
RELEASE_MANIFEST_PATH = "/srv/release/release-manifest.json"


@pytest.fixture(autouse=True)
def required_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RELEASE_MANIFEST_PATH_VARIABLE, RELEASE_MANIFEST_PATH)
    for name, value in LLM_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)


def test_valid_settings_are_loaded_and_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    events = RecordingEventRecorder()

    settings = load_settings(events)

    assert settings.service_token.get_secret_value() == SERVICE_TOKEN
    assert settings.release_manifest_path == Path(RELEASE_MANIFEST_PATH)
    assert events.names() == (EventName.SETTINGS_LOADED,)


def test_a_missing_release_manifest_path_stops_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.delenv(RELEASE_MANIFEST_PATH_VARIABLE)
    events = RecordingEventRecorder()

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(events)

    assert raised.value.setting_names == ("release_manifest_path",)
    (invalid,) = events.of(EventName.SETTINGS_INVALID)
    assert invalid.attributes == {"setting_names": "release_manifest_path"}


@pytest.mark.parametrize("value", [None, ""])
def test_a_missing_or_empty_service_token_stops_startup_without_its_value(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv(SERVICE_TOKEN_VARIABLE, raising=False)
    else:
        monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, value)
    events = RecordingEventRecorder()

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(events)

    assert raised.value.setting_names == ("service_token",)
    (invalid,) = events.of(EventName.SETTINGS_INVALID)
    assert invalid.attributes == {"setting_names": "service_token"}


def test_the_service_token_never_appears_in_the_repr_of_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)

    settings = load_settings(RecordingEventRecorder())

    assert SERVICE_TOKEN not in repr(settings)


def test_the_llm_settings_have_the_budget_of_nfr_07_and_the_values_of_main(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)

    settings = load_settings(RecordingEventRecorder())

    assert settings.gemini_api_key.get_secret_value() == LLM_ENVIRONMENT["GEMINI_API_KEY"]
    assert LLM_ENVIRONMENT["GEMINI_API_KEY"] not in repr(settings)
    assert settings.gemini_model == "gemini-3.5-flash-lite"
    assert (
        settings.llm_input_price_micro_usd_per_million_tokens,
        settings.llm_output_price_micro_usd_per_million_tokens,
    ) == (1000, 2000)
    assert (
        settings.llm_budget_ms,
        settings.llm_attempt_timeout_ms,
        settings.llm_max_attempts,
        settings.llm_backoff_base_ms,
        settings.llm_backoff_max_ms,
        settings.llm_max_output_tokens,
        settings.llm_temperature,
    ) == (10_000, 5_000, 2, 250, 2_000, 1_024, 0.1)

    judge_key = LLM_ENVIRONMENT["JUDGE_GEMINI_API_KEY"]
    assert settings.judge_gemini_api_key.get_secret_value() == judge_key
    assert judge_key not in repr(settings)


def test_a_judge_key_equal_to_the_key_of_the_drafts_stops_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("JUDGE_GEMINI_API_KEY", LLM_ENVIRONMENT["GEMINI_API_KEY"])
    events = RecordingEventRecorder()

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(events)

    assert raised.value.setting_names == ("judge_gemini_api_key",)
    (invalid,) = events.of(EventName.SETTINGS_INVALID)
    assert LLM_ENVIRONMENT["GEMINI_API_KEY"] not in str(invalid.attributes)


@pytest.mark.parametrize(
    "name",
    [
        "GEMINI_API_KEY",
        "JUDGE_GEMINI_API_KEY",
        "GEMINI_MODEL",
        "LLM_INPUT_PRICE_MICRO_USD_PER_MILLION_TOKENS",
        "LLM_OUTPUT_PRICE_MICRO_USD_PER_MILLION_TOKENS",
    ],
)
def test_a_missing_llm_setting_without_default_stops_startup(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.delenv(name)

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(RecordingEventRecorder())

    assert raised.value.setting_names == (name.lower(),)


@pytest.mark.parametrize(
    ("name", "value", "invalid_setting"),
    [
        ("GEMINI_API_KEY", "", "gemini_api_key"),
        ("JUDGE_GEMINI_API_KEY", "", "judge_gemini_api_key"),
        ("GEMINI_MODEL", "gpt-4o", "gemini_model"),
        (
            "LLM_INPUT_PRICE_MICRO_USD_PER_MILLION_TOKENS",
            "-1",
            "llm_input_price_micro_usd_per_million_tokens",
        ),
        ("LLM_BUDGET_MS", "10001", "llm_budget_ms"),
        ("LLM_MAX_ATTEMPTS", "4", "llm_max_attempts"),
        ("LLM_MAX_ATTEMPTS", "0", "llm_max_attempts"),
        ("LLM_TEMPERATURE", "2.5", "llm_temperature"),
        ("LLM_ATTEMPT_TIMEOUT_MS", "10000", "llm_attempt_timeout_ms"),
        ("LLM_BACKOFF_BASE_MS", "0", "llm_backoff_base_ms"),
        ("GROUNDING_UNCITED_SEGMENT_MAX_CHARS", "41", "grounding_uncited_segment_max_chars"),
        ("GROUNDING_UNCITED_SEGMENT_MAX_CHARS", "0", "grounding_uncited_segment_max_chars"),
        ("RETRIEVAL_TOP_K_DOCUMENTS", "0", "retrieval_top_k_documents"),
        ("MODEL_CPU_THREADS", "0", "model_cpu_threads"),
        ("JUDGE_DEFERRED_TIMEOUT_MS", "10001", "judge_deferred_timeout_ms"),
        ("JUDGE_DEFERRED_TIMEOUT_MS", "0", "judge_deferred_timeout_ms"),
        ("JUDGE_DEFERRAL_ENABLED", "sometimes", "judge_deferral_enabled"),
    ],
)
def test_an_llm_setting_out_of_its_range_stops_startup(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, invalid_setting: str
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("LLM_BUDGET_MS", "8000")
    monkeypatch.setenv(name, value)

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(RecordingEventRecorder())

    assert raised.value.setting_names == (invalid_setting,)


def test_an_attempt_as_long_as_the_budget_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("LLM_BUDGET_MS", "8000")
    monkeypatch.setenv("LLM_ATTEMPT_TIMEOUT_MS", "8000")

    settings = load_settings(RecordingEventRecorder())

    assert (settings.llm_budget_ms, settings.llm_attempt_timeout_ms) == (8000, 8000)


def test_the_judge_deferral_is_off_by_default_with_a_deferred_timeout_of_8_s(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)

    settings = load_settings(RecordingEventRecorder())

    assert (settings.judge_deferral_enabled, settings.judge_deferred_timeout_ms) == (False, 8_000)


def test_the_judge_deferral_is_turned_on_by_its_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("JUDGE_DEFERRAL_ENABLED", "true")

    settings = load_settings(RecordingEventRecorder())

    assert settings.judge_deferral_enabled


def test_a_deferred_timeout_below_one_judge_attempt_stops_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("JUDGE_ATTEMPT_TIMEOUT_MS", "3000")
    monkeypatch.setenv("JUDGE_DEFERRED_TIMEOUT_MS", "2999")

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(RecordingEventRecorder())

    assert raised.value.setting_names == ("judge_deferred_timeout_ms",)


def test_a_backoff_maximum_below_its_base_stops_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("LLM_BACKOFF_BASE_MS", "500")
    monkeypatch.setenv("LLM_BACKOFF_MAX_MS", "400")

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(RecordingEventRecorder())

    assert raised.value.setting_names == ("llm_backoff_max_ms",)


def test_the_pipeline_settings_have_the_values_of_main(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)

    settings = load_settings(RecordingEventRecorder())

    assert (
        settings.retrieval_top_k_documents,
        settings.retrieval_max_chunks_per_document,
        settings.retrieval_token_budget_tokens,
        settings.grounding_uncited_segment_max_chars,
        settings.model_cpu_threads,
    ) == (3, 2, 1_500, 40, 2)


def _set_prices(monkeypatch: pytest.MonkeyPatch, input_price: str, output_price: str) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("LLM_INPUT_PRICE_MICRO_USD_PER_MILLION_TOKENS", input_price)
    monkeypatch.setenv("LLM_OUTPUT_PRICE_MICRO_USD_PER_MILLION_TOKENS", output_price)


def test_two_prices_that_sum_to_the_cost_cap_of_the_contract_are_valid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_prices(monkeypatch, "9999999", "1")

    settings = load_settings(RecordingEventRecorder())

    assert (
        settings.llm_input_price_micro_usd_per_million_tokens,
        settings.llm_output_price_micro_usd_per_million_tokens,
    ) == (9_999_999, 1)


def test_two_prices_above_the_cost_cap_of_the_contract_stop_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_prices(monkeypatch, "10000000", "1")

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(RecordingEventRecorder())

    assert raised.value.setting_names == ("llm_output_price_micro_usd_per_million_tokens",)


TELEMETRY_ENDPOINT = "https://otlp-gateway.example.test/otlp"
AUTHORIZATION_HEADER = "Basic c3ludGhldGljLWluc3RhbmNlOnN5bnRoZXRpYy10b2tlbg=="


def test_telemetry_is_off_by_default_with_the_timeouts_of_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)

    settings = load_settings(RecordingEventRecorder())

    assert settings.telemetry_exporter is TelemetryExporter.NONE
    assert (settings.otlp_endpoint, settings.otlp_authorization_header) == (None, None)
    assert (settings.otlp_export_timeout_ms, settings.otlp_metric_export_interval_ms) == (
        10_000,
        60_000,
    )


@pytest.mark.parametrize("exporter", ["otlp", "otlp_local"])
def test_an_exporter_without_an_endpoint_stops_startup(
    monkeypatch: pytest.MonkeyPatch, exporter: str
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("TELEMETRY_EXPORTER", exporter)

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(RecordingEventRecorder())

    assert raised.value.setting_names == ("otlp_endpoint",)


@pytest.mark.parametrize(
    "telemetry",
    [
        {"TELEMETRY_EXPORTER": "none"},
        {"TELEMETRY_EXPORTER": "none", "OTLP_ENDPOINT": TELEMETRY_ENDPOINT},
        {"TELEMETRY_EXPORTER": "otlp_local", "OTLP_ENDPOINT": "http://otel-lgtm:4318"},
    ],
)
def test_an_authorization_header_without_otlp_stops_startup_without_its_value(
    monkeypatch: pytest.MonkeyPatch, telemetry: dict[str, str]
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    for name, value in {**telemetry, "OTLP_AUTHORIZATION_HEADER": AUTHORIZATION_HEADER}.items():
        monkeypatch.setenv(name, value)
    events = RecordingEventRecorder()

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(events)

    assert raised.value.setting_names == ("otlp_authorization_header",)
    (invalid,) = events.of(EventName.SETTINGS_INVALID)
    assert invalid.attributes == {"setting_names": "otlp_authorization_header"}
    assert AUTHORIZATION_HEADER not in str(raised.value)


def test_otlp_takes_an_endpoint_and_a_secret_authorization_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("TELEMETRY_EXPORTER", "otlp")
    monkeypatch.setenv("OTLP_ENDPOINT", TELEMETRY_ENDPOINT)
    monkeypatch.setenv("OTLP_AUTHORIZATION_HEADER", AUTHORIZATION_HEADER)

    settings = load_settings(RecordingEventRecorder())

    assert settings.telemetry_exporter is TelemetryExporter.OTLP
    assert settings.otlp_endpoint == TELEMETRY_ENDPOINT
    assert settings.otlp_authorization_header is not None
    assert settings.otlp_authorization_header.get_secret_value() == AUTHORIZATION_HEADER
    assert AUTHORIZATION_HEADER not in repr(settings)


@pytest.mark.parametrize(
    "header",
    [
        " ",
        "Basic",
        f" {AUTHORIZATION_HEADER}",
        f"{AUTHORIZATION_HEADER} ",
        "Basic  c3ludGhldGlj",
        "Basic\tc3ludGhldGlj",
        f"{AUTHORIZATION_HEADER}\r\nX-Other: value",
        f"{AUTHORIZATION_HEADER}\nX-Other: value",
        "Basic c3ynthëtic",
        "Basic%20c3ludGhldGlj",
    ],
)
def test_an_authorization_header_that_is_not_a_scheme_and_credentials_stops_startup(
    monkeypatch: pytest.MonkeyPatch, header: str
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("TELEMETRY_EXPORTER", "otlp")
    monkeypatch.setenv("OTLP_ENDPOINT", TELEMETRY_ENDPOINT)
    monkeypatch.setenv("OTLP_AUTHORIZATION_HEADER", header)
    events = RecordingEventRecorder()

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(events)

    assert raised.value.setting_names == ("otlp_authorization_header",)
    (invalid,) = events.of(EventName.SETTINGS_INVALID)
    assert invalid.attributes == {"setting_names": "otlp_authorization_header"}
    assert "c3ludGhldGlj" not in str(raised.value)


@pytest.mark.parametrize(
    ("name", "value", "invalid_setting"),
    [
        ("TELEMETRY_EXPORTER", "otlp_http", "telemetry_exporter"),
        ("TELEMETRY_EXPORTER", "OTLP_LOCAL", "telemetry_exporter"),
        ("OTLP_ENDPOINT", "", "otlp_endpoint"),
        ("OTLP_AUTHORIZATION_HEADER", "", "otlp_authorization_header"),
        ("OTLP_EXPORT_TIMEOUT_MS", "0", "otlp_export_timeout_ms"),
        ("OTLP_METRIC_EXPORT_INTERVAL_MS", "0", "otlp_metric_export_interval_ms"),
    ],
)
def test_a_telemetry_setting_out_of_its_range_stops_startup(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, invalid_setting: str
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv(name, value)

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(RecordingEventRecorder())

    assert raised.value.setting_names == (invalid_setting,)


def test_an_opentelemetry_variable_stops_startup_with_its_name_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("OTEL_SERVICE_NAME", "other-service")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", f"authorization={AUTHORIZATION_HEADER}")
    monkeypatch.setenv("OTEL_SEMCONV_STABILITY_OPT_IN", "http")
    events = RecordingEventRecorder()

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(events)

    names = ("OTEL_EXPORTER_OTLP_HEADERS", "OTEL_SERVICE_NAME")
    assert raised.value.setting_names == names
    assert events.names() == (EventName.SETTINGS_INVALID,)
    (invalid,) = events.of(EventName.SETTINGS_INVALID)
    assert invalid.attributes == {"setting_names": ",".join(names)}
    assert "other-service" not in str(raised.value)
    assert AUTHORIZATION_HEADER not in str(raised.value)


def test_an_opentelemetry_variable_stops_startup_before_the_other_settings_are_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(SERVICE_TOKEN_VARIABLE, raising=False)
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "console")

    with pytest.raises(SettingsInvalidError) as raised:
        load_settings(RecordingEventRecorder())

    assert raised.value.setting_names == ("OTEL_TRACES_EXPORTER",)


def test_the_semantic_conventions_variable_of_the_telemetry_setup_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_VARIABLE, SERVICE_TOKEN)
    monkeypatch.setenv("OTEL_SEMCONV_STABILITY_OPT_IN", "http")
    monkeypatch.setenv("MY_OTEL_SETTING", "value")
    events = RecordingEventRecorder()

    load_settings(events)

    assert events.names() == (EventName.SETTINGS_LOADED,)
