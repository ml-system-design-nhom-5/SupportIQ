"""Loading the settings at startup, and stopping with the names of invalid ones (ARCH-34).

OpenTelemetry Python reads its own `OTEL_*` variables, which could change the resource, the
destination, or what is exported without a review. The telemetry setup gives every part of the
SDK its values in code instead, so startup also stops when such a variable is set, and names it
as an invalid setting (ADR-0039, Instrumentation and dependencies, statement 3). The one
exception is the variable that the telemetry setup sets itself.
"""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import ClassVar

from pydantic import ValidationError

from app.platform import AiServiceError, ErrorCode, EventName, EventRecorder
from app.platform.adapters.telemetry import SEMCONV_STABILITY_VARIABLE
from app.platform.settings import Settings

OPENTELEMETRY_VARIABLE_PREFIX = "OTEL_"
_SETTING_CONTEXT_KEY = "setting"


class SettingsInvalidError(AiServiceError):
    """Startup stopped because settings are missing or invalid; the log names them."""

    code: ClassVar[ErrorCode] = ErrorCode.INTERNAL_ERROR

    def __init__(self, setting_names: tuple[str, ...]) -> None:
        """Keep the names of the settings, never their values.

        Args:
            setting_names: The names of the missing or invalid settings.
        """
        super().__init__("Settings are missing or invalid: " + ", ".join(setting_names))
        self.setting_names = setting_names


def load_settings(events: EventRecorder, release_manifest_path: Path | None = None) -> Settings:
    """Read and validate every setting from the environment.

    Args:
        events: Where `settings.loaded` or `settings.invalid` is recorded.
        release_manifest_path: The release manifest, in place of `RELEASE_MANIFEST_PATH`. Only
            the offline evaluation gate passes one: the candidate that it runs.

    Returns:
        The validated settings.

    Raises:
        SettingsInvalidError: A setting is missing or invalid, or an `OTEL_*` variable is set.
            The event names every such setting or variable and never a value, because values
            can be secrets (PY-44).
    """
    variables = opentelemetry_variables(os.environ)
    if variables:
        raise _invalid(events, variables)
    given = (
        {} if release_manifest_path is None else {"release_manifest_path": release_manifest_path}
    )
    try:
        # A settings class reads its values from the environment during validation; a value
        # given here takes the place of its environment variable.
        settings = Settings.model_validate(given)
    except ValidationError as error:
        raise _invalid(events, invalid_setting_names(error)) from error
    events.record(EventName.SETTINGS_LOADED)
    return settings


def opentelemetry_variables(environment: Mapping[str, str]) -> tuple[str, ...]:
    """Return the names of the `OTEL_*` variables that the environment sets, sorted.

    Args:
        environment: The environment of the process.

    Returns:
        The names of the variables that start with `OTEL_`, except the one that the telemetry
        setup sets itself.
    """
    return tuple(
        sorted(
            name
            for name in environment
            if name.startswith(OPENTELEMETRY_VARIABLE_PREFIX) and name != SEMCONV_STABILITY_VARIABLE
        )
    )


def invalid_setting_names(error: ValidationError) -> tuple[str, ...]:
    """Return the names of the settings that failed validation, without repeats.

    Args:
        error: The validation error of `Settings`.

    Returns:
        The setting names. Errors of a check across settings name the setting in their
        context.
    """
    names: list[str] = []
    for detail in error.errors(include_input=False, include_url=False):
        location = detail["loc"]
        context = detail.get("ctx", {})
        if location:
            names.append(str(location[0]))
        elif _SETTING_CONTEXT_KEY in context:
            names.append(str(context[_SETTING_CONTEXT_KEY]))
    return tuple(dict.fromkeys(names))


def _invalid(events: EventRecorder, setting_names: tuple[str, ...]) -> SettingsInvalidError:
    events.record(EventName.SETTINGS_INVALID, setting_names=",".join(setting_names))
    return SettingsInvalidError(setting_names)
