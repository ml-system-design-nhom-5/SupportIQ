"""Adapter tests of the deferred judgments of drafts against PostgreSQL 17 (ADR-0043).

A judgment is queued with its job, claimed like a suggestion job, written once from `pending`,
marked when a reply or a proposal is stored before the verdict, and cancelled with its
suggestion. The trigger `draft_judgments_final_judgments_stay_final` refuses any change of a
final judgment. The developer details relay the evaluation of a final judgment.
"""

import json
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.platform.adapters.database import create_session_factory
from app.suggestions import (
    AiReasonCode,
    ClaimedJob,
    JobKind,
    JudgmentStatus,
    SuggestionId,
    SuggestionTicketId,
    build_draft_completion,
)
from app.suggestions.adapters.suggestion_store import (
    PostgresSuggestionJobStore,
    PostgresSuggestionStore,
)
from app.suggestions.domain.judgments import JudgmentCompletion, build_ended_completion
from tests.integration.builders import DatabaseBuilder
from tests.integration.database import WorkerDatabase, create_owner_engine
from tests.integration.schema.statements import CHECK_VIOLATION, sqlstate_of_refusal
from tests.integration.workflow.workflow_rows import (
    LEASE,
    complete_parts,
    new_suggestion,
    received_draft_example,
)
from tests.unit.platform.fakes import FAKE_CLOCK_START

pytestmark = pytest.mark.anyio

NOW = FAKE_CLOCK_START
STORED_AT = NOW + timedelta(seconds=4)
SENT_AT = NOW + timedelta(seconds=6)
VERDICT_AT = NOW + timedelta(seconds=20)
EXAMPLES = Path(__file__).parents[4] / "contracts" / "examples"
NOTE = "Judge flagged this draft for staff review before sending. Issues: [NAME_1]."


@pytest.fixture
async def owner_engine(worker_database: WorkerDatabase) -> AsyncIterator[AsyncEngine]:
    engine = create_owner_engine(worker_database)
    yield engine
    await engine.dispose()


async def _deferred(engine: AsyncEngine, builder: DatabaseBuilder) -> SuggestionId:
    # A suggestion whose draft part is stored as ready with its judgment queued.
    suggestion_id = await new_suggestion(engine, builder)
    received = received_draft_example("judgment-pending")
    await complete_parts(engine, suggestion_id, build_draft_completion(received, STORED_AT))
    async with create_session_factory(engine)() as session:
        await PostgresSuggestionJobStore(session).queue_judgment(suggestion_id, STORED_AT)
        await session.commit()
    return suggestion_id


async def _ticket_of(builder: DatabaseBuilder, suggestion_id: SuggestionId) -> SuggestionTicketId:
    ticket_id = await builder.scalar(
        "SELECT ticket_id FROM suggestions WHERE suggestion_id = :id", id=suggestion_id
    )
    return SuggestionTicketId(str(ticket_id))


async def _complete(
    engine: AsyncEngine, suggestion_id: SuggestionId, completion: JudgmentCompletion
) -> bool:
    async with create_session_factory(engine)() as session:
        written = await PostgresSuggestionJobStore(session).complete_judgment(
            suggestion_id, completion
        )
        await session.commit()
    return written


async def _status(builder: DatabaseBuilder, suggestion_id: SuggestionId) -> object:
    return await builder.scalar(
        "SELECT status FROM draft_judgments WHERE suggestion_id = :id", id=suggestion_id
    )


