"""The seed and reset commands, run as the owner (backend foundation design, Seed and reset).

The same file on the same day always produces the same rows, IDs, and times, apart from
`password_hash`, which Argon2id salts randomly. Every time of the file moves by the whole days
from its scenario day to the day of the load, so a parcel on its way is never overdue in a demo
(ADR-0040, statement 7). Reset empties every backend table and seeds again in one transaction,
so a failure leaves the database as it was.
"""

import json
from collections.abc import Mapping
from datetime import date, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError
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
    CommerceSeed,
    insert_catalog_and_orders,
    insert_customers,
    shift_commerce_times,
)
from app.composition_root.database_commands import create_owner_engine
from app.composition_root.settings_loading import require_setting
from app.migrations.tables import TRUNCATE_EVERY_TABLE
from app.platform import Clock, EventName, EventRecorder, UnexpectedFailureError
from app.platform.adapters.database import begin_transaction
from app.platform.settings import Settings

# Relative to the working directory: `backend/` in a clone, the working directory of the image.
# `seed/make_seed_v2.py` writes it from the shared order file, and `seed/README.md` is its
# dataset manifest (ADR-0040, DATA-09).
SEED_FILE = Path("seed/synthetic-dev-only-v2.json")

# The day that the times of `SEED_FILE` describe, in shop time (ADR-0040, statement 7). The
# load moves every time by the whole days from it to the current day in shop time, so the
# hour of each event, and its place before or after noon, stay as the file has them.
SCENARIO_DAY = date(2026, 10, 21)
SHOP_TIME = timezone(timedelta(hours=7))

# Whether one of the tables that the seed writes holds a row (local run design, Data and
# contracts). The seed writes them in one transaction, so they are all empty or all seeded.
_SEED_ROWS_EXIST = text(
    "SELECT EXISTS (SELECT FROM customers) OR EXISTS (SELECT FROM accounts) "
    "OR EXISTS (SELECT FROM products) OR EXISTS (SELECT FROM orders) "
    "OR EXISTS (SELECT FROM order_lines) OR EXISTS (SELECT FROM shipments) "
    "OR EXISTS (SELECT FROM refunds)"
)


class SeedFileInvalidError(UnexpectedFailureError):
    """The seed file is missing or does not match its format."""


class SeedDocument(BaseModel):
    """The seed file, labeled `synthetic-dev-only` (DATA-03, DATA-04)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    label: Literal["synthetic-dev-only"]
    version: str
    accounts: tuple[SeedAccount, ...]
    commerce: CommerceSeed


def load_seed_document(seed_file: Path) -> SeedDocument:
    """Read and validate the seed file.

    Raises:
        SeedFileInvalidError: The file is missing or invalid.
    """
    try:
        return SeedDocument.model_validate(json.loads(seed_file.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as error:
        raise SeedFileInvalidError from error


def shift_to_day(document: SeedDocument, day: date) -> SeedDocument:
    """Move every time of the seed so that its scenario day becomes `day`.

    Every time moves by the same whole number of days, so the order of the events and the gaps
    between them stay as the file has them (ADR-0040, statement 7).

    Args:
        document: The seed file as it holds its times.
        day: The day of the load, in shop time.

    Returns:
        The seed with every time moved.
    """
    offset = timedelta(days=(day - SCENARIO_DAY).days)
    accounts = tuple(
        account.model_copy(update={"created_at": account.created_at + offset})
        for account in document.accounts
    )
    return document.model_copy(
        update={
            "accounts": accounts,
            "commerce": shift_commerce_times(document.commerce, offset),
        }
    )


def seed_of_today(seed_file: Path, clock: Clock) -> SeedDocument:
    """Read the seed file and move its times to the current day in shop time.

    Raises:
        SeedFileInvalidError: The file is missing or invalid.
    """
    today = clock.now().astimezone(SHOP_TIME).date()
    return shift_to_day(load_seed_document(seed_file), today)


def seed_passwords(settings: Settings) -> Mapping[Role, Password]:
    """Collect the password of each role, one secret setting per role (ADR-0009, statement 1).

    Raises:
        SettingRequiredError: A password setting is absent.
    """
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
    """Hash the password of every account, with a new salt per account.

    The seed uses the same port and adapter as every write that sets a password (ADR-0015).
    """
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
    """Insert the seed rows in the order of their foreign keys.

    Args:
        connection: An owner connection in the transaction of the command.
        document: The seed file.
        password_hashes: The hashes by login name.
    """
    await insert_customers(connection, document.commerce)
    await insert_accounts(connection, document.accounts, password_hashes)
    await insert_catalog_and_orders(connection, document.commerce)


async def seed(
    settings: Settings, events: EventRecorder, clock: Clock, *, seed_file: Path = SEED_FILE
) -> None:
    """Load the seed file into an empty database, as the owner.

    Args:
        settings: The validated settings, with the owner URL and the seed passwords.
        events: Where `seed.loaded` is recorded.
        clock: The clock whose day in shop time the seed times move to.
        seed_file: The seed file.

    Raises:
        SettingRequiredError: A setting that the command needs is absent.
        SeedFileInvalidError: The file is missing or invalid.
        DatabaseOperationError: The database already holds seed rows.
    """
    document = seed_of_today(seed_file, clock)
    password_hashes = await hash_account_passwords(document, seed_passwords(settings))
    engine = create_owner_engine(settings)
    try:
        async with begin_transaction(engine) as connection:
            await insert_seed(connection, document, password_hashes)
    finally:
        await engine.dispose()
    events.record(EventName.SEED_LOADED)


async def seed_if_empty(
    settings: Settings, events: EventRecorder, clock: Clock, *, seed_file: Path = SEED_FILE
) -> None:
    """Load the seed file as `seed` does, or change nothing when the database is seeded.

    The local run calls it at every start, so a second start keeps the data of the first
    (local run design, Data and contracts). The check and the inserts share one transaction,
    and the passwords are hashed only when the seed is loaded.

    Args:
        settings: The validated settings, with the owner URL and the seed passwords.
        events: Where `seed.loaded` or `seed.skipped` is recorded.
        clock: The clock whose day in shop time the seed times move to.
        seed_file: The seed file.

    Raises:
        SettingRequiredError: A setting that the command needs is absent.
        SeedFileInvalidError: The file is missing or invalid.
    """
    document = seed_of_today(seed_file, clock)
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
    settings: Settings, events: EventRecorder, clock: Clock, *, seed_file: Path = SEED_FILE
) -> None:
    """Empty every backend table and seed again, in one transaction (SEC-32).

    Role changes, deactivations, tickets, and audit log entries all return to the seeded state.

    Args:
        settings: The validated settings, with the owner URL and the seed passwords.
        events: Where `seed.reset` is recorded.
        clock: The clock whose day in shop time the seed times move to.
        seed_file: The seed file.

    Raises:
        SettingRequiredError: A setting that the command needs is absent.
        SeedFileInvalidError: The file is missing or invalid.
    """
    document = seed_of_today(seed_file, clock)
    password_hashes = await hash_account_passwords(document, seed_passwords(settings))
    engine = create_owner_engine(settings)
    try:
        async with begin_transaction(engine) as connection:
            await connection.execute(text(TRUNCATE_EVERY_TABLE))
            await insert_seed(connection, document, password_hashes)
    finally:
        await engine.dispose()
    events.record(EventName.SEED_RESET)
