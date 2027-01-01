"""The monthly restore test's checks on a copy (item 90, D-206; `app/db/copy_checks.py`), against real PostgreSQL.

Two scratch databases stand in for production and its restored copy:
"production" is migrated to head by the real release step
(`python -m app.db.prepare`, in a process of its own, as the migration task
runs it) and seeded; each test's "copy" is made from it with `CREATE
DATABASE ... TEMPLATE`, which copies it byte for byte, as a restore does.
Both are read as a throwaway app login made by the real `ensure_app_login`,
and both are dropped afterwards, so the shared database is never touched.

A faithful copy passes; each check is then broken on purpose in the copy and
seen to fail by name, in a latest-moment month and, where the rule differs,
in a random-moment one (D2). A random-moment copy behind the image's head
has its rights and pgvector results noted, never failed on, while one at
the head is held to them (decision D). Production is read through a
read-only connection, shown refusing a write (decision C). Every table is
classified for the 1% rule (D1). Every statement is cut to the run's time.
The pure rules beside them are tested at their edges.
"""

import ast
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.deadline import Deadline, DeadlinePassed
from app.db import copy_checks, restore_check
from app.db.copy_checks import (
    SETTLE,
    Findings,
    connect_options,
    count_problem,
    database_findings,
    expected_rights,
    image_heads,
    image_revisions,
    version_at_least,
)
from app.db.restore_check import setting_problems, target_problems
from app.db.restore_copy import Copy
from app.db.roles import ensure_app_login
from app.modules.admin.models.admin_action import AdminAction
from app.modules.me import account_deletion_registry as deletion_registry
from app.modules.safety.takedown_models import Takedown
from tests.factories import create_account
from tests.modules.test_app_role import KEPT, SEALED
from tests.owner import owner_engine

ROOT = Path(__file__).resolve().parents[1]
CREATORS = 20
RESTORED_AT = datetime.now(UTC) + timedelta(hours=1)
# D1: every table, by whether a row of it can be deleted. "sealed": nothing
# may change it (item 97's SEALED); "kept": the app's login holds no DELETE
# on it (takedowns, item 52; the one migration-version row); "deletes": the
# login may delete its rows, so production may since hold far fewer than the
# copy and only the lower bound applies. A table not listed here fails
# test_every_table_is_classified_for_the_one_percent_rule.
CLASSES = {
    "sealed": {
        "admin_action",
        "deal_feedback",
        "deal_note",
        "deal_record_checkpoint",
        "deal_record_entry",
        "deal_record_timestamp",
        "dispute_event",
        "payment_reference_correction",
        "payment_sent_again",
    },
    "kept": {"alembic_version", "takedown"},
    "deletes": {
        "account",
        "account_attribution",
        "account_block",
        "account_phone_change",
        "account_return",
        "account_return_alert",
        "agent_token",
        "application",
        "auth_session",
        "barter_shipment",
        "brand",
        "brand_domain",
        "brand_handover",
        "brand_handover_offer",
        "brand_invite",
        "brand_member",
        "campaign",
        "campaign_alert",
        "campaign_alert_send",
        "campaign_brief_draft",
        "campaign_deliverable",
        "campaign_embedding",
        "city_rate_report",
        "connected_account",
        "connection_attempt",
        "content_draft",
        "creator",
        "creator_channel",
        "creator_embedding",
        "creator_list",
        "creator_list_entry",
        "creator_package",
        "creator_upi",
        "creator_upi_change",
        "data_export",
        "deal_memo",
        "deliverable_proof",
        "device_token",
        "direct_offer",
        "direct_offer_code",
        "dispute",
        "invite_code",
        "memo_deliverable",
        "notification",
        "notification_delivery",
        "notification_preference",
        "otp_challenge",
        "passkey",
        "passkey_challenge",
        "passkey_reset",
        "recovery_code",
        "payment_status",
        "platform_deletion_request",
        "proof_file",
        "proof_file_reading",
        "push_subscription",
        "quote_offer",
        "report",
        "step_up_challenge",
        "totp_factor",
    },
}


