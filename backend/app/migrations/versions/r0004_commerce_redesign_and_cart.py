"""Redesign commerce schema around `mock_orders.json` and add shopping cart (ADR-0038).

Revision ID: 0004
Revises: 0003

Extends `products`, `customers`, `orders`, `order_lines`, `shipments`, and `refunds`; adds
`product_source_aliases`, `cart_items`, and `shipment_events`; expands `orders.order_status`,
`refunds.refund_status`, and `audit_log_entries.event_type`; and grants `supportiq_app`
least-privilege cart writes, simulated demo order creation, and guarded cancellation.
"""

from alembic import op

revision = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None

_UPGRADE = (
    # products: add canonical slug, local static image path, and active flag.
    """
    ALTER TABLE products
        ADD COLUMN slug text,
        ADD COLUMN image_path text,
        ADD COLUMN is_active boolean NOT NULL DEFAULT true
    """,
    """
    UPDATE products
    SET
        slug = COALESCE(
            NULLIF(
                trim(BOTH '-' FROM regexp_replace(lower(product_id), '[^a-z0-9]+', '-', 'g')),
                ''
            ),
            'product'
        ),
        image_path = '/images/products/' || COALESCE(
            NULLIF(
                trim(BOTH '-' FROM regexp_replace(lower(product_id), '[^a-z0-9]+', '-', 'g')),
                ''
            ),
            'product'
        ) || '.svg'
    """,
    """
    ALTER TABLE products
        ALTER COLUMN slug SET NOT NULL,
        ALTER COLUMN image_path SET NOT NULL,
        ADD CONSTRAINT products_slug_key UNIQUE (slug),
        ADD CONSTRAINT products_slug_check CHECK (slug ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'),
        ADD CONSTRAINT products_image_path_check
            CHECK (image_path ~ '^/images/products/[a-z0-9-]+\\.(svg|webp|png)$')
    """,
    # Lineage table preserving every source PROD-1..PROD-100 ID without duplicating products.
    """
    CREATE TABLE product_source_aliases (
        source_product_id text PRIMARY KEY CHECK (source_product_id <> ''),
        product_id text NOT NULL REFERENCES products (product_id)
    )
    """,
    # customers: optional external code from mock_orders.json.
    """
    ALTER TABLE customers
        ADD COLUMN external_customer_code text UNIQUE
            CHECK (external_customer_code IS NULL OR external_customer_code <> '')
    """,
    # Per-customer persistent PostgreSQL shopping cart (SEC-17).
    """
    CREATE TABLE cart_items (
        customer_id uuid NOT NULL REFERENCES customers (customer_id),
        product_id text NOT NULL REFERENCES products (product_id),
        quantity integer NOT NULL CHECK (quantity BETWEEN 1 AND 99),
        added_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL,
        PRIMARY KEY (customer_id, product_id)
    )
    """,
    """
    CREATE INDEX cart_items_by_customer
        ON cart_items (customer_id, added_at, product_id COLLATE "C")
    """,
    # orders: nullable shipping_address and transaction_id, expanded statuses, mock_orders fields.
    "ALTER TABLE orders DROP CONSTRAINT orders_order_status_check",
    """
    ALTER TABLE orders
        ALTER COLUMN shipping_address DROP NOT NULL,
        ALTER COLUMN transaction_id DROP NOT NULL,
        ADD CONSTRAINT orders_order_status_check CHECK (order_status IN (
            'placed', 'processing', 'shipped', 'delivered',
            'cancelled', 'returned', 'payment_failed'
        )),
        ADD COLUMN payment_method text
            CHECK (payment_method IS NULL OR payment_method <> ''),
        ADD COLUMN payment_status text CHECK (payment_status IS NULL OR payment_status IN (
            'captured', 'pending_cod', 'refund_processing', 'failed_reconciling'
        )),
        ADD COLUMN payment_reconciliation_note text
            CHECK (payment_reconciliation_note IS NULL OR payment_reconciliation_note <> ''),
        ADD COLUMN can_cancel boolean NOT NULL DEFAULT false,
        ADD COLUMN cancel_note text CHECK (cancel_note IS NULL OR cancel_note <> ''),
        ADD COLUMN is_eligible_for_return boolean,
        ADD COLUMN return_deadline_note text
            CHECK (return_deadline_note IS NULL OR return_deadline_note <> ''),
        ADD COLUMN is_warranty_active boolean,
        ADD COLUMN warranty_expiry_date date,
        ADD COLUMN source_customer_code text
            CHECK (source_customer_code IS NULL OR source_customer_code <> ''),
        ADD COLUMN recipient_name text
            CHECK (recipient_name IS NULL OR recipient_name <> ''),
        ADD COLUMN recipient_phone text
            CHECK (recipient_phone IS NULL OR recipient_phone <> ''),
        ADD COLUMN source_kind text NOT NULL DEFAULT 'seeded_mock'
            CHECK (source_kind IN ('seeded_mock', 'shop_demo'))
    """,
    # order_lines: optional source alias and snapshotted unit price.
    """
    ALTER TABLE order_lines
        ADD COLUMN source_product_id text
            CHECK (source_product_id IS NULL OR source_product_id <> ''),
        ADD COLUMN unit_price_minor bigint
            CHECK (unit_price_minor IS NULL OR unit_price_minor >= 0)
    """,
    # shipments and shipment_events: nullable tracking_code, carrier, timeline note & events.
    """
    ALTER TABLE shipments
        ALTER COLUMN tracking_code DROP NOT NULL,
        ADD COLUMN carrier text CHECK (carrier IS NULL OR carrier <> ''),
        ADD COLUMN estimated_delivery_note text
            CHECK (estimated_delivery_note IS NULL OR estimated_delivery_note <> '')
    """,
    """
    CREATE TABLE shipment_events (
        event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        shipment_id uuid NOT NULL REFERENCES shipments (shipment_id),
        sequence_no integer NOT NULL CHECK (sequence_no >= 1),
        occurred_at timestamptz NOT NULL,
        status_text text NOT NULL CHECK (status_text <> ''),
        UNIQUE (shipment_id, sequence_no)
    )
    """,
    """
    CREATE INDEX shipment_events_by_shipment
        ON shipment_events (shipment_id, sequence_no)
    """,
    # refunds: include 'processing', destination, expected timeline note.
    "ALTER TABLE refunds DROP CONSTRAINT refunds_refund_status_check",
    """
    ALTER TABLE refunds
        ADD CONSTRAINT refunds_refund_status_check CHECK (refund_status IN (
            'requested', 'under_review', 'approved', 'rejected', 'paid', 'processing'
        )),
        ADD COLUMN destination text CHECK (destination IS NULL OR destination <> ''),
        ADD COLUMN expected_refund_time_note text
            CHECK (expected_refund_time_note IS NULL OR expected_refund_time_note <> '')
    """,
    # audit_log_entries: add order.placed and order.cancelled event types (SEC-39).
    "ALTER TABLE audit_log_entries DROP CONSTRAINT audit_log_entries_event_type_check",
    """
    ALTER TABLE audit_log_entries ADD CONSTRAINT audit_log_entries_event_type_check
        CHECK (event_type IN (
            'message.pseudonymized', 'suggestion.part_completed', 'intent.overridden',
            'reply_proposal.submitted', 'reply.sent', 'decision.recorded', 'ticket.escalated',
            'account.role_changed', 'account.status_changed', 'account.created',
            'account.password_changed', 'account.password_reset',
            'order.placed', 'order.cancelled'
        ))
    """,
    # Guarded self-cancellation trigger: supportiq_app may only transition eligible
    # processing orders (`can_cancel = true`) to cancelled (`can_cancel = false`).
    """
    CREATE FUNCTION reject_disallowed_order_update() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NOT pg_catalog.pg_has_role(
            (SELECT relowner FROM pg_catalog.pg_class WHERE oid = TG_RELID), 'USAGE'
        ) AND NOT (
            OLD.order_status = 'processing'
            AND OLD.can_cancel
            AND NEW.order_status = 'cancelled'
            AND NEW.can_cancel IS FALSE
        ) THEN
            RAISE EXCEPTION 'only an eligible processing order can be cancelled'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END
    $$
    """,
    """
    CREATE TRIGGER orders_status_follows_demo_cancellation
        BEFORE UPDATE ON orders
        FOR EACH ROW EXECUTE FUNCTION reject_disallowed_order_update()
    """,
    # Narrow runtime privileges for supportiq_app.
    "GRANT SELECT ON product_source_aliases, shipment_events TO supportiq_app",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON cart_items TO supportiq_app",
    "GRANT INSERT ON orders, order_lines, shipments TO supportiq_app",
    "GRANT UPDATE (order_status, can_cancel) ON orders TO supportiq_app",
)

