"""The monthly restore test's AWS side and its run (item 90, D-206), against moto's RDS.

Nothing reaches AWS: moto stands in for RDS, and records what each restore
asked for (moto drops a False or a 0, so the request is read as sent). The
database checks are replaced here by a stand-in: they are proven against real
PostgreSQL in `tests/test_restore_check.py`. What is proven here: the copy is
asked for an exact moment, private, unprotected, without backups, tagged, in
the database's own subnet group and security group; it is deleted, and read
back as going, when the checks fail, crash, are interrupted or are stopped by
ECS's signal, and when it never becomes available; a leftover is swept first
and is itself a failure, while a run still going is never touched, so two
runs at once each delete only their own copy; nothing that is not a tagged
copy is ever deleted; a slow restore is a failure and the loss is reported
(D3); every path writes one result line; and Sentry hears only the monitor's
slug and status.
"""

import json
import random
import signal
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import boto3
import pytest
import sentry_sdk
from botocore.exceptions import ClientError
from moto import mock_aws
from sentry_sdk.crons import MonitorStatus
from sqlalchemy.exc import OperationalError

from app.core.deadline import Deadline
from app.db import restore_check
from app.db.restore_check import (
    MONITOR_SLUG,
    STOPPED,
    Outcome,
    copies_from,
    heartbeat,
    main,
    record,
    restore_moment,
    run,
    stop_on_sigterm,
)
from app.db.restore_copy import (
    TAG,
    Copy,
    CopyFailed,
    CopyLeft,
    CopyNotReady,
    RestoreCopies,
)
from tests.core.test_config import load
from tests.core.test_error_tracking import DSN, Collect

SOURCE = "nicheconnect-production"
SECURITY_GROUP = "sg-0123456789abcdef0"
PRODUCTION_URL = (
    "postgresql+psycopg://nicheconnect_app:secret@prod.internal:5432/nicheconnect"
)
HEAD = "578a45512fe0"
OLDER = "0dbcaacb1030"
# The latest restorable moment, held still: 01:30 on 21 November in Tamil
# Nadu, so a run is in a latest-moment month whatever day the suite runs.
LATEST = datetime(2026, 11, 20, 20, 0, tzinfo=UTC)
NOVEMBER = datetime(2026, 11, 30, 21, 0, tzinfo=UTC)  # 02:30 on 1 December in Tamil Nadu
LONG_AGO = LATEST - timedelta(days=31)


class Clock:
    """A monotonic clock that only moves when the run sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class Recording:
    """moto's RDS client, with every restore and delete kept as it was sent, the
    copy's state and each instance's birth overridable, and the latest
    restorable moment held still.

    moto drops a False or a 0 from a restore request and copies the source's
    value instead; AWS honours them, so the copy's backups are read back as
    asked. moto also deletes at once, where AWS answers `deleting`; both are
    "going"."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self.latest = LATEST
        self.restores: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.state: str | None = None
        self.born: dict[str, datetime] = {SOURCE: LONG_AGO}
        self.restore_answer_lost = False
        self.delete_refused: str | None = None

    def restore_db_instance_to_point_in_time(self, **params: Any) -> Any:
        self.restores.append(params)
        made = self._client.restore_db_instance_to_point_in_time(**params)
        if self.restore_answer_lost:
            raise ClientError(
                {"Error": {"Code": "Throttling", "Message": "lost"}},
                "RestoreDBInstanceToPointInTime",
            )
        return made

    def delete_db_instance(self, **params: Any) -> Any:
        self.deleted.append(params["DBInstanceIdentifier"])
        if self.delete_refused is not None:
            raise ClientError(
                {"Error": {"Code": self.delete_refused, "Message": "refused"}},
                "DeleteDBInstance",
            )
        return self._client.delete_db_instance(**params)

    def describe_db_instances(self, **params: Any) -> Any:
        found = self._client.describe_db_instances(**params)
        asked = {r["TargetDBInstanceIdentifier"]: r for r in self.restores}
        for instance in found["DBInstances"]:
            identifier = instance["DBInstanceIdentifier"]
            instance["LatestRestorableTime"] = self.latest
            if identifier in self.born:
                instance["InstanceCreateTime"] = self.born[identifier]
            if identifier in asked:
                restore = asked[identifier]
                instance["BackupRetentionPeriod"] = restore.get(
                    "BackupRetentionPeriod", 14
                )
                instance["DeletionProtection"] = restore.get("DeletionProtection", False)
            if self.state is not None and "-restore-check-" in identifier:
                instance["DBInstanceStatus"] = self.state
        return found

    def get_paginator(self, name: str) -> Any:
        assert name == "describe_db_instances"
        recording = self

        class Pages:
            def paginate(self) -> Iterator[Any]:
                yield recording.describe_db_instances()

        return Pages()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


