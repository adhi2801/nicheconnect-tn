"""The monthly restore test: is the backup a database the app can run on? (item 90, D-206)

GitLab lost about 5,000 projects in 2017 because every backup method had
silently failed and nobody tested a restore (`docs/standards/database.md`
section 0). So on the 1st of each month, at 02:30 in Tamil Nadu, a task of
its own (`infra/modules/app/restore_check.tf`) runs `python -m
app.db.restore_check`, which:

1. deletes any copy an earlier run left behind (older than any run may last,
   so a run still going is never touched), each on its own, and counts each
   as a failure by its identifier, since a copy left standing is a leak
   someone must look at; a copy still being made has no age yet, so it is
   only noted, never swept;
2. restores this environment's database, to its latest restorable moment
   (every third month, to a random second in the window instead), into a
   private, encrypted scratch copy (`app/db/restore_copy.py`);
3. checks the copy against production, both read as the app's own login,
   production read-only (`app/db/copy_checks.py`);
4. measures the recovery time (the request to an available copy, and,
   reported beside it, to a checked one) and the data that would have been
   lost (the request to the latest restorable moment) against D-168's
   targets, 1 hour and 5 minutes; the 5 minutes is reported, not failed on,
   until three runs have measured it (D3);
5. asks RDS to delete the copy, with no final snapshot, on every path the
   process lives through (a failed or crashed check, and ECS's stop signal
   within its grace, included; a SIGKILL or a lost container is not one,
   and leaves the copy to the sweep-only run below), reads back that it is
   going, names it in the line when it is not, and, while RDS refuses
   because the copy is still being made, tries again, after 30 seconds and
   then twice as long each time up to 4 minutes, until AWS allows it, within
   the time SWEEP_AFTER leaves (decision A); cuts every
   wait and every statement to the 90 minutes the checks may take;
6. writes one result line on every path, a crash included, and checks in
   with Sentry's cron monitor, so a failure, a missed target or a run that
   never happened is an alert, once Sentry's alert rules are set
   (`infra/README.md` step 10 sets who is emailed, for both monitors). In staging and
   production a missing Sentry address stops the task at its start with
   exit 1 (decision B), before anything is made: the alert would reach
   nobody.

Four hours later the same container runs again with `--sweep-only`
(decision A): it deletes any tagged copy still standing that is older than
any run may last, by its name and tag only, and fails, naming each by its
identifier, on every copy it found, on one it could not delete, on one still
being made longer than any run lasts, and on a copy-named database without
the tag (never deleted), with its own result line and its own cron monitor.
It runs under a role of its own, which may only describe databases and
delete a tagged copy, and is given no database login at all (Adhi, 3
December 2026): it never connects to one.

The task loads only its own settings (`app/db/restore_settings.py`, decision
C), never the app's, so it is given none of the API's keys. Nothing read
leaves AWS: the line and the check-in hold numbers, table names, copies'
identifiers and the names of the checks that failed, never a row or a hash's
input.
"""

import json
import logging
import random
import secrets
import signal
import sys
import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from types import FrameType
from typing import TYPE_CHECKING, Literal

import boto3
import sentry_sdk
from botocore.config import Config
from sentry_sdk.crons import MonitorStatus, capture_checkin
from sqlalchemy import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.core.clock import india_date
from app.core.deadline import Deadline, DeadlinePassed
from app.core.error_tracking import init_error_tracking
from app.core.structured_logs import configure_logging
from app.db import copy_checks
from app.db.copy_checks import SETTLE, image_heads, image_revisions
from app.db.restore_copy import (
    Copy,
    CopyFailed,
    CopyLeft,
    CopyNotReady,
    DeleteUnconfirmed,
    RestoreCopies,
)
from app.db.restore_settings import RestoreCheckSettings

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
# Decision A: the run's own delete is tried again, while RDS still refuses,
# until 5 minutes before SWEEP_AFTER from the run's start, so it ends before
# a later run could count the copy a leftover, and before the cron monitor's
# 120-minute maximum.
DELETE_BY = SWEEP_AFTER - timedelta(minutes=5)
# After ECS's stop signal the task has 120 seconds before SIGKILL (the
# container's stopTimeout); the delete gets 90 of them, leaving the rest for
# the line and the check-in.
STOP_GRACE = timedelta(seconds=90)
# Where a missing Sentry address fails the run (decision B).
DEPLOYED = frozenset({"staging", "production"})
MONITOR_SLUG = "restore-check"
SWEEP_MONITOR_SLUG = "restore-check-sweep"
MONITOR_CONFIG: MonitorConfig = {
    "schedule": {"type": "crontab", "value": "30 2 1 * *"},
    "timezone": "Asia/Kolkata",
    "checkin_margin": 30,
    "max_runtime": 120,
    "failure_issue_threshold": 1,
    "recovery_threshold": 1,
}
# The sweep-only run, four hours after the monthly one (restore_check.tf).
SWEEP_MONITOR_CONFIG: MonitorConfig = {
    "schedule": {"type": "crontab", "value": "30 6 1 * *"},
    "timezone": "Asia/Kolkata",
    "checkin_margin": 30,
    "max_runtime": 30,
    "failure_issue_threshold": 1,
    "recovery_threshold": 1,
}
# RDS answers in seconds; botocore's standard retry mode, three tries.
RDS_CONFIG = Config(
    connect_timeout=3, read_timeout=10, retries={"max_attempts": 3, "mode": "standard"}
)
STOPPED = "stopped: the task was told to stop before it finished"
NO_SENTRY = "sentry: SENTRY_DSN is empty here, so a failure would reach nobody"
SWEEP_ONLY = "--sweep-only"
USAGE = f"usage: python -m app.db.restore_check [{SWEEP_ONLY}]"

