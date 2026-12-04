"""Public API of suggestions: `createAnalysis`, `createDraft`, `createDraftJudgment` (ARCH-17).

suggestions is an interim feature named after the contract's tag. It holds the use cases,
the port of the pipeline, and the types of its results, until the `ai-service` pipeline
design splits the pipeline into its features (README.md, Open questions).
"""

from app.suggestions.application import (
    CreateAnalysis,
    CreateDraft,
    CreateDraftJudgment,
    PipelinePorts,
    PipelineValues,
    ReleasePipeline,
)
from app.suggestions.domain import (
    Analysis,
    DraftJudgmentInput,
    DraftJudgmentResult,
    DraftOutcome,
    JudgeUnavailableError,
    ReleaseMismatchError,
    SuggestionInput,
    SuggestionPipeline,
    UnknownKbVersionError,
    UnmatchedCitationError,
)

__all__ = [
    "Analysis",
    "CreateAnalysis",
    "CreateDraft",
    "CreateDraftJudgment",
    "DraftJudgmentInput",
    "DraftJudgmentResult",
    "DraftOutcome",
    "JudgeUnavailableError",
    "PipelinePorts",
    "PipelineValues",
    "ReleaseMismatchError",
    "ReleasePipeline",
    "SuggestionInput",
    "SuggestionPipeline",
    "UnknownKbVersionError",
    "UnmatchedCitationError",
]
