"""Read the assets of a verified release and wire the pipeline that serves it (DATA-56, ARCH-21).

Every asset is read strictly, and a file that breaks its format stops startup (ERR-17). Reading
comes first and wiring second, so a release that fails creates nothing. The two
models load through a loader that the command passes in, because loading them needs torch,
which only the `torch` dependency group installs on Linux (ADR-0021, Python and dependencies,
statement 2).

A release is wired with its own ports, and with the Gemini client for the LLM step. A candidate
under the offline evaluation gate is wired with the ports that the gate passes in instead: the
gate wraps the intent model and the search of the candidate, and replaces the LLM step, so the
gate never calls a provider. The fakes of the gate live in the release command in `eval/`;
`ai-service` holds none (ADR-0021, Release and the offline evaluation gate, decision driver 1).
"""

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.drafting import DraftJudge, DraftWriter, TokenPrices
from app.drafting.adapters.budgeted_draft_client import (
    BudgetedDraftWriter,
    RetryPolicy,
)
from app.drafting.adapters.budgeted_draft_judge import BudgetedDraftJudge
from app.drafting.adapters.gemini import GeminiClient, GeminiOptions
from app.drafting.adapters.gemini_judge import GeminiJudgeClient
from app.drafting.adapters.prompt_files import (
    DraftingPrompts,
    read_drafting_prompts,
)
from app.intent import IntentClassifier
from app.intent.adapters.model_artifact import ModelArtifact, read_model_artifact
from app.platform import MILLISECONDS_PER_SECOND, EventName, EventRecorder, StepTracer
from app.platform.adapters.system_clock import SystemClock
from app.platform.settings import Settings
from app.release.manifest import (
    ReleaseInvalidError,
    ReleaseInvalidReason,
    VerifiedReleaseSource,
)
from app.retrieval import DocumentSearch, KbDocument, RetrievalError
from app.retrieval.adapters.in_memory_index import TextEncoder
from app.retrieval.adapters.index_file import (
    IndexConfiguration,
    read_index_configuration,
)
from app.retrieval.adapters.kb_file import read_kb_documents
from app.retrieval.adapters.release_kb import ReleaseKbDocuments
from app.retrieval.adapters.semantic_retriever import (
    SemanticRetriever,
    build_semantic_retriever,
)
from app.suggestions import PipelinePorts, PipelineValues, ReleasePipeline
from app.suggestions.adapters.mapping_file import read_document_intents
from app.suggestions.adapters.routing_file import read_routing_configuration
from app.suggestions.domain import DocumentIntents, RoutingConfiguration
from app.suggestions.domain.routing_rules import check_sensitive_intents


@dataclass(frozen=True, slots=True)
class ReleaseModels:
    """The two models of a release, loaded.

    Attributes:
        classifier: The intent model.
        encoder: The encoder of the retrieval index.
    """

    classifier: IntentClassifier
    encoder: TextEncoder


class ModelLoader(Protocol):
    """Load the two models of a release from their checked folders."""

    def __call__(
        self, artifact: ModelArtifact, index: IndexConfiguration, cpu_threads: int
    ) -> ReleaseModels:
        """Load the models.

        Args:
            artifact: The checked model artifact.
            index: The checked configuration of the index, with the folder of the encoder.
            cpu_threads: The CPU threads that the models use.

        Returns:
            The loaded models.

        Raises:
            ReleaseInvalidError: The model library cannot load a model of the release.
        """
        ...


@dataclass(frozen=True, slots=True)
class ReleaseAssets:
    """Every asset of a verified release, read and checked, with its models loaded.

    Attributes:
        kb_documents: The KB document versions of the release, possibly none.
        mapping: The document-to-intent mapping.
        routing: The routing configuration.
        prompts: The drafting prompts.
        models: The two models.
        retriever: The search over the index of the release.
    """

    kb_documents: tuple[KbDocument, ...]
    mapping: DocumentIntents
    routing: RoutingConfiguration
    prompts: DraftingPrompts
    models: ReleaseModels
    retriever: SemanticRetriever


@dataclass(frozen=True, slots=True)
class Timing:
    """The sources of time and randomness of the pipeline, which tests replace (TEST-14).

    Attributes:
        monotonic: A clock in seconds that never goes back.
        sleep: Waits a number of seconds, between two attempts of the LLM call.
        random: A number from 0 up to 1, for the jitter of the backoff (ERR-13).
    """

    monotonic: Callable[[], float]
    sleep: Callable[[float], None]
    random: Callable[[], float]


# The jitter comes from the system source, never from a seeded one.
SYSTEM_TIMING = Timing(time.monotonic, time.sleep, secrets.SystemRandom().random)


