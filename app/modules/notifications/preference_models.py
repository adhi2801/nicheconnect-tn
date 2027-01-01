"""How a person wants to be told things outside the app (D-079).

One row per account, written only when the person saves; no row means the
defaults in preference_service.py. It governs delivery outside the app
(push and WhatsApp, once built). The in-app list always keeps every
notification: it is the record of what happened.

Urgent types, those with a deadline running against the reader, can never
be muted; the database refuses it, not only the API.
"""

import uuid
from datetime import datetime, time

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    SmallInteger,
    String,
    Time,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base
from app.modules.notifications.models import NOTIFICATION_TYPES

# A deadline runs against the reader of each of these, so they always arrive
# at once: an answer is due (memo_sent), a review window runs
# (proof_submitted), the creator has changes to make (proof_revision_requested),
# or the creator's confirmation window runs (payment_marked_paid); or a
# report's legal clock runs against the admins (report_due_soon,
# report_overdue: item 51); or something of theirs was withheld for legal
# reasons, which nobody should learn by finding it gone (content_withheld:
# item 52); or someone may be inside an admin account, which a muted alert
# would hide from the one person who could stop it (item 101); or someone
# may be inside their own account, changing where they are paid, taking a
# copy of their data, or logging everyone out (item 82); or moving their
# account onto another phone number (item 80); or ending one of its
# sessions (item 81).
URGENT_TYPES: tuple[str, ...] = (
    "memo_sent",
    "proof_submitted",
    "proof_revision_requested",
    "payment_marked_paid",
    # A creator says money the brand marked sent never came (D-249).
    "payment_not_received",
    # Less came, or a confirmation was a mistake, and the brand's answer; and a
    # pattern the founders should look at (D-257).
    "payment_received_less",
    "payment_confirmation_withdrawn",
    "payment_less_answered",
    "payment_claims_disputed",
    # The creator may be looking for the wrong number in their bank app (D-261).
    "payment_reference_corrected",
    # Only the creator can say whether it came this time (item 160).
    "payment_sent_again",
    "payment_received_twice",
    # Seven days to answer run from the first, and the second ends it (D-263).
    "dispute_opened",
    "dispute_closed",
    "report_due_soon",
    "report_overdue",
    "content_withheld",
    "admin_signed_in",
    "admin_second_factor_refused",
    "admin_second_factor_changed",
    "upi_change_pending",
    "upi_change_cancelled",
    "data_exported",
    "logged_out_everywhere",
    "phone_change_requested",
    "phone_change_cancelled",
    "phone_changed",
    "phone_change_failed",
    "data_export_ready",
    "data_export_failed",
    "passkey_added",
    "passkey_removed",
    "passkey_reset_requested",
    "passkey_reset_cancelled",
    "passkey_only_changed",
    "session_ended",
    "deletion_requested",
    "deletion_cancelled",
    "deletion_held_by_deals",
    # A token made for an assistant (item 11, D-138): someone holding the
    # account could make one to keep access, so its owner is always told.
    "agent_token_created",
    # A draft waiting for the brand runs against its approval window, and a
    # request for changes holds the creator's work up (item 27, D-140), as
    # proof's do.
    "draft_submitted",
    "draft_changes_requested",
    # Who can act for a business, and who can no longer (item 13, D-148):
    # someone taking over an account could add themselves, so it is told.
    "team_invite_received",
    "team_joined",
    "team_role_changed",
    "team_removed",
    # Who holds the business's account on a deal in progress (D-151): a
    # muted alert would hide exactly the change a creator must know of.
    "brand_changed_hands",
    "brand_offer_received",
    "brand_offer_declined",
    # Asked for this minute, to see whether it comes (D-254).
    "alert_test",
    # Someone new may be holding a member's, or the owner's, number (AU1).
    "team_sign_in_unusual",
    # And to the owner of the account itself, where a limited sign-in cannot see it.
    "sign_in_limited",
    "sign_in_limits_ending",
    "sign_in_proved",
    # If it was not them, somebody holds their account or their codes.
    "recovery_codes_made",
    "recovery_code_used",
)
MUTABLE_TYPES: tuple[str, ...] = tuple(
    kind for kind in NOTIFICATION_TYPES if kind not in URGENT_TYPES
)
DIGEST_CHOICES: tuple[str, ...] = ("off", "daily")


def _sql_array(values: tuple[str, ...]) -> str:
    return "ARRAY[" + ", ".join(f"'{value}'" for value in values) + "]::varchar[]"


class NotificationPreference(Base):
    __tablename__ = "notification_preference"
    __table_args__ = (
        # A quiet window has both ends, or none.
        CheckConstraint(
            "(quiet_from IS NULL) = (quiet_until IS NULL)", name="quiet_hours_whole"
        ),
        # Equal ends would mean "always quiet" or "never": neither is a window.
        CheckConstraint(
            "quiet_from IS NULL OR quiet_from <> quiet_until",
            name="quiet_hours_not_empty",
        ),
        CheckConstraint(f"digest IN {DIGEST_CHOICES}", name="digest_allowed"),
        CheckConstraint("digest_hour BETWEEN 0 AND 23", name="digest_hour_valid"),
        CheckConstraint(
            f"muted_types <@ {_sql_array(MUTABLE_TYPES)}", name="muted_types_allowed"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    # CASCADE: a person's own settings go with their account.
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("account.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    # In Tamil Nadu time. Nullable: NULL in both means no quiet hours.
    quiet_from: Mapped[time | None] = mapped_column(Time, nullable=True)
    quiet_until: Mapped[time | None] = mapped_column(Time, nullable=True)
    digest: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=text("'off'")
    )
    digest_hour: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("19")
    )
    muted_types: Mapped[list[str]] = mapped_column(
        ARRAY(String(40)), nullable=False, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
