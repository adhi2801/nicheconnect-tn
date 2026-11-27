"""The monthly restore test: is the backup a database the app can run on? (item 90, D-206)

GitLab lost about 5,000 projects in 2017 because every backup method had
silently failed and nobody tested a restore (`docs/standards/database.md`
section 0). So on the 1st of each month, at 02:30 in Tamil Nadu, a task of
its own (`infra/modules/app/restore_check.tf`) runs `python -m
app.db.restore_check`, which:

1. deletes any copy an earlier run left behind (older than any run may last,
   so a run still going is never touched), and counts that as a failure,
   since a copy left standing is a leak someone must look at;
2. restores this environment's database, to its latest restorable moment
   (every third month, to a random second in the window instead), into a
   private, encrypted scratch copy (`app/db/restore_copy.py`);
3. checks the copy against production, both read as the app's own login:
   the migration version (this image's head in a latest-moment month; in a
   random-moment month, a real revision of this image's chain, since the
   copy may predate a migration, D2); pgvector is 0.8.2 or later; DBOS's
   schema is there; the login holds item 97's rights, no more and no fewer;
   each sealed table holds exactly production's rows made up to 10 minutes
   before the restore moment (count and md5 over the columns both sides
   hold, each named); every other table at least production's rows made by
   then, and, for a table nothing deletes from, at most 1% more (D1);
4. measures the recovery time (the request to an available copy, and,
   reported beside it, to a checked one) and the data that would have been
   lost (the request to the latest restorable moment) against D-168's
   targets, 1 hour and 5 minutes; the 5 minutes is reported, not failed on,
   until three runs have measured it (D3);
5. deletes the copy, with no final snapshot, whatever happened (a stop signal
   from ECS included), reads back that it is going, and cuts every wait and
   every statement to the 90 minutes the run may take;
6. writes one result line on every path, a crash included, and checks in
   with Sentry's cron monitor, so a failure, a missed target or a run that
   never happened is an alert.

Nothing read leaves AWS: the line and the check-in hold numbers, table names
and the names of the checks that failed, never a row or a hash's input.
"""

import json
import logging
import math
import random
import secrets
import signal
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from types import FrameType
from typing import TYPE_CHECKING, Any

import boto3
import sentry_sdk
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from botocore.config import Config
from sentry_sdk.crons import MonitorStatus, capture_checkin
from sqlalchemy import Connection, create_engine, make_url, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.pool import NullPool

from app.core.clock import india_date
from app.core.config import Settings, settings
from app.core.dbos_schema import DBOS_SCHEMA
from app.core.deadline import Deadline, DeadlinePassed
from app.core.error_tracking import init_error_tracking
from app.core.structured_logs import configure_logging
from app.db.prepare import alembic_config
from app.db.restore_copy import (
    Copy,
    CopyFailed,
    CopyLeft,
    CopyNotReady,
    RestoreCopies,
)
from app.db.roles import APP_WRITER

if TYPE_CHECKING:
    from sentry_sdk._types import MonitorConfig

logger = logging.getLogger(__name__)