def owner_url(database: str) -> str:
    return (
        make_url(owner_engine.url)
        .set(database=database)
        .render_as_string(hide_password=False)
    )


def as_owner(database: str) -> Engine:
    return create_engine(owner_url(database), poolclass=NullPool)


def server_statement(statement: str) -> None:
    """CREATE and DROP DATABASE refuse to run inside a transaction."""
    with owner_engine.connect().execution_options(
        isolation_level="AUTOCOMMIT"
    ) as connection:
        connection.execute(text(statement))


@pytest.fixture(scope="module")
def production() -> Iterator[str]:
    name = f"restore_check_prod_{secrets.token_hex(4)}"
    server_statement(f'CREATE DATABASE "{name}"')
    try:
        env = {**os.environ, "DATABASE_URL": owner_url(name)}
        env.pop("APP_DATABASE_PASSWORD", None)
        # The release step itself, in its own process, so Alembic's logging
        # setup never reaches this one's.
        subprocess.run(
            [sys.executable, "-m", "app.db.prepare"], cwd=ROOT, env=env, check=True
        )
        seeding = as_owner(name)
        with Session(seeding) as db:
            for _ in range(CREATORS):
                create_account(db, "creator")
            admin = create_account(db, "admin")
            for note in ("first", "second", "third"):
                db.add(
                    AdminAction(
                        admin_account_id=admin.id, action="view_account", note=note
                    )
                )
            db.commit()
        seeding.dispose()
        yield name
    finally:
        server_statement(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture(scope="module")
def login() -> Iterator[tuple[str, str]]:
    name = f"restore_check_login_{secrets.token_hex(4)}"
    password = secrets.token_hex(20)
    with owner_engine.begin() as connection:
        ensure_app_login(connection, password, login=name)
    try:
        yield name, password
    finally:
        with owner_engine.begin() as connection:
            connection.execute(text(f"DROP ROLE {name}"))


@pytest.fixture
def copy(production) -> Iterator[str]:
    name = f"restore_check_copy_{secrets.token_hex(4)}"
    server_statement(f'CREATE DATABASE "{name}" TEMPLATE "{production}"')
    try:
        yield name
    finally:
        server_statement(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def empty() -> Iterator[str]:
    """A database with no table at all, as a restore gone wrong could leave."""
    name = f"restore_check_empty_{secrets.token_hex(4)}"
    server_statement(f'CREATE DATABASE "{name}" TEMPLATE template0')
    try:
        yield name
    finally:
        server_statement(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def as_login(login: tuple[str, str], database: str) -> str:
    user, password = login
    return (
        make_url(owner_engine.url)
        .set(username=user, password=password, database=database)
        .render_as_string(hide_password=False)
    )


def findings(
    production: str,
    copy: str,
    login: tuple[str, str],
    *,
    latest: bool = True,
    deadline: Deadline | None = None,
    copy_login: tuple[str, str] | None = None,
) -> Findings:
    return database_findings(
        as_login(login, production),
        as_login(copy_login or login, copy),
        cutoff=RESTORED_AT - SETTLE,
        heads=image_heads(),
        revisions=image_revisions(),
        latest=latest,
        deadline=deadline or Deadline(600),
    )


def problems(
    production: str,
    copy: str,
    login: tuple[str, str],
    **options: object,
) -> list[str]:
    """What fails the run; a check that passes notes nothing either, unless a test says so."""
    found = findings(production, copy, login, **options)  # type: ignore[arg-type]
    return found.problems


def break_copy(copy: str, *statements: str) -> None:
    engine = as_owner(copy)
    try:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))
    finally:
        engine.dispose()


def add_accounts(copy: str, count: int, **fields: object) -> None:
    engine = as_owner(copy)
    try:
        with Session(engine) as db:
            for _ in range(count):
                create_account(db, "creator", **fields)
            db.commit()
    finally:
        engine.dispose()


def older_revision() -> tuple[str, str]:
    (head,) = image_heads()
    script = copy_checks.ScriptDirectory.from_config(copy_checks.alembic_config())
    older = script.get_revision(head).down_revision
    assert isinstance(older, str)
    return head, older


class Stepped:
    """A monotonic clock that moves `step` seconds each time it is read."""

    def __init__(self, step: float) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        found = self.now
        self.now += self.step
        return found


# --- against real copies ------------------------------------------------------------------


def test_a_faithful_copy_passes_every_check(production, copy, login):
    assert findings(production, copy, login) == Findings(problems=[], noted=[])
    assert findings(production, copy, login, latest=False) == Findings([], [])


def test_a_copy_at_an_older_migration_fails_in_a_latest_moment_month(
    production, copy, login
):
    head, older = older_revision()
    break_copy(copy, f"UPDATE alembic_version SET version_num = '{older}'")  # noqa: S608 - a revision id from the scripts

    assert problems(production, copy, login) == [
        f"migration: copy at {older}, image at {head}"
    ]


def test_a_copy_at_an_older_migration_passes_in_a_random_moment_month(
    production, copy, login
):
    _, older = older_revision()
    break_copy(copy, f"UPDATE alembic_version SET version_num = '{older}'")  # noqa: S608 - a revision id from the scripts

    assert problems(production, copy, login, latest=False) == []


def test_a_copy_at_a_revision_this_image_never_had_fails_in_any_month(
    production, copy, login
):
    break_copy(copy, "UPDATE alembic_version SET version_num = 'deadbeef0000'")

    assert problems(production, copy, login, latest=False) == [
        "migration: copy at deadbeef0000, not a revision of this image"
    ]


def test_a_copy_without_pgvector_fails(production, copy, login):
    break_copy(copy, "DROP EXTENSION vector CASCADE")

    assert "pgvector: not installed" in problems(production, copy, login)


def test_a_copy_without_dbos_schema_fails(production, copy, login):
    break_copy(copy, "DROP SCHEMA dbos CASCADE")

    assert problems(production, copy, login) == ["dbos: schema missing"]


@pytest.mark.parametrize("latest", [True, False], ids=["latest", "random"])
@pytest.mark.parametrize(
    "change",
    [
        "UPDATE admin_action SET note = 'rewritten'"
        " WHERE id = (SELECT id FROM admin_action ORDER BY id LIMIT 1)",
        "DELETE FROM admin_action WHERE id = (SELECT id FROM admin_action ORDER BY id LIMIT 1)",
    ],
    ids=["altered", "removed"],
)
def test_a_sealed_row_altered_or_removed_fails(production, copy, login, change, latest):
    break_copy(
        copy,
        "ALTER TABLE admin_action DISABLE TRIGGER USER",
        change,
        "ALTER TABLE admin_action ENABLE TRIGGER USER",
    )

    assert problems(production, copy, login, latest=latest) == [
        "sealed: admin_action differs from production"
    ]


def test_sealed_rows_in_another_order_on_disk_still_match(production, copy, login):
    """The first row deleted and put back, so it is read last; the hashes are sorted."""
    break_copy(
        copy,
        "CREATE TEMP TABLE kept AS SELECT * FROM admin_action"
        " WHERE id = (SELECT id FROM admin_action ORDER BY ctid LIMIT 1)",
        "ALTER TABLE admin_action DISABLE TRIGGER USER",
        "DELETE FROM admin_action WHERE id = (SELECT id FROM kept)",
        "INSERT INTO admin_action SELECT * FROM kept",
        "ALTER TABLE admin_action ENABLE TRIGGER USER",
    )

    assert problems(production, copy, login) == []


def test_a_sealed_row_production_made_after_the_cut_off_is_not_compared(
    production, copy, login
):
    later = as_owner(production)
    try:
        with later.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO admin_action (admin_account_id, action, note, created_at)"
                    " SELECT admin_account_id, action, 'later', :at FROM admin_action LIMIT 1"
                ),
                {"at": RESTORED_AT + timedelta(days=1)},
            )
    finally:
        later.dispose()

    assert problems(production, copy, login) == []


