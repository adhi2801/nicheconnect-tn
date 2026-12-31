"""account returns, untrusted sessions (AU1)

Approved by Adhi on 24 December 2026 (AU1, revision 7, with the sessions'
foreign key changed from SET NULL to CASCADE the same day). A phone code after a long gap may
come from the number's new holder, so such a sign-in is limited until a proof
made before it settles whose account it is. This migration:

- creates `account_return` and `account_return_alert`, new and empty, so
  their keys, checks and indexes are made whole. At most one return is open
  per account (a partial unique index);
- adds `account.last_code_login_at`, `auth_session.untrusted_return_id` and
  `passkey.created_in_return_id`, all nullable with no default, so nothing is
  rewritten. NULL means: read as the account's creation, trusted, and made
  outside any return. The two foreign keys are added NOT VALID and validated
  after the transaction; their indexes, and nothing else, are built
  CONCURRENTLY (database.md section 6).

- adds `auth_session.vouch_failures` (approved by Adhi on 25 December 2026):
  how many wrong numbers were typed when vouching for a limited sign-in. NOT
  NULL with a constant default, which PostgreSQL adds without rewriting the
  table; its check is added NOT VALID and validated after the transaction.

- adds `auth_session.domain_check_requested_at` (approved by Adhi the same day):
  when a limited sign-in asked for the brand's website domain to be checked.
  Nullable, no default.

- adds `passkey.was_passkey_only` (approved by Adhi on 30 December 2026): whether
  only passkeys signed the account in when a reset switched the key off. NOT
  NULL with a constant default, so nothing is rewritten.

- widens the notification types with `team_sign_in_unusual`, `sign_in_limited`,
  `sign_in_limits_ending` and `sign_in_proved`, first, so the table
  is never left accepting less than it did.

Re-runnable: each step is skipped when already done, because the indexes are
built after a commit and a failure there leaves the rest in place.

Data impact: none. Every session already open stays trusted; the last code
login is filled in by a separate, batched script.

Downgrade: refuses while any return is open or any live session is limited,
since dropping the column would make a possible stranger's session a trusted
one. Otherwise it drops the columns and both tables.

Revision ID: ca39bd0286c5
Revises: 5e9c1a7d30b4

"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'ca39bd0286c5'
down_revision: Union[str, None] = '5e9c1a7d30b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, column, what deleting the return does to the row)
LINKS = (
    ("auth_session", "untrusted_return_id", "CASCADE"),
    ("passkey", "created_in_return_id", "SET NULL"),
)


CHECK = "ck_notification_type_allowed"
ADDED = ("team_sign_in_unusual", "sign_in_limited", "sign_in_limits_ending", "sign_in_proved")
# Frozen here, so this migration means the same thing forever.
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
)


def _types(values: tuple[str, ...]) -> None:
    """Swap the check, NOT VALID, then validate after the transaction."""
    op.execute(f"ALTER TABLE notification DROP CONSTRAINT IF EXISTS {CHECK}")
    op.execute(
        f"ALTER TABLE notification ADD CONSTRAINT {CHECK}"
        f" CHECK (notification_type IN {values}) NOT VALID"
    )
    with op.get_context().autocommit_block():
        op.execute(f"ALTER TABLE notification VALIDATE CONSTRAINT {CHECK}")


def _id() -> sa.Column:
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        server_default=sa.text("uuidv7()"),
        nullable=False,
    )


def _moment(name: str, *, nullable: bool = True, now: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.text("now()") if now else None,
        nullable=nullable,
    )


def _drop_if_invalid(index: str) -> None:
    """Drop `index` if a failed CONCURRENTLY build left it INVALID: IF NOT
    EXISTS alone would keep the broken index. Offline SQL (for squawk) has no
    database to ask, and a fresh database has no broken index."""
    if context.is_offline_mode():
        return
    invalid = op.get_bind().execute(
        sa.text(
            "SELECT NOT indisvalid FROM pg_index "
            "WHERE indexrelid = to_regclass(:index)"
        ),
        {"index": index},
    ).scalar()
    if invalid:
        op.execute(f"DROP INDEX CONCURRENTLY {index}")


def upgrade() -> None:
    _types(OLD_TYPES + ADDED)
    op.create_table(
        "account_return",
        _id(),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False),
        sa.Column("band", sa.String(20), nullable=False),
        _moment("opened_at", nullable=False),
        _moment("last_code_login_before", nullable=False),
        _moment("holds_lift_at"),
        _moment("locked_at"),
        sa.Column("lock_token_hash", sa.String(64), nullable=True),
        _moment("closed_at"),
        sa.Column("closed_by", sa.String(10), nullable=True),
        _moment("created_at", nullable=False, now=True),
        _moment("updated_at", nullable=False, now=True),
        sa.CheckConstraint(
            "trigger IN ('code_gap', 'second_side', 'passkey_reset')",
            name=op.f("ck_account_return_trigger_allowed"),
        ),
        sa.CheckConstraint(
            "band IN ('stranger_possible', 'stranger_unlawful')",
            name=op.f("ck_account_return_band_allowed"),
        ),
        sa.CheckConstraint(
            "closed_by IS NULL OR closed_by IN ('passkey', 'pass', 'domain', 'vouch', 'not_mine', 'superseded', 'ended', 'moved')",
            name=op.f("ck_account_return_closed_by_allowed"),
        ),
        sa.CheckConstraint(
            "(closed_at IS NULL) = (closed_by IS NULL)",
            name=op.f("ck_account_return_closed_says_how"),
        ),
        sa.CheckConstraint(
            "closed_at IS NULL OR closed_at >= opened_at",
            name=op.f("ck_account_return_closed_after_opened"),
        ),
        sa.CheckConstraint(
            "(band = 'stranger_unlawful') = (holds_lift_at IS NOT NULL)",
            name=op.f("ck_account_return_holds_lift_only_where_unlawful"),
        ),
        sa.CheckConstraint(
            "holds_lift_at IS NULL OR holds_lift_at > opened_at",
            name=op.f("ck_account_return_holds_lift_after_opened"),
        ),
        sa.CheckConstraint(
            "last_code_login_before <= opened_at",
            name=op.f("ck_account_return_last_login_before_opened"),
        ),
        sa.CheckConstraint(
            "locked_at IS NULL OR locked_at >= opened_at",
            name=op.f("ck_account_return_locked_after_opened"),
        ),
        sa.CheckConstraint(
            "lock_token_hash IS NULL OR lock_token_hash ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_account_return_lock_token_hash_format"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_account_return_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account_return")),
        if_not_exists=True,
    )
    op.create_index(
        "uq_account_return_open",
        "account_return",
        ["account_id"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
        if_not_exists=True,
    )
    op.create_index(
        "ix_account_return_account_id_opened_at",
        "account_return",
        ["account_id", "opened_at"],
        if_not_exists=True,
    )
    op.create_table(
        "account_return_alert",
        _id(),
        sa.Column("return_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.String(10), nullable=False),
        sa.Column("device_token_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("kind", sa.String(10), nullable=False),
        _moment("due_at", nullable=False),
        _moment("sent_at"),
        _moment("failed_at"),
        _moment("created_at", nullable=False, now=True),
        _moment("updated_at", nullable=False, now=True),
        sa.CheckConstraint(
            "channel IN ('push', 'email', 'team', 'account')",
            name=op.f("ck_account_return_alert_channel_allowed"),
        ),
        sa.CheckConstraint(
            "kind IN ('opened', 'day23', 'parked', 'settled')",
            name=op.f("ck_account_return_alert_kind_allowed"),
        ),
        sa.CheckConstraint(
            "device_token_id IS NULL OR channel = 'push'",
            name=op.f("ck_account_return_alert_device_only_for_push"),
        ),
        sa.CheckConstraint(
            "sent_at IS NULL OR failed_at IS NULL",
            name=op.f("ck_account_return_alert_sent_or_failed_not_both"),
        ),
        sa.ForeignKeyConstraint(
            ["return_id"],
            ["account_return.id"],
            name=op.f("fk_account_return_alert_return_id_account_return"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["device_token_id"],
            ["device_token.id"],
            name=op.f("fk_account_return_alert_device_token_id_device_token"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account_return_alert")),
        if_not_exists=True,
    )
    op.create_index(
        "uq_account_return_alert_once",
        "account_return_alert",
        ["return_id", "kind", "channel", "device_token_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        if_not_exists=True,
    )
    op.create_index(
        "ix_account_return_alert_device_token_id",
        "account_return_alert",
        ["device_token_id"],
        postgresql_where=sa.text("device_token_id IS NOT NULL"),
        if_not_exists=True,
    )
    op.create_index(
        "ix_account_return_alert_waiting",
        "account_return_alert",
        ["due_at"],
        postgresql_where=sa.text("sent_at IS NULL AND failed_at IS NULL"),
        if_not_exists=True,
    )
    op.execute(
        "ALTER TABLE account ADD COLUMN IF NOT EXISTS last_code_login_at timestamptz"
    )
    op.execute("ALTER TABLE passkey ADD COLUMN IF NOT EXISTS disabled_at timestamptz")
    op.execute(
        "ALTER TABLE passkey ADD COLUMN IF NOT EXISTS "
        "was_passkey_only boolean NOT NULL DEFAULT false"
    )
    for table, column, on_delete in LINKS:
        key = f"fk_{table}_{column}_account_return"
        op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} uuid")
        op.execute(
            "DO $$ BEGIN "
            f"IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = '{key}') THEN "
            f"ALTER TABLE {table} ADD CONSTRAINT {key} FOREIGN KEY ({column}) "
            f"REFERENCES account_return (id) ON DELETE {on_delete} NOT VALID; "
            "END IF; END $$"
        )
    op.execute(
        "ALTER TABLE auth_session ADD COLUMN IF NOT EXISTS "
        "vouch_failures smallint NOT NULL DEFAULT 0"
    )
    op.execute(
        "ALTER TABLE auth_session ADD COLUMN IF NOT EXISTS "
        "domain_check_requested_at timestamptz"
    )
    op.execute(
        "DO $$ BEGIN "
        "IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = "
        "'ck_auth_session_vouch_failures_range') THEN "
        "ALTER TABLE auth_session ADD CONSTRAINT ck_auth_session_vouch_failures_range "
        "CHECK (vouch_failures BETWEEN 0 AND 3) NOT VALID; "
        "END IF; END $$"
    )
    with op.get_context().autocommit_block():
        op.execute(
            "ALTER TABLE auth_session VALIDATE CONSTRAINT "
            "ck_auth_session_vouch_failures_range"
        )
        for table, column, _ in LINKS:
            op.execute(
                f"ALTER TABLE {table} VALIDATE CONSTRAINT "
                f"fk_{table}_{column}_account_return"
            )
            index = f"ix_{table}_{column}"
            _drop_if_invalid(index)
            op.execute(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {index} "
                f"ON {table} ({column}) WHERE {column} IS NOT NULL"
            )


def downgrade() -> None:
    # Without the column every session reads as trusted, so a possible
    # stranger's session would become the owner's.
    waiting = op.get_bind().execute(
        sa.text(
            "SELECT (SELECT count(*) FROM account_return WHERE closed_at IS NULL) "
            "+ (SELECT count(*) FROM auth_session WHERE untrusted_return_id "
            "IS NOT NULL AND used_at IS NULL AND revoked_at IS NULL "
            "AND expires_at > now())"
        )
    ).scalar_one()
    off = op.get_bind().execute(
        sa.text("SELECT count(*) FROM passkey WHERE disabled_at IS NOT NULL")
    ).scalar_one()
    if off:
        raise RuntimeError(
            f"{off} passkey(s) a reset switched off exist; without their column each "
            "would sign in again. Delete them first."
        )
    if waiting:
        raise RuntimeError(
            f"{waiting} open account return(s) or limited session(s) exist; without "
            "their column each session would become trusted. Settle or end them first."
        )
    op.execute("ALTER TABLE auth_session DROP COLUMN IF EXISTS domain_check_requested_at")
    op.execute("ALTER TABLE auth_session DROP COLUMN IF EXISTS vouch_failures")
    for table, column, _ in reversed(LINKS):
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column}")
    op.execute("ALTER TABLE passkey DROP COLUMN IF EXISTS was_passkey_only")
    op.execute("ALTER TABLE passkey DROP COLUMN IF EXISTS disabled_at")
    op.execute("ALTER TABLE account DROP COLUMN IF EXISTS last_code_login_at")
    op.drop_table("account_return_alert", if_exists=True)
    op.drop_table("account_return", if_exists=True)
    op.execute(f"DELETE FROM notification WHERE notification_type IN {ADDED}")
    _types(OLD_TYPES)
