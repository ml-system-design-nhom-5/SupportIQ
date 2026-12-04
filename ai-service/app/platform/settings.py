"""The settings of ai-service: one typed class, validated at startup (ARCH-33 to ARCH-37, PY-43).

Only the composition root creates `Settings` and passes plain values on, so no other code
reads the environment. Every setting is listed with a comment in `ai-service/.env.example`.
"""

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, LiteralString, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_core import PydanticCustomError
from pydantic_settings import BaseSettings, SettingsConfigDict

# The budget of the whole LLM step, retries included, is at most 10 seconds (NFR-07, ERR-10).
_MAX_LLM_BUDGET_MS = 10_000
# One attempt and up to two retries (requirements, Interpretations, row 1).
_MAX_LLM_ATTEMPTS = 3
# The range of the temperature that the Gemini API accepts.
_MAX_TEMPERATURE = 2.0
# The cap of the cost of one LLM call in the contract (`LlmUsage`), in micro-dollars. With token
# counts of at most 1 000 000 each, prices that sum to at most this cap keep every cost in it.
_MAX_COST_MICRO_USD = 10_000_000
# The longest segment without a citation of `main`. A setting may only tighten the grounding
# check, never loosen it (ARCH-37, guardrail 5).
_MAX_UNCITED_SEGMENT_CHARS = 40
# An authorization header as backend checks it: a scheme and its credentials, visible ASCII
# words with one space between them, such as `Basic <base64>`. A line break would split the
# header, and a single word, such as `Basic%20<base64>` copied from a URL-encoded variable,
# would fail every export.
_HEADER_VALUE_PATTERN = re.compile(r"^[!-~]+( [!-~]+)+$")


class TelemetryExporter(StrEnum):
    """Where spans, metrics, and logs go, with the values of backend (ADR-0039, Signals, 3).

    `none` keeps them in the process. `otlp` exports them to an `https` endpoint whose host is
    on the telemetry list of the egress allow-list. `otlp_local` exports them over plain HTTP to
    `otel-lgtm` or a loopback address, and only the local run sets it (ADR-0039, Destination
    and egress, statement 4).
    """

    NONE = "none"
    OTLP = "otlp"
    OTLP_LOCAL = "otlp_local"


