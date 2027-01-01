"""The monthly restore test's checks on a restored copy, against production (item 90, D-206).

`app/db/restore_check.py` runs the test; this file holds only what is checked
on the copy, so each reads in one sitting (one file, one job). Both databases
are read as the app's own login. Production's connection opens with
`default_transaction_read_only=on` (decision C), so a write sent on it is
refused, and only this file's fixed reads are ever sent; that is not a
guard against a deliberate change, since the same login could turn the
setting off, only against a mistake here. Every statement on either side
is cut to the time the run has left.

What is checked: the migration version (this image's head in a latest-moment
month; in a random-moment month a real revision of this image's chain, D2);
pgvector 0.8.2 or later; DBOS's schema; the login holds item 97's rights, no
more and no fewer; each sealed table holds exactly production's rows made up
to 10 minutes before the restore moment (count and md5 over the columns both
sides hold); every other table at least production's rows made by then, and,
for a table nothing deletes from, at most 1% more (D1).

A random-moment copy that is not at this image's head may predate a migration
that changed the login's rights or upgraded pgvector, so for it those two
results are reported, never failed on (decision D, closing D-206 point 9); a
copy at the head is held to them strictly in either month.

Nothing read leaves: problems hold numbers, table names and the names of the
checks, never a row or a hash's input.
"""

import math
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, create_engine, make_url, text
from sqlalchemy.exc import ArgumentError, OperationalError, SQLAlchemyError
from sqlalchemy.pool import NullPool

from app.core.dbos_schema import DBOS_SCHEMA
from app.core.deadline import Deadline, DeadlinePassed
from app.db.alembic_config import alembic_config
from app.db.role_names import APP_WRITER

# Rows made this close to the restore moment may be in production and not
# yet in the copy (a transaction's clock starts before it commits).
SETTLE = timedelta(minutes=10)
# How many more rows the copy may hold than production, for the same rows,
# on a table nothing deletes from (D1).
DRIFT = 0.01
PGVECTOR_FLOOR = (0, 8, 2)
# The eight append-only tables (database.md section 3, item 97's SEALED),
# and the one never deleted from (item 52).
SEALED = frozenset(
    {
        "admin_action",
        "deal_feedback",
        "deal_note",
        "payment_reference_correction",
        "payment_sent_again",
        "deal_record_checkpoint",
        "deal_record_entry",
        "deal_record_timestamp",
        "dispute_event",
    }
)
KEPT = frozenset({"takedown"})
# D1: the tables no path deletes from, where the copy may hold at most 1%
# more than production. Every other table deletes rows (an account's
# erasure, a withdrawn application), so production may hold far fewer than
# the copy and only the lower bound is checked. `alembic_version` is one
# row, changed but never deleted. tests/test_restore_check.py classifies
# every table and fails on one it does not know.
NEVER_DELETED = SEALED | KEPT | frozenset({"alembic_version"})
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
# Each table's moment of making; a table with neither is compared whole.
MADE_AT = ("created_at", "recorded_at")
# PostgreSQL's code for a statement cut by statement_timeout.
QUERY_CANCELED = "57014"
# libpq's words for a refused password; the message is matched, never logged.
PASSWORD_REFUSED = "password authentication failed"  # noqa: S105 - an error message, not a password
# How long a connection may take to open, either database, and how long the
# pre-flight's one statement on production may take.
CONNECT_SECONDS = 10
PREFLIGHT_MS = CONNECT_SECONDS * 1000


@dataclass(frozen=True)
class Findings:
    """What the checks found: problems fail the run; noted results are only reported."""

    problems: list[str]
    noted: list[str] = field(default_factory=list)


# --- pure rules -----------------------------------------------------------------------


def expected_rights(table: str) -> tuple[bool, ...]:
    """Item 97's rights on one table, in PRIVILEGES' order."""
    if table == "alembic_version":
        return (True, False, False, False, False, False, False)
    if table in SEALED:
        return (True, True, False, False, False, False, False)
    if table in KEPT:
        return (True, True, True, False, False, False, False)
    return (True, True, True, True, False, False, False)


def version_at_least(found: str, floor: tuple[int, ...]) -> bool:
    """Whether a dotted version is the floor or later; an unreadable one is not."""
    try:
        parts = tuple(int(part) for part in found.split("."))
    except ValueError:
        return False
    return parts >= floor


