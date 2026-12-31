"""Returns: a sign-in that may be a new holder of the number, not the owner (AU1).

Two tables:
- `account_return`: one row each time a sign-in to an existing account could
  not be trusted (`returning.judge`), open until a proof made before it
  settles who the owner is. At most one is open per account;
- `account_return_alert`: who is told, on which channel, written when the
  return opens. A person who signs in afterwards can neither add themselves
  to it nor take the owner off it.

A session names the return that limits it (`auth_session.untrusted_return_id`).
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base
from app.modules.auth.models.device_token import DeviceToken

RETURN_TRIGGERS: tuple[str, ...] = ("code_gap", "second_side", "passkey_reset")
RETURN_BANDS: tuple[str, ...] = ("stranger_possible", "stranger_unlawful")
# What settled it: an older passkey, the brand's domain proven afresh, a
# session from before it vouching, a recovery code, or the person saying it is not theirs.
# `superseded`: the number may have passed on again, so a new one opened;
# `ended`: the owner ended its last sign-in, or lifted their lock; `moved`: the
# account left the number.
RETURN_CLOSED_BY: tuple[str, ...] = (
    "passkey",
    "pass",
    "domain",
    "vouch",
    "code",
    "not_mine",
    "superseded",
    "ended",
    "moved",
)
# Closed, with nobody proving whose account it is.
SETTLED_BY_NOBODY: tuple[str, ...] = ("superseded", "ended", "moved")
# `team`: a notice in the app to those who run a brand with this person.
# `account`: one to the account itself, which its limited sign-ins never see.
ALERT_CHANNELS: tuple[str, ...] = ("push", "email", "team", "account")
ALERT_KINDS: tuple[str, ...] = ("opened", "day23", "parked", "settled")
LOCK_HASH_PATTERN = r"^[0-9a-f]{64}$"
# In the band where a stranger would hold the number unlawfully, some actions
# open again after this long. In the other band nothing opens by waiting.
HOLDS_LIFT_AFTER = timedelta(days=30)
# The owner is reminded this long before: a week to find a device or a code.
LAST_WARNING = timedelta(days=7)


class AccountReturn(Base):
    __tablename__ = "account_return"
    __table_args__ = (
        CheckConstraint(f"trigger IN {RETURN_TRIGGERS}", name="trigger_allowed"),
        CheckConstraint(f"band IN {RETURN_BANDS}", name="band_allowed"),
        CheckConstraint(
            f"closed_by IS NULL OR closed_by IN {RETURN_CLOSED_BY}",
            name="closed_by_allowed",
        ),
        CheckConstraint(
            "(closed_at IS NULL) = (closed_by IS NULL)", name="closed_says_how"
        ),
        CheckConstraint(
            "closed_at IS NULL OR closed_at >= opened_at", name="closed_after_opened"
        ),
        # Where someone else may lawfully hold the number, waiting proves
        # nothing, so there is no date on which anything opens.
        CheckConstraint(
            "(band = 'stranger_unlawful') = (holds_lift_at IS NOT NULL)",
            name="holds_lift_only_where_unlawful",
        ),
        CheckConstraint(
            "holds_lift_at IS NULL OR holds_lift_at > opened_at",
            name="holds_lift_after_opened",
        ),
        CheckConstraint(
            "last_code_login_before <= opened_at", name="last_login_before_opened"
        ),
        CheckConstraint(
            "locked_at IS NULL OR locked_at >= opened_at", name="locked_after_opened"
        ),
        CheckConstraint(
            f"lock_token_hash IS NULL OR lock_token_hash ~ '{LOCK_HASH_PATTERN}'",
            name="lock_token_hash_format",
        ),
        # One open at a time: two sign-ins at once join the same one.
        Index(
            "uq_account_return_open",
            "account_id",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
        # The account's returns; its first column serves the foreign key.
        Index("ix_account_return_account_id_opened_at", "account_id", "opened_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    # CASCADE: a return means nothing without its account.
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("account.id", ondelete="CASCADE"), nullable=False
    )
    trigger: Mapped[str] = mapped_column(String(20), nullable=False)
    band: Mapped[str] = mapped_column(String(20), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # The last code login that was trusted, as it stood when this opened.
    last_code_login_before: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    # NULL: nothing opens by waiting.
    holds_lift_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # NULL until the owner locks it from an alert.
    locked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Of the single-use link in the alert, never the link itself.
    lock_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # NULL while open.
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    closed_by: Mapped[str | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AccountReturnAlert(Base):
    __tablename__ = "account_return_alert"
    __table_args__ = (
        CheckConstraint(f"channel IN {ALERT_CHANNELS}", name="channel_allowed"),
        CheckConstraint(f"kind IN {ALERT_KINDS}", name="kind_allowed"),
        # Only a push has a phone to go to; it may lose it if the phone goes.
        CheckConstraint(
            "device_token_id IS NULL OR channel = 'push'", name="device_only_for_push"
        ),
        CheckConstraint(
            "sent_at IS NULL OR failed_at IS NULL", name="sent_or_failed_not_both"
        ),
        # Its first column serves the foreign key. One alert of a kind per phone.
        Index(
            "uq_account_return_alert_once",
            "return_id",
            "kind",
            "channel",
            "device_token_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        Index(
            "ix_account_return_alert_device_token_id",
            "device_token_id",
            postgresql_where=text("device_token_id IS NOT NULL"),
        ),
        # What the sending job takes next.
        Index(
            "ix_account_return_alert_waiting",
            "due_at",
            postgresql_where=text("sent_at IS NULL AND failed_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    return_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("account_return.id", ondelete="CASCADE"),
        nullable=False,
    )
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    # CASCADE: an alert to a phone we no longer hold can go nowhere.
    device_token_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(DeviceToken.id, ondelete="CASCADE"),
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
