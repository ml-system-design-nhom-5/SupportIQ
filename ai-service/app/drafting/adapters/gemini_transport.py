"""Shared Gemini `generateContent` HTTP transport, error mapping, and usage parsing."""

import math
import re
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from enum import StrEnum
from typing import Annotated, Any, cast

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, StrictStr, ValidationError

from app.drafting.domain import LlmFailure, TokenUsage
from app.platform import Clock
from app.platform.egress import EgressRefusedError

_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_KEY_HEADER = "x-goog-api-key"
_FINISHED = "STOP"
_OK = 200
_RATE_LIMITED = 429
_RETRYABLE_STATUSES = frozenset({502, 503, 504})
_MAX_RETRY_AFTER_SECONDS = 86_400.0
_RETRY_INFO_TYPE = "type.googleapis.com/google.rpc.RetryInfo"
_QUOTA_FAILURE_TYPE = "type.googleapis.com/google.rpc.QuotaFailure"
_HARD_QUOTA = re.compile(
    r"PerDay|per_day|Daily|RequestsPerDay|TokensPerDay|Billing|limit:\s*0\b"
    r"|\b(daily quota|per day|requests per day|tokens per day|billing)\b",
    re.IGNORECASE,
)
_TEMPERATURE_MODEL_PREFIX = "gemini-2.5-"
_MINIMAL_THINKING_MODEL_PREFIX = "gemini-3"


class GeminiFailure(StrEnum):
    """Why one Gemini call gave no reply."""

    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"
    RATE_LIMITED = "rate_limited"
    REJECTED = "rejected"
    EGRESS_REFUSED = "egress_refused"
    INVALID_OUTPUT = "invalid_output"

    @property
    def retryable(self) -> bool:
        """Whether ERR-12 allows another attempt: timeouts, connection errors, rate limits."""
        return self in {
            GeminiFailure.TIMEOUT,
            GeminiFailure.UNAVAILABLE,
            GeminiFailure.RATE_LIMITED,
        }

    @property
    def llm_failure(self) -> LlmFailure:
        """The reason code of the contract that the failure leads to (ESC-05)."""
        if self is GeminiFailure.INVALID_OUTPUT:
            return LlmFailure.INVALID_OUTPUT
        return LlmFailure.UNAVAILABLE


class GeminiCallError(Exception):
    """One Gemini call gave no reply. It never holds a request, a response, or the key."""

    def __init__(
        self,
        failure: GeminiFailure,
        *,
        usage: TokenUsage | None = None,
        retry_after_seconds: float | None = None,
        retry_forbidden: bool = False,
    ) -> None:
        """Build the error without storing request or response payloads."""
        super().__init__(failure.value)
        self.failure = failure
        self.usage = usage
        self.retry_after_seconds = retry_after_seconds
        self.retry_forbidden = retry_forbidden


@dataclass(frozen=True, slots=True)
class GeminiOptions:
    """How a Gemini client calls the model (settings: `gemini_model`, `llm_*`)."""

    model: str
    api_key: SecretStr
    max_output_tokens: int
    temperature: float


class _ProviderPart(BaseModel):
    model_config = ConfigDict(extra="ignore")

    text: StrictStr = ""
    thought: StrictBool = False


class _ProviderContent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    parts: list[_ProviderPart]


class _ProviderCandidate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    content: _ProviderContent | None = None
    finish_reason: StrictStr | None = Field(default=None, alias="finishReason")


class _ProviderUsage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    prompt_token_count: Annotated[int, Field(ge=0, strict=True)] = Field(alias="promptTokenCount")
    candidates_token_count: Annotated[int, Field(ge=0, strict=True)] = Field(
        default=0, alias="candidatesTokenCount"
    )
    thoughts_token_count: Annotated[int, Field(ge=0, strict=True)] = Field(
        default=0, alias="thoughtsTokenCount"
    )


class _ProviderFeedback(BaseModel):
    model_config = ConfigDict(extra="ignore")

    block_reason: StrictStr | None = Field(default=None, alias="blockReason")


class _ProviderResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    candidates: list[_ProviderCandidate] = Field(default_factory=list[_ProviderCandidate])
    usage_metadata: _ProviderUsage = Field(alias="usageMetadata")
    prompt_feedback: _ProviderFeedback | None = Field(default=None, alias="promptFeedback")