async def test_a_queued_judgment_is_pending_on_the_loaded_suggestion_and_its_progress(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    suggestion_id = await _deferred(app_engine, builder)

    async with create_session_factory(app_engine)() as session:
        store = PostgresSuggestionStore(session)
        suggestion = await store.load_suggestion(suggestion_id)
        progress = await store.load_progress(suggestion_id)

    assert suggestion is not None
    assert suggestion.judgment is not None
    assert suggestion.judgment.status is JudgmentStatus.PENDING
    assert suggestion.judgment.created_at == STORED_AT
    assert progress is not None
    assert progress.judgment_status is JudgmentStatus.PENDING
    assert progress.is_pending


async def test_a_judgment_job_is_claimed_once_under_its_lease(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    suggestion_id = await _deferred(app_engine, builder)
    ticket_id = await _ticket_of(builder, suggestion_id)

    async with create_session_factory(app_engine)() as session:
        store = PostgresSuggestionJobStore(session)
        first = await store.claim_next_judgment(NOW, NOW + LEASE)
        second = await store.claim_next_judgment(NOW, NOW + LEASE)
        await session.commit()

    assert first == ClaimedJob(suggestion_id, ticket_id, 1, kind=JobKind.JUDGMENT)
    assert second is None


async def test_a_judgment_is_written_once_and_its_job_ends(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    suggestion_id = await _deferred(app_engine, builder)
    completion = JudgmentCompletion(
        status=JudgmentStatus.FAIL,
        reason_codes=(AiReasonCode.JUDGE_REJECTED,),
        staff_note=NOTE,
        llm_usage=None,
        evaluation_body='{"verdict": "fail"}',
        completed_at=VERDICT_AT,
    )

    first = await _complete(app_engine, suggestion_id, completion)
    second = await _complete(
        app_engine, suggestion_id, build_ended_completion(JudgmentStatus.UNAVAILABLE, VERDICT_AT)
    )

    assert (first, second) == (True, False)
    assert await _status(builder, suggestion_id) == "fail"
    assert (
        await builder.scalar(
            "SELECT job_state FROM draft_judgments WHERE suggestion_id = :id", id=suggestion_id
        )
        == "done"
    )


async def test_the_trigger_refuses_any_change_of_a_final_judgment(
    app_engine: AsyncEngine, owner_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    suggestion_id = await _deferred(app_engine, builder)
    await _complete(
        app_engine, suggestion_id, build_ended_completion(JudgmentStatus.UNAVAILABLE, VERDICT_AT)
    )

    sqlstate = await sqlstate_of_refusal(
        owner_engine,
        "UPDATE draft_judgments SET status = 'pass' WHERE suggestion_id = :suggestion_id",
        suggestion_id=suggestion_id,
    )

    assert sqlstate == CHECK_VIOLATION


async def test_only_a_pending_judgment_is_marked_and_only_once(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    pending_id = await _deferred(app_engine, builder)
    final_id = await _deferred(app_engine, builder)
    await _complete(
        app_engine, final_id, build_ended_completion(JudgmentStatus.UNAVAILABLE, VERDICT_AT)
    )

    async with create_session_factory(app_engine)() as session:
        store = PostgresSuggestionStore(session)
        await store.mark_sent_before_verdict(pending_id, SENT_AT)
        await store.mark_sent_before_verdict(pending_id, VERDICT_AT)
        await store.mark_sent_before_verdict(final_id, SENT_AT)
        await session.commit()

    marks = "SELECT sent_before_verdict_at FROM draft_judgments WHERE suggestion_id = :id"
    assert await builder.scalar(marks, id=pending_id) == SENT_AT
    assert await builder.scalar(marks, id=final_id) is None


async def test_a_newer_suggestion_cancels_the_pending_judgment_and_its_job(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    suggestion_id = await _deferred(app_engine, builder)
    ticket_id = await _ticket_of(builder, suggestion_id)

    async with create_session_factory(app_engine)() as session:
        await PostgresSuggestionStore(session).cancel_pending_suggestions(ticket_id, SENT_AT)
        await session.commit()
    async with create_session_factory(app_engine)() as session:
        claimed = await PostgresSuggestionJobStore(session).claim_next_judgment(NOW, NOW + LEASE)

    assert await _status(builder, suggestion_id) == "cancelled"
    assert claimed is None


async def test_the_developer_details_relay_the_evaluation_once_the_judgment_is_final(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    suggestion_id = await _deferred(app_engine, builder)
    ticket_id = await _ticket_of(builder, suggestion_id)
    example = json.loads(
        (EXAMPLES / "createDraftJudgment" / "pass.json").read_text(encoding="utf-8")
    )
    evaluation = example["value"]["evaluation"]

    async with create_session_factory(app_engine)() as session:
        pending = await PostgresSuggestionStore(session).load_developer_details(
            ticket_id, suggestion_id
        )
    await _complete(
        app_engine,
        suggestion_id,
        JudgmentCompletion(
            status=JudgmentStatus.PASS,
            reason_codes=(),
            staff_note=None,
            llm_usage=None,
            evaluation_body=json.dumps(evaluation),
            completed_at=VERDICT_AT,
        ),
    )
    async with create_session_factory(app_engine)() as session:
        final = await PostgresSuggestionStore(session).load_developer_details(
            ticket_id, suggestion_id
        )

    assert pending is not None
    assert pending.evaluation is None
    assert final is not None
    assert not final.has_defect
    assert final.evaluation == evaluation
