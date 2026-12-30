"""The browsers a person turned alerts on in (E1, D-254).

One row per browser: the address its push service gave it, and the two keys
that let only that browser read what we send (`app/core/web_push.py`). The
phones' twin is `device_token`, and the same rules hold: one owner at a time,
the most recently seen kept, and gone when the session that turned it on ends.

The address and both keys are personal data and secrets: never logged, never
in a URL or an answer, and only the browser's name and dates in the export.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.web_push import (
    AUTH_SECRET_BYTES,
    MAX_ENDPOINT_LENGTH,
    PUBLIC_KEY_BYTES,
)
from app.db.base import Base

# What the browser is, so a person knows which one they are turning off.
# Worked out by the website from the browser itself, never free text.
PUSH_BROWSERS: tuple[str, ...] = ("chrome", "safari", "firefox", "edge", "other")
MAX_SUBSCRIPTIONS_PER_ACCOUNT = 10


class PushSubscription(Base):
    __tablename__ = "push_subscription"
    __table_args__ = (
        CheckConstraint(f"browser IN {PUSH_BROWSERS}", name="browser_allowed"),
        # The known push services are held by the code, in one place; the
        # database holds that whatever is called is called over HTTPS.
        CheckConstraint("starts_with(endpoint, 'https://')", name="endpoint_https"),
        CheckConstraint(
            f"octet_length(public_key) = {PUBLIC_KEY_BYTES}", name="public_key_length"
        ),
        CheckConstraint(
            f"octet_length(auth_secret) = {AUTH_SECRET_BYTES}",
            name="auth_secret_length",
        ),
        # An account's browsers, most recently seen first: for the cap and the
        # sender. Also the index the foreign key needs (database.md section 5).
        Index(
            "ix_push_subscription_account_id_last_seen_at", "account_id", "last_seen_at"
        ),
        # A session's browsers, removed when the session ends (D-116).
        Index("ix_push_subscription_session_id", "session_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    # CASCADE: a person's own browsers go with their account.
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("account.id", ondelete="CASCADE"), nullable=False
    )
    browser: Mapped[str] = mapped_column(String(10), nullable=False)
    # Unique: one browser, one owner at a time.
    endpoint: Mapped[str] = mapped_column(
        String(MAX_ENDPOINT_LENGTH), nullable=False, unique=True
    )
    public_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    auth_secret: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    # The session that turned it on: its login's family id (`sid`, D-114).
    # Not a foreign key: a family is not a row of its own.
    session_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    # When the website last confirmed it: it does on every visit.
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
