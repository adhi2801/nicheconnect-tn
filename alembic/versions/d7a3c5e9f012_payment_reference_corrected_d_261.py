"""a mistyped payment reference corrected by the brand (D-261)

Approved by Adhi on 31 December 2026. This migration:

- creates `payment_reference_correction`: what a reference said before each
  correction, at most three for a payment. Append-only, by trigger and by
  permission, as deal notes are;
- widens the deal record's kinds and the notification types with one each.

Each widened check is added NOT VALID and validated after the transaction
(database.md section 6). Re-runnable: a failure while validating leaves the rest
done and the revision unstamped, and each step is skipped or repeated safely.

Data impact: none on existing rows.

Downgrade: refuses while any correction, or a sealed entry of one, exists: they
are what each side can prove, and the record's entries cannot be removed at all.
Otherwise it deletes the notices and reverses each step.

Revision ID: d7a3c5e9f012
Revises: c91f4e7a2b60
Create Date: 2026-12-31 20:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d7a3c5e9f012"
down_revision: str | Sequence[str] | None = "c91f4e7a2b60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "payment_reference_correction"
# One name for both: the sealed entry's kind and the notice's type.
ADDED = "payment_reference_corrected"
APP_WRITER = "app_writer"
TRIGGERS = (
    ("no_update_or_delete", "BEFORE UPDATE OR DELETE", "FOR EACH ROW"),
    ("no_truncate", "BEFORE TRUNCATE", "FOR EACH STATEMENT"),
)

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
    "payment_not_received",
    "payment_not_received_withdrawn",
    "payment_received_less",
    "payment_received_less_withdrawn",
    "payment_less_answered",
    "payment_confirmation_withdrawn",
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
    op.create_table(
        TABLE,
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("uuidv7()"),
            nullable=False,
        ),
        sa.Column("payment_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.SmallInteger(), nullable=False),
        sa.Column("part", sa.String(16), nullable=False),
        sa.Column("previous_method", sa.String(16), nullable=False),
        sa.Column("previous_reference", sa.String(32), nullable=False),
        sa.Column("corrected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "number BETWEEN 1 AND 3", name=op.f(f"ck_{TABLE}_number_allowed")
        ),
        sa.CheckConstraint(
            "part IN ('payment', 'rest')", name=op.f(f"ck_{TABLE}_part_allowed")
        ),
        sa.CheckConstraint(
            "previous_method IN ('upi', 'bank_transfer', 'cash')",
            name=op.f(f"ck_{TABLE}_previous_method_allowed"),
        ),
        sa.CheckConstraint(
            "char_length(btrim(previous_reference)) > 0",
            name=op.f(f"ck_{TABLE}_previous_reference_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payment_status.id"],
            name=op.f(f"fk_{TABLE}_payment_id_payment_status"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        sa.UniqueConstraint("payment_id", "number", name=f"uq_{TABLE}_number"),
        if_not_exists=True,
    )
    for name, when, each in TRIGGERS:
        op.execute(
            f"CREATE OR REPLACE TRIGGER {TABLE}_{name} {when} ON {TABLE} "
            f"{each} EXECUTE FUNCTION append_only_refuse_change()"
        )
    # The default privileges gave app_writer every row right; a correction is
    # only ever read and added.
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {TABLE} FROM {APP_WRITER}")
    _swap(_lists((*OLD_KINDS, ADDED), (*OLD_TYPES, ADDED)))


def downgrade() -> None:
    bind = op.get_bind()
    # Gone already when an earlier try stopped while validating.
    corrected = 0
    if bind.execute(sa.text(f"SELECT to_regclass('{TABLE}')")).scalar_one() is not None:
        corrected = bind.execute(
            sa.text(f"SELECT count(*) FROM {TABLE}")
        ).scalar_one()
    sealed = bind.execute(
        sa.text(f"SELECT count(*) FROM deal_record_entry WHERE kind = '{ADDED}'")
    ).scalar_one()
    if corrected or sealed:
        raise RuntimeError(
            f"{corrected} corrected payment references, and {sealed} sealed entries "
            "about one, exist. They are what each side can prove, and the record's "
            "entries cannot be removed at all; settle them deliberately, as the "
            "owner, if that is really intended."
        )
    op.execute(f"DELETE FROM notification WHERE notification_type = '{ADDED}'")
    op.drop_table(TABLE, if_exists=True)
    _swap(_lists(OLD_KINDS, OLD_TYPES))