@dataclass(frozen=True, slots=True)
class CandidatePorts:
    """The ports that the offline evaluation gate gives a candidate release (ADR-0021).

    Only the gate of the release command in `eval/release/` builds them, for
    `build_candidate_application`. `ai-service serve` never does.

    Attributes:
        classifier: Takes the intent model of the candidate and returns the one to use.
        search: Takes the search of the candidate and returns the one to use.
        writer: The LLM step to use instead of the Gemini client.
        judge: The runtime judge to use instead of the Gemini judge. It is required, so a
            candidate runs the same pipeline as `serve`, the judge included.
    """

    classifier: Callable[[IntentClassifier], IntentClassifier]
    search: Callable[[DocumentSearch], DocumentSearch]
    writer: DraftWriter
    judge: DraftJudge


@dataclass(frozen=True, slots=True)
class ReleaseServices:
    """What the application serves from one release.

    Attributes:
        pipeline: The pipeline of `createAnalysis`, `createDraft`, and `createDraftJudgment`.
        kb_documents: The KB document versions of `getKbDocumentVersion`.
    """

    pipeline: ReleasePipeline
    kb_documents: ReleaseKbDocuments


def read_release_assets(
    source: VerifiedReleaseSource,
    settings: Settings,
    load_models: ModelLoader,
    events: EventRecorder,
    timing: Timing,
    *,
    require_judge_prompt: bool = False,
) -> ReleaseAssets:
    """Read and check every asset of a verified release, then load its models and its KB.

    Args:
        source: The verified release.
        settings: The validated settings.
        load_models: The loader of the two models.
        events: Where `model.loaded` and `kb.loaded` are recorded (LOG-19).
        timing: The clock of the loading time.
        require_judge_prompt: Refuse a prompts asset without `judge-system.txt`, as for a
            candidate release.

    Returns:
        The assets, ready to wire.

    Raises:
        ReleaseInvalidError: An asset breaks its format, names another version, or cannot be
            loaded, the encoder cannot index the KB, or the routing configuration names an
            intent that the model never outputs.
    """
    versions = source.current().versions
    artifact = read_model_artifact(source.asset_files("model"))
    kb_documents = read_kb_documents(source.asset_files("kb"))
    mapping = read_document_intents(
        source.asset_files("mapping"), versions.kb_version, kb_documents
    )
    routing = read_routing_configuration(source.asset_files("routing"), versions.model_version)
    check_sensitive_intents(routing, frozenset(artifact.labels))
    index = read_index_configuration(source.asset_files("index"), versions.kb_version)
    prompts = read_drafting_prompts(
        source.asset_files("prompts"), require_judge=require_judge_prompt
    )
    started = timing.monotonic()
    models = load_models(artifact, index, settings.model_cpu_threads)
    events.record(
        EventName.MODEL_LOADED,
        model_version=versions.model_version,
        index_version=versions.index_version,
        duration_ms=round((timing.monotonic() - started) * MILLISECONDS_PER_SECOND),
    )
    try:
        retriever = build_semantic_retriever(
            kb_documents, models.encoder, index, settings.retrieval_max_chunks_per_document
        )
    except RetrievalError as error:
        # An encoder that cannot embed the KB of its own release makes the release unusable,
        # as a model that cannot load does, so startup stops (ERR-17).
        raise ReleaseInvalidError(ReleaseInvalidReason.ASSET_INVALID, asset="index") from error
    events.record(
        EventName.KB_LOADED,
        kb_version=versions.kb_version,
        mapping_version=versions.mapping_version,
        document_count=len(kb_documents),
    )
    return ReleaseAssets(
        kb_documents=kb_documents,
        mapping=mapping,
        routing=routing,
        prompts=prompts,
        models=models,
        retriever=retriever,
    )


