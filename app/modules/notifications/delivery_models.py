"""What became of each alert outside the app (E1, D-254).

One row per notice and browser: waiting for its moment, sent, failed or
dropped. The notice itself is never touched, so failing to send can never lose
it. The unique key is why a notice is planned once per browser however often
the job runs; the row holds no address, no name and no text.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base

CHANNELS: tuple[str, ...] = ("push", "email")
STATES: tuple[str, ...] = ("waiting", "sent", "failed", "dropped")
# Why a row ended without being sent.
REASONS: tuple[str, ...] = (
    # Dropped: nothing went wrong.
    "muted",
    "already_seen",
    "too_late",
    "turned_off",
    # Failed: we tried.
    "browser_gone",
    "refused",
    "tries_spent",
)
MAX_TRIES = 3


class NotificationDelivery(Base):
    __tablename__ = "notification_delivery"
    __table_args__ = (
        CheckConstraint(f"channel IN {CHANNELS}", name="channel_allowed"),
        CheckConstraint(f"state IN {STATES}", name="state_allowed"),
        CheckConstraint(f"tries BETWEEN 0 AND {MAX_TRIES}", name="tries_range"),
        CheckConstraint("(state = 'sent') = (sent_at IS NOT NULL)", name="sent_has_time"),
        # A row that ended unsent says why; one waiting or sent has no reason.
        CheckConstraint(
            "(state IN ('failed', 'dropped')) = (reason IS NOT NULL)",
            name="unsent_has_reason",
        ),
        CheckConstraint(f"reason IN {REASONS}", name="reason_allowed"),
        CheckConstraint("char_length(collapse_key) >= 1", name="collapse_key_not_empty"),
        # Planned once per browser. Also the index `notification_id` needs.
        UniqueConstraint("notification_id", "channel", "subscription_id"),
        # What the job asks every minute: what is due.
        Index(
            "ix_notification_delivery_due",
            "send_at",
            postgresql_where=text("state = 'waiting'"),
        ),
        Index("ix_notification_delivery_subscription_id", "subscription_id"),
        # The last hour's tries, to warn when they fail.
        Index(
            "ix_notification_delivery_tried",
            "updated_at",
            postgresql_where=text("state IN ('sent', 'failed')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    # CASCADE: how a notice travelled means nothing without the notice.
    notification_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("notification.id", ondelete="CASCADE"),
        nullable=False,
    )
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    # SET NULL: a browser turned off leaves the record of what it was sent.
    # Nullable for that reason alone.
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("push_subscription.id", ondelete="SET NULL"),
        nullable=True,
    )
    state: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=text("'waiting'")
    )
    urgent: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Rows due together with the same key go as one alert: a deal's updates,
    # or a day's digest.
    collapse_key: Mapped[str] = mapped_column(String(60), nullable=False)
    send_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    tries: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("0")
    )
    reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # When the push service took it: not proof that a screen showed it.
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