class _ProviderErrorObject(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message: StrictStr = ""
    details: list[dict[str, Any]] = Field(default_factory=list[dict[str, Any]])


class _ProviderError(BaseModel):
    model_config = ConfigDict(extra="ignore")

    error: _ProviderErrorObject | None = None


def generation_config(
    options: GeminiOptions, response_schema: dict[str, object]
) -> dict[str, object]:
    """Build Gemini `generationConfig` for structured JSON output (SEC-25)."""
    config: dict[str, object] = {
        "maxOutputTokens": options.max_output_tokens,
        "responseMimeType": "application/json",
        "responseSchema": response_schema,
    }
    if options.model.startswith(_TEMPERATURE_MODEL_PREFIX):
        config["temperature"] = options.temperature
        config["thinkingConfig"] = {"thinkingBudget": 0}
    elif options.model.startswith(_MINIMAL_THINKING_MODEL_PREFIX):
        config["thinkingConfig"] = {"thinkingLevel": "minimal"}
    else:
        config["thinkingConfig"] = {"thinkingLevel": "low"}
    return config


def post_generate_content(
    http_client: httpx.Client,
    options: GeminiOptions,
    clock: Clock,
    payload: dict[str, object],
    timeout_seconds: float,
) -> tuple[str, TokenUsage]:
    """Send one `generateContent` request and extract JSON text + `TokenUsage`."""
    try:
        response = http_client.post(
            _ENDPOINT.format(model=options.model),
            headers={_KEY_HEADER: options.api_key.get_secret_value()},
            json=payload,
            timeout=httpx.Timeout(timeout_seconds),
        )
    except EgressRefusedError as error:
        raise GeminiCallError(GeminiFailure.EGRESS_REFUSED) from error
    except httpx.TimeoutException as error:
        raise GeminiCallError(GeminiFailure.TIMEOUT) from error
    except httpx.HTTPError as error:
        raise GeminiCallError(GeminiFailure.UNAVAILABLE) from error
    if response.status_code != _OK:
        raise _status_error(response, clock)
    return _extract_text_and_usage(response.content)


def _extract_text_and_usage(content: bytes) -> tuple[str, TokenUsage]:
    try:
        response = _ProviderResponse.model_validate_json(content)
    except ValidationError as error:
        raise GeminiCallError(GeminiFailure.INVALID_OUTPUT) from error
    provider_usage = response.usage_metadata
    usage = TokenUsage(
        input_token_count=provider_usage.prompt_token_count,
        output_token_count=(
            provider_usage.candidates_token_count + provider_usage.thoughts_token_count
        ),
    )
    blocked = response.prompt_feedback is not None and response.prompt_feedback.block_reason
    candidate = response.candidates[0] if response.candidates else None
    if (
        blocked
        or candidate is None
        or candidate.finish_reason != _FINISHED
        or not candidate.content
    ):
        raise GeminiCallError(GeminiFailure.INVALID_OUTPUT, usage=usage)
    text = "".join(part.text for part in candidate.content.parts if not part.thought)
    return text, usage


def _status_error(response: httpx.Response, clock: Clock) -> GeminiCallError:
    status = response.status_code
    if status != _RATE_LIMITED and status not in _RETRYABLE_STATUSES:
        return GeminiCallError(GeminiFailure.REJECTED)
    failure = GeminiFailure.RATE_LIMITED if status == _RATE_LIMITED else GeminiFailure.UNAVAILABLE
    error = _provider_error(response.content)
    if status == _RATE_LIMITED and _is_hard_quota(error):
        return GeminiCallError(failure, retry_forbidden=True)
    header = response.headers.get("retry-after")
    delay = _header_delay(header, clock) if header is not None else _retry_info_delay(error)
    return GeminiCallError(
        failure,
        retry_after_seconds=delay,
        retry_forbidden=header is not None and delay is None,
    )


def _header_delay(header: str, clock: Clock) -> float | None:
    text = header.strip()
    try:
        return _valid_delay(float(text))
    except ValueError:
        pass
    try:
        moment = parsedate_to_datetime(text)
    except TypeError, ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return _valid_delay((moment - clock.now()).total_seconds())


def _provider_error(content: bytes) -> _ProviderErrorObject | None:
    try:
        return _ProviderError.model_validate_json(content).error
    except ValidationError:
        return None


def _is_hard_quota(error: _ProviderErrorObject | None) -> bool:
    if error is None:
        return False
    texts = [error.message]
    for detail in error.details:
        if detail.get("@type") == _QUOTA_FAILURE_TYPE:
            violations: object = detail.get("violations")
            if isinstance(violations, list):
                texts.extend(str(violation) for violation in cast("list[object]", violations))
    return any(_HARD_QUOTA.search(text) for text in texts)


def _retry_info_delay(error: _ProviderErrorObject | None) -> float | None:
    details = error.details if error is not None else []
    delays: list[object] = [
        detail.get("retryDelay") for detail in details if detail.get("@type") == _RETRY_INFO_TYPE
    ]
    delay = delays[0] if delays else None
    if not isinstance(delay, str) or not delay.endswith("s"):
        return None
    try:
        return _valid_delay(float(delay.removesuffix("s")))
    except ValueError:
        return None


def _valid_delay(seconds: float) -> float | None:
    if not math.isfinite(seconds) or not 0 <= seconds <= _MAX_RETRY_AFTER_SECONDS:
        return None
    return seconds