def count_problem(table: str, production: int, copy: int, *, deletes: bool) -> str | None:
    """A table's rows made before the cut-off: the copy holds at least production's.

    On a table nothing deletes from it holds at most 1% more (D1); on one
    that deletes rows, production may since have deleted any number.
    """
    if copy < production:
        return f"rows: {table} has {copy} in the copy, {production} in production"
    if not deletes and copy > production * (1 + DRIFT):
        return f"rows: {table} has {copy} in the copy, over 1% more than {production}"
    return None


def migration_problems(
    found: Collection[str],
    *,
    heads: Collection[str],
    revisions: Collection[str],
    latest: bool,
) -> list[str]:
    """The copy's migration version against this image's chain.

    A latest-moment copy must be at this image's head. A random-moment copy
    may predate a migration, so it must only be at a real revision of this
    image's chain (D2).
    """
    named = ", ".join(sorted(found)) or "none"
    if latest:
        if set(found) == set(heads):
            return []
        return [f"migration: copy at {named}, image at {', '.join(sorted(heads))}"]
    if found and set(found) <= set(revisions):
        return []
    return [f"migration: copy at {named}, not a revision of this image"]


def login_problem(error: OperationalError, *, latest: bool) -> str:
    """Why the copy could not be reached as the app's login, naming the one known case.

    A random-moment copy holds the login's password as it was at that
    moment, so a password changed since is refused by design. That is still
    a failure (it is never passed silently): the text says how to tell it
    from a broken restore.
    """
    if PASSWORD_REFUSED not in str(error.orig):
        return f"database: could not connect to the copy ({type(error.orig).__name__})"
    if latest:
        return "database: the copy refused the app's login"
    return (
        "database: the copy refused the app's login. This copy is of a random"
        " moment, so it keeps the password from then: if APP_DATABASE_PASSWORD"
        " was changed after the restore moment, this is that known case;"
        " otherwise the restore is broken"
    )


def production_unreachable(error: SQLAlchemyError) -> str:
    """Production could not be opened: the cause's type only, never its message."""
    cause = getattr(error, "orig", None) or error
    return f"database: could not connect to production ({type(cause).__name__})"


def connect_options(timeout_ms: int, *, read_only: bool) -> dict[str, object]:
    """libpq's options for one side: every statement limited, production read-only.

    `default_transaction_read_only` makes every transaction on that
    connection refuse any write, so a bug in a check can never change
    production (decision C).
    """
    options = f"-c statement_timeout={timeout_ms}"
    if read_only:
        options += " -c default_transaction_read_only=on"
    return {"options": options, "connect_timeout": CONNECT_SECONDS}


def production_problem(production_url: str) -> str | None:
    """The pre-flight, before any copy is made: None when production answers.

    DATABASE_URL is parsed, then production is opened once, read-only, as
    the app's login, and asked `SELECT 1`, the connection and the statement
    each within 10 seconds. A URL that does not parse, or a production that
    cannot be reached, would otherwise fail the checks only after a copy
    had been made and paid for, so the run stops here instead. The problem
    names the error's type only: a URL's own error can quote its password.
    """
    try:
        url = make_url(production_url)
        engine = create_engine(
            url,
            poolclass=NullPool,
            connect_args=connect_options(PREFLIGHT_MS, read_only=True),
        )
    except (ArgumentError, ValueError, ImportError) as error:
        # A bad port is a ValueError and a missing driver an ImportError; each
        # message can quote part of the URL, so only the type is named.
        return f"database: DATABASE_URL is not a database URL ({type(error).__name__})"
    try:
        with engine.connect() as production:
            production.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        return production_unreachable(error)
    finally:
        engine.dispose()
    return None


def image_heads() -> set[str]:
    """The migration heads this image was built with."""
    return set(ScriptDirectory.from_config(alembic_config()).get_heads())


def image_revisions() -> set[str]:
    """Every migration revision in this image's chain, the heads included."""
    script = ScriptDirectory.from_config(alembic_config())
    return {revision.revision for revision in script.walk_revisions()}


# --- statements, each cut to the run's time ----------------------------------------------


def _limit(connection: Connection, deadline: Deadline, doing: str) -> None:
    """Cut the next statement to the time the run has left, or stop if none is left.

    `set_config(..., true)` is SET LOCAL: it lasts to the transaction's end,
    so it is set again before every statement and never outlives the check.
    The clock is read once: read twice, time could run out between the two,
    and the limit would be 0, which PostgreSQL takes as no limit at all.
    Rounded up, so a moment left is at least 1 ms.
    """
    left = deadline.remaining()
    if left <= 0:
        raise DeadlinePassed(doing)
    milliseconds = math.ceil(left * 1000)
    connection.execute(
        text("SELECT set_config('statement_timeout', :limit, true)"),
        {"limit": str(milliseconds)},
    )


