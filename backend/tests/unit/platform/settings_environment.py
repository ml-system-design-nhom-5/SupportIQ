"""Inputs of the settings tests: the required values and an environment of only chosen variables."""

import os

import pytest
from pydantic import ValidationError

from app.composition_root.settings_loading import invalid_setting_names
from app.platform.settings import Settings
from tests.unit.platform.settings_builders import (
    TEST_AI_SERVICE_TOKEN,
    TEST_AI_SERVICE_URL,
    TEST_APP_URL,
    TEST_BUILD_VERSION,
    TEST_ORIGIN,
    SettingsWithoutEnvironment,
)

REQUIRED_VALUES: dict[str, object] = {
    "database_url_app": TEST_APP_URL,
    "allowed_origins": (TEST_ORIGIN,),
    "ai_service_base_url": TEST_AI_SERVICE_URL,
    "ai_service_token": TEST_AI_SERVICE_TOKEN,
    "backend_build_version": TEST_BUILD_VERSION,
}
HTTPS_OTLP_ENDPOINT = "https://otlp.test/otlp"
ENVIRONMENT = {
    "DATABASE_URL_APP": TEST_APP_URL,
    "AI_SERVICE_BASE_URL": TEST_AI_SERVICE_URL,
    "AI_SERVICE_TOKEN": TEST_AI_SERVICE_TOKEN,
    "BACKEND_BUILD_VERSION": TEST_BUILD_VERSION,
    "ALLOWED_ORIGINS": f'["{TEST_ORIGIN}"]',
}


def use_only_this_environment(monkeypatch: pytest.MonkeyPatch, values: dict[str, str]) -> None:
    """Leave only the given variables of the settings and no `OTEL_*` variable in the environment.

    Args:
        monkeypatch: The fixture that restores the environment after the test.
        values: The variables to set.
    """
    # The settings read every variable of their names, so a value of the shell, such as a
    # DATABASE_URL_OWNER of another database, must not reach the test (TEST-14). Loading also
    # refuses every OTEL_* variable, which a shell or an earlier test may have set.
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    for name in [name for name in os.environ if name.startswith("OTEL_")]:
        monkeypatch.delenv(name)
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def names_of_invalid_settings(**values: object) -> tuple[str, ...]:
    """Validate the given values and return the names of the settings that validation refuses.

    Args:
        **values: The values to validate, without the environment.

    Returns:
        The names of the refused settings.
    """
    with pytest.raises(ValidationError) as caught:
        SettingsWithoutEnvironment.model_validate(values)
    return invalid_setting_names(caught.value)
