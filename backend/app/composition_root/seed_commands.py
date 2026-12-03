"""The seed and reset commands, run as the owner (backend foundation design, Seed and reset).

The same file and `mock_orders.json` dataset always produce the same rows, IDs, and times,
apart from `password_hash`, which Argon2id salts randomly. Reset empties every backend table
and seeds again in one transaction, so a failure leaves the database as it was.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.accounts import (
    LoginName,
    Password,
    PasswordHash,
    PasswordHasher,
    Role,
)
from app.accounts.adapters.credentials import Argon2Passwords
from app.accounts.adapters.seed import SeedAccount, insert_accounts
from app.commerce.adapters.seed import (
    CatalogSeedSection,
    CommerceSeed,
    MockOrderRecord,
    build_commerce_seed,
    insert_catalog_and_orders,
    insert_customers,
)
from app.composition_root.database_commands import create_owner_engine
from app.composition_root.settings_loading import require_setting
from app.migrations.tables import TRUNCATE_EVERY_TABLE
from app.platform import EventName, EventRecorder, UnexpectedFailureError
from app.platform.adapters.database import begin_transaction
from app.platform.settings import Settings

SEED_FILE = Path("seed/demo-accounts-v2.json")
_MOCK_ORDERS_ADAPTER = TypeAdapter(list[MockOrderRecord])

_SEED_ROWS_EXIST = text(
    "SELECT EXISTS (SELECT FROM customers) OR EXISTS (SELECT FROM accounts) "
    "OR EXISTS (SELECT FROM products) OR EXISTS (SELECT FROM product_source_aliases) "
    "OR EXISTS (SELECT FROM cart_items) OR EXISTS (SELECT FROM orders) "
    "OR EXISTS (SELECT FROM order_lines) OR EXISTS (SELECT FROM shipments) "
    "OR EXISTS (SELECT FROM shipment_events) OR EXISTS (SELECT FROM refunds)"
)


class SeedFileInvalidError(UnexpectedFailureError):
    """A seed input file is missing or does not match its schema."""


class AccountCatalogDocument(BaseModel):
    """The account and canonical product metadata file labeled `synthetic-dev-only`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    label: Literal["synthetic-dev-only"]
    version: str
    accounts: tuple[SeedAccount, ...]
    commerce: CatalogSeedSection


class SeedDocument(BaseModel):
    """The complete resolved seed payload ready to insert."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    label: Literal["synthetic-dev-only"]
    version: str
    accounts: tuple[SeedAccount, ...]
    commerce: CommerceSeed


def resolve_mock_orders_file(mock_orders_file: Path | None = None) -> Path:
    """Locate `data/knowledge/mock_orders.json` in repo clones, containers, or tests."""
    if mock_orders_file is not None:
        return mock_orders_file
    candidates = (
        Path("../data/knowledge/mock_orders.json"),
        Path("/srv/data/knowledge/mock_orders.json"),
        Path(__file__).resolve().parents[3] / "data/knowledge/mock_orders.json",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SeedFileInvalidError


def load_seed_document(seed_file: Path, *, mock_orders_file: Path | None = None) -> SeedDocument:
    """Read and validate `demo-accounts-v2.json` together with `mock_orders.json`."""
    try:
        catalog_doc = AccountCatalogDocument.model_validate(
            json.loads(seed_file.read_text(encoding="utf-8"))
        )
        orders_path = resolve_mock_orders_file(mock_orders_file)
        raw_orders = _MOCK_ORDERS_ADAPTER.validate_json(orders_path.read_text(encoding="utf-8"))
        commerce = build_commerce_seed(catalog_doc.commerce, raw_orders)
    except (OSError, ValueError, ValidationError) as error:
        raise SeedFileInvalidError from error
    return SeedDocument(
        label=catalog_doc.label,
        version=catalog_doc.version,
        accounts=catalog_doc.accounts,
        commerce=commerce,
    )


def seed_passwords(settings: Settings) -> Mapping[Role, Password]:
    """Collect the password of each role, one secret setting per role (ADR-0009, statement 1)."""
    secrets = {
        Role.CUSTOMER: require_setting(settings.seed_password_customer, "seed_password_customer"),
        Role.STAFF: require_setting(settings.seed_password_staff, "seed_password_staff"),
        Role.MANAGER: require_setting(settings.seed_password_manager, "seed_password_manager"),
        Role.ADMIN: require_setting(settings.seed_password_admin, "seed_password_admin"),
    }
    return {role: Password(secret.get_secret_value()) for role, secret in secrets.items()}


async def hash_account_passwords(
    document: SeedDocument, passwords: Mapping[Role, Password]
) -> Mapping[LoginName, PasswordHash]:
    """Hash the password of every account, with a new salt per account."""
    hasher: PasswordHasher = Argon2Passwords()
    return {
        LoginName(account.login_name): await hasher.hash_password(passwords[account.role])
        for account in document.accounts
    }


async def insert_seed(
    connection: AsyncConnection,
    document: SeedDocument,
    password_hashes: Mapping[LoginName, PasswordHash],
) -> None:
    """Insert the seed rows in the order of their foreign keys."""
    await insert_customers(connection, document.commerce)
    await insert_accounts(connection, document.accounts, password_hashes)
    await insert_catalog_and_orders(connection, document.commerce)


async def seed(
    settings: Settings,
    events: EventRecorder,
    *,
    seed_file: Path = SEED_FILE,
    mock_orders_file: Path | None = None,
) -> None:
    """Load the seed files into an empty database, as the owner."""
    document = load_seed_document(seed_file, mock_orders_file=mock_orders_file)
    password_hashes = await hash_account_passwords(document, seed_passwords(settings))
    engine = create_owner_engine(settings)
    try:
        async with begin_transaction(engine) as connection:
            await insert_seed(connection, document, password_hashes)
    finally:
        await engine.dispose()
    events.record(EventName.SEED_LOADED)


async def seed_if_empty(
    settings: Settings,
    events: EventRecorder,
    *,
    seed_file: Path = SEED_FILE,
    mock_orders_file: Path | None = None,
) -> None:
    """Load the seed files as `seed` does, or change nothing when the database is seeded."""
    document = load_seed_document(seed_file, mock_orders_file=mock_orders_file)
    passwords = seed_passwords(settings)
    engine = create_owner_engine(settings)
    try:
        async with begin_transaction(engine) as connection:
            if await connection.scalar(_SEED_ROWS_EXIST):
                events.record(EventName.SEED_SKIPPED)
                return
            password_hashes = await hash_account_passwords(document, passwords)
            await insert_seed(connection, document, password_hashes)
    finally:
        await engine.dispose()
    events.record(EventName.SEED_LOADED)


async def reset(
    settings: Settings,
    events: EventRecorder,
    *,
    seed_file: Path = SEED_FILE,
    mock_orders_file: Path | None = None,
) -> None:
    """Empty every backend table and seed again, in one transaction (SEC-32)."""
    document = load_seed_document(seed_file, mock_orders_file=mock_orders_file)
    password_hashes = await hash_account_passwords(document, seed_passwords(settings))
    engine = create_owner_engine(settings)
    try:
        async with begin_transaction(engine) as connection:
            await connection.execute(text(TRUNCATE_EVERY_TABLE))
            await insert_seed(connection, document, password_hashes)
    finally:
        await engine.dispose()
    events.record(EventName.SEED_RESET)