def test_a_sealed_column_the_copy_lacks_fails_only_in_a_latest_moment_month(
    production, copy, login
):
    """A random-moment copy may predate a column; the hash covers the columns both hold."""
    break_copy(copy, "ALTER TABLE admin_action DROP COLUMN note")

    assert problems(production, copy, login) == [
        "sealed: admin_action has other columns than production"
    ]
    assert problems(production, copy, login, latest=False) == []


def test_rows_lost_in_the_copy_fail(production, copy, login):
    break_copy(
        copy,
        "DELETE FROM account WHERE id = (SELECT id FROM account WHERE role = 'creator' ORDER BY id LIMIT 1)",
    )

    assert problems(production, copy, login) == [
        f"rows: account has {CREATORS} in the copy, {CREATORS + 1} in production"
    ]


def test_more_rows_than_production_pass_where_rows_are_deleted(production, copy, login):
    """D1: production may have deleted any number of accounts' rows since."""
    add_accounts(copy, 5)

    assert problems(production, copy, login) == []


def test_over_one_percent_more_rows_fail_where_nothing_is_deleted(
    production, copy, login
):
    engine = as_owner(copy)
    try:
        with Session(engine) as db:
            owner = create_account(db, "admin")
            moment = datetime.now(UTC)
            db.add(
                Takedown(
                    subject_kind="brand",
                    subject_id=owner.id,
                    owner_account_id=owner.id,
                    basis="court_order",
                    issued_by="Madras High Court",
                    order_reference="WP 1234 of 2026",
                    reference_sealed=False,
                    preserved={},
                    withheld_at=moment,
                    withheld_by_account_id=owner.id,
                    received_at=moment,
                    due_at=moment + timedelta(hours=3),
                )
            )
            db.commit()
    finally:
        engine.dispose()

    assert problems(production, copy, login) == [
        "rows: takedown has 1 in the copy, over 1% more than 0"
    ]


