"""Request and response shapes for notifications."""

import uuid
from datetime import datetime, time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from app.core.literals import ensure_same_values
from app.modules.notifications.models import NOTIFICATION_TYPES
from app.modules.notifications.preference_models import DIGEST_CHOICES

NotificationType = Literal[
    "application_received",
    "application_withdrawn",
    "application_shortlisted",
    "application_accepted",
    "application_rejected",
    "memo_sent",
    "memo_accepted",
    "memo_declined",
    "memo_change_requested",
    "memo_cancelled",
    "proof_submitted",
    "proof_approved",
    "proof_auto_approved",
    "proof_revision_requested",
    "payment_marked_paid",
    "payment_confirmed",
    "payment_not_received",
    "invitation_received",
    "invitation_accepted",
    "invitation_declined",
    "invitation_withdrawn",
    "report_resolved",
    "report_received",
    "report_due_soon",
    "report_overdue",
    "content_withheld",
    "content_restored",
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
    "offer_received",
    "offer_accepted",
    "offer_declined",
    "offer_withdrawn",
    "note_added",
    "campaign_alert",
    "product_shipped",
    "product_received",
    "connection_expired",
    "feedback_received",
    "agent_token_created",
    "draft_submitted",
    "draft_approved",
    "draft_auto_approved",
    "draft_changes_requested",
    "team_invite_received",
    "team_joined",
    "team_role_changed",
    "team_removed",
    "brand_changed_hands",
    "brand_offer_received",
    "brand_offer_declined",
    "alert_test",
    "payment_received_less",
    "payment_confirmation_withdrawn",
    "payment_less_answered",
    "payment_claims_disputed",
    "team_sign_in_unusual",
    "sign_in_limited",
    "sign_in_limits_ending",
    "sign_in_proved",
    "recovery_codes_made",
    "recovery_code_used",
    "payment_reference_corrected",
    "payment_sent_again",
    "payment_received_twice",
    "dispute_opened",
    "dispute_entry_added",
    "dispute_closed",
]

ensure_same_values("NotificationType", NotificationType, NOTIFICATION_TYPES)


class NotificationRead(BaseModel):
    """One notification. The app renders the wording from `type` and `details`,
    so the same row can be shown in Tamil or English."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    notification_type: NotificationType
    campaign_id: uuid.UUID | None
    application_id: uuid.UUID | None
    details: dict[str, Any] = Field(
        description=(
            "Values to render the wording with, by type: a campaign title, the "
            "other side's handle. On a brand team (D-148): `acting_first_name`, "
            "the first name of the brand's team member who did it, on a "
            "creator's notice of a person's act; `for_brand_id` and "
            "`for_brand_name` on a team member's copy of a brand's notice; "
            "`reason` on `team_removed` is `handed_over` when you handed the brand "
            "over and were not kept; `role` on `team_role_changed` is the new role, `owner` when the "
            "brand was handed to you. On `brand_changed_hands`: `brand_id`, "
            "`brand_name`, `unfinished_deals` (how many of yours with it are "
            "still open) and `new_owner_first_name`. On `brand_offer_received` "
            "(D-251): `brand_name`; who offers it is on the offer; on "
            "`brand_offer_declined`: `brand_name` and `member_id`. On "
            "`payment_claims_disputed`, to an admin (D-257): `creator_id` and "
            "`brands`, how many deny that creator's claims. On "
            "`team_sign_in_unusual` (someone new may hold their number, so that "
            "sign-in is limited): `for_brand_id`, `for_brand_name`, `whose` (`owner` or "
            "`member`) and, for a member, `unusual_first_name`; on "
            "`sign_in_limits_ending`: `ends_on`, the day that sign-in may do more unless "
            "you say it was not you, or a device signed in before is still signed in; on "
            "`sign_in_proved`, somebody proved a limited sign-in is yours: `how` "
            "(`passkey`, `pass`, `domain` or `vouch`) and `was_locked`, whether that "
            "lifted your lock; on "
            "`recovery_code_used`: `left`, how many still work. Unknown keys may appear: "
            "ignore them"
        )
    )
    read_at: datetime | None
    created_at: datetime


class UnreadCount(BaseModel):
    unread: int = Field(description="How many notifications are unread", examples=[3])


class MarkedRead(BaseModel):
    marked_read: int = Field(description="How many changed from unread", examples=[5])


# --- preferences (D-079) -------------------------------------------------------------------

DigestChoice = Literal["off", "daily"]

ensure_same_values("DigestChoice", DigestChoice, DIGEST_CHOICES)

QUIET_TIME = (
    "A time of day in Tamil Nadu, to the minute (`22:00`). Both ends or neither; "
    "a window may cross midnight."
)


class NotificationPreferencesIn(BaseModel):
    """The whole set of preferences. Saving replaces them all, so a retry is safe."""

    model_config = ConfigDict(extra="forbid")

    quiet_from: time | None = Field(description=QUIET_TIME, examples=["22:00"])
    quiet_until: time | None = Field(description=QUIET_TIME, examples=["08:00"])
    digest: DigestChoice = Field(
        description="`daily` collects every non-urgent notification into one a day"
    )
    digest_hour: int = Field(
        ge=0, le=23, description="The digest's hour, Tamil Nadu time"
    )
    muted_types: list[NotificationType] = Field(
        max_length=len(NOTIFICATION_TYPES),
        description="Kept in the app only, never sent. Urgent types are refused.",
    )

    @model_validator(mode="after")
    def quiet_hours_are_a_window(self) -> NotificationPreferencesIn:
        start, end = self.quiet_from, self.quiet_until
        if (start is None) != (end is None):
            raise PydanticCustomError(
                "quiet_hours_whole", "Give both ends of the quiet hours, or neither"
            )
        for moment in (start, end):
            if moment is not None and (
                moment.second or moment.microsecond or moment.tzinfo is not None
            ):
                raise PydanticCustomError(
                    "quiet_hours_minutes",
                    "Quiet hours are a time of day to the minute, with no time zone",
                )
        if start is not None and start == end:
            raise PydanticCustomError(
                "quiet_hours_empty", "Quiet hours must start and end at different times"
            )
        return self


class NotificationPreferencesRead(BaseModel):
    """How this person is told things outside the app.

    The in-app list keeps every notification whatever is set here. The types
    in `always_sent` arrive at once whatever is set, because a deadline runs
    against the reader.
    """

    quiet_from: str | None = Field(description="HH:MM, Tamil Nadu time")
    quiet_until: str | None = Field(description="HH:MM, Tamil Nadu time")
    digest: DigestChoice
    digest_hour: int
    muted_types: list[NotificationType]
    always_sent: list[NotificationType]
    is_default: bool = Field(description="True until the person saves their own")
    saved_at: datetime | None