def _run(
    connection: Connection,
    deadline: Deadline,
    statement: str,
    params: dict[str, Any] | None = None,
) -> Any:
    """One statement, cut to the time the run has left."""
    _limit(connection, deadline, "a statement")
    return connection.execute(text(statement), params or {})


def copy_heads(copy: Connection, deadline: Deadline) -> set[str]:
    """The copy's migration version, read from its own `alembic_version`."""
    _limit(copy, deadline, "reading the migration version")
    return set(MigrationContext.configure(copy).get_current_heads())


def pgvector_problems(copy: Connection, deadline: Deadline) -> list[str]:
    """pgvector installed at 0.8.2 or later."""
    vector = _run(
        copy, deadline, "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
    ).scalar()
    if vector is None:
        return ["pgvector: not installed"]
    if not version_at_least(vector, PGVECTOR_FLOOR):
        return [f"pgvector: {vector}, older than 0.8.2"]
    return []


def dbos_problems(copy: Connection, deadline: Deadline) -> list[str]:
    """DBOS's own schema present."""
    dbos = _run(
        copy,
        deadline,
        "SELECT 1 FROM pg_namespace WHERE nspname = :schema",
        {"schema": DBOS_SCHEMA},
    ).scalar()
    return ["dbos: schema missing"] if dbos is None else []


def rights_problems(copy: Connection, deadline: Deadline) -> list[str]:
    """The login holds no power of its own, and exactly item 97's rights on every table."""
    problems = []
    powers = _run(
        copy,
        deadline,
        "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls,"
        " pg_has_role(current_user, :writer, 'MEMBER')"
        " FROM pg_roles WHERE rolname = current_user",
        {"writer": APP_WRITER},
    ).one()
    if tuple(powers) != (False, False, False, False, False, True):
        problems.append("rights: the login has powers of its own or is not app_writer")
    checks = ", ".join(
        f"has_table_privilege(current_user, format('public.%I', tablename), '{p}')"
        for p in PRIVILEGES
    )
    rows = _run(
        copy,
        deadline,
        f"SELECT tablename, {checks} FROM pg_tables WHERE schemaname = 'public'",  # noqa: S608 - PRIVILEGES is the fixed tuple above
    ).all()
    if not rows:
        problems.append("rights: no table found")
    for table, *granted in rows:
        if tuple(granted) != expected_rights(table):
            problems.append(f"rights: {table} grants the wrong rights")
    return problems


def _columns(connection: Connection, deadline: Deadline) -> dict[str, list[str]]:
    """Every public table's columns, in their order."""
    rows = _run(
        connection,
        deadline,
        "SELECT table_name, column_name FROM information_schema.columns"
        " WHERE table_schema = 'public' ORDER BY table_name, ordinal_position",
    ).all()
    found: dict[str, list[str]] = {}
    for table, column in rows:
        found.setdefault(table, []).append(column)
    return found


def _made_at(columns: Collection[str]) -> str | None:
    """The column that says when a row was made, if the table has one."""
    return next((name for name in MADE_AT if name in columns), None)


def _rows(
    connection: Connection,
    deadline: Deadline,
    table: str,
    *,
    made_at: str | None,
    cutoff: datetime,
    hashed: list[str] | None,
) -> tuple[int, str]:
    """The table's rows made up to the cut-off: their count, and an md5 over `hashed`.

    The md5 is over each row's named columns only, never the whole row
    (`t::text`), so a copy missing a column added since still compares on
    the rest (D2); the rows' hashes are sorted, so their order on disk
    never matters.
    """
    quote = connection.dialect.identifier_preparer.quote
    where = "" if made_at is None else f" WHERE t.{quote(made_at)} <= :cutoff"
    if hashed:
        row = ", ".join(f"t.{quote(column)}" for column in hashed)
        statement = (
            "SELECT count(*), coalesce(md5(string_agg(h, '' ORDER BY h)), '')"  # noqa: S608 - names from the catalogue, quoted by the dialect
            f" FROM (SELECT md5(ROW({row})::text) AS h FROM {quote(table)} AS t{where}) AS rows"
        )
    else:
        statement = f"SELECT count(*), '' FROM {quote(table)} AS t{where}"  # noqa: S608 - names from the catalogue, quoted by the dialect
    count, digest = _run(connection, deadline, statement, {"cutoff": cutoff}).one()
    return int(count), str(digest)