def test_rows_made_after_the_cut_off_are_not_compared(production, copy, login):
    break_copy(
        copy,
        "DELETE FROM account WHERE id = (SELECT id FROM account WHERE role = 'creator' ORDER BY id LIMIT 1)",
    )
    add_accounts(copy, 1, created_at=RESTORED_AT)

    assert problems(production, copy, login) == [
        f"rows: account has {CREATORS} in the copy, {CREATORS + 1} in production"
    ]


@pytest.mark.parametrize(
    ("latest", "found"),
    [(True, ["rows: creator_embedding missing from the copy"]), (False, [])],
    ids=["latest", "random"],
)
def test_a_table_missing_from_the_copy_fails_only_in_a_latest_moment_month(
    production, copy, login, latest, found
):
    break_copy(copy, "DROP TABLE creator_embedding")

    assert problems(production, copy, login, latest=latest) == found


@pytest.mark.parametrize(
    "change",
    [
        "REVOKE INSERT ON campaign FROM app_writer",
        "GRANT TRUNCATE ON campaign TO app_writer",
    ],
    ids=["narrowed", "widened"],
)
def test_the_login_s_rights_changed_fail(production, copy, login, change):
    break_copy(copy, change)

    assert problems(production, copy, login) == [
        "rights: campaign grants the wrong rights"
    ]


@pytest.mark.parametrize(
    ("change", "noted"),
    [
        (
            "REVOKE INSERT ON campaign FROM app_writer",
            ["rights: campaign grants the wrong rights"],
        ),
        ("DROP EXTENSION vector CASCADE", ["pgvector: not installed"]),
    ],
    ids=["rights", "pgvector"],
)
def test_a_random_moment_copy_behind_the_head_notes_rights_and_pgvector_without_failing(
    production, copy, login, change, noted
):
    """Decision D: a migration since the copy's moment may have changed either."""
    _, older = older_revision()
    break_copy(copy, f"UPDATE alembic_version SET version_num = '{older}'", change)  # noqa: S608 - a revision id from the scripts

    assert findings(production, copy, login, latest=False) == Findings(
        problems=[], noted=noted
    )


