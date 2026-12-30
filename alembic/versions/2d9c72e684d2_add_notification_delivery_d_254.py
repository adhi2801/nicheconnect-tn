"""add notification_delivery (D-254)

What became of each alert outside the app: one row per notice and browser,
waiting, sent, failed or dropped, and why. Approved by Adhi on 30 December
2026 (E1, D-254).

A new, empty table, so its constraints and indexes are made whole.

ON DELETE: CASCADE from `notification`, since how a notice travelled means
nothing without it; SET NULL from `push_subscription`, so a browser turned off
leaves the record of what it was sent.

Data impact: none on existing rows.

Downgrade: drops the table. No notice is lost: each stays in the app's list.
What was sent and when is lost, and alerts still waiting are never sent.

Revision ID: 2d9c72e684d2
Revises: 8738c98ce32c
Create Date: 2026-12-30 18:24:34.361553

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "2d9c72e684d2"
down_revision: Union[str, None] = "8738c98ce32c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "notification_delivery",
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("notification_id", sa.UUID(), nullable=False),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("subscription_id", sa.UUID(), nullable=True),
        sa.Column(
            "state",
            sa.String(length=10),
            server_default=sa.text("'waiting'"),
            nullable=False,
        ),
        sa.Column("urgent", sa.Boolean(), nullable=False),
        sa.Column("collapse_key", sa.String(length=60), nullable=False),
        sa.Column("send_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "tries", sa.SmallInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("reason", sa.String(length=20), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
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
            "(state = 'sent') = (sent_at IS NOT NULL)",
            name=op.f("ck_notification_delivery_sent_has_time"),
        ),
        sa.CheckConstraint(
            "(state IN ('failed', 'dropped')) = (reason IS NOT NULL)",
            name=op.f("ck_notification_delivery_unsent_has_reason"),
        ),
        sa.CheckConstraint(
            "channel IN ('push', 'email')",
            name=op.f("ck_notification_delivery_channel_allowed"),
        ),
        sa.CheckConstraint(
            "reason IN ('muted', 'already_seen', 'too_late', 'turned_off', 'browser_gone', 'refused', 'tries_spent')",
            name=op.f("ck_notification_delivery_reason_allowed"),
        ),
        sa.CheckConstraint(
            "state IN ('waiting', 'sent', 'failed', 'dropped')",
            name=op.f("ck_notification_delivery_state_allowed"),
        ),
        sa.CheckConstraint(
            "char_length(collapse_key) >= 1",
            name=op.f("ck_notification_delivery_collapse_key_not_empty"),
        ),
        sa.CheckConstraint(
            "tries BETWEEN 0 AND 3", name=op.f("ck_notification_delivery_tries_range")
        ),
        sa.ForeignKeyConstraint(
            ["notification_id"],
            ["notification.id"],
            name=op.f("fk_notification_delivery_notification_id_notification"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["push_subscription.id"],
            name=op.f("fk_notification_delivery_subscription_id_push_subscription"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_delivery")),
        sa.UniqueConstraint(
            "notification_id",
            "channel",
            "subscription_id",
            name=op.f("uq_notification_delivery_notification_id"),
        ),
    )
    op.create_index(
        "ix_notification_delivery_due",
        "notification_delivery",
        ["send_at"],
        unique=False,
        postgresql_where=sa.text("state = 'waiting'"),
    )
    op.create_index(
        "ix_notification_delivery_subscription_id",
        "notification_delivery",
        ["subscription_id"],
        unique=False,
    )
    op.create_index(
        "ix_notification_delivery_tried",
        "notification_delivery",
        ["updated_at"],
        unique=False,
        postgresql_where=sa.text("state IN ('sent', 'failed')"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_notification_delivery_tried",
        table_name="notification_delivery",
        postgresql_where=sa.text("state IN ('sent', 'failed')"),
    )
    op.drop_index(
        "ix_notification_delivery_subscription_id", table_name="notification_delivery"
    )
    op.drop_index(
        "ix_notification_delivery_due",
        table_name="notification_delivery",
        postgresql_where=sa.text("state = 'waiting'"),
    )
    op.drop_table("notification_delivery")
