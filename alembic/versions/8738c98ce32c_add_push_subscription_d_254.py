"""add push_subscription (D-254)

The browsers a person turned alerts on in: the address each browser's push
service gave, the two keys only that browser reads with, and the session that
turned it on. Approved by Adhi on 30 December 2026 (E1, D-254).

A new, empty table, so its constraints and indexes are made whole.

ON DELETE: CASCADE from `account`, a person's own browsers go with them.
`session_id` is not a foreign key: a session family is not a row of its own
(D-116).

Data impact: none on existing rows.

Downgrade: drops the table. Every browser stops being alerted until its owner
turns alerts on again; nothing a person wrote is lost.

Revision ID: 8738c98ce32c
Revises: a4d2c8f70e13
Create Date: 2026-12-30 18:09:03.660424

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "8738c98ce32c"
down_revision: Union[str, None] = "a4d2c8f70e13"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "push_subscription",
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column("browser", sa.String(length=10), nullable=False),
        sa.Column("endpoint", sa.String(length=2048), nullable=False),
        sa.Column("public_key", sa.LargeBinary(), nullable=False),
        sa.Column("auth_secret", sa.LargeBinary(), nullable=False),
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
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
            "browser IN ('chrome', 'safari', 'firefox', 'edge', 'other')",
            name=op.f("ck_push_subscription_browser_allowed"),
        ),
        sa.CheckConstraint(
            "starts_with(endpoint, 'https://')",
            name=op.f("ck_push_subscription_endpoint_https"),
        ),
        sa.CheckConstraint(
            "octet_length(auth_secret) = 16",
            name=op.f("ck_push_subscription_auth_secret_length"),
        ),
        sa.CheckConstraint(
            "octet_length(public_key) = 65",
            name=op.f("ck_push_subscription_public_key_length"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_push_subscription_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_push_subscription")),
        sa.UniqueConstraint("endpoint", name=op.f("uq_push_subscription_endpoint")),
    )
    op.create_index(
        "ix_push_subscription_account_id_last_seen_at",
        "push_subscription",
        ["account_id", "last_seen_at"],
        unique=False,
    )
    op.create_index(
        "ix_push_subscription_session_id",
        "push_subscription",
        ["session_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_push_subscription_session_id", table_name="push_subscription")
    op.drop_index(
        "ix_push_subscription_account_id_last_seen_at", table_name="push_subscription"
    )
    op.drop_table("push_subscription")
