"""a notice for the test alert (D-254)

One new kind of notice, `alert_test`: what a person sends themself to see
whether alerts arrive. Approved by Adhi on 30 December 2026 as the test button
of E1 (D-254).

The check on `notification_type` is swapped NOT VALID, then validated after
the transaction, so nobody waits on the table while its rows are read.

Data impact: none on existing rows.

Downgrade: deletes test notices, which record nothing but a button pressed,
and puts the old list back.

Revision ID: 6b1f0e93c7a4
Revises: 2d9c72e684d2
Create Date: 2026-12-30 18:50:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = "6b1f0e93c7a4"
down_revision: str | Sequence[str] | None = "2d9c72e684d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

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
)
CHECK = "ck_notification_type_allowed"


def _types(values: tuple[str, ...]) -> None:
    """Swap the check, NOT VALID, then validate after the transaction."""
    op.execute(f"ALTER TABLE notification DROP CONSTRAINT IF EXISTS {CHECK}")
    op.execute(
        f"ALTER TABLE notification ADD CONSTRAINT {CHECK}"
        f" CHECK (notification_type IN {values}) NOT VALID"
    )
    with op.get_context().autocommit_block():
        op.execute(f"ALTER TABLE notification VALIDATE CONSTRAINT {CHECK}")


def upgrade() -> None:
    _types((*OLD_TYPES, "alert_test"))


def downgrade() -> None:
    op.execute("DELETE FROM notification WHERE notification_type = 'alert_test'")
    _types(OLD_TYPES)