@pytest.fixture
def rds() -> Iterator[Recording]:
    with mock_aws():
        ec2 = boto3.client("ec2", region_name="ap-south-1")
        vpc = ec2.create_vpc(CidrBlock="10.0.0.0/16")["Vpc"]["VpcId"]
        subnets = [
            ec2.create_subnet(
                VpcId=vpc, CidrBlock=f"10.0.{i}.0/24", AvailabilityZone=zone
            )["Subnet"]["SubnetId"]
            for i, zone in enumerate(["ap-south-1a", "ap-south-1b"])
        ]
        client = boto3.client("rds", region_name="ap-south-1")
        client.create_db_subnet_group(
            DBSubnetGroupName=SOURCE,
            DBSubnetGroupDescription="private",
            SubnetIds=subnets,
        )
        client.create_db_instance(
            DBInstanceIdentifier=SOURCE,
            Engine="postgres",
            DBInstanceClass="db.t4g.small",
            AllocatedStorage=20,
            MasterUsername="nicheconnect",
            MasterUserPassword="not-a-real-password-1",
            StorageEncrypted=True,
            BackupRetentionPeriod=14,
            DBSubnetGroupName=SOURCE,
            PubliclyAccessible=False,
        )
        yield Recording(client)


@pytest.fixture
def copies(rds) -> RestoreCopies:
    return RestoreCopies(
        rds, source=SOURCE, subnet_group=SOURCE, security_group=SECURITY_GROUP
    )


@pytest.fixture
def sigterm() -> Iterator[None]:
    """Whatever a test installs for SIGTERM is put back afterwards."""
    before = signal.getsignal(signal.SIGTERM)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, before)


def identifiers(rds: Recording) -> set[str]:
    return {
        instance["DBInstanceIdentifier"]
        for instance in rds.describe_db_instances()["DBInstances"]
        if instance["DBInstanceStatus"] != "deleting"
    }


def leftover(
    rds: Recording, identifier: str, *, born: datetime = LONG_AGO, tagged: bool = True
) -> None:
    """A copy as an earlier run would have left it."""
    rds._client.restore_db_instance_to_point_in_time(
        SourceDBInstanceIdentifier=SOURCE,
        TargetDBInstanceIdentifier=identifier,
        RestoreTime=rds.latest,
        **({"Tags": [TAG]} if tagged else {}),
    )
    rds.born[identifier] = born


def checks_find(monkeypatch, found: list[str] | BaseException) -> list[dict[str, Any]]:
    """The database checks replaced: what they were asked, and what they answer."""
    asked: list[dict[str, Any]] = []

    def stand_in(production_url: str, copy_url: str, **kwargs: Any) -> list[str]:
        asked.append({"production_url": production_url, "copy_url": copy_url, **kwargs})
        if isinstance(found, BaseException):
            raise found
        return list(found)

    monkeypatch.setattr(restore_check, "database_problems", stand_in)
    return asked


def times(*moments: datetime):
    """`now` answering each moment in turn, then the last for ever."""
    queue = list(moments)

    def now() -> datetime:
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return now


def at(minutes: float) -> datetime:
    return LATEST + timedelta(minutes=minutes)


def a_run(
    copies: RestoreCopies, clock: Clock | None = None, *, now=None, rng=None
) -> Outcome:
    """A run: swept at +1 min, restore asked at +2, copy ready at +40, checked at +45."""
    clock = clock or Clock()
    return run(
        copies,
        production_url=PRODUCTION_URL,
        heads={HEAD},
        revisions={HEAD, OLDER},
        now=now or times(at(1), at(2), at(40), at(45)),
        sleep=clock.sleep,
        rng=rng or random.Random(7),
        clock=clock,
    )


# --- the copy --------------------------------------------------------------------------