@pytest.mark.parametrize("latest", [True, False], ids=["latest", "random"])
def test_a_copy_at_the_head_fails_on_its_rights_in_either_month(
    production, copy, login, latest
):
    break_copy(copy, "REVOKE INSERT ON campaign FROM app_writer")

    assert findings(production, copy, login, latest=latest) == Findings(
        problems=["rights: campaign grants the wrong rights"], noted=[]
    )


def test_a_latest_moment_copy_behind_the_head_fails_on_both(production, copy, login):
    head, older = older_revision()
    break_copy(
        copy,
        f"UPDATE alembic_version SET version_num = '{older}'",  # noqa: S608 - a revision id from the scripts
        "REVOKE INSERT ON campaign FROM app_writer",
    )

    assert findings(production, copy, login) == Findings(
        problems=[
            f"migration: copy at {older}, image at {head}",
            "rights: campaign grants the wrong rights",
        ],
        noted=[],
    )


def test_a_login_with_powers_of_its_own_fails(production, copy, login):
    with owner_engine.begin() as connection:
        connection.execute(text(f"ALTER ROLE {login[0]} CREATEDB"))
    try:
        found = problems(production, copy, login)
    finally:
        with owner_engine.begin() as connection:
            connection.execute(text(f"ALTER ROLE {login[0]} NOCREATEDB"))

    assert found == ["rights: the login has powers of its own or is not app_writer"]


@pytest.mark.parametrize(
    ("latest", "found"),
    [
        (True, ["database: the copy refused the app's login"]),
        (
            False,
            [
                "database: the copy refused the app's login. This copy is of a random"
                " moment, so it keeps the password from then: if APP_DATABASE_PASSWORD"
                " was changed after the restore moment, this is that known case;"
                " otherwise the restore is broken"
            ],
        ),
    ],
    ids=["latest", "random"],
)
def test_a_copy_that_refuses_the_login_s_password_fails_and_names_the_known_case(
    production, copy, login, latest, found
):
    old_password = (login[0], secrets.token_hex(20))

    assert (
        problems(production, copy, login, latest=latest, copy_login=old_password) == found
    )


def test_a_copy_with_no_table_fails_its_rights_by_name(empty):
    engine = as_owner(empty)
    try:
        with engine.connect() as connection:
            found = copy_checks.rights_problems(connection, Deadline(600))
    finally:
        engine.dispose()

    assert "rights: no table found" in found


def test_a_production_with_no_table_fails_its_rows_by_name(empty):
    """Compared with nothing, every copy would pass: an empty side is itself a failure."""
    engine = as_owner(empty)
    try:
        with engine.connect() as connection:
            found = copy_checks.row_problems(
                connection,
                connection,
                cutoff=RESTORED_AT - SETTLE,
                latest=True,
                deadline=Deadline(600),
            )
    finally:
        engine.dispose()

    assert found == ["rows: no table found in production"]


def test_a_database_fault_that_is_not_the_time_limit_is_raised_as_itself(
    production, login, monkeypatch
):
    """Only PostgreSQL's 57014 reads as the time limit; a lost server stays a fault."""

    def lost(production_side, copy_side, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("server closed the connection"))

    monkeypatch.setattr(copy_checks, "copy_findings", lost)

    with pytest.raises(OperationalError):
        findings(production, production, login)


def test_a_copy_that_cannot_be_reached_otherwise_says_so(production, login):
    assert problems(production, "restore_check_no_such_copy", login, latest=False) == [
        "database: could not connect to the copy (OperationalError)"
    ]


def test_a_production_that_cannot_be_reached_says_so_by_name(production, copy, login):
    """Review 4, finding 14: never the bare "database: OperationalError"."""
    assert problems("restore_check_no_such_production", copy, login) == [
        "database: could not connect to production (OperationalError)"
    ]


# --- the pre-flight, before any copy is made (review 4, finding 5) ------------------------------


def test_the_pre_flight_passes_on_a_production_the_login_can_read(production, login):
    assert copy_checks.production_problem(as_login(login, production)) is None


