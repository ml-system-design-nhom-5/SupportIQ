"""The use cases of `createAnalysis`, `createDraft`, and `createDraftJudgment` (ADR-0005).

Each one needs a verified release, refuses a KB version or a release other than the loaded one
(DATA-56, ADR-0043), and then runs the pipeline of that release. None has a side effect, so
`backend` may repeat a call.
"""

from app.release import LoadedRelease, ReleaseSource, require_release
from app.suggestions.domain import (
    Analysis,
    DraftJudgmentInput,
    DraftJudgmentResult,
    DraftOutcome,
    ReleaseMismatchError,
    SuggestionInput,
    SuggestionPipeline,
    UnknownKbVersionError,
)


class CreateAnalysis:
    """Run the pipeline up to routing, without the LLM (`createAnalysis`)."""

    def __init__(self, release_source: ReleaseSource, pipeline: SuggestionPipeline) -> None:
        """Keep the source of the loaded release and the pipeline.

        Args:
            release_source: Where the loaded release comes from.
            pipeline: The pipeline that computes the analysis.
        """
        self._release_source = release_source
        self._pipeline = pipeline

    async def execute(self, request: SuggestionInput) -> Analysis:
        """Analyze the customer's message.

        Args:
            request: The validated request.

        Returns:
            The analysis.

        Raises:
            ReleaseNotLoadedError: No verified release is loaded.
            UnknownKbVersionError: The request names another KB version.
        """
        release = _release_for(request, self._release_source)
        return await self._pipeline.analyze(request, release)


class CreateDraft:
    """Run the whole pipeline (`createDraft`)."""

    def __init__(self, release_source: ReleaseSource, pipeline: SuggestionPipeline) -> None:
        """Keep the source of the loaded release and the pipeline.

        Args:
            release_source: Where the loaded release comes from.
            pipeline: The pipeline that computes the draft outcome.
        """
        self._release_source = release_source
        self._pipeline = pipeline

    async def execute(self, request: SuggestionInput) -> DraftOutcome:
        """Analyze the customer's message and draft a reply when the routing allows it.

        Args:
            request: The validated request.

        Returns:
            The draft outcome.

        Raises:
            ReleaseNotLoadedError: No verified release is loaded.
            UnknownKbVersionError: The request names another KB version.
        """
        release = _release_for(request, self._release_source)
        return await self._pipeline.draft(request, release)


class CreateDraftJudgment:
    """Judge a draft whose judgment `createDraft` deferred (`createDraftJudgment`)."""

    def __init__(self, release_source: ReleaseSource, pipeline: SuggestionPipeline) -> None:
        """Keep the source of the loaded release and the pipeline.

        Args:
            release_source: Where the loaded release comes from.
            pipeline: The pipeline that judges the draft.
        """
        self._release_source = release_source
        self._pipeline = pipeline

    async def execute(self, request: DraftJudgmentInput) -> DraftJudgmentResult:
        """Judge the draft once with the release that produced it.

        Args:
            request: The validated request.

        Returns:
            The verdict after the critical gates.

        Raises:
            ReleaseNotLoadedError: No verified release is loaded.
            ReleaseMismatchError: The draft belongs to another release.
            UnmatchedCitationError: A citation matches no source of the request.
            JudgeUnavailableError: The judge call failed technically.
        """
        release = require_release(self._release_source)
        if request.release_id != release.versions.release_id:
            raise ReleaseMismatchError
        return await self._pipeline.judge_draft(request, release)


def _release_for(request: SuggestionInput, release_source: ReleaseSource) -> LoadedRelease:
    release = require_release(release_source)
    if request.kb_version is not None and request.kb_version != release.versions.kb_version:
        raise UnknownKbVersionError
    return release
