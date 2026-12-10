"""The columns of other features that the console queue filters read, as Core tables of their own.

tickets owns neither table (ARCH-17, PY-39). It declares only what the search and the intent
filter read: the customer's display name, and the part, the status, and the result of a
suggestion part, from which a query reads only the intent label of an analysis. No query here
can name another column (inbox search and filters design).
"""

from sqlalchemy import Column, MetaData, Table, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB

_METADATA = MetaData()

CUSTOMERS = Table(
    "customers",
    _METADATA,
    Column("customer_id", Uuid(), primary_key=True),
    # Confidential: a query compares it and never returns it.
    Column("display_name", Text),
)
SUGGESTION_PARTS = Table(
    "suggestion_parts",
    _METADATA,
    Column("suggestion_id", Uuid(), primary_key=True),
    Column("part", Text, primary_key=True),
    Column("status", Text),
    # Pseudonymized; a query reads only `intent.label`, an Internal value.
    Column("result", JSONB(none_as_null=True)),
)
