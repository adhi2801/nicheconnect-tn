"""The monthly restore test's AWS side and its run (item 90, D-206), against moto's RDS.

Nothing reaches AWS: moto stands in for RDS, and records what each restore
asked for (moto drops a False or a 0, so the request is read as sent). The
database checks are replaced here by a stand-in: they are proven against real
PostgreSQL in `tests/test_restore_check.py`. What is proven here: the copy is
asked for an exact moment, private, unprotected, without backups, tagged, in
the database's own subnet group and security group; it is deleted, and read
back as going, when the checks fail, crash, are interrupted or are stopped by
ECS's signal, and when it never becomes available; a copy RDS will not yet
delete is tried again until AWS allows it or the time SWEEP_AFTER leaves is
spent, and only the stop's grace after ECS's signal (decision A); each
leftover is swept first, on its own, and is itself a failure by its
identifier, while a run still going is never touched, so two runs at once
each delete only their own copy; the sweep-only run deletes what is still
standing; nothing that is not a tagged copy is ever deleted; a slow restore
is a failure and the loss is reported (D3); the task loads only its own
settings and fails without Sentry in staging and production (decisions B,
C); every path writes one result line; and Sentry hears only the monitor's
slug and status.
"""

import json
import random
import signal
import sys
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

from app.core.deadline import Deadline, DeadlinePassed
from app.db import copy_checks, restore_check
from app.db.copy_checks import Findings
from app.db.restore_check import (
    DELETE_BY,
    MONITOR_SLUG,
    NO_SENTRY,
    STOP_GRACE,
    STOPPED,
    SWEEP_MONITOR_SLUG,
    USAGE,
    Outcome,
    copies_from,
    entry,
    heartbeat,
    main,
    mode_from,
    record,
    restore_moment,
    run,
    stop_on_sigterm,
)
from app.db.restore_copy import (
    DELETE_LONGEST_WAIT,
    TAG,
    Copy,
    CopyFailed,
    CopyLeft,
    CopyNotReady,
    DeleteUnconfirmed,
    RestoreCopies,
)
from app.db.restore_settings import RestoreCheckSettings
from tests.core.test_config import load
from tests.core.test_error_tracking import DSN, Collect, stop_tracking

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
    "going". A copy still being made has no `InstanceCreateTime` on AWS;
    moto always sets one, so a birth of None removes it."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self.latest = LATEST
        self.restores: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.state: str | None = None
        self.born: dict[str, datetime | None] = {SOURCE: LONG_AGO}
        self.restore_answer_lost = False
        self.delete_refused: str | None = None
        # One copy's own refusal code and state, beside the ones for all.
        self.refused: dict[str, str] = {}
        self.states: dict[str, str] = {}
        self.listing_fails = False
        # The HTTP status a refused delete comes with (500 and up: RDS's own
        # fault), and a refusal, by code, of the next reads of one copy.
        self.refused_status = 400
        self.describe_refused: list[str] = []
        self.describe_status = 400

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
        identifier = params["DBInstanceIdentifier"]
        self.deleted.append(identifier)
        refused = self.refused.get(identifier, self.delete_refused)
        if refused is not None:
            raise refusal(refused, "DeleteDBInstance", self.refused_status)
        return self._client.delete_db_instance(**params)

    def describe_db_instances(self, **params: Any) -> Any:
        if params and self.describe_refused:
            raise refusal(
                self.describe_refused.pop(0), "DescribeDBInstances", self.describe_status
            )
        found = self._client.describe_db_instances(**params)
        asked = {r["TargetDBInstanceIdentifier"]: r for r in self.restores}
        for instance in found["DBInstances"]:
            identifier = instance["DBInstanceIdentifier"]
            instance["LatestRestorableTime"] = self.latest
            if identifier in self.born:
                born = self.born[identifier]
                if born is None:
                    instance.pop("InstanceCreateTime", None)
                else:
                    instance["InstanceCreateTime"] = born
            if identifier in asked:
                restore = asked[identifier]
                instance["BackupRetentionPeriod"] = restore.get(
                    "BackupRetentionPeriod", 14
                )
                instance["DeletionProtection"] = restore.get("DeletionProtection", False)
            if self.state is not None and "-restore-check-" in identifier:
                instance["DBInstanceStatus"] = self.state
            if identifier in self.states:
                instance["DBInstanceStatus"] = self.states[identifier]
        return found

    def get_paginator(self, name: str) -> Any:
        assert name == "describe_db_instances"
        recording = self

        class Pages:
            def paginate(self) -> Iterator[Any]:
                if recording.listing_fails:
                    raise ClientError(
                        {"Error": {"Code": "Throttling", "Message": "slow down"}},
                        "DescribeDBInstances",
                    )
                yield recording.describe_db_instances()

        return Pages()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def refusal(code: str, operation: str, status: int = 400) -> ClientError:
    """RDS's refusal as botocore raises it: its code, and the HTTP status it came with."""
    return ClientError(
        {
            "Error": {"Code": code, "Message": "refused"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        operation,
    )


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
    rds: Recording,
    identifier: str,
    *,
    born: datetime | None = LONG_AGO,
    tagged: bool = True,
) -> None:
    """A copy as an earlier run would have left it."""
    rds._client.restore_db_instance_to_point_in_time(
        SourceDBInstanceIdentifier=SOURCE,
        TargetDBInstanceIdentifier=identifier,
        RestoreTime=rds.latest,
        **({"Tags": [TAG]} if tagged else {}),
    )
    rds.born[identifier] = born


def checks_find(
    monkeypatch, found: list[str] | BaseException, noted: list[str] | None = None
) -> list[dict[str, Any]]:
    """The database checks replaced: what they were asked, and what they answer."""
    asked: list[dict[str, Any]] = []

    def stand_in(production_url: str, copy_url: str, **kwargs: Any) -> Findings:
        asked.append({"production_url": production_url, "copy_url": copy_url, **kwargs})
        if isinstance(found, BaseException):
            raise found
        return Findings(problems=list(found), noted=list(noted or []))

    checks_are(monkeypatch, stand_in)
    return asked


def checks_are(monkeypatch, checks: Any) -> None:
    """The run's database checks, replaced by `checks` (answering a list or Findings)."""

    def wrapped(production_url: str, copy_url: str, **kwargs: Any) -> Findings:
        found = checks(production_url, copy_url, **kwargs)
        return found if isinstance(found, Findings) else Findings(problems=found)

    monkeypatch.setattr(copy_checks, "database_findings", wrapped)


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
        "DBInstanceClass": "db.t4g.small",
        "DBSubnetGroupName": SOURCE,
        "VpcSecurityGroupIds": [SECURITY_GROUP],
        "PubliclyAccessible": False,
        "DeletionProtection": False,
        "MultiAZ": False,
        "BackupRetentionPeriod": 0,
        "CopyTagsToSnapshot": False,
        "Tags": [{"Key": "purpose", "Value": "restore-check"}],
    }