# D-168's recovery targets, and the run's own limit.
RTO_TARGET = timedelta(hours=1)
RPO_TARGET = timedelta(minutes=5)
# D3 (Adhi, 28 November 2026): RDS ships its logs every 5 minutes, so normal
# lag alone may pass the 5-minute target. The first three runs record the
# loss without failing on it; a later recorded decision sets the threshold
# from those three numbers and turns this off. RTO, and every integrity
# check, fail from the first run.
RPO_REPORT_ONLY = True
TIME_LIMIT = timedelta(minutes=90)
# A copy is a leftover only once it is older than any run may last, with
# room for the sweep and the delete: a younger one belongs to a run still
# going (backend.md section 7: running twice is safe).
SWEEP_AFTER = TIME_LIMIT + timedelta(minutes=30)
# Rows made this close to the restore moment may be in production and not
# yet in the copy (a transaction's clock starts before it commits).
SETTLE = timedelta(minutes=10)
# How many more rows the copy may hold than production, for the same rows,
# on a table nothing deletes from (D1).
DRIFT = 0.01
PGVECTOR_FLOOR = (0, 8, 2)
# The seven append-only tables (database.md section 3, item 97's SEALED),
# and the one never deleted from (item 52).
SEALED = frozenset(
    {
        "admin_action",
        "deal_feedback",
        "deal_note",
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
MONITOR_SLUG = "restore-check"
MONITOR_CONFIG: MonitorConfig = {
    "schedule": {"type": "crontab", "value": "30 2 1 * *"},
    "timezone": "Asia/Kolkata",
    "checkin_margin": 30,
    "max_runtime": 120,
    "failure_issue_threshold": 1,
    "recovery_threshold": 1,
}
# RDS answers in seconds; botocore's standard retry mode, three tries.
RDS_CONFIG = Config(
    connect_timeout=3, read_timeout=10, retries={"max_attempts": 3, "mode": "standard"}
)
STOPPED = "stopped: the task was told to stop before it finished"


class NotConfigured(RuntimeError):
    """The task's three settings are not all set."""


@dataclass(frozen=True)
class Outcome:
    """What one run found and measured; a field it never reached is None."""

    problems: list[str]
    restore_time: datetime | None = None
    latest: bool | None = None
    # From the restore's request to the copy available (D-168's RTO), and to
    # the copy checked, reported beside it.
    rto: timedelta | None = None
    checked: timedelta | None = None
    rpo: timedelta | None = None
    swept: int | None = None

    @property
    def ok(self) -> bool:
        """Passed: no check failed, no target was missed, nothing was left standing."""
        return not self.problems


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


def setting_problems(copy: Copy) -> list[str]:
    """The copy is private, encrypted, deletable and keeps no backups of its own."""
    problems = []
    if copy.public:
        problems.append("copy: publicly accessible")
    if not copy.encrypted:
        problems.append("copy: not encrypted")
    if copy.deletion_protection:
        problems.append("copy: deletion protection on")
    if copy.backups_kept_days != 0:
        problems.append("copy: keeps backups")
    return problems


def target_problems(
    rto: timedelta | None, rpo: timedelta, *, rpo_report_only: bool = RPO_REPORT_ONLY
) -> list[str]:
    """D-168: back within an hour, at most five minutes lost (reported only, under D3)."""
    problems = []
    if rto is not None and rto > RTO_TARGET:
        problems.append(f"target: restore took {rto.total_seconds():.0f} s, over 3600")
    if not rpo_report_only and rpo > RPO_TARGET:
        problems.append(f"target: {rpo.total_seconds():.0f} s would be lost, over 300")
    return problems


def restore_moment(
    day: date, earliest: datetime, latest: datetime, rng: random.Random
) -> datetime | None:
    """None (the latest moment), or every third month a random second in the window.

    The latest moment proves last night's backup; a random one proves the
    whole window can be restored to, not only its end.
    """
    if day.month % 3 != 0:
        return None
    span = int((latest - earliest).total_seconds())
    return earliest + timedelta(seconds=rng.randint(0, max(span, 0)))


def copy_url(production_url: str, copy: Copy) -> str:
    """Production's URL, the app's login and all, pointed at the copy."""
    return (
        make_url(production_url)
        .set(host=copy.host, port=copy.port)
        .render_as_string(hide_password=False)
    )


def image_heads() -> set[str]:
    """The migration heads this image was built with."""
    return set(ScriptDirectory.from_config(alembic_config()).get_heads())


def image_revisions() -> set[str]:
    """Every migration revision in this image's chain, the heads included."""
    script = ScriptDirectory.from_config(alembic_config())
    return {revision.revision for revision in script.walk_revisions()}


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


# --- the checks on the copy -------------------------------------------------------------


def _limit(connection: Connection, deadline: Deadline, doing: str) -> None:
    """Cut the next statement to the time the run has left, or stop if none is left.

    `set_config(..., true)` is SET LOCAL: it lasts to the transaction's end,
    so it is set again before every statement and never outlives the check.
    Rounded up, so a moment left is at least 1 ms (0 would mean no limit).
    """
    if deadline.expired():
        raise DeadlinePassed(doing)
    milliseconds = math.ceil(deadline.remaining() * 1000)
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


def migration_problems(
    copy: Connection,
    *,
    heads: Collection[str],
    revisions: Collection[str],
    latest: bool,
    deadline: Deadline,
) -> list[str]:
    """The copy's migration version, read from its own `alembic_version`.

    A latest-moment copy must be at this image's head. A random-moment copy
    may predate a migration, so it must only be at a real revision of this
    image's chain (D2).
    """
    _limit(copy, deadline, "reading the migration version")
    found = set(MigrationContext.configure(copy).get_current_heads())
    named = ", ".join(sorted(found)) or "none"
    if latest:
        if found == set(heads):
            return []
        return [f"migration: copy at {named}, image at {', '.join(sorted(heads))}"]
    if found and found <= set(revisions):
        return []
    return [f"migration: copy at {named}, not a revision of this image"]


def extension_problems(copy: Connection, deadline: Deadline) -> list[str]:
    """pgvector installed at 0.8.2 or later, and DBOS's own schema present."""
    problems = []
    vector = _run(
        copy, deadline, "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
    ).scalar()
    if vector is None:
        problems.append("pgvector: not installed")
    elif not version_at_least(vector, PGVECTOR_FLOOR):
        problems.append(f"pgvector: {vector}, older than 0.8.2")
    dbos = _run(
        copy,
        deadline,
        "SELECT 1 FROM pg_namespace WHERE nspname = :schema",
        {"schema": DBOS_SCHEMA},
    ).scalar()
    if dbos is None:
        problems.append("dbos: schema missing")
    return problems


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


def database_problems(
    production_url: str,
    copy_url: str,
    *,
    cutoff: datetime,
    heads: Collection[str],
    revisions: Collection[str],
    latest: bool,
    deadline: Deadline,
) -> list[str]:
    """Every check on the copy, each statement cut to the time the run has left.

    A statement the limit cuts raises DeadlinePassed, as the run's own limit
    does, rather than reading as a database fault.
    """
    timeout_ms = max(1000, int(deadline.remaining() * 1000))
    options = {"options": f"-c statement_timeout={timeout_ms}", "connect_timeout": 10}
    production_engine = create_engine(
        production_url, poolclass=NullPool, connect_args=options
    )
    copy_engine = create_engine(copy_url, poolclass=NullPool, connect_args=options)
    try:
        with production_engine.connect() as production:
            try:
                copy = copy_engine.connect()
            except OperationalError as error:
                return [login_problem(error, latest=latest)]
            with copy:
                return (
                    migration_problems(
                        copy,
                        heads=heads,
                        revisions=revisions,
                        latest=latest,
                        deadline=deadline,
                    )
                    + extension_problems(copy, deadline)
                    + rights_problems(copy, deadline)
                    + row_problems(
                        production,
                        copy,
                        cutoff=cutoff,
                        latest=latest,
                        deadline=deadline,
                    )
                )
    except OperationalError as error:
        if getattr(error.orig, "sqlstate", None) == QUERY_CANCELED:
            raise DeadlinePassed("a statement on the copy or production") from error
        raise
    finally:
        production_engine.dispose()
        copy_engine.dispose()


# --- the run --------------------------------------------------------------------------


def removal_problems(copies: RestoreCopies, identifier: str) -> list[str]:
    """The copy deleted and read back as going; a problem, never a raise, when it is not."""
    try:
        copies.delete(identifier)
    except CopyLeft as left:
        return [
            f"copy: still {left} after its delete was asked; delete {identifier} by hand"
        ]
    except Exception as error:
        return [
            f"copy: not deleted ({type(error).__name__}); delete {identifier} by hand"
        ]
    return []


def run(
    copies: RestoreCopies,
    *,
    production_url: str,
    heads: Collection[str],
    revisions: Collection[str],
    now: Callable[[], datetime],
    sleep: Callable[[float], None],
    rng: random.Random,
    clock: Callable[[], float] = time.monotonic,
) -> Outcome:
    """One restore test, its copy deleted whatever happens."""
    deadline = Deadline(TIME_LIMIT.total_seconds(), clock)
    swept = copies.sweep(made_before=now() - SWEEP_AFTER)
    earliest, latest = copies.window()
    requested_at = now()
    rpo = requested_at - latest
    chosen = restore_moment(india_date(requested_at), earliest, latest, rng)
    restore_time = latest if chosen is None else chosen
    identifier = copies.name(requested_at, f"{rng.getrandbits(16):04x}")
    logger.info("restore_check.restoring copy=%s latest=%s", identifier, chosen is None)
    problems = (
        [f"copy: {len(swept)} left by an earlier run, deleted now"] if swept else []
    )
    rto: timedelta | None = None
    checked: timedelta | None = None
    try:
        copies.start(identifier, restore_time)
        copy = copies.wait(identifier, deadline, sleep)
        rto = now() - requested_at
        problems += setting_problems(copy)
        problems += database_problems(
            production_url,
            copy_url(production_url, copy),
            cutoff=restore_time - SETTLE,
            heads=heads,
            revisions=revisions,
            latest=chosen is None,
            deadline=deadline,
        )
        checked = now() - requested_at
    except CopyFailed as stopped:
        problems.append(f"restore: stopped in state {stopped}")
    except CopyNotReady, DeadlinePassed:
        problems.append("restore: not done within 90 minutes")
    except SQLAlchemyError as error:
        problems.append(f"database: {type(error).__name__}")
    except SystemExit:
        # The stop signal's handler (stop_on_sigterm): the copy is deleted
        # below and the line still written; the task then exits 1.
        problems.append(STOPPED)
    except Exception as error:
        logger.exception("restore_check.crashed")
        problems.append(f"crashed: {type(error).__name__}")
    finally:
        problems += removal_problems(copies, identifier)
    problems += target_problems(rto, rpo)
    return Outcome(
        problems=problems,
        restore_time=restore_time,
        latest=chosen is None,
        rto=rto,
        checked=checked,
        rpo=rpo,
        swept=len(swept),
    )


def _seconds(span: timedelta | None) -> int | None:
    return None if span is None else round(span.total_seconds())


def record(outcome: Outcome) -> None:
    """The one result line; an error line too when it failed, which Sentry turns into an issue."""
    line = {
        "ok": outcome.ok,
        "restore_time": None
        if outcome.restore_time is None
        else outcome.restore_time.astimezone(UTC).isoformat(timespec="seconds"),
        "latest": outcome.latest,
        "rto_seconds": _seconds(outcome.rto),
        "rto_target_seconds": round(RTO_TARGET.total_seconds()),
        "checked_seconds": _seconds(outcome.checked),
        "rpo_seconds": _seconds(outcome.rpo),
        "rpo_target_seconds": round(RPO_TARGET.total_seconds()),
        "rpo_report_only": RPO_REPORT_ONLY,
        "copies_swept": outcome.swept,
        "problems": outcome.problems,
    }
    logger.info("restore_check.result %s", json.dumps(line, sort_keys=True))
    if not outcome.ok:
        logger.error("restore_check.failed problems=%d", len(outcome.problems))


def heartbeat(
    status: str, *, check_in_id: str | None = None, duration: float | None = None
) -> str | None:
    """A check-in to Sentry's cron monitor: its slug, status and duration, nothing else."""
    return capture_checkin(
        monitor_slug=MONITOR_SLUG,
        check_in_id=check_in_id,
        status=status,
        duration=duration,
        monitor_config=MONITOR_CONFIG,
    )


def copies_from(config: Settings) -> RestoreCopies:
    """The task's copies, from its three settings; NotConfigured without them."""
    source = config.restore_check_source_db
    subnet_group = config.restore_check_subnet_group
    security_group = config.restore_check_security_group
    if source is None or subnet_group is None or security_group is None:
        raise NotConfigured("RESTORE_CHECK_SOURCE_DB, _SUBNET_GROUP and _SECURITY_GROUP")
    rds = boto3.client("rds", region_name=config.aws_region, config=RDS_CONFIG)
    return RestoreCopies(
        rds, source=source, subnet_group=subnet_group, security_group=security_group
    )


def _stopped(signum: int, frame: FrameType | None) -> None:
    """The first SIGTERM becomes SystemExit; any after it is ignored."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise SystemExit(128 + signum)


def stop_on_sigterm() -> None:
    """Make ECS's stop a Python exception, so the copy is still deleted.

    ECS stops a task with SIGTERM, then SIGKILL 30 seconds later. Python's
    default for SIGTERM ends the process at once, running no `finally`, so the
    copy would be left billing for a month. As SystemExit, the run's own
    `finally` deletes it and the line is written; a second signal is ignored
    so it cannot cut that delete short.
    """
    signal.signal(signal.SIGTERM, _stopped)


def main(config: Settings = settings) -> int:
    """The task's entry point: 0 when the restore passed every check and target."""
    configure_logging(config.log_format)
    init_error_tracking(config)
    stop_on_sigterm()
    logger.info("restore_check.started")
    started = time.monotonic()
    check_in = heartbeat(MonitorStatus.IN_PROGRESS)
    try:
        outcome = run(
            copies_from(config),
            production_url=config.database_url,
            heads=image_heads(),
            revisions=image_revisions(),
            now=lambda: datetime.now(UTC),
            sleep=time.sleep,
            rng=secrets.SystemRandom(),
        )
    except Exception as error:
        logger.exception("restore_check.crashed")
        outcome = Outcome(problems=[f"crashed: {type(error).__name__}"])
    except SystemExit:
        outcome = Outcome(problems=[STOPPED])
    record(outcome)
    heartbeat(
        MonitorStatus.OK if outcome.ok else MonitorStatus.ERROR,
        check_in_id=check_in,
        duration=time.monotonic() - started,
    )
    sentry_sdk.flush()
    return 0 if outcome.ok else 1


if __name__ == "__main__":  # pragma: no cover - the restore-check task's entry point
    raise SystemExit(main())
