"""less than agreed arrived, and the brand's answer (D-257)

Approved by Adhi on 30 December 2026. This migration:

- adds six columns to `payment_status`, all nullable with no default, so adding
  them rewrites nothing, and their four checks;
- widens the deal record's kinds and the notification types with four each.

Each check is added NOT VALID and validated after the transaction (database.md
section 6). Re-runnable: a failure while validating leaves the rest done and
the revision unstamped, and each step is skipped or repeated safely.

Data impact: none on existing rows.

Downgrade: refuses while any payment holds one of these answers, or any sealed
entry records one: they are what each side can prove, and the record's entries
cannot be removed at all. Otherwise it deletes the notices and reverses each step.

Revision ID: 5e9c1a7d30b4
Revises: 8d4b27e6c0f9
Create Date: 2026-12-30 22:50:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "5e9c1a7d30b4"
down_revision: str | Sequence[str] | None = "8d4b27e6c0f9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = (
    ("received_less_paise", "BIGINT"),
    ("received_less_at", "TIMESTAMP WITH TIME ZONE"),
    ("brand_answer", "VARCHAR(16)"),
    ("brand_answered_at", "TIMESTAMP WITH TIME ZONE"),
    ("rest_method", "VARCHAR(16)"),
    ("rest_reference", "VARCHAR(32)"),
)
CHECKS = (
    (
        "payment_status",
        "ck_payment_status_received_less_unconfirmed",
        "(received_less_at IS NULL AND received_less_paise IS NULL)"
        " OR (received_less_at IS NOT NULL AND received_less_paise IS NOT NULL"
        " AND received_less_paise > 0 AND received_less_paise < amount_paise"
        " AND confirmed_at IS NULL AND not_received_at IS NULL"
        " AND marked_paid_at IS NOT NULL AND received_less_at >= marked_paid_at)",
    ),
    (
        "payment_status",
        "ck_payment_status_brand_answer_allowed",
        "brand_answer IS NULL OR brand_answer IN ('sent_rest', 'paid_in_full')",
    ),
    (
        "payment_status",
        "ck_payment_status_brand_answer_dated",
        "(brand_answer IS NULL) = (brand_answered_at IS NULL)",
    ),
    (
        "payment_status",
        "ck_payment_status_rest_needs_method_and_reference",
        "(rest_method IS NULL) = (rest_reference IS NULL)"
        " AND (rest_method IS NULL OR rest_method IN ('upi', 'bank_transfer', 'cash'))"
        " AND (brand_answer IS DISTINCT FROM 'sent_rest'"
        " OR rest_reference IS NOT NULL)",
    ),
)

# Frozen here, rather than read from the models, so this migration means the
# same thing forever.
ADDED_KINDS = (
    "payment_received_less",
    "payment_received_less_withdrawn",
    "payment_less_answered",
    "payment_confirmation_withdrawn",
)
ADDED_TYPES = (
    "payment_received_less",
    "payment_confirmation_withdrawn",
    "payment_less_answered",
    "payment_claims_disputed",
)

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
    "payment_not_received",
    "payment_not_received_withdrawn",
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
    "payment_not_received",
    "brand_offer_received",
    "brand_offer_declined",
    "alert_test",
)


def _lists(
    kinds: tuple[str, ...], types: tuple[str, ...]
) -> tuple[tuple[str, str, str], ...]:
    return (
        ("deal_record_entry", "ck_deal_record_entry_kind_allowed", f"kind IN {kinds}"),
        ("notification", "ck_notification_type_allowed", f"notification_type IN {types}"),
    )


def _swap(checks: tuple[tuple[str, str, str], ...]) -> None:
    """Replace each check, NOT VALID, then validate after the transaction."""
    for table, name, condition in checks:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({condition}) NOT VALID"
        )
    with op.get_context().autocommit_block():
        for table, name, _ in checks:
            op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}")


def upgrade() -> None:
    for name, kind in COLUMNS:
        op.execute(f"ALTER TABLE payment_status ADD COLUMN IF NOT EXISTS {name} {kind}")
    _swap((*CHECKS, *_lists(OLD_KINDS + ADDED_KINDS, OLD_TYPES + ADDED_TYPES)))


def downgrade() -> None:
    bind = op.get_bind()
    # Gone already when an earlier try stopped while validating.
    columns = bind.execute(
        sa.text(
            "SELECT count(*) FROM information_schema.columns WHERE table_schema ="
            " current_schema() AND table_name = 'payment_status'"
            " AND column_name = 'received_less_at'"
        )
    ).scalar_one()
    answers = (
        columns
        and bind.execute(
            sa.text(
                "SELECT count(*) FROM payment_status"
                " WHERE received_less_at IS NOT NULL OR brand_answer IS NOT NULL"
            )
        ).scalar_one()
    )
    sealed = bind.execute(
        sa.text(f"SELECT count(*) FROM deal_record_entry WHERE kind IN {ADDED_KINDS}")
    ).scalar_one()
    if answers or sealed:
        raise RuntimeError(
            f"{answers} payments with an answer about less arriving, and {sealed} sealed "
            "entries about one, exist. They are what each side can prove, and the "
            "record's entries cannot be removed at all; settle them deliberately, as "
            "the owner, if that is really intended."
        )
    op.execute(f"DELETE FROM notification WHERE notification_type IN {ADDED_TYPES}")
    # Each column's checks go with it.
    for name, _ in COLUMNS:
        op.execute(f"ALTER TABLE payment_status DROP COLUMN IF EXISTS {name}")
    _swap(_lists(OLD_KINDS, OLD_TYPES))