def test_the_pre_flight_opens_production_read_only_within_ten_seconds(
    production, login, monkeypatch
):
    opened: list[dict[str, object]] = []
    real = copy_checks.create_engine

    def watched(url, **kwargs):
        opened.append(kwargs["connect_args"])
        return real(url, **kwargs)

    monkeypatch.setattr(copy_checks, "create_engine", watched)

    assert copy_checks.production_problem(as_login(login, production)) is None
    assert opened == [connect_options(10_000, read_only=True)]


def test_the_pre_flight_names_a_production_it_cannot_reach(login):
    found = copy_checks.production_problem(
        as_login(login, "restore_check_no_such_production")
    )

    assert found == "database: could not connect to production (OperationalError)"


def test_the_pre_flight_names_a_url_that_is_not_one_without_quoting_it():
    found = copy_checks.production_problem("secret-password-not-a-url")

    assert found == "database: DATABASE_URL is not a database URL (ArgumentError)"


# --- the run's time limit, statement by statement ---------------------------------------------


def test_the_checks_stop_once_the_run_s_time_is_spent(production, copy, login):
    """Each read of the clock moves it 60 s: the limit passes between statements."""
    with pytest.raises(DeadlinePassed):
        problems(production, copy, login, deadline=Deadline(600, Stepped(60)))


def test_each_statement_is_cut_to_the_time_left(production):
    engine = as_owner(production)
    try:
        with engine.connect() as connection:
            found = copy_checks._run(
                connection,
                Deadline(2.5, lambda: 0.0),
                "SELECT current_setting('statement_timeout')",
            ).scalar()
    finally:
        engine.dispose()

    assert found == "2500ms"


class Recorded:
    """A connection that keeps each statement's parameters and runs nothing."""

    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []

    def execute(self, statement: object, params: dict[str, object]) -> None:
        self.sent.append(params)


def reads(*moments: float):
    """A monotonic clock answering each moment in turn."""
    queue = list(moments)
    return lambda: queue.pop(0)


def test_the_limit_reads_the_clock_once_and_is_never_zero():
    """Read twice, time could run out between the reads: a limit of 0, no limit at all.

    The deadline is made at 0 with 1 s, then read at 0.9995 s and 1 s: a
    second read would find nothing left and set 0.
    """
    connection = Recorded()

    copy_checks._limit(connection, Deadline(1.0, reads(0.0, 0.9995, 1.0)), "a step")  # type: ignore[arg-type]

    assert connection.sent == [{"limit": "1"}]


def test_no_time_left_is_the_time_limit_before_any_statement_is_sent():
    connection = Recorded()

    with pytest.raises(DeadlinePassed, match="a step"):
        copy_checks._limit(connection, Deadline(1.0, reads(0.0, 1.0)), "a step")  # type: ignore[arg-type]

    assert connection.sent == []


def test_a_statement_the_limit_cuts_reads_as_the_time_limit(
    production, copy, login, monkeypatch
):
    def slow(connection, deadline):
        copy_checks._run(connection, deadline, "SELECT pg_sleep(30)")
        return []

    monkeypatch.setattr(copy_checks, "pgvector_problems", slow)

    with pytest.raises(DeadlinePassed):
        problems(production, copy, login, deadline=Deadline(3))


# --- production read-only (decision C) ---------------------------------------------------


def test_production_is_read_through_a_connection_that_refuses_every_write(
    production, copy, login, monkeypatch
):
    seen: dict[str, object] = {}

    def write_on_both(production_side, copy_side, **kwargs):
        seen["production"] = production_side.execute(
            text("SHOW default_transaction_read_only")
        ).scalar()
        seen["copy"] = copy_side.execute(
            text("SHOW default_transaction_read_only")
        ).scalar()
        try:
            production_side.execute(text("CREATE TEMP TABLE restore_check_probe (i int)"))
        except DBAPIError as refused:
            seen["refused"] = getattr(refused.orig, "sqlstate", None)
        return []

    monkeypatch.setattr(copy_checks, "row_problems", write_on_both)

    assert problems(production, copy, login) == []
    # 25006: read_only_sql_transaction, PostgreSQL's refusal of a write.
    assert seen == {"production": "on", "copy": "off", "refused": "25006"}


