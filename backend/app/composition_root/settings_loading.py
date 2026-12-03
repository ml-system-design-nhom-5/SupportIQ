"""Loading the settings at startup, and stopping with the names of invalid ones (ARCH-34)."""

import os
from collections.abc import Mapping
from typing import ClassVar

from pydantic import ValidationError

from app.platform import BackendError, ErrorCode, EventName, EventRecorder
from app.platform.adapters.telemetry import SEMCONV_STABILITY_VARIABLE
from app.platform.settings import Settings

_SETTING_CONTEXT_KEY = "setting"
# The SDK reads no `OTEL_*` variable (ADR-0039, Instrumentation and dependencies, statement 3),
# but OpenTelemetry Python still reads some that no argument turns off, such as the extra
# headers, the certificates, and the credential provider of the OTLP exporters. Such a variable
# could send a header in plain text to `otel-lgtm`, so startup stops when one is set. The one
# exception is the variable that the instrumentation of `backend` sets itself.
_OPEN_TELEMETRY_PREFIX = "OTEL_"
_ALLOWED_OPEN_TELEMETRY_VARIABLES = frozenset({SEMCONV_STABILITY_VARIABLE})


class SettingsInvalidError(BackendError):
    """Startup stopped because settings are missing or invalid; the log names them."""

    code: ClassVar[ErrorCode] = ErrorCode.INTERNAL_ERROR

    def __init__(self, setting_names: tuple[str, ...]) -> None:
        """Keep the names of the settings, never their values.

        Args:
            setting_names: The names of the missing or invalid settings.
        """
        super().__init__("Settings are missing or invalid: " + ", ".join(setting_names))
        self.setting_names = setting_names


class SettingRequiredError(BackendError):
    """A command needs a setting that is optional for the `backend` replicas."""

    code: ClassVar[ErrorCode] = ErrorCode.INTERNAL_ERROR

    def __init__(self, setting_name: str) -> None:
        super().__init__(f"The setting {setting_name} is required by this command")
        self.setting_name = setting_name


def load_settings(events: EventRecorder) -> Settings:
    """Read and validate every setting from the environment.

    Args:
        events: Where `settings.loaded` or `settings.invalid` is recorded.

    Raises:
        SettingsInvalidError: A setting is missing or invalid, or an `OTEL_*` variable is set.
            The event names every such setting and variable and never a value, because values
            can be secrets (PY-44).
    """
    refused_variables = refused_open_telemetry_variables(os.environ)
    try:
        # A settings class reads its values from the environment during validation; the empty
        # mapping adds none of its own.
        settings = Settings.model_validate({})
    except ValidationError as error:
        names = invalid_setting_names(error) + refused_variables
        events.record(EventName.SETTINGS_INVALID, setting_names=",".join(names))
        raise SettingsInvalidError(names) from error
    if refused_variables:
        events.record(EventName.SETTINGS_INVALID, setting_names=",".join(refused_variables))
        raise SettingsInvalidError(refused_variables)
    events.record(EventName.SETTINGS_LOADED)
    return settings


def refused_open_telemetry_variables(environment: Mapping[str, str]) -> tuple[str, ...]:
    """Return the names of the `OTEL_*` variables that `backend` refuses, in sorted order.

    Args:
        environment: The variables of the process.

    Returns:
        Every name that starts with `OTEL_`, except the variable that the instrumentation of
        `backend` sets itself. Never a value.
    """
    return tuple(
        sorted(
            name
            for name in environment
            if name.startswith(_OPEN_TELEMETRY_PREFIX)
            and name not in _ALLOWED_OPEN_TELEMETRY_VARIABLES
        )
    )


def require_setting[ValueT](value: ValueT | None, setting_name: str) -> ValueT:
    """Return a setting that one command needs, or stop.

    Args:
        value: The value of the setting.
        setting_name: The name of the setting, for the error.

    Raises:
        SettingRequiredError: The setting is absent.
    """
    if value is None:
        raise SettingRequiredError(setting_name)
    return value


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
