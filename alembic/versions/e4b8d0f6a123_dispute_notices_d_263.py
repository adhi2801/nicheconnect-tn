"""the other side told when a dispute is raised, added to or closed (D-263)

Approved by Adhi on 31 December 2026. Widens the notification types with three,
and the types a person may mute with one of them, `dispute_entry_added`.

Each widened check is added NOT VALID and validated after the transaction
(database.md section 6). Re-runnable: a failure while validating leaves the rest
done and the revision unstamped, and each step is repeated safely.

Data impact: none on existing rows.

Downgrade: deletes these notices, takes the type out of what people muted, and
puts the old checks back. A notice is a message about a dispute, never the
dispute itself, which stays.

Revision ID: e4b8d0f6a123
Revises: d7a3c5e9f012
Create Date: 2026-12-31 23:30:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "e4b8d0f6a123"
down_revision: str | Sequence[str] | None = "d7a3c5e9f012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADDED = ("dispute_opened", "dispute_entry_added", "dispute_closed")
MUTABLE = "dispute_entry_added"

# Frozen here, rather than read from the models, so this migration means the
# same thing forever.
OLD_TYPES = (
    "application_received",
    "application_withdrawn",
    "memo_accepted",
    "memo_declined",
    "memo_change_requested",
    "proof_submitted",
    "invitation_accepted",
    "invitation_declined",
    "application_shortlisted",
    "application_accepted",
    "application_rejected",
    "memo_sent",
    "proof_approved",
    "proof_auto_approved",
    "proof_revision_requested",
    "payment_marked_paid",
    "invitation_received",
    "invitation_withdrawn",
    "memo_cancelled",
    "payment_confirmed",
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
    "payment_not_received",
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
)

OLD_MUTABLE = (
    "application_received",
    "application_withdrawn",
    "memo_accepted",
    "memo_declined",
    "memo_change_requested",
    "invitation_accepted",
    "invitation_declined",
    "application_shortlisted",
    "application_accepted",
    "application_rejected",
    "proof_approved",
    "proof_auto_approved",
    "invitation_received",
    "invitation_withdrawn",
    "memo_cancelled",
    "payment_confirmed",
    "report_resolved",
    "report_received",
    "content_restored",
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
    "draft_approved",
    "draft_auto_approved",
)


def _swap(types: tuple[str, ...], mutable: tuple[str, ...]) -> None:
    """Replace each check, NOT VALID, then validate after the transaction."""
    listed = ", ".join(f"'{kind}'" for kind in mutable)
    checks = (
        ("notification", "ck_notification_type_allowed", f"notification_type IN {types}"),
        (
            "notification_preference",
            "ck_notification_preference_muted_types_allowed",
            f"muted_types <@ ARRAY[{listed}]::varchar[]",
        ),
    )
    for table, name, condition in checks:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({condition}) NOT VALID"
        )
    with op.get_context().autocommit_block():
        for table, name, _ in checks:
            op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}")


def upgrade() -> None:
    _swap((*OLD_TYPES, *ADDED), (*OLD_MUTABLE, MUTABLE))


def downgrade() -> None:
    op.execute(f"DELETE FROM notification WHERE notification_type IN {ADDED}")
    op.execute(
        "UPDATE notification_preference"
        f" SET muted_types = array_remove(muted_types, '{MUTABLE}')"
        f" WHERE '{MUTABLE}' = ANY (muted_types)"
    )
    _swap(OLD_TYPES, OLD_MUTABLE)
