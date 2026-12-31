import uuid
from datetime import datetime, timedelta

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.config import settings
from app.db.base import Base
from app.modules.auth.models.account_return import AccountReturn

# Refresh-token sessions (D-008, D-011). Each refresh rotates the token: the
# old row gets used_at, and a new row joins the same family. Presenting a
# token whose row already has used_at means theft: revoke the whole family,
# but for one retry of a lost reply (`service.REFRESH_RETRY_WINDOW`).
# Only a SHA-256 of the token is stored, never the token itself.


# An admin can suspend people, read phone numbers and withhold anyone's
# content, so a stolen admin session must be short (D-061, D-105). NIST SP
# 800-63B-4 section 2.2 for AAL2: re-authenticate after at most 1 hour idle,
# and 24 hours overall; we take 12, AAL3's overall limit. Each refresh is
# activity, so an admin at work never notices the first; nobody escapes the
# second, however often they refresh.
ADMIN_IDLE_LIMIT = timedelta(hours=1)
ADMIN_SESSION_LIMIT = timedelta(hours=12)
# A brand's or creator's login, however often it is refreshed, ends 30 days
# after it was proven, then a phone code or a passkey again (item 144,
# D-174): NIST SP 800-63B-4 section 2 for AAL1, an overall limit SHALL be
# set and SHOULD be at most 30 days; OWASP ASVS 5.0 7.3.2. Before it, every
# refresh granted 30 more days, so a stolen session never ended.
MEMBER_SESSION_LIMIT = timedelta(days=30)


def refresh_token_expiry(
    role: str,
    now: datetime,
    second_factor_at: datetime | None,
    authenticated_at: datetime,
    holds_until: datetime | None = None,
) -> datetime:
    """When a refresh token issued at `now` stops working.

    Settings decide it for brands and creators (D-008), never past 30 days
    from `authenticated_at`, when the login was proven (D-174), unless
    `holds_until` is later: while a phone change or the account's deletion
    waits, its owner must be able to cancel it from a session they already
    have, since during a SIM swap a new login's code goes to the swapper
    (D-176). An admin's lasts an hour, and never past 12 hours from the
    moment both factors were proven.
    """
    if role != "admin":
        idle_end = now + timedelta(days=settings.refresh_token_expire_days)
        ends = min(idle_end, authenticated_at + MEMBER_SESSION_LIMIT)
        # The hold outlasts both: an owner away from the app for weeks must
        # still find a session to cancel from when they come back.
        return ends if holds_until is None else max(ends, holds_until)
    idle_end = now + ADMIN_IDLE_LIMIT
    if second_factor_at is None:
        return idle_end
    return min(idle_end, second_factor_at + ADMIN_SESSION_LIMIT)


TOKEN_HASH_PATTERN = r"^[0-9a-f]{64}$"  # noqa: S105 - a format check, not a secret

# What the app said it is, at sign-in (item 81, D-114), so its owner can
# tell one session from another. Said by the app, never checked: a list of
# sessions shows it beside when and how each signed in, which an app cannot
# choose.
CLIENT_PLATFORMS: tuple[str, ...] = ("android", "ios", "web")
CLIENT_LABEL_MAX_LENGTH = 60
# Wrong numbers typed when vouching for a limited sign-in (AU1): the last ends it.
MAX_VOUCH_FAILURES = 3


class AuthSession(Base):
    __tablename__ = "auth_session"
    __table_args__ = (
        CheckConstraint(f"token_hash ~ '{TOKEN_HASH_PATTERN}'", name="token_hash_format"),
        CheckConstraint(
            f"client_platform IS NULL OR client_platform IN {CLIENT_PLATFORMS}",
            name="client_platform_allowed",
        ),
        CheckConstraint(
            "client_label IS NULL OR ("
            f"char_length(client_label) BETWEEN 1 AND {CLIENT_LABEL_MAX_LENGTH}"
            " AND client_label = btrim(client_label)"
            " AND client_label !~ '[[:cntrl:]]')",
            name="client_label_shape",
        ),
        CheckConstraint(
            "(client_platform IS NULL) = (client_label IS NULL)",
            name="client_platform_and_label_together",
        ),
        CheckConstraint(
            f"vouch_failures BETWEEN 0 AND {MAX_VOUCH_FAILURES}",
            name="vouch_failures_range",
        ),
        Index(
            "ix_auth_session_untrusted_return_id",
            "untrusted_return_id",
            postgresql_where=text("untrusted_return_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    # CASCADE: sessions mean nothing without their account.
    # Indexed for "log out of all devices".
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Groups one login's chain of rotated tokens. Indexed for family revocation.
    family_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # Set by the service from its injectable clock (refresh_token_expiry()).
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # When the login behind this session proved a second factor, carried
    # unchanged through every rotation, so the 12-hour limit counts from the
    # login, not the last refresh (D-105). NULL means one factor: every
    # brand's and creator's session, and no admin's.
    second_factor_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the login behind this session was proven by a passkey, carried
    # through every rotation like `second_factor_at`, so every token of the
    # session says so (D-113). NULL means a phone code.
    passkey_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the owner said this sign-in was theirs, from a session that signed
    # in before it (D-120), so it leaves the attention list. Carried through
    # every rotation. NULL means not acknowledged.
    sign_in_acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The device the app said it is, at sign-in, carried through every
    # rotation like `passkey_at` (D-114). Both NULL when it said nothing: a
    # login from before D-114, or an app that sends no device.
    client_platform: Mapped[str | None] = mapped_column(String(10), nullable=True)
    client_label: Mapped[str | None] = mapped_column(
        String(CLIENT_LABEL_MAX_LENGTH), nullable=True
    )
    # The return that limits this session (AU1), carried through every
    # rotation. NULL means trusted, so CASCADE, never SET NULL: were a return
    # ever deleted, its sessions end; they never become trusted.
    untrusted_return_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(AccountReturn.id, ondelete="CASCADE"),
        nullable=True,
    )
    # Wrong numbers typed when vouching for this sign-in (AU1), carried through
    # every rotation, so a refresh gives no new tries.
    vouch_failures: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("0")
    )
    # When this limited sign-in asked for the brand's website domain to be
    # checked (AU1), carried through every rotation. NULL: no check waits.
    domain_check_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Nullable on purpose: empty until this token is rotated.
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Nullable on purpose: empty until logout or suspected theft.
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
