"""recovery codes (AU1)

Approved by Adhi on 30 December 2026, for everyone and not only people with a
passkey. A set of eight codes, saved once, proves an account is its owner's
after they lose the phone. This migration:

- creates `recovery_code`, new and empty, so its key, checks and index are
  made whole. Its account's deletion takes its rows (ON DELETE CASCADE): a
  code means nothing without its account;
- lets a return be closed by one (`code`), a second check be asked for making
  a set (`make_recovery_codes`), and two notices be written. Each list's check
  is swapped NOT VALID and validated after the transaction (database.md
  section 6), and each takes everything it took before.

Data impact: none.

Downgrade: refuses while a code still works, since dropping it could leave its
owner with no way back in. Otherwise it drops the table, and what names the
new words: their notices, their spent second checks, and `code` on closed
returns, which then read as closed by a vouch.

Revision ID: e5b1c7d3a940
Revises: ca39bd0286c5
Create Date: 2026-12-30 22:20:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e5b1c7d3a940"
down_revision: str | Sequence[str] | None = "ca39bd0286c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTION = "make_recovery_codes"
KINDS = ("recovery_codes_made", "recovery_code_used")
# Frozen here, so this migration means the same thing forever.
OLD_ACTIONS = (
    "set_upi_id",
    "download_export",
    "log_out_everywhere",
    "change_phone",
    "add_passkey",
    "remove_passkey",
    "passkey_only",
    "end_session",
    "delete_account",
    "create_agent_token",
    "change_team",
)
OLD_CLOSED_BY = ("passkey", "pass", "domain", "vouch", "not_mine", "superseded", "ended", "moved")
NEW_CLOSED_BY = ("passkey", "pass", "domain", "vouch", "code", "not_mine", "superseded", "ended", "moved")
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
)


def _swap(table: str, rule: str, condition: str) -> None:
    """Replace a check, NOT VALID; `_validate` checks what is there later."""
    name = f"ck_{table}_{rule}"
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({condition}) NOT VALID")


def _lists(
    actions: tuple[str, ...], closed_by: tuple[str, ...], kinds: tuple[str, ...]
) -> None:
    checks = (
        ("step_up_challenge", "action_allowed", f"action IN {actions}"),
        (
            "passkey_challenge",
            "action_allowed",
            f"action IS NULL OR action IN {actions}",
        ),
        (
            "account_return",
            "closed_by_allowed",
            f"closed_by IS NULL OR closed_by IN {closed_by}",
        ),
        ("notification", "type_allowed", f"notification_type IN {kinds}"),
    )
    for check in checks:
        _swap(*check)
    with op.get_context().autocommit_block():
        for table, rule, _ in checks:
            op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT ck_{table}_{rule}")


def upgrade() -> None:
    op.create_table(
        "recovery_code",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("uuidv7()"),
            nullable=False,
        ),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "code_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_recovery_code_code_hash_format")
        ),
        sa.CheckConstraint(
            "used_at IS NULL OR used_at >= created_at",
            name=op.f("ck_recovery_code_used_after_created"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_recovery_code_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recovery_code")),
        sa.UniqueConstraint(
            "account_id", "code_hash", name=op.f("uq_recovery_code_account_id")
        ),
        if_not_exists=True,
    )
    _lists((*OLD_ACTIONS, ACTION), NEW_CLOSED_BY, (*OLD_TYPES, *KINDS))


def downgrade() -> None:
    live = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM recovery_code WHERE used_at IS NULL"))
        .scalar_one()
    )
    if live:
        raise RuntimeError(
            f"{live} recovery code(s) still work; without them their owners could be "
            "locked out. Delete them first."
        )
    op.execute("DELETE FROM step_up_challenge WHERE action = 'make_recovery_codes'")
    op.execute("DELETE FROM passkey_challenge WHERE action = 'make_recovery_codes'")
    op.execute(
        "DELETE FROM notification "
        "WHERE notification_type IN ('recovery_codes_made', 'recovery_code_used')"
    )
    op.execute("UPDATE account_return SET closed_by = 'vouch' WHERE closed_by = 'code'")
    op.drop_table("recovery_code", if_exists=True)
    _lists(OLD_ACTIONS, OLD_CLOSED_BY, OLD_TYPES)
