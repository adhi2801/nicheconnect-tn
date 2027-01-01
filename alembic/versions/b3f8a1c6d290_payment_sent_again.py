"""a brand answers that it sent the money again (item 160)

Approved by Adhi on 1 January 2027. This migration:

- creates `payment_sent_again`: what the brand answered each time the creator
  said a payment never came, at most three for a payment. Append-only, by
  trigger and by permission, as deal notes are;
- adds `payment_status.received_twice_at`, when the creator said both came;
- widens the deal record's kinds and the notification types.

Each widened check is added NOT VALID and validated after the transaction
(database.md section 6). Re-runnable: a failure while validating leaves the rest
done and the revision unstamped, and each step is skipped or repeated safely.

Data impact: none on existing rows.

Downgrade: refuses while any answer, any "both came", or a sealed entry of one
exists: they are what each side can prove, and the record's entries cannot be
removed at all. Otherwise it deletes the notices and reverses each step.

Revision ID: b3f8a1c6d290
Revises: a7d2c95e1b48
Create Date: 2027-01-01 23:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b3f8a1c6d290"
down_revision: str | Sequence[str] | None = "a7d2c95e1b48"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "payment_sent_again"
TWICE = "received_twice_at"
TWICE_CHECK = "ck_payment_status_received_twice_confirmed"
ADDED_KINDS = (
    "payment_sent_again",
    "payment_received_twice",
    "payment_received_twice_withdrawn",
)
ADDED_TYPES = ("payment_sent_again", "payment_received_twice")
APP_WRITER = "app_writer"
TRIGGERS = (
    ("no_update_or_delete", "BEFORE UPDATE OR DELETE", "FOR EACH ROW"),
    ("no_truncate", "BEFORE TRUNCATE", "FOR EACH STATEMENT"),
)
# The UPI number in a reference, exactly as `payment_status`'s own index has it.
UPI_NUMBER = "coalesce(substring(reference, '(?<![0-9])(?!91[6-9][0-9]{9}(?![0-9]))[0-9]{12,}'), regexp_replace(substring(reference, '(?<![0-9])(?!91[6-9][0-9]{9}(?![0-9]))(?:[0-9]{4}[ ./:#_-]{0,3}[0-9]{4}[ ./:#_-]{0,3}[0-9]{4}|[0-9]{6}[ ./:#_-]{0,3}[0-9]{6}|[0-9]{3}[ ./:#_-]{0,3}[0-9]{3}[ ./:#_-]{0,3}[0-9]{3}[ ./:#_-]{0,3}[0-9]{3})(?![0-9])'), '[^0-9]', '', 'g'), substring(reference, '[0-9]{12,}'))"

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
    "payment_reference_corrected",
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
    "payment_reference_corrected",
    "dispute_opened",
    "dispute_entry_added",
    "dispute_closed",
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
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("payment_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.SmallInteger(), nullable=False),
        sa.Column("answer", sa.String(24), nullable=False),
        sa.Column("method", sa.String(16), nullable=True),
        sa.Column("reference", sa.String(32), nullable=True),
        sa.Column("earlier_payment", sa.String(16), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=False),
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
            "answer IN ('sent_again', 'bank_says_arrived')",
            name=op.f(f"ck_{TABLE}_answer_allowed"),
        ),
        sa.CheckConstraint(
            "method IS NULL OR method IN ('upi', 'bank_transfer', 'cash')",
            name=op.f(f"ck_{TABLE}_method_allowed"),
        ),
        sa.CheckConstraint(
            "earlier_payment IS NULL OR earlier_payment IN ('came_back', 'unsettled')",
            name=op.f(f"ck_{TABLE}_earlier_payment_allowed"),
        ),
        sa.CheckConstraint(
            "(answer = 'sent_again' AND method IS NOT NULL"
            " AND reference IS NOT NULL AND earlier_payment IS NOT NULL)"
            " OR (answer = 'bank_says_arrived' AND method IS NULL"
            " AND reference IS NULL AND earlier_payment IS NULL)",
            name=op.f(f"ck_{TABLE}_sent_again_says_how"),
        ),
        sa.CheckConstraint(
            "reference IS NULL OR char_length(btrim(reference)) > 0",
            name=op.f(f"ck_{TABLE}_reference_not_blank"),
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
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_{TABLE}_upi_digits ON {TABLE} "
        f"(({UPI_NUMBER})) WHERE method = 'upi'"
    )
    for name, when, each in TRIGGERS:
        op.execute(
            f"CREATE OR REPLACE TRIGGER {TABLE}_{name} {when} ON {TABLE} "
            f"{each} EXECUTE FUNCTION append_only_refuse_change()"
        )
    # The default privileges gave app_writer every row right; an answer is only
    # ever read and added.
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {TABLE} FROM {APP_WRITER}")
    op.execute(
        f"ALTER TABLE payment_status ADD COLUMN IF NOT EXISTS {TWICE} timestamptz"
    )
    checks = _lists((*OLD_KINDS, *ADDED_KINDS), (*OLD_TYPES, *ADDED_TYPES))
    _swap(
        (
            *checks,
            (
                "payment_status",
                TWICE_CHECK,
                f"{TWICE} IS NULL OR (confirmed_at IS NOT NULL AND {TWICE} >= confirmed_at)",
            ),
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    # Each gone already when an earlier try stopped while validating.
    answers = 0
    if bind.execute(sa.text(f"SELECT to_regclass('{TABLE}')")).scalar_one() is not None:
        answers = bind.execute(sa.text(f"SELECT count(*) FROM {TABLE}")).scalar_one()
    sealed = bind.execute(
        sa.text(f"SELECT count(*) FROM deal_record_entry WHERE kind IN {ADDED_KINDS}")
    ).scalar_one()
    if answers or sealed:
        raise RuntimeError(
            f"{answers} answers to a payment that never came, and {sealed} sealed "
            "entries about one, exist. They are what each side can prove, and the "
            "record's entries cannot be removed at all; settle them deliberately, as "
            "the owner, if that is really intended."
        )
    op.execute(f"DELETE FROM notification WHERE notification_type IN {ADDED_TYPES}")
    op.execute(f"ALTER TABLE payment_status DROP CONSTRAINT IF EXISTS {TWICE_CHECK}")
    op.execute(f"ALTER TABLE payment_status DROP COLUMN IF EXISTS {TWICE}")
    op.drop_table(TABLE, if_exists=True)
    _swap(_lists(OLD_KINDS, OLD_TYPES))