def test_the_copy_is_one_instance_of_the_source_s_own_class_whatever_rds_would_pick(
    copies, rds
):
    """Cost bounded by the request (review 4, finding 3): no standby, the source's class."""
    rds._client.modify_db_instance(
        DBInstanceIdentifier=SOURCE,
        DBInstanceClass="db.t4g.medium",
        ApplyImmediately=True,
    )

    copies.start(copies.name(NOVEMBER, "0a1b"), LATEST)

    (asked,) = rds.restores
    assert (asked["DBInstanceClass"], asked["MultiAZ"]) == ("db.t4g.medium", False)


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


def test_a_read_throttled_while_waiting_is_not_ready_yet_and_read_again(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.describe_refused = ["Throttling", "ThrottlingException"]
    clock = Clock()

    copy = copies.wait(identifier, Deadline(600, clock), clock.sleep)

    assert copy.identifier == identifier
    assert clock.slept == [30.0, 30.0]


def test_a_read_failing_on_rds_s_side_while_waiting_is_read_again(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.describe_refused = ["InternalFailure"]
    rds.describe_status = 503
    clock = Clock()

    assert copies.wait(identifier, Deadline(600, clock), clock.sleep).identifier == (
        identifier
    )
    assert clock.slept == [30.0]


def test_a_read_throttled_until_the_deadline_is_a_copy_not_ready(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.describe_refused = ["Throttling"] * 10
    clock = Clock()

    with pytest.raises(CopyNotReady):
        copies.wait(identifier, Deadline(95, clock), clock.sleep)

    assert clock.slept == [30.0, 30.0, 30.0, 5.0]


def test_a_read_refused_for_good_while_waiting_is_raised_at_once(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.describe_refused = ["AccessDenied"]
    clock = Clock()

    with pytest.raises(ClientError):
        copies.wait(identifier, Deadline(600, clock), clock.sleep)

    assert clock.slept == []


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

    swept = copies.sweep(made_before=LATEST - timedelta(hours=2))

    assert (swept.deleted, swept.left, swept.found) == ([old], {}, 1)
    assert swept.untagged == [untagged]
    assert identifiers(rds) == {SOURCE, untagged, young, other}
    assert rds.deleted == [old]


def test_a_copy_named_one_but_not_tagged_fails_the_sweep_and_is_never_deleted(
    rds, caplog
):
    """Review 4, finding 2a: the sweep-only run cannot pass while one stands."""
    untagged = f"{SOURCE}-restore-check-20261031-2100-0c1d"
    leftover(rds, untagged, tagged=False)
    copies = RestoreCopies(
        rds, source=SOURCE, subnet_group=SOURCE, security_group=SECURITY_GROUP
    )
    caplog.set_level("INFO", logger="app.db.restore_check")

    outcome = restore_check.sweep_only(copies, now=lambda: NOVEMBER)

    assert not outcome.ok
    assert outcome.problems == [
        f"copy: {untagged} named like a copy, not tagged; check it by hand"
    ]
    assert (outcome.swept, rds.deleted) == (0, [])
    assert untagged in identifiers(rds)
    assert f"restore_check.left copy={untagged}" in caplog.messages


def test_a_leftover_that_cannot_be_deleted_is_named_and_the_others_still_go(copies, rds):
    stuck = f"{SOURCE}-restore-check-20261031-2100-0a1b"
    refused = f"{SOURCE}-restore-check-20261031-2100-0c1d"
    gone = f"{SOURCE}-restore-check-20261031-2100-0e1f"
    for identifier in (stuck, refused, gone):
        leftover(rds, identifier)
    rds.refused = {stuck: "InvalidDBInstanceState", refused: "AccessDenied"}
    rds.states = {stuck: "creating"}

    swept = copies.sweep(made_before=LATEST - timedelta(hours=2))

    assert swept.deleted == [gone]
    assert swept.left == {stuck: "still creating", refused: "not deleted (ClientError)"}
    assert swept.found == 3
    assert gone not in identifiers(rds)


def test_a_tagged_old_copy_already_being_deleted_is_left_to_rds(copies, rds):
    going = f"{SOURCE}-restore-check-20261031-2100-0a1b"
    leftover(rds, going)
    rds.states = {going: "deleting"}

    swept = copies.sweep(made_before=LATEST - timedelta(hours=2))

    assert (swept.deleted, swept.left, swept.making, swept.found) == ([], {}, [], 0)
    assert rds.deleted == []


def test_a_tagged_copy_with_no_moment_of_making_is_named_and_never_swept(copies, rds):
    """On AWS a copy still being made has no InstanceCreateTime: its age is unknown.

    Asked for an hour before the sweep (its name says so), a run may still be
    making it.
    """
    making = f"{SOURCE}-restore-check-20261120-1900-0a1b"
    old = f"{SOURCE}-restore-check-20261031-2100-0c1d"
    leftover(rds, making, born=None)
    leftover(rds, old)
    rds.states = {making: "creating"}

    swept = copies.sweep(made_before=LATEST - timedelta(hours=2))

    assert (swept.making, swept.deleted, swept.found) == ([making], [old], 1)
    assert rds.deleted == [old]
    assert making in identifiers(rds)


def test_a_copy_still_being_made_is_a_noted_line_not_a_failure(rds, monkeypatch, caplog):
    """Asked for 30 minutes before the sweep: a run may still be making it."""
    making = f"{SOURCE}-restore-check-20261130-2030-0a1b"
    leftover(rds, making, born=None)
    rds.states = {making: "creating"}
    copies = RestoreCopies(
        rds, source=SOURCE, subnet_group=SOURCE, security_group=SECURITY_GROUP
    )

    outcome = restore_check.sweep_only(copies, now=lambda: NOVEMBER)

    assert outcome.ok
    assert outcome.noted == [f"copy: {making} still being made, not swept"]
    assert (outcome.swept, rds.deleted) == (0, [])


@pytest.mark.parametrize(
    ("asked", "why"),
    [
        ("20261130-1859", "still being made, asked for at 2026-11-30 18:59 UTC"),
        ("2026113x-1859", "still being made, its name holds no time"),
    ],
)
def test_a_copy_still_being_made_longer_than_any_run_lasts_fails_the_sweep(
    rds, asked, why
):
    """Review 4, finding 2b: older than SWEEP_AFTER by its name, it is a problem, never deleted."""
    stalled = f"{SOURCE}-restore-check-{asked}-0a1b"
    young = f"{SOURCE}-restore-check-20261130-1901-0c1d"
    # Asked for at exactly 19:00, the cut-off itself: not before it, so a run
    # may still be making it (review 5, finding 8: the boundary).
    edge = f"{SOURCE}-restore-check-20261130-1900-0e1f"
    # Not tagged, but already being deleted: left to RDS, never named untagged.
    going = f"{SOURCE}-restore-check-20261031-2100-0f2a"
    for identifier in (stalled, young, edge):
        leftover(rds, identifier, born=None)
    leftover(rds, going, tagged=False)
    rds.states = {
        stalled: "creating",
        young: "creating",
        edge: "creating",
        going: "deleting",
    }
    copies = RestoreCopies(
        rds, source=SOURCE, subnet_group=SOURCE, security_group=SECURITY_GROUP
    )

    # NOVEMBER less SWEEP_AFTER (120 minutes) is 19:00 UTC.
    outcome = restore_check.sweep_only(copies, now=lambda: NOVEMBER)

    assert outcome.problems == [
        f"copy: {stalled} {why}, longer than any run lasts; check it by hand"
    ]
    assert sorted(outcome.noted) == sorted(
        f"copy: {copy} still being made, not swept" for copy in (young, edge)
    )
    assert (outcome.swept, rds.deleted) == (0, [])


def test_a_state_rds_will_not_read_for_any_other_reason_is_raised(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.delete_refused = "InvalidDBInstanceState"
    rds.describe_refused = ["AccessDenied"]

    with pytest.raises(ClientError, match="AccessDenied"):
        copies.delete(identifier)


# --- a delete RDS accepted whose state cannot be read (finding 6) ------------------------------


def test_a_delete_accepted_whose_state_cannot_be_read_is_unconfirmed_never_left(
    copies, rds
):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.describe_refused = ["AccessDenied"]

    with pytest.raises(DeleteUnconfirmed, match="ClientError"):
        copies.delete(identifier)

    assert rds.deleted == [identifier]


def test_a_swept_copy_whose_state_cannot_be_read_is_named_to_check_not_to_delete(
    copies, rds
):
    unread = f"{SOURCE}-restore-check-20261031-2100-0a1b"
    leftover(rds, unread)
    rds.describe_refused = ["AccessDenied"]

    found, problems, noted = restore_check.leftover_problems(
        copies, made_before=LATEST - timedelta(hours=2)
    )

    assert problems == [
        f"copy: {unread} left by an earlier run, its delete was accepted, its state"
        " not read (ClientError); check it is gone"
    ]
    assert (found, noted, rds.deleted) == (1, [], [unread])


def test_a_run_whose_delete_was_accepted_but_not_read_back_says_check_it_is_gone(
    copies, rds, monkeypatch
):
    def checks(production_url: str, copy_url: str, **kwargs: Any) -> list[str]:
        rds.describe_refused = ["AccessDenied"]
        return []

    checks_are(monkeypatch, checks)

    outcome = a_run(copies)

    identifier = rds.restores[0]["TargetDBInstanceIdentifier"]
    assert outcome.problems == [
        "copy: its delete was accepted, its state not read (ClientError);"
        f" check {identifier} is gone"
    ]
    assert "not deleted" not in outcome.problems[0]


# --- deleting while RDS refuses (decision A) -----------------------------------------------


def test_a_copy_still_being_made_is_deleted_as_soon_as_rds_allows(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.delete_refused = "InvalidDBInstanceState"
    rds.state = "creating"
    clock = Clock()

    def sleep(seconds: float) -> None:
        clock.sleep(seconds)
        if clock.now >= 90:  # made after three polls
            rds.delete_refused = None
            rds.state = None

    copies.delete_when_allowed(identifier, Deadline(600, clock), sleep)

    # 30 s, then twice as long: allowed at 90 s, the third try.
    assert clock.slept == [30.0, 60.0]
    assert rds.deleted == [identifier] * 3
    assert identifier not in identifiers(rds)


def test_a_copy_still_refused_at_the_deadline_is_a_copy_left(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.delete_refused = "InvalidDBInstanceState"
    rds.state = "creating"
    clock = Clock()

    with pytest.raises(CopyLeft, match="creating"):
        copies.delete_when_allowed(identifier, Deadline(75, clock), clock.sleep)

    assert clock.slept == [30.0, 45.0]
    assert len(rds.deleted) == 3


def test_the_waits_between_tries_double_to_four_minutes_and_end_at_the_deadline(
    copies, rds
):
    """Decision A: bounded, with backoff; never a wait past the deadline."""
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.delete_refused = "InvalidDBInstanceState"
    rds.state = "creating"
    clock = Clock()

    with pytest.raises(CopyLeft):
        copies.delete_when_allowed(
            identifier, Deadline(DELETE_BY.total_seconds(), clock), clock.sleep
        )

    assert clock.slept[:6] == [30.0, 60.0, 120.0, 240.0, 240.0, 240.0]
    assert max(clock.slept) == DELETE_LONGEST_WAIT == 240.0
    assert sum(clock.slept) == DELETE_BY.total_seconds()
    # 6,900 s: 450 s to reach 4 minutes, then 26 of them and the rest.
    assert len(clock.slept) == 31
    assert len(rds.deleted) == len(clock.slept) + 1


def test_any_other_refusal_is_raised_at_once_without_waiting(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.delete_refused = "AccessDenied"
    clock = Clock()

    with pytest.raises(ClientError):
        copies.delete_when_allowed(identifier, Deadline(600, clock), clock.sleep)

    assert clock.slept == []


@pytest.mark.parametrize(
    ("code", "status"),
    [("Throttling", 400), ("ThrottlingException", 400), ("InternalFailure", 500)],
)
def test_a_delete_refused_by_throttling_or_rds_s_own_fault_is_tried_again(
    copies, rds, code, status
):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.delete_refused = code
    rds.refused_status = status
    clock = Clock()

    def sleep(seconds: float) -> None:
        clock.sleep(seconds)
        rds.delete_refused = None

    copies.delete_when_allowed(identifier, Deadline(600, clock), sleep)

    assert clock.slept == [30.0]
    assert rds.deleted == [identifier] * 2
    assert identifier not in identifiers(rds)


def test_a_delete_throttled_until_the_deadline_is_raised_there(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.delete_refused = "Throttling"
    clock = Clock()

    with pytest.raises(ClientError, match="Throttling"):
        copies.delete_when_allowed(identifier, Deadline(75, clock), clock.sleep)

    assert clock.slept == [30.0, 45.0]


def test_a_refusal_with_a_client_s_status_is_not_tried_again(copies, rds):
    """Only a 5xx is RDS's own fault: a 4xx of any other code is raised at once."""
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.delete_refused = "InvalidParameterCombination"
    rds.refused_status = 499
    clock = Clock()

    with pytest.raises(ClientError):
        copies.delete_when_allowed(identifier, Deadline(600, clock), clock.sleep)

    assert clock.slept == []


def test_a_throttled_read_after_an_accepted_delete_is_read_again_and_passes(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.describe_refused = ["Throttling"]
    clock = Clock()

    copies.delete_when_allowed(identifier, Deadline(600, clock), clock.sleep)

    # Tried again after 30 s: RDS answers that the copy is gone.
    assert clock.slept == [30.0]
    assert rds.deleted == [identifier] * 2


def test_a_read_refused_for_good_after_an_accepted_delete_is_not_tried_again(copies, rds):
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    rds.describe_refused = ["AccessDenied"]
    clock = Clock()

    with pytest.raises(DeleteUnconfirmed):
        copies.delete_when_allowed(identifier, Deadline(600, clock), clock.sleep)

    assert clock.slept == []


def test_a_read_throttled_until_the_deadline_after_an_accepted_delete_is_unconfirmed(
    copies, rds
):
    """Never "not deleted": RDS took the delete; only reading it back kept failing."""
    identifier = copies.name(NOVEMBER, "0a1b")
    copies.start(identifier, LATEST)
    clock = Clock()
    rds.describe_refused = ["Throttling"]

    def sleep(seconds: float) -> None:
        clock.sleep(seconds)
        # The copy is going: RDS calls each later delete busy, and the read
        # that would say so is throttled every time.
        rds.describe_refused = ["Throttling"]
        rds.delete_refused = "InvalidDBInstanceState"

    with pytest.raises(DeleteUnconfirmed, match="ClientError"):
        copies.delete_when_allowed(identifier, Deadline(75, clock), sleep)

    assert clock.slept == [30.0, 45.0]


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


def test_time_running_out_during_the_checks_names_the_checks_not_the_restore(
    copies, rds, monkeypatch
):
    checks_find(monkeypatch, DeadlinePassed("a statement on the copy or production"))

    outcome = a_run(copies)

    assert outcome.problems == [
        "checks: not done within 90 minutes, cut at a statement on the copy or production"
    ]
    assert outcome.rto == timedelta(minutes=38)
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

    assert outcome.problems == [
        f"copy: {SOURCE}-restore-check-20261031-2100-0a1b left by an earlier run, deleted now"
    ]
    assert outcome.swept == 1
    assert identifiers(rds) == {SOURCE}


def test_a_window_rds_will_not_answer_fails_the_run_and_keeps_the_leftovers_found(
    copies, rds, monkeypatch
):
    """Nothing is restored, and the line still names each leftover the sweep found."""
    asked = checks_find(monkeypatch, [])
    gone = f"{SOURCE}-restore-check-20261031-2100-0a1b"
    leftover(rds, gone)

    def no_window() -> tuple[datetime, datetime]:
        raise ClientError(
            {"Error": {"Code": "Throttling", "Message": "slow down"}},
            "DescribeDBInstances",
        )

    monkeypatch.setattr(copies, "window", no_window)

    outcome = a_run(copies)

    assert outcome.problems == [
        f"copy: {gone} left by an earlier run, deleted now",
        "restore: window not read (ClientError)",
    ]
    assert (outcome.swept, rds.restores, asked) == (1, [], [])


def test_a_leftover_that_cannot_be_deleted_is_named_and_the_test_carries_on(
    copies, rds, monkeypatch
):
    asked = checks_find(monkeypatch, [])
    stuck = f"{SOURCE}-restore-check-20261031-2100-0a1b"
    leftover(rds, stuck)
    rds.refused = {stuck: "AccessDenied"}

    outcome = a_run(copies)

    assert outcome.problems == [
        f"copy: {stuck} left by an earlier run, not deleted (ClientError); delete it by hand"
    ]
    assert outcome.swept == 1
    assert len(asked) == 1
    assert identifiers(rds) == {SOURCE, stuck}


def test_leftovers_that_cannot_be_listed_are_a_problem_and_the_test_carries_on(
    copies, rds, monkeypatch
):
    asked = checks_find(monkeypatch, [])
    rds.listing_fails = True

    outcome = a_run(copies)

    assert outcome.problems == ["copy: leftovers not listed (ClientError)"]
    assert outcome.swept is None
    assert len(asked) == 1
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

    checks_are(monkeypatch, checks)

    first = a_run(copies)

    (other,) = second
    assert (first.problems, other.problems) == ([], [])
    assert first_still_there == [True]
    names = [restore["TargetDBInstanceIdentifier"] for restore in rds.restores]
    assert len(set(names)) == 2
    assert identifiers(rds) == {SOURCE}


def test_a_copy_still_standing_when_its_time_is_spent_fails_the_run(
    copies, rds, monkeypatch
):
    """Tried again, the wait doubling, until DELETE_BY from the run's start, then named."""

    def checks(production_url: str, copy_url: str, **kwargs: Any) -> list[str]:
        rds.delete_refused = "InvalidDBInstanceState"
        rds.state = "modifying"
        return []

    checks_are(monkeypatch, checks)
    clock = Clock()

    outcome = a_run(copies, clock)

    identifier = rds.restores[0]["TargetDBInstanceIdentifier"]
    assert outcome.problems == [
        f"copy: still modifying after its delete was asked; delete {identifier} by hand"
    ]
    # 115 minutes: 5 before SWEEP_AFTER, when a later run may sweep it.
    assert clock.now == DELETE_BY.total_seconds() == 115 * 60


def test_a_copy_rds_lets_go_of_later_is_deleted_and_the_run_passes(
    copies, rds, monkeypatch
):
    def checks(production_url: str, copy_url: str, **kwargs: Any) -> list[str]:
        rds.delete_refused = "InvalidDBInstanceState"
        rds.state = "backing-up"
        return []

    checks_are(monkeypatch, checks)
    clock = Clock()

    def sleep(seconds: float) -> None:
        clock.sleep(seconds)
        if clock.now >= 600:
            rds.delete_refused = None
            rds.state = None

    outcome = run(
        copies,
        production_url=PRODUCTION_URL,
        heads={HEAD},
        revisions={HEAD, OLDER},
        now=times(at(1), at(2), at(40), at(45)),
        sleep=sleep,
        rng=random.Random(7),
        clock=clock,
    )

    assert outcome.ok
    # Tries at 0, 30, 90, 210, 450 and 690 s: the first after RDS let go.
    assert clock.now == 690
    assert identifiers(rds) == {SOURCE}


def test_after_ecs_s_stop_the_delete_waits_only_the_stop_s_grace(
    copies, rds, monkeypatch
):
    def stopped(production_url: str, copy_url: str, **kwargs: Any) -> list[str]:
        rds.delete_refused = "InvalidDBInstanceState"
        rds.state = "creating"
        raise SystemExit(143)

    checks_are(monkeypatch, stopped)
    clock = Clock()

    outcome = a_run(copies, clock)

    identifier = rds.restores[0]["TargetDBInstanceIdentifier"]
    assert outcome.problems == [
        STOPPED,
        f"copy: still creating after its delete was asked; delete {identifier} by hand",
    ]
    # 90 of the 120 seconds ECS gives before SIGKILL (stopTimeout).
    assert clock.now == STOP_GRACE.total_seconds() == 90


def test_a_stop_during_the_delete_still_names_the_copy(copies, rds, monkeypatch):
    def checks(production_url: str, copy_url: str, **kwargs: Any) -> list[str]:
        rds.delete_refused = "InvalidDBInstanceState"
        rds.state = "creating"
        return []

    checks_are(monkeypatch, checks)

    def stop(seconds: float) -> None:
        raise SystemExit(143)

    outcome = run(
        copies,
        production_url=PRODUCTION_URL,
        heads={HEAD},
        revisions={HEAD, OLDER},
        now=times(at(1), at(2), at(40), at(45)),
        sleep=stop,
        rng=random.Random(7),
        clock=Clock(),
    )

    identifier = rds.restores[0]["TargetDBInstanceIdentifier"]
    assert outcome.problems == [
        STOPPED,
        f"copy: its delete was cut short; delete {identifier} by hand",
    ]


def test_noted_results_are_kept_and_do_not_fail_the_run(copies, monkeypatch):
    checks_find(monkeypatch, [], noted=["rights: campaign grants the wrong rights"])

    outcome = a_run(copies)

    assert outcome.ok
    assert outcome.noted == ["rights: campaign grants the wrong rights"]


def test_a_copy_rds_refuses_to_delete_fails_the_run(copies, rds, monkeypatch):
    def checks(production_url: str, copy_url: str, **kwargs: Any) -> list[str]:
        rds.delete_refused = "AccessDenied"
        return []

    checks_are(monkeypatch, checks)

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
        ' "latest": true, "mode": "restore", "noted": [], "ok": true, "problems": [],'
        ' "restore_time": "2026-11-30T20:55:00+00:00", "rpo_report_only": true,'
        ' "rpo_seconds": 120, "rpo_target_seconds": 300, "rto_seconds": 2280,'
        ' "rto_target_seconds": 3600}'
    )


def test_noted_results_are_written_and_a_sweep_says_its_mode(caplog):
    caplog.set_level("INFO", logger="app.db.restore_check")

    record(outcome(noted=["pgvector: not installed"]), "sweep")

    (line,) = caplog.messages
    assert '"noted": ["pgvector: not installed"]' in line
    assert '"mode": "sweep"' in line
    assert [r.levelname for r in caplog.records] == ["INFO"]


def test_a_failure_is_also_an_error_line(caplog):
    caplog.set_level("INFO", logger="app.db.restore_check")

    record(outcome(problems=["dbos: schema missing"], rto=None))

    assert [r.levelname for r in caplog.records] == ["INFO", "ERROR"]
    assert '"rto_seconds": null' in caplog.messages[0]


@pytest.fixture
def sent() -> Iterator[Collect]:
    # Started and stopped with nothing an earlier test left (stop_tracking).
    stop_tracking()
    transport = Collect()
    assert restore_check.init_error_tracking(
        load(sentry_dsn=DSN, app_release="abc1234", environment="production"),
        transport=transport,
    )
    try:
        yield transport
    finally:
        stop_tracking()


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


def test_the_sweep_checks_in_with_its_own_monitor_and_schedule(sent):
    started = heartbeat(MonitorStatus.IN_PROGRESS, mode="sweep")
    heartbeat(MonitorStatus.OK, check_in_id=started, duration=3.0, mode="sweep")

    first, last = check_ins(sent)
    assert first["monitor_slug"] == last["monitor_slug"] == SWEEP_MONITOR_SLUG
    assert first["monitor_config"]["schedule"] == {
        "type": "crontab",
        "value": "30 6 1 * *",
    }
    assert first["monitor_config"]["timezone"] == "Asia/Kolkata"


# --- the entry point --------------------------------------------------------------------------


def settings(**overrides: Any) -> RestoreCheckSettings:
    """The task's own settings, nothing from a .env: only what infra gives it."""
    values: dict[str, Any] = {"database_url": PRODUCTION_URL} | overrides
    return RestoreCheckSettings(_env_file=None, **values)  # type: ignore[call-arg]


def given(monkeypatch, rds: Recording) -> None:
    """main's copies on the recording client, which reads a copy back as AWS makes it.

    Production answers the pre-flight; the tests of the pre-flight itself
    replace this answer, or reach a real address.
    """
    monkeypatch.setattr(copy_checks, "production_problem", lambda production_url: None)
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

    def heard(status: str, *, mode: str = "restore", **_: Any) -> str:
        said.append(status if mode == "restore" else f"{mode}:{status}")
        return "check-in"

    monkeypatch.setattr(restore_check, "heartbeat", heard)
    return said


def configured(**overrides: Any) -> RestoreCheckSettings:
    return settings(
        restore_check_source_db=SOURCE,
        restore_check_subnet_group=SOURCE,
        restore_check_security_group=SECURITY_GROUP,
        **overrides,
    )


def test_unconfigured_it_does_nothing_and_still_writes_its_line(
    monkeypatch, caplog, sigterm
):
    said = statuses(monkeypatch)
    caplog.set_level("INFO", logger="app.db.restore_check")

    assert main(settings()) == 1
    assert said == ["in_progress", "error"]
    assert "restore_check.crashed" in caplog.messages
    assert result_line(caplog) == {
        "checked_seconds": None,
        "copies_swept": None,
        "latest": None,
        "mode": "restore",
        "noted": [],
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
    assert caplog.messages[0] == "restore_check.started mode=restore"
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

    checks_are(monkeypatch, stopped)

    assert main(configured()) == 1
    assert said == ["in_progress", "error"]
    assert identifiers(rds) == {SOURCE}
    line = result_line(caplog)
    assert line["problems"] == [STOPPED]
    assert line["rpo_seconds"] is not None


def test_a_stop_before_any_copy_is_made_still_checks_in_and_writes_the_line(
    rds, monkeypatch, caplog, sigterm
):
    """ECS's stop while leftovers are being listed: nothing is restored."""
    said = statuses(monkeypatch)
    given(monkeypatch, rds)
    caplog.set_level("INFO", logger="app.db.restore_check")

    def stopped(self: RestoreCopies, made_before: datetime) -> Any:
        raise SystemExit(143)

    monkeypatch.setattr(RestoreCopies, "sweep", stopped)

    assert main(configured()) == 1
    assert said == ["in_progress", "error"]
    assert (rds.restores, rds.deleted) == ([], [])
    assert result_line(caplog)["problems"] == [STOPPED]


def test_a_stop_during_the_first_check_in_still_writes_the_line(
    rds, monkeypatch, caplog, sigterm
):
    given(monkeypatch, rds)
    caplog.set_level("INFO", logger="app.db.restore_check")

    def heard(status: str, **_: Any) -> str:
        raise SystemExit(143)

    monkeypatch.setattr(restore_check, "heartbeat", heard)

    assert main(configured()) == 1
    assert rds.restores == []
    assert result_line(caplog)["problems"] == [STOPPED]


def test_a_stop_during_the_last_check_in_writes_no_second_line(
    rds, monkeypatch, caplog, sigterm
):
    given(monkeypatch, rds)
    checks_find(monkeypatch, [])
    caplog.set_level("INFO", logger="app.db.restore_check")
    said: list[str] = []

    def heard(status: str, **_: Any) -> str:
        said.append(status)
        if status != MonitorStatus.IN_PROGRESS:
            raise SystemExit(143)
        return "check-in"

    monkeypatch.setattr(restore_check, "heartbeat", heard)

    assert main(configured()) == 1
    assert said == ["in_progress", "ok"]
    # One line, the run's own, which passed; the stop came after it.
    assert result_line(caplog)["problems"] == []
    assert identifiers(rds) == {SOURCE}


def test_a_stop_after_the_run_but_before_its_line_adds_the_stop_to_it(
    rds, monkeypatch, caplog, sigterm
):
    statuses(monkeypatch)
    given(monkeypatch, rds)
    checks_find(monkeypatch, ["dbos: schema missing"])
    caplog.set_level("INFO", logger="app.db.restore_check")
    writing = restore_check.record
    calls: list[int] = []

    def record(outcome: Outcome, mode: Any = "restore") -> None:
        calls.append(1)
        if len(calls) == 1:
            raise SystemExit(143)
        writing(outcome, mode)

    monkeypatch.setattr(restore_check, "record", record)

    assert main(configured()) == 1
    assert result_line(caplog)["problems"] == ["dbos: schema missing", STOPPED]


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
        copies_from(settings(**values))


def test_a_restore_without_database_url_refuses_before_anything_is_made(
    rds, monkeypatch, caplog, sigterm
):
    said = statuses(monkeypatch)
    given(monkeypatch, rds)
    leftover(rds, f"{SOURCE}-restore-check-20261031-2100-0a1b")
    caplog.set_level("INFO", logger="app.db.restore_check")

    assert main(configured(database_url=None)) == 1
    assert said == ["in_progress", "error"]
    assert (rds.restores, rds.deleted) == ([], [])
    assert result_line(caplog)["problems"] == ["crashed: NotConfigured"]


# The real pre-flight, kept before any test replaces it (given).
REACH_PRODUCTION = copy_checks.production_problem


@pytest.mark.parametrize(
    ("production_url", "problem"),
    [
        # Nothing listens on port 1. Linux refuses at once (OperationalError);
        # Windows retries a refused connection until the connect timeout, which
        # psycopg raises as ConnectionTimeout (each seen, 7 December 2026).
        (
            "postgresql+psycopg://nicheconnect_app:secret@127.0.0.1:1/nicheconnect",
            "database: could not connect to production ("
            + ("ConnectionTimeout" if sys.platform == "win32" else "OperationalError")
            + ")",
        ),
        # A port that is not a number fails as a ValueError, whose message would
        # quote the URL: only its type is named (review 5, finding 4).
        (
            "postgresql+psycopg://nicheconnect_app:secret@127.0.0.1:notaport/nicheconnect",
            "database: DATABASE_URL is not a database URL (ValueError)",
        ),
        (
            "not a database url",
            "database: DATABASE_URL is not a database URL (ArgumentError)",
        ),
    ],
)
def test_production_out_of_reach_stops_the_restore_before_any_copy_is_made(
    rds, monkeypatch, caplog, sigterm, production_url, problem
):
    """Review 4, finding 5: the pre-flight, real, before RDS is asked for anything."""
    said = statuses(monkeypatch)
    given(monkeypatch, rds)
    monkeypatch.setattr(copy_checks, "production_problem", REACH_PRODUCTION)
    # One second, not ten: the timeout path is the same, the run is quicker.
    monkeypatch.setattr(copy_checks, "CONNECT_SECONDS", 1)
    asked = checks_find(monkeypatch, [])
    caplog.set_level("INFO", logger="app.db.restore_check")

    assert main(configured(database_url=production_url)) == 1
    assert said == ["in_progress", "error"]
    assert (rds.restores, rds.deleted, asked) == ([], [], [])
    line = result_line(caplog)
    assert line["problems"] == [problem]
    assert not any("secret" in message for message in caplog.messages)


def test_the_pre_flight_is_asked_about_production_s_own_url_before_the_restore(
    rds, monkeypatch, sigterm
):
    statuses(monkeypatch)
    given(monkeypatch, rds)
    checks_find(monkeypatch, [])
    seen: list[tuple[str, int]] = []

    def reached(production_url: str) -> None:
        seen.append((production_url, len(rds.restores)))

    monkeypatch.setattr(copy_checks, "production_problem", reached)

    assert main(configured()) == 0
    assert seen == [(PRODUCTION_URL, 0)]
    assert len(rds.restores) == 1


# --- the sweep-only run (decision A) ----------------------------------------------------------


def test_the_sweep_only_run_deletes_what_is_still_standing_and_restores_nothing(
    rds, monkeypatch, caplog, sigterm
):
    said = statuses(monkeypatch)
    given(monkeypatch, rds)
    left = f"{SOURCE}-restore-check-20261031-2100-0a1b"
    leftover(rds, left)
    caplog.set_level("INFO", logger="app.db.restore_check")

    assert main(configured(), mode="sweep") == 1
    assert said == ["sweep:in_progress", "sweep:error"]
    assert rds.restores == []
    assert identifiers(rds) == {SOURCE}
    assert f"restore_check.swept copy={left}" in caplog.messages
    line = result_line(caplog)
    assert (line["mode"], line["copies_swept"]) == ("sweep", 1)
    assert line["problems"] == [f"copy: {left} left by an earlier run, deleted now"]


def test_the_sweep_only_run_with_nothing_standing_passes_and_spares_a_young_copy(
    rds, monkeypatch, sigterm
):
    """Given no DATABASE_URL, as its task is (restore_check.tf)."""
    said = statuses(monkeypatch)
    given(monkeypatch, rds)
    monkeypatch.setattr(restore_check, "utc_now", lambda: NOVEMBER)
    young = f"{SOURCE}-restore-check-20261130-2030-0a1b"
    leftover(rds, young, born=NOVEMBER - timedelta(minutes=30))

    assert main(configured(database_url=None), mode="sweep") == 0
    assert said == ["sweep:in_progress", "sweep:ok"]
    assert young in identifiers(rds)
    assert rds.deleted == []


@pytest.mark.parametrize(
    ("arguments", "mode"), [([], "restore"), (["--sweep-only"], "sweep")]
)
def test_the_mode_comes_from_the_command_line(arguments, mode):
    assert mode_from(arguments) == mode


@pytest.mark.parametrize("arguments", [["--sweep"], ["--sweep-only", "x"], ["now"]])
def test_any_other_command_line_fails_with_its_line_before_anything_runs(
    arguments, monkeypatch, caplog
):
    ran: list[str] = []
    monkeypatch.setattr(restore_check, "main", lambda **kwargs: ran.append("main") or 0)
    monkeypatch.setattr(restore_check, "configure_logging", lambda log_format: None)
    caplog.set_level("INFO", logger="app.db.restore_check")

    assert mode_from(arguments) is None
    assert entry(arguments) == 1
    assert ran == []
    line = result_line(caplog)
    assert (line["mode"], line["ok"], line["problems"]) == (None, False, [USAGE])


@pytest.mark.parametrize(
    ("arguments", "mode"), [([], "restore"), (["--sweep-only"], "sweep")]
)
def test_a_known_command_line_runs_its_mode(arguments, mode, monkeypatch):
    ran: list[str] = []
    monkeypatch.setattr(
        restore_check, "main", lambda **kwargs: ran.append(kwargs["mode"]) or 0
    )

    assert entry(arguments) == 0
    assert ran == [mode]


# --- Sentry required where it matters (decision B) ---------------------------------------------


@pytest.mark.parametrize("mode", ["restore", "sweep"])
@pytest.mark.parametrize("environment", ["staging", "production"])
def test_without_sentry_in_staging_or_production_it_exits_1_at_its_start(
    rds, monkeypatch, caplog, sigterm, environment, mode
):
    """Decision B: nothing is restored, swept or checked in; the line says why."""
    said = statuses(monkeypatch)
    given(monkeypatch, rds)
    asked = checks_find(monkeypatch, [])
    leftover(rds, f"{SOURCE}-restore-check-20261031-2100-0a1b")
    caplog.set_level("INFO", logger="app.db.restore_check")

    assert main(configured(environment=environment), mode=mode) == 1
    assert said == []
    assert (rds.restores, rds.deleted, asked) == ([], [], [])
    line = result_line(caplog)
    assert (line["mode"], line["ok"], line["problems"]) == (mode, False, [NO_SENTRY])
    assert not any(m.startswith("restore_check.started") for m in caplog.messages)


@pytest.mark.parametrize(
    ("environment", "dsn"), [("production", DSN), ("staging", DSN), ("local", None)]
)
def test_with_sentry_where_needed_a_passing_run_passes(
    rds, monkeypatch, sigterm, environment, dsn
):
    statuses(monkeypatch)
    given(monkeypatch, rds)
    checks_find(monkeypatch, [])
    monkeypatch.setattr(restore_check, "init_error_tracking", lambda config: True)

    assert main(configured(environment=environment, sentry_dsn=dsn)) == 0


# --- its own settings (decision C) --------------------------------------------------------------


def test_settings_it_cannot_read_end_in_one_line_holding_only_their_error_s_type(
    monkeypatch, caplog, tmp_path
):
    """A refused setting's error quotes values; only its type reaches the line."""
    monkeypatch.setenv("DATABASE_URL", PRODUCTION_URL)
    monkeypatch.setenv("SENTRY_DSN", "https://not-a-dsn.example/1")
    monkeypatch.chdir(tmp_path)  # no .env here
    formats: list[str] = []
    monkeypatch.setattr(restore_check, "configure_logging", formats.append)
    caplog.set_level("INFO", logger="app.db.restore_check")

    assert main() == 1
    assert formats == ["json"]
    assert result_line(caplog)["problems"] == ["settings: ValidationError"]
    assert "restore_check.unconfigured error=ValidationError" in caplog.messages
    assert not any("secret" in m or "not-a-dsn" in m for m in caplog.messages)


def test_a_copy_s_url_keeps_the_login_and_changes_only_the_address():
    copy = Copy("x-restore-check-1", "copy.internal", 6543, False, True, False, 0)

    assert restore_check.copy_url(PRODUCTION_URL, copy) == (
        "postgresql+psycopg://nicheconnect_app:secret@copy.internal:6543/nicheconnect"
    )