def test_the_copy_is_asked_for_an_exact_moment_private_unprotected_and_tagged(
    copies, rds
):
    moment = datetime(2026, 11, 20, 4, 5, 6, tzinfo=UTC)
    copies.start(copies.name(NOVEMBER, "0a1b"), moment)

    (asked,) = rds.restores
    assert asked == {
        "SourceDBInstanceIdentifier": SOURCE,
        "TargetDBInstanceIdentifier": f"{SOURCE}-restore-check-20261130-2100-0a1b",
        "RestoreTime": moment,
        "DBSubnetGroupName": SOURCE,
        "VpcSecurityGroupIds": [SECURITY_GROUP],
        "PubliclyAccessible": False,
        "DeletionProtection": False,
        "MultiAZ": False,
        "BackupRetentionPeriod": 0,
        "CopyTagsToSnapshot": False,
        "Tags": [{"Key": "purpose", "Value": "restore-check"}],
    }


def test_the_copy_comes_back_private_and_encrypted(copies):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    clock = Clock()

    copy = copies.wait(identifier, Deadline(60, clock), clock.sleep)

    assert (copy.identifier, copy.public, copy.encrypted, copy.deletion_protection) == (
        identifier,
        False,
        True,
        False,
    )
    assert copy.host and copy.port


def test_the_window_runs_from_the_retention_period_to_the_latest_moment(copies):
    earliest, latest = copies.window()

    assert latest == LATEST
    assert earliest == LATEST - timedelta(days=14) + timedelta(hours=1)


