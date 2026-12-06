"""Drop the table of the deferred judgments of drafts.

Revision ID: 0006
Revises: 0005

The deferred runtime judge was reverted after `r0005` had reached the deployed database, so this
migration removes what `r0005` added: the table `draft_judgments`, its index, its trigger, and
the trigger function `reject_final_judgment_change`. `r0005` stays, because a deployed database
records it and a merged migration is never edited (PY-40). The downgrade creates the same
objects as `r0005`, with no judgments.
"""

from alembic import op

revision = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None

_UPGRADE = (
    # Dropping the table drops its index, its trigger, and its privileges.
    "DROP TABLE draft_judgments",
    "DROP FUNCTION reject_final_judgment_change()",
)

# The statements of `r0005`, unchanged.
_DOWNGRADE = (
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
    """
    CREATE INDEX draft_judgments_claimable
        ON draft_judgments (created_at, suggestion_id) WHERE job_state <> 'done'
    """,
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


def upgrade() -> None:
    """Drop the table with its judgments, and the function of its trigger."""
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    """Create the table, its index, its trigger, and its privileges again."""
    for statement in _DOWNGRADE:
        op.execute(statement)