def test_only_production_s_options_make_it_read_only():
    assert connect_options(2500, read_only=True) == {
        "options": "-c statement_timeout=2500 -c default_transaction_read_only=on",
        "connect_timeout": 10,
    }
    assert connect_options(2500, read_only=False) == {
        "options": "-c statement_timeout=2500",
        "connect_timeout": 10,
    }


# --- every table classified (D1) --------------------------------------------------------------


def test_every_table_is_classified_for_the_one_percent_rule(production):
    engine = as_owner(production)
    try:
        with engine.connect() as connection:
            tables = set(
                connection.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                ).scalars()
            )
    finally:
        engine.dispose()
    classified = set().union(*CLASSES.values())

    assert len(tables) >= 50
    assert tables == classified, (tables - classified, classified - tables)
    for kind, names in CLASSES.items():
        for table in names:
            deletes = expected_rights(table)[3]
            assert deletes is (kind == "deletes"), table
            assert (table not in copy_checks.NEVER_DELETED) is (kind == "deletes"), table


def test_the_tables_classified_are_71_by_kind():
    """D-206 point 2 counted 61: 7 sealed, 2 kept, 52 that delete; D-235 adds
    `direct_offer_code`, whose rows the app deletes, and D-250 `brand_handover`: 54;
    D-251 `brand_handover_offer`: 55; D-254 `push_subscription` and
    `notification_delivery`: 57; AU1 `account_return`, its alerts and
    `recovery_code`: 60; D-261 `payment_reference_correction`, sealed: 8; D-271
    `payment_sent_again`, sealed: 9."""
    assert {kind: len(names) for kind, names in CLASSES.items()} == {
        "sealed": 9,
        "kept": 2,
        "deletes": 60,
    }


def never_deleted_settings() -> set[str]:
    """The retention settings whose kind holds a table D1 says nothing deletes from."""
    return {
        kind.setting
        for kind in deletion_registry.KEPT
        if kind.tables & copy_checks.NEVER_DELETED
    }


def test_no_retention_purge_reads_a_setting_over_a_never_deleted_table():
    """D1 against the deletion registry (review 4, finding 6).

    The 1% upper bound holds only while nothing deletes from the sealed and
    kept tables. The registry declares how long each kind is kept after an
    account goes, and five kinds hold such a table; a purge reading one of
    those periods would delete from them. So the five settings, and
    `kept_for_days`, which reads any of them, may be read only where they
    are declared (the settings, the registry) and shown (the deletion page's
    router); a purge built elsewhere fails here until D1 is decided again.
    The scan reads the code's structure, not its text, so a field merely
    named `kept_for_days` (the deletion page's response model) reads nothing,
    while every reach for the period does: `kind.kept_for_days`, called or
    passed on; `getattr(kind, "kept_for_days")`; and `kind.setting`, the
    name of the period's setting (review 5, finding 5). The database grant
    is the lock behind it: the app's login cannot delete from these tables
    (`tests/modules/test_app_role.py`).
    """
    guarded = never_deleted_settings()
    assert guarded == {
        "retention_deal_record_days",
        # Corrected references (D-261).
        "retention_payment_record_days",
        "retention_dispute_days",
        "retention_takedown_days",
        "retention_admin_log_days",
    }
    allowed = {
        "app/core/config.py",
        "app/modules/me/account_deletion_registry.py",
        "app/modules/me/account_deletion_router.py",
    }
    readers: dict[str, set[str]] = {}
    for path in (ROOT / "app").rglob("*.py"):
        name = path.relative_to(ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        found = {word for word in guarded if word in source}
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Attribute) and node.attr in {
                "kept_for_days",
                "setting",
            }:
                found.add(node.attr)
            elif isinstance(node, ast.Constant) and node.value == "kept_for_days":
                found.add("kept_for_days")
        if found:
            readers[name] = found
    assert set(readers) <= allowed, {k: v for k, v in readers.items() if k not in allowed}
    # The scan finds what it is looking for, so an empty pass proves something.
    assert readers["app/core/config.py"] >= guarded
    assert "kept_for_days" in readers["app/modules/me/account_deletion_router.py"]