Mode = Literal["restore", "sweep"]


class NotConfigured(RuntimeError):
    """A setting the mode needs is not set: the three copy settings, or the restore's DATABASE_URL."""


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
    # Results reported but never failed on (decision D: rights and pgvector
    # on a random-moment copy behind this image's head).
    noted: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Passed: no check failed, no target was missed, nothing was left standing."""
        return not self.problems


# --- pure rules -----------------------------------------------------------------------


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


def tracking_problems(config: RestoreCheckSettings) -> list[str]:
    """Decision B: in staging and production, no Sentry address is a failure."""
    if config.environment in DEPLOYED and config.sentry_dsn is None:
        return [NO_SENTRY]
    return []


def mode_from(arguments: Sequence[str]) -> Mode | None:
    """The run's mode from its command line: none, or `--sweep-only`; None for anything else."""
    if not arguments:
        return "restore"
    if list(arguments) == [SWEEP_ONLY]:
        return "sweep"
    return None


# --- the run --------------------------------------------------------------------------


def leftover_problems(
    copies: RestoreCopies, *, made_before: datetime
) -> tuple[int | None, list[str], list[str]]:
    """Every leftover deleted or named: how many, a problem for each, and a note for each copy still being made.

    A failure to list them is a problem too, never a crash: the test goes on.
    A copy still being made is never swept (its age is unknown, and it may
    be a run's still going); it is noted by its identifier, so it is seen,
    and is a problem once its name says it was asked for longer ago than
    any run lasts. A copy-named database without the tag is never deleted
    and always a problem, so a sweep-only run cannot pass while one stands.
    """
    try:
        swept = copies.sweep(made_before=made_before)
    except Exception as error:
        return None, [f"copy: leftovers not listed ({type(error).__name__})"], []
    for identifier in swept.deleted:
        logger.info("restore_check.swept copy=%s", identifier)
    for identifier in [*swept.left, *swept.unknown, *swept.stalled, *swept.untagged]:
        logger.info("restore_check.left copy=%s", identifier)
    problems = (
        [
            f"copy: {identifier} left by an earlier run, deleted now"
            for identifier in swept.deleted
        ]
        + [
            f"copy: {identifier} left by an earlier run, {why}; delete it by hand"
            for identifier, why in swept.left.items()
        ]
        + [
            f"copy: {identifier} left by an earlier run, {why}; check it is gone"
            for identifier, why in swept.unknown.items()
        ]
        + [
            f"copy: {identifier} {why}, longer than any run lasts; check it by hand"
            for identifier, why in swept.stalled.items()
        ]
        + [
            f"copy: {identifier} named like a copy, not tagged; check it by hand"
            for identifier in swept.untagged
        ]
    )
    noted = [
        f"copy: {identifier} still being made, not swept" for identifier in swept.making
    ]
    return swept.found, problems, noted


