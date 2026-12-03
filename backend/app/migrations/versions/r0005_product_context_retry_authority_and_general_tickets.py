"""Support orderless shop tickets, draft retries, and intent-override authority re-evaluation.

Revision ID: 0005
Revises: 0004

Drops `tickets_shop_tickets_have_an_order` (ADR-0041), expands `suggestions_trigger_check`
with `retry_draft`, adds `ticket.authority_changed` to `audit_log_entries_event_type_check`,
and replaces `reject_authority_flag_clearing()` so `tickets.is_authority_required` may clear
only when a completed `intent_override` suggestion on an open assisted ticket concludes without
`requires_authority` (ADR-0040).
"""

from alembic import op

revision = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None

_UPGRADE = (
    # ADR-0041: shop tickets may be general questions without an attached order.
    "ALTER TABLE tickets DROP CONSTRAINT tickets_shop_tickets_have_an_order",
    # Support retrying a ready draft while keeping its effective intent.
    "ALTER TABLE suggestions DROP CONSTRAINT suggestions_trigger_check",
    """
    ALTER TABLE suggestions ADD CONSTRAINT suggestions_trigger_check CHECK (
        trigger IN (
            'ticket_created', 'intent_override', 'kb_version_changed', 'retry', 'retry_draft'
        )
    )
    """,
    # ADR-0040: audit authority flag transitions.
    "ALTER TABLE audit_log_entries DROP CONSTRAINT audit_log_entries_event_type_check",
    """
    ALTER TABLE audit_log_entries ADD CONSTRAINT audit_log_entries_event_type_check
        CHECK (event_type IN (
            'message.pseudonymized', 'suggestion.part_completed', 'intent.overridden',
            'reply_proposal.submitted', 'reply.sent', 'decision.recorded', 'ticket.escalated',
            'ticket.authority_changed',
            'account.role_changed', 'account.status_changed', 'account.created',
            'account.password_changed', 'account.password_reset',
            'order.placed', 'order.cancelled'
        ))
    """,
    # ADR-0040: fail closed on every transition except a completed non-authority intent_override
    # whose analysis and draft parts both concluded without `requires_authority`.
    """
    CREATE OR REPLACE FUNCTION reject_authority_flag_clearing()
        RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NEW.status <> 'open'
           OR NEW.handling_mode <> 'assisted'
           OR NEW.current_suggestion_id IS NULL
           OR NOT EXISTS (
               SELECT 1
               FROM suggestions AS s
               JOIN suggestion_parts AS analysis
                 ON analysis.suggestion_id = s.suggestion_id
                AND analysis.part = 'analysis'
               JOIN suggestion_parts AS draft
                 ON draft.suggestion_id = s.suggestion_id
                AND draft.part = 'draft'
               WHERE s.suggestion_id = NEW.current_suggestion_id
                 -- `BEFORE UPDATE` runs before generated columns (`tickets.ticket_id`) recompute,
                 -- so derive the ticket ID from `NEW.ticket_number` instead of reading `NULL`.
                 AND s.ticket_id = ('TCK-' || NEW.ticket_number::text)
                 AND s.trigger = 'intent_override'
                 AND analysis.status = 'ready'
                 AND NOT (analysis.reason_codes @> '["requires_authority"]'::jsonb)
                 AND draft.status IN (
                     'draft_ready', 'abstained', 'escalation_recommended', 'llm_unavailable'
                 )
                 AND NOT (draft.reason_codes @> '["requires_authority"]'::jsonb)
           )
        THEN
            RAISE EXCEPTION
                'authority flag is never cleared outside a completed non-authority intent override'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END
    $$
    """,
)

_DOWNGRADE = (
    """
    CREATE OR REPLACE FUNCTION reject_authority_flag_clearing()
        RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'authority flag is never cleared' USING ERRCODE = 'check_violation';
    END
    $$
    """,
    "ALTER TABLE audit_log_entries DROP CONSTRAINT audit_log_entries_event_type_check",
    """
    ALTER TABLE audit_log_entries ADD CONSTRAINT audit_log_entries_event_type_check
        CHECK (event_type IN (
            'message.pseudonymized', 'suggestion.part_completed', 'intent.overridden',
            'reply_proposal.submitted', 'reply.sent', 'decision.recorded', 'ticket.escalated',
            'account.role_changed', 'account.status_changed', 'account.created',
            'account.password_changed', 'account.password_reset',
            'order.placed', 'order.cancelled'
        )) NOT VALID
    """,
    "ALTER TABLE suggestions DROP CONSTRAINT suggestions_trigger_check",
    """
    ALTER TABLE suggestions ADD CONSTRAINT suggestions_trigger_check CHECK (
        trigger IN ('ticket_created', 'intent_override', 'kb_version_changed', 'retry')
    ) NOT VALID
    """,
    """
    ALTER TABLE tickets ADD CONSTRAINT tickets_shop_tickets_have_an_order
        CHECK (source = 'import' OR order_id IS NOT NULL) NOT VALID
    """,
)


def upgrade() -> None:
    """Apply `r0005` schema changes for general shop tickets, draft retries, and authority."""
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    """Revert `r0005` schema changes while keeping pre-existing rows valid."""
    for statement in _DOWNGRADE:
        op.execute(statement)
