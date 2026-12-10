"""Install `unaccent`, so the console search matches a name without its accents.

Revision ID: 0007
Revises: 0006

The search of `listConsoleTickets` matches the customer's display name ignoring case and
accents, for example "tran" matches "Trần" (inbox search and filters design). The extension
ships with PostgreSQL. It adds no table and no column, and `supportiq_app` may call its
functions through the default privileges of PUBLIC. The downgrade removes it.
"""

from alembic import op

revision = "0007"
down_revision: str | None = "0006"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Install the extension, unless the database already has it."""
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")


def downgrade() -> None:
    """Remove the extension."""
    op.execute("DROP EXTENSION IF EXISTS unaccent")