# --- the pure rules -------------------------------------------------------------------------


def test_the_sealed_and_kept_tables_are_item_97_s():
    assert copy_checks.SEALED == SEALED
    assert copy_checks.KEPT == KEPT


def test_each_table_kind_has_its_own_rights():
    assert expected_rights("alembic_version") == (True,) + (False,) * 6
    assert expected_rights("deal_note") == (True, True) + (False,) * 5
    assert expected_rights("takedown") == (True, True, True) + (False,) * 4
    assert expected_rights("campaign") == (True,) * 4 + (False,) * 3


@pytest.mark.parametrize(
    ("found", "ok"),
    [
        ("0.8.2", True),
        ("0.8.6", True),
        ("0.10.0", True),
        ("1.0", True),
        ("0.8.1", False),
        ("0.8", False),
        ("0.7.9", False),
        ("0.8.x", False),
    ],
)
def test_pgvector_must_be_0_8_2_or_later(found, ok):
    assert version_at_least(found, (0, 8, 2)) is ok


@pytest.mark.parametrize(
    ("production", "copy", "deletes", "problem"),
    [
        (0, 0, False, None),
        (100, 100, False, None),
        (100, 101, False, None),
        (100, 102, False, "rows: t has 102 in the copy, over 1% more than 100"),
        (0, 1, False, "rows: t has 1 in the copy, over 1% more than 0"),
        (100, 99, False, "rows: t has 99 in the copy, 100 in production"),
        (100, 500, True, None),
        (0, 1, True, None),
        (100, 99, True, "rows: t has 99 in the copy, 100 in production"),
    ],
)
def test_the_copy_holds_production_s_rows_and_at_most_one_percent_more_where_kept(
    production, copy, deletes, problem
):
    assert count_problem("t", production, copy, deletes=deletes) == problem


def made(**overrides: object) -> Copy:
    fields: dict[str, object] = {
        "identifier": "nicheconnect-production-restore-check-20261201-0230-0a1b",
        "host": "copy.internal",
        "port": 5432,
        "public": False,
        "encrypted": True,
        "deletion_protection": False,
        "backups_kept_days": 0,
    }
    fields.update(overrides)
    return Copy(**fields)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("override", "problem"),
    [
        ({"public": True}, "copy: publicly accessible"),
        ({"encrypted": False}, "copy: not encrypted"),
        ({"deletion_protection": True}, "copy: deletion protection on"),
        ({"backups_kept_days": 1}, "copy: keeps backups"),
    ],
)
def test_a_copy_that_is_public_unencrypted_protected_or_backed_up_fails(
    override, problem
):
    assert setting_problems(made()) == []
    assert setting_problems(made(**override)) == [problem]


@pytest.mark.parametrize(
    ("rto", "rpo", "found"),
    [
        (timedelta(hours=1), timedelta(minutes=5), []),
        (None, timedelta(minutes=5), []),
        (
            timedelta(hours=1, seconds=1),
            timedelta(0),
            ["target: restore took 3601 s, over 3600"],
        ),
        (
            timedelta(0),
            timedelta(minutes=5, seconds=1),
            ["target: 301 s would be lost, over 300"],
        ),
    ],
)
def test_a_restore_over_an_hour_or_over_five_minutes_lost_fails_once_rpo_counts(
    rto, rpo, found
):
    assert target_problems(rto, rpo, rpo_report_only=False) == found


def test_while_rpo_is_report_only_only_the_restore_time_fails():
    """D3: the first three runs record the loss; a later decision sets its threshold."""
    assert restore_check.RPO_REPORT_ONLY is True
    assert target_problems(timedelta(0), timedelta(minutes=50)) == []
    assert target_problems(timedelta(hours=2), timedelta(minutes=50)) == [
        "target: restore took 7200 s, over 3600"
    ]
