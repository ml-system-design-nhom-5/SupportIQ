"""Add the table of reply ratings and their audit event type.

Revision ID: 0004
Revises: 0003

Every change comes from the reply ratings design (Data and contracts), which implements
ADR-0038: the table `reply_ratings`, which `supportiq_app` can only read and insert into, and
the event type `reply.rated` in the check of `audit_log_entries.event_type`. Earlier migrations
are never changed (PY-40).
"""

from alembic import op

revision = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None

_EVENT_TYPES_BEFORE = """
            'message.pseudonymized', 'suggestion.part_completed', 'intent.overridden',
            'reply_proposal.submitted', 'reply.sent', 'decision.recorded', 'ticket.escalated',
            'account.role_changed', 'account.status_changed', 'account.created',
            'account.password_changed', 'account.password_reset'
"""

_UPGRADE = (
    # The unique `ticket_id` makes a second rating impossible, and a rating exists only for a
    # ticket with a reply (ERR-16, ADR-0038).
    """
    CREATE TABLE reply_ratings (
        rating_id uuid PRIMARY KEY,
        ticket_id text NOT NULL UNIQUE REFERENCES replies (ticket_id),
        stars smallint NOT NULL CHECK (stars BETWEEN 1 AND 5),
        rated_by_account_id uuid NOT NULL REFERENCES accounts (account_id),
        rated_at timestamptz NOT NULL
    )
    """,
    "CREATE INDEX reply_ratings_by_time ON reply_ratings (rated_at)",
    # Without UPDATE and DELETE, a rating never changes (ADR-0038, statement 1).
    "GRANT SELECT, INSERT ON reply_ratings TO supportiq_app",
    # The check of `r0002` has the name that PostgreSQL gives a column check.
    "ALTER TABLE audit_log_entries DROP CONSTRAINT audit_log_entries_event_type_check",
    f"""
    ALTER TABLE audit_log_entries ADD CONSTRAINT audit_log_entries_event_type_check
        CHECK (event_type IN ({_EVENT_TYPES_BEFORE}, 'reply.rated'))
    """,
)

_DOWNGRADE = (
    # No role can delete an audit log entry (SEC-39), so entries of `reply.rated` stay. The
    # earlier check comes back as NOT VALID: it skips them, and no new one can be written.
    "ALTER TABLE audit_log_entries DROP CONSTRAINT audit_log_entries_event_type_check",
    f"""
    ALTER TABLE audit_log_entries ADD CONSTRAINT audit_log_entries_event_type_check
        CHECK (event_type IN ({_EVENT_TYPES_BEFORE})) NOT VALID
    """,
    "DROP TABLE reply_ratings",
)


def upgrade() -> None:
    """Create the table, grant its privileges, and allow the new event type."""
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    """Allow only the earlier event types, and drop the table with its ratings."""
    for statement in _DOWNGRADE:
        op.execute(statement)