_DOWNGRADE = (
    "REVOKE UPDATE (order_status, can_cancel) ON orders FROM supportiq_app",
    "REVOKE INSERT ON orders, order_lines, shipments FROM supportiq_app",
    "REVOKE SELECT, INSERT, UPDATE, DELETE ON cart_items FROM supportiq_app",
    "REVOKE SELECT ON product_source_aliases, shipment_events FROM supportiq_app",
    "DROP TRIGGER orders_status_follows_demo_cancellation ON orders",
    "DROP FUNCTION reject_disallowed_order_update()",
    "ALTER TABLE audit_log_entries DROP CONSTRAINT audit_log_entries_event_type_check",
    """
    ALTER TABLE audit_log_entries ADD CONSTRAINT audit_log_entries_event_type_check
        CHECK (event_type IN (
            'message.pseudonymized', 'suggestion.part_completed', 'intent.overridden',
            'reply_proposal.submitted', 'reply.sent', 'decision.recorded', 'ticket.escalated',
            'account.role_changed', 'account.status_changed', 'account.created',
            'account.password_changed', 'account.password_reset'
        )) NOT VALID
    """,
    "ALTER TABLE refunds DROP CONSTRAINT refunds_refund_status_check",
    """
    ALTER TABLE refunds
        DROP COLUMN expected_refund_time_note,
        DROP COLUMN destination,
        ADD CONSTRAINT refunds_refund_status_check CHECK (
            refund_status IN ('requested', 'under_review', 'approved', 'rejected', 'paid')
        ) NOT VALID
    """,
    "DROP INDEX shipment_events_by_shipment",
    "DROP TABLE shipment_events",
    """
    ALTER TABLE shipments
        DROP COLUMN estimated_delivery_note,
        DROP COLUMN carrier,
        ALTER COLUMN tracking_code SET NOT NULL
    """,
    """
    ALTER TABLE order_lines
        DROP COLUMN unit_price_minor,
        DROP COLUMN source_product_id
    """,
    "ALTER TABLE orders DROP CONSTRAINT orders_order_status_check",
    """
    ALTER TABLE orders
        DROP COLUMN source_kind,
        DROP COLUMN recipient_phone,
        DROP COLUMN recipient_name,
        DROP COLUMN source_customer_code,
        DROP COLUMN warranty_expiry_date,
        DROP COLUMN is_warranty_active,
        DROP COLUMN return_deadline_note,
        DROP COLUMN is_eligible_for_return,
        DROP COLUMN cancel_note,
        DROP COLUMN can_cancel,
        DROP COLUMN payment_reconciliation_note,
        DROP COLUMN payment_status,
        DROP COLUMN payment_method,
        ALTER COLUMN transaction_id SET NOT NULL,
        ALTER COLUMN shipping_address SET NOT NULL,
        ADD CONSTRAINT orders_order_status_check CHECK (
            order_status IN ('placed', 'processing', 'shipped', 'delivered', 'cancelled')
        ) NOT VALID
    """,
    "DROP INDEX cart_items_by_customer",
    "DROP TABLE cart_items",
    "ALTER TABLE customers DROP COLUMN external_customer_code",
    "DROP TABLE product_source_aliases",
    """
    ALTER TABLE products
        DROP CONSTRAINT products_image_path_check,
        DROP CONSTRAINT products_slug_check,
        DROP CONSTRAINT products_slug_key,
        DROP COLUMN is_active,
        DROP COLUMN image_path,
        DROP COLUMN slug
    """,
)


def upgrade() -> None:
    """Apply the redesigned commerce schema, cart table, privileges, and cancellation guard."""
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    """Revert the `r0004` schema changes while keeping pre-existing audit entries valid."""
    for statement in _DOWNGRADE:
        op.execute(statement)
