"""a new owner accepts before a brand is theirs (D-251)

Approved by Adhi on 27 December 2026. Until now an owner could make a member
the owner of a brand, and of what it went on to owe, without asking them. This
migration:

- widens the notification types with `brand_offer_received` and
  `brand_offer_declined`, the check swapped NOT VALID and validated after the
  transaction, first, so a failure there leaves nothing half made and a second
  run is safe;
- creates `brand_handover_offer`, new and empty, so made whole. ON DELETE:
  CASCADE from the brand, the member and the owner, since an offer means
  nothing without any of them. Each foreign key has its own index; the one
  open offer a brand is a partial unique index.

Data impact: none on existing rows.

Downgrade: refuses while any offer exists: an open one would end without
anyone being told, and an accepted one is the proof that the owner agreed.
Otherwise it deletes the two notices and reverses each step.

Revision ID: a4d2c8f70e13
Revises: 3c9e5a71d0b8
Create Date: 2026-12-27 20:30:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a4d2c8f70e13"
down_revision: Union[str, None] = "3c9e5a71d0b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ADDED = ("brand_offer_received", "brand_offer_declined")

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


def _moment(name: str, *, needed: bool, now: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=not needed,
        server_default=sa.text("now()") if now else None,
    )


def upgrade() -> None:
    _types(OLD_TYPES + ADDED)
    op.create_table(
        "brand_handover_offer",
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("brand_id", sa.UUID(), nullable=False),
        sa.Column("member_id", sa.UUID(), nullable=False),
        sa.Column("offered_by_account_id", sa.UUID(), nullable=False),
        sa.Column("first_name", sa.String(length=40), nullable=False),
        _moment("expires_at", needed=True),
        _moment("accepted_at", needed=False),
        _moment("declined_at", needed=False),
        _moment("withdrawn_at", needed=False),
        _moment("created_at", needed=True, now=True),
        _moment("updated_at", needed=True, now=True),
        sa.CheckConstraint(
            "char_length(first_name) BETWEEN 1 AND 40"
            " AND first_name = btrim(first_name) AND first_name !~ '[[:cntrl:]]'",
            name=op.f("ck_brand_handover_offer_first_name_shape"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at AND expires_at <= created_at + interval '7 days'",
            name=op.f("ck_brand_handover_offer_lifetime_within_limit"),
        ),
        sa.CheckConstraint(
            "num_nonnulls(accepted_at, declined_at, withdrawn_at) <= 1",
            name=op.f("ck_brand_handover_offer_ends_once"),
        ),
        sa.ForeignKeyConstraint(
            ["brand_id"],
            ["brand.id"],
            name=op.f("fk_brand_handover_offer_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"],
            ["brand_member.id"],
            name=op.f("fk_brand_handover_offer_member_id_brand_member"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["offered_by_account_id"],
            ["account.id"],
            name=op.f("fk_brand_handover_offer_offered_by_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_brand_handover_offer")),
    )
    op.create_index(
        "uq_brand_handover_offer_open",
        "brand_handover_offer",
        ["brand_id"],
        unique=True,
        postgresql_where=sa.text(
            "accepted_at IS NULL AND declined_at IS NULL AND withdrawn_at IS NULL"
        ),
    )
    for column in ("brand_id", "member_id", "offered_by_account_id"):
        op.create_index(
            f"ix_brand_handover_offer_{column}", "brand_handover_offer", [column]
        )


def downgrade() -> None:
    bind = op.get_bind()
    # Gone already when an earlier try stopped while validating.
    there = bind.scalar(sa.text("SELECT to_regclass('brand_handover_offer')"))
    offers = there and bind.scalar(
        sa.text("SELECT count(*) FROM brand_handover_offer")
    )
    if offers:
        raise RuntimeError(
            f"{offers} offers to hand a brand over exist. An open one would end "
            "without anyone being told, and an accepted one is the proof that the "
            "owner agreed; settle them deliberately, as the owner, if that is "
            "really intended."
        )
    op.drop_table("brand_handover_offer", if_exists=True)
    op.execute(f"DELETE FROM notification WHERE notification_type IN {ADDED}")
    _types(OLD_TYPES)
