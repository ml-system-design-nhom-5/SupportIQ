"""SQL statements shared by migrations, commands, and tests, outside the runtime app."""

# Every backend table, emptied together as the owner by `backend reset` (SEC-32). Kept in sync
# with every migration; `tests/integration/schema/test_migration.py` fails if one table is left out
# or `supportiq_app` gets a table grant without its name here.
TRUNCATE_EVERY_TABLE = (
    "TRUNCATE TABLE accounts, sessions, sign_in_failures, idempotency_records, customers, "
    "products, product_source_aliases, cart_items, orders, order_lines, shipments, "
    "shipment_events, refunds, tickets, customer_messages, audit_log_entries, suggestions, "
    "suggestion_parts, suggestion_jobs, pseudonym_map_entries, reply_proposals, replies, "
    "escalations, staff_decisions RESTART IDENTITY"
)
