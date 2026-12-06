"""Add the table of the deferred judgments of drafts.

Revision ID: 0005
Revises: 0004

Every change comes from the deferred runtime judge design (Data and contracts), which
implements ADR-0043: the table `draft_judgments`, keyed by the suggestion whose ready draft
waits for its verdict, with the job columns and the claimable index of `suggestion_jobs`, a
trigger that keeps a final judgment unchanged, as `r0003` keeps a final part, and the
privileges of `supportiq_app`. Earlier migrations are never changed (PY-40).
"""

from alembic import op

revision = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None

_UPGRADE = (
    # `staff_note` and `evaluation` are Confidential, as in the draft part. A judgment is final
    # exactly when its job is done, and dated exactly when it is final.
    """
    CREATE TABLE draft_judgments (
        suggestion_id uuid PRIMARY KEY REFERENCES suggestions (suggestion_id),
        status text NOT NULL CHECK (status IN (
            'pending', 'pass', 'flag', 'fail', 'insufficient', 'unavailable', 'cancelled'
        )),
        reason_codes jsonb NOT NULL CHECK (jsonb_typeof(reason_codes) = 'array'),
        staff_note text CHECK (char_length(staff_note) BETWEEN 1 AND 1000),
        evaluation jsonb,
        llm_input_token_count integer CHECK (llm_input_token_count >= 0),
        llm_output_token_count integer CHECK (llm_output_token_count >= 0),
        llm_cost_micro_usd integer CHECK (llm_cost_micro_usd >= 0),
        job_state text NOT NULL CHECK (job_state IN ('queued', 'running', 'done')),
        attempt_number integer NOT NULL CHECK (attempt_number >= 0),
        lease_expires_at timestamptz,
        created_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL,
        completed_at timestamptz,
        sent_before_verdict_at timestamptz,
        CONSTRAINT draft_judgments_final_judgments_are_dated
            CHECK ((status = 'pending') = (completed_at IS NULL)),
        CONSTRAINT draft_judgments_only_pending_judgments_have_a_job
            CHECK ((status = 'pending') = (job_state <> 'done')),
        CONSTRAINT draft_judgments_running_jobs_have_a_lease
            CHECK (job_state <> 'running' OR lease_expires_at IS NOT NULL)
    )
    """,
    # The partial index serves the claim: the oldest job that is not done (ADR-0011, item 2).
    """
    CREATE INDEX draft_judgments_claimable
        ON draft_judgments (created_at, suggestion_id) WHERE job_state <> 'done'
    """,
    # Every column of a final judgment is written once (ADR-0043, statement 3).
    """
    CREATE FUNCTION reject_final_judgment_change() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF OLD.status <> 'pending' THEN
            RAISE EXCEPTION 'a final draft judgment is never changed'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END
    $$
    """,
    """
    CREATE TRIGGER draft_judgments_final_judgments_stay_final
        BEFORE UPDATE ON draft_judgments
        FOR EACH ROW EXECUTE FUNCTION reject_final_judgment_change()
    """,
    "GRANT SELECT, INSERT ON draft_judgments TO supportiq_app",
    """
    GRANT UPDATE (status, reason_codes, staff_note, evaluation, llm_input_token_count,
        llm_output_token_count, llm_cost_micro_usd, job_state, attempt_number,
        lease_expires_at, updated_at, completed_at, sent_before_verdict_at)
        ON draft_judgments TO supportiq_app
    """,
)

_DOWNGRADE = (
    "DROP TABLE draft_judgments",
    "DROP FUNCTION reject_final_judgment_change()",
)


def upgrade() -> None:
    """Create the table, its index, its trigger, and its privileges."""
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    """Drop the table with its judgments, and the function of its trigger."""
    for statement in _DOWNGRADE:
        op.execute(statement)