def removal_problems(
    copies: RestoreCopies,
    identifier: str,
    deadline: Deadline,
    sleep: Callable[[float], None],
) -> list[str]:
    """The copy deleted and read back as going; a problem naming it, never a raise, when not.

    ECS's stop signal during the delete is caught here too, so the line
    still names the copy to delete by hand.
    """
    try:
        copies.delete_when_allowed(identifier, deadline, sleep)
    except CopyLeft as left:
        return [
            f"copy: still {left} after its delete was asked; delete {identifier} by hand"
        ]
    except DeleteUnconfirmed as unread:
        return [
            f"copy: its delete was accepted, its state not read ({unread});"
            f" check {identifier} is gone"
        ]
    except SystemExit:
        return [STOPPED, f"copy: its delete was cut short; delete {identifier} by hand"]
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
    cleanup = Deadline(DELETE_BY.total_seconds(), clock)
    swept, problems, noted = leftover_problems(copies, made_before=now() - SWEEP_AFTER)
    try:
        earliest, latest = copies.window()
    except Exception as error:
        # No copy is made yet; the leftovers already found stay in the line.
        logger.exception("restore_check.no_window")
        problems.append(f"restore: window not read ({type(error).__name__})")
        return Outcome(problems=problems, swept=swept, noted=noted)
    requested_at = now()
    rpo = requested_at - latest
    chosen = restore_moment(india_date(requested_at), earliest, latest, rng)
    restore_time = latest if chosen is None else chosen
    identifier = copies.name(requested_at, f"{rng.getrandbits(16):04x}")
    logger.info("restore_check.restoring copy=%s latest=%s", identifier, chosen is None)
    rto: timedelta | None = None
    checked: timedelta | None = None
    stopped = False
    try:
        copies.start(identifier, restore_time)
        copy = copies.wait(identifier, deadline, sleep)
        rto = now() - requested_at
        problems += setting_problems(copy)
        findings = copy_checks.database_findings(
            production_url,
            copy_url(production_url, copy),
            cutoff=restore_time - SETTLE,
            heads=heads,
            revisions=revisions,
            latest=chosen is None,
            deadline=deadline,
        )
        problems += findings.problems
        noted += findings.noted
        checked = now() - requested_at
    except CopyFailed as failed:
        problems.append(f"restore: stopped in state {failed}")
    except CopyNotReady:
        problems.append("restore: not done within 90 minutes")
    except DeadlinePassed as cut:
        # The copy was ready; the time ran out during the checks, at `cut`.
        problems.append(f"checks: not done within 90 minutes, cut at {cut}")
    except SQLAlchemyError as error:
        problems.append(f"database: {type(error).__name__}")
    except SystemExit:
        # The stop signal's handler (stop_on_sigterm): the copy is deleted
        # below, within the stop's grace, and the line still written; the
        # task then exits 1.
        stopped = True
        problems.append(STOPPED)
    except Exception as error:
        logger.exception("restore_check.crashed")
        problems.append(f"crashed: {type(error).__name__}")
    finally:
        limit = Deadline(STOP_GRACE.total_seconds(), clock) if stopped else cleanup
        problems += removal_problems(copies, identifier, limit, sleep)
    problems += target_problems(rto, rpo)
    return Outcome(
        problems=problems,
        restore_time=restore_time,
        latest=chosen is None,
        rto=rto,
        checked=checked,
        rpo=rpo,
        swept=swept,
        noted=noted,
    )


def sweep_only(copies: RestoreCopies, *, now: Callable[[], datetime]) -> Outcome:
    """The run four hours later: delete any copy still standing, by name and tag only.

    The same age rule as the monthly sweep, so a run started by hand at that
    moment is never touched. Each copy found is a problem by its identifier,
    deleted or not: the monthly run should have left none.
    """
    swept, problems, noted = leftover_problems(copies, made_before=now() - SWEEP_AFTER)
    return Outcome(problems=problems, swept=swept, noted=noted)


def utc_now() -> datetime:
    """The task's clock; its month is taken by `india_date`, never from this directly."""
    return datetime.now(UTC)


def _seconds(span: timedelta | None) -> int | None:
    return None if span is None else round(span.total_seconds())


def record(outcome: Outcome, mode: Mode | None = "restore") -> None:
    """The one result line; an error line too when it failed, which Sentry turns into an issue."""
    line = {
        "mode": mode,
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
        "noted": outcome.noted,
    }
    logger.info("restore_check.result %s", json.dumps(line, sort_keys=True))
    if not outcome.ok:
        logger.error("restore_check.failed problems=%d", len(outcome.problems))


