"""The monthly restore test's scratch copy, on AWS (item 90): restore, wait, delete.

Only the RDS calls live here; what is checked on the copy, and the run that
ties it together, is `app/db/restore_check.py`.

The copy is made by point-in-time restore from this environment's own
database into its private subnets and its database security group, never
public, with no deletion protection and no backups of its own, so it is cheap
and nothing stops its deletion. It is encrypted because the source is: RDS
restores an encrypted instance only as an encrypted one, and the check reads
that back rather than trusting it. It is always asked for an exact moment,
never "the latest", so the moment recorded is the one RDS restored to.

Every copy is named `<source>-restore-check-<time>-<4 hex>` and tagged
`purpose=restore-check` as it is made, and this file refuses to delete
anything without that name: the task's IAM role
(infra/modules/app/restore_check.tf) grants deletion only on that name and
only with that tag, and this is the same rule written a second time, so a
bug here can never reach production's own database. The random ending keeps
two runs started in the same minute apart, so neither deletes the other's.

A delete is read back: one RDS refuses, or that leaves the copy standing in
any state but `deleting`, raises `CopyLeft`, so a copy that would bill for a
month is an alert the same night, not a surprise on the invoice. RDS refuses
to delete a copy still being made (or modified, or backed up), so the run's
own delete is tried again, after 30 seconds and then twice as long each time
up to 4 minutes, until AWS allows it or its time is spent (decision A). A
delete refused because RDS is throttling, or failing on its own side (5xx),
is tried again the same way, as is reading back a delete RDS accepted: both
pass. A delete RDS accepted whose state still cannot be read raises
`DeleteUnconfirmed`, so it is never reported as "not deleted". Only the
delete is tried again, never the whole run (Adhi, 3 December 2026), since a
run tried again would make a second copy. A copy still standing is swept,
by name and tag, by the
sweep-only run a few hours later, and each leftover is deleted, or reported
by its identifier, on its own, so one that cannot be deleted never stops the
others or the test; a copy still being made (RDS gives it no moment of
making yet) is never swept, only named, and is itself a problem once the
minute its name holds is older than any run may last; and a copy-named
database without the tag is never deleted, only named as a problem.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from botocore.exceptions import ClientError

from app.core.deadline import Deadline

MARK = "-restore-check-"
# The minute a copy was asked for, as its name holds it (UTC).
NAME_MINUTE = "%Y%m%d-%H%M"
# Polling the copy's state: RDS takes minutes, so once every 30 seconds.
POLL_SECONDS = 30.0
# Trying a refused delete again (decision A): after 30 seconds, then twice as
# long each time, never more than 4 minutes apart, so a copy RDS lets go of
# soon is deleted soon, and one still being made for half an hour costs a
# few calls rather than sixty. The run's deadline bounds the whole.
DELETE_FIRST_WAIT = 30.0
DELETE_LONGEST_WAIT = 240.0
# States from which a restore never becomes available on its own.
DEAD_STATES = frozenset(
    {
        "failed",
        "incompatible-network",
        "incompatible-parameters",
        "incompatible-restore",
        "inaccessible-encryption-credentials",
        "storage-full",
    }
)
# What RDS answers for a copy that does not exist (the error's code, and the
# fault's name some SDKs report).
NOT_FOUND = frozenset({"DBInstanceNotFound", "DBInstanceNotFoundFault"})
# What RDS answers when the copy cannot be deleted in its present state: it is
# already being deleted, or still being made. Which one is read back.
BUSY = "InvalidDBInstanceState"
# RDS asking for fewer calls: it passes, so a delete refused with it is tried
# again within the deadline, as is one RDS failed on its own side (a 5xx).
THROTTLED = frozenset({"Throttling", "ThrottlingException"})
# The earliest moment is kept an hour inside the window, so a restore asked
# for near its edge is never refused because the edge moved meanwhile.
WINDOW_MARGIN = timedelta(hours=1)
TAG = {"Key": "purpose", "Value": "restore-check"}


class CopyFailed(RuntimeError):
    """The restore stopped in a state it never leaves (the state is the message)."""


class CopyNotReady(TimeoutError):
    """The copy was not available before the run's time limit."""


class CopyLeft(RuntimeError):
    """A copy still standing after its delete was asked for (its state is the message)."""


class DeleteUnconfirmed(RuntimeError):
    """RDS accepted the delete, but the copy's state could not be read back.

    The message is the read's error type: the copy is most likely going,
    so it is never reported as "not deleted".
    """


@dataclass(frozen=True)
class Copy:
    """The facts about a copy the run checks or connects with."""

    identifier: str
    host: str
    port: int
    public: bool
    encrypted: bool
    deletion_protection: bool
    backups_kept_days: int


