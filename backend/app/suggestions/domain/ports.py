"""The ports of suggestions (ARCH-25, ARCH-26).

`tickets` implements `SuggestionTickets` and `TicketAuthority`, so suggestions reads and
changes ticket rows without importing tickets, which depends on it (backend ticket workflow
design, Feature modules).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.accounts import AccountId, CustomerId
from app.commerce import OrderId
from app.platform import TraceId
from app.pseudonymization import MapTicketId, MessageToPseudonymize
from app.suggestions.domain.ai_results import (
    AssetVersions,
    ReceivedAnalysis,
    ReceivedDraftOutcome,
    SuggestionRequest,
)
from app.suggestions.domain.completions import PartCompletion
from app.suggestions.domain.developer_details import SuggestionDeveloperDetails
from app.suggestions.domain.jobs import ClaimedJob, LockedJob
from app.suggestions.domain.judgments import (
    JudgmentCompletion,
    JudgmentRequest,
    ReceivedJudgment,
)
from app.suggestions.domain.kb_documents import (
    KbDocumentId,
    KbDocumentVersion,
    KbDocumentVersionTag,
)
from app.suggestions.domain.labels import IntentLabel
from app.suggestions.domain.progress import SuggestionProgress
from app.suggestions.domain.suggestions import (
    Suggestion,
    SuggestionId,
    SuggestionTicketId,
    SuggestionTrigger,
)


@dataclass(frozen=True, slots=True)
class NewSuggestion:
    """A suggestion to insert with its two pending parts and its queued job.

    Attributes:
        intent_override: The intent that staff chose, when they chose one.
        requested_by: The account that asked; absent for `ticket_created`.
        created_at: When it is created.
        trace_id: The trace of the request that created it.
    """

    suggestion_id: SuggestionId
    ticket_id: SuggestionTicketId
    trigger: SuggestionTrigger
    intent_override: IntentLabel | None
    requested_by: AccountId | None
    created_at: datetime
    trace_id: TraceId


@dataclass(frozen=True, slots=True)
class SupersededSuggestion:
    """A suggestion whose pending parts a newer suggestion cancelled.

    Attributes:
        trigger: Why it was created.
        created_at: When it was created.
    """

    suggestion_id: SuggestionId
    trigger: SuggestionTrigger
    created_at: datetime


@dataclass(frozen=True, slots=True, repr=False)
class TicketMessage:
    """What a job needs of its ticket. The message is Confidential.

    Attributes:
        message: The customer's message, as written.
        created_at: When the customer asked; every suggestion uses it as `as_of`.
        order_id: The ticket's order; absent for an imported ticket without one.
    """

    ticket_id: SuggestionTicketId
    message: str
    created_at: datetime
    customer_id: CustomerId
    order_id: OrderId | None


@dataclass(frozen=True, slots=True)
class TicketForSuggestion:
    """A ticket row locked with `SELECT ... FOR UPDATE`, as suggestions sees it.

    Attributes:
        current_suggestion_id: The current suggestion, when there is one.
        is_assisted: Whether its handling mode is `assisted`.
        status_name: The ticket status, for the detail of a refusal.
    """

    current_suggestion_id: SuggestionId | None
    is_open: bool
    is_assisted: bool
    status_name: str


class SuggestionTickets(Protocol):
    """The ticket rows that suggestions reads and links, implemented by tickets."""

    async def lock_ticket(self, ticket_id: SuggestionTicketId) -> TicketForSuggestion | None:
        """Lock a ticket row for the rest of the transaction.

        Args:
            ticket_id: The ticket, as a request sent it.

        Returns:
            The ticket, or None when it is unknown.
        """
        ...

    async def read_ticket(self, ticket_id: SuggestionTicketId) -> TicketForSuggestion | None:
        """Read a ticket row without a lock, for the re-reads of a stream.

        Args:
            ticket_id: The ticket, as a request sent it.

        Returns:
            The ticket, or None when it is unknown.
        """
        ...

    async def set_current_suggestion(
        self, ticket_id: SuggestionTicketId, suggestion_id: SuggestionId
    ) -> None:
        """Make a suggestion the ticket's current one.

        Args:
            ticket_id: The ticket, locked by the transaction.
            suggestion_id: The new suggestion.
        """
        ...

    async def load_ticket_message(self, ticket_id: SuggestionTicketId) -> TicketMessage | None:
        """Load what a job needs of its ticket.

        Returns:
            The message and its context, or None when the ticket is unknown.
        """
        ...


class TicketAuthority(Protocol):
    """Set the authority flag in the transaction that stores a result (FR-06)."""

    async def set_authority_required(self, ticket_id: SuggestionTicketId) -> None:
        """Set `is_authority_required`; it is never cleared.

        Args:
            ticket_id: The ticket, locked by the transaction.
        """
        ...


class SuggestionStore(Protocol):
    """Insert suggestions and read them back, for the operations of the console."""

    async def cancel_pending_suggestions(
        self, ticket_id: SuggestionTicketId, completed_at: datetime
    ) -> tuple[SupersededSuggestion, ...]:
        """Cancel every pending part and pending judgment of the ticket's suggestions.

        Their jobs end too, so no job of a superseded suggestion calls ai-service again.

        Args:
            ticket_id: The ticket, locked by the transaction.
            completed_at: When the parts and judgments were cancelled.

        Returns:
            Each suggestion that had a pending part, once, in the order of its ID. A
            suggestion whose only pending item was its judgment is not among them, because
            its draft part had already ended.
        """
        ...

    async def insert_suggestion(self, suggestion: NewSuggestion) -> None:
        """Insert a suggestion, its two pending parts, and its queued job."""
        ...

    async def mark_sent_before_verdict(
        self, suggestion_id: SuggestionId, sent_at: datetime
    ) -> None:
        """Record that a reply or a proposal based on the draft was stored before the verdict.

        Only a pending judgment that has no mark yet gets one; any other judgment, and a
        suggestion without one, stay as they are (ADR-0043, statement 4).

        Args:
            suggestion_id: The suggestion of the draft.
            sent_at: When the reply was sent or the proposal submitted.
        """
        ...

    async def load_suggestion(self, suggestion_id: SuggestionId) -> Suggestion | None:
        """Load one suggestion with both parts.

        Returns:
            The suggestion, or None when it is unknown.

        Raises:
            UnexpectedFailureError: A stored part breaks an invariant, a stored text is no value
                of its enum, or a stored result no longer matches the contract: a defect.
        """
        ...

    async def load_developer_details(
        self, ticket_id: SuggestionTicketId, suggestion_id: SuggestionId
    ) -> SuggestionDeveloperDetails | None:
        """Load the developer details of one suggestion of a ticket.

        Args:
            ticket_id: The ticket.
            suggestion_id: The suggestion.

        Returns:
            The details, or None when the suggestion is unknown or belongs to another ticket.
        """
        ...

    async def load_progress(self, suggestion_id: SuggestionId) -> SuggestionProgress | None:
        """Load the part statuses of one suggestion, and nothing else.

        Args:
            suggestion_id: The suggestion.

        Returns:
            The statuses, or None when the suggestion is unknown.

        Raises:
            UnexpectedFailureError: A stored text is no value of its enum: a defect.
        """
        ...

    async def load_suggestions(
        self, suggestion_ids: frozenset[SuggestionId]
    ) -> Mapping[SuggestionId, Suggestion]:
        """Load several suggestions in a fixed number of queries.

        Returns:
            Each known suggestion by its ID.

        Raises:
            UnexpectedFailureError: A stored part breaks an invariant, a stored text is no value
                of its enum, or a stored result no longer matches the contract: a defect.
        """
        ...


class SuggestionJobStore(Protocol):
    """Claim jobs and store their results, each in its own transaction (ADR-0011)."""

    async def claim_next(self, now: datetime, lease_expires_at: datetime) -> ClaimedJob | None:
        """Claim the oldest claimable job in one statement, with `FOR UPDATE SKIP LOCKED`.

        A job is claimable when it is `queued`, or `running` with an expired lease. The claim
        sets it `running`, adds one to its attempt number, and sets its lease.

        Args:
            now: The current time.
            lease_expires_at: When the new lease expires.

        Returns:
            The claimed job, or None when nothing is claimable.
        """
        ...

    async def lock_job(self, suggestion_id: SuggestionId) -> LockedJob | None:
        """Lock a job row for the rest of the transaction.

        Returns:
            The job, or None when it is unknown.

        Raises:
            UnexpectedFailureError: The stored state is no value of `JobState`: a defect.
        """
        ...

    async def save_request(self, suggestion_id: SuggestionId, request: SuggestionRequest) -> None:
        """Write the request of a suggestion when it is still absent; it is written once.

        A later attempt sends the same request, because pseudonymization reuses the stored map
        and commerce data is read-only, so keeping the first one loses nothing.
        """
        ...

    async def complete_part(self, suggestion_id: SuggestionId, completion: PartCompletion) -> bool:
        """Write the final state of a part that is still `pending`.

        Returns:
            True when the part was pending and is now final; false when it was already final.
        """
        ...

    async def finish_job(self, suggestion_id: SuggestionId, now: datetime) -> None:
        """Set a job `done`."""
        ...

    async def queue_judgment(self, suggestion_id: SuggestionId, created_at: datetime) -> None:
        """Insert the pending judgment of a ready draft with its queued job (ADR-0043).

        Args:
            suggestion_id: The suggestion whose draft part was just stored.
            created_at: When the draft was stored.
        """
        ...

    async def claim_next_judgment(
        self, now: datetime, lease_expires_at: datetime
    ) -> ClaimedJob | None:
        """Claim the oldest claimable judgment job in one statement, as `claim_next` does.

        Args:
            now: The current time.
            lease_expires_at: When the new lease expires.

        Returns:
            The claimed job, of kind `judgment`, or None when nothing is claimable.
        """
        ...

    async def lock_judgment(self, suggestion_id: SuggestionId) -> LockedJob | None:
        """Lock the job of a judgment for the rest of the transaction.

        Returns:
            The job, or None when the suggestion has no judgment.

        Raises:
            UnexpectedFailureError: The stored state is no value of `JobState`: a defect.
        """
        ...

    async def load_request(self, suggestion_id: SuggestionId) -> SuggestionRequest | None:
        """Load the request that the suggestion sent, as stored.

        Returns:
            The request, or None while it is absent.

        Raises:
            UnexpectedFailureError: The stored request no longer matches the contract: a
                defect.
        """
        ...

    async def complete_judgment(
        self, suggestion_id: SuggestionId, completion: JudgmentCompletion
    ) -> bool:
        """Write the final state of a judgment that is still `pending`, and end its job.

        Returns:
            True when the judgment was pending and is now final; false when it was already
            final.
        """
        ...


class AiService(Protocol):
    """The calls of backend to ai-service, through its contract 1.2.0 (ARCH-02)."""

    async def analyze(self, request: SuggestionRequest) -> ReceivedAnalysis:
        """Run the pipeline up to routing (`createAnalysis`).

        Returns:
            The analysis as received.

        Raises:
            AiServiceUnavailableError: A timeout, a connection error, or a `5xx`.
            AiServiceContractError: A `4xx`, or a response outside the contract.
        """
        ...

    async def draft(self, request: SuggestionRequest) -> ReceivedDraftOutcome:
        """Run the whole pipeline (`createDraft`).

        Returns:
            The draft outcome as received.

        Raises:
            AiServiceUnavailableError: A timeout, a connection error, or a `5xx`.
            AiServiceContractError: A `4xx`, or a response outside the contract.
        """
        ...

    async def judge(self, request: JudgmentRequest) -> ReceivedJudgment:
        """Judge a draft whose judgment was deferred (`createDraftJudgment`, ADR-0043).

        Returns:
            The verdict as received.

        Raises:
            AiServiceUnavailableError: A timeout, a connection error, or a `5xx`.
            AiServiceRequestRefusedError: A `422`: a release mismatch or an unknown citation.
            AiServiceContractError: Another `4xx`, or a response outside the contract.
        """
        ...

    async def fetch_asset_versions(self) -> AssetVersions:
        """Read the versions of the release that ai-service serves (`getAssetVersions`).

        Raises:
            AiServiceUnavailableError: A timeout, a connection error, or a `5xx`.
            AiServiceContractError: A `4xx`, or a response outside the contract.
        """
        ...

    async def fetch_kb_document_version(
        self, document_id: KbDocumentId, version: KbDocumentVersionTag
    ) -> KbDocumentVersion | None:
        """Read one version of a KB document in full (`getKbDocumentVersion`).

        Returns:
            The document version, or None when the loaded KB has no such version (`404`).

        Raises:
            AiServiceUnavailableError: A timeout, a connection error, or a `5xx`.
            AiServiceContractError: Another `4xx`, or a response outside the contract.
        """
        ...


class MessagePseudonymizer(Protocol):
    """The first function of the public API of pseudonymization (ADR-0010, item 6)."""

    async def pseudonymize(self, message: MessageToPseudonymize) -> str:
        """Return the pseudonymized text of a ticket's message.

        Returns:
            The pseudonymized text.

        Raises:
            PseudonymizationError: Pseudonymization failed; nothing may be sent.
            DatabaseUnavailableError: A storage error, which is no pseudonymization failure.
        """
        ...


class PseudonymRestorer(Protocol):
    """The second function of the public API of pseudonymization."""

    async def restore(self, ticket_id: MapTicketId, texts: tuple[str, ...]) -> tuple[str, ...]:
        """Restore the pseudonyms of a ticket in some texts.

        Args:
            ticket_id: The ticket.
            texts: AI texts with placeholders.

        Returns:
            The restored texts, in the same order.
        """
        ...


class SuggestionQueue(Protocol):
    """Tell the claim loop of this replica that a new job waits (ARCH-41)."""

    def notify_new_suggestion(
        self, ticket_id: SuggestionTicketId, suggestion_id: SuggestionId
    ) -> None:
        """Wake the claim loop and cancel the running calls of the ticket's older suggestions.

        The wake-up holds no state: if it is lost, the next poll finds the job.

        Args:
            ticket_id: The ticket.
            suggestion_id: Its new current suggestion, committed already.
        """
        ...


class ProgressNotifier(Protocol):
    """Wake the streams of a ticket on this replica after a commit (ADR-0022, statement 4)."""

    def notify_progress(self, ticket_id: SuggestionTicketId) -> None:
        """Wake every stream of the ticket; a lost wake-up only waits for the next re-read.

        Args:
            ticket_id: The ticket whose suggestion or part statuses changed, committed already.
        """
        ...
