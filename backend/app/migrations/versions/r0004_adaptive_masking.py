"""Add the `adaptive_masking_executions` table for per-request runtime masking traceability.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None

_CREATE_TABLE = """
CREATE TABLE adaptive_masking_executions (
    masking_execution_id text PRIMARY KEY,
    suggestion_id uuid NOT NULL REFERENCES suggestions (suggestion_id),
    ticket_id text NOT NULL REFERENCES tickets (ticket_id),
    trace_id text NOT NULL,
    fasttext_version text NOT NULL,
    algorithm_version text NOT NULL,
    configuration_version text NOT NULL,
    original_input text NOT NULL,
    transformed_input text NOT NULL,
    predictive_entropy double precision,
    normalized_entropy double precision,
    masking_budget integer,
    tokens jsonb NOT NULL DEFAULT '[]'::jsonb,
    masked_tokens jsonb NOT NULL DEFAULT '[]'::jsonb,
    masked_token_indices jsonb NOT NULL DEFAULT '[]'::jsonb,
    protected_tokens jsonb NOT NULL DEFAULT '[]'::jsonb,
    token_importance jsonb NOT NULL DEFAULT '[]'::jsonb,
    protection_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    execution_status text NOT NULL CHECK (
        execution_status IN ('EXECUTED', 'SKIPPED', 'FAILED', 'NOT_EXECUTED', 'NOT_CONFIGURED')
    ),
    execution_duration_ms integer NOT NULL CHECK (execution_duration_ms >= 0),
    skip_reason text,
    failure_reason text,
    target_rate double precision,
    actual_rate double precision,
    created_at timestamptz NOT NULL
)
"""

_CREATE_INDEXES = (
    "CREATE INDEX adaptive_masking_by_ticket "
    "ON adaptive_masking_executions (ticket_id, created_at)",
    "CREATE INDEX adaptive_masking_by_suggestion ON adaptive_masking_executions (suggestion_id)",
)

_GRANT_PRIVILEGES = ("GRANT SELECT, INSERT ON adaptive_masking_executions TO supportiq_app",)

_DOWNGRADE = (
    "REVOKE SELECT, INSERT ON adaptive_masking_executions FROM supportiq_app",
    "DROP INDEX adaptive_masking_by_suggestion",
    "DROP INDEX adaptive_masking_by_ticket",
    "DROP TABLE adaptive_masking_executions",
)


def upgrade() -> None:
    """Create `adaptive_masking_executions`, its indexes, and its privileges."""
    op.execute(_CREATE_TABLE)
    for statement in (*_CREATE_INDEXES, *_GRANT_PRIVILEGES):
        op.execute(statement)


def downgrade() -> None:
    """Drop `adaptive_masking_executions`."""
    for statement in _DOWNGRADE:
        op.execute(statement)