def test_a_restore_that_dies_is_reported_with_its_state(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.state = "incompatible-restore"
    clock = Clock()

    with pytest.raises(CopyFailed, match="incompatible-restore"):
        copies.wait(identifier, Deadline(600, clock), clock.sleep)


def test_a_copy_still_making_at_the_deadline_is_not_waited_for(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.state = "creating"
    clock = Clock()

    with pytest.raises(CopyNotReady):
        copies.wait(identifier, Deadline(95, clock), clock.sleep)

    assert clock.slept == [30.0, 30.0, 30.0, 5.0]


@pytest.mark.parametrize(
    "identifier", [SOURCE, "nicheconnect-staging-restore-check-20261201-0230", "anything"]
)
def test_nothing_but_this_source_s_copies_can_be_deleted(copies, rds, identifier):
    with pytest.raises(ValueError, match="not a restore-check copy"):
        copies.delete(identifier)

    assert rds.deleted == []
    assert SOURCE in identifiers(rds)


def test_deleting_a_copy_already_gone_is_fine(copies, rds):
    copies.delete(copies.name(NOVEMBER, "0a1b"))

    assert rds.deleted == [f"{SOURCE}-restore-check-20261130-2100-0a1b"]


def test_a_delete_refused_because_the_copy_is_already_going_is_fine(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.delete_refused = "InvalidDBInstanceState"
    rds.state = "deleting"

    copies.delete(identifier)


def test_a_delete_refused_while_the_copy_is_still_being_made_is_a_copy_left(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.delete_refused = "InvalidDBInstanceState"
    rds.state = "creating"

    with pytest.raises(CopyLeft, match="creating"):
        copies.delete(identifier)


def test_any_other_refusal_to_delete_is_raised(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.delete_refused = "AccessDenied"

    with pytest.raises(ClientError):
        copies.delete(identifier)


def test_only_old_tagged_copies_of_this_source_are_swept(copies, rds):
    old = f"{SOURCE}-restore-check-20261031-2100-0a1b"
    untagged = f"{SOURCE}-restore-check-20261031-2100-0c1d"
    young = f"{SOURCE}-restore-check-20261120-1900-0e1f"
    other = "nicheconnect-staging-restore-check-20261031-2100-0a1b"
    leftover(rds, old)
    leftover(rds, untagged, tagged=False)
    leftover(rds, young, born=LATEST - timedelta(hours=1))
    leftover(rds, other)

    assert copies.sweep(made_before=LATEST - timedelta(hours=2)) == [old]
    assert identifiers(rds) == {SOURCE, untagged, young, other}


# --- the run --------------------------------------------------------------------------------


def test_a_good_run_checks_the_copy_records_its_times_and_deletes_it(
    copies, rds, monkeypatch
):
    asked = checks_find(monkeypatch, [])

    outcome = a_run(copies)

    assert outcome.ok
    assert outcome.latest
    assert outcome.restore_time == LATEST
    assert rds.restores[0]["RestoreTime"] == LATEST
    assert outcome.rpo == timedelta(minutes=2)
    assert outcome.rto == timedelta(minutes=38)
    assert outcome.checked == timedelta(minutes=43)
    assert outcome.swept == 0
    (checked,) = asked
    assert checked["production_url"] == PRODUCTION_URL
    assert "@prod.internal" not in checked["copy_url"]
    assert checked["copy_url"].startswith("postgresql+psycopg://nicheconnect_app:secret@")
    assert checked["cutoff"] == LATEST - timedelta(minutes=10)
    assert checked["heads"] == {HEAD}
    assert checked["revisions"] == {HEAD, OLDER}
    assert checked["latest"] is True
    assert identifiers(rds) == {SOURCE}


def test_a_failed_check_fails_the_run_and_the_copy_is_still_deleted(
    copies, rds, monkeypatch
):
    checks_find(monkeypatch, ["sealed: admin_action differs from production"])

    outcome = a_run(copies)

    assert outcome.problems == ["sealed: admin_action differs from production"]
    assert identifiers(rds) == {SOURCE}


def test_a_check_that_cannot_reach_the_copy_fails_the_run_and_deletes_it(
    copies, rds, monkeypatch
):
    checks_find(monkeypatch, OperationalError("SELECT 1", {}, Exception("refused")))

    outcome = a_run(copies)

    assert outcome.problems == ["database: OperationalError"]
    assert outcome.checked is None
    assert identifiers(rds) == {SOURCE}


def test_a_check_that_crashes_fails_the_run_and_deletes_the_copy(
    copies, rds, monkeypatch
):
    checks_find(monkeypatch, RuntimeError("anything"))

    outcome = a_run(copies)

    assert outcome.problems == ["crashed: RuntimeError"]
    assert outcome.rpo == timedelta(minutes=2)
    assert identifiers(rds) == {SOURCE}


def test_a_restore_rds_made_but_whose_answer_was_lost_is_deleted(
    copies, rds, monkeypatch
):
    checks_find(monkeypatch, [])
    rds.restore_answer_lost = True

    outcome = a_run(copies)

    assert outcome.problems == ["crashed: ClientError"]
    assert rds.deleted == [rds.restores[0]["TargetDBInstanceIdentifier"]]
    assert identifiers(rds) == {SOURCE}


def test_an_interrupted_check_still_deletes_the_copy(copies, rds, monkeypatch):
    checks_find(monkeypatch, KeyboardInterrupt())

    with pytest.raises(KeyboardInterrupt):
        a_run(copies)

    assert identifiers(rds) == {SOURCE}


def test_a_copy_never_ready_stops_at_ninety_minutes_and_is_deleted(
    copies, rds, monkeypatch
):
    asked = checks_find(monkeypatch, [])
    rds.state = "creating"
    clock = Clock()

    outcome = a_run(copies, clock)

    assert outcome.problems == ["restore: not done within 90 minutes"]
    assert clock.now == 90 * 60
    assert asked == []
    rds.state = None
    assert identifiers(rds) == {SOURCE}


def test_a_restore_that_dies_fails_the_run_and_is_deleted(copies, rds, monkeypatch):
    checks_find(monkeypatch, [])
    rds.state = "failed"

    outcome = a_run(copies)

    assert outcome.problems == ["restore: stopped in state failed"]
    assert rds.deleted == [rds.restores[0]["TargetDBInstanceIdentifier"]]


def test_a_leftover_is_swept_before_the_run_restores_and_fails_it(
    copies, rds, monkeypatch
):
    checks_find(monkeypatch, [])
    leftover(rds, f"{SOURCE}-restore-check-20261031-2100-0a1b")

    outcome = a_run(copies)

    assert outcome.problems == ["copy: 1 left by an earlier run, deleted now"]
    assert outcome.swept == 1
    assert identifiers(rds) == {SOURCE}


def test_two_runs_at_once_each_delete_only_their_own_copy(copies, rds, monkeypatch):
    started: list[bool] = []
    second: list[Outcome] = []
    first_still_there: list[bool] = []

    def checks(production_url: str, copy_url: str, **kwargs: Any) -> list[str]:
        if not started:
            started.append(True)
            first = rds.restores[0]["TargetDBInstanceIdentifier"]
            # The same minute as the first, as a hand-started run could be.
            second.append(a_run(copies, rng=random.Random(8)))
            first_still_there.append(first in identifiers(rds))
        return []

    monkeypatch.setattr(restore_check, "database_problems", checks)

    first = a_run(copies)

    (other,) = second
    assert (first.problems, other.problems) == ([], [])
    assert first_still_there == [True]
    names = [restore["TargetDBInstanceIdentifier"] for restore in rds.restores]
    assert len(set(names)) == 2
    assert identifiers(rds) == {SOURCE}


def test_a_copy_still_standing_after_its_delete_fails_the_run(copies, rds, monkeypatch):
    def checks(production_url: str, copy_url: str, **kwargs: Any) -> list[str]:
        rds.delete_refused = "InvalidDBInstanceState"
        rds.state = "modifying"
        return []

    monkeypatch.setattr(restore_check, "database_problems", checks)

    outcome = a_run(copies)

    identifier = rds.restores[0]["TargetDBInstanceIdentifier"]
    assert outcome.problems == [
        f"copy: still modifying after its delete was asked; delete {identifier} by hand"
    ]


def test_a_copy_rds_refuses_to_delete_fails_the_run(copies, rds, monkeypatch):
    def checks(production_url: str, copy_url: str, **kwargs: Any) -> list[str]:
        rds.delete_refused = "AccessDenied"
        return []

    monkeypatch.setattr(restore_check, "database_problems", checks)

    outcome = a_run(copies)

    identifier = rds.restores[0]["TargetDBInstanceIdentifier"]
    assert outcome.problems == [
        f"copy: not deleted (ClientError); delete {identifier} by hand"
    ]


def test_a_restore_over_an_hour_fails_the_run(copies, monkeypatch):
    checks_find(monkeypatch, [])

    outcome = a_run(copies, now=times(at(0), at(1), at(62), at(63)))

    assert outcome.problems == ["target: restore took 3660 s, over 3600"]


def test_the_checks_time_is_reported_but_not_counted_in_the_recovery_time(
    copies, monkeypatch
):
    checks_find(monkeypatch, [])

    outcome = a_run(copies, now=times(at(0), at(1), at(31), at(71)))

    assert outcome.ok
    assert outcome.rto == timedelta(minutes=30)
    assert outcome.checked == timedelta(minutes=70)


def test_over_five_minutes_lost_is_recorded_not_failed_while_report_only(
    copies, monkeypatch
):
    checks_find(monkeypatch, [])

    outcome = a_run(copies, now=times(at(5), at(6), at(30), at(31)))

    assert outcome.ok
    assert outcome.rpo == timedelta(minutes=6)


def test_every_third_month_a_random_second_in_the_window_is_restored(
    copies, rds, monkeypatch
):
    asked = checks_find(monkeypatch, [])
    # 02:30 on 1 December in Tamil Nadu is still November in UTC: December counts.
    rds.latest = NOVEMBER - timedelta(minutes=1)
    earliest, latest = copies.window()

    outcome = a_run(
        copies, now=times(NOVEMBER, NOVEMBER, NOVEMBER + timedelta(minutes=30))
    )

    assert not outcome.latest
    assert earliest <= outcome.restore_time <= latest
    assert outcome.restore_time != latest
    assert rds.restores[0]["RestoreTime"] == outcome.restore_time
    assert asked[0]["cutoff"] == outcome.restore_time - timedelta(minutes=10)
    assert asked[0]["latest"] is False


def test_the_last_day_of_november_in_tamil_nadu_restores_the_latest(
    copies, rds, monkeypatch
):
    asked = checks_find(monkeypatch, [])
    moment = datetime(
        2026, 11, 30, 18, 0, tzinfo=UTC
    )  # 23:30 on 30 November in Tamil Nadu
    rds.latest = moment - timedelta(minutes=1)

    outcome = a_run(copies, now=times(moment, moment, moment + timedelta(minutes=30)))

    assert outcome.latest
    assert rds.restores[0]["RestoreTime"] == rds.latest
    assert asked[0]["latest"] is True


def test_the_random_moment_reaches_both_ends_of_the_window():
    earliest = datetime(2026, 11, 16, tzinfo=UTC)
    latest = earliest + timedelta(days=14)

    class Edge(random.Random):
        def __init__(self, pick_last: bool) -> None:
            super().__init__()
            self.pick_last = pick_last

        def randint(self, a: int, b: int) -> int:
            return b if self.pick_last else a

    assert restore_moment(date(2026, 12, 1), earliest, latest, Edge(False)) == earliest
    assert restore_moment(date(2026, 12, 1), earliest, latest, Edge(True)) == latest


@pytest.mark.parametrize(
    ("month", "random_moment"),
    [(1, False), (2, False), (3, True), (11, False), (12, True)],
)
def test_only_every_third_month_restores_a_random_moment(month, random_moment):
    earliest = datetime(2026, 11, 16, tzinfo=UTC)
    chosen = restore_moment(
        date(2026, month, 1), earliest, earliest + timedelta(days=14), random.Random(1)
    )

    assert (chosen is not None) is random_moment


# --- what it writes, and what Sentry hears --------------------------------------------------------


def outcome(**overrides: Any) -> Outcome:
    fields: dict[str, Any] = {
        "problems": [],
        "restore_time": datetime(2026, 11, 30, 20, 55, 0, 123, tzinfo=UTC),
        "latest": True,
        "rto": timedelta(minutes=38, seconds=0.4),
        "checked": timedelta(minutes=43),
        "rpo": timedelta(minutes=2),
        "swept": 0,
    }
    fields.update(overrides)
    return Outcome(**fields)


def result_line(caplog) -> dict[str, Any]:
    (line,) = [m for m in caplog.messages if m.startswith("restore_check.result ")]
    found: dict[str, Any] = json.loads(line.removeprefix("restore_check.result "))
    return found


def test_the_result_is_one_line_of_numbers(caplog):
    caplog.set_level("INFO", logger="app.db.restore_check")

    record(outcome())

    (line,) = caplog.messages
    assert line == (
        'restore_check.result {"checked_seconds": 2580, "copies_swept": 0,'
        ' "latest": true, "ok": true, "problems": [],'
        ' "restore_time": "2026-11-30T20:55:00+00:00", "rpo_report_only": true,'
        ' "rpo_seconds": 120, "rpo_target_seconds": 300, "rto_seconds": 2280,'
        ' "rto_target_seconds": 3600}'
    )


def test_a_failure_is_also_an_error_line(caplog):
    caplog.set_level("INFO", logger="app.db.restore_check")

    record(outcome(problems=["dbos: schema missing"], rto=None))

    assert [r.levelname for r in caplog.records] == ["INFO", "ERROR"]
    assert '"rto_seconds": null' in caplog.messages[0]


@pytest.fixture
def sent() -> Iterator[Collect]:
    transport = Collect()
    assert restore_check.init_error_tracking(
        load(sentry_dsn=DSN, app_release="abc1234", environment="production"),
        transport=transport,
    )
    try:
        yield transport
    finally:
        sentry_sdk.init(dsn=None)


def check_ins(sent: Collect) -> list[dict[str, Any]]:
    sentry_sdk.flush()
    return [
        item.payload.json
        for envelope in sent.envelopes
        for item in envelope.items
        if item.type == "check_in"
    ]


def test_sentry_hears_the_monitor_s_slug_status_and_duration_only(sent):
    started = heartbeat(MonitorStatus.IN_PROGRESS)
    heartbeat(MonitorStatus.ERROR, check_in_id=started, duration=12.5)

    first, last = check_ins(sent)
    assert first["monitor_slug"] == last["monitor_slug"] == MONITOR_SLUG
    assert (first["status"], last["status"]) == ("in_progress", "error")
    assert first["check_in_id"] == last["check_in_id"] == started
    assert last["duration"] == 12.5
    assert first["monitor_config"]["schedule"] == {
        "type": "crontab",
        "value": "30 2 1 * *",
    }
    assert first["monitor_config"]["timezone"] == "Asia/Kolkata"
    assert set(last) <= {
        "type",
        "monitor_slug",
        "check_in_id",
        "status",
        "duration",
        "environment",
        "release",
        "monitor_config",
        "contexts",
        "event_id",
        "timestamp",
        "platform",
        "sdk",
        "server_name",
    }
    assert "user" not in last and "request" not in last


# --- the entry point --------------------------------------------------------------------------


def given(monkeypatch, rds: Recording) -> None:
    """main's copies on the recording client, which reads a copy back as AWS makes it."""
    monkeypatch.setattr(
        restore_check,
        "copies_from",
        lambda config: RestoreCopies(
            rds,
            source=config.restore_check_source_db,
            subnet_group=config.restore_check_subnet_group,
            security_group=config.restore_check_security_group,
        ),
    )


def statuses(monkeypatch) -> list[str]:
    said: list[str] = []
    monkeypatch.setattr(
        restore_check, "heartbeat", lambda status, **_: said.append(status) or "check-in"
    )
    return said


def configured():
    return load(
        restore_check_source_db=SOURCE,
        restore_check_subnet_group=SOURCE,
        restore_check_security_group=SECURITY_GROUP,
    )


def test_unconfigured_it_does_nothing_and_still_writes_its_line(
    monkeypatch, caplog, sigterm
):
    said = statuses(monkeypatch)
    caplog.set_level("INFO", logger="app.db.restore_check")

    assert main(load()) == 1
    assert said == ["in_progress", "error"]
    assert "restore_check.crashed" in caplog.messages
    assert result_line(caplog) == {
        "checked_seconds": None,
        "copies_swept": None,
        "latest": None,
        "ok": False,
        "problems": ["crashed: NotConfigured"],
        "restore_time": None,
        "rpo_report_only": True,
        "rpo_seconds": None,
        "rpo_target_seconds": 300,
        "rto_seconds": None,
        "rto_target_seconds": 3600,
    }


def test_configured_it_logs_its_start_runs_and_checks_in_ok(
    rds, monkeypatch, caplog, sigterm
):
    said = statuses(monkeypatch)
    given(monkeypatch, rds)
    checks_find(monkeypatch, [])
    caplog.set_level("INFO", logger="app.db.restore_check")

    assert main(configured()) == 0
    assert said == ["in_progress", "ok"]
    assert caplog.messages[0] == "restore_check.started"
    assert result_line(caplog)["ok"] is True


def test_a_failed_run_exits_1_and_checks_in_error(rds, monkeypatch, sigterm):
    said = statuses(monkeypatch)
    given(monkeypatch, rds)
    checks_find(monkeypatch, ["dbos: schema missing"])

    assert main(configured()) == 1
    assert said == ["in_progress", "error"]


def test_ecs_s_stop_mid_run_deletes_the_copy_and_still_writes_the_line(
    rds, monkeypatch, caplog, sigterm
):
    said = statuses(monkeypatch)
    given(monkeypatch, rds)
    caplog.set_level("INFO", logger="app.db.restore_check")

    def stopped(production_url: str, copy_url: str, **kwargs: Any) -> list[str]:
        handler = signal.getsignal(signal.SIGTERM)
        assert callable(handler), "main installed no SIGTERM handler"
        handler(signal.SIGTERM, None)
        return []

    monkeypatch.setattr(restore_check, "database_problems", stopped)

    assert main(configured()) == 1
    assert said == ["in_progress", "error"]
    assert identifiers(rds) == {SOURCE}
    line = result_line(caplog)
    assert line["problems"] == [STOPPED]
    assert line["rpo_seconds"] is not None


def test_the_first_sigterm_becomes_system_exit_and_any_after_is_ignored(sigterm):
    stop_on_sigterm()
    assert signal.getsignal(signal.SIGTERM) is restore_check._stopped

    with pytest.raises(SystemExit) as stopped:
        signal.raise_signal(signal.SIGTERM)

    assert stopped.value.code == 128 + signal.SIGTERM
    assert signal.getsignal(signal.SIGTERM) == signal.SIG_IGN


def test_the_task_s_copies_come_from_its_three_settings():
    with mock_aws():
        copies = copies_from(configured())

    assert copies.prefix == f"{SOURCE}-restore-check-"


@pytest.mark.parametrize(
    "missing",
    [
        "restore_check_source_db",
        "restore_check_subnet_group",
        "restore_check_security_group",
    ],
)
def test_any_setting_missing_refuses_to_run(missing):
    values = {
        "restore_check_source_db": SOURCE,
        "restore_check_subnet_group": SOURCE,
        "restore_check_security_group": SECURITY_GROUP,
    }
    values[missing] = ""

    with pytest.raises(restore_check.NotConfigured):
        copies_from(load(**values))


def test_a_copy_s_url_keeps_the_login_and_changes_only_the_address():
    copy = Copy("x-restore-check-1", "copy.internal", 6543, False, True, False, 0)

    assert restore_check.copy_url(PRODUCTION_URL, copy) == (
        "postgresql+psycopg://nicheconnect_app:secret@copy.internal:6543/nicheconnect"
    )