def row_problems(
    production: Connection,
    copy: Connection,
    *,
    cutoff: datetime,
    latest: bool,
    deadline: Deadline,
) -> list[str]:
    """Each table's rows made up to the cut-off, the copy against production.

    In a latest-moment month the copy must hold every table and every sealed
    column production holds. In a random-moment month it may predate a
    migration, so only the tables, and the sealed columns, both sides hold
    are compared (D2).
    """
    in_production = _columns(production, deadline)
    in_copy = _columns(copy, deadline)
    problems = []
    if not in_production:
        problems.append("rows: no table found in production")
    for table, columns in sorted(in_production.items()):
        if table not in in_copy:
            if latest:
                problems.append(f"rows: {table} missing from the copy")
            continue
        shared = [column for column in columns if column in in_copy[table]]
        made_at = _made_at(shared)
        sealed = table in SEALED
        if sealed and latest and set(columns) != set(in_copy[table]):
            problems.append(f"sealed: {table} has other columns than production")
        hashed = shared if sealed else None
        wanted = _rows(
            production, deadline, table, made_at=made_at, cutoff=cutoff, hashed=hashed
        )
        found = _rows(
            copy, deadline, table, made_at=made_at, cutoff=cutoff, hashed=hashed
        )
        if sealed:
            if found != wanted:
                problems.append(f"sealed: {table} differs from production")
        else:
            problem = count_problem(
                table, wanted[0], found[0], deletes=table not in NEVER_DELETED
            )
            if problem is not None:
                problems.append(problem)
    return problems


def copy_findings(
    production: Connection,
    copy: Connection,
    *,
    cutoff: datetime,
    heads: Collection[str],
    revisions: Collection[str],
    latest: bool,
    deadline: Deadline,
) -> Findings:
    """Every check on an open copy, in order; rights and pgvector only noted when the copy is behind.

    Behind means a random-moment copy not at this image's head: a migration
    since its moment may have changed the login's rights or upgraded
    pgvector, so a difference there is expected and reported, not failed on
    (decision D). At the head, in either month, both fail as any check does.
    """
    found = copy_heads(copy, deadline)
    problems = migration_problems(found, heads=heads, revisions=revisions, latest=latest)
    pgvector = pgvector_problems(copy, deadline)
    dbos = dbos_problems(copy, deadline)
    rights = rights_problems(copy, deadline)
    rows = row_problems(production, copy, cutoff=cutoff, latest=latest, deadline=deadline)
    if not latest and found != set(heads):
        return Findings(problems=problems + dbos + rows, noted=pgvector + rights)
    return Findings(problems=problems + pgvector + dbos + rights + rows)


def database_findings(
    production_url: str,
    copy_url: str,
    *,
    cutoff: datetime,
    heads: Collection[str],
    revisions: Collection[str],
    latest: bool,
    deadline: Deadline,
) -> Findings:
    """Every check on the copy, each statement cut to the time the run has left.

    Production is opened read-only. A statement the limit cuts raises
    DeadlinePassed, as the run's own limit does, rather than reading as a
    database fault.
    """
    timeout_ms = max(1000, int(deadline.remaining() * 1000))
    production_engine = create_engine(
        production_url,
        poolclass=NullPool,
        connect_args=connect_options(timeout_ms, read_only=True),
    )
    copy_engine = create_engine(
        copy_url,
        poolclass=NullPool,
        connect_args=connect_options(timeout_ms, read_only=False),
    )
    try:
        try:
            production = production_engine.connect()
        except OperationalError as error:
            return Findings(problems=[production_unreachable(error)])
        with production:
            try:
                copy = copy_engine.connect()
            except OperationalError as error:
                return Findings(problems=[login_problem(error, latest=latest)])
            with copy:
                return copy_findings(
                    production,
                    copy,
                    cutoff=cutoff,
                    heads=heads,
                    revisions=revisions,
                    latest=latest,
                    deadline=deadline,
                )
    except OperationalError as error:
        if getattr(error.orig, "sqlstate", None) == QUERY_CANCELED:
            raise DeadlinePassed("a statement on the copy or production") from error
        raise
    finally:
        production_engine.dispose()
        copy_engine.dispose()