def heartbeat(
    status: str,
    *,
    check_in_id: str | None = None,
    duration: float | None = None,
    mode: Mode = "restore",
) -> str | None:
    """A check-in to the mode's Sentry cron monitor: its slug, status and duration, nothing else."""
    sweep = mode == "sweep"
    return capture_checkin(
        monitor_slug=SWEEP_MONITOR_SLUG if sweep else MONITOR_SLUG,
        check_in_id=check_in_id,
        status=status,
        duration=duration,
        monitor_config=SWEEP_MONITOR_CONFIG if sweep else MONITOR_CONFIG,
    )


def copies_from(config: RestoreCheckSettings) -> RestoreCopies:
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

    ECS stops a task with SIGTERM, then SIGKILL after the container's
    stopTimeout (120 seconds, restore_check.tf). Python's default for SIGTERM
    ends the process at once, running no `finally`, so the copy would be
    left billing for a month. As SystemExit, the run's own `finally` deletes
    it within STOP_GRACE and the line is written; a second signal is ignored
    so it cannot cut that delete short.
    """
    signal.signal(signal.SIGTERM, _stopped)


def _outcome(config: RestoreCheckSettings, mode: Mode) -> Outcome:
    """The mode's run, any crash or stop made an outcome, never a raise.

    Only the restore reads DATABASE_URL: the sweep-only run is given none,
    so the restore refuses to start without it, before anything is made.
    Then the pre-flight: production must answer, read-only, before a copy
    is asked for, so a URL that does not parse or a database out of reach
    costs no copy (nothing is swept either: the sweep-only run follows).
    """
    try:
        if mode == "sweep":
            return sweep_only(copies_from(config), now=utc_now)
        if config.database_url is None:
            raise NotConfigured("DATABASE_URL")
        copies = copies_from(config)
        unreached = copy_checks.production_problem(config.database_url)
        if unreached is not None:
            return Outcome(problems=[unreached])
        return run(
            copies,
            production_url=config.database_url,
            heads=image_heads(),
            revisions=image_revisions(),
            now=utc_now,
            sleep=time.sleep,
            rng=secrets.SystemRandom(),
        )
    except Exception as error:
        logger.exception("restore_check.crashed")
        return Outcome(problems=[f"crashed: {type(error).__name__}"])
    except SystemExit:
        return Outcome(problems=[STOPPED])


def main(config: RestoreCheckSettings | None = None, *, mode: Mode = "restore") -> int:
    """The task's entry point: 0 when the run passed every check and target."""
    if config is None:
        try:
            config = RestoreCheckSettings()
        except Exception as error:
            # Only the error's type: a settings error quotes the values it
            # refused, DATABASE_URL's password among them.
            configure_logging("json")
            logger.error("restore_check.unconfigured error=%s", type(error).__name__)
            record(Outcome(problems=[f"settings: {type(error).__name__}"]), mode)
            return 1
    configure_logging(config.log_format)
    if missing := tracking_problems(config):
        # Decision B: stop before anything is made or deleted; the line is
        # all there is, since there is no Sentry to check in with.
        record(Outcome(problems=missing), mode)
        return 1
    init_error_tracking(config)
    stop_on_sigterm()
    outcome: Outcome | None = None
    written = False
    try:
        logger.info("restore_check.started mode=%s", mode)
        started = time.monotonic()
        check_in = heartbeat(MonitorStatus.IN_PROGRESS, mode=mode)
        outcome = _outcome(config, mode)
        record(outcome, mode)
        written = True
        heartbeat(
            MonitorStatus.OK if outcome.ok else MonitorStatus.ERROR,
            check_in_id=check_in,
            duration=time.monotonic() - started,
            mode=mode,
        )
        sentry_sdk.flush()
        return 0 if outcome.ok else 1
    except SystemExit:
        # ECS's stop outside the run itself (during the first check-in, or
        # the line): the line is still written, naming the stop. A stop
        # after the line (the last check-in, the flush) writes no second.
        if not written:
            if outcome is None:
                outcome = Outcome(problems=[STOPPED])
            else:
                outcome = replace(outcome, problems=[*outcome.problems, STOPPED])
            record(outcome, mode)
        return 1


def entry(arguments: Sequence[str]) -> int:
    """The command line's run; one it does not know is a failed run with its line.

    Nothing is made or deleted then, and the line names the usage, so a
    task definition given a wrong command is an error line, never a silent
    exit.
    """
    mode = mode_from(arguments)
    if mode is None:
        configure_logging("json")
        record(Outcome(problems=[USAGE]), None)
        return 1
    return main(mode=mode)


if __name__ == "__main__":  # pragma: no cover - the restore-check task's entry point
    raise SystemExit(entry(sys.argv[1:]))