class Settings(BaseSettings):
    """Every setting of ai-service, read from environment variables of the same name."""

    model_config = SettingsConfigDict(case_sensitive=False, extra="forbid", frozen=True)

    # The token that `backend` sends as `Authorization: Bearer <token>`, the same value as its
    # `ai_service_token` setting. Secret (SEC-10): it lives only in the secret settings of both
    # components and never appears in a log or an error body (SEC-09).
    service_token: Annotated[SecretStr, Field(min_length=1)]

    # The release manifest that the replica serves; its assets are in the same folder. Required:
    # ai-service has no fallback model, so it checks the manifest and every file it names at
    # startup and stops when one is missing or does not match (DATA-56, ERR-17). On Modal, the
    # manifest and its assets are in the folder that `modal deploy` adds to the image
    # (ADR-0018, Deploy).
    release_manifest_path: Path

    # The Gemini API key, used for nothing else (SEC-08, SEC-13). Secret (SEC-10): on Modal it
    # is a Modal Secret (ADR-0018, Secrets), and it goes only in the header of an LLM call.
    gemini_api_key: Annotated[SecretStr, Field(min_length=1)]
    # The Gemini API key of the runtime judge, other than `gemini_api_key`, so that the judge
    # does not use the rate limit of the drafts. The provider counts its limits per project, so
    # it belongs to another project. Required, without a fallback: an equal value stops startup.
    # Secret (SEC-10), used for nothing else (SEC-08, SEC-13).
    judge_gemini_api_key: Annotated[SecretStr, Field(min_length=1)]
    # The Gemini model that drafts, such as `gemini-3.5-flash-lite`, the model of `main`. The
    # choice of the provider and the model waits for its own ADR (ADR-0021, Python and
    # dependencies, statement 4).
    gemini_model: Annotated[str, Field(pattern=r"^gemini-[a-z0-9._-]+$")]
    # The prices of the tokens of `gemini_model`, in millionths of a US dollar for one million
    # tokens, from the price list of the provider. They have no default, because a price in code
    # would be a number that nobody checked. Every result reports its cost (contract `LlmUsage`).
    llm_input_price_micro_usd_per_million_tokens: Annotated[int, Field(ge=0)]
    llm_output_price_micro_usd_per_million_tokens: Annotated[int, Field(ge=0)]
    # The budget of the whole LLM step, retries and waits included (NFR-07, ERR-10).
    llm_budget_ms: Annotated[int, Field(ge=1, le=_MAX_LLM_BUDGET_MS)] = _MAX_LLM_BUDGET_MS
    # The timeout of one attempt, within the budget (ERR-09); the value of `main`.
    llm_attempt_timeout_ms: Annotated[int, Field(ge=1, le=_MAX_LLM_BUDGET_MS)] = 5_000
    # The attempts of one LLM step, the first one included (ERR-13); the value of `main`.
    llm_max_attempts: Annotated[int, Field(ge=1, le=_MAX_LLM_ATTEMPTS)] = 2
    # The backoff before the second attempt, doubled after, and its maximum (ERR-13); the
    # values of `main`. Each wait is a random part of it (full jitter).
    llm_backoff_base_ms: Annotated[int, Field(ge=1)] = 250
    llm_backoff_max_ms: Annotated[int, Field(ge=0)] = 2_000
    # The maximum number of output tokens of a draft; the value of `main`.
    llm_max_output_tokens: Annotated[int, Field(ge=1)] = 1_024
    # The temperature of a draft, which only Gemini 2.5 models take; the value of `main`.
    llm_temperature: Annotated[float, Field(ge=0, le=_MAX_TEMPERATURE)] = 0.1
    # Runtime LLM-as-a-Judge settings within the shared NFR-07 budget.
    judge_attempt_timeout_ms: Annotated[int, Field(ge=1, le=_MAX_LLM_BUDGET_MS)] = 2_500
    judge_min_regen_remaining_ms: Annotated[int, Field(ge=1, le=_MAX_LLM_BUDGET_MS)] = 4_000
    judge_critical_score_min: Annotated[float, Field(ge=0.0, le=1.0)] = 0.7
    judge_max_output_tokens: Annotated[int, Field(ge=1)] = 256
    # Whether `createDraft` returns the first draft with a pending judgment, instead of no
    # draft, when the judge cannot start or fails technically within the budget (ADR-0043).
    # Off by default, so the judge fails closed as before; turning it off is the rollback.
    judge_deferral_enabled: bool = False
    # The timeout of the one judge call of `createDraftJudgment` (ADR-0043). At most the budget
    # of NFR-07, and at least `judge_attempt_timeout_ms`, so a deferred judge never gets less
    # time than the judge that it replaces. The default leaves `backend`, which waits 10 000 ms
    # for the operation, the time of the retrieval that comes first.
    judge_deferred_timeout_ms: Annotated[int, Field(ge=1, le=_MAX_LLM_BUDGET_MS)] = 8_000
    # The number of top documents of an analysis, after validity and reranking (ADR-0005,
    # statement 2); the value of `main`.
    retrieval_top_k_documents: Annotated[int, Field(ge=1)] = 3
    # The passages kept for each document version that a search finds; the value of `main`.
    retrieval_max_chunks_per_document: Annotated[int, Field(ge=1)] = 2
    # The tokens of KB passages that one prompt may hold; the first passage always goes. The
    # value of `main`.
    retrieval_token_budget_tokens: Annotated[int, Field(ge=1)] = 1_500
    # The longest segment of a draft without a citation, such as a greeting; the value of
    # `main`, and its upper bound (FR-03).
    grounding_uncited_segment_max_chars: Annotated[
        int, Field(ge=1, le=_MAX_UNCITED_SEGMENT_CHARS)
    ] = _MAX_UNCITED_SEGMENT_CHARS
    # The CPU threads of the intent model and the encoder; the value of `main` for its replica
    # of 2 GiB (ADR-0018, Platform).
    model_cpu_threads: Annotated[int, Field(ge=1)] = 2
    # The telemetry settings of backend, with the same names and meanings (telemetry export and
    # dashboards design, Phase B, statement 4). `none`, the default, sends nothing (ARCH-37).
    telemetry_exporter: TelemetryExporter = TelemetryExporter.NONE
    # The OTLP base URL, without the path of a signal: each exporter adds its own, such as
    # `/v1/traces`. Required unless `telemetry_exporter` is `none`. At startup the egress module
    # checks that it is a destination of its exporter (ADR-0039, Destination and egress, 5).
    otlp_endpoint: Annotated[str, Field(min_length=1)] | None = None
    # The `Authorization` header of every export. Secret (SEC-10): on Modal it is a Modal Secret
    # (ADR-0039, Secrets). Only `otlp` takes it, so it never travels over plain HTTP (SEC-28).
    otlp_authorization_header: Annotated[SecretStr, Field(min_length=1)] | None = None
    # The longest wait of one export of one signal (ERR-09), and the one deadline of the three
    # flushes at shutdown (telemetry export and dashboards design, Shutdown); backend's default.
    otlp_export_timeout_ms: Annotated[int, Field(ge=1)] = 10_000
    # One data point per series per minute (telemetry export and dashboards design, Settings).
    otlp_metric_export_interval_ms: Annotated[int, Field(ge=1)] = 60_000

    @field_validator("otlp_authorization_header")
    @classmethod
    def _require_header_value(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not _HEADER_VALUE_PATTERN.fullmatch(value.get_secret_value()):
            raise _HEADER_VALUE_RULE.error()
        return value

    @model_validator(mode="after")
    def _telemetry_values_fit_together(self) -> Self:
        exporter = self.telemetry_exporter
        if exporter is not TelemetryExporter.NONE and self.otlp_endpoint is None:
            raise _OTLP_ENDPOINT_RULE.error()
        if self.otlp_authorization_header is not None and exporter is not TelemetryExporter.OTLP:
            raise _OTLP_AUTHORIZATION_RULE.error()
        return self

    @model_validator(mode="after")
    def _judge_has_a_key_of_its_own(self) -> Self:
        if self.judge_gemini_api_key.get_secret_value() == self.gemini_api_key.get_secret_value():
            raise _JUDGE_KEY_RULE.error()
        return self

    @model_validator(mode="after")
    def _llm_values_fit_together(self) -> Self:
        if self.llm_attempt_timeout_ms > self.llm_budget_ms:
            raise _ATTEMPT_TIMEOUT_RULE.error()
        if self.judge_attempt_timeout_ms > self.llm_budget_ms:
            raise _JUDGE_TIMEOUT_RULE.error()
        if self.judge_min_regen_remaining_ms > self.llm_budget_ms:
            raise _JUDGE_REGEN_RULE.error()
        if self.judge_deferred_timeout_ms < self.judge_attempt_timeout_ms:
            raise _JUDGE_DEFERRED_TIMEOUT_RULE.error()
        if self.llm_backoff_max_ms < self.llm_backoff_base_ms:
            raise _BACKOFF_MAXIMUM_RULE.error()
        prices = (
            self.llm_input_price_micro_usd_per_million_tokens
            + self.llm_output_price_micro_usd_per_million_tokens
        )
        if prices > _MAX_COST_MICRO_USD:
            raise _PRICE_CAP_RULE.error()
        return self


@dataclass(frozen=True, slots=True)
class _SettingRule:
    # A rule across settings names its setting in the context, because its error has no field.
    error_type: LiteralString
    message: LiteralString
    setting_name: str

    def error(self) -> PydanticCustomError:
        return PydanticCustomError(self.error_type, self.message, {"setting": self.setting_name})


_ATTEMPT_TIMEOUT_RULE = _SettingRule(
    "attempt_timeout_above_budget",
    "One attempt must fit in the budget of the LLM step",
    "llm_attempt_timeout_ms",
)
_PRICE_CAP_RULE = _SettingRule(
    "prices_above_cost_cap",
    "The two token prices must sum to at most the cost cap of the contract",
    "llm_output_price_micro_usd_per_million_tokens",
)
_BACKOFF_MAXIMUM_RULE = _SettingRule(
    "backoff_maximum_below_base",
    "The longest backoff must not be shorter than the first one",
    "llm_backoff_max_ms",
)
_JUDGE_TIMEOUT_RULE = _SettingRule(
    "judge_timeout_above_budget",
    "Judge attempt timeout must fit in the budget of the LLM step",
    "judge_attempt_timeout_ms",
)
_JUDGE_REGEN_RULE = _SettingRule(
    "judge_regen_above_budget",
    "Judge minimum regeneration threshold must fit in the budget of the LLM step",
    "judge_min_regen_remaining_ms",
)
_JUDGE_DEFERRED_TIMEOUT_RULE = _SettingRule(
    "judge_deferred_timeout_below_attempt",
    "The timeout of a deferred judgment must not be shorter than one judge attempt",
    "judge_deferred_timeout_ms",
)
_JUDGE_KEY_RULE = _SettingRule(
    "judge_key_not_its_own",
    "The judge must have a Gemini API key of its own, other than gemini_api_key",
    "judge_gemini_api_key",
)
_OTLP_ENDPOINT_RULE = _SettingRule(
    "setting_required", "Required unless telemetry_exporter is none", "otlp_endpoint"
)
_HEADER_VALUE_RULE = _SettingRule(
    "header_value_format",
    "The value must be a scheme and credentials: visible ASCII words separated by single spaces",
    "otlp_authorization_header",
)
_OTLP_AUTHORIZATION_RULE = _SettingRule(
    "authorization_without_otlp",
    "Allowed only when telemetry_exporter is otlp",
    "otlp_authorization_header",
)