@dataclass(frozen=True)
class Swept:
    """What a sweep found: the leftovers deleted, and those still standing, each with why."""

    deleted: list[str] = field(default_factory=list)
    left: dict[str, str] = field(default_factory=dict)
    # Deletes RDS accepted whose state could not be read back, each with why.
    unknown: dict[str, str] = field(default_factory=dict)
    # Tagged copies with no moment of making yet: still being made, never swept.
    making: list[str] = field(default_factory=list)
    # Tagged copies still being made long after they were asked for, or
    # whose name holds no time, each with why: never swept, but a problem.
    stalled: dict[str, str] = field(default_factory=dict)
    # Named like a copy but not tagged as one: never deleted (the role could
    # not, and should not), but a problem, to be checked by hand.
    untagged: list[str] = field(default_factory=list)

    @property
    def found(self) -> int:
        """Every leftover the sweep tried to delete, whatever came of it."""
        return len(self.deleted) + len(self.left) + len(self.unknown)


def _code(error: ClientError) -> str | None:
    code: str | None = error.response.get("Error", {}).get("Code")
    return code


def passing(error: ClientError) -> bool:
    """Whether RDS's refusal may pass on its own: throttling, or a fault on its side (5xx)."""
    if _code(error) in THROTTLED:
        return True
    status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return isinstance(status, int) and status >= 500


