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
month is an alert the same night, not a surprise on the invoice.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from botocore.exceptions import ClientError

from app.core.deadline import Deadline

MARK = "-restore-check-"
# Polling the copy's state: RDS takes minutes, so once every 30 seconds.
POLL_SECONDS = 30.0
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


def _code(error: ClientError) -> str | None:
    code: str | None = error.response.get("Error", {}).get("Code")
    return code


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
        return f"{self.prefix}{at:%Y%m%d-%H%M}-{suffix}"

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
        """Ask RDS for the copy, restored to exactly `restore_time`, and tagged as it is made."""
        self._own(identifier)
        self._rds.restore_db_instance_to_point_in_time(
            SourceDBInstanceIdentifier=self.source,
            TargetDBInstanceIdentifier=identifier,
            RestoreTime=restore_time,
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
        the deadline passes.
        """
        while True:
            instance = self._describe(identifier)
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
        in any other state (still being made, say), and the ClientError for
        any other refusal.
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
        if state is not None and state != "deleting":
            raise CopyLeft(state)

    def sweep(self, made_before: datetime) -> list[str]:
        """Delete every copy an earlier run left behind; their identifiers.

        Only a copy with this source's name, the tag, and made before
        `made_before`: a run still going (its copy younger than any run may
        last) is left alone, so running twice at once is safe.
        """
        left = [
            instance["DBInstanceIdentifier"]
            for instance in self._instances()
            if instance["DBInstanceIdentifier"].startswith(self.prefix)
            and TAG in instance.get("TagList", [])
            and instance["DBInstanceStatus"] != "deleting"
            and instance.get("InstanceCreateTime") is not None
            and instance["InstanceCreateTime"] < made_before
        ]
        for identifier in left:
            self.delete(identifier)
        return left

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
