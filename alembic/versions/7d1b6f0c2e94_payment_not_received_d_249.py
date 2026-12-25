"""the creator says a payment has not arrived (D-249)

Approved by Adhi on 25 December 2026 (D-249, the outsider review's PP1, and
the fix its independent review asked for): the creator's own answer to a
payment the brand marked sent, which no act of the brand's can stop or undo.
This migration:

- adds `payment_status.not_received_at`, nullable with no default, so adding
  it rewrites nothing, and its check: only a payment marked sent and not
  confirmed can hold it, and not from before it was marked;
- widens the deal record's kinds with `payment_not_received` and
  `payment_not_received_withdrawn`, and the notification types with
  `payment_not_received`, each check swapped NOT VALID.

All three checks are validated after the transaction (database.md section 6).
Re-runnable: a failure while validating leaves the rest done and the revision
unstamped, and each step is skipped or repeated safely.

Data impact: none on existing rows.

Downgrade: refuses while any payment holds the answer, or any sealed entry
records one: both are what the creator can prove, and the record's entries
cannot be removed at all. Otherwise it deletes the notices and reverses each
step.

Revision ID: 7d1b6f0c2e94
Revises: e14399d07e9f
Create Date: 2026-12-25 15:20:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "7d1b6f0c2e94"
down_revision: Union[str, None] = "e14399d07e9f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ADDED_KINDS = ("payment_not_received", "payment_not_received_withdrawn")
ADDED_TYPE = "payment_not_received"

# Frozen here, rather than read from the models, so this migration means the
# same thing forever.
OLD_KINDS = (
    "record_started",
    "memo_sent",
    "memo_change_requested",
    "memo_accepted",
    "memo_declined",
    "memo_cancelled",
    "proof_submitted",
    "proof_approved",
    "proof_auto_approved",
    "proof_revision_requested",
    "proof_file_cleaned",
    "proof_results_read",
    "payment_opened",
    "payment_marked_paid",
    "payment_confirmed",
    "dispute_opened",
    "dispute_entry_added",
    "dispute_closed",
    "note_added",
    "product_shipped",
    "product_received",
    "feedback_given",
    "draft_submitted",
    "draft_approved",
    "draft_auto_approved",
    "draft_changes_requested",
    "draft_file_cleaned",
    "direct_offer_proposed",
    "direct_offer_accepted",
)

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
)

ANSWER = "ck_payment_status_not_received_after_marked_unconfirmed"


def _lists(kinds: tuple[str, ...], types: tuple[str, ...]) -> tuple[tuple[str, str, str], ...]:
    return (
        ("deal_record_entry", "ck_deal_record_entry_kind_allowed", f"kind IN {kinds}"),
        ("notification", "ck_notification_type_allowed", f"notification_type IN {types}"),
    )


def _swap(checks: tuple[tuple[str, str, str], ...]) -> None:
    """Replace each check, NOT VALID, then validate after the transaction."""
    for table, name, condition in checks:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({condition}) NOT VALID")
    with op.get_context().autocommit_block():
        for table, name, _ in checks:
            op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}")


def upgrade() -> None:
    op.execute(
        "ALTER TABLE payment_status ADD COLUMN IF NOT EXISTS"
        " not_received_at TIMESTAMP WITH TIME ZONE"
    )
    _swap(
        (
            (
                "payment_status",
                ANSWER,
                "not_received_at IS NULL"
                " OR (confirmed_at IS NULL AND marked_paid_at IS NOT NULL"
                " AND not_received_at >= marked_paid_at)",
            ),
            *_lists(OLD_KINDS + ADDED_KINDS, OLD_TYPES + (ADDED_TYPE,)),
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    # Gone already when an earlier try stopped while validating.
    column = bind.execute(
        sa.text(
            "SELECT count(*) FROM information_schema.columns WHERE table_schema ="
            " current_schema() AND table_name = 'payment_status'"
            " AND column_name = 'not_received_at'"
        )
    ).scalar_one()
    answers = column and bind.execute(
        sa.text("SELECT count(*) FROM payment_status WHERE not_received_at IS NOT NULL")
    ).scalar_one()
    sealed = bind.execute(
        sa.text(f"SELECT count(*) FROM deal_record_entry WHERE kind IN {ADDED_KINDS}")
    ).scalar_one()
    if answers or sealed:
        raise RuntimeError(
            f"{answers} payments a creator says never arrived and {sealed} sealed entries "
            "about one exist. They are what the creator can prove, and the record's "
            "entries cannot be removed at all; settle them deliberately, as the "
            "owner, if that is really intended."
        )
    op.execute(f"DELETE FROM notification WHERE notification_type = '{ADDED_TYPE}'")
    # The column's check goes with it.
    op.execute("ALTER TABLE payment_status DROP COLUMN IF EXISTS not_received_at")
    _swap(_lists(OLD_KINDS, OLD_TYPES))