def build_release_services(
    assets: ReleaseAssets,
    settings: Settings,
    events: EventRecorder,
    egress_client: httpx.Client,
    timing: Timing,
    tracer: StepTracer,
) -> ReleaseServices:
    """Wire the pipeline of a release, with no I/O.

    Args:
        assets: The checked assets of the release.
        settings: The validated settings.
        events: Where events are recorded.
        egress_client: The LLM client of the egress allow-list (SEC-40).
        timing: The sources of time and randomness.
        tracer: Runs each step of the pipeline in a span of its own (LOG-20).

    Returns:
        The pipeline and the KB of the release.
    """
    gemini = GeminiClient(
        egress_client,
        GeminiOptions(
            model=settings.gemini_model,
            api_key=settings.gemini_api_key,
            max_output_tokens=settings.llm_max_output_tokens,
            temperature=settings.llm_temperature,
        ),
        assets.prompts,
        SystemClock(),
    )
    writer = BudgetedDraftWriter(
        gemini,
        RetryPolicy(
            budget_seconds=settings.llm_budget_ms / MILLISECONDS_PER_SECOND,
            attempt_timeout_seconds=settings.llm_attempt_timeout_ms / MILLISECONDS_PER_SECOND,
            max_attempts=settings.llm_max_attempts,
            backoff_base_seconds=settings.llm_backoff_base_ms / MILLISECONDS_PER_SECOND,
            backoff_max_seconds=settings.llm_backoff_max_ms / MILLISECONDS_PER_SECOND,
        ),
        timing.monotonic,
        timing.sleep,
        timing.random,
    )
    gemini_judge = GeminiJudgeClient(
        egress_client,
        GeminiOptions(
            model=settings.gemini_model,
            api_key=settings.judge_gemini_api_key,
            max_output_tokens=settings.judge_max_output_tokens,
            temperature=0.0,
        ),
        assets.prompts.judge_instructions,
        SystemClock(),
    )
    judge = BudgetedDraftJudge(
        gemini_judge,
        RetryPolicy(
            budget_seconds=settings.llm_budget_ms / MILLISECONDS_PER_SECOND,
            attempt_timeout_seconds=settings.judge_attempt_timeout_ms / MILLISECONDS_PER_SECOND,
            max_attempts=settings.llm_max_attempts,
            backoff_base_seconds=settings.llm_backoff_base_ms / MILLISECONDS_PER_SECOND,
            backoff_max_seconds=settings.llm_backoff_max_ms / MILLISECONDS_PER_SECOND,
        ),
        timing.monotonic,
        timing.sleep,
        timing.random,
    )
    # The deferred judge calls the Gemini judge once with its own timeout, without the retries
    # of the inline judge: `backend` repeats a judgment that `ai-service` could not answer
    # (deferred runtime judge design).
    ports = _pipeline_ports(
        assets,
        assets.models.classifier,
        assets.retriever,
        (writer, judge),
        deferred_judge=gemini_judge,
    )
    return _release_services(assets, settings, events, ports, timing, tracer)


def build_candidate_services(
    assets: ReleaseAssets,
    settings: Settings,
    events: EventRecorder,
    ports: CandidatePorts,
    timing: Timing,
    tracer: StepTracer,
) -> ReleaseServices:
    """Wire the pipeline of a candidate with the ports of the offline evaluation gate, no I/O.

    Args:
        assets: The checked assets of the candidate.
        settings: The validated settings.
        events: Where events are recorded.
        ports: The ports of the gate, around the intent model and the search of the candidate.
        timing: The sources of time and randomness.
        tracer: Runs each step of the pipeline in a span of its own (LOG-20).

    Returns:
        The pipeline and the KB of the candidate.
    """
    pipeline_ports = _pipeline_ports(
        assets,
        ports.classifier(assets.models.classifier),
        ports.search(assets.retriever),
        (ports.writer, ports.judge),
    )
    return _release_services(assets, settings, events, pipeline_ports, timing, tracer)


def _pipeline_ports(
    assets: ReleaseAssets,
    classifier: IntentClassifier,
    search: DocumentSearch,
    writer_judge: tuple[DraftWriter, DraftJudge | None],
    deferred_judge: DraftJudge | None = None,
) -> PipelinePorts:
    # Tokens are always counted by the encoder of the release, as the index was built with it.
    encoder = assets.models.encoder
    writer, judge = writer_judge
    return PipelinePorts(
        classifier=classifier,
        search=search,
        writer=writer,
        count_tokens=lambda text: len(encoder.token_spans(text)),
        judge=judge,
        deferred_judge=deferred_judge,
    )


def _release_services(
    assets: ReleaseAssets,
    settings: Settings,
    events: EventRecorder,
    ports: PipelinePorts,
    timing: Timing,
    tracer: StepTracer,
) -> ReleaseServices:
    pipeline = ReleasePipeline(
        ports,
        PipelineValues(
            routing=assets.routing,
            mapping=assets.mapping,
            top_k_documents=settings.retrieval_top_k_documents,
            token_budget_tokens=settings.retrieval_token_budget_tokens,
            uncited_segment_max_chars=settings.grounding_uncited_segment_max_chars,
            prices=TokenPrices(
                input_micro_usd_per_million_tokens=settings.llm_input_price_micro_usd_per_million_tokens,
                output_micro_usd_per_million_tokens=settings.llm_output_price_micro_usd_per_million_tokens,
            ),
            llm_budget_seconds=settings.llm_budget_ms / MILLISECONDS_PER_SECOND,
            judge_attempt_timeout_seconds=settings.judge_attempt_timeout_ms
            / MILLISECONDS_PER_SECOND,
            judge_min_regen_remaining_seconds=settings.judge_min_regen_remaining_ms
            / MILLISECONDS_PER_SECOND,
            judge_critical_score_min=settings.judge_critical_score_min,
            is_judge_deferral_enabled=settings.judge_deferral_enabled,
            judge_deferred_timeout_seconds=settings.judge_deferred_timeout_ms
            / MILLISECONDS_PER_SECOND,
        ),
        events,
        timing.monotonic,
        tracer=tracer,
    )
    return ReleaseServices(pipeline=pipeline, kb_documents=ReleaseKbDocuments(assets.kb_documents))