class RestoreCopies:
    """Scratch copies of one source database, made and removed through RDS."""

    def __init__(
        self, rds: Any, *, source: str, subnet_group: str, security_group: str
    ) -> None:
        self._rds = rds
        self.source = source
        self._subnet_group = subnet_group
        self._security_group = security_group

    @property
    def prefix(self) -> str:
        """The start of every copy's name: the only names this class may delete."""
        return f"{self.source}{MARK}"

    def name(self, at: datetime, suffix: str) -> str:
        """The copy's identifier for a run started at `at` (UTC), `suffix` its random ending."""
        return f"{self.prefix}{at.strftime(NAME_MINUTE)}-{suffix}"

    def requested(self, identifier: str) -> datetime | None:
        """The minute a copy was asked for, read from its name; None if it holds none."""
        stamp = identifier.removeprefix(self.prefix)[: len("20261201-0230")]
        try:
            return datetime.strptime(stamp, NAME_MINUTE).replace(tzinfo=UTC)
        except ValueError:
            return None

    def window(self) -> tuple[datetime, datetime]:
        """The earliest and the latest moment the source can be restored to.

        RDS names the latest; the earliest is the retention period back from
        it, or the instance's birth if younger, kept an hour inside.
        """
        source = self._describe(self.source)
        latest: datetime = source["LatestRestorableTime"]
        earliest = max(
            latest - timedelta(days=int(source["BackupRetentionPeriod"])),
            source["InstanceCreateTime"],
        )
        return min(earliest + WINDOW_MARGIN, latest), latest

    def start(self, identifier: str, restore_time: datetime) -> None:
        """Ask RDS for the copy, restored to exactly `restore_time`, and tagged as it is made.

        Its cost is bounded by what is asked, never left to RDS's defaults:
        one instance (no standby in a second zone) of exactly the source's
        class, read from the source as it is now, so a copy never costs more
        an hour than the database it proves.
        """
        self._own(identifier)
        instance_class = self._describe(self.source)["DBInstanceClass"]
        self._rds.restore_db_instance_to_point_in_time(
            SourceDBInstanceIdentifier=self.source,
            TargetDBInstanceIdentifier=identifier,
            RestoreTime=restore_time,
            DBInstanceClass=instance_class,
            DBSubnetGroupName=self._subnet_group,
            VpcSecurityGroupIds=[self._security_group],
            PubliclyAccessible=False,
            DeletionProtection=False,
            MultiAZ=False,
            BackupRetentionPeriod=0,
            CopyTagsToSnapshot=False,
            Tags=[TAG],
        )

    def wait(
        self,
        identifier: str,
        deadline: Deadline,
        sleep: Callable[[float], None],
    ) -> Copy:
        """The copy once RDS says it is available.

        Raises CopyFailed on a state RDS never leaves, and CopyNotReady once
        the deadline passes. A read refused in a way that passes on its own
        (throttling, a 5xx) is read as "not ready yet" and tried again at the
        next poll; any other refusal is raised at once.
        """
        while True:
            try:
                instance = self._describe(identifier)
            except ClientError as error:
                if not passing(error):
                    raise
            else:
                state = instance["DBInstanceStatus"]
                if state == "available":
                    return Copy(
                        identifier=identifier,
                        host=instance["Endpoint"]["Address"],
                        port=int(instance["Endpoint"]["Port"]),
                        public=bool(instance["PubliclyAccessible"]),
                        encrypted=bool(instance["StorageEncrypted"]),
                        deletion_protection=bool(instance["DeletionProtection"]),
                        backups_kept_days=int(instance["BackupRetentionPeriod"]),
                    )
                if state in DEAD_STATES:
                    raise CopyFailed(state)
            if deadline.expired():
                raise CopyNotReady(identifier)
            sleep(deadline.capped(POLL_SECONDS))

    def delete(self, identifier: str) -> None:
        """Delete a copy, with no final snapshot, and read back that it is going.

        One already gone is fine, and so is one RDS calls busy because it is
        already being deleted. Raises CopyLeft when the copy is still there
        in any other state (still being made, say), the ClientError for any
        other refusal, and DeleteUnconfirmed when RDS accepted the delete but
        the state cannot be read back.
        """
        self._own(identifier)
        try:
            self._rds.delete_db_instance(
                DBInstanceIdentifier=identifier,
                SkipFinalSnapshot=True,
                DeleteAutomatedBackups=True,
            )
        except ClientError as error:
            code = _code(error)
            if code in NOT_FOUND:
                return
            if code != BUSY:
                raise
            state = self._state(identifier)
        else:
            try:
                state = self._state(identifier)
            except Exception as error:
                raise DeleteUnconfirmed(type(error).__name__) from error
        if state is not None and state != "deleting":
            raise CopyLeft(state)

    def delete_when_allowed(
        self,
        identifier: str,
        deadline: Deadline,
        sleep: Callable[[float], None],
    ) -> None:
        """Delete a copy, trying again with a growing wait while RDS leaves it standing.

        RDS refuses to delete a copy that is still being made, modified or
        backed up, and allows it once that ends; so a `CopyLeft` is waited
        out, 30 seconds and then twice as long each time up to 4 minutes,
        until the deadline, and raised only once the last try at the
        deadline still leaves the copy standing (decision A). A refusal that
        passes on its own (throttling, a 5xx) is waited out the same way, on
        the delete or on reading its state back after it was accepted (the
        next try finds the copy going, or gone); any other is raised at
        once: waiting would not change it. Only the delete is ever tried
        again, never the whole run, which would make a second copy.
        """
        wait = DELETE_FIRST_WAIT
        # Once RDS has accepted a delete, a later failure to read the copy
        # back is DeleteUnconfirmed, never "not deleted".
        accepted = False
        while True:
            try:
                self.delete(identifier)
            except CopyLeft:
                if deadline.expired():
                    raise
            except DeleteUnconfirmed as unread:
                accepted = True
                cause = unread.__cause__
                if not (isinstance(cause, ClientError) and passing(cause)):
                    raise
                if deadline.expired():
                    raise
            except ClientError as error:
                if not passing(error) or deadline.expired():
                    if accepted:
                        raise DeleteUnconfirmed(type(error).__name__) from error
                    raise
            else:
                return
            sleep(deadline.capped(wait))
            wait = min(wait * 2, DELETE_LONGEST_WAIT)

    def sweep(self, made_before: datetime) -> Swept:
        """Delete every copy an earlier run left behind, each on its own.

        Only a copy with this source's name, the tag, and made before
        `made_before`: a run still going (its copy younger than any run may
        last) is left alone, so running twice at once is safe. One already
        being deleted is left to RDS. One with no moment of making is still
        being made (RDS sets it once the copy exists), so it is never
        deleted: it is named in `making` while the minute its name holds is
        after `made_before` (a run may still be making it), and in `stalled`
        once that minute is before it, or the name holds none, since no run
        lasts that long. One named like a copy but not tagged is never
        deleted, and named in `untagged`. A leftover that cannot be deleted
        is kept in `left` with why, by its identifier, and the others are
        still tried.
        """
        old = []
        swept = Swept()
        for instance in self._instances():
            identifier = instance["DBInstanceIdentifier"]
            if not identifier.startswith(self.prefix):
                continue
            if instance["DBInstanceStatus"] == "deleting":
                continue
            if TAG not in instance.get("TagList", []):
                swept.untagged.append(identifier)
                continue
            made = instance.get("InstanceCreateTime")
            if made is not None:
                if made < made_before:
                    old.append(identifier)
                continue
            requested = self.requested(identifier)
            if requested is None:
                swept.stalled[identifier] = "still being made, its name holds no time"
            elif requested < made_before:
                swept.stalled[identifier] = (
                    f"still being made, asked for at {requested:%Y-%m-%d %H:%M} UTC"
                )
            else:
                swept.making.append(identifier)
        for identifier in old:
            try:
                self.delete(identifier)
            except CopyLeft as standing:
                swept.left[identifier] = f"still {standing}"
            except DeleteUnconfirmed as unread:
                swept.unknown[identifier] = (
                    f"its delete was accepted, its state not read ({unread})"
                )
            except Exception as error:
                swept.left[identifier] = f"not deleted ({type(error).__name__})"
            else:
                swept.deleted.append(identifier)
        return swept

    def _own(self, identifier: str) -> None:
        if not identifier.startswith(self.prefix):
            raise ValueError(f"not a restore-check copy of {self.source}: {identifier}")

    def _describe(self, identifier: str) -> dict[str, Any]:
        found: dict[str, Any] = self._rds.describe_db_instances(
            DBInstanceIdentifier=identifier
        )["DBInstances"][0]
        return found

    def _state(self, identifier: str) -> str | None:
        """The copy's state, or None once RDS no longer knows it."""
        try:
            state: str = self._describe(identifier)["DBInstanceStatus"]
        except ClientError as error:
            if _code(error) in NOT_FOUND:
                return None
            raise
        return state

    def _instances(self) -> Iterator[dict[str, Any]]:
        for page in self._rds.get_paginator("describe_db_instances").paginate():
            yield from page["DBInstances"]
